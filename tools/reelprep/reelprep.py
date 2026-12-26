"""Noggix ReelPrep: turns raw Gemini / Flow videos into post-ready reels.

For every video in "1 - Drop videos here" it:
  * listens to the voiceover and adds word-by-word captions in the Noggix style
  * upscales to 1080x1920 (vertical)
  * adds a half-second black beat and an end card ("FOLLOW FOR PART 2" etc.)
  * evens out the loudness for social platforms (-14 LUFS)
and saves the result in "2 - Ready to post", with a transcript next to it.
The original is moved to "originals". Settings live in settings.ini.

Then it uploads every reel in "2 - Ready to post" to the channel repo (the "reels" branch). The cloud
autopilot posts two a day to YouTube, TikTok, Instagram and Facebook: the oldest FACT video (any file
with "fact" in its name) at about 11:41 am Melbourne time and the oldest STORY part ("... part 2") at
about 6:41 pm. Once a reel is posted, the next run moves it to "3 - Posted".
"""
from __future__ import annotations

import configparser
import json
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
import os
import warnings

# quiet the speech-model download (harmless Windows symlink and "unauthenticated" notices)
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
os.environ.setdefault("HF_HUB_VERBOSITY", "error")
os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")
warnings.filterwarnings("ignore", module="huggingface_hub")

HERE = Path(__file__).resolve().parent
INBOX = HERE / "1 - Drop videos here"
READY = HERE / "2 - Ready to post"
ORIG = HERE / "originals"
WORK = HERE / "work"
POSTED = HERE / "3 - Posted"
GIT = HERE.parent / "tools" / "git" / "cmd" / "git.exe"
REPO_URL = "https://github.com/noggixfacts/shorts-autopilot.git"
FONTS = HERE / "fonts"
VIDEO_EXT = {".mp4", ".mov", ".m4v", ".webm", ".mkv"}

W, H = 1080, 1920        # set per video: vertical 1080x1920, or 1920x1080 for a landscape source
HIGHLIGHT = r"{\c&H00E5FF&\fscx110\fscy110}"   # gold, slightly bigger (ASS colours are BGR)


# ---------------------------------------------------------------- settings
def load_settings() -> dict:
    cp = configparser.ConfigParser()
    cp.read(HERE / "settings.ini", encoding="utf-8")
    s = cp["reelprep"] if cp.has_section("reelprep") else {}
    g = lambda k, d: (s.get(k, d) if s else d)
    return {
        "model": g("whisper_model", "medium.en"),
        "words": int(g("words_per_caption", "3")),
        "end_card": g("end_card", "FOLLOW FOR THE NEXT PART"),
        "end_top": g("end_card_top_line", "TO BE CONTINUED"),
        "fact_top": g("fact_end_card_top_line", "A NEW FACT EVERY DAY"),
        "fact_end": g("fact_end_card", "FOLLOW NOGGIX FACTS"),
        "end_seconds": float(g("end_card_seconds", "1.6")),
        "black_seconds": float(g("black_beat_seconds", "0.5")),
        "captions": g("captions", "on").lower() != "off",
    }


def is_fact(name: str) -> bool:
    return "fact" in name.lower()


def end_card_for(name: str, st: dict) -> tuple[str, str]:
    """File names steer the end card: 'fact' -> FOLLOW NOGGIX FACTS, 'part 1' -> FOLLOW FOR PART 2,
    'final' -> THE END."""
    low = name.lower()
    if is_fact(name):
        return st["fact_top"], st["fact_end"]
    if re.search(r"\b(final|finale|the end)\b", low):
        return "THE END", "FOLLOW FOR MORE STORIES"
    m = re.search(r"part\s*[-_ ]?\s*(\d+)", low)
    if m:
        return st["end_top"], f"FOLLOW FOR PART {int(m.group(1)) + 1}"
    return st["end_top"], st["end_card"]


# ---------------------------------------------------------------- tools
def ffmpeg_exe() -> str:
    local = HERE / "ffmpeg" / "bin" / ("ffmpeg.exe" if sys.platform == "win32" else "ffmpeg")
    if local.exists():
        return str(local)
    found = shutil.which("ffmpeg")
    if found:
        return found
    sys.exit("ffmpeg was not found. Run 'Prep Reels.bat' again so it can download it.")


