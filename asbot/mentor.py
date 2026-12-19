"""The setup: what a person sees right after a new seat. Small cards, one at a time, in a DM or on My Desk.

- hire    a first seat: your staff card, two quick questions, the promises (two per card, **I agree**), your job, Start
- promo   a new rank or department: one card that says what is new
- agree   the Staff Agreement changed (agreement.version in config/hq_guide.yaml went up): the promises again
Not finished after 24 hours = one reminder. My Desk shows it as the first step until it is done.
Pure rules + table; cogs/mentor.py is the Discord side. Texts: config/hq_guide.yaml (agreement, jobs, powers)."""
from __future__ import annotations

from . import crew, db, records, staffprofile as sp

SCHEMA = """
CREATE TABLE IF NOT EXISTS mentor (user_id INTEGER PRIMARY KEY, flow TEXT NOT NULL, step INTEGER NOT NULL DEFAULT 0,
    rank TEXT, team TEXT, started REAL NOT NULL, ch_id INTEGER, msg_id INTEGER, done REAL,
    reminded INTEGER NOT NULL DEFAULT 0, thread INTEGER NOT NULL DEFAULT 0, ag INTEGER NOT NULL DEFAULT 0);
"""
PER_CARD = 2                   # promises on one card
_ready = False


def tables() -> None:
    global _ready
    if not _ready:
        db.conn().executescript(SCHEMA)
        _ready = True


def get(uid: int):
    tables()
    return db.one("SELECT * FROM mentor WHERE user_id=?", uid)


def open_flow(uid: int):
    r = get(uid)
    return r if r and not r["done"] else None


# ---------------------------------------------------------------- texts
def texts() -> dict:
    from . import hqguide
    return hqguide.data()


def agreement_version() -> int:
    return int((texts().get("agreement") or {}).get("version", 1))


def agreement_sections() -> list:
    return list((texts().get("agreement") or {}).get("sections") or [])


def agreement_cards() -> list[list]:
    """The promises, two per card."""
    s = agreement_sections()
    return [s[i:i + PER_CARD] for i in range(0, len(s), PER_CARD)]


def job(team: str | None, rank: str | None) -> str:
    """One line: what this seat does."""
    return ((texts().get("jobs") or {}).get(team or "") or {}).get(rank or "", "")


def powers(rank: str | None) -> list[str]:
    """What is new with this rank, in two or three lines."""
    p = texts().get("powers") or {}
    return list(p.get(rank or "") or p.get("junior") or [])


def needs_agreement(uid: int) -> bool:
    return records.signed_version(uid) < agreement_version() or not crew.agreed(uid)


# ---------------------------------------------------------------- the screens
def steps(flow: str, ag_in: bool) -> list[str]:
    """The cards for this flow, in order. Reaching the last one = done. (ag_in is fixed when the flow starts.)"""
    ag = [f"ag{i}" for i in range(len(agreement_cards()))] if ag_in else []
    if flow == "agree":
        return ag + ["signed"]
    if flow == "promo":
        return ["promo", *ag, "signed"] if ag else ["promo"]
    return ["welcome", "you", *ag, "job"]


def begin(uid: int, flow: str, rank: str | None, team: str | None) -> None:
    """Start (or restart) a flow. The message is sent by the cog. A promotion is only news: nothing to finish."""
    tables()
    ag = int(flow == "agree" or needs_agreement(uid))
    done = db.now() if len(steps(flow, bool(ag))) == 1 else None
    db.run("INSERT OR REPLACE INTO mentor(user_id, flow, step, rank, team, started, done, ag) VALUES(?,?,0,?,?,?,?,?)",
           uid, flow, rank, team, db.now(), done, ag)


def place(uid: int, ch_id: int, msg_id: int) -> None:
    db.run("UPDATE mentor SET ch_id=?, msg_id=? WHERE user_id=?", ch_id, msg_id, uid)


def current(uid: int) -> tuple[str | None, int, int]:
    """(card, index, how many). Also for a finished flow: its last card."""
    r = get(uid)
    if r is None:
        return None, 0, 0
    st = steps(r["flow"], bool(r["ag"]))
    i = len(st) - 1 if r["done"] else min(r["step"], len(st) - 1)
    return st[i], i, len(st)


def missing(uid: int, key: str | None) -> str | None:
    """What must be picked before Next works on this card."""
    if key != "you":
        return None
    if not sp.get(uid)["devices"]:
        return "Pick what you play on first."
    if not sp.tz_set(uid):
        return "Pick the time your clock shows first."
    return None


def advance(uid: int, from_step: int) -> str | None:
    """The main button. None = moved on; else why not. A press on an old card does nothing (from_step must match)."""
    r = open_flow(uid)
    if r is None or r["step"] != from_step:
        return None
    key, i, n = current(uid)
    err = missing(uid, key)
    if err:
        return err
    if key and key.startswith("ag") and int(key[2:]) == len(agreement_cards()) - 1:
        sign(uid)
    db.run("UPDATE mentor SET step=?, done=? WHERE user_id=?", i + 1, db.now() if i + 1 >= n - 1 else None, uid)
    return None


def back(uid: int, from_step: int) -> None:
    r = open_flow(uid)
    if r and r["step"] == from_step and from_step > 0:
        db.run("UPDATE mentor SET step=? WHERE user_id=?", from_step - 1, uid)


def sign(uid: int) -> None:
    """The last promise: saved with the version. From now on their channels are open (crew.agreed)."""
    if needs_agreement(uid):
        records.sign(uid, agreement_version())
    crew.set_agreed(uid)


# ---------------------------------------------------------------- the one reminder
def due_reminders(now: float | None = None) -> list:
    """Open flows older than 24 hours that haven't had their one reminder."""
    tables()
    now = now or db.now()
    return db.q("SELECT * FROM mentor WHERE done IS NULL AND reminded=0 AND started<?", now - 86400)


def mark_reminded(uid: int) -> None:
    db.run("UPDATE mentor SET reminded=1 WHERE user_id=?", uid)
