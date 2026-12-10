"""Staff HQ seats and the chain of command (pure rules + the crew tables). cogs/hq.py does the Discord side.

A seat = one staff member: team (qa / support / media, none for the Ops Manager), rank, manager.
The Director and Founders come from config (hq:), they are not seats.

    trainee < junior < senior < supervisor < head < ops      (ops = Operations Manager)

Who reports to whom (an empty seat is skipped, so a report never dead-ends):
    Trainee / Junior / Senior -> their Supervisor -> Head of the team -> Ops Manager -> Director -> Founders
    Supervisor -> Head -> Ops -> Director -> Founders;  Head -> Ops -> Director -> Founders;  Ops -> Director -> Founders
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass

from . import db

RANKS = ["trainee", "junior", "senior", "supervisor", "head", "ops"]
LEVEL = {r: i + 1 for i, r in enumerate(RANKS)}
CREW_RANKS = ("trainee", "junior", "senior")          # have a Supervisor
UNIQUE = ("head", "ops")                              # one per team / one in total
RANK_NAMES = {"trainee": "Trainee", "junior": "Junior", "senior": "Senior", "supervisor": "Supervisor",
              "head": "Head", "ops": "Operations Manager"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS crew (user_id INTEGER PRIMARY KEY, team TEXT, rank TEXT NOT NULL, staff_no INTEGER NOT NULL,
    manager_id INTEGER, tz_min INTEGER NOT NULL DEFAULT 0, since REAL NOT NULL, status TEXT NOT NULL DEFAULT 'active',
    updated REAL NOT NULL, gone_since REAL);
CREATE TABLE IF NOT EXISTS seat_log (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, by_id INTEGER NOT NULL,
    what TEXT NOT NULL, reason TEXT, at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS raises (id INTEGER PRIMARY KEY AUTOINCREMENT, from_id INTEGER NOT NULL, kind TEXT NOT NULL,
    level INTEGER NOT NULL, to_ids TEXT NOT NULL, text TEXT NOT NULL, link TEXT, status TEXT NOT NULL DEFAULT 'open',
    created REAL NOT NULL, moved REAL NOT NULL, answer TEXT, answered_by INTEGER, history TEXT NOT NULL DEFAULT '[]',
    msgs TEXT NOT NULL DEFAULT '[]');
CREATE TABLE IF NOT EXISTS day_prefs (user_id INTEGER PRIMARY KEY, hhmm TEXT, off INTEGER NOT NULL DEFAULT 0,
    last_day TEXT);
CREATE TABLE IF NOT EXISTS hq_work (ref TEXT PRIMARY KEY, user_id INTEGER NOT NULL, kind TEXT NOT NULL, at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS hq_shifts (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, start REAL NOT NULL,
    last_action REAL NOT NULL, end_at REAL, asked REAL);
CREATE TABLE IF NOT EXISTS hq_leave (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, start TEXT NOT NULL,
    end_day TEXT NOT NULL, category TEXT NOT NULL, status TEXT NOT NULL, created REAL NOT NULL, decided_by INTEGER,
    welcomed INTEGER NOT NULL DEFAULT 0, msg TEXT);
"""
MIGRATIONS = ["ALTER TABLE crew ADD COLUMN agreed REAL",
              "ALTER TABLE hq_shifts ADD COLUMN auto INTEGER NOT NULL DEFAULT 0",   # v3 auto sign-on
              "ALTER TABLE hq_shifts ADD COLUMN still REAL"]   # v4: "Yes, still on" time (never counts as work)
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


@dataclass
class Seat:
    user_id: int
    team: str | None
    rank: str
    staff_no: int = 0
    manager_id: int | None = None
    tz_min: int = 0
    since: float = 0.0
    status: str = "active"

    @property
    def level(self) -> int:
        return LEVEL[self.rank]


