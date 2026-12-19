"""Make a still picture move like video, for free, on the GitHub runner's CPU.

- Depth parallax: a small depth model (Depth Anything V2 Small, Apache-2.0, ONNX) estimates what is
  near and far, so the camera can push, orbit or crane with the subject moving against the background.
  Without the model a simple guess (lower in frame = nearer) is used.
- Punch-in cuts: a longer shot cuts half-way to a tighter framing on the subject, so a picture
  never sits still for long.
- Small effects drawn on top: blowing dust, dust storm haze, twinkling stars, flickering lights,
  a red alarm pulse, drifting smoke and sparks, chosen from the shot's words.

Frames are drawn with numpy/OpenCV and piped into ffmpeg, which adds the shared film look.
"""
from __future__ import annotations

import math
import os
import subprocess
from pathlib import Path

import cv2
import numpy as np

from .common import log

MODEL = Path(os.environ.get("DEPTH_MODEL", "~/.cache/noggix-models/depth_anything_v2_small.onnx")).expanduser()
FX = ("dust", "storm", "stars", "flicker", "alarm", "smoke", "sparks", "rain", "snow", "bubbles", "mist", "glow")
KEYWORDS = {
    "storm": ("storm", "wall of dust", "dust wall", "sandstorm", "gust", "whirlwind", "dust devil"),
    "dust": ("dust", "sand", "crater", "rover", "desert"),
    "rain": ("rain", "raindrop", "downpour", "thunderstorm", "puddle", "umbrella", "drizzle", "wet street"),
    "snow": ("snow", "snowflake", "blizzard", "snowfall", "snowy"),
    "bubbles": ("underwater", "under water", "seabed", "sea floor", "ocean floor", "deep sea", "diver", "diving",
                "submarine", "bathysphere", "bubble", "reef", "aquarium", "fish tank", "trench"),
    "mist": ("fog", "mist", "misty", "foggy", "haze", "hazy", "cloud bank", "frosty morning"),
    "glow": ("glow", "glowing", "neon", "bioluminescen", "lantern", "lamp", "lighthouse", "candle", "sparkl",
             "shimmer", "screen light", "fireplace", "fairy lights", "christmas lights"),
    "stars": ("night", "star", "space", "orbit", "milky way", "dark sky", "earth in the sky", "sky at"),
    "flicker": ("flicker", "power", "lights", "generator", "dim", "failing", "battery", "blackout", "dark hab"),
    "alarm": ("alarm", "warning", "alert", "red light", "emergency", "klaxon"),
    "smoke": ("smoke", "fire", "burn", "steam", "exhaust", "launch", "lift off", "lifts off", "rocket", "engine"),
    "sparks": ("spark", "weld", "short circuit", "electrical", "wires", "wiring", "explod"),
}
_session = None


def pick_fx(shot: dict, line: str = "", keywords: bool = True) -> list[str]:
    """Effects for a shot: what the script asked for plus (for the Mars series) what its words
    suggest (at most 3)."""
    fx = [f for f in (shot.get("fx") or []) if f in FX]
    text = f" {shot.get('scene', '')} {line} ".lower()
    for name, words in (KEYWORDS.items() if keywords else ()):
        if name not in fx and any(w in text for w in words):
            fx.append(name)
    if "storm" in fx and "dust" in fx:
        fx.remove("dust")
    return fx[:3]


# ---------------------------------------------------------------- depth
def _model():
    global _session
    if _session is None:
        _session = False
        if MODEL.exists():
            try:
                import onnxruntime as ort
                opts = ort.SessionOptions()
                opts.log_severity_level = 3
                _session = ort.InferenceSession(str(MODEL), opts, providers=["CPUExecutionProvider"])
                log("Depth model loaded")
            except Exception as e:  # noqa: BLE001
                log(f"Depth model unavailable ({e}); using a simple depth guess")
        else:
            log("No depth model file; using a simple depth guess")
    return _session or None


