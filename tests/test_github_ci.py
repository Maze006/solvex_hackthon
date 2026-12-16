"""The developer's three files, and reading GitHub's results. Nothing here calls GitHub:
gh is replaced, and its answers come from tests/fixtures (shaped like GitHub's).

    .venv\\Scripts\\python -m unittest tests.test_github_ci -v
"""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).parent
sys.path[:0] = [str(HERE.parent), str(HERE)]

import github_ci  # noqa: E402
import recipe  # noqa: E402
from temp_folder import setUpModule  # noqa: E402,F401

RECIPE = {"version": 1, "kind": "streamlit", "python": "3.12", "entry": "app.py",
          "extra_packages": [], "keys": ["GEMINI_API_KEY"]}
RUN_URL = "https://github.com/owner/demo-fixed/actions/runs/1234567890"


def fixture(name):
    return json.loads((HERE / "fixtures" / name).read_text(encoding="utf-8"))


def gh_answers(*fixtures):
    """A stand-in for subprocess.run that answers gh's calls in order."""
    return mock.Mock(side_effect=[
        subprocess.CompletedProcess([], 0, json.dumps(fixture(f)), "") for f in fixtures])


def gh_fails(stderr, code=1):
    return mock.Mock(return_value=subprocess.CompletedProcess([], code, "", stderr))


class DeveloperFiles(unittest.TestCase):
    def test_workflow_is_exactly_the_one_in_the_plan(self):
        plan = (HERE.parent / "repo-builder.md").read_text(encoding="utf-8")
        block = plan.split("```yaml\n", 1)[1].split("```", 1)[0]
        self.assertEqual(github_ci.workflow_yaml(), block)
        self.assertIn("fail-fast: false", block)

    def test_three_files(self):
        files = github_ci.developer_files(RECIPE)
        self.assertEqual(sorted(files), [".github/workflows/repo-builder.yml",
                                         ".repo-builder/check.py", "repo-builder.json"])
        self.assertEqual(json.loads(files["repo-builder.json"]), RECIPE)
        self.assertEqual(files[".repo-builder/check.py"],
                         (HERE.parent / "check.py").read_text(encoding="utf-8"))

    def test_files_written_into_a_repo_are_accepted(self):
        root = Path(tempfile.mkdtemp(prefix="rb-ci-"))
        (root / "app.py").write_text("")
        for path, text in github_ci.developer_files(RECIPE).items():
            (root / path).parent.mkdir(parents=True, exist_ok=True)
            (root / path).write_text(text, encoding="utf-8")
        self.assertEqual(recipe.load(root), RECIPE)

    def test_bad_recipe_gives_no_files(self):
        with self.assertRaises(recipe.RecipeError):
            github_ci.developer_files({**RECIPE, "cmd": "calc"})


class Parsing(unittest.TestCase):
    def test_latest_run(self):
        run = github_ci.parse_runs(fixture("runs_completed.json"))
        self.assertEqual((run["id"], run["status"], run["url"]), (1234567890, "completed", RUN_URL))

    def test_no_runs(self):
        self.assertIsNone(github_ci.parse_runs(fixture("runs_none.json")))

    def test_pass_and_fail(self):
        results = github_ci.parse_jobs(fixture("jobs_mixed.json"), {"status": "completed"})
        self.assertEqual(results, {"windows": "fail", "macos": "pass", "linux": "pass"})

    def test_running_and_queued(self):
        results = github_ci.parse_jobs(fixture("jobs_running.json"), {"status": "in_progress"})
        self.assertEqual(results, {"windows": "running", "macos": "queued", "linux": "pass"})

    def test_jobs_not_created_yet_are_queued(self):
        results = github_ci.parse_jobs({"jobs": []}, {"status": "queued"})
        self.assertEqual(set(results.values()), {"queued"})

    def test_missing_result_is_never_a_pass(self):
        results = github_ci.parse_jobs({"jobs": []}, {"status": "completed"})
        self.assertEqual(set(results.values()), {None})

    def test_cancelled_is_a_fail(self):
        job = {"name": "ubuntu-latest", "status": "completed", "conclusion": "cancelled"}
        self.assertEqual(github_ci.parse_jobs({"jobs": [job]}, {"status": "completed"})["linux"], "fail")

    def test_wrong_shapes(self):
        for data in [None, [], {"message": "Not Found"}, {"workflow_runs": [{}]}]:
            with self.assertRaises(ValueError, msg=data):
                github_ci.parse_runs(data)
        for data in [None, [], {"jobs": [{}]}, {"jobs": [{"name": 5}]}]:
            with self.assertRaises(ValueError, msg=data):
                github_ci.parse_jobs(data, {"status": "completed"})


