"""What exists on this machine: projects, folders, sites. Apps come from the host."""

import os
import re
import time
from pathlib import Path
from urllib.parse import quote_plus

HOME = Path.home()
FOLDERS = {
    "downloads": "Downloads", "documents": "Documents", "desktop": "Desktop", "pictures": "Pictures", "photos": "Pictures",
    "movies": "Movies", "videos": "Movies", "music": "Music", "home": "", "applications": "/Applications", "public": "Public",
}  # fmt: skip
SITES = {
    "youtube": "youtube.com", "github": "github.com", "gmail": "mail.google.com", "google": "google.com", "google maps": "maps.google.com",
    "maps": "maps.google.com", "google drive": "drive.google.com", "google docs": "docs.google.com", "google calendar": "calendar.google.com",
    "reddit": "reddit.com", "wikipedia": "wikipedia.org", "amazon": "amazon.com", "twitter": "x.com", "x": "x.com", "linkedin": "linkedin.com",
    "netflix": "netflix.com", "hacker news": "news.ycombinator.com", "stack overflow": "stackoverflow.com", "chat gpt": "chatgpt.com",
    "claude": "claude.ai", "hugging face": "huggingface.co", "facebook": "facebook.com", "instagram": "instagram.com", "twitch": "twitch.tv",
    "the new york times": "nytimes.com", "bbc": "bbc.com", "ebay": "ebay.com", "whatsapp web": "web.whatsapp.com", "notion": "notion.so",
    "figma": "figma.com", "apple": "apple.com",
}  # fmt: skip
SEARCHES = {
    "google": "https://www.google.com/search?q=", "youtube": "https://www.youtube.com/results?search_query=", "github": "https://github.com/search?type=repositories&q=",
    "wikipedia": "https://en.wikipedia.org/w/index.php?search=", "amazon": "https://www.amazon.com/s?k=", "reddit": "https://www.reddit.com/search/?q=",
    "ebay": "https://www.ebay.com/sch/i.html?_nkw=", "google maps": "https://www.google.com/maps/search/?api=1&query=", "maps": "https://www.google.com/maps/search/?api=1&query=",
    "stack overflow": "https://stackoverflow.com/search?q=",
}  # fmt: skip
PROJECT_ROOTS = ["Desktop/Projects", "Projects", "code", "Code", "dev", "Developer", "src", "repos", "ExternalGithub", "Documents/GitHub", "Documents/Projects"]
MARKERS = (".git", "package.json", "pyproject.toml", "Cargo.toml", "go.mod", "pubspec.yaml", "requirements.txt")
DOMAIN = re.compile(r"^(?:https?://)?((?:[a-z0-9-]+\.)+[a-z]{2,})(/\S*)?$", re.I)


def projects(extra_roots=()):
    """Folder name -> path, two levels deep at most, so this stays quick."""
    found = {}
    for root in [*extra_roots, *PROJECT_ROOTS]:
        base = Path(root) if os.path.isabs(root) else HOME / root
        for depth in (base.glob("*"), base.glob("*/*")):
            try:
                for d in depth:
                    if d.name.startswith(".") or d.name in ("node_modules", "vendor", "build") or d.parent.name in ("node_modules",):
                        continue
                    if d.is_dir() and any((d / m).exists() for m in MARKERS) and str(d.parent) not in found.values():
                        found.setdefault(d.name, str(d))
            except OSError:
                continue
    return found


def folders():
    out = {}
    for name, rel in FOLDERS.items():
        p = Path(rel) if rel.startswith("/") else HOME / rel
        if p.is_dir():
            out[name] = str(p)
    for parent in ("Desktop", "Documents"):
        try:
            for d in (HOME / parent).iterdir():
                if d.is_dir() and not d.name.startswith("."):
                    out.setdefault(d.name.lower(), str(d))
        except OSError:
            pass
    return out


# Folders of folders nobody asks for by name, and home folders that hold only what an app keeps there.
JUNK = {"node_modules", "vendor", "build", "dist", "target", "venv", "site-packages", "__pycache__", "Pods", "DerivedData"}
NOT_AT_HOME = {"Library", "Applications", "Music", "Movies", "Pictures", "Public"}


def tree(depth=6, limit=8000, longest=2.0):
    """Every folder worth naming as (name, path), those nearest the top first. Links aren't followed."""
    out, level, end = [], [(HOME, 0)], time.monotonic() + longest
    for d in range(1, depth + 1):
        below = []
        for parent, spare in level:
            if len(out) >= limit or time.monotonic() > end:
                return out
            try:
                with os.scandir(parent) as found:
                    here = sorted((e for e in found if not e.name.startswith(".") and e.is_dir(follow_symlinks=False)), key=lambda e: e.name.lower())
                    inside = any(os.path.exists(os.path.join(parent, m)) for m in MARKERS)
            except OSError:
                continue
            for e in here:
                # Something.app is a folder too, but opening it would run it.
                if e.name in JUNK or (d == 1 and e.name in NOT_AT_HOME) or re.search(r"\.(?:app|bundle|framework|\w*library|xcode\w*|lproj|plugin|pkg|rtfd|pages|numbers|key)$", e.name, re.I):
                    continue
                out.append((e.name, e.path))
                # Of a project's insides, one level is enough.
                left = 1 if inside and spare == 0 else spare
                if left != 1 or not inside:
                    below.append((e.path, left))
        level = below
    return out


def url_for(spoken):
    """A URL only when the words are literally a domain, else None."""
    s = re.sub(r"\s+dot\s+", ".", spoken.strip().lower())
    s = re.sub(r"\s+slash\s+", "/", s).replace(" ", "")
    m = DOMAIN.match(s)
    return f"https://{m.group(1)}{m.group(2) or ''}" if m else None


def search_url(query, site="google"):
    return SEARCHES[site] + quote_plus(query)
