"""Long-form YouTube documentary (landscape, 10-15 minutes): the route to watch hours.

Why: YouTube counts only long-form watch time towards the Partner Program's watch-hour route (time spent in the
Shorts feed never counts), and in Dec 2026 small new channels were breaking out with exactly this format.

Scripts live in scripts/long/*.yaml (hand-written, sources listed) and are used in file order, one per run.
When none are left the writers' room writes one from ideas/long.yaml, chapter by chapter, and every chapter is
fact-checked; chapters that fail are dropped. YouTube only: Buffer accepts videos up to 15 minutes there.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import subprocess
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from pathlib import Path

import requests
import yaml

from . import music, render, tts
from .common import FONTS_DIR, ROOT, duration, log, run, slug

SCRIPTS = ROOT / "scripts" / "long"
IDEAS = ROOT / "ideas" / "long.yaml"
MAX_SECONDS = 870.0            # Buffer refuses YouTube videos over 15 minutes
NUMBERS = ["", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten", "Eleven", "Twelve"]
X264 = ["-c:v", "libx264", "-preset", "medium", "-crf", "18", "-maxrate", "6000k", "-bufsize", "12M", "-tune", "animation", "-aq-mode", "3",
        "-profile:v", "high", "-pix_fmt", "yuv420p"]


class NotReady(Exception):
    """Pictures or voice unavailable today: the script is kept for the next run."""


def _cfg(cfg: dict) -> dict:
    lf = cfg.get("longform") or {}
    v = dict(cfg["video"], width=1920, height=1080, fps=int(lf.get("fps", 24)))
    st = dict(cfg.get("story", {}), cf_ref_only=[],
              cf_models=lf.get("cf_models", ["@cf/black-forest-labs/flux-2-klein-4b", "@cf/black-forest-labs/flux-1-schnell"]))
    voice = dict(cfg["voice"], name=lf.get("voice", "en-US-AndrewMultilingualNeural"), rate=lf.get("rate", "-2%"),
                 max_pause=0.7)
    voice["gemini"] = dict(cfg["voice"].get("gemini") or {}, voice=lf.get("gemini_voice", "Charon"), max_pause=0.8,
                           profile="A calm, warm documentary narrator who is quietly amazed by what he is telling you.",
                           scene="A late-night science documentary, close to the microphone.",
                           performance="Style: intimate, curious, unhurried, quiet awe; let the short sentences land. "
                                       "Pace: relaxed and perfectly even from the first line to the last. Accent: neutral.")
    return dict(cfg, video=v, story=st, voice=voice)


# ------------------------------------------------------------------ scripts
def next_script(state) -> tuple[str, dict] | None:
    """The next unused script. `from` holds one back until its week, `until` drops it afterwards, and a script
    that is tied to a date goes before one that isn't."""
    used, today, evergreen = set(state.data.get("long_used") or []), dt.datetime.utcnow().date().isoformat(), None
    for f in sorted(SCRIPTS.glob("*.yaml")):
        if f.stem in used:
            continue
        d = yaml.safe_load(f.read_text(encoding="utf-8"))
        if str(d.get("from") or "") > today or (d.get("until") and str(d["until"]) < today):
            continue
        if d.get("until"):
            return f.stem, d
        evergreen = evergreen or (f.stem, d)
    return evergreen


def with_guide(sc: dict) -> dict:
    """Mention the free guide only when its file really is online."""
    g = sc.get("guide")
    if not g:
        return sc
    live = False
    try:
        r = requests.get(g["url"], stream=True, timeout=30)
        live = r.status_code == 200 and "accounts.google.com" not in r.url    # a file that isn't shared leads to a sign-in page
    except requests.RequestException:
        pass
    log(f"Free guide {g['key']}: {'online, mentioned' if live else 'not published, left out'}")
    sc = dict(sc, chapters=[dict(ch, lines=[x for x in ch["lines"] if live or x.get("needs") != g["key"]]) for ch in sc["chapters"]])
    if live:
        sc["description"] = f"{g['text']} {g['url']}\n\n{str(sc.get('description', '')).strip()}"
    return sc


