"""Staff HQ #test-board: every fix that waits for a QA test. Rules + table: asbot/retest.py.

The road (two names on every fix):
    A developer marks an item **Ready for update**  ->  it shows on the board by itself.
    **Test fixes** hands a tester up to 5 that belong together, on one private card. Each has its own **Hand in**:
    It works, Still broken, or I couldn't test it, plus one line about what they did and saw.
    A Senior signs (asbot/cogs/signoff.py). Only then something happens:
    It works      -> the dev card says who tested and who signed (tag Tested), the item's QA bugs go Verified.
    Still broken  -> the item goes back to the developers with the tester's words, and whoever fixed it gets one DM.
The buttons on a QA bug card (Fixed for me / Still broken) take the same road, so there is one record of every test.
Testers can't open the dev board: a card carries its own text (devboard.tester_text, never the code notes).
"""
from __future__ import annotations

import discord
from discord import app_commands
from discord.ext import commands, tasks

from .. import cards, crew, db, devboard as dv, names, opsart, qa, retest, signoff, staffprofile
from ..core import channel, guarded, log
from .qa import hq_id, level

NONE = discord.AllowedMentions.none()
BOARD, ART = "qa_test_board", "board_qa_test"
FILE_BYTES = 8_000_000


RESULTS = {"pass": "It works", "fail": "Still broken", "cant": "I couldn't test it"}
MEANS = {"pass": "You tried it twice and it's fine now.", "fail": "It still goes wrong, or something new goes wrong.",
         "cant": "You can't find it or don't have it. Someone else tries it."}


def signer(uid: int) -> str:
    """Who signs this tester's work, in words: a Senior, or whoever is there."""
    return signoff.looks("fix", uid, "qa")


def board_view() -> cards.CardView:
    """#test-board: the picture says it all, one button starts a pack."""
    b = retest.board()

    def col(pairs):
        return [opsart.DevCard(dv.code(i["id"]), i["title"], 0) for _c, i in pairs]      # the bot picks the order

    n = len(b["wait"]) + len(b["now"])
    art = cards.art(ART, opsart.dev_board({"To test": col(b["wait"]), "Testing now": col(b["now"]),
                                           "To sign": col(b["sign"]), "Done": col(b["pass"] + b["fail"])},
                                          title="TEST BOARD", right=f"{n} to test"))
    if n:
        text = (f"**{n}** fix{' waits' if n == 1 else 'es wait'} for a test.\nPress **Test fixes**: you get up to "
                f"{retest.PACK}, with what to try.")
    else:
        text = "Nothing waits for a test. A new fix shows up here by itself."
    return cards.CardView(cards.container(cards.title("Does it really work?", text), cards.row(TestButton(0)),
                                          cards.small(f"Live. Last change <t:{int(db.now())}:R>."), banner_name=art))


def try_text(test: str, limit: int = 340) -> str:
    """The test steps: numbered ones under each other, one sentence on the same line."""
    lines = [" ".join(ln.split()) for ln in test.splitlines() if ln.strip()]
    text = "\n".join(lines)
    text = text if len(text) <= limit else text[:limit - 1].rsplit(" ", 1)[0] + "…"
    return ("\n" if len(lines) > 1 else " ") + text


def task_text(c, item, n: int = 0, room: int = 320) -> str:
    """One fix on a tester's card: what was wrong and what to try, in a few lines."""
    num = f"{n}. " if n else ""
    lines = [f"**{num}{item['title'][:90]}**"]
    if c["state"] != "wait":
        return f"~~{num}{item['title'][:90]}~~\nHanded in: {RESULTS[c['result'] or 'pass'].lower()}."
    what = dv.steps_text(item, room) if room else ""
    if what:
        lines.append(f"**What was wrong:** {what}")
    lines.append("**Try this:**" + (try_text(item["test"]) if item["test"] else " " +
                                     ("do the same as above. Does it still go wrong?" if what else "do what the title says. Does it still go wrong?")))
    if item["device"]:
        lines.append(f"-# It was on: {item['device']}")
    bad = retest.last_fail(item["id"])
    if bad is not None and bad["note"]:
        lines.append(f"-# Last time it was still broken: {bad['note'][:120]}")
    back = signoff.last("fix", f"check:{c['id']}")
    if back is not None and back["state"] == "back" and back["reason"]:
        lines.append(f"-# Sent back: {back['reason'][:160]}")
    posts = [f"<#{b['thread_id']}>" for b in qa.by_dev_item(item["id"]) if b["thread_id"]][:1]
    if posts:
        lines.append("-# The first report: " + posts[0])
    return "\n".join(lines)


