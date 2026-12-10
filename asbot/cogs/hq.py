"""Staff HQ: seats (/seat), the chain of command (/org), Raise it (/raise), the Your day DM (/day),
the role mirror (HQ seat -> HQ roles + the main server's team role) and access to rank-only channels.
Rules live in asbot/crew.py. Commands exist only in Staff HQ (the cog is added with guilds=[hq])."""
from __future__ import annotations

import asyncio
import io
import json
import logging
from datetime import datetime, timezone

import discord
from discord import app_commands
from discord.ext import commands, tasks

from .. import crew, db, opsart, opsdata, records, ui
from ..core import cfg, guarded, log_staff, role as role_by_key, channel as channel_by_key, switch

log = logging.getLogger(__name__)

RANK_ROLE = {"trainee": "trainee", "junior": "junior", "senior": "senior", "supervisor": "supervisor", "head": "head"}
HQ_MANAGED = {"trainee", "junior", "senior", "supervisor", "head", "qa", "support", "media", "management"}
ESCALATE_H = {"urgent": 12, "sev1": 1}          # others: hq.raise_escalate_hours (48)
# Shown above the five kind buttons (My Desk -> Raise it, and /raise). The bold names are the button labels.
RAISE_HELP = ("**Raise it** sends a question or a problem to the person above you. They answer by DM. Pick one:\n"
              f"**{crew.KINDS['normal']}** and **{crew.KINDS['urgent']}** go to your manager.\n"
              f"**{crew.KINDS['manager']}** goes privately to the person above your manager.\n"
              f"**{crew.KINDS['dev']}** goes to the developers.\n"
              f"**{crew.KINDS['sev1']}** is for something very bad happening right now. "
              "It goes to Kian, the Ops Manager and every Head at once.")
ACCESS_BITS = discord.PermissionOverwrite(view_channel=True, send_messages=True, send_messages_in_threads=True,
                                          read_message_history=True)


def hq_links(text: str) -> str:
    """{#key} -> a clickable Staff HQ channel, also in a DM (the bot knows the HQ server from the config)."""
    from .. import hqguide
    g = conf().get("guild_id")
    return hqguide.links(text, int(g) if g else None, cmds=False)   # mostly DMs


def main_link(key: str, name: str) -> str:
    """A main-server channel as a link (its layout key), or "#name" when the bot does not know that server yet."""
    from .. import hqguide
    from ..core import main_guild_id
    out = hqguide.links("{#%s}" % key, main_guild_id(), cmds=False)
    return out if out.startswith("<#") else f"#{name}"


def conf() -> dict:
    return cfg().get("hq") or {}


def teams() -> dict[str, str]:
    return conf().get("teams") or {"qa": "QA", "support": "Support", "media": "Content"}


def director() -> list[int]:
    return [int(x) for x in conf().get("director") or []]


def founders() -> list[int]:
    return [int(x) for x in conf().get("founders") or []]


def devs() -> list[int]:
    return [int(x) for x in conf().get("devs") or []]


def _training_state(uid: int) -> str | None:
    from .. import training
    t = training.get(uid)
    return t["state"] if t else None


def is_boss(uid: int) -> bool:
    return uid in director() or uid in founders()


def seat_title(s: crew.Seat | None, uid: int | None = None) -> str:
    if s and s.status == "active":
        return crew.title(s.team, s.rank, teams())
    if uid in director():
        return "Director of Operations"
    if uid in founders():
        return "Founder"
    if uid in devs():
        return "Developer"
    return "Not on staff"


def who(uid: int, seats: dict[int, crew.Seat]) -> str:
    return f"<@{uid}> · {seat_title(seats.get(uid), uid)}"


def _now() -> float:
    return db.now()


# ---------------- Raise it ----------------

class RaiseModal(discord.ui.Modal, title="Raise it"):
    what = discord.ui.TextInput(label="What's going on?", style=discord.TextStyle.paragraph, max_length=1500)
    link = discord.ui.TextInput(label="Link (a message, ticket or post)", required=False, max_length=300)

    def __init__(self, cog: "HQ", kind: str):
        super().__init__()
        self.cog, self.kind = cog, kind

    async def on_submit(self, interaction: discord.Interaction):
        dd = interaction.client.get_cog("DevDesk")
        await interaction.response.defer(ephemeral=True, thinking=True)
        if self.kind == "dev" and dd is not None:   # a game change is a Dev Desk item, not a raise
            msg = await dd.from_raise(interaction.user, str(self.what), str(self.link) or None)
            return await interaction.followup.send(msg, ephemeral=True)
        rid, sent_to = await self.cog.new_raise(interaction.user, self.kind, str(self.what), str(self.link) or None)
        if not sent_to:
            return await interaction.followup.send(
                "Saved, but there's nobody above you to send it to. Kian has been told.", ephemeral=True)
        seats = crew.all_seats()
        names = ", ".join(who(u, seats) for u in sent_to)
        await interaction.followup.send(
            f"Sent (#{rid}). It went to {names}. You get the answer by DM. If nobody answers in "
            f"**{self.cog.escalate_hours(self.kind)}** hours, the bot sends it to the next person above them.",
            ephemeral=True)


class KindPicker(discord.ui.View):
    def __init__(self, cog: "HQ"):
        super().__init__(timeout=300)
        self.cog = cog
        for k, label in crew.KINDS.items():
            b = discord.ui.Button(label=label, style=discord.ButtonStyle.danger if k == "sev1"
                                  else discord.ButtonStyle.secondary if k != "normal" else discord.ButtonStyle.primary)
            b.callback = self._pick(k)
            self.add_item(b)

    def _pick(self, kind: str):
        async def cb(interaction: discord.Interaction):
            await interaction.response.send_modal(RaiseModal(self.cog, kind))
        return cb


