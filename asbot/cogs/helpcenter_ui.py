"""Help Center screens in #support (step 4c). Everything here is private (ephemeral) to the member.

1. Topic picked in the #support menu -> "Which one is it?" list (that topic's answers + "My problem isn't listed").
2. Picking one -> the answer card: That fixed it / Still not working (-> the topic's form, then a ticket).
   Answers with an `action` are a button instead (Report it, Report a player, Appeal, Apply, Post an idea).
3. "My problem isn't listed" -> the form -> an idea ("can you add...") gets #ideas; a clear match or a known issue
   gets "Is it one of these?"; anything else opens the ticket straight away. "None of these" always opens it.
The library and matching live in asbot/helpcenter.py. cogs/tickets.py imports this file, so it's imported lazily here.
"""
from __future__ import annotations

import discord

from .. import cards, helpcenter as hc, ui
from ..core import channel, is_staff, log

MORE = "_more"
PICKER_ANSWERS = {"livery_templates", "custom_livery_how"}   # answers that carry the template menu itself
ACTIONS = {"bug": "Report it", "report": "Report a player", "appeal": "Appeal", "apply": "Apply"}
BUTTONS = {"fix": ("That fixed it", discord.ButtonStyle.success),
           "still": ("Still not working", discord.ButtonStyle.secondary),
           "back": ("Back to the list", discord.ButtonStyle.secondary),
           "none": ("None of these, open a ticket", discord.ButtonStyle.secondary),
           "help": ("No, I need help", discord.ButtonStyle.secondary),
           "known": ("Yes, it's that", discord.ButtonStyle.success),
           "on": ("Turn it back on", discord.ButtonStyle.secondary)}


def _tk():
    from . import tickets
    return tickets


def _feedback_button(guild) -> discord.ui.Button | None:
    feed = channel(guild, "feedback") if guild else None
    return discord.ui.Button(label="Post an idea", url=feed.jump_url, emoji="💡") if feed else None


def _card(*parts) -> cards.CardView:
    return cards.CardView(cards.container(*parts, accent=ui.BRAND))


def done_card(title: str, body: str) -> cards.CardView:
    return _card(cards.title(title), cards.text(body))


def list_card(topic: str) -> cards.CardView:
    return _card(cards.title(_tk().topic_label(topic), "Pick your problem below. The fix shows straight away."),
                 cards.row(ProblemSelect(topic)),
                 cards.small("Not in the list? Pick **My problem isn't listed** at the bottom."))


def answer_card(aid: str, topic: str, guild) -> cards.CardView:
    a = hc.get(aid)
    act = a.get("action")
    if act == "ideas":
        buttons = [_feedback_button(guild)]
    elif act in ACTIONS:
        buttons = [HCButton("go", topic, aid)]
    else:
        buttons = [HCButton("fix", topic, aid), HCButton("still", topic, aid)]
    buttons.append(HCButton("back", topic, ""))
    extra = []
    if aid in PICKER_ANSWERS:   # 12-05 ticket 0046: the templates post is locked, members read "only moderators"
        from .community import LiveryPick
        extra.append(cards.row(LiveryPick()))
    return _card(cards.title(a["title"]), cards.text(hc.render(a["text"], guild)[:3500]), *extra,
                 cards.row(*[b for b in buttons if b is not None]))


def decide(text: str, topic: str, tried=()) -> tuple[str, list[str], str | None]:
    """What a member sees after typing their problem: ("idea", [], None) / ("pick", answer ids, known issue) /
    ("open", [], None). A bug report is never sent to #ideas."""
    if topic not in ("bug", "report") and hc.is_request(text):
        return "idea", [], None
    ids = hc.suggest(text, topic, skip=set(tried))
    issue = _tk().known_issue(text) if topic in _tk().ISSUE_TOPICS else None
    return ("pick", ids, issue) if (ids or issue) else ("open", [], None)


def pick_card(topic: str, ids: list[str], issue: str | None) -> cards.CardView:
    parts = [cards.title("Is it one of these?", "Pick one to see the fix.")]
    if ids:
        parts.append(cards.row(*[HCButton("show", topic, aid) for aid in ids]))
    if issue:
        parts += [cards.divider(), cards.text(f"⚠️ **We already know about this:** {issue}\nThe team is fixing it."),
                  cards.row(HCButton("known", topic, ""))]
    parts += [cards.divider(), cards.row(HCButton("none", topic, ""))]
    return _card(*parts)


def idea_card(topic: str, guild) -> cards.CardView:
    feed = _feedback_button(guild)
    return _card(cards.title("That sounds like an idea for the game 💡"),
                 cards.text("Support can't add things to the game. Post it where the team and other players see it, "
                            "and people can vote on it."),
                 cards.row(*[b for b in (feed, HCButton("help", topic, "")) if b is not None]))


async def show(interaction: discord.Interaction, aid: str, topic: str) -> None:
    if not hc.get(aid) or hc.paused(aid):
        return await interaction.response.edit_message(view=list_card(topic))
    hc.note(aid, "shown")
    await interaction.response.edit_message(view=answer_card(aid, topic, interaction.guild))


async def after_form(interaction: discord.Interaction, topic: str, text: str, extra: str, username: str,
                     tried: list[str]) -> None:
    """The member typed their problem ("My problem isn't listed" or the bug form)."""
    what, ids, issue = decide(f"{text} {extra}".strip(), topic, tried)
    if what == "open":
        await interaction.response.defer(ephemeral=True, thinking=True)
        return await interaction.client.get_cog("Tickets").open(interaction, topic, text, extra, username,
                                                                tried=tried)
    hc.hold(interaction.user.id, topic=topic, text=text, extra=extra, username=username, tried=list(tried))
    view = idea_card(topic, interaction.guild) if what == "idea" else pick_card(topic, ids, issue)
    await interaction.response.send_message(view=view, ephemeral=True)


