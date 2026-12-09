"""Daily cross-platform trend research, done once a day and shared by every video that day.

1. Each platform is researched on its own:
   - YouTube Shorts: real numbers from the YouTube Data API (the most-viewed Shorts of the last week
     for our niche's search terms, ranked by views per day), plus a Google-search pass on what is
     trending in Shorts.
   - TikTok and Instagram Reels: a Google-search pass each (Gemini with Search grounding) on the
     topics, questions, formats and hashtags trending this week.
2. A strategist step compares the three and picks the topics and formats with the best chance on ALL
   platforms at once (one video is posted everywhere), with per-platform hashtags and the angle,
   emotion and hook to use.
The result is kept in state/history.json "trends" for the day; if Gemini's quota is used up, the
YouTube numbers alone still give a brief.
"""
from __future__ import annotations

import datetime as dt
import json

import requests

from . import llm
from .common import State, env, log

YT = "https://www.googleapis.com/youtube/v3"

PLATFORM = """Use Google Search to research what is trending on {platform} RIGHT NOW (the week of {date}) for a
faceless channel about: {niche}.
Find: trending topics and questions people search, the story formats and hooks that are getting the most
views and shares there this week, typical length and pacing that is working, and the hashtags used.
Only topics that can be told as true, family-friendly stories or explanations. Skip tragedies and
disasters, politics, real private people, celebrity gossip and any health, money or legal advice.
Return JSON only:
{{"platform": "{platform}", "topics": [{{"topic": "...", "why": "...", "evidence": "what you saw, with the source site"}}],
  "formats": ["..."], "hooks": ["example opening lines that are working"], "hashtags": ["..."],
  "notes": "anything else specific to {platform} this week"}}
Give 6 to 10 topics."""

MERGE = """You are the content strategist for {channel}, a faceless channel about: {niche}.
One video is posted to YouTube Shorts, TikTok and Instagram Reels at the same time, so we need topics
that can win on ALL THREE. Below is this week's research for each platform, researched separately.
{research}
Topics we ALREADY covered (never repeat them):
{avoid}

Compare the platforms and pick the 6 best topics for us: ones trending (or rising) on more than one
platform, or evergreen ones that match the formats and emotions working on all three, that fit our niche
and can be told as true, verifiable, family-friendly stories with an original angle. Never pick anything
that gives health, diet, medical, money, legal or political advice or tips, news of tragedies, or real
private people: those break the channel's monetization rules even when they trend. For each, score its
chances 1-10 on each platform, say the angle and the high-arousal emotion to aim for (awe, surprise,
tension), and give 3 hashtags per platform. Also list the formats and hook styles working across all three.
Return JSON only:
{{"common": [{{"topic": "...", "angle": "...", "emotion": "...", "format": "...", "hook": "a scroll-stopping first line",
   "scores": {{"youtube": 0, "tiktok": 0, "instagram": 0}}, "why": "why it works on each platform",
   "hashtags": {{"youtube": ["..."], "tiktok": ["..."], "instagram": ["..."]}}}}],
  "formats": ["..."], "hook_styles": ["..."], "platform_notes": {{"youtube": "...", "tiktok": "...", "instagram": "..."}}}}"""


def youtube_shorts_data(cfg: dict) -> list[dict]:
    """The most-viewed Shorts of the last 7 days for our search terms (real numbers, free API)."""
    key = env("YOUTUBE_API_KEY", required=False)
    if not key:
        return []
    t = cfg.get("trends") or {}
    queries = t.get("youtube_queries") or ["facts", "history mystery", "science facts", "space facts"]
    after = (dt.datetime.utcnow() - dt.timedelta(days=int(t.get("youtube_days", 7)))).strftime("%Y-%m-%dT%H:%M:%SZ")
    ids: list[str] = []
    for q in queries[: int(t.get("youtube_max_queries", 4))]:        # each search costs 100 of 10,000 daily units
        try:
            r = requests.get(f"{YT}/search", timeout=30, params={
                "part": "id", "q": f"{q} #shorts", "type": "video", "videoDuration": "short", "order": "viewCount",
                "publishedAfter": after, "maxResults": 15, "relevanceLanguage": "en"}, headers={"X-Goog-Api-Key": key})
            ids += [it["id"]["videoId"] for it in r.json().get("items", []) if it.get("id", {}).get("videoId")]
        except Exception as e:  # noqa: BLE001
            log(f"YouTube trend search '{q}' failed: {e}")
    ids = list(dict.fromkeys(ids))[:50]
    if not ids:
        return []
    r = requests.get(f"{YT}/videos", timeout=30, params={"part": "snippet,statistics", "id": ",".join(ids)},
                     headers={"X-Goog-Api-Key": key})
    out = []
    now = dt.datetime.utcnow()
    for it in r.json().get("items", []):
        s, st = it["snippet"], it.get("statistics", {})
        pub = dt.datetime.fromisoformat(s["publishedAt"].replace("Z", "+00:00")).replace(tzinfo=None)
        days = max((now - pub).total_seconds() / 86400, 0.5)
        views = int(st.get("viewCount", 0))
        out.append({"title": s["title"][:100], "views": views, "views_per_day": round(views / days),
                    "likes": int(st.get("likeCount", 0)), "comments": int(st.get("commentCount", 0)),
                    "channel": s.get("channelTitle", "")})
    out.sort(key=lambda x: x["views_per_day"], reverse=True)
    return out[:20]


