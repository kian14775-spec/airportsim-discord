"""Staff HQ #bug-reports: one post per bug, with one card that says what to press. Rules: asbot/qa.py.

The road (two names on every bug):
    A tester reports it (form or a post), Support sends a player's bug from a ticket (**Send to QA**).
    Another tester tries it: **It happens for me too** (and how bad it is) or **Not for me**.
    A Senior signs (asbot/cogs/signoff.py): it goes to the developers. A 1 (the game breaks) goes to them at once.
    Fixed: it waits on #test-board like every fix. Tested and signed: done.
The Dev Desk drives Fixed: an item marked Ready / Shipped makes its bugs Fixed; Won't fix closes them. Every reporter
(players too) gets the Dev Desk's "fixed" DM on update day. `/qa import` copies the old QA server's open bugs once.
"""
from __future__ import annotations

import asyncio
import json

import discord
from discord import app_commands
from discord.ext import commands, tasks

from .. import cards, crew, db, devboard as dv, devdraft, devgate, qa, retest, signoff, ui
from ..core import cfg, channel, guarded, log, main_guild_id
from . import hq as hqmod

NONE = discord.AllowedMentions.none()
CARD_LOOK = 2          # raise it after a new look: every open bug's card is drawn again, slowly
SKIP_TAGS = {"Fixed", "Duplicate", "Rejected", "Cannot reproduce"}   # old QA server posts that are done
HINT = {"new": "Try it in the game. Then press one.",
        "reproduced": "It's real. A Senior signs it, then the developers get it.",
        "needs_info": "{cant} testers couldn't make it happen. {more} It closes {when} by itself.",
        "devs": "The developers have it now.",
        "fixed": "The developers fixed it. Test it, then press one.",
        "verified": "Fixed, tested and signed.",
        "dup": "The same bug as {orig}.",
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
    """What to do with this bug: one line, and the buttons that fit right now."""
    st, s = r["state"], qa.settings()
    rep, nor = qa.jl(r["repro"]), qa.jl(r["norepro"])
    when = f"<t:{int(r['state_at'] + s['needs_info_days'] * 86400)}:R>"
    hint = HINT[st].format(cant=len(nor), when=when, orig=qa.code(r["dup_of"]) if r["dup_of"] else "another bug",
                           note=r["note"] or "", more="The bot asked the one who found it." if qa.wants_more(r)
                           else "Can you? Then press a button.")
    small = [f"Happens for {people(rep)}" if rep else "", f"Not for {people(nor)}" if nor else "",
             qa.how_bad(r["severity"])]
    parts = [cards.title(f"{qa.code(r['id'])} {r['title']}", hint)]
    if any(small):
        parts.append(cards.small("\n-# ".join(x for x in small if x)))
    if st in ("new", "needs_info"):
        parts.append(cards.row(QAButton("yes", r["id"]), QAButton("no", r["id"]), QAButton("dup", r["id"])))
    elif st == "reproduced":
        parts.append(cards.row(QAButton("ok", r["id"]), QAButton("dup", r["id"])))
    elif st == "fixed":
        parts.append(cards.row(QAButton("works", r["id"]), QAButton("broken", r["id"])))
    return cards.CardView(cards.container(*parts))


def guide_view() -> cards.CardView:
    """The pinned post in #bug-reports: how a bug goes from new to fixed."""
    return cards.CardView(cards.container(
        cards.title("How bugs work", "Found one? Press **Report a bug**. The form asks for everything."),
        cards.section("1. New", "Somebody else makes it happen again."),
        cards.section("2. Real", "A Senior signs it. Then the developers get it."),
        cards.section("3. Fixed", "Somebody tests the fix, and a Senior signs that it's gone."),
        cards.row(LogButton(), _help("hb_qa_bug")),
        cards.small("A way to cheat? Never post it here. Press **Emergency** on your desk.")))


# ---------- buttons + forms ----------

def _help(topic: str):
    """The grey ? (cogs/desk.py), imported late: desk imports this module's neighbours."""
    from .desk import HelpButton
    return HelpButton(topic)

class QAButton(discord.ui.DynamicItem[discord.ui.Button], template=r"asbot:qab:(?P<act>[a-z]+):(?P<id>\d+)"):
    LABELS = {"yes": ("It happens for me too", discord.ButtonStyle.primary),
              "no": ("Not for me", discord.ButtonStyle.secondary),
              "dup": ("Same as another", discord.ButtonStyle.secondary),
              "ok": ("Sign", discord.ButtonStyle.primary),
              "works": ("It works", discord.ButtonStyle.primary),
              "broken": ("Still broken", discord.ButtonStyle.secondary)}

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
            return await interaction.response.send_message("These buttons are for Quality Assurance.", ephemeral=True)
        if self.act in ("yes", "no"):   # a vote needs a one-line note (no proof-free clicks)
            if r["state"] not in qa.VOTING:
                return await interaction.response.send_message("This bug isn't open for testing (any more).", ephemeral=True)
            if interaction.user.id in qa.jl(r["reporters"]):
                return await interaction.response.send_message("You reported this one, so someone else tries it.",
                                                               ephemeral=True)
            return await interaction.response.send_modal(VoteModal(self.bid, self.act == "yes", interaction.user.id))
        if self.act == "dup":
            if r["state"] not in qa.VOTING:
                return await interaction.response.send_message("This bug isn't open.", ephemeral=True)
            return await interaction.response.send_modal(DupModal(self.bid))
        if self.act == "ok":            # **Sign** on the card: the same signing card as on My Desk
            row = signoff.open_for("bug_real", f"bug:{self.bid}")
            if row is None:
                return await interaction.response.send_message("Nothing to sign here yet. Someone has to try it first.",
                                                               ephemeral=True)
            return await interaction.client.get_cog("Signing").open_one(interaction, row["id"])
        item = dv.get(r["dev_item"]) if r["dev_item"] else None
        block = qa.verify_block(r, uid, lv, item["owner"] if item else None)
        if block:
            return await interaction.response.send_message(block, ephemeral=True)
        rt = interaction.client.get_cog("Retest")
        if rt is not None and item is not None and item["status"] in retest.TESTABLE and retest.wanted(item):
            return await rt.ask(interaction, item, self.act == "works")   # one road for every test of a fix
        qa.verify(self.bid, uid, self.act == "works")
        crew.work(uid, "prove", f"qa:{self.bid}:verify:{uid}")
        await interaction.response.send_message("Saved. Thank you.", ephemeral=True)
        await cog.after_verify(self.bid, uid, self.act == "works")


class VoteModal(discord.ui.Modal):
    """It happens for me too (and how bad it is) / Not for me: both need one line about what they did."""

    def __init__(self, bid: int, yes: bool, uid: int = 0):
        super().__init__(title="It happens for me too" if yes else "Not for me", timeout=1800)
        self.bid, self.yes = bid, yes
        self.bad = None
        if yes:
            self.bad = discord.ui.RadioGroup(options=[discord.RadioGroupOption(label=v, value=str(k))
                                                      for k, v in qa.SEVERITY.items()])
            self.add_item(discord.ui.Label(text="How bad is it?", component=self.bad))
        self.note = discord.ui.TextInput(min_length=10, max_length=300, style=discord.TextStyle.paragraph,
                                         placeholder="PC, A320 at La Palma gate 3. Closed the cargo door 3 times: 3 of 3.")
        self.add_item(discord.ui.Label(text="What did you do, and what did you see?",
                                       description="Say your device, the plane and how often.", component=self.note))
        self.proof = discord.ui.FileUpload(required=False, max_values=2)
        self.add_item(discord.ui.Label(text="Picture or clip (if you have one)", component=self.proof))

    async def on_submit(self, interaction: discord.Interaction):
        cog: QA = interaction.client.get_cog("QA")
        uid = interaction.user.id
        await cards.wait(interaction)
        err, now = qa.vote(self.bid, uid, self.yes)
        if err:
            return await cog.back_to_desk(interaction, err)
        note = " ".join(str(self.note).split())[:300]
        qa.log(self.bid, f"note: {note}", uid)
        crew.work(uid, "prove", qa.work_ref(self.bid, uid))
        files = await got_files(self.proof)
        await cog.say_in_post(self.bid, f"<@{uid}>: {'it happens for me too' if self.yes else 'not for me'}.\n> {note}", files)
        text = "Saved. Thank you."
        if self.yes:
            text = await cog.it_happens(self.bid, interaction.user, int(self.bad.value or 3), note)
        elif now == "needs_info":
            await cog.ask_for_more(self.bid)
        await cog.refresh(self.bid)
        await cog.back_to_desk(interaction, text)


class MoreButton(discord.ui.DynamicItem[discord.ui.Button], template=r"asbot:qam:(?P<act>more|gone):(?P<id>\d+)"):
    """In the message to the one who found a bug that two testers couldn't make happen. (A player, or somebody on staff.)"""
    LABELS = {"more": ("Tell us more", discord.ButtonStyle.primary), "gone": ("It's gone now", discord.ButtonStyle.secondary)}

    def __init__(self, act: str, bid: int):
        label, style = self.LABELS[act]
        super().__init__(discord.ui.Button(label=label, style=style, custom_id=f"asbot:qam:{act}:{bid}"))
        self.act, self.bid = act, bid

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["act"], int(match["id"]))

    async def callback(self, interaction: discord.Interaction):
        cog: QA = interaction.client.get_cog("QA")
        uid, r = interaction.user.id, qa.get(self.bid)
        if r is None or uid not in qa.jl(r["reporters"]) or not qa.wants_more(r):
            return await cards.show(interaction, cards.note("Thank you", "We don't need more about this one."))
        if self.act == "more":
            return await interaction.response.send_modal(MoreModal(self.bid))
        await cards.wait(interaction)
        qa.close(self.bid, "It's gone, says the one who found it.", uid)
        await cards.show(interaction, cards.note("Good to know", "It's closed. Does it come back? Report it again."))
        await cog.refresh(self.bid)