def probe_size(ff: str, path: Path) -> tuple[int, int]:
    r = subprocess.run([ff, "-hide_banner", "-i", str(path)], capture_output=True, text=True,
                       encoding="utf-8", errors="ignore")
    m = re.search(r"Stream #.*Video:.*?(\d{2,5})x(\d{2,5})", r.stderr)
    w, h = (int(m.group(1)), int(m.group(2))) if m else (1080, 1920)
    if re.search(r"rotate\s*:\s*-?(90|270)|rotation of -?90", r.stderr):
        w, h = h, w
    return w, h


def probe(ff: str, path: Path) -> tuple[float, bool]:
    """Duration in seconds and whether the file has sound."""
    r = subprocess.run([ff, "-hide_banner", "-i", str(path)], capture_output=True, text=True,
                       encoding="utf-8", errors="ignore")
    m = re.search(r"Duration:\s*(\d+):(\d+):([\d.]+)", r.stderr)
    if not m:
        raise RuntimeError("could not read this video")
    dur = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
    return dur, bool(re.search(r"Stream #.*Audio:", r.stderr))


# ---------------------------------------------------------------- speech -> words
_model = None


def transcribe(path: Path, st: dict) -> list[dict]:
    global _model
    from faster_whisper import WhisperModel
    if _model is None:
        print(f"   loading the speech model ({st['model']}), first time downloads it...")
        _model = WhisperModel(st["model"], device="cpu", compute_type="int8")
    # decode with ffmpeg ourselves (PyAV versions differ between machines and broke decoding in the cloud)
    import numpy as np
    pcm = subprocess.run([ffmpeg_exe(), "-v", "error", "-i", str(path), "-ac", "1", "-ar", "16000", "-f", "s16le", "-"],
                         capture_output=True, check=True).stdout
    audio = np.frombuffer(pcm, np.int16).astype(np.float32) / 32768.0
    segs, _ = _model.transcribe(audio, language="en", word_timestamps=True, beam_size=5,
                                # a punctuated example makes Whisper write "6:14 a.m." and full sentences
                                initial_prompt="At 6:14 a.m., the ocean disappeared. Then I looked back.",
                                vad_filter=True, vad_parameters={"min_silence_duration_ms": 300},
                                condition_on_previous_text=False)
    words = []
    for s in segs:
        # drop what Whisper "hears" in music and sound effects
        if s.no_speech_prob > 0.6 and s.avg_logprob < -0.8:
            continue
        for w in (s.words or []):
            t = w.word.strip()
            if not t:
                continue
            # glue pieces Whisper splits off ("a" ".m.", "6" ":14") back onto the word before
            if words and (t[0] in ".,:;!?%'" or (t[0].isdigit() and words[-1]["word"].endswith(":"))):
                words[-1]["word"] += t
                words[-1]["end"] = float(w.end)
                continue
            words.append({"word": t, "start": float(w.start), "end": float(w.end)})
    # times Whisper writes as "614 a.m." -> "6:14 a.m."
    for i, w in enumerate(words[:-1]):
        if re.fullmatch(r"\d{3,4}", w["word"]) and re.match(r"[ap]\.?m\.?", words[i + 1]["word"].lower()):
            w["word"] = w["word"][:-2] + ":" + w["word"][-2:]
    return words


# ---------------------------------------------------------------- captions (.ass)
def _t(sec: float) -> str:
    sec = max(sec, 0.0)
    return f"{int(sec // 3600)}:{int(sec % 3600 // 60):02d}:{sec % 60:05.2f}"


def _esc(text: str) -> str:
    return text.replace("\\", "").replace("{", "(").replace("}", ")").replace("\n", " ").strip()


def header() -> str:
    return f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Cap,Anton,96,&H00FFFFFF,&H000000FF,&H00000000,&H78000000,0,0,0,0,100,100,1,0,1,7,3,2,70,70,{int(H * (0.27 if H > W else 0.11))},1
Style: Top,Anton,58,&H00FFFFFF,&H000000FF,&H00000000,&H00000000,0,0,0,0,100,100,6,0,1,0,0,5,90,90,0,1
Style: Outro,Anton,78,&H00101010,&H000000FF,&H0000E5FF,&H0000E5FF,0,0,0,0,100,100,1,0,3,22,0,5,90,90,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


