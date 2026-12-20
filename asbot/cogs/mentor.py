"""The setup, the Discord side (rules: asbot/mentor.py). One message that changes in place: a DM, or the private card of
My Desk. The buttons read where someone is from the database, so they keep working after a restart.
DMs closed? No problem: **Start** in #start-here opens the same card."""
from __future__ import annotations

import io
import logging
from datetime import datetime, timezone

import discord
from discord.ext import commands, tasks

from .. import cards, crew, db, hqguide, mentor, records, retest, staffprofile as sp, teamset, training
from ..core import guarded
from . import hq as hqmod

log = logging.getLogger(__name__)
PICTURE = "staff-card.png"
FIELDS = ("devices", "langs", "tz")


def gid() -> int | None:
    g = hqmod.conf().get("guild_id")
    return int(g) if g else None


def L(text: str) -> str:
    return hqguide.links(text, gid(), cmds=False)   # the setup is read in a DM


def go(*a, **k):
    from .desk import GoButton
    return GoButton(*a, **k)


def _tz_label(mins: int) -> str:
    t = datetime.now(timezone.utc).timestamp() + mins * 60
    return f"{datetime.fromtimestamp(t, timezone.utc):%H:%M} ({crew.tz_text(mins)})"


class FieldSelect(discord.ui.DynamicItem[discord.ui.Select],
                  template=r"asbot:mnts:(?P<f>devices|langs|tz|days|hours):(?P<uid>\d+)"):
    PH = {"devices": "What do you play on?", "langs": "Languages you can help in", "tz": "What time is it for you now?",
          "days": "Your usual days", "hours": "Your usual hours"}

    def __init__(self, f: str, uid: int):
        prof = sp.get(uid)
        s = crew.get(uid)
        if f == "tz":
            cur = s.tz_min if s and sp.tz_set(uid) else None
            opts = [discord.SelectOption(label=_tz_label(m), value=str(m), default=m == cur) for m in sp.TZ_CHOICES]
            hi = 1
        elif f == "days":
            opts = [discord.SelectOption(label=n, value=str(i), default=i in prof["days"]) for i, n in enumerate(sp.DAYS)]
            hi = 7
        elif f == "hours":
            opts = [discord.SelectOption(label=sp.block_label(i), value=str(i), default=i in prof["hours"])
                    for i in range(len(sp.BLOCKS))]
            hi = len(opts)
        else:
            allv = sp.LANGS if f == "langs" else sp.DEVICES
            opts = [discord.SelectOption(label=v, value=v, default=v in prof[f]) for v in allv]
            hi = len(allv)
        super().__init__(discord.ui.Select(custom_id=f"asbot:mnts:{f}:{uid}", placeholder=self.PH[f], options=opts,
                                           min_values=1, max_values=hi))
        self.f, self.uid = f, uid

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["f"], int(match["uid"]))

    async def callback(self, it: discord.Interaction):
        if it.user.id != self.uid:
            return await it.response.send_message("This card belongs to someone else.", ephemeral=True)
        vals = self.item.values
        if self.f == "tz":
            sp.set_tz(self.uid, int(vals[0]))
        else:
            sp.set_field(self.uid, self.f, vals)
        await cards.show(it, render(self.uid))


class StepButton(discord.ui.DynamicItem[discord.ui.Button],
                 template=r"asbot:mnt:(?P<act>start|next|back|agree):(?P<uid>\d+):(?P<step>\d+)"):
    LABEL = {"start": "Start", "next": "Next", "back": "Back", "agree": "I agree"}

    def __init__(self, act: str, uid: int, step: int):
        super().__init__(discord.ui.Button(
            label=self.LABEL[act], custom_id=f"asbot:mnt:{act}:{uid}:{step}",
            style=discord.ButtonStyle.secondary if act == "back" else discord.ButtonStyle.primary))
        self.act, self.uid, self.step = act, uid, step

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["act"], int(match["uid"]), int(match["step"]))

    async def callback(self, it: discord.Interaction):
        await it.client.get_cog("Mentor").press(it, self.act, self.uid, self.step)


