"""Stage 1 checks. Run from the repo-builder folder:

    .venv\\Scripts\\python -m unittest discover tests -v
"""
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

HERE = Path(__file__).parent
sys.path[:0] = [str(HERE.parent), str(HERE)]

import inspect_repo  # noqa: E402
from temp_folder import setUpModule  # noqa: E402,F401


def make_repo(files: dict[str, str]) -> Path:
    root = Path(tempfile.mkdtemp(prefix="rb-test-"))
    for name, text in files.items():
        p = root / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(textwrap.dedent(text), encoding="utf-8")
    return root


class DemoBroken(unittest.TestCase):
    """Done when: demo-broken shows every planted problem, each with its file and line."""

    @classmethod
    def setUpClass(cls):
        cls.r = inspect_repo.inspect_folder(HERE / "demo-broken")

    def test_detects_streamlit(self):
        self.assertEqual((self.r["kind"], self.r["entry"]), ("streamlit", "app.py"))

    def test_missing_pyyaml_with_file_and_line(self):
        [p] = [p for p in self.r["problems"] if p["type"] == "missing_package"]
        self.assertEqual((p["file"], p["line"], p["package"], p["guess"]), ("app.py", 3, "PyYAML", False))
        self.assertEqual(self.r["extra_packages"], ["PyYAML"])

    def test_laptop_path_with_file_and_line(self):
        [p] = [p for p in self.r["problems"] if p["type"] == "laptop_path"]
        self.assertEqual((p["file"], p["line"], p["path"]), ("app.py", 10, "C:/Users/me/Desktop/sales.csv"))

    def test_nothing_else(self):
        self.assertEqual(len(self.r["problems"]), 2, self.r["problems"])


class DemoFixed(unittest.TestCase):
    def test_no_problems(self):
        r = inspect_repo.inspect_folder(HERE / "demo-fixed")
        self.assertEqual(r["kind"], "streamlit")
        self.assertEqual(r["problems"], [])


class Links(unittest.TestCase):
    def test_accepts_github_links(self):
        for url in ["https://github.com/owner/name", "https://github.com/a-b/c.d_e.git",
                    "https://github.com/owner/name/"]:
            self.assertTrue(inspect_repo.parse_github_url(url), url)

    def test_rejects_everything_else(self):
        for url in ["http://github.com/a/b", "https://gitlab.com/a/b", "https://github.com/a",
                    "https://github.com/a/b/tree/main", "https://github.com/a/b?x=1",
                    "https://github.com/a/..", "git@github.com:a/b.git", "https://github.com/-a/b"]:
            with self.assertRaises(ValueError, msg=url):
                inspect_repo.parse_github_url(url)


