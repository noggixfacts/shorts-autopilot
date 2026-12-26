"""Shorts Autopilot: make shorts, host them, post them everywhere.

Usage:
  python -m src.main                 # what config.yaml says (per_run)
  python -m src.main --mode scratch  # only AI-written videos
  python -m src.main --mode clip     # only Creative Commons clips
  python -m src.main --dry-run       # make videos but don't host or post
"""
from __future__ import annotations

import argparse
import datetime as dt
import os
import shutil
import subprocess
import time
import traceback
from pathlib import Path

import requests

from . import clip, compile, crafted, host, laptop, longform, publish, qc, scratch, story, tiktok
from .common import ROOT, State, load_config, log, my_turn

OUT = ROOT / "out"
STARTED = time.time()
LAST_REPAIR_MIN = 45      # GitHub stops the run after 75 minutes and a repair of a minute-long video takes ~20


def post_text(short: dict, cfg: dict, platform: str | None = None) -> str:
    """Caption + hashtags, following each platform's own rules (config.yaml "hashtags")."""
    rules = cfg.get("hashtags", {}).get(platform or "", {})
    clean = lambda t: str(t).strip("# ").replace(" ", "")
    own = (short.get("platform_hashtags") or {}).get(platform or "") or short.get("hashtags", [])
    extra = rules.get("extra", cfg["channel"].get("always_hashtags", []) if not platform else [])
    if short.get("kind") == "compilation" or short.get("yt_type") == "regularVideo":   # long video: no #shorts
        extra = [e for e in extra if str(e).lower() != "shorts"]
    tags = [t for t in dict.fromkeys(clean(t) for t in list(own) if clean(t))]
    tags = [t for t in tags if t.lower() not in {e.lower() for e in extra}]
    if platform and platform != "youtube":
        tags = [t for t in tags if t.lower() != "shorts"]     # a YouTube-only tag
    cap = int(rules.get("max", 5))
    tags = tags[:max(cap - len(extra), 0)] + [clean(e) for e in extra][:cap]
    parts = [short.get("caption", "").strip()]
    if short.get("credit"):
        parts.append(short["credit"])
    parts.append(" ".join(f"#{t}" for t in tags[:cap]))
    return "\n\n".join(p for p in parts if p)


