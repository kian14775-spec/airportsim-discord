"""Fix checks: the road from the developers back to QA (pure rules + storage, no Discord). The cog is
cogs/retest.py. Kian, 2026-12-11: "when I mark a bug fixed it is forwarded to the QA side, like a proposal goes
through the ranks, so whoever hosts a test session sees exactly what has to be tested".

    A developer marks DEV-12 "Ready for update"  -> one check waits on the QA test board (To test).
    A tester presses Test fixes                   -> they hold up to 5 of the same part of the game. Nothing handed in
                                                     for 2 hours = they go back to the others.
    They hand in what they saw                    -> Tested: it waits for a Senior's signature (asbot/signoff.py).
    A Senior signs                                -> Works: the dev card says who tested and who signed, its QA bugs go
                                                     Verified. Still broken: the item goes back to the developers.
    A Senior sends it back                        -> the tester has it again, with one line what to do better.
    The game updates                              -> the check stays until someone tests it.
                                                     Nobody did within 14 days: it leaves the board as Not tested.
    An item can come round again (round 2 = it failed the first time).

An old report that already looks fixed (the Dev Desk clean-up of 2026-12-11) is a closed item with a check that
says where to test it (`place`): it is never on the developers' board unless a tester says it is still broken.

Only bugs and ideas are tested. An exploit stays private, a purchase fix and a question have nothing to test.
"""
from __future__ import annotations

import json
import re

from . import db, devboard as dv

STATES = {"wait": "To test", "tested": "Waits for a signature", "pass": "Works", "fail": "Still broken",
          "dropped": "Not tested"}
PACK = 5                         # fixes in one go
HOLD_HOURS = 2                   # nothing handed in for so long = what is left goes back on the board
LOOK_HOURS = 0.25                # the same for somebody who is no tester (Kian or Dalz having a look)
AGAIN_HOURS = 48                 # sent back by a Senior: the tester may be asleep
KINDS = ("bug", "idea")
SHOW_DAYS = 7                    # Passed / Still broken stay on the board this long
STALE_DAYS = 14                  # live in the game and never tested: off the board
TESTABLE = ("ready", "shipped")
DEVICES = ("PC", "Mobile", "Tablet", "Console")
DEFAULT_TEST = "1. Do what the report says.\n2. See if it still goes wrong."
LINE = re.compile(r"^\W*DEV[\s#-]*(\d{1,7})\b", re.I)          # a session checklist line about a fix

SCHEMA = """
CREATE TABLE IF NOT EXISTS fix_checks (id INTEGER PRIMARY KEY AUTOINCREMENT, item_id INTEGER NOT NULL,
    round INTEGER NOT NULL DEFAULT 1, state TEXT NOT NULL DEFAULT 'wait', session_id INTEGER, by_id INTEGER,
    device TEXT, note TEXT, created REAL NOT NULL, done_at REAL);
CREATE INDEX IF NOT EXISTS fix_checks_item ON fix_checks(item_id);
"""
MIGRATIONS = ["ALTER TABLE fix_checks ADD COLUMN place TEXT NOT NULL DEFAULT ''",   # where to test it, when not the usual
              "ALTER TABLE fix_checks ADD COLUMN result TEXT",                      # pass / fail, before it is signed
              "ALTER TABLE fix_checks ADD COLUMN held_by INTEGER",                  # who is testing it now
              "ALTER TABLE fix_checks ADD COLUMN held_at REAL",
              "ALTER TABLE fix_checks ADD COLUMN pack TEXT",                        # the pack it was tested in
              "ALTER TABLE fix_checks ADD COLUMN skipped TEXT NOT NULL DEFAULT '[]'",   # people who couldn't test it
              "ALTER TABLE fix_checks ADD COLUMN signed_by INTEGER"]
_ready = False


def tables() -> None:
    global _ready
    if not _ready:
        dv.tables()
        c = db.conn()
        c.executescript(SCHEMA)
        for sql in MIGRATIONS:
            try:
                c.execute(sql)
            except Exception:  # noqa: BLE001  (column already there)
                pass
        _ready = True


def get(cid: int):
    tables()
    return db.one("SELECT * FROM fix_checks WHERE id=?", cid)


# ---------- temporary testers ----------
# Somebody who only comes to test what is fixed: a QA seat without training, quiz or buddy. `/seat set`, "Tester, no training".

def set_temp(uid: int, on: bool) -> None:
    if on:
        db.kv_set(f"temp_tester:{uid}", 1)
    else:
        db.run("DELETE FROM kv WHERE key=?", f"temp_tester:{uid}")


