"""Test sessions: everyone tests the same thing together. Rules + table: asbot/qasessions.py.

- A Senior plans one on My Desk (More -> Plan a test session). Its card goes to #test-board: when, what, **I'll join**.
- 24 h + 15 min before: a DM to everyone who joins. At the start: a thread on the card with **I'm here**, **Test fixes**,
  **Report a bug**, **I did the list**. At the end: what came out, in the thread. It counts as a task for everyone who was
  there and did something.
- Fixes (cogs/retest.py): the form starts filled with the fixes that wait for a test. Each "DEV-12 ..." line is on this
  session's list until it ends; the card shows what came out. Bugs found in it are normal bug cards (cogs/qa.py).
"""
from __future__ import annotations

import discord
from discord.ext import commands, tasks

from .. import cards, crew, db, qasessions as qs, retest
from ..core import channel, guarded, log
from .qa import LogModal, hq_id, level, people

NONE = discord.AllowedMentions.none()
DONE_AFTER_MIN = 20   # "I did the list" counts only after this long


def can_plan(uid: int) -> bool:
    return level(uid) >= crew.LEVEL["senior"]


def tz_of(uid: int) -> int:
    s = crew.get(uid)
    return s.tz_min if s and s.tz_min else int(qs.settings()["default_tz_min"])


def checklist_text(r) -> str:
    """The session's list. A fix on it ("DEV-12 ...") shows its result once someone tested it."""
    items = qs.jl(r["checklist"])
    if not items:
        return "- Play it, and report what breaks."
    return "\n".join(f"- {retest.mark_line(x, r['id'])}" for x in items)


def _test_button(sid: int):
    from .retest import TestButton      # late: cogs/retest.py imports this module
    return TestButton(sid)


def card_view(r) -> cards.CardView:
    joined, st = qs.jl(r["joined"]), r["state"]
    where = f"<#{r['thread_id']}>" if r["thread_id"] else "the thread under this card"
    when = {"planned": f"<t:{int(r['start'])}:F>, <t:{int(r['start'])}:R>\nAbout {r['minutes']} minutes",
            "live": f"**It's on now**, in {where}.", "ended": f"It's over. What came out is in {where}.",
            "cancelled": "**Called off.**"}[st]
    parts = [cards.title(r["title"], when)]
    if st != "cancelled":
        parts += [cards.section("What we test", checklist_text(r)),
                  cards.section("Who joins", f"{people(joined) or 'Nobody yet. Be the first.'}" + (
                      f"\n{r['slots'] - len(joined)} places left" if st == "planned" and len(joined) < r["slots"] else ""))]
    if st == "planned":
        parts.append(cards.row(SessionButton("join", r["id"]), SessionButton("leave", r["id"]), SessionButton("cancel", r["id"])))
    parts.append(cards.small(f"<@{r['host_id']}> runs it." + (" The bot reminds you." if st == "planned" else "")))
    return cards.CardView(cards.container(*parts))


def roll_view(r) -> cards.CardView:
    return cards.CardView(cards.container(
        cards.title("We start", "1. Press **I'm here**.\n2. Press **Test fixes**, and do what the card says.\n"
                                "3. Something new is broken? Press **Report a bug**."),
        cards.section("What we test", checklist_text(r)),
        cards.row(SessionButton("here", r["id"]), _test_button(r["id"]), SessionButton("log", r["id"]),
                  SessionButton("done", r["id"])),
        cards.small("It counts as a task when you were here and tested or reported something.")))


def _help(topic: str):
    from .desk import HelpButton
    return HelpButton(topic)


RESULT = {"pass": "it works", "fail": "still broken", "tested": "tested, a Senior signs it", "wait": "not tested"}


