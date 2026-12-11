"""Plan the next videos ahead of time so Hamid's laptop can animate their shots overnight.

"--mode plan" (daily, early evening Sydney time, right after Gemini's free quota resets) writes the next
standalone and TikTok scripts exactly as the posting runs would, stores them in state "planned", and
stores a "laptop_job": every shot's picture prompt, motion prompt and clip length. The laptop
(D:\\NoggixStudio\\nightly.ps1) reads it from main, draws and animates the shots with Wan 2.2 and pushes
the clips to the "laptop" branch; the posting runs then use the planned script and the clips (src/laptop.py).
If the laptop is off, the posting runs simply use the planned scripts with animated pictures."""
import datetime as dt
import math

from . import laptop, scratch, tiktok
from .common import State, log

VOICE = {"speaker": "Aiden", "instruct": (
    "A warm, natural male storyteller narrating a true story short, like a great documentary narrator talking "
    "to one friend. Relaxed, conversational and clear, at a steady, unhurried pace; real human rhythm with "
    "small natural pauses at commas and full stops, curiosity and quiet intensity on the surprising parts, "
    "never theatrical, never rushed, never robotic.")}

CAMERA_MOVES = {"close-up": "slow push in", "medium": "gentle handheld drift", "extreme wide": "sweeping aerial fly-through",
                "wide": "steady dolly forward", "low angle": "slow upward tilt", "top-down": "slow overhead rotation"}


def _frames(words: str) -> int:
    sec = max(len(str(words).split()) / 2.2 + 0.5, 2.0)
    return min(int(math.ceil((max(sec * 16 + 4, 37) - 1) / 4) * 4 + 1), 69)


def shots_for(idea: dict, cfg: dict) -> list[dict]:
    style = scratch._style(cfg, idea.get("topic", ""))
    out = []
    for s in idea.get("sentences") or []:
        for sh in (s.get("shots") or [])[:3]:
            if not isinstance(sh, dict) or not sh.get("scene"):
                continue
            words = str(sh.get("words") or s.get("text", ""))
            cam = CAMERA_MOVES.get(str(sh.get("camera", "")), "gentle camera motion")
            out.append({"key": laptop.key(sh["scene"]), "words": words,
                        "picture": scratch._picture_prompt(cfg, sh, words, style),
                        "motion": (f"{style.split('.')[0]}. {sh['scene']}. The scene comes alive with natural, lively "
                                   f"motion: people walk, move, gesture and react, cloth and hair sway, smoke and light drift, "
                                   f"birds fly. The camera keeps moving the whole time: {cam}. Never a still frame. "
                                   f"Smooth and cinematic, no text."),
                        "frames": _frames(words), "seed": 4100 + len(out)})
    return out


def plan(cfg: dict, state: State) -> list[str]:
    report = []
    planned = state.data.setdefault("planned", {})
    today = dt.datetime.utcnow().isoformat(timespec="minutes")
    # standalone: Part 2 of a two-parter is already written; otherwise write what make() would write
    if state.data.get("part2_pending"):
        std = {"kind": "part2", "idea": state.data["part2_pending"]["idea"]}
    elif planned.get("standalone"):
        std = planned["standalone"]
    else:
        std = scratch.plan_standalone(cfg, state)
        std["date"] = today
        planned["standalone"] = std
    report.append(f"standalone ({std['kind']}): {(std.get('idea') or {}).get('title', '')}")
    if cfg.get("tiktok", {}).get("enabled", True) and not planned.get("tiktok"):
        planned["tiktok"] = {"idea": tiktok.write(cfg, state), "date": today}
    if planned.get("tiktok"):
        report.append(f"tiktok: {planned['tiktok']['idea'].get('title', '')}")
    videos = [{"name": "standalone", "shots": shots_for(std["idea"], cfg)}]
    if planned.get("tiktok"):
        videos.append({"name": "tiktok", "shots": shots_for(planned["tiktok"]["idea"], tiktok._cfg(cfg))})
    narration = []
    for name, idea in (("standalone", std["idea"]), ("tiktok", (planned.get("tiktok") or {}).get("idea"))):
        if idea:      # exactly the text scratch.build() speaks, so the laptop's recording matches it
            text = " ".join(str(s["text"]).strip() for s in idea["sentences"] if str(s.get("text", "")).strip())
            narration.append({"name": name, "key": laptop.key(text), "text": text})
    state.data["laptop_job"] = {"date": today, "width": 544, "height": 960, "videos": videos,
                                "voice": VOICE, "narration": narration}
    n = sum(len(v["shots"]) for v in videos)
    report.append(f"laptop job: {n} shots")
    log("Planned: " + "; ".join(report))
    return report
