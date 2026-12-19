"""Events: Media & Communications plans one (My Desk, More, **Plan an event**), a Senior signs it, the bot does the rest: a
real Discord event with a cover, a post in #announcements, a reminder in #general an hour before, the start, the end and
a post for pictures in #media. Kian, Dalz and the Heads don't need a second name.
Times are typed in UTC ("2026-11-20 18:00", "tomorrow 18:00", "in 2h"); the card shows them in everyone's own time
before anything is made. Settings: config/bot.yaml `events:`.
"""
from __future__ import annotations

import datetime as dt
import re

import discord
from discord.ext import commands, tasks

from .. import cards, crew, db, names, qasessions, signoff, staffprofile
from ..cards import BANNERS
from ..core import cfg, channel, guarded, log, log_staff, role
from . import hq as hqmod

db.conn().executescript("""
CREATE TABLE IF NOT EXISTS events (id INTEGER PRIMARY KEY AUTOINCREMENT, event_id INTEGER, host_id INTEGER NOT NULL,
    title TEXT NOT NULL, start REAL NOT NULL, end REAL NOT NULL, state TEXT NOT NULL DEFAULT 'planned',
    reminded INTEGER NOT NULL DEFAULT 0, created REAL NOT NULL);
""")
SOON_MIN = 10           # an event starts at least this many minutes from now
IN = re.compile(r"^in\s+(?:(\d+)\s*h(?:ours?)?)?\s*(?:(\d+)\s*m(?:in(?:utes?)?)?)?$")
CLOCK = re.compile(r"^(?:(today|tomorrow)\s+)?(\d{1,2})[:.h](\d{2})$")
FULL = re.compile(r"^(\d{4})-(\d{1,2})-(\d{1,2})[ t]+(\d{1,2})[:.](\d{2})$")


def settings() -> dict:
    return cfg().get("events", {})


def parse_when(text: str, now: dt.datetime) -> dt.datetime | None:
    """UTC. 'in 2h', 'in 90m', 'in 1h 30m', '18:00' (next one), 'today 18:00', 'tomorrow 18:00',
    '2026-11-20 18:00'. None if it can't be read."""
    t = text.strip().lower().replace("utc", "").strip()
    if m := IN.match(t):
        if not (m.group(1) or m.group(2)):
            return None
        return now + dt.timedelta(hours=int(m.group(1) or 0), minutes=int(m.group(2) or 0))
    if m := CLOCK.match(t):
        h, mi = int(m.group(2)), int(m.group(3))
        if h > 23 or mi > 59:
            return None
        at = now.replace(hour=h, minute=mi, second=0, microsecond=0)
        if m.group(1) == "tomorrow":
            at += dt.timedelta(days=1)
        elif m.group(1) is None and at <= now:
            at += dt.timedelta(days=1)
        return at
    if m := FULL.match(t):
        try:
            return dt.datetime(*(int(x) for x in m.groups()), tzinfo=dt.timezone.utc)
        except ValueError:
            return None
    return None


def start_of(text: str, tz_min: int, now: dt.datetime) -> dt.datetime | None:
    """What somebody typed, in their own time: "sat 18:00", "tomorrow 6pm", "in 2h"."""
    at = qasessions.parse_when(text, tz_min, now.timestamp()) if "utc" not in text.lower() else None
    if at is not None:
        return dt.datetime.fromtimestamp(at, dt.timezone.utc)
    tz = dt.timedelta(minutes=0 if "utc" in text.lower() else tz_min)
    when = parse_when(text, now + tz)
    return when - tz if when else None


def may_alone(uid: int) -> bool:
    """Kian, Dalz and the Heads plan an event alone. All others get a Senior's name first."""
    s = crew.get(uid)
    return hqmod.is_boss(uid) or bool(s and s.status == "active" and s.rank in ("head", "ops"))


