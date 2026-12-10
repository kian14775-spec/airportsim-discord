"""The Dev Desk (Staff HQ, DEVELOPERS category): Kian + Dalz's one list of game work.

- dev-board (forum): one post per item with its card + buttons (I'll take it, Planned, Doing, Ready,
  Won't fix, Answer). Exploits never go in the forum: a private thread in #dev-desk (devs only).
- #dev-desk: one live board card (P1s, Ready for the update, on Kian / on Dalz, nobody's yet,
  questions waiting, oldest) with Add item + My items.
- Items arrive by themselves: Send to devs on a ticket (one press: asbot/devgate.py checks it is a game bug, the
  bot writes the whole report and copies the ticket's screenshots), a "game change" Raise it, /dev add (devs).
  A dev presses Not for devs to send a wrong item back to the staff.
  The same request twice = one item with a counter (asbot/devboard.py).
- P1 = instant DM to both devs. Everything else = one line in each dev's Your day DM (cogs/hq.py).
- An answer to a Question goes back to the member's ticket (or a DM if the ticket closed).
- Game update (news.py dispatches game_updated): Ready -> Shipped, reporters get one "fixed" DM,
  a changelog draft for #dev-logs is posted on the desk (Edit and post opens the composer).
- Public bug items feed the Known issues line on the #support card (news.py).
"""
from __future__ import annotations

import logging

import discord
from discord import app_commands
from discord.ext import commands, tasks

from .. import cards, db, devboard as dv, devdraft, devgate, hqguide, opsart, ui
from ..core import channel, guarded
from . import hq as hqmod

log = logging.getLogger("asbot")
ACTS = {"take": ("I'll take it", discord.ButtonStyle.primary), "planned": ("Planned", discord.ButtonStyle.secondary),
        "doing": ("Doing", discord.ButtonStyle.secondary), "ready": ("Ready for update", discord.ButtonStyle.success),
        "wontfix": ("Won't fix", discord.ButtonStyle.danger), "answer": ("Answer", discord.ButtonStyle.success),
        "reopen": ("Reopen", discord.ButtonStyle.secondary), "back": ("Not for devs", discord.ButtonStyle.secondary)}
SHOTS_MAX = 6                   # pictures / clips copied from a ticket onto its dev item
SHOT_BYTES = 8_000_000          # one file
SHOTS_TOTAL = 24_000_000        # all of them in one message
GATE_TODO = {
    "question": "1. Answer the member yourself in this ticket.{hc}\n2. Not sure of the answer? Ask your Supervisor "
                "or Head.",
    "idea": "1. Tell the member to post it in **#ideas**. Players vote there and the developers read it.\n"
            "2. Then close the ticket.",
    "empty": "1. Ask the member what goes wrong, and what they did just before.\n2. Then press **Send to devs** again.",
}


def dev_ids() -> list[int]:
    """Kian + Dalz (hq.devs in config). Founders who don't work on the game are not on the Dev Desk."""
    return hqmod.devs() or hqmod.director()


def is_dev(uid: int) -> bool:
    return uid in dev_ids()


def dev_name(uid: int | None) -> str:
    if not uid:
        return "nobody yet"
    return f"<@{uid}>"


def item_view(r) -> cards.CardView:
    p, st = r["priority"], r["status"]
    head = cards.title(f"{dv.DOT[p]} {dv.code(r['id'])} · {r['title']}",
                       f"Type: **{dv.KINDS[r['kind']]}**\nPriority: **P{p}**\nStatus: **{dv.STATUSES[st]}**\n"
                       f"Owner: {dev_name(r['owner'])}")
    reps = r["reports"]
    facts = [f"Asked **{reps}** times." if reps > 1 else "Asked once."]
    ticks = dv.jl(r["tickets"])
    if ticks:
        facts.append(("From ticket " if len(ticks) == 1 else "From tickets ")
                     + ", ".join(f"{t:04d}" for t in ticks[:8]) + ".")
    if r["by_id"]:
        facts.append(f"Sent by <@{r['by_id']}>.")
    links = dv.jl(r["links"])
    parts = [head, cards.divider()]
    if r["body"]:
        parts.append(cards.section("Details", r["body"][:1800]))
    if links:
        parts.append(cards.section("Links", "\n".join(links[:5])))
    if r["answer"]:
        parts.append(cards.section("Answer", r["answer"][:1000]))
    if r["reason"] and st == "wontfix":
        parts.append(cards.section("Won't fix because", r["reason"][:500]))
    parts.append(cards.small("\n-# ".join(facts)))
    parts.append(cards.divider())
    if st in dv.OPEN:
        first = [ItemButton(a, r["id"]) for a in ("take", "planned", "doing", "ready") if a != st]
        if r["owner"]:
            first = [b for b in first if b.act != "take"]
        second = [ItemButton("wontfix", r["id"]), ItemButton("back", r["id"])]
        if r["kind"] == "question":
            second.insert(0, ItemButton("answer", r["id"]))
        parts += [cards.row(*first), cards.row(*second), cards.row(PrioritySelect(r["id"]))]
    else:
        parts.append(cards.row(ItemButton("reopen", r["id"])))
    return cards.CardView(cards.container(*parts, accent=ui.NEUTRAL))


