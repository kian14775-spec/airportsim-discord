"""The developers' desk (Staff HQ, Developers): Kian + Dalz's one list of game work.

- #dev-desk: one live card: what is next, how many bugs wait, what is ready for the next update. **Next bug** hands a
  developer one bug with its report, **Mark fixed** takes a whole list at once, **Work list** is everything as one file.
- #dev-board (forum): one post per item: what it is, at most three buttons, and one menu for the rest. Ways to cheat
  never go in the forum: a private thread in #dev-desk (developers only).
- Ready for update = the fix goes to QA by itself (asbot/retest.py, cogs/retest.py). It works, and a Senior signed it:
  the card says so. Still broken: the item comes back to Doing with the tester's words.
- Items arrive by themselves: a bug a Senior signed (cogs/qa.py), a ticket Kian or Dalz sends, or /dev add.
  The same request twice = one item with a counter (asbot/devboard.py).
- Very urgent = a DM to both developers. The rest waits on the list and on their desk.
- An answer to a question goes back to the player's ticket (or a DM if the ticket closed).
- Game update (news.py sends game_updated): Ready -> Shipped, the players who reported it get one "fixed" DM, the people
  who tested and signed it hear that it's live, and a text for #dev-logs is ready on the desk.
- Public bug items feed the Known issues line on the #support card (news.py).
"""
from __future__ import annotations

import asyncio
import io
import logging

import discord
from discord import app_commands
from discord.ext import commands, tasks

from .. import cards, crew, db, devboard as dv, devdraft, devgate, names, opsart, retest, ui
from ..core import channel, guarded
from . import hq as hqmod

log = logging.getLogger("asbot")
ACTS = {"take": ("I'll take it", discord.ButtonStyle.primary), "planned": ("Later", discord.ButtonStyle.secondary),
        "doing": ("Doing", discord.ButtonStyle.secondary), "ready": ("It's fixed", discord.ButtonStyle.secondary),
        "wontfix": ("We won't fix it", discord.ButtonStyle.secondary), "answer": ("Answer", discord.ButtonStyle.primary),
        "reopen": ("Open it again", discord.ButtonStyle.secondary), "back": ("Not for us", discord.ButtonStyle.secondary)}
TOOLS = {"edit": "Change it", "merge": "Same as another one", "split": "Two bugs in one", "brief": "Copy the report"}
PRIORITY_WORDS = {1: "fix it now", 2: "fix it for the next update", 3: "fix it later", 4: "no hurry"}
CARD_LOOK = 3                  # raise it after a new look: every open card is drawn again, slowly
EXTRA_TAGS = dv.AREA_TAGS + ("Mobile", "Tested")      # added to the dev-board forum when they are missing
CARD_TEXT = 3600               # a card holds 4000 characters of text in all: the details give way first
SHOTS_MAX = 6                  # pictures / clips copied from a ticket onto its dev item
SHOT_BYTES = 8_000_000          # one file
SHOTS_TOTAL = 24_000_000        # all of them in one message


def dev_ids() -> list[int]:
    """Kian + Dalz (hq.devs in config). Founders who don't work on the game are not on the Dev Desk."""
    return hqmod.devs() or hqmod.director()


def is_dev(uid: int) -> bool:
    return uid in dev_ids()


def dev_name(uid: int | None) -> str:
    if not uid:
        return "nobody yet"
    return f"<@{uid}>"


def what_line(r) -> str:
    """"DEV-12, a bug in Ground crew, on Mobile"."""
    kind = dv.KINDS[r["kind"]].lower()
    a = "an" if kind[0] in "aeiou" else "a"
    return (f"{dv.code(r['id'])}, {a} {kind} in {dv.area_of(r)}" if r["kind"] in dv.FIXABLE else f"{dv.code(r['id'])}, {a} {kind}") + (
        f", on {r['device']}" if r["device"] else "")


def state_line(r) -> str:
    who = f", {dev_name(r['owner'])} has it" if r["owner"] else "" if r["status"] == "ready" else ", nobody has it yet"
    return f"**{dv.STATUSES[r['status']]}**" + (who if r["status"] in dv.OPEN else "")


def item_view(r) -> cards.CardView:
    """One item: what it is, at most three buttons, one menu."""
    st, iid = r["status"], r["id"]
    head = cards.title(r["title"], f"{what_line(r)}\n**P{r['priority']}**, {PRIORITY_WORDS.get(r['priority'], 'later')}\n{state_line(r)}")
    facts = [f"Asked {r['reports']} times." if r["reports"] > 1 else ""]
    ticks = dv.jl(r["tickets"])
    if ticks:
        facts.append(("From ticket " if len(ticks) == 1 else "From tickets ") + ", ".join(f"{t:04d}" for t in ticks[:8]) + ".")
    if r["by_id"]:
        facts.append(f"Sent by <@{r['by_id']}>.")
    facts = [f for f in facts if f]
    links = dv.jl(r["links"])
    qa_line = retest.line(iid)
    side = []                                      # everything but the details, which get the room that is left
    if r["test"]:
        side.append(("How to test the fix", r["test"][:900]))
    if qa_line:
        side.append(("QA", qa_line[:400]))
    if links:
        side.append(("Links", "\n".join(links[:5])))
    if r["answer"]:
        side.append(("Answer", r["answer"][:900]))
    if r["reason"] and st == "wontfix":
        side.append(("Why not", r["reason"][:400]))
    room = CARD_TEXT - len(r["title"]) - 250 - sum(len(k) + len(v) + 8 for k, v in side) - sum(map(len, facts))
    parts = [head]
    if r["body"]:
        parts.append(cards.section("What happens", dv.told(r["body"])[:max(500, min(1800, room))]))
    parts += [cards.section(k, v) for k, v in side]
    if st in dv.OPEN:
        btns = []
        if r["kind"] == "question":
            btns.append(ItemButton("answer", iid))
        if not r["owner"]:
            btns.append(ItemButton("take", iid))
        if st != "ready" and r["kind"] != "question":
            btns.append(ItemButton("ready", iid, main=bool(r["owner"])))
        parts += [cards.row(*btns) if btns else None, cards.row(DevMenu(iid, r))]
    else:
        parts.append(cards.row(ItemButton("reopen", iid), ToolButton("brief", iid)))
    if facts:
        parts.append(cards.small(" ".join(facts)))
    return cards.CardView(cards.container(*parts))


class ItemButton(discord.ui.DynamicItem[discord.ui.Button],
                 template=r"asbot:dv:(?P<act>take|planned|doing|ready|wontfix|answer|reopen|back):(?P<id>\d+)"):
    def __init__(self, act: str, iid: int, main: bool = False):
        label, style = ACTS[act]
        super().__init__(discord.ui.Button(label=label, style=discord.ButtonStyle.primary if main else style,
                                           custom_id=f"asbot:dv:{act}:{iid}"))
        self.act, self.iid = act, iid

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["act"], int(match["id"]))

    async def callback(self, interaction: discord.Interaction):
        await interaction.client.get_cog("DevDesk").act(interaction, self.iid, self.act)


