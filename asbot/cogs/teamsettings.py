"""Team Settings (Staff HQ v4), the Discord side. Rules + tables: asbot/teamset.py.

A private-server-style settings panel for each team. The Head (or the Ops Manager / Kian) changes the numbers
inside Kian's limits; Supervisors can look. Opened from:
- /team-settings (HQ only), the Team Settings button on the team's -leads guide card, and the Mentor's Head walkthrough.
Weekly numbers start next Monday (posted in #staff-news that day); everything else applies at once.
Every change: logged (Records > Team settings), a line in #management, and /undo for 7 days.

Also here: the chat counter (seated staff chatting in the main server's public channels; 1 per 2 minutes,
a deleted message is taken off again).
"""
from __future__ import annotations

import logging

import discord
from discord import app_commands
from discord.ext import commands, tasks

from .. import cards, crew, db, records, teamset
from ..core import channel, guarded
from . import hq as hqmod

log = logging.getLogger(__name__)
NONE = discord.AllowedMentions.none()
EDIT = {"training": "Training plan", "quiz": "Team quiz", "promo": "Promotion", "hiring": "Hiring questions",
        "chapter": "Team chapter (handbook)", "welcome": "Welcome line (Mentor DM)"}


def team_name(team: str) -> str:
    return hqmod.teams().get(team, team.upper())


def monday_text(week: str) -> str:
    a, _ = crew.week_bounds(week)
    return f"<t:{int(a)}:D>"


def week_lines(team: str, now: float | None = None) -> str:
    cur = teamset.week_targets(team, crew.this_week(now or db.now()))
    out = [f"**{cur.get(k, 0)}** {teamset.COUNTERS[k][0].lower()}" + (" (days they did real work)" if k == "active_days" else "")
           for k in teamset.COUNTERS if team in teamset.COUNTERS[k][2] and (cur.get(k) or k == "active_days")]
    pend = teamset.pending_week(team, now)
    if pend:
        diff = [f"{teamset.COUNTERS[k][0].lower()} {cur.get(k, 0)} → {v}" for k, v in pend[1].items()
                if cur.get(k, 0) != v and k in teamset.COUNTERS]
        diff += [f"{teamset.COUNTERS[k][0].lower()} off" for k in cur if k not in pend[1] and k in teamset.COUNTERS]
        if diff:
            out.append(f"From {monday_text(pend[0])}: " + ", ".join(diff))
    return "\n".join(out)


def other_lines(team: str) -> list[tuple[str, str]]:
    """The rest of the card, in full sentences (tester 2026-12-10: "shadow 2 · solo 3 · no quiz" confused a new Head)."""
    t, q, p = teamset.get(team, "training"), teamset.get(team, "quiz"), teamset.get(team, "promo")
    h, ch, w = teamset.get(team, "hiring"), teamset.get(team, "chapter"), teamset.get(team, "welcome")
    nq, steps, words = len(q.get("questions") or []), len(t.get("steps") or []), teamset.words(ch)
    train = [f"A new Trainee has **{t['days']} days** to finish.",
             "A buddy (an experienced teammate) trains them:",
             f"**Step 1.** The Trainee watches the buddy work, **{t['shadow']}** time{'s' if t['shadow'] != 1 else ''}.",
             f"**Step 2.** The Trainee does the work alone, **{t['solo']}** time{'s' if t['solo'] != 1 else ''}. "
             "The buddy checks each one."]
    if steps:
        train.append(f"Your team added **{steps}** step{'s' if steps != 1 else ''} of its own.")
    train.append(f"Quiz: **{nq}** question{'s' if nq != 1 else ''}, pass at **{q.get('pass', 80)}%**." if nq
                 else "No quiz yet. You can write one below.")
    return [("Training a new Trainee", "\n".join(train)),
            ("From Junior to Senior", f"After **{p['senior_green']}** green weeks.\n"
                                      "A green week = the person reached every weekly number above."),
            ("Hiring questions", f"Applicants answer **{len(h['questions'])}** questions you wrote."
             if h and h.get("questions") else "Applicants answer the bot's standard questions. You can write your own below."),
            ("Your team's own words",
             ("Handbook page: **written** (" + str(words) + " words)." if words else "Handbook page: **not written yet**.")
             + "\n" + ("Welcome line for new hires: **written**." if w else "Welcome line for new hires: **not written yet**."))]


