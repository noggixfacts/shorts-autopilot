"""Daily upkeep without anybody watching (and without Claude): everything here is free and runs on GitHub.

After every posting run and every planning run it
1. retries a YouTube post that Buffer accepted but YouTube's daily upload limit refused,
2. removes the Buffer drafts of held videos that have since been remade or posted,
3. writes state/REPORT.md: growth, what went out, what was held and why, and anything Hamid should do.

Safety: only posts this system made itself (ids in state/history.json) are ever touched; a draft is deleted only
if Buffer still calls it a draft, and only a post refused for the daily limit is sent again.
Nothing here may stop a run: every step catches its own errors."""
from __future__ import annotations

import datetime as dt

from .common import ROOT, log

REPORT = ROOT / "state" / "REPORT.md"
REPORT_URL = "https://github.com/noggixfacts/shorts-autopilot/blob/main/state/REPORT.md"
GET = "query($i: PostInput!) { post(input: $i) { id status } }"
DELETE = "mutation($i: DeletePostInput!) { deletePost(input: $i) { __typename ... on VoidMutationError { message } } }"
RETRY_DAYS = 6        # older videos are no longer worth sending
RETRY_GAP_H = 6       # leave YouTube alone this long after the last attempt
MAX_TRIES = 4
LIMIT_RAISED = "2026-12-22T06:00"     # Hamid verified the Buffer email and unlocked advanced features


def _now() -> dt.datetime:
    return dt.datetime.utcnow()


def _when(p: dict, key: str = "date") -> dt.datetime:
    return dt.datetime.fromisoformat(str(p.get(key, "2000-01-01T00:00"))[:16])


def _live(p: dict) -> bool:
    return p.get("quality") in (None, "passed")


def _id(p: dict, platform: str) -> str:
    r = str((p.get("results") or {}).get(platform, ""))
    return r[3:] if r.startswith("ok:") else ""


def _status(pid: str) -> str:
    from .publish import _gql
    return str((_gql(GET, {"i": {"id": pid}}).get("post") or {}).get("status") or "")


def _delete(pid: str, allowed: str) -> bool:
    """Delete one Buffer post, only while its status is exactly `allowed`."""
    from .publish import _gql
    if _status(pid) != allowed:
        return False
    r = _gql(DELETE, {"i": {"id": pid}})["deletePost"]
    return r.get("__typename") == "DeletePostSuccess"


def retry_candidate(posts: list[dict], failed: list[dict], now: dt.datetime) -> dict | None:
    """The oldest live video whose YouTube post was refused for the daily limit, if YouTube has had a rest."""
    refused = {f["id"] for f in failed if f.get("platform") == "youtube" and "limit" in str(f.get("reason", "")).lower()}
    tried = [max(_when(p), _when(p, "yt_retry")) for p in posts if _live(p) and _id(p, "youtube")]
    if tried and now - max(tried) < dt.timedelta(hours=RETRY_GAP_H):
        return None
    fresh = [p for p in posts if _live(p) and _id(p, "youtube") and _id(p, "youtube") not in refused
             and now - _when(p) < dt.timedelta(hours=20)]
    if len(fresh) >= 2:                                  # keep YouTube's daily room for today's new videos
        return None
    for p in sorted(posts, key=_when):
        if (_live(p) and p.get("kind") != "story" and _id(p, "youtube") in refused and now - _when(p) < dt.timedelta(days=RETRY_DAYS)
                and int(p.get("yt_tries", 0)) < MAX_TRIES):
            return p
    return None