def is_temp(uid: int) -> bool:
    return bool(db.kv_get(f"temp_tester:{uid}"))


def tested_by(uid: int) -> int:
    """How many fixes this person handed in."""
    tables()
    return db.one("SELECT COUNT(*) n FROM fix_checks WHERE by_id=?", uid)["n"]


def game() -> dict:
    """The one game where fixes are tested: {name, link, universe_id} (config/bot.yaml, hq.test_game)."""
    from .core import cfg
    return cfg()["hq"]["test_game"]


def inside(uid: int) -> bool:
    """Can this person open that game? Yes when it is public, for Kian, the Founders and the developers, and for whoever
    was let in."""
    from . import crew
    from .core import cfg
    hq = cfg().get("hq") or {}
    return bool(db.kv_get("test_game_public")) or crew.in_test_game(uid) or \
        uid in [int(x) for k in ("director", "founders", "devs") for x in hq.get(k) or []]


def door(uid: int) -> str:
    """What stands between this tester and the game: "link" (the bot doesn't know their Roblox name), "wait" (Kian or Dalz
    let them in), or "" = nothing."""
    if inside(uid) or not waiting():
        return ""
    return "wait" if db.one("SELECT 1 FROM links WHERE discord_id=?", uid) else "link"


def waiting_for(item_id: int):
    """The check of this item that still waits for a tester (None = nothing to test)."""
    tables()
    return db.one("SELECT * FROM fix_checks WHERE item_id=? AND state='wait' ORDER BY id DESC LIMIT 1", item_id)


def unsigned(item_id: int):
    """Tested, and now a Senior has to sign it."""
    tables()
    return db.one("SELECT * FROM fix_checks WHERE item_id=? AND state='tested' ORDER BY id DESC LIMIT 1", item_id)


def latest(item_id: int):
    """The last check that counts: waiting, tested, passed or failed (a dropped one says nothing)."""
    tables()
    return db.one("SELECT * FROM fix_checks WHERE item_id=? AND state!='dropped' ORDER BY id DESC LIMIT 1", item_id)


def wanted(item) -> bool:
    return item is not None and item["kind"] in KINDS


def fixed_by(item) -> int | None:
    """Who fixed it: its owner, else whoever pressed Ready for update."""
    if item["owner"]:
        return item["owner"]
    for h in reversed(dv.jl(item["history"])):
        if str(h.get("what", "")).startswith(f"status {dv.STATUSES['ready']}") and h.get("by"):
            return h["by"]
    return None


def ready_since(item) -> float:
    """When the item last became Ready for update (0 = too long ago to know)."""
    for h in reversed(dv.jl(item["history"])):
        if str(h.get("what", "")).startswith(f"status {dv.STATUSES['ready']}"):
            return float(h.get("at") or 0)
    return 0.0


def open_check(item_id: int, place: str = ""):
    """A check that waits for a tester (the one that already waits, else a new one). `place` = where to test it
    when that is not what the item's status says (an old report that looks fixed: "the test build")."""
    tables()
    cur = waiting_for(item_id) or unsigned(item_id)
    if cur is not None:
        return cur
    n = db.one("SELECT COUNT(*) n FROM fix_checks WHERE item_id=? AND state!='dropped'", item_id)["n"]
    return get(db.run("INSERT INTO fix_checks(item_id, round, created, place) VALUES(?,?,?,?)", item_id, n + 1,
                      db.now(), (place or "")[:80]))


def on_status(item_id: int) -> str | None:
    """Something on the dev item changed. Ready (and not tested since it became Ready) = a check starts waiting.
    Back with the developers, or Won't fix = the waiting check is dropped. Shipped changes nothing: it is still
    tested. Safe to call on every change. Returns "new", "dropped" or None."""
    tables()
    item = dv.get(item_id)
    if item is None:
        return None
    cur = waiting_for(item_id) or unsigned(item_id)
    if item["status"] == "ready":
        last = latest(item_id)
        done = last is not None and last["state"] == "pass" and (last["done_at"] or 0) >= ready_since(item)
        if cur is None and wanted(item) and not done:
            open_check(item_id)
            return "new"
    elif item["status"] in ("new", "planned", "doing", "wontfix") and cur is not None:
        db.run("UPDATE fix_checks SET state='dropped', note=?, done_at=? WHERE id=?",
               "Won't fix" if item["status"] == "wontfix" else "Back with the developers", db.now(), cur["id"])
        return "dropped"
    return None


