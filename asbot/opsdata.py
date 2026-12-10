"""Real numbers for the Staff HQ v3 pictures (asbot/opsart.py). Plain SQL over the bot's own tables, no Discord:
shifts (hq_shifts, auto + manual), work (hq_work + duty_points), tickets, QA bugs, incidents, staff profiles.
`name_of(uid) -> str` comes from the caller (member display name), so this stays testable offline."""
from __future__ import annotations

import statistics
from datetime import datetime, timedelta, timezone

from . import crew, db, opsart, staffprofile as sp

TEAM_KEY = {"media": "content"}                       # the seat team key -> the picture's team colour


def team_key(team: str | None) -> str | None:
    return TEAM_KEY.get(team or "", team)


def _dt(ts: float) -> datetime:
    return datetime.fromtimestamp(ts, timezone.utc)


def _local(tz_min: int, now: float) -> str:
    return f"{_dt(now) + timedelta(minutes=tz_min):%H:%M}"


def _safe(sql: str, *args, default=0):
    try:
        r = db.one(sql, *args)
        return r[0] if r and r[0] is not None else default
    except Exception:  # noqa: BLE001  (a table another cog makes may not exist yet)
        return default


def _rows(sql: str, *args) -> list:
    try:
        return db.q(sql, *args)
    except Exception:  # noqa: BLE001
        return []


# ---------- what's waiting ----------
# only tickets where staff have to do something: 'waiting' = staff answered and the member has to reply,
# 'closing' = the member was asked if it's solved, 'bot' = the Support Agent is still on it
TICKETS_WAITING = "SELECT COUNT(*) FROM tickets WHERE status='open'"
BUGS_WAITING = "SELECT COUNT(*) FROM qa_bugs WHERE state IN ('new','reproduced') AND dup_of IS NULL"
INCIDENTS_OPEN = "SELECT COUNT(*) FROM tower_incidents WHERE status!='resolved'"


def queue() -> dict[str, int]:
    return {"tickets": _safe(TICKETS_WAITING), "bugs": _safe(BUGS_WAITING), "incidents": _safe(INCIDENTS_OPEN)}


def queue_at(ts: float) -> int:
    """Tickets + incidents waiting at a moment (from their open/close times), for the sparkline."""
    t = _safe("SELECT COUNT(*) FROM tickets WHERE created<=? AND (closed IS NULL OR closed>?) AND status!='bot'", ts, ts)
    i = _safe("SELECT COUNT(*) FROM tower_incidents WHERE opened<=? AND (resolved_at IS NULL OR resolved_at>?)", ts, ts)
    return t + i


def first_reply_min(now: float, uid: int | None = None) -> int | None:
    """Median minutes to the first staff reply: last 7 days (the board) or 30 days (one person's own tickets)."""
    for span in ((30 * 86400,) if uid else (7 * 86400,)):
        sql = ("SELECT first_reply - created d FROM tickets WHERE first_reply IS NOT NULL AND created>=?"
               + (" AND claimed_by=?" if uid else ""))
        rows = _rows(sql, now - span, *((uid,) if uid else ()))
        vals = [r["d"] / 60 for r in rows if r["d"] is not None and r["d"] >= 0]
        if vals:
            return round(statistics.median(vals))
    return None


# ---------- shifts ----------
def shifts(since: float, until: float) -> list:
    crew.tables()
    return db.q("SELECT user_id, start, COALESCE(end_at, last_action) e, end_at, last_action FROM hq_shifts "
                "WHERE start<? AND (end_at IS NULL OR end_at>?)", until, since)


def _end(r, now: float) -> float:
    """v4 (no AFK credit): an open shift counts up to 20 min after its last real action, not up to now."""
    if r["end_at"] is not None:
        return r["e"]
    return min(now, max(r["last_action"], r["start"]) + crew.AUTO_END_MIN * 60)


