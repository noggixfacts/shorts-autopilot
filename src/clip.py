"""Clips the most viral-worthy moment out of a long Creative Commons video."""
from __future__ import annotations

import datetime as dt
import json
import os
from pathlib import Path

from . import captions, hunt, llm, render
from .common import State, duration, log, run, slug

PROMPT = """You are an expert short-form video editor who finds moments that go viral.
Below is a timestamped transcript of the video "{title}" by {author}.
Our channel niche: {niche}.

Pick the {k} best standalone moments to post as vertical shorts. Each must:
- be between {min_s} and {max_s} seconds long,
- start with a strong hook in the first 3 seconds (a bold claim, question, surprise),
- make sense on its own without the rest of the video,
- end on a payoff (punchline, insight, reveal), never mid-sentence.
Use the exact timestamps from the transcript.

Return JSON only:
{{"clips": [{{"start": 0.0, "end": 0.0,
  "hook_text": "on-screen hook, max 6 words",
  "title": "max 70 characters, no hashtags",
  "caption": "1-2 engaging lines for the post description",
  "hashtags": ["5 to 8 hashtags without #"],
  "score": 1}}]}}

TRANSCRIPT:
{transcript}"""

_whisper = None


def _model(cfg: dict):
    global _whisper
    if _whisper is None:
        from faster_whisper import WhisperModel
        _whisper = WhisperModel(cfg["clips"].get("whisper_model", "base"), device="cpu",
                                compute_type="int8", cpu_threads=os.cpu_count() or 2)
    return _whisper


def transcribe(audio: Path, cfg: dict) -> tuple[list[dict], list[dict]]:
    # decode with ffmpeg ourselves: newer PyAV releases break faster-whisper's own file reader
    import subprocess

    import numpy as np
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


def download(cand: dict, job: Path) -> Path:
    out = job / "source.mp4"
    if cand["id"].startswith("ia:"):
        url = hunt.archive_file_url(cand["id"][3:])
        if not url:
            raise RuntimeError("No downloadable mp4 on Internet Archive item")
        run(["curl", "-L", "--fail", "-sS", "-o", str(out), url])
        return out
    cmd = ["yt-dlp", "-q", "--no-playlist", "--no-warnings",
           "-f", "bv*[height<=1080][ext=mp4]+ba[ext=m4a]/b[height<=1080][ext=mp4]/b",
           "--merge-output-format", "mp4", "-o", str(out), cand["url"]]
    cookies = os.environ.get("YT_COOKIES", "").strip()
    if cookies:
        cf = job / "cookies.txt"
        cf.write_text(cookies, encoding="utf-8")
        cmd[1:1] = ["--cookies", str(cf)]
    run(cmd)
    return out


def _snap(words: list[dict], start: float, end: float) -> tuple[float, float]:
    inside = [w for w in words if w["start"] >= start - 0.5 and w["end"] <= end + 0.8]
    if not inside:
        return start, end
    return max(inside[0]["start"] - 0.15, 0.0), inside[-1]["end"] + 0.35


def make(cfg: dict, state: State, workdir: Path) -> list[dict]:
    c = cfg["clips"]
    for cand in hunt.candidates(cfg, state):
        log(f"Trying source: {cand['title']} ({cand['url']})")
        job = workdir / f"{dt.datetime.utcnow():%Y%m%d-%H%M}-{slug(cand['title'])}"
        job.mkdir(parents=True, exist_ok=True)
        try:
            src = download(cand, job)
            audio = job / "audio.wav"
            run(["ffmpeg", "-y", "-v", "error", "-i", str(src), "-ac", "1", "-ar", "16000", str(audio)])
            log("Transcribing (this is the slow step)...")
            segs, words = transcribe(audio, cfg)
            if len(words) < 80:
                raise RuntimeError("Too little speech to clip")
            transcript = "\n".join(f"[{s['start']:.1f}-{s['end']:.1f}] {s['text']}" for s in segs)[:120_000]
            picks = llm.ask_json(PROMPT.format(
                title=cand["title"], author=cand["author"], niche=cfg["channel"]["niche"], k=3,
                min_s=c["min_clip_seconds"], max_s=c["max_clip_seconds"], transcript=transcript), cfg, 0.6)
        except Exception as e:
            log(f"Skipping source: {e}")
            state.add_source(cand["id"])     # don't retry broken sources
            continue

        clips = sorted(picks.get("clips", []), key=lambda x: x.get("score", 0), reverse=True)
        total_len = duration(src)
        for pick in clips:
            start, end = _snap(words, float(pick["start"]), float(pick["end"]))
            end = min(end, total_len, start + c["max_clip_seconds"])
            if end - start < c["min_clip_seconds"] * 0.8:
                continue
            seg_words = [dict(w, start=w["start"] - start, end=w["end"] - start)
                         for w in words if start <= w["start"] < end]
            credit = f"Source: {cand['author']} ({cand['license']})"
            ass = captions.build_ass(seg_words, job / "captions.ass", cfg,
                                     hook=pick.get("hook_text", ""), credit=credit, total=end - start)
            name = f"{job.name}-clip"
            final = render.render_clip(src, start, end - start, ass, job / f"{name}.mp4", cfg)
            (job / "pick.json").write_text(json.dumps(pick, indent=2, ensure_ascii=False), encoding="utf-8")
            state.add_source(cand["id"])
            src.unlink(missing_ok=True)
            log(f"Clip made: {pick.get('title')} [{start:.0f}s-{end:.0f}s]")
            return [{
                "kind": "clip",
                "path": final,
                "title": pick.get("title", cand["title"])[:95],
                "caption": pick.get("caption", ""),
                "hashtags": pick.get("hashtags", []),
                "credit": f"🎥 Credit: \"{cand['title']}\" by {cand['author']} ({cand['license']}) {cand['url']}",
                "topic": cand["title"],
            }]
        state.add_source(cand["id"])
    raise RuntimeError("No usable Creative Commons source found this run")
