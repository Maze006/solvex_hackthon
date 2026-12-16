"""Repo Builder: a local app that reads a GitHub repo and (later) runs it in Docker.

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
