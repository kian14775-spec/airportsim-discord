"""Tasks, the Discord side (the rules are in asbot/missions.py; My Desk offers them, cogs/desk.py).

One task = one private card: what to do in 3 short lines, and **Hand in**. After that the same card shows the next step.
Who looks at it after that: nobody (small things), a Trainee's buddy, or a Senior / Head (cogs/signoff.py). What happens
after a yes is here: `signed_<kind>` and `back_<kind>`.
Media work gets a post on the media desk, so whoever signs can see it. After the yes the bot puts it in the main server.
Answers in the chat and on ideas count by themselves: Support only has to help."""
from __future__ import annotations

import asyncio
import datetime as dt
import logging
import re

import discord
from discord.ext import commands, tasks

from .. import cards, crew, db, faq, helpcenter as hc, hqguide, missions as ms, names, qa, signoff, training
from ..core import channel, guarded, main_guild_id, switch
from . import hq as hqmod

log = logging.getLogger(__name__)
NONE = discord.AllowedMentions.none()
FILE_BYTES = 10 * 1024 * 1024
def is_on() -> bool:
    return switch("crew_work")


def short(text: str, n: int) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= n else text[:n - 1].rstrip() + "…"


def quote(text: str, n: int = 500) -> str:
    text = (text or "").strip()
    text = text if len(text) <= n else text[:n - 1].rstrip() + "…"
    return "\n".join("> " + x for x in text.splitlines() if x.strip())


def main_text(text: str) -> str:
    """{#chat} in a task -> that channel in the main server."""
    return hqguide.links(text, main_guild_id(), cmds=False)


def go(*a, **k):
    from .desk import GoButton
    return GoButton(*a, **k)


async def got_files(field, most: int = 3) -> list[discord.File]:
    out = []
    for a in list(field.values or [])[:most] if field is not None else []:
        try:
            if a.size <= FILE_BYTES:
                out.append(await a.to_file())
        except (discord.HTTPException, AttributeError) as e:
            log.warning("task file: %s", e)
    return out


class HandModal(discord.ui.Modal, title="Hand in"):
    """The one form of every task: a question, and a link or a picture when the task needs one."""

    def __init__(self, r):
        super().__init__(timeout=3600)
        k = ms.TASKS[r["kind"]]
        self.mid, self.kind = r["id"], k.key
        self.fine = self.what = self.link = self.files = self.where = None
        if k.key in ("round", "new_thing"):
            self.fine = discord.ui.RadioGroup(options=[
                discord.RadioGroupOption(label="Everything works", value="yes"),
                discord.RadioGroupOption(label="Something is wrong", value="no", description="The bot makes a bug report of it.")])
            self.add_item(discord.ui.Label(text="How did it go?", component=self.fine))
        if k.key == "write":
            self.what = discord.ui.TextInput(max_length=90, default=(r["body"] or "")[:90] or None,
                                             placeholder="How do I unlock La Palma?")
            self.add_item(discord.ui.Label(text="The problem, in a few words", component=self.what))
        if k.link:
            self.link = discord.ui.TextInput(max_length=300, placeholder="https://", default=r["link"] if r["proof"] else None)
            self.add_item(discord.ui.Label(text="The link", component=self.link))
        self.text = discord.ui.TextInput(style=discord.TextStyle.paragraph, min_length=10, max_length=1500,
                                         placeholder=k.hint[:100], default=(
                                             r["proof"] or (ms.news_draft(r) if k.key == "news" else ""))[:1500] or None)
        self.add_item(discord.ui.Label(text=k.ask[:45], component=self.text))
        if k.key == "write":
            from .answers import where_pick
            self.where = where_pick(hc.guess_topic(r["body"] or ""))
            self.add_item(self.where)
        if k.files:
            self.files = discord.ui.FileUpload(required=k.files == 2, max_values=3)
            self.add_item(discord.ui.Label(text="Your picture" if k.files == 2 else "Picture or clip, if something is wrong",
                                           component=self.files))

    async def on_submit(self, interaction: discord.Interaction):
        cog: Missions = interaction.client.get_cog("Missions")
        await cards.wait(interaction)
        files = await got_files(self.files)
        await cog.hand_in(interaction, self.mid, str(self.text), str(self.link or ""), files,
                          bad=bool(self.fine and self.fine.value == "no"), what=str(self.what or ""),
                          topic=self.where.component.values[0] if self.where else "")


class BetterModal(discord.ui.Modal, title="Not right any more"):
    """A Help Center answer is old: write it how it should be. A Senior signs it, then it is live."""

    def __init__(self, a: dict, back: int | None = None):
        super().__init__(timeout=1800)
        self.aid, self.back = a["id"], back                   # back = it was sent back (signoffs.id), this is the next try
        self.text = discord.ui.TextInput(style=discord.TextStyle.paragraph, min_length=10, max_length=1500, default=a["text"][:1500])
        self.add_item(discord.ui.Label(text="Write it how it should be", description="Short lines. Check it in the game first.",
                                       component=self.text))

    async def on_submit(self, interaction: discord.Interaction):
        cog: Missions = interaction.client.get_cog("Missions")
        await cards.wait(interaction)
        if self.back:
            signoff.seen(self.back)
        await cog.checked(interaction, self.aid, str(self.text))