class AnswerModal(discord.ui.Modal):
    text = discord.ui.TextInput(label="Your answer (goes to them by DM)", style=discord.TextStyle.paragraph,
                                max_length=1500)

    def __init__(self, cog: "HQ", rid: int, act: str):
        super().__init__(title="Handle it" if act == "handle" else "Pass it up")
        self.cog, self.rid, self.act = cog, rid, act
        if act == "pass":
            self.text.label, self.text.required = "Note for the next level (optional)", False

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)
        msg = await (self.cog.handle_raise if self.act == "handle" else self.cog.pass_raise)(
            self.rid, interaction.user, str(self.text) or None)
        await interaction.followup.send(msg, ephemeral=True)


class RaiseButton(discord.ui.DynamicItem[discord.ui.Button], template=r"asbot:raise:(?P<act>handle|pass):(?P<rid>\d+)"):
    def __init__(self, act: str, rid: int):
        super().__init__(discord.ui.Button(
            label="Handle it" if act == "handle" else "Pass up",
            style=discord.ButtonStyle.success if act == "handle" else discord.ButtonStyle.secondary,
            custom_id=f"asbot:raise:{act}:{rid}"))
        self.act, self.rid = act, rid

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["act"], int(match["rid"]))

    async def callback(self, interaction: discord.Interaction):
        cog: HQ = interaction.client.get_cog("HQ")
        r = db.one("SELECT * FROM raises WHERE id=?", self.rid)
        if r is None or r["status"] != "open":
            return await interaction.response.send_message("This one is already handled.", ephemeral=True)
        if interaction.user.id not in crew.jload(r["to_ids"]) and not is_boss(interaction.user.id):
            return await interaction.response.send_message("This was raised to someone else.", ephemeral=True)
        await interaction.response.send_modal(AnswerModal(cog, self.rid, self.act))


def raise_view(rid: int, can_pass: bool) -> discord.ui.View:
    v = discord.ui.View(timeout=None)
    v.add_item(RaiseButton("handle", rid))
    if can_pass:
        v.add_item(RaiseButton("pass", rid))
    return v


# ---------------- the cog ----------------

TEAM_CHOICES = [app_commands.Choice(name=n, value=k) for k, n in
                {"qa": "QA", "support": "Support", "media": "Content", "none": "No team (Ops Manager)"}.items()]
RANK_CHOICES = [app_commands.Choice(name=crew.RANK_NAMES[r], value=r) for r in crew.RANKS]


