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
"""
_ready = False


def tables() -> None:
    global _ready
    if not _ready:
        db.conn().executescript(SCHEMA)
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
    """'Senior QA', 'Junior Support', 'Media Trainee', 'QA Supervisor', 'Head of Media', 'Operations Manager'."""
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
        return False, "Only the chain of command can change seats."
    if rank in ("supervisor", "head", "ops"):
        return False, "Supervisor, Head and Ops Manager seats are Kian's call."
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
    return False, "Your rank can't change seats."


def can_remove(actor_id: int, actor: Seat | None, is_boss: bool, target: Seat) -> tuple[bool, str]:
    if target.user_id == actor_id:
        return False, "To leave, use Resign instead."
    if is_boss:
        return True, ""
    if actor is None or actor.status != "active":
        return False, "Only the chain of command can remove someone."
    if target.level > LEVEL["senior"]:
        return False, "Only Kian removes a Supervisor, Head or the Ops Manager."
    if actor.rank == "ops" or (actor.rank == "head" and actor.team == target.team):
        return True, ""
    return False, "Removal is the Head's call (or Kian's)."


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


def history(user_id: int, limit: int = 10) -> list:
    tables()
    return db.q("SELECT * FROM seat_log WHERE user_id=? ORDER BY id DESC LIMIT ?", user_id, limit)


def jload(text: str | None) -> list:
    try:
        return json.loads(text or "[]")
    except ValueError:
        return []
