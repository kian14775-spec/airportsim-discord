"""Ask for help and Emergency: the cards and the DMs (the rules: asbot/asks.py). Both open from My Desk."""
from __future__ import annotations

import logging

import discord
from discord.ext import commands, tasks

from .. import asks, cards, db, names
from ..core import channel as channel_by_key, guarded
from . import hq as hqmod

log = logging.getLogger(__name__)


def quote(text: str, n: int = 1200) -> str:
    text = (text or "").strip()[:n]
    return "\n".join("> " + line for line in text.splitlines() if line.strip())


class AskButton(discord.ui.DynamicItem[discord.ui.Button], template=r"asbot:ask:(?P<act>[a-z]+):(?P<arg>\d+)"):
    WORDS = {"to": "Ask", "answer": "Answer", "more": "Yes, send it", "wait": "No, I'll wait", "have": "I have it"}

    def __init__(self, act: str, arg: int, label: str | None = None):
        style = (discord.ButtonStyle.danger if act == "have" else discord.ButtonStyle.primary if act in ("answer", "more")
                 else discord.ButtonStyle.secondary)
        super().__init__(discord.ui.Button(label=label or self.WORDS.get(act, "Open"), style=style,
                                           custom_id=f"asbot:ask:{act}:{arg}"))
        self.act, self.arg = act, arg

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["act"], int(match["arg"]), label=item.label)

    async def callback(self, interaction: discord.Interaction):
        cog: Asks = interaction.client.get_cog("Asks")
        await cog.press(interaction, self.act, self.arg)


class AskModal(discord.ui.Modal):
    def __init__(self, cog: "Asks", to: int):
        super().__init__(title=f"Ask {names.plain(to)}"[:45], timeout=1800)
        self.cog, self.to = cog, to
        self.what = discord.ui.TextInput(style=discord.TextStyle.paragraph, min_length=5, max_length=1200,
                                         placeholder="Like: a player wants a refund for a pass. What do I say?")
        self.link = discord.ui.TextInput(required=False, max_length=300, placeholder="https://")
        self.add_item(discord.ui.Label(text="What do you want to know?", component=self.what))
        self.add_item(discord.ui.Label(text="A link, if it is about a message or a ticket", component=self.link))

    async def on_submit(self, interaction: discord.Interaction):
        await self.cog.send(interaction, self.to, str(self.what), str(self.link))


class AnswerModal(discord.ui.Modal, title="Your answer"):
    def __init__(self, cog: "Asks", aid: int):
        super().__init__(timeout=1800)
        self.cog, self.aid = cog, aid
        self.text = discord.ui.TextInput(style=discord.TextStyle.paragraph, min_length=1, max_length=1500)
        self.add_item(discord.ui.Label(text="They get it as a DM", component=self.text))

    async def on_submit(self, interaction: discord.Interaction):
        await self.cog.answer(interaction, self.aid, str(self.text))


class SosModal(discord.ui.Modal, title="Emergency"):
    def __init__(self, cog: "Asks"):
        super().__init__(timeout=1800)
        self.cog = cog
        self.what = discord.ui.TextInput(max_length=200, min_length=3, placeholder="Like: someone says they will hurt themselves")
        self.link = discord.ui.TextInput(required=False, max_length=300, placeholder="https://")
        self.add_item(discord.ui.Label(text="What is happening? One line.", component=self.what,
                                       description="It rings Kian, Dalz and every Head at once."))
        self.add_item(discord.ui.Label(text="A link, if you have one", component=self.link,
                                       description="Right-click the message or ticket, then Copy Link."))

    async def on_submit(self, interaction: discord.Interaction):
        await self.cog.sos(interaction, str(self.what), str(self.link))


