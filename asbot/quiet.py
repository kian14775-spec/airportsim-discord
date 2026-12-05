"""The quiet ladder (Staff HQ v3, handbook chapter 10). Life first: nothing here removes anyone by itself.
Day 5 with no real work: a friendly DM to the person ("All good?": I'm back / Take leave / Step down).
Day 8: their manager is asked to check in (DM + a line on their My Desk).
Day 14: the team's Head gets a card: Give 7 more days / Move to Alumni. A person decides.
Leave, a resignation in progress, or a seat younger than 5 days pauses it. Real work starts a new count.
State per person: kv quiet:<uid> = {"base": <count start>, "done": [steps], "back": <ts>, "ext": <ts>}."""
from __future__ import annotations

import json
from datetime import datetime, timezone

from . import crew, db, exits

DM_DAY, SUP_DAY, HEAD_DAY, EXTEND_DAYS = 5, 8, 14, 7
STEPS = (("dm", DM_DAY), ("sup", SUP_DAY), ("head", HEAD_DAY))


def _day_start(day: str) -> float:
    return datetime.strptime(day, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp()


def _today(now: float) -> str:
    return datetime.fromtimestamp(now, timezone.utc).strftime("%Y-%m-%d")


def last_work(uid: int) -> float:
    best = 0.0
    for sql in ("SELECT MAX(at) m FROM hq_work WHERE user_id=? AND kind NOT IN ('chat_day','manual')",
                "SELECT MAX(at) m FROM duty_points WHERE user_id=? AND kind NOT IN ('chat_day','manual')"):
        try:
            r = db.one(sql, uid)
            best = max(best, r["m"] or 0)
        except Exception:  # noqa: BLE001  (duty_points lives in another module's tables)
            pass
    return best


def state(uid: int) -> dict:
    raw = db.kv_get(f"quiet:{uid}")
    try:
        return json.loads(raw) if raw else {}
    except (TypeError, ValueError):
        return {}


def save(uid: int, st: dict) -> None:
    db.kv_set(f"quiet:{uid}", json.dumps(st))


def base(uid: int, now: float) -> float | None:
    """When the quiet count starts (None = paused: no seat, on leave, leaving)."""
    crew.tables()
    s = crew.get(uid)
    if not s or s.status != "active" or crew.on_leave_now(uid, _today(now)) or exits.pending(uid):
        return None
    b = max(last_work(uid), s.since or 0)
    r = db.one("SELECT MAX(end_day) d FROM hq_leave WHERE user_id=? AND status='approved' AND end_day<?",
               uid, _today(now))
    if r and r["d"]:
        b = max(b, _day_start(r["d"]) + 86400)      # the day after leave ended
    ext = state(uid).get("ext")
    if ext:
        b = max(b, ext - (HEAD_DAY - EXTEND_DAYS) * 86400)   # "7 more days": the Head card comes back in 7 days
    return b


def days(uid: int, now: float) -> float | None:
    b = base(uid, now)
    return None if b is None else (now - b) / 86400


def due(uid: int, now: float) -> str | None:
    """The next step to send now, or None. New real work (or leave ending) starts a new spell: nothing done yet."""
    b = base(uid, now)
    if b is None:
        return None
    st = state(uid)
    if st.get("base") != int(b):
        st = {"base": int(b), "done": []}          # a new spell (an old "7 more days" no longer matters)
        save(uid, st)
    d = (now - b) / 86400
    for step, at in STEPS:
        if d >= at and step not in st["done"]:
            return step
    return None


def mark(uid: int, step: str) -> None:
    st = state(uid)
    st.setdefault("done", [])
    if step not in st["done"]:
        st["done"].append(step)
    save(uid, st)


def said_back(uid: int, now: float) -> None:
    st = state(uid)
    st["back"] = now
    save(uid, st)


def extend(uid: int, now: float) -> None:
    """The Head gave 7 more days: no new DM or manager nudge, the Head card comes back in 7 days."""
    st = state(uid)
    st["ext"] = now
    save(uid, st)
    b = base(uid, now)
    st["base"] = int(b) if b is not None else int(now)
    st["done"] = ["dm", "sup"]
    save(uid, st)


def quiet_for_manager(manager_id: int, now: float) -> list[tuple[int, int]]:
    """(uid, quiet days) for the manager's crew at the 'check in' step or later (for My Desk)."""
    out = []
    seats = crew.all_seats()
    for uid, s in seats.items():
        if s.status != "active" or crew.manager(uid, seats, [], []) != manager_id:
            continue
        d = days(uid, now)
        if d is not None and d >= SUP_DAY:
            out.append((uid, int(d)))
    return out


def head_of(team: str | None, seats: dict) -> int | None:
    return next((u for u, s in seats.items() if s.status == "active" and s.rank == "head" and s.team == team), None)


def last_text(ts: float, now: float) -> str:
    if not ts:
        return "never"
    d = int((now - ts) // 86400)
    return f"{datetime.fromtimestamp(ts, timezone.utc):%d %b} ({d} days ago)"
