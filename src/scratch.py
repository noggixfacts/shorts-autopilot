"""Makes a short from scratch: AI script -> AI voice -> stock footage -> captions."""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

from . import captions, llm, render, stock, tts
from .common import State, duration, log, slug

PROMPT = """You write viral short-form video scripts for a faceless channel.
Niche: {niche}
Audience: {audience}
Language of the script: {language}
Content pillars to rotate through: {pillars}
Topics ALREADY covered (do NOT repeat or closely rephrase any of them):
{avoid}

Write ONE new, original short. Rules:
- First sentence is the hook: under 12 words, creates instant curiosity.
- 110 to 145 words in total, 7 to 11 short punchy sentences, spoken style.
- Only well-established, verifiable facts. Never invent statistics, studies or quotes;
  if unsure of a number, leave it out.
- End with a twist, a loop back to the hook, or a question that invites comments.
- No emojis, hashtags or stage directions inside the script.
- For EVERY sentence give "visual": a 1-3 word English stock-footage search query for
  something a camera can film (e.g. "brain scan", "night city traffic", "octopus").
  No people's names, brands or logos.

Return JSON only:
{{"topic": "short label of the topic",
  "hook_text": "on-screen hook, max 6 words",
  "sentences": [{{"text": "...", "visual": "..."}}],
  "title": "max 70 characters, no hashtags",
  "caption": "1-2 engaging lines for the post description",
  "hashtags": ["5 to 8 relevant hashtags without #"]}}"""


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


def make(cfg: dict, state: State, workdir: Path) -> dict:
    ch = cfg["channel"]
    prompt = PROMPT.format(
        niche=ch["niche"], audience=ch["audience"], language=ch["language"],
        pillars="; ".join(ch.get("content_pillars", [])),
        avoid="\n".join(f"- {t}" for t in state.recent_topics()) or "- (none yet)")
    idea = llm.ask_json(prompt, cfg)
    sentences = [s["text"].strip() for s in idea["sentences"] if s.get("text", "").strip()]
    visuals = [s.get("visual") or ch["niche"] for s in idea["sentences"] if s.get("text", "").strip()]
    log(f"Scratch topic: {idea['topic']}")

    name = f"{dt.datetime.utcnow():%Y%m%d-%H%M}-{slug(idea['topic'])}"
    job = workdir / name
    job.mkdir(parents=True, exist_ok=True)
    (job / "script.json").write_text(json.dumps(idea, indent=2, ensure_ascii=False), encoding="utf-8")

    voice = job / "voice.mp3"
    words = tts.speak(" ".join(sentences), voice, cfg)
    total = duration(voice) + 0.35

    spans = _sentence_spans(sentences, words, total)
    used: set[int] = set()
    parts: list[Path] = []
    for i, ((a, b), query) in enumerate(zip(spans, visuals)):
        seg_len = b - a
        pieces = 2 if seg_len > 4.5 else 1          # cut long sentences into two shots
        hits = stock.search(query, used, n=pieces) or stock.search(ch["niche"], used, n=pieces)
        if not hits:
            raise RuntimeError(f"No stock footage found for '{query}'")
        for k in range(pieces):
            vid_id, link = hits[k % len(hits)]
            used.add(vid_id)
            src = job / f"stock_{vid_id}.mp4"
            if not src.exists():
                stock.download(link, src)
            parts.append(render.stock_segment(src, seg_len / pieces, job / f"seg_{i:02d}_{k}.mp4", cfg))

    silent = render.concat(parts, job / "visuals.mp4")
    ass = captions.build_ass(words, job / "captions.ass", cfg, hook=idea.get("hook_text", ""))
    final = render.finish_scratch(silent, voice, ass, job / f"{name}.mp4", cfg)

    state.add_topic(idea["topic"])
    return {
        "kind": "scratch",
        "path": final,
        "title": idea["title"][:95],
        "caption": idea.get("caption", ""),
        "hashtags": idea.get("hashtags", []),
        "credit": "",
        "topic": idea["topic"],
    }
