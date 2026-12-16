"""Stage 2: build the inspected repo into a Docker image and run it with limits.

A stranger's code runs only inside Docker. The Dockerfile and the start command are
written here from the inspection result; nothing in the repo decides what runs.
Key values are passed to `docker run` through its environment as bare `-e NAME`
flags, so they never appear in the command, the image, the log or the job JSON.
Streamlit apps also get them as Streamlit secrets: a secrets.toml is streamed into the
container (not the image) through stdin before it starts.
"""
from __future__ import annotations

import http.client
import io
import json
import os
import re
import shutil
import socket
import subprocess
import tarfile
import tempfile
import threading
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

import check  # the package and key rules recipes use too
import inspect_repo
import sites

BASE_IMAGE = "python:3.12-slim"
CONTAINER_PORT = 8000
MAX_REBUILDS = 3            # extra builds after adding a missing package
START_TIMEOUT = 60          # seconds to wait for the web address to answer
BUILD_TIMEOUT = 15 * 60
APPTEST_TIMEOUT = 90
MAX_LOG_LINES = 600
MAX_LINE_CHARS = 2000

# Import name -> package, for packages we add on our own after a failed start.
# The Stage 1 alias list plus the frameworks we know how to start.
AUTO_PACKAGES = {**inspect_repo.KNOWN_PACKAGES, "streamlit": "streamlit", "flask": "flask",
                 "fastapi": "fastapi", "uvicorn": "uvicorn"}