def can_host(user: discord.abc.User) -> bool:
    """Media & Communications plans the events. Kian, Dalz and the Heads can too."""
    s = crew.get(user.id)
    return may_alone(user.id) or bool(s and s.status == "active" and s.team == "media")


def event_url(guild_id: int, event_id: int) -> str:
    return f"https://discord.com/events/{guild_id}/{event_id}"


def lines_of(plan: dict) -> str:
    at = int(plan["start"])
    return f"<t:{at}:F>\n<t:{at}:R>\n{plan['mins']} minutes" + (f"\n\n{plan['about']}" if plan["about"] else "")


class PlanModal(discord.ui.Modal, title="Plan an event"):
    def __init__(self, uid: int):
        super().__init__(timeout=1800)
        s = crew.get(uid)
        self.zone = s.tz_min if s and staffprofile.tz_set(uid) else None         # known from their profile: not asked again
        self.name = discord.ui.TextInput(max_length=100, placeholder="Rush hour at the airport")
        self.when = discord.ui.TextInput(max_length=40, placeholder="sat 18:00")
        self.tz = discord.ui.TextInput(max_length=10, placeholder="+2")
        self.length = discord.ui.TextInput(max_length=3, default="60")
        self.about = discord.ui.TextInput(style=discord.TextStyle.paragraph, max_length=800, required=False,
                                          placeholder="Join the group flight from the main airport. Bring your best livery!")
        self.add_item(discord.ui.Label(text="Name", component=self.name))
        self.add_item(discord.ui.Label(text="When does it start? In your own time.", component=self.when,
                                       description="Like: sat 18:00, tomorrow 6pm, or in 2h"))
        if self.zone is None:
            self.add_item(discord.ui.Label(text="Your time zone", component=self.tz, description="Like: +2, or UTC-5"))
        self.add_item(discord.ui.Label(text="How many minutes?", component=self.length))
        self.add_item(discord.ui.Label(text="What happens?", component=self.about, description="You can leave this empty."))

    async def on_submit(self, interaction: discord.Interaction):
        now = discord.utils.utcnow()
        zone = self.zone if self.zone is not None else crew.parse_tz(str(self.tz))
        start = start_of(str(self.when), zone or 0, now)
        try:
            mins = int(str(self.length).strip())
        except ValueError:
            mins = 0
        wrong = None
        if zone is None:
            wrong = ("The bot can't read that time zone", "Try **+2** or **UTC-5**.")
        elif start is None:
            wrong = ("The bot can't read that time", "Try **sat 18:00**, **tomorrow 6pm** or **in 2h**.")
        elif start < now + dt.timedelta(minutes=SOON_MIN):
            wrong = ("That is too soon", f"Pick a start at least {SOON_MIN} minutes from now.")
        elif not 10 <= mins <= 600:
            wrong = ("How long?", "Between 10 and 600 minutes.")
        if wrong:
            return await cards.show(interaction, cards.note(*wrong, again()))
        plan = dict(name=str(self.name).strip(), start=start.timestamp(), mins=mins, about=str(self.about).strip())
        alone = may_alone(interaction.user.id)
        await cards.show(interaction, cards.CardView(cards.container(
            cards.title(plan["name"], lines_of(plan)),
            cards.small("This is the time where you are. Wrong? Plan it again."
                        + ("" if alone else "\nA Senior signs it first, then the bot makes the event.")),
            cards.row(MakeButton(plan, alone), again())), timeout=900))


def again() -> discord.ui.Item:
    from .desk import GoButton
    return GoButton("event", label="Plan it again")


def back() -> discord.ui.Item:
    from .desk import GoButton
    return GoButton("desk", label="Back to my desk")


