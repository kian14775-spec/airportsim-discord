"""Staff HQ v3 roles, once (2026-12-05, Kian's yes; plan docs/revamp/2026-12-05_STAFF_HQ_V3.md section 11).
The layout never moves roles or sets colours, so this does:
  Staff HQ: LOA -> "On leave", the new roles above the old hub roles, the v3 colours (no yellow).
  Main: delete Unverified, Trial Moderator, Owner, Co Owner, Leg, ARFF Commissioner, Airport Board; rename
        Star Program -> Partner Creator, Development -> Dev logs, Social Media -> Socials; the plan's order.
Dry run by default (prints what it would do). Saves every role (name, colour, hoist, position, member ids) to
backups/roles_v3_<time>.json first (git-ignored). Run: python tools/hq_v3_roles.py [--go]
Undo: the backup has the old names, colours and order; deleted roles must be made again by hand from it."""
import json
import sys
import time
from pathlib import Path

import discord

R = Path(__file__).resolve().parents[1]
GO = "--go" in sys.argv
HQ, MAIN = 1515668090619428917, 1347984080842788914
env = dict(l.split("=", 1) for l in (R / ".env").read_text(encoding="utf-8").splitlines() if "=" in l)

HQ_ORDER = [  # top to bottom, under the bot's role. (name, colour or None = leave, hoist or None = leave)
    ("Founder", 0xF2F5F8, True), ("Director", 0xF2F5F8, True), ("Management", 0x9FB3C8, True),
    ("Head", 0x7AA2FF, True), ("Supervisor", 0x5BD3F5, True), ("Senior", 0x34D399, True),
    ("Junior", 0xB8C4D0, True), ("Trainee", 0x8A96A3, True), ("Developer", 0xA78BFA, None),
    ("Support", 0, False), ("QA", 0, False), ("Content", 0, False), ("On leave", 0, False),
    # the old hub roles, unchanged, below (deleted at launch)
    ("Chief Executive Officer", None, None), ("Airport Board", None, None), ("Head of Moderation", None, None),
    ("Head of Quality Assurance", None, None), ("Moderator", None, None), ("Quality Assurance", None, None),
    ("Moderation Mentor", None, None), ("Quality Assurance Mentor", None, None), ("Moderation Mentee", None, None),
    ("Quality Assurance Mentee", None, None), ("Leg", None, None), ("Tester Of The Week", None, None),
    ("Stage 2 Passed", None, None)]
HQ_RENAME = {"LOA": "On leave"}

MAIN_DELETE = ["Unverified", "Trial Moderator", "Co Owner", "Leg", "ARFF Commissioner"]
# Held for Kian (2026-12-05 check): deleting Owner takes manage powers from a Founder, Airport Board takes posting in
# #announcements / #dev-logs / #socials / #support from 3 people. Add them here once he decides.
MAIN_RENAME = {"Star Program": "Partner Creator", "Development": "Dev logs", "Social Media": "Socials"}
MAIN_ORDER = ["Director", "Founder", "Owner", "Admin", "Airport Board", "Management", "Developer", "Server Moderator", "Support Team",
              "Public Relations Team", "Quality Assurance", "QA Team", "Content Team", "On Duty", "Partner Creator",
              "Partner", "Server Booster", "Airport VIP", "Livery of the Month", "Alumni", "Traveler", "Announcements",
              "Dev logs", "Socials", "Polls", "Hiring alerts", "PC", "Mobile", "Console", "VR", "Ticket Blacklisted"]

client = discord.Client(intents=discord.Intents(guilds=True, members=True))


def one(g: discord.Guild, name: str) -> discord.Role | None:
    hits = [r for r in g.roles if r.name == name]
    if len(hits) > 1:
        raise SystemExit(f"{g.name}: {len(hits)} roles named {name!r}, fix by hand first")
    return hits[0] if hits else None


def backup() -> Path:
    out = {}
    for gid in (HQ, MAIN):
        g = client.get_guild(gid)
        out[str(gid)] = [{"id": r.id, "name": r.name, "colour": r.colour.value, "hoist": r.hoist,
                          "position": r.position, "permissions": r.permissions.value, "managed": r.managed,
                          "members": [m.id for m in r.members]} for r in g.roles]
    p = R / "backups" / f"roles_v3_{time.strftime('%Y-%m-%d_%H%M%S')}.json"
    p.parent.mkdir(exist_ok=True)
    p.write_text(json.dumps(out, indent=1), encoding="utf-8")
    return p


