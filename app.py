"""Repo Builder: a local app that reads a GitHub repo and runs it in Docker.

A repo's repo-builder.json is followed when it passes every check (modes.py).

Run:  .venv\\Scripts\\python -m uvicorn app:app --reload
Then open http://127.0.0.1:8000 (landing page) or http://127.0.0.1:8000/app (the app)
"""
from __future__ import annotations

import uuid
from collections import OrderedDict
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

import inspect_repo
import modes
import recipe
import runner

STATIC = Path(__file__).parent / "static"
MAX_KEPT_CLONES = 10

# Inspection id -> downloaded repo. Stage 2's /run builds from these folders.
CLONES: "OrderedDict[str, Path]" = OrderedDict()
# Job id -> inspection id, so developer mode only takes packages from a run of the same repo.
JOB_INSPECTIONS: dict[str, str] = {}


def _clone_or_404(inspection_id: str) -> Path:
    folder = CLONES.get(inspection_id)
    if folder is None or not folder.is_dir():
        raise HTTPException(status_code=404, detail="That inspection has expired. Paste the link again.")
    return folder


def _forget_clone(inspection_id: str) -> None:
    folder = CLONES.pop(inspection_id, None)
    if folder is not None:
        inspect_repo.remove_tree(folder.parent)


def _trim_clones() -> None:
    """Delete the oldest downloads beyond the limit, but never one a job is still using.
    A job lets go of its download when it stops or fails."""
    in_use = {JOB_INSPECTIONS.get(job.id) for job in list(runner.JOBS.values()) if job.active}
    for inspection_id in list(CLONES)[:-1]:  # the newest is the one on the user's screen
        if len(CLONES) <= MAX_KEPT_CLONES:
            break
        if inspection_id not in in_use:
            _forget_clone(inspection_id)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    yield
    runner.stop_all()  # remove every container and image we started
    for inspection_id in list(CLONES):
        _forget_clone(inspection_id)


app = FastAPI(title="Repo Builder", lifespan=lifespan)
# Only the landing page's own styles and scripts.
app.mount("/landing", StaticFiles(directory=STATIC / "landing"), name="landing")


def require_header(x_repo_builder: str | None = Header(default=None)) -> None:
    """Other websites open in the browser can't send this header without a CORS preflight,
    which this app never approves. So only our own page can trigger actions."""
    if x_repo_builder != "1":
        raise HTTPException(status_code=403, detail="Missing the X-Repo-Builder header.")


class InspectRequest(BaseModel):
    url: str


@app.get("/")
def landing() -> FileResponse:
    return FileResponse(STATIC / "landing.html")


@app.get("/app")
def index() -> FileResponse:
    return FileResponse(STATIC / "index.html")


@app.get("/health")
def health() -> dict:
    """The app is up (it answered), and whether Docker is running."""
    return {"status": "ok", "docker": runner.docker_ok()}


@app.post("/inspect", dependencies=[Depends(require_header)])
def inspect(req: InspectRequest) -> dict:
    """Takes a link, returns the app type, problems found and install steps.

    They come from the repo's recipe if it has a valid one ("label" says which), and then
    "results" holds GitHub's test results for the three systems.
    """
    try:
        owner, name = inspect_repo.parse_github_url(req.url)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    try:
        folder = inspect_repo.clone(owner, name)
    except inspect_repo.CloneError as e:
        raise HTTPException(status_code=400, detail=str(e))
    # Git's own folder differs on every download, which would make Docker reinstall every
    # package each time (the Dockerfile copies the whole folder before installing).
    if (folder / ".git").is_dir():
        inspect_repo.remove_tree(folder / ".git")

    plan = modes.plan_for(folder, inspect_repo.inspect_folder(folder))
    results = modes.results_for(owner, name) if plan["source"] == "recipe" else None

    inspection_id = uuid.uuid4().hex[:12]
    CLONES[inspection_id] = folder
    _trim_clones()

    return {"id": inspection_id, "repo": {"owner": owner, "name": name,
                                          "url": f"https://github.com/{owner}/{name}"},
            **plan, "results": results}


class RunRequest(BaseModel):
    inspection_id: str
    # Key name -> value the user typed. Held in memory only, never saved or logged.
    keys: dict[str, str] = {}
    # Guessed package names the user ticked. Only these guesses get installed.
    confirmed_packages: list[str] = []


@app.post("/run", dependencies=[Depends(require_header)])
def run(req: RunRequest) -> dict:
    """Starts the Docker build for an inspected repo and returns a job ID."""
    folder = _clone_or_404(req.inspection_id)
    plan = modes.plan_for(folder, inspect_repo.inspect_folder(folder))
    try:
        job = runner.start_job(plan, folder, req.keys, req.confirmed_packages)
    except (runner.JobError, ValueError) as e:
        raise HTTPException(status_code=400, detail=str(e))
    JOB_INSPECTIONS[job.id] = req.inspection_id
    return {"job_id": job.id}


@app.get("/jobs/{job_id}")
def job_status(job_id: str) -> dict:
    """Current step, log, web address or explained error."""
    job = runner.JOBS.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="No such job.")
    return job.to_dict()


@app.post("/stop/{job_id}", dependencies=[Depends(require_header)])
def stop(job_id: str) -> dict:
    """Stops and removes the container and its image."""
    job = runner.stop_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="No such job.")
    return job.to_dict()


class FilesRequest(BaseModel):
    inspection_id: str
    # A run of the same inspection, so the packages it had to add go into the recipe.
    job_id: str | None = None


@app.post("/developer/files", dependencies=[Depends(require_header)])
def developer_files(req: FilesRequest) -> dict:
    """The recipe, check.py and the GitHub Actions file the developer adds to their repo."""
    folder = _clone_or_404(req.inspection_id)
    added: list[str] = []
    if req.job_id is not None:
        job = runner.JOBS.get(req.job_id)
        if job is None or JOB_INSPECTIONS.get(req.job_id) != req.inspection_id:
            raise HTTPException(status_code=404, detail="That run doesn't belong to this repo.")
        added = list(job.added_packages)
    inspection = inspect_repo.inspect_folder(folder)
    try:
        files = modes.developer_files(folder, inspection, added)
    except recipe.RecipeError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"files": files, "added_packages": added}


@app.get("/developer/results")
def developer_results(owner: str, name: str) -> dict:
    """GitHub's newest test result for Windows, Mac and Linux. "error" says why if there's none."""
    return modes.results_for(owner, name)
