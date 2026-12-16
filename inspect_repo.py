"""Stage 1: download a GitHub repo and read its code without running it.

Run on a local folder to see the result:  python inspect_repo.py tests/demo-broken
"""
from __future__ import annotations

import ast
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

import sites

# ---------------------------------------------------------------- links

_GITHUB_URL = re.compile(
    r"^https://github\.com/"
    r"(?P<owner>[A-Za-z0-9](?:[A-Za-z0-9-]{0,38}))/"
    r"(?P<name>[A-Za-z0-9._-]{1,100}?)"
    r"(?:\.git)?/?$"
)


def parse_github_url(url: str) -> tuple[str, str]:
    """Accept only https://github.com/owner/name. Returns (owner, name)."""
    m = _GITHUB_URL.match(url.strip())
    if not m or m["name"] in (".", ".."):
        raise ValueError(
            "Paste a link shaped like https://github.com/owner/name "
            "(public GitHub repos only)."
        )
    return m["owner"], m["name"]


# ---------------------------------------------------------------- download


class CloneError(Exception):
    pass


def clone(owner: str, name: str, timeout: int = 120) -> Path:
    """git clone --depth 1 into a brand-new temp folder outside the project.

    Returns the folder that holds the repo. Each call uses a new folder, because
    deleting an old clone on Windows often fails (Git marks files read-only).
    """
    parent = Path(tempfile.mkdtemp(prefix="rb-clone-"))
    dest = parent / "repo"
    url = f"https://github.com/{owner}/{name}.git"
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never"}
    cmd = [
        "git", "-c", "credential.helper=", "-c", "core.symlinks=false",
        "clone", "--depth", "1", "--single-branch", "--no-tags", "--", url, str(dest),
    ]
    try:
        proc = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        remove_tree(parent)
        raise CloneError(f"Downloading took longer than {timeout} seconds. Check the Wi-Fi and try again.")
    except FileNotFoundError:
        remove_tree(parent)
        raise CloneError("Git is not installed on this computer.")
    if proc.returncode != 0:
        remove_tree(parent)
        err = proc.stderr.lower()
        if "not found" in err or "could not read username" in err or "authentication" in err:
            raise CloneError(
                "That repo doesn't exist or is private. Private repos are not supported yet."
            )
        if "could not resolve host" in err or "unable to access" in err:
            raise CloneError("Couldn't reach GitHub. Check the internet connection.")
        raise CloneError("Git couldn't download the repo:\n" + proc.stderr.strip()[-500:])
    return dest


def remove_tree(path: Path) -> None:
    """Delete a folder, clearing Git's read-only flags first (needed on Windows)."""

    def _retry(func, p, _exc):
        try:
            os.chmod(p, stat.S_IWRITE)
            func(p)
        except OSError:
            pass

    if sys.version_info >= (3, 12):
        shutil.rmtree(path, onexc=_retry)
    else:
        shutil.rmtree(path, onerror=_retry)


# ---------------------------------------------------------------- package names

# Import name -> name on PyPI, for packages we are sure of: ones that install under a
# different name, and the frameworks we know how to start.
KNOWN_PACKAGES = {
    "streamlit": "streamlit",
    "flask": "flask",
    "fastapi": "fastapi",
    "uvicorn": "uvicorn",
    "cv2": "opencv-python-headless",
    "yaml": "PyYAML",
    "sklearn": "scikit-learn",
    "PIL": "Pillow",
    "dotenv": "python-dotenv",
    "bs4": "beautifulsoup4",
    "fitz": "pymupdf",
}

# Other requirement names that also provide the import.
ALSO_PROVIDED_BY = {
    "cv2": {"opencv-python", "opencv-contrib-python", "opencv-contrib-python-headless"},
    "bs4": {"bs4"},
    "PIL": {"pil"},
}