def depth_map(img: np.ndarray) -> tuple[np.ndarray, bool]:
    """Relative depth, 0 = far, 1 = near, same size as img (BGR uint8)."""
    h, w = img.shape[:2]
    s = _model()
    if s is not None:
        try:
            k = 518 / min(h, w)
            nh, nw = max(14, round(h * k / 14) * 14), max(14, round(w * k / 14) * 14)
            x = cv2.resize(img, (nw, nh), interpolation=cv2.INTER_CUBIC)[:, :, ::-1].astype(np.float32) / 255.0
            x = (x - np.array([0.485, 0.456, 0.406], np.float32)) / np.array([0.229, 0.224, 0.225], np.float32)
            out = s.run(None, {s.get_inputs()[0].name: x.transpose(2, 0, 1)[None]})[0]
            d = np.squeeze(out).astype(np.float32)
            d = cv2.resize(d, (w, h), interpolation=cv2.INTER_CUBIC)
            lo, hi = np.percentile(d, 2), np.percentile(d, 98)
            if hi - lo > 1e-6:
                return np.clip((d - lo) / (hi - lo), 0, 1), True
        except Exception as e:  # noqa: BLE001
            log(f"Depth estimate failed ({e}); using a simple depth guess")
    yy = np.linspace(0, 1, h, dtype=np.float32)[:, None]
    xx = np.linspace(-1, 1, w, dtype=np.float32)[None, :]
    d = 0.15 + 0.6 * yy ** 1.4 + 0.25 * np.exp(-2.5 * xx ** 2) * np.exp(-6 * (yy - 0.62) ** 2)
    return np.clip(d, 0, 1).astype(np.float32), False


