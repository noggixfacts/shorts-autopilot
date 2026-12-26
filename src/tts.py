"""Free text-to-speech with Microsoft Edge voices, returning word timings for captions."""
from __future__ import annotations

import asyncio
import time
from pathlib import Path

from .common import duration, log


async def _synth(text: str, voice: str, rate: str, out: Path) -> list[dict]:
    import edge_tts

    try:
        comm = edge_tts.Communicate(text, voice, rate=rate, boundary="WordBoundary")
    except TypeError:  # older edge-tts versions emit word boundaries by default
        comm = edge_tts.Communicate(text, voice, rate=rate)
    words = []
    with open(out, "wb") as f:
        async for chunk in comm.stream():
            if chunk["type"] == "audio":
                f.write(chunk["data"])
            elif chunk["type"] == "WordBoundary":
                start = chunk["offset"] / 1e7
                words.append({"word": chunk["text"], "start": start,
                              "end": start + chunk["duration"] / 1e7})
    return words


def _even_timings(text: str, total: float) -> list[dict]:
    toks = text.split()
    step = total / max(len(toks), 1)
    return [{"word": t, "start": i * step, "end": (i + 1) * step} for i, t in enumerate(toks)]


def tighten(out: Path, words: list[dict], max_gap: float = 0.28, edge: float = 0.08) -> list[dict]:
    """Shorten the long pauses the voice leaves between sentences (often 0.8 s or more, which
    sounds like the audio dropped out in a fast short) to max_gap, and move the word timings to
    match. Leading/trailing silence is cut to `edge`."""
    import subprocess

    import numpy as np
    sr = 24000
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(out), "-f", "s16le", "-ac", "1", "-ar", str(sr), "-"],
                         capture_output=True, check=True).stdout
    a = np.frombuffer(raw, dtype=np.int16)
    if len(a) < sr:
        return words
    hop = sr // 100                                            # 10 ms frames
    n = len(a) // hop
    rms = np.sqrt((a[: n * hop].astype(np.float32).reshape(n, hop) ** 2).mean(axis=1))
    quiet = rms < max(120.0, float(np.percentile(rms, 95)) * 0.03)
    cuts = []                                                  # (start_s, end_s) removed
    i = 0
    while i < n:
        if quiet[i]:
            j = i
            while j < n and quiet[j]:
                j += 1
            s0, s1 = i / 100, j / 100
            keep = edge if (i == 0 or j == n) else max_gap
            if s1 - s0 > keep + 0.03:
                if i == 0:
                    cuts.append((s0, s1 - keep))
                elif j == n:
                    cuts.append((s0 + keep, s1))
                else:
                    cuts.append((s0 + keep / 2, s1 - keep / 2))
            i = j
        else:
            i += 1
    if not cuts:
        return words
    keep_mask = np.ones(len(a), bool)
    for c0, c1 in cuts:
        keep_mask[int(c0 * sr): int(c1 * sr)] = False
    b = a[keep_mask]
    tmp = out.with_suffix(".tight.mp3")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "s16le", "-ac", "1", "-ar", str(sr), "-i", "-",
                    "-c:a", "libmp3lame", "-b:a", "128k", str(tmp)], input=b.tobytes(), check=True)
    tmp.replace(out)

    def shift(t: float) -> float:
        removed = 0.0
        for c0, c1 in cuts:
            if t >= c1:
                removed += c1 - c0
            elif t > c0:
                removed += t - c0
        return max(t - removed, 0.0)

    saved = sum(c1 - c0 for c0, c1 in cuts)
    log(f"Voice pauses tightened: {len(cuts)} cut, {saved:.1f}s shorter")
    return [dict(w, start=shift(w["start"]), end=max(shift(w["end"]), shift(w["start"]) + 0.05)) for w in words]


LAST_VOICE = ""   # which voice the last narration used (shown in run reports)
GEMINI_TTS = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
TTS_MODELS = ["gemini-3.8-flash-tts", "gemini-3.1-flash-tts-preview", "gemini-2.5-flash-preview-tts"]


