# Repo Builder for developers

Setup, testing your own project on three systems, and building the `.exe`.
The short version is in the [README](../README.md).

## Run from source

You need Python 3.12, Git and Docker Desktop. For developer-mode results you also need
GitHub's command-line tool `gh`, logged in (`gh auth login`).

In PowerShell, in the project folder:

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
straight to the app. `GET /health` says whether the app is up and Docker is running. If you
installed `gh` after opening the terminal, open a new one first.

## Build the .exe

It's saved as `dist\RepoBuilder.exe`.

```powershell
powershell -ExecutionPolicy Bypass -File build_exe.ps1
```

## Limits and safety details

- Flask or FastAPI apps created inside a function, such as `create_app()`, aren't supported yet.
- For websites, developer mode, adding missing packages, and typing in settings such as
  `VITE_API_KEY` aren't supported yet. We run the build ourselves, never the `scripts` in
  `package.json`, and package install scripts are off.
- Guessed package names are only installed if you tick them.
- A repo with a valid `repo-builder.json` shows **Tested recipe** and its test results. Without
  one it shows **No recipe, best guess**. A recipe that breaks the rules is refused, with the reason.
- The app listens on `127.0.0.1` only. Its actions also require a custom header, so other
  websites open in your browser can't trigger them.

## Developer mode

Inspect your repo, optionally click **Run**, then open the **Developer mode** section. It
makes three files, each with a **Copy** button. If you ran the project first, the packages
Repo Builder had to add go into the recipe. Add the files to your repo:

| File in your repo | What it is |
|---|---|
| `repo-builder.json` | The recipe: app type, entry file, extra packages and key **names** |
| `.repo-builder/check.py` | A copy of `check.py` from this project |
| `.github/workflows/repo-builder.yml` | The workflow in Stage 3 of [repo-builder.md](../repo-builder.md) |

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
projects, run it from source as above.

## Tests

```powershell
.venv\Scripts\python -m unittest discover tests -v
```

They don't need Docker.
