"""Hiring rounds (Staff HQ, step 6d). Rules: asbot/hiring.py.

Main server: #now-hiring exists only while a round is open (top of AIRPORT SIMULATOR, read-only), one card per round
with Apply / Is this for me? / My application; /application shows your status anywhere.
Staff HQ: /hiring open, then ONE card per round in the team's -leads channel: Review next (blind, one at a time),
Ranking (after the close: Shortlist, Interview, Hire, Not this time), Close now, Answer the rest, ?."""
from __future__ import annotations

import datetime as dt
import json

import discord
from discord import app_commands
from discord.ext import commands, tasks

from .. import cards, crew, db, hiring as hr, ui
from ..core import cfg, channel, guarded, log, main_guild_id, role
from . import hq as hqmod

NONE = discord.AllowedMentions.none()
HIRING_CH = "hiring_channel"          # kv: id of #now-hiring (also skipped by /layout, see layout/sync.py)
TOPIC = "Open staff jobs. Apply with the buttons. This channel goes away when hiring closes."
STAND_IN = "TEST answer. The bot wrote this for a tester who is away. Please treat it like a normal application."


def team_name(team: str) -> str:
    return hqmod.teams().get(team, team)


def hset() -> dict:
    return (cfg().get("hq") or {}).get("hiring") or {}


def today() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")


async def send_private(interaction: discord.Interaction, **kw) -> None:
    """send_message, minus the None values (a None view crashes discord.py's send_message)."""
    await interaction.response.send_message(ephemeral=True, **{k: v for k, v in kw.items() if v is not None})


# ---------------- cards ----------------
def member_card(r) -> discord.Embed:
    t = hr.text(r["team"])
    return ui.card(f"Now hiring: {team_name(r['team'])}", f"**The job:** {t.get('job', '')}\n\n{hset().get('you_get', '')}",
                   fields=[("Seats", str(r["seats"]), True), ("Closes", f"<t:{int(r['closes'])}:R>", True),
                           ("You need", hset().get("needs", "-"), False)], tone="brand")


def member_view(r) -> discord.ui.View:
    v = discord.ui.View(timeout=None)
    v.add_item(ApplyButton(r["id"]))
    v.add_item(InfoButton(r["team"]))
    v.add_item(MineButton())
    return v


def round_card(r) -> cards.CardView:
    """The one card per round in the team's supervisors channel: where it stands + what to press."""
    n = hr.count(r["id"])
    short = hr.count(r["id"], ("short", "interview", "hired"))
    hired = hr.count(r["id"], ("hired",))
    waiting = hr.count(r["id"], hr.LIVE)
    if r["state"] == "open":
        st = f"Open. Closes <t:{int(r['closes'])}:R>."
        how = "**Review next** shows one application at a time, no names. Vote Yes, Maybe or No."
    elif r["state"] == "closed":
        st = ("Closed early (full)" if r["early"] == "full" else "Closed") + \
             f". Everyone gets an answer by <t:{int(hr.answer_by(r))}:D>."
        how = "**Ranking**: shortlist the best (names show then), interview, then Hire or Not this time."
    else:
        st, how = "Done", ""
    nums = (f"Applied: **{n}**" + (f" (the round takes up to **{hr.settings()['cap']}**)" if r["state"] == "open" else "")
            + f"\nPut on the shortlist: **{short}**\nHired: **{hired}** of **{r['seats']}**"
            + f"\nStill waiting for an answer: **{waiting}**")
    parts = [cards.title(f"Hiring · {team_name(r['team'])} · {r['seats']} seat{'s' if r['seats'] != 1 else ''}", st),
             cards.divider(), cards.text(nums)]
    if how:
        parts.append(cards.small(how))
    if r["state"] in ("open", "closed"):
        btns = [RoundButton("review", r["id"])]
        btns += [RoundButton("close", r["id"])] if r["state"] == "open" else \
            [RoundButton("rank", r["id"]), RoundButton("rest", r["id"])]
        parts.append(cards.row(*btns, RoundButton("help", r["id"])))
    return cards.CardView(cards.container(*parts))


def _age(days: int) -> str:
    if days < 60:
        return f"{days} days"
    if days < 730:
        return f"{days // 30} months"
    return f"{days // 365} years"


def glance(f: dict) -> str:
    """The facts next to an application, one per line (a dotted row was hard to read: Kian, 2026-12-10)."""
    bits = [f"Discord account: **{_age(f['account_days'])}** old", f"In this server: **{_age(f['server_days'])}**"]
    if f.get("chat_days") is not None:
        bits.append(f"Chatted on **{min(f['chat_days'], 7)}** of the last 7 days")
    bits += [f"Strikes: **{f['strikes']}**", "Roblox account: linked"]
    return "\n".join(bits)


def quick_read(a, f: dict) -> list[str]:
    """Plain signals a reviewer would spot anyway, up front (✓ good, ! look closer). Never a verdict."""
    out = []
    out.append("✓ Clean record" if not f["strikes"] else f"! {f['strikes']} strike{'s' if f['strikes'] != 1 else ''}")
    cd = f.get("chat_days")
    if cd is not None:
        cd = min(cd, 7)
        out.append(f"✓ Active this week ({cd} of 7 days)" if cd >= 3 else f"! Quiet in chat ({cd} of 7 days)")
    if f["server_days"] < 30:
        out.append(f"! New to the server ({f['server_days']} days)")
    answers = [ans or "" for _q, ans in hr.answers(a)]
    words = [len(x.split()) for x in answers if x]
    short = sum(1 for x in answers if len(x.split()) < 5)
    if short >= 2:
        out.append(f"! {short} very short answers")
    elif words and sum(words) / len(words) >= 25:
        out.append("✓ Detailed answers")
    seen = [x.strip().lower() for x in answers if len(x.strip()) > 15]
    if len(seen) != len(set(seen)):
        out.append("! The same answer twice")
    return out


ANSWER_BUDGET = 2600       # Components V2: 4000 characters per message in all


def _quote(text: str, cap: int) -> tuple[str, bool]:
    t = (text or "-").strip()
    cut = len(t) > cap
    if cut:
        t = t[:cap].rsplit(" ", 1)[0] + " …"
    return "> " + t.replace("\n", "\n> "), cut


