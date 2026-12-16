"""Test a project on this computer, the way its recipe says to run it.

Repo Builder copies this file into a project as .repo-builder/check.py, and GitHub Actions
runs it on Windows, Mac and Linux:

    python .repo-builder/check.py

It installs packages into the Python that runs it and then runs the project's code. Run it on
GitHub or in a throwaway virtual environment, never on a stranger's project on your own
computer. Exit code 0 means pass, 1 means fail.

Uses only the standard library. recipe.py imports the recipe rules from here, so the app and
this test can't disagree about what a valid recipe is.
"""
from __future__ import annotations

import http.client
import json
import keyword
import os
import re
import signal
import socket
import subprocess
import sys
import tempfile
import time
import traceback
import urllib.error
import urllib.request
from pathlib import Path

# ---------------------------------------------------------------- recipe rules

RECIPE_NAME = "repo-builder.json"
KINDS = ("streamlit", "flask", "fastapi")
PYTHON_VERSION = "3.12"
FIELDS = ("version", "kind", "python", "entry", "app", "extra_packages", "keys")
MAX_RECIPE_BYTES = 64_000
MAX_ITEMS = 100

# A package name, optionally followed by version limits such as >=2.0,<3. Nothing else: no
# spaces, options, links, folders or shell characters.
_CLAUSE = r"(?:===|==|!=|~=|<=|>=|<|>)[A-Za-z0-9._*+!-]+"
_PACKAGE = re.compile(
    r"[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?(?:" + _CLAUSE + r"(?:," + _CLAUSE + r")*)?")
# pip would read "something.whl" as a file to install, not as a package name.
_ARCHIVES = (".whl", ".zip", ".tar", ".gz", ".tgz", ".bz2", ".xz")

_KEY = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,99}")
# The computer's own settings. A stranger's recipe must not be able to ask for these.
# Keep every name runner.py reserves in this list (a test checks it).
_SYSTEM_VARS = {"PATH", "PATHEXT", "SYSTEMROOT", "WINDIR", "COMSPEC", "HOME", "USERPROFILE",
                "APPDATA", "LOCALAPPDATA", "PROGRAMDATA", "PROGRAMFILES", "TEMP", "TMP",
                "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "ALL_PROXY", "SSL_CERT_FILE",
                "PYTHONPATH", "PYTHONHOME", "LD_PRELOAD", "LD_LIBRARY_PATH"}


class RecipeError(ValueError):
    """The recipe breaks a rule. The message says which."""


def is_package(spec) -> bool:
    return (isinstance(spec, str) and len(spec) <= 200 and bool(_PACKAGE.fullmatch(spec))
            and not spec.lower().endswith(_ARCHIVES))


def is_key_name(name) -> bool:
    if not isinstance(name, str) or not _KEY.fullmatch(name):
        return False
    upper = name.upper()
    return upper not in _SYSTEM_VARS and not upper.startswith("DOCKER")


def _check_entry(entry, kind: str) -> str:
    bad = RecipeError(
        '"entry" must be a .py file inside the project, written like "app.py" or "src/app.py".')
    if not isinstance(entry, str) or not entry.endswith(".py") or len(entry) > 300:
        raise bad
    if "\\" in entry or ":" in entry or any(ord(c) < 32 for c in entry):
        raise bad
    parts = entry.split("/")
    # "" covers a leading slash (a fixed location on one computer).
    if any(p in ("", ".", "..") or p.startswith("-") for p in parts):
        raise bad
    if kind != "streamlit":  # Flask and FastAPI import the file as a module.
        modules = parts[:-1] + [parts[-1][:-3]]
        if any(not m or "." in m for m in modules):
            raise RecipeError('For Flask and FastAPI, "entry" can\'t have extra dots in its '
                              "file or folder names.")
    return entry


def _check_list(data: dict, field: str, is_ok, what: str) -> list[str]:
    value = data.get(field, [])
    if not isinstance(value, list) or len(value) > MAX_ITEMS:
        raise RecipeError(f'"{field}" must be a list of at most {MAX_ITEMS} {what}s.')
    for item in value:
        if not is_ok(item):
            raise RecipeError(f'"{field}" contains {str(item)[:80]!r}, which is not a valid {what}.')
    return list(value)