def panel(uid: int, team: str, note: str | None = None) -> cards.CardView:
    boss = hqmod.is_boss(uid)
    can = teamset.may_edit(uid, team, boss)
    lock = [teamset.SECTIONS[k] for k in teamset.SECTIONS if teamset.locked(team, k)]
    parts = [cards.title(f"Team Settings · {team_name(team)}",
                         "The rules for your team. " + ("Change them with the two menus at the bottom."
                                                         if can else "Your Head sets them.")), cards.divider(),
             cards.section("What each person does every week", week_lines(team))]
    for h, b in other_lines(team):
        parts += [cards.divider(), cards.section(h, b)]
    if lock:
        parts.append(cards.small("Locked by Kian: " + ", ".join(lock)))
    if can:
        parts.append(cards.row(WeekSelect(team)))
        parts.append(cards.row(EditSelect(team)))
        btns = [HistoryButton(team)]
        if teamset.pending_week(team):
            btns.insert(0, CancelButton(team))
        if boss:
            btns.append(LockButton(team))
        parts.append(cards.row(*btns))
        parts.append(cards.small("A new weekly number starts next Monday. Every other change starts right away. "
                                 "Made a mistake? `/undo` works for 7 days. Kian's limits keep it fair."))
    else:
        parts.append(cards.small("Only your Head can change these."))
    if note:
        parts.insert(2, cards.text(note))
    return cards.CardView(cards.container(*parts), timeout=900)


async def saved(it: discord.Interaction, team: str, key: str, err: str | None) -> None:
    """After a change: log it (Records + /undo + #management) and redraw the panel."""
    if err:
        return await it.response.send_message(err, ephemeral=True)
    h = teamset.history(team, 1)[0]
    line = f"{team_name(team)}: {teamset.describe(h)}"
    records.add("setting", it.user.id, None, {"log_id": h["id"]}, line)
    cog: TeamSettings | None = it.client.get_cog("TeamSettings")
    try:
        await it.response.edit_message(view=panel(it.user.id, team, f"Saved: {teamset.describe(h)}"))
    except discord.HTTPException:
        await it.response.send_message(f"Saved: {teamset.describe(h)}", ephemeral=True)
    finally:   # answer first (3 s limit), then the slow channel post; it is logged even if the answer failed
        if cog:
            await cog.tell_management(f"**Team Settings changed**\n{line}\nBy <@{it.user.id}>\n"
                                      "-# Wrong? `/undo` puts it back, for 7 days.")


def _guard(it: discord.Interaction, team: str) -> str | None:
    if not teamset.may_edit(it.user.id, team, hqmod.is_boss(it.user.id)):
        return "Only the Head of this team, the Ops Manager or Kian can change it."
    return None


# ---------------- weekly numbers ----------------
class WeekSelect(discord.ui.Select):
    def __init__(self, team: str):
        cur = teamset.pending_week(team)
        cur = cur[1] if cur else teamset.week_targets(team, crew.this_week())
        opts = []
        for k, (label, hint, teams) in teamset.COUNTERS.items():
            if team in teams:
                lo, hi = teamset.bounds(k if k in ("active_days", "chats") else "other")
                opts.append(discord.SelectOption(label=f"{label}: {cur.get(k, 0)}", value=k,
                                                 description=f"{hint} ({lo}-{hi})"[:100]))
        super().__init__(placeholder="Change a weekly number", options=opts)
        self.team = team

    async def callback(self, it: discord.Interaction):
        err = _guard(it, self.team)
        if err:
            return await it.response.send_message(err, ephemeral=True)
        await it.response.send_modal(WeekModal(self.team, self.values[0]))


