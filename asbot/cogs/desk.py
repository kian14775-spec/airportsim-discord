"""My Desk: one private card with one thing to do. **Start** does it, then the card shows the next thing.

What is next is decided in asbot/guide.py. This file shows it, and everything that hangs on the same card:
Something else (the rest of the list), Ask for help and Emergency (cogs/asks.py), More (staff card, handbook, profile,
away, people, settings, leave the team).
Also here: the dashboard (#dashboard, layout key duty_board), being away, the staff card picture, the private pictures
for Heads, the grey "?" on cards and `/staffcheck` for the main server."""
from __future__ import annotations

import asyncio
import io
import logging
from datetime import datetime, timedelta, timezone

import discord
from discord import app_commands
from discord.ext import commands, tasks

from .. import (cards, crew, db, exits, guide, handbook, idcard, missions, names, opsart, opsdata, records,
                signoff)
from ..core import guarded, http, is_staff, role as role_by_key, channel as channel_by_key
from . import hq as hqmod

log = logging.getLogger(__name__)
STRIP = "my-desk.png"         # the small picture on top of My Desk (opsart.desk_strip)
BOARD_ART = "board_ops.gif"   # a short looping GIF: the live dots pulse, so the board never looks frozen
WORKING = ("task", "hold", "sign", "ticket", "again", "hand", "right", "wrong", "stepped", "quiz", "got", "page")     # pressing one of these = you are here now


def today(now: float | None = None) -> str:
    return datetime.fromtimestamp(now or db.now(), timezone.utc).strftime("%Y-%m-%d")


def nice(day: str) -> str:
    """"2026-12-20" -> "Sun 20 Dec"."""
    d = datetime.fromisoformat(day)
    return f"{d:%a} {d.day} {d:%b}"


def local_time(tz_min: int, now: float | None = None) -> str:
    t = datetime.fromtimestamp(now or db.now(), timezone.utc) + timedelta(minutes=tz_min)
    return f"{t:%H:%M} ({crew.tz_text(tz_min)})"


def week_marks(uid: int, now: float | None = None) -> list[str]:
    """Monday..Sunday of this week: work / leave / none / future."""
    now = now or db.now()
    wk = crew.this_week(now)
    a, _ = crew.week_bounds(wk)
    done = set(crew.active_days(uid, wk))
    out = []
    for i in range(7):
        d = today(a + i * 86400)
        if d in done:
            out.append("work")
        elif crew.on_leave_now(uid, d):
            out.append("leave")
        elif d > today(now):
            out.append("future")
        else:
            out.append("none")
    return out


def can_see(viewer: int, target: int) -> bool:
    """Stats: the person, anyone above them in the chain, the bosses."""
    if viewer == target or hqmod.is_boss(viewer):
        return True
    seats = crew.all_seats()
    return any(viewer in lv for lv in crew.chain(target, seats, hqmod.director(), hqmod.founders()))


def stamps_for(uid: int, streak: int) -> list[str]:
    """Small stamps on the staff card, for real milestones."""
    out = []
    n = crew.finished(uid)
    for k in (500, 250, 100, 50, 10):
        if n >= k:
            out.append(f"{k} TASKS")
            break
    if db.kv_get(f"mentor:{uid}"):
        out.append("BUDDY")
    if streak >= 4:
        out.append(f"{streak} WEEKS IN A ROW")
    return out


RANKS = {"trainee": "Trainee", "junior": "Staff", "senior": "Senior", "supervisor": "Senior", "head": "Head", "ops": "Head"}

# My Desk -> More: (act, title, line, button). Who sees what: Desk.more_items
MORE = {"file": ("My staff card", "Your title, your number and what you did.", "Open"),
        "book": ("Handbook", "Short pages about how everything works.", "Open"),
        "profile": ("My profile", "Your devices, your languages and your time.", "Open"),
        "away": ("I'm away", "School, a holiday or just a break. Nothing counts then.", "Pick days"),
        "back": ("I'm back", "End your time off now.", "I'm back"),
        "plan": ("Plan a test session", "Everyone tests the same thing together.", "Plan"),
        "event": ("Plan an event", "The bot makes the post, the reminder, the start and the end.", "Plan"),
        "people": ("My people", "Who is here, who is away, and everyone's week.", "Open"),
        "hire": ("New people", "Open the form, or see who sent one.", "Open"),
        "team": ("My department", "Training, quiz, try-out and hiring questions.", "Open"),
        "bye": ("Leave the team", "No hard feelings. You can come back.", "Leave"),
        "stay": ("You are leaving", "Changed your mind? You can still stay.", "I'll stay")}