# Names the docker command itself (or Windows) reads from its environment. A key with one
# of these names would change how our own docker call behaves, so it is refused.
_RESERVED_KEYS = {"PATH", "PATHEXT", "SYSTEMROOT", "WINDIR", "COMSPEC", "HOME", "USERPROFILE",
                  "APPDATA", "LOCALAPPDATA", "PROGRAMDATA", "PROGRAMFILES", "TEMP", "TMP",
                  "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "ALL_PROXY", "SSL_CERT_FILE"}

DOCKER_DOWN = "Open Docker Desktop and try again."


# ---------------------------------------------------------------- the Dockerfile


def check_package_name(spec: str) -> str:
    """A package name with optional version limits (pandas>=2,<3), as check.py allows."""
    if not check.is_package(spec):
        raise ValueError(f"Not a valid package name: {str(spec)[:80]!r}")
    return spec


def package_name(spec: str) -> str:
    """"pandas>=2" -> "pandas" (normalized), to tell whether a package is already listed."""
    return inspect_repo.normalize(re.match(r"[A-Za-z0-9._-]+", spec).group(0))


def check_key_name(name: str) -> str:
    if not isinstance(name, str) or not check._KEY.fullmatch(name):
        raise ValueError(f"Not a valid key name: {str(name)[:80]!r}")
    if name.upper() in _RESERVED_KEYS or not check.is_key_name(name):
        raise ValueError(f"The key name {name} is reserved and can't be passed in.")
    return name


def dockerfile(inspection: dict, extra_packages: list[str]) -> str:
    """The Dockerfile for an inspected repo. The CMD comes from start_command, never the repo."""
    if not inspection.get("supported"):
        raise ValueError("This project is not supported yet.")
    if inspection["kind"] in sites.KINDS:
        return sites.dockerfile(inspection, CONTAINER_PORT)
    cmd = inspect_repo.start_command(inspection["kind"], inspection["entry"], inspection["app"],
                                     CONTAINER_PORT)
    lines = [f"FROM {BASE_IMAGE}", "WORKDIR /app", "COPY . ."]
    if inspection.get("has_requirements"):
        lines.append("RUN pip install --no-cache-dir -r requirements.txt")
    packages = [check_package_name(p) for p in extra_packages]
    if packages:
        # Exec form: no shell reads this line, so ">" in "pandas>=2" can't be a redirect.
        lines.append("RUN " + json.dumps(["pip", "install", "--no-cache-dir", *packages]))
    lines.append("CMD " + json.dumps(cmd))
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------- docker commands


def build_args(dockerfile_path: str | Path, image: str, context: str | Path) -> list[str]:
    return ["docker", "build", "--progress=plain", "-f", str(dockerfile_path), "-t", image,
            str(context)]


def run_args(container: str, image: str, host_port: int, key_names: list[str],
             create: bool = False) -> list[str]:
    """docker run with every limit from the spec. Keys are bare names: the values travel in
    the subprocess environment, never on the command line. create=True makes the same
    container without starting it (`docker create`), so secrets can be copied in first."""
    start = ["docker", "create"] if create else ["docker", "run", "-d"]
    args = [*start, "--name", container,
            "-p", f"127.0.0.1:{host_port}:{CONTAINER_PORT}",
            "--memory", "2g", "--cpus", "2", "--pids-limit", "256",
            "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
            "--label", "repo-builder=1"]
    for name in key_names:
        args += ["-e", check_key_name(name)]
    args.append(image)
    return args


def run_env(keys: dict[str, str]) -> dict[str, str]:
    """Environment for the docker run call: ours plus the key values the user typed."""
    env = dict(os.environ)
    env.update({check_key_name(k): v for k, v in keys.items()})
    return env


def secrets_toml(keys: dict[str, str]) -> bytes:
    """secrets.toml text for st.secrets. JSON strings are valid TOML basic strings."""
    return "".join(f"{check_key_name(k)} = {json.dumps(v, ensure_ascii=False)}\n"
                   for k, v in keys.items()).encode("utf-8")


def secrets_tar(keys: dict[str, str]) -> bytes:
    """A tar holding .streamlit/secrets.toml, built in memory for `docker cp -`."""
    data = secrets_toml(keys)
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        folder = tarfile.TarInfo(".streamlit")
        folder.type, folder.mode = tarfile.DIRTYPE, 0o755
        tar.addfile(folder)
        info = tarfile.TarInfo(".streamlit/secrets.toml")
        info.size, info.mode = len(data), 0o600
        tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def copy_secrets_args(container: str) -> list[str]:
    """Extracts a tar from stdin into /app: values never touch the command line or disk."""
    return ["docker", "cp", "-", f"{container}:/app"]


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _docker(args: list[str], timeout: float = 60, env: dict | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace",
                          timeout=timeout, env=env)


def docker_ok() -> bool:
    """True when the docker command exists and Docker Desktop is running. For /health."""
    try:
        return _docker(["docker", "version", "--format", "{{.Server.Version}}"], timeout=15).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


# ---------------------------------------------------------------- the Streamlit check

# Runs inside the container with `docker exec`. Our text, never the repo's.
# Exit codes: 0 no exceptions, 1 the script raised, 3 AppTest isn't available, 4 the check
# itself couldn't finish (for example a slow script hit the timeout).
APPTEST_SCRIPT = """\
import sys
try:
    from streamlit.testing.v1 import AppTest
except Exception as e:
    print("APPTEST-UNAVAILABLE", e)
    sys.exit(3)
import os
try:
    at = AppTest.from_file(sys.argv[1], default_timeout=30)
    if not os.path.exists(os.path.join(".streamlit", "secrets.toml")):
        for key in sys.argv[2:]:
            if key in os.environ:
                at.secrets[key] = os.environ[key]
    at.run()
except Exception as e:
    print("APPTEST-ERROR", type(e).__name__, e)
    sys.exit(4)
for e in at.exception:
    kind = getattr(getattr(e, "proto", None), "type", "") or "Exception"
    print(kind + ": " + e.message)
sys.exit(1 if at.exception else 0)
"""


def apptest_args(container: str, entry: str, key_names: list[str] = ()) -> list[str]:
    """Key names only: the values are already in the container's environment."""
    return ["docker", "exec", container, "python", "-c", APPTEST_SCRIPT, entry,
            *[check_key_name(k) for k in key_names]]


# ---------------------------------------------------------------- explaining errors

_NO_MODULE = re.compile(r"No module named '([A-Za-z0-9_.]+)'")
_NO_FILE = re.compile(r"(?:FileNotFoundError|No such file or directory)(?:[^\n']*'([^'\n]+)')?")
_KEY_ERROR = re.compile(r"KeyError: '([^'\n]+)'")
_SECRET = re.compile(r"st\.secrets has no key \"([^\"\n]+)\"|st\.secrets has no attribute \"([^\"\n]+)\"")
_NO_SECRETS = re.compile(r"No secrets found|StreamlitSecretNotFoundError")
_NO_DIST = re.compile(r"No matching distribution found for ([^\s]+)")
_DOCKER_DOWN = re.compile(r"Cannot connect to the Docker daemon|failed to connect to the docker API|"
                          r"error during connect|pipe/docker_engine|dockerDesktopLinuxEngine", re.I)
_LAST_ERROR = re.compile(r"^\s*([A-Za-z_][\w.]*(?:Error|Exception)):\s*(.*)$", re.M)


def missing_module(text: str) -> str | None:
    """Top-level name from the first "No module named 'x'" in the log."""
    m = _NO_MODULE.search(text)
    return m.group(1).split(".")[0] if m else None


def _where(inspection: dict | None, path: str | None) -> str:
    """" (app.py, line 10)" when Stage 1 already found where the code opens this file."""
    if not inspection or not path:
        return ""
    for p in inspection.get("problems", []):
        if p.get("path") == path and p.get("file"):
            return f" ({p['file']}, line {p['line']})"
    return ""


def explain(text: str, inspection: dict | None = None) -> str | None:
    """Plain-English reason for the error in a log, or None if we don't recognise it."""
    if _DOCKER_DOWN.search(text):
        return DOCKER_DOWN
    if inspection and inspection.get("kind") in sites.KINDS:
        return sites.explain(text)
    m = _NO_DIST.search(text)
    if m:
        return (f"This package version doesn't exist for this Python version (3.12): {m.group(1)}. "
                "Change it in requirements.txt.")
    mod = missing_module(text)
    if mod:
        package = AUTO_PACKAGES.get(mod)
        hint = f" (the package is called {package})" if package and package != mod else ""
        return f"The project uses {mod} but doesn't list it in requirements.txt{hint}."
    m = _NO_FILE.search(text)
    if m:
        path = m.group(1)
        if not path:
            return "The project opens a file that isn't in the repo."
        laptop = " It only exists on the developer's computer." if inspect_repo._LAPTOP_PATH.match(path) else ""
        return f"The project opens a file that isn't in the repo: {path}{_where(inspection, path)}.{laptop}"
    m = _SECRET.search(text)
    if m:
        return (f"This project needs a key called {m.group(1) or m.group(2)} (a Streamlit secret). "
                "Type it in and run again.")
    if _NO_SECRETS.search(text):
        names = ", ".join((inspection or {}).get("keys", []))
        return ("This project reads its keys through Streamlit secrets (st.secrets)"
                + (f": {names}" if names else "") + ". Type them in and run again.")
    m = _KEY_ERROR.search(text)
    if m:
        name = m.group(1)
        known = set((inspection or {}).get("keys", []))
        if name in known or re.fullmatch(r"[A-Z][A-Z0-9_]*", name):
            return f"This project needs a key called {name}. Type it in and run again."
    return None


def last_error_line(text: str) -> str | None:
    found = _LAST_ERROR.findall(text)
    if not found:
        return None
    kind, msg = found[-1]
    return f"{kind}: {msg}".strip()


# ---------------------------------------------------------------- jobs


class Job:
    """One Run click. Everything the page sees comes from to_dict(); key values never do."""

    def __init__(self, inspection: dict, keys: dict[str, str], confirmed_packages: list[str]):
        self.id = uuid.uuid4().hex[:12]
        self.inspection = inspection
        self.kind = inspection["kind"]
        self.image = f"rb-image-{self.id}"
        self.container = f"rb-{self.id}"
        self.state = "queued"          # queued, building, starting, checking, running, failed, stopped
        self.step = "Waiting to start"
        self.url: str | None = None
        self.error: str | None = None
        self.added_packages: list[str] = []
        self.attempts = 0
        self._log: list[str] = []
        self._keys = dict(keys)        # in memory only; never logged or returned
        self._confirmed = list(confirmed_packages)
        self._lock = threading.Lock()
        self._proc: subprocess.Popen | None = None
        self._tmp = Path(tempfile.mkdtemp(prefix="rb-job-"))
        self.stopped = False
        self.thread: threading.Thread | None = None

    # -- state the page reads
    def redact(self, text: str) -> str:
        for value in self._keys.values():
            if value:
                text = text.replace(value, "[hidden key]")
        return text

    def log(self, text: str) -> None:
        lines = [self.redact(line)[:MAX_LINE_CHARS] for line in text.rstrip("\n").splitlines()]
        with self._lock:
            self._log.extend(lines)
            del self._log[:-MAX_LOG_LINES]

    def set_step(self, state: str, step: str) -> None:
        if self.stopped and state != "stopped":
            return  # Stop was clicked; don't let the worker move the job on
        with self._lock:
            self.state, self.step = state, step
        self.log(f"--- {step}")

    def to_dict(self) -> dict:
        with self._lock:
            return {
                "id": self.id,
                "kind": self.kind,
                "state": self.state,
                "step": self.step,
                "log": "\n".join(self._log),
                "url": self.url,
                "error": self.error,
                "added_packages": list(self.added_packages),
                "attempts": self.attempts,
            }

    @property
    def active(self) -> bool:
        return self.state not in ("failed", "stopped")

    # -- running commands
    def _stream(self, args: list[str], timeout: float) -> tuple[int, str]:
        """Run a command, copying its output into the log line by line.
        Returns the exit code and the last lines of output."""
        self.log("$ " + " ".join(args))
        proc = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                encoding="utf-8", errors="replace")
        self._proc = proc
        timer = threading.Timer(timeout, proc.kill)
        timer.start()
        tail: list[str] = []
        try:
            for line in proc.stdout:
                self.log(line)
                tail.append(line)
                del tail[:-300]
            return proc.wait(), "".join(tail)
        finally:
            timer.cancel()
            self._proc = None

    def _remove_container(self) -> None:
        try:
            _docker(["docker", "rm", "-f", self.container], timeout=60)
        except (OSError, subprocess.TimeoutExpired):
            pass

    def cleanup(self) -> None:
        """Remove the container and the image. Safe to call more than once."""
        self._remove_container()
        try:
            _docker(["docker", "rmi", "-f", self.image], timeout=120)
        except (OSError, subprocess.TimeoutExpired):
            pass
        if self._tmp.exists():
            inspect_repo.remove_tree(self._tmp)

    # -- the stages
    def fail(self, error: str, detail: str = "") -> None:
        if self.stopped:
            return
        self.error = self.redact(error)
        if detail:
            self.log(detail)
        self.set_step("failed", "Stopped with an error")
        self.cleanup()

    def run(self, folder: Path) -> None:
        try:
            self._run(folder)
        except Exception as e:  # never leave a job stuck in "building"
            if not self.stopped:
                self.fail("Something went wrong inside Repo Builder: " + self.redact(str(e)))
        finally:
            # The container already has the values; nothing logs from here on.
            self._keys.clear()

    def _run(self, folder: Path) -> None:
        self.folder = Path(folder)
        if not docker_ok():
            self.fail(DOCKER_DOWN)
            return
        extras = list(dict.fromkeys(self.inspection.get("extra_packages", []) + self._confirmed))
        self.added_packages = list(extras)
        dockerfile_path = self._tmp / "Dockerfile"

        for attempt in range(MAX_REBUILDS + 1):
            if self.stopped:
                return
            self.attempts = attempt + 1
            # ---- build
            text = dockerfile(self.inspection, extras)
            dockerfile_path.write_text(text, encoding="utf-8")
            doing = {"static": "Copying the site", "vite": "Installing packages and building the site",
                     "cra": "Installing packages and building the site"}.get(self.kind, "Installing packages")
            self.set_step("building", doing + (f" (try {attempt + 1})" if attempt else ""))
            self.log(text)
            code, out = self._stream(build_args(dockerfile_path, self.image, folder), BUILD_TIMEOUT)
            if self.stopped:
                return
            if code != 0:
                self.fail(explain(out, self.inspection) or
                          "Installing the project's packages failed. The log below shows why.")
                return

            # ---- start
            self._remove_container()
            port = free_port()
            self.set_step("starting", "Starting the app")
            proc = self._start_container(port)
            if self.stopped:
                self.cleanup()
                return
            if proc.returncode != 0:
                self.fail(explain(proc.stderr, self.inspection) or "Docker couldn't start the app.",
                          proc.stderr)
                return

            # ---- check
            self.set_step("checking", "Waiting for the app to answer")
            outcome, output = self._wait_for_web(port)
            if outcome == "up" and self.kind == "streamlit":
                self.set_step("checking", "Running the app's script once to catch errors")
                outcome, output = self._apptest()
            if self.stopped:
                self.cleanup()
                return
            if outcome == "up":
                self.url = f"http://127.0.0.1:{port}"
                self.set_step("running", "Running")
                return

            # ---- a known package missing? add it and rebuild
            mod = missing_module(output)
            package = AUTO_PACKAGES.get(mod) if mod else None
            if package and package_name(package) not in {package_name(e) for e in extras} \
                    and attempt < MAX_REBUILDS:
                extras.append(package)
                self.added_packages.append(package)
                self.log(f"The project needs {package} but doesn't list it. Adding it and building again.")
                self._remove_container()
                continue

            if outcome == "timeout":
                reason = explain(output, self.inspection) or (
                    f"The app didn't answer within {START_TIMEOUT} seconds.")
            else:
                reason = explain(output, self.inspection)
                if not reason:
                    last = last_error_line(output)
                    reason = "The app stopped with an error" + (f": {last}" if last else ".")
            self.fail(reason)
            return

    def _start_container(self, port: int) -> subprocess.CompletedProcess:
        """docker run -d; for Streamlit with keys: docker create, copy secrets in, docker start."""
        names = list(self._keys)
        streamlit_secrets = self.kind == "streamlit" and names and not (
            self.folder / ".streamlit" / "secrets.toml").exists()
        args = run_args(self.container, self.image, port, names, create=bool(streamlit_secrets))
        self.log("$ " + " ".join(args))
        proc = _docker(args, timeout=120, env=run_env(self._keys))
        if proc.returncode != 0 or not streamlit_secrets:
            return proc
        self.log("$ " + " ".join(copy_secrets_args(self.container))
                 + "   (secrets.toml with " + ", ".join(names) + ", sent through stdin)")
        cp = subprocess.run(copy_secrets_args(self.container), input=secrets_tar(self._keys),
                            capture_output=True, timeout=60)
        if cp.returncode != 0:
            err = cp.stderr.decode("utf-8", "replace")
            return subprocess.CompletedProcess(cp.args, cp.returncode, "", err)
        self.log("$ docker start " + self.container)
        return _docker(["docker", "start", self.container], timeout=120)

    def _container_logs(self) -> str:
        try:
            p = subprocess.run(["docker", "logs", "--tail", "200", self.container], capture_output=True,
                               text=True, encoding="utf-8", errors="replace", timeout=30)
            return p.stdout + p.stderr
        except (OSError, subprocess.TimeoutExpired):
            return ""

    def _running(self) -> bool:
        try:
            p = _docker(["docker", "inspect", "-f", "{{.State.Running}}", self.container], timeout=30)
            return p.stdout.strip() == "true"
        except (OSError, subprocess.TimeoutExpired):
            return False

    def _wait_for_web(self, port: int) -> tuple[str, str]:
        """Poll the address every second for up to START_TIMEOUT seconds.

        Returns ("up", "") or ("crashed" | "timeout", container log)."""
        url = f"http://127.0.0.1:{port}/"
        deadline = time.monotonic() + START_TIMEOUT
        while time.monotonic() < deadline:
            if self.stopped:
                return "stopped", ""
            status = http_status(url)
            if status is not None and status < 500:
                return "up", ""
            if status is not None or not self._running():
                time.sleep(1)  # let the last lines reach the log
                logs = self._container_logs()
                self.log(logs)
                return "crashed", logs
            time.sleep(1)
        logs = self._container_logs()
        self.log(logs)
        return "timeout", logs

    def _apptest(self) -> tuple[str, str]:
        args = apptest_args(self.container, self.inspection["entry"], list(self._keys))
        self.log("$ docker exec " + self.container + " python -c <Streamlit check> " + self.inspection["entry"])
        try:
            p = _docker(args, timeout=APPTEST_TIMEOUT)
        except subprocess.TimeoutExpired:
            self.log("The Streamlit check took too long, so it was skipped.")
            return "up", ""
        out = (p.stdout + p.stderr).strip()
        if out:
            self.log(out)
        if p.returncode == 1:
            return "crashed", out
        if p.returncode != 0:
            self.log("The Streamlit check couldn't finish, so only the web address was checked.")
        return "up", ""


