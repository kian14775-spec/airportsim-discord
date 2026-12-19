"""Hiring, the Discord side (the rules: asbot/hiring.py).

Main server: #now-hiring is there only while a form is open: one card per department with Apply, Is this for me? and
My form. /application shows the same. The try-out comes by DM (DMs closed: My form opens it too).
Staff HQ: everything is on My Desk, one person at a time. Seniors and Heads get "Read 4 forms", the Head gets "Who gets
the try-out?", then each answer with **Hire** and **Not this time**. Nobody has to look for anything."""
from __future__ import annotations

import datetime as dt
import io
import json

import discord
from discord import app_commands
from discord.ext import commands, tasks

from .. import cards, crew, db, hiring as hr, names
from ..core import cfg, channel, guarded, log, main_guild_id, role
from ..paths import DATA
from . import hq as hqmod

NONE = discord.AllowedMentions.none()
HIRING_CH = "hiring_channel"          # kv: id of #now-hiring (also skipped by /layout, see layout/sync.py)
TOPIC = "We are looking for people. Press Apply. This channel goes away when the form closes."
PICS = DATA / "tryout"                # pictures people send with their try-out (deleted with the answer)
PIC_MAX = 8 * 1024 * 1024
WORDS = 2700                          # letters of answers on one card (a Discord message holds 4000 in all)


def go(*a, **k):
    from .desk import GoButton
    return GoButton(*a, **k)


def hset() -> dict:
    return (cfg().get("hq") or {}).get("hiring") or {}


def today() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")


def people(n: int) -> str:
    return f"{n} {'person' if n == 1 else 'people'}"


def quote(text: str, most: int) -> tuple[str, bool]:
    t = (text or "-").strip()
    cut = len(t) > most
    if cut:
        t = t[:most].rsplit(" ", 1)[0] + " …"
    return "> " + t.replace("\n", "\n> "), cut


async def private(it: discord.Interaction, view: discord.ui.LayoutView | None = None, text: str | None = None) -> None:
    """An answer only they see, in the main server."""
    if view is None:
        view = cards.CardView(cards.container(cards.text(text)), timeout=600)
    await it.response.send_message(view=view, ephemeral=True, allowed_mentions=NONE)


# ---------------------------------------------------------------- what players see
def member_card(r) -> cards.CardView:
    t = hr.text(r["team"])
    n = r["seats"]
    return cards.CardView(cards.container(
        cards.title(hr.name(r["team"]), t.get("job", "")),
        cards.text(f"We look for **{people(n)}**.\nThe form closes <t:{int(r['closes'])}:R>."),
        cards.row(ApplyButton(r["id"]), InfoButton(r["team"]), MineButton())), timeout=None)


def info_card(team: str) -> cards.CardView:
    h = hset()
    steps = "\n".join(f"{i}. {x}" for i, x in enumerate(h.get("steps") or [], 1))
    needs = list(h.get("needs") or []) + (["Your Roblox account linked"] if hr.need_roblox() else [])
    return cards.CardView(cards.container(
        cards.title("Is this for me?", hr.text(team).get("job", "")),
        cards.section("You need", "\n".join(f"- {x}" for x in needs)),
        cards.section("You get", h.get("you_get", "-")),
        cards.section("How it goes", steps),
        cards.small(h.get("fit", ""))), timeout=600)


def _inputs(items: list[dict]) -> list[tuple[str, discord.ui.TextInput]]:
    out = []
    for it in items[:5]:
        long = it.get("long", True)
        ti = discord.ui.TextInput(required=it.get("required", True), max_length=600 if long else 100,
                                  style=discord.TextStyle.paragraph if long else discord.TextStyle.short)
        out.append((it["q"], ti, discord.ui.Label(text=it["q"][:45], description=(it.get("hint") or "")[:100] or None,
                                                  component=ti)))
    return out


class PageModal(discord.ui.Modal):
    def __init__(self, rid: int, team: str, page: int, items: list[dict], last: bool):
        total = 1 if page == 1 and last else 2
        super().__init__(title=f"{crew.SHORT.get(team, team)}, page {page} of {total}"[:45], timeout=3600)
        self.rid, self.page, self.last = rid, page, last
        rows = _inputs(items)
        self.inputs = [(q, ti) for q, ti, _ in rows]
        for _, _, label in rows:
            self.add_item(label)

    async def on_submit(self, interaction: discord.Interaction):
        cog: Hiring = interaction.client.get_cog("Hiring")
        got = [(q, (ti.value or "").strip()) for q, ti in self.inputs]
        if not self.last:
            db.kv_set(f"form_draft:{interaction.user.id}", {"rid": self.rid, "got": got})
            return await private(interaction, cards.note("Page 1 is saved", "One more short page.", PageTwo(self.rid)))
        await cog.submit(interaction, self.rid, got, self.page)


class PageTwo(discord.ui.DynamicItem[discord.ui.Button], template=r"asbot:hire:two:(?P<rid>\d+)"):
    def __init__(self, rid: int):
        super().__init__(discord.ui.Button(label="Page 2", style=discord.ButtonStyle.primary, custom_id=f"asbot:hire:two:{rid}"))
        self.rid = rid

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["rid"]))

    async def callback(self, interaction: discord.Interaction):
        r = hr.get_round(self.rid)
        if not r or r["state"] != "open":
            return await private(interaction, text="This form is closed.")
        await interaction.response.send_modal(PageModal(self.rid, r["team"], 2, hr.text(r["team"]).get("questions") or [], True))