# Imports that a listed requirement installs as well. They work, so they are
# reported as notes rather than problems.
COMES_WITH = {
    "streamlit": {"numpy", "pandas", "PIL", "requests", "altair", "pyarrow", "click",
                  "tornado", "toml", "packaging", "pydeck", "tenacity", "cachetools",
                  "blinker", "dateutil", "pytz", "urllib3", "certifi", "idna",
                  "typing_extensions", "jinja2", "jsonschema", "git"},
    "flask": {"werkzeug", "jinja2", "itsdangerous", "click", "blinker", "markupsafe"},
    "fastapi": {"starlette", "pydantic", "typing_extensions", "anyio", "annotated_types"},
    "pandas": {"numpy", "dateutil", "pytz"},
    "matplotlib": {"numpy", "PIL", "dateutil", "packaging", "pyparsing"},
    "scikit-learn": {"numpy", "scipy", "joblib"},
    "seaborn": {"numpy", "pandas", "matplotlib"},
    "requests": {"urllib3", "certifi", "idna", "charset_normalizer"},
    "plotly": {"packaging"},
}

# Modules that were in Python 3.12 but left later; the container runs 3.12.
_STDLIB_312_EXTRA = {
    "aifc", "audioop", "cgi", "cgitb", "chunk", "crypt", "imghdr", "mailcap",
    "msilib", "nis", "nntplib", "ossaudiodev", "pipes", "sndhdr", "spwd",
    "sunau", "telnetlib", "uu", "xdrlib", "lib2to3",
}
STDLIB = set(sys.stdlib_module_names) | _STDLIB_312_EXTRA

# Imports that mean the project needs a database server.
DATABASE_IMPORTS = {
    "psycopg2", "psycopg", "asyncpg", "pymysql", "MySQLdb", "mysql", "pymongo",
    "motor", "redis", "cassandra", "pyodbc", "cx_Oracle", "oracledb",
}


def normalize(name: str) -> str:
    """PEP 503 name: lower case, runs of - _ . become one -."""
    return re.sub(r"[-_.]+", "-", name).lower()


# ---------------------------------------------------------------- requirements.txt

_REQ_NAME = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*)")
_EGG = re.compile(r"#egg=([A-Za-z0-9._-]+)")


def _read_text(path: Path) -> str:
    raw = path.read_bytes()
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):  # pip freeze > file in PowerShell
        return raw.decode("utf-16", errors="replace")
    return raw.decode("utf-8-sig", errors="replace")


def read_requirements(root: Path, rel: str = "requirements.txt", _seen=None) -> set[str] | None:
    """Normalized package names in requirements.txt, or None if there is no file."""
    _seen = _seen if _seen is not None else set()
    path = (root / rel).resolve()
    if path in _seen or not path.is_file() or not path.is_relative_to(root.resolve()):
        return None
    _seen.add(path)
    names: set[str] = set()
    for line in _read_text(path).splitlines():
        line = line.split(" #")[0].strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith(("-r ", "--requirement ")):
            nested = read_requirements(root, str(Path(rel).parent / line.split(None, 1)[1]), _seen)
            names |= nested or set()
            continue
        if line.startswith("-"):
            continue
        egg = _EGG.search(line)
        if egg:  # git+https://...#egg=name
            names.add(normalize(egg.group(1)))
            continue
        m = _REQ_NAME.match(line)
        if m and not re.match(r"^[a-z+]+://", line):  # skip bare URLs
            names.add(normalize(m.group(1)))
    return names


# ---------------------------------------------------------------- reading the code

SKIP_DIRS = {"venv", "env", "node_modules", "__pycache__", "site-packages",
             "build", "dist", "tests", "test"}
MAX_FILES = 2000
MAX_FILE_BYTES = 1_000_000

_LAPTOP_PATH = re.compile(r"^(?:[A-Za-z]:[\\/]|/Users/|/home/[^/]+/|/mnt/[a-z]/|\\\\[^\\])")

# Calls that read a file whose name is their first argument.
_READERS = {"open", "read_csv", "read_excel", "read_json", "read_parquet", "read_table",
            "read_feather", "read_pickle", "loadtxt", "genfromtxt", "load", "load_model",
            "imread", "read_text", "read_bytes"}

_FRAMEWORK_CLASSES = {"Flask": "flask", "FastAPI": "fastapi"}
_PREFERRED_ENTRIES = ["app.py", "main.py", "streamlit_app.py"]


def iter_python_files(root: Path):
    count = 0
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS and not d.startswith("."))
        for fn in sorted(filenames):
            if not fn.endswith(".py"):
                continue
            p = Path(dirpath) / fn
            if p.is_symlink() or p.stat().st_size > MAX_FILE_BYTES:
                continue
            count += 1
            if count > MAX_FILES:
                return
            yield p