class WeekModal(discord.ui.Modal):
    def __init__(self, team: str, key: str):
        super().__init__(title=f"{team_name(team)} · weekly number")
        self.team, self.key = team, key
        lo, hi = teamset.bounds(key if key in ("active_days", "chats") else "other")
        pend = teamset.pending_week(team)
        cur = (pend[1] if pend else teamset.week_targets(team, crew.this_week())).get(key, 0)
        self.n = discord.ui.TextInput(label=f"{teamset.COUNTERS[key][0]} ({lo}-{hi}, 0 = off)"[:45],
                                      default=str(cur), max_length=3)
        self.add_item(self.n)

    async def on_submit(self, it: discord.Interaction):
        try:
            v = int(str(self.n.value).strip())
        except ValueError:
            return await it.response.send_message("Type a number.", ephemeral=True)
        await saved(it, self.team, "week", _guard(it, self.team) or
                    teamset.set_week_value(self.team, self.key, v, it.user.id))


class CancelButton(discord.ui.Button):
    def __init__(self, team: str):
        super().__init__(label="Cancel next week's change", style=discord.ButtonStyle.secondary)
        self.team = team

    async def callback(self, it: discord.Interaction):
        err = _guard(it, self.team)
        if err:
            return await it.response.send_message(err, ephemeral=True)
        teamset.cancel_pending_week(self.team, it.user.id)
        await it.response.edit_message(view=panel(it.user.id, self.team, "Next week's change is cancelled."))


class HistoryButton(discord.ui.Button):
    def __init__(self, team: str):
        super().__init__(label="History", style=discord.ButtonStyle.secondary)
        self.team = team

    async def callback(self, it: discord.Interaction):
        rows = teamset.history(self.team, 10)
        body = "\n".join(f"**<t:{int(r['at'])}:d>** {teamset.describe(r)}\n-# By <@{r['by_id']}>"
                         + (". Undone later." if r["undone"] else "") for r in rows) or "No changes yet."
        await it.response.send_message(f"**{team_name(self.team)}: the last changes**\n{body}"[:2000], ephemeral=True,
                                       allowed_mentions=NONE)


class LockButton(discord.ui.Button):
    def __init__(self, team: str):
        super().__init__(label="Lock / unlock", style=discord.ButtonStyle.danger)
        self.team = team

    async def callback(self, it: discord.Interaction):
        if not hqmod.is_boss(it.user.id):
            return await it.response.send_message("Only Kian locks settings.", ephemeral=True)
        v = discord.ui.View(timeout=300)
        v.add_item(LockSelect(self.team))
        await it.response.send_message("Pick what to lock or unlock. A locked setting can't be changed by the Head.",
                                       view=v, ephemeral=True)


class LockSelect(discord.ui.Select):
    def __init__(self, team: str):
        super().__init__(placeholder="Lock or unlock", options=[
            discord.SelectOption(label=f"{'Unlock' if teamset.locked(team, k) else 'Lock'}: {n}", value=k)
            for k, n in teamset.SECTIONS.items()])
        self.team = team

    async def callback(self, it: discord.Interaction):
        if not hqmod.is_boss(it.user.id):
            return await it.response.send_message("Only Kian locks settings.", ephemeral=True)
        k = self.values[0]
        on = not teamset.locked(self.team, k)
        teamset.set_lock(self.team, k, it.user.id, on)
        teamset.log(self.team, k, {"lock": not on}, {"lock": on}, it.user.id)
        await it.response.edit_message(content=f"{teamset.SECTIONS[k]} is now {'locked' if on else 'open'}.",
                                        view=None)