# Delivery cues the Gemini voices understand (Google's published audio tags); anything else is dropped.
AUDIO_TAGS = {"happy", "determination", "enthusiasm", "awe", "interest", "admiration", "nervousness", "frustration",
              "excitement", "curiosity", "hope", "amusement", "tension", "agitation", "confusion", "anger",
              "cautious", "anxiety", "relief", "alarm", "panic", "seriousness", "slow", "fast", "short pause",
              "long pause", "whispers", "laughs", "gasp", "sighs", "warmly", "thoughtfully", "gently"}

PERFORM = """You are the voice director for a short vertical video. Mark up this narration with inline
audio tags so the narrator sounds alive and emotional: building curiosity at the start, rising tension
at twists, awe at the big reveal, urgency on the cliffhanger.

Rules:
- Copy the narration EXACTLY, every word in the same order. Only insert tags. Never add, drop or change words.
- Tags are lowercase words in square brackets, placed right before the clause they colour, e.g.
  "[curiosity] Nobody knew why, [short pause] [tension] until the lights went out."
- Use only these tags: {tags}
- About one tag per sentence; never two tags side by side; at most two pause tags in total.
- {mood}

Narration:
{text}

Return JSON: {{"tagged": "<the narration with tags>"}}"""


def _words(s: str) -> list[str]:
    import re
    return [w for w in (re.sub(r"[^a-z0-9]", "", t.lower()) for t in s.split()) if w]


def perform(text: str, g: dict, cfg: dict) -> str:
    """Add emotional delivery cues to the script (one quick AI call). Returns the plain text if anything is off."""
    import re
    if not g.get("emotion_tags", True):
        return text
    try:
        from . import llm
        res = llm.ask_json(PERFORM.format(tags=", ".join(sorted(AUDIO_TAGS)), text=text,
                                          mood=g.get("mood", "Match the emotion of each line.")), cfg,
                           temperature=0.6, task="voice")
        tagged = str(res.get("tagged", "")).strip()
    except Exception as e:  # noqa: BLE001
        log(f"Voice cues skipped ({e})")
        return text
    # keep only known tags, never two in a row
    tagged = re.sub(r"\[([^\]]*)\]", lambda m: f"[{m.group(1).strip().lower()}]"
                    if m.group(1).strip().lower() in AUDIO_TAGS else " ", tagged)
    tagged = re.sub(r"(\[[^\]]+\])(\s*\[[^\]]+\])+", r"\1", tagged)
    tagged = re.sub(r"\s+", " ", tagged).strip()
    if _words(re.sub(r"\[[^\]]+\]", " ", tagged)) != _words(text):
        log("Voice cues skipped (the marked-up script changed the words)")
        return text
    n = len(re.findall(r"\[[^\]]+\]", tagged))
    log(f"Voice cues: {n} emotion tags added")
    return tagged


def _director_prompt(text: str, g: dict) -> str:
    """Google's recommended structure for Gemini voices: direction first, then the words to speak."""
    if g.get("simple"):          # one short instruction: nothing the voice could read out by mistake
        return f"{g['simple']}\n\n{text}"
    return ("Synthesize speech for the transcript below. The AUDIO PROFILE, SCENE and PERFORMANCE sections are "
            "direction only. Do NOT speak them. Speak ONLY the lines under #### TRANSCRIPT. Words in square "
            "brackets are delivery cues: perform them, never say them.\n\n"
            f"# AUDIO PROFILE\n{g.get('profile', 'A gripping short-video storyteller.')}\n\n"
            f"## SCENE\n{g.get('scene', 'A close microphone in a quiet studio.')}\n\n"
            f"### PERFORMANCE\n{g.get('performance', 'Style: vivid and expressive. Pace: quick.')}\n\n"
            f"#### TRANSCRIPT\n{text}")


