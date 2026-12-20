"""Warnings: staff warn a member, the bot does the rest.

Hold a message or a name (PC: right click) -> Apps -> **Warn**, or /staff -> Warn a member.
The warnings of the last 30 days decide what happens, by itself:
    1st  a warning          2nd  no chat for 1 hour          3rd  1 day          4th and later  7 days
The first two need one name. From 1 day on a Senior signs first (asbot/signoff.py, kind `timeout`).
**1 hour now** is for when it happens this minute: no chat for 1 hour, whatever the count says.
The same person can't warn the same member twice in a day. Taking a warning away: a Senior or Head who didn't give it.
Everything is written down in Moderation. Members can open a ticket when they think it's wrong.
"""
from __future__ import annotations

import datetime as dt

import discord
from discord import app_commands
from discord.ext import commands

from .. import automod, cards, crew, db, missions as ms, names, signoff, timeline, ui
from ..core import channel, is_staff, launched, log_staff, main_guild_id
from . import hq as hqmod
from .signoff import quote

db.conn().executescript("""
CREATE TABLE IF NOT EXISTS strikes (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL,
    reason TEXT NOT NULL, by_id INTEGER NOT NULL, created REAL NOT NULL, removed INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS strikes_user ON strikes(user_id);
""")

WINDOW_DAYS = 30
STEPS = {1: 0, 2: 1, 3: 24}         # which warning it is -> hours without chat
MAX_HOURS = 7 * 24
TWO_NAMES = 24                      # from this many hours on a Senior signs first
AGAIN_HOURS = 24                    # the same person, the same member: not twice a day


def active(user_id: int):
    return db.q("SELECT * FROM strikes WHERE user_id=? AND removed=0 AND created>? ORDER BY id",
                user_id, db.now() - WINDOW_DAYS * 86400)


def hours_of(n: int) -> int:
    return STEPS.get(n, MAX_HOURS)


def step_text(hours: int) -> str:
    if not hours:
        return "a warning"
    return f"no chat for {hours} hour{'s' if hours != 1 else ''}" if hours < 24 else \
        "no chat for 1 day" if hours < 48 else f"no chat for {hours // 24} days"


def may_warn(user) -> str | None:
    """None = they can warn people, else why not."""
    uid, s = user.id, crew.get(user.id)
    if hqmod.is_boss(uid):
        return None
    if s is not None and s.status == "active":
        if s.rank in ("head", "ops"):
            return None
        if s.team != "support":
            return "Player Support does this. Something is wrong? Press **Emergency** on your desk."
        return "This comes after your first tasks. Press **Ask for help** on your desk, somebody else does it." if ms.still_checked(uid) else None
    return None if not launched() and is_staff(user) else "This is for Player Support."


def may_forgive(user, row) -> str | None:
    """Taking a warning away needs a second person: a Senior or Head who didn't give it."""
    uid, s = user.id, crew.get(user.id)
    if hqmod.is_boss(uid):
        return None
    if row["by_id"] == uid:
        return "You gave this one, so a Senior or Head looks at it."
    ok = s is not None and s.status == "active" and (s.rank in ("head", "ops") or s.team == "support" and s.level >= crew.LEVEL["senior"])
    return None if ok else "A Senior or Head does this."


async def do_warn(guild: discord.Guild, member: discord.Member, reason: str, by: discord.abc.User, hours: int,
                  signer: int | None = None, context: str = "") -> str:
    """Write it down, stop their chat if it's time for that, and tell them. Returns what happened, for staff."""
    db.run("INSERT INTO strikes(user_id, reason, by_id, created) VALUES(?, ?, ?, ?)", member.id, reason, by.id, db.now())
    n, note = len(active(member.id)), ""
    if hours:
        try:
            await member.timeout(dt.timedelta(hours=hours), reason=f"warning {n}: {reason}"[:500])
        except discord.HTTPException:
            note = " The bot couldn't stop their chat: their role is above mine."
    for key, _ in automod.gifs_in(context):
        automod.learn(key, False, by.id)                # warned for a GIF: the bot removes that one from now on
    sup = channel(guild, "support")
    head = "You got a warning" if not hours else f"You can't chat for {step_text(hours).removeprefix('no chat for ')}"
    try:
        await member.send(embed=ui.card(head, f"**Why:** {reason}\n\nIt goes away after {WINDOW_DAYS} days."
                                        + (f"\nThink it's wrong? Open a ticket in {sup.mention}." if sup else ""),
                                        tone="wait" if hours < 24 else "bad"))
    except discord.HTTPException:
        note += " Their DMs are closed, so they didn't get a message."
    timeline.add(member.id, "staff", f"Warning {n} by <@{by.id}>: {reason}")
    second = f"\nSigned by <@{signer}>" if signer else ""
    await log_staff(guild, f"Warning {n} for {member.mention} by <@{by.id}>: {step_text(hours)}\nWhy: {reason}{second}"
                           + (f"\n> {context[:300]}" if context else ""), kind="Moderation")
    return f"{names.who(member.id)} got {step_text(hours)}.{note}" if not hours else \
        f"{names.who(member.id)}: {step_text(hours)}.{note}"


