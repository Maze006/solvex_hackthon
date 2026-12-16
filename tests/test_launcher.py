"""The .exe's launcher. Nothing is installed or opened: those calls are mocked.

    .venv\\Scripts\\python -m unittest tests.test_launcher -v
"""
import socket
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).parent
sys.path[:0] = [str(HERE.parent), str(HERE)]

import launcher  # noqa: E402
from temp_folder import setUpModule  # noqa: E402,F401


class Launcher(unittest.TestCase):
    def setUp(self):
        for patch in (mock.patch("builtins.print"), mock.patch.object(launcher, "refresh_path"),
                      mock.patch.object(launcher.time, "sleep")):
            patch.start()
            self.addCleanup(patch.stop)

    def ensure(self, answer, which):
        with mock.patch.object(launcher.shutil, "which", side_effect=which), \
                mock.patch("builtins.input", side_effect=answer), \
                mock.patch.object(launcher.subprocess, "run") as run:
            return launcher.ensure_tool("git"), run

    def test_installed_tool_asks_nothing(self):
        ok, run = self.ensure(AssertionError("asked"), lambda c: "git.exe")
        self.assertTrue(ok)
        run.assert_not_called()

    def test_nothing_is_installed_without_a_yes(self):
        for answer in (["n"], [""], EOFError):
            ok, run = self.ensure(answer, lambda c: "winget.exe" if c == "winget" else None)
            self.assertFalse(ok)
            run.assert_not_called()

    def test_yes_installs_then_finds_it(self):
        ok, run = self.ensure(["y"], [None, "winget.exe", "git.exe"])
        self.assertTrue(ok)
        self.assertIn("Git.Git", run.call_args.args[0])

    def test_opens_docker_desktop_and_waits(self):
        root = Path(tempfile.mkdtemp())
        (root / "resources" / "bin").mkdir(parents=True)
        docker = root / "resources" / "bin" / "docker.exe"
        docker.touch()
        (root / "Docker Desktop.exe").touch()
        with mock.patch.object(launcher.runner, "docker_ok", side_effect=[False, False, True]), \
                mock.patch.object(launcher.shutil, "which", return_value=str(docker)), \
                mock.patch.object(launcher.subprocess, "Popen") as popen:
            self.assertTrue(launcher.start_docker())
        self.assertEqual(Path(popen.call_args.args[0][0]).name, "Docker Desktop.exe")

    def test_still_starts_without_docker_but_not_without_git(self):
        for missing, served in (("docker", True), ("git", False)):
            with mock.patch.object(launcher, "ensure_tool", side_effect=lambda c: c != missing), \
                    mock.patch.object(launcher, "stop_apps_when_window_closes"), \
                    mock.patch.object(launcher.threading, "Thread"), \
                    mock.patch.object(launcher.uvicorn, "run") as run:
                launcher.main()
            self.assertEqual(run.called, served, missing)
            if served:
                self.assertEqual(run.call_args.kwargs["host"], "127.0.0.1")

    def test_another_port_when_8000_is_taken(self):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            s.listen()
            with mock.patch.object(launcher, "PORT", s.getsockname()[1]):
                self.assertNotEqual(launcher.choose_port(), launcher.PORT)


if __name__ == "__main__":
    unittest.main()
