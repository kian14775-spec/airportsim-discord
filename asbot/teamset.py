"""Team Settings: what the Head of a department can change, inside Kian's limits.

The week is the same for everybody (3 days with a finished task, 15 messages), so nobody can change that here.
Sections (per department: qa / support / media):
- training  how many days it takes, how many tasks they watch and do first, and up to 8 steps of your own
- quiz      up to 10 questions with 2-4 answers; a Trainee takes it on My Desk
- hiring    the questions on page 2 of the form
- tryout    the 3 small tasks somebody does before they join, and what a good answer looks like
- pen       made-up cases for the test to become Senior, until there are enough real ones
- chapter   your own words at the end of the department's handbook page (120 words at most)
- welcome   one line in the first message a new person gets (25 words at most)
Every change is logged, and /undo works. Rules + tables; cogs/teamsettings.py does Discord.
The try-out, the quiz and the cases live in the database only: this code is public.
"""
from __future__ import annotations

import json

from . import crew, db

TEAMS = ("qa", "support", "media")
SECTIONS = {"training": "Training", "quiz": "Quiz", "hiring": "Hiring questions", "tryout": "Try-out",
            "pen": "Cases for the Senior test", "chapter": "Your words in the handbook", "welcome": "Welcome line"}

# the week: the same for everyone below Head (Heads have no message goal)
WEEK = {"active_days": 3, "chats": 15}
LEAD_WEEK = {"active_days": 3}
COUNTERS = {"active_days": "Days with a finished task", "chats": "Messages in the main server"}

STEPS = {"qa": ["Do one full test round, all 10 points",
                "Write one bug so clearly that your buddy can make it happen",
                "Test one thing on a phone, or with someone who has one"],
         "support": ["Answer 3 questions in the main chat", "Write one Help Center answer together with your buddy",
                     "Answer 5 ideas, one friendly line each"],
         "media": ["Write the patch notes of the last update in 5 lines", "Make one clip or picture",
                   "Look at one real channel and say: yes or no, and why"]}
DEFAULT_TRAINING = {"days": 14, "shadow": 2, "solo": 3, "steps": []}
MAX_STEPS, MAX_QUESTIONS, CHAPTER_WORDS, WELCOME_WORDS = 8, 10, 120, 25

SCHEMA = """
CREATE TABLE IF NOT EXISTS team_settings (team TEXT NOT NULL, key TEXT NOT NULL, value TEXT NOT NULL,
    set_by INTEGER NOT NULL, at REAL NOT NULL, PRIMARY KEY(team, key));
CREATE TABLE IF NOT EXISTS settings_log (id INTEGER PRIMARY KEY AUTOINCREMENT, team TEXT NOT NULL, key TEXT NOT NULL,
    old TEXT, new TEXT, by_id INTEGER NOT NULL, at REAL NOT NULL, starts TEXT, undone REAL, undone_by INTEGER);
CREATE TABLE IF NOT EXISTS chat_count (msg_id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, channel_id INTEGER NOT NULL,
    at REAL NOT NULL);
"""
_ready = False


def tables() -> None:
    global _ready
    if not _ready:
        db.conn().executescript(SCHEMA)
        _ready = True


def _j(v, default=None):
    try:
        return json.loads(v) if v is not None else default
    except (TypeError, ValueError):
        return default


# ---------------- Kian's limits ----------------
def limits() -> dict:
    from .core import cfg
    lim = {"training_days": [7, 30], "shadow": [0, 5], "solo": [0, 10], "quiz_pass": [60, 100]}
    lim.update({k: v for k, v in ((cfg().get("hq") or {}).get("team_limits") or {}).items() if k in lim})
    return lim


def bounds(key: str) -> tuple[int, int]:
    lo, hi = limits()[key]
    return int(lo), int(hi)


def may_edit(uid: int, team: str, is_boss: bool) -> bool:
    """The Head of that department, Kian or a Founder."""
    if is_boss:
        return True
    s = crew.get(uid)
    return bool(s and s.status == "active" and (s.rank == "ops" or (s.rank == "head" and s.team == team)))


