"""Stage 4: the web routes that connect the modes. Docker and GitHub are mocked.

    .venv\\Scripts\\python -m unittest tests.test_routes -v
"""
import json
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

HERE = Path(__file__).parent
sys.path[:0] = [str(HERE.parent), str(HERE)]

import app as app_module  # noqa: E402
import inspect_repo  # noqa: E402
import modes  # noqa: E402
import runner  # noqa: E402
from temp_folder import setUpModule  # noqa: E402,F401

HEADER = {"X-Repo-Builder": "1"}
RESULTS = {"error": None, "run_url": "https://github.com/o/n/actions/runs/1", "commit": "abc",
           "results": {"windows": "pass", "macos": "fail", "linux": "pass"}}


class Routes(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app_module.app)
        self.ids: list[str] = []
        self.addCleanup(self.clean)

    def clean(self):
        runner.JOBS.clear()
        app_module.JOB_INSPECTIONS.clear()
        for inspection_id in self.ids:
            app_module._forget_clone(inspection_id)

    def inspect(self, sample: str, change: dict | None = None) -> dict:
        """POST /inspect for a copy of a sample project instead of a download."""
        folder = Path(tempfile.mkdtemp(prefix="rb-clone-")) / "repo"
        shutil.copytree(HERE / sample, folder)
        for name, text in (change or {}).items():
            (folder / name).parent.mkdir(exist_ok=True)
            (folder / name).write_text(text, encoding="utf-8")
        with mock.patch.object(inspect_repo, "clone", return_value=folder), \
                mock.patch.object(modes.github_ci, "latest_results", return_value=RESULTS) as latest:
            res = self.client.post("/inspect", json={"url": f"https://github.com/me/{sample}"},
                                   headers=HEADER)
        self.assertEqual(res.status_code, 200, res.text)
        data = res.json()
        self.ids.append(data["id"])
        self.asked_github = latest.called
        return data

    def test_landing_page_is_first_and_links_to_the_app(self):
        page = self.client.get("/")
        self.assertEqual(page.status_code, 200)
        self.assertIn('href="/app"', page.text)
        self.assertEqual(page.text.count("/releases/latest/download/RepoBuilder.exe"), 2)
        # Every file of ours that the page loads is served.
        files = re.findall(r'(?:src|href)="(landing/[^"]+)"', page.text)
        self.assertEqual(len(files), 4)
        for file in files:
            self.assertEqual(self.client.get("/" + file).status_code, 200, file)

    def test_app_page_has_the_link_form(self):
        page = self.client.get("/app")
        self.assertEqual(page.status_code, 200)
        self.assertIn('id="url"', page.text)

    def test_inspect_with_a_recipe_shows_the_label_and_results(self):
        data = self.inspect("demo-fixed")
        self.assertEqual((data["label"], data["source"]), ("Tested recipe", "recipe"))
        self.assertEqual(data["results"], RESULTS)
        self.assertEqual(data["repo"]["name"], "demo-fixed")

    def test_inspect_without_a_recipe_is_a_best_guess(self):
        data = self.inspect("demo-broken")
        self.assertEqual(data["label"], "No recipe, best guess")
        self.assertIsNone(data["results"])
        self.assertFalse(self.asked_github)

    def test_inspect_says_why_a_recipe_was_refused(self):
        data = self.inspect("demo-fixed", {"repo-builder.json": '{"cmd": "rm -rf /"}'})
        self.assertEqual(data["label"], "No recipe, best guess")
        self.assertIn("cmd", data["recipe_error"])
        self.assertIsNone(data["results"])

    def test_git_folder_is_dropped_so_docker_can_reuse_its_cache(self):
        data = self.inspect("demo-fixed", {".git/index": "differs on every download"})
        folder = app_module.CLONES[data["id"]]
        self.assertFalse((folder / ".git").exists())
        self.assertTrue((folder / "app.py").is_file())

    def test_run_uses_the_recipe(self):
        good = json.loads((HERE / "demo-fixed" / "repo-builder.json").read_text(encoding="utf-8"))
        data = self.inspect("demo-fixed", {"repo-builder.json": json.dumps(
            {**good, "extra_packages": ["six>=1"], "keys": ["ONLY_IN_RECIPE"]})})
        with mock.patch.object(runner.Job, "run"):
            res = self.client.post("/run", headers=HEADER, json={
                "inspection_id": data["id"], "keys": {"ONLY_IN_RECIPE": "v"}})
        self.assertEqual(res.status_code, 200, res.text)
        job = runner.JOBS[res.json()["job_id"]]
        self.assertEqual(job.inspection["label"], "Tested recipe")
        self.assertIn('"six>=1"', runner.dockerfile(job.inspection, job.inspection["extra_packages"]))

    def test_developer_files_include_what_the_run_added(self):
        data = self.inspect("demo-broken")
        with mock.patch.object(runner.Job, "run"):
            job_id = self.client.post("/run", headers=HEADER,
                                      json={"inspection_id": data["id"]}).json()["job_id"]
        runner.JOBS[job_id].added_packages = ["PyYAML", "six"]
        res = self.client.post("/developer/files", headers=HEADER,
                               json={"inspection_id": data["id"], "job_id": job_id})
        self.assertEqual(res.status_code, 200, res.text)
        files = res.json()["files"]
        self.assertEqual(len(files), 3)
        self.assertEqual(json.loads(files["repo-builder.json"])["extra_packages"], ["PyYAML", "six"])

        other = self.inspect("demo-fixed")
        wrong = self.client.post("/developer/files", headers=HEADER,
                                 json={"inspection_id": other["id"], "job_id": job_id})
        self.assertEqual(wrong.status_code, 404)

    def test_developer_files_need_the_header(self):
        self.assertEqual(self.client.post("/developer/files",
                                          json={"inspection_id": "x"}).status_code, 403)
        self.assertEqual(self.client.post("/developer/files", headers=HEADER,
                                          json={"inspection_id": "gone"}).status_code, 404)

    def test_developer_files_explain_an_unsupported_project(self):
        data = self.inspect("demo-broken", {"app.py": "print('hello')\n"})
        res = self.client.post("/developer/files", headers=HEADER,
                               json={"inspection_id": data["id"]})
        self.assertEqual(res.status_code, 400)
        self.assertIn("not supported yet", res.json()["detail"])

    def test_developer_results(self):
        with mock.patch.object(modes.github_ci, "latest_results", return_value=RESULTS) as latest:
            res = self.client.get("/developer/results", params={"owner": "o", "name": "n"})
        self.assertEqual(res.json(), RESULTS)
        latest.assert_called_once_with("o", "n")

    def test_a_download_is_kept_until_its_job_stops_or_fails(self):
        for finished in ("stopped", "failed"):
            with self.subTest(finished=finished), \
                    mock.patch.object(app_module, "MAX_KEPT_CLONES", 1):
                first = self.inspect("demo-fixed")["id"]
                folder = app_module.CLONES[first]
                with mock.patch.object(runner.Job, "run"):
                    job_id = self.client.post("/run", headers=HEADER,
                                              json={"inspection_id": first}).json()["job_id"]
                for state in ("queued", "building", "starting", "checking", "running"):
                    runner.JOBS[job_id].state = state
                    newest = self.inspect("demo-fixed")["id"]
                    # The one in use and the newest stay; the others go.
                    self.assertEqual(list(app_module.CLONES), [first, newest], state)
                    self.assertTrue(folder.is_dir(), state)
                runner.JOBS[job_id].state = finished
                newest = self.inspect("demo-fixed")["id"]
                self.assertEqual(list(app_module.CLONES), [newest])
                self.assertFalse(folder.exists())
                self.clean()
                self.ids.clear()

    def test_health(self):
        for up in (True, False):
            with mock.patch.object(runner, "docker_ok", return_value=up):
                res = self.client.get("/health")
            self.assertEqual((res.status_code, res.json()), (200, {"status": "ok", "docker": up}))


if __name__ == "__main__":
    unittest.main()
