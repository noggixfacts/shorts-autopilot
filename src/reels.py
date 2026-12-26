"""Posts finished reels the owner makes by hand (Gemini / Flow videos prepared by ReelPrep on the laptop).

The laptop's "Prep Reels.bat" captions each video, adds the end card and pushes every reel not yet posted
to the repo's `reels` branch (one force-pushed commit): <name>.mp4 + <name>.json (transcript, part, made).
This mode posts the oldest one that isn't in the post log yet: an AI-written title, caption and
per-platform hashtags from its transcript, hosted on the media branch and posted everywhere like any
other video. One reel per run, so a batch dropped in at once goes out one a day.
Two kinds (20 Dec 2026): "fact" reels (one 40-second fact video a day, no parts; posted by the
factreel run) and "story" reels (the daily Part N of a story; posted by the reels run).
"""
from __future__ import annotations

import datetime as dt
import json
import re
import shutil
import subprocess
from pathlib import Path

from . import host, llm, publish, reach
from .common import ROOT, State, log, slug

BRANCH = "reels"


def _fetch(dest: Path) -> list[Path]:
    """Check out the reels branch's files into dest; [] if there is no branch yet."""
    r = subprocess.run(["git", "fetch", "--depth", "1", "origin", f"+refs/heads/{BRANCH}:refs/remotes/origin/{BRANCH}"],
                       cwd=ROOT, capture_output=True, text=True)
    if r.returncode != 0:
        log("Reels: no reels branch yet (nothing has been dropped in on the laptop)")
        return []
    dest.mkdir(parents=True, exist_ok=True)
    tar = subprocess.run(["git", "archive", "--format=tar", f"origin/{BRANCH}"], cwd=ROOT, capture_output=True, check=True)
    subprocess.run(["tar", "-x", "-C", str(dest)], input=tar.stdout, check=True)
    return sorted(dest.glob("*.mp4"))


def _prep_raw(work: Path, skip: set | None = None) -> None:
    """Raw Gemini videos pushed to the branch's raw/ folder (no laptop run): caption them here with the
    same ReelPrep code the laptop uses (tools/reelprep), so they become normal reels."""
    raw = sorted((work / "raw").glob("*.mp4")) if (work / "raw").exists() else []
    raw = [v for v in raw if f"{v.stem} - cloud.mp4" not in (skip or set()) and v.name not in (skip or set())]
    if not raw:
        return
    import importlib.util
    spec = importlib.util.spec_from_file_location("reelprep", ROOT / "tools" / "reelprep" / "reelprep.py")
    rp = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rp)
    rp.WORK = work / "_prep"
    rp.FONTS = ROOT / "assets" / "fonts"
    rp.WORK.mkdir(parents=True, exist_ok=True)
    st = rp.load_settings()
    ff = shutil.which("ffmpeg") or "ffmpeg"
    for v in raw:
        out = work / f"{v.stem} - cloud.mp4"
        log(f"Reels: captioning raw video {v.name} in the cloud")
        words = rp.transcribe(v, st)
        total = rp.render(ff, v, words, st, out)
        pm = re.search(r"part\s*[-_ ]?\s*(\d+)", v.stem.lower())
        fact = rp.is_fact(v.stem)
        out.with_suffix(".json").write_text(json.dumps({
            "kind": "fact" if fact else "story", "transcript": " ".join(w["word"] for w in words),
            "part": None if fact else (int(pm.group(1)) if pm else None), "source": v.name,
            "duration": round(total, 1), "orientation": "landscape" if rp.W > rp.H else "vertical",
            "made": dt.datetime.utcnow().strftime("%Y-%m-%dT%H:%M")}, indent=1), encoding="utf-8")


