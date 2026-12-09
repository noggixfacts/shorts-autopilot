"""Weekly long-form compilation of the series ("the story so far").

Why: monetization thresholds need long-form watch time on YouTube (Shorts-feed views don't count
toward watch hours) and videos of a minute or more on TikTok (Creator Rewards only pays on those).
One extra post a week, built from the week's episodes that passed the quality check, with a new
narrated intro and outro and YouTube chapters, so it adds value rather than repeating content.
"""
from __future__ import annotations

import datetime as dt
from pathlib import Path

import requests

from . import music, captions, render, tts
from .common import duration, env, log, run, slug


def _ts(sec: float) -> str:
    sec = int(round(sec))
    return f"{sec // 60}:{sec % 60:02d}"


def _card(text_line: str, hook: str, bg_from: Path, job: Path, name: str, cfg: dict, voice_cfg: dict) -> Path:
    """A short narrated title card over a blurred frame of the first episode."""
    v = cfg["video"]
    W, H, fps = v["width"], v["height"], v["fps"]
    voice = job / f"{name}.mp3"
    words = tts.speak(text_line, voice, dict(cfg, voice=voice_cfg))
    total = duration(voice) + 0.5
    still = job / f"{name}.png"
    run(["ffmpeg", "-y", "-v", "error", "-ss", "3", "-i", str(bg_from), "-frames:v", "1",
         "-vf", f"scale={W}:{H},gblur=sigma=18,eq=brightness=-0.12", str(still)])
    silent = job / f"{name}_silent.mp4"
    frames = int(total * fps) + 1
    run(["ffmpeg", "-y", "-v", "error", "-loop", "1", "-i", str(still), "-vf",
         f"zoompan=z='min(1+0.0008*on,1.08)':d={frames}:s={W}x{H}:fps={fps},format=yuv420p",
         "-frames:v", str(frames), "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", str(silent)])
    ass = captions.build_ass(words, job / f"{name}.ass", cfg, hook=hook, total=total)
    bed = None
    if (cfg.get("music") or {}).get("enabled", True):
        try:
            bed = music.make("tension", total, job / f"{name}-music.mp3", cliffhanger=False)
        except Exception as e:  # noqa: BLE001
            log(f"Card music skipped: {e}")
    return render.finish_scratch(silent, voice, ass, job / f"{name}.mp4", cfg, music=bed)


def weekly(cfg: dict, state, workdir: Path) -> dict | None:
    c = cfg.get("compilation", {})
    if not c.get("enabled", True):
        return None
    now = dt.datetime.utcnow()
    if now.weekday() != int(c.get("weekday", 6)) and not c.get("force"):
        return None
    if state.data.get("last_compilation") == now.strftime("%Y-%m-%d"):
        return None
    since = (now - dt.timedelta(days=int(c.get("days", 8)))).isoformat()
    eps = [p for p in state.data.get("posts", []) if p.get("kind") == "story" and p.get("quality") == "passed"
           and p.get("date", "") >= since and p.get("file")]
    if len(eps) < int(c.get("min_episodes", 4)):
        log(f"Weekly compilation skipped: only {len(eps)} new episodes")
        return None
    repo = env("GITHUB_REPOSITORY")
    job = workdir / "compilation"
    job.mkdir(parents=True, exist_ok=True)
    files = []
    for p in eps:
        dst = job / p["file"]
        r = requests.get(f"https://raw.githubusercontent.com/{repo}/media/{p['file']}", timeout=180)
        if r.status_code == 200 and len(r.content) > 10000:
            dst.write_bytes(r.content)
            files.append((p, dst))
    if len(files) < int(c.get("min_episodes", 4)):
        log("Weekly compilation skipped: episode files no longer available")
        return None

    from . import story
    b = story._bible(cfg)
    prog = state.data.get("story", {}).get(slug(b["title"]), {})
    first = max(int(prog.get("episode", len(files))) - len(files) + 1, 1)
    last = first + len(files) - 1
    vcfg = cfg.get("story", {}).get("voice") or cfg["voice"]
    intro = _card(f"{b['title']}, parts {first} to {last}, back to back. Here's everything that happened so far.",
                  f"{b['title'].upper()} · PARTS {first}–{last}", files[0][1], job, "intro", cfg, vcfg)
    outro = _card("A new part drops every day. Follow so you don't miss what happens next.",
                  "NEW PART EVERY DAY", files[-1][1], job, "outro", cfg, vcfg)
    parts = [intro] + [f for _, f in files] + [outro]

    # chapters for YouTube: must start at 0:00, have 3+ entries and each last 10 s or more, or YouTube
    # silently ignores ALL of them (rules as checked by youtube-agent-skill's chapters.py, MIT)
    marks, t = [(0.0, "Intro")], duration(intro)
    for (p, f), n in zip(files, range(first, last + 1)):
        name = p.get("title", "").split(":", 1)[-1].strip() or f"Part {n}"
        marks.append((t, f"Part {n}: {name}"))
        t += duration(f)
    marks.append((t, "What's next"))
    ends = [m[0] for m in marks[1:]] + [t + duration(outro)]
    keep = []
    for (start, label), end in zip(marks, ends):
        if keep and end - start < 10:           # too short: fold into the chapter before
            continue
        keep.append((start, label))
    if len(keep) > 1 and keep[1][0] < 10:       # a short intro joins Part 1 at 0:00
        keep = [(0.0, keep[1][1])] + keep[2:]
    chapters = [f"{_ts(s)} {lbl}" for s, lbl in keep] if len(keep) >= 3 else []

    out = job / f"{now:%Y%m%d-%H%M}-{slug(b['title'])}-parts-{first}-{last}.mp4"
    ins = sum((["-i", str(x)] for x in parts), [])
    fc = "".join(f"[{i}:v:0]setsar=1,fps={cfg['video']['fps']},format=yuv420p[v{i}];[{i}:a:0]aresample=44100[a{i}];"
                 for i in range(len(parts)))
    fc += "".join(f"[v{i}][a{i}]" for i in range(len(parts))) + f"concat=n={len(parts)}:v=1:a=1[v][a]"
    run(["ffmpeg", "-y", "-v", "error", *ins, "-filter_complex", fc, "-map", "[v]", "-map", "[a]",
         "-c:v", "libx264", "-preset", "slow", "-crf", "19", "-tune", "animation", "-pix_fmt", "yuv420p",
         "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", str(out)])
    total = duration(out)
    log(f"Weekly compilation: parts {first}-{last}, {total:.0f}s")
    title = f"{b['title']} | Parts {first}–{last} (The Story So Far)"
    caption = (f"Binge {b['title']} parts {first} to {last} in one go. A new part drops every day, "
               "follow so you don't miss it.\n\n" + "\n".join(chapters))
    state.data["last_compilation"] = now.strftime("%Y-%m-%d")
    return {"kind": "compilation", "path": out, "title": title, "caption": caption, "skip_qc": True,
            "topic": f"{b['title']} compilation", "ai_images": True,
            "hashtags": ["scifistory", "animatedseries", "mars", "storytime"],
            "platform_hashtags": {"tiktok": ["scifitok", "storytime", "animation", "mars"],
                                  "youtube": ["animated series", "sci fi story"],
                                  "instagram": ["animatedseries", "scifi", "storytime", "mars"]},
            "duration": total}
