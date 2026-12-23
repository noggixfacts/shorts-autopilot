"""Proven opening-line formulas for facts shorts.

Adapted for a facts / story channel from the hook library in jakeschincariol/youtube-agent-skill
(MIT licence, see third_party/youtube-agent-skill-LICENSE). Their shapes and failure notes, our examples.
"""

FORMULAS = [
    ("The Statistic", "a number nobody knew, stated flat, then what it means",
     "Your body replaces about 1% of its red blood cells every single day."),
    ("The Impossible Claim", "something that sounds untrue, then prove it",
     "There is a lake in Tanzania that turns animals to stone."),
    ("The Superlative", "the single strangest/deadliest/oldest of its kind, named",
     "This is the loneliest whale on Earth, and nobody has ever seen it."),
    ("The Question", "the exact question the viewer has wondered about",
     "Why do you never remember the moment you fall asleep?"),
    ("The Mistake", "a common belief the viewer can check in one second is wrong",
     "Goldfish don't have a three-second memory. They can remember for months."),
    ("Contrarian Flip", "state what everyone believes, then reject it, with proof right after",
     "Everyone thinks Napoleon was short. He was taller than most Frenchmen."),
    ("The Reveal", "promise one specific thing will be shown, then show it early",
     "This is the only photo ever taken of a live giant squid in the deep sea."),
    ("The Warning", "a real cost the viewer is about to pay (use rarely)",
     "Never wake a sleepwalker the way the movies do it."),
    ("The Insider", "how a system really works, from the inside",
     "Airlines quietly overbook every flight, and there's a formula for it."),
    ("Before and After", "two states, one sharp cut between them",
     "In 1900 this was a fishing village. Fifty years later it was Dubai."),
    ("The Origin", "where something everyone knows actually came from",
     "The 'OK' sign started as a joke about a spelling mistake."),
]

FAILS = ("Rules: confirm the title in the first sentence; one idea only; specific beats big (a number, "
         "a name or a date instead of an adjective); never open with who we are or ask for a follow first; "
         "a statistic must be real and well established.")


def prompt_list() -> str:
    lines = [f'  - {n}: {s}. e.g. "{e}"' for n, s, e in FORMULAS]
    return "Build sentence 1 on ONE of these proven hook formulas (vary them between videos):\n" + \
        "\n".join(lines) + "\n  " + FAILS


# What decides reach on Shorts / TikTok / Reels, distilled from research (Berger & Milkman 2012 on
# high-arousal emotion and sharing; Loewenstein's information-gap theory of curiosity) and the
# platforms' ranking signals (viewed-vs-swiped-away, watch time / completion, rewatches, shares, saves).
VIRAL_RULES = """WHAT MAKES THIS GO VIRAL (follow all of it):
- The first 2 seconds decide whether people swipe away: open on the most surprising concrete detail,
  never on context or set-up. The on-screen hook_text and sentence 1 must make a promise the video keeps.
- Open a curiosity gap in sentence 1 and keep it open until near the end, then close it with a real,
  specific, satisfying payoff (never bait: the answer must be worth the wait).
- Make the viewer FEEL a high-arousal emotion: awe and wonder first, then surprise, tension or mild
  unease. Avoid flat, sad or lecture-like tones: low-arousal emotion is rarely shared.
- Escalate: every sentence must raise the stakes or add a new twist; cut anything the viewer could predict.
- Concrete beats vague: numbers, names, places, dates and vivid images instead of adjectives.
- Give one line people want to SEND to a friend (social currency: "you won't believe this..." worthy)
  and one detail worth SAVING or re-watching.
- End so the last line loops back into the first or leaves one question that begs a comment, so viewers
  rewatch or reply; never end on a summary.
- Talk to one person ("you"), short spoken sentences, no filler, no greeting, no "like and subscribe".
- RETENTION (they must watch to the very last second): never let a sentence feel like an ending until the
  real end. Stack open loops: each answer opens a new, bigger question ("...but that wasn't the strangest
  part."). Put the most surprising image or reveal in the final 3 seconds, not the middle. No wind-down,
  no recap, no moral at the end. Every 2-3 seconds something new must happen on screen.
- Make it about the viewer: within the first 5 seconds tie the topic to something they do, see or feel in
  their own day, this season or this week ("every time you charge your phone...", "that cold-morning fog
  on your window..."), so the fact feels personal, not like a textbook.
- LAYERED HOOK: the first picture, the on-screen hook_text and the spoken sentence 1 hit at the same moment and
  sell the SAME promise from three angles (picture = the most striking frame, already mid-action; text = the
  claim in a few words; voice = the full line). Most people watch on mute: the hook must work with no sound.
- PROMISE KEPT: write down to yourself what sentence 1 promises; the payoff must deliver exactly that, and the
  best item or biggest reveal comes last. A hook the video doesn't pay off makes people swipe and kills reach.
- SEARCH: say the plain words people would type to find this topic (e.g. "why we yawn") out loud in sentence
  1 or 2, and use the same words in the title and caption (spoken + on screen + caption).
- WHAT WORKED HERE (Dec 2026, this channel's own numbers): a real event happening THIS WEEK that viewers can go and
  see or feel for themselves, one exact number or year, and a last act about the viewer. When such an event exists,
  prefer it. What flopped: lecture topics, anything that only makes sense after another video, invented stories.
- NOW: if it's timely, say the day out loud and give one plain instruction (where to look, when).
- FRESH ANGLE: platforms now hold back look-alike content. Bring one angle a viewer has NOT seen in other
  videos on this topic, and don't reuse the opening shape of the channel's recent videos.
- ONE call to action at most, about 2 seconds, tied to a reason (follow for part two / send this to someone
  who...). Never "like and subscribe".
- VOICE (brand/brand-profile.md): amazed, never hyped; confident, never smug or preachy; a friend telling you
  something incredible, never a textbook or a news anchor; suspense from real stakes, never cheap shock.
- Plain human words. Never use: delve, unleash, unlock, journey, testament, tapestry, realm, game-changer,
  "in today's world", "let's dive in", "buckle up", "mind-blowing", "it's not X, it's Y" constructions or
  stacks of three adjectives."""

