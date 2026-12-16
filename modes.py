"""Stage 4: connect user mode and developer mode through the recipe.

User mode follows the repo's repo-builder.json when it passes every check, and otherwise
uses Stage 1's detection. The recipe only supplies facts (type, file, package names, key
names). The start command is always built by us, from those checked facts.

Developer mode turns an inspection, plus the packages Stage 2 had to add, into the three
files the developer adds to their repo.
"""
from __future__ import annotations

import re
import threading
from pathlib import Path

import github_ci
import inspect_repo
import recipe
import sites

TESTED = "Tested recipe"
GUESS = "No recipe, best guess"
RESULTS_TIMEOUT = 12  # seconds to wait for GitHub before the page goes on without results

_NAME = re.compile(r"[A-Za-z0-9._-]+")


def _package_name(spec: str) -> str:
    """"pandas>=2" -> "pandas" (normalized)."""
    return inspect_repo.normalize(_NAME.match(spec)[0])


def _printable(text: str) -> str:
    """A refusal can quote the stranger's file. Drop characters that can't be sent as JSON."""
    return text.encode("utf-8", "replace").decode("utf-8")


def plan_for(folder, inspection: dict) -> dict:
    """What to run for the project in folder.

    The result has the same shape as inspect_repo.inspect_folder()'s, so the page and
    runner.start_job take it as it is, plus:

      label         "Tested recipe" or "No recipe, best guess"
      source        "recipe" or "detection"
      recipe        the checked recipe, or None
      recipe_error  why the repo's recipe was refused, or None
    """
    try:
        data = recipe.load(folder)
        error = None
    except recipe.RecipeError as e:
        data, error = None, _printable(str(e))
    except OSError:
        data, error = None, f"{recipe.RECIPE_NAME} couldn't be read."

    if data is None:
        return {**inspection, "label": GUESS, "source": "detection", "recipe": None,
                "recipe_error": error}

    listed = {_package_name(p) for p in data["extra_packages"]}
    plan = {
        **inspection,
        "supported": True,
        "kind": data["kind"],
        "entry": data["entry"],
        "app": data.get("app"),
        "extra_packages": list(data["extra_packages"]),
        "guessed_packages": [p for p in inspection.get("guessed_packages", [])
                             if _package_name(p) not in listed],
        "keys": list(data["keys"]),
        "problems": _problems_with_recipe(inspection.get("problems", []), listed, data["keys"]),
        "label": TESTED,
        "source": "recipe",
        "recipe": data,
        "recipe_error": None,
    }
    plan["install_steps"] = inspect_repo.install_steps(plan)
    return plan


def _problems_with_recipe(problems: list[dict], listed: set[str], keys: list[str]) -> list[dict]:
    """Stage 1's findings, reworded where the recipe changes what will happen."""
    out = []
    for p in problems:
        kind = p.get("type")
        if kind == "unsupported" and p.get("file") is None:
            continue  # "couldn't find an app": the recipe says where it is
        if kind == "missing_package":
            if _package_name(p["package"]) in listed:
                continue  # the recipe installs it
            if not p.get("guess"):
                p = {**p, "message": (
                    f"The project imports {p['module']}, but neither requirements.txt nor the "
                    f"recipe lists {p['package']}. It is only added if the app fails without it.")}
        if kind == "key" and p.get("name") not in keys:
            p = {**p, "message": (
                f"The code reads {p['name']}, but the recipe doesn't list it, so you won't be "
                "asked for it.")}
        out.append(p)
    return out


# ---------------------------------------------------------------- developer mode


def developer_recipe(folder, inspection: dict, added_packages=()) -> dict:
    """The recipe to hand the developer.

    A valid recipe already in the repo keeps its type, file, packages and keys. What the
    code needs and Stage 2 added (added_packages) is put on top. Guesses nobody confirmed
    stay out. Raises recipe.RecipeError if the project can't have a recipe.
    """
    plan = plan_for(folder, inspection)
    if plan["kind"] in sites.KINDS:
        raise recipe.RecipeError("Developer mode only works for Streamlit, Flask and FastAPI projects. "
                                 "Websites are not supported yet.")
    merged = {
        **plan,
        "extra_packages": [*plan.get("extra_packages", []), *inspection.get("extra_packages", [])],
        "keys": list(dict.fromkeys([*plan.get("keys", []), *inspection.get("keys", [])])),
    }
    return recipe.from_inspection(merged, added_packages)


def developer_files(folder, inspection: dict, added_packages=()) -> dict[str, str]:
    """{path inside the developer's repo: file text} for the three files."""
    return github_ci.developer_files(developer_recipe(folder, inspection, added_packages))


# ---------------------------------------------------------------- GitHub's results


def results_for(owner: str, name: str, timeout: float = RESULTS_TIMEOUT) -> dict:
    """github_ci.latest_results, but never makes the page wait longer than timeout.

    Same shape; "error" says why results are unavailable.
    """
    box: list[dict] = []
    worker = threading.Thread(target=lambda: box.append(github_ci.latest_results(owner, name)),
                              daemon=True, name="rb-results")
    worker.start()
    worker.join(timeout)
    if box:
        return box[0]
    reason = ("GitHub took too long to answer. Try again." if worker.is_alive()
              else "Something went wrong while reading the results.")
    return {"error": reason, "run_url": None, "commit": None,
            "results": dict.fromkeys(github_ci.OSES)}