def app_card(a, r, reveal: bool, votes: bool, top: str | None = None) -> list:
    """One application as a tidy file: who (only after the shortlist), at a glance, quick read, the answers as
    quotes (about them, then the team's questions), the votes. Buttons go in with with_buttons()."""
    f = json.loads(a["facts"])
    intro = top or ("Blind review: no name until the shortlist" if not reveal else hr.STATE_NAMES[a["state"]])
    if reveal:
        intro += f"\n<@{a['user_id']}>" + (f"\n[Their Roblox profile](https://www.roblox.com/users/{a['roblox_id']}/profile)"
                                          if a["roblox_id"] else "")
    parts = [cards.title(f"Applicant #{a['no']} · {team_name(r['team'])}", intro),
             cards.section("Facts", glance(f)), cards.section("Quick read", "\n".join(quick_read(a, f)))]
    qa = hr.answers(a)[:20]
    n1 = len(hr.text(r["team"]).get("page1") or [])
    cap = max(120, ANSWER_BUDGET // max(len(qa), 1))
    cut_any = False
    for i, (q, ans) in enumerate(qa):
        if i in (0, n1):
            parts.append(cards.divider())
            parts.append(cards.small("About them" if i == 0 and n1 else f"{team_name(r['team'])} questions"))
        body, cut = _quote(ans, cap)
        cut_any |= cut
        parts.append(cards.text(f"**{q[:120]}**\n{body}"))
    if votes:
        s, _n = hr.score(a["id"])
        reasons = [f"No: {v['reason']}" for v in hr.votes(a["id"]) if v["vote"] == "no" and v["reason"]]
        parts += [cards.divider(), cards.section("Votes", hr.tally(a["id"]) + (f"\nScore: **{s:.1f}** of 2"
                                                                              if s is not None else "")
                                                 + ("\n" + "\n".join(reasons[:4]) if reasons else ""))]
        if a["note"]:
            parts.append(cards.small(f"Feedback sent: {a['note'][:150]}"))
    parts.append(("cut", cut_any))
    return parts


def with_buttons(parts: list, *rows) -> cards.CardView:
    cut = False
    if parts and isinstance(parts[-1], tuple):
        cut = parts.pop()[1]
    out = list(parts)
    for r in rows:
        if r:
            out.append(cards.row(*r))
    return cards.CardView(cards.container(*out), timeout=None), cut


def vote_view(a, r, left: int) -> cards.CardView:
    parts = app_card(a, r, False, False, top=f"Blind review: you don't see the name.\n**{left}** left for you to review.")
    cut = parts[-1][1]
    v, _ = with_buttons(parts, [VoteButton(k, a["id"]) for k in ("yes", "maybe", "no", "know")],
                        [FullButton(a["id"])] if cut else None)
    return v


NEXT_STEP = {
    "review": "Like them? Press **Shortlist** at the bottom. Then you see their name and can interview them.\n"
              "Not a fit? Press **Not this time**. They get a kind DM.",
    "short": "1. Press **Interview** at the bottom. The bot sends them 3 questions by DM.\n"
             "2. Their answers show up in a thread in this channel. The bot pings you.\n"
             "3. Then press **Hire** or **Not this time**.\n"
             "-# Already sure? You may press **Hire** now and skip the interview.",
    "interview": "1. Open the interview: {thread}. It is a thread here in Staff HQ.\n"
                 "2. Their answers show up there. The bot pings you when they are in.\n"
                 "3. Then press **Hire** or **Not this time**, here or with **Open their card** in the thread.",
    "answered": "Read the answers above.\nWant to know more? Press **Ask a follow-up** on the first post.\n"
                "Ready? Press **Open their card** on the first post, then **Hire** or **Not this time**.",
    "hired": "Nothing. They are hired and got a DM that says what to do first.",
    "declined": "Nothing. They got a kind DM with the date they can apply again.",
}


def decide_view(a, r, note: str | None = None) -> cards.CardView:
    """The card the Head decides on. Short on purpose (test week, Jinx: after pressing Interview "nothing changed",
    the result sat at the top of a card as long as the whole application): who, votes, facts, then what just
    happened and what to do now, right above the buttons. The answers are one press away (Read their answers)."""
    f = json.loads(a["facts"])
    reveal = a["state"] != "review"
    who = f"<@{a['user_id']}>" if reveal else "No name yet: it shows when you shortlist them."
    if reveal and a["roblox_id"]:
        who += f"\n[Their Roblox profile](https://www.roblox.com/users/{a['roblox_id']}/profile)"
    s, n = hr.score(a["id"])
    reasons = [f"No: {v['reason']}" for v in hr.votes(a["id"]) if v["vote"] == "no" and v["reason"]]
    votes = hr.tally(a["id"]) + (f"\nScore: **{s:.1f}** of 2" if s is not None else "") \
        + ("\n" + "\n".join(reasons[:4]) if reasons else "")
    parts = [cards.title(f"Applicant #{a['no']} · {team_name(r['team'])}", who),
             cards.section("Where they are", f"**{hr.STATE_NAMES[a['state']]}**"),
             cards.section("Votes", votes), cards.section("Facts", glance(f)),
             cards.section("Quick read", "\n".join(quick_read(a, f)))]
    if a["note"]:
        parts.append(cards.small(f"Feedback sent: {a['note'][:150]}"))
    parts.append(cards.divider())
    if note:
        parts.append(cards.section("Just now", note))
    step = NEXT_STEP.get(a["state"])
    if step:
        parts.append(cards.section("What to do now", step.format(
            thread=f"<#{a['thread_id']}>" if a["thread_id"] else "the interview thread")))
    acts = {"review": ("short", "no"), "short": ("talk", "hire", "no", "unshort"),
            "interview": ("hire", "no")}.get(a["state"], ())
    v, _ = with_buttons(parts, [DecideButton(act, a["id"]) for act in acts] or None,
                        [FullButton(a["id"], "Read their answers"),
                         RoundButton("rank", a["round_id"], label="Back to ranking")])
    return v


def note_view(text: str) -> cards.CardView:
    return cards.CardView(cards.container(cards.text(text)))


# ---------------- the form (2 pages) ----------------
def _inputs(items: list[dict]) -> list[tuple[str, discord.ui.TextInput]]:
    out = []
    for it in items[:5]:
        long = it.get("long", True)
        out.append((it["q"], discord.ui.TextInput(
            label=it["q"][:45], placeholder=(it.get("hint") or "")[:100] or None, required=it.get("required", True),
            style=discord.TextStyle.paragraph if long else discord.TextStyle.short, max_length=600 if long else 100)))
    return out


class PageModal(discord.ui.Modal):
    def __init__(self, rid: int, team: str, page: int, items: list[dict], last: bool):
        total = 1 if page == 1 and last else 2
        super().__init__(title=f"Apply: {team_name(team)} ({page}/{total})"[:45])
        self.rid, self.page, self.last = rid, page, last
        self.inputs = _inputs(items)
        for _, ti in self.inputs:
            self.add_item(ti)

    async def on_submit(self, interaction: discord.Interaction):
        cog: Hiring = interaction.client.get_cog("Hiring")
        got = [(q, ti.value.strip()) for q, ti in self.inputs]
        if not self.last:
            cog.drafts[(interaction.user.id, self.rid)] = got
            v = discord.ui.View(timeout=900)
            v.add_item(ContinueButton(self.rid))
            return await interaction.response.send_message("Page 1 saved. One more short page:", view=v,
                                                           ephemeral=True)
        await cog.submit(interaction, self.rid, got, self.page)


class ContinueButton(discord.ui.Button):
    def __init__(self, rid: int):
        super().__init__(label="Page 2", style=discord.ButtonStyle.success)
        self.rid = rid

    async def callback(self, interaction: discord.Interaction):
        r = hr.get_round(self.rid)
        if not r:
            return await interaction.response.send_message("This round is gone.", ephemeral=True)
        await interaction.response.send_modal(PageModal(self.rid, r["team"], 2, hr.text(r["team"]).get("questions") or [],
                                                        True))


# ---------------- buttons (persistent) ----------------
class ApplyButton(discord.ui.DynamicItem[discord.ui.Button], template=r"asbot:hire:apply:(?P<rid>\d+)"):
    def __init__(self, rid: int):
        super().__init__(discord.ui.Button(label="Apply", style=discord.ButtonStyle.success,
                                           custom_id=f"asbot:hire:apply:{rid}"))
        self.rid = rid

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["rid"]))

    async def callback(self, interaction: discord.Interaction):
        await interaction.client.get_cog("Hiring").apply_start(interaction, self.rid)


class InfoButton(discord.ui.DynamicItem[discord.ui.Button], template=r"asbot:hire:info:(?P<team>[a-z]+)"):
    def __init__(self, team: str):
        super().__init__(discord.ui.Button(label="Is this for me?", style=discord.ButtonStyle.secondary,
                                           custom_id=f"asbot:hire:info:{team}"))
        self.team = team

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["team"])

    async def callback(self, interaction: discord.Interaction):
        t = hr.text(self.team)
        await interaction.response.send_message(embed=ui.card(
            f"Is {team_name(self.team)} for me?", f"**The job:** {t.get('job', '')}\n\n{hset().get('fit', '')}",
            fields=[("You need", hset().get("needs", "-"), False)]), ephemeral=True)


class MineButton(discord.ui.DynamicItem[discord.ui.Button], template=r"asbot:hire:mine"):
    def __init__(self):
        super().__init__(discord.ui.Button(label="My application", style=discord.ButtonStyle.secondary,
                                           custom_id="asbot:hire:mine"))

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls()

    async def callback(self, interaction: discord.Interaction):
        a = hr.latest_app(interaction.user.id)
        await interaction.response.send_message(hr.status_text(a, hr.get_round(a["round_id"]) if a else None),
                                                ephemeral=True, allowed_mentions=NONE)


