"""Reach research for Hamid's Gemini reels: real search demand + what is working right now, then
per-platform titles, captions, hashtags and a first comment built from it.

1. Keywords: the topic's 3 core search phrases, from the voiceover.
2. YouTube autocomplete (free, no key): what people actually type for each phrase.
3. YouTube Data API (YOUTUBE_API_KEY): the most-viewed Shorts of the last 30 days for each phrase, with
   their titles and hashtags, weighted by views per day.
4. Gemini with Google Search: the hashtags and caption style working on TikTok, Instagram, Facebook and
   YouTube this week for this topic.
5. One packaging pass writes everything per platform from that evidence.
Every step can fail on its own; the packaging pass uses whatever evidence came back.
"""
from __future__ import annotations

import datetime as dt
import json
import re
from collections import Counter

import requests

from . import llm
from .common import env, log

YT = "https://www.googleapis.com/youtube/v3"
UA = {"User-Agent": "Mozilla/5.0 (noggix-shorts-autopilot reach research)"}
TAG = re.compile(r"#(\w{2,40})")


def _keywords(transcript: str, kind: str, cfg: dict) -> list[str]:
    d = llm.ask_json(f"""This is the voiceover of a {'fact' if kind == 'fact' else 'story'} short video:
\"\"\"{transcript[:2000]}\"\"\"
Give the 3 search phrases (2-4 words each, lower case) a viewer would type into YouTube or TikTok search
to find a video like this. The first is the main topic. Return JSON: {{"keywords": ["...", "...", "..."]}}""",
                     cfg, temperature=0.3)
    kws = [str(k).strip().lower() for k in (d or {}).get("keywords", []) if str(k).strip()]
    return kws[:3]


def _autocomplete(q: str) -> list[str]:
    try:
        r = requests.get("https://suggestqueries.google.com/complete/search", headers=UA, timeout=20,
                         params={"client": "firefox", "ds": "yt", "q": q, "hl": "en"})
        return [s for s in r.json()[1]][:8]
    except Exception as e:  # noqa: BLE001
        log(f"Reach: autocomplete '{q}' failed: {e}")
        return []


def _top_shorts(q: str) -> list[dict]:
    key = env("YOUTUBE_API_KEY", required=False)
    if not key:
        return []
    after = (dt.datetime.utcnow() - dt.timedelta(days=30)).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        r = requests.get(f"{YT}/search", timeout=30, headers={"X-Goog-Api-Key": key}, params={
            "part": "id", "q": f"{q} #shorts", "type": "video", "videoDuration": "short", "order": "viewCount",
            "publishedAfter": after, "maxResults": 15, "relevanceLanguage": "en"})
        ids = [it["id"]["videoId"] for it in r.json().get("items", []) if it.get("id", {}).get("videoId")]
        if not ids:
            return []
        r = requests.get(f"{YT}/videos", timeout=30, headers={"X-Goog-Api-Key": key},
                         params={"part": "snippet,statistics", "id": ",".join(ids)})
    except Exception as e:  # noqa: BLE001
        log(f"Reach: YouTube search '{q}' failed: {e}")
        return []
    now = dt.datetime.utcnow()
    out = []
    for it in r.json().get("items", []):
        s, st = it["snippet"], it.get("statistics", {})
        pub = dt.datetime.fromisoformat(s["publishedAt"].replace("Z", "+00:00")).replace(tzinfo=None)
        vpd = int(st.get("viewCount", 0)) / max((now - pub).total_seconds() / 86400, 0.5)
        tags = {t.lower() for t in TAG.findall(s.get("title", "") + " " + s.get("description", ""))}
        tags |= {t.lower().replace(" ", "") for t in (s.get("tags") or [])[:15]}
        out.append({"title": s["title"][:90], "views_per_day": round(vpd), "tags": sorted(tags)})
    out.sort(key=lambda x: x["views_per_day"], reverse=True)
    return out[:10]


def _web_research(keywords: list[str], kind: str, cfg: dict) -> dict:
    today = dt.date.today().isoformat()
    try:
        d = llm.ask_json(f"""Use Google Search. Today is {today}. For short vertical videos about: {', '.join(keywords)}
({'a surprising true fact' if kind == 'fact' else 'one part of a suspense story told over several days'}),
find what is working RIGHT NOW on TikTok, Instagram Reels, Facebook Reels and YouTube Shorts:
the hashtags creators in this niche use on each platform this month (no generic spam like #fyp #viral),
the search keywords people use, and the caption style that gets comments and shares.
Return JSON only: {{"tiktok": {{"hashtags": [...], "keywords": [...]}}, "instagram": {{"hashtags": [...], "keywords": [...]}},
"facebook": {{"hashtags": [...]}}, "youtube": {{"hashtags": [...], "keywords": [...]}}, "notes": "..."}}""",
                         cfg, temperature=0.4, search=True)
        return d if isinstance(d, dict) else {}
    except Exception as e:  # noqa: BLE001
        log(f"Reach: web research failed: {e}")
        return {}


