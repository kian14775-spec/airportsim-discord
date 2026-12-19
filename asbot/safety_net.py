"""Nobody ever sees Discord's red "This interaction failed" (bot.py and cogs/health.py switch this on).

1. Something breaks behind a button or a form: the log gets the details, the person gets one clear line.
2. A private card was open too long, or it is from before a restart: nobody listens to its buttons any more. The press is
   answered anyway, with the way back (staff: My Desk). A form gives people their own words back.
"""
from __future__ import annotations

import asyncio
import functools
import logging

import discord

from . import cards

log = logging.getLogger("asbot")
WAIT = 1.0             # during an update two copies of the bot run for a moment: the old one may still answer
OLD = "That card was open too long. Here is your next step."
BROKE = "That didn't work. Try it once more. Still stuck? Press **Ask for help**."


# ---------------------------------------------------------------- who is it, and what do they get
def at_home(it: discord.Interaction) -> bool:
    """Staff, in Staff HQ or in the bot's DMs: My Desk is the way back."""
    from .cogs import hq as hqmod
    return it.client.get_cog("Desk") is not None and hqmod.can_work(it.user.id) and (
        it.guild_id is None or it.guild_id == int(hqmod.conf().get("guild_id") or 0))


async def tell(it: discord.Interaction, head: str, line: str, desk: str) -> None:
    try:
        if at_home(it):
            return await it.client.get_cog("Desk").open(it, desk)
        await cards.show(it, cards.note(head, line))
    except Exception as e:  # noqa: BLE001  (the last net: it must never make a second hole)
        log.warning("safety net: %s", e)


def words(data: dict) -> str:
    """What somebody typed in a form."""
    out = []

    def walk(parts):
        for p in parts:
            if p.get("type") == 4 and (p.get("value") or "").strip():
                out.append(p["value"].strip())
            walk(p.get("components") or ([p["component"]] if p.get("component") else []))
    walk(data.get("components") or [])
    return "\n".join(out)


# ---------------------------------------------------------------- 1. something broke
async def broke(it: discord.Interaction, error: Exception, what: str) -> None:
    log.error("%s broke: %s", what, error, exc_info=error)
    await tell(it, "That didn't work", "Please try it once more.", BROKE)


def guard(cls) -> None:
    """A lasting button or menu (DynamicItem): discord.py only writes its errors in the log."""
    inner = cls.callback
    if getattr(inner, "guarded", False):
        return

    @functools.wraps(inner)
    async def callback(self, interaction):
        try:
            return await inner(self, interaction)
        except Exception as e:  # noqa: BLE001
            await broke(interaction, e, cls.__name__)
    callback.guarded = True
    cls.callback = callback


def install(bot) -> None:
    """Before the features load (bot.py)."""
    async def card_error(self, it, error, item):
        await broke(it, error, f"{type(item).__name__} '{getattr(item, 'label', '')}'")

    async def form_error(self, it, error):
        await broke(it, error, f"{type(self).__name__} '{self.title}'")
    discord.ui.View.on_error = discord.ui.LayoutView.on_error = card_error
    discord.ui.Modal.on_error = form_error
    add = bot.add_dynamic_items

    def add_guarded(*items):
        for c in items:
            guard(c)
        add(*items)
    bot.add_dynamic_items = add_guarded


# ---------------------------------------------------------------- 2. nobody listens any more
def listens(bot, it: discord.Interaction) -> bool:
    """Does a running card, a form or a lasting button wait for this press?"""
    store, cid = bot._connection._view_store, (it.data or {}).get("custom_id", "")
    if it.type is discord.InteractionType.modal_submit:
        return cid in store._modals
    if any(p.fullmatch(cid) for p in store._dynamic_items):
        return True
    key = ((it.data or {}).get("component_type"), cid)
    return any(key in store._views.get(i, {}) for i in (it.message.id if it.message else 0, None))


async def too_old(bot, it: discord.Interaction) -> None:
    """Every press and every form comes by here (cogs/health.py). Almost always somebody answers it already."""
    form = it.type is discord.InteractionType.modal_submit
    if not (form or it.type is discord.InteractionType.component) or listens(bot, it):
        return
    for _ in range(20):                       # (a card that just closed itself is off the list too, and answers in a moment)
        await asyncio.sleep(WAIT / 20)
        if it.response.is_done():
            return
    said = words(it.data or {}) if form else ""
    if not said:
        return await tell(it, "That was open too long", "Please start again, then it works.", OLD)
    from .cogs.desk import GoButton
    said = "\n".join("> " + x for x in said[:2500].splitlines() if x.strip())
    try:
        await cards.show(it, cards.note("That form was open too long", f"It wasn't sent. Here are your words, so you can copy them:\n{said}",
                                        *([GoButton("desk", label="Start")] if at_home(it) else [])))
    except discord.HTTPException as e:
        log.warning("safety net: %s", e)
