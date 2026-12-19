"""The cards that explain Staff HQ. The bot edits them in place and never posts them twice.

- #start-here: one picture, three lines, one button: **Start**.
- #handbook: one card. **Open my pages** shows only what is for you: everyone's pages, your department, your rank.
- a pinned post on top of the forums, and one card in #leadership (with the Records menu).
Old guide cards and examples from before disappear by themselves.
Texts: config/hq_guide.yaml (asbot/hqguide.py) and config/handbook.yaml (asbot/handbook.py)."""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone

import discord
from discord.ext import commands

from .. import cards, crew, db, handbook, hqguide, opsart, staffprofile as sp
from ..core import channel, guarded
from . import hq as hqmod

log = logging.getLogger(__name__)
START, HANDBOOK = "hq_start_v3", "hq_handbook_v3"
START_ART = "hq_start"
OLD_CARDS = ("hq_welcome", "hq_agreement", "hq_handbook", "hq_notices_guide")
RANKS = [("Trainee", "learns"), ("Staff", "does the work"), ("Senior", "checks and signs"), ("Head", "runs the team")]


def go(*a, **k):
    from .desk import GoButton
    return GoButton(*a, **k)


# ---------------------------------------------------------------- #start-here
def start_view(gid: int | None, art: str | None = None) -> cards.CardView:
    s = hqguide.data().get("start") or {}
    return cards.CardView(cards.container(
        cards.title(s.get("title", "Welcome"), hqguide.links(s.get("text", ""), gid)),
        cards.row(go("desk", label="Start", main=True)),
        cards.small(hqguide.links(s.get("small", ""), gid)), banner_name=art))


# ---------------------------------------------------------------- my profile (private, saves as you pick)
def _tz_label(mins: int) -> str:
    t = datetime.now(timezone.utc).timestamp() + mins * 60
    return f"{datetime.fromtimestamp(t, timezone.utc):%H:%M} ({crew.tz_text(mins)})"


def profile_view(uid: int) -> cards.CardView:
    return cards.CardView(cards.container(
        cards.title("My profile", "So you only get work you can do, at a time that fits you. It saves by itself."),
        *[cards.row(ProfileSelect(f, uid)) for f in ("devices", "langs", "tz", "days", "hours")],
        cards.row(go("more", label="Back"))), timeout=900)


class ProfileSelect(discord.ui.DynamicItem[discord.ui.Select], template=r"asbot:prof:(?P<f>[a-z]+)"):
    PLACEHOLDER = {"tz": "What time is it for you now?", "days": "Days you are usually here", "hours": "Your usual hours",
                   "langs": "Languages you can help in", "devices": "What do you play on?"}

    def __init__(self, f: str, uid: int | None = None):
        prof = sp.get(uid) if uid else {k: [] for k in sp.FIELDS}
        s = crew.get(uid) if uid else None
        if f == "tz":
            cur = s.tz_min if s and uid and sp.tz_set(uid) else None
            opts = [discord.SelectOption(label=_tz_label(m), value=str(m), default=(m == cur)) for m in sp.TZ_CHOICES]
            lo, hi = 1, 1
        elif f == "days":
            opts = [discord.SelectOption(label=n, value=str(i), default=i in prof["days"]) for i, n in enumerate(sp.DAYS)]
            lo, hi = 1, 7
        elif f == "hours":
            opts = [discord.SelectOption(label=sp.block_label(i), value=str(i), default=i in prof["hours"])
                    for i in range(len(sp.BLOCKS))]
            lo, hi = 1, len(sp.BLOCKS)
        else:
            allv = sp.LANGS if f == "langs" else sp.DEVICES
            opts = [discord.SelectOption(label=v, value=v, default=v in prof[f]) for v in allv]
            lo, hi = 1, len(allv)
        super().__init__(discord.ui.Select(custom_id=f"asbot:prof:{f}", placeholder=self.PLACEHOLDER[f],
                                           options=opts, min_values=lo, max_values=hi))
        self.f = f

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["f"], interaction.user.id)

    async def callback(self, interaction: discord.Interaction):
        uid = interaction.user.id
        s = crew.get(uid)
        desk = interaction.client.get_cog("Desk")
        if not (s and s.status == "active"):
            return await desk.open(interaction)
        vals = self.item.values
        if self.f == "tz":
            sp.set_tz(uid, int(vals[0]))
        else:
            sp.set_field(uid, self.f, vals)
        if desk:
            desk.mark_board()
        await cards.show(interaction, profile_view(uid))


# ---------------------------------------------------------------- the handbook
def books_of(uid: int) -> list[str]:
    """Which books somebody sees: everyone's, their department, their rank. Kian and Dalz see all of it."""
    if hqmod.is_boss(uid):
        return list(handbook.books())
    s = crew.get(uid)
    if s is None or s.status != "active":
        return ["everyone"]
    out = ["everyone"] + ([s.team] if s.team else ["qa", "support", "media"])
    if s.rank in ("senior", "supervisor", "head", "ops"):
        out.append("senior")
    if s.rank in ("head", "ops"):
        out.append("head")
    return out