class ApplyButton(discord.ui.DynamicItem[discord.ui.Button], template=r"asbot:hire:apply:(?P<rid>\d+)"):
    def __init__(self, rid: int):
        super().__init__(discord.ui.Button(label="Apply", style=discord.ButtonStyle.primary, custom_id=f"asbot:hire:apply:{rid}"))
        self.rid = rid

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["rid"]))

    async def callback(self, interaction: discord.Interaction):
        await interaction.client.get_cog("Hiring").apply_start(interaction, self.rid)


class InfoButton(discord.ui.DynamicItem[discord.ui.Button], template=r"asbot:hire:info:(?P<team>[a-z]+)"):
    def __init__(self, team: str):
        super().__init__(discord.ui.Button(label="Is this for me?", style=discord.ButtonStyle.secondary,
                                           custom_id=f"asbot:hire:info:{team}"))
        self.team = team

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["team"])

    async def callback(self, interaction: discord.Interaction):
        await private(interaction, info_card(self.team))


class MineButton(discord.ui.DynamicItem[discord.ui.Button], template=r"asbot:hire:mine"):
    def __init__(self):
        super().__init__(discord.ui.Button(label="My form", style=discord.ButtonStyle.secondary, custom_id="asbot:hire:mine"))

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls()

    async def callback(self, interaction: discord.Interaction):
        await interaction.client.get_cog("Hiring").mine(interaction)


# ---------------------------------------------------------------- the try-out
def tryout_card(a, r) -> cards.CardView:
    """The DM with the tasks. The same card opens with My form when their DMs are closed."""
    ts, t = hr.tasks_of(r["team"]), hr.tryout(a["id"])
    parts = [cards.title("You're one step closer", f"Here is your try-out for **{hr.name(r['team'])}**.\n"
                         f"{len(ts)} small task{'' if len(ts) == 1 else 's'}, about 15 minutes. "
                         f"You have until <t:{int(t['until'])}:f>.")]
    parts += [cards.section(f"Task {i}", x["q"]) for i, x in enumerate(ts, 1)]
    parts += [cards.row(TryoutButton(a["id"])), cards.small("Your own words, please. Short is fine.")]
    return cards.CardView(cards.container(*parts), timeout=None)


class TryoutButton(discord.ui.DynamicItem[discord.ui.Button], template=r"asbot:hire:(?:iv:[01]|try):(?P<aid>\d+)"):
    """Also the buttons on interview DMs from before the try-out."""

    def __init__(self, aid: int):
        super().__init__(discord.ui.Button(label="Write my answers", style=discord.ButtonStyle.primary, custom_id=f"asbot:hire:try:{aid}"))
        self.aid = aid

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["aid"]))

    async def callback(self, interaction: discord.Interaction):
        a = hr.get_app(self.aid)
        r = hr.get_round(a["round_id"]) if a else None
        t = hr.tryout(self.aid) if r else None
        if not t or a["user_id"] != interaction.user.id or a["state"] != "interview":
            return await private(interaction, text="This try-out is closed.")
        if t["answers"]:
            return await private(interaction, text=hr.status_text(a, r))
        await interaction.response.send_modal(TryoutModal(self.aid, [x["q"] for x in hr.tasks_of(r["team"])]))


class TryoutModal(discord.ui.Modal, title="Your try-out"):
    def __init__(self, aid: int, qs: list[str]):
        super().__init__(timeout=3600)
        self.aid, self.qs, self.inputs = aid, qs[:3], []
        for i, q in enumerate(self.qs, 1):
            ti = discord.ui.TextInput(style=discord.TextStyle.paragraph, max_length=1200)
            self.inputs.append(ti)
            self.add_item(discord.ui.Label(text=f"Task {i}", description=q if len(q) <= 100 else q[:97] + "...", component=ti))
        self.pic = discord.ui.FileUpload(required=False, max_values=1)
        self.add_item(discord.ui.Label(text="A picture", description="Only when a task asks for one.", component=self.pic))

    async def on_submit(self, interaction: discord.Interaction):
        await cards.wait(interaction)
        pic = None
        for f in (self.pic.values or [])[:1]:
            if (f.content_type or "").startswith("image/") and f.size <= PIC_MAX:
                PICS.mkdir(parents=True, exist_ok=True)
                pic = f"{self.aid}.{(f.filename.rsplit('.', 1) + ['png'])[1][:5].lower()}"
                (PICS / pic).write_bytes(await f.read())
        ok = hr.answer_tryout(self.aid, [(q, (x.value or "").strip()) for q, x in zip(self.qs, self.inputs)], db.now(), pic)
        a = hr.get_app(self.aid)
        r = hr.get_round(a["round_id"])
        await cards.show(interaction, cards.note("Thank you" if ok else "We have your answers already", hr.status_text(a, r)))
        if ok:
            await interaction.client.get_cog("Hiring").answers_in(r)


# ---------------------------------------------------------------- what staff see (My Desk)
def age(days: int) -> str:
    return f"{days} days" if days < 60 else f"{days // 30} months" if days < 730 else f"{days // 365} years"


