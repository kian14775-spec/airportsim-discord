"""Promotion Ready cards + Staff of the Week (Staff HQ, steps 6a/6b): the rules. cogs/growth.py does Discord.

Promotions: the bot only offers the button when the rule is met (plan doc Part 9).
    Trainee -> Junior: training done (5 checks) + 2 green weeks since the seat -> Ready card in the team's
        -leads channel -> the Supervisor (or Head / Kian) presses Promote.
    Junior -> Senior: 6 green weeks of the last 8 + top half of the team's Miles in 3 of them + no Warning in
        60 days -> Ready card -> the Supervisor presses Recommend -> the Head (or Kian) presses Approve.
    Senior -> Supervisor and up: Kian's call (/seat set). Never while on leave. "Not yet" = asked again in 4 weeks.
Staff of the Week: Sunday 18:00 UTC the bot ranks the week (Miles / the team's median, fair across teams), the
    winner's Head gets a private heads-up with Skip; Monday 18:00 UTC the card goes in #staff-news (HQ only).
    Eligible: green week, no Warning in 30 days, not picked in the last 4 weeks, not on leave, not a Head / Ops.
    Tie: fewer picks so far, then seated earlier. Nobody eligible = no post that week.
"""
from __future__ import annotations

import json
import math

from . import crew, db, training

SCHEMA = """
CREATE TABLE IF NOT EXISTS hq_promos (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, team TEXT,
    to_rank TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'ready', why TEXT, channel_id INTEGER, msg_id INTEGER,
    rec_by INTEGER, by_id INTEGER, created REAL NOT NULL, decided REAL);
CREATE TABLE IF NOT EXISTS hq_sotw (week TEXT PRIMARY KEY, ranking TEXT NOT NULL DEFAULT '[]', pick INTEGER,
    skipped TEXT NOT NULL DEFAULT '[]', state TEXT NOT NULL DEFAULT 'picked', picked_at REAL, posted_at REAL);
"""
_ready = False
NEXT = {"trainee": "junior", "junior": "senior"}


def tables() -> None:
    global _ready
    if not _ready:
        db.conn().executescript(SCHEMA)
        _ready = True


def settings() -> dict:
    from .core import cfg
    g = (cfg().get("hq") or {}).get("growth") or {}
    return {"trainee_green": 2, "senior_green": 6, "senior_window": 8, "senior_top_weeks": 3, "senior_clean_days": 60,
            "retry_days": 28, "sotw_clean_days": 30, "sotw_gap_weeks": 4, **g}


def jl(v) -> list:
    try:
        return json.loads(v or "[]")
    except (TypeError, ValueError):
        return []


def _day(ts: float) -> str:
    import datetime as dt
    return dt.datetime.fromtimestamp(ts, dt.timezone.utc).strftime("%Y-%m-%d")


def full_weeks_since(since: float, now: float) -> list[str]:
    """Whole weeks that ended before now and started after `since` (oldest last)."""
    out = []
    for wk in crew.prev_weeks(crew.this_week(now), 52):
        if crew.week_bounds(wk)[0] < since - 6 * 86400:
            break
        out.append(wk)
    return out


def team_miles(team: str, week: str, seats: dict) -> dict[int, int]:
    a, b = crew.week_bounds(week)
    return {s.user_id: crew.miles(s.user_id, a, b) for s in seats.values()
            if s.status == "active" and s.team == team and s.rank in crew.CREW_RANKS + ("supervisor",)}


def top_half(uid: int, scores: dict[int, int]) -> bool:
    if scores.get(uid, 0) <= 0:
        return False
    ranked = sorted(scores, key=lambda u: -scores[u])
    return ranked.index(uid) < math.ceil(len(ranked) / 2)