class MakeButton(discord.ui.Button):
    def __init__(self, plan: dict, alone: bool):
        super().__init__(label="Make the event" if alone else "Hand it in", style=discord.ButtonStyle.primary)
        self.plan, self.alone, self.done = plan, alone, False

    async def callback(self, interaction: discord.Interaction):
        if self.done:                       # a second click does nothing
            return await interaction.response.defer()
        self.done = True
        u, p = interaction.user, self.plan
        if not self.alone:
            signoff.add("event", f"event:{u.id}:{int(db.now())}", u.id, p["name"], lines_of(p), team="media", extra=p)
            return await cards.show(interaction, cards.note("Handed in", "The bot makes the event when it's signed. You get a message.", back()))
        await cards.wait(interaction)
        url, why = await interaction.client.get_cog("Events").make(p, u.id)
        await cards.show(interaction, cards.note("It's planned" if url else "It didn't work", MADE if url else why,
                                                 *([discord.ui.Button(label="See the event", url=url)] if url else []), back()))


MADE = "The bot reminds everyone an hour before, starts it, ends it and asks for pictures after."


class Events(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.run.start()

    def cog_unload(self):
        self.run.cancel()

    @property
    def guild(self) -> discord.Guild | None:
        return self.bot.get_guild(self.bot.guild_id)

    async def go_event(self, it: discord.Interaction, arg: str = "-") -> None:
        """My Desk, More, Plan an event."""
        if not can_host(it.user):
            return await cards.show(it, cards.note("Not for you", "Media & Communications plans the events."))
        await it.response.send_modal(PlanModal(it.user.id))

    async def make(self, p: dict, host_id: int) -> tuple[str | None, str]:
        """Make the Discord event and the post in the main server. Returns (its link or None, why not)."""
        g, s = self.guild, settings()
        if g is None:
            return None, "The bot can't see the main server."
        start = dt.datetime.fromtimestamp(p["start"], dt.timezone.utc)
        if start < discord.utils.utcnow() + dt.timedelta(minutes=1):
            return None, "The start is over already. Plan it again with a new time."
        end = start + dt.timedelta(minutes=p["mins"])
        host = names.plain(host_id)
        link = cfg()["game"].get("link", "")
        cover = BANNERS / f"{s.get('banner', 'welcome')}.png"
        try:
            ev = await g.create_scheduled_event(
                name=p["name"], start_time=start, end_time=end, entity_type=discord.EntityType.external,
                privacy_level=discord.PrivacyLevel.guild_only, location=s.get("location", "Airport Simulator")[:100],
                description=((p["about"] + "\n\n") if p["about"] else "") + f"Hosted by {host}. {link}"[:1000],
                image=cover.read_bytes() if cover.exists() else discord.utils.MISSING,
                reason=f"Planned by {host}")
        except discord.HTTPException as e:
            log.warning("event create: %s", e)
            return None, "The bot needs the permission **Manage Events**." if e.status == 403 else f"Discord said no: {e.text or e.status}"
        db.run("INSERT INTO events(event_id, host_id, title, start, end, created) VALUES(?, ?, ?, ?, ?, ?)",
               ev.id, host_id, p["name"], start.timestamp(), end.timestamp(), db.now())
        url = event_url(g.id, ev.id)
        out = channel(g, s.get("announce_channel", "announcements"))
        ping = role(g, s["announce_ping"]) if s.get("announce_ping") else None
        if out:
            try:
                await out.send(ping.mention if ping else None, view=cards.CardView(cards.container(
                    cards.title(p["name"], f"<t:{int(p['start'])}:F>\n<t:{int(p['start'])}:R>\nHosted by <@{host_id}>"),
                    cards.text(p["about"] or "Join us in the game!"),
                    cards.small("Press Interested on the event and Discord reminds you when it starts."),
                    cards.row(discord.ui.Button(label="See the event", url=url)))),
                    allowed_mentions=discord.AllowedMentions(roles=bool(ping), users=False))
            except discord.HTTPException as e:
                log.warning("event announce: %s", e)
        await log_staff(g, f"Event planned by <@{host_id}>: **{p['name']}** <t:{int(p['start'])}:f>", kind="Server",
                        event="event_planned")
        return url, ""

    async def signed_event(self, row, by: int) -> str | None:
        url, why = await self.make(signoff.data(row), row["maker"])
        hq = self.bot.get_cog("HQ")
        if hq is not None:
            await hq.dm(row["maker"], view=cards.note(
                "Your event is planned" if url else "Your event isn't planned",
                f"**{row['title']}**\n" + (f"{names.who(by)} said yes.\n{MADE}\nBe there 10 minutes early." if url else why),
                *([discord.ui.Button(label="See the event", url=url)] if url else [])))
        return "The event is made." if url else f"Signed, but the bot couldn't make it. {why}"

    async def _event(self, g: discord.Guild, eid: int) -> discord.ScheduledEvent | None:
        try:
            return await g.fetch_scheduled_event(eid, with_counts=True)
        except discord.NotFound:
            return None
        except discord.HTTPException as e:
            log.warning("event %s: %s", eid, e)
            return None

    @tasks.loop(minutes=2)
    @guarded
    async def run(self):
        g = self.guild
        if g is None:
            return
        s, now = settings(), db.now()
        for row in db.q("SELECT * FROM events WHERE state IN ('planned', 'live')"):
            ev = await self._event(g, row["event_id"])
            if ev is None or ev.status == discord.EventStatus.cancelled:     # deleted or cancelled in Discord
                db.run("UPDATE events SET state='cancelled' WHERE id=?", row["id"])
                continue
            if ev.status == discord.EventStatus.completed:                    # someone ended it by hand
                db.run("UPDATE events SET state='done' WHERE id=?", row["id"])
                await self.recap(g, row, ev.user_count or 0)
                continue
            if row["state"] == "planned":
                if not row["reminded"] and row["start"] - now <= int(s.get("remind_before_min", 60)) * 60:
                    db.run("UPDATE events SET reminded=1 WHERE id=?", row["id"])
                    chat = channel(g, "chat")
                    if chat:
                        try:
                            await chat.send(view=cards.CardView(cards.container(
                                cards.text(f"**Starting <t:{int(row['start'])}:R>: {row['title']}**, hosted by "
                                           f"<@{row['host_id']}>."),
                                cards.row(discord.ui.Button(label="I'm interested", url=event_url(g.id, ev.id))))),
                                allowed_mentions=discord.AllowedMentions.none())
                        except discord.HTTPException as e:
                            log.warning("event reminder: %s", e)
                if now >= row["start"]:
                    try:
                        if ev.status == discord.EventStatus.scheduled:
                            await ev.start(reason="Start time")
                    except discord.HTTPException as e:
                        log.warning("event start %s: %s", ev.id, e)
                    db.run("UPDATE events SET state='live' WHERE id=?", row["id"])
            elif now >= row["end"]:
                try:
                    if ev.status == discord.EventStatus.active:
                        await ev.end(reason="End time")
                except discord.HTTPException as e:
                    log.warning("event end %s: %s", ev.id, e)
                db.run("UPDATE events SET state='done' WHERE id=?", row["id"])
                await self.recap(g, row, ev.user_count or 0)

    @run.before_loop
    async def _ready(self):
        await self.bot.wait_until_ready()

    async def recap(self, g: discord.Guild, row, interested: int):
        out = channel(g, settings().get("recap_channel", "media"))
        if out:
            try:
                await out.send(view=cards.CardView(cards.container(
                    cards.text(f"**How was {row['title']}?** Share your screenshots and clips from the event here."),
                    cards.small(f"Thanks to <@{row['host_id']}> for hosting."))),
                    allowed_mentions=discord.AllowedMentions.none())
            except discord.HTTPException as e:
                log.warning("event recap: %s", e)
        hq = self.bot.get_cog("HQ")
        crew.work(row["host_id"], "event", f"event:{row['id']}")
        if hq is not None:
            await hq.dm(row["host_id"], view=cards.note(
                "Thanks for hosting", f"**{row['title']}** is over.\n{interested} {'person was' if interested == 1 else 'people were'} interested."))


async def setup(bot):
    await bot.add_cog(Events(bot))