def notify(lines: list[str]) -> None:
    token, chat = os.environ.get("TELEGRAM_BOT_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if not (token and chat):
        return
    try:
        requests.post(f"https://api.telegram.org/bot{token}/sendMessage",
                      data={"chat_id": chat, "text": "\n".join(lines)[:4000]}, timeout=30)
    except requests.RequestException:
        pass


def _post_key(title: str, part=None) -> tuple[str, str]:
    """(base title, part) so a held video can be matched with a video already posted live."""
    import re
    t = str(title or "").strip()
    m = re.search(r"\(Part (\d+)\)\s*$", t)
    if m:
        part, t = part or m.group(1), t[:m.start()]
    return t.split(" | ")[0].strip().lower()[:60], str(part or "")


_STOP = {"about", "after", "again", "could", "every", "from", "have", "into", "just", "more", "most", "never",
          "only", "over", "part", "really", "secret", "science", "story", "that", "their", "there", "these", "they",
          "this", "what", "when", "where", "which", "while", "with", "would", "your", "knew", "know", "aren't",
          "isn't", "don't", "facts", "fact", "truth", "real", "true", "actually", "why", "how"}


def _words(*texts) -> set[str]:
    import re
    w = set()
    for t in texts:
        for x in re.findall(r"[a-z']+", str(t or "").lower()):
            x = x.strip("'")
            if len(x) > 3 and x not in _STOP:
                w.add(x[:-1] if x.endswith("s") and len(x) > 4 else x)   # showers ~ shower
    return w


def same_subject(a: set[str], b: set[str]) -> bool:
    """Two videos about the same thing, even with different titles (11 Dec 2026: a held 'Meteor Showers:
    Earth vs Comet Debris' video and a new 'The Science of Meteor Showers' two-parter)."""
    common = a & b
    return len(common) >= 2 and len(common) >= 0.6 * min(len(a), len(b))


def already_posted(state: State, item: dict) -> bool:
    """True when a video with this title (and part) already went out live, so retrying the held
    copy would post it twice (9 Dec 2026: Part 1 of the dancing plague was posted at 18:11 and 22:18)."""
    recipe = item.get("recipe") or {}
    ep = recipe.get("ep") or {}
    title = (recipe.get("idea") or {}).get("title") or item.get("title", "")
    want = _post_key(title, ep.get("part") if ep.get("of") else None)
    if not want[0]:
        return False
    subject = _words(title, (recipe.get("idea") or {}).get("topic"))
    recent = (dt.datetime.utcnow() - dt.timedelta(days=14)).isoformat(timespec="minutes")
    for p in state.data.get("posts", []):
        live = p.get("quality") in (None, "passed")          # a failed check only made drafts
        sent = any(str(r).startswith("ok") for r in (p.get("results") or {}).values())
        if not (live and sent):
            continue
        key = _post_key(p.get("title", ""))
        if key == want:
            return True
        # same subject posted live lately: only a different part of the same two-parter may follow
        other_part = bool(want[1] and key[1] and want[1] != key[1])
        if (str(p.get("date", "")) >= recent and not other_part
                and same_subject(subject, _words(p.get("title"), p.get("topic")))):
            return True
    return False


def quality_pass(s: dict, cfg: dict, work: Path, tries: int) -> tuple[dict, bool, list[str]]:
    """Check a video; if it fails, refurbish it (fix the script and/or new footage or pictures)
    and check again, up to `tries` times. Returns the best version and the final verdict."""
    passed, problems = qc.check(s, cfg)
    for attempt in range(1, tries + 1):
        if passed:
            break
        if time.time() - STARTED > LAST_REPAIR_MIN * 60:
            log("No time left for another repair in this run; keeping the video as a draft")
            break
        laptop.reject(s.get("bad_scenes"))        # never rebuild it from the clips that just failed
        log(f"Repairing '{s['title']}' (attempt {attempt}): {problems}")
        try:
            mod = story if s.get("kind") == "story" else tiktok if s.get("kind") == "tiktok" else scratch
            new = mod.remake(s, problems, cfg, work, attempt)
            if s.get("held_item"):
                new["held_item"] = s["held_item"]
            new["had_red_flags"] = bool(s.get("had_red_flags"))
            s = new
        except Exception as e:
            log(f"Repair attempt failed: {e}")
            traceback.print_exc()
            break
        passed, problems = qc.check(s, cfg)
    return s, passed, problems


def _long(cfg: dict, state: State, args, work) -> int:
    """Build (longform) or post (longpost: the last finished one) the long YouTube video."""
    from .common import LOG_LINES, STATE_FILE
    report, errors, ok = [], [], False
    try:
        if args.mode == "longform":
            s = longform.make(cfg, state, work)
            bad = longform.problems(s) + longform.extra_speech(s["path"], s["chapters"], cfg)
            url = host.publish_release(s["path"])
            thumb = host.publish([s["thumb"]], cfg)[s["thumb"].name] if s.get("thumb") else ""
            ready = {k: s[k] for k in ("title", "caption", "topic", "voice", "hashtags", "platform_hashtags", "yt_type",
                                       "yt_category", "ai_images", "kind", "key", "seconds")}
            ready.update(listened=True, url=url, thumb=thumb, file=s["path"].name, problems=bad)
            state.data["long_ready"] = ready
            report.append(f"Long video ready: {s['title']} ({s['seconds']:.0f}s)\n  {url}\n  thumbnail: {thumb}\n  "
                          f"checks: {'passed' if not bad else '; '.join(bad)}")
        ready = state.data.get("long_ready")
        if not ready:
            report.append("No finished long video waiting")
        elif args.dry_run or (ready.get("problems") and args.mode == "longform"):
            report.append("Not posted (practice run or failed checks); run mode longpost to post it")
            ok = True
        else:
            if not ready.get("listened"):          # built before the listening check existed: listen now
                import requests

                import yaml
                f = work / "ready.mp4"
                f.write_bytes(requests.get(ready["url"], timeout=600).content)
                if ready.get("swap"):              # shots replaced after I looked at the finished video
                    g = longform.swap_shots(f, [(a, b, longform.SCRIPTS / "swap" / n) for a, b, n in ready["swap"]],
                                            work / ready["file"].replace(".mp4", "-v2.mp4"))
                    ready.update(url=host.publish_release(g), file=g.name)
                    ready.pop("swap")
                    f = g
                    log(f"Shots swapped: {ready['url']}")
                sc = yaml.safe_load((longform.SCRIPTS / f"{ready['key']}.yaml").read_text(encoding="utf-8"))
                bad = longform.extra_speech(f, sc["chapters"], cfg)
                ready.update(listened=True, problems=bad)
                if bad:
                    raise RuntimeError("; ".join(bad))
            s = dict(ready)
            s["text"] = post_text(s, cfg)
            s["texts"] = {"youtube": post_text(s, cfg, "youtube")[:4900]}
            res = publish.post_everywhere(s, s["url"], dict(cfg, platforms={"youtube": cfg["platforms"].get("youtube", "buffer")}))
            ok = any(r.startswith("ok") for r in res.values())
            report.append(f"• {s['title']} (longform)\n  posted: {res}")
            if ok:
                state.data.setdefault("long_used", []).append(s["key"])
                state.data.pop("long_ready", None)
                state.add_post({"date": dt.datetime.utcnow().isoformat(timespec="minutes"), "kind": "longform", "title": s["title"],
                                "theme": s.get("theme", ""), "source": s.get("source", ""), "topic": s.get("topic", ""), "file": s["file"], "results": res, "voice": s.get("voice", ""),
                                "quality": "passed", "thumb": s.get("thumb", "")})
    except longform.NotReady as e:
        report.append(f"Long video waits for the next run: {e}")
    except Exception as e:  # noqa: BLE001
        errors.append(f"longform: {e}")
        report.append(f"Long video failed: {e}")
        traceback.print_exc()
    log("\n".join(report))
    notify(report)
    state.data["last_run"] = {"time": dt.datetime.utcnow().isoformat(timespec="minutes"), "mode": args.mode,
                              "dry_run": bool(args.dry_run), "errors": errors, "report": report, "log": LOG_LINES[-150:]}
    state.save()
    host.save_file(STATE_FILE, "state/history.json", "Update history [skip ci]")
    return 0 if ok else 1


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", default="auto", choices=["auto", "scratch", "clip", "story", "tiktok", "imagetest", "motiontest", "scripttest", "llmtest", "insights", "plan", "reels", "factreel", "crafted", "longform", "longpost", "looktest", "comments"])
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--test", action="store_true",
                    help="practice run: quality-check and host the videos, but never post")
    args = ap.parse_args()

    cfg = load_config()
    if not my_turn(cfg):
        return 0
    if args.dry_run or args.test:
        cfg.setdefault("comments", {})["auto_reply"] = False    # a practice run never posts replies
    state = State()
    story.SPEND = state.data.setdefault("spend", {})   # paid pictures today, shared by the day's runs
    from . import series
    series.use_current(cfg, state)                     # this week's series (a new one every 7 episodes)
    work = ROOT / "work"
    work.mkdir(exist_ok=True)
    OUT.mkdir(exist_ok=True)

    if args.mode == "imagetest":     # draw one series picture so the art style can be checked
        pic = story.test_image(cfg, work)
        if pic:
            url = host.publish([pic], cfg)[pic.name]
            log(f"Image test picture: {url}")
        return 0 if pic else 1

    if args.mode == "comments":      # read new YouTube comments, draft replies, post the safe ones if switched on
        from . import insights, upkeep
        from .common import STATE_FILE
        upkeep.run(cfg, state, insights.collect(cfg))
        state.save()
        host.save_file(STATE_FILE, "state/history.json", "Update history [skip ci]")
        return 0

    if args.mode == "looktest":      # draw real scenes from the waiting scripts on one sheet, before a whole video is made
        from . import look
        sheet = look.test_sheet(cfg, state, work)
        log(f"Look test: {host.publish([sheet], cfg)[sheet.name]}" if sheet else "Look test: no pictures")
        return 0 if sheet else 1

    if args.mode in ("longform", "longpost"):    # the weekly 10-15 minute YouTube video (watch hours)
        return _long(cfg, state, args, work)

    if args.mode in ("reels", "factreel"):   # post one finished Gemini/Flow reel (laptop ReelPrep -> reels branch)
        from . import reels
        from .common import STATE_FILE
        report = [f"Reels run {dt.datetime.utcnow():%Y-%m-%d %H:%M} UTC"]
        try:
            report += reels.run(cfg, state, args.dry_run, "fact" if args.mode == "factreel" else "story")
        except Exception as e:  # noqa: BLE001
            report.append(f"Reels: FAILED - {e}")
            log(traceback.format_exc())
        log("\n".join(report))
        notify(report)
        if not args.dry_run:
            state.save()
            host.save_file(STATE_FILE, "state/history.json", "Update history [skip ci]")
        return 0

    if args.mode == "insights":       # only refresh the cross-platform numbers (no video, no AI calls)
        from . import insights
        data = insights.collect(cfg)
        host.save_file(insights.FILE, "state/insights.json", "Update insights [skip ci]")
        log(insights.summary(data))
        return 0

    if args.mode == "llmtest":       # ask every AI provider one tiny question, to see which ones work
        from . import llm
        from .common import LOG_LINES, STATE_FILE
        report = []
        for p in [{"name": "gemini"}] + list(cfg["llm"].get("providers", [])):
            for vision in (False, True):
                imgs = None
                if vision:
                    import subprocess
                    imgs = [subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=red:s=64x64",
                                            "-frames:v", "1", "-f", "mjpeg", "-"], capture_output=True).stdout]
                q = 'What colour is this picture? Reply JSON {"colour": "..."}' if vision else 'Reply JSON {"ok": true}'
                try:
                    out = (llm._gemini(q, cfg, 0.1, imgs, False) if p["name"] == "gemini"
                           else llm._provider(p, q, 0.1, imgs))
                    report.append(f"{p['name']} {'vision' if vision else 'text'}: OK {out}")
                except Exception as e:  # noqa: BLE001
                    report.append(f"{p['name']} {'vision' if vision else 'text'}: {str(e)[:160]}")
        log("\n".join(report))
        state.data["last_run"] = {"time": dt.datetime.utcnow().isoformat(timespec="minutes"), "mode": args.mode,
                                  "dry_run": True, "errors": [], "report": report, "log": LOG_LINES[-150:]}
        state.save()
        host.save_file(STATE_FILE, "state/history.json", "Update history [skip ci]")
        return 0

    if args.mode == "plan":          # write tomorrow's scripts now so the laptop can animate them overnight
        from .common import LOG_LINES, STATE_FILE
        from . import plan as planner
        try:
            report, errs = planner.plan(cfg, state), []
        except Exception as e:  # noqa: BLE001
            report, errs = [], [f"plan: {e}"]
            log(f"Planning failed: {e}")
            traceback.print_exc()
        if not args.dry_run:               # fresh numbers, YouTube retries, old drafts, daily report (no AI used)
            try:
                from . import insights, upkeep
                state.data["last_run"] = {"errors": errs}
                idata = insights.collect(cfg)
                host.save_file(insights.FILE, "state/insights.json", "Update insights [skip ci]")
                report += upkeep.run(cfg, state, idata)
                notify([f"{cfg['channel'].get('name', '')} daily report", upkeep.REPORT_URL] + insights.summary(idata).splitlines())
            except Exception as e:  # noqa: BLE001
                log(f"Upkeep skipped: {e}")
        state.data["last_run"] = {"time": dt.datetime.utcnow().isoformat(timespec="minutes"), "mode": args.mode,
                                  "dry_run": args.dry_run, "errors": errs, "report": report, "log": LOG_LINES[-150:]}
        state.save()
        host.save_file(STATE_FILE, "state/history.json", "Update history [skip ci]")
        return 0

    if args.mode == "scripttest":    # write (not film) the next episode and a two-parter, to check the writing
        import json as _json
        from .common import LOG_LINES, STATE_FILE
        report = []
        from . import hooks as _hooks

        def _hooked(d):              # the on-screen hook check build() runs, so it shows up in practice runs
            if isinstance(d, dict):
                _hooks.fix_hook_text(d.get("part1") if isinstance(d.get("part1"), dict) else d, cfg)
            return d
        for label, fn in (("EPISODE", lambda: story.make(cfg, state, None)),
                          ("TWO-PARTER", lambda: _hooked(scratch._checked_two_part(cfg, state))),
                          ("TIKTOK", lambda: _hooked(tiktok.write(cfg, state)))):
            try:
                report.append(f"{label}: " + _json.dumps(fn(), ensure_ascii=False)[:9000])
            except Exception as e:  # noqa: BLE001
                report.append(f"{label} failed: {e}")
        state.data["last_run"] = {"time": dt.datetime.utcnow().isoformat(timespec="minutes"), "mode": args.mode,
                                  "dry_run": True, "errors": [], "report": report, "log": LOG_LINES[-150:]}
        state.save()
        host.save_file(STATE_FILE, "state/history.json", "Update history [skip ci]")
        return 0

    if args.mode == "motiontest":    # animate frames of a made episode to check the moving-picture effects
        from . import motion
        from .common import LOG_LINES, STATE_FILE
        try:
            vid = motion.selftest(cfg, work)
            url = host.publish([vid], cfg)[vid.name]
            report = [f"Motion test video: {url}"]
        except Exception as e:  # noqa: BLE001
            report = [f"Motion test failed: {e}"]
        log(report[0])
        state.data["last_run"] = {"time": dt.datetime.utcnow().isoformat(timespec="minutes"), "mode": args.mode,
                                  "dry_run": True, "errors": [], "report": report, "log": LOG_LINES[-150:]}
        state.save()
        host.save_file(STATE_FILE, "state/history.json", "Update history [skip ci]")
        return 0

    n_scratch = cfg["per_run"].get("scratch", 1)
    n_clips = cfg["per_run"].get("clips", 1)
    if args.mode == "scratch":
        n_clips = 0
        n_scratch = max(n_scratch, 1)
    elif args.mode == "clip":
        n_scratch = 0
        n_clips = max(n_clips, 1)

    n_story = 1 if args.mode == "story" else 0
    if n_story or args.mode in ("tiktok", "crafted"):
        n_scratch, n_clips = 0, 0

    shorts: list[dict] = []
    errors: list[str] = []
    postponed = []

    if args.mode == "crafted":     # a hand-written, fact-checked Short; when they run out, the writers make one
        try:
            one = crafted.make(cfg, state, work)
            if one:
                shorts.append(one)
            else:
                n_scratch += 1
        except scratch.SkipToday as e:
            log(f"No hand-written Short: {e}")
        except scratch.PicturesUnavailable as e:
            log(f"Hand-written Short waits for the next run: {e}")
        except Exception as e:  # noqa: BLE001
            errors.append(f"crafted: {e}")
            log(f"Hand-written Short failed: {e}")
            traceback.print_exc()

    if args.mode == "tiktok" and cfg.get("tiktok", {}).get("enabled", True):
        try:                     # a trend-based TikTok-only video over a minute long (Creator Rewards)
            shorts.append(tiktok.make(cfg, state, work))
        except scratch.PicturesUnavailable as e:
            log(f"TikTok video postponed: {e}")
            postponed.append({"title": e.title, "recipe": e.recipe, "problems": ["pictures unavailable"],
                              "tries": 0, "date": dt.datetime.utcnow().isoformat(timespec="minutes")})
        except Exception as e:  # noqa: BLE001
            errors.append(f"tiktok: {e}")
            log(f"TikTok video failed: {e}")
            traceback.print_exc()

    for _ in range(n_story):
        try:
            shorts.append(story.make(cfg, state, work))
        except Exception as e:
            errors.append(f"story: {e}")
            log(f"Story episode postponed: {e}")
            traceback.print_exc()
            n_scratch += 1          # still post something today

    if args.mode == "story":
        try:                     # Sundays: the week's episodes as one long video (watch hours, 1-min+ TikTok)
            comp = compile.weekly(cfg, state, work)
            if comp:
                shorts.append(comp)
        except Exception as e:  # noqa: BLE001
            errors.append(f"compilation: {e}")
            log(f"Weekly compilation failed: {e}")
            traceback.print_exc()

    for _ in range(n_clips):
        try:
            shorts += clip.make(cfg, state, work)
        except Exception as e:
            errors.append(f"clip: {e}")
            log(f"Clip failed: {e}")
            traceback.print_exc()
            if cfg["per_run"].get("fallback_to_scratch", True):
                n_scratch += 1

    for _ in range(n_scratch):
        try:
            shorts.append(scratch.make(cfg, state, work))
        except scratch.SkipToday as e:
            log(f"No new standalone: {e}")
        except scratch.PicturesUnavailable as e:
            log(f"Standalone postponed: {e}")
            postponed.append({"title": e.title, "recipe": e.recipe, "problems": ["pictures unavailable"],
                              "tries": 0, "date": dt.datetime.utcnow().isoformat(timespec="minutes")})
        except Exception as e:
            errors.append(f"scratch: {e}")
            log(f"Scratch video failed: {e}")
            traceback.print_exc()

    # Give one video that failed in an earlier run another chance (kept so nothing is wasted).
    held = state.data.setdefault("held", [])
    made_now = {_post_key(s.get("title", "")) for s in shorts}
    made_words = [(_post_key(s.get("title", ""))[1], _words(s.get("title"), s.get("topic"))) for s in shorts]
    for item in list(held):
        recipe = item.get("recipe") or {}
        ep = recipe.get("ep") or {}
        title = (recipe.get("idea") or {}).get("title") or item.get("title", "")
        key = _post_key(title, ep.get("part") if ep.get("of") else None)
        words = _words(title, (recipe.get("idea") or {}).get("topic"))
        clash = any(same_subject(words, w) and not (key[1] and part and key[1] != part) for part, w in made_words)
        if already_posted(state, item) or key in made_now or clash:
            log(f"Dropping a held video that was already posted or made this run: {item.get('title', '')}")
            held.remove(item)
    urgent = args.mode == "crafted" and os.environ.get("GITHUB_EVENT_NAME") == "workflow_dispatch"   # sent by hand: just this one
    if held and not args.dry_run and not urgent:
        item = held.pop(0)
        try:
            log(f"Retrying a held video: {item.get('title', '')}")
            kind = (item.get("recipe") or {}).get("kind", "scratch")
            old = {"kind": kind, "title": item.get("title", ""), "recipe": item["recipe"],
                   "bad_scenes": item.get("bad_scenes") or []}
            laptop.reject(old["bad_scenes"])
            mod = tiktok if kind == "tiktok" else scratch
            s = mod.remake(old, item.get("problems", []), cfg, work, int(item.get("tries", 0)) + 3)
            s["held_item"] = item
            shorts.append(s)
        except scratch.PicturesUnavailable:
            log("Held video waits: no pictures available yet")
            held.append(item)                 # not its fault: no try used
        except Exception as e:
            log(f"Held video could not be rebuilt: {e}")
            item["tries"] = int(item.get("tries", 0)) + 1
            if item["tries"] < 3:
                held.append(item)

    if postponed and not args.dry_run:      # made next run, when pictures can be drawn again
        state.data["held"] = (postponed + held)[:10]

    # Quality check every video; refurbish the ones that fail before deciding draft or live.
    verdicts = {}
    if not args.dry_run or args.test:
        checked = []
        for s in shorts:
            if s.get("skip_qc"):              # built only from episodes that already passed
                checked.append(s)
                verdicts[id(s)] = (True, [])
                continue
            tries = 1 if s.get("held_item") else int(cfg.get("quality", {}).get("max_repairs", 2))
            if s.get("kind") == "story":      # each redraw costs ~3,000 of the 10,000 free daily image units
                tries = min(tries, int(cfg.get("story", {}).get("max_repairs", 1)))
            if args.test:
                tries = 0                     # practice run: report the verdict, don't repair
            s, passed, problems = quality_pass(s, cfg, work, tries)
            checked.append(s)
            verdicts[id(s)] = (passed, problems)
        shorts = checked

    # Keep a copy of every finished video in out/ (uploaded as a workflow artifact).
    for s in shorts:
        dst = OUT / s["path"].name
        shutil.copy2(s["path"], dst)
        s["path"] = dst
        s["text"] = post_text(s, cfg)
        s["texts"] = {p: post_text(s, cfg, p) for p in cfg["platforms"]}
    state.save()

    report = [f"Shorts Autopilot run {dt.datetime.utcnow():%Y-%m-%d %H:%M} UTC"]
    if shorts and not args.dry_run:
        urls = host.publish([s["path"] for s in shorts], cfg, ai={s["path"] for s in shorts if publish.needs_ai_label(s, cfg)})
        for s in shorts:
            url = urls[s["path"].name]
            log(f"Posting: {s['title']}")
            passed, problems = verdicts.get(id(s), (True, []))
            pcfg = cfg if passed else dict(cfg, review_mode=True)   # failed check -> draft for the owner
            try:                                  # Facebook Reels take up to 90 s; longer goes up as a video post
                d = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                                          str(s["path"])], capture_output=True, text=True, timeout=60).stdout.strip())
                if d > 90:
                    s.setdefault("fb_type", "post")
            except Exception:  # noqa: BLE001
                pass
            if not passed and not cfg.get("review_mode", True):   # drafts seem to use up Buffer's daily YouTube room
                pcfg["platforms"] = {p: r for p, r in cfg["platforms"].items() if p != "youtube"}
            if s.get("only_platforms"):          # a video limited to some platforms
                pcfg = dict(pcfg, platforms={p: r for p, r in pcfg["platforms"].items() if p in s["only_platforms"]})
            results = publish.post_everywhere(s, url, pcfg)
            state.add_post({"date": dt.datetime.utcnow().isoformat(timespec="minutes"), "kind": s["kind"],
                            "title": s["title"], "theme": s.get("theme", ""), "source": s.get("source", ""), "topic": s.get("topic", ""), "file": s["path"].name, "results": results, "voice": s.get("voice", ""),
                            "quality": "passed" if passed else problems})
            ok = [p for p, r in results.items() if r.startswith("ok")]
            bad = [p for p, r in results.items() if not r.startswith("ok")]
            verb = "drafted" if pcfg.get("review_mode", True) else "posted"
            line = f"• {s['title']} ({s['kind']})\n  {verb}: {', '.join(ok) or 'none'}"
            if bad:
                line += f" | failed: {', '.join(bad)}"
            if s.get("voice"):
                line += f"\n  voice: {s['voice']}"
            if s.get("kind") == "story" and passed:
                story.commit(state, s, cfg)            # episode counts only once it is good enough
            if s.get("held_item") and passed:
                line += "\n  (a repaired version of a video held earlier)"
            if not passed:
                line += "\n  held as draft: " + "; ".join(problems)
                item = s.get("held_item") or {"title": s["title"], "tries": 0}
                if s.get("kind") in ("scratch", "tiktok"):   # keep the script; the next run rebuilds it
                    item.update(recipe=s["recipe"], problems=problems, bad_scenes=s.get("bad_scenes") or [],
                                date=dt.datetime.utcnow().isoformat(timespec="minutes"),
                                tries=int(item.get("tries", 0)) + (1 if s.get("held_item") else 0))
                    if item["tries"] < 3:
                        state.data["held"] = (state.data.get("held", []) + [item])[-10:]
                        line += "\n  kept: it will be refurbished and retried next run"
                    elif (s["recipe"].get("ep") or {}).get("part") == 1 and (s["recipe"].get("ep") or {}).get("of"):
                        state.data.pop("part2_pending", None)    # never post a Part 2 without its Part 1
                else:
                    line += "\n  this episode will be remade next run"
            report.append(f"{line}\n  {url}")
        state.save()
    elif shorts:
        urls = host.publish([s["path"] for s in shorts], cfg) if args.test else {}
        for s in shorts:
            v = verdicts.get(id(s))
            line = f"• (dry run) {s['title']} -> out/{s['path'].name}"
            if args.test:
                line += f"\n  quality: {'passed' if v and v[0] else v[1] if v else 'not checked'}"
                line += f"\n  video: {urls.get(s['path'].name, '')}"
            report.append(line)
    sp = story._spend_today()
    cf_usd = max(sp["cf_neurons"] - 10000, 0) * 0.011 / 1000    # Workers Paid: 10,000 neurons a day included
    report.append(f"Paid pictures today: Cloudflare ~{sp['cf_neurons']:,} neurons (~${cf_usd:.2f}), "
                  f"Pollinations ~${sp['poll_usd']:.2f}")
    if errors:
        report.append("Problems: " + " | ".join(errors)[:1200])
    log("\n".join(report))
    notify(report)
    insight_lines: list[str] = []
    try:                               # how every posted video is doing, on every platform
        from . import insights
        idata = insights.collect(cfg)
        insight_lines = insights.summary(idata).splitlines()
        host.save_file(insights.FILE, "state/insights.json", "Update insights [skip ci]")
        if not args.dry_run:
            from . import upkeep
            state.data.setdefault("last_run", {})["errors"] = errors
            report += upkeep.run(cfg, state, idata)
    except Exception as e:  # noqa: BLE001
        log(f"Insights not updated: {e}")
    from .common import LOG_LINES
    state.data["last_run"] = {"time": dt.datetime.utcnow().isoformat(timespec="minutes"), "mode": args.mode,
                              "dry_run": bool(args.dry_run), "errors": errors, "report": report,
                              "insights": insight_lines, "log": LOG_LINES[-150:]}
    state.save()
    try:
        from .common import STATE_FILE
        host.save_file(STATE_FILE, "state/history.json", "Update history [skip ci]")
    except Exception as e:
        log(f"History not saved: {e}")
    shutil.rmtree(work, ignore_errors=True)
    return 0 if shorts else 1


if __name__ == "__main__":
    raise SystemExit(main())
