"""Staff HQ #bug-reports (step 5a): one post per bug with a card that says what to press. Rules: asbot/qa.py.

- Testers make a post in #bug-reports (or press **Log a bug** on the pinned guide); support staff press **Send to QA**
  on a player's bug ticket; `/qa import` copies the open bugs from the old QA server once (reporter kept).
- Card buttons: I can reproduce · Can't reproduce · Duplicate · Confirm (Senior QA+, picks S1-S4 -> a Dev Desk item,
  P = S, S1 = instant DM to the devs) · after the fix: Fixed for me · Still broken.
- The Dev Desk drives Fixed: an item marked Ready / Shipped makes its bugs Fixed and pings the testers to re-test;
  Won't fix closes them. Every reporter (players too) gets the Dev Desk's "fixed" DM on update day.
"""
from __future__ import annotations

import asyncio
import json

import discord
from discord import app_commands
from discord.ext import commands, tasks

from .. import cards, crew, db, devboard as dv, devdraft, devgate, points, qa, retest, ui
from ..core import cfg, channel, guarded, log, main_guild_id
from . import hq as hqmod

NONE = discord.AllowedMentions.none()
SKIP_TAGS = {"Fixed", "Duplicate", "Rejected", "Cannot reproduce"}   # old QA server posts that are done
HINT = {"new": "Testers: try this bug in the game. If it happens to you too, press **I can reproduce**. If not, press "
               "**Can't reproduce**. When {need} testers say it happens (the reporter does not count), the bug is "
               "marked Reproduced.",
        "reproduced": "Senior QA and up: press **Confirm**, pick how bad it is, and it goes to the devs.",
        "needs_info": "{cant} testers couldn't make it happen. Reporter: add steps or a clip in this post. "
                      "Closes by itself {when} unless someone can reproduce it.",
        "devs": "With the devs. You re-test it when they've fixed it.",
        "fixed": "The devs fixed it. Test it on the newest build, then press one.",
        "verified": "Fixed and re-tested. Thanks, everyone!",
        "dup": "Same bug as {orig}. Closed.",
        "closed": "Closed. {note}"}


def level(uid: int) -> int:
    """QA rank level for the buttons: 0 = not QA, crew.LEVEL for a QA seat, 99 = Director / devs."""
    if hqmod.is_boss(uid) or uid in hqmod.devs():
        return 99
    s = crew.get(uid)
    if s and s.status == "active" and (s.team == "qa" or s.rank == "ops"):
        return crew.LEVEL[s.rank]
    return 0


def people(ids: list[int]) -> str:
    return ", ".join(f"<@{u}>" for u in ids[:6]) + (f" +{len(ids) - 6}" if len(ids) > 6 else "")


def source_text(r) -> str:
    if r["source"] == "ticket" and r["ticket_id"]:
        return f"player ticket {r['ticket_id']:04d}"
    return qa.SOURCES.get(r["source"], r["source"])


def hq_id() -> int | None:
    gid = hqmod.conf().get("guild_id")
    return int(gid) if gid else None


def dev_link(r) -> str | None:
    item = dv.get(r["dev_item"]) if r["dev_item"] else None
    if item and item["thread_id"] and hq_id():
        return f"https://discord.com/channels/{hq_id()}/{item['thread_id']}"
    return None


def card_view(r) -> cards.CardView:
    st, s = r["state"], qa.settings()
    rep, nor = qa.jl(r["repro"]), qa.jl(r["norepro"])
    head = f"**Status:** {qa.STATES[st]}" + (f"\n**How bad:** {qa.SEVERITY[r['severity']]}" if r["severity"] else "")
    lines = [head, f"**Reported by:** {people(qa.jl(r['reporters'])) or 'unknown'}", f"**Came from:** {source_text(r)}"]
    if rep or nor:
        lines.append(f"**Can reproduce:** {people(rep) or 'nobody yet'}" + (f"\n**Can't reproduce:** {people(nor)}" if nor else ""))
    if r["dev_item"]:
        lines.append(f"**Dev Desk:** {dv.code(r['dev_item'])}")
    when = f"<t:{int(r['state_at'] + s['needs_info_days'] * 86400)}:R>"
    hint = HINT[st].format(need=s["repro_needed"], cant=len(nor), when=when,
                           orig=qa.code(r["dup_of"]) if r["dup_of"] else "another bug", note=r["note"] or "")
    parts = [cards.title(f"{qa.code(r['id'])} · {r['title']}"), cards.text("\n".join(lines)), cards.small(hint)]
    if st in qa.VOTING:
        parts.append(cards.row(QAButton("yes", r["id"]), QAButton("no", r["id"]), QAButton("dup", r["id"]),
                               QAButton("ok", r["id"])))
    elif st == "fixed":
        parts.append(cards.row(QAButton("works", r["id"]), QAButton("broken", r["id"])))
    if st in ("devs", "fixed") and dev_link(r):
        parts.append(cards.row(discord.ui.Button(label=f"Open {dv.code(r['dev_item'])}", url=dev_link(r))))
    return cards.CardView(cards.container(*parts, accent=ui.SLATE))