class RoundButton(discord.ui.DynamicItem[discord.ui.Button],
                  template=r"asbot:hire:r:(?P<act>review|rank|close|rest|help):(?P<rid>\d+)"):
    LOOK = {"review": ("Review next", discord.ButtonStyle.success), "rank": ("Ranking", discord.ButtonStyle.primary),
            "close": ("Close now", discord.ButtonStyle.danger), "rest": ("Answer the rest", discord.ButtonStyle.secondary),
            "help": ("?", discord.ButtonStyle.secondary)}

    def __init__(self, act: str, rid: int, label: str | None = None):
        name, style = self.LOOK[act]
        super().__init__(discord.ui.Button(label=label or name, style=style, custom_id=f"asbot:hire:r:{act}:{rid}"))
        self.act, self.rid = act, rid

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["act"], int(match["rid"]))

    async def callback(self, interaction: discord.Interaction):
        cog: Hiring = interaction.client.get_cog("Hiring")
        await getattr(cog, f"round_{self.act}")(interaction, self.rid)


class NoReason(discord.ui.Modal, title="Why no?"):
    why = discord.ui.TextInput(label="One line (only reviewers see it)", max_length=200)

    def __init__(self, aid: int):
        super().__init__()
        self.aid = aid

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.client.get_cog("Hiring").cast(interaction, self.aid, "no", self.why.value)


class VoteButton(discord.ui.DynamicItem[discord.ui.Button], template=r"asbot:hire:v:(?P<v>yes|maybe|no|know):(?P<aid>\d+)"):
    LOOK = {"yes": discord.ButtonStyle.success, "maybe": discord.ButtonStyle.primary, "no": discord.ButtonStyle.danger,
            "know": discord.ButtonStyle.secondary}

    def __init__(self, v: str, aid: int):
        super().__init__(discord.ui.Button(label=hr.VOTE_NAMES[v], style=self.LOOK[v], custom_id=f"asbot:hire:v:{v}:{aid}"))
        self.v, self.aid = v, aid

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["v"], int(match["aid"]))

    async def callback(self, interaction: discord.Interaction):
        if self.v == "no":
            return await interaction.response.send_modal(NoReason(self.aid))
        await interaction.client.get_cog("Hiring").cast(interaction, self.aid, self.v, None)


class FeedbackModal(discord.ui.Modal, title="Not this time"):
    note = discord.ui.TextInput(label="One line of feedback (optional, they see it)", max_length=200, required=False,
                                placeholder="like: write a bit more about how you'd help players")

    def __init__(self, aid: int):
        super().__init__()
        self.aid = aid

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.client.get_cog("Hiring").decide_act(interaction, self.aid, "no", self.note.value)


class DecideButton(discord.ui.DynamicItem[discord.ui.Button],
                   template=r"asbot:hire:d:(?P<act>short|unshort|talk|hire|no):(?P<aid>\d+)"):
    LOOK = {"short": ("Shortlist", discord.ButtonStyle.success), "unshort": ("Take off the shortlist",
                                                                              discord.ButtonStyle.secondary),
            "talk": ("Interview", discord.ButtonStyle.primary), "hire": ("Hire", discord.ButtonStyle.success),
            "no": ("Not this time", discord.ButtonStyle.secondary)}

    def __init__(self, act: str, aid: int):
        label, style = self.LOOK[act]
        super().__init__(discord.ui.Button(label=label, style=style, custom_id=f"asbot:hire:d:{act}:{aid}"))
        self.act, self.aid = act, aid

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["act"], int(match["aid"]))

    async def callback(self, interaction: discord.Interaction):
        if self.act == "no":
            return await interaction.response.send_modal(FeedbackModal(self.aid))
        await interaction.client.get_cog("Hiring").decide_act(interaction, self.aid, self.act, None)


class FullButton(discord.ui.DynamicItem[discord.ui.Button], template=r"asbot:hire:full:(?P<aid>\d+)"):
    """Long answers are cut on the card; this sends them whole (privately, no name)."""
    def __init__(self, aid: int, label: str = "Read in full"):
        super().__init__(discord.ui.Button(label=label, style=discord.ButtonStyle.secondary,
                                           custom_id=f"asbot:hire:full:{aid}"))
        self.aid = aid

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["aid"]))

    async def callback(self, interaction: discord.Interaction):
        a = hr.get_app(self.aid)
        r = hr.get_round(a["round_id"]) if a else None
        if not r or not hr.can_review(interaction.user.id, r["team"], crew.all_seats(),
                                      hqmod.is_boss(interaction.user.id)):
            return await interaction.response.send_message("Reviews are for that team's Supervisors and Head.",
                                                           ephemeral=True)
        chunks, cur = [], f"**Applicant #{a['no']} · every answer**"
        for q, ans in hr.answers(a):
            block = f"\n\n**{q}**\n{ans or '-'}"
            if len(cur) + len(block) > 1900:
                chunks.append(cur)
                cur = block.strip()
            else:
                cur += block
        chunks.append(cur)
        await interaction.response.send_message(chunks[0][:2000], ephemeral=True, allowed_mentions=NONE)
        for c in chunks[1:4]:
            await interaction.followup.send(c[:2000], ephemeral=True, allowed_mentions=NONE)


def hired_text(team: str, invite: str = "") -> str:
    """The DM a new hire gets: welcome, then what to do, in order. `invite` = a Staff HQ link when they are not in yet."""
    todo = ([f"Join Staff HQ: {invite}\n-# The link works once, for 7 days."] if invite else []) + [
        "Press **Start** on my setup message in this DM. It takes about 5 minutes.",
        "Read the Handbook in Staff HQ. Start with your team's chapter.",
        "Say hi to your buddy. They show you the job, step by step."]
    return (f"Welcome to the **{team}** team. You start as a **Trainee**.\n\n**What to do now**\n"
            + "\n".join(f"{i}. {x}" for i, x in enumerate(todo, 1)))


def stand_in_answers(team: str) -> list[tuple[str, str]]:
    """The form answers the bot writes for a tester who is away: one per question (config hq.hiring.stand_in).
    A question without a written answer (the Head changed the team's questions) gets the plain TEST line."""
    t = hr.text(team)
    si = hset().get("stand_in") or {}
    p1, p2 = (t.get("page1") or [])[:5], (t.get("questions") or [])[:5]
    a1 = si.get("page1") or []
    same = [x.get("q") for x in ((hset().get("teams") or {}).get(team) or {}).get("questions") or []][:5] == \
        [x.get("q") for x in p2]
    a2 = ((si.get(team) or {}).get("form") or []) if same else []
    return [(it["q"], a1[i] if i < len(a1) else STAND_IN) for i, it in enumerate(p1)] + \
        [(it["q"], a2[i] if i < len(a2) else STAND_IN) for i, it in enumerate(p2)]


def interview_card(a, r, qs: list[str], stand_in: bool) -> cards.CardView:
    """The first post of the interview thread in Staff HQ."""
    how = ("This is a test application. The bot stands in for someone who is away, so it answers below."
           if stand_in else
           "The bot sent them these questions by DM. Their answers show up in this thread.\nThey have **48 hours**.")
    parts = [cards.title(f"Interview · {team_name(r['team'])}", f"<@{a['user_id']}>"), cards.text(how),
             cards.divider(), cards.section("The questions", "\n".join(f"**{i}.** {q}" for i, q in enumerate(qs, 1))),
             cards.divider(),
             cards.small("Want to know more? Press **Ask a follow-up**. The bot sends your question to them by DM.\n"
                         "Ready to decide? Go back to the applicant's card and press **Hire** or **Not this time**."),
             cards.row(AskButton(a["id"]), DecideOpen(a["id"]))]
    return cards.CardView(cards.container(*parts), timeout=None)


