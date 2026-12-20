"""Launch day: one card for Kian and Dalz (/launch, or the button in their DM). Rules: asbot/launch.py.

The card says in a few lines who runs what and what will happen. Something still missing? A button for that is on it.
**Launch** asks once more, then does everything by itself. Every step is saved when it's done, so pressing it again after
a hiccup only finishes what's left.
The questions for new people come from a private file (they are not in this public code): **Add the questions**."""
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


def go(*a, **k):
    from .desk import GoButton
    return GoButton(*a, **k)


def people(uids: list[int], most: int = 12) -> str:
    out = ", ".join(f"<@{u}>" for u in uids[:most])
    return out + (f" and {len(uids) - most} more" if len(uids) > most else "")


class Press(discord.ui.Button):
    """One button on this private card."""

    def __init__(self, label: str, fn, style=discord.ButtonStyle.secondary):
        super().__init__(label=label, style=style)
        self.fn = fn

    async def callback(self, interaction: discord.Interaction):
        if not hqmod.is_boss(interaction.user.id):
            return await cards.show(interaction, cards.note("Only for Kian and Dalz"))
        await self.fn(interaction)


class QuestionsModal(discord.ui.Modal, title="Add the questions"):
    def __init__(self, cog: "Launch"):
        super().__init__(timeout=1800)
        self.cog = cog
        self.file = discord.ui.FileUpload(required=True, max_values=1)
        self.add_item(discord.ui.Label(text="The file", component=self.file,
                                       description="questions for launch day.yaml. Only the bot keeps it, nobody else can see it."))

    async def on_submit(self, interaction: discord.Interaction):
        await cards.wait(interaction)
        await self.cog.load(interaction, self.file.values[0])