OUTLINE = """You plan a 12-minute YouTube science documentary for the faceless channel "{channel}".
Topic: {topic}
Angle: {angle}
Titles that made small channels break out this quarter: "Reality Is Not What You Think - 10 Quantum Physics Facts",
"Every Real Attempt To Build A Time Machine", "The Double-Slit Experiment: 225 Years, and Nobody Can Explain It".
Already made (do not repeat): {avoid}
Plan 9 chapters that go deeper one after the other, each about ONE real, famous, encyclopedia-level event, experiment or
discovery you know in detail (who, where, when, what happened). No legends, no health, money, legal or political advice.
Return JSON only: {{"title": "max 60 characters, concrete and curious, no clickbait the video does not pay off",
"thumb": "2 to 4 words for the thumbnail, different from the title", "thumb_scene": "one striking picture, dark empty left half",
"description": "2 sentences", "tags": ["5 search phrases"], "hashtags": ["3 tags"], "topic": "short label",
"thread": "the one original idea that ties every chapter together, in your own words",
"chapters": [{{"name": "max 6 words", "mood": "mystery|wonder|tension|epic|eerie|warm|playful", "facts": "the exact true facts to use"}}]}}"""

CHAPTER = """Write one chapter of a YouTube science documentary, narrated by one calm, quietly amazed voice.
Video: {title}. The thread that ties it together: {thread}
This chapter ({n} of {total}): {name}
Facts to use (use only what you are certain is true; drop the rest): {facts}
The chapter before ended with: {before}
Rules: 140 to 180 words, spoken English, plain words, short sentences mixed with longer ones. Open inside a moment (a person,
a place, a year), then the surprise, then what it means for the viewer's own life in one original thought. The last line
pulls into the next chapter. No lists, no "did you know", no "imagine a world", no "it's not X, it's Y", no hype words.
Split it into 5 to 7 lines. Each line gets 1 to 3 pictures that literally show what is being said: one concrete scene each,
people only seen from behind and never a real named person's face, never any writing, screens, charts, signs or logos.
Return JSON only: {{"lines": [{{"t": "narration", "s": ["scene", "scene"], "k": "optional key text on screen, max 6 words, or empty"}}]}}"""

CHECK = """You are a strict fact-checker. Check every claim in this documentary chapter (names, dates, places, numbers, order of
events, cause and effect) against well-established knowledge. verdict "ok" if all of it is right; "fix" with the corrected
lines (same format and length) if there are small errors; "reject" if the core story is wrong or you cannot confirm it.
Return JSON only: {{"verdict": "ok|fix|reject", "errors": ["..."], "lines": null or [{{"t": "...", "s": ["..."], "k": ""}}]}}
Chapter:
{lines}"""

ENDS = """Write the opening and the ending of this YouTube documentary. Title: {title}. Thread: {thread}.
Chapters: {names}
Opening (60 to 90 words, 4 lines): start inside the single most startling true moment from the chapters, no greeting, then
promise what the viewer will see. Ending (80 to 110 words, 4 lines): one original conclusion that the chapters earned, then
one specific question for the comments and a one-sentence reason to subscribe. Same rules for pictures: concrete scenes, people
from behind, no writing.
Return JSON only: {{"open": [{{"t": "...", "s": ["..."], "k": ""}}], "close": [{{"t": "...", "s": ["..."], "k": ""}}]}}"""


def _lines_ok(lines) -> bool:
    return isinstance(lines, list) and len(lines) >= 3 and all(
        isinstance(x, dict) and str(x.get("t", "")).strip() and isinstance(x.get("s"), list) and x["s"] for x in lines)


