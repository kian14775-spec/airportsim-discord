"""Tasks: everything a staff member can do, in one place (the rules; cogs/missions.py does the Discord side).

There is always something to do, also in a week when nothing comes in:
- Work that comes in: fixes, bugs, tickets, ideas, a new update.
- Work that is always useful: a test round, a Help Center check, a picture. One of each per person per day.
The bot picks the best one (asbot/guide.py shows it as the next step). Nobody has to look for work.

How a task ends: **Hand in**. The day counts right then. Small things are done with one name. Things players see need
a second name (`sign`, asbot/signoff.py). A Trainee's first 3 always need their buddy.
Tested fixes, bugs and tickets have their own place (retest.py, qa.py, cogs/tickets.py); this file only offers them.

Table hq_missions (the old name stays, the database is full of it): one row per task somebody holds or finished.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from . import crew, db

SCHEMA = """
CREATE TABLE IF NOT EXISTS hq_missions (id INTEGER PRIMARY KEY AUTOINCREMENT, key TEXT NOT NULL UNIQUE,
    team TEXT NOT NULL, kind TEXT NOT NULL, title TEXT NOT NULL, body TEXT NOT NULL DEFAULT '', link TEXT,
    pts INTEGER NOT NULL, status TEXT NOT NULL DEFAULT 'open', claimed_by INTEGER, claimed_at REAL, proof TEXT,
    proof_at REAL, card_ch INTEGER, card_id INTEGER, decided_by INTEGER, note TEXT, created REAL NOT NULL, closed REAL);
CREATE TABLE IF NOT EXISTS hq_media (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, link TEXT NOT NULL,
    platform TEXT NOT NULL, note TEXT NOT NULL DEFAULT '', thread_id INTEGER, card_id INTEGER,
    status TEXT NOT NULL DEFAULT 'pending', decided_by INTEGER, reason TEXT, created REAL NOT NULL, decided REAL);
