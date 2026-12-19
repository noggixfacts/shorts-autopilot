"""Original background music, composed for each video (no licences, no copyright claims).

1. choose(): the mood is picked to fit the video: what the story is (series episode, mystery,
   science wonder, history, a two-part cliffhanger...), how the pictures look (the art style) and how
   the voice is directed (calm storyteller, tense astronaut...). An AI picks from a fixed menu of
   moods; simple rules are the fallback.
2. make(): the bed is synthesised for the exact length of the video, in that mood's key, scale,
   tempo and instruments, following the story's shape: soft under the hook, building to the reveal,
   and either resolving on the last chord or, for cliffhangers, hanging on an unresolved one.
3. The renderer mixes it low and ducks it under the voice (src/render.py).
"""
from __future__ import annotations

import json
import subprocess
import wave
from pathlib import Path

import numpy as np

from .common import log

SR = 22050

# scale intervals (semitones from the root)
SCALES = {
    "major": [0, 2, 4, 5, 7, 9, 11], "minor": [0, 2, 3, 5, 7, 8, 10], "dorian": [0, 2, 3, 5, 7, 9, 10],
    "lydian": [0, 2, 4, 6, 7, 9, 11], "phrygian": [0, 1, 3, 5, 7, 8, 10], "mixolydian": [0, 2, 4, 5, 7, 9, 10],
}

# mood -> how it is played. progression = scale degrees (0-based) of each chord, two bars each
MOODS = {
    "mystery": dict(scale="minor", root=50, bpm=68, prog=[0, 5, 2, 6], pad=0.55, bright=3, arp=None,
                    pluck=0.35, pulse=0.0, bass=0.5, desc="dark, curious, a puzzle unfolding (history mysteries, unsolved cases)"),
    "wonder": dict(scale="lydian", root=53, bpm=78, prog=[0, 4, 5, 3], pad=0.6, bright=5, arp="eighths",
                   pluck=0.0, pulse=0.0, bass=0.35, desc="bright, airy, awe at nature, space and science"),
    "tension": dict(scale="phrygian", root=45, bpm=92, prog=[0, 1, 0, 6], pad=0.5, bright=2, arp=None,
                    pluck=0.2, pulse=0.55, bass=0.6, desc="suspense, danger, a ticking clock (survival, thrillers, cliffhangers)"),
    "playful": dict(scale="major", root=55, bpm=108, prog=[0, 3, 4, 0], pad=0.35, bright=4, arp="sixteenths",
                    pluck=0.0, pulse=0.25, bass=0.4, desc="light, funny, quirky everyday facts and oddities"),
    "epic": dict(scale="dorian", root=45, bpm=72, prog=[0, 6, 5, 6], pad=0.75, bright=4, arp="eighths",
                 pluck=0.0, pulse=0.35, bass=0.65, desc="grand, heroic, huge scale (engineering feats, records, history's turning points)"),
    "warm": dict(scale="major", root=52, bpm=74, prog=[0, 5, 3, 4], pad=0.45, bright=3, arp=None,
                 pluck=0.45, pulse=0.0, bass=0.4, desc="gentle, human, heartfelt (kindness, animals, human stories)"),
    "eerie": dict(scale="minor", root=47, bpm=60, prog=[0, 1, 5, 0], pad=0.6, bright=2, arp=None,
                  pluck=0.25, pulse=0.0, bass=0.55, desc="spooky, unsettling, strange phenomena (creepy places, the unexplained)"),
}

CHOOSE = """Pick the background music mood for a short vertical video so it matches the pictures, the story
and the narrator. Video kind: {kind}. Title: {title}. Art style of the pictures: {style}.
Narrator direction: {voice}. Ending: {ending}.
Script: {text}

Match the subject's emotional weight first: real suffering, illness, death or danger is never "playful";
keep the music under the story's feeling, not its jokes. Then fit the look of the pictures and the voice.
Moods: {menu}
Return JSON only: {{"mood": "<one of {names}>", "why": "<one short sentence>"}}"""