class DevMenu(discord.ui.DynamicItem[discord.ui.Select], template=r"asbot:dvm:(?P<id>\d+)"):
    """Everything else on an item, each with one line that says what it does."""

    def __init__(self, iid: int, r=None):
        st, p = (r["status"], r["priority"]) if r is not None else ("new", 0)
        opts = [("brief", "Copy the report", "As plain text, for whoever fixes it."),
                ("edit", "Change it", "The title, the report, how QA tests it."),
                ("doing", "I work on it now", "It goes to Doing.") if st != "doing" else None,
                ("planned", "Later", "It goes to Planned.") if st != "planned" else None,
                *[(f"p{n}", f"P{n}", f"{w[0].upper()}{w[1:]}.") for n, w in PRIORITY_WORDS.items() if n != p],
                ("merge", "Same as another one", "The two become one."),
                ("split", "Two bugs in one", "The second one gets its own post."),
                ("back", "Not for us", "Player Support answers it."),
                ("wontfix", "We won't fix it", "It closes. Write why.")]
        super().__init__(discord.ui.Select(custom_id=f"asbot:dvm:{iid}", placeholder="Something else", options=[
            discord.SelectOption(label=o[1], description=o[2], value=o[0]) for o in opts if o]))
        self.iid = iid

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["id"]))

    async def callback(self, interaction: discord.Interaction):
        cog: DevDesk = interaction.client.get_cog("DevDesk")
        act = self.item.values[0]
        await cog.act(interaction, self.iid, act)
        if act in ("brief", "edit", "merge", "split", "wontfix"):
            await cog.refresh_item(self.iid)         # the menu shows its own words again


class PrioritySelect(discord.ui.DynamicItem[discord.ui.Select], template=r"asbot:dvp:(?P<id>\d+)"):
    """On cards from before the menu. It still works."""

    def __init__(self, iid: int):
        super().__init__(discord.ui.Select(custom_id=f"asbot:dvp:{iid}", placeholder="Priority", options=[
            discord.SelectOption(label=f"P{p}", description=w, value=str(p)) for p, w in PRIORITY_WORDS.items()]))
        self.iid = iid

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["id"]))

    async def callback(self, interaction: discord.Interaction):
        await interaction.client.get_cog("DevDesk").act(interaction, self.iid, f"p{self.item.values[0]}")


class ToolButton(discord.ui.DynamicItem[discord.ui.Button],
                 template=r"asbot:dvt:(?P<act>edit|merge|split|brief):(?P<id>\d+)"):
    def __init__(self, act: str, iid: int):
        super().__init__(discord.ui.Button(label=TOOLS[act], style=discord.ButtonStyle.secondary,
                                           custom_id=f"asbot:dvt:{act}:{iid}"))
        self.act, self.iid = act, iid

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["act"], int(match["id"]))

    async def callback(self, interaction: discord.Interaction):
        await interaction.client.get_cog("DevDesk").act(interaction, self.iid, self.act)


class EditModal(discord.ui.Modal, title="Change it"):
    """A developer rewrites an item: title, area, report and how QA tests the fix."""

    def __init__(self, cog: "DevDesk", r):
        super().__init__(timeout=1800)
        self.cog, self.iid = cog, r["id"]
        area = dv.area_of(r)
        self.what = discord.ui.TextInput(max_length=120, default=r["title"][:120])
        self.area = discord.ui.Select(options=[discord.SelectOption(label=a, value=a, default=a == area)
                                               for a in dv.AREAS])
        self.body = discord.ui.TextInput(max_length=3000, required=False, style=discord.TextStyle.paragraph,
                                         default=(r["body"] or "")[:3000])
        self.test = discord.ui.TextInput(max_length=900, required=False, style=discord.TextStyle.paragraph,
                                         default=(r["test"] or "")[:900],
                                         placeholder="1. Spawn a 737 at La Palma.\n2. Open the cargo door...")
        self.add_item(discord.ui.Label(text="What goes wrong, in one line", component=self.what))
        self.add_item(discord.ui.Label(text="Where in the game", component=self.area))
        self.add_item(discord.ui.Label(text="The report", component=self.body))
        self.add_item(discord.ui.Label(text="How does QA test the fix?", component=self.test,
                                       description="The steps, in order. Testers see exactly this."))

    async def on_submit(self, interaction: discord.Interaction):
        await cards.wait(interaction)
        dv.edit(self.iid, str(self.what), str(self.body), interaction.user.id,
                area=(self.area.values or [None])[0], test=str(self.test))
        await self.cog.changed(self.iid)
        await cards.show(interaction, cards.note("Saved", f"{dv.code(self.iid)} shows your version now."))


class MergeModal(discord.ui.Modal, title="Same as another one"):
    """Two items about one bug. This one closes; its players, tickets, links and files join the other."""

    def __init__(self, cog: "DevDesk", r):
        super().__init__(timeout=900)
        self.cog, self.iid = cog, r["id"]
        self.into = discord.ui.TextInput(max_length=12, placeholder="DEV-12")
        self.add_item(discord.ui.Label(text="Which one is the same bug?", component=self.into,
                                       description="Its number. This one closes, the other one keeps everything."))

    async def on_submit(self, interaction: discord.Interaction):
        await cards.wait(interaction)
        into = dv.parse_code(str(self.into))
        text = "Type the number, like **DEV-12**." if into is None else \
            await self.cog.merge_items(self.iid, into, interaction.user.id)
        try:                                # this card's post is deleted with the merge
            await cards.show(interaction, cards.note("Same as another one", text))
        except discord.HTTPException:
            pass


class SplitModal(discord.ui.Modal, title="Two bugs in one"):
    """One report held two bugs. The second one gets its own item, with the same players and tickets."""

    def __init__(self, cog: "DevDesk", r):
        super().__init__(timeout=1800)
        self.cog, self.iid = cog, r["id"]
        self.what = discord.ui.TextInput(max_length=120)
        self.body = discord.ui.TextInput(max_length=3000, required=False, style=discord.TextStyle.paragraph)
        self.add_item(discord.ui.Label(text="The second bug, in one line", component=self.what))
        self.add_item(discord.ui.Label(text="Its report", component=self.body, description="Empty = the same report as this one."))

    async def on_submit(self, interaction: discord.Interaction):
        await cards.wait(interaction)
        text = await self.cog.split_item(self.iid, str(self.what), str(self.body), interaction.user.id)
        await cards.show(interaction, cards.note("Two bugs in one", text))


class AnswerModal(discord.ui.Modal, title="Answer"):
    def __init__(self, cog: "DevDesk", iid: int):
        super().__init__(timeout=1800)
        self.cog, self.iid = cog, iid
        self.text = discord.ui.TextInput(style=discord.TextStyle.paragraph, max_length=1500)
        self.add_item(discord.ui.Label(text="Your answer", component=self.text, description="The player gets it exactly like this."))

    async def on_submit(self, interaction: discord.Interaction):
        await cards.wait(interaction)
        dv.answer(self.iid, str(self.text), interaction.user.id)
        sent = await self.cog.send_answer(self.iid, interaction.user, str(self.text))
        await self.cog.changed(self.iid)
        await cards.show(interaction, cards.note("Answered", "The player got it." if sent else "It's saved on the card."))