"""
HOLD_HOURS = 48            # a task nobody hands in goes back
BACK_DAYS = 7              # ...and one that was sent back to them, after this
TRAINEE_CHECKS = 3         # a Trainee's first tasks, and their first answers to players: somebody else reads them


@dataclass(frozen=True)
class Task:
    key: str
    team: str
    name: str                     # on the list: "Full test round"
    minutes: int
    why: str                      # one line under the title
    steps: tuple = ()             # what to do, at most 4 short lines ({pick}, {link})
    ask: str = ""                 # the question on the **Hand in** form
    hint: str = ""                # a good answer, as the example in the form
    sign: str = ""                # what a Senior or Head signs (signoff.KINDS); "" = one name is enough
    always: bool = False          # one of these per person per day, whatever comes in
    inside: bool = False          # a Trainee only after their first 3 tasks
    files: int = 0                # pictures on the form: 0 none, 1 if you have one, 2 needed
    link: bool = False            # the form asks for a link


def _t(*a, **k) -> tuple[str, Task]:
    t = Task(*a, **k)
    return t.key, t


TASKS: dict[str, Task] = dict((
    # ---------------------------------------------------------------- Quality Assurance
    _t("fix", "qa", "Test fixes", 20, "Nothing counts as fixed before you tried it."),
    _t("prove", "qa", "Prove a bug", 15, "When it happens for you too, the developers can fix it."),
    _t("new_thing", "qa", "Try something new", 20, "Find the problems before players do.",
       ("Read it: {link}", "Play with it for 10 minutes.", "Try to break it."),
       "What did you try, and what did you see?",
       "PC. Switched the lights 5 times at La Palma. Works, but the button is hard to find.", files=1),
    _t("round", "qa", "Full test round", 20, "One whole flight, so nothing breaks without us knowing.",
       ("Take the {pick}.", "Fly one round, from the gate to the next gate.",
        "Look at: boarding, bags, fuel, pushback, engines, taxi, take-off, landing."),
       "What did you see?", "Phone. Everything worked. Bags were slow: 4 minutes for 6 bags.", always=True, files=1),
    # ---------------------------------------------------------------- Player Support
    _t("ticket", "support", "Answer a ticket", 10, "A player is waiting for help."),
    _t("report", "support", "Look at a report", 15, "Someone was treated badly. Find out what happened.", inside=True),
    _t("appeal", "support", "Read an appeal", 10, "Somebody is banned in the game and says it was a mistake.", inside=True),
    _t("questions", "support", "Answer 3 questions in the chat", 10, "Help where everyone can read it.",
       ("Open {link}.", "Find a question and press **Reply** on it.", "The bot counts your answers by itself.")),
    _t("ideas", "support", "Answer 5 ideas", 10, "Everyone who posts an idea gets one friendly line back.",
       ("Open an idea nobody answered.", "Write one friendly line. Never promise it.",
        "The bot counts your answers by itself.")),
    _t("check", "support", "Check 2 Help Center answers", 10, "The game changes. The answers have to be right."),
    _t("write", "support", "Write a Help Center answer", 10, "Players keep asking. One good answer helps all of them.",
       ("Pick a question players ask a lot.{pick}", "Write the answer in 2 to 5 short lines.",
        "Check it in the game."), "The answer, in short lines",
       "1. Open the shop.\n2. Press Passes.\n3. Press La Palma.", sign="answer", always=True),
    # ---------------------------------------------------------------- Media & Communications
    _t("news", "media", "Write the patch notes", 20, "The update is out. Tell everyone what's new.",
       ("Only write what is really in the game now.", "Use 3 parts: **New**, **Better**, **Fixed**.",
        "One short line each, in words players use."), "The patch notes",
       "**Fixed**\n- Stairs now count when you park them a little off.", sign="news"),
    _t("clip", "media", "Clip the update", 30, "Most players see a clip before they read a word.",
       ("This is new: {link}", "Make a clip of 10 to 25 seconds. The best part comes first.",
        "Put it on YouTube (**unlisted**) or TikTok. Hand in the link."), "One line about it", "The new night lights at La Palma", sign="post",
       link=True),
    _t("shot", "media", "Take a picture", 15, "One good picture shows more than ten lines.",
       ("The bot picked: {pick}. Your own idea is fine too.", "Hide the buttons.", "Morning and evening light look best."),
       "One line about it", "ATR 72-600 at Palanga, early morning", sign="post", always=True, files=2),
    _t("livery", "media", "Show a player's livery", 10, "Make a player proud of what they made.",
       ("Find a livery you like in {link}.", "Ask the maker if you may show it.", "Take one picture of it."),
       "The livery and the maker's name", "Baltic Blue by SkyMaker12", sign="post", always=True, files=2),
    _t("creator", "media", "Find a creator", 10, "Good creators bring good players.",
       ("Look at their last 10 posts. Are the comments real?", "Is it safe for young players?",
        "Write down what you found."), "What did you find?",
       "12k followers, plays Roblox sims, real comments, no bad words.", sign="partner", always=True, inside=True,
       link=True),
    # ---------------------------------------------------------------- an update went out, and this was "not yet"
    *[_t(f"left_{team}", team, "Finish what was missing", 15, "The update is out, but this part wasn't ready.",
         ("This was missing: {pick}", "Do it now. Not sure how? Ask your Head."), "What did you do?",
         "The answer about refunds says the new price now.") for team in ("qa", "support", "media")],
))
OWN_PLACE = ("fix", "prove", "ticket", "report", "appeal", "questions", "ideas", "check")     # these have their own card
PLANES = ("737-800", "A320neo", "ATR 72-600")
AIRPORTS = ("Palanga", "Iloilo", "La Palma")
LIGHT = ("early morning", "noon", "evening", "night")
_ready = False


@dataclass(frozen=True)
class Job:
    """One thing this person can start right now."""
    task: str
    ref: str = ""                 # what it is about (a bug, a dev-log, an update)
    title: str = ""               # a short order: "Test 3 fixes"
    waits: bool = False           # a player waits for it

    @property
    def t(self) -> Task:
        return TASKS[self.task]


def tables() -> None:
    global _ready
    if not _ready:
        db.conn().executescript(SCHEMA)
        _ready = True


def today(t: float | None = None) -> str:
    return crew._day(t or db.now())


# ---------------------------------------------------------------- reading
def get(mid: int):
    tables()
    return db.one("SELECT * FROM hq_missions WHERE id=?", mid)


def held(uid: int) -> list:
    """What this person started and didn't hand in yet."""
    tables()
    return [r for r in db.q("SELECT * FROM hq_missions WHERE claimed_by=? AND status='claimed' ORDER BY claimed_at", uid)
            if r["kind"] in TASKS]


