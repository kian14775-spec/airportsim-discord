"""Staff HQ: My Desk, the Ops Center (#ops-center, layout key duty_board: live picture, Sign on / off, auto sign-on,
private views), Take leave, the crew ID card, the I agree button (cards: cogs/hqguide.py) and the grey "?" on every
card (texts: config/handbook.yaml `help`, then hq_text.help in config/bot.yaml).
`/staffcheck` lives in the main server so members can check if someone really is staff."""
from __future__ import annotations

import asyncio
import io
import logging
from datetime import datetime, timedelta, timezone

import discord
from discord import app_commands
from discord.ext import commands, tasks

from .. import (cards, crew, db, exits, growth, handbook, hqguide, idcard, missions, names, opsart, opsdata, points,
               quiet, records, staffprofile, teamset, training, ui)
from ..core import cfg, guarded, http, is_staff, switch, role as role_by_key, channel as channel_by_key
from . import hq as hqmod

log = logging.getLogger(__name__)
DAYS = "MTWTFSS"


def text() -> dict:
    return cfg().get("hq_text") or {}


def today(now: float | None = None) -> str:
    return datetime.fromtimestamp(now or db.now(), timezone.utc).strftime("%Y-%m-%d")


def local_time(tz_min: int, now: float | None = None) -> str:
    t = datetime.fromtimestamp(now or db.now(), timezone.utc) + timedelta(minutes=tz_min)
    return f"{t:%H:%M} ({crew.tz_text(tz_min)})"


def week_goals(uid: int, wk: str, n: int, need: int) -> str:
    """v4: every goal the team set (Team Settings), each ticked when met. Before v4: active days only."""
    from .. import teamset
    if not teamset.applies(wk):
        return f"**{n} of {need}** active days" + (". Done." if n >= need else "")
    out = []
    for k, label, have, want in teamset.progress(uid, wk):
        if k == "active_days":
            have = n
        out.append(f"{'✓' if have >= want else '○'} {label}: **{min(have, want)}** of **{want}**")
    return "\n".join(out) if out else f"**{n} of {need}** active days"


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
    out = []
    try:
        n = db.one("SELECT COUNT(*) n FROM duty_points WHERE user_id=? AND kind='bug_confirmed'", uid)["n"]
        if n >= 100:
            out.append("100 BUGS")
        t = db.one("SELECT COUNT(*) n FROM duty_points WHERE user_id=? AND kind='ticket_closed'", uid)["n"]
        if t >= 100:
            out.append("100 TICKETS")
    except Exception:  # noqa: BLE001
        pass
    if growth.sotw_badge(uid, db.now()):
        out.insert(0, "STAFF OF THE WEEK")
    if db.kv_get(f"mentor:{uid}"):
        out.append("MENTOR")
    if streak >= 4:
        out.append(f"{streak}-WEEK STREAK")
    return out


RANKS = {"trainee": "Trainee", "junior": "Junior", "senior": "Senior", "supervisor": "Supervisor", "head": "Head",
         "ops": "Ops Manager"}
BOARD_ART = "board_ops.gif"   # a short looping GIF: the live dots pulse, so the board never looks frozen
DESK_PNG = "my-desk.gif"      # the picture on top of My Desk (opsart.my_desk): a short looping GIF, kept live
DESK_LIVE_EVERY = 20          # seconds between looks at an open My Desk (desk_live)
DESK_LIVE_MIN = 14            # minutes an open My Desk stays live (Discord allows edits for 15)
DESK_LIVE_MAX = 40            # open desks kept live at once; more than that still open, just not live
DESK_LIVE_TEXT = {"on": "\nLive: this card updates by itself while you have it open.",
                  "over": "\nThis card stopped updating. Press **My Desk** again for a live one."}


def job_text(s: crew.Seat) -> str:
    """One short paragraph: what this rank does + this team's work at this rank."""
    kits, duties = text().get("kits") or {}, text().get("duties") or {}
    lines = [kits.get(s.rank, "")]
    team_duties = duties.get(s.team or "") or {}
    if s.rank in team_duties:
        lines.append(f"**Your work:** {team_duties[s.rank]}")
    elif s.rank in ("supervisor", "head") and team_duties.get("senior"):
        lines.append(f"**Plus everything a Senior does:** {team_duties['senior']}")
    return "\n".join(x for x in lines if x) or "-"


VIEWS = (("me", "My file", "Your staff card: your week, usual hours and work"),
         ("coverage", "Coverage", "When the team is on, by day and hour (last 4 weeks)"),
         ("roster", "Roster", "Your crew: status, local time, last work (Supervisors and up)"),
         ("file", "Staff file", "One person's full card (Supervisors and up)"))


class OpsViewSelect(discord.ui.DynamicItem[discord.ui.Select], template=r"asbot:opsview"):
    def __init__(self):
        super().__init__(discord.ui.Select(custom_id="asbot:opsview", placeholder="View: my file, coverage, roster...",
                                           options=[discord.SelectOption(label=lab, value=k, description=d)
                                                    for k, lab, d in VIEWS]))

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls()

    async def callback(self, interaction: discord.Interaction):
        cog: Desk = interaction.client.get_cog("Desk")
        await cog.show_view(interaction, self.item.values[0] if self.item.values else "me")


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
        await cog.show_view(interaction, self.what, self.target or None, refresh=True)


class FilePick(discord.ui.DynamicItem[discord.ui.UserSelect], template=r"asbot:opsfile"):
    def __init__(self):
        super().__init__(discord.ui.UserSelect(custom_id="asbot:opsfile", placeholder="Pick a staff member"))

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls()

    async def callback(self, interaction: discord.Interaction):
        cog: Desk = interaction.client.get_cog("Desk")
        await cog.show_view(interaction, "file", self.item.values[0].id if self.item.values else interaction.user.id)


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
        if self.topic.startswith("hb_") and handbook.index(self.topic[3:]) is not None:
            from .hqguide import chapter_view
            return await interaction.response.send_message(
                view=chapter_view(interaction.guild_id, handbook.index(self.topic[3:])), ephemeral=True)
        body = (handbook.help_text(self.topic) or (text().get("help") or {}).get(self.topic)
                or hqmod.hq_links("This card explains itself.\nStill stuck? Ask in {#crew_room}."))
        await interaction.response.send_message(body, ephemeral=True)


# ---------------- leave ----------------

