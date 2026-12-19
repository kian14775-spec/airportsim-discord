"""Records + Undo (Staff HQ v4). One place for history, and a way back for anything that removes or blocks.

- undo_log: one row per undoable action (seat removed, seat changed, warning, leave decision, setting) with what's
  needed to put it back, who did it and until when Undo works (seats 7 days, everyday actions 15 minutes).
- waits_lifted: a Head / Kian lifted a "can't apply" wait (fired 180 days, not-this-time 30 days).
- agreements: who signed which Crew Agreement version, when (the Mentor writes it).
- Records views read these plus seat_log, tower_incidents, hq_rounds and settings_log.
Pure rules + tables; cogs/records.py is the Discord side.
"""
from __future__ import annotations

import json

from . import crew, db

WINDOW = {"seat_remove": 7 * 86400, "seat_change": 7 * 86400, "warn": 30 * 86400, "leave": 15 * 60,
          "setting": 7 * 86400}
KIND_TEXT = {"seat_remove": "Seat ended", "seat_change": "Seat changed", "warn": "Note or warning",
             "leave": "Time away", "setting": "Team setting"}
WHY = {"fired": "broke the rules, can apply again after 180 days", "stepped": "left, or it didn't work out",
       "mistake": "a mistake or a test", "resigned": "left by themselves"}
TWO_NAMES = ("seat_remove", "seat_change", "warn")     # one person alone never takes these back, except who signed


def say(what: str) -> str:
    """"none -> QA Trainee" in words a person reads."""
    a, arrow, b = (what or "").partition(" -> ")
    if not arrow:
        return what or ""
    if a == "none":
        return f"joined as {b}"
    if b == "removed":
        return f"was {a}. The seat ended"
    return f"is {a} again" if b.startswith("restored") else f"went from {a} to {b}"


SCHEMA = """
CREATE TABLE IF NOT EXISTS undo_log (id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, actor INTEGER NOT NULL,
    target INTEGER, data TEXT NOT NULL, at REAL NOT NULL, until REAL NOT NULL, undone REAL, undone_by INTEGER,
    label TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS waits_lifted (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL,
    kind TEXT NOT NULL, by_id INTEGER NOT NULL, reason TEXT, at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS agreements (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL,
    version INTEGER NOT NULL, at REAL NOT NULL);
"""
MIGRATIONS = ["ALTER TABLE seat_log ADD COLUMN why TEXT"]   # fired / stepped / mistake / resigned (v4)
_ready = False


def tables() -> None:
    global _ready
    if not _ready:
        crew.tables()
        c = db.conn()
        c.executescript(SCHEMA)
        for sql in MIGRATIONS:
            try:
                c.execute(sql)
            except Exception:  # noqa: BLE001  (column already there)
                pass
        _ready = True


# ---------------- undo ----------------
def add(kind: str, actor: int, target: int | None, data: dict, label: str, now: float | None = None) -> int:
    tables()
    now = now or db.now()
    return db.run("INSERT INTO undo_log(kind, actor, target, data, at, until, label) VALUES(?,?,?,?,?,?,?)",
                  kind, actor, target, json.dumps(data), now, now + WINDOW.get(kind, 900), label[:200])


def get(uid: int):
    tables()
    return db.one("SELECT * FROM undo_log WHERE id=?", uid)


def data(r) -> dict:
    try:
        return json.loads(r["data"] or "{}")
    except (TypeError, ValueError):
        return {}


def open_for(actor: int, is_boss: bool, now: float | None = None, limit: int = 10) -> list:
    """Undoable actions: your own (Kian / Founders see everyone's)."""
    tables()
    now = now or db.now()
    if is_boss:
        return db.q("SELECT * FROM undo_log WHERE undone IS NULL AND until>? ORDER BY id DESC LIMIT ?", now, limit)
    return db.q("SELECT * FROM undo_log WHERE undone IS NULL AND until>? AND actor=? ORDER BY id DESC LIMIT ?",
                now, actor, limit)


def may_undo(r, uid: int, is_boss: bool, now: float | None = None) -> str | None:
    if r is None or r["undone"]:
        return "Already undone."
    if (now or db.now()) > r["until"]:
        return "Too late to undo this one."
    if uid == r["target"] and not is_boss:
        return "You can't undo something about yourself."
    if not (is_boss or uid == r["actor"] or r["kind"] not in TWO_NAMES and _above(uid, r["target"])):
        return "Only who signed it, or Kian and Dalz, can undo this."
    return None


def _above(uid: int, target: int | None) -> bool:
    if not target:
        return False
    s = crew.get(uid)
    if not (s and s.status == "active" and s.rank in ("head", "ops")):
        return False
    t = crew.get(target)
    return s.rank == "ops" or bool(t and t.team == s.team)


def mark_undone(rid: int, by: int) -> bool:
    return bool(db.changes("UPDATE undo_log SET undone=?, undone_by=? WHERE id=? AND undone IS NULL",
                           db.now(), by, rid))


# ---------------- seat removal: why ----------------
def set_why(seat_log_id: int, why: str) -> None:
    tables()
    db.run("UPDATE seat_log SET why=? WHERE id=?", why, seat_log_id)


def last_seat_log_id(uid: int) -> int | None:
    r = db.one("SELECT MAX(id) i FROM seat_log WHERE user_id=?", uid)
    return r["i"] if r else None


# ---------------- waits ----------------
def lift_wait(uid: int, kind: str, by: int, reason: str) -> None:
    tables()
    db.run("INSERT INTO waits_lifted(user_id, kind, by_id, reason, at) VALUES(?,?,?,?,?)", uid, kind, by,
           reason[:300], db.now())


