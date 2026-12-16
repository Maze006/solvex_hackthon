# Repo Builder: rest of the plan (handoff)

Last updated 2026-12-16, 15:15. This file lets anyone, another person or another Claude account, pick up where the main chat stopped. Read it first, then `repo-builder.md` (the spec). The spec wins if the two disagree.

## To take over, paste this into a new chat

> Read `REST-OF-PLAN.md` and `repo-builder.md` in `D:\denos\woxsen hackthon thingy\repo-builder`. Run the tests. Check which items under "What's left" are already done, using the git checks given there. Then do the first item that isn't done. Follow "Rules" strictly. Update the status table in `REST-OF-PLAN.md` after each item.

## Where things are

| What | Where |
|---|---|
| Code | `D:\denos\woxsen hackthon thingy\repo-builder` (git, branch `main`) |
| GitHub | https://github.com/Maze006/woxsen-hackthon-thingy-1. Pushed up to `2156ffb` (all five stages) |
| Python | `.venv` (Python 3.13 with fastapi, uvicorn and httpx). The containers and CI use 3.12 |
| Run the app | `.venv\Scripts\python -m uvicorn app:app --reload`, then open http://127.0.0.1:8000 |
| Run the tests | `.venv\Scripts\python -m unittest discover tests -v` |
| Spec | `repo-builder.md` |

## Status

| Stage | State | Commit | Checked by |
|---|---|---|---|
| 1 · Read the repo | Done | `0a72e0b` | Main chat: 18 tests pass; `demo-broken` shows PyYAML at `app.py:3` and the `C:/Users` path at `app.py:10` |
| 2 · Run in Docker | Done | `15cdd3b` | Sub-chat ran it in real Docker through the page. `demo-fixed` opens. `demo-broken` gets PyYAML added, then explains the path with file and line. The retry loop, `st.secrets` keys and cleanup also checked. First build about 135 s, repeat about 20 s. Re-run on a second laptop at 15:00: both demos behave as described, and Stop leaves no container or image |
| 3 · Developer-mode modules | Done (modules only) | `326fc93` | Main chat: 79 tests pass, 1 skipped. `check.py` passed on `demo-fixed` locally (Python 3.13) |
| 4 · Connect the modes | Done | `d2df22d`, `28c074f`, `2156ffb` | Second laptop: `demo-fixed` runs from its recipe with the Tested recipe label, the page makes the three developer files, and `/health` is right with Docker reachable and unreachable |
| 5 · Finish (files) | Done | `9f0ada0`, README in `0b20f9d` | Repo Builder's own CI passed on `2156ffb`. Known limit: Run doesn't work when Repo Builder itself runs inside a container, so run it locally |

Routes that exist now:
- `GET /` and `POST /inspect`.
- `POST /run`: body `{inspection_id, keys: {NAME: value}, confirmed_packages: [...]}`, returns `{job_id}`.
- `GET /jobs/{id}`: returns `{id, kind, state, step, log, url, error, added_packages, attempts}`.
- `POST /stop/{id}`.
- `GET /health`, `POST /developer/files` and `GET /developer/results`.

## What's left, in order

### 1. Finish Stage 4: connect the modes (DONE)

**Already done?** Run `git log --oneline --grep "Stage 4 works"`. If it prints a commit, go straight to the checks in item 3.

**Files:**
- `modes.py` (exists)
- `tests/test_modes.py`
- `app.py`
- `static/index.html`

**What it needs:**
- `/inspect` calls `modes.plan_for(folder, inspection)`:
  - A valid `repo-builder.json` gives the label "Tested recipe".
  - No recipe gives "No recipe, best guess".
  - An invalid recipe falls back to the best guess and says plainly why the recipe was refused.
  - When there is a recipe, also return `github_ci.latest_results(owner, name)`. Time out instead of hanging, and show "results unavailable" with the reason.
- `/run` uses the plan, not the raw inspection. We always build the start command ourselves and never run one taken from the recipe.
- `POST /developer/files`:
  - Takes an inspection id and an optional job id, so the packages Stage 2 added are included.
  - Requires the `X-Repo-Builder: 1` header.
  - Returns `github_ci.developer_files(recipe)`.