def research(transcript: str, kind: str, cfg: dict) -> dict:
    """Evidence for the packaging pass. Never raises."""
    ev: dict = {"keywords": [], "searches": {}, "top_shorts": [], "yt_tags": [], "web": {}}
    try:
        ev["keywords"] = _keywords(transcript, kind, cfg)
    except Exception as e:  # noqa: BLE001
        log(f"Reach: keywords failed: {e}")
    tags: Counter = Counter()
    for kw in ev["keywords"]:
        ev["searches"][kw] = _autocomplete(kw)
        shorts = _top_shorts(kw)
        ev["top_shorts"] += shorts[:5]
        for s in shorts:
            for t in s["tags"]:
                if t not in ("shorts", "short", "fyp", "viral", "foryou", "trending", "youtubeshorts"):
                    tags[t] += max(s["views_per_day"], 1) ** 0.5
    ev["yt_tags"] = [t for t, _ in tags.most_common(15)]
    if ev["keywords"]:
        ev["web"] = _web_research(ev["keywords"], kind, cfg)
    log(f"Reach: keywords {ev['keywords']}; {sum(len(v) for v in ev['searches'].values())} searches, "
        f"{len(ev['top_shorts'])} top Shorts, {len(ev['yt_tags'])} YouTube tags, web: {bool(ev['web'])}")
    return ev


def package(transcript: str, kind: str, part, cfg: dict, ev: dict) -> dict:
    """Titles, per-platform captions, hashtags and a first comment, from the research."""
    story = kind != "fact"
    nxt = f"Part {int(part) + 1}" if story and part else "the next part"
    prompt = f"""You package a vertical short video for maximum reach on the channel "{cfg['channel']['name']}".
Type: {'STORY, Part ' + str(part) + ' of a multi-part suspense story' if story else 'FACT video (single video, no parts)'}.
Length: {cfg.get('_reel_seconds', '?')} seconds ({'a vertical Short/Reel' if cfg.get('_reel_vertical', True) else 'a landscape video'}).
Voiceover:
\"\"\"{transcript[:2500] or '(no voiceover)'}\"\"\"

RESEARCH (real data, use it):
- Search phrases people type on YouTube: {json.dumps(ev.get('searches', {}))[:1500]}
- Hashtags on the most-viewed Shorts of the last 30 days in this niche (most-viewed first): {ev.get('yt_tags', [])}
- Those Shorts' titles: {[s['title'] for s in ev.get('top_shorts', [])][:8]}
- This month on each platform (Google Search): {json.dumps(ev.get('web', {}))[:2500]}

RULES
- Everything must be true to what the video says. No clickbait the video does not pay off. English.
- Pick ONE primary search phrase (how people actually type it, ideally one the voiceover says out loud) and put
  it in the first 80 characters of every caption and in the title: spoken + on screen + caption is what the
  platforms' search ranks.
- Sound like a person: plain words, at most 1 emoji per caption, no "you won't believe", "mind-blowing",
  "delve", "unleash", "journey", "buckle up", "it's not X, it's Y", no stacks of three adjectives.
- "title" (YouTube, max 70 chars): put the strongest real search phrase in the first 40 characters, plus a
  curiosity gap{', ending with " (Part ' + str(part) + ')"' if story and part else ''}.
- "captions" per platform, written for that platform:
  youtube: 1-2 sentences using the main search phrases naturally (YouTube search reads this).
  tiktok: 150-300 characters: 2-3 natural sentences with the main search keywords written in (TikTok search ranks
    caption words above hashtags), then a question.
  instagram: a hook line, 1-2 keyword-rich sentences, then a question (Instagram search reads captions).
  facebook: 1-2 conversational sentences and a question that makes people tag a friend.
  {'Every caption ends with: ' + nxt + ' tomorrow.' if story else 'Fact captions state the fact plainly and accurately.'}
- "hashtags" per platform, without "#", lower case, no spaces, only real tags from the research where possible,
  mixing 1 broad topic tag, 2-3 specific niche tags and 1 community tag; never #fyp #viral #foryou:
  youtube: exactly 2 (#shorts is added for you); tiktok: 3-4 ({'include storytime' if story else 'include learnontiktok or sciencetok'});
  instagram: 4-5 (Instagram allows 5); facebook: 2.
- "first_comment": one short comment from the channel that starts a conversation
  ({'e.g. a guess about what happens next' if story else 'e.g. a follow-up question or a bonus detail that is true'}).
Return JSON only: {{"title": "...", "captions": {{"youtube": "...", "tiktok": "...", "instagram": "...", "facebook": "..."}},
"hashtags": {{"youtube": [...], "tiktok": [...], "instagram": [...], "facebook": [...]}}, "first_comment": "..."}}"""
    d = llm.ask_json(prompt, cfg, temperature=0.6)
    if not isinstance(d, dict) or not d.get("title") or not isinstance(d.get("captions"), dict):
        raise ValueError("incomplete packaging")
    return d
