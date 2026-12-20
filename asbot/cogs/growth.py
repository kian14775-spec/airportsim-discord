"""Training and the way up, the Discord side (the rules: asbot/training.py and asbot/growth.py).

A Trainee never gets a list of duties. My Desk shows one step: read, watch your buddy, do it yourself, the last steps of
the department, the quiz. Each step opens here as one private card.
Every yes comes from somebody's sign list (cogs/signoff.py): the buddy, then the Head. After it the bot does the rest:
the new title, the roles and a card in #staff-news.
Also here: the test to become Senior."""
from __future__ import annotations

import logging

import discord
from discord.ext import commands, tasks

from .. import cards, crew, db, growth as gr, handbook, hqguide, names, signoff, training as tr
from ..core import guarded, switch
from ..guide import short
from . import hq as hqmod

log = logging.getLogger(__name__)


def go(*a, **k):
    from .desk import GoButton
    return GoButton(*a, **k)


def name(uid: int) -> str:
    return names.plain(uid)


def read_pages(team: str) -> list[int]:
    """What a new Trainee reads before the first task (`first: true` in config/handbook.yaml): the one rule, the pages of
    their department, and how to stay safe. The other pages are there when they need them."""
    chs = handbook.chapters()
    out = [handbook.index("two_names"), *handbook.of_book(team), handbook.index("stay_safe")]
    return [i for i in out if i is not None and chs[i].get("first")]


class StepModal(discord.ui.Modal, title="I did it"):
    """One of the department's own steps: one or two lines, so the buddy knows what to look at."""

    def __init__(self, idx: int, text: str):
        super().__init__(timeout=1800)
        self.idx = idx
        self.did = discord.ui.TextInput(style=discord.TextStyle.paragraph, min_length=10, max_length=700,
                                        placeholder="What did you do? A link is fine too.")
        self.add_item(discord.ui.Label(text="Tell us about it", description=text[:100], component=self.did))

    async def on_submit(self, interaction: discord.Interaction):
        await cards.wait(interaction)
        await interaction.client.get_cog("Growth").step_done(interaction, self.idx, str(self.did))


class OldGrowthButton(discord.ui.DynamicItem[discord.ui.Button], template=r"asbot:(?P<what>train|promo|sotw):(?P<rest>.+)"):
    """On training and promotion cards from before My Desk had one button. They open the desk."""

    def __init__(self, what: str, rest: str):
        super().__init__(discord.ui.Button(label="Start", custom_id=f"asbot:{what}:{rest}"[:100]))

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["what"], match["rest"])

    async def callback(self, interaction: discord.Interaction):
        await interaction.client.get_cog("Desk").go(interaction, "desk")


