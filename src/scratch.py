"""Makes a short from scratch: AI script -> AI voice -> pictures -> captions.

Pictures: AI-drawn shots (Cloudflare's free allowance) animated by motion.py (depth parallax,
punch-in cuts, small effects), the same technique as the Mars series. If too few pictures can be
drawn (e.g. the daily allowance is used up), the video uses stock footage instead."""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

from . import hooks, music, trends, writers, captions, llm, motion, render, stock, tts, laptop, topicq
from .common import State, duration, log, slug

STRUCTURES = [
    "Story hook + reveal: tease an odd fact, build up, reveal the payoff near the end",
    "Countdown: 3 quick items, save the most surprising one for last",
    "Rapid-fire: 5 quick related facts, one per sentence",
    "Myth vs truth: state a common belief, then flip it with the real fact",
    "POV: put the viewer inside the situation ('You are...')",
    "Question: open with a 'why' question and answer it with a twist",
    # the three shapes breaking out on tiny channels in Dec 2026 (vidIQ, 22 Dec):
    "What if: one impossible change to the real world ('What if the Moon vanished tonight?'), then what would really "
    "happen, step by step, each step bigger than the last",
    "The -est: the single coldest / loneliest / roundest / oldest thing ever found, named late, with the real number",
    "Scale: put something huge or tiny next to an everyday object, then zoom until the viewer loses their footing",
]

PROMPT = """You write viral short-form video scripts for a faceless channel called {channel}.
Niche: {niche}
Audience: {audience}
Language of the script: {language}
Content pillars to rotate through: {pillars}
Use this structure for this video: {structure}
{series}
Topics ALREADY covered (do NOT repeat or closely rephrase any of them):
{avoid}

{trends}

{viral}
{lessons}

Write ONE new, original short. Rules:
- Sentence 1 is the hook, spoken in the first 2 seconds: under 10 words, no greeting or filler.
  Start with the payoff, a bold claim, "you", or a question. Never start with "Did you know",
  "Here's", "In this video", "Today" or "Have you ever".
{hooks}
- 70 to 100 words in total (25 to 40 seconds), 6 to 10 short punchy sentences, spoken style,
  talking to the viewer as "you".
- Keep a curiosity gap open until near the end, then deliver a surprising, concrete payoff.
  Open a second, smaller loop about a third of the way in ("but that's not the strangest part")
  so viewers stay past the middle; close every loop you open.
- Only well-established, verifiable facts. Never invent statistics, studies, dates or quotes;
  if unsure of a number, leave it out.
- Add ONE original insight in your own words, not just a list of facts: a surprising connection,
  a vivid comparison, or why it matters to the viewer today. This is what makes the channel
  original rather than mass-produced.
- Never give personal health, medical, financial, investment, legal or political advice; explain
  how things work and what happened. No gore, no shock for its own sake, no people or animals in
  exaggerated distress, no fake disasters or made-up quotes from real people.
- Include one natural shareable moment ("send this to someone who..." or a relatable line).
- The last sentence loops back into the first sentence so the video replays seamlessly,
  or ends on a question that invites comments.
- No emojis, hashtags or stage directions inside the script.
- For EVERY sentence give "shots": the AI-drawn pictures shown while it is spoken. Use 1 shot for
  a sentence under 6 words, 2 shots for 6 to 12 words, 3 for longer (a new picture about every
  2 seconds). Each shot shows EXACTLY what the words say at that moment, literally (the object,
  animal, body part, event or place named), as one striking picture. Give each shot:
  "words": the exact words it covers (a sentence's shots together cover the whole sentence),
  "scene": one concrete picture for an illustrator (subject, action, setting, lighting, mood),
  "camera": one of extreme close-up, close-up, medium, wide, extreme wide, low angle, top-down, macro,
  "fx": moving effects that fit, from: dust, storm, stars, flicker, alarm, smoke, sparks ([] if none).
  Vary camera and setting from shot to shot. No text, numbers, logos, brands or real famous people
  in any picture; family-friendly, no gore.
  Abstract ideas (pressure, heat, time, energy, numbers, feelings) get ONE clear concrete visual
  metaphor a child would instantly link to the words (e.g. "heat dome" = a giant glass dome trapping
  shimmering heat over a city). When the words say "you", show the idea itself, never a random face: what
  "you" do as a first-person view (your hands, what you see), and what "you" are or have as a
  single faceless figure seen from behind (never two figures overlapping) acting out the words. Show people only when the words are
  about specific people, and never more people than the words call for. Every character and creature
  is an original design, never an existing cartoon, film, game or brand character or mascot. The
  last shot shows the topic itself (never a random mascot or creature).
  Never show writing: no calendars, clocks with numbers, signs, letters, documents, newspapers, books with pages, labelled maps, charts or screens with words or numbers (picture models draw them as gibberish);
  show the idea with objects, faces, actions and places instead.
- ALSO for every sentence give "visual" (a backup if pictures can't be drawn): a 1-3 word English stock-footage search query for
  something a camera can film (e.g. "brain scan", "night city traffic", "octopus").
  It must show the literal subject of that sentence ("stomach" for digestion, "clock ticking"
  for time). For abstract ideas pick one concrete, filmable object tied to the topic, never a
  generic scene like "city", "people" or "street". The first sentence's visual must be the most
  striking, directly on-topic shot. No people's names, brands or logos. Vary the visuals.

Return JSON only:
{{"topic": "short label of the topic",
  "hook_text": "on-screen hook, max 6 words, a bold claim or question",
  "sentences": [{{"text": "...", "shots": [{{"words": "...", "scene": "...", "camera": "close-up", "fx": []}}], "visual": "..."}}],
  "title": "max 60 characters, starts with the main searchable keyword, no hashtags",
  "caption": "1-2 lines phrased like the question people would search, plus a reason to share",
  "hashtags": ["3 to 5 specific topic hashtags without #, never fyp, viral or foryou"],
  "platform_hashtags": {{"tiktok": ["4 tags people actually search on TikTok for this topic, including one TikTok community tag such as sciencetok, psychologytok, historytok or learnontiktok"],
                         "youtube": ["2 specific topic tags people search on YouTube"],
                         "instagram": ["4 specific niche tags used on Instagram Reels for this topic"]}}}}"""


