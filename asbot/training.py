"""A Trainee's 14 days with a buddy (the rules; My Desk shows one step at a time, cogs/growth.py does the Discord side).

    read    the pages of their department, then **Got it**
    watch   watch their buddy do 2 real tasks (the buddy says yes)
    solo    their own first 3 tasks (the buddy says yes, or whoever signs that kind of task)
    steps   the department's own steps, from Team Settings (the buddy says yes)
    quiz    the department's quiz, when it has one
    ready   the buddy says "ready", then the Head signs: from then on they work alone

Every yes is a line on somebody's list (asbot/signoff.py). Something handed in that nobody looked at yet never blocks:
the next step opens already.
Buddy = a Senior of the department with the closest time zone (2 Trainees at most). No Senior free = the Head.
A buddy who did nothing for 3 days = a new buddy. Not done after 14 days = 7 more, by itself. After that the Head is asked.
"""
from __future__ import annotations

import json

from . import crew, db

PARTS = ("read", "watch", "solo", "steps", "quiz", "ready")
WORDS = {"read": "Read the pages of your department", "watch": "Watch your buddy do {n} tasks",
         "solo": "Do {n} tasks. Your buddy looks at each one", "steps": "Your department's {n} steps",
         "quiz": "Pass the quiz", "ready": "Your buddy and your Head say: ready"}
COL = {"watch": "shadow", "solo": "solo"}
SOLO = ("fix", "bug_real", "task", "reply", "answer", "news", "post", "partner")   # signed = one of the first 3 tasks

SCHEMA = """
CREATE TABLE IF NOT EXISTS hq_training (user_id INTEGER PRIMARY KEY, team TEXT NOT NULL, buddy_id INTEGER,
    buddy_at REAL, start REAL NOT NULL, due REAL NOT NULL, extended INTEGER NOT NULL DEFAULT 0, guide REAL,
    shadow TEXT NOT NULL DEFAULT '[]', solo TEXT NOT NULL DEFAULT '[]', signoff REAL, signoff_by INTEGER,
    state TEXT NOT NULL DEFAULT 'on', late_sent INTEGER NOT NULL DEFAULT 0, ended REAL);
"""
# The department's plan is copied in when training starts (a Head's change never moves the goalposts for someone
# who is in it already): plan = {days, shadow, solo, steps:[{text}], quiz:{questions, pass}}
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
    return {"days": 14, "extend_days": 7, "shadow": 2, "solo": 3, "buddy_max": 2, "buddy_quiet_days": 3, "more": 2, **t}


def plan_of(r) -> dict:
    try:
        return json.loads(r["plan"] or "{}") if "plan" in r.keys() else {}
    except (TypeError, ValueError):
        return {}


def settings_for(r) -> dict:
    """The rules for this one Trainee: the bot's defaults, then their department's plan as it was when they started."""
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


def running(uid: int):
    """Their training, when they are in it now."""
    r = get(uid)
    return r if r is not None and r["state"] == "on" else None


def active() -> list:
    tables()
    return db.q("SELECT * FROM hq_training WHERE state='on'")


def load() -> dict[int, int]:
    """How many Trainees each buddy has now."""
    out: dict[int, int] = {}
    for r in active():
        if r["buddy_id"]:
            out[r["buddy_id"]] = out.get(r["buddy_id"], 0) + 1
    return out


def _set(uid: int, **cols) -> None:
    keys = ", ".join(f"{k}=?" for k in cols)
    db.run(f"UPDATE hq_training SET {keys} WHERE user_id=?", *[json.dumps(v) if isinstance(v, (list, dict)) else v
                                                              for v in cols.values()], uid)


# ---------- the buddy ----------
def pick_buddy(team: str, tz_min: int, seats: dict, load_now: dict[int, int], buddy_max: int,
               trainee: int, exclude: tuple[int, ...] = ()) -> int | None:
    """A Senior of the department with room, closest time zone first. No Senior free = the Head (no limit)."""
    skip = set(exclude) | {trainee}
    ok = [s for s in seats.values() if s.status == "active" and s.team == team and s.user_id not in skip]
    seniors = [s for s in ok if s.rank in ("senior", "supervisor") and load_now.get(s.user_id, 0) < buddy_max]
    if seniors:
        def far(s):
            d = abs(s.tz_min - tz_min)
            return min(d, 1440 - d)
        return min(seniors, key=lambda s: (far(s), load_now.get(s.user_id, 0), s.since, s.user_id)).user_id
    return next((s.user_id for s in ok if s.rank == "head"), None)


def start(uid: int, team: str, buddy: int | None, now: float | None = None) -> None:
    """A new Trainee: training starts (again, if they were one before)."""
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


def trainees_of(uid: int, seats: dict | None = None) -> list:
    """The Trainees this person is the buddy of."""
    return [r for r in active() if r["buddy_id"] == uid]


# ---------- how far they are ----------
def id_parts(uid: int) -> tuple[bool, bool]:
    """(Roblox linked with this bot, time zone set)."""
    return db.one("SELECT 1 FROM links WHERE discord_id=?", uid) is not None, bool(db.kv_get(f"tz_set:{uid}"))


def ticks_of(r) -> list[int]:
    return jl(r["ticks"]) if "ticks" in r.keys() else []