class WontFixModal(discord.ui.Modal, title="We won't fix it"):
    def __init__(self, cog: "DevDesk", iid: int):
        super().__init__(timeout=900)
        self.cog, self.iid = cog, iid
        self.why = discord.ui.TextInput(max_length=300)
        self.add_item(discord.ui.Label(text="Why not? One line.", component=self.why, description="It stays on the card."))

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer()
        dv.set_status(self.iid, "wontfix", interaction.user.id, str(self.why))
        await self.cog.changed(self.iid)


class AddModal(discord.ui.Modal, title="Add something"):
    def __init__(self, cog: "DevDesk"):
        super().__init__(timeout=1800)
        self.cog = cog
        self.kind = discord.ui.Select(options=[discord.SelectOption(label=v, value=k, default=k == "note")
                                               for k, v in dv.KINDS.items()])
        self.what = discord.ui.TextInput(max_length=120)
        self.note = discord.ui.TextInput(style=discord.TextStyle.paragraph, required=False, max_length=1500)
        self.add_item(discord.ui.Label(text="What is it?", component=self.kind))
        self.add_item(discord.ui.Label(text="In one line", component=self.what))
        self.add_item(discord.ui.Label(text="More about it", component=self.note))

    async def on_submit(self, interaction: discord.Interaction):
        await cards.wait(interaction)
        r, merged = await self.cog.new_item((self.kind.values or ["note"])[0], str(self.what), str(self.note),
                                            by=interaction.user.id)
        await cards.show(interaction, cards.note("Saved", self.cog.added_text(r, merged)))


class FixButton(discord.ui.DynamicItem[discord.ui.Button], template=r"asbot:dvf:(?P<id>\d+)"):
    """Under "The developers have it" in a ticket: the bot wrote the report, the people on the ticket may correct it."""

    def __init__(self, iid: int):
        super().__init__(discord.ui.Button(label="Change the report", style=discord.ButtonStyle.secondary,
                                           custom_id=f"asbot:dvf:{iid}"))
        self.iid = iid

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["id"]))

    async def callback(self, interaction: discord.Interaction):
        cog: DevDesk = interaction.client.get_cog("DevDesk")
        r = dv.get(self.iid)
        no = "That one is closed." if r is None or r["status"] not in dv.OPEN else cog.may_touch(interaction.user, r)
        if no:
            return await cards.show(interaction, cards.note("Not this time", no))
        await interaction.response.send_modal(FixModal(cog, r))


class FixModal(discord.ui.Modal, title="Change the report"):
    """The bot's report, open for a correction. It is already filled in."""

    def __init__(self, cog: "DevDesk", r):
        super().__init__(timeout=1800)
        self.cog, self.iid = cog, r["id"]
        self.what = discord.ui.TextInput(max_length=120, default=r["title"][:120])
        self.body = discord.ui.TextInput(max_length=3000, style=discord.TextStyle.paragraph, default=(r["body"] or "")[:3000])
        self.add_item(discord.ui.Label(text="What goes wrong, in one line", component=self.what))
        self.add_item(discord.ui.Label(text="The report", component=self.body, description="Change only what is wrong."))

    async def on_submit(self, interaction: discord.Interaction):
        await cards.wait(interaction)
        dv.edit(self.iid, str(self.what), str(self.body), interaction.user.id)
        await self.cog.changed(self.iid)
        await cards.show(interaction, cards.note("Saved", f"{dv.code(self.iid)} shows your version now."))


class FixedModal(discord.ui.Modal, title="Mark fixed"):
    """Several items fixed at once: they go to Ready for update and to QA. The text can be the fixer's own report:
    one line per item, with how to test it behind "Test:"."""

    def __init__(self, cog: "DevDesk"):
        super().__init__(timeout=1800)
        self.cog = cog
        self.text = discord.ui.TextInput(
            style=discord.TextStyle.paragraph, max_length=4000,
            placeholder="DEV-12 fixed. Test: spawn a 737, open the cargo door, press Close.\nDEV-14 fixed.")
        self.add_item(discord.ui.Label(text="Which ones are fixed?", component=self.text, description="One per line. QA tests them next."))

    async def on_submit(self, interaction: discord.Interaction):
        await cards.wait(interaction)
        await cards.show(interaction, cards.note("Mark fixed", await self.cog.mark_fixed(str(self.text), interaction.user.id)))


class BoardButton(discord.ui.DynamicItem[discord.ui.Button],
                  template=r"asbot:dvb:(?P<act>add|mine|next|list|fixed)"):
    LABELS = {"add": "Add something", "mine": "Mine", "next": "Next bug", "list": "Work list", "fixed": "Mark fixed"}

    def __init__(self, act: str):
        super().__init__(discord.ui.Button(label=self.LABELS[act], custom_id=f"asbot:dvb:{act}",
                                           style=discord.ButtonStyle.primary if act == "next"
                                           else discord.ButtonStyle.secondary))
        self.act = act

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["act"])

    async def callback(self, interaction: discord.Interaction):
        cog: DevDesk = interaction.client.get_cog("DevDesk")
        uid = interaction.user.id
        if not is_dev(uid):
            return await cards.show(interaction, only_devs())
        if self.act == "add":
            return await interaction.response.send_modal(AddModal(cog))
        if self.act == "fixed":
            return await interaction.response.send_modal(FixedModal(cog))
        if self.act == "list":
            await interaction.response.defer(ephemeral=True, thinking=True)
            return await interaction.followup.send(**cog.worklist_message(), ephemeral=True)
        await cards.show(interaction, cog.next_view(uid) if self.act == "next" else cog.mine_card(uid))


class NextButton(discord.ui.DynamicItem[discord.ui.Button], template=r"asbot:dvn:(?P<act>take|skip|done):(?P<id>\d+)"):
    """On the private Next bug card: it's yours, see another one, or it's fixed."""
    LOOK = {"take": ("I'll do this one", True), "skip": ("Another one", False), "done": ("It's fixed", True)}

    def __init__(self, act: str, iid: int):
        label, main = self.LOOK[act]
        super().__init__(discord.ui.Button(label=label, custom_id=f"asbot:dvn:{act}:{iid}",
                                           style=discord.ButtonStyle.primary if main else discord.ButtonStyle.secondary))
        self.act, self.iid = act, iid

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["act"], int(match["id"]))

    async def callback(self, interaction: discord.Interaction):
        cog: DevDesk = interaction.client.get_cog("DevDesk")
        uid = interaction.user.id
        if not is_dev(uid):
            return await cards.show(interaction, only_devs())
        if self.act == "skip":
            return await cards.show(interaction, cog.next_view(uid, after=self.iid))
        r = dv.get(self.iid)
        if r is None or r["status"] not in dv.OPEN or (r["owner"] and r["owner"] != uid):
            return await cards.show(interaction, cog.next_view(uid))       # gone, or the other one was faster
        await cards.wait(interaction)
        dv.take(self.iid, uid)
        want = "doing" if self.act == "take" else "ready"
        if r["status"] != want:
            dv.set_status(self.iid, want, uid)
        await cog.changed(self.iid)
        if self.act == "done":
            return await cog.after(interaction, f"{dv.code(self.iid)} goes to QA now. They test it.")
        view, files = cog.mine_view(dv.get(self.iid))
        await cards.show(interaction, view, files)


