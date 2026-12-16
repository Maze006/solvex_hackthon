"""check.py, the test that runs on Windows, Mac and Linux.

Nothing here installs packages: pip is patched out, and the frameworks are tiny stand-ins
made from the standard library.

    .venv\\Scripts\\python -m unittest tests.test_check -v
"""
import ast
import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).parent
sys.path[:0] = [str(HERE.parent), str(HERE)]

import check  # noqa: E402
import inspect_repo  # noqa: E402
from temp_folder import setUpModule  # noqa: E402,F401

# A stand-in web server: answers every request with STATUS.
SERVER = """
import os, sys
from http.server import BaseHTTPRequestHandler, HTTPServer

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(STATUS)
        self.send_header("Location", "https://example.invalid/login")
        self.end_headers()
    def log_message(self, *args):
        pass

def serve():
    port = int(sys.argv[sys.argv.index("--port" if "--port" in sys.argv else "--server.port") + 1])
    print("serving with", os.environ.get("API_KEY"))
    HTTPServer(("127.0.0.1", port), Handler).serve_forever()
"""

FAKE_APPTEST = """
import types

class AppTest:
    def __init__(self, path):
        self.path, self.secrets, self.exception = path, {}, []

    @classmethod
    def from_file(cls, path, default_timeout):
        return cls(path)

    def run(self):
        try:
            exec(open(self.path).read(), {"secrets": self.secrets})
        except Exception as e:
            self.exception = [types.SimpleNamespace(message=str(e))]
        return self
"""


def make(files: dict[str, str]) -> Path:
    root = Path(tempfile.mkdtemp(prefix="rb-check-test-"))
    for name, text in files.items():
        p = root / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(textwrap.dedent(text), encoding="utf-8")
    return root


def recipe_for(kind, **more):
    data = {"version": 1, "kind": kind, "python": "3.12", "entry": "app.py",
            "extra_packages": [], "keys": [], **more}
    if kind != "streamlit":
        data.setdefault("app", "app")
    return json.dumps(data)


def flask_project(status=200, server=None, keys=()):
    server = server if server is not None else SERVER.replace("STATUS", str(status)) + "serve()\n"
    return make({"repo-builder.json": recipe_for("flask", keys=list(keys)),
                 "app.py": "app = None\n", "flask.py": server})


def streamlit_project(script, keys=()):
    return make({
        "repo-builder.json": recipe_for("streamlit", keys=list(keys)),
        "app.py": script,
        "streamlit/__init__.py": "",
        "streamlit/__main__.py": SERVER.replace("STATUS", "200") + "serve()\n",
        "streamlit/testing/__init__.py": "",
        "streamlit/testing/v1.py": FAKE_APPTEST,
    })


def run_main(root) -> tuple[int, str]:
    out = io.StringIO()
    with mock.patch.object(check, "install"), contextlib.redirect_stdout(out):
        code = check.main([str(root)])
    return code, out.getvalue()


class StartCommands(unittest.TestCase):
    def test_same_command_as_docker(self):
        """CI must start the app the way user mode does, apart from Python and the address."""
        for kind, entry, app in [("streamlit", "app.py", None), ("flask", "src/server.py", "web"),
                                 ("fastapi", "main.py", "api")]:
            docker = inspect_repo.start_command(kind, entry, app, 1234)
            docker = [sys.executable] + [a.replace("0.0.0.0", "127.0.0.1") for a in docker[1:]]
            ours = check.start_command({"kind": kind, "entry": entry, "app": app}, 1234)
            self.assertEqual(ours, docker, kind)

    def test_placeholder_only_for_missing_keys(self):
        with mock.patch.dict(os.environ, {"RB_HAVE": "real", "RB_EMPTY": ""}):
            env = check.app_environment(["RB_HAVE", "RB_EMPTY", "RB_MISSING"])
        self.assertEqual([env["RB_HAVE"], env["RB_EMPTY"], env["RB_MISSING"]],
                         ["real", "placeholder", "placeholder"])


class Install(unittest.TestCase):
    def test_installs_requirements_then_extras_with_this_python(self):
        root = make({"requirements.txt": "flask\n"})
        with mock.patch.object(subprocess, "call", return_value=0) as call, \
                contextlib.redirect_stdout(io.StringIO()):
            check.install(root, {"extra_packages": ["PyYAML", "a>=1"]})
        commands = [c.args[0] for c in call.call_args_list]
        self.assertEqual([c[:4] for c in commands], [[sys.executable, "-m", "pip", "install"]] * 2)
        self.assertEqual(commands[0][-2:], ["-r", "requirements.txt"])
        self.assertEqual(commands[1][-2:], ["PyYAML", "a>=1"])

    def test_pip_failure_is_a_clear_reason(self):
        root = make({"requirements.txt": "flask\n"})
        with mock.patch.object(subprocess, "call", return_value=1), \
                contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaisesRegex(check.CheckFailed, "requirements.txt"):
                check.install(root, {"extra_packages": []})


