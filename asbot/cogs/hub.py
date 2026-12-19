"""/help for members and /staff for the team: one tidy card each instead of many commands.
The live staff card (with its report menu) lives in stats.py.
"""
from __future__ import annotations

import datetime as dt

import discord
from discord import app_commands
from discord.ext import commands

from .. import cards, db, names, timeline, ui
from ..core import is_staff
from .community import LiveryPick, kits
from .forums import FeedbackModal, RpModal
from .news import PINGS, STATES, TARGETS
from .tickets import AppealModal, TopicSelect
from .verify import ROLE_GROUPS, RoleGroupSelect, start_verify


def _private(view_items) -> discord.ui.View:
    v = discord.ui.View(timeout=600)
    for item in view_items:
        v.add_item(item)
    return v


class Do(discord.ui.Button):
    """A button whose click runs `fn(interaction)` (for short-lived private panels)."""

    def __init__(self, label: str, fn, style=discord.ButtonStyle.secondary):
        super().__init__(label=label, style=style)
        self.fn = fn

    async def callback(self, interaction: discord.Interaction):
        await self.fn(interaction)


# ---------------- members: /help ----------------
async def _roles(interaction: discord.Interaction):
    items = [RoleGroupSelect(g) for g, (key, _, _) in ROLE_GROUPS.items()]
    await interaction.response.send_message("Pick what pings you and what you play on:",
                                            view=_private(items), ephemeral=True)


async def _profile(interaction: discord.Interaction):
    from .profile import profile_card
    await interaction.response.defer(ephemeral=True, thinking=True)
    await interaction.followup.send(view=await profile_card(interaction.user), ephemeral=True)


async def _support(interaction: discord.Interaction):
    await interaction.response.send_message("What do you need help with?",
                                            view=_private([TopicSelect(), AppealButton()]), ephemeral=True)


async def _airline(interaction: discord.Interaction):
    await interaction.response.send_message("What kind of server is it?", view=_private([AirlineKind()]),
                                            ephemeral=True)


async def _templates(interaction: discord.Interaction):
    if not kits():
        return await interaction.response.send_message("Templates are being added. Check back soon.", ephemeral=True)
    await interaction.response.send_message("Which plane or vehicle do you want to paint?",
                                            view=_private([LiveryPick()]), ephemeral=True)


def help_card() -> cards.CardView:
    return cards.CardView(cards.container(
        cards.title("How can we help?", "Everything you can do here, in one place. Only you can see this."),
        cards.divider(),
        cards.section("Your account", "**Verify** your Roblox account, set **your roles** and see **your "
                                      "profile** (show it off with `/profile`)."),
        cards.row(Do("Verify", start_verify, discord.ButtonStyle.success), Do("My roles", _roles),
                  Do("My profile", _profile), Do("Get support", _support, discord.ButtonStyle.primary)),
        cards.divider(),
        cards.section("The game", "Share an **idea**, report a **bug**, post **your airline** or grab a "
                                  "**livery template**."),
        cards.row(Do("Suggest an idea", lambda i: i.response.send_modal(FeedbackModal("Suggestion"))),
                  Do("Report a bug", lambda i: i.response.send_modal(FeedbackModal("Bug"))),
                  Do("My airline post", _airline), Do("Livery templates", _templates)),
        accent=ui.BRAND, banner_name="help"), timeout=None)   # members often click long after opening it


class AppealButton(discord.ui.Button):
    def __init__(self):
        super().__init__(label="Appeal a game ban", style=discord.ButtonStyle.secondary)

    async def callback(self, interaction: discord.Interaction):
        blocked = interaction.client.get_cog("Tickets").blocked_reason(interaction.user)
        if blocked:
            return await interaction.response.send_message(blocked, ephemeral=True)
        await interaction.response.send_modal(AppealModal())


class AirlineKind(discord.ui.Select):
    def __init__(self):
        super().__init__(placeholder="Airline, airport or cargo?",
                         options=[discord.SelectOption(label=k) for k in ("Airline", "Airport", "Cargo")])

    async def callback(self, interaction: discord.Interaction):
        await interaction.response.send_modal(RpModal(self.values[0], hiring=False, logo=None))


# ---------------- staff: /staff ----------------
# Everybody with a seat lands on My Desk. The tools are for Heads, Kian and Dalz (and the old staff until launch day).
ACTIONS = [("announce", "Post an announcement", "In announcements, dev-logs or socials"),
           ("status", "Game status", "All good, issues, down or maintenance"),
           ("issues", "Known issues and the next update", "What the support card shows"),
           ("event", "Plan an event", "The post, the reminder and the recap go by themselves"),
           ("contest", "Livery of the Month", "Start it, end it, or draw the board again"),
           ("member", "Look up a member", "Their Roblox name, tickets and warnings"),
           ("tickets", "Find a ticket", "Open and closed ones"),
           ("answers", "Help Center answers", "See them, add one, take one away"),
           ("today", "Today's numbers", "Joins, visits and tickets so far"),
           ("stats", "Support this month", "Tickets and ratings"),
           ("health", "Is the bot okay?", "How fast it is, and since when it runs")]