def _local_module_names(root: Path) -> set[str]:
    """Names the project can import from itself (its own .py files and folders)."""
    names = set()
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".")]
        names.update(fn[:-3] for fn in filenames if fn.endswith(".py"))
        names.update(dirnames)
    return names


def _const_str(node) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


def _path_arg(node) -> str | None:
    """A file name written straight into the code: "x", Path("x"), os.path.join("a", "b")."""
    s = _const_str(node)
    if s is not None:
        return s
    if isinstance(node, ast.Call):
        fname = _call_name(node)
        if fname in ("Path", "PurePath") and len(node.args) == 1:
            return _const_str(node.args[0])
        if fname == "join" and node.args:
            parts = [_const_str(a) for a in node.args]
            if all(p is not None for p in parts):
                return "/".join(parts)
    return None


def _call_name(call: ast.Call) -> str | None:
    f = call.func
    if isinstance(f, ast.Name):
        return f.id
    if isinstance(f, ast.Attribute):
        return f.attr
    return None


def _is_environ(node) -> bool:
    """os.environ or environ."""
    return (isinstance(node, ast.Attribute) and node.attr == "environ") or (
        isinstance(node, ast.Name) and node.id == "environ"
    )


def _is_secrets(node) -> bool:
    """st.secrets."""
    return isinstance(node, ast.Attribute) and node.attr == "secrets"


def _has_default(call: ast.Call) -> bool:
    if len(call.args) >= 2:
        return not (isinstance(call.args[1], ast.Constant) and call.args[1].value is None)
    return any(k.arg == "default" for k in call.keywords)


class _FileVisitor(ast.NodeVisitor):
    """Collects imports, keys, file reads and laptop-only paths from one file."""

    def __init__(self):
        self.imports: list[tuple[str, int]] = []  # (dotted name, line)
        self.keys: list[tuple[str, int, str]] = []  # (name, line, where)
        self.reads: list[tuple[str, int]] = []  # (path, line)
        self.strings: list[tuple[str, int]] = []
        self._optional_import = 0
        self._docstrings: set[int] = set()

    # imports -------------------------------------------------------------
    def visit_Try(self, node: ast.Try):
        guards = any(_catches_import_error(h) for h in node.handlers)
        self._optional_import += guards
        for n in node.body:
            self.visit(n)
        self._optional_import -= guards
        for n in node.handlers + node.orelse + node.finalbody:
            self.visit(n)

    visit_TryStar = visit_Try

    def visit_If(self, node: ast.If):
        test = node.test
        if (isinstance(test, ast.Name) and test.id == "TYPE_CHECKING") or (
            isinstance(test, ast.Attribute) and test.attr == "TYPE_CHECKING"
        ):
            for n in node.orelse:
                self.visit(n)
            return
        self.generic_visit(node)

    def visit_Import(self, node: ast.Import):
        if not self._optional_import:
            self.imports.extend((a.name, node.lineno) for a in node.names)

    def visit_ImportFrom(self, node: ast.ImportFrom):
        if not self._optional_import and node.level == 0 and node.module:
            self.imports.append((node.module, node.lineno))

    # docstrings are text, not paths ----------------------------------------
    def _mark_docstring(self, node):
        body = getattr(node, "body", None)
        if body and isinstance(body[0], ast.Expr) and _const_str(body[0].value) is not None:
            self._docstrings.add(id(body[0].value))

    def visit_Module(self, node):
        self._mark_docstring(node)
        self.generic_visit(node)

    def visit_FunctionDef(self, node):
        self._mark_docstring(node)
        self.generic_visit(node)

    visit_AsyncFunctionDef = visit_FunctionDef
    visit_ClassDef = visit_FunctionDef

    def visit_Constant(self, node: ast.Constant):
        if isinstance(node.value, str) and id(node) not in self._docstrings:
            self.strings.append((node.value, node.lineno))

    # keys -----------------------------------------------------------------
    def visit_Subscript(self, node: ast.Subscript):
        if isinstance(node.ctx, ast.Load):
            name = _const_str(node.slice)
            if name and _is_environ(node.value):
                self.keys.append((name, node.lineno, "environment variable"))
            elif name and _is_secrets(node.value):
                self.keys.append((name, node.lineno, "Streamlit secret"))
        self.generic_visit(node)

    def visit_Call(self, node: ast.Call):
        f = node.func
        first = node.args[0] if node.args else None
        if isinstance(f, ast.Attribute) and first is not None and not _has_default(node):
            name = _const_str(first)
            if name and f.attr == "getenv":
                self.keys.append((name, node.lineno, "environment variable"))
            elif name and f.attr == "get" and _is_environ(f.value):
                self.keys.append((name, node.lineno, "environment variable"))
            elif name and f.attr == "get" and _is_secrets(f.value):
                self.keys.append((name, node.lineno, "Streamlit secret"))
        elif isinstance(f, ast.Name) and f.id == "getenv" and first is not None and not _has_default(node):
            name = _const_str(first)
            if name:
                self.keys.append((name, node.lineno, "environment variable"))

        fname = _call_name(node)
        if fname in _READERS:
            path = None
            if fname in ("read_text", "read_bytes") or (fname == "open" and isinstance(f, ast.Attribute)
                                                       and isinstance(f.value, ast.Call)):
                # Path("x").read_text() / Path("x").open()
                if isinstance(f, ast.Attribute):
                    path = _path_arg(f.value)
            elif first is not None:
                path = _path_arg(first)
            if path is not None and not (fname == "open" and _writes(node)):
                self.reads.append((path, node.lineno))
        self.generic_visit(node)


