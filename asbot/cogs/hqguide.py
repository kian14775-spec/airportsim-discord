"""Staff HQ v3: every channel explains itself. Posts and keeps (edits in place, never re-posts):
- #start-here: ONE card (your first 10 minutes) with Read the agreement / Staff profile / Handbook / My Desk / ?.
  The agreement and the profile open privately.
- #handbook: ONE card: the chapter list, a chapter menu, Search and ?. Chapters open privately with Back / Next.
  Texts: config/handbook.yaml (asbot/handbook.py).
- an "About this channel" card pinned in every text channel that has a guide (its ? opens the matching chapter),
  and a pinned "How this works" post in the staff-files / dev-board forums. Control Tower + Dev Desk carry theirs.
Agreement + guide texts: config/hq_guide.yaml (asbot/hqguide.py). The ticket desks keep their own cards."""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone

import discord
from discord.ext import commands

from .. import cards, crew, db, handbook, hqguide, staffprofile as sp
from ..core import channel, guarded
from . import hq as hqmod

log = logging.getLogger(__name__)
ON_BOARDS = {"control_tower", "dev_desk", "test_board"}   # these boards show their guide inside the board card
PANEL_NAMES = {"crew_notices": "hq_notices_guide"}   # older guide cards that are edited, not re-posted
START = "hq_start_v3"                                # the one start-here card
OLD_START = ("hq_welcome", "hq_agreement", "hq_handbook")
GUIDE_CHAPTER = {"crew_notices": "map", "crew_room": "map", "qa_leads": "leaders", "support_leads": "leaders",
                 "media_leads": "leaders", "control_tower": "support", "ops_log": "map", "member_log": "map",
                 "management": "leaders", "dev_desk": "map", "test_sessions": "qa", "test_board": "qa"}


def _desk():
    from . import desk
    return desk


# ---------------- #start-here ----------------
def start_view(gid: int | None) -> cards.CardView:
    d = _desk()
    s = hqguide.data().get("start") or {}
    steps = "\n".join(f"{i}. {hqguide.links(x, gid)}" for i, x in enumerate(s.get("steps") or [], 1))
    return cards.CardView(cards.container(
        cards.title(s.get("title", "Staff HQ"), hqguide.links(s.get("intro", ""), gid)), cards.divider(),
        cards.section(s.get("steps_title", "Your first 10 minutes"), steps),
        cards.row(d.DeskButton("read", main=True), d.DeskButton("profile"), d.DeskButton("handbook"),
                  d.DeskButton("open"), d.HelpButton("start")),
        cards.small(hqguide.links(s.get("small", "Everything opens privately."), gid))))


def agreement_view(gid: int | None, uid: int) -> cards.CardView:
    d = _desk()
    s = crew.get(uid)
    seated = bool(s and s.status == "active")
    parts = hqguide.agreement_parts(gid)
    if seated and crew.agreed(uid):
        r = db.one("SELECT agreed FROM crew WHERE user_id=?", uid)
        when = datetime.fromtimestamp(r["agreed"], timezone.utc).strftime("%d %b %Y") if r and r["agreed"] else "-"
        parts.append(cards.small(hqguide.links((hqguide.data().get("agreement") or {}).get(
            "already", "You agreed on {date}.").replace("{date}", when), gid)))
    elif seated:
        parts += [cards.row(d.DeskButton("agree"), d.HelpButton("agreement")),
                  cards.small("Pressing I agree opens your team's channels.")]
    else:
        parts.append(cards.small("This is what every hired staff member signs."))
    return cards.CardView(cards.container(*parts))


# ---------------- staff profile (private, saves as you pick) ----------------
def _tz_label(mins: int) -> str:
    t = datetime.now(timezone.utc).timestamp() + mins * 60
    return f"{crew.tz_text(mins)} · your clock shows {datetime.fromtimestamp(t, timezone.utc):%H:%M}"


def profile_view(uid: int) -> cards.CardView:
    d = _desk()
    lines = "\n".join(f"**{k}:** {v}" for k, v in sp.summary(uid))
    return cards.CardView(cards.container(
        cards.title("Staff profile", "When you're usually around, so the team can see the gaps. Only you, your "
                    "managers and Kian see it. It saves as you pick."),
        cards.divider(), cards.text(lines), cards.divider(),
        *[cards.row(ProfileSelect(f, uid)) for f in ("tz", "days", "hours", "langs", "devices")],
        cards.row(d.HelpButton("profile")),
        cards.small("Your time zone isn't in the list?\nOpen My Desk and press **Time zone**. "
                    "There you can type it (like UTC+5:45).")),
        timeout=900)


class ProfileSelect(discord.ui.DynamicItem[discord.ui.Select], template=r"asbot:prof:(?P<f>[a-z]+)"):
    PLACEHOLDER = {"tz": "Time zone: pick the time your clock shows now", "days": "Usual days (pick all that fit)",
                   "hours": "Usual hours, in your own time", "langs": "Languages you can help in",
                   "devices": "You play on"}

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
        if not (s and s.status == "active"):
            return await interaction.response.send_message("The staff profile is for staff with a seat.",
                                                           ephemeral=True)
        vals = self.item.values
        if self.f == "tz":
            sp.set_tz(uid, int(vals[0]))
        else:
            sp.set_field(uid, self.f, vals)
        desk = interaction.client.get_cog("Desk")
        if desk:
            desk.mark_board()
        await interaction.response.edit_message(view=profile_view(uid))