class MoreModal(discord.ui.Modal, title="Tell us more"):
    def __init__(self, bid: int):
        super().__init__(timeout=3600)
        self.bid = bid
        self.steps = discord.ui.TextInput(min_length=10, max_length=900, style=discord.TextStyle.paragraph,
                                          placeholder="iPad. A320 at La Palma, gate 3. I open the door, call the stairs, and nothing happens.")
        self.add_item(discord.ui.Label(text="What do you do, step by step?",
                                       description="Your device, the plane, the airport.", component=self.steps))
        self.proof = discord.ui.FileUpload(required=False, max_values=3)
        self.add_item(discord.ui.Label(text="Picture or clip (if you have one)", component=self.proof))

    async def on_submit(self, interaction: discord.Interaction):
        cog: QA = interaction.client.get_cog("QA")
        uid = interaction.user.id
        await cards.wait(interaction)
        files = await got_files(self.proof, 3)
        sent = qa.more(self.bid, uid)
        if sent:
            said = "\n".join("> " + x for x in str(self.steps).strip().splitlines() if x.strip())
            await cog.say_in_post(self.bid, f"The one who found it says:\n{said}\nTry it again.", files)
            await cog.refresh(self.bid)
        if hqmod.can_work(uid):
            return await cog.back_to_desk(interaction, "Sent. They try it again." if sent else "Thank you. It's sorted out already.")
        await cards.show(interaction, cards.note("Thank you", "We try it again. You get a message when it's fixed." if sent
                                                 else "It's sorted out already."))