def fields(team: str | None) -> tuple[str, ...]:
    """Two quick questions. Support also says which languages, so nobody waits for an answer they can read."""
    return FIELDS if team == "support" else ("devices", "tz")


def screen(uid: int, key: str, r) -> list:
    """The words of one card."""
    s = crew.get(uid)
    rank, team = (s.rank, s.team) if s else (r["rank"], r["team"])
    title = crew.title(team, rank, hqmod.teams()) if rank else "staff"
    if key == "welcome":
        w = teamset.get(team, "welcome") if team in teamset.TEAMS else ""
        if retest.is_temp(uid):
            return [cards.title("Welcome, tester", "We fixed a lot of bugs in Airport Simulator. You play, and see if they are really gone."),
                    cards.text("Two quick questions, our promises, and you can start.\nIt takes 2 minutes.")]
        if db.kv_get(f"mentor_kind:{uid}") == "back":
            return [cards.title("Welcome back", f"You are **{title}** again."),
                    cards.text("Two quick questions, our promises, and you're in.\nIt takes 2 minutes.")]
        return [cards.title("Welcome to the team", f"You are **{title}**."),
                cards.text("> " + w) if w else None,
                cards.text("Two quick questions, our promises, and you're in.\nIt takes 2 minutes.")]
    if key == "promo":
        up = db.kv_get(f"mentor_kind:{uid}") != "move"      # set by /seat set: a better rank, or another department
        return [cards.title(f"You are {title} now", "Well done, you earned it." if up else "A new place, the same way of working."),
                cards.text(L("\n".join(f"- {x}" for x in mentor.powers(rank))))]
    if key == "you":
        return [cards.title("Two quick questions" if len(fields(team)) == 2 else "Three quick questions",
                            "So you only get work you can do, at a time that fits you.")]
    if key.startswith("ag"):
        ag = hqguide.data().get("agreement") or {}
        n = int(key[2:])
        new = ag.get("changed") if r["flow"] != "hire" and n == 0 else None
        return [cards.title(ag.get("title", "Staff Agreement"), new or None),
                *[cards.section(head, L(body)) for head, body in mentor.agreement_cards()[n]],
                cards.small(f"Card {n + 1} of {len(mentor.agreement_cards())}. Your parents may read this with you.")]
    if key == "signed":
        return [cards.title("Thank you", "Saved. Nothing else to do.")]
    t = training.running(uid)
    buddy = t["buddy_id"] if t else None
    if retest.is_temp(uid):
        return [cards.title("You're in", "**Your job:** play the game, try what we fixed, and say if it works."),
                cards.text(("First open **Staff HQ**, our own server.\n" if db.kv_get(f"hq_invite:{uid}") else "")
                           + "Then press **Start**. You get up to 5 fixes, with what to try. Done? Press **Start** again for the next ones.\n"
                           "Stuck? Press **Ask for help** on the same card.")]
    lines = [mentor.job(team, rank)]
    if rank in ("senior", "head"):
        lines += [f"- {x}" for x in mentor.powers(rank)]
    if rank == "trainee":
        lines.append(f"Your buddy is <@{buddy}>. Ask them anything." if buddy else "You get a buddy soon. The bot tells you who.")
    return [cards.title("You're in", f"**{title}**\n" + "\n".join(x for x in lines if x)),
            cards.text(("First open **Staff HQ**, our own server.\n" if db.kv_get(f"hq_invite:{uid}") else "")
                       + "From now on you only need one button. Press **Start**, and the bot shows you one thing to do. "
                       "Done? Then it shows you the next.")]