def guide_view() -> cards.CardView:
    s = qa.settings()
    return cards.CardView(cards.container(
        cards.title("How to report a bug", "One bug = one post. Press **Report a bug**: the form asks for everything "
                    "the devs need."),
        cards.section("A good report", "- **One bug** per report.\n- The **steps** in order.\n"
                      "- What **happened** and what **should** have happened.\n- Your **device**.\n"
                      "- **How often** it happens.\n- A **clip** or screenshot if you can."),
        cards.section("Then", f"**Test others' bugs:** try the bug yourself. It happened to you too? Press "
                      f"**I can reproduce**. It did not? Press **Can't reproduce**.\n"
                      f"When {s['repro_needed']} testers could repeat it (never the reporter), the bug is "
                      f"**Reproduced**.\n"
                      f"**Senior QA and up** confirm it and pick how bad it is: S1 (the worst) to S4 (it only looks "
                      f"wrong). That sends it to the developers.\n"
                      f"**Re-test fixes:** when it's fixed you get a ping. Press **Fixed for me** or **Still broken**. "
                      f"Every fix that waits for a test is on the test board."),
        cards.small("Exploits: report them here and pick the worst severity. Never post them in a public channel. "
                    "The whole QA guide is in the handbook."),
        cards.row(LogButton(), _help("hb_qa")), accent=ui.SLATE))


# ---------- buttons + forms ----------

def _help(topic: str):
    """The grey ? (cogs/desk.py), imported late: desk imports this module's neighbours."""
    from .desk import HelpButton
    return HelpButton(topic)

class QAButton(discord.ui.DynamicItem[discord.ui.Button], template=r"asbot:qab:(?P<act>[a-z]+):(?P<id>\d+)"):
    LABELS = {"yes": ("I can reproduce", discord.ButtonStyle.success),
              "no": ("Can't reproduce", discord.ButtonStyle.secondary),
              "dup": ("Duplicate", discord.ButtonStyle.secondary),
              "ok": ("Confirm", discord.ButtonStyle.primary),
              "works": ("Fixed for me", discord.ButtonStyle.success),
              "broken": ("Still broken", discord.ButtonStyle.danger)}

    def __init__(self, act: str, bid: int):
        label, style = self.LABELS[act]
        super().__init__(discord.ui.Button(label=label, style=style, custom_id=f"asbot:qab:{act}:{bid}"))
        self.act, self.bid = act, bid

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["act"], int(match["id"]))

    async def callback(self, interaction: discord.Interaction):
        cog: QA = interaction.client.get_cog("QA")
        uid, r = interaction.user.id, qa.get(self.bid)
        lv = level(uid)
        if r is None:
            return await interaction.response.send_message("This bug isn't tracked any more.", ephemeral=True)
        if lv < 1:
            return await interaction.response.send_message("These buttons are for the QA team.", ephemeral=True)
        if self.act in ("yes", "no"):   # v4: a vote needs a one-line note (no proof-free clicks)
            if r["state"] not in qa.VOTING:
                return await interaction.response.send_message("This bug isn't open for testing.", ephemeral=True)
            return await interaction.response.send_modal(VoteModal(self.bid, self.act == "yes"))
        if self.act == "dup":
            if r["state"] not in qa.VOTING:
                return await interaction.response.send_message("This bug isn't open.", ephemeral=True)
            return await interaction.response.send_modal(DupModal(self.bid))
        if self.act == "ok":
            block = qa.confirm_block(r, lv, db.now())
            if block:
                return await interaction.response.send_message(block, ephemeral=True)
            v = discord.ui.View(timeout=600)
            for n in qa.SEVERITY:
                v.add_item(SevButton(self.bid, n))
            text = "How bad is it?\n" + "\n".join(f"**{v_}**" for v_ in qa.SEVERITY.values())
            return await interaction.response.send_message(text, view=v, ephemeral=True)
        item = dv.get(r["dev_item"]) if r["dev_item"] else None
        block = qa.verify_block(r, uid, lv, item["owner"] if item else None)
        if block:
            return await interaction.response.send_message(block, ephemeral=True)
        rt = interaction.client.get_cog("Retest")
        if rt is not None and item is not None and item["status"] in retest.TESTABLE and retest.wanted(item):
            return await rt.ask(interaction, item, self.act == "works")   # one road for every test of a fix
        qa.verify(self.bid, uid, self.act == "works")
        crew.work(uid, "qa", f"qa:{self.bid}:verify:{uid}")
        await interaction.response.send_message("Thanks for re-testing!", ephemeral=True)
        await cog.after_verify(self.bid, uid, self.act == "works")


