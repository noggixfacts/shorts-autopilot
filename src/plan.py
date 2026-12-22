"""Plan the next videos ahead of time so Hamid's laptop can animate their shots overnight.

"--mode plan" (daily 08:31 UTC = 7:31 pm Melbourne, right after Gemini's free quota resets) writes the next
standalone and TikTok scripts exactly as the posting runs would, stores them in state "planned", and
stores a "laptop_job": every shot's picture prompt, motion prompt and clip length. The laptop
(D:\\NoggixStudio\\nightly.ps1) reads it from main, draws and animates the shots with Wan 2.2 and pushes
the clips to the "laptop" branch; the posting runs then use the planned script and the clips (src/laptop.py).
If the laptop is off, the posting runs simply use the planned scripts with animated pictures."""
import datetime as dt
import math
import re

from . import laptop, scratch, story, tiktok
from .common import State, log, slug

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


PEOPLE = re.compile(r"\b(person|people|man|men|woman|women|boy|girl|child(ren)?|kids?|crowd|workers?|"
                    r"scientists?|engineers?|divers?|sailors?|drivers?|pilots?|doctors?|family|players?|students?|"
                    r"astronauts?|someone|he|she|his|her|they|hands?|face|fingers?)\b", re.I)


def motion_prompt(style: str, scene: str, cam: str, who: list[str] | None = None) -> str:
    """What the laptop's video model (Wan 2.2) is told to animate. It adds whatever the words ask for,
    so it is only ever asked to move what is already in the picture. The old wording ("people walk,
    move, gesture...", "birds fly") filled empty landscapes with crowds and made the cat and Ivy melt
    into one creature (Signal from Tomorrow ep 1)."""
    if who:
        names = " and ".join(who)
        one = len(who) == 1 and not who[0].startswith("the people")
        body = (f"{names} {'is' if one else 'are'} the only {'figure' if one else 'figures'} in this shot from start "
                f"to end; nobody else appears, enters or walks in. {'It stays' if one else 'Each stays'} one separate, "
                f"whole body with exactly the same face, shape and clothes, moving naturally and realistically "
                f"as described; hair, clothes and surroundings move with the wind and light.")
    else:
        body = ("An empty, deserted place: only nature, light and objects move (water, waves, wind, rain, clouds, "
                "smoke, flames, glowing lights and shadows); the place and every object keep their shape.")
    return (f"{style}. {scene}. {body} The camera keeps moving the whole time: {cam}. "
            f"Smooth and cinematic, no text.")


def veo_prompt(style: str, scene: str, cam: str, frames: int, cast: list[str] | None = None) -> str:
    """A self-contained prompt for Google Veo (Gemini app or Flow), for Hamid to paste by hand. The laptop
    lists these each night in D:\\NoggixStudio\\inbox; a clip saved there replaces the laptop's own clip."""
    secs = max(4, min(8, round(frames / 16 + 1)))
    style = " ".join(str(style).split()).rstrip(". ")
    who = (" Characters (draw them exactly like this): " + " | ".join(cast) + ". Nobody else appears."
           if cast else " An empty place with no people or animals unless the scene names them.")
    return (f"{style}. {scene}.{who} Camera: {cam}. Vertical 9:16 video, {secs} seconds, cinematic and "
            f"smooth, every character an original design. No text, no captions, no logos, no speech, no music.")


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
                        "motion": motion_prompt(style.split('.')[0], sh["scene"], cam,
                                                ["the people already in the picture"] if PEOPLE.search(sh["scene"])
                                                else None),
                        "frames": _frames(words), "seed": 4100 + len(out),
                        "veo": veo_prompt(style, sh["scene"], cam, _frames(words))})
    return out


def _plan_episode(cfg: dict, state: State, planned: dict, today: str, report: list) -> dict | None:
    """Write the next series episode and draw each shot's first frame now (Cloudflare, from the character
    reference, so the cast stays consistent); the laptop animates those frames overnight."""
    import tempfile
    from pathlib import Path
    from . import host
    from . import series
    series.rotate_if_done(cfg, state)               # last week's series finished: write a new one
    b = story._bible(cfg)
    key = slug(b["title"])
    n = int(state.data.get("story", {}).get(key, {}).get("episode", 0)) + 1
    pl = planned.get("episode")
    if not (pl and pl.get("n") == n and pl.get("series") == key):
        res = story.make(cfg, state, None)          # script only
        pl = {"n": res["n"], "ep": res["ep"], "series": key, "date": today}
        planned["episode"] = pl
    report.append(f"episode {n}: {pl['ep'].get('episode_title', '')}")
    if pl.get("frames"):
        frames = pl["frames"]
    else:
        ref = story.character_reference(b, cfg)
        tmp = Path(tempfile.mkdtemp())
        files, frames = [], {}
        day = dt.datetime.utcnow().strftime("%Y%m%d")
        for i, (shot, line) in enumerate(story.shots_of(pl["ep"])):
            k = laptop.key(shot["scene"])
            pic = story.draw_shot(b, n, shot, line, cfg, ref, 7000 + n * 50 + i)
            if pic:
                f = tmp / f"{day}-plan-{k}.png"
                f.write_bytes(pic)
                files.append(f)
                frames[k] = f.name
        if files:
            host.publish(files, cfg)
        pl["frames"] = frames
        log(f"Planned episode {n}: {len(frames)} first frames drawn for the laptop")
    style = str(b.get("style", "")).split(",")[0].strip()
    shots = []
    for i, (shot, line) in enumerate(story.shots_of(pl["ep"])):
        k = laptop.key(shot["scene"])
        if k not in frames:
            continue
        cam = CAMERA_MOVES.get(str(shot.get("camera", "")), "gentle camera motion")
        cast = [" ".join(str(b["characters"].get(c, c)).split()) for c in story.shot_cast(b, pl["n"], shot)]
        shots.append({"key": k, "words": line, "image": frames[k], "frames": _frames(line), "seed": 6100 + i,
                      "motion": motion_prompt(style, story.clean_scene(shot["scene"]), cam,
                                              story.shot_names(b, pl["n"], shot)),
                      "veo": veo_prompt(str(b.get("style", style)), story.clean_scene(shot["scene"]), cam,
                                        _frames(line), cast)})
    return {"name": "episode", "shots": shots} if shots else None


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
        tt = shots_for(planned["tiktok"]["idea"], tiktok._cfg(cfg))
        for sh in tt:                      # the TikTok has ~30 shots: shorter clips (looped smoothly when
            sh["frames"] = min(sh["frames"], 41)   # posted) let all three videos finish in one night
        videos.append({"name": "tiktok", "shots": tt})
    try:
        ep_video = (_plan_episode(cfg, state, planned, today, report)
                    if cfg.get("story", {}).get("enabled", True) else None)
    except Exception as e:  # noqa: BLE001
        log(f"Episode planning failed ({e}); the episode run will write and draw it as before")
        ep_video = None
    if ep_video:
        videos.append(ep_video)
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
