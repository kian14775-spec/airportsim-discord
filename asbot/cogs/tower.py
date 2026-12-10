"""Control Tower (Staff HQ, step 7). Rules: asbot/tower.py.

HQ #control-tower: a pinned status card (now + yesterday, edits itself) and one live card per incident with
Claim / Undo / Ban / Kick joins / Escalate / Resolve / ?. Incidents come from the guard (raids, anti-nuke, hacked
accounts), member reports (right-click a message -> Apps -> Report message; 3 different members on one message =
hidden + timeout until staff look) and the honeypot channel (layout key `honeypot`, added with the step-8 main layout).
Launch switch `hq.tower_only`: true = the guard's security cards stop going to main #alerts (the Tower only)."""
from __future__ import annotations

import datetime as dt
import time
from collections import defaultdict, deque

import discord
from discord import app_commands
from discord.ext import commands, tasks

from .. import cards, cmdlinks, crew, db, hqguide, opsart, timeline, tower as tw, ui
from ..core import channel, guarded, is_staff, log, main_guild_id
from . import hq as hqmod

NONE = discord.AllowedMentions.none()
def help_text() -> str:
    """The ? on a card. The grey button's name depends on the card (tw.KINDS: what Undo does)."""
    s = tw.settings()
    undo = ", ".join(f"**{x}**" for x in dict.fromkeys(k[2] for k in tw.KINDS.values() if k[2]))
    return ("**SEV** = how serious it is. SEV-1 is the worst, SEV-3 the smallest.\n"
            f"**Claim**: you take the card, so two people do not do the same thing. Do nothing for **{s['idle_min']}** "
            "minutes and it goes back to the list.\n"
            f"The grey button ({undo}) takes back what the bot did.\n"
            f"**Ban**: the bot bans the person. You can ban at most **{s['bans_per_hour']}** people an hour.\n"
            "**Escalate**: makes it one level more serious and pings the people for that level.\n"
            "**Resolve**: write one line: what happened and what you did.\n"
            "SEV-1 and SEV-2 are only for Senior Support and higher.")


TIDY_S = 600   # a solved card stays 10 minutes, then goes (v4 clean channels)


def incident_card(inc) -> discord.Embed:
    sev, name, _ = tw.KINDS[inc["kind"]]
    if inc["status"] == "resolved":          # v4: a solved card shrinks to one line, then tidies itself away
        gone = int((inc["resolved_at"] or 0) + TIDY_S)
        return ui.card(f"Solved: {name}, {tw.sev_text(inc['sev'])}",
                       f"Resolved by <@{inc['resolved_by']}>: {inc['note'] or '-'}\n"
                       f"-# Leaves this channel <t:{gone}:R>.\n-# The full record stays in "
                       + cmdlinks.link("`/records`", hqmod.conf().get("guild_id")) + ", under Incidents.",
                       tone="neutral", footer=f"Incident #{inc['id']}")
    d = tw.data(inc)
    lines = [inc["summary"]] if inc["summary"] else []
    if inc["subject_id"]:
        lines.append(f"**Who:** <@{inc['subject_id']}> (`{inc['subject_id']}`)")
    if d.get("evidence"):
        lines.append("> " + d["evidence"][:400].replace("\n", "\n> "))
    for m in list((d.get("messages") or {}).values())[-5:]:
        why = f" Why: {'; '.join(m['why'][-2:])}" if m.get("why") else ""
        lines.append(f"[Message]({m['link']}) reported by **{len(m['reporters'])}**.{why}\n> {m['text'][:200] or '(files)'}")
    if inc["status"] == "resolved":
        st = f"Resolved by <@{inc['resolved_by']}>: {inc['note']}"
    elif inc["status"] == "claimed":
        st = f"Claimed by <@{inc['claimed_by']}> <t:{int(inc['claimed_at'])}:R>"
    else:
        st = "Waiting: press **Claim**"
    tl = "\n".join(f"<t:{int(t)}:t> {text}" for t, text in tw.timeline(inc)[-8:]) or "-"
    title = f"{name}, {tw.sev_text(inc['sev'])}"
    return ui.card(title, "\n".join(lines)[:3900], fields=[("Status", st, False), ("Timeline", tl[:1024], False)],
                   tone="neutral", footer=f"Incident #{inc['id']}")