class LeaveModal(discord.ui.Modal, title="Take leave"):
    def __init__(self, cog: "Desk"):
        super().__init__()
        self.cog = cog
        self.why = discord.ui.Select(options=[discord.SelectOption(label=v, value=k)
                                              for k, v in crew.CATEGORIES.items()])
        self.add_item(discord.ui.Label(text="Why (no need to explain more)", component=self.why))
        self.first = discord.ui.TextInput(label="First day (YYYY-MM-DD)", default=today(), max_length=10)
        self.last = discord.ui.TextInput(label="Last day (YYYY-MM-DD)", placeholder="2026-12-20", max_length=10)
        self.add_item(self.first)
        self.add_item(self.last)

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)
        msg = await self.cog.request_leave(interaction.user, str(self.first).strip(), str(self.last).strip(),
                                           (self.why.values or ["other"])[0])
        await interaction.followup.send(msg, ephemeral=True)


class LeaveButton(discord.ui.DynamicItem[discord.ui.Button], template=r"asbot:leave:(?P<act>ok|no):(?P<lid>\d+)"):
    def __init__(self, act: str, lid: int):
        super().__init__(discord.ui.Button(label="Approve" if act == "ok" else "Deny",
                                           style=discord.ButtonStyle.success if act == "ok" else discord.ButtonStyle.danger,
                                           custom_id=f"asbot:leave:{act}:{lid}"))
        self.act, self.lid = act, lid

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["act"], int(match["lid"]))

    async def callback(self, interaction: discord.Interaction):
        cog: Desk = interaction.client.get_cog("Desk")
        await interaction.response.defer(ephemeral=True, thinking=True)
        msg = await cog.decide_leave(self.lid, interaction.user, self.act == "ok")
        await interaction.followup.send(msg, ephemeral=True)
        if msg.startswith("Done"):
            try:
                await interaction.message.edit(view=None)
            except discord.HTTPException:
                pass


# ---------------- duty board + desk buttons ----------------

class DeskButton(discord.ui.DynamicItem[discord.ui.Button], template=r"asbot:hqdesk:(?P<act>[a-z]+)"):
    # v3 look: buttons are grey; one blurple main action per card (main=True); green only to confirm
    LABELS = {"open": "My Desk", "on": "Sign on", "off": "Sign off", "leave": "Take leave", "back": "I'm back",
              "id": "My ID card", "raise": "Raise it", "tz": "Time zone", "still": "Yes, still on",
              "stop": "Sign me off", "agree": "I agree", "training": "Training", "trainees": "My trainees",
              "resign": "Resign", "unresign": "Cancel resignation", "missions": "Missions",
              "plan": "Plan a test session", "profile": "Staff profile", "read": "Read the agreement",
              "handbook": "Handbook", "setup": "Finish setup", "team": "Team Settings"}
    CONFIRM = {"agree", "still"}

    def __init__(self, act: str, main: bool = False):
        style = (discord.ButtonStyle.success if act in self.CONFIRM else
                 discord.ButtonStyle.primary if main else discord.ButtonStyle.secondary)
        super().__init__(discord.ui.Button(label=self.LABELS[act], style=style, custom_id=f"asbot:hqdesk:{act}"))
        self.act = act

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["act"])

    async def callback(self, interaction: discord.Interaction):
        cog: Desk = interaction.client.get_cog("Desk")
        try:
            await cog.press(interaction, self.act)
        finally:
            if self.act != "open":
                cog.poke_desk(interaction.user.id)      # their open My Desk shows the change at once


class TzModal(discord.ui.Modal, title="Your time zone"):
    tz = discord.ui.TextInput(label="What time is it for you right now?", placeholder="Like 14:30 or 2:30 pm",
                              max_length=10)

    async def on_submit(self, interaction: discord.Interaction):
        raw = str(self.tz)
        mins = crew.tz_from_clock(raw, db.now())      # the time on their clock; "+2" / "GMT+2" still work
        if mins is None:
            mins = crew.parse_tz(raw)
        s = crew.get(interaction.user.id)
        if mins is None or not s:
            return await interaction.response.send_message(
                "I couldn't read that. Write the time on your clock right now, like **14:30** or **2:30 pm**.",
                ephemeral=True)
        s.tz_min = mins
        crew.save(s)
        db.kv_set(f"tz_set:{interaction.user.id}", 1)   # training check 1
        t = datetime.fromtimestamp(db.now() + mins * 60, timezone.utc)
        await interaction.response.send_message(
            f"Saved. For the bot it is now **{t:%H:%M}** where you live.\n"
            f"-# That is {crew.tz_text(mins).replace('UTC', 'GMT')} (the same as {crew.tz_text(mins)}). "
            "Not your time? Press **Time zone** again.", ephemeral=True)


