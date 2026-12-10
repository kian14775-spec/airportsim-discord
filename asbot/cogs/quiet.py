"""The quiet ladder, Discord side (rules: asbot/quiet.py, handbook chapter 10). Runs with the launch switch
`hq.crew_work` (like Missions and the Monday reports). Hourly: day 5 DM to the person, day 8 DM to their manager
(also a line on My Desk), day 14 a card for the team's Head in the team's supervisors channel. Only a person
moves someone to Alumni; the bot never removes anyone by itself."""
from __future__ import annotations

import logging

import discord
from discord.ext import commands, tasks

from .. import crew, db, quiet, ui
from ..core import channel, guarded, main_guild_id, role, switch
from . import hq as hqmod

log = logging.getLogger(__name__)


def is_on() -> bool:
    return switch("crew_work")


class QuietButton(discord.ui.DynamicItem[discord.ui.Button],
                  template=r"asbot:quiet:(?P<act>back|leave|down|ext|alum|alumyes):(?P<uid>\d+)"):
    LABELS = {"back": ("I'm back this week", discord.ButtonStyle.primary),
              "leave": ("Take leave", discord.ButtonStyle.secondary),
              "down": ("Step down", discord.ButtonStyle.secondary),
              "ext": ("Give 7 more days", discord.ButtonStyle.primary),
              "alum": ("Move to Alumni", discord.ButtonStyle.secondary),
              "alumyes": ("Yes, move them to Alumni", discord.ButtonStyle.danger)}

    def __init__(self, act: str, uid: int):
        label, style = self.LABELS[act]
        super().__init__(discord.ui.Button(label=label, style=style, custom_id=f"asbot:quiet:{act}:{uid}"))
        self.act, self.uid = act, uid

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["act"], int(match["uid"]))

    async def callback(self, interaction: discord.Interaction):
        cog: Quiet | None = interaction.client.get_cog("Quiet")
        if cog is None:
            return await interaction.response.send_message("Not ready yet, try again in a minute.", ephemeral=True)
        await cog.press(interaction, self.act, self.uid)


def view(*items) -> discord.ui.View:
    v = discord.ui.View(timeout=None)
    for i in items:
        v.add_item(i)
    return v


