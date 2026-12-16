"""Websites without a Python app: plain HTML, Vite (React and others) and Create React App.

Detection only reads files. The Dockerfile, the build command and the web server are all
written here: the "scripts" in a repo's package.json are never run, and packages are installed
with their install scripts switched off. (A Vite config file is code, and it does run, but
only inside Docker like everything else.)
"""
from __future__ import annotations

import json
import os
import re
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote

KINDS = ("static", "vite", "cra")
NAMES = {"static": "plain HTML", "vite": "Vite", "cra": "Create React App"}

NODE_IMAGE = "node:22-slim"
SERVER_IMAGE = "python:3.12-slim"  # the same image Python projects use

MAX_BYTES = 1_000_000
MAX_HTML_FILES = 50
MAX_SOURCE_FILES = 2000

# Packages that mean the project needs its own server or build tool.
_UNSUPPORTED = {
    "next": "Next.js", "nuxt": "Nuxt", "gatsby": "Gatsby", "astro": "Astro",
    "@angular/core": "Angular", "@sveltejs/kit": "SvelteKit", "@remix-run/react": "Remix",
    "@react-router/dev": "React Router framework", "expo": "Expo", "react-native": "React Native",
    "electron": "Electron", "express": "Express", "fastify": "Fastify", "koa": "Koa",
    "@nestjs/core": "NestJS",
}
_SKIP = {"node_modules", "__pycache__", "venv", "env", "site-packages", "tests", "test"}
_STATIC_FOLDERS = ["docs", "public", "src", "site", "www", "dist", "build"]
_APP_FOLDERS = ["frontend", "client", "web", "app", "ui"]
_SAFE_FOLDER = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._-]*")  # goes into the Dockerfile
_LAPTOP = re.compile(r"^(?:file:|[A-Za-z]:[\\/])", re.I)
_SCHEME = re.compile(r"^(?:[A-Za-z][A-Za-z0-9+.-]*:|//|#)")
_BUILD_KEY = re.compile(r"import\.meta\.env\.(VITE_\w+)|process\.env\.(REACT_APP_\w+)")


def _problem(kind, file, line, message, **detail):
    return {"type": kind, "file": file, "line": line, "message": message, **detail}


# ---------------------------------------------------------------- detection


def _package(folder: Path) -> dict | None:
    """Every package named in folder/package.json, or None if there's no readable one."""
    path = folder / "package.json"
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_BYTES:
            return None
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError, RecursionError):
        return None
    if not isinstance(data, dict):
        return None
    deps: dict = {}
    for field in ("devDependencies", "dependencies"):
        if isinstance(data.get(field), dict):
            deps.update(data[field])
    return deps


def _manager(folder: Path) -> str:
    if (folder / "pnpm-lock.yaml").is_file():
        return "pnpm"
    if (folder / "yarn.lock").is_file() and not (folder / "package-lock.json").is_file():
        with open(folder / "yarn.lock", encoding="utf-8", errors="replace") as f:
            if "yarn lockfile v1" in f.read(500):
                return "yarn"
    return "npm"


def _subfolders(root: Path, preferred: list[str]) -> list[str]:
    names = [p.name for p in root.iterdir()
             if p.is_dir() and not p.is_symlink() and p.name not in _SKIP
             and _SAFE_FOLDER.fullmatch(p.name)]
    return sorted(names, key=lambda n: (preferred.index(n) if n in preferred else len(preferred), n))


