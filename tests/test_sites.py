"""Website checks (plain HTML, Vite, Create React App) that don't need Docker."""
import json
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parent))

import inspect_repo  # noqa: E402
import modes  # noqa: E402
import recipe  # noqa: E402
import runner  # noqa: E402
import sites  # noqa: E402


def inspect(files: dict[str, str]) -> dict:
    root = Path(tempfile.mkdtemp(prefix="rb-test-"))
    for name, text in files.items():
        p = root / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    return inspect_repo.inspect_folder(root)


def package(scripts=None, **deps) -> str:
    return json.dumps({"dependencies": {k.replace("_", "-"): v for k, v in deps.items()},
                       "scripts": scripts or {}})


VITE = {"package.json": package(vite="^7.0.0", react="^19.0.0"), "index.html": "<div id=root></div>"}
CRA = {"package.json": package(react_scripts="5.0.1"), "public/index.html": "<div id=root></div>"}


class Detect(unittest.TestCase):
    def test_plain_html(self):
        r = inspect({"index.html": "<h1>Hi</h1>"})
        self.assertEqual((r["supported"], r["kind"], r["entry"]), (True, "static", "index.html"))
        self.assertEqual(r["problems"], [])

    def test_plain_html_in_a_folder(self):
        self.assertEqual(inspect({"docs/index.html": "x"})["entry"], "docs/index.html")

    def test_vite_and_cra(self):
        self.assertEqual(inspect(VITE)["kind"], "vite")
        self.assertEqual(inspect(CRA)["kind"], "cra")

    def test_vite_in_a_subfolder(self):
        r = inspect({f"frontend/{k}": v for k, v in VITE.items()})
        self.assertEqual((r["kind"], r["site"]["folder"]), ("vite", "frontend"))
        self.assertIn("WORKDIR /app/frontend\n", runner.dockerfile(r, []))

    def test_python_app_still_wins(self):
        r = inspect({**VITE, "app.py": "import streamlit as st\n", "requirements.txt": "streamlit\n"})
        self.assertEqual(r["kind"], "streamlit")

    def test_other_frameworks_are_named(self):
        r = inspect({"package.json": package(next="15.0.0"), "public/index.html": "x"})
        self.assertFalse(r["supported"])
        self.assertIn("Next.js", r["problems"][0]["message"])

    def test_nothing_found(self):
        self.assertFalse(inspect({"notes.txt": "x"})["supported"])

    def test_broken_package_json(self):
        for text in ("{", "[]", '{"dependencies": []}'):
            self.assertFalse(inspect({"package.json": text})["supported"])

    def test_build_settings_are_noted(self):
        r = inspect({**VITE, "src/a.js": "import.meta.env.VITE_KEY; import.meta.env.VITE_SET",
                     ".env": "VITE_SET=1\n"})
        self.assertIn("VITE_KEY", r["notes"][0])
        self.assertNotIn("VITE_SET", r["notes"][0])


class BrokenLinks(unittest.TestCase):
    def test_missing_case_and_laptop(self):
        r = inspect({"Logo.png": "", "ok.css": "", "index.html": (
            '<link rel="stylesheet" href="ok.css?v=2">\n<img src="logo.png">\n<img src="gone.png">\n'
            '<img src="C:/Users/me/x.png">\n<script src="https://cdn.example/x.js"></script>\n'
            '<a href="#top">t</a><img src="data:image/png;base64,AA">')})
        self.assertEqual([(p["type"], p["line"]) for p in r["problems"]],
                         [("missing_file", 2), ("missing_file", 3), ("laptop_path", 4)])
        self.assertIn("Logo.png", r["problems"][0]["message"])