class GoButton(discord.ui.DynamicItem[discord.ui.Button], template=r"asbot:go:(?P<act>[a-z]+):(?P<arg>.+)"):
    """Every button that opens something on My Desk, on any card and in any DM. The label is part of the button, so it
    stays the same after a restart."""

    def __init__(self, act: str, arg: str = "-", label: str = "Start", main: bool = False, danger: bool = False):
        style = (discord.ButtonStyle.danger if danger else discord.ButtonStyle.primary if main or act == "desk" and label == "Start"
                 else discord.ButtonStyle.secondary)
        super().__init__(discord.ui.Button(label=str(label)[:80], style=style, custom_id=f"asbot:go:{act}:{arg}"[:100]))
        self.act, self.arg = act, str(arg)

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["act"], match["arg"], label=item.label or "Start", main=item.style == discord.ButtonStyle.primary,
                   danger=item.style == discord.ButtonStyle.danger)

    async def callback(self, interaction: discord.Interaction):
        cog: Desk = interaction.client.get_cog("Desk")
        await cog.go(interaction, self.act, self.arg)


class OldDeskButton(discord.ui.DynamicItem[discord.ui.Button], template=r"asbot:hqdesk:(?P<act>[a-z]+)"):
    """Buttons on cards and DMs from before the one-button desk. They all still do something useful."""
    NOW = {"leave": "away", "handbook": "book", "read": "setup", "agree": "setup", "setup": "setup", "raise": "help",
           "resign": "bye", "unresign": "stay", "id": "file", "tz": "profile", "profile": "profile", "back": "back",
           "plan": "plan", "team": "team"}

    def __init__(self, act: str):
        super().__init__(discord.ui.Button(label="Start", custom_id=f"asbot:hqdesk:{act}"))
        self.act = act

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["act"])

    async def callback(self, interaction: discord.Interaction):
        cog: Desk = interaction.client.get_cog("Desk")
        await cog.go(interaction, self.NOW.get(self.act, "desk"), "-")


class OldButton(discord.ui.DynamicItem[discord.ui.Button], template=r"asbot:(?P<rest>leave:.+|opsfile|dvg:.+|qas:.+|"
                                                                    r"report:note:.+|tp:\d+|tq:.+|tower:help:\d+|qss:plan.*|"
                                                                    r"radar:.+|duty:.+|dr:.+|dp:.+|app:.+|creator:guide|bug:.+|"
                                                                    r"desk:(?:pick|report)|event:plan)"):
    """Buttons on cards from before December 2026. Whoever presses one lands on their desk, where the same thing waits."""

    def __init__(self, rest: str):
        super().__init__(discord.ui.Button(label="Start", custom_id=f"asbot:{rest}"[:100]))
        self.rest = rest

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["rest"])

    async def callback(self, interaction: discord.Interaction):
        cog: Desk = interaction.client.get_cog("Desk")
        if self.rest.startswith("leave:"):
            return await cog.go(interaction, "sign")
        await cog.open(interaction, "That card is from before. Everything is on your desk now.")


def help_button(topic: str) -> discord.ui.Button:
    return discord.ui.Button(label="?", style=discord.ButtonStyle.secondary, custom_id=f"asbot:help:{topic}")


class HelpButton(discord.ui.DynamicItem[discord.ui.Button], template=r"asbot:help:(?P<topic>[a-z_]+)"):
    def __init__(self, topic: str):
        super().__init__(help_button(topic))
        self.topic = topic

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["topic"])

    async def callback(self, interaction: discord.Interaction):
        page = handbook.index(self.topic[3:]) if self.topic.startswith("hb_") else None
        if page is not None:
            from .hqguide import chapter_view
            return await cards.show(interaction, chapter_view(interaction.guild_id, page, interaction.user.id))
        body = handbook.help_text(self.topic) or "This card explains itself.\nStill stuck? Ask in {#crew_room}."
        await cards.show(interaction, cards.note("How this works", hqmod.hq_links(body)))


# ---------------------------------------------------------------- away
LENGTHS = ((2, "2 days"), (3, "3 days"), (5, "5 days"), (7, "1 week"), (10, "10 days"), (14, "2 weeks"), (21, "3 weeks"),
           (30, "1 month"), (45, "6 weeks"), (60, "2 months"), (90, "3 months"))


class AwayModal(discord.ui.Modal, title="I'm away"):
    """Two menus, no typing and no reason needed."""

    def __init__(self, cog: "Desk"):
        super().__init__(timeout=900)
        self.cog = cog
        now = db.now()
        opts = []
        for i in range(25):
            d = today(now + i * 86400)
            opts.append(discord.SelectOption(label="Today" if i == 0 else "Tomorrow" if i == 1 else nice(d), value=d, default=i == 0))
        self.first = discord.ui.Select(options=opts)
        self.long = discord.ui.Select(options=[discord.SelectOption(label=t, value=str(n), default=n == 7) for n, t in LENGTHS])
        self.add_item(discord.ui.Label(text="From when?", component=self.first))
        self.add_item(discord.ui.Label(text="How long?", component=self.long,
                                       description="You don't have to say why. Back early? Press I'm back."))

    async def on_submit(self, interaction: discord.Interaction):
        await cards.wait(interaction)
        first = (self.first.values or [today()])[0]
        days = int((self.long.values or ["7"])[0])
        last = (datetime.fromisoformat(first) + timedelta(days=days - 1)).strftime("%Y-%m-%d")
        msg = await self.cog.request_leave(interaction.user, first, last, "other")
        await self.cog.open(interaction, msg)