class Growth(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        tr.tables()
        bot.add_dynamic_items(OldGrowthButton)
        self.loop.start()

    def cog_unload(self):
        self.loop.cancel()

    async def dm(self, uid: int, **kw):
        c = self.bot.get_cog("HQ")
        return await c.dm(uid, **kw) if c else None

    async def log(self, text: str) -> None:
        c = self.bot.get_cog("HQ")
        if c:
            await c.hq_log(text)

    async def desk(self, it: discord.Interaction, notice: str = "") -> None:
        await self.bot.get_cog("Desk").open(it, notice)

    # ---------------------------------------------------------------- the start and the end
    async def start_training(self, uid: int, team: str) -> None:
        """A new Trainee: a buddy, and 14 days."""
        seats = crew.all_seats()
        s = seats.get(uid)
        buddy = tr.pick_buddy(team, s.tz_min if s else 0, seats, tr.load(), tr.settings()["buddy_max"], uid)
        tr.start(uid, team, buddy)
        if buddy:
            await self.tell_buddy(uid, buddy)
        await self.log(f"Training started: <@{uid}>" + (f" · Buddy: <@{buddy}>" if buddy else " · No buddy free yet"))

    async def tell_buddy(self, uid: int, buddy: int) -> None:
        await self.dm(buddy, view=cards.note("You have a Trainee", hqmod.hq_links(
            f"**{name(uid)}** is new, and you are their buddy.\nSay hi in {{#crew_room}}. Your desk tells you when they need you."),
            go("desk", label="Start")))

    def stop_training(self, uid: int, why: str) -> None:
        """Called when the seat changes. Only a training that still runs stops."""
        if tr.running(uid) is not None:
            tr.stop(uid, why)
            for kind, ref in (("ready", f"ready:{uid}"), ("step_two", f"step_two:{uid}"), ("quiet", f"late:{uid}")):
                signoff.drop(kind, ref)

    # ---------------------------------------------------------------- one step at a time
    async def step(self, it: discord.Interaction, part: str = "") -> None:
        r = tr.running(it.user.id)
        if r is None:
            return await self.desk(it, "Your training is done.")
        if part == "read":
            return await self.go_page(it, "0")
        if part == "watch":
            return await cards.show(it, self.watch_view(r))
        if part == "quiz" and tr.quiz_of(r):
            return await self.go_quiz(it, "-")
        idx = tr.next_step(r)
        if part == "steps" and idx is not None:
            text = tr.steps_of(r)[idx]
            return await cards.show(it, cards.note(
                text, f"Do it, then press **I did it**. {self.looks('step', r)} looks at it.", go("stepped", idx, label="I did it", main=True),
                go("desk", label="Back"), small_line=f"Step {idx + 1} of {len(tr.steps_of(r))}"))
        await self.desk(it)

    async def go_page(self, it: discord.Interaction, arg: str) -> None:
        s = crew.get(it.user.id)
        pages = read_pages(s.team) if s and s.team else []
        if not pages:
            tr.mark_guide(it.user.id)
            return await self.desk(it)
        i = max(0, min(int(arg), len(pages) - 1))
        c = handbook.chapters()[pages[i]]
        last = i == len(pages) - 1
        main = go("got", label="Got it", main=True) if last else go("page", i + 1, label="Next", main=True)
        side = go("page", i - 1, label="Back") if i else go("desk", label="Later")
        await cards.show(it, cards.CardView(cards.container(
            cards.title(c["title"], c.get("what")),
            *[cards.section(h, hqguide.links(b, hq_id())) for h, b in c.get("sections") or []],
            cards.row(main, side), cards.small(f"Page {i + 1} of {len(pages)}")), timeout=900))

    async def go_got(self, it: discord.Interaction, arg: str) -> None:
        uid = it.user.id
        await cards.wait(it)
        new = tr.mark_guide(uid)
        if new:
            crew.work(uid, "training", f"train:{uid}:read")
            await self.check_ready(uid)
        await self.desk(it, "Good. Now you know how it works." if new else "")

    @staticmethod
    def looks(kind: str, r) -> str:
        """Who says yes to it, in words: their buddy, or whoever is there."""
        return signoff.looks(kind, r["user_id"], r["team"], r["buddy_id"])

    def watch_view(self, r) -> cards.CardView:
        b = r["buddy_id"]
        return cards.note("Watch your buddy do a task" if b else "Watch somebody do a task", hqmod.hq_links(
            (f"1. Write to your buddy, <@{b}>, in {{#crew_room}}. Pick a time together.\n" if b else
             "1. Write in {#crew_room} that you want to watch a task. Somebody in your department shows you one.\n")
            + "2. They do one real task and write down what they do.\n3. Ask everything you want to know."),
            go("watched", label="I watched one", main=True), go("desk", label="Back"),
            small_line="All in writing. Staff work is never a call.")

    async def go_watched(self, it: discord.Interaction, arg: str) -> None:
        uid = it.user.id
        await cards.wait(it)
        r = tr.running(uid)
        if r is None:
            return await self.desk(it)
        nxt = tr.next_part(r)
        if nxt is None or nxt[0] != "watch":
            return await self.desk(it, "That part is done.")
        signoff.add("watch", f"watch:{uid}:{int(db.now() * 1000)}", uid, f"{name(uid)} watched {'you' if r['buddy_id'] else 'somebody'} "
                    "do a task", "", team=r["team"], buddy=r["buddy_id"])
        await self.desk(it, f"Saved. {self.looks('watch', r)} says yes to it.")

    async def go_stepped(self, it: discord.Interaction, arg: str) -> None:
        r = tr.running(it.user.id)
        steps = tr.steps_of(r) if r is not None else []
        if int(arg) >= len(steps):
            return await self.desk(it)
        await it.response.send_modal(StepModal(int(arg), steps[int(arg)]))

    async def step_done(self, it: discord.Interaction, idx: int, text: str) -> None:
        uid = it.user.id
        r = tr.running(uid)
        steps = tr.steps_of(r) if r is not None else []
        if idx >= len(steps) or idx in tr.ticks_of(r):
            return await self.desk(it, "That one is done already.")
        signoff.add("step", f"step:{uid}:{idx}", uid, steps[idx], "\n".join("> " + x for x in text.splitlines() if x.strip()),
                    team=r["team"], buddy=r["buddy_id"], extra={"idx": idx})
        crew.work(uid, "training", f"train:{uid}:step:{idx}")
        await self.desk(it, f"Handed in. {self.looks('step', r)} looks at it.")

    # ---------------------------------------------------------------- the quiz: one question at a time
    async def go_quiz(self, it: discord.Interaction, arg: str) -> None:
        """The answers so far ride in the button, so nothing is lost when the bot restarts."""
        uid = it.user.id
        r = tr.running(uid)
        q = tr.quiz_of(r) if r is not None else {}
        qs = q.get("questions") or []
        if not qs:
            return await self.desk(it)
        said = [int(x) for x in arg.split(".") if x.isdigit()]
        if len(said) < len(qs):
            item = qs[len(said)]
            rows = [cards.row(go("quiz", ".".join(map(str, [*said, n])), label=str(o)[:80]))
                    for n, o in enumerate(item.get("opts") or [])]
            return await cards.show(it, cards.CardView(cards.container(
                cards.title(item.get("q", "")), *rows, cards.small(f"Question {len(said) + 1} of {len(qs)}")), timeout=900))
        await cards.wait(it)
        score = tr.quiz_score(r, said)
        if tr.save_quiz(uid, score):
            crew.work(uid, "training", f"train:{uid}:quiz")
            await self.check_ready(uid)
            return await self.desk(it, f"**{score}%. Passed.** Well done.")
        await cards.show(it, cards.note("Not yet", f"You have **{score}%**. You need **{int(q.get('pass', 80))}%**.\n"
                                        "Read the pages once more, then try again.", go("page", 0, label="Read again", main=True),
                                        go("quiz", "-", label="Try again"), go("desk", label="Later")))

    # ---------------------------------------------------------------- the buddy
    async def show_one(self, it: discord.Interaction, uid: int) -> None:
        r = tr.running(uid)
        if r is None or r["buddy_id"] != it.user.id:
            return await self.desk(it, "They don't need that any more.")
        n = len(tr.jl(r["shadow"]))
        await cards.show(it, cards.note(f"Show {name(uid)} a task", hqmod.hq_links(
            f"1. Write to <@{uid}> in {{#crew_room}}. Pick a time together.\n2. Do one real task, and write down what you do "
            "and why.\n3. They press **I watched one**. Then you say yes."),
            go("said", f"{uid}.{n}", label="I wrote to them", main=True), go("desk", label="Back"),
            small_line="All in writing. Staff work is never a call."))

    async def go_said(self, it: discord.Interaction, arg: str) -> None:
        uid, _, n = arg.partition(".")
        db.kv_set(f"buddy_said:{it.user.id}:{uid}:{n}", db.now())
        await self.desk(it, "Thank you. They press a button when they watched you.")

    async def signed_watch(self, row, by: int) -> str | None:
        uid = row["maker"]
        tr.add_task(uid, "watch", by, row["ref"])
        crew.work(by, "buddy", row["ref"])
        await self.check_ready(uid)
        return None

    async def signed_step(self, row, by: int) -> str | None:
        uid = row["maker"]
        tr.tick_step(uid, int(signoff.data(row).get("idx", -1)), by)
        crew.work(by, "buddy", row["ref"])
        await self.check_ready(uid)
        return None

    async def task_signed(self, row, by: int) -> None:
        """Somebody signed something a Trainee made (cogs/signoff.py): one of their first 3 tasks."""
        uid = row["maker"]
        if row["kind"] in tr.SOLO and tr.running(uid) is not None:
            tr.add_task(uid, "solo", by, tr.task_ref(row))
            await self.check_ready(uid)

    # ---------------------------------------------------------------- ready
    async def check_ready(self, uid: int) -> None:
        r = tr.running(uid)
        if not tr.ready_to_ask(r):
            return
        signoff.add("ready", f"ready:{uid}", uid, f"{name(uid)} finished the whole list", "\n".join(tr.lines(r)[:-1]), team=r["team"],
                    buddy=r["buddy_id"])

    async def signed_ready(self, row, by: int) -> str | None:
        uid = row["maker"]
        r = tr.running(uid)
        if r is None:
            return "Their training is over already."
        tr.mark_ready(uid, by)
        signoff.add("step_two", f"step_two:{uid}", by, name(uid), f"{name(by)} is their buddy and says: ready.\n" + "\n".join(tr.lines(tr.get(uid))[:-1]),
                    team=r["team"], about=uid)
        return "Thank you. Now their Head signs it too."

    async def back_ready(self, row, by: int, reason: str) -> str | None:
        await self.more(row["maker"], by, reason)
        return "OK. They get 2 more tasks with you, and a week more."

    async def signed_step_two(self, row, by: int) -> str | None:
        """The Head signed: they work alone from now on."""
        uid = row["about"]
        r = tr.running(uid)
        if r is None:
            return "Their training is over already."
        tr.finish(uid)
        msg = await self.bot.get_cog("HQ").set_seat(discord.Object(id=by), discord.Object(id=uid), r["team"], "junior",
                                                    "their training is done")
        s = crew.get(uid)
        if s is None or s.rank != "junior":            # the seat could not change: their training goes on
            db.run("UPDATE hq_training SET state='on', ended=NULL WHERE user_id=?", uid)
            return msg
        if r["buddy_id"]:
            db.kv_set(f"mentor:{r['buddy_id']}", 1)     # the stamp on the buddy's staff card
            crew.work(r["buddy_id"], "buddy", f"grad:{uid}")
        return f"Signed. {name(uid)} is {crew.title(r['team'], 'junior', hqmod.teams())} now."

    async def back_step_two(self, row, by: int, reason: str) -> str | None:
        await self.more(row["about"], by, reason)
        return None

    async def more(self, uid: int, by: int, reason: str) -> None:
        n = tr.more_time(uid)
        if n:
            why = f"\n> {reason}" if reason else ""
            await self.dm(uid, view=cards.note("Almost there", f"**{n}** more tasks with your buddy first, and a week more to do "
                                               f"them.{why}", go("desk", label="Start")))

    # ---------------------------------------------------------------- the clock
    async def new_buddy(self, uid: int, old: int | None, seats: dict, why: str) -> bool:
        r = tr.running(uid)
        s = seats.get(uid)
        if r is None or s is None:
            return False
        b = tr.pick_buddy(r["team"], s.tz_min, seats, tr.load(), tr.settings()["buddy_max"], uid, (old,) if old else ())
        if b is None or b == old:
            return False
        tr.set_buddy(uid, b)
        signoff.new_buddy(uid, b)
        await self.tell_buddy(uid, b)
        await self.dm(uid, view=cards.note("You have a new buddy" if old else "You have a buddy", hqmod.hq_links(
            f"**{name(b)}** helps you from now on. Say hi in {{#crew_room}}."), go("desk", label="Start")))
        await self.log(f"New buddy for <@{uid}>: <@{b}> · {why}")
        return True

    async def training_clock(self, now: float | None = None) -> None:
        now = now or db.now()
        seats = crew.all_seats()
        quiet = dict(tr.quiet_buddies(now))
        for r in tr.active():
            uid, b = r["user_id"], r["buddy_id"]
            here = seats.get(b) if b else None
            gone = bool(b) and (here is None or here.status != "active" or here.team != r["team"])
            if b is None or gone or uid in quiet or crew.on_leave_now(b, crew._day(now)):
                await self.new_buddy(uid, b, seats, "no buddy yet" if b is None else "the old one left" if gone else "the old one is quiet or away")
        for uid, what in tr.due(now):
            r = tr.running(uid)
            if r is None:
                continue
            if what == "extend":
                await self.dm(uid, view=cards.note("7 more days", "Your training isn't finished yet, and that's fine. You have until "
                                                   f"<t:{int(r['due'])}:D>.", go("desk", label="Start")))
            else:
                signoff.add("quiet", f"late:{uid}", 0, name(uid), "Their training isn't done after 3 weeks.\n" + "\n".join(tr.lines(r)),
                            team=r["team"], about=uid, extra={"what": "A training that takes long", "why": "training"})

    @tasks.loop(minutes=30)
    @guarded
    async def loop(self):
        if switch("crew_work"):
            await self.training_clock()

    @loop.before_loop
    async def _ready(self):
        await self.bot.wait_until_ready()

    # ---------------------------------------------------------------- the test to become Senior
    async def pen(self, it: discord.Interaction, arg: str = "-") -> None:
        uid = it.user.id
        t = gr.test_of(uid)
        running = bool(t.get("cases")) and len(t.get("answers", [])) < len(t["cases"])
        if arg[:1].isdigit():
            t = gr.answer(uid, int(arg[:-1]), gr.SIGNED if arg[-1] == "s" else gr.BACK)
        elif not gr.can_try(uid) and not running:
            return await self.desk(it, "That isn't open for you right now.")
        elif arg == "go" or running:
            t = gr.start_test(uid)
            if t is None:                              # not enough old cases yet: Kian or Dalz talks with them
                await cards.wait(it)
                self.ask_senior(uid, "There are not enough old cases for the test yet, so talk with them first.")
                return await self.desk(it, "There is no test yet. Kian or Dalz looks at it and writes to you.")
        else:
            return await cards.show(it, cards.note(
                "Become a Senior", f"A Senior signs the work of others. So here are {gr.settings()['cases']} old pieces of work.\n"
                "Some of them were not good enough. Find those.", go("pen", "go", label="Start", main=True), go("desk", label="Later"),
                small_line="You can stop and go on later."))
        n, done = len(t.get("cases") or []), len(t.get("answers") or [])
        if done < n:
            return await cards.show(it, self.case_view(t, done))
        if not n or t.get("passed") is not None:
            return await self.desk(it)
        await cards.wait(it)
        if gr.finish_test(uid):
            found, bad, _ = gr.result(t)
            self.ask_senior(uid, f"The test: found {found} of {bad} wrong ones.")
            return await self.desk(it, "**Passed.** You found them all. Now Kian or Dalz signs.")
        await cards.show(it, self.missed_view(gr.test_of(uid)))

    @staticmethod
    def case_view(t: dict, i: int) -> cards.CardView:
        c = t["cases"][i]
        return cards.CardView(cards.container(
            cards.title("Would you sign this?", c["title"] or None), cards.text(c["body"]),
            cards.row(go("pen", f"{i}s", label="Sign"), go("pen", f"{i}b", label="Send back")),
            cards.small(f"Case {i + 1} of {len(t['cases'])}")), timeout=900)

    @staticmethod
    def missed_view(t: dict) -> cards.CardView:
        found, bad, over = gr.result(t)
        rows = []
        for c, a in zip(t["cases"], t["answers"]):
            if c["right"] != a:
                head = c["title"] or short(c["body"], 160)
                rows.append(cards.text(f"**{head}**\n" + ("This one had to go back: " if c["right"] == gr.BACK else "This one was fine: ")
                                       + c["why"]))
        head = f"You found {found} of {bad} wrong ones." + (f" And you sent back {over} good ones." if over > 1 else "")
        return cards.CardView(cards.container(
            cards.title("Not this time", head), *rows[:5], cards.row(go("desk", label="Back")),
            cards.small(f"You can try again <t:{int(t['wait_until'])}:R>, with other ones.")), timeout=900)

    @staticmethod
    def ask_senior(uid: int, line: str) -> None:
        s = crew.get(uid)
        signoff.add("new_senior", f"new_senior:{uid}", uid, name(uid), f"{gr.record(uid)}\n{line}", team=s.team if s else None)

    async def signed_new_senior(self, row, by: int) -> str | None:
        uid = row["maker"]
        s = crew.get(uid)
        if s is None or s.status != "active" or s.rank != "junior":
            return "Their seat changed already."
        return await self.bot.get_cog("HQ").set_seat(discord.Object(id=by), discord.Object(id=uid), s.team, "senior", "passed the test")

    async def back_new_senior(self, row, by: int, reason: str) -> str | None:
        uid = row["maker"]
        gr.not_yet(uid)
        await self.dm(uid, view=cards.note("Not yet", f"{name(by)} says:\n> {reason}\nYou can try again in 4 weeks. Keep going.",
                                           go("desk", label="Start")))
        return None


def hq_id() -> int | None:
    g = hqmod.conf().get("guild_id")
    return int(g) if g else None


async def setup(bot):
    if hq_id():
        await bot.add_cog(Growth(bot))
