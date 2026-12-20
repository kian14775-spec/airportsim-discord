"""#next-update in Staff HQ: one live card. What comes in the next update, is every department ready, and one button:
**Sign my part** (the rules are in asbot/nextupdate.py). The question is also on the desk of the Head."""
from __future__ import annotations

import logging

import discord
from discord.ext import commands, tasks

from .. import cards, crew, db, names, nextupdate as nu, opsart, signoff
from ..core import channel, guarded, switch
from . import hq as hqmod

log = logging.getLogger(__name__)
CARD = "next_update"
SHOW = 5                # names on the card: more than that is a wall of text
WORD = {"signed": "Ready", "notyet": "Not yet", "waits": "Waits", "idle": "", "closed": ""}


def go(*a, **k):
    from .desk import GoButton
    return GoButton(*a, **k)


def short(text: str, n: int) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= n else text[:n - 1].rstrip() + "…"


class NextUpdate(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.loop.start()

    def cog_unload(self):
        self.loop.cancel()

    def hq(self) -> discord.Guild | None:
        gid = hqmod.conf().get("guild_id")
        return self.bot.get_guild(int(gid)) if gid else None

    def mark(self) -> None:
        """Something changed: draw the card again in a moment."""
        cards.soon(CARD, self.post)

    # ---------------------------------------------------------------- the card
    @staticmethod
    def picture(rows: list, lines: list) -> bytes:
        def small(x) -> str:
            if x.by and x.state in ("signed", "notyet"):
                return f"{'Signed by' if x.state == 'signed' else 'Asked'} {names.plain(x.by)}"
            return x.text
        return opsart.update_board(len(rows), [opsart.UpdateRow(crew.NAMES[x.team], x.team, x.state, WORD[x.state], small(x))
                                               for x in lines])

    def view(self, rows: list, lines: list, art: str = "") -> cards.CardView:
        todo = nu.titles(rows)
        more = f"\n- and {len(todo) - SHOW} more" if len(todo) > SHOW else ""
        wait = [f"**{crew.NAMES[x.team]}:** {short(x.why, 200)}" for x in lines if x.state == "notyet" and x.why]
        last = db.kv_get("update_last") or {}
        when = f"The last update went out <t:{int(last['at'])}:R>, with {last['things']} of these." if last.get("at") else ""
        return cards.CardView(cards.container(
            cards.text("\n".join(f"- {short(t, 90)}" for t in todo[:SHOW]) + more) if rows else
            cards.text("Nothing is ready yet. What the developers fix shows up here by itself."),
            cards.section("Not yet", "\n".join(wait)) if wait else None,
            cards.row(go("update", label="Sign my part", main=True)) if rows else None,
            cards.small("It never stops an update. It shows who is ready." + (f"\n{when}" if when else "")), banner_name=art))

    async def post(self) -> None:
        g = self.hq()
        ch = channel(g, CARD) if g else None
        if ch is None or not switch("crew_work"):
            return
        if nu.keep_up():
            log.info("next update: asked a department")
        rows, seats = nu.items(), crew.all_seats()
        lines = [nu.line(t, rows, seats) for t in nu.TEAMS]
        shown = f"{ch.id}|{opsart.ART_V}|{SHOW}|{nu.titles(rows)}|{lines}|{db.kv_get('update_last')}"
        if db.kv_get("update_shown") == shown and db.panel(CARD):
            return                                          # nothing changed
        art = cards.art("board_update", self.picture(rows, lines))
        await cards.post_card(CARD, ch, self.view(rows, lines, art), banners=(art,))
        db.kv_set("update_shown", shown)

    # ---------------------------------------------------------------- the button
    async def go_update(self, it: discord.Interaction, arg: str = "-") -> None:
        """**Sign my part**: the question for this person's department. Kian and Dalz get the first one that is open."""
        uid = it.user.id
        rows, seats = nu.items(), crew.all_seats()
        if not rows:
            return await cards.show(it, cards.note("Nothing is ready yet", "Come back when there is something on the list."))
        mine = nu.who_may(uid, seats)
        if not mine:
            s = seats.get(uid)
            who = crew.NAMES.get(s.team, "your department") if s else "that department"
            return await cards.show(it, cards.note("The Head signs this", f"The Head speaks for {who}.\nWant to help? Do a task.",
                                                   go("desk", label="Start", main=True)))
        for team in mine:
            if nu.line(team, rows, seats).state != "signed":
                sid = nu.ask(team, rows)
                signoff.set_data(sid, hand=db.now())
                return await self.bot.get_cog("Signing").open_one(it, sid)
        await cards.show(it, cards.note("Signed already", "Your part is ready. Thank you.", go("desk", label="My Desk")))

    async def signed_update(self, row, by: int) -> str | None:
        self.mark()
        return f"Signed. {crew.NAMES.get(row['team'], 'Your department')} is ready."

    async def back_update(self, row, by: int, reason: str) -> str | None:
        self.mark()
        return "Saved. It is on the card now."

    async def update_out(self, shipped: list) -> None:
        """The game was updated (cogs/devdesk.py calls this)."""
        left = nu.close(shipped)
        if left:
            log.info("next update: %s not ready, now a task", ", ".join(left))
        self.mark()

    @tasks.loop(minutes=5)
    @guarded
    async def loop(self):
        await self.post()

    @loop.before_loop
    async def _ready(self):
        await self.bot.wait_until_ready()


async def setup(bot):
    gid = hqmod.conf().get("guild_id")
    if gid:
        await bot.add_cog(NextUpdate(bot), guilds=[discord.Object(int(gid))])
