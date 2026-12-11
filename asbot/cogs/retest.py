"""Staff HQ #test-board: every fix that waits for a QA test, on one live board. Rules + table: asbot/retest.py.

The road (Kian, 2026-12-11: "like a proposal that goes through the ranks"):
    Dev Desk: a developer marks an item **Ready for update**  ->  it shows here by itself (To test).
    - **Test a fix** hands a tester the next one: what was wrong, how to test it, then **It works** / **Still broken**.
    - The menu under it picks a certain fix.
    - **Plan a session** (Senior QA and up): the session's checklist starts filled with what waits here, and its
      roll-call thread has **Test a fix** too.
    It works      -> the dev card says who tested it (tag Tested), the item's QA bugs go Verified.
    Still broken  -> the item goes back to the developers with the tester's words (and their clip), and whoever
                     fixed it gets one DM.
The buttons on a QA bug card (Fixed for me / Still broken) take the same road, so there is one record of every test.
Testers can't open the dev board: a test task carries its own text (devboard.tester_text, never the code notes).
"""
from __future__ import annotations

import discord
from discord.ext import commands, tasks

from .. import cards, crew, db, devboard as dv, hqguide, opsart, qa, qasessions as qs, retest, ui
from ..core import channel, guarded, log
from .qa import hq_id, level

NONE = discord.AllowedMentions.none()
BOARD, ART = "qa_test_board", "board_qa_test"
SHOW = 8                      # lines of "To test" on the card (the menu under it holds 25)
FILE_BYTES = 8_000_000


def _help(topic: str):
    from .desk import HelpButton
    return HelpButton(topic)


def _plan():
    from .qasessions import PlanButton
    return PlanButton()


def fix_line(item, extra: str = "") -> str:
    return f"{dv.DOT[item['priority']]} **{dv.code(item['id'])}** {item['title'][:70]}{extra}"


def pick_options() -> list[discord.SelectOption]:
    out = []
    for c, i in retest.waiting()[:25]:
        bits = [dv.area_of(i)] + ([i["device"]] if i["device"] else []) + [retest.where(i, c)]
        out.append(discord.SelectOption(label=f"{dv.code(i['id'])} · {i['title']}"[:100], value=str(i["id"]),
                                        description=" · ".join(bits)[:100]))
    return out


def board_view() -> cards.CardView:
    b = retest.board()

    def col(pairs):
        return [opsart.DevCard(dv.code(i["id"]), i["title"], i["priority"]) for _c, i in pairs]

    n = len(b["wait"]) + len(b["session"])
    art = cards.art(ART, opsart.dev_board({"To test": col(b["wait"]), "In a session": col(b["session"]),
                                           "Passed": col(b["pass"]), "Still broken": col(b["fail"])},
                                          title="TEST BOARD", right=f"{n} to test"))
    parts = []
    if b["wait"]:
        rows = [fix_line(i, f" · {dv.area_of(i)}" + (" · live" if i["status"] == "shipped" and not c["place"] else ""))
                for c, i in b["wait"][:SHOW]]
        more = f"\n-# + {len(b['wait']) - SHOW} more in the menu below" if len(b["wait"]) > SHOW else ""
        parts.append(cards.section(f"To test: {len(b['wait'])}", "\n".join(rows) + more))
    if b["session"]:
        by: dict[int, list] = {}
        for c, i in b["session"]:
            by.setdefault(c["session_id"], []).append(i)
        lines = []
        for sid, items in by.items():
            s = qs.get(sid)
            name = f"**{s['title']}** (<t:{int(s['start'])}:R>)" if s else f"Session {sid}"
            lines.append(f"{name}: " + ", ".join(dv.code(i["id"]) for i in items[:12]))
        parts.append(cards.section(f"In a session: {len(b['session'])}", "\n".join(lines)))
    if not n:
        parts.append(cards.text("Nothing waits for a test.\nA fix shows here by itself when a developer marks it "
                                "**Ready for update**."))
    if b["pass"] or b["fail"]:
        parts.append(cards.small(f"Last 7 days: {len(b['pass'])} passed, {len(b['fail'])} still broken."))
    parts.append(cards.row(TestButton(0), _plan(), _help("testboard")))
    opts = pick_options()
    if opts:
        parts.append(cards.row(PickSelect(opts)))
    parts += [cards.divider(), *hqguide.guide_section("test_board", hq_id()),
              cards.small(f"Live. Last change <t:{int(db.now())}:R>.")]
    return cards.CardView(cards.container(*parts, banner_name=art))


