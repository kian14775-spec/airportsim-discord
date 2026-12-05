"""Staff HQ, step 3: My Desk, the duty board (Sign on / Sign off, coverage), Take leave, the crew ID card,
the I agree button (cards: cogs/hqguide.py), and "?" help on every card. Texts: hq_text in config/bot.yaml.
`/staffcheck` lives in the main server so members can check if someone really is staff."""
from __future__ import annotations

import io
import logging
from datetime import datetime, timedelta, timezone

import discord
from discord import app_commands
from discord.ext import commands, tasks

from .. import cards, crew, db, exits, growth, hqart, hqguide, idcard, missions, names, points, training, ui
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
        body = (text().get("help") or {}).get(self.topic, "This card explains itself. Still stuck? Ask in #crew-chat.")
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
        msg = await self.cog.request_leave(interaction.user, str(self.first).strip(), str(self.last).strip(),
                                           (self.why.values or ["other"])[0])
        await interaction.response.send_message(msg, ephemeral=True)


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
        msg = await cog.decide_leave(self.lid, interaction.user, self.act == "ok")
        await interaction.response.send_message(msg, ephemeral=True)
        if msg.startswith("Done"):
            try:
                await interaction.message.edit(view=None)
            except discord.HTTPException:
                pass


# ---------------- duty board + desk buttons ----------------

class DeskButton(discord.ui.DynamicItem[discord.ui.Button], template=r"asbot:hqdesk:(?P<act>[a-z]+)"):
    LABELS = {"open": ("My Desk", discord.ButtonStyle.primary), "on": ("Sign on", discord.ButtonStyle.success),
              "off": ("Sign off", discord.ButtonStyle.secondary), "leave": ("Take leave", discord.ButtonStyle.secondary),
              "back": ("I'm back", discord.ButtonStyle.success), "id": ("My ID card", discord.ButtonStyle.secondary),
              "raise": ("Raise it", discord.ButtonStyle.secondary), "tz": ("Time zone", discord.ButtonStyle.secondary),
              "still": ("Yes, still on", discord.ButtonStyle.success), "stop": ("Sign me off", discord.ButtonStyle.secondary),
              "agree": ("I agree", discord.ButtonStyle.success),
              "training": ("Training", discord.ButtonStyle.primary),
              "trainees": ("My trainees", discord.ButtonStyle.secondary),
              "resign": ("Resign", discord.ButtonStyle.danger),
              "unresign": ("Cancel resignation", discord.ButtonStyle.success),
              "missions": ("Missions", discord.ButtonStyle.primary),
              "plan": ("Plan a test session", discord.ButtonStyle.secondary)}

    def __init__(self, act: str):
        label, style = self.LABELS[act]
        super().__init__(discord.ui.Button(label=label, style=style, custom_id=f"asbot:hqdesk:{act}"))
        self.act = act

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["act"])

    async def callback(self, interaction: discord.Interaction):
        cog: Desk = interaction.client.get_cog("Desk")
        await cog.press(interaction, self.act)


class TzModal(discord.ui.Modal, title="Your time zone"):
    tz = discord.ui.TextInput(label="Your UTC offset, like UTC+2, -5 or +5:30", max_length=10)

    async def on_submit(self, interaction: discord.Interaction):
        mins = crew.parse_tz(str(self.tz))
        s = crew.get(interaction.user.id)
        if mins is None or not s:
            return await interaction.response.send_message("Write it like UTC+2, -5 or +5:30.", ephemeral=True)
        s.tz_min = mins
        crew.save(s)
        db.kv_set(f"tz_set:{interaction.user.id}", 1)   # training check 1
        await interaction.response.send_message(f"Saved: {crew.tz_text(mins)}. Your local time is "
                                                f"{local_time(mins)}.", ephemeral=True)