- `GET /developer/results?owner=&name=` returns `github_ci.latest_results`.
- `GET /health` returns that the app is up plus `runner.docker_ok()`.
- Page:
  - The label, with ✓/✗ for Windows, Mac and Linux.
  - A Developer mode section with the three files, each with a copy button.
  - Say "works on Windows, Mac and Linux", never "all devices".

**Done when:** `tests/demo-fixed` runs from its recipe and shows its label, all tests pass, and you commit with "Stage 4 works".

### 2. Finish Stage 5: the project's own files (DONE)

**Already done?** Run `git log --oneline --grep "Stage 5"`.

**What it needs:**
- `requirements.txt`: the app's own dependencies, pinned.
- `Dockerfile`:
  - `python:3.12-slim` plus git and the Docker CLI, running uvicorn on 0.0.0.0:8000.
  - Note that it only works with the host's Docker socket mounted, and should be published on `127.0.0.1` only. Running it locally is the normal way.
- `.dockerignore`.
- `.github/workflows/ci.yml`:
  - Python 3.12 on Windows, Mac and Linux with `fail-fast: false`, running the unittest suite.
  - A separate ubuntu job runs `docker build .`.
  - `permissions: contents: read`.
- `README.md`:
  - What it does and what isn't supported yet.
  - Requirements: Python 3.12, Git, Docker Desktop, and `gh` for developer-mode results.
  - The run steps, the safety rules (spec section 6), and the developer-mode flow.
  - Only claim what the code does.

**Done when:**
- `docker build -t repo-builder-self .` passes. Remove the image afterwards.
- The tests pass.
- You commit with "Stage 5: project Dockerfile, CI and README".

### 3. Check everything, on this laptop (DONE on a second laptop, 15:00)

Done there with Python 3.14, through the app's routes and page. Docker off was simulated by pointing the app at a Docker address that doesn't exist. After `gh auth login`, the page showed GitHub's real ✓/✗ for `demo-fixed`: passed on all three. First builds took 109 s and 137 s, and a repeat about 14 s. Repeat these checks on the laptop used for the demo.

1. Run the full test suite. Everything should pass except the 1 symlink skip on Windows.
2. Start the app and open the page.
3. Paste `tests/demo-broken`'s GitHub link, or use the local folder through the same code path. Check that:
   - it shows both problems with file and line;
   - Run adds PyYAML;
   - you then get a clear explanation of the `C:/Users/me/Desktop/sales.csv` path, not a blank page.
4. Run `demo-fixed`: it opens in the browser. Then click Stop: no `rb-` container or image is left (`docker ps -a`, `docker images`).
5. Check `/health` with Docker on, then with Docker off. With it off, the page should say "Open Docker Desktop and try again."

### 4. Owner-only steps (an agent shouldn't do these without the owner's OK)

1. **GitHub's command-line tool: DONE.** Logged in as `Maze006` with the `workflow` scope (checked at 14:20). `actions/checkout@v7` and `actions/setup-python@v7` both exist. Kept for reference:
   ```powershell
   winget install --id GitHub.cli
   ```
   Open a new terminal, then:
   ```powershell
   gh auth login --scopes workflow
   ```
   Choose GitHub.com, HTTPS, yes to git login, then browser login. Check with `gh auth status`.
2. **Publish the two demo repos: DONE (14:13).** https://github.com/Maze006/demo-fixed and https://github.com/Maze006/demo-broken, published from copies in `D:\denos\woxsen hackthon thingy\demo-repos\`. Commands kept for reference:
   ```powershell
   Copy-Item -Recurse 'D:\denos\woxsen hackthon thingy\repo-builder\tests\demo-fixed' "$HOME\demo-fixed"
   cd 'D:\denos\woxsen hackthon thingy\repo-builder'
   .venv\Scripts\python -c "import sys, pathlib, recipe, github_ci; root = pathlib.Path(sys.argv[1]); [((root / p).parent.mkdir(parents=True, exist_ok=True), (root / p).write_text(t, encoding='utf-8', newline='\n')) for p, t in github_ci.developer_files(recipe.load(root)).items()]" "$HOME\demo-fixed"
   cd "$HOME\demo-fixed"; git init -b main; git add .; git commit -m "demo-fixed"; gh repo create demo-fixed --public --source . --push
   ```
   For `demo-broken`, copy `tests\demo-broken` the same way and use `gh repo create demo-broken --public --source . --push`. It gets no developer files.
