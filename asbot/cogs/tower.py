"""The safety desk (#safety-desk in Staff HQ). Rules: asbot/tower.py.

A pinned live card (now + yesterday, changes by itself) and one card per incident: **I'll take it**, then undo / **Ban** /
**Done**. A ban needs a second name: the player can't chat until the Head signs. Incidents come from the guard (raids,
somebody who deletes a lot, hacked accounts), from members (hold a message -> Apps -> Report message; 3 different members
on one message = hidden and no chat until staff look) and from the trap channel (layout key `honeypot`).
Launch switch `hq.tower_only`: true = the guard's cards stop going to main #alerts."""
from __future__ import annotations

import datetime as dt
import time
from collections import defaultdict, deque

import discord
from discord import app_commands
from discord.ext import commands, tasks

from .. import cards, cmdlinks, crew, db, names, opsart, signoff, timeline, tower as tw, ui
from ..core import channel, guarded, is_staff, log, log_staff, main_guild_id
from . import hq as hqmod
from .signoff import quote

NONE = discord.AllowedMentions.none()
TIDY_S = 600   # a finished card stays 10 minutes, then goes
ASK_HOURS = 7 * 24   # no chat for this long while a ban waits for its second name


def incident_card(inc, lockdown_on: bool = False, ping=(), private: bool = False, lead: bool = False) -> cards.CardView:
    """One incident: what, who has it, the proof, and what you can do. `private` = on somebody's own desk (`lead`: they can
    ask for a ban)."""
    from .desk import GoButton
    _, name, _ = tw.KINDS[inc["kind"]]
    if inc["status"] == "resolved":
        gone = int((inc["resolved_at"] or 0) + TIDY_S)
        return cards.CardView(cards.container(
            cards.title(f"Done: {name[0].lower()}{name[1:]}", f"<@{inc['resolved_by']}>: {inc['note'] or '-'}"
                        if inc["resolved_by"] else inc["note"] or "The bot did it."),
            cards.small(f"This card goes <t:{gone}:R>. It stays in "
                        + cmdlinks.link("`/records`", hqmod.conf().get("guild_id")) + ".")), timeout=None)
    d = tw.data(inc)
    lines = [inc["summary"]] if inc["summary"] else []
    if inc["subject_id"]:
        lines.append(f"**Who:** <@{inc['subject_id']}>")
    if d.get("evidence"):
        lines.append(quote(d["evidence"], 400))
    for m in list((d.get("messages") or {}).values())[-4:]:
        n = len(m["reporters"])
        why = f" Why: {'; '.join(list(dict.fromkeys(m['why']))[-2:])}" if m.get("why") else ""
        lines.append(f"[This message]({m['link']}), reported by {n} member{'s' if n != 1 else ''}.{why}\n"
                     f"{quote(m['text'] or '(pictures)', 200)}")
    mine = inc["status"] == "claimed"
    st = "" if private else f"<@{inc['claimed_by']}> has it." if mine else "Waits for somebody."
    btns = [] if mine else [TowerButton("claim", inc["id"])]
    if mine and not d.get("ban_asked"):
        kind, can_ban = inc["kind"], inc["kind"] in tw.BANNABLE and inc["subject_id"]
        if kind == "report":
            btns += [TowerButton("warn", inc["id"]), TowerButton("fine", inc["id"])]
        elif tw.can_undo(inc, lockdown_on):
            btns.append(TowerButton("undo", inc["id"], tw.KINDS[kind][2]))
        if kind == "raid":
            btns.append(TowerButton("kick", inc["id"]))
        if can_ban and (inc["sev"] <= 2 or kind == "honeypot" or private and lead):
            btns.append(TowerButton("ban", inc["id"]))
        elif inc["sev"] > 2:
            btns.append(TowerButton("esc", inc["id"]))
        if kind != "report":
            btns.append(TowerButton("resolve", inc["id"]))
    what = "A ban waits for the Head's name." if d.get("ban_asked") else tw.TODO[inc["kind"]][1] if mine else ""
    sofar = "" if private else "\n-# ".join(f"<t:{int(t)}:t> {text}" for t, text in tw.timeline(inc)[-5:])
    back = GoButton("desk", label="Back") if private else None
    return cards.CardView(cards.container(
        cards.title(name, f"{tw.sev_text(inc['sev'])}{st}".strip() or None),
        cards.text("\n".join(lines)[:2500]) if lines else None,
        cards.text(what) if what else None,
        cards.row(*btns, *([back] if back else [])) if btns or back else None,
        cards.small(sofar) if sofar else None,
        cards.small(" ".join(f"<@{u}>" for u in ping)) if ping else None), timeout=900 if private else None)


