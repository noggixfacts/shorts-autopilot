"""Daily story series: one new episode per day with recurring AI-drawn characters.

Script: Gemini writes the next episode from the story bible plus recaps of earlier episodes.
Pictures: Cloudflare Workers AI (free daily allowance, CF_ACCOUNT_ID + CF_API_TOKEN), then
Pollinations (POLLINATIONS_TOKEN), then Gemini images. No real footage: if too few pictures can be
drawn, the episode is postponed and the run makes a standalone video instead.
Each picture is animated by motion.py (depth parallax camera, punch-in cuts, dust/stars/flicker
effects) so it moves like video; a plain slow zoom is the fallback.
"""
from __future__ import annotations

import base64
import datetime as dt
import json
import os
import re
import time
import urllib.parse
from pathlib import Path

import requests
import yaml

from . import captions, hooks, laptop, llm, motion, music, render, tts, writers
from .common import ROOT, State, duration, log, run, slug

GEMINI = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
LOOK = "eq=contrast=1.06:saturation=1.08,colorbalance=rm=0.04:bm=-0.03,noise=alls=5:allf=t,vignette=PI/5"

PROMPT = """You write a serialized short-form story for the faceless channel {channel}.
Story bible:
{bible}

Write EPISODE {n} now.
This episode's planned beat: {beat}
Story so far (most recent last):
{recaps}
Last time marker mentioned (sol or time): {sol}

{viral}
(For a series episode the "payoff" is a small reveal mid-episode and the ending is a cliffhanger that
makes the viewer follow for the next part.)

Rules (these follow how the most-followed short-form series are written):
- Follow the narration style, mysteries and rules in the bible exactly. Replace {{next}} with {next}.
- 115 to 140 words in total, 10 to 13 short spoken sentences (about 50 to 60 seconds). Stick to this episode's planned beat;
  never use events, characters or answers planned for later episodes.
- COLD OPEN, sentence 1 (first 2 seconds): the impossible or dangerous thing happening to the hero RIGHT NOW,
  in plain words a stranger with no backstory understands at once, under 12 words ("My dead radio just said my
  name.", not "3:07 a.m. Grandpa heard it too."). Never open on a time, date or place: a time marker from the
  bible comes later in sentence 1 or in sentence 2. {open_rule}
- FIRST SHOT: the most startling picture of the whole episode, already in mid-action, with the hero's shocked
  face or the impossible thing filling the frame. Never scenery, a building, a lamp, a clock, a gauge or an
  object that needs explaining.
- {recap_rule}
- Escalate fast: every sentence raises the stakes or the mystery. Put ONE clear reversal (good news
  turns bad, or a discovery changes the picture) around the middle, then a ticking clock (something
  must happen before a time, tide, battery or air runs out) so the second half races. Include one short
  quoted line from another character or the radio. No filler, no scenery chatter.
- Exactly one real, well-established science fact, explained simply inside the story, never as a lecture.
- Make viewers care: one honest feeling from the hero and one small warm or funny companion moment.
- Anchor it in specifics: one concrete sensory detail per beat (the smell of salt, the cold of the radio's
  metal, a sound) makes it feel real; one real detail beats ten adjectives. One emotional goal per episode.
- CLIFFHANGER: the second-to-last sentence is the cliffhanger from the planned beat (reveal, threat,
  revelation or decision), cut ONE beat before the answer, short and punchy (under 10 words), and it
  must spell out what makes it shocking (e.g. "Fresh footprints outside. Not mine." rather than just
  "Footprints outside."). {closing}
- Never answer the cliffhanger or a main mystery early; open a bigger question than you close.
- For EVERY sentence give "shots": the pictures shown while that sentence is spoken. Use 1 shot
  for a sentence under 6 words, 2 shots for 6 to 12 words and 3 shots for longer ones (a new
  picture about every 2 seconds, so the video never sits still).
  Each shot must show EXACTLY what is being said at that moment, literally: the event, object or
  action in the words (a huge wave hitting rocks, a glowing radio dial, a ship in fog, frost on a
  window), not a generic pose. Give each shot:
  "words": the exact words of the sentence this shot covers (the shots of a sentence together
           cover the whole sentence, in order),
  "scene": one concrete picture for an illustrator (where, what happens, mood, lighting),
  "camera": one of extreme close-up, close-up, medium, wide, extreme wide, over-the-shoulder,
            low angle, top-down, insert (an object or screen, no people),
  "characters": the character keys visible (from: {keys}); [] for shots with no character,
  "fx": moving effects that fit the shot, from: dust, storm, stars, flicker, alarm, smoke, sparks
        ([] if none fit; e.g. a dust storm = storm, a night sky = stars, failing power = flicker).
  Vary the camera and location from shot to shot; never repeat a composition. At least a third of
  all shots must have no characters (objects, landscape, events, close-ups of equipment), but the
  lead character is in at least half of all shots, and the outside of the main building or place
  (e.g. the lighthouse seen from outside) is in at most 2 shots per episode. Each character appears
  at most once per shot (never two copies of the lead), animals stay clearly animals, and no other
  people appear unless the scene names them. Always call a character by name in the scene and list the key in
  "characters" (never "the stranger", "the man" or "someone"). At most 2 shots show two people together; show a
  conversation as separate close-ups, one person per shot.
  Characters are always DOING the action in the words (running, kneeling, fixing, shielding
  their face), never just standing and posing. {shot_rules}
  Every shot will become a moving AI video clip: describe motion that can happen in about 3 seconds
  (waves crashing, hair and coat blowing, a light sweeping, someone turning or reaching).
  No text or writing in any picture. Never show writing: no calendars, clocks with numbers, signs, letters, documents, newspapers, books with pages, labelled maps, charts or screens with words or numbers (picture models draw them as gibberish); show the idea with objects, faces, actions and places instead.

Return JSON only:
{{"episode_title": "3 to 6 words",
  "sol": 0,
  "hook_text": "on-screen hook, max 6 words",
  "sentences": [{{"text": "...", "shots": [{{"words": "...", "scene": "...", "camera": "close-up", "characters": ["{first}"], "fx": ["storm"]}}]}}],
  "fact": "the real fact used, one sentence",
  "recap": "2 sentences: what happened in this episode, for continuity",
  "title": "max 50 characters: the episode's most intriguing question or shock line, no hashtags",
  "caption": "1 line teasing the cliffhanger, then a short question viewers will want to answer in the comments (a guess or a choice, e.g. 'Would you answer the radio?')",
  "hashtags": ["3 to 5 specific hashtags without #"],
  "platform_hashtags": {{"tiktok": ["4 tags people search on TikTok, e.g. a story or science community tag like storytime, mysterytok, sciencetok"],
                         "youtube": ["2 specific tags people search on YouTube"],
                         "instagram": ["4 specific niche tags for Instagram Reels"]}}}}"""


