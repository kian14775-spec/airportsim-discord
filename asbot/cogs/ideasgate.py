"""#ideas is for ideas only (Kian, 2026-12-11). The rules are in asbot/ideasgate.py; this is what members see.

A new post in #ideas is read by the bot (word rules, no AI):
- an idea: nothing happens.
- a bug report: the bot's card on the post says bugs go in a ticket. **Report it in a ticket** opens the ticket
  form with the member's own words filled in; when the ticket is open the post's pictures go to the ticket and the
  post is removed. **It's an idea** keeps the post and asks staff to have a look (Staff HQ, two buttons).
  No answer in `remove_after_hours`: the post is removed, the author gets their words in a DM, and staff get a log
  line with the words and the pictures. Nothing a member wrote or showed is lost: a file the bot can't copy = the
  post stays and staff are told.
- can't tell: the card asks "idea or bug?". Only the author answers. No answer: the question leaves, the post stays.

Staff can mark a post themselves: right-click a message in it > Apps > "Not an idea: bug report".
Settings: config/bot.yaml `ideas_gate:`. Nothing here pings anyone.
"""
from __future__ import annotations

import asyncio

import discord
from discord import app_commands
from discord.ext import commands, tasks

from .. import cards, db, ideasgate as ig, ui
from ..core import channel, guarded, is_staff, log, log_card, log_staff
from . import tickets as tk

NONE = discord.AllowedMentions.none()
FILES, SHOT_BYTES, SHOTS_TOTAL = 6, 8_000_000, 24_000_000   # a post's pictures and clips the bot can send again
RULE = "#ideas is for ideas. Bugs go in a ticket, so the team can check them and pass them to the developers."


def gate_view(row) -> cards.CardView:
    tid = row["thread_id"]
    if row["verdict"] == "bug":
        parts = [cards.title("This looks like a bug report"), cards.text(RULE),
                 cards.row(GateButton("ticket", tid, "Report it in a ticket"), GateButton("idea", tid)),
                 cards.small(f"Your words are filled in already. No answer? This post is removed "
                             f"<t:{int(row['until'])}:R>.")]
    else:
        parts = [cards.title("Is this an idea or a bug?"), cards.text(RULE),
                 cards.row(GateButton("idea", tid), GateButton("ticket", tid, "It's a bug")),
                 cards.small("Only the author can answer.")]
    return cards.CardView(cards.container(*parts, accent=ui.SLATE))


def staff_view(tid: int) -> discord.ui.View:
    v = discord.ui.View(timeout=None)
    v.add_item(StaffButton("remove", tid))
    v.add_item(StaffButton("keep", tid))
    return v


class MoveModal(tk.IssueModal):
    """The ticket form, started from a post in #ideas: the member's words are in it already."""

    def __init__(self, topic: dict, known_roblox: bool, thread_id: int, words: str):
        super().__init__(topic, known_roblox)
        self.thread_id = thread_id
        self.details.default = words[:ig.FORM] or None

    async def on_submit(self, interaction: discord.Interaction):
        since = db.now() - 2
        await super().on_submit(interaction)                 # the normal road: every ticket rule applies
        t = tk.open_ticket_for(interaction.user.id)
        gate = interaction.client.get_cog("IdeasGate")
        if gate is not None and t is not None and t["created"] >= since:
            await gate.moved(self.thread_id, t)


class GateButton(discord.ui.DynamicItem[discord.ui.Button], template=r"asbot:ig:(?P<act>ticket|idea):(?P<tid>\d+)"):
    def __init__(self, act: str, tid: int, label: str | None = None):
        label = label or ("It's an idea" if act == "idea" else "Report it in a ticket")
        style = discord.ButtonStyle.primary if act == "ticket" else discord.ButtonStyle.secondary
        super().__init__(discord.ui.Button(label=label, style=style, custom_id=f"asbot:ig:{act}:{tid}"))
        self.act, self.tid = act, tid

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["act"], int(match["tid"]))

    async def callback(self, interaction: discord.Interaction):
        row, user = ig.get(self.tid), interaction.user
        if row is None or row["state"] != "open":
            return await interaction.response.send_message("This is sorted already.", ephemeral=True)
        author = user.id == row["author_id"]
        mod = is_staff(user) or (isinstance(user, discord.Member) and hasattr(interaction.channel, "permissions_for")
                                 and interaction.channel.permissions_for(user).manage_threads)
        if self.act == "ticket":
            if not author:
                return await interaction.response.send_message("Only the author of this post can do that.",
                                                               ephemeral=True)
            cog = interaction.client.get_cog("Tickets")
            blocked = cog.blocked_reason(user) if cog else "Support isn't running right now. Try again in a minute."
            if blocked:
                return await interaction.response.send_message(
                    f"{blocked}\nYou can tell the team about this bug there too.", ephemeral=True)
            topics = tk.topics()
            topic = topics.get("bug") or next(iter(topics.values()))
            return await interaction.response.send_modal(
                MoveModal(topic, tk.knows_roblox(interaction), self.tid, ig.fill(row["title"], row["text"])))
        if not (author or mod):
            return await interaction.response.send_message("Only the author of this post can answer.", ephemeral=True)
        gate = interaction.client.get_cog("IdeasGate")
        await gate.keep(interaction, row, by_staff=not author)


