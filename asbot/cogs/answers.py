"""Saved answers: somebody writes down what helped one player, and every player with the same problem finds it.

One form everywhere: /answer add, the menu on a ticket, Apps on a message, the tools list. Rough notes become steps
(faq.write_answer), and the person sees the answer the way players will. Then a second person looks at it: what players read
never goes out on one name. Only Kian and Dalz save at once. Signed = it is in the Help Center (cogs/missions.py signed_answer).
"""
from __future__ import annotations

from dataclasses import dataclass

import discord
from discord import app_commands
from discord.ext import commands

from .. import ai, cards, crew, db, faq, signoff, ui
from .. import helpcenter as hc
from ..core import is_staff, log_staff, staff_only


def quote(text: str, n: int = 1500) -> str:
    text = text.strip()[:n]
    return "\n".join("> " + x for x in text.splitlines() if x.strip())


def alone(uid: int) -> bool:
    """Kian and Dalz save at once. Everybody else gets a second name."""
    return uid in signoff.bosses()


def may_remove(uid: int) -> bool:
    """Taking one away: a Senior or higher."""
    s = crew.get(uid)
    return not (s and s.status == "active" and s.level < crew.LEVEL["senior"])


@dataclass
class Draft:
    problem: str
    text: str
    topic: str
    tid: int | None = None             # the ticket it comes from
    fid: int | None = None             # a saved answer that changes
    back: int | None = None            # it was sent back (signoffs.id): this is the next try


def where_pick(topic: str) -> discord.ui.Label:
    """The question "Where do players look for it?" in a form."""
    return discord.ui.Label(text="Where do players look for it?", component=discord.ui.Select(options=[
        discord.SelectOption(label=name, value=key, default=key == topic) for key, name in hc.places()]))


class AnswerModal(discord.ui.Modal, title="Save an answer"):
    def __init__(self, problem: str = "", notes: str = "", topic: str = "", tid: int | None = None, fid: int | None = None,
                 back: int | None = None, redraw: bool = False):
        super().__init__(timeout=1800)
        self.tid, self.fid, self.back, self.redraw = tid, fid, back, redraw        # redraw = the card it was opened from changes
        problem = " ".join(problem.split())
        topic = topic if topic in dict(hc.places()) else hc.guess_topic(problem) if problem else "help"
        self.problem = discord.ui.TextInput(min_length=4, max_length=90, placeholder="I can't find my livery",
                                            default=(problem if len(problem) <= 90 else problem[:89] + "…") or None)
        self.notes = discord.ui.TextInput(style=discord.TextStyle.paragraph, min_length=10, max_length=1500,
                                          placeholder="open the shop, press Passes, press La Palma", default=notes.strip()[:1500] or None)
        self.where = where_pick(topic)
        self.add_item(discord.ui.Label(text="The problem, in a few words", component=self.problem))
        self.add_item(discord.ui.Label(text="What helps?", description="Short notes are fine. Try it in the game first.", component=self.notes))
        self.add_item(self.where)

    async def on_submit(self, interaction: discord.Interaction):
        if self.redraw:
            await interaction.response.defer()
        else:
            await interaction.response.defer(ephemeral=True, thinking=True)
        problem, notes = " ".join(str(self.problem).split()), str(self.notes)
        text = await ai.polish(problem, notes) or faq.write_answer(notes)
        d = Draft(problem, text[:1500], self.where.component.values[0], self.tid, self.fid, self.back)
        if self.redraw:
            return await interaction.edit_original_response(view=Preview(d, interaction.user.id))
        await interaction.followup.send(view=Preview(d, interaction.user.id), ephemeral=True)


class Press(discord.ui.Button):
    def __init__(self, label: str, do, main: bool = False):
        super().__init__(label=label, style=discord.ButtonStyle.primary if main else discord.ButtonStyle.secondary)
        self.do = do

    async def callback(self, interaction: discord.Interaction):
        await self.do(interaction)


def like(problem: str, fid: int | None) -> str | None:
    """An answer about the same thing is there already: two of its words (or all of them) are in this title too."""
    def words(s: str) -> set:
        return {w.rstrip("s") for w in faq.WORD.findall(s.lower()) if len(w) > 2 and w not in faq.STOPWORDS}
    for aid in hc.suggest(problem):
        theirs = words(hc.get(aid)["title"])
        if (fid is None or faq.own_id(aid) != fid) and theirs and len(theirs & words(problem)) >= min(2, len(theirs)):
            return aid
    return None


class Preview(cards.CardView):
    """The answer the way players will see it, before it goes anywhere."""

    def __init__(self, d: Draft, uid: int):
        self.d, self.done = d, False
        there = like(d.problem, d.fid)
        super().__init__(cards.container(
            cards.title(d.problem), cards.text(hc.render(d.text)), cards.divider(),
            cards.row(Press("Save it" if alone(uid) else "Hand it in", self.save, main=True), Press("Change it", self.change),
                      Press("Cancel", self.cancel)),
            cards.small(f"This is how players see it, under **{hc.place(d.topic)}**."
                        + (f"\nThere is one like it already: **{hc.get(there)['title']}**" if there else ""))), timeout=900)

    async def save(self, it: discord.Interaction) -> None:
        if self.done:
            return await it.response.defer()
        self.done = True
        said = hand_in(it.user.id, self.d)
        if self.d.back:                                # from My Desk: back to it
            await cards.wait(it)
            return await it.client.get_cog("Desk").open(it, ". ".join(said))
        self.stop()
        await it.response.edit_message(view=cards.note(*said))
        if alone(it.user.id):
            await log_staff(it.guild, f"{it.user.mention} saved an answer for players: {self.d.problem}", kind="Tickets")

    async def change(self, it: discord.Interaction) -> None:
        d = self.d
        await it.response.send_modal(AnswerModal(d.problem, d.text, d.topic, d.tid, d.fid, d.back, redraw=True))

    async def cancel(self, it: discord.Interaction) -> None:
        self.done = True
        if self.d.back:
            await cards.wait(it)
            return await it.client.get_cog("Desk").open(it)
        self.stop()
        await it.response.edit_message(view=cards.note("Not saved", "Nothing changed."))


