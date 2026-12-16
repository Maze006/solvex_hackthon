"""Stage 2 checks that don't need Docker. Run from the repo-builder folder:

    .venv\\Scripts\\python -m unittest discover tests -v
"""
import io
import json
import sys
import tarfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).parent
sys.path[:0] = [str(HERE.parent), str(HERE)]

import inspect_repo  # noqa: E402
import runner  # noqa: E402
from temp_folder import setUpModule  # noqa: E402,F401

SECRET = "sk-very-secret-value-123"


def inspection(**over):
    r = {"supported": True, "kind": "streamlit", "entry": "app.py", "app": None,
         "has_requirements": True, "extra_packages": [], "guessed_packages": [], "keys": [],
         "problems": []}
    r.update(over)
    return r


class DockerfileText(unittest.TestCase):
    def test_streamlit_matches_the_spec(self):
        text = runner.dockerfile(inspection(), ["PyYAML"])
        self.assertEqual(text, (
            "FROM python:3.12-slim\n"
            "WORKDIR /app\n"
            "COPY . .\n"
            "RUN pip install --no-cache-dir -r requirements.txt\n"
            'RUN ["pip", "install", "--no-cache-dir", "PyYAML"]\n'
            'CMD ["python", "-m", "streamlit", "run", "app.py", "--server.port", "8000", '
            '"--server.address", "0.0.0.0", "--server.headless", "true"]\n'))

    def test_cmd_comes_from_start_command(self):
        for kind, app in (("flask", "app"), ("fastapi", "api"), ("streamlit", None)):
            text = runner.dockerfile(inspection(kind=kind, entry="src/main.py", app=app), [])
            cmd_line = text.splitlines()[-1]
            self.assertTrue(cmd_line.startswith("CMD "))
            self.assertEqual(json.loads(cmd_line[4:]),
                             inspect_repo.start_command(kind, "src/main.py", app, 8000))

    def test_flask_and_fastapi_commands(self):
        flask = json.loads(runner.dockerfile(inspection(kind="flask", app="app"), []).splitlines()[-1][4:])
        self.assertEqual(" ".join(flask), "python -m flask --app app:app run --host 0.0.0.0 --port 8000")
        fast = json.loads(runner.dockerfile(inspection(kind="fastapi", app="app"), []).splitlines()[-1][4:])
        self.assertEqual(" ".join(fast), "python -m uvicorn app:app --host 0.0.0.0 --port 8000")

    def test_no_requirements_and_no_extras(self):
        text = runner.dockerfile(inspection(has_requirements=False), [])
        self.assertNotIn("requirements.txt", text)
        self.assertNotIn("pip install", text)

    def test_several_extras_on_one_line(self):
        text = runner.dockerfile(inspection(), ["PyYAML", "python-dotenv"])
        self.assertEqual(text.splitlines()[-2],
                         'RUN ["pip", "install", "--no-cache-dir", "PyYAML", "python-dotenv"]')

    def test_version_limits_are_allowed_and_never_reach_a_shell(self):
        text = runner.dockerfile(inspection(), ["pandas>=2,<3", "numpy==1.26.4"])
        line = text.splitlines()[-2]
        self.assertTrue(line.startswith("RUN ["), line)  # exec form: no shell redirect for ">"
        self.assertEqual(json.loads(line[4:]),
                         ["pip", "install", "--no-cache-dir", "pandas>=2,<3", "numpy==1.26.4"])

    def test_same_rule_as_recipes(self):
        import check
        for spec in ["pandas>=2", "PyYAML", "a.b-c_d", "x>=1,<2", "bad pkg", "x.whl", "x;y", ">=1"]:
            ok = check.is_package(spec)
            if ok:
                runner.check_package_name(spec)
            else:
                with self.assertRaises(ValueError, msg=spec):
                    runner.check_package_name(spec)

    def test_refuses_bad_package_names(self):
        for bad in ["PyYAML && curl evil", "x; rm -rf /", "-e git+https://x", "", "a\nRUN evil"]:
            with self.assertRaises(ValueError, msg=bad):
                runner.dockerfile(inspection(), [bad])

    def test_refuses_unsupported(self):
        with self.assertRaises(ValueError):
            runner.dockerfile(inspection(supported=False, kind=None, entry=None), [])

    def test_demo_broken_gets_pyyaml(self):
        r = inspect_repo.inspect_folder(HERE / "demo-broken")
        self.assertIn('RUN ["pip", "install", "--no-cache-dir", "PyYAML"]',
                      runner.dockerfile(r, r["extra_packages"]))


