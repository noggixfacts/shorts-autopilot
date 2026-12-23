"""Collects how every posted video is doing, on every platform, into state/insights.json.

Sources (all free):
- Buffer's API: per-post metrics for YouTube, TikTok and Instagram (views, likes, comments, shares,
  watch time...). Buffer refreshes them daily for 30 days after posting (YouTube 90).
- YouTube Data API: channel subscribers / total views / video count, and per-video public counts.

The file keeps the latest numbers for each post plus one daily snapshot of the totals, so growth can
be read over time by the daily review and shown on the dashboard.
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import requests

from .common import ROOT, env, log

FILE = ROOT / "state" / "insights.json"

POSTS = """query {
  posts(first: 50%(after)s, input: {organizationId: %(org)s, filter: {status: [sent], channelIds: %(ch)s}}) {
    edges { node { id text sentAt dueAt channelId channelService externalLink
                   metrics { type name value unit } metricsUpdatedAt } }
    pageInfo { endCursor hasNextPage }
  }
}"""


def _buffer_posts(days: int) -> tuple[list[dict], list[str]]:
    from .publish import _gql
    notes, out = [], []
    cutoff = (dt.datetime.utcnow() - dt.timedelta(days=days)).isoformat()
    for org in _gql("query { account { organizations { id name } } }")["account"]["organizations"]:
        chans = _gql('query { channels(input: {organizationId: "%s"}) { id name service } }' % org["id"])["channels"]
        names = {c["id"]: (c["service"].lower(), c["name"]) for c in chans}
        after = None
        for _ in range(10):
            try:
                d = _gql(POSTS % {"org": json.dumps(org["id"]), "ch": json.dumps(list(names)),
                                  "after": f", after: {json.dumps(after)}" if after else ""})["posts"]
            except RuntimeError as e:      # schema differences: keep going with what we have
                notes.append(str(e)[:300])
                break
            for e in d["edges"]:
                n = e["node"]
                when = n.get("sentAt") or n.get("dueAt") or ""
                if when and when < cutoff:
                    continue
                svc, cname = names.get(n["channelId"], (str(n.get("channelService", "")).lower(), ""))
                out.append({
                    "id": n["id"], "platform": svc, "channel": cname, "sent": when[:16],
                    "title": (n.get("text") or "").split("\n")[0][:90], "link": n.get("externalLink") or "",
                    "metrics": {m["type"]: m["value"] for m in (n.get("metrics") or []) if m.get("value") is not None},
                    "updated": (n.get("metricsUpdatedAt") or "")[:16]})
            if not d["pageInfo"]["hasNextPage"]:
                break
            after = d["pageInfo"]["endCursor"]
    return out, notes


FAILED = """query {
  posts(first: 50, input: {organizationId: %(org)s, filter: {status: [error], channelIds: %(ch)s}}) {
    edges { node { id text dueAt createdAt channelId channelService error { message } } }
  }
}"""


def _buffer_failed(days: int) -> list[dict]:
    """Posts Buffer accepted but could not publish. Posting only returns an id, so these looked "ok" in
    history.json: four YouTube posts between 13 and 16 Dec 2026 never went out and nobody was told."""
    from .publish import _gql
    cutoff = (dt.datetime.utcnow() - dt.timedelta(days=days)).isoformat()
    out = []
    for org in _gql("query { account { organizations { id name } } }")["account"]["organizations"]:
        chans = _gql('query { channels(input: {organizationId: "%s"}) { id name service } }' % org["id"])["channels"]
        d = _gql(FAILED % {"org": json.dumps(org["id"]), "ch": json.dumps([c["id"] for c in chans])})["posts"]
        for e in d["edges"]:
            n = e["node"]
            when = n.get("dueAt") or n.get("createdAt") or ""
            if when >= cutoff:
                out.append({"id": n["id"], "platform": str(n.get("channelService", "")).lower(), "date": when[:16],
                            "title": (n.get("text") or "").split("\n")[0][:90],
                            "reason": str((n.get("error") or {}).get("message") or "no reason given")[:300]})
    return sorted(out, key=lambda p: p["date"], reverse=True)


def _youtube_channel(cfg: dict) -> dict:
    key = env("YOUTUBE_API_KEY", required=False)
    if not key:
        return {}
    handle = (cfg.get("insights") or {}).get("youtube_handle", "noggixfacts")
    r = requests.get("https://www.googleapis.com/youtube/v3/channels", timeout=30,
                     params={"part": "statistics,snippet", "forHandle": handle},
                     headers={"X-Goog-Api-Key": key})
    items = r.json().get("items") or []
    if not items:
        return {}
    s = items[0]["statistics"]
    return {"subscribers": int(s.get("subscriberCount", 0)), "views": int(s.get("viewCount", 0)),
            "videos": int(s.get("videoCount", 0))}


def _num(v) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


def _by_age(p: dict, ages: dict) -> None:
    """Remember a post's numbers when it was 1, 3 and 7 days old, so weeks can be compared fairly (src/weekly.py)."""
    try:
        age = (dt.datetime.fromisoformat(p["updated"][:16]) - dt.datetime.fromisoformat(p["sent"][:16])).total_seconds() / 3600
    except (KeyError, ValueError):
        age = -1
    for mark, top in ((24, 54), (72, 102), (168, 216)):       # Buffer refreshes daily: allow a bit over a day's delay
        if str(mark) not in ages and mark <= age < top and p.get("metrics"):
            ages[str(mark)] = {k: p["metrics"].get(k) for k in ("views", "reactions", "comments", "shares", "saves", "averageTimeWatched")
                               if p["metrics"].get(k) is not None}
    if ages:
        p["by_age"] = ages