def debrief_view(r, d: dict) -> cards.CardView:
    fixes = d.get("fixes") or []
    done = sum(1 for f in fixes if f[2] != "wait")
    parts = [cards.title("That was it", f"{people(d['present']) or 'Nobody'} {'was' if len(d['present']) < 2 else 'were'} here.")]
    if fixes:
        parts.append(cards.section(f"Fixes tested: {done} of {len(fixes)}", "\n".join(
            f"- {title[:60]}: **{RESULT.get(state, state)}**" for _, title, state, _ in fixes[:15])))
    parts.append(cards.section(f"New bugs: {len(d['bugs'])}", "\n".join(f"- {t}" for _, t in d["bugs"][:15])) if d["bugs"] else
                 cards.section("New bugs", "None found."))
    return cards.CardView(cards.container(*parts, cards.small("Thank you, everyone.")))


# ---------- buttons + form ----------
class PlanModal(discord.ui.Modal, title="Plan a test session"):
    def __init__(self, uid: int):
        super().__init__(timeout=1800)
        self.what = discord.ui.TextInput(max_length=90, placeholder="The cargo doors of the A320")
        self.when = discord.ui.TextInput(max_length=40, placeholder="sat 18:00")
        self.tz = discord.ui.TextInput(max_length=10, default=crew.tz_text(tz_of(uid)))
        self.slots = discord.ui.TextInput(max_length=2, default="8")
        waiting = retest.checklist()          # the host sees what has to be tested; a line they delete stays free
        self.items = discord.ui.TextInput(style=discord.TextStyle.paragraph, required=False, max_length=1000,
                                          placeholder="Open and close every cargo door",
                                          default="\n".join(waiting) if waiting else None)
        self.add_item(discord.ui.Label(text="What do we test?", component=self.what))
        self.add_item(discord.ui.Label(text="When? In your own time.", component=self.when,
                                       description="Like: sat 18:00, tomorrow 6pm, or 2026-12-06 18:00"))
        self.add_item(discord.ui.Label(text="Your time zone", component=self.tz))
        self.add_item(discord.ui.Label(text="How many people can join?", component=self.slots))
        self.add_item(discord.ui.Label(text="The list, one thing per line", component=self.items,
                                       description="The fixes that wait for a test are filled in already."))

    async def on_submit(self, interaction: discord.Interaction):
        async def no(text: str):
            await cards.show(interaction, cards.note("Not saved yet", text))
        tz = crew.parse_tz(self.tz.value)
        if tz is None:
            return await no("The bot can't read that time zone. Try **+2** or **UTC-5**.")
        start = qs.parse_when(self.when.value, tz, db.now())
        if start is None:
            return await no("The bot can't read that time, or it's in the past. Try **sat 18:00** or **tomorrow 6pm**.")
        try:
            slots = int(self.slots.value)
        except ValueError:
            slots = 8
        await cards.wait(interaction)
        r = qs.create(self.what.value, (self.items.value or "").splitlines(), start, slots, interaction.user.id)
        cog: QASessions = interaction.client.get_cog("QASessions")
        fixes = retest.take(retest.ids_in(qs.jl(r["checklist"])), r["id"])
        msg = await cog.post_session(r["id"])
        if msg is None:
            qs.cancel(r["id"])   # no card = nobody can join it
            retest.release(r["id"])
            return await no("The bot couldn't post the card in #test-board. Try again in a minute.")
        crew.work(interaction.user.id, "session", f"qasession:{r['id']}:host")
        cog.fixes_changed()
        on = f"\n{len(fixes)} fix{'es are' if len(fixes) != 1 else ' is'} on the list." if fixes else ""
        await cards.show(interaction, cards.note("Planned", f"<t:{int(start)}:F>, <t:{int(start)}:R>{on}",
                                                 discord.ui.Button(label="Open the card", url=msg.jump_url)))


class PlanButton(discord.ui.DynamicItem[discord.ui.Button], template=r"asbot:qss:plan"):
    def __init__(self):
        super().__init__(discord.ui.Button(label="Plan a session", style=discord.ButtonStyle.primary,
                                           custom_id="asbot:qss:plan"))

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls()

    async def callback(self, interaction: discord.Interaction):
        if not can_plan(interaction.user.id):
            return await cards.show(interaction, cards.note("Seniors plan test sessions"))
        await interaction.response.send_modal(PlanModal(interaction.user.id))


