"""Posts finished shorts: TikTok / YouTube / Instagram through Buffer's free API,
Facebook Reels directly through Meta's Graph API."""
from __future__ import annotations

import datetime as dt
import json
import time

import requests

from .common import env, log

BUFFER = "https://api.buffer.com"

CREATE = """mutation CreatePost($input: CreatePostInput!) {
  createPost(input: $input) {
    ... on PostActionSuccess { post { id } }
    ... on MutationError { message }
  }
}"""


def _gql(query: str, variables: dict | None = None) -> dict:
    r = requests.post(BUFFER, json={"query": query, "variables": variables or {}},
                      headers={"Authorization": f"Bearer {env('BUFFER_API_KEY')}"}, timeout=60)
    if r.status_code != 200:
        raise RuntimeError(f"Buffer HTTP {r.status_code}: {r.text[:400]}")
    data = r.json()
    if data.get("errors"):
        raise RuntimeError(f"Buffer error: {data['errors']}")
    return data["data"]


_channels: dict[str, str] | None = None


def buffer_channels() -> dict[str, str]:
    """service name -> channel id, discovered automatically from your Buffer account."""
    global _channels
    if _channels is None:
        _channels = {}
        orgs = _gql("query { account { organizations { id name } } }")["account"]["organizations"]
        for org in orgs:
            q = 'query { channels(input: {organizationId: "%s"}) { id name service } }' % org["id"]
            for ch in _gql(q)["channels"]:
                _channels.setdefault(ch["service"].lower(), ch["id"])
        log(f"Buffer channels found: {', '.join(_channels) or 'none'}")
    return _channels


RECENT = """query {
  posts(first: 50%(after)s, input: {organizationId: %(org)s, filter: {status: [sent, sending, scheduled, error], channelIds: [%(ch)s]}}) {
    edges { node { id status sentAt dueAt createdAt } }
    pageInfo { endCursor hasNextPage }
  }
}"""
DAY, MARGIN = dt.timedelta(hours=24), dt.timedelta(minutes=3)


def youtube_times() -> list[dt.datetime]:
    """When YouTube posts went out, were refused (a refusal uses up a slot too) or are booked, from 24 hours ago on."""
    ch, out = buffer_channels().get("youtube"), []
    since = dt.datetime.utcnow() - DAY - MARGIN
    for org in _gql("query { account { organizations { id } } }")["account"]["organizations"]:
        after = ""
        for _ in range(10):
            d = _gql(RECENT % {"org": json.dumps(org["id"]), "ch": json.dumps(ch), "after": after})["posts"]
            for e in d["edges"]:
                n = e["node"]
                when = n.get("sentAt") or n.get("dueAt") or n.get("createdAt")
                if when:
                    t = dt.datetime.fromisoformat(when[:19])
                    if t > since:
                        out.append(t)
            if not d["pageInfo"]["hasNextPage"]:
                break
            after = f', after: {json.dumps(d["pageInfo"]["endCursor"])}'
    return sorted(out)


def free_slot(times: list[dt.datetime], start: dt.datetime, limit: int) -> dt.datetime:
    """The first moment from `start` on when one more post keeps every rolling 24 hours within the limit."""
    span = DAY + MARGIN

    def fits(c: dt.datetime) -> bool:
        every = sorted(times + [c])
        return all(sum(1 for x in every if e - span < x <= e) <= limit for e in every if c <= e < c + span)

    for c in sorted([start] + [t + span for t in times if t + span > start]):
        if fits(c):
            return c
    return max(times) + span


class YouTubeFull(Exception):
    pass


def _plan_youtube(short: dict, cfg: dict) -> None:
    """Buffer allows a paid channel 3 YouTube posts per rolling 24 hours (its support team, 23 Dec 2026): book the next free
    slot instead of being refused. Raises when the wait is too long for this kind of video."""
    limit = int((cfg.get("youtube") or {}).get("daily_limit", 3))
    now = dt.datetime.utcnow()
    start = now
    if short.get("youtube_due"):
        start = max(now, dt.datetime.fromisoformat(short["youtube_due"].replace("Z", "")[:19]))
    slot = free_slot(youtube_times(), start, limit)
    wait = (slot - now).total_seconds() / 3600
    # the 1-minute trend video gives way: hand-written Shorts and the long video matter more on YouTube
    most = 4 if short.get("kind") == "tiktok" else 26
    if wait > most:
        raise YouTubeFull(f"skipped: YouTube is full for the next {wait:.0f} hours (Buffer allows {limit} a day)")
    if slot > now + dt.timedelta(minutes=1):
        short["youtube_due"] = slot.strftime("%Y-%m-%dT%H:%M:%S.000Z")
        log(f"  youtube: booked for {slot:%d %b %H:%M} UTC ({limit} posts per 24 hours)")
    else:
        short.pop("youtube_due", None)


