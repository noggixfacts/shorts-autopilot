"""Builds animated word-by-word captions as an .ass subtitle file."""
from __future__ import annotations

from pathlib import Path

HIGHLIGHT = r"{\c&H00E5FF&\fscx110\fscy110}"   # gold, slightly enlarged (ASS colours are BGR)


def _t(sec: float) -> str:
    sec = max(sec, 0.0)
    h = int(sec // 3600)
    m = int(sec % 3600 // 60)
    s = sec % 60
    return f"{h}:{m:02d}:{s:05.2f}"


def _esc(text: str) -> str:
    return text.replace("\\", "").replace("{", "(").replace("}", ")").replace("\n", " ").strip()


def _groups(words: list[dict], per_line: int) -> list[list[dict]]:
    groups, cur = [], []
    for i, w in enumerate(words):
        cur.append(w)
        nxt = words[i + 1] if i + 1 < len(words) else None
        punct = w["word"].rstrip().endswith((".", "!", "?", ",", ":", ";"))
        pause = nxt is not None and nxt["start"] - w["end"] > 0.45
        if len(cur) >= per_line or punct or pause or nxt is None:
            groups.append(cur)
            cur = []
    return groups


def build_ass(words: list[dict], out_path: str | Path, cfg: dict, *,
              hook: str = "", hook_seconds: float = 3.0, credit: str = "",
              total: float | None = None, tag: str = "", outro: str = "", outro_seconds: float = 2.4) -> Path:
    """words: [{"word","start","end"}] with times in seconds from the video start."""
    v = cfg["video"]
    W, H = v["width"], v["height"]
    font = v.get("caption_font", "Anton")
    upper = v.get("caption_uppercase", True)
    per_line = int(v.get("caption_words_per_line", 3))

    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Cap,{font},96,&H00FFFFFF,&H000000FF,&H00000000,&H78000000,0,0,0,0,100,100,1,0,1,7,3,2,70,70,{int(H*0.27)},1
Style: Hook,{font},84,&H00FFFFFF,&H000000FF,&H00101010,&H00101010,0,0,0,0,100,100,1,0,3,18,0,8,90,90,{int(H*0.12)},1
Style: Tag,{font},50,&H0000E5FF,&H000000FF,&H00101010,&H00101010,0,0,0,0,100,100,2,0,3,12,0,8,90,90,{int(H*0.05)},1
Style: Outro,{font},78,&H00101010,&H000000FF,&H0000E5FF,&H0000E5FF,0,0,0,0,100,100,1,0,3,22,0,5,90,90,0,1
Style: Credit,DejaVu Sans,30,&H00FFFFFF,&H000000FF,&H00000000,&H80000000,1,0,0,0,100,100,0,0,1,2,1,2,60,60,70,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    lines = []
    clean = [dict(w, word=_esc(w["word"])) for w in words if _esc(w["word"])]
    groups = _groups(clean, per_line)
    # When the end card ("FOLLOW FOR PART 3") is on screen the spoken words underneath would say the same
    # thing twice, overlapping (flagged by the AI review): word captions stop where the end card starts.
    cut = max(total - outro_seconds, 0) if (outro and total) else None
    for gi, g in enumerate(groups):
        next_start = groups[gi + 1][0]["start"] if gi + 1 < len(groups) else None
        for wi, w in enumerate(g):
            start = w["start"]
            if wi + 1 < len(g):
                end = g[wi + 1]["start"]
            else:
                end = w["end"]
                if next_start is not None and next_start - end < 0.35:
                    end = next_start
            if end <= start:
                end = start + 0.08
            if cut is not None:
                if start >= cut - 0.05:
                    continue
                end = min(end, cut)
            parts = []
            for wj, x in enumerate(g):
                txt = x["word"].upper() if upper else x["word"]
                parts.append(f"{HIGHLIGHT}{txt}{{\\r}}" if wj == wi else txt)
            lines.append(f"Dialogue: 1,{_t(start)},{_t(end)},Cap,,0,0,0,,{' '.join(parts)}")

    if hook:
        hook_txt = _esc(hook).upper() if upper else _esc(hook)
        lines.append(f"Dialogue: 2,{_t(0)},{_t(hook_seconds)},Hook,,0,0,0,,{{\\fad(150,250)}}{hook_txt}")
    if tag:   # series badge, top centre, whole video
        tag_end = total if total else 3600
        lines.append(f"Dialogue: 3,{_t(0)},{_t(tag_end)},Tag,,0,0,0,,{_esc(tag).upper()}")
    if outro and total:   # end card ("FOLLOW FOR PART 2"), centre screen, last seconds
        a = max(total - outro_seconds, 0)
        lines.append(f"Dialogue: 4,{_t(a)},{_t(total + 1)},Outro,,0,0,0,,{{\\fad(200,0)\\t(0,250,\\fscx108\\fscy108)\\t(250,450,\\fscx100\\fscy100)}}"
                     f"{_esc(outro).upper()}")
    if credit:
        end = total if total else 3600
        lines.append(f"Dialogue: 0,{_t(0)},{_t(end)},Credit,,0,0,0,,{_esc(credit)}")

    out = Path(out_path)
    out.write_text(header + "\n".join(lines) + "\n", encoding="utf-8")
    return out