class StaffButton(discord.ui.DynamicItem[discord.ui.Button], template=r"asbot:igs:(?P<act>remove|keep):(?P<tid>\d+)"):
    """Staff HQ: the author says idea, the bot read a bug report. One press decides."""

    def __init__(self, act: str, tid: int):
        label, style = (("Remove the post", discord.ButtonStyle.danger) if act == "remove"
                        else ("Keep it: it's an idea", discord.ButtonStyle.secondary))
        super().__init__(discord.ui.Button(label=label, style=style, custom_id=f"asbot:igs:{act}:{tid}"))
        self.act, self.tid = act, tid

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["act"], int(match["tid"]))

    async def callback(self, interaction: discord.Interaction):
        gate = interaction.client.get_cog("IdeasGate")
        row = ig.get(self.tid)
        if row is None or gate is None:
            return await interaction.response.send_message("The bot doesn't know this post any more.", ephemeral=True)
        await interaction.response.defer()
        if self.act == "remove":
            done = await gate.remove(row, by=interaction.user)
            said = "Removed" if done else "The post was gone already. Noted"
        else:
            said = "Kept as an idea"
        e = interaction.message.embeds[0] if interaction.message and interaction.message.embeds else None
        try:
            if e is not None:
                e.description = (e.description or "") + f"\n-# {said} by <@{interaction.user.id}>"
                await interaction.edit_original_response(embed=e, view=None)
            else:
                await interaction.edit_original_response(view=None)
        except discord.HTTPException as err:
            log.warning("ideas gate: staff card: %s", err)