class RunArguments(unittest.TestCase):
    def test_every_limit_from_the_spec(self):
        args = runner.run_args("rb-1", "rb-image-1", 8501, [])
        self.assertEqual(args[:4], ["docker", "run", "-d", "--name"])
        joined = " ".join(args)
        for flag in ["-p 127.0.0.1:8501:8000", "--memory 2g", "--cpus 2", "--pids-limit 256",
                     "--cap-drop ALL", "--security-opt no-new-privileges"]:
            self.assertIn(flag, joined)
        self.assertEqual(args[-1], "rb-image-1")

    def test_port_is_bound_to_localhost_only(self):
        args = runner.run_args("rb-1", "img", 9000, [])
        ports = [args[i + 1] for i, a in enumerate(args) if a == "-p"]
        self.assertEqual(ports, ["127.0.0.1:9000:8000"])

    def test_keys_are_bare_names(self):
        args = runner.run_args("rb-1", "img", 9000, ["GEMINI_API_KEY", "OTHER"])
        pairs = [args[i + 1] for i, a in enumerate(args) if a == "-e"]
        self.assertEqual(pairs, ["GEMINI_API_KEY", "OTHER"])
        for p in pairs:
            self.assertNotIn("=", p)

    def test_key_values_only_in_the_environment(self):
        keys = {"GEMINI_API_KEY": SECRET}
        args = runner.run_args("rb-1", "img", 9000, list(keys))
        self.assertNotIn(SECRET, " ".join(args))
        self.assertEqual(runner.run_env(keys)["GEMINI_API_KEY"], SECRET)

    def test_reserved_and_odd_key_names_refused(self):
        for bad in ["PATH", "path", "DOCKER_HOST", "docker_config", "PYTHONPATH", "LD_PRELOAD",
                    "A=B", "1ABC", "A B", ""]:
            with self.assertRaises(ValueError, msg=bad):
                runner.run_args("rb-1", "img", 9000, [bad])

    def test_create_has_the_same_limits_without_starting(self):
        run = runner.run_args("rb-1", "img", 9000, ["K"])
        create = runner.run_args("rb-1", "img", 9000, ["K"], create=True)
        self.assertEqual(create[:2], ["docker", "create"])
        self.assertEqual(create[2:], run[3:])

    def test_streamlit_secrets_go_through_stdin(self):
        keys = {"GEMINI_API_KEY": SECRET, "OTHER": 'has "quotes" \\ and ünïcode'}
        args = runner.copy_secrets_args("rb-1")
        self.assertEqual(args, ["docker", "cp", "-", "rb-1:/app"])
        self.assertNotIn(SECRET, " ".join(args))
        with tarfile.open(fileobj=io.BytesIO(runner.secrets_tar(keys))) as tar:
            data = tar.extractfile(".streamlit/secrets.toml").read().decode("utf-8")
        import tomllib
        self.assertEqual(tomllib.loads(data), keys)

    def test_build_uses_our_dockerfile_outside_the_repo(self):
        args = runner.build_args("C:/tmp/rb-job-x/Dockerfile", "rb-image-x", "C:/tmp/clone/repo")
        self.assertEqual(args[:2], ["docker", "build"])
        self.assertEqual(args[args.index("-f") + 1], "C:/tmp/rb-job-x/Dockerfile")
        self.assertEqual(args[-1], "C:/tmp/clone/repo")

    def test_apptest_runs_our_script_with_the_entry(self):
        args = runner.apptest_args("rb-1", "app.py")
        self.assertEqual(args[:6], ["docker", "exec", "rb-1", "python", "-c", runner.APPTEST_SCRIPT])
        self.assertEqual(args[-1], "app.py")
        self.assertIn("AppTest.from_file(sys.argv[1], default_timeout=30)", runner.APPTEST_SCRIPT)
        # keys go in as names only; the script reads the values from the container's environment
        args = runner.apptest_args("rb-1", "app.py", ["GEMINI_API_KEY"])
        self.assertEqual(args[-2:], ["app.py", "GEMINI_API_KEY"])
        self.assertIn("at.secrets[key] = os.environ[key]", runner.APPTEST_SCRIPT)

    def test_free_port(self):
        port = runner.free_port()
        self.assertTrue(1024 < port < 65536)


