"""A daily TikTok-only video, over a minute long, built around what is trending on TikTok.

Why: TikTok's Creator Rewards Program only pays on original videos of one minute or more, and
TikTok's For You feed rewards topics people are already watching and searching. Each day Gemini
looks up this week's TikTok trends with Google Search, picks the one that fits the channel, and
writes a 65-80 second story with drawn, moving pictures (same pipeline as the standalone videos).
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

from . import hooks, llm, scratch, writers
from .common import State, log

TRENDS = """Use Google Search to find what is trending on TikTok right now (the week of {date}) that
fits a channel about: {niche}.
Look for trending topics, questions people are searching, popular story formats (for example
"things you didn't know about...", storytime, "the real reason...") and the hashtags used with them.
Only topics that can be told as true, family-friendly stories or explanations. Skip news about
tragedies or disasters, politics, real private people, celebrity gossip and any health, money or
legal advice.
Return JSON only:
{{"topics": [{{"topic": "...", "why_trending": "...", "hashtags": ["...", "..."]}}],
  "formats": ["..."]}}
Give 6 to 10 topics."""

SCRIPT = """You write ONE TikTok-only video for a faceless channel called {channel}.
Niche: {niche}
Audience: {audience}
Language: {language}
What is trending this week (TikTok searched on its own, plus the cross-platform research):
{trends}

{viral}
{lessons}
Topics ALREADY covered (do NOT repeat or closely rephrase any of them):
{avoid}

Pick the trending topic or format that best fits the channel and give it the channel's angle: a true,
surprising story or explanation. If none fits, pick an evergreen topic people search on TikTok.
Length: 185 to 220 spoken words in 15 to 21 short sentences (68 to 85 seconds; it MUST run over one
minute). Structure that holds viewers for a full minute:
- Sentence 1: the hook, under 10 words, in the first 2 seconds (a bold claim, "you", or a question;
  never "Did you know", "Here's", "Today").
{hooks}
- Sentence 2: a promise of what they'll know by the end.
- Three escalating beats; each ends by opening a small loop ("but that's not the weird part").
- One reversal around the middle that changes how the story looks.
- The payoff in the last 15 seconds, then a final question that invites comments.
- One original insight in your own words (a connection, or why it matters today).
- Only well-established facts; never invent numbers, studies, dates, names, motives or quotes. If a
  famous story is a legend or disputed, say so ("the story goes...").
- No health, medical, financial, legal or political advice; no gore or shock for its own sake.
- Spoken style, talking to the viewer as "you". No emojis, hashtags or stage directions.
For EVERY sentence give "shots" (the AI-drawn pictures shown while it is spoken): 1 shot for under 8
words, 2 for longer. Each shot shows exactly what its words say, literally, as one striking picture:
"words" (the exact words it covers, in order), "scene" (subject, action, setting, lighting, mood),
"camera" (extreme close-up, close-up, medium, wide, extreme wide, low angle, top-down, macro),
"fx" (from: dust, storm, stars, flicker, alarm, smoke, sparks; [] if none). Vary cameras and settings.
Never show writing: no calendars, clocks with numbers, signs, letters, documents, newspapers, books with pages, labelled maps, charts or screens with words or numbers (picture models draw them as gibberish); show the idea with objects, faces, actions and places instead.
No text, numbers, logos, brands or real famous people's faces in any picture.
Also give every sentence "visual": a 1-3 word stock-footage query for the same literal subject.

Return JSON only:
{{"topic": "short label", "trend": "the trend this answers",
  "hook_text": "on-screen hook, max 6 words",
  "sentences": [{{"text": "...", "shots": [{{"words": "...", "scene": "...", "camera": "close-up", "fx": []}}], "visual": "..."}}],
  "title": "max 60 characters, the main searchable keyword first",
  "caption": "1-2 lines phrased like what people search on TikTok, plus a question for the comments",
  "hashtags": ["4 tags"],
  "platform_hashtags": {{"tiktok": ["4 or 5 tags people search on TikTok for this, including the trending one and a community tag like learnontiktok, sciencetok or historytok"],
                         "youtube": ["2 tags people search on YouTube for this topic"],
                         "instagram": ["5 specific tags for Instagram Reels on this topic, no #fyp or #viral"],
                         "facebook": ["2 broad topic tags"]}}}}"""

CHECK = """You are a meticulous fact-checker and editor for a TikTok facts channel. Check this script.
1. Be skeptical. Check every factual claim (names, dates, numbers, places, who did what, why). It must
   be accurate and well established; details from a different story, wrong numbers or dates, invented
   events, motives or quotes are errors. Any claim you cannot confirm must be removed. A famous story
   that is a legend or disputed must be framed that way ("the story goes...").
