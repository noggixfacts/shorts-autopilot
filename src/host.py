"""Gives finished videos a public link (needed by Buffer and Facebook) for free.

Videos are stored on a separate `media` branch of this (public) GitHub repository through
GitHub's API and served from raw.githubusercontent.com. The branch is rewritten as a single
commit each time and files older than `hosting.keep_days` are dropped, so the repo stays small.
"""
from __future__ import annotations

import base64
import datetime as dt
import hashlib
import re
import time
from pathlib import Path

import requests

from .ailabel import mark
from .common import env, log

API = "https://api.github.com"
DATE_PREFIX = re.compile(r"^(\d{8})-")
CODED = re.compile(r"^\d{8}-(plan-)?[0-9a-f]{14,16}\.\w+$")


def _gh(method: str, path: str, token: str = "", **kw) -> requests.Response:
    headers = {"Authorization": f"Bearer {token or env('GITHUB_TOKEN')}",
               "Accept": "application/vnd.github+json"}
    return requests.request(method, f"{API}{path}", headers=headers, timeout=300, **kw)



MAX_MB = 45   # GitHub's blob upload refuses big files; platforms re-compress anyway


def _fit(p, max_mb: int = MAX_MB) -> None:
    """Shrink a video that is too big to host, keeping as much quality as the size allows."""
    import subprocess
    if p.suffix.lower() != ".mp4" or p.stat().st_size <= max_mb * 1024 * 1024:
        return
    dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(p)],
                               capture_output=True, text=True).stdout.strip() or 60)
    kbps = int(max_mb * 8 * 1024 * 0.93 / dur) - 160
    tmp = p.with_suffix(".fit.mp4")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(p), "-c:v", "libx264", "-preset", "slow", "-b:v", f"{kbps}k",
                    "-maxrate", f"{kbps}k", "-bufsize", f"{2 * kbps}k", "-tune", "animation", "-pix_fmt", "yuv420p",
                    "-c:a", "copy", "-movflags", "+faststart", str(tmp)], check=True)
    log(f"{p.name}: {p.stat().st_size / 1e6:.0f} MB is too big to host; re-encoded at {kbps} kbps")
    tmp.replace(p)


def public_name(name: str) -> str:
    """The name a file is stored under in public: its date and a code, never its title."""
    if CODED.match(name):            # already carries no title
        return name
    m = DATE_PREFIX.match(name)
    day = m.group(1) if m else f"{dt.datetime.utcnow():%Y%m%d}"
    return f"{day}-{hashlib.sha256(name.encode()).hexdigest()[:16]}{Path(name).suffix.lower()}"


def media_url(name: str) -> str:
    """Public link of a finished video. Files stored before 27 Dec 2026 still carry their old names."""
    base = f"https://raw.githubusercontent.com/{env('GITHUB_REPOSITORY')}/media/"
    new = base + public_name(name)
    try:
        if requests.head(new, timeout=30).status_code == 200:
            return new
    except requests.RequestException:
        pass
    return base + name