def write_script(cfg: dict, state) -> tuple[str, dict]:
    """No hand-written script left: write one in small steps (short answers are what the free models do well)."""
    from . import llm
    ideas = yaml.safe_load(IDEAS.read_text(encoding="utf-8")) or []
    used = set(state.data.get("long_used") or [])
    idea = next((i for i in ideas if f"idea-{slug(i['topic'])}" not in used), None)
    if not idea:
        raise NotReady("no long-form ideas left (add some to ideas/long.yaml)")
    key = f"idea-{slug(idea['topic'])}"
    o = llm.ask_json(OUTLINE.format(channel=cfg["channel"]["name"], topic=idea["topic"], angle=idea.get("angle", ""),
                                    avoid="; ".join(sorted(used)) or "nothing yet"), cfg, temperature=0.8)
    chapters, before = [], "the opening"
    todo = [c for c in o.get("chapters", []) if isinstance(c, dict) and c.get("name")][:10]
    for n, c in enumerate(todo, 1):
        try:
            d = llm.ask_json(CHAPTER.format(title=o["title"], thread=o.get("thread", ""), n=n, total=len(todo), name=c["name"],
                                            facts=c.get("facts", ""), before=before), cfg, temperature=0.8)
            lines = d.get("lines")
            if not _lines_ok(lines):
                raise ValueError("unusable chapter")
            fc = llm.ask_json(CHECK.format(lines=json.dumps(lines, ensure_ascii=False)), cfg, temperature=0.1, task="check")
            verdict = str(fc.get("verdict", "")).lower()
            log(f"Long-form chapter '{c['name']}': {verdict} {fc.get('errors') or ''}"[:300])
            if verdict == "fix" and _lines_ok(fc.get("lines")):
                lines = fc["lines"]
            elif verdict != "ok":
                continue
            before = str(lines[-1]["t"])
            chapters.append({"name": c["name"], "mood": c.get("mood", "mystery"), "number": len(chapters) + 1, "lines": lines})
        except Exception as e:  # noqa: BLE001
            log(f"Long-form chapter '{c.get('name')}' dropped: {str(e)[:160]}")
    if len(chapters) < 6:
        raise NotReady(f"only {len(chapters)} chapters passed the fact-check")
    ends = llm.ask_json(ENDS.format(title=o["title"], thread=o.get("thread", ""), names="; ".join(c["name"] for c in chapters)),
                        cfg, temperature=0.8)
    if not (_lines_ok(ends.get("open")) and _lines_ok(ends.get("close"))):
        raise NotReady("opening or ending unusable")
    script = dict(o, category="27", style=idea.get("style"), chapters=[
        {"name": "Intro", "number": 0, "mood": "mystery", "lines": ends["open"]}, *chapters,
        {"name": "What it all means", "number": 0, "mood": "warm", "lines": ends["close"]}])
    return key, script


# ------------------------------------------------------------------ voice
SIMPLE = ("Read this aloud as a warm, unhurried documentary narrator who is quietly amazed, at one even pace from start "
          "to finish:")


def _voices(chapters: list[dict], job: Path, cfg: dict) -> list[tuple[Path, list[dict]]]:
    """One narrator for the whole video: Gemini if it can read every chapter, otherwise the standard voice for all."""
    texts = [" ".join(c["say"]) for c in chapters]
    takes = []
    if (cfg.get("longform") or {}).get("use_gemini_voice", True):
        for i, t in enumerate(texts):
            out = job / f"voice_{i:02d}.mp3"
            w = None
            for simple in ("", SIMPLE, SIMPLE):           # full direction first; then one plain line it can't read out
                try:
                    g = dict(cfg["voice"].get("gemini") or {}, simple=simple, patient=True)
                    w = tts._gemini_voice(t, out, dict(cfg, voice=dict(cfg["voice"], gemini=g)))
                    w = tts.tighten(out, w, 0.8) if w else None
                except Exception as e:  # noqa: BLE001
                    log(f"Long-form Gemini voice failed on chapter {i}: {e}")
                if w:
                    log(f"Chapter {i}: narrated")
                    break
            if not w:
                log(f"Gemini voice not available for chapter {i}; using the standard voice for the whole video")
                takes = []
                break
            takes.append((out, w))
    if not takes:
        plain = dict(cfg, voice=dict(cfg["voice"], gemini={"enabled": False}))
        for i, t in enumerate(texts):
            out = job / f"voice_{i:02d}.mp3"
            takes.append((out, tts.speak(t, out, plain)))
    total = sum(duration(p) for p, _ in takes) + 0.9 * len(takes)
    if total > MAX_SECONDS:                        # over Buffer's 15 minutes: speak slightly faster
        f = min(total / (MAX_SECONDS - 5), 1.18)
        log(f"Narration {total:.0f}s is over the limit; {f:.2f}x faster")
        for k, (p, words) in enumerate(takes):
            q = p.with_suffix(".fast.mp3")
            run(["ffmpeg", "-y", "-v", "error", "-i", str(p), "-af", f"atempo={f:.4f}", "-c:a", "libmp3lame", "-b:a", "160k", str(q)])
            takes[k] = (q, [dict(w, start=w["start"] / f, end=w["end"] / f) for w in words])
    return takes


