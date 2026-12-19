"""Launch day: /launch in Staff HQ, for Kian and Dalz. Rules: asbot/launch.py.

/launch load     reads the private file with the try-outs, the quizzes and the test cases (they are not in this public code)
/launch preview  one card: who runs what, what will happen, what still misses (changes nothing)
/launch go       the same card with a Launch button, then a second "Yes, launch now". Every step is saved when done,
                 so pressing it again after a hiccup only finishes what's left."""
from __future__ import annotations

import asyncio

import discord
from discord import app_commands
from discord.ext import commands

from .. import cards, crew, db, launch as ln
from ..core import channel, log, main_guild_id, role
from ..layout import sync
from . import hq as hqmod

NONE = discord.AllowedMentions.none()
MAX_FILE = 200_000


def people(uids: list[int], most: int = 12) -> str:
    out = ", ".join(f"<@{u}>" for u in uids[:most])
    return out + (f" and {len(uids) - most} more" if len(uids) > most else "")


class Launch(commands.Cog):
    """/launch lives in Staff HQ only."""
    group = app_commands.Group(name="launch", description="Launch day: the new staff system goes live in one go",
                               default_permissions=discord.Permissions(administrator=True))

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.lock = asyncio.Lock()

    def main(self) -> discord.Guild | None:
        return self.bot.get_guild(main_guild_id())

    def bosses(self) -> set[int]:
        return set(hqmod.director()) | set(hqmod.founders()) | set(hqmod.devs())

    def role_ids(self, g: discord.Guild) -> set[int]:
        return {r.id for r in (role(g, k) for k in ln.settings()["old_roles"]) if r}

    def state(self) -> tuple[list, list, list]:
        """(what still misses, old staff, channels to archive) right now."""
        from .. import hiring as hr
        g, seats = self.main(), crew.all_seats()
        gaps = ln.missing(hqmod.teams(), {r["team"] for r in hr.open_rounds()})
        old = ln.old_staff(list(g.members), self.role_ids(g), seats, self.bosses()) if g else []
        arch = discord.utils.get(g.categories, name="ARCHIVE") if g else None
        chans = [c for c in (channel(g, k) for k in ln.ARCHIVE_KEYS) if c] if g else []
        chans += [c for c in (discord.utils.get(g.text_channels, name=n) for n in ln.ARCHIVE_NAMES) if c] if g else []
        return gaps, old, [c for c in chans if arch is None or c.category_id != arch.id]

    def card(self, buttons: bool = False) -> cards.CardView:
        gaps, old, chans = self.state()
        s, teams, seats = ln.settings(), hqmod.teams(), crew.all_seats()
        if ln.finished():
            return cards.note("Launched", f"Done <t:{int(db.kv_get('hq:launched') or 0)}:R>. Nothing is left to do.")
        test = [] if ln.done("seats") else ln.test_seats(seats)
        more = {"seats": people(test) if test else "", "old_staff": people([m.id for m, _ in old]) if old else "",
                "archive": " ".join(f"#{c.name}" for c in chans),
                "rounds": "\n".join(f"{teams.get(t, t)}: {n} people, {s['days']} days" for t, n in s["seats"].items())}
        steps = []
        for i, k in enumerate(ln.STEPS, 1):
            extra = "" if ln.done(k) else more.get(k, "")
            steps.append(f"**{i}. {ln.STEP_NAMES[k]}**" + (" (done)" if ln.done(k) else "")
                         + "".join(f"\n-# {x}" for x in extra.splitlines()))
        msg = ln.message("#now-hiring", None) or "(not written yet)"
        parts = [cards.title("Launch day", "Read it once. Nothing happens before you press twice."),
                 cards.section("Who runs it", ln.who_runs(teams, seats)), cards.divider(),
                 cards.section("What happens", "\n".join(steps)[:1900]), cards.divider(),
                 cards.section("The message", "\n".join("> " + x for x in msg[:1200].splitlines()))]
        if gaps:
            parts += [cards.divider(), cards.section("Not yet", "\n".join(f"- {x}" for x in gaps))]
        elif buttons:
            parts.append(cards.row(FirstButton(self)))
        else:
            parts.append(cards.small("Ready. `/launch go` gives you the button."))
        return cards.CardView(cards.container(*parts), timeout=600)

    async def only_bosses(self, it: discord.Interaction) -> bool:
        if hqmod.is_boss(it.user.id):
            return True
        await cards.show(it, cards.note("Only for Kian and Dalz"))
        return False

    @group.command(name="preview", description="What Launch will do (changes nothing)")
    async def preview(self, interaction: discord.Interaction):
        if await self.only_bosses(interaction):
            await interaction.response.send_message(view=self.card(), ephemeral=True, allowed_mentions=NONE)

    @group.command(name="go", description="Launch the new staff system (asks twice)")
    async def go(self, interaction: discord.Interaction):
        if await self.only_bosses(interaction):
            await interaction.response.send_message(view=self.card(buttons=True), ephemeral=True, allowed_mentions=NONE)

    @group.command(name="load", description="Put the try-outs, quizzes and test cases in, from the private file")
    @app_commands.describe(file="tryout_and_quiz.yaml")
    async def load(self, interaction: discord.Interaction, file: discord.Attachment):
        from .teamsettings import load_file
        if not await self.only_bosses(interaction):
            return
        if file.size > MAX_FILE or not file.filename.endswith((".yaml", ".yml")):
            return await cards.show(interaction, cards.note("That isn't the file", "It ends in .yaml and is small."))
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            lines = load_file((await file.read()).decode("utf-8"), interaction.user.id)
        except Exception as e:  # noqa: BLE001  (a typo in the file must say so, not fail silently)
            log.warning("launch load: %s", e)
            return await cards.show(interaction, cards.note("The bot can't read that file", f"{type(e).__name__}: {str(e)[:300]}"))
        await cards.show(interaction, cards.note("It's in", "\n".join(f"- {x}" for x in lines)[:3500] or "Nothing was in the file.",
                                                 small_line="Only the bot's own database has it. Nobody else can see it."))

    # ---- the run ----
    async def run(self, actor: discord.abc.User) -> list[str]:
        async with self.lock:
            g, now, out = self.main(), db.now(), []
            if g is None:
                return ["The bot can't see the main server."]
            for step in ln.STEPS:
                if ln.done(step):
                    out.append(f"{ln.STEP_NAMES[step]}: done before")
                    continue
                try:
                    note = await getattr(self, f"step_{step}")(g, actor)
                except Exception as e:  # noqa: BLE001  stop here; pressing again resumes at this step
                    log.exception("launch step %s", step)
                    out.append(f"**It stopped here:** {ln.STEP_NAMES[step]}. {e}\nPress Launch again to finish the rest.")
                    return out
                ln.mark(step, db.now())
                out.append(ln.STEP_NAMES[step] + (f": {note}" if note else ""))
            db.kv_set("hq:launched", db.kv_get("hq:launched") or now)
            await self.hq_note("Launched", f"By <@{actor.id}>\n" + "\n".join(f"- {x}" for x in out))
            return out

    async def hq_note(self, head: str, text: str) -> None:
        hq = self.bot.get_guild(int(hqmod.conf().get("guild_id") or 0))
        ch = channel(hq, "ops_log") if hq else None
        if ch:
            try:
                await ch.send(view=cards.note(head, text[:3800]), allowed_mentions=NONE)
            except discord.HTTPException as e:
                log.warning("launch note: %s", e)

    async def step_seats(self, g: discord.Guild, actor) -> str:
        hq = self.bot.get_cog("HQ")
        if hq is None:
            raise RuntimeError("the seats aren't loaded")
        seats = crew.all_seats()
        out = ln.test_seats(seats)
        # written down first: who had what
        had = db.kv_get("hq:launch:seat_list") or []
        db.kv_set("hq:launch:seat_list", had + [[u, seats[u].team, seats[u].rank, seats[u].status] for u in out])
        for u in out:
            await hq.remove_seat(actor.id, u, "Launch: everyone applies", auto=True, why="mistake")
        return f"{len(out)} {'person' if len(out) == 1 else 'people'}"

    async def step_old_staff(self, g: discord.Guild, actor) -> str:
        former, thanks = role(g, "alumni"), ln.settings()["thanks"].strip()
        _, old, _ = self.state()
        had = db.kv_get("hq:launch:old_staff_list") or []
        db.kv_set("hq:launch:old_staff_list", had + [[m.id, [r.id for r in rs]] for m, rs in old])   # kept for the record
        stuck, thank = [], [u for u, *_ in db.kv_get("hq:launch:seat_list") or []]
        for m, rs in old:
            try:
                await m.remove_roles(*rs, reason=f"Launch: new staff system (by {actor})")
                if former:
                    await m.add_roles(former, reason="Launch: thank you for your time on staff")
            except discord.HTTPException:
                stuck.append(m.display_name)     # a role above the bot's own: Kian takes it off by hand
                continue
            if m.id not in thank:
                thank.append(m.id)
            await asyncio.sleep(1)               # gentle on Discord's limits
        dms, sent = 0, set(db.kv_get("hq:launch:thanked") or [])
        for uid in thank:
            if uid in sent or uid in self.bosses():
                continue
            try:
                u = self.bot.get_user(uid) or await self.bot.fetch_user(uid)
                await u.send(view=cards.note("Thank you", thanks))
                dms += 1
            except discord.HTTPException:
                pass
            sent.add(uid)
            db.kv_set("hq:launch:thanked", sorted(sent))    # after a hiccup nobody gets it twice
            await asyncio.sleep(1)
        n = len(old) - len(stuck)
        return (f"{n} {'person' if n == 1 else 'people'}, {dms} thank-you message{'' if dms == 1 else 's'}"
                + (f". Take the role of {', '.join(stuck)} off by hand: it is above the bot's own" if stuck else ""))

    async def step_switches(self, g: discord.Guild, actor) -> str:
        db.kv_set("hq:launched", db.now())
        return ""

    async def step_archive(self, g: discord.Guild, actor) -> str:
        _, _, chans = self.state()
        arch = discord.utils.get(g.categories, name="ARCHIVE")
        if arch is None and chans:
            ow = {g.default_role: discord.PermissionOverwrite(view_channel=False)}
            for k in ("director", "founder"):
                r = role(g, k)
                if r:
                    ow[r] = discord.PermissionOverwrite(view_channel=True, read_message_history=True,
                                                        send_messages=False)
            arch = await g.create_category("ARCHIVE", overwrites=ow, reason="Launch: old staff channels")
        for c in chans:
            await c.edit(category=arch, sync_permissions=True, reason="Launch: moved to Staff HQ")
        cr, create = channel(g, "creators_room"), g.get_channel(sync.load_state(g.id).get("cat:hangar") or 0)
        if cr and create and cr.category_id != create.id:
            await cr.edit(category=create, sync_permissions=False, reason="Launch: Partner Creators room joins CREATE")
        return f"{len(chans)} channel{'' if len(chans) == 1 else 's'}"

    async def step_rounds(self, g: discord.Guild, actor) -> str:
        from .. import hiring as hr
        hiring, s, out = self.bot.get_cog("Hiring"), ln.settings(), []
        if hiring is None:
            raise RuntimeError("the hiring system isn't loaded")
        there = {r["team"] for r in hr.open_rounds()}
        for team, n in s["seats"].items():
            name = hqmod.teams().get(team, team)
            if team not in there:
                said = await hiring.open(actor, team, int(n), int(s["days"]), announce=False)
                if team not in {r["team"] for r in hr.open_rounds()}:
                    raise RuntimeError(f"{name}: {said}")
            out.append(name)
        return ", ".join(out)

    async def step_message(self, g: discord.Guild, actor) -> str:
        ann, ping = channel(g, "announcements"), role(g, "ping_announcements")
        if ann is None:
            raise RuntimeError("the bot can't find #announcements")
        hiring = self.bot.get_cog("Hiring")
        nh = await hiring.ensure_channel() if hiring else None
        msg = await ann.send(ln.message(nh.mention if nh else None, ping.mention if ping else None),
                             allowed_mentions=discord.AllowedMentions(roles=[ping] if ping else []))
        if isinstance(ann, discord.TextChannel) and ann.is_news():
            try:
                await msg.publish()
            except discord.HTTPException:
                pass
        return msg.jump_url


