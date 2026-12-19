"""Gives finished videos a public link (needed by Buffer and Facebook) for free.

Videos are stored on a separate `media` branch of this (public) GitHub repository through
GitHub's API and served from raw.githubusercontent.com. The branch is rewritten as a single
commit each time and files older than `hosting.keep_days` are dropped, so the repo stays small.
"""
from __future__ import annotations

import base64
import datetime as dt
import re
import time
from pathlib import Path

import requests

from .common import env, log

API = "https://api.github.com"
DATE_PREFIX = re.compile(r"^(\d{8})-")


def _gh(method: str, path: str, **kw) -> requests.Response:
    headers = {"Authorization": f"Bearer {env('GITHUB_TOKEN')}",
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


def publish(paths: list[Path], cfg: dict) -> dict[str, str]:
    repo = env("GITHUB_REPOSITORY")
    keep = int(cfg.get("hosting", {}).get("keep_days", 14))
    cutoff = (dt.datetime.now(dt.timezone.utc).replace(tzinfo=None) - dt.timedelta(days=keep)).strftime("%Y%m%d")

    # Keep recent files already on the media branch.
    tree = []
    r = _gh("GET", f"/repos/{repo}/git/trees/media")
    branch_exists = r.status_code == 200
    if branch_exists:
        for item in r.json().get("tree", []):
            m = DATE_PREFIX.match(item["path"])
            if item["type"] == "blob" and m and m.group(1) >= cutoff:
                tree.append({"path": item["path"], "mode": "100644", "type": "blob", "sha": item["sha"]})

    names = {p.name for p in paths}
    tree = [t for t in tree if t["path"] not in names]
    for p in paths:
        _fit(p)
        for attempt in range(3):
            blob = _gh("POST", f"/repos/{repo}/git/blobs",
                       json={"content": base64.b64encode(p.read_bytes()).decode(), "encoding": "base64"})
            if blob.status_code != 422:
                break
            # "validation failed" = too big, or too many uploads in a short time: wait, then go smaller
            log(f"Hosting {p.name} ({p.stat().st_size / 1e6:.0f} MB) refused: {blob.text[:200]}")
            time.sleep(60)
            _fit(p, 30 if attempt == 0 else 20)
        blob.raise_for_status()
        tree.append({"path": p.name, "mode": "100644", "type": "blob", "sha": blob.json()["sha"]})

    t = _gh("POST", f"/repos/{repo}/git/trees", json={"tree": tree})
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
        url = f"https://raw.githubusercontent.com/{repo}/media/{p.name}"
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


def save_file(path: Path, repo_path: str, message: str) -> None:
    """Commit one small file (e.g. state/history.json) to the main branch through the API."""
    repo = env("GITHUB_REPOSITORY", required=False)
    if not repo or not env("GITHUB_TOKEN", required=False):
        return
    branch = env("GITHUB_REF_NAME", required=False) or "main"
    cur = _gh("GET", f"/repos/{repo}/contents/{repo_path}", params={"ref": branch})
    body = {"message": message, "branch": branch,
            "content": base64.b64encode(path.read_bytes()).decode()}
    if cur.status_code == 200:
        body["sha"] = cur.json()["sha"]
    r = _gh("PUT", f"/repos/{repo}/contents/{repo_path}", json=body)
    if r.status_code not in (200, 201):
        log(f"Could not save {repo_path}: HTTP {r.status_code} {r.text[:200]}")
