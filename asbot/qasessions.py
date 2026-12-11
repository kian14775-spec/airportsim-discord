"""QA test sessions (Staff HQ #test-sessions, step 5b): the rules + the table. cogs/qasessions.py does Discord.

A session: what we test (+ build), when, how long, how many testers, a checklist.
    planned --(start time)--> live (a thread with roll call) --(start + minutes)--> ended (debrief)   | cancelled
Reminders: a DM 24 h before (only if it was planned well before that) and 15 min before.
Miles (rule `test_session`) only for testers who answered the roll call AND logged a bug in the session,
tested a fix in it or pressed "I tested the list". Joining alone earns nothing.

Fixes (asbot/retest.py): a checklist line that starts with a dev item ("DEV-12 Cargo door won't close") puts that
fix on the session's list. The Plan form starts filled with the fixes that wait, so the host sees what to test.
"""
from __future__ import annotations

import datetime as dt
import json
import re

from . import db

STATES = {"planned": "Planned", "live": "Live now", "ended": "Ended", "cancelled": "Cancelled"}
DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]

SCHEMA = """
CREATE TABLE IF NOT EXISTS qa_sessions (id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL,
    checklist TEXT NOT NULL DEFAULT '[]', start REAL NOT NULL, minutes INTEGER NOT NULL, slots INTEGER NOT NULL,
    host_id INTEGER NOT NULL, joined TEXT NOT NULL DEFAULT '[]', present TEXT NOT NULL DEFAULT '[]',
    done TEXT NOT NULL DEFAULT '[]', channel_id INTEGER, msg_id INTEGER, thread_id INTEGER,
    state TEXT NOT NULL DEFAULT 'planned', r24 INTEGER NOT NULL DEFAULT 0, r15 INTEGER NOT NULL DEFAULT 0,
    created REAL NOT NULL);
"""
_ready = False


def tables() -> None:
    global _ready
    if not _ready:
        db.conn().executescript(SCHEMA)
        _ready = True


def settings() -> dict:
    from .core import cfg
    qa = (cfg().get("hq") or {}).get("qa") or {}
    return {"session_minutes": 60, "max_slots": 25, "default_tz_min": 120, **qa}


def jl(v) -> list:
    try:
        return json.loads(v or "[]")
    except (TypeError, ValueError):
        return []


# ---------- "when" in plain words ----------
TIME = re.compile(r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)?$")


def _clock(text: str) -> tuple[int, int] | None:
    m = TIME.fullmatch(text.strip().lower().replace(".", ":").replace("h", ":") if text else "")
    if not m:
        return None
    h, mi, ap = int(m.group(1)), int(m.group(2) or 0), m.group(3)
    if ap:
        if not 1 <= h <= 12:
            return None
        h = (h % 12) + (12 if ap == "pm" else 0)
    return (h, mi) if h < 24 and mi < 60 else None


def parse_when(text: str, tz_min: int, now: float) -> float | None:
    """'2026-12-06 18:00', '6/12 18:00', 'today 18:00', 'tomorrow 6pm', 'sat 18:00', '18:00' in the planner's
    own time (tz_min = minutes from UTC) -> a UTC timestamp. None = can't read it, in the past or > 60 days away."""
    tz = dt.timezone(dt.timedelta(minutes=tz_min))
    local_now = dt.datetime.fromtimestamp(now, tz)
    t = " ".join((text or "").lower().replace(",", " ").split())
    day, rest = None, t
    m = re.match(r"(\d{4})-(\d{1,2})-(\d{1,2})[ t]+(.+)$", t)
    if m:
        try:
            day = dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            return None
        rest = m.group(4)
    elif (m := re.match(r"(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?\s+(.+)$", t)):
        year = int(m.group(3)) if m.group(3) else local_now.year
        year += 2000 if year < 100 else 0
        try:
            day = dt.date(year, int(m.group(2)), int(m.group(1)))   # day/month (Europe)
        except ValueError:
            return None
        if not m.group(3) and day < local_now.date():
            day = day.replace(year=year + 1)
        rest = m.group(4)
    elif (m := re.match(r"(today|tonight|tomorrow|tmr|mon|tue|wed|thu|fri|sat|sun)[a-z]*\s+(.+)$", t)):
        w, rest = m.group(1), m.group(2)
        if w in ("today", "tonight"):
            day = local_now.date()
        elif w in ("tomorrow", "tmr"):
            day = local_now.date() + dt.timedelta(days=1)
        else:
            ahead = (DAYS.index(w) - local_now.weekday()) % 7
            day = local_now.date() + dt.timedelta(days=ahead)
    rest = rest.removeprefix("at ").strip()
    clock = _clock(rest)
    if clock is None:
        return None
    if day is None:   # just a time: today, or tomorrow if that's already gone
        day = local_now.date()
        if dt.datetime(day.year, day.month, day.day, *clock, tzinfo=tz).timestamp() <= now:
            day += dt.timedelta(days=1)
    when = dt.datetime(day.year, day.month, day.day, *clock, tzinfo=tz).timestamp()
    if when <= now:   # "sat 18:00" said on Saturday at 19:00 = next Saturday
        if m and m.group(1) in DAYS:
            when += 7 * 86400
        else:
            return None
    return when if when - now <= 60 * 86400 else None