def check_fields(data) -> dict:
    """Every rule that doesn't need the project's files. Returns a clean copy."""
    if not isinstance(data, dict):
        raise RecipeError(f"{RECIPE_NAME} must contain a JSON object ({{ ... }}).")
    unknown = sorted(str(k)[:40] for k in data if k not in FIELDS)
    if unknown:
        raise RecipeError(f"Unknown field(s) in the recipe: {', '.join(unknown[:5])}.")
    if type(data.get("version")) is not int or data["version"] != 1:
        raise RecipeError('"version" must be 1.')
    kind = data.get("kind")
    if kind not in KINDS:
        raise RecipeError('"kind" must be "streamlit", "flask" or "fastapi". Other kinds of '
                          "project are not supported yet.")
    if data.get("python") != PYTHON_VERSION:
        raise RecipeError(f'"python" must be "{PYTHON_VERSION}".')

    clean = {"version": 1, "kind": kind, "python": PYTHON_VERSION,
             "entry": _check_entry(data.get("entry"), kind)}
    if kind == "streamlit":
        if "app" in data:
            raise RecipeError('"app" is only used for Flask and FastAPI.')
    else:
        app = data.get("app")
        if not (isinstance(app, str) and app.isascii() and app.isidentifier()
                and not keyword.iskeyword(app)):
            raise RecipeError('Flask and FastAPI need "app": the name of the app variable, '
                              'such as "app".')
        clean["app"] = app
    clean["extra_packages"] = _check_list(data, "extra_packages", is_package, "package name")
    clean["keys"] = _check_list(data, "keys", is_key_name, "key name")
    return clean


def _is_inside(path: Path, root: Path) -> bool:
    """True if path, after following every link, is still inside root."""
    try:
        return path.resolve().is_relative_to(root.resolve())
    except (OSError, RuntimeError, ValueError):
        return False


def validate(data, folder) -> dict:
    """check_fields, plus: the entry file exists inside the project."""
    recipe = check_fields(data)
    root = Path(folder)
    path = root / recipe["entry"]
    try:
        exists = path.is_file()
    except (OSError, ValueError):
        exists = False
    if not exists:
        raise RecipeError(f'The recipe\'s "entry" file {recipe["entry"]!r} isn\'t in the project.')
    if not _is_inside(path, root):
        raise RecipeError(f'The recipe\'s "entry" file {recipe["entry"]!r} is a link that leads '
                          "outside the project.")
    return recipe


def _no_duplicates(pairs):
    data = dict(pairs)
    if len(data) != len(pairs):
        raise RecipeError(f"{RECIPE_NAME} has the same field twice.")
    return data


def read_recipe(folder) -> dict | None:
    """The project's checked recipe, or None if it has no recipe file."""
    root = Path(folder)
    path = root / RECIPE_NAME
    if not os.path.lexists(path):
        return None
    if not _is_inside(path, root) or not path.is_file():
        raise RecipeError(f"{RECIPE_NAME} must be a normal file inside the project.")
    with path.open("rb") as f:
        raw = f.read(MAX_RECIPE_BYTES + 1)
    if len(raw) > MAX_RECIPE_BYTES:
        raise RecipeError(f"{RECIPE_NAME} is too big to be a recipe.")
    try:
        data = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_no_duplicates)
    except RecipeError:
        raise
    except (ValueError, RecursionError):
        raise RecipeError(f"{RECIPE_NAME} is not valid JSON (save it as UTF-8).")
    return validate(data, root)


# ---------------------------------------------------------------- running the app

START_TIMEOUT = 60
APPTEST_TIMEOUT = 90

# A Streamlit page loads even when its script has crashed, so run the script once as well.
_APPTEST = """
import os, sys
from streamlit.testing.v1 import AppTest

path, keys = sys.argv[1], sys.argv[2:]
at = AppTest.from_file(path, default_timeout=30)
if not os.path.exists(os.path.join(".streamlit", "secrets.toml")):
    for key in keys:
        at.secrets[key] = os.environ[key]
at.run()
for e in at.exception:
    print(e.message)
sys.stdout.flush()
os._exit(1 if at.exception else 0)
"""