def _catches_import_error(handler: ast.ExceptHandler) -> bool:
    t = handler.type
    if t is None:
        return True
    names = t.elts if isinstance(t, ast.Tuple) else [t]
    return any(isinstance(n, ast.Name) and n.id in ("ImportError", "ModuleNotFoundError", "Exception")
               for n in names)


def _writes(call: ast.Call) -> bool:
    mode = call.args[1] if len(call.args) >= 2 else next(
        (k.value for k in call.keywords if k.arg == "mode"), None)
    m = _const_str(mode) if mode is not None else None
    return bool(m) and any(c in m for c in "wax")


def _find_app(tree: ast.Module, imports: set[str]) -> list[tuple[str, str | None, int]]:
    """(kind, app variable, line) for every app this file defines."""
    found = []
    if "streamlit" in imports:
        def imports_streamlit(n):
            if isinstance(n, ast.Import):
                return any(a.name.split(".")[0] == "streamlit" for a in n.names)
            if isinstance(n, ast.ImportFrom):
                return n.level == 0 and (n.module or "").split(".")[0] == "streamlit"
            return False
        line = next((n.lineno for n in ast.walk(tree) if imports_streamlit(n)), 1)
        found.append(("streamlit", None, line))
    # Only module-level assignments: x = Flask(...) / x = FastAPI(...)
    for node in tree.body:
        if isinstance(node, ast.Assign):
            targets, value = node.targets, node.value
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            targets, value = [node.target], node.value
        else:
            continue
        if isinstance(value, ast.Call) and _call_name(value) in _FRAMEWORK_CLASSES:
            for t in targets:
                if isinstance(t, ast.Name):
                    found.append((_FRAMEWORK_CLASSES[_call_name(value)], t.id, node.lineno))
    return found


# ---------------------------------------------------------------- the inspection


def _problem(kind, file, line, message, **detail):
    return {"type": kind, "file": file, "line": line, "message": message, **detail}