def caption_ass(words: list[dict], per_line: int, out: Path) -> None:
    groups, cur = [], []
    for i, w in enumerate(words):
        cur.append(dict(w, word=_esc(w["word"])))
        nxt = words[i + 1] if i + 1 < len(words) else None
        punct = w["word"].rstrip().endswith((".", "!", "?", ",", ":", ";"))
        pause = nxt is not None and nxt["start"] - w["end"] > 0.45
        if len(cur) >= per_line or punct or pause or nxt is None:
            groups.append(cur)
            cur = []
    lines = []
    for gi, g in enumerate(groups):
        nstart = groups[gi + 1][0]["start"] if gi + 1 < len(groups) else None
        for wi, w in enumerate(g):
            start = w["start"]
            end = g[wi + 1]["start"] if wi + 1 < len(g) else w["end"]
            if wi + 1 == len(g) and nstart is not None and nstart - end < 0.35:
                end = nstart
            end = max(end, start + 0.08)
            txt = " ".join((f"{HIGHLIGHT}{x['word'].upper()}{{\\r}}" if j == wi else x["word"].upper())
                           for j, x in enumerate(g))
            lines.append(f"Dialogue: 1,{_t(start)},{_t(end)},Cap,,0,0,0,,{txt}")
    out.write_text(header() + "\n".join(lines) + "\n", encoding="utf-8")


def end_card_ass(top: str, main: str, black: float, total: float, out: Path) -> None:
    pop = r"{\fad(200,0)\t(0,250,\fscx108\fscy108)\t(250,450,\fscx100\fscy100)}"
    lines = [
        f"Dialogue: 1,{_t(black)},{_t(total + 1)},Top,,0,0,0,,{{\\fad(250,0)\\pos({W // 2},{int(H * 0.44)})}}{_esc(top).upper()}",
        f"Dialogue: 2,{_t(black + 0.15)},{_t(total + 1)},Outro,,0,0,0,,{pop}{{\\pos({W // 2},{int(H * 0.52)})}}{_esc(main).upper()}",
    ]
    out.write_text(header() + "\n".join(lines) + "\n", encoding="utf-8")


# ---------------------------------------------------------------- render
def render(ff: str, src: Path, words: list[dict], st: dict, dst: Path) -> float:
    WORK.mkdir(exist_ok=True)
    for f in ("caps.ass", "card.ass"):
        (WORK / f).unlink(missing_ok=True)
    global W, H
    sw, sh = probe_size(ff, src)
    W, H = (1920, 1080) if sw > sh * 1.1 else (1080, 1920)     # keep landscape videos landscape
    dur, has_audio = probe(ff, src)
    tail = st["black_seconds"] + st["end_seconds"]
    caption_ass(words if st["captions"] else [], st["words"], WORK / "caps.ass")
    top, main = end_card_for(src.stem, st)
    end_card_ass(top, main, st["black_seconds"], tail, WORK / "card.ass")
    src_local = "in" + src.suffix.lower()
    shutil.copy(src, WORK / src_local)

    fit = (f"scale={W}:{H}:force_original_aspect_ratio=decrease:flags=lanczos,"
           f"pad={W}:{H}:(ow-iw)/2:(oh-ih)/2:black,setsar=1,fps=30")
    fonts = "fonts"  # relative to WORK (copied below) keeps Windows paths out of the filter
    if not (WORK / fonts).exists():
        shutil.copytree(FONTS, WORK / fonts)
    a0 = "[0:a]" if has_audio else "[3:a]"
    fc = (f"[0:v]{fit},subtitles=caps.ass:fontsdir={fonts}[v0];"
          f"[1:v]subtitles=card.ass:fontsdir={fonts},setsar=1[v1];"
          f"{a0}aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo,atrim=0:{dur:.3f}[a0];"
          f"[2:a]aformat=sample_fmts=fltp:channel_layouts=stereo,atrim=0:{tail:.3f}[a1];"
          f"[v0][a0][v1][a1]concat=n=2:v=1:a=1[v][a];"
          f"[a]loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000[ao]")
    cmd = [ff, "-hide_banner", "-loglevel", "error", "-y",
           "-i", src_local,
           "-f", "lavfi", "-i", f"color=c=black:s={W}x{H}:r=30:d={tail:.3f}",
           "-f", "lavfi", "-i", f"anullsrc=r=48000:cl=stereo:d={tail:.3f}",
           "-f", "lavfi", "-i", f"anullsrc=r=48000:cl=stereo:d={dur:.3f}",
           "-filter_complex", fc, "-map", "[v]", "-map", "[ao]",
           "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p",
           "-profile:v", "high", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
           "out.mp4"]
    r = subprocess.run(cmd, cwd=WORK, capture_output=True, text=True, encoding="utf-8", errors="ignore")
    if r.returncode != 0 or not (WORK / "out.mp4").exists():
        raise RuntimeError("ffmpeg failed:\n" + r.stderr[-1500:])
    shutil.move(str(WORK / "out.mp4"), dst)
    (WORK / src_local).unlink(missing_ok=True)
    return dur + tail


