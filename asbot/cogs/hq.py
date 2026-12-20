"""Staff HQ: who has which seat, the roles that come with it, and who sees which channel.

People get a seat by the normal road: a form, the training, the test. Each step has two names (asbot/signoff.py).
Kian and Dalz can also do it by hand with /seat. The rules: asbot/crew.py. A seat is active, paused or former.
Commands exist only in Staff HQ (the cog is added with guilds=[hq])."""
from __future__ import annotations

import io
import logging
from datetime import datetime, timezone

import discord
from discord import app_commands
from discord.ext import commands, tasks

from .. import cards, crew, db, missions, records, retest, signoff, ui
from ..core import cfg, guarded, log_staff, role as role_by_key, channel as channel_by_key, switch

log = logging.getLogger(__name__)
NONE = discord.AllowedMentions.none()

RANK_ROLE = {"trainee": "trainee", "junior": "junior", "senior": "senior", "supervisor": "senior", "head": "head"}
OLD_ACCESS = ("qa_leads", "support_leads", "media_leads")     # channels that moved to the archive
HQ_MANAGED = {"trainee", "junior", "senior", "supervisor", "head", "qa", "support", "media", "management"}
ACCESS_BITS = discord.PermissionOverwrite(view_channel=True, send_messages=True, send_messages_in_threads=True,
                                          read_message_history=True)
READ_BITS = discord.PermissionOverwrite(view_channel=True, send_messages=False, send_messages_in_threads=False,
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
    """The short names of the departments."""
    return conf().get("teams") or dict(crew.SHORT)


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


def can_work(uid: int) -> bool:
    """Does My Desk open for this person? Everyone with a running seat, Kian, the Founders and the developers."""
    s = crew.get(uid)
    return bool(s and s.status == "active") or is_boss(uid) or uid in devs()


def leads(team: str | None = None) -> str:
    """The channel where the Heads talk (every department shares one)."""
    return "management"


def only_tried(s: crew.Seat | None, uid: int | None) -> bool:
    """Kian or Dalz on the old test seat above the Heads. The rank is gone, so they are just themselves (Launch ends the seat)."""
    return bool(s and s.rank == "ops" and uid is not None and is_boss(uid))


def seat_title(s: crew.Seat | None, uid: int | None = None) -> str:
    if s and s.status == "active" and not only_tried(s, uid):
        return crew.title(s.team, s.rank, teams())
    if uid in director():
        return "Director"
    if uid in founders():
        return "Founder"
    if uid in devs():
        return "Developer"
    return "Paused" if s and s.status == "paused" else "Former Staff" if s else "Not on staff"


def who(uid: int, seats: dict[int, crew.Seat]) -> str:
    return f"<@{uid}>, {seat_title(seats.get(uid), uid)}"


class RaiseButton(discord.ui.DynamicItem[discord.ui.Button], template=r"asbot:raise:(?P<act>handle|pass):(?P<rid>\d+)"):
    """On cards from before **Ask for help**. The question moved there, so the button still works."""

    def __init__(self, act: str, rid: int):
        super().__init__(discord.ui.Button(label="Answer", style=discord.ButtonStyle.primary, custom_id=f"asbot:raise:{act}:{rid}"))
        self.act, self.rid = act, rid

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["act"], int(match["rid"]))

    async def callback(self, interaction: discord.Interaction):
        from .. import asks
        cog = interaction.client.get_cog("Asks")
        r = asks.by_old(self.rid)
        if cog is None or r is None:
            return await cards.show(interaction, cards.note("That one is finished already."))
        await cog.press(interaction, "have" if r["kind"] == "sos" else "answer", r["id"])


TEAM_CHOICES = [app_commands.Choice(name=n, value=k) for k, n in crew.NAMES.items()]
RANK_CHOICES = [app_commands.Choice(name=crew.RANK_NAMES[r], value=r) for r in crew.NOW_RANKS]


