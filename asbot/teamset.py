"""Team Settings (Staff HQ v4): a locked core Kian controls, and each team's Head tunes inside his limits.

Like a private-server settings panel in a game: the rules of the server stay, the owner picks the numbers.

Sections (per team: qa / support / media):
- week      what the bot counts for "your week" + the number (history by ISO week: a change starts NEXT Monday,
            so nobody fails a week because the rules moved under them)
- training  training length, how many shadow / solo tasks, and up to 8 of the Head's own steps
            (kind "count" = the bot counts it, kind "buddy" = the buddy ticks it)
- quiz      up to 10 questions with 2-4 options; trainees take it in DMs (asbot/cogs/mentor.py)
- promo     green weeks needed for Junior -> Senior
- hiring    page-2 questions of the hiring form (hiring.py reads these first)
- chapter   the Head's own words at the end of the team's handbook chapter (max 120 words)
- welcome   one line from the Head in the Mentor's welcome DM (max 25 words)
Rules: team-wide only (no per-person rules), Kian's limits (config hq.team_limits), Kian can lock any setting,
every change is logged (Records > Settings) with Undo. Pure rules + tables; cogs/teamset.py is the Discord side.
"""
from __future__ import annotations

import json

from . import crew, db

TEAMS = ("qa", "support", "media")
SECTIONS = {"week": "Your week", "training": "Training", "quiz": "Quiz", "promo": "Promotion",
            "hiring": "Hiring questions", "chapter": "Team chapter", "welcome": "Welcome line"}

# What the bot can count. key -> (label, short hint, teams that may use it)
COUNTERS = {
    "active_days": ("Active days", "days with real work, Mon-Sun UTC", TEAMS),
    "chats": ("Main-server chats", "1 counts per 2 minutes, deleted ones don't", TEAMS),
    "tickets": ("Tickets or reports handled", "closed well, or a report decided", ("support",)),
    "incidents": ("Incidents resolved", "Control Tower", ("support",)),
    "qa_actions": ("Bugs logged, tested or re-checked", "a bug you logged, a bug you tried with a note, a fix you "
                   "checked", ("qa",)),
    "sessions": ("Test sessions", "on the roll call while live; only weeks with a session", ("qa",)),
    "submissions": ("Content submissions", "clips, posts, ideas sent on the content desk", ("media",)),
    "missions": ("Missions done", "missions with proof checked", TEAMS),
}
WORK_COUNTERS = {"tickets", "incidents", "qa_actions", "submissions"}   # skipped in a quiet week (little work came in)

DEFAULT_WEEK = {"support": {"active_days": 3, "chats": 15, "tickets": 3},
                "qa": {"active_days": 3, "chats": 15, "qa_actions": 2, "sessions": 1},
                "media": {"active_days": 2, "chats": 15, "submissions": 1}}
LEAD_WEEK = {"active_days": 3}                      # Heads and the Ops Manager
DEFAULT_TRAINING = {"days": 14, "shadow": 2, "solo": 3, "steps": []}
DEFAULT_PROMO = {"senior_green": 6}
MAX_STEPS, MAX_QUESTIONS, CHAPTER_WORDS, WELCOME_WORDS = 8, 10, 120, 25

