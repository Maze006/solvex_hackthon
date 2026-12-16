# Repo Builder

**Track:** 05 Cloud Computing and DevOps · **Time:** 5 hours · **API keys needed:** none

Paste a GitHub link and the project sets itself up and opens, ready to use. Developers can also check that their project works on Windows, Mac and Linux.

**The problem, from the organisers' slide:** most student projects only ever run on a laptop.

## 1. What we're building

| Mode | Who it's for | What happens |
|---|---|---|
| **User mode** | Anyone who wants to run a project | Paste link → see what will be installed → click Run → the app opens |
| **Developer mode** | The project's owner | Find what would break on other computers → fix it → test on three systems → save a recipe |

**The recipe connects the two modes.** It is a small file, `repo-builder.json`, saved in the project's repo. User mode follows it instead of guessing.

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

- `kind` is `streamlit`, `flask` or `fastapi`. Flask and FastAPI also need `"app"`, the name of the app variable.
- `extra_packages` lists only what is missing from `requirements.txt`.
- `keys` holds the **names** of keys, never their values.
- The ✓/✗ results are not stored here. They come from GitHub's own test results, so nobody can type in a fake ✓.

## 2. What we're not building

Say "not supported yet" for all of these:

- Anything other than Streamlit, Flask and FastAPI
- Projects that need a database
- Private repos, phone apps and projects that need a graphics card
- Automatic fixing of code. We only add missing packages. Everything else is explained, and the developer fixes it.

Say "works on Windows, Mac and Linux". Never say "works on all devices".

## 3. How it fits together

```text
Browser page  ->  FastAPI app on your laptop
                    |- inspect_repo.py  downloads the repo and reads the code
                    |- recipe.py        loads, checks and saves the recipe
                    |- runner.py        builds and runs the project in Docker
                    '- github_ci.py     writes the test file, reads the results
                                        |
                                        '-> GitHub Actions: Windows, Mac, Linux
```

It has to be a local app, because a normal website can't install things on someone's computer.

```text
repo-builder/
  app.py            routes and /health
  inspect_repo.py   detection (don't name it inspect.py, Python already has one)
  recipe.py
  runner.py
  github_ci.py
  check.py          copied into the developer's repo, runs on all three systems
  static/index.html one plain HTML page, no React
  tests/            two tiny sample projects: one broken, one fixed
  Dockerfile
  .github/workflows/ci.yml
```

| Route | Does |
|---|---|
| `GET /health` | Confirms the app is up and Docker is running |
| `POST /inspect` | Takes a link, returns the app type, problems found and install steps |
| `POST /run` | Starts the build, returns a job ID |
| `GET /jobs/{id}` | Current step, log, web address or explained error |
| `POST /stop/{id}` | Stops and removes the container |
| `POST /developer/files` | Returns the recipe, `check.py` and the GitHub Actions file |
| `GET /developer/results` | ✓/✗ for each system |

## 4. Before the event

- [ ] **Ask the organisers whether you can bring code you've already written.** If not, use this plan to practise, then rebuild on the day.
- [ ] Install Python 3.12, Git and Docker Desktop.
- [ ] Open Docker Desktop and run `docker run hello-world`. Stages 2 and 4 depend on this working.
- [ ] Run `docker pull python:3.12-slim`, so you don't depend on venue Wi-Fi.
- [ ] Install GitHub's command-line tool and run `gh auth login`.
- [ ] Set up five repos you trust by hand in Docker. Write down everything that breaks, because those are the errors to handle first.
- [ ] Make two public demo repos: `demo-broken` and `demo-fixed` (see section 7).
- [ ] Do one full practice build if you can.

## 5. Build plan

### First 10 minutes · Set up the folder

Set up only the folder and tools. Each stage adds its own files. In PowerShell:

```powershell
mkdir repo-builder
cd repo-builder
git init
Set-Content .gitignore ".venv/"
python -m venv .venv
.venv\Scripts\python -m pip install fastapi uvicorn
```

Copy this file into the folder, then open the folder in Antigravity.

**Run the app** (from the end of Stage 1 onwards), then open `http://127.0.0.1:8000`:

```powershell
.venv\Scripts\python -m uvicorn app:app --reload
```

**Save after every stage that works**, so you can go back if the next one breaks something:

```powershell
git add .
git commit -m "Stage 1 works"
```

### How to work

Work in this order. Don't start a stage until the one before it passes its "Done when" test.