# ---------------- #handbook ----------------
def _contents(gid: int | None) -> str:
    """Xylor's format: a heading, "Chapter index:", then a quote-bar list (bold title, one plain line under)."""
    items = "\n".join(f"> {i}. **{c['title']}**\n> {c.get('what', '')}" for i, c in enumerate(handbook.chapters(), 1))
    return f"# Handbook\n**Chapter index:**\n{items}"


def handbook_card(gid: int | None) -> cards.CardView:
    d = _desk()
    n = len(handbook.chapters())
    return cards.CardView(cards.container(
        cards.text(_contents(gid)),
        cards.row(ChapterSelect()),
        cards.row(SearchButton(), d.HelpButton("handbook")),
        cards.small(f"{n} short chapters. They open privately.")))


def contents_view(gid: int | None) -> cards.CardView:
    return cards.CardView(cards.container(
        cards.text(_contents(gid)),
        cards.row(ChapterSelect()), cards.row(SearchButton())), timeout=900)


def chapter_view(gid: int | None, i: int, hit: int | None = None) -> cards.CardView:
    chs = handbook.chapters()
    i = max(0, min(i, len(chs) - 1))
    c = chs[i]
    parts = [cards.title(f"{i + 1} · {c['title']}", c.get("what")), cards.divider()]
    for j, (head, body) in enumerate(c.get("sections") or []):
        parts.append(cards.section(head + ("  ·  your search" if j == hit else ""), hqguide.links(body, gid)))
    parts += [cards.divider(),
              cards.row(ChapterNav(i - 1 if i > 0 else i, "b", disabled=i == 0),
                        ChapterNav(i + 1 if i < len(chs) - 1 else i, "n", disabled=i == len(chs) - 1),
                        ChapterNav(0, "a"), SearchButton()),
              cards.small(f"Handbook · chapter {i + 1} of {len(chs)}")]
    return cards.CardView(cards.container(*parts), timeout=900)


class ChapterSelect(discord.ui.DynamicItem[discord.ui.Select], template=r"asbot:hb:pick"):
    def __init__(self):
        super().__init__(discord.ui.Select(
            custom_id="asbot:hb:pick", placeholder="Chapters",
            options=[discord.SelectOption(label=f"{i}. {c['title']}"[:100], value=str(i - 1),
                                          description=(c.get("what") or "")[:100] or None)
                     for i, c in enumerate(handbook.chapters()[:25], 1)] or [discord.SelectOption(label="-")]))

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls()

    async def callback(self, interaction: discord.Interaction):
        i = int(self.item.values[0]) if self.item.values and self.item.values[0].isdigit() else 0
        await _show(interaction, chapter_view(interaction.guild_id, i))


class ChapterNav(discord.ui.DynamicItem[discord.ui.Button], template=r"asbot:hbn:(?P<i>\d+):(?P<k>[bna])"):
    LABEL = {"b": "Back", "n": "Next", "a": "All chapters"}

    def __init__(self, i: int, k: str, disabled: bool = False):
        super().__init__(discord.ui.Button(label=self.LABEL[k], style=discord.ButtonStyle.secondary,
                                           custom_id=f"asbot:hbn:{i}:{k}", disabled=disabled))
        self.i, self.k = i, k

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["i"]), match["k"])

    async def callback(self, interaction: discord.Interaction):
        view = contents_view(interaction.guild_id) if self.k == "a" else chapter_view(interaction.guild_id, self.i)
        await _show(interaction, view)


async def _show(it: discord.Interaction, view: cards.CardView) -> None:
    """From the public card: a new private message. From a private one: edit it in place."""
    if it.message is not None and it.message.flags.ephemeral:
        await it.response.edit_message(view=view)
    else:
        await it.response.send_message(view=view, ephemeral=True)


class SearchModal(discord.ui.Modal, title="Search the handbook"):
    q = discord.ui.TextInput(label="Your question", placeholder="how do I take leave", max_length=100)

    async def on_submit(self, interaction: discord.Interaction):
        hits = handbook.search(str(self.q))
        gid = interaction.guild_id
        if not hits:
            return await interaction.response.send_message(
                view=cards.CardView(cards.container(
                    cards.text(f"Nothing found for *{str(self.q)[:80]}*. Try other words, or pick a chapter."),
                    cards.row(ChapterSelect()))), ephemeral=True)
        key, sec, _ = hits[0]
        await interaction.response.send_message(view=chapter_view(gid, handbook.index(key), hit=sec), ephemeral=True)


