"""Records + Undo (Staff HQ v4), the Discord side. Rules: asbot/records.py.

/undo          your last undoable actions (Kian / Founders: everyone's) -> pick one -> it's put back
/records       agreements, seats, notes and warnings, safety, hiring, team settings, who can apply again earlier
               (a Head sees their department, Kian and Dalz see everyone)
/lift          a Head (their department), Kian or Dalz lets someone apply again earlier, with a reason
A Records menu also sits on the #leadership guide card (cogs/hqguide.py adds RecordsSelect there).
"""
from __future__ import annotations

import logging

import discord
from discord import app_commands
from discord.ext import commands

from .. import cards, crew, db, names, records, teamset
from . import hq as hqmod

log = logging.getLogger(__name__)
NONE = discord.AllowedMentions.none()


def _when(ts: float) -> str:
    return f"<t:{int(ts)}:d>"


def _row(ts: float, text: str) -> str:
    """One record: the date and what happened on top, who and why small underneath (not one dotted row)."""
    head, *rest = text.split(" · ")
    small = ". ".join(x[:1].upper() + x[1:] for x in rest if x)
    return f"**{_when(ts)}** {head}" + (f"\n-# {small}" if small else "")


def records_view(uid: int, view: str, who: int | None = None) -> cards.CardView:
    people = records.visible_people(uid, hqmod.is_boss(uid))
    lines = records.rows(view, people, who)
    body = "\n".join(_row(t, x) for t, x in lines) or "Nothing here yet."
    return cards.CardView(cards.container(
        cards.title(records.VIEWS[view], f"<@{who}>" if who else None), cards.divider(),
        cards.text(body[:3800]), cards.row(RecordsSelect()),
        cards.small("Only you see this. You see the people you lead.")), timeout=900)


class RecordsSelect(discord.ui.DynamicItem[discord.ui.Select], template=r"asbot:rec:pick"):
    def __init__(self):
        super().__init__(discord.ui.Select(custom_id="asbot:rec:pick", placeholder="Records", options=[
            discord.SelectOption(label=n, value=k) for k, n in records.VIEWS.items()]))

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls()

    async def callback(self, interaction: discord.Interaction):
        uid = interaction.user.id
        if records.visible_people(uid, hqmod.is_boss(uid)) == set():
            return await interaction.response.send_message("Records are for staff with a seat.", ephemeral=True)
        view = records_view(uid, self.item.values[0])
        if interaction.message is not None and interaction.message.flags.ephemeral:
            return await interaction.response.edit_message(view=view)
        await interaction.response.send_message(view=view, ephemeral=True)


def undo_head(r) -> str:
    """"Seat changed: Tess"."""
    return records.KIND_TEXT.get(r["kind"], r["kind"]) + (f": {names.plain(r['target'])}" if r["target"] else "")


class UndoSelect(discord.ui.Select):
    def __init__(self, rows: list):
        super().__init__(placeholder="Pick what to undo", options=[
            discord.SelectOption(label=undo_head(r)[:100], value=str(r["id"]), description=_plain(records.say(r["label"]))[:100])
            for r in rows[:25]])

    async def callback(self, interaction: discord.Interaction):
        cog: Records = interaction.client.get_cog("Records")
        await interaction.response.defer()   # a deferred update: the menu message is edited below
        msg = await cog.undo(interaction.user, int(self.values[0]))
        await interaction.edit_original_response(content=msg, view=None, allowed_mentions=NONE)


def _plain(text: str) -> str:
    """Mentions read badly in a menu: <@123> -> the person's name where we can, else 'someone'."""
    import re
    return re.sub(r"<@!?(\d+)>", "someone", text or "")