def choose(cfg: dict, kind: str, title: str, text: str, style: str = "", voice: str = "",
           cliffhanger: bool = False) -> str:
    m = cfg.get("music") or {}
    if not m.get("enabled", True):
        return ""
    names = list(MOODS)
    try:
        from . import llm
        r = llm.ask_json(CHOOSE.format(kind=kind, title=title, style=style[:200] or "cartoon", voice=voice[:250] or "storyteller",
                                       ending="cliffhanger (unresolved)" if cliffhanger else "a satisfying payoff",
                                       text=text[:1500], menu="; ".join(f"{k}: {v['desc']}" for k, v in MOODS.items()),
                                       names=", ".join(names)), cfg, temperature=0.3)
        mood = str(r.get("mood", "")).strip().lower()
        if mood in MOODS:
            log(f"Music: {mood} ({r.get('why', '')})")
            return mood
    except Exception as e:  # noqa: BLE001
        log(f"Music choice by AI unavailable ({str(e)[:80]}); using rules")
    t = f"{title} {text}".lower()
    rules = [("tension", ("alone", "danger", "air", "storm", "oxygen", "escape", "trapped", "alarm", "minutes left")),
             ("eerie", ("ghost", "haunted", "creepy", "strange", "unexplained", "vanished", "cursed")),
             ("mystery", ("mystery", "secret", "nobody knows", "unsolved", "disappeared", "plague", "why did")),
             ("epic", ("largest", "biggest", "tallest", "empire", "built", "engineer", "record")),
             ("playful", ("funny", "weird", "cat", "dog", "accidentally", "invented", "food")),
             ("wonder", ("space", "planet", "star", "ocean", "brain", "universe", "light"))]
    mood = "tension" if kind == "story" else next((k for k, words in rules if any(w in t for w in words)), "wonder")
    log(f"Music: {mood} (rules)")
    return mood


def _midi(n: float) -> float:
    return 440.0 * 2 ** ((n - 69) / 12)


def _tone(freq: float, n: int, harmonics: int, detune: float = 0.0) -> np.ndarray:
    t = np.arange(n) / SR
    out = np.zeros(n)
    for h in range(1, harmonics + 1):
        for d in ((-detune, detune) if detune else (0.0,)):
            out += np.sin(2 * np.pi * freq * h * (1 + d) * t + h * 0.7) / (h ** 1.3)
    return out


