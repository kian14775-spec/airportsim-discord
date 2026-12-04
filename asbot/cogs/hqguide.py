"""Staff HQ v2: every channel explains itself. Posts and keeps (edits in place, never re-posts):
- #start-here: the Welcome card (3 steps, team-page buttons, My Desk) and the Crew Agreement (I agree).
- #handbook (read-only forum): one post per page from config/hq_guide.yaml, each with a slim airport sign.
- an "About this channel" card pinned in every text channel that has a guide, and a pinned "How this works"
  post in the staff-files / dev-board forums. The Control Tower and Dev Desk boards carry their guide inside.
Texts: config/hq_guide.yaml (asbot/hqguide.py). The ticket desks keep their own queue cards (cogs/tickets.py)."""
from __future__ import annotations

import logging

import discord
from discord.ext import commands

from .. import cards, db, hqguide
from ..core import channel, guarded
from . import hq as hqmod

log = logging.getLogger(__name__)
ON_BOARDS = {"control_tower", "dev_desk"}          # these boards show their guide inside the board card
PANEL_NAMES = {"crew_notices": "hq_notices_guide"}   # older guide cards that are edited, not re-posted
TEAM_PAGES = (("qa", "QA Team"), ("support", "Support Team"), ("content", "Content Team"), ("leaders", "Leaders"))
START_V2 = "hq_v2_start"                              # kv: the v1 start-here cards were cleared once


class Guide(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.done = False

    def hq(self) -> discord.Guild | None:
        gid = hqmod.conf().get("guild_id")
        return self.bot.get_guild(int(gid)) if gid else None

    # ---------- views ----------
    def welcome_view(self, g: discord.Guild) -> cards.CardView:
        from .desk import DeskButton
        w = hqguide.data().get("welcome") or {}
        steps = w.get("steps") or []
        parts = [cards.title(w.get("title", "Welcome to Staff HQ"), hqguide.links(w.get("intro", ""), g.id)),
                 cards.divider()]
        teams = [discord.ui.Button(label=label, url=hqguide.thread_url(g.id, int(db.kv_get(f"hb:{key}"))))
                 for key, label in TEAM_PAGES if db.kv_get(f"hb:{key}")]
        for i, (head, body) in enumerate(steps, 1):
            parts.append(cards.section(f"{i}. {head}", hqguide.links(body, g.id)))
            if i == 2 and teams:
                parts.append(cards.row(*teams))
            if i == 3:
                parts.append(cards.row(DeskButton("open")))
        if w.get("small"):
            parts += [cards.divider(), cards.small(hqguide.links(w["small"], g.id))]
        return cards.CardView(cards.container(*parts, banner_name=hqguide.sign_name("welcome")))

    def agreement_view(self, g: discord.Guild) -> cards.CardView:
        from .desk import DeskButton
        return cards.CardView(cards.container(*hqguide.agreement_parts(g.id), cards.row(DeskButton("agree")),
                                              cards.small("Pressing I agree opens your team's channels.")))

    def page_view(self, g: discord.Guild, i: int, p: dict, total: int) -> cards.CardView:
        return cards.CardView(cards.container(*hqguide.page_parts(p, g.id, i + 1, total),
                                              banner_name=hqguide.sign_name(f"hb_{p['key']}")))

    def guide_view(self, g: discord.Guild, key: str) -> cards.CardView:
        parts = hqguide.guide_parts(key, g.id)
        if (hqguide.guide(key) or {}).get("plan_session"):
            from .qasessions import PlanButton
            parts.insert(-1, cards.row(PlanButton()))
        return cards.CardView(cards.container(*parts))

    def forum_guide_view(self, g: discord.Guild, fg: dict) -> cards.CardView:
        parts = [cards.title(fg["title"])]
        parts += [cards.section(h, hqguide.links(b, g.id)) for h, b in fg.get("sections") or []]
        return cards.CardView(cards.container(*parts))

    # ---------- posting ----------
    async def post_handbook(self, g: discord.Guild) -> None:
        forum = channel(g, "handbook")
        if not isinstance(forum, discord.ForumChannel):
            log.warning("handbook forum missing")
            return
        pages = hqguide.pages()
        tags = {t.name: t for t in forum.available_tags}
        # newest post shows first, so the pages are made last-to-first and page 1 ends up on top (and pinned)
        for i in reversed(range(len(pages))):
            p = pages[i]
            banner = hqguide.page_sign(i, p)
            tag = tags.get(p.get("tag", ""))
            try:
                await cards.forum_card(f"hb:{p['key']}", forum, p["title"], self.page_view(g, i, p, len(pages)),
                                            banners=(banner,), tags=[tag] if tag else None,
                                            pin=(i == 0), lock=True)
            except discord.HTTPException as e:
                log.warning("handbook %s: %s", p["key"], e)
                continue

    async def post_start(self, g: discord.Guild) -> None:
        start = channel(g, "start_here")
        if start is None:
            return
        if not db.kv_get(START_V2):       # v1 had Agreement + Handbook select; v2 needs Welcome on top
            for name in ("hq_agreement", "hq_handbook"):
                row = db.panel(name)
                if row and row["channel_id"] == start.id:
                    try:
                        await (await start.fetch_message(row["message_id"])).delete()
                    except discord.HTTPException:
                        pass
            db.kv_set(START_V2, 1)
        w = hqguide.data().get("welcome") or {}
        hqguide.make_sign("welcome", *(w.get("sign") or ["HQ", "Welcome to Staff HQ", "Start here"]))
        m1 = await cards.post_card("hq_welcome", start, self.welcome_view(g), banners=(hqguide.sign_name("welcome"),))
        m2 = await cards.post_card("hq_agreement", start, self.agreement_view(g))
        for m in (m1, m2):
            await cards.pin_quietly(m)

    async def post_guides(self, g: discord.Guild) -> None:
        for key in hqguide.data().get("guides") or {}:
            if key in ON_BOARDS:
                continue
            ch = channel(g, key)
            if not isinstance(ch, discord.TextChannel):
                continue
            try:
                await cards.pin_quietly(await cards.post_card(PANEL_NAMES.get(key, f"guide_{key}"), ch,
                                                              self.guide_view(g, key)))
            except discord.HTTPException as e:
                log.warning("guide %s: %s", key, e)
        for key, fg in (hqguide.data().get("forum_guides") or {}).items():
            forum = channel(g, key)
            if isinstance(forum, discord.ForumChannel):
                try:
                    await cards.forum_card(f"guide:{key}", forum, f"📌 {fg['title']}", self.forum_guide_view(g, fg))
                except discord.HTTPException as e:
                    log.warning("forum guide %s: %s", key, e)

    @guarded
    async def post_all(self) -> None:
        g = self.hq()
        if g is None:
            return
        await self.post_handbook(g)     # first: the welcome card links to the team pages
        await self.post_start(g)
        await self.post_guides(g)

    @commands.Cog.listener()
    async def on_ready(self):
        if not self.done:
            self.done = True
            await self.post_all()


async def setup(bot):
    if hqmod.conf().get("guild_id"):
        await bot.add_cog(Guide(bot))
