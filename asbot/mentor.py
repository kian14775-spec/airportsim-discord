"""The Mentor (Staff HQ v4): the bot walks every new seat through what it needs, one screen at a time, in DMs.

One DM message, edited in place (no wall of messages). Flows:
- hire     a first seat: welcome (+ the Head's line) -> how you play -> your clock -> when you're around ->
           the Crew Agreement one promise per screen (each "I agree", logged with the version) -> your job ->
           your week's goals -> (Supervisor+: your powers; Head / Ops: Team Settings) -> your first step -> done
- promo    a new rank or team: what changed -> your job -> your week -> your powers -> Team Settings -> done
- agree    the Crew Agreement changed (config agreement.version went up): the promises again
DMs closed = a private thread in #start-here. Not finished in 24 hours = one reminder. My Desk shows Finish setup.
Pure rules + tables; cogs/mentor.py is the Discord side.
"""
from __future__ import annotations

from . import crew, db, records, staffprofile as sp, teamset

SCHEMA = """
CREATE TABLE IF NOT EXISTS mentor (user_id INTEGER PRIMARY KEY, flow TEXT NOT NULL, step INTEGER NOT NULL DEFAULT 0,
    rank TEXT, team TEXT, started REAL NOT NULL, ch_id INTEGER, msg_id INTEGER, done REAL,
    reminded INTEGER NOT NULL DEFAULT 0, thread INTEGER NOT NULL DEFAULT 0, ag INTEGER NOT NULL DEFAULT 0);
"""
_ready = False

# What each rank is for, in 3-5 short lines (the "your powers" screen). {days} = training length.
POWERS = {
    "trainee": ["Your buddy shows you {shadow} real tasks, then checks {solo} you do alone.",
                "Finish your training checks within {days} days. [[desk]] shows what is left.",
                "Ask anything. Nobody expects you to know it yet."],
    "junior": ["You work on your own now. Nobody has to check your work first.", "Reach your weekly goals. [[desk]] ticks them off as you go.",
               "Need time off? Press **Take leave** on My Desk. Up to 14 days, you approve it yourself."],
    "senior": ["You take the hard cases.", "You're a buddy now: the bot DMs you when a Trainee is yours.",
               "Show them real tasks, check the ones they do alone, press the buttons."],
    "supervisor": ["You run a crew of 3-6. Check in with each of them every week.",
                   "You say yes or no to their leave of 15 to 30 days. You also promote your Trainees to Junior "
                   "when the bot sends you a card.",
                   "You can give a Note or a Warning: `/seat warn`.",
                   "Every Monday the bot posts your crew report in [[leads]]. Press "
                   "**Add a note** and write one line for your Head.",
                   "Made a mistake? `/undo`. Your crew's history: `/records`."],
    "head": ["You run the team: hiring rounds, Junior → Senior, staff files.",
             "You set your team's rules in Team Settings (next screen).",
             "To remove someone, type `/seat remove`. It asks why. If you pick **Fired**, they must wait {fired} days "
             "before they can apply again. The other reasons have no wait.",
             "`/lift` lets someone apply again early. `/records` shows your whole team.",
             "Made a mistake? `/undo` works for 7 days."],
    "ops": ["You run the 3 Heads and cover for Kian when he's away.", "You can open every team's Team Settings.",
            "`/records`, `/undo` and `/lift` work for every team."],
}
FIRST = {
    "trainee": "Your buddy is {buddy}. Say hi to them in your team's channel. Your training is on My Desk in {#duty_board}.",
    "junior": "Open My Desk in {#duty_board}. Do one piece of real work today: that signs you on by itself.",
    "senior": "Open My Desk in {#duty_board}. When a Trainee is yours, the bot DMs you their card.",
    "supervisor": "Open {#%s_leads}. Say hi to your crew, and answer any card waiting there.",
    "head": "Open Team Settings and check your team's numbers. Then {#%s_leads} for the cards only you can answer.",
    "ops": "Open {#management}. Check each team's Team Settings this week.",
}
LEADS = ("supervisor", "head", "ops")


def tables() -> None:
    global _ready
    if not _ready:
        db.conn().executescript(SCHEMA)
        _ready = True


def get(uid: int):
    tables()
    return db.one("SELECT * FROM mentor WHERE user_id=?", uid)


def open_flow(uid: int):
    r = get(uid)
    return r if r and not r["done"] else None


def agreement_version() -> int:
    from . import hqguide
    return int((hqguide.data().get("agreement") or {}).get("version", 1))


def agreement_sections() -> list:
    from . import hqguide
    return list((hqguide.data().get("agreement") or {}).get("sections") or [])


def needs_agreement(uid: int) -> bool:
    return records.signed_version(uid) < agreement_version()