class LatestResults(unittest.TestCase):
    def test_calls_the_two_endpoints_in_the_plan(self):
        run = gh_answers("runs_completed.json", "jobs_mixed.json")
        with mock.patch.object(subprocess, "run", run):
            got = github_ci.latest_results("owner", "demo-fixed")
        self.assertEqual(got, {
            "error": None, "run_url": RUN_URL,
            "commit": "0123456789abcdef0123456789abcdef01234567",
            "results": {"windows": "fail", "macos": "pass", "linux": "pass"}})
        self.assertEqual([c.args[0][-1] for c in run.call_args_list], [
            "repos/owner/demo-fixed/actions/workflows/repo-builder.yml/runs?per_page=1",
            "repos/owner/demo-fixed/actions/runs/1234567890/jobs"])
        self.assertEqual(run.call_args_list[0].args[0][:2], ["gh", "api"])

    def test_run_still_going(self):
        with mock.patch.object(subprocess, "run",
                               gh_answers("runs_in_progress.json", "jobs_running.json")):
            got = github_ci.latest_results("owner", "demo-fixed")
        self.assertIsNone(got["error"])
        self.assertEqual(got["results"], {"windows": "running", "macos": "queued", "linux": "pass"})

    def test_no_runs_yet(self):
        with mock.patch.object(subprocess, "run", gh_answers("runs_none.json")):
            got = github_ci.latest_results("owner", "demo-fixed")
        self.assertIn("No test runs yet", got["error"])
        self.assertEqual(set(got["results"].values()), {None})

    def assert_error(self, fake, words):
        with mock.patch.object(subprocess, "run", fake):
            got = github_ci.latest_results("owner", "demo-fixed")
        self.assertIn(words, got["error"])
        self.assertIsNone(got["run_url"])
        self.assertEqual(set(got["results"].values()), {None})

    def test_gh_missing(self):
        self.assert_error(mock.Mock(side_effect=FileNotFoundError), "isn't installed")

    def test_not_logged_in(self):
        self.assert_error(gh_fails("To get started with GitHub CLI, please run:  gh auth login", 4),
                          "isn't logged in")

    def test_no_workflow_or_repo(self):
        self.assert_error(gh_fails("gh: Not Found (HTTP 404)"), "No repo-builder tests")

    def test_offline_and_slow(self):
        self.assert_error(gh_fails("error connecting to api.github.com"), "internet")
        self.assert_error(mock.Mock(side_effect=subprocess.TimeoutExpired("gh", 20)), "too long")

    def test_unreadable_answer(self):
        self.assert_error(mock.Mock(return_value=subprocess.CompletedProcess([], 0, "<html>", "")),
                          "readable")

    def test_bad_names_never_reach_gh(self):
        never = mock.Mock(side_effect=AssertionError("gh was called"))
        with mock.patch.object(subprocess, "run", never):
            for owner, name in [("a/..", "b"), ("owner", "x?per_page=9"), ("owner", ".."),
                                ("-x", "y"), ("owner", "a b")]:
                self.assertIsNotNone(github_ci.latest_results(owner, name)["error"])
        never.assert_not_called()


if __name__ == "__main__":
    unittest.main()
