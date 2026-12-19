"""Real numbers for the Staff HQ pictures (asbot/opsart.py): the dashboard, everyone's week, busy hours.
Plain SQL over the bot's own tables, no Discord. `name_of(uid) -> str` comes from the caller (the name people see), so
this stays testable offline."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from . import crew, db, opsart, staffprofile as sp

# what a department aims for (config/bot.yaml hq.goals). Only the line on the dashboard turns orange, nobody gets a message
GOALS = {"first_answer_h": 12, "fix_days": 3, "news_h": 24}


def goals() -> dict:
    from .core import cfg
    return {**GOALS, **((cfg().get("hq") or {}).get("goals") or {})}


def _dt(ts: float) -> datetime:
    return datetime.fromtimestamp(ts, timezone.utc)


def _local(tz_min: int, now: float) -> str:
    return f"{_dt(now) + timedelta(minutes=tz_min):%H:%M}"


def _safe(sql: str, *args, default=None):
    try:
        r = db.one(sql, *args)
        return r[0] if r and r[0] is not None else default
    except Exception:  # noqa: BLE001  (a table another cog makes may not exist yet)
        return default


def how_long(seconds: float) -> str:
    """"less than an hour", "5 hours", "9 days"."""
    h = seconds / 3600
    if h < 1:
        return "less than an hour"
    if h < 48:
        n = round(h)
        return f"{n} hour{'' if n == 1 else 's'}"
    return f"{round(h / 24)} days"


# ---------------------------------------------------------------- the dashboard
def line(team: str, now: float) -> tuple[str, bool]:
    """The one thing to know about a department right now, and if it is late."""
    from . import missions
    g = goals()
    if team == "qa":
        old = _safe("SELECT MIN(created) FROM fix_checks WHERE state='wait'")
        if old:
            return f"The oldest fix waits {how_long(now - old)}", now - old > g["fix_days"] * 86400
        if _safe("SELECT COUNT(*) FROM qa_bugs WHERE state IN ('new','needs_info')", default=0):
            return "Bugs wait for a second try", False
        return "Every fix is tested", False
    if team == "support":
        old = _safe("SELECT MIN(created) FROM tickets WHERE status='open' AND first_reply IS NULL")
        if old:
            return f"The longest wait: {how_long(now - old)}", now - old > g["first_answer_h"] * 3600
        return "Every player has an answer", False
    upd = db.kv_get("game:updated")
    at = missions._ts(upd) if upd else 0
    if at and now - at < 5 * 86400 and not missions.taken(f"news:{upd}"):
        return "The update needs patch notes", now - at > g["news_h"] * 3600
    return "Everyone knows the latest", False


def doing(uid: int) -> str:
    """What somebody is busy with: "Testing fixes", "Ticket 0041", "Take a picture"."""
    from . import missions, retest
    s = crew.get(uid)
    team = s.team if s else None
    if team == "qa" and any(c["state"] == "wait" for c, _ in retest.held(uid)):
        return "Test fixes"
    for r in missions.held(uid)[:1]:
        return missions.TASKS[r["kind"]].name
    if team == "support":
        for t in missions.my_tickets(uid)[:1]:
            return f"Ticket {t['id']:04d}"
    return ""


def board(now: float, name_of, teams: dict[str, str]) -> opsart.Board:
    from . import missions, signoff
    seats = crew.all_seats()
    monday, _ = crew.week_bounds(crew.this_week(now))
    done: dict[str, int] = {}
    for uid, s in seats.items():
        if s.status == "active" and s.team:
            done[s.team] = done.get(s.team, 0) + crew.finished(uid, monday, now + 1)
    sign = signoff.counts()
    depts = []
    for team, name in teams.items():
        text, late = line(team, now)
        depts.append(opsart.Dept(name, team, missions.waiting(team, now), sign.get(team, 0), done.get(team, 0), text, late))
    here = []
    for uid in crew.signed_on():
        s = seats.get(uid)
        here.append(opsart.Here(name_of(uid), s.team if s else None, doing(uid)))
    return opsart.Board(f"{_dt(now):%H:%M} UTC", depts, here)


# ---------------------------------------------------------------- who was here (work keeps a shift open, nobody signs on)
def shifts(since: float, until: float) -> list:
    crew.tables()
    return db.q("SELECT user_id, start, COALESCE(end_at, last_action) e, end_at, last_action FROM hq_shifts "
                "WHERE start<? AND (end_at IS NULL OR end_at>?)", until, since)


def _end(r, now: float) -> float:
    """An open shift counts up to 20 minutes after its last real action, not up to now."""
    if r["end_at"] is not None:
        return r["e"]
    return min(now, max(r["last_action"], r["start"]) + crew.AUTO_END_MIN * 60)


def minutes_grid(uid: int | None, since: float, until: float, now: float) -> list[list[float]]:
    """7 x 24 total minutes here (UTC weekday x hour) for one person (or everyone: person-minutes)."""
    g = [[0.0] * 24 for _ in range(7)]
    for r in shifts(since, until):
        if uid is not None and r["user_id"] != uid:
            continue
        end = _end(r, now)
        t = max(r["start"], since)
        while t < min(end, until):
            d = _dt(t)
            g[d.weekday()][d.hour] += 5
            t += 300
    return g


def last_work_h(uid: int, now: float) -> float | None:
    """Hours since their last real work (chat doesn't count)."""
    last = max(_safe(f"SELECT MAX(at) FROM {tb} WHERE user_id=? AND kind NOT IN ('chat_day','manual')", uid, default=0)
               for tb in ("hq_work", "duty_points"))
    return (now - last) / 3600 if last else None


# ---------------------------------------------------------------- everyone's week (private, for Heads)
def status_of(uid: int, now: float) -> str:
    if crew.open_shift(uid):
        return "on"
    if crew.on_leave_now(uid, _dt(now).strftime("%Y-%m-%d")):
        return "leave"
    h = last_work_h(uid, now)
    return "quiet" if h is None or h >= 5 * 24 else "off"


ORDER = {"ops": 0, "head": 0, "supervisor": 1, "senior": 1, "junior": 2, "trainee": 3}


def roster(now: float, name_of, rank_of, only: set[int] | None = None) -> list[opsart.RosterRow]:
    rows = []
    wk = crew.this_week(now)
    for uid, s in crew.all_seats().items():
        if s.status != "active" or (only is not None and uid not in only):
            continue
        rows.append((ORDER.get(s.rank, 5), name_of(uid).lower(), opsart.RosterRow(
            name=name_of(uid), team=s.team, rank=rank_of(uid), local=_local(s.tz_min, now),
            usual=sp.usual_today(uid, s.tz_min, now), last_work_h=last_work_h(uid, now),
            week=(len(crew.active_days(uid, wk)), crew.need_for(uid, wk)), status=status_of(uid, now))))
    return [r for _, _, r in sorted(rows, key=lambda x: x[:2])]


def coverage(now: float) -> tuple[list[list[float]], list[int]]:
    """Average people here per weekday x UTC hour over the last 4 weeks + the plan row (profiles, any day)."""
    g = minutes_grid(None, now - 28 * 86400, now, now)
    avg = [[round(v / 60 / 4, 1) for v in row] for row in g]
    plan = [0] * 24
    for uid, s in crew.all_seats().items():
        if s.status != "active":
            continue
        week = sp.usual_week(uid, s.tz_min)
        for h in range(24):
            plan[h] += max(week[d][h] for d in range(7))
    return avg, plan
