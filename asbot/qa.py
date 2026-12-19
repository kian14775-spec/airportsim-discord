"""QA bug cards (Staff HQ #bug-reports, step 5a): the rules + the table. cogs/qa.py does the Discord side.

One bug = one post in #bug-reports with a card that says what to press:
    New -> Reproduced (2 testers, never the reporter) -> With devs (Senior QA+ confirms + picks S1-S4;
    a Dev Desk item is made, P = S) -> Fixed (the dev marks the item Ready / Shipped) -> Verified (a tester
    who isn't the dev who fixed it) -> closed.
    3 x "Can't reproduce" and nobody could -> Needs info -> closed after 7 days without a new reproduce.
    Small team: 1 reproduce + 48 h waiting = a Senior can confirm alone. Duplicate = merged into the original
    (its reporters get the "fixed" DM too).
Sources: a tester's post or "Log a bug" form, "Send to QA" on a player ticket, the one-time QA-server import.
Test-build bugs never show on the public Known issues list (only bugs from player tickets can).
"""
from __future__ import annotations

import json

from . import db

STATES = {"new": "New", "reproduced": "It's real", "devs": "With the developers", "fixed": "Fixed", "verified": "Tested",
          "needs_info": "Needs info", "dup": "Same as another", "closed": "Closed"}
OPEN = ("new", "reproduced", "devs", "fixed", "needs_info")
VOTING = ("new", "reproduced", "needs_info")          # reproduce / can't / duplicate / confirm
SEVERITY = {1: "1: the game breaks", 2: "2: a big thing doesn't work", 3: "3: a small problem",
            4: "4: it only looks wrong"}
SOURCES = {"tester": "a tester", "ticket": "a player ticket", "import": "the old QA server",
           "retest": "the old QA server (an old build: check it still happens)", "player": "a player post in #ideas",
           "oldhub": "the old staff hub", "round": "a test round"}
TAG_OF_STATE = {"new": "New", "reproduced": "Real", "devs": "With devs", "fixed": "Fixed",
                "verified": "Tested", "needs_info": "Needs info"}
TAG_OF_SEVERITY = {1: "Very bad", 2: "Bad", 3: "Small", 4: "Looks wrong"}
EXPLOIT_WORDS = ("exploit", "hack", "cheat", "dupe", "duping", "infinite money", "free robux")

SCHEMA = """
CREATE TABLE IF NOT EXISTS qa_bugs (id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL, body TEXT NOT NULL,
    reporter_id INTEGER, reporters TEXT NOT NULL DEFAULT '[]', source TEXT NOT NULL, ticket_id INTEGER, link TEXT,
    origin INTEGER, thread_id INTEGER, card_id INTEGER, state TEXT NOT NULL DEFAULT 'new', severity INTEGER,
    repro TEXT NOT NULL DEFAULT '[]', norepro TEXT NOT NULL DEFAULT '[]', repro_at REAL, dev_item INTEGER,
    dup_of INTEGER, verified_by INTEGER, note TEXT, created REAL NOT NULL, updated REAL NOT NULL, state_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS qa_log (id INTEGER PRIMARY KEY AUTOINCREMENT, bug_id INTEGER NOT NULL, what TEXT NOT NULL,
    by_id INTEGER, at REAL NOT NULL);
"""
MIGRATIONS = ["ALTER TABLE qa_bugs ADD COLUMN session_id INTEGER"]   # 5b: bugs logged in a test session
_ready = False


def tables() -> None:
    global _ready
    if not _ready:
        c = db.conn()
        c.executescript(SCHEMA)
        for sql in MIGRATIONS:
            try:
                c.execute(sql)
            except Exception:  # noqa: BLE001  (column already there)
                pass
        _ready = True


def how_bad(sev) -> str:
    """"How bad: 2, a big thing doesn't work" (empty when nobody said it)."""
    return "How bad: " + SEVERITY[int(sev)].replace(": ", ", ", 1) if sev else ""