async def got_files(field, most: int = 2) -> list:
    out = []
    for a in list(field.values or [])[:most]:
        try:
            if a.size <= 10 * 1024 * 1024:
                out.append(await a.to_file())
        except (discord.HTTPException, AttributeError) as e:
            log.warning("bug file: %s", e)
    return out


class DupModal(discord.ui.Modal, title="Same as which bug?"):
    other = discord.ui.TextInput(label="The number of the first one", placeholder="QA-12", max_length=12)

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
        self.what = discord.ui.TextInput(label="What is broken?", max_length=90,
                                         placeholder="Cargo door won't close at La Palma stand 4")
        self.steps = discord.ui.TextInput(
            label="The steps, and what you saw", style=discord.TextStyle.paragraph, min_length=15,
            max_length=1500, placeholder="1. Land at La Palma\n2. Open the cargo door\nIt won't close. It should close.")
        self.device = discord.ui.Select(options=[discord.SelectOption(label=d) for d in DEVICES])
        self.often = discord.ui.Select(options=[discord.SelectOption(label=o) for o in HOW_OFTEN])
        self.proof = discord.ui.FileUpload(required=False, max_values=3)
        self.add_item(self.what)
        self.add_item(self.steps)
        self.add_item(discord.ui.Label(text="Device", component=self.device))
        self.add_item(discord.ui.Label(text="How often does it happen?", component=self.often))
        self.add_item(discord.ui.Label(text="Picture or clip (if you have one)", component=self.proof,
                                       description="A clip helps the most."))

    async def on_submit(self, interaction: discord.Interaction):
        cog: QA = interaction.client.get_cog("QA")
        device = (self.device.values or ["Not said"])[0]
        often = (self.often.values or ["Not said"])[0]
        await cards.wait(interaction)
        files = await got_files(self.proof, 3)
        r = qa.add(self.what.value, report_body(self.steps.value, device, often), reporter=interaction.user.id,
                   source="tester", session_id=self.session_id)
        th = await cog.post_bug(r["id"], files=files)
        crew.work(interaction.user.id, "bug_report", f"qa:{r['id']}:logged")
        await cog.back_to_desk(interaction, f"Saved as {qa.code(r['id'])}" + (f": {th.mention}" if th else ".")
                               + " Another tester tries it now.")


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
        cards.title("Is it really a bug?", chk.why),
        cards.section("Do this", devgate.todo(chk, ideas_link())),
        cards.row(QAGateButton(tid)),
        cards.small("You are sure the game is broken? Press the button, and QA gets it.")))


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
            return await cards.show(interaction, cards.note("This is for Quality Assurance"))
        await interaction.response.send_modal(LogModal())


