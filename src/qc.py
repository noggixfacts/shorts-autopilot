"""Quality gate run on every finished video before it is posted.

1. Technical checks with ffmpeg: length, audio present, no long silence, no black or
   frozen stretches.
2. An AI reviewer (Gemini, free tier) looks at five frames plus the title and caption and
   scores the hook, how well the pictures match the topic, and whether the claims are sound.

A video that fails is still sent to Buffer, but as a draft for Hamid to check instead of
going live. If the AI reviewer is unavailable, only the technical checks decide.
"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

from . import llm
from .common import duration, log

JUDGE = """You are the strict final editor of the short-video channel "{channel}".
Decide if this vertical short is good enough to post publicly right now.
Kind: {kind}
Title: {title}
Caption: {caption}{cast}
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
Return JSON only:
{{"frames": [{{"caption": "...", "shows": "...", "match": true}}],
  "hook": 0, "visual_match": 0, "polish": 0, "accuracy": 0,
  "verdict": "post" or "hold",
  "problems": ["short reason", "..."]}}"""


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


def _frames(path: Path, total: float, n: int = 5) -> list[bytes]:
    out = []
    times = [0.6] + [total * k / (n - 1) for k in range(1, n - 1)] + [max(total - 1.0, 0.0)]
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


def check(short: dict, cfg: dict) -> tuple[bool, list[str]]:
    q = cfg.get("quality", {})
    path = Path(short["path"])
    problems: list[str] = []

    total = duration(path)
    lo, hi = q.get("min_seconds", 15), q.get("max_seconds", 60)
    if short.get("kind") == "tiktok":       # TikTok-only videos must run over a minute (Creator Rewards)
        t = cfg.get("tiktok", {})
        lo, hi = t.get("min_seconds", 62), t.get("max_seconds", 110)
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
    vis = _ffmpeg_log(path, vf="blackdetect=d=1.2:pix_th=0.10,freezedetect=n=0.001:d=4")
    if "black_start" in vis:
        problems.append("black screen for over a second")
    if "freeze_start" in vis:
        problems.append("frozen picture for over 4 seconds")

    if q.get("ai_review", True):
        try:
            frames = _frames(path, total, 8)
            if frames:
                j = llm.ask_json(JUDGE.format(channel=cfg["channel"].get("name", ""), kind=short.get("kind", ""),
                                              title=short.get("title", ""), caption=short.get("caption", ""),
                                              cast=_cast(short, cfg), n=len(frames)),
                                 cfg, temperature=0.2, images=frames)
                if isinstance(j, list):    # some models wrap the answer in a list
                    j = next((x for x in j if isinstance(x, dict) and "hook" in x),
                             j[0] if j and isinstance(j[0], dict) else {})
                scores = {k: int(j.get(k, 0) or 0) for k in ("hook", "visual_match", "polish", "accuracy")}
                fr = [f for f in (j.get("frames") or []) if isinstance(f, dict) and "match" in f]
                if len(fr) >= max(3, len(frames) - 2):
                    # the frame-by-frame check decides: a nice-looking video with unrelated pictures fails
                    share = sum(1 for f in fr if f.get("match") in (True, "true", "yes")) / len(fr)
                    scores["visual_match"] = min(scores["visual_match"], round(share * 10))
                    bad = [f"'{f.get('caption', '')}' shows {f.get('shows', '')}" for f in fr
                           if f.get("match") not in (True, "true", "yes")][:2]
                    if bad and share < 0.75:
                        j.setdefault("problems", []).insert(0, "pictures don't match: " + "; ".join(bad))
                need = int(q.get("min_score", 6))
                low = [f"{k} {v}/10" for k, v in scores.items() if v < need]
                log(f"AI review: {scores} verdict={j.get('verdict')} problems={j.get('problems')}")
                if low or str(j.get("verdict", "")).lower() == "hold":
                    reasons = "; ".join(str(p) for p in (j.get("problems") or [])[:3])
                    problems.append("AI review: " + ", ".join(low or ["verdict hold"])
                                    + (f" ({reasons})" if reasons else ""))
        except Exception as e:      # never block posting just because the reviewer is unavailable
            log(f"AI review skipped: {e}")

    ok = not problems
    log(f"Quality check {'passed' if ok else 'FAILED'}: {short.get('title', '')}"
        + ("" if ok else f" -> {problems}"))
    return ok, problems