def done_between(a: float, b: float, team: str | None = None) -> list:
    tables()
    return [r for r in db.q("SELECT * FROM hq_missions WHERE status='done' AND closed>=? AND closed<? ORDER BY closed", a, b)
            if team in (None, r["team"])]


def taken(key: str) -> bool:
    tables()
    return db.one("SELECT 1 FROM hq_missions WHERE key=?", key) is not None


def _rows(sql: str, *args) -> list:
    try:
        return db.q(sql, *args)
    except Exception:  # noqa: BLE001  (that feature has no table yet: a test database)
        return []


# ---------------------------------------------------------------- what the bot knows from Discord (the cog saves it)
def save_devlogs(logs: list) -> None:
    """[[message id, first line, link, when]], newest first."""
    db.kv_set("task_devlogs", [list(x) for x in logs][:15])


def devlogs(days: int, t: float | None = None) -> list:
    t = t or db.now()
    return [x for x in (db.kv_get("task_devlogs") or []) if t - float(x[3]) < days * 86400]


def save_ideas(posts: list) -> None:
    """[[thread id, title]] of ideas nobody on staff answered yet, oldest first."""
    db.kv_set("task_ideas", [list(x) for x in posts][:200])


def open_ideas() -> list:
    return [x for x in (db.kv_get("task_ideas") or []) if not _rows("SELECT 1 FROM hq_work WHERE ref=?", f"idea:{x[0]}")]


# ---------------------------------------------------------------- a Trainee's first tasks
def checked_tasks(uid: int) -> int:
    """How many tasks of this Trainee got a yes already."""
    from . import training
    r = training.get(uid)
    return len(training.jl(r["solo"])) if r is not None and r["state"] == "on" else 0


def first_tasks(uid: int) -> int:
    """How many of a Trainee's tasks somebody looks at: 3, or what their department picked, and 2 more after "Needs more time"."""
    from . import training
    r = training.get(uid)
    return training.settings_for(r)["solo"] if r is not None and r["state"] == "on" else TRAINEE_CHECKS


def still_checked(uid: int) -> bool:
    """A Trainee whose tasks still need their buddy's yes (and who can't do the `inside` tasks yet)."""
    s = crew.get(uid)
    return bool(s and s.status == "active" and s.rank == "trainee" and checked_tasks(uid) < first_tasks(uid))


def answers_read(uid: int) -> bool:
    """A Trainee whose answers to players somebody reads before they go out: until 3 of them got a yes. Other tasks don't
    count for this, so nobody's first answer ever reaches a player unread."""
    s = crew.get(uid)
    if not (s and s.status == "active" and s.rank == "trainee"):
        return False
    from . import signoff
    signoff.tables()
    return db.one("SELECT COUNT(DISTINCT ref) n FROM signoffs WHERE kind='reply' AND maker=? AND state='signed'",
                  uid)["n"] < TRAINEE_CHECKS


def signed_as(task: str) -> str:
    """Which kind of signature a Trainee's task gets (signoff.KINDS)."""
    own = {"fix": "fix", "prove": "bug_real", "ticket": "reply", "report": "reply"}
    return own.get(task) or (TASKS[task].sign if task in TASKS else "") or "task"


# ---------------------------------------------------------------- what is there to do?
def _skips(uid: int, t: float) -> dict:
    return {k: v for k, v in (db.kv_get(f"task_skip:{uid}") or {}).items() if v > t}


def skip(uid: int, key: str, t: float | None = None, hours: float = 20) -> None:
    """Not this one today."""
    t = t or db.now()
    db.kv_set(f"task_skip:{uid}", {**_skips(uid, t), key: t + hours * 3600})


def bug_for(uid: int, t: float | None = None):
    """The bug this tester can prove: not their own, not tried by them yet, the longest waiting first."""
    no = _skips(uid, t or db.now())
    for r in _rows("SELECT * FROM qa_bugs WHERE state IN ('new','needs_info') ORDER BY (state='needs_info'), created LIMIT 60"):
        tried = crew.jload(r["repro"]) + crew.jload(r["norepro"]) + crew.jload(r["reporters"])
        if uid not in tried and uid != r["reporter_id"] and f"bug:{r['id']}" not in no:
            return r
    return None