def _bible(cfg: dict) -> dict:
    path = ROOT / cfg.get("story", {}).get("bible", "series/stranded_on_mars.yaml")
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _cast(b: dict, n: int) -> dict:
    """Characters allowed in episode n: one marked "appears from episode N" stays out of the
    script and the pictures until episode N, so a later twist is never drawn early."""
    out = {}
    for k, v in b["characters"].items():
        m = re.search(r"appears from episode (\d+)", str(v))
        if not m or n >= int(m.group(1)):
            out[k] = v
    return out


_QUOTED = re.compile(r"[\"\u201c\u2018'][^\"\u201d\u2019']{2,80}[\"\u201d\u2019']")
_PRE = (r"(?:(?:his|her|their|wall|desk|paper|wooden|old|road|street|shop|warning|handwritten|crumpled|torn|"
        r"vintage|aged|antique|ancient|yellowed|faded|dusty|giant|huge|(?:1[0-9]|20)[0-9]{2})\s+){0,3}")
_DET = r"(?:an?|the|his|her|their)\s+"
_WRITING = [
    # a "split screen showing A and B" is a layout, not a device: keep A and B (it used to become blank colour blocks)
    (re.compile(r"(?i)\bsplit[- ]screens?\b\s*(?:(?:that\s+)?(?:shows?|showing|of|with|between|comparing)\s+)?"),
     "side-by-side view of "),
    (re.compile(r"(?i)\b(screens?|displays?|monitors?|tablets?|phones?|boards?|panels?|readouts?|terminals?)\s+"
                r"(?:that\s+)?(?:shows?|showing|displays?|displaying|reads|reading|says|saying|with)\b[^.,;]*"),
     r"\1 glowing with simple coloured shapes"),
    (re.compile(r"(?i),?\s*(?:with|bearing|showing) the (?:words?|text|date|number)\b[^.,;]*"), ""),
    (re.compile(r"(?i)\b(?:" + _DET + r")?" + _PRE + r"calendars?\b(?: pages?)?"), "a flurry of blank paper pages"),
    (re.compile(r"(?i)\b(?:" + _DET + r")?" + _PRE + r"(?:newspapers?(?:\s+(?:headlines?|pages?|clippings?|front pages?))?|headlines?)\b"),
     "a rolled-up blank paper"),
    (re.compile(r"(?i)\b" + _DET + _PRE + r"signs?\b"), "a blank wooden signboard"),
    (re.compile(r"(?i)\b(?:" + _DET + r")?" + _PRE + r"(?:documents?|letters?|scrolls? with writing|book pages?)\b"),
     "a sealed envelope"),
]


def clean_scene(scene: str) -> str:
    """Take writing out of a scene before it is drawn: quoted words and things that carry text
    (calendars, signs, screens 'showing the text ...') come out as garbled letters."""
    s = _QUOTED.sub("", scene)
    for rx, repl in _WRITING:
        s = rx.sub(repl, s)
    return re.sub(r"\s{2,}", " ", s).strip()


def _first_name(b: dict, c: str) -> str:
    return str(b["characters"][c]).split(",")[0].split(" a ")[0].strip()