class Launch(commands.Cog):
    """/launch lives in Staff HQ only."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.lock = asyncio.Lock()

    def main(self) -> discord.Guild | None:
        return self.bot.get_guild(main_guild_id())

    def bosses(self) -> set[int]:
        return set(hqmod.director()) | set(hqmod.founders()) | set(hqmod.devs())

    def role_ids(self, g: discord.Guild) -> set[int]:
        return {r.id for r in (role(g, k) for k in ln.settings()["old_roles"]) if r}

    def state(self) -> tuple[dict, list, list]:
        """(what still misses, old staff, channels to archive) right now."""
        from .. import hiring as hr
        g, seats = self.main(), crew.all_seats()
        gaps = ln.missing({r["team"] for r in hr.open_rounds()})
        old = ln.old_staff(list(g.members), self.role_ids(g), seats, self.bosses()) if g else []
        arch = discord.utils.get(g.categories, name="ARCHIVE") if g else None
        chans = [c for c in (channel(g, k) for k in ln.ARCHIVE_KEYS) if c] if g else []
        chans += [c for c in (discord.utils.get(g.text_channels, name=n) for n in ln.ARCHIVE_NAMES) if c] if g else []
        return gaps, old, [c for c in chans if arch is None or c.category_id != arch.id]

    def test_people(self, seats: dict) -> list[int]:
        """Whose test seat ends, for people to read. A boss tried a seat too? That one ends as well, but it is nobody's news."""
        return [] if ln.done("seats") else [u for u in ln.test_seats(seats) if u not in self.bosses()]

    def all_rights(self, old: list, test: list[int]) -> str:
        """Somebody got Director or Founder in Staff HQ by hand. The bot doesn't count them as Kian or Dalz, but they see everything."""
        hq = self.bot.get_guild(int(hqmod.conf().get("guild_id") or 0))
        big = [r for r in (role(hq, k) for k in ("director", "founder")) if r] if hq else []
        out, going = [], {m.id for m, _ in old} | set(test)
        for m in hq.members if big else []:
            has = next((r.name for r in big if r in m.roles), None)
            if has is None or m.bot or m.id in self.bosses():
                continue
            out.append(f"<@{m.id}> has the role **{has}** in Staff HQ, given by hand. They see everything there, private tickets too.")
            if m.id in going:
                out.append("At launch they lose their staff roles like everyone else. Want to keep them? Make them a Head first.")
        return "\n".join(out)

    # ---------------------------------------------------------------- the card
    def card(self, notice: str = "") -> cards.CardView:
        if ln.by_hand():
            return cards.note("One setting is left", "Discord doesn't let a bot change it. After this Player Support can warn people.\n"
                              "1. Main server: **Server Settings**, **Integrations**, "
                              f"**{self.bot.user.name if self.bot.user else 'Airport Simulator'}**.\n"
                              "2. Open **Warn**. It's there twice, so do this for both.\n"
                              "3. **Add roles or members**, then pick **Player Support**.",
                              go("byhand", label="Done", main=True))
        if ln.finished():
            return cards.note("Launched", f"Done <t:{int(db.kv_get('hq:launched') or 0)}:R>. Nothing is left to do.")
        gaps, old, _chans = self.state()
        seats = crew.all_seats()
        test = self.test_people(seats)
        first = self.all_rights([] if ln.done("old_staff") else old, test)
        what = ln.short_steps(test, 0 if ln.done("old_staff") else len([m for m, _ in old if m.id not in test]))
        parts = [cards.text(notice) if notice else None,
                 cards.title("Launch day", "One press opens the new staff team for everyone. It takes about 2 minutes."),
                 cards.section("Who runs it", ln.who_runs(seats, self.bosses())),
                 cards.section("Look at this first", first) if first else None,
                 cards.section("What happens", "\n".join(f"{i}. {x}" for i, x in enumerate(what, 1)))]
        btns = []
        if gaps:
            parts.append(cards.section("Still missing", "\n".join(f"- {x}" for x in gaps.values())))
            if "questions" in gaps:
                btns.append(Press("Add the questions", self.ask_file, discord.ButtonStyle.primary))
        else:
            btns.append(Press("Launch", self.ask_sure, discord.ButtonStyle.danger))
        btns += [Press("Read the message", self.show_message), Press("Every step", self.show_steps)]
        if any(not crew.heads_of(t, seats) for t in crew.NAMES):
            btns.append(go("newhead", "launch", label="Pick a Head"))
        return cards.CardView(cards.container(*parts, cards.row(*btns)), timeout=900)

    async def open(self, it: discord.Interaction, notice: str = "") -> None:
        if not hqmod.is_boss(it.user.id):
            return await cards.show(it, cards.note("Only for Kian and Dalz"))
        await cards.show(it, self.card(notice))

    async def go_launch(self, it: discord.Interaction, arg: str) -> None:
        await self.open(it)

    async def go_byhand(self, it: discord.Interaction, arg: str) -> None:
        if hqmod.is_boss(it.user.id) and ln.by_hand():
            db.kv_set(ln.BY_HAND, db.now())
        await self.bot.get_cog("Desk").open(it, "Good. Everything is set.")

    @app_commands.command(name="launch", description="Launch day: open the new staff team for everyone")
    @app_commands.default_permissions(administrator=True)
    async def launch_cmd(self, interaction: discord.Interaction):
        await self.open(interaction)

    async def show_message(self, it: discord.Interaction) -> None:
        msg = ln.message("#now-hiring", None) or "It isn't written yet."
        await cards.show(it, cards.CardView(cards.container(
            cards.title("This goes in #announcements"), cards.text("\n".join("> " + x for x in msg[:2500].splitlines())),
            cards.section("And this goes to the old staff", "\n".join("> " + x for x in ln.settings()["thanks"].strip()[:1000].splitlines())),
            cards.row(Press("Back", self.open))), timeout=900))

    async def show_steps(self, it: discord.Interaction) -> None:
        _gaps, old, chans = self.state()
        seats, s = crew.all_seats(), ln.settings()
        test = self.test_people(seats)
        more = {"seats": people(test) if test else "", "old_staff": people([m.id for m, _ in old]) if old else "",
                "archive": " ".join(f"#{c.name}" for c in chans),
                "rounds": "\n".join(f"{crew.NAMES.get(t, t)}: {n} people, {s['days']} days" for t, n in s["seats"].items())}
        steps = []
        for i, k in enumerate(ln.STEPS, 1):
            extra = "" if ln.done(k) else more.get(k, "")
            steps.append(f"**{i}. {ln.STEP_NAMES[k]}**" + (" (done)" if ln.done(k) else "")
                         + "".join(f"\n-# {x}" for x in extra.splitlines()))
        await cards.show(it, cards.CardView(cards.container(
            cards.title("Every step"), cards.text("\n".join(steps)[:3500]),
            cards.small("Who had which role or seat is written down first, so it can always be put back."),
            cards.row(Press("Back", self.open))), timeout=900))

    async def ask_file(self, it: discord.Interaction) -> None:
        await it.response.send_modal(QuestionsModal(self))

    async def load(self, it: discord.Interaction, file: discord.Attachment) -> None:
        """The try-outs, the quizzes and the test cases from the private file."""
        from .teamsettings import load_file
        if file.size > MAX_FILE or not file.filename.endswith((".yaml", ".yml")):
            return await self.open(it, "That isn't the file. It's called **questions for launch day.yaml**.")
        try:
            lines = load_file((await file.read()).decode("utf-8"), it.user.id)
        except Exception as e:  # noqa: BLE001  (a typo in the file must say so, not fail silently)
            log.warning("launch load: %s", e)
            return await self.open(it, f"The bot can't read that file. {type(e).__name__}: {str(e)[:300]}")
        bad = [x for x in lines if "not saved" in x]
        await self.open(it, "\n".join(bad)[:1500] if bad else "The questions are in." if lines else "That file is empty.")

    async def ask_sure(self, it: discord.Interaction) -> None:
        await cards.show(it, cards.CardView(cards.container(
            cards.title("Are you sure?", "Old staff lose their roles, the form opens and the message goes out, now."),
            cards.row(Press("Yes, launch now", self.launch, discord.ButtonStyle.danger), Press("Not now", self.open))), timeout=120))

    async def launch(self, it: discord.Interaction) -> None:
        await it.response.edit_message(view=cards.note("Launching", "This takes about 2 minutes. You can keep this open."))
        out = await self.run(it.user)
        await it.edit_original_response(view=cards.note(
            "It's live" if ln.finished() else "Almost", "\n".join(f"- {x}" for x in out)[:3800],
            go("launch", label="One setting is left" if ln.finished() else "Try again", main=True)))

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
                    out.append(f"**It stopped here:** {ln.STEP_NAMES[step]}. {e}\nPress it again. It only does what's left.")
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
        n = len([u for u in out if u not in self.bosses()])
        return f"{n} {'person' if n == 1 else 'people'}"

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
            m = g.get_member(uid)
            if m and former and former not in m.roles:           # they only had a test seat: the same thank-you
                try:
                    await m.add_roles(former, reason="Launch: thank you for your time on staff")
                except discord.HTTPException as e:
                    log.warning("former staff role %s: %s", uid, e)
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
        last = list(s["seats"])[-1]                              # one ping for all the forms together
        for team, n in s["seats"].items():
            name = crew.NAMES.get(team, team)
            if team not in there:
                said = await hiring.open(actor, team, int(n), int(s["days"]), announce=False, ring=team == last)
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


async def setup(bot):
    gid = hqmod.conf().get("guild_id")
    if gid:
        await bot.add_cog(Launch(bot), guilds=[discord.Object(int(gid))])
