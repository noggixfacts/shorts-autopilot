"""Topic queue (ideas/queue.yaml): approved ideas the writers use first, one per video, in order.

`next(kind, state)` gives the first unused idea for "fact" (daily fact video) or "tiktok", `brief(item)`
the editor's note added to the writers' prompt, and `mark(item, state)` records it as used. When a list
runs out, the writers choose topics themselves as before."""
from __future__ import annotations

import yaml

from .common import ROOT, log

QUEUE = ROOT / "ideas" / "queue.yaml"


def _items(kind: str) -> list[dict]:
    try:
        return [x for x in (yaml.safe_load(QUEUE.read_text(encoding="utf-8")) or {}).get(kind) or []
                if isinstance(x, dict) and x.get("topic")]
    except FileNotFoundError:
        return []
    except Exception as e:  # noqa: BLE001
        log(f"Topic queue unreadable ({e}); writers choose topics themselves")
        return []


def next(kind: str, state) -> dict | None:  # noqa: A001
    used = set(state.data.get("queue_used") or [])
    recent = {str(t).lower() for t in state.recent_topics(200)}
    import datetime as dt
    today = dt.date.today().isoformat()
    for x in _items(kind):
        if x.get("until") and str(x["until"]) < today:        # a seasonal idea whose moment has passed
            continue
        if x["topic"] not in used and x["topic"].lower() not in recent:
            return dict(x, kind=kind)
    return None


def mark(item: dict | None, state) -> None:
    if item:
        state.data.setdefault("queue_used", []).append(item["topic"])
        log(f"Topic queue: used \"{item['topic']}\"")


def brief(item: dict | None) -> str:
    if not item:
        return ""
    lines = [f"Topic: {item['topic']}", f"Hook idea: {item.get('hook', '')}",
             f"Why it surprises: {item.get('why', '')}", f"Payoff: {item.get('payoff', '')}"]
    return ("\n\nEDITOR'S PICK FOR THIS VIDEO (write about exactly this topic; keep the hook unless you write a "
            "stronger one; check every fact and soften or drop anything you cannot verify; follow every rule "
            "above):\n" + "\n".join(lines))
