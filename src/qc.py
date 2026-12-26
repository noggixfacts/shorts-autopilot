"""Quality gate run on every finished video before it is posted.

1. Technical checks with ffmpeg: length, audio present, no long silence, no black or
   frozen stretches.
2. An AI reviewer (Gemini, free tier) looks at five frames plus the title and caption and
   scores the hook, how well the pictures match the topic, and whether the claims are sound.

A video that fails is still sent to Buffer, but as a draft for the owner to check instead of
going live. If the AI reviewer is unavailable, only the technical checks decide.
"""
from __future__ import annotations

import datetime as dt
import re
import subprocess
from pathlib import Path

from . import laptop, llm
from .common import duration, log

HARD_FLAG = re.compile(r"(?i)cartoon|mascot|logo|brand|copyright|trademark|famous|recogni[sz]able|existing character|"
                       r"melt|merg|fus(ed|ing)|wrong (head|face)|two bodies|deform|mutilat|black frame|blank frame|"
                       r"\bblank\b|gore|gory|blood|scary|horror|crowd|group of (people|men|women|figures)")

JUDGE = """You are the strict final editor of the short-video channel "{channel}".
Decide if this vertical short is good enough to post publicly right now.
Kind: {kind}
Title: {title}
Caption: {caption}{cast}
Today is {today}.{facts}
The {n} images are frames spread evenly from the start to the end of the video.
Series episodes and "Part 1" videos deliberately end on an unresolved cliffhanger with a "FOLLOW FOR
PART ..." end card: that is the intended format, not a problem.

First, for EVERY frame in order, write down the caption words visible on it, what the picture
actually shows, and whether the picture clearly shows what those words (or the video's topic at
that moment) describe. Be strict: a generic or unrelated scene (random people, traffic, a phone, a
sunset, a cartoon that doesn't fit, stray text or logos) is NOT a match, even if it looks nice.

Score each from 1 to 10:
- hook: would the first frame (on-screen hook text and picture) stop someone scrolling?
- visual_match: does EACH picture show what the caption words on screen are describing at that moment
  (the event, object or action, not a generic pose)? Several frames with the same composition or
  background, or pictures that ignore what is being said, score 5 or lower.
- polish: readable captions, nothing broken, looks professional.
- accuracy: are the claims you can see sound and not misleading (health claims especially)?
Then list in "red_flags" every one of these you see in any frame (each means the video must not be posted):
a recognisable existing cartoon, film, game or brand character or mascot; a logo or brand name; extra
people or a crowd that the words don't call for; two characters melted into one, or a body with the
wrong head or face; the same main character twice in one picture; garbled letters or fake words drawn in
the picture (the burned-in captions don't count); a black or blank frame; anything gory or scary for kids.
Return JSON only:
{{"frames": [{{"caption": "...", "shows": "...", "match": true}}],
  "red_flags": ["frame 3: ...", "..."],
  "hook": 0, "visual_match": 0, "polish": 0, "accuracy": 0,
  "verdict": "post" or "hold",
  "problems": ["short reason", "..."]}}"""


def _facts(short: dict) -> str:
    f = str(((short.get("recipe") or {}).get("idea") or {}).get("facts") or "")
    return (f" The script was checked by hand against these sources, so judge accuracy against them, not against what you "
            f"remember: {f}") if f else ""


def _ffmpeg_log(path: Path, vf: str = "", af: str = "") -> str:
    cmd = ["ffmpeg", "-hide_banner", "-nostats", "-i", str(path)]
    if vf:
        cmd += ["-vf", vf]
    if af:
        cmd += ["-af", af]
    cmd += ["-f", "null", "-"]
    return subprocess.run(cmd, capture_output=True, text=True).stderr


def _has_audio(path: Path) -> bool:
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries",
                          "stream=codec_name", "-of", "csv=p=0", str(path)], capture_output=True, text=True)
    return bool(out.stdout.strip())