def people_per_hour(since: float, hours: int, now: float) -> list[int]:
    """Distinct people on in each hour from `since`. An open shift counts up to now: that person is on the
    "on duty now" list right now, so the bar of this hour has to show them too (the 20-minute rule of `_end` is
    for hours credit, and it left a signed-on person out of the current hour)."""
    seen: list[set] = [set() for _ in range(hours)]
    until = since + hours * 3600
    for r in shifts(since, until):
        end = now if r["end_at"] is None else r["e"]
        t = max(r["start"], since)
        while t < min(end, until):      # hour by hour: a 10-minute step missed the first minutes of a new hour
            h = int((t - since) // 3600)
            seen[h].add(r["user_id"])
            t = since + (h + 1) * 3600
    return [len(x) for x in seen]


def minutes_grid(uid: int | None, since: float, until: float, now: float) -> list[list[float]]:
    """7 x 24 total minutes on (UTC weekday x hour) for one person (or everyone: person-minutes)."""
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


# ---------- work ----------
LABELS = {"ticket_closed": "Tickets", "fast_reply": "Tickets", "ticket_rescue": "Tickets", "mod_action": "Moderation",
          "warn": "Moderation", "bug_confirmed": "Bugs", "bug_fixed": "Bugs", "test_session": "Test sessions",
          "buddy_grad": "Training", "video": "Content", "social_post": "Content", "event_hosted": "Events",
          "mission": "Missions", "qa": "Bugs", "incident": "Incidents", "tower_ban": "Incidents", "buddy": "Training",
          "training": "Training", "report_note": "Reports", "media_submitted": "Content", "media_checked": "Content",
          "mission_checked": "Missions", "raise_handled": "Raise it", "leave_decided": "Leave", "seat": "Seats",
          "hiring_open": "Hiring", "hiring_vote": "Hiring", "hiring_decide": "Hiring", "hiring_interview": "Hiring"}


def work_items(uid: int, since: float) -> list[tuple[float, str]]:
    out = [(r["at"], r["kind"]) for r in _rows("SELECT at, kind FROM hq_work WHERE user_id=? AND at>=?", uid, since)]
    out += [(r["at"], r["kind"]) for r in _rows("SELECT at, kind FROM duty_points WHERE user_id=? AND at>=? AND "
                                               "kind NOT IN ('chat_day','manual')", uid, since)]
    return sorted(out)


def last_work_h(uid: int, now: float) -> float | None:
    a = _safe("SELECT MAX(at) FROM hq_work WHERE user_id=? AND kind NOT IN ('chat_day','manual')", uid, default=None)
    b = _safe("SELECT MAX(at) FROM duty_points WHERE user_id=? AND kind NOT IN ('chat_day','manual')", uid,
              default=None)
    last = max([x for x in (a, b) if x] or [0])
    return (now - last) / 3600 if last else None


def mix(uid: int, now: float) -> list[tuple[str, int]]:
    n: dict[str, int] = {}
    for _, k in work_items(uid, now - 30 * 86400):
        lab = LABELS.get(k, k.replace("_", " ").capitalize())
        n[lab] = n.get(lab, 0) + 1
    return sorted(n.items(), key=lambda x: -x[1])[:5]


def doing(uid: int, since: float) -> str:
    items = work_items(uid, since)
    return LABELS.get(items[-1][1], items[-1][1].replace("_", " ").capitalize()) if items else ""


# ---------- the pictures' data ----------
def forecast(now: float, seats: dict | None = None) -> list[int]:
    """People usually on in each UTC hour today (their profiles; people on leave left out)."""
    seats = seats if seats is not None else crew.all_seats()
    out = [0] * 24
    day = now - now % 86400
    for uid, s in seats.items():
        if s.status != "active" or crew.on_leave_now(uid, _dt(now).strftime("%Y-%m-%d")):
            continue
        for h, v in enumerate(sp.usual_today(uid, s.tz_min, day + 3600)):
            out[h] += v
    return out


def ops(now: float, name_of, rank_of) -> opsart.Ops:
    seats = crew.all_seats()
    t = _dt(now)
    on = []
    for r in db.q("SELECT * FROM hq_shifts WHERE end_at IS NULL ORDER BY start"):
        uid = r["user_id"]
        s = seats.get(uid)
        on.append(opsart.OnDuty(name=name_of(uid), team=team_key(s.team) if s and s.status == "active" else None, rank=rank_of(uid),
                                local=_local(s.tz_min, now) if s else "-", minutes_on=int((now - r["start"]) // 60),
                                doing=doing(uid, r["start"]) or ("Signed on" if not r["auto"] else "")))
    day0 = now - now % 86400
    today = people_per_hour(day0, 24, now)
    spark_from = now - now % 3600 - 11 * 3600
    on_spark = people_per_hour(spark_from, 12, now)
    queue_spark = [queue_at(spark_from + i * 3600 + 3599) for i in range(11)] + [sum(queue().values())]
    return opsart.Ops(clock=f"{t:%H:%M} UTC", now_hour=t.hour + t.minute / 60, on=on, queue=queue(),
                      first_reply_min=first_reply_min(now),
                      staff_total=len({u for u, s in seats.items() if s.status == "active"}
                                      | {r["user_id"] for r in db.q("SELECT user_id FROM hq_shifts WHERE end_at IS NULL")}),
                      today=today, forecast=forecast(now, seats), on_spark=on_spark, queue_spark=queue_spark)


def status_of(uid: int, now: float) -> str:
    if crew.open_shift(uid):
        return "on"
    if crew.on_leave_now(uid, _dt(now).strftime("%Y-%m-%d")):
        return "leave"
    h = last_work_h(uid, now)
    return "quiet" if h is None or h >= 5 * 24 else "off"


def roster(now: float, name_of, rank_of, only: set[int] | None = None) -> list[opsart.RosterRow]:
    rows = []
    wk = crew.this_week(now)
    order = {"ops": 0, "head": 0, "supervisor": 1, "senior": 2, "junior": 3, "trainee": 4}
    for uid, s in crew.all_seats().items():
        if s.status != "active" or (only is not None and uid not in only):
            continue
        rows.append((order.get(s.rank, 5), name_of(uid).lower(), opsart.RosterRow(
            name=name_of(uid), team=team_key(s.team), rank=rank_of(uid), local=_local(s.tz_min, now),
            usual=sp.usual_today(uid, s.tz_min, now), last_work_h=last_work_h(uid, now),
            week=(len(crew.active_days(uid, wk)), crew.need_for(uid, wk)), status=status_of(uid, now))))
    return [r for _, _, r in sorted(rows, key=lambda x: x[:2])]


def weeks8(uid: int, now: float) -> list[int]:
    out = []
    for i in range(7, -1, -1):
        out.append(len(crew.active_days(uid, crew.this_week(now - i * 7 * 86400))))
    return out


def staff_card(uid: int, now: float, name_of, rank_of, manager_text: str) -> opsart.StaffCard:
    s = crew.get(uid)
    tz = s.tz_min if s else 0
    prof = sp.get(uid)
    wk = crew.this_week(now)
    grid = minutes_grid(uid, now - 28 * 86400, now, now)
    actual = [[min(60.0, v / 4) for v in row] for row in grid]
    since = f"{_dt(s.since).day} {_dt(s.since):%b %Y}" if s and s.since else "-"
    return opsart.StaffCard(
        name=name_of(uid), team=team_key(s.team) if s and s.status == "active" else None, rank=rank_of(uid),
        staff_no=crew.staff_no_text(s.staff_no) if s else "-", since=since, manager=manager_text,
        local=_local(tz, now), tz=crew.tz_text(tz) if sp.tz_set(uid) else "not set",
        languages=", ".join(prof["langs"]) or "not set", devices=", ".join(prof["devices"]) or "not set",
        week=(len(crew.active_days(uid, wk)), crew.need_for(uid, wk)), streak=crew.streak(uid, wk),
        last_work_h=last_work_h(uid, now),
        first_reply_min=first_reply_min(now, uid) if s and s.team == "support" else None,
        usual=sp.usual_week(uid, tz, prof), actual=actual, weeks8=weeks8(uid, now), mix=mix(uid, now))


def coverage(now: float) -> tuple[list[list[float]], list[int]]:
    """Average people on per weekday x UTC hour over the last 4 weeks + the plan row (profiles, any day)."""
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