def inspect_folder(root: Path) -> dict:
    """Read a downloaded repo without running anything. Returns what the page shows."""
    root = Path(root).resolve()
    problems: list[dict] = []
    notes: list[str] = []
    candidates = []
    first_import: dict[str, tuple[str, int, str]] = {}  # top-level name -> (file, line, dotted)
    keys: dict[str, dict] = {}
    seen_paths: set[tuple[str, int]] = set()
    framework_imports: set[str] = set()

    for path in iter_python_files(root):
        rel = path.relative_to(root).as_posix()
        try:
            tree = ast.parse(path.read_bytes(), filename=rel)
        except (SyntaxError, ValueError) as e:
            line = getattr(e, "lineno", None) or 1
            problems.append(_problem(
                "syntax_error", rel, line,
                "Python can't read this file (it may be written for Python 2 or be unfinished)."))
            continue

        v = _FileVisitor()
        v.visit(tree)
        top = {name.split(".")[0] for name, _ in v.imports}
        framework_imports |= top & {"streamlit", "flask", "fastapi"}

        for kind, app_name, line in _find_app(tree, top):
            candidates.append({"kind": kind, "entry": rel, "app": app_name, "line": line})

        for dotted, line in v.imports:
            first_import.setdefault(dotted.split(".")[0], (rel, line, dotted))

        for name, line, where in v.keys:
            keys.setdefault(name, {"name": name, "file": rel, "line": line, "where": where})

        for s, line in v.strings:
            if "\n" not in s and len(s) < 300 and _LAPTOP_PATH.match(s):
                seen_paths.add((rel, line))
                problems.append(_problem(
                    "laptop_path", rel, line,
                    f"\"{s}\" only exists on the developer's computer. Put the file in the "
                    "repo and use a relative path such as \"data/file.csv\".",
                    path=s))

        for p, line in v.reads:
            if (rel, line) in seen_paths or "://" in p or "*" in p or not p.strip():
                continue
            if p.startswith(("/", "\\")) or re.match(r"^[A-Za-z]:", p):
                problems.append(_problem(
                    "missing_file", rel, line,
                    f"The code opens \"{p}\", a fixed location outside the project. "
                    "It won't exist on other computers.", path=p))
                continue
            if not ((root / p).exists() or (path.parent / p).exists()):
                problems.append(_problem(
                    "missing_file", rel, line,
                    f"The code opens \"{p}\", but that file isn't in the repo.", path=p))

    # ---- which app to run
    choice = None
    if candidates:
        def rank(c):
            depth = c["entry"].count("/")
            fn = c["entry"].rsplit("/", 1)[-1]
            pref = _PREFERRED_ENTRIES.index(fn) if fn in _PREFERRED_ENTRIES else len(_PREFERRED_ENTRIES)
            return (depth, pref, c["entry"])
        candidates.sort(key=rank)
        choice = candidates[0]
    elif framework_imports & {"flask", "fastapi"}:
        problems.append(_problem(
            "unsupported", None, None,
            "This project uses Flask or FastAPI, but its app isn't created at the top of a file "
            "(for example inside a create_app() function). That is not supported yet."))
    else:
        site = sites.detect(root)
        if site["kind"]:
            return _site_result(root, site, has_python=bool(first_import))
        problems.append(_problem(
            "unsupported", None, None,
            site["reason"] or
            "Couldn't find a Streamlit, Flask or FastAPI app, or a plain HTML, Vite or Create "
            "React App site. Other kinds of project are not supported yet."))

    # ---- packages
    requirements = read_requirements(root)
    if requirements is None:
        problems.append(_problem(
            "no_requirements", None, None,
            "There is no requirements.txt, so nothing says which packages to install."))
    listed = requirements or set()
    local = _local_module_names(root)
    provided_transitively = set().union(*(COMES_WITH.get(r, set()) for r in listed))
    extra_packages: list[str] = []
    guessed_packages: list[str] = []

    for top, (file, line, dotted) in sorted(first_import.items(), key=lambda kv: (kv[1][0], kv[1][1])):
        if top in STDLIB or top in local or top == "__main__":
            continue
        if top in DATABASE_IMPORTS:
            problems.append(_problem(
                "unsupported", file, line,
                f"The project uses {top}, which needs a database server. Projects that need a "
                "database are not supported yet."))
        known = KNOWN_PACKAGES.get(top)
        package = known or top
        provided = {normalize(package), normalize(top)} | ALSO_PROVIDED_BY.get(top, set())
        if provided & listed:
            continue
        if top in provided_transitively:
            notes.append(f"{file}:{line} imports {top}. It isn't in requirements.txt but gets "
                         "installed with another package there, so it works.")
            continue
        if known:
            extra_packages.append(package)
            message = (f"The project imports {top} but {package} is missing from requirements.txt. "
                       f"It will be added automatically.")
        else:
            guessed_packages.append(package)
            message = (f"The project imports {top} but it isn't in requirements.txt. The package "
                       f"is probably called {package}. That's a guess, so it won't be installed "
                       "unless you confirm it.")
        problems.append(_problem("missing_package", file, line, message,
                                 module=top, package=package, guess=not known))

    # ---- keys
    for k in keys.values():
        problems.append(_problem(
            "key", k["file"], k["line"],
            f"This project needs a key called {k['name']} ({k['where']}). You'll be asked for it "
            "before running. It is kept in memory only.", name=k["name"]))

    # What the start command needs, even if the import was skipped above (inside a try, say).
    if choice:
        needed = [choice["kind"]] + (["uvicorn"] if choice["kind"] == "fastapi" else [])
        extra_packages += [p for p in needed if p not in listed and p not in extra_packages]

    order = {"unsupported": 0, "syntax_error": 1, "missing_package": 2, "laptop_path": 3,
             "missing_file": 4, "no_requirements": 5, "key": 6}
    problems.sort(key=lambda p: (order.get(p["type"], 9), p["file"] or "", p["line"] or 0))

    result = {
        "supported": choice is not None,
        "kind": choice["kind"] if choice else None,
        "entry": choice["entry"] if choice else None,
        "app": choice["app"] if choice else None,
        "candidates": candidates,
        "problems": problems,
        "extra_packages": extra_packages,
        "guessed_packages": guessed_packages,
        "keys": [k["name"] for k in keys.values()],
        "has_requirements": requirements is not None,
        "notes": notes,
    }
    result["install_steps"] = install_steps(result)
    return result


