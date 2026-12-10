"""The Mentor, the Discord side (rules: asbot/mentor.py). One DM per flow, edited in place; the buttons read the
state from the database, so they keep working after a restart. DMs closed = a private thread in #start-here."""
from __future__ import annotations

import asyncio
import io
import logging
from datetime import datetime, timezone

import discord
from discord.ext import commands, tasks

from .. import cards, crew, db, hqguide, mentor, opsart, opsdata, records, staffprofile as sp, teamset
from ..core import cfg, channel, guarded
from . import hq as hqmod

log = logging.getLogger(__name__)
NONE = discord.AllowedMentions.none()
FIELDS = ("devices", "langs", "tz", "days", "hours")


def gid() -> int | None:
    g = hqmod.conf().get("guild_id")
    return int(g) if g else None


def L(text: str) -> str:
    return hqguide.links(text, gid(), cmds=False)   # the setup is read in a DM


def _tz_label(mins: int) -> str:
    t = datetime.now(timezone.utc).timestamp() + mins * 60
    return f"{datetime.fromtimestamp(t, timezone.utc):%H:%M} · {crew.tz_text(mins)}"


class FieldSelect(discord.ui.DynamicItem[discord.ui.Select],
                  template=r"asbot:mnts:(?P<f>devices|langs|tz|days|hours):(?P<uid>\d+)"):
    PH = {"devices": "You play on (pick all)", "langs": "Languages you can help in", "tz": "The time your clock shows now",
          "days": "Your usual days", "hours": "Your usual hours (your own time)"}

    def __init__(self, f: str, uid: int):
        prof = sp.get(uid)
        s = crew.get(uid)
        if f == "tz":
            cur = s.tz_min if s and sp.tz_set(uid) else None
            opts = [discord.SelectOption(label=_tz_label(m), value=str(m), default=m == cur) for m in sp.TZ_CHOICES]
            lo, hi = 1, 1
        elif f == "days":
            opts = [discord.SelectOption(label=n, value=str(i), default=i in prof["days"]) for i, n in enumerate(sp.DAYS)]
            lo, hi = 1, 7
        elif f == "hours":
            opts = [discord.SelectOption(label=sp.block_label(i), value=str(i), default=i in prof["hours"])
                    for i in range(len(sp.BLOCKS))]
            lo, hi = 1, len(opts)
        else:
            allv = sp.LANGS if f == "langs" else sp.DEVICES
            opts = [discord.SelectOption(label=v, value=v, default=v in prof[f]) for v in allv]
            lo, hi = 1, len(allv)
        super().__init__(discord.ui.Select(custom_id=f"asbot:mnts:{f}:{uid}", placeholder=self.PH[f], options=opts,
                                           min_values=lo, max_values=hi))
        self.f, self.uid = f, uid

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["f"], int(match["uid"]))

    async def callback(self, it: discord.Interaction):
        if it.user.id != self.uid:
            return await it.response.send_message("This setup belongs to someone else.", ephemeral=True)
        vals = self.item.values
        if self.f == "tz":
            sp.set_tz(self.uid, int(vals[0]))
        elif self.f in ("days", "hours"):
            sp.set_field(self.uid, self.f, [int(v) for v in vals])
        else:
            sp.set_field(self.uid, self.f, vals)
        await it.response.edit_message(view=render(self.uid))


class StepButton(discord.ui.DynamicItem[discord.ui.Button],
                 template=r"asbot:mnt:(?P<act>start|next|back|agree):(?P<uid>\d+):(?P<step>\d+)"):
    LABEL = {"start": ("Start", discord.ButtonStyle.primary), "next": ("Next", discord.ButtonStyle.primary),
             "back": ("Back", discord.ButtonStyle.secondary), "agree": ("I agree", discord.ButtonStyle.success)}

    def __init__(self, act: str, uid: int, step: int):
        label, style = self.LABEL[act]
        super().__init__(discord.ui.Button(label=label, style=style, custom_id=f"asbot:mnt:{act}:{uid}:{step}"))
        self.act, self.uid, self.step = act, uid, step

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["act"], int(match["uid"]), int(match["step"]))

    async def callback(self, it: discord.Interaction):
        cog: Mentor | None = it.client.get_cog("Mentor")
        if cog:
            await cog.press(it, self.act, self.uid, self.step)


def _who(uid: int) -> tuple[str, str]:
    seats = crew.all_seats()
    s = seats.get(uid)
    boss = crew.manager(uid, seats, hqmod.director(), hqmod.founders())
    title = crew.title(s.team, s.rank, hqmod.teams()) if s else "staff"
    return title, (f"<@{boss}>" if boss else "Kian")