UA = {"User-Agent": "Mozilla/5.0 (noggix-shorts-autopilot trend research)"}


def free_signals() -> dict:
    """Real, key-free trend data that doesn't need Gemini: what people search (Google Trends daily RSS),
    what they read (Wikipedia's most-viewed articles yesterday) and what they upvote as fascinating facts
    (Reddit r/todayilearned, top of the week)."""
    import re
    import xml.etree.ElementTree as ET
    out: dict = {}
    gt = []
    for geo in ("US", "GB", "AU"):
        try:
            r = requests.get(f"https://trends.google.com/trending/rss?geo={geo}", headers=UA, timeout=30)
            root = ET.fromstring(r.content)
            for it in root.iter("item"):
                title = (it.findtext("title") or "").strip()
                traffic = next((c.text for c in it if c.tag.endswith("approx_traffic")), "")
                if title:
                    gt.append(f"{title} ({geo}, {traffic})")
        except Exception as e:  # noqa: BLE001
            log(f"Google Trends {geo} unavailable: {str(e)[:80]}")
    out["google_trends_today"] = gt[:45]
    try:
        y = dt.date.today() - dt.timedelta(days=1)
        r = requests.get(f"https://wikimedia.org/api/rest_v1/metrics/pageviews/top/en.wikipedia/all-access/"
                         f"{y:%Y/%m/%d}", headers=UA, timeout=30)
        arts = r.json()["items"][0]["articles"]
        skip = re.compile(r"^(Main_Page|Special:|Wikipedia:|Portal:|File:|Help:|Talk:|Category:)|-$|^Deaths_in")
        out["wikipedia_most_read_yesterday"] = [f"{a['article'].replace('_', ' ')} ({a['views']:,})"
                                                for a in arts if not skip.search(a["article"])][:30]
    except Exception as e:  # noqa: BLE001
        log(f"Wikipedia top articles unavailable: {str(e)[:80]}")
    try:
        r = requests.get("https://www.reddit.com/r/todayilearned/top.json?t=week&limit=30", headers=UA, timeout=30)
        out["reddit_todayilearned_top_week"] = [f"{c['data']['title'][:140]} ({c['data']['score']:,} upvotes)"
                                                for c in r.json()["data"]["children"]]
    except Exception as e:  # noqa: BLE001
        log(f"Reddit TIL unavailable: {str(e)[:80]}")
    log("Free trend signals: " + ", ".join(f"{k} {len(v)}" for k, v in out.items()))
    return out


def _groq_search(prompt: str) -> dict:
    """Groq's compound models search the web themselves (free key, separate from Gemini's quota)."""
    import os
    key = os.environ.get("GROQ_API_KEY", "").strip()
    if not key:
        raise RuntimeError("no Groq key")
    r = None
    for model in ("groq/compound", "groq/compound-mini", "compound-beta", "compound-beta-mini"):
        r = requests.post("https://api.groq.com/openai/v1/chat/completions", timeout=180,
                          headers={"Authorization": f"Bearer {key}"},
                          json={"model": model, "messages": [{"role": "user", "content": prompt + "\nReply with JSON only."}]})
        if r.status_code == 200:
            return llm._parse(r.json()["choices"][0]["message"].get("content") or "")
    raise RuntimeError(f"Groq search HTTP {r.status_code if r is not None else '?'} {r.text[:120] if r is not None else ''}")


OFFLINE = """Live web search is unavailable today, so research {platform} from this REAL data instead (gathered
today), plus what you know about which formats work on {platform}:
{signals}
{platform_extra}
Find the topics in this data that fit a faceless channel about {niche} and would work on {platform} as
true, family-friendly stories or explanations (no tragedies, politics, real private people, gossip, or
health/money/legal advice). Return the same JSON as below.
{schema}"""