# ---------------------------------------------------------------- effects
class Particles:
    def __init__(self, n, W, H, rng, wind, color, alpha, size, streak=0.0, rise=0.0):
        self.W, self.H, self.rng = W, H, rng
        self.x = rng.uniform(0, W, n).astype(np.float32)
        self.y = rng.uniform(0, H, n).astype(np.float32)
        self.z = rng.uniform(0.2, 1.0, n).astype(np.float32)         # nearer = bigger, faster
        self.ph = rng.uniform(0, 2 * math.pi, n).astype(np.float32)
        self.wind, self.color, self.alpha, self.size = wind, color, alpha, size
        self.streak, self.rise = streak, rise

    def step(self, dt):
        self.x += self.wind * self.z * dt * (0.7 + 0.3 * np.sin(self.ph))
        self.y += (self.rise + 18 * np.sin(self.ph)) * self.z * dt
        self.ph += dt * 1.7
        self.x %= self.W + 40
        self.y %= self.H + 40

    def draw(self, layer):
        for x, y, z in zip(self.x - 20, self.y - 20, self.z):
            r = max(1, int(self.size * z))
            if self.streak:
                L = self.streak * z
                vx, vy = float(self.wind), float(self.rise) or 0.08 * abs(float(self.wind))
                n = math.hypot(vx, vy) or 1.0
                cv2.line(layer, (int(x - L * vx / n), int(y - L * vy / n)), (int(x), int(y)), float(z),
                         max(1, r // 2), cv2.LINE_AA)
            else:
                cv2.circle(layer, (int(x), int(y)), r, float(z), -1, cv2.LINE_AA)


def _noise(W, H, rng, scale):
    small = rng.random((max(2, H // scale), max(2, W // scale))).astype(np.float32)
    big = cv2.resize(small, (W * 2, H * 2), interpolation=cv2.INTER_CUBIC)
    return cv2.GaussianBlur(big, (0, 0), scale / 2)


class Effects:
    def __init__(self, fx, src, W, H, fps, frames, rng, depth=None):
        self.fx, self.W, self.H, self.fps, self.rng = set(fx), W, H, fps, rng
        self.parts: list[Particles] = []
        dust_col = np.array([120, 165, 220], np.float32) / 255      # Mars dust, BGR
        r = self.r = W / 1080
        wind = rng.choice([-1, 1]) * rng.uniform(140, 220) * r
        if "storm" in self.fx:
            self.parts.append(Particles(380, W, H, rng, wind * 4.0, dust_col, 0.55, 4, streak=60 * r))
            self.haze = _noise(W, H, rng, int(90 * r))
        elif "dust" in self.fx:
            self.parts.append(Particles(110, W, H, rng, wind, dust_col, 0.45, 4))
        elif "rain" in self.fx:                                        # falling streaks
            self.parts.append(Particles(240, W, H, rng, wind * 0.35, np.array([0.95, 0.92, 0.88], np.float32), 0.32,
                                        2, streak=34 * r, rise=1100 * r))
        elif "snow" in self.fx:                                        # slow drifting flakes
            self.parts.append(Particles(150, W, H, rng, wind * 0.3, np.array([1.0, 1.0, 1.0], np.float32), 0.6, 5,
                                        rise=120 * r))
        elif "bubbles" in self.fx:                                     # rising bubbles
            self.parts.append(Particles(60, W, H, rng, wind * 0.05, np.array([1.0, 0.95, 0.8], np.float32), 0.4, 5,
                                        rise=-150 * r))
        else:                                                         # a few floating motes on every shot
            self.parts.append(Particles(28, W, H, rng, wind * 0.25, np.array([0.85, 0.9, 1.0], np.float32), 0.22, 3))
        if "smoke" in self.fx:
            self.smoke = _noise(W, H, rng, int(120 * r))
        if "mist" in self.fx:
            self.mist = _noise(W, H, rng, int(160 * r))
        if "glow" in self.fx:                                          # bright areas (lamps, glowing water) shimmer
            g = cv2.cvtColor(src, cv2.COLOR_BGR2GRAY).astype(np.float32) / 255
            self.glowm = cv2.GaussianBlur(np.clip((g - 0.55) / 0.45, 0, 1), (0, 0), 6)[:, :, None]
            self.glown = _noise(W, H, rng, int(70 * r))
        if "sparks" in self.fx:
            g = cv2.GaussianBlur(cv2.cvtColor(src, cv2.COLOR_BGR2GRAY), (0, 0), 25)
            if depth is not None:                                     # sparks come from something near, not the sky
                g = g * (depth > 0.55)
            _, _, _, (mx, my) = cv2.minMaxLoc(g[H // 6:, :])
            self.emit = (mx, my + H // 6)
            self.sparks: list[list[float]] = []
        self.flick = np.ones(frames + 2, np.float32)
        if "flicker" in self.fx:
            i = 0
            while i < frames:
                if rng.random() < 0.07:
                    n = int(rng.integers(2, 6))
                    self.flick[i:i + n] = rng.uniform(0.55, 0.8)
                    i += n + 3
                else:
                    self.flick[i] = 1 + 0.03 * math.sin(i * 0.9)
                    i += 1
            self.light = cv2.GaussianBlur((cv2.cvtColor(src, cv2.COLOR_BGR2GRAY) > 200).astype(np.float32), (0, 0), 30)
            self.light = 0.55 + 0.45 * self.light / max(self.light.max(), 1e-6)
        self.layer = np.zeros((H, W), np.float32)
        for p in self.parts:
            p.colimg = np.empty((H, W, 3), np.float32)
            p.colimg[:] = p.color
        # the shared film look (same as story.LOOK), done here because ffmpeg's filters are slow
        yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
        dist = np.hypot(xx - W / 2, yy - H / 2) / math.hypot(W / 2, H / 2)
        self.vig = np.repeat((np.cos(math.pi / 5 * dist) ** 4)[:, :, None], 3, axis=2).astype(np.float32)
        self.grain = [np.repeat(rng.normal(0, 0.012, (H, W, 1)), 3, axis=2).astype(np.float32) for _ in range(6)]
        tint = np.diag([0.975, 1.0, 1.035]).astype(np.float32)      # BGR: a touch warmer
        sat = 1.08 * np.eye(3, dtype=np.float32) + (1 - 1.08) / 3      # saturation 1.08
        m = tint @ sat * 1.06                                         # contrast 1.06 around mid-grey
        self.look = np.hstack([m, (tint @ np.full((3, 1), -0.03, np.float32))]).astype(np.float32)

    def stars(self, src, depth=None):
        """A twinkle mask for real stars: tiny bright points on a dark, smooth sky (or None).
        Highlights on faces, teeth or metal must never twinkle."""
        if "stars" not in self.fx:
            return None
        g = cv2.cvtColor(src, cv2.COLOR_BGR2GRAY)
        bg = cv2.medianBlur(g, 9).astype(np.float32)               # the sky with the stars removed
        mean = cv2.blur(bg, (31, 31))
        var = cv2.blur(bg * bg, (31, 31)) - mean * mean
        sky = (mean < 80) & (var < 70)                              # dark and featureless
        if depth is not None:
            sky &= depth < 0.35                                     # far away
        top = cv2.morphologyEx(g, cv2.MORPH_TOPHAT, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9)))
        cand = ((top > 40) & (g > 120) & sky).astype(np.uint8)
        n, lab, stats, _ = cv2.connectedComponentsWithStats(cand)
        small = np.zeros(n, bool)
        small[1:] = stats[1:, cv2.CC_STAT_AREA] <= 30
        m = small[lab].astype(np.float32)
        if int(small.sum()) < 15:
            return None
        m = cv2.GaussianBlur(cv2.dilate(m, np.ones((3, 3), np.uint8)), (0, 0), 1.0)
        phase = np.zeros(n, np.float32)
        phase[1:] = self.rng.uniform(0, 2 * math.pi, n - 1)
        ph = cv2.dilate(phase[lab], np.ones((5, 5), np.uint8))      # one phase per star
        return m[:, :, None], ph[:, :, None]

    def apply(self, frame, i):
        t, dt = i / self.fps, 1 / self.fps
        f = frame.astype(np.float32) / 255
        if "flicker" in self.fx:
            b = self.flick[i]
            f *= 1 - (1 - b) * self.light[:, :, None]
        if "alarm" in self.fx:
            p = 0.5 + 0.5 * math.sin(2 * math.pi * 1.1 * t)
            f[:, :, 0] *= 1 - 0.28 * p
            f[:, :, 1] *= 1 - 0.22 * p
            f[:, :, 2] = np.minimum(1, f[:, :, 2] * (1 + 0.08 * p))
        if "storm" in self.fx:
            ox = int(t * 260 * self.r) % self.W
            h = self.haze[: self.H, ox: ox + self.W][:, :, None]
            a = 0.18 + 0.22 * h
            f = f * (1 - a) + np.array([0.42, 0.6, 0.82], np.float32) * a
        if "smoke" in self.fx:
            oy = int(t * 90 * self.r) % self.H
            s = self.smoke[self.H - oy: 2 * self.H - oy, : self.W][:, :, None]
            grad = np.linspace(0.08, 0.42, self.H, dtype=np.float32)[:, None, None]
            a = grad * s
            f = f * (1 - a) + 0.62 * a
        if "mist" in self.fx:                                          # fog drifting sideways, thicker low down
            ox = int(t * 35 * self.r) % self.W
            m = self.mist[: self.H, ox: ox + self.W][:, :, None]
            grad = np.linspace(0.05, 0.3, self.H, dtype=np.float32)[:, None, None]
            a = grad * m
            f = f * (1 - a) + 0.8 * a
        if "glow" in self.fx:
            oy = int(t * 40 * self.r) % self.H
            n = self.glown[oy: oy + self.H, : self.W][:, :, None]
            f = f + self.glowm * (0.10 + 0.14 * n) * (0.75 + 0.25 * math.sin(2 * math.pi * 0.6 * t))
        self.layer[:] = 0
        for p in self.parts:
            p.step(dt)
            p.draw(self.layer)
        lay = cv2.GaussianBlur(self.layer, (0, 0), 1.6)
        a = cv2.merge([np.minimum(lay * (self.parts[0].alpha * 2.2), 0.9)] * 3)
        f = f + cv2.multiply(a, self.parts[0].colimg - f)
        if "sparks" in self.fx:
            if self.rng.random() < 0.35:
                for _ in range(int(self.rng.integers(3, 9))):
                    ang = self.rng.uniform(-math.pi * 0.95, -math.pi * 0.05)
                    v = self.rng.uniform(250, 650) * self.r
                    self.sparks.append([*self.emit, v * math.cos(ang), v * math.sin(ang), self.rng.uniform(0.3, 0.7)])
            spark = np.zeros((self.H, self.W), np.float32)
            alive = []
            for s in self.sparks:
                x0, y0 = s[0], s[1]
                s[0] += s[2] * dt
                s[1] += s[3] * dt
                s[3] += 900 * self.r * dt
                s[4] -= dt
                if s[4] > 0:
                    cv2.line(spark, (int(x0), int(y0)), (int(s[0]), int(s[1])), 1.0, 2, cv2.LINE_AA)
                    alive.append(s)
            self.sparks = alive[-200:]
            spark = cv2.GaussianBlur(spark, (0, 0), 1.2)[:, :, None]
            f = f + spark * np.array([0.35, 0.75, 1.0], np.float32)
        f = cv2.transform(f, self.look)
        f = cv2.add(cv2.multiply(f, self.vig), self.grain[i % len(self.grain)])
        return cv2.convertScaleAbs(f, alpha=255)


# ---------------------------------------------------------------- camera
MOVES = [  # zoom start/end, parallax shift (x, y as a share of width), depth-dolly strength
    dict(z=(1.08, 1.20), p=(0.0, 0.0), k=0.12),      # push in
    dict(z=(1.14, 1.14), p=(-0.03, 0.0), k=0.0),     # orbit right
    dict(z=(1.22, 1.09), p=(0.0, 0.0), k=-0.10),     # pull out
    dict(z=(1.14, 1.14), p=(0.03, 0.0), k=0.0),      # orbit left
    dict(z=(1.12, 1.17), p=(0.0, 0.025), k=0.04),    # crane up
    dict(z=(1.10, 1.18), p=(0.02, -0.01), k=0.08),   # drift in
]


def _ease(t):
    return t * t * (3 - 2 * t)


def animate(img_path: Path, frames: int, out: Path, cfg: dict, index: int, fx: list[str],
            punch_after: float = 2.0, last: bool = False) -> Path:
    v = cfg["video"]
    OW, OH, fps = v["width"], v["height"], v["fps"]
    # draw at 2/3 size (the pictures are only 768 px wide anyway) and let ffmpeg upscale: 2x faster
    W, H = int(OW * 2 / 3) // 2 * 2, int(OH * 2 / 3) // 2 * 2
    rng = np.random.default_rng(1000 + index)
    raw = cv2.imread(str(img_path), cv2.IMREAD_COLOR)
    if raw is None:
        raise RuntimeError(f"Cannot read {img_path}")
    k = max(W / raw.shape[1], H / raw.shape[0])                  # cover the frame
    src = cv2.resize(raw, (math.ceil(raw.shape[1] * k), math.ceil(raw.shape[0] * k)), interpolation=cv2.INTER_LANCZOS4)
    y0, x0 = (src.shape[0] - H) // 2, (src.shape[1] - W) // 2
    src = np.ascontiguousarray(src[y0:y0 + H, x0:x0 + W])
    d, real = depth_map(src)
    d = cv2.GaussianBlur(cv2.dilate(d, np.ones((17, 17), np.uint8)), (0, 0), 7)   # keep edges of the subject whole
    # the punch-in aims at the nearest thing, a bit above its middle (faces, not feet)
    subject = (W / 2, H * 0.42)
    if real:
        ys, xs = np.nonzero(d > np.percentile(d, 85))
        if len(xs):
            top, bot = np.percentile(ys, 5), np.percentile(ys, 95)
            subject = (float(np.median(xs)), float(top + 0.35 * (bot - top)))

    fxo = Effects(fx, src, W, H, fps, frames, rng, d if real else None)
    star = fxo.stars(src, d if real else None)
    gx, gy = np.meshgrid(np.arange(W, dtype=np.float32) - W / 2, np.arange(H, dtype=np.float32) - H / 2)
    sway = rng.uniform(0, 100, 4)
    strength = 1.0 if real else 0.6                               # a guessed depth gets gentler parallax

    seconds = frames / fps
    cut = int(frames * rng.uniform(0.45, 0.55)) if seconds >= punch_after else frames
    segments = [(0, cut, MOVES[index % len(MOVES)], (W / 2, H / 2), 1.0)]
    if cut < frames:
        segments.append((cut, frames, MOVES[(index + 3) % len(MOVES)], subject, 1.32))

    vf = f"scale={OW}:{OH}:flags=lanczos,setsar=1"
    fade = 2 / fps
    # (no dip to dark at each cut: the 2-frame flash read as black frames and glitches)
    if last:
        vf += f",fade=t=out:st={max(seconds - 0.35, 0):.3f}:d=0.35:color=0x1a0d08"
    proc = subprocess.Popen(
        ["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{W}x{H}", "-r", str(fps),
         "-i", "-", "-vf", vf, "-frames:v", str(frames), "-an",
         "-c:v", "libx264", "-preset", "veryfast", "-crf", "16", "-pix_fmt", "yuv420p", str(out)],
        stdin=subprocess.PIPE)
    try:
        for a, b, mv, centre, extra in segments:
            n = max(b - a, 1)
            cx, cy = centre
            for j in range(a, b):
                t = _ease((j - a) / max(n - 1, 1))
                z = (mv["z"][0] + (mv["z"][1] - mv["z"][0]) * t) * extra
                # keep the window inside the picture
                hw, hh = W / 2 / z, H / 2 / z
                ccx = min(max(cx, hw + 8), W - hw - 8)
                ccy = min(max(cy, hh + 8), H - hh - 8)
                jx = 1.7 * math.sin(j / fps * 0.9 + sway[0]) + 1.0 * math.sin(j / fps * 2.3 + sway[1])
                jy = 1.4 * math.sin(j / fps * 0.7 + sway[2]) + 0.8 * math.sin(j / fps * 1.9 + sway[3])
                bx = ccx + gx / z + jx
                by = ccy + gy / z + jy
                dd = cv2.remap(d, bx, by, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE) - 0.5
                px, py = (mv["p"][0] * W * (2 * t - 1)) * strength, (mv["p"][1] * H * (2 * t - 1)) * strength
                dolly = 1 + mv["k"] * t * strength * dd
                sx = ccx + gx / (z * dolly) + jx - px * dd
                sy = ccy + gy / (z * dolly) + jy - py * dd
                frame_src = src
                if star is not None:
                    m, ph = star
                    tw = 1 + m * (0.35 + 0.45 * np.sin(ph + 2 * math.pi * 1.6 * j / fps))   # 0.9x-1.8x
                    frame_src = np.clip(src.astype(np.float32) * tw, 0, 255).astype(np.uint8)
                frame = cv2.remap(frame_src, sx, sy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)
                proc.stdin.write(fxo.apply(frame, j).tobytes())
    finally:
        proc.stdin.close()
        code = proc.wait()
    if code != 0:
        raise RuntimeError(f"ffmpeg failed animating {img_path.name}")
    return out


def selftest(cfg: dict, work: Path) -> Path:
    """Practice: animate frames of an already-made episode (no new pictures, no image allowance used)."""
    import datetime as dt

    import requests

    from .common import run
    url = os.environ.get("MOTION_TEST_VIDEO") or (
        "https://raw.githubusercontent.com/noggixfacts/shorts-autopilot/media/20261208-0322-stranded-on-mars-ep001.mp4")
    work.mkdir(parents=True, exist_ok=True)
    src = work / "motion_src.mp4"
    src.write_bytes(requests.get(url, timeout=120).content)
    tests = [(1.0, ["storm"]), (6.0, ["sparks", "flicker"]), (11.0, ["stars"]), (17.0, ["alarm"]),
             (23.0, ["smoke"]), (30.0, ["dust"])]
    parts = []
    for i, (t, fx) in enumerate(tests):
        pic = work / f"motion_{i}.png"
        # skip the caption band so the burned-in words don't move with the picture
        run(["ffmpeg", "-y", "-v", "error", "-ss", str(t), "-i", str(src), "-frames:v", "1",
             "-vf", "crop=iw:ih*0.56:0:ih*0.10", str(pic)])
        parts.append(animate(pic, 84, work / f"motion_{i}.mp4", cfg, i, fx, last=(i == len(tests) - 1)))
    lst = work / "motion.txt"
    lst.write_text("".join(f"file '{p.resolve()}'\n" for p in parts), encoding="utf-8")
    out = work / f"{dt.datetime.utcnow():%Y%m%d-%H%M}-motiontest.mp4"
    run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(out)])
    return out