# ------------------------------------------------------------------ pictures
def _draw(args) -> bytes | None:
    prompt, seed, cfg = args
    from . import story
    pic = story._cloudflare(prompt, seed, cfg, None)
    if pic and story._blank(pic):
        pic = story._cloudflare(prompt, seed + 97, cfg, None) or pic
    return pic


def _prompt(style: str, scene: str) -> str:
    from . import look
    return look.prompt(style, scene, wide=True)


MOVES = [  # zoom start, zoom end, parallax x, parallax y (share of width), depth push
    (1.04, 1.14, 0.0, 0.0, 0.10), (1.10, 1.10, -0.022, 0.0, 0.0), (1.16, 1.05, 0.0, 0.0, -0.08),
    (1.10, 1.10, 0.022, 0.0, 0.0), (1.06, 1.13, 0.0, 0.016, 0.05), (1.05, 1.14, 0.014, -0.008, 0.07)]


def _animate(args) -> str:
    """Depth-parallax camera move, 8-bit all the way (about 10x faster than motion.animate, which a 14-minute video needs).
    A shot longer than 4.6 s cuts half-way to a closer framing so the picture never sits still."""
    import math

    import cv2
    import numpy as np
    img, frames, out, cfg, i, _, last = args
    cv2.setNumThreads(1)
    from . import motion
    v = cfg["video"]
    fps, W, H = v["fps"], 1280, 720
    raw = cv2.imread(str(img), cv2.IMREAD_COLOR)
    k = max(W * 1.0 / raw.shape[1], H * 1.0 / raw.shape[0])
    src = cv2.resize(raw, (math.ceil(raw.shape[1] * k), math.ceil(raw.shape[0] * k)), interpolation=cv2.INTER_LANCZOS4)
    y0, x0 = (src.shape[0] - H) // 2, (src.shape[1] - W) // 2
    src = np.ascontiguousarray(src[y0:y0 + H, x0:x0 + W])
    d, real = motion.depth_map(src)
    d = cv2.GaussianBlur(cv2.dilate(d, np.ones((17, 17), np.uint8)), (0, 0), 7).astype(np.float32) - 0.5
    focus = (W / 2, H * 0.46)
    if real:
        ys, xs = np.nonzero(d > np.percentile(d, 85))
        if len(xs):
            focus = (float(np.median(xs)), float(np.percentile(ys, 35)))
    amt = 1.0 if real else 0.6
    gx, gy = np.meshgrid(np.arange(W, dtype=np.float32), np.arange(H, dtype=np.float32))
    r = np.hypot(gx - W / 2, gy - H / 2) / math.hypot(W / 2, H / 2)
    vig = cv2.merge([(255 * np.clip(np.cos(math.pi / 5.2 * r) ** 3, 0, 1)).astype(np.uint8)] * 3)
    cut = frames // 2 if frames / fps >= 4.6 else frames
    segs = [(0, cut, MOVES[i % 6], (W / 2, H / 2), 1.0)] + ([(cut, frames, MOVES[(i + 3) % 6], focus, 1.28)] if cut < frames else [])
    vf = "scale=1920:1080:flags=lanczos,eq=contrast=1.05:saturation=1.07,setsar=1"
    if last:
        vf += f",fade=t=out:st={max(frames / fps - 1.2, 0):.3f}:d=1.2"
    proc = subprocess.Popen(["ffmpeg", "-y", "-v", "error", "-threads", "2", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{W}x{H}",
                             "-r", str(fps), "-i", "-", "-vf", vf, "-frames:v", str(frames), "-an", "-c:v", "libx264",
                             "-preset", "ultrafast", "-crf", "15", "-pix_fmt", "yuv420p", str(out)], stdin=subprocess.PIPE)
    try:
        for a, b, (z0, z1, px, py, push), (cx, cy), extra in segs:
            n = max(b - a, 1)
            for j in range(a, b):
                t = (j - a) / max(n - 1, 1)
                t = 0.35 * t + 0.65 * t * t * (3 - 2 * t)               # never fully stops
                z = (z0 + (z1 - z0) * t) * extra
                hw, hh = W / 2 / z, H / 2 / z
                m = 6 + abs(px) * W * 0.5 + abs(py) * W * 0.5
                x, y = min(max(cx, hw + m), W - hw - m), min(max(cy, hh + m), H - hh - m)
                if hw + m > W / 2:
                    x = W / 2
                if hh + m > H / 2:
                    y = H / 2
                x += 1.4 * math.sin(j / fps * 0.8 + i)
                y += 1.1 * math.sin(j / fps * 0.6 + 2 * i)
                inv = 1.0 / z
                fx, fy = gx * inv + (x - W / 2 * inv), gy * inv + (y - H / 2 * inv)
                sh = cv2.warpAffine(d, np.float32([[inv, 0, x - W / 2 * inv], [0, inv, y - H / 2 * inv]]), (W, H),
                                    flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP, borderMode=cv2.BORDER_REPLICATE)
                ox, oy = -px * W * (2 * t - 1) * amt, -py * W * (2 * t - 1) * amt
                if push:
                    q = push * t * amt
                    fx -= (fx - x) * sh * q
                    fy -= (fy - y) * sh * q
                if ox:
                    fx += sh * ox
                if oy:
                    fy += sh * oy
                f = cv2.remap(src, fx, fy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)
                proc.stdin.write(cv2.multiply(f, vig, scale=1 / 255).tobytes())
    finally:
        proc.stdin.close()
        code = proc.wait()
    if code:
        raise RuntimeError(f"ffmpeg failed on shot {i}")
    return out