def _meta(video: Path) -> dict:
    try:
        return json.loads(video.with_suffix(".json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def kind_of(video: Path) -> str:
    k = str(_meta(video).get("kind") or "").lower()
    if k in ("fact", "story"):
        return k
    return "fact" if "fact" in video.stem.lower() else "story"


def _texts(meta: dict, name: str, cfg: dict, kind: str = "story") -> dict:
    if kind == "fact":
        return _fact_texts(meta, name, cfg)
    part = meta.get("part")
    transcript = str(meta.get("transcript", ""))[:2500]
    prompt = f"""You write the post text for a vertical short-video story on the channel "{cfg['channel']['name']}".
Its voiceover says:
\"\"\"{transcript or '(no voiceover)'}\"\"\"
File name: {name}. {f'This is Part {part} of a multi-part story, ending on a cliffhanger.' if part else ''}

Return JSON with:
- "title": max 70 characters, a scroll-stopping hook built on the story's most surprising concrete detail{f', ending with " (Part {part})"' if part else ''}. No clickbait the video does not deliver.
- "caption": 1-2 short sentences that tease the story without spoiling it. If the story contains a real-world fact or safety tip, include it plainly and accurately. {'End with: Part ' + str(int(part) + 1) + ' tomorrow.' if part else ''}
- "hashtags": {{"youtube": [...], "tiktok": [...], "instagram": [...], "facebook": [...]}}, 3-5 tags each without "#", search-style and specific to this story (youtube includes "shorts"; tiktok includes "storytime").
Plain human words, at most 1 emoji, no "you won't believe", "mind-blowing", "delve" or "buckle up".
"""
    try:
        d = llm.ask_json(prompt, cfg, temperature=0.7)
        if not isinstance(d, dict) or not d.get("title"):
            raise ValueError("no title")
        return d
    except Exception as e:  # noqa: BLE001
        log(f"Reels: AI post text failed ({e}); using the file name")
        base = re.sub(r"\bready\b|\bpart\s*\d+\b|\d{4}-\d{2}-\d{2}(\s*\d{4})?", " ", name, flags=re.I)
        title = re.sub(r"[\s_-]+", " ", base).strip().title()[:60] or "A Story You Need To See"
        return {"title": title + (f" (Part {part})" if part else ""), "caption": "",
                "hashtags": {"youtube": ["shorts", "story", "animation"], "tiktok": ["storytime", "animation"],
                             "instagram": ["animatedshort", "story"], "facebook": ["story"]}}


def _fact_texts(meta: dict, name: str, cfg: dict) -> dict:
    transcript = str(meta.get("transcript", ""))[:2500]
    prompt = f"""You write the post text for a 40-second vertical fact video on the channel "{cfg['channel']['name']}".
Its voiceover says:
\"\"\"{transcript or '(no voiceover)'}\"\"\"

Return JSON with:
- "title": max 70 characters, a curiosity hook built on the video's most surprising concrete detail. It must be true
  to what the video says. No "(Part ...)".
- "caption": 1-2 short sentences: the fact in plain words (accurate, nothing the video does not say), then a question
  that invites a comment.
- "hashtags": {{"youtube": [...], "tiktok": [...], "instagram": [...], "facebook": [...]}}, 3-5 tags each without "#",
  search-style and specific to this fact (youtube includes "shorts"; tiktok includes "learnontiktok" or "sciencetok").
Put the words people would search for this fact in the first 80 characters of the title and caption. Plain human
words, at most 1 emoji, no "you won't believe", "mind-blowing", "delve" or "buckle up".
"""
    try:
        d = llm.ask_json(prompt, cfg, temperature=0.7)
        if not isinstance(d, dict) or not d.get("title"):
            raise ValueError("no title")
        return d
    except Exception as e:  # noqa: BLE001
        log(f"Reels: AI post text failed ({e}); using a plain title")
        first = re.split(r"(?<=[.!?])\s+", transcript.strip())[0] if transcript.strip() else ""
        return {"title": (first[:70] or "A Fact You Didn't Know"), "caption": "",
                "hashtags": {"youtube": ["shorts", "facts", "didyouknow"], "tiktok": ["learnontiktok", "facts"],
                             "instagram": ["facts", "didyouknow"], "facebook": ["facts"]}}


def _probe(video: Path) -> tuple[float, int, int]:
    """Duration in seconds, width, height (ffprobe)."""
    try:
        r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                            "stream=width,height:format=duration", "-of", "json", str(video)],
                           capture_output=True, text=True, timeout=60)
        d = json.loads(r.stdout)
        st = d["streams"][0]
        return float(d["format"]["duration"]), int(st["width"]), int(st["height"])
    except Exception:  # noqa: BLE001
        return 0.0, 1080, 1920