def _frame_times(total: float, n: int) -> list[float]:
    return [0.6] + [total * k / (n - 1) for k in range(1, n - 1)] + [max(total - 1.0, 0.0)]


def _frames(path: Path, times: list[float]) -> list[bytes]:
    out = []
    for t in times:
        r = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{t:.2f}", "-i", str(path), "-frames:v", "1",
                            "-vf", "scale=432:-2", "-q:v", "4", "-f", "image2", "-c:v", "mjpeg", "pipe:1"],
                           capture_output=True)
        if r.returncode == 0 and r.stdout:
            out.append(r.stdout)
    return out


def _cast(short: dict, cfg: dict) -> str:
    """For story episodes, tell the reviewer who the recurring characters are, so a different
    named character (e.g. the commander in a flashback) is not mistaken for the heroine changing,
    while a real change in one character's look is still caught."""
    if short.get("kind") != "story":
        return ""
    try:
        from .story import _bible
        b = _bible(cfg)
        cast = "\n".join(f"- {k}: {' '.join(str(v).split())}" for k, v in b.get("characters", {}).items())
        return ("\nThis is an illustrated series episode. Its recurring cast (each may appear; judge "
                "consistency per character against these descriptions, and treat unknown extra people "
                "or a character whose look changes as a problem):\n" + cast)
    except Exception:
        return ""


def _spoken_script(short: dict) -> str:
    """The words the narrator should have said, from the video's recipe."""
    r = short.get("recipe") or {}
    src = r.get("idea") if short.get("kind") in ("scratch", "tiktok") else r.get("ep")
    src = src or r.get("idea") or r.get("ep") or {}
    return " ".join(str(x.get("text", "")) for x in (src.get("sentences") or []) if isinstance(x, dict))


def _speech_problems(path: Path, script: str, cfg: dict) -> list[str]:
    """Listen to the finished video: words added or missing (e.g. a delivery cue read out loud),
    speech that is too fast, or speech that speeds up towards the end."""
    import difflib
    q = cfg.get("quality", {})
    if not script.strip() or not q.get("speech_check", True):
        return []
    from . import clip
    _, heard = clip.transcribe(path, cfg)
    if not heard:
        return ["no speech heard in the voice track"]
    norm = lambda w: re.sub(r"[^a-z0-9]", "", str(w).lower())  # noqa: E731
    a = [norm(w) for w in script.split() if norm(w)]
    b = [norm(w["word"]) for w in heard if norm(w["word"])]
    hb = [w for w in heard if norm(w["word"])]
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    missing = extra = 0
    extra_runs: list[str] = []
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == "equal":
            continue
        has_num = any(any(ch.isdigit() for ch in t) for t in a[i1:i2] + b[j1:j2])
        if has_num:                    # "1518" vs "fifteen eighteen": not a real difference
            continue
        if op in ("delete", "replace"):
            missing += i2 - i1
        if op in ("insert", "replace") and (j2 - j1) - (i2 - i1 if op == "replace" else 0) >= 1:
            n = (j2 - j1) - (i2 - i1 if op == "replace" else 0)
            extra += n
            if n >= 2 or op == "insert":
                extra_runs.append(" ".join(b[j1:j2])[:40])
    problems = []
    if missing > max(3, 0.12 * len(a)):
        problems.append(f"voice skipped {missing} of the script's {len(a)} words")
    if extra > max(2, 0.06 * len(a)) or len(extra_runs) >= 2:
        problems.append("voice says words that aren't in the script (" + "; ".join(extra_runs[:3]) + ")")
    # speed: words per second while talking, overall and in the last quarter vs the rest
    t0, t1 = float(hb[0]["start"]), float(hb[-1]["end"])
    span = max(t1 - t0, 1.0)
    wps = len(hb) / span
    k = int(len(hb) * 0.75)                       # last quarter of the WORDS vs the rest
    first, last = hb[:k], hb[k:]
    w_first = len(first) / max(float(first[-1]["end"]) - float(first[0]["start"]), 0.5) if first else wps
    w_last = len(last) / max(float(last[-1]["end"]) - float(last[0]["start"]), 0.5) if last else wps
    fast = float(q.get("max_words_per_second", 3.4))
    if wps > fast:
        problems.append(f"voice too fast ({wps:.1f} words/s, max {fast})")
    if len(last) >= 6 and w_last > float(q.get("max_end_speedup", 1.25)) * w_first:
        problems.append(f"voice speeds up at the end ({w_first:.1f} -> {w_last:.1f} words/s)")
    log(f"Speech check: {wps:.1f} words/s (end {w_last:.1f}), {missing} missing, {extra} extra words")
    return problems