async def reorder(g: discord.Guild, names: list[str]) -> None:
    """Put `names` (top to bottom) right under the bot's role; anything else keeps its order below them."""
    top = g.me.top_role
    movable = [r for r in g.roles if r < top and not r.is_default()]
    want = [one(g, n) for n in names]
    missing = [n for n, r in zip(names, want) if r is None]
    if missing:
        print(f"  ! {g.name}: not found, skipped in the order: {missing}")
    want = [r for r in want if r is not None]
    rest = sorted((r for r in movable if r not in want), key=lambda r: -r.position)
    final = want + rest                                     # top to bottom
    if rest:
        print(f"  {g.name}: not in the list, kept below in their order: {[r.name for r in rest]}")
    now = sorted(movable, key=lambda r: -r.position)
    if [r.id for r in now] == [r.id for r in final]:
        print(f"  {g.name}: order already right")
        return
    print(f"  {g.name}: new order: {' > '.join(r.name for r in final)}")
    if GO:
        n = len(final)
        await g.edit_role_positions({r: n - i for i, r in enumerate(final)}, reason="Staff HQ v3 role order")


@client.event
async def on_ready():
    try:
        print("DRY RUN (add --go to do it)" if not GO else "DOING IT")
        print("backup:", backup())
        hq, main = client.get_guild(HQ), client.get_guild(MAIN)

        print("== Staff HQ")
        for old, new in HQ_RENAME.items():
            r = one(hq, old)
            if r:
                print(f"  rename @{old} -> @{new}")
                if GO:
                    await r.edit(name=new, reason="Staff HQ v3: the leave system's role")
        for name, colour, hoist in HQ_ORDER:
            r = one(hq, name) or (one(hq, "LOA") if name == "On leave" and not GO else None)
            if r is None:
                print(f"  ! @{name} not found")
                continue
            kw = {}
            if colour is not None and r.colour.value != colour:
                kw["colour"] = discord.Colour(colour)
            if hoist is not None and r.hoist != hoist:
                kw["hoist"] = hoist
            if kw:
                print(f"  @{r.name}: {', '.join(f'{k}={v}' for k, v in kw.items())}")
                if GO:
                    await r.edit(reason="Staff HQ v3 colours", **kw)
        await reorder(hq, [n if not (n == "On leave" and not GO) else "LOA" for n, _, _ in HQ_ORDER])

        print("== Main server")
        founders = {m.id for m in (one(main, "Founder").members)}
        director = {m.id for m in (one(main, "Director").members)}
        for name in MAIN_DELETE:
            r = one(main, name)
            if r is None:
                print(f"  @{name}: already gone")
                continue
            note = ""
            if name == "Owner":
                note = " (all also Founder)" if {m.id for m in r.members} <= founders else " (NOT all Founder: stop)"
            if name == "Co Owner":
                note = " (all also Director)" if {m.id for m in r.members} <= director else " (NOT all Director: stop)"
            others = sorted({x.name for m in r.members for x in m.roles if not x.is_default() and x != r})
            print(f"  delete @{name}: {len(r.members)} members{note}; their other roles: {others}")
            if "stop" in note:
                raise SystemExit("stopped: a deleted role would take something away")
            if r >= main.me.top_role:
                raise SystemExit(f"@{name} is above the bot")
            if GO:
                await r.delete(reason="Staff HQ v3: Kian's yes (dead or doubled role)")
        for old, new in MAIN_RENAME.items():
            r = one(main, old)
            if r:
                print(f"  rename @{old} -> @{new}")
                if GO:
                    await r.edit(name=new, reason="Staff HQ v3 names")
        names = MAIN_ORDER if GO else [next((o for o, n in MAIN_RENAME.items() if n == x), x) for x in MAIN_ORDER]
        await reorder(main, names if GO else [n for n in names if n not in MAIN_DELETE])
    except Exception:  # noqa: BLE001  (on_ready errors are silent otherwise)
        import traceback
        traceback.print_exc()
    finally:
        await client.close()

client.run(env["DISCORD_TOKEN"], log_handler=None)