def fit_platforms(dur: float, vertical: bool, platforms: dict, rcfg: dict) -> tuple[dict, dict]:
    """Any length works: pick each platform's format by the video's length and shape, and leave out a
    platform only when the video is longer than it accepts. Returns (platforms, formats)."""
    lim = {"tiktok": 600, "instagram": 900, "facebook": 1200, "youtube": 43200}
    lim.update(rcfg.get("max_seconds") or {})
    out = {p: ("off" if r != "off" and dur > float(lim.get(p, 1e9)) else r) for p, r in platforms.items()}
    fmt = {"yt_type": "short" if vertical and dur <= float(rcfg.get("shorts_max_seconds", 180)) else "regularVideo",
           "fb_type": "reel" if vertical and dur <= float(rcfg.get("facebook_reel_max_seconds", 90)) else "post"}
    return out, fmt


def youtube_due(state: State, rcfg: dict) -> str:
    """Buffer's free plan: one YouTube post per 24 hours. Pick the first daily slot (reels.youtube_time_utc)
    that is in the future and at least 24 hours after the last YouTube reel."""
    last = dt.datetime(2026, 12, 20, 10, 10)          # Lifeguard Part 1, rescheduled by hand
    for p in state.data.get("posts", []):
        if p.get("youtube_due"):
            last = max(last, dt.datetime.fromisoformat(p["youtube_due"].replace("Z", "")))
    hh, mm = (int(x) for x in str(rcfg.get("youtube_time_utc", "10:15")).split(":"))
    now = dt.datetime.utcnow()
    earliest = max(now + dt.timedelta(minutes=10), last + dt.timedelta(hours=24, minutes=2))
    slot = earliest.replace(hour=hh, minute=mm, second=0, microsecond=0)
    if slot < earliest:
        slot += dt.timedelta(days=1)
    return slot.strftime("%Y-%m-%dT%H:%M:%SZ")


