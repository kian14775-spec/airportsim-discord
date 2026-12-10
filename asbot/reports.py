"""Step 10: Monday reports flow up by themselves; people only add one line (Discord side = cogs/reports.py).

Monday 06:00 UTC: one crew report per Supervisor (their crew's week: active days, Miles, open missions, leave,
red flags) in the team's -leads channel, with "Add a note". Monday 18:00 (or sooner when every Supervisor in the
team added a note): the Head's team report (team numbers + the Supervisors' notes + people with no Supervisor),
"Add a note". Tuesday 06:00 (or sooner when every Head noted): the Director's Monday brief (DM + #leadership).
All reports are about the week that just ended.
"""
from __future__ import annotations

from . import crew, db, missions as ms
from .core import cfg

SCHEMA = """
CREATE TABLE IF NOT EXISTS hq_reports (id INTEGER PRIMARY KEY AUTOINCREMENT, week TEXT NOT NULL, level TEXT NOT NULL,
    owner_id INTEGER NOT NULL, team TEXT, body TEXT NOT NULL, note TEXT, ch INTEGER, msg INTEGER,
    status TEXT NOT NULL DEFAULT 'waiting', created REAL NOT NULL, UNIQUE(week, level, owner_id, team));
"""
DOT = {"green": "🟩", "amber": "🟨", "red": "🟥", "leave": "🟦"}
_ready = False


def tables() -> None:
    global _ready
    if not _ready:
        db.conn().executescript(SCHEMA)
        _ready = True


def settings() -> dict:
    return {"crew_hour": 6, "team_hour": 18, "brief_hour": 30, **((cfg().get("hq") or {}).get("reports") or {})}


# ---------------------------------------------------------------- numbers
def person(uid: int, week: str, seats: dict, teams: dict[str, str]) -> tuple[str, str, list[str]]:
    """(status, one line, red flags) for one person's week."""
    s = seats.get(uid)
    st = crew.week_status(uid, week)
    a, b = crew.week_bounds(week)
    n, need = len(crew.active_days(uid, week)), crew.need_for(uid, week)
    title = crew.title(s.team, s.rank, teams) if s else "-"
    line = f"{DOT[st]} <@{uid}> ({title}): worked **{n}** of **{need}** days, **{crew.miles(uid, a, b)}** Miles"
    flags = []
    if st == "leave":
        line += ", on leave"
    elif st == "red":
        before = crew.prev_weeks(week, 2)
        reds = 1 + sum(1 for w in before if crew.week_bounds(w)[1] > (s.since if s else 0) and crew.week_status(uid, w) == "red")
        flags.append(f"<@{uid}>: red week" + (f" ({reds} in a row)" if reds > 1 else ""))
    held = ms.mine(uid)
    if held:
        line += f", **{len(held)}** mission(s) claimed and not finished"
    return st, line, flags


def crew_body(sup: int, week: str, seats: dict, teams: dict[str, str]) -> str:
    people = crew.crew_of(sup, seats)
    if not people:
        return "No crew yet."
    lines, flags = [], []
    for uid in sorted(people, key=lambda u: seats[u].level, reverse=True):
        _, ln, fl = person(uid, week, seats, teams)
        lines.append(ln)
        flags += fl
    out = "\n".join(lines)
    if flags:
        out += "\n\n**Red flags**\n" + "\n".join(f"· {f}" for f in flags)
    return out


def team_numbers(team: str, week: str, seats: dict) -> dict:
    a, b = crew.week_bounds(week)
    people = [s.user_id for s in seats.values() if s.status == "active" and s.team == team]
    counts = {"green": 0, "amber": 0, "red": 0, "leave": 0}
    for uid in people:
        counts[crew.week_status(uid, week)] += 1
    return {"people": len(people), **counts, "quiet": crew.quiet_week(team, week),
            "missions_done": len(ms.done_between(a, b, team)), "missions_open": ms.count_open(team)}


def numbers_line(n: dict) -> str:
    if not n["people"]:
        return "Nobody on this team yet."
    out = (f"**{n['people']}** people.\nGreen (reached every goal): **{n['green']}**\n"
           f"Amber (missed one goal): **{n['amber']}**\nRed (missed more): **{n['red']}**"
           + (f"\nOn leave: **{n['leave']}**" if n["leave"] else ""))
    out += f"\nMissions done: **{n['missions_done']}**. Open now: **{n['missions_open']}**."
    if n["quiet"]:
        out += "\nThis was a quiet week (little work came in), so the bot asked for less."
    return out


