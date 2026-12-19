"""My department: what a Head can change (rules + tables: asbot/teamset.py). One private card, one line per thing, one
**Change** button each. Opened from My Desk (More) or with /team-settings.

The week is not here: it is the same for everybody. Every change is logged, and /undo works for 7 days.
The try-out, the quiz and the cases live in the database only, because this code is public. `load_file` fills them all
from one private file (/launch load).

Also here: the message counter for the week (the main server's public channels, one per 2 minutes, a deleted message
is taken off again)."""
from __future__ import annotations

import logging
import random

import discord
from discord import app_commands
from discord.ext import commands

from .. import cards, crew, records, teamset
from . import hq as hqmod

log = logging.getLogger(__name__)
HINT = {"training": "How long it takes and what a Trainee does", "quiz": "A Trainee takes it on their desk",
        "hiring": "Page 2 of the form", "tryout": "The small tasks before somebody joins",
        "pen": "Made-up cases, until there are enough real ones", "chapter": "At the end of your pages",
        "welcome": "In the first message a new person gets"}


def go(*a, **k):
    from .desk import GoButton
    return GoButton(*a, **k)


def state(team: str, key: str) -> str:
    """What is set now, in a few words."""
    v = teamset.get(team, key)
    if key == "training":
        n = len(v.get("steps") or [])
        return f"{v['days']} days, watch {v['shadow']}, do {v['solo']}, then {n} step{'' if n == 1 else 's'} of your own"
    if key in ("chapter", "welcome"):
        return "Written" if v else "Not written yet"
    n = len((v or {}).get({"quiz": "questions", "hiring": "questions", "tryout": "tasks", "pen": "cases"}[key]) or [])
    if not n:
        return "The normal questions" if key == "hiring" else "Nothing yet"
    word = {"quiz": "question", "hiring": "question", "tryout": "task", "pen": "case"}[key]
    return f"{n} {word}{'' if n == 1 else 's'}" + (f", {v.get('pass', 80)}% to pass" if key == "quiz" else "")


def panel(team: str, note: str = "") -> cards.CardView:
    rows = [cards.pick(f"**{name}**\n{state(team, key)}", go("edit", f"{team}.{key}", label="Change"))
            for key, name in teamset.SECTIONS.items()]
    return cards.CardView(cards.container(
        cards.text(note) if note else None, cards.title(hqmod.teams().get(team, team)), *rows,
        cards.row(go("was", team, label="What changed"), go("more", label="Back")),
        cards.small("Made a mistake? `/undo` works for 7 days.")), timeout=900)


def pick_team() -> cards.CardView:
    rows = [cards.pick(f"**{crew.NAMES[t]}**", go("team", t, label="Open")) for t in teamset.TEAMS]
    return cards.CardView(cards.container(cards.title("Which department?"), *rows, cards.row(go("more", label="Back"))), timeout=900)


def team_for(uid: int) -> str | None:
    s = crew.get(uid)
    return s.team if s and s.status == "active" and s.team in teamset.TEAMS else None


def may(uid: int, team: str) -> bool:
    return teamset.may_edit(uid, team, hqmod.is_boss(uid))


async def open_panel(it: discord.Interaction, team: str | None) -> None:
    uid = it.user.id
    team = team if team in teamset.TEAMS else team_for(uid)
    if team is None and hqmod.is_boss(uid):
        return await cards.show(it, pick_team())
    if team is None or not may(uid, team):
        return await cards.show(it, cards.note("This is for Heads", "", go("desk", label="Back")))
    await cards.show(it, panel(team))


# ---------------------------------------------------------------- the forms
def _int(v, default: int = -1) -> int:
    try:
        return int(str(v).strip())
    except ValueError:
        return default


def parse_quiz(text: str) -> list[dict]:
    """One question per line: question | right answer | wrong | wrong (2 to 4 answers, the bot mixes them)."""
    out = []
    for ln in text.splitlines():
        bits = [b.strip() for b in ln.split("|") if b.strip()]
        if len(bits) >= 3:
            out.append(mixed(bits[0], bits[1:5]))
    return out


def mixed(q: str, answers: list[str]) -> dict:
    """The right answer comes first in what somebody typed. On the card it can be anywhere."""
    order = list(range(len(answers)))
    random.Random(q).shuffle(order)
    return {"q": q[:200], "opts": [answers[i][:80] for i in order], "a": order.index(0)}


def quiz_text(q: dict) -> str:
    """Back to the typed form, the right answer first."""
    lines = []
    for item in q.get("questions") or []:
        opts = list(item.get("opts") or [])
        a = int(item.get("a", 0))
        lines.append(" | ".join([item.get("q", "")] + opts[a:a + 1] + opts[:a] + opts[a + 1:]))
    return "\n".join(lines)