def title(team: str | None, rank: str, teams: dict[str, str]) -> str:
    """'Senior QA', 'Junior Support', 'Content Trainee', 'QA Supervisor', 'Head of Content', 'Operations Manager'."""
    if rank == "ops":
        return "Operations Manager"
    t = teams.get(team or "", team or "")
    return {"trainee": f"{t} Trainee", "junior": f"Junior {t}", "senior": f"Senior {t}",
            "supervisor": f"{t} Supervisor", "head": f"Head of {t}"}[rank]


def staff_no_text(n: int) -> str:
    return f"AS-{n:04d}"


def parse_tz(text: str) -> int | None:
    """'UTC+2', '+2', '-5', '+5:30', 'GMT-3', '0' -> minutes from UTC. None if it can't be read."""
    s = (text or "").strip().upper().replace("UTC", "").replace("GMT", "").replace(" ", "")
    if s in ("", "0", "+0", "-0", "Z"):
        return 0
    sign = -1 if s.startswith("-") else 1
    s = s.lstrip("+-")
    try:
        if ":" in s:
            h, m = s.split(":", 1)
            mins = int(h) * 60 + int(m)
        else:
            mins = round(float(s) * 60)
    except ValueError:
        return None
    return sign * mins if mins <= 14 * 60 else None


_CLOCK = re.compile(r"(\d{1,2})(?:[:.h]?(\d{2}))?\s*(am|pm)?")