def settings() -> dict:
    from .core import cfg
    return {"repro_needed": 1, "cant_limit": 2, "needs_info_days": 7,
            **((cfg().get("hq") or {}).get("qa") or {})}


def code(bid: int) -> str:
    return f"QA-{bid}"


def jl(v) -> list:
    try:
        return json.loads(v or "[]")
    except (TypeError, ValueError):
        return []


def get(bid: int):
    tables()
    return db.one("SELECT * FROM qa_bugs WHERE id=?", bid)


def by_thread(thread_id: int):
    tables()
    return db.one("SELECT * FROM qa_bugs WHERE thread_id=?", thread_id)


def by_origin(origin: int):
    tables()
    return db.one("SELECT * FROM qa_bugs WHERE origin=?", origin)


def by_dev_item(item_id: int) -> list:
    tables()
    return db.q("SELECT * FROM qa_bugs WHERE dev_item=?", item_id)


def parse_code(text: str) -> int | None:
    t = (text or "").strip().upper().removeprefix("QA-").removeprefix("QA").strip(" #-")
    return int(t) if t.isdigit() else None


def log(bid: int, what: str, by: int | None) -> None:
    db.run("INSERT INTO qa_log(bug_id, what, by_id, at) VALUES(?,?,?,?)", bid, what[:300], by, db.now())


def history(bid: int) -> list:
    return db.q("SELECT * FROM qa_log WHERE bug_id=? ORDER BY id", bid)


def _set(bid: int, **cols) -> None:
    now = db.now()
    if "state" in cols:
        cols["state_at"] = now
    cols["updated"] = now
    keys = ", ".join(f"{k}=?" for k in cols)
    db.run(f"UPDATE qa_bugs SET {keys} WHERE id=?", *cols.values(), bid)


def add(title: str, body: str, *, reporter: int | None, source: str, ticket_id: int | None = None,
        link: str | None = None, origin: int | None = None, by: int | None = None, session_id: int | None = None):
    tables()
    now = db.now()
    title = " ".join((title or "").split())[:90] or "Untitled bug"
    bid = db.run("INSERT INTO qa_bugs(title, body, reporter_id, reporters, source, ticket_id, link, origin, created, "
                 "updated, state_at, session_id) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", title, (body or "")[:3500],
                 reporter, json.dumps([reporter] if reporter else []), source, ticket_id, link, origin, now, now, now,
                 session_id)
    log(bid, f"logged from {SOURCES.get(source, source)}", by or reporter)
    return get(bid)


def set_thread(bid: int, thread_id: int, card_id: int | None) -> None:
    _set(bid, thread_id=thread_id, card_id=card_id)


# ---------- testers ----------
def vote(bid: int, uid: int, yes: bool) -> tuple[str | None, str | None]:
    """I can reproduce (yes) / Can't reproduce. Returns (error, new state if it changed)."""
    r = get(bid)
    if r is None or r["state"] not in VOTING:
        return "This bug isn't open for testing.", None
    if uid in jl(r["reporters"]):
        return "You reported this one, so someone else has to test it.", None
    st = settings()
    rep, nor = [x for x in jl(r["repro"]) if x != uid], [x for x in jl(r["norepro"]) if x != uid]
    (rep if yes else nor).append(uid)
    state = r["state"]
    if rep and state == "needs_info":
        state = "new"
    if len(rep) >= st["repro_needed"] and state == "new":
        state = "reproduced"
    if not rep and len(nor) >= st["cant_limit"] and state == "new":
        state = "needs_info"
    repro_at = r["repro_at"] or (db.now() if rep else None)
    cols = {"repro": json.dumps(rep), "norepro": json.dumps(nor), "repro_at": repro_at if rep else None}
    if state != r["state"]:
        cols["state"] = state
    _set(bid, **cols)
    log(bid, "can reproduce" if yes else "can't reproduce", uid)
    return None, (state if state != r["state"] else None)