def pages_of(uid: int) -> list[int]:
    """The pages somebody can read, in order (their place in the handbook)."""
    mine = books_of(uid)
    return [i for b in mine for i in handbook.of_book(b)]


def handbook_card(gid: int | None) -> cards.CardView:
    return cards.CardView(cards.container(
        cards.title("Handbook", "Short pages about how we work.\nYou only see what is for you."),
        cards.row(ChapterNav(0, "a", label="Open my pages", main=True), SearchButton())))


def contents_view(uid: int) -> cards.CardView:
    parts = [cards.title("Handbook")]
    for b in books_of(uid):
        pages = [handbook.chapters()[i] for i in handbook.of_book(b)]
        if pages:
            parts.append(cards.section(handbook.books()[b]["title"], "\n".join(f"- {c['title']}" for c in pages)))
    return cards.CardView(cards.container(*parts, *[cards.row(x) for x in ChapterSelect.all_for(uid)],
                                          cards.row(SearchButton(), go("more", label="Back"))), timeout=900)


def chapter_view(gid: int | None, i: int, uid: int, hit: int | None = None) -> cards.CardView:
    """One page. Next and Back stay inside the pages this person can see."""
    chs, mine = handbook.chapters(), pages_of(uid)
    i = max(0, min(i, len(chs) - 1))
    at = mine.index(i) if i in mine else None
    c = chs[i]
    parts = [cards.title(c["title"], c.get("what"))]
    secs = c.get("sections") or []
    order = ([hit] if hit is not None and hit < len(secs) else []) + [j for j in range(len(secs)) if j != hit]
    parts += [cards.section(secs[j][0], hqguide.links(secs[j][1], gid)) for j in order]     # what they asked for comes first
    nav = []
    if at is not None and at + 1 < len(mine):
        nav.append(ChapterNav(mine[at + 1], "n"))
    if at:
        nav.append(ChapterNav(mine[at - 1], "b"))
    parts.append(cards.row(*nav, ChapterNav(0, "a"), go("desk", label="My desk")))
    return cards.CardView(cards.container(*parts), timeout=900)


class ChapterSelect(discord.ui.DynamicItem[discord.ui.Select], template=r"asbot:hb:pick(?P<n>\d?)"):
    """A menu holds 25 pages. Kian and Dalz see more than that, so they get two."""

    def __init__(self, pages: list[int] | None = None, n: int = 0):
        chs = handbook.chapters()
        opts = [discord.SelectOption(label=chs[i]["title"][:100], value=str(i), description=(chs[i].get("what") or "")[:100] or None)
                for i in (pages or range(min(25, len(chs))))]
        super().__init__(discord.ui.Select(custom_id=f"asbot:hb:pick{n or ''}", placeholder="Pick a page" if not n else "More pages",
                                           options=opts[:25] or [discord.SelectOption(label="-")]))

    @classmethod
    def all_for(cls, uid: int) -> list["ChapterSelect"]:
        mine = pages_of(uid)
        return [cls(mine[i:i + 25], i // 25) for i in range(0, len(mine), 25)]

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(None, int(match["n"] or 0))

    async def callback(self, interaction: discord.Interaction):
        v = self.item.values[0] if self.item.values else "0"
        await cards.show(interaction, chapter_view(interaction.guild_id or hq_id(), int(v) if v.isdigit() else 0, interaction.user.id))


class ChapterNav(discord.ui.DynamicItem[discord.ui.Button], template=r"asbot:hbn:(?P<i>\d+):(?P<k>[bna])"):
    LABEL = {"b": "Back", "n": "Next page", "a": "All pages"}

    def __init__(self, i: int, k: str, label: str | None = None, main: bool = False):
        super().__init__(discord.ui.Button(
            label=label or self.LABEL[k], custom_id=f"asbot:hbn:{i}:{k}",
            style=discord.ButtonStyle.primary if main or k == "n" else discord.ButtonStyle.secondary))
        self.i, self.k = i, k

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["i"]), match["k"], label=item.label)

    async def callback(self, interaction: discord.Interaction):
        uid = interaction.user.id
        await cards.show(interaction, contents_view(uid) if self.k == "a"
                         else chapter_view(interaction.guild_id or hq_id(), self.i, uid))


class SearchModal(discord.ui.Modal, title="Search the handbook"):
    def __init__(self):
        super().__init__(timeout=900)
        self.q = discord.ui.TextInput(placeholder="How do I take time off?", max_length=100)
        self.add_item(discord.ui.Label(text="What do you want to know?", component=self.q))

    async def on_submit(self, interaction: discord.Interaction):
        uid = interaction.user.id
        mine = pages_of(uid)
        hit = next(((handbook.index(k), j) for k, j, _ in handbook.search(str(self.q), 8) if handbook.index(k) in mine), None)
        if hit is None:
            return await cards.show(interaction, cards.note("Nothing found", hqmod.hq_links("Try other words, or ask in {#crew_room}."),
                                                            SearchButton(), ChapterNav(0, "a")))
        await cards.show(interaction, chapter_view(interaction.guild_id or hq_id(), hit[0], uid, hit=hit[1]))


