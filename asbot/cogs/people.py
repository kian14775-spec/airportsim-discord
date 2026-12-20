"""My people: what a Head does for their department, and Kian and Dalz for everyone. All private, on My Desk.

One name:   a note, a pause (their staff channels close at once).
Two names:  a warning (another Head signs), ending a seat (Kian or Dalz sign), a new Head (the other one of the two signs).
Whoever it is about always writes their side first. Nothing is ever decided by the bot."""
from __future__ import annotations

import logging

import discord
from discord.ext import commands

from .. import cards, crew, db, growth, names, records, retest, signoff, training
from . import hq as hqmod

log = logging.getLogger(__name__)
SIDES = ("paused", "removal", "warning")      # what somebody can write their side about, the worst first


def go(*a, **k):
    from .desk import GoButton
    return GoButton(*a, **k)


def name(uid: int) -> str:
    return names.plain(uid)


def short(text: str, n: int) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= n else text[:n - 1].rstrip() + "…"


def quote(text: str, n: int = 900) -> str:
    text = (text or "").strip()[:n]
    return "\n".join("> " + x for x in text.splitlines() if x.strip())


def open_case(uid: int):
    """Something about this person that waits for a decision, the worst first."""
    rows = [r for r in signoff.waiting() if r["about"] == uid and r["kind"] in SIDES]
    return min(rows, key=lambda r: SIDES.index(r["kind"])) if rows else None


def what(text: str) -> str:
    return f"What happened:\n{quote(text, 900)}"


class WhatModal(discord.ui.Modal):
    """What happened, in their Head's own words. One form for a note, a warning, a pause and the end of a seat."""
    WORDS = {"note": ("A note", "What should we remember?", "Only Heads, Kian and Dalz see it. It is not a warning."),
             "warn": ("A warning", "What happened?", "Say when, what, and paste a link if you have one."),
             "pause": ("Pause", "What happened?", "Their staff channels close now. Kian or Dalz decides."),
             "end": ("End the seat", "What happened?", "Kian or Dalz reads both sides and decides.")}

    def __init__(self, act: str, uid: int):
        head, ask, small = self.WORDS[act]
        super().__init__(title=f"{head}: {name(uid)}"[:45], timeout=1800)
        self.act, self.uid, self.why = act, uid, None
        self.text = discord.ui.TextInput(style=discord.TextStyle.paragraph, min_length=10, max_length=900)
        self.add_item(discord.ui.Label(text=ask, description=small, component=self.text))
        if act == "end":
            self.why = discord.ui.RadioGroup(options=[
                discord.RadioGroupOption(label="It didn't work out", value="stepped", default=True, description="They can apply again."),
                discord.RadioGroupOption(label="They broke the rules", value="fired", description="They can apply again after 180 days.")])
            self.add_item(discord.ui.Label(text="Why?", component=self.why))

    async def on_submit(self, interaction: discord.Interaction):
        await cards.wait(interaction)
        await interaction.client.get_cog("People").done(interaction, self.act, self.uid, str(self.text),
                                                        (self.why.value if self.why else None) or "stepped")


class SideModal(discord.ui.Modal, title="Your side"):
    def __init__(self, sid: int):
        super().__init__(timeout=3600)
        self.sid = sid
        before = signoff.data(signoff.get(sid)).get("side")                # they wrote it already: their own words are in there
        self.text = discord.ui.TextInput(style=discord.TextStyle.paragraph, min_length=5, max_length=900, default=before or None)
        self.add_item(discord.ui.Label(text="What happened, in your own words?", component=self.text,
                                       description="Take your time. Whoever decides reads this first."))

    async def on_submit(self, interaction: discord.Interaction):
        await cards.wait(interaction)
        await interaction.client.get_cog("People").side_written(interaction, self.sid, str(self.text))