2. No health, financial, legal or political advice; no gore or shock content.
3. It must be 180 to 225 spoken words (over one minute), keep its hook, loops, reversal and payoff.
If all is fine: verdict "ok". If it has fixable problems: verdict "fix" and return the corrected script
(same JSON keys and format). If the core story is wrong: verdict "reject".
Return JSON only: {{"verdict": "ok" | "fix" | "reject", "errors": ["..."], "script": null or SCRIPT}}
Script:
{script}"""


def _words(idea: dict) -> int:
    return sum(len(str(s.get("text", "")).split()) for s in idea.get("sentences", []))


def _cfg(cfg: dict) -> dict:
    t = cfg.get("tiktok", {})
    voice = dict(cfg["voice"])
    if voice.get("gemini"):        # one-minute videos: natural speed, so they don't come out under a minute
        voice["gemini"] = dict(voice["gemini"], speed=float(t.get("voice_speed", 1.0)))
    return dict(cfg, voice=voice,
                scratch=dict(cfg.get("scratch", {}), max_pictures=int(t.get("max_pictures", 22))))


def _finish(short: dict) -> dict:
    short["kind"] = "tiktok"
    # 22 Dec 2026: posted everywhere, not only on TikTok (the owner's request)
    short["recipe"]["kind"] = "tiktok"
    return short


def trends(cfg: dict) -> dict:
    try:
        t = llm.ask_json(TRENDS.format(date=dt.date.today().isoformat(), niche=cfg["channel"]["niche"]), cfg,
                         temperature=0.4, search=True)
        log(f"TikTok trends: {[x.get('topic') for x in (t.get('topics') or [])][:10]}")
        return t
    except Exception as e:  # noqa: BLE001
        log(f"Trend search unavailable ({e}); writing from evergreen TikTok topics")
        return {}


def write(cfg: dict, state: State) -> dict:
    ch = cfg["channel"]
    from . import trends as cross
    research = cross.daily(cfg, state)                # shared research (cached for the day)
    tr = research.get("tiktok") or trends(cfg)         # TikTok's own findings; search again if missing
    trend_text = ("TikTok on its own: " + json.dumps(tr, ensure_ascii=False)[:3500] + "\n\n" +
                  cross.brief(research, state.recent_topics()))
    avoid = "\n".join(f"- {t}" for t in state.recent_topics()) or "- (none yet)"
    prompt = SCRIPT.format(
        channel=ch.get("name", "our channel"), niche=ch["niche"], audience=ch["audience"],
        language=ch["language"], trends=trend_text, avoid=avoid, hooks=hooks.prompt_list() + "\n" + hooks.HOOK_CHOICE,
        viral=hooks.VIRAL_RULES, lessons=writers.lessons(cfg))
    from . import topicq
    queued = topicq.next("tiktok", state)        # approved ideas first (ideas/queue.yaml)
    prompt += topicq.brief(queued)
    topicq.mark(queued, state)
    rejected = ""
    for round_ in range(3):                       # a rejected script is written again with the checker's notes
        idea: dict = {}
        for _ in range(2):
            idea = writers.best_of(prompt + rejected, cfg, lambda d: _words(d) >= 175 and bool(d.get("sentences")), label="TikTok")
            if _words(idea) >= 175 and idea.get("sentences"):
                break
            log(f"TikTok script too short ({_words(idea)} words); writing again")
        idea.pop("_improve", None)
        idea.pop("_hooks_rejected", None)
        try:
            fc = llm.ask_json(CHECK.format(script=json.dumps(idea, ensure_ascii=False)), cfg, temperature=0.1,
                              task="check")
        except Exception as e:  # noqa: BLE001
            log(f"TikTok fact-check unavailable ({e})")
            break
        verdict = str(fc.get("verdict", "")).lower()
        log(f"TikTok fact-check: {verdict} {fc.get('errors') or ''}")
        if verdict != "reject":
            if verdict == "fix" and (fc.get("script") or {}).get("sentences") and _words(fc["script"]) >= 175:
                for k, v in idea.items():
                    fc["script"].setdefault(k, v)
                idea = fc["script"]
            break
        rejected = ("\n\nYOUR LAST SCRIPT WAS REJECTED BY THE FACT-CHECKER. Write a new one. Keep the topic only if the true "
                    "version is just as surprising; otherwise choose a different, well-documented one. Never fill a gap with an "
                    "invented event, name, number or ending. What was wrong with \"" + str(idea.get("topic", ""))[:120] + "\": "
                    + json.dumps(fc.get("errors") or [], ensure_ascii=False)[:1800])
    else:
        raise RuntimeError("TikTok script failed the fact-check three times")
    if _words(idea) < 170:
        raise RuntimeError(f"TikTok script too short ({_words(idea)} words)")
    return idea


def make(cfg: dict, state: State, workdir: Path) -> dict:
    pl = (state.data.get("planned") or {}).pop("tiktok", None)
    idea = pl["idea"] if pl and pl.get("idea") else write(cfg, state)
    if pl:
        log("Using the planned TikTok script")
    state.add_topic(idea.get("topic", idea.get("title", "")))
    log(f"TikTok video: {idea.get('title')} (trend: {idea.get('trend', '-')}, {_words(idea)} words)")
    try:
        short = scratch.build(idea, None, _cfg(cfg), workdir, suffix="-tiktok")
    except scratch.PicturesUnavailable as e:
        e.recipe["kind"] = "tiktok"
        raise
    return _finish(short)


def remake(short: dict, problems: list[str], cfg: dict, workdir: Path, attempt: int) -> dict:
    r = short["recipe"]
    idea = r["idea"]
    if scratch.script_problem(problems):
        idea = scratch.fix_script(idea, problems, cfg, keep=", over one minute long", length="185-220")
    bad = scratch._rejected(idea, short)
    if bad:          # new pictures for exactly the shots the check rejected
        idea = scratch.fix_shots(idea, problems, cfg, bad)
    new = scratch.build(idea, None, _cfg(cfg), workdir, suffix=f"-tiktok-r{attempt}",
                        seed_shift=int(r.get("seed_shift", 0)) + 1000 * attempt)
    return _finish(new)
