"""Resigning and coming back (Staff HQ, step 6c): the rules. cogs/exits.py does Discord.

Resign: My Desk -> Resign: last day in 0-14 days (0 = now), an optional reason, Alumni yes/no, a confirm screen.
    No approval (volunteers can always leave). Their Supervisor gets an FYI with "Talk first?". Changed your mind?
    My Desk -> Cancel resignation, any time before the last day. The day after the last day the seat ends
    (every staff role in both servers goes, training stops, open raises move up), Alumni is saved.
Rejoin: /rejoin within 90 days after a resign (or after leaving HQ without one) -> a card in the team's -leads
    channel + a DM to the Head -> Approve = the same team + rank, no application, no training. A Supervisor+ seat
    needs Kian. Removed (fired) people can't /rejoin.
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
SELF_LEFT = ("Resigned", "left Staff HQ (24 h)", "Moved to Alumni")   # removal reasons that allow /rejoin


def tables() -> None:
    global _ready
    if not _ready:
        db.conn().executescript(SCHEMA)
        _ready = True


def settings() -> dict:
    from .core import cfg
    e = (cfg().get("hq") or {}).get("exits") or {}
    return {"notice_max_days": 14, "rejoin_days": 90, **e}


def day(ts: float) -> str:
    return dt.datetime.fromtimestamp(ts, dt.timezone.utc).strftime("%Y-%m-%d")


def yes(text: str | None) -> bool:
    return (text or "").strip().lower() in ("y", "yes", "ja", "yeah", "yep", "sure", "ok", "true", "1")


def parse_days(text: str | None) -> int | None:
    t = (text or "").strip().lower()
    if t in ("", "now", "today"):
        return 0
    return int(t) if t.isdigit() and int(t) <= settings()["notice_max_days"] else None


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
        return "You don't hold a seat.", None
    p = pending(uid)
    if p:
        return f"You already resigned (last day {p['last_day']}). Cancel it on My Desk if you changed your mind.", None
    if not 0 <= days <= settings()["notice_max_days"]:
        return f"Pick 0 to {settings()['notice_max_days']} days.", None
    eid = db.run("INSERT INTO hq_exits(user_id, team, rank, last_day, reason, alumni, created) VALUES(?,?,?,?,?,?,?)",
                 uid, s.team, s.rank, day(now + days * 86400), (reason or "").strip()[:300] or None, int(alumni), now)
    crew.log_seat(uid, uid, "Resignation planned", f"last day {day(now + days * 86400)}")
    return None, eid


def cancel(uid: int) -> str | None:
    p = pending(uid)
    if not p:
        return "You have no resignation waiting."
    db.run("UPDATE hq_exits SET state='cancelled', done_at=? WHERE id=?", db.now(), p["id"])
    crew.log_seat(uid, uid, "Resignation cancelled")
    return None


def due(now: float) -> list:
    """Resignations whose last day is over (0 days = right away)."""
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
    if s and s.status == "active":
        return "You already hold a seat.", None
    if not s:
        return "You weren't staff in Staff HQ, so you apply in a hiring round instead.", None
    rm = last_removal(uid)
    if not rm or not any((rm["reason"] or "").startswith(x) for x in SELF_LEFT):
        return "Only people who resigned can come back this way. Apply in a hiring round instead.", None
    days = settings()["rejoin_days"]
    if now - rm["at"] > days * 86400:
        return f"It's been more than {days} days since you left, so you apply in a hiring round instead.", None
    if db.one("SELECT 1 FROM hq_rejoins WHERE user_id=? AND state='pending'", uid):
        return "Your rejoin request is already waiting for the Head.", None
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


def rejoin_block(r, actor: int, seats: dict, is_boss: bool) -> str | None:
    if r is None or r["state"] != "pending":
        return "This request is already answered."
    if actor == r["user_id"]:
        return "Nobody approves their own return."
    if is_boss:
        return None
    if crew.LEVEL.get(r["rank"], 0) > crew.LEVEL["senior"]:
        return "A Supervisor (or higher) seat coming back is Kian's call."
    me = seats.get(actor)
    if me and me.status == "active" and ((me.rank == "head" and me.team == r["team"]) or me.rank == "ops"):
        return None
    return "The Head of their team answers this."