def _gemini_tts(text: str, out: Path, g: dict) -> bool:
    """Google's expressive Gemini voices (free tier). Writes an mp3 to `out`; False if unavailable."""
    import base64
    import os
    import re
    import subprocess
    import wave

    import requests
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not key:
        return False
    prompt = _director_prompt(text, g)
    for model in g.get("models") or TTS_MODELS:
        body = {"contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {"responseModalities": ["AUDIO"], "speechConfig": {
                    "voiceConfig": {"prebuiltVoiceConfig": {"voiceName": g.get("voice", "Charon")}}}}}
        r = None
        for attempt in range(3):               # preview models sometimes return empty audio or 500s
            try:
                r = requests.post(GEMINI_TTS.format(model=model), headers={"x-goog-api-key": key},
                                  timeout=240, json=body)
            except requests.RequestException as e:
                log(f"Gemini voice {model}: {e}")
                r = None
            if r is not None and r.status_code == 429 and g.get("patient") and "PerDay" not in r.text and attempt < 2:
                time.sleep(40)                 # the per-minute limit, not the daily one: a long video can wait
                continue
            if r is not None and (r.status_code == 200 and '"inlineData"' in r.text or r.status_code in (400, 404, 429)):
                break
            time.sleep(4 * (attempt + 1))
        if r is None:
            continue
        if r.status_code != 200:
            log(f"Gemini voice {model}: HTTP {r.status_code} {r.text[:120]}")
            continue
        try:
            part = next(p["inlineData"] for p in r.json()["candidates"][0]["content"]["parts"] if "inlineData" in p)
        except Exception:  # noqa: BLE001
            continue
        data = base64.b64decode(part["data"])
        wav = out.with_suffix(".gemini.wav")
        if data[:4] == b"RIFF":
            wav.write_bytes(data)
        else:                                      # raw 16-bit PCM
            m = re.search(r"rate=(\d+)", part.get("mimeType", ""))
            with wave.open(str(wav), "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(int(m.group(1)) if m else 24000)
                w.writeframes(data)
        speed = float(g.get("speed", 1.0))
        af = ["-af", f"atempo={speed:.3f}"] if abs(speed - 1) > 0.01 else []
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(wav), *af, "-ar", "24000", "-ac", "1",
                        "-c:a", "libmp3lame", "-b:a", "160k", str(out)], check=True)
        global LAST_VOICE
        LAST_VOICE = f"Gemini {model} ({g.get('voice', 'Charon')})"
        log(f"Voice: {LAST_VOICE}")
        return True
    return False


def _align(text: str, heard: list[dict]) -> tuple[list[dict], float, int, int]:
    """Give every script word a time from what speech recognition heard (captions keep the script's
    spelling). Returns the words, the share of script words matched, and the first and last heard
    word that belongs to the script (anything outside that span is extra speech to cut)."""
    import difflib
    import re
    toks = text.split()
    norm = lambda s: re.sub(r"[^a-z0-9]", "", s.lower())  # noqa: E731
    a, b = [norm(t) for t in toks], [norm(w["word"]) for w in heard]
    times: list[tuple[float, float] | None] = [None] * len(toks)
    blocks = [m for m in difflib.SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks() if m.size]
    for blk in blocks:
        for k in range(blk.size):
            w = heard[blk.b + k]
            times[blk.a + k] = (float(w["start"]), float(w["end"]))
    matched = sum(1 for t in times if t)
    solid = [m for m in blocks if m.size >= 2] or blocks
    # script words before/after the first/last solid match were still spoken, so step back over them
    first_b = max(solid[0].b - solid[0].a, 0) if solid else 0
    last_b = min(solid[-1].b + solid[-1].size - 1 + (len(toks) - solid[-1].a - solid[-1].size),
                 len(heard) - 1) if solid else len(heard) - 1
    end_all = float(heard[last_b]["end"]) if heard else 0.0
    i = 0
    while i < len(toks):                       # spread unheard words between their neighbours
        if times[i] is None:
            j = i
            while j < len(toks) and times[j] is None:
                j += 1
            t0 = times[i - 1][1] if i > 0 else (float(heard[first_b]["start"]) if heard else 0.0)
            t1 = times[j][0] if j < len(toks) else end_all + 0.3 * (j - i)
            step = max(t1 - t0, 0.05 * (j - i)) / (j - i)
            for k in range(i, j):
                times[k] = (t0 + step * (k - i), t0 + step * (k - i + 1) - 0.02)
            i = j
        else:
            i += 1
    words = [{"word": t, "start": s, "end": e} for t, (s, e) in zip(toks, times)]
    return words, matched / max(len(toks), 1), first_b, last_b