HOW = ("**How it works**\n1. Open the game with the button below.\n2. Do what it says next to **Try this**. Do it twice.\n"
       "3. Come back here and press **Hand in** next to it. Say what you saw.\n"
       "Can't find it, or don't have it? Press **Hand in** and pick **I couldn't test it**. That's fine.")
NEW_TESTER = 5                # whoever handed in fewer fixes than this sees HOW on the card


def pack_view(uid: int, rows: list, notice: str = "", sid: int = 0) -> cards.CardView:
    """The pack a tester holds: up to 5 fixes, each with its own Hand in button."""
    if not rows:
        return cards.note("Nothing to test", retest.why_nothing(uid, level(uid)))
    c0, i0 = rows[0]
    left = sum(1 for c, _ in rows if c["state"] == "wait")
    where = retest.where(i0, c0)
    intro = ["This was broken. Does it work now?" if len(rows) == 1 else "These were broken. Do they work now?",
             f"Play the **{where}** and try {'it' if len(rows) == 1 else 'each one'} twice."]
    link = retest.game_link(where)
    parts = [cards.small(notice) if notice else None,
             cards.title(f"Test {'this fix' if len(rows) == 1 else f'these {len(rows)} fixes'}", "\n".join(intro)),
             cards.text(HOW if link else HOW.replace("the button below", "Roblox")) if retest.tested_by(uid) < NEW_TESTER else None,
             cards.row(discord.ui.Button(label=f"Open the {where}", url=link)) if link else None]
    for room in (320, 160, 0):                                  # Discord takes 4000 characters a card: the steps always stay
        texts = [task_text(c, item, n if len(rows) > 1 else 0, room) for n, (c, item) in enumerate(rows, 1)]
        if sum(map(len, texts)) <= 3200:
            break
    for text, (c, item) in zip(texts, rows):
        parts.append(cards.divider())
        parts.append(discord.ui.Section(text, accessory=TaskButton("do", item["id"], sid)) if c["state"] == "wait"
                     else cards.text(text))
    parts += [cards.divider(), cards.row(TaskButton("stop", 0, sid)),
              cards.small(f"{left} left. A Senior signs what you hand in.")]
    return cards.CardView(cards.container(*parts))


# ---------- buttons + form ----------
class TestButton(discord.ui.DynamicItem[discord.ui.Button], template=r"asbot:rtb:next:(?P<sid>\d+)"):
    """**Test fixes**: on the test board (sid 0) and in a live session's roll-call thread."""

    def __init__(self, sid: int = 0):
        super().__init__(discord.ui.Button(label="Test fixes", style=discord.ButtonStyle.primary,
                                           custom_id=f"asbot:rtb:next:{sid}"))
        self.sid = sid

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["sid"]))

    async def callback(self, interaction: discord.Interaction):
        cog: Retest = interaction.client.get_cog("Retest")
        await cog.start(interaction, self.sid)


class PickSelect(discord.ui.DynamicItem[discord.ui.Select], template=r"asbot:rtp"):
    """The old menu on the test board (one certain fix). Only old cards still have it."""

    def __init__(self, options: list[discord.SelectOption] | None = None):
        super().__init__(discord.ui.Select(custom_id="asbot:rtp", placeholder="Or pick which fix to test",
                                           options=options or [discord.SelectOption(label="Nothing waits", value="0")]))

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls()

    async def callback(self, interaction: discord.Interaction):
        cog: Retest = interaction.client.get_cog("Retest")
        await cog.start(interaction, 0, only=int((self.item.values or ["0"])[0]) or None)