def screen(uid: int, key: str, r) -> list:
    """The parts of one screen (title + short text)."""
    s = crew.get(uid)
    rank, team = (s.rank, s.team) if s else (r["rank"], r["team"])
    title, boss = _who(uid)
    tname = hqmod.teams().get(team or "", "")
    if key == "welcome":
        w = teamset.get(team, "welcome") if team in teamset.TEAMS else ""
        parts = [cards.title(f"Welcome to the team, {title}",
                             f"Your staff number is **{crew.staff_no_text(s.staff_no) if s else '-'}**.\n"
                             f"You report to {boss}.")]
        if w:
            parts.append(cards.text(f"> {w}\n> - your Head of {tname}"))
        todo = ["A few quick picks about you: what you play on, your clock, when you're around."]
        if r["ag"]:
            todo.append("The Crew Agreement. Read each promise and press **I agree**.")
        todo.append("Your job, your week and your first step.")
        parts.append(cards.text("I'm the mentor bot. I set you up one step at a time. It takes about 5 minutes.\n\n"
                                "**What comes now**\n" + "\n".join(f"{i}. {x}" for i, x in enumerate(todo, 1))
                                + "\n\nPress **Start**."))
        return parts
    if key == "promo":
        up = db.kv_get(f"mentor_kind:{uid}") != "move"      # set by /seat set: a promotion, or a move to another team
        return [cards.title(f"Well done! You're now {title}" if up else f"Your new seat: {title}",
                            f"You report to {boss}."),
                cards.text(("A new rank brings new jobs." if up else "A new team brings new jobs.")
                           + " I show you what changes, one screen at a time. It takes about 2 minutes.\n\n"
                           "Press **Start**.")]
    if key == "agree_intro":
        return [cards.title("The Crew Agreement changed"),
                cards.text("Read each promise and press **I agree**. It takes a minute.")]
    if key == "play":
        return [cards.title("How you play"), cards.text("So your team knows who can test or help with what.")]
    if key == "clock":
        return [cards.title("Your clock"), cards.text("Pick the time your clock shows **right now**. "
                                                      "Then everyone sees your local time, not UTC.")]
    if key == "when":
        return [cards.title("When you're around"), cards.text("Your usual days and hours, in your own time. "
                                                              "It helps plan cover. It's not a promise.")]
    if key.startswith("ag"):
        secs = mentor.agreement_sections()
        i = int(key[2:])
        head, body = secs[i]
        return [cards.title(f"Crew Agreement · {i + 1} of {len(secs)}"), cards.section(head, L(body)),
                cards.small("Each promise is saved with the date. Your channels open after the last one.")]
    if key == "job":
        txt = cfg().get("hq_text") or {}
        kit = (txt.get("kits") or {}).get(rank, "")
        duty = ((txt.get("duties") or {}).get(team or "") or {}).get(rank, "")
        body = "\n".join(x for x in (kit, f"**Your work:** {duty}" if duty else "") if x)
        return [cards.title(f"Your job: {title}"), cards.text(body or "-"),
                cards.small(L("All of it, any time: {#handbook}"))]
    if key == "week":
        from .teamsettings import week_lines
        return [cards.title("Your week"), cards.text(week_lines(team) if team in teamset.TEAMS else "3 active days"),
                cards.small("The bot counts all of this by itself. Reach every goal and your week is green. Miss one "
                            "and it is amber: that is OK, nobody is in trouble. In a week with very little work the "
                            "bot asks for less. **My Desk** shows your goals.")]
    if key == "powers":
        lines = mentor.powers(rank, team)
        return [cards.title("What you do now" if rank not in mentor.LEADS else "Your powers"),
                cards.text(L("\n".join(f"- {x}" for x in lines)) or "-")]
    if key == "settings":
        return [cards.title("Team Settings: your team, your rules"),
                cards.text("Here you set the rules for your team. Kian set the lowest and highest numbers. "
                           "You choose inside them.\n"
                           "- **Weekly goals:** what each person must do every week.\n"
                           "- **Training:** how long it takes and what a Trainee must do.\n"
                           "- **Promotion:** how many green weeks a Junior needs to become Senior.\n"
                           "- **Hiring questions** and your own words in the handbook."),
                cards.small(L("New weekly goals start next Monday. They are posted in {#crew_notices}.\n"
                              "Every change is logged, and `/undo` works for 7 days.\n"
                              "Open it any time: `/team-settings`."))]
    if key == "first":
        tr_row = None
        try:
            from .. import training
            t = training.get(uid)
            tr_row = t["buddy_id"] if t else None
        except Exception:  # noqa: BLE001
            pass
        return [cards.title("Your first step"), cards.text(L(mentor.first_text(rank, team, tr_row)))]
    if r["flow"] == "agree":
        return [cards.title("All signed"), cards.text("Thanks. Your promises are saved with today's date.\n"
                                                       "Nothing else to do.")]
    new = r["flow"] == "hire"
    return [cards.title("You're all set"),
            cards.text(L("**Do these next**\n"
                         + ("1. Read the Handbook: {#handbook}. Start with your team's chapter.\n" if new else
                            "1. Read the chapter for your new seat in the Handbook: {#handbook}.\n")
                         + ("2. Open **My Desk** in {#duty_board}. Your week and your training are there.\n" if new else
                            "2. Open **My Desk** in {#duty_board}. Your new weekly goals are there.\n")
                         + "3. Stuck? Press **Raise it** on My Desk. Your boss gets it.\n\n"
                         + ("Welcome aboard." if new else "Good luck in the new seat."))),
            cards.small("You can change your profile any time on My Desk.")]


