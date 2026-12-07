"""Free stock footage from Pexels."""
from __future__ import annotations

import random
from pathlib import Path

import requests

from .common import env, log

API = "https://api.pexels.com/videos/search"


def _best_file(video: dict) -> str | None:
    files = [f for f in video.get("video_files", []) if f.get("link") and f.get("width")]
    if not files:
        return None
    portrait = [f for f in files if f["height"] >= f["width"]]
    pool = portrait or files
    # closest to 1080 px wide without going huge
    pool.sort(key=lambda f: abs(min(f["width"], f["height"]) - 1080))
    return pool[0]["link"]


def search(query: str, used: set[int], n: int = 1) -> list[tuple[int, str]]:
    headers = {"Authorization": env("PEXELS_API_KEY")}
    results: list[tuple[int, str]] = []
    for orientation in ("portrait", None):
        params = {"query": query, "per_page": 15, "size": "medium"}
        if orientation:
            params["orientation"] = orientation
        r = requests.get(API, headers=headers, params=params, timeout=30)
        if r.status_code != 200:
            log(f"Pexels error {r.status_code}: {r.text[:200]}")
            continue
        vids = r.json().get("videos", [])
        random.shuffle(vids)
        for v in vids:
            if v["id"] in used or v.get("duration", 0) < 3:
                continue
            link = _best_file(v)
            if link:
                results.append((v["id"], link))
            if len(results) >= n:
                return results
    return results


def download(url: str, dest: Path) -> Path:
    with requests.get(url, stream=True, timeout=120) as r:
        r.raise_for_status()
        with open(dest, "wb") as f:
            for chunk in r.iter_content(1 << 20):
                f.write(chunk)
    return dest
