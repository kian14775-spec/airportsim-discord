"""Leaving and coming back: the rules (cogs/exits.py does Discord).

Leaving: My Desk, More, **Leave the team**: today, in a week or in 2 weeks. Nobody has to say yes. Changed your mind?
**I'll stay**, any time before the last day. After it the seat ends: every staff role in both servers goes, what you were
holding goes back to the others.
Coming back: /rejoin in the main server within 90 days. The Head signs (a Head: Kian or Dalz). Same seat, no form, no
training again. Somebody who was removed can't use it.
"""
from __future__ import annotations

import datetime as dt

from . import crew, db

SCHEMA = """
CREATE TABLE IF NOT EXISTS hq_exits (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, team TEXT,
    rank TEXT, last_day TEXT NOT NULL, reason TEXT, alumni INTEGER NOT NULL DEFAULT 0,
    state TEXT NOT NULL DEFAULT 'pending', created REAL NOT NULL, done_at REAL);
CREATE TABLE IF NOT EXISTS hq_rejoins (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, team TEXT,
    rank TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'pending', channel_id INTEGER, msg_id INTEGER, by_id INTEGER,
    created REAL NOT NULL, decided REAL);
"""
_ready = False
SELF_LEFT = ("Left the team", "Resigned", "left Staff HQ (24 h)", "Moved to Alumni")   # removal reasons that allow /rejoin


def tables() -> None:
    global _ready
    if not _ready:
        db.conn().executescript(SCHEMA)
        _ready = True


def settings() -> dict:
    from .core import cfg
    e = (cfg().get("hq") or {}).get("exits") or {}
    return {"notice_max_days": 14, "rejoin_days": 90, **e}


def title(r) -> str:
    """Their seat in words."""
    return crew.title(r["team"], r["rank"])


def day(ts: float) -> str:
    return dt.datetime.fromtimestamp(ts, dt.timezone.utc).strftime("%Y-%m-%d")


# ---------- resign ----------
def pending(uid: int):
    tables()
    return db.one("SELECT * FROM hq_exits WHERE user_id=? AND state='pending' ORDER BY id DESC LIMIT 1", uid)


def get(eid: int):
    tables()
    return db.one("SELECT * FROM hq_exits WHERE id=?", eid)


def plan(uid: int, days: int, reason: str | None, alumni: bool, now: float) -> tuple[str | None, int | None]:
    """Save a resignation. Returns (error, exit id)."""
    tables()
    s = crew.get(uid)
    if not s or s.status != "active":
        return "You have no seat.", None
    if pending(uid):
        return "You told us already. Changed your mind? Press **I'll stay**.", None
    if not 0 <= days <= settings()["notice_max_days"]:
        return f"0 to {settings()['notice_max_days']} days.", None
    eid = db.run("INSERT INTO hq_exits(user_id, team, rank, last_day, reason, alumni, created) VALUES(?,?,?,?,?,?,?)",
                 uid, s.team, s.rank, day(now + days * 86400), (reason or "").strip()[:300] or None, int(alumni), now)
    crew.log_seat(uid, uid, "Leaves the team", f"last day {day(now + days * 86400)}")
    return None, eid


def cancel(uid: int) -> str | None:
    p = pending(uid)
    if not p:
        return "You weren't leaving."
    db.run("UPDATE hq_exits SET state='cancelled', done_at=? WHERE id=?", db.now(), p["id"])
    crew.log_seat(uid, uid, "Stays after all")
    return None


def due(now: float) -> list:
    """People whose last day is over (0 days = right away)."""
    tables()
    today = day(now)
    return [r for r in db.q("SELECT * FROM hq_exits WHERE state='pending'")
            if r["last_day"] < today or r["last_day"] == day(r["created"])]   # 0 days = at once


def done(eid: int) -> None:
    db.run("UPDATE hq_exits SET state='done', done_at=? WHERE id=?", db.now(), eid)


# ---------- rejoin ----------
def last_removal(uid: int):
    tables()
    return db.one("SELECT * FROM seat_log WHERE user_id=? AND what LIKE '% -> removed' ORDER BY id DESC LIMIT 1", uid)


def can_rejoin(uid: int, now: float) -> tuple[str | None, crew.Seat | None]:
    """(error, their old seat)."""
    tables()
    s = crew.get(uid)
    if s and s.status in ("active", "paused"):
        return "You are staff already.", None
    form = " Look for **now-hiring** in this server. That form is the way in."
    if not s:
        return "This is for people who were staff before." + form, None
    rm = last_removal(uid)
    if not rm or not any((rm["reason"] or "").startswith(x) for x in SELF_LEFT):
        return "This is for people who left by themselves." + form, None
    days = settings()["rejoin_days"]
    if now - rm["at"] > days * 86400:
        return f"You left more than {days} days ago." + form, None
    if db.one("SELECT 1 FROM hq_rejoins WHERE user_id=? AND state='pending'", uid):
        return "You asked already. The Head looks at it.", None
    return None, s


def add_rejoin(uid: int, team: str | None, rank: str) -> int:
    tables()
    return db.run("INSERT INTO hq_rejoins(user_id, team, rank, created) VALUES(?,?,?,?)", uid, team, rank, db.now())


def get_rejoin(rid: int):
    tables()
    return db.one("SELECT * FROM hq_rejoins WHERE id=?", rid)


def set_rejoin(rid: int, **cols) -> None:
    keys = ", ".join(f"{k}=?" for k in cols)
    db.run(f"UPDATE hq_rejoins SET {keys} WHERE id=?", *cols.values(), rid)