class TowerButton(discord.ui.DynamicItem[discord.ui.Button],
                  template=r"asbot:tower:(?P<act>claim|undo|ban|kick|esc|resolve|warn|fine):(?P<iid>\d+)"):
    LOOK = {"claim": ("I'll take it", discord.ButtonStyle.primary), "undo": ("Undo", discord.ButtonStyle.secondary),
            "ban": ("Ban", discord.ButtonStyle.danger), "kick": ("Kick the new accounts", discord.ButtonStyle.danger),
            "esc": ("More serious", discord.ButtonStyle.secondary), "resolve": ("Done", discord.ButtonStyle.primary),
            "warn": ("Warn them", discord.ButtonStyle.primary), "fine": ("It's fine", discord.ButtonStyle.secondary)}

    def __init__(self, act: str, iid: int, label: str | None = None):
        name, style = self.LOOK[act]
        super().__init__(discord.ui.Button(label=label or name, style=style, custom_id=f"asbot:tower:{act}:{iid}"))
        self.act, self.iid = act, iid

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["act"], int(match["iid"]))

    async def callback(self, interaction: discord.Interaction):
        await interaction.client.get_cog("Tower").press(interaction, self.act, self.iid)


class BanModal(discord.ui.Modal):
    def __init__(self, iid: int, alone: bool):
        super().__init__(title="Ban" if alone else "Ask for a ban", timeout=900)
        self.iid = iid
        self.why = discord.ui.TextInput(max_length=200, min_length=3, placeholder="Like: sends scam links, third account")
        self.add_item(discord.ui.Label(text="Why? One line.", component=self.why,
                                       description="It is saved with the ban." if alone else
                                       "The Head signs it. Until then they can't chat."))

    async def on_submit(self, interaction: discord.Interaction):
        await cards.wait(interaction)
        tower = interaction.client.get_cog("Tower")
        await tower.after(interaction, await tower.want_ban(interaction.user, self.iid, str(self.why)))