SCHEMA = """
CREATE TABLE IF NOT EXISTS team_week (team TEXT NOT NULL, week_from TEXT NOT NULL, value TEXT NOT NULL,
    set_by INTEGER NOT NULL, at REAL NOT NULL, announced INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(team, week_from));
CREATE TABLE IF NOT EXISTS team_settings (team TEXT NOT NULL, key TEXT NOT NULL, value TEXT NOT NULL,
    set_by INTEGER NOT NULL, at REAL NOT NULL, PRIMARY KEY(team, key));
CREATE TABLE IF NOT EXISTS settings_log (id INTEGER PRIMARY KEY AUTOINCREMENT, team TEXT NOT NULL, key TEXT NOT NULL,
    old TEXT, new TEXT, by_id INTEGER NOT NULL, at REAL NOT NULL, starts TEXT, undone REAL, undone_by INTEGER);
CREATE TABLE IF NOT EXISTS team_locks (team TEXT NOT NULL, key TEXT NOT NULL, by_id INTEGER NOT NULL, at REAL NOT NULL,
    PRIMARY KEY(team, key));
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


# ---------------- Kian's limits (the locked core) ----------------
def limits() -> dict:
    from .core import cfg
    lim = {"active_days": [2, 5], "chats": [0, 50], "other": [0, 20], "training_days": [7, 30], "shadow": [0, 5],
           "solo": [0, 10], "senior_green": [4, 8], "quiz_pass": [60, 100]}
    lim.update(((cfg().get("hq") or {}).get("team_limits") or {}))
    return lim


def bounds(key: str) -> tuple[int, int]:
    lo, hi = limits().get(key, limits()["other"])
    return int(lo), int(hi)


def locked(team: str, key: str) -> bool:
    tables()
    return db.one("SELECT 1 FROM team_locks WHERE team=? AND key=?", team, key) is not None


def set_lock(team: str, key: str, by: int, on: bool) -> None:
    tables()
    if on:
        db.run("INSERT OR REPLACE INTO team_locks(team, key, by_id, at) VALUES(?,?,?,?)", team, key, by, db.now())
    else:
        db.run("DELETE FROM team_locks WHERE team=? AND key=?", team, key)


def may_edit(uid: int, team: str, is_boss: bool) -> bool:
    """The team's Head, the Ops Manager, or Kian / the Founders. Supervisors can look, not change."""
    if is_boss:
        return True
    s = crew.get(uid)
    return bool(s and s.status == "active" and (s.rank == "ops" or (s.rank == "head" and s.team == team)))


def may_view(uid: int, team: str, is_boss: bool) -> bool:
    if may_edit(uid, team, is_boss):
        return True
    s = crew.get(uid)
    return bool(s and s.status == "active" and s.team == team and s.rank == "supervisor")


# ---------------- weeks ----------------
def next_week(now: float | None = None) -> str:
    return crew.this_week((now or db.now()) + 7 * 86400)


def week_targets(team: str | None, week: str) -> dict[str, int]:
    """The numbers in force for that ISO week (the latest change that started on or before it)."""
    if team not in TEAMS:
        return dict(LEAD_WEEK)
    tables()
    r = db.one("SELECT value FROM team_week WHERE team=? AND week_from<=? ORDER BY week_from DESC LIMIT 1", team, week)
    v = _j(r["value"], None) if r else None
    return {k: int(n) for k, n in (v if isinstance(v, dict) else DEFAULT_WEEK[team]).items() if k in COUNTERS}


def pending_week(team: str, now: float | None = None) -> tuple[str, dict] | None:
    """(week_from, values) of a change that starts later, if any."""
    tables()
    r = db.one("SELECT week_from, value FROM team_week WHERE team=? AND week_from>? ORDER BY week_from LIMIT 1",
               team, crew.this_week(now or db.now()))
    return (r["week_from"], _j(r["value"], {})) if r else None


def set_week_value(team: str, key: str, value: int, by: int, now: float | None = None) -> str | None:
    """Stage a change (starts next Monday). None = done, else why not."""
    if key not in COUNTERS or team not in COUNTERS[key][2]:
        return "That can't be counted for this team."
    if locked(team, "week"):
        return "Kian locked this setting."
    lo, hi = bounds(key if key in ("active_days", "chats") else "other")
    if not lo <= value <= hi:
        return f"{COUNTERS[key][0]} must be {lo}-{hi} (Kian's limit)."
    now = now or db.now()
    nw = next_week(now)
    pend = pending_week(team, now)
    base = dict(pend[1]) if pend else week_targets(team, crew.this_week(now))
    old = base.get(key, 0)
    if value == 0 and key != "active_days":
        base.pop(key, None)
    else:
        base[key] = value
    if base == week_targets(team, crew.this_week(now)):           # back to what's in force: nothing pending
        db.run("DELETE FROM team_week WHERE team=? AND week_from=?", team, nw)
    else:
        db.run("INSERT OR REPLACE INTO team_week(team, week_from, value, set_by, at) VALUES(?,?,?,?,?)",
               team, nw, json.dumps(base), by, now)
    log(team, "week", {key: old}, {key: value}, by, starts=nw)
    return None