PASS_FILE = "boarding-pass.gif"     # the picture on the first screen (opsart.boarding_pass)


def pass_data(uid: int, name: str, boss_name) -> "opsart.Pass | None":
    """What the boarding pass shows, or None when the open screen is not a first screen."""
    key = mentor.current(uid)[0]
    if key not in ("welcome", "promo"):
        return None
    seats = crew.all_seats()
    s = seats.get(uid)
    boss = crew.manager(uid, seats, hqmod.director(), hqmod.founders())
    return opsart.Pass(name=name, title=_who(uid)[0],
                       team=opsdata.team_key(s.team) if s and s.status == "active" else None,
                       staff_no=crew.staff_no_text(s.staff_no) if s else "", boss=boss_name(boss) if boss else "Kian",
                       promoted=key == "promo")


def render(uid: int, art: bool = False) -> cards.CardView:
    """`art` = the boarding pass is attached to this message (only the first screen shows it)."""
    r = mentor.get(uid)
    if r is None:
        return cards.CardView(cards.container(cards.text("No setup here.")))
    if r["done"]:
        return cards.CardView(cards.container(*screen(uid, "done", r)))
    key, i, n = mentor.current(uid)
    parts = screen(uid, key, r)
    if art and key in ("welcome", "promo"):
        parts.insert(0, discord.ui.MediaGallery(discord.MediaGalleryItem(f"attachment://{PASS_FILE}")))
    rows = {"play": ("devices", "langs"), "clock": ("tz",), "when": ("days", "hours")}.get(key, ())
    parts += [cards.row(FieldSelect(f, uid)) for f in rows]
    if key == "settings":
        from .teamsettings import OpenSettings
        s = crew.get(uid)
        if s and s.team in teamset.TEAMS:
            parts.append(cards.row(OpenSettings(s.team)))
    btns = []
    if i > 1 and not key.startswith("ag"):
        prev = mentor.steps(r["flow"], r["rank"], bool(r["ag"]))[i - 1]
        if not prev.startswith("ag"):
            btns.append(StepButton("back", uid, i))
    if i == 0:
        btns.append(StepButton("start", uid, i))
    elif key.startswith("ag"):
        btns.append(StepButton("agree", uid, i))
    else:
        btns.append(StepButton("next", uid, i))
    parts.append(cards.row(*btns))
    if 0 < i < n - 1:
        parts.append(cards.small(f"Step {i} of {n - 2}"))
    return cards.CardView(cards.container(*parts))