async def to_ticket(interaction: discord.Interaction, topic: str, tried: list[str]) -> None:
    """Still not working / None of these: open with what they already typed, or ask for it now."""
    tk = _tk()
    cog = interaction.client.get_cog("Tickets")
    blocked = cog.blocked_reason(interaction.user)
    if blocked:
        return await interaction.response.send_message(blocked, ephemeral=True)
    h = hc.held(interaction.user.id)
    if h and h.get("topic") == topic:
        hc.drop(interaction.user.id)
        tried = list(dict.fromkeys([*(h.get("tried") or []), *tried]))
        await interaction.response.edit_message(view=done_card("Opening a ticket", "A person will help you in your "
                                                                                   "DMs."))
        return await cog.open(interaction, topic, h["text"], h.get("extra", ""), h.get("username", ""), tried=tried)
    await interaction.response.send_modal(tk.IssueModal(tk.topics()[topic], tk.knows_roblox(interaction),
                                                        tried=tried))


async def run_action(interaction: discord.Interaction, aid: str) -> None:
    tk = _tk()
    act = (hc.get(aid) or {}).get("action")
    if act == "apply":
        return await interaction.client.get_cog("Applications").start(interaction)
    blocked = interaction.client.get_cog("Tickets").blocked_reason(interaction.user)
    if blocked:
        return await interaction.response.send_message(blocked, ephemeral=True)
    if act == "appeal":
        return await interaction.response.send_modal(tk.AppealModal())
    if act in ("bug", "report") and act in tk.topics():
        # a bug is checked against the library + known issues first; a report goes straight to a person
        return await interaction.response.send_modal(tk.IssueModal(tk.topics()[act], tk.knows_roblox(interaction),
                                                                   check=act == "bug"))
    await interaction.response.send_message("That isn't available right now.", ephemeral=True)


class ProblemSelect(discord.ui.DynamicItem[discord.ui.Select], template=r"asbot:hc:list:(?P<topic>[a-z]+)"):
    def __init__(self, topic: str):
        opts = [discord.SelectOption(label=hc.get(aid)["title"][:100], value=aid) for aid in hc.topic_ids(topic)]
        opts.append(discord.SelectOption(label="My problem isn't listed", value=MORE, emoji="✏️"))
        super().__init__(discord.ui.Select(custom_id=f"asbot:hc:list:{topic}", placeholder="Which one is it?",
                                           options=opts[:25]))
        self.topic = topic

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["topic"])

    async def callback(self, interaction: discord.Interaction):
        tk = _tk()
        aid = self.item.values[0]
        if aid != MORE:
            return await show(interaction, aid, self.topic)
        blocked = interaction.client.get_cog("Tickets").blocked_reason(interaction.user)
        if blocked:
            return await interaction.response.send_message(blocked, ephemeral=True)
        await interaction.response.send_modal(tk.IssueModal(tk.topics()[self.topic], tk.knows_roblox(interaction),
                                                            check=True))


class HCButton(discord.ui.DynamicItem[discord.ui.Button],
               template=r"asbot:hc:(?P<act>fix|still|go|none|help|back|show|known|on):(?P<topic>[a-z]*):(?P<aid>[a-z0-9_]*)"):
    def __init__(self, act: str, topic: str, aid: str):
        if act == "show":
            label, style = (hc.get(aid) or {}).get("title", "Show")[:80], discord.ButtonStyle.primary
        elif act == "go":
            label, style = ACTIONS.get((hc.get(aid) or {}).get("action"), "Open"), discord.ButtonStyle.primary
        else:
            label, style = BUTTONS[act]
        super().__init__(discord.ui.Button(label=label, style=style, custom_id=f"asbot:hc:{act}:{topic}:{aid}"))
        self.act, self.topic, self.aid = act, topic, aid

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["act"], match["topic"], match["aid"])

    async def callback(self, interaction: discord.Interaction):
        act, topic, aid, uid = self.act, self.topic, self.aid, interaction.user.id
        if act == "on":
            cog = interaction.client.get_cog("Tickets")
            member = cog.guild.get_member(uid) if cog else None
            if not (member and is_staff(member)):
                return await interaction.response.send_message("Staff only.", ephemeral=True)
            hc.unpause(aid)
            log.info("help center: %s turned back on by %s", aid, uid)
            return await interaction.response.edit_message(
                content=f"✅ Turned back on by {interaction.user.mention} (its count starts again).", view=None)
        if act == "fix":
            hc.note(aid, "fixed")
            hc.drop(uid)
            return await interaction.response.edit_message(
                view=done_card("Glad that fixed it! ✈️", "Need anything else? Pick a topic in the menu again."))
        if act == "still":
            if hc.note(aid, "broken"):
                await interaction.client.get_cog("Tickets").answer_paused(aid)
            return await to_ticket(interaction, topic, [aid])
        if act in ("none", "help"):
            return await to_ticket(interaction, topic, [])
        if act == "known":
            hc.drop(uid)
            return await interaction.response.edit_message(view=done_card(
                "Thanks! No ticket needed",
                "The team is already fixing it. When the fix is out, it leaves the Known issues line in this "
                "channel."))
        if act == "back":
            return await interaction.response.edit_message(view=list_card(topic))
        if act == "show":
            return await show(interaction, aid, topic)
        if act == "go":
            return await run_action(interaction, aid)


ITEMS = (ProblemSelect, HCButton)
