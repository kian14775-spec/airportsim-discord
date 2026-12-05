"""Trainee training (Staff HQ, step 6a): a buddy + 5 checks in 14 days. cogs/growth.py does Discord.

    1 ID set up (time zone + Roblox linked)    2 read the team guide ("Got it")
    3 shadow 2 real tasks with the buddy (the buddy presses)    4 do 3 tasks alone, the buddy checks them (presses)
    5 a 10-minute sign-off chat with the Supervisor (the Supervisor presses, after 1-4)
Buddy = a Senior in the same team, closest time zone, max 2 trainees each; no Senior free (fresh start day 1) = the
trainee's Supervisor, then the Head, no cap. A buddy with no HQ activity for 3 days = the trainee gets a new buddy.
Day 14 not done = one automatic 7-day extension; day 21 = a "not continuing?" card to the Supervisor.
All 5 done = graduated: the buddy gets Miles + the MENTOR stamp. Trainee -> Junior then waits for 2 green weeks
(asbot/growth.py makes the Ready card).
"""
from __future__ import annotations

import json

from . import crew, db

CHECKS = {"id": "Set up your ID: time zone + Roblox linked",
          "guide": "Read your team guide and press Got it",
          "shadow": "Shadow {n} real tasks with your buddy",
          "solo": "Do {n} tasks alone, your buddy checks them",
          "signoff": "10-minute sign-off chat with your Supervisor"}