class HeadModal(discord.ui.Modal, title="Pick a Head"):
    """Kian or Dalz picks, the other one signs."""

    def __init__(self, back: str = ""):
        super().__init__(timeout=900)
        self.back = back                                   # "launch" = pressed on the launch card
        self.who = discord.ui.UserSelect(max_values=1, required=True)
        self.team = discord.ui.RadioGroup(options=[discord.RadioGroupOption(label=n, value=t) for t, n in crew.NAMES.items()])
        self.why = discord.ui.TextInput(required=False, max_length=300, placeholder="Calm, fair, and here every day")
        self.add_item(discord.ui.Label(text="Who?", component=self.who))
        self.add_item(discord.ui.Label(text="Which department?", component=self.team))
        self.add_item(discord.ui.Label(text="Why them?", component=self.why, description="One line for the other boss. You can leave this empty."))

    async def on_submit(self, interaction: discord.Interaction):
        await cards.wait(interaction)
        people, u = interaction.client.get_cog("People"), self.who.values[0]
        said = "Bots can't have a seat." if getattr(u, "bot", False) else people.ask_head(interaction.user.id, u.id, self.team.value, str(self.why))
        await (interaction.client.get_cog("Launch") if self.back == "launch" else people).open(interaction, said)


class PersonSelect(discord.ui.DynamicItem[discord.ui.Select], template=r"asbot:ppl:pick"):
    def __init__(self, people=()):
        seats = crew.all_seats()
        opts = [discord.SelectOption(label=name(u)[:100], value=str(u),
                                     description=crew.title(seats[u].team, seats[u].rank, hqmod.teams())[:100]) for u in people[:25]]
        super().__init__(discord.ui.Select(custom_id="asbot:ppl:pick", placeholder="Open someone",
                                           options=opts or [discord.SelectOption(label="-", value="0")]))

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls()

    async def callback(self, interaction: discord.Interaction):
        await interaction.client.get_cog("People").go_person(interaction, self.item.values[0] if self.item.values else "0")