def task_view(c, item, sid: int = 0) -> cards.CardView:
    """One fix to test, for one tester (private). Carries its own text: testers can't open the dev board."""
    area = dv.area_of(item) + (f" · {item['device']}" if item["device"] else "")
    head = [f"Area: **{area}**", f"Where: **{retest.where(item, c)}**"]
    posts = [f"<#{b['thread_id']}>" for b in qa.by_dev_item(item["id"]) if b["thread_id"]][:2]
    if posts:
        head.append("The first report: " + " ".join(posts))
    parts = [cards.title(f"{dv.code(item['id'])} · {item['title']}", "\n".join(head))]
    what = dv.tester_text(item)
    if what:
        parts.append(cards.section("What was wrong", what))
    parts.append(cards.section("How to test", item["test"] or retest.DEFAULT_TEST))
    bad = retest.last_fail(item["id"])
    if bad is not None and bad["note"]:
        on = f" on {bad['device']}" if bad["device"] else ""
        parts.append(cards.section("The last test", f"Still broken{on}: “{bad['note']}”"))
    parts += [cards.row(TaskButton("pass", item["id"], sid), TaskButton("fail", item["id"], sid),
                        TaskButton("skip", item["id"], sid)),
              cards.small("Try it in the game first. Your result goes to the developers.")]
    return cards.CardView(cards.container(*parts, accent=ui.SLATE))


def empty_view(done: str = "") -> cards.CardView:
    return cards.CardView(cards.container(cards.title(
        done or "Nothing to test", "No fix waits for a test right now. New ones show on the test board by themselves.")))


# ---------- buttons + form ----------
class TestButton(discord.ui.DynamicItem[discord.ui.Button], template=r"asbot:rtb:next:(?P<sid>\d+)"):
    """**Test a fix**: on the test board (sid 0) and in a live session's roll-call thread (that session's list first)."""

    def __init__(self, sid: int = 0):
        super().__init__(discord.ui.Button(label="Test a fix", style=discord.ButtonStyle.primary,
                                           custom_id=f"asbot:rtb:next:{sid}"))
        self.sid = sid

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["sid"]))

    async def callback(self, interaction: discord.Interaction):
        cog: Retest = interaction.client.get_cog("Retest")
        uid = interaction.user.id
        if level(uid) < 1:
            return await interaction.response.send_message("Testing fixes is for the QA team.", ephemeral=True)
        s = qs.get(self.sid) if self.sid else None
        sid = self.sid if s is not None and s["state"] == "live" else 0
        await interaction.response.send_message(view=cog.next_view(uid, sid=sid), ephemeral=True)


class PickSelect(discord.ui.DynamicItem[discord.ui.Select], template=r"asbot:rtp"):
    """The menu on the test board: pick which fix to test (one you can test on your device)."""

    def __init__(self, options: list[discord.SelectOption] | None = None):
        super().__init__(discord.ui.Select(custom_id="asbot:rtp", placeholder="Or pick which fix to test",
                                           options=options or [discord.SelectOption(label="Nothing waits", value="0")]))

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls()

    async def callback(self, interaction: discord.Interaction):
        uid = interaction.user.id
        iid = int((self.item.values or ["0"])[0])
        item = dv.get(iid) if iid else None
        no = retest.block(item, uid, level(uid))
        if no:
            return await interaction.response.send_message(no, ephemeral=True)
        await interaction.response.send_message(view=task_view(retest.waiting_for(iid), item), ephemeral=True)


class TaskButton(discord.ui.DynamicItem[discord.ui.Button],
                 template=r"asbot:rtk:(?P<act>pass|fail|skip):(?P<id>\d+):(?P<sid>\d+)"):
    LABELS = {"pass": ("It works", discord.ButtonStyle.success), "fail": ("Still broken", discord.ButtonStyle.danger),
              "skip": ("Another one", discord.ButtonStyle.secondary)}

    def __init__(self, act: str, iid: int, sid: int = 0):
        label, style = self.LABELS[act]
        super().__init__(discord.ui.Button(label=label, style=style, custom_id=f"asbot:rtk:{act}:{iid}:{sid}"))
        self.act, self.iid, self.sid = act, iid, sid

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["act"], int(match["id"]), int(match["sid"]))

    async def callback(self, interaction: discord.Interaction):
        cog: Retest = interaction.client.get_cog("Retest")
        uid = interaction.user.id
        if self.act == "skip":
            return await interaction.response.edit_message(view=cog.next_view(uid, after=self.iid, sid=self.sid))
        item = dv.get(self.iid)
        no = retest.block(item, uid, level(uid))
        if no:
            return await interaction.response.send_message(no, ephemeral=True)
        await interaction.response.send_modal(ResultModal(cog, item, self.act == "pass", self.sid))