# Hook mechanisms (from the hook-writer skill, social-media-skills by Frank Heijdenrijk, MIT): generate across
# several, score, keep one. Truth and pull are pass/fail.
HOOK_CHOICE = """HOOK SELECTION: before settling sentence 1, privately write 5 different candidate first sentences, each on a
different mechanism (curiosity gap, contrarian flip, specific number, stakes, in-the-middle-of-the-action,
question, mistake people make). Score each 0-2 on: gap (a stranger needs the next line), specificity (a real
number, name or detail), truth (the video pays it off), fit (under 10 words, lands in 2 seconds), pull (read
cold, you must keep watching). Truth or pull of 0 disqualifies a candidate. Use the winner as sentence 1 and
put the 4 others in "_hooks_rejected" (they are dropped before filming)."""

JUDGE = """You are the head of a viral short-video writers' room. Several writers drafted the same video.
Score each draft from 1 to 10 on: stop_power (would the first 2 seconds stop a scroll?), curiosity
(an open question that holds until a real payoff), retention (would people watch to the very last
second, or does any line feel like an ending too early?), emotion (awe / surprise / tension felt, not told),
escalation (each line adds something), payoff (surprising, concrete, satisfying), shareability (a line
people would send to a friend), loop (ending that invites a rewatch or a comment), promise_kept (the
payoff delivers exactly what sentence 1 promised; bait scores 1-3), novelty (an angle viewers haven't
already seen in a hundred other videos on this topic) and accuracy (no doubtful or made-up claims;
anything doubtful scores 1-3 here).
{lessons}
Pick the draft most likely to be watched to the end and shared. Accuracy below 6 or promise_kept below 5
disqualifies a draft.

Drafts:
{drafts}

Return JSON: {{"scores": [{{"draft": 1, "stop_power": 0, "curiosity": 0, "emotion": 0, "escalation": 0,
"payoff": 0, "shareability": 0, "loop": 0, "retention": 0, "promise_kept": 0, "novelty": 0, "accuracy": 0}}],
"winner": <draft number>,
"why": "<one sentence>", "improve": ["<up to 3 specific fixes for the winner>"]}}"""

ANGLES = [
    "Angle: a wonder-and-awe reveal that builds to one jaw-dropping payoff.",
    "Angle: a mystery told like a thriller, with a twist halfway through.",
    "Angle: a myth-buster that flips what the viewer believes in the first line.",
    "Angle: a ticking-clock story with real stakes and a surprising outcome.",
]


# Openers that read as filler: the viewer has learned nothing in the first 2 seconds, so they swipe.
# (TikTok numbers on this channel: ~5 s average watch on a 44 s video = the opener is losing people.)
_WEAK_OPENERS = (
    r"(do|did|have) you (ever )?(know|wonder|heard|think|thought|realise|realize)",
    r"ever (wonder|wondered|thought|heard)", r"what if i told you", r"you won'?t believe",
    r"here'?s", r"here is", r"today", r"in this video", r"let'?s", r"imagine", r"so,? ", r"ok(ay)?,? ",
    r"hey", r"welcome", r"what'?s (really )?inside", r"is it true", r"fun fact", r"have you seen",
)