3. **Three results: DONE.** The first run of `demo-fixed` passed on Windows, Mac and Linux in under a minute each: https://github.com/Maze006/demo-fixed/actions/runs/49756178126. `github_ci.latest_results('Maze006', 'demo-fixed')` reads them. Any app process started before `gh` was installed needs `C:\Program Files\GitHub CLI` added to its PATH, or a new terminal.
4. **Push this project's `main`: DONE** up to `2156ffb`. Later work still needs the owner's OK to push.

### 5. Demo prep (spec sections 7 and 9)

- [ ] Run `docker pull python:3.12-slim`, then build both demos once so the on-stage build is fast.
- [ ] Get green ✓ results for `demo-fixed` before going on stage.
- [ ] Run the full 3-minute demo three times: problem, fail, developer mode, user mode, close.
- [ ] Record a backup video.
- [ ] Stop adding features at 4:30 into the event.
- [ ] Have a phone hotspot ready, in case the venue Wi-Fi is slow.

## Known gaps (not tested yet)

- Python 3.12 isn't installed on this laptop. `check.py` passed on 3.12 on Windows, Mac and Linux in GitHub Actions, and Repo Builder's own CI (`ci.yml`) passed on `2156ffb`.
- One test in `tests/test_recipe.py` is skipped on Windows, because this account can't create symlinks. A folder-junction test covers the same escape.

## Small fixes found

- **Clone deleted during a build: DONE** in `28c074f`.
- **Flask not listed: DONE.** A missing `flask`, `streamlit`, `fastapi` or `uvicorn` now goes into `extra_packages`. Before, the page listed them as guesses when the code imported them.
- **Tests left folders in the temp folder: DONE.** A test file that makes temp folders should import `setUpModule` from `tests/temp_folder.py`.
- **Key source not shown:** in `inspect_repo.py`, key problems could say whether each key is an environment variable or a Streamlit secret, as a `where` field, so the page can label `st.secrets` keys.
- **Keys visible in `docker inspect`:** typed key values show up in `docker inspect`'s Env, as any `-e` value does. They're not in the image, the log or the job JSON. Mention this if judges ask about safety.

## Rules for whoever takes over

1. **Safety (spec section 6):**
   - A stranger's code runs only in Docker.
   - Nothing runs before the user clicks Run.
   - The app listens on `127.0.0.1` only.
   - `/run`, `/stop` and `/developer/files` need the `X-Repo-Builder: 1` header.
   - Key values are kept in memory only, never saved or logged.
2. **Scope (spec section 2):** Streamlit, Flask and FastAPI only. We only add missing packages; everything else is explained, not auto-fixed.
3. **If several agents work in this folder at once:**
   - Each one owns named files.
   - Everyone stays on `main`, with no branch switching, stash or reset.
   - Stage by explicit path, never `git add .`. Commit with `git commit -m "..." -- <paths>`.
   - If git reports `index.lock`, wait and retry. Never delete it.
4. Commit after every stage that passes its "Done when" test.
5. Don't push, create GitHub repos or publish anything without the owner's OK.

## If time runs short

| Not finished by | Do this |
|---|---|
| Stage 4 wiring | Skip the label and describe the recipe in the pitch. Developer files can be shown from the CLI one-liner in owner step 2 |
| Real GitHub results | Show GitHub's own Actions page for `demo-fixed` instead of the page's ✓/✗ |
| Stage 5 Dockerfile/CI | Keep `/health` and the README, and say the Dockerfile is next |

## Sub-chats that built this (they may be gone)

| Track | Session | Model · effort | State at handoff |
|---|---|---|---|
| Stage 2 Docker | `local_2b856798-0b62-4439-b338-5136ee5c9e27` | Opus 5.5 · high | Committed `15cdd3b`, writing its report |
| Stage 3 modules | `local_6e4714c3-dab2-42f2-9bb5-866910b55080` | Sonnet 5.5 · high | Done, `326fc93` |
| Stage 4 connect | `local_8b3e1c43-433f-4706-a18f-6205872c14c0` | Sonnet 5.5 · high | Working on routes and page |
| Stage 5 finish | `local_3280987f-aeba-4f96-86b7-24bd3e889cf4` | Sonnet 5.5 · medium | Working, files not committed |