class InterviewButton(discord.ui.DynamicItem[discord.ui.Button], template=r"asbot:hire:iv:(?P<f>[01]):(?P<aid>\d+)"):
    """In the applicant's DM: opens the form for the interview questions (or for one follow-up question)."""
    def __init__(self, aid: int, follow: bool = False):
        super().__init__(discord.ui.Button(label="Answer" if follow else "Answer the questions",
                                           style=discord.ButtonStyle.success,
                                           custom_id=f"asbot:hire:iv:{int(follow)}:{aid}"))
        self.aid, self.follow = aid, follow

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["aid"]), match["f"] == "1")

    async def callback(self, interaction: discord.Interaction):
        a = hr.get_app(self.aid)
        r = hr.get_round(a["round_id"]) if a else None
        if not r or a["user_id"] != interaction.user.id:
            return await interaction.response.send_message("This isn't your interview.", ephemeral=True)
        if a["state"] != "interview":
            return await interaction.response.send_message(
                "This interview is closed. **/application** in the server shows where your application is.",
                ephemeral=True)
        key = f"iv_q:{self.aid}" if self.follow else f"iv_done:{self.aid}"
        if self.follow and not db.kv_get(key):
            return await interaction.response.send_message("You already answered that one. Thank you!", ephemeral=True)
        if not self.follow and db.kv_get(key):
            return await interaction.response.send_message(
                "Your answers are in. Thank you! The team reads them and answers you by DM.", ephemeral=True)
        qs = [db.kv_get(key)] if self.follow else (hr.text(r["team"]).get("interview") or [])
        await interaction.response.send_modal(InterviewModal(self.aid, qs[:5], self.follow))


class InterviewModal(discord.ui.Modal):
    def __init__(self, aid: int, qs: list[str], follow: bool):
        super().__init__(title="One more question" if follow else "Your interview")
        self.aid, self.qs, self.follow, self.inputs = aid, qs, follow, []
        for i, q in enumerate(qs, 1):
            ti = discord.ui.TextInput(style=discord.TextStyle.paragraph, max_length=900,
                                      placeholder="Write in your own words.")
            self.inputs.append(ti)
            self.add_item(discord.ui.Label(text="Your answer" if follow else f"Question {i}",
                                           description=q if len(q) <= 100 else q[:97] + "...", component=ti))

    async def on_submit(self, interaction: discord.Interaction):
        cog: Hiring = interaction.client.get_cog("Hiring")
        a = hr.get_app(self.aid)
        if not a or a["state"] != "interview":
            return await interaction.response.send_message("This interview is closed.", ephemeral=True)
        await interaction.response.defer(ephemeral=True, thinking=True)
        ok = await cog.interview_answers(a, [(q, ti.value.strip()) for q, ti in zip(self.qs, self.inputs)],
                                         follow=self.follow)
        if not ok:
            return await interaction.followup.send("Something went wrong on our side. Please press the button again "
                                                   "in a minute.", ephemeral=True)
        if self.follow:
            db.kv_set(f"iv_q:{self.aid}", "")
        else:
            db.kv_set(f"iv_done:{self.aid}", 1)
        await interaction.followup.send("Sent. Thank you! ✈ The team reads your answers. You hear back by DM.",
                                        ephemeral=True)


class AskButton(discord.ui.DynamicItem[discord.ui.Button], template=r"asbot:hire:ask:(?P<aid>\d+)"):
    """In the interview thread in Staff HQ: a follow-up question, sent to the applicant by DM."""
    def __init__(self, aid: int):
        super().__init__(discord.ui.Button(label="Ask a follow-up", style=discord.ButtonStyle.primary,
                                           custom_id=f"asbot:hire:ask:{aid}"))
        self.aid = aid

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["aid"]))

    async def callback(self, interaction: discord.Interaction):
        await interaction.response.send_modal(AskModal(self.aid))


class AskModal(discord.ui.Modal, title="Ask a follow-up"):
    q = discord.ui.TextInput(label="Your question for them", style=discord.TextStyle.paragraph, max_length=900)

    def __init__(self, aid: int):
        super().__init__()
        self.aid = aid

    async def on_submit(self, interaction: discord.Interaction):
        cog: Hiring = interaction.client.get_cog("Hiring")
        await interaction.response.defer(ephemeral=True, thinking=True)
        text = str(self.q).strip()
        msg = await cog.interview_ask(interaction.user, self.aid, text)
        if msg.startswith("Sent"):
            try:
                await interaction.channel.send(f"**{interaction.user.display_name} asked:** {text[:1500]}",
                                               allowed_mentions=NONE)
            except (discord.HTTPException, AttributeError):
                pass
        await interaction.followup.send(msg, ephemeral=True)


class DecideOpen(discord.ui.DynamicItem[discord.ui.Button], template=r"asbot:hire:open:(?P<aid>\d+)"):
    """In the interview thread: opens the applicant's card (Hire / Not this time), so nobody has to look for it."""
    def __init__(self, aid: int):
        super().__init__(discord.ui.Button(label="Open their card", style=discord.ButtonStyle.secondary,
                                           custom_id=f"asbot:hire:open:{aid}"))
        self.aid = aid

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["aid"]))

    async def callback(self, interaction: discord.Interaction):
        a = hr.get_app(self.aid)
        r = hr.get_round(a["round_id"]) if a else None
        cog: Hiring = interaction.client.get_cog("Hiring")
        if not r or not cog.runs(interaction.user.id, r["team"]):
            return await interaction.response.send_message("Decisions are for the team's Head (and Kian).",
                                                           ephemeral=True)
        await interaction.response.send_message(view=decide_view(a, r), ephemeral=True, allowed_mentions=NONE)


class PickApp(discord.ui.Select):
    def __init__(self, apps: list):
        opts = []
        for a in apps[:25]:
            s, n = hr.score(a["id"])
            opts.append(discord.SelectOption(
                label=f"Applicant #{a['no']}", value=str(a["id"]),
                description=f"{hr.STATE_NAMES[a['state']]}. " + (f"Score {s:.1f} of 2, {n} vote{'s' if n != 1 else ''}."
                                                                    if s is not None else "No votes yet.")))
        super().__init__(placeholder="Open an application", options=opts)

    async def callback(self, interaction: discord.Interaction):
        await interaction.client.get_cog("Hiring").show_decide(interaction, int(self.values[0]))


class Confirm(discord.ui.View):
    def __init__(self, label: str, fn):
        super().__init__(timeout=120)
        self.fn = fn
        b = discord.ui.Button(label=label, style=discord.ButtonStyle.danger)
        b.callback = self._go
        self.add_item(b)

    async def _go(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)
        msg = await self.fn(interaction.user)
        await interaction.followup.send(msg, ephemeral=True, allowed_mentions=NONE)
        self.stop()