def replace_old(source: str) -> None:
    """Remaking a video (same file name dropped in again) replaces the older ready version."""
    for j in READY.glob("*.json"):
        try:
            if json.loads(j.read_text(encoding="utf-8")).get("source") != source:
                continue
        except (OSError, ValueError):
            continue
        dest = ORIG / "replaced"
        dest.mkdir(parents=True, exist_ok=True)
        for f in (j.with_suffix(".mp4"), j, j.with_suffix(".txt")):
            if f.exists():
                shutil.move(str(f), unique(dest / f.name))
        print(f"   replacing the older version: {j.stem}")


def unique(path: Path) -> Path:
    if not path.exists():
        return path
    for i in range(2, 999):
        p = path.with_name(f"{path.stem} ({i}){path.suffix}")
        if not p.exists():
            return p
    return path


def _git(*args, cwd=None, check=True, interactive=False):
    env = dict(os.environ) if interactive else dict(os.environ, GCM_INTERACTIVE="never", GIT_TERMINAL_PROMPT="0")
    r = subprocess.run([str(GIT), *args], cwd=cwd, capture_output=True, text=True, env=env,
                       encoding="utf-8", errors="ignore")
    if check and r.returncode != 0:
        raise RuntimeError((r.stderr or r.stdout)[-400:])
    return r


def _rmtree(path: Path) -> None:
    import os, stat
    def onerr(func, p, _):          # git's object files are read-only on Windows
        os.chmod(p, stat.S_IWRITE)
        func(p)
    if path.exists():
        shutil.rmtree(path, onerror=onerr)


def _history() -> dict:
    """The channel's post log, read with the laptop's GitHub sign-in (so it also works on a private project)."""
    d = WORK / "history"
    _rmtree(d)
    d.mkdir(parents=True)
    _git("init", "-q", cwd=d)
    _git("fetch", "-q", "--depth", "1", REPO_URL, "main", cwd=d)
    text = _git("show", "FETCH_HEAD:state/history.json", cwd=d).stdout
    _rmtree(d)
    return json.loads(text)


