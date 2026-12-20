"""Two names (the rules + one table; cogs/signoff.py does the Discord side).

One person does the work, a second person signs it. Never the same person. Everything that needs a second yes goes
through this one list: a tested fix, a long time-out, a ban, a Trainee's first tasks, a promotion, a warning.

Who is asked, one step at a time (a step with nobody in it, or only people who are away, is skipped at once):
    buddy  -> the Trainee's buddy
    senior -> the Seniors of that department
    head   -> the Head of that department (away: another Head; no Head yet: Kian and Dalz)
    boss   -> Kian and Dalz, the first one signs
Nobody signed? After 24 hours the Head is asked too, after 72 hours Kian and Dalz too. Nobody loses it, and nothing ever
passes by itself.
(A Trainee's answer to a player moves faster: 2 hours, 6 hours, 24 hours. Somebody is waiting for it.)
Sent back twice? The people who sent it back can't decide the third time.
A Senior who signs too many wrong ones (more than 1 in 10) gives the pen to the Head for 2 weeks.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass

from . import crew, db

STEPS = ("buddy", "senior", "head", "boss")
WRONG_OF, WRONG_MIN, WRONG_SHARE, PEN_DAYS = 30, 10, 0.10, 14
NEVER = 10 ** 6
BODY = 2800                 # what fits on one card: the signer sees every word that goes out


@dataclass(frozen=True)
class Kind:
    """One sort of thing that needs a second name. `what` = the words on the card."""
    what: str
    first: str = "senior"          # who is asked first (STEPS)
    look: str = ""                 # one line for the signer: what to look at
    yes: str = "Sign"
    no: str = "Send back"
    player: bool = False           # somebody outside staff waits for it: on top of the list
    ask_why: bool = True           # sending it back needs one line
    up: tuple = (0, 24, 72)        # after how many hours a Senior, the Head, Kian and Dalz are asked too
    tell: bool = False             # the maker gets a DM when it is signed (they have to do something next)
    ask: str = "What should they change?"                       # the question when it goes back
    hint: str = "One kind, clear line. They read it."


KINDS: dict[str, Kind] = {
    # Quality Assurance
    "fix": Kind("A tested fix", look="Is it clear what they did and what they saw? Not sure? Try it yourself."),
    "bug_real": Kind("Is this bug real?", look="Is it clear what they did? Not sure? Try it yourself.", yes="It's real"),
    # Player Support
    "reply": Kind("A Trainee's answer to a player", "buddy", "Is it kind, clear and true?", "Ok, send it", "Not yet",
                  player=True, up=(2, 6, 24)),
    "timeout": Kind("A long time-out", look="Is there proof? Is it fair?", player=True, tell=True),
    "ban": Kind("A ban", "head", "Is there proof? Is it bad enough? A ban is for ever.", player=True, tell=True),
    "answer": Kind("A Help Center answer", look="Is it right, short and easy to read?"),
    "purchase": Kind("Only you can fix this one", "boss", "Fix it, then press **Fixed**. They tell the player.", "Fixed",
                     "Ask for more", player=True),
    "unban": Kind("A player wants to come back", "boss", "Read what they did and what they say now.", "Unban",
                  "Not now", player=True),
    "by_hand": Kind("Let them back in by hand", "boss", "Unban them in Roblox, then press **Done**. The bot tells the player.",
                    "Done", "", player=True, ask_why=False),
    "trouble": Kind("Is something broken?", "senior", "Try it in the game, or ask a tester.", "It's real", "False alarm",
                    player=True, ask_why=False, up=(0, 2, 8)),
    "trouble_over": Kind("Is it fixed now?", "senior", "Try it in the game.", "It's fixed", "Not yet", ask_why=False),
    # Media & Communications
    "news": Kind("Patch notes", look="Only things that are signed as fixed. Clear for a new player?"),
    "post": Kind("A post, clip or picture", look="Only things players already have. No dates."),
    "partner": Kind("A creator or partner", "head", "Real comments? Safe for young players?", tell=True),
    "ping": Kind("An announcement", "head", "Is it clear, true and worth it?", tell=True),
    "event": Kind("An event", look="Is the time good? Is it clear what happens? Can everybody join?"),
    # a Trainee's first tasks and their training
    "task": Kind("A Trainee's task", "buddy", "Read it. Say what was good first, then one thing to do better.", "Good"),
    "watch": Kind("They watched a task", "buddy", "Did they really watch one?", "Yes", "Not yet",
                  ask_why=False),
    "step": Kind("A training step", "buddy", "Did they really do this one?", "Yes", "Not yet"),
    "ready": Kind("Is your Trainee ready?", "buddy", "Can they do the job alone now?", "Ready", "Needs more time",
                  ask_why=False),
    # the next update (asbot/nextupdate.py): a department says if its part is ready
    "update": Kind("Is your part ready?", "head", "It never stops an update. It shows who is ready.", no="Not yet",
                   up=(0, 72, 240), ask="What is missing?", hint="One line. It shows on the card, and later it is a task."),
    # people
    "access": Kind("The test game", "boss", "Do it in the Roblox group, then press **Done**.", "Done", "", ask_why=False),
    "step_two": Kind("A Trainee is ready", "head", "Their list is done and their buddy says ready."),
    "new_senior": Kind("Someone wants to be Senior", "boss", "Kind, careful and fair? Then yes.", no="Not yet"),
    "new_head": Kind("A new Head", "boss", "Two names here too: one of you picks, the other signs."),
    "warning": Kind("A warning", "head", "Did they write their side? Is there proof? Is it fair?", tell=True),
    "removal": Kind("Someone has to leave", "boss", "Read both sides first.", "Yes, end their seat", "No, they stay",
                    tell=True),
    "paused": Kind("Someone is paused", "boss", "Read their side. They can't see any staff channel right now.",
                   "End their seat", "Let them back", tell=True, ask="Why can they come back?"),
    "rejoin": Kind("Someone wants to come back", "head", "They know the job already.", "Welcome back", "Not this time"),
    "away": Kind("A long time away", "head", "Life goes first. Say yes when you can.", "Yes", "No"),
    "quiet": Kind("Someone missed 4 weeks", "head", "Write to them first. Ending a seat needs a second name.",
                  "Ask to end the seat", "Give them time", ask_why=False),
    "look": Kind("A finished task of last week", "head", "One quick look. Was it done well?", "Fine", "Not good",
                 up=(0, 24, NEVER)),
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS signoffs (id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, ref TEXT NOT NULL,
    team TEXT, maker INTEGER NOT NULL, about INTEGER, buddy INTEGER, title TEXT NOT NULL, body TEXT NOT NULL DEFAULT '',
    link TEXT, data TEXT NOT NULL DEFAULT '{}', start TEXT NOT NULL, level TEXT NOT NULL, level_at REAL NOT NULL,
    made_at REAL NOT NULL,
    state TEXT NOT NULL DEFAULT 'waits', signer INTEGER, done_at REAL, reason TEXT, skip TEXT NOT NULL DEFAULT '[]',
    told TEXT NOT NULL DEFAULT '{}', wrong INTEGER NOT NULL DEFAULT 0, seen INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS signoffs_state ON signoffs(state, kind);
CREATE INDEX IF NOT EXISTS signoffs_ref ON signoffs(kind, ref);
"""
_ready = False


