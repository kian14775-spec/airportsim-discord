"""Resign + rejoin (Staff HQ, step 6c). Rules: asbot/exits.py. My Desk has Resign / Cancel resignation; /rejoin is a
main-server command (people who left may not be in Staff HQ any more)."""
from __future__ import annotations

import discord
from discord import app_commands
from discord.ext import commands, tasks

from .. import crew, db, exits as ex, ui
from ..core import channel, guarded, log, main_guild_id, role
from . import hq as hqmod

NONE = discord.AllowedMentions.none()


class ResignModal(discord.ui.Modal, title="Resign"):
    days = discord.ui.TextInput(label="Last day in how many days? (0 = now, max 14)", max_length=3, default="0")
    why = discord.ui.TextInput(label="Why? (optional, only your managers see it)", style=discord.TextStyle.paragraph,
                               required=False, max_length=300)
    alumni = discord.ui.TextInput(label="Stay as Alumni in the main server? (yes / no)", max_length=5,
                                  default="yes")

    async def on_submit(self, interaction: discord.Interaction):
        n = ex.parse_days(self.days.value)
        if n is None:
            return await interaction.response.send_message("Write a number from 0 to 14.", ephemeral=True)
        when = "right now" if n == 0 else f"after {ex.day(db.now() + n * 86400)} (UTC)"
        v = ConfirmResign(n, self.why.value, ex.yes(self.alumni.value))
        await interaction.response.send_message(
            embed=ui.card("Are you sure?", f"Your seat ends **{when}**. Every staff role goes in both servers.\n"
                          "You can come back within 90 days with **/rejoin** (the Head approves, no new application).",
                          tone="wait"), view=v, ephemeral=True)


class ConfirmResign(discord.ui.View):
    def __init__(self, days: int, why: str, alumni: bool):
        super().__init__(timeout=300)
        self.days, self.why, self.alumni = days, why, alumni

    @discord.ui.button(label="Yes, resign", style=discord.ButtonStyle.danger)
    async def go(self, interaction: discord.Interaction, _button: discord.ui.Button):
        cog: Exits = interaction.client.get_cog("Exits")
        await interaction.response.defer(ephemeral=True, thinking=True)
        msg = await cog.resign(interaction.user.id, self.days, self.why, self.alumni)
        await interaction.followup.send(msg, ephemeral=True, allowed_mentions=NONE)
        self.stop()


class TalkButton(discord.ui.DynamicItem[discord.ui.Button], template=r"asbot:exit:talk:(?P<eid>\d+)"):
    def __init__(self, eid: int):
        super().__init__(discord.ui.Button(label="Talk first?", style=discord.ButtonStyle.primary,
                                           custom_id=f"asbot:exit:talk:{eid}"))
        self.eid = eid

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["eid"]))

    async def callback(self, interaction: discord.Interaction):
        cog: Exits = interaction.client.get_cog("Exits")
        await interaction.response.defer(ephemeral=True, thinking=True)
        await interaction.followup.send(await cog.talk(interaction.user.id, self.eid), ephemeral=True,
                                        allowed_mentions=NONE)


class RejoinButton(discord.ui.DynamicItem[discord.ui.Button], template=r"asbot:rejoin:(?P<act>ok|no):(?P<rid>\d+)"):
    def __init__(self, act: str, rid: int):
        label, style = (("Welcome back", discord.ButtonStyle.success) if act == "ok"
                        else ("Not this time", discord.ButtonStyle.secondary))
        super().__init__(discord.ui.Button(label=label, style=style, custom_id=f"asbot:rejoin:{act}:{rid}"))
        self.act, self.rid = act, rid

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["act"], int(match["rid"]))

    async def callback(self, interaction: discord.Interaction):
        cog: Exits = interaction.client.get_cog("Exits")
        await interaction.response.defer(ephemeral=True, thinking=True)
        msg = await cog.answer_rejoin(interaction.user, self.act == "ok", self.rid)
        await interaction.followup.send(msg, ephemeral=True, allowed_mentions=NONE)


def rejoin_card(r) -> discord.Embed:
    title = crew.title(r["team"], r["rank"], hqmod.teams())
    st = {"pending": "Waiting for the Head", "approved": f"Welcomed back by <@{r['by_id']}>",
          "declined": f"Not this time (<@{r['by_id']}>)"}[r["state"]]
    return ui.card("↩ Wants to come back", f"<@{r['user_id']}> left as **{title}** less than 90 days ago and asks to "
                   "come back: same seat, no application, no training.", fields=[("Status", st, False)],
                   tone="good" if r["state"] == "approved" else "brand")