With an AI coding tool, add this file to the project and use one prompt per stage:

> Read repo-builder.md. Build only Stage 1. Follow section 2 strictly. Stop when the "Done when" test passes and show me the result.

For Stage 1, also ask for a plain page where you paste a link and see the app type and problems found.

Don't ask for the whole app at once. If it breaks, you won't know which part caused it. When you get an error, paste the whole message and ask the tool to fix only that error.

### Stage 1 · 0:10–1:00 · Read the repo

1. Accept only links shaped like `https://github.com/owner/name`.
2. Download with `git clone --depth 1` into a **new temporary folder each time, outside the project folder**. Inside it, `--reload` can restart the app on every download (it does if the `watchfiles` package is installed). Don't reuse folders either, because on Windows deleting an old clone often fails (Git marks its files read-only).
3. Find the app type by reading the code **without running it** (Python's `ast` module):

| Found in the code | Type |
|---|---|
| `import streamlit` | Streamlit |
| `x = Flask(...)` | Flask, app name `x` |
| `x = FastAPI(...)` | FastAPI, app name `x` |

4. If several files match, prefer the one nearest the top folder, then `app.py`, `main.py` or `streamlit_app.py`.
5. List the problems:
   - Packages imported but missing from `requirements.txt`
   - Paths that exist only on one laptop, such as `C:/Users/...` or `/Users/...`
   - Keys the code reads, such as `os.environ["GEMINI_API_KEY"]`
   - Data files the code opens that aren't in the repo
6. Some packages install under a different name, so keep a small list: `cv2` → `opencv-python-headless`, `yaml` → `PyYAML`, `sklearn` → `scikit-learn`, `PIL` → `Pillow`, `dotenv` → `python-dotenv`, `bs4` → `beautifulsoup4`, `fitz` → `pymupdf`.
7. For any name not on the list, show it to the user as a guess. Don't install it silently.

**Done when:** `demo-broken` shows every planted problem, each with its file and line number.

### Stage 2 · 1:00–2:15 · Run it in Docker

1. Show the install steps and wait for the user to click **Run**.
2. Generate a Dockerfile:

```dockerfile
FROM python:3.12-slim
WORKDIR /app
COPY . .
RUN pip install --no-cache-dir -r requirements.txt
RUN pip install --no-cache-dir PyYAML
CMD ["python", "-m", "streamlit", "run", "app.py", "--server.port", "8000", "--server.address", "0.0.0.0", "--server.headless", "true"]
```

| Type | Start command |
|---|---|
| Flask | `python -m flask --app app:app run --host 0.0.0.0 --port 8000` |
| FastAPI | `python -m uvicorn app:app --host 0.0.0.0 --port 8000` |

3. Build it, then start it with limits:

```bash
docker run -d --name rb-123 -p 127.0.0.1:8501:8000 --memory 2g --cpus 2 --pids-limit 256 --cap-drop ALL --security-opt no-new-privileges -e GEMINI_API_KEY rb-image-123
```

Writing `-e GEMINI_API_KEY` with no value passes the key from the app's own environment, so it never appears in the command or the image.

4. Check the web address every second, for up to 60 seconds.
5. **Streamlit needs a second check.** Its page loads even when the script has crashed, so run this inside the container too:

```python
import sys
from streamlit.testing.v1 import AppTest

at = AppTest.from_file("app.py", default_timeout=30).run()
for e in at.exception:
    print(e.message)
sys.exit(1 if at.exception else 0)
```

6. If a known package is missing, add it and rebuild, up to three times. Remember what was added, because it goes into the recipe.
7. Turn common errors into plain explanations:

| Log contains | Show |
|---|---|
| `No module named 'x'` | The project uses x but doesn't list it in `requirements.txt` |
| `FileNotFoundError` | The project opens a file that isn't in the repo |
| `KeyError` with a key name | This project needs a key called ... |
| `No matching distribution found` | This package version doesn't exist for this Python version |
| `Cannot connect to the Docker daemon` | Open Docker Desktop and try again |

**Done when:** `demo-fixed` opens in the browser from one click, and `demo-broken` shows a clear reason instead of a blank page.

### Stage 3 · 2:15–3:15 · Developer mode

1. Generate three files for the developer to add to their repo: the recipe, `check.py` and this workflow:

```yaml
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
```

`fail-fast: false` matters. Without it, one failure cancels the other two systems.

2. `check.py` uses only built-in Python, so it runs anywhere. It reads the recipe, installs the packages, starts the app, checks that it responds, runs the Streamlit check if needed, then exits with 0 (pass) or 1 (fail).
3. If a key is missing during the test, use the text `placeholder` so the app can still start.
4. Read the results with `gh api`:
   - `repos/OWNER/NAME/actions/workflows/repo-builder.yml/runs?per_page=1` gives the latest run.
   - `repos/OWNER/NAME/actions/runs/RUN_ID/jobs` gives pass or fail for each system.

**Done when:** pushing to `demo-fixed` shows three results on the page.

### Stage 4 · 3:15–4:00 · Connect the modes

1. When user mode opens a link, look for `repo-builder.json` first.
2. If it exists, use it and show a "Tested recipe" label with the three ✓/✗ results.
3. If it doesn't, use Stage 1's detection and show "No recipe, best guess".
4. Check the recipe before using it, because it comes from a stranger's repo:
   - `kind` must be one of the three types.
   - `entry` must be a file inside the repo.
   - Package names may contain only letters, numbers, `.`, `-`, `_` and version symbols.
   - Always build the start command ourselves. Never run a command taken from the file.

**Done when:** `demo-fixed` runs from its recipe and shows its results.

### Stage 5 · 4:00–5:00 · Finish

1. Add the project's own `/health`, Dockerfile and CI file, because the brief asks for them.
2. Test the full demo three times.
3. Record a backup video.
4. Stop adding features at 4:30.

### If you're in a team

- **Person A:** Stages 1 and 2
- **Person B:** Stage 3, starting at 0:00 with a handwritten recipe
- **Person C:** the page, the demo repos and the pitch

### If you fall behind

| Time | Not finished | Do this |
|---|---|---|
| 1:15 | Stage 1 | Support Streamlit only |
| 2:30 | Stage 2 | Drop automatic rebuilding and just show the error |
| 3:30 | Stage 3 | Show GitHub's own results page instead of yours |
| 4:00 | Stage 4 | Skip the label and describe the recipe in the pitch |

## 6. Safety rules

1. A stranger's code runs only inside Docker, never directly on the laptop.
2. Nothing runs until the user has seen the steps and clicked **Run**.
3. Our app listens on `127.0.0.1` only. `/run` must also require a custom header, so other websites open in the browser can't trigger it.
4. Keys are typed in by the user, kept in memory, and never saved or logged.

## 7. Demo (3 minutes)

**`demo-broken`** is a small Streamlit budget app with two planted problems:
- `PyYAML` is missing from `requirements.txt`.
- It opens `C:/Users/me/Desktop/sales.csv`.

**`demo-fixed`** is the same app with both fixed, the recipe added and the GitHub tests already passed.

1. **Problem (20 sec):** "This project works on my laptop. Here's what happens on yours."
2. **Fail (40 sec):** paste `demo-broken`. The missing package is added automatically, then the laptop-only path is explained with its file and line.
3. **Developer mode (60 sec):** show the fix, the recipe and the results on Windows, Mac and Linux.
4. **User mode (40 sec):** paste `demo-fixed` and the app opens.
5. **Close (20 sec):** "The developer proves it once, and everyone else installs it in one click."

Run the GitHub tests before going on stage, and build both demo projects in Docker once so the second build is fast.

## 8. Questions judges may ask

**Don't tools like this already exist?**
GitGo and Pluck install a repo from a link, and Pinokio runs install scripts that people write. Ours checks the project on three systems first, then installs from those tested steps.

**Why not just write a README?**
A README can be wrong or out of date. Our recipe is tested again on every push.

**Is it safe to run a stranger's code?**
It runs in a container with limited memory, processor use and permissions, after the user approves it. That lowers the risk but doesn't remove it.

**What if there's no recipe?**
We make a best guess and label it as a guess. If it fails, we explain why.

## 9. Biggest risks

| Risk | Plan |
|---|---|
| Setup fails on a repo a judge picks | Say which types are supported, and treat a clear explanation as a good result |
| Slow venue Wi-Fi | Use a phone hotspot, with images pulled and demos built beforehand |
| Docker won't start | Test on the same laptop the day before, and keep the backup video ready |
| Mac tests wait in a queue | Show results from an earlier run |

## 10. Finished means

- [ ] One link opens a working app
- [ ] A broken repo gets a clear reason with file and line
- [ ] Three real results from GitHub
- [ ] User mode uses the recipe
- [ ] Backup video recorded
