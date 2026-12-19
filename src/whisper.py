"""Word timings for the voice: speech recognition (faster-whisper) on the finished narration."""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

import numpy as np

_whisper = None


def _model(cfg: dict):
    global _whisper
    if _whisper is None:
        from faster_whisper import WhisperModel
        _whisper = WhisperModel(cfg["clips"].get("whisper_model", "base"), device="cpu",
                                compute_type="int8", cpu_threads=os.cpu_count() or 2)
    return _whisper


def transcribe(audio: Path, cfg: dict) -> tuple[list[dict], list[dict]]:
    pcm = subprocess.run(["ffmpeg", "-v", "error", "-i", str(audio), "-f", "f32le", "-ac", "1", "-ar", "16000", "-"],
                         check=True, capture_output=True).stdout
    segments, _ = _model(cfg).transcribe(np.frombuffer(pcm, dtype=np.float32), word_timestamps=True,
                                         vad_filter=True)
    segs, words = [], []
    for s in segments:
        segs.append({"start": s.start, "end": s.end, "text": s.text.strip()})
        for w in s.words or []:
            words.append({"word": w.word.strip(), "start": w.start, "end": w.end})
    return segs, words