class CheckFailed(Exception):
    """The project doesn't work here. The message says why."""


def start_command(recipe: dict, port: int) -> list[str]:
    """Built by us from the checked fields. The same command Repo Builder uses in Docker,
    but with this Python and only reachable from this computer."""
    kind, entry = recipe["kind"], recipe["entry"]
    if kind == "streamlit":
        return [sys.executable, "-m", "streamlit", "run", entry, "--server.port", str(port),
                "--server.address", "127.0.0.1", "--server.headless", "true"]
    target = f"{entry[:-3].replace('/', '.')}:{recipe['app']}"
    if kind == "flask":
        return [sys.executable, "-m", "flask", "--app", target, "run",
                "--host", "127.0.0.1", "--port", str(port)]
    if kind == "fastapi":
        return [sys.executable, "-m", "uvicorn", target, "--host", "127.0.0.1",
                "--port", str(port)]
    raise RecipeError(f"Unsupported kind: {kind}")


def app_environment(keys: list[str]) -> dict[str, str]:
    env = dict(os.environ)
    # Without this, printing a symbol like ₹ to our log file crashes the app on Windows only.
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUNBUFFERED"] = "1"
    env["STREAMLIT_BROWSER_GATHER_USAGE_STATS"] = "false"
    for name in keys:
        if not env.get(name):
            env[name] = "placeholder"
    return env


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def install(root: Path, recipe: dict) -> None:
    steps = []
    if (root / "requirements.txt").is_file():
        steps.append(("requirements.txt", ["-r", "requirements.txt"]))
    if recipe["extra_packages"]:
        steps.append(("the recipe's extra_packages", recipe["extra_packages"]))
    for what, args in steps:
        print(f"Installing {what} ...", flush=True)
        command = [sys.executable, "-m", "pip", "install", "--disable-pip-version-check", *args]
        if subprocess.call(command, cwd=root, stdin=subprocess.DEVNULL):
            raise CheckFailed(f"pip couldn't install {what} on this system. Its error is above.")


class ProcessTree:
    """A child process that can be stopped together with everything it started."""

    def __init__(self, command: list[str], **popen_options):
        self._job = None
        if os.name == "nt":
            # A Windows "job" keeps track of grandchildren even after their parent has exited.
            import ctypes
            from ctypes import wintypes

            k = self._kernel = ctypes.WinDLL("kernel32", use_last_error=True)
            k.CreateJobObjectW.restype = wintypes.HANDLE
            k.CreateJobObjectW.argtypes = [wintypes.LPVOID, wintypes.LPCWSTR]
            k.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
            k.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
            k.CloseHandle.argtypes = [wintypes.HANDLE]
            job = k.CreateJobObjectW(None, None)
            self.proc = subprocess.Popen(command, **popen_options)
            if job and k.AssignProcessToJobObject(job, int(self.proc._handle)):
                self._job = job
        else:
            self.proc = subprocess.Popen(command, start_new_session=True, **popen_options)

    def kill(self) -> None:
        if os.name == "nt":
            if self.proc.poll() is None:
                subprocess.run(["taskkill", "/F", "/T", "/PID", str(self.proc.pid)],
                               capture_output=True)
            if self._job:
                self._kernel.TerminateJobObject(self._job, 1)
                self._kernel.CloseHandle(self._job)
                self._job = None
        else:
            for sig in (signal.SIGTERM, signal.SIGKILL):
                try:
                    os.killpg(self.proc.pid, sig)
                except OSError:  # the whole group has already gone
                    break
                try:
                    self.proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    pass
        try:
            self.proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.proc.kill()


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None  # a redirect is an answer; don't follow it to another website