# ---------------- reading and saving ----------------
def get(team: str | None, key: str):
    default = {"training": {**DEFAULT_TRAINING, "steps": [{"text": t, "kind": "buddy"} for t in STEPS.get(team or "", [])]},
               "quiz": {"questions": [], "pass": 80}, "hiring": None, "tryout": {"tasks": []}, "pen": {"cases": []},
               "chapter": "", "welcome": ""}.get(key)
    if team not in TEAMS:
        return default
    tables()
    r = db.one("SELECT value FROM team_settings WHERE team=? AND key=?", team, key)
    v = _j(r["value"], None) if r else None
    if isinstance(default, dict) and isinstance(v, dict):
        return {**default, **v}
    return v if v is not None else default


def put(team: str, key: str, value, by: int) -> str | None:
    """Validate + save + log. None = done, else why not."""
    if team not in TEAMS or key not in SECTIONS:
        return "Unknown setting."
    err = validate(key, value)
    if err:
        return err
    tables()
    old = get(team, key)
    db.run("INSERT OR REPLACE INTO team_settings(team, key, value, set_by, at) VALUES(?,?,?,?,?)",
           team, key, json.dumps(value), by, db.now())
    log(team, key, old, value, by)
    return None


def words(text: str) -> int:
    return len((text or "").split())


def validate(key: str, v) -> str | None:
    if v is None:
        return None if key != "training" else "Nothing to save."
    if key == "training":
        for k, lim in (("days", "training_days"), ("shadow", "shadow"), ("solo", "solo")):
            lo, hi = bounds(lim)
            if not lo <= int(v.get(k, 0)) <= hi:
                return f"{dict(days='Days', shadow='Tasks they watch', solo='First tasks')[k]}: {lo} to {hi}."
        steps = v.get("steps") or []
        if len(steps) > MAX_STEPS:
            return f"{MAX_STEPS} steps at most."
        if any(not (st.get("text") or "").strip() for st in steps):
            return "Every step needs a short text."
    elif key == "quiz":
        qs = v.get("questions") or []
        if len(qs) > MAX_QUESTIONS:
            return f"{MAX_QUESTIONS} questions at most."
        for q in qs:
            opts = q.get("opts") or []
            if not q.get("q") or not 2 <= len(opts) <= 4 or not 0 <= int(q.get("a", -1)) < len(opts):
                return "Each question needs 2 to 4 answers, the right one first."
        lo, hi = bounds("quiz_pass")
        if not lo <= int(v.get("pass", 80)) <= hi:
            return f"To pass: {lo} to {hi}%."
    elif key == "tryout":
        ts = v.get("tasks") or []
        if not 1 <= len(ts) <= 3 or any(not t.get("q") or len(t["q"]) > 1000 for t in ts):
            return "1 to 3 tasks, 1000 letters at most each."
    elif key == "pen":
        cs = v.get("cases") or []
        if any(not c.get("body") or c.get("right") not in ("sign", "back") for c in cs):
            return "Every case needs a text, and whether it was right or wrong."
        if cs and (sum(c["right"] == "back" for c in cs) < 2 or sum(c["right"] == "sign" for c in cs) < 2 or len(cs) < 5):
            return "At least 5 cases, with 2 right and 2 wrong ones."
    elif key == "hiring":
        qs = v.get("questions") or []
        if not 1 <= len(qs) <= 5 or any(len(q.get("q", "")) > 45 for q in qs):
            return "1 to 5 questions, 45 letters at most each (Discord's limit)."
    elif key == "chapter" and words(v) > CHAPTER_WORDS:
        return f"{CHAPTER_WORDS} words at most ({words(v)} now)."
    elif key == "welcome" and words(v) > WELCOME_WORDS:
        return f"{WELCOME_WORDS} words at most ({words(v)} now)."
    return None


# ---------------- the log + Undo ----------------
def log(team: str, key: str, old, new, by: int, starts: str | None = None) -> int:
    tables()
    return db.run("INSERT INTO settings_log(team, key, old, new, by_id, at, starts) VALUES(?,?,?,?,?,?,?)",
                  team, key, json.dumps(old), json.dumps(new), by, db.now(), starts)