def one_press(r, uid: int, level: int) -> bool:
    """Two names already? A Senior who makes a tester's bug happen signs it with the same press. Kian and Dalz always."""
    from .crew import LEVEL, get as seat
    if level >= 99:
        return True
    rep = seat(r["reporter_id"]) if r["reporter_id"] else None
    return level >= LEVEL["senior"] and r["source"] == "tester" and rep is not None and rep.user_id != uid


# ---------- two testers couldn't make it happen: the one who found it is asked ----------
GAVE_UP = "Nobody could make it happen"
COPIED = ("import", "retest", "player", "oldhub")        # old bugs that were copied in: nobody is asked about them


def wants_more(r) -> bool:
    """Does the one who found this bug still have to tell us more? (Also after it closed because nobody could.)"""
    return bool(r and r["reporter_id"]) and r["source"] not in COPIED and (
        r["state"] == "needs_info" or r["state"] == "closed" and (r["note"] or "").startswith(GAVE_UP))


def asks(uid: int) -> list:
    """The bugs this person found that nobody else could make happen."""
    tables()
    return [r for r in db.q("SELECT * FROM qa_bugs WHERE state='needs_info' AND reporter_id=? ORDER BY state_at", uid) if wants_more(r)]


def more(bid: int, uid: int) -> bool:
    """They told us more: everybody tries again, also the ones it didn't happen for."""
    r = get(bid)
    if r is None or not wants_more(r) or uid not in jl(r["reporters"]):
        return False
    _set(bid, state="new", norepro="[]", note=None)
    log(bid, "told us more", uid)
    return True


def work_ref(bid: int, uid: int) -> str:
    """The name of one try in the list of finished tasks. A try after they told us more is a new one."""
    n = db.one("SELECT COUNT(*) n FROM qa_log WHERE bug_id=? AND what='told us more'", bid)["n"]
    return f"qa:{bid}:vote:{uid}" + (f":{n + 1}" if n else "")


def ask_again(bid: int, by: int, why: str) -> None:
    """The Senior sent it back: the testers try it again and say more."""
    _set(bid, state="new", repro="[]", repro_at=None)
    log(bid, f"sent back: {why}"[:300], by)


def is_exploit(r) -> bool:
    low = f"{r['title']} {r['body']}".lower()
    return any(w in low for w in EXPLOIT_WORDS)


def confirm(bid: int, severity: int, by: int, dev_item: int | None) -> None:
    _set(bid, state="devs", severity=max(1, min(4, severity)), dev_item=dev_item)
    log(bid, f"signed as {SEVERITY[max(1, min(4, severity))][:1]}, sent to the developers", by)


def sort_out(bid: int, state: str, by: int | None = None, *, dev_item: int | None = None,
             severity: int | None = None, dup_of: int | None = None, note: str | None = None, why: str = "") -> bool:
    """A bug put straight where it belongs by someone who checked it (the Dev Desk clean-up): no vote, no message.
    Only an open bug moves; returns whether it did."""
    r = get(bid)
    if r is None or r["state"] not in OPEN or state not in STATES:
        return False
    cols = {"state": state}
    if dev_item is not None:
        cols["dev_item"] = dev_item
    if severity is not None and not r["severity"]:
        cols["severity"] = max(1, min(4, severity))
    if dup_of is not None:
        cols["dup_of"] = dup_of
    if note is not None:
        cols["note"] = note
    _set(bid, **cols)
    log(bid, why or f"sorted: {STATES[state]}", by)
    return True


def join(bid: int, into: int, by: int | None = None) -> str | None:
    """Same bug as `into`, whatever open state `bid` is in (merge() is the testers' Duplicate press and only takes
    a bug that still waits for votes). Returns why not, or None when done."""
    a, b = get(bid), get(into)
    if a is None or b is None or bid == into:
        return "That isn't another QA bug."
    if a["state"] not in OPEN:
        return f"{code(bid)} is already closed."
    if b["state"] == "dup":
        return f"{code(into)} is a duplicate itself."
    if a["state"] in VOTING:
        return merge(bid, into, by)
    reps = list(dict.fromkeys(jl(b["reporters"]) + jl(a["reporters"])))
    rep = list(dict.fromkeys(jl(b["repro"]) + [x for x in jl(a["repro"]) if x not in reps]))
    _set(into, reporters=json.dumps(reps), repro=json.dumps(rep), repro_at=b["repro_at"] or a["repro_at"])
    _set(bid, state="dup", dup_of=into)
    log(bid, f"duplicate of {code(into)}", by)
    log(into, f"{code(bid)} merged in", by)
    return None