# ---------- the table ----------
def get(sid: int):
    tables()
    return db.one("SELECT * FROM qa_sessions WHERE id=?", sid)


def by_thread(thread_id: int):
    tables()
    return db.one("SELECT * FROM qa_sessions WHERE thread_id=?", thread_id)


def _set(sid: int, **cols) -> None:
    keys = ", ".join(f"{k}=?" for k in cols)
    db.run(f"UPDATE qa_sessions SET {keys} WHERE id=?", *[json.dumps(v) if isinstance(v, list) else v
                                                           for v in cols.values()], sid)


def create(title: str, checklist: list[str], start: float, slots: int, host: int, minutes: int | None = None):
    tables()
    st = settings()
    items = [" ".join(x.strip(" -*•").split())[:100] for x in checklist if x.strip(" -*•")][:15]
    sid = db.run("INSERT INTO qa_sessions(title, checklist, start, minutes, slots, host_id, created) "
                 "VALUES(?,?,?,?,?,?,?)", " ".join(title.split())[:90], json.dumps(items), start,
                 int(minutes or st["session_minutes"]), max(1, min(int(slots), st["max_slots"])), host, db.now())
    return get(sid)


def set_message(sid: int, channel_id: int, msg_id: int) -> None:
    _set(sid, channel_id=channel_id, msg_id=msg_id)


def set_thread(sid: int, thread_id: int) -> None:
    _set(sid, thread_id=thread_id)


def end_time(r) -> float:
    return r["start"] + r["minutes"] * 60


def join(sid: int, uid: int) -> str | None:
    r = get(sid)
    if r is None or r["state"] not in ("planned", "live"):
        return "This session is over."
    j = jl(r["joined"])
    if uid in j:
        return "You're already in. See you there!"
    if len(j) >= r["slots"]:
        return "It's full. Watch this channel for the next one."
    _set(sid, joined=j + [uid])
    return None


def leave(sid: int, uid: int) -> str | None:
    r = get(sid)
    j = jl(r["joined"]) if r else []
    if r is None or r["state"] != "planned" or uid not in j:
        return "You aren't in this session." if r and r["state"] == "planned" else "You can't leave it now."
    _set(sid, joined=[x for x in j if x != uid])
    return None


def here(sid: int, uid: int) -> str | None:
    """Roll call. Walk-ins count too (they're added to the joined list)."""
    r = get(sid)
    if r is None or r["state"] != "live":
        return "Roll call is only open while the session is live."
    p = jl(r["present"])
    if uid in p:
        return "You're already on the roll call."
    j = jl(r["joined"])
    _set(sid, present=p + [uid], joined=j if uid in j else j + [uid])
    return None


def tested(sid: int, uid: int) -> str | None:
    r = get(sid)
    if r is None or r["state"] != "live":
        return "This only works while the session is live."
    if uid not in jl(r["present"]):
        return "Press **I'm here** first."
    d = jl(r["done"])
    if uid not in d:
        _set(sid, done=d + [uid])
    return None


def cancel(sid: int) -> str | None:
    r = get(sid)
    if r is None or r["state"] != "planned":
        return "Only a planned session can be cancelled."
    _set(sid, state="cancelled")
    return None


def due(now: float) -> list[tuple[int, str]]:
    """What the loop must do now, and marks it done so it happens once: r24 / r15 (reminder DMs), start, end.
    A reminder that would come too late is skipped quietly."""
    tables()
    out = []
    for r in db.q("SELECT * FROM qa_sessions WHERE state IN ('planned', 'live')"):
        sid, start = r["id"], r["start"]
        if r["state"] == "planned":
            if not r["r24"] and now >= start - 24 * 3600:
                _set(sid, r24=1)
                if now < start - 2 * 3600 and r["created"] < start - 24 * 3600:
                    out.append((sid, "r24"))
            if not r["r15"] and now >= start - 15 * 60:
                _set(sid, r15=1)
                if now < start:
                    out.append((sid, "r15"))
            if now >= start:
                _set(sid, state="live")
                out.append((sid, "start"))
                if now >= end_time(r):   # the bot was down the whole session
                    _set(sid, state="ended")
                    out.append((sid, "end"))
        elif now >= end_time(r):
            _set(sid, state="ended")
            out.append((sid, "end"))
    return out


def debrief(sid: int) -> dict:
    """Who came, who didn't, the bugs logged in it, the fixes tested in it, and who earns the session Miles."""
    from . import devboard as dv, qa, retest
    r = get(sid)
    joined, present, done = jl(r["joined"]), jl(r["present"]), jl(r["done"])
    qa.tables()
    bugs = db.q("SELECT id, title, reporter_id FROM qa_bugs WHERE session_id=? ORDER BY id", sid)
    loggers = {b["reporter_id"] for b in bugs}
    fixes = [(dv.code(i["id"]), i["title"], c["state"], c["by_id"]) for c, i in retest.of_session(sid)]
    tested = set(retest.testers(sid))
    return {"joined": joined, "present": present, "no_show": [u for u in joined if u not in present],
            "done": done, "bugs": [(b["id"], b["title"]) for b in bugs], "fixes": fixes,
            "earned": [u for u in present if u in loggers or u in done or u in tested]}
