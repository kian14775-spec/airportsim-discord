"""Hiring: the rules (cogs/hiring.py does Discord).

1  The Head opens the form: how many people, how many days (My Desk, More, **New people**). #now-hiring shows up in the
   main server with one card per department.
2  Players fill in 2 short pages. The bot checks first: 14 days in the server, an account of 90 days, Roblox linked (once
   everyone can link), no strike in 60 days, one form at a time, 30 days after a no, 6 months after being removed.
3  Two people read every form without the name: Yes, Maybe or No.
4  The form closes. The best ones get the try-out by DM: up to 3 small tasks, in writing.
5  The Head reads the answers: hire, or a kind no. Everyone hears from us within 7 days.
No Head? Then Kian and Dalz do the Head's part. All of it is one person at a time, on My Desk.
Privacy: forms and try-outs are deleted 90 days after the round. 150 forms at most, then it closes early.
"""
from __future__ import annotations

import json
import sqlite3

from . import crew, db

SCHEMA = """
CREATE TABLE IF NOT EXISTS hq_rounds (id INTEGER PRIMARY KEY AUTOINCREMENT, team TEXT NOT NULL, seats INTEGER NOT NULL,
    opened_by INTEGER NOT NULL, opened REAL NOT NULL, closes REAL NOT NULL, state TEXT NOT NULL DEFAULT 'open',
    closed_at REAL, early TEXT, card_ch INTEGER, card_msg INTEGER, post_msg INTEGER);
CREATE TABLE IF NOT EXISTS hq_apps (id INTEGER PRIMARY KEY AUTOINCREMENT, round_id INTEGER NOT NULL, no INTEGER NOT NULL,
    user_id INTEGER NOT NULL, roblox_id INTEGER, answers TEXT NOT NULL, facts TEXT NOT NULL,
    state TEXT NOT NULL DEFAULT 'review', created REAL NOT NULL, decided REAL, by_id INTEGER, note TEXT,
    thread_id INTEGER);
CREATE TABLE IF NOT EXISTS hq_votes (app_id INTEGER NOT NULL, user_id INTEGER NOT NULL, vote TEXT NOT NULL,
    reason TEXT, at REAL NOT NULL, PRIMARY KEY (app_id, user_id));
CREATE TABLE IF NOT EXISTS hq_tryouts (app_id INTEGER PRIMARY KEY, sent REAL NOT NULL, until REAL NOT NULL, answers TEXT,
    at REAL, picture TEXT);
"""
_ready = False
DAY = 86400
LIVE = ("review", "short", "interview")          # still waiting for an answer ("interview" = the try-out is out)
READERS = 2                                       # so many people read each form
VOTES = {"yes": 2, "maybe": 1, "no": 0}          # "know" = stepped aside, not counted
VOTE_NAMES = {"yes": "Yes", "maybe": "Maybe", "no": "No", "know": "I know them"}
STATE_NAMES = {"review": "Being read", "short": "Being read", "interview": "Try-out", "hired": "Hired",
               "declined": "Not this time"}


def tables() -> None:
    global _ready
    if not _ready:
        db.conn().executescript(SCHEMA)
        _ready = True


def settings() -> dict:
    from .core import cfg
    h = (cfg().get("hq") or {}).get("hiring") or {}
    return {"max_days": 14, "max_seats": 10, "min_server_days": 14, "min_account_days": 90, "strike_free_days": 60,
            "cooldown_days": 30, "removed_days": 180, "cap": 150, "decide_days": 7, "escalate_day": 10,
            "keep_days": 90, "short_factor": 2, "read_days": 3, "tryout_days": 3, **h}


def text(team: str) -> dict:
    """The words for a department: job, page 1 (the same for everyone) and its own questions."""
    from .core import cfg
    from . import teamset
    h = (cfg().get("hq") or {}).get("hiring") or {}
    out = {"page1": h.get("page1") or [], **((h.get("teams") or {}).get(team) or {})}
    own = teamset.get(team, "hiring") if team in teamset.TEAMS else None   # the Head's own page-2 questions
    if own and own.get("questions"):
        out["questions"] = own["questions"][:5]
    return out