def history(team: str | None = None, limit: int = 15) -> list:
    tables()
    if team:
        return db.q("SELECT * FROM settings_log WHERE team=? ORDER BY id DESC LIMIT ?", team, limit)
    return db.q("SELECT * FROM settings_log ORDER BY id DESC LIMIT ?", limit)


def undo(log_id: int, by: int, now: float | None = None) -> str:
    """Put a setting back."""
    tables()
    r = db.one("SELECT * FROM settings_log WHERE id=?", log_id)
    if r is None or r["undone"]:
        return "Already undone."
    if r["key"] not in SECTIONS:
        return "That setting is gone: the week is the same for everybody now."
    db.run("INSERT OR REPLACE INTO team_settings(team, key, value, set_by, at) VALUES(?,?,?,?,?)",
           r["team"], r["key"], r["old"], by, db.now())
    db.run("UPDATE settings_log SET undone=?, undone_by=? WHERE id=?", db.now(), by, log_id)
    return "Undone."


def describe(r) -> str:
    """One line for the records."""
    new = _j(r["new"]) or {}
    if isinstance(new, dict) and "lock" in new:
        return f"{SECTIONS.get(r['key'], r['key'])}: {'locked' if new['lock'] else 'open again'}"
    if r["key"] == "week":
        return "The week (the old settings)"
    if r["key"] in ("chapter", "welcome"):
        return f"{SECTIONS[r['key']]} changed"
    if r["key"] == "quiz":
        return f"Quiz: {len(new.get('questions') or [])} questions, {new.get('pass', 80)}% to pass"
    if r["key"] == "training":
        return (f"Training: {new.get('days')} days, watch {new.get('shadow')} tasks, do {new.get('solo')}, "
                f"{len(new.get('steps') or [])} steps of your own")
    n = len(new.get("questions") or new.get("tasks") or new.get("cases") or []) if isinstance(new, dict) else 0
    return f"{SECTIONS.get(r['key'], r['key'])}: {n} now"


# ---------------- counting ----------------
CHAT_GAP_S = 120


def count_chat(msg_id: int, user_id: int, channel_id: int, at: float) -> bool:
    """A main-server message by a seated staff member. Bursts count once: 1 per 2 minutes."""
    tables()
    last = db.one("SELECT MAX(at) t FROM chat_count WHERE user_id=?", user_id)
    if last and last["t"] and at - last["t"] < CHAT_GAP_S:
        return False
    db.run("INSERT OR IGNORE INTO chat_count(msg_id, user_id, channel_id, at) VALUES(?,?,?,?)",
           msg_id, user_id, channel_id, at)
    return True


def uncount_chat(msg_id: int) -> None:
    tables()
    db.run("DELETE FROM chat_count WHERE msg_id=?", msg_id)


def _n(sql: str, *args) -> int:
    try:
        return int(db.one(sql, *args)["n"] or 0)
    except Exception:  # noqa: BLE001  (a table that isn't made yet = 0)
        return 0


def count(uid: int, key: str, a: float, b: float, week: str | None = None) -> int:
    if key == "active_days":
        return len(crew.active_days(uid, week or crew.this_week(a)))
    if key == "chats":
        tables()
        return _n("SELECT COUNT(*) n FROM chat_count WHERE user_id=? AND at>=? AND at<?", uid, a, b)
    return 0


def targets_for(uid: int, week: str = "") -> dict[str, int]:
    """This person's week: the same for everybody (a Head has no message goal)."""
    s = crew.get(uid)
    return dict(LEAD_WEEK if s and s.rank in ("head", "ops") else WEEK)


START_WEEK = "2026-W50"   # the message goal counts from Monday 2026-12-07


def applies(week: str) -> bool:
    return week >= (db.kv_get("teamset_start", START_WEEK) or START_WEEK)


def short_count(uid: int, week: str) -> int:
    """How many goals other than the days were missed that week."""
    return sum(1 for k, _l, have, need in progress(uid, week) if k != "active_days" and have < need)


def progress(uid: int, week: str) -> list[tuple[str, str, int, int]]:
    """[(key, label, have, need)] for My Desk and the week check."""
    a, b = crew.week_bounds(week)
    return [(k, COUNTERS[k], count(uid, k, a, b, week), n) for k, n in targets_for(uid, week).items() if n > 0]