class Quiet(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        bot.add_dynamic_items(QuietButton)
        self.loop.start()

    def cog_unload(self):
        self.loop.cancel()

    def hqcog(self):
        return self.bot.get_cog("HQ")

    async def dm(self, uid: int, **kw):
        c = self.hqcog()
        return await c.dm(uid, **kw) if c else None

    def hq(self) -> discord.Guild | None:
        gid = hqmod.conf().get("guild_id")
        return self.bot.get_guild(int(gid)) if gid else None

    # ---------- the steps ----------
    async def step(self, uid: int, what: str, now: float) -> None:
        seats = crew.all_seats()
        s = seats.get(uid)
        title = hqmod.seat_title(s, uid)
        last = quiet.last_text(quiet.last_work(uid), now)
        if what == "dm":
            await self.dm(uid, embed=ui.card(
                "All good?", "We haven't seen any staff work from you for 5 days. No stress: school, family and rest "
                "always come first. Just let us know with one press, so nobody worries.", tone="brand"),
                view=view(QuietButton("back", uid), QuietButton("leave", uid), QuietButton("down", uid)))
        elif what == "sup":
            boss = crew.manager(uid, seats, hqmod.director(), hqmod.founders())
            back = quiet.state(uid).get("back")
            if boss:
                await self.dm(boss, embed=ui.card(
                    "Check in with someone in your crew",
                    f"<@{uid}> ({title}) has been quiet for {quiet.SUP_DAY} days. Last real work: {last}."
                    + (" They said they're back this week." if back else "")
                    + "\nA short, kind message helps: ask how they are and offer leave. Nothing else is needed.",
                    tone="wait"))
        elif what == "head":
            await self.head_card(uid, s, title, last)
        quiet.mark(uid, what)
        crew.log_seat(uid, self.bot.user.id if self.bot.user else 0, f"quiet ladder: {what}", f"last work {last}")

    async def head_card(self, uid: int, s: crew.Seat, title: str, last: str) -> None:
        g = self.hq()
        seats = crew.all_seats()
        head = quiet.head_of(s.team, seats)
        ch = channel(g, f"{s.team}_leads") if g and s.team and head else (channel(g, "management") if g else None)
        back = quiet.state(uid).get("back")
        body = (f"<@{uid}> ({title}) has been quiet for {quiet.HEAD_DAY} days. Last real work: {last}.\n"
                f"They got a friendly DM on day {quiet.DM_DAY}"
                + (" and said they'd be back." if back else " (no answer).")
                + f" Their manager was asked to check in on day {quiet.SUP_DAY}.\n\n"
                "**Give 7 more days** if there's a reason. **Move to Alumni** ends their seat kindly: a thank-you DM, "
                "and /rejoin works for 90 days.")
        if ch is None:
            return
        try:
            await ch.send(content=f"<@{head}>" if head else None, embed=ui.card("Quiet for 14 days", body, tone="wait"),
                          view=view(QuietButton("ext", uid), QuietButton("alum", uid)),
                          allowed_mentions=discord.AllowedMentions(users=True))
        except discord.HTTPException as e:
            log.warning("quiet card %s: %s", uid, e)

    @tasks.loop(hours=1)
    @guarded
    async def loop(self):
        if not is_on():
            return
        now = db.now()
        for uid, s in crew.all_seats().items():
            if s.status != "active":
                continue
            what = quiet.due(uid, now)
            if what:
                await self.step(uid, what, now)

    @loop.before_loop
    async def _ready(self):
        await self.bot.wait_until_ready()

    # ---------- buttons ----------
    async def press(self, it: discord.Interaction, act: str, uid: int) -> None:
        me = it.user.id
        if act in ("back", "leave", "down"):
            if me != uid:
                return await it.response.send_message("This is for the person it was sent to.", ephemeral=True)
            if act == "back":
                quiet.said_back(uid, db.now())
                return await it.response.send_message("Great, see you soon! Any real work counts for the day.",
                                                      ephemeral=True)
            if act == "leave":
                desk = self.bot.get_cog("Desk")
                if desk is None:
                    return await it.response.send_message("Take leave on My Desk in Staff HQ.", ephemeral=True)
                from .desk import LeaveModal
                return await it.response.send_modal(LeaveModal(desk))
            from .exits import ResignModal
            return await it.response.send_modal(ResignModal())
        s = crew.get(uid)
        if not s or s.status != "active":
            return await it.response.send_message("They don't hold a seat any more.", ephemeral=True)
        seats = crew.all_seats()
        ok, why = crew.can_remove(me, seats.get(me), hqmod.is_boss(me), s)
        if not ok:
            return await it.response.send_message("Only the Head of their team, the Ops Manager or Kian can decide this.", ephemeral=True)
        if act == "ext":
            quiet.extend(uid, db.now())
            crew.log_seat(uid, me, "quiet ladder: 7 more days", None)
            await it.response.edit_message(embed=ui.card("Quiet: 7 more days", f"<@{me}> gave <@{uid}> 7 more days. "
                                                         "If they're still quiet then, this card comes back.",
                                                         tone="quiet"), view=None)
            return
        if act == "alum":
            return await it.response.send_message(
                f"Move <@{uid}> to Alumni? Their seat ends now. They get a thank-you DM and can /rejoin within 90 days.",
                view=view(QuietButton("alumyes", uid)), ephemeral=True)
        c = self.hqcog()
        if c is None:
            return await it.response.send_message("Not ready yet, try again in a minute.", ephemeral=True)
        await it.response.defer(ephemeral=True)
        msg = await c.remove_seat(me, uid, f"Moved to Alumni (quiet {quiet.HEAD_DAY}+ days) by the Head")
        db.kv_set(f"alumni:{uid}", 1)
        main = self.bot.get_guild(main_guild_id())
        m = main.get_member(uid) if main else None
        al = role(main, "alumni") if main else None
        if m and al:
            try:
                await m.add_roles(al, reason="quiet ladder: moved to Alumni")
            except discord.HTTPException as e:
                log.warning("alumni role %s: %s", uid, e)
        await self.dm(uid, embed=ui.card(
            "Thank you", "Your staff seat has ended because things got quiet, and that's OK: life comes first. "
            "Thanks for everything you did for Airport Simulator! Want to come back within 90 days? Use **/rejoin**.",
            tone="good"))
        await it.followup.send(msg, ephemeral=True)


async def setup(bot):
    if hqmod.conf().get("guild_id"):
        await bot.add_cog(Quiet(bot))
