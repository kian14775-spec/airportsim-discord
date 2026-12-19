"""The same problem, many players: the bot notices it and asks Player Support.

3 or more members with the same word in their ticket (or the same topic: Bug, Purchase) within an hour ->
**Is something broken?** on the sign list of the Support Seniors. It's real -> their words go on the support card, and new
tickets about it get that answer. From then on the bot asks once a day: is it fixed now? Yes = the card goes back to
normal and everyone involved gets a DM. Players see nothing before somebody said it's real.
Settings: `radar:` in config/bot.yaml.
"""
from __future__ import annotations

import asyncio
import json
import logging

import discord
from discord.ext import commands, tasks

from .. import db, faq, signoff
from ..core import cfg, guarded, log_staff

log = logging.getLogger("asbot")

db.conn().executescript("""
CREATE TABLE IF NOT EXISTS incidents (id INTEGER PRIMARY KEY AUTOINCREMENT, key TEXT NOT NULL, label TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'new', opened REAL NOT NULL, tickets TEXT NOT NULL DEFAULT '[]',
    message_id INTEGER, issue TEXT, by_id INTEGER);
""")

IGNORED_TOPICS = {"report", "appeal", "staff", "danger"}   # about a person, not about the game
NOISE = {"game", "play", "playing", "played", "work", "working", "works", "issue", "issues", "problem", "problems",
         "ticket", "help", "roblox", "airport", "simulator", "plane", "please", "thanks", "sorry", "hello", "someone",
         "something", "anything", "keeps", "still", "today", "really", "been", "same", "time", "after", "before",
         "would", "could", "should", "because", "them", "their", "were", "only", "even", "cant", "wont", "dont"}
TOPIC_NAMES = {"bug": "bugs", "purchase": "purchases"}
MAX_DMS = 100
LIST_TICKETS = 8
ASK_AGAIN_H = 24        # "is it fixed now?" comes back once a day


def settings() -> dict:
    # open_hours: an unanswered "possible incident" stops collecting tickets (and blocking new alerts) after this
    return {"window_min": 60, "min_members": 3, "topics": ["bug", "purchase"], "cooldown_hours": 2, "open_hours": 48,
            **(cfg().get("radar") or {})}


def words_of(text: str) -> dict[str, str]:
    """{stem: word as typed} for the words in a ticket that could name a problem."""
    from .answers import STOPWORDS
    return {faq.stem(w): w for w in faq.WORD.findall(text.lower())
            if len(w) > 3 and w not in NOISE and w not in STOPWORDS and not w.isdigit()}


def cluster(rows: list[dict], s: dict, blocked: set[str]) -> tuple[str, str, list[int]] | None:
    """The biggest group of different members with the same problem: (key, label, ticket ids).
    A shared word says more than a shared topic, so a word wins a tie."""
    groups: dict[str, list[dict]] = {}
    labels: dict[str, str] = {}
    for r in rows:
        for stem, word in r["words"].items():
            groups.setdefault(f"word:{stem}", []).append(r)
            labels.setdefault(f"word:{stem}", word)
        if r["topic"] in s["topics"]:
            groups.setdefault(f"topic:{r['topic']}", []).append(r)
            labels.setdefault(f"topic:{r['topic']}", TOPIC_NAMES.get(r["topic"], r["topic"]))
    best = None
    for key, group in groups.items():
        people = {r["user"] for r in group}
        if key in blocked or len(people) < s["min_members"]:
            continue
        rank = (len(people), key.startswith("word:"), key)
        if best is None or rank > best[0]:
            best = (rank, key, labels[key], sorted(r["id"] for r in group))
    return best[1:] if best else None


def matches(inc, topic: str, words: dict, text: str) -> bool:
    from .tickets import known_issue
    kind, _, value = inc["key"].partition(":")
    return (value in words if kind == "word" else value == topic) or \
        bool(inc["issue"] and known_issue(text) == inc["issue"])


def ticket_text(tid: int) -> str:
    d = db.kv_get(f"tcard:{tid}", {})
    return f"{d.get('problem') or ''} {d.get('extra') or ''}"


