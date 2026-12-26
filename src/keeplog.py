"""Keeps the messages of a run with the private files (state/logs/<name>.txt) instead of on the public run page.

    python -m src.keeplog run.log render      # after the run, whatever its result
"""
import datetime as dt
import os
import re
import sys
from pathlib import Path

from .common import ROOT, _scrub

SECRET_NAME = re.compile(r"KEY|TOKEN|COOKIES|OAUTH|SECRET|_ID$|REPO$")
MAX = 400_000


def clean(text: str) -> str:
    """Take out every key this run was given, then anything that merely looks like one."""
    parts = set()
    for name, value in os.environ.items():
        if SECRET_NAME.search(name) and name != "GITHUB_REPOSITORY":
            parts.update(p for p in [value, *value.splitlines(), *re.findall(r'"([^"\s]{12,})"', value)] if len(p) >= 8)
    for p in sorted(parts, key=len, reverse=True):
        text = text.replace(p, "[hidden]")
    return _scrub(text)


def main() -> int:
    src, name = Path(sys.argv[1]), re.sub(r"[^a-z0-9-]", "", sys.argv[2].lower()) or "run"
    text = clean(src.read_text(encoding="utf-8", errors="replace")) if src.exists() else "(the run wrote nothing)"
    if len(text) > MAX:
        text = text[:MAX // 4] + "\n[... shortened ...]\n" + text[-MAX * 3 // 4:]
    out = ROOT / "state" / "logs" / f"{name}.txt"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(f"Run {os.environ.get('GITHUB_RUN_NUMBER', '')}, {dt.datetime.utcnow():%d %b %Y %H:%M} UTC, "
                   f"result {os.environ.get('RESULT', '?')}\n\n{text}", encoding="utf-8")
    from . import host
    host.save_file(out, f"state/logs/{name}.txt", "Run log [skip ci]")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