class SearchButton(discord.ui.DynamicItem[discord.ui.Button], template=r"asbot:hb:search"):
    def __init__(self):
        super().__init__(discord.ui.Button(label="Search", style=discord.ButtonStyle.secondary, custom_id="asbot:hb:search"))

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls()

    async def callback(self, interaction: discord.Interaction):
        await interaction.response.send_modal(SearchModal())


def hq_id() -> int | None:
    g = hqmod.conf().get("guild_id")
    return int(g) if g else None


# ---------------------------------------------------------------- the cog
class Guide(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.done = False

    def hq(self) -> discord.Guild | None:
        gid = hq_id()
        return self.bot.get_guild(gid) if gid else None

    async def open_book(self, it: discord.Interaction) -> None:
        await cards.show(it, contents_view(it.user.id))

    # ---------- views ----------
    def guide_view(self, g: discord.Guild, key: str) -> cards.CardView:
        gd = hqguide.guide(key) or {}
        rows = []
        if gd.get("records"):
            from .records import RecordsSelect
            rows.append(cards.row(RecordsSelect()))
        return cards.CardView(cards.container(
            cards.title(gd.get("title", "About this channel"), hqguide.links(gd.get("text", ""), g.id)), *rows,
            cards.row(go("desk", label="Start", main=True))))

    def forum_guide_view(self, g: discord.Guild, fg: dict, key: str = "") -> cards.CardView:
        parts = [cards.title(fg["title"])]
        parts += [cards.section(h, hqguide.links(b, g.id)) for h, b in fg.get("sections") or []]
        if key == "media_desk":
            parts.append(cards.row(go("desk", label="Start", main=True)))
        return cards.CardView(cards.container(*parts))

    # ---------- posting ----------
    async def post_start(self, g: discord.Guild) -> None:
        ch = channel(g, "start_here")
        if ch is None:
            return
        art = None
        try:
            depts = [(name, (handbook.chapter(key) or {}).get("what", ""), key) for key, name in hqmod.teams().items()]
            art = cards.art(START_ART, await asyncio.to_thread(opsart.start_art, depts, RANKS))
        except Exception as e:  # noqa: BLE001  (no picture never blocks the card)
            log.warning("start picture: %s", e)
        await cards.pin_quietly(await cards.post_card(START, ch, start_view(g.id, art), banners=(art,) if art else ()))

    async def post_handbook(self, g: discord.Guild) -> None:
        ch = channel(g, "handbook")
        if isinstance(ch, discord.TextChannel):
            await cards.pin_quietly(await cards.post_card(HANDBOOK, ch, handbook_card(g.id)))

    async def post_guides(self, g: discord.Guild) -> None:
        for key in hqguide.data().get("guides") or {}:
            ch = channel(g, key)
            if not isinstance(ch, discord.TextChannel):
                continue
            try:
                await cards.pin_quietly(await cards.post_card(f"guide_{key}", ch, self.guide_view(g, key)))
            except discord.HTTPException as e:
                log.warning("guide %s: %s", key, e)
        for key, fg in (hqguide.data().get("forum_guides") or {}).items():
            forum = channel(g, key)
            if isinstance(forum, discord.ForumChannel):
                try:
                    await cards.forum_card(f"guide:{key}", forum, fg["title"], self.forum_guide_view(g, fg, key))
                except discord.HTTPException as e:
                    log.warning("forum guide %s: %s", key, e)

    async def clean_up(self, g: discord.Guild) -> int:
        """The bot's own guide cards and examples that nobody needs any more."""
        keep = {f"guide_{k}" for k in hqguide.data().get("guides") or {}}
        n = 0
        for r in db.q("SELECT * FROM panels WHERE name LIKE 'guide_%' OR name LIKE 'example_%' OR name IN (?,?,?,?)", *OLD_CARDS):
            if r["name"] in keep:
                continue
            ch = g.get_channel(r["channel_id"]) or g.get_thread(r["channel_id"])
            try:
                if ch is None:
                    ch = await g.fetch_channel(r["channel_id"])
                if isinstance(ch, discord.Thread) and ch.archived:
                    await ch.edit(archived=False)
                msg = await ch.fetch_message(r["message_id"])
                if msg.author.id == g.me.id:
                    await msg.delete()
                    n += 1
            except discord.NotFound:
                pass
            except discord.HTTPException as e:
                log.warning("old card %s: %s", r["name"], e)
                continue
            db.run("DELETE FROM panels WHERE name=?", r["name"])
        return n

    @guarded
    async def post_all(self) -> None:
        g = self.hq()
        if g is None:
            return
        await self.post_start(g)
        await self.post_handbook(g)
        await self.post_guides(g)
        await self.clean_up(g)

    @commands.Cog.listener()
    async def on_ready(self):
        if not self.done:
            self.done = True
            await self.post_all()


async def setup(bot):
    if hq_id():
        bot.add_dynamic_items(ProfileSelect, ChapterSelect, ChapterNav, SearchButton)
        await bot.add_cog(Guide(bot))