def tz_from_clock(text: str, now: float) -> int | None:
    """Their offset in minutes, worked out from the time on their own clock right now: '14:30', '2:30 pm',
    '1430', '9 am'. Nobody has to know what a UTC offset is (Jinx, test week: typed GMT+2, read 'UTC+2' as wrong).
    A bare number ('2') is not a clock time: None, so the caller reads it as an offset."""
    s = (text or "").strip().lower().replace(".m.", "m").replace(" ", "")
    m = _CLOCK.fullmatch(s)
    if not m or (m[2] is None and m[3] is None):
        return None
    h, mi = int(m[1]), int(m[2] or 0)
    if m[3]:
        if not 1 <= h <= 12:
            return None
        h = h % 12 + (12 if m[3] == "pm" else 0)
    if h > 23 or mi > 59:
        return None
    diff = round(((h * 60 + mi - int(now // 60)) % 1440) / 15) * 15 % 1440
    return diff - 1440 if diff >= 14 * 60 else diff      # 0 to +13:45, or -10 to -0:15


def tz_text(mins: int) -> str:
    sign = "+" if mins >= 0 else "-"
    h, m = divmod(abs(mins), 60)
    return f"UTC{sign}{h}" + (f":{m:02d}" if m else "")


# ---- chain of command (pure: works on a {user_id: Seat} map) ----

def _active(seats: dict[int, Seat]) -> list[Seat]:
    return [s for s in seats.values() if s.status == "active"]


def heads_of(team: str | None, seats: dict[int, Seat]) -> list[int]:
    return [s.user_id for s in _active(seats) if s.rank == "head" and s.team == team]


def ops_of(seats: dict[int, Seat]) -> list[int]:
    return [s.user_id for s in _active(seats) if s.rank == "ops"]


def chain(user_id: int, seats: dict[int, Seat], director: list[int], founders: list[int]) -> list[list[int]]:
    """The levels above someone, nearest first, empty seats skipped. Each level is a list of user ids
    (normally one person). Founders are the end of the line."""
    s = seats.get(user_id)
    top = [[d for d in director if d != user_id], [f for f in founders if f != user_id]]
    if user_id in founders:
        return []
    if s is None or s.status != "active":
        return [lv for lv in top[1:] if lv] if user_id in director else [lv for lv in top if lv]
    levels: list[list[int]] = []
    if s.rank in CREW_RANKS:
        m = seats.get(s.manager_id) if s.manager_id else None
        if m and m.status == "active" and m.rank == "supervisor" and m.team == s.team:
            levels.append([m.user_id])
    if s.level < LEVEL["head"]:
        levels.append(heads_of(s.team, seats))
    if s.level < LEVEL["ops"]:
        levels.append(ops_of(seats))
    levels += top
    return [lv for lv in levels if lv]


def manager(user_id: int, seats: dict[int, Seat], director: list[int], founders: list[int]) -> int | None:
    c = chain(user_id, seats, director, founders)
    return c[0][0] if c else None


def crew_of(sup_id: int, seats: dict[int, Seat]) -> list[int]:
    return [s.user_id for s in _active(seats) if s.manager_id == sup_id and s.rank in CREW_RANKS]


def pick_supervisor(team: str, tz_min: int, seats: dict[int, Seat], max_crew: int,
                    exclude: int | None = None) -> int | None:
    """The Supervisor of that team with the smallest crew, then the closest time zone. None = no room
    (the person then reports straight to the Head until a Supervisor seat is filled)."""
    best = None
    for s in _active(seats):
        if s.rank != "supervisor" or s.team != team or s.user_id == exclude:
            continue
        n = len(crew_of(s.user_id, seats))
        if n >= max_crew:
            continue
        diff = abs(s.tz_min - tz_min)
        key = (n, min(diff, 1440 - diff), s.staff_no)
        if best is None or key < best[0]:
            best = (key, s.user_id)
    return best[1] if best else None


# ---- who may change a seat (the "who can press what" table) ----

def can_seat(actor_id: int, actor: Seat | None, is_boss: bool, target: Seat | None,
             team: str | None, rank: str) -> tuple[bool, str]:
    """May `actor` put the target in (team, rank)? Bosses (Director, Founders) may do anything."""
    if rank not in LEVEL:
        return False, "Unknown rank."
    if rank == "ops" and team:
        return False, "The Ops Manager has no team."
    if rank != "ops" and not team:
        return False, "Pick a team."
    if target and target.user_id == actor_id and not is_boss:
        return False, "Nobody changes their own seat."
    if is_boss:
        return True, ""
    if actor is None or actor.status != "active":
        return False, "Only a Head (in their own team), the Ops Manager or Kian can change someone's rank or team."
    if rank in ("supervisor", "head", "ops"):
        return False, "Only Kian can give someone the Supervisor, Head or Ops Manager rank."
    now_level = target.level if target and target.status == "active" else 0
    if actor.rank == "ops":
        if now_level > LEVEL["senior"]:
            return False, "Only Kian moves a Supervisor or Head."
        return True, ""
    if actor.rank == "head":
        if team != actor.team or (target and target.status == "active" and target.team != actor.team):
            return False, "Heads only change seats in their own team."
        if now_level > LEVEL["senior"]:
            return False, "Only Kian moves a Supervisor or Head."
        return True, ""
    if actor.rank == "supervisor":
        ok = (target and target.status == "active" and target.manager_id == actor_id and target.rank == "trainee"
              and rank == "junior" and team == target.team)
        return (True, "") if ok else (False, "Supervisors can only promote their own Trainees to Junior.")
    return False, "You can't change someone's rank or team. Ask the Head of the team (or Kian)."


def can_remove(actor_id: int, actor: Seat | None, is_boss: bool, target: Seat) -> tuple[bool, str]:
    if target.user_id == actor_id:
        return False, "To leave, use Resign instead."
    if is_boss:
        return True, ""
    if actor is None or actor.status != "active":
        return False, "Only the Head of their team, the Ops Manager or Kian can remove someone."
    if target.level > LEVEL["senior"]:
        return False, "Only Kian removes a Supervisor, Head or the Ops Manager."
    if actor.rank == "ops" or (actor.rank == "head" and actor.team == target.team):
        return True, ""
    return False, "Only the Head of their team, the Ops Manager or Kian can remove someone. Ask them."


def roblox_clash(user_id: int, seats: dict[int, Seat]) -> str | None:
    """v4: one Roblox account = one seat (no second Discord account in a second seat)."""
    try:
        me = db.one("SELECT roblox_id FROM links WHERE discord_id=?", user_id)
    except Exception:  # noqa: BLE001
        return None
    if not me:
        return None
    for r in db.q("SELECT discord_id FROM links WHERE roblox_id=? AND discord_id!=?", me["roblox_id"], user_id):
        o = seats.get(r["discord_id"])
        if o and o.status == "active":
            return f"Their Roblox account already holds a seat (<@{o.user_id}>). One Roblox account = one seat."
    return None


def check_unique(team: str | None, rank: str, seats: dict[int, Seat], user_id: int) -> str | None:
    """One Head per team, one Ops Manager. Returns the problem, or None."""
    if rank not in UNIQUE:
        return None
    for s in _active(seats):
        if s.user_id != user_id and s.rank == rank and (rank == "ops" or s.team == team):
            return f"That seat is taken by <@{s.user_id}>. Move them first."
    return None


# ---- Raise it routing ----

KINDS = {"normal": "Normal", "urgent": "Urgent (today)", "manager": "About my manager",
         "dev": "Needs a game change", "sev1": "Emergency (SEV-1)"}


def raise_targets(kind: str, level: int, user_id: int, seats: dict[int, Seat], director: list[int],
                  founders: list[int], devs: list[int]) -> list[int]:
    """Who gets a raise at `level` (0 = the raiser's manager). [] = nobody above (end of the line)."""
    if kind == "dev":
        return [d for d in devs if d != user_id] if level == 0 else []
    if kind == "sev1":
        if level > 0:
            return []
        out = list(director) + ops_of(seats) + [s.user_id for s in _active(seats) if s.rank == "head"]
        return [u for u in dict.fromkeys(out) if u != user_id]
    c = chain(user_id, seats, director, founders)
    return c[level] if level < len(c) else []


def start_level(kind: str) -> int:
    return 1 if kind == "manager" else 0     # about my manager = privately one level above them


# ---- storage ----

def _row(r) -> Seat:
    return Seat(r["user_id"], r["team"], r["rank"], r["staff_no"], r["manager_id"], r["tz_min"], r["since"], r["status"])


def all_seats() -> dict[int, Seat]:
    tables()
    return {r["user_id"]: _row(r) for r in db.q("SELECT * FROM crew")}


def get(user_id: int) -> Seat | None:
    tables()
    r = db.one("SELECT * FROM crew WHERE user_id=?", user_id)
    return _row(r) if r else None


def save(s: Seat) -> None:
    tables()
    if not s.staff_no:
        s.staff_no = (db.one("SELECT MAX(staff_no) m FROM crew")["m"] or 0) + 1   # never reused
    if not s.since:
        s.since = db.now()
    db.run("INSERT INTO crew(user_id, team, rank, staff_no, manager_id, tz_min, since, status, updated, gone_since) "
           "VALUES(?,?,?,?,?,?,?,?,?,NULL) ON CONFLICT(user_id) DO UPDATE SET team=excluded.team, rank=excluded.rank, "
           "manager_id=excluded.manager_id, tz_min=excluded.tz_min, status=excluded.status, updated=excluded.updated, "
           "gone_since=NULL",
           s.user_id, s.team, s.rank, s.staff_no, s.manager_id, s.tz_min, s.since, s.status, db.now())


def log_seat(user_id: int, by_id: int, what: str, reason: str | None = None) -> None:
    tables()
    db.run("INSERT INTO seat_log(user_id, by_id, what, reason, at) VALUES(?,?,?,?,?)",
           user_id, by_id, what, reason, db.now())


WARN_KINDS = {"note": "Note", "warning": "Warning"}   # the staff file: a Note is private, a Warning is DM'd


def warned_since(user_id: int, since: float) -> bool:
    """A Warning in the staff file since then (blocks Junior -> Senior for 60 days, Staff of the Week for 30)."""
    tables()
    return db.one("SELECT 1 FROM seat_log WHERE user_id=? AND what='Warning' AND at>=?", user_id, since) is not None


def can_discipline(actor_id: int, target_id: int, seats: dict, is_boss: bool, director: list[int],
                   founders: list[int]) -> bool:
    """Notes / Warnings come from a Supervisor or higher who is above them in the chain (or Kian / Founders)."""
    if actor_id == target_id:
        return False
    if is_boss:
        return True
    me = seats.get(actor_id)
    if not me or me.status != "active" or me.level < LEVEL["supervisor"]:
        return False
    return any(actor_id in lv for lv in chain(target_id, seats, director, founders))


def history(user_id: int, limit: int = 10) -> list:
    tables()
    return db.q("SELECT * FROM seat_log WHERE user_id=? ORDER BY id DESC LIMIT ?", user_id, limit)


def jload(text: str | None) -> list:
    try:
        return json.loads(text or "[]")
    except ValueError:
        return []


# ---- the one requirement: active 3 days a week ----
# A day counts when the person did one real piece of work: any Miles from real work (chat never counts),
# or an HQ action (handled a raise, approved leave, changed a seat...). Weeks are ISO weeks, Monday UTC.

NOT_WORK = {"chat_day", "manual"}


def work(user_id: int, kind: str, ref: str, at: float | None = None) -> None:
    """Record one HQ action (idempotent by ref)."""
    tables()
    db.run("INSERT OR IGNORE INTO hq_work(ref, user_id, kind, at) VALUES(?,?,?,?)", ref, user_id, kind, at or db.now())
    touch_shift(user_id, at or db.now(), kind)


def _day(ts: float) -> str:
    import datetime as dt
    return dt.datetime.fromtimestamp(ts, dt.timezone.utc).strftime("%Y-%m-%d")


def week_bounds(week: str) -> tuple[float, float]:
    import datetime as dt
    y, w = week.split("-W")
    start = dt.datetime.fromisocalendar(int(y), int(w), 1).replace(tzinfo=dt.timezone.utc).timestamp()
    return start, start + 7 * 86400


def this_week(ts: float | None = None) -> str:
    import datetime as dt
    d = dt.datetime.fromtimestamp(ts if ts is not None else db.now(), dt.timezone.utc).isocalendar()
    return f"{d[0]}-W{d[1]:02d}"


def active_days(user_id: int, week: str) -> list[str]:
    """The days (YYYY-MM-DD, UTC) in that week with real work."""
    tables()
    a, b = week_bounds(week)
    days = {_day(r["at"]) for r in db.q("SELECT at FROM hq_work WHERE user_id=? AND at>=? AND at<?", user_id, a, b)}
    try:
        days |= {_day(r["at"]) for r in db.q(
            "SELECT at FROM duty_points WHERE user_id=? AND at>=? AND at<? AND pts>0 AND kind NOT IN ('chat_day','manual')",
            user_id, a, b)}
    except Exception:  # noqa: BLE001  (no ledger yet)
        pass
    return sorted(days)


def miles(user_id: int, since: float, until: float | None = None) -> int:
    try:
        r = db.one("SELECT COALESCE(SUM(pts),0) s FROM duty_points WHERE user_id=? AND at>=? AND at<?",
                   user_id, since, until or db.now() + 1)
        return int(r["s"])
    except Exception:  # noqa: BLE001
        return 0


def need_days(team_quiet: bool = False) -> int:
    return 2 if team_quiet else 3


def quiet_week(team: str | None, week: str) -> bool:
    """Set on Monday for the week that just ended (missions.mark_quiet): almost no work came in for that team."""
    return bool(team) and bool(int(db.kv_get(f"quiet:{team}:{week}", 0) or 0))


def need_for(user_id: int, week: str) -> int:
    from . import teamset   # v4: the team's own "active days" from the week Team Settings start
    if teamset.applies(week):
        return int(teamset.targets_for(user_id, week).get("active_days", 3))
    s = get(user_id)
    return need_days(quiet_week(s.team if s else None, week))


def week_status(user_id: int, week: str, need: int | None = None) -> str:
    """green (every target) / amber (one day short, or one other target short) / red / leave (on leave most of
    that week). From the v4 start week the targets are the team's (Team Settings: days, chats, tickets...);
    before it, 3 days (2 in a quiet week)."""
    from . import teamset
    short = teamset.short_count(user_id, week) if need is None and teamset.applies(week) else 0
    need = need if need is not None else need_for(user_id, week)
    a, b = week_bounds(week)
    if leave_days_in(user_id, a, b) >= 4:
        return "leave"
    n = len(active_days(user_id, week))
    if n >= need and short == 0:
        return "green"
    return "amber" if (n == need - 1 and short == 0) or (n >= need and short == 1) else "red"


def prev_weeks(week: str, n: int) -> list[str]:
    a, _ = week_bounds(week)
    return [this_week(a - 7 * 86400 * i) for i in range(1, n + 1)]


def streak(user_id: int, upto: str | None = None, since: float = 0) -> int:
    """Green weeks in a row before this one (leave weeks are skipped, they don't break it)."""
    n = 0
    for wk in prev_weeks(upto or this_week(), 52):
        if week_bounds(wk)[1] <= since:
            break
        st = week_status(user_id, wk)
        if st == "leave":
            continue
        if st != "green":
            break
        n += 1
    return n


# ---- leave ----
# Up to 14 days = approved at once. 15-30 = the Supervisor (or the next level up). Over 30 = Kian.
# No back-dating. 3+ leaves in 60 days = flagged to the approver.

CATEGORIES = {"school": "School / exams", "holiday": "Holiday", "personal": "Personal", "other": "Other"}


def leave_check(start: str, end: str, today: str) -> tuple[str | None, int]:
    """(problem or None, length in days). Dates are YYYY-MM-DD."""
    import datetime as dt
    try:
        a, b, t = (dt.date.fromisoformat(x) for x in (start, end, today))
    except ValueError:
        return "Write dates like 2026-12-20.", 0
    if a < t:
        return "Leave can't start in the past.", 0
    if b < a:
        return "The last day is before the first day.", 0
    days = (b - a).days + 1
    if days > 120:
        return "Leave over 120 days: talk to your Head instead (that's more like stepping back).", days
    if (a - t).days > 60:
        return "You can book leave up to 60 days ahead.", days
    return None, days


def leave_approver(days: int) -> str:
    return "auto" if days <= 14 else "supervisor" if days <= 30 else "director"


AUTO_LEAVE_DAYS, AUTO_LEAVE_WINDOW = 14, 60   # v4: self-approved leave days allowed per 60 days


def auto_leave_used(user_id: int, now: float) -> int:
    """Days of self-approved (auto) leave asked in the last 60 days."""
    tables()
    n = 0
    for r in db.q("SELECT start, end_day FROM hq_leave WHERE user_id=? AND created>=? AND status='approved' AND "
                  "decided_by IS NULL", user_id, now - AUTO_LEAVE_WINDOW * 86400):
        n += leave_check(r["start"], r["end_day"], r["start"])[1]
    return n


def leave_approver_for(user_id: int, days: int, now: float) -> str:
    """leave_approver, plus the cap: more than 14 self-approved days in 60 goes to the Supervisor."""
    who = leave_approver(days)
    if who == "auto" and auto_leave_used(user_id, now) + days > AUTO_LEAVE_DAYS:
        return "supervisor"
    return who


def leaves_recent(user_id: int, now: float, window_days: int = 60) -> int:
    tables()
    return db.one("SELECT COUNT(*) n FROM hq_leave WHERE user_id=? AND created>=? AND status IN ('approved','pending')",
                  user_id, now - window_days * 86400)["n"]


def on_leave_now(user_id: int, today: str) -> dict | None:
    tables()
    r = db.one("SELECT * FROM hq_leave WHERE user_id=? AND status='approved' AND start<=? AND end_day>=? "
               "ORDER BY id DESC LIMIT 1", user_id, today, today)
    return dict(r) if r else None


def leave_days_in(user_id: int, a: float, b: float) -> int:
    tables()
    n = 0
    for r in db.q("SELECT start, end_day FROM hq_leave WHERE user_id=? AND status='approved'", user_id):
        d = a
        while d < b:
            if r["start"] <= _day(d) <= r["end_day"]:
                n += 1
            d += 86400
    return n


# ---- shifts (Sign on / Sign off) ----
IDLE_ASK_MIN, IDLE_GRACE_MIN, SHIFT_CAP_H = 45, 10, 4
AUTO_END_MIN = 20          # v3: real work while signed off signs you on; that shift ends 20 min after the last action
shift_listeners: list = []  # fn(user_id): an auto shift just started (cogs/desk.py gives On Duty + redraws)


def open_shift(user_id: int):
    tables()
    return db.one("SELECT * FROM hq_shifts WHERE user_id=? AND end_at IS NULL", user_id)


def signed_on() -> list[int]:
    """Everyone with an open shift, longest on first. THE one meaning of "on duty" for every picture and card
    (2026-12-10: the Ops Center said 2 on duty and the Control Tower 1, because one of them wanted an active seat)."""
    tables()
    return [r["user_id"] for r in db.q("SELECT user_id FROM hq_shifts WHERE end_at IS NULL ORDER BY start")]


def sign_on(user_id: int, now: float) -> bool:
    if open_shift(user_id):
        return False
    db.run("INSERT INTO hq_shifts(user_id, start, last_action) VALUES(?,?,?)", user_id, now, now)
    return True


def sign_off(user_id: int, end_at: float | None = None) -> float | None:
    """Closes the open shift. Returns its length in hours (None if there was none)."""
    s = open_shift(user_id)
    if not s:
        return None
    # v4 (no AFK credit): a shift only counts up to 20 min after its last REAL action, whoever ends it
    end = min(end_at or db.now(), s["start"] + SHIFT_CAP_H * 3600,
              max(s["last_action"], s["start"]) + AUTO_END_MIN * 60)
    end = max(end, s["start"])
    db.run("UPDATE hq_shifts SET end_at=? WHERE id=?", end, s["id"])
    return (end - s["start"]) / 3600


def touch_shift(user_id: int, now: float, kind: str | None = None) -> bool:
    """Real work keeps a shift alive. Signed off? It signs you on by itself (an "auto" shift) when the work is
    fresh, real (not chat), and you have an active seat and aren't on leave. True = an auto shift started."""
    tables()
    if db.changes("UPDATE hq_shifts SET last_action=MAX(last_action, ?), asked=NULL WHERE user_id=? AND end_at IS NULL",
                  now, user_id):
        return False
    if kind in NOT_WORK or abs(db.now() - now) > 600:
        return False
    s = get(user_id)
    if not s or s.status != "active" or on_leave_now(user_id, _day(now)):
        return False
    db.run("INSERT INTO hq_shifts(user_id, start, last_action, auto) VALUES(?,?,?,1)", user_id, now, now)
    for fn in list(shift_listeners):
        try:
            fn(user_id)
        except Exception:  # noqa: BLE001  (a broken listener never stops the work being counted)
            pass
    return True


def coverage(since: float, until: float) -> list[int]:
    """How many distinct people were signed on in each UTC hour (0-23), over the period."""
    tables()
    seen: list[set] = [set() for _ in range(24)]
    import datetime as dt
    for r in db.q("SELECT user_id, start, COALESCE(end_at, last_action) e FROM hq_shifts WHERE start<? AND "
                  "COALESCE(end_at, last_action)>?", until, since):
        t = max(r["start"], since)
        while t < min(r["e"], until):
            seen[dt.datetime.fromtimestamp(t, dt.timezone.utc).hour].add(r["user_id"])
            t += 1800
    return [len(x) for x in seen]


def agreed(user_id: int) -> bool:
    tables()
    r = db.one("SELECT agreed FROM crew WHERE user_id=?", user_id)
    return bool(r and r["agreed"])


def set_agreed(user_id: int) -> None:
    tables()
    db.run("UPDATE crew SET agreed=? WHERE user_id=?", db.now(), user_id)