# ------------------------------------------------------------------ on-screen text
def _ass(ch: dict, spans: list[tuple[float, float]], total: float, path: Path) -> Path:
    from .captions import _esc, _t
    head = """[Script Info]
ScriptType: v4.00+
PlayResX: 1920
PlayResY: 1080
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Num,Anton,330,&H0032B4FF,&H000000FF,&H00000000,&H96000000,0,0,0,0,100,100,0,0,1,8,6,5,120,120,0,1
Style: Name,Anton,104,&H00FFFFFF,&H000000FF,&H00000000,&H96000000,0,0,0,0,100,100,1,0,1,6,4,5,160,160,0,1
Style: Key,Anton,116,&H00FFFFFF,&H000000FF,&H00000000,&H96000000,0,0,0,0,100,100,1,0,1,6,4,1,110,110,96,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    ev = []
    pop = r"\fad(180,260)\t(0,260,\fscx104\fscy104)\t(260,460,\fscx100\fscy100)"
    first = 0
    if ch.get("number"):
        a, b = spans[0]
        b = max(b - 0.05, a + 1.6)
        ev.append(f"Dialogue: 2,{_t(a)},{_t(b)},Num,,0,0,0,,{{\\pos(960,420){pop}}}{int(ch['number'])}")
        ev.append(f"Dialogue: 3,{_t(a + 0.15)},{_t(b)},Name,,0,0,0,,{{\\pos(960,700){pop}}}{_esc(ch['name']).upper()}")
        first = 1
    for line, (a, b) in zip(ch["lines"], spans[first:]):
        k = str(line.get("k") or "").strip()
        if k:                          # key text lands on the second half of the line, where the point is made
            s = a + 0.45 * (b - a)
            ev.append(f"Dialogue: 1,{_t(s)},{_t(min(max(b - 0.1, s + 2.4), total))},Key,,0,0,0,,{{{pop}}}{_esc(k).upper()}")
    path.write_text(head + "\n".join(ev) + "\n", encoding="utf-8")
    return path


def _thumbnail(sc: dict, style: str, job: Path, cfg: dict) -> Path | None:
    """1280x720 picture with 2-4 huge words on the dark left side."""
    from PIL import Image, ImageDraw, ImageFont
    big = dict(cfg, story=dict(cfg["story"], cf_models=["@cf/black-forest-labs/flux-2-klein-9b", *cfg["story"]["cf_models"]]))
    pic = _draw((_prompt(style, sc.get("thumb_scene") or sc["title"]), 4242, big))
    if not pic:
        return None
    raw = job / "thumb_raw.png"
    raw.write_bytes(pic)
    im = Image.open(raw).convert("RGB")
    k = max(1280 / im.width, 720 / im.height)
    im = im.resize((round(im.width * k), round(im.height * k)), Image.LANCZOS)
    x, y = (im.width - 1280) // 2, (im.height - 720) // 2
    im = im.crop((x, y, x + 1280, y + 720))
    shade = Image.new("L", (1280, 1))
    shade.putdata([int(165 * max(0.0, 1 - i / 820)) for i in range(1280)])
    im.paste(Image.new("RGB", im.size, (4, 6, 14)), (0, 0), shade.resize(im.size))
    d = ImageDraw.Draw(im)
    words = str(sc.get("thumb") or sc["title"]).upper().split()
    lines = words if len(words) <= 3 else [" ".join(words[: len(words) // 2]), " ".join(words[len(words) // 2:])]
    font_file = next(iter(FONTS_DIR.glob("Anton*.ttf")), None)
    size = 210
    while size > 60:
        f = ImageFont.truetype(str(font_file), size) if font_file else ImageFont.load_default()
        if max(d.textlength(t, font=f) for t in lines) <= 700 and len(lines) * size * 1.12 <= 640:
            break
        size -= 6
    y = (720 - len(lines) * size * 1.12) / 2 - size * 0.12
    for n, t in enumerate(lines):
        d.text((56, y + n * size * 1.12), t, font=f, fill=(255, 196, 40) if n == len(lines) - 1 else (255, 255, 255),
               stroke_width=max(size // 22, 4), stroke_fill=(0, 0, 0))
    out = job / f"{dt.datetime.utcnow():%Y%m%d-%H%M}-{slug(sc['title'])}-thumb.jpg"
    im.save(out, quality=92)
    return out


# ------------------------------------------------------------------ build
def _stamp(sec: float) -> str:
    sec = int(sec)
    return f"{sec // 60}:{sec % 60:02d}"


def make(cfg: dict, state, workdir: Path) -> dict:
    from .scratch import _sentence_spans
    c = _cfg(cfg)
    picked = next_script(state)
    key, sc = picked if picked else write_script(c, state)
    sc = with_guide(sc)
    log(f"Long-form: {sc['title']} ({key})")
    job = workdir / f"long-{slug(key)}"
    job.mkdir(parents=True, exist_ok=True)
    fps = c["video"]["fps"]
    from . import look
    style = sc.get("style") or look.LOOKS[0]
    chapters = sc["chapters"]
    for ch in chapters:
        n = int(ch.get("number") or 0)
        ch["say"] = ([f"Number {NUMBERS[n].lower()}. {ch['name']}."] if n else []) + [str(x["t"]).strip() for x in ch["lines"]]
    takes = _voices(chapters, job, c)

    # one flat list of shots across the video: (chapter, seconds, scene)
    shots, spans_all, totals = [], [], []
    for ci, (ch, (voice, words)) in enumerate(zip(chapters, takes)):
        total = duration(voice) + 0.9                    # a breath between chapters
        spans = _sentence_spans(ch["say"], words, total)
        spans_all.append(spans)
        totals.append(total)
        rows = ([[ch["lines"][0]["s"][0]]] if ch.get("number") else []) + [x["s"] for x in ch["lines"]]
        for (a, b), scenes in zip(spans, rows):
            for s in scenes:
                shots.append((ci, (b - a) / len(scenes), str(s)))
    log(f"Long-form: {sum(totals):.0f}s, {len(shots)} shots, voice {tts.LAST_VOICE}")

    uniq = list(dict.fromkeys(s for _, _, s in shots))
    seed = sum(map(ord, key)) * 11
    with ThreadPoolExecutor(4) as ex:
        pics = list(ex.map(_draw, [(_prompt(style, s), seed + i, c) for i, s in enumerate(uniq)]))
    files: dict[str, Path] = {}
    for i, (s, p) in enumerate(zip(uniq, pics)):
        if p:
            files[s] = job / f"pic_{i:03d}.png"
            files[s].write_bytes(p)
    log(f"Long-form pictures: {len(files)} of {len(uniq)} drawn")
    if len(files) < 0.88 * len(uniq):
        raise NotReady(f"only {len(files)} of {len(uniq)} pictures could be drawn")
    drawn = [s for s in uniq if s in files]
    for i, s in enumerate(uniq):                          # a missing picture borrows its nearest neighbour's
        if s not in files:
            files[s] = files[min(drawn, key=lambda d: abs(uniq.index(d) - i))]

    jobs, clock = [], [0.0] * len(chapters)
    for i, (ci, sec, s) in enumerate(shots):
        frames = max(round((clock[ci] + sec) * fps) - round(clock[ci] * fps), 2)
        clock[ci] += sec
        jobs.append((str(files[s]), frames, str(job / f"seg_{i:03d}.mp4"), c, i, None,
                     i == len(shots) - 1))
    with ProcessPoolExecutor(max_workers=max(os.cpu_count() or 2, 2)) as ex:
        segs = list(ex.map(_animate, jobs))

    parts, marks, t = [], [], 0.0
    fonts = render._fonts_dir_for(job)
    for ci, (ch, (voice, _), spans, total) in enumerate(zip(chapters, takes, spans_all, totals)):
        silent = render.concat([Path(p) for p, sh in zip(segs, shots) if sh[0] == ci], job / f"ch{ci:02d}_v.mp4")
        ass = _ass(ch, spans, total, job / f"ch{ci:02d}.ass")
        length = duration(silent)
        bed = music.make(ch.get("mood") if ch.get("mood") in music.MOODS else "mystery", length, job / f"ch{ci:02d}_m.mp3", False, ci)
        out = job / f"ch{ci:02d}.mp4"
        run(["ffmpeg", "-y", "-v", "error", "-i", silent.name, "-i", voice.name, "-i", bed.name, "-filter_complex",
             f"[0:v]ass={ass.name}:fontsdir={fonts}[v];"
             "[1:a]aresample=44100,aformat=channel_layouts=stereo,loudnorm=I=-15:TP=-2,aresample=44100,apad,asplit=2[v1][v2];"
             "[2:a]aresample=44100,aformat=channel_layouts=stereo,volume=0.9[m];"
             "[m][v2]sidechaincompress=threshold=0.02:ratio=6:attack=20:release=500[md];"
             "[v1][md]amix=inputs=2:duration=longest:normalize=0,alimiter=limit=0.89[a]",
             "-map", "[v]", "-map", "[a]", *X264, "-r", str(fps), "-g", str(fps * 4), "-c:a", "aac", "-b:a", "160k", "-ar", "44100",
             "-t", f"{length:.3f}", out.name], cwd=job)
        marks.append((t, ch["name"]))
        t += duration(out)
        parts.append(out)
    name = f"{dt.datetime.utcnow():%Y%m%d-%H%M}-{slug(sc['title'])}"
    joined = render.concat(parts, job / "joined.mp4")
    final = job / f"{name}.mp4"
    run(["ffmpeg", "-y", "-v", "error", "-i", str(joined), "-c", "copy", "-movflags", "+faststart", str(final)])
    log(f"Long-form finished: {duration(final):.0f}s, {final.stat().st_size / 1e6:.0f} MB")

    caption = str(sc.get("description", "")).strip()
    if len(marks) >= 3:
        caption += "\n\nChapters\n" + "\n".join(f"{_stamp(a)} {n}" for a, n in marks)
    if sc.get("sources"):
        caption += "\n\nSources\n" + "\n".join(f"- {s}" for s in sc["sources"])
    caption += "\n\nThe pictures and narration in this video are made with AI tools."
    thumb = None
    try:
        thumb = _thumbnail(sc, style, job, c)
    except Exception as e:  # noqa: BLE001
        log(f"Thumbnail skipped: {e}")
    return {"kind": "longform", "path": final, "title": str(sc["title"])[:100], "caption": caption, "thumb": thumb,
            "topic": sc.get("topic") or sc["title"], "voice": tts.LAST_VOICE, "hashtags": sc.get("hashtags") or [],
            "platform_hashtags": {"youtube": sc.get("hashtags") or []}, "yt_type": "regularVideo",
            "yt_category": str(sc.get("category", "27")), "ai_images": True, "key": key, "seconds": duration(final), "theme": sc.get("theme", ""),
            "source": "; ".join(str(s) for s in sc.get("sources") or [])[:600],
            "chapters": chapters}


def swap_shots(video: Path, clips: list[tuple[int, int, Path]], out: Path, fps: int = 24) -> Path:
    """Replace whole shots (first frame, end frame, new clip) in a finished video without re-encoding the rest.
    Both ends must be keyframes, which every shot change is."""
    pts = sorted(float(x.strip().strip(",")) for x in run(
        ["ffprobe", "-v", "error", "-select_streams", "v", "-show_entries", "packet=pts_time", "-of", "csv=p=0", str(video)]).split())
    job, parts, at = out.parent, [], 0

    def raw(src, n, name, start=None):
        dst = job / name
        run(["ffmpeg", "-y", "-v", "error", *(["-ss", f"{start + 0.001:.6f}"] if start else []), "-i", str(src), "-map", "0:v", "-c", "copy",
             "-frames:v", str(n), "-bsf:v", "h264_mp4toannexb", "-f", "h264", str(dst)])
        parts.append(dst)
    for k, (a, b, clip_file) in enumerate(sorted(clips)):
        raw(video, a - at, f"keep{k}.h264", pts[at] if at else None)
        raw(clip_file, b - a, f"new{k}.h264")
        at = b
    raw(video, len(pts) - at, "keep_end.h264", pts[at])
    joined = job / "joined.h264"
    joined.write_bytes(b"".join(p.read_bytes() for p in parts))
    run(["ffmpeg", "-y", "-v", "error", "-fflags", "+genpts", "-r", str(fps), "-i", str(joined), "-i", str(video), "-map", "0:v",
         "-map", "1:a", "-c", "copy", "-movflags", "+faststart", str(out)])
    n = int(run(["ffprobe", "-v", "error", "-count_packets", "-select_streams", "v", "-show_entries", "stream=nb_read_packets",
                 "-of", "csv=p=0", str(out)]).strip().strip(","))
    if n != len(pts):
        raise RuntimeError(f"swapping shots changed the length ({len(pts)} -> {n} frames)")
    return out


def extra_speech(path: Path, chapters: list[dict], cfg: dict) -> list[str]:
    """Listen to the finished video and compare it with the script: stage directions the voice read out, or a missing
    passage, must never reach the channel."""
    import difflib

    from . import clip
    _, heard = clip.transcribe(path, dict(cfg, clips=dict(cfg.get("clips", {}), whisper_model="base")))
    want = tts._words(" ".join(t for ch in chapters for t in
                               ([f"Number {NUMBERS[int(ch.get('number') or 0)].lower()}. {ch['name']}."] if ch.get("number") else [])
                               + [str(x["t"]) for x in ch["lines"]]))
    got = [(w, h["start"]) for h in heard for w in tts._words(h["word"])]
    out = []
    for op, a0, a1, b0, b1 in difflib.SequenceMatcher(None, want, [w for w, _ in got], autojunk=False).get_opcodes():
        if b1 - b0 >= (a1 - a0) + 5:
            out.append(f"extra speech at {_stamp(got[b0][1])}: {' '.join(w for w, _ in got[b0:b1])[:80]}")
        elif a1 - a0 >= (b1 - b0) + 8:
            out.append(f"missing speech: {' '.join(want[a0:a1])[:80]}")
    log(f"Listened to the whole video: {len(got)} words heard, {len(want)} in the script, {len(out)} problems")
    return out


def problems(short: dict) -> list[str]:
    """Technical check before it goes public."""
    from .qc import _ffmpeg_log, _has_audio
    out, p = [], short["path"]
    if not 300 <= short["seconds"] <= 899:
        out.append(f"length {short['seconds']:.0f}s")
    if not _has_audio(p):
        out.append("no audio")
    vis = _ffmpeg_log(p, vf="scale=480:-2,blackdetect=d=1.5:pix_th=0.08,freezedetect=n=0.0008:d=4")
    if "black_start" in vis:
        out.append("black screen")
    if "freeze_start" in vis:
        out.append("frozen picture")
    return out
