"""Launch day (step 8 part 3): /launch in Staff HQ, for Kian (and the Founders). Rules: asbot/launch.py.

/launch preview  shows the checks, the 5 steps, who loses which old role, the channels that move and the message.
/launch go       the same card with a Launch button, then a second "Yes, launch now". Every step is saved when done,
                 so pressing it again after a hiccup only finishes what's left."""
from __future__ import annotations

import asyncio

import discord
from discord import app_commands
from discord.ext import commands

from .. import crew, db, launch as ln, ui
from ..core import channel, log, main_guild_id, role
from ..layout import sync
from . import hq as hqmod

NONE = discord.AllowedMentions.none()


class Launch(commands.Cog):
    """/launch lives in Staff HQ only."""
    group = app_commands.Group(name="launch", description="Launch day: the new staff system goes live in one go")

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
        """(checks, old staff, channels to archive) right now."""
        from .. import hiring as hr
        g, seats = self.main(), crew.all_seats()
        lines = ln.checks(seats, hqmod.teams(), {r["team"] for r in hr.open_rounds()})
        old = ln.old_staff(list(g.members), self.role_ids(g), seats, self.bosses()) if g else []
        chans = [c for c in (channel(g, k) for k in ln.ARCHIVE_KEYS) if c] if g else []
        chans += [c for c in (discord.utils.get(g.text_channels, name=n) for n in ln.ARCHIVE_NAMES) if c] if g else []
        return lines, old, chans

    def card(self) -> discord.Embed:
        lines, old, chans = self.state()
        s = ln.settings()
        if ln.finished():
            return ui.card("Launched", f"Done <t:{int(db.kv_get('hq:launched') or 0)}:R>. Nothing left to do.", tone="good")
        check = "\n".join(("✅ " if ok else "❌ ") + t for ok, t in lines)
        steps = "\n".join(("✓ " if ln.done(k) else f"{i}. ") + ln.STEP_NAMES[k] for i, k in enumerate(ln.STEPS, 1))
        who = ", ".join(f"{m.display_name} ({', '.join(r.name for r in rs)})" for m, rs in old[:15])
        who = (who + (f" and {len(old) - 15} more" if len(old) > 15 else "")) or "nobody"
        rounds = " · ".join(f"{hqmod.teams().get(k, k)} {n} seats" for k, n in s["seats"].items())
        msg = ln.message("#now-hiring", "@Announcements") or "(not written yet)"
        return ui.card("Launch day", "Press **Launch** when every line is ✅. It asks twice.", fields=[
            ("Before you press", check, False),
            ("What happens, in this order", steps, False),
            (f"Old staff ({len(old)}): roles off, Alumni on, a thank-you DM", who[:1024], False),
            ("Channels into a locked ARCHIVE (nothing deleted)", " ".join(f"#{c.name}" for c in chans)[:1024] or "none",
             False),
            (f"Hiring rounds ({s['days']} days)", rounds, False),
            ("Launch message", msg[:1024], False)], tone="brand" if ln.ready(lines) else "wait")

    @group.command(name="preview", description="What Launch will do (changes nothing)")
    async def preview(self, interaction: discord.Interaction):
        if not hqmod.is_boss(interaction.user.id):
            return await interaction.response.send_message("Launch is Kian's button.", ephemeral=True)
        await interaction.response.send_message(embed=self.card(), ephemeral=True, allowed_mentions=NONE)

    @group.command(name="go", description="Launch the new staff system (asks twice)")
    async def go(self, interaction: discord.Interaction):
        if not hqmod.is_boss(interaction.user.id):
            return await interaction.response.send_message("Launch is Kian's button.", ephemeral=True)
        lines, _, _ = self.state()
        v = discord.ui.View(timeout=600)
        if ln.ready(lines) and not ln.finished():
            v.add_item(FirstButton(self))
        await interaction.response.send_message(embed=self.card(), view=v, ephemeral=True, allowed_mentions=NONE)

    # ---- the run ----
    async def run(self, actor: discord.abc.User) -> list[str]:
        async with self.lock:
            g, now, out = self.main(), db.now(), []
            if g is None:
                return ["I can't see the main server."]
            for step in ln.STEPS:
                if ln.done(step):
                    out.append(f"✓ {ln.STEP_NAMES[step]} (done before)")
                    continue
                try:
                    note = await getattr(self, f"step_{step}")(g, actor)
                except Exception as e:  # noqa: BLE001  stop here; pressing again resumes at this step
                    log.exception("launch step %s", step)
                    out.append(f"❌ {ln.STEP_NAMES[step]}: {e}. Press Launch again to finish from here.")
                    return out
                ln.mark(step, db.now())
                out.append(f"✓ {ln.STEP_NAMES[step]}" + (f": {note}" if note else ""))
            db.kv_set("hq:launched", db.kv_get("hq:launched") or now)
            await self.hq_note("🚀 Launched by <@%d>.\n" % actor.id + "\n".join(out))
            return out

    async def hq_note(self, text: str) -> None:
        hq = self.bot.get_guild(int(hqmod.conf().get("guild_id") or 0))
        ch = channel(hq, "ops_log") if hq else None
        if ch:
            try:
                await ch.send(embed=ui.card("Launch", text[:3900]), allowed_mentions=NONE)
            except discord.HTTPException as e:
                log.warning("launch note: %s", e)

    async def step_old_staff(self, g: discord.Guild, actor) -> str:
        alumni, thanks = role(g, "alumni"), ln.settings()["thanks"].strip()
        _, old, _ = self.state()
        db.kv_set("hq:launch:old_staff_list", [[m.id, [r.id for r in rs]] for m, rs in old])   # kept for the record
        dms, stuck = 0, []
        for m, rs in old:
            try:
                await m.remove_roles(*rs, reason=f"Launch: new staff system (by {actor})")
                if alumni:
                    await m.add_roles(alumni, reason="Launch: thank you for your time on staff")
            except discord.HTTPException:
                stuck.append(m.display_name)     # a role above mine: Kian takes it off by hand
                continue
            try:
                await m.send(embed=ui.card("Thank you", thanks, tone="brand"))
                dms += 1
            except discord.HTTPException:
                pass
            await asyncio.sleep(1)    # gentle on Discord's limits
        return (f"{len(old) - len(stuck)} people, {dms} DMs delivered"
                + (f"; couldn't change {', '.join(stuck)} (their role is above mine)" if stuck else ""))

    async def step_switches(self, g: discord.Guild, actor) -> str:
        db.kv_set("hq:launched", db.now())
        return "HQ desks, Control Tower only, HQ door locked, team roles from seats, logs to HQ"

    async def step_archive(self, g: discord.Guild, actor) -> str:
        _, _, chans = self.state()
        arch = discord.utils.get(g.categories, name="ARCHIVE")
        if arch is None:
            ow = {g.default_role: discord.PermissionOverwrite(view_channel=False)}
            for k in ("director", "founder"):
                r = role(g, k)
                if r:
                    ow[r] = discord.PermissionOverwrite(view_channel=True, read_message_history=True,
                                                        send_messages=False)
            arch = await g.create_category("ARCHIVE", overwrites=ow, reason="Launch: old staff channels")
        for c in chans:
            await c.edit(category=arch, sync_permissions=True, reason="Launch: moved to Staff HQ")
        moved = len(chans)
        cr, create = channel(g, "creators_room"), g.get_channel(sync.load_state(g.id).get("cat:hangar") or 0)
        if cr and create and cr.category_id != create.id:
            await cr.edit(category=create, sync_permissions=False, reason="Launch: Partner Creators room joins CREATE")
        return f"{moved} channels"

    async def step_rounds(self, g: discord.Guild, actor) -> str:
        hiring, s, out = self.bot.get_cog("Hiring"), ln.settings(), []
        if hiring is None:
            raise RuntimeError("the hiring system isn't loaded")
        for team, n in s["seats"].items():
            msg = await hiring.open(actor, team, int(n), int(s["days"]), announce=False)
            out.append(f"{hqmod.teams().get(team, team)}: {'open' if msg.startswith('Open') else msg}")
        return " · ".join(out)

    async def step_message(self, g: discord.Guild, actor) -> str:
        ann, ping = channel(g, "announcements"), role(g, "ping_announcements")
        if ann is None:
            raise RuntimeError("no #announcements")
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
        v = discord.ui.View(timeout=120)
        v.add_item(SureButton(self.cog))
        v.add_item(CancelButton())
        await interaction.response.send_message(
            "**Last check.** Old staff lose their roles, hiring opens and the message goes out now. "
            "Launch?", view=v, ephemeral=True)


class SureButton(discord.ui.Button):
    def __init__(self, cog: Launch):
        super().__init__(label="Yes, launch now", style=discord.ButtonStyle.danger)
        self.cog = cog

    async def callback(self, interaction: discord.Interaction):
        if not hqmod.is_boss(interaction.user.id):
            return await interaction.response.send_message("Launch is Kian's button.", ephemeral=True)
        await interaction.response.edit_message(content="Launching… this takes a minute (one DM a second).", view=None)
        out = await self.cog.run(interaction.user)
        await interaction.followup.send("\n".join(out)[:1900], ephemeral=True, allowed_mentions=NONE)


class CancelButton(discord.ui.Button):
    def __init__(self):
        super().__init__(label="Cancel", style=discord.ButtonStyle.secondary)

    async def callback(self, interaction: discord.Interaction):
        await interaction.response.edit_message(content="Cancelled. Nothing changed.", view=None)


async def setup(bot):
    gid = hqmod.conf().get("guild_id")
    if gid:
        await bot.add_cog(Launch(bot), guilds=[discord.Object(int(gid))])
