"""Tickets: the player talks to the bot in DMs, staff answer in one post in Staff HQ.

The way of a ticket: #support -> a topic -> a short form -> a post in #tickets. Everything staff type in that post goes
to the player; a line that starts with // stays between staff. A Trainee's first answers go to their buddy first, the
bot sends them after the yes.

The card on top of the post: what it is, who asks, their words, at most three buttons (**I'll take it**, the next step
for this topic, **Close**) and one menu with the rest.

Private tickets (about a staff member, or somebody in danger) live in #private-tickets: only Kian and Dalz see them.
Danger also rings them. Any ticket can be moved there with one press, what was said moves along.

Support Agent (only when the Help Center is off; no AI, nothing paid): when an instant answer fits, the bot tries it in
the DM first and hands over to a person when it does not help.

Only OPEN tickets have a post. On close the chat and the pictures are stored by the bot (asbot/transcripts.py) and the
post goes; staff read it in a private viewer. Timers: nobody answered for 12 hours = one more ping, for the Seniors and
the Head. Waiting for the player: a reminder after 24 hours, closed after 48.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import json
import re

import discord
from discord import app_commands
from discord.ext import commands, tasks

from .. import crew, db, missions as ms, names, opencloud, signoff, training
from ..core import (cfg, channel, embed, guarded, is_staff, launched, linked_roblox, log, log_staff, role, role_named,
                    roblox_group_rank, roblox_headshot, roblox_user, roblox_user_by_name, staff_only)
from ..renamer import rename_soon
from .. import cards, faq, helpcenter as hc, ticketlist, transcripts, ui
from . import helpcenter_ui as hcui, hq as hqmod
from ..faq import STOPWORDS
from .answers import AnswerModal
from .signoff import quote, short

NOTE_PREFIX = "//"
from ..ui import BRAND as BLUE, GOOD as GREEN, QUIET as GREY, WAIT as AMBER
WARN_AFTER = 24 * 3600
CLOSE_AFTER = 48 * 3600
CARD_FOOTER = "All you type here goes to the player. A line that starts with // is only for staff."
NONE = discord.AllowedMentions.none()
CARD_LOOK = 2            # raise it after a new look: every open ticket's card is drawn again, slowly
HUMAN_WORDS = {"human", "person", "staff", "someone", "agent", "mod", "admin", "moderator", "somebody"}
THANKS_WORDS = {"thanks", "thank", "ty", "tysm", "thx", "fixed", "worked", "sorted", "solved"}
NOT_WORDS = {"not", "didn't", "didnt", "still", "no", "isn't", "doesn't"}
AGENT = "Support Agent"   # the name + headset icon on support messages only (the bot's own avatar never changes)
AGENT_ICON: str | None = None   # app-emoji URL of assets/support_agent.png, set on start
HELPER_ON = "**The Support Agent is talking to them. Don't reply yet** (or press **Take over**)."


# Staff HQ desks (step 4). Off until launch day: tickets keep going to #inbox in the main server.
DESK_OF = {"help": "help_desk", "livery": "help_desk", "other": "help_desk", "purchase": "help_desk",
           "bug": "help_desk", "report": "reports", "appeal": "appeals", "staff": "staff_files", "danger": "staff_files"}
PRIVATE = ("staff", "danger")       # only Kian and Dalz see these
WAITS = ("reply", "purchase", "unban", "by_hand")       # (signoff kinds) one of us has to look first, the player can't do anything
ISSUE_TOPICS = ("help", "livery", "bug", "purchase", "other")   # topics where a known issue can be the answer
DESKS = {"help_desk": "Tickets", "reports": "Player reports", "appeals": "Appeals", "staff_files": "Private tickets"}
RESOLUTIONS = {"solved_staff": "It's solved", "solved_answer": "The Help Center had the answer",
               "dev_fix": "It needs a fix in the game", "duplicate": "We had this one already",
               "no_reply": "They don't answer any more", "spam": "Spam or a joke"}
REOPEN_DAYS = 7
SPAM_LIMIT, SPAM_DAYS, BLACKLIST_DAYS = 3, 30, 14
OWNERS = "Only the owners of the game can read"          # what a player is told about a private ticket


def hq_conf() -> dict:
    return cfg().get("hq") or {}


def desks_live() -> bool:
    from ..core import switch
    return switch("desks_live")


def staff_title(uid: int) -> str:
    """What the member sees next to a staff name: "Senior Support", or "Support Agent" for unseated staff."""
    s = crew.get(uid)
    if (s and s.status == "active") or hqmod.is_boss(uid) or uid in hqmod.devs():
        return hqmod.seat_title(s, uid)
    return AGENT


def helps(user) -> bool:
    """Who answers players and reads tickets: Player Support, the Heads, Kian, the Founders and the developers.
    Until launch day the old staff roles count too."""
    s = crew.get(user.id)
    if hqmod.is_boss(user.id) or user.id in hqmod.devs():
        return True
    if s is not None and s.status == "active":
        return s.team == "support" or s.rank in ("head", "ops")
    return not launched() and is_staff(user)


def may_read(user, t) -> bool:
    """A private ticket is only for Kian and Dalz, also when it is closed."""
    return hqmod.is_boss(user.id) if t["topic"] in PRIVATE else helps(user)


def resolution_of(tid: int) -> str | None:
    return db.kv_get(f"tres:{tid}")


def topics() -> dict[str, dict]:
    return {t["key"]: t for t in cfg()["support"]["topics"]}


def topic_label(key: str) -> str:
    return "Ban appeal" if key == "appeal" else topics().get(key, {}).get("label", key)


def ticket(tid: int):
    return db.one("SELECT * FROM tickets WHERE id=?", tid)


def open_ticket_for(user_id: int):
    return db.one("SELECT * FROM tickets WHERE user_id=? AND status!='closed' ORDER BY id DESC", user_id)


def drop_ticket(tid: int) -> None:
    """Undo a ticket that never got its inbox post, so it can't block the member."""
    db.run("DELETE FROM tickets WHERE id=?", tid)
    db.run("DELETE FROM kv WHERE key IN (?, ?, ?)", f"tbot:{tid}", f"tcard:{tid}", f"ticket_roblox:{tid}")


COOKIE = re.compile(r"_\|WARNING:-DO-NOT-SHARE-THIS|\.ROBLOSECURITY", re.IGNORECASE)
PW_GIVEN = re.compile(r"\b(?:password|passcode|pw)\s*[:=]\s*\S{4,}", re.IGNORECASE)
PW_IS = re.compile(r"\bpassword\s+is\s+(\S+)", re.IGNORECASE)


def has_secret(text: str) -> bool:
    """A password or a Roblox login cookie. Never relayed: the member gets a warning instead.
    "my password is wrong / not working" is normal talk; "my password is Plane2024" is not."""
    if not text:
        return False
    if COOKIE.search(text) or PW_GIVEN.search(text):
        return True
    for m in PW_IS.finditer(text):
        w = m.group(1).strip(".,!?\"'")
        if len(w) >= 6 and any(c.isdigit() for c in w) and any(c.isalpha() for c in w):
            return True
    return False


def is_command(text: str) -> bool:
    """`?close`, `?claim` ... are staff commands (asbot/cogs/staffcmds.py), never relayed to the member."""
    from .staffcmds import COMMANDS
    return text.startswith("?") and text[1:].split(" ", 1)[0].lower() in COMMANDS


def known_issue(text: str) -> str | None:
    """A known issue from the support card (/staff -> Known issues) that the member's text talks about."""
    from .news import all_issues
    words = {faq.stem(w) for w in faq.WORD.findall(text.lower())}
    for issue in all_issues():
        issue = issue.split(" · ")[0]
        keys = {faq.stem(w) for w in faq.WORD.findall(issue.lower()) if len(w) > 3 and w not in STOPWORDS
                and w not in ("issue", "issues", "problem", "problems")}
        if keys and len(keys & words) >= min(2, len(keys)):
            return issue
    return None


def issue_reply(issue: str) -> str:
    from .news import status
    nxt = status().get("next_update")
    return (f"Good news, we already know about this one: **{issue}**\n\nThe team is working on a fix"
            + (f" (next update: {nxt})" if nxt else "") + ". You don't need to do anything, and we'll let you know "
            "when it's fixed. Is that what you're seeing?")


def card_data(tid: int) -> dict:
    """What the staff card shows that isn't in the tickets table (problem, member profile, helper line)."""
    return db.kv_get(f"tcard:{tid}", {})


def set_card(tid: int, **changes) -> None:
    db.kv_set(f"tcard:{tid}", {**card_data(tid), **changes})


def helper_state(tid: int) -> dict:
    return db.kv_get(f"tbot:{tid}", {"shown": [], "said": ""})


def ticket_for_thread(thread_id: int):
    return db.one("SELECT * FROM tickets WHERE thread_id=?", thread_id)


def queue_position(tid: int) -> int:
    return db.one("SELECT COUNT(*) n FROM tickets WHERE status!='closed' AND first_reply IS NULL AND id<=?",
                  tid)["n"]


def eta_minutes() -> int:
    rows = db.q("SELECT first_reply - created d FROM tickets WHERE first_reply IS NOT NULL ORDER BY id DESC LIMIT 20")
    if not rows:
        return cfg()["support"]["queue_eta_fallback_min"]
    return max(1, round(sum(r["d"] for r in rows) / len(rows) / 60))


def eta_text() -> str:
    """ "about 15 minutes", "about 3 hours": how long the last answers took."""
    m = eta_minutes()
    if m < 90:
        return f"about {m} minute{'' if m == 1 else 's'}"
    return f"about {round(m / 60)} hours" if m < 36 * 60 else "a day or two"


def state_of(t) -> str:
    """What is going on with this ticket, in a few words."""
    if t["status"] == "closed":
        return "Closed"
    if t["status"] == "closing":
        return "We asked them if it's solved"
    if t["status"] == "bot":
        return "The bot helps them first"
    if waits_for_boss(t["id"]):
        return "Kian or Dalz looks at it"
    return "Waits for the player" if t["status"] == "waiting" else "Waits for our answer"


def title_of(t, user_name: str) -> str:
    return f"{t['id']:04d} {topic_label(t['topic'])}, {user_name}"[:100]


def tag_names(t) -> list[str]:
    tags = ["Waiting" if t["status"] in ("waiting", "closing", "bot") else "Open"]
    if t["claimed_by"]:
        tags.append("Claimed")
    if t["priority"] == "urgent":
        tags.append("Urgent")
    if t["topic"] == "purchase":
        tags.append("Purchase")
    if db.kv_get(f"ticket_qa:{t['id']}") or db.kv_get(f"ticket_dev:{t['id']}"):
        tags.append("With QA")
    return tags[:5]


async def gather_profile(guild: discord.Guild, user: discord.abc.User, typed: str | None = None) -> dict:
    """Everything the member box on the staff card shows, looked up once when the ticket opens."""
    member = guild.get_member(user.id)
    p = {"id": user.id, "name": user.name, "created": int(user.created_at.timestamp()),
         "joined": int(member.joined_at.timestamp()) if member and member.joined_at else None,
         "verified_role": bool(member and role(guild, "verified") in member.roles), "roblox": None}
    try:
        found = await linked_roblox(guild, user)
        how = found[2] if found else None
        if not found and typed:
            hit = await roblox_user_by_name(typed)
            found, how = ((hit["id"], hit["name"], "typed, not verified") if hit else None), "typed, not verified"
            p["typed"] = typed[:20]
        if found:
            rid, rname = found[0], found[1]
            info = await roblox_user(rid) or {}
            ban = await opencloud.get_ban(rid)
            p["roblox"] = {"id": rid, "name": rname, "display": info.get("displayName") or rname, "how": how,
                           "since": (info.get("created") or "")[:10],
                           "rank": await roblox_group_rank(rid, cfg()["game"]["group_id"]),
                           "ban": (ban.get("displayReason") or "no reason given") if ban else None,
                           "thumb": await roblox_headshot(rid)}
    except Exception as e:  # noqa: BLE001 - Roblox being slow must never block a ticket
        log.warning("ticket profile: %s", e)
    return p


def member_text(p: dict, past: int) -> str:
    """Who is asking, one fact per line."""
    lines = [names.who(p["id"])]
    r = p.get("roblox")
    if r:
        how = {"verified": "linked", "verified with Bloxlink": "linked", "from their nickname": "from their nickname"}.get(
            r["how"], "they typed it, not checked")
        name = r["name"] if r["display"] == r["name"] else f"{r['display']} (@{r['name']})"
        lines += [f"Roblox: [{name}](https://www.roblox.com/users/{r['id']}/profile), {how}", f"-# Roblox ID `{r['id']}`"]
        if r.get("rank"):
            lines.append(f"-# {r['rank']} in the group")
        if r.get("ban"):
            lines.append(f"**Banned in the game:** {r['ban']}")
    elif p.get("typed"):
        lines.append(f"Roblox: they typed **{discord.utils.escape_markdown(p['typed'])}**, the bot can't find it")
    else:
        lines.append("Roblox: not linked")
    lines.append(f"-# Discord account made <t:{p['created']}:R>")
    if p.get("joined"):
        lines.append(f"-# In the server since <t:{p['joined']}:R>")
    lines.append(f"-# {past} ticket{'s' if past != 1 else ''} before this one" if past else "-# Their first ticket")
    return "\n".join(lines)


def waits_for_boss(tid: int) -> bool:
    """Handed in to Kian and Dalz, and nobody looked at it yet."""
    return any(signoff.open_for(kind, f"ticket:{tid}") for kind in WAITS if kind != "reply")


def waits_for_us(tid: int) -> bool:
    """Somebody on staff has to look first (Kian or Dalz, or the buddy of a Trainee). Nobody waits for the player then."""
    return any(signoff.open_for(kind, f"ticket:{tid}") for kind in WAITS)


def private_hello(tid: int, topic: str) -> list:
    """What a player gets back in a private ticket. Danger: first what helps right now, whatever we do after."""
    if topic == "danger":
        return [cards.title("We got your message", "You did the right thing."),
                cards.divider(),
                cards.text("**In danger right now?**\nGo to an adult near you, or call your emergency number.\n"
                           "Europe and the UK: 112. US and Canada: 911."),
                cards.text("**Not feeling okay?**\nYou can talk to somebody for free: findahelpline.com has a number for "
                           "every country."),
                cards.divider(),
                cards.text("Want to tell us more? Reply right here. " + OWNERS + " it.")]
    return [cards.title(f"Thanks for telling us, ticket {tid:04d}", OWNERS + " this one."),
            cards.divider(),
            cards.text("Want to add something? Reply right here. Their answer comes here too."),
            cards.row(TicketButton("uclose", tid))]


def suggestion(t, d: dict) -> dict | None:
    """Best instant answer a person could send in one click (not while the agent is on, not one it tried)."""
    if t["status"] in ("bot", "closing", "closed") or d.get("suggest_sent"):
        return None
    tried = {faq.own_id(a) or a for a in d.get("tried") or []}
    return faq.match(f"{d.get('problem', '')} {d.get('extra', '')}", skip=tried)


