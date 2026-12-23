"""The weekly review's arithmetic and script checks, so results are computed, not eyeballed. Free, no network.

  python -m src.weekly           this week against last week, every video, and medians per kind
  python -m src.weekly --check   checks the unused hand-written Shorts in scripts/shorts
"""
from __future__ import annotations

import datetime as dt
import json
import statistics as st
import sys

import yaml

from .common import ROOT

STATE = ROOT / "state"


def _load(name: str) -> dict:
    return json.loads((STATE / name).read_text(encoding="utf-8"))


def videos() -> list[dict]:
    """One row per posted video with each platform's numbers."""
    posts = {p["id"]: p for p in _load("insights.json").get("posts", [])}
    hist = _load("history.json")
    crafted = set()
    for f in (ROOT / "scripts" / "shorts").glob("*.yaml"):
        crafted.add(str((yaml.safe_load(f.read_text(encoding="utf-8")) or {}).get("title", "")).lower())
    rows = []
    for v in hist.get("posts", []):
        kind = "hand-written" if v["title"].lower() in crafted else v["kind"]
        row = {"date": v["date"][:16], "kind": kind, "title": v["title"], "on": {}}
        for plat, r in (v.get("results") or {}).items():
            p = posts.get(str(r)[3:]) if str(r).startswith("ok:") else None
            if p:
                row["on"][plat] = {"now": p.get("metrics") or {}, "by_age": p.get("by_age") or {}}
        if row["on"]:
            rows.append(row)
    return sorted(rows, key=lambda r: r["date"])


def _views(row: dict, plat: str, age: str) -> float | None:
    d = row["on"].get(plat)
    if not d:
        return None
    m = d["by_age"].get(age) if age != "now" else d["now"]
    return None if not m or m.get("views") is None else float(m["views"])


def _med(xs: list) -> str:
    xs = [x for x in xs if x is not None]
    return f"{st.median(xs):.0f} (n={len(xs)})" if xs else "-"


def report() -> None:
    now, rows = dt.datetime.utcnow(), videos()
    def week(k: int) -> list[dict]:
        lo, hi = now - dt.timedelta(days=7 * (k + 1)), now - dt.timedelta(days=7 * k)
        return [r for r in rows if lo <= dt.datetime.fromisoformat(r["date"]) < hi]
    ins = _load("insights.json")
    print("Channel by day (YouTube subscribers, views):",
          [(h["date"], h.get("youtube_channel", {}).get("subscribers"), h.get("youtube_channel", {}).get("views")) for h in ins["history"][-15:]])
    for k, name in ((0, "THIS WEEK"), (1, "LAST WEEK"), (2, "WEEK BEFORE")):
        w = week(k)
        print(f"\n{name}: {len(w)} videos. Median views at the same age (fair comparison); 'now' favours older videos.")
        for plat in ("youtube", "tiktok", "instagram", "facebook"):
            print(f"  {plat:9} " + "  ".join(f"{a}h: {_med([_views(r, plat, a) for r in w])}" for a in ("24", "72", "168")) +
                  f"  now: {_med([_views(r, plat, 'now') for r in w])}")
        for kind in sorted({r["kind"] for r in w}):
            g = [r for r in w if r["kind"] == kind]
            print(f"  [{kind}] {len(g)} videos: " + "  ".join(f"{p} 24h {_med([_views(r, p, '24') for r in g])}, now {_med([_views(r, p, 'now') for r in g])}"
                                                               for p in ("youtube", "tiktok")))
        for r in w:
            cells = []
            for plat, d in r["on"].items():
                m = d["now"]
                cells.append(f"{plat[:2]} {m.get('views', '-')}v {m.get('averageTimeWatched', '-')}s {m.get('shares', '-')}sh {m.get('reactions', '-')}li")
            print(f"    {r['date'][5:]} {r['kind']:12} {r['title'][:58]:58} | " + " | ".join(cells))


def check() -> int:
    from . import crafted
    used, bad, left = set(_load("history.json").get("crafted_used") or []), 0, 0
    today, titles = dt.datetime.utcnow().date().isoformat(), {}
    for f in sorted((ROOT / "scripts" / "shorts").glob("*.yaml")):
        raw = f.read_text(encoding="utf-8")
        why = []
        try:
            d = yaml.safe_load(raw)
            crafted.idea_of(d)
            words = sum(len(str(x["t"]).split()) for x in d["lines"])
            if not raw.startswith("# Facts:"):
                why.append("first line must be '# Facts: ...' with the checked facts")
            if not 80 <= words <= 150:
                why.append(f"{words} words (80 to 150)")
            if len(d["title"]) > 70:
                why.append(f"title {len(d['title'])} characters (70 at most)")
            if len(str(d["hook"]).split()) > 7:
                why.append("hook over 7 words")
            if any(not 1 <= len(x["s"]) <= 2 for x in d["lines"]):
                why.append("each line needs 1 or 2 scenes")
            if set(d["platform_hashtags"]) != {"tiktok", "youtube", "instagram", "facebook"}:
                why.append("platform_hashtags needs all four platforms")
            for k in ("from", "until"):
                if d.get(k):
                    dt.date.fromisoformat(str(d[k]))
            if d["title"].lower() in titles:
                why.append(f"same title as {titles[d['title'].lower()]}")
            titles[d["title"].lower()] = f.stem
        except Exception as e:  # noqa: BLE001
            d, words = {}, 0
            why.append(f"{type(e).__name__}: {e}")
        if f.stem in used:
            continue
        gone = d.get("until") and str(d["until"]) < today
        left += not gone and not why
        bad += bool(why)
        print(f"{f.stem:32} {words:3} words {d.get('from', '')}..{d.get('until', '')} " + ("EXPIRED" if gone else "ok" if not why else "FIX: " + "; ".join(why)))
    print(f"{left} ready to post ({left / 2:.0f} days at two a day)")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(check() if "--check" in sys.argv else report())