class ResultModal(discord.ui.Modal):
    """The tester's result: the device, and for Still broken what still goes wrong (+ a clip if they have one)."""

    def __init__(self, cog: "Retest", item, passed: bool, sid: int = 0, card: bool = True):
        super().__init__(title=f"{'It works' if passed else 'Still broken'}: {dv.code(item['id'])}")
        self.cog, self.iid, self.passed, self.sid, self.card = cog, item["id"], passed, sid, card
        self.device = discord.ui.Select(options=[discord.SelectOption(label=d) for d in retest.DEVICES])
        self.add_item(discord.ui.Label(text="What did you test on?", component=self.device))
        self.proof = None
        if passed:
            self.note = discord.ui.TextInput(label="Anything to add? (optional)", required=False, max_length=300,
                                             style=discord.TextStyle.paragraph)
            self.add_item(self.note)
        else:
            self.note = discord.ui.TextInput(label="What still goes wrong?", min_length=10, max_length=300,
                                             style=discord.TextStyle.paragraph,
                                             placeholder="The door closes, then opens again after 2 seconds.")
            self.proof = discord.ui.FileUpload(required=False, max_values=2)
            self.add_item(self.note)
            self.add_item(discord.ui.Label(text="Screenshot or clip (optional)", component=self.proof))

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer()
        files = []
        for a in list(self.proof.values or [])[:2] if self.proof is not None else []:
            try:
                if a.size <= FILE_BYTES:
                    files.append(await a.to_file())
            except (discord.HTTPException, AttributeError) as e:
                log.warning("fix test file: %s", e)
        device = (self.device.values or [""])[0]
        err = await self.cog.verdict(self.iid, interaction.user, self.passed, str(self.note), device, files,
                                     self.sid or None, strict=self.card)
        if not self.card:           # pressed on a QA bug card: that card has been redrawn
            return await interaction.followup.send(err or "Thanks for re-testing!", ephemeral=True)
        if err:
            return await interaction.followup.send(err, ephemeral=True)
        await interaction.edit_original_response(view=self.cog.done_view(self.iid, self.passed, interaction.user.id,
                                                                         self.sid))