def _image_prompt(b: dict, scene: str, chars: list[str], camera: str = "", line: str = "", sides=()) -> str:
    """One picture prompt. The base (dome, rover, panels) is NOT added to every shot any more,
    because that made every picture look the same; the scene says where the shot is.
    The spoken line is deliberately NOT put in the prompt: quoted words get drawn as garbled text."""
    who = " ".join(f"Character: {' '.join(re.sub(r'[(]appears[^)]*[)]', '', str(b['characters'][c])).split())}."
                   for c in chars if c in b["characters"])
    if who:
        refs = " and ".join(str(b["characters"][c]).split(",")[0].split(" a ")[0] for c in _ref_chars(b)) or "the characters"
        cast = (f"{who} Only these characters appear, each exactly once; no other people. Use the reference picture only "
                f"for how {refs} look; compose a completely new shot with the camera angle, pose, "
                "place and background described in the scene.")
        for i, c in enumerate(sides, 1):     # extra reference pictures (input_image_1...), one per side character
            nm = _first_name(b, c)
            cast += (f" Image {i} shows {nm}, a completely different person from anyone in image 0: copy {nm}'s face, "
                     f"hair and clothes only from image {i} and never mix the two.")
    else:   # no reference is sent for these, so the model must not invent people
        # positive wording: listing "people, children, creatures" (even after "no") makes FLUX draw them
        cast = "An empty, deserted, uninhabited place; the scene is only the setting and its objects."
    cam = f"Camera: {camera} shot. " if camera else ""
    said = ""
    world = (str(b.get("world") or "World: the planet Mars, rust-red rocky desert, thin butterscotch sky.")).strip() + " "
    if b.get("world") and not re.search(r"(?i)wide|top-down", camera):
        world = ""      # naming the landmark in every prompt drew the lighthouse into every close-up (17 Dec 2026)
    return (f"{b['style'].strip()}. {world}{cam}Scene: {clean_scene(scene)} {said}{cast} "
            "Keep each character's design exactly consistent. Every character and creature is an original design, "
            "never an existing cartoon, film, game or brand character or mascot. "
            "Clearly stylised 3D animation, never photorealistic. "
            "Absolutely no text, letters, numbers or words "
            "anywhere, including on screens, displays and signs (screens show only simple symbols, graphs or a "
            "coloured glow). No captions or watermark.")


def _is_image(data: bytes) -> bool:
    return data[:8].startswith(b"\x89PNG") or data[:3] == b"\xff\xd8\xff" or data[8:12] == b"WEBP"


def _gemini_image(prompt: str, models: list[str], ref: bytes | None) -> bytes | None:
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not key:
        return None
    parts: list[dict] = []
    if ref:
        parts.append({"inline_data": {"mime_type": "image/png", "data": base64.b64encode(ref).decode()}})
        prompt = "Use the same characters, designs and art style as the reference image. " + prompt
    parts.append({"text": prompt})
    for model in models:
        body = {"contents": [{"parts": parts}],
                "generationConfig": {"responseModalities": ["IMAGE", "TEXT"],
                                     "imageConfig": {"aspectRatio": "9:16"}}}
        for attempt in range(3):
            try:
                r = requests.post(GEMINI.format(model=model), json=body, timeout=180,
                                  headers={"x-goog-api-key": key})
            except requests.RequestException as e:
                log(f"Image request error ({model}): {e}")
                break
            if r.status_code == 200:
                for cand in r.json().get("candidates", []):
                    for p in cand.get("content", {}).get("parts", []):
                        blob = p.get("inlineData") or p.get("inline_data")
                        if blob and blob.get("data"):
                            data = base64.b64decode(blob["data"])
                            if _is_image(data):
                                return data
                log(f"Image model {model} returned no picture")
                break
            if r.status_code in (429, 500, 503) and attempt < 2:
                time.sleep(20 * (attempt + 1))
                continue
            log(f"Image model {model} unavailable: HTTP {r.status_code} {r.text[:160]}")
            break
    return None


CF_RUN = "https://api.cloudflare.com/client/v4/accounts/{acct}/ai/run/{model}"


def _cf_decode(r: requests.Response) -> bytes | None:
    """Cloudflare returns raw image bytes or JSON with a base64 'image' (maybe inside 'result')."""
    if _is_image(r.content):
        return r.content
    try:
        j = r.json()
    except ValueError:
        return None
    img = (j.get("result") or {}).get("image") if isinstance(j.get("result"), dict) else None
    img = img or j.get("image")
    if img:
        data = base64.b64decode(img)
        return data if _is_image(data) else None
    return None


CF_OUT = False

# Paid image spending today (Workers Paid + Pollinations credit, Dec 2026). main.py points SPEND at
# state["spend"] so the count survives between the day's runs; the caps are in config.yaml "spend".
SPEND: dict = {}


def _spend_today() -> dict:
    import datetime as _dt
    day = _dt.datetime.utcnow().strftime("%Y-%m-%d")
    if SPEND.get("date") != day:
        past = dict(SPEND.get("days") or {})          # one line per finished day, for the weekly cost report
        if SPEND.get("date"):
            past[SPEND["date"]] = [SPEND.get("cf_neurons", 0), round(SPEND.get("poll_usd", 0.0), 4)]
        SPEND.clear()
        SPEND["days"] = dict(sorted(past.items())[-120:])
        SPEND.update(date=day, cf_neurons=0, poll_usd=0.0)
    return SPEND


def _cf_cost(model: str, cfg: dict) -> int:
    est = (cfg.get("spend", {}).get("cf_neurons_per_picture") or {})
    return int(next((v for k, v in est.items() if k in model), 400))


def _cf_affordable(model: str, cfg: dict) -> bool:
    cap = int(cfg.get("spend", {}).get("cf_daily_neurons", 40000))
    return _spend_today()["cf_neurons"] + _cf_cost(model, cfg) <= cap