def tables() -> None:
    global _ready
    if not _ready:
        crew.tables()
        db.conn().executescript(SCHEMA)
        _ready = True


def jl(text, empty):
    try:
        return json.loads(text) if text else empty
    except (TypeError, ValueError):
        return empty


def bosses() -> list[int]:
    """Kian and Dalz. Together they are one step: the first one signs."""
    from .core import cfg
    hq = cfg().get("hq") or {}
    return list(dict.fromkeys(list(hq.get("director") or []) + list(hq.get("signers") or [])))


# ---------------------------------------------------------------- reading
def get(sid: int):
    tables()
    return db.one("SELECT * FROM signoffs WHERE id=?", sid)


def data(r) -> dict:
    return jl(r["data"], {})


def set_data(sid: int, **changes) -> None:
    r = get(sid)
    if r:
        db.run("UPDATE signoffs SET data=? WHERE id=?", json.dumps({**data(r), **changes}), sid)


def open_for(kind: str, ref: str):
    tables()
    return db.one("SELECT * FROM signoffs WHERE kind=? AND ref=? AND state='waits' ORDER BY id DESC LIMIT 1", kind, ref)


def last(kind: str, ref: str):
    tables()
    return db.one("SELECT * FROM signoffs WHERE kind=? AND ref=? ORDER BY id DESC LIMIT 1", kind, ref)