def detect(root: Path) -> dict:
    """What kind of website is in root.

    {"kind", "entry", "folder", "manager", "problems", "notes"}; kind is None when there's
    nothing we can serve, and then "reason" may say what we found instead.
    """
    root = Path(root)
    reason = None
    app_folders = _subfolders(root, _APP_FOLDERS)
    for folder in ["", *app_folders]:
        here = root / folder
        prefix = f"{folder}/" if folder else ""
        deps = _package(here)
        if deps is not None:
            blocked = next((label for dep, label in _UNSUPPORTED.items() if dep in deps), None)
            # A Vite or CRA app may list express for something small, but the rest decide.
            servers = {"Express", "Fastify", "Koa"}
            kind = None
            if "vite" in deps and (here / "index.html").is_file():
                kind = "vite"
            elif "react-scripts" in deps and (here / "public" / "index.html").is_file():
                kind = "cra"
            if kind and (blocked is None or blocked in servers):
                found = {"kind": kind, "entry": prefix + "package.json", "folder": folder,
                         "manager": _manager(here), "problems": [], "notes": _build_notes(here)}
                if blocked:
                    found["notes"].append(f"It also uses {blocked}. Only the website is run, so "
                                          "anything that needs that server won't work.")
                if kind == "cra":
                    found["old_webpack"] = _major(deps["react-scripts"]) < 5
                return found
            if blocked:
                reason = reason or (f"This is a {blocked} project. That kind of project is not "
                                    "supported yet.")
                if not folder:
                    return _nothing(reason)
                continue
        if not folder and (root / "index.html").is_file():
            return _static(root, "", deps is not None)

    with_index = [f for f in _subfolders(root, _STATIC_FOLDERS)
                  if (root / f / "index.html").is_file()]
    known = [f for f in with_index if f in _STATIC_FOLDERS]
    if known or len(with_index) == 1:
        folder = (known or with_index)[0]
        return _static(root, folder, _package(root) is not None)
    return _nothing(reason)


def _nothing(reason):
    return {"kind": None, "reason": reason}


def _major(spec) -> int:
    m = re.search(r"\d+", spec) if isinstance(spec, str) else None
    return int(m[0]) if m else 5


def _static(root: Path, folder: str, has_package: bool) -> dict:
    notes = []
    if has_package:
        notes.append("There is a package.json too. Its build step isn't run; the HTML files are "
                     "served as they are.")
    return {"kind": "static", "entry": f"{folder}/index.html" if folder else "index.html",
            "folder": folder, "manager": None, "problems": _missing_links(root, folder),
            "notes": notes}


def _build_notes(folder: Path) -> list[str]:
    """Values such as VITE_API_KEY are written into the site while it's built. We don't pass
    them in, so say which ones the site will be missing."""
    names: set[str] = set()
    count = 0
    for dirpath, dirnames, filenames in os.walk(folder, followlinks=False):
        dirnames[:] = [d for d in dirnames if d not in _SKIP and not d.startswith(".")]
        for fn in filenames:
            path = Path(dirpath) / fn
            if not fn.endswith((".js", ".jsx", ".ts", ".tsx", ".vue", ".svelte")):
                continue
            if path.is_symlink() or path.stat().st_size > MAX_BYTES:
                continue
            count += 1
            if count > MAX_SOURCE_FILES:
                break
            text = path.read_text(encoding="utf-8", errors="replace")
            names.update(a or b for a, b in _BUILD_KEY.findall(text))
    for env in (".env", ".env.production"):
        path = folder / env
        if path.is_file() and not path.is_symlink() and path.stat().st_size <= MAX_BYTES:
            text = path.read_text(encoding="utf-8", errors="replace")
            names -= set(re.findall(r"^\s*(\w+)\s*=", text, re.M))
    if not names:
        return []
    return ["The site reads these settings, which aren't in the repo and can't be typed in yet: "
            + ", ".join(sorted(names)) + ". It can still open, but the parts that use them may "
            "not work."]


# ---------------------------------------------------------------- broken links in plain HTML


class _Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.found: list[tuple[str, int]] = []
        self.has_base = False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "base":
            self.has_base = True
        value = a.get("src")
        if tag == "link" and {"stylesheet", "icon"} & set((a.get("rel") or "").lower().split()):
            value = a.get("href")
        if tag == "a" and (a.get("href") or "").split("#")[0].split("?")[0].endswith(".html"):
            value = a.get("href")
        if value and value.strip():
            self.found.append((value.strip(), self.getpos()[0]))