def _cloudflare(prompt: str, seed: int, cfg: dict, ref: bytes | list[bytes] | None) -> bytes | None:
    """Cloudflare Workers AI (free daily allowance). FLUX.2 klein takes a reference picture,
    which keeps the characters looking the same; FLUX.1 schnell is the backup."""
    global CF_OUT
    acct = os.environ.get("CF_ACCOUNT_ID", "").strip()
    token = os.environ.get("CF_API_TOKEN", "").strip()
    if not (acct and token) or CF_OUT:
        return None
    head = {"Authorization": f"Bearer {token}"}
    v = cfg["video"]
    w, h = (1344, 768) if v["width"] > v["height"] else (768, 1344)     # upscaled later
    for model in cfg.get("story", {}).get("cf_models", ["@cf/black-forest-labs/flux-2-klein-4b",
                                                        "@cf/black-forest-labs/flux-1-schnell"]):
        if ref and "flux-2" not in model:   # can't take the reference: it would draw strangers as Maya/Bolt
            continue
        if not ref and any(m in model for m in cfg.get("story", {}).get("cf_ref_only", [])):
            continue                        # the dearer model is kept for character shots

        if not _cf_affordable(model, cfg):  # today's paid cap: try the cheaper model next, or stop
            log(f"Cloudflare {model}: today's spending cap reached; trying a cheaper model")
            continue
        url = CF_RUN.format(acct=acct, model=model)
        for attempt in range(2):         # the safety filter sometimes flags a harmless scene: retry once
            p = prompt if attempt == 0 else ("Family-friendly animated film still, gentle and wholesome. " + prompt)
            try:
                if "flux-2" in model:    # multipart form, optional reference images
                    files = {"prompt": (None, p[:2000]), "width": (None, str(w)), "height": (None, str(h)),
                             "seed": (None, str(seed + 17 * attempt))}
                    for k, pic in enumerate((ref if isinstance(ref, list) else [ref]) if ref else []):
                        files[f"input_image_{k}"] = (f"ref{k}.png", pic, "image/png")     # up to 4
                    r = requests.post(url, headers=head, files=files, timeout=180)
                else:                    # square output (no seed option); the centre is cropped to 9:16 later
                    r = requests.post(url, headers=head, timeout=180,
                                      json={"prompt": p[:2000] + " Subject centred, tall vertical framing.",
                                            "steps": 8})
            except requests.RequestException as e:
                log(f"Cloudflare {model} error: {e}")
                break
            if r.status_code == 200:
                data = _cf_decode(r)
                _spend_today()["cf_neurons"] += _cf_cost(model, cfg)   # charged even if the reply is unusable
                if data:
                    return data
                log(f"Cloudflare {model}: no picture in reply")
                break
            log(f"Cloudflare {model}: HTTP {r.status_code} {r.text[:160]}")
            if r.status_code == 429 and "daily free allocation" in r.text:
                CF_OUT = True            # today's free allowance is used up: stop asking until tomorrow
                log("Cloudflare free daily allowance used up (resets 00:00 UTC)")
                return None
            if not (r.status_code == 400 and "flagged" in r.text):
                break
    return None


_POLL_OUT = False


def _pollinations(prompt: str, seed: int, cfg: dict) -> bytes | None:
    token = os.environ.get("POLLINATIONS_TOKEN", "").strip()
    if not token:          # the anonymous tier is slow, off-prompt and watermarked: not good enough
        return None
    v = cfg["video"]
    global _POLL_OUT
    if _POLL_OUT:                       # free balance used up this run: go straight to the other source
        return None
    prices = cfg.get("spend", {}).get("pollinations_usd_per_picture") or {}
    cap = float(cfg.get("spend", {}).get("pollinations_daily_usd", 0.25))
    for model in cfg.get("pollinations", {}).get("models", ["zimage", "flux"]):
        price = float(prices.get(model, 0.004))
        if _spend_today()["poll_usd"] + price > cap:
            log(f"Pollinations {model}: today's spending cap reached")
            continue
        url = ("https://gen.pollinations.ai/image/" + urllib.parse.quote(prompt[:1800])
               + f"?width=768&height=1344&seed={seed}&model={model}&nologo=true&private=true&enhance=false")
        for attempt in range(2):
            try:
                r = requests.get(url, headers={"Authorization": f"Bearer {token}"}, timeout=180)
                if r.status_code == 200 and _is_image(r.content):
                    _spend_today()["poll_usd"] = round(_spend_today()["poll_usd"] + price, 4)
                    return r.content
                log(f"Pollinations {model} HTTP {r.status_code} {r.text[:120] if r.status_code != 200 else ''}")
                if r.status_code == 402 and "balance" in r.text.lower():   # today's free balance is spent
                    if model == cfg.get("pollinations", {}).get("models", ["zimage", "flux"])[-1]:
                        _POLL_OUT = True
                        log("Pollinations free balance used up for today; using Cloudflare")
                    break
                if r.status_code in (400, 401, 402, 403):     # not allowed / out of free balance: next model
                    break
            except requests.RequestException as e:
                log(f"Pollinations error: {e}")
            time.sleep(6 * (attempt + 1))
    return None


