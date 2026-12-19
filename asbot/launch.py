"""Launch day: the rules. cogs/launch.py does Discord.

Kian presses Launch in Staff HQ (/launch go, asks twice). In one go:
  1. seats      the test seats end (the Heads stay)
  2. old_staff  the old staff roles come off in the main server, Former Staff goes on, one thank-you DM each
  3. switches   the launch switches go on for good (core.LAUNCH_SWITCHES)
  4. archive    the old staff channels move into a locked ARCHIVE (nothing is deleted)
  5. rounds     the hiring forms open, the same minute
  6. message    the launch message goes in #announcements
Each step is saved when done, so pressing Launch again after a hiccup finishes the rest and never repeats a step.
Who had which role or seat before is written down first, so it can always be put back.
Settings: config/bot.yaml `hq.launch`.
"""
from __future__ import annotations

from . import crew, db

STEPS = ["seats", "old_staff", "switches", "archive", "rounds", "message"]
STEP_NAMES = {"seats": "Test seats end, the Heads stay", "old_staff": "Old staff roles off, everyone gets a thank-you",
              "switches": "Staff HQ locks its door and runs by itself", "archive": "Old staff channels into the locked ARCHIVE",
              "rounds": "The hiring forms open", "message": "The message goes in #announcements"}
ARCHIVE_KEYS = ["staff_chat", "stats", "inbox", "applications", "leads", "log_security", "log_mod", "log_messages"]
ARCHIVE_NAMES = ["bot-cmds"]        # staff-made, not in the layout: found by name
OLD_ROLES = ["admin", "board", "moderator", "support_team", "pr_team", "qa"]


def settings() -> dict:
    from .core import cfg
    s = (cfg().get("hq") or {}).get("launch") or {}
    return {"old_roles": OLD_ROLES, "seats": {"qa": 5, "support": 3}, "days": 7, "message": "", "thanks": "", **s}


def done(step: str) -> bool:
    return bool(db.kv_get(f"hq:launch:{step}"))


def mark(step: str, now: float) -> None:
    db.kv_set(f"hq:launch:{step}", now)


def finished() -> bool:
    return all(done(s) for s in STEPS)


def stays(s) -> bool:
    """Only the Head of a department keeps the seat on launch day. Everyone else applies."""
    return bool(s and s.status in ("active", "paused") and s.rank == "head" and s.team)


def test_seats(seats: dict) -> list[int]:
    """Everybody with a seat who isn't a Head."""
    return sorted(u for u, s in seats.items() if s.status in ("active", "paused") and not stays(s))


def old_staff(members: list, role_ids: set[int], seats: dict, bosses: set[int]) -> list[tuple]:
    """[(member, [roles to take off])] for everyone with an old staff role, except Kian, the Founders, the
    developers and the Heads."""
    out = []
    for m in members:
        if getattr(m, "bot", False) or m.id in bosses or stays(seats.get(m.id)):
            continue
        take = [r for r in m.roles if r.id in role_ids]
        if take:
            out.append((m, take))
    return out


def missing(teams: dict[str, str], open_teams: set[str]) -> list[str]:
    """What still stops the launch. Empty = ready. A department without a Head is fine: Kian and Dalz sign there."""
    from . import hiring
    s, out = settings(), []
    for t in s["seats"]:
        if not hiring.tasks_of(t):
            out.append(f"The try-out of {teams.get(t, t)} isn't in yet. Press `/launch load` with the private file.")
    if not s["message"].strip():
        out.append("The launch message isn't written.")
    if not s["thanks"].strip():
        out.append("The thank-you isn't written.")
    for t in sorted(open_teams & set(teams)):
        out.append(f"The form of {teams.get(t, t)} is open already. Close it first.")
    return out


def who_runs(teams: dict[str, str], seats: dict) -> str:
    """One line per department: its Head, or who signs until there is one."""
    lines = []
    for t, name in teams.items():
        heads = crew.heads_of(t, seats)
        lines.append(f"**{name}**: " + (", ".join(f"<@{u}>" for u in heads) if heads else "Kian and Dalz, no Head yet"))
    return "\n".join(lines)


def message(now_hiring_mention: str | None, ping: str | None) -> str:
    text = settings()["message"].strip().replace("{now_hiring}", now_hiring_mention or "#now-hiring")
    return (f"{ping}\n" if ping else "") + text
