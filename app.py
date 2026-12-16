"""Repo Builder: a local app that reads a GitHub repo and runs it in Docker.

Run:  .venv\\Scripts\\python -m uvicorn app:app --reload
Then open http://127.0.0.1:8000
"""
from __future__ import annotations

import uuid
from collections import OrderedDict
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

import inspect_repo
import runner

STATIC = Path(__file__).parent / "static"
MAX_KEPT_CLONES = 10

# Inspection id -> downloaded repo. Stage 2's /run builds from these folders.
CLONES: "OrderedDict[str, Path]" = OrderedDict()


def _forget_clone(inspection_id: str) -> None:
    folder = CLONES.pop(inspection_id, None)
    if folder is not None:
        inspect_repo.remove_tree(folder.parent)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    yield
    runner.stop_all()  # remove every container and image we started
    for inspection_id in list(CLONES):
        _forget_clone(inspection_id)


app = FastAPI(title="Repo Builder", lifespan=lifespan)


def require_header(x_repo_builder: str | None = Header(default=None)) -> None:
    """Other websites open in the browser can't send this header without a CORS preflight,
    which this app never approves. So only our own page can trigger actions."""
    if x_repo_builder != "1":
        raise HTTPException(status_code=403, detail="Missing the X-Repo-Builder header.")


class InspectRequest(BaseModel):
    url: str


@app.get("/")
def index() -> FileResponse:
    return FileResponse(STATIC / "index.html")


@app.post("/inspect", dependencies=[Depends(require_header)])
def inspect(req: InspectRequest) -> dict:
    """Takes a link, returns the app type, problems found and install steps."""
    try:
        owner, name = inspect_repo.parse_github_url(req.url)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    try:
        folder = inspect_repo.clone(owner, name)
    except inspect_repo.CloneError as e:
        raise HTTPException(status_code=400, detail=str(e))

    result = inspect_repo.inspect_folder(folder)

    inspection_id = uuid.uuid4().hex[:12]
    CLONES[inspection_id] = folder
    while len(CLONES) > MAX_KEPT_CLONES:
        _forget_clone(next(iter(CLONES)))

    return {"id": inspection_id, "repo": {"owner": owner, "name": name,
                                          "url": f"https://github.com/{owner}/{name}"}, **result}


class RunRequest(BaseModel):
    inspection_id: str
    # Key name -> value the user typed. Held in memory only, never saved or logged.
    keys: dict[str, str] = {}
    # Guessed package names the user ticked. Only these guesses get installed.
    confirmed_packages: list[str] = []


@app.post("/run", dependencies=[Depends(require_header)])
def run(req: RunRequest) -> dict:
    """Starts the Docker build for an inspected repo and returns a job ID."""
    folder = CLONES.get(req.inspection_id)
    if folder is None or not folder.is_dir():
        raise HTTPException(status_code=404, detail="That inspection has expired. Paste the link again.")
    inspection = inspect_repo.inspect_folder(folder)
    try:
        job = runner.start_job(inspection, folder, req.keys, req.confirmed_packages)
    except (runner.JobError, ValueError) as e:
        raise HTTPException(status_code=400, detail=str(e))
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