class WholeCheck(unittest.TestCase):
    """main() from recipe to exit code, with a real server process."""

    def test_pass_and_placeholder_key(self):
        os.environ.pop("API_KEY", None)
        code, out = run_main(flask_project(keys=["API_KEY"]))
        self.assertEqual(code, 0, out)
        self.assertIn("PASS", out)

    def test_not_found_and_redirect_still_count_as_answering(self):
        for status in (404, 302):
            code, out = run_main(flask_project(status))
            self.assertEqual(code, 0, out)

    def test_server_error_fails(self):
        code, out = run_main(flask_project(500))
        self.assertEqual(code, 1, out)
        self.assertIn("error 500", out)

    def test_crash_fails_and_shows_the_output(self):
        code, out = run_main(flask_project(server="raise SystemExit('boom: no database')\n"))
        self.assertEqual(code, 1, out)
        self.assertIn("boom: no database", out)
        self.assertIn("stopped by itself", out)

    def test_never_answering_fails(self):
        root = flask_project(server="import time\ntime.sleep(60)\n")
        with mock.patch.object(check, "START_TIMEOUT", 3), \
                mock.patch.object(check.wait_until_responds, "__defaults__", (3,)):
            code, out = run_main(root)
        self.assertEqual(code, 1, out)
        self.assertIn("didn't answer within 3 seconds", out)

    def test_no_recipe(self):
        code, out = run_main(make({"app.py": ""}))
        self.assertEqual(code, 1)
        self.assertIn("no repo-builder.json", out)

    def test_streamlit_script_runs(self):
        os.environ.pop("API_KEY", None)
        code, out = run_main(streamlit_project(
            "assert secrets['API_KEY'] == 'placeholder'\n", keys=["API_KEY"]))
        self.assertEqual(code, 0, out)

    def test_streamlit_page_loads_but_script_crashes(self):
        code, out = run_main(streamlit_project("open('data/sales.csv')\n"))
        self.assertEqual(code, 1, out)
        self.assertIn("the script crashes", out)
        self.assertIn("data/sales.csv", out)


class KillsEverything(unittest.TestCase):
    """The app may start processes of its own; none may be left running."""

    PARENT = """
    import subprocess, sys, time
    subprocess.Popen([sys.executable, "-c",
        "import time, pathlib\\nwhile True:\\n pathlib.Path('beat').write_text(str(time.time())); time.sleep(0.1)"])
    time.sleep(PARENT_SLEEPS)
    """

    def check_grandchild_dies(self, parent_sleeps):
        root = make({"parent.py": self.PARENT.replace("PARENT_SLEEPS", str(parent_sleeps))})
        self.addCleanup(shutil.rmtree, root, True)
        tree = check.ProcessTree([sys.executable, "parent.py"], cwd=root)
        beat = root / "beat"
        deadline = time.monotonic() + 20
        while not beat.exists() and time.monotonic() < deadline:
            time.sleep(0.1)
        self.assertTrue(beat.exists(), "the grandchild never started")
        if parent_sleeps == 1:
            tree.proc.wait(timeout=20)  # the parent is gone; only the grandchild is left
        tree.kill()
        time.sleep(0.5)
        before = beat.read_text()
        time.sleep(1)
        self.assertEqual(beat.read_text(), before, "the grandchild is still running")

    def test_while_the_parent_is_running(self):
        self.check_grandchild_dies(60)

    def test_after_the_parent_has_exited(self):
        self.check_grandchild_dies(1)


class OnlyTheStandardLibrary(unittest.TestCase):
    def test_imports(self):
        tree = ast.parse((HERE.parent / "check.py").read_text(encoding="utf-8"))
        names = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names.update(a.name.split(".")[0] for a in node.names)
            elif isinstance(node, ast.ImportFrom):
                names.add(node.module.split(".")[0])
        self.assertEqual(names - set(sys.stdlib_module_names), set())

    def test_runs_as_a_copied_file(self):
        """Exactly how CI runs it: from .repo-builder/, with nothing else of ours around."""
        root = make({})
        (root / ".repo-builder").mkdir()
        shutil.copy(HERE.parent / "check.py", root / ".repo-builder" / "check.py")
        proc = subprocess.run([sys.executable, "-I", str(root / ".repo-builder" / "check.py")],
                              capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("FAIL: There is no repo-builder.json", proc.stdout)


if __name__ == "__main__":
    unittest.main()
