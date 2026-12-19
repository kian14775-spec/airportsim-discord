"""Staff HQ #fix-log (DEVELOPERS, private): the log of every fix, step by step, and the way a coding session moves
dev items without anyone pressing a button. Rules + line format: asbot/fixlog.py.

How it works: a line like `DEV-10 fixed. Test: ...` is posted in the channel with the bot's own token (a developer's
coding session does that from the PC). The bot reads ONLY its own plain-text messages here, does what the line says
through the Dev Desk (so the QA test board, the QA cards and the Support status card follow as with the buttons),
deletes the line and posts a clean card in its place. One pinned score card stays on top: doing now, fixed in the
last day, waiting for QA, stuck. Lines posted while the bot restarts are picked up when it is back.
Nobody is pinged or messaged from here; no AI runs in the bot.
"""
from __future__ import annotations

import asyncio

import discord
from discord.ext import commands, tasks

from .. import cards, db, devboard as dv, fixlog, retest, ui
from ..core import channel, guarded, log
from . import hq as hqmod

NONE = discord.AllowedMentions.none()
SCORE = "fix_log_score"
WHO = "Claude"                 # who writes the lines (shown on the cards and in the item's log)
HEAD = {"doing": "Doing", "fixed": "Fixed", "note": "Note", "stuck": "Stuck", "error": "Not done"}


def owner() -> int | None:
    """Whose items these are on the Dev Desk: the Director (Kian). QA tests them, he ships them."""
    ids = hqmod.director() or hqmod.devs()
    return ids[0] if ids else None


def name_of(iid: int) -> str:
    r = dv.get(iid)
    return f"**{dv.code(iid)}** {r['title']}" if r else f"**{dv.code(iid)}**"


def log_view(kind: str, iid: int, body: str) -> cards.CardView:
    parts = [cards.text(f"**{HEAD[kind]}**\n{name_of(iid)}" if iid else f"**{HEAD[kind]}**")]
    if body:
        parts.append(cards.text(body[:1500]))
    parts.append(cards.small(f"{WHO}, <t:{int(db.now())}:t>"))
    return cards.CardView(cards.container(*parts, accent=ui.NEUTRAL))


def score_data() -> tuple:
    """What the score card shows: (doing ids, fixed ids, {stuck id: why}, waiting for QA, bugs left)."""
    items = dv.open_items()
    doing = [r["id"] for r in items if r["status"] == "doing"]
    left = [r for r in items if r["status"] in ("new", "planned") and r["kind"] in dv.FIXABLE]
    # still fixed: an item that went back to Doing or New (QA failed it, a second look) leaves this list
    fixed = [i for i in fixlog.fixed_since() if (dv.get(i) or {"status": ""})["status"] in ("ready", "shipped")]
    stuck = {i: why for i, why in fixlog.stuck().items() if (dv.get(i) or {"status": ""})["status"] == "new"}
    return doing, fixed, stuck, len(retest.waiting()), len(left)


def score_view(data: tuple | None = None) -> cards.CardView:
    doing, fixed, stuck, wait, left = data or score_data()

    def rows(ids, extra=None, n=12):
        out = [f"{name_of(i)}" + (f"\n-# {extra[i]}" if extra and extra.get(i) else "") for i in ids[:n]]
        if len(ids) > n:
            out.append(f"-# + {len(ids) - n} more")
        return "\n".join(out)

    parts = [cards.title("Fix log", "Every fix, step by step. The lines below are written while the work happens.")]
    parts.append(cards.section("Doing now", rows(doing) if doing else "Nothing right now."))
    parts.append(cards.section(f"Fixed in the last day: {len(fixed)}", rows(fixed) if fixed else "None yet."))
    if stuck:
        parts.append(cards.section(f"Stuck, needs a decision: {len(stuck)}", rows(list(stuck), stuck)))
    parts.append(cards.small(f"Waiting for a QA test: **{wait}**\nBugs still to fix: **{left}**"))
    return cards.CardView(cards.container(*parts, accent=ui.NEUTRAL))