def ready(uid: int, seats: dict, now: float) -> tuple[str | None, str]:
    """(next rank, why in plain words) when the rule is met, else (None, what's missing)."""
    st = settings()
    s = seats.get(uid)
    if not s or s.status != "active" or s.rank not in NEXT or not s.team:
        return None, "No promotion by rule from this seat."
    if crew.on_leave_now(uid, _day(now)):
        return None, "On leave: waits until they're back."
    if s.rank == "trainee":
        t = training.get(uid)
        if not t or t["state"] != "done":
            return None, "Training isn't finished."
        green = [w for w in full_weeks_since(s.since, now) if crew.week_status(uid, w) == "green"]
        if len(green) < st["trainee_green"]:
            return None, f"{len(green)} of {st['trainee_green']} green weeks."
        return "junior", (f"They finished training and had **{len(green)}** green weeks "
                          "(weeks where they reached every weekly goal).")
    weeks = crew.prev_weeks(crew.this_week(now), st["senior_window"])
    green = [w for w in weeks if crew.week_bounds(w)[1] > s.since and crew.week_status(uid, w) == "green"]
    from . import teamset
    need = min(st["senior_window"], int((teamset.get(s.team, "promo") or {}).get("senior_green", st["senior_green"])))
    if len(green) < need:
        return None, f"{len(green)} of {need} green weeks in the last {st['senior_window']}."
    tops = [w for w in green if top_half(uid, team_miles(s.team, w, seats))]
    if len(tops) < st["senior_top_weeks"]:
        return None, f"Top half of the team's Miles in {len(tops)} of {st['senior_top_weeks']} weeks."
    if crew.warned_since(uid, now - st["senior_clean_days"] * 86400):
        return None, f"A Warning in the last {st['senior_clean_days']} days."
    return "senior", (f"They had **{len(green)}** green weeks in the last **{st['senior_window']}** weeks. "
                      f"In **{len(tops)}** of those weeks they were in the top half of the team's Miles. "
                      f"No Warning in the last **{st['senior_clean_days']}** days.")


def open_promo(uid: int, to_rank: str):
    tables()
    return db.one("SELECT * FROM hq_promos WHERE user_id=? AND to_rank=? AND state IN ('ready','recommended') "
                  "ORDER BY id DESC LIMIT 1", uid, to_rank)


def get_promo(pid: int):
    tables()
    return db.one("SELECT * FROM hq_promos WHERE id=?", pid)


def to_offer(seats: dict, now: float) -> list[tuple[int, str, str]]:
    """(uid, to_rank, why) for everyone newly ready: no open card, no 'Not yet' in the last 4 weeks."""
    tables()
    out = []
    retry = settings()["retry_days"] * 86400
    for uid, s in seats.items():
        if s.status != "active" or s.rank not in NEXT:
            continue
        to, why = ready(uid, seats, now)
        if not to or open_promo(uid, to):
            continue
        last = db.one("SELECT decided FROM hq_promos WHERE user_id=? AND to_rank=? AND state='declined' "
                      "ORDER BY id DESC LIMIT 1", uid, to)
        if last and last["decided"] and last["decided"] > now - retry:
            continue
        out.append((uid, to, why))
    return out


def add_promo(uid: int, team: str, to_rank: str, why: str) -> int:
    tables()
    return db.run("INSERT INTO hq_promos(user_id, team, to_rank, why, created) VALUES(?,?,?,?,?)",
                  uid, team, to_rank, why, db.now())


def set_promo(pid: int, **cols) -> None:
    keys = ", ".join(f"{k}=?" for k in cols)
    db.run(f"UPDATE hq_promos SET {keys} WHERE id=?", *cols.values(), pid)


def promo_block(r, actor: int, seats: dict, is_boss: bool, act: str) -> str | None:
    """Who may press what on a Ready card. act: promote / recommend / approve / no."""
    if r is None or r["state"] not in ("ready", "recommended"):
        return "This card is already decided."
    s = seats.get(r["user_id"])
    if not s or s.status != "active" or NEXT.get(s.rank) != r["to_rank"]:
        return "Their seat changed, so this card is out of date."
    me = seats.get(actor)
    is_sup = bool(me and me.status == "active" and s.manager_id == actor and me.rank == "supervisor")
    is_head = bool(me and me.status == "active" and ((me.rank == "head" and me.team == s.team) or me.rank == "ops"))
    if actor == r["user_id"]:
        return "Nobody decides their own promotion."
    if act == "no":
        return None if (is_sup or is_head or is_boss) else "Only their Supervisor or Head can answer this."
    if r["to_rank"] == "junior":
        return None if (is_sup or is_head or is_boss) else "Only their Supervisor or Head can promote them."
    if act == "recommend":
        if r["state"] != "ready":
            return "Already recommended: the Head approves now."
        return None if (is_sup or is_head or is_boss) else "Only their Supervisor recommends."
    if act == "approve":
        return None if (is_head or is_boss) else "The Head of the team approves Junior → Senior."
    return "Unknown button."


def waiting_promos(uid: int, seats: dict, is_boss: bool) -> list:
    """Ready cards this person can answer now (shown on their My Desk)."""
    tables()
    out = []
    for p in db.q("SELECT * FROM hq_promos WHERE state IN ('ready','recommended')"):
        act = "approve" if p["state"] == "recommended" else ("promote" if p["to_rank"] == "junior" else "recommend")
        if promo_block(p, uid, seats, is_boss, act) is None:
            out.append(p)
    return out


