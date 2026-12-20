"""Automod, the Discord side. The rules, words and numbers: asbot/automod.py and config/automod.yaml.

For every message (also when it is changed, or when its GIF loads) the bot looks at the text, GIF names, stickers, files,
forwarded messages, polls and the title of a forum post.

Removed     the message goes. The first time: one friendly line that deletes itself, nothing else. Again: 10 min, 1 h, 1 day.
Too fast    9 messages in 8 s: a friendly "slow down". Only somebody who keeps going loses messages and gets a short time-out.
Hacked      a scam with a link, or the same link or picture in 3 channels: everything goes, 1 day no chat, a DM on how to get
            the account back, and a card for staff. Staff accounts are watched for this too.
Pings       members who ping the bosses get a short note that points to support.
Learning    a GIF that staff delete (or warn for) is gone for good. "That was wrong" on a log card takes a time-out back
            and allows that GIF again.
Caring      somebody writes that they want to hurt themselves: a kind DM, never a punishment, and staff know.
Discord's own AutoMod blocks slurs and invites before anybody sees them. The bot keeps its rules tidy and logs what it blocks.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import re
import time
from collections import defaultdict, deque

import discord
from discord.ext import commands, tasks

from .. import automod as am, crew, db, timeline, tower as tw, ui
from ..core import channel, guarded, known_guild, log, log_card, log_staff, main_guild_id
from . import hq as hqmod
from .guard import MemberAction, alert_ping, exempt, gs

HANDLE_SECONDS = 60      # one time-out per burst: more from the same member this soon is only deleted
SAME_MOMENT = 30         # small things this close together count once: they haven't read the note yet
NOTE_SECONDS = 14        # a note in chat deletes itself after this
DROP_WORDS = {"abo", "abbo", "ali baba"}        # real names: they blocked people for being called Abood or Ali
FINE_WORDS = ["retard", "retard retard"]        # what an Airbus says out loud when it lands


def signature(m: discord.Message) -> str:
    """What makes two messages 'the same': the text, or the same files (name + size)."""
    text = re.sub(r"\s+", " ", (m.content or "").lower()).strip()
    files = ",".join(sorted(f"{a.filename}:{a.size}" for a in m.attachments))
    return f"{text}|{files}" if len(text) >= 6 or files else ""


def boss(m: discord.Member) -> bool:
    return m.guild_permissions.administrator or m.id == m.guild.owner_id or hqmod.is_boss(m.id)


def starter(m: discord.Message) -> bool:
    """The first message of a forum post (the title counts too, and the whole post goes with it)."""
    return isinstance(m.channel, discord.Thread) and m.channel.id == m.id


def snapshots(m: discord.Message) -> list:
    """What is inside a forwarded message."""
    return list(getattr(m, "message_snapshots", None) or [])


def words_of(m: discord.Message) -> str:
    out = [m.channel.name] if starter(m) else []
    out += [m.content or "", *(s.content or "" for s in snapshots(m))]
    poll = getattr(m, "poll", None)
    if poll:
        out += [str(poll.question or ""), *(str(a.text or "") for a in poll.answers)]
    return "\n".join(x for x in out if x)


def files_of(m: discord.Message) -> list:
    return list(m.attachments) + [a for s in snapshots(m) for a in s.attachments]


def media_of(m: discord.Message, text: str) -> list[tuple[str, str]]:
    """(key, name) of each GIF, sticker and file. A GIF link that loaded also says its title."""
    out = am.gifs_in(text)
    first = out[0][0] if out else ""
    for e in getattr(m, "embeds", None) or []:
        if e.type == "gifv" or any(x in (e.url or "") for x in ("klipy.com", "tenor.com", "giphy.com")):
            out.append((first, f"{e.title or ''} {e.description or ''}".strip()))
    stickers = list(getattr(m, "stickers", None) or []) + [x for s in snapshots(m) for x in getattr(s, "stickers", None) or []]
    out += [(f"sticker:{s.id}", s.name) for s in stickers]
    out += [(am.picture_key(a.size, getattr(a, "width", None), getattr(a, "height", None)), a.filename) for a in files_of(m)]
    return out


def may_judge(bot, uid: int) -> bool:
    """Who can say "that was wrong": Kian, Dalz, a Senior or Head, and everybody who can time people out."""
    s = crew.get(uid)
    g = bot.get_guild(bot.guild_id)
    m = g.get_member(uid) if g else None
    return hqmod.is_boss(uid) or bool(s and s.status == "active" and s.level >= crew.LEVEL["senior"]) \
        or bool(m and m.guild_permissions.moderate_members)


class WrongButton(discord.ui.DynamicItem[discord.ui.Button], template=r"asbot:am:(?P<act>wrong|allow):(?P<n>\d+)"):
    """On the log card: take a removal back, or allow a GIF again."""

    def __init__(self, act: str, n: int):
        super().__init__(discord.ui.Button(label="That was wrong" if act == "wrong" else "Allow this GIF",
                                           style=discord.ButtonStyle.secondary, custom_id=f"asbot:am:{act}:{n}"))
        self.act, self.n = act, n

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["act"], int(match["n"]))

    async def callback(self, it: discord.Interaction):
        if not may_judge(it.client, it.user.id):
            return await it.response.send_message("A Senior or Head can do this.", ephemeral=True)
        await it.response.defer(ephemeral=True, thinking=True)
        cog: AutoMod = it.client.get_cog("AutoMod")
        said = await (cog.take_back(self.n, it.user) if self.act == "wrong" else cog.allow(self.n, it.user))
        await it.followup.send(said, ephemeral=True)
        try:
            await it.message.edit(view=None)
        except discord.HTTPException:
            pass


def one_button(act: str, n: int) -> discord.ui.View:
    v = discord.ui.View(timeout=None)
    v.add_item(WrongButton(act, n))
    return v


def member_buttons(uid: int) -> discord.ui.View:
    v = discord.ui.View(timeout=None)
    v.add_item(MemberAction("untime", uid))
    v.add_item(MemberAction("ban", uid))
    return v


class AutoMod(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        am.tables()
        self.history: dict[int, deque] = defaultdict(lambda: deque(maxlen=30))   # user -> (time, message, signature)
        self.warned: dict[int, float] = {}                        # user -> last "slow down"
        self.noted: dict[int, float] = {}                         # user -> last note in chat
        self.pings: dict[int, deque] = defaultdict(deque)         # user -> staff pings in 30 min
        self.nudged: dict[int, float] = {}
        self.blocks: dict[int, deque] = defaultdict(deque)        # user -> blocked by Discord
        self.staff_seen: dict[tuple[int, int], float] = {}        # (channel, staff id) -> last message
        self.handling: dict[tuple[int, str], float] = {}          # (user, "stop"|"hacked"|"small") -> when it started
        self.rule_names: dict[int, str] = {}
        self.tidied = False
        self.tick.start()

    def cog_unload(self):
        self.tick.cancel()

    @tasks.loop(minutes=10)
    @guarded
    async def tick(self):
        """Forget what is old, so the memory stays small."""
        now = time.time()
        for d in (self.history, self.pings, self.blocks):
            for k in [k for k, q in d.items() if not q or now - (q[-1][0] if isinstance(q[-1], tuple) else q[-1]) > 3600]:
                d.pop(k, None)
        for d in (self.staff_seen, self.handling, self.warned, self.noted, self.nudged):
            for k in [k for k, t in d.items() if now - t > 3600]:
                d.pop(k, None)

    @tick.before_loop
    async def _wait(self):
        await self.bot.wait_until_ready()

    # ---------------------------------------------------------------- every message
    @commands.Cog.listener()
    async def on_message(self, m: discord.Message):
        if m.guild and not m.author.bot and not m.webhook_id and known_guild(m.guild) and isinstance(m.author, discord.Member):
            await self.check(m)

    @commands.Cog.listener()
    async def on_message_edit(self, before: discord.Message, after: discord.Message):
        if not after.guild or after.author.bot or not known_guild(after.guild) or not isinstance(after.author, discord.Member):
            return
        if before.content != after.content or len(before.embeds) != len(after.embeds):     # changed, or its GIF loaded
            await self.check(after, edited=True)

    async def check(self, m: discord.Message, edited: bool = False) -> None:
        pot = channel(m.guild, "honeypot")
        if pot is not None and m.channel.id == pot.id:
            return                          # the trap channel has its own answer: they are out (cogs/tower.py)
        staff = exempt(m.author)
        if staff and not edited:
            self.staff_seen[(m.channel.id, m.author.id)] = time.time()
        if staff and boss(m.author):
            return
        everyone = m.channel.permissions_for(m.author).mention_everyone
        text = words_of(m)
        if staff:                           # only what a hacked account does
            scam = am.scam_reason(text, everyone)
            if scam and scam[1]:
                await self.hacked(m, scam[0], [m])
            return
        if m.guild.id == main_guild_id():
            hit = am.judge(text, media_of(m, text), [a.filename for a in files_of(m)], everyone=everyone,
                           new=self.is_new(m.author), invites_ok=self.invites_ok(m))
        else:                               # Staff HQ: proof gets pasted there, so only scams count
            hit = am.link_hit(text, everyone=everyone, invites_ok=True)
            hit = hit if hit and hit.rule == "scam" else None
        if hit and hit.hacked:
            return await self.hacked(m, hit.word, [m])
        if hit:
            return await self.act(m, hit)
        if edited or await self.too_much(m):
            return
        await self.check_pings(m)
        await self.care(m, text)

    @staticmethod
    def is_new(u: discord.Member) -> bool:
        joined = getattr(u, "joined_at", None)
        return joined is not None and (discord.utils.utcnow() - joined).total_seconds() < 86400

    @staticmethod
    def invites_ok(m: discord.Message) -> bool:
        spots = {ch.id for ch in (channel(m.guild, k) for k in am.conf()["invites"]["free_channels"]) if ch}
        return m.channel.id in spots or getattr(m.channel, "parent_id", None) in spots

    # ---------------------------------------------------------------- too fast, or the same thing again
    async def too_much(self, m: discord.Message) -> bool:
        """True = this message was handled."""
        s, now = am.conf()["spam"], time.time()
        h, sig = self.history[m.author.id], signature(m)
        h.append((now, m, sig))
        same = [x for x in h if sig and x[2] == sig and now - x[0] <= 120]
        hosts = [am.host_of(x) for x in am.URL.findall(m.content or "")]
        odd_link = any(not am.on(x, am.conf()["links"]["known"]) and not am.official(x) for x in hosts)
        spread = len({x[1].channel.id for x in same})
        if spread >= s["channels"]:
            joined = getattr(m.author, "joined_at", None)
            regular = joined is not None and (discord.utils.utcnow() - joined).days >= 14
            msgs = [x[1] for x in same]
            # a hacked account blasts a link or a picture everywhere. Somebody we know who shows one livery in 3 places is fine.
            if odd_link or m.attachments and spread >= s["channels"] + (1 if regular else 0):
                await self.hacked(m, f"the same message in {spread} channels", msgs)
                return True
            if not m.attachments:
                return await self.slow_down(m, "the same message in many channels", msgs[1:], "One channel is enough, people will see it.")
        pinged = len({u.id for u in m.mentions if u.id != m.author.id} | {r.id for r in m.role_mentions})
        if pinged >= s["mentions"]:
            await self.stop(m.author, f"pinged {pinged} people at once", [m])
            return True
        n, secs = s["repeats_loud"] if hosts or m.attachments else s["repeats"]
        again = [x[1] for x in same if now - x[0] <= secs]
        if len(again) >= n:
            return await self.slow_down(m, f"the same message {len(again)} times", again[1:], "We saw it, no need to send it again.")
        for n, secs in (s["burst"], s["stream"]):
            burst = [x[1] for x in h if now - x[0] <= secs]
            if len(burst) >= n:
                return await self.slow_down(m, f"{len(burst)} messages in {secs} seconds", burst, "Easy, that's a lot at once. Slow down a little.",
                                            keep=True)
        return False

    async def slow_down(self, m: discord.Message, why: str, extra: list, line: str, keep: bool = False) -> bool:
        """The first time is only a friendly line (`keep` = and nothing is deleted). Somebody who keeps going within
        10 minutes: the burst goes, and a short time-out."""
        uid, now = m.author.id, time.time()
        if now - self.warned.get(uid, 0) > 600:
            self.warned[uid] = now
            self.history.pop(uid, None)           # the count starts again after the note
            if not keep:
                await self.remove(extra)
            await self.note(m, line)
        else:
            await self.stop(m.author, why, extra or [m])
        return True

    # ---------------------------------------------------------------- what happens then
    async def remove(self, msgs: list[discord.Message]) -> None:
        by_channel: dict[int, list[discord.Message]] = defaultdict(list)
        for x in msgs:
            by_channel[x.channel.id].append(x)
        for batch in by_channel.values():
            try:
                if len(batch) == 1:
                    await (batch[0].channel if starter(batch[0]) else batch[0]).delete()
                else:
                    await batch[0].channel.delete_messages(batch)
            except discord.HTTPException:
                pass

    async def note(self, m: discord.Message, line: str) -> None:
        """One line in the chat for this person. It deletes itself, and there is never a pile of them."""
        now = time.time()
        if now - self.noted.get(m.author.id, 0) < 10:
            return
        self.noted[m.author.id] = now
        try:
            if starter(m):                        # their post is gone, so the note can only be a DM
                await m.author.send(embed=ui.card("Your post was removed", line))
            else:
                await m.channel.send(f"{m.author.mention} {line}", delete_after=NOTE_SECONDS,
                                     allowed_mentions=discord.AllowedMentions(users=[m.author]))
        except discord.HTTPException:
            pass

    def busy(self, member: discord.Member, *kinds: str) -> bool:
        """Already timed out, or one of `kinds` is being handled for them: the caller only deletes.
        Otherwise marks kinds[0]. No await in here, so hits that land together can't each start one."""
        now = time.time()
        if (isinstance(member, discord.Member) and member.is_timed_out()) or \
                any(now - self.handling.get((member.id, k), 0) < (SAME_MOMENT if k == "small" else HANDLE_SECONDS) for k in kinds):
            return True
        self.handling[(member.id, kinds[0])] = now
        return False

    async def act(self, m: discord.Message, hit: am.Hit) -> None:
        """Something that isn't allowed: the message goes. What it costs depends on what it was, and how often."""
        member, (why, line) = m.author, am.WHY[hit.rule]
        said = (words_of(m) or ", ".join(a.filename for a in files_of(m)) or "(a sticker)")[:300].replace("\n", "\n> ")
        if self.busy(member, hit.level, "stop", "hacked"):
            return await self.remove([m])
        free = hit.rule in am.NEVER_COUNTS
        minutes, nth = (0, 1) if free else am.price(member.id, hit.level, db.now())
        hid = am.save(member.id, m.guild.id, hit, minutes, db.now())
        await self.remove([m])
        if minutes:
            what = await self.time_out(member, minutes, why, line)
        else:
            await self.note(m, line)
            what = "Only a note." if free else "Only a note, it was the first time."
        timeline.add(member.id, "auto", f"Removed a message: {why}" + (f", no chat for {am.long_text(minutes)}" if minutes else ""))
        await log_staff(m.guild, "", kind="Moderation", view=one_button("wrong", hid), embed=log_card(
            "The bot removed a message", f"{member.mention} in {m.channel.mention}\n**{why}**" + (f" (`{hit.word}`)" if hit.word else "")
                                         + f"\n> {said}\n{what}", tone="wait", user=member))
        if minutes and (hit.level == "severe" or nth >= (4 if hit.level == "small" else 2)):
            await self.tell_staff(m.guild, member, why if nth == 1 else f"{why}, time {nth}", minutes, said)

    async def time_out(self, member: discord.Member, minutes: int, reason: str, line: str) -> str:
        """No chat for a while, and a DM that says why. Returns what happened, for the log."""
        note = ""
        try:
            await member.timeout(dt.timedelta(minutes=minutes), reason=f"Auto: {reason}"[:500])
        except discord.HTTPException:
            note = " (that didn't work: their role is above mine)"
        sup = channel(member.guild, "support")
        try:
            await member.send(embed=ui.card(f"You can't chat for {am.long_text(minutes)}", f"**Why:** {reason}\n{line}" + (
                f"\n\nDid the bot get it wrong? Open a ticket in {sup.mention}." if sup else ""), tone="wait"))
        except discord.HTTPException:
            pass
        tw.note_noise(time.time())   # counted on the safety desk's card, no card of its own
        return f"No chat for **{am.long_text(minutes)}**{note}."

    async def stop(self, member: discord.Member, reason: str, msgs: list[discord.Message]) -> None:
        """Spam that went on after the note: 10 min, 1 h, 1 day."""
        if self.busy(member, "stop", "hacked"):
            return await self.remove(msgs)
        self.history.pop(member.id, None)   # before any await: messages arriving meanwhile start a fresh count
        minutes, nth = am.price(member.id, "spam", db.now())
        hid = am.save(member.id, member.guild.id, am.Hit("spam", "spam"), minutes, db.now())
        await self.remove(msgs)
        what = await self.time_out(member, minutes, reason[0].upper() + reason[1:], "Please slow down a little.")
        where = f" in {msgs[0].channel.mention}" if msgs else ""
        evidence = f"\n> {(msgs[0].content or '(files)')[:300]}" if msgs else ""
        timeline.add(member.id, "auto", f"No chat for {am.long_text(minutes)}: {reason}")
        await log_staff(member.guild, "", kind="Moderation", view=one_button("wrong", hid), embed=log_card(
            "The bot gave a time-out", f"{member.mention}{where}: {reason}{evidence}\n{what}"
                                       + (f"\nNumber {nth} in 24 hours." if nth >= 2 else ""), tone="wait", user=member))

    async def tell_staff(self, g: discord.Guild, member: discord.Member, summary: str, minutes: int, said: str) -> None:
        """Somebody who keeps going, or something really bad: a card at the safety desk, so a person decides."""
        guard = self.bot.get_cog("Guard")
        if guard and await guard.tower("trouble", g, member.id, f"{member.mention}: {summary}", "The bot did this: message deleted, "
                                       f"no chat for {am.long_text(minutes)}", {"timeout": True, "evidence": said[:500]}):
            return
        text, mentions = alert_ping(g)
        await log_staff(g, text, kind="Security", allowed_mentions=mentions, view=member_buttons(member.id), embed=log_card(
            "Somebody keeps breaking the rules", f"{member.mention}: {summary}\n> {said}\nNo chat for **{am.long_text(minutes)}**.",
            tone="bad", user=member))

    async def hacked(self, m: discord.Message, reason: str, msgs: list[discord.Message]) -> None:
        member, guard = m.author, self.bot.get_cog("Guard")
        if self.busy(member, "hacked"):   # the same scam in 8 channels = one alert, not 8
            return await self.remove(msgs)
        self.history.pop(member.id, None)
        am.save(member.id, member.guild.id, am.Hit("scam", "severe", reason), 1440, db.now())
        await self.remove(msgs)
        note = ""
        try:
            await member.timeout(dt.timedelta(hours=24), reason=f"Auto: looks hacked ({reason})")
        except discord.HTTPException:
            note = "\nCouldn't time them out: their role is above mine."
        sup = channel(member.guild, "support")
        seat = crew.get(member.id)
        ours = bool(seat and seat.status in ("active", "paused"))           # (one of us gets a message with "Write my side")
        try:
            if not ours:
                await member.send(embed=log_card(
                    "Your account may be hacked",
                    f"Your account just posted {reason} in **{member.guild.name}**, so you can't chat for 24 hours. "
                    "That stops it from spreading.\n\n1. Change your Discord password (this logs out every device)\n"
                    "2. Turn on two-factor authentication\n3. Look at Settings, Authorized Apps, and remove what you don't know\n\n"
                    "Is it safe again, or did the bot get it wrong? Open a ticket in " + (sup.mention if sup else "#support") + ".",
                    tone="bad"))
        except discord.HTTPException:
            note += "\nCouldn't DM them."
        sample = (msgs[0].content or "(files only)")[:500]
        timeline.add(member.id, "auto", f"Looked hacked, no chat for 24 hours: {reason}")
        timed = not note.startswith("\nCouldn't time")
        info = {"timeout": timed, "evidence": sample}
        if ours and guard and await guard.staff_account(member.guild, member.id, f"posted {reason}",
                                                        "no chat for 24 hours" if timed else "nothing, it couldn't", info):
            return
        if guard and await guard.tower("hacked", member.guild, member.id, f"{member.mention}: {reason}",
                                       f"The bot did this: {len(msgs)} message{'' if len(msgs) == 1 else 's'} deleted"
                                       + (", no chat for 24 hours" if timed else ""), info):
            return
        text, mentions = alert_ping(member.guild)
        await log_staff(member.guild, text, kind="Security", allowed_mentions=mentions, view=member_buttons(member.id), embed=log_card(
            "Hacked account or scammer", f"{member.mention}: {reason}\n> {sample}\n"
                                         f"Deleted **{len(msgs)}** message(s), timed out **24 h**, sent them how to secure it.{note}",
            tone="bad", user=member))

    # ---------------------------------------------------------------- learning
    async def learn_from(self, g: discord.Guild, text: str, author_id: int, by: int) -> None:
        """Staff deleted this message: its GIF is gone for good. (cogs/modlog.py knows who deleted what.)"""
        for key, name in am.gifs_in(text)[:3]:
            if am.known(key) is not None:
                continue
            n = am.learn(key, False, by)
            await log_staff(g, "", kind="Moderation", view=one_button("allow", n), embed=log_card(
                "The bot removes this GIF from now on", f"<@{by}> deleted it from <@{author_id}>, so it can't come back.\n> {name[:150]}",
                tone="neutral"))

    async def allow(self, n: int, by: discord.abc.User) -> str:
        row = db.one("SELECT key FROM automod_media WHERE rowid=?", n)
        if row is None:
            return "That one is gone already."
        am.learn(row["key"], True, by.id)
        return "Done. Everybody can send it again."

    async def take_back(self, hit_id: int, by: discord.abc.User) -> str:
        r = am.wrong(hit_id, by.id)
        if r is None:
            return "Somebody did that already."
        g = self.bot.get_guild(r["guild_id"] or main_guild_id())
        m = g.get_member(r["user_id"]) if g else None
        freed = False
        if m is not None and r["minutes"] and m.is_timed_out():
            try:
                await m.timeout(None, reason=f"The bot got it wrong, says {by}")
                freed = True
                await m.send(embed=ui.card("That was our mistake", "The bot got it wrong. You can chat again, and it doesn't count.",
                                           tone="good"))
            except discord.HTTPException:
                pass
        chat = " They can chat again." if freed else ""
        if g:
            await log_staff(g, f"The bot got it wrong with <@{r['user_id']}>\n<@{by.id}> took it back.{chat}", kind="Moderation")
        return f"Done. It doesn't count for them any more.{chat}" + (" That picture is allowed from now on." if r["media"] else "")

    # ---------------------------------------------------------------- pings, and people who need somebody
    async def check_pings(self, m: discord.Message) -> None:
        names = set(gs()["protect_pings"])
        if not names or not (m.mentions or m.role_mentions):
            return
        reply_to = m.reference.resolved.author.id if m.reference and isinstance(m.reference.resolved, discord.Message) else None
        explicit = {int(x) for x in re.findall(r"<@!?(\d+)>", m.content)}
        now = time.time()

        def protected(mem) -> bool:
            return isinstance(mem, discord.Member) and any(r.name in names for r in mem.roles) \
                and mem.id != reply_to and now - self.staff_seen.get((m.channel.id, mem.id), 0) > 600

        if not any(protected(u) for u in m.mentions if u.id in explicit) and not any(r.name in names for r in m.role_mentions):
            return
        dq = self.pings[m.author.id]
        while dq and now - dq[0] > 1800:
            dq.popleft()
        dq.append(now)
        if len(dq) >= am.conf()["spam"]["staff_pings"]:
            dq.clear()
            return await self.stop(m.author, "kept pinging staff", [])
        if now - self.nudged.get(m.author.id, 0) > 1800:
            self.nudged[m.author.id] = now
            sup = channel(m.guild, "support")
            try:
                await m.reply(f"Need help? A ticket in {sup.mention if sup else '#support'} is faster than a ping.",
                              delete_after=20, mention_author=False)
            except discord.HTTPException:
                pass

    async def care(self, m: discord.Message, text: str) -> None:
        if m.guild.id != main_guild_id():
            return
        uid, now = m.author.id, db.now()
        if am.needs_care(text) and now - float(db.kv_get(f"care:{uid}") or 0) > 7 * 86400:
            db.kv_set(f"care:{uid}", now)
            try:
                await m.author.send(embed=ui.card(
                    "Hey, are you okay?", "The bot read something in your message that sounds hard. You are not in trouble.\n\n"
                    "Please talk to somebody you trust today, like a parent, a teacher or a friend.\n"
                    "You can also talk to somebody for free: https://findahelpline.com\n\n"
                    "Are you in danger right now? Call your emergency number."))
            except discord.HTTPException:
                pass
            await log_staff(m.guild, "", kind="Moderation", embed=log_card(
                "Somebody may not be okay", f"{m.author.mention} in {m.channel.mention}\n[Their message]({m.jump_url})\n"
                "The bot sent them a kind message with a help line. Please be nice to them.", tone="wait", user=m.author))
        age = am.too_young(text)
        if age and not db.kv_get(f"young:{uid}"):
            db.kv_set(f"young:{uid}", now)
            await log_staff(m.guild, "", kind="Moderation", embed=log_card(
                f"Says they are {age}", f"{m.author.mention} in {m.channel.mention}\n[Their message]({m.jump_url})\n"
                "Discord is for 13 and older. It can be a joke, so the bot did nothing.", tone="neutral", user=m.author))

    # ---------------------------------------------------------------- Discord's own AutoMod
    @commands.Cog.listener()
    async def on_automod_action(self, ex: discord.AutoModAction):
        if ex.action.type != discord.AutoModRuleActionType.block_message:
            return
        g = self.bot.get_guild(ex.guild_id)
        member = (ex.member or g.get_member(ex.user_id)) if g and known_guild(g) else None
        if not member:
            return
        where = f" in <#{ex.channel_id}>" if ex.channel_id else ""
        word = f" (`{ex.matched_keyword}`)" if ex.matched_keyword else ""
        await log_staff(g, "", kind="Moderation", embed=log_card(
            "Discord blocked a message", f"{member.mention}{where}\n**{self.rule_names.get(ex.rule_id, 'AutoMod')}**{word}\n"
                                         f"> {(ex.content or '(hidden)')[:300]}\nNobody saw it.", tone="neutral", user=member))
        if exempt(member):
            return
        now, dq = time.time(), self.blocks[member.id]
        while dq and now - dq[0] > 600:
            dq.popleft()
        dq.append(now)
        if len(dq) >= 3:
            dq.clear()
            await self.stop(member, "3 blocked messages in 10 minutes", [])

    @commands.Cog.listener()
    async def on_ready(self):
        g = self.bot.get_guild(main_guild_id())
        if g is None or self.tidied:
            return
        self.tidied = True
        await asyncio.sleep(20)                 # after the busy first seconds of a start
        await self.tidy_rules(g)

    async def tidy_rules(self, g: discord.Guild) -> list[str]:
        """Discord's rules: no real names in the word list, landing call-outs are fine, and no alerts to a channel that is
        gone (the bot logs every block itself). Changes nothing when it is tidy already."""
        T, A = discord.AutoModRuleTriggerType, discord.AutoModRuleActionType
        done = []
        try:
            rules = await g.fetch_automod_rules()
        except discord.HTTPException as e:
            log.warning("automod rules: %s", e)
            return done
        for r in rules:
            self.rule_names[r.id] = r.name
            t, new = r.trigger, {}
            dead = [a for a in r.actions if a.type == A.send_alert_message and g.get_channel(a.channel_id) is None]
            if dead:
                new["actions"] = [a for a in r.actions if a not in dead]
            if t.type in (T.keyword, T.member_profile):
                words = [w for w in t.keyword_filter if w.strip("* ").lower() not in DROP_WORDS]
                if words != t.keyword_filter:
                    new["trigger"] = discord.AutoModTrigger(type=t.type, keyword_filter=words, regex_patterns=t.regex_patterns,
                                                            allow_list=t.allow_list)
            elif t.type == T.keyword_preset and not set(FINE_WORDS) <= set(t.allow_list):
                new["trigger"] = discord.AutoModTrigger(type=t.type, presets=t.presets, allow_list=[*t.allow_list, *FINE_WORDS])
            if not new:
                continue
            try:
                await r.edit(**new, reason="Automod: tidy rules")
                done.append(r.name)
            except discord.HTTPException as e:
                log.warning("automod rule %s: %s", r.name, e)
        if done:
            await log_staff(g, "Discord's own AutoMod is tidy again\n" + "\n".join(done), kind="Moderation")
        return done


async def setup(bot):
    bot.add_dynamic_items(WrongButton)
    await bot.add_cog(AutoMod(bot))