def block(item, uid: int, level: int, strict: bool = True) -> str | None:
    """Why this person can't give a verdict on this fix (None = they can). level: crew level, 99 = Director / dev.
    strict=False: from a QA bug card, where a fix from before the test board has no check yet (record makes it)."""
    if item is not None and item["status"] in TESTABLE and unsigned(item["id"]) is not None:
        return "Somebody tested this one already. A Senior signs it now."
    if item is None or item["status"] not in TESTABLE or (strict and waiting_for(item["id"]) is None):
        return "This fix isn't waiting for a test (any more)."
    if level < 1:
        return "QA testers test fixes."
    if fixed_by(item) == uid:
        return "You fixed this one, so someone else tests it."
    return None


def record(item_id: int, uid: int, passed: bool, note: str = "", device: str = "", session_id: int | None = None):
    """What a tester saw. Returns the check: it waits for a Senior's signature now. (A fix tested from its QA bug card
    before it had a check gets one.)"""
    tables()
    cur = open_check(item_id)
    db.run("UPDATE fix_checks SET state='tested', result=?, by_id=?, note=?, device=?, done_at=?, held_by=NULL, "
           "pack=COALESCE(pack, ?), session_id=COALESCE(?, session_id) WHERE id=?", "pass" if passed else "fail", uid,
           " ".join((note or "").split())[:300], device if device in DEVICES else "", db.now(), f"one:{cur['id']}",
           session_id, cur["id"])
    db.run("UPDATE fix_checks SET held_at=MAX(held_at, ?) WHERE held_by=? AND state='wait'", db.now(), uid)   # still busy: the clock starts again
    return get(cur["id"])


def finish(cid: int, by: int):
    """A Senior signed: now the result counts. Returns the check."""
    db.run("UPDATE fix_checks SET state=result, signed_by=?, done_at=? WHERE id=? AND state='tested'", by, db.now(), cid)
    return get(cid)


def again(cid: int, to: int | None) -> None:
    """Sent back: the tester has it again (to=None: it was empty, so anybody else may take it)."""
    c = get(cid)
    if c is None or c["state"] != "tested":
        return
    skipped = dv.jl(c["skipped"]) + ([c["by_id"]] if to is None else [])
    db.run("UPDATE fix_checks SET state='wait', result=NULL, by_id=NULL, held_by=?, held_at=?, pack=?, skipped=? "
           "WHERE id=?", to, db.now() + (AGAIN_HOURS - HOLD_HOURS) * 3600, c["pack"] if to else None, json.dumps(sorted(set(skipped))), cid)


# ---------- a pack: up to 5 fixes that belong together ----------
def held(uid: int) -> list:
    """What this person still has to test: (check, item), in the order of their card."""
    tables()
    return _pairs(db.q("SELECT * FROM fix_checks WHERE held_by=? AND state='wait' ORDER BY id", uid))


def pack_of(uid: int, pack: str) -> list:
    """Every fix of one pack of this person: still to do and handed in."""
    tables()
    return _pairs(db.q("SELECT * FROM fix_checks WHERE pack=? AND (held_by=? OR by_id=?) ORDER BY id", pack, uid, uid))


def free_for(uid: int, level: int) -> list:
    """The fixes this person can take now: nobody else holds them, they didn't say they can't test it, and they can open
    the game it is in."""
    if not inside(uid):
        return []
    return [p for p in waiting() if p[0]["held_by"] in (None, uid) and uid not in dv.jl(p[0]["skipped"])
            and block(p[1], uid, level) is None]


def why_nothing(uid: int, level: int) -> str:
    """Why this person gets no fix to test right now."""
    if not inside(uid) and any(block(i, uid, level) is None for _c, i in waiting()):
        return f"The fixes are in **{game()['name']}**, our private test game. Kian or Dalz let you in first. The bot asked them, and sends you a DM when it's open."
    return "No fix waits for you right now. New ones show up by themselves."


def take_pack(uid: int, level: int, only: int | None = None, session_id: int | None = None) -> list:
    """Hold the next pack (what they already hold comes first). The worst fix decides, the others are about the same
    part of the game. `only` = just this one dev item. In a test session: its own list first."""
    mine = held(uid)
    if mine and only is None:
        return mine
    free = [p for p in free_for(uid, level) if p[0]["held_by"] is None or p[1]["id"] == only]
    if only is not None:
        free = [p for p in free if p[1]["id"] == only]
    if session_id:
        free.sort(key=lambda p: p[0]["session_id"] != session_id)
    if not free:
        return mine
    c0, i0 = free[0]
    key = dv.area_of(i0)
    got = [p for p in free if dv.area_of(p[1]) == key][:PACK]
    name = f"{uid}:{int(db.now())}:{c0['id']}"
    for c, _i in got:
        db.run("UPDATE fix_checks SET held_by=?, held_at=?, pack=? WHERE id=? AND state='wait'", uid, db.now(), name, c["id"])
    return held(uid)


