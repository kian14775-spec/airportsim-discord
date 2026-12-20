"""Guard: raids, server nukes and /lockdown, without staff lifting a finger. (Messages: cogs/automod.py.)
Settings: `guard:` in config/bot.yaml.

Raids       a join wave (or many brand-new accounts) pauses invites and DMs (Discord's own
            pause, it lifts by itself), pings staff, and offers End lockdown / Kick the
            unverified accounts from the wave. /lockdown does the same by hand.
Nukes       someone deleting channels/roles/webhooks or banning in bulk (a hacked staff
            account or a bad bot) loses their dangerous roles at once; bots are kicked.
Setup       on start: Discord's own raid/DM-spam alerts go to #alerts, and missing
            permissions or roles above the bot's (it can't protect against those) are reported.
Status      a pinned card in #alerts: all clear, or what's going on. Edited only when it changes.
"""
from __future__ import annotations

import datetime as dt
import time
from collections import defaultdict, deque

import discord
from discord import app_commands
from discord.ext import commands, tasks

from .. import cards, crew, db, tower as tw, ui
from ..core import (ALERT_HOURS, cfg, guarded, is_staff, known_guild, log, log_card, log_channel,
                    log_staff, main_guild_id, role, role_named, switch)

A = discord.AuditLogAction
DANGER = ("administrator", "manage_guild", "manage_roles", "manage_channels", "manage_webhooks",
          "ban_members", "kick_members", "mention_everyone")
NEEDED = ("view_audit_log", "manage_guild", "manage_roles", "manage_messages", "moderate_members",
          "kick_members", "ban_members", "manage_webhooks")
DESTROY = {A.channel_delete, A.role_delete, A.webhook_create, A.emoji_delete, A.sticker_delete}
REMOVE = {A.ban, A.kick, A.member_prune}


def gs() -> dict:
    g = cfg().get("guard") or {}
    return {
        "alert_roles": g.get("alert_roles", ["Admin", "Server Moderator"]),
        "protect_pings": g.get("protect_pings", []),
        "raid": {"joins": 10, "seconds": 60, "new_joins": 6, "new_days": 7, "new_seconds": 300,
                 "lockdown_minutes": 30, **(g.get("raid") or {})},
        "nuke": {"deletes": 3, "removals": 5, "seconds": 60, **(g.get("nuke") or {})},
    }


def exempt(m: discord.abc.User) -> bool:
    return not isinstance(m, discord.Member) or m.bot or is_staff(m) or m.guild_permissions.manage_messages


def alert_ping(guild: discord.Guild) -> tuple[str, discord.AllowedMentions]:
    roles = [r for r in (role_named(guild, n) for n in gs()["alert_roles"]) if r]
    return " ".join(r.mention for r in roles), discord.AllowedMentions(roles=roles)


def status_parts(lockdown: dict | None, alerts: list, setup: list, now: float) -> tuple[str, str, int]:
    """(headline, body, accent) for the live status card in #alerts."""
    recent = [a for a in alerts if now - a[0] < ALERT_HOURS * 3600]
    lines = [f"<t:{int(t)}:R> {title}" for t, title in recent[-5:][::-1]]
    if lockdown:
        head, accent = "Lockdown on", ui.BAD
        lines.insert(0, f"Lifts <t:{int(lockdown['until'])}:R> · {lockdown.get('reason', '')}")
    elif recent:
        head, accent = f"{len(recent)} alert{'' if len(recent) == 1 else 's'} in the last {ALERT_HOURS} h", ui.WAIT
    else:
        head, accent = "All clear", ui.SLATE
        lines.append(f"No alerts in the last {ALERT_HOURS} h.")
    if setup:
        lines += ["", "**Setup to fix**"] + [f"• {p}" for p in setup]
    return head, "\n".join(lines), accent