class Mentor(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.remind.start()

    def cog_unload(self):
        self.remind.cancel()

    def hq(self) -> discord.Guild | None:
        g = gid()
        return self.bot.get_guild(g) if g else None

    async def start(self, uid: int, flow: str, rank: str | None, team: str | None) -> None:
        mentor.begin(uid, flow, rank, team)
        await self.send(uid)

    async def send(self, uid: int, nudge: str | None = None) -> str:
        """Post the current screen as a new message: DM first, else a private thread in #start-here."""
        art = None
        try:
            user = self.bot.get_user(uid) or await self.bot.fetch_user(uid)
            art = await self.pass_art(uid, user)
            if nudge:
                await user.send(nudge)
            m = await user.send(view=render(uid, art=bool(art)), **self.pass_kw(art))
            mentor.place(uid, m.channel.id, m.id)
            return "dm"
        except (discord.Forbidden, discord.HTTPException) as e:
            log.info("mentor dm %s: %s", uid, e)
        g = self.hq()
        ch = channel(g, "start_here") if g else None
        member = g.get_member(uid) if g else None
        if not (ch and member and isinstance(ch, discord.TextChannel)):
            return "none"
        try:
            th = await ch.create_thread(name=f"setup · {member.display_name}"[:90],
                                        type=discord.ChannelType.private_thread, invitable=False)
            await th.add_user(member)
            await th.send(f"{member.mention} your DMs are closed, so your setup is here. Only you (and the bot) "
                          "use this thread.")
            m = await th.send(view=render(uid, art=bool(art)), **self.pass_kw(art))
            mentor.place(uid, th.id, m.id, thread=True)
            return "thread"
        except discord.HTTPException as e:
            log.warning("mentor thread %s: %s", uid, e)
            return "none"

    async def pass_art(self, uid: int, user) -> bytes | None:
        """The boarding pass for a first screen, drawn off the event loop. None = no picture (never blocks a setup)."""
        try:
            def boss_name(b: int) -> str:
                u = self.bot.get_user(b)
                return getattr(u, "display_name", None) or "your boss"
            data = pass_data(uid, getattr(user, "display_name", None) or getattr(user, "name", "") or "You", boss_name)
            return await asyncio.to_thread(opsart.boarding_pass, data) if data else None
        except Exception as e:  # noqa: BLE001
            log.warning("boarding pass %s: %s", uid, e)
            return None

    @staticmethod
    def pass_kw(art: bytes | None) -> dict:
        return {"file": discord.File(io.BytesIO(art), PASS_FILE)} if art else {}

    async def press(self, it: discord.Interaction, act: str, uid: int, step: int) -> None:
        if it.user.id != uid:
            return await it.response.send_message("This setup belongs to someone else.", ephemeral=True)
        was_open = crew.agreed(uid)
        before = records.last_signed(uid)
        if act == "back":
            mentor.back(uid, step)
        else:
            err = mentor.advance(uid, step)
            if err:
                return await it.response.send_message(err, ephemeral=True)
        await it.response.edit_message(view=render(uid))
        after = records.last_signed(uid)
        if act == "agree" and after and (before is None or after["id"] != before["id"]):
            await self.after_sign(uid, after, opened=not was_open)
        r = mentor.get(uid)
        if r and r["done"] and act != "back":
            await self.finished(uid, r)

    async def after_sign(self, uid: int, last, opened: bool) -> None:
        c = self.bot.get_cog("HQ")
        if c:
            if opened:
                await c.sync_roles(uid, crew.get(uid))
                await c.sync_access()
            await c.hq_log(f"Crew Agreement v{last['version']} signed: <@{uid}>")

    async def finished(self, uid: int, r) -> None:
        if db.kv_get(f"mentor_done:{uid}:{r['started']}"):
            return
        db.kv_set(f"mentor_done:{uid}:{r['started']}", 1)
        c = self.bot.get_cog("HQ")
        if c:
            await c.hq_log(f"Setup done ({r['flow']}): <@{uid}>")
        from .. import training
        t = training.get(uid)
        if t and t["state"] == "on" and r["flow"] == "hire":     # the training card waited for the setup
            from .growth import train_card, train_view
            try:
                user = self.bot.get_user(uid) or await self.bot.fetch_user(uid)
                await user.send(embed=train_card(t, True), view=train_view(t, True))
            except (discord.HTTPException, AttributeError) as e:
                log.info("mentor training card %s: %s", uid, e)
        if r["thread"] and r["ch_id"]:
            th = self.bot.get_channel(r["ch_id"])
            if isinstance(th, discord.Thread):
                try:
                    await th.edit(archived=True, locked=True)
                except discord.HTTPException:
                    pass

    async def resume(self, it: discord.Interaction) -> None:
        """My Desk → Finish setup."""
        if not mentor.open_flow(it.user.id):
            return await it.response.send_message("Your setup is finished.", ephemeral=True)
        await it.response.defer(ephemeral=True)
        where = await self.send(it.user.id)
        await it.followup.send({"dm": "Sent to your DMs.", "thread": "Your DMs are closed: it's in a private thread "
                                "under #start-here.", "none": "I couldn't reach you. Turn on DMs from this server."}
                               [where], ephemeral=True)

    @tasks.loop(minutes=30)
    @guarded
    async def remind(self):
        await self.reminders()

    @remind.before_loop
    async def _wait(self):
        await self.bot.wait_until_ready()

    async def reminders(self, now: float | None = None) -> int:
        n = 0
        for r in mentor.due_reminders(now):
            s = crew.get(r["user_id"])
            mentor.mark_reminded(r["user_id"])
            if not (s and s.status == "active"):
                continue
            key, i, total = mentor.current(r["user_id"])
            await self.send(r["user_id"], nudge=f"Your setup is waiting: step {max(i, 1)} of {max(total - 2, 1)}. "
                                                "It picks up right where you left it.")
            n += 1
        return n


async def setup(bot):
    if not gid():
        return
    bot.add_dynamic_items(FieldSelect, StepButton)
    await bot.add_cog(Mentor(bot), guilds=[discord.Object(gid())])