def cant(item_id: int, uid: int) -> None:
    """They couldn't test it (no such phone, can't find it): back on the board, and not shown to them again."""
    c = waiting_for(item_id)
    if c is not None:
        db.run("UPDATE fix_checks SET held_by=NULL, held_at=NULL, pack=NULL, skipped=? WHERE id=?",
               json.dumps(sorted(set(dv.jl(c["skipped"]) + [uid]))), c["id"])


def let_go(uid: int) -> int:
    """Give back what this person holds (they stop, go away or leave)."""
    tables()
    return db.changes("UPDATE fix_checks SET held_by=NULL, held_at=NULL, pack=NULL WHERE held_by=? AND state='wait'", uid)


def pack_counts(uid: int, pack: str | None) -> bool:
    """The pack is a finished task: at least one fix of it got a result."""
    return bool(pack) and any(c["state"] != "wait" for c, _ in pack_of(uid, pack))


def to_sign() -> int:
    tables()
    return db.one("SELECT COUNT(*) n FROM fix_checks WHERE state='tested'")["n"]


# ---------- test sessions ----------
def take(item_ids: list[int], session_id: int) -> list[int]:
    """A planned test session puts these fixes on its checklist. Returns the ones it got (still waiting, free)."""
    tables()
    got = []
    for iid in dict.fromkeys(item_ids):
        cur = waiting_for(iid)
        if cur is not None and cur["session_id"] in (None, session_id):
            db.run("UPDATE fix_checks SET session_id=? WHERE id=?", session_id, cur["id"])
            got.append(iid)
    return got


def release(session_id: int) -> int:
    """The session ended or was cancelled: what it did not test goes back to To test."""
    tables()
    return db.changes("UPDATE fix_checks SET session_id=NULL WHERE session_id=? AND state='wait'", session_id)


def checklist(limit: int = 900, most: int = 12) -> list[str]:
    """Lines for a new test session's checklist: the fixes that wait and are on no session's list yet."""
    out, size = [], 0
    for _c, item in waiting(free_only=True):
        ln = f"{dv.code(item['id'])} {item['title']}"[:100]
        if len(out) >= most or size + len(ln) + 1 > limit:
            break
        out.append(ln)
        size += len(ln) + 1
    return out


def ids_in(lines) -> list[int]:
    """The dev items a checklist names ("DEV-12 Cargo door won't close" -> 12)."""
    out = []
    for ln in lines or []:
        m = LINE.match(str(ln))
        if m and int(m.group(1)) not in out:
            out.append(int(m.group(1)))
    return out


def mark_line(line: str, session_id: int) -> str:
    """A checklist line of a session with its result behind it, once that fix has been tested."""
    m = LINE.match(line)
    if not m:
        return line
    tables()
    c = db.one("SELECT * FROM fix_checks WHERE item_id=? AND session_id=? AND state IN ('pass','fail') "
               "ORDER BY id DESC LIMIT 1", int(m.group(1)), session_id)
    if c is None:
        return line
    return f"~~{line}~~ **{'works' if c['state'] == 'pass' else 'still broken'}**"


def testers(session_id: int) -> list[int]:
    """Who gave a verdict on one of this session's fixes."""
    tables()
    return [r["by_id"] for r in db.q("SELECT DISTINCT by_id FROM fix_checks WHERE session_id=? AND by_id IS NOT NULL "
                                     "AND state IN ('pass','fail')", session_id)]


def of_session(session_id: int) -> list:
    """Every check a session had on its list, tested or not: (check, item) pairs."""
    tables()
    return _pairs(db.q("SELECT * FROM fix_checks WHERE session_id=? AND state!='dropped' ORDER BY id", session_id))


# ---------- the board ----------
def _pairs(rows) -> list:
    out = []
    for c in rows:
        item = dv.get(c["item_id"])
        if item is not None:
            out.append((c, item))
    return out


def let_late(now: float | None = None) -> int:
    """Taken and not handed in in time: back on the board for the others. Returns how many."""
    from . import crew
    tables()
    now, n = now or db.now(), 0
    for r in db.q("SELECT id, held_by, held_at FROM fix_checks WHERE state='wait' AND held_by IS NOT NULL"):
        s = crew.get(r["held_by"])
        hours = HOLD_HOURS if s and s.status == "active" and s.team == "qa" else LOOK_HOURS
        if (r["held_at"] or 0) < now - hours * 3600:
            n += db.changes("UPDATE fix_checks SET held_by=NULL, held_at=NULL, pack=NULL WHERE id=? AND state='wait'", r["id"])
    return n


