"""Hiring rounds (Staff HQ, step 6d): the rules. cogs/hiring.py does Discord.

Open: /hiring open in Staff HQ (the team's Head, the Ops Manager, Kian or a Founder): team, seats, 1-14 days.
    #now-hiring appears at the top of AIRPORT SIMULATOR in the main server with one card per round (Apply,
    Is this for me?, My application). Hiring alerts are pinged once. Every round closed = the channel goes away.
Apply: an instant check (14 days in the server, Discord account 90+ days, Roblox linked, no strike in 60 days, one
    application at a time, 30 days after a "not this time", 6 months after being removed from staff), then 2 short
    pages. Receipt by DM; /application shows the status anywhere.
Review: ONE card per round in the team's -leads channel. "Review next" shows one application at a time, blind
    ("Applicant #12": answers + facts, no name): Yes / Maybe / No (one-line reason) / I know them (step aside).
After the close: "Ranking" (Head, Ops, Kian) lists them by votes. Shortlist (max 2 x seats) shows the name;
    Interview opens a private thread under #support with 3 questions; Hire = a Trainee seat + a one-use Staff HQ
    invite; Not this time = a kind DM + the date they can apply again. "Answer the rest" tells everyone who wasn't
    shortlisted. Nobody is ghosted: a daily DM to the Head while answers are missing, from day 10 Kian too.
Privacy: applications are deleted 90 days after the round closed. Max 150 per round (it closes early and says so).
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
"""
_ready = False
DAY = 86400
LIVE = ("review", "short", "interview")          # still waiting for an answer
VOTES = {"yes": 2, "maybe": 1, "no": 0}          # "know" = stepped aside, not counted
VOTE_NAMES = {"yes": "Yes", "maybe": "Maybe", "no": "No", "know": "I know them"}
STATE_NAMES = {"review": "Being reviewed", "short": "Shortlisted", "interview": "Interview",
               "hired": "Hired", "declined": "Not this time"}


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
            "keep_days": 90, "short_factor": 2, **h}


def text(team: str) -> dict:
    """Job card, questions and interview questions for a team (config hq.hiring.teams)."""
    from .core import cfg
    from . import teamset
    h = (cfg().get("hq") or {}).get("hiring") or {}
    out = {"page1": h.get("page1") or [], **((h.get("teams") or {}).get(team) or {})}
    own = teamset.get(team, "hiring") if team in teamset.TEAMS else None   # v4: the Head's own page-2 questions
    if own and own.get("questions"):
        out["questions"] = own["questions"][:5]
    return out


# ---------- rounds ----------
def get_round(rid: int):
    tables()
    return db.one("SELECT * FROM hq_rounds WHERE id=?", rid)


def open_rounds() -> list:
    tables()
    return db.q("SELECT * FROM hq_rounds WHERE state='open' ORDER BY id")


def can_run(actor_id: int, team: str, seats: dict, is_boss: bool) -> bool:
    """Open a round, close it, see the ranking, shortlist, hire: the team's Head, the Ops Manager, Kian, Founders."""
    if is_boss:
        return True
    me = seats.get(actor_id)
    return bool(me and me.status == "active" and (me.rank == "ops" or (me.rank == "head" and me.team == team)))


def can_review(actor_id: int, team: str, seats: dict, is_boss: bool) -> bool:
    """Vote: that team's Supervisors + Head, the Ops Manager, Kian, Founders."""
    if can_run(actor_id, team, seats, is_boss):
        return True
    me = seats.get(actor_id)
    return bool(me and me.status == "active" and me.team == team and me.rank == "supervisor")


def open_round(team: str, seats_n: int, days: int, by: int, now: float) -> tuple[str | None, int | None]:
    tables()
    s = settings()
    if not 1 <= seats_n <= s["max_seats"]:
        return f"Seats: 1 to {s['max_seats']}.", None
    if not 1 <= days <= s["max_days"]:
        return f"A round is open for 1 to {s['max_days']} days.", None
    if db.one("SELECT 1 FROM hq_rounds WHERE team=? AND state='open'", team):
        return ("This team already has a hiring round open. Close it first: press **Close now** on its card in "
                "your team's supervisors channel."), None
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
    """Every applicant hears back by this time."""
    return (r["closed_at"] or r["closes"]) + settings()["decide_days"] * DAY