# ---------------------------------------------------------------- private pictures for Heads
VIEWS = (("roster", "Everyone", "Who is here, who is away, everyone's week"),
         ("coverage", "Busy hours", "When somebody is usually around"))


class RefreshButton(discord.ui.DynamicItem[discord.ui.Button],
                    template=r"asbot:opsre:(?P<what>me|coverage|roster|file):(?P<t>\d+)"):
    """Redraw a private picture in place (the same checks as opening it)."""
    def __init__(self, what: str, target: int):
        super().__init__(discord.ui.Button(label="Refresh", style=discord.ButtonStyle.secondary,
                                           custom_id=f"asbot:opsre:{what}:{target}"))
        self.what, self.target = what, target

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["what"], int(match["t"]))

    async def callback(self, interaction: discord.Interaction):
        cog: Desk = interaction.client.get_cog("Desk")
        await cog.show_view(interaction, self.what, self.target or None)


class OpsViewSelect(discord.ui.DynamicItem[discord.ui.Select], template=r"asbot:opsview"):
    """The old menu on the dashboard. Nobody gets it any more, an old card still works."""
    def __init__(self):
        super().__init__(discord.ui.Select(custom_id="asbot:opsview", options=[discord.SelectOption(label="My file", value="me")]))

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls()

    async def callback(self, interaction: discord.Interaction):
        cog: Desk = interaction.client.get_cog("Desk")
        await cog.go(interaction, "desk")