class VoteModal(discord.ui.Modal, title="What did you try?"):
    note = discord.ui.TextInput(label="Device + what you did", min_length=10, max_length=200,
                                placeholder="PC, A320 at La Palma gate 3, closed the cargo door twice")

    def __init__(self, bid: int, yes: bool):
        super().__init__(title="I can reproduce" if yes else "Can't reproduce")
        self.bid, self.yes = bid, yes

    async def on_submit(self, interaction: discord.Interaction):
        cog: QA = interaction.client.get_cog("QA")
        uid = interaction.user.id
        err, _ = qa.vote(self.bid, uid, self.yes)
        if err:
            return await interaction.response.send_message(err, ephemeral=True)
        qa.log(self.bid, f"note: {str(self.note).strip()[:200]}", uid)
        crew.work(uid, "qa", f"qa:{self.bid}:vote:{uid}")
        await interaction.response.send_message(
            "Thanks for testing! Miles come when the bug's result matches your check.", ephemeral=True)
        await cog.refresh(self.bid)


class SevButton(discord.ui.DynamicItem[discord.ui.Button], template=r"asbot:qas:(?P<id>\d+):(?P<s>[1-4])"):
    def __init__(self, bid: int, sev: int):
        super().__init__(discord.ui.Button(label=f"S{sev}", custom_id=f"asbot:qas:{bid}:{sev}",
                                           style=discord.ButtonStyle.danger if sev == 1 else
                                           discord.ButtonStyle.secondary))
        self.bid, self.sev = bid, sev

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["id"]), int(match["s"]))

    async def callback(self, interaction: discord.Interaction):
        cog: QA = interaction.client.get_cog("QA")
        block = qa.confirm_block(qa.get(self.bid), level(interaction.user.id), db.now())
        if block:
            return await interaction.response.edit_message(content=block, view=None)
        await interaction.response.edit_message(content="Sending it to the devs...", view=None)
        text = await cog.confirm(self.bid, self.sev, interaction.user)
        await interaction.edit_original_response(content=text)


class DupModal(discord.ui.Modal, title="Duplicate of which bug?"):
    other = discord.ui.TextInput(label="The original bug's number", placeholder="QA-12", max_length=12)

    def __init__(self, bid: int):
        super().__init__()
        self.bid = bid

    async def on_submit(self, interaction: discord.Interaction):
        into = qa.parse_code(self.other.value)
        err = qa.merge(self.bid, into, interaction.user.id) if into else "Type the number, like QA-12."
        if err:
            return await interaction.response.send_message(err, ephemeral=True)
        cog: QA = interaction.client.get_cog("QA")
        await interaction.response.send_message(f"Merged into {qa.code(into)}.", ephemeral=True)
        await cog.refresh(self.bid)
        await cog.refresh(into)


DEVICES = ("PC", "Mac", "Phone", "Tablet", "Xbox", "PlayStation", "VR")
HOW_OFTEN = ("Every time", "Sometimes", "Only once")


def report_body(steps: str, device: str, often: str) -> str:
    """The labelled lines a bug post starts with (the Report a bug form)."""
    return f"**What happened, step by step:**\n{steps.strip()}\n\n**Device:** {device}\n**How often:** {often}"


class LogModal(discord.ui.Modal, title="Report a bug"):
    """5 parts: short title, steps + what should have happened, device, how often, a screenshot or clip."""

    def __init__(self, session_id: int | None = None):
        super().__init__()
        self.session_id = session_id   # logged from a test session thread (counts in that session's debrief)
        self.what = discord.ui.TextInput(label="What's broken? (short title)", max_length=90,
                                         placeholder="Cargo door won't close at La Palma stand 4")
        self.steps = discord.ui.TextInput(
            label="Steps, what happened, what should happen", style=discord.TextStyle.paragraph, min_length=15,
            max_length=1500, placeholder="1. Land the A320 at La Palma\n2. Open the cargo door at stand 4\n"
                                         "Happened: it won't close\nShould: it closes when I press Close")
        self.device = discord.ui.Select(options=[discord.SelectOption(label=d) for d in DEVICES])
        self.often = discord.ui.Select(options=[discord.SelectOption(label=o) for o in HOW_OFTEN])
        self.proof = discord.ui.FileUpload(required=False, max_values=3)
        self.add_item(self.what)
        self.add_item(self.steps)
        self.add_item(discord.ui.Label(text="Device", component=self.device))
        self.add_item(discord.ui.Label(text="How often does it happen?", component=self.often))
        self.add_item(discord.ui.Label(text="Screenshot or clip (optional)", component=self.proof,
                                       description="Up to 3 files. A clip helps the most."))

    async def on_submit(self, interaction: discord.Interaction):
        cog: QA = interaction.client.get_cog("QA")
        device = (self.device.values or ["Not said"])[0]
        often = (self.often.values or ["Not said"])[0]
        await interaction.response.defer(ephemeral=True, thinking=True)
        files = []
        for a in list(self.proof.values or [])[:3]:
            try:
                files.append(await a.to_file())
            except (discord.HTTPException, AttributeError) as e:
                log.warning("bug proof file: %s", e)
        r = qa.add(self.what.value, report_body(self.steps.value, device, often), reporter=interaction.user.id,
                   source="tester", session_id=self.session_id)
        th = await cog.post_bug(r["id"], files=files)
        crew.work(interaction.user.id, "qa", f"qa:{r['id']}:logged")
        await interaction.followup.send(f"Reported as {qa.code(r['id'])}" + (f": {th.mention}" if th else ".")
                                        + ("" if files else " Add a clip or screenshot in the post if you have one."),
                                        ephemeral=True)