# ---------- buttons on security cards (work after restarts) ----------
class MemberAction(discord.ui.DynamicItem[discord.ui.Button], template=r"asbot:guard:(?P<act>untime|ban):(?P<uid>\d+)"):
    def __init__(self, act: str, uid: int):
        label, style = ("Remove timeout", discord.ButtonStyle.secondary) if act == "untime" else \
            ("Ban", discord.ButtonStyle.danger)
        super().__init__(discord.ui.Button(label=label, style=style, custom_id=f"asbot:guard:{act}:{uid}"))
        self.act, self.uid = act, uid

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["act"], int(match["uid"]))

    async def callback(self, interaction: discord.Interaction):
        perms = interaction.user.guild_permissions
        if not (perms.ban_members if self.act == "ban" else perms.moderate_members):
            return await interaction.response.send_message("You can't do that.", ephemeral=True)
        g = interaction.guild
        await interaction.response.defer(ephemeral=True)
        try:
            if self.act == "ban":
                await g.ban(discord.Object(self.uid), delete_message_seconds=86400,
                            reason=f"Security card: banned by {interaction.user}")
                done = "Banned"
            else:
                m = g.get_member(self.uid) or await g.fetch_member(self.uid)
                await m.timeout(None, reason=f"Security card: timeout removed by {interaction.user}")
                done = "Timeout removed"
        except discord.HTTPException as e:
            return await interaction.followup.send(f"Couldn't: {e.text or e}", ephemeral=True)
        await interaction.followup.send(f"{done}.", ephemeral=True)
        await log_staff(g, "", kind="Moderation", embed=log_card(
            done, f"<@{self.uid}> from a security card", tone="bad" if self.act == "ban" else "good", by=interaction.user))


class LockdownAction(discord.ui.DynamicItem[discord.ui.Button], template=r"asbot:guard:(?P<act>end|kickraid)"):
    def __init__(self, act: str, count: int = 0):
        label = "End lockdown" if act == "end" else f"Kick unverified joins ({count})" if count else "Kick unverified joins"
        style = discord.ButtonStyle.success if act == "end" else discord.ButtonStyle.danger
        super().__init__(discord.ui.Button(label=label, style=style, custom_id=f"asbot:guard:{act}"))
        self.act = act

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["act"])

    async def callback(self, interaction: discord.Interaction):
        if not interaction.user.guild_permissions.kick_members:
            return await interaction.response.send_message("You can't do that.", ephemeral=True)
        cog: Guard = interaction.client.get_cog("Guard")
        await interaction.response.defer(ephemeral=True)
        if self.act == "end":
            await cog.end_lockdown(interaction.guild, by=interaction.user)
            return await interaction.followup.send("Lockdown ended.", ephemeral=True)
        n = await cog.kick_raid(interaction.guild, by=interaction.user)
        await interaction.followup.send(f"Kicked {n} unverified account(s) from the join wave.", ephemeral=True)