def incident(iid: int):
    return db.one("SELECT * FROM incidents WHERE id=?", iid)


def words(inc) -> tuple[str, str]:
    """(title, lines) for the person who looks at it."""
    ids = json.loads(inc["tickets"])
    rows = [r for r in (db.one("SELECT * FROM tickets WHERE id=?", i) for i in ids) if r]
    people = len({r["user_id"] for r in rows})
    kind, _, _ = inc["key"].partition(":")
    lines = [f"{people} players wrote about it." if people != 1 else "1 player wrote about it.",
             f"The word they all use: **{inc['label']}**" if kind == "word" else f"All of it is about **{inc['label']}**."]
    for r in rows[-LIST_TICKETS:]:                             # their own first words, and the way to the ticket
        said = " ".join((db.kv_get(f"tcard:{r['id']}", {}).get("problem") or "").split())
        said = said if len(said) <= 80 else said[:79].rstrip() + "…"
        lines.append("- " + " ".join(x for x in (said, f"<#{r['thread_id']}>" if r["thread_id"] else f"(ticket {r['id']:04d})") if x))
    return inc["issue"] or inc["label"].capitalize(), "\n".join(lines)


async def post_new(guild: discord.Guild, iid: int) -> None:
    """Ask a Senior of Player Support, and write one line in the log."""
    ask(iid)
    title, body = words(incident(iid))
    await log_staff(guild, f"Is something broken?\n**{title}**\n{body}", kind="Server")


def ask(iid: int) -> int:
    title, body = words(incident(iid))
    return signoff.add("trouble", f"trouble:{iid}", 0, title, body, team="support")


async def refresh(guild: discord.Guild, iid: int) -> None:
    """One more ticket about it: the question that waits gets the new number."""
    if signoff.open_for("trouble", f"trouble:{iid}") is not None:
        ask(iid)


async def note_ticket(guild: discord.Guild, tid: int, topic: str, user_id: int, text: str) -> None:
    """Called for every new ticket."""
    if topic in IGNORED_TOPICS:
        return
    s, now, said = settings(), db.now(), words_of(text)
    since = now - s["open_hours"] * 3600   # older unconfirmed ones are stale; confirmed ones stay until Fixed
    live = db.q("SELECT * FROM incidents WHERE status='real' OR (status='new' AND opened>=?) ORDER BY id", since)
    for inc in live:
        if matches(inc, topic, said, text):
            ids = json.loads(inc["tickets"])
            if tid not in ids:
                db.run("UPDATE incidents SET tickets=? WHERE id=?", json.dumps(ids + [tid]), inc["id"])
            return await refresh(guild, inc["id"])
    rows = [{"id": r["id"], "user": r["user_id"], "topic": r["topic"], "words": words_of(ticket_text(r["id"]))}
            for r in db.q("SELECT id, user_id, topic FROM tickets WHERE created>=?", now - s["window_min"] * 60)
            if r["topic"] not in IGNORED_TOPICS]
    recent = db.q("SELECT key FROM incidents WHERE status='real' OR (status='new' AND opened>=?) OR opened>=?",
                  since, now - s["cooldown_hours"] * 3600)
    found = cluster(rows, s, {r["key"] for r in recent})
    if found:
        key, label, ids = found
        await post_new(guild, db.run("INSERT INTO incidents(key, label, opened, tickets) VALUES(?, ?, ?, ?)",
                                     key, label, now, json.dumps(ids)))


class TroubleModal(discord.ui.Modal, title="It's real"):
    """What players read about it."""

    def __init__(self, cog, r):
        super().__init__(timeout=900)
        self.cog, self.sid, self.rev = cog, r["id"], signoff.rev([r])
        self.text = discord.ui.TextInput(max_length=120, min_length=4, default=f"{r['title']} problems"[:120])
        self.add_item(discord.ui.Label(text="What do players read?", component=self.text,
                                       description="A few plain words. They see it in #support."))

    async def on_submit(self, interaction: discord.Interaction):
        signoff.set_data(self.sid, text=str(self.text).strip())
        await self.cog.press(interaction, "yes", self.sid, self.rev)