TWO_PART = """You write viral two-part short-form video scripts for a faceless channel called {channel}.
Niche: {niche}
Audience: {audience}
Language of the script: {language}
Content pillars to rotate through: {pillars}
Topics ALREADY covered (do NOT repeat or closely rephrase any of them):
{avoid}

{trends}

{viral}
{lessons}

Pick ONE real story or question (if one of today's cross-platform trend topics is a real story that fits, prefer it) with a genuinely surprising, satisfying answer that people will want
to come back for: a real mystery that was solved, an incredible true survival or rescue story, a
strange historical event, a science puzzle, a "how is this possible" fact. Choose something widely
documented that you know in detail (encyclopedia level). Every detail must be true for THIS story:
never mix in details from a different story, never invent names, numbers, dates, places or quotes,
and if you are not sure of a detail, leave it out.
Split it into two videos posted a day apart.
PART 1 (75 to 95 words, 7 to 10 sentences): sentence 1 is a scroll-stopping hook under 10 words (no "Did you know").
  Build the tension fast, add one twist halfway, and stop ONE beat before the answer on a short,
  punchy cliffhanger sentence. The last sentence is exactly "Follow for part two." Do NOT reveal the answer.
PART 2 (70 to 100 words): opens like a storyteller picking the story back up, in ONE flowing
  thought that both reminds viewers where Part 1 stopped and pulls them into the answer, e.g. "In 1518,
  a whole city couldn't stop dancing, and the doctors' cure made it worse." Never open with a bare
  question or a label like "Yesterday:" or "Last time:", and never jump between unrelated beats; every
  sentence leads naturally into the next. Then the reveal, explained clearly, with
  one more surprising detail, ending on a line that makes people comment or share.
Both parts: talk to the viewer as "you", spoken style, short sentences, no emojis or stage directions.
Part 2 adds one original insight in your own words (a connection or why it matters today). Never
give health, financial, legal or political advice; no gore or shock for its own sake.
For EVERY sentence give "shots": the AI-drawn pictures shown while it is spoken (1 shot for under 6
words, 2 for 6 to 12, 3 for longer). Each shot shows exactly what the words say, literally, as one
striking picture: "words" (the exact words it covers, in order), "scene" (subject, action, setting,
lighting, mood), "camera" (extreme close-up, close-up, medium, wide, extreme wide, low angle,
top-down, macro), "fx" (from: dust, storm, stars, flicker, alarm, smoke, sparks; [] if none).
Never show writing: no calendars, clocks with numbers, signs, letters, documents, newspapers, books with pages, labelled maps, charts or screens with words or numbers (picture models draw them as gibberish); show the idea with objects, faces, actions and places instead.
Vary cameras and settings. No text, numbers, logos, brands or real famous people's faces in any
picture; family-friendly, no gore. Also give every sentence "visual": a 1-3 word stock-footage
search query for the same literal subject (a backup).

Return JSON only:
{{"topic": "short label of the story",
  "series_name": "2 to 4 word name for this two-parter",
  "part1": SCRIPT, "part2": SCRIPT}}
where each SCRIPT is:
{{"hook_text": "on-screen hook, max 6 words",
  "sentences": [{{"text": "...", "shots": [{{"words": "...", "scene": "...", "camera": "close-up", "fx": []}}], "visual": "..."}}],
  "title": "max 50 characters, the most intriguing question or claim, no hashtags",
  "caption": "1 line teasing the story, then a question viewers will want to answer in the comments",
  "hashtags": ["3 to 5 specific topic hashtags without #, never fyp, viral or foryou"],
  "platform_hashtags": {{"tiktok": ["4 tags people search on TikTok for this topic incl. one community tag like storytime, sciencetok or historytok"],
                         "youtube": ["2 specific topic tags people search on YouTube"],
                         "instagram": ["4 specific niche tags used on Instagram Reels"]}}}}"""