def incident_view(inc, lockdown_on: bool = False) -> discord.ui.View:
    v = discord.ui.View(timeout=None)
    if inc["status"] == "resolved":
        return v
    if inc["status"] == "open":
        v.add_item(TowerButton("claim", inc["id"]))
    else:
        if tw.can_undo(inc, lockdown_on):
            v.add_item(TowerButton("undo", inc["id"], tw.KINDS[inc["kind"]][2]))
        if inc["kind"] in tw.BANNABLE and inc["subject_id"]:
            v.add_item(TowerButton("ban", inc["id"]))
        if inc["kind"] == "raid":
            v.add_item(TowerButton("kick", inc["id"]))
        v.add_item(TowerButton("resolve", inc["id"]))
    if inc["sev"] > 1:
        v.add_item(TowerButton("esc", inc["id"]))
    v.add_item(TowerButton("help", inc["id"]))
    return v



def _help(topic: str):
    """The grey ? (cogs/desk.py), imported late: desk imports this module's neighbours."""
    from .desk import HelpButton
    return HelpButton(topic)

class TowerButton(discord.ui.DynamicItem[discord.ui.Button],
                  template=r"asbot:tower:(?P<act>claim|undo|ban|kick|esc|resolve|help):(?P<iid>\d+)"):
    LOOK = {"claim": ("Claim", discord.ButtonStyle.success), "undo": ("Undo", discord.ButtonStyle.secondary),
            "ban": ("Ban", discord.ButtonStyle.danger), "kick": ("Kick unverified joins", discord.ButtonStyle.danger),
            "esc": ("Escalate", discord.ButtonStyle.secondary), "resolve": ("Resolve", discord.ButtonStyle.primary),
            "help": ("?", discord.ButtonStyle.secondary)}

    def __init__(self, act: str, iid: int, label: str | None = None):
        name, style = self.LOOK[act]
        super().__init__(discord.ui.Button(label=label or name, style=style, custom_id=f"asbot:tower:{act}:{iid}"))
        self.act, self.iid = act, iid

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["act"], int(match["iid"]))

    async def callback(self, interaction: discord.Interaction):
        await interaction.client.get_cog("Tower").press(interaction, self.act, self.iid)


class BanModal(discord.ui.Modal, title="Ban"):
    why = discord.ui.TextInput(label="Why? (one line, saved in the audit log)", max_length=200)

    def __init__(self, iid: int):
        super().__init__()
        self.iid = iid

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)
        msg = await interaction.client.get_cog("Tower").ban(interaction.user, self.iid, self.why.value)
        await interaction.followup.send(msg, ephemeral=True, allowed_mentions=NONE)


class ResolveModal(discord.ui.Modal, title="Resolve"):
    note = discord.ui.TextInput(label="What happened, what did you do? (one line)", max_length=300)

    def __init__(self, iid: int):
        super().__init__()
        self.iid = iid

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)
        msg = await interaction.client.get_cog("Tower").resolve(interaction.user, self.iid, self.note.value)
        await interaction.followup.send(msg, ephemeral=True, allowed_mentions=NONE)


class ReportModal(discord.ui.Modal, title="Report this message"):
    why = discord.ui.TextInput(label="What's wrong with it? (optional)", max_length=150, required=False,
                               placeholder="like: scam link, insults, spam")

    def __init__(self, message: discord.Message):
        super().__init__()
        self.message = message

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)
        msg = await interaction.client.get_cog("Tower").report(interaction.user, self.message, self.why.value)
        await interaction.followup.send(msg, ephemeral=True)