def _gemini_voice(text: str, out: Path, cfg: dict) -> list[dict] | None:
    import shutil
    import subprocess
    import re
    g = dict(cfg["voice"].get("gemini") or {})
    if not g.get("enabled", False):
        return None
    script_words = set(_words(text))
    tag_words = {w for t in AUDIO_TAGS for w in _words(t)} - script_words
    tagged = perform(text, g, cfg)
    heard: list = []
    for attempt, spoken in enumerate([tagged, text] if tagged != text else [text]):
        if not _gemini_tts(spoken, out, g):
            return None
        try:
            from . import clip
            _, heard = clip.transcribe(out, dict(cfg, clips=dict(cfg.get("clips", {}),
                                                                  whisper_model=g.get("whisper_model", "base"))))
        except Exception as e:  # noqa: BLE001
            log(f"Gemini voice: no word timings ({e}); using the standard voice")
            return None
        # a delivery cue read out loud ("short pause", "awe"...) ruins the take: redo it without cues.
        # Only inside the script's own span: direction read before or after it is cut off further down, and one odd
        # word in a take without cues is speech recognition mishearing (22 Dec 2026: "awe", "short")
        _, _, first, final = _align(text, heard) if heard else ([], 0, 0, -1)
        said = [re.sub(r"[^a-z0-9]", "", w["word"].lower()) for w in heard[first:final + 1]]
        leaked = [w for w in said if w in tag_words]
        if not leaked or (spoken == text and len(leaked) < 3):
            break
        log(f"Gemini voice read its cues aloud ({', '.join(leaked[:6])}); "
            + ("redoing without cues" if spoken != text else "using the standard voice"))
        if spoken == text:
            return None
    if not heard:
        return None
    words, share, fb, lb = _align(text, heard)
    if share < 0.8:
        log(f"Gemini voice rejected (matched only {share:.0%} of the script); using the standard voice")
        return None
    # cut anything spoken that isn't the script (e.g. the model reading its style note aloud)
    t0 = max(float(heard[fb]["start"]) - 0.06, 0.0) if fb > 0 else 0.0
    t1 = float(heard[lb]["end"]) + 0.25 if lb < len(heard) - 1 else None
    if fb > 0 or t1 is not None:
        extra = " ".join(w["word"] for w in heard[:fb])
        log(f"Gemini voice: trimmed extra speech ({extra[:60]!r} at the start, {len(heard) - 1 - lb} words at the end)")
        tmp = out.with_suffix(".trim.mp3")
        cmd = ["ffmpeg", "-v", "error", "-y", "-ss", f"{t0:.3f}", "-i", str(out)]
        if t1 is not None:
            cmd += ["-t", f"{t1 - t0:.3f}"]
        subprocess.run(cmd + ["-c:a", "libmp3lame", "-b:a", "160k", str(tmp)], check=True)
        shutil.move(tmp, out)
        words = [{"word": w["word"], "start": max(w["start"] - t0, 0.0), "end": max(w["end"] - t0, 0.02)} for w in words]
    log(f"Gemini voice: word timings matched {share:.0%} of the script")
    return _even_pace(words, out)