class ItemButton(discord.ui.DynamicItem[discord.ui.Button],
                 template=r"asbot:dv:(?P<act>take|planned|doing|ready|wontfix|answer|reopen|back):(?P<id>\d+)"):
    def __init__(self, act: str, iid: int):
        label, style = ACTS[act]
        super().__init__(discord.ui.Button(label=label, style=style, custom_id=f"asbot:dv:{act}:{iid}"))
        self.act, self.iid = act, iid

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["act"], int(match["id"]))

    async def callback(self, interaction: discord.Interaction):
        cog: DevDesk = interaction.client.get_cog("DevDesk")
        if not is_dev(interaction.user.id):
            return await interaction.response.send_message("Only Kian and Dalz can change dev items.", ephemeral=True)
        r = dv.get(self.iid)
        if r is None:
            return await interaction.response.send_message("That item is gone.", ephemeral=True)
        if self.act == "answer":
            return await interaction.response.send_modal(AnswerModal(cog, self.iid))
        if self.act == "wontfix":
            return await interaction.response.send_modal(WontFixModal(cog, self.iid))
        if self.act == "back":      # not a game bug, not a dev question: off the board, back to the staff
            await interaction.response.defer(ephemeral=True, thinking=True)
            text = await cog.send_back(self.iid, interaction.user.id)
            try:                    # the post is deleted with the item, so this answer may have nowhere to land
                await interaction.followup.send(text, ephemeral=True)
            except discord.HTTPException:
                pass
            return
        await interaction.response.defer()
        uid = interaction.user.id
        if self.act == "take":
            if r["owner"] and r["owner"] != uid:
                return await interaction.followup.send(f"<@{r['owner']}> already has it.", ephemeral=True)
            dv.take(self.iid, uid)
        elif self.act == "reopen":
            dv.set_status(self.iid, "new", uid)
        else:
            if self.act in ("doing",) and not r["owner"]:
                dv.take(self.iid, uid)
            dv.set_status(self.iid, self.act, uid)
        await cog.changed(self.iid)


class PrioritySelect(discord.ui.DynamicItem[discord.ui.Select], template=r"asbot:dvp:(?P<id>\d+)"):
    def __init__(self, iid: int):
        super().__init__(discord.ui.Select(
            custom_id=f"asbot:dvp:{iid}", placeholder="Priority",
            options=[discord.SelectOption(label=f"P{p} · {w}", value=str(p)) for p, w in
                     ((1, "now: exploit, data loss, game-breaking"), (2, "next update"), (3, "soon"),
                      (4, "some day"))]))
        self.iid = iid

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["id"]))

    async def callback(self, interaction: discord.Interaction):
        if not is_dev(interaction.user.id):
            return await interaction.response.send_message("Only Kian and Dalz can change dev items.", ephemeral=True)
        await interaction.response.defer()
        dv.set_priority(self.iid, int(self.item.values[0]), interaction.user.id)
        await interaction.client.get_cog("DevDesk").changed(self.iid)


class AnswerModal(discord.ui.Modal, title="Answer"):
    text = discord.ui.TextInput(label="Your answer (goes to the member as written)", style=discord.TextStyle.paragraph,
                                max_length=1500)

    def __init__(self, cog: "DevDesk", iid: int):
        super().__init__()
        self.cog, self.iid = cog, iid

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)
        dv.answer(self.iid, str(self.text), interaction.user.id)
        sent = await self.cog.send_answer(self.iid, interaction.user, str(self.text))
        await self.cog.changed(self.iid)
        await interaction.followup.send(f"Answered. Reached {sent} ticket(s)." if sent else
                                        "Answered and saved on the item.", ephemeral=True)


