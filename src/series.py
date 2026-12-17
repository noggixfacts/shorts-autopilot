"""A new 7-episode series every week.

Each series runs for one week (config story.episodes_per_series, default 7). When the current one has
posted its last episode, the next planning (or episode) run writes a brand-new series bible with the
writers' room (several free AIs pitch, a judge picks), saves it as series/auto/<date>-<slug>.yaml and
makes it current (state "series_current"). Its cast picture is drawn on first use (story.character_reference).
"""
import datetime as dt
from pathlib import Path

import yaml

from . import hooks, writers
from .common import ROOT, State, log, slug

PITCH = """You create the weekly short-video story series for the faceless channel "{channel}" ({niche}).
Each series is exactly 7 episodes, one per day, each 40 to 50 seconds of first-person narration over
AI-animated 3D cartoon video. It must be impossible to stop watching: viewers should NEED the next part.

{viral}

WHAT THE SERIES NEEDS
- A premise a stranger understands in the first 2 seconds, with a ticking clock or a nightly ritual,
  and one burning question that is only answered in episode 7.
- A hero people care about (first-person narrator) and at most ONE companion (an animal, small robot or
  creature works best). At most 2 more side characters who appear rarely.
- Every episode weaves in ONE real, well-established, surprising fact (nature, science, history, space,
  the human body, animals, the sea, weather...) that matters to the plot.
- Settings and actions that animate beautifully: weather, water, light, fire, fog, motion, wild places.
- Escalation every episode, a big reveal in episode 4, a gut-punch twist in episode 6, and a finale that
  resolves the main mystery satisfyingly and ends with one last eerie or funny twist.
- Totally different from these recent series (new genre, place, era and hero): {past}
- Family-friendly (no gore, nobody dies on screen), original (never reference existing films, books,
  games or characters), no real living people, no politics, religion, health or money advice.

Return JSON only:
{{"title": "2-4 word title", "short_name": "TITLE IN CAPS",
  "logline": "3-4 sentences",
  "mysteries": "the season's mysteries and exactly which episode answers each",
  "narration": "first person present tense; how each episode opens (the shock itself first; any time, day or count marker comes after it, never as the opening words) and the voice",
  "characters": {{"key": "full visual description: age, skin, hair, eyes, exact outfit colours (for an illustrator)"}},
  "ref_characters": ["hero key", "companion key"],
  "reference_scene": "a full-body line-up of the hero and companion facing the camera, clear faces, simple background",
  "aliases": {{"key": ["name", "role word"]}},
  "world": "World: one sentence describing the place for every picture",
  "setting": "2 sentences",
  "style": "3D animated film style, cinematic lighting, <palette>, rich detail, expressive characters, vertical 9:16 composition",
  "recap_example": "a one-line recap a character would say",
  "voice": "female or male (the narrator's voice)",
  "episodes": ["7 strings, each: COLD OPEN: '<first line>' STORY: ... FACT: ... CLIFFHANGER: ... (episode 7: FINALE ... TWIST: ...)"]}}"""


def current_path(cfg: dict, state: State) -> str:
    cur = (state.data.get("series_current") or {}).get("bible")
    return cur if cur and (ROOT / cur).exists() else cfg.get("story", {}).get("bible", "series/signal_from_tomorrow.yaml")


def use_current(cfg: dict, state: State) -> None:
    cfg.setdefault("story", {})["bible"] = current_path(cfg, state)


def _done(cfg: dict, state: State) -> bool:
    b = yaml.safe_load((ROOT / current_path(cfg, state)).read_text(encoding="utf-8"))
    per = int(cfg.get("story", {}).get("episodes_per_series", 7))
    n = int(state.data.get("story", {}).get(slug(b["title"]), {}).get("episode", 0))
    return n >= min(per, len(b.get("episodes") or [per]))


def rotate_if_done(cfg: dict, state: State) -> bool:
    """Start next week's series once the current one has posted its last episode."""
    use_current(cfg, state)
    if not _done(cfg, state):
        return False
    hist = state.data.setdefault("series_history", [])
    old = yaml.safe_load((ROOT / current_path(cfg, state)).read_text(encoding="utf-8"))["title"]
    if old not in hist:
        hist.append(old)
    # a series already written and approved (story.next_series) runs before the writers pitch a new one
    for path in cfg.get("story", {}).get("next_series") or []:
        try:
            nb = yaml.safe_load((ROOT / path).read_text(encoding="utf-8"))
        except Exception as e:  # noqa: BLE001
            log(f"Queued series {path} unreadable ({e})"); continue
        if nb.get("title") in hist or nb.get("title") == old:
            continue
        state.data["series_current"] = {"bible": path, "started": dt.datetime.utcnow().isoformat(timespec="minutes")}
        state.data.get("planned", {}).pop("episode", None)
        use_current(cfg, state)
        log(f"New weekly series (queued): {nb['title']} ({path})")
        return True
    ch = cfg["channel"]
    prompt = PITCH.format(channel=ch.get("name", "our channel"), niche=ch.get("niche", "fascinating facts"),
                          viral=hooks.VIRAL_RULES, past=", ".join(hist[-8:]) or "none yet")

    def valid(d):
        chars = d.get("characters") or {}
        return (len(d.get("episodes") or []) == 7 and 1 <= len(chars) <= 5 and d.get("title")
                and all(k in chars for k in d.get("ref_characters") or []) and d.get("style"))

    b = writers.best_of(prompt, cfg, valid, label="series")
    b.pop("_improve", None)
    b["weekly"] = True
    b["rules"] = ["Every episode is 90 to 120 words and uses exactly ONE real, well-established fact, woven into the story.",
                  "Never invent numbers or claim fake science. If unsure, keep the fact general.",
                  "Answer at most one small question per episode and open a bigger one, until the finale.",
                  "Keep it family-friendly. No gore. Nobody dies on screen.",
                  "It is an original story; never reference existing films, books or characters."]
    b["ref_characters"] = list(b.get("ref_characters") or list(b["characters"])[:2])[:2]
    path = f"series/auto/{dt.datetime.utcnow():%Y%m%d}-{slug(b['title'])}.yaml"
    p = ROOT / path
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(yaml.safe_dump(b, allow_unicode=True, sort_keys=False, width=110), encoding="utf-8")
    try:
        from . import host
        host.save_file(p, path, f"New weekly series: {b['title']} [skip ci]")
    except Exception as e:  # noqa: BLE001
        log(f"New series bible not saved to the repo: {e}")
    state.data["series_current"] = {"bible": path, "started": dt.datetime.utcnow().isoformat(timespec="minutes")}
    state.data.get("planned", {}).pop("episode", None)
    use_current(cfg, state)
    log(f"New weekly series: {b['title']} ({path})")
    return True
