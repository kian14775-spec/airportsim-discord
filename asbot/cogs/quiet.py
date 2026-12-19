"""People who miss their week, the Discord side (rules: asbot/quiet.py). Starts at the launch.

One missed week: a friendly DM. Two in a row: somebody of their department asks how they are (a step on My Desk).
Four of eight: the Head is asked. Nothing here ends a seat: that takes the Head's yes and a second name."""
from __future__ import annotations

import logging

import discord
from discord.ext import commands, tasks

from .. import cards, crew, db, names, quiet, signoff, training
from ..core import guarded, launched, switch
from . import hq as hqmod

log = logging.getLogger(__name__)


def is_on() -> bool:
    return launched() and switch("crew_work")       # before the launch nobody has a week to keep


def go(*a, **k):
    from .desk import GoButton
    return GoButton(*a, **k)


class OldQuietButton(discord.ui.DynamicItem[discord.ui.Button], template=r"asbot:quiet:(?P<act>[a-z]+):(?P<uid>\d+)"):
    """On cards from before the one-button desk. They open what replaced them."""
    NOW = {"leave": "away", "down": "bye", "ext": "sign", "alum": "sign", "alumyes": "sign"}

    def __init__(self, act: str, uid: int):
        super().__init__(discord.ui.Button(label="Start", custom_id=f"asbot:quiet:{act}:{uid}"))
        self.act = act

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["act"], int(match["uid"]))

    async def callback(self, interaction: discord.Interaction):
        await interaction.client.get_cog("Desk").go(interaction, self.NOW.get(self.act, "desk"))


class Quiet(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        bot.add_dynamic_items(OldQuietButton)
        self.loop.start()

    def cog_unload(self):
        self.loop.cancel()

    async def dm(self, uid: int, **kw):
        c = self.bot.get_cog("HQ")
        return await c.dm(uid, **kw) if c else None

    # ---------------------------------------------------------------- once an hour
    async def tick(self, now: float | None = None) -> None:
        now = now or db.now()
        for uid in quiet.to_write(now):
            quiet.wrote(uid, now)
            await self.dm(uid, view=cards.note(
                "All good?", "We missed you last week. No stress: school, family and rest always come first.\n"
                "Busy for longer? Press **I'm away**, then nothing counts.", go("desk", label="Start"), go("away", label="I'm away")))
        for uid in quiet.to_end(now):
            s = crew.get(uid)
            n = quiet.missed(uid, now)[1]
            signoff.add("quiet", f"quiet:{uid}", 0, names.plain(uid),
                        f"They missed {n} of the last {quiet.OF_LAST} weeks.\nLast finished task: {self.last_task(uid)}.",
                        team=s.team, about=uid)

    @staticmethod
    def last_task(uid: int) -> str:
        r = db.one("SELECT MAX(at) a FROM hq_work WHERE user_id=?", uid)
        return f"<t:{int(r['a'])}:R>" if r and r["a"] else "none yet"

    @tasks.loop(hours=1)
    @guarded
    async def loop(self):
        if is_on():
            await self.tick()

    @loop.before_loop
    async def _ready(self):
        await self.bot.wait_until_ready()

    # ---------------------------------------------------------------- a Senior asks how they are
    async def ask_card(self, it: discord.Interaction, uid: int) -> None:
        if uid not in quiet.to_ask(it.user.id, db.now()):
            return await self.bot.get_cog("Desk").open(it, "Somebody asked them already.")
        await cards.show(it, cards.note(f"Ask {names.plain(uid)} how they are", hqmod.hq_links(
            f"They missed 2 weeks in a row.\n1. Write <@{uid}> one kind message in {{#crew_room}}.\n"
            "2. Are they busy? Tell them about **I'm away**."), go("asked", uid, label="I asked", main=True), go("desk", label="Back"),
            small_line="Never ask why. They may tell you, they don't have to."))

    async def go_asked(self, it: discord.Interaction, arg: str) -> None:
        uid, now = int(arg), db.now()
        if uid in quiet.to_ask(it.user.id, now):
            quiet.asked(uid, it.user.id, now)
        await self.bot.get_cog("Desk").open(it, "Kind of you. Thank you.")

    # ---------------------------------------------------------------- the Head decided (kind "quiet")
    async def signed_quiet(self, row, by: int) -> str | None:
        """Ask to end the seat: now it needs Kian or Dalz."""
        uid = row["about"]
        s = crew.get(uid)
        if s is None or s.status != "active":
            return "They have no seat any more."
        people = self.bot.get_cog("People")
        people.ask_end(by, uid, "stepped", row["body"])
        late = signoff.data(row).get("why") == "training"
        await people.ask_side(uid, "Your seat may end", ("Your training takes long." if late else "You missed a lot of weeks.")
                              + " That can happen. Kian or Dalz decides, and they read your words first.")
        return "Asked. Kian or Dalz decides."

    async def back_quiet(self, row, by: int, reason: str) -> str | None:
        """Give them time."""
        uid = row["about"]
        if signoff.data(row).get("why") == "training":
            training.extend(uid)
            return "OK, they get a week more."
        quiet.give_time(uid, db.now())
        return f"OK. You hear about them again after {quiet.TIME_WEEKS} weeks."


async def setup(bot):
    if hqmod.conf().get("guild_id"):
        await bot.add_cog(Quiet(bot))