# ---------------- the other sections ----------------
class EditSelect(discord.ui.Select):
    def __init__(self, team: str):
        super().__init__(placeholder="Change something else", options=[
            discord.SelectOption(label=n, value=k) for k, n in EDIT.items()])
        self.team = team

    async def callback(self, it: discord.Interaction):
        err = _guard(it, self.team)
        k = self.values[0]
        if not err and teamset.locked(self.team, k):
            err = "Kian locked this setting."
        if err:
            return await it.response.send_message(err, ephemeral=True)
        await it.response.send_modal({"training": TrainingModal, "quiz": QuizModal, "promo": PromoModal,
                                      "hiring": HiringModal, "chapter": ChapterModal,
                                      "welcome": WelcomeModal}[k](self.team))


def _int(v: str, default: int) -> int:
    try:
        return int(str(v).strip())
    except ValueError:
        return default


class TrainingModal(discord.ui.Modal):
    def __init__(self, team: str):
        super().__init__(title=f"{team_name(team)} · training plan")
        self.team = team
        t = teamset.get(team, "training")
        b = {k: teamset.bounds(x) for k, x in (("days", "training_days"), ("shadow", "shadow"), ("solo", "solo"))}
        self.days = discord.ui.TextInput(label=f"Days to finish ({b['days'][0]}-{b['days'][1]})", default=str(t["days"]),
                                         max_length=2)
        self.shadow = discord.ui.TextInput(label=f"Tasks they watch the buddy do ({b['shadow'][0]}-{b['shadow'][1]})",
                                           default=str(t["shadow"]), max_length=2)
        self.solo = discord.ui.TextInput(label=f"Tasks done alone, checked ({b['solo'][0]}-{b['solo'][1]})",
                                         default=str(t["solo"]), max_length=2)
        self.steps = discord.ui.TextInput(
            label=f"Your own steps (one per line, max {teamset.MAX_STEPS})", style=discord.TextStyle.paragraph,
            required=False, max_length=800, default="\n".join(s.get("text", "") for s in t.get("steps") or []),
            placeholder="Watch the bug-report video\nSit in on one test session")
        for x in (self.days, self.shadow, self.solo, self.steps):
            self.add_item(x)

    async def on_submit(self, it: discord.Interaction):
        steps = [{"text": ln.strip()[:90], "kind": "buddy"} for ln in str(self.steps.value).splitlines() if ln.strip()]
        v = {"days": _int(self.days.value, -1), "shadow": _int(self.shadow.value, -1), "solo": _int(self.solo.value, -1),
             "steps": steps}
        await saved(it, self.team, "training", _guard(it, self.team) or teamset.put(self.team, "training", v,
                                                                                     it.user.id))


def parse_quiz(text: str) -> list[dict]:
    """One question per line: Question | right answer | wrong | wrong (2-4 answers; the bot shuffles them)."""
    import random
    out = []
    for ln in text.splitlines():
        bits = [b.strip() for b in ln.split("|") if b.strip()]
        if len(bits) < 3:
            continue
        q, opts = bits[0], bits[1:5]
        order = list(range(len(opts)))
        random.Random(q).shuffle(order)
        out.append({"q": q[:200], "opts": [opts[i][:80] for i in order], "a": order.index(0)})
    return out


def quiz_text(q: dict) -> str:
    """Back to the typed form (right answer first, the rest as typed): undo parse_quiz's fixed shuffle."""
    import random
    lines = []
    for item in q.get("questions") or []:
        opts = list(item.get("opts") or [])
        order = list(range(len(opts)))
        random.Random(item.get("q", "")).shuffle(order)
        typed = [""] * len(opts)
        for shown, orig in enumerate(order):
            typed[orig] = opts[shown]
        lines.append(" | ".join([item.get("q", "")] + typed))
    return "\n".join(lines)


class QuizModal(discord.ui.Modal):
    def __init__(self, team: str):
        super().__init__(title=f"{team_name(team)} · team quiz")
        self.team = team
        q = teamset.get(team, "quiz")
        lo, hi = teamset.bounds("quiz_pass")
        self.qs = discord.ui.TextInput(
            label="One per line: question | right | wrong | wrong", style=discord.TextStyle.paragraph,
            required=False, max_length=3000, default=quiz_text(q) or None,
            placeholder="Where do bug reports go? | #qa-bugs | #general | DMs")
        self.pas = discord.ui.TextInput(label=f"Pass mark in % ({lo}-{hi})", default=str(q.get("pass", 80)),
                                        max_length=3)
        self.add_item(self.qs)
        self.add_item(self.pas)

    async def on_submit(self, it: discord.Interaction):
        qs = parse_quiz(str(self.qs.value))
        v = {"questions": qs, "pass": _int(self.pas.value, 80)} if qs else None
        await saved(it, self.team, "quiz", _guard(it, self.team) or teamset.put(self.team, "quiz", v, it.user.id))


