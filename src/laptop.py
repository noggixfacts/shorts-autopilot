"""AI video clips made on the owner's laptop (Wan 2.2 image-to-video, see laptop/ in the docs).

The laptop draws and animates a planned script's shots overnight; the clips are stored on the repo's
"laptop" branch as clips/<key>.mp4 (544x960, 16 fps), key = first 14 hex chars of sha1(shot scene).
When a video is built, any shot with a clip uses it instead of a still picture animated by motion.py.
Everything here is optional: no branch, no clip or any error simply means the normal path is used."""
import hashlib
import subprocess
from pathlib import Path

from .common import ROOT, log, run

_FETCHED: bool | None = None
# Clips the quality check rejected in this run. Before 17 Dec 2026 a repair rebuilt the video from the very
# same clips (35 of 36), so a TikTok with stray crowds failed, was "repaired" unchanged and then passed.
_REJECTED: set[str] = set()


def reject(scenes) -> None:
    """Don't use the laptop's clip or picture for these shot scenes again in this run: draw them afresh."""
    _REJECTED.update(key(s) for s in scenes or [])


def save_timeline(job: Path, plan: list) -> None:
    """Which shot is on screen when (plan = [(seconds, shot, words)]), so the quality check can name the
    shots behind the frames it rejects."""
    import json
    t, rows = 0.0, []
    for seconds, shot, _ in plan:
        rows.append({"start": round(t, 3), "end": round(t + seconds, 3), "scene": str(shot.get("scene", ""))})
        t += seconds
    (job / "shots.json").write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")