def tickets_for(uid: int, what: str = "ticket") -> list:
    """Tickets nobody took yet, the longest waiting first. `what`: a normal "ticket", a "report" (its own task) or an
    "appeal" (Seniors and Heads only)."""
    rows = _rows("SELECT * FROM tickets WHERE status='open' AND claimed_by IS NULL AND user_id!=? ORDER BY created", uid)
    if what in ("report", "appeal"):
        return [r for r in rows if r["topic"] == what]
    return [r for r in rows if r["topic"] != "report" and r["topic"] not in PRIVATE_TOPICS]


def my_tickets(uid: int) -> list:
    """Tickets this person took that wait for their answer. Not the ones where the player has to write, or where the
    buddy, Kian or Dalz has to look first."""
    from . import signoff
    return [r for r in _rows("SELECT * FROM tickets WHERE claimed_by=? AND status='open' ORDER BY created", uid)
            if not any(signoff.open_for(k, f"ticket:{r['id']}") for k in ("reply", "purchase", "unban", "by_hand"))]


PRIVATE_TOPICS = ("appeal", "staff", "danger")       # never a normal task: Seniors, or Kian and Dalz only


def open_tickets() -> list:
    """Players who have no answer yet, the longest wait first. Without the ones only Kian and Dalz can read: a number that
    doesn't fit the list would give them away."""
    return _rows("SELECT * FROM tickets WHERE status='open' AND first_reply IS NULL AND topic NOT IN ('staff','danger') ORDER BY created")


def private_waiting() -> list:
    """Tickets only Kian and Dalz can read, that nobody took yet."""
    return _rows("SELECT * FROM tickets WHERE status='open' AND claimed_by IS NULL AND topic IN ('staff','danger') ORDER BY "
                 "(topic='danger') DESC, created")


def jobs(uid: int, t: float | None = None) -> list[Job]:
    """Everything this person can start now, the best first."""
    t = t or db.now()
    s = crew.get(uid)
    if s is None or s.status != "active":
        return []
    out: list[Job] = []
    if s.team == "qa":
        from . import retest
        n = len(retest.free_for(uid, s.level))
        if n:
            out.append(Job("fix", "", "Test fixes" if n > 1 else "Test a fix"))
        if bug_for(uid, t) is not None:
            out.append(Job("prove", "", "Prove a bug"))
        for mid, line, _link, _at in devlogs(10, t):
            for n in (1, 2):                                  # two people may try each new thing
                if not taken(f"new_thing:{mid}:{n}") and not (n == 2 and _by(f"new_thing:{mid}:1") == uid):
                    out.append(Job("new_thing", f"{mid}:{n}", "Try something new"))
                    break
            else:
                continue
            break
        out += _always(uid, t, "round")
    elif s.team == "support":
        for what in ("ticket", "report", "appeal"):
            if what == "appeal" and s.level < crew.LEVEL["senior"]:
                continue
            if tickets_for(uid, what):
                out.append(Job(what, "", TASKS[what].name, waits=True))
        if open_ideas():
            n = len(open_ideas())
            out.append(Job("ideas", "", f"Answer {min(5, n)} ideas" if n > 1 else "Answer an idea"))
        out.append(Job("questions", "", TASKS["questions"].name))
        out += _always(uid, t, "check", "write")
    elif s.team == "media":
        upd = db.kv_get("game:updated")
        if upd and t - _ts(upd) < 5 * 86400 and not taken(f"news:{upd}"):
            out.append(Job("news", str(upd), TASKS["news"].name))
        for mid, _line, _link, _at in devlogs(7, t):
            if not taken(f"clip:{mid}"):
                out.append(Job("clip", str(mid), TASKS["clip"].name))
                break
        out += _always(uid, t, "shot", "livery", "creator")
    for n, _why in db.kv_get(f"update_left:{s.team}") or []:          # the last update went out without this
        if not taken(f"left_{s.team}:{n}"):
            out.insert(0, Job(f"left_{s.team}", str(n), "Finish what was missing"))
            break
    if still_checked(uid):
        out = [j for j in out if not j.t.inside]
    if any(j.task == "report" for j in out) and answers_read(uid):
        out = [j for j in out if j.task != "report"]
    no = _skips(uid, t)
    first = [j for j in out if j.task not in no]
    return first + [j for j in out if j.task in no]           # skipped today = at the end of the list, never gone


