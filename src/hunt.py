"""Finds long videos that are legally reusable (Creative Commons) and likely to clip well.

Sources:
  1. YouTube videos uploaded under the Creative Commons (CC BY) licence, ranked by
     how fast they gather views.
  2. Internet Archive videos under CC BY / CC BY-SA / public domain (fallback).
NonCommercial (NC) and NoDerivatives (ND) licences are skipped on purpose.
"""
from __future__ import annotations

import datetime as dt
import math
import re

import requests

from . import llm
from .common import State, env, log

YT = "https://www.googleapis.com/youtube/v3"


def _iso_minutes(iso: str) -> float:
    m = re.match(r"P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", iso or "")
    if not m:
        return 0.0
    d, h, mi, s = (int(x or 0) for x in m.groups())
    return d * 1440 + h * 60 + mi + s / 60


def search_queries(cfg: dict) -> list[str]:
    q = [s for s in cfg["clips"].get("search_queries", []) if s.strip()]
    if q:
        return q
    ch = cfg["channel"]
    ans = llm.ask_json(
        f"Give 6 short YouTube search queries (2-4 words each) that find long-form videos "
        f"(talks, podcasts, interviews, documentaries, explainers) in this niche: {ch['niche']}. "
        f"Pillars: {'; '.join(ch.get('content_pillars', []))}. "
        'Return JSON: {"queries": ["..."]}', cfg, temperature=1.0)
    return ans.get("queries", [])[:6] or [ch["niche"]]


def youtube_candidates(cfg: dict, state: State) -> list[dict]:
    key = env("YOUTUBE_API_KEY")
    c = cfg["clips"]
    after = (dt.datetime.utcnow() - dt.timedelta(days=int(c.get("max_age_days", 365)))).strftime("%Y-%m-%dT%H:%M:%SZ")
    ids: list[str] = []
    for q in search_queries(cfg):
        for dur in ("medium", "long"):
            r = requests.get(f"{YT}/search", params={
                "part": "id", "q": q, "type": "video", "videoLicense": "creativeCommon",
                "order": "viewCount", "publishedAfter": after, "videoDuration": dur,
                "maxResults": 15, "relevanceLanguage": "en"}, headers={"X-Goog-Api-Key": key}, timeout=30)
            if r.status_code != 200:
                log(f"YouTube search error {r.status_code}: {r.text[:200]}")
                continue
            ids += [it["id"]["videoId"] for it in r.json().get("items", [])]
    ids = [i for i in dict.fromkeys(ids) if not state.source_used(f"yt:{i}")]
    out = []
    for i in range(0, len(ids), 50):
        r = requests.get(f"{YT}/videos", params={
            "part": "snippet,statistics,contentDetails,status", "id": ",".join(ids[i:i + 50])},
            headers={"X-Goog-Api-Key": key}, timeout=30)
        if r.status_code != 200:
            continue
        for v in r.json().get("items", []):
            if v["status"].get("license") != "creativeCommon":
                continue
            mins = _iso_minutes(v["contentDetails"].get("duration", ""))
            if not (c["min_source_minutes"] <= mins <= c["max_source_minutes"]):
                continue
            views = int(v["statistics"].get("viewCount", 0))
            likes = int(v["statistics"].get("likeCount", 0))
            pub = dt.datetime.fromisoformat(v["snippet"]["publishedAt"].replace("Z", "+00:00"))
            days = max((dt.datetime.now(dt.timezone.utc) - pub).days, 1)
            score = views / days ** 0.7 * (1 + min(likes / max(views, 1) * 20, 1))
            out.append({
                "id": f"yt:{v['id']}", "url": f"https://www.youtube.com/watch?v={v['id']}",
                "title": v["snippet"]["title"], "author": v["snippet"]["channelTitle"],
                "license": "CC BY", "minutes": mins, "views": views, "score": score,
            })
    out.sort(key=lambda x: x["score"], reverse=True)
    log(f"Found {len(out)} Creative Commons YouTube candidates")
    return out


def archive_candidates(cfg: dict, state: State) -> list[dict]:
    terms = " OR ".join(f'"{q}"' for q in search_queries(cfg)[:4])
    query = (f"({terms}) AND mediatype:movies AND (licenseurl:*creativecommons.org/licenses/by/* "
             f"OR licenseurl:*creativecommons.org/licenses/by-sa/* OR licenseurl:*publicdomain*)")
    r = requests.get("https://archive.org/advancedsearch.php", params={
        "q": query, "fl[]": ["identifier", "title", "creator", "licenseurl", "downloads"],
        "sort[]": "downloads desc", "rows": 30, "output": "json"}, timeout=60)
    if r.status_code != 200:
        return []
    out = []
    for d in r.json().get("response", {}).get("docs", []):
        lic = d.get("licenseurl", "")
        if "-nc" in lic or "-nd" in lic or state.source_used(f"ia:{d['identifier']}"):
            continue
        label = "Public domain" if "publicdomain" in lic else ("CC BY-SA" if "by-sa" in lic else "CC BY")
        creator = d.get("creator", "Internet Archive")
        out.append({
            "id": f"ia:{d['identifier']}", "url": f"https://archive.org/details/{d['identifier']}",
            "title": d.get("title", d["identifier"]),
            "author": creator if isinstance(creator, str) else creator[0],
            "license": label, "score": math.log1p(d.get("downloads", 0)),
        })
    log(f"Found {len(out)} Internet Archive candidates")
    return out


def archive_file_url(identifier: str, max_mb: int = 1500) -> str | None:
    r = requests.get(f"https://archive.org/metadata/{identifier}", timeout=60)
    if r.status_code != 200:
        return None
    files = r.json().get("files", [])
    mp4 = [f for f in files if f.get("name", "").lower().endswith(".mp4")
           and int(f.get("size", 0) or 0) < max_mb * 1_000_000]
    if not mp4:
        return None
    mp4.sort(key=lambda f: int(f.get("size", 0) or 0), reverse=True)
    return f"https://archive.org/download/{identifier}/{mp4[0]['name']}"


def candidates(cfg: dict, state: State) -> list[dict]:
    found = []
    try:
        found += youtube_candidates(cfg, state)[:6]
    except Exception as e:
        log(f"YouTube hunting failed: {e}")
    if cfg["clips"].get("use_internet_archive_fallback", True):
        try:
            found += archive_candidates(cfg, state)[:4]
        except Exception as e:
            log(f"Internet Archive hunting failed: {e}")
    return found