class HQ(commands.Cog):
    seat = app_commands.Group(name="seat", description="Staff seats by hand (Kian and Dalz)")
    day = app_commands.Group(name="day", description="The daily DM with what waits for you")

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

    async def hq_log(self, text: str) -> None:
        g = self.hq()
        ch = channel_by_key(g, "ops_log") if g else None
        if ch is None:
            log.info("hq log (no staff-actions yet): %s", text)
            return
        try:
            title, body = ui.log_parts(text)      # what happened on top, one fact per line under it
            e = ui.card(title, body, footer=None)
            e.timestamp = discord.utils.utcnow()
            await ch.send(embed=e, allowed_mentions=NONE)
        except discord.HTTPException as e:
            log.warning("hq log: %s", e)

    async def dm(self, uid: int, **kw) -> discord.Message | None:
        try:
            user = self.bot.get_user(uid) or await self.bot.fetch_user(uid)
            return await user.send(**kw)
        except discord.HTTPException:
            return None

    # ---- roles + channels ----
    async def sync_roles(self, uid: int, s: crew.Seat | None) -> None:
        """Staff HQ: the department role + the rank role (+ Management for a Head). Main server: the department role
        + Management. Only the roles this feature owns are touched. Paused = no roles at all."""
        seated = s is not None and s.status == "active"
        active = seated and crew.agreed(uid)          # roles only after the Staff Agreement
        await self.sync_start(uid, (seated and not active) or (s is not None and s.status == "paused"))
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
        if active:
            owned.add("alumni")                       # somebody who came back is not Former Staff any more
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
        """Someone new sees only #start-here until they press I agree. Someone who is paused sees only that too."""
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
                        view_channel=True, read_message_history=True, send_messages=False), reason="only #start-here for now")
                    mine.add(uid)
            elif not waiting and uid in mine:
                await ch.set_permissions(g.get_member(uid) or discord.Object(uid), overwrite=None, reason="everything is open")
                mine.discard(uid)
        except discord.HTTPException as e:
            log.warning("hq start access %s: %s", uid, e)
        db.kv_set("hq_start_wait", sorted(mine))

    async def sync_access(self) -> None:
        """Channels for one department AND one rank (appeals): a member overwrite per person who qualifies.
        Only overwrites the bot made itself are ever removed. A rule that is gone = its people are taken out."""
        g = self.hq()
        if g is None:
            return
        seats = crew.all_seats()
        rules = dict(conf().get("access") or {})
        for key in OLD_ACCESS:
            if db.kv_get(f"hq_access:{key}"):
                rules.setdefault(key, None)
        for key, rule in rules.items():
            ch = channel_by_key(g, key)
            if ch is None:
                continue
            need = crew.LEVEL[(rule or {}).get("min_rank", "senior")]
            want = {s.user_id for s in seats.values() if rule and s.status == "active" and crew.agreed(s.user_id) and (
                s.level >= need and s.team == rule.get("team") or s.rank in ("head", "ops"))}
            mine = set(db.kv_get(f"hq_access:{key}", []))
            for uid in want - mine:
                m = g.get_member(uid)
                if m:
                    try:
                        await ch.set_permissions(m, overwrite=READ_BITS if rule.get("only_read") else ACCESS_BITS,
                                                 reason="Staff HQ seat")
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
        people = self.bot.get_cog("People")
        if people is not None:                              # a tester came or left: Kian or Dalz open the test game's door
            people.ask_access()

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
    async def news(self, uid: int, title: str, hired: bool) -> None:
        """One happy card in #staff-news with their staff card. Nobody is pinged, and a picture never blocks it."""
        g = self.hq()
        ch = channel_by_key(g, "crew_notices") if g else None
        if ch is None:
            return
        files, art = [], None
        desk = self.bot.get_cog("Desk")
        try:
            png = await desk.id_png(uid, "WELCOME TO THE TEAM" if hired else "ONE STEP UP")
            files = [discord.File(io.BytesIO(png), "staff-card.png")]
            art = discord.ui.MediaGallery(discord.MediaGalleryItem("attachment://staff-card.png"))
        except Exception as e:  # noqa: BLE001
            log.info("staff card for the news: %s", e)
        line = f"**Welcome, <@{uid}>.**\nNew in the team: {title}. Say hi." if hired else \
            f"**Well done, <@{uid}>.**\nFrom today: {title}."
        try:
            await ch.send(view=cards.CardView(cards.container(cards.text(line), art)), files=files, allowed_mentions=NONE)
        except discord.HTTPException as e:
            log.warning("staff news: %s", e)

    async def set_seat(self, actor: discord.abc.User, member: discord.abc.User, team: str | None, rank: str,
                       reason: str | None) -> str:
        """Put somebody in a seat. Who may ask for that is checked by whoever calls this (the sign list, /seat)."""
        seats = crew.all_seats()
        before = seats.get(member.id)
        if rank not in crew.LEVEL or (rank != "ops") != bool(team):
            return "Pick a department and a rank."
        if getattr(member, "bot", False):
            return "Bots can't have a seat."
        problem = crew.check_unique(team, rank, seats, member.id) or crew.roblox_clash(member.id, seats)
        if problem:
            return problem
        had = bool(before and before.status == "active")
        if had:                                             # can be undone for 7 days
            records.add("seat_change", actor.id, member.id, {"team": before.team, "rank": before.rank},
                        f"{crew.title(before.team, before.rank, teams())} -> {crew.title(team, rank, teams())}")
        s = crew.Seat(member.id, team, rank, before.staff_no if before else 0, None,
                      before.tz_min if before else 0, before.since if had else 0)
        crew.save(s)
        was = crew.title(before.team, before.rank, teams()) if had else "none"
        now = crew.title(team, rank, teams())
        crew.log_seat(member.id, actor.id, f"{was} -> {now}", reason)
        if not had or before.rank != rank:
            from .. import growth
            growth.set_rank_since(member.id)
        await self.sync_roles(member.id, s)
        await self.sync_access()
        moved = had and before.team != team
        lift = not had or crew.LEVEL[rank] > before.level
        if not had and not db.kv_get(f"hq_invite:{member.id}"):     # not in Staff HQ yet: their setup ends with the link
            hiring = self.bot.get_cog("Hiring")
            url = await hiring.invite(member.id) if hiring else ""
            if url:
                db.kv_set(f"hq_invite:{member.id}", url)
        mcog = self.bot.get_cog("Mentor")
        if mcog and (lift or moved):                        # one short card says what is new, then My Desk takes over
            from .. import mentor
            mentor.begin(member.id, "promo" if had else "hire", rank, team)
            db.kv_set(f"mentor_kind:{member.id}", "up" if lift and (had or not before) else "back" if lift else "move")
        grow = self.bot.get_cog("Growth")
        if grow:
            if rank == "trainee" and not (had and before.rank == "trainee" and not moved):
                await grow.start_training(member.id, team)
            elif rank != "trainee" and before and before.rank == "trainee":
                grow.stop_training(member.id, "skipped")
        if lift:
            await self.news(member.id, now, hired=not had)
        crew.work(actor.id, "seat", f"seat:{member.id}:{db.now()}")
        got_it = await mcog.send(member.id) if mcog and (lift or moved) else True
        await self.hq_log(f"Seat changed: <@{member.id}> · From {was} to **{now}** by <@{actor.id}>"
                          + (f" · {reason}" if reason else ""))
        said = f"<@{member.id}> is now **{now}**."
        if got_it:
            return said + ("" if crew.agreed(member.id) else " The bot sent them a DM. Their channels open when they press **I agree**.")
        link = db.kv_get(f"hq_invite:{member.id}")
        return said + "\nTheir DMs are closed, so " + (f"send them this link yourself: {link}\nThere they press **Start**." if link else
                                                       f"tell them: press **Start** in {hq_links('{#start_here}')}.")

    async def free_work(self, uid: int) -> None:
        """Whatever this person was holding goes back to the others."""
        for r in missions.held(uid):
            missions.give_back(r["id"], uid)
        retest.let_go(uid)
        try:
            rows = db.q("SELECT id FROM tickets WHERE claimed_by=? AND status!='closed'", uid)
        except Exception:  # noqa: BLE001  (no tickets table: a test database)
            rows = []
        tickets = self.bot.get_cog("Tickets")
        for r in rows:
            db.run("UPDATE tickets SET claimed_by=NULL WHERE id=?", r["id"])
            if tickets is not None:
                await tickets.refresh(r["id"])

    async def stop_working(self, uid: int) -> None:
        """They can't work right now (paused, or they left): free what they held, and they are not here any more."""
        await self.free_work(uid)
        desk = self.bot.get_cog("Desk")
        if desk is not None and crew.open_shift(uid):
            await desk.sign_off(uid)

    async def pause(self, uid: int, by: int, why: str) -> str | None:
        """Close every staff channel for somebody at once. Kian or Dalz decides after (signoff kind "paused")."""
        s = crew.get(uid)
        if s is None or s.status != "active":
            return "They have no running seat."
        s.status = "paused"
        crew.save(s)
        crew.log_seat(uid, by, "Paused", why)
        await self.stop_working(uid)
        await self.sync_roles(uid, s)
        await self.sync_access()
        await self.hq_log(f"Paused: <@{uid}> by <@{by}> · {why}")
        return None

    async def unpause(self, uid: int, by: int) -> str | None:
        s = crew.get(uid)
        if s is None or s.status != "paused":
            return "They aren't paused."
        s.status = "active"
        crew.save(s)
        crew.log_seat(uid, by, "Back from a pause", None)
        await self.sync_roles(uid, s)
        await self.sync_access()
        await self.hq_log(f"Back from a pause: <@{uid}> by <@{by}>")
        return None

    async def remove_seat(self, actor_id: int, uid: int, reason: str | None, auto: bool = False,
                          why: str = "stepped") -> str:
        """End a seat. why: fired = 180 days before they can apply again, the others = no wait. Undo works for 7 days.
        auto = somebody else decided it already (two names, they left by themselves)."""
        s = crew.get(uid)
        if s is None or s.status not in ("active", "paused"):
            return "They have no seat."
        if not auto:
            no = crew.can_remove(actor_id, is_boss(actor_id), s, why)
            if no:
                return no
        was = crew.title(s.team, s.rank, teams())
        snap = {"team": s.team, "rank": s.rank, "staff_no": s.staff_no, "tz_min": s.tz_min, "since": s.since,
                "training": _training_state(uid)}
        s.status = "former"
        crew.save(s)
        crew.log_seat(uid, actor_id, f"{was} -> removed", reason)
        records.set_why(records.last_seat_log_id(uid), why)
        records.add("seat_remove", actor_id, uid, snap, f"Removed {was} ({records.WHY.get(why, why)})")
        grow = self.bot.get_cog("Growth")
        if grow:
            grow.stop_training(uid, "left")
        signoff.drop_person(uid)
        await self.stop_working(uid)
        await self.sync_roles(uid, s)
        await self.sync_access()
        await self.hq_log(f"Seat removed: <@{uid}> ({was}) by <@{actor_id}> · {records.WHY.get(why, why)}"
                          + (f" · {reason}" if reason else ""))
        tail = " They can apply again after 180 days." if why == "fired" else ""
        return f"<@{uid}> has no seat any more ({was}).{tail} Was that wrong? `/undo` works for 7 days."

    async def restore_seat(self, actor_id: int, uid: int, snap: dict) -> str:
        """Undo a removal: the same seat, number and training back. The seat log says so."""
        cur = crew.get(uid)
        if cur and cur.status == "active":
            return "They have a seat again already."
        seats = crew.all_seats()
        problem = crew.check_unique(snap["team"], snap["rank"], seats, uid)
        if problem:
            return problem
        s = crew.Seat(uid, snap["team"], snap["rank"], snap["staff_no"], None, snap.get("tz_min", 0),
                      snap.get("since") or db.now())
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
        await self.dm(uid, view=cards.note("Your seat is back", "That was a mistake. Everything is as it was."))
        return f"<@{uid}>'s seat is back."

    # ---- loops ----
    @tasks.loop(minutes=15)
    @guarded
    async def loop(self):
        now = db.now()
        g = self.hq()
        if g is None or not g.chunked:   # never judge "left HQ" from a half-loaded member list
            return
        for s in crew.all_seats().values():   # left HQ without a word: counts as leaving after 24 h
            if s.status not in ("active", "paused"):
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
            if s.status in ("active", "paused"):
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
        if s and s.status in ("active", "paused"):   # someone new, or back, arriving with their invite
            db.kv_set(f"hq_invite:{member.id}", None)
            await self.sync_roles(member.id, s)
            await self.sync_access()
            return
        if not switch("lock_door") or is_boss(member.id) or member.id in devs():
            return
        await self.dm(member.id, view=cards.note("This server is for staff", "You have no seat, so the bot let you out again. "
                                                 f"Want to join? Look at {main_link('now_hiring', 'now-hiring')} in the main server."))
        try:
            await member.kick(reason="joined Staff HQ without a seat")
        except discord.HTTPException:
            pass
        await self.hq_log(f"Removed <@{member.id}> from Staff HQ: joined without a seat")

    # ---- the daily DM (Kian and Dalz) ----
    def day_view(self, uid: int) -> cards.CardView | None:
        """What waits, in at most 5 lines, and one button. None = nothing waits, so no DM."""
        from .. import guide
        from .desk import GoButton
        todo = [x for x in guide.steps(uid) if x.act not in ("task", "setup", "back")][:5]
        if not todo:
            return None
        return cards.note("Your day", "\n".join(f"- {x.title}" for x in todo), GoButton("desk", label="Start"))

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
            view = self.day_view(uid)
            if view:
                await self.dm(uid, view=view)

    @day_loop.before_loop
    async def _wait_day(self):
        await self.bot.wait_until_ready()

    # ---- commands ----
    @seat.command(name="set", description="Give someone a seat or another rank by hand")
    @app_commands.describe(team="The department")
    @app_commands.choices(team=TEAM_CHOICES, rank=RANK_CHOICES)
    async def seat_set(self, interaction: discord.Interaction, member: discord.Member,
                       team: app_commands.Choice[str], rank: app_commands.Choice[str], reason: str | None = None):
        me = interaction.user.id
        no = crew.can_seat(me, is_boss(me), team.value, rank.value)
        if no:
            return await interaction.response.send_message(no, ephemeral=True)
        await interaction.response.defer(ephemeral=True)   # roles + DMs + logs take longer than Discord's 3 seconds
        people = self.bot.get_cog("People")
        if rank.value == "head" and people is not None:      # a Head has two names: one picks, the other signs
            msg = people.ask_head(me, member.id, team.value, reason or "")
        else:
            msg = await self.set_seat(interaction.user, member, team.value, rank.value, reason)
        await interaction.followup.send(msg, ephemeral=True, allowed_mentions=NONE)

    @seat.command(name="remove", description="End a seat by hand (a mistake, or they left)")
    @app_commands.choices(why=[app_commands.Choice(name="A mistake or a test", value="mistake"),
                               app_commands.Choice(name="They left", value="stepped")])
    async def seat_remove(self, interaction: discord.Interaction, member: discord.User,
                          why: app_commands.Choice[str], reason: str):
        await interaction.response.defer(ephemeral=True)
        msg = await self.remove_seat(interaction.user.id, member.id, reason, why=why.value)
        await interaction.followup.send(msg, ephemeral=True, allowed_mentions=NONE)

    @seat.command(name="info", description="Somebody's seat and what happened with it")
    async def seat_info(self, interaction: discord.Interaction, member: discord.User):
        seats = crew.all_seats()
        me, them = interaction.user.id, member.id
        if not (me == them or is_boss(me) or any(me in lv for lv in crew.chain(them, seats, director(), founders()))):
            return await interaction.response.send_message("Only they, their Head, Kian and Dalz can see this.", ephemeral=True)
        s = seats.get(them)
        lines = [f"**{seat_title(s, them)}**"]
        if s:
            lines += [f"Number {crew.staff_no_text(s.staff_no)}", f"On staff since <t:{int(s.since)}:D>",
                      f"Their clock: {crew.tz_text(s.tz_min)}"]
        hist = "\n".join(f"<t:{int(h['at'])}:d> {h['what']}" for h in crew.history(them, 5))
        await cards.show(interaction, cards.note(member.display_name, "\n".join(lines) + (f"\n\n{hist}" if hist else "")))

    @app_commands.command(name="org", description="Who is who: every department and its people")
    async def org(self, interaction: discord.Interaction):
        await cards.show(interaction, self.org_view())

    @staticmethod
    def org_view() -> cards.CardView:
        seats = [s for s in crew.all_seats().values() if s.status == "active"]
        parts = [cards.title("Who is who", "Kian and Dalz decide. Each department has one Head."),
                 cards.text("Director: " + (" ".join(f"<@{u}>" for u in director()) or "nobody yet")
                            + "\nFounders: " + (" ".join(f"<@{u}>" for u in founders()) or "nobody yet"))]
        for k, name in crew.NAMES.items():
            mine = sorted((s for s in seats if s.team == k), key=lambda s: s.staff_no)
            lines = []
            for word, ranks in (("Head", ("head",)), ("Seniors", ("senior", "supervisor")), ("Staff", ("junior",)),
                                ("Trainees", ("trainee",))):
                ids = [f"<@{s.user_id}>" for s in mine if s.rank in ranks]
                if ids or word == "Head":
                    lines.append(f"{word}: " + (" ".join(ids) or "nobody yet"))
            parts += [cards.divider(), cards.text(f"**{name}**\n" + "\n".join(lines))]
        return cards.CardView(cards.container(*parts), timeout=900)

    @day.command(name="time", description="When your daily DM comes, in your own time")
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
        await interaction.response.send_message(f"Saved: every day at {time_hhmm} ({crew.tz_text(mins)}).", ephemeral=True)

    @day.command(name="off", description="Stop the daily DM (turn it on again with /day time)")
    async def day_off(self, interaction: discord.Interaction):
        db.run("INSERT INTO day_prefs(user_id, off) VALUES(?,1) ON CONFLICT(user_id) DO UPDATE SET off=1",
               interaction.user.id)
        await interaction.response.send_message("The daily DM is off.", ephemeral=True)

    @day.command(name="now", description="Show it now")
    async def day_now(self, interaction: discord.Interaction):
        await cards.show(interaction, self.day_view(interaction.user.id) or cards.note("Your day", "Nothing waits for you."))


async def setup(bot):
    gid = conf().get("guild_id")
    if not gid:
        log.warning("hq: no hq.guild_id in config, Staff HQ is off")
        return
    await bot.add_cog(HQ(bot), guilds=[discord.Object(int(gid))])