class StaffMenu(discord.ui.Select):
    def __init__(self, boss: bool = True):
        # liveries are for Kian and Dalz only
        super().__init__(placeholder="Pick a tool", options=[
            discord.SelectOption(label=label, value=key, description=desc) for key, label, desc in ACTIONS
            if boss or key != "contest"])

    async def callback(self, interaction: discord.Interaction):
        bot, act = interaction.client, self.values[0]
        if act == "tickets":
            from .. import ticketlist
            return await ticketlist.send(interaction)
        if act == "event":
            from .events import PlanModal
            return await interaction.response.send_modal(PlanModal(interaction.user.id))
        if act == "announce":
            return await interaction.response.send_message("**Post an announcement**\nPick where it goes. Then press **Write it**.",
                                                           view=AnnounceSetup(), ephemeral=True)
        if act == "status":
            return await interaction.response.send_message("**Game status**\nPlayers see it in #support.",
                                                           view=_private([StatusPick()]), ephemeral=True)
        if act == "issues":
            return await interaction.response.send_modal(IssuesModal())
        if act == "contest":
            return await interaction.response.send_message("**Livery of the Month**\nIt starts and ends by itself on the 1st. "
                                                           "Here you can do it by hand.", view=ContestView(), ephemeral=True)
        if act == "member":
            return await interaction.response.send_message("**Look up a member**", view=_private([MemberPick()]), ephemeral=True)
        if act == "today":   # 3 Roblox calls: answer first, they can take longer than Discord waits
            await interaction.response.defer(ephemeral=True, thinking=True)
            return await interaction.followup.send(view=await bot.get_cog("Stats").so_far(), ephemeral=True)
        if act == "answers":
            from .answers import list_card
            rows = db.q("SELECT * FROM faq ORDER BY hits DESC, id DESC")
            items = [AddAnswerButton()] + ([AnswerRemove(rows)] if rows else [])
            return await interaction.response.send_message(embed=list_card(), view=_private(items), ephemeral=True)
        if act == "stats":
            e = bot.get_cog("Tickets").stats_embed(dt.datetime.now(dt.timezone.utc))
            return await interaction.response.send_message(embed=e, ephemeral=True)
        if act == "health":
            return await interaction.response.send_message(bot.get_cog("Health").summary(), ephemeral=True)


class AnnounceSetup(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=600)
        self.where, self.ping = next(iter(TARGETS)), "none"

    @discord.ui.select(placeholder="Where does it go?", options=[discord.SelectOption(label=k) for k in TARGETS])
    async def pick_where(self, interaction: discord.Interaction, sel: discord.ui.Select):
        self.where = sel.values[0]
        await interaction.response.defer()

    @discord.ui.select(placeholder="Who gets a ping? Nobody, if you pick nothing", options=[
        discord.SelectOption(label="nobody" if k == "none" else k, value=k) for k in PINGS])
    async def pick_ping(self, interaction: discord.Interaction, sel: discord.ui.Select):
        self.ping = sel.values[0]
        await interaction.response.defer()

    @discord.ui.button(label="Write it", style=discord.ButtonStyle.primary)
    async def write(self, interaction: discord.Interaction, _):
        await interaction.client.get_cog("News").start_announce(interaction, self.where, self.ping)


class StatusPick(discord.ui.Select):
    def __init__(self):
        super().__init__(placeholder="Game status", options=[
            discord.SelectOption(label=v[0], value=k) for k, v in STATES.items()])

    async def callback(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)   # the support card is redrawn first
        await interaction.client.get_cog("News").set_state(self.values[0])
        await interaction.followup.send(f"Status set: {STATES[self.values[0]][0]}.", ephemeral=True)


class IssuesModal(discord.ui.Modal, title="Support card"):
    add = discord.ui.TextInput(label="What is broken right now?", required=False, max_length=200)
    remove = discord.ui.TextInput(label="Take one away (a word from it, or: all)", required=False, max_length=100)
    nxt = discord.ui.TextInput(label="When is the next update?", required=False, max_length=80,
                               placeholder="Fri 7 Nov, 6pm UK")

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)   # the support card is redrawn first
        await interaction.client.get_cog("News").edit_status(
            add=self.add.value.strip(), remove=self.remove.value.strip(),
            next_update=self.nxt.value.strip() if self.nxt.value.strip() else None)
        await interaction.followup.send("Support card updated.", ephemeral=True)


