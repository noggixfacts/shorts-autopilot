"""Posts finished shorts: TikTok / YouTube / Instagram through Buffer's free API,
Facebook Reels directly through Meta's Graph API."""
from __future__ import annotations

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


def post_buffer(service: str, short: dict, url: str, cfg: dict) -> str:
    channel_id = buffer_channels().get(service)
    if not channel_id:
        raise RuntimeError(f"No {service} channel connected in Buffer")
    # AI pictures are always drawn in a clearly animated cartoon style, which YouTube and TikTok
    # don't require to be labelled (their rules cover realistic-looking AI content)
    ai = ((bool(cfg.get("label_ai_generated", True)) and short["kind"] == "scratch")
          or (bool(short.get("ai_images")) and bool(cfg.get("label_cartoon_ai", True))))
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
        # Buffer's free plan allows one YouTube post per channel per rolling 24 hours: schedule it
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
                                        "description": ((short.get("texts") or {}).get("facebook") or short["text"])[:2000], "access_token": token},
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
                pid = post_buffer(platform, short, url, cfg)
            else:
                raise RuntimeError(f"Unknown route '{route}' for {platform}")
            results[platform] = f"ok:{pid}"
            log(f"  {platform}: {'drafted' if cfg.get('review_mode', True) else 'posted'} ({pid})")
        except Exception as e:
            results[platform] = f"error:{e}"[:300]
            log(f"  {platform}: FAILED - {e}")
    return results
