"""#fix-log rules (Staff HQ, DEVELOPERS): one line per step of a fix, written by whoever fixes (a developer's
coding session posts them with the bot's own token). The bot reads the line, moves the dev item and swaps the
line for a clean card. Discord side: cogs/fixlog.py.

    DEV-10 doing                      take it, status Doing
    DEV-10 fixed. Test: steps         Ready for update + the QA test board (devboard.parse_fixed reads the steps)
    DEV-10 note: words                a line in the item's log, nothing moves
    DEV-10 stuck: reason              back to New with the reason (it needs a person's decision)

One command per message; a `fixed` message may run over several lines (its test steps).
The channel keeps a small state in kv: the last events (for the score card) and what is stuck and why.
"""
from __future__ import annotations

import re

from . import db

VERBS = ("doing", "fixed", "note", "stuck")
LINE = re.compile(r"^[\s>*•\-]*DEV[\s#-]*(\d{1,7})\b[\s:.,-]*(doing|fixed|note|stuck)\b[\s:.,-]*(.*)$", re.I | re.S)
KEY = "fixlog:state"
KEEP = 80                 # events kept
DAY = 86400


def parse(text: str) -> tuple[int, str, str] | None:
    """(item id, verb, the rest) or None when the message is not a fix-log line."""
    m = LINE.match(text or "")
    if not m:
        return None
    return int(m.group(1)), m.group(2).lower(), m.group(3).strip()


def state() -> dict:
    s = db.kv_get(KEY) or {}
    s.setdefault("events", [])
    s.setdefault("stuck", {})
    return s


def record(iid: int, verb: str, text: str = "", now: float | None = None) -> dict:
    """Keep one event; `stuck` remembers the reason until the item moves again."""
    s = state()
    s["events"] = (s["events"] + [{"at": now or db.now(), "id": iid, "verb": verb, "text": text[:300]}])[-KEEP:]
    if verb == "stuck":
        s["stuck"][str(iid)] = text[:300]
    elif verb in ("doing", "fixed"):
        s["stuck"].pop(str(iid), None)
    db.kv_set(KEY, s)
    return s


def fixed_since(seconds: float = DAY, now: float | None = None) -> list[int]:
    """Items marked fixed here in the last day, each once, oldest first."""
    since = (now or db.now()) - seconds
    return list(dict.fromkeys(e["id"] for e in state()["events"] if e["verb"] == "fixed" and e["at"] >= since))


def stuck() -> dict[int, str]:
    return {int(k): v for k, v in state()["stuck"].items()}


def unstick(iid: int) -> None:
    s = state()
    if s["stuck"].pop(str(iid), None) is not None:
        db.kv_set(KEY, s)