def scenes_at(video: Path, times: list[float]) -> list[str]:
    """The shot scenes on screen at these moments of a freshly built video ([] if unknown)."""
    import json
    try:
        rows = json.loads((Path(video).parent / "shots.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    out = []
    for t in times:
        r = next((x for x in rows if x["start"] <= t < x["end"]), rows[-1] if rows else None)
        if r and r["scene"] and r["scene"] not in out:
            out.append(r["scene"])
    return out


def key(scene: str) -> str:
    return hashlib.sha1(str(scene).strip().encode()).hexdigest()[:14]


def _enabled() -> bool:
    """config.yaml laptop.enabled: false = never use the laptop's clips, pictures or voice (cloud only)."""
    try:
        import yaml
        cfg = yaml.safe_load(Path("config.yaml").read_text(encoding="utf-8")) or {}
        return bool((cfg.get("laptop") or {}).get("enabled", True))
    except Exception:
        return True


def _fetch() -> bool:
    global _FETCHED
    if _FETCHED is None and not _enabled():
        _FETCHED = False
        log("Laptop: switched off in config.yaml; everything is made in the cloud")
    if _FETCHED is None:
        r = subprocess.run(["git", "fetch", "--depth", "1", "origin", "+refs/heads/laptop:refs/remotes/origin/laptop"],
                           cwd=ROOT, capture_output=True, text=True)
        _FETCHED = r.returncode == 0
        if not _FETCHED:
            log("Laptop clips: none available (no laptop branch)")
    return _FETCHED


def has_clip(scene: str) -> bool:
    try:
        if not scene or key(scene) in _REJECTED or not _fetch():
            return False
        return any(subprocess.run(["git", "cat-file", "-e", f"origin/laptop:clips/{key(scene)}.{ext}"],
                                  cwd=ROOT, capture_output=True).returncode == 0 for ext in ("mp4", "webp"))
    except Exception:  # noqa: BLE001
        return False


def has_picture(scene: str) -> bool:
    try:
        if not scene or key(scene) in _REJECTED or not _fetch():
            return False
        return subprocess.run(["git", "cat-file", "-e", f"origin/laptop:pictures/{key(scene)}.png"],
                              cwd=ROOT, capture_output=True).returncode == 0
    except Exception:  # noqa: BLE001
        return False


def picture_for(scene: str, out: Path) -> Path | None:
    """The laptop's picture for this shot (Z-Image Turbo, drawn overnight, no daily allowance), or None.
    Used before Cloudflare/Pollinations, which stay as the backup."""
    try:
        if not scene or key(scene) in _REJECTED or not _fetch():
            return None
        data = subprocess.run(["git", "show", f"origin/laptop:pictures/{key(scene)}.png"], cwd=ROOT, capture_output=True)
        if data.returncode != 0 or len(data.stdout) < 20000:
            return None
        out.write_bytes(data.stdout)
        return out
    except Exception as e:  # noqa: BLE001
        log(f"Laptop picture lookup failed ({e})")
        return None


def too_still(clip: Path) -> bool:
    """True when the AI clip barely moves (it would look like a frozen picture)."""
    try:
        import numpy as np
        raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(clip), "-vf", "fps=4,scale=96:170,format=gray",
                              "-f", "rawvideo", "-"], cwd=ROOT, capture_output=True).stdout
        f = np.frombuffer(raw, np.uint8).reshape(-1, 170, 96).astype(np.float32)
        if len(f) < 3:
            return True
        return float(np.abs(f[-1] - f[0]).mean()) < 4.0 and float(np.abs(f[len(f) // 2] - f[0]).mean()) < 4.0
    except Exception:  # noqa: BLE001
        return False


def clip_for(scene: str, job: Path) -> Path | None:
    """The laptop's clip for this shot, copied into the job folder, or None."""
    try:
        if not scene or key(scene) in _REJECTED or not _fetch():
            return None
        for ext in ("mp4", "webp"):      # the laptop pushes animated WebP; mp4 also accepted
            data = subprocess.run(["git", "show", f"origin/laptop:clips/{key(scene)}.{ext}"], cwd=ROOT, capture_output=True)
            if data.returncode != 0 or len(data.stdout) < 20000:
                continue
            out = job / f"laptop_{key(scene)}.mp4"
            if ext == "mp4":
                out.write_bytes(data.stdout)
            else:
                _webp_to_mp4(data.stdout, out, job)
            return out
        return None
    except Exception as e:  # noqa: BLE001
        log(f"Laptop clip lookup failed ({e})")
        return None


def _webp_to_mp4(data: bytes, out: Path, job: Path) -> None:
    import io
    from PIL import Image
    tmp = job / f"{out.stem}_frames"
    tmp.mkdir(exist_ok=True)
    im = Image.open(io.BytesIO(data))
    for i in range(getattr(im, "n_frames", 1)):
        im.seek(i)
        im.convert("RGB").save(tmp / f"{i:03d}.png")
    run(["ffmpeg", "-y", "-v", "error", "-framerate", "16", "-i", str(tmp / "%03d.png"), "-c:v", "libx264", "-crf", "14",
         "-pix_fmt", "yuv420p", str(out)])


def voice_for(text: str, job: Path) -> Path | None:
    """The laptop's narration of exactly this text (voice/<key>.wav on the laptop branch), or None."""
    try:
        if not text or not _fetch():
            return None
        data = subprocess.run(["git", "show", f"origin/laptop:voice/{key(text)}.wav"], cwd=ROOT, capture_output=True)
        if data.returncode != 0 or len(data.stdout) < 50000:
            return None
        out = job / f"laptop_voice_{key(text)}.wav"
        out.write_bytes(data.stdout)
        return out
    except Exception as e:  # noqa: BLE001
        log(f"Laptop voice lookup failed ({e})")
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
    slow = min(max(need / have, 1.0), 1.3)
    # a clip shorter than its line plays forward then backward (never a frozen hold), and the whole
    # shot gets a slow push-in so the picture keeps moving
    base = f"setpts={slow:.4f}*PTS"
    if have * slow < need:
        base = (f"split[f][r];[r]reverse,setpts=PTS-STARTPTS[rv];[f][rv]concat=n=2:v=1,"
                f"split[a][b];[b]reverse,setpts=PTS-STARTPTS[bb];[a][bb]concat=n=2:v=1,setpts={slow:.4f}*PTS")
    n = frames
    # a Veo clip from the inbox may be widescreen: take the centre 9:16 first (a vertical clip is unchanged)
    vf = (f"crop='min(iw,ih*9/16)':'min(ih,iw*16/9)',{base},minterpolate=fps={fps}:mi_mode=mci:mc_mode=aobmc:me_mode=bidir:vsbmc=1,"
          f"scale={int(W * 1.12)}:{int(H * 1.12)}:flags=lanczos,"
          f"crop={W}:{H}:x='(iw-{W})/2*(1-n/{n})':y='(ih-{H})/2*(1-n/{n})',"
          f"unsharp=5:5:0.5:5:5:0.0,setsar=1,{LOOK},tpad=stop_mode=clone:stop_duration={need + 1:.2f}")
    fade = 2 / fps
    # (no dip to dark at each cut: the 2-frame flash read as black frames and glitches)
    if last:
        vf += f",fade=t=out:st={max(need - 0.35, 0):.3f}:d=0.35:color=0x1a0d08"
    run(["ffmpeg", "-y", "-v", "error", "-i", str(clip), "-vf", vf, "-frames:v", str(frames), "-r", str(fps), "-an",
         "-c:v", "libx264", "-preset", "veryfast", "-crf", "16", "-pix_fmt", "yuv420p", str(out)])
    return out