def image_segment(img: Path, seconds: float, out: Path, cfg: dict, index: int) -> Path:
    """Turn a still picture into a moving shot (slow zoom in, zoom out or pan)."""
    v = cfg["video"]
    W, H, fps = v["width"], v["height"], v["fps"]
    frames = max(round(seconds * fps), 2)
    step = 0.12 / frames
    moves = [
        (f"min(1+{step:.6f}*on,1.12)", "iw/2-(iw/zoom/2)", "ih/2-(ih/zoom/2)"),           # push in
        (f"max(1.12-{step:.6f}*on,1.0)", "iw/2-(iw/zoom/2)", "ih/2-(ih/zoom/2)"),         # pull out
        ("1.12", f"(iw-iw/zoom)*on/{frames}", "ih/2-(ih/zoom/2)"),                       # pan right
        ("1.12", f"(iw-iw/zoom)*(1-on/{frames})", "ih/2-(ih/zoom/2)"),                   # pan left
    ]
    z, x, y = moves[index % len(moves)]
    # one shared "film look" on every shot (same grade, grain and vignette) so the episode
    # feels made in one go, plus a soft fade in/out so cuts dissolve instead of jumping
    fade = min(0.25, seconds / 4)
    vf = (f"scale={W * 2}:{H * 2}:force_original_aspect_ratio=increase,crop={W * 2}:{H * 2},"
          f"zoompan=z='{z}':x='{x}':y='{y}':d={frames}:s={W}x{H}:fps={fps},setsar=1,"
          f"{LOOK},"
          + (f"fade=t=in:st=0:d={fade:.2f}:color=0x1a0d08," if index > 0 else "")   # frame one must hook at once
          + f"fade=t=out:st={max(seconds - fade, 0):.2f}:d={fade:.2f}:color=0x1a0d08")
    run(["ffmpeg", "-y", "-v", "error", "-i", str(img), "-vf", vf, "-frames:v", str(frames),
         "-an", *render.X264, str(out)])
    return out


def make_picture(prompt: str, seed: int, cfg: dict, ref: bytes | list[bytes] | None, empty_prompt: str = "") -> bytes | None:
    sc = cfg.get("story", {})
    models = sc.get("image_models", ["gemini-2.5-flash-image"])
    if ref is None:        # no character to keep consistent: Pollinations' Z-Image first (sharpest free model)
        pic = _pollinations(prompt, seed, cfg) or _cloudflare(prompt, seed, cfg, ref)
    else:                  # series shots use the character reference, which only Cloudflare's FLUX.2 takes
        # Models without the reference draw strangers (the Ep 1 drafts failed on exactly that), so:
        # another seed first (a flagged output usually clears), then the same shot with nobody in it.
        pic = _cloudflare(prompt, seed, cfg, ref) or _cloudflare(prompt, seed + 311, cfg, ref)
        if not pic and empty_prompt and not CF_OUT:
            log("Character shot not drawn with the reference; drawing the place without characters")
            pic = _pollinations(empty_prompt, seed, cfg) or _cloudflare(empty_prompt, seed, cfg, None)
        # with today's allowance used up nothing is drawn: the episode is postponed, never off-model
    if not pic and sc.get("use_gemini_images", False):   # Gemini's free plan has no image quota
        pic = _gemini_image(prompt, models, ref)
    if pic and _blank(pic):              # a near-black or empty picture reads as a gap: draw it again
        log("Picture came out blank or almost black; drawing it again")
        again = (_pollinations(prompt, seed + 97, cfg) if ref is None else _cloudflare(prompt, seed + 97, cfg, ref)) \
            or (_cloudflare(prompt, seed + 97, cfg, ref) if ref is None else None)
        if again:          # a second dark take is probably meant to be dark (night, space): keep it
            pic = again
    return pic


def _blank(data: bytes) -> bool:
    """True for a picture that is nearly black or one flat colour."""
    try:
        import cv2
        import numpy as np
        img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_GRAYSCALE)
        if img is None:
            return False
        small = cv2.resize(img, (64, 112))
        return float(small.mean()) < 22 or float(small.std()) < 7
    except Exception:  # noqa: BLE001
        return False


REF_PATH = "series/art/reference.png"     # the Mars series; other series keep their own (ref_path)


def _ref_chars(b: dict) -> list[str]:
    return list(b.get("ref_characters") or ["maya", "bolt"])


def ref_path(b: dict) -> str:
    return b.get("reference_path") or (REF_PATH if slug(b["title"]) == "stranded-on-mars"
                                       else f"series/art/{slug(b['title'])}-reference.png")


def character_reference(b: dict, cfg: dict) -> bytes | None:
    """One saved picture of the main cast, reused for every scene of every episode so the
    characters keep the same look across the whole series."""
    p = ROOT / ref_path(b)
    if p.exists() and _is_image(p.read_bytes()):
        return p.read_bytes()
    scene = b.get("reference_scene") or ("Character line-up outdoors: the main characters stand side by side facing the "
                                         "camera, full body, clear view of faces and outfits; Maya wears her clear round "
                                         "bubble helmet with her face clearly visible; plain Mars plain behind them")
    prompt = _image_prompt(b, scene, _ref_chars(b))
    pic = make_picture(prompt, 4242, cfg, None)
    if pic:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(pic)
        try:
            from . import host
            host.save_file(p, ref_path(b), "Save series character reference [skip ci]")
            log("Saved a new character reference picture for the series")
        except Exception as e:
            log(f"Character reference not saved to the repo: {e}")
    return pic


def _illustrated(d: dict) -> bool:
    """Enough pictures planned: one per sentence leaves each on screen for 4 seconds or more."""
    sents = [s for s in d.get("sentences") or [] if isinstance(s, dict)]
    return len(sents) >= 6 and sum(len(s.get("shots") or []) for s in sents) >= 1.4 * len(sents)