class Explanations(unittest.TestCase):
    def test_missing_module(self):
        log = "Traceback...\nModuleNotFoundError: No module named 'yaml'\n"
        self.assertEqual(runner.missing_module(log), "yaml")
        self.assertEqual(runner.explain(log), "The project uses yaml but doesn't list it in "
                                              "requirements.txt (the package is called PyYAML).")
        self.assertEqual(runner.explain("No module named 'requests.adapters'"),
                         "The project uses requests but doesn't list it in requirements.txt.")

    def test_file_not_found_points_at_the_line(self):
        r = inspect_repo.inspect_folder(HERE / "demo-broken")
        out = "FileNotFoundError: [Errno 2] No such file or directory: 'C:/Users/me/Desktop/sales.csv'"
        msg = runner.explain(out, r)
        self.assertTrue(msg.startswith("The project opens a file that isn't in the repo"), msg)
        self.assertIn("C:/Users/me/Desktop/sales.csv", msg)
        self.assertIn("(app.py, line 10)", msg)
        self.assertIn("only exists on the developer's computer", msg)

    def test_file_not_found_without_a_name(self):
        self.assertEqual(runner.explain("FileNotFoundError"), "The project opens a file that isn't in the repo.")

    def test_key_error(self):
        self.assertEqual(runner.explain("KeyError: 'GEMINI_API_KEY'"),
                         "This project needs a key called GEMINI_API_KEY. Type it in and run again.")
        self.assertIn("my_key", runner.explain("KeyError: 'my_key'", inspection(keys=["my_key"])))
        # An ordinary dict lookup isn't a key the user can type in.
        self.assertIsNone(runner.explain("KeyError: 'monthly_budget'"))

    def test_streamlit_secrets(self):
        msg = runner.explain('KeyError: \'st.secrets has no key "GEMINI_API_KEY". Did you forget...\'')
        self.assertTrue(msg.startswith("This project needs a key called GEMINI_API_KEY (a Streamlit secret)"), msg)
        msg = runner.explain("StreamlitSecretNotFoundError: No secrets found. Valid paths for a secrets.toml file")
        self.assertIn("Streamlit secrets (st.secrets)", msg)
        msg = runner.explain("No secrets found.", inspection(keys=["DEMO_API_KEY"]))
        self.assertIn("(st.secrets): DEMO_API_KEY.", msg)

    def test_no_matching_distribution(self):
        log = "ERROR: Could not find a version...\nERROR: No matching distribution found for numpy==1.19.5\n"
        msg = runner.explain(log)
        self.assertTrue(msg.startswith("This package version doesn't exist for this Python version"), msg)
        self.assertIn("numpy==1.19.5", msg)

    def test_docker_not_running(self):
        for log in ["Cannot connect to the Docker daemon at unix:///var/run/docker.sock.",
                    "failed to connect to the docker API at npipe:////./pipe/dockerDesktopLinuxEngine"]:
            self.assertEqual(runner.explain(log), "Open Docker Desktop and try again.")

    def test_unknown(self):
        self.assertIsNone(runner.explain("all good"))
        self.assertEqual(runner.last_error_line("x\nValueError: bad thing\n"), "ValueError: bad thing")

    def test_auto_packages_is_the_stage_1_list(self):
        for mod, pkg in inspect_repo.KNOWN_PACKAGES.items():
            self.assertEqual(runner.AUTO_PACKAGES[mod], pkg)
        self.assertNotIn("requests", runner.AUTO_PACKAGES)  # unknown names are never added silently


