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


def speak(text: str, out: Path, cfg: dict) -> list[dict]:
    voice = cfg["voice"]["name"]
    rate = cfg["voice"].get("rate", "+0%")
    words = asyncio.run(_synth(text, voice, rate, out))
    if not words:
        log("No word timings from TTS; spacing captions evenly")
        words = _even_timings(text, duration(out))
    return words