class SearchButton(discord.ui.DynamicItem[discord.ui.Button], template=r"asbot:hb:search"):
    def __init__(self):
        super().__init__(discord.ui.Button(label="Search", style=discord.ButtonStyle.primary,
                                           custom_id="asbot:hb:search"))

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls()

    async def callback(self, interaction: discord.Interaction):
        await interaction.response.send_modal(SearchModal())


class Guide(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.done = False

    def hq(self) -> discord.Guild | None:
        gid = hqmod.conf().get("guild_id")
        return self.bot.get_guild(int(gid)) if gid else None

    # ---------- views ----------
    def guide_view(self, g: discord.Guild, key: str) -> cards.CardView:
        d = _desk()
        parts = hqguide.guide_parts(key, g.id)
        tail = [d.HelpButton(f"hb_{GUIDE_CHAPTER.get(key, 'map')}")]
        gd = hqguide.guide(key) or {}
        if gd.get("plan_session"):
            from .qasessions import PlanButton
            tail.insert(0, PlanButton())
        if gd.get("settings"):                     # v4: Heads open Team Settings from their supervisors channel
            from .teamsettings import OpenSettings
            tail.insert(0, OpenSettings(gd["settings"]))
        if gd.get("records"):                      # v4: Records from #leadership
            from .records import RecordsSelect
            parts.insert(-1, cards.row(RecordsSelect()))
        parts.insert(-1, cards.row(*tail))
        return cards.CardView(cards.container(*parts))

    def forum_guide_view(self, g: discord.Guild, fg: dict, key: str = "") -> cards.CardView:
        parts = [cards.title(fg["title"])]
        parts += [cards.section(h, hqguide.links(b, g.id)) for h, b in fg.get("sections") or []]
        if key == "media_desk":
            from .missions import MediaButton
            parts.append(cards.row(MediaButton("submit"), _desk().HelpButton("hb_content")))
        if key in (hqguide.data().get("examples") or {}):
            parts.append(cards.small("A worked example is the next message in this post."))
        return cards.CardView(cards.container(*parts))

    def example_view(self, g: discord.Guild, ex: dict) -> cards.CardView:
        parts = [cards.title(ex["title"], ex.get("intro")), cards.divider()]
        parts += [cards.section(h, hqguide.links(b, g.id)) for h, b in ex.get("sections") or []]
        return cards.CardView(cards.container(*parts))

    # ---------- posting ----------
    async def post_start(self, g: discord.Guild) -> None:
        start = channel(g, "start_here")
        if start is None:
            return
        for name in OLD_START:              # v1 / v2 had 2 cards (welcome + agreement): v3 is one card
            row = db.panel(name)
            if row and row["channel_id"] == start.id:
                try:
                    await (await start.fetch_message(row["message_id"])).delete()
                except discord.HTTPException:
                    pass
                db.run("DELETE FROM panels WHERE name=?", name)
        await cards.pin_quietly(await cards.post_card(START, start, start_view(g.id)))

    async def post_handbook(self, g: discord.Guild) -> None:
        ch = channel(g, "handbook")
        if not isinstance(ch, discord.TextChannel):
            log.warning("handbook: not a text channel yet (layout apply makes it)")
            return
        await cards.pin_quietly(await cards.post_card("hq_handbook_v3", ch, handbook_card(g.id)))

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
                    await cards.forum_card(f"guide:{key}", forum, fg["title"], self.forum_guide_view(g, fg, key))
                except discord.HTTPException as e:
                    log.warning("forum guide %s: %s", key, e)

    async def post_examples(self, g: discord.Guild) -> None:
        """The worked example inside each forum's pinned how-to post (made by other cogs: run a bit later)."""
        for key, ex in (hqguide.data().get("examples") or {}).items():
            tid = db.kv_get(ex["thread"])
            th = g.get_thread(int(tid)) if tid else None
            if th is None and tid:
                try:
                    th = await g.fetch_channel(int(tid))
                except discord.HTTPException:
                    th = None
            if not isinstance(th, discord.Thread):
                log.info("example %s: its how-to post isn't there yet", key)
                continue
            try:
                if th.archived:
                    await th.edit(archived=False)
                await cards.post_card(f"example_{key}", th, self.example_view(g, ex))
            except discord.HTTPException as e:
                log.warning("example %s: %s", key, e)

    async def examples_later(self, g: discord.Guild) -> None:
        await asyncio.sleep(45)          # the desks / QA / dev board make their how-to posts on ready too
        try:
            await self.post_examples(g)
        except Exception as e:  # noqa: BLE001
            log.warning("examples: %s", e)

    @guarded
    async def post_all(self) -> None:
        g = self.hq()
        if g is None:
            return
        await self.post_start(g)
        await self.post_handbook(g)
        await self.post_guides(g)
        asyncio.get_running_loop().create_task(self.examples_later(g))

    @commands.Cog.listener()
    async def on_ready(self):
        if not self.done:
            self.done = True
            await self.post_all()


async def setup(bot):
    if hqmod.conf().get("guild_id"):
        bot.add_dynamic_items(ProfileSelect, ChapterSelect, ChapterNav, SearchButton)
        await bot.add_cog(Guide(bot))