def reader(uid: int) -> str:
    """Who reads a Trainee's answers before the player gets them, in words: their buddy, or whoever is there."""
    tr = training.running(uid)
    return signoff.looks("reply", uid, "support", tr["buddy_id"] if tr else None)


def answer_form(tid: int, text: str = "") -> AnswerModal:
    """**Save an answer** from a ticket: the player's problem and what we wrote last are in it already."""
    t = ticket(tid)
    return AnswerModal(card_data(tid).get("problem", ""), text or db.kv_get(f"tlast:{tid}", ""), t["topic"] if t else "", tid=tid)


# what usually comes next for this topic: one button on the card
NEXT = {"bug": "qa", "purchase": "hand", "appeal": "hand"}


def staff_card(t) -> discord.ui.LayoutView:
    """The card on top of every ticket: what it is, who asks and what they wrote. Three buttons at most, the rest is
    in one menu."""
    tid, d = t["id"], card_data(t["id"])
    p = d.get("profile") or {"id": t["user_id"], "name": str(t["user_id"]), "created": int(t["created"])}
    past = sum(1 for r in db.q("SELECT topic FROM tickets WHERE user_id=? AND status='closed'", t["user_id"])
               if t["topic"] in PRIVATE or r["topic"] not in PRIVATE)          # (no hint about a private one)
    lines = [f"**{state_of(t)}**"]
    if t["priority"] == "urgent":
        lines.append("**Urgent**")
    if t["claimed_by"]:
        lines.append(f"{names.who(t['claimed_by'])} has it")
    if t["topic"] in PRIVATE:
        lines.append("Only Kian and Dalz see this one")
    lines.append(f"-# Came in <t:{int(t['created'])}:R>")
    who = cards.text(member_text(p, past))
    thumb = (p.get("roblox") or {}).get("thumb")
    problem = (d.get("problem") or "-")[:1500] + (f"\n{d['extra'][:400]}" if d.get("extra") else "")
    btns = []
    if t["status"] == "bot":
        btns.append(TicketButton("takeover", tid))
    elif not t["claimed_by"]:
        btns.append(TicketButton("claim", tid))
    if t["topic"] in NEXT:
        btns.append(TicketButton(NEXT[t["topic"]], tid))
    btns.append(TicketButton("close", tid))
    sug = None if d.get("hc_tried") else suggestion(t, d)       # they read the Help Center already: no second round
    notes = [n for n in (d.get("helper"), d.get("flag")) if n]
    return cards.CardView(cards.container(
        cards.title(f"{topic_label(t['topic'])}, ticket {tid:04d}", "\n".join(lines)),
        cards.divider(),
        discord.ui.Section(who, accessory=discord.ui.Thumbnail(thumb)) if thumb else who,
        cards.divider(),
        cards.text(problem),
        cards.text("\n".join(notes)) if notes else None,
        cards.pick(f"**The bot knows an answer**\n{short(sug['answer'], 200)}", TicketButton("suggest", tid)) if sug else None,
        cards.divider(),
        cards.row(*btns),
        cards.row(TicketMenu(t, past)),
        cards.small(CARD_FOOTER)))


def link_copy(src: discord.Message, copy: discord.Message, tid: int, side: str) -> None:
    """Remember that `copy` is the relayed version of `src` (side = who wrote the original)."""
    db.run("INSERT OR REPLACE INTO relay_map(src, dst_channel, dst, ticket_id, side) VALUES(?, ?, ?, ?, ?)",
           src.id, copy.channel.id, copy.id, tid, side)


# ---------- persistent controls (survive restarts) ----------

async def say(it: discord.Interaction, head: str, body: str = "", *buttons) -> None:
    """One short private answer. The post it was pressed in is gone by now (the ticket moved)? Then it comes as a message."""
    view = cards.note(head, body, *buttons)
    try:
        await cards.show(it, view)
    except discord.NotFound:
        if it.guild_id is None:
            raise
        try:
            await it.user.send(view=view)
        except discord.HTTPException as e:
            log.info("ticket answer to %s: %s", it.user.id, e)


class TicketButton(discord.ui.DynamicItem[discord.ui.Button], template=r"asbot:t:(?P<action>[a-z]+):(?P<id>\d+)"):
    LABELS = {"claim": ("I'll take it", discord.ButtonStyle.primary),
              "takeover": ("Take over", discord.ButtonStyle.primary),
              "qa": ("Send to QA", discord.ButtonStyle.secondary),
              "hand": ("Hand in", discord.ButtonStyle.secondary),
              "close": ("Close", discord.ButtonStyle.secondary),
              "suggest": ("Send it", discord.ButtonStyle.secondary),
              "unban": ("Unban in the game", discord.ButtonStyle.success),
              "uclose": ("Close my ticket", discord.ButtonStyle.secondary),
              # on cards from before this one: they still do what they say
              "force": ("Close", discord.ButtonStyle.secondary), "dev": ("Send to devs", discord.ButtonStyle.secondary),
              "save": ("Save your answer", discord.ButtonStyle.secondary)}

    def __init__(self, action: str, tid: int):
        label, style = self.LABELS.get(action, ("Open", discord.ButtonStyle.secondary))
        super().__init__(discord.ui.Button(label=label, style=style, custom_id=f"asbot:t:{action}:{tid}"))
        self.action, self.tid = action, tid

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["action"], int(match["id"]))

    async def callback(self, interaction: discord.Interaction):
        cog: Tickets = interaction.client.get_cog("Tickets")
        if self.action == "uclose":
            t = ticket(self.tid)
            if t is None or t["status"] == "closed":
                return await interaction.response.send_message("This ticket is closed.", ephemeral=True)
            if interaction.user.id != t["user_id"]:
                return await interaction.response.send_message("Not your ticket.", ephemeral=True)
            await interaction.response.send_message("Closing your ticket...")
            return await cog.close(t, by=interaction.user, reason="closed by the member")
        await cog.act(interaction, self.action, self.tid)


class TicketMenu(discord.ui.DynamicItem[discord.ui.Select], template=r"asbot:tm:(?P<id>\d+)"):
    """Everything else you can do with a ticket, each with one line that says what it does."""

    def __init__(self, t, past: int = 0):
        tid = t["id"]
        topic = t["topic"]
        opts = [("drop", "Give it back", "Somebody else takes it.") if t["claimed_by"] else None,
                ("qa", "It's a bug: send it to QA", "The testers try it too.") if topic not in ("bug", "appeal", "report",
                                                                                                *PRIVATE) else None,
                ("hand", "Hand it in to Kian and Dalz", "Only they can fix this one.") if topic not in (
                    "purchase", "appeal", *PRIVATE) else None,
                ("normal", "It's not urgent any more", "Back to normal.") if t["priority"] == "urgent" else
                ("urgent", "It's urgent", "It gets the word Urgent."),
                ("save", "Save your answer", "The next player gets it at once.") if topic not in ("appeal", "report", *PRIVATE) else None,
                ("past", f"Their {past} older ticket{'s' if past != 1 else ''}", "What they asked before.") if past else None,
                ("private", "Only Kian and Dalz", "It's about somebody on staff, or very private.")
                if topic not in PRIVATE else None,
                ("danger", "Emergency", "Somebody is in danger. It rings Kian and Dalz.") if topic != "danger" else None,
                ("dev", "Straight to the developers", "Only for Kian and Dalz.") if topic not in ("report", "appeal", *PRIVATE)
                else None]
        super().__init__(discord.ui.Select(custom_id=f"asbot:tm:{tid}", placeholder="Something else", options=[
            discord.SelectOption(label=o[1], description=o[2], value=o[0]) for o in opts if o]))
        self.tid = tid

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        t = ticket(int(match["id"]))
        return cls(t if t is not None else {"id": int(match["id"]), "topic": "other", "claimed_by": None,
                                            "priority": "normal"}, 1)

    async def callback(self, interaction: discord.Interaction):
        cog: Tickets = interaction.client.get_cog("Tickets")
        await cog.act(interaction, self.item.values[0], self.tid)
        await cog.refresh(self.tid)          # the menu shows its own words again


class CloseSelect(discord.ui.DynamicItem[discord.ui.Select], template=r"asbot:tx:(?P<id>\d+)"):
    """Close: one question, one menu."""

    def __init__(self, tid: int):
        super().__init__(discord.ui.Select(custom_id=f"asbot:tx:{tid}", placeholder="Pick one", options=[
            discord.SelectOption(label="Ask the player first", value="ask",
                                 description="It closes when they say yes, or by itself after a day."),
            *[discord.SelectOption(label=v, value=k) for k, v in RESOLUTIONS.items()]]))
        self.tid = tid

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["id"]))

    async def callback(self, interaction: discord.Interaction):
        await interaction.client.get_cog("Tickets").close_pick(interaction, self.tid, self.item.values[0])


def close_card(tid: int) -> cards.CardView:
    return cards.CardView(cards.container(
        cards.title(f"Close ticket {tid:04d}", "How did it end?"), cards.row(CloseSelect(tid)),
        cards.small("Not sure? Pick the first one: the bot asks the player.")), timeout=900)


class HandModal(discord.ui.Modal):
    """Only Kian and Dalz can fix it: what they need to know, in your own words."""

    def __init__(self, t):
        appeal = t["topic"] == "appeal"
        super().__init__(title="What do you think?" if appeal else "Hand it in", timeout=1800)
        self.tid = t["id"]
        self.words = discord.ui.TextInput(
            style=discord.TextStyle.paragraph, min_length=10, max_length=900,
            placeholder="First time. Says sorry. The video is clear." if appeal else
            "Gold Pass, yesterday evening. Not there after a rejoin. Picture of My Transactions is in the ticket.")
        self.add_item(discord.ui.Label(
            text="Would you let them back in?" if appeal else "What is it, and what did you try?", component=self.words,
            description="Kian or Dalz reads this and decides." if appeal else "Kian or Dalz reads this and fixes it."))

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.client.get_cog("Tickets").hand_in(interaction, self.tid, str(self.words))


class DangerModal(discord.ui.Modal, title="Emergency"):
    def __init__(self, tid: int):
        super().__init__(timeout=1800)
        self.tid = tid
        self.what = discord.ui.TextInput(max_length=200, min_length=3, placeholder="Like: they say they will hurt themselves")
        self.add_item(discord.ui.Label(text="What is happening? One line.", component=self.what,
                                       description="It rings Kian and Dalz. Only they see the ticket from then on."))

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.client.get_cog("Tickets").danger(interaction, self.tid, str(self.what))


class ConfirmClose(discord.ui.DynamicItem[discord.ui.Button], template=r"asbot:tc:(?P<id>\d+):(?P<ans>yes|no)"):
    def __init__(self, tid: int, ans: str):
        label, style = (("Yes, close it", discord.ButtonStyle.success) if ans == "yes"
                        else ("No, I still need help", discord.ButtonStyle.secondary))
        super().__init__(discord.ui.Button(label=label, style=style, custom_id=f"asbot:tc:{tid}:{ans}"))
        self.tid, self.ans = tid, ans

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["id"]), match["ans"])

    async def callback(self, interaction: discord.Interaction):
        cog: Tickets = interaction.client.get_cog("Tickets")
        t = ticket(self.tid)
        if not t or t["user_id"] != interaction.user.id or t["status"] != "closing":
            return await interaction.response.send_message("This ticket isn't waiting on you.", ephemeral=True)
        if self.ans == "yes":
            await interaction.response.edit_message(content="Great, closing it now.", view=None)
            return await cog.close(t, by=interaction.user, reason="closed, the member confirmed it's solved")
        db.run("UPDATE tickets SET status='open', last_activity=?, handed=COALESCE(handed, ?) WHERE id=?",
               db.now(), db.now(), t["id"])
        await interaction.response.edit_message(content="Got it, it stays open. Tell us what's still wrong here.",
                                                view=None)
        thread = await cog.fetch_thread(t["thread_id"])
        if thread:
            await thread.send("The player says it's **not solved yet**.")
        await cog.refresh(t["id"])


class RateButton(discord.ui.DynamicItem[discord.ui.Button], template=r"asbot:rate:(?P<id>\d+):(?P<score>[1-5])"):
    def __init__(self, tid: int, score: int):
        super().__init__(discord.ui.Button(label="★" * score, style=discord.ButtonStyle.secondary,
                                           custom_id=f"asbot:rate:{tid}:{score}"))
        self.tid, self.score = tid, score

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["id"]), int(match["score"]))

    async def callback(self, interaction: discord.Interaction):
        t = ticket(self.tid)
        if not t or t["user_id"] != interaction.user.id:
            return await interaction.response.send_message("Not your ticket.", ephemeral=True)
        if t["rating"]:
            return await interaction.response.send_message("You already rated this one. Thanks!", ephemeral=True)
        db.run("UPDATE tickets SET rating=? WHERE id=?", self.score, self.tid)
        await interaction.response.edit_message(content=f"Thanks! You rated this {'★' * self.score}.", view=None)
        cog = interaction.client.get_cog("Tickets")
        await log_staff(cog.guild, f"Ticket {self.tid:04d} rated {'★' * self.score} by the member", kind="Tickets",
                        event="ticket_rated")
        if self.score <= 2:
            await cog.low_rating(t, self.score)


class AssistButton(discord.ui.DynamicItem[discord.ui.Button], template=r"asbot:ta:(?P<id>\d+):(?P<ans>fixed|not|human|known)"):
    """The member's buttons under a support helper suggestion (in their DMs)."""
    LABELS = {"fixed": ("That fixed it", discord.ButtonStyle.success),
              "known": ("Yes, that's it", discord.ButtonStyle.success),
              "not": ("Still broken", discord.ButtonStyle.secondary),
              "human": ("Talk to a person", discord.ButtonStyle.secondary)}

    def __init__(self, tid: int, ans: str):
        label, style = self.LABELS[ans]
        super().__init__(discord.ui.Button(label=label, style=style, custom_id=f"asbot:ta:{tid}:{ans}"))
        self.tid, self.ans = tid, ans

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["id"]), match["ans"])

    async def callback(self, interaction: discord.Interaction):
        cog: Tickets = interaction.client.get_cog("Tickets")
        t = ticket(self.tid)
        if not t or t["user_id"] != interaction.user.id or t["status"] != "bot":
            return await interaction.response.send_message("A person is already looking at this one, just reply "
                                                           "here.", ephemeral=True)
        await interaction.response.defer()
        try:
            await interaction.message.edit(view=None)   # one answer per suggestion
        except discord.HTTPException:
            pass
        await cog.member_said(t, self.LABELS[self.ans][0])
        if self.ans in ("fixed", "known"):
            await cog.helper_fixed(t)
        elif self.ans == "not":
            await cog.helper_next(t, "")
        else:
            await cog.handoff(t, "the member asked for a person")