def waiting(free_only: bool = False) -> list:
    """(check, item) for everything that waits for a tester: the most urgent first, the oldest first."""
    let_late()
    rows = db.q("SELECT * FROM fix_checks WHERE state='wait'" + (" AND session_id IS NULL" if free_only else "")
                + " ORDER BY id")
    return sorted(_pairs(rows), key=lambda p: (p[1]["priority"], p[0]["created"]))


def board(now: float | None = None) -> dict:
    """The columns of the QA test board, as (check, item) pairs: to test, being tested, waits for a signature, done."""
    now = now or db.now()
    since = now - SHOW_DAYS * 86400
    wait = waiting()
    sign = _pairs(db.q("SELECT * FROM fix_checks WHERE state='tested' ORDER BY done_at"))
    done = _pairs(db.q("SELECT * FROM fix_checks WHERE state IN ('pass','fail') AND done_at>=? ORDER BY done_at DESC",
                       since))
    return {"wait": [p for p in wait if p[0]["held_by"] is None],
            "now": [p for p in wait if p[0]["held_by"] is not None],
            "sign": sign,
            "session": [p for p in wait if p[0]["session_id"] is not None],
            "pass": [p for p in done if p[0]["state"] == "pass"],
            "fail": [p for p in done if p[0]["state"] == "fail"]}


def last_fail(item_id: int):
    """The last test this item failed (its tester's words help the next tester)."""
    tables()
    return db.one("SELECT * FROM fix_checks WHERE item_id=? AND state='fail' ORDER BY id DESC LIMIT 1", item_id)


def sweep(now: float | None = None) -> list[int]:
    """Housekeeping: a fix that is live for 14 days and nobody tested leaves the board; so does a check whose
    item is gone or no longer fixed. Returns the item ids dropped."""
    tables()
    now = now or db.now()
    out = []
    for c in db.q("SELECT * FROM fix_checks WHERE state='wait'"):
        item = dv.get(c["item_id"])
        stale = item is not None and item["status"] == "shipped" and item["shipped_at"] and not c["place"] \
            and now - item["shipped_at"] > STALE_DAYS * 86400
        if item is None or item["status"] not in TESTABLE or stale:
            db.run("UPDATE fix_checks SET state='dropped', note=?, done_at=? WHERE id=?",
                   f"Not tested in {STALE_DAYS} days" if stale else "No longer waiting", now, c["id"])
            out.append(c["item_id"])
    return out


def line(item_id: int) -> str:
    """One line about QA for the dev card and the brief ("" = QA has nothing to do with this item)."""
    c = latest(item_id)
    if c is None:
        return ""
    if c["state"] == "wait":
        return (f"On the checklist of test session #{c['session_id']}." if c["session_id"]
                else f"<@{c['held_by']}> is testing it now." if c["held_by"] else "Waiting for a QA test.")
    who = f"<@{c['by_id']}>" if c["by_id"] else "a tester"
    on = f" on {c['device']}" if c["device"] else ""
    if c["state"] == "tested":
        return (f"{who} tested it{on}: {'it works' if c['result'] == 'pass' else 'still broken'}. "
                "Waiting for a Senior's signature.")
    signed = f" Signed by <@{c['signed_by']}>." if c["signed_by"] else ""
    if c["state"] == "pass":
        return (f"Tested by {who}{on}, <t:{int(c['done_at'])}:d>: it works." + (f" “{c['note']}”" if c["note"] else "")
                + signed)
    return f"Still broken, says {who}{on}: {c['note'] or 'no note'}{signed}"


def tested(item_id: int) -> bool:
    c = latest(item_id)
    return c is not None and c["state"] == "pass"


def counts() -> dict:
    tables()
    out = {"wait": 0, "tested": 0, "pass": 0, "fail": 0}
    for r in db.q("SELECT state, COUNT(*) n FROM fix_checks WHERE state IN ('wait','tested','pass','fail') GROUP BY state"):
        out[r["state"]] = r["n"]
    return out


def ready_split() -> tuple[int, int]:
    """Of the items Ready for update: (tested by QA, still waiting for a test)."""
    rows = [r for r in dv.open_items() if r["status"] == "ready"]
    ok = sum(1 for r in rows if tested(r["id"]))
    wait = sum(1 for r in rows if waiting_for(r["id"]) is not None)
    return ok, wait
