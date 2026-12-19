"""The Monday card: last week in a few numbers, per department (Discord side = cogs/reports.py).

Only numbers, no names: who missed their week is between that person, their Senior and their Head (My people).
"""
from __future__ import annotations

from . import crew
from .core import cfg

HOUR = 6            # Monday, UTC


def settings() -> dict:
    return {"hour": HOUR, **((cfg().get("hq") or {}).get("reports") or {})}


def numbers(team: str, week: str, seats: dict) -> dict:
    """One department's week: how many people, how many had a full week, who was away, what got done."""
    a, b = crew.week_bounds(week)
    people = [s.user_id for s in seats.values() if s.status == "active" and s.team == team and s.since < b]
    status = [crew.week_status(u, week) for u in people]
    return {"people": len(people), "full": status.count("green"), "away": status.count("leave"),
            "tasks": sum(crew.finished(u, a, b) for u in people)}


def line(n: dict) -> str:
    if not n["people"]:
        return "Nobody in this department yet."
    here = n["people"] - n["away"]
    out = [f"**{n['tasks']}** task{'s' if n['tasks'] != 1 else ''} done"]
    if here:
        out.append(f"**{n['full']} of {here}** had a full week")
    if n["away"]:
        out.append(f"{n['away']} away")
    return "\n".join(out)


def empty_hours(week: str) -> list[str]:
    """The hours nobody was here all week, as spans: ["02:00 to 06:00"]. Nothing when it's all of them."""
    a, b = crew.week_bounds(week)
    empty = [h for h, c in enumerate(crew.coverage(a, b)) if c == 0]
    return hour_ranges(empty) if 0 < len(empty) < 24 else []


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