def waiting() -> list:
    tables()
    return db.q("SELECT * FROM signoffs WHERE state='waits' ORDER BY made_at, id")


def of_maker(uid: int, state: str = "waits") -> list:
    tables()
    return db.q("SELECT * FROM signoffs WHERE maker=? AND state=? ORDER BY made_at", uid, state)


def senders_back(kind: str, ref: str) -> list[int]:
    """Who sent this same thing back before, oldest first."""
    tables()
    return [r["signer"] for r in db.q("SELECT signer FROM signoffs WHERE kind=? AND ref=? AND state='back' AND "
                                      "signer IS NOT NULL ORDER BY id", kind, ref)]


# ---------------------------------------------------------------- who signs
def _day(now: float) -> str:
    return crew._day(now)


def here(uid: int, now: float) -> bool:
    """Not away right now (I'm away on My Desk)."""
    return crew.on_leave_now(uid, _day(now)) is None


def pen_paused(uid: int, now: float) -> bool:
    return float(db.kv_get(f"pen_pause:{uid}", 0) or 0) > now


def _blocked(r, uid: int) -> bool:
    return uid in (r["maker"], r["about"]) or uid in jl(r["skip"], [])


def at_step(r, step: str, seats: dict, now: float) -> list[int]:
    """The people who can sign this at one step, right now."""
    ok = [s for s in seats.values() if s.status == "active" and not _blocked(r, s.user_id) and here(s.user_id, now)]
    if step == "buddy":
        return [s.user_id for s in ok if s.user_id == r["buddy"]]
    if step == "senior":
        return [s.user_id for s in ok if s.team == r["team"] and s.rank in ("senior", "supervisor")
                and not pen_paused(s.user_id, now)]
    if step == "head":
        if r["team"] and not any(s.rank == "head" and s.team == r["team"] and s.status == "active" for s in seats.values()):
            return []               # nobody runs that department yet: Kian and Dalz do
        own = [s.user_id for s in ok if s.rank == "head" and s.team == r["team"]]
        return own or [s.user_id for s in ok if s.rank == "head"]
    people = [b for b in bosses() if not _blocked(r, b)]
    return people or [b for b in bosses() if b != r["maker"]]


def asked(r, seats: dict | None = None, now: float | None = None) -> tuple[str, list[int]]:
    """(step, people) who are asked to sign this now: the first step that has somebody, and everyone the clock added since
    (after a day the Head too, after three days Kian and Dalz too). Nobody loses it, the first one who looks signs."""
    seats = crew.all_seats() if seats is None else seats
    now = now or db.now()
    low, top, first, people, before = STEPS.index(r["start"]), STEPS.index(r["level"]), None, [], 0
    for i in range(low, len(STEPS)):
        if i > top and people and (top == low or len(people) > before):
            break                       # (the clock went up: somebody new is asked, also when the Head is the buddy already)
        new = [u for u in at_step(r, STEPS[i], seats, now) if u not in people]
        if new and first is None:
            first, before = STEPS[i], len(new)
        people += new
    return first or "boss", people


WHO = {"buddy": "Your buddy", "senior": "A Senior", "head": "The Head", "boss": "Kian or Dalz"}


def looks(kind: str, maker: int, team: str | None, buddy: int | None = None) -> str:
    """Who looks at it first when this person hands it in, in words. Nobody there yet (or away) = the next one up, so nobody
    waits for a buddy or a Senior who doesn't exist."""
    first = KINDS[kind].first
    return WHO[asked({"start": first, "level": first, "maker": maker, "about": None, "skip": "[]", "buddy": buddy, "team": team})[0]]


def rev(rows) -> str:
    """The words somebody reads before they sign, as a short number. It rides in the button: other words = read them again."""
    said = "\n".join(f"{r['id']}|{r['title']}|{r['body']}|{r['link']}" for r in rows)
    return hashlib.sha1(said.encode()).hexdigest()[:8]


