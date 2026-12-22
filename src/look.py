"""How every science picture looks (standalone, 1-minute, hand-written Shorts and the long video).

22 Dec 2026: the old brief asked for "stylised 3D animation" and spelled out "never a cartoon character", and the
picture model answered with exactly those: toy figures and a known film character. Picture models draw the words they
read, so this brief only names what we DO want: grown-up, cinematic science-documentary art. It can look
realistic, so these videos carry the platforms' AI label (label_cartoon_ai in config.yaml)."""
from __future__ import annotations

import re

LOOKS = [
    "Cinematic digital matte painting for a prestige science documentary, epic scale, realistic light and materials, "
    "volumetric haze, deep blue and warm amber",
    "Highly detailed scientific concept art, crisp textures, precise dramatic lighting, dark uncluttered background, "
    "luminous accents, teal and gold",
    "Cinematic film still from a big-budget science documentary, dramatic moonlit and golden light, high contrast, rich "
    "shadows, fine natural detail",
]
PERSON = re.compile(r"(?i)\b(person|people|figures?|man|men|woman|women|astronauts?|scientists?|physicist|cyclist|"
                    r"astronomers?|family|humans|passengers|student|couple|crowd)\b")
PART = re.compile(r"(?i)\b(hands?|fingers?|head|silhouette|helmet|eye|arm)\b")


def style(cfg: dict, topic: str) -> str:
    looks = (cfg.get("scratch") or {}).get("art_styles") or LOOKS
    return looks[sum(map(ord, topic or "")) % len(looks)]


def prompt(look: str, scene: str, camera: str = "", wide: bool = False) -> str:
    from .story import clean_scene
    s = clean_scene(re.sub(r"(?i)\bfaceless\s+", "", str(scene))).rstrip(". ")
    who = "" if PART.search(s) and not re.search(r"(?i)\bpeople|person\b", s) else (" Anyone in the picture is an ordinary adult with natural proportions, small in the frame or seen from "
           "behind, face turned away." if PERSON.search(s) else " An empty scene with nobody in it.")
    cam = f" {camera} shot." if camera else ""
    return (f"{s}.{cam}{who} One clear subject, large and instantly readable, with depth behind it. "
            f"{'Wide 16:9 landscape' if wide else 'Vertical 9:16'} composition. {look.strip()}. "
            "Family-friendly. Plain unmarked surfaces, free of any writing, letters, numbers or logos.")


def test_sheet(cfg: dict, state, work):
    """The next hand-written Short's shots and twelve from the next long video, on one contact sheet."""
    import datetime as dt
    import io
    from concurrent.futures import ThreadPoolExecutor

    from PIL import Image

    from . import crafted, longform, story
    c = longform._cfg(cfg)
    jobs = []
    nxt = crafted.next_script(state)
    if nxt:
        idea = crafted.idea_of(nxt[1])
        for i, sh in enumerate(x for s in idea["sentences"] for x in s["shots"]):
            p = prompt(style(cfg, idea["topic"]), sh["scene"], sh["camera"])
            jobs.append((False, lambda p=p, i=i: story.make_picture(p, 5000 + i, cfg, None)))
    long = longform.next_script(state)
    if long:
        sc = long[1]
        scenes = [s for ch in sc["chapters"] for ln in ch["lines"] for s in ln["s"]]
        for i, s in enumerate(scenes[:: max(1, len(scenes) // 14)][:14]):
            jobs.append((True, lambda s=s, i=i: longform._draw((longform._prompt(sc.get("style") or LOOKS[0], s), 6000 + i, c))))
    with ThreadPoolExecutor(4) as ex:
        pics = list(ex.map(lambda j: (j[0], j[1]()), jobs))
    tall = [Image.open(io.BytesIO(p)).convert("RGB").resize((216, 378)) for w, p in pics if p and not w]
    wide = [Image.open(io.BytesIO(p)).convert("RGB").resize((432, 247)) for w, p in pics if p and w]
    if not tall and not wide:
        return None
    rt, rw = -(-len(tall) // 8), -(-len(wide) // 4)
    sheet = Image.new("RGB", (1728, rt * 378 + rw * 247))
    for i, im in enumerate(tall):
        sheet.paste(im, (i % 8 * 216, i // 8 * 378))
    for i, im in enumerate(wide):
        sheet.paste(im, (i % 4 * 432, rt * 378 + i // 4 * 247))
    out = work / f"{dt.datetime.utcnow():%Y%m%d-%H%M%S}-looktest.jpg"
    sheet.save(out, quality=88)
    return out