def publish(paths: list[Path], cfg: dict, ai: set[Path] | None = None) -> dict[str, str]:
    """Store files and return their links. Videos listed in `ai` get the AI mark inside the file."""
    repo = env("GITHUB_REPOSITORY")
    keep = int(cfg.get("hosting", {}).get("keep_days", 14))
    cutoff = (dt.datetime.utcnow() - dt.timedelta(days=keep)).strftime("%Y%m%d")

    # Keep recent files already on the media branch.
    tree = []
    r = _gh("GET", f"/repos/{repo}/git/trees/media")
    branch_exists = r.status_code == 200
    if branch_exists:
        for item in r.json().get("tree", []):
            m = DATE_PREFIX.match(item["path"])
            if item["type"] == "blob" and m and m.group(1) >= cutoff:
                tree.append({"path": item["path"], "mode": "100644", "type": "blob", "sha": item["sha"]})

    names = {public_name(p.name) for p in paths}
    tree = [t for t in tree if t["path"] not in names]
    for p in paths:
        _fit(p)
        if p in (ai or ()):
            mark(p)
        for attempt in range(3):
            blob = _gh("POST", f"/repos/{repo}/git/blobs",
                       json={"content": base64.b64encode(p.read_bytes()).decode(), "encoding": "base64"})
            if blob.status_code != 422:
                break
            # "validation failed" = too big, or too many uploads in a short time: wait, then go smaller
            log(f"Hosting {p.name} ({p.stat().st_size / 1e6:.0f} MB) refused: {blob.text[:200]}")
            time.sleep(60)
            _fit(p, 30 if attempt == 0 else 20)
            if p in (ai or ()):          # re-encoding drops the mark
                mark(p)
        blob.raise_for_status()
        tree.append({"path": public_name(p.name), "mode": "100644", "type": "blob", "sha": blob.json()["sha"]})

    new = [t for t in tree if t["path"] in names]
    for attempt in range(5):         # GitHub sometimes can't see a just-uploaded file yet, or trips over an old one
        body = {"tree": tree}
        if attempt >= 2 and branch_exists:      # keep the branch as it is and only add the new files
            body = {"tree": new, "base_tree": r.json()["sha"]}
        t = _gh("POST", f"/repos/{repo}/git/trees", json=body)
        if t.status_code < 400:
            break
        log(f"Hosting: GitHub refused the file list (HTTP {t.status_code}): {t.text[:300]}")
        time.sleep(15 * (attempt + 1))
    t.raise_for_status()
    c = _gh("POST", f"/repos/{repo}/git/commits", json={"message": "media", "tree": t.json()["sha"], "parents": []})
    c.raise_for_status()
    sha = c.json()["sha"]
    if branch_exists:
        ref = _gh("PATCH", f"/repos/{repo}/git/refs/heads/media", json={"sha": sha, "force": True})
    else:
        ref = _gh("POST", f"/repos/{repo}/git/refs", json={"ref": "refs/heads/media", "sha": sha})
    ref.raise_for_status()

    urls = {}
    for p in paths:
        url = f"https://raw.githubusercontent.com/{repo}/media/{public_name(p.name)}"
        for _ in range(24):          # wait until the CDN serves it
            try:
                if requests.head(url, timeout=20).status_code == 200:
                    break
            except requests.RequestException:
                pass
            time.sleep(5)
        else:
            log(f"Warning: {url} not reachable yet (is the repository public?)")
        urls[p.name] = url
    return urls


def publish_release(path: Path, tag: str = "longform", keep_days: int = 30) -> str:
    """Long videos are too big for the media branch: they go up as a file on a GitHub release (up to 2 GB, free)."""
    repo = env("GITHUB_REPOSITORY")
    r = _gh("GET", f"/repos/{repo}/releases/tags/{tag}")
    if r.status_code == 404:
        r = _gh("POST", f"/repos/{repo}/releases", json={"tag_name": tag, "name": "Long videos", "prerelease": True,
                                                         "body": "Finished long videos, kept here so Buffer can fetch them."})
    r.raise_for_status()
    rel = r.json()
    old = (dt.datetime.utcnow() - dt.timedelta(days=keep_days)).isoformat()
    for a in rel.get("assets", []):
        if a["name"] in (path.name, public_name(path.name)) or a["created_at"] < old:
            _gh("DELETE", f"/repos/{repo}/releases/assets/{a['id']}")
    with open(path, "rb") as f:
        up = requests.post(f"https://uploads.github.com/repos/{repo}/releases/{rel['id']}/assets", params={"name": public_name(path.name)},
                           headers={"Authorization": f"Bearer {env('GITHUB_TOKEN')}", "Content-Type": "video/mp4"},
                           data=f, timeout=900)
    up.raise_for_status()
    return up.json()["browser_download_url"]


def save_file(path: Path, repo_path: str, message: str) -> None:
    """Commit one small file (e.g. state/history.json) to the main branch through the API: of the private project
    (DATA_REPO) when this code runs apart from its files, otherwise of this one."""
    data = env("DATA_REPO", required=False)
    repo = data or env("GITHUB_REPOSITORY", required=False)
    token = env("DATA_TOKEN" if data else "GITHUB_TOKEN", required=False)
    if not repo or not token:
        return
    branch = "main" if data else env("GITHUB_REF_NAME", required=False) or "main"
    for attempt in range(4):             # another run may be saving at the same moment
        cur = _gh("GET", f"/repos/{repo}/contents/{repo_path}", token, params={"ref": branch})
        body = {"message": message, "branch": branch,
                "content": base64.b64encode(path.read_bytes()).decode()}
        if cur.status_code == 200:
            body["sha"] = cur.json()["sha"]
        r = _gh("PUT", f"/repos/{repo}/contents/{repo_path}", token, json=body)
        if r.status_code in (200, 201):
            break
        time.sleep(3 * (attempt + 1))
    if r.status_code not in (200, 201):
        log(f"Could not save {repo_path}: HTTP {r.status_code} {r.text[:200]}")