class Desk(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        crew.tables()
        bot.add_dynamic_items(HelpButton, LeaveButton, DeskButton, OpsViewSelect, FilePick, RefreshButton)
        self.board_dirty = True
        self.desk_tasks: dict[int, asyncio.Task] = {}      # open My Desks that are kept live (desk_live)
        self.desk_wake: dict[int, asyncio.Event] = {}
        points.duty_listeners.append(self.mark_board)   # old main-server duty buttons change who's on too
        crew.shift_listeners.append(self.auto_started)  # real work signed someone on by itself
        self.loop.start()
        self.live.start()

    def cog_unload(self):
        self.loop.cancel()
        self.live.cancel()
        for t in list(self.desk_tasks.values()):
            t.cancel()
        if self.mark_board in points.duty_listeners:
            points.duty_listeners.remove(self.mark_board)
        if self.auto_started in crew.shift_listeners:
            crew.shift_listeners.remove(self.auto_started)

    def auto_started(self, uid: int) -> None:
        """crew.touch_shift opened an auto shift: On Duty (ticket pings) + the board, like a Sign on."""
        points.go_on_duty(uid, hours=crew.SHIFT_CAP_H)
        self.mark_board()
        try:
            asyncio.get_running_loop().create_task(self.on_duty_role(uid, True))
        except RuntimeError:     # no loop (offline tests)
            pass

    def mark_board(self) -> None:
        """Something on the duty board changed: redraw it in ~1.5 s (the 5-min loop is only the backup).
        The Control Tower status card shows who's on duty too, so it follows."""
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

    # ---------------- presses ----------------
    async def press(self, it: discord.Interaction, act: str):
        u = it.user.id
        s = crew.get(u)
        seated = bool(s and s.status == "active")
        if act == "agree":
            if not seated:
                return await it.response.send_message("The Crew Agreement is for hired staff.", ephemeral=True)
            if crew.agreed(u):
                return await it.response.send_message("You already agreed. Your channels are open.", ephemeral=True)
            crew.set_agreed(u)
            from .. import mentor
            records.sign(u, mentor.agreement_version())
            c = self.hqcog()
            await it.response.defer(ephemeral=True, thinking=True)   # the role + channel sync is slow
            if c:
                await c.sync_roles(u, s)
                await c.sync_access()
            return await it.followup.send(hqguide.agreement_done(int(hqmod.conf().get("guild_id") or 0) or None), ephemeral=True)
        if act == "setup":
            m = it.client.get_cog("Mentor")
            if m is None:
                return await it.response.send_message("The mentor is off right now.", ephemeral=True)
            return await m.resume(it)
        if act == "team":
            from .teamsettings import open_panel
            return await open_panel(it, None)
        if act in ("read", "handbook", "profile"):
            from . import hqguide as gmod
            if act == "read":
                return await it.response.send_message(view=gmod.agreement_view(it.guild_id, u), ephemeral=True)
            if act == "handbook":
                return await it.response.send_message(view=gmod.contents_view(it.guild_id), ephemeral=True)
            if not seated:
                return await it.response.send_message("The staff profile is for staff with a seat.", ephemeral=True)
            return await it.response.send_message(view=gmod.profile_view(u), ephemeral=True)
        if not (seated or hqmod.is_boss(u)):
            return await it.response.send_message("This is for staff with a seat.", ephemeral=True)
        if seated and not crew.agreed(u):
            return await it.response.send_message(view=cards.CardView(cards.container(   # a card can't carry content
                cards.text("First read the Crew Agreement and press **I agree**. Then everything opens."),
                cards.row(DeskButton("read", main=True))), timeout=600), ephemeral=True)
        if act == "open":
            await it.response.defer(ephemeral=True)
            try:      # the data is read here, the drawing runs off the event loop
                shown = self.desk_week(u)
                png = await asyncio.to_thread(opsart.my_desk, shown)
            except Exception as e:  # noqa: BLE001  (a picture must never keep someone from their desk)
                log.warning("my desk picture: %s", e)
                return await it.followup.send(view=self.desk_view(u), ephemeral=True)
            msg = await it.followup.send(view=self.desk_view(u, art=True, live="on"), ephemeral=True, wait=True,
                                         file=discord.File(io.BytesIO(png), DESK_PNG))
            return self.keep_desk_live(u, msg, shown)
        if act in ("resign", "unresign"):
            ex = it.client.get_cog("Exits")
            if not seated or ex is None:
                return await it.response.send_message("Only staff with a seat can resign.", ephemeral=True)
            if act == "resign":
                from .exits import ResignModal
                return await it.response.send_modal(ResignModal())
            await it.response.defer(ephemeral=True, thinking=True)
            return await it.followup.send(await ex.cancel(u), ephemeral=True)
        if act == "plan":
            from .qasessions import PlanModal, can_plan
            if not can_plan(u):
                return await it.response.send_message("Senior QA and up plan sessions.", ephemeral=True)
            return await it.response.send_modal(PlanModal(u))
        if act == "missions":
            mc = it.client.get_cog("Missions")
            if mc is None:
                return await it.response.send_message("Missions are off right now.", ephemeral=True)
            return await mc.show(it)
        if act in ("training", "trainees"):
            g = it.client.get_cog("Growth")
            if g is None:
                return await it.response.send_message("Training is off right now.", ephemeral=True)
            return await (g.show_training(it) if act == "training" else g.show_trainees(it))
        if act == "on":
            await it.response.defer(ephemeral=True, thinking=True)
            return await it.followup.send(await self.sign_on(u), ephemeral=True)
        if act in ("off", "stop"):
            await it.response.defer(ephemeral=True, thinking=True)
            return await it.followup.send(await self.sign_off(u, "you signed off"), ephemeral=True)
        if act == "still":   # v4: answering "Still on?" isn't work: the shift still only counts real actions
            db.run("UPDATE hq_shifts SET asked=NULL, still=? WHERE user_id=? AND end_at IS NULL", db.now(), u)
            return await it.response.send_message("Great, you're still on.", ephemeral=True)
        if act == "leave":
            if not seated:
                return await it.response.send_message("Leave is for staff with a seat.", ephemeral=True)
            return await it.response.send_modal(LeaveModal(self))
        if act == "back":
            return await it.response.send_message(self.end_leave(u), ephemeral=True)
        if act == "tz":
            if not seated:
                return await it.response.send_message("Only seats have a time zone here.", ephemeral=True)
            return await it.response.send_modal(TzModal())
        if act == "raise":
            c = self.hqcog()
            return await it.response.send_message(hqmod.RAISE_HELP, view=hqmod.KindPicker(c), ephemeral=True)
        if act == "id":
            await it.response.defer(ephemeral=True, thinking=True)
            png = await self.id_png(u)
            return await it.followup.send(file=discord.File(io.BytesIO(png), "crew-id.png"), ephemeral=True)

    # ---------------- My Desk ----------------
    # ---------------- My Desk stays live while it is open ----------------
    def poke_desk(self, uid: int) -> None:
        """Something just changed for this person (they pressed a desk button): refresh their open My Desk now."""
        ev = self.desk_wake.get(uid)
        if ev:
            ev.set()

    def keep_desk_live(self, uid: int, msg, shown) -> None:
        old = self.desk_tasks.pop(uid, None)
        if old:
            old.cancel()                      # one live desk per person: the newest one
        if len(self.desk_tasks) >= DESK_LIVE_MAX:
            return
        self.desk_wake[uid] = asyncio.Event()
        t = asyncio.get_running_loop().create_task(self.desk_live(uid, msg, shown))
        self.desk_tasks[uid] = t
        t.add_done_callback(lambda done, u=uid: self.desk_tasks.pop(u, None) if self.desk_tasks.get(u) is done else None)

    async def desk_live(self, uid: int, msg, shown) -> None:
        """An open My Desk is looked at again every DESK_LIVE_EVERY seconds (at once after a desk button). When
        anything moved (the clock, a day, a number, Miles, signed on or off) the picture and the buttons are swapped
        in place. Discord lets the bot edit a private card for 15 minutes; then the card says how to get a new one."""
        end = db.now() + DESK_LIVE_MIN * 60
        ev = self.desk_wake[uid]
        try:
            while db.now() < end:
                try:
                    await asyncio.wait_for(ev.wait(), timeout=DESK_LIVE_EVERY)
                    await asyncio.sleep(1.5)          # let the press finish its own work first
                except asyncio.TimeoutError:
                    pass
                ev.clear()
                now = self.desk_week(uid)
                if now == shown:
                    continue
                art = await asyncio.to_thread(opsart.my_desk, now)
                await msg.edit(view=self.desk_view(uid, art=True, live="on"),
                               attachments=[discord.File(io.BytesIO(art), DESK_PNG)])
                shown = now
            await msg.edit(view=self.desk_view(uid, art=True, live="over"))
        except discord.HTTPException as e:            # the card was closed or the 15 minutes are over
            log.info("my desk live %s: %s", uid, e)
        except Exception as e:  # noqa: BLE001
            log.warning("my desk live %s: %s", uid, e)
        finally:
            if self.desk_wake.get(uid) is ev:
                self.desk_wake.pop(uid, None)

    def desk_week(self, uid: int, now: float | None = None) -> opsart.DeskWeek:
        """What the My Desk picture shows, read fresh on every open (so it is as live as the person looks at it)."""
        now = now or db.now()
        s = crew.get(uid)
        seated = bool(s and s.status == "active")
        wk = crew.this_week(now)
        a, _ = crew.week_bounds(wk)
        n = len(crew.active_days(uid, wk))
        goals = []
        if seated:
            from .. import teamset
            if teamset.applies(wk):
                goals = [(label, n if k == "active_days" else have, want)
                         for k, label, have, want in teamset.progress(uid, wk)]
            goals = goals or [("Active days", n, crew.need_for(uid, wk))]
        t = datetime.fromtimestamp(now, timezone.utc) + timedelta(minutes=s.tz_min if s else 0)
        month0 = datetime.fromtimestamp(now, timezone.utc).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        state = "leave" if crew.on_leave_now(uid, today(now)) else "on" if crew.open_shift(uid) else "off"
        return opsart.DeskWeek(
            name=self.name_of(uid), title=hqmod.seat_title(s, uid), staff_no=crew.staff_no_text(s.staff_no) if s else "",
            team=opsdata.team_key(s.team) if seated else None, local=f"{t:%H:%M}",
            tz=crew.tz_text(s.tz_min) if s and staffprofile.tz_set(uid) else "UTC" if not s else "",
            marks=week_marks(uid, now), today=datetime.fromtimestamp(now, timezone.utc).weekday(), goals=goals,
            miles_week=crew.miles(uid, a), miles_month=crew.miles(uid, month0.timestamp()),
            streak=crew.streak(uid, wk), state=state)

    def desk_parts(self, uid: int, now: float | None = None, art: bool = False) -> list:
        now = now or db.now()
        seats = crew.all_seats()
        s = seats.get(uid)
        seated = bool(s and s.status == "active")
        boss = crew.manager(uid, seats, hqmod.director(), hqmod.founders())
        wk = crew.this_week(now)
        n = len(crew.active_days(uid, wk))
        need = crew.need_for(uid, wk)
        marks = week_marks(uid, now)
        dots = "  ".join(DAYS[i] + {"work": "✓", "leave": "~", "none": "·", "future": ""}[m] for i, m in enumerate(marks))
        month0 = datetime.fromtimestamp(now, timezone.utc).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        a, _ = crew.week_bounds(wk)
        head = hqmod.seat_title(s, uid)
        report = f"You report to <@{boss}>." if boss else "You report to the Founders."
        if art:      # the picture already shows the name, seat, staff number and local time
            who = [report]
        else:
            who = [f"**{head}**" + (f", staff number {crew.staff_no_text(s.staff_no)}" if s else "")]
            if s:
                who.append(f"Your time: {local_time(s.tz_min, now)}")
            who.append(report)
        parts = [cards.title("My Desk", "\n".join(who))]
        if art:      # the picture carries the week (day tiles, a bar per number, Miles, streak)
            parts.append(discord.ui.MediaGallery(discord.MediaGalleryItem(f"attachment://{DESK_PNG}")))
        else:        # no picture (it failed to draw): the same facts in words
            parts += [cards.divider(),
                      cards.section("This week", f"`{dots}`\n-# ✓ = a day you worked. ~ = a leave day.\n"
                                    + week_goals(uid, wk, n, need)
                                    + f"\nMiles (points for your work): **{crew.miles(uid, a)}** this week, "
                                    f"**{crew.miles(uid, month0.timestamp())}** this month."
                                    f"\nGreen weeks in a row: **{crew.streak(uid, wk)}**. "
                                    "A green week = you reached every goal above.")]
        if seated:
            parts.append(cards.section("Your job", job_text(s)))
        waiting = []
        from .. import mentor
        if seated and mentor.open_flow(uid):
            waiting.append("Finish your **setup** with the mentor bot (button below)")
        elif seated and not staffprofile.filled(uid):
            waiting.append("Set up your **staff profile** (2 minutes, button below)")
        raised = [r for r in db.q("SELECT to_ids FROM raises WHERE status='open'") if uid in crew.jload(r["to_ids"])]
        if raised:
            waiting.append(f"**{len(raised)}** question(s) from staff wait for your answer. "
                           "Open the bot's DM and press **Handle it**.")
        pend = self.leave_waiting_on(uid)
        if pend:
            waiting.append(f"**{pend}** leave request(s) wait for your yes or no. Press **Approve** or **Deny** on "
                           "the card. It is in " + self.leads_link(uid) + " and in the bot's DM.")
        tn = training.trainees_of(uid, seats)
        if tn:
            waiting.append(f"**{len(tn)}** trainee(s) need your help. Press **My trainees** below.")
        pr = growth.waiting_promos(uid, seats, hqmod.is_boss(uid))
        if pr:
            waiting.append(f"**{len(pr)}** promotion card(s) wait for your answer in " + self.leads_link(uid) + ".")
        if switch("crew_work"):
            mine = missions.mine(uid)
            if mine:
                waiting.append(f"**{len(mine)}** mission(s) you claimed. Press **Missions** below to see them.")
            for q_uid, d in quiet.quiet_for_manager(uid, now):
                waiting.append(f"Check in with <@{q_uid}>: quiet for {d} days (a kind message, offer leave)")
        sh = crew.open_shift(uid)
        if sh:
            waiting.append("You're signed on" + (" (by your work; it ends 20 min after your last action)"
                                                 if sh["auto"] else ""))
        going = exits.pending(uid)
        if going:
            waiting.append(f"You resigned: last day {going['last_day']} (Cancel resignation below)")
        parts.append(cards.section("Waiting for you", "\n".join(f"- {w}" for w in waiting) or "Nothing right now."))
        lv = crew.on_leave_now(uid, today(now))
        nxt = db.one("SELECT * FROM hq_leave WHERE user_id=? AND status IN ('approved','pending') AND start>? "
                     "ORDER BY start LIMIT 1", uid, today(now))
        if lv:
            parts.append(cards.section("Leave", f"On leave until {lv['end_day']}. Nothing is expected of you.\n"
                                                "Back early? Press **I'm back** below."))
        elif nxt:
            parts.append(cards.section("Leave", f"Your next leave: {nxt['start']} to {nxt['end_day']}. " + (
                "It is approved." if nxt["status"] == "approved" else
                "It still needs a yes. You get a DM with the answer.")))
        return parts

    def desk_view(self, uid: int, art: bool = False, live: str | None = None) -> cards.CardView:
        on_leave = crew.on_leave_now(uid, today())
        s = crew.get(uid)
        seated = bool(s and s.status == "active")
        row1 = [DeskButton("off" if crew.open_shift(uid) else "on"), DeskButton("back" if on_leave else "leave"),
                DeskButton("raise"), DeskButton("profile", main=seated and not staffprofile.filled(uid)),
                HelpButton("desk")]
        row2 = [DeskButton("id")]
        t = training.get(uid)
        if t and t["state"] == "on":
            row2.append(DeskButton("training"))
        if training.trainees_of(uid, crew.all_seats()):
            row2.append(DeskButton("trainees"))
        if switch("crew_work"):
            row2.append(DeskButton("missions"))
        from .qasessions import can_plan
        if can_plan(uid):
            row2.append(DeskButton("plan"))
        row3 = [DeskButton("tz")]
        from .. import mentor
        if seated and mentor.open_flow(uid):
            row3.insert(0, DeskButton("setup", main=True))
        if seated and s.team in teamset.TEAMS and teamset.may_view(uid, s.team, hqmod.is_boss(uid)):
            row3.append(DeskButton("team"))
        if seated:
            row3.append(DeskButton("unresign" if exits.pending(uid) else "resign"))
        return cards.CardView(cards.container(*self.desk_parts(uid, art=art), cards.divider(), cards.row(*row1),
                                              cards.row(*row2[:5]), cards.row(*row3),
                                              cards.small("Only you can see this. Doing real work signs you on by "
                                                          "itself." + DESK_LIVE_TEXT.get(live, ""))), timeout=900)

    def leave_waiting_on(self, uid: int) -> int:
        n = 0
        for r in db.q("SELECT * FROM hq_leave WHERE status='pending'"):
            if self.may_decide(uid, r):
                n += 1
        return n

    # ---------------- Sign on / off ----------------
    async def sign_on(self, uid: int) -> str:
        now = db.now()
        if crew.on_leave_now(uid, today(now)):
            return "You're on leave. Press I'm back on My Desk first."
        sh = crew.open_shift(uid)
        if sh and sh["auto"]:
            db.run("UPDATE hq_shifts SET auto=0, last_action=?, asked=NULL WHERE id=?", now, sh["id"])
            self.mark_board()
            return "Signed on. You stay on until you press Sign off (the bot checks in after 45 quiet minutes)."
        if not crew.sign_on(uid, now):
            return "You're already signed on."
        points.go_on_duty(uid, hours=crew.SHIFT_CAP_H)
        await self.on_duty_role(uid, True)
        self.mark_board()
        return "Signed on. New tickets and incidents ping you first. Press Sign off when you stop."

    async def sign_off(self, uid: int, why: str, end_at: float | None = None) -> str:
        hours = crew.sign_off(uid, end_at)
        points.go_off_duty(uid)
        await self.on_duty_role(uid, False)
        self.mark_board()
        if hours is None:
            return "You weren't signed on."
        return (f"You are signed off. This shift was **{hours:.1f}** hours long."
                + ("" if why == "you signed off" else f" ({why[:1].upper()}{why[1:]}.)"))

    async def on_duty_role(self, uid: int, on: bool) -> None:
        key = (hqmod.conf().get("main_roles") or {}).get("on_duty")
        g = self.main()
        r = role_by_key(g, key) if g and key else None
        m = g.get_member(uid) if g else None
        if not (r and m):
            return
        try:
            if on and r not in m.roles:
                await m.add_roles(r, reason="Signed on in Staff HQ")
            elif not on and r in m.roles:
                await m.remove_roles(r, reason="Signed off in Staff HQ")
        except discord.HTTPException as e:
            log.warning("on duty role %s: %s", uid, e)

    # ---------------- leave ----------------
    async def request_leave(self, user: discord.abc.User, first: str, last: str, why: str) -> str:
        now = db.now()
        problem, days = crew.leave_check(first, last, today(now))
        if problem:
            return problem
        clash = db.one("SELECT * FROM hq_leave WHERE user_id=? AND status IN ('approved','pending') AND NOT "
                       "(end_day<? OR start>?)", user.id, first, last)
        if clash:
            return (f"You already have leave {clash['start']} to {clash['end_day']} "
                    f"({'approved' if clash['status'] == 'approved' else 'still waiting for a yes'}).")
        recent = crew.leaves_recent(user.id, now)
        who = crew.leave_approver_for(user.id, days, now)
        status = "approved" if who == "auto" else "pending"
        lid = db.run("INSERT INTO hq_leave(user_id, start, end_day, category, status, created) VALUES(?,?,?,?,?,?)",
                     user.id, first, last, why, status, now)
        if status == "approved":
            if first == today(now) and crew.open_shift(user.id):
                await self.sign_off(user.id, "leave started")
            note = " Heads-up: that's your 3rd leave in 60 days, so your Supervisor sees it." if recent >= 2 else ""
            if recent >= 2:
                await self.post_leave_card(lid, flag_only=True)
            return (f"Leave approved: {first} to {last} ({days} days). Nothing is expected of you then.{note}\n"
                    "Back early? Open My Desk and press **I'm back** (it replaces Take leave while you're away).")
        await self.post_leave_card(lid)
        return (f"Your leave of **{days}** days needs a yes from "
                f"{'your Supervisor' if who == 'supervisor' else 'Kian'}. Up to **{crew.AUTO_LEAVE_DAYS}** days of leave "
                f"in **{crew.AUTO_LEAVE_WINDOW}** days is approved at once. More needs a yes. You get the answer by DM.")

    def leave_card(self, r, flag_only: bool = False) -> discord.Embed:
        seats = crew.all_seats()
        days = crew.leave_check(r["start"], r["end_day"], r["start"])[1]
        recent = crew.leaves_recent(r["user_id"], db.now())
        body = ui.kv(("Who", hqmod.who(r["user_id"], seats)), ("Dates", f"{r['start']} to {r['end_day']} ({days} days)"),
                     ("Why", crew.CATEGORIES.get(r["category"], r["category"])))
        if recent >= 3:
            body += f"\nNote: {recent} leaves in the last 60 days."
        title = "Leave taken (FYI)" if flag_only else "Leave to approve"
        return ui.card(title, body, tone="wait" if not flag_only else "brand")

    async def post_leave_card(self, lid: int, flag_only: bool = False) -> None:
        r = db.one("SELECT * FROM hq_leave WHERE id=?", lid)
        days = crew.leave_check(r["start"], r["end_day"], r["start"])[1]
        view = None
        if not flag_only:
            view = discord.ui.View(timeout=None)
            view.add_item(LeaveButton("ok", lid))
            view.add_item(LeaveButton("no", lid))
        if crew.leave_approver(days) == "director" and not flag_only:
            for d in hqmod.director():
                await self.dm(d, embed=self.leave_card(r), view=view)
            return
        s = crew.get(r["user_id"])
        g = self.hq()
        ch = channel_by_key(g, f"{s.team}_leads") if g and s and s.team else (channel_by_key(g, "management") if g else None)
        if ch:
            boss = crew.manager(r["user_id"], crew.all_seats(), hqmod.director(), hqmod.founders())
            await ch.send(f"<@{boss}>" if boss and not flag_only else None, embed=self.leave_card(r, flag_only),
                          view=view, allowed_mentions=discord.AllowedMentions(users=True))
        elif not flag_only:
            for d in hqmod.director():
                await self.dm(d, embed=self.leave_card(r), view=view)

    def may_decide(self, uid: int, r) -> bool:
        if uid == r["user_id"]:
            return False
        days = crew.leave_check(r["start"], r["end_day"], r["start"])[1]
        if crew.leave_approver(days) == "director":
            return uid in hqmod.director() or uid in hqmod.founders()
        if hqmod.is_boss(uid):
            return True
        seats = crew.all_seats()
        return any(uid in lv for lv in crew.chain(r["user_id"], seats, hqmod.director(), hqmod.founders()))

    async def decide_leave(self, lid: int, by: discord.abc.User, ok: bool) -> str:
        r = db.one("SELECT * FROM hq_leave WHERE id=?", lid)
        if r is None or r["status"] != "pending":
            return "Already decided."
        if not self.may_decide(by.id, r):
            return "Only a manager above this person can answer this leave request. Nobody answers their own."
        if not db.changes("UPDATE hq_leave SET status=?, decided_by=? WHERE id=? AND status='pending'",
                          "approved" if ok else "denied", by.id, lid):
            return "Already decided."
        crew.work(by.id, "leave_decided", f"leave:{lid}")
        from .. import records
        records.add("leave", by.id, r["user_id"], {"lid": lid},
                    f"Leave {'approved' if ok else 'denied'} {r['start']} to {r['end_day']} for <@{r['user_id']}>")
        await self.dm(r["user_id"], embed=ui.card(
            "Leave approved" if ok else "Leave not approved",
            f"{r['start']} to {r['end_day']}." + ("" if ok else " Talk to your Supervisor if you need it anyway."),
            tone="good" if ok else "wait"))
        return f"Done: leave {'approved' if ok else 'denied'}. They were told by DM."

    def end_leave(self, uid: int) -> str:
        t = today()
        r = crew.on_leave_now(uid, t)
        if not r:
            up = db.one("SELECT * FROM hq_leave WHERE user_id=? AND status IN ('approved','pending') AND start>? "
                        "ORDER BY start LIMIT 1", uid, t)
            if up:
                db.run("UPDATE hq_leave SET status='cancelled' WHERE id=?", up["id"])
                return f"Cancelled your leave from {up['start']}."
            return "You're not on leave."
        if r["start"] == t:
            db.run("UPDATE hq_leave SET status='cancelled' WHERE id=?", r["id"])
        else:
            y = (datetime.fromisoformat(t) - timedelta(days=1)).strftime("%Y-%m-%d")
            db.run("UPDATE hq_leave SET end_day=?, welcomed=1 WHERE id=?", y, r["id"])
        return "Welcome back!"

    # ---------------- ID card ----------------
    async def headshot(self, uid: int) -> bytes | None:
        link = db.one("SELECT roblox_id FROM links WHERE discord_id=?", uid)
        if not link:
            return None
        try:
            async with http().get("https://thumbnails.roblox.com/v1/users/avatar-headshot",
                                  params={"userIds": link["roblox_id"], "size": "150x150", "format": "Png"}) as r:
                url = (await r.json())["data"][0]["imageUrl"]
            async with http().get(url) as r:
                return await r.read() if r.status == 200 else None
        except Exception:  # noqa: BLE001  (no picture is fine)
            return None

    async def id_png(self, uid: int) -> bytes:
        seats = crew.all_seats()
        s = seats.get(uid)
        boss = crew.manager(uid, seats, hqmod.director(), hqmod.founders())
        user = self.bot.get_user(uid) or await self.bot.fetch_user(uid)
        boss_txt = "-"
        if boss:
            bu = self.bot.get_user(boss)
            boss_txt = f"{hqmod.seat_title(seats.get(boss), boss)} · {bu.name if bu else boss}"
        wk = crew.this_week()
        st = crew.streak(uid, wk)
        month0 = datetime.now(timezone.utc).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        d = idcard.CardData(
            name=user.name, staff_no=crew.staff_no_text(s.staff_no) if s else "AS-----",
            title=hqmod.seat_title(s, uid), team=s.team if s and s.status == "active" else None,
            local_time=local_time(s.tz_min if s else 120), since=datetime.fromtimestamp(
                s.since if s else db.now(), timezone.utc).strftime("%d %b %Y"),
            reports_to=boss_txt, week=week_marks(uid), streak=st, sotw=int(db.kv_get(f"sotw_count:{uid}", 0) or 0),
            miles_month=crew.miles(uid, month0.timestamp()), stamps=stamps_for(uid, st),
            photo=await self.headshot(uid), former=bool(s and s.status != "active"))
        return idcard.render(d)

    def rank_kit(self, s: crew.Seat, seats: dict) -> discord.Embed:
        kits, duties = text().get("kits") or {}, text().get("duties") or {}
        title = crew.title(s.team, s.rank, hqmod.teams())
        boss = crew.manager(s.user_id, seats, hqmod.director(), hqmod.founders())
        lines = [kits.get(s.rank, "")]
        team_duties = (duties.get(s.team or "") or {})
        if s.rank in team_duties:
            lines.append(f"**Your work:** {team_duties[s.rank]}")
        elif s.rank in ("supervisor", "head") and team_duties.get("senior"):
            lines.append(f"**Plus everything a Senior does:** {team_duties['senior']}")
        return ui.card(f"You're {title}", "\n\n".join(x for x in lines if x),
                       fields=[("You report to", f"<@{boss}>" if boss else "Kian", True),
                               ("Staff number", crew.staff_no_text(s.staff_no), True)], tone="good")

    # ---------------- cards in HQ ----------------
    def name_of(self, uid: int) -> str:
        g = self.hq()
        m = g.get_member(uid) if g else None
        return m.display_name if m else names.who(uid, link=False)

    @staticmethod
    def rank_of(uid: int) -> str:
        s = crew.get(uid)
        if s and s.status == "active":
            return RANKS.get(s.rank, s.rank.capitalize())
        return {"Director of Operations": "Director"}.get(hqmod.seat_title(None, uid), hqmod.seat_title(None, uid))

    def board_picture(self, now: float | None = None) -> bytes:
        """The live Ops Center picture (asbot/opsart.py) from real shifts, tickets, bugs and incidents."""
        return opsart.ops_center(opsdata.ops(now or db.now(), self.name_of, self.rank_of))

    @staticmethod
    def leads_link(uid: int) -> str:
        """The leaders' channel of this person's team as a link (bosses without a team: the management channel)."""
        s = crew.get(uid)
        key = f"{s.team}_leads" if s and s.status == "active" and s.team in ("qa", "support", "media") else "management"
        return hqmod.hq_links("{#%s}" % key)

    @staticmethod
    def board_clock(now: float) -> str:
        """The picture counts in UTC and nobody on staff lives there: this line puts its times on the reader's own
        clock (Discord shows <t:...> in their time zone)."""
        t = datetime.fromtimestamp(now, timezone.utc)
        out = f"The picture uses UTC time. **{t:%H:%M} UTC** is <t:{int(now)}:t> on your clock."
        try:
            gap = opsart.next_gap(opsdata.forecast(now), t.hour + t.minute / 60)
        except Exception:  # noqa: BLE001  (the clock line never stops the board)
            gap = None
        if gap:
            day0 = now - now % 86400
            out += (f"\nNext gap: <t:{int(day0 + gap[0] * 3600)}:t> to <t:{int(day0 + gap[1] * 3600)}:t> on your "
                    "clock. Nobody is usually on then.")
        return out

    def board_view(self) -> cards.CardView:
        teams = hqmod.teams()
        now = db.now()
        art = cards.art(BOARD_ART, self.board_picture(now))
        return cards.CardView(cards.container(
            cards.text("**My Desk** has your week, leave and ID card. Doing real work signs you on by itself; "
                       "**Sign on** shows you're around before you start."),
            *([cards.section("Missions open", self._missions_line(teams))] if switch("crew_work") else []),
            cards.row(DeskButton("open", main=True), DeskButton("on"), DeskButton("off"), HelpButton("board")),
            cards.row(OpsViewSelect()),
            cards.small(self.board_clock(now)),
            cards.small(f"Live. Updated <t:{int(now)}:R>."),
            banner_name=art))

    def is_lead(self, uid: int) -> bool:
        s = crew.get(uid)
        return hqmod.is_boss(uid) or bool(s and s.status == "active" and s.rank in ("supervisor", "head", "ops"))

    def manager_text(self, uid: int) -> str:
        seats = crew.all_seats()
        boss = crew.manager(uid, seats, hqmod.director(), hqmod.founders())
        return f"{self.name_of(boss)} ({hqmod.seat_title(seats.get(boss), boss)})" if boss else "-"

    def file_png(self, uid: int, now: float | None = None) -> bytes:
        return opsart.staff_card(opsdata.staff_card(uid, now or db.now(), self.name_of, self.rank_of,
                                                    self.manager_text(uid)))

    async def show_view(self, it: discord.Interaction, what: str, target: int | None = None,
                        refresh: bool = False) -> None:
        """A private picture (My file, Coverage, Roster, Staff file). v4: with Refresh, which redraws it in place."""
        u = it.user.id
        s = crew.get(u)
        if not (hqmod.is_boss(u) or (s and s.status == "active")):
            return await it.response.send_message("This is for staff with a seat.", ephemeral=True)
        if what in ("roster", "file") and not self.is_lead(u):
            return await it.response.send_message("**Roster** and **Staff file** are for Supervisors and up. "
                                                  "**My file** shows your own card.", ephemeral=True)
        if what == "file" and target is None:
            return await it.response.send_message(view=cards.CardView(cards.container(
                cards.text("Whose staff file? You can open the people you manage."), cards.row(FilePick())),
                timeout=600), ephemeral=True)
        if what == "file" and not (can_see(u, target) and crew.get(target)):
            return await it.response.send_message("Only their own managers can open that file (or they have no "
                                                  "staff seat).", ephemeral=True)
        if refresh:
            await it.response.defer()
        else:
            await it.response.defer(ephemeral=True, thinking=True)
        now = db.now()
        t = datetime.fromtimestamp(now, timezone.utc)
        if what == "me":
            png = self.file_png(u, now)
        elif what == "file":
            png = self.file_png(target, now)
        elif what == "coverage":
            png = opsart.coverage_map(*opsdata.coverage(now))
        else:
            only = {x for x in crew.all_seats() if can_see(u, x)}
            png = opsart.roster(opsdata.roster(now, self.name_of, self.rank_of, only=only), t.hour + t.minute / 60)
        f = discord.File(io.BytesIO(png), f"{what}.png")
        v = discord.ui.View(timeout=None)
        v.add_item(RefreshButton(what, target or 0))
        text = f"Drawn <t:{int(now)}:R>"
        if refresh:
            await it.edit_original_response(content=text, attachments=[f], view=v)
        else:
            await it.followup.send(text, file=f, view=v, ephemeral=True)

    @staticmethod
    def _missions_line(teams: dict[str, str]) -> str:
        n = {t: missions.count_open(t) for t in teams}
        if not any(n.values()):
            return "None right now. The bot adds them when it finds a gap."
        return "\n".join(f"{name}: **{n[t]}** open" for t, name in teams.items()) + "\nPress **My Desk** below, then **Missions**."

    @staticmethod
    def _hours(hours: list[int]) -> str:
        if not hours:
            return "-"
        if len(hours) >= 24:
            return "all day (no shifts logged yet)"
        runs, start = [], hours[0]
        for a, b in zip(hours, hours[1:] + [None]):
            if b != a + 1:
                runs.append(f"{start:02d}-{a + 1:02d}")
                start = b
        return ", ".join(runs) + " UTC"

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

    # ---------------- loop: idle check, shift cap, welcome back, board ----------------
    @tasks.loop(minutes=5)
    @guarded
    async def loop(self):
        now = db.now()
        for sh in db.q("SELECT * FROM hq_shifts WHERE end_at IS NULL"):
            uid = sh["user_id"]
            if sh["auto"]:
                if now - sh["last_action"] >= crew.AUTO_END_MIN * 60 or now - sh["start"] >= crew.SHIFT_CAP_H * 3600:
                    await self.sign_off(uid, "auto", end_at=min(sh["last_action"] + crew.AUTO_END_MIN * 60, now))
                continue
            if now - sh["start"] >= crew.SHIFT_CAP_H * 3600:
                await self.sign_off(uid, "4 h shift cap", end_at=sh["start"] + crew.SHIFT_CAP_H * 3600)
                await self.dm(uid, embed=ui.card("Signed off", "Your shift hit 4 hours. Sign on again if you're "
                                                 "still working.", tone="brand"))
            elif sh["asked"] and now - sh["asked"] >= crew.IDLE_GRACE_MIN * 60:
                await self.sign_off(uid, "no answer to Still on?", end_at=sh["last_action"])
                await self.dm(uid, embed=ui.card("Signed off", "No answer to Still on?, so you're signed off. The "
                                                 "shift counts until your last action.", tone="brand"))
            elif not sh["asked"] and now - max(sh["last_action"], sh["still"] or 0) >= crew.IDLE_ASK_MIN * 60:
                db.run("UPDATE hq_shifts SET asked=? WHERE id=?", now, sh["id"])
                v = discord.ui.View(timeout=None)
                v.add_item(DeskButton("still"))
                v.add_item(DeskButton("stop"))
                sent = await self.dm(uid, embed=ui.card("Still on?", "You've been quiet for 45 minutes. Still working?",
                                                        tone="wait"), view=v)
                if not sent:   # DMs closed: can't ask, so the shift ends at the last action
                    await self.sign_off(uid, "DMs closed", end_at=sh["last_action"])
        t = today(now)
        for r in db.q("SELECT * FROM hq_leave WHERE status='approved' AND end_day<? AND welcomed=0", t):
            db.run("UPDATE hq_leave SET welcomed=1 WHERE id=?", r["id"])
            await self.dm(r["user_id"], embed=ui.card("Welcome back!", hqmod.hq_links(
                "Your leave is over.\nOpen My Desk in {#duty_board} to see what is waiting."), tone="good"))
        for r in db.q("SELECT * FROM hq_leave WHERE status='approved' AND start=?", t):   # leave started: off duty
            if crew.open_shift(r["user_id"]):
                await self.sign_off(r["user_id"], "leave started")
        await self.sync_leave_role(t)
        if self.board_dirty or points.dirty or int(now // 300) % 3 == 0:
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
    @app_commands.command(name="id", description="Your crew ID card (or someone's below you)")
    async def id_cmd(self, interaction: discord.Interaction, member: discord.User | None = None):
        target = member or interaction.user
        if not can_see(interaction.user.id, target.id):
            return await interaction.response.send_message("Only they and the people above them can see this.",
                                                           ephemeral=True)
        await interaction.response.defer(ephemeral=True, thinking=True)
        png = await self.id_png(target.id)
        await interaction.followup.send(file=discord.File(io.BytesIO(png), "crew-id.png"), ephemeral=True)

    @app_commands.command(name="desk", description="Open My Desk")
    async def desk_cmd(self, interaction: discord.Interaction):
        await self.press(interaction, "open")


class StaffCheck(commands.Cog):
    """Main server: anyone can check if someone really is staff (stops "I'm staff, give me your password")."""

    def __init__(self, bot):
        self.bot = bot

    @app_commands.command(name="staffcheck", description="Check if someone really is Airport Simulator staff")
    async def staffcheck(self, interaction: discord.Interaction, member: discord.Member):
        s = crew.get(member.id)
        uid = member.id
        if s and s.status == "active" and crew.agreed(uid):
            msg = f"✅ {member.mention} is Airport Simulator staff: **{hqmod.seat_title(s, uid)}** ({crew.staff_no_text(s.staff_no)})."
        elif hqmod.is_boss(uid) or uid in hqmod.devs():
            msg = f"✅ {member.mention} is Airport Simulator staff: **{hqmod.seat_title(None, uid)}**."
        elif is_staff(member):
            msg = f"✅ {member.mention} is Airport Simulator staff."
        else:
            msg = f"❌ {member.mention} is **not** Airport Simulator staff."
        msg += "\n-# Staff only ever help you through the bot's tickets. Never give anyone your password or login."
        await interaction.response.send_message(msg, ephemeral=True, allowed_mentions=discord.AllowedMentions.none())


async def setup(bot):
    gid = hqmod.conf().get("guild_id")
    await bot.add_cog(StaffCheck(bot))
    if gid:
        await bot.add_cog(Desk(bot), guilds=[discord.Object(int(gid))])