class SessionButton(discord.ui.DynamicItem[discord.ui.Button],
                    template=r"asbot:qss:(?P<act>join|leave|cancel|here|log|done):(?P<id>\d+)"):
    LABELS = {"join": ("I'll join", discord.ButtonStyle.primary), "leave": ("Can't come", discord.ButtonStyle.secondary),
              "cancel": ("Call it off", discord.ButtonStyle.secondary), "here": ("I'm here", discord.ButtonStyle.primary),
              "log": ("Report a bug", discord.ButtonStyle.secondary),
              "done": ("I did the list", discord.ButtonStyle.secondary)}

    def __init__(self, act: str, sid: int):
        label, style = self.LABELS[act]
        super().__init__(discord.ui.Button(label=label, style=style, custom_id=f"asbot:qss:{act}:{sid}"))
        self.act, self.sid = act, sid

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["act"], int(match["id"]))

    async def callback(self, interaction: discord.Interaction):
        cog: QASessions = interaction.client.get_cog("QASessions")
        uid, act = interaction.user.id, self.act

        async def say(head: str, text: str = ""):
            await cards.show(interaction, cards.note(head, text))
        r = qs.get(self.sid)
        if r is None:
            return await say("That one is gone")
        if act == "cancel":
            if uid != r["host_id"] and level(uid) < crew.LEVEL["head"]:
                return await say("Not this time", f"Only <@{r['host_id']}> or the Head can call it off.")
            err = qs.cancel(self.sid)
            if err:
                return await say("Not this time", err)
            await cards.wait(interaction)
            retest.release(self.sid)      # its fixes are free again
            cog.fixes_changed()
            for t in qs.jl(r["joined"]):
                await cog.dm(t, "Called off", f"**{r['title']}** (<t:{int(r['start'])}:F>) doesn't happen.")
            await cog.refresh(self.sid)
            return await say("Called off", "Everyone who joined gets a message.")
        if level(uid) < 1:
            return await say("This is for Quality Assurance")
        if act == "log":
            if r["state"] != "live":
                return await say("It's over", "Press **Report a bug** in #bug-reports.")
            return await interaction.response.send_modal(LogModal(session_id=self.sid))
        if act == "done":   # only after 20+ minutes (no tap in, tap out)
            here = db.one("SELECT at FROM hq_work WHERE ref=?", f"qasession:{self.sid}:here:{uid}")
            if here and db.now() - here["at"] < DONE_AFTER_MIN * 60:
                left = int((here["at"] + DONE_AFTER_MIN * 60 - db.now()) // 60) + 1
                return await say("A little longer", f"You can press this in {left} minute{'s' if left != 1 else ''}.")
        fn = {"join": qs.join, "leave": qs.leave, "here": qs.here, "done": qs.tested}[act]
        err = fn(self.sid, uid)
        if err:
            return await say("Not this time", err)
        if act == "here":             # the clock for the list; the session itself counts at the end (end(), for who tested)
            crew.work(uid, "answered", f"qasession:{self.sid}:here:{uid}")
        await say(*{"join": ("You're in", f"It starts <t:{int(r['start'])}:R>. The bot reminds you."),
                    "leave": ("Okay", "You are off the list."), "here": ("Good to have you", "Now press **Test fixes**."),
                    "done": ("Nice", "You did the whole list.")}[act])
        if act == "here" and isinstance(interaction.channel, discord.Thread):
            try:
                await interaction.channel.add_user(interaction.user)   # somebody who didn't join first: the thread shows in their list
            except discord.HTTPException:
                pass
        await cog.refresh(self.sid)


# ---------- the cog ----------
class QASessions(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        qs.tables()
        bot.add_dynamic_items(PlanButton, SessionButton)
        self.loop.start()

    def cog_unload(self):
        self.loop.cancel()

    def hq(self) -> discord.Guild | None:
        return self.bot.get_guild(hq_id()) if hq_id() else None

    def room(self) -> discord.TextChannel | None:
        g = self.hq()
        return channel(g, "test_board") if g else None

    def fixes_changed(self) -> None:
        """A session took or gave back fixes: the test board redraws."""
        rt = self.bot.get_cog("Retest")
        if rt is not None:
            rt.mark()

    async def dm(self, uid: int, head: str, text: str, link: str | None = None) -> None:
        try:
            u = self.bot.get_user(uid) or await self.bot.fetch_user(uid)
            await u.send(view=cards.note(head, text, *([discord.ui.Button(label="Open it", url=link)] if link else [])))
        except discord.HTTPException:
            pass

    async def post_session(self, sid: int) -> discord.Message | None:
        room, r = self.room(), qs.get(sid)
        if room is None or r is None:
            return None
        try:
            msg = await room.send(view=card_view(r), allowed_mentions=NONE)
        except discord.HTTPException as e:
            log.warning("qa session %s post: %s", sid, e)
            return None
        qs.set_message(sid, room.id, msg.id)
        return msg

    def link(self, r) -> str | None:
        gid = hq_id()
        return f"https://discord.com/channels/{gid}/{r['channel_id']}/{r['msg_id']}" if gid and r["msg_id"] else None

    async def refresh(self, sid: int) -> None:
        r = qs.get(sid)
        if r is None or not r["msg_id"]:
            return
        try:
            ch = self.bot.get_channel(r["channel_id"]) or await self.bot.fetch_channel(r["channel_id"])
            await ch.get_partial_message(r["msg_id"]).edit(view=card_view(r), allowed_mentions=NONE)
        except discord.HTTPException as e:
            log.warning("qa session %s refresh: %s", sid, e)

    async def start(self, sid: int) -> None:
        r = qs.get(sid)
        th = None
        try:
            ch = self.bot.get_channel(r["channel_id"]) or await self.bot.fetch_channel(r["channel_id"])
            th = await ch.get_partial_message(r["msg_id"]).create_thread(name=r["title"][:100], auto_archive_duration=1440)
            qs.set_thread(sid, th.id)
            await th.send(view=roll_view(r), allowed_mentions=NONE)
            for uid in qs.jl(r["joined"]):
                try:
                    await th.add_user(discord.Object(uid))
                except discord.HTTPException:
                    pass
        except (discord.HTTPException, AttributeError) as e:
            log.warning("qa session %s start: %s", sid, e)
        await self.refresh(sid)   # live + the thread link
        for uid in qs.jl(r["joined"]):
            await self.dm(uid, "We start now", f"**{r['title']}**", th.jump_url if th else self.link(r))

    async def end(self, sid: int) -> None:
        r = qs.get(sid)
        d = qs.debrief(sid)
        retest.release(sid)           # what it did not test waits on the test board again
        self.fixes_changed()
        for uid in d["earned"]:
            crew.work(uid, "session", f"qasession:{sid}:{uid}")
        if r["thread_id"]:
            try:
                th = self.bot.get_channel(r["thread_id"]) or await self.bot.fetch_channel(r["thread_id"])
                await th.send(view=debrief_view(r, d), allowed_mentions=NONE)
                await th.edit(archived=True)
            except discord.HTTPException as e:
                log.warning("qa session %s debrief: %s", sid, e)
        await self.refresh(sid)

    @tasks.loop(minutes=1)
    @guarded
    async def loop(self):
        for sid, act in qs.due(db.now()):
            r = qs.get(sid)
            if act == "r24":
                for uid in qs.jl(r["joined"]):
                    await self.dm(uid, "Tomorrow we test together", f"**{r['title']}**\n<t:{int(r['start'])}:F>", self.link(r))
            elif act == "r15":
                for uid in qs.jl(r["joined"]):
                    await self.dm(uid, "It starts in 15 minutes", f"**{r['title']}**\nOpen the test game already.", self.link(r))
            elif act == "start":
                await self.start(sid)
            elif act == "end":
                await self.end(sid)

    @loop.before_loop
    async def _ready(self):
        await self.bot.wait_until_ready()


async def setup(bot):
    await bot.add_cog(QASessions(bot))
