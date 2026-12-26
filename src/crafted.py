"""Hand-written, fact-checked Shorts (scripts/shorts/*.yaml), filmed and posted one per run.

Written from what is breaking out on small channels right now and from this channel's own best and worst videos
(state/insights.json). Used in file order; a script with `until` is dropped once its moment has passed.
"""
from __future__ import annotations

import datetime as dt
import os
from pathlib import Path

import yaml

from . import scratch
from .common import ROOT, log

FOLDER = ROOT / "scripts" / "shorts"


def next_script(state) -> tuple[str, dict] | None:
    used = set(state.data.get("crafted_used") or [])
    today = dt.datetime.utcnow().date().isoformat()
    evergreen = None
    for f in sorted(FOLDER.glob("*.yaml")):
        if f.stem in used:
            continue
        raw = f.read_text(encoding="utf-8")
        d = yaml.safe_load(raw)
        d["facts"] = raw.splitlines()[0].lstrip("# ") if raw.startswith("#") else ""
        if d.get("until") and str(d["until"]) < today:
            continue
        if d.get("from") and str(d["from"]) > today:
            continue
        if d.get("until"):                    # an event people are searching for right now beats everything else
            return f.stem, d
        evergreen = evergreen or (f.stem, d)
    return evergreen


def idea_of(d: dict) -> dict:
    sents = []
    for x in d["lines"]:
        text, scenes = str(x["t"]).strip(), [str(s) for s in x["s"]]
        words = text.split()
        n = len(scenes)
        cut = [round(i * len(words) / n) for i in range(n + 1)]
        sents.append({"text": text, "visual": str(x.get("v") or d["topic"]),
                      "shots": [{"words": " ".join(words[a:b]), "scene": s, "camera": str(x.get("c") or ""), "fx": x.get("fx") or []}
                                for a, b, s in zip(cut, cut[1:], scenes)]})
    return {"locked": True, "facts": d.get("facts", ""), "topic": d["topic"], "hook_text": d["hook"], "sentences": sents, "title": d["title"], "caption": d["caption"],
            "hashtags": d.get("hashtags") or [], "platform_hashtags": d.get("platform_hashtags") or {}}


def make(cfg: dict, state, workdir: Path) -> dict | None:
    last = str(state.data.get("crafted_last") or "")
    if os.environ.get("GITHUB_EVENT_NAME") == "schedule" and last > (dt.datetime.utcnow() - dt.timedelta(hours=5)).isoformat():
        raise scratch.SkipToday("a hand-written Short went out in the last 5 hours")
    picked = next_script(state)
    if not picked:
        log("No hand-written Shorts left")
        return None
    key, d = picked
    log(f"Hand-written Short: {d['title']} ({key})")
    c = dict(cfg, scratch=dict(cfg.get("scratch", {}), max_pictures=20))
    short = scratch.build(idea_of(d), None, c, workdir)
    state.data.setdefault("crafted_used", []).append(key)
    state.data["crafted_last"] = dt.datetime.utcnow().isoformat()
    state.add_topic(d["topic"])
    if short:
        short.update(theme=d.get("theme", ""), source=d.get("facts", "")[:600])
    return short