def retry_youtube(cfg: dict, state, failed: list[dict]) -> str:
    if cfg.get("review_mode", True) or cfg.get("platforms", {}).get("youtube") != "buffer":
        return ""
    p = retry_candidate(state.data.get("posts", []), failed, _now())
    if not p:
        return ""
    import requests
    from .common import env
    from .publish import _gql, post_buffer, youtube_times
    if len(youtube_times()) >= 2:                          # old videos never take a slot from a new one
        return ""
    url = f"https://raw.githubusercontent.com/{env('GITHUB_REPOSITORY')}/media/{p['file']}"
    if requests.head(url, timeout=30).status_code != 200:
        p["yt_tries"] = MAX_TRIES                      # the file is gone: stop trying
        return ""
    old = _id(p, "youtube")
    if _status(old) != "error":                        # never send a video twice
        return ""
    q = "query($i: PostInput!) { post(input: $i) { text } }"
    text = (_gql(q, {"i": {"id": old}}).get("post") or {}).get("text") or p["title"]
    p["yt_retry"] = _now().isoformat(timespec="minutes")
    try:
        new = post_buffer("youtube", {"kind": p["kind"], "title": p["title"], "text": text, "ai_images": True}, url, cfg)
    except requests.RequestException:
        p["yt_tries"] = MAX_TRIES                      # no answer: it may have gone through, so never risk a double
        raise
    p["results"]["youtube"] = f"ok:{new}"
    p["yt_tries"] = int(p.get("yt_tries", 0)) + 1
    try:
        _delete(old, "error")
    except Exception as e:  # noqa: BLE001
        log(f"Old failed YouTube entry not removed: {e}")
    return f"YouTube retry {p['yt_tries']}: {p['title']}"


def superseded(posts: list[dict]) -> list[dict]:
    """Held videos (drafts) that a newer version of the same video has replaced."""
    from .main import _post_key
    out = []
    for i, p in enumerate(posts):
        if _live(p) or p.get("drafts_removed"):
            continue
        for q in posts[i + 1:]:
            same_ep = p.get("kind") == "story" == q.get("kind") and p.get("topic") and p.get("topic") == q.get("topic")
            same = (p.get("kind") == q.get("kind") and p.get("topic") and p.get("topic") == q.get("topic")
                    and _post_key(p.get("title"))[1] == _post_key(q.get("title"))[1])
            if same_ep or same:
                out.append(p)
                break
    return out


def remove_old_drafts(state) -> int:
    n = 0
    for p in superseded(state.data.get("posts", []))[:10]:
        try:
            for platform in list(p.get("results") or {}):
                pid = _id(p, platform)
                if pid and _delete(pid, "draft"):
                    n += 1
            p["drafts_removed"] = True
        except RuntimeError as e:                      # Buffer answered "no such post": already deleted by hand
            p["drafts_removed"] = True
            log(f"Old draft already gone ({p.get('title', '')[:40]}): {str(e)[:120]}")
        except Exception as e:  # noqa: BLE001         # no connection: try again next run
            log(f"Old draft not removed ({p.get('title', '')[:40]}): {e}")
    return n


def _change(hist: list[dict], plat: str, key: str, days: int) -> tuple[float, float]:
    cur = hist[-1]["totals"].get(plat, {}).get(key, 0) or 0
    want = (dt.date.fromisoformat(hist[-1]["date"]) - dt.timedelta(days=days)).isoformat()
    old = next((h for h in reversed(hist) if h["date"] <= want), hist[0])
    return cur, cur - (old["totals"].get(plat, {}).get(key, 0) or 0)