def run(cfg: dict, state: State, dry_run: bool = False, kind: str = "story") -> list[str]:
    """Post the oldest reel not yet posted. Returns report lines."""
    from .main import OUT, post_text        # main imports this module lazily; no import cycle at load
    work = ROOT / "work" / "reels"
    shutil.rmtree(work, ignore_errors=True)
    videos = _fetch(work)
    posted0 = [p for p in state.data.get("posts", []) if p.get("kind") == "reel" and not p.get("removed")]
    try:
        _prep_raw(work, {p.get("reel") for p in posted0} | {p.get("source") for p in posted0 if p.get("source")})
        videos = sorted(work.glob("*.mp4"))
    except Exception as e:  # noqa: BLE001
        log(f"Reels: cloud captioning failed: {e}")
    posted = [p for p in state.data.get("posts", []) if p.get("kind") == "reel"]
    done = {p.get("reel") for p in posted if not p.get("removed")}   # a taken-down reel may be posted again
    done_src = {p.get("source") for p in posted if p.get("source") and not p.get("removed")}
    todo = [v for v in videos if v.name not in done and kind_of(v) == kind]
    # a remake of a video that is already posted (same source file name) is not posted a second time
    for v in [v for v in todo if _meta(v).get("source") in done_src]:
        log(f"Reels: {v.name} is a remake of a reel already posted ({_meta(v).get('source')}); not reposting")
        todo.remove(v)
    newest: dict[str, Path] = {}      # a remade video (same source file) replaces the older version
    for v in sorted(todo, key=lambda x: str(_meta(x).get("made", ""))):
        newest[str(_meta(v).get("source") or v.name)] = v
    todo = list(newest.values())
    todo.sort(key=lambda v: (str(_meta(v).get("made", "")), v.name))
    if not todo:
        log(f"Reels: no {kind} reel waiting ({len(videos)} on the branch)")
        return [f"Reels: no {kind} reel waiting to be posted"]
    video = todo[0]
    meta = _meta(video)
    rcfg = cfg.get("reels", {})
    dur, vw, vh = _probe(video)
    dur = float(meta.get("duration") or dur)
    vertical = (meta.get("orientation") or ("vertical" if vh >= vw else "landscape")) == "vertical"
    meta = dict(meta, duration=round(dur, 1), orientation="vertical" if vertical else "landscape")
    ev: dict = {}
    try:                                     # reach research + per-platform packaging
        ev = reach.research(str(meta.get("transcript", "")), kind, cfg)
        d = reach.package(str(meta.get("transcript", "")), kind, meta.get("part"),
                          dict(cfg, _reel_seconds=round(dur), _reel_vertical=vertical), ev)
    except Exception as e:  # noqa: BLE001
        log(f"Reels: reach packaging failed ({e}); using the simple writer")
        d = _texts(meta, video.stem, cfg, kind)
    caps = d.get("captions") if isinstance(d.get("captions"), dict) else {}
    short = {"kind": "reel", "title": str(d["title"])[:100],
             "caption": str(d.get("caption") or caps.get("youtube") or ""),
             "first_comment": str(d.get("first_comment") or "")[:300],
             "platform_hashtags": d.get("hashtags") or {}, "hashtags": [],
             # AI video from Gemini/Flow can look realistic; the platforms ask for an AI label then
             "ai_images": bool(rcfg.get("label_ai", True))}
    pcfg = dict(cfg, label_cartoon_ai=bool(rcfg.get("label_ai", True)))
    pcfg["platforms"], fmt = fit_platforms(dur, vertical, cfg["platforms"], rcfg)
    short.update(fmt)
    short["yt_category"] = "27" if kind == "fact" else "1"     # Education / Film & Animation
    yt_kind = str(rcfg.get("youtube_kind", "story"))      # free Buffer: one YouTube post a day
    paid = int(rcfg.get("youtube_daily_limit", 1)) > 1     # paid Buffer: 5+ a day, both reels post at once
    if paid:
        pass
    elif yt_kind not in ("both", kind):
        pcfg["platforms"] = {p: ("off" if p == "youtube" else r) for p, r in pcfg["platforms"].items()}
    elif pcfg["platforms"].get("youtube", "off") != "off":
        short["youtube_due"] = youtube_due(state, rcfg)
    short["text"] = post_text(short, pcfg)
    short["texts"] = {p: post_text(dict(short, caption=str(caps.get(p) or short["caption"])), pcfg, p)
                      for p in pcfg["platforms"]}
    OUT.mkdir(exist_ok=True)
    dst = OUT / f"{dt.datetime.utcnow():%Y%m%d}-reel-{slug(short['title'])}.mp4"
    shutil.copy2(video, dst)
    log(f"Reels: posting {video.name} as \"{short['title']}\" ({len(todo) - 1} more waiting)")
    if dry_run:
        return [f"• (dry run) reel {video.name}: {short['title']} | youtube_due={short.get('youtube_due')} | {dur:.0f}s {fmt} | platforms={pcfg['platforms']}\n"
                + "\n".join(f"  [{p}] {t}" for p, t in short["texts"].items()) + f"\n  [first comment] {short['first_comment']}"]
    url = host.publish([dst], cfg, ai={dst} if publish.needs_ai_label(short, pcfg) else None)[dst.name]
    results = publish.post_everywhere(short, url, pcfg)
    state.add_post({"date": dt.datetime.utcnow().isoformat(timespec="minutes"), "kind": "reel", "reel": video.name, "reel_kind": kind,
                    "source": meta.get("source"), "keywords": ev.get("keywords"),
                    "duration": meta.get("duration"), "formats": fmt,
                    "title": short["title"], "topic": short["title"], "file": dst.name, "results": results,
                    "youtube_due": short.get("youtube_due"),
                    "quality": "passed"})
    ok = [p for p, r in results.items() if r.startswith("ok")]
    bad = [p for p, r in results.items() if not r.startswith("ok")]
    line = f"• {short['title']} (Gemini {kind} reel)\n  posted: {', '.join(ok) or 'none'}"
    if bad:
        line += f" | failed: {', '.join(bad)}"
    if short.get("youtube_due"):
        line += f"\n  YouTube scheduled for {short['youtube_due']} (one YouTube post a day on Buffer's free plan)"
    if len(todo) > 1:
        line += f"\n  {len(todo) - 1} more {kind} reel(s) waiting for the next days"
    return [f"{line}\n  {url}"]