def collect(cfg: dict) -> dict:
    """Refresh state/insights.json. Never raises: insights must not stop a video from being made."""
    data: dict = {}
    if FILE.exists():
        try:
            data = json.loads(FILE.read_text(encoding="utf-8"))
        except ValueError:
            data = {}
    now = dt.datetime.utcnow()
    today = now.strftime("%Y-%m-%d")
    days = int((cfg.get("insights") or {}).get("days", 60))
    try:
        posts, notes = _buffer_posts(days)
    except Exception as e:  # noqa: BLE001
        posts, notes = [], [f"Buffer: {e}"[:300]]
    try:
        failed = _buffer_failed(14)
    except Exception as e:  # noqa: BLE001
        failed, notes = data.get("failed_posts", []), notes + [f"Buffer failed posts: {e}"[:300]]
    try:
        yt = _youtube_channel(cfg)
    except Exception as e:  # noqa: BLE001
        yt, notes = {}, notes + [f"YouTube: {e}"[:200]]

    known = {p["id"]: p for p in data.get("posts", [])}
    for p in posts:                         # Buffer stops refreshing old posts: keep their last numbers
        ages = (known.get(p["id"]) or {}).get("by_age") or {}
        if p["metrics"] or p["id"] not in known:
            known[p["id"]] = p
        _by_age(known[p["id"]], ages)
    gone = [str(x) for x in ((cfg.get("insights") or {}).get("deleted_posts") or [])]
    allp = sorted((p for p in known.values()          # posts deleted from the platforms don't count
                   if not any(g and (g in p.get("link", "") or g == p.get("id")) for g in gone)),
                  key=lambda p: p.get("sent", ""), reverse=True)[:300]

    totals: dict = {}
    for p in allp:
        t = totals.setdefault(p["platform"] or "other", {"posts": 0})
        t["posts"] += 1
        for k, v in p["metrics"].items():
            t[k] = round(t.get(k, 0) + _num(v), 2)
    snap = {"date": today, "totals": totals, "youtube_channel": yt}
    history = [h for h in data.get("history", []) if h.get("date") != today] + [snap]
    data = {"updated": now.isoformat(timespec="minutes") + "Z", "posts": allp, "history": history[-400:],
            "youtube_channel": yt, "failed_posts": failed, "notes": notes}
    FILE.parent.mkdir(parents=True, exist_ok=True)
    FILE.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    views = {k: v.get("views", 0) for k, v in totals.items()}
    log(f"Insights: {len(allp)} posts tracked; views by platform {views}; YouTube {yt}" +
        (f"; notes: {notes}" if notes else ""))
    for p in failed[:6]:
        log(f"NOT PUBLISHED by Buffer: {p['platform']} {p['date']} {p['title'][:60]} -> {p['reason']}")
    return data


def summary(data: dict, top: int = 5) -> str:
    """Short text for the run report / daily review."""
    lines = []
    for plat, t in sorted((data.get("history") or [{}])[-1].get("totals", {}).items()):
        lines.append(f"{plat}: {t.get('posts', 0)} posts, " +
                     ", ".join(f"{k} {int(v) if float(v).is_integer() else v}" for k, v in t.items() if k != "posts"))
    best = sorted(data.get("posts", []), key=lambda p: _num(p["metrics"].get("views")), reverse=True)[:top]
    lines += [f"top: {p['platform']} {int(_num(p['metrics'].get('views')))} views - {p['title'][:60]}" for p in best]
    lines += [f"NOT PUBLISHED: {p['platform']} {p['date']} {p['title'][:50]} ({p['reason'][:120]})"
              for p in data.get("failed_posts", [])[:5]]
    return "\n".join(lines)