class Records(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    def hqcog(self):
        return self.bot.get_cog("HQ")

    async def undo(self, user: discord.abc.User, rid: int) -> str:
        r = records.get(rid)
        boss = hqmod.is_boss(user.id)
        err = records.may_undo(r, user.id, boss)
        if err:
            return err
        d, kind, target = records.data(r), r["kind"], r["target"]
        hq = self.hqcog()
        if kind == "seat_remove":
            if hq is None:
                return "Staff HQ is off."
            msg = await hq.restore_seat(user.id, target, d)
            if not msg.endswith("is back."):
                return msg
        elif kind == "seat_change":
            if hq is None:
                return "Staff HQ is off."
            member = self.bot.get_user(target) or await self.bot.fetch_user(target)
            msg = await hq.set_seat(user, member, d.get("team"), d["rank"], "Undo")
            if "is now" not in msg:
                return msg
        elif kind == "warn":
            row = db.one("SELECT * FROM seat_log WHERE id=?", d.get("log_id"))
            if row is None or row["what"].endswith("(removed)"):
                return "Already removed."
            db.run("UPDATE seat_log SET what=?, reason=? WHERE id=?", f"{row['what']} (removed)",
                   f"{row['reason'] or ''} · removed by {user.name}"[:500], row["id"])
        elif kind == "leave":
            lv = db.one("SELECT * FROM hq_leave WHERE id=?", d.get("lid"))
            if lv is None or lv["status"] not in ("approved", "denied"):
                return "That leave isn't decided any more."
            db.run("UPDATE hq_leave SET status='pending', decided_by=NULL WHERE id=?", lv["id"])
            desk = self.bot.get_cog("Desk")
            if desk:
                desk.ask_leave(lv["id"])
        elif kind == "setting":
            msg = teamset.undo(d["log_id"], user.id)
            if msg != "Undone.":
                return msg
        records.mark_undone(rid, user.id)
        if hq:
            await hq.hq_log(f"Undo: {_plain(r['label'])} · by <@{user.id}>")
        return f"Undone. **{undo_head(r)}**"

    # ---------------- commands (Staff HQ only) ----------------
    @app_commands.command(name="undo", description="Take back something you did")
    async def undo_cmd(self, interaction: discord.Interaction):
        rows = records.open_for(interaction.user.id, hqmod.is_boss(interaction.user.id))
        if not rows:
            return await interaction.response.send_message("Nothing to undo right now.", ephemeral=True)
        v = discord.ui.View(timeout=300)
        v.add_item(UndoSelect(rows))
        lines = "\n".join(f"- **{undo_head(r)}**, <t:{int(r['at'])}:R>\n  {records.say(r['label'])}" for r in rows[:10])
        await interaction.response.send_message(f"**What do you want to undo?**\n{lines}", view=v, ephemeral=True,
                                                allowed_mentions=NONE)

    @app_commands.command(name="records", description="What happened before: seats, warnings, safety, hiring")
    @app_commands.choices(view=[app_commands.Choice(name=n, value=k) for k, n in records.VIEWS.items()])
    async def records_cmd(self, interaction: discord.Interaction, view: app_commands.Choice[str],
                          member: discord.User | None = None):
        uid = interaction.user.id
        people = records.visible_people(uid, hqmod.is_boss(uid))
        if people == set():
            return await interaction.response.send_message("Records are for staff with a seat.", ephemeral=True)
        if member and people is not None and member.id not in people:
            return await interaction.response.send_message("You can only see the people you lead.", ephemeral=True)
        await interaction.response.send_message(view=records_view(uid, view.value, member.id if member else None),
                                                ephemeral=True)

    @app_commands.command(name="lift", description="Let someone apply again before their wait ends")
    @app_commands.choices(wait=[app_commands.Choice(name="They broke the rules: 180 days", value="fired"),
                                app_commands.Choice(name="Not this time: 30 days", value="declined")])
    async def lift_cmd(self, interaction: discord.Interaction, member: discord.User,
                       wait: app_commands.Choice[str], reason: str):
        me = interaction.user.id
        s, them = crew.get(me), crew.get(member.id)
        ok = hqmod.is_boss(me) or bool(s and s.status == "active" and (
            s.rank == "ops" or (s.rank == "head" and them is not None and them.team == s.team)))
        if not ok:
            return await interaction.response.send_message("A Head (their own department), Kian or Dalz can do this.", ephemeral=True)
        await interaction.response.defer(ephemeral=True)
        records.lift_wait(member.id, wait.value, me, reason)
        hq = self.hqcog()
        if hq:
            await hq.hq_log(f"Wait lifted ({wait.name}): <@{member.id}> by <@{me}> · {reason[:200]}")
            await hq.dm(member.id, content="You can apply for Airport Simulator staff again in the next hiring round.")
        await interaction.followup.send(f"Done: <@{member.id}> can apply again.", ephemeral=True,
                                        allowed_mentions=NONE)


async def setup(bot):
    gid = hqmod.conf().get("guild_id")
    if not gid:
        return
    bot.add_dynamic_items(RecordsSelect)
    await bot.add_cog(Records(bot), guilds=[discord.Object(int(gid))])
