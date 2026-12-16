"""Stage 3: the files a developer adds to their repo, and GitHub's test results for them.

Results come only from GitHub (read with its command-line tool, gh), never from the repo,
so nobody can type in a fake pass.
"""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import check
import inspect_repo

WORKFLOW_FILE = "repo-builder.yml"
WORKFLOW_PATH = f".github/workflows/{WORKFLOW_FILE}"
CHECK_PATH = ".repo-builder/check.py"
OSES = ("windows", "macos", "linux")
GH_TIMEOUT = 20

_WORKFLOW = """\
name: repo-builder
on: [push, workflow_dispatch]
permissions:
  contents: read
jobs:
  check:
    name: ${{ matrix.os }}
    runs-on: ${{ matrix.os }}
    timeout-minutes: 10
    strategy:
      fail-fast: false
      matrix:
        os: [windows-latest, macos-latest, ubuntu-latest]
    steps:
      - uses: actions/checkout@v7
      - uses: actions/setup-python@v7
        with:
          python-version: "3.12"
      - run: python .repo-builder/check.py
"""

# How the job names above start -> our name for that system.
_JOB_PREFIXES = {"windows": "windows", "macos": "macos", "ubuntu": "linux"}


# ---------------------------------------------------------------- the three files


def workflow_yaml() -> str:
    return _WORKFLOW


def developer_files(recipe: dict) -> dict[str, str]:
    """{path inside the developer's repo: file text}. Raises RecipeError on a bad recipe."""
    clean = check.check_fields(recipe)
    return {
        check.RECIPE_NAME: json.dumps(clean, indent=2) + "\n",
        CHECK_PATH: Path(__file__).with_name("check.py").read_text(encoding="utf-8"),
        WORKFLOW_PATH: workflow_yaml(),
    }


# ---------------------------------------------------------------- reading GitHub's answers


def parse_runs(data) -> dict | None:
    """The latest run from the .../runs?per_page=1 answer, or None if there are no runs."""
    try:
        runs = data["workflow_runs"]
        if not runs:
            return None
        run = runs[0]
        return {"id": int(run["id"]), "status": run["status"], "conclusion": run.get("conclusion"),
                "url": run["html_url"], "commit": run.get("head_sha")}
    except (KeyError, IndexError, TypeError, ValueError, AttributeError):
        raise ValueError("GitHub's list of test runs wasn't in the expected shape.")


def _state(status, conclusion) -> str:
    if status == "completed":
        return "pass" if conclusion == "success" else "fail"  # cancelled, timed out, skipped
    return "running" if status == "in_progress" else "queued"


def parse_jobs(data, run: dict) -> dict[str, str | None]:
    """{"windows"|"macos"|"linux": "pass"|"fail"|"running"|"queued"|None}.

    None means the run is over and GitHub has no result for that system.
    """
    missing = None if run["status"] == "completed" else "queued"
    results: dict[str, str | None] = dict.fromkeys(OSES, missing)
    try:
        for job in data["jobs"]:
            for prefix, system in _JOB_PREFIXES.items():
                if job["name"].lower().startswith(prefix):
                    results[system] = _state(job["status"], job.get("conclusion"))
    except (KeyError, TypeError, AttributeError):
        raise ValueError("GitHub's list of test jobs wasn't in the expected shape.")
    return results


def explain_gh_error(returncode: int, stderr: str) -> str:
    text = (stderr or "").lower()
    if returncode == 4 or "gh auth login" in text or "http 401" in text or "bad credentials" in text:
        return "GitHub's command-line tool (gh) isn't logged in. Run: gh auth login"
    if "http 404" in text:
        return ("No repo-builder tests found on GitHub. Add the three files to the repo and "
                "push, and check that the repo exists and is public.")
    if "rate limit" in text:
        return "GitHub is limiting requests right now. Try again in a few minutes."
    if "error connecting" in text or "dial tcp" in text or "no such host" in text:
        return "Couldn't reach GitHub. Check the internet connection."
    return "gh couldn't read the results: " + ((stderr or "").strip()[-300:] or f"exit code {returncode}")


class _GhError(Exception):
    pass


def _gh_api(path: str):
    command = ["gh", "api", "--hostname", "github.com", path]
    try:
        proc = subprocess.run(command, capture_output=True, timeout=GH_TIMEOUT, encoding="utf-8",
                              errors="replace", stdin=subprocess.DEVNULL,
                              env={**os.environ, "GH_PROMPT_DISABLED": "1"})
    except FileNotFoundError:
        raise _GhError("GitHub's command-line tool (gh) isn't installed. Install it from "
                       "https://cli.github.com, then run: gh auth login")
    except subprocess.TimeoutExpired:
        raise _GhError("GitHub took too long to answer. Try again.")
    except OSError as e:
        raise _GhError(f"Couldn't start gh: {e}")
    if proc.returncode != 0:
        raise _GhError(explain_gh_error(proc.returncode, proc.stderr))
    try:
        return json.loads(proc.stdout)
    except ValueError:
        raise _GhError("gh's answer wasn't readable.")


def latest_results(owner: str, name: str) -> dict:
    """The newest test run for owner/name. Never raises; problems go in "error".

    {"error": str | None, "run_url": str | None, "commit": str | None,
     "results": {"windows": state, "macos": state, "linux": state}}
    where state is "pass", "fail", "running", "queued" or None (no result).
    """
    out = {"error": None, "run_url": None, "commit": None, "results": dict.fromkeys(OSES)}
    try:
        owner, name = inspect_repo.parse_github_url(f"https://github.com/{owner}/{name}")
        base = f"repos/{owner}/{name}/actions"
        run = parse_runs(_gh_api(f"{base}/workflows/{WORKFLOW_FILE}/runs?per_page=1"))
        if run is None:
            out["error"] = "No test runs yet. Add the three files to the repo and push."
            return out
        out["run_url"], out["commit"] = run["url"], run["commit"]
        out["results"] = parse_jobs(_gh_api(f"{base}/runs/{run['id']}/jobs"), run)
        if None in out["results"].values():
            out["error"] = "GitHub finished the run without a result for every system. Open it to see why."
    except (_GhError, ValueError) as e:
        out["error"] = str(e)
    return out
