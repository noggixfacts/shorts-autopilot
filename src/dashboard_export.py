"""Turns state/insights.json into the three row files the Insights dashboard reads.

    python3 -m src.dashboard_export state/insights.json out_dir

Writes posts.json, daily.json and youtube.json, each {"rows": [...], "meta": [...]} with this
script's own code in meta, so anyone reading the dashboard can see how the rows were made.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ME = Path(__file__).read_text(encoding="utf-8")


def _n(v):
    try:
        return round(float(v), 2)
    except (TypeError, ValueError):
        return None


def build(data: dict) -> dict[str, list[dict]]:
    posts = []
    for p in data.get("posts", []):
        m = p.get("metrics", {})
        posts.append({
            "post_id": p["id"], "platform": p.get("platform", ""), "sent": p.get("sent", ""),
            "title": p.get("title", ""), "link": p.get("link", ""),
            "views": _n(m.get("views")) or 0, "likes": _n(m.get("reactions")) or 0,
            "comments": _n(m.get("comments")) or 0, "shares": _n(m.get("shares")) or 0,
            "saves": _n(m.get("saves")) or 0, "avg_watch_s": _n(m.get("averageTimeWatched")),
            "stats_updated": p.get("updated", "")})
    daily, yt = [], []
    for h in data.get("history", []):
        for plat, t in sorted(h.get("totals", {}).items()):
            daily.append({"day_platform": f"{h['date']} {plat}", "date": h["date"], "platform": plat,
                          "posts": int(t.get("posts", 0)), "views": _n(t.get("views")) or 0,
                          "likes": _n(t.get("reactions")) or 0, "shares": _n(t.get("shares")) or 0})
        c = h.get("youtube_channel") or {}
        if c:
            yt.append({"date": h["date"], "subscribers": c.get("subscribers", 0), "channel_views": c.get("views", 0),
                       "videos": c.get("videos", 0)})
    return {"posts": posts, "daily": daily, "youtube": yt}


def main() -> None:
    src, out = Path(sys.argv[1]), Path(sys.argv[2])
    out.mkdir(parents=True, exist_ok=True)
    data = json.loads(src.read_text(encoding="utf-8"))
    meta = [{"label": "dashboard_export.py", "value": ME, "type": "code", "lang": "python"},
            {"label": "Input", "value": "state/insights.json (collected from Buffer's API and the YouTube Data API)"},
            {"label": "Collected", "value": data.get("updated", "")}]
    for name, rows in build(data).items():
        (out / f"{name}.json").write_text(json.dumps({"rows": rows, "meta": meta}, ensure_ascii=False), encoding="utf-8")
        print(name, len(rows))


if __name__ == "__main__":
    main()