def check(short: dict, cfg: dict) -> tuple[bool, list[str]]:
    q = cfg.get("quality", {})
    path = Path(short["path"])
    problems: list[str] = []

    total = duration(path)
    lo, hi = q.get("min_seconds", 15), q.get("max_seconds", 60)
    if short.get("kind") == "tiktok":       # TikTok-only videos must run over a minute (Creator Rewards)
        t = cfg.get("tiktok", {})
        lo, hi = t.get("min_seconds", 62), t.get("max_seconds", 110)
    elif short.get("kind") == "story":      # series episodes run a little longer (Shorts and Reels allow 3 min)
        hi = q.get("story_max_seconds", 80)
    if not lo <= total <= hi:
        problems.append(f"length {total:.0f}s (needs {lo}-{hi}s)")
    if not _has_audio(path):
        problems.append("no audio")
    else:
        sil = _ffmpeg_log(path, af="silencedetect=n=-40dB:d=0.7")
        gaps = [float(x) for x in re.findall(r"silence_duration: ([0-9.]+)", sil)]
        starts = [float(x) for x in re.findall(r"silence_start: ([0-9.]+)", sil)]
        mid = [g for g, st in zip(gaps, starts) if 0.5 < st < total - 1.5]
        if mid:
            problems.append(f"voice drops out ({len(mid)} pause(s) up to {max(mid):.1f}s)")
        try:
            problems += _speech_problems(path, _spoken_script(short), cfg)
        except Exception as e:  # noqa: BLE001  (never block posting because the listener failed)
            log(f"Speech check skipped: {e}")
    vis = _ffmpeg_log(path, vf="blackdetect=d=1.2:pix_th=0.10,crop=iw:ih*0.45:0:ih*0.08,freezedetect=n=0.001:d=2.5")
    if "black_start" in vis:
        problems.append("black screen for over a second")
    if "freeze_start" in vis:
        problems.append("frozen picture for over 2.5 seconds")

    if q.get("ai_review", True):
        try:
            times = _frame_times(total, 12 if total <= 60 else 20)     # a minute-long video has ~36 shots
            frames = _frames(path, times)
            fr, j = [], {}
            for ask in range(2 if frames else 0):
                try:
                    ans = llm.ask_json(JUDGE.format(channel=cfg["channel"].get("name", ""), kind=short.get("kind", ""),
                                                  title=short.get("title", ""), caption=short.get("caption", ""),
                                                  cast=_cast(short, cfg), n=len(frames),
                                                  today=dt.date.today().isoformat(), facts=_facts(short)),
                                     cfg, temperature=0.2, images=frames)
                except Exception as e:  # noqa: BLE001
                    if not j:
                        raise
                    log(f"Second AI review failed ({str(e)[:120]}); using the first answer")
                    break
                j = ans
                if isinstance(j, list):    # some models wrap the answer in a list
                    j = next((x for x in j if isinstance(x, dict) and "hook" in x),
                             j[0] if j and isinstance(j[0], dict) else {})
                fr = [f for f in (j.get("frames") or []) if isinstance(f, dict) and "match" in f]
                if len(fr) >= max(3, len(frames) - 2):
                    break
                log("AI review came back without its frame-by-frame check" + ("; asking again" if not ask else ""))
            if frames:
                if len(fr) < max(3, len(frames) - 2) and short.get("had_red_flags"):
                    # 16 Dec 2026: a repaired TikTok full of stray people passed on a bare "6, 6, 6, 6"
                    problems.append("AI review: earlier red flags not re-checked frame by frame (visual_match)")
                scores = {k: int(j.get(k, 0) or 0) for k in ("hook", "visual_match", "polish", "accuracy")}
                if len(fr) >= max(3, len(frames) - 2):
                    # the frame-by-frame check decides: a nice-looking video with unrelated pictures fails
                    share = sum(1 for f in fr if f.get("match") in (True, "true", "yes")) / len(fr)
                    scores["visual_match"] = min(scores["visual_match"], round(share * 10))
                    bad = [f"'{f.get('caption', '')}' shows {f.get('shows', '')}" for f in fr
                           if f.get("match") not in (True, "true", "yes")][:2]
                    if bad and share < 0.75:
                        j.setdefault("problems", []).insert(0, "pictures don't match: " + "; ".join(bad))
                flags = [str(x) for x in (j.get("red_flags") or []) if str(x).strip()]
                # Hard flags always block (known characters/brands, melted or deformed bodies, black frames,
                # gore, crowds). Minor ones (a garbled word on a sign, one stray person, a small look change)
                # are redrawn when a repair happens anyway but never block on their own: blocking on them
                # held nearly every video for two days and the channel stopped posting.
                hard = [f for f in flags if HARD_FLAG.search(f)]
                soft = [f for f in flags if f not in hard]
                if soft:
                    log("AI review minor flags (not blocking): " + "; ".join(soft[:3]))
                if hard:    # never posted: the remake rewrites those scenes (fresh pictures and clips)
                    problems.append("AI review red flag (visual_match): " + "; ".join(hard[:3]))
                    short["had_red_flags"] = True
                # which shots were behind the bad frames: a remake draws those again instead of reusing their clips
                nums = {int(x) for f in flags for m in re.findall(r"(?i)\bframes?\s*(\d+(?:(?:\s*,\s*|\s*-\s*|\s+)(?:and\s+|&\s*)?\d+)*)", f)
                        for x in re.findall(r"\d+", m)}
                if len(fr) == len(frames) == len(times):
                    nums |= {i + 1 for i, f in enumerate(fr) if f.get("match") not in (True, "true", "yes")}
                if len(frames) == len(times):
                    short["bad_scenes"] = laptop.scenes_at(path, [times[k - 1] for k in sorted(nums) if 1 <= k <= len(times)])
                need = int(q.get("min_score", 6))
                story_slack = {"visual_match": 1} if short.get("kind") == "story" else {}   # mood shots, not literal
                low = [f"{k} {v}/10" for k, v in scores.items() if v < need - story_slack.get(k, 0)]
                log(f"AI review: {scores} verdict={j.get('verdict')} problems={j.get('problems')}")
                if low or (hard and str(j.get("verdict", "")).lower() == "hold"):
                    reasons = "; ".join(str(p) for p in (j.get("problems") or [])[:3])
                    problems.append("AI review: " + ", ".join(low or ["verdict hold"])
                                    + (f" ({reasons})" if reasons else ""))
        except Exception as e:      # never block posting just because the reviewer is unavailable
            log(f"AI review skipped: {e}")
            if short.get("had_red_flags"):      # but a video that already failed on its pictures is not waved through
                problems.append("AI review: earlier red flags could not be re-checked (visual_match)")

    ok = not problems
    log(f"Quality check {'passed' if ok else 'FAILED'}: {short.get('title', '')}"
        + ("" if ok else f" -> {problems}"))
    return ok, problems