def fact_lines(a) -> str:
    f = json.loads(a["facts"])
    out = [f"Their Discord account is {age(f['account_days'])} old.", f"In our server for {age(f['server_days'])}."]
    if f.get("chat_days") is not None:
        out.append(f"Wrote something on {min(f['chat_days'], 7)} of the last 7 days.")
    out.append("No warnings." if not f["strikes"] else f"{f['strikes']} warning{'' if f['strikes'] == 1 else 's'}.")
    return "\n".join(out)


def form_parts(pairs: list[tuple[str, str]], most: int = WORDS) -> tuple[list, bool]:
    """The answers as quotes, cut to what fits on one card."""
    cap, cut_any, out = max(150, most // max(len(pairs), 1)), False, []
    for q, ans in pairs[:13]:
        body, cut = quote(ans, cap)
        cut_any |= cut
        out.append(cards.text(f"**{q if len(q) <= 120 else q[:119].rstrip() + '…'}**\n{body}"))
    return out, cut_any


def read_card(a, r, left: int) -> cards.CardView:
    """One form, no name."""
    answers, cut = form_parts(hr.answers(a))
    btns = [go("vote", f"{v}.{a['id']}", label=hr.VOTE_NAMES[v], main=v == "yes") for v in ("yes", "maybe", "no", "know")]
    more = [go("whole", f"{a['id']}.read", label="Read it all")] if cut else []
    return cards.CardView(cards.container(
        cards.title(f"Form {a['no']}, {hr.name(r['team'])}", "You don't see a name. That keeps it fair."),
        *answers, cards.text(fact_lines(a)), cards.row(*btns), cards.row(*more, go("desk", label="Back")),
        cards.small(f"Yes = knows the game, writes clear and kind, and has time on 3 days. {left} to read.")), timeout=900)


class NoModal(discord.ui.Modal, title="Why not?"):
    def __init__(self, aid: int):
        super().__init__(timeout=900)
        self.aid = aid
        self.why = discord.ui.TextInput(max_length=200, min_length=3)
        self.add_item(discord.ui.Label(text="One line", description="Only the people who read forms see it.", component=self.why))

    async def on_submit(self, interaction: discord.Interaction):
        await cards.wait(interaction)
        await interaction.client.get_cog("Hiring").voted(interaction, self.aid, "no", self.why.value)


class KindNoModal(discord.ui.Modal, title="Not this time"):
    def __init__(self, aid: int):
        super().__init__(timeout=900)
        self.aid = aid
        self.note = discord.ui.TextInput(max_length=200, required=False)
        self.add_item(discord.ui.Label(text="A tip for next time", description="They read it. You can leave it empty.",
                                       component=self.note))

    async def on_submit(self, interaction: discord.Interaction):
        await cards.wait(interaction)
        await interaction.client.get_cog("Hiring").answered(interaction, self.aid, "no", self.note.value)


class PickModal(discord.ui.Modal, title="Who gets the try-out?"):
    """The Head picks the forms by hand."""

    def __init__(self, rid: int):
        super().__init__(timeout=900)
        self.rid = rid
        r = hr.get_round(rid)
        first = {a["id"] for a in hr.best(rid)}
        opts = []
        for a in hr.ranking(rid)[:25]:
            s, n = hr.score(a["id"])
            opts.append(discord.SelectOption(label=f"Form {a['no']}", value=str(a["id"]), default=a["id"] in first,
                                             description="Nobody read it" if s is None else f"{s:.1f} of 2, read by {n}"))
        self.who = discord.ui.Select(options=opts, min_values=1, max_values=min(len(opts), max(hr.room(r), 1)))
        self.add_item(discord.ui.Label(text="Pick them", description="Two people for every seat at most.", component=self.who))

    async def on_submit(self, interaction: discord.Interaction):
        await cards.wait(interaction)
        await interaction.client.get_cog("Hiring").give_tryout(interaction, self.rid, [int(x) for x in self.who.values])


class OpenModal(discord.ui.Modal, title="New people"):
    """Open the form: how many people, how long."""

    def __init__(self, teams: list[str]):
        super().__init__(timeout=900)
        self.team = None
        if len(teams) > 1:
            self.team = discord.ui.Select(options=[discord.SelectOption(label=hr.name(t), value=t) for t in teams])
            self.add_item(discord.ui.Label(text="Which department?", component=self.team))
        self.only = teams[0]
        self.n = discord.ui.Select(options=[discord.SelectOption(label=people(i), value=str(i), default=i == 2) for i in range(1, 7)])
        self.days = discord.ui.Select(options=[discord.SelectOption(label=f"{i} days", value=str(i), default=i == 7) for i in (3, 5, 7, 10, 14)])
        self.add_item(discord.ui.Label(text="How many do you need?", component=self.n))
        self.add_item(discord.ui.Label(text="How long is the form open?", component=self.days))

    async def on_submit(self, interaction: discord.Interaction):
        await cards.wait(interaction)
        cog: Hiring = interaction.client.get_cog("Hiring")
        team = self.team.values[0] if self.team and self.team.values else self.only
        msg = await cog.open(interaction.user, team, int((self.n.values or ["2"])[0]), int((self.days.values or ["7"])[0]))
        await interaction.client.get_cog("Desk").open(interaction, msg)


class OldHireButton(discord.ui.DynamicItem[discord.ui.Button],
                    template=r"asbot:hire:(?P<act>r:[a-z]+|v:[a-z]+|d:[a-z]+|full|ask|open):(?P<n>\d+)"):
    """Round cards, vote cards and interview threads from before: they open My Desk, the work waits there."""

    def __init__(self, act: str, n: int):
        super().__init__(discord.ui.Button(label="Start", custom_id=f"asbot:hire:{act}:{n}"))

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["act"], int(match["n"]))

    async def callback(self, interaction: discord.Interaction):
        await interaction.client.get_cog("Desk").open(interaction)