class TaskButton(discord.ui.DynamicItem[discord.ui.Button],
                 template=r"asbot:rtk:(?P<act>do|stop|pass|fail|skip):(?P<id>\d+):(?P<sid>\d+)"):
    """**Hand in** next to each fix, **Stop here** under the pack. (pass, fail and skip are on old cards only.)"""

    def __init__(self, act: str, iid: int, sid: int = 0):
        act = {"pass": "do", "fail": "do", "skip": "stop"}.get(act, act)
        label, style = {"do": ("Hand in", discord.ButtonStyle.primary),
                        "stop": ("Stop here", discord.ButtonStyle.secondary)}[act]
        super().__init__(discord.ui.Button(label=label, style=style, custom_id=f"asbot:rtk:{act}:{iid}:{sid}"))
        self.act, self.iid, self.sid = act, iid, sid

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["act"], int(match["id"]), int(match["sid"]))

    async def callback(self, interaction: discord.Interaction):
        cog: Retest = interaction.client.get_cog("Retest")
        uid = interaction.user.id
        if self.act == "stop":
            return await cog.stop(interaction)
        item = dv.get(self.iid)
        no = retest.block(item, uid, level(uid))
        if no:
            return await cog.show_pack(interaction, uid, no)
        await interaction.response.send_modal(ResultModal(cog, item, None, self.sid, uid=uid))


class LinkModal(discord.ui.Modal, title="The test game"):
    """Kian or Dalz, once: where the test game is. Testers get it as a button."""

    def __init__(self):
        super().__init__(timeout=1800)
        self.link = discord.ui.TextInput(max_length=200, placeholder="https://www.roblox.com/games/123456789")
        self.add_item(discord.ui.Label(text="The link of the test game", component=self.link,
                                       description="From its page on Roblox. Only people you let in can open it."))

    async def on_submit(self, interaction: discord.Interaction):
        await cards.wait(interaction)
        ok = retest.set_test_link(str(self.link))
        await interaction.client.get_cog("Desk").open(interaction, "Saved. Testers have a button to the game now." if ok else
                                                      "That is no game link. Copy it from the page of the game on Roblox.")


class ResultModal(discord.ui.Modal):
    """One result. `passed` is already known on a QA bug card (card=False); else the tester picks it here."""

    def __init__(self, cog: "Retest", item, passed: bool | None, sid: int = 0, card: bool = True, uid: int = 0):
        super().__init__(title="Hand in" if passed is None else RESULTS["pass" if passed else "fail"], timeout=1800)
        self.cog, self.iid, self.passed, self.sid, self.card = cog, item["id"], passed, sid, card
        self.pick = None
        if passed is None:
            self.pick = discord.ui.RadioGroup(options=[discord.RadioGroupOption(label=v, value=k, description=MEANS[k])
                                                       for k, v in RESULTS.items()])
            self.add_item(discord.ui.Label(text="Does it work?", description=item["title"][:100], component=self.pick))
        mine = [d for d in staffprofile.get(uid)["devices"] if d in retest.DEVICES] if uid else []
        self.device = discord.ui.Select(options=[discord.SelectOption(label=d, default=len(mine) == 1 and d == mine[0])
                                                 for d in retest.DEVICES])
        self.add_item(discord.ui.Label(text="What did you play on?", component=self.device))
        self.note = discord.ui.TextInput(min_length=10, max_length=300, style=discord.TextStyle.paragraph,
                                         placeholder="Pushed back at gate 4 twice. The tug came loose both times.")
        self.add_item(discord.ui.Label(text="What did you do, and what did you see?", component=self.note))
        self.proof = discord.ui.FileUpload(required=False, max_values=2)
        self.add_item(discord.ui.Label(text="Picture or clip (if you have one)", component=self.proof))

    async def on_submit(self, interaction: discord.Interaction):
        what = self.pick.value if self.pick is not None else ("pass" if self.passed else "fail")
        await interaction.response.defer()
        if what == "cant":
            return await self.cog.cant(interaction, self.iid)
        files = []
        for a in list(self.proof.values or [])[:2]:
            try:
                if a.size <= FILE_BYTES:
                    files.append(await a.to_file())
            except (discord.HTTPException, AttributeError) as e:
                log.warning("fix test file: %s", e)
        device = (self.device.values or [""])[0]
        err = await self.cog.verdict(self.iid, interaction.user, what == "pass", str(self.note), device, files,
                                     self.sid or None, strict=self.card)
        if not self.card:           # pressed on a QA bug card
            return await interaction.followup.send(err or f"Saved. {signer(interaction.user.id)} signs it now.", ephemeral=True)
        await self.cog.after_hand_in(interaction, self.iid, err)