class OldTaskButton(discord.ui.DynamicItem[discord.ui.Button], template=r"asbot:(?:mission|media):(?P<act>ok|no|submit):(?P<n>\d+)"):
    """On task cards from before the sign list. They open what replaced them."""

    def __init__(self, act: str, n: int = 0):
        super().__init__(discord.ui.Button(label="Start", custom_id=f"asbot:mission:{act if act != 'submit' else 'ok'}:{n}"))
        self.act = act

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["act"], int(match["n"]))

    async def callback(self, interaction: discord.Interaction):
        await interaction.client.get_cog("Desk").go(interaction, "desk" if self.act == "submit" else "sign")


class Missions(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        ms.tables()
        bot.add_dynamic_items(OldTaskButton)
        self.loop.start()

    def cog_unload(self):
        self.loop.cancel()

    # ---------------------------------------------------------------- servers
    def hq(self) -> discord.Guild | None:
        gid = hqmod.conf().get("guild_id")
        return self.bot.get_guild(int(gid)) if gid else None

    def main(self) -> discord.Guild | None:
        return self.bot.get_guild(self.bot.guild_id)

    async def dm(self, uid: int, **kw):
        c = self.bot.get_cog("HQ")
        return await c.dm(uid, **kw) if c else None

    def dirty(self) -> None:
        desk = self.bot.get_cog("Desk")
        if desk:
            desk.mark_board()

    async def desk(self, it: discord.Interaction, notice: str = "") -> None:
        """Back on My Desk, with one line about what just happened."""
        await self.bot.get_cog("Desk").open(it, notice)

    # ---------------------------------------------------------------- start
    async def start(self, it: discord.Interaction, key: str, ref: str = "") -> None:
        """**Start** on My Desk."""
        own = getattr(self, f"open_{key}", None)
        if own is not None:
            return await own(it)
        r, no = ms.start(it.user.id, key, ref)
        if r is None:
            return await self.desk(it, no)
        self.dirty()
        await self.show(it, r)

    async def show_held(self, it: discord.Interaction, mid: int) -> None:
        """Something they started: the same card again."""
        r = ms.get(mid)
        if r is None or r["claimed_by"] != it.user.id or r["status"] != "claimed":
            return await self.desk(it, "That one is finished already.")
        await self.show(it, r)

    async def show(self, it: discord.Interaction, r, notice: str = "") -> None:
        await cards.show(it, self.task_view(r, notice))

    @staticmethod
    def task_view(r, notice: str = "") -> cards.CardView:
        k = ms.TASKS[r["kind"]]
        todo = "\n".join(f"{i}. {main_text(x)}" for i, x in enumerate(ms.lines(r), 1))
        return cards.CardView(cards.container(
            cards.text(notice) if notice else None,
            cards.title(k.name, k.why),
            cards.text(f"**Sent back**\n{quote(r['note'])}") if r["note"] else None,
            cards.text(todo),
            cards.row(go("hand", r["id"], label="Hand in", main=True), go("drop", r["id"], label="Not now")),
            cards.small("It stays on your desk until you hand it in."),
        ), timeout=900)

    async def hand_form(self, it: discord.Interaction, mid: int) -> None:
        r = ms.get(mid)
        if r is None or r["claimed_by"] != it.user.id or r["status"] != "claimed":
            return await self.desk(it, "That one is finished already.")
        await it.response.send_modal(HandModal(r))

    async def give_back(self, it: discord.Interaction, mid: int) -> None:
        await cards.wait(it)
        ms.give_back(mid, it.user.id)
        self.dirty()
        await self.desk(it, "OK, not now. Here is something else.")

    # ---------------------------------------------------------------- hand in
    async def hand_in(self, it: discord.Interaction, mid: int, text: str, link: str = "", files=(), bad: bool = False,
                      what: str = "", topic: str = "") -> None:
        uid = it.user.id
        need, no = ms.hand_in(mid, uid, text, link)
        if no:
            r = ms.get(mid)
            return await (self.show(it, r, no) if r is not None and r["status"] == "claimed" else self.desk(it, no))
        if what:
            db.run("UPDATE hq_missions SET body=? WHERE id=?", what.strip()[:90], mid)
        r = ms.get(mid)
        k = ms.TASKS[r["kind"]]
        title, url = self.title_of(r, what), r["link"]
        said = "Handed in. Thank you."
        if bad:
            made = await self.bug_from(r, text, files)
            if made:
                url, said = made, "Handed in. The bot made a bug report of it."
        elif k.team == "media":
            url = await self.media_post(r, title, files) or url
        if need:
            body = "" if text.strip() == title else quote(text, 1500)           # whoever signs reads all of it
            sid = self.ask(need, uid, f"task:{mid}", title, body if k.key != "write" else f"Players find it under **{hc.place(topic)}**.\n{body}",
                     k.team, link=url, work=f"task:{mid}", mid=mid, what=what, topic=topic)
            said = ("Handed in. " if not bad else said + " ") + self.looks(sid)
        self.dirty()
        await self.desk(it, said)

    @staticmethod
    def ask(kind: str, uid: int, ref: str, title: str, body: str, team: str, *, link: str | None = None, work: str = "", **extra) -> int:
        """Put it on the list of whoever looks at it."""
        tr = training.running(uid)
        return signoff.add(kind, ref, uid, title, body, team=team, buddy=tr["buddy_id"] if tr else None, link=link,
                           extra={**extra, "work": [work or ref], "task": work or ref})

    @staticmethod
    def looks(sid: int) -> str:
        return f"{signoff.WHO[signoff.asked(signoff.get(sid))[0]]} looks at it."

    @staticmethod
    def title_of(r, what: str = "") -> str:
        k = ms.TASKS[r["kind"]]
        if k.key == "write":
            return f"New answer: {short(what, 80)}"
        if k.key in ("shot", "livery", "clip") and (r["proof"] or "").strip():      # their own line says it best
            return short(r["proof"].strip().splitlines()[0], 80)
        if k.key == "creator" and r["link"]:
            return short(r["link"].split("://", 1)[-1].removeprefix("www."), 80)
        return k.name + (f": {short(r['body'], 80)}" if r["body"] and k.key in ("round", "new_thing", "clip") else "")

    async def bug_from(self, r, text: str, files) -> str | None:
        """Something was wrong in a test round: a bug report with their words, and the clip."""
        cog = self.bot.get_cog("QA")
        if cog is None:
            return None
        first = next((x.strip() for x in text.splitlines() if x.strip()), "Something is wrong")
        b = qa.add(first, f"{text}\n\n{ms.TASKS[r['kind']].name}: {r['body']}".strip(), reporter=r["claimed_by"], source="round",
                   by=r["claimed_by"])
        th = await cog.post_bug(b["id"], files)
        return th.jump_url if th is not None else None

    # ---------------------------------------------------------------- tasks with their own card
    async def open_fix(self, it: discord.Interaction) -> None:
        await self.bot.get_cog("Retest").start(it)

    async def open_prove(self, it: discord.Interaction) -> None:
        """One bug of somebody else: does it happen for you too?"""
        b = ms.bug_for(it.user.id)
        if b is None:
            return await self.desk(it, "No bug waits for you right now.")
        from .qa import QAButton
        g = self.hq()
        btns = [QAButton("yes", b["id"]), QAButton("no", b["id"])]
        if g and b["thread_id"]:
            btns.append(discord.ui.Button(label="Open it", url=f"https://discord.com/channels/{g.id}/{b['thread_id']}"))
        btns.append(go("skip", f"bug:{b['id']}", label="Not now"))
        await cards.show(it, cards.CardView(cards.container(
            cards.title("Does it happen for you too?", f"**{qa.code(b['id'])} {short(b['title'], 90)}**"),
            cards.text(quote(b["body"], 700)),
            cards.text("1. Do the same steps.\n2. Count how often it happens.\n3. Press what you saw."),
            cards.row(*btns)), timeout=900))

    async def open_ticket(self, it: discord.Interaction, what: str = "ticket") -> None:
        """The longest waiting ticket is yours now."""
        await cards.wait(it)
        uid = it.user.id
        cog = self.bot.get_cog("Tickets")
        for t in ms.tickets_for(uid, what):
            if cog is None or cog.may_handle(it.user, t):
                continue
            if db.changes("UPDATE tickets SET claimed_by=? WHERE id=? AND claimed_by IS NULL", uid, t["id"]):
                await cog.refresh(t["id"])
                self.dirty()
                return await self.ticket_card(it, t["id"])
        await self.desk(it, "Nobody waits for an answer right now. Nice.")

    async def open_report(self, it: discord.Interaction) -> None:
        await self.open_ticket(it, "report")

    async def open_appeal(self, it: discord.Interaction) -> None:
        await self.open_ticket(it, "appeal")

    async def go_private(self, it: discord.Interaction, arg: str) -> None:
        """Kian's or Dalz's desk: a private ticket is theirs now."""
        await cards.wait(it)
        from .tickets import ticket
        cog, t = self.bot.get_cog("Tickets"), ticket(int(arg))
        if t is None or cog is None or cog.may_handle(it.user, t):
            return await self.desk(it, "That one is gone.")
        if not db.changes("UPDATE tickets SET claimed_by=? WHERE id=? AND (claimed_by IS NULL OR claimed_by=?)", it.user.id,
                          t["id"], it.user.id):
            return await self.desk(it, "Somebody else has that one already.")
        await cog.refresh(t["id"])
        await self.ticket_card(it, t["id"])

    async def ticket_card(self, it: discord.Interaction, tid: int) -> None:
        from .tickets import card_data, ticket
        t = ticket(tid)
        if t is None or t["claimed_by"] != it.user.id or t["status"] == "closed":
            return await self.desk(it, "That ticket is closed already.")
        d = card_data(tid)
        g = self.hq()
        home = g.id if g and g.get_channel_or_thread(t["thread_id"] or 0) else main_guild_id()
        report, private = t["topic"] == "report", t["topic"] in ms.PRIVATE_TOPICS[1:]
        warn = report and d.get("about_id") and not (ms.still_checked(it.user.id) or ms.answers_read(it.user.id))
        steps = ("1. Open it and look at what happened.\n"
                 "2. In the chat: " + ("press **Warn them**.\n" if warn else
                                       "hold the message (PC: right click), **Apps**, **Warn**.\n") +
                 "3. In the game: Kian or Dalz decides. Write them what you found with **Ask for help**.\n"
                 "4. Tell the player it is handled, then close it.") if report else (
                 "1. Open it and read it. Say hi to the player.\n2. Press **Hand in** and write what you think.\n"
                 "3. Kian or Dalz decides. You get a message.") if t["topic"] == "appeal" else (
                 "1. Open it and read it.\n2. Answer them there.\n3. All done? Press **Close** there.") if private else (
                 "1. Open it, say hi, and answer in short lines.\n2. Not sure? Ask one clear question.\n"
                 "3. It works for them? Press **Close** there.")
        small = "All you type there goes to the player. A line that starts with // stays between staff."
        if ms.answers_read(it.user.id):
            from .tickets import reader
            small = f"{reader(it.user.id)} reads your first answers, then the bot sends them. A line that starts with // stays between staff."
        btns = [discord.ui.Button(label="Open the ticket", url=f"https://discord.com/channels/{home}/{t['thread_id']}")] \
            if t["thread_id"] else []
        if private:
            small = "Only Kian and Dalz can read this one. All you type there goes to the player."
        if t["topic"] == "appeal":
            from .tickets import TicketButton
            btns.append(TicketButton("hand", tid))
        if warn:
            btns.append(go("warnthem", tid, label="Warn them"))
        btns.append(go("untake", tid, label="Give it back"))
        await cards.show(it, cards.CardView(cards.container(
            cards.title(f"{'Report' if report else 'Appeal' if t['topic'] == 'appeal' else 'Ticket'} {tid:04d}", "This one is yours now."),
            cards.text(quote(d.get("problem") or "(open it to read it)", 400)
                       + (f"\n{short(d['extra'], 200)}" if d.get("extra") else "")),
            cards.text(steps), cards.row(*btns, go("desk", label="Back")), cards.small(small)), timeout=900))

    async def untake(self, it: discord.Interaction, tid: int) -> None:
        await cards.wait(it)
        db.run("UPDATE tickets SET claimed_by=NULL WHERE id=? AND claimed_by=? AND status!='closed'", tid, it.user.id)
        cog = self.bot.get_cog("Tickets")
        if cog is not None:
            await cog.refresh(tid)
        self.dirty()
        await self.desk(it, "OK, someone else can take it.")

    async def open_questions(self, it: discord.Interaction) -> None:
        n = ms.progress(it.user.id, "questions")
        k = ms.TASKS["questions"]
        todo = "\n".join(f"{i}. {main_text(x.format(link='{#chat}'))}" for i, x in enumerate(k.steps, 1))
        ch = self.main_channel("chat")
        btns = [discord.ui.Button(label="Open the chat", url=ch.jump_url)] if ch is not None else []
        await cards.show(it, cards.note(k.name, f"{k.why}\n\n{todo}", *btns, go("skip", "questions", label="Not now"), go("desk", label="Back"),
                                        small_line=f"{n} of 3 done. A player's message counts once."))

    async def open_ideas(self, it: discord.Interaction) -> None:
        rows = ms.open_ideas()[:5]
        n = ms.progress(it.user.id, "ideas")
        if not rows:
            return await self.desk(it, "Every idea got an answer. Nice.")
        lines = "\n".join(f"- <#{tid}>" for tid, _title in rows)
        await cards.show(it, cards.note("Answer ideas", f"One friendly line each. Never promise it.\n{lines}",
                                        go("skip", "ideas", label="Not now"), go("desk", label="Back"),
                                        small_line=f"{n} of 5 done. The bot counts them by itself."))

    def main_channel(self, key: str):
        g = self.main()
        return channel(g, key) if g else None

    # ---- Help Center check: two answers, one at a time
    async def open_check(self, it: discord.Interaction, notice: str = "") -> None:
        uid = it.user.id
        left = [a for a in db.kv_get(f"check_set:{uid}", []) if hc.get(a)]
        if not left:
            left = ms.answers_to_check(uid, 2)
            db.kv_set(f"check_set:{uid}", left)
        if not left:
            return await self.desk(it, "Every answer is checked.")
        a = hc.get(left[0])
        await cards.show(it, cards.CardView(cards.container(
            cards.text(notice) if notice else None,
            cards.title("Is this answer still right?", "Read it and try it in the game."),
            cards.text(f"**{a['title']}**\n{quote(hc.render(a['text'], self.main()), 1200)}"),
            cards.row(go("right", a["id"], label="Still right", main=True), go("wrong", a["id"], label="Not right"),
                      go("skip", "check", label="Not now")),
            cards.small("1 of 2" if len(left) > 1 else "The last one")), timeout=900))

    async def wrong(self, it: discord.Interaction, aid: str) -> None:
        a = hc.get(aid)
        if a is None:
            return await self.open_check(it)
        await it.response.send_modal(BetterModal(a))

    async def checked(self, it: discord.Interaction, aid: str, better: str = "") -> None:
        """One answer is checked. Both done = the task is done."""
        uid = it.user.id
        left = [a for a in db.kv_get(f"check_set:{uid}", []) if a != aid]
        ms.answer_checked(aid)
        a = hc.get(aid)
        if better.strip() and a is not None and better.strip() != a["text"].strip():
            sid = self.ask("answer", uid, f"hc:{aid}:{uid}", f"Changed answer: {a['title']}", f"{quote(better, 1500)}\nBefore:\n"
                     + quote(a["text"], 700), "support", hc=aid, text=better.strip()[:1500])
            said = f"Saved. {self.looks(sid)}"
        else:
            said = "Saved."
        if left:
            db.kv_set(f"check_set:{uid}", left)
            return await self.open_check(it, said)
        db.run("DELETE FROM kv WHERE key=?", f"check_set:{uid}")
        ref = ms.day_done(uid, "check")
        if ref and ms.still_checked(uid):
            self.ask("task", uid, f"set:{ref}", "Checked 2 Help Center answers", "Ask them what they looked at.", "support", work=ref)
        self.dirty()
        await self.desk(it, "Both checked. Thank you.")

    # ---------------------------------------------------------------- sent back: do it again
    async def again(self, it: discord.Interaction, sid: int) -> None:
        r = signoff.get(sid)
        if r is None or r["maker"] != it.user.id:
            return await self.desk(it, "That one is finished already.")
        info, kind = signoff.data(r), r["kind"]
        if not r["seen"] and (info.get("problem") or info.get("hc") and hc.get(info["hc"])):      # a form: first what is wrong with it
            return await cards.show(it, cards.note(
                short(r["title"], 90), f"{names.who(r['signer'])} says:\n{quote(r['reason'] or 'Have another look.', 400)}",
                go("redo", sid, label="Change it", main=True), go("leave", sid, label="Leave it")))
        signoff.seen(sid)
        if kind == "fix":
            return await self.bot.get_cog("Retest").start(it, only=info.get("item"))
        if kind in ("watch", "step"):
            return await self.bot.get_cog("Growth").step(it, "watch" if kind == "watch" else "steps")
        if info.get("mid"):
            return await self.show_held(it, int(info["mid"]))
        if kind == "bug_real":
            return await self.open_prove(it)
        await self.desk(it, f"{names.who(r['signer'])} says: {r['reason']}" if r["reason"] else "Here is your next one.")

    async def go_redo(self, it: discord.Interaction, arg: str) -> None:
        """The form again, with their own words in it."""
        r = signoff.get(int(arg))
        info = signoff.data(r) if r is not None else {}
        if r is None or r["maker"] != it.user.id or r["seen"] or not (info.get("problem") or hc.get(info.get("hc") or "")):
            return await self.desk(it, "That one is finished already.")
        if info.get("hc"):
            return await it.response.send_modal(BetterModal({**hc.get(info["hc"]), "text": info.get("text", "")}, back=r["id"]))
        from .answers import AnswerModal
        await it.response.send_modal(AnswerModal(info["problem"], info["answer"], info["topic"], fid=info.get("fid"), back=r["id"], redraw=True))

    async def go_leave(self, it: discord.Interaction, arg: str) -> None:
        await cards.wait(it)
        r = signoff.get(int(arg))
        if r is not None and r["maker"] == it.user.id:
            signoff.seen(r["id"])
        await self.desk(it, "OK, it's off your list.")

    # ---------------------------------------------------------------- after a yes or a no (cogs/signoff.py calls these)
    async def signed_task(self, row, by: int) -> str | None:
        mid = signoff.data(row).get("mid")
        if mid:
            ms.signed(int(mid), by)
        return None

    async def back_task(self, row, by: int, reason: str) -> str | None:
        info = signoff.data(row)
        if info.get("mid"):
            ms.sent_back(int(info["mid"]), by, reason, bool(info.get("void")))
            await self.media_tag(ms.get(int(info["mid"])), None, f"<@{by}>: {reason}")
        self.dirty()
        return None

    back_post = back_news = back_partner = back_task

    async def back_answer(self, row, by: int, reason: str) -> str | None:
        return await self.back_task(row, by, reason)

    async def signed_answer(self, row, by: int) -> str | None:
        """A new Help Center answer, or one that was changed."""
        info = signoff.data(row)
        if info.get("hc"):
            hc.set_text(info["hc"], info.get("text", ""), by)
            return "Signed. Players see the new answer now."
        r = ms.get(int(info["mid"])) if info.get("mid") else None
        problem, text, topic = info.get("problem") or "", info.get("answer") or "", info.get("topic") or "help"
        if r is not None:
            ms.signed(r["id"], by)
            problem, text = info.get("what") or r["body"], r["proof"]
        if info.get("fid") and faq.get(info["fid"]) is not None:
            faq.update(info["fid"], title=problem, answer=text, topic=topic)
        elif text:
            faq.add(problem or text.splitlines()[0], text, row["maker"], topic)
        return f"Signed. Players find it under **{hc.place(topic)}** now."

    async def signed_partner(self, row, by: int) -> str | None:
        await self.signed_task(row, by)
        await self.media_tag(self.row_of(row), "Signed", f"Signed by <@{by}>.")
        return None

    async def signed_post(self, row, by: int) -> str | None:
        """A clip or a picture: it goes to #socials in the main server."""
        await self.signed_task(row, by)
        r = self.row_of(row)
        ok = r is not None and await self.to_socials(r)
        where = hqmod.main_link("socials", "socials")
        await self.media_tag(r, "Posted" if ok else "Signed", f"Signed by <@{by}>." + (f" It is in {where} now." if ok else ""))
        return f"Signed. It is in {where} now." if ok else "Signed, but the bot couldn't post it. Tell Kian."

    async def signed_news(self, row, by: int) -> str | None:
        """Patch notes: they go out in #dev-logs. Without a ping (a ping for everyone needs the Head)."""
        await self.signed_task(row, by)
        r = self.row_of(row)
        ch = self.main_channel("devlogs")
        ok = False
        if r is not None and ch is not None:
            view = cards.CardView(cards.container(cards.title("What's new"), cards.text(r["proof"][:3500]),
                                                  cards.small(f"Written by {names.plain(r['claimed_by'])}")))
            try:
                msg = await ch.send(view=view, allowed_mentions=NONE)
                await self.crosspost(ch, msg)
                ok = True
            except discord.HTTPException as e:
                log.warning("patch notes: %s", e)
        where = hqmod.main_link("devlogs", "dev-logs")
        await self.media_tag(r, "Posted" if ok else "Signed", f"Signed by <@{by}>." + (f" It is in {where} now." if ok else ""))
        return f"Signed. It is in {where} now." if ok else "Signed, but the bot couldn't post it. Tell Kian."

    @staticmethod
    def row_of(row):
        mid = signoff.data(row).get("mid")
        return ms.get(int(mid)) if mid else None

    async def signed_reply(self, row, by: int) -> str | None:
        """A Trainee's answer got a yes: the bot sends it to the player."""
        cog = self.bot.get_cog("Tickets")
        ok = cog is not None and await cog.send_held(signoff.data(row))
        return "Sent to the player." if ok else "The bot couldn't send it (the ticket is closed, or their DMs are)."

    async def back_reply(self, row, by: int, reason: str) -> str | None:
        info = signoff.data(row)
        link = row["link"]
        tickets = self.bot.get_cog("Tickets")
        from .tickets import ticket
        t = ticket(int(info.get("tid") or 0))
        if tickets is not None and t is not None:
            await tickets.turn(t["id"], True, f"Not sent yet. {names.plain(by)} says: {short(reason, 100)}")
            await tickets.held_line(t, f"Not sent yet. {names.who(by)} says:\n{quote(reason)}\nWrite it again here.")
        await self.dm(row["maker"], view=cards.note(
            "Not yet", f"Your answer in **ticket {int(info.get('tid', 0)):04d}** is not sent.\n{quote(reason)}\n"
                       f"{names.who(by)} looked at it. Write it again in the ticket.",
            *([discord.ui.Button(label="Open the ticket", url=link)] if link else [])))
        return None

    # ---------------------------------------------------------------- the media desk
    def forum(self) -> discord.ForumChannel | None:
        g = self.hq()
        f = channel(g, "media_desk") if g else None
        return f if isinstance(f, discord.ForumChannel) else None

    @staticmethod
    def tags(forum: discord.ForumChannel, *wanted: str) -> list[discord.ForumTag]:
        return [t for t in forum.available_tags if t.name in wanted]

    async def media_post(self, r, title: str, files=()) -> str | None:
        """Media work gets its own post, so whoever signs sees the picture. Done again = in the same post."""
        forum = self.forum()
        if forum is None:
            return None
        body = f"{r['proof']}\n\n-# From <@{r['claimed_by']}>" + (f"\n{r['link']}" if r["link"] else "")
        try:
            if r["card_ch"]:
                th = self.bot.get_channel(r["card_ch"]) or await self.bot.fetch_channel(r["card_ch"])
                if th.archived:
                    await th.edit(archived=False)
                msg = await th.send(f"Done again:\n{body}"[:2000], files=list(files), allowed_mentions=NONE)
                db.run("UPDATE hq_missions SET card_id=? WHERE id=?", msg.id, r["id"])
                await th.edit(applied_tags=self.tags(forum, "To sign"))
                return msg.jump_url
            made = await forum.create_thread(name=title[:100], content=body[:2000], files=list(files),
                                             applied_tags=self.tags(forum, "To sign"), allowed_mentions=NONE)
        except discord.HTTPException as e:
            log.warning("media desk %s: %s", r["id"], e)
            return None
        db.run("UPDATE hq_missions SET card_ch=?, card_id=? WHERE id=?", made.thread.id, made.message.id, r["id"])
        return made.thread.jump_url

    async def media_tag(self, r, tag: str | None, line: str) -> None:
        """What was decided, in the post on the media desk."""
        if r is None or not r["card_ch"] or ms.TASKS[r["kind"]].team != "media":
            return
        try:
            th = self.bot.get_channel(r["card_ch"]) or await self.bot.fetch_channel(r["card_ch"])
            await th.send(line[:1900], allowed_mentions=NONE)
            if isinstance(th.parent, discord.ForumChannel):
                await th.edit(applied_tags=self.tags(th.parent, tag) if tag else [], archived=tag is not None)
        except discord.HTTPException as e:
            log.warning("media desk %s: %s", r["id"], e)

    @staticmethod
    async def crosspost(ch, msg: discord.Message) -> None:
        if isinstance(ch, discord.TextChannel) and ch.is_news():
            try:
                await msg.publish()
            except discord.HTTPException:
                pass

    async def to_socials(self, r) -> bool:
        ch = self.main_channel("socials")
        if ch is None:
            return False
        files = []
        if r["card_ch"] and r["card_id"]:              # the picture waits in the post on the media desk
            try:
                th = self.bot.get_channel(r["card_ch"]) or await self.bot.fetch_channel(r["card_ch"])
                msg = await th.fetch_message(r["card_id"])
                files = [await a.to_file() for a in msg.attachments[:3]]
            except discord.HTTPException as e:
                log.warning("media desk picture %s: %s", r["id"], e)
        try:
            msg = await ch.send("\n".join(x for x in (r["proof"], f"-# By {names.plain(r['claimed_by'])}", r["link"]) if x)[:2000],
                                files=files, allowed_mentions=NONE)
        except discord.HTTPException as e:
            log.warning("socials post: %s", e)
            return False
        await self.crosspost(ch, msg)
        return True

    # ---------------------------------------------------------------- answers in the chat and on ideas count by themselves
    @commands.Cog.listener()
    async def on_message(self, msg: discord.Message):
        if msg.guild is None or msg.guild.id != main_guild_id() or msg.author.bot or len(msg.content or "") < 10:
            return
        s = crew.get(msg.author.id)
        if s is None or s.status != "active" or s.team != "support" or not is_on():
            return
        if isinstance(msg.channel, discord.Thread):
            f = self.main_channel("feedback")
            if f is not None and msg.channel.parent_id == f.id and msg.channel.owner_id != msg.author.id:
                await self.counted(msg, "ideas", f"idea:{msg.channel.id}")
            return
        ch = self.main_channel("chat")
        ref = msg.reference
        if ch is None or msg.channel.id != ch.id or ref is None or not ref.message_id:
            return
        who = getattr(ref.resolved, "author", None)
        if who is None:
            try:
                who = (await msg.channel.fetch_message(ref.message_id)).author
            except discord.HTTPException:
                return
        if who.bot or who.id == msg.author.id or hqmod.can_work(who.id):
            return                                        # helping a player, not chatting with the team
        await self.counted(msg, "questions", f"question:{ref.message_id}")

    async def counted(self, msg: discord.Message, what: str, ref: str) -> None:
        uid, need = msg.author.id, ms.NEED[what]
        if db.one("SELECT 1 FROM hq_work WHERE ref=?", ref):
            return
        n, full = ms.answered(uid, what, ref, need)
        key = f"task_set:{uid}:{what}"
        rows = (db.kv_get(key) or [])[-(need - 1):] + [[msg.jump_url, short(msg.content, 120)]]
        db.kv_set(key, [] if full else rows)
        crew.touch_shift(uid, db.now(), what)
        if full and ms.still_checked(uid):
            work = db.one("SELECT ref FROM hq_work WHERE user_id=? AND kind=? ORDER BY at DESC LIMIT 1", uid, what)
            body = "\n".join(f"- [{t.replace('[', '(').replace(']', ')')}]({u})" for u, t in rows)
            self.ask("task", uid, f"set:{work['ref']}", ms.TASKS[what].name, body, "support", work=work["ref"])
        if full:
            self.dirty()

    # ---------------------------------------------------------------- what the bot looks up for the tasks
    async def read_devlogs(self, since: float) -> list[tuple[int, str, str]]:
        ch = self.main_channel("devlogs")
        out = []
        if ch is None:
            return out
        try:
            async for m in ch.history(limit=50, after=dt.datetime.fromtimestamp(since, dt.timezone.utc), oldest_first=False):
                said = re.sub(r"\*+|__|`", "", m.content or "").splitlines()
                line = next((x.strip("#_ >") for x in said if x.strip("#_ >")), "")
                if not line and m.embeds:
                    line = m.embeds[0].title or ""
                if line:
                    out.append((m.id, line[:80], m.jump_url))
        except discord.HTTPException as e:
            log.warning("dev-logs read: %s", e)
        return out

    async def read_ideas(self) -> list[tuple[int, str]]:
        """Ideas nobody on staff answered yet, oldest first. A post is only read again when something new was said."""
        f = self.main_channel("feedback")
        if not isinstance(f, discord.ForumChannel):
            return []
        seen = db.kv_get("task_ideas_seen") or {}          # {thread id: [messages, answered]}
        threads = {t.id: t for t in f.threads}
        try:
            async for t in f.archived_threads(limit=100):
                threads[t.id] = t
        except discord.HTTPException as e:
            log.warning("ideas, old posts: %s", e)
        out, now = [], db.now()
        for t in sorted(threads.values(), key=lambda t: t.id):
            if t.flags.pinned or t.locked or now - discord.utils.snowflake_time(t.id).timestamp() > 90 * 86400:
                continue
            old = seen.get(str(t.id))
            if old is None or (not old[1] and old[0] != t.message_count):
                seen[str(t.id)] = old = [t.message_count, await self.staff_wrote(t)]
            if not old[1]:
                out.append((t.id, t.name[:80]))
        db.kv_set("task_ideas_seen", {k: v for k, v in seen.items() if int(k) in threads})
        return out

    async def staff_wrote(self, t: discord.Thread) -> bool:
        if t.owner_id and hqmod.can_work(t.owner_id):
            return True
        try:
            async for m in t.history(limit=50, oldest_first=True):
                if m.id != t.id and not m.author.bot and hqmod.can_work(m.author.id):
                    return True
            await asyncio.sleep(0.3)
        except discord.HTTPException as e:
            log.warning("idea %s: %s", t.id, e)
        return False

    def look_back(self, now: float | None = None) -> int:
        """Once a week: five finished tasks per department for the Head to look at."""
        now = now or db.now()
        wk = crew.this_week(now)
        if db.kv_get("look_week") == wk:
            return 0
        db.kv_set("look_week", wk)
        signoff.drop_all("look")                    # never more than five on a desk: last Monday's are over
        a, b = crew.week_bounds(crew.prev_weeks(wk, 1)[0])
        n = 0
        for team in crew.SHORT:
            for r in ms.to_look_at(team, a, b):
                k = ms.TASKS[r["kind"]]
                signoff.add("look", f"look:{r['id']}", r["claimed_by"], self.title_of(r), quote(r["proof"] or "", 900), team=team,
                            link=r["link"], extra={"work": [f"task:{r['id']}"], "mid": r["id"], "task": k.key}, at=now)
                n += 1
        return n

    # ---------------------------------------------------------------- the loop
    @tasks.loop(minutes=15)
    @guarded
    async def loop(self):
        now = db.now()
        if now - float(db.kv_get("task_read_at", 0) or 0) >= 3600:      # what is new in the main server, once an hour
            db.kv_set("task_read_at", now)
            logs = await self.read_devlogs(now - 14 * 86400)
            ms.save_devlogs([[i, line, url, discord.utils.snowflake_time(i).timestamp()] for i, line, url in logs])
            ms.save_ideas([[i, title] for i, title in await self.read_ideas()])
            await self.old_brief()
            self.dirty()
        if not is_on():
            return
        if ms.let_go_old(now) or self.look_back(now):
            self.dirty()

    async def old_brief(self) -> None:
        """The weekly "Content brief" post is gone (the tasks say it now): its last one moves away."""
        tid = db.kv_get("media_brief_thread")
        if not tid:
            return
        try:
            th = self.bot.get_channel(int(tid)) or await self.bot.fetch_channel(int(tid))
            await th.edit(pinned=False, archived=True)
        except discord.HTTPException as e:
            log.info("old brief: %s", e)
        db.run("DELETE FROM kv WHERE key='media_brief_thread'")

    @loop.before_loop
    async def _ready(self):
        await self.bot.wait_until_ready()


async def setup(bot):
    gid = hqmod.conf().get("guild_id")
    if gid:
        await bot.add_cog(Missions(bot), guilds=[discord.Object(int(gid))])