def _env(n: int, attack: float, release: float) -> np.ndarray:
    e = np.ones(n)
    a, r = min(int(attack * SR), n // 2), min(int(release * SR), n // 2)
    if a:
        e[:a] = np.linspace(0, 1, a)
    if r:
        e[-r:] = np.linspace(1, 0, r)
    return e


def _reverb(x: np.ndarray, seconds: float = 2.2, wet: float = 0.35) -> np.ndarray:
    n = int(seconds * SR)
    rng = np.random.default_rng(7)
    ir = rng.standard_normal(n) * np.exp(-np.linspace(0, 7, n))
    ir[0] = 0
    size = 1 << int(np.ceil(np.log2(len(x) + n)))
    y = np.fft.irfft(np.fft.rfft(x, size) * np.fft.rfft(ir, size), size)[: len(x)]
    y /= (np.max(np.abs(y)) + 1e-9)
    return (1 - wet) * x / (np.max(np.abs(x)) + 1e-9) + wet * y


def make(mood: str, seconds: float, out: Path, cliffhanger: bool = False, seed: int = 0) -> Path | None:
    """Compose and render a bed of `seconds` in `mood` to an mp3 at a fixed quiet loudness."""
    p = MOODS.get(mood)
    if not p or seconds < 3:
        return None
    rng = np.random.default_rng(seed)
    n = int(seconds * SR)
    beat = 60.0 / p["bpm"]
    chord_len = 8 * beat                       # two bars per chord
    sc = SCALES[p["scale"]]
    root = p["root"]
    deg = lambda d: root + sc[d % 7] + 12 * (d // 7)  # noqa: E731

    mix = np.zeros(n)
    k, start = 0, 0.0
    while start < seconds:
        d = p["prog"][k % len(p["prog"])]
        last = start + chord_len >= seconds
        notes = [deg(d), deg(d + 2), deg(d + 4), deg(d + 7)]
        if last and cliffhanger:                # end hanging: suspended, unresolved chord
            notes = [deg(d), deg(d + 1), deg(d + 4), deg(d + 8)]
        elif last:                              # end resolved on the home chord
            notes = [deg(0), deg(2), deg(4), deg(7)]
        a, b = int(start * SR), min(int((start + chord_len + 0.8) * SR), n)
        seg = b - a
        pad = sum(_tone(_midi(x), seg, p["bright"], 0.003) for x in notes[:3]) + 0.5 * _tone(_midi(notes[3]), seg, 2, 0.002)
        mix[a:b] += p["pad"] * pad * _env(seg, 1.2, 1.0) / 4
        if p["bass"]:
            bass = _tone(_midi(deg(d) - 12), seg, 2)
            mix[a:b] += p["bass"] * 0.6 * bass * _env(seg, 0.4, 0.8)
        # melodic layer: arpeggio or sparse plucks on scale notes
        steps = {"eighths": 0.5, "sixteenths": 0.25}.get(p["arp"] or "", 0)
        tpos = start
        while steps and tpos < start + chord_len and tpos < seconds:
            note = notes[int(round((tpos - start) / (beat * steps))) % 3] + 12
            i, ln = int(tpos * SR), int(min(beat * steps * 2.5, 1.2) * SR)
            j = min(i + ln, n)
            tone = _tone(_midi(note), j - i, 3) * np.exp(-np.linspace(0, 6, j - i))
            mix[i:j] += 0.22 * tone
            tpos += beat * steps
        if p["pluck"]:
            for _ in range(int(chord_len / beat / 2)):
                tp = start + rng.uniform(0, chord_len)
                if tp >= seconds:
                    continue
                note = deg(d + int(rng.integers(0, 7))) + 12
                i = int(tp * SR)
                j = min(i + int(1.6 * SR), n)
                mix[i:j] += p["pluck"] * 0.5 * _tone(_midi(note), j - i, 4) * np.exp(-np.linspace(0, 5, j - i))
        if p["pulse"]:                          # a soft low heartbeat / ticking pulse
            tp = start
            while tp < start + chord_len and tp < seconds:
                i = int(tp * SR)
                j = min(i + int(0.35 * SR), n)
                tt = np.arange(j - i) / SR
                thump = np.sin(2 * np.pi * (55 + 60 * np.exp(-tt * 30)) * tt) * np.exp(-tt * 12)
                mix[i:j] += p["pulse"] * 0.9 * thump
                tp += beat
        start += chord_len
        k += 1

    # the story's shape: softer under the hook, build towards the reveal, gentle end
    t = np.linspace(0, 1, n)
    shape = 0.55 + 0.45 * np.clip((t - 0.05) / 0.65, 0, 1)
    if cliffhanger:
        shape *= 1 + 0.25 * np.clip((t - 0.85) / 0.15, 0, 1)
    mix *= shape * _env(n, 1.0, 1.6 if not cliffhanger else 0.6)
    mix = _reverb(mix)
    mix = np.tanh(1.2 * mix / (np.max(np.abs(mix)) + 1e-9))   # gentle limiting
    wav = out.with_suffix(".music.wav")
    with wave.open(str(wav), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((mix * 0.9 * 32767).astype(np.int16).tobytes())
    # a fixed, quiet loudness so the voice always sits well on top
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(wav), "-af", "loudnorm=I=-30:TP=-6:LRA=7,lowpass=f=7000",
                    "-ar", "44100", "-ac", "2", "-c:a", "libmp3lame", "-b:a", "160k", str(out)], check=True)
    wav.unlink(missing_ok=True)
    return out


def for_video(cfg: dict, kind: str, title: str, sentences: list, seconds: float, out: Path,
              style: str = "", voice: str = "", cliffhanger: bool = False, seed: int = 0,
              mood: str = "") -> Path | None:
    """Pick the mood (or keep the given one, e.g. Part 1's for its Part 2) and compose the bed;
    None (no music) on any problem."""
    try:
        if not (cfg.get("music") or {}).get("enabled", True):
            return None
        text = " ".join(str(s.get("text", s)) if isinstance(s, dict) else str(s) for s in sentences)
        if mood in MOODS:
            log(f"Music: {mood} (same as Part 1)")
        else:
            mood = choose(cfg, kind, title, text, style, voice, cliffhanger)
        return make(mood, seconds, out.with_name(f"music-{mood}.mp3"), cliffhanger, seed) if mood else None
    except Exception as e:  # noqa: BLE001
        log(f"Music skipped: {e}")
        return None


if __name__ == "__main__":       # python -m src.music <mood> <seconds> <out.mp3> [cliff]
    import sys
    print(json.dumps(str(make(sys.argv[1], float(sys.argv[2]), Path(sys.argv[3]), len(sys.argv) > 4))))