def weak_opener(text: str) -> str:
    """Why sentence 1 is a weak hook ('' when it is fine): a generic filler opening or too long."""
    import re
    t = str(text or "").strip().lower().lstrip("\"'“‘")
    for pat in _WEAK_OPENERS:
        m = re.match(pat, t)
        if m:
            return f'it opens with the generic "{text.strip()[:m.end()].strip(" ,")}"'
    if len(t.split()) > 12:
        return f"it is {len(t.split())} words long (keep it under 10)"
    return ""


def first_sentences(d: dict) -> list | None:
    """The draft's opening sentence list (a single video or Part 1 of a two-parter)."""
    if isinstance(d.get("sentences"), list) and d["sentences"]:
        return d["sentences"]
    p1 = d.get("part1")
    if isinstance(p1, dict) and isinstance(p1.get("sentences"), list) and p1["sentences"]:
        return p1["sentences"]
    return None


def opening_problem(d: dict) -> str:
    s = first_sentences(d) or []
    if not s:
        return ""
    first = s[0].get("text", "") if isinstance(s[0], dict) else str(s[0])
    return weak_opener(first)


SHARPEN = """This short video's first sentence is a weak hook: {problem}. The first 2 seconds decide
whether viewers swipe away. Rewrite ONLY sentence 1 so it opens on the single most surprising concrete
detail of the video (a number, a name, an image or a claim that sounds impossible), under 10 words,
true, and leading naturally into sentence 2. Never start with "Do you know", "Did you know", "Have
you ever", "Here's", "Today", "Imagine" or a greeting.
{formulas}
Sentence 2 (keep it working): {second}
Whole script, for context: {script}
Current sentence 1, in its exact JSON format: {first}
Return JSON only: the new sentence 1 in the same format (same keys; if it has "shots", their "words"
must cover the new sentence in order, each shot's "scene" literally showing its words), plus
"hook_text": max 6 punchy on-screen words matching the new opener. Example shape:
{{"sentence": {{...}}, "hook_text": "..."}}"""


def sharpen_opening(d: dict, cfg: dict) -> dict:
    """If sentence 1 is filler, rewrite just that sentence (and the on-screen hook). Never raises."""
    problem = opening_problem(d)
    if not problem:
        return d
    import json
    from . import llm
    from .common import log
    sents = first_sentences(d)
    try:
        first = sents[0] if isinstance(sents[0], dict) else {"text": str(sents[0])}
        second = (sents[1].get("text", "") if isinstance(sents[1], dict) else str(sents[1])) if len(sents) > 1 else ""
        script = " ".join(s.get("text", "") if isinstance(s, dict) else str(s) for s in sents)
        j = llm.ask_json(SHARPEN.format(problem=problem, formulas=prompt_list(), second=second, script=script[:1500],
                                        first=json.dumps(first, ensure_ascii=False)), cfg, temperature=0.7)
        new = (j or {}).get("sentence") if isinstance(j, dict) else None
        text = str((new or {}).get("text", "")).strip() if isinstance(new, dict) else ""
        if not text or weak_opener(text):
            log(f"Hook guard: rewrite unusable ({text[:80]!r}); keeping the original opener")
            return d
        if "shots" in first:
            shots = new.get("shots")
            if not (isinstance(shots, list) and shots and all(isinstance(s, dict) and s.get("words") and s.get("scene")
                                                               for s in shots)):
                shots = [dict((first.get("shots") or [{}])[0], words=text)]
            new["shots"] = shots
        for k, v in first.items():                 # keep any key the rewrite left out (visual, etc.)
            new.setdefault(k, v)
        new["text"] = text
        log(f"Hook guard: sentence 1 was weak ({problem}); now: {text}")
        sents[0] = new if isinstance(sents[0], dict) else text
        ht = str(j.get("hook_text", "")).strip()
        if ht and len(ht.split()) <= 7:
            target = d if first_sentences({"sentences": d.get("sentences")}) else d.get("part1")
            if isinstance(target, dict):
                target["hook_text"] = ht
    except Exception as e:  # noqa: BLE001
        log(f"Hook guard skipped ({str(e)[:120]})")
    return d


