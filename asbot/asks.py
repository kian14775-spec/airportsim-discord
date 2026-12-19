"""Ask for help and Emergency (the rules; cogs/asks.py shows the cards).

Ask for help   You pick one person. They get your question as a DM from the bot and answer there. Nobody else sees it.
               No answer after 24 hours: the bot asks you if the next person should get it too. It never moves by itself,
               because it can be about somebody.
Emergency      Rings Kian, Dalz and every Head at once, and again every 15 minutes until one of them presses I have it.
"""
from __future__ import annotations

import json
from dataclasses import dataclass

from . import crew, db

LATE_HOURS = 24
RING_MIN, RING_FAST, RING_MAX = 15, 8, 24      # every 15 minutes 8 times, then every hour, 24 rings in total

SCHEMA = """
CREATE TABLE IF NOT EXISTS asks (id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, from_id INTEGER NOT NULL,
    to_ids TEXT NOT NULL, text TEXT NOT NULL, link TEXT, state TEXT NOT NULL DEFAULT 'open', made_at REAL NOT NULL,
    last_at REAL NOT NULL, rings INTEGER NOT NULL DEFAULT 1, nudged REAL, by_id INTEGER, answer TEXT, done_at REAL,
    msgs TEXT NOT NULL DEFAULT '[]', old_id INTEGER);
"""
_ready = False


def tables() -> None:
    global _ready
    if _ready:
        return
    crew.tables()
    db.conn().executescript(SCHEMA)
    _ready = True
    # the old "Raise it" questions that were still open move over once, so nobody's question gets lost
    for r in db.q("SELECT * FROM raises WHERE status='open'"):
        db.run("INSERT INTO asks(kind, from_id, to_ids, text, link, made_at, last_at, msgs, old_id) VALUES(?,?,?,?,?,?,?,?,?)",
               "sos" if r["kind"] == "sev1" else "ask", r["from_id"], r["to_ids"], r["text"], r["link"], r["created"],
               db.now(), r["msgs"], r["id"])
        db.run("UPDATE raises SET status='moved' WHERE id=?", r["id"])


def jl(text) -> list:
    return crew.jload(text)


def _boss_ids() -> tuple[list[int], list[int]]:
    from .core import cfg
    hq = cfg().get("hq") or {}
    return [int(x) for x in hq.get("director") or []], [int(x) for x in hq.get("signers") or hq.get("founders") or []]


@dataclass(frozen=True)
class Person:
    id: int
    line: str                # who they are, in a few words


def people(uid: int, now: float | None = None) -> list[Person]:
    """Who this person can ask, the closest first. People who are away are left out (Kian and Dalz never are)."""
    from . import training
    now = now or db.now()
    seats = crew.all_seats()
    s = seats.get(uid)
    director, founders = _boss_ids()
    out: list[Person] = []

    def add(who: int | None, line: str, boss: bool = False) -> None:
        if not who or who == uid or any(p.id == who for p in out):
            return
        x = seats.get(who)
        if boss or (x and x.status == "active" and not crew.on_leave_now(who, crew._day(now))):
            out.append(Person(who, line))

    r = training.running(uid)
    if r is not None:
        add(r["buddy_id"], "Your buddy")
    team = [x for x in seats.values() if x.status == "active" and s and x.team == s.team]
    for x in sorted((x for x in team if x.rank in ("senior", "supervisor")), key=lambda x: x.since)[:3]:
        add(x.user_id, crew.title(x.team, x.rank))
    for x in team:
        if x.rank == "head":
            add(x.user_id, crew.title(x.team, x.rank))
    if s and s.rank in ("head", "ops"):                       # Heads ask each other too
        for x in seats.values():
            if x.status == "active" and x.rank == "head" and x.user_id != uid:
                add(x.user_id, crew.title(x.team, x.rank))
    for d in director:
        add(d, "Director. Runs the staff team", True)
    for f in founders:
        add(f, "Founder. Makes the game", True)
    return out


def get(aid: int):
    tables()
    return db.one("SELECT * FROM asks WHERE id=?", aid)


def by_old(rid: int):
    """The question an old "Raise it" card belongs to."""
    tables()
    return db.one("SELECT * FROM asks WHERE old_id=?", rid)


def add(kind: str, uid: int, to: list[int], text: str, link: str | None = None, now: float | None = None) -> int:
    tables()
    now = now or db.now()
    return db.run("INSERT INTO asks(kind, from_id, to_ids, text, link, made_at, last_at) VALUES(?,?,?,?,?,?,?)",
                  kind, uid, json.dumps(to), text.strip()[:1500], (link or "").strip()[:300] or None, now, now)