def name(team: str) -> str:
    return crew.NAMES.get(team, team)


def need_roblox() -> bool:
    """Only once Roblox lets everybody link (config verify.oauth). Before that nobody could apply."""
    from .core import cfg
    return bool((cfg().get("verify") or {}).get("oauth"))


# ---------------------------------------------------------------- rounds
def get_round(rid: int):
    tables()
    return db.one("SELECT * FROM hq_rounds WHERE id=?", rid)


def open_rounds() -> list:
    tables()
    return db.q("SELECT * FROM hq_rounds WHERE state='open' ORDER BY id")


def live_round(team: str):
    """The round of this department that still needs something."""
    tables()
    return db.one("SELECT * FROM hq_rounds WHERE team=? AND state IN ('open','closed') ORDER BY id DESC LIMIT 1", team)


def can_run(actor_id: int, team: str, seats: dict, is_boss: bool) -> bool:
    """Open and close the form, pick who gets the try-out, hire: the department's Head, Kian, Founders."""
    if is_boss:
        return True
    me = seats.get(actor_id)
    return bool(me and me.status == "active" and me.rank == "head" and me.team == team)


def can_review(actor_id: int, team: str, seats: dict, is_boss: bool) -> bool:
    """Read forms: the Seniors of that department, every Head (a second reader), Kian, Founders."""
    if can_run(actor_id, team, seats, is_boss):
        return True
    me = seats.get(actor_id)
    return bool(me and me.status == "active" and (me.rank == "head" or (me.team == team and me.rank == "senior")))


def readers(team: str, seats: dict) -> list[int]:
    """Who the bot asks to read: the Seniors and the Head of the department, and the other Heads. Nobody there: Kian
    and Dalz."""
    from . import signoff
    own = [u for u, s in seats.items() if s.status == "active" and s.team == team and s.rank in ("senior", "head")]
    other = [u for u, s in seats.items() if s.status == "active" and s.team != team and s.rank == "head"]
    out = own + other
    return out if len(out) >= READERS else out + [b for b in signoff.bosses() if b not in out]


def runners(team: str, seats: dict | None = None) -> list[int]:
    """Who decides: the Head of the department, else Kian and Dalz."""
    from . import signoff
    return crew.heads_of(team, seats or crew.all_seats()) or signoff.bosses()


def open_round(team: str, seats_n: int, days: int, by: int, now: float) -> tuple[str | None, int | None]:
    tables()
    s = settings()
    if not 1 <= seats_n <= s["max_seats"]:
        return f"1 to {s['max_seats']} people.", None
    if not 1 <= days <= s["max_days"]:
        return f"1 to {s['max_days']} days.", None
    if live_round(team):
        return f"{name(team)} has a form open already, or people still wait for an answer. Finish that one first.", None
    rid = db.run("INSERT INTO hq_rounds(team, seats, opened_by, opened, closes) VALUES(?,?,?,?,?)",
                 team, seats_n, by, now, now + days * DAY)
    return None, rid


def close_round(rid: int, now: float, early: str | None = None) -> bool:
    """True = it was open and is closed now (only one caller wins)."""
    return db.changes("UPDATE hq_rounds SET state='closed', closed_at=?, early=? WHERE id=? AND state='open'",
                      now, early, rid) > 0


def due_to_close(now: float) -> list:
    tables()
    return db.q("SELECT * FROM hq_rounds WHERE state='open' AND closes<=?", now)


def answer_by(r) -> float:
    """Everyone hears from us before this time."""
    return (r["closed_at"] or r["closes"]) + settings()["decide_days"] * DAY


def set_round(rid: int, **cols) -> None:
    keys = ", ".join(f"{k}=?" for k in cols)
    db.run(f"UPDATE hq_rounds SET {keys} WHERE id=?", *cols.values(), rid)


