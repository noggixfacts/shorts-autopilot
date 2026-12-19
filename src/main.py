"""Daily market recap autopilot.

    python -m src.main --video crypto            make and post today's crypto recap
    python -m src.main --video gold --dry-run    make it, don't post (the video is kept as a run artifact)
    python -m src.main --video all --data-only   just fetch and print today's facts and headlines (free, fast)
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
import traceback
from pathlib import Path

from . import analysis, host, make, market, news, publish, writer
from .common import LOG_LINES, ROOT, STATE_FILE, State, load_config, log, slug


def facts_for(cfg: dict, video: dict) -> tuple[dict, dict, str]:
    facts, heads, texts = {}, {}, []
    for sym in video["assets"]:
        a = cfg["assets"][sym]
        a = dict(a, symbol=a.get("symbol", sym))
        rows, src = market.candles(a)
        f = analysis.analyse(a, rows, src)
        key = "XAU" if f["kind"] != "crypto" else sym
        facts[key] = f
        heads[key] = news.headlines(a, hours=int(cfg.get("news_hours", 36)), limit=6 if sym == video["lead"] else 3)
        texts.append(analysis.facts_text(f))
    return facts, heads, "\n\n".join(texts)


def run_video(cfg: dict, vid: str, dry: bool, data_only: bool, state: State) -> None:
    video = dict(cfg["videos"][vid], id=vid)
    today = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)
    if today.isoweekday() not in video.get("days", [1, 2, 3, 4, 5, 6, 7]):
        log(f"{vid}: not scheduled today (UTC weekday {today.isoweekday()})")
        return
    facts, heads, ftext = facts_for(cfg, video)
    lead = facts[video["lead"] if video["lead"] in facts else "XAU"]
    video["lead"] = lead["symbol"] if lead["kind"] == "crypto" else "XAU"
    if lead.get("stale") and not video.get("allow_stale", False):
        log(f"{vid}: the market was closed yesterday ({lead['day']} is the latest session); no video today")
        return
    done = [p for p in state.data["posts"] if p.get("video") == vid and p.get("day") == lead["date"] and p.get("ok")]
    if done and not dry:
        log(f"{vid}: {lead['day']} was already posted")
        return
    log("FACTS\n" + ftext)
    for k, h in heads.items():
        log(f"HEADLINES {k}\n" + news.as_text(h))
    if data_only:
        return
    script = writer.write(cfg, video, list(facts.values()), heads, ftext)
    log("SCRIPT\n" + "\n".join(f"[{s.get('scene', {}).get('type')}/{s.get('scene', {}).get('asset')}] {s['text']}"
                               for s in script["sentences"]))
    board = [{"sym": k, "name": f["asset"], "close": f["close"], "change": f["change"]} for k, f in facts.items()]
    board.sort(key=lambda b: -float(b["change"].rstrip("%")))
    ctx = {"channel": cfg["channel"]["name"], "board": board, "board_title": video.get("board_title", "MARKET BOARD")}
    job = ROOT / "out" / f"{today:%Y%m%d}-{vid}"
    path = make.build(cfg, video, script, facts, ctx, job)
    final = ROOT / "out" / f"{today:%Y%m%d}-{slug(script['title'])}.mp4"
    path.replace(final)
    tags = " ".join("#" + t.lstrip("#").replace(" ", "") for t in script.get("hashtags", [])[:8])
    text = f"{script.get('caption', '')}\n\n{cfg['channel'].get('caption_footer', '')}\n\n{tags}".strip()
    short = {"kind": "recap", "title": script["title"], "text": text, "path": str(final)}
    rec = {"date": today.isoformat(timespec="minutes"), "video": vid, "day": lead["date"], "title": script["title"],
           "ok": False}
    if dry:
        log(f"Dry run: not posting {final.name}")
        return
    url = host.publish([final], cfg)[final.name]
    res = publish.post_everywhere(short, url, cfg)
    rec.update(ok=any(v.startswith("ok") for v in res.values()), results=res, url=url)
    state.add_post(rec)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--video", default="all")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--data-only", action="store_true")
    a = ap.parse_args()
    cfg = load_config()
    state = State()
    vids = list(cfg["videos"]) if a.video == "all" else [a.video]
    failed = False
    for vid in vids:
        try:
            run_video(cfg, vid, a.dry_run, a.data_only, state)
        except Exception as e:  # noqa: BLE001
            failed = True
            log(f"{vid} FAILED: {e}")
            traceback.print_exc()
    if not a.dry_run and not a.data_only:
        state.data["last_log"] = LOG_LINES[-200:]
        state.save()
        host.save_file(STATE_FILE, "state/history.json", "Update history [skip ci]")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