def side_reference(b: dict, c: str, cfg: dict) -> bytes | None:
    """A saved portrait of a side character (not in the main reference picture), drawn once and reused, so he
    looks the same in every shot. Without it, shots of Ivy with Callum showed a stranger in a bow tie and a
    boy in Ivy's raincoat, and episode 4 was held (17 Dec 2026)."""
    path = f"series/art/{slug(b['title'])}-{slug(c)}.png"
    p = ROOT / path
    if p.exists() and _is_image(p.read_bytes()):
        return p.read_bytes()
    looks = " ".join(re.sub(r"[(]appears[^)]*[)]", "", str(b["characters"][c])).split())
    pic = make_picture(f"{str(b['style']).strip()}. Full-body character portrait of one single character standing and "
                       f"facing the camera, clear view of the face and outfit, plain grey background. Character: {looks}. "
                       "Exactly one figure, nobody else. An original design, never an existing cartoon, film or game "
                       "character. Clearly stylised 3D animation, never photorealistic. No text or letters anywhere.",
                       4300 + sum(map(ord, c)), cfg, None)
    if pic:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(pic)
        try:
            from . import host
            host.save_file(p, path, "Save series side-character reference [skip ci]")
            log(f"Saved a reference picture for {c}")
        except Exception as e:  # noqa: BLE001
            log(f"Side-character reference not saved to the repo: {e}")
    return pic


def make(cfg: dict, state: State, workdir: Path) -> dict:
    from . import series
    series.rotate_if_done(cfg, state)
    b = _bible(cfg)
    st = state.data.setdefault("story", {})
    key = slug(b["title"])
    prog = st.setdefault(key, {"episode": 0, "sol": 1, "recaps": []})
    n = int(prog["episode"]) + 1
    beats = b.get("episodes", [])
    beat = beats[n - 1] if n <= len(beats) else ("Continue the story naturally into a new season: a new real "
                                                 "danger or wonder, a new real fact, same characters.")
    cast = _cast(b, n)
    bible_txt = yaml.safe_dump({k: (cast if k == "characters" else b[k]) for k in ("title", "logline", "mysteries", "narration", "characters",
                                                  "setting", "rules") if k in b}, allow_unicode=True, sort_keys=False)
    if n == 1:
        open_rule = "This is the pilot: the premise must be clear and gripping in that first line."
        recap_rule = (b.get("pilot_rule") or "By sentence 3 a new viewer must know the stakes: who the hero is, "
                      "where they are and what is at stake.")
    else:
        open_rule = ("It picks up the INSTANT after the last cliffhanger: show what she saw or what happened "
                     "next, so returning viewers get their answer right away.")
        recap_rule = ("Sentence 2 or 3 is a one-line recap woven into the story for new viewers (e.g. "
                      f"'{b.get('recap_example', 'Every night at 3:07, my radio warns me in my own voice.')}'), never 'previously on'.")
    final = bool(b.get("weekly")) and n >= len(beats)
    closing = (f'The last sentence is exactly "Follow for part {n + 1}."' if not final else
               'This is the FINALE: instead of a cliffhanger, the second-to-last sentence is the final twist from the '
               'planned beat, and the last sentence is exactly "New story next week. Follow."')
    prompt = PROMPT.format(channel=cfg["channel"].get("name", "our channel"), bible=bible_txt, n=n,
                           open_rule=open_rule, recap_rule=recap_rule,
                           next=n + 1, beat=beat, sol=prog.get("sol", 1), keys=", ".join(cast),
                           recaps="\n".join(f"- Ep {i}: {r}" for i, r in prog["recaps"][-5:]) or "- (first episode)",
                           viral=hooks.VIRAL_RULES, first=next(iter(cast), "hero"), closing=closing,
                           shot_rules=str(b.get("shot_rules") or "").strip())
    pl = (state.data.get("planned") or {}).get("episode") if workdir is not None else None
    if pl and pl.get("n") == n and pl.get("series") == key:
        ep = state.data["planned"].pop("episode")["ep"]
        log("Using the planned episode script (its shots were animated on the laptop)")
    else:
        ep = writers.best_of(prompt, cfg, _illustrated, label="episode")
    ep.pop("_improve", None)
    ep.pop("_hooks_rejected", None)
    log(f"Story: {b['title']} episode {n}: {ep.get('episode_title', '')}")
    if workdir is None:          # script only (practice "scripttest" mode)
        return {"n": n, "ep": ep}
    return build(b, n, ep, cfg, workdir)


def _aliases(b: dict) -> dict:
    return b.get("aliases") or {"maya": ("maya", "astronaut", " she ", " her "), "bolt": ("bolt", "robot"),
                                "ellis": ("ellis", "commander")}


def shot_cast(b: dict, n: int, shot: dict) -> list[str]:
    """Character keys in a shot: the ones listed plus any named in the scene."""
    cast = _cast(b, n)
    chars = [c for c in shot.get("characters", []) if c in cast]
    text = f" {shot.get('scene', '')} ".lower()
    for key, names in _aliases(b).items():
        if key in cast and key not in chars and any(nm in text for nm in names):
            chars.append(key)
    return chars


def shot_names(b: dict, n: int, shot: dict) -> list[str]:
    """Short names for the laptop's motion prompt, e.g. ["Ivy Marsh", "Morse, a small ... cat"]."""
    out = []
    for c in shot_cast(b, n, shot):
        d = " ".join(str(b["characters"].get(c, c)).split())
        name, _, rest = d.partition(",")
        kind = re.search(r"\b(cat|dog|bird|robot|parrot|fox|owl|horse)\b", rest, re.I)
        out.append(f"{name.strip()} the {kind.group(1).lower()}" if kind else name.strip())
    return out