def parse_cases(text: str) -> list[dict]:
    """One case per line: right | the work     or     wrong | the work | what was wrong with it"""
    out = []
    for ln in text.splitlines():
        bits = [b.strip() for b in ln.split("|")]
        if len(bits) >= 2 and bits[1]:
            bad = bits[0].lower().startswith("w")
            out.append({"title": "A piece of work", "body": bits[1][:700], "right": "back" if bad else "sign",
                        "why": (bits[2] if len(bits) > 2 and bits[2] else "It was right.")[:300]})
    return out


def cases_text(v: dict) -> str:
    return "\n".join(f"wrong | {c['body']} | {c.get('why', '')}" if c["right"] == "back" else f"right | {c['body']}"
                     for c in v.get("cases") or [])


class EditModal(discord.ui.Modal):
    """One form per thing. What is there now is filled in already."""

    def __init__(self, team: str, key: str):
        super().__init__(title=f"{crew.SHORT.get(team, team)}: {teamset.SECTIONS[key]}"[:45], timeout=3600)
        self.team, self.key = team, key
        v = teamset.get(team, key)
        self.f: dict[str, discord.ui.TextInput] = {}
        getattr(self, f"_{key}")(v)

    def line(self, name: str, ask: str, now="", small: str | None = None, long: bool = False, most: int = 100, need: bool = False):
        x = discord.ui.TextInput(style=discord.TextStyle.paragraph if long else discord.TextStyle.short, required=need,
                                 max_length=most, default=str(now or "")[:most] or None)
        self.f[name] = x
        self.add_item(discord.ui.Label(text=ask[:45], description=small[:100] if small else None, component=x))

    def _training(self, v):
        for name, ask, lim in (("days", "Days", "training_days"), ("shadow", "Tasks they watch", "shadow"),
                               ("solo", "First tasks somebody looks at", "solo")):
            lo, hi = teamset.bounds(lim)
            self.line(name, ask, v[name], f"{lo} to {hi}", most=2, need=True)
        self.line("steps", "Your own steps, one per line", "\n".join(s.get("text", "") for s in v.get("steps") or []),
                  f"{teamset.MAX_STEPS} at most. Things they really do.", long=True, most=800)

    def _quiz(self, v):
        self.line("questions", "One question per line", quiz_text(v), "question | right answer | wrong | wrong", long=True, most=3500)
        self.line("pass", "To pass, in %", v.get("pass", 80), "{} to {}".format(*teamset.bounds("quiz_pass")), most=3, need=True)

    def _hiring(self, v):
        have = (v or {}).get("questions") or []
        for i in range(5):
            self.line(str(i), f"Question {i + 1}", have[i]["q"] if i < len(have) else "", most=45,
                      small="All empty = the normal questions." if i == 0 else None)

    def _tryout(self, v):
        have = v.get("tasks") or []
        for i in range(3):
            self.line(str(i), f"Task {i + 1}", have[i]["q"] if i < len(have) else "", long=True, most=1000,
                      small="Something small they can do in writing." if i == 0 else None)
        self.line("good", "What does a good answer look like?", v.get("good", ""), "Only the people who read it see this.", long=True, most=1000)

    def _pen(self, v):
        self.line("cases", "One case per line", cases_text(v), "right | the work      or      wrong | the work | what was wrong",
                  long=True, most=3800)

    def _chapter(self, v):
        self.line("text", "Your own words", v, f"{teamset.CHAPTER_WORDS} words at most. Short lines.", long=True, most=1000)

    def _welcome(self, v):
        self.line("text", "One friendly line", v, f"{teamset.WELCOME_WORDS} words at most.", most=200)

    def value(self):
        t = {k: str(x.value or "").strip() for k, x in self.f.items()}
        if self.key == "training":
            return {"days": _int(t["days"]), "shadow": _int(t["shadow"]), "solo": _int(t["solo"]),
                    "steps": [{"text": s.strip()[:120], "kind": "buddy"} for s in t["steps"].splitlines() if s.strip()]}
        if self.key == "quiz":
            qs = parse_quiz(t["questions"])
            return {"questions": qs, "pass": _int(t["pass"], 80)} if qs else None
        if self.key == "hiring":
            qs = [{"q": t[str(i)]} for i in range(5) if t[str(i)]]
            return {"questions": qs} if qs else None
        if self.key == "tryout":
            ts = [{"q": t[str(i)]} for i in range(3) if t[str(i)]]
            return {"tasks": ts, "good": t["good"]} if ts else None
        if self.key == "pen":
            cs = parse_cases(t["cases"])
            return {"cases": cs} if cs else None
        return t["text"] or None

    async def on_submit(self, interaction: discord.Interaction):
        await cards.wait(interaction)
        await interaction.client.get_cog("TeamSettings").save(interaction, self.team, self.key, self.value())