def post_link(bid: int) -> str:
    """": <#post>" for a bug that has its post in #bug-reports, so a code like QA-0012 is never a dead end."""
    r = qa.get(bid)
    return f": <#{r['thread_id']}>" if r and r["thread_id"] else ""


def ideas_link() -> str:
    """#ideas in the main server as a clickable link (plain words when the bot has not synced that server yet)."""
    from .. import hqguide
    return hqguide.links("{#feedback}", main_guild_id()).replace("#feedback", "**#ideas**")


def qa_gate_view(tid: int, chk: devgate.Check) -> cards.CardView:
    """What staff see when the bot does not send a ticket to QA by itself: why, and what to do instead."""
    return cards.CardView(cards.container(
        cards.title("Not sent to QA", chk.why),
        cards.section("QA testers only get", "- game bugs that a tester can try to repeat"),
        cards.section("What to do", devgate.todo(chk, "Send to QA", ideas_link())),
        cards.divider(),
        cards.row(QAGateButton(tid)),
        cards.small("Sure it is a game bug? One press sends it. The bot writes the report.")))


class QAGateButton(discord.ui.DynamicItem[discord.ui.Button], template=r"asbot:qag:(?P<tid>\d+)"):
    """On the "Not sent to QA" card: staff know better than the bot's word rules, so one press still sends it."""

    def __init__(self, tid: int):
        super().__init__(discord.ui.Button(label="It is a game bug", style=discord.ButtonStyle.secondary,
                                           custom_id=f"asbot:qag:{tid}"))
        self.tid = tid

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["tid"]))

    async def callback(self, interaction: discord.Interaction):
        cog: QA = interaction.client.get_cog("QA")
        await cog.send_from_ticket(interaction, self.tid, force=True)


class LogButton(discord.ui.DynamicItem[discord.ui.Button], template=r"asbot:qalog"):
    def __init__(self):
        super().__init__(discord.ui.Button(label="Report a bug", style=discord.ButtonStyle.primary,
                                           custom_id="asbot:qalog"))

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls()

    async def callback(self, interaction: discord.Interaction):
        if level(interaction.user.id) < 1:
            return await interaction.response.send_message("This is for the QA team.", ephemeral=True)
        await interaction.response.send_modal(LogModal())