def only_devs() -> cards.CardView:
    return cards.note("Only for Kian and Dalz")


class ChangelogButton(discord.ui.DynamicItem[discord.ui.Button], template=r"asbot:dvc:(?P<n>\d+)"):
    def __init__(self, n: int):
        super().__init__(discord.ui.Button(label="Change it and post it", style=discord.ButtonStyle.primary,
                                           custom_id=f"asbot:dvc:{n}"))
        self.n = n

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["n"]))

    async def callback(self, interaction: discord.Interaction):
        if not is_dev(interaction.user.id):
            return await cards.show(interaction, only_devs())
        from .news import AnnounceModal
        main = interaction.client.get_guild(interaction.client.guild_id)
        target = channel(main, "devlogs") if main else None
        if target is None:
            return await cards.show(interaction, cards.note("The bot can't find #dev-logs"))
        draft = db.kv_get(f"dev_changelog:{self.n}", {})
        await interaction.response.send_modal(AnnounceModal(target, None, title=draft.get("title", "Update notes"),
                                                            body=draft.get("body", "")))


class DevDesk(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        dv.tables()
        bot.add_dynamic_items(ItemButton, DevMenu, PrioritySelect, BoardButton, ChangelogButton, FixButton, ToolButton, NextButton)
        self.dirty = True
        self.loop.start()

    def cog_unload(self):
        self.loop.cancel()

    def mark(self) -> None:
        """An item changed: redraw the #dev-desk board in ~1.5 s (the 2-min loop is only the backup)."""
        self.dirty = True
        cards.soon("dev_desk_board", self.post_board)
        card = self.bot.get_cog("NextUpdate")
        if card is not None:
            card.mark()

    def hq(self) -> discord.Guild | None:
        gid = hqmod.conf().get("guild_id")
        return self.bot.get_guild(int(gid)) if gid else None

    async def dm(self, uid: int, **kw) -> discord.Message | None:
        try:
            user = self.bot.get_user(uid) or await self.bot.fetch_user(uid)
            return await user.send(**kw)
        except discord.HTTPException:
            return None

    # ---------- every press on a card ----------
    async def after(self, it: discord.Interaction, text: str) -> None:
        """Back on the desk, with what just happened on top."""
        desk = self.bot.get_cog("Desk")
        if desk is not None:
            return await desk.open(it, text)
        await cards.show(it, cards.note("Done", text))

    async def act(self, it: discord.Interaction, iid: int, act: str) -> None:
        uid = it.user.id
        r = dv.get(iid)
        why = "Only for Kian and Dalz" if not is_dev(uid) else "That one is gone" if r is None else None
        if why is None and act in ("edit", "merge", "split", "wontfix", "answer") and r["status"] not in dv.OPEN:
            why = "That one is closed"
        if why is None and act == "take" and r["owner"] and r["owner"] != uid:
            why = f"{names.who(r['owner'])} has it"
        if why:
            return await cards.show(it, cards.note(why))
        form = {"answer": lambda: AnswerModal(self, iid), "wontfix": lambda: WontFixModal(self, iid),
                "edit": lambda: EditModal(self, r), "merge": lambda: MergeModal(self, r), "split": lambda: SplitModal(self, r)}.get(act)
        if form:
            return await it.response.send_modal(form())
        if act == "brief":
            return await it.response.send_message(**self.brief_message(r), ephemeral=True)
        if act == "back":                # not a job for the developers: off the board, back to Player Support
            await cards.wait(it)
            text = await self.send_back(iid, uid)
            try:                         # the post is deleted with the item, so this answer may have nowhere to land
                await cards.show(it, cards.note("Not for us", text))
            except discord.HTTPException:
                pass
            return
        await it.response.defer()
        if act == "take":
            dv.take(iid, uid)
        elif act == "reopen":
            dv.set_status(iid, "new", uid)
        elif act in ("p1", "p2", "p3", "p4"):
            dv.set_priority(iid, int(act[1]), uid)
        else:
            if act == "doing" and not r["owner"]:
                dv.take(iid, uid)
            dv.set_status(iid, act, uid)
        await self.changed(iid)

    # ---------- items ----------
    def added_text(self, r, merged: bool) -> str:
        where = f" <#{r['thread_id']}>" if r["thread_id"] else ""
        if merged:
            return f"It's the same as {dv.code(r['id'])}{where}, so it went there. Asked {r['reports']} times now."
        return f"It's {dv.code(r['id'])}{where}."

    async def new_item(self, kind: str, title: str, body: str = "", **kw):
        r, merged = dv.add(kind, title, body, **kw)
        if not merged:
            await self.post_item(r["id"])
            r = dv.get(r["id"])
            if r["priority"] == 1:
                await self.alert_p1(r)
        else:
            await self.refresh_item(r["id"])
        self.mark()
        return dv.get(r["id"]), merged

    async def alert_p1(self, r) -> None:
        g = self.hq()
        link = f"https://discord.com/channels/{g.id}/{r['thread_id']}" if g and r["thread_id"] else ""
        btns = [discord.ui.Button(label="Open it", url=link)] if link else []
        for uid in dev_ids():
            await self.dm(uid, view=cards.note("This one can't wait", f"**{r['title']}**\n{(r['body'] or '')[:1200]}", *btns,
                                               small_line=f"P1, {dv.code(r['id'])}"))

    def tags_for(self, forum: discord.ForumChannel, r) -> list[discord.ForumTag]:
        """A post carries 5 tags at most: type, status, area, then P1 / Tested / Mobile as far as they fit."""
        want = [dv.TAG_OF_KIND[r["kind"]], dv.TAG_OF_STATUS[r["status"]], dv.area_of(r)]
        if r["priority"] == 1:
            want.append("P1")
        if r["status"] in retest.TESTABLE and retest.tested(r["id"]):
            want.append("Tested")
        if r["device"] == "Mobile":
            want.append("Mobile")
        have = {t.name: t for t in forum.available_tags}
        return [have[n] for n in want if n in have][:5]

    async def ensure_tags(self) -> int:
        """The dev-board forum gets the area tags, Mobile and Tested when they are missing. Nothing is removed or
        renamed (layout/hq.yaml lists the same tags, so a later layout run agrees)."""
        g = self.hq()
        forum = channel(g, "dev_board") if g else None
        if not isinstance(forum, discord.ForumChannel):
            return 0
        have = {t.name for t in forum.available_tags}
        missing = [n for n in EXTRA_TAGS if n not in have]
        if not missing or len(have) + len(missing) > 20:
            return 0
        try:
            await forum.edit(available_tags=list(forum.available_tags) + [discord.ForumTag(name=n) for n in missing],
                             reason="Dev Desk: area, Mobile and Tested tags")
        except discord.HTTPException as e:
            log.warning("dev board tags: %s", e)
            return 0
        return len(missing)

    async def post_item(self, iid: int) -> None:
        g = self.hq()
        r = dv.get(iid)
        if g is None or r is None:
            return
        name = f"{dv.code(iid)} · {r['title']}"[:100]
        try:
            if r["kind"] == "exploit":   # never in the forum: a private thread only devs are in
                desk = channel(g, "dev_desk")
                if desk is None:
                    return
                th = await desk.create_thread(name=name, type=discord.ChannelType.private_thread, invitable=False)
                msg = await th.send(view=item_view(r), allowed_mentions=discord.AllowedMentions.none())
                for uid in dev_ids():
                    try:
                        await th.add_user(discord.Object(uid))
                    except discord.HTTPException:
                        pass
                dv.set_thread(iid, th.id)
                db.kv_set(f"dev_card:{iid}", msg.id)
                return
            forum = channel(g, "dev_board")
            if not isinstance(forum, discord.ForumChannel):
                return
            made = await forum.create_thread(name=name, view=item_view(r), applied_tags=self.tags_for(forum, r),
                                             allowed_mentions=discord.AllowedMentions.none())
            dv.set_thread(iid, made.thread.id)
            db.kv_set(f"dev_card:{iid}", made.message.id)
        except discord.HTTPException as e:
            log.warning("dev item %s post: %s", iid, e)

    async def refresh_item(self, iid: int) -> None:
        r = dv.get(iid)
        if r is None or not r["thread_id"]:
            return
        try:
            th = self.bot.get_channel(r["thread_id"]) or await self.bot.fetch_channel(r["thread_id"])
            if getattr(th, "archived", False):
                await th.edit(archived=False)
            msg = await th.fetch_message(db.kv_get(f"dev_card:{iid}", th.id))
            await msg.edit(view=item_view(r), allowed_mentions=discord.AllowedMentions.none())
            change = {}
            name = f"{dv.code(iid)} · {r['title']}"[:100]
            if getattr(th, "name", name) != name:
                change["name"] = name
            if isinstance(th.parent, discord.ForumChannel):
                tags = self.tags_for(th.parent, r)
                if {t.id for t in tags} != {t.id for t in th.applied_tags}:
                    change["applied_tags"] = tags
            if change:
                await th.edit(**change)
        except discord.HTTPException as e:
            log.warning("dev item %s refresh: %s", iid, e)

    async def redraw_all(self) -> None:
        """A new look: every open card once, slowly, so Discord doesn't slow the bot down."""
        for r in dv.open_items():
            if r["thread_id"]:
                await self.refresh_item(r["id"])
                await asyncio.sleep(2)
        db.kv_set("dev_card_look", CARD_LOOK)

    async def changed(self, iid: int, card: bool = True) -> None:
        try:                              # Ready = a check for QA; back with the developers = that check goes
            retest.on_status(iid)
        except Exception as e:  # noqa: BLE001 - the QA side must never break the Dev Desk
            log.warning("fix check after dev change: %s", e)
        if card:
            await self.refresh_item(iid)
        self.mark()
        rt = self.bot.get_cog("Retest")
        if rt:
            rt.mark()
        qa_cog = self.bot.get_cog("QA")   # QA bug cards follow their item (Fixed -> re-test, Won't fix -> closed)
        if qa_cog:
            try:
                await qa_cog.dev_changed(iid)
            except Exception as e:  # noqa: BLE001 - a QA card problem must never break the Dev Desk
                log.warning("qa cards after dev change: %s", e)
        news = self.bot.get_cog("News")
        if news:
            try:
                await news.render_status()
            except Exception as e:  # noqa: BLE001
                log.warning("status card after dev change: %s", e)

    # ---------- merge, split, brief ----------
    async def copy_files(self, from_thread: int | None, to_thread: int | None, text: str) -> int:
        """The pictures and clips under one post, sent again under another (a link to a file dies after a day)."""
        if not from_thread or not to_thread:
            return 0
        try:
            src = self.bot.get_channel(from_thread) or await self.bot.fetch_channel(from_thread)
            dst = self.bot.get_channel(to_thread) or await self.bot.fetch_channel(to_thread)
            shots = []
            async for m in src.history(limit=60, oldest_first=True):
                shots += list(m.attachments)
            files = await self.shot_files(shots[:10])
            if files:
                await dst.send(text, files=files, allowed_mentions=discord.AllowedMentions.none())
            return len(files)
        except discord.HTTPException as e:
            log.warning("dev files %s -> %s: %s", from_thread, to_thread, e)
            return 0

    async def merge_items(self, src: int, into: int, by: int | None) -> str:
        """**Merge** on a dev card: `src` closes and everything it had joins `into` (reporters, tickets, links,
        files, QA bugs). The tickets get their answer from the item that stays."""
        a = dv.get(src)
        why = dv.merge(src, into, by)
        if why:
            return why
        b = dv.get(into)
        for tid in dv.jl(a["tickets"]):
            db.kv_set(f"ticket_dev:{tid}", into)
        from .. import qa
        qa.tables()
        moved = [x["id"] for x in qa.by_dev_item(src)]      # before changed(src): a merge is not a Won't fix
        db.run("UPDATE qa_bugs SET dev_item=? WHERE dev_item=?", into, src)
        n = await self.copy_files(a["thread_id"], b["thread_id"], f"Files from {dv.code(src)} (merged in).")
        if a["thread_id"]:
            try:
                th = self.bot.get_channel(a["thread_id"]) or await self.bot.fetch_channel(a["thread_id"])
                await th.delete()
            except discord.HTTPException as e:
                log.warning("dev item %s delete post: %s", src, e)
        await self.changed(src, card=False)
        await self.changed(into)
        qa_cog = self.bot.get_cog("QA")
        for bid in moved:
            if qa_cog:
                await qa_cog.refresh(bid)
        where = f" <#{b['thread_id']}>" if b["thread_id"] else ""
        return f"{dv.code(src)} is part of **{dv.code(into)}** now{where}" + (
            f", with {n} file{'s' if n != 1 else ''}." if n else ".")

    async def split_item(self, src: int, title: str, body: str, by: int | None) -> str:
        """**Split** on a dev card: the second bug of one report gets its own item."""
        a = dv.get(src)
        if a is None or a["status"] not in dv.OPEN:
            return "That one is closed."
        if not title.strip():
            return "Give the second bug a title."
        r = dv.split(src, title, body.strip() or f"Split off {dv.code(src)}.\n{a['body']}", by)
        await self.post_item(r["id"])
        await self.changed(src)
        r = dv.get(r["id"])
        where = f" <#{r['thread_id']}>" if r["thread_id"] else ""
        return (f"The second bug is **{dv.code(r['id'])}** now{where}.\n"
                f"Pick **Change it** on {dv.code(src)}, so it only holds the first one.")

    async def mark_fixed(self, text: str, by: int) -> str:
        """**Mark fixed** on the board: every item the text names goes to Ready for update (and so to the QA test
        board), with its test steps when the text gives them."""
        rows = dv.parse_fixed(text)
        if not rows:
            return "There are no item numbers in it. Write one per line, like **DEV-12 fixed. Test: ...**"
        done, skipped = [], []
        for iid, test in rows[:40]:
            r = dv.get(iid)
            if r is None:
                skipped.append(f"{dv.code(iid)}: there is no such number")
                continue
            if r["status"] not in dv.OPEN:
                skipped.append(f"{dv.code(iid)}: closed ({dv.STATUSES[r['status']]})")
                continue
            if r["status"] == "ready" and not test:
                skipped.append(f"{dv.code(iid)}: was ready already")
                continue
            if test:
                dv.set_test(iid, test, by)
            if r["status"] != "ready":
                dv.set_status(iid, "ready", by)
            await self.changed(iid)
            done.append(dv.code(iid))
        out = []
        if done:
            out.append(f"**{len(done)}** go{'es' if len(done) == 1 else ''} to QA now: {', '.join(done)}.")
        if skipped:
            out.append("Not these:\n" + "\n".join(f"- {x}" for x in skipped[:15]))
        return "\n".join(out)

    def brief_message(self, r) -> dict:
        """An item as plain text in a code block (one press copies it), or as a file when it is long."""
        fence = "`" * 3
        text = dv.brief(r, retest.line(r["id"])).replace(fence, "'" * 3)
        if len(text) <= 1850:
            return {"content": f"{fence}\n{text}\n{fence}"}
        return {"content": f"{dv.code(r['id'])} is long, so here it is as a file.",
                "file": discord.File(io.BytesIO(text.encode("utf-8")), filename=f"{dv.code(r['id'])}.txt")}

    def worklist_message(self) -> dict:
        items = dv.open_items()
        text = dv.worklist(items, {r["id"]: retest.line(r["id"]) for r in items})
        return {"content": f"**{len(items)}** open items: the bugs first, by area, the most urgent on top. "
                           "Ideas are at the end.\nGive this file to whoever fixes them.",
                "file": discord.File(io.BytesIO(text.encode("utf-8")), filename="dev-work-list.txt")}

    async def open_item(self, it: discord.Interaction, iid: int) -> None:
        """From the desk of a developer: the bug it shows."""
        uid, r = it.user.id, dv.get(iid)
        if not is_dev(uid):
            return await self.bot.get_cog("Desk").open(it)
        if r is not None and r["owner"] == uid and r["status"] == "doing":
            view, files = self.mine_view(r)
            return await cards.show(it, view, files)
        await cards.show(it, self.next_view(uid, first=iid))

    def next_view(self, uid: int, after: int = 0, first: int = 0) -> cards.CardView:
        """The bug to do now, with its report. `after` = the one just skipped, `first` = the one to start with."""
        from .desk import GoButton
        q = dv.queue(uid)
        ids = [r["id"] for r in q]
        if after in ids:
            i = ids.index(after)
            q = q[i + 1:] + q[:i + 1]
        elif first in ids:
            q.insert(0, q.pop(ids.index(first)))
        if not q:
            return cards.CardView(cards.container(
                cards.title("No bug waits", "Every bug is taken, or ready for the update."), cards.row(GoButton("desk", label="Back"))))
        r, g = q[0], self.hq()
        btns = [NextButton("take", r["id"]), *([NextButton("skip", r["id"])] if len(q) > 1 else [])]
        if g and r["thread_id"]:
            btns.append(discord.ui.Button(label="Open the post", url=f"https://discord.com/channels/{g.id}/{r['thread_id']}"))
        asked = f"\nAsked {r['reports']} times" if r["reports"] > 1 else ""
        return cards.CardView(cards.container(
            cards.title(r["title"], f"{what_line(r)}\n**P{r['priority']}**, {PRIORITY_WORDS.get(r['priority'], 'later')}{asked}"),
            cards.section("What happens", dv.told(r["body"])[:1200]) if r["body"] else None,
            cards.row(*btns, GoButton("desk", label="Back")),
            cards.small(f"{len(q)} bug{'s wait' if len(q) != 1 else ' waits'}. Yours come first, then the most urgent.")))

    def mine_view(self, r) -> tuple[cards.CardView, list]:
        """It's yours: the whole report as text to copy, and one press when it's fixed."""
        from .desk import GoButton
        fence, files = "`" * 3, []
        text = dv.brief(r, retest.line(r["id"])).replace(fence, "'" * 3)
        body = cards.text(f"{fence}\n{text}\n{fence}")
        if len(text) > 3200:
            name = f"{dv.code(r['id'])}.txt"
            files = [discord.File(io.BytesIO(text.encode("utf-8")), filename=name)]
            body = discord.ui.File(f"attachment://{name}")
        return cards.CardView(cards.container(
            cards.title(f"{dv.code(r['id'])} is yours", "The report, to copy:"), body,
            cards.row(NextButton("done", r["id"]), NextButton("skip", r["id"]), GoButton("desk", label="Back")),
            cards.small("**It's fixed** sends it to QA. They test it before the update."))), files

    # ---------- from tickets: one press, the bot checks it and writes the report ----------
    def may_touch(self, user: discord.abc.User, r) -> str | None:
        """None = this person may send / fix this ticket's dev item. Else why not."""
        if is_dev(user.id):
            return None
        from . import tickets as tk
        tk_cog = self.bot.get_cog("Tickets")
        for tid in dv.jl(r["tickets"]):
            t = tk.ticket(tid)
            if t is not None and tk_cog is not None:
                return tk_cog.may_handle(user, t)
        return "Only the people on that ticket can change it."

    async def ticket_story(self, t) -> tuple[str, list]:
        """Everything the member wrote in the ticket, and the pictures and clips they sent. Their messages sit in
        the ticket post as bot messages with "(member)" in the author line (tickets.py relays them from the DM)."""
        from . import tickets as tk
        d = tk.card_data(t["id"])
        said = [str(d.get(k) or "").strip() for k in ("problem", "extra")]
        shots = []
        tk_cog = self.bot.get_cog("Tickets")
        th = await tk_cog.fetch_thread(t["thread_id"]) if tk_cog and t["thread_id"] else None
        if th is not None and hasattr(th, "history"):
            try:
                async for m in th.history(limit=150, oldest_first=True):
                    e = m.embeds[0] if m.embeds else None
                    if not (m.author.bot and e and e.author and str(e.author.name or "").endswith("(member)")):
                        continue
                    words = (e.description or "").strip()
                    if words and words != "*(attachment)*" and words not in said:
                        said.append(words)
                    shots += [a for a in m.attachments if (a.content_type or "").startswith(("image/", "video/"))]
            except discord.HTTPException as e:
                log.warning("ticket %s story: %s", t["id"], e)
        return "\n".join(x for x in said if x), shots[-SHOTS_MAX:]

    async def shot_files(self, shots) -> list[discord.File]:
        out, total = [], 0
        for a in shots:
            if a.size > SHOT_BYTES or total + a.size > SHOTS_TOTAL:
                continue
            try:
                out.append(await a.to_file())
                total += a.size
            except discord.HTTPException as e:
                log.warning("dev item screenshot %s: %s", getattr(a, "filename", "?"), e)
        return out

    async def send_from_ticket(self, it: discord.Interaction, tid: int) -> None:
        """Kian or Dalz sends a ticket straight to the developers' list. The bot writes the report."""
        from . import tickets as tk
        await cards.wait(it)
        t = tk.ticket(tid)
        tk_cog = self.bot.get_cog("Tickets")
        if t is None or tk_cog is None:
            return await cards.show(it, cards.note("That ticket is gone"))
        no = tk_cog.may_handle(it.user, t)
        if no:
            return await cards.show(it, cards.note("Not this time", no))
        have = db.kv_get(f"ticket_dev:{tid}")
        old = dv.get(have) if isinstance(have, int) and not isinstance(have, bool) else None
        if old is not None and old["status"] in dv.OPEN:
            return await cards.show(it, cards.note(f"It's there already, as {dv.code(old['id'])}", "The answer lands in this ticket."))
        said, shots = await self.ticket_story(t)
        chk = devgate.check(said)
        text = await self.auto_send(t, chk.kind if chk.ok else "question" if chk.kind in ("question", "idea") else "bug", said,
                                    shots, it.user)
        await cards.show(it, cards.note("Sent", text))

    async def auto_send(self, t, kind: str, said: str, shots: list, staff: discord.abc.User) -> str:
        """Write the dev item from the ticket and post it: title, area, device, steps, priority, player, pictures.
        Nobody types anything."""
        from . import tickets as tk
        tid = t["id"]
        prof = (tk.card_data(tid).get("profile") or {}).get("roblox") or {}
        player = f"{prof.get('name')} (`{prof['id']}`)" if prof.get("id") else ""
        d = devdraft.draft(said)
        files = await self.shot_files(shots)
        r, merged = await self.new_item(kind, d.title, d.body(said, player, len(files), ""), by=staff.id,
                                        ticket_id=tid, reporter=t["user_id"], area=d.area,
                                        device=d.device if d.device in dv.DEVICES else "",
                                        priority=d.priority if d.kind == kind and kind != "question" else None)
        db.kv_set(f"ticket_dev:{tid}", r["id"])
        await self.post_shots(r, files, tid, merged)
        code = dv.code(r["id"])
        tk_cog = self.bot.get_cog("Tickets")
        if tk_cog:
            await tk_cog.send_to_user(t, ui.card(
                "Passed to the developers",
                "Your question is with the developers now.\nTheir answer comes right here." if kind == "question" else
                "Your report is with the developers now.\nYou get a message here when there is news.", tone="brand"))
            same = f"\nThe developers had it already. Asked {r['reports']} times now." if merged else \
                f"\nMaybe it's the same as {d.likely[0]}." if d.likely else ""
            th = await tk_cog.fetch_thread(t["thread_id"])
            if th is not None:
                try:
                    await th.send(view=cards.note(
                        "The developers have it", f"**{code}**: {r['title']}{same}\nThe bot wrote the report and told the player.",
                        FixButton(r["id"])), allowed_mentions=discord.AllowedMentions.none())
                except discord.HTTPException as e:
                    log.warning("ticket %s dev note: %s", tid, e)
            await tk_cog.refresh(tid)
        pics = f" with {len(files)} picture{'s' if len(files) != 1 else ''}" if files else ""
        return (f"The developers had it already, as **{code}**. This one went there too." if merged else
                f"It's **{code}** now. The bot wrote the report{pics}.")

    async def post_shots(self, r, files: list, tid: int, merged: bool) -> None:
        """The ticket's pictures go under the dev card as real files (links to a ticket's files die after a day)."""
        if not r["thread_id"] or not (files or merged):
            return
        text = f"Somebody else has it too, in ticket {tid:04d}." if merged else f"From ticket {tid:04d}."
        try:
            th = self.bot.get_channel(r["thread_id"]) or await self.bot.fetch_channel(r["thread_id"])
            await th.send(text, files=files, allowed_mentions=discord.AllowedMentions.none())
        except discord.HTTPException as e:
            log.warning("dev item %s screenshots: %s", r["id"], e)

    async def send_back(self, iid: int, by: int | None) -> str:
        """**Not for us** on a dev card: the item leaves the board and the ticket goes back to Player Support."""
        from . import tickets as tk
        r = dv.get(iid)
        if r is None:
            return "That one is gone."
        if r["status"] not in dv.OPEN:
            return "That one is closed already."
        dv.send_back(iid, by)
        code = dv.code(iid)
        tk_cog = self.bot.get_cog("Tickets")
        for tid in dv.jl(r["tickets"]):
            db.run("DELETE FROM kv WHERE key=?", f"ticket_dev:{tid}")
            t = tk.ticket(tid)
            if t is None or tk_cog is None:
                continue
            if t["status"] != "closed":
                th = await tk_cog.fetch_thread(t["thread_id"])
                if th is not None:
                    try:
                        await th.send(view=cards.note("It came back from the developers",
                                                      "It's not a bug in the game. Please answer the player here."))
                    except discord.HTTPException as e:
                        log.warning("ticket %s dev back note: %s", tid, e)
            await tk_cog.refresh(tid)
        if r["by_id"] and not dv.jl(r["tickets"]):
            await self.dm(r["by_id"], view=cards.note("It came back from the developers",
                                                      f"**{r['title']}**\nThis is not something they can fix in the game."))
        if r["thread_id"]:
            try:
                th = self.bot.get_channel(r["thread_id"]) or await self.bot.fetch_channel(r["thread_id"])
                await th.delete()
            except discord.HTTPException as e:
                log.warning("dev item %s delete post: %s", iid, e)
        await self.changed(iid, card=False)
        return f"{code} is off the board. Player Support has it again."

    async def send_answer(self, iid: int, dev: discord.abc.User, text: str) -> int:
        from . import tickets as tk
        r = dv.get(iid)
        tk_cog = self.bot.get_cog("Tickets")
        sent = 0
        for tid in dv.jl(r["tickets"]):
            t = tk.ticket(tid)
            if t is None or tk_cog is None:
                continue
            e = ui.card(None, text[:4000], tone="good")
            e.set_author(name=f"{getattr(dev, 'display_name', 'Kian')} (developer)",
                         icon_url=dev.display_avatar.url if hasattr(dev, "display_avatar") else None)
            if t["status"] != "closed":
                ok = await tk_cog.send_to_user(t, e)
                th = await tk_cog.fetch_thread(t["thread_id"])
                if th:
                    note = ui.card("The developers answered", text[:4000], tone="good")
                    await th.send(embed=note)
            else:
                e.title = f"About ticket {tid:04d}"
                ok = await tk_cog.send_to_user(t, e)
            sent += 1 if ok else 0
        if r["by_id"] and r["by_id"] != dev.id and not dv.jl(r["tickets"]):   # somebody on staff asked
            await self.dm(r["by_id"], view=cards.note("The developers answered", f"**{r['title']}**\n{text[:3000]}"))
        return sent

    # ---------- game update ----------
    @commands.Cog.listener()
    async def on_raw_thread_delete(self, payload: discord.RawThreadDeleteEvent):
        await self.post_gone(payload.thread_id)

    async def post_gone(self, thread_id: int) -> bool:
        """Someone deleted an item's post by hand: the item closes, so the board stops showing it."""
        r = dv.by_thread(thread_id)
        if r is None or r["status"] not in dv.OPEN:
            return False
        dv.set_status(r["id"], "wontfix", None, "Post deleted from the dev board")
        await self.changed(r["id"], card=False)   # the post is gone, nothing to edit
        await self.post_board()
        return True

    async def sweep_deleted(self) -> int:
        """After a restart: posts deleted while the bot was offline."""
        n = 0
        for r in dv.open_items():
            if not r["thread_id"] or self.bot.get_channel(r["thread_id"]):
                continue
            try:
                await self.bot.fetch_channel(r["thread_id"])
            except discord.NotFound:
                n += await self.post_gone(r["thread_id"])
            except discord.HTTPException:
                pass
        return n

    @commands.Cog.listener()
    async def on_game_updated(self, old: str, new: str):
        shipped = dv.ship_ready()
        if not shipped:
            return
        told = set()
        for r in shipped:
            await self.refresh_item(r["id"])
            if r["kind"] not in ("bug", "purchase"):
                continue
            for uid in dv.jl(r["reporters"]):
                if uid in told:
                    continue
                told.add(uid)
                await self.dm(uid, embed=ui.card("Fixed in today's update",
                                                 f"You told us about **{r['title']}**. It's fixed now. Thanks!",
                                                 tone="good"))
        await self.tell_testers(shipped)
        n = db.kv_get("dev_changelog_n", 0) + 1
        db.kv_set("dev_changelog_n", n)
        body = dv.changelog(shipped)
        db.kv_set(f"dev_changelog:{n}", {"title": "Update notes", "body": body, "upd": new})   # Media starts with this
        card = self.bot.get_cog("NextUpdate")
        if card is not None:
            await card.update_out(shipped)
        desk = channel(self.hq(), "dev_desk") if self.hq() else None
        if desk:
            view = cards.CardView(cards.container(
                cards.title("The update is out", f"**{len(shipped)}** thing{'s' if len(shipped) != 1 else ''} went live. "
                            "Here is a text for #dev-logs:"),
                cards.text(body[:3500] or "-"), cards.row(ChangelogButton(n))))
            try:
                await desk.send(view=view, allowed_mentions=discord.AllowedMentions.none())
            except discord.HTTPException as e:
                log.warning("changelog card: %s", e)
        self.mark()

    async def tell_testers(self, shipped) -> int:
        """Whoever tested a fix, and the Senior who signed it, hear that it's in the game now. One message each."""
        mine: dict[int, list[str]] = {}
        for r in shipped:
            c = retest.latest(r["id"])
            if c is None or c["state"] != "pass":
                continue
            for uid in {c["by_id"], c["signed_by"]} - {None, 0, *dev_ids()}:
                s = crew.get(uid)
                if s is not None and s.status == "active":
                    mine.setdefault(uid, []).append(r["title"])
        for uid, titles in mine.items():
            more = f"\nAnd {len(titles) - 6} more." if len(titles) > 6 else ""
            await self.dm(uid, view=cards.note(
                "Your work is in the game now", "The new update is out. You helped with:\n" + "\n".join(f"- {t}" for t in titles[:6]) + more))
        return len(mine)

    # ---------- the live board ----------
    def board_view(self) -> cards.CardView:
        items = dv.open_items()      # ordered by priority, then oldest: each item is listed once
        cols = {dv.STATUSES[s]: [opsart.DevCard(dv.code(r["id"]), r["title"], r["priority"])
                                 for r in items if r["status"] == s] for s in dv.OPEN}
        art = cards.art("board_dev", opsart.dev_board(cols))
        bugs = dv.queue()            # the order to fix them in
        ready = sum(1 for r in items if r["status"] == "ready")
        lines = [f"**{len(bugs)}** bug{'s' if len(bugs) != 1 else ''} to fix." if bugs else "No bug to fix."]
        if ready:
            ok, _ = retest.ready_split()
            lines.append(f"**{ready}** ready for the next update. QA signed **{ok}** of them.")
        other = [r for r in items if r["kind"] not in dv.FIXABLE and r["status"] != "ready"]
        if other:
            lines.append("**1** idea, question or note." if len(other) == 1 else f"**{len(other)}** ideas, questions and notes.")

        g = self.hq()

        def line(r):                 # the title is the link: a #post link would say the whole title a second time
            name = r["title"][:70].replace("[", "(").replace("]", ")")
            if g and r["thread_id"]:
                name = f"[{name}](https://discord.com/channels/{g.id}/{r['thread_id']})"
            return f"- {name}" + (f", {self.short_name(r['owner'])} has it" if r["owner"] else "")
        return cards.CardView(cards.container(
            cards.text("\n".join(lines)),
            cards.section("Next", "\n".join(line(r) for r in bugs[:3])) if bugs else None,
            cards.row(BoardButton("next"), BoardButton("fixed"), BoardButton("list"), BoardButton("add")),
            cards.small("New bugs come by themselves, from QA and from tickets."), banner_name=art))

    def short_name(self, uid: int) -> str:
        u = self.bot.get_user(uid)
        return u.display_name if u else str(uid)

    def mine_card(self, uid: int) -> cards.CardView:
        rows = [r for r in dv.open_items() if r["owner"] == uid]
        body = "\n".join(f"- {r['title'][:70]}, {dv.STATUSES[r['status']]}"
                         + (f" <#{r['thread_id']}>" if r["thread_id"] else "") for r in rows[:20])
        return cards.note("Yours", body or "Nothing yet. Press **Next bug**.")

    async def post_board(self) -> None:
        g = self.hq()
        desk = channel(g, "dev_desk") if g else None
        if desk:
            view = self.board_view()
            await cards.post_card("dev_desk_board", desk, view, banners=("board_dev",))
        self.dirty = False

    @tasks.loop(minutes=2)
    @guarded
    async def loop(self):
        if self.dirty:
            await self.post_board()

    @loop.before_loop
    async def _ready(self):
        await self.bot.wait_until_ready()
        try:
            await self.ensure_tags()
            await self.sweep_deleted()
            if db.kv_get("dev_card_look") != CARD_LOOK:
                self.redraw = asyncio.create_task(self.redraw_all())
        except Exception as e:  # noqa: BLE001  (never stop the board over this)
            log.warning("dev sweep: %s", e)

    # ---------- commands ----------
    dev = app_commands.Group(name="dev", description="The developers' list (Kian and Dalz)",
                             default_permissions=discord.Permissions(administrator=True))

    @dev.command(name="add", description="Add something to the developers' list")
    @app_commands.choices(kind=[app_commands.Choice(name=v, value=k) for k, v in dv.KINDS.items()])
    async def dev_add(self, interaction: discord.Interaction, title: str, note: str | None = None,
                      kind: app_commands.Choice[str] | None = None):
        if not is_dev(interaction.user.id):
            return await cards.show(interaction, only_devs())
        await cards.wait(interaction)
        r, merged = await self.new_item(kind.value if kind else "note", title, note or "", by=interaction.user.id)
        await cards.show(interaction, cards.note("Saved", self.added_text(r, merged)))

    @dev.command(name="mine", description="What you are working on")
    async def dev_mine(self, interaction: discord.Interaction):
        await cards.show(interaction, self.mine_card(interaction.user.id) if is_dev(interaction.user.id) else only_devs())


async def setup(bot):
    gid = hqmod.conf().get("guild_id")
    guilds = [discord.Object(bot.guild_id)] + ([discord.Object(int(gid))] if gid else [])
    await bot.add_cog(DevDesk(bot), guilds=guilds)