# The on-screen hook text is what people scrolling with the sound off read in the first second.
# Channel numbers (Dec 2026): standalone shorts keep viewers only 5-9 s of ~40 s, and hook texts like
# "EARTH COLLIDING WITH COMET DEBRIS" or "CHOCOLATE'S SECRET MICROSCOPIC WORLD" just restate the topic.
# A label gives no reason to stay; a claim, number, contradiction or question does.
_HOOK_PULL = (r"\?|\d|n't\b|\b(not|never|no|nobody|nothing|none|only|first|last|why|how|who|what|when|where|"
              r"you|your|stop|wrong|lie|lied|myth|actually|really|truth|real|impossible|illegal|banned|deadly|"
              r"deadliest|biggest|fastest|oldest|strangest|largest|smallest|loudest|hottest|coldest|"
              r"million|millions|billion|billions|thousand|thousands|hundred|hundreds|every|zero|half|twice)\b")
_HOOK_LABEL = (r"\b(explained|science of|physics of|history of|story of|facts?|mystery|overview|world|"
               r"phenomenon|secrets? of)\b|'s secret\b")
_STOP = {"the", "a", "an", "of", "in", "on", "at", "to", "and", "or", "for", "with", "vs", "is", "are",
         "was", "its", "it", "this", "that", "part", "1", "2", "one", "two", "s", "by", "from", "as"}


def _content_words(text: str) -> list[str]:
    import re
    words = re.findall(r"[a-z0-9]+(?:'[a-z]+)?", str(text or "").lower())
    out = []
    for w in words:
        w = re.sub(r"'s$", "", w)
        if w and w not in _STOP:
            out.append(w)
    return out


def weak_hook_text(ht: str, d: dict) -> str:
    """Why the on-screen hook text is weak ('' when it is fine): missing, too long, or a topic label."""
    import re
    ht = str(ht or "").strip()
    words = ht.split()
    if not words:
        return "it is missing"
    if len(words) > 7:
        return f"it is {len(words)} words long (max 6)"
    if re.search(_HOOK_PULL, re.sub(r"\b(1[0-9]|20)[0-9]{2}\b", "", ht), re.I):   # a bare year is still a label
        return ""
    ref = set(_content_words(f"{d.get('topic', '')} {d.get('title', '')} {d.get('trend', '')}"))
    content = _content_words(ht)
    stems = {w[:5] for w in ref}
    overlap = sum(1 for w in content if w in ref or w[:5] in stems) / max(len(content), 1)
    if overlap >= 0.5 or re.search(_HOOK_LABEL, ht, re.I):
        return "it only restates the topic like a label, with no claim, number, contradiction or question"
    return ""


HOOK_TEXT = """Write the on-screen hook text for a short facts video: the big words shown in the first
second, read by people scrolling with the sound OFF. They decide in one second whether to stay.
The current hook text, "{ht}", is weak: {problem}.
Write a new one: at most 6 words, true to the script, built on its single most surprising concrete
detail: a number, a contradiction of what people believe, an impossible-sounding claim, or the exact
question the video answers. It must not repeat the title, must not give away the final payoff, and
has no hashtags, emojis or quotation marks. Good shapes: "Sharks don't hunt with smell",
"70,000 meteors fell in one hour", "Anchors don't actually hold ships", "Why did my commander leave me?"
Title: {title}
Script: {script}
Return JSON only: {{"hook_text": "..."}}"""


def fix_hook_text(d: dict, cfg: dict) -> dict:
    """Rewrite a label-like on-screen hook text once per script (remakes keep the checked one).
    Never raises; keeps the original whenever the rewrite is unusable."""
    if not isinstance(d, dict) or d.get("hook_checked"):
        return d
    d["hook_checked"] = True
    from .common import log
    ht = str(d.get("hook_text", "")).strip()
    problem = weak_hook_text(ht, d)
    if not problem:
        return d
    try:
        from . import llm
        sents = d.get("sentences") or []
        script = " ".join(s.get("text", "") if isinstance(s, dict) else str(s) for s in sents)
        j = llm.ask_json(HOOK_TEXT.format(ht=ht, problem=problem, title=d.get("title", ""), script=script[:1500]),
                         cfg, temperature=0.7)
        new = str((j or {}).get("hook_text", "") if isinstance(j, dict) else "").strip().strip("\"'“”‘’ ")
        if new and len(new.split()) <= 7 and not weak_hook_text(new, d):
            log(f"Hook text: {ht!r} was weak ({problem}); now {new!r}")
            d["hook_text"] = new
        else:
            log(f"Hook text: rewrite unusable ({new[:60]!r}); keeping {ht!r}")
    except Exception as e:  # noqa: BLE001
        log(f"Hook text check skipped ({str(e)[:120]})")
    return d