# ---------------- the cog ----------------
class Hiring(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        hr.tables()
        self.drafts: dict[tuple[int, int], list] = {}
        bot.add_dynamic_items(ApplyButton, InfoButton, MineButton, RoundButton, VoteButton, DecideButton, FullButton,
                              InterviewButton, AskButton, DecideOpen)
        self.loop.start()

    def cog_unload(self):
        self.loop.cancel()

    # ---- helpers ----
    def main(self) -> discord.Guild | None:
        return self.bot.get_guild(main_guild_id())

    def hq(self) -> discord.Guild | None:
        gid = hqmod.conf().get("guild_id")
        return self.bot.get_guild(int(gid)) if gid else None

    async def dm(self, uid: int, **kw) -> bool:
        try:
            u = self.bot.get_user(uid) or await self.bot.fetch_user(uid)
            await u.send(**kw)
            return True
        except discord.HTTPException:
            return False

    async def hq_log(self, text: str) -> None:
        c = self.bot.get_cog("HQ")
        if c:
            await c.hq_log(text)

    def runs(self, uid: int, team: str) -> bool:
        return hr.can_run(uid, team, crew.all_seats(), hqmod.is_boss(uid))

    def runners(self, team: str) -> list[int]:
        """Who answers a round: the team's Head, else the Ops Manager, else Kian."""
        seats = crew.all_seats()
        return crew.heads_of(team, seats) or crew.ops_of(seats) or hqmod.director()

    # ---- #now-hiring ----
    def hiring_channel(self):
        g = self.main()
        cid = db.kv_get(HIRING_CH)
        return g.get_channel(cid) if g and cid else None

    async def ensure_channel(self):
        ch = self.hiring_channel()
        if ch:
            return ch
        g = self.main()
        if g is None:
            return None
        ann = channel(g, "announcements")
        cat = ann.category if ann else None
        ow = dict(cat.overwrites) if cat else {g.default_role: discord.PermissionOverwrite(send_messages=False)}
        try:
            ch = await g.create_text_channel("now-hiring", category=cat, overwrites=ow, topic=TOPIC,
                                             reason="hiring round open")
        except discord.HTTPException as e:
            log.warning("hiring channel: %s", e)
            return None
        db.kv_set(HIRING_CH, ch.id)
        try:
            await ch.move(beginning=True, category=cat, sync_permissions=bool(cat), reason="hiring: top of the category")
        except discord.HTTPException as e:
            log.warning("hiring channel move: %s", e)
        return ch

    async def tidy_channel(self) -> None:
        """No open round = no #now-hiring."""
        if hr.open_rounds():
            return
        ch = self.hiring_channel()
        if ch:
            try:
                await ch.delete(reason="hiring: every round is closed")
            except discord.HTTPException as e:
                log.warning("hiring channel delete: %s", e)
                return
        db.kv_set(HIRING_CH, None)

    # ---- opening ----
    async def open(self, actor: discord.abc.User, team: str, seats_n: int, days: int, announce: bool = True) -> str:
        if not self.runs(actor.id, team):
            mine = crew.get(actor.id)
            own = f" You are Head of {team_name(mine.team)}: pick **{team_name(mine.team)}** as the team." \
                if mine and mine.status == "active" and mine.rank == "head" and mine.team != team else ""
            return f"A {team_name(team)} round is opened by the Head of {team_name(team)}, the Ops Manager or Kian.{own}"
        err, rid = hr.open_round(team, seats_n, days, actor.id, db.now())
        if err:
            return err
        r = hr.get_round(rid)
        ch = await self.ensure_channel()
        if ch is None:
            hr.set_round(rid, state="done", closed_at=db.now())
            return "I couldn't make #now-hiring in the main server (my permissions?). Nothing was opened."
        ping = role(self.main(), "ping_hiring")
        try:
            msg = await ch.send(content=ping.mention if ping else None, embed=member_card(r), view=member_view(r),
                                allowed_mentions=discord.AllowedMentions(roles=[ping] if ping else []))
            hr.set_round(rid, post_msg=msg.id)
        except discord.HTTPException as e:
            log.warning("hiring card %s: %s", rid, e)
        if announce and hset().get("announce", True):
            ann = channel(self.main(), "announcements")
            if ann:
                try:
                    await ann.send(f"📣 We're hiring: **{team_name(team)}** ({seats_n} seat{'s' if seats_n != 1 else ''}). "
                                   f"Apply in {ch.mention} before <t:{int(r['closes'])}:D>.", allowed_mentions=NONE)
                except discord.HTTPException as e:
                    log.warning("hiring announcement: %s", e)
        g = self.hq()
        lead = (channel(g, f"{team}_leads") or channel(g, "ops_log")) if g else None
        if lead:
            try:
                for old in hr.cards_of(team, rid):          # v4: last round's card goes (Records keeps it)
                    await self.drop_card(old)
                card = await lead.send(view=round_card(r), allowed_mentions=NONE)
                hr.set_round(rid, card_ch=lead.id, card_msg=card.id)
            except discord.HTTPException as e:
                log.warning("hiring round card %s: %s", rid, e)
        crew.work(actor.id, "hiring_open", f"hireopen:{rid}")
        await self.hq_log(f"Hiring round opened: {team_name(team)} · {seats_n} seat{'s' if seats_n != 1 else ''} · "
                          f"Open for {days} day{'s' if days != 1 else ''} · by <@{actor.id}>")
        where = lead.mention if lead else "your team's supervisors channel"
        return (f"Open: **{team_name(team)}**, **{seats_n}** seat{'s' if seats_n != 1 else ''}. "
                f"It closes <t:{int(r['closes'])}:R>.\n\n"
                "**What happens now**\n"
                f"1. Players apply on the card in {ch.mention}.\n"
                f"2. You and your Supervisors review them on the round card in {where}: press **Review next**.\n"
                "3. When the round closes (or you press **Close now**), press **Ranking** and pick who you want.\n"
                "4. Press **Shortlist**, then **Interview**, then **Hire**.\n"
                "The **?** button on the round card explains every step.")

    async def drop_card(self, r) -> None:
        """Delete a round's card in the supervisors channel (the round itself stays in Records)."""
        if not r or not r["card_msg"]:
            return
        try:
            ch = self.bot.get_channel(r["card_ch"]) or await self.bot.fetch_channel(r["card_ch"])
            await ch.get_partial_message(r["card_msg"]).delete()
        except discord.HTTPException as e:
            log.info("hiring card delete %s: %s", r["id"], e)
        hr.set_round(r["id"], card_msg=None)

    async def refresh_round(self, rid: int) -> None:
        r = hr.get_round(rid)
        if not r or not r["card_msg"]:
            return
        try:
            ch = self.bot.get_channel(r["card_ch"]) or await self.bot.fetch_channel(r["card_ch"])
            if r["state"] == "done":                       # v4: the round is over: the card goes, a line stays
                await self.drop_card(r)
                await self.hq_log(f"Hiring round #{rid} done: {team_name(r['team'])}, {hr.count(rid)} applied, "
                                  f"{hr.count(rid, ('hired',))} hired. Full record: /records > Hiring rounds")
                return
            await ch.get_partial_message(r["card_msg"]).edit(embed=None, view=round_card(r))
        except discord.HTTPException as e:
            log.warning("hiring round refresh %s: %s", rid, e)

    async def close(self, rid: int, early: str | None, by: int | None = None) -> bool:
        if not hr.close_round(rid, db.now(), early):
            return False
        r = hr.get_round(rid)
        ch = self.hiring_channel()
        if ch and r["post_msg"]:
            try:
                await ch.get_partial_message(r["post_msg"]).delete()
            except discord.HTTPException:
                pass
        await self.tidy_channel()
        await self.refresh_round(rid)
        why = {"full": f" (full: {hr.settings()['cap']} applications)"}.get(early or "", "")
        await self.hq_log(f"Hiring round closed: {team_name(r['team'])}{why}"
                          + (f" by <@{by}>" if by else "")
                          + f", {hr.count(rid)} application{'s' if hr.count(rid) != 1 else ''}")
        return True

    # ---- applying (main server) ----
    def joined(self, user: discord.abc.User) -> float | None:
        """When they joined the MAIN server (the button may be pressed in a DM)."""
        g = self.main()
        m = user if isinstance(user, discord.Member) and g and user.guild.id == g.id else \
            (g.get_member(user.id) if g else None)
        return m.joined_at.timestamp() if m and m.joined_at else None

    async def apply_start(self, interaction: discord.Interaction, rid: int):
        m = interaction.user
        joined = self.joined(m)
        err = hr.check(m.id, rid, joined, m.created_at.timestamp(), db.now())
        if err:
            return await interaction.response.send_message(err, ephemeral=True)
        r = hr.get_round(rid)
        t = hr.text(r["team"])
        page2 = bool(t.get("questions"))
        await interaction.response.send_modal(PageModal(rid, r["team"], 1, t.get("page1") or [], last=not page2))

    async def stand_in_apply(self, uid: int, team: str) -> str:
        """A test week only (timed plans): the bot applies for a tester who is away, saved exactly like the real form,
        so the people who review, shortlist, interview and hire have something real to work on."""
        r = next((x for x in hr.open_rounds() if x["team"] == team), None)
        g = self.main()
        m = g.get_member(uid) if g else None
        if r is None:
            return f"No {team_name(team)} round is open: nothing to apply to for <@{uid}>."
        if m is None:
            return f"<@{uid}> isn't in the main server: no application."
        if db.one("SELECT 1 FROM hq_apps WHERE user_id=? AND round_id=?", uid, r["id"]):
            return f"<@{uid}> already has an application in this round."
        now = db.now()
        joined = self.joined(m)
        why = hr.check(uid, r["id"], joined, m.created_at.timestamp(), now)   # logged, not a stop: it is a stand-in
        aid = hr.add_app(r["id"], uid, stand_in_answers(team),
                         hr.facts(uid, joined or now, m.created_at.timestamp(), now), now)
        db.kv_set(f"standin:{aid}", 1)
        await self.refresh_round(r["id"])
        return (f"Applied for <@{uid}> in the {team_name(team)} round (the bot stands in for them)."
                + (f" The normal check would have said: {why}" if why else ""))

    async def submit(self, interaction: discord.Interaction, rid: int, last: list, page: int) -> None:
        m = interaction.user
        got = last
        if page == 2:
            first = self.drafts.pop((m.id, rid), None)
            if first is None:   # the bot restarted between the pages
                return await interaction.response.send_message("That took a while and page 1 got lost. Press Apply "
                                                               "again, sorry!", ephemeral=True)
            got = first + last
        await interaction.response.defer(ephemeral=True, thinking=True)
        now = db.now()
        joined = self.joined(m)
        err = hr.check(m.id, rid, joined, m.created_at.timestamp(), now)
        if err:
            return await interaction.followup.send(err, ephemeral=True)
        aid = hr.add_app(rid, m.id, got, hr.facts(m.id, joined, m.created_at.timestamp(), now), now)
        r = hr.get_round(rid)
        by = f"<t:{int(hr.answer_by(r))}:D>"
        await self.dm(m.id, embed=ui.card(
            f"Application received: {team_name(r['team'])} ✈",
            f"Thanks! The round closes <t:{int(r['closes'])}:R>. You'll hear back by {by}, whatever the answer.\n"
            "Check where it is any time: **/application** in the server.", tone="good"))
        await interaction.followup.send(f"Sent! ✈ You'll hear back by {by}. **/application** shows where it is.",
                                        ephemeral=True)
        await self.refresh_round(rid)
        log.info("hiring: application %s in round %s", aid, rid)
        if hr.count(rid) >= hr.settings()["cap"]:
            await self.close(rid, "full")

    async def show_open(self, interaction: discord.Interaction) -> None:
        """The old Apply buttons (Help Center, /help) land here while a round is open."""
        rounds = hr.open_rounds()
        if not rounds:
            return await interaction.response.send_message(
                "No team is hiring right now. Turn on **Hiring alerts** in #rules-and-verify to hear about the next round.",
                ephemeral=True)
        await send_private(interaction, embeds=[member_card(r) for r in rounds[:5]],
                           view=member_view(rounds[0]) if len(rounds) == 1 else None,
                           content=None if len(rounds) == 1 else f"Apply in <#{db.kv_get(HIRING_CH)}>.")

    @app_commands.command(name="application", description="Where is my staff application?")
    async def application(self, interaction: discord.Interaction):
        a = hr.latest_app(interaction.user.id)
        await interaction.response.send_message(hr.status_text(a, hr.get_round(a["round_id"]) if a else None),
                                                ephemeral=True, allowed_mentions=NONE)

    # ---- the round card (Staff HQ) ----
    async def round_review(self, interaction: discord.Interaction, rid: int, edit: bool = False):
        r = hr.get_round(rid)
        reply = interaction.response.edit_message if edit else (lambda **kw: send_private(interaction, **kw))
        if not r or r["state"] not in ("open", "closed"):
            return await reply(view=note_view("This round is finished."))
        if not hr.can_review(interaction.user.id, r["team"], crew.all_seats(), hqmod.is_boss(interaction.user.id)):
            return await reply(view=note_view("Reviews are for that team's Supervisors and Head (and Kian)."))
        a = hr.next_to_review(rid, interaction.user.id)
        if a is None:
            more = " New ones come in until it closes." if r["state"] == "open" else ""
            return await reply(view=note_view(f"You've reviewed every application so far.{more}"))
        left = hr.left_to_review(rid, interaction.user.id)
        await reply(view=vote_view(a, r, left))

    async def cast(self, interaction: discord.Interaction, aid: int, v: str, reason: str | None):
        a = hr.get_app(aid)
        r = hr.get_round(a["round_id"]) if a else None
        if not r or not hr.can_review(interaction.user.id, r["team"], crew.all_seats(),
                                      hqmod.is_boss(interaction.user.id)):
            return await interaction.response.send_message("Reviews are for that team's Supervisors and Head.",
                                                           ephemeral=True)
        err = hr.vote(aid, interaction.user.id, v, reason, db.now())
        if err:
            return await interaction.response.send_message(err, ephemeral=True)
        await self.round_review(interaction, r["id"], edit=True)

    async def round_rank(self, interaction: discord.Interaction, rid: int):
        r = hr.get_round(rid)
        if not r:
            return await interaction.response.send_message("Not found.", ephemeral=True)
        if not self.runs(interaction.user.id, r["team"]):
            return await interaction.response.send_message("The ranking is for the team's Head (and Kian).",
                                                           ephemeral=True)
        if r["state"] == "open":
            return await interaction.response.send_message(
                "The ranking opens when the round closes: the review is blind until then. Close early with **Close now**.",
                ephemeral=True)
        apps = hr.ranking(rid)
        lines = []
        for i, a in enumerate(apps[:25], 1):
            s, n = hr.score(a["id"])
            name = f" <@{a['user_id']}>" if a["state"] != "review" else ""
            lines.append(f"**{i}. Applicant #{a['no']}**{name}\n"
                         + (f"Score **{s:.1f}** of 2, from {n} vote{'s' if n != 1 else ''}." if s is not None
                            else "No votes yet.") + f" {hr.STATE_NAMES[a['state']]}.")
        body = "\n".join(lines) or "Nobody applied."
        if len(apps) > 25:
            body += f"\n…and {len(apps) - 25} more (lowest scores)."
        parts = [cards.title(f"Ranking · {team_name(r['team'])}", "Best first. Open one to decide."), cards.divider(),
                 cards.text(body)]
        if apps:
            parts.append(cards.row(PickApp(apps)))
        parts.append(cards.small("How the score works: a Yes is 2 points, a Maybe is 1, a No is 0. The score is the "
                                 "average.\nPick an applicant in the menu to shortlist them. That shows their name. "
                                 "Then interview them, then press **Hire** or **Not this time**."))
        v = cards.CardView(cards.container(*parts), timeout=600)
        if interaction.message and interaction.message.flags.ephemeral:
            await interaction.response.edit_message(view=v, allowed_mentions=NONE)
        else:
            await interaction.response.send_message(view=v, ephemeral=True, allowed_mentions=NONE)

    async def show_decide(self, interaction: discord.Interaction, aid: int, note: str | None = None):
        a = hr.get_app(aid)
        r = hr.get_round(a["round_id"]) if a else None
        if not r:
            return await interaction.response.edit_message(view=note_view("Not found."))
        await interaction.response.edit_message(view=decide_view(a, r, note), allowed_mentions=NONE)

    async def decide_act(self, interaction: discord.Interaction, aid: int, act: str, note: str | None):
        a = hr.get_app(aid)
        r = hr.get_round(a["round_id"]) if a else None
        if not r or not self.runs(interaction.user.id, r["team"]):
            return await interaction.response.send_message("Decisions are for the team's Head (and Kian).",
                                                           ephemeral=True)
        if act in ("short", "unshort"):
            err = hr.shortlist(aid, act == "short")
            if err:
                return await interaction.response.send_message(err, ephemeral=True)
            try:       # answer first (3 s limit), then the slow round card edit
                return await self.show_decide(interaction, aid, "Shortlisted: their name shows now." if act == "short"
                                              else "Taken off the shortlist.")
            finally:
                await self.refresh_round(r["id"])
        await interaction.response.defer()
        if act == "talk":
            msg = await self.interview(interaction.user, aid)
        elif act == "hire":
            msg = await self.hire(interaction.user, aid)
        else:
            msg = await self.decline(interaction.user, aid, note)
        a = hr.get_app(aid)
        try:
            await interaction.edit_original_response(view=decide_view(a, r, msg), allowed_mentions=NONE)
        except discord.HTTPException:
            await interaction.followup.send(msg, ephemeral=True, allowed_mentions=NONE)

    async def round_close(self, interaction: discord.Interaction, rid: int):
        r = hr.get_round(rid)
        if not r or not self.runs(interaction.user.id, r["team"]):
            return await interaction.response.send_message("The team's Head (or Kian) closes a round.", ephemeral=True)

        async def go(user):
            return "Closed. The ranking is open now." if await self.close(rid, "early", user.id) else "Already closed."
        await interaction.response.send_message(
            f"Close the {team_name(r['team'])} round now? Nobody else can apply after this.",
            view=Confirm("Yes, close it", go), ephemeral=True)

    async def round_rest(self, interaction: discord.Interaction, rid: int):
        r = hr.get_round(rid)
        if not r or not self.runs(interaction.user.id, r["team"]):
            return await interaction.response.send_message("The team's Head (or Kian) does this.", ephemeral=True)
        rest = hr.the_rest(rid)
        if not rest:
            return await interaction.response.send_message("Everyone not shortlisted already has an answer.",
                                                           ephemeral=True)

        async def go(user):
            n = 0
            for a in hr.the_rest(rid):
                if await self.decline(user, a["id"], None, quiet=True):
                    n += 1
            await self.refresh_round(rid)
            return f"Done: {n} people got a kind \"not this time\" DM."
        await interaction.response.send_message(
            f"Send \"not this time\" to the **{len(rest)}** people who aren't on the shortlist?",
            view=Confirm("Yes, answer them", go), ephemeral=True)

    async def round_help(self, interaction: discord.Interaction, rid: int):
        await interaction.response.send_message(embed=ui.card("How a hiring round works", (
            "**Step 1. Review** (Supervisors and the Head)\n"
            "Press **Review next**. You see one application at a time, without the name. "
            "Vote **Yes**, **Maybe** or **No**. Know the person? Press **I know them** and you skip that one.\n\n"
            "**Step 2. Close the round** (the Head)\n"
            "It closes by itself on the date above. Want to go on sooner? Press **Close now**.\n\n"
            "**Step 3. Pick** (the Head)\n"
            "Press **Ranking**. Best score first. Open an applicant in the menu and press **Shortlist**: now you see "
            "their name. You can shortlist 2 people for each seat.\n\n"
            "**Step 4. Interview**\n"
            "Press **Interview**. The bot sends them 3 questions by DM. Their answers show up in a thread "
            "in this channel.\n\n"
            "**Step 5. Decide**\n"
            "Press **Hire** or **Not this time**. Then press **Answer the rest**: everyone else gets a kind DM. "
            "Everyone gets an answer within 7 days.")),
            ephemeral=True)

    # ---- deciding ----
    async def interview(self, actor: discord.abc.User, aid: int) -> str:
        """The interview stays in Staff HQ (Kian, test week: jumping to the main server for it was weird). The bot
        sends the applicant the questions by DM with a form; their answers land in a thread under the round card."""
        a = hr.get_app(aid)
        r = hr.get_round(a["round_id"])
        if a["state"] != "short":
            return "Interviews are for shortlisted applicants without one yet."
        g = self.hq()
        lead = None
        if g:
            lead = (g.get_channel(r["card_ch"]) if r["card_ch"] else None) or channel(g, f"{r['team']}_leads")
        if not isinstance(lead, discord.TextChannel):
            return "I can't find your team's supervisors channel in Staff HQ."
        try:
            them = self.bot.get_user(a["user_id"]) or await self.bot.fetch_user(a["user_id"])
        except discord.HTTPException:
            return "I can't find that Discord account any more."
        qs = hr.text(r["team"]).get("interview") or []
        stand_in = bool(db.kv_get(f"standin:{aid}"))
        name = getattr(them, "display_name", None) or them.name
        if not stand_in:      # the questions go out first: no thread for someone the bot can't reach
            v = discord.ui.View(timeout=None)
            v.add_item(InterviewButton(aid))
            sent = await self.dm(a["user_id"], embed=ui.card(
                "You're on the shortlist! ✈",
                f"The **{team_name(r['team'])}** team has **{len(qs)}** short questions for you.\n\n"
                + "\n".join(f"**{i}.** {q}" for i, q in enumerate(qs, 1))
                + "\n\nPress **Answer the questions** and write in your own words. You have **48 hours**.",
                tone="good"), view=v)
            if not sent:
                return (f"I can't DM {name}: their DMs are closed, so they can't get the questions. "
                        "You can still press **Hire** or **Not this time** without an interview.")
        try:
            th = await lead.create_thread(name=f"Interview · {team_name(r['team'])} · {name}"[:100],
                                          type=discord.ChannelType.public_thread, auto_archive_duration=4320,
                                          reason=f"hiring interview {aid}")
            await th.send(content=f"<@{actor.id}>", view=interview_card(a, r, qs, stand_in),
                          allowed_mentions=discord.AllowedMentions(users=[discord.Object(id=actor.id)]))
        except discord.HTTPException as e:
            log.warning("hiring interview %s: %s", aid, e)
            return f"I couldn't open the interview thread ({e.status}). Check my permissions in {lead.mention}."
        if not hr.to_interview(aid, th.id):
            return "Someone already started one."
        db.kv_set(f"iv_by:{aid}", actor.id)
        if stand_in:          # a test application the bot filed for someone who is away: the bot answers too
            ans = ((hset().get("stand_in") or {}).get(r["team"]) or {}).get("interview") or []
            await self.interview_answers(hr.get_app(aid), [(q, ans[i] if i < len(ans) else STAND_IN)
                                                           for i, q in enumerate(qs)], test=True)
        crew.work(actor.id, "hiring_interview", f"hiretalk:{aid}")
        await self.refresh_round(r["id"])
        return (f"The interview is open: {th.mention}. " +
                ("The bot answered for them there (they are away)." if stand_in else
                 "The bot sent them the questions by DM. Their answers show up in that thread."))

    async def interview_answers(self, a, pairs: list[tuple[str, str]], test: bool = False, follow: bool = False) -> bool:
        """Put the applicant's answers in the interview thread in Staff HQ and tell the interviewer."""
        if not a or not a["thread_id"]:
            return False
        by = db.kv_get(f"iv_by:{a['id']}")
        head = "A follow-up answer" if follow else "Their answers"
        if test:
            head += " (test: the bot answers, they are away)"
        parts = [cards.title(head, f"<@{a['user_id']}>"), cards.divider()]
        for q, ans in pairs:
            parts.append(cards.text(f"**{q[:300]}**\n" + "\n".join(f"> {x}" for x in (ans or "-")[:900].splitlines())))
        parts += [cards.divider(), cards.section("What to do now", NEXT_STEP["answered"])]
        try:
            th = self.bot.get_channel(a["thread_id"]) or await self.bot.fetch_channel(a["thread_id"])
            await th.send(view=cards.CardView(cards.container(*parts)), allowed_mentions=NONE)
            if by:
                await th.send(f"<@{by}> the answers are in.",
                              allowed_mentions=discord.AllowedMentions(users=[discord.Object(id=int(by))]))
        except discord.HTTPException as e:
            log.warning("hiring interview answers %s: %s", a["id"], e)
            return False
        return True

    async def interview_ask(self, actor: discord.abc.User, aid: int, question: str) -> str:
        """A follow-up question from the thread in Staff HQ: sent to the applicant by DM with an answer button."""
        a = hr.get_app(aid)
        r = hr.get_round(a["round_id"]) if a else None
        if not r or a["state"] != "interview":
            return "This interview is closed."
        if not hr.can_review(actor.id, r["team"], crew.all_seats(), hqmod.is_boss(actor.id)):
            return "Only that team's Supervisors and Head can ask."
        if db.kv_get(f"standin:{aid}"):
            return "This is a test application: the bot stands in for someone who is away, so nobody can answer."
        db.kv_set(f"iv_q:{aid}", question[:900])
        v = discord.ui.View(timeout=None)
        v.add_item(InterviewButton(aid, follow=True))
        if not await self.dm(a["user_id"], embed=ui.card(
                "One more question ✈", f"The {team_name(r['team'])} team asks:\n\n**{question[:900]}**\n\n"
                "Press **Answer** and write in your own words.", tone="brand"), view=v):
            return "I can't DM them: their DMs are closed."
        return "Sent to them by DM. Their answer shows up in this thread."

    async def end_thread(self, a, text: str) -> None:
        if not a["thread_id"]:
            return
        try:
            th = self.bot.get_channel(a["thread_id"]) or await self.bot.fetch_channel(a["thread_id"])
            await th.send(text)
            await th.edit(archived=True, locked=True)
        except discord.HTTPException as e:
            log.warning("hiring thread close %s: %s", a["id"], e)

    async def hire(self, actor: discord.abc.User, aid: int) -> str:
        err = hr.can_hire(aid, hqmod.is_boss(actor.id))
        if err:
            return err
        a = hr.get_app(aid)
        r = hr.get_round(a["round_id"])
        if not self.runs(actor.id, r["team"]):
            return "Decisions are for the team's Head (and Kian)."
        c = self.bot.get_cog("HQ")
        if c is None:
            return "Staff HQ is off."
        uid = a["user_id"]
        g = self.hq()
        try:
            user = (self.main().get_member(uid) if self.main() else None) or await self.bot.fetch_user(uid)
        except discord.HTTPException:
            return "I can't find that Discord account any more."
        text = await c.set_seat(actor, user, r["team"], "trainee", f"Hired: {team_name(r['team'])} round #{r['id']}")
        s = crew.get(uid)
        if not (s and s.status == "active" and s.team == r["team"]):
            return text
        if not hr.decide(aid, "hired", actor.id, None, db.now()):
            return "Someone already answered this one."
        invite = ""
        if g and not g.get_member(uid):
            start = channel(g, "start_here")
            try:
                inv = await start.create_invite(max_uses=1, max_age=7 * 86400, unique=True,
                                                reason=f"hired {uid}") if start else None
                invite = inv.url if inv else ""
            except discord.HTTPException as e:
                log.warning("hiring invite %s: %s", uid, e)
        sent = await self.dm(uid, embed=ui.card("You're hired", hired_text(team_name(r["team"]), invite), tone="good"))
        await self.end_thread(a, "Decision: **hired**. This interview is closed.")
        crew.work(actor.id, "hiring_decide", f"hiredecide:{aid}")
        await self.hq_log(f"Hired: <@{uid}> as {team_name(r['team'])} Trainee by <@{actor.id}> · Round #{r['id']}")
        hr.maybe_done(r["id"])
        await self.refresh_round(r["id"])
        return f"Hired: <@{uid}> is a {team_name(r['team'])} Trainee." + ("" if sent else
                                                                         " Their DMs are closed: send them the HQ invite yourself.")

    async def decline(self, actor: discord.abc.User, aid: int, note: str | None, quiet: bool = False) -> str | bool:
        a = hr.get_app(aid)
        r = hr.get_round(a["round_id"]) if a else None
        if not r or not hr.decide(aid, "declined", actor.id, note, db.now()):
            return False if quiet else "This application is already answered."
        a = hr.get_app(aid)
        again = a["decided"] + hr.settings()["cooldown_days"] * hr.DAY
        await self.dm(a["user_id"], embed=ui.card(
            f"About your {team_name(r['team'])} application",
            "Thanks for applying, and for the time you put into it. This time it's a no."
            + (f"\n\n**Feedback:** {a['note']}" if a["note"] else "")
            + f"\n\nYou can apply again from <t:{int(again)}:D>. Turn on **Hiring alerts** to hear about the next round.",
            tone="wait"))
        await self.end_thread(a, "Decision: **not this time**. This interview is closed.")
        crew.work(actor.id, "hiring_decide", f"hiredecide:{aid}")
        if quiet:
            hr.maybe_done(r["id"])
            return True
        hr.maybe_done(r["id"])
        await self.refresh_round(r["id"])
        return "Saved. They got a kind DM" + (" with your feedback." if a["note"] else ".")

    # ---- the clock ----
    @tasks.loop(minutes=5)
    @guarded
    async def loop(self):
        now = db.now()
        for r in hr.due_to_close(now):
            await self.close(r["id"], None)
        if not hr.open_rounds() and db.kv_get(HIRING_CH):
            await self.tidy_channel()
        if db.kv_get("hire_cards_v") != "4":               # once after the v4 deploy: old cards -> new card, done -> gone
            hr.tables()
            for r in db.q("SELECT id FROM hq_rounds WHERE card_msg IS NOT NULL"):
                hr.maybe_done(r["id"])
                await self.refresh_round(r["id"])
            db.kv_set("hire_cards_v", "4")
        day = today()
        for r, waiting, kian in hr.reminders(now):
            key = f"hire_nudge:{r['id']}"
            if db.kv_get(key) == day:
                continue
            db.kv_set(key, day)
            late = now > hr.answer_by(r)
            card = ui.card(f"Hiring: {waiting} waiting for an answer", (
                f"The **{team_name(r['team'])}** round closed <t:{int(r['closed_at'])}:R>. {waiting} applicant"
                f"{'s are' if waiting != 1 else ' is'} still waiting. Everyone hears back by "
                f"<t:{int(hr.answer_by(r))}:D>" + (" (that's already past)" if late else "") +
                ". Open the round card → **Ranking**, or **Answer the rest**."), tone="wait")
            to = set(self.runners(r["team"]))
            if kian:
                to |= set(hqmod.director())
            for uid in to:
                await self.dm(uid, embed=card)
        if db.kv_get("hire_purge") != day:
            db.kv_set("hire_purge", day)
            n = hr.purge(now)
            if n:
                log.info("hiring: deleted %d old applications (90 days)", n)

    @loop.before_loop
    async def _ready(self):
        await self.bot.wait_until_ready()


class HiringHQ(commands.Cog):
    """/hiring lives in Staff HQ only."""
    hiring = app_commands.Group(name="hiring", description="Hiring rounds: open one for your team")

    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @hiring.command(name="open", description="Open a hiring round: #now-hiring appears in the main server")
    @app_commands.describe(seats="How many people you want to hire (1-10)", days="How long it stays open (1-14 days)")
    @app_commands.choices(team=[app_commands.Choice(name=n, value=k) for k, n in hqmod.teams().items()])
    async def open_cmd(self, interaction: discord.Interaction, team: app_commands.Choice[str],
                       seats: app_commands.Range[int, 1, 10], days: app_commands.Range[int, 1, 14] = 7):
        await interaction.response.defer(ephemeral=True, thinking=True)
        msg = await self.bot.get_cog("Hiring").open(interaction.user, team.value, seats, days)
        await interaction.followup.send(msg, ephemeral=True, allowed_mentions=NONE)


async def setup(bot):
    await bot.add_cog(Hiring(bot))
    gid = hqmod.conf().get("guild_id")
    if gid:
        await bot.add_cog(HiringHQ(bot), guilds=[discord.Object(int(gid))])