class OpenSettings(discord.ui.DynamicItem[discord.ui.Button], template=r"asbot:tset:open:(?P<team>[a-z]+)"):
    """On cards from before the one-button desk."""

    def __init__(self, team: str):
        super().__init__(discord.ui.Button(label="Team settings", style=discord.ButtonStyle.secondary, custom_id=f"asbot:tset:open:{team}"))
        self.team = team

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["team"])

    async def callback(self, it: discord.Interaction):
        await open_panel(it, self.team)


class TeamSettings(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    async def go_edit(self, it: discord.Interaction, arg: str) -> None:
        team, _, key = arg.partition(".")
        if team not in teamset.TEAMS or key not in teamset.SECTIONS or not may(it.user.id, team):
            return await open_panel(it, None)
        await it.response.send_modal(EditModal(team, key))

    async def go_was(self, it: discord.Interaction, arg: str) -> None:
        if not may(it.user.id, arg):
            return await open_panel(it, None)
        rows = teamset.history(arg, 10)
        body = "\n".join(f"<t:{int(r['at'])}:d> {teamset.describe(r)}\n-# By <@{r['by_id']}>" + (", taken back" if r["undone"] else "")
                         for r in rows) or "Nothing yet."
        await cards.show(it, cards.note("What changed", body[:3500], go("team", arg, label="Back")))

    async def save(self, it: discord.Interaction, team: str, key: str, value) -> None:
        uid = it.user.id
        err = None if may(uid, team) else "Only the Head of this department, Kian or Dalz can change it."
        err = err or teamset.put(team, key, value, uid)
        if err:
            return await cards.show(it, panel(team, f"Not saved. {err}"))
        h = teamset.history(team, 1)[0]
        line = f"{crew.SHORT.get(team, team)}: {teamset.describe(h)}"
        records.add("setting", uid, None, {"log_id": h["id"]}, line)
        await cards.show(it, panel(team, f"Saved: {teamset.SECTIONS[key]}."))
        c = self.bot.get_cog("HQ")
        if c:
            await c.hq_log(f"Team settings, {line} · by <@{uid}>")

    @app_commands.command(name="team-settings", description="For Heads: your training, quiz, try-out and questions")
    async def cmd(self, it: discord.Interaction):
        await open_panel(it, None)

    # ---------------------------------------------------------------- the week: messages in the main server
    def is_main(self, guild: discord.Guild | None) -> bool:
        return guild is not None and guild.id == getattr(self.bot, "guild_id", None)

    @commands.Cog.listener()
    async def on_message(self, m: discord.Message):
        if m.author.bot or not self.is_main(m.guild) or m.type not in (discord.MessageType.default, discord.MessageType.reply):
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


# ---------------------------------------------------------------- everything at once, from one private file
def load_file(text: str, by: int) -> list[str]:
    """The try-outs, the quizzes and the cases from one YAML file that is not in this public code:
        tryout: {qa: [{q, good, bad}]}    quiz: {qa: {pass, questions: [{q, opts, a}]}}    pen_test: {qa: [{work, answer, why}]}
    Returns one line per thing: saved, or why not."""
    import yaml
    data = yaml.safe_load(text) or {}
    out = []
    for team in teamset.TEAMS:
        new = {}
        ts = (data.get("tryout") or {}).get(team) or []
        if ts:
            good = "\n".join(f"{i}. {str(t.get('good') or '').strip()} Not good: {str(t.get('bad') or '').strip()}"
                             for i, t in enumerate(ts, 1))
            new["tryout"] = {"tasks": [{"q": str(t["q"]).strip()} for t in ts], "good": good[:1000]}
        qz = (data.get("quiz") or {}).get(team)
        if qz:
            new["quiz"] = {"pass": int(qz.get("pass", 80)), "questions": [
                {"q": str(q["q"]), "opts": [str(x) for x in q["opts"]], "a": int(q["a"])} for q in qz.get("questions") or []]}
        pen = (data.get("pen_test") or {}).get(team)
        if pen:
            new["pen"] = {"cases": [{"title": "A piece of work", "body": str(c["work"]), "right": str(c["answer"]),
                                     "why": str(c.get("why") or "")} for c in pen]}
        for key, v in new.items():
            err = teamset.put(team, key, v, by)
            out.append(f"{crew.SHORT.get(team, team)}, {teamset.SECTIONS[key]}: " + (f"not saved. {err}" if err else "saved"))
    return out


async def setup(bot):
    gid = hqmod.conf().get("guild_id")
    if not gid:
        return
    bot.add_dynamic_items(OpenSettings)
    await bot.add_cog(TeamSettings(bot), guilds=[discord.Object(int(gid))])