class IdeasGate(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        ig.tables()
        bot.add_dynamic_items(GateButton, StaffButton)
        self.menu = app_commands.ContextMenu(name="Not an idea: bug report", callback=self.mark_menu)
        self.menu.guild_only = True
        self.menu.default_permissions = discord.Permissions(moderate_members=True)   # like the other staff menus
        bot.tree.add_command(self.menu)
        self.loop.start()

    def cog_unload(self):
        self.loop.cancel()
        self.bot.tree.remove_command(self.menu.name, type=self.menu.type)

    # ---------- helpers ----------
    @property
    def guild(self) -> discord.Guild | None:
        return self.bot.get_guild(self.bot.guild_id)

    def forum(self, guild: discord.Guild | None):
        return channel(guild, "feedback") if guild else None

    async def thread(self, thread_id: int) -> discord.Thread | None:
        g = self.guild
        th = g.get_thread(thread_id) if g else None
        if th is None and g is not None:
            try:
                th = await g.fetch_channel(thread_id)
            except discord.HTTPException:
                return None
        return th if isinstance(th, discord.Thread) else None

    async def starter(self, thread: discord.Thread) -> discord.Message | None:
        for _ in range(5):                                   # the first message can lag a moment behind the post
            try:
                return thread.starter_message or await thread.fetch_message(thread.id)
            except discord.NotFound:
                await asyncio.sleep(1)
            except discord.HTTPException:
                return None
        return None

    async def say(self, text: str, **kw) -> None:
        g = self.guild
        if g is not None:
            await log_staff(g, text, kind="Moderation", event="ideas_gate", **kw)

    async def media(self, th: discord.Thread, author_id: int | None) -> tuple[list, int]:
        """The author's pictures and clips in a post -> (the ones the bot can send again, how many it can't)."""
        shots = []
        async for m in th.history(limit=50, oldest_first=True):
            if m.author.id == author_id:
                shots += [a for a in m.attachments if (a.content_type or "").startswith(("image/", "video/"))]
        small, total = [], 0
        for a in shots:
            if a.size <= SHOT_BYTES and len(small) < FILES and total + a.size <= SHOTS_TOTAL:
                small.append(a)
                total += a.size
        return small, len(shots) - len(small)

    async def drop_card(self, th: discord.Thread, row) -> None:
        if row["card_id"]:
            try:
                await th.get_partial_message(row["card_id"]).delete()
            except discord.HTTPException:
                pass

    # ---------- a new post ----------
    @commands.Cog.listener()
    async def on_thread_create(self, thread: discord.Thread):
        fb = self.forum(thread.guild)
        if fb is None or thread.parent_id != fb.id or not ig.settings()["enabled"]:
            return
        if self.bot.user and thread.owner_id == self.bot.user.id:        # /suggest posts are read before they post
            return
        first = await self.starter(thread)
        verdict = ig.judge(thread.name, first.content if first else "")
        if verdict.kind != "idea":
            await self.flag(thread, thread.owner_id, verdict.kind, first.content if first else "", verdict.reason())

    @commands.Cog.listener()
    async def on_raw_thread_delete(self, payload: discord.RawThreadDeleteEvent):
        ig.close(payload.thread_id, "gone")

    async def flag(self, thread: discord.Thread, author_id: int | None, kind: str, text: str, why: str,
                   by: discord.abc.User | None = None) -> None:
        """The bot's card goes on the post. A bug report is also noted for staff."""
        row = ig.flag(thread.id, author_id, kind, thread.name, text, why, db.now())
        try:
            msg = await thread.send(view=gate_view(row), allowed_mentions=NONE)
            ig.set_card(thread.id, msg.id)
        except discord.HTTPException as e:
            log.warning("ideas gate: card on %s: %s", thread.id, e)
            ig.close(thread.id, "gone", "the card could not be posted")
            return
        if kind == "bug":
            who = f"<@{author_id}>" if author_id else "someone"
            marked = f"\n-# marked by <@{by.id}>" if by else ""
            await self.say(f"**#ideas: a post reads like a bug report**\n**{thread.name[:150]}** by {who}\n"
                           f"{thread.jump_url}\nWhy: {why}.\nThe author is sent to a ticket. No answer: the post is "
                           f"removed <t:{int(row['until'])}:R>.\n-# The bot is wrong? Press **It's an idea** on the "
                           f"post.{marked}")

    # ---------- the answers ----------
    async def keep(self, interaction: discord.Interaction, row, by_staff: bool) -> None:
        if not ig.close(row["thread_id"], "kept", "staff" if by_staff else "author"):
            return await interaction.response.send_message("This is sorted already.", ephemeral=True)
        appeal = row["verdict"] == "bug" and not by_staff
        await interaction.response.send_message(
            "Thanks. It stays for now, and a staff member has a look." if appeal else
            "Thanks, it stays here as an idea.", ephemeral=True)
        try:
            if interaction.message is not None:
                await interaction.message.delete()
        except discord.HTTPException:
            pass
        if appeal:
            await self.appeal(row, getattr(interaction.channel, "jump_url", ""))

    async def appeal(self, row, url: str) -> None:
        """Staff HQ: the author says idea, the bot read a bug report. Two buttons, one press."""
        e = log_card("#ideas: idea or bug report?",
                     f"**{row['title'][:150]}** by <@{row['author_id']}>\n> {ig.quote(row['text']) or '(no text)'}\n"
                     f"{url}\nThe author says it is an idea. The bot read a bug report: {row['why']}.")
        await self.say("", embed=e, view=staff_view(row["thread_id"]))

    async def said_idea(self, thread: discord.Thread, author_id: int, text: str, why: str) -> None:
        """/suggest: the bot read a bug report, the member posted it as an idea anyway. Staff have a look."""
        ig.flag(thread.id, author_id, "bug", thread.name, text, why, db.now())
        ig.close(thread.id, "kept", "author")
        await self.appeal(ig.get(thread.id), thread.jump_url)

    async def moved(self, thread_id: int, t) -> None:
        """The author opened a ticket from the post: its pictures go to the ticket, the post goes."""
        if not ig.close(thread_id, "moved", f"ticket {t['id']}"):
            return
        row, th = ig.get(thread_id), await self.thread(thread_id)
        if th is None:
            return
        left = 0                                             # files that could not go along
        try:
            shots, left = await self.media(th, row["author_id"])
            cog = self.bot.get_cog("Tickets")
            desk = await cog.fetch_thread(t["thread_id"]) if cog and t["thread_id"] and shots else None
            if shots and desk is None:
                left += len(shots)
            elif shots:
                user = self.bot.get_user(row["author_id"])
                e = discord.Embed(description="*(attachment)*", colour=discord.Colour(tk.AMBER))
                e.set_author(name=f"{user.display_name if user else 'Member'} (member)",
                             icon_url=user.display_avatar.url if user else None)
                await desk.send("-# From their post in #ideas.", embed=e, allowed_mentions=NONE,
                                files=[await a.to_file() for a in shots])
        except discord.HTTPException as err:
            log.warning("ideas gate: files of %s to ticket %s: %s", thread_id, t["id"], err)
            left = left or 1
        if left:                                             # the post stays until a person saved them
            await self.drop_card(th, row)
            return await self.say(f"**#ideas: a bug report is ticket {t['id']:04d} now, but {left} of its files could "
                                  f"not be copied**\n{th.jump_url}\nSave them from the post, then delete the post.")
        try:
            await th.delete(reason=f"Bug report: now ticket {t['id']:04d}")
        except discord.HTTPException as err:
            log.warning("ideas gate: delete %s: %s", thread_id, err)

    async def remove(self, row, by: discord.abc.User | None = None) -> bool:
        """The post goes. The author gets their own words in a DM (so nothing they wrote is lost), staff a log line."""
        tid = row["thread_id"]
        if row["state"] not in ("open", "kept", "quiet"):
            return False
        th = await self.thread(tid)
        files, left = [], 0
        if th is not None:
            try:                                             # what they showed goes to staff with the log line
                shots, left = await self.media(th, row["author_id"])
                files = [await a.to_file() for a in shots]
            except discord.HTTPException as err:
                log.warning("ideas gate: files of %s: %s", tid, err)
            try:
                await th.delete(reason="Bug report in #ideas: bugs go in a ticket")
            except discord.NotFound:
                th = None
            except discord.HTTPException as err:             # Discord said no: the timer tries again in an hour
                log.warning("ideas gate: delete %s: %s", tid, err)
                db.run("UPDATE ideas_gate SET until=? WHERE thread_id=? AND state='open'", db.now() + 3600, tid)
                return False
        db.run("UPDATE ideas_gate SET state=?, note=?, done=? WHERE thread_id=?", "removed" if th else "gone",
               f"by {by.id}" if by else "no answer", db.now(), tid)
        if th is None:
            return False
        await self.tell(row)
        who = f"<@{row['author_id']}>" if row["author_id"] else "someone"
        tail = f"\n-# removed by <@{by.id}>" if by else "\n-# They did not answer the bot and opened no ticket."
        if left:
            tail += f" {left} file{'s' if left != 1 else ''} too big to keep."
        await self.say(f"**#ideas: a bug report was removed**\n**{row['title'][:150]}** by {who}\n"
                       f"> {ig.quote(row['text']) or '(no text)'}{tail}", **({"files": files} if files else {}))
        return True

    async def tell(self, row) -> None:
        if not row["author_id"]:
            return
        g = self.guild
        sup = channel(g, "support") if g else None
        where = sup.mention if sup else "#support"
        words = ig.quote(ig.fill(row["title"], row["text"]), 900)
        view = cards.CardView(cards.container(
            cards.title("Your post in #ideas was removed"),
            cards.text(f"It read like a bug report, and #ideas is for ideas only.\nBugs go in a ticket: pick "
                       f"**Bug or glitch** in {where}. The team passes it to the developers."),
            cards.divider(),
            cards.small("What you wrote, to copy:"),
            cards.text(f">>> {words}"),
            accent=ui.SLATE))
        try:
            user = self.bot.get_user(row["author_id"]) or await self.bot.fetch_user(row["author_id"])
            await user.send(view=view)
        except discord.HTTPException:
            pass                                             # DMs closed: the log line in Staff HQ has their words

    async def unask(self, row) -> None:
        if not ig.close(row["thread_id"], "quiet"):
            return
        th = await self.thread(row["thread_id"])
        if th is not None:
            await self.drop_card(th, row)

    # ---------- staff: mark a post by hand ----------
    async def mark_menu(self, interaction: discord.Interaction, message: discord.Message):
        th = interaction.channel
        fb = self.forum(interaction.guild)
        user = interaction.user
        if not (is_staff(user) or (isinstance(th, discord.Thread) and th.permissions_for(user).manage_threads)):
            return await interaction.response.send_message("Staff only.", ephemeral=True)
        if fb is None or not isinstance(th, discord.Thread) or th.parent_id != fb.id:
            return await interaction.response.send_message("This works on a post in #ideas.", ephemeral=True)
        old = ig.get(th.id)
        if old is not None and old["state"] == "open" and old["verdict"] == "bug":
            return await interaction.response.send_message("The bot's card is on this post already.", ephemeral=True)
        await interaction.response.defer(ephemeral=True)
        if old is not None and old["state"] == "open":       # the bot only asked: the question goes, the card comes
            await self.unask(old)
        first = await self.starter(th)
        author = db.kv_get(f"feedback_author:{th.id}") or th.owner_id
        await self.flag(th, author, "bug", first.content if first else "", "a staff member marked it", by=user)
        await interaction.followup.send("Done. The author is sent to a ticket; with no answer the post is removed "
                                        f"in {ig.settings()['remove_after_hours']} hours.", ephemeral=True)

    # ---------- the timer ----------
    @tasks.loop(minutes=5)
    @guarded
    async def loop(self):
        if self.guild is None:
            return
        for row in ig.due(db.now()):
            if row["verdict"] == "bug":
                await self.remove(row)
            else:
                await self.unask(row)

    @loop.before_loop
    async def _ready(self):
        await self.bot.wait_until_ready()


async def setup(bot):
    await bot.add_cog(IdeasGate(bot))