async def warn(interaction: discord.Interaction, member: discord.Member, reason: str, now: bool = False, context: str = "",
               case: int | None = None) -> None:
    uid, tower = interaction.user.id, interaction.client.get_cog("Tower") if case else None
    why = may_warn(interaction.user)
    seat = crew.get(member.id)
    if why is None and (member.bot or is_staff(member) or (seat is not None and seat.status == "active")):
        why = "You can't warn a bot or somebody on staff. Press **Ask for help** on your desk."
    mine = sum(1 for r in active(member.id) if r["by_id"] == uid and db.now() - r["created"] < AGAIN_HOURS * 3600)
    if why is None and not hqmod.is_boss(uid) and mine:
        if member.is_timed_out():
            why = "They can't chat right now already."
        elif not now:
            why = "You warned them today already. It goes on right now? Press **Warn** again and pick **1 hour now**."
        elif mine > 1:
            why = "You stopped them today already. Let somebody else look at it."
    if why:
        return await cards.show(interaction, cards.note("Not this time", why))
    await cards.wait(interaction)        # first: a slow time-out + DM must not look like a failure (= a second warning)
    hours = 1 if now else hours_of(len(active(member.id)) + 1)
    if hours >= TWO_NAMES and not hqmod.is_boss(uid):
        last = active(member.id)
        before = "\n".join(f"- {r['reason'][:120]}" for r in last[-3:])
        sid = signoff.add("timeout", f"warn:{member.id}", uid, f"{member.display_name}: {step_text(hours)}",
                          f"**What they did now**\n{quote(reason)}" + (f"\n{quote(context, 400)}" if context else "")
                          + (f"\n**Warnings before this one**\n{before}" if before else ""), team="support", about=member.id,
                          extra={"uid": member.id, "guild": member.guild.id, "reason": reason, "hours": hours, "context": context})
        signer = "A Senior" if signoff.asked(signoff.get(sid))[0] == "senior" else "The Head" if \
            signoff.asked(signoff.get(sid))[0] == "head" else "Kian or Dalz"
        text = f"This is warning {len(last) + 1} for {names.who(member.id)}: {step_text(hours)}.\n{signer} signs it first. You get a message."
        if tower is not None:
            return await tower.warned(interaction, case, text, reason, hours, True)
        return await cards.show(interaction, cards.note(
            "Handed in", text, small_line="Is it happening right now? Press Warn again and pick 1 hour now."))
    said = await do_warn(member.guild, member, reason, interaction.user, hours, context=context)
    if tower is not None:
        return await tower.warned(interaction, case, said + " The message is gone.", reason, hours, False)
    await cards.show(interaction, cards.note("Done", said + "\nThe bot told them why."))


class WarnModal(discord.ui.Modal, title="Warn"):
    def __init__(self, member: discord.Member, context: str = "", case: int | None = None):
        super().__init__(timeout=900)
        self.member, self.context, self.case = member, context, case     # case = the card at the safety desk it is about
        n = len(active(member.id))
        step = step_text(hours_of(n + 1))
        self.reason = discord.ui.TextInput(max_length=300, min_length=3, placeholder="Like: spamming in chat")
        self.add_item(discord.ui.Label(text="What did they do?", component=self.reason, description="They read this too."))
        self.how = discord.ui.RadioGroup(options=[
            discord.RadioGroupOption(label="The normal step", value="step", default=True,
                                     description=f"They have {n} warning{'s' if n != 1 else ''}. Now: {step}."[:100]),
            discord.RadioGroupOption(label="1 hour now", value="now", description="It's happening right now. No chat for 1 hour.")])
        self.add_item(discord.ui.Label(text="What should happen?", component=self.how))

    async def on_submit(self, interaction: discord.Interaction):
        await warn(interaction, self.member, str(self.reason).strip(), self.how.value == "now", self.context, self.case)