class People(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        bot.add_dynamic_items(PersonSelect)
        if db.kv_get("test_game") is None:           # whoever tests today can open the test game already
            db.kv_set("test_game", sorted(u for u, s in crew.all_seats().items() if s.team == "qa" and s.status != "former"))

    def hqc(self) -> "hqmod.HQ":
        return self.bot.get_cog("HQ")

    async def dm(self, uid: int, **kw):
        c = self.hqc()
        return await c.dm(uid, **kw) if c else None

    async def desk(self, it: discord.Interaction, notice: str = "") -> None:
        await self.bot.get_cog("Desk").open(it, notice)

    # ---------------------------------------------------------------- who is who
    @staticmethod
    def mine(uid: int) -> list[int]:
        """The people this person leads: the Head's department, and everyone for Kian and Dalz."""
        seats = crew.all_seats()
        boss = hqmod.is_boss(uid)
        out = [s for s in seats.values() if s.status in ("active", "paused") and crew.leads(uid, s.user_id, seats, boss)]
        order = list(crew.SHORT)
        return [s.user_id for s in sorted(out, key=lambda s: (order.index(s.team) if s.team in order else 9, -s.level, s.staff_no))]

    @staticmethod
    def week_line(uid: int) -> str:
        s = crew.get(uid)
        if s.status == "paused":
            return "Paused"
        away = crew.on_leave_now(uid, crew._day(db.now()))
        if away:
            from .desk import nice
            return f"Away until {nice(away['end_day'])}"
        t = training.running(uid)
        if t is not None:
            return "In training, {} of {} steps".format(*training.total(t))
        n = len(crew.active_days(uid, crew.this_week()))
        return f"{n} day{'' if n == 1 else 's'} this week"

    async def open(self, it: discord.Interaction, notice: str = "") -> None:
        uid = it.user.id
        people = self.mine(uid)
        if not (people or self.bot.get_cog("Desk").is_lead(uid)):
            return await self.desk(it, "This is for Heads.")
        seats = crew.all_seats()
        rows = [f"**{name(u)}**\n-# {crew.title(seats[u].team, seats[u].rank, hqmod.teams())}. {self.week_line(u)}." for u in people[:25]]
        parts = [cards.text(notice) if notice else None, cards.title("My people", None if rows else "Nobody yet.")]
        if rows:
            parts += [cards.text("\n".join(rows)[:3500]), cards.row(PersonSelect(people))]
        parts.append(cards.row(go("pic", "roster", label="Everyone's week"), go("pic", "coverage", label="Busy hours"),
                               *([go("newhead", label="Pick a Head")] if hqmod.is_boss(uid) else []), go("desk", label="Back")))
        await cards.show(it, cards.CardView(cards.container(*parts), timeout=900))

    async def go_newhead(self, it: discord.Interaction, arg: str) -> None:
        if not hqmod.is_boss(it.user.id):
            return await self.open(it, "Kian and Dalz pick the Heads.")
        await it.response.send_modal(HeadModal(arg))

    async def go_pic(self, it: discord.Interaction, arg: str) -> None:
        await self.bot.get_cog("Desk").show_view(it, arg if arg in ("roster", "coverage") else "me")

    async def go_person(self, it: discord.Interaction, arg: str, notice: str = "") -> None:
        uid = int(arg) if arg.isdigit() else 0
        if uid not in self.mine(it.user.id):
            return await self.open(it, "You can only open the people you lead.")
        await cards.show(it, self.person_view(uid, notice))

    def person_view(self, uid: int, notice: str = "") -> cards.CardView:
        s = crew.get(uid)
        now = db.now()
        _row, of8 = crew.missed_weeks(uid, crew.prev_weeks(crew.this_week(now), 1)[0])
        done = crew.finished(uid)
        lines = [f"On staff since <t:{int(s.since)}:D>", self.week_line(uid), f"{done} finished task{'' if done == 1 else 's'}",
                 f"{of8} of the last 8 weeks missed" if of8 else "No missed weeks"]
        if s.rank == "junior":
            p = growth.senior_path(uid, now)
            lines.append(f"To Senior: {min(p.days, p.need_days)} of {p.need_days} days, {min(p.tasks, p.need_tasks)} of {p.need_tasks} tasks")
        t = training.running(uid)
        if t is not None and t["buddy_id"]:
            lines.append(f"Their buddy is <@{t['buddy_id']}>")
        notes = [h for h in crew.history(uid, 30) if h["what"] in crew.WARN_KINDS.values()][:3]
        case = open_case(uid)
        parts = [cards.text(notice) if notice else None,
                 cards.title(name(uid), crew.title(s.team, s.rank, hqmod.teams())), cards.text("\n".join(lines))]
        if notes:
            parts.append(cards.text("\n".join(f"**{h['what']}** <t:{int(h['at'])}:d>\n{quote(h['reason'] or '', 200)}" for h in notes)))
        if case is not None:
            parts.append(cards.small(f"{signoff.KINDS[case['kind']].what}: it waits for a signature."))
        btns = [go("note", uid, label="Write a note")]
        free = case is None and s.status == "active"
        if free:
            btns += [go("warn", uid, label="Give a warning"), go("end", uid, label="End their seat"),
                     go("pause", uid, label="Pause", danger=True)]
        parts += [cards.row(*btns), cards.row(go("card", uid, label="Their staff card"), go("people", label="Back"))]
        if free:
            parts.append(cards.small("A note is only for Heads. A warning or ending a seat needs a second name.\n"
                                     "Really bad? **Pause** closes their channels now."))
        return cards.CardView(cards.container(*parts), timeout=900)

    async def go_card(self, it: discord.Interaction, arg: str) -> None:
        await self.bot.get_cog("Desk").show_view(it, "file", int(arg))

    async def form(self, it: discord.Interaction, act: str, arg: str) -> None:
        uid = int(arg)
        if uid not in self.mine(it.user.id):
            return await self.open(it, "You can only do this for the people you lead.")
        if act != "note" and open_case(uid) is not None:
            return await self.go_person(it, arg, "Something about them waits for a signature already.")
        await it.response.send_modal(WhatModal(act, uid))

    async def go_note(self, it, arg):
        await self.form(it, "note", arg)

    async def go_warn(self, it, arg):
        await self.form(it, "warn", arg)

    async def go_pause(self, it, arg):
        await self.form(it, "pause", arg)

    async def go_end(self, it, arg):
        await self.form(it, "end", arg)

    async def done(self, it: discord.Interaction, act: str, uid: int, text: str, why: str) -> None:
        me = it.user.id
        if uid not in self.mine(me):
            return await self.open(it, "You can only do this for the people you lead.")
        s = crew.get(uid)
        if act == "note":
            crew.log_seat(uid, me, "Note", text[:500])
            records.add("warn", me, uid, {"log_id": records.last_seat_log_id(uid)}, f"Note for {name(uid)}")
            return await self.go_person(it, str(uid), "Saved.")
        if open_case(uid) is not None:
            return await self.go_person(it, str(uid), "Something about them waits for a signature already.")
        if act == "warn":
            signoff.add("warning", f"warning:{uid}:{int(db.now())}", me, name(uid), what(text), team=s.team, about=uid,
                        extra={"text": text[:900]})
            await self.ask_side(uid, "Your side first", f"**{name(me)}** wants to give you a warning.\n{quote(text, 600)}")
            return await self.go_person(it, str(uid), "Asked. Another Head reads both sides, then signs.")
        if act == "pause":
            err = await self.hqc().pause(uid, me, text[:400])
            if err:
                return await self.go_person(it, str(uid), err)
            signoff.add("paused", f"paused:{uid}:{int(db.now())}", me, name(uid), what(text), team=s.team, about=uid,
                        extra={"text": text[:900]})
            await self.ask_side(uid, "You are paused", "You can't see the staff channels right now.\n"
                                f"{quote(text, 600)}\nKian or Dalz reads both sides and decides. Write yours.")
            return await self.go_person(it, str(uid), "Paused. Their channels are closed. Kian or Dalz decides now.")
        self.ask_end(me, uid, why, what(text), text)
        await self.ask_side(uid, "Your seat may end", f"**{name(me)}** asked to end your seat.\n{quote(text, 600)}\n"
                            "Kian or Dalz reads both sides and decides. Write yours.")
        await self.go_person(it, str(uid), "Asked. Kian or Dalz reads both sides and decides.")

    @staticmethod
    def ask_end(me: int, uid: int, why: str, body: str, text: str = "") -> None:
        s = crew.get(uid)
        signoff.add("removal", f"removal:{uid}", me, name(uid), f"{'They broke the rules.' if why == 'fired' else 'It did not work out.'}\n{body}",
                    team=s.team if s else None, about=uid, extra={"why": why, "text": (text or body)[:900]})

    async def account_stopped(self, uid: int, what: str, evidence: str = "") -> int:
        """The bot saw what only hacked accounts do ("posted in #x"). Their staff side closes now, Kian or Dalz decides.
        Returns the line on the sign list. 0 = they have no seat, or it is Kian, Dalz or a Founder: nobody locks them out."""
        s = crew.get(uid)
        if s is None or s.status not in ("active", "paused") or hqmod.is_boss(uid):
            return 0
        if s.status == "active" and await self.hqc().pause(uid, self.bot.user.id, f"Looks hacked: {what}"):
            return 0
        open_ = next((r for r in signoff.waiting() if r["kind"] == "paused" and r["about"] == uid), None)
        if open_ is not None:
            return open_["id"]
        saw = f"\n{quote(evidence, 300)}" if evidence else ""
        sid = signoff.add("paused", f"paused:{uid}:{int(db.now())}", 0, name(uid),
                          f"Their account {what}.{saw}\nThe bot closed all their staff channels.\n"
                          "**First:** ask them somewhere else (in Roblox, or a call). Then you know it's really them.",
                          team=s.team, about=uid, extra={"what": "Is this account hacked?", "text": f"Their account {what}."})
        await self.ask_side(uid, "Is this still you?", f"Your account {what}. Hacked accounts do that, so the bot closed everything.\n"
                            "**Not you?** Change your Discord password now.\nThen write your side. Kian or Dalz reads it and lets you back in.")
        for b in signoff.bosses():
            await self.dm(b, view=cards.note("A staff account looks hacked", f"{names.who(uid)} {what}.\nThe bot closed everything of "
                                             "theirs. You decide what happens next.", go("sign", label="Start", main=True)))
        return sid

    def nobody_forgotten(self) -> None:
        """Somebody is paused and nothing about them waits for a decision: it goes on the list of Kian and Dalz again."""
        for uid, s in crew.all_seats().items():
            if s.status == "paused" and open_case(uid) is None:
                signoff.add("paused", f"paused:{uid}:{int(db.now())}", 0, name(uid), "Their staff channels are closed, and nobody "
                            "decided yet.", team=s.team, about=uid, extra={"text": "Paused"})

    # ---------------------------------------------------------------- their side
    async def ask_side(self, uid: int, head: str, text: str) -> None:
        await self.dm(uid, view=cards.note(head, text, go("side", label="Write my side", main=True)))

    async def side(self, it: discord.Interaction) -> None:
        """Write your side: from the DM, or the first step on My Desk."""
        uid = it.user.id
        r = open_case(uid)
        if r is None:
            if self.bot.get_cog("Desk").paused(uid):
                return await cards.show(it, cards.note("You are paused", "Kian or Dalz decides. You get a DM."))
            return await self.desk(it, "That is decided already.")
        await it.response.send_modal(SideModal(r["id"]))

    async def side_written(self, it: discord.Interaction, sid: int, text: str) -> None:
        r = signoff.get(sid)
        if r is None or r["state"] != "waits" or r["about"] != it.user.id:
            return await cards.show(it, cards.note("That is decided already"))
        old = r["body"].split("\n\nTheir side:")[0]
        signoff.set_data(sid, side=text[:900])
        side = f"\n\nTheir side:\n{quote(text, 900)}"
        db.run("UPDATE signoffs SET body=? WHERE id=?", old[:signoff.BODY - len(side)] + side, sid)
        await cards.show(it, cards.note("Thank you", "Whoever decides reads it first. You get a DM when it is decided."))

    # ---------------------------------------------------------------- after a yes or a no
    async def signed_warning(self, row, by: int) -> str | None:
        uid, text = row["about"], signoff.data(row).get("text", "")
        crew.log_seat(uid, by, "Warning", f"{text[:400]} (asked by {name(row['maker'])}, signed by {name(by)})"[:500])
        records.add("warn", by, uid, {"log_id": records.last_seat_log_id(uid)}, f"Warning for {name(uid)}")
        await self.dm(uid, view=cards.note("A warning", f"{quote(text, 600)}\n{name(by)} read both sides and signed it.\n"
                                           "It counts for 60 days. After that it is behind you."))
        return "Signed. They get a DM."

    async def back_warning(self, row, by: int, reason: str) -> str | None:
        await self.dm(row["about"], view=cards.note("No warning", f"{name(by)} read both sides. There is no warning."))
        await self.dm(row["maker"], view=cards.note("No warning", f"**{row['title']}**\n{name(by)} says:\n{quote(reason)}"))
        return None

    async def signed_paused(self, row, by: int) -> str | None:
        uid = row["about"]
        msg = await self.hqc().remove_seat(by, uid, signoff.data(row).get("text") or "paused", auto=True, why="fired")
        await self.dm(uid, view=cards.note("Your seat ended", f"{name(by)} read both sides and decided this.\n"
                                           "You can apply again after 180 days. You can still play, of course."))
        return msg

    async def back_paused(self, row, by: int, reason: str) -> str | None:
        uid = row["about"]
        err = await self.hqc().unpause(uid, by)
        if err:
            return err
        from .. import tower as tw
        desk = self.bot.get_cog("Tower")
        for iid in signoff.data(row).get("iids", []) if desk is not None else []:      # the bot stopped them: take that back too
            try:
                await desk.restore(tw.get(iid), f"{name(by)} let them back")
            except discord.HTTPException as e:
                log.warning("back from a pause %s: %s", uid, e)
        await self.dm(uid, view=cards.note("Welcome back", "It's sorted. Your staff channels are open again.", go("desk", label="Start")))
        await self.dm(row["maker"], view=cards.note("They are back", f"**{row['title']}**\n{name(by)} says:\n{quote(reason)}"))
        return f"{name(uid)} is back."

    async def signed_removal(self, row, by: int) -> str | None:
        uid, d = row["about"], signoff.data(row)
        why = d.get("why", "stepped")
        msg = await self.hqc().remove_seat(by, uid, d.get("text"), auto=True, why=why)
        await self.dm(uid, view=cards.note(
            "Your seat ended", "Thank you for what you did for the game.\n" + (
                "You can apply again after 180 days." if why == "fired" else "You are always welcome to apply again.")))
        return msg

    async def back_removal(self, row, by: int, reason: str) -> str | None:
        await self.dm(row["about"], view=cards.note("You stay", f"{name(by)} read both sides. You keep your seat.", go("desk", label="Start")))
        await self.dm(row["maker"], view=cards.note("They stay", f"**{row['title']}**\n{name(by)} says:\n{quote(reason)}"))
        return None

    # ---------------------------------------------------------------- the test game: only Kian and Dalz can open its door
    def ask_access(self) -> None:
        """A tester came, or one left: one line on the list of Kian and Dalz, with the Roblox names."""
        come, gone = crew.test_game()
        for ref, uids, one, many in (("in", come, "Let {} in the test game", "Let {} people in the test game"),
                                     ("out", gone, "Take {} out of the test game", "Take {} people out of the test game")):
            cur = signoff.open_for("access", ref)
            if not uids:
                if cur is not None:
                    signoff.drop("access", ref)
                continue
            body = "\n".join(self.roblox_line(u) for u in uids)
            if cur is None or signoff.data(cur).get("uids") != uids or cur["body"] != body:
                signoff.add("access", ref, 0, one.format(name(uids[0])) if len(uids) == 1 else many.format(len(uids)),
                            body, extra={"uids": uids})
                if ref == "in":                              # testers wait for this: say it right away, don't wait for the daily DM
                    cards.soon("ask_access", self.tell_access, 20)

    @commands.Cog.listener()
    async def on_roblox_linked(self, member: discord.Member, _roblox_id: int):
        self.ask_access()                                    # now there is a Roblox name to let in

    async def tell_access(self) -> None:
        """One DM to Kian and Dalz for new testers, as soon as their Roblox name is known."""
        cur = signoff.open_for("access", "in")
        uids = {u for u in (signoff.data(cur).get("uids") or [] if cur is not None else [])
                if db.one("SELECT 1 FROM links WHERE discord_id=?", u)}
        told = set(db.kv_get("access_told") or [])
        if uids - told:
            for boss in signoff.bosses():
                await self.dm(boss, view=cards.note(cur["title"], f"{cur['body']}\nThey can't test before this. Do it in the Roblox group, then press **Done** on your desk.",
                                                    go("desk", label="Start")))
        db.kv_set("access_told", sorted(uids))

    @staticmethod
    def roblox_line(uid: int) -> str:
        r = db.one("SELECT roblox_name FROM links WHERE discord_id=?", uid)
        return f"{name(uid)}, on Roblox **{r['roblox_name']}**" if r and r["roblox_name"] else f"{name(uid)}. We don't know their Roblox name yet."

    async def signed_access(self, row, by: int) -> str | None:
        uids, have = signoff.data(row).get("uids") or [], set(db.kv_get("test_game") or [])
        come = row["ref"] == "in"
        db.kv_set("test_game", sorted(have | set(uids) if come else have - set(uids)))
        for uid in uids if come else ():
            await self.dm(uid, view=cards.note(f"{retest.game()['name']} is open for you", "It is our private test game. Never share a picture of it.",
                                               go("desk", label="Start")))
        self.ask_access()
        return "Done. They got a message." if come else "Done."

    # ---------------------------------------------------------------- a new Head: one picks, the other one signs
    def ask_head(self, me: int, uid: int, team: str, reason: str = "") -> str:
        seats = crew.all_seats()
        problem = crew.check_unique(team, "head", seats, uid) or crew.roblox_clash(uid, seats)
        if problem:
            return problem
        signoff.add("new_head", f"new_head:{uid}", me, name(uid), f"For {crew.NAMES.get(team, team)}.\n{quote(reason)}".strip(), team=team,
                    about=uid, extra={"team": team, "why": reason[:300]})
        other = [u for u in signoff.bosses() if u != me]
        return f"Asked. {' or '.join(name(u) for u in other) or 'Someone else'} signs it, then **{name(uid)}** is the Head."

    async def signed_new_head(self, row, by: int) -> str | None:
        d = signoff.data(row)
        return await self.hqc().set_seat(discord.Object(id=by), discord.Object(id=row["about"]), d["team"], "head", d.get("why") or None)

    async def back_new_head(self, row, by: int, reason: str) -> str | None:
        await self.dm(row["maker"], view=cards.note("Not this one", f"**{row['title']}** as Head.\n{name(by)} says:\n{quote(reason)}"))
        return None


async def setup(bot):
    if hqmod.conf().get("guild_id"):
        await bot.add_cog(People(bot))