def block(r, uid: int, seats: dict | None = None, now: float | None = None) -> str | None:
    """Why this person can't sign this one (None = they can). Anyone at its step or higher may sign."""
    now = now or db.now()
    if r is None or r["state"] != "waits":
        return "This one is already decided."
    if uid == r["maker"]:
        return "You made this one, so someone else signs it."
    if uid == r["about"]:
        return "This one is about you, so someone else signs it."
    if uid in bosses():
        return None
    seats = crew.all_seats() if seats is None else seats
    s = seats.get(uid)
    if s is None or s.status != "active":
        return "Signing is for Seniors and Heads."
    if uid in jl(r["skip"], []):
        return "Someone else decides this one."
    step, people = asked(r, seats, now)
    if uid in people:
        return None
    if s.team != r["team"]:
        return "This one belongs to another department."
    if s.rank in ("senior", "supervisor") and pen_paused(uid, now):
        return "Your Head signs for these two weeks."
    need = {"buddy": 3, "senior": 3, "head": 5, "boss": 99}[step if step != "boss" else r["start"]]
    if s.level < need:
        return {3: "A Senior signs this one.", 5: "The Head signs this one."}.get(need, "Kian or Dalz signs this one.")
    return None


def queue(uid: int, seats: dict | None = None, now: float | None = None) -> list:
    """What waits for this person's name: players first, then somebody who is paused or about to lose their seat,
    then the oldest. The quick looks of last week come last."""
    seats = crew.all_seats() if seats is None else seats
    now = now or db.now()
    rows = [r for r in waiting() if r["kind"] in KINDS and uid in asked(r, seats, now)[1]]

    def turn(kind: str) -> int:
        return 0 if KINDS[kind].player else 1 if kind in ("paused", "removal") else 3 if kind == "look" else 2
    return sorted(rows, key=lambda r: (turn(r["kind"]), r["made_at"], r["id"]))


def group(rows: list, most: int = 5) -> list:
    """The first thing on the list, with the others that belong to it: tested fixes of the same person together."""
    if not rows:
        return []
    a = rows[0]
    if a["kind"] != "fix":
        return [a]
    return [r for r in rows if r["kind"] == "fix" and r["maker"] == a["maker"]][:most]


# ---------------------------------------------------------------- handing in and deciding
def add(kind: str, ref: str, maker: int, title: str, body: str = "", *, team: str | None = None,
        about: int | None = None, buddy: int | None = None, link: str | None = None, extra: dict | None = None,
        at: float | None = None, skip=(), first: str | None = None) -> int:
    """Put something on the list. The same thing twice = one line on the list (the newest words win).
    `skip` = people who can't sign it (the one who reported the bug). `first` = start at another step than usual."""
    tables()
    now = at or db.now()
    cur = open_for(kind, ref)
    if cur is not None:
        wrote = set(jl(cur["skip"], [])) | ({maker} if maker and maker != cur["maker"] else set())    # (nobody signs their own words)
        db.run("UPDATE signoffs SET title=?, body=?, link=?, data=?, skip=? WHERE id=?", title[:200], body[:BODY], link,
               json.dumps({**data(cur), **(extra or {})}), json.dumps(sorted(wrote)), cur["id"])
        return cur["id"]
    back = senders_back(kind, ref)
    skip = sorted({u for u in skip if u} | (set(back) if len(back) >= 2 else set()))     # back twice: someone else
    s, start = crew.get(maker), first or KINDS[kind].first
    return db.run("INSERT INTO signoffs(kind, ref, team, maker, about, buddy, title, body, link, data, start, level, level_at, "
                  "made_at, skip) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", kind, ref, team or (s.team if s else None), maker,
                  about, buddy, title[:200], body[:BODY], link, json.dumps(extra or {}), start, start, now, now,
                  json.dumps(skip))