class WontFixModal(discord.ui.Modal, title="Won't fix"):
    why = discord.ui.TextInput(label="Why (one line, kept on the item)", max_length=300)

    def __init__(self, cog: "DevDesk", iid: int):
        super().__init__()
        self.cog, self.iid = cog, iid

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer()
        dv.set_status(self.iid, "wontfix", interaction.user.id, str(self.why))
        await self.cog.changed(self.iid)


class AddModal(discord.ui.Modal, title="New dev item"):
    def __init__(self, cog: "DevDesk"):
        super().__init__()
        self.cog = cog
        self.kind = discord.ui.Select(options=[discord.SelectOption(label=v, value=k, default=k == "note")
                                               for k, v in dv.KINDS.items()])
        self.add_item(discord.ui.Label(text="Type", component=self.kind))
        self.what = discord.ui.TextInput(label="Title (one line)", max_length=120)
        self.note = discord.ui.TextInput(label="Note (optional)", style=discord.TextStyle.paragraph, required=False,
                                         max_length=1500)
        self.add_item(self.what)
        self.add_item(self.note)

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)
        r, merged = await self.cog.new_item((self.kind.values or ["note"])[0], str(self.what), str(self.note),
                                            by=interaction.user.id)
        await interaction.followup.send(self.cog.added_text(r, merged), ephemeral=True)


def gate_view(tid: int, chk: devgate.Check) -> cards.CardView:
    """What staff see when the bot does not send a ticket to the developers by itself: why, and what to do."""
    title = devgate.answer_title(chk.answer)
    hc = f"\n   The Help Center has an answer that fits: **{title}**." if title else ""
    todo = GATE_TODO.get(chk.kind, GATE_TODO["question"]).format(hc=hc)
    return cards.CardView(cards.container(
        cards.title("Not sent to the developers", chk.why),
        cards.section("The developers only get", "- game bugs\n- purchases that went wrong\n- exploits"),
        cards.section("What to do", todo),
        cards.divider(),
        cards.row(GateButton("bug", tid), GateButton("ask", tid)),
        cards.small("Sure the developers must see it? One press sends it. The bot writes the report.")))


class GateButton(discord.ui.DynamicItem[discord.ui.Button], template=r"asbot:dvg:(?P<act>bug|ask):(?P<tid>\d+)"):
    """On the "Not sent" card: staff know better than the bot's word rules, so one press still sends it."""
    LABEL = {"bug": "It is a game bug", "ask": "Only a developer knows this"}

    def __init__(self, act: str, tid: int):
        super().__init__(discord.ui.Button(label=self.LABEL[act], style=discord.ButtonStyle.secondary,
                                           custom_id=f"asbot:dvg:{act}:{tid}"))
        self.act, self.tid = act, tid

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["act"], int(match["tid"]))

    async def callback(self, interaction: discord.Interaction):
        cog: DevDesk = interaction.client.get_cog("DevDesk")
        await cog.send_from_ticket(interaction, self.tid, force="bug" if self.act == "bug" else "question")


class FixButton(discord.ui.DynamicItem[discord.ui.Button], template=r"asbot:dvf:(?P<id>\d+)"):
    """Under "Sent to the developers" in the ticket: the bot wrote the report, staff may correct it."""

    def __init__(self, iid: int):
        super().__init__(discord.ui.Button(label="Fix the report", style=discord.ButtonStyle.secondary,
                                           custom_id=f"asbot:dvf:{iid}"))
        self.iid = iid

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["id"]))

    async def callback(self, interaction: discord.Interaction):
        cog: DevDesk = interaction.client.get_cog("DevDesk")
        r = dv.get(self.iid)
        if r is None or r["status"] not in dv.OPEN:
            return await interaction.response.send_message("That item is closed. Nothing to fix.", ephemeral=True)
        no = cog.may_touch(interaction.user, r)
        if no:
            return await interaction.response.send_message(no, ephemeral=True)
        await interaction.response.send_modal(FixModal(cog, r))


