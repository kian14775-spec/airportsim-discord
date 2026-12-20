"""Job `staff_hq`: the new Staff HQ goes in (December 2026).

One plan in config/planner.yaml runs it at the first start of the new code, so nobody has to type anything:
1. Staff HQ gets its new sections, channels, names, rights and tags from layout/hq.yaml. The old values are saved first.
2. The department roles in the main server get their new names. Only the names, nothing else there.
3. Every card is drawn again, in its new place.
4. Kian gets one message with the launch card. Nothing opens for anybody before that is pressed.
Safe to run twice: what is right already stays. `again: true` in the plan = a second run that finishes the first one.
"""
from __future__ import annotations

import logging

import discord

from .. import cards, db
from ..core import channel, launched, role
from ..layout import model, sync
from ..layout.discord_backend import DiscordBackend

log = logging.getLogger("asbot")
MAIN_ROLES = ("support_team", "media_team", "alumni")          # renamed in the main server
CARDS = (("Guide", "post_all"), ("Desk", "post_cards"), ("Retest", "post_board"), ("DevDesk", "post_board"),
         ("NextUpdate", "post"), ("FixLog", "post_score"), ("Tickets", "post_queues"))


async def layout(g: discord.Guild) -> list[str]:
    spec, p = sync.make_plan(g)
    if p.errors:
        return ["Staff HQ: the new layout can't go in yet."] + [f"- {e}" for e in p.errors[:6]]
    n = len(p.changes)
    if not n:
        return ["Staff HQ has the new layout already."]
    seen: list[str] = []
    await sync.run_plan(g.id, spec, p, DiscordBackend(g), log=seen.append)
    for line in seen:
        log.info("staff_hq: %s", line)
    return [f"Staff HQ has the new layout: {n} changes."]


async def readers(hq, g: discord.Guild) -> None:
    """The safety desk and the chat log are read-only now: the rights of single people are set again."""
    from ..cogs import hq as hqmod
    for key, rule in (hqmod.conf().get("access") or {}).items():
        ch = channel(g, key)
        if ch is None or not rule.get("only_read"):
            continue
        for uid in db.kv_get(f"hq_access:{key}") or []:
            await ch.set_permissions(g.get_member(uid) or discord.Object(uid), overwrite=None, reason="Staff HQ: read only now")
        db.kv_set(f"hq_access:{key}", [])
    await hq.sync_access()


async def main_roles(main: discord.Guild) -> list[str]:
    out, names = [], {r.key: r.name for r in model.load(sync.layout_file(main.id)).roles}
    for key in MAIN_ROLES:
        r = role(main, key)
        if r is None or r.name == names.get(key) or not names.get(key):
            continue
        old = r.name
        try:
            await r.edit(name=names[key], reason="The new staff system: the same words everywhere")
            out.append(f"Main server: the role {old} is called {names[key]} now.")
        except discord.HTTPException as e:
            out.append(f"Main server: the role {old} couldn't be renamed ({e.status}). Call it {names[key]} by hand.")
    return out


async def draw(bot) -> list[str]:
    bad = []
    for name, fn in CARDS:
        cog = bot.get_cog(name)
        if cog is None:
            continue
        try:
            await getattr(cog, fn)()
        except Exception as e:  # noqa: BLE001  (the card comes at the next refresh)
            log.exception("staff_hq: card of %s", name)
            bad.append(f"The card of {name} follows later ({type(e).__name__}).")
    tower = bot.get_cog("Tower")
    if tower is not None:
        tower.kick_status()
    return bad


async def run(bot, plan: dict) -> list[str]:
    hq = bot.get_cog("HQ")
    g, main = (hq.hq(), hq.main()) if hq else (None, None)
    if g is None:
        return ["Staff HQ isn't reachable. Nothing changed."]
    out: list[str] = []
    steps = [("the layout", lambda: layout(g)), ("the rights", lambda: readers(hq, g))]
    if main is not None:
        steps.append(("the role names", lambda: main_roles(main)))
    steps.append(("the cards", lambda: draw(bot)))
    for what, fn in steps:
        try:
            out += await fn() or []
        except Exception as e:  # noqa: BLE001  (one part never stops the others)
            log.exception("staff_hq: %s", what)
            out.append(f"Something went wrong with {what}: {type(e).__name__}: {str(e)[:150]}. `/layout apply` in Staff HQ finishes it.")
    from ..cogs import hq as hqmod
    from ..cogs.desk import GoButton
    if launched():
        return out                                  # it's open already: nothing to tell
    head, say = "Staff HQ is rebuilt", "Have a look around. Nothing is open for anybody yet."
    if any("wrong" in x or "can't" in x for x in out):
        say = "Almost. One part needs you, it is in the staff log."
    elif plan.get("again"):
        head, say = "Staff HQ is ready", "The missing part is done now too. You don't need the staff log.\nNothing is open for anybody yet."
    for uid in hqmod.director():
        await hq.dm(uid, view=cards.note(head, f"{say}\nPress **Launch day** when you want to open it for everyone.",
                                         GoButton("launch", label="Launch day", main=True)))
    return out