def needs_ai_label(short: dict, cfg: dict) -> bool:
    # the documentary look can pass for real, so AI pictures carry the platforms' AI label (label_cartoon_ai)
    return ((bool(cfg.get("label_ai_generated", True)) and short["kind"] == "scratch")
            or (bool(short.get("ai_images")) and bool(cfg.get("label_cartoon_ai", True))))


def post_buffer(service: str, short: dict, url: str, cfg: dict) -> str:
    channel_id = buffer_channels().get(service)
    if not channel_id:
        raise RuntimeError(f"No {service} channel connected in Buffer")
    ai = needs_ai_label(short, cfg)
    meta: dict = {}
    if service == "youtube":
        meta = {"youtube": {"title": short["title"][:100], "categoryId": str(short.get("yt_category") or cfg["youtube"]["category_id"]),
                            "privacy": "public", "madeForKids": False,
                            "type": short.get("yt_type") or ("regularVideo" if short.get("kind") == "compilation" else "short"),
                            "isAiGenerated": ai}}
    elif service == "tiktok":
        meta = {"tiktok": {"title": short["title"][:90], "isAiGenerated": ai}}
    elif service == "instagram":
        # since 2 Dec 2026 Meta stops recommending realistic AI video that carries no AI label
        meta = {"instagram": {"type": "reel", "shouldShareToFeed": True, "isAiGenerated": ai}}
    elif service == "facebook":
        # Buffer has no AI switch for Facebook: the mark inside the file (ailabel.py) is all it can carry
        meta = {"facebook": {"type": short.get("fb_type") or "reel"}}
    if service == "instagram" and short.get("first_comment") and cfg.get("first_comments", True):   # FB Reels: no first comment
        meta[service]["firstComment"] = short["first_comment"]       # paid Buffer plans
    review = bool(cfg.get("review_mode", True))
    inp = {
        "channelId": channel_id,
        "text": (short.get("texts") or {}).get(service) or short["text"],
        "schedulingType": "automatic",
        "mode": "addToQueue" if review else "shareNow",
        "assets": [{"video": {"url": url, "metadata": {"title": short["title"][:100]}}}],
        "metadata": meta,
        "aiAssisted": True,
    }
    if review:
        inp["saveToDraft"] = True
    elif service == "youtube" and short.get("youtube_due"):
        # the channel's YouTube room is used up for now: go out as soon as there is a free slot
        inp["mode"] = "customScheduled"
        inp["dueAt"] = short["youtube_due"]
    res = _gql(CREATE, {"input": inp})["createPost"]
    if "post" not in res:
        raise RuntimeError(res.get("message", str(res)))
    return res["post"]["id"]


def post_facebook(short: dict, url: str, cfg: dict) -> str:
    page = env("FB_PAGE_ID")
    token = env("FB_PAGE_TOKEN")
    ver = cfg.get("facebook", {}).get("graph_version", "v23.0")
    base = f"https://graph.facebook.com/{ver}/{page}/video_reels"
    r = requests.post(base, data={"upload_phase": "start", "access_token": token}, timeout=60).json()
    if "video_id" not in r:
        raise RuntimeError(f"Facebook start failed: {r}")
    vid = r["video_id"]
    up = requests.post(f"https://rupload.facebook.com/video-upload/{ver}/{vid}",
                       headers={"Authorization": f"OAuth {token}", "file_url": url}, timeout=300).json()
    if not up.get("success"):
        raise RuntimeError(f"Facebook upload failed: {up}")
    state = "DRAFT" if cfg.get("review_mode", True) else "PUBLISHED"
    for _ in range(3):
        fin = requests.post(base, data={"upload_phase": "finish", "video_id": vid, "video_state": state,
                                        "description": ((short.get("texts") or {}).get("facebook") or short["text"])[:2000], "access_token": token,
                                        **({"is_ai_generated": "true"} if needs_ai_label(short, cfg) else {})},
                            timeout=60).json()
        if fin.get("success"):
            return vid
        time.sleep(20)                 # Facebook may still be processing the upload
    raise RuntimeError(f"Facebook finish failed: {fin}")


def post_everywhere(short: dict, url: str, cfg: dict) -> dict:
    results = {}
    for platform, route in cfg["platforms"].items():
        if route == "off":
            continue
        try:
            if route == "graph" and platform == "facebook":
                pid = post_facebook(short, url, cfg)
            elif route == "buffer":
                if platform == "youtube" and not cfg.get("review_mode", True):
                    try:
                        _plan_youtube(short, cfg)
                    except (requests.RequestException, RuntimeError, KeyError, TypeError, ValueError) as e:
                        log(f"  youtube: slots not checked ({type(e).__name__} {str(e)[:200]}); posting now")
                pid = post_buffer(platform, short, url, cfg)
            else:
                raise RuntimeError(f"Unknown route '{route}' for {platform}")
            results[platform] = f"ok:{pid}"
            log(f"  {platform}: {'drafted' if cfg.get('review_mode', True) else 'posted'} ({pid})")
        except Exception as e:
            results[platform] = f"error:{e}"[:300]
            log(f"  {platform}: FAILED - {e}")
    return results