class FixModal(discord.ui.Modal, title="Fix the report"):
    """The bot's report, open for a correction. Nothing has to be typed: it is already filled in."""

    def __init__(self, cog: "DevDesk", r):
        super().__init__()
        self.cog, self.iid = cog, r["id"]
        self.what = discord.ui.TextInput(label="Title for the developers (one line)", max_length=120,
                                         default=r["title"][:120])
        self.body = discord.ui.TextInput(label="Report (change only what is wrong)", max_length=3000,
                                         style=discord.TextStyle.paragraph, default=(r["body"] or "")[:3000])
        self.add_item(self.what)
        self.add_item(self.body)

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)
        dv.edit(self.iid, str(self.what), str(self.body), interaction.user.id)
        await self.cog.changed(self.iid)
        await interaction.followup.send(f"Saved. {dv.code(self.iid)} shows your version now.", ephemeral=True)


class BoardButton(discord.ui.DynamicItem[discord.ui.Button], template=r"asbot:dvb:(?P<act>add|mine)"):
    def __init__(self, act: str):
        super().__init__(discord.ui.Button(label="Add item" if act == "add" else "My items",
                                           style=discord.ButtonStyle.primary if act == "add"
                                           else discord.ButtonStyle.secondary, custom_id=f"asbot:dvb:{act}"))
        self.act = act

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["act"])

    async def callback(self, interaction: discord.Interaction):
        cog: DevDesk = interaction.client.get_cog("DevDesk")
        if not is_dev(interaction.user.id):
            return await interaction.response.send_message("Kian and Dalz only.", ephemeral=True)
        if self.act == "add":
            return await interaction.response.send_modal(AddModal(cog))
        await interaction.response.send_message(embed=cog.mine_card(interaction.user.id), ephemeral=True)


class ChangelogButton(discord.ui.DynamicItem[discord.ui.Button], template=r"asbot:dvc:(?P<n>\d+)"):
    def __init__(self, n: int):
        super().__init__(discord.ui.Button(label="Edit and post in #dev-logs", style=discord.ButtonStyle.primary,
                                           custom_id=f"asbot:dvc:{n}"))
        self.n = n

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["n"]))

    async def callback(self, interaction: discord.Interaction):
        if not is_dev(interaction.user.id):
            return await interaction.response.send_message("Kian and Dalz only.", ephemeral=True)
        from .news import AnnounceModal
        main = interaction.client.get_guild(interaction.client.guild_id)
        target = channel(main, "devlogs") if main else None
        if target is None:
            return await interaction.response.send_message("#dev-logs isn't set up.", ephemeral=True)
        draft = db.kv_get(f"dev_changelog:{self.n}", {})
        await interaction.response.send_modal(AnnounceModal(target, None, title=draft.get("title", "Update notes"),
                                                            body=draft.get("body", "")))


