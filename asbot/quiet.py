"""People who miss their week (the rules; cogs/quiet.py does the Discord side). Life goes first, nobody is punished.

    1 missed week          a friendly DM from the bot, with **I'm away**
    2 in a row             somebody of their department asks how they are (a step on that person's My Desk)
    4 of the last 8        the Head is asked: give them time, or ask to end the seat. Ending it takes a second name.
Being away never counts as missed, and a week that started before they joined doesn't either.
Nothing here ever ends a seat by itself.
"""
from __future__ import annotations

from . import crew, db, signoff

ASK_AFTER, END_AFTER, OF_LAST, TIME_WEEKS = 2, 4, 8, 4


def last_week(now: float) -> str:
    return crew.prev_weeks(crew.this_week(now), 1)[0]


def missed(uid: int, now: float) -> tuple[int, int]:
    """(missed weeks in a row up to last week, missed in the last 8)."""
    return crew.missed_weeks(uid, last_week(now), OF_LAST)


def watched(uid: int, now: float) -> bool:
    """Only people with a running seat, who aren't away and aren't leaving. Heads are the business of Kian and Dalz."""
    from . import exits, training
    s = crew.get(uid)
    if s is None or s.status != "active" or s.rank in ("head", "ops"):
        return False
    return not (crew.on_leave_now(uid, crew._day(now)) or exits.pending(uid) or training.running(uid))


def to_write(now: float) -> list[int]:
    """Who gets the friendly DM: exactly one missed week, once."""
    wk = last_week(now)
    return [u for u in crew.all_seats() if watched(u, now) and missed(u, now)[0] == 1 and db.kv_get(f"quiet_dm:{u}") != wk]


def wrote(uid: int, now: float) -> None:
    db.kv_set(f"quiet_dm:{uid}", last_week(now))


def asker(uid: int, seats: dict | None = None) -> int | None:
    """Who asks how they are: a Senior of their department (not always the same one), else the Head, else Kian."""
    seats = crew.all_seats() if seats is None else seats
    s = seats.get(uid)
    if s is None:
        return None
    up = [x.user_id for x in seats.values() if x.status == "active" and x.team == s.team and x.user_id != uid
          and x.rank in ("senior", "supervisor") and x.level > s.level]
    if up:
        return sorted(up)[uid % len(up)]
    head = [u for u in crew.heads_of(s.team, seats) if u != uid]
    return head[0] if head else next(iter(signoff.bosses()), None)


def to_ask(me: int, now: float) -> list[int]:
    """The people this person should ask how they are (2 missed weeks in a row, not asked in this stretch)."""
    seats = crew.all_seats()
    out = []
    for uid in seats:
        if uid == me or not watched(uid, now) or asker(uid, seats) != me:
            continue
        row, _ = missed(uid, now)
        asked = db.kv_get(f"quiet_asked:{uid}")
        if row >= ASK_AFTER and not (asked and asked in crew.prev_weeks(crew.this_week(now), row + 1)):
            out.append(uid)
    return out


def asked(uid: int, by: int, now: float) -> None:
    """Somebody asked how they are: it counts as work, and nobody else has to."""
    db.kv_set(f"quiet_asked:{uid}", last_week(now))
    crew.work(by, "check_in", f"ask:{uid}:{last_week(now)}", now)


def to_end(now: float) -> list[int]:
    """4 missed weeks of the last 8: the Head is asked (not again while they got time)."""
    out = []
    for uid in crew.all_seats():
        if not watched(uid, now) or missed(uid, now)[1] < END_AFTER:
            continue
        if float(db.kv_get(f"quiet_time:{uid}", 0) or 0) > now or signoff.open_for("quiet", f"quiet:{uid}") \
                or signoff.open_for("removal", f"removal:{uid}"):
            continue
        out.append(uid)
    return out


def give_time(uid: int, now: float) -> None:
    db.kv_set(f"quiet_time:{uid}", now + TIME_WEEKS * 7 * 86400)
