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
          "shadow": "Watch your buddy do {n} real tasks. Your buddy ticks each one",
          "solo": "Do {n} tasks alone. Your buddy checks and ticks each one",
          "steps": "Your team's own steps ({n}). Your buddy ticks them",
          "quiz": "Pass your team's quiz (you need {n}%)",
          "signoff": "Last step: a 10-minute talk with your Supervisor. They tick it"}
SHORT = {"id": "time zone and Roblox link", "guide": "team guide", "shadow": "tasks watched with the buddy",
         "solo": "tasks done alone", "steps": "the team's own steps", "quiz": "team quiz", "signoff": "final talk"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS hq_training (user_id INTEGER PRIMARY KEY, team TEXT NOT NULL, buddy_id INTEGER,
    buddy_at REAL, start REAL NOT NULL, due REAL NOT NULL, extended INTEGER NOT NULL DEFAULT 0, guide REAL,
    shadow TEXT NOT NULL DEFAULT '[]', solo TEXT NOT NULL DEFAULT '[]', signoff REAL, signoff_by INTEGER,
    state TEXT NOT NULL DEFAULT 'on', late_sent INTEGER NOT NULL DEFAULT 0, ended REAL);
"""
# v4 Team Settings: the team's plan is copied in when training starts (a Head's change never moves the goalposts
# for someone already training): plan = {days, shadow, solo, steps:[{text}], quiz:{questions, pass}}
MIGRATIONS = ["ALTER TABLE hq_training ADD COLUMN plan TEXT", "ALTER TABLE hq_training ADD COLUMN ticks TEXT",
              "ALTER TABLE hq_training ADD COLUMN quiz REAL"]
_ready = False


def tables() -> None:
    global _ready
    if not _ready:
        c = db.conn()
        c.executescript(SCHEMA)
        for sql in MIGRATIONS:
            try:
                c.execute(sql)
            except Exception:  # noqa: BLE001  (already there)
                pass
        _ready = True


def settings() -> dict:
    from .core import cfg
    t = (cfg().get("hq") or {}).get("training") or {}
    return {"days": 14, "extend_days": 7, "shadow": 2, "solo": 3, "buddy_max": 2, "buddy_quiet_days": 3, **t}


def plan_of(r) -> dict:
    try:
        return json.loads(r["plan"] or "{}") if "plan" in r.keys() else {}
    except (TypeError, ValueError):
        return {}


def settings_for(r) -> dict:
    """The rules for this one trainee: the bot's defaults, then their team's plan as it was when they started."""
    p = plan_of(r)
    return {**settings(), **{k: int(p[k]) for k in ("days", "shadow", "solo") if k in p}}


def steps_of(r) -> list[str]:
    return [st.get("text", "") for st in (plan_of(r).get("steps") or [])]


def quiz_of(r) -> dict:
    q = plan_of(r).get("quiz") or {}
    return q if q.get("questions") else {}


def team_plan(team: str) -> dict:
    from . import teamset
    t = teamset.get(team, "training")
    q = teamset.get(team, "quiz")
    return {"days": t["days"], "shadow": t["shadow"], "solo": t["solo"], "steps": t.get("steps") or [],
            "quiz": q if q.get("questions") else {}}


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
    plan = team_plan(team)
    days = int(plan.get("days") or settings()["days"])
    db.run("INSERT OR REPLACE INTO hq_training(user_id, team, buddy_id, buddy_at, start, due, plan, ticks, quiz) "
           "VALUES(?,?,?,?,?,?,?,?,NULL)", uid, team, buddy, now if buddy else None, now, now + days * 86400,
           json.dumps(plan), "[]")


def set_buddy(uid: int, buddy: int | None, now: float | None = None) -> None:
    _set(uid, buddy_id=buddy, buddy_at=(now or db.now()) if buddy else None)


def stop(uid: int, why: str = "stopped") -> None:
    if get(uid):
        _set(uid, state=why, ended=db.now())


# ---------- the 5 checks ----------
def id_parts(uid: int) -> tuple[bool, bool]:
    """(Roblox linked with this bot, time zone set): the two halves of the ID check."""
    return db.one("SELECT 1 FROM links WHERE discord_id=?", uid) is not None, bool(db.kv_get(f"tz_set:{uid}"))


def id_done(uid: int) -> bool:
    return all(id_parts(uid))


def ticks_of(r) -> list[int]:
    return jl(r["ticks"]) if "ticks" in r.keys() else []


def status(r) -> dict[str, bool]:
    """The checks for this trainee (5, plus the team's own steps / quiz when the team has them)."""
    st = settings_for(r)
    out = {"id": id_done(r["user_id"]), "guide": bool(r["guide"]), "shadow": len(jl(r["shadow"])) >= st["shadow"],
           "solo": len(jl(r["solo"])) >= st["solo"]}
    steps = steps_of(r)
    if steps:
        out["steps"] = len(set(ticks_of(r))) >= len(steps)
    q = quiz_of(r)
    if q:
        out["quiz"] = r["quiz"] is not None and r["quiz"] >= int(q.get("pass", 80))
    out["signoff"] = bool(r["signoff"])
    return out


def lines(r) -> list[str]:
    st, s = settings_for(r), status(r)
    st = {**st, "steps": len(steps_of(r)), "quiz": int(quiz_of(r).get("pass", 80))}
    out = []
    for k in s:
        n = st.get(k, 0)
        have = len(jl(r[k])) if k in ("shadow", "solo") else len(set(ticks_of(r))) if k == "steps" else None
        extra = f" ({have} of {n} done)" if have is not None and not s[k] else ""
        out.append(f"{'✓' if s[k] else '○'} {CHECKS[k].format(n=n)}{extra}")
    if "steps" in s:
        done = set(ticks_of(r))
        out += [f"   {'✓' if i in done else '·'} {t}" for i, t in enumerate(steps_of(r))]
    return out


def tick_step(uid: int, idx: int, by: int) -> str | None:
    r = get(uid)
    if r is None or r["state"] != "on":
        return "They aren't in training."
    if not 0 <= idx < len(steps_of(r)):
        return "That step isn't there."
    t = ticks_of(r)
    if idx in t:
        return "Already ticked."
    _set(uid, ticks=t + [idx])
    return None


def quiz_score(r, answers: list[int]) -> int:
    qs = quiz_of(r).get("questions") or []
    if not qs:
        return 0
    right = sum(1 for q, a in zip(qs, answers) if int(q.get("a", 0)) == a)
    return round(100 * right / len(qs))


def save_quiz(uid: int, score: int) -> bool:
    """Keeps the best try. True = passed."""
    r = get(uid)
    if r is None:
        return False
    best = max(score, r["quiz"] or 0)
    _set(uid, quiz=best)
    return best >= int(quiz_of(r).get("pass", 80))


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
    need = settings_for(r)[kind]
    if len(lst) >= need:
        return "That check is already done."
    _set(uid, **{kind: lst + [[by, db.now()]]})
    return None


def sign_off(uid: int, by: int) -> str | None:
    r = get(uid)
    if r is None or r["state"] != "on":
        return "They aren't in training."
    s = status(r)
    left = [k for k in s if k != "signoff" and not s[k]]
    if left:
        return "Not yet. These checks are still open: " + ", ".join(SHORT[k] for k in left) + "."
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