def wait_until_responds(tree: ProcessTree, url: str, timeout: float = START_TIMEOUT) -> int:
    """Ask for the home page until it answers. Returns the HTTP status."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect)
    deadline = time.monotonic() + timeout
    while True:
        code = tree.proc.poll()
        if code is not None:
            raise CheckFailed(f"The app stopped by itself (exit code {code}) before it answered.")
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise CheckFailed(f"The app didn't answer within {timeout:g} seconds.")
        try:
            with opener.open(url, timeout=max(remaining, 1)) as response:
                status = response.status
        except urllib.error.HTTPError as e:
            status = e.code
        except (OSError, http.client.HTTPException):
            time.sleep(0.5)
            continue
        if status >= 500:
            raise CheckFailed(f"The app started, but its home page returns error {status}.")
        return status


def _tail(path: Path, limit: int = 4000) -> str:
    return path.read_bytes()[-limit:].decode("utf-8", errors="replace").strip()


def _show(title: str, output: str) -> None:
    if output:
        print(f"----- {title} -----\n{output}\n----- end -----", flush=True)


def check_server(root: Path, recipe: dict, env: dict, logs: Path) -> None:
    port = free_port()
    command = start_command(recipe, port)
    print("Starting: " + " ".join(command[1:]), flush=True)
    log = logs / "app.log"
    with log.open("wb") as out:
        tree = ProcessTree(command, cwd=root, env=env, stdin=subprocess.DEVNULL,
                           stdout=out, stderr=subprocess.STDOUT)
        try:
            status = wait_until_responds(tree, f"http://127.0.0.1:{port}/")
        except CheckFailed:
            tree.kill()
            _show("what the app printed", _tail(log))
            raise
        finally:
            tree.kill()
    print(f"The app answered with status {status}.", flush=True)


def check_streamlit_script(root: Path, recipe: dict, env: dict, logs: Path) -> None:
    print("Running the Streamlit script once ...", flush=True)
    command = [sys.executable, "-c", _APPTEST, str(root / recipe["entry"]), *recipe["keys"]]
    log = logs / "apptest.log"
    with log.open("wb") as out:
        tree = ProcessTree(command, cwd=root, env=env, stdin=subprocess.DEVNULL,
                           stdout=out, stderr=subprocess.STDOUT)
        try:
            code = tree.proc.wait(timeout=APPTEST_TIMEOUT)
        except subprocess.TimeoutExpired:
            raise CheckFailed(f"The Streamlit script didn't finish within {APPTEST_TIMEOUT} seconds.")
        finally:
            tree.kill()
    if code:
        output = _tail(log)
        _show("what the script printed", output)
        last = output.splitlines()[-1][:300] if output else f"exit code {code}"
        raise CheckFailed(f"The page loads, but the script crashes: {last}")


def check(folder) -> None:
    """Install, start and test the project. Raises RecipeError or CheckFailed."""
    root = Path(folder).resolve()
    recipe = read_recipe(root)
    if recipe is None:
        raise RecipeError(f"There is no {RECIPE_NAME} in the top folder of the project.")
    running = "{}.{}".format(*sys.version_info[:2])
    print(f"Testing a {recipe['kind']} app with Python {running} on {sys.platform}.", flush=True)
    install(root, recipe)
    env = app_environment(recipe["keys"])
    # ignore_cleanup_errors: Windows may hold a log file open for a moment after a kill.
    with tempfile.TemporaryDirectory(prefix="rb-check-", ignore_cleanup_errors=True) as logs:
        check_server(root, recipe, env, Path(logs))
        if recipe["kind"] == "streamlit":
            check_streamlit_script(root, recipe, env, Path(logs))


def project_folder(argv: list[str]) -> Path:
    if argv:
        return Path(argv[0])
    here = Path(__file__).resolve().parent
    return here.parent if here.name == ".repo-builder" else Path.cwd()


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    try:
        check(project_folder(sys.argv[1:] if argv is None else argv))
    except (RecipeError, CheckFailed) as e:
        print(f"FAIL: {e}", flush=True)
        return 1
    except KeyboardInterrupt:
        print("FAIL: the check was interrupted.", flush=True)
        return 1
    except Exception as e:  # always end with a readable reason
        traceback.print_exc()
        print(f"FAIL: the check itself hit an error: {e}", flush=True)
        return 1
    print("PASS: the project installs, starts and responds on this system.", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
