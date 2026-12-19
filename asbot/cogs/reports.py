"""Every Monday morning one card in #leadership: last week, per department (numbers: asbot/reports.py)."""
from __future__ import annotations

from datetime import datetime, timezone

import discord
from discord.ext import commands, tasks

from .. import cards, crew, db, reports as rp
from ..core import channel, guarded, log, switch
from . import hq as hqmod


def monday_card(week: str, seats: dict, teams: dict[str, str]) -> cards.CardView:
    from .desk import GoButton
    a, b = crew.week_bounds(week)
    d1, d2 = (datetime.fromtimestamp(t, timezone.utc) for t in (a, b - 1))
    hours = rp.empty_hours(week)
    return cards.CardView(cards.container(
        cards.title("Last week", f"{d1:%A} {d1.day} {d1:%B} to {d2:%A} {d2.day} {d2:%B}"),
        *[cards.section(name, rp.line(rp.numbers(key, week, seats))) for key, name in teams.items()],
        cards.section("Nobody was here", "\n".join(f"{h} (UTC)" for h in hours[:4])) if hours else None,
        cards.row(GoButton("people", label="My people", main=True)),
        cards.small("Five finished tasks of last week wait on every Head's desk. Look if they were done well.")))


class Reports(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.loop.start()

    def cog_unload(self):
        self.loop.cancel()

    def hq(self) -> discord.Guild | None:
        gid = hqmod.conf().get("guild_id")
        return self.bot.get_guild(int(gid)) if gid else None

    async def step(self, t: float) -> None:
        if not switch("crew_work"):
            return
        g = self.hq()
        week = crew.this_week(t)
        a, _ = crew.week_bounds(week)
        last = crew.prev_weeks(week, 1)[0]
        if g is None or t < a + rp.settings()["hour"] * 3600 or db.kv_get("monday_card") == last:
            return
        db.kv_set("monday_card", last)                      # first: a crash must never post it twice
        if float(db.kv_get("hq:launched") or 0) >= a:       # opened this week: the first card comes next Monday
            return
        ch = channel(g, hqmod.leads())
        if ch is None:
            return
        try:
            await ch.send(view=monday_card(last, crew.all_seats(), hqmod.teams()), allowed_mentions=discord.AllowedMentions.none())
        except discord.HTTPException as e:
            log.warning("monday card: %s", e)

    @tasks.loop(minutes=10)
    @guarded
    async def loop(self):
        await self.step(db.now())

    @loop.before_loop
    async def _ready(self):
        await self.bot.wait_until_ready()


async def setup(bot):
    if hqmod.conf().get("guild_id"):
        await bot.add_cog(Reports(bot))
