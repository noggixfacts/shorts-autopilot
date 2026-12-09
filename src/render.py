"""FFmpeg building blocks for vertical shorts."""
from __future__ import annotations

import random
import shutil
from pathlib import Path

from .common import FONTS_DIR, MUSIC_DIR, duration, run

# Final encode: best quality for the platforms to re-compress from (slower preset, lower CRF)
X264 = ["-c:v", "libx264", "-preset", "slow", "-crf", "18", "-maxrate", "6M", "-bufsize", "12M", "-tune", "animation",
        "-profile:v", "high", "-pix_fmt", "yuv420p"]


def _fill(cfg: dict) -> str:
    v = cfg["video"]
    return (f"scale={v['width']}:{v['height']}:force_original_aspect_ratio=increase,"
            f"crop={v['width']}:{v['height']},fps={v['fps']},setsar=1")


def stock_segment(src: Path, seconds: float, out: Path, cfg: dict, offset: float = 0.0) -> Path:
    """Cut a silent, vertical, exact-length segment from a stock clip (looping if short)."""
    src_len = duration(src)
    start = offset if src_len > seconds + offset else 0.0
    cmd = ["ffmpeg", "-y", "-v", "error"]
    if src_len < seconds:
        cmd += ["-stream_loop", "-1"]
    cmd += ["-ss", f"{start:.2f}", "-i", str(src), "-t", f"{seconds:.3f}",
            "-vf", _fill(cfg), "-an", *X264, str(out)]
    run(cmd)
    return out


def concat(parts: list[Path], out: Path) -> Path:
    lst = out.with_suffix(".txt")
    lst.write_text("".join(f"file '{p.resolve()}'\n" for p in parts), encoding="utf-8")
    run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(lst),
         "-c", "copy", str(out)])
    return out


def _fonts_dir_for(workdir: Path) -> str:
    """Copy bundled fonts next to the job so the ass filter path has no special characters."""
    dst = workdir / "fonts"
    if not dst.exists():
        FONTS_DIR.mkdir(parents=True, exist_ok=True)
        shutil.copytree(FONTS_DIR, dst)
    return "fonts"


def _music() -> Path | None:
    tracks = sorted(MUSIC_DIR.glob("*.mp3")) if MUSIC_DIR.exists() else []
    return random.choice(tracks) if tracks else None


def finish_scratch(video: Path, voice: Path, ass: Path, out: Path, cfg: dict, music: Path | None = None) -> Path:
    """Burn captions, add voice and the video's own composed music bed (src/music.py), which is
    ducked under the voice so every word stays clear."""
    workdir = out.parent
    fonts = _fonts_dir_for(workdir)
    composed = music is not None
    music = music or (None if (cfg.get("music") or {}).get("enabled", True) else _music())
    cmd = ["ffmpeg", "-y", "-v", "error", "-i", video.name, "-i", voice.name]
    vf = f"[0:v]ass={ass.name}:fontsdir={fonts}[v]"
    if music and composed:
        m = cfg.get("music") or {}
        cmd += ["-i", str(music.resolve())]
        # the voice is levelled on its own first, so the loudness step never pumps the music up in pauses
        af = (f"[1:a]aformat=channel_layouts=stereo,loudnorm=I=-14:TP=-2,asplit=2[v1][v2];"
              f"[2:a]aformat=channel_layouts=stereo,volume={m.get('volume', 1.0)}[m];"
              f"[m][v2]sidechaincompress=threshold={m.get('duck_threshold', 0.02)}:ratio={m.get('duck_ratio', 6)}:"
              f"attack=20:release=400[md];"
              f"[v1][md]amix=inputs=2:duration=first:normalize=0:dropout_transition=0,alimiter=limit=0.89[a]")
    elif music:
        cmd += ["-stream_loop", "-1", "-i", str(music.resolve())]
        af = (f"[2:a]volume={cfg['video'].get('music_volume', 0.08)}[m];"
              f"[1:a][m]amix=inputs=2:duration=first:dropout_transition=0,loudnorm=I=-14:TP=-1.5[a]")
    else:
        af = "[1:a]loudnorm=I=-14:TP=-1.5[a]"
    cmd += ["-filter_complex", f"{vf};{af}", "-map", "[v]", "-map", "[a]", *X264,
            "-c:a", "aac", "-b:a", "160k", "-ar", "44100", "-shortest",
            "-movflags", "+faststart", out.name]
    run(cmd, cwd=workdir)
    return out


def render_clip(src: Path, start: float, seconds: float, ass: Path, out: Path, cfg: dict) -> Path:
    """Cut a moment from a landscape video into a captioned 9:16 short."""
    v = cfg["video"]
    W, H, fps = v["width"], v["height"], v["fps"]
    workdir = out.parent
    fonts = _fonts_dir_for(workdir)
    if cfg["clips"].get("layout", "blur") == "crop":
        base = f"[0:v]{_fill(cfg)}[base]"
    else:
        base = (f"[0:v]split=2[a][b];"
                f"[a]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},"
                f"gblur=sigma=40,eq=brightness=-0.12[bg];"
                f"[b]scale={W}:-2[fg];[bg][fg]overlay=(W-w)/2:(H-h)/2,fps={fps},setsar=1[base]")
    fc = f"{base};[base]ass={ass.name}:fontsdir={fonts}[v];[0:a]loudnorm=I=-14:TP=-1.5[a]"
    run(["ffmpeg", "-y", "-v", "error", "-ss", f"{start:.3f}", "-i", str(src.resolve()),
         "-t", f"{seconds:.3f}", "-filter_complex", fc, "-map", "[v]", "-map", "[a]",
         *X264, "-c:a", "aac", "-b:a", "160k", "-ar", "44100",
         "-movflags", "+faststart", out.name], cwd=workdir)
    return out
