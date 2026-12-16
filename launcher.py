"""What RepoBuilder.exe runs: check Git and Docker, start the app, open the browser.

Build the .exe with build_exe.ps1. It also works without building:
    .venv\\Scripts\\python launcher.py
"""
from __future__ import annotations

import ctypes
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

import uvicorn

import runner
from app import app

PORT = 8000
DOCKER_WAIT = 180  # seconds; the first start of Docker Desktop is slow

# command -> (name shown, winget ID, download page)
TOOLS = {
    "git": ("Git", "Git.Git", "https://git-scm.com/downloads"),
    "docker": ("Docker Desktop", "Docker.DockerDesktop", "https://www.docker.com/products/docker-desktop/"),
}


def yes(question: str) -> bool:
    try:
        return input(f"{question} [y/n] ").strip().lower() in ("y", "yes")
    except EOFError:  # no keyboard attached
        return False


def refresh_path() -> None:
    """Pick up what an installer added to PATH, which a running program doesn't see."""
    if os.name != "nt":
        return
    import winreg
    for root, key in [(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"),
                      (winreg.HKEY_CURRENT_USER, "Environment")]:
        try:
            with winreg.OpenKey(root, key) as k:
                value = winreg.ExpandEnvironmentStrings(winreg.QueryValueEx(k, "Path")[0])
        except OSError:
            continue
        have = os.environ["PATH"].split(os.pathsep)
        os.environ["PATH"] = os.pathsep.join(have + [p for p in value.split(os.pathsep) if p and p not in have])


def ensure_tool(command: str) -> bool:
    """True if the command is there, offering to install it if not. Nothing is installed
    without a yes, and winget shows its own terms for the user to accept."""
    if shutil.which(command):
        return True
    name, winget_id, page = TOOLS[command]
    print(f"\n{name} isn't installed. Repo Builder needs it.")
    if shutil.which("winget") and yes(f"Install {name} now?"):
        subprocess.run(["winget", "install", "--exact", "--id", winget_id, "--source", "winget"])
        refresh_path()
        if shutil.which(command):
            return True
        print(f"If {name} did install, restart the computer and open Repo Builder again.")
    print(f"You can get {name} here: {page}")
    return False


def start_docker() -> bool:
    """Open Docker Desktop if it's closed, and wait until it's ready."""
    if runner.docker_ok():
        return True
    # ...\\Docker\\Docker\\resources\\bin\\docker.exe -> ...\\Docker\\Docker\\Docker Desktop.exe
    desktop = [p / "Docker Desktop.exe" for p in Path(shutil.which("docker")).resolve().parents]
    found = next((p for p in desktop if p.is_file()), None)
    if found is None:
        return False
    print("Opening Docker Desktop. The first time, accept its terms in its own window.")
    subprocess.Popen([str(found)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    deadline = time.monotonic() + DOCKER_WAIT
    while time.monotonic() < deadline:
        if runner.docker_ok():
            return True
        time.sleep(3)
    return False


def choose_port() -> int:
    with socket.socket() as s:
        try:
            s.bind(("127.0.0.1", PORT))
            return PORT
        except OSError:  # something else uses it
            return runner.free_port()


def open_when_ready(url: str) -> None:
    for _ in range(60):
        try:
            with urllib.request.urlopen(url, timeout=3):
                break
        except OSError:
            time.sleep(0.5)
    else:
        return
    print(f"\nRepo Builder is running at {url}\nKeep this window open. Close it to stop.\n")
    if not os.environ.get("REPO_BUILDER_NO_BROWSER"):
        webbrowser.open(url)


def stop_apps_when_window_closes() -> None:
    """Closing the window ends the program without the app's normal shutdown, so remove the
    containers here. Windows allows about five seconds for it."""
    if os.name != "nt":
        return

    @ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_uint)
    def handler(event):
        if event in (2, 5, 6):  # window closed, log off, shut down
            runner.stop_all()
            return 1
        return 0

    stop_apps_when_window_closes.keep = handler  # Windows holds only a raw pointer to it
    ctypes.windll.kernel32.SetConsoleCtrlHandler(handler, True)


def main() -> int:
    print("Repo Builder\n")
    refresh_path()
    if not ensure_tool("git"):
        return 1
    if not ensure_tool("docker") or not start_docker():
        print("\nDocker isn't ready. You can inspect projects, but Run needs Docker Desktop open.")
    port = choose_port()
    stop_apps_when_window_closes()
    threading.Thread(target=open_when_ready, args=(f"http://127.0.0.1:{port}",), daemon=True).start()
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
    return 0


if __name__ == "__main__":
    code = main()
    if code:
        try:
            input("\nPress Enter to close.")
        except EOFError:
            pass
    sys.exit(code)