REVIEW = """You are a strict editor for a viral facts channel. Improve this draft short so it
performs better, then return it.
Check and fix:
1. Hook (sentence 1): under 10 words; a bold claim, a "you" statement or a question that would
   make someone stop scrolling. If it is weak, rewrite it.
2. Cut filler and repeated ideas; every sentence must add something new. Keep 70 to 100 words.
3. Accuracy: remove or soften anything not well established. No invented numbers, studies,
   dates or quotes.
4. Each shot "scene" must literally show what its words say (a concrete subject and action, never
   a generic scene), with varied cameras; shot "words" must cover the sentence in order. Each
   "visual" must be a concrete, filmable 1-3 word stock-footage query for the same subject.
5. Monetization safety: remove any personal health/medical, financial/investment, legal or political
   advice (keep it as explanation or history), gore, shock for its own sake, or claims about real
   people that aren't well documented. Keep the original insight line.
6. Keep the shareable line, the loop/question ending and any series wording. If the draft ends with
   "Follow for part two." it is Part 1 of a two-parter: keep its cliffhanger and that line, and never
   reveal the answer.
7. hook_text: max 6 punchy words. title: max 60 characters, main keyword first.
8. If the draft has "_improve" notes from the writers' room judge, apply them (without breaking 1-7),
   and leave the "_improve" key out of your answer.
9. """ + hooks.HOOK_CHOICE + """
   Keep a strong existing sentence 1 if it wins; if a candidate beats it, rewrite sentence 1 (and its shots)
   and make sure the rest of the script still pays off the new promise.
Return JSON only, with the same keys and format as the draft (plus "_hooks_rejected").
Draft:
{draft}"""


