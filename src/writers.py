"""Writers' room: several free AI models draft the same video from different angles, a judge scores
the drafts on what makes short videos spread, and the winner (with the judge's fixes) is used.

Also turns the channel's own numbers (state/insights.json) into a short "what has worked here" note,
so the writers and the judge learn from real results as they come in.
"""
from __future__ import annotations

import json
import random

from . import hooks, llm
from .common import log


def lessons(cfg: dict, top: int = 3) -> str:
    """What the channel's own numbers say so far (empty until there is enough data)."""
    from .insights import FILE, _num
    try:
        data = json.loads(FILE.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return ""
    posts = [p for p in data.get("posts", []) if p.get("metrics")]
    if len(posts) < int((cfg.get("writers_room") or {}).get("min_posts_for_lessons", 6)):
        return ""
    by_title: dict[str, dict] = {}
    for p in posts:                     # one line per video, all platforms added up
        t = by_title.setdefault(p["title"][:80], {"views": 0.0, "shares": 0.0, "saves": 0.0, "watch": []})
        m = p["metrics"]
        t["views"] += _num(m.get("views"))
        t["shares"] += _num(m.get("shares"))
        t["saves"] += _num(m.get("saves"))
        if m.get("averageTimeWatched") is not None:
            t["watch"].append(_num(m.get("averageTimeWatched")))
    ranked = sorted(by_title.items(), key=lambda kv: kv[1]["views"] + 20 * kv[1]["shares"] + 10 * kv[1]["saves"],
                    reverse=True)

    def line(kv):
        t, v = kv
        w = f", avg watch {sum(v['watch']) / len(v['watch']):.0f}s" if v["watch"] else ""
        return f'  - "{t}": {v["views"]:.0f} views, {v["shares"]:.0f} shares, {v["saves"]:.0f} saves{w}'
    best = "\n".join(line(kv) for kv in ranked[:top])
    worst = "\n".join(line(kv) for kv in ranked[-top:]) if len(ranked) > top * 2 else ""
    out = "OUR CHANNEL'S OWN RESULTS SO FAR (learn from them, don't copy topics):\nBest:\n" + best
    if worst:
        out += "\nWeakest:\n" + worst
    return out


def best_of(prompt: str, cfg: dict, valid, label: str = "script", temperature: float = 0.9) -> dict:
    """The writers' room's pick, with a filler opening line rewritten (series episodes keep theirs:
    they must open right after the last cliffhanger)."""
    d = _best_of(prompt, cfg, valid, label, temperature)
    if isinstance(d, dict) and label != "episode":
        d = hooks.sharpen_opening(d, cfg)
    return d


def _best_of(prompt: str, cfg: dict, valid, label: str = "script", temperature: float = 0.9) -> dict:
    """Draft `prompt` with up to N different writers (each with a different angle), let the judge pick.
    `valid(draft) -> bool` rejects unusable drafts. Falls back to the normal single-writer chain."""
    wr = cfg.get("writers_room") or {}
    if not wr.get("enabled", True):
        return llm.ask_json(prompt, cfg, temperature)
    names = llm.available(cfg, wr.get("writers", ["gemini", "groq", "openrouter", "gemma", "cloudflare"]))
    names = names[: int(wr.get("drafts", 3))]
    angles = random.sample(hooks.ANGLES, k=min(len(names), len(hooks.ANGLES))) if names else []
    drafts: list[tuple[str, dict]] = []
    for name, angle in zip(names, angles):
        try:
            d = llm.ask_json_from(name, f"{prompt}\n\n{angle}", cfg, temperature)
            if isinstance(d, dict) and valid(d):
                drafts.append((name, d))
            else:
                log(f"Writers' room: {name}'s {label} draft unusable")
        except Exception as e:  # noqa: BLE001
            log(f"Writers' room: {name} unavailable ({str(e)[:120]})")
    if not drafts:
        return llm.ask_json(prompt, cfg, temperature)
    if len(drafts) == 1:
        log(f"Writers' room: only {drafts[0][0]} answered; using its {label}")
        return drafts[0][1]
    def _note(d: dict) -> str:
        why = hooks.opening_problem(d) if label != "episode" else ""
        return f"\n(Editor's note: sentence 1 is a weak hook, {why}: stop_power at most 3.)" if why else ""
    shown = "\n\n".join(f"DRAFT {i + 1}:\n{json.dumps(_brief(d), ensure_ascii=False)}{_note(d)}"
                         for i, (_, d) in enumerate(drafts))
    try:
        j = llm.ask_json(hooks.JUDGE.format(drafts=shown, lessons=lessons(cfg)), cfg, temperature=0.2, task="judge")
        if isinstance(j, list):
            j = j[0] if j and isinstance(j[0], dict) else {}
        win = int(j.get("winner", 1)) - 1
        scores = j.get("scores") or []
        def _fit(s: dict) -> bool:        # accuracy and a kept hook promise are pass/fail
            return float(s.get("accuracy", 10) or 10) >= 6 and float(s.get("promise_kept", 10) or 10) >= 5
        won = next((s for s in scores if isinstance(s, dict) and int(s.get("draft", 0)) == win + 1), {})
        if not 0 <= win < len(drafts) or not _fit(won):
            ok = [i for i, s in enumerate(scores) if isinstance(s, dict) and _fit(s) and i < len(drafts)]
            win = ok[0] if ok else 0
        name, best = drafts[win]
        total = {int(s.get("draft", 0)): sum(float(v) for k, v in s.items() if k != "draft" and isinstance(v, (int, float)))
                 for s in scores if isinstance(s, dict)}
        log(f"Writers' room: {len(drafts)} {label} drafts ({', '.join(n for n, _ in drafts)}); judge picked "
            f"{name} (scores {total}): {j.get('why', '')}")
        if j.get("improve"):
            best["_improve"] = [str(x) for x in j["improve"]][:3]
        return best
    except Exception as e:  # noqa: BLE001
        log(f"Writers' room judge unavailable ({str(e)[:120]}); using the first draft")
        return drafts[0][1]


def _brief(d: dict) -> dict:
    """Just what the judge needs: the words, not the picture plans."""
    keys = ("hook_text", "title", "topic", "sentences", "part1", "part2")
    out = {k: d[k] for k in keys if k in d}
    for k in ("sentences",):
        if k in out:
            out[k] = [s.get("text", s) if isinstance(s, dict) else s for s in out[k]]
    for k in ("part1", "part2"):
        if isinstance(out.get(k), dict):
            out[k] = {"hook_text": out[k].get("hook_text"),
                      "sentences": [s.get("text", s) if isinstance(s, dict) else s for s in out[k].get("sentences", [])]}
    return out