def cancel_pending_week(team: str, by: int, now: float | None = None) -> bool:
    tables()
    pend = pending_week(team, now)
    if not pend:
        return False
    db.run("DELETE FROM team_week WHERE team=? AND week_from=?", team, pend[0])
    log(team, "week", pend[1], None, by, starts=pend[0])
    return True


def due_announcements(now: float | None = None) -> list:
    """Week changes that started this week and weren't posted in #staff-news yet."""
    tables()
    wk = crew.this_week(now or db.now())
    return db.q("SELECT * FROM team_week WHERE week_from<=? AND announced=0", wk)


def mark_announced(team: str, week_from: str) -> None:
    db.run("UPDATE team_week SET announced=1 WHERE team=? AND week_from=?", team, week_from)


# ---------------- other sections (apply at once) ----------------
def get(team: str | None, key: str):
    default = {"training": DEFAULT_TRAINING, "promo": DEFAULT_PROMO, "quiz": {"questions": [], "pass": 80},
               "hiring": None, "chapter": "", "welcome": ""}.get(key)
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
    if team not in TEAMS or key not in SECTIONS or key == "week":
        return "Unknown setting."
    if locked(team, key):
        return "Kian locked this setting."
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
        return None if key in ("hiring", "chapter", "welcome", "quiz") else "Nothing to save."
    if key == "training":
        for k, lim in (("days", "training_days"), ("shadow", "shadow"), ("solo", "solo")):
            lo, hi = bounds(lim)
            if not lo <= int(v.get(k, 0)) <= hi:
                return f"Training {k} must be {lo}-{hi} (Kian's limit)."
        steps = v.get("steps") or []
        if len(steps) > MAX_STEPS:
            return f"Max {MAX_STEPS} steps of your own."
        for st in steps:
            if not (st.get("text") or "").strip():
                return "Every step needs a short text."
            if st.get("kind") == "count" and (st.get("what") not in COUNTERS or int(st.get("n", 0)) < 1):
                return "A counted step needs something the bot counts and a number."
    elif key == "quiz":
        qs = v.get("questions") or []
        if len(qs) > MAX_QUESTIONS:
            return f"Max {MAX_QUESTIONS} questions."
        for q in qs:
            opts = q.get("opts") or []
            if not q.get("q") or not 2 <= len(opts) <= 4 or not 0 <= int(q.get("a", -1)) < len(opts):
                return "Each question needs 2-4 answers and the right one marked."
        lo, hi = bounds("quiz_pass")
        if not lo <= int(v.get("pass", 80)) <= hi:
            return f"Pass mark must be {lo}-{hi}%."
    elif key == "promo":
        lo, hi = bounds("senior_green")
        if not lo <= int(v.get("senior_green", 6)) <= hi:
            return f"Green weeks must be {lo}-{hi} (Kian's limit)."
    elif key == "hiring":
        qs = v.get("questions") or []
        if not 1 <= len(qs) <= 5 or any(len(q.get("q", "")) > 45 for q in qs):
            return "1-5 questions, each up to 45 characters (Discord's form limit)."
    elif key == "chapter" and words(v) > CHAPTER_WORDS:
        return f"Max {CHAPTER_WORDS} words ({words(v)} now)."
    elif key == "welcome" and words(v) > WELCOME_WORDS:
        return f"Max {WELCOME_WORDS} words ({words(v)} now)."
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
    """Put a setting back. A week change that hasn't started is simply dropped; one in force changes back from
    next Monday (same rule as any change)."""
    tables()
    r = db.one("SELECT * FROM settings_log WHERE id=?", log_id)
    if r is None or r["undone"]:
        return "Already undone."
    old, new = _j(r["old"]), _j(r["new"])
    if r["key"] == "week":
        if new is None:
            return "That was a cancel; set the numbers again instead."
        for k, v in (old or {}).items():
            err = set_week_value(r["team"], k, int(v or 0), by, now)
            if err:
                return err
    else:
        if locked(r["team"], r["key"]):
            return "Kian locked this setting."
        db.run("INSERT OR REPLACE INTO team_settings(team, key, value, set_by, at) VALUES(?,?,?,?,?)",
               r["team"], r["key"], json.dumps(old), by, db.now())
    db.run("UPDATE settings_log SET undone=?, undone_by=? WHERE id=?", db.now(), by, log_id)
    return "Undone."