def sync() -> None:
    """Move reels the cloud has posted to "3 - Posted" and upload the rest for posting."""
    POSTED.mkdir(exist_ok=True)
    try:
        hist = _history()
        posted = {p.get("reel") for p in hist.get("posts", []) if p.get("kind") == "reel"}
        for v in sorted(READY.glob("*.mp4")):
            if v.name in posted:
                for f in (v, v.with_suffix(".json"), v.with_suffix(".txt")):
                    if f.exists():
                        shutil.move(str(f), unique(POSTED / f.name))
                print(f"   posted already: {v.name} -> {POSTED.name}")
    except Exception as e:  # noqa: BLE001
        print(f"   (could not check which reels are posted: {e})")

    queue = sorted(READY.glob("*.mp4"))
    if not GIT.exists():
        print(f"Upload skipped: git was not found at {GIT}.")
        return
    print(f"Uploading {len(queue)} reel(s) waiting to be posted...")
    br = WORK / "reels-branch"
    _rmtree(br)
    br.mkdir(parents=True)
    _git("init", "-q", cwd=br)
    _git("checkout", "-q", "-b", "reels", cwd=br)
    for v in queue:
        shutil.copy2(v, br / v.name)
        if v.with_suffix(".json").exists():
            shutil.copy2(v.with_suffix(".json"), br / v.with_suffix(".json").name)
    (br / "README.md").write_text("Reels from the laptop's ReelPrep, waiting to be posted (one a day).\n",
                                  encoding="utf-8")
    _git("add", "-A", cwd=br)
    _git("-c", "user.name=Noggix ReelPrep", "-c", "user.email=laptop@noggix.invalid",
         "commit", "-q", "-m", f"{len(queue)} reel(s) waiting to be posted", cwd=br)
    r = _git("push", "-f", REPO_URL, "reels:reels", cwd=br, check=False)
    if r.returncode != 0 and re.search(r"Username|interactivity|Authentication|403", r.stderr or ""):
        print("GitHub sign-in needed: a sign-in window opens. Sign in as noggixfacts and approve.")
        r = _git("push", "-f", REPO_URL, "reels:reels", cwd=br, check=False, interactive=True)
    if r.returncode != 0:
        print("UPLOAD FAILED. Run D:\\NoggixStudio\\github-signin.bat once, then run Prep Reels.bat again.")
        print((r.stderr or "")[-300:])
        return
    _rmtree(br)
    if queue:
        nf = sum(is_fact(v.stem) for v in queue)
        print(f"Uploaded: {nf} fact video(s) and {len(queue) - nf} story part(s) waiting.")
        print("Every day the autopilot posts the oldest fact video at about 11:41 am and the oldest")
        print("story part at about 6:41 pm (Melbourne time).")
    else:
        print("Nothing waiting to be posted.")


def main() -> None:
    for d in (INBOX, READY, ORIG, POSTED):
        d.mkdir(exist_ok=True)
    st = load_settings()
    vids = sorted(p for p in INBOX.iterdir() if p.suffix.lower() in VIDEO_EXT)
    if not vids:
        print(f'No new videos in "{INBOX.name}".')
        sync()
        return
    ff = ffmpeg_exe()
    print(f"Found {len(vids)} video(s).\n")
    ok = 0
    for n, src in enumerate(vids, 1):
        t0 = time.time()
        print(f"[{n}/{len(vids)}] {src.name}")
        try:
            words = []
            if st["captions"]:
                print("   listening to the voiceover...")
                words = transcribe(src, st)
                print(f"   {len(words)} words found")
            replace_old(src.name)
            stem = re.sub(r"[^\w\- ]+", "", src.stem).strip() or "reel"
            dst = unique(READY / f"{stem} - {time.strftime('%Y-%m-%d %H%M')}.mp4")
            print("   adding captions, end card and sound levels...")
            total = render(ff, src, words, st, dst)
            text = " ".join(w["word"] for w in words)
            dst.with_suffix(".txt").write_text(
                f"Transcript of {src.name}\n\n{text}\n", encoding="utf-8")
            pm = re.search(r"part\s*[-_ ]?\s*(\d+)", src.stem.lower())
            dst.with_suffix(".json").write_text(json.dumps({
                "kind": "fact" if is_fact(src.stem) else "story",
                "transcript": text, "part": None if is_fact(src.stem) else (int(pm.group(1)) if pm else None),
                "end_card": " / ".join(end_card_for(src.stem, st)), "source": src.name,
                "duration": round(total, 1), "orientation": "landscape" if W > H else "vertical",
                "made": time.strftime("%Y-%m-%dT%H:%M")}, ensure_ascii=False, indent=1), encoding="utf-8")
            shutil.move(str(src), unique(ORIG / src.name))
            ok += 1
            print(f"   done in {time.time() - t0:.0f}s -> {dst.name}\n")
        except Exception as e:  # keep going with the next video
            print(f"   FAILED: {e}\n   The original stays in the drop folder.\n")
    print(f'Finished: {ok} of {len(vids)} ready in "{READY.name}".\n')
    sync()


if __name__ == "__main__":
    if len(sys.argv) > 2 and sys.argv[1] == "--test-words":   # developer test without the speech model
        import json
        st = load_settings()
        src = Path(sys.argv[2])
        render(ffmpeg_exe(), src, json.loads(Path(sys.argv[3]).read_text()), st,
               READY / "test - ready.mp4")
    else:
        main()