class Dockerfiles(unittest.TestCase):
    def test_static_has_nothing_to_install(self):
        text = runner.dockerfile(inspect({"index.html": "x"}), [])
        self.assertNotIn("RUN", text)
        self.assertEqual(json.loads(text.splitlines()[-1][4:])[3:], ["/app", "8000", "files"])

    def test_repo_scripts_never_run(self):
        evil = {"build": "evil-build", "postinstall": "evil-post"}
        for files, name in ((VITE, "vite"), (CRA, "react-scripts")):
            files = {**files, "package.json": package(evil, **{name.replace("-", "_"): "5.0.0"})}
            text = runner.dockerfile(inspect(files), [])
            self.assertNotIn("evil", text)
            self.assertNotIn("npm run", text)
            for line in text.splitlines():
                if " install " in line or "npm ci" in line:
                    self.assertEqual(line.count("--ignore-scripts"),
                                     line.count("npm install") + line.count("npm ci"))

    def test_package_managers(self):
        self.assertIn("npm ci", runner.dockerfile(inspect({**VITE, "package-lock.json": "{}"}), []))
        self.assertIn("pnpm@9 install", runner.dockerfile(inspect({**VITE, "pnpm-lock.yaml": ""}), []))
        self.assertIn("yarn install", runner.dockerfile(
            inspect({**VITE, "yarn.lock": "# yarn lockfile v1\n"}), []))

    def test_unsafe_folder_is_refused(self):
        r = inspect(VITE)
        r["site"]["folder"] = "x\nRUN evil"
        with self.assertRaises(ValueError):
            runner.dockerfile(r, [])

    def test_old_create_react_app(self):
        old = inspect({**CRA, "package.json": package(react_scripts="^4.0.3")})
        self.assertIn("openssl-legacy", runner.dockerfile(old, []))
        self.assertNotIn("openssl-legacy", runner.dockerfile(inspect(CRA), []))


class Explain(unittest.TestCase):
    def test_missing_package_and_file(self):
        r = inspect(VITE)
        vite = '[vite]: Rollup failed to resolve import "axios" from "/app/src/App.jsx".'
        self.assertIn("uses axios (in src/App.jsx)", runner.explain(vite, r))
        self.assertIn("capital letters", runner.explain('Could not resolve "./Nav" from "src/App.jsx"', r))
        self.assertIn("axios", runner.explain("Module not found: Error: Can't resolve 'axios' in '/app/src'", r))


class DeveloperMode(unittest.TestCase):
    def test_says_why_not(self):
        root = Path(tempfile.mkdtemp(prefix="rb-test-"))
        (root / "index.html").write_text("x")
        with self.assertRaisesRegex(recipe.RecipeError, "Developer mode only works"):
            modes.developer_files(root, inspect_repo.inspect_folder(root))


class Server(unittest.TestCase):
    def serve(self, mode):
        root = Path(tempfile.mkdtemp(prefix="rb-test-"))
        (root / "index.html").write_text("HOME")
        (root / "a.js").write_text("1")
        made = []

        def capture(_address, handler):
            made.append(ThreadingHTTPServer(("127.0.0.1", 0), handler))
            return mock.Mock()
        with mock.patch("http.server.ThreadingHTTPServer", capture), \
                mock.patch.object(sys, "argv", ["-c", str(root), "0", mode]):
            exec(compile(sites.SERVER, "server", "exec"), {})
        made[0].RequestHandlerClass.log_message = lambda *a: None
        threading.Thread(target=made[0].serve_forever, daemon=True).start()
        self.addCleanup(made[0].server_close)
        self.addCleanup(made[0].shutdown)
        return f"http://127.0.0.1:{made[0].server_port}"

    def status(self, url):
        try:
            with urllib.request.urlopen(url, timeout=5) as r:
                return r.status, r.read(), r.headers["Content-Type"]
        except urllib.error.HTTPError as e:
            e.close()
            return e.code, b"", ""

    def test_app_routes_get_index(self):
        url = self.serve("app")
        self.assertEqual(self.status(url + "/about/me?x=1")[:2], (200, b"HOME"))
        self.assertEqual(self.status(url + "/gone.js")[0], 404)
        self.assertEqual(self.status(url + "/a.js")[2], "text/javascript")

    def test_plain_site_keeps_404(self):
        self.assertEqual(self.status(self.serve("files") + "/about")[0], 404)


if __name__ == "__main__":
    unittest.main()
