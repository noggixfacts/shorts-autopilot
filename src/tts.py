"""Free text-to-speech with Microsoft Edge voices, returning word timings for captions."""
from __future__ import annotations

import asyncio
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


def speak(text: str, out: Path, cfg: dict) -> list[dict]:
    voice = cfg["voice"]["name"]
    rate = cfg["voice"].get("rate", "+0%")
    words = asyncio.run(_synth(text, voice, rate, out))
    if not words:
        log("No word timings from TTS; spacing captions evenly")
        words = _even_timings(text, duration(out))
    try:
        words = tighten(out, words, float(cfg["voice"].get("max_pause", 0.28)))
    except Exception as e:  # noqa: BLE001
        log(f"Pause tightening skipped: {e}")
    return words
