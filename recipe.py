"""Stage 4: load, check and save the recipe, repo-builder.json.

A recipe comes from a stranger's repo, so it only ever holds facts (type, file, package
names, key names). It never holds a command: we build the start command ourselves.

The rules live in check.py, because that file is copied into the developer's repo and can't
import this one. Importing them keeps the two from drifting apart.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import check
import inspect_repo
from check import KINDS, RECIPE_NAME, RecipeError, check_fields

__all__ = ["KINDS", "RECIPE_NAME", "RecipeError", "check_fields", "load", "validate", "save",
           "dumps", "from_inspection"]

_BARE_NAME = re.compile(r"[A-Za-z0-9._-]+")


def load(folder) -> dict | None:
    """The checked recipe in folder, or None if there is no recipe file.
    Raises RecipeError if there is one but it breaks a rule."""
    return check.read_recipe(folder)


def validate(data, folder) -> dict:
    """Check every rule, including that "entry" is a file inside folder. Returns a clean copy."""
    return check.validate(data, folder)


def dumps(recipe: dict) -> str:
    """The text of repo-builder.json."""
    return json.dumps(check_fields(recipe), indent=2) + "\n"


def save(recipe: dict, folder) -> Path:
    """Check the recipe against folder, then write folder/repo-builder.json."""
    text = dumps(validate(recipe, folder))
    path = Path(folder) / RECIPE_NAME
    if path.is_symlink():
        raise RecipeError(f"{RECIPE_NAME} is a link. Delete it, then save again.")
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


def from_inspection(result: dict, added_packages=()) -> dict:
    """Build a recipe from inspect_repo.inspect_folder()'s result.

    added_packages: packages that had to be added for the app to run (Stage 2's rebuilds,
    or guesses the user confirmed). Guesses nobody confirmed are left out.
    """
    refused = [p["message"] for p in result.get("problems", []) if p.get("type") == "unsupported"]
    if refused or not result.get("supported"):
        raise RecipeError(refused[0] if refused else "This project is not supported yet.")

    packages: dict[str, str] = {}
    for spec in [*result.get("extra_packages", []), *added_packages]:
        if not check.is_package(spec):
            raise RecipeError(f"{str(spec)[:80]!r} is not a valid package name.")
        name = inspect_repo.normalize(_BARE_NAME.match(spec)[0])
        kept = packages.get(name)
        # One entry per package. A later one only wins if it adds a version limit.
        if kept is None or (_BARE_NAME.fullmatch(kept) and not _BARE_NAME.fullmatch(spec)):
            packages[name] = spec

    data = {"version": 1, "kind": result["kind"], "python": check.PYTHON_VERSION,
            "entry": result["entry"]}
    if result["kind"] != "streamlit":
        data["app"] = result["app"]
    data["extra_packages"] = list(packages.values())
    # Names such as st.secrets["api-key"] can't be environment variables, so leave them out.
    data["keys"] = [k for k in result.get("keys", []) if check.is_key_name(k)]
    return check_fields(data)