SHORT = {"id": "ID set up", "guide": "team guide", "shadow": "shadowing", "solo": "solo tasks", "signoff": "sign-off"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS hq_training (user_id INTEGER PRIMARY KEY, team TEXT NOT NULL, buddy_id INTEGER,
    buddy_at REAL, start REAL NOT NULL, due REAL NOT NULL, extended INTEGER NOT NULL DEFAULT 0, guide REAL,
    shadow TEXT NOT NULL DEFAULT '[]', solo TEXT NOT NULL DEFAULT '[]', signoff REAL, signoff_by INTEGER,
    state TEXT NOT NULL DEFAULT 'on', late_sent INTEGER NOT NULL DEFAULT 0, ended REAL);
"""
_ready = False


def tables() -> None:
    global _ready
    if not _ready:
        db.conn().executescript(SCHEMA)
        _ready = True


def settings() -> dict:
    from .core import cfg
    t = (cfg().get("hq") or {}).get("training") or {}
    return {"days": 14, "extend_days": 7, "shadow": 2, "solo": 3, "buddy_max": 2, "buddy_quiet_days": 3, **t}


def jl(v) -> list:
    try:
        return json.loads(v or "[]")
    except (TypeError, ValueError):
        return []


def get(uid: int):
    tables()
    return db.one("SELECT * FROM hq_training WHERE user_id=?", uid)


def active() -> list:
    tables()
    return db.q("SELECT * FROM hq_training WHERE state='on'")


def load() -> dict[int, int]:
    """How many trainees each buddy has now."""
    out: dict[int, int] = {}
    for r in active():
        if r["buddy_id"]:
            out[r["buddy_id"]] = out.get(r["buddy_id"], 0) + 1
    return out


def _set(uid: int, **cols) -> None:
    keys = ", ".join(f"{k}=?" for k in cols)
    db.run(f"UPDATE hq_training SET {keys} WHERE user_id=?", *[json.dumps(v) if isinstance(v, list) else v
                                                              for v in cols.values()], uid)


# ---------- the buddy ----------
def pick_buddy(team: str, tz_min: int, seats: dict, load_now: dict[int, int], buddy_max: int,
               trainee: int, exclude: tuple[int, ...] = ()) -> int | None:
    """A Senior in the team with room, closest time zone (then fewest trainees, then longest seated).
    None free -> the trainee's Supervisor, then the team's Head (no cap: fresh start day 1)."""
    skip = set(exclude) | {trainee}
    seniors = [s for s in seats.values() if s.status == "active" and s.team == team and s.rank == "senior"
               and s.user_id not in skip and load_now.get(s.user_id, 0) < buddy_max]
    if seniors:
        seniors.sort(key=lambda s: (abs(s.tz_min - tz_min), load_now.get(s.user_id, 0), s.since, s.user_id))
        return seniors[0].user_id
    me = seats.get(trainee)
    sup = seats.get(me.manager_id) if me and me.manager_id else None
    if sup and sup.status == "active" and sup.user_id not in skip:
        return sup.user_id
    heads = [u for u in crew.heads_of(team, seats) if u not in skip]
    return heads[0] if heads else None


def start(uid: int, team: str, buddy: int | None, now: float | None = None) -> None:
    """A new Trainee seat: training starts (again, if they were a trainee before)."""
    tables()
    now = now or db.now()
    db.run("INSERT OR REPLACE INTO hq_training(user_id, team, buddy_id, buddy_at, start, due) VALUES(?,?,?,?,?,?)",
           uid, team, buddy, now if buddy else None, now, now + settings()["days"] * 86400)


def set_buddy(uid: int, buddy: int | None, now: float | None = None) -> None:
    _set(uid, buddy_id=buddy, buddy_at=(now or db.now()) if buddy else None)


def stop(uid: int, why: str = "stopped") -> None:
    if get(uid):
        _set(uid, state=why, ended=db.now())


# ---------- the 5 checks ----------
def id_done(uid: int) -> bool:
    linked = db.one("SELECT 1 FROM links WHERE discord_id=?", uid) is not None
    return linked and bool(db.kv_get(f"tz_set:{uid}"))


def status(r) -> dict[str, bool]:
    st = settings()
    return {"id": id_done(r["user_id"]), "guide": bool(r["guide"]), "shadow": len(jl(r["shadow"])) >= st["shadow"],
            "solo": len(jl(r["solo"])) >= st["solo"], "signoff": bool(r["signoff"])}


def lines(r) -> list[str]:
    st, s = settings(), status(r)
    out = []
    for k, text in CHECKS.items():
        n = st.get(k, 0)
        have = len(jl(r[k])) if k in ("shadow", "solo") else None
        extra = f" ({have}/{n})" if have is not None and not s[k] else ""
        out.append(f"{'✓' if s[k] else '○'} {text.format(n=n)}{extra}")
    return out


def mark_guide(uid: int) -> bool:
    r = get(uid)
    if r is None or r["state"] != "on" or r["guide"]:
        return False
    _set(uid, guide=db.now())
    return True


def add_task(uid: int, kind: str, by: int) -> str | None:
    """The buddy (or the Supervisor / Head) presses Shadowed a task / Checked a solo task."""
    r = get(uid)
    if r is None or r["state"] != "on":
        return "They aren't in training."
    lst = jl(r[kind])
    need = settings()[kind]
    if len(lst) >= need:
        return "That check is already done."
    _set(uid, **{kind: lst + [[by, db.now()]]})
    return None


def sign_off(uid: int, by: int) -> str | None:
    r = get(uid)
    if r is None or r["state"] != "on":
        return "They aren't in training."
    s = status(r)
    left = [k for k in ("id", "guide", "shadow", "solo") if not s[k]]
    if left:
        return "First the other checks: " + ", ".join(SHORT[k] for k in left) + "."
    _set(uid, signoff=db.now(), signoff_by=by)
    return None


def finish_if_done(uid: int) -> bool:
    """All 5 done -> graduated (returns True once)."""
    r = get(uid)
    if r is None or r["state"] != "on" or not all(status(r).values()):
        return False
    _set(uid, state="done", ended=db.now())
    return True


# ---------- the clock ----------
def due(now: float) -> list[tuple[int, str]]:
    """('extend', uid): day 14, 7 more days given once. ('late', uid): day 21, card to the Supervisor (once)."""
    out = []
    ext = settings()["extend_days"] * 86400
    for r in active():
        if now < r["due"]:
            continue
        if not r["extended"]:
            _set(r["user_id"], extended=1, due=r["due"] + ext)
            out.append((r["user_id"], "extend"))
        elif not r["late_sent"]:
            _set(r["user_id"], late_sent=1)
            out.append((r["user_id"], "late"))
    return out


def quiet_buddies(now: float) -> list[tuple[int, int]]:
    """(trainee, buddy) where the buddy did nothing in HQ for 3 days (and had the trainee that long)."""
    days = settings()["buddy_quiet_days"] * 86400
    out = []
    for r in active():
        b = r["buddy_id"]
        if not b or (r["buddy_at"] or now) > now - days:
            continue
        seen = db.one("SELECT MAX(at) t FROM hq_work WHERE user_id=?", b)
        if not seen or not seen["t"] or seen["t"] < now - days:
            out.append((r["user_id"], b))
    return out


def trainees_of(uid: int, seats: dict) -> list:
    """Trainees this person must act for: their buddy work, or the sign-off as their Supervisor / Head."""
    out = []
    for r in active():
        t = seats.get(r["user_id"])
        if r["buddy_id"] == uid or (t and t.manager_id == uid) or uid in crew.heads_of(r["team"], seats):
            out.append(r)
    return out