# ---------------------------------------------------------------- the cog
class Hiring(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        hr.tables()
        bot.add_dynamic_items(ApplyButton, InfoButton, MineButton, PageTwo, TryoutButton, OldHireButton)
        self.loop.start()

    def cog_unload(self):
        self.loop.cancel()

    # ---- helpers ----
    def main(self) -> discord.Guild | None:
        return self.bot.get_guild(main_guild_id())

    def hq(self) -> discord.Guild | None:
        gid = hqmod.conf().get("guild_id")
        return self.bot.get_guild(int(gid)) if gid else None

    async def dm(self, uid: int, view: discord.ui.LayoutView) -> bool:
        try:
            u = self.bot.get_user(uid) or await self.bot.fetch_user(uid)
            await u.send(view=view)
            return True
        except discord.HTTPException:
            return False

    async def hq_log(self, text: str) -> None:
        c = self.bot.get_cog("HQ")
        if c:
            await c.hq_log(text)

    def runs(self, uid: int, team: str) -> bool:
        return hr.can_run(uid, team, crew.all_seats(), hqmod.is_boss(uid))

    def reads(self, uid: int, team: str) -> bool:
        return hr.can_review(uid, team, crew.all_seats(), hqmod.is_boss(uid))

    async def desk(self, it: discord.Interaction, notice: str = "") -> None:
        await self.bot.get_cog("Desk").open(it, notice)

    async def invite(self, uid: int) -> str:
        """A one-use link to Staff HQ, when they aren't in there yet."""
        g = self.hq()
        if g is None or g.get_member(uid):
            return ""
        start = channel(g, "start_here")
        try:
            inv = await start.create_invite(max_uses=1, max_age=7 * 86400, unique=True, reason=f"hired {uid}") if start else None
        except discord.HTTPException as e:
            log.warning("hiring invite %s: %s", uid, e)
            return ""
        return inv.url if inv else ""

    # ---- #now-hiring ----
    def hiring_channel(self):
        g = self.main()
        cid = db.kv_get(HIRING_CH)
        return g.get_channel(cid) if g and cid else None

    async def ensure_channel(self):
        ch = self.hiring_channel()
        if ch:
            return ch
        g = self.main()
        if g is None:
            return None
        ann = channel(g, "announcements")
        cat = ann.category if ann else None
        ow = dict(cat.overwrites) if cat else {g.default_role: discord.PermissionOverwrite(send_messages=False)}
        try:
            ch = await g.create_text_channel("now-hiring", category=cat, overwrites=ow, topic=TOPIC, reason="the hiring form is open")
        except discord.HTTPException as e:
            log.warning("hiring channel: %s", e)
            return None
        db.kv_set(HIRING_CH, ch.id)
        try:
            await ch.move(beginning=True, category=cat, sync_permissions=bool(cat), reason="hiring: top of the category")
        except discord.HTTPException as e:
            log.warning("hiring channel move: %s", e)
        return ch

    async def tidy_channel(self) -> None:
        """No open form = no #now-hiring."""
        if hr.open_rounds():
            return
        ch = self.hiring_channel()
        if ch:
            try:
                await ch.delete(reason="hiring: every form is closed")
            except discord.HTTPException as e:
                log.warning("hiring channel delete: %s", e)
                return
        db.kv_set(HIRING_CH, None)

    # ---- opening and closing ----
    async def open(self, actor: discord.abc.User, team: str, seats_n: int, days: int, announce: bool = True, ring: bool = True) -> str:
        """`announce` = a line in #announcements too. `ring` = ping the people who want hiring alerts."""
        if not self.runs(actor.id, team):
            return f"Only the Head of {hr.name(team)}, Kian or Dalz can open this form."
        if not hr.tasks_of(team):
            return f"Write the try-out of {hr.name(team)} first: **More**, then **My department**."
        err, rid = hr.open_round(team, seats_n, days, actor.id, db.now())
        if err:
            return err
        r = hr.get_round(rid)
        ch = await self.ensure_channel()
        if ch is None:
            hr.set_round(rid, state="done", closed_at=db.now())
            return "I couldn't make #now-hiring in the main server. Nothing was opened."
        ping = role(self.main(), "ping_hiring") if ring else None
        try:
            msg = await ch.send(view=member_card(r), allowed_mentions=NONE)
            hr.set_round(rid, post_msg=msg.id)
            if ping:                                    # the new card style has no line above it: the ping goes under it
                await ch.send(ping.mention, allowed_mentions=discord.AllowedMentions(roles=[ping]))
        except discord.HTTPException as e:
            log.warning("hiring card %s: %s", rid, e)
        if announce and hset().get("announce", True):
            ann = channel(self.main(), "announcements")
            if ann:
                try:
                    await ann.send(f"We are looking for **{people(seats_n)}** in **{hr.name(team)}**. Apply in {ch.mention} "
                                   f"before <t:{int(r['closes'])}:D>.", allowed_mentions=NONE)
                except discord.HTTPException as e:
                    log.warning("hiring announcement: %s", e)
        crew.work(actor.id, "hiring_open", f"hireopen:{rid}")
        await self.hq_log(f"Hiring: the form of {hr.name(team)} is open for {days} days, {people(seats_n)}, by <@{actor.id}>")
        return (f"The form is open in {ch.mention} until <t:{int(r['closes'])}:D>. New forms show up on your desk by themselves.")

    async def close(self, rid: int, early: str | None, by: int | None = None) -> bool:
        if not hr.close_round(rid, db.now(), early):
            return False
        r = hr.get_round(rid)
        ch = self.hiring_channel()
        if ch and r["post_msg"]:
            try:
                await ch.get_partial_message(r["post_msg"]).delete()
            except discord.HTTPException:
                pass
        await self.tidy_channel()
        hr.maybe_done(rid)
        await self.hq_log(f"Hiring: the form of {hr.name(r['team'])} closed" + (f" by <@{by}>" if by else "")
                          + f", {hr.count(rid)} sent")
        return True

    async def go_hire(self, it: discord.Interaction, arg: str) -> None:
        """More, New people: open the form, or see how it goes."""
        uid = it.user.id
        teams = [t for t in crew.NAMES if self.runs(uid, t)]
        if not teams:
            return await self.desk(it, "Heads look for new people.")
        live = [r for r in (hr.live_round(t) for t in teams) if r]
        free = [t for t in teams if t not in {r["team"] for r in live}]
        if not live or arg == "new":
            ready = [t for t in free or teams if hr.tasks_of(t)]
            if not ready:                       # the try-out comes first: show where to write it, not a form that says no
                return await cards.show(it, cards.note(
                    "First the try-out", "New people get 3 small tasks before you hire them. Write those first, then open the form.",
                    go("team", label="Write it", main=True), go("more", label="Back")))
            return await it.response.send_modal(OpenModal(ready))
        parts = [cards.title("New people")]
        for r in live:
            n = hr.count(r["id"])
            sent = f"{n} form{'' if n == 1 else 's'} so far."
            if r["state"] == "open":
                parts.append(cards.pick(f"**{hr.name(r['team'])}**\nOpen until <t:{int(r['closes'])}:D>. {sent}",
                                        go("shut", str(r["id"]), label="Close now")))
            else:
                parts.append(cards.text(f"**{hr.name(r['team'])}**\nClosed. {people(hr.count(r['id'], hr.LIVE))} wait for an "
                                        f"answer before <t:{int(hr.answer_by(r))}:D>."))
        btns = [go("hire", "new", label="Open another form", main=True)] if free else []
        await cards.show(it, cards.CardView(cards.container(*parts, cards.row(*btns, go("more", label="Back"))), timeout=900))

    async def go_shut(self, it: discord.Interaction, arg: str) -> None:
        r = hr.get_round(int(arg))
        if not r or not self.runs(it.user.id, r["team"]):
            return await self.desk(it)
        await cards.wait(it)
        done = await self.close(r["id"], "early", it.user.id)
        await self.desk(it, "The form is closed. Next: read them all." if done else "It was closed already.")

    # ---- sending a form (main server) ----
    def joined(self, user: discord.abc.User) -> float | None:
        """When they joined the MAIN server (the button may be pressed in a DM)."""
        g = self.main()
        m = user if isinstance(user, discord.Member) and g and user.guild.id == g.id else (g.get_member(user.id) if g else None)
        return m.joined_at.timestamp() if m and m.joined_at else None

    async def apply_start(self, it: discord.Interaction, rid: int):
        m = it.user
        err = hr.check(m.id, rid, self.joined(m), m.created_at.timestamp(), db.now())
        if err:
            return await private(it, cards.note("Not yet", err))
        r = hr.get_round(rid)
        t = hr.text(r["team"])
        await it.response.send_modal(PageModal(rid, r["team"], 1, t.get("page1") or [], last=not t.get("questions")))

    async def submit(self, it: discord.Interaction, rid: int, last: list, page: int) -> None:
        m = it.user
        got = last
        if page == 2:
            first = db.kv_get(f"form_draft:{m.id}") or {}
            if first.get("rid") != rid:
                return await private(it, cards.note("Page 1 got lost", "Sorry. Press **Apply** once more.", ApplyButton(rid)))
            got = [tuple(x) for x in first["got"]] + last
        await cards.wait(it)
        now = db.now()
        joined = self.joined(m)
        err = hr.check(m.id, rid, joined, m.created_at.timestamp(), now)
        if err:
            return await cards.show(it, cards.note("Not yet", err))
        hr.add_app(rid, m.id, got, hr.facts(m.id, joined, m.created_at.timestamp(), now), now)
        db.kv_set(f"form_draft:{m.id}", None)
        r = hr.get_round(rid)
        by = f"<t:{int(hr.answer_by(r))}:D>"
        card = cards.note("We have your form", f"Two people read it without your name.\nYou hear from us before {by}, also when "
                          "it is a no.", small_line="Press **My form** in #now-hiring, or use /application, to see where it is.")
        await cards.show(it, card)
        await self.dm(m.id, card)
        if hr.count(rid) >= hr.settings()["cap"]:
            await self.close(rid, "full")

    async def mine(self, it: discord.Interaction) -> None:
        """My form: where it is, and the way on when something waits for them."""
        a = hr.latest_app(it.user.id)
        r = hr.get_round(a["round_id"]) if a else None
        t = hr.tryout(a["id"]) if r and a["state"] == "interview" else None
        if t and not t["answers"] and t["until"] > db.now():
            return await private(it, tryout_card(a, r))
        btns = []
        s = crew.get(it.user.id)
        if r and a["state"] == "hired" and s and s.status == "active":
            url = await self.invite(it.user.id)
            if url:
                btns.append(discord.ui.Button(label="Open Staff HQ", url=url))
        await private(it, cards.note("My form", hr.status_text(a, r), *btns))

    async def show_open(self, it: discord.Interaction) -> None:
        """The old Apply buttons (Help Center, /help) land here."""
        rounds = hr.open_rounds()
        if not rounds:
            return await private(it, cards.note("No form is open right now", "Turn on **Hiring alerts** in #rules-and-verify. "
                                                "Then you hear about the next one."))
        ch = db.kv_get(HIRING_CH)
        await private(it, cards.note("We are looking for people", "\n".join(hr.name(r["team"]) for r in rounds)
                                     + (f"\nApply in <#{ch}>." if ch else "")))

    @app_commands.command(name="application", description="Where is my staff form?")
    async def application(self, interaction: discord.Interaction):
        await self.mine(interaction)

    # ---- reading (My Desk) ----
    async def read_forms(self, it: discord.Interaction, rid: int = 0, notice: str = "") -> None:
        uid = it.user.id
        n, first = hr.to_read(uid)
        r = hr.get_round(first) if first else None
        if r is None or not self.reads(uid, r["team"]):
            return await self.desk(it, notice or "Every form is read. Thank you.")
        a = next(x for x in hr.unread(first, uid) if x["state"] == "review")
        await cards.show(it, read_card(a, r, n))

    async def go_vote(self, it: discord.Interaction, arg: str) -> None:
        v, _, aid = arg.partition(".")
        if v == "no":
            return await it.response.send_modal(NoModal(int(aid)))
        await cards.wait(it)
        await self.voted(it, int(aid), v, None)

    async def voted(self, it: discord.Interaction, aid: int, v: str, why: str | None) -> None:
        a = hr.get_app(aid)
        r = hr.get_round(a["round_id"]) if a else None
        if not r or not self.reads(it.user.id, r["team"]):
            return await self.desk(it, "Seniors and Heads read forms.")
        err = hr.vote(aid, it.user.id, v, why, db.now())
        if err is None and not hr.to_read(it.user.id)[0]:
            return await self.desk(it, "That was the last form. Thank you.")
        await self.read_forms(it, r["id"], err or "")

    async def go_whole(self, it: discord.Interaction, arg: str) -> None:
        """Long answers, whole. Forms of 4000 letters and more come in two or three cards."""
        aid, _, rest = arg.partition(".")
        back, _, page = rest.partition(".")
        a = hr.get_app(int(aid))
        r = hr.get_round(a["round_id"]) if a else None
        if not r or not self.reads(it.user.id, r["team"]):
            return await self.desk(it)
        pages, cur, size = [], [], 0
        for q, ans in hr.answers(a):
            t = f"**{q[:120]}**\n{quote(ans, 700)[0]}"
            if cur and size + len(t) > 3000:
                pages.append(cur)
                cur, size = [], 0
            cur.append(cards.text(t))
            size += len(t)
        pages.append(cur)
        i = min(int(page or 0), len(pages) - 1)
        btns = [go("whole", f"{a['id']}.{back}.{i + 1}", label="Next page", main=True)] if i + 1 < len(pages) else []
        btns.append(go("forms", str(r["id"]), label="Back") if back == "read" else go("decide", str(r["id"]), label="Back"))
        await cards.show(it, cards.CardView(cards.container(cards.title(f"Form {a['no']}"), *pages[i], cards.row(*btns)), timeout=900))

    # ---- deciding (My Desk) ----
    async def decide(self, it: discord.Interaction, rid: int, notice: str = "") -> None:
        r = hr.get_round(rid)
        if not r or not self.runs(it.user.id, r["team"]):
            return await self.desk(it, notice)
        what, n = hr.stage(r)
        if what == "pick":
            return await cards.show(it, self.pick_card(r, notice))
        if what == "answers":
            return await self.show_answer(it, r, hr.next_answer(rid), notice)
        if what == "rest":
            return await cards.show(it, self.rest_card(r, n, notice))
        await self.desk(it, notice or "Nothing to decide right now.")

    def pick_card(self, r, notice: str = "") -> cards.CardView:
        top, best = hr.ranking(r["id"]), hr.best(r["id"])
        ids = {a["id"] for a in best}
        lines = []
        for a in top[:10]:
            s, n = hr.score(a["id"])
            lines.append((f"**Form {a['no']}**" if a["id"] in ids else f"Form {a['no']}")
                         + (f": {s:.1f} of 2" if s is not None else ": nobody read it"))
        more = f"\nAnd {len(top) - 10} more." if len(top) > 10 else ""
        return cards.CardView(cards.container(
            cards.small(notice) if notice else None,
            cards.title("Who gets the try-out?", f"{people(len(top))} sent a form for **{hr.name(r['team'])}**. "
                        f"You need {people(r['seats'] - hr.count(r['id'], ('hired',)))}."),
            cards.text("\n".join(lines) + more),
            cards.row(go("trial", str(r["id"]), label=f"Send it to the best {len(best)}" if len(best) > 1 else "Send it to the best one", main=True),
                      go("choose", str(r["id"]), label="Pick myself"), go("desk", label="Back")),
            cards.small("The bot sends them the tasks. Their answers come back to your desk.")), timeout=900)

    def rest_card(self, r, n: int, notice: str = "") -> cards.CardView:
        free = r["seats"] - hr.count(r["id"], ("hired",))
        btns = [go("rest", str(r["id"]), label="Send it", main=True)]
        if free > 0:
            btns.append(go("choose", str(r["id"]), label="Give someone a try-out"))
        return cards.CardView(cards.container(
            cards.small(notice) if notice else None,
            cards.title(f"Answer the other {n}" if n > 1 else "Answer the last one",
                        "They get a kind message, and the day they can try again."),
            cards.row(*btns, go("desk", label="Back"))), timeout=900)

    async def show_answer(self, it: discord.Interaction, r, a, notice: str = "") -> None:
        """One try-out: the tasks, their answers, hire or not this time."""
        from .. import teamset
        t = hr.tryout(a["id"])
        s, n = hr.score(a["id"])
        head = [cards.small(notice) if notice else None,
                cards.title(names.plain(a["user_id"]), f"Try-out for **{hr.name(r['team'])}**"
                            + (f"\nTheir form: {s:.1f} of 2" if s is not None else ""))]
        files, parts = [], []
        btns = [go("yes", str(a["id"]), label="Hire", main=True), go("nope", str(a["id"]), label="Not this time")]
        if t["answers"]:
            parts, _ = form_parts([tuple(x) for x in json.loads(t["answers"])], 2200)
            good = (teamset.get(r["team"], "tryout") or {}).get("good")
            if t["picture"] and (PICS / t["picture"]).exists():
                files = [discord.File(io.BytesIO((PICS / t["picture"]).read_bytes()), t["picture"])]
                parts.append(discord.ui.MediaGallery(discord.MediaGalleryItem(f"attachment://{t['picture']}")))
            if good:
                parts.append(cards.section("What a good answer has", good[:700]))
        else:
            parts = [cards.text("No answer. The time is over.")]
            btns = [go("nope", str(a["id"]), label="Not this time", main=True), go("extra", str(a["id"]), label="2 more days")]
        view = cards.CardView(cards.container(*head, *parts, cards.row(*btns, go("whole", f"{a['id']}.pick", label="Their form"),
                                                                       go("desk", label="Back"))), timeout=900)
        await cards.show(it, view, files)

    def mine_to_decide(self, uid: int, aid: int):
        a = hr.get_app(aid)
        r = hr.get_round(a["round_id"]) if a else None
        return (a, r) if r and self.runs(uid, r["team"]) else (None, None)

    async def go_trial(self, it: discord.Interaction, arg: str) -> None:
        await cards.wait(it)
        await self.give_tryout(it, int(arg), [a["id"] for a in hr.best(int(arg))])

    async def go_choose(self, it: discord.Interaction, arg: str) -> None:
        r = hr.get_round(int(arg))
        if not r or not self.runs(it.user.id, r["team"]) or not hr.ranking(r["id"]):
            return await self.desk(it)
        if not hr.room(r):
            return await self.desk(it, "All seats have enough people in the try-out.")
        await it.response.send_modal(PickModal(r["id"]))

    async def give_tryout(self, it: discord.Interaction, rid: int, ids: list[int]) -> None:
        r = hr.get_round(rid)
        if not r or not self.runs(it.user.id, r["team"]):
            return await self.desk(it)
        n, closed = 0, 0
        for aid in ids[:max(hr.room(r), 0)]:
            if hr.send_tryout(aid, db.now()):
                n += 1
                a = hr.get_app(aid)
                if not await self.dm(a["user_id"], tryout_card(a, r)):
                    closed += 1
        crew.work(it.user.id, "hiring_decide", f"hiretry:{rid}")
        await self.hq_log(f"Hiring: {people(n)} got the try-out of {hr.name(r['team'])}, by <@{it.user.id}>")
        await self.desk(it, f"Sent to {people(n)}. They have {hr.settings()['tryout_days']} days."
                        + (f" {closed} of them can't get DMs: they find it with **My form** in the main server." if closed else ""))

    async def answers_in(self, r) -> None:
        """A try-out came back: tell the person who decides."""
        for uid in hr.runners(r["team"]):
            if db.kv_get(f"tryout_dm:{uid}") == today():      # one message a day, the desk shows them all
                continue
            db.kv_set(f"tryout_dm:{uid}", today())
            await self.dm(uid, cards.note("A try-out is in", f"Somebody wants to join {hr.name(r['team'])}.",
                                          go("decide", str(r["id"]), label="Start", main=True)))

    async def go_extra(self, it: discord.Interaction, arg: str) -> None:
        a, r = self.mine_to_decide(it.user.id, int(arg))
        if a is None:
            return await self.desk(it)
        await cards.wait(it)
        hr.more_time(a["id"], db.now())
        await self.dm(a["user_id"], tryout_card(a, r))
        await self.decide(it, r["id"], "They got 2 more days.")

    async def go_yes(self, it: discord.Interaction, arg: str) -> None:
        await cards.wait(it)
        await self.answered(it, int(arg), "yes", None)

    async def go_nope(self, it: discord.Interaction, arg: str) -> None:
        await it.response.send_modal(KindNoModal(int(arg)))

    async def answered(self, it: discord.Interaction, aid: int, what: str, note: str | None) -> None:
        a, r = self.mine_to_decide(it.user.id, aid)
        if a is None:
            return await self.desk(it)
        msg = await self.hire(it.user, aid) if what == "yes" else await self.decline(it.user, aid, note)
        hr.maybe_done(r["id"])
        await self.decide(it, r["id"], msg)

    async def go_rest(self, it: discord.Interaction, arg: str) -> None:
        r = hr.get_round(int(arg))
        if not r or not self.runs(it.user.id, r["team"]):
            return await self.desk(it)
        await cards.wait(it)
        n = 0
        for a in hr.the_rest(r["id"]):
            n += bool(await self.decline(it.user, a["id"], None, quiet=True))
        hr.maybe_done(r["id"])
        await self.desk(it, f"{people(n)} got a kind answer. Everyone knows now.")

    async def hire(self, actor: discord.abc.User, aid: int) -> str:
        err = hr.can_hire(aid, hqmod.is_boss(actor.id))
        if err:
            return err
        a = hr.get_app(aid)
        r = hr.get_round(a["round_id"])
        c = self.bot.get_cog("HQ")
        if c is None:
            return "Staff HQ is off."
        uid = a["user_id"]
        try:
            user = (self.main().get_member(uid) if self.main() else None) or await self.bot.fetch_user(uid)
        except discord.HTTPException:
            return "I can't find that Discord account any more."
        text = await c.set_seat(actor, user, r["team"], "trainee", "Hired")
        s = crew.get(uid)
        if not (s and s.status == "active" and s.team == r["team"]):
            return text
        if not hr.decide(aid, "hired", actor.id, None, db.now()):
            return "Someone answered this one already."
        self.forget_picture(aid)
        crew.work(actor.id, "hiring_decide", f"hiredecide:{aid}")
        await self.hq_log(f"Hired: <@{uid}> as {crew.title(r['team'], 'trainee')} by <@{actor.id}>")
        return f"Hired: {names.plain(uid)}. The bot takes it from here."

    async def decline(self, actor: discord.abc.User, aid: int, note: str | None, quiet: bool = False) -> str | bool:
        a = hr.get_app(aid)
        r = hr.get_round(a["round_id"]) if a else None
        if not r or not hr.decide(aid, "declined", actor.id, note, db.now()):
            return False if quiet else "Someone answered this one already."
        a = hr.get_app(aid)
        self.forget_picture(aid)
        again = a["decided"] + hr.settings()["cooldown_days"] * hr.DAY
        await self.dm(a["user_id"], cards.note(
            "Not this time", f"Thank you for your form for **{hr.name(r['team'])}**, and for the time you took.\n"
            + (f"A tip from us: {a['note']}\n" if a["note"] else "") + f"You can try again from <t:{int(again)}:D>."))
        if quiet:
            return True
        crew.work(actor.id, "hiring_decide", f"hiredecide:{aid}")
        return "They got a kind message."

    @staticmethod
    def forget_picture(aid: int) -> None:
        t = hr.tryout(aid)
        if t and t["picture"]:
            (PICS / t["picture"]).unlink(missing_ok=True)

    # ---- the clock ----
    @tasks.loop(minutes=5)
    @guarded
    async def loop(self):
        now = db.now()
        for r in hr.due_to_close(now):
            await self.close(r["id"], None)
        if not hr.open_rounds() and db.kv_get(HIRING_CH):
            await self.tidy_channel()
        day = today()
        for r, waiting, kian in hr.reminders(now):
            key = f"hire_nudge:{r['id']}"
            if db.kv_get(key) == day or not hr.stage(r, now)[0]:
                continue
            db.kv_set(key, day)
            card = cards.note("People wait for an answer", f"{people(waiting)} sent a form for **{hr.name(r['team'])}**. We promised "
                              f"an answer before <t:{int(hr.answer_by(r))}:D>.", go("decide", str(r["id"]), label="Start", main=True))
            for uid in dict.fromkeys(hr.runners(r["team"]) + (hqmod.director() if kian else [])):
                await self.dm(uid, card)
        if db.kv_get("hire_purge") != day:
            db.kv_set("hire_purge", day)
            for p in hr.purge(now):
                (PICS / p).unlink(missing_ok=True)

    @loop.before_loop
    async def _ready(self):
        await self.bot.wait_until_ready()


class HiringHQ(commands.Cog):
    """/hiring lives in Staff HQ only. It does the same as My Desk, More, New people."""
    hiring = app_commands.Group(name="hiring", description="Look for new people")

    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @hiring.command(name="open", description="Open the form for new people")
    async def open_cmd(self, interaction: discord.Interaction):
        await self.bot.get_cog("Hiring").go_hire(interaction, "-")


async def setup(bot):
    await bot.add_cog(Hiring(bot))
    gid = hqmod.conf().get("guild_id")
    if gid:
        await bot.add_cog(HiringHQ(bot), guilds=[discord.Object(int(gid))])
