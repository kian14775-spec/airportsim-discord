"""Staff HQ #test-sessions (step 5b): plan a test session, join it, get reminded, roll call in a thread, debrief.
Rules + table: asbot/qasessions.py. Bugs logged in a session are normal QA bug cards (cogs/qa.py) tagged with it.

- #test-sessions holds one pinned guide card with **Plan a session** (Senior QA+, Kian, Dalz: hosting is a
  Senior duty) and one card per
  session: time in everyone's own clock, the checklist, Join 3/8 / Leave / Cancel.
- 24 h + 15 min before: a DM to everyone who joined. At the start: a thread on the card with **I'm here**,
  **Test a fix**, **Log a bug**, **I tested the list**. At the end: a debrief in the thread + #qa-supervisors, Miles
  to the ones who earned it.
- Fixes (cogs/retest.py): the Plan form's checklist starts filled with the fixes that wait on the test board. Each
  "DEV-12 ..." line is on this session's list until it ends; the card shows what came out.
"""
from __future__ import annotations

import discord
from discord.ext import commands, tasks

from .. import cards, crew, db, points, qa, qasessions as qs, retest, ui
from ..core import channel, guarded, log
from .hq import hq_links as hqmod_links
from .qa import LogModal, hq_id, level, people

NONE = discord.AllowedMentions.none()
DONE_AFTER_MIN = 20   # v4: "Done" on a test session counts only after this long on the roll call


def can_plan(uid: int) -> bool:
    return level(uid) >= crew.LEVEL["senior"]


def tz_of(uid: int) -> int:
    s = crew.get(uid)
    return s.tz_min if s and s.tz_min else int(qs.settings()["default_tz_min"])


def checklist_text(r) -> str:
    """The session's list. A fix on it ("DEV-12 ...") shows its result once someone tested it."""
    items = qs.jl(r["checklist"])
    if not items:
        return "- Free testing: play it and log what breaks."
    return "\n".join(f"- {retest.mark_line(x, r['id'])}" for x in items)


def _test_button(sid: int):
    from .retest import TestButton      # late: cogs/retest.py imports this module
    return TestButton(sid)


def card_view(r) -> cards.CardView:
    joined, present = qs.jl(r["joined"]), qs.jl(r["present"])
    st = r["state"]
    when = f"Starts <t:{int(r['start'])}:F> (<t:{int(r['start'])}:R>).\nLasts **{r['minutes']}** minutes."
    head = {"planned": "", "live": "**Live now.** Roll call in " + (f"<#{r['thread_id']}>" if r["thread_id"]
                                                                      else "the thread on this card") + ".",
            "ended": "Ended. The summary is " + (f"here: <#{r['thread_id']}>." if r["thread_id"]
                                                  else "in the thread on this card."),
            "cancelled": "**Cancelled.**"}[st]
    parts = [cards.title(r["title"], when),
             cards.text(f"**Testing:**\n{checklist_text(r)}"),
             cards.text(f"**Joined ({len(joined)} of {r['slots']} places):** {people(joined) or 'nobody yet'}"
                        + (f"\n**Pressed I'm here:** {len(present)}" if st in ("live", "ended") else "")),
             cards.small(f"Host: <@{r['host_id']}>" + (f"\n-# {head}" if head else ""))]
    if st == "planned":
        parts.append(cards.row(SessionButton("join", r["id"]), SessionButton("leave", r["id"]),
                               SessionButton("cancel", r["id"])))
    return cards.CardView(cards.container(*parts, accent=ui.SLATE))


def roll_view(r) -> cards.CardView:
    return cards.CardView(cards.container(
        cards.title("Roll call", "Press **I'm here** now.\n**Test a fix** gives you the next fix to check.\n"
                                 "**Log a bug** for every bug you find (it counts for this session).\n"
                                 "Done with the list? Press **I tested the list**."),
        cards.text(f"**Testing:**\n{checklist_text(r)}"),
        cards.row(SessionButton("here", r["id"]), _test_button(r["id"]), SessionButton("log", r["id"]),
                  SessionButton("done", r["id"])),
        cards.small("To get Miles for this session: press **I'm here**, then test a fix, log a bug or finish the "
                    "list."),
        accent=ui.SLATE))


def upcoming() -> list:
    qs.tables()
    return db.q("SELECT * FROM qa_sessions WHERE state IN ('planned', 'live') ORDER BY start")


def _help(topic: str):
    from .desk import HelpButton
    return HelpButton(topic)