def steps(flow: str, rank: str | None, ag_in: bool) -> list[str]:
    """The screens for this person, in order (ag_in: the agreement screens, fixed when the flow starts)."""
    rank = rank or "junior"
    ag = [f"ag{i}" for i in range(len(agreement_sections()))]
    lead = (["powers"] if rank in LEADS else []) + (["settings"] if rank in ("head", "ops") else [])
    if flow == "agree":
        return ["agree_intro"] + ag + ["done"]
    if flow == "promo":
        return ["promo", "job"] + (["week"] if rank not in ("head", "ops") else []) + \
            (lead if lead else ["powers"]) + ["done"]
    out = ["welcome", "play", "clock", "when"]
    if ag_in:
        out += ag
    out += ["job"] + (["week"] if rank not in ("head", "ops") else []) + (lead or ["powers"]) + ["first", "done"]
    return out


def begin(uid: int, flow: str, rank: str | None, team: str | None) -> None:
    """Start (or restart) a flow. The message is sent by the cog."""
    tables()
    db.run("INSERT OR REPLACE INTO mentor(user_id, flow, step, rank, team, started, ag) VALUES(?,?,0,?,?,?,?)",
           uid, flow, rank, team, db.now(), int(flow == "agree" or needs_agreement(uid)))


def place(uid: int, ch_id: int, msg_id: int, thread: bool = False) -> None:
    db.run("UPDATE mentor SET ch_id=?, msg_id=?, thread=? WHERE user_id=?", ch_id, msg_id, int(thread), uid)


def current(uid: int) -> tuple[str | None, int, int]:
    """(step key, index, total) for an open flow."""
    r = open_flow(uid)
    if r is None:
        return None, 0, 0
    st = steps(r["flow"], r["rank"], bool(r["ag"]))
    i = min(r["step"], len(st) - 1)
    return st[i], i, len(st)


def missing(uid: int, key: str) -> str | None:
    """What must be picked before Next works on this screen."""
    prof = sp.get(uid)
    if key == "play" and not (prof["devices"] and prof["langs"]):
        return "Pick what you play on and your languages first."
    if key == "clock" and not sp.tz_set(uid):
        return "Pick the time your clock shows first."
    if key == "when" and not (prof["days"] and prof["hours"]):
        return "Pick your usual days and hours first."
    return None


def advance(uid: int, from_step: int) -> str | None:
    """Next. None = moved on; else why not. A press on an old screen does nothing (from_step must match)."""
    r = open_flow(uid)
    if r is None:
        return "That setup is finished."
    if r["step"] != from_step:
        return None
    key, i, n = current(uid)
    err = missing(uid, key)
    if err:
        return err
    if key and key.startswith("ag"):
        last = int(key[2:]) == len(agreement_sections()) - 1
        if last:
            sign(uid)
    if i + 1 >= n - 1:
        db.run("UPDATE mentor SET step=?, done=? WHERE user_id=?", n - 1, db.now(), uid)
    else:
        db.run("UPDATE mentor SET step=? WHERE user_id=?", i + 1, uid)
    return None


def back(uid: int, from_step: int) -> None:
    r = open_flow(uid)
    if r and r["step"] == from_step and from_step > 0:
        key = steps(r["flow"], r["rank"], bool(r["ag"]))[from_step - 1]
        if not key.startswith("ag") or needs_agreement(uid):      # never walk back into a signed agreement
            db.run("UPDATE mentor SET step=? WHERE user_id=?", from_step - 1, uid)


def sign(uid: int) -> None:
    """The last promise agreed: logged with the version; channels open (crew.agreed)."""
    if records.signed_version(uid) < agreement_version() or not crew.agreed(uid):
        records.sign(uid, agreement_version())
    crew.set_agreed(uid)


def due_reminders(now: float | None = None) -> list:
    """Open flows older than 24 hours that haven't had their one reminder."""
    tables()
    now = now or db.now()
    return db.q("SELECT * FROM mentor WHERE done IS NULL AND reminded=0 AND started<?", now - 86400)


def mark_reminded(uid: int) -> None:
    db.run("UPDATE mentor SET reminded=1 WHERE user_id=?", uid)


def powers(rank: str, team: str | None) -> list[str]:
    t = teamset.get(team, "training") if team in teamset.TEAMS else teamset.DEFAULT_TRAINING
    from . import hiring      # the wait after Fired is a hiring setting
    fired = hiring.settings()["removed_days"]
    # [[desk]] and [[leads]] become channel links in cogs/mentor.py ({#key} can not sit in a .format text)
    leads = "{#%s_leads}" % team if team in teamset.TEAMS else "{#management}"
    return [x.format(days=t["days"], shadow=t["shadow"], solo=t["solo"], fired=fired)
            .replace("[[desk]]", "My Desk in {#duty_board}").replace("[[leads]]", leads) for x in POWERS.get(rank, [])]


def first_text(rank: str, team: str | None, buddy: int | None) -> str:
    t = FIRST.get(rank, FIRST["junior"])
    if "%s" in t:
        t = t % (team or "qa")
    return t.replace("{buddy}", f"<@{buddy}>" if buddy else "being picked (you'll get a DM)")