def parts(r) -> list[tuple[str, int, int]]:
    """[(part, done, needed)] in order. A part that this department doesn't have is left out."""
    st = settings_for(r)
    q = quiz_of(r)
    out = [("read", int(bool(r["guide"])), 1),
           ("watch", min(len(jl(r["shadow"])), st["shadow"]), st["shadow"]),
           ("solo", min(len(jl(r["solo"])), st["solo"]), st["solo"]),
           ("steps", len({i for i in ticks_of(r) if i < len(steps_of(r))}), len(steps_of(r)))]
    if q:
        out.append(("quiz", int(r["quiz"] is not None and r["quiz"] >= int(q.get("pass", 80))), 1))
    out.append(("ready", int(bool(r["signoff"])), 1))
    return [p for p in out if p[2] > 0]


def status(r) -> dict[str, bool]:
    return {k: have >= need for k, have, need in parts(r)}


def total(r) -> tuple[int, int]:
    """(done, all) over every part: 4 of 11."""
    p = parts(r)
    return sum(h for _k, h, _n in p), sum(n for _k, _h, n in p)


def lines(r) -> list[str]:
    """The whole list, ticked."""
    out = []
    for k, have, need in parts(r):
        ok = have >= need
        more = f" ({have} of {need})" if need > 1 and not ok else ""
        out.append(f"{'✓' if ok else '○'} {WORDS[k].format(n=need)}{more}")
        if k == "steps" and not ok:
            out += [f"   {'✓' if i in ticks_of(r) else '○'} {t}" for i, t in enumerate(steps_of(r))]
    return out


# ---------- what waits for somebody's yes ----------
def task_ref(row) -> str:
    """Which task a signature belongs to: five fixes of one pack are one task."""
    from . import signoff
    d = signoff.data(row)
    return d.get("task") or (d.get("work") or [row["ref"]])[0]


def handed_in(uid: int) -> dict[str, set]:
    """Handed in, and nobody looked at it yet: {"watch": {...}, "solo": {...}, "steps": {0, 2}, "ready": {...}}."""
    from . import signoff
    out: dict[str, set] = {"watch": set(), "solo": set(), "steps": set(), "ready": set()}
    for x in signoff.of_maker(uid):
        if x["kind"] == "watch":
            out["watch"].add(x["ref"])
        elif x["kind"] == "step":
            out["steps"].add(int(signoff.data(x).get("idx", -1)))
        elif x["kind"] == "ready":
            out["ready"].add(x["ref"])
        elif x["kind"] in SOLO:
            out["solo"].add(task_ref(x))
    if signoff.open_for("step_two", f"step_two:{uid}") is not None:
        out["ready"].add("step_two")
    return out


def next_part(r) -> tuple[str, int, int] | None:
    """(part, done or handed in, needed) of the first thing they can do now. None = everything waits for a yes."""
    wait = handed_in(r["user_id"])
    for k, have, need in parts(r):
        if k == "ready":
            return None
        if k == "steps":
            have = len(set(ticks_of(r)) | wait["steps"])
        else:
            have += len(wait.get(k, ()))
        if have < need:
            return k, have, need
    return None


def next_step(r) -> int | None:
    """The first of the department's own steps they didn't hand in yet."""
    no = set(ticks_of(r)) | handed_in(r["user_id"])["steps"]
    return next((i for i in range(len(steps_of(r))) if i not in no), None)


# ---------- saving ----------
def tick_step(uid: int, idx: int, by: int) -> str | None:
    r = running(uid)
    if r is None:
        return "They aren't in training."
    if not 0 <= idx < len(steps_of(r)):
        return "That step isn't there."
    t = ticks_of(r)
    if idx in t:
        return "That one is done already."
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
    r = running(uid)
    if r is None or r["guide"]:
        return False
    _set(uid, guide=db.now())
    return True


def add_task(uid: int, kind: str, by: int, ref: str = "") -> str | None:
    """A yes: they watched a task (`watch`) or did one (`solo`). The same task twice counts once."""
    r = running(uid)
    if r is None:
        return "They aren't in training."
    col = COL.get(kind, kind)
    lst = jl(r[col])
    if ref and any(len(x) > 2 and x[2] == ref for x in lst):
        return "That one counts already."
    if len(lst) >= settings_for(r)[col]:
        return "That part is done already."
    _set(uid, **{col: lst + [[by, db.now(), ref]]})
    return None


def ready_to_ask(r) -> bool:
    """Everything is done and nobody was asked yet: is this Trainee ready?"""
    if r is None or r["state"] != "on" or handed_in(r["user_id"])["ready"]:
        return False
    return all(have >= need for k, have, need in parts(r) if k != "ready")


def mark_ready(uid: int, by: int) -> None:
    """Their buddy says ready. Now the Head."""
    _set(uid, signoff=db.now(), signoff_by=by)


def more_time(uid: int) -> int:
    """Not yet: 2 more tasks, and a week more to do them. Returns how many tasks."""
    r = running(uid)
    if r is None:
        return 0
    n = int(settings()["more"])
    p = plan_of(r)
    p["solo"] = settings_for(r)["solo"] + n
    _set(uid, plan=p, signoff=None, signoff_by=None, due=max(r["due"], db.now() + 7 * 86400))
    return n


def finish(uid: int) -> None:
    """The Head signed: they work alone now."""
    _set(uid, state="done", ended=db.now())


# ---------- the clock ----------
def due(now: float) -> list[tuple[int, str]]:
    """('extend', uid): day 14, 7 more days, once. ('late', uid): day 21, the Head is asked (once)."""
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


def extend(uid: int, days: int = 7) -> None:
    """The Head gives them time."""
    r = running(uid)
    if r is not None:
        _set(uid, late_sent=0, due=max(r["due"], db.now()) + days * 86400)


def quiet_buddies(now: float) -> list[tuple[int, int]]:
    """(trainee, buddy) where the buddy did nothing on staff for 3 days (and had the Trainee that long)."""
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