class Asks(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        asks.tables()
        bot.add_dynamic_items(AskButton)
        self.loop.start()

    def cog_unload(self):
        self.loop.cancel()

    def hqcog(self):
        return self.bot.get_cog("HQ")

    async def dm(self, uid: int, view: discord.ui.LayoutView) -> discord.Message | None:
        c = self.hqcog()
        return await c.dm(uid, view=view) if c else None

    async def desk(self, it: discord.Interaction, notice: str) -> None:
        d = self.bot.get_cog("Desk")
        if d is not None and hqmod.can_work(it.user.id):
            return await d.open(it, notice)
        await cards.show(it, cards.note(notice))

    # ---------------------------------------------------------------- the cards
    def card(self, uid: int) -> cards.CardView:
        """Who do you want to ask? One line per person, one button each."""
        from .desk import GoButton
        parts = [cards.title("Ask for help", hqmod.hq_links("Quick question? Ask in {#crew_room}, everyone helps there."))]
        people = asks.people(uid)
        if people:
            parts.append(cards.divider())
        for p in people[:7]:
            parts.append(cards.pick(f"**{names.plain(p.id)}**\n{p.line}", AskButton("to", p.id)))
        parts += [cards.divider(), cards.row(GoButton("desk", "-", label="Back")),
                  cards.small("Only the person you pick can read it. Is it about one of them? Pick someone else.")]
        return cards.CardView(cards.container(*parts), timeout=900)

    @staticmethod
    def question(r) -> cards.CardView:
        link = discord.ui.Button(label="Open the link", url=r["link"]) if (r["link"] or "").startswith("https://") else None
        more = [link] if link else []
        return cards.note(f"{names.plain(r['from_id'])} asks you", quote(r["text"]), AskButton("answer", r["id"]), *more,
                          small_line="Only you can read this. They get your answer as a DM.")

    @staticmethod
    def alarm(r) -> cards.CardView:
        link = discord.ui.Button(label="Open the link", url=r["link"]) if (r["link"] or "").startswith("https://") else None
        more = [link] if link else []
        if r["state"] != "open":
            return cards.note("Emergency", f"{quote(r['text'])}\n{names.who(r['by_id'])} has it.", *more)
        by = f"From {names.who(r['from_id'])}" if r["from_id"] else "From a player's ticket"
        return cards.note("Emergency", f"{quote(r['text'])}\n{by}", AskButton("have", r["id"]), *more,
                          small_line="It rings again every 15 minutes until one of you has it.")

    # ---------------------------------------------------------------- pressing
    async def press(self, it: discord.Interaction, act: str, arg: int) -> None:
        if act == "to":
            return await it.response.send_modal(AskModal(self, arg))
        r = asks.get(arg)
        if r is None:
            return await cards.show(it, cards.note("That one is gone."))
        if act == "answer":
            if r["state"] != "open":
                return await cards.show(it, cards.note("Answered already", quote(r["answer"] or "")))
            if it.user.id not in asks.jl(r["to_ids"]):
                return await cards.show(it, cards.note("This question is for someone else."))
            return await it.response.send_modal(AnswerModal(self, arg))
        if act == "have":
            await cards.wait(it)
            why = asks.have(arg, it.user.id)
            r = asks.get(arg)
            if why:
                return await cards.show(it, self.alarm(r) if r["state"] != "open" else cards.note(why))
            await self.redraw(r, skip=0 if self.on_desk(it) else getattr(it.message, "id", 0))
            if r["from_id"] and r["from_id"] != it.user.id:
                await self.dm(r["from_id"], cards.note(f"{names.plain(it.user.id)} has it",
                                                       "Help is here. Thank you for pressing the button."))
            if self.on_desk(it):
                link = f" **[Open it]({r['link']})**" if (r["link"] or "").startswith("https://") else ""
                return await self.desk(it, f"It's yours now. The others know.{link}")
            return await cards.show(it, self.alarm(r))
        if act in ("more", "wait") and r["from_id"] == it.user.id:
            if r["state"] != "open":
                return await cards.show(it, cards.note("There is an answer already", quote(r["answer"] or "")))
            if act == "wait":
                asks.wait_more(arg, it.user.id)
                return await cards.show(it, cards.note("OK, we wait one more day."))
            await cards.wait(it)
            p = asks.pass_on(arg, it.user.id)
            if p is None:
                return await cards.show(it, cards.note("Nobody else is left to ask",
                                                       hqmod.hq_links("Try {#crew_room}, or write them yourself.")))
            ok = await self.deliver(asks.get(arg), [p.id])
            return await cards.show(it, cards.note(
                f"Sent to {names.plain(p.id)}" if ok else f"{names.plain(p.id)} has DMs closed",
                "You get the answer as a DM." if ok else "Write them yourself, or ask in the staff chat."))

    # ---------------------------------------------------------------- doing it
    async def deliver(self, r, to: list[int], view=None) -> int:
        """Send it as a DM to each person. Returns how many got it."""
        msgs = asks.jl(r["msgs"])
        n = 0
        for uid in to:
            m = await self.dm(uid, view or (self.alarm(r) if r["kind"] == "sos" else self.question(r)))
            if m is not None:
                msgs.append([uid, m.channel.id, m.id])
                n += 1
        asks.save_msgs(r["id"], msgs)
        return n

    async def send(self, it: discord.Interaction, to: int, text: str, link: str) -> None:
        await cards.wait(it)
        if to == it.user.id or not any(p.id == to for p in asks.people(it.user.id)):
            return await self.desk(it, "You can't ask that person. Pick someone else.")
        aid = asks.add("ask", it.user.id, [to], text, link)
        who = names.plain(to)
        if not await self.deliver(asks.get(aid), [to]):
            asks.drop(aid)
            return await self.desk(it, f"{who} has DMs closed, so it didn't arrive. Pick someone else, or ask in the staff chat.")
        await self.desk(it, f"Sent to {who}. You get the answer as a DM.")

    async def answer(self, it: discord.Interaction, aid: int, text: str) -> None:
        await cards.wait(it)
        why = asks.answer(aid, it.user.id, text)
        if why:
            return await cards.show(it, cards.note(why))
        r = asks.get(aid)
        sent = await self.dm(r["from_id"], cards.note(
            f"{names.plain(it.user.id)} answered", f"You asked:\n{quote(r['text'], 300)}\n\n{text.strip()}"))
        await self.redraw(r, skip=0 if self.on_desk(it) else getattr(it.message, "id", 0))
        if self.on_desk(it):
            return await self.desk(it, "Answered. Thank you." if sent else "Saved, but their DMs are closed. Please write them yourself.")
        await cards.show(it, cards.note("Answered. Thank you." if sent else "Saved, but their DMs are closed",
                                        quote(text) if sent else "Please write them yourself."))

    # ---------------------------------------------------------------- the same two on My Desk
    @staticmethod
    def on_desk(it: discord.Interaction) -> bool:
        """Pressed in a private card in a server, not on the DM."""
        return bool(getattr(it, "message", None) and it.message.flags.ephemeral)

    async def go_answer(self, it: discord.Interaction, arg: str) -> None:
        r = asks.get(int(arg))
        if r is None or r["state"] != "open" or it.user.id not in asks.jl(r["to_ids"]):
            return await self.desk(it, "That one has an answer already.")
        from .desk import GoButton
        link = discord.ui.Button(label="Open the link", url=r["link"]) if (r["link"] or "").startswith("https://") else None
        await cards.show(it, cards.note(f"{names.plain(r['from_id'])} asks you", quote(r["text"]), AskButton("answer", r["id"]),
                                        *([link] if link else []), GoButton("desk", label="Back"),
                                        small_line="Only you can read this. They get your answer as a DM."))

    async def go_alarm(self, it: discord.Interaction, arg: str) -> None:
        r = asks.get(int(arg))
        if r is None:
            return await self.desk(it, "That one is gone.")
        await cards.show(it, self.alarm(r))

    async def emergency(self, uid: int, text: str, link: str | None = None, to: list[int] | None = None) -> int:
        """Ring everyone who can act. Also used by tickets where someone is in danger (`to` = only who can open that
        ticket; `uid` 0 = a player pressed it)."""
        to = to or asks.ring_list(uid)
        aid = asks.add("sos", uid, to, text, link)
        n = await self.deliver(asks.get(aid), to)
        if not n:
            await self.in_leadership(asks.get(aid), to)
        return n

    async def in_leadership(self, r, to: list[int]) -> None:
        """Nobody's DMs are open: the leadership channel, with a ping."""
        g = self.bot.get_guild(int(hqmod.conf().get("guild_id") or 0))
        ch = channel_by_key(g, "management") if g else None
        if ch is not None:
            view = self.alarm(r)
            view.children[0].add_item(cards.text(" ".join(f"<@{u}>" for u in to)))
            try:
                await ch.send(view=view, allowed_mentions=discord.AllowedMentions(users=True))
            except discord.HTTPException as e:
                log.warning("emergency in leadership: %s", e)

    async def sos(self, it: discord.Interaction, text: str, link: str) -> None:
        await cards.wait(it)
        await self.emergency(it.user.id, text, link)
        await self.desk(it, "It rings now. Kian, Dalz and the Heads see it. Don't argue, don't wait alone: stay in the staff chat.")

    async def redraw(self, r, skip: int = 0) -> None:
        """Everyone else's card says who has it, or that it is answered."""
        done = self.alarm(r) if r["kind"] == "sos" else cards.note(
            "Answered already", f"{quote(r['text'], 300)}\n{names.plain(r['by_id'])} answered." if r["by_id"] else "")
        for _uid, ch_id, msg_id in (m for m in asks.jl(r["msgs"]) if len(m) == 3):
            if msg_id == skip:
                continue
            await self._edit(ch_id, msg_id, done)

    async def _edit(self, ch_id: int, msg_id: int, view=None) -> None:
        """Change an old DM card (view=None: delete it)."""
        try:
            ch = self.bot.get_channel(ch_id) or await self.bot.fetch_channel(ch_id)
            msg = ch.get_partial_message(msg_id)
            await (msg.edit(view=view) if view is not None else msg.delete())
        except (discord.HTTPException, AttributeError):
            pass

    # ---------------------------------------------------------------- the clock
    @tasks.loop(minutes=5)
    @guarded
    async def loop(self):
        await self.tick()

    async def tick(self, now: float | None = None) -> None:
        now = now or db.now()
        for r in asks.to_ring(now):
            asks.rang(r["id"], now)
            old = [m for m in asks.jl(r["msgs"]) if len(m) == 3]
            asks.save_msgs(r["id"], [])
            if not await self.deliver(asks.get(r["id"]), asks.jl(r["to_ids"])):
                await self.in_leadership(asks.get(r["id"]), asks.jl(r["to_ids"]))
            for _uid, ch_id, msg_id in old:              # one card per emergency, not a pile of them
                await self._edit(ch_id, msg_id)
        for r in asks.late(now):
            asks.nudged(r["id"], now)
            p = asks.next_person(r, now)
            last = names.plain(asks.jl(r["to_ids"])[-1])
            if p is None:
                await self.dm(r["from_id"], cards.note("No answer yet", hqmod.hq_links(
                    f"{quote(r['text'], 300)}\n{last} didn't answer. Try {{#crew_room}}.")))
                continue
            await self.dm(r["from_id"], cards.note(
                "No answer yet", f"{quote(r['text'], 300)}\n{last} didn't answer. Send it to "
                f"**{names.plain(p.id)}** too?", AskButton("more", r["id"]), AskButton("wait", r["id"])))

    @loop.before_loop
    async def _ready(self):
        await self.bot.wait_until_ready()


async def setup(bot):
    gid = hqmod.conf().get("guild_id")
    if gid:
        await bot.add_cog(Asks(bot), guilds=[discord.Object(int(gid))])
