"""Builds one finished video: voice -> scene timings -> animated chart scenes -> music, captions, mix."""
from __future__ import annotations

import re
from pathlib import Path

from . import captions, music, render, tts
from .common import FONTS_DIR, duration, log, run


def _norm(w: str) -> str:
    return re.sub(r"[^a-z0-9]", "", w.lower())


def _sentence_starts(sentences: list[str], words: list[dict]) -> list[float]:
    """Start time of each sentence, found by counting the script's words through the timed words."""
    starts, k = [], 0
    timed = [w for w in words if _norm(w["word"])]
    for s in sentences:
        starts.append(timed[min(k, len(timed) - 1)]["start"] if timed else 0.0)
        k += len([x for x in s.split() if _norm(x)])
    starts[0] = 0.0
    return starts


def build(cfg: dict, video: dict, script: dict, facts: dict[str, dict], ctx: dict, job: Path) -> Path:
    job.mkdir(parents=True, exist_ok=True)
    sents = [s["text"] for s in script["sentences"]]
    voice = job / "voice.mp3"
    words = tts.speak(" ".join(sents), voice, cfg)
    total = duration(voice) + 0.8
    starts = _sentence_starts(sents, words) + [total]
    lead = facts[video["lead"]]
    parts = []
    for i, s in enumerate(script["sentences"]):
        sc = s.get("scene") or {}
        f = facts.get(str(sc.get("asset", "")).upper().replace("XAUUSD", "XAU").replace("GOLD", "XAU"), lead)
        kind = sc.get("type", "candles")
        if kind not in ("price", "candles", "levels", "averages", "rsi", "news", "board", "watch"):
            kind = "candles"
        if kind == "board" and len(ctx.get("board", [])) < 2:
            kind = "candles"
        c = dict(ctx)
        if kind == "news":
            try:
                c["headline"] = script["headlines"][int(sc.get("headline", 1)) - 1]
            except (ValueError, IndexError, KeyError):
                kind = "candles"
        secs = max(starts[i + 1] - starts[i], 0.6)
        parts.append(render.render_scene(kind, f, c, secs, job / f"scene_{i:02d}.mp4", cfg["video"]["fps"]))
    lst = job / "scenes.txt"
    lst.write_text("".join(f"file '{p.name}'\n" for p in parts))
    run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(job / "video.mp4")])
    # music bed: mood follows the day's move
    chg = float(lead["change"].rstrip("%"))
    mood = video.get("music_mood") or ("epic" if chg >= 3 else "tension" if chg <= -3 else "mystery")
    bed = music.make(mood, total, job / "music.mp3") if (cfg.get("music") or {}).get("enabled", True) else None
    ass = captions.build_ass(words, job / "captions.ass", cfg, hook=script.get("hook_text", ""), hook_seconds=2.2,
                             total=total)
    out = job / "final.mp4"
    vol = float(cfg["video"].get("music_volume", 0.08))
    inputs = ["-i", str(job / "video.mp4"), "-i", str(voice)] + (["-i", str(bed)] if bed else [])
    mix = (f"[1:a]apad,atrim=0:{total:.2f}[v];[2:a]volume={vol},atrim=0:{total:.2f}[m];[v][m]amix=inputs=2:duration=first:normalize=0[a]"
           if bed else f"[1:a]apad,atrim=0:{total:.2f}[a]")
    sub = f"subtitles={ass}:fontsdir={FONTS_DIR}"
    run(["ffmpeg", "-v", "error", "-y", *inputs, "-filter_complex", f"[0:v]{sub}[vv];{mix}", "-map", "[vv]", "-map", "[a]",
         "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k",
         "-t", f"{total:.2f}", "-movflags", "+faststart", str(out)])
    log(f"Video built: {out.name}, {duration(out):.1f}s, {len(parts)} scenes, voice {tts.LAST_VOICE}")
    return out