class Guard(commands.Cog):
    lockdown = app_commands.Group(name="lockdown", description="Pause joins and DMs during a raid (staff)",
                                  default_permissions=discord.Permissions(kick_members=True))

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.joins: deque = deque()                               # (time, member id, new account)
        self.actions: dict[int, deque] = defaultdict(deque)       # actor -> (time, destroy|remove)
        self.contained: dict[int, float] = {}
        self.checked = False
        self.tick.start()

    def cog_unload(self):
        self.tick.cancel()

    # ---------- setup check ----------
    @commands.Cog.listener()
    async def on_ready(self):
        if self.checked:
            return
        self.checked = True
        g = self.bot.get_guild(self.bot.guild_id)
        sec = log_channel(g, "Security") if g else None
        if not sec:
            return
        if sec.guild.id == g.id and g._safety_alerts_channel_id != sec.id:   # (after launch #alerts is in HQ)
            try:   # Discord's own raid / DM-spam alerts land next to ours
                await g.edit(safety_alerts_channel=sec, reason="Security alerts -> #alerts")
            except discord.HTTPException as e:
                log.warning("safety alerts channel: %s", e)
        me = g.me
        problems = [f"Missing permission: {p.replace('_', ' ')}" for p in NEEDED if not getattr(me.guild_permissions, p)]
        above = [r for r in g.roles if r >= me.top_role and not r.managed and not r.is_default()
                 and any(getattr(r.permissions, p) for p in DANGER)]
        if above:
            problems.append(f"{' '.join(r.mention for r in above)} {'is' if len(above) == 1 else 'are'} above my role: "
                            "if one of those accounts gets hacked I can't stop it. Drag my role above them.")
        if db.kv_get("guard:setup") != problems:
            db.kv_set("guard:setup", problems)
            if problems:
                await sec.send(embed=log_card("Security setup check", "\n".join(f"• {p}" for p in problems), tone="wait"))

    async def update_status(self, g: discord.Guild):
        """Edits only when the words change, so a quiet day makes no requests."""
        sec = log_channel(g, "Security")
        if not sec or sec.guild.id != g.id:   # after launch: the card in #safety-desk replaces this one
            return
        now = time.time()
        recent = [a for a in db.kv_get("alerts:recent", []) if now - a[0] < ALERT_HOURS * 3600]
        head, body, accent = status_parts(db.kv_get("guard:lockdown"), recent, db.kv_get("guard:setup") or [], now)
        row, shown = db.panel("alerts_status"), f"{sec.id}|{head}|{body}"
        if row and row["channel_id"] == sec.id and db.kv_get("alerts:shown") == shown:
            return
        msg = await cards.post_card("alerts_status", sec, cards.CardView(cards.container(cards.title(head, body), accent=accent)))
        db.kv_set("alerts:shown", shown)
        await cards.pin_quietly(msg)

    # ---------- raids ----------
    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member):
        if member.bot or not known_guild(member.guild):
            return
        s = crew.get(member.id)
        if member.guild.id != main_guild_id() and s is not None and s.status in ("active", "paused"):
            return                          # our own people with their own link to Staff HQ: ten at once is launch day, not a raid
        r, now, g = gs()["raid"], time.time(), member.guild
        new = (discord.utils.utcnow() - member.created_at).days < r["new_days"]
        self.joins.append((now, member.id, new))
        while self.joins and now - self.joins[0][0] > max(r["seconds"], r["new_seconds"]):
            self.joins.popleft()
        state = db.kv_get("guard:lockdown")
        if state:
            state["joined"] = list(dict.fromkeys(state.get("joined", []) + [member.id]))
            return db.kv_set("guard:lockdown", state)
        recent = [j for j in self.joins if now - j[0] <= r["seconds"]]
        fresh = [j for j in self.joins if j[2] and now - j[0] <= r["new_seconds"]]
        if len(recent) >= r["joins"] or len(fresh) >= r["new_joins"]:
            await self.start_lockdown(g, r["lockdown_minutes"],
                                      f"Join wave: **{len(recent)}** joins in {r['seconds']} s, **{len(fresh)}** accounts "
                                      f"under {r['new_days']} days old in {r['new_seconds'] // 60} min",
                                      joined=[j[1] for j in self.joins])

    async def start_lockdown(self, g: discord.Guild, minutes: int, reason: str, by=None, joined=()) -> bool:
        """False if one is already on. The state is saved before the first await, so joins that land
        while Discord is being told see it and are added to this lockdown instead of starting another."""
        if db.kv_get("guard:lockdown"):
            return False
        until = discord.utils.utcnow() + dt.timedelta(minutes=min(minutes, 1440))
        state = {"until": until.timestamp(), "reason": reason, "joined": list(joined), "by": getattr(by, "id", None)}
        db.kv_set("guard:lockdown", state)
        note = ""
        try:
            await g.edit(invites_disabled_until=until, dms_disabled_until=until, reason=f"Lockdown: {reason[:400]}")
        except discord.HTTPException as e:
            note = f"\nCouldn't pause invites/DMs: {e.text or e}"
        if await self.tower("raid", g, None, reason, "The bot did this: nobody new can join, and members can't message each other, "
                            f"until <t:{int(until.timestamp())}:t>" + (f" (started by <@{by.id}>)" if by else "")):
            return True
        text, mentions = alert_ping(g)
        v = discord.ui.View(timeout=None)
        v.add_item(LockdownAction("end"))
        v.add_item(LockdownAction("kickraid", len(joined)))
        await log_staff(g, text, kind="Security", allowed_mentions=mentions, view=v, embed=log_card(
            "Lockdown on", f"{reason}\n\nNew joins and DMs between members are paused until "
                           f"<t:{int(until.timestamp())}:t> (<t:{int(until.timestamp())}:R>), it lifts by itself.{note}",
            tone="bad", by=by))
        return True

    async def end_lockdown(self, g: discord.Guild, by=None, timer: bool = False):
        state = db.kv_get("guard:lockdown")
        db.run("DELETE FROM kv WHERE key='guard:lockdown'")
        if not timer:
            try:
                await g.edit(invites_disabled_until=None, dms_disabled_until=None, reason="Lockdown ended")
            except discord.HTTPException as e:
                log.warning("end lockdown: %s", e)
        joined = len((state or {}).get("joined", []))
        inc = tw.live("raid", None)
        if inc:
            tw.add_log(inc["id"], "Lockdown ended" + (": timer ran out" if timer else f" by <@{by.id}>" if by else ""))
            cog = self.bot.get_cog("Tower")
            if cog:
                await cog.refresh(inc["id"])
        await log_staff(g, "", kind="Security", embed=log_card(
            "Lockdown ended", f"{'Timer ran out. ' if timer else ''}Invites and DMs are back on. "
                              f"{joined} account(s) joined during the wave.", tone="good", by=by))

    async def kick_raid(self, g: discord.Guild, by) -> int:
        state = db.kv_get("guard:lockdown") or db.kv_get("guard:last_raid") or {}
        verified = role(g, "verified")
        n = 0
        for uid in state.get("joined", []):
            m = g.get_member(uid)
            if m and not m.bot and (verified is None or verified not in m.roles) and not exempt(m):
                try:
                    await m.kick(reason=f"Raid clean-up by {by}")
                    n += 1
                except discord.HTTPException:
                    pass
        await log_staff(g, "", kind="Security", embed=log_card(
            "Raid clean-up", f"Kicked **{n}** unverified account(s) that joined during the wave.", tone="bad", by=by))
        return n

    @tasks.loop(minutes=1)
    @guarded
    async def tick(self):
        state = db.kv_get("guard:lockdown")
        g = self.bot.get_guild(self.bot.guild_id)
        if state and g and time.time() >= state["until"]:
            db.kv_set("guard:last_raid", state)   # "Kick unverified joins" still works after the timer
            await self.end_lockdown(g, timer=True)
        now = time.time()
        for k in [k for k, q in self.actions.items() if not q or now - q[-1][0] > 86400]:
            self.actions.pop(k, None)
        if g:
            try:
                await self.update_status(g)
            except discord.HTTPException as e:
                log.warning("alerts status card: %s", e)

    @tick.before_loop
    async def _wait(self):
        await self.bot.wait_until_ready()

    @lockdown.command(name="start", description="Pause new joins and member DMs")
    @app_commands.describe(minutes="How long (it lifts by itself)", reason="Shown in #alerts")
    async def lockdown_start(self, interaction: discord.Interaction, minutes: app_commands.Range[int, 5, 1440] = 60,
                             reason: str = "Started by staff"):
        if not interaction.user.guild_permissions.kick_members:
            return await interaction.response.send_message("You can't do that.", ephemeral=True)
        await interaction.response.defer(ephemeral=True)
        if not await self.start_lockdown(interaction.guild, minutes, reason, by=interaction.user):
            return await interaction.followup.send("A lockdown is already on. `/lockdown end` first to start a new "
                                                   "one.", ephemeral=True)
        await interaction.followup.send(f"Lockdown on for {minutes} min. Details in #alerts.", ephemeral=True)

    @lockdown.command(name="end", description="Let people join and DM again")
    async def lockdown_end(self, interaction: discord.Interaction):
        if not interaction.user.guild_permissions.kick_members:
            return await interaction.response.send_message("You can't do that.", ephemeral=True)
        await interaction.response.defer(ephemeral=True)
        await self.end_lockdown(interaction.guild, by=interaction.user)
        await interaction.followup.send("Lockdown ended.", ephemeral=True)

    # ---------- nukes ----------
    @commands.Cog.listener()
    async def on_audit_log_entry_create(self, entry: discord.AuditLogEntry):
        g, uid = entry.guild, entry.user_id
        if not known_guild(g):
            return
        kind = "destroy" if entry.action in DESTROY else "remove" if entry.action in REMOVE else None
        if not kind or uid in (None, self.bot.user.id, g.owner_id):
            return
        n_cfg, now = gs()["nuke"], time.time()
        dq = self.actions[uid]
        dq.append((now, kind))
        while dq and now - dq[0][0] > n_cfg["seconds"]:
            dq.popleft()
        n = sum(1 for _, k in dq if k == kind)
        if n >= (n_cfg["deletes"] if kind == "destroy" else n_cfg["removals"]) and now - self.contained.get(uid, 0) > 600:
            self.contained[uid] = now
            what = "channels/roles/webhooks deleted or made" if kind == "destroy" else "members banned or kicked"
            await self.contain(g, uid, f"**{n}** {what} in {n_cfg['seconds']} s")

    async def contain(self, g: discord.Guild, uid: int, why: str):
        m = g.get_member(uid)
        done, stripped, timed = [], [], False
        if m is None:
            done.append("They're not in the server any more.")
        elif m.bot:
            try:
                await m.kick(reason=f"Anti-nuke: {why}")
                done.append("Bot kicked.")
            except discord.HTTPException:
                done.append("Couldn't kick the bot (its role is above mine).")
        else:
            strip = [r for r in m.roles if not r.is_default() and not r.managed and r < g.me.top_role
                     and any(getattr(r.permissions, p) for p in DANGER)]
            if strip:
                try:
                    await m.remove_roles(*strip, reason=f"Anti-nuke: {why}")
                    stripped = [r.id for r in strip]
                    done.append("Removed " + " ".join(r.mention for r in strip))
                except discord.HTTPException:
                    done.append("Couldn't remove their roles.")
            try:
                await m.timeout(dt.timedelta(hours=24), reason=f"Anti-nuke: {why}")
                timed = True
                done.append("Timed out 24 h.")
            except discord.HTTPException:
                pass
            if m.top_role >= g.me.top_role or m.guild_permissions.administrator:
                done.append("**Their top role is above mine or they're an admin, so I can't fully stop them.**")
        body = f"<@{uid}>: {why}\n" + "\n".join(done)
        seat = crew.get(uid)
        if m is not None and not m.bot and await self.staff_account(
                g, uid, "deleted, banned or changed a lot at once", " ".join(done) or "nothing, it couldn't", {"roles": stripped, "timeout": timed}):
            return
        staffish = bool(m is not None and not m.bot and (is_staff(m) or (seat and seat.status == "active")))
        tower_only = await self.tower("staff_nuke" if staffish else "nuke", g, uid, body,
                                      "The bot did this: " + (" ".join(done) or "nothing, it couldn't"),
                                      {"roles": stripped, "timeout": timed})
        text, mentions = alert_ping(g)
        if not tower_only:
            await log_staff(g, text, kind="Security", allowed_mentions=mentions, embed=log_card(
                "Anti-nuke stopped someone", body, tone="bad", user=m))
        owner = g.owner or self.bot.get_user(g.owner_id)
        if owner:
            try:
                await owner.send(embed=log_card(f"Anti-nuke in {g.name}", body, tone="bad"))
            except discord.HTTPException:
                pass

    async def staff_account(self, g: discord.Guild, uid: int, what: str, did: str, extra: dict) -> bool:
        """One of us: their whole staff side closes, and Kian or Dalz decides (cogs/tower.py). False = nobody with a seat."""
        cog = self.bot.get_cog("Tower")
        try:
            return cog is not None and await cog.staff_account(g, uid, what, did, extra)
        except Exception as e:  # noqa: BLE001  stopping the attack comes first
            log.warning("staff account %s: %s", uid, e)
            return False

    # ---------- the safety desk (Staff HQ) ----------
    async def tower(self, kind: str, g: discord.Guild, subject_id: int | None, summary: str, first_log: str,
                    extra: dict | None = None) -> bool:
        """Open (or grow) a card on the safety desk. True = `hq.tower_only` is on: skip the main #alerts card."""
        cog = self.bot.get_cog("Tower")
        if cog is None:
            return False
        try:
            await cog.raise_(kind, g, subject_id, summary, first_log, extra)
        except Exception as e:  # noqa: BLE001  stopping the attack comes first, the card second
            log.warning("tower %s: %s", kind, e)
            return False
        return switch("tower_only")


async def setup(bot):
    bot.add_dynamic_items(MemberAction, LockdownAction)
    await bot.add_cog(Guard(bot))