def sign(sid: int, uid: int, note: str = "") -> str | None:
    """None = signed, else why not."""
    r = get(sid)
    err = block(r, uid)
    if err:
        return err
    if not db.changes("UPDATE signoffs SET state='signed', signer=?, done_at=?, reason=? WHERE id=? AND state='waits'",
                      uid, db.now(), note[:400] or None, sid):
        return "Someone was faster."
    crew.work(uid, "sign", f"sign:{sid}")
    return None


NICE = ("fix", "bug_real", "answer", "news", "post", "event", "reply", "step", "watch")   # no DM for these: the desk says it


def signed_since(uid: int, since: float) -> list:
    """This person's work that got a name since then (for one nice line on their desk)."""
    tables()
    marks = ",".join("?" * len(NICE))
    return db.q(f"SELECT * FROM signoffs WHERE maker=? AND state='signed' AND done_at>? AND kind IN ({marks}) ORDER BY id",
                uid, since, *NICE)


def send_back(sid: int, uid: int, reason: str = "", void: bool = False) -> str | None:
    """None = sent back. `void` = it was empty or fake: that work doesn't count for the maker's week."""
    r = get(sid)
    err = block(r, uid)
    if err:
        return err
    if not db.changes("UPDATE signoffs SET state='back', signer=?, done_at=?, reason=? WHERE id=? AND state='waits'",
                      uid, db.now(), reason.strip()[:400], sid):
        return "Someone was faster."
    crew.work(uid, "sign", f"sign:{sid}")
    set_data(sid, void=bool(void))
    for ref in data(r).get("work", []):
        crew.unwork(ref, gone=void)
    return None


def pass_on(sid: int, uid: int) -> str | None:
    """**Someone else**: this person doesn't want to decide it (a friend, an argument). It leaves their list."""
    r = get(sid)
    err = block(r, uid)
    if err:
        return err
    skip = sorted(set(jl(r["skip"], [])) | {uid})
    if uid in bosses() and all(b in skip or b == r["maker"] for b in bosses()):
        return "You are the last one who can decide this."
    db.run("UPDATE signoffs SET skip=? WHERE id=?", json.dumps(skip), sid)
    return None


def drop(kind: str, ref: str) -> None:
    """It isn't needed any more (the bug was closed, the person left)."""
    tables()
    db.run("UPDATE signoffs SET state='gone', done_at=? WHERE kind=? AND ref=? AND state='waits'", db.now(), kind, ref)


def drop_all(kind: str) -> None:
    tables()
    db.run("UPDATE signoffs SET state='gone', done_at=? WHERE kind=? AND state='waits'", db.now(), kind)


def new_buddy(uid: int, buddy: int) -> None:
    """A Trainee got another buddy: what waits for a yes goes to the new one."""
    tables()
    db.run("UPDATE signoffs SET buddy=?, told='{}' WHERE maker=? AND state='waits'", buddy, uid)


def drop_person(uid: int) -> None:
    """Someone left: what was about them, and their own open training cards, disappear."""
    tables()
    db.run("UPDATE signoffs SET state='gone', done_at=? WHERE state='waits' AND (about=? OR (maker=? AND kind IN "
           "('watch','step','task','ready','reply')))", db.now(), uid, uid)


def came_back(uid: int) -> list:
    """What this person has to do again: sent back, and not handed in again since."""
    tables()
    return [r for r in db.q("SELECT * FROM signoffs WHERE maker=? AND state='back' AND seen=0 ORDER BY done_at", uid)
            if r["kind"] in AGAIN and (last(r["kind"], r["ref"]) or r)["id"] == r["id"]]


AGAIN = ("fix", "bug_real", "answer", "news", "post", "partner", "task", "step", "watch")    # the maker can do it again


def seen(sid: int) -> None:
    tables()
    db.run("UPDATE signoffs SET seen=1 WHERE id=?", sid)


# ---------------------------------------------------------------- the clock
def step_up(now: float | None = None) -> list:
    """Nobody signed in time: the next step is asked too. Returns those rows. Nothing passes by itself."""
    now = now or db.now()
    moved = []
    for r in waiting():
        if r["kind"] not in KINDS:
            continue
        age = (now - r["made_at"]) / 3600
        senior, head, boss = KINDS[r["kind"]].up
        want = "boss" if age >= boss else "head" if age >= head else "senior" if senior and age >= senior else r["level"]
        if STEPS.index(want) > STEPS.index(r["level"]):
            db.run("UPDATE signoffs SET level=?, level_at=? WHERE id=?", want, now, r["id"])
            moved.append(get(r["id"]))
    return moved