class DevDesk(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        dv.tables()
        bot.add_dynamic_items(ItemButton, PrioritySelect, BoardButton, ChangelogButton, GateButton, FixButton)
        self.dirty = True
        self.loop.start()

    def cog_unload(self):
        self.loop.cancel()

    def mark(self) -> None:
        """An item changed: redraw the #dev-desk board in ~1.5 s (the 2-min loop is only the backup)."""
        self.dirty = True
        cards.soon("dev_desk_board", self.post_board)

    def hq(self) -> discord.Guild | None:
        gid = hqmod.conf().get("guild_id")
        return self.bot.get_guild(int(gid)) if gid else None

    async def dm(self, uid: int, **kw) -> discord.Message | None:
        try:
            user = self.bot.get_user(uid) or await self.bot.fetch_user(uid)
            return await user.send(**kw)
        except discord.HTTPException:
            return None

    # ---------- items ----------
    def added_text(self, r, merged: bool) -> str:
        where = f" <#{r['thread_id']}>" if r["thread_id"] else ""
        if merged:
            return f"Same as {dv.code(r['id'])}{where}, added to it (asked {r['reports']}x now)."
        return f"Added {dv.code(r['id'])}{where}."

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
        link = f"https://discord.com/channels/{self.hq().id}/{r['thread_id']}" if self.hq() and r["thread_id"] else ""
        for uid in dev_ids():
            await self.dm(uid, embed=ui.card(f"P1 · {dv.code(r['id'])} · {r['title']}",
                                             (r["body"][:1200] or "") + (f"\n\n{link}" if link else ""), tone="bad"))

    def tags_for(self, forum: discord.ForumChannel, r) -> list[discord.ForumTag]:
        want = {dv.TAG_OF_KIND[r["kind"]], dv.TAG_OF_STATUS[r["status"]]}
        if r["priority"] == 1:
            want.add("P1")
        return [t for t in forum.available_tags if t.name in want][:5]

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
            if isinstance(th.parent, discord.ForumChannel):
                tags = self.tags_for(th.parent, r)
                if {t.id for t in tags} != {t.id for t in th.applied_tags}:
                    await th.edit(applied_tags=tags)
        except discord.HTTPException as e:
            log.warning("dev item %s refresh: %s", iid, e)

    async def changed(self, iid: int, card: bool = True) -> None:
        if card:
            await self.refresh_item(iid)
        self.mark()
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
        return "Only staff on that ticket can change this."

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

    async def send_from_ticket(self, it: discord.Interaction, tid: int, force: str | None = None) -> None:
        """The **Send to devs** press on a ticket (and the two buttons on the "Not sent" card, with `force`)."""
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
        have = db.kv_get(f"ticket_dev:{tid}")
        old = dv.get(have) if isinstance(have, int) and not isinstance(have, bool) else None
        if old is not None and old["status"] in dv.OPEN:
            return await it.followup.send(f"This ticket is already with the developers as **{dv.code(old['id'])}**. "
                                          "Their answer lands here.", ephemeral=True)
        said, shots = await self.ticket_story(t)
        chk = devgate.check(said)
        if not chk.ok and force is None:
            return await it.followup.send(view=gate_view(tid, chk), ephemeral=True)
        text = await self.auto_send(t, force or chk.kind, said, shots, it.user, forced=not chk.ok)
        await it.followup.send(text, ephemeral=True)

    async def auto_send(self, t, kind: str, said: str, shots: list, staff: discord.abc.User,
                        forced: bool = False) -> str:
        """Write the dev item from the ticket and post it: title, area, device, steps, priority, player, pictures.
        Nobody types anything."""
        from . import tickets as tk
        tid = t["id"]
        prof = (tk.card_data(tid).get("profile") or {}).get("roblox") or {}
        player = f"{prof.get('name')} (`{prof['id']}`)" if prof.get("id") else ""
        d = devdraft.draft(said)
        files = await self.shot_files(shots)
        note = (f"**Bot check:** it did not look like a game bug. <@{staff.id}> sent it anyway." if forced else "")
        r, merged = await self.new_item(kind, d.title, d.body(said, player, len(files), note), by=staff.id,
                                        ticket_id=tid, reporter=t["user_id"],
                                        priority=d.priority if d.kind == kind and kind != "question" else None)
        db.kv_set(f"ticket_dev:{tid}", r["id"])
        await self.post_shots(r, files, tid, merged, staff)
        code = dv.code(r["id"])
        tk_cog = self.bot.get_cog("Tickets")
        if tk_cog:
            await tk_cog.send_to_user(t, ui.card(
                "Passed to the developers",
                "Your question is with the developers now.\nTheir answer comes right here." if kind == "question" else
                "Your report is with the developers now.\nYou get a message here when there is news.", tone="brand"))
            lines = [f"Sent by {staff.mention}."]
            if merged:
                lines.append(f"The developers already had this one. Yours was added to it (asked **{r['reports']}** "
                             "times now).")
            lines += [f"**Title:** {r['title']}", f"**Type:** {dv.KINDS[r['kind']]}", f"**Area:** {d.area}",
                      f"**Priority:** P{r['priority']}",
                      f"**Screenshots:** **{len(files)}** attached" if files else "**Screenshots:** none in this ticket",
                      "", "The bot wrote the report from this ticket. The member was told.",
                      "Something wrong in it? Press **Fix the report**."]
            view = discord.ui.View(timeout=None)
            view.add_item(FixButton(r["id"]))
            th = await tk_cog.fetch_thread(t["thread_id"])
            if th is not None:
                try:
                    await th.send(embed=ui.card(f"Sent to the developers: {code}", "\n".join(lines), tone="brand"),
                                  view=view, allowed_mentions=discord.AllowedMentions.none())
                except discord.HTTPException as e:
                    log.warning("ticket %s dev note: %s", tid, e)
            await tk_cog.refresh(tid)
        return (f"Added to **{code}** (the developers already had it)." if merged else f"Sent as **{code}**.") + \
            " The bot wrote the report" + (f" and attached **{len(files)}** screenshot"
                                           f"{'s' if len(files) != 1 else ''}." if files else ".")

    async def post_shots(self, r, files: list, tid: int, merged: bool, staff: discord.abc.User) -> None:
        """The ticket's pictures go under the dev card as real files (links to a ticket's files die after a day)."""
        if not r["thread_id"] or not (files or merged):
            return
        text = (f"Also reported in ticket {tid:04d} (sent by <@{staff.id}>)." if merged else
                f"Screenshots from ticket {tid:04d}.")
        try:
            th = self.bot.get_channel(r["thread_id"]) or await self.bot.fetch_channel(r["thread_id"])
            await th.send(text, files=files, allowed_mentions=discord.AllowedMentions.none())
        except discord.HTTPException as e:
            log.warning("dev item %s screenshots: %s", r["id"], e)

    async def send_back(self, iid: int, by: int | None) -> str:
        """**Not for devs** on a dev card: the item leaves the board and the ticket goes back to the staff."""
        from . import tickets as tk
        r = dv.get(iid)
        if r is None:
            return "That item is gone."
        if r["status"] not in dv.OPEN:
            return "That item is already closed."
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
                        await th.send(embed=ui.card(
                            f"{code} came back from the developers",
                            "It is not a game bug, so the developers did not take it.\n"
                            "Please answer the member yourself in this ticket.", tone="wait"))
                    except discord.HTTPException as e:
                        log.warning("ticket %s dev back note: %s", tid, e)
            await tk_cog.refresh(tid)
        if r["by_id"] and not dv.jl(r["tickets"]):
            await self.dm(r["by_id"], embed=ui.card(f"{code} came back from the developers",
                                                    f"**{r['title']}**\nIt is not a job for the developers.",
                                                    tone="wait"))
        if r["thread_id"]:
            try:
                th = self.bot.get_channel(r["thread_id"]) or await self.bot.fetch_channel(r["thread_id"])
                await th.delete()
            except discord.HTTPException as e:
                log.warning("dev item %s delete post: %s", iid, e)
        await self.changed(iid, card=False)
        return f"{code} is off the dev board. Support got it back."

    # ---------- Raise it ----------
    async def from_raise(self, user: discord.abc.User, text: str, link: str | None) -> str:
        title = text.strip().split("\n", 1)[0][:120]
        r, merged = await self.new_item("question", title, text, by=user.id, link=link)
        return ((f"That's already on the Dev Desk as {dv.code(r['id'])}, added yours to it." if merged else
                 f"On the Dev Desk as {dv.code(r['id'])}.") + " Kian and Dalz see it in their daily list. "
                "The answer comes to you by DM.")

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
            e.set_author(name=f"{getattr(dev, 'display_name', 'Developer')} · Developer",
                         icon_url=dev.display_avatar.url if hasattr(dev, "display_avatar") else None)
            if t["status"] != "closed":
                ok = await tk_cog.send_to_user(t, e)
                th = await tk_cog.fetch_thread(t["thread_id"])
                if th:
                    note = ui.card(f"Developer answer · {dv.code(iid)}", text[:4000], tone="good")
                    await th.send(embed=note)
            else:
                e.title = f"About ticket {tid:04d}"
                ok = await tk_cog.send_to_user(t, e)
            sent += 1 if ok else 0
        if r["by_id"] and r["by_id"] != dev.id and not dv.jl(r["tickets"]):   # a staff member's raise
            await self.dm(r["by_id"], embed=ui.card(f"Answer · {dv.code(iid)} · {r['title']}", text[:4000],
                                                    tone="good"))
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
        n = db.kv_get("dev_changelog_n", 0) + 1
        db.kv_set("dev_changelog_n", n)
        body = dv.changelog(shipped)
        db.kv_set(f"dev_changelog:{n}", {"title": "Update notes", "body": body})
        desk = channel(self.hq(), "dev_desk") if self.hq() else None
        if desk:
            view = cards.CardView(cards.container(
                cards.title(f"Update shipped · {len(shipped)} item{'s' if len(shipped) != 1 else ''}",
                            "Changelog draft from the shipped items. Edit it, then post."),
                cards.text(body[:3500] or "-"),
                cards.row(ChangelogButton(n)), accent=ui.NEUTRAL))
            try:
                await desk.send(view=view, allowed_mentions=discord.AllowedMentions.none())
            except discord.HTTPException as e:
                log.warning("changelog card: %s", e)
        self.mark()

    # ---------- the live board ----------
    def board_view(self) -> cards.CardView:
        b = dv.board(dev_ids())

        items = dv.open_items()      # ordered by priority, then oldest: each item is listed once
        cols = {dv.STATUSES[s]: [opsart.DevCard(dv.code(r["id"]), r["title"], r["priority"])
                                 for r in items if r["status"] == s] for s in dv.OPEN}
        art = cards.art("board_dev", opsart.dev_board(cols))

        def line(r):
            th = f" <#{r['thread_id']}>" if r["thread_id"] else ""
            who = f" · {self.short_name(r['owner'])}" if r["owner"] else " · nobody yet"
            return f"{dv.DOT[r['priority']]} **{dv.code(r['id'])}** {r['title'][:60]}{who}{th}"

        g = self.hq()
        parts = []
        if items:
            shown = items[:12]
            parts.append(cards.section("Open items", "\n".join(line(r) for r in shown)
                                       + (f"\n-# + {len(items) - 12} more in the dev board" if len(items) > 12 else "")))
            if b["oldest"] and b["age_days"] >= 1:
                parts.append(cards.small(f"Oldest open: {dv.code(b['oldest']['id'])}, {b['age_days']:.0f} days"))
        else:
            parts.append(cards.text("Nothing open. Items arrive by themselves from tickets and Raise it, or press "
                                    "**Add item** (also `/dev add`)."))
        from .desk import HelpButton
        parts += [cards.row(BoardButton("add"), BoardButton("mine"), HelpButton("devdesk")), cards.divider(),
                  *hqguide.guide_section("dev_desk", g.id if g else None)]
        parts.append(cards.small(f"Live · last change <t:{int(db.now())}:R>"))
        return cards.CardView(cards.container(*parts, banner_name=art))

    def short_name(self, uid: int) -> str:
        u = self.bot.get_user(uid)
        return u.display_name if u else str(uid)

    def mine_card(self, uid: int) -> discord.Embed:
        rows = [r for r in dv.open_items() if r["owner"] == uid]
        body = "\n".join(f"{dv.DOT[r['priority']]} {dv.code(r['id'])} · {dv.STATUSES[r['status']]} · {r['title'][:70]}"
                         + (f" <#{r['thread_id']}>" if r["thread_id"] else "") for r in rows[:20])
        return ui.card(f"Your dev items ({len(rows)})", body or "Nothing on you. Press I'll take it on an item.",
                       tone="brand")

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
            await self.sweep_deleted()
        except Exception as e:  # noqa: BLE001  (never stop the board over this)
            log.warning("dev sweep: %s", e)

    # ---------- commands ----------
    dev = app_commands.Group(name="dev", description="Dev Desk (Kian + Dalz)",
                             default_permissions=discord.Permissions(administrator=True))

    @dev.command(name="add", description="Add something to the Dev Desk (so it doesn't get forgotten)")
    @app_commands.choices(kind=[app_commands.Choice(name=v, value=k) for k, v in dv.KINDS.items()])
    async def dev_add(self, interaction: discord.Interaction, title: str, note: str | None = None,
                      kind: app_commands.Choice[str] | None = None):
        if not is_dev(interaction.user.id):
            return await interaction.response.send_message("Kian and Dalz only.", ephemeral=True)
        await interaction.response.defer(ephemeral=True, thinking=True)
        r, merged = await self.new_item(kind.value if kind else "note", title, note or "", by=interaction.user.id)
        await interaction.followup.send(self.added_text(r, merged), ephemeral=True)

    @dev.command(name="mine", description="Your open Dev Desk items")
    async def dev_mine(self, interaction: discord.Interaction):
        if not is_dev(interaction.user.id):
            return await interaction.response.send_message("Kian and Dalz only.", ephemeral=True)
        await interaction.response.send_message(embed=self.mine_card(interaction.user.id), ephemeral=True)


async def setup(bot):
    gid = hqmod.conf().get("guild_id")
    guilds = [discord.Object(bot.guild_id)] + ([discord.Object(int(gid))] if gid else [])
    await bot.add_cog(DevDesk(bot), guilds=guilds)
