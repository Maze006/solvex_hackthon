# Repo Builder

Paste a public GitHub link. Repo Builder reads the code without running it, shows what's
wrong and what will be installed, and after you click **Run** it builds the project in Docker
on your computer and opens it.

[![Download for Windows](https://img.shields.io/badge/Download_for_Windows-RepoBuilder.exe-1f5fd1?style=for-the-badge)](https://github.com/Maze006/woxsen-hackthon-thingy-1/releases/latest/download/RepoBuilder.exe)

Double-click the file to start. You don't need Python. It offers to install Git and Docker
Desktop if they're missing. [What to expect the first time](#easiest-way-on-windows-repobuilderexe)

Developers can also check that their project works on Windows, Mac and Linux.

## What's supported

- Streamlit, Flask and FastAPI projects in public GitHub repos.
- Websites: plain HTML, Vite (React and others) and Create React App. We run the build
  ourselves, never the `scripts` in `package.json`, and package install scripts are off.
- Problems shown with file and line: missing packages, paths that only exist on one laptop,
  missing files, and keys the code needs.
- Well-known missing packages (such as `PyYAML`) are added for you. Other guesses are only
  installed if you tick them.
- A live log, a plain explanation for common errors, **Open app** and **Stop**.
- If the repo has a valid `repo-builder.json`, Repo Builder follows it and shows **Tested recipe**
  with GitHub's ✓/✗ for Windows, Mac and Linux. Otherwise it shows **No recipe, best guess**.
  A recipe that breaks the rules is refused, with the reason, and the best guess is used.

**Not supported yet:**

- Other kinds of project, such as Next.js, Express, Django and PHP
- For websites: developer mode, adding missing packages, and typing in settings such as
  `VITE_API_KEY`
- Flask or FastAPI apps created inside a function, such as `create_app()`
- Projects that need a database
- Private repos, phone apps and projects that need a graphics card
- Automatic fixing of code. Only missing packages are added.

## Easiest way on Windows: RepoBuilder.exe

Double-click `RepoBuilder.exe`. You don't need Python. It checks for Git and Docker Desktop,
offers to install whichever is missing, opens Docker Desktop if it's closed, and then opens
Repo Builder in your browser. Keep its window open; closing it stops the projects you ran.

Windows may say the publisher is unknown, because the file isn't signed. Docker Desktop may
need a restart after it's installed.

To build it yourself (it's saved as `dist\RepoBuilder.exe`):

```powershell
powershell -ExecutionPolicy Bypass -File build_exe.ps1
```

## Requirements

- Python 3.12
- Git
- Docker Desktop, running
- GitHub's command-line tool `gh`, logged in (`gh auth login`), for developer-mode results

## Run it

This is the normal way. In PowerShell, in the project folder:

```powershell
python -m venv .venv
```

```powershell
.venv\Scripts\python -m pip install -r requirements.txt
```

```powershell
.venv\Scripts\python -m uvicorn app:app --reload
```

Then open `http://127.0.0.1:8000` for the landing page, or `http://127.0.0.1:8000/app` to go
straight to the app. `GET /health` says whether the app is up and Docker is
running. If you installed `gh` after opening the terminal, open a new one first.

## Safety rules

1. A stranger's code runs only inside Docker, never directly on your computer. The container
   has limits on memory, processor use and permissions. That lowers the risk but doesn't
   remove it.
2. Nothing runs until you have seen the steps and clicked **Run**.
3. The app listens on `127.0.0.1` only. Its actions also require a custom header, so other
   websites open in your browser can't trigger them.
4. Keys are typed in by you and kept in memory. Repo Builder never logs them. They are passed
   into the project's container, so **the project you run can read them**.

## Developer mode

Inspect your repo, optionally click **Run**, then open the **Developer mode** section. It
makes three files, each with a **Copy** button. If you ran the project first, the packages
Repo Builder had to add go into the recipe. Add the files to your repo:

| File in your repo | What it is |
|---|---|
| `repo-builder.json` | The recipe: app type, entry file, extra packages and key **names** |
| `.repo-builder/check.py` | A copy of `check.py` from this project |
| `.github/workflows/repo-builder.yml` | The workflow in Stage 3 of [repo-builder.md](repo-builder.md) |

Then push. GitHub installs and starts your project on Windows, Mac and Linux, and shows ✓/✗
for each in your repo's **Actions** tab. A missing key is replaced with the text
`placeholder`, so a pass means the app starts, not that your key works.

A recipe looks like this (Flask and FastAPI also need `"app"`, the name of the app variable):

```json
{
  "version": 1,
  "kind": "streamlit",
  "python": "3.12",
  "entry": "app.py",
  "extra_packages": ["PyYAML"],
  "keys": ["GEMINI_API_KEY"]
}
```

After you push, the same section shows the newest ✓/✗ for each system. It reads them from
GitHub with `gh`, so nobody can type in a fake ✓. If `gh` is missing, not logged in, or
GitHub takes more than 12 seconds, it says **Results unavailable** and why.

Examples: [demo-fixed](https://github.com/Maze006/demo-fixed) has a recipe and passes on all
three systems. [demo-broken](https://github.com/Maze006/demo-broken) has a missing package
and a laptop-only path.

## Running Repo Builder in a container

Not the normal way, because it builds other projects with your Docker. The container only
works with the host's Docker socket mounted, which gives it control of Docker on your
computer. Publish the port to `127.0.0.1` only.

```powershell
docker build -t repo-builder .
```

```powershell
docker run -p 127.0.0.1:8000:8000 -v /var/run/docker.sock:/var/run/docker.sock repo-builder
```

**Limit:** from inside the container, inspecting a repo can work, but **Run** fails. The app
waits for the project at `127.0.0.1`, which inside a container is not your computer. To run
projects, use the normal way above.

## Tests

```powershell
.venv\Scripts\python -m unittest discover tests -v
```

They don't need Docker.