# ---------- the cog ----------
class QA(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        qa.tables()
        bot.add_dynamic_items(QAButton, SevButton, LogButton, QAGateButton)
        self.loop.start()

    def cog_unload(self):
        self.loop.cancel()

    def hq(self) -> discord.Guild | None:
        return self.bot.get_guild(hq_id()) if hq_id() else None

    async def pay_votes(self, bid: int, real: bool) -> None:
        """v4: Miles for a repro check only when it matched the result (confirmed = the yes votes were right,
        closed as can't-reproduce = the no votes were right)."""
        r = qa.get(bid)
        if r is None:
            return
        for uid in qa.jl(r["repro"] if real else r["norepro"]):
            user = getattr(self.bot, "get_user", lambda _u: None)(uid) or discord.Object(uid)
            try:
                points.award(user, "bug_confirmed", f"qabug:{bid}:{uid}", note=r["title"][:80])
            except Exception as e:  # noqa: BLE001
                log.warning("qa miles %s: %s", uid, e)

    def forum(self) -> discord.ForumChannel | None:
        g = self.hq()
        f = channel(g, "qa_bugs") if g else None
        return f if isinstance(f, discord.ForumChannel) else None

    @staticmethod
    def tags_for(forum: discord.ForumChannel, r) -> list[discord.ForumTag]:
        want = {qa.TAG_OF_STATE.get(r["state"])} | ({f"S{r['severity']}"} if r["severity"] else set())
        if r["source"] == "retest" and r["state"] in ("new", "needs_info"):
            want.add("Retest")              # an old-build bug: the tag goes once someone reproduces it
        if r["source"] == "player":
            want.add("From players")
        return [t for t in forum.available_tags if t.name in want][:5]

    async def post_bug(self, bid: int, files=()) -> discord.Thread | None:
        r, forum = qa.get(bid), self.forum()
        if r is None or forum is None:
            log.warning("qa bug %s: no #bug-reports forum", bid)
            return None
        content = (f"{r['body']}\n\n-# Reported by <@{r['reporter_id']}>\n-# Came from: {source_text(r)}"
                   + (f"\n-# [Open the original post]({r['link']})" if r["link"] else ""))[:2000]
        try:
            made = await forum.create_thread(name=f"{qa.code(bid)} · {r['title']}"[:100], content=content,
                                             files=list(files), applied_tags=self.tags_for(forum, r),
                                             allowed_mentions=NONE)
            card = await made.thread.send(view=card_view(r), allowed_mentions=NONE)
        except discord.HTTPException as e:
            log.warning("qa bug %s post: %s", bid, e)
            return None
        qa.set_thread(bid, made.thread.id, card.id)
        return made.thread

    async def refresh(self, bid: int) -> None:
        r = qa.get(bid)
        if r is None or not r["thread_id"]:
            return
        try:
            th = self.bot.get_channel(r["thread_id"]) or await self.bot.fetch_channel(r["thread_id"])
            if th.archived:
                await th.edit(archived=False)
            await th.get_partial_message(r["card_id"]).edit(view=card_view(r), allowed_mentions=NONE)
            tags = self.tags_for(th.parent, r) if isinstance(th.parent, discord.ForumChannel) else th.applied_tags
            done = r["state"] not in qa.OPEN
            if {t.id for t in tags} != {t.id for t in th.applied_tags} or done:
                await th.edit(applied_tags=tags, archived=done)
        except discord.HTTPException as e:
            log.warning("qa bug %s refresh: %s", bid, e)

    async def track_post(self, thread: discord.Thread) -> None:
        """A tester made a post in #bug-reports by hand: give it a number and a card."""
        await asyncio.sleep(1.5)   # the starter message lands just after the thread
        try:
            first = await thread.fetch_message(thread.id)
            body = first.content or "(see the post)"
        except discord.HTTPException:
            body = "(see the post)"
        if qa.by_thread(thread.id):
            return
        r = qa.add(thread.name, body, reporter=thread.owner_id, source="tester")
        try:
            card = await thread.send(view=card_view(r), allowed_mentions=NONE)
            qa.set_thread(r["id"], thread.id, card.id)
            await thread.edit(name=f"{qa.code(r['id'])} · {thread.name}"[:100],
                              applied_tags=self.tags_for(thread.parent, r))
        except discord.HTTPException as e:
            log.warning("qa post %s: %s", thread.id, e)
        if thread.owner_id:
            crew.work(thread.owner_id, "qa", f"qa:{r['id']}:logged")

    async def confirm(self, bid: int, sev: int, by: discord.abc.User) -> str:
        r = qa.get(bid)
        dd = self.bot.get_cog("DevDesk")
        if dd is None:
            return "The Dev Desk isn't running, try again in a minute."
        kind = "exploit" if sev == 1 and qa.is_exploit(r) else "bug"
        th = f"https://discord.com/channels/{hq_id()}/{r['thread_id']}" if r["thread_id"] else None
        reps = qa.jl(r["reporters"])
        item, merged = await dd.new_item(kind, r["title"], f"{qa.code(bid)}\nHow bad: {qa.SEVERITY[sev]}\n{r['body'][:1500]}",
                                         by=by.id, priority=sev, reporter=reps[0] if reps else None, link=th,
                                         public=r["source"] == "ticket")
        have = dv.jl(item["reporters"])
        db.run("UPDATE dev_items SET reporters=? WHERE id=?", json.dumps(list(dict.fromkeys(have + reps))), item["id"])
        qa.confirm(bid, sev, by.id, item["id"])
        crew.work(by.id, "qa", f"qa:{bid}:confirm")
        await self.pay_votes(bid, True)
        await self.refresh(bid)
        return (f"Confirmed as **S{sev}** and " + (f"added to {dv.code(item['id'])} (same bug)." if merged else
                                                   f"sent to the devs as {dv.code(item['id'])}."))

    async def dev_changed(self, item_id: int) -> None:
        """Called by the Dev Desk when an item changes."""
        item = dv.get(item_id)
        if item is None:
            return
        for bid in qa.dev_changed(item["status"], item_id, item["reason"]):
            await self.refresh(bid)
            r = qa.get(bid)
            if r["state"] == "fixed" and r["thread_id"]:
                testers = qa.jl(r["repro"])
                try:
                    th = self.bot.get_channel(r["thread_id"]) or await self.bot.fetch_channel(r["thread_id"])
                    await th.send(f"The devs fixed this. {people(testers) if testers else 'QA'}: re-test it on the "
                                  "newest build and press **Fixed for me** or **Still broken** on the card. "
                                  "It is on the test board too.",
                                  allowed_mentions=discord.AllowedMentions(users=True))
                except discord.HTTPException as e:
                    log.warning("qa fixed ping %s: %s", bid, e)

    async def after_verify(self, bid: int, uid: int, works: bool, relay: bool = True) -> None:
        """A fix was re-tested. relay=False: the test board (cogs/retest.py) already did the Dev Desk side."""
        r = qa.get(bid)
        await self.refresh(bid)
        if relay and r["dev_item"] and not works:
            item = dv.get(r["dev_item"])
            if item and item["status"] in ("ready", "shipped"):
                dv.set_status(item["id"], "doing", uid, "QA: still broken on the new build")
                dd = self.bot.get_cog("DevDesk")
                if dd:
                    await dd.changed(item["id"])
        if works:   # everyone who reproduced it gets credit now it's really fixed
            g = self.hq()
            for t in qa.jl(r["repro"]):
                m = g.get_member(t) if g else None
                if m:
                    points.award(m, "bug_fixed", f"qafixed:{bid}:{t}", note=r["title"][:80])

    async def send_from_ticket(self, it: discord.Interaction, tid: int, force: bool = False) -> None:
        """The **Send to QA** press on a ticket: the bot checks it is a game bug, writes the report from what the
        member wrote and copies their screenshots. Nobody types anything (same as Send to devs)."""
        from . import tickets as tk
        if not it.response.is_done():
            await it.response.defer(ephemeral=True, thinking=True)
        t = tk.ticket(tid)
        tk_cog = self.bot.get_cog("Tickets")
        if t is None or tk_cog is None:
            return await it.followup.send("That ticket is gone.", ephemeral=True)
        no = tk_cog.may_handle(it.user, t)
        if no:
            return await it.followup.send(no, ephemeral=True)
        old = db.kv_get(f"ticket_qa:{tid}")
        if old and qa.get(old):
            return await it.followup.send(f"Already sent as {qa.code(old)}{post_link(old)}.", ephemeral=True)
        dev = self.bot.get_cog("DevDesk")
        d = tk.card_data(tid)
        if dev is not None:
            said, shots = await dev.ticket_story(t)
        else:
            said, shots = "\n".join(str(d.get(k) or "").strip() for k in ("problem", "extra")).strip(), []
        chk = devgate.check(said)
        if chk.kind in ("purchase", "exploit"):          # never on the QA board: money and exploits stay with the devs
            return await it.followup.send(view=cards.CardView(cards.container(
                cards.title("Not sent to QA", chk.why),
                cards.section("What to do", "1. Press **Send to devs** on this ticket.\n"
                                            "2. The developers get it in private. QA testers do not see it."))),
                ephemeral=True)
        if not chk.ok and not force:
            return await it.followup.send(view=qa_gate_view(tid, chk), ephemeral=True)
        files = await dev.shot_files(shots) if dev is not None else []
        prof = (d.get("profile") or {}).get("roblox") or {}
        player = f"{prof.get('name')} (`{prof['id']}`)" if prof.get("id") else ""
        note = "" if chk.ok else f"**Bot check:** it did not look like a game bug. <@{it.user.id}> sent it anyway."
        text = await self.from_ticket(t, said, "", it.user, files=files, player=player, note=note)
        await it.followup.send(text, ephemeral=True)
        if text.startswith("Sent to QA") and isinstance(it.channel, discord.Thread):
            try:
                await it.channel.send(f"{it.user.mention}: {text}", allowed_mentions=NONE)
            except discord.HTTPException:
                pass

    async def from_ticket(self, t, problem: str, extra: str, by: discord.abc.User, files=(), player: str = "",
                          note: str = "") -> str:
        """A player's ticket becomes a bug card with the player as the reporter. The bot writes the report."""
        old = db.kv_get(f"ticket_qa:{t['id']}")
        if old and qa.get(old):
            return f"Already sent as {qa.code(old)}{post_link(old)}."
        if self.forum() is None:
            return "The QA desk (#bug-reports in Staff HQ) isn't set up."
        said = (problem or "").strip() + (f"\n{extra.strip()}" if (extra or "").strip() else "")
        d = devdraft.draft(said)
        title = d.title if d.title != "Untitled" else "Player bug"
        r = qa.add(title[:90], d.body(said, player, len(files), note), reporter=t["user_id"], source="ticket",
                   ticket_id=t["id"], by=by.id)
        th = await self.post_bug(r["id"], files=files)
        if th is None:
            return "Couldn't make the QA post. Try again in a minute."
        db.kv_set(f"ticket_qa:{t['id']}", r["id"])
        shots = (f" and attached **{len(files)}** screenshot{'s' if len(files) != 1 else ''}" if files else "")
        where = f": {th.mention}" if getattr(th, "mention", None) else ""
        return (f"Sent to QA as {qa.code(r['id'])}{where}. The bot wrote the report{shots}. "
                "The player gets a DM when it's fixed in an update.")

    async def ensure_guide(self) -> None:
        forum = self.forum()
        if forum is None:
            return
        tid = db.kv_get("qa_guide_thread")
        th = forum.get_thread(tid) if tid else None
        if th is None and tid:
            try:
                th = await self.bot.fetch_channel(tid)
            except discord.HTTPException:
                th = None
        try:
            if th is None:
                made = await forum.create_thread(name="How to report a bug", view=guide_view(),
                                                 allowed_mentions=NONE)
                th = made.thread
                db.kv_set("qa_guide_thread", th.id)
            else:
                await th.get_partial_message(th.id).edit(view=guide_view())
                if th.name != "How to report a bug":
                    await th.edit(name="How to report a bug")
            if not th.flags.pinned:
                await th.edit(pinned=True)
        except discord.HTTPException as e:
            log.warning("qa guide: %s", e)

    # ---------- the old QA server ----------
    async def import_list(self) -> tuple[list[discord.Thread], str]:
        """Open bug posts in the old QA server not copied yet: active AND archived (old ones are archived)."""
        s = qa.settings()
        src = self.bot.get_guild(int(s.get("import_guild") or 0))
        if src is None:
            return [], "The bot isn't in the old QA server."
        forum = discord.utils.get(src.forums, name=s.get("import_forum", "bug-reports"))
        if forum is None:
            return [], "No bug-reports forum in the old QA server."
        return [th for th in await forum_threads(forum) if wanted(th)], ""

    async def import_v3(self) -> None:
        """Staff HQ v3, once: every bug outside HQ comes to #bug-reports. Old QA-server posts (tag Retest),
        #ideas posts tagged Bug (tag From players, a reply on the post), the old hub's bug forum. Then a
        "looks the same as" hint on likely duplicates, DEV-3 "Test" closed, and a summary for QA supervisors."""
        if db.kv_get("qa_import_v3") or self.forum() is None:
            return
        made: dict[str, list[int]] = {"retest": [], "player": [], "oldhub": []}
        todo, err = await self.import_list()
        if err:
            log.warning("qa import v3: %s", err)
        for th in todo:
            src = "retest" if th.archived else "import"
            bid = await self.import_one(th, src)
            if bid and src == "retest":
                made["retest"].append(bid)
            await asyncio.sleep(1.2)
        main = self.bot.get_guild(main_guild_id())
        ideas = channel(main, cfg().get("bugs", {}).get("forum", "feedback")) if main else None
        if isinstance(ideas, discord.ForumChannel):
            for th in await forum_threads(ideas):
                names = {t.name for t in th.applied_tags}
                if "Bug" not in names or names & {"Fixed", "Done"} or by_origin_done(th.id):
                    continue
                bid = await self.import_one(th, "player")
                if bid:
                    made["player"].append(bid)
                    try:
                        await th.send(f"Thanks for reporting this! It's now with the QA team as **{qa.code(bid)}**.",
                                      allowed_mentions=NONE)
                    except discord.HTTPException as e:
                        log.warning("ideas reply %s: %s", th.id, e)
                await asyncio.sleep(1.2)
        hub = self.bot.get_channel(int(qa.settings().get("import_hub_forum") or 0))
        if isinstance(hub, discord.ForumChannel):
            for th in await forum_threads(hub):
                if "Example" in {t.name for t in th.applied_tags} or not wanted(th):
                    continue
                bid = await self.import_one(th, "oldhub")
                if bid:
                    made["oldhub"].append(bid)
                await asyncio.sleep(1.2)
        dupes = 0
        for bid in sorted(sum(made.values(), [])):
            other = qa.same_open(bid)
            r, o = qa.get(bid), qa.get(other) if other else None
            if not (o and r and r["thread_id"]):
                continue
            try:
                th = self.bot.get_channel(r["thread_id"]) or await self.bot.fetch_channel(r["thread_id"])
                where = f" <#{o['thread_id']}>" if o["thread_id"] else ""
                await th.send(f"Looks like the same bug as **{qa.code(other)}**{where}. If it is, press **Duplicate** "
                              f"and type {qa.code(other)}.", allowed_mentions=NONE)
                dupes += 1
            except discord.HTTPException as e:
                log.warning("dupe hint %s: %s", bid, e)
        test = dv.get(3)
        if test and test["title"].strip().lower() == "test" and test["status"] in dv.OPEN:
            dv.set_status(3, "wontfix", None, "A test item, removed in the Staff HQ v3 clean-up")
            if test["thread_id"]:
                try:
                    th = self.bot.get_channel(test["thread_id"]) or await self.bot.fetch_channel(test["thread_id"])
                    await th.delete()
                except discord.HTTPException as e:
                    log.warning("DEV-3 post: %s", e)
            dd = self.bot.get_cog("DevDesk")
            if dd:
                await dd.post_board()
        db.kv_set("qa_import_v3", 1)
        n = sum(len(v) for v in made.values())
        g = self.hq()
        lead = channel(g, "qa_leads") if g else None
        if lead and n:
            body = (f"**{len(made['retest'])}** from the old QA server, tag **Retest** (an old build: check it still "
                    f"happens; reproduce it and the tag goes)\n**{len(made['player'])}** player posts from #ideas, "
                    f"tag **From players** (they got a reply with the number)\n**{len(made['oldhub'])}** from the old "
                    f"hub's bug forum\n**{dupes}** look like the same bug as another one: there's a note inside them.")
            try:
                await lead.send(embed=ui.card(f"{n} older bugs are now in #bug-reports", body, tone="brand"),
                                allowed_mentions=NONE)
            except discord.HTTPException as e:
                log.warning("import summary: %s", e)
        log.info("qa import v3: %s, %s dupe hints", {k: len(v) for k, v in made.items()}, dupes)

    async def import_one(self, th: discord.Thread, source: str = "import") -> int | None:
        body, files = "", []
        try:
            first = await th.fetch_message(th.id)
            body = first.content
            for a in first.attachments[:4]:
                if a.size <= 8_000_000:
                    files.append(await a.to_file())
        except discord.HTTPException:
            pass
        replies = max(0, (th.message_count or 1) - 1)
        body = (body or "(no text, see the original post)") + (
            f"\n\n-# {replies} repl{'y' if replies == 1 else 'ies'} in the old post." if replies else "")
        r = qa.add(th.name.strip("*# "), body, reporter=th.owner_id, source=source, link=th.jump_url, origin=th.id)
        await self.post_bug(r["id"], files)
        return r["id"]

    # ---------- events + loop ----------
    @commands.Cog.listener()
    async def on_thread_create(self, thread: discord.Thread):
        forum = self.forum()
        if forum and thread.parent_id == forum.id and thread.owner_id != self.bot.user.id \
                and not qa.by_thread(thread.id):
            await self.track_post(thread)

    @tasks.loop(hours=1)
    @guarded
    async def loop(self):
        if not self.loop.current_loop:
            await self.ensure_guide()
            await self.import_v3()
        for bid in qa.stale_needs_info(db.now()):
            qa.close(bid, f"Nobody could reproduce it in {qa.settings()['needs_info_days']} days.")
            await self.pay_votes(bid, False)
            await self.refresh(bid)

    @loop.before_loop
    async def _ready(self):
        await self.bot.wait_until_ready()

    # ---------- commands (Staff HQ) ----------
    group = app_commands.Group(name="qa", description="QA bugs", default_permissions=discord.Permissions(administrator=True))

    @group.command(name="import", description="Copy the open bugs from the old QA server into #bug-reports (once)")
    async def qa_import(self, interaction: discord.Interaction, go: bool = False):
        if not (hqmod.is_boss(interaction.user.id) or interaction.user.id in hqmod.devs()):
            return await interaction.response.send_message("Kian and Dalz only.", ephemeral=True)
        await interaction.response.defer(ephemeral=True, thinking=True)
        todo, err = await self.import_list()
        if err:
            return await interaction.followup.send(err, ephemeral=True)
        if not go:
            names = "\n".join(f"- {t.name[:80]}{' (archived: Retest)' if t.archived else ''}" for t in todo[:25])
            return await interaction.followup.send(
                f"**{len(todo)} open bugs** to copy (not tagged Fixed / Duplicate / Rejected / Cannot reproduce, "
                f"not copied before):\n{names or '- none'}\n\nRun `/qa import go:True` to copy them. Reporters are "
                "kept; the old posts aren't changed.", ephemeral=True)
        done = 0
        for th in todo:
            if await self.import_one(th, "retest" if th.archived else "import"):
                done += 1
            await asyncio.sleep(1.2)
        await interaction.followup.send(f"Copied {done} bugs into {self.forum().mention if self.forum() else '#bug-reports'}.",
                                        ephemeral=True)


def by_origin_done(origin: int) -> bool:
    return qa.by_origin(origin) is not None


def wanted(th: discord.Thread) -> bool:
    """A bug post worth copying: not the pinned how-to, not done there, not copied before."""
    return not (th.flags.pinned or SKIP_TAGS & {t.name for t in th.applied_tags} or by_origin_done(th.id))


async def forum_threads(forum: discord.ForumChannel) -> list[discord.Thread]:
    """Every post in a forum, open and archived, oldest first."""
    out = {t.id: t for t in await forum.guild.active_threads() if t.parent_id == forum.id}
    try:
        async for t in forum.archived_threads(limit=None):
            out[t.id] = t
    except discord.HTTPException as e:
        log.warning("archived posts in #%s: %s", forum.name, e)
    return sorted(out.values(), key=lambda t: t.id)


async def setup(bot):
    gid = hq_id()
    await bot.add_cog(QA(bot), guilds=[discord.Object(gid)] if gid else [discord.Object(bot.guild_id)])