def _by(key: str) -> int | None:
    r = db.one("SELECT claimed_by FROM hq_missions WHERE key=?", key)
    return r["claimed_by"] if r else None


def _ts(iso: str) -> float:
    """Roblox's "updated" time as seconds (0 when it can't be read)."""
    from datetime import datetime
    try:
        return datetime.fromisoformat(re.sub(r"\.\d+", "", str(iso)).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


def _always(uid: int, t: float, *keys: str) -> list[Job]:
    """The tasks that are always useful: each one once a day per person."""
    day = today(t)
    return [Job(k, day, TASKS[k].name) for k in keys if not taken(f"{k}:{uid}:{day}")]


def waiting(team: str, t: float | None = None) -> int:
    """What came in for a department and waits for somebody (for the dashboard)."""
    t = t or db.now()
    if team == "qa":
        from . import retest
        return retest.counts()["wait"] + len(_rows("SELECT 1 FROM qa_bugs WHERE state IN ('new','needs_info')"))
    if team == "support":
        return len(open_tickets()) + len(open_ideas())
    upd = db.kv_get("game:updated")
    n = 1 if upd and t - _ts(upd) < 5 * 86400 and not taken(f"news:{upd}") else 0
    return n + sum(1 for x in devlogs(7, t) if not taken(f"clip:{x[0]}"))


# ---------------------------------------------------------------- the bot's picks
def pick_round(uid: int) -> str:
    """The plane and airport nobody tried for the longest time, on a device this person has."""
    from . import staffprofile
    last = {r["body"]: r["created"] for r in db.q("SELECT body, created FROM hq_missions WHERE kind='round' ORDER BY created")}
    combos = [f"{p} at {a}" for a in AIRPORTS for p in PLANES]
    best = min(combos, key=lambda c: (max((v for k, v in last.items() if k.startswith(c)), default=0), combos.index(c)))
    mine = staffprofile.get(uid)["devices"]
    if not mine:
        return best
    used = {d: max((v for k, v in last.items() if k.endswith(f"on {d}")), default=0) for d in mine}
    return f"{best}, on {min(mine, key=lambda d: (used[d], mine.index(d)))}"


def pick_shot(uid: int, day: str) -> str:
    """A plane, a place and a time of day: another one every day."""
    n = int(day.replace("-", "")) + uid % 97
    return f"{PLANES[n % 3]} at {AIRPORTS[(n // 3) % 3]}, {LIGHT[(n // 9) % 4]}"


def wanted_answer(t: float) -> str:
    """A problem players had 3 times in two weeks that no answer covers yet ('' = none)."""
    from . import faq
    for r in _rows("SELECT label, tickets FROM incidents WHERE opened>? ORDER BY opened DESC LIMIT 20", t - 14 * 86400):
        if len(crew.jload(r["tickets"])) >= 3 and not faq.match(r["label"]):
            return " ".join(r["label"].split())[:80]
    return ""


# ---------------------------------------------------------------- start, hand in, give back
def start(uid: int, task: str, ref: str, t: float | None = None):
    """Take a task. Returns (row, why not)."""
    tables()
    t = t or db.now()
    s = crew.get(uid)
    k = TASKS.get(task)
    if k is None or task in OWN_PLACE or s is None or s.status != "active" or s.team != k.team:
        return None, "That task is for another department."
    if k.inside and still_checked(uid):
        return None, "That one opens after your first tasks."
    body, link = "", None
    if k.always:
        ref = today(t)
        key = f"{task}:{uid}:{ref}"
        body = pick_round(uid) if task == "round" else pick_shot(uid, ref) if task == "shot" else \
            wanted_answer(t) if task == "write" else ""
    else:
        key = f"{task}:{ref}"
        if task.startswith("left_"):
            body = next((why for n, why in db.kv_get(f"update_left:{k.team}") or [] if str(n) == ref), "")
            if not body:
                return None, "That one is finished already."
        for mid, line, url, _at in devlogs(30, t):
            if task in ("new_thing", "clip") and str(mid) == ref.split(":")[0]:
                body, link = line, url
    if not db.changes("INSERT OR IGNORE INTO hq_missions(key, team, kind, title, body, link, pts, status, claimed_by, "
                      "claimed_at, created) VALUES(?,?,?,?,?,?,0,'claimed',?,?,?)", key, k.team, task, k.name, body[:400],
                      link, uid, t, t):
        r = db.one("SELECT * FROM hq_missions WHERE key=?", key)
        if r["claimed_by"] == uid and r["status"] == "claimed":
            return r, None
        return None, "You did that one today already." if k.always else "Someone else has that one."
    return db.one("SELECT * FROM hq_missions WHERE key=?", key), None


def give_back(mid: int, uid: int) -> None:
    """Not now: it is free again for everybody."""
    r = get(mid)
    if r is not None and r["claimed_by"] == uid and r["status"] == "claimed":
        db.run("DELETE FROM hq_missions WHERE id=?", mid)
        skip(uid, r["kind"])


def hand_in(mid: int, uid: int, text: str, link: str = "", t: float | None = None) -> tuple[str | None, str | None]:
    """(what a second person has to sign or None, why not). The day counts now, whatever happens next."""
    t = t or db.now()
    r = get(mid)
    if r is None or r["claimed_by"] != uid or r["status"] != "claimed":
        return None, "That task isn't yours (any more)."
    k = TASKS[r["kind"]]
    link = (link or "").strip()
    if re.match(r"^[\w-]+(\.[\w-]+)+(/\S*)?$", link):
        link = "https://" + link                         # youtube.com/@plane is fine too
    if k.link and not re.match(r"^https?://\S+\.\S+$", link):
        db.run("UPDATE hq_missions SET proof=? WHERE id=?", text.strip()[:1800], mid)       # the form keeps their words
        return None, "That isn't a link. Copy the whole address. Your text is saved, press **Hand in** again."
    need = k.sign or ("task" if still_checked(uid) else None)
    db.run("UPDATE hq_missions SET status=?, proof=?, link=?, proof_at=?, closed=? WHERE id=?", "proof" if need else "done",
           text.strip()[:1800], link or r["link"], t, None if need else t, mid)
    crew.work(uid, r["kind"], f"task:{mid}", t)
    return need, None


def day_done(uid: int, task: str, t: float | None = None) -> str | None:
    """A task without a form of its own is done (Check 2 answers): once a day. Returns its work ref."""
    tables()
    t = t or db.now()
    day = today(t)
    k = TASKS[task]
    ref = f"{task}:{uid}:{day}"
    if not db.changes("INSERT OR IGNORE INTO hq_missions(key, team, kind, title, pts, status, claimed_by, claimed_at, proof_at, "
                      "created, closed) VALUES(?,?,?,?,0,'done',?,?,?,?,?)", ref, k.team, task, k.name, uid, t, t, t, t):
        return None
    crew.work(uid, task, ref, t)
    return ref


def signed(mid: int, by: int, t: float | None = None) -> None:
    db.run("UPDATE hq_missions SET status='done', decided_by=?, closed=? WHERE id=?", by, t or db.now(), mid)


def sent_back(mid: int, by: int, why: str, void: bool = False, t: float | None = None) -> None:
    """The same person has it again, with the reason. It was empty or fake: it is closed."""
    t = t or db.now()
    db.run("UPDATE hq_missions SET status=?, decided_by=?, note=?, claimed_at=?, closed=? WHERE id=?",
           "expired" if void else "claimed", by, why[:300], t, t if void else None, mid)


def let_go_old(t: float | None = None) -> list:
    """Started two days ago and never handed in: free again. Something that was sent back stays a week. Returns those rows."""
    tables()
    t = t or db.now()
    rows = db.q("SELECT * FROM hq_missions WHERE status='claimed' AND claimed_at < CASE WHEN decided_by IS NULL THEN ? ELSE ? END",
                t - HOLD_HOURS * 3600, t - BACK_DAYS * 86400)
    for r in rows:
        db.run("DELETE FROM hq_missions WHERE id=?", r["id"])
        if r["decided_by"]:                                  # and off their desk
            for x in _rows("SELECT id FROM signoffs WHERE state='back' AND maker=? AND ref=?", r["claimed_by"], f"task:{r['id']}"):
                db.run("UPDATE signoffs SET seen=1 WHERE id=?", x["id"])
    return rows


def lines(r) -> list[str]:
    """What to do for one task, filled in."""
    k = TASKS[r["kind"]]
    pick = r["body"] or ""
    if r["kind"] == "write":
        pick = f" Players asked this: **{pick}**" if pick else ""
    elif pick:
        pick = f"**{pick}**"
    link = r["link"] or {"questions": "{#chat}", "livery": "{#liveries}"}.get(r["kind"], "")
    if r["kind"] in ("new_thing", "clip") and r["link"]:
        link = f"[{r['body'] or 'the dev-log'}]({r['link']})"
    out = [s.format(pick=pick, link=link) for s in k.steps]
    if r["kind"] == "news" and news_draft(r):
        out.insert(0, "Press **Hand in**. The bot wrote a first version for you.")
    return out


def news_draft(r) -> str:
    """The first version of the patch notes: the bot knows what went into this update ('' = it knows nothing)."""
    d = db.kv_get(f"dev_changelog:{db.kv_get('dev_changelog_n', 0)}") or {}
    return d.get("body", "") if d.get("upd") and r["key"] == f"news:{d['upd']}" else ""


# ---------------------------------------------------------------- counted by the bot: answers in the chat, ideas
def answered(uid: int, what: str, ref: str, need: int, t: float | None = None) -> tuple[int, bool]:
    """One answer of a set (3 questions, 5 ideas). Returns (how many of this set, the set is full)."""
    crew.tables()
    if not db.changes("INSERT OR IGNORE INTO hq_work(ref, user_id, kind, at) VALUES(?,?,'answered',?)", ref, uid, t or db.now()):
        return progress(uid, what, need), False
    n = int(db.one("SELECT COUNT(*) n FROM hq_work WHERE user_id=? AND kind='answered' AND ref LIKE ?", uid,
                   f"{PREFIX[what]}:%")["n"])
    if n % need == 0:
        crew.work(uid, what, f"{what}:{uid}:{n // need}", t)
        return need, True
    return n % need, False


PREFIX = {"questions": "question", "ideas": "idea"}
NEED = {"questions": 3, "ideas": 5}


def progress(uid: int, what: str, need: int | None = None) -> int:
    crew.tables()
    n = int(db.one("SELECT COUNT(*) n FROM hq_work WHERE user_id=? AND kind='answered' AND ref LIKE ?", uid,
                   f"{PREFIX[what]}:%")["n"])
    return n % (need or NEED[what])


# ---------------------------------------------------------------- Help Center check
def answers_to_check(uid: int, n: int = 2) -> list[str]:
    """The answers nobody checked for the longest time."""
    from . import helpcenter
    at = db.kv_get("answers_checked") or {}
    ids = list(helpcenter.load()["by_id"])
    return sorted(ids, key=lambda a: (at.get(a, 0), ids.index(a)))[:n]


def answer_checked(aid: str, t: float | None = None) -> None:
    db.kv_set("answers_checked", {**(db.kv_get("answers_checked") or {}), aid: t or db.now()})


# ---------------------------------------------------------------- every Monday: a few finished tasks for the Head to look at
def to_look_at(team: str, a: float, b: float, n: int = 5) -> list:
    """Finished with one name last week, spread over different people."""
    rows = [r for r in done_between(a, b, team) if r["decided_by"] is None and r["kind"] in TASKS]
    by: dict[int, list] = {}
    for r in rows:
        by.setdefault(r["claimed_by"], []).append(r)
    out = []
    while by and len(out) < n:
        for uid in list(by):
            out.append(by[uid].pop())
            if not by[uid]:
                del by[uid]
            if len(out) == n:
                break
    return out


# ---------------------------------------------------------------- how much came in (the Monday report)
def incoming(team: str, a: float, b: float, devlog_count: int = 0) -> int:
    n = 0
    if team == "support":
        n = len(_rows("SELECT 1 FROM tickets WHERE created>=? AND created<?", a, b))
    elif team == "qa":
        n = len(_rows("SELECT 1 FROM qa_bugs WHERE created>=? AND created<?", a, b)) \
            + len(_rows("SELECT 1 FROM fix_checks WHERE created>=? AND created<?", a, b))
    elif team == "media":
        n = devlog_count
    return n