def _missing_links(root: Path, folder: str) -> list[dict]:
    """Images, styles, scripts and pages the HTML uses that aren't in the repo.

    Names are compared exactly. Windows ignores capital letters in file names, but the
    container (and most web hosts) don't.
    """
    site = root / folder
    files: set[str] = set()
    for dirpath, dirnames, filenames in os.walk(site, followlinks=False):
        dirnames[:] = [d for d in dirnames if d != ".git"]
        rel = Path(dirpath).relative_to(site).as_posix()
        files.update(fn if rel == "." else f"{rel}/{fn}" for fn in filenames)
    by_lower = {f.lower(): f for f in files}

    problems = []
    pages = [f for f in sorted(files) if f.endswith(".html")
             and not _SKIP & set(f.split("/"))][:MAX_HTML_FILES]
    for page in pages:
        path = site / page
        if path.is_symlink() or path.stat().st_size > MAX_BYTES:
            continue
        links = _Links()
        links.feed(path.read_text(encoding="utf-8", errors="replace"))
        shown = f"{folder}/{page}" if folder else page
        for url, line in links.found:
            if _LAPTOP.match(url):
                problems.append(_problem(
                    "laptop_path", shown, line,
                    f"\"{url}\" only exists on the developer's computer. Put the file in the repo "
                    "and use a relative path such as \"images/photo.png\".", path=url))
                continue
            if links.has_base or _SCHEME.match(url) or "{" in url or "<" in url:
                continue
            clean = unquote(url.split("#")[0].split("?")[0])
            if not clean or clean.endswith("/"):
                continue
            base = "" if clean.startswith("/") else os.path.dirname(page)
            target = os.path.normpath(os.path.join(base, clean.lstrip("/"))).replace("\\", "/")
            if target in files or f"{target}/index.html" in files:
                continue
            real = by_lower.get(target.lower())
            message = (f"The page uses \"{url}\", but the file is called \"{real}\". Capital "
                       "letters matter on the web." if real
                       else f"The page uses \"{url}\", but that file isn't in the repo.")
            problems.append(_problem("missing_file", shown, line, message, path=url))
    return problems


# ---------------------------------------------------------------- building and serving

# Our web server, never the repo's. For built apps ("app"), an address with no matching file
# gets index.html, because the app's own router shows pages such as /about.
SERVER = """\
import os, sys
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
folder, port, mode = sys.argv[1], int(sys.argv[2]), sys.argv[3]
class Handler(SimpleHTTPRequestHandler):
    extensions_map = {**SimpleHTTPRequestHandler.extensions_map, ".js": "text/javascript",
                      ".mjs": "text/javascript", ".wasm": "application/wasm",
                      ".svg": "image/svg+xml", ".webp": "image/webp", ".avif": "image/avif",
                      ".woff2": "font/woff2", ".webmanifest": "application/manifest+json"}
    def __init__(self, *args):
        super().__init__(*args, directory=folder)
    def send_head(self):
        path = self.path.split("?")[0].split("#")[0]
        if mode == "app" and "." not in path.rsplit("/", 1)[-1] \\
                and not os.path.exists(self.translate_path(path)):
            self.path = "/index.html"
        return super().send_head()
ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()
"""


def serve_command(kind: str, folder: str, port: int = 8000) -> list[str]:
    where = f"/app/{folder}".rstrip("/") if kind == "static" else "/site"
    return ["python", "-c", SERVER, where, str(port), "files" if kind == "static" else "app"]


def _install_command(manager: str, has_lock: bool) -> str:
    """Install scripts are off, so nothing in package.json's "scripts" runs."""
    if manager == "pnpm":
        install = "npx --yes pnpm@9 install --ignore-scripts --no-frozen-lockfile"
    elif manager == "yarn":
        install = "yarn install --ignore-scripts --non-interactive"
    else:
        flags = "--ignore-scripts --no-audit --no-fund"
        first = "npm ci" if has_lock else "npm install"
        # Older projects often have version clashes that npm refuses unless asked not to.
        install = f"{first} {flags} || npm install {flags} --legacy-peer-deps"
    return f"rm -rf node_modules && ({install})"