# ---------- the cog ----------
class QA(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        qa.tables()
        bot.add_dynamic_items(QAButton, MoreButton, LogButton, QAGateButton)
        self.loop.start()

    def cog_unload(self):
        self.loop.cancel()

    def hq(self) -> discord.Guild | None:
        return self.bot.get_guild(hq_id()) if hq_id() else None

    # ---------- two names ----------
    async def back_to_desk(self, it: discord.Interaction, text: str) -> None:
        """After a press: My Desk with the next step, in the same private card."""
        desk = self.bot.get_cog("Desk")
        if desk is not None:
            return await desk.open(it, text)
        await cards.show(it, cards.CardView(cards.container(cards.text(text))))

    async def say_in_post(self, bid: int, text: str, files=()) -> None:
        r = qa.get(bid)
        if r is None or not r["thread_id"]:
            return
        try:
            th = self.bot.get_channel(r["thread_id"]) or await self.bot.fetch_channel(r["thread_id"])
            await th.send(text[:1900], files=list(files), allowed_mentions=NONE)
        except discord.HTTPException as e:
            log.warning("qa bug %s note: %s", bid, e)

    async def ask_for_more(self, bid: int) -> None:
        """Two testers couldn't make it happen: one question to the one who found it. (On staff: it's on My Desk too.)"""
        r, hq = qa.get(bid), self.bot.get_cog("HQ")
        if hq is None or not qa.wants_more(r):
            return
        await hq.dm(r["reporter_id"], view=cards.note(
            "We can't make it happen", f"**{r['title']}**\nTwo testers tried it, and it worked for them.\n"
            "What do you do right before it goes wrong?", MoreButton("more", bid), MoreButton("gone", bid),
            small_line=f"No answer in {qa.settings()['needs_info_days']} days? Then we close it."))

    async def go_bugmore(self, it: discord.Interaction, arg: str) -> None:
        """My Desk: **Say more about your bug**."""
        r = qa.get(int(arg)) if arg.isdigit() else None
        if r is None or not qa.wants_more(r) or it.user.id not in qa.jl(r["reporters"]):
            return await self.back_to_desk(it, "That one is sorted out already.")
        await it.response.send_modal(MoreModal(r["id"]))

    async def it_happens(self, bid: int, user: discord.abc.User, sev: int, note: str) -> str:
        """Somebody made it happen: a Senior signs it now. (A Senior who tried a tester's bug did that already.)"""
        r, uid = qa.get(bid), user.id
        if r["state"] != "reproduced":
            return "Saved. Thank you."
        if signoff.open_for("bug_real", f"bug:{bid}") is not None:
            return f"Saved. {signoff.looks('bug_real', uid, 'qa')} signs it now."
        if qa.one_press(r, uid, level(uid)):
            return await self.confirm(bid, sev, user)
        if sev == 1:
            await self.confirm(bid, 1, user)            # the game breaks: the developers get it at once
        link = f"https://discord.com/channels/{hq_id()}/{r['thread_id']}" if r["thread_id"] else None
        signoff.add("bug_real", f"bug:{bid}", uid, f"{qa.code(bid)} {r['title']}",
                    f"{qa.how_bad(sev)}\n> {note}", team="qa", link=link, skip=qa.jl(r["reporters"]),
                    extra={"bug": bid, "sev": sev, "work": [qa.work_ref(bid, uid)], "task": qa.work_ref(bid, uid)})
        return "Saved. It's a 1, so the developers have it already." if sev == 1 else f"Saved. {signoff.looks('bug_real', uid, 'qa')} signs it now."

    async def signed_bug_real(self, row, by: int) -> str | None:
        """A Senior signed (cogs/signoff.py), with how bad it is."""
        info = signoff.data(row)
        r, sev = qa.get(info["bug"]), int(info.get("sev") or 3)
        if r is None:
            return None
        if r["state"] in qa.VOTING:
            return await self.confirm(r["id"], sev, discord.Object(by))
        if r["dev_item"] and r["severity"] != sev:      # a 1 went out at once, and the Senior says otherwise
            db.run("UPDATE qa_bugs SET severity=? WHERE id=?", sev, r["id"])
            dv.set_priority(r["dev_item"], sev, by)
            dd = self.bot.get_cog("DevDesk")
            if dd:
                await dd.changed(r["dev_item"])
            await self.refresh(r["id"])
        return None

    async def back_bug_real(self, row, by: int, reason: str) -> str | None:
        """Not clear yet: the testers try again. (**It isn't a bug** on that form closes it.)"""
        info = signoff.data(row)
        r = qa.get(info["bug"])
        if r is None:
            return None
        if info.get("void"):
            qa.close(r["id"], reason or "It isn't a bug.", by)
            if r["dev_item"]:
                dv.set_status(r["dev_item"], "wontfix", by, reason or "QA: it isn't a bug")
                dd = self.bot.get_cog("DevDesk")
                if dd:
                    await dd.changed(r["dev_item"])
        elif r["state"] in qa.VOTING:
            qa.ask_again(r["id"], by, reason)
        await self.say_in_post(r["id"], f"<@{by}>: {reason}")
        await self.refresh(r["id"])
        return None

    def forum(self) -> discord.ForumChannel | None:
        g = self.hq()
        f = channel(g, "qa_bugs") if g else None
        return f if isinstance(f, discord.ForumChannel) else None

    @staticmethod
    def tags_for(forum: discord.ForumChannel, r) -> list[discord.ForumTag]:
        want = {qa.TAG_OF_STATE.get(r["state"]), qa.TAG_OF_SEVERITY.get(r["severity"] or 0)}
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

    async def redraw_all(self) -> None:
        """After a new look, or after /layout apply changed the tags: every open bug gets its card and tags again, slowly."""
        forum = self.forum()
        if forum is None:
            return
        look = f"{CARD_LOOK}:" + ",".join(sorted(t.name for t in forum.available_tags))
        if db.kv_get("qa_card_look") == look:
            return
        qa.tables()
        marks = ",".join("?" * len(qa.OPEN))
        for r in db.q(f"SELECT id FROM qa_bugs WHERE thread_id IS NOT NULL AND state IN ({marks}) ORDER BY id", *qa.OPEN):
            await self.refresh(r["id"])
            await asyncio.sleep(1.2)
        db.kv_set("qa_card_look", look)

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
            crew.work(thread.owner_id, "bug_report", f"qa:{r['id']}:logged")

    async def confirm(self, bid: int, sev: int, by: discord.abc.User) -> str:
        r = qa.get(bid)
        dd = self.bot.get_cog("DevDesk")
        if dd is None:
            return "The Dev Desk isn't running, try again in a minute."
        kind = "exploit" if sev == 1 and qa.is_exploit(r) else "bug"
        th = f"https://discord.com/channels/{hq_id()}/{r['thread_id']}" if r["thread_id"] else None
        reps = qa.jl(r["reporters"])
        item, merged = await dd.new_item(kind, r["title"], f"{qa.code(bid)}\n{qa.how_bad(sev)}\n{r['body'][:1500]}",
                                         by=by.id, priority=sev, reporter=reps[0] if reps else None, link=th,
                                         public=r["source"] == "ticket")
        have = dv.jl(item["reporters"])
        db.run("UPDATE dev_items SET reporters=? WHERE id=?", json.dumps(list(dict.fromkeys(have + reps))), item["id"])
        qa.confirm(bid, sev, by.id, item["id"])
        await self.refresh(bid)
        return (f"Signed. It's the same as {dv.code(item['id'])}, so they belong together now." if merged else
                f"Signed. The developers have it as {dv.code(item['id'])}.")

    async def dev_changed(self, item_id: int) -> None:
        """Called by the Dev Desk when an item changes."""
        item = dv.get(item_id)
        if item is None:
            return
        for bid in qa.dev_changed(item["status"], item_id, item["reason"]):
            await self.refresh(bid)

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

    async def send_from_ticket(self, it: discord.Interaction, tid: int, force: bool = False) -> None:
        """The **Send to QA** press on a ticket: the bot checks it is a game bug, writes the report from what the
        player wrote and copies their screenshots. Nobody types anything."""
        from . import tickets as tk
        await cards.wait(it)

        async def say(head: str, text: str = "", *buttons):
            await cards.show(it, cards.note(head, text, *buttons))
        t = tk.ticket(tid)
        tk_cog = self.bot.get_cog("Tickets")
        if t is None or tk_cog is None:
            return await say("That ticket is gone")
        no = tk_cog.may_handle(it.user, t)
        if no:
            return await say("Not this time", no)
        old = db.kv_get(f"ticket_qa:{tid}")
        if old and qa.get(old):
            return await say("QA has it already", f"It's **{qa.code(old)}**{post_link(old)}")
        dev = self.bot.get_cog("DevDesk")
        d = tk.card_data(tid)
        if dev is not None:
            said, shots = await dev.ticket_story(t)
        else:
            said, shots = "\n".join(str(d.get(k) or "").strip() for k in ("problem", "extra")).strip(), []
        chk = devgate.check(said)
        if chk.kind in ("purchase", "exploit"):          # never on the QA board: money and cheating go to Kian and Dalz
            return await say("This one isn't for QA", f"{chk.why}\nPress **Hand in** on the ticket (or pick it in the menu). "
                                                      "Only Kian and Dalz see it.")
        if not chk.ok and not force:
            return await cards.show(it, qa_gate_view(tid, chk))
        files = await dev.shot_files(shots) if dev is not None else []
        prof = (d.get("profile") or {}).get("roblox") or {}
        player = f"{prof.get('name')} (`{prof['id']}`)" if prof.get("id") else ""
        bid, text = await self.from_ticket(t, said, "", it.user, files=files, player=player)
        if bid is None:
            return await say("Not sent", text)
        from .tickets import TicketButton
        await cards.show(it, cards.note("QA has it", f"{text}\nYou can close the ticket now. Pick **It needs a fix in the game**.",
                                        TicketButton("close", tid)))
        if isinstance(it.channel, discord.Thread):
            try:
                await it.channel.send(f"{it.user.mention} sent it to QA. {text}", allowed_mentions=NONE)
            except discord.HTTPException:
                pass
        await tk_cog.refresh(tid)

    async def from_ticket(self, t, problem: str, extra: str, by: discord.abc.User, files=(), player: str = "",
                          note: str = "") -> tuple[int | None, str]:
        """A player's ticket becomes a bug card with the player as the reporter. Returns (its number or None, a line)."""
        old = db.kv_get(f"ticket_qa:{t['id']}")
        if old and qa.get(old):
            return None, f"It's there already, as **{qa.code(old)}**{post_link(old)}"
        if self.forum() is None:
            return None, "The bot can't find #bug-reports in Staff HQ."
        said = (problem or "").strip() + (f"\n{extra.strip()}" if (extra or "").strip() else "")
        d = devdraft.draft(said)
        title = d.title if d.title != "Untitled" else "Player bug"
        r = qa.add(title[:90], d.body(said, player, len(files), note), reporter=t["user_id"], source="ticket",
                   ticket_id=t["id"], by=by.id)
        th = await self.post_bug(r["id"], files=files)
        if th is None:
            return None, "The bot couldn't make the post. Try again in a minute."
        db.kv_set(f"ticket_qa:{t['id']}", r["id"])
        where = f" {th.mention}" if getattr(th, "mention", None) else ""
        return r["id"], (f"It's **{qa.code(r['id'])}**{where} now. The bot wrote the report, and tells the player when it's fixed.")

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
                made = await forum.create_thread(name="How bugs work", view=guide_view(),
                                                 allowed_mentions=NONE)
                th = made.thread
                db.kv_set("qa_guide_thread", th.id)
            else:
                await th.get_partial_message(th.id).edit(view=guide_view())
                if th.name != "How bugs work":
                    await th.edit(name="How bugs work")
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
        await self.redraw_all()
        for bid in qa.stale_needs_info(db.now()):
            qa.close(bid, f"{qa.GAVE_UP} in {qa.settings()['needs_info_days']} days.")
            await self.refresh(bid)

    @loop.before_loop
    async def _ready(self):
        await self.bot.wait_until_ready()

    # ---------- commands (Staff HQ) ----------
    group = app_commands.Group(name="qa", description="QA bugs", default_permissions=discord.Permissions(administrator=True))

    @group.command(name="import", description="Copy the open bugs from the old QA server into #bug-reports (once)")
    async def qa_import(self, interaction: discord.Interaction, go: bool = False):
        if not (hqmod.is_boss(interaction.user.id) or interaction.user.id in hqmod.devs()):
            return await cards.show(interaction, cards.note("Only for Kian and Dalz"))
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
