"""Launch day (step 8 part 3): the rules. cogs/launch.py does Discord.

Kian presses Launch in Staff HQ (/launch, asks twice). In one go:
  1. old staff: the old staff roles come off in main, Alumni goes on, one thank-you DM each
  2. the launch switches go on for good (core.LAUNCH_SWITCHES: HQ desks, Control Tower only, HQ door locked,
     team roles only from HQ seats, main logs -> HQ #staff-actions / #chat-log, Missions + Media desk + Monday reports)
  3. the old staff channels in main move into a locked ARCHIVE (nothing is deleted); #creators-room moves to CREATE
  4. a hiring round opens for every team, the same minute
  5. the launch message goes in #announcements
Each step is saved when done, so pressing Launch again after a hiccup finishes the rest and never repeats a step.
Settings: config/bot.yaml `hq.launch`.
"""
from __future__ import annotations

from . import crew, db

STEPS = ["old_staff", "switches", "archive", "rounds", "message"]
STEP_NAMES = {"old_staff": "Old staff roles off, Alumni on, thank-you DMs", "switches": "Staff HQ switches on",
              "archive": "Old staff channels into ARCHIVE", "rounds": "Hiring rounds open",
              "message": "Launch message in #announcements"}
ARCHIVE_KEYS = ["staff_chat", "stats", "inbox", "applications", "leads", "log_security", "log_mod", "log_messages"]
ARCHIVE_NAMES = ["bot-cmds"]        # staff-made, not in the layout: found by name
OLD_ROLES = ["admin", "board", "moderator", "trial_mod", "support_team", "pr_team", "qa"]


def settings() -> dict:
    from .core import cfg
    s = (cfg().get("hq") or {}).get("launch") or {}
    return {"old_roles": OLD_ROLES, "seats": {"qa": 4, "support": 4, "media": 2}, "days": 7,
            "message": "", "thanks": "", **s}


def done(step: str) -> bool:
    return bool(db.kv_get(f"hq:launch:{step}"))


def mark(step: str, now: float) -> None:
    db.kv_set(f"hq:launch:{step}", now)


def finished() -> bool:
    return all(done(s) for s in STEPS)


def keep(uid: int, seats: dict, bosses: set[int]) -> bool:
    """Not 'old staff': Kian / Founders / devs, and anyone who already holds an active HQ seat (the Heads)."""
    s = seats.get(uid)
    return uid in bosses or bool(s and s.status == "active")


def old_staff(members: list, role_ids: set[int], seats: dict, bosses: set[int]) -> list[tuple]:
    """[(member, [roles to take off])] for everyone holding an old staff role who isn't kept."""
    out = []
    for m in members:
        if getattr(m, "bot", False) or keep(m.id, seats, bosses):
            continue
        take = [r for r in m.roles if r.id in role_ids]
        if take:
            out.append((m, take))
    return out


def checks(seats: dict, teams: dict[str, str], open_teams: set[str]) -> list[tuple[bool, str]]:
    """What must be true before Launch. Every line False blocks it."""
    s = settings()
    out = []
    for k, name in teams.items():
        heads = crew.heads_of(k, seats)
        out.append((bool(heads), f"Head of {name} seated" + (f": <@{heads[0]}>" if heads else " (/seat set first)")))
    out.append((bool(s["message"].strip()), "Launch message written (config `hq.launch.message`)"))
    out.append((bool(s["thanks"].strip()), "Thank-you DM written (config `hq.launch.thanks`)"))
    busy = sorted(open_teams & set(teams))
    out.append((not busy, "No hiring round already open" + (f" (open: {', '.join(busy)})" if busy else "")))
    return out


def ready(lines: list[tuple[bool, str]]) -> bool:
    return all(ok for ok, _ in lines)


def message(now_hiring_mention: str | None, ping: str | None) -> str:
    text = settings()["message"].strip().replace("{now_hiring}", now_hiring_mention or "#now-hiring")
    return (f"{ping}\n" if ping else "") + text