StrikeModal = WarnModal             # /staff still calls it by its old name


class RemoveStrike(discord.ui.Select):
    def __init__(self, rows):
        super().__init__(placeholder="Take a warning away", options=[
            discord.SelectOption(label=r["reason"][:100], value=str(r["id"])) for r in rows[:25]])

    async def callback(self, interaction: discord.Interaction):
        row = db.one("SELECT * FROM strikes WHERE id=?", int(self.values[0]))
        why = "That one is gone already." if row is None or row["removed"] else may_forgive(interaction.user, row)
        if why:
            return await interaction.response.send_message(why, ephemeral=True)
        db.run("UPDATE strikes SET removed=1 WHERE id=?", row["id"])
        await interaction.response.send_message("The warning is gone.", ephemeral=True)
        await log_staff(interaction.guild, f"A warning of <@{row['user_id']}> was taken away by {interaction.user.mention}\n"
                                           f"It said: {row['reason']}", kind="Moderation")


def strikes_line(user_id: int) -> str:
    rows = active(user_id)
    if not rows:
        return "None"
    return f"{len(rows)} in 30 days. The last one: {rows[-1]['reason'][:60]}"


class Strikes(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.menus = [app_commands.ContextMenu(name="Warn", callback=self.warn_member),
                      app_commands.ContextMenu(name="Warn", callback=self.warn_message)]
        for m in self.menus:
            # Discord can't show a menu per role from here: Kian adds the role Player Support once, by hand
            # (Server Settings -> Integrations -> the bot -> Warn). The bot checks the seat on every press anyway.
            m.default_permissions = discord.Permissions(moderate_members=True)
            bot.tree.add_command(m)

    def cog_unload(self):
        for m in self.menus:
            self.bot.tree.remove_command(m.name, type=m.type)

    async def _form(self, interaction: discord.Interaction, member: discord.Member | None, context: str = "") -> None:
        why = may_warn(interaction.user)
        if why is None and member is None:
            why = "They are not in the server any more."
        if why:
            return await cards.show(interaction, cards.note("Not this time", why))
        await interaction.response.send_modal(WarnModal(member, context))

    async def go_warnthem(self, it: discord.Interaction, arg: str) -> None:
        """**Warn them** on a report ticket: the bot knows who it is about."""
        from .tickets import card_data
        tid = int(arg) if arg.isdigit() else 0
        d, g = card_data(tid), self.bot.get_guild(main_guild_id())
        await self._form(it, g.get_member(int(d.get("about_id") or 0)) if g else None, f"ticket {tid:04d}: {d.get('problem') or ''}"[:400])

    async def warn_member(self, interaction: discord.Interaction, member: discord.Member):
        await self._form(interaction, member)

    async def warn_message(self, interaction: discord.Interaction, message: discord.Message):
        await self._form(interaction, interaction.guild.get_member(message.author.id), f"{message.content} ({message.jump_url})")

    # ---------------------------------------------------------------- after the second name (cogs/signoff.py calls these)
    def _case(self, row) -> tuple:
        info = signoff.data(row)
        g = self.bot.get_guild(int(info.get("guild") or main_guild_id()))
        return info, g, g.get_member(int(info["uid"])) if g and info.get("uid") else None

    async def signed_timeout(self, row, by: int) -> str | None:
        info, g, m = self._case(row)
        if m is None:
            return "They left the server already."
        maker = g.get_member(row["maker"]) or self.bot.get_user(row["maker"]) or discord.Object(row["maker"])
        return await do_warn(g, m, info["reason"], maker, int(info["hours"]), signer=by, context=info.get("context") or "")

    async def back_timeout(self, row, by: int, reason: str) -> str | None:
        hq = self.bot.get_cog("HQ")
        if hq is not None:
            await hq.dm(row["maker"], view=cards.note(
                "Not this time", f"**{row['title']}**\n{quote(reason)}\n{names.who(by)} looked at it."))
        return None


async def setup(bot):
    await bot.add_cog(Strikes(bot))