# ---------- Staff of the Week ----------
def work_kinds(uid: int, a: float, b: float) -> int:
    """How many different kinds of real work someone did between a and b (Tickets, Bugs, Content...)."""
    from .opsdata import LABELS
    kinds = {r["kind"] for r in db.q("SELECT kind FROM hq_work WHERE user_id=? AND at>=? AND at<?", uid, a, b)}
    try:
        kinds |= {r["kind"] for r in db.q("SELECT kind FROM duty_points WHERE user_id=? AND at>=? AND at<? AND pts>0 "
                                          "AND kind NOT IN ('chat_day','manual')", uid, a, b)}
    except Exception:  # noqa: BLE001
        pass
    return len({LABELS.get(k, k) for k in kinds})


def sotw_rank(week: str, seats: dict, now: float) -> list[tuple[int, float]]:
    """Everyone eligible this week, best first: (uid, score = Miles / the team's median)."""
    st = settings()
    a, b = crew.week_bounds(week)
    teams: dict[str, dict[int, int]] = {}
    for s in seats.values():
        if s.status == "active" and s.team and s.rank in crew.CREW_RANKS + ("supervisor",):
            teams.setdefault(s.team, {})[s.user_id] = crew.miles(s.user_id, a, b)
    gap = st["sotw_gap_weeks"] * 7 * 86400
    rows = []
    for team, sc in teams.items():
        vals = sorted(sc.values())
        mid = vals[len(vals) // 2] if len(vals) % 2 else (vals[len(vals) // 2 - 1] + vals[len(vals) // 2]) / 2
        for uid, m in sc.items():
            if m <= 0 or crew.week_status(uid, week) != "green" or crew.on_leave_now(uid, _day(now)):
                continue
            if work_kinds(uid, a, b) < 2:   # v4: farming one thing (votes, fast replies) never wins it
                continue
            if crew.warned_since(uid, now - st["sotw_clean_days"] * 86400):
                continue
            last = float(db.kv_get(f"sotw_last:{uid}", 0) or 0)
            if last and last > now - gap:
                continue
            picks = int(db.kv_get(f"sotw_count:{uid}", 0) or 0)
            rows.append((uid, round(m / max(mid, 1), 3), picks, seats[uid].since))
    rows.sort(key=lambda x: (-x[1], x[2], x[3], x[0]))
    return [(u, sc) for u, sc, _, _ in rows]


def sotw_get(week: str):
    tables()
    return db.one("SELECT * FROM hq_sotw WHERE week=?", week)


def sotw_pick(week: str, seats: dict, now: float):
    """Sunday: rank the week once and store the pick (None = nobody eligible)."""
    tables()
    r = sotw_get(week)
    if r:
        return r
    ranking = sotw_rank(week, seats, now)
    db.run("INSERT INTO hq_sotw(week, ranking, pick, state, picked_at) VALUES(?,?,?,?,?)", week,
           json.dumps(ranking), ranking[0][0] if ranking else None, "picked" if ranking else "none", now)
    return sotw_get(week)


def sotw_skip(week: str, by: int, reason: str) -> int | None:
    """The Head pressed Skip: the next eligible person (or None). Returns the new pick."""
    r = sotw_get(week)
    if r is None or r["state"] != "picked" or not r["pick"]:
        return None
    skipped = jl(r["skipped"]) + [[r["pick"], by, reason[:200]]]
    gone = {x[0] for x in skipped}
    nxt = next((u for u, _ in jl(r["ranking"]) if u not in gone), None)
    db.run("UPDATE hq_sotw SET skipped=?, pick=?, state=? WHERE week=?", json.dumps(skipped), nxt,
           "picked" if nxt else "none", week)
    crew.log_seat(skipped[-1][0], by, "Staff of the Week skipped", reason[:200])
    return nxt


def sotw_posted(week: str, uid: int, now: float) -> None:
    db.run("UPDATE hq_sotw SET state='posted', posted_at=? WHERE week=?", now, week)
    db.kv_set(f"sotw_count:{uid}", int(db.kv_get(f"sotw_count:{uid}", 0) or 0) + 1)
    db.kv_set(f"sotw_last:{uid}", now)
    crew.log_seat(uid, 0, "Staff of the Week", week)


def sotw_badge(uid: int, now: float) -> bool:
    """The ID card says 'Staff of the Week' for 7 days after the post."""
    last = float(db.kv_get(f"sotw_last:{uid}", 0) or 0)
    return bool(last) and now - last < 7 * 86400