class PromoModal(discord.ui.Modal):
    def __init__(self, team: str):
        super().__init__(title=f"{team_name(team)} · promotion")
        self.team = team
        lo, hi = teamset.bounds("senior_green")
        self.n = discord.ui.TextInput(label=f"Green weeks for Junior → Senior ({lo}-{hi})",
                                      default=str(teamset.get(team, "promo")["senior_green"]), max_length=2)
        self.add_item(self.n)

    async def on_submit(self, it: discord.Interaction):
        await saved(it, self.team, "promo", _guard(it, self.team) or teamset.put(
            self.team, "promo", {"senior_green": _int(self.n.value, -1)}, it.user.id))


class HiringModal(discord.ui.Modal):
    def __init__(self, team: str):
        super().__init__(title=f"{team_name(team)} · hiring questions")
        self.team = team
        have = (teamset.get(team, "hiring") or {}).get("questions") or []
        self.inputs = []
        for i in range(5):
            x = discord.ui.TextInput(label=f"Question {i + 1} (all empty = the standard ones)"[:45], required=False,
                                     max_length=45, default=have[i]["q"] if i < len(have) else None)
            self.inputs.append(x)
            self.add_item(x)

    async def on_submit(self, it: discord.Interaction):
        qs = [{"q": str(x.value).strip()} for x in self.inputs if str(x.value).strip()]
        await saved(it, self.team, "hiring", _guard(it, self.team) or teamset.put(
            self.team, "hiring", {"questions": qs} if qs else None, it.user.id))


class ChapterModal(discord.ui.Modal):
    def __init__(self, team: str):
        super().__init__(title=f"{team_name(team)} · your words in the handbook")
        self.team = team
        self.t = discord.ui.TextInput(label=f"Max {teamset.CHAPTER_WORDS} words, short lines", required=False,
                                      style=discord.TextStyle.paragraph, max_length=1000,
                                      default=teamset.get(team, "chapter") or None)
        self.add_item(self.t)

    async def on_submit(self, it: discord.Interaction):
        v = str(self.t.value).strip() or None
        await saved(it, self.team, "chapter", _guard(it, self.team) or teamset.put(self.team, "chapter", v, it.user.id))


class WelcomeModal(discord.ui.Modal):
    def __init__(self, team: str):
        super().__init__(title=f"{team_name(team)} · welcome line")
        self.team = team
        self.t = discord.ui.TextInput(label=f"Said to every new hire (max {teamset.WELCOME_WORDS} words)",
                                      required=False, max_length=200, default=teamset.get(team, "welcome") or None)
        self.add_item(self.t)

    async def on_submit(self, it: discord.Interaction):
        v = str(self.t.value).strip() or None
        await saved(it, self.team, "welcome", _guard(it, self.team) or teamset.put(self.team, "welcome", v, it.user.id))


# ---------------- the open button (guide cards, Mentor) ----------------
class OpenSettings(discord.ui.DynamicItem[discord.ui.Button], template=r"asbot:tset:open:(?P<team>[a-z]+)"):
    def __init__(self, team: str):
        super().__init__(discord.ui.Button(label="Team Settings", style=discord.ButtonStyle.primary,
                                           custom_id=f"asbot:tset:open:{team}"))
        self.team = team

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["team"])

    async def callback(self, it: discord.Interaction):
        await open_panel(it, self.team)


def team_for(uid: int) -> str | None:
    s = crew.get(uid)
    return s.team if s and s.status == "active" and s.team in teamset.TEAMS else None