class Desk(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        crew.tables()
        bot.add_dynamic_items(GoButton, OldDeskButton, OldButton, HelpButton, RefreshButton, OpsViewSelect)
        self.board_dirty = True
        crew.shift_listeners.append(self.auto_started)  # real work signed someone on by itself
        self.loop.start()
        self.live.start()

    def cog_unload(self):
        self.loop.cancel()
        self.live.cancel()
        if self.auto_started in crew.shift_listeners:
            crew.shift_listeners.remove(self.auto_started)

    def auto_started(self, uid: int) -> None:
        """Somebody started working: the On Duty role (ticket pings) and the dashboard."""
        self.mark_board()
        try:
            asyncio.get_running_loop().create_task(self.on_duty_role(uid, True))
        except RuntimeError:     # no loop (offline tests)
            pass

    def mark_board(self) -> None:
        """Something on the dashboard changed: redraw it in ~1.5 s (the 5-min loop is only the backup).
        The Safety desk card shows who's here too, so it follows."""
        self.board_dirty = True
        cards.soon("hq_board", self.redraw_board)
        tower = self.bot.get_cog("Tower")
        if tower:
            tower.kick_status()

    async def redraw_board(self) -> None:
        g = self.hq()
        ch = channel_by_key(g, "duty_board") if g else None
        if ch:
            self.board_dirty = False
            await cards.post_card("hq_board", ch, self.board_view(), banners=(BOARD_ART,))

    def hq(self) -> discord.Guild | None:
        gid = hqmod.conf().get("guild_id")
        return self.bot.get_guild(int(gid)) if gid else None

    def main(self) -> discord.Guild | None:
        return self.bot.get_guild(self.bot.guild_id)

    def hqcog(self) -> "hqmod.HQ | None":
        return self.bot.get_cog("HQ")

    async def dm(self, uid: int, **kw):
        c = self.hqcog()
        return await c.dm(uid, **kw) if c else None

    # ---------------------------------------------------------------- the card
    def view(self, uid: int, notice: str = "", strip: bool = False, now: float | None = None) -> cards.CardView:
        """My Desk: who you are on top, one thing to do, one button."""
        now = now or db.now()
        s = crew.get(uid)
        todo = guide.steps(uid, now)
        n = guide.numbers(uid, now)
        first = todo[0] if todo else None
        parts = []
        if strip:
            parts.append(discord.ui.MediaGallery(discord.MediaGalleryItem(f"attachment://{STRIP}")))
        elif n:
            parts.append(cards.text(guide.week_text(n)))
        if notice:
            parts.append(cards.text(notice))
        if first is None:
            line = ("Your buddy looks at what you did. The next step shows up here." if guide.after_training(uid, now) else
                    "Nothing waits for you. New things show up here by themselves.")
            parts += [cards.title("All good", line), cards.row(GoButton("desk", label="Look again", main=True)), cards.divider(),
                      cards.row(*self.side_buttons(uid))]
            return cards.CardView(cards.container(*parts), timeout=900)
        line = first.why + (f"\n-# About {first.minutes} minute{'' if first.minutes == 1 else 's'}." if first.minutes else "")
        btns = [GoButton(first.act, first.arg, label=first.button, main=True)]
        if len(todo) > 1:
            btns.append(GoButton("others", label="Something else"))
        parts += [cards.title(first.title, line or None), cards.row(*btns)]
        if not (s and s.status == "paused") and first.act != "setup":
            parts += [cards.divider(), cards.row(*self.side_buttons(uid))]
        foot = []
        if n and n.done and first.act not in ("setup", "back"):
            foot.append("Your week is done. Everything from here is extra.")
        if guide.after_training(uid, now):
            foot.append("Your training list is done. Your buddy and your Head look at it.")
        elif n and n.waits:
            foot.append("1 thing you sent waits for a signature." if n.waits == 1 else f"{n.waits} things you sent wait for a signature.")
        if foot:
            parts.append(cards.small(" ".join(foot)))
        return cards.CardView(cards.container(*parts), timeout=900)

    @staticmethod
    def side_buttons(uid: int) -> list:
        return [GoButton("help", label="Ask for help"), GoButton("more", label="More"),
                GoButton("sos", label="Emergency", danger=True)]

    def strip_data(self, uid: int, now: float | None = None) -> opsart.Strip:
        s = crew.get(uid)
        n = guide.numbers(uid, now)
        base = dict(name=self.name_of(uid), title=hqmod.seat_title(s, uid),
                    team=s.team if s and s.status == "active" else None)
        if n is None:
            return opsart.Strip(**base)
        return opsart.Strip(**base, days=n.days, need_days=n.need_days, chats=n.chats, need_chats=n.need_chats, path=n.path,
                            path_text=n.path_text)

    @staticmethod
    def good_news(uid: int) -> str:
        """One line about what got signed since they last looked."""
        rows = signoff.signed_since(uid, float(db.kv_get(f"desk_news:{uid}") or 0))
        if not rows:
            return ""
        db.kv_set(f"desk_news:{uid}", db.now())
        if len(rows) > 1:
            return f"**{len(rows)}** of your tasks are signed. Nice work."
        return f"{names.plain(rows[0]['signer'])} signed **{guide.short(rows[0]['title'], 70).rstrip('.')}**. Nice work."

    async def open(self, it: discord.Interaction, notice: str = "") -> None:
        """Show My Desk: in the private card it was pressed in, else as a new private card."""
        u = it.user.id
        if not (hqmod.can_work(u) or self.paused(u)):
            return await cards.show(it, cards.note("This is for staff", "Want to join? Look for **now-hiring** in the main server."))
        g, hiring = self.hq(), self.bot.get_cog("Hiring")
        if g is not None and hiring is not None and crew.agreed(u) and g.chunked and g.get_member(u) is None:
            url = await hiring.invite(u)                # hired, but not in Staff HQ yet (they read this in a DM)
            notice = f"First open **[Staff HQ]({url})**. All the work is in there." if url else notice
        notice = notice or self.good_news(u)
        files = []
        try:      # the data is read here, the drawing runs off the event loop
            png = await asyncio.to_thread(opsart.desk_strip, self.strip_data(u))
            files = [discord.File(io.BytesIO(png), STRIP)]
        except Exception as e:  # noqa: BLE001  (a picture must never keep someone from their desk)
            log.warning("my desk picture: %s", e)
        await cards.show(it, self.view(u, notice, strip=bool(files)), files)

    @staticmethod
    def paused(uid: int) -> bool:
        s = crew.get(uid)
        return bool(s and s.status == "paused")

    def others_view(self, uid: int) -> cards.CardView:
        """Everything else this person can do now, one line each."""
        seen, rows = set(), []
        for x in guide.steps(uid)[1:]:
            if (x.act, x.arg) in seen:
                continue
            seen.add((x.act, x.arg))
            rows.append(cards.pick(f"**{x.title}**\n{x.why}", GoButton(x.act, x.arg, label=x.button)))
        parts = [cards.title("Something else"), *rows[:8], cards.row(GoButton("desk", label="Back"))]
        return cards.CardView(cards.container(*parts), timeout=900)

    def more_items(self, uid: int) -> list[str]:
        s = crew.get(uid)
        seated = bool(s and s.status == "active")
        lead = self.is_lead(uid)
        out = ["file"] if seated else []
        out.append("book")
        if seated:
            out += ["profile", "back" if crew.on_leave_now(uid, today()) else "away"]
        from .qasessions import can_plan
        if can_plan(uid):
            out.append("plan")
        from .events import can_host
        if can_host(discord.Object(uid)):
            out.append("event")
        if lead:
            out += ["people", "hire", "team"]
        if seated:
            out.append("stay" if exits.pending(uid) else "bye")
        return out

    def more_view(self, uid: int) -> cards.CardView:
        rows = [cards.pick(f"**{MORE[k][0]}**\n{MORE[k][1]}", GoButton(k, label=MORE[k][2])) for k in self.more_items(uid)]
        return cards.CardView(cards.container(cards.title("More"), *rows, cards.row(GoButton("desk", label="Back"))), timeout=900)

    # ---------------------------------------------------------------- every press
    async def go(self, it: discord.Interaction, act: str, arg: str = "-") -> None:
        """One door for every button. Whatever goes wrong, the person ends up on their desk with one clear line."""
        u = it.user.id
        s = crew.get(u)
        seated = bool(s and s.status == "active")
        if self.paused(u):
            act = act if act == "side" else "desk"
        elif not hqmod.can_work(u):
            act = "desk"
        elif seated and not crew.agreed(u) and act not in ("setup", "help", "sos"):
            act = "setup"
        fn = getattr(self, f"go_{act}", None) or next(
            (getattr(c, f"go_{act}") for c in self.bot.cogs.values() if hasattr(c, f"go_{act}")), None)
        if fn is None:
            return await self.open(it, "That button is old. This is your desk now.")
        if act in WORKING and seated:
            crew.touch_shift(u, db.now(), "desk")
        try:
            await fn(it, arg)
        except Exception:  # noqa: BLE001
            log.exception("my desk: %s %s", act, arg)
            try:
                await self.open(it, "That didn't work. Try it once more. Still stuck? Press **Ask for help**.")
            except discord.HTTPException:
                pass

    async def pass_to(self, it: discord.Interaction, cog: str, fn: str, *args) -> None:
        """Hand the press to the feature it belongs to."""
        c = self.bot.get_cog(cog)
        if c is None:
            return await self.open(it, "That part is off right now.")
        await getattr(c, fn)(it, *args)

    async def go_desk(self, it, arg):
        await self.open(it)

    async def go_others(self, it, arg):
        if len(guide.steps(it.user.id)) < 2:
            return await self.open(it)
        await cards.show(it, self.others_view(it.user.id))

    async def go_more(self, it, arg):
        await cards.show(it, self.more_view(it.user.id))

    async def go_help(self, it, arg):
        c = self.bot.get_cog("Asks")
        await cards.show(it, c.card(it.user.id))

    async def go_sos(self, it, arg):
        from .asks import SosModal
        await it.response.send_modal(SosModal(self.bot.get_cog("Asks")))

    async def go_task(self, it, arg):
        key, _, ref = arg.partition("|")
        await self.pass_to(it, "Missions", "start", key, ref)

    async def go_hold(self, it, arg):
        await self.pass_to(it, "Missions", "show_held", int(arg))

    async def go_hand(self, it, arg):
        await self.pass_to(it, "Missions", "hand_form", int(arg))

    async def go_drop(self, it, arg):
        await self.pass_to(it, "Missions", "give_back", int(arg))

    async def go_skip(self, it, arg):
        await cards.wait(it)
        missions.skip(it.user.id, arg)
        await self.open(it, "OK, not this one.")

    async def go_untake(self, it, arg):
        await self.pass_to(it, "Missions", "untake", int(arg))

    async def go_right(self, it, arg):
        await cards.wait(it)
        await self.pass_to(it, "Missions", "checked", arg)

    async def go_wrong(self, it, arg):
        await self.pass_to(it, "Missions", "wrong", arg)

    async def go_ticket(self, it, arg):
        await self.pass_to(it, "Missions", "ticket_card", int(arg))

    async def go_again(self, it, arg):
        await self.pass_to(it, "Missions", "again", int(arg))

    async def go_sign(self, it, arg):
        await self.pass_to(it, "Signing", "open")

    async def go_setup(self, it, arg):
        await self.pass_to(it, "Mentor", "resume")

    async def go_train(self, it, arg):
        await self.pass_to(it, "Growth", "step", arg)

    async def go_show(self, it, arg):
        await self.pass_to(it, "Growth", "show_one", int(arg))

    async def go_pen(self, it, arg):
        await self.pass_to(it, "Growth", "pen", arg)

    async def go_forms(self, it, arg):
        await self.pass_to(it, "Hiring", "read_forms", int(arg))

    async def go_decide(self, it, arg):
        await self.pass_to(it, "Hiring", "decide", int(arg))

    async def go_ask(self, it, arg):
        await self.pass_to(it, "Quiet", "ask_card", int(arg))

    async def go_side(self, it, arg):
        await self.pass_to(it, "People", "side")

    async def go_people(self, it, arg):
        await self.pass_to(it, "People", "open")

    async def go_dev(self, it, arg):
        await self.pass_to(it, "DevDesk", "open_item", int(arg))

    async def go_back(self, it, arg):
        await cards.wait(it)
        msg = self.end_leave(it.user.id)
        await self.sync_leave_role(today())
        await self.open(it, msg)

    async def go_away(self, it, arg):
        await it.response.send_modal(AwayModal(self))

    async def go_file(self, it, arg):
        await self.show_view(it, "me")

    async def go_book(self, it, arg):
        await self.pass_to(it, "Guide", "open_book")

    async def go_profile(self, it, arg):
        from . import hqguide as gmod
        await cards.show(it, gmod.profile_view(it.user.id))

    async def go_plan(self, it, arg):
        from .qasessions import PlanModal, can_plan
        if not can_plan(it.user.id):
            return await self.open(it, "Seniors plan test sessions.")
        await it.response.send_modal(PlanModal(it.user.id))

    async def go_team(self, it, arg):
        from .teamsettings import open_panel
        await open_panel(it, None if arg == "-" else arg)

    async def go_bye(self, it, arg):
        await self.pass_to(it, "Exits", "start")

    async def go_stay(self, it, arg):
        await cards.wait(it)
        await self.open(it, await self.bot.get_cog("Exits").cancel(it.user.id))

    # ---------------------------------------------------------------- here now (nobody signs on: work does it)
    async def sign_off(self, uid: int, why: str = "", end_at: float | None = None) -> None:
        crew.sign_off(uid, end_at)
        await self.on_duty_role(uid, False)
        self.mark_board()

    async def on_duty_role(self, uid: int, on: bool) -> None:
        key = (hqmod.conf().get("main_roles") or {}).get("on_duty")
        g = self.main()
        r = role_by_key(g, key) if g and key else None
        m = g.get_member(uid) if g else None
        if not (r and m):
            return
        try:
            if on and r not in m.roles:
                await m.add_roles(r, reason="Working in Staff HQ now")
            elif not on and r in m.roles:
                await m.remove_roles(r, reason="Done for now")
        except discord.HTTPException as e:
            log.warning("on duty role %s: %s", uid, e)

    # ---------------------------------------------------------------- away
    async def request_leave(self, user: discord.abc.User, first: str, last: str, why: str = "other") -> str:
        """Up to 14 days in 2 months: yes at once. More: the Head signs."""
        now = db.now()
        problem, days = crew.leave_check(first, last, today(now))
        if problem:
            return problem
        clash = db.one("SELECT * FROM hq_leave WHERE user_id=? AND status IN ('approved','pending') AND NOT "
                       "(end_day<? OR start>?)", user.id, first, last)
        if clash:
            return (f"You are away from {nice(clash['start'])} to {nice(clash['end_day'])} already"
                    + ("." if clash["status"] == "approved" else ". Your Head still has to say yes."))
        auto = crew.leave_approver_for(user.id, days, now) == "auto"
        lid = db.run("INSERT INTO hq_leave(user_id, start, end_day, category, status, created) VALUES(?,?,?,?,?,?)",
                     user.id, first, last, why, "approved" if auto else "pending", now)
        when = f"{nice(first)} to {nice(last)}"
        if auto:
            if first == today(now) and crew.open_shift(user.id):
                await self.sign_off(user.id)
            await self.sync_leave_role(today(now))
            return f"Saved: you are away from {when}. Enjoy it."
        self.ask_leave(lid)
        return f"Asked: {when} is longer than 14 days in 2 months, so your Head says yes first. You get a DM."

    @staticmethod
    def ask_leave(lid: int) -> None:
        r = db.one("SELECT * FROM hq_leave WHERE id=?", lid)
        s = crew.get(r["user_id"])
        days = crew.leave_check(r["start"], r["end_day"], r["start"])[1]
        signoff.add("away", f"leave:{lid}", r["user_id"], f"{names.plain(r['user_id'])}, {days} days",
                    f"From {nice(r['start'])} to {nice(r['end_day'])}", team=s.team if s else None)

    async def signed_away(self, row, by: int) -> str | None:
        lid = int(row["ref"].split(":")[1])
        r = db.one("SELECT * FROM hq_leave WHERE id=?", lid)
        if r is None or not db.changes("UPDATE hq_leave SET status='approved', decided_by=? WHERE id=? AND status='pending'", by, lid):
            return "They took it back already."
        records.add("leave", by, r["user_id"], {"lid": lid}, f"Time away {r['start']} to {r['end_day']}: yes")
        await self.sync_leave_role(today())
        await self.dm(r["user_id"], view=cards.note("Yes, you can be away", f"{nice(r['start'])} to {nice(r['end_day'])}. "
                                                    "Nothing counts then. Enjoy it."))
        return None

    async def back_away(self, row, by: int, reason: str) -> str | None:
        lid = int(row["ref"].split(":")[1])
        r = db.one("SELECT * FROM hq_leave WHERE id=?", lid)
        if r is None or not db.changes("UPDATE hq_leave SET status='denied', decided_by=? WHERE id=? AND status='pending'", by, lid):
            return "They took it back already."
        records.add("leave", by, r["user_id"], {"lid": lid}, f"Time away {r['start']} to {r['end_day']}: no")
        await self.dm(r["user_id"], view=cards.note(
            "Not like this", f"{nice(r['start'])} to {nice(r['end_day'])}\n{names.who(by)} says: {reason}\n"
            "Need it anyway? Press **Ask for help** and pick your Head.", GoButton("help", label="Ask for help")))
        return None

    def end_leave(self, uid: int) -> str:
        t = today()
        r = crew.on_leave_now(uid, t)
        if not r:
            up = db.one("SELECT * FROM hq_leave WHERE user_id=? AND status IN ('approved','pending') AND start>? "
                        "ORDER BY start LIMIT 1", uid, t)
            if up:
                db.run("UPDATE hq_leave SET status='cancelled' WHERE id=?", up["id"])
                signoff.drop("away", f"leave:{up['id']}")
                return f"OK, you are not away from {nice(up['start'])}."
            return "You aren't away."
        if r["start"] == t:
            db.run("UPDATE hq_leave SET status='cancelled' WHERE id=?", r["id"])
        else:
            y = (datetime.fromisoformat(t) - timedelta(days=1)).strftime("%Y-%m-%d")
            db.run("UPDATE hq_leave SET end_day=?, welcomed=1 WHERE id=?", y, r["id"])
        return "Welcome back."

    # ---------------------------------------------------------------- the staff card
    async def headshot(self, uid: int) -> bytes | None:
        link = db.one("SELECT roblox_id FROM links WHERE discord_id=?", uid)
        if not link:
            return None
        try:
            async with http().get("https://thumbnails.roblox.com/v1/users/avatar-headshot",
                                  params={"userIds": link["roblox_id"], "size": "420x420", "format": "Png"}) as r:
                url = (await r.json())["data"][0]["imageUrl"]
            async with http().get(url) as r:
                return await r.read() if r.status == 200 else None
        except Exception:  # noqa: BLE001  (no picture is fine)
            return None

    async def id_png(self, uid: int, head: str = idcard.HEAD) -> bytes:
        s = crew.get(uid)
        weeks = crew.streak(uid)
        since = datetime.fromtimestamp(s.since if s else db.now(), timezone.utc)
        d = idcard.CardData(
            name=self.name_of(uid), staff_no=crew.staff_no_text(s.staff_no) if s else "",
            title=hqmod.seat_title(s, uid), team=s.team if s and s.status == "active" else None,
            since=f"{since.day} {since:%b %Y}" if s else "", tasks=crew.finished(uid), weeks=weeks,
            stamps=stamps_for(uid, weeks), photo=await self.headshot(uid), former=bool(s and s.status == "former"),
            head=head)
        return await asyncio.to_thread(idcard.render, d)

    # ---------------------------------------------------------------- the dashboard
    def name_of(self, uid: int) -> str:
        g = self.hq()
        m = g.get_member(uid) if g else None
        return m.display_name if m else names.plain(uid)

    @staticmethod
    def rank_of(uid: int) -> str:
        s = crew.get(uid)
        if s and s.status == "active":
            return RANKS.get(s.rank, s.rank.capitalize())
        return hqmod.seat_title(None, uid)

    def board_picture(self, now: float | None = None) -> bytes:
        """The live dashboard picture (asbot/opsart.py) from real work, tickets, fixes and signatures."""
        return opsart.dashboard(opsdata.board(now or db.now(), self.name_of, crew.NAMES))

    def board_view(self) -> cards.CardView:
        now = db.now()
        art = cards.art(BOARD_ART, self.board_picture(now))
        return cards.CardView(cards.container(
            cards.text("Press **Start**. The bot shows you one thing to do."),
            cards.row(GoButton("desk", label="Start", main=True)),
            cards.small(f"Updated <t:{int(now)}:R>"),
            banner_name=art))

    def is_lead(self, uid: int) -> bool:
        s = crew.get(uid)
        return hqmod.is_boss(uid) or bool(s and s.status == "active" and s.rank in ("head", "ops"))

    async def show_view(self, it: discord.Interaction, what: str, target: int | None = None) -> None:
        """A private picture as a card: my staff card, and for Heads everyone's week, busy hours and one person."""
        u = it.user.id
        if not hqmod.can_work(u):
            return await self.open(it)
        if what != "me" and not self.is_lead(u) or what == "file" and not (target and can_see(u, target) and crew.get(target)):
            return await self.open(it, "That picture is for Heads.")
        await cards.wait(it)
        now = db.now()
        t = datetime.fromtimestamp(now, timezone.utc)
        if what in ("me", "file"):
            png = await self.id_png(target or u)
        elif what == "coverage":
            png = opsart.coverage_map(*opsdata.coverage(now))
        else:
            only = {x for x in crew.all_seats() if can_see(u, x)}
            png = opsart.roster(opsdata.roster(now, self.name_of, self.rank_of, only=only), t.hour + t.minute / 60)
        name = f"{what}.png"
        btns = [GoButton("desk", label="Back")]
        if what in ("roster", "file", "coverage"):
            btns = [GoButton("people", label="Back")]
        view = cards.CardView(cards.container(discord.ui.MediaGallery(discord.MediaGalleryItem(f"attachment://{name}")),
                                              cards.row(*btns)), timeout=900)
        await cards.show(it, view, [discord.File(io.BytesIO(png), name)])

    async def post_cards(self) -> None:
        g = self.hq()
        if g is None:
            return
        board = channel_by_key(g, "duty_board")      # start-here + every channel guide: cogs/hqguide.py
        if board:
            await cards.post_card("hq_board", board, self.board_view(), banners=(BOARD_ART,))
            self.board_dirty = False

    # ---------------- live board: a tick every minute, day and night ----------------
    @tasks.loop(seconds=60)
    @guarded
    async def live(self):
        """The Ops Center is never "off": its clock, the "now" line and everyone's "on for" time move every minute,
        also with nobody signed on (Kian, 2026-12-10: live like a website, never a dead picture). The picture is a
        small looping GIF (about 150 KB), so a whole day of minutes is cents of traffic a month."""
        if self.live_due(db.now()):
            await self.redraw_board()

    @staticmethod
    def live_due(now: float) -> bool:
        return True

    @live.before_loop
    async def _live_wait(self):
        await self.bot.wait_until_ready()

    # ---------------- loop: who stopped working, who is back, the dashboard ----------------
    @tasks.loop(minutes=5)
    @guarded
    async def loop(self):
        await self.tick()

    async def tick(self, now: float | None = None) -> None:
        now = now or db.now()
        for sh in db.q("SELECT * FROM hq_shifts WHERE end_at IS NULL"):
            if now - sh["last_action"] >= crew.AUTO_END_MIN * 60 or now - sh["start"] >= crew.SHIFT_CAP_H * 3600:
                await self.sign_off(sh["user_id"], end_at=min(sh["last_action"] + crew.AUTO_END_MIN * 60, now))
        t = today(now)
        for r in db.q("SELECT * FROM hq_leave WHERE status='approved' AND end_day<? AND welcomed=0", t):
            db.run("UPDATE hq_leave SET welcomed=1 WHERE id=?", r["id"])
            s = crew.get(r["user_id"])
            if s and s.status == "active":
                await self.dm(r["user_id"], view=cards.note("Welcome back", "Good to see you again. Start with something small.",
                                                            GoButton("desk", label="Start")))
        for r in db.q("SELECT * FROM hq_leave WHERE status='approved' AND start=?", t):   # their time off started
            if crew.open_shift(r["user_id"]):
                await self.sign_off(r["user_id"])
        for r in db.q("SELECT * FROM hq_leave WHERE status='pending'"):        # asked before the sign list existed
            if signoff.last("away", f"leave:{r['id']}") is None:
                self.ask_leave(r["id"])
        await self.sync_leave_role(t)
        if self.board_dirty or int(now // 300) % 3 == 0:
            g = self.hq()
            ch = channel_by_key(g, "duty_board") if g else None
            if ch:
                await cards.post_card("hq_board", ch, self.board_view(), banners=(BOARD_ART,))
            self.board_dirty = False

    async def sync_leave_role(self, day: str) -> None:
        """The HQ "On leave" role (was LOA) = whoever is on approved leave today. The leave system owns it:
        given when leave starts, taken off when it ends (or is ended early)."""
        g = self.hq()
        r = role_by_key(g, "on_leave") if g else None
        if r is None:
            return
        want = {uid for uid in crew.all_seats() if crew.on_leave_now(uid, day)}
        have = {m.id for m in r.members}
        for uid, give in [(u, True) for u in want - have] + [(u, False) for u in have - want]:
            m = g.get_member(uid)
            if m is None:
                continue
            try:
                await (m.add_roles if give else m.remove_roles)(r, reason="leave " + ("started" if give else "ended"))
            except discord.HTTPException as e:
                log.warning("on leave role %s: %s", uid, e)

    @loop.before_loop
    async def _ready(self):
        await self.bot.wait_until_ready()
        await self.post_cards()

    # ---------------- commands (Staff HQ) ----------------
    @app_commands.command(name="id", description="Your staff card")
    async def id_cmd(self, interaction: discord.Interaction, member: discord.User | None = None):
        target = member or interaction.user
        if not can_see(interaction.user.id, target.id):
            return await interaction.response.send_message("You can only open your own card.", ephemeral=True)
        await interaction.response.defer(ephemeral=True, thinking=True)
        png = await self.id_png(target.id)
        await interaction.followup.send(file=discord.File(io.BytesIO(png), "staff-card.png"), ephemeral=True)

    @app_commands.command(name="desk", description="My Desk: what you can do now")
    async def desk_cmd(self, interaction: discord.Interaction):
        await self.go(interaction, "desk")


class StaffCheck(commands.Cog):
    """Main server: anyone can check if someone really is staff (stops "I'm staff, give me your password")."""

    def __init__(self, bot):
        self.bot = bot

    @app_commands.command(name="staffcheck", description="Is this person really Airport Simulator staff?")
    async def staffcheck(self, interaction: discord.Interaction, member: discord.Member):
        uid = member.id
        s = crew.get(uid)
        if s and s.status == "active" and crew.agreed(uid):
            msg = f"**Yes.** {member.mention} is **{hqmod.seat_title(s, uid)}** at Airport Simulator ({crew.staff_no_text(s.staff_no)})."
        elif hqmod.is_boss(uid) or uid in hqmod.devs():
            msg = f"**Yes.** {member.mention} is **{hqmod.seat_title(None, uid)}** of Airport Simulator."
        elif is_staff(member):
            msg = f"**Yes.** {member.mention} is Airport Simulator staff."
        else:
            msg = f"**No.** {member.mention} is not Airport Simulator staff."
        msg += "\n-# Staff never asks for your password, and never starts a private chat about the game."
        await interaction.response.send_message(msg, ephemeral=True, allowed_mentions=discord.AllowedMentions.none())


async def setup(bot):
    gid = hqmod.conf().get("guild_id")
    await bot.add_cog(StaffCheck(bot))
    if gid:
        await bot.add_cog(Desk(bot), guilds=[discord.Object(int(gid))])
