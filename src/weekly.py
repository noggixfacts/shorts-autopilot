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

from .common import ROOT, theme_of

STATE = ROOT / "state"


def _load(name: str) -> dict:
    return json.loads((STATE / name).read_text(encoding="utf-8"))


def videos() -> list[dict]:
    """One row per posted video with each platform's numbers."""
    posts = {p["id"]: p for p in _load("insights.json").get("posts", [])}
    hist = _load("history.json")
    crafted, themes = set(), {}
    for f in (ROOT / "scripts" / "shorts").glob("*.yaml"):
        d = yaml.safe_load(f.read_text(encoding="utf-8")) or {}
        crafted.add(str(d.get("title", "")).lower())
        themes[str(d.get("title", "")).lower()] = d.get("theme", "")
    rows = []
    for v in hist.get("posts", []):
        kind = "hand-written" if v["title"].lower() in crafted else v["kind"]
        row = {"date": v["date"][:16], "kind": kind, "title": v["title"], "on": {},
               "theme": v.get("theme") or themes.get(v["title"].lower()) or theme_of(f"{v.get('topic', '')} {v['title']}")}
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


def costs() -> None:
    """What the channel cost: paid pictures from the daily log, subscriptions from config.yaml `costs`. Sales go in there too."""
    cfg = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8")).get("costs") or {}
    sp = _load("history.json").get("spend") or {}
    days = dict(sp.get("days") or {})
    if sp.get("date"):
        days[sp["date"]] = [sp.get("cf_neurons", 0), sp.get("poll_usd", 0.0)]
    lo = (dt.datetime.utcnow().date() - dt.timedelta(days=6)).isoformat()
    week = {d: v for d, v in days.items() if d >= lo}
    cf = sum(max(n - 10000, 0) * 0.011 / 1000 for n, _ in week.values())
    poll = sum(p for _, p in week.values())
    print(f"\nCOSTS, last 7 days: pictures about US${cf + poll:.2f} (Cloudflare {cf:.2f}, Pollinations {poll:.2f}; "
          f"{len(week)} of 7 days logged, estimates)")
    total = 0.0
    for name, usd in (cfg.get("monthly_usd") or {}).items():
        print(f"  {name}: " + (f"US${float(usd):.2f} a month" if usd is not None else "monthly price not filled in yet"))
        total += float(usd or 0)
    aud = {k: float(v) for k, v in (cfg.get("monthly_aud") or {}).items() if v is not None}
    for name, v in aud.items():
        print(f"  {name}: A${v:.2f} a month")
    a = sum(aud.values())
    print(f"  subscriptions: US${total:.2f} + A${a:.2f} a month (US${total * 12 / 52:.2f} + A${a * 12 / 52:.2f} a week)")
    sales = cfg.get("sales") or []
    print(f"SALES: {len(sales)} recorded, US${sum(float(s.get('usd', 0)) for s in sales):.2f}" if sales else "SALES: nothing on sale yet")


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
        for theme in sorted({r["theme"] for r in w}):
            g = [r for r in w if r["theme"] == theme]
            print(f"  <{theme}> {len(g)} videos: " + "  ".join(f"{p} 24h {_med([_views(r, p, '24') for r in g])}" for p in ("youtube", "tiktok")))
        for r in w:
            cells = []
            for plat, d in r["on"].items():
                m = d["now"]
                cells.append(f"{plat[:2]} {m.get('views', '-')}v {m.get('averageTimeWatched', '-')}s {m.get('shares', '-')}sh {m.get('reactions', '-')}li")
            print(f"    {r['date'][5:]} {r['kind']:12} {r['title'][:58]:58} | " + " | ".join(cells))
    costs()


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
            if d.get("theme") not in ("space", "timely", "body and mind", "animals", "earth and nature", "everyday science"):
                why.append("theme missing (space, timely, body and mind, animals, earth and nature, everyday science)")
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