class Radar(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.loop.start()

    def cog_unload(self):
        self.loop.cancel()

    # ---------------------------------------------------------------- a Senior decided
    async def signed_trouble(self, row, by: int) -> str | None:
        from .news import status
        iid = int(row["ref"].split(":")[1])
        text = signoff.data(row).get("text") or f"{row['title']} problems"
        if not db.changes("UPDATE incidents SET status='real', issue=?, by_id=? WHERE id=? AND status='new'", text, by, iid):
            return "Someone was faster."
        news = self.bot.get_cog("News")
        await news.edit_status(add=text)
        if status()["state"] == "ok":
            await news.set_state("issues")
        return "Players see it in #support now. The bot asks you tomorrow if it's fixed."

    async def back_trouble(self, row, by: int, reason: str) -> str | None:
        db.changes("UPDATE incidents SET status='false', by_id=? WHERE id=? AND status='new'", by, int(row["ref"].split(":")[1]))
        return "Good. Nothing changes for players."

    async def signed_trouble_over(self, row, by: int) -> str | None:
        inc = incident(int(row["ref"].split(":")[1]))
        # status first, before any await: two presses must not write to everyone twice
        if inc is None or not db.changes("UPDATE incidents SET status='fixed', by_id=? WHERE id=? AND status='real'", by, inc["id"]):
            return "Someone was faster."
        await self.calm(inc)
        self.telling = asyncio.create_task(self.tell(inc))       # up to 100 DMs, one a second: nobody waits for it
        return "Good news. Everyone who wrote about it gets a message."

    async def back_trouble_over(self, row, by: int, reason: str) -> str | None:
        return "OK. The bot asks again tomorrow."

    async def calm(self, inc) -> None:
        """Take it off the support card."""
        from .news import status
        news = self.bot.get_cog("News")
        await news.edit_status(remove=inc["issue"])
        s = status()
        if s["state"] == "issues" and not s["issues"]:
            await news.set_state("ok")

    async def tell(self, inc) -> int:
        """A DM to everyone who wrote about it."""
        ids = json.loads(inc["tickets"])
        marks = ",".join("?" * len(ids))
        users = [r["user_id"] for r in db.q(f"SELECT DISTINCT user_id FROM tickets WHERE id IN ({marks})", *ids)]
        told = 0
        for uid in users[:MAX_DMS]:
            try:
                user = self.bot.get_user(uid) or await self.bot.fetch_user(uid)
                await user.send(f"Good news: **{inc['issue']}** is fixed. If you still see it, rejoin the game "
                                "and tell us in your ticket.")
                told += 1
            except discord.HTTPException:
                pass
            await asyncio.sleep(1)
        return told

    # ---------------------------------------------------------------- once a day: is it fixed now?
    def ask_over(self, now: float | None = None, at_once: bool = False) -> list[int]:
        now, out = now or db.now(), []
        for inc in db.q("SELECT * FROM incidents WHERE status='real' ORDER BY id"):
            ref = f"trouble_over:{inc['id']}"
            before = signoff.last("trouble_over", ref) or signoff.last("trouble", f"trouble:{inc['id']}")
            if before is not None and before["state"] == "waits":
                continue
            since = (before["done_at"] if before is not None else None) or inc["opened"]
            if at_once or now - since >= ASK_AGAIN_H * 3600:
                title, body = words(inc)
                signoff.add("trouble_over", ref, 0, title, body, team="support")
                out.append(inc["id"])
        return out

    @tasks.loop(minutes=30)
    @guarded
    async def loop(self):
        self.ask_over()

    @loop.before_loop
    async def _ready(self):
        await self.bot.wait_until_ready()

    @commands.Cog.listener()
    async def on_game_updated(self, old: str, new: str):
        self.ask_over(at_once=True)          # a new version is out: maybe it fixed it


async def setup(bot):
    await bot.add_cog(Radar(bot))
