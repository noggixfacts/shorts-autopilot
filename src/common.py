"""Shared helpers: config, logging, shell commands, state file."""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import subprocess
from pathlib import Path

import yaml

# Settings, scripts and results can live in a separate folder (DATA_DIR), apart from this code.
ROOT = Path(os.environ.get("DATA_DIR") or Path(__file__).resolve().parent.parent).resolve()
STATE_FILE = ROOT / "state" / "history.json"
FONTS_DIR = ROOT / "assets" / "fonts"
MUSIC_DIR = ROOT / "assets" / "music"


LOG_LINES: list[str] = []      # kept so each run's log can be saved with the history


_SECRET = re.compile(r"(?i)((?:key|token|api_key|access_token|secret)=)[^&\s'\"]+|(Bearer\s+)[A-Za-z0-9._\-]+"
                     r"|AIza[0-9A-Za-z_\-]{20,}|gsk_[0-9A-Za-z]{20,}|sk-[0-9A-Za-z_\-]{20,}")


def _scrub(text: str) -> str:
    """Never let a key or token through, whatever printed it."""
    return _SECRET.sub(lambda m: (m.group(1) or m.group(2) or "") + "[hidden]", text)


def log(msg: str) -> None:
    line = _scrub(f"[{dt.datetime.utcnow():%H:%M:%S}] {msg}")
    LOG_LINES.append(line[:600])
    print(line, flush=True)


def load_config() -> dict:
    with open(ROOT / "config.yaml", encoding="utf-8") as f:
        return yaml.safe_load(f)


def my_turn(cfg: dict) -> bool:
    """Two copies of this project can exist while it moves. Only the one named in config.yaml (run_from) works on
    the timetable, so nothing is ever posted twice. Runs started by hand always work."""
    here = "public" if os.environ.get("DATA_REPO") else "original"
    if os.environ.get("GITHUB_EVENT_NAME") != "schedule" or cfg.get("run_from", "original") == here:
        return True
    log("Nothing to do: the other copy runs the timetable")
    return False


def env(name: str, required: bool = True) -> str:
    val = os.environ.get(name, "").strip()
    if required and not val:
        raise RuntimeError(f"Missing secret/environment variable: {name}")
    return val


def run(cmd: list[str], cwd: str | Path | None = None, quiet: bool = True) -> str:
    """Run a command, raise with its stderr tail on failure."""
    res = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    if res.returncode != 0:
        tail = (res.stderr or res.stdout)[-2500:]
        raise RuntimeError(f"Command failed: {' '.join(cmd[:4])}...\n{tail}")
    if not quiet:
        print(res.stdout)
    return res.stdout


def duration(path: str | Path) -> float:
    out = run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
               "-of", "default=nw=1:nk=1", str(path)])
    return float(out.strip())


def slug(text: str, n: int = 40) -> str:
    s = re.sub(r"[^a-zA-Z0-9]+", "-", text).strip("-").lower()
    return s[:n] or "short"


class State:
    """Remembers topics and source videos already used, plus a post log."""

    def __init__(self) -> None:
        if STATE_FILE.exists():
            self.data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        else:
            self.data = {}
        self.data.setdefault("topics", [])
        self.data.setdefault("sources_used", [])
        self.data.setdefault("posts", [])

    def recent_topics(self, n: int = 60) -> list[str]:
        return self.data["topics"][-n:]

    def add_topic(self, topic: str) -> None:
        self.data["topics"].append(topic)

    def source_used(self, source_id: str) -> bool:
        return source_id in self.data["sources_used"]

    def add_source(self, source_id: str) -> None:
        if source_id not in self.data["sources_used"]:
            self.data["sources_used"].append(source_id)

    def add_post(self, record: dict) -> None:
        record["theme"] = record.get("theme") or theme_of(f"{record.get('topic', '')} {record.get('title', '')}")
        self.data["posts"].append(record)
        self.data["posts"] = self.data["posts"][-500:]

    def save(self) -> None:
        STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
        STATE_FILE.write_text(json.dumps(self.data, indent=2, ensure_ascii=False), encoding="utf-8")


THEMES = [("space", r"moon|space|star|planet|solar|sun\b|orbit|astronaut|galax|meteor|eclipse|universe|comet|aurora|northern lights|quadrantid"),
          ("body and mind", r"brain|sleep|hypnic|body|heart|memory|time flies|ageing|\bage\b|microplastic|polymer|skin|dendrit"),
          ("animals", r"animal|deer|shrimp|fish|bird|insect|whale|spider|octopus|dinosaur"),
          ("earth and nature", r"earth|ocean|tsunami|volcano|weather|desert|storm|ice|frost|sunset|island|krakatoa|nemo")]


def theme_of(text: str) -> str:
    """A rough subject label for videos whose script doesn't name one, so the weekly review can compare subjects."""
    import re
    return next((name for name, words in THEMES if re.search(r"(?i)\b(?:" + words + ")", text or "")), "everyday science")
