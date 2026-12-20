"""Launch day: the rules. cogs/launch.py does Discord.

Kian or Dalz presses Launch on one card (/launch, it asks twice). In one go:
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


def halfway() -> bool:
    """Somebody pressed Launch, and one step failed."""
    return any(done(s) for s in STEPS) and not finished()


BY_HAND = "hq:launch:warn_menu"


def by_hand() -> bool:
    """After the launch one setting is left that Discord doesn't let a bot change: who sees **Warn** in the main server."""
    return finished() and not db.kv_get(BY_HAND)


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


def missing(open_teams: set[str]) -> dict[str, str]:
    """What still stops the launch. Empty = ready. A department without a Head is fine: Kian and Dalz sign there."""
    from . import hiring
    s, out = settings(), {}
    if any(not hiring.tasks_of(t) for t in s["seats"]):
        out["questions"] = "The questions for new people."
    if not s["message"].strip():
        out["message"] = "The launch message isn't written."
    if not s["thanks"].strip():
        out["thanks"] = "The thank-you isn't written."
    for t in sorted(open_teams & set(crew.NAMES)):
        out[f"open:{t}"] = f"The form of {crew.NAMES[t]} is open already. Close it first."
    return out


def who_runs(seats: dict, bosses=()) -> str:
    """One line per department: its Head, or who signs until there is one. (An old test seat of a boss just ends.)"""
    from . import signoff
    asked = {r["team"]: r["about"] for r in signoff.waiting() if r["kind"] == "new_head"}
    lines = []
    for t, name in crew.NAMES.items():
        heads = crew.heads_of(t, seats)
        lines.append(f"{name}: " + (", ".join(f"<@{u}>" for u in heads) if heads
                                    else f"<@{asked[t]}>, as soon as both of you said yes" if asked.get(t) else "Kian and Dalz, no Head yet"))
    for u in old_managers(seats):
        if u not in asked.values() and u not in bosses:
            lines.append(f"\n<@{u}> is Operations Manager. That rank is gone: make them a Head, or their seat ends too.")
    return "\n".join(lines)


def old_managers(seats: dict) -> list[int]:
    """The rank above the Heads from before: it doesn't exist any more."""
    return [s.user_id for s in seats.values() if s.rank == "ops" and s.status == "active"]


def count(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def short_steps(test: list[int], old: int) -> list[str]:
    """What happens, in a few short lines (the card for Kian and Dalz). Who loses a seat is there by name."""
    s = settings()
    out = []
    if old:
        out.append(count(old, "person loses their old staff role and gets", "people lose their old staff role and get") + " a thank-you message.")
    if test:
        names = ", ".join(f"<@{u}>" for u in test[:10]) + (f" and {len(test) - 10} more" if len(test) > 10 else "")
        out.append(f"{count(len(test), 'test seat ends', 'test seats end')}: {names}. The Heads stay.")
    out.append("The form opens for " + " and ".join(f"{n} in {crew.NAMES.get(t, t)}" for t, n in s["seats"].items()) + ".")
    out.append("One message goes in #announcements.")
    return out


def message(now_hiring_mention: str | None, ping: str | None) -> str:
    text = settings()["message"].strip().replace("{now_hiring}", now_hiring_mention or "#now-hiring")
    return (f"{ping}\n" if ping else "") + text