def hand_in(uid: int, d: Draft) -> tuple[str, str]:
    """Kian and Dalz save it at once, everybody else's goes on the sign list. Returns what the person reads."""
    old = faq.get(d.fid) if d.fid else None
    if alone(uid):
        if old is not None:
            faq.update(d.fid, title=d.problem, answer=d.text, topic=d.topic)
        else:
            faq.add(d.problem, d.text, uid, d.topic)
        return "Saved", "Every player can find it now."
    body = f"Players find it under **{hc.place(d.topic)}**.\n{quote(d.text)}" + (
        f"\nBefore:\n{quote(old['answer'], 700)}" if old is not None else "")
    signoff.add("answer", f"saved:{d.fid}:{uid}" if old is not None else f"answer:{uid}:{d.problem.lower()}"[:120], uid,
                f"{'Changed' if old is not None else 'New'} answer: {d.problem}", body, team="support",
                extra={"problem": d.problem, "answer": d.text, "topic": d.topic, "fid": d.fid if old is not None else None})
    if d.back:
        signoff.seen(d.back)
    return "Handed in", "Somebody else looks at it first. Then every player can find it."


def list_card() -> discord.Embed:
    rows = db.q("SELECT * FROM faq ORDER BY topic IS NULL, id DESC")
    if not rows:
        return ui.card("Saved answers", "None yet. Add one with `/answer add`.")
    lines = [f"**{faq.name(r)}**\n{r['answer'][:90]}\n-# Number {r['id']}. "
             + (f"Players find it under {hc.place(r['topic'])}." if r["topic"] else "Only staff see this one. `/answer edit` gives it a place.")
             for r in rows[:15]]
    more = f"\n\n-# And {len(rows) - 15} more" if len(rows) > 15 else ""
    return ui.card("Saved answers", "\n\n".join(lines) + more)


class Answers(commands.Cog):
    group = app_commands.Group(name="answer", description="Help Center answers (staff)",
                               default_permissions=discord.Permissions(moderate_members=True))

    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @group.command(name="add", description="Write down what helps, so every player finds it")
    @staff_only()
    async def add(self, interaction: discord.Interaction):
        await interaction.response.send_modal(AnswerModal())

    @group.command(name="list", description="Every saved answer")
    @staff_only()
    async def list_(self, interaction: discord.Interaction):
        await interaction.response.send_message(embed=list_card(), ephemeral=True)

    @group.command(name="edit", description="Change a saved answer")
    @staff_only()
    async def edit(self, interaction: discord.Interaction, number: int):
        row = faq.get(number)
        if not row:
            return await interaction.response.send_message(f"There is no answer {number}.", ephemeral=True)
        await interaction.response.send_modal(AnswerModal(row["title"] or "", row["answer"], row["topic"] or "", fid=number))

    @group.command(name="remove", description="Take a saved answer away (Seniors)")
    @staff_only()
    async def remove(self, interaction: discord.Interaction, number: int):
        await self.take_away(interaction, number)

    async def take_away(self, interaction: discord.Interaction, number: int) -> None:
        if not may_remove(interaction.user.id):
            return await interaction.response.send_message("A Senior takes these away. Is one wrong? Change it with `/answer edit`.",
                                                           ephemeral=True)
        row = faq.get(number)
        if not row:
            return await interaction.response.send_message(f"There is no answer {number}.", ephemeral=True)
        faq.remove(number)
        await interaction.response.send_message("It's gone. Players don't find it any more.", ephemeral=True)
        await log_staff(interaction.guild, f"{interaction.user.mention} took an answer away: {faq.name(row)}", kind="Tickets")

    @group.command(name="test", description="Type a problem like a player would: see what they get")
    @staff_only()
    async def test(self, interaction: discord.Interaction, problem: str):
        found = [hc.get(a) for a in hc.suggest(problem)]
        if not found:
            return await interaction.response.send_message(view=cards.note(
                "They'd get a person", "No answer fits. Add one with `/answer add`."), ephemeral=True)
        await interaction.response.send_message(view=cards.note(
            found[0]["title"], hc.render(found[0]["text"], interaction.guild)[:3000],
            small_line="They could also pick: " + ", ".join(a["title"] for a in found[1:]) if found[1:] else ""), ephemeral=True)

    @edit.autocomplete("number")
    @remove.autocomplete("number")
    async def _numbers(self, interaction: discord.Interaction, current: str):
        if not is_staff(interaction.user):
            return []
        rows = db.q("SELECT * FROM faq ORDER BY id DESC")
        return [app_commands.Choice(name=f"{r['id']}: {faq.name(r)}"[:100], value=r["id"])
                for r in rows if current.lower() in f"{r['id']} {faq.name(r)}".lower()][:25]


async def setup(bot):
    await bot.add_cog(Answers(bot))