def _pick_series(cfg: dict, state: State) -> tuple[str, dict | None]:
    """Every Nth video is the next episode of a rotating recurring series."""
    sc = cfg.get("series") or {}
    lst = sc.get("list") or []
    every = max(int(sc.get("every", 2)), 1)
    n = len(state.data["topics"])
    if not lst or n % every:
        return "This is a standalone video, not part of a series.", None
    counts = state.data.setdefault("series", {})
    s = lst[(n // every) % len(lst)]
    part = int(counts.get(s["name"], 0)) + 1
    line = (f'This video is Part {part} of our recurring series "{s["name"]}": {s["brief"]}. '
            f'Make it a complete episode on a NEW subject for this series. The final sentence may be '
            f'"Follow for part {part + 1}." instead of a loop.')
    return line, {"name": s["name"], "part": part, "structure": s.get("structure")}


def _review(idea: dict, cfg: dict, length: str = "70-100") -> dict:
    """Second pass: an editor prompt tightens the hook, wording, accuracy and visuals."""
    try:
        better = llm.ask_json(REVIEW.format(draft=json.dumps(idea, ensure_ascii=False)), cfg)
        better.pop("_improve", None)
        rejected = better.pop("_hooks_rejected", None)
        if rejected:
            log(f"Hook candidates passed over: {[str(h)[:60] for h in rejected][:4]}")
        sents = [s for s in better.get("sentences", []) if str(s.get("text", "")).strip()]
        words = sum(len(str(s["text"]).split()) for s in sents)
        lo, hi = (int(x) for x in length.split("-"))
        if len(sents) >= 4 and lo - 20 <= words <= hi + 30 and better.get("title"):
            better["topic"] = idea.get("topic", better.get("topic", ""))
            log(f"Editor pass applied ({words} words). Hook: {sents[0]['text']}")
            return better
        log("Editor pass result rejected; keeping first draft")
        idea.pop("_improve", None)
    except Exception as e:  # never lose a video because the editor pass failed
        log(f"Editor pass skipped: {e}")
        idea.pop("_improve", None)
    return idea


def _sentence_spans(sentences: list[str], words: list[dict], total: float) -> list[tuple[float, float]]:
    """Map each sentence to a time span using the TTS word timings."""
    counts = [max(len(s.split()), 1) for s in sentences]
    scale = len(words) / sum(counts)
    spans, idx = [], 0.0
    for i, c in enumerate(counts):
        a = int(round(idx))
        idx += c * scale
        b = min(int(round(idx)) - 1, len(words) - 1)
        start = 0.0 if i == 0 else spans[-1][1]
        end = total if i == len(counts) - 1 else max(words[max(b, a)]["end"], start + 0.8)
        spans.append((start, end))
    return spans


def _two_part(cfg: dict, state: State, workdir: Path) -> dict | None:
    """Part 2 of yesterday's two-parter, or the Part 1 of a new one (2 of every 3 standalone days by
    default: Part 1, Part 2, then a single video). A cliffhanger with the answer the next day is the
    strongest reason to follow."""
    sc = cfg.get("scratch", {})
    cycle = int(sc.get("two_part_cycle", 3))
    pend = state.data.get("part2_pending")
    if pend:
        held = any(((h.get("recipe") or {}).get("ep") or {}).get("name") == pend["ep"]["name"]
                   for h in state.data.get("held", []))
        if held:            # Part 1 is still waiting to pass the quality check: keep Part 2 back
            log("Part 2 waits: its Part 1 is still held for rework")
            raise SkipToday("Part 1 is being remade this run instead of a new video")
        state.data.pop("part2_pending", None)
        log(f"Two-parter: making Part 2 of {pend['ep']['name']}")
        return build(pend["idea"], pend["ep"], cfg, workdir)
    if not cycle or int(state.data.get("standalone_count", 0)) % cycle != 0:
        return None
    raw = _checked_two_part(cfg, state)
    if not raw:
        log("No accurate two-part script today; making a single video")
        return None
    p1, p2 = raw["part1"], raw["part2"]
    name = str(raw.get("series_name") or raw["topic"])[:40]
    for p in (p1, p2):
        p["topic"] = raw["topic"]
    p1, p2 = _review(p1, cfg), _review(p2, cfg)
    log(f"Two-parter: {name} (Part 1 today, Part 2 next standalone run)")
    state.data["part2_pending"] = {"idea": p2, "ep": {"name": name, "part": 2, "of": 2}}
    state.add_topic(raw["topic"])
    short = build(p1, {"name": name, "part": 1, "of": 2}, cfg, workdir)
    if short.get("music"):           # Part 2 keeps Part 1's music so the two feel like one story
        state.data["part2_pending"]["ep"]["music"] = short["music"]
    return short


FACTCHECK = """You are a meticulous fact-checker for a facts channel. Check this two-part video script.
List every factual claim (names, dates, places, numbers, events, cause and effect) and check each
against well-established knowledge. Be skeptical. Today is {today}. Events of this month found by today's live web research
are real even if you haven't heard of them, so don't reject a story for that alone: {live}
 Errors include: details from a different story mixed
in, wrong dates or numbers, invented events, motives or quotes, legends told as certain fact, and
exaggerations presented as fact. Any claim you cannot confirm must be removed or framed as uncertain.
- If everything is accurate: verdict "ok".
- If there are a few fixable errors: verdict "fix", and return both parts corrected (same JSON format
  and keys, Part 1 still ending on its cliffhanger and "Follow for part two.", 75 to 100 words each).
- If the core story is wrong or you cannot confirm it: verdict "reject".
Return JSON only: {{"verdict": "ok" | "fix" | "reject", "errors": ["..."], "part1": null or SCRIPT, "part2": null or SCRIPT}}
Script:
{script}"""


def _words(p: dict) -> int:
    return sum(len(str(x.get("text", "") if isinstance(x, dict) else x).split()) for x in p.get("sentences", []))


def _checked_two_part(cfg: dict, state: State, queued: dict | None = None) -> dict | None:
    """Write a two-parter and have it fact-checked; one retry with a different story."""
    avoid_extra: list[str] = []
    for attempt in range(2):
        raw = two_part_script(cfg, state, avoid_extra, queued if attempt == 0 else None)
        p1, p2 = raw.get("part1") or {}, raw.get("part2") or {}
        if not (p1.get("sentences") and p2.get("sentences") and raw.get("topic")):
            continue
        try:
            live = "; ".join(str(c.get("topic", "")) for c in (trends.daily(cfg, state) or {}).get("common", [])[:8]) or "(none today)"
            fc = llm.ask_json(FACTCHECK.format(today=dt.date.today().isoformat(), live=live, script=json.dumps({"part1": p1, "part2": p2}, ensure_ascii=False)),
                              cfg, temperature=0.1, task="check")
        except Exception as e:  # noqa: BLE001
            log(f"Fact-check unavailable ({e}); not making a two-parter today")
            return None
        verdict = str(fc.get("verdict", "")).lower()
        log(f"Fact-check of '{raw['topic']}': {verdict} {fc.get('errors') or ''}")
        def _usable(x) -> bool:      # some models return a part as a string or its sentences as strings
            return isinstance(x, dict) and isinstance(x.get("sentences"), list) and bool(x["sentences"]) \
                and all(isinstance(t, dict) and t.get("text") for t in x["sentences"])
        if verdict == "fix" and _usable(fc.get("part1")) and _usable(fc.get("part2")):
            for k, v in p1.items():
                fc["part1"].setdefault(k, v)
            for k, v in p2.items():
                fc["part2"].setdefault(k, v)
            raw["part1"], raw["part2"] = fc["part1"], fc["part2"]
            verdict = "ok"
        elif verdict == "fix":
            log("Fact-check fixes came back unusable; trying a different story")
            verdict = "unusable"
        if verdict == "ok" and _words(raw["part1"]) >= 55 and _words(raw["part2"]) >= 55:
            return raw
        avoid_extra.append(str(raw.get("topic")))
    return None


def two_part_script(cfg: dict, state: State, avoid_extra: list[str] | None = None,
                    queued: dict | None = None) -> dict:
    ch = cfg["channel"]
    avoid = list(state.recent_topics()) + list(avoid_extra or [])
    prompt = TWO_PART.format(
        channel=ch.get("name", "our channel"), niche=ch["niche"], audience=ch["audience"],
        language=ch["language"], pillars="; ".join(ch.get("content_pillars", [])),
        avoid="\n".join(f"- {t}" for t in avoid) or "- (none yet)",
        trends=trends.brief(trends.daily(cfg, state), avoid), viral=hooks.VIRAL_RULES, lessons=writers.lessons(cfg))
    prompt += topicq.brief(queued)
    return writers.best_of(prompt, cfg, lambda d: bool((d.get("part1") or {}).get("sentences"))
                           and bool((d.get("part2") or {}).get("sentences")) and bool(d.get("topic")), label="two-part")


def plan_standalone(cfg: dict, state: State) -> dict:
    """Write (not film) the next standalone the way make() would: a two-parter's Part 1 or a single video."""
    # the idea list (ideas/queue.yaml) on alternate days; on the others, today's live research picks a topic
    # people are living or talking about right now
    q = topicq.next("fact", state) if int(state.data.get("standalone_count", 0)) % 2 == 0 else None
    if q and q.get("format") == "two":
        raw = _checked_two_part(cfg, state, q)
        if raw:
            topicq.mark(q, state)
            p1, p2 = raw["part1"], raw["part2"]
            for p in (p1, p2):
                p["topic"] = raw["topic"]
            return {"kind": "two", "idea": _review(p1, cfg), "part2": _review(p2, cfg), "topic": raw["topic"],
                    "name": str(raw.get("series_name") or raw["topic"])[:40]}
    if q and q.get("format") != "two":
        idea, ep = _write_single(cfg, state, q)
        topicq.mark(q, state)
        return {"kind": "single", "idea": idea, "ep": ep}
    cycle = int(cfg.get("scratch", {}).get("two_part_cycle", 3))
    if cycle and int(state.data.get("standalone_count", 0)) % cycle == 0:
        raw = _checked_two_part(cfg, state)
        if raw:
            p1, p2 = raw["part1"], raw["part2"]
            for p in (p1, p2):
                p["topic"] = raw["topic"]
            return {"kind": "two", "idea": _review(p1, cfg), "part2": _review(p2, cfg), "topic": raw["topic"],
                    "name": str(raw.get("series_name") or raw["topic"])[:40]}
    idea, ep = _write_single(cfg, state)
    return {"kind": "single", "idea": idea, "ep": ep}


def _use_plan(cfg: dict, state: State, workdir: Path) -> dict | None:
    """Build today's standalone from the script planned ahead (so the laptop's clips match), if any."""
    pl = (state.data.get("planned") or {}).pop("standalone", None)
    if not pl or state.data.get("part2_pending"):
        return None
    log(f"Using the planned standalone script ({pl.get('kind')}): {(pl.get('idea') or {}).get('title', '')}")
    if pl["kind"] == "two":
        name = pl["name"]
        state.data["part2_pending"] = {"idea": pl["part2"], "ep": {"name": name, "part": 2, "of": 2}}
        state.add_topic(pl["topic"])
        short = build(pl["idea"], {"name": name, "part": 1, "of": 2}, cfg, workdir)
        if short.get("music"):
            state.data["part2_pending"]["ep"]["music"] = short["music"]
        return short
    ep = pl.get("ep")
    short = build(pl["idea"], ep, cfg, workdir)
    if ep:
        state.data.setdefault("series", {})[ep["name"]] = ep["part"]
    state.add_topic(pl["idea"]["topic"])
    return short


def make(cfg: dict, state: State, workdir: Path) -> dict:
    two = _two_part(cfg, state, workdir) if state.data.get("part2_pending") else None  # may raise SkipToday
    if not two:
        two = _use_plan(cfg, state, workdir)
    if not two:
        two = _two_part(cfg, state, workdir)
    state.data["standalone_count"] = int(state.data.get("standalone_count", 0)) + 1
    if two:
        return two
    idea, ep = _write_single(cfg, state)
    log(f"Scratch topic: {idea['topic']}")
    short = build(idea, ep, cfg, workdir)
    if ep:
        state.data.setdefault("series", {})[ep["name"]] = ep["part"]
    state.add_topic(idea["topic"])
    return short


def _write_single(cfg: dict, state: State, queued: dict | None = None) -> tuple[dict, dict | None]:
    ch = cfg["channel"]
    structure = STRUCTURES[len(state.data["topics"]) % len(STRUCTURES)]
    series_line, ep = _pick_series(cfg, state)
    if ep and ep.get("structure"):
        structure = ep["structure"]
    prompt = PROMPT.format(
        channel=ch.get("name", "our channel"), structure=structure, series=series_line,
        niche=ch["niche"], audience=ch["audience"], language=ch["language"],
        pillars="; ".join(ch.get("content_pillars", [])),
        avoid="\n".join(f"- {t}" for t in state.recent_topics()) or "- (none yet)",
        hooks=hooks.prompt_list(), trends=trends.brief(trends.daily(cfg, state), state.recent_topics()),
        viral=hooks.VIRAL_RULES, lessons=writers.lessons(cfg))
    prompt += topicq.brief(queued)
    idea = writers.best_of(prompt, cfg, lambda d: len(d.get("sentences") or []) >= 4 and bool(d.get("topic")),
                           label="standalone")
    return _review(idea, cfg), ep


class SkipToday(Exception):
    """No new standalone this run (a held video is being remade in its place)."""


class PicturesUnavailable(Exception):
    """No AI pictures could be drawn (daily allowance used up or service down)."""

    def __init__(self, idea: dict, ep: dict | None, seed_shift: int = 0):
        super().__init__("no AI pictures available; video postponed to the next run")
        self.title = str(idea.get("title", idea.get("topic", "")))
        self.recipe = {"kind": "scratch", "idea": idea, "ep": ep, "used": [], "seed_shift": seed_shift}


def build(idea: dict, ep: dict | None, cfg: dict, workdir: Path, avoid=(), suffix: str = "",
          seed_shift: int = 0) -> dict:
    """Render a finished video from a script. avoid = stock clip ids not to reuse (for remakes);
    seed_shift = draw different pictures (for remakes)."""
    ch = cfg["channel"]
    hooks.fix_hook_text(idea, cfg)        # label-like on-screen hook -> a claim/number/question (once per script)
    sentences = [s["text"].strip() for s in idea["sentences"] if s.get("text", "").strip()]
    visuals =[s.get("visual") or idea.get("topic") or ch["niche"]
               for s in idea["sentences"] if s.get("text", "").strip()]

    name = f"{dt.datetime.utcnow():%Y%m%d-%H%M}-{slug(idea['topic'])}{suffix}"
    job = workdir / name
    job.mkdir(parents=True, exist_ok=True)
    (job / "script.json").write_text(json.dumps(idea, indent=2, ensure_ascii=False), encoding="utf-8")

    voice = job / "voice.mp3"
    words = tts.speak(" ".join(sentences), voice, cfg)
    total = duration(voice) + 0.35

    spans = _sentence_spans(sentences, words, total)
    used: set = set(avoid)
    picked: list[str] = []
    parts: list[Path] | None = None
    sc = cfg.get("scratch", {})
    if sc.get("ai_pictures", True):
        try:
            parts = _ai_parts(idea, spans, cfg, job, seed_shift)
        except Exception as e:  # noqa: BLE001
            log(f"AI pictures failed ({e}); using stock footage")
            parts = None
    ai = parts is not None
    if not ai and not sc.get("stock_fallback", False):
        # stock clips rarely match the words: postpone (the script is kept and redrawn next run)
        raise PicturesUnavailable(idea, ep, seed_shift)
    parts = parts or []
    for i, ((a, b), query) in enumerate(zip(spans, visuals) if not ai else ()):
        seg_len = b - a
        pieces = 2 if seg_len > 3.0 else 1          # new shot every 2-3 seconds
        hits = (stock.search(query, used, n=pieces)
                or stock.search(query.split()[-1], used, n=pieces)
                or stock.search(idea["topic"], used, n=pieces)
                or stock.search("abstract background", used, n=pieces))
        if not hits:
            raise RuntimeError(f"No stock footage found for '{query}'")
        for k in range(pieces):
            vid_id, link = hits[k % len(hits)]
            used.add(vid_id)
            picked.append(vid_id)
            src = job / f"stock_{vid_id}.mp4"
            if not src.exists():
                stock.download(link, src)
            parts.append(render.stock_segment(src, seg_len / pieces, job / f"seg_{i:02d}_{k}.mp4", cfg))

    silent = render.concat(parts, job / "visuals.mp4")
    two = bool(ep and ep.get("of"))
    if two:
        tag = f'{ep["name"]} · PART {ep["part"]}/{ep["of"]}'
        outro = "FOLLOW FOR PART 2" if ep["part"] == 1 else ""
    else:
        tag, outro = (f'{ep["name"]} #{ep["part"]}' if ep else ""), ""
    ass = captions.build_ass(words, job / "captions.ass", cfg, hook=idea.get("hook_text", ""),
                             tag=tag, total=total, outro=outro)
    bed = music.for_video(cfg, "standalone facts video" + (f", part {ep['part']} of a two-part story" if two else ""),
                          idea.get("title", ""), idea["sentences"], total, job / "music.mp3",
                          style=_style(cfg, idea.get("topic", "")),
                          voice=str((cfg["voice"].get("gemini") or {}).get("performance", "")),
                          cliffhanger=bool(two and ep["part"] == 1), seed=seed_shift,
                          mood=(ep or {}).get("music", ""))
    final = render.finish_scratch(silent, voice, ass, job / f"{name}.mp4", cfg, music=bed)

    title, caption = idea["title"], idea.get("caption", "")
    if two:
        title = f'{title} (Part {ep["part"]})'
        caption = (f'{caption}\n' + ("Part 2 with the answer is next, follow so you don't miss it."
                                      if ep["part"] == 1 else "Missed Part 1? It's on our profile.")).strip()
    elif ep:
        title = f'{title} | {ep["name"]} #{ep["part"]}'
        caption = f'{caption}\n{ep["name"]}, part {ep["part"]}. Follow for part {ep["part"] + 1}.'.strip()
    return {
        "kind": "scratch",
        "voice": tts.LAST_VOICE,
        "music": bed.stem.replace("music-", "") if bed else "",
        "path": final,
        "title": title[:95],
        "caption": caption,
        "hashtags": idea.get("hashtags", []),
        "platform_hashtags": idea.get("platform_hashtags") or {},
        "credit": "",
        "topic": idea["topic"],
        "ai_images": ai,
        "recipe": {"kind": "scratch", "idea": idea, "ep": ep, "used": sorted(set(picked) | set(avoid)),
                   "seed_shift": seed_shift},
    }


def _style(cfg: dict, topic: str) -> str:
    sc = cfg.get("scratch", {})
    styles = sc.get("art_styles") or []
    if styles:                         # one look per video, rotated by topic
        return styles[sum(map(ord, topic or "")) % len(styles)]
    return sc.get("art_style") or (
        "Cinematic 3D animated film still, dramatic lighting, vivid colour, high detail, shallow depth of field")


def _picture_prompt(cfg: dict, shot: dict, line: str, style: str = "") -> str:
    style = style or _style(cfg, "")
    cam = f"Camera: {shot['camera']} shot. " if shot.get("camera") else ""
    from .story import clean_scene
    return (f"{style.strip()}. {cam}Scene: {clean_scene(str(shot.get('scene', '')))} "
            "The main subject is exactly what the scene names, in the foreground with a separate background; "
            "add no people, characters, mascots or creatures the scene does not mention. Clearly stylised 3D animation, "
            "never photorealistic, never a photograph. Family-friendly, no gore. "
            "Absolutely no text, letters, numbers, words, logos or watermarks anywhere, including on screens "
            "and signs; every object is plain and unbranded. No real famous people or brands. Every character and creature is an original design, never an existing cartoon, film, game or brand character or mascot.")


def _ai_parts(idea: dict, spans: list[tuple[float, float]], cfg: dict, job: Path, seed_shift: int) -> list[Path] | None:
    """Draw 1-3 pictures per sentence and animate them. None = not enough pictures (use stock)."""
    from . import story
    sents = [s for s in idea["sentences"] if str(s.get("text", "")).strip()]
    plan: list[tuple[float, dict, str]] = []
    for (a, b), s in zip(spans, sents):
        shots = [x for x in (s.get("shots") or []) if isinstance(x, dict) and x.get("scene")][:3]
        if not shots:            # older scripts: one picture from the stock query and the sentence
            shots = [{"scene": f"{s.get('visual', '')}: {s['text']}", "words": s["text"]}]
        counts = [len(str(x.get("words", "")).split()) for x in shots]
        if len(shots) == 1 or 0 in counts:
            counts = [1] * len(shots)
        for shot, c in zip(shots, counts):
            plan.append(((b - a) * c / sum(counts), shot, str(shot.get("words") or s["text"])))
    limit = int(cfg.get("scratch", {}).get("max_pictures", 16))
    have = sum(1 for _, shot, _ in plan if laptop.has_clip(str(shot.get("scene", "")))
               or laptop.has_picture(str(shot.get("scene", ""))))
    if len(plan) - have > limit:                # keeps the daily picture allowance in budget
        plan = _merge(plan, limit)              # (laptop clips and pictures cost nothing, so they don't count)
    laptop.save_timeline(job, plan)
    seed0 = (sum(map(ord, idea.get("topic", ""))) % 5000) * 7 + seed_shift
    images: list[Path | None] = []
    clips: list[Path | None] = []
    for i, (_, shot, line) in enumerate(plan):
        if i >= 3 and not any(images):        # nothing drawn so far: don't waste time
            log("No pictures could be drawn (allowance used up or service down); using stock footage")
            return None
        clip = laptop.clip_for(str(shot.get("scene", "")), job)
        clips.append(clip)
        if clip and laptop.too_still(clip):  # the AI barely moved it: animate its first frame instead
            log(f"Laptop clip {i} is almost still; animating its first frame instead")
            images.append(laptop.first_frame(clip, job / f"scene_{i:02d}.png"))
            clips[-1] = None
            continue
        if clip:                              # an AI video clip made on the laptop: no picture needed
            try:
                images.append(laptop.first_frame(clip, job / f"scene_{i:02d}.png"))
                continue
            except Exception as e:  # noqa: BLE001
                log(f"Laptop clip {i} unreadable ({e}); drawing a picture")
                clips[-1] = None
        lp = laptop.picture_for(str(shot.get("scene", "")), job / f"scene_{i:02d}.png")
        if lp:                                # drawn on the laptop overnight: no cloud allowance used
            images.append(lp)
            continue
        pic = story.make_picture(_picture_prompt(cfg, shot, line, _style(cfg, idea.get("topic", ""))), seed0 + i, cfg, None)
        img = None
        if pic:
            img = job / f"scene_{i:02d}.png"
            img.write_bytes(pic)
        images.append(img)
    drawn = [p for p in images if p]
    if len(drawn) < max(3, (len(plan) * 2) // 3):
        log(f"Only {len(drawn)} of {len(plan)} pictures drawn; using stock footage")
        return None
    fps = cfg["video"]["fps"]
    parts, t0 = [], 0.0
    for i, ((seconds, shot, line), img) in enumerate(zip(plan, images)):
        if img is None:
            img = min(drawn, key=lambda p: abs(int(p.stem[-2:]) - i))
        frames = max(round((t0 + seconds) * fps) - round(t0 * fps), 2)
        t0 += seconds
        seg = job / f"seg_{i:02d}.mp4"
        if i < len(clips) and clips[i]:
            try:
                parts.append(laptop.segment(clips[i], frames, seg, cfg, i, last=(i == len(plan) - 1)))
                continue
            except Exception as e:  # noqa: BLE001
                log(f"Laptop clip {i} failed ({e}); animating its picture instead")
        try:
            parts.append(motion.animate(img, frames, seg, cfg, i, motion.pick_fx(shot, line),
                                        last=(i == len(plan) - 1)))
        except Exception as e:  # noqa: BLE001
            log(f"Moving shot {i} failed ({e}); using a simple zoom")
            parts.append(story.image_segment(img, frames / fps, seg, cfg, i))
    used = sum(1 for c in clips if c)
    if used:
        log(f"Laptop AI video clips used for {used} of {len(plan)} shots")
    log(f"Standalone pictures: {len(drawn)} drawn for {len(plan)} shots, animated")
    return parts


def _merge(plan: list, limit: int) -> list:
    """Too many shots: join neighbouring shots (keeping the first picture) until under the limit."""
    plan = list(plan)
    while len(plan) > limit:
        i = min(range(len(plan) - 1), key=lambda k: plan[k][0] + plan[k + 1][0])
        (s1, shot, line1), (s2, _, line2) = plan[i], plan[i + 1]
        plan[i:i + 2] = [(s1 + s2, shot, f"{line1} {line2}")]
    return plan


FIX = """A short video made from the script below FAILED the final quality check for these reasons:
{problems}
Rewrite the script to fix exactly those problems while keeping the same topic{keep}.
- If the hook was weak: make sentence 1 a sharper bold claim, "you" statement or question (under 10 words)
  and make hook_text a punchier max-6-word on-screen line.
- If accuracy was flagged: remove or soften any claim that is not well established; never overstate health claims.
- If the pictures did not match: make every "visual" (or "scene") a concrete, literal, filmable description of
  exactly what that sentence says.
- If the length was wrong: keep it to {length} words.
Return JSON only, with exactly the same keys and format as the script.
Script:
{script}"""

SCRIPT_ISSUES = ("hook", "accuracy", "length", "silence", "verdict")


def script_problem(problems: list[str]) -> bool:
    return any(w in " ".join(problems).lower() for w in SCRIPT_ISSUES)


def fix_script(script: dict, problems: list[str], cfg: dict, keep: str = "", length: str = "70-100") -> dict:
    """Ask Gemini to repair a script using the quality-check reasons; keep the old one if the fix is unusable."""
    try:
        better = llm.ask_json(FIX.format(problems="\n".join(f"- {p}" for p in problems), keep=keep, length=length,
                                         script=json.dumps(script, ensure_ascii=False)), cfg, temperature=0.6)
        sents = [s for s in better.get("sentences", []) if str(s.get("text", "")).strip()]
        words = sum(len(str(s["text"]).split()) for s in sents)
        lo, hi = (int(x) for x in length.split("-"))
        if len(sents) >= 4 and lo - 20 <= words <= hi + 30 and better.get("title"):
            for k, v in script.items():          # keep fields the fix left out (topic, sol, recap...)
                better.setdefault(k, v)
            log(f"Script repaired ({words} words). Hook: {sents[0]['text']}")
            return better
        log("Script repair unusable; keeping the script")
    except Exception as e:
        log(f"Script repair skipped: {e}")
    return script


FIX_SHOTS = """These shot descriptions failed a check (pictures that didn't match the words, or red flags such as
extra people, a known cartoon character, melted bodies or garbled text):
{problems}
Rewrite ONLY the "scene" of every shot so it literally shows what its "words" say: a concrete subject
doing the action, or for an abstract idea one clear visual metaphor a child would instantly link to the
words. When the words say "you", show the idea itself, never a random face: what "you" do as a
first-person view (your hands, what you see), what "you" are or have as a single faceless
figure seen from behind (never two figures overlapping) acting out the words. Show people only when the words are about specific people. Every character and creature
is an original design, never an existing cartoon, film, game or brand character or mascot. No text,
logos or writing in any scene. Keep "words", "camera" and "fx" unchanged.
Return the same JSON with only the scenes changed.
{script}"""


def fix_shots(script: dict, problems: list[str], cfg: dict, only=()) -> dict:
    """only = scenes the check rejected: the other shots keep their scene (and so their laptop clip)."""
    try:
        better = llm.ask_json(FIX_SHOTS.format(problems="\n".join(f"- {p}" for p in problems),
                                               script=json.dumps({"sentences": script["sentences"]}, ensure_ascii=False)),
                              cfg, temperature=0.5)
        sents = better.get("sentences") or []
        if len(sents) == len(script["sentences"]):
            out = dict(script)
            out["sentences"] = [dict(o, shots=n.get("shots") or o.get("shots")) for o, n in zip(script["sentences"], sents)]
            done = 0
            for o, n in zip(script["sentences"], out["sentences"]) if only else ():
                old, new = o.get("shots") or [], n.get("shots") or []
                if len(old) == len(new) and all(isinstance(x, dict) for x in old + new):
                    n["shots"] = [y if x.get("scene") in only else x for x, y in zip(old, new)]
                    done += sum(1 for x in old if x.get("scene") in only)
                else:
                    n["shots"] = old or new
            log(f"{done} rejected shot scenes rewritten" if only else "Shot scenes rewritten to match the words")
            return out
    except Exception as e:  # noqa: BLE001
        log(f"Shot rewrite skipped: {e}")
    return script


def _rejected(idea: dict, short: dict) -> list[str]:
    """The scenes the check rejected that are still in the script (none = rewrite them all)."""
    now = {str(x.get("scene", "")) for s in idea.get("sentences") or [] for x in (s.get("shots") or []) if isinstance(x, dict)}
    return [x for x in short.get("bad_scenes") or [] if x in now]


def remake(short: dict, problems: list[str], cfg: dict, workdir: Path, attempt: int) -> dict:
    """Refurbish a video that failed the quality check: fix the script if needed and use fresh footage."""
    r = short["recipe"]
    idea = r["idea"]
    if script_problem(problems):
        idea = fix_script(idea, problems, cfg)
    if any(k in str(p) for p in problems for k in ("don't match", "visual_match", "red flag")):
        idea = fix_shots(idea, problems, cfg, _rejected(idea, short))       # new, literal scenes (also means fresh pictures, not the same clips)
    return build(idea, r.get("ep"), cfg, workdir, avoid=r.get("used", []), suffix=f"-r{attempt}",
                 seed_shift=int(r.get("seed_shift", 0)) + 1000 * attempt)
