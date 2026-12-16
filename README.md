<p align="center"><img src="static/logo-cyberpunk.svg" width="112" alt="Repo Builder logo"></p>

<h1 align="center">Repo Builder</h1>

<p align="center">From GitHub link to running app.</p>

<p align="center"><a href="https://github.com/Maze006/woxsen-hackthon-thingy-1/releases/latest/download/RepoBuilder.exe"><img src="https://img.shields.io/badge/Download_for_Windows-RepoBuilder.exe-1f5fd1?style=for-the-badge" alt="Download RepoBuilder.exe for Windows"></a></p>

Paste a public GitHub link. Repo Builder reads the code without running it, shows you what
would break, then runs the project in Docker on your computer and opens it.

## How to use it

1. **Download** `RepoBuilder.exe` with the button above and double-click it. You don't need Python.
2. If Windows says it protected your PC, click **More info**, then **Run anyway**. It says this
   because the file isn't signed.
3. If Git or Docker Desktop is missing, it offers to install it. Type `y`. Docker Desktop may
   need a restart.
4. Your browser opens by itself. Click **Open Repo Builder**.
5. Paste a GitHub link and click **Inspect**, then **Run**, then **Open app**.

Keep the black window open while you use it. Closing it stops everything. Next time, just
double-click the file again.

**Closed the tab?** Go to `http://127.0.0.1:8000`, or `http://127.0.0.1:8000/app` to skip the
landing page. If that doesn't work, use the address shown in the black window.

**No project to try?** Paste `https://github.com/Maze006/demo-fixed`.

## What it works with

| Works | Not yet |
|---|---|
| Streamlit, Flask, FastAPI | Next.js, Express, Django, PHP |
| Plain HTML | Projects that need a database or a graphics card |
| Vite and Create React App | Private repos and phone apps |

It points to missing packages, missing files, keys you need and paths that only exist on one
laptop, with the file and line. It adds well-known missing Python packages for you, but never
changes the project's code.

## Is it safe?

- Nothing runs until you have seen the steps and clicked **Run**.
- The project's code runs only inside Docker, with limited memory, processor use and
  permissions. That lowers the risk but doesn't remove it.
- Keys you type are kept in memory and never logged, but **the project you run can read them**.

## For developers

Prove that your own project works on Windows, Mac and Linux, run Repo Builder from source, or
build the `.exe`: see [docs/developers.md](docs/developers.md).