def _even_pace(words: list[dict], out: Path) -> list[dict]:
    """Gemini voices tend to rush the last lines (2.3 -> 3.1 words/s), which fails the quality check every
    time. Slow the rushed tail back to the opening pace (atempo keeps the pitch) and stretch its word
    timings by the same factor, so captions stay in sync."""
    import shutil
    import subprocess
    if len(words) < 16:
        return words
    k = int(len(words) * 0.75)
    first, last = words[:k], words[k:]
    rate = lambda ws: len(ws) / max(float(ws[-1]["end"]) - float(ws[0]["start"]), 0.5)   # noqa: E731
    r_first, r_last = rate(first), rate(last)
    if r_last <= 1.08 * r_first:
        return words
    factor = max(r_first * 1.03 / r_last, 0.72)          # < 1 = slower; never more than 28% slower
    cut = (float(words[k - 1]["end"]) + float(words[k]["start"])) / 2
    head, tail, tmp = (out.with_suffix(x) for x in (".head.wav", ".tail.wav", ".even.mp3"))
    try:
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(out), "-t", f"{cut:.3f}", str(head)], check=True)
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{cut:.3f}", "-i", str(out),
                        "-af", f"atempo={factor:.4f}", str(tail)], check=True)
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(head), "-i", str(tail), "-filter_complex",
                        "[0:a][1:a]concat=n=2:v=0:a=1", "-c:a", "libmp3lame", "-b:a", "160k", str(tmp)], check=True)
        shutil.move(tmp, out)
    except Exception as e:  # noqa: BLE001
        log(f"Voice pace evening skipped ({e})")
        return words
    finally:
        for f in (head, tail):
            f.unlink(missing_ok=True)
    def move(t):
        t = float(t)
        return t if t <= cut else cut + (t - cut) / factor
    log(f"Voice pace evened: last quarter {r_last:.1f} -> {r_last * factor:.1f} words/s (opening {r_first:.1f})")
    return [dict(w, start=move(w["start"]), end=move(w["end"])) for w in words]


def _laptop_voice(text: str, out: Path, cfg: dict) -> list[dict] | None:
    """Narration recorded overnight on the owner's laptop (Qwen3-TTS, a natural storyteller voice)."""
    import subprocess
    from . import laptop
    wav = laptop.voice_for(text, out.parent)
    if not wav:
        return None
    try:
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(wav), "-af", "loudnorm=I=-16:TP=-1.5",
                        "-c:a", "libmp3lame", "-b:a", "192k", str(out)], check=True)
    except Exception as e:  # noqa: BLE001  a bad laptop file must never stop the video: use the cloud voice
        log(f"Laptop voice unreadable ({str(e)[:120]}); not used")
        return None
    try:
        from . import clip
        _, heard = clip.transcribe(out, dict(cfg, clips=dict(cfg.get("clips", {}), whisper_model="base")))
    except Exception as e:  # noqa: BLE001
        log(f"Laptop voice: no word timings ({e}); not used")
        return None
    words, share, _, _ = _align(text, heard)
    if share < 0.85:
        log(f"Laptop voice rejected (matched only {share:.0%} of the script)")
        return None
    global LAST_VOICE
    LAST_VOICE = "laptop Qwen3-TTS (Aiden)"
    log(f"Voice: {LAST_VOICE}, word timings matched {share:.0%} of the script")
    return words


def speak(text: str, out: Path, cfg: dict) -> list[dict]:
    words = _laptop_voice(text, out, cfg)      # recorded overnight on the laptop, when there is one
    if words is None:
        words = _gemini_voice(text, out, cfg)  # otherwise the cloud voice
    max_pause = float(cfg["voice"].get("max_pause", 0.28))
    if words is not None:                      # acted pauses carry the emotion: keep them, just not dead air
        max_pause = float((cfg["voice"].get("gemini") or {}).get("max_pause", 0.55))
    else:
        voice = cfg["voice"]["name"]
        rate = cfg["voice"].get("rate", "+0%")
        global LAST_VOICE
        LAST_VOICE = f"standard voice {voice}"
        log(f"Voice: {LAST_VOICE}")
        for attempt in range(6):               # the free service drops the connection now and then
            try:
                words = asyncio.run(_synth(text, voice, rate, out))
                break
            except Exception as e:  # noqa: BLE001
                if attempt == 5:
                    raise
                log(f"Standard voice: connection dropped ({str(e)[:80]}); trying again")
                time.sleep(8 * (attempt + 1))
        if not words:
            log("No word timings from TTS; spacing captions evenly")
            words = _even_timings(text, duration(out))
    try:
        words = tighten(out, words, max_pause)
    except Exception as e:  # noqa: BLE001
        log(f"Pause tightening skipped: {e}")
    return words