def dockerfile(r: dict, port: int = 8000) -> str:
    """The whole Dockerfile for a website, from inspect_folder()'s result."""
    kind, site = r["kind"], r["site"]
    folder = site["folder"]
    if folder and not _SAFE_FOLDER.fullmatch(folder):
        raise ValueError(f"Not a usable folder name: {folder[:80]!r}")
    cmd = "CMD " + json.dumps(serve_command(kind, folder, port))
    if kind == "static":
        return "\n".join([f"FROM {SERVER_IMAGE}", "WORKDIR /app", "COPY . .", cmd]) + "\n"

    lines = [f"FROM {NODE_IMAGE} AS build", "WORKDIR /app", "COPY . .",
             f"WORKDIR /app/{folder}".rstrip("/"),
             "RUN " + _install_command(site["manager"], site["has_lock"])]
    if kind == "vite":
        # --base=/ because many repos set it to their GitHub Pages folder.
        lines.append("RUN " + json.dumps(["npx", "--no-install", "vite", "build", "--base=/",
                                          "--outDir", "/site", "--emptyOutDir"]))
    elif kind == "cra":
        env = "ENV CI=false PUBLIC_URL=/ DISABLE_ESLINT_PLUGIN=true GENERATE_SOURCEMAP=false"
        if site.get("old_webpack"):  # react-scripts 4 and older need this on newer Node
            env += " NODE_OPTIONS=--openssl-legacy-provider"
        lines += [env, "RUN " + json.dumps(["npx", "--no-install", "react-scripts", "build"]),
                  "RUN mv build /site"]
    else:
        raise ValueError(f"Unsupported kind: {kind}")
    lines += [f"FROM {SERVER_IMAGE}", "COPY --from=build /site /site", cmd]
    return "\n".join(lines) + "\n"


def install_steps(r: dict) -> list[str]:
    site = r["site"]
    if r["kind"] == "static":
        where = f"the {site['folder']} folder" if site["folder"] else "the project's files"
        return ["Copy the project into a Docker container (nothing runs on this computer).",
                f"Serve {where} with a small web server. There is nothing to install.",
                "Open it in your browser."]
    tool = "vite build" if r["kind"] == "vite" else "react-scripts build"
    return ["Copy the project into a Node 22 Docker container (nothing runs on this computer).",
            f"Install the packages listed in {r['entry']} with {site['manager']}. "
            "Their install scripts are switched off.",
            f"Build the site with: {tool}",
            "Serve the finished site with a small web server.",
            "Open it in your browser."]


# ---------------------------------------------------------------- explaining build errors

_UNRESOLVED = [
    re.compile(r"failed to resolve import \"([^\"\n]+)\" from \"([^\"\n]+)\"", re.I),
    re.compile(r"Could not resolve ['\"]([^'\"\n]+)['\"] (?:from|in) ['\"]?([^'\"\n]+?)['\"]?\s*$", re.M),
    re.compile(r"Can't resolve '([^'\n]+)' in '([^'\n]+)'"),
]


def explain(text: str) -> str | None:
    """Plain-English reason for a failed website build, or None."""
    for pattern in _UNRESOLVED:
        m = pattern.search(text)
        if not m:
            continue
        name, where = m[1], m[2].replace("/app/", "").strip()
        if name.startswith((".", "/")):
            return (f"The code imports {name} (from {where}), but there's no file with exactly that "
                    "name in the repo. Check the spelling and capital letters, which matter here "
                    "even though Windows ignores them.")
        return (f"The project uses {name} (in {where}) but doesn't list it in package.json. "
                "Add it there and try again.")
    if re.search(r"npm (?:ERR!|error) code E404|ERR_PNPM_FETCH_404", text):
        return "A package listed in package.json doesn't exist or is private."
    if re.search(r"heap out of memory", text):
        return "The site needs more memory to build than Docker has."
    return None