def write_report(state, data: dict, notes: list[str], replies: dict | None = None) -> str:
    """Phone-friendly Markdown page in the repo, refreshed after every run."""
    posts, hist, failed = state.data.get("posts", []), data.get("history") or [], data.get("failed_posts") or []
    now = _now()
    fail_ids = {f["id"]: f for f in failed}
    todo = []
    since = max((now - dt.timedelta(days=3)).isoformat(), LIMIT_RAISED)
    if any("limit" in f["reason"].lower() for f in failed if f["date"] >= since):
        todo.append("YouTube refused a post for its daily limit even after the Buffer email and advanced features were done "
                    "on 22 Dec. Check both really show as verified. Refused videos are retried automatically.")
    if not any(_live(p) and now - _when(p) < dt.timedelta(hours=36) for p in posts):
        todo.append("No video has passed the quality check for 36 hours. Look at the held reasons below.")
    errs = (state.data.get("last_run") or {}).get("errors") or []
    if errs:
        todo.append("The last run had errors: " + " | ".join(str(e)[:200] for e in errs[:3]))
    L = ["# Noggix Facts: daily report", "", f"Updated {now:%d %b %Y %H:%M} UTC, written automatically after every run.", "",
         "## Needs you", ""] + ([f"- {t}" for t in todo] or ["Nothing."]) + ["", "## Growth", ""]
    for plat in ("tiktok", "instagram", "youtube") if hist else ():
        v, d1 = _change(hist, plat, "views", 1)
        _, d7 = _change(hist, plat, "views", 7)
        likes, l7 = _change(hist, plat, "reactions", 7)
        L.append(f"- **{plat.capitalize()}**: {v:,.0f} views ({d1:+,.0f} in a day, {d7:+,.0f} in a week), {likes:,.0f} likes ({l7:+,.0f} in a week)")
    yt = data.get("youtube_channel") or {}
    if yt:
        L.append(f"- YouTube subscribers: {yt.get('subscribers', 0):,}")
    from . import comments
    L += comments.report_lines(replies or {})
    L += ["", "## Last 48 hours", ""]
    recent = [p for p in reversed(posts) if now - _when(p) < dt.timedelta(hours=48)]
    for p in recent:
        if _live(p):
            bad = [k for k in p.get("results") or {} if _id(p, k) in fail_ids or not _id(p, k)]
            L.append(f"- **Posted**: {p['title']} ({p['date'][5:].replace('T', ' ')})" + (f". Not published on {', '.join(bad)}" if bad else ""))
        else:
            why = p["quality"][0] if isinstance(p.get("quality"), list) and p["quality"] else "quality check"
            L.append(f"- **Held**: {p['title']} ({p['date'][5:].replace('T', ' ')}). {str(why)[:160]}")
    if not recent:
        L.append("Nothing was made.")
    vids: dict = {}
    for p in data.get("posts", []):
        v = vids.setdefault(p["title"][:70], [0.0, p.get("link", "")])
        v[0] += float((p.get("metrics") or {}).get("views") or 0)
    L += ["", "## Best videos (views, all platforms)", ""]
    L += [f"- {v[0]:,.0f}: [{t}]({v[1]})" if v[1] else f"- {v[0]:,.0f}: {t}"
          for t, v in sorted(vids.items(), key=lambda kv: -kv[1][0])[:5]]
    if notes:
        L += ["", "## Upkeep this run", ""] + [f"- {n}" for n in notes]
    text = "\n".join(L) + "\n"
    REPORT.write_text(text, encoding="utf-8")
    return text


def run(cfg: dict, state, data: dict) -> list[str]:
    notes = []
    try:
        from .publish import free_slot, youtube_times
        used = youtube_times()
        nxt = free_slot(used, _now(), int((cfg.get("youtube") or {}).get("daily_limit", 3)))
        log(f"YouTube: {len(used)} of the 3 posts per 24 hours used or booked; next free slot {nxt:%d %b %H:%M} UTC")
    except Exception as e:  # noqa: BLE001
        log(f"YouTube slots not read: {str(e)[:200]}")
    try:
        r = retry_youtube(cfg, state, data.get("failed_posts") or [])
        if r:
            notes.append(r)
    except Exception as e:  # noqa: BLE001
        log(f"YouTube retry skipped: {e}")
    n = remove_old_drafts(state)
    if n:
        notes.append(f"{n} replaced drafts removed from Buffer")
    for x in notes:
        log(f"Upkeep: {x}")
    try:
        from . import comments, host
        write_report(state, data, notes, comments._load())
        host.save_file(REPORT, "state/REPORT.md", "Daily report [skip ci]")
    except Exception as e:  # noqa: BLE001
        log(f"Report not written: {e}")
    return notes