def dev_changed(item_status: str, item_id: int, reason: str | None = None) -> list[int]:
    """The Dev Desk item moved: Ready / Shipped = Fixed (QA re-tests), Won't fix = closed. Returns bug ids changed."""
    out = []
    for r in by_dev_item(item_id):
        if item_status in ("ready", "shipped") and r["state"] == "devs":
            _set(r["id"], state="fixed")
            log(r["id"], "the dev marked it fixed", None)
            out.append(r["id"])
        elif item_status == "wontfix" and r["state"] in ("devs", "fixed"):
            _set(r["id"], state="closed", note=f"Won't fix: {reason}" if reason else "Won't fix")
            log(r["id"], "the devs won't fix it", None)
            out.append(r["id"])
        elif item_status in ("new", "planned", "doing") and r["state"] == "fixed":
            _set(r["id"], state="devs")
            log(r["id"], "back with the devs", None)
            out.append(r["id"])
    return out


def verify_block(r, uid: int, level: int, dev_owner: int | None) -> str | None:
    if r is None or r["state"] != "fixed":
        return "This bug isn't waiting for a re-test."
    if level < 1:
        return "QA testers re-test fixes."
    if dev_owner and uid == dev_owner:
        return "Someone other than the dev who fixed it re-tests it."
    return None


def verify(bid: int, uid: int, works: bool) -> None:
    if works:
        _set(bid, state="verified", verified_by=uid)
        log(bid, "re-tested: fixed", uid)
    else:
        _set(bid, state="devs")
        log(bid, "re-tested: still broken", uid)


def merge(bid: int, into: int, by: int) -> str | None:
    """Duplicate: close `bid`, its reporters + testers join the original."""
    a, b = get(bid), get(into)
    if a is None or a["state"] not in VOTING:
        return "This bug isn't open."
    if b is None or bid == into:
        return "That isn't another QA bug."
    if b["state"] in ("dup",):
        return f"{code(into)} is a duplicate itself: use {code(b['dup_of'])}."
    reps = list(dict.fromkeys(jl(b["reporters"]) + jl(a["reporters"])))
    rep = list(dict.fromkeys(jl(b["repro"]) + [x for x in jl(a["repro"]) if x not in reps]))
    _set(into, reporters=json.dumps(reps), repro=json.dumps(rep),
         repro_at=b["repro_at"] or a["repro_at"])
    _set(bid, state="dup", dup_of=into)
    log(bid, f"duplicate of {code(into)}", by)
    log(into, f"{code(bid)} merged in", by)
    return None


def same_open(bid: int) -> int | None:
    """An older open bug with the same title (a hint for testers; merging stays a person's Duplicate press)."""
    from .devboard import same_request
    r = get(bid)
    if r is None:
        return None
    for o in db.q("SELECT id, title FROM qa_bugs WHERE id<? AND state IN ('new','reproduced','devs','fixed',"
                  "'needs_info') ORDER BY id", bid):
        if same_request(o["title"], r["title"]):
            return o["id"]
    return None


def stale_needs_info(now: float) -> list[int]:
    tables()
    cut = now - settings()["needs_info_days"] * 86400
    return [r["id"] for r in db.q("SELECT id FROM qa_bugs WHERE state='needs_info' AND state_at<?", cut)]


def close(bid: int, note: str, by: int | None = None) -> None:
    _set(bid, state="closed", note=note)
    log(bid, f"closed: {note}", by)


def counts() -> dict[str, int]:
    tables()
    return {r["state"]: r["n"] for r in db.q("SELECT state, COUNT(*) n FROM qa_bugs GROUP BY state")}