def draw_shot(b: dict, n: int, shot: dict, line: str, cfg: dict, ref: bytes | None, seed: int) -> bytes | None:
    """Draw one episode shot; characters in the reference are drawn from it so they stay consistent."""
    aliases = _aliases(b)
    chars = shot_cast(b, n, shot)
    use_ref = ref if any(c in _ref_chars(b) for c in chars) else None   # never for side-character-only shots
    sides: list[str] = []
    if use_ref:   # a described character who isn't in the reference blends into the lead, and one left out of
        # the description is drawn as a random stranger: give each side character his own reference picture
        pics = []
        for c in [c for c in chars if c not in _ref_chars(b)][:2]:
            pic = side_reference(b, c, cfg)
            if pic:
                sides.append(c)
                pics.append(pic)
        chars = [c for c in chars if c in _ref_chars(b) or c in sides]
        if pics:
            use_ref = [use_ref, *pics]
    scene = str(shot.get("scene", ""))
    empty = ""
    if use_ref:   # backup picture for this shot: the place and objects only, nobody in it
        bare = scene
        for names in aliases.values():
            for nm in names:
                if nm.strip() and len(nm.strip()) > 3:
                    bare = re.sub(rf"(?i)\b{re.escape(nm.strip())}('s)?\b", "", bare)
        empty = _image_prompt(b, "Only the setting and objects, no figures: " + bare, [],
                              str(shot.get("camera", "")), line)
    return make_picture(_image_prompt(b, scene, chars, str(shot.get("camera", "")), line, sides),
                        seed, cfg, use_ref, empty_prompt=empty)


def shots_of(ep: dict) -> list[tuple[dict, str]]:
    """(shot, words) for every shot of an episode script, in order (as build() plans them)."""
    out = []
    for s in ep.get("sentences") or []:
        if not str(s.get("text", "")).strip():
            continue
        shots = [x for x in (s.get("shots") or []) if isinstance(x, dict) and x.get("scene")][:3]
        if not shots:
            shots = [{"scene": s.get("scene", s["text"]), "characters": s.get("characters", [])}]
        out += [(x, str(x.get("words") or s["text"])) for x in shots]
    return out