def render(uid: int, art: bool = False) -> cards.CardView:
    """The card someone is on. `art` = their staff card is attached to this message (only the first card shows it)."""
    r = mentor.get(uid)
    if r is None:
        return cards.note("All done", "", go("desk", label="Start"))
    key, i, n = mentor.current(uid)
    parts = screen(uid, key, r)
    if art:
        parts.insert(0, discord.ui.MediaGallery(discord.MediaGalleryItem(f"attachment://{PICTURE}")))
    s = crew.get(uid)
    if key == "you":
        parts += [cards.row(FieldSelect(f, uid)) for f in fields(s.team if s else r["team"])]
    if i == n - 1:                                       # the last card: from here on it is My Desk
        btns = [go("desk", label="Start")]
        if r["flow"] == "hire":
            btns.append(discord.ui.Button(label="Open Staff HQ", url=db.kv_get(f"hq_invite:{uid}")
                                          or f"https://discord.com/channels/{gid()}"))
    elif key.startswith("ag"):
        btns = [StepButton("agree", uid, i)]
    else:
        btns = [StepButton("start" if i == 0 else "next", uid, i)]
    if 0 < i < n - 1:
        btns.append(StepButton("back", uid, i))
    parts.append(cards.row(*btns))
    return cards.CardView(cards.container(*parts))


class Mentor(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.remind.start()

    def cog_unload(self):
        self.remind.cancel()

    async def files(self, uid: int) -> list[discord.File]:
        """Their own staff card, on the first card. No picture never blocks a setup."""
        if mentor.current(uid)[0] not in ("welcome", "promo"):
            return []
        desk = self.bot.get_cog("Desk")
        try:
            png = await desk.id_png(uid) if desk else None
        except Exception as e:  # noqa: BLE001
            log.warning("staff card %s: %s", uid, e)
            png = None
        return [discord.File(io.BytesIO(png), PICTURE)] if png else []

    async def send(self, uid: int) -> bool:
        """The card they are on, as a new DM. False = their DMs are closed (Start in #start-here opens it too)."""
        c = self.bot.get_cog("HQ")
        files = await self.files(uid)
        m = await c.dm(uid, view=render(uid, art=bool(files)), files=files) if c else None
        if not m:
            return False
        if getattr(m, "id", None):
            mentor.place(uid, m.channel.id, m.id)
        return True

    async def press(self, it: discord.Interaction, act: str, uid: int, step: int) -> None:
        if it.user.id != uid:
            return await it.response.send_message("This card belongs to someone else.", ephemeral=True)
        was_open, before = crew.agreed(uid), records.last_signed(uid)
        if act == "back":
            mentor.back(uid, step)
        else:
            err = mentor.advance(uid, step)
            if err:
                return await it.response.send_message(err, ephemeral=True)
        await cards.show(it, render(uid))
        after = records.last_signed(uid)
        if act == "agree" and after and (before is None or after["id"] != before["id"]):
            c = self.bot.get_cog("HQ")
            if c and not was_open:
                await c.sync_roles(uid, crew.get(uid))
                await c.sync_access()
            if c:
                await c.hq_log(f"Staff Agreement {after['version']} signed: <@{uid}>")

    async def resume(self, it: discord.Interaction) -> None:
        """My Desk: Finish your setup. Right here, in the same card."""
        uid = it.user.id
        if not mentor.open_flow(uid):
            if not mentor.needs_agreement(uid):
                return await self.bot.get_cog("Desk").open(it)
            s = crew.get(uid)
            mentor.begin(uid, "hire" if not crew.agreed(uid) else "agree", s.rank if s else None, s.team if s else None)
        if mentor.current(uid)[0] in ("welcome", "promo"):
            await cards.wait(it)
        files = await self.files(uid)
        await cards.show(it, render(uid, art=bool(files)), files)

    @tasks.loop(minutes=30)
    @guarded
    async def remind(self):
        await self.reminders()

    @remind.before_loop
    async def _wait(self):
        await self.bot.wait_until_ready()

    async def reminders(self, now: float | None = None) -> int:
        n = 0
        c = self.bot.get_cog("HQ")
        for r in mentor.due_reminders(now):
            s = crew.get(r["user_id"])
            mentor.mark_reminded(r["user_id"])
            if s and s.status == "active" and c:
                await c.dm(r["user_id"], view=cards.note("Your setup is waiting", "It picks up where you left it. 2 minutes.",
                                                         go("setup", label="Go on", main=True)))
                n += 1
        return n


async def setup(bot):
    if not gid():
        return
    bot.add_dynamic_items(FieldSelect, StepButton)
    await bot.add_cog(Mentor(bot), guilds=[discord.Object(gid())])
