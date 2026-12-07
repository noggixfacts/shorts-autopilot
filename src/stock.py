"""Free stock footage: Pixabay (default) or Pexels, whichever key is set."""
from __future__ import annotations

import os
import random
from pathlib import Path

import requests

from .common import env, log

PEXELS = "https://api.pexels.com/videos/search"
PIXABAY = "https://pixabay.com/api/videos/"


def _relevance(query: str, text: str) -> int:
    """How many words of the query appear in the clip's tags/url."""
    words = [w for w in query.lower().replace("-", " ").split() if len(w) > 2]
    text = text.lower()
    return sum(1 for w in words if w in text or w.rstrip("s") in text)


def _pexels_best(video: dict) -> str | None:
    files = [f for f in video.get("video_files", []) if f.get("link") and f.get("width")]
    if not files:
        return None
    portrait = [f for f in files if f["height"] >= f["width"]]
    pool = portrait or files
    pool.sort(key=lambda f: abs(min(f["width"], f["height"]) - 1080))
    return pool[0]["link"]


def _pexels(query: str, used: set, n: int) -> list[tuple[str, str]]:
    headers = {"Authorization": env("PEXELS_API_KEY")}
    results = []
    for orientation in ("portrait", None):
        params = {"query": query, "per_page": 15, "size": "medium"}
        if orientation:
            params["orientation"] = orientation
        r = requests.get(PEXELS, headers=headers, params=params, timeout=30)
        if r.status_code != 200:
            log(f"Pexels error {r.status_code}: {r.text[:200]}")
            continue
        vids = r.json().get("videos", [])
        # keep the API's relevance order, but favour clips whose page URL names the query words
        vids = sorted(enumerate(vids), key=lambda iv: (-_relevance(query, iv[1].get("url", "")), iv[0]))
        vids = [v for _, v in vids][:8]
        random.shuffle(vids[:3])
        for v in vids:
            vid = f"px{v['id']}"
            if vid in used or v.get("duration", 0) < 3:
                continue
            link = _pexels_best(v)
            if link:
                results.append((vid, link))
            if len(results) >= n:
                return results
    return results


def _pixabay(query: str, used: set, n: int) -> list[tuple[str, str]]:
    params = {"key": env("PIXABAY_API_KEY"), "q": query[:100], "per_page": 30, "safesearch": "true"}
    r = requests.get(PIXABAY, params=params, timeout=30)
    if r.status_code != 200:
        log(f"Pixabay error {r.status_code}: {r.text[:200]}")
        return []
    hits = r.json().get("hits", [])
    # most relevant first: tag matches, then Pixabay's own ranking; only the top few are eligible
    ranked = sorted(enumerate(hits), key=lambda ih: (-_relevance(query, ih[1].get("tags", "")), ih[0]))
    hits = [h for _, h in ranked][:8]
    top = hits[:3]
    random.shuffle(top)          # a little variety between videos
    hits = top + hits[3:]
    results = []
    for h in hits:
        vid = f"pb{h['id']}"
        if vid in used or h.get("duration", 0) < 3:
            continue
        sizes = h.get("videos", {})
        # prefer a vertical file, then ~1080p, never the huge 4K one if avoidable
        options = [s for s in (sizes.get(k) for k in ("medium", "large", "small")) if s and s.get("url")]
        if not options:
            continue
        options.sort(key=lambda s: (s.get("height", 0) < s.get("width", 1), abs(max(s.get("width", 0), s.get("height", 0)) - 1920)))
        results.append((vid, options[0]["url"]))
        if len(results) >= n:
            break
    return results


def search(query: str, used: set, n: int = 1) -> list[tuple[str, str]]:
    if os.environ.get("PEXELS_API_KEY", "").strip():
        return _pexels(query, used, n)
    return _pixabay(query, used, n)


def download(url: str, dest: Path) -> Path:
    with requests.get(url, stream=True, timeout=120) as r:
        r.raise_for_status()
        with open(dest, "wb") as f:
            for chunk in r.iter_content(1 << 20):
                f.write(chunk)
    return dest