def to_tell(now: float | None = None, quiet_hours: float = 12, fast_hours: float = 1, kinds=None) -> dict[int, list]:
    """Who gets a DM now: {person: the things that wait for them}. At most one DM per 12 hours per person, one per
    hour when somebody outside staff waits. A DM is a reminder of the whole list, never one per thing. `kinds` = only these."""
    now = now or db.now()
    seats = crew.all_seats()
    mine: dict[int, list] = {}
    for r in waiting():
        if r["kind"] in (kinds or KINDS):
            for uid in asked(r, seats, now)[1]:
                mine.setdefault(uid, []).append(r)
    out = {}
    for uid, rows in mine.items():
        new = [r for r in rows if str(uid) not in jl(r["told"], {})]
        if not new:
            continue
        since = now - float(db.kv_get(f"sign_dm:{uid}", 0) or 0)
        if since < (fast_hours if any(KINDS[r["kind"]].player for r in new) else quiet_hours) * 3600:
            continue
        out[uid] = rows
    return out


def told(uid: int, rows: list, now: float | None = None) -> None:
    now = now or db.now()
    db.kv_set(f"sign_dm:{uid}", now)
    for r in rows:
        t = jl(get(r["id"])["told"], {})
        t[str(uid)] = now
        db.run("UPDATE signoffs SET told=? WHERE id=?", json.dumps(t), r["id"])


# ---------------------------------------------------------------- wrong signatures
def mark_wrong(kind: str, ref: str, now: float | None = None) -> int | None:
    """Something signed turned out wrong (a signed fix came back broken). Returns the signer if the pen now rests."""
    now = now or db.now()
    r = last(kind, ref)
    if r is None or r["state"] != "signed" or r["wrong"] or now - (r["done_at"] or 0) > 14 * 86400:
        return None
    db.run("UPDATE signoffs SET wrong=1 WHERE id=?", r["id"])
    uid = r["signer"]
    if uid in bosses():
        return None
    since = float(db.kv_get(f"pen_since:{uid}", 0) or 0)
    rows = db.q("SELECT wrong FROM signoffs WHERE signer=? AND state='signed' AND kind=? AND done_at>? ORDER BY id DESC "
                "LIMIT ?", uid, kind, since, WRONG_OF)
    if len(rows) < WRONG_MIN or sum(x["wrong"] for x in rows) / len(rows) <= WRONG_SHARE:
        return None
    db.kv_set(f"pen_pause:{uid}", now + PEN_DAYS * 86400)
    db.kv_set(f"pen_since:{uid}", now)           # a fresh start after the two weeks
    return uid


def names(kind: str, ref: str) -> tuple[int | None, int | None]:
    """(who did it, who signed it), for the patch notes."""
    r = last(kind, ref)
    return (r["maker"], r["signer"]) if r is not None and r["state"] == "signed" else (None, None)


def counts() -> dict[str, int]:
    """Waiting per department, for the dashboard."""
    out: dict[str, int] = {}
    for r in waiting():
        out[r["team"] or "all"] = out.get(r["team"] or "all", 0) + 1
    return out


def pen_cases(team: str, limit: int = 20) -> list:
    """Old decisions for the pen test: signed and it stayed right, or sent back. Newest first, only finished ones."""
    tables()
    return db.q("SELECT * FROM signoffs WHERE team=? AND kind IN ('fix','answer','post','timeout') AND body!='' AND "
                "((state='signed' AND wrong=0 AND done_at<?) OR state='back' OR wrong=1) ORDER BY id DESC LIMIT ?",
                team, db.now() - 14 * 86400, limit)


def last_signed(kind: str, item_id: int, before: int):
    """The signature before this one for the same dev item (a fix that was signed as working and is broken again)."""
    tables()
    for r in db.q("SELECT * FROM signoffs WHERE kind=? AND state='signed' AND id<? ORDER BY id DESC LIMIT 400", kind, before):
        if data(r).get("item") == item_id:
            return r
    return None
