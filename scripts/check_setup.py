"""Checks every key and connection, without making or posting anything.
Run it from the Actions tab: "Check setup" -> Run workflow."""
from __future__ import annotations

import os
import sys

import requests

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from src.common import load_config  # noqa: E402

cfg = load_config()
ok = True


def report(name: str, good: bool, detail: str = "") -> None:
    global ok
    ok &= good
    print(f"{'✅' if good else '❌'} {name}{(' - ' + detail) if detail else ''}")


def has(var: str) -> bool:
    return bool(os.environ.get(var, "").strip())


# Gemini
try:
    from src import llm
    ans = llm.ask_json('Return JSON {"ok": true}', cfg, 0)
    report("Gemini API", bool(ans.get("ok")))
except Exception as e:
    report("Gemini API", False, str(e)[:300])

# Stock footage (Pixabay, or Pexels if that key is set)
if has("PEXELS_API_KEY"):
    r = requests.get("https://api.pexels.com/videos/search", params={"query": "ocean", "per_page": 1},
                     headers={"Authorization": os.environ["PEXELS_API_KEY"]}, timeout=30)
    report("Pexels API", r.status_code == 200, f"HTTP {r.status_code}")
elif has("PIXABAY_API_KEY"):
    r = requests.get("https://pixabay.com/api/videos/", params={"key": os.environ["PIXABAY_API_KEY"], "q": "ocean", "per_page": 3}, timeout=30)
    report("Pixabay API", r.status_code == 200, f"HTTP {r.status_code}")
else:
    report("Stock footage API", False, "PIXABAY_API_KEY secret missing")

# YouTube Data API (for finding Creative Commons videos)
if has("YOUTUBE_API_KEY"):
    r = requests.get("https://www.googleapis.com/youtube/v3/search", params={
        "part": "id", "q": "science", "type": "video", "videoLicense": "creativeCommon",
        "maxResults": 1, "key": os.environ["YOUTUBE_API_KEY"]}, timeout=30)
    report("YouTube Data API", r.status_code == 200, f"HTTP {r.status_code} {r.text[:150] if r.status_code != 200 else ''}")
else:
    report("YouTube Data API", cfg["per_run"].get("clips", 0) == 0, "YOUTUBE_API_KEY secret missing")

# Buffer
needed = [p for p, route in cfg["platforms"].items() if route == "buffer"]
if needed:
    try:
        from src import publish
        chans = publish.buffer_channels()
        for p in needed:
            report(f"Buffer channel: {p}", p in chans, "" if p in chans else "connect it at buffer.com")
    except Exception as e:
        report("Buffer API", False, str(e)[:300])

# Facebook
if cfg["platforms"].get("facebook") == "graph":
    if has("FB_PAGE_ID") and has("FB_PAGE_TOKEN"):
        ver = cfg.get("facebook", {}).get("graph_version", "v23.0")
        r = requests.get(f"https://graph.facebook.com/{ver}/{os.environ['FB_PAGE_ID']}",
                         params={"fields": "name", "access_token": os.environ["FB_PAGE_TOKEN"]}, timeout=30)
        report("Facebook Page token", r.status_code == 200, r.json().get("name", r.text[:200]))
    else:
        report("Facebook Page token", False, "FB_PAGE_ID / FB_PAGE_TOKEN secrets missing")

# Hosting needs a public repository
repo = os.environ.get("GITHUB_REPOSITORY", "")
if repo:
    r = requests.get(f"https://api.github.com/repos/{repo}", timeout=30)
    report("Repository is public (needed for free video links)", r.status_code == 200 and not r.json().get("private", True))

print("\nAll good! Run the 'Shorts Autopilot' workflow with dry_run first." if ok else
      "\nFix the ❌ items above, then run this check again.")
sys.exit(0 if ok else 1)