def http_status(url: str) -> int | None:
    """Status code from the address, or None if nothing answered."""
    try:
        with urllib.request.urlopen(url, timeout=3) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code
    except (OSError, http.client.HTTPException, ValueError):
        return None


# ---------------------------------------------------------------- the job list

JOBS: dict[str, Job] = {}
MAX_ACTIVE_JOBS = 3


class JobError(Exception):
    pass


def start_job(inspection: dict, folder: Path, keys: dict[str, str] | None = None,
              confirmed_packages: list[str] | None = None) -> Job:
    """Check the request, then build and run in a background thread."""
    if not inspection.get("supported"):
        raise JobError("This project is not supported yet, so it can't be run.")
    keys = {k: v for k, v in (keys or {}).items() if v}
    allowed = set(inspection.get("keys", []))
    for name, value in keys.items():
        if name not in allowed:
            raise JobError(f"{name} isn't a key this project reads.")
        try:
            check_key_name(name)
        except ValueError as e:
            raise JobError(str(e))
        if not isinstance(value, str) or len(value) > 4096 or "\x00" in value or "\n" in value:
            raise JobError(f"The value for {name} isn't valid (one line, at most 4096 characters).")
    confirmed = list(confirmed_packages or [])
    guesses = set(inspection.get("guessed_packages", []))
    for p in confirmed:
        if p not in guesses:
            raise JobError(f"{p} isn't one of the guessed packages.")
        check_package_name(p)
    if sum(j.active for j in JOBS.values()) >= MAX_ACTIVE_JOBS:
        raise JobError(f"{MAX_ACTIVE_JOBS} apps are already running. Stop one first.")

    job = Job(inspection, keys, confirmed)
    JOBS[job.id] = job
    job.thread = threading.Thread(target=job.run, args=(Path(folder),), daemon=True,
                                  name=f"rb-job-{job.id}")
    job.thread.start()
    return job


def stop_job(job_id: str) -> Job | None:
    """Stop the build or the app, then remove its container and image."""
    job = JOBS.get(job_id)
    if job is None:
        return None
    job.stopped = True
    proc = job._proc
    if proc is not None:
        try:
            proc.kill()
        except OSError:
            pass
    job.cleanup()
    job._keys.clear()
    if job.state != "failed":
        job.url = None
        job.set_step("stopped", "Stopped and removed")
    return job


def stop_all() -> None:
    for job_id in list(JOBS):
        stop_job(job_id)