async def open_panel(it: discord.Interaction, team: str | None) -> None:
    team = team or team_for(it.user.id)
    if team not in teamset.TEAMS:
        return await it.response.send_message("Pick a team: `/team-settings team:QA`.", ephemeral=True)
    if not teamset.may_view(it.user.id, team, hqmod.is_boss(it.user.id)):
        return await it.response.send_message("Team Settings are for that team's Head and Supervisors.",
                                              ephemeral=True)
    await it.response.send_message(view=panel(it.user.id, team), ephemeral=True)


def news_card(team: str, week: str) -> cards.CardView:
    return cards.CardView(cards.container(
        cards.title(f"{team_name(team)}: new weekly goals", f"From today ({monday_text(week)}), set by your Head."),
        cards.divider(), cards.text(week_lines(team)),
        cards.small(hqmod.hq_links("See where you stand on My Desk in {#duty_board}."))))


class TeamSettings(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.monday.start()

    def cog_unload(self):
        self.monday.cancel()

    def hq(self) -> discord.Guild | None:
        gid = hqmod.conf().get("guild_id")
        return self.bot.get_guild(int(gid)) if gid else None

    async def tell_management(self, text: str) -> None:
        g = self.hq()
        ch = channel(g, "management") if g else None
        if ch:
            try:
                await ch.send(text, allowed_mentions=NONE)
            except discord.HTTPException as e:
                log.warning("tset mgmt: %s", e)

    @app_commands.command(name="team-settings", description="Your team's weekly goals, training, quiz and more")
    @app_commands.choices(team=[app_commands.Choice(name=n, value=k) for k, n in
                                (("qa", "QA"), ("support", "Support"), ("media", "Media"))])
    async def cmd(self, it: discord.Interaction, team: app_commands.Choice[str] | None = None):
        await open_panel(it, team.value if team else None)

    # ---- Monday: new weekly goals go out in #staff-news ----
    @tasks.loop(minutes=15)
    @guarded
    async def monday(self):
        await self.post_news()

    @monday.before_loop
    async def _wait(self):
        await self.bot.wait_until_ready()

    async def post_news(self, now: float | None = None) -> int:
        g = self.hq()
        ch = channel(g, "crew_notices") if g else None
        n = 0
        for r in teamset.due_announcements(now):
            if ch:
                try:
                    await ch.send(view=news_card(r["team"], r["week_from"]), allowed_mentions=NONE)
                except discord.HTTPException as e:
                    log.warning("tset news: %s", e)
                    continue
            teamset.mark_announced(r["team"], r["week_from"])
            n += 1
        return n

    # ---- the chat counter ----
    def is_main(self, guild: discord.Guild | None) -> bool:
        return guild is not None and guild.id == getattr(self.bot, "guild_id", None)

    @commands.Cog.listener()
    async def on_message(self, m: discord.Message):
        if m.author.bot or not self.is_main(m.guild) or m.type not in (discord.MessageType.default,
                                                                        discord.MessageType.reply):
            return
        s = crew.get(m.author.id)
        if not (s and s.status == "active"):
            return
        ch = m.channel.parent if isinstance(m.channel, discord.Thread) else m.channel
        try:
            if ch is None or not ch.permissions_for(m.guild.default_role).view_channel:
                return                       # public channels only (staff rooms don't count)
        except Exception:  # noqa: BLE001
            return
        teamset.count_chat(m.id, m.author.id, m.channel.id, m.created_at.timestamp())

    @commands.Cog.listener()
    async def on_raw_message_delete(self, p: discord.RawMessageDeleteEvent):
        if p.guild_id == getattr(self.bot, "guild_id", None):
            teamset.uncount_chat(p.message_id)


async def setup(bot):
    gid = hqmod.conf().get("guild_id")
    if not gid:
        return
    bot.add_dynamic_items(OpenSettings)
    await bot.add_cog(TeamSettings(bot), guilds=[discord.Object(int(gid))])