def maybe_done(rid: int) -> bool:
    """A closed round where everyone has an answer is done."""
    r = get_round(rid)
    if r and r["state"] == "closed" and not count(rid, LIVE):
        set_round(rid, state="done")
        return True
    return False


# ---------------------------------------------------------------- the form
def _last_strike(uid: int, since: float) -> float | None:
    try:
        row = db.one("SELECT MAX(created) t FROM strikes WHERE user_id=? AND removed=0 AND created>=?", uid, since)
    except sqlite3.OperationalError:   # the strikes cog makes that table
        return None
    return row["t"] if row else None


def _strikes(uid: int) -> int:
    try:
        return db.one("SELECT COUNT(*) n FROM strikes WHERE user_id=? AND removed=0", uid)["n"]
    except sqlite3.OperationalError:
        return 0


def _chat_days(uid: int, now: float) -> int | None:
    try:
        since = (now // DAY - 6) * DAY      # today and the 6 days before
        rows = db.q("SELECT created FROM msglog WHERE author_id=? AND created>=?", uid, since)
    except sqlite3.OperationalError:
        return None
    return min(7, len({int(r["created"] // DAY) for r in rows}))


def roblox_of(uid: int) -> int | None:
    row = db.one("SELECT roblox_id FROM links WHERE discord_id=?", uid)
    return row["roblox_id"] if row else None


def when(ts: float) -> str:
    return f"<t:{int(ts)}:D>"


def check(uid: int, rid: int, joined: float | None, created: float, now: float) -> str | None:
    """Why they can't send a form now (with the date they can), or None."""
    tables()
    s = settings()
    r = get_round(rid)
    if not r or r["state"] != "open" or r["closes"] <= now:
        return "This form is closed. Turn on **Hiring alerts** in #rules-and-verify to hear about the next one."
    seat = crew.get(uid)
    if seat and seat.status in ("active", "paused"):
        return "You are staff already. Want to move to another department? Talk to your Head."
    if db.one(f"SELECT 1 FROM hq_apps WHERE user_id=? AND state IN {LIVE}", uid):
        return "We have a form from you already. Press **My form** to see where it is."
    if joined is None or now - joined < s["min_server_days"] * DAY:
        ok = (joined or now) + s["min_server_days"] * DAY
        return f"Be in this server for {s['min_server_days']} days first. You can send it from {when(ok)}."
    if now - created < s["min_account_days"] * DAY:
        return (f"Your Discord account has to be {s['min_account_days']} days old. You can send it from "
                f"{when(created + s['min_account_days'] * DAY)}.")
    rbx = roblox_of(uid)
    if not rbx and need_roblox():
        return "Link your Roblox account first: press **Link Roblox** in #rules-and-verify. Then come back."
    if rbx and db.one(f"SELECT 1 FROM hq_apps WHERE roblox_id=? AND user_id!=? AND state IN {LIVE}", rbx, uid):
        return "This Roblox account sent a form already, from another Discord account."
    last = _last_strike(uid, now - s["strike_free_days"] * DAY)
    if last:
        return (f"You had a warning in the last {s['strike_free_days']} days. You can send it from "
                f"{when(last + s['strike_free_days'] * DAY)}.")
    no = db.one("SELECT MAX(decided) t FROM hq_apps WHERE user_id=? AND state='declined'", uid)
    from . import records
    if no and no["t"] and now - no["t"] < s["cooldown_days"] * DAY and not records.lifted_after(uid, "declined", no["t"]):
        return f"Your last form was a no. You can try again from {when(no['t'] + s['cooldown_days'] * DAY)}."
    rm = records.fired_wait(uid)   # only a "Fired" removal blocks, and a Head or Kian can lift it
    from .exits import SELF_LEFT
    if rm and not any((rm["reason"] or "").startswith(x) for x in SELF_LEFT) and now - rm["at"] < s["removed_days"] * DAY:
        return f"You were removed from staff. You can try again from {when(rm['at'] + s['removed_days'] * DAY)}."
    if count(rid) >= s["cap"]:
        return "This form is full. Turn on **Hiring alerts** to hear about the next one."
    return None


def count(rid: int, states: tuple = ()) -> int:
    tables()
    if states:
        return db.one(f"SELECT COUNT(*) n FROM hq_apps WHERE round_id=? AND state IN ({','.join('?' * len(states))})",
                      rid, *states)["n"]
    return db.one("SELECT COUNT(*) n FROM hq_apps WHERE round_id=?", rid)["n"]


def facts(uid: int, joined: float, created: float, now: float) -> dict:
    """What readers see next to the answers. Nothing that names the person."""
    return {"account_days": int((now - created) // DAY), "server_days": int((now - joined) // DAY),
            "strikes": _strikes(uid), "chat_days": _chat_days(uid, now)}


def add_app(rid: int, uid: int, answers: list[tuple[str, str]], f: dict, now: float) -> int:
    """Save a form. Its number counts up inside the round (Form 1, Form 2...)."""
    with db.conn():
        no = db.one("SELECT COALESCE(MAX(no), 0) + 1 n FROM hq_apps WHERE round_id=?", rid)["n"]
        aid = db.run("INSERT INTO hq_apps(round_id, no, user_id, roblox_id, answers, facts, created) "
                     "VALUES(?,?,?,?,?,?,?)", rid, no, uid, roblox_of(uid), json.dumps(answers), json.dumps(f), now)
    return aid


def get_app(aid: int):
    tables()
    return db.one("SELECT * FROM hq_apps WHERE id=?", aid)


def latest_app(uid: int):
    tables()
    return db.one("SELECT * FROM hq_apps WHERE user_id=? ORDER BY id DESC LIMIT 1", uid)


def answers(a) -> list[tuple[str, str]]:
    return [tuple(x) for x in json.loads(a["answers"])]


def status_text(a, r) -> str:
    """Where is my form? (/application and the button My form)"""
    if a is None or r is None:
        return "You have no form open. When we look for people, #now-hiring shows up in the server."
    head, st = f"**{name(r['team'])}**\n", a["state"]
    if st == "interview":
        t = tryout(a["id"])
        if t and not t["answers"] and t["until"] > db.now():
            return head + f"Your try-out is open until {when(t['until'])}. Up to 3 small tasks, about 15 minutes."
        return head + f"We have your answers. You hear from us before {when(answer_by(r))}."
    if st in LIVE:
        return head + f"We have your form. You hear from us before {when(answer_by(r))}, also when it is a no."
    if st == "hired":
        return head + "You're in. Welcome!"
    again = (a["decided"] or a["created"]) + settings()["cooldown_days"] * DAY
    return head + f"Not this time. You can try again from {when(again)}." + (f"\nA tip from us: {a['note']}" if a["note"] else "")


# ---------------------------------------------------------------- reading
def vote(aid: int, uid: int, v: str, reason: str | None, now: float) -> str | None:
    a = get_app(aid)
    if not a or a["state"] not in LIVE:
        return "This one has an answer already."
    if a["user_id"] == uid:
        return "That is your own form."
    if v not in VOTE_NAMES:
        return "Pick Yes, Maybe, No or I know them."
    if v == "no" and not (reason or "").strip():
        return "A No needs one line: why?"
    db.run("INSERT INTO hq_votes(app_id, user_id, vote, reason, at) VALUES(?,?,?,?,?) ON CONFLICT(app_id, user_id) "
           "DO UPDATE SET vote=excluded.vote, reason=excluded.reason, at=excluded.at",
           aid, uid, v, (reason or "").strip()[:200] or None, now)
    if v != "know":
        crew.work(uid, "hiring_vote", f"hirevote:{aid}:{uid}", now)
    return None


def votes(aid: int) -> list:
    tables()
    return db.q("SELECT * FROM hq_votes WHERE app_id=? ORDER BY at", aid)


def score(aid: int) -> tuple[float | None, int]:
    """(average 0 to 2, how many counted votes). I know them = not counted."""
    vs = [VOTES[v["vote"]] for v in votes(aid) if v["vote"] in VOTES]
    return (sum(vs) / len(vs), len(vs)) if vs else (None, 0)


def unread(rid: int, uid: int) -> list:
    """Forms this person hasn't read and that still need a reader (never their own), the least read first."""
    tables()
    rows = db.q(f"SELECT * FROM hq_apps WHERE round_id=? AND user_id!=? AND state IN {LIVE} AND id NOT IN "
                "(SELECT app_id FROM hq_votes WHERE user_id=?) ORDER BY id", rid, uid, uid)
    left = [(score(a["id"])[1], a["id"], a) for a in rows]
    return [a for n, _, a in sorted(left, key=lambda x: x[:2]) if n < READERS]


def to_read(uid: int) -> tuple[int, int]:
    """(forms this person should read now, the round of the first one)."""
    tables()
    seats = crew.all_seats()
    n, first = 0, 0
    for r in db.q("SELECT * FROM hq_rounds WHERE state IN ('open','closed') ORDER BY id"):
        if uid not in readers(r["team"], seats):
            continue
        k = len([a for a in unread(r["id"], uid) if a["state"] == "review"])
        if k and not first:
            first = r["id"]
        n += k
    return n, first


def ranking(rid: int, states: tuple = ("review", "short")) -> list:
    """The forms, best first: score, then more votes, then who came first."""
    tables()
    apps = [a for a in db.q("SELECT * FROM hq_apps WHERE round_id=?", rid) if a["state"] in states]

    def key(a):
        s, n = score(a["id"])
        return (-(s if s is not None else -1), -n, a["no"])
    return sorted(apps, key=key)


# ---------------------------------------------------------------- the try-out
def tryout(aid: int):
    tables()
    return db.one("SELECT * FROM hq_tryouts WHERE app_id=?", aid)


def tasks_of(team: str) -> list[dict]:
    from . import teamset
    return (teamset.get(team, "tryout") or {}).get("tasks") or []


def room(r) -> int:
    """How many more people can get the try-out: 2 for each open seat."""
    left = r["seats"] - count(r["id"], ("hired",))
    return max(0, left * settings()["short_factor"] - count(r["id"], ("interview",)))


def best(rid: int) -> list:
    """Who gets the try-out when the Head just presses the button: the best forms, never one that only got a No."""
    r = get_round(rid)
    return [a for a in ranking(rid) if (score(a["id"])[0] or 0) >= 1][:room(r)]


def send_tryout(aid: int, now: float) -> bool:
    """True = they get the tasks now (only one press wins)."""
    tables()
    if not db.changes("UPDATE hq_apps SET state='interview' WHERE id=? AND state IN ('review','short')", aid):
        return False
    db.run("INSERT OR REPLACE INTO hq_tryouts(app_id, sent, until) VALUES(?,?,?)", aid, now, now + settings()["tryout_days"] * DAY)
    return True


def more_time(aid: int, now: float, days: int = 2) -> None:
    db.run("UPDATE hq_tryouts SET until=? WHERE app_id=?", now + days * DAY, aid)


def answer_tryout(aid: int, pairs: list[tuple[str, str]], now: float, picture: str | None = None) -> bool:
    a = get_app(aid)
    if not a or a["state"] != "interview":
        return False
    return db.changes("UPDATE hq_tryouts SET answers=?, at=?, picture=? WHERE app_id=? AND answers IS NULL",
                      json.dumps(pairs), now, picture, aid) > 0


def ready(r, now: float) -> bool:
    """Time to pick: everybody is read by two people, or the 3 days for reading are over."""
    if r["state"] != "closed":
        return False
    if now - r["closed_at"] >= settings()["read_days"] * DAY:
        return True
    return not any(score(a["id"])[1] < READERS for a in ranking(r["id"]))


def stage(r, now: float | None = None) -> tuple[str, int]:
    """What the Head has to do for this round: ("pick", forms) ("answers", people) ("rest", people) or ("", 0)."""
    now = now or db.now()
    if r["state"] != "closed" or not ready(r, now):
        return "", 0
    out = [tryout(a["id"]) for a in ranking(r["id"], ("interview",))]
    come = [t for t in out if t and (t["answers"] or t["until"] <= now)]
    if come:
        return "answers", len(come)
    if best(r["id"]):
        return "pick", len(ranking(r["id"]))
    if out:
        return "", 0                                   # they are still writing
    n = len(ranking(r["id"]))
    return ("rest", n) if n else ("", 0)


def next_answer(rid: int, now: float | None = None):
    """The first try-out the Head has to decide on: answered, or the time is over."""
    now = now or db.now()
    rows = [(tryout(a["id"]), a) for a in ranking(rid, ("interview",))]
    rows = [(t["at"] or t["until"], a) for t, a in rows if t and (t["answers"] or t["until"] <= now)]
    return min(rows, key=lambda x: x[0])[1] if rows else None


def to_decide(uid: int, now: float | None = None) -> tuple[int, int, str]:
    """(how many, the round, what) for the person who decides. what = pick / answers / rest."""
    tables()
    seats = crew.all_seats()
    for r in db.q("SELECT * FROM hq_rounds WHERE state='closed' ORDER BY id"):
        if uid in runners(r["team"], seats):
            what, n = stage(r, now)
            if what:
                return n, r["id"], what
    return 0, 0, ""


def can_hire(aid: int, is_boss: bool) -> str | None:
    a = get_app(aid)
    r = get_round(a["round_id"]) if a else None
    if not a or not r:
        return "That form is gone."
    if a["state"] != "interview":
        return "They need the try-out first." if a["state"] in LIVE else "This one has an answer already."
    if not is_boss and count(r["id"], ("hired",)) >= r["seats"]:
        return f"All {r['seats']} seats are taken. Kian or Dalz can give one more."
    return None


def decide(aid: int, state: str, by: int, note: str | None, now: float) -> bool:
    """hired / declined. Only one press wins."""
    return db.changes(f"UPDATE hq_apps SET state=?, by_id=?, note=?, decided=? WHERE id=? AND state IN {LIVE}",
                      state, by, (note or "").strip()[:200] or None, now, aid) > 0


def the_rest(rid: int) -> list:
    """Nobody picked them: they get the kind no."""
    return ranking(rid)


# ---------------------------------------------------------------- nobody is left waiting
def reminders(now: float) -> list[tuple[object, int, bool]]:
    """(round, people still waiting, Kian too?) for closed rounds."""
    tables()
    out = []
    s = settings()
    for r in db.q("SELECT * FROM hq_rounds WHERE state='closed'"):
        waiting = count(r["id"], LIVE)
        if waiting and now - r["closed_at"] >= DAY:
            out.append((r, waiting, now - r["closed_at"] >= s["escalate_day"] * DAY))
    return out


def purge(now: float) -> list[str]:
    """Forms go 90 days after their round closed (votes and try-outs too). Returns the picture files to delete."""
    tables()
    pics = []
    for r in db.q("SELECT id FROM hq_rounds WHERE state IN ('closed','done') AND closed_at<?", now - settings()["keep_days"] * DAY):
        for a in db.q("SELECT id FROM hq_apps WHERE round_id=?", r["id"]):
            t = tryout(a["id"])
            if t and t["picture"]:
                pics.append(t["picture"])
            db.run("DELETE FROM hq_votes WHERE app_id=?", a["id"])
            db.run("DELETE FROM hq_tryouts WHERE app_id=?", a["id"])
        db.run("DELETE FROM hq_apps WHERE round_id=?", r["id"])
        set_round(r["id"], state="purged")
    return pics