class Tower(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        tw.tables()
        bot.add_dynamic_items(TowerButton)
        self.reports: dict[int, deque] = defaultdict(deque)   # reporter -> times (5 an hour)
        self.menu = app_commands.ContextMenu(name="Report message", callback=self.report_menu)
        self.menu.guild_only = True
        bot.tree.add_command(self.menu)
        self.loop.start()

    def cog_unload(self):
        self.loop.cancel()
        self.bot.tree.remove_command(self.menu.name, type=self.menu.type)

    # ---- helpers ----
    def hq(self) -> discord.Guild | None:
        gid = hqmod.conf().get("guild_id")
        return self.bot.get_guild(int(gid)) if gid else None

    def main(self) -> discord.Guild | None:
        return self.bot.get_guild(main_guild_id())

    def guild_of(self, inc) -> discord.Guild | None:
        return self.bot.get_guild(inc["guild_id"]) if inc["guild_id"] else self.main()

    async def dm(self, uid: int, **kw) -> bool:
        try:
            u = self.bot.get_user(uid) or await self.bot.fetch_user(uid)
            await u.send(**kw)
            return True
        except discord.HTTPException:
            return False

    def lockdown_on(self) -> bool:
        return bool(db.kv_get("guard:lockdown"))

    # ---- opening + showing incidents ----
    async def raise_(self, kind: str, guild: discord.Guild | None, subject_id: int | None, summary: str,
                     first_log: str, extra: dict | None = None) -> int:
        """Open an incident (or grow the open one about the same thing) and show it in HQ."""
        iid, new = tw.open_incident(kind, guild.id if guild else None, subject_id, summary, extra, first_log, db.now())
        if new:
            await self.post(iid)
            await self.page(iid)
        else:
            await self.refresh(iid)
        return iid

    def kick_status(self) -> None:
        """Incident or on-duty change: redraw the pinned status card in ~1.5 s (it edits only if it changed)."""
        cards.soon("tower_status", lambda: self.status_card(db.now()))

    async def post(self, iid: int) -> None:
        self.kick_status()
        g = self.hq()
        ch = channel(g, "control_tower") if g else None
        if ch is None:
            log.info("tower: no #control-tower yet, incident %s saved only", iid)
            return
        inc = tw.get(iid)
        seats = crew.all_seats()
        ping = tw.mention_targets(inc["sev"], seats)
        try:
            msg = await ch.send(content=" ".join(f"<@{u}>" for u in ping) or None, embed=incident_card(inc),
                                view=incident_view(inc, self.lockdown_on()),
                                allowed_mentions=discord.AllowedMentions(users=[discord.Object(u) for u in ping]))
            db.run("UPDATE tower_incidents SET ch_id=?, msg_id=? WHERE id=?", ch.id, msg.id, iid)
        except discord.HTTPException as e:
            log.warning("tower card %s: %s", iid, e)

    async def refresh(self, iid: int) -> None:
        self.kick_status()
        inc = tw.get(iid)
        if not inc or not inc["msg_id"]:
            return
        try:
            ch = self.bot.get_channel(inc["ch_id"]) or await self.bot.fetch_channel(inc["ch_id"])
            await ch.get_partial_message(inc["msg_id"]).edit(embed=incident_card(inc),
                                                             view=incident_view(inc, self.lockdown_on()))
        except discord.HTTPException as e:
            log.warning("tower refresh %s: %s", iid, e)

    def jump(self, inc) -> str:
        g = self.hq()
        return f"https://discord.com/channels/{g.id if g else 0}/{inc['ch_id']}/{inc['msg_id']}" if inc["msg_id"] else ""

    async def page(self, iid: int) -> None:
        inc = tw.get(iid)
        to = tw.page_targets(inc["sev"], crew.all_seats(), hqmod.director(), hqmod.founders())
        if not to:
            return
        e = incident_card(inc)
        link = self.jump(inc)
        for uid in to:
            await self.dm(uid, content=f"**{tw.sev_text(inc['sev'])}** incident in the Control Tower" + (f": {link}" if link else ""),
                          embed=e)

    # ---- buttons ----
    async def press(self, interaction: discord.Interaction, act: str, iid: int):
        u = interaction.user.id
        if act == "help":
            return await interaction.response.send_message(embed=ui.card("How a Control Tower card works", help_text()),
                                                           ephemeral=True)
        if tw.frozen(u, db.now()):
            return await interaction.response.send_message("Your Control Tower buttons are frozen for now (too many "
                                                           "bans). Kian or the Ops Manager can lift it.", ephemeral=True)
        inc, seats, boss = tw.get(iid), crew.all_seats(), hqmod.is_boss(u)
        if inc is None:
            return await interaction.response.send_message("Not found.", ephemeral=True)
        if act == "claim":
            if not tw.can_handle(u, inc["sev"], seats, boss):
                return await interaction.response.send_message(
                    "SEV-1 and SEV-2 are for Senior Support and up." if inc["sev"] <= 2 else
                    "Support Juniors and up handle these.", ephemeral=True)
            err = tw.claim(iid, u, db.now())
            if err:
                return await interaction.response.send_message(err, ephemeral=True, allowed_mentions=NONE)
            await interaction.response.defer()
            return await self.refresh(iid)
        if act == "esc":
            if inc["status"] == "resolved" or not tw.can_handle(u, inc["sev"], seats, boss):
                return await interaction.response.send_message("You can't escalate this one.", ephemeral=True)
            err = tw.escalate(iid, u, db.now())
            if err:
                return await interaction.response.send_message(err, ephemeral=True)
            await interaction.response.defer()
            await self.refresh(iid)
            return await self.page(iid)
        err = tw.may_act(u, inc, seats, boss)
        if err:
            return await interaction.response.send_message(err, ephemeral=True, allowed_mentions=NONE)
        if act == "ban":
            return await interaction.response.send_modal(BanModal(iid))
        if act == "resolve":
            return await interaction.response.send_modal(ResolveModal(iid))
        await interaction.response.defer(ephemeral=True, thinking=True)
        msg = await (self.undo(interaction.user, iid) if act == "undo" else self.kick_joins(interaction.user, iid))
        await interaction.followup.send(msg, ephemeral=True, allowed_mentions=NONE)

    async def undo(self, actor: discord.abc.User, iid: int) -> str:
        inc = tw.get(iid)
        seats = crew.all_seats()
        if inc["sev"] == 1 and inc["kind"] != "raid" and not tw.can_undo_sev1(actor.id, seats, hqmod.is_boss(actor.id)):
            return "Giving roles back or unfreezing after a SEV-1 is for Kian or the Ops Manager."
        if not tw.can_undo(inc, self.lockdown_on()) or not tw.mark_undone(iid, actor.id, db.now()):
            return "Nothing to undo."
        g, d, kind = self.guild_of(inc), tw.data(inc), inc["kind"]
        note = "Done."
        try:
            if kind == "raid":
                guard = self.bot.get_cog("Guard")
                if guard and g:
                    await guard.end_lockdown(g, by=actor)
                note = "Lockdown ended."
            elif kind == "ban_spree":
                tw.unfreeze(inc["subject_id"])
                note = "Unfrozen."
            else:
                m = g.get_member(inc["subject_id"]) if g else None
                if m is None:
                    note = "They're not in the server any more."
                else:
                    if d.get("timeout"):
                        await m.timeout(None, reason=f"Control Tower #{iid}: undone by {actor}")
                    roles = [r for r in (g.get_role(x) for x in d.get("roles") or []) if r]
                    if roles:
                        await m.add_roles(*roles, reason=f"Control Tower #{iid}: undone by {actor}")
                    note = "Timeout removed" + (" and roles given back." if roles else ".")
        except discord.HTTPException as e:
            note = f"Couldn't fully undo it: {e.text or e}"
            tw.add_log(iid, f"Undo failed: {e.text or e}")
        await self.refresh(iid)
        return note

    async def kick_joins(self, actor: discord.abc.User, iid: int) -> str:
        inc = tw.get(iid)
        guard = self.bot.get_cog("Guard")
        g = self.guild_of(inc)
        if inc["kind"] != "raid" or not guard or not g:
            return "Not for this card."
        n = await guard.kick_raid(g, by=actor)
        tw.add_log(iid, f"<@{actor.id}> kicked {n} unverified account(s) from the wave")
        tw.touch(iid, db.now())
        await self.refresh(iid)
        return f"Kicked {n} unverified account(s) from the join wave."

    async def ban(self, actor: discord.abc.User, iid: int, why: str) -> str:
        inc, seats, now = tw.get(iid), crew.all_seats(), db.now()
        err = tw.may_act(actor.id, inc, seats, hqmod.is_boss(actor.id))
        if err:
            return err
        if inc["kind"] not in tw.BANNABLE or not inc["subject_id"]:
            return "Not for this card."
        if not hqmod.is_boss(actor.id) and tw.bans_last_hour(actor.id, now) >= tw.settings()["bans_per_hour"]:
            tw.freeze(actor.id, now)
            await self.raise_("ban_spree", self.main(), actor.id,
                              f"<@{actor.id}> tried more than {tw.settings()['bans_per_hour']} bans in an hour through "
                              "the Control Tower. Their Tower buttons are frozen for 24 h.",
                              "Contained by the bot: Tower buttons frozen 24 h")
            return "Stopped: that's too many bans in an hour. Your Tower buttons are frozen; Kian has been told."
        g = self.guild_of(inc)
        if g is None:
            return "I can't find that server."
        try:
            await g.ban(discord.Object(inc["subject_id"]), delete_message_seconds=86400,
                        reason=f"Control Tower #{iid} by {actor}: {why}"[:500])
        except discord.HTTPException as e:
            return f"Couldn't ban: {e.text or e}"
        tw.note_ban(actor.id, iid, inc["subject_id"], now)
        tw.touch(iid, now)
        tw.add_log(iid, f"Banned by <@{actor.id}>: {why[:120]}", now)
        timeline.add(inc["subject_id"], "ban", f"Banned from the Control Tower: {why[:150]}")
        await self.refresh(iid)
        return "Banned. Resolve the card when you're done."

    async def resolve(self, actor: discord.abc.User, iid: int, note: str) -> str:
        inc = tw.get(iid)
        err = tw.may_act(actor.id, inc, crew.all_seats(), hqmod.is_boss(actor.id))
        if err:
            return err
        if not tw.resolve(iid, actor.id, note, db.now()):
            return "Someone resolved it a moment ago."
        await self.refresh(iid)
        told = 0
        if inc["kind"] == "report":
            for uid in tw.reporters(tw.get(iid))[:10]:
                told += await self.dm(uid, embed=ui.card("About your report", "Thanks! Staff looked at the message you "
                                                         "reported and handled it.", tone="good"))
        return "Resolved." + (f" {told} reporter(s) got a thank-you DM." if told else "")

    # ---- member reports (main server) ----
    async def report_menu(self, interaction: discord.Interaction, message: discord.Message):
        if message.author.bot:
            return await interaction.response.send_message("That's a bot message.", ephemeral=True)
        if message.author.id == interaction.user.id:
            return await interaction.response.send_message("You can't report your own message.", ephemeral=True)
        await interaction.response.send_modal(ReportModal(message))

    def too_many(self, uid: int) -> bool:
        now, dq = time.time(), self.reports[uid]
        while dq and now - dq[0] > 3600:
            dq.popleft()
        if len(dq) >= tw.settings()["reports_per_hour"]:
            return True
        dq.append(now)
        return False

    async def report(self, reporter: discord.abc.User, message: discord.Message, why: str | None) -> str:
        if self.too_many(reporter.id):
            return "That's a lot of reports in an hour. Staff will get to the ones you sent; try again later."
        author = message.author
        g = message.guild
        text = message.content or ""
        seat = crew.get(author.id)
        if (seat and seat.status == "active") or is_staff(author):   # never to them: privately to their lead
            boss = crew.manager(author.id, crew.all_seats(), hqmod.director(), hqmod.founders()) if seat else None
            to = boss or (hqmod.director() or [None])[0]
            if to:
                await self.dm(to, embed=ui.card("A member reported a staff member's message",
                                                f"About <@{author.id}>\n[Open the message]({message.jump_url})\n> "
                                                f"{text[:400] or '(files)'}" + (f"\nWhy: {why}" if why else ""),
                                                tone="wait"))
            return "Thanks. It goes privately to their lead."
        iid = await self.raise_("report", g, author.id, f"Member report in {message.channel.mention}",
                                "Reported by a member")
        n = tw.add_report(iid, message.id, reporter.id, message.jump_url, text, why, db.now())
        inc = tw.get(iid)
        hidden = tw.data(inc).get("hidden") or []
        if n >= tw.settings()["reports_needed"] and message.id not in hidden:
            await self.auto_hide(iid, message, n)
        elif n > 1:
            tw.add_log(iid, f"Reported again ({n} members on that message)")
        await self.refresh(iid)
        return "Thanks for reporting. Staff will look at it (they don't see who reported in the reply)."

    async def auto_hide(self, iid: int, message: discord.Message, n: int) -> None:
        hours = tw.settings()["report_timeout_hours"]
        did = []
        try:
            await message.delete()
            did.append("message hidden")
        except discord.HTTPException:
            pass
        m = message.guild.get_member(message.author.id) if message.guild else None
        if m and not m.is_timed_out():
            try:
                await m.timeout(dt.timedelta(hours=hours), reason=f"Auto: {n} members reported a message")
                did.append(f"{hours} h timeout until staff look")
                tw.set_data(iid, timeout=True)
            except discord.HTTPException:
                pass
        tw.set_data(iid, hidden=(tw.data(tw.get(iid)).get("hidden") or []) + [message.id])
        tw.add_log(iid, f"Contained by the bot ({n} reporters): " + (", ".join(did) or "couldn't act"))
        timeline.add(message.author.id, "auto", f"Message hidden after {n} reports")
        await self.dm(message.author.id, embed=ui.card(
            "One of your messages was hidden", f"{n} members reported it, so it's hidden" +
            (f" and you're timed out for {hours} h" if "timeout" in " ".join(did) else "") +
            " until staff look at it. If it was a mistake, staff will undo it.", tone="wait"))

    # ---- honeypot (main channel with layout key `honeypot`) ----
    @commands.Cog.listener()
    async def on_message(self, m: discord.Message):
        if not m.guild or m.author.bot or m.webhook_id or m.guild.id != main_guild_id():
            return
        pot = channel(m.guild, "honeypot")
        if pot is None or m.channel.id != pot.id or is_staff(m.author):
            return
        text = m.content or "(files)"
        try:
            await m.delete()
        except discord.HTTPException:
            pass
        await self.dm(m.author.id, embed=ui.card(
            "You were removed from Airport Simulator", f"Your account posted in #{pot.name}, a channel that catches "
            "hacked accounts. If that wasn't you, your account may be hacked:\n1. Change your Discord password\n"
            "2. Turn on two-factor authentication\n3. Remove apps you don't know (Settings → Authorized Apps)\n\n"
            "You can join again with the server link.", tone="bad"))
        done = "softbanned (removed + 1 day of messages deleted, can rejoin)"
        try:
            await m.guild.ban(m.author, delete_message_seconds=86400, reason="Honeypot: posted in the trap channel")
            await m.guild.unban(m.author, reason="Honeypot softban")
        except discord.HTTPException as e:
            done = f"couldn't remove them ({e.text or e})"
        timeline.add(m.author.id, "auto", "Honeypot: softbanned")
        await self.raise_("honeypot", m.guild, m.author.id, f"Posted in {pot.mention}",
                          f"Contained by the bot: {done}", {"evidence": text[:500]})

    # ---- clock: idle claims, tidy solved cards, status card ----
    @tasks.loop(minutes=1)
    @guarded
    async def loop(self):
        now = db.now()
        for iid in tw.idle(now):
            await self.refresh(iid)
        await self.tidy(now)
        if int(now // 60) % 5 == 0 or not db.kv_get("tower_status_shown"):
            await self.status_card(now)
        await self.honeypot_card()

    async def tidy(self, now: float) -> int:
        """v4: solved incident cards leave #control-tower 10 minutes after Resolve (Records keeps everything)."""
        n = 0
        for r in db.q("SELECT id, ch_id, msg_id FROM tower_incidents WHERE status='resolved' AND msg_id IS NOT NULL "
                      "AND resolved_at<?", now - TIDY_S):
            try:
                ch = self.bot.get_channel(r["ch_id"]) or await self.bot.fetch_channel(r["ch_id"])
                await ch.get_partial_message(r["msg_id"]).delete()
            except discord.NotFound:
                pass
            except discord.HTTPException as e:
                log.warning("tower tidy %s: %s", r["id"], e)
                continue
            db.run("UPDATE tower_incidents SET msg_id=NULL WHERE id=?", r["id"])
            n += 1
        return n

    async def honeypot_card(self) -> None:
        """The pinned warning in #dont-post-here (main). Posted once per channel; the listener ignores bot posts."""
        g = self.main()
        pot = channel(g, "honeypot") if g else None
        if pot is None or (db.kv_get("honeypot_card_shown") == pot.id and db.panel("honeypot_warning")):
            return
        view = cards.CardView(cards.container(
            cards.title("⚠️ Don't post here", "This channel catches hacked accounts and spam bots."),
            cards.text("Anything posted here is deleted and the account is **removed from the server** right away. "
                       "Real people can join again with the server link, but please don't test it."),
            cards.small("Want to chat? Use #general. Need help? Use #support.")))
        msg = await cards.post_card("honeypot_warning", pot, view)
        if msg:
            db.kv_set("honeypot_card_shown", pot.id)
            await cards.pin_quietly(msg)

    @loop.before_loop
    async def _ready(self):
        await self.bot.wait_until_ready()

    def status_text(self, now: float) -> tuple[str, str, str]:
        rows = tw.open_list()
        if rows:
            by = ", ".join(f"**{sum(1 for r in rows if r['sev'] == s)}** {tw.SEV_WORD[s]}" for s in (1, 2, 3)
                           if any(r["sev"] == s for r in rows))
            waiting = [r for r in rows if r["status"] == "open"]
            old = f"\nThe oldest one waiting came in <t:{int(min(r['opened'] for r in waiting))}:R>." if waiting else ""
            head = f"**{len(rows)}** open" + (f" ({by})" if by else "") + f".{old}"
        else:
            head = "All clear: no open incidents."
        duty = crew.signed_on()
        duty_line = "**On duty:** " + (", ".join(f"<@{u}>" for u in duty[:12]) if duty else "nobody signed on")
        y = tw.yesterday(now)
        yl = (f"Incidents: **{y['incidents']}** (solved **{y['resolved']}**, very serious **{y['sev1']}**)"
              + (f"\nClaimed in about **{y['claim_min']}** min" if y["claim_min"] is not None else "")
              + f"\nAuto-timeouts: **{y['noise']}**\nTickets: **{y['tickets_in']}** opened, **{y['tickets_out']}** closed"
              f"\nNew QA bugs: **{y['bugs']}**\nRed hours (nobody on, last 4 weeks): {y['red']}")
        return head, duty_line, yl

    async def status_card(self, now: float) -> None:
        g = self.hq()
        ch = channel(g, "control_tower") if g else None
        if ch is None:
            return
        head, duty, _ = self.status_text(now)
        rows, y = tw.open_list(), tw.yesterday(now)
        yday = dt.datetime.fromtimestamp(now - 86400, dt.timezone.utc)
        state = opsart.TowerState(open_by_sev={s: sum(1 for r in rows if r["sev"] == s) for s in (1, 2, 3)},
                                 on_duty=len(crew.signed_on()), y_incidents=y["incidents"],
                                 y_resolved=y["resolved"], y_tickets_in=y["tickets_in"],
                                 y_tickets_closed=y["tickets_out"], y_bugs=y["bugs"], y_timeouts=y["noise"],
                                 y_label=f"YESTERDAY, {yday.day} {yday:%b}".upper(),
                                 blips=[(r["id"], r["sev"]) for r in rows])
        shown = f"{ch.id}|art{opsart.ART_V}|{state}|{head}|{duty}|{hqguide.guide_text('control_tower', g.id)}"
        if db.kv_get("tower_status_shown") == shown and db.panel("tower_status"):
            return
        art = cards.art("board_tower", opsart.tower_status(state))
        view = cards.CardView(cards.container(
            *([cards.text(head)] if rows else []), cards.text(duty), cards.divider(),
            *hqguide.guide_section("control_tower", g.id),
            cards.row(_help("tower")),
            cards.small(f"Live. Last change <t:{int(now)}:R>."), banner_name=art))
        msg = await cards.post_card("tower_status", ch, view, banners=(art,))
        db.kv_set("tower_status_shown", shown)
        await cards.pin_quietly(msg)


async def setup(bot):
    await bot.add_cog(Tower(bot))