def _wants_templates(text: str) -> bool:
    from .community import wants_templates
    return wants_templates(text)


def _livery_pick() -> discord.ui.Select:
    """The livery template menu, for answers about templates (ticket 0054)."""
    from .community import LiveryPick
    return LiveryPick()


def helper_view(tid: int) -> discord.ui.View:
    v = discord.ui.View(timeout=None)
    for a in ("fixed", "not", "human"):
        v.add_item(AssistButton(tid, a))
    return v


class SaveFixButton(discord.ui.DynamicItem[discord.ui.Button], template=r"asbot:tfa:(?P<id>\d+)"):
    """On a closed ticket in the Tickets log: no instant answer covered it, so offer to save the fix."""
    def __init__(self, tid: int):
        super().__init__(discord.ui.Button(label="Save it as a Help Center answer", style=discord.ButtonStyle.primary,
                                           custom_id=f"asbot:tfa:{tid}"))
        self.tid = tid

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["id"]))

    async def callback(self, interaction: discord.Interaction):
        if not helps(interaction.user):
            return await interaction.response.send_message("This is for Player Support.", ephemeral=True)
        await interaction.response.send_modal(answer_form(self.tid))


class ReopenButton(discord.ui.DynamicItem[discord.ui.Button], template=r"asbot:tro:(?P<id>\d+)"):
    def __init__(self, tid: int):
        super().__init__(discord.ui.Button(label=f"Reopen ticket {tid:04d}", style=discord.ButtonStyle.primary,
                                           custom_id=f"asbot:tro:{tid}"))
        self.tid = tid

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["id"]))

    async def callback(self, interaction: discord.Interaction):
        old = ticket(self.tid)
        if not old or old["user_id"] != interaction.user.id:
            return await interaction.response.send_message("Not your ticket.", ephemeral=True)
        await interaction.response.defer(ephemeral=True, thinking=True)
        await interaction.client.get_cog("Tickets").reopen(interaction, old)


def summary_card(t) -> discord.Embed:
    """Header of a closed ticket in the viewer."""
    mins = round(((t["closed"] or db.now()) - t["created"]) / 60)
    dur = f"{mins} min" if mins < 120 else f"{round(mins / 60, 1)} h"
    e = embed(f"{topic_label(t['topic'])}, ticket {t['id']:04d}", colour=discord.Colour(GREY))
    e.add_field(name="Player", value=names.who(t["user_id"]))
    e.add_field(name="Who helped", value=names.who(t["claimed_by"]) if t["claimed_by"] else "Nobody")
    e.add_field(name="Stars", value=str(t["rating"]) + " of 5" if t["rating"] else "None yet")
    e.add_field(name="Opened", value=f"<t:{int(t['created'])}:f>")
    e.add_field(name="Open for", value=dur)
    return e


def user_view(tid: int) -> discord.ui.View:
    v = discord.ui.View(timeout=None)
    v.add_item(TicketButton("uclose", tid))
    return v


def rating_view(tid: int) -> discord.ui.View:
    v = discord.ui.View(timeout=None)
    for s in range(1, 6):
        v.add_item(RateButton(tid, s))
    return v


# ---------- opening ----------
def knows_roblox(interaction: discord.Interaction) -> bool:
    """Linked or verified members aren't asked for their Roblox username (the staff card shows it)."""
    verified = role(interaction.guild, "verified") if interaction.guild else None
    return bool(db.one("SELECT 1 FROM links WHERE discord_id=?", interaction.user.id)
                or (verified and verified in getattr(interaction.user, "roles", [])))


# topic -> (one more question, must they answer it?)
EXTRA = {"purchase": ("Item name and when you bought it", False), "report": ("Who is it? (Roblox or Discord name)", True),
         "bug": ("Where in the game it happens", False), "livery": ("Image ID or livery name (if you have one)", False),
         "staff": ("Who is it about?", False), "danger": ("Who is it about? (a name, if you know it)", False)}


class IssueModal(discord.ui.Modal):
    """The topic's short form. `tried` = Help Center answers that didn't help (shown to staff on the ticket);
    `check` = look for a fitting answer / known issue before the ticket opens (Help Center on)."""

    def __init__(self, topic: dict, known_roblox: bool = False, tried=(), check: bool = False):
        super().__init__(title=topic["label"][:45])
        self.topic = topic
        key = topic["key"]
        self.tried, self.check = list(tried), check
        extra, must = EXTRA.get(key, (None, False))
        last = hc.get(self.tried[-1]) if self.tried else None
        hint = f'You tried "{last["title"]}". What happens instead?'[:100] if last else None
        if key == "danger":
            hint = "In danger right now? Call your emergency number first."
        self.details = discord.ui.TextInput(label="What's happening?" if key == "danger" else "What's going on?",
                                            style=discord.TextStyle.paragraph, min_length=3 if key == "danger" else 10,
                                            max_length=1500, placeholder=hint)
        self.add_item(self.details)
        self.username = None
        if not known_roblox and key not in PRIVATE:   # verified members aren't asked: the card already shows their account
            self.username = discord.ui.TextInput(label="Your Roblox username", required=False, max_length=20)
            self.add_item(self.username)
        self.extra = None
        if extra:
            self.extra = discord.ui.TextInput(label=extra, required=must, max_length=200)
            self.add_item(self.extra)
        self.proof = None
        if key == "report":   # nice to have, never a must: staff can ask for it
            self.proof = discord.ui.TextInput(label="Proof, if you have it (a link)", required=False, max_length=300)
            self.add_item(self.proof)

    async def on_submit(self, interaction: discord.Interaction):
        details = self.details.value
        if self.proof is not None and self.proof.value.strip():
            details += f"\n**Proof:** {self.proof.value.strip()}"
        extra = self.extra.value if self.extra else ""
        username = self.username.value if self.username else ""
        if self.check and hc.enabled() and self.topic["key"] not in PRIVATE:
            return await hcui.after_form(interaction, self.topic["key"], details, extra, username, self.tried)
        await interaction.response.defer(ephemeral=True, thinking=True)
        await interaction.client.get_cog("Tickets").open(interaction, self.topic["key"], details, extra, username,
                                                         tried=self.tried)


async def start_topic(interaction: discord.Interaction, key: str, words: str = ""):
    """A member starts on a topic: the Help Center's fixes first (when it has any), else the short form.
    `words` = what they already wrote somewhere else (a post in #ideas): the form opens with it, no list first."""
    cog = interaction.client.get_cog("Tickets")
    blocked = cog.blocked_reason(interaction.user, key) if cog else "Support isn't running right now. Try again in a minute."
    if blocked:
        return await interaction.response.send_message(blocked, ephemeral=True)
    if not words and hc.enabled() and hc.has_topic(key):   # Help Center: the fix first, the form only if it doesn't help
        return await interaction.response.send_message(view=hcui.list_card(key), ephemeral=True)
    form = IssueModal(topics()[key], knows_roblox(interaction))
    if words:
        form.details.default = words[:1500]
    await interaction.response.send_modal(form)


class AppealModal(discord.ui.Modal, title="Game ban appeal"):
    username = discord.ui.TextInput(label="Your Roblox username", max_length=20)
    why = discord.ui.TextInput(label="Why should we unban you?", style=discord.TextStyle.paragraph,
                               min_length=20, max_length=1500)

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)
        await interaction.client.get_cog("Tickets").open(interaction, "appeal", self.why.value, "",
                                                          self.username.value)


class TopicSelect(discord.ui.Select):
    def __init__(self):
        super().__init__(placeholder="What do you need help with?", custom_id="asbot:support:topic", options=[
            discord.SelectOption(label=t["label"], description=t.get("description"), value=t["key"])
            for t in cfg()["support"]["topics"]])

    async def callback(self, interaction: discord.Interaction):
        await start_topic(interaction, self.values[0])


class AppealButton(discord.ui.Button):
    def __init__(self):
        super().__init__(label="Appeal a game ban", style=discord.ButtonStyle.secondary,
                         custom_id="asbot:support:appeal")

    async def callback(self, interaction: discord.Interaction):
        blocked = interaction.client.get_cog("Tickets").blocked_reason(interaction.user)
        if blocked:
            return await interaction.response.send_message(blocked, ephemeral=True)
        await interaction.response.send_modal(AppealModal())


class ApplyButton(discord.ui.Button):
    def __init__(self):
        super().__init__(label="Apply for staff", style=discord.ButtonStyle.secondary,
                         custom_id="asbot:support:apply")

    async def callback(self, interaction: discord.Interaction):
        await interaction.client.get_cog("Hiring").show_open(interaction)


class SupportCard(cards.CardView):
    """#support: banner, steps, the topic menu, then appeals and applications. No coloured edge: when
    the game has problems (`accent` set by news.render_status) the status lines are as big as the rest."""

    def __init__(self, status_line: str = "", accent: int | None = None):
        problem = accent is not None
        status = None
        if status_line:
            status = cards.text(status_line) if problem else cards.small(status_line.replace("\n", "\n-# "))
        super().__init__(cards.container(
            cards.title("Support", "Stuck, found a bug, or missing a purchase? We'll sort it out."),
            status,
            cards.divider(),
            cards.text("**1.** Pick a topic below\n"
                       "**2.** Pick your problem: the fix shows straight away\n"
                       "**3.** Still stuck? Tell us, and a person helps you in your DMs" if hc.enabled() else
                       "**1.** Pick a topic below\n"
                       "**2.** Describe the problem in a sentence or two\n"
                       "**3.** Our Support Agent replies in your DMs straight away, and a person joins if it can't fix it"),
            cards.row(TopicSelect()),
            cards.divider(),
            cards.section("Something else", "Banned in game and think it was a mistake? Want to join the team?"),
            cards.row(AppealButton(), ApplyButton()),
            cards.divider(),
            cards.small("Keep DMs from server members on, and please don't DM staff directly."),
            accent=accent if accent is not None else ui.SLATE, banner_name="support"))