def _site_result(root: Path, site: dict, has_python: bool) -> dict:
    """The same shape as a Python project's result. "site" holds what sites.dockerfile needs."""
    folder = root / site["folder"]
    notes = list(site["notes"])
    if has_python:
        notes.append("The repo also has Python code. Only the website is run, not that code.")
    result = {
        "supported": True,
        "kind": site["kind"],
        "entry": site["entry"],
        "app": None,
        "candidates": [],
        "problems": site["problems"],
        "extra_packages": [],
        "guessed_packages": [],
        "keys": [],
        "has_requirements": (root / "requirements.txt").is_file(),
        "notes": notes,
        "site": {"folder": site["folder"], "manager": site["manager"],
                 "has_lock": (folder / "package-lock.json").is_file(),
                 "old_webpack": site.get("old_webpack", False)},
    }
    result["install_steps"] = install_steps(result)
    return result


# ---------------------------------------------------------------- what will happen


def start_command(kind: str, entry: str, app: str | None, port: int = 8000) -> list[str]:
    """Built by us from the detected type. Never taken from the repo."""
    module = entry[:-3].replace("/", ".")
    if kind == "streamlit":
        return ["python", "-m", "streamlit", "run", entry, "--server.port", str(port),
                "--server.address", "0.0.0.0", "--server.headless", "true"]
    if kind == "flask":
        return ["python", "-m", "flask", "--app", f"{module}:{app}", "run",
                "--host", "0.0.0.0", "--port", str(port)]
    if kind == "fastapi":
        return ["python", "-m", "uvicorn", f"{module}:{app}", "--host", "0.0.0.0",
                "--port", str(port)]
    raise ValueError(f"Unsupported kind: {kind}")


def install_steps(r: dict) -> list[str]:
    if not r["supported"]:
        return []
    if r["kind"] in sites.KINDS:
        return sites.install_steps(r)
    steps = ["Copy the project into a Python 3.12 Docker container (nothing runs on this computer)."]
    if r["has_requirements"]:
        steps.append("Install the packages listed in requirements.txt.")
    if r["extra_packages"]:
        steps.append("Install packages the project forgot to list: " + ", ".join(r["extra_packages"]) + ".")
    if r["guessed_packages"]:
        steps.append("Only if you confirm them, also install these guesses: "
                     + ", ".join(r["guessed_packages"]) + ".")
    if r["keys"]:
        steps.append("Pass in the keys you type: " + ", ".join(r["keys"]) + ".")
    steps.append("Start it with: " + " ".join(start_command(r["kind"], r["entry"], r["app"])))
    steps.append("Open it in your browser.")
    return steps


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python inspect_repo.py FOLDER")
    print(json.dumps(inspect_folder(Path(sys.argv[1])), indent=2))