# ---------- the cog ----------
class Retest(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        retest.tables()
        bot.add_dynamic_items(TestButton, PickSelect, TaskButton)
        self.dirty = True
        self.loop.start()

    def cog_unload(self):
        self.loop.cancel()

    def mark(self) -> None:
        """Something changed: redraw the board in ~1.5 s (the loop is only the backup)."""
        self.dirty = True
        cards.soon(BOARD, self.post_board)

    def hq(self) -> discord.Guild | None:
        return self.bot.get_guild(hq_id()) if hq_id() else None

    def room(self):
        """#test-board; until the layout has that channel, the card lives in #test-sessions."""
        g = self.hq()
        return (channel(g, "test_board") or channel(g, "test_sessions")) if g else None

    # ---------- cards ----------
    def next_view(self, uid: int, after: int = 0, sid: int = 0) -> cards.CardView:
        p = retest.next_for(uid, level(uid), after, sid or None)
        if p is None:
            return empty_view("Nothing else to test" if after else "")
        return task_view(p[0], p[1], sid)

    def done_view(self, iid: int, passed: bool, uid: int, sid: int = 0) -> cards.CardView:
        item = dv.get(iid)
        name = dv.code(iid) + (f" · {item['title']}" if item else "")
        text = ("The developers see that you tested it." if passed else
                "It is back with the developers, with your words.")
        parts = [cards.title("Saved: it works" if passed else "Saved: still broken", f"{name}\n{text}")]
        left = len(retest.queue_for(uid, level(uid), sid or None))
        if left:
            parts += [cards.row(TaskButton("skip", iid, sid)),
                      cards.small(f"{left} more fix{'es' if left != 1 else ''} to test.")]
        return cards.CardView(cards.container(*parts, accent=ui.SLATE))

    async def ask(self, interaction: discord.Interaction, item, passed: bool) -> None:
        """**Fixed for me** / **Still broken** on a QA bug card: the same result form as on the test board."""
        no = retest.block(item, interaction.user.id, level(interaction.user.id), strict=False)
        if no:
            return await interaction.response.send_message(no, ephemeral=True)
        await interaction.response.send_modal(ResultModal(self, item, passed, card=False))

    # ---------- a result ----------
    async def verdict(self, item_id: int, user: discord.abc.User, passed: bool, note: str = "", device: str = "",
                      files=(), session_id: int | None = None, strict: bool = True) -> str | None:
        """A tester's result on a fix: saved, then everything that hangs on it follows (the dev card and board, the
        item's QA bugs, the session's card, this board). Returns why not, or None when saved."""
        uid = user.id
        item = dv.get(item_id)
        no = retest.block(item, uid, level(uid), strict)
        if no:
            return no
        fixer = retest.fixed_by(item)
        c = retest.record(item_id, uid, passed, note, device, session_id)
        crew.work(uid, "qa", f"retest:{c['id']}")
        dd, qc = self.bot.get_cog("DevDesk"), self.bot.get_cog("QA")
        bugs = [b["id"] for b in qa.by_dev_item(item_id) if b["state"] == "fixed"]
        for bid in bugs:
            qa.verify(bid, uid, passed)
        if not passed:              # back to whoever works on it; nobody does = back to New
            dv.set_status(item_id, "doing" if item["owner"] else "new", uid, f"QA: still broken. {c['note']}"[:300])
            if dd is not None and not item["thread_id"]:
                await dd.post_item(item_id)      # an old bug checked from the QA side gets its post now
        if dd is not None:
            await dd.changed(item_id)
        for bid in bugs:
            if qc is not None:
                await qc.after_verify(bid, uid, passed, relay=False)
        item = dv.get(item_id)
        await self.tell_devs(item, c, user, fixer, files)
        if c["session_id"]:
            sess = self.bot.get_cog("QASessions")
            if sess is not None:
                await sess.refresh(c["session_id"])
        self.mark()
        return None

    async def tell_devs(self, item, c, user: discord.abc.User, fixer: int | None, files=()) -> None:
        """A line (and the tester's files) in the item's post. Still broken: one DM to whoever fixed it."""
        on = f" on {c['device']}" if c["device"] else ""
        quote = f"\n> {c['note']}" if c["note"] else ""
        if c["state"] == "pass":
            text = f"**QA test: it works.** Tested by <@{c['by_id']}>{on}.{quote}"
        else:
            text = (f"**QA test: still broken.** <@{c['by_id']}>{on}:{quote}\n"
                    f"Back in **{dv.STATUSES[item['status']]}**.")
        if item["thread_id"]:
            try:
                th = self.bot.get_channel(item["thread_id"]) or await self.bot.fetch_channel(item["thread_id"])
                await th.send(text, files=list(files), allowed_mentions=NONE)
            except discord.HTTPException as e:
                log.warning("fix test note %s: %s", item["id"], e)
        if c["state"] != "fail" or not fixer or fixer == c["by_id"]:
            return
        g = self.hq()
        link = f"\n\nhttps://discord.com/channels/{g.id}/{item['thread_id']}" if g and item["thread_id"] else ""
        try:
            dev = self.bot.get_user(fixer) or await self.bot.fetch_user(fixer)
            await dev.send(embed=ui.card(f"Still broken · {dv.code(item['id'])} · {item['title']}"[:250],
                                         f"{getattr(user, 'display_name', 'A tester')} tested the fix{on}:{quote}\n\n"
                                         f"It is back in **{dv.STATUSES[item['status']]}** on the Dev Desk.{link}",
                                         tone="bad"))
        except discord.HTTPException:
            pass

    # ---------- the live board ----------
    async def post_board(self) -> None:
        room = self.room()
        if room is None:
            return
        old = db.panel(BOARD)
        await cards.post_card(BOARD, room, board_view(), banners=(ART,))
        if old and old["channel_id"] != room.id:      # the board got its own channel: the card in the old one goes
            try:
                ch = self.bot.get_channel(old["channel_id"]) or await self.bot.fetch_channel(old["channel_id"])
                await ch.get_partial_message(old["message_id"]).delete()
            except discord.HTTPException as e:
                log.warning("old test board card: %s", e)
        self.dirty = False

    @tasks.loop(minutes=5)
    @guarded
    async def loop(self):
        if retest.sweep():
            self.dirty = True
        if self.dirty:
            await self.post_board()

    @loop.before_loop
    async def _ready(self):
        await self.bot.wait_until_ready()


async def setup(bot):
    await bot.add_cog(Retest(bot))