def lifted_after(uid: int, kind: str, since: float) -> bool:
    tables()
    return db.one("SELECT 1 FROM waits_lifted WHERE user_id=? AND kind=? AND at>=?", uid, kind, since) is not None


def fired_wait(uid: int):
    """The removal that blocks applying (only Fired, and only if nobody lifted it). None = no wait."""
    tables()
    rm = db.one("SELECT at, reason, why FROM seat_log WHERE user_id=? AND what LIKE '% -> removed' "
                "ORDER BY id DESC LIMIT 1", uid)
    if rm is None:
        return None
    if rm["why"] is not None and rm["why"] != "fired":
        return None
    if lifted_after(uid, "fired", rm["at"]):
        return None
    return rm


# ---------------- agreements ----------------
def sign(uid: int, version: int, now: float | None = None) -> None:
    tables()
    db.run("INSERT INTO agreements(user_id, version, at) VALUES(?,?,?)", uid, version, now or db.now())


def signed_version(uid: int) -> int:
    tables()
    r = db.one("SELECT MAX(version) v FROM agreements WHERE user_id=?", uid)
    if r and r["v"]:
        return int(r["v"])
    return 1 if crew.agreed(uid) else 0          # agreed before v4 = version 1


def last_signed(uid: int):
    tables()
    return db.one("SELECT * FROM agreements WHERE user_id=? ORDER BY id DESC LIMIT 1", uid)


# ---------------- Records views ----------------
VIEWS = {"agreements": "Agreements", "seats": "Seats", "warnings": "Notes and warnings", "incidents": "Safety",
         "hiring": "Hiring", "settings": "Team settings", "waits": "Can apply again earlier"}


def rows(view: str, people: set[int] | None, uid: int | None = None, limit: int = 15) -> list[tuple[float, str]]:
    """[(time, one line)] newest first. people = who the viewer may see (None = everyone)."""
    tables()
    out: list[tuple[float, str]] = []

    def ok(u: int | None) -> bool:
        return (uid is None or u == uid) and (people is None or u in people)

    if view == "agreements":
        for r in db.q("SELECT * FROM agreements ORDER BY id DESC LIMIT 200"):
            if ok(r["user_id"]):
                out.append((r["at"], f"<@{r['user_id']}> signed version {r['version']}"))
    elif view in ("seats", "warnings"):
        cond = "what IN ('Note','Warning') OR what LIKE '% (removed)'" if view == "warnings" else \
            "what NOT IN ('Note','Warning') AND what NOT LIKE '% (removed)'"
        for r in db.q(f"SELECT * FROM seat_log WHERE {cond} ORDER BY id DESC LIMIT 300"):
            if ok(r["user_id"]):
                why = f" · {WHY.get(r['why'], r['why'])}" if r["why"] else ""
                what = r["what"] if view == "seats" else f"got a {r['what'].lower()}"
                out.append((r["at"], f"<@{r['user_id']}> {say(what)}{why} · by <@{r['by_id']}>"
                            + (f" · {r['reason'][:80]}" if r["reason"] else "")))
    elif view == "incidents":
        from .tower import KINDS
        try:
            for r in db.q("SELECT * FROM tower_incidents ORDER BY id DESC LIMIT 100"):
                if uid is not None and r["subject_id"] != uid:
                    continue
                name = KINDS[r["kind"]][1] if r["kind"] in KINDS else r["kind"]
                about = f": <@{r['subject_id']}>" if r["subject_id"] else ""
                who = (f" · done by <@{r['resolved_by']}>" if r["resolved_by"] else " · done by the bot"
                       if r["status"] == "resolved" else " · still open")
                note = f" · {r['note'][:60]}" if r["note"] else ""
                out.append((r["opened"], f"{name}{about}{who}{note}"))
        except Exception:  # noqa: BLE001
            pass
    elif view == "hiring":
        try:
            for r in db.q("SELECT * FROM hq_rounds ORDER BY id DESC LIMIT 30"):
                n = db.one("SELECT COUNT(*) n, SUM(state='hired') h FROM hq_apps WHERE round_id=?", r["id"])
                out.append((r["opened"], f"{crew.NAMES.get(r['team'], r['team'])} · {n['n']} sent a form, {n['h'] or 0} hired"
                            + ("" if r["state"] != "open" else " · still open")))
        except Exception:  # noqa: BLE001
            pass
    elif view == "settings":
        from . import teamset
        for r in teamset.history(None, 30):
            out.append((r["at"], f"{r['team']}: {teamset.describe(r)} · by <@{r['by_id']}>"
                        + (" · undone" if r["undone"] else "")))
    elif view == "waits":
        for r in db.q("SELECT * FROM waits_lifted ORDER BY id DESC LIMIT 50"):
            if ok(r["user_id"]):
                out.append((r["at"], f"<@{r['user_id']}> may apply again earlier · by <@{r['by_id']}> · {r['reason']}"))
    out.sort(key=lambda x: -(x[0] or 0))
    return out[:limit]


def visible_people(uid: int, is_boss: bool) -> set[int] | None:
    """Who a viewer's Records cover: Kian / Founders / Ops = everyone; a Head = their team; a Supervisor = their crew."""
    if is_boss:
        return None
    s = crew.get(uid)
    if not s or s.status != "active":
        return set()
    if s.rank == "ops":
        return None
    seats = crew.all_seats()
    if s.rank == "head":
        return {u for u, x in seats.items() if x.team == s.team}
    return {uid}