def team_body(team: str, week: str, seats: dict, teams: dict[str, str], crew_rows: list) -> str:
    parts = [numbers_line(team_numbers(team, week, seats))]
    for r in crew_rows:
        note = r["note"] or "(no note)"
        parts.append(f"**<@{r['owner_id']}>'s crew**\n{r['body']}\n> {note}")
    sups = {r["owner_id"] for r in crew_rows}
    loose = [s.user_id for s in seats.values() if s.status == "active" and s.team == team
             and s.rank in crew.CREW_RANKS and s.manager_id not in sups]
    sup_seats = [s.user_id for s in seats.values() if s.status == "active" and s.team == team and s.rank == "supervisor"]
    if loose or sup_seats:
        lines = [person(u, week, seats, teams)[1] for u in sup_seats + loose]
        parts.append("**Supervisors + people without a Supervisor**\n" + "\n".join(lines))
    return "\n\n".join(parts)


def brief_body(week: str, teams: dict[str, str], team_rows: dict[str, object], seats: dict) -> str:
    parts = []
    for team, name in teams.items():
        r = team_rows.get(team)
        line = numbers_line(team_numbers(team, week, seats))
        note = (r["note"] if r is not None and r["note"] else None)
        parts.append(f"**{name}**\n{line}" + (f"\n> {note}" if note else ""))
    a, b = crew.week_bounds(week)
    cov = crew.coverage(a, b)
    empty = [h for h, c in enumerate(cov) if c == 0]
    if 0 < len(empty) < 24:
        parts.append("**Hours with nobody on (UTC time)**\n" + "\n".join(hour_ranges(empty)))
    return "\n\n".join(parts)


def hour_ranges(hours: list[int]) -> list[str]:
    """[3, 4, 5, 9] -> ["03:00 to 06:00", "09:00 to 10:00"]: a time span reads easier than a list of hour numbers."""
    out, start, prev = [], None, None
    for h in sorted(hours) + [None]:
        if start is None:
            start = prev = h
        elif h is not None and h == prev + 1:
            prev = h
        else:
            out.append(f"{start:02d}:00 to {(prev + 1) % 24:02d}:00")
            start = prev = h
    return out


# ---------------------------------------------------------------- rows
def get(rid: int):
    tables()
    return db.one("SELECT * FROM hq_reports WHERE id=?", rid)


def rows(week: str, level: str, team: str | None = None) -> list:
    tables()
    if team is None:
        return db.q("SELECT * FROM hq_reports WHERE week=? AND level=? ORDER BY id", week, level)
    return db.q("SELECT * FROM hq_reports WHERE week=? AND level=? AND team=? ORDER BY id", week, level, team)


def add(week: str, level: str, owner: int, team: str | None, body: str, status: str = "waiting",
        at: float | None = None) -> int | None:
    tables()
    if not db.changes("INSERT OR IGNORE INTO hq_reports(week, level, owner_id, team, body, status, created) "
                      "VALUES(?,?,?,?,?,?,?)", week, level, owner, team, body, status, at or db.now()):
        return None
    return int(db.one("SELECT id FROM hq_reports WHERE week=? AND level=? AND owner_id=? AND team IS ?",
                      week, level, owner, team)["id"])


def note(rid: int, uid: int, text: str, owners: list[int]) -> str | None:
    r = get(rid)
    if r is None or r["status"] != "waiting":
        return "This report already went to the next manager."
    if uid not in owners:
        return "Only the person this report is for can add the note."
    db.run("UPDATE hq_reports SET note=?, status='noted' WHERE id=? AND status='waiting'", text.strip()[:500], rid)
    return None


def set_msg(rid: int, ch: int, msg: int) -> None:
    db.run("UPDATE hq_reports SET ch=?, msg=? WHERE id=?", ch, msg, rid)


def close(rid: int) -> None:
    db.run("UPDATE hq_reports SET status='rolled' WHERE id=? AND status IN ('waiting','noted')", rid)


def all_noted(rs: list) -> bool:
    return all(r["status"] != "waiting" for r in rs)


def stage(week_start: float, t: float, hour_key: str) -> bool:
    return t >= week_start + settings()[hour_key] * 3600