def waiting_on(uid: int) -> list:
    """Questions that wait for this person's answer."""
    tables()
    return [r for r in db.q("SELECT * FROM asks WHERE state='open' AND kind='ask' ORDER BY made_at") if uid in jl(r["to_ids"])]


def alarms(uid: int) -> list:
    """Emergencies nobody has yet that ring this person."""
    tables()
    return [r for r in db.q("SELECT * FROM asks WHERE state='open' AND kind='sos' ORDER BY made_at") if uid in jl(r["to_ids"])]


def answer(aid: int, by: int, text: str, now: float | None = None) -> str | None:
    """None = saved, else why not."""
    r = get(aid)
    if r is None or r["state"] != "open":
        return "This one has an answer already."
    if by not in jl(r["to_ids"]):
        return "This question is for someone else."
    db.run("UPDATE asks SET state='done', by_id=?, answer=?, done_at=? WHERE id=?", by, text.strip()[:1500], now or db.now(), aid)
    crew.work(by, "helped", f"ask:{aid}", now)
    return None


def drop(aid: int) -> None:
    """It could not be delivered (their DMs are closed)."""
    db.run("UPDATE asks SET state='gone', done_at=? WHERE id=?", db.now(), aid)


def save_msgs(aid: int, msgs: list) -> None:
    db.run("UPDATE asks SET msgs=? WHERE id=?", json.dumps(msgs), aid)


# ---------------------------------------------------------------- no answer
def late(now: float | None = None) -> list:
    """Questions without an answer for a day, where the sender wasn't asked yet what to do."""
    tables()
    return db.q("SELECT * FROM asks WHERE state='open' AND kind='ask' AND nudged IS NULL AND last_at<?",
                (now or db.now()) - LATE_HOURS * 3600)


def nudged(aid: int, now: float | None = None) -> None:
    db.run("UPDATE asks SET nudged=? WHERE id=?", now or db.now(), aid)


def next_person(r, now: float | None = None) -> Person | None:
    """Who could get it next: the one after the last person who has it. After the last one: Kian or Dalz."""
    all_ = people(r["from_id"], now)
    had = jl(r["to_ids"])
    at = max((i for i, p in enumerate(all_) if p.id in had), default=-1)
    director, founders = _boss_ids()
    rest = all_[at + 1:] + [p for p in all_[:at + 1] if p.id in director + founders]
    return next((p for p in rest if p.id not in had), None)


def pass_on(aid: int, uid: int, now: float | None = None) -> Person | None:
    """The sender said yes: the next person gets it too."""
    r = get(aid)
    if r is None or r["state"] != "open" or r["from_id"] != uid:
        return None
    p = next_person(r, now)
    if p:
        db.run("UPDATE asks SET to_ids=?, last_at=?, nudged=NULL WHERE id=?", json.dumps(jl(r["to_ids"]) + [p.id]),
               now or db.now(), aid)
    return p


def wait_more(aid: int, uid: int, now: float | None = None) -> None:
    """The sender waits another day."""
    r = get(aid)
    if r is not None and r["from_id"] == uid:
        db.run("UPDATE asks SET last_at=?, nudged=NULL WHERE id=?", now or db.now(), aid)


# ---------------------------------------------------------------- emergency
def ring_list(uid: int) -> list[int]:
    """Kian, Dalz and every Head (not the one who pressed it)."""
    director, founders = _boss_ids()
    heads = [s.user_id for s in crew.all_seats().values() if s.status == "active" and s.rank in ("head", "ops")]
    return [u for u in dict.fromkeys(director + founders + heads) if u != uid]


def to_ring(now: float | None = None) -> list:
    """Emergencies nobody took yet that are due for another ring."""
    tables()
    now = now or db.now()
    return [r for r in db.q("SELECT * FROM asks WHERE state='open' AND kind='sos'") if r["rings"] < RING_MAX
            and now - r["last_at"] >= (RING_MIN if r["rings"] < RING_FAST else 60) * 60]


def rang(aid: int, now: float | None = None) -> None:
    db.run("UPDATE asks SET rings=rings+1, last_at=? WHERE id=?", now or db.now(), aid)


def have(aid: int, by: int, now: float | None = None) -> str | None:
    """I have it. None = yours now, else why not."""
    r = get(aid)
    if r is None:
        return "That one is gone."
    if r["state"] != "open":
        return "Someone has it already."
    if by not in jl(r["to_ids"]):
        return "This one is for Kian, Dalz and the Heads."
    db.run("UPDATE asks SET state='done', by_id=?, done_at=? WHERE id=?", by, now or db.now(), aid)
    crew.work(by, "helped", f"ask:{aid}", now)
    return None