class ResolveModal(discord.ui.Modal, title="Done"):
    def __init__(self, iid: int):
        super().__init__(timeout=900)
        self.iid = iid
        self.note = discord.ui.TextInput(max_length=300, min_length=3, placeholder="Like: scam link, warned, message is gone")
        self.add_item(discord.ui.Label(text="What happened, and what did you do?", component=self.note,
                                       description="One line is enough."))

    async def on_submit(self, interaction: discord.Interaction):
        await cards.wait(interaction)
        tower = interaction.client.get_cog("Tower")
        await tower.after(interaction, await tower.resolve(interaction.user, self.iid, str(self.note)))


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

    async def staff_account(self, g: discord.Guild, uid: int, what: str, did: str, extra: dict | None = None) -> bool:
        """An account of somebody on staff does what hacked accounts do ("posted in #x"). All of their staff side closes at once,
        and it is one decision for Kian or Dalz: never a case that their own team can close. False = they have no seat here."""
        people = self.bot.get_cog("People")
        sid = await people.account_stopped(uid, what, (extra or {}).get("evidence") or "") if people is not None else 0
        if not sid:
            return False
        iid, _ = tw.open_incident("staff_nuke", g.id, uid, f"<@{uid}> {what}", extra, f"The bot did this: {did}", db.now())
        tw.done_by_bot(iid, "Their seat is paused. Kian or Dalz decides.", db.now())
        signoff.set_data(sid, iids=[*signoff.data(signoff.get(sid)).get("iids", []), iid])
        self.kick_status()
        await log_staff(g, f"A staff account looks hacked\n<@{uid}> {what}\n{did}", kind="Security")
        return True

    async def restore(self, inc, why: str) -> str:
        """They can chat again, and have the roles back that the bot took."""
        g, d = self.guild_of(inc), tw.data(inc)
        m = g.get_member(inc["subject_id"]) if g else None
        if m is None:
            return "They are not in the server any more."
        if d.get("timeout"):
            await m.timeout(None, reason=f"Safety desk {inc['id']}: {why}")
        roles = [r for r in (g.get_role(x) for x in d.get("roles") or []) if r]
        if roles:
            await m.add_roles(*roles, reason=f"Safety desk {inc['id']}: {why}")
        return "They can chat again" + (" and have their roles back." if roles else ".")

    def kick_status(self) -> None:
        """Incident or on-duty change: redraw the pinned status card in ~1.5 s (it edits only if it changed)."""
        cards.soon("tower_status", lambda: self.status_card(db.now()))

    async def post(self, iid: int, ping: bool = True) -> None:
        self.kick_status()
        g = self.hq()
        ch = channel(g, "control_tower") if g else None
        if ch is None:
            log.info("tower: no #safety-desk yet, incident %s saved only", iid)
            return
        inc = tw.get(iid)
        to = tw.mention_targets(inc["sev"], crew.all_seats()) if ping else []
        try:
            msg = await ch.send(view=incident_card(inc, self.lockdown_on(), to),
                                allowed_mentions=discord.AllowedMentions(users=[discord.Object(u) for u in to]))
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
            await ch.get_partial_message(inc["msg_id"]).edit(view=incident_card(inc, self.lockdown_on()), allowed_mentions=NONE)
        except discord.HTTPException as e:
            log.warning("tower refresh %s: %s", iid, e)

    @commands.Cog.listener()
    async def on_ready(self):
        """Cards from before the new look can't be changed, so they are posted again (no pings)."""
        for inc in tw.open_list():
            if not inc["msg_id"]:
                continue
            try:
                ch = self.bot.get_channel(inc["ch_id"]) or await self.bot.fetch_channel(inc["ch_id"])
                msg = await ch.fetch_message(inc["msg_id"])
                if not msg.flags.components_v2:
                    await msg.delete()
                    db.run("UPDATE tower_incidents SET msg_id=NULL WHERE id=?", inc["id"])
                    await self.post(inc["id"], ping=False)
            except discord.HTTPException as e:
                log.warning("tower card %s again: %s", inc["id"], e)

    def jump(self, inc) -> str:
        g = self.hq()
        return f"https://discord.com/channels/{g.id if g else 0}/{inc['ch_id']}/{inc['msg_id']}" if inc["msg_id"] else ""

    async def page(self, iid: int) -> None:
        inc = tw.get(iid)
        link = self.jump(inc)
        btns = [discord.ui.Button(label="Open it", url=link)] if link else []
        for uid in tw.page_targets(inc["sev"], crew.all_seats(), signoff.bosses()):
            await self.dm(uid, view=cards.note(
                tw.KINDS[inc["kind"]][1], f"{tw.sev_text(inc['sev'])}{inc['summary']}\nPress **I'll take it** there, so the "
                                          "others know.", *btns))

    # ---- buttons ----
    async def press(self, interaction: discord.Interaction, act: str, iid: int):
        u = interaction.user.id

        async def no(text: str):
            await cards.show(interaction, cards.note(text))
        if tw.frozen(u, db.now()):
            return await no("Your buttons here are off for a day: too many bans in one hour. Kian or Dalz can turn them on.")
        inc, seats, boss = tw.get(iid), crew.all_seats(), hqmod.is_boss(u)
        if inc is None:
            return await no("That one is gone.")
        if act == "claim":
            err = None if tw.can_handle(u, inc["sev"], seats, boss) else tw.WHO[min(3, inc["sev"])]
            err = err or tw.claim(iid, u, db.now())
            if err:
                return await no(err)
            await interaction.response.defer()
            return await self.refresh(iid)
        err = tw.may_act(u, inc, seats, boss)
        if err:
            return await no(err)
        if act == "esc":
            err = tw.escalate(iid, u, db.now())
            if err:
                return await no(err)
            await cards.wait(interaction)
            await self.refresh(iid)
            await self.page(iid)
            return await self.after(interaction, "A Senior or the Head looks at it now. Thank you.") \
                if not boss and not tw.can_handle(u, inc["sev"] - 1, seats, boss) else await self.after(
                    interaction, "It is marked as more serious now.")
        if act == "ban":
            if not boss and not tw.is_lead(u, seats):
                return await no("Only a Senior or Head can ask for a ban. Press **More serious**, then one of them looks at it.")
            return await interaction.response.send_modal(BanModal(iid, boss))
        if act == "resolve":
            return await interaction.response.send_modal(ResolveModal(iid))
        if act == "warn":
            return await self.warn(interaction, inc)
        await cards.wait(interaction)
        if act == "fine":
            return await self.after(interaction, await self.fine(interaction.user, iid))
        msg = await (self.undo(interaction.user, iid) if act == "undo" else self.kick_joins(interaction.user, iid))
        await self.after(interaction, msg)

    async def after(self, it: discord.Interaction, text: str) -> None:
        """A press in a private card ends on the desk, one on the card in #safety-desk with a short private line."""
        desk = self.bot.get_cog("Desk")
        if desk is not None and cards.in_place(it):
            return await desk.open(it, text)
        await cards.show(it, cards.note(text))

    async def go_case(self, it: discord.Interaction, arg: str) -> None:
        """**Start** on My Desk: the case is theirs now, with what happened and what to press."""
        await cards.wait(it)
        u, desk = it.user.id, self.bot.get_cog("Desk")
        inc, seats, boss = tw.get(int(arg) if arg.isdigit() else 0), crew.all_seats(), hqmod.is_boss(u)
        if inc is None or inc["status"] == "resolved" or inc["status"] == "claimed" and inc["claimed_by"] != u:
            return await desk.open(it, "Somebody else has that one already.")
        if tw.frozen(u, db.now()) or not tw.can_handle(u, inc["sev"], seats, boss):
            return await desk.open(it, tw.WHO[min(3, inc["sev"])])
        if inc["status"] == "open" and (err := tw.claim(inc["id"], u, db.now())):
            return await desk.open(it, err)
        await self.refresh(inc["id"])
        await cards.show(it, incident_card(tw.get(inc["id"]), self.lockdown_on(), private=True,
                                           lead=boss or tw.is_lead(u, seats)))

    # ---- a reported message: warn them, or it's fine ----
    async def warn(self, it: discord.Interaction, inc) -> None:
        from .desk import GoButton
        from .strikes import WarnModal, may_warn
        g = self.guild_of(inc)
        m = g.get_member(inc["subject_id"]) if g else None
        why = may_warn(it.user) or (None if m is not None else "They left the server. Press **It's fine**, then it is done.")
        if why:
            return await cards.show(it, cards.note("Not this time", why, *([GoButton("case", inc["id"], label="Back")]
                                                                           if cards.in_place(it) else [])))
        said = [x["text"] for x in (tw.data(inc).get("messages") or {}).values() if x.get("text")]
        await it.response.send_modal(WarnModal(m, said[-1] if said else "", case=inc["id"]))

    async def warned(self, it: discord.Interaction, iid: int, text: str, reason: str, hours: int, waits: bool) -> None:
        """The warning of a case is given (or waits for a Senior): the messages go, the case is done."""
        inc = tw.get(iid)
        if inc is None or inc["status"] == "resolved":
            return await self.after(it, text)
        g = self.guild_of(inc)
        for mid, x in (tw.data(inc).get("messages") or {}).items():
            try:
                ch = g.get_channel_or_thread(int(x["link"].split("/")[-2])) if g else None
                if ch is not None:
                    await ch.get_partial_message(int(mid)).delete()
            except (discord.HTTPException, ValueError, IndexError):
                continue
        if not hours and not waits:
            await self.free(inc)
        note = await self.resolve(it.user, iid, f"Warned: {reason}" + (" (a time-out waits for a Senior)" if waits else ""))
        await self.after(it, text if note.startswith("Done") else note)

    async def fine(self, actor: discord.abc.User, iid: int) -> str:
        await self.free(tw.get(iid))
        return await self.resolve(actor, iid, "It's fine")

    async def free(self, inc) -> None:
        """Take back the bot's own time-out (3 members reported it), if there was one."""
        if not tw.data(inc).get("timeout"):
            return
        g = self.guild_of(inc)
        m = g.get_member(inc["subject_id"]) if g else None
        try:
            if m is not None:
                await m.timeout(None, reason=f"Safety desk {inc['id']}: staff looked at it")
        except discord.HTTPException as e:
            log.warning("tower free %s: %s", inc["id"], e)

    async def undo(self, actor: discord.abc.User, iid: int) -> str:
        inc = tw.get(iid)
        seats = crew.all_seats()
        if inc["sev"] == 1 and inc["kind"] != "raid" and not tw.can_undo_sev1(actor.id, seats, hqmod.is_boss(actor.id)):
            return "Only Kian and Dalz can do this one."
        if not tw.can_undo(inc, self.lockdown_on()) or not tw.mark_undone(iid, actor.id, db.now()):
            return "There is nothing to take back."
        g, kind = self.guild_of(inc), inc["kind"]
        note = "Done."
        try:
            if kind == "raid":
                guard = self.bot.get_cog("Guard")
                if guard and g:
                    await guard.end_lockdown(g, by=actor)
                note = "The server is open again."
            elif kind == "ban_spree":
                tw.unfreeze(inc["subject_id"])
                note = "They can use the buttons again."
            else:
                note = await self.restore(inc, f"undone by {actor}")
        except discord.HTTPException as e:
            note = f"The bot couldn't take all of it back: {e.text or e}"
            tw.add_log(iid, f"Taking it back failed: {e.text or e}")
            await self.refresh(iid)
            return note
        await self.resolve(actor, iid, note)
        return note

    async def kick_joins(self, actor: discord.abc.User, iid: int) -> str:
        inc = tw.get(iid)
        guard = self.bot.get_cog("Guard")
        g = self.guild_of(inc)
        if inc["kind"] != "raid" or not guard or not g:
            return "Not for this card."
        n = await guard.kick_raid(g, by=actor)
        tw.add_log(iid, f"<@{actor.id}> kicked {n} new accounts")
        tw.touch(iid, db.now())
        await self.refresh(iid)
        return f"{n} new accounts are out."

    async def want_ban(self, actor: discord.abc.User, iid: int, why: str) -> str:
        """Kian and Dalz ban at once. A Senior or Head asks: the person can't chat, and a second name decides."""
        inc, seats, now, boss = tw.get(iid), crew.all_seats(), db.now(), hqmod.is_boss(actor.id)
        err = tw.may_act(actor.id, inc, seats, boss)
        if err:
            return err
        if inc["kind"] not in tw.BANNABLE or not inc["subject_id"]:
            return "There is nobody to ban on this card."
        if boss:
            return await self.ban(iid, actor.id, why)
        if not tw.is_lead(actor.id, seats):
            return "Only a Senior or Head can ask for a ban."
        if tw.bans_last_hour(actor.id, now) >= tw.settings()["bans_per_hour"]:
            tw.freeze(actor.id, now)
            await self.raise_("ban_spree", self.main(), actor.id,
                              f"<@{actor.id}> asked for more than {tw.settings()['bans_per_hour']} bans in one hour. Their "
                              "buttons here are off for a day.", "The bot turned their buttons off")
            return "Stopped. That's too many bans in one hour. Your buttons here are off, and Kian and Dalz know."
        tw.note_ban(actor.id, iid, inc["subject_id"], now)
        g, quiet = self.guild_of(inc), False
        m = g.get_member(inc["subject_id"]) if g else None
        if m is not None:
            try:
                await m.timeout(dt.timedelta(hours=ASK_HOURS), reason=f"Safety desk {iid}: a ban waits for a second name")
                quiet = True
            except discord.HTTPException as e:
                log.warning("tower ask ban %s: %s", iid, e)
        card = "\n".join(quote(m_["text"] or "(pictures)", 250) for m_ in list((tw.data(inc).get("messages") or {}).values())[-3:])
        signoff.add("ban", f"incident:{iid}", actor.id, f"Ban {getattr(m, 'display_name', None) or inc['subject_id']}",
                    f"**Why**\n{quote(why)}\n**What happened**\n{inc['summary']}" + (f"\n{card}" if card else ""),
                    team="support", about=inc["subject_id"], link=self.jump(inc) or None, extra={"iid": iid, "why": why})
        tw.set_data(iid, ban_asked=True, timeout=quiet or bool(tw.data(inc).get("timeout")))
        tw.touch(iid, now)
        tw.add_log(iid, f"<@{actor.id}> asked for a ban: {why[:120]}", now)
        await self.refresh(iid)
        return "Handed in. The Head signs it." + (" Until then they can't chat." if quiet else "")

    async def ban(self, iid: int, by: int, why: str, asked: int | None = None) -> str:
        inc, now = tw.get(iid), db.now()
        g = self.guild_of(inc)
        if g is None:
            return "The bot can't find that server."
        names_ = f"{asked} asked, {by} signed" if asked else str(by)
        try:
            await g.ban(discord.Object(inc["subject_id"]), delete_message_seconds=86400,
                        reason=f"Safety desk {iid} ({names_}): {why}"[:500])
        except discord.HTTPException as e:
            return f"The bot couldn't ban them: {e.text or e}"
        tw.touch(iid, now)
        tw.add_log(iid, f"Banned, signed by <@{by}>" if asked else f"<@{by}> banned them: {why[:120]}", now)
        timeline.add(inc["subject_id"], "ban", f"Banned: {why[:150]}")
        tw.resolve(iid, asked or by, f"Banned: {why}", now)
        await self.refresh(iid)
        return "Banned."

    async def signed_ban(self, row, by: int) -> str | None:
        info = signoff.data(row)
        return await self.ban(int(info["iid"]), by, info.get("why") or "", asked=row["maker"])

    async def back_ban(self, row, by: int, reason: str) -> str | None:
        """No ban: they may chat again, and whoever asked hears why."""
        iid = int(signoff.data(row)["iid"])
        inc = tw.get(iid)
        g = self.guild_of(inc) if inc is not None else None
        m = g.get_member(inc["subject_id"]) if g else None
        if m is not None and tw.data(inc).get("timeout"):
            try:
                await m.timeout(None, reason=f"Safety desk {iid}: no ban")
            except discord.HTTPException as e:
                log.warning("tower no ban %s: %s", iid, e)
        if inc is not None:
            tw.set_data(iid, ban_asked=False, timeout=False)
            tw.add_log(iid, f"<@{by}> says no ban: {reason[:120]}", db.now())
            await self.refresh(iid)
        await self.dm(row["maker"], view=cards.note("No ban", f"**{row['title']}**\n{quote(reason)}\nFrom {names.who(by)}. They can "
                                                              "chat again. A warning is still fine."))
        return None

    async def resolve(self, actor: discord.abc.User, iid: int, note: str) -> str:
        inc = tw.get(iid)
        err = tw.may_act(actor.id, inc, crew.all_seats(), hqmod.is_boss(actor.id))
        if err:
            return err
        if not tw.resolve(iid, actor.id, note, db.now()):
            return "Somebody was faster."
        await self.refresh(iid)
        told = 0
        if inc["kind"] == "report":
            for uid in tw.reporters(tw.get(iid))[:10]:
                told += await self.dm(uid, embed=ui.card("About your report", "Thanks! Staff looked at the message you "
                                                         "reported and handled it.", tone="good"))
        signoff.drop("ban", f"incident:{iid}")
        return "Done. Thank you." + (" The people who reported it got a thank-you." if told else "")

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
        if (seat and seat.status in ("active", "paused")) or is_staff(author):   # about staff: Kian and Dalz, never the person
            tickets = self.bot.get_cog("Tickets")
            if author.id in signoff.bosses() or tickets is None or not await tickets.about_message(reporter, message, why):
                for to in (b for b in signoff.bosses() if b != author.id):
                    await self.dm(to, view=cards.note(
                        "A member reported somebody on staff", f"About <@{author.id}>\n{quote(text or '(pictures)', 400)}"
                        + (f"\n**Why:** {why}" if why else ""), discord.ui.Button(label="Open the message", url=message.jump_url)))
            return "Thanks. Only the owners of the game see this one."
        iid = await self.raise_("report", g, author.id, f"In {message.channel.mention}", "A member reported it")
        n = tw.add_report(iid, message.id, reporter.id, message.jump_url, text, why, db.now())
        inc = tw.get(iid)
        hidden = tw.data(inc).get("hidden") or []
        if n >= tw.settings()["reports_needed"] and message.id not in hidden:
            await self.auto_hide(iid, message, n)
        elif n > 1:
            tw.add_log(iid, f"Reported again, {n} members now")
        await self.refresh(iid)
        return "Thank you. Staff will look at it. They don't see your name."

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
                did.append(f"no chat for {hours} hours")
                tw.set_data(iid, timeout=True)
            except discord.HTTPException:
                pass
        tw.set_data(iid, hidden=(tw.data(tw.get(iid)).get("hidden") or []) + [message.id])
        tw.add_log(iid, f"{n} members reported it, so the bot did this: " + (", ".join(did) or "nothing, it couldn't"))
        timeline.add(message.author.id, "auto", f"Message hidden after {n} reports")
        await self.dm(message.author.id, embed=ui.card(
            "One of your messages was hidden", f"{n} members reported it, so it's hidden" +
            (f" and you can't chat for {hours} hours" if "no chat" in " ".join(did) else "") +
            " until staff look at it. If it was a mistake, staff will undo it.", tone="wait"))

    # ---- honeypot (main channel with layout key `honeypot`) ----
    @commands.Cog.listener()
    async def on_message(self, m: discord.Message):
        if not m.guild or m.author.bot or m.webhook_id or m.guild.id != main_guild_id():
            return
        pot = channel(m.guild, "honeypot")
        if pot is None or m.channel.id != pot.id:
            return
        seat = crew.get(m.author.id)
        ours = bool(seat and seat.status in ("active", "paused"))
        if not ours and is_staff(m.author):
            return
        text = m.content or "(files)"
        try:
            await m.delete()
        except discord.HTTPException:
            pass
        if ours:                                     # one of us: never thrown out by the bot, Kian and Dalz look at it
            did = "no chat for 24 hours"
            try:
                await m.author.timeout(dt.timedelta(hours=24), reason="Posted in the trap channel: maybe hacked")
            except discord.HTTPException as e:
                did = f"couldn't give a time-out ({e.text or e})"
            timeline.add(m.author.id, "auto", "Trap channel: 24 h time-out")
            more = {"evidence": text[:500], "timeout": did.startswith("no chat")}
            if not await self.staff_account(m.guild, m.author.id, f"posted in #{pot.name}, the channel that catches hacked accounts",
                                            did, more):
                await self.raise_("staff_nuke", m.guild, m.author.id, f"<@{m.author.id}> posted in the trap channel",
                                  f"The bot did this: {did}", more)
            return
        await self.dm(m.author.id, embed=ui.card(
            "You were removed from Airport Simulator", f"Your account posted in #{pot.name}, a channel that catches "
            "hacked accounts. If that wasn't you, your account may be hacked:\n1. Change your Discord password\n"
            "2. Turn on two-factor authentication\n3. Remove apps you don't know (Settings → Authorized Apps)\n\n"
            "You can join again with the server link.", tone="bad"))
        done, out = "They are out, and their messages of today are gone. They can join again.", True
        try:
            await m.guild.ban(m.author, delete_message_seconds=86400, reason="Honeypot: posted in the trap channel")
            await m.guild.unban(m.author, reason="Honeypot softban")
        except discord.HTTPException as e:
            done, out = f"The bot couldn't remove them ({e.text or e}).", False
        timeline.add(m.author.id, "auto", "Honeypot: softbanned")
        if not out:
            return await self.raise_("honeypot", m.guild, m.author.id, f"Posted in {pot.mention}", done, {"evidence": text[:500]})
        iid, _ = tw.open_incident("honeypot", m.guild.id, m.author.id, f"Posted in {pot.mention}", {"evidence": text[:500]},
                                  "", db.now())
        tw.done_by_bot(iid, done, db.now())              # nothing left to do for a person: only a line in the log
        for inc in tw.open_list():                       # the same account wrote in other channels too: that case is over as well
            if inc["subject_id"] == m.author.id and inc["kind"] == "hacked":
                tw.done_by_bot(inc["id"], done, db.now())
                await self.refresh(inc["id"])
        self.kick_status()
        await log_staff(m.guild, f"A hacked account was caught in {pot.mention}\n{m.author.mention} (`{m.author.id}`)\n{done}",
                        kind="Moderation")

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
        """A finished card goes after 10 minutes (Records keeps everything)."""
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
            cards.title("Don't post here", "This channel catches hacked accounts and spam bots."),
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

    async def status_card(self, now: float) -> None:
        """The pinned live card: is something wrong, who is here, and how it works."""
        g = self.hq()
        ch = channel(g, "control_tower") if g else None
        if ch is None:
            return
        rows, y, here = tw.open_list(), tw.yesterday(now), crew.signed_on()
        yday = dt.datetime.fromtimestamp(now - 86400, dt.timezone.utc)
        waits = [r for r in rows if r["status"] == "open"]
        head = "Nothing is wrong right now."
        if rows:
            head = f"**{len(rows)}** card{'s' if len(rows) != 1 else ''} open." + (
                f" The longest waits since <t:{int(min(r['opened'] for r in waits))}:R>." if waits else "")
        who = "**Here now:** " + (", ".join(f"<@{u}>" for u in here[:12]) if here else "nobody")
        state = opsart.TowerState(open_by_sev={s: sum(1 for r in rows if r["sev"] == s) for s in (1, 2, 3)},
                                  on_duty=len(here), y_incidents=y["incidents"],
                                  y_resolved=y["resolved"], y_tickets_in=y["tickets_in"],
                                  y_tickets_closed=y["tickets_out"], y_bugs=y["bugs"], y_timeouts=y["noise"],
                                  y_label=f"YESTERDAY, {yday.day} {yday:%b}".upper(),
                                  blips=[(r["id"], r["sev"]) for r in rows])
        shown = f"{ch.id}|art{opsart.ART_V}|{state}|{head}|{who}|3"
        if db.kv_get("tower_status_shown") == shown and db.panel("tower_status"):
            return
        art = cards.art("board_tower", opsart.tower_status(state))
        view = cards.CardView(cards.container(
            cards.text(f"{head}\n{who}"), cards.divider(),
            cards.text("1. Something happens: a card comes in here.\n2. Press **I'll take it**.\n"
                       "3. The card tells you what to press."),
            cards.small("The bot stops raids, scams and spam by itself. A ban needs a Senior and the Head."), banner_name=art))
        msg = await cards.post_card("tower_status", ch, view, banners=(art,))
        db.kv_set("tower_status_shown", shown)
        await cards.pin_quietly(msg)


async def setup(bot):
    await bot.add_cog(Tower(bot))