def _platform(cfg: dict, platform: str, signals: dict, yt: list[dict]) -> dict:
    prompt = PLATFORM.format(platform=platform, date=dt.date.today().isoformat(), niche=cfg["channel"]["niche"])
    for how, fn in (("Google Search (Gemini)", lambda: llm.ask_json(prompt, cfg, temperature=0.4, search=True)),
                    ("web search (Groq)", lambda: _groq_search(prompt)),
                    ("today's real trend data", lambda: llm.ask_json(OFFLINE.format(
                        platform=platform, niche=cfg["channel"]["niche"],
                        signals=json.dumps(signals, ensure_ascii=False)[:6000],
                        platform_extra=("Most-viewed Shorts this week in our niche: " + json.dumps(yt[:12], ensure_ascii=False))
                        if "YouTube" in platform and yt else "",
                        schema=prompt[prompt.index("Return JSON only:"):]), cfg, temperature=0.4))):
        try:
            r = fn()
            if isinstance(r, dict) and r.get("topics"):
                r["researched_with"] = how
                log(f"Trends on {platform} ({how}): {[x.get('topic') for x in (r.get('topics') or [])][:8]}")
                return r
        except Exception as e:  # noqa: BLE001
            log(f"Trend research for {platform} with {how} unavailable ({str(e)[:100]})")
    return {}


def daily(cfg: dict, state: State) -> dict:
    """Today's research (cached for the day)."""
    today = dt.date.today().isoformat()
    cached = state.data.get("trends") or {}
    if cached.get("date") == today and cached.get("common"):
        return cached
    if not (cfg.get("trends") or {}).get("enabled", True):
        return {}
    yt = youtube_shorts_data(cfg)
    signals = free_signals()
    research = {"youtube_shorts_top_this_week (real numbers)": yt, "real_signals_today": signals}
    for platform in ("YouTube Shorts", "TikTok", "Instagram Reels"):
        research[platform] = _platform(cfg, platform, signals, yt)
    if not any(research.values()):
        return cached or {}
    avoid = "\n".join(f"- {t}" for t in state.recent_topics()) or "- (none yet)"
    try:
        merged = llm.ask_json(MERGE.format(channel=cfg["channel"].get("name", "our channel"), niche=cfg["channel"]["niche"],
                                           research=json.dumps(research, ensure_ascii=False)[:14000], avoid=avoid),
                              cfg, temperature=0.4)
    except Exception as e:  # noqa: BLE001
        log(f"Cross-platform trend merge failed ({str(e)[:120]})")
        return cached or {}
    common = [c for c in (merged.get("common") or []) if isinstance(c, dict) and c.get("topic")]
    out = {"date": today, "common": common[:6], "formats": merged.get("formats") or [],
           "hook_styles": merged.get("hook_styles") or [], "platform_notes": merged.get("platform_notes") or {},
           "youtube_top": research["youtube_shorts_top_this_week (real numbers)"][:8],
           "tiktok": research.get("TikTok") or {}}
    state.data["trends"] = out
    log("Cross-platform picks: " + "; ".join(
        f"{c['topic']} (YT {c.get('scores', {}).get('youtube')}/TT {c.get('scores', {}).get('tiktok')}/"
        f"IG {c.get('scores', {}).get('instagram')})" for c in out["common"]))
    return out


def brief(t: dict, used: list[str] | None = None) -> str:
    """The research as a short block for the writers."""
    if not t or not t.get("common"):
        return "(no trend research today: pick a strong evergreen topic that fits the channel)"
    used = [u.lower() for u in (used or [])]
    picks = [c for c in t["common"] if not any(c["topic"].lower()[:30] in u or u[:30] in c["topic"].lower() for u in used)]
    lines = ["TODAY'S CROSS-PLATFORM TREND RESEARCH (each platform researched separately, then merged):"]
    for c in picks:
        s = c.get("scores", {})
        lines.append(f'- {c["topic"]} | angle: {c.get("angle", "")} | emotion: {c.get("emotion", "")} | '
                     f'format: {c.get("format", "")} | hook idea: {c.get("hook", "")} | chances YT {s.get("youtube")}, '
                     f'TikTok {s.get("tiktok")}, IG {s.get("instagram")} | hashtags {json.dumps(c.get("hashtags", {}))}')
    if t.get("formats"):
        lines.append("Formats working on all three: " + "; ".join(map(str, t["formats"][:5])))
    if t.get("hook_styles"):
        lines.append("Hook styles working: " + "; ".join(map(str, t["hook_styles"][:5])))
    for k, v in (t.get("platform_notes") or {}).items():
        lines.append(f"{k} note: {v}")
    if t.get("youtube_top"):
        lines.append("Most-viewed Shorts this week in our niche (views/day): " +
                     "; ".join(f'"{x["title"]}" {x["views_per_day"]:,}' for x in t["youtube_top"][:6]))
    lines.append("Choose the topic with the best chances on ALL platforms (highest lowest-score), give it our own "
                 "original angle, and use its hashtags in platform_hashtags. Never copy another video's script.")
    return "\n".join(lines)