class Tickets(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        bot.add_view(SupportCard())
        bot.add_dynamic_items(TicketButton, TicketMenu, CloseSelect, RateButton, ConfirmClose, AssistButton,
                              transcripts.ViewButton, transcripts.HistoryButton, SaveFixButton,
                              ticketlist.BrowseButton, ReopenButton, *hcui.ITEMS)
        self._dm_nag: dict[int, float] = {}
        self.save_menu = app_commands.ContextMenu(name="Save as an answer", callback=self.save_answer)
        self.save_menu.default_permissions = discord.Permissions(moderate_members=True)
        bot.tree.add_command(self.save_menu)
        self.timers.start()

    def cog_unload(self):
        self.timers.cancel()
        self.bot.tree.remove_command(self.save_menu.name, type=self.save_menu.type)

    async def save_answer(self, interaction: discord.Interaction, message: discord.Message):
        if not helps(interaction.user):
            return await interaction.response.send_message("This is for Player Support.", ephemeral=True)
        text = message.content or (message.embeds[0].description if message.embeds else "") or ""
        if text.startswith(NOTE_PREFIX):
            text = text[len(NOTE_PREFIX):].strip()
        if not text:
            return await interaction.response.send_message("That message has no text to save.", ephemeral=True)
        t = ticket_for_thread(interaction.channel_id) if isinstance(interaction.channel, discord.Thread) else None
        await interaction.response.send_modal(answer_form(t["id"], text) if t else AnswerModal("", text))

    @property
    def guild(self) -> discord.Guild:
        return self.bot.get_guild(self.bot.guild_id)

    async def fetch_thread(self, tid: int | None):
        if not tid:
            return None
        th = self.guild.get_thread(tid)
        if th:
            return th
        try:
            return await self.bot.fetch_channel(tid)
        except discord.HTTPException:
            return None

    # ---------- desks (main #inbox now, Staff HQ desks from launch day) ----------
    def hq(self) -> discord.Guild | None:
        gid = hq_conf().get("guild_id")
        return self.bot.get_guild(int(gid)) if gid else None

    def desk(self, topic: str):
        """Where a new ticket goes. HQ desks only once desks_live is on; #inbox stays the fallback."""
        g = self.hq()
        if desks_live() and g:
            f = channel(g, DESK_OF.get(topic, "help_desk"))
            if isinstance(f, discord.ForumChannel):
                return f
        return channel(self.guild, "inbox") if self.guild else None

    def desk_ids(self) -> set[int]:
        """Every forum a ticket post can live in (old tickets keep working after the switch)."""
        ids = set()
        inbox = channel(self.guild, "inbox") if self.guild else None
        if inbox:
            ids.add(inbox.id)
        g = self.hq()
        for key in DESKS:
            f = channel(g, key) if g else None
            if f:
                ids.add(f.id)
        return ids

    def may_handle(self, user: discord.abc.User, t) -> str | None:
        """None = this person may work on this ticket. Else one line that says why not."""
        if db.kv_get(f"ticket_actor:{t['id']}") == user.id:
            return "You gave this punishment, so somebody else looks at the appeal."
        if hqmod.is_boss(user.id):
            return None
        if t["topic"] in PRIVATE:
            return "Only Kian and Dalz look at this one."
        m = self.guild.get_member(user.id) if self.guild else None
        if not helps(m or user):
            return "Tickets are for Player Support."
        s = crew.get(user.id)
        if t["topic"] == "appeal" and desks_live() and not (
                s and s.status == "active" and (s.rank in ("head", "ops") or s.team == "support" and s.level >= crew.LEVEL["senior"])):
            return "Appeals are for Senior Support and the Heads."
        return None

    def desk_tickets(self, desk: str):
        topics_here = [k for k, v in DESK_OF.items() if v == desk]
        marks = ",".join("?" * len(topics_here))
        return db.q(f"SELECT * FROM tickets WHERE status NOT IN ('closed','bot') AND topic IN ({marks}) ORDER BY id",
                    *topics_here)

    # ---------- pressing something on a ticket ----------
    async def act(self, it: discord.Interaction, action: str, tid: int) -> None:
        """Every button and every line of the menu ends here."""
        t = ticket(tid)
        if t is None or t["status"] == "closed":
            return await say(it, "This ticket is closed")
        no = self.may_handle(it.user, t)
        if no:
            return await say(it, no)
        fn = getattr(self, f"do_{action}", None)
        if fn is None:
            return await say(it, "That button is gone", "The card has a new one for it.")
        await fn(it, t)

    def may_claim(self, uid: int, t) -> str | None:
        """None = they can take it. Else one line that says why not."""
        s = crew.get(uid)
        if t["topic"] == "report" and ms.answers_read(uid):
            return "Reports come after your first 3 answers to players. A normal ticket is fine."
        if t["claimed_by"] and t["claimed_by"] != uid and not (hqmod.is_boss(uid) or s and s.level >= crew.LEVEL["senior"]):
            return f"{names.plain(t['claimed_by'])} has it already."
        return None

    async def claim(self, uid: int, t) -> None:
        db.run("UPDATE tickets SET claimed_by=? WHERE id=?", uid, t["id"])
        set_card(t["id"], since=db.now())
        await self.refresh(t["id"])

    async def do_claim(self, it, t) -> None:
        uid = it.user.id
        no = self.may_claim(uid, t)
        if no:
            return await say(it, "Not this one", no)
        await cards.wait(it)
        await self.claim(uid, t)
        await say(it, "It's yours", "Type your answer in the ticket. The bot sends it to the player.\n\n"
                  + (f"{reader(uid)} reads your first answers before they go out." if ms.answers_read(uid) else
                     "It works for them? Press **Close**."))

    async def do_drop(self, it, t) -> None:
        if t["claimed_by"] != it.user.id and not hqmod.is_boss(it.user.id):
            return await say(it, "This one isn't yours", "So there is nothing to give back.")
        await cards.wait(it)
        db.run("UPDATE tickets SET claimed_by=NULL WHERE id=?", t["id"])
        await say(it, "OK, somebody else takes it")

    async def do_takeover(self, it, t) -> None:
        if t["status"] != "bot":
            return await say(it, "The bot isn't on this one")
        await cards.wait(it)
        member = self.guild.get_member(it.user.id) or it.user
        db.run("UPDATE tickets SET claimed_by=COALESCE(claimed_by, ?) WHERE id=?", it.user.id, t["id"])
        await self.handoff(t, "taken over", by=member)
        await say(it, "It's yours", "Type your answer in the ticket.")

    async def do_suggest(self, it, t) -> None:
        sug = suggestion(t, card_data(t["id"]))
        if not sug:
            return await say(it, "That answer is gone")
        if ms.answers_read(it.user.id):
            return await say(it, "Not yet", f"Copy it, make it yours and type it in the ticket. {reader(it.user.id)} reads it first.")
        await cards.wait(it)
        member = self.guild.get_member(it.user.id) or it.user
        thread = await self.fetch_thread(t["thread_id"])
        set_card(t["id"], suggest_sent=True)
        ok = await self.relay_staff(t, member, sug["answer"], [])
        if ok:
            faq.counted(sug)
            if thread:
                await thread.send(f"{names.who(it.user.id)} sent this answer:\n{quote(sug['answer'], 1500)}", allowed_mentions=NONE)
        await say(it, "Sent" if ok else "It didn't arrive", "" if ok else "Their DMs are closed.")

    async def do_save(self, it, t) -> None:
        await it.response.send_modal(answer_form(t["id"]))

    async def do_past(self, it, t) -> None:
        await transcripts.send_history(it, t["user_id"])

    async def _level(self, it, t, level: str) -> None:
        await cards.wait(it)
        db.run("UPDATE tickets SET priority=? WHERE id=?", level, t["id"])
        await self.refresh(t["id"])
        await say(it, "Marked as urgent" if level == "urgent" else "Back to normal")

    async def do_urgent(self, it, t) -> None:
        await self._level(it, t, "urgent")

    async def do_normal(self, it, t) -> None:
        await self._level(it, t, "normal")

    async def do_qa(self, it, t) -> None:
        cog = self.bot.get_cog("QA")             # a player's bug: the bot checks it and writes the report
        if cog is None:
            return await say(it, "QA isn't running right now", "Try again in a minute.")
        await cog.send_from_ticket(it, t["id"])

    async def do_dev(self, it, t) -> None:
        if not (hqmod.is_boss(it.user.id) or it.user.id in hqmod.devs()):
            return await say(it, "Only for Kian and Dalz", "Press **Send to QA**. They try it, then it goes to the developers.")
        cog = self.bot.get_cog("DevDesk")
        if cog is None:
            return await say(it, "The developers' desk isn't running right now", "Try again in a minute.")
        await cog.send_from_ticket(it, t["id"])

    async def do_unban(self, it, t) -> None:
        if not hqmod.is_boss(it.user.id):
            return await say(it, "Only Kian and Dalz can do this", "Press **Hand in** and write what you think.")
        await cards.wait(it)
        await say(it, (await self.unban(t, it.user.id))[1])

    async def do_hand(self, it, t) -> None:
        if t["topic"] == "appeal" and hqmod.is_boss(it.user.id):       # they decide it themselves
            return await say(it, "You decide this one", "Let them play again?", TicketButton("unban", t["id"]))
        if waits_for_boss(t["id"]):
            return await say(it, "It's with Kian and Dalz already", "You get a message when they looked at it.")
        await it.response.send_modal(HandModal(t))

    def may_close(self, uid: int, t) -> str | None:
        """None = this person may close this ticket now. Else the one thing that comes first."""
        if hqmod.is_boss(uid):
            return None
        if waits_for_us(t["id"]):
            return "Somebody looks at it right now. You get a message. Then you can close it."
        if t["topic"] == "appeal" and not card_data(t["id"]).get("decided"):
            return "Kian or Dalz decides first. Press **Hand in** and write what you think."
        if ms.answers_read(uid) and not t["first_reply"]:
            return f"Answer them first. Type it in the ticket. {reader(uid)} reads it, then the bot sends it."
        return None

    async def do_close(self, it, t) -> None:
        no = self.may_close(it.user.id, t)
        if no:
            return await say(it, "Not yet", no)
        if ms.answers_read(it.user.id):                  # their first tickets: the player says if it is solved
            return await self.close_pick(it, t["id"], "ask")
        await cards.show(it, close_card(t["id"]))

    do_force = do_close                          # the old name on older cards

    async def do_private(self, it, t) -> None:
        await cards.wait(it)
        ok = await self.make_private(t, "staff")
        await say(it, "Moved" if ok else "That didn't work",
                  "Only Kian and Dalz see it now." if ok else "Press **Ask for help** on your desk and pick Kian or Dalz.")

    async def do_danger(self, it, t) -> None:
        await it.response.send_modal(DangerModal(t["id"]))

    async def danger(self, it: discord.Interaction, tid: int, text: str) -> None:
        """Emergency on a ticket: it goes to the private place and rings until somebody has it."""
        await cards.wait(it)
        t = ticket(tid)
        if t is not None and t["status"] != "closed":
            await self.make_private(t, "danger")
            await self.ring(tid, it.user.id, text)
        await say(it, "It rings now", "Kian and Dalz see it. Don't ask the player for proof. You did the right thing.")

    async def ring(self, tid: int, uid: int, text: str) -> None:
        cog, t = self.bot.get_cog("Asks"), ticket(tid)
        if cog is not None and t is not None:
            await cog.emergency(uid, text, self.url(t), to=signoff.bosses())

    def url(self, t) -> str | None:
        """The link to a ticket's post."""
        if not t["thread_id"]:
            return None
        g = self.hq()
        home = g.id if g and g.get_channel_or_thread(t["thread_id"]) else (self.guild.id if self.guild else 0)
        return f"https://discord.com/channels/{home}/{t['thread_id']}"

    async def close_pick(self, it: discord.Interaction, tid: int, how: str) -> None:
        t = ticket(tid)
        if t is None or t["status"] == "closed":
            return await say(it, "This ticket is closed")
        no = self.may_handle(it.user, t) or self.may_close(it.user.id, t)
        if no:
            return await say(it, "Not yet", no)
        if ms.answers_read(it.user.id):
            how = "ask"
        await cards.wait(it)
        from .desk import GoButton
        more = [GoButton("desk")] if hqmod.can_work(it.user.id) else []
        if how == "ask":
            await self.ask_close(t, self.guild.get_member(it.user.id) or it.user)
            return await say(it, "The bot asked them", "It closes when they say yes, or by itself after a day.", *more)
        inside = it.channel_id == t["thread_id"]         # pressed in the post itself: it goes away now, so the answer comes first
        if inside:
            await say(it, "Closed. Thank you.", "", *more)
        await self.close(t, by=it.user, resolution=how if how in RESOLUTIONS else None)
        if not inside:
            await say(it, "Closed. Thank you.", "", *more)

    # ---------- only Kian and Dalz can fix it ----------
    async def hand_in(self, it: discord.Interaction, tid: int, words: str) -> None:
        t = ticket(tid)
        no = "This ticket is closed" if t is None or t["status"] == "closed" else self.may_handle(it.user, t)
        if no:
            return await say(it, no)
        await cards.wait(it)
        d = card_data(tid)
        r = (d.get("profile") or {}).get("roblox") or {}
        typed = (d.get("profile") or {}).get("typed")
        who = f"Player: {r['name']} (`{r['id']}`)\n" if r.get("id") else \
            f"Player: they typed {discord.utils.escape_markdown(str(typed))}, the bot can't find it\n" if typed else ""
        more = f"\n{quote(d['extra'], 300)}" if d.get("extra") else ""
        kind = "unban" if t["topic"] == "appeal" else "purchase"
        signoff.add(kind, f"ticket:{tid}", it.user.id, f"{topic_label(t['topic'])}, ticket {tid:04d}",
                    f"{who}{quote(d.get('problem') or '-', 500)}{more}\n**What {names.plain(it.user.id)} says**\n{quote(words, 900)}",
                    team="support", link=self.url(t), extra={"tid": tid})
        db.run("UPDATE tickets SET claimed_by=COALESCE(claimed_by, ?) WHERE id=?", it.user.id, tid)
        set_card(tid, todo="")
        await self.note(t, f"Handed in to Kian and Dalz:\n{quote(words, 900)}")
        await self.refresh(tid)
        from .desk import GoButton
        await say(it, "Handed in", "Kian or Dalz looks at it. You get a message.\nTell the player it can take a bit.",
                  *([GoButton("desk")] if hqmod.can_work(it.user.id) else []))

    async def turn(self, tid: int, ours: bool, todo: str = "") -> None:
        """Somebody on our side looked at it. `ours` = now we write to the player (`todo` = what, on My Desk), else it is
        their turn. The clock starts again."""
        now = db.now()
        db.run("UPDATE tickets SET status=?, warned=0, nudged=0, last_activity=?, handed=? WHERE id=? AND status!='closed'",
               "open" if ours else "waiting", now, now, tid)
        set_card(tid, todo=todo, since=now)
        await self.refresh(tid)

    async def note(self, t, text: str) -> None:
        """One line from the bot in the ticket's post (the player doesn't see it)."""
        thread = await self.fetch_thread(t["thread_id"])
        if thread is not None:
            try:
                await thread.send(text[:1900], allowed_mentions=NONE)
            except discord.HTTPException as e:
                log.warning("ticket %s note: %s", t["id"], e)

    async def tell(self, uid: int, t, head: str, text: str) -> None:
        cog = self.bot.get_cog("HQ")
        link = self.url(t)
        if cog is not None:
            await cog.dm(uid, view=cards.note(head, text, *([discord.ui.Button(label="Open the ticket", url=link)] if link else [])))

    async def signed_purchase(self, row, by: int) -> str | None:
        t = ticket(int(signoff.data(row).get("tid") or 0))
        if t is None or t["status"] == "closed":
            return "The ticket is closed already."
        await self.turn(t["id"], True, "It's fixed now. Tell the player, then close it.")
        await self.note(t, f"{names.who(by)} fixed it. Tell the player, then close it.")
        await self.tell(t["claimed_by"] or row["maker"], t, "It's fixed", f"{names.who(by)} fixed **{row['title']}**. Tell the player now.")
        return "Fixed. They tell the player."

    async def back_purchase(self, row, by: int, reason: str) -> str | None:
        t = ticket(int(signoff.data(row).get("tid") or 0))
        if t is not None and t["status"] != "closed":
            await self.turn(t["id"], True, f"{names.plain(by)} needs more: {short(reason, 100)}")
            await self.note(t, f"{names.who(by)} needs more:\n{quote(reason)}")
            await self.tell(t["claimed_by"] or row["maker"], t, "They need more", f"**{row['title']}**\n{quote(reason)}\nAsk the player, then hand it in again.")
        return None

    async def signed_unban(self, row, by: int) -> str | None:
        t = ticket(int(signoff.data(row).get("tid") or 0))
        if t is None or t["status"] == "closed":
            return "The ticket is closed already."
        agent = t["claimed_by"] or row["maker"]
        done, said = await self.unban(t, by, agent)
        await self.tell(agent, t, "They may come back", f"{names.who(by)} said yes to **{row['title']}**.\n" + (
            "The bot told the player. You can close it." if done else "You get a message when it's done. Then the player knows too."))
        return said

    async def signed_by_hand(self, row, by: int) -> str | None:
        """Kian or Dalz unbanned somebody in Roblox, because the bot couldn't."""
        d = signoff.data(row)
        t = ticket(int(d.get("tid") or 0))
        if t is None or t["status"] == "closed":
            return "The ticket is closed already."
        await self.unbanned(t, by)
        if d.get("agent") and d["agent"] != by:
            await self.tell(d["agent"], t, "It's done", f"They can play again. The bot told the player.\nYou can close ticket {t['id']:04d}.")
        return "Done. The bot told the player."

    async def back_unban(self, row, by: int, reason: str) -> str | None:
        t = ticket(int(signoff.data(row).get("tid") or 0))
        if t is not None and t["status"] != "closed":
            set_card(t["id"], decided=True)
            await self.turn(t["id"], True, "The answer is: not now. Tell the player in a kind way, then close it.")
            await self.note(t, f"{names.who(by)} says not now:\n{quote(reason)}\nTell the player in a kind way.")
            await self.tell(t["claimed_by"] or row["maker"], t, "Not now", f"**{row['title']}**\n{quote(reason)}\nTell the player in a kind way, then close it.")
        return None

    async def unban(self, t, by: int, agent: int = 0) -> tuple[bool, str]:
        """Let somebody back into the game. Only Kian and Dalz get here. The bot can't do it = it stays on their list."""
        signoff.drop("unban", f"ticket:{t['id']}")               # (the button on the ticket: a question that waits is answered too)
        rid = db.kv_get(f"ticket_roblox:{t['id']}")
        if not rid or not await opencloud.unban(rid):
            typed = (card_data(t["id"]).get("profile") or {}).get("typed")
            who = f"Roblox account: `{rid}`" if rid else f"They typed: {discord.utils.escape_markdown(str(typed or '-'))}"
            signoff.add("by_hand", f"ticket:{t['id']}", 0, f"Ban appeal, ticket {t['id']:04d}",
                        f"{who}\n" + ("Roblox didn't let the bot do it." if rid else "The bot can't find that account."),
                        team="support", link=self.url(t), extra={"tid": t["id"], "agent": agent})
            return False, "The bot couldn't do it. It's on your desk: unban them in Roblox, then press **Done**."
        await self.unbanned(t, by, rid)
        return True, "They can play again. The bot told them."

    async def unbanned(self, t, by: int, rid: int | None = None) -> None:
        await self.send_to_user(t, embed("You can play again", "We looked at your appeal and said yes. Welcome back.",
                                         colour=discord.Colour(GREEN)))
        signoff.drop("by_hand", f"ticket:{t['id']}")
        set_card(t["id"], decided=True)
        await self.turn(t["id"], False)
        await self.note(t, f"{names.who(by)} let them back in. The bot told the player.")
        await log_staff(self.guild, f"Unbanned in the game: {f'`{rid}`, ' if rid else ''}by <@{by}> (ticket {t['id']:04d})",
                        kind="Moderation")

    # ---------- private tickets ----------
    async def make_private(self, t, topic: str) -> bool:
        """Out of everybody's list: only Kian and Dalz see it from now on. What was said moves along."""
        g = self.hq()
        home = channel(g, "staff_files") if g else None
        if not isinstance(home, discord.ForumChannel):
            return False
        tid = t["id"]
        old = None if t["topic"] in PRIVATE else await self.fetch_thread(t["thread_id"])
        db.run("UPDATE tickets SET topic=?, claimed_by=CASE WHEN topic IN ('staff', 'danger') THEN claimed_by ELSE NULL END, "
               "status=CASE status WHEN 'waiting' THEN 'waiting' ELSE 'open' END, handed=COALESCE(handed, ?), priority=? WHERE id=?",
               topic, db.now(), "urgent" if topic == "danger" else t["priority"], tid)
        for kind in ("reply", "purchase", "unban", "by_hand"):
            signoff.drop(kind, f"ticket:{tid}")
        db.run("DELETE FROM kv WHERE key=?", f"tbot:{tid}")
        if old is None:                          # it was private already: only the topic changed
            await self.refresh(tid)
            return True
        now = ticket(tid)
        user = self.bot.get_user(t["user_id"])
        try:
            made = await home.create_thread(name=title_of(now, user.name if user else str(t["user_id"])), view=staff_card(now),
                                            applied_tags=[x for x in home.available_tags if x.name in tag_names(now)][:5],
                                            allowed_mentions=NONE)
            db.run("UPDATE tickets SET thread_id=? WHERE id=?", made.thread.id, tid)
            await self.move_chat(old, made.thread)
            await old.delete()
        except discord.HTTPException as e:
            log.warning("ticket %s private: %s", tid, e)
            if ticket(tid)["thread_id"] == t["thread_id"]:      # nothing moved: put it back
                db.run("UPDATE tickets SET topic=?, claimed_by=?, status=? WHERE id=?", t["topic"], t["claimed_by"], t["status"], tid)
                return False
        await self.call(made.thread, ticket(tid))
        await self.send_to_user(ticket(tid), embed("Your ticket is private now", f"{OWNERS} it from here on. Just reply here.",
                                                   colour=discord.Colour(GREEN)))
        return True

    async def move_chat(self, old: discord.Thread, new: discord.Thread) -> None:
        """Copy what was said, oldest first, with the pictures."""
        lines = "**What was said before**"
        async for m in old.history(limit=None, oldest_first=True):
            if m.id == old.id:                   # the card itself
                continue
            who, _kind, text = transcripts._kind_and_text(m, self.bot.user.id)
            if not (text or m.attachments):
                continue
            line = f"**{who}:** {text}"[:1800]
            if m.attachments or len(lines) + len(line) > 1800:
                await new.send(lines, allowed_mentions=NONE)
                lines = ""
            lines = f"{lines}\n{line}".strip()
            if m.attachments:
                await new.send(lines, files=await self._files(m), allowed_mentions=NONE)
                lines = ""
        if lines:
            await new.send(lines, allowed_mentions=NONE)

    # ---------- the pinned card on every ticket forum ----------
    HOW = {"help_desk": ("Tickets", "Every post is one player who needs help.",
                         "1. Press **Start**. You get the one that waits the longest.\n"
                         "2. Type your answer in the ticket. The bot sends it to the player.\n"
                         "3. It works for them? Press **Close**."),
           "reports": ("Player reports", "Somebody was treated badly. Find out what happened.",
                       "1. Ask who, where and what happened.\n"
                       "2. It was in the chat? Hold the message (PC: right click), **Apps**, **Warn**.\n"
                       "3. It was in the game? Press **Ask for help** on your desk and pick Kian or Dalz."),
           "appeals": ("Appeals", "Players who ask for a second chance.",
                       "1. Read what they did and what they say now.\n"
                       "2. Press **Hand in** and write what you think.\n"
                       "3. Kian or Dalz decides. Then you tell the player.")}

    def queue_view(self, desk: str) -> cards.CardView:
        from .desk import GoButton
        head, what, steps = self.HOW[desk]
        waiting = [t for t in self.desk_tickets(desk) if t["first_reply"] is None]
        line = "Nobody waits right now."
        if waiting:
            n, old = len(waiting), int(min(t["handed"] or t["created"] for t in waiting))
            line = f"**{n}** wait{'s' if n == 1 else ''} for an answer.\nThe longest since <t:{old}:R>."
        return cards.CardView(cards.container(
            cards.title(head, what), cards.text(steps), cards.divider(), cards.text(line),
            cards.row(GoButton("desk"), ticketlist.BrowseButton()),
            cards.small("Never the person who gave the punishment." if desk == "appeals" else
                        "A line that starts with // is only for staff.")))

    async def post_queues(self) -> None:
        """One pinned card per ticket forum: how it works, who waits, and Start."""
        g = self.hq()
        for key in self.HOW:
            f = channel(g, key) if g else None
            if isinstance(f, discord.ForumChannel):
                try:
                    await cards.forum_card(f"desk_{key}", f, f"How {DESKS[key].lower()} work", self.queue_view(key))
                except discord.HTTPException as e:
                    log.warning("desk card %s: %s", key, e)

    async def to_heads(self, head: str, text: str, *buttons) -> None:
        """A card in #leadership, else in the staff log."""
        g = self.hq()
        ch = channel(g, hqmod.leads()) if (g and desks_live()) else None
        if ch is not None:
            try:
                await ch.send(view=cards.CardView(cards.container(cards.title(head), cards.text(text), cards.row(*buttons)), timeout=None),
                              allowed_mentions=NONE)
                return
            except discord.HTTPException as e:
                log.warning("leadership card: %s", e)
        v = discord.ui.View(timeout=None)
        for b in buttons:
            v.add_item(b)
        await log_staff(self.guild, f"{head}\n{text}", kind="Tickets", view=v)

    async def low_rating(self, t, score: int) -> None:
        """1 or 2 stars: worth a look by the Heads. A private ticket stays private."""
        if t["topic"] in PRIVATE:
            return
        by = names.who(t["claimed_by"]) if t["claimed_by"] else "nobody"
        await self.to_heads("A player wasn't happy", f"Ticket {t['id']:04d} got {score} of 5 stars.\nHelped by {by}.\n"
                                                     "Read it, then talk about it in a kind way.", transcripts.ViewButton(t["id"]))

    async def answer_paused(self, aid: str) -> None:
        """A Help Center answer that keeps failing took itself out of the lists."""
        a, s = hc.get(aid), hc.stats(aid)
        await self.to_heads("An answer doesn't help", f"**{a['title']}** helped only {s['fixed']} of {s['fixed'] + s['broken']} players, "
                            "so the bot stopped showing it.\nWrite a better one, or turn it back on.", hcui.HCButton("on", "", aid))

    async def reopen(self, interaction: discord.Interaction, old) -> None:
        if open_ticket_for(old["user_id"]):
            return await interaction.followup.send("You already have a ticket open. Reply in your DMs.", ephemeral=True)
        if db.now() - (old["closed"] or 0) > REOPEN_DAYS * 86400:
            return await interaction.followup.send("That ticket is too old to reopen. Open a new one in #support.",
                                                   ephemeral=True)
        d = card_data(old["id"])
        await self.open(interaction, old["topic"], f"(Reopened from ticket {old['id']:04d}) {d.get('problem', '')}"[:1500],
                        d.get("extra", ""), "")

    def reopenable(self, user_id: int):
        t = db.one("SELECT * FROM tickets WHERE user_id=? AND status='closed' ORDER BY id DESC", user_id)
        if (not t or db.now() - (t["closed"] or 0) > REOPEN_DAYS * 86400 or resolution_of(t["id"]) == "spam"
                or db.kv_get(f"tdeleted:{t['id']}")):
            return None
        return t

    async def note_spam(self, user_id: int, by: int) -> None:
        """3 spam closes in 30 days, by at least 2 different people (or Kian or Dalz) = Ticket Blacklisted for 14 days."""
        now = db.now()
        old = [x if isinstance(x, list) else [x, 0] for x in db.kv_get(f"tspam:{user_id}", [])]
        hits = [x for x in old if now - x[0] < SPAM_DAYS * 86400] + [[now, by]]
        db.kv_set(f"tspam:{user_id}", hits)
        who = {x[1] for x in hits}
        if len(hits) < SPAM_LIMIT or (len(who) < 2 and not any(hqmod.is_boss(u) for u in who)):
            return
        m = self.guild.get_member(user_id) if self.guild else None
        bl = role_named(self.guild, "Ticket Blacklisted") if self.guild else None
        if m and bl and bl not in m.roles:
            try:
                await m.add_roles(bl, reason=f"{SPAM_LIMIT} spam tickets in {SPAM_DAYS} days")
            except discord.HTTPException as e:
                return log.warning("blacklist: %s", e)
            db.kv_set(f"tbl_until:{user_id}", now + BLACKLIST_DAYS * 86400)
            try:
                await m.send(embed=embed("Tickets paused for 14 days",
                                         f"{SPAM_LIMIT} of your tickets were closed as spam this month, so you can't "
                                         "open new ones for 14 days. It lifts by itself.", tone="wait"))
            except discord.HTTPException:
                pass
            await log_staff(self.guild, f"<@{user_id}> can't open tickets for {BLACKLIST_DAYS} days "
                                        f"({SPAM_LIMIT} spam closes)", kind="Tickets")

    async def lift_blacklists(self) -> None:
        bl = role_named(self.guild, "Ticket Blacklisted") if self.guild else None
        for row in db.q("SELECT key, value FROM kv WHERE key LIKE 'tbl_until:%'"):
            try:
                until = float(row["value"])
            except (TypeError, ValueError):
                until = 0
            if db.now() < until:
                continue
            uid = int(row["key"].split(":")[1])
            m = self.guild.get_member(uid) if self.guild else None
            if m and bl and bl in m.roles:
                try:
                    await m.remove_roles(bl, reason="ticket pause over")
                except discord.HTTPException:
                    continue
            db.run("DELETE FROM kv WHERE key=?", row["key"])

    @commands.Cog.listener()
    async def on_ready(self):
        await self.post_queues()
        await self.ensure_agent_icon()
        from ..paths import SEED   # tickets closed before the in-bot history existed
        for f in sorted((SEED / "import").glob("ticket-*.json")):
            try:
                transcripts.import_rows(int(f.stem.split("-")[1]), json.loads(f.read_text(encoding="utf-8")))
            except (ValueError, OSError) as e:
                log.warning("import %s: %s", f.name, e)
        for t in db.q("SELECT id FROM tickets WHERE status!='closed'"):   # bring older tickets up to date
            try:
                await self.refresh(t["id"])
            except Exception as e:  # noqa: BLE001 - one bad ticket must not stop the rest
                log.warning("refresh ticket %s: %s", t["id"], e)

    async def ensure_agent_icon(self):
        """Upload the headset icon once as an app emoji: a permanent link only support messages use."""
        global AGENT_ICON
        from ..paths import ROOT
        try:
            emoji = next((e for e in await self.bot.fetch_application_emojis() if e.name == "support_agent"), None)
            if emoji is None:
                emoji = await self.bot.create_application_emoji(
                    name="support_agent", image=(ROOT / "assets" / "support_agent.png").read_bytes())
            AGENT_ICON = emoji.url
        except (discord.HTTPException, OSError) as e:
            log.warning("agent icon: %s", e)

    def blocked_reason(self, user, topic: str = "") -> str | None:
        """Why they can't open a ticket now (None = they can). Something private may always come next to a normal one."""
        member = self.guild.get_member(user.id)
        bl = role_named(self.guild, "Ticket Blacklisted")
        if member and bl and bl in member.roles and topic not in PRIVATE:      # (a report about staff, or danger: always)
            until = db.kv_get(f"tbl_until:{user.id}")
            return "You can't open tickets right now." + (f" You can again <t:{int(until)}:R>." if until else "")
        t = open_ticket_for(user.id)
        if t and not (topic in PRIVATE and t["topic"] not in PRIVATE):
            return f"You already have ticket {t['id']:04d} open. Reply to the bot in your DMs."
        return None

    def member_called(self, name: str) -> discord.Member | None:
        """Somebody in the main server with exactly this Discord name (a mention or an id is fine too)."""
        low = name.strip().lstrip("@").lower()
        if self.guild is None or len(low) < 2:
            return None
        uid = re.fullmatch(r"<?@?!?(\d{15,20})>?", low)
        if uid:
            return self.guild.get_member(int(uid[1]))
        return next((m for m in self.guild.members if not m.bot and m.name.lower() == low), None)

    def about_staff(self, name: str) -> bool:
        """Does this name belong to one of us? Their Discord name, the name people see, or their Roblox name."""
        low = name.strip().lstrip("@").lower()
        ours = {s.user_id for s in crew.all_seats().values() if s.status in ("active", "paused")}
        ours |= {*signoff.bosses(), *hqmod.director(), *hqmod.founders(), *hqmod.devs()}
        if self.guild is not None and not launched():
            ours |= {m.id for m in self.guild.members if not m.bot and is_staff(m)}
        uid = re.fullmatch(r"<?@?!?(\d{15,20})>?", low)
        if uid:
            return int(uid[1]) in ours
        places = [g for g in (self.guild, self.hq()) if g is not None]
        for u in ours if len(low) > 1 else ():
            known = {r["roblox_name"] for r in db.q("SELECT roblox_name FROM links WHERE discord_id=?", u)}
            for m in (g.get_member(u) for g in places):
                if m is not None:
                    known |= {m.name, m.display_name, m.global_name, m.nick}
            if low in {str(x).strip().lower() for x in known if x}:
                return True
        return False

    async def open(self, interaction: discord.Interaction, topic_key: str, text: str, extra: str, username: str,
                   tried=()):
        user = interaction.user
        tried = [a for a in tried if hc.get(a)]   # Help Center answers they already said didn't help
        if topic_key == "report" and self.about_staff(extra):       # about one of us: never on their desk
            topic_key, text, extra = "staff", f"{text}\n**About:** {discord.utils.escape_markdown(extra.strip())}", ""
        blocked = self.blocked_reason(user, topic_key)
        if blocked:
            return await interaction.followup.send(blocked, ephemeral=True)
        inbox = self.desk(topic_key)
        if topic_key in PRIVATE and self.hq() is not None:       # never in a place other staff can read
            inbox = channel(self.hq(), "staff_files")
        if not isinstance(inbox, discord.ForumChannel):
            return await interaction.followup.send("Support isn't set up yet. Try again later.", ephemeral=True)
        reported, here = None, None
        if topic_key == "report":   # whoever it is must exist, so staff never chase a typo
            said = extra.strip()
            here = self.member_called(said)
            reported = None if here is not None else await roblox_user_by_name(said) if said else None
            if here is None and not reported:
                return await interaction.followup.send(
                    f"I can't find **{discord.utils.escape_markdown(said) or '?'}** on Roblox or in this server. "
                    "Check the spelling (the username, not the display name) and try again.", ephemeral=True)
            about = {"id": here.id, "name": here.name} if here is not None else reported
            others = [x for x in db.kv_get(f"reports_of:{about['id']}", []) if ticket(x)]
            extra = (f"**About:** <@{here.id}> in Discord" if here is not None else
                     f"**About:** {about['name']} (`{about['id']}`)") + (
                f"\n**{len(others)}** other report{'s' if len(others) != 1 else ''} about this player" if others else "")
            reported = about
        hcfg = cfg()["support"].get("helper", {})
        private = topic_key in PRIVATE
        found = None if private else faq.match(f"{text} {extra}")
        issue = known_issue(f"{text} {extra}") if topic_key in ISSUE_TOPICS else None
        # Help Center on: the member already saw the fixes before the form, so a person answers (no DM guessing)
        helping = bool((found or issue) and topic_key in hcfg.get("topics", [])) and not hc.enabled()
        first_id = "issue" if issue else (found["id"] if found else None)
        first_text = issue_reply(issue) if issue else (found["answer"] if found else "")
        first_label = (f'known issue "{issue}"' if issue
                       else (f"Help Center answer {faq.label(found)}" if found else None))
        now = db.now()
        tid = db.run("INSERT INTO tickets(user_id, topic, status, created, last_activity, handed) "
                     "VALUES(?, ?, ?, ?, ?, ?)", user.id, topic_key, "bot" if helping else "open", now, now,
                     None if helping else now)
        label = topic_label(topic_key)
        pos = queue_position(tid)
        if helping:
            db.kv_set(f"tbot:{tid}", {"shown": [first_id], "said": f"{text} {extra}", "tries": 1})
            first = (user.display_name or "there").split()[0]
            intro = "Thanks for telling us." if issue else "I think I know this one:"
            buttons = ("known", "not", "human") if issue else ("fixed", "not", "human")
            parts = [cards.title(f"{label}, ticket {tid:04d}", f"Hiya {first}! I'm the Support Agent. {intro}"),
                     cards.divider(),
                     cards.text(first_text[:1800]),
                     *([cards.row(_livery_pick())] if _wants_templates(first_text) else []),
                     cards.row(*[AssistButton(tid, a) for a in buttons]),
                     cards.divider(),
                     cards.small("Not it? Reply here in your own words, or press Talk to a person. "
                                 "The team can see this chat.")]
        elif private:
            parts = private_hello(tid, topic_key)
        else:
            parts = [cards.title(f"{label}, ticket {tid:04d}", "Thanks, the team has your message."),
                     cards.divider(),
                     cards.text(f"You are number **{pos}** in line.\nWe usually answer in **{eta_text()}**."),
                     cards.section("What now?", "Reply right here to add details or screenshots. Everything you "
                                                "send in this DM goes to the team, and their answers arrive here "
                                                "too."),
                     cards.divider(),
                     cards.row(TicketButton("uclose", tid))]
        if AGENT_ICON:   # the headset next to the title, so members know it's support talking
            parts[0] = discord.ui.Section(parts[0], accessory=discord.ui.Thumbnail(AGENT_ICON))
        hello = cards.CardView(cards.container(*parts, accent=ui.BRAND, banner_name="support"))
        try:
            await user.send(view=hello, files=cards.files_for("support"))
        except discord.HTTPException as e:
            drop_ticket(tid)
            return await interaction.followup.send(
                "I can't DM you. Turn on **Direct Messages** for this server (server name > Privacy Settings), "
                "then try again." if isinstance(e, discord.Forbidden) else
                "Something went wrong opening your ticket. Please try again in a minute.", ephemeral=True)
        made = None
        try:   # no inbox post = no ticket: a half-made one would block the member for good
            helper, flag = None, []
            if helping:
                helper = HELPER_ON + f"\n-# Sent {first_label}"
            if tried:
                flag.append("They tried " + ", ".join(f"**{hc.get(a)['title']}**" for a in tried) + ". It didn't help.")
            if issue and not helping:
                flag.append(f"We know this one already: **{issue}**")
            flag = "\n".join(flag)
            if topic_key == "appeal" and username:
                hit = await roblox_user_by_name(username)
                if hit:
                    db.kv_set(f"ticket_roblox:{tid}", hit["id"])
                    ban = await opencloud.get_ban(hit["id"])
                    rec = (f"{ban.get('displayReason') or 'no public reason'}\n"
                           f"**Private reason:** {ban.get('privateReason') or '-'}"
                           if ban else ("not banned" if opencloud.available() else "Open Cloud key not set up, check "
                                                                                   "by hand"))
                    extra = (extra + "\n" if extra else "") + f"**Ban on record:** {rec}"
            profile = await gather_profile(self.guild, user, username or None)
            db.kv_set(f"tcard:{tid}", {"problem": text, "extra": extra, "profile": profile, "helper": helper,
                                       "flag": flag, "matched": bool(found or issue), "first": first_label,
                                       "hc_tried": tried, **({"about_id": here.id} if here is not None else {})})
            t = ticket(tid)
            tags = [tg for tg in inbox.available_tags if tg.name in tag_names(t)]
            made = await inbox.create_thread(name=title_of(t, user.name), view=staff_card(t), applied_tags=tags,
                                             allowed_mentions=discord.AllowedMentions.none())
            db.run("UPDATE tickets SET thread_id=? WHERE id=?", made.thread.id, tid)
            if reported:
                db.kv_set(f"reports_of:{reported['id']}", db.kv_get(f"reports_of:{reported['id']}", []) + [tid])
        except Exception:
            log.exception("ticket %s open", tid)
            drop_ticket(tid)
            try:
                if made:
                    await made.thread.delete()
            except discord.HTTPException:
                pass
            try:
                await user.send(f"Sorry, ticket {tid:04d} didn't reach the team. Please open it again in a minute.")
            except discord.HTTPException:
                pass
            return await interaction.followup.send("Something went wrong opening your ticket. Please try again in a "
                                                   "minute.", ephemeral=True)
        if helping:
            try:
                await self.helper_note(made.thread, first_text, f"Sent {first_label}")
            except discord.HTTPException as e:
                log.warning("ticket %s helper note: %s", tid, e)
        else:
            await self.call(made.thread, ticket(tid))
        await interaction.followup.send(f"Ticket {tid:04d} is open. Check your DMs.", ephemeral=True)
        if topic_key == "danger":
            await self.ring(tid, 0, f"A player says somebody is in danger: {short(text, 120)}")
        if private:
            return                               # no line in any log: the person it is about could read it
        await log_staff(self.guild, f"Ticket {tid:04d} opened by {user.mention}\nTopic: {label}"
                                    + ("\nThe Support Agent is on it." if helping else ""),
                        kind="Tickets", event="ticket_opened")
        try:
            from . import radar
            await radar.note_ticket(self.guild, tid, topic_key, user.id, f"{text} {extra}")
        except Exception:
            log.exception("incident radar")

    async def about_message(self, who: discord.Member, message: discord.Message, why: str | None) -> bool:
        """**Report message** on somebody from staff = a private ticket, so it stays on the desk of Kian and Dalz until one of them
        read it. False = there is no place for it (yet)."""
        inbox = channel(self.hq(), "staff_files") if self.hq() is not None else None
        if not isinstance(inbox, discord.ForumChannel):
            return False
        said = why or "They didn't say why."
        what = f"**About:** {names.who(message.author.id)}\n{quote(message.content or '(pictures)', 600)}\n[This message]({message.jump_url})"
        old = db.one("SELECT * FROM tickets WHERE user_id=? AND topic='staff' AND status!='closed' ORDER BY id DESC", who.id)
        if old is not None:                              # they have one open already: it goes in there, and back on the desk
            await self.note(old, f"They reported one more message. {said}\n{what}")
            await self.turn(old["id"], True, "They reported one more message.")
            return True
        now = db.now()
        tid = db.run("INSERT INTO tickets(user_id, topic, status, created, last_activity, handed) VALUES(?, 'staff', 'open', ?, ?, ?)",
                     who.id, now, now, now)
        try:
            db.kv_set(f"tcard:{tid}", {"problem": said, "extra": what, "profile": await gather_profile(self.guild, who, None)})
            t = ticket(tid)
            made = await inbox.create_thread(name=title_of(t, who.name), view=staff_card(t), allowed_mentions=NONE,
                                             applied_tags=[tg for tg in inbox.available_tags if tg.name in tag_names(t)])
            db.run("UPDATE tickets SET thread_id=? WHERE id=?", made.thread.id, tid)
        except Exception:
            log.exception("ticket %s about a message", tid)
            drop_ticket(tid)
            return False
        try:
            await who.send(view=cards.CardView(cards.container(*private_hello(tid, "staff"), accent=ui.BRAND, banner_name="support")),
                           files=cards.files_for("support"))
        except discord.HTTPException:
            await self.note(ticket(tid), "Their DMs are closed, so they can't read an answer here.")
        await self.call(made.thread, ticket(tid))
        return True

    # ---------- support helper (rule based: instant answers only, no AI) ----------
    async def helper_note(self, thread, text: str, what: str = "Support helper"):
        """Show staff what the helper told the member."""
        e = embed(description=text[:4000], colour=discord.Colour(ui.SLATE))
        e.set_author(name=f"{AGENT} · {what}", icon_url=AGENT_ICON)
        await thread.send(embed=e, allowed_mentions=discord.AllowedMentions.none())

    async def helper_say(self, t, text: str, view=None, what: str = "Support helper"):
        e = embed(description=text, colour=discord.Colour(BLUE))
        e.set_author(name=AGENT, icon_url=AGENT_ICON)
        await self.send_to_user(t, e, view=view)
        thread = await self.fetch_thread(t["thread_id"])
        if thread:
            await self.helper_note(thread, text, what)

    async def member_said(self, t, words: str):
        """Mirror a button press into the post, so the chat reads naturally for staff."""
        thread = await self.fetch_thread(t["thread_id"])
        if thread:
            user = self.bot.get_user(t["user_id"])
            e = embed(description=f"*pressed* **{words}**", colour=discord.Colour(AMBER))
            e.set_author(name=f"{user.display_name if user else 'Member'} (member)",
                         icon_url=user.display_avatar.url if user else None)
            await thread.send(embed=e)

    async def helper_fixed(self, t):
        st = helper_state(t["id"])
        last = st["shown"][-1] if st["shown"] else None
        entry = next((e for e in faq.entries() if e["id"] == last), None)
        faq.counted(entry)
        db.kv_set("triage_solved", db.kv_get("triage_solved", 0) + 1)
        set_card(t["id"], solved_by_agent=True)
        db.run("UPDATE tickets SET status='closing', last_activity=? WHERE id=?", db.now(), t["id"])
        db.run("DELETE FROM kv WHERE key=?", f"tbot:{t['id']}")
        what = "Known issue confirmed" if last == "issue" else "A Help Center answer fixed it"
        set_card(t["id"], helper=f"**{what}** ({faq.label(entry) if entry else 'known issue'}). "
                                 "Asked the member to close.")
        v = discord.ui.View(timeout=None)
        v.add_item(ConfirmClose(t["id"], "yes"))
        v.add_item(ConfirmClose(t["id"], "no"))
        text = ("Thanks for letting us know! The fix is on its way. Are you happy for this ticket to be closed?"
                if last == "issue" else "No worries, glad that sorted it! Are you happy for this ticket to be closed?")
        await self.helper_say(ticket(t["id"]), text, view=v, what="Asked to close")
        await self.refresh(t["id"])

    async def helper_next(self, t, said: str):
        """Try the next instant answer that fits everything the member said, else hand over."""
        st = helper_state(t["id"])
        st["said"] = f"{st.get('said', '')} {said}".strip()[-3000:]
        nxt = faq.match(st["said"], skip=set(st["shown"]))
        if nxt and st.get("tries", 1) < cfg()["support"].get("helper", {}).get("max_tries", 3):
            st["shown"].append(nxt["id"])
            st["tries"] = st.get("tries", 1) + 1
            db.kv_set(f"tbot:{t['id']}", st)
            db.run("UPDATE tickets SET last_activity=? WHERE id=?", db.now(), t["id"])
            set_card(t["id"], helper=HELPER_ON + f"\n-# Tried {len(st['shown'])} answers so far")
            v = helper_view(t["id"])
            if _wants_templates(nxt["answer"]):
                v.add_item(_livery_pick())
            await self.helper_say(t, f"Okay, let's try something else:\n\n{nxt['answer']}",
                                  view=v, what=f"Sent the Help Center answer {faq.label(nxt)}")
            return await self.refresh(t["id"])
        db.kv_set(f"tbot:{t['id']}", st)
        await self.handoff(t, "no answer fits their reply" if said else "the answer didn't fix it")

    async def handoff(self, t, reason: str, by: discord.Member | None = None):
        """Support helper -> a person. The 30-minute nudge starts now."""
        t = ticket(t["id"])
        if t["status"] != "bot":
            return
        now = db.now()
        db.run("UPDATE tickets SET status='open', handed=?, nudged=0, last_activity=? WHERE id=?", now, now, t["id"])
        set_card(t["id"], tried=[x for x in helper_state(t["id"]).get("shown", []) if x != "issue"])
        db.run("DELETE FROM kv WHERE key=?", f"tbot:{t['id']}")
        if by:
            set_card(t["id"], helper=f"{by.mention} took over from the Support Agent.")
            await self.send_to_user(t, embed(description=f"**{by.display_name}** from the team has joined. "
                                                         "Carry on here.", colour=discord.Colour(GREEN)))
        else:
            set_card(t["id"], helper=f"**Needs a person:** {reason}. You're up!")
            await self.helper_say(t, "Okay, I'll pass you over to a person. They'll reply right here, usually "
                                     f"within ~{eta_minutes()} min. Add anything that helps, like screenshots or "
                                     "where in the game it happens.", what="Handed over")
        await self.refresh(t["id"])
        if by is None:
            await self.call(await self.fetch_thread(t["thread_id"]), ticket(t["id"]))
        why = f"taken over by {by.display_name}" if by else reason
        await log_staff(self.guild, f"Ticket {t['id']:04d}: Support Agent handed over ({why})", kind="Tickets",
                        event="ticket_handover")

    async def helper_reply(self, t, text: str):
        """The member typed while the helper is on: wants a person? says thanks? or a new detail to match."""
        low = text.lower()
        words = set(faq.WORD.findall(low))
        if words & HUMAN_WORDS or "talk to" in low or "real person" in low:
            return await self.handoff(t, "the member asked for a person")
        if len(text) < 80 and (words & THANKS_WORDS or "works now" in low) and not words & NOT_WORDS:
            return await self.helper_fixed(t)
        await self.helper_next(t, text)

    async def refresh(self, tid: int):
        """Bring title, tags and the control card in line with the database."""
        t = ticket(tid)
        thread = await self.fetch_thread(t["thread_id"])
        if not thread or t["status"] == "closed":
            return
        if thread.archived:
            await thread.edit(archived=False)
        forum = thread.parent
        if isinstance(forum, discord.ForumChannel):
            tags = [tg for tg in forum.available_tags if tg.name in tag_names(t)]
            if {x.id for x in tags} != {x.id for x in thread.applied_tags}:
                try:
                    await thread.edit(applied_tags=tags)
                except discord.HTTPException as e:
                    log.warning("ticket tags: %s", e)
        user = self.bot.get_user(t["user_id"])
        if user is None:
            try:
                user = await self.bot.fetch_user(t["user_id"])
            except discord.HTTPException:
                user = None
        rename_soon(thread, title_of(t, user.name if user else str(t["user_id"])))
        try:
            starter = await thread.fetch_message(thread.id)
            if starter.flags.components_v2:
                await starter.edit(view=staff_card(t), allowed_mentions=NONE)
        except discord.HTTPException as e:
            log.warning("control card: %s", e)

    async def redraw_all(self) -> None:
        """After a new look: every open ticket gets its card and tags again, slowly."""
        g = self.hq()
        forums = [f for f in (channel(g, k) for k in DESKS) if isinstance(f, discord.ForumChannel)] if g else []
        look = f"{CARD_LOOK}:" + ",".join(sorted({t.name for f in forums for t in f.available_tags}))
        if not forums or db.kv_get("ticket_card_look") == look:
            return
        db.kv_set("ticket_card_look", look)          # first: this loop runs every minute
        for t in db.q("SELECT id FROM tickets WHERE status NOT IN ('closed','bot') AND thread_id IS NOT NULL ORDER BY id"):
            try:
                await self.refresh(t["id"])
            except discord.HTTPException as e:
                log.warning("ticket %s redraw: %s", t["id"], e)
            await asyncio.sleep(1.2)

    async def send_to_user(self, t, e: discord.Embed, files=None, view=None) -> discord.Message | None:
        if not e.author:   # every support DM carries the agent header
            e.set_author(name=AGENT, icon_url=AGENT_ICON)
        try:
            user = self.bot.get_user(t["user_id"]) or await self.bot.fetch_user(t["user_id"])
            return await user.send(embed=e, files=files or [], view=view)
        except discord.HTTPException:
            return None

    # ---------- closing ----------
    async def ask_close(self, t, by: discord.Member):
        db.run("UPDATE tickets SET status='closing', last_activity=? WHERE id=?", db.now(), t["id"])
        v = discord.ui.View(timeout=None)
        v.add_item(ConfirmClose(t["id"], "yes"))
        v.add_item(ConfirmClose(t["id"], "no"))
        ok = await self.send_to_user(t, embed(f"Is ticket {t['id']:04d} solved?",
                                              f"{by.display_name} thinks this is sorted. Press a button below. "
                                              "If we don't hear back, it closes by itself in 24 hours.",
                                              tone="wait"), view=v)
        if not ok:   # can't reach them: just close
            return await self.close(ticket(t["id"]), by=by, reason=f"closed by {by.display_name} (member unreachable)")
        await self.refresh(t["id"])

    async def close(self, t, by: discord.abc.User | None, reason: str | None = None, save: bool = True,
                    resolution: str | None = None):
        """save=False (?delete): spam/troll tickets. The post goes without storing the chat or asking for a rating.
        resolution: how it was solved (RESOLUTIONS); guessed from the way it closed when not given."""
        if ticket(t["id"])["status"] == "closed":
            return
        if resolution is None:
            if not save:
                resolution = "spam"
            elif card_data(t["id"]).get("solved_by_agent"):
                resolution = "solved_answer"
            elif reason and ("didn't answer" in reason or "without a reply" in reason or "stopped answering" in reason):
                resolution = "no_reply"
            else:
                resolution = "solved_staff"
        db.kv_set(f"tres:{t['id']}", resolution)
        db.run("UPDATE tickets SET status='closed', closed=? WHERE id=?", db.now(), t["id"])
        for kind in ("reply", "purchase", "unban", "by_hand"):   # nothing waits for a name any more
            signoff.drop(kind, f"ticket:{t['id']}")
        t = ticket(t["id"])
        private = t["topic"] in PRIVATE
        thread = await self.fetch_thread(t["thread_id"])
        who = reason or (f"closed by {by.display_name}" if by else "closed")
        saved = 0
        if thread:
            try:
                if save:
                    saved = await transcripts.archive(t["id"], thread, self.bot.user.id)
                await thread.delete()
            except Exception as e:  # noqa: BLE001 - keep the post if storing failed
                log.warning("ticket %s archive: %s", t["id"], e)
                await thread.send(f"Closed ({who}). Couldn't store the chat, so this post stays.")
                await thread.edit(archived=True, locked=True)
        transcripts.prune()
        db.run("DELETE FROM kv WHERE key IN (?, ?)", f"tbot:{t['id']}", f"ticket_dev:{t['id']}")
        if resolution == "spam":
            await self.note_spam(t["user_id"], by.id if by else 0)
        if not save:
            db.kv_set(f"tdeleted:{t['id']}", True)
            await self.send_to_user(t, embed(f"Ticket {t['id']:04d} closed", colour=discord.Colour(GREY)))
            return None if private else await log_staff(self.guild, f"Ticket {t['id']:04d} ({topic_label(t['topic'])}) deleted\n"
                                               f"Member: <@{t['user_id']}>\n"
                                               f"Deleted by: {by.display_name if by else 'staff'}\n"
                                               "The chat was not stored.", kind="Tickets")
        last = {"dev_fix": "You found a real problem, thank you. The developers have it now." +
                           (" I'll tell you when it's fixed." if db.kv_get(f"ticket_qa:{t['id']}") else ""),
                "duplicate": "We know this one already, and the developers have it. Thank you for telling us.",
                "no_reply": "I didn't hear from you, so I closed it. Still stuck? Just open a new ticket."}
        if resolution == "spam":
            await self.send_to_user(t, embed(f"Ticket {t['id']:04d} closed", "It looked like a joke to us. Is it a real problem? "
                                             "Just open a new ticket.", colour=discord.Colour(GREY)))
        else:
            await self.send_to_user(t, embed(f"Ticket {t['id']:04d} closed",
                                             last.get(resolution, "Thanks for reaching out.") + "\nHow did we do?",
                                             colour=discord.Colour(GREY)), view=rating_view(t["id"]))
        v = discord.ui.View(timeout=None)
        v.add_item(transcripts.ViewButton(t["id"]))
        d = card_data(t["id"])
        if t["first_reply"] and d and not d.get("matched") and db.kv_get(f"tlast:{t['id']}"):
            v.add_item(SaveFixButton(t["id"]))
        if private:
            return None
        await log_staff(self.guild, f"Ticket {t['id']:04d} ({topic_label(t['topic'])})\nMember: <@{t['user_id']}>\n"
                                    f"{who[:1].upper() + who[1:]}\nResult: {RESOLUTIONS[resolution]}\n"
                                    f"**{saved}** messages saved", kind="Tickets", view=v)
        return None

    async def call(self, thread, t, late: bool = False) -> None:
        """Somebody needs a person: one ping. Normal tickets: Player Support. Private ones: Kian and Dalz.
        `late` = nobody answered for hours: the Seniors and the Head (nobody there? Kian and Dalz)."""
        if thread is None or t is None:
            return
        g = self.hq()
        team = role(g, "support") if g else None
        people: list[int] = []
        if t["topic"] in PRIVATE:
            people = signoff.bosses()
        elif late or team is None:
            people = [s.user_id for s in crew.all_seats().values() if s.status == "active" and s.team == "support"
                      and s.level >= crew.LEVEL["senior"]] or signoff.bosses()
        who = " ".join(f"<@{u}>" for u in people) or team.mention
        what = ("Only you two see this one." if t["topic"] in PRIVATE else
                f"Nobody answered for {self.late_hours()} hours. Can one of you take it?" if late else "A player needs help.")
        try:
            await thread.send(f"{who} {what}", allowed_mentions=discord.AllowedMentions(users=True, roles=True))
        except discord.HTTPException as e:
            log.warning("ticket %s ping: %s", t["id"], e)

    @staticmethod
    def late_hours() -> int:
        from .. import opsdata
        return int(opsdata.goals()["first_answer_h"])

    ticket_group = app_commands.Group(name="ticket", description="Tickets (staff)",
                                      default_permissions=discord.Permissions(moderate_members=True))

    @ticket_group.command(name="list", description="Browse every ticket: open, closed, yours, search")
    @staff_only()
    async def ticket_list(self, interaction: discord.Interaction):
        await ticketlist.send(interaction)

    @ticket_group.command(name="view", description="Open a closed ticket by number")
    @staff_only()
    async def ticket_view(self, interaction: discord.Interaction, number: int):
        await transcripts.open_viewer(interaction, number)

    @ticket_group.command(name="history", description="Every closed ticket from one member")
    @staff_only()
    async def ticket_history(self, interaction: discord.Interaction, member: discord.User):
        rows = transcripts.readable(interaction.user, db.q("SELECT * FROM tickets WHERE user_id=? AND status='closed' ORDER BY id DESC",
                                                           member.id))
        if not rows:
            return await interaction.response.send_message("No closed tickets from them.", ephemeral=True)
        await interaction.response.send_message(f"{len(rows)} ticket(s) from {member.mention}:",
                                                view=transcripts.pick_list(rows), ephemeral=True)

    @ticket_group.command(name="search", description="Find closed tickets by any word in the chat")
    @staff_only()
    async def ticket_search(self, interaction: discord.Interaction, text: str):
        rows = transcripts.readable(interaction.user, transcripts.search(text))
        if not rows:
            return await interaction.response.send_message("Nothing found.", ephemeral=True)
        await interaction.response.send_message(f"{len(rows)} ticket(s) mention \"{text}\":",
                                                view=transcripts.pick_list(rows), ephemeral=True)

    # ---------- relay ----------
    @commands.Cog.listener()
    async def on_message(self, msg: discord.Message):
        if msg.author.bot:
            return
        if isinstance(msg.channel, discord.DMChannel):
            return await self._from_member(msg)
        if isinstance(msg.channel, discord.Thread) and msg.channel.parent_id in self.desk_ids():
            await self._from_staff(msg)

    async def _files(self, msg: discord.Message) -> list[discord.File]:
        return [await a.to_file() for a in msg.attachments[:10] if a.size <= 10_000_000]

    async def _from_member(self, msg: discord.Message):
        t = open_ticket_for(msg.author.id)
        if not t:
            last = self._dm_nag.get(msg.author.id, 0)
            if db.now() - last > 600:
                self._dm_nag[msg.author.id] = db.now()
                sup = channel(self.guild, "support")
                old = self.reopenable(msg.author.id)
                if old:
                    v = discord.ui.View(timeout=None)
                    v.add_item(ReopenButton(old["id"]))
                    await msg.channel.send(f"Ticket {old['id']:04d} is closed. Still about that? Reopen it. Something "
                                           f"new? Open a ticket in {sup.mention if sup else '#support'}.", view=v)
                else:
                    where = sup.mention if sup else "#support"
                    await msg.channel.send(f"To get help, pick a topic in {where}: most fixes show straight away, "
                                           "and a person helps if it doesn't." if hc.enabled() else
                                           f"To get help, open a ticket in {where}.")
            return
        thread = await self.fetch_thread(t["thread_id"])
        if not thread:
            return await msg.channel.send("Your ticket can't be reached right now. Try again in a minute.")
        if has_secret(msg.content):
            return await self.secret(msg.channel, thread)
        if thread.archived:
            await thread.edit(archived=False)
        e = embed(description=msg.content[:4000] or "*(attachment)*", colour=discord.Colour(AMBER))
        e.set_author(name=f"{msg.author.display_name} (member)", icon_url=msg.author.display_avatar.url)
        copy = await thread.send(embed=e, files=await self._files(msg))
        link_copy(msg, copy, t["id"], "member")
        await msg.add_reaction("✅")
        if t["status"] == "bot":
            db.run("UPDATE tickets SET last_activity=? WHERE id=?", db.now(), t["id"])
            if msg.content:
                await self.helper_reply(t, msg.content)
            return
        db.run("UPDATE tickets SET status='open', last_activity=?, warned=0, handed=COALESCE(handed, ?) WHERE id=?",
               db.now(), db.now(), t["id"])
        if t["status"] != "open":
            set_card(t["id"], since=db.now())
            await self.refresh(t["id"])

    @staticmethod
    async def secret(dm, thread) -> None:
        """A password or a login never reaches the ticket, also when it was typed into an older message."""
        await dm.send(embed=embed("Not sent: that looks like a password or login",
                                  "Never share your password or your Roblox login (cookie) with anyone, staff included. Staff "
                                  "will never ask for it. If you already shared it somewhere, change your Roblox password now.", tone="bad"))
        if thread is not None:
            await thread.send("The player sent something that looked like a password. It is **not** in here, and the bot warned them.")

    async def _from_staff(self, msg: discord.Message):
        t = ticket_for_thread(msg.channel.id)
        if not t or msg.content.startswith(NOTE_PREFIX) or is_command(msg.content):
            return
        no = self.may_handle(msg.author, t)
        if no:
            return await msg.reply(f"The player doesn't see this. {no}", mention_author=False)
        if t["status"] == "closed":
            return await msg.reply("This ticket is closed. The player doesn't see this.", mention_author=False)
        if ms.answers_read(msg.author.id):
            return await self.hold(t, msg)
        if t["status"] == "bot":
            await self.handoff(t, "taken over", by=msg.author)
        ok = await self.relay_staff(t, msg.author, msg.content, await self._files(msg), src=msg)
        await msg.add_reaction("✅" if ok else "❌")
        if not ok:
            await msg.reply("It didn't arrive. Their DMs are closed, or they left.", mention_author=False)

    # ---------- a Trainee's first answers: the buddy reads them, then the bot sends them ----------
    async def hold(self, t, msg: discord.Message) -> None:
        """Not sent yet. More lines before the yes = one answer."""
        uid, tid, ref = msg.author.id, t["id"], f"ticket:{t['id']}"
        row = signoff.open_for("reply", ref)
        if row is not None and row["maker"] != uid:
            return await msg.reply("Somebody else's answer waits here already. Talk to them first with a line that starts with //.",
                                   mention_author=False)
        parts = dict((signoff.data(row) if row is not None else {}).get("parts") or {})
        if not self.put_held(t, uid, {**parts, str(msg.id): [msg.content, len(msg.attachments)]}, msg.jump_url):
            return await msg.reply("That's too long for one answer. Make it shorter and send it again.", mention_author=False)
        db.run("UPDATE tickets SET claimed_by=COALESCE(claimed_by, ?) WHERE id=?", uid, tid)
        crew.work(uid, "report" if t["topic"] == "report" else "ticket", ref)
        await msg.add_reaction("🕐")
        if row is None:
            said = await msg.reply(f"{reader(uid)} looks at it first. Then the bot sends it.", mention_author=False)
            db.kv_set(f"held_line:{tid}", said.id)
            await self.refresh(tid)

    def put_held(self, t, uid: int, parts: dict, link: str) -> bool:
        """On the buddy's desk: every word that will go out. False = too long to read in one go."""
        text = "\n".join(x for x, _ in parts.values() if x)
        if len(quote(text, 10 ** 6)) > 1900:
            return False
        shots = sum(n for _, n in parts.values())
        body = (f"**The player wrote**\n{quote(card_data(t['id']).get('problem') or '-', 400)}\n**Their answer**\n{quote(text, 10 ** 6)}"
                + (f"\n{shots} picture{'s' if shots != 1 else ''}, open the ticket to see" if shots else ""))
        self.bot.get_cog("Missions").ask("reply", uid, f"ticket:{t['id']}", f"Ticket {t['id']:04d}", body, "support", link=link,
                                         tid=t["id"], text=text, parts=parts, shots=shots)
        return True

    async def held_changed(self, channel_id: int, mid: int, new: str | None) -> bool:
        """A Trainee changed a line (or took it back: None) before their buddy's yes. True = it was one of those lines."""
        t = ticket_for_thread(channel_id)
        row = signoff.open_for("reply", f"ticket:{t['id']}") if t is not None else None
        parts = dict(signoff.data(row).get("parts") or {}) if row is not None else {}
        if str(mid) not in parts:
            return False
        if new is None or new.startswith(NOTE_PREFIX):
            parts.pop(str(mid))
        else:
            parts[str(mid)] = [new, parts[str(mid)][1]]
        if not any(x or n for x, n in parts.values()):
            signoff.drop("reply", row["ref"])
            crew.unwork(row["ref"], gone=True)
            await self.held_line(t, "You took it back. Nothing went out.")
            await self.refresh(t["id"])
        elif not self.put_held(t, row["maker"], parts, row["link"]):
            signoff.drop("reply", row["ref"])
            await self.held_line(t, "That's too long for one answer. Nothing went out. Make it shorter and send it again.")
        return True

    async def held_line(self, t, text: str) -> None:
        """The bot's line under a held answer says what happened with it."""
        mid = db.kv_get(f"held_line:{t['id']}")
        thread = await self.fetch_thread(t["thread_id"]) if mid else None
        if thread is not None:
            try:
                await thread.get_partial_message(int(mid)).edit(content=text, allowed_mentions=NONE)
            except discord.HTTPException as e:
                log.warning("ticket %s held line: %s", t["id"], e)

    async def send_held(self, info: dict) -> bool:
        """The buddy said yes: send exactly what they read."""
        t = ticket(int(info.get("tid") or 0))
        if t is None or t["status"] == "closed":
            return False
        row = signoff.last("reply", f"ticket:{t['id']}")
        uid = row["maker"] if row is not None else t["claimed_by"]
        g = self.hq()
        author = (self.guild.get_member(uid) if self.guild else None) or (g.get_member(uid) if g else None) or self.bot.get_user(uid)
        if author is None:
            return False
        if t["status"] == "bot":
            await self.handoff(t, "taken over", by=author)
        thread, files, src = await self.fetch_thread(t["thread_id"]), [], None
        mids = list(info.get("parts") or {})
        for mid in mids if thread is not None else []:
            try:
                src = await thread.fetch_message(int(mid))
                files += await self._files(src)
                await src.remove_reaction("🕐", self.bot.user)
                await src.add_reaction("✅")
            except discord.HTTPException:
                continue
        ok = await self.relay_staff(t, author, info.get("text") or "", files[:10], src=src if len(mids) == 1 else None)
        await self.held_line(t, "Sent to the player." if ok else "It didn't arrive. Their DMs are closed, or they left.")
        return ok

    async def relay_staff(self, t, author: discord.Member, content: str, files, src=None) -> bool:
        e = embed(description=content[:4000] or "*(attachment)*", colour=discord.Colour(GREEN))
        e.set_author(name=f"{author.display_name}, {staff_title(author.id)}", icon_url=author.display_avatar.url)
        from .community import template_menu, wants_templates
        # an answer about livery templates carries the menu itself (ticket 0054: the member couldn't use the post)
        sent = await self.send_to_user(t, e, files, view=template_menu() if wants_templates(content) else None)
        if not sent:
            return False
        if src is not None:
            link_copy(src, sent, t["id"], "staff")
        if content:
            db.kv_set(f"tlast:{t['id']}", content[:1200])   # pre-fills "Save your answer"
        now = db.now()
        set_card(t["id"], todo="")
        db.run("UPDATE tickets SET status='waiting', last_activity=?, warned=0, first_reply=COALESCE(first_reply, ?), "
               "claimed_by=COALESCE(claimed_by, ?) WHERE id=?", now, now, author.id, t["id"])
        s = crew.get(author.id)
        if s is not None and s.status == "active" and ticket(t["id"])["claimed_by"] == author.id:
            crew.work(author.id, "report" if t["topic"] == "report" else "ticket", f"ticket:{t['id']}")   # one ticket = one task
        await self.refresh(t["id"])
        return True

    # ---------- deletes and edits follow the message to the other side ----------
    async def _copy_of(self, payload_message_id: int):
        row = db.one("SELECT * FROM relay_map WHERE src=?", payload_message_id)
        if not row:
            return None, None
        try:
            ch = self.bot.get_channel(row["dst_channel"]) or await self.bot.fetch_channel(row["dst_channel"])
            return row, await ch.fetch_message(row["dst"])
        except discord.HTTPException:
            return row, None

    @commands.Cog.listener()
    async def on_raw_message_delete(self, payload: discord.RawMessageDeleteEvent):
        if await self.held_changed(payload.channel_id, payload.message_id, None):
            return
        row, copy = await self._copy_of(payload.message_id)
        if not row or not copy:
            return
        try:
            if row["side"] == "staff":            # staff deleted in the inbox -> remove it from the member's DMs
                await copy.delete()
            else:                                  # member deleted their DM -> staff keep it, marked
                e = copy.embeds[0]
                e.set_footer(text="The member deleted this message")
                await copy.edit(embed=e)
        except discord.HTTPException as e:
            log.warning("relay delete: %s", e)
        db.run("DELETE FROM relay_map WHERE src=?", payload.message_id)

    @commands.Cog.listener()
    async def on_raw_message_edit(self, payload: discord.RawMessageUpdateEvent):
        content = payload.data.get("content")
        if content is None or not payload.data.get("edited_timestamp") or payload.data.get("author", {}).get("bot"):
            return   # link previews loading also fire this; only real edits have edited_timestamp
        if await self.held_changed(payload.channel_id, payload.message_id, content):
            return
        row, copy = await self._copy_of(payload.message_id)
        if not row or not copy or not copy.embeds:
            return
        by = int((payload.data.get("author") or {}).get("id") or 0)
        place = self.bot.get_channel(payload.channel_id) or await self.bot.fetch_channel(payload.channel_id)
        if row["side"] == "staff" and (content.startswith(NOTE_PREFIX) or is_command(content) or ms.answers_read(by)):
            return await place.get_partial_message(payload.message_id).reply(
                "The player still sees what you wrote first. Something to add? Send a new message.", mention_author=False)
        if row["side"] == "member" and has_secret(content):
            return await self.secret(place, copy.channel)
        e = copy.embeds[0]
        e.description = content[:4000] or "*(attachment)*"
        e.set_footer(text="Edited")
        try:
            await copy.edit(embed=e)
        except discord.HTTPException as err:
            log.warning("relay edit: %s", err)

    # ---------- timers ----------
    @tasks.loop(minutes=5)
    @guarded
    async def timers(self):
        if not self.guild:
            return
        now = db.now()
        for t in db.q("SELECT * FROM tickets WHERE status NOT IN ('closed', 'bot', 'closing') AND first_reply IS NULL "
                      "AND nudged=0 AND COALESCE(handed, created)<?", now - self.late_hours() * 3600):
            if waits_for_us(t["id"]):
                continue
            db.run("UPDATE tickets SET nudged=1 WHERE id=?", t["id"])
            await self.call(await self.fetch_thread(t["thread_id"]), t, late=True)
        await self.free_forgotten(now)
        for t in db.q("SELECT * FROM tickets WHERE status='waiting' AND warned=0 AND last_activity<?", now - WARN_AFTER):
            if waits_for_us(t["id"]):            # the player can't do anything: no "do you still need help?"
                continue
            await self.send_to_user(t, embed(f"Still need help with ticket {t['id']:04d}?",
                                             "Reply here if you do. Otherwise it closes by itself in 24 hours.",
                                             colour=discord.Colour(AMBER)))
            db.run("UPDATE tickets SET warned=1 WHERE id=?", t["id"])
        closes = [(t, "auto-closed after 48 h without a reply") for t in db.q(
                      "SELECT * FROM tickets WHERE status='waiting' AND warned=1 AND last_activity<?", now - CLOSE_AFTER)]
        closes += [(t, "closed, the member stopped answering the Support Agent") for t in db.q(
                      "SELECT * FROM tickets WHERE status='bot' AND last_activity<?", now - WARN_AFTER)]
        closes += [(t, "closed, the member didn't answer within 24 h") for t in db.q(
                      "SELECT * FROM tickets WHERE status='closing' AND last_activity<?", now - WARN_AFTER)]
        closes = [(t, why) for t, why in closes if not waits_for_us(t["id"])]
        for t, why in closes:
            try:
                await self.close(t, by=None, reason=why)
            except Exception:
                log.exception("ticket %s auto-close", t["id"])
        await self.lift_blacklists()
        await self.post_queues()
        await self.redraw_all()

    async def free_forgotten(self, now: float) -> int:
        """Somebody took it, the player waits, and they are away or didn't write for 12 hours: anybody can take it again."""
        n = 0
        for t in db.q("SELECT * FROM tickets WHERE status='open' AND claimed_by IS NOT NULL ORDER BY created") if launched() else []:
            who, quiet = t["claimed_by"], now - (card_data(t["id"]).get("since") or t["last_activity"] or t["created"])
            away = not signoff.here(who, now) and quiet > 1800
            if n >= 5 or not (away or quiet > self.late_hours() * 3600) or waits_for_us(t["id"]):
                continue
            db.run("UPDATE tickets SET claimed_by=NULL WHERE id=? AND claimed_by=?", t["id"], who)
            await self.note(t, f"{names.who(who)} isn't here right now, so somebody else can take it.")
            await self.refresh(t["id"])
            n += 1
        return n

    @timers.before_loop
    async def _wait_timers(self):
        await self.bot.wait_until_ready()

    # ---------- staff commands ----------
    @ticket_group.command(name="reply", description="Send a ready-made answer (inside a ticket)")
    @staff_only()
    async def reply(self, interaction: discord.Interaction, name: str):
        t = ticket_for_thread(interaction.channel_id)
        text = cfg()["support"]["snippets"].get(name)
        if not t or not text:
            return await cards.show(interaction, cards.note("Not here", "Use this inside a ticket, with one of the names it shows."))
        no = self.may_handle(interaction.user, t)
        if no or t["status"] == "closed":
            return await cards.show(interaction, cards.note("Not this time", no or "This ticket is closed."))
        if ms.answers_read(interaction.user.id):
            return await cards.show(interaction, cards.note("Type it yourself", f"{reader(interaction.user.id)} reads your first answers "
                                                            "before the player gets them."))
        await interaction.response.defer(thinking=True)   # answer first: a timed-out reply would get retried = sent twice
        ok = await self.relay_staff(t, interaction.user, text, [])
        await interaction.followup.send(f"{'Sent' if ok else 'It did not arrive, their messages are off'}:\n{text}")

    @reply.autocomplete("name")
    async def _reply_names(self, interaction, current: str):
        return [app_commands.Choice(name=f"{k}: {v[:60]}", value=k)
                for k, v in cfg()["support"]["snippets"].items() if current.lower() in k][:25]

    @ticket_group.command(name="close", description="Close this ticket now (inside a ticket)")
    @staff_only()
    async def close_ticket(self, interaction: discord.Interaction):
        t = ticket_for_thread(interaction.channel_id)
        if not t or t["status"] == "closed":
            return await cards.show(interaction, cards.note("Not here", "Use this inside an open ticket."))
        no = self.may_handle(interaction.user, t) or self.may_close(interaction.user.id, t)
        if no:
            return await cards.show(interaction, cards.note("Not yet", no))
        if ms.answers_read(interaction.user.id):
            return await self.close_pick(interaction, t["id"], "ask")
        await interaction.response.send_message("Closing it.", ephemeral=True)
        await self.close(t, by=interaction.user)

    @ticket_group.command(name="stats", description="This month's support numbers")
    @staff_only()
    async def ticket_stats(self, interaction: discord.Interaction):
        await interaction.response.send_message(embed=self.stats_embed(dt.datetime.now(dt.timezone.utc)),
                                                ephemeral=True)

    def stats_embed(self, month: dt.datetime, title: str | None = None) -> discord.Embed:
        start = month.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        end = (start + dt.timedelta(days=32)).replace(day=1)
        a, b = start.timestamp(), end.timestamp()
        total = db.one("SELECT COUNT(*) n FROM tickets WHERE created BETWEEN ? AND ?", a, b)["n"]
        rows = db.q("SELECT claimed_by, COUNT(*) n, AVG(rating) r, AVG(first_reply-created) f FROM tickets "
                    "WHERE status='closed' AND closed BETWEEN ? AND ? AND claimed_by IS NOT NULL "
                    "GROUP BY claimed_by ORDER BY n DESC LIMIT 10", a, b)
        e = embed(title or f"Support in {start:%B %Y}",
                  f"**{total}** tickets opened.\n"
                  f"**{db.kv_get('triage_solved', 0)}** solved by the Help Center (all time).")
        lines = []
        for r in rows:
            rating = f"{r['r']:.1f}★ rating" if r["r"] else "No ratings"
            lines.append(f"{names.who(r['claimed_by'])}: **{r['n']}** closed\n"
                         f"-# {rating}. First reply in {round((r['f'] or 0) / 60)} min.")
        while len("\n".join(lines)) > 1024:      # an embed field holds 1024 characters
            lines.pop()
        e.add_field(name="Who helped", value="\n".join(lines) or "No closed tickets yet.", inline=False)
        return e


async def setup(bot):
    await bot.add_cog(Tickets(bot))