class ContestView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=600)

    @discord.ui.button(label="Start", style=discord.ButtonStyle.success)
    async def start(self, interaction: discord.Interaction, _):
        await interaction.client.get_cog("Community").contest_start(interaction)

    @discord.ui.button(label="End it, pick the winner", style=discord.ButtonStyle.danger)
    async def end(self, interaction: discord.Interaction, _):
        await interaction.client.get_cog("Community").contest_end(interaction)

    @discord.ui.button(label="Draw the board again", style=discord.ButtonStyle.secondary)
    async def refresh(self, interaction: discord.Interaction, _):
        await interaction.response.send_message("Refreshing.", ephemeral=True)
        await interaction.client.get_cog("Forums").contest_board()


class AddAnswerButton(discord.ui.Button):
    def __init__(self):
        super().__init__(label="Add an answer", style=discord.ButtonStyle.success)

    async def callback(self, interaction: discord.Interaction):
        from .answers import AnswerModal
        await interaction.response.send_modal(AnswerModal())


class AnswerRemove(discord.ui.Select):
    def __init__(self, rows):
        super().__init__(placeholder="Remove an answer", options=[
            discord.SelectOption(label=f"{r['id']}: {r['keywords'][:80]}", value=str(r["id"])) for r in rows[:25]])

    async def callback(self, interaction: discord.Interaction):
        from .. import faq
        faq.remove(int(self.values[0]))
        await interaction.response.send_message("It's gone. Players don't get it any more.", ephemeral=True)


class MemberPick(discord.ui.UserSelect):
    def __init__(self):
        super().__init__(placeholder="Pick a member")

    async def callback(self, interaction: discord.Interaction):
        m = self.values[0]
        link = db.one("SELECT * FROM links WHERE discord_id=?", m.id)
        from ..transcripts import HistoryButton, readable
        tickets = readable(interaction.user, db.q("SELECT * FROM tickets WHERE user_id=? ORDER BY id DESC", m.id))[:5]
        roblox = (f"[{link['roblox_name']}](https://www.roblox.com/users/{link['roblox_id']}/profile), "
                  f"linked <t:{int(link['linked_at'])}:R>") if link else "Not linked"
        tl = ", ".join(f"{t['id']:04d}{' ★' + str(t['rating']) if t['rating'] else ''}" for t in tickets) or "None"
        joined = f"<t:{int(m.joined_at.timestamp())}:R>" if getattr(m, "joined_at", None) else "-"
        from .strikes import RemoveStrike, active, strikes_line
        e = ui.card(m.display_name, ui.kv(("Discord", m.mention), ("Roblox", roblox), ("Joined", joined),
                                          ("Tickets", tl), ("Warnings", strikes_line(m.id))), thumb=m.display_avatar.url)
        e.add_field(name="Timeline", value=names.swap(timeline.lines(m.id), 1024) or "Nothing yet.", inline=False)
        v = discord.ui.View(timeout=600)
        if tickets:
            v.add_item(HistoryButton(m.id))
        if active(m.id):
            v.add_item(RemoveStrike(active(m.id)))
        await interaction.response.send_message(embed=e, view=v, ephemeral=True)


# ---------------- cog ----------------
class Hub(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @property
    def guild(self) -> discord.Guild:
        return self.bot.get_guild(self.bot.guild_id)

    @app_commands.command(description="Everything you can do here, in one place")
    async def help(self, interaction: discord.Interaction):
        await interaction.response.send_message(view=help_card(), files=cards.files_for("help"), ephemeral=True)

    @app_commands.command(description="Staff tools")
    @app_commands.default_permissions(moderate_members=True)
    async def staff(self, interaction: discord.Interaction):
        from .. import crew
        from .desk import GoButton
        from .hq import can_work, is_boss
        u = interaction.user.id
        desk, s = self.bot.get_cog("Desk"), crew.get(u)
        if desk and s and s.status in ("active", "paused") and not desk.is_lead(u):
            return await desk.open(interaction)
        if not is_staff(interaction.user):
            return await interaction.response.send_message("Staff only.", ephemeral=True)
        view = cards.CardView(cards.container(
            cards.title("Tools", "Only you can see this."), cards.row(StaffMenu(is_boss(u))),
            cards.row(GoButton("desk", label="Open my desk", main=True)) if desk and can_work(u) else None), timeout=600)
        await interaction.response.send_message(view=view, ephemeral=True)


async def setup(bot):
    await bot.add_cog(Hub(bot))