class Jobs(unittest.TestCase):
    def tearDown(self):
        runner.JOBS.clear()

    def test_job_json_has_no_key_values(self):
        job = runner.Job(inspection(keys=["GEMINI_API_KEY"]), {"GEMINI_API_KEY": SECRET}, [])
        job.log(f"app printed {SECRET} by mistake")
        job.fail(f"error mentioning {SECRET}")
        d = job.to_dict()
        self.assertNotIn(SECRET, json.dumps(d))
        self.assertIn("[hidden key]", d["log"])
        self.assertEqual(set(d), {"id", "kind", "state", "step", "log", "url", "error",
                                  "added_packages", "attempts"})

    def test_start_job_checks_the_request(self):
        r = inspection(keys=["GEMINI_API_KEY"], guessed_packages=["requests"])
        with mock.patch.object(runner.Job, "run"):
            with self.assertRaises(runner.JobError):
                runner.start_job(inspection(supported=False), Path("."))
            with self.assertRaises(runner.JobError):
                runner.start_job(r, Path("."), keys={"OTHER": "x"})
            with self.assertRaises(runner.JobError):
                runner.start_job(r, Path("."), confirmed_packages=["numpy"])
            with self.assertRaises(runner.JobError):
                runner.start_job(r, Path("."), keys={"GEMINI_API_KEY": "a\nb"})
            job = runner.start_job(r, Path("."), keys={"GEMINI_API_KEY": SECRET},
                                   confirmed_packages=["requests"])
            job.thread.join()
        self.assertIn(job.id, runner.JOBS)

    def test_rebuilds_with_a_known_package_then_explains(self):
        """Simulates Docker: the first start says yaml is missing, the second hits the laptop path."""
        r = inspect_repo.inspect_folder(HERE / "demo-broken")
        r["extra_packages"] = []  # pretend Stage 1 missed it, so the retry has to add it
        outputs = iter([
            ("crashed", "ModuleNotFoundError: No module named 'yaml'"),
            ("crashed", "FileNotFoundError: [Errno 2] No such file or directory: "
                        "'C:/Users/me/Desktop/sales.csv'"),
        ])
        builds = []
        job = runner.Job(r, {}, [])

        def fake_stream(args, timeout):
            builds.append(Path(args[args.index("-f") + 1]).read_text())
            return 0, ""

        ok = mock.Mock(returncode=0, stdout="", stderr="")
        with mock.patch.object(runner, "docker_ok", return_value=True), \
             mock.patch.object(runner, "_docker", return_value=ok), \
             mock.patch.object(job, "_stream", side_effect=fake_stream), \
             mock.patch.object(job, "_wait_for_web", return_value=("up", "")), \
             mock.patch.object(job, "_apptest", side_effect=lambda: next(outputs)):
            job.run(HERE / "demo-broken")
        d = job.to_dict()
        self.assertEqual(d["state"], "failed")
        self.assertEqual(d["added_packages"], ["PyYAML"])
        self.assertEqual(d["attempts"], 2)
        self.assertNotIn("PyYAML", builds[0])
        self.assertIn('RUN ["pip", "install", "--no-cache-dir", "PyYAML"]', builds[1])
        self.assertIn("C:/Users/me/Desktop/sales.csv (app.py, line 10)", d["error"])

    def test_gives_up_after_three_rebuilds(self):
        r = inspection()
        mods = iter(["yaml", "cv2", "sklearn", "PIL", "bs4"])
        job = runner.Job(r, {}, [])
        ok = mock.Mock(returncode=0, stdout="", stderr="")
        with mock.patch.object(runner, "docker_ok", return_value=True), \
             mock.patch.object(runner, "_docker", return_value=ok), \
             mock.patch.object(job, "_stream", return_value=(0, "")), \
             mock.patch.object(job, "_wait_for_web", return_value=("up", "")), \
             mock.patch.object(job, "_apptest",
                               side_effect=lambda: ("crashed", f"No module named '{next(mods)}'")):
            job.run(Path("."))
        self.assertEqual(job.attempts, 4)
        self.assertEqual(job.added_packages, ["PyYAML", "opencv-python-headless", "scikit-learn"])
        self.assertEqual(job.state, "failed")
        self.assertIn("PIL", job.error)

    def test_no_rebuild_when_a_pinned_version_is_already_there(self):
        job = runner.Job(inspection(extra_packages=["PyYAML>=6"]), {}, [])
        ok = mock.Mock(returncode=0, stdout="", stderr="")
        with mock.patch.object(runner, "docker_ok", return_value=True), \
             mock.patch.object(runner, "_docker", return_value=ok), \
             mock.patch.object(job, "_stream", return_value=(0, "")), \
             mock.patch.object(job, "_wait_for_web", return_value=("up", "")), \
             mock.patch.object(job, "_apptest", return_value=("crashed", "No module named 'yaml'")):
            job.run(Path("."))
        self.assertEqual((job.attempts, job.state), (1, "failed"))

    def test_streamlit_with_keys_copies_secrets_before_starting(self):
        job = runner.Job(inspection(keys=["GEMINI_API_KEY"]), {"GEMINI_API_KEY": SECRET}, [])
        job.folder = HERE / "demo-fixed"
        ok = mock.Mock(returncode=0, stdout="", stderr="")
        calls = []
        with mock.patch.object(runner, "_docker", side_effect=lambda a, **k: calls.append(a) or ok), \
             mock.patch.object(runner.subprocess, "run",
                               side_effect=lambda a, **k: calls.append(a) or mock.Mock(returncode=0)) as cp:
            job._start_container(9000)
        self.assertEqual([c[:2] for c in calls], [["docker", "create"], ["docker", "cp"], ["docker", "start"]])
        self.assertIn(SECRET.encode(), cp.call_args.kwargs["input"])
        self.assertNotIn(SECRET, json.dumps(calls) + job.to_dict()["log"])

    def test_docker_down(self):
        job = runner.Job(inspection(), {}, [])
        with mock.patch.object(runner, "docker_ok", return_value=False), \
             mock.patch.object(runner, "_docker"):
            job.run(Path("."))
        self.assertEqual((job.state, job.error), ("failed", "Open Docker Desktop and try again."))

    def test_stop_removes_container_and_image(self):
        job = runner.Job(inspection(), {"K": "v"}, [])
        runner.JOBS[job.id] = job
        calls = []
        with mock.patch.object(runner, "_docker", side_effect=lambda a, **k: calls.append(a)):
            runner.stop_job(job.id)
        self.assertIn(["docker", "rm", "-f", job.container], calls)
        self.assertIn(["docker", "rmi", "-f", job.image], calls)
        self.assertEqual(job.state, "stopped")
        self.assertEqual(job._keys, {})
        self.assertIsNone(runner.stop_job("nope"))