def set_round(rid: int, **cols) -> None:
    keys = ", ".join(f"{k}=?" for k in cols)
    db.run(f"UPDATE hq_rounds SET {keys} WHERE id=?", *cols.values(), rid)


def cards_of(team: str, but: int) -> list:
    """Older rounds of this team whose card is still up (a new round replaces them)."""
    tables()
    return db.q("SELECT * FROM hq_rounds WHERE team=? AND id!=? AND card_msg IS NOT NULL AND state='done'", team, but)


def maybe_done(rid: int) -> bool:
    """A closed round with every applicant answered is done."""
    r = get_round(rid)
    if r and r["state"] == "closed" and not db.one(
            f"SELECT 1 FROM hq_apps WHERE round_id=? AND state IN {LIVE}", rid):
        set_round(rid, state="done")
        return True
    return False


# ---------- applying ----------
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
        since = (now // DAY - 6) * DAY      # today + the 6 days before: 7 calendar days (7 x 24 h touches 8: "8 of 7")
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
    """Why they can't apply to this round (with the date they can), or None."""
    tables()
    s = settings()
    r = get_round(rid)
    if not r or r["state"] != "open" or r["closes"] <= now:
        return "This round is closed. Turn on **Hiring alerts** in #rules-and-verify to hear about the next one."
    seat = crew.get(uid)
    if seat and seat.status == "active":
        return "You're already staff. Want to move to another team? Talk to your Head."
    if db.one(f"SELECT 1 FROM hq_apps WHERE user_id=? AND state IN {LIVE}", uid):
        return "You already have an application waiting. One at a time: **My application** shows where it is."
    if joined is None or now - joined < s["min_server_days"] * DAY:
        ok = (joined or now) + s["min_server_days"] * DAY
        return f"You need {s['min_server_days']} days in this server first. You can apply from {when(ok)}."
    if now - created < s["min_account_days"] * DAY:
        return (f"Your Discord account needs to be {s['min_account_days']} days old. You can apply from "
                f"{when(created + s['min_account_days'] * DAY)}.")
    rbx = roblox_of(uid)
    if not rbx:
        return "Link your Roblox account first: press **Verify** in #rules-and-verify, then come back."
    if db.one(f"SELECT 1 FROM hq_apps WHERE roblox_id=? AND user_id!=? AND state IN {LIVE}", rbx, uid):
        return "That Roblox account is already in a hiring round on another Discord account."
    last = _last_strike(uid, now - s["strike_free_days"] * DAY)
    if last:
        return (f"You had a strike in the last {s['strike_free_days']} days. You can apply from "
                f"{when(last + s['strike_free_days'] * DAY)}.")
    no = db.one("SELECT MAX(decided) t FROM hq_apps WHERE user_id=? AND state='declined'", uid)
    from . import records
    if no and no["t"] and now - no["t"] < s["cooldown_days"] * DAY and \
            not records.lifted_after(uid, "declined", no["t"]):
        return f"Your last application was a no. You can apply again from {when(no['t'] + s['cooldown_days'] * DAY)}."
    rm = records.fired_wait(uid)   # v4: only a "Fired" removal blocks, and a Head / Kian can lift it
    from .exits import SELF_LEFT
    if rm and not any((rm["reason"] or "").startswith(x) for x in SELF_LEFT) and \
            now - rm["at"] < s["removed_days"] * DAY:
        return f"You were removed from staff. You can apply again from {when(rm['at'] + s['removed_days'] * DAY)}."
    if count(rid) >= s["cap"]:
        return "This round is full. Turn on **Hiring alerts** to hear about the next one."
    return None


def count(rid: int, states: tuple = ()) -> int:
    tables()
    if states:
        return db.one(f"SELECT COUNT(*) n FROM hq_apps WHERE round_id=? AND state IN ({','.join('?' * len(states))})",
                      rid, *states)["n"]
    return db.one("SELECT COUNT(*) n FROM hq_apps WHERE round_id=?", rid)["n"]


def facts(uid: int, joined: float, created: float, now: float) -> dict:
    """What reviewers see next to the answers. Nothing that names the person."""
    return {"account_days": int((now - created) // DAY), "server_days": int((now - joined) // DAY),
            "strikes": _strikes(uid), "chat_days": _chat_days(uid, now)}


def facts_text(f: dict) -> str:
    bits = [f"Discord account {f['account_days']} days", f"in the server {f['server_days']} days",
            f"strikes {f['strikes']}"]
    if f.get("chat_days") is not None:
        bits.append(f"chatted {f['chat_days']} of the last 7 days")
    return " · ".join(bits) + " · Roblox linked ✓"


def add_app(rid: int, uid: int, answers: list[tuple[str, str]], f: dict, now: float) -> int:
    """Save an application. Its number counts up inside the round (Applicant #1, #2...)."""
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
    """What the applicant sees (/application, My application)."""
    if a is None:
        return "You have no application. When a team is hiring, #now-hiring shows up in the main server."
    team = r["team"] if r else "?"
    st = a["state"]
    if st == "review":
        if r and r["state"] == "open":
            return (f"**{team.upper()}**: received, being reviewed. The round closes {when(r['closes'])}; "
                    f"you'll hear back by {when(answer_by(r))}.")
        return f"**{team.upper()}**: the round closed, the team is deciding. You'll hear back by {when(answer_by(r))}."
    if st == "short":
        return f"**{team.upper()}**: you're on the shortlist! You may get a few short questions from the bot by DM. " \
               f"Answer by {when(answer_by(r))}."
    if st == "interview":
        return (f"**{team.upper()}**: your interview is open. The bot sent you the questions by DM. "
                "Press **Answer the questions** there.")
    if st == "hired":
        return f"**{team.upper()}**: hired! Check your DMs for the Staff HQ invite."
    again = (a["decided"] or a["created"]) + settings()["cooldown_days"] * DAY
    return f"**{team.upper()}**: not this time. You can apply again from {when(again)}." + \
        (f"\nFeedback: {a['note']}" if a["note"] else "")


# ---------- reviewing ----------
def vote(aid: int, uid: int, v: str, reason: str | None, now: float) -> str | None:
    a = get_app(aid)
    if not a or a["state"] not in LIVE:
        return "This application is already answered."
    if a["user_id"] == uid:
        return "You can't vote on your own application."
    if v not in VOTE_NAMES:
        return "Pick Yes, Maybe, No or I know them."
    if v == "no" and not (reason or "").strip():
        return "A No needs one line: why?"
    db.run("INSERT INTO hq_votes(app_id, user_id, vote, reason, at) VALUES(?,?,?,?,?) ON CONFLICT(app_id, user_id) "
           "DO UPDATE SET vote=excluded.vote, reason=excluded.reason, at=excluded.at",
           aid, uid, v, (reason or "").strip()[:200] or None, now)
    crew.work(uid, "hiring_vote", f"hirevote:{aid}:{uid}", now)
    return None


def votes(aid: int) -> list:
    tables()
    return db.q("SELECT * FROM hq_votes WHERE app_id=? ORDER BY at", aid)


def score(aid: int) -> tuple[float | None, int]:
    """(average 0-2, how many counted votes). I know them = not counted."""
    vs = [VOTES[v["vote"]] for v in votes(aid) if v["vote"] in VOTES]
    return (sum(vs) / len(vs), len(vs)) if vs else (None, 0)


def tally(aid: int) -> str:
    vs = votes(aid)
    if not vs:
        return "No votes yet."
    n = {k: sum(1 for v in vs if v["vote"] == k) for k in VOTE_NAMES}
    return "\n".join(f"{VOTE_NAMES[k]}: **{n[k]}**" for k in VOTE_NAMES if n[k])


def next_to_review(rid: int, uid: int):
    """The oldest application this reviewer hasn't voted on (never their own)."""
    tables()
    return db.one(f"SELECT * FROM hq_apps WHERE round_id=? AND user_id!=? AND state IN {LIVE} AND id NOT IN "
                  "(SELECT app_id FROM hq_votes WHERE user_id=?) ORDER BY id LIMIT 1", rid, uid, uid)


def left_to_review(rid: int, uid: int) -> int:
    tables()
    return db.one(f"SELECT COUNT(*) n FROM hq_apps WHERE round_id=? AND user_id!=? AND state IN {LIVE} AND id NOT IN "
                  "(SELECT app_id FROM hq_votes WHERE user_id=?)", rid, uid, uid)["n"]


def ranking(rid: int) -> list:
    """Every application, best first: score, then more votes, then who applied first."""
    tables()
    apps = db.q("SELECT * FROM hq_apps WHERE round_id=?", rid)

    def key(a):
        s, n = score(a["id"])
        return (-(s if s is not None else -1), -n, a["no"])
    return sorted(apps, key=key)


# ---------- deciding ----------
def shortlist(aid: int, on: bool) -> str | None:
    a = get_app(aid)
    r = get_round(a["round_id"]) if a else None
    if not a or not r:
        return "Not found."
    if r["state"] == "open":
        return "The shortlist opens when the round closes (the review is blind until then)."
    if on:
        cap = r["seats"] * settings()["short_factor"]
        if count(r["id"], ("short", "interview", "hired")) >= cap:
            return f"The shortlist is full ({cap} = 2 × seats). Take someone off first."
        if not db.changes("UPDATE hq_apps SET state='short' WHERE id=? AND state='review'", aid):
            return "Already on the shortlist or answered."
        return None
    if not db.changes("UPDATE hq_apps SET state='review' WHERE id=? AND state='short'", aid):
        return "Only a shortlisted application (no interview yet) can come off the list."
    return None


def to_interview(aid: int, thread_id: int) -> bool:
    return db.changes("UPDATE hq_apps SET state='interview', thread_id=? WHERE id=? AND state='short'",
                      thread_id, aid) > 0


def can_hire(aid: int, is_boss: bool) -> str | None:
    a = get_app(aid)
    r = get_round(a["round_id"]) if a else None
    if not a or not r:
        return "Not found."
    if a["state"] not in ("short", "interview"):
        return "Shortlist them first (that shows their name)." if a["state"] == "review" else \
            "This application is already answered."
    if not is_boss and count(r["id"], ("hired",)) >= r["seats"]:
        return f"All {r['seats']} seats are filled. More seats? Kian can hire past the number or open a new round."
    return None


def decide(aid: int, state: str, by: int, note: str | None, now: float) -> bool:
    """hired / declined. Only one press wins."""
    return db.changes(f"UPDATE hq_apps SET state=?, by_id=?, note=?, decided=? WHERE id=? AND state IN {LIVE}",
                      state, by, (note or "").strip()[:200] or None, now, aid) > 0


def the_rest(rid: int) -> list:
    """Not shortlisted after the close: they get the kind no."""
    tables()
    return db.q("SELECT * FROM hq_apps WHERE round_id=? AND state='review'", rid)


# ---------- nobody is ghosted ----------
def reminders(now: float) -> list[tuple[object, int, bool]]:
    """(round, applicants still waiting, Kian too?) for closed rounds with people waiting for an answer."""
    tables()
    out = []
    s = settings()
    for r in db.q("SELECT * FROM hq_rounds WHERE state='closed'"):
        waiting = count(r["id"], LIVE)
        if waiting and now - r["closed_at"] >= DAY:
            out.append((r, waiting, now - r["closed_at"] >= s["escalate_day"] * DAY))
    return out


def purge(now: float) -> int:
    """Applications go 90 days after their round closed (votes too). The round row stays."""
    tables()
    old = [r["id"] for r in db.q("SELECT id FROM hq_rounds WHERE state IN ('closed','done') AND closed_at<?",
                                  now - settings()["keep_days"] * DAY)]
    n = 0
    for rid in old:
        ids = [a["id"] for a in db.q("SELECT id FROM hq_apps WHERE round_id=?", rid)]
        for aid in ids:
            db.run("DELETE FROM hq_votes WHERE app_id=?", aid)
        n += db.changes("DELETE FROM hq_apps WHERE round_id=?", rid)
        set_round(rid, state="purged")
    return n


def digest(now: float) -> str | None:
    """One line for Kian's Your day DM: open rounds, hires in the last day, late answers."""
    tables()
    bits = []
    for r in open_rounds():
        bits.append(f"{r['team'].upper()} open ({count(r['id'])} applied)")
    hired = db.one("SELECT COUNT(*) n FROM hq_apps WHERE state='hired' AND decided>=?", now - DAY)["n"]
    if hired:
        bits.append(f"{hired} hired since yesterday")
    late = [r for r, _, kian in reminders(now) if kian]
    if late:
        bits.append(f"{len(late)} round(s) past day {settings()['escalate_day']} with people waiting")
    return "\n".join(bits) or None
