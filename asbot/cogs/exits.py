"""Leaving and coming back (rules: asbot/exits.py). My Desk, More: **Leave the team**, and **I'll stay** until the last day.
/rejoin is a main-server command: people who left aren't in Staff HQ any more. Coming back waits on the Head's sign list."""
from __future__ import annotations

import discord
from discord import app_commands
from discord.ext import commands, tasks

from .. import cards, crew, db, exits as ex, names, signoff
from ..core import channel, guarded, log, main_guild_id, role
from . import hq as hqmod


def go(*a, **k):
    from .desk import GoButton
    return GoButton(*a, **k)


def nice(day: str) -> str:
    from .desk import nice as n
    return n(day)


class LeaveModal(discord.ui.Modal, title="Leave the team"):
    def __init__(self):
        super().__init__(timeout=900)
        self.when = discord.ui.RadioGroup(options=[
            discord.RadioGroupOption(label="Today", value="0"),
            discord.RadioGroupOption(label="In a week", value="7", default=True),
            discord.RadioGroupOption(label="In 2 weeks", value="14")])
        self.why = discord.ui.TextInput(style=discord.TextStyle.paragraph, required=False, max_length=300)
        self.keep = discord.ui.Checkbox(default=True)
        self.add_item(discord.ui.Label(text="When is your last day?", component=self.when))
        self.add_item(discord.ui.Label(text="Why?", description="You don't have to say. Only your Head sees it.", component=self.why))
        self.add_item(discord.ui.Label(text="Show that I was staff", description="You get the Former Staff role in the main server.",
                                       component=self.keep))

    async def on_submit(self, interaction: discord.Interaction):
        cog: Exits = interaction.client.get_cog("Exits")
        db.kv_set(f"leaving:{interaction.user.id}", {"days": int(self.when.value or 7), "why": self.why.value or "",
                                                    "keep": bool(self.keep.value)})
        await cards.show(interaction, cog.sure_card(int(self.when.value or 7)))


class OldExitButton(discord.ui.DynamicItem[discord.ui.Button], template=r"asbot:(?P<rest>exit:talk:\d+|rejoin:(?:ok|no):\d+)"):
    """On cards from before: the answer waits on the sign list."""

    def __init__(self, rest: str):
        super().__init__(discord.ui.Button(label="Start", custom_id=f"asbot:{rest}"))

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["rest"])

    async def callback(self, interaction: discord.Interaction):
        await interaction.client.get_cog("Desk").go(interaction, "sign")