def describe(r) -> str:
    """One line for Records / #staff-news."""
    old, new = _j(r["old"]), _j(r["new"])
    if r["key"] == "week":
        day = f"<t:{int(crew.week_bounds(r['starts'])[0])}:D>" if r["starts"] else "next Monday"   # the Monday, not "2026-W51"
        if new is None:
            return f"Your week: the change planned for {day} is cancelled"
        k = next(iter(new))
        return f"Your week: {COUNTERS[k][0]} {(old or {}).get(k, 0)} → {new[k]}, starting {day}"
    if r["key"] in ("chapter", "welcome"):
        return f"{SECTIONS[r['key']]} changed ({words(new)} words)"
    if r["key"] == "quiz":
        return f"Quiz: {len((new or {}).get('questions') or [])} questions, pass {(new or {}).get('pass', 80)}%"
    if r["key"] == "training":
        n = new or {}
        return (f"Training: {n.get('days')} days to finish, {n.get('shadow')} tasks watched with the buddy, "
                f"{n.get('solo')} tasks done alone, {len(n.get('steps') or [])} team steps")
    if r["key"] == "promo":
        return f"Promotion: {(new or {}).get('senior_green')} green weeks for Senior"
    if r["key"] == "hiring":
        return f"Hiring: {len((new or {}).get('questions') or [])} questions on page 2"
    return SECTIONS.get(r["key"], r["key"])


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


def session_week(team: str, week: str) -> bool:
    """Was there a live test session that week? (the sessions target only counts then)"""
    a, b = crew.week_bounds(week)
    return _n("SELECT COUNT(*) n FROM qa_sessions WHERE start>=? AND start<? AND state IN ('live','ended')", a, b) > 0


def count(uid: int, key: str, a: float, b: float, week: str | None = None) -> int:
    if key == "active_days":
        return len(crew.active_days(uid, week or crew.this_week(a)))
    if key == "chats":
        tables()
        return _n("SELECT COUNT(*) n FROM chat_count WHERE user_id=? AND at>=? AND at<?", uid, a, b)
    if key == "tickets":
        return (_n("SELECT COUNT(*) n FROM duty_points WHERE user_id=? AND at>=? AND at<? AND kind IN "
                   "('ticket_closed','ticket_rescue')", uid, a, b)
                + _n("SELECT COUNT(*) n FROM hq_work WHERE user_id=? AND at>=? AND at<? AND kind='report_note'",
                     uid, a, b))
    sql = {"incidents": "kind='incident'", "submissions": "kind='media_submitted'", "missions": "kind='mission'",
           "qa_actions": "kind='qa' AND ref NOT LIKE 'qasession:%'",
           "sessions": "kind='qa' AND ref LIKE 'qasession:%:here:%'"}.get(key)
    if not sql:
        return 0
    return _n(f"SELECT COUNT(*) n FROM hq_work WHERE user_id=? AND at>=? AND at<? AND {sql}", uid, a, b)


def targets_for(uid: int, week: str) -> dict[str, int]:
    """This person's numbers for that week: their team's (Heads / Ops: active days only), quiet weeks lighter."""
    s = crew.get(uid)
    team = s.team if s else None
    t = dict(LEAD_WEEK) if (s and s.rank in ("head", "ops")) else week_targets(team, week)
    if crew.quiet_week(team, week):
        t["active_days"] = max(1, t.get("active_days", 3) - 1)
        for k in WORK_COUNTERS:
            t.pop(k, None)
    if "sessions" in t and team and not session_week(team, week):
        t.pop("sessions")
    return t


START_WEEK = "2026-W50"   # Team Settings + chat goals count from Monday 2026-12-07 (older weeks = 3 days only)


def applies(week: str) -> bool:
    return week >= (db.kv_get("teamset_start", START_WEEK) or START_WEEK)


def short_count(uid: int, week: str) -> int:
    """How many targets other than active days were missed that week."""
    return sum(1 for k, _l, have, need in progress(uid, week) if k != "active_days" and have < need)


def progress(uid: int, week: str) -> list[tuple[str, str, int, int]]:
    """[(key, label, have, need)] for My Desk and the week check."""
    a, b = crew.week_bounds(week)
    return [(k, COUNTERS[k][0], count(uid, k, a, b, week), n) for k, n in targets_for(uid, week).items() if n > 0]