# ---------- the cog ----------
class Retest(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        retest.tables()
        bot.add_dynamic_items(TestButton, PickSelect, TaskButton)
        self.dirty = True
        self.loop.start()
        self.menu = app_commands.ContextMenu(name="Make tester", callback=self.make_tester)
        self.menu.default_permissions = discord.Permissions(administrator=True)
        bot.tree.add_command(self.menu)

    def cog_unload(self):
        self.loop.cancel()
        self.bot.tree.remove_command(self.menu.name, type=self.menu.type)

    async def make_tester(self, it: discord.Interaction, member: discord.Member) -> None:
        """Right click on somebody in the main server, Apps: a tester without training. The bot tells them the rest."""
        from . import hq as hqmod
        await it.response.defer(ephemeral=True)
        hq, s = self.bot.get_cog("HQ"), crew.get(member.id)
        said = (crew.can_seat(it.user.id, hqmod.is_boss(it.user.id), "qa", "junior") or
                ("They are on staff already." if s and s.status in ("active", "paused") else None) or
                ("Staff HQ is off right now." if hq is None else None) or
                await hq.set_seat(it.user, member, "qa", "junior", "A tester for a while", temp=True))
        await it.followup.send(said, ephemeral=True, allowed_mentions=NONE)

    def mark(self) -> None:
        """Something changed: redraw the board in ~1.5 s (the loop is only the backup)."""
        self.dirty = True
        cards.soon(BOARD, self.post_board)
        card = self.bot.get_cog("NextUpdate")
        if card is not None:
            card.mark()

    def hq(self) -> discord.Guild | None:
        return self.bot.get_guild(hq_id()) if hq_id() else None

    def room(self):
        """#test-board; until the layout has that channel, the card lives in #test-sessions."""
        g = self.hq()
        return (channel(g, "test_board") or channel(g, "test_sessions")) if g else None

    async def go_testlink(self, it: discord.Interaction, arg: str) -> None:
        await it.response.send_modal(LinkModal())

    async def go_roblox(self, it: discord.Interaction, arg: str) -> None:
        """A tester whose Roblox name we don't know: the same linking as in the main server."""
        from .verify import ask_link
        await ask_link(it)

    # ---------- the private pack card ----------
    async def start(self, it: discord.Interaction, sid: int = 0, only: int | None = None, notice: str = "") -> None:
        """**Test fixes** (board, My Desk, a session): the pack they hold, else a new one."""
        uid = it.user.id
        if level(uid) < 1:
            return await it.response.send_message("Testing fixes is for Quality Assurance.", ephemeral=True)
        if not retest.take_pack(uid, level(uid), only, sid or None):
            desk = self.bot.get_cog("Desk")
            if desk is not None and cards.in_place(it):
                return await desk.open(it, retest.why_nothing(uid, level(uid)))
        self.mark()
        await self.show_pack(it, uid, notice, sid)

    async def show_pack(self, it: discord.Interaction, uid: int, notice: str = "", sid: int = 0) -> None:
        mine = retest.held(uid)
        rows = [x for x in retest.pack_of(uid, mine[0][0]["pack"]) if x[0]["state"] in ("wait", "tested")] \
            if mine and mine[0][0]["pack"] else mine
        await cards.show(it, pack_view(uid, rows or mine, notice, sid))

    async def after_hand_in(self, it: discord.Interaction, iid: int, err: str | None) -> None:
        """Handed in: the same card with this one ticked, or My Desk when the pack is done."""
        uid = it.user.id
        if retest.held(uid):
            return await self.show_pack(it, uid, err or f"Saved. {signer(uid)} signs it.")
        desk = self.bot.get_cog("Desk")
        done = err or f"Handed in. {signer(uid)} signs it now."
        if desk is not None:
            return await desk.open(it, done)
        await cards.show(it, pack_view(uid, [], done))

    async def cant(self, it: discord.Interaction, iid: int) -> None:
        uid = it.user.id
        retest.cant(iid, uid)
        self.mark()
        await self.after_hand_in(it, iid, "OK, someone else tries that one.")

    async def stop(self, it: discord.Interaction) -> None:
        """**Stop here**: what is left goes back on the board, what they handed in counts."""
        uid = it.user.id
        mine = retest.held(uid)
        retest.let_go(uid)
        self.mark()
        desk = self.bot.get_cog("Desk")
        if desk is not None:
            return await desk.open(it, "The rest is back on the board." if mine else "")
        await cards.show(it, pack_view(uid, []))

    async def ask(self, interaction: discord.Interaction, item, passed: bool) -> None:
        """**Fixed for me** / **Still broken** on a QA bug card: the same result form as on the test board."""
        no = retest.block(item, interaction.user.id, level(interaction.user.id), strict=False)
        if no:
            return await interaction.response.send_message(no, ephemeral=True)
        await interaction.response.send_modal(ResultModal(self, item, passed, card=False, uid=interaction.user.id))

    # ---------- a result ----------
    async def verdict(self, item_id: int, user: discord.abc.User, passed: bool, note: str = "", device: str = "",
                      files=(), session_id: int | None = None, strict: bool = True) -> str | None:
        """What a tester saw: saved, and it waits for a Senior's signature. Returns why not, or None when saved."""
        uid = user.id
        item = dv.get(item_id)
        no = retest.block(item, uid, level(uid), strict)
        if no:
            return no
        c = retest.record(item_id, uid, passed, note, device, session_id)
        crew.work(uid, "tested", f"retest:{c['id']}")
        if c["pack"]:               # one tested fix and the pack is a finished task, also when they never come back for the rest
            crew.work(uid, "fix_pack", f"pack:{c['pack']}")
        if files and item["thread_id"]:
            await self.post_files(item, uid, files)
        on = f" ({c['device']})" if c["device"] else ""
        words = f"\n> {c['note']}" if c["note"] else ""
        signoff.add("fix", f"check:{c['id']}", uid, item["title"], f"**{RESULTS[c['result']]}**{on}{words}", team="qa",
                    extra={"check": c["id"], "item": item_id, "work": [f"retest:{c['id']}"],
                           "task": f"pack:{c['pack']}" if c["pack"] else f"retest:{c['id']}"})
        self.mark()
        if session_id:
            await self.session_card(session_id)
        return None

    async def signed_fix(self, row, by: int) -> str | None:
        """A Senior signed (cogs/signoff.py): now everything that hangs on it follows."""
        info = signoff.data(row)
        item_id, uid = info["item"], row["maker"]
        item = dv.get(item_id)
        c = retest.finish(info["check"], by)
        if item is None or c is None:
            return None
        passed = c["state"] == "pass"
        fixer = retest.fixed_by(item)
        dd, qc = self.bot.get_cog("DevDesk"), self.bot.get_cog("QA")
        bugs = [b["id"] for b in qa.by_dev_item(item_id) if b["state"] == "fixed"]
        for bid in bugs:
            qa.verify(bid, uid, passed)
        if not passed:              # back to whoever works on it; nobody does = back to New
            before = signoff.last_signed("fix", item_id, row["id"])
            if before is not None and (retest.get(signoff.data(before)["check"]) or {"state": ""})["state"] == "pass":
                signoff.mark_wrong("fix", before["ref"])     # it was signed as working, and it isn't
            dv.set_status(item_id, "doing" if item["owner"] else "new", uid, f"QA: still broken. {c['note']}"[:300])
            if dd is not None and not item["thread_id"]:
                await dd.post_item(item_id)      # an old bug checked from the QA side gets its post now
        if dd is not None:
            await dd.changed(item_id)
        for bid in bugs:
            if qc is not None:
                await qc.after_verify(bid, uid, passed, relay=False)
        await self.tell_devs(dv.get(item_id), c, fixer)
        if c["session_id"]:
            await self.session_card(c["session_id"])
        self.mark()
        return None

    async def back_fix(self, row, by: int, reason: str) -> str | None:
        """Sent back: the same tester has it again. It was empty or fake: somebody else tests it."""
        cid = signoff.data(row)["check"]
        pack = (retest.get(cid) or {"pack": None})["pack"]
        gone = not db.one("SELECT 1 FROM hq_work WHERE ref=?", f"retest:{cid}")
        retest.again(cid, None if gone else row["maker"])
        if gone and pack and not retest.pack_counts(row["maker"], pack):
            crew.unwork(f"pack:{pack}", gone=True)        # nothing real is left of that pack
        self.mark()
        return None

    async def session_card(self, sid: int) -> None:
        sess = self.bot.get_cog("QASessions")
        if sess is not None:
            await sess.refresh(sid)

    async def post_files(self, item, uid: int, files) -> None:
        try:
            th = self.bot.get_channel(item["thread_id"]) or await self.bot.fetch_channel(item["thread_id"])
            await th.send(f"From <@{uid}>, who is testing this fix:", files=list(files), allowed_mentions=NONE)
        except discord.HTTPException as e:
            log.warning("fix test files %s: %s", item["id"], e)

    async def tell_devs(self, item, c, fixer: int | None) -> None:
        """A line in the item's post. Still broken: one DM to whoever fixed it."""
        on = f" on {c['device']}" if c["device"] else ""
        quote = f"\n> {c['note']}" if c["note"] else ""
        signed = f" Signed by <@{c['signed_by']}>." if c["signed_by"] else ""
        if c["state"] == "pass":
            text = f"**It works.** <@{c['by_id']}> tested it{on}.{signed}{quote}"
        else:
            text = f"**Still broken.** <@{c['by_id']}> tested it{on}.{signed}{quote}\nBack in **{dv.STATUSES[item['status']]}**."
        if item["thread_id"]:
            try:
                th = self.bot.get_channel(item["thread_id"]) or await self.bot.fetch_channel(item["thread_id"])
                await th.send(text, allowed_mentions=NONE)
            except discord.HTTPException as e:
                log.warning("fix test note %s: %s", item["id"], e)
        if c["state"] != "fail" or not fixer or fixer == c["by_id"]:
            return
        g = self.hq()
        link = f"https://discord.com/channels/{g.id}/{item['thread_id']}" if g and item["thread_id"] else ""
        try:
            dev = self.bot.get_user(fixer) or await self.bot.fetch_user(fixer)
            await dev.send(view=cards.note("Still broken", f"**{item['title'][:120]}**\n{names.who(c['by_id'])} tested it{on}:{quote}\n"
                                                           f"It's back in **{dv.STATUSES[item['status']]}**.",
                                           *([discord.ui.Button(label="Open it", url=link)] if link else []),
                                           small_line=dv.code(item["id"])))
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