class Exits(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        ex.tables()
        bot.add_dynamic_items(OldExitButton)
        self.loop.start()

    def cog_unload(self):
        self.loop.cancel()

    def hqcog(self):
        return self.bot.get_cog("HQ")

    async def dm(self, uid: int, view: discord.ui.LayoutView) -> bool:
        try:
            u = self.bot.get_user(uid) or await self.bot.fetch_user(uid)
            await u.send(view=view)
            return True
        except discord.HTTPException:
            return False

    async def hq_log(self, text: str) -> None:
        c = self.hqcog()
        if c:
            await c.hq_log(text)

    def boss_of(self, uid: int) -> int | None:
        return crew.manager(uid, crew.all_seats(), hqmod.director(), hqmod.founders())

    # ---------------------------------------------------------------- leaving
    async def start(self, it: discord.Interaction) -> None:
        if ex.pending(it.user.id):
            return await self.bot.get_cog("Desk").open(it, "You told us already. Changed your mind? Press **More**, then **I'll stay**.")
        await it.response.send_modal(LeaveModal())

    def sure_card(self, days: int) -> cards.CardView:
        last = "today" if days == 0 else f"on {nice(ex.day(db.now() + days * 86400))}"
        return cards.note("Are you sure?", f"Your seat ends {last}. You can come back within {ex.settings()['rejoin_days']} days: "
                          "type `/rejoin` in the main server.", go("gone", label="Yes, I leave", danger=True),
                          go("desk", label="No, I stay"))

    async def go_gone(self, it: discord.Interaction, arg: str) -> None:
        uid = it.user.id
        d = db.kv_get(f"leaving:{uid}")
        if not d:
            return await self.bot.get_cog("Desk").open(it)
        await cards.wait(it)
        db.kv_set(f"leaving:{uid}", None)
        await cards.show(it, cards.note("Thank you", await self.leave(uid, d["days"], d["why"], d["keep"])))

    async def leave(self, uid: int, days: int, why: str, keep: bool) -> str:
        boss = self.boss_of(uid)
        err, eid = ex.plan(uid, days, why, keep, db.now())
        if err:
            return err
        r = ex.get(eid)
        if boss and boss != uid:
            await self.dm(boss, cards.note(f"{names.who(uid, link=False)} leaves the team", f"Last day: {nice(r['last_day'])}."
                                           + (f"\nThey say: {r['reason']}" if r["reason"] else "")
                                           + f"\nA kind message from you would be nice: <@{uid}>"))
        await self.hq_log(f"Leaves the team: <@{uid}>, last day {r['last_day']}")
        if days == 0:
            await self.finish(r)
            return "Your seat has ended. Thank you for everything you did."
        return f"Your last day is {nice(r['last_day'])}. Changed your mind? Press **Start**, then **More**, then **I'll stay**."

    async def cancel(self, uid: int) -> str:
        p = ex.pending(uid)
        err = ex.cancel(uid)
        if err:
            return err
        boss = self.boss_of(uid)
        if boss and boss != uid and p:
            await self.dm(boss, cards.note("Good news", f"{names.who(uid, link=False)} stays."))
        await self.hq_log(f"Stays after all: <@{uid}>")
        return "Good. You stay."

    async def finish(self, r) -> None:
        uid = r["user_id"]
        s = crew.get(uid)
        if s and s.status in ("active", "paused"):
            c = self.hqcog()
            if c is None:
                return
            await c.remove_seat(uid, uid, "Left the team" + (f": {r['reason']}" if r["reason"] else ""), auto=True, why="resigned")
        ex.done(r["id"])
        if r["alumni"]:
            db.kv_set(f"alumni:{uid}", 1)
            main = self.bot.get_guild(main_guild_id())
            m = main.get_member(uid) if main else None
            former = role(main, "alumni") if main else None
            if m and former:
                try:
                    await m.add_roles(former, reason="left the team, wants the Former Staff role")
                except discord.HTTPException as e:
                    log.warning("former staff role %s: %s", uid, e)
        await self.dm(uid, cards.note("Thank you", "Your seat has ended. Thank you for everything you did for Airport Simulator.\n"
                                      f"Want to come back within {ex.settings()['rejoin_days']} days? Type `/rejoin` in the main server."))

    # ---------------------------------------------------------------- coming back
    @app_commands.command(name="rejoin", description="Left staff less than 90 days ago? Ask to come back")
    async def rejoin(self, interaction: discord.Interaction):
        uid = interaction.user.id
        err, s = ex.can_rejoin(uid, db.now())
        if err:
            return await interaction.response.send_message(view=cards.note("Not this way", err), ephemeral=True)
        rid = ex.add_rejoin(uid, s.team, s.rank)
        rm = ex.last_removal(uid)
        signoff.add("rejoin", f"rejoin:{rid}", uid, f"{names.who(uid, link=False)} was {ex.title(ex.get_rejoin(rid))}",
                    f"They left <t:{int(rm['at'])}:R>. Yes = the same seat, no training again.", team=s.team,
                    first="boss" if s.rank in ("head", "ops") else None)
        await interaction.response.send_message(view=cards.note("Good to hear", "We asked the Head. The answer comes to you by DM."),
                                                ephemeral=True)

    async def signed_rejoin(self, row, by: int) -> str | None:
        r = ex.get_rejoin(int(row["ref"].split(":")[1]))
        c = self.hqcog()
        if r is None or r["state"] != "pending" or c is None:
            return "This one is answered already."
        uid = r["user_id"]
        hiring = self.bot.get_cog("Hiring")
        if hiring:
            db.kv_set(f"hq_invite:{uid}", await hiring.invite(uid) or None)
        g = c.hq()
        try:
            member = (g.get_member(uid) if g else None) or await self.bot.fetch_user(uid)
        except discord.HTTPException:
            return "I can't find that Discord account any more."
        text = await c.set_seat(discord.Object(id=by), member, r["team"], r["rank"], "Came back within 90 days")
        s = crew.get(uid)
        if not (s and s.status == "active" and s.rank == r["rank"]):
            return text
        ex.set_rejoin(r["id"], state="approved", by_id=by, decided=db.now())
        return f"{names.who(uid, link=False)} is back."

    async def back_rejoin(self, row, by: int, reason: str) -> str | None:
        r = ex.get_rejoin(int(row["ref"].split(":")[1]))
        if r is None or r["state"] != "pending":
            return "This one is answered already."
        ex.set_rejoin(r["id"], state="declined", by_id=by, decided=db.now())
        await self.dm(r["user_id"], cards.note("Not this time", f"{reason}\nYou can still send a form when **now-hiring** is open."))
        return "They got a kind message."

    @tasks.loop(minutes=15)
    @guarded
    async def loop(self):
        for r in ex.due(db.now()):
            await self.finish(r)

    @loop.before_loop
    async def _ready(self):
        await self.bot.wait_until_ready()


async def setup(bot):
    await bot.add_cog(Exits(bot))