def rejoin_view(r) -> discord.ui.View:
    v = discord.ui.View(timeout=None)
    if r["state"] == "pending":
        v.add_item(RejoinButton("ok", r["id"]))
        v.add_item(RejoinButton("no", r["id"]))
    return v


class Exits(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        ex.tables()
        bot.add_dynamic_items(TalkButton, RejoinButton)
        self.loop.start()

    def cog_unload(self):
        self.loop.cancel()

    def hqcog(self):
        return self.bot.get_cog("HQ")

    def hq(self) -> discord.Guild | None:
        gid = hqmod.conf().get("guild_id")
        return self.bot.get_guild(int(gid)) if gid else None

    async def dm(self, uid: int, **kw) -> bool:
        try:
            u = self.bot.get_user(uid) or await self.bot.fetch_user(uid)
            await u.send(**kw)
            return True
        except discord.HTTPException:
            return False

    async def hq_log(self, text: str) -> None:
        c = self.hqcog()
        if c:
            await c.hq_log(text)

    def boss_of(self, uid: int) -> int | None:
        return crew.manager(uid, crew.all_seats(), hqmod.director(), hqmod.founders())

    # ---- resign ----
    async def resign(self, uid: int, days: int, why: str, alumni: bool) -> str:
        boss = self.boss_of(uid)
        err, eid = ex.plan(uid, days, why, alumni, db.now())
        if err:
            return err
        r = ex.get(eid)
        if boss and boss != uid:
            v = discord.ui.View(timeout=None)
            v.add_item(TalkButton(eid))
            await self.dm(boss, embed=ui.card(
                "FYI: someone in your crew is leaving", f"<@{uid}> resigned. Last day: **{r['last_day']}** (UTC)."
                + (f"\nWhy: {r['reason']}" if r["reason"] else "") + "\nNo approval needed. Want a quick chat first?",
                tone="wait"), view=v)
        await self.hq_log(f"Resignation: <@{uid}>, last day {r['last_day']}")
        if days == 0:
            await self.finish(r)
            return "Done. Your seat has ended. Thank you for everything you did."
        return (f"Saved. Your last day is **{r['last_day']}** (UTC).\n" + hqmod.hq_links(
            "Changed your mind? Open My Desk in {#duty_board} and press **Cancel resignation**."))

    async def cancel(self, uid: int) -> str:
        p = ex.pending(uid)
        err = ex.cancel(uid)
        if err:
            return err
        boss = self.boss_of(uid)
        if boss and boss != uid:
            await self.dm(boss, embed=ui.card("Good news", f"<@{uid}> cancelled their resignation "
                                              f"(it was for {p['last_day']}).", tone="good"))
        await self.hq_log(f"Resignation cancelled: <@{uid}>")
        return "Cancelled. You're staying. Welcome back!"

    async def talk(self, actor: int, eid: int) -> str:
        r = ex.get(eid)
        if not r or r["state"] != "pending":
            return "They already left or cancelled."
        seats = crew.all_seats()
        up = [u for lv in crew.chain(r["user_id"], seats, hqmod.director(), hqmod.founders()) for u in lv]
        if actor not in up:
            return "Only the people above them can ask this."
        ok = await self.dm(r["user_id"], embed=ui.card(
            "A quick chat before you go?", f"<@{actor}> would like to talk before you leave.\n" + hqmod.hq_links(
                "Changed your mind? Open My Desk in {#duty_board} and press **Cancel resignation**.\n"
                "If not, no problem: your last day stays the same."), tone="brand"))
        return "Sent them a DM." if ok else "Their DMs are closed: message them yourself."

    async def finish(self, r) -> None:
        uid = r["user_id"]
        s = crew.get(uid)
        if s and s.status == "active":
            c = self.hqcog()
            if c is None:
                return
            await c.remove_seat(uid, uid, "Resigned" + (f": {r['reason']}" if r["reason"] else ""), auto=True,
                                 why="resigned")
        ex.done(r["id"])
        if r["alumni"]:
            db.kv_set(f"alumni:{uid}", 1)
            main = self.bot.get_guild(main_guild_id())
            m = main.get_member(uid) if main else None
            al = role(main, "alumni") if main else None   # added with the main layout (step 8)
            if m and al:
                try:
                    await m.add_roles(al, reason="resigned staff, chose Alumni")
                except discord.HTTPException as e:
                    log.warning("alumni role %s: %s", uid, e)
        await self.dm(uid, embed=ui.card("Thank you", "Your staff seat has ended. Thanks for everything you did for "
                                         "Airport Simulator! Want to come back within 90 days? Use **/rejoin**.",
                                         tone="good"))

    # ---- rejoin ----
    @app_commands.command(name="rejoin", description="Left staff less than 90 days ago? Ask to come back")
    async def rejoin(self, interaction: discord.Interaction):
        uid = interaction.user.id
        err, s = ex.can_rejoin(uid, db.now())
        if err:
            return await interaction.response.send_message(err, ephemeral=True)
        await interaction.response.defer(ephemeral=True)
        rid = ex.add_rejoin(uid, s.team, s.rank)
        r = ex.get_rejoin(rid)
        g = self.hq()
        ch = channel(g, f"{s.team}_leads") if g and s.team else None
        ch = ch or (channel(g, "ops_log") if g else None)
        if ch:
            try:
                msg = await ch.send(embed=rejoin_card(r), view=rejoin_view(r), allowed_mentions=NONE)
                ex.set_rejoin(rid, channel_id=ch.id, msg_id=msg.id)
            except discord.HTTPException as e:
                log.warning("rejoin card %s: %s", rid, e)
        seats = crew.all_seats()
        to = hqmod.director() if crew.LEVEL.get(s.rank, 0) > crew.LEVEL["senior"] else \
            (crew.heads_of(s.team, seats) or hqmod.director())
        for h in to:
            await self.dm(h, embed=rejoin_card(r), view=rejoin_view(r))
        await interaction.followup.send("Sent to the Head of your team. You'll get a DM with the answer.",
                                        ephemeral=True)

    async def answer_rejoin(self, user: discord.abc.User, ok: bool, rid: int) -> str:
        r = ex.get_rejoin(rid)
        err = ex.rejoin_block(r, user.id, crew.all_seats(), hqmod.is_boss(user.id))
        if err:
            return err
        uid = r["user_id"]
        if not ok:
            ex.set_rejoin(rid, state="declined", by_id=user.id, decided=db.now())
            await self.refresh_rejoin(rid)
            await self.dm(uid, embed=ui.card("About coming back", "Not this time. You can still apply in a future "
                                             "hiring round.", tone="wait"))
            return "Saved. They got a kind DM."
        c = self.hqcog()
        if c is None:
            return "HQ is off."
        g = self.hq()
        member = (g.get_member(uid) if g else None) or await self.bot.fetch_user(uid)
        text = await c.set_seat(user, member, r["team"], r["rank"], "Came back within 90 days")
        s = crew.get(uid)
        if not (s and s.status == "active" and s.rank == r["rank"]):
            return text
        ex.set_rejoin(rid, state="approved", by_id=user.id, decided=db.now())
        await self.refresh_rejoin(rid)
        invite = ""
        if g and not g.get_member(uid):
            start = channel(g, "start_here")
            try:
                inv = await start.create_invite(max_uses=1, max_age=7 * 86400, unique=True,
                                                reason=f"rejoin {uid}") if start else None
                invite = f"\nYour Staff HQ invite (one use, 7 days): {inv.url}" if inv else ""
            except discord.HTTPException as e:
                log.warning("rejoin invite %s: %s", uid, e)
        await self.dm(uid, embed=ui.card("Welcome back", f"You're back as **{crew.title(r['team'], r['rank'], hqmod.teams())}**."
                                         + invite, tone="good"))
        return text

    async def refresh_rejoin(self, rid: int) -> None:
        r = ex.get_rejoin(rid)
        if not r or not r["msg_id"]:
            return
        try:
            ch = self.bot.get_channel(r["channel_id"]) or await self.bot.fetch_channel(r["channel_id"])
            await ch.get_partial_message(r["msg_id"]).edit(embed=rejoin_card(r), view=rejoin_view(r))
        except discord.HTTPException as e:
            log.warning("rejoin refresh %s: %s", rid, e)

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