def guide_view(rows=None) -> cards.CardView:
    """#test-sessions: the upcoming sessions and how to join. Planning lives on My Desk and in #qa-supervisors."""
    rows = upcoming() if rows is None else rows
    gid = hq_id()

    def line(r) -> str:
        joined = len(qs.jl(r["joined"]))
        live = " (**live now**)" if r["state"] == "live" else ""
        link = f" [Open the card](https://discord.com/channels/{gid}/{r['channel_id']}/{r['msg_id']})" \
            if (gid and r["channel_id"] and r["msg_id"]) else ""
        return (f"**{r['title']}**{live}\n-# <t:{int(r['start'])}:F> (<t:{int(r['start'])}:R>). "
                f"**{joined}** of **{r['slots']}** places taken.{link}")

    return cards.CardView(cards.container(
        cards.title("Upcoming test sessions", "Testing together on the test build. Times show in your own time."),
        cards.text("\n".join(line(r) for r in rows[:10]) if rows else "No sessions planned right now."),
        cards.divider(),
        cards.text("**Join** on a session's card. You get a DM 24 hours and 15 minutes before. When it starts, a thread "
                   "opens on the card: press **I'm here**, test the list, and report bugs from the thread. Miles go "
                   "to everyone on the roll call who reported a bug or finished the list."),
        cards.row(_help("hb_qa")),
        cards.small(hqmod_links("Senior QA and up plan sessions from My Desk in {#duty_board} or on the test board. "
                                "The form starts filled with the fixes that wait for a test.")), accent=ui.SLATE))


RESULT = {"pass": "works", "fail": "still broken", "wait": "not tested"}


def debrief_text(r, d: dict) -> str:
    bugs = "\n".join(f"- {qa.code(b)}: {t}" for b, t in d["bugs"]) or "- none"
    fixes = d.get("fixes") or []
    done = sum(1 for f in fixes if f[2] != "wait")
    fix_lines = "\n".join(f"- {code}: **{RESULT.get(state, state)}**" + (f" (<@{by}>)" if by and state != "wait" else "")
                           + f" · {title[:60]}" for code, title, state, by in fixes[:15])
    return (f"**Here ({len(d['present'])} of {len(d['joined'])} who joined):** "
            f"{people(d['present']) or 'nobody'}\n"
            f"**No-shows:** {people(d['no_show']) or 'none'}\n"
            f"**Finished the list:** {people(d['done']) or 'nobody'}\n"
            + (f"**Fixes tested ({done} of {len(fixes)}):**\n{fix_lines}\n" if fixes else "")
            + f"**Bugs logged ({len(d['bugs'])}):**\n{bugs}\n"
            f"**Got Miles:** {people(d['earned']) or 'nobody'}\n"
            "-# You get Miles when you press **I'm here** and then test a fix, log a bug or finish the list.")


# ---------- buttons + form ----------
class PlanModal(discord.ui.Modal, title="Plan a test session"):
    what = discord.ui.TextInput(label="What are we testing? (+ build)", max_length=90,
                                placeholder="A320 cargo doors · build 0.9.3")
    when = discord.ui.TextInput(label="When? (your time)", max_length=40, placeholder="sat 18:00, or 2026-12-06 18:00")
    tz = discord.ui.TextInput(label="Your time zone (UTC offset)", max_length=10)
    slots = discord.ui.TextInput(label="Testers needed", max_length=2, default="8")
    items = discord.ui.TextInput(label="Checklist (waiting fixes are filled in)", style=discord.TextStyle.paragraph,
                                 required=False, max_length=1000, placeholder="Open + close every cargo door\n...")

    def __init__(self, uid: int):
        super().__init__()
        self.tz.default = crew.tz_text(tz_of(uid))
        waiting = retest.checklist()          # the host sees what has to be tested; a line they delete stays free
        if waiting:
            self.items.default = "\n".join(waiting)

    async def on_submit(self, interaction: discord.Interaction):
        tz = crew.parse_tz(self.tz.value)
        if tz is None:
            return await interaction.response.send_message("I can't read that time zone. Try **+2** or **UTC-5**.",
                                                           ephemeral=True)
        start = qs.parse_when(self.when.value, tz, db.now())
        if start is None:
            return await interaction.response.send_message(
                "I can't read that time (or it's in the past / more than 60 days away). Try **sat 18:00**, "
                "**tomorrow 6pm** or **2026-12-06 18:00**.", ephemeral=True)
        try:
            slots = int(self.slots.value)
        except ValueError:
            slots = 8
        r = qs.create(self.what.value, (self.items.value or "").splitlines(), start, slots, interaction.user.id)
        cog: QASessions = interaction.client.get_cog("QASessions")
        await interaction.response.defer(ephemeral=True, thinking=True)
        fixes = retest.take(retest.ids_in(qs.jl(r["checklist"])), r["id"])
        msg = await cog.post_session(r["id"])
        if msg is None:
            qs.cancel(r["id"])   # no card = nobody can join it
            retest.release(r["id"])
            return await interaction.followup.send("I couldn't post the card in #test-sessions. Nothing was saved.",
                                                   ephemeral=True)
        crew.work(interaction.user.id, "qa", f"qasession:{r['id']}:host")
        cog.fixes_changed()
        await interaction.followup.send(
            f"Planned for <t:{int(start)}:F> (<t:{int(start)}:R>): {msg.jump_url}"
            + (f"\n**{len(fixes)}** fix{'es are' if len(fixes) != 1 else ' is'} on its list." if fixes else ""),
            ephemeral=True)