class FirstButton(discord.ui.Button):
    def __init__(self, cog: Launch):
        super().__init__(label="Launch", style=discord.ButtonStyle.danger)
        self.cog = cog

    async def callback(self, interaction: discord.Interaction):
        v = cards.CardView(cards.container(
            cards.title("Are you sure?", "Old staff lose their roles, the forms open and the message goes out, now."),
            cards.row(SureButton(self.cog), CancelButton())), timeout=120)
        await interaction.response.edit_message(view=v)


class SureButton(discord.ui.Button):
    def __init__(self, cog: Launch):
        super().__init__(label="Yes, launch now", style=discord.ButtonStyle.danger)
        self.cog = cog

    async def callback(self, interaction: discord.Interaction):
        if not hqmod.is_boss(interaction.user.id):
            return await cards.show(interaction, cards.note("Only for Kian and Dalz"))
        await interaction.response.edit_message(view=cards.note("Launching", "This takes a minute or two. You can keep this open."))
        out = await self.cog.run(interaction.user)
        await interaction.edit_original_response(view=cards.note(
            "It's live" if ln.finished() else "Almost", "\n".join(f"- {x}" for x in out)[:3800]))


class CancelButton(discord.ui.Button):
    def __init__(self):
        super().__init__(label="Not now", style=discord.ButtonStyle.secondary)

    async def callback(self, interaction: discord.Interaction):
        await interaction.response.edit_message(view=cards.note("Okay", "Nothing changed."))


async def setup(bot):
    gid = hqmod.conf().get("guild_id")
    if gid:
        await bot.add_cog(Launch(bot), guilds=[discord.Object(int(gid))])