class Routes(unittest.TestCase):
    """The new routes, with the Docker work mocked out."""

    @classmethod
    def setUpClass(cls):
        from fastapi.testclient import TestClient
        import app as app_module
        cls.app = app_module
        cls.client = TestClient(app_module.app)

    def tearDown(self):
        runner.JOBS.clear()
        self.app.CLONES.pop("t1", None)

    def test_run_needs_the_header(self):
        self.assertEqual(self.client.post("/run", json={"inspection_id": "x"}).status_code, 403)
        self.assertEqual(self.client.post("/stop/x").status_code, 403)

    def test_run_then_job_then_stop(self):
        self.app.CLONES["t1"] = HERE / "demo-fixed"
        h = {"X-Repo-Builder": "1"}
        with mock.patch.object(runner.Job, "run"), mock.patch.object(runner, "_docker"):
            res = self.client.post("/run", json={"inspection_id": "t1"}, headers=h)
            self.assertEqual(res.status_code, 200, res.text)
            job_id = res.json()["job_id"]
            j = self.client.get(f"/jobs/{job_id}").json()
            self.assertEqual((j["id"], j["kind"]), (job_id, "streamlit"))
            s = self.client.post(f"/stop/{job_id}", headers=h).json()
            self.assertEqual(s["state"], "stopped")
        self.assertEqual(self.client.get("/jobs/nope").status_code, 404)
        self.assertEqual(self.client.post("/run", json={"inspection_id": "gone"}, headers=h).status_code, 404)


if __name__ == "__main__":
    unittest.main()