class PlanButton(discord.ui.DynamicItem[discord.ui.Button], template=r"asbot:qss:plan"):
    def __init__(self):
        super().__init__(discord.ui.Button(label="Plan a session", style=discord.ButtonStyle.primary,
                                           custom_id="asbot:qss:plan"))

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls()

    async def callback(self, interaction: discord.Interaction):
        if not can_plan(interaction.user.id):
            return await interaction.response.send_message("Senior QA and up plan sessions. Ask yours!",
                                                           ephemeral=True)
        await interaction.response.send_modal(PlanModal(interaction.user.id))


class SessionButton(discord.ui.DynamicItem[discord.ui.Button],
                    template=r"asbot:qss:(?P<act>join|leave|cancel|here|log|done):(?P<id>\d+)"):
    LABELS = {"join": ("Join", discord.ButtonStyle.success), "leave": ("Leave", discord.ButtonStyle.secondary),
              "cancel": ("Cancel", discord.ButtonStyle.danger), "here": ("I'm here", discord.ButtonStyle.success),
              "log": ("Log a bug", discord.ButtonStyle.primary),
              "done": ("I tested the list", discord.ButtonStyle.secondary)}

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
        r = qs.get(self.sid)
        if r is None:
            return await interaction.response.send_message("That session is gone.", ephemeral=True)
        if act == "cancel":
            if uid != r["host_id"] and level(uid) < crew.LEVEL["supervisor"]:
                return await interaction.response.send_message("Only the host or a QA Supervisor can cancel it.",
                                                               ephemeral=True)
            err = qs.cancel(self.sid)
            if err:
                return await interaction.response.send_message(err, ephemeral=True)
            retest.release(self.sid)      # its fixes are free again
            cog.fixes_changed()
            await interaction.response.send_message("Cancelled. Everyone who joined gets a DM.", ephemeral=True)
            for t in qs.jl(r["joined"]):
                await cog.dm(t, f"Cancelled: the test session **{r['title']}** (<t:{int(r['start'])}:F>) was cancelled.")
            return await cog.refresh(self.sid)
        if level(uid) < 1:
            return await interaction.response.send_message("Test sessions are for the QA team.", ephemeral=True)
        if act == "log":
            if r["state"] != "live":
                return await interaction.response.send_message("The session isn't live.", ephemeral=True)
            return await interaction.response.send_modal(LogModal(session_id=self.sid))
        if act == "done":   # v4: Done only after 20+ minutes on the roll call (no tap-in, tap-out)
            here = db.one("SELECT at FROM hq_work WHERE ref=?", f"qasession:{self.sid}:here:{uid}")
            if here and db.now() - here["at"] < DONE_AFTER_MIN * 60:
                left = int((here["at"] + DONE_AFTER_MIN * 60 - db.now()) // 60) + 1
                return await interaction.response.send_message(
                    f"Keep testing a little longer: Done opens {left} min from now.", ephemeral=True)
        fn = {"join": qs.join, "leave": qs.leave, "here": qs.here, "done": qs.tested}[act]
        err = fn(self.sid, uid)
        if err:
            return await interaction.response.send_message(err, ephemeral=True)
        if act in ("here", "done"):   # v4: joining or leaving the list isn't work; the roll call while live is
            crew.work(uid, "qa", f"qasession:{self.sid}:{act}:{uid}")
        reply = {"join": f"You're in. Reminders come by DM. Starts <t:{int(r['start'])}:R>.",
                 "leave": "You left this session.", "here": "You're on the roll call. Happy testing!",
                 "done": "Nice, marked as finished."}[act]
        await interaction.response.send_message(reply, ephemeral=True)
        if act == "here" and isinstance(interaction.channel, discord.Thread):
            try:
                await interaction.channel.add_user(interaction.user)   # walk-ins: the thread shows in their list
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
        return channel(g, "test_sessions") if g else None

    def fixes_changed(self) -> None:
        """A session took or gave back fixes: the test board redraws."""
        rt = self.bot.get_cog("Retest")
        if rt is not None:
            rt.mark()

    async def dm(self, uid: int, text: str) -> None:
        try:
            u = self.bot.get_user(uid) or await self.bot.fetch_user(uid)
            await u.send(embed=ui.card("Test session", text, tone="brand"))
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
        await self.update_board()
        return msg

    async def update_board(self) -> None:
        room = self.room()
        if room is None:
            return
        msg = await cards.post_card("qa_sessions", room, guide_view())
        await cards.pin_quietly(msg)

    async def refresh(self, sid: int) -> None:
        r = qs.get(sid)
        if r is None or not r["msg_id"]:
            return
        try:
            ch = self.bot.get_channel(r["channel_id"]) or await self.bot.fetch_channel(r["channel_id"])
            await ch.get_partial_message(r["msg_id"]).edit(view=card_view(r), allowed_mentions=NONE)
        except discord.HTTPException as e:
            log.warning("qa session %s refresh: %s", sid, e)
        await self.update_board()

    async def start(self, sid: int) -> None:
        r = qs.get(sid)
        th = None
        try:
            ch = self.bot.get_channel(r["channel_id"]) or await self.bot.fetch_channel(r["channel_id"])
            th = await ch.get_partial_message(r["msg_id"]).create_thread(name=f"Session · {r['title']}"[:100],
                                                                          auto_archive_duration=1440)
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
            await self.dm(uid, f"**{r['title']}** is starting now."
                               + (f" Roll call: {th.jump_url}" if th else hqmod_links(" Go to {#test_sessions}.")))

    async def end(self, sid: int) -> None:
        r = qs.get(sid)
        d = qs.debrief(sid)
        retest.release(sid)           # what it did not test waits on the test board again
        self.fixes_changed()
        g = self.hq()
        for uid in d["earned"]:
            m = g.get_member(uid) if g else None
            if m:
                points.award(m, "test_session", f"qasession:{sid}:{uid}", note=r["title"][:80])
        text = debrief_text(r, d)
        view = cards.CardView(cards.container(cards.title(f"Debrief · {r['title']}"), cards.text(text),
                                              accent=ui.SLATE))
        if r["thread_id"]:
            try:
                th = self.bot.get_channel(r["thread_id"]) or await self.bot.fetch_channel(r["thread_id"])
                await th.send(view=view, allowed_mentions=NONE)
                await th.edit(archived=True)
            except discord.HTTPException as e:
                log.warning("qa session %s debrief: %s", sid, e)
        leads = channel(g, "qa_leads") if g else None
        if leads:
            try:
                await leads.send(view=cards.CardView(cards.container(
                    cards.title(f"Session debrief · {r['title']}", f"<t:{int(r['start'])}:F>\nHost: <@{r['host_id']}>"),
                    cards.text(text), accent=ui.SLATE)), allowed_mentions=NONE)
            except discord.HTTPException as e:
                log.warning("qa session %s leads: %s", sid, e)
        await self.refresh(sid)

    @tasks.loop(minutes=1)
    @guarded
    async def loop(self):
        if not self.loop.current_loop:
            await self.update_board()
        for sid, act in qs.due(db.now()):
            r = qs.get(sid)
            if act == "r24":
                for uid in qs.jl(r["joined"]):
                    await self.dm(uid, f"Tomorrow: **{r['title']}** at <t:{int(r['start'])}:F> (<t:{int(r['start'])}:R>).")
            elif act == "r15":
                for uid in qs.jl(r["joined"]):
                    await self.dm(uid, f"In 15 minutes: **{r['title']}**. Get the test build open!")
            elif act == "start":
                await self.start(sid)
            elif act == "end":
                await self.end(sid)

    @loop.before_loop
    async def _ready(self):
        await self.bot.wait_until_ready()


async def setup(bot):
    await bot.add_cog(QASessions(bot))