class Detection(unittest.TestCase):
    def test_flask_app_name(self):
        r = inspect_repo.inspect_folder(make_repo({
            "requirements.txt": "flask\n",
            "server.py": "from flask import Flask\nweb = Flask(__name__)\n",
        }))
        self.assertEqual((r["kind"], r["entry"], r["app"]), ("flask", "server.py", "web"))

    def test_fastapi_adds_uvicorn(self):
        r = inspect_repo.inspect_folder(make_repo({
            "requirements.txt": "fastapi\n",
            "main.py": "import fastapi\napi = fastapi.FastAPI()\n",
        }))
        self.assertEqual((r["kind"], r["app"]), ("fastapi", "api"))
        self.assertIn("uvicorn", r["extra_packages"])

    def test_prefers_top_folder_then_app_py(self):
        r = inspect_repo.inspect_folder(make_repo({
            "requirements.txt": "streamlit\n",
            "pages/one.py": "import streamlit as st\n",
            "helpers.py": "import streamlit as st\n",
            "app.py": "import streamlit as st\n",
        }))
        self.assertEqual(r["entry"], "app.py")

    def test_factory_is_not_supported(self):
        r = inspect_repo.inspect_folder(make_repo({
            "requirements.txt": "flask\n",
            "app.py": "from flask import Flask\ndef create_app():\n    app = Flask(__name__)\n    return app\n",
        }))
        self.assertFalse(r["supported"])
        self.assertEqual(r["problems"][0]["type"], "unsupported")

    def test_unknown_package_is_a_guess(self):
        r = inspect_repo.inspect_folder(make_repo({
            "requirements.txt": "streamlit\n",
            "app.py": "import streamlit as st\nimport plotly\nimport cv2\n",
        }))
        by_module = {p["module"]: p for p in r["problems"] if p["type"] == "missing_package"}
        self.assertTrue(by_module["plotly"]["guess"])
        self.assertFalse(by_module["cv2"]["guess"])
        self.assertEqual(r["extra_packages"], ["opencv-python-headless"])
        self.assertEqual(r["guessed_packages"], ["plotly"])

    def test_ignores_stdlib_local_optional_and_transitive(self):
        r = inspect_repo.inspect_folder(make_repo({
            "requirements.txt": "Streamlit>=1.30  # ui\nopencv-python==4.9\n",
            "app.py": """\
                import os, json
                import numpy as np          # comes with streamlit
                import cv2                  # opencv-python is listed
                import helpers
                from utils.db import load
                try:
                    import ujson
                except ImportError:
                    ujson = None
                import streamlit as st
            """,
            "helpers.py": "",
            "utils/db.py": "",
        }))
        self.assertEqual([p for p in r["problems"] if p["type"] == "missing_package"], [])
        self.assertEqual(len(r["notes"]), 1)  # numpy

    def test_keys(self):
        r = inspect_repo.inspect_folder(make_repo({
            "requirements.txt": "streamlit\n",
            "app.py": """\
                import os
                import streamlit as st
                a = os.environ["GEMINI_API_KEY"]
                b = os.getenv("OPENAI_API_KEY")
                c = st.secrets["DB_PASSWORD"]
                d = os.getenv("PORT", "8000")      # has a default, so not needed
                os.environ["SET_HERE"] = "x"       # writing, not reading
            """,
        }))
        self.assertEqual(r["keys"], ["GEMINI_API_KEY", "OPENAI_API_KEY", "DB_PASSWORD"])
        lines = {p["name"]: p["line"] for p in r["problems"] if p["type"] == "key"}
        self.assertEqual(lines, {"GEMINI_API_KEY": 3, "OPENAI_API_KEY": 4, "DB_PASSWORD": 5})

    def test_data_files(self):
        r = inspect_repo.inspect_folder(make_repo({
            "requirements.txt": "streamlit\npandas\n",
            "data/ok.csv": "a\n1\n",
            "app.py": """\
                \"\"\"Docstring mentioning C:/Users/me is fine.\"\"\"
                import pandas as pd
                import streamlit as st
                from pathlib import Path
                pd.read_csv("data/ok.csv")
                pd.read_csv("data/missing.csv")
                open("out.txt", "w")
                Path("notes.txt").read_text()
                pd.read_csv("https://example.com/x.csv")
                open("/home/sam/data.json")
            """,
        }))
        got = sorted((p["type"], p["line"]) for p in r["problems"])
        self.assertEqual(got, [("laptop_path", 10), ("missing_file", 6), ("missing_file", 8)])

    def test_no_requirements(self):
        r = inspect_repo.inspect_folder(make_repo({"app.py": "import streamlit as st\n"}))
        self.assertIn("no_requirements", [p["type"] for p in r["problems"]])
        self.assertEqual((r["extra_packages"], r["guessed_packages"]), (["streamlit"], []))

    def test_missing_framework_is_added_not_guessed(self):
        for code, expected in [
            ("from flask import Flask\napp = Flask(__name__)\n", ["flask"]),
            ("from fastapi import FastAPI\napp = FastAPI()\n", ["fastapi", "uvicorn"]),
            ("import uvicorn\nfrom fastapi import FastAPI\napp = FastAPI()\n", ["uvicorn", "fastapi"]),
            ("import streamlit as st\n", ["streamlit"]),
        ]:
            with self.subTest(code):
                r = inspect_repo.inspect_folder(make_repo({"requirements.txt": "requests\n", "app.py": code}))
                self.assertEqual((r["extra_packages"], r["guessed_packages"]), (expected, []))
                missing = [p for p in r["problems"] if p["type"] == "missing_package"]
                self.assertTrue(missing)
                self.assertFalse(any(p["guess"] for p in missing))

    def test_utf16_requirements(self):
        root = make_repo({"app.py": "import streamlit as st\nimport yaml\n"})
        (root / "requirements.txt").write_bytes("streamlit==1.40\r\nPyYAML==6.0\r\n".encode("utf-16"))
        r = inspect_repo.inspect_folder(root)
        self.assertEqual(r["problems"], [])

    def test_database_not_supported(self):
        r = inspect_repo.inspect_folder(make_repo({
            "requirements.txt": "flask\npsycopg2-binary\n",
            "app.py": "from flask import Flask\nimport psycopg2\napp = Flask(__name__)\n",
        }))
        self.assertIn("unsupported", [p["type"] for p in r["problems"]])


if __name__ == "__main__":
    unittest.main()