class FixLog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.lock = asyncio.Lock()
        self.seen: set[int] = set()
        self.shown = None              # the score card's last data: it is edited only when that changes
        self.loop.start()

    def cog_unload(self):
        self.loop.cancel()

    def hq(self) -> discord.Guild | None:
        gid = hqmod.conf().get("guild_id")
        return self.bot.get_guild(int(gid)) if gid else None

    def room(self):
        g = self.hq()
        return channel(g, "fix_log") if g else None

    def mine(self, m: discord.Message) -> bool:
        """A line to read: the bot's own plain-text message (its cards have no text of their own)."""
        me = self.bot.user
        return bool(me and m.author.id == me.id and (m.content or "").strip()
                    and m.type == discord.MessageType.default and not m.flags.components_v2)

    # ---------- one line ----------
    async def apply(self, text: str) -> tuple[str, int, str]:
        """Do what one line says. Returns (card kind, item id, card text)."""
        hit = fixlog.parse(text)
        if hit is None:
            return "error", 0, f"I can't read this line:\n> {text[:300]}\nWrite **DEV-12 doing**, **DEV-12 fixed. " \
                               f"Test: ...**, **DEV-12 note: ...** or **DEV-12 stuck: ...**"
        iid, verb, rest = hit
        r = dv.get(iid)
        dd = self.bot.get_cog("DevDesk")
        if r is None:
            return "error", iid, "There is no such item."
        if dd is None:
            return "error", iid, "The Dev Desk isn't running. Nothing changed."
        if verb == "note":
            dv._log(iid, f"note ({WHO}): {rest[:200]}", None)
            fixlog.record(iid, "note", rest)
            return "note", iid, rest
        if r["status"] not in dv.OPEN:
            return "error", iid, f"That item is closed ({dv.STATUSES[r['status']]}). Nothing changed."
        uid = owner()
        if not r["owner"] and uid:
            dv.take(iid, uid)
        if verb == "doing":
            if r["status"] != "doing":
                dv.set_status(iid, "doing", uid)
            dv._log(iid, f"{WHO} works on it (fix log)", None)
            fixlog.record(iid, "doing")
            await dd.changed(iid)
            return "doing", iid, ""
        if verb == "stuck":
            why = rest or "no reason given"
            dv.set_status(iid, "new", uid, f"Stuck: {why}"[:300])
            dv._log(iid, f"stuck ({WHO}): {why[:200]}", None)
            fixlog.record(iid, "stuck", why)
            await dd.changed(iid)
            return "stuck", iid, f"{why}\n-# Back in **New**. It waits for a decision."
        # fixed: the Dev Desk's own Mark fixed (Ready for update + the QA test board + the test steps)
        said = await dd.mark_fixed(text, uid or 0)
        now = dv.get(iid)
        if now["status"] != "ready":
            return "error", iid, said
        dv._log(iid, f"fixed by {WHO} (fix log)", None)
        fixlog.record(iid, "fixed", now["test"] or "")
        steps = f"**How to test**\n{now['test']}" if now["test"] else "No test steps were given."
        return "fixed", iid, f"{steps}\n-# **Ready for update**. It is on the QA test board."

    async def take(self, m: discord.Message) -> None:
        """Read one of the bot's own lines: act, post the card, remove the line."""
        async with self.lock:
            if m.id in self.seen:
                return
            self.seen.add(m.id)
            try:
                kind, iid, body = await self.apply(m.content)
            except Exception as e:  # noqa: BLE001 - the line stays readable, the card says what went wrong
                log.exception("fix log line %s", m.id)
                kind, iid, body = "error", (fixlog.parse(m.content) or (0,))[0], f"Something broke ({type(e).__name__})."
            try:
                await m.channel.send(view=log_view(kind, iid, body), allowed_mentions=NONE)
                await m.delete()
            except discord.HTTPException as e:
                log.warning("fix log card for %s: %s", m.id, e)
        await self.post_score()

    async def post_score(self) -> None:
        ch = self.room()
        if ch is None:
            return
        data = score_data()
        if repr(data) == self.shown:
            return
        msg = await cards.post_card(SCORE, ch, score_view(data))
        await cards.pin_quietly(msg)
        self.shown = repr(data)

    async def catch_up(self) -> None:
        """Lines posted while the bot was away (a restart after a push)."""
        ch = self.room()
        if ch is None:
            return
        lines = [m async for m in ch.history(limit=40) if self.mine(m) and m.id not in self.seen]
        for m in reversed(lines):                       # oldest first
            await self.take(m)

    @commands.Cog.listener()
    async def on_message(self, m: discord.Message):
        ch = self.room()
        if ch is None or m.channel.id != ch.id or not self.mine(m):
            return
        await self.take(m)

    @tasks.loop(minutes=2)
    @guarded
    async def loop(self):
        await self.catch_up()
        await self.post_score()

    @loop.before_loop
    async def _ready(self):
        await self.bot.wait_until_ready()


async def setup(bot):
    await bot.add_cog(FixLog(bot))
