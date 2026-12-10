"""AI video clips made on Hamid's laptop (Wan 2.2 image-to-video, see laptop/ in the docs).

The laptop draws and animates a planned script's shots overnight; the clips are stored on the repo's
"laptop" branch as clips/<key>.mp4 (544x960, 16 fps), key = first 14 hex chars of sha1(shot scene).
When a video is built, any shot with a clip uses it instead of a still picture animated by motion.py.
Everything here is optional: no branch, no clip or any error simply means the normal path is used."""
import hashlib
import subprocess
from pathlib import Path

from .common import log, run

_FETCHED: bool | None = None


def key(scene: str) -> str:
    return hashlib.sha1(str(scene).strip().encode()).hexdigest()[:14]


def _fetch() -> bool:
    global _FETCHED
    if _FETCHED is None:
        r = subprocess.run(["git", "fetch", "--depth", "1", "origin", "+refs/heads/laptop:refs/remotes/origin/laptop"],
                           capture_output=True, text=True)
        _FETCHED = r.returncode == 0
        if not _FETCHED:
            log("Laptop clips: none available (no laptop branch)")
    return _FETCHED


def clip_for(scene: str, job: Path) -> Path | None:
    """The laptop's clip for this shot, copied into the job folder, or None."""
    try:
        if not scene or not _fetch():
            return None
        name = f"clips/{key(scene)}.mp4"
        data = subprocess.run(["git", "show", f"origin/laptop:{name}"], capture_output=True)
        if data.returncode != 0 or len(data.stdout) < 20000:
            return None
        out = job / f"laptop_{key(scene)}.mp4"
        out.write_bytes(data.stdout)
        return out
    except Exception as e:  # noqa: BLE001
        log(f"Laptop clip lookup failed ({e})")
        return None


def first_frame(clip: Path, out: Path) -> Path:
    run(["ffmpeg", "-y", "-v", "error", "-i", str(clip), "-frames:v", "1", str(out)])
    return out


def _duration(clip: Path) -> float:
    s = run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(clip)]).strip()
    return float(s or 0)


def segment(clip: Path, frames: int, out: Path, cfg: dict, index: int, last: bool = False) -> Path:
    """Turn a laptop clip into a shot of exactly `frames` frames: smooth to the video's fps, enlarge to full
    size, slow down a little if the line is longer than the clip (at most 1.5x), then hold the last frame."""
    from .story import LOOK
    v = cfg["video"]
    W, H, fps = v["width"], v["height"], v["fps"]
    need = frames / fps
    have = max(_duration(clip), 0.5)
    slow = min(max(need / have, 1.0), 1.5)
    vf = (f"setpts={slow:.4f}*PTS,minterpolate=fps={fps}:mi_mode=mci:mc_mode=aobmc:me_mode=bidir:vsbmc=1,"
          f"scale={W}:{H}:flags=lanczos,unsharp=5:5:0.5:5:5:0.0,setsar=1,{LOOK},"
          f"tpad=stop_mode=clone:stop_duration={need + 1:.2f}")
    fade = 2 / fps
    if index > 0:
        vf += f",fade=t=in:st=0:d={fade:.3f}:color=0x1a0d08"
    if last:
        vf += f",fade=t=out:st={max(need - 0.35, 0):.3f}:d=0.35:color=0x1a0d08"
    run(["ffmpeg", "-y", "-v", "error", "-i", str(clip), "-vf", vf, "-frames:v", str(frames), "-r", str(fps), "-an",
         "-c:v", "libx264", "-preset", "veryfast", "-crf", "16", "-pix_fmt", "yuv420p", str(out)])
    return out