class HandbookSelect(discord.ui.DynamicItem[discord.ui.Select], template=r"asbot:handbook"):
    def __init__(self):
        hb = text().get("handbook") or {}
        super().__init__(discord.ui.Select(custom_id="asbot:handbook", placeholder="Open a Handbook page",
                                           options=[discord.SelectOption(label=v["label"], value=k, emoji=v.get("emoji"))
                                                    for k, v in hb.items()] or [discord.SelectOption(label="-")]))

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls()

    async def callback(self, interaction: discord.Interaction):
        cog: Desk = interaction.client.get_cog("Desk")
        key = self.item.values[0] if self.item.values else "start"
        await interaction.response.send_message(embed=cog.handbook_page(interaction.user.id, key), ephemeral=True)


class Desk(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        crew.tables()
        bot.add_dynamic_items(HelpButton, LeaveButton, DeskButton, HandbookSelect)
        self.board_dirty = True
        points.duty_listeners.append(self.mark_board)   # old main-server duty buttons change who's on too
        self.loop.start()

    def cog_unload(self):
        self.loop.cancel()
        if self.mark_board in points.duty_listeners:
            points.duty_listeners.remove(self.mark_board)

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
            await cards.post_card("hq_board", ch, self.board_view(), banners=("board_duty",))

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
            c = self.hqcog()
            if c:
                await c.sync_roles(u, s)
                await c.sync_access()
            return await it.response.send_message(hqguide.agreement_done(int(hqmod.conf().get("guild_id") or 0) or None), ephemeral=True)
        if not (seated or hqmod.is_boss(u)):
            return await it.response.send_message("This is for staff with a seat.", ephemeral=True)
        if seated and not crew.agreed(u):
            return await it.response.send_message("First read the Crew Agreement in #start-here and press I agree.",
                                                  ephemeral=True)
        if act == "open":
            return await it.response.send_message(embed=self.desk_card(u), view=self.desk_view(u), ephemeral=True)
        if act in ("resign", "unresign"):
            ex = it.client.get_cog("Exits")
            if not seated or ex is None:
                return await it.response.send_message("Only staff with a seat can resign.", ephemeral=True)
            if act == "resign":
                from .exits import ResignModal
                return await it.response.send_modal(ResignModal())
            return await it.response.send_message(await ex.cancel(u), ephemeral=True)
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
            return await it.response.send_message(await self.sign_on(u), ephemeral=True)
        if act in ("off", "stop"):
            return await it.response.send_message(await self.sign_off(u, "you signed off"), ephemeral=True)
        if act == "still":
            crew.touch_shift(u, db.now())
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
            return await it.response.send_message("What kind is it?", view=hqmod.KindPicker(c), ephemeral=True)
        if act == "id":
            await it.response.defer(ephemeral=True, thinking=True)
            png = await self.id_png(u)
            return await it.followup.send(file=discord.File(io.BytesIO(png), "crew-id.png"), ephemeral=True)

    # ---------------- My Desk ----------------
    def desk_card(self, uid: int, now: float | None = None) -> discord.Embed:
        now = now or db.now()
        seats = crew.all_seats()
        s = seats.get(uid)
        boss = crew.manager(uid, seats, hqmod.director(), hqmod.founders())
        wk = crew.this_week(now)
        n = len(crew.active_days(uid, wk))
        need = crew.need_for(uid, wk)
        marks = week_marks(uid, now)
        dots = " ".join({"work": "🟩", "leave": "🟦", "none": "⬜", "future": "▫️"}[m] for m in marks)
        month0 = datetime.fromtimestamp(now, timezone.utc).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        a, _ = crew.week_bounds(wk)
        fields = [("This week", f"{dots}\n**{n} of {need}** active days" + (" ✅" if n >= need else ""), False),
                  ("Miles", f"{crew.miles(uid, a)} this week · {crew.miles(uid, month0.timestamp())} this month", True),
                  ("Streak", f"{crew.streak(uid, wk)} green week(s)", True)]
        waiting = []
        raised = [r for r in db.q("SELECT to_ids FROM raises WHERE status='open'") if uid in crew.jload(r["to_ids"])]
        if raised:
            waiting.append(f"{len(raised)} raised to you (check your DMs)")
        pend = self.leave_waiting_on(uid)
        if pend:
            waiting.append(f"{pend} leave request(s) to approve")
        tn = training.trainees_of(uid, seats)
        if tn:
            waiting.append(f"{len(tn)} trainee(s) to help (My trainees)")
        pr = growth.waiting_promos(uid, seats, hqmod.is_boss(uid))
        if pr:
            waiting.append(f"{len(pr)} promotion card(s) to answer in your -leads channel")
        if switch("crew_work"):
            mine = missions.mine(uid)
            if mine:
                waiting.append(f"{len(mine)} mission(s) you claimed (Missions)")
        if crew.open_shift(uid):
            waiting.append("You're signed on")
        going = exits.pending(uid)
        if going:
            waiting.append(f"You resigned: last day {going['last_day']} (Cancel resignation below)")
        fields.append(("Waiting for you", "\n".join(waiting) or "Nothing right now", False))
        lv = crew.on_leave_now(uid, today(now))
        nxt = db.one("SELECT * FROM hq_leave WHERE user_id=? AND status IN ('approved','pending') AND start>? "
                     "ORDER BY start LIMIT 1", uid, today(now))
        if lv:
            fields.append(("Leave", f"On leave until {lv['end_day']}. Nothing is expected of you.", False))
        elif nxt:
            fields.append(("Leave", f"{nxt['start']} to {nxt['end_day']} ({nxt['status']})", False))
        head = hqmod.seat_title(s, uid)
        sub = ui.kv(("Staff number", crew.staff_no_text(s.staff_no)) if s else ("Role", head),
                    ("Local time", local_time(s.tz_min, now)) if s else ("Local time", local_time(120, now)),
                    ("Reports to", f"<@{boss}>" if boss else "-"))
        return ui.card(f"🧳 My Desk · {head}", sub, fields=fields, tone="brand")

    def desk_view(self, uid: int) -> discord.ui.View:
        v = discord.ui.View(timeout=600)
        on_leave = crew.on_leave_now(uid, today())
        for act in ("off" if crew.open_shift(uid) else "on", "back" if on_leave else "leave", "id", "raise", "tz"):
            v.add_item(DeskButton(act))
        t = training.get(uid)
        if t and t["state"] == "on":
            v.add_item(DeskButton("training"))
        if training.trainees_of(uid, crew.all_seats()):
            v.add_item(DeskButton("trainees"))
        if switch("crew_work"):
            v.add_item(DeskButton("missions"))
        from .qasessions import can_plan
        if can_plan(uid):
            v.add_item(DeskButton("plan"))
        s = crew.get(uid)
        if s and s.status == "active":
            v.add_item(DeskButton("unresign" if exits.pending(uid) else "resign"))
        v.add_item(HelpButton("desk"))
        return v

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
        if not crew.sign_on(uid, now):
            return "You're already signed on."
        points.go_on_duty(uid, hours=crew.SHIFT_CAP_H)
        await self.on_duty_role(uid, True)
        self.mark_board()
        return "Signed on ✈ New tickets and incidents ping you first. Press Sign off when you stop."

    async def sign_off(self, uid: int, why: str, end_at: float | None = None) -> str:
        hours = crew.sign_off(uid, end_at)
        points.go_off_duty(uid)
        await self.on_duty_role(uid, False)
        self.mark_board()
        if hours is None:
            return "You weren't signed on."
        return f"Signed off ({why}). Shift: {hours:.1f} h."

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
            return f"You already have leave {clash['start']} to {clash['end_day']} ({clash['status']})."
        recent = crew.leaves_recent(user.id, now)
        who = crew.leave_approver(days)
        status = "approved" if who == "auto" else "pending"
        lid = db.run("INSERT INTO hq_leave(user_id, start, end_day, category, status, created) VALUES(?,?,?,?,?,?)",
                     user.id, first, last, why, status, now)
        if status == "approved":
            if first == today(now) and crew.open_shift(user.id):
                await self.sign_off(user.id, "leave started")
            note = " Heads-up: that's your 3rd leave in 60 days, so your Supervisor sees it." if recent >= 2 else ""
            if recent >= 2:
                await self.post_leave_card(lid, flag_only=True)
            return f"Leave approved: {first} to {last} ({days} days). Nothing is expected of you then.{note}"
        await self.post_leave_card(lid)
        return f"Sent for approval ({days} days goes to {'your Supervisor' if who == 'supervisor' else 'Kian'}). " \
               "You'll get the answer by DM."

    def leave_card(self, r, flag_only: bool = False) -> discord.Embed:
        seats = crew.all_seats()
        days = crew.leave_check(r["start"], r["end_day"], r["start"])[1]
        recent = crew.leaves_recent(r["user_id"], db.now())
        body = ui.kv(("Who", hqmod.who(r["user_id"], seats)), ("Dates", f"{r['start']} to {r['end_day']} ({days} days)"),
                     ("Why", crew.CATEGORIES.get(r["category"], r["category"])))
        if recent >= 3:
            body += f"\n⚠ {recent} leaves in the last 60 days."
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
            return "Only someone above them in the chain can decide this (never themselves)."
        if not db.changes("UPDATE hq_leave SET status=?, decided_by=? WHERE id=? AND status='pending'",
                          "approved" if ok else "denied", by.id, lid):
            return "Already decided."
        crew.work(by.id, "leave_decided", f"leave:{lid}")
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
        return "Welcome back! ✈"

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
            title=hqmod.seat_title(s, uid), team=s.team if s else None,
            local_time=local_time(s.tz_min if s else 120), since=datetime.fromtimestamp(
                s.since if s else db.now(), timezone.utc).strftime("%d %b %Y"),
            reports_to=boss_txt, week=week_marks(uid), streak=st, sotw=int(db.kv_get(f"sotw_count:{uid}", 0) or 0),
            miles_month=crew.miles(uid, month0.timestamp()), stamps=stamps_for(uid, st),
            photo=await self.headshot(uid), former=bool(s and s.status != "active"))
        return idcard.render(d)

    # ---------------- Handbook ----------------
    def handbook_page(self, uid: int, key: str) -> discord.Embed:
        hb = text().get("handbook") or {}
        page = hb.get(key) or hb.get("start") or {"label": "Handbook", "body": "-"}
        if key != "rank":
            return ui.card(f"{page.get('emoji', '')} {page['label']}".strip(), page["body"], tone="brand")
        seats = crew.all_seats()
        s = seats.get(uid)
        if not (s and s.status == "active"):
            body = ("The ladder is the same in every team: **Trainee → Junior → Senior → Supervisor → Head**. "
                    "Your title is the step + your team, like Senior QA.")
            return ui.card("🎖 Ranks", body, tone="brand")
        return self.rank_kit(s, seats)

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
        return ui.card(f"🎖 You're {title}", "\n\n".join(x for x in lines if x),
                       fields=[("You report to", f"<@{boss}>" if boss else "Kian", True),
                               ("Staff number", crew.staff_no_text(s.staff_no), True)], tone="good")

    # ---------------- cards in HQ ----------------
    def board_picture(self, now: float | None = None) -> bytes:
        """The drawn board: who's on now (name, title, since, their time) + when the crew is usually on."""
        now = now or db.now()
        seats = crew.all_seats()
        g = self.hq()
        people = []
        for u in points.on_duty_ids():
            s = seats.get(u)
            m = g.get_member(u) if g else None
            sh = crew.open_shift(u)
            since = datetime.fromtimestamp(sh["start"], timezone.utc).strftime("%H:%M UTC") if sh else "-"
            people.append(hqart.OnDuty(name=m.display_name if m else names.who(u, link=False),
                                       title=hqmod.seat_title(s, u), team=s.team if s else None, since=since,
                                       local=local_time(s.tz_min, now).split(" ")[0] if s else "-"))
        cov = crew.coverage(now - 28 * 86400, now)
        t = datetime.fromtimestamp(now, timezone.utc)
        return hqart.duty_board(people, cov, t.hour, f"{t:%H:%M} UTC")

    def board_view(self) -> cards.CardView:
        teams = hqmod.teams()
        art = cards.art("board_duty", self.board_picture())
        return cards.CardView(cards.container(
            cards.text("Press **Sign on** when you start working and **Sign off** when you stop. Everything that's "
                       "yours (your week, missions, leave, ID card) is on **My Desk**, and only you can see it."),
            *([cards.section("Missions open", self._missions_line(teams))] if switch("crew_work") else []),
            cards.row(DeskButton("open"), DeskButton("on"), DeskButton("off"), DeskButton("leave"), HelpButton("board")),
            banner_name=art))

    @staticmethod
    def _missions_line(teams: dict[str, str]) -> str:
        n = {t: missions.count_open(t) for t in teams}
        if not any(n.values()):
            return "None right now. The bot adds them when it finds a gap."
        return " · ".join(f"{name} {n[t]}" for t, name in teams.items()) + " (My Desk → Missions)"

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
            await cards.post_card("hq_board", board, self.board_view(), banners=("board_duty",))
            self.board_dirty = False

    # ---------------- loop: idle check, shift cap, welcome back, board ----------------
    @tasks.loop(minutes=5)
    @guarded
    async def loop(self):
        now = db.now()
        for sh in db.q("SELECT * FROM hq_shifts WHERE end_at IS NULL"):
            uid = sh["user_id"]
            if now - sh["start"] >= crew.SHIFT_CAP_H * 3600:
                await self.sign_off(uid, "4 h shift cap", end_at=sh["start"] + crew.SHIFT_CAP_H * 3600)
                await self.dm(uid, embed=ui.card("Signed off", "Your shift hit 4 hours. Sign on again if you're "
                                                 "still working.", tone="brand"))
            elif sh["asked"] and now - sh["asked"] >= crew.IDLE_GRACE_MIN * 60:
                await self.sign_off(uid, "no answer to Still on?", end_at=sh["last_action"])
                await self.dm(uid, embed=ui.card("Signed off", "No answer to Still on?, so you're signed off. The "
                                                 "shift counts until your last action.", tone="brand"))
            elif not sh["asked"] and now - sh["last_action"] >= crew.IDLE_ASK_MIN * 60:
                db.run("UPDATE hq_shifts SET asked=? WHERE id=?", now, sh["id"])
                v = discord.ui.View(timeout=None)
                v.add_item(DeskButton("still"))
                v.add_item(DeskButton("stop"))
                sent = await self.dm(uid, embed=ui.card("Still on? ✈", "You've been quiet for 45 minutes. Still working?",
                                                        tone="wait"), view=v)
                if not sent:   # DMs closed: can't ask, so the shift ends at the last action
                    await self.sign_off(uid, "DMs closed", end_at=sh["last_action"])
        t = today(now)
        for r in db.q("SELECT * FROM hq_leave WHERE status='approved' AND end_day<? AND welcomed=0", t):
            db.run("UPDATE hq_leave SET welcomed=1 WHERE id=?", r["id"])
            await self.dm(r["user_id"], embed=ui.card("Welcome back! ✈", "Your leave is over. Open My Desk in "
                                                      "#duty-board to see what's waiting.", tone="good"))
        for r in db.q("SELECT * FROM hq_leave WHERE status='approved' AND start=?", t):   # leave started: off duty
            if crew.open_shift(r["user_id"]):
                await self.sign_off(r["user_id"], "leave started")
        if self.board_dirty or points.dirty or int(now // 300) % 3 == 0:
            g = self.hq()
            ch = channel_by_key(g, "duty_board") if g else None
            if ch:
                await cards.post_card("hq_board", ch, self.board_view(), banners=("board_duty",))
            self.board_dirty = False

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