def build(b: dict, n: int, ep: dict, cfg: dict, workdir: Path, seed_shift: int = 0, suffix: str = "") -> dict:
    """Render episode n from its script. Story progress is saved later by commit(), only once the
    episode is good enough to post, so a failed episode is simply remade."""
    key = slug(b["title"])
    sents = [s for s in ep["sentences"] if str(s.get("text", "")).strip()]
    name = f"{dt.datetime.utcnow():%Y%m%d-%H%M}-{key}-ep{n:03d}{suffix}"
    job = workdir / name
    job.mkdir(parents=True, exist_ok=True)
    (job / "script.json").write_text(json.dumps(ep, indent=2, ensure_ascii=False), encoding="utf-8")

    vcfg = dict(cfg, voice=dict(cfg["voice"], **cfg.get("story", {}).get("voice", {})))
    if str(b.get("voice", "")).lower().startswith("male"):        # a male narrator this week
        vcfg["voice"] = dict(vcfg["voice"], name="en-US-AndrewNeural",
                             gemini=dict(vcfg["voice"].get("gemini") or {}, voice="Charon"))
    voice = job / "voice.mp3"
    words = tts.speak(" ".join(str(s["text"]).strip() for s in sents), voice, vcfg)
    total = duration(voice) + 0.6

    from .scratch import _sentence_spans
    spans = _sentence_spans([str(s["text"]) for s in sents], words, total)
    seed0 = 7000 + n * 50 + seed_shift
    ref = character_reference(b, cfg)
    # every sentence gets 1-2 shots, each lasting an equal part of the time the sentence is spoken
    plan: list[tuple[float, dict, str]] = []
    for (a, bnd), s in zip(spans, sents):
        shots = [x for x in (s.get("shots") or []) if isinstance(x, dict) and x.get("scene")]
        if not shots:            # older script format: one scene per sentence
            shots = [{"scene": s.get("scene", s["text"]), "characters": s.get("characters", [])}]
        shots = shots[:3]
        # time each shot by how many of the sentence's words it covers, so a picture appears
        # while its words are spoken (falls back to equal parts)
        counts = [max(len(str(x.get("words", "")).split()), 0) for x in shots]
        total_w = sum(counts)
        if len(shots) == 1 or total_w == 0 or 0 in counts:
            counts, total_w = [1] * len(shots), len(shots)
        for shot, c in zip(shots, counts):
            plan.append(((bnd - a) * c / total_w, shot, str(shot.get("words") or s["text"])))
    laptop.save_timeline(job, plan)
    images: list[Path | None] = []
    clips: list[Path | None] = []
    for i, (_, shot, line) in enumerate(plan):
        clip = laptop.clip_for(str(shot.get("scene", "")), job)    # AI video made overnight on the laptop
        if clip:
            try:
                img = laptop.first_frame(clip, job / f"scene_{i:02d}.png")
                if laptop.too_still(clip):
                    log(f"Laptop clip {i} is almost still; animating its first frame instead")
                    clip = None
                images.append(img)
                clips.append(clip)
                continue
            except Exception as e:  # noqa: BLE001
                log(f"Laptop clip {i} unreadable ({e}); drawing a picture")
        clips.append(None)
        pic = draw_shot(b, n, shot, line, cfg, ref, seed0 + i)
        if pic:
            img = job / f"scene_{i:02d}.png"
            img.write_bytes(pic)
            images.append(img)
        else:
            images.append(None)
    drawn = [p for p in images if p]
    if len(drawn) < max(3, (len(plan) * 2) // 3):
        # never fill a story with mismatched real footage: postpone the episode instead
        raise RuntimeError(f"Only {len(drawn)} of {len(plan)} story pictures could be drawn today")
    parts: list[Path] = []
    fps = cfg["video"]["fps"]
    t0 = 0.0
    moving = 0
    for i, ((seconds, shot, line), img) in enumerate(zip(plan, images)):
        if img is None:          # reuse the nearest drawn picture with a different camera move
            img = min(drawn, key=lambda p: abs(int(p.stem[-2:]) - i))
        # whole frames that add up exactly, so pictures never drift away from the voice
        frames = max(round((t0 + seconds) * fps) - round(t0 * fps), 2)
        t0 += seconds
        seg = job / f"seg_{i:02d}.mp4"
        if i < len(clips) and clips[i]:
            try:
                parts.append(laptop.segment(clips[i], frames, seg, cfg, i, last=(i == len(plan) - 1)))
                moving += 1
                continue
            except Exception as e:  # noqa: BLE001
                log(f"Laptop clip {i} failed ({e}); animating its picture instead")
        try:     # depth parallax camera, punch-in cut and small effects (dust, stars, flicker...)
            fx = motion.pick_fx(shot, line)
            parts.append(motion.animate(img, frames, seg, cfg, i, fx, last=(i == len(plan) - 1)))
            moving += 1
        except Exception as e:  # noqa: BLE001
            log(f"Moving shot {i} failed ({e}); using a simple zoom")
            parts.append(image_segment(img, frames / fps, seg, cfg, i))
    if any(clips):
        log(f"Laptop AI video clips used for {sum(1 for c in clips if c)} of {len(plan)} episode shots")
    log(f"Story motion: {moving} of {len(plan)} shots with parallax and effects")
    log(f"Story pictures: {len(drawn)} drawn for {len(plan)} shots ({len(sents)} sentences)")

    silent = render.concat(parts, job / "visuals.mp4")
    tag = f"{b.get('short_name', b['title'])} · PART {n}"
    ass = captions.build_ass(words, job / "captions.ass", cfg, hook=ep.get("hook_text", ""), tag=tag,
                             total=total, outro=("NEW STORY NEXT WEEK" if b.get("weekly") and n >= len(b.get("episodes") or [])
                                                 else f"FOLLOW FOR PART {n + 1}"))
    bed = music.for_video(cfg, f"episode {n} of an animated survival-mystery series", ep.get("title", ""),
                          ep.get("sentences", []), total, job / "music.mp3", style=str(b.get("style", "")),
                          voice=str((vcfg["voice"].get("gemini") or {}).get("performance", "")), cliffhanger=True,
                          seed=n + seed_shift)
    final = render.finish_scratch(silent, voice, ass, job / f"{name}.mp4", cfg, music=bed)

    title = f"{b['title']} Part {n}: {ep.get('title', ep.get('episode_title', ''))}"
    caption = (f"{ep.get('caption', '')}\n{b['title']}, part {n}. Part {n + 1} is next, follow so you "
               f"don't miss it." + ("" if n == 1 else " Start from Part 1 on our profile.")).strip()
    return {"kind": "story", "voice": tts.LAST_VOICE, "path": final, "title": title[:95], "caption": caption,
            "hashtags": ep.get("hashtags", []) + ["series", "storytime"], "credit": "",
            "platform_hashtags": ep.get("platform_hashtags") or {},
            "topic": f"{b['title']} ep {n}", "ai_images": True,
            "recipe": {"kind": "story", "n": n, "ep": ep, "seed_shift": seed_shift}}


def commit(state: State, short: dict, cfg: dict) -> None:
    """Record the episode as done (called once it has passed the quality check and is posted)."""
    b = _bible(cfg)
    r = short["recipe"]
    n, ep = int(r["n"]), r["ep"]
    prog = state.data.setdefault("story", {}).setdefault(slug(b["title"]), {"episode": 0, "sol": 1, "recaps": []})
    if n <= int(prog.get("episode", 0)):
        return
    prog["episode"] = n
    prog["sol"] = ep.get("sol") or prog.get("sol", 1)
    prog["recaps"] = (prog["recaps"] + [[n, ep.get("recap", ep.get("episode_title", ""))]])[-30:]
    state.add_topic(f"{b['title']} ep {n}")


def remake(short: dict, problems: list[str], cfg: dict, workdir: Path, attempt: int) -> dict:
    """Refurbish a failed episode: repair the script if needed and draw fresh pictures."""
    from .scratch import fix_script, script_problem
    b = _bible(cfg)
    r = short["recipe"]
    ep = r["ep"]
    if script_problem(problems):
        ep = fix_script(ep, problems, cfg, keep=", the same plot beat, characters, sol number and continuity, "
                                               "and the cliffhanger ending", length="115-140")
    return build(b, int(r["n"]), ep, cfg, workdir, seed_shift=1000 * attempt, suffix=f"-r{attempt}")


def test_image(cfg: dict, workdir: Path) -> Path | None:
    """Draw one character picture so the art can be checked before episodes go out."""
    b = _bible(cfg)
    prompt = _image_prompt(b, "Maya and Bolt stand side by side outside the white dome habitat, looking "
                              "at a dust storm on the horizon, full body, medium-wide shot", ["maya", "bolt"])
    pic = make_picture(prompt, 4242, cfg, None)
    if not pic:
        log("Image test: no image service produced a picture")
        return None
    out = workdir / f"{dt.datetime.utcnow():%Y%m%d}-imagetest-{int(time.time())}.png"
    out.write_bytes(pic)
    log(f"Image test: picture made ({len(pic)} bytes)")
    return out