class HQ(commands.Cog):
    seat = app_commands.Group(name="seat", description="Staff seats: hire into a seat, promote, move, remove")
    day = app_commands.Group(name="day", description="Your day DM: when you get it")

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        crew.tables()
        bot.add_dynamic_items(RaiseButton)
        self.loop.start()
        self.day_loop.start()

    def cog_unload(self):
        self.loop.cancel()
        self.day_loop.cancel()

    # ---- servers ----
    def hq(self) -> discord.Guild | None:
        gid = conf().get("guild_id")
        return self.bot.get_guild(int(gid)) if gid else None

    def main(self) -> discord.Guild | None:
        return self.bot.get_guild(self.bot.guild_id)

    def escalate_hours(self, kind: str) -> int:
        return ESCALATE_H.get(kind, int(conf().get("raise_escalate_hours", 48)))

    async def hq_log(self, text: str) -> None:
        g = self.hq()
        ch = channel_by_key(g, "ops_log") if g else None
        if ch is None:
            log.info("hq log (no ops-log yet): %s", text)
            return
        try:
            title, body = ui.log_parts(text)      # what happened on top, one fact per line under it
            e = ui.card(title, body, footer=None)
            e.timestamp = discord.utils.utcnow()
            await ch.send(embed=e, allowed_mentions=discord.AllowedMentions.none())
        except discord.HTTPException as e:
            log.warning("hq log: %s", e)

    async def dm(self, uid: int, **kw) -> discord.Message | None:
        try:
            user = self.bot.get_user(uid) or await self.bot.fetch_user(uid)
            return await user.send(**kw)
        except discord.HTTPException:
            return None

    # ---- role mirror + access ----
    async def sync_roles(self, uid: int, s: crew.Seat | None) -> None:
        """HQ: team role + rank role (+ Management for Head / Ops). Main: the team role + Management.
        Only the roles this feature owns are touched."""
        seated = s is not None and s.status == "active"
        active = seated and crew.agreed(uid)          # roles only after the Crew Agreement
        await self.sync_start(uid, seated and not active)
        want_hq = set()
        if active:
            if s.team:
                want_hq.add(s.team)
            if s.rank in RANK_ROLE:
                want_hq.add(RANK_ROLE[s.rank])
            if s.rank in ("head", "ops"):
                want_hq.add("management")
        await self._set_roles(self.hq(), uid, want_hq, HQ_MANAGED, "Staff HQ seat")
        mr = conf().get("main_roles") or {}
        owned = {mr[k] for k in ("qa", "support", "media", "management") if mr.get(k)}
        want_main = set()
        if active:
            if s.team and mr.get(s.team):
                want_main.add(mr[s.team])
            if s.rank in ("head", "ops") and mr.get("management"):
                want_main.add(mr["management"])
        await self._set_roles(self.main(), uid, want_main, owned, "mirrored from the Staff HQ seat")

    async def _set_roles(self, guild, uid: int, want: set[str], owned: set[str], why: str) -> None:
        if guild is None:
            return
        m = guild.get_member(uid)
        if m is None:
            return
        add, drop = [], []
        for key in owned:
            r = role_by_key(guild, key)
            if r is None:
                if key in want:
                    log.info("hq: role key %s missing in %s (layout not applied yet)", key, guild.name)
                continue
            if key in want and r not in m.roles:
                add.append(r)
            elif key not in want and r in m.roles:
                drop.append(r)
        try:
            if add:
                await m.add_roles(*add, reason=why)
            if drop:
                await m.remove_roles(*drop, reason=why)
        except discord.HTTPException as e:
            log.warning("hq roles %s in %s: %s", uid, guild.name, e)

    async def sync_start(self, uid: int, waiting: bool) -> None:
        """A new hire sees only #start-here until they press I agree (a member overwrite, removed after)."""
        g = self.hq()
        ch = channel_by_key(g, "start_here") if g else None
        if ch is None:
            return
        mine = set(db.kv_get("hq_start_wait", []))
        try:
            if waiting and uid not in mine:
                m = g.get_member(uid)
                if m:
                    await ch.set_permissions(m, overwrite=discord.PermissionOverwrite(
                        view_channel=True, read_message_history=True, send_messages=False), reason="new hire: Crew Agreement")
                    mine.add(uid)
            elif not waiting and uid in mine:
                await ch.set_permissions(g.get_member(uid) or discord.Object(uid), overwrite=None, reason="agreed")
                mine.discard(uid)
        except discord.HTTPException as e:
            log.warning("hq start access %s: %s", uid, e)
        db.kv_set("hq_start_wait", sorted(mine))

    async def sync_access(self) -> None:
        """Rank-only channels (the -leads channels, appeals): one member overwrite per person who
        qualifies. Only overwrites the bot made itself are ever removed."""
        g = self.hq()
        if g is None:
            return
        seats = crew.all_seats()
        for key, rule in (conf().get("access") or {}).items():
            ch = channel_by_key(g, key)
            if ch is None:
                continue
            need = crew.LEVEL[rule.get("min_rank", "supervisor")]
            want = {s.user_id for s in seats.values() if s.status == "active" and crew.agreed(s.user_id) and (
                s.rank == "ops" or (s.team == rule.get("team") and s.level >= need))}
            mine = set(db.kv_get(f"hq_access:{key}", []))
            for uid in want - mine:
                m = g.get_member(uid)
                if m:
                    try:
                        await ch.set_permissions(m, overwrite=ACCESS_BITS, reason="Staff HQ seat")
                        mine.add(uid)
                    except discord.HTTPException as e:
                        log.warning("hq access %s %s: %s", key, uid, e)
            for uid in mine - want:
                obj = g.get_member(uid) or discord.Object(uid)
                try:
                    await ch.set_permissions(obj, overwrite=None, reason="Staff HQ seat changed")
                except discord.HTTPException as e:
                    log.warning("hq access remove %s %s: %s", key, uid, e)
                mine.discard(uid)
            db.kv_set(f"hq_access:{key}", sorted(mine))

    async def sync_bosses(self) -> None:
        """Founder / Director roles in HQ, and the Director role in main, follow config."""
        for guild, keys in ((self.hq(), (("founder", founders()), ("director", director()))),
                            (self.main(), (("director", director()),))):
            if guild is None:
                continue
            for key, ids in keys:
                r = role_by_key(guild, key)
                if r is None:
                    continue
                for uid in ids:
                    m = guild.get_member(uid)
                    if m and r not in m.roles:
                        try:
                            await m.add_roles(r, reason="hq: config")
                        except discord.HTTPException as e:
                            log.warning("hq boss role %s: %s", uid, e)

    # ---- seats ----
    async def arrival_art(self, member, team: str, title: str, boss: int | None, promoted: bool) -> bytes | None:
        """The flip board under a welcome / promotion line in #crew-notices, drawn off the event loop.
        None = no picture (a picture never blocks a seat change)."""
        try:
            s = crew.all_seats().get(member.id)
            b = self.bot.get_user(boss) if boss else None
            data = opsart.Arrival(name=member.display_name, title=title, team=opsdata.team_key(team),
                                  staff_no=crew.staff_no_text(s.staff_no) if s else "",
                                  boss=getattr(b, "display_name", None) or "Kian", promoted=promoted,
                                  date=f"{datetime.now(timezone.utc):%d %b}".lstrip("0"))
            return await asyncio.to_thread(opsart.arrivals_board, data)
        except Exception as e:  # noqa: BLE001
            log.warning("arrivals board %s: %s", member.id, e)
            return None

    async def set_seat(self, actor: discord.abc.User, member: discord.abc.User, team: str | None, rank: str,
                       reason: str | None) -> str:
        seats = crew.all_seats()
        before = seats.get(member.id)
        ok, why = crew.can_seat(actor.id, seats.get(actor.id), is_boss(actor.id), before, team, rank)
        if not ok:
            return why
        if member.bot:
            return "Bots can't hold a seat."
        problem = crew.check_unique(team, rank, seats, member.id) or crew.roblox_clash(member.id, seats)
        if problem:
            return problem
        if before and before.status == "active":   # v4: a promotion / move can be undone for 7 days
            records.add("seat_change", actor.id, member.id, {"team": before.team, "rank": before.rank},
                        f"{crew.title(before.team, before.rank, teams())} -> {crew.title(team, rank, teams())}")
        s = crew.Seat(member.id, team, rank, before.staff_no if before else 0, None,
                      before.tz_min if before else 0, before.since if before and before.status == "active" else 0)
        if rank in crew.CREW_RANKS:
            old = seats.get(before.manager_id) if before and before.manager_id else None
            keep = before and before.status == "active" and before.team == team and old and \
                old.status == "active" and old.rank == "supervisor" and old.team == team
            s.manager_id = before.manager_id if keep else \
                crew.pick_supervisor(team, s.tz_min, seats, int(conf().get("max_crew", 6)), exclude=member.id)
        crew.save(s)
        was = crew.title(before.team, before.rank, teams()) if before and before.status == "active" else "none"
        now = crew.title(team, rank, teams())
        crew.log_seat(member.id, actor.id, f"{was} -> {now}", reason)
        seats = crew.all_seats()
        if before and before.status == "active" and before.rank == "supervisor" and \
                (rank != "supervisor" or team != before.team):
            await self.rehome_crew(before.user_id)
        await self.sync_roles(member.id, s)
        await self.sync_access()
        new_seat = before is None or before.status != "active"
        moved = not new_seat and before.team != team
        lift = new_seat or crew.LEVEL[rank] > before.level
        mcog = self.bot.get_cog("Mentor")
        if mcog and (lift or moved):   # v4: the Mentor walks them through it (begun first: training waits for it)
            from .. import mentor
            mentor.begin(member.id, "hire" if new_seat else "promo", rank, team)
            db.kv_set(f"mentor_kind:{member.id}", "up" if lift else "move")     # the first screen says which it is
        grow = self.bot.get_cog("Growth")
        if grow:   # step 6a: a new Trainee starts training; promoted / moved out of Trainee = training stops
            if rank == "trainee" and not (before and before.status == "active" and before.rank == "trainee"):
                await grow.start_training(member.id, team)
            elif rank != "trainee" and before and before.rank == "trainee":
                grow.stop_training(member.id, "skipped")
        boss = crew.manager(member.id, seats, director(), founders())
        up = before is None or before.status != "active" or crew.LEVEL[rank] > before.level
        if up:       # everyone sees it: a welcome for a new seat, a well done for a promotion (nobody is pinged)
            ch = channel_by_key(self.hq(), "crew_notices") if self.hq() else None
            if ch:
                line = (f"**Promoted:** {member.mention} is now **{now}**. Well done!"
                        if before and before.status == "active" else
                        f"**Welcome:** {member.mention} joins as **{now}**. Say hi!")
                art = await self.arrival_art(member, team, now, boss, promoted=bool(before and before.status == "active"))
                kw = {"file": discord.File(io.BytesIO(art), "arrivals.gif")} if art else {}
                try:
                    await ch.send(line, allowed_mentions=discord.AllowedMentions.none(), **kw)
                except discord.HTTPException as e:
                    log.warning("crew notice: %s", e)
        crew.work(actor.id, "seat", f"seat:{member.id}:{db.now()}")
        if mcog and (lift or moved):
            await mcog.send(member.id)
        elif up:
            desk = self.bot.get_cog("Desk")
            if before is None or before.status != "active":
                if not crew.agreed(member.id):
                    await self.dm(member.id, embed=ui.card(
                        f"Welcome to Staff HQ, {now}", hq_links(
                            "1. Open {#start_here}.\n2. Read the Crew Agreement and press **I agree**.\n"
                            "3. Your team's channels open.\n4. Your training starts on My Desk in {#duty_board}."),
                        fields=[("Staff number", crew.staff_no_text(s.staff_no), True),
                                ("You report to", f"<@{boss}>" if boss else "Kian", True)], tone="good"))
                elif desk:
                    await self.dm(member.id, embed=desk.rank_kit(s, seats))
            elif desk:
                await self.dm(member.id, embed=desk.rank_kit(s, seats))
        await self.hq_log(f"Seat changed: <@{member.id}> · From {was} to **{now}** by <@{actor.id}>"
                          + (f" · {reason}" if reason else ""))
        wait = "" if crew.agreed(member.id) else \
            "\nTheir roles and channels come the moment they press **I agree** in #start-here. The bot DMed them how."
        return f"<@{member.id}> is now **{now}** ({crew.staff_no_text(s.staff_no)}), reporting to " + \
               (f"<@{boss}>." if boss else "Kian.") + wait

    async def remove_seat(self, actor_id: int, uid: int, reason: str | None, auto: bool = False,
                          why: str = "stepped") -> str:
        """why (v4): fired = the 180-day wait to apply; stepped / resigned / mistake = no wait. Undo for 7 days."""
        seats = crew.all_seats()
        s = seats.get(uid)
        if s is None or s.status != "active":
            return "They don't hold a seat."
        if not auto:
            ok, why_not = crew.can_remove(actor_id, seats.get(actor_id), is_boss(actor_id), s)
            if not ok:
                return why_not
        was = crew.title(s.team, s.rank, teams())
        snap = {"team": s.team, "rank": s.rank, "staff_no": s.staff_no, "manager_id": s.manager_id, "tz_min": s.tz_min,
                "since": s.since, "training": _training_state(uid)}
        s.status = "former"
        crew.save(s)
        crew.log_seat(uid, actor_id, f"{was} -> removed", reason)
        records.set_why(records.last_seat_log_id(uid), why)
        records.add("seat_remove", actor_id, uid, snap, f"Removed {was} ({records.WHY.get(why, why)})")
        grow = self.bot.get_cog("Growth")
        if grow:
            grow.stop_training(uid, "left")
        if s.rank == "supervisor":
            await self.rehome_crew(uid)
        await self.sync_roles(uid, s)
        await self.sync_access()
        for r in db.q("SELECT id, to_ids FROM raises WHERE status='open'"):   # their open raises move up
            if uid in crew.jload(r["to_ids"]):
                await self.pass_raise(r["id"], None, f"{was} left the seat")
        await self.hq_log(f"Seat removed: <@{uid}> ({was}) by <@{actor_id}> · {records.WHY.get(why, why)}"
                          + (f" · {reason}" if reason else ""))
        tail = " They can apply again after 180 days (a Head or Kian can lift that)." if why == "fired" else ""
        return f"<@{uid}> no longer holds a seat ({was}).{tail} Changed your mind? `/undo` works for 7 days."

    async def restore_seat(self, actor_id: int, uid: int, snap: dict) -> str:
        """Undo a removal: the same seat, number, manager and training back; the seat log says so."""
        cur = crew.get(uid)
        if cur and cur.status == "active":
            return "They already hold a seat again."
        seats = crew.all_seats()
        problem = crew.check_unique(snap["team"], snap["rank"], seats, uid)
        if problem:
            return problem
        s = crew.Seat(uid, snap["team"], snap["rank"], snap["staff_no"], snap.get("manager_id"), snap.get("tz_min", 0),
                      snap.get("since") or db.now())
        mgr = seats.get(s.manager_id) if s.manager_id else None
        if s.rank in crew.CREW_RANKS and not (mgr and mgr.status == "active"):
            s.manager_id = crew.pick_supervisor(s.team, s.tz_min, seats, int(conf().get("max_crew", 6)), exclude=uid)
        crew.save(s)
        db.run("UPDATE seat_log SET why='undone' WHERE user_id=? AND what LIKE '% -> removed' AND id=(SELECT MAX(id) "
               "FROM seat_log WHERE user_id=? AND what LIKE '% -> removed')", uid, uid)
        crew.log_seat(uid, actor_id, f"{crew.title(s.team, s.rank, teams())} -> restored (undo)", None)
        if snap.get("training") == "on":
            from .. import training
            if training.get(uid):
                db.run("UPDATE hq_training SET state='on', ended=NULL WHERE user_id=?", uid)
        await self.sync_roles(uid, s)
        await self.sync_access()
        await self.hq_log(f"Seat restored (undo): <@{uid}> by <@{actor_id}>")
        await self.dm(uid, embed=ui.card("Your seat is back", "That removal was undone. Everything is as it was.",
                                         tone="good"))
        return f"<@{uid}>'s seat is back."

    async def rehome_crew(self, sup_id: int) -> None:
        """A Supervisor left or moved: their crew goes to the next Supervisor with room, each gets a DM."""
        seats = crew.all_seats()
        for uid in crew.crew_of(sup_id, seats):
            s = seats[uid]
            s.manager_id = crew.pick_supervisor(s.team, s.tz_min, seats, int(conf().get("max_crew", 6)),
                                                exclude=sup_id)
            crew.save(s)
            seats[uid] = s
            boss = crew.manager(uid, seats, director(), founders())
            await self.dm(uid, embed=ui.card("Your manager changed", f"You now report to <@{boss}>." if boss
                                             else "You report to Kian for now.", tone="brand"))

    # ---- raises ----
    async def new_raise(self, user: discord.abc.User, kind: str, text: str, link: str | None) -> tuple[int, list[int]]:
        seats = crew.all_seats()
        level = crew.start_level(kind)
        targets = crew.raise_targets(kind, level, user.id, seats, director(), founders(), devs())
        if not targets and kind == "manager":   # nobody above the manager: it goes to the manager's level
            level = 0
            targets = crew.raise_targets(kind, 0, user.id, seats, director(), founders(), devs())
        rid = db.run("INSERT INTO raises(from_id, kind, level, to_ids, text, link, created, moved, history) "
                     "VALUES(?,?,?,?,?,?,?,?,?)", user.id, kind, level, json.dumps(targets), text, link,
                     _now(), _now(), json.dumps([{"at": _now(), "to": targets, "why": "raised"}]))
        if targets:
            await self.deliver(rid)
        else:
            await self.dm(director()[0] if director() else user.id,
                          embed=ui.card("Raise it: nobody above", f"<@{user.id}> raised something with no one above "
                                        f"them.\n\n{text[:1500]}", tone="wait"))
        return rid, targets

    def raise_card(self, r) -> discord.Embed:
        seats = crew.all_seats()
        kind = crew.KINDS.get(r["kind"], r["kind"])
        body = r["text"][:1800]
        if r["link"]:
            body += f"\n\n{r['link']}"
        hist = crew.jload(r["history"])
        trail = " → ".join(h.get("why", "") for h in hist[-3:])
        return ui.card(f"Raised to you · #{r['id']} · {kind}", body,
                       fields=[("From", who(r["from_id"], seats), False),
                               ("So far", trail or "raised", False),
                               ("What to do", "Press **Handle it** and write your answer. They get it by DM. "
                                "Not for you? **Pass up** (when it shows) sends it to the person above you. "
                                f"No answer in **{self.escalate_hours(r['kind'])}** hours: the bot sends it to the "
                                "next person above you by itself.", False)],
                       tone="bad" if r["kind"] == "sev1" else "wait" if r["kind"] == "urgent" else "brand")

    def next_up(self, r, seats) -> tuple[int, list[int]]:
        """The level above whoever holds the raise now, on today's chain (seats change while it waits).
        If the holders have left the chain, the nearest level that never had it."""
        if r["kind"] in ("dev", "sev1"):
            return r["level"] + 1, []
        c = crew.chain(r["from_id"], seats, director(), founders())
        cur = set(crew.jload(r["to_ids"]))
        held = [i for i, lv in enumerate(c) if cur & set(lv)]
        if held:
            i = max(held) + 1
            return i, (c[i] if i < len(c) else [])
        seen = {u for h in crew.jload(r["history"]) for u in h.get("to", [])}
        start = 1 if r["kind"] == "manager" else 0     # never back to the manager it's about
        for i, lv in enumerate(c):
            if i >= start and not seen & set(lv):
                return i, lv
        return len(c), []

    async def deliver(self, rid: int) -> None:
        r = db.one("SELECT * FROM raises WHERE id=?", rid)
        seats = crew.all_seats()
        can_pass = bool(self.next_up(r, seats)[1])
        msgs, missed = [], []
        for uid in crew.jload(r["to_ids"]):
            m = await self.dm(uid, embed=self.raise_card(r), view=raise_view(rid, can_pass))
            if m:
                msgs.append([m.channel.id, m.id])
            else:
                missed.append(uid)
        if not msgs and r["kind"] != "manager":   # DMs closed: the raiser's team leads channel (never for "about my manager")
            s = seats.get(r["from_id"])
            key = f"{s.team}_leads" if s and s.team else "management"
            ch = channel_by_key(self.hq(), key) if self.hq() else None
            if ch:
                m = await ch.send(" ".join(f"<@{u}>" for u in missed), embed=self.raise_card(r),
                                  view=raise_view(rid, can_pass),
                                  allowed_mentions=discord.AllowedMentions(users=True))
                msgs.append([m.channel.id, m.id])
        elif not msgs and director():
            m = await self.dm(director()[0], embed=self.raise_card(r), view=raise_view(rid, can_pass))
            if m:
                msgs.append([m.channel.id, m.id])
        old = crew.jload(r["msgs"])
        db.run("UPDATE raises SET msgs=? WHERE id=?", json.dumps(old + msgs), rid)

    async def close_cards(self, r, note: str) -> None:
        for ch_id, msg_id in crew.jload(r["msgs"]):
            try:
                ch = self.bot.get_channel(ch_id) or await self.bot.fetch_channel(ch_id)
                msg = await ch.fetch_message(msg_id)
                e = msg.embeds[0] if msg.embeds else ui.card(f"#{r['id']}")
                e.add_field(name="Done", value=note, inline=False)
                await msg.edit(embed=e, view=None)
            except (discord.HTTPException, AttributeError):
                pass

    async def handle_raise(self, rid: int, by: discord.abc.User, answer: str | None) -> str:
        if not db.changes("UPDATE raises SET status='answered', answer=?, answered_by=? WHERE id=? AND status='open'",
                          answer, by.id, rid):
            return "Someone already handled this one."
        r = db.one("SELECT * FROM raises WHERE id=?", rid)
        seats = crew.all_seats()
        crew.work(by.id, "raise_handled", f"raise:{rid}:handled")
        await self.close_cards(r, f"Handled by {who(by.id, seats)}")
        sent = await self.dm(r["from_id"], embed=ui.card(f"Answer to what you raised (#{rid})", answer or "-",
                                                         fields=[("From", who(by.id, seats), False)], tone="good"))
        return ("Sent to them by DM." if sent else
                "Saved. Their DMs are closed, so the bot could not send it. Please tell them your answer yourself.")

    async def pass_raise(self, rid: int, by: discord.abc.User | None, note: str | None) -> str:
        r = db.one("SELECT * FROM raises WHERE id=?", rid)
        if r is None or r["status"] != "open":
            return "This one is already handled."
        seats = crew.all_seats()
        level, targets = self.next_up(r, seats)
        if not targets:
            return "There's nobody above you for this one, so it stays with you."
        why = f"passed up by {seat_title(seats.get(by.id), by.id)}" if by else (note or "no answer in time")
        hist = crew.jload(r["history"]) + [{"at": _now(), "to": targets, "why": why, "note": note}]
        if not db.changes("UPDATE raises SET level=?, to_ids=?, moved=?, history=? WHERE id=? AND level=? AND status='open'",
                          level, json.dumps(targets), _now(), json.dumps(hist), rid, r["level"]):
            return "It already went to the next person."
        await self.close_cards(r, why.capitalize())
        db.run("UPDATE raises SET msgs='[]' WHERE id=?", rid)
        await self.deliver(rid)
        await self.dm(r["from_id"], embed=ui.card(f"What you raised went to the next person (#{rid})",
                                                  f"It's now with {', '.join(who(u, seats) for u in targets)}.",
                                                  tone="brand"))
        return "Passed up."

    # ---- loops ----
    @tasks.loop(minutes=15)
    @guarded
    async def loop(self):
        now = _now()
        for r in db.q("SELECT * FROM raises WHERE status='open'"):
            if now - r["moved"] > self.escalate_hours(r["kind"]) * 3600:
                await self.pass_raise(r["id"], None, f"no answer in {self.escalate_hours(r['kind'])} h")
        g = self.hq()
        if g is None or not g.chunked:   # never judge "left HQ" from a half-loaded member list
            return
        for s in crew.all_seats().values():   # left HQ without resigning: counts as leaving after 24 h
            if s.status != "active":
                continue
            if g.get_member(s.user_id):
                db.run("UPDATE crew SET gone_since=NULL WHERE user_id=? AND gone_since IS NOT NULL", s.user_id)
                continue
            row = db.one("SELECT gone_since FROM crew WHERE user_id=?", s.user_id)
            if not row["gone_since"]:
                db.run("UPDATE crew SET gone_since=? WHERE user_id=?", now, s.user_id)
            elif now - row["gone_since"] > 24 * 3600:
                await self.remove_seat(self.bot.user.id, s.user_id, "left Staff HQ (24 h)", auto=True, why="stepped")
        if switch("mirror_enforce"):
            await self.enforce_mirror()

    @loop.before_loop
    async def _wait(self):
        await self.bot.wait_until_ready()
        await self.sync_bosses()
        for uid, s in crew.all_seats().items():
            if s.status == "active":
                await self.sync_roles(uid, s)
        await self.sync_access()

    async def enforce_mirror(self) -> None:
        """Launch day on: a main team role without an HQ seat is removed (one place to hire and fire)."""
        g = self.main()
        if g is None:
            return
        seats = crew.all_seats()
        mr = conf().get("main_roles") or {}
        for team in ("qa", "support", "media"):
            r = role_by_key(g, mr.get(team, "")) if mr.get(team) else None
            for m in (r.members if r else []):
                s = seats.get(m.id)
                if not (s and s.status == "active" and s.team == team):
                    try:
                        await m.remove_roles(r, reason="no Staff HQ seat in this team")
                        await log_staff(g, f"Removed {r.name} from <@{m.id}>: no Staff HQ seat", kind="Moderation")
                    except discord.HTTPException:
                        pass

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member):
        g = self.hq()
        if g is None or member.guild.id != g.id or member.bot:
            return
        s = crew.get(member.id)
        if s and s.status == "active":   # a hire or a rejoin arriving with their invite: #start-here / roles now
            await self.sync_roles(member.id, s)
            await self.sync_access()
            return
        if not switch("lock_door") or is_boss(member.id) or member.id in devs():
            return
        await self.dm(member.id, embed=ui.card("Staff HQ is for hired staff", "You joined Staff HQ without a seat, "
                                               "so you were removed. Hiring rounds are posted in the main server.",
                                               tone="wait"))
        try:
            await member.kick(reason="joined Staff HQ without a seat")
        except discord.HTTPException:
            pass
        await self.hq_log(f"Removed <@{member.id}> from Staff HQ: joined without a seat")

    # ---- Your day DM ----
    def day_card(self, uid: int) -> discord.Embed | None:
        seats = crew.all_seats()
        open_ = [r for r in db.q("SELECT * FROM raises WHERE status='open'")]
        mine = [r for r in open_ if uid in crew.jload(r["to_ids"]) and r["kind"] != "dev"]
        dev = [r for r in open_ if r["kind"] == "dev"]
        fields = []
        if uid in director():
            if mine:
                oldest = max(_now() - r["created"] for r in mine) / 3600
                fields.append(("Waiting on you", f"**{len(mine)}** raised to you.\nThe oldest waits **{oldest:.0f}** hours.",
                               False))
            counts = []
            for k, n in teams().items():
                active = [s for s in seats.values() if s.status == "active" and s.team == k]
                head = "has a Head" if crew.heads_of(k, seats) else "**no Head yet**"
                counts.append(f"{n}: **{len(active)}** staff, {head}")
            ops = "Ops Manager: seat filled" if crew.ops_of(seats) else "Ops Manager: **nobody yet**"
            if seats:
                fields.append(("Company", "\n".join(counts) + f"\n{ops}", False))
            from .. import hiring
            hire = hiring.digest(_now())
            if hire:
                fields.append(("Hiring", hire, False))
            from .. import tower
            tower_line = tower.digest(_now())
            if tower_line:
                fields.append(("Control Tower", tower_line, False))
        elif mine:
            fields.append(("Waiting on you", f"{len(mine)} raised to you", False))
        if uid in devs():
            from .. import devboard
            line = devboard.digest(uid)
            if line or dev:
                fields.append(("Dev Desk", line or f"{len(dev)} open game-change item(s)", False))
        if not fields:
            return None
        return ui.card(f"Your day · {datetime.now(timezone.utc):%a %d %b}", None, fields=fields, tone="brand")

    @tasks.loop(minutes=5)
    @guarded
    async def day_loop(self):
        now = datetime.now(timezone.utc)
        today = now.strftime("%Y-%m-%d")
        for uid in dict.fromkeys(director() + devs()):
            p = db.one("SELECT * FROM day_prefs WHERE user_id=?", uid)
            if p and p["off"]:
                continue
            hh, mm = map(int, ((p and p["hhmm"]) or conf().get("day_dm_utc", "14:00")).split(":"))
            if (now.hour, now.minute) < (hh, mm) or (p and p["last_day"] == today):
                continue
            db.run("INSERT INTO day_prefs(user_id, last_day) VALUES(?,?) ON CONFLICT(user_id) DO UPDATE SET "
                   "last_day=excluded.last_day", uid, today)
            card = self.day_card(uid)
            if card:   # nothing waiting = no DM
                await self.dm(uid, embed=card)

    @day_loop.before_loop
    async def _wait_day(self):
        await self.bot.wait_until_ready()

    # ---- commands ----
    @seat.command(name="set", description="Hire into a seat, promote, move or change someone's rank")
    @app_commands.choices(team=TEAM_CHOICES, rank=RANK_CHOICES)
    async def seat_set(self, interaction: discord.Interaction, member: discord.Member,
                       team: app_commands.Choice[str], rank: app_commands.Choice[str], reason: str | None = None):
        t = None if team.value == "none" else team.value
        await interaction.response.defer(ephemeral=True)   # roles + DMs + logs take longer than Discord's 3 seconds
        msg = await self.set_seat(interaction.user, member, t, rank.value, reason)
        await interaction.followup.send(msg, ephemeral=True, allowed_mentions=discord.AllowedMentions.none())

    @seat.command(name="remove", description="Take someone's seat away (every staff role in both servers)")
    @app_commands.describe(why="Only Fired starts the 180-day wait to apply again")
    @app_commands.choices(why=[app_commands.Choice(name="Mistake or test (nothing kept against them)", value="mistake"),
                               app_commands.Choice(name="Stepped down / left", value="stepped"),
                               app_commands.Choice(name="Fired (180-day wait to apply)", value="fired")])
    async def seat_remove(self, interaction: discord.Interaction, member: discord.User,
                          why: app_commands.Choice[str], reason: str):
        await interaction.response.defer(ephemeral=True)
        msg = await self.remove_seat(interaction.user.id, member.id, reason, why=why.value)
        await interaction.followup.send(msg, ephemeral=True, allowed_mentions=discord.AllowedMentions.none())

    @seat.command(name="warn", description="Add a Note (private) or a Warning (they get a DM) to someone's staff file")
    @app_commands.choices(kind=[app_commands.Choice(name="Note (private, for the leads)", value="note"),
                                app_commands.Choice(name="Warning (they get a DM)", value="warning")])
    async def seat_warn(self, interaction: discord.Interaction, member: discord.User,
                        kind: app_commands.Choice[str], reason: str):
        me, uid = interaction.user.id, member.id
        seats = crew.all_seats()
        if not crew.can_discipline(me, uid, seats, is_boss(me), director(), founders()):
            return await interaction.response.send_message(
                "Only a Supervisor or higher who manages this person can give a Note or a Warning.", ephemeral=True)
        await interaction.response.defer(ephemeral=True)
        word = crew.WARN_KINDS[kind.value]
        crew.log_seat(uid, me, word, reason[:300])
        records.add("warn", me, uid, {"log_id": records.last_seat_log_id(uid)}, f"{word} for <@{uid}>")
        dm = ""
        if kind.value == "warning":
            ok = await self.dm(uid, embed=ui.card("A Warning from your lead", f"{reason[:1000]}\n\nIt is in your "
                                                  "staff file.\n" + hq_links(
                    "Questions? Talk to them. Or open My Desk in {#duty_board} and press **Raise it**."),
                                                  tone="wait"))
            dm = " They got a DM." if ok else " Their DMs are closed: tell them yourself."
        await self.hq_log(f"{word}: <@{uid}> by <@{me}> · {reason[:200]}")
        await interaction.followup.send(f"{word} saved in <@{uid}>'s staff file.{dm}", ephemeral=True,
                                        allowed_mentions=discord.AllowedMentions.none())

    @seat.command(name="info", description="Someone's seat: title, number, who they report to")
    async def seat_info(self, interaction: discord.Interaction, member: discord.User):
        seats = crew.all_seats()
        me, them = interaction.user.id, member.id
        allowed = me == them or is_boss(me) or any(me in lv for lv in crew.chain(them, seats, director(), founders()))
        if not allowed:
            return await interaction.response.send_message("Only they and the people above them can see this.",
                                                           ephemeral=True)
        s = seats.get(them)
        boss = crew.manager(them, seats, director(), founders())
        lines = [("Title", seat_title(s, them))]
        if s:
            lines += [("Staff number", crew.staff_no_text(s.staff_no)), ("Time zone", crew.tz_text(s.tz_min)),
                      ("Since", f"<t:{int(s.since)}:D>"), ("Status", s.status)]
        lines.append(("Reports to", f"<@{boss}>" if boss else "-"))
        hist = "\n".join(f"<t:{int(h['at'])}:d> {h['what']}" + (f" · {h['reason']}" if h["reason"] else "")
                         for h in crew.history(them, 5)) or "-"
        await interaction.response.send_message(embed=ui.card(f"{member.display_name}", ui.kv(*lines),
                                                              fields=[("Seat history", hist, False)]),
                                                ephemeral=True)

    @seat.command(name="timezone", description="Set your own time zone, like UTC+2 (used to match you with a manager)")
    async def seat_tz(self, interaction: discord.Interaction, utc_offset: str):
        mins = crew.parse_tz(utc_offset)
        s = crew.get(interaction.user.id)
        if mins is None:
            return await interaction.response.send_message("Write it like UTC+2, -5 or +5:30.", ephemeral=True)
        if s is None or s.status != "active":
            return await interaction.response.send_message("You don't hold a seat yet.", ephemeral=True)
        s.tz_min = mins
        crew.save(s)
        db.kv_set(f"tz_set:{interaction.user.id}", 1)   # training check 1
        await interaction.response.send_message(f"Saved: {crew.tz_text(mins)}.", ephemeral=True)

    @app_commands.command(name="org", description="Who manages who: every seat, filled or empty")
    async def org(self, interaction: discord.Interaction):
        seats = crew.all_seats()
        active = [s for s in seats.values() if s.status == "active"]
        out = [f"**Founders** {' '.join(f'<@{u}>' for u in founders()) or '-'}",
               f"**Director** {' '.join(f'<@{u}>' for u in director()) or 'vacant'}",
               f"**Operations Manager** {' '.join(f'<@{u}>' for u in crew.ops_of(seats)) or 'vacant'}"]
        for k, n in teams().items():
            out.append(f"\n### {n}")
            out.append(f"Head: {' '.join(f'<@{u}>' for u in crew.heads_of(k, seats)) or '*vacant*'}")
            sups = [s for s in active if s.team == k and s.rank == "supervisor"]
            for sup in sorted(sups, key=lambda s: s.staff_no):
                kids = sorted((seats[u] for u in crew.crew_of(sup.user_id, seats)), key=lambda s: -s.level)
                out.append(f"Supervisor <@{sup.user_id}> ({len(kids)}): " +
                           (", ".join(f"<@{c.user_id}> {crew.RANK_NAMES[c.rank]}" for c in kids) or "no crew yet"))
            loose = [s for s in active if s.team == k and s.rank in crew.CREW_RANKS
                     and not (s.manager_id and seats.get(s.manager_id) and seats[s.manager_id].status == "active")]
            if loose:
                out.append("Reporting to the Head: " + ", ".join(f"<@{c.user_id}> {crew.RANK_NAMES[c.rank]}"
                                                                 for c in loose))
            if not sups:
                out.append("Supervisors: *none yet*")
        me = crew.manager(interaction.user.id, seats, director(), founders())
        body = "\n".join(out)[:3900]
        await interaction.response.send_message(
            embed=ui.card("Who manages who", body, fields=[("You report to", f"<@{me}>" if me else "-", False)]),
            ephemeral=True)

    @app_commands.command(name="raise", description="Raise something to the person above you")
    async def raise_cmd(self, interaction: discord.Interaction):
        u = interaction.user.id
        s = crew.get(u)
        if not ((s and s.status == "active") or is_boss(u) or u in devs()):
            return await interaction.response.send_message("Raise it is for staff.", ephemeral=True)
        await interaction.response.send_message(RAISE_HELP, view=KindPicker(self), ephemeral=True)

    @day.command(name="time", description="When your Your day DM comes, in your own time")
    async def day_time(self, interaction: discord.Interaction, time_hhmm: str, utc_offset: str = "+2"):
        mins = crew.parse_tz(utc_offset)
        try:
            hh, mm = map(int, time_hhmm.split(":"))
            assert 0 <= hh < 24 and 0 <= mm < 60 and mins is not None
        except (ValueError, AssertionError):
            return await interaction.response.send_message("Write it like 16:00 and UTC+2.", ephemeral=True)
        utc = (hh * 60 + mm - mins) % 1440
        hhmm = f"{utc // 60:02d}:{utc % 60:02d}"
        db.run("INSERT INTO day_prefs(user_id, hhmm, off) VALUES(?,?,0) ON CONFLICT(user_id) DO UPDATE SET "
               "hhmm=excluded.hhmm, off=0", interaction.user.id, hhmm)
        await interaction.response.send_message(f"Saved: {time_hhmm} ({crew.tz_text(mins)}) = {hhmm} UTC.",
                                                ephemeral=True)

    @day.command(name="off", description="Stop the Your day DM (turn it back on with /day time)")
    async def day_off(self, interaction: discord.Interaction):
        db.run("INSERT INTO day_prefs(user_id, off) VALUES(?,1) ON CONFLICT(user_id) DO UPDATE SET off=1",
               interaction.user.id)
        await interaction.response.send_message("Your day DM is off.", ephemeral=True)

    @day.command(name="now", description="Show your Your day card now")
    async def day_now(self, interaction: discord.Interaction):
        card = self.day_card(interaction.user.id)
        await interaction.response.send_message(embed=card or ui.card("Your day", "Nothing waiting on you."),
                                                ephemeral=True)


async def setup(bot):
    gid = conf().get("guild_id")
    if not gid:
        log.warning("hq: no hq.guild_id in config, Staff HQ is off")
        return
    await bot.add_cog(HQ(bot), guilds=[discord.Object(int(gid))])
