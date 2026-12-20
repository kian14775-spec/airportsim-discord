"""/announce composer, the live game status board in #support, and the bot's status line."""
from __future__ import annotations

import discord
from discord.ext import commands, tasks

from .. import crew, db, signoff
from ..core import channel, embed, game_stats, guarded, log, log_staff, role
from ..ui import BAD, BRAND, GOOD, WAIT

STATES = {"ok": ("All systems normal", GOOD), "issues": ("Some issues right now", WAIT),
          "down": ("Game is down", BAD), "maintenance": ("Maintenance", BRAND)}
TARGETS = {"announcements": "announcements", "dev-logs": "devlogs", "socials": "socials"}
PINGS = {"none": None, "announcements": "ping_announcements",
         "dev logs": "ping_devlogs", "polls": "ping_polls", "socials": "ping_socials"}


def status() -> dict:
    return db.kv_get("status", {"state": "ok", "issues": [], "next_update": None})


def all_issues() -> list[str]:
    """Known issues players see: the ones staff typed (/staff) + public bugs on the Dev Desk (auto)."""
    from .. import devboard
    try:
        auto = devboard.known_issues()
    except Exception:  # noqa: BLE001 - a Dev Desk problem must never break the support card
        auto = []
    return status().get("issues", []) + [i for i in auto if i not in status().get("issues", [])]


def issue_lines() -> list[str]:
    """The same list in two short lines for the support card: what is broken now, and what the next update fixes."""
    from .. import devboard
    now, soon = [], []
    for issue in all_issues():
        name, _, state = issue.partition(" · ")
        (soon if state == devboard.PUBLIC_LABEL["ready"] else now).append(name)

    def line(head: str, names: list[str]) -> list[str]:
        more = f" and {len(names) - 3} more" if len(names) > 3 else ""
        return [f"{head}: {', '.join(names[:3])}{more}"] if names else []
    return line("We are fixing", now) + line("Fixed in the next update", soon)


def may_post(uid: int) -> bool:
    """Who posts for the whole server on one name: Kian, Dalz and the Head of Media & Communications. All others hand it in."""
    from . import hq as hqmod
    s = crew.get(uid)
    return hqmod.is_boss(uid) or bool(s and s.status == "active" and s.rank == "head" and s.team == "media")


def post_embed(title: str, body: str, image: str, by: str) -> discord.Embed:
    e = embed(title, body)
    if (image or "").startswith("http"):
        e.set_image(url=image)
    e.set_footer(text=f"Posted by {by}")
    return e


class AnnounceModal(discord.ui.Modal, title="New announcement"):
    def __init__(self, where: str, ping: str, alone: bool = True):
        super().__init__(timeout=1800)
        self.where, self.ping = where, ping
        self.head = discord.ui.TextInput(max_length=200)
        self.body = discord.ui.TextInput(style=discord.TextStyle.paragraph, max_length=4000 if alone else 2000)
        self.image = discord.ui.TextInput(required=False, max_length=500)
        self.add_item(discord.ui.Label(text="Title", component=self.head))
        self.add_item(discord.ui.Label(text="Message", component=self.body))
        self.add_item(discord.ui.Label(text="Link to a picture", component=self.image, description="You can leave this empty."))

    async def on_submit(self, interaction: discord.Interaction):
        data = {"where": self.where, "ping": self.ping, "head": self.head.value, "body": self.body.value, "image": self.image.value}
        alone = may_post(interaction.user.id)
        where = f"This goes in **#{self.where}**." + (f"\nIt pings everyone with the role **{self.ping}**." if PINGS.get(self.ping) else "")
        await interaction.response.send_message(
            where + ("" if alone else "\nSomebody else looks at it first."),
            embed=post_embed(data["head"], data["body"], data["image"], interaction.user.display_name),
            view=ConfirmPost(data, alone), ephemeral=True)


class ConfirmPost(discord.ui.View):
    def __init__(self, data: dict, alone: bool):
        super().__init__(timeout=600)
        self.data, self.alone = data, alone
        self.done = False   # a second click (or a click while posting) does nothing
        self.post.label = "Post it" if alone else "Hand it in"

    @discord.ui.button(label="Post it", style=discord.ButtonStyle.primary)
    async def post(self, interaction: discord.Interaction, _):
        if self.done:
            return await interaction.response.defer()
        self.done = True
        self.stop()
        u, d = interaction.user, self.data
        if not self.alone:
            signoff.add("ping", f"ping:{u.id}:{int(db.now())}", u.id, d["head"], f"In **#{d['where']}**. "
                        + (f"It pings **{d['ping']}**.\n" if PINGS.get(d["ping"]) else "Nobody gets a ping.\n")
                        + "\n".join("> " + x for x in d["body"].splitlines() if x.strip())
                        + (f"\nThe picture: {d['image']}" if d["image"] else ""), team="media", extra=d)
            return await interaction.response.edit_message(content="Handed in. It goes out when it's signed.", embed=None, view=None)
        await interaction.response.edit_message(content="One moment.", embed=None, view=None)
        url, why = await interaction.client.get_cog("News").send_post(d, u.display_name)
        await interaction.edit_original_response(content=f"Posted: {url}" if url else f"It didn't work. {why}")
        if url:
            await log_staff(interaction.guild, f"{u.mention} posted in **#{d['where']}**", kind="Bot")

    @discord.ui.button(label="Cancel", style=discord.ButtonStyle.secondary)
    async def cancel(self, interaction: discord.Interaction, _):
        if self.done:
            return await interaction.response.defer()
        self.done = True
        self.stop()
        await interaction.response.edit_message(content="Nothing was posted.", embed=None, view=None)


class News(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.players: int | None = None
        self.poll_game.start()

    def cog_unload(self):
        self.poll_game.cancel()

    @property
    def guild(self):
        return self.bot.get_guild(self.bot.guild_id)

    async def start_announce(self, interaction: discord.Interaction, where: str, ping: str = "none"):
        if channel(interaction.guild, TARGETS[where]) is None:
            return await interaction.response.send_message("The bot can't find that channel.", ephemeral=True)
        await interaction.response.send_modal(AnnounceModal(where, ping, may_post(interaction.user.id)))

    async def send_post(self, d: dict, by: str) -> tuple[str | None, str]:
        """Post an announcement. Returns (its link or None, why not)."""
        g = self.guild
        target = channel(g, TARGETS[d["where"]]) if g else None
        if target is None:
            return None, "The bot can't find that channel."
        ping = role(g, PINGS[d["ping"]]) if PINGS.get(d["ping"]) else None
        try:
            msg = await target.send(content=ping.mention if ping else None, embed=post_embed(d["head"], d["body"], d.get("image") or "", by),
                                    allowed_mentions=discord.AllowedMentions(roles=[ping] if ping else []))
        except discord.HTTPException as err:
            return None, str(err.text or err)
        if target.is_news():
            try:
                await msg.publish()
            except discord.HTTPException:
                pass
        return msg.jump_url, ""

    async def signed_ping(self, row, by: int) -> str | None:
        """The Head of Media & Communications said yes: the bot posts it."""
        d = signoff.data(row)
        u = self.bot.get_user(row["maker"])
        url, why = await self.send_post(d, u.display_name if u else "the team")
        if url is None:
            return f"Signed, but the bot couldn't post it: {why}"
        await log_staff(self.guild, f"<@{row['maker']}> posted in **#{d['where']}**, signed by <@{by}>", kind="Bot")
        return f"It's out: {url}"

    async def set_state(self, state: str):
        s = status()
        s["state"] = state
        db.kv_set("status", s)
        await self.render_status()

    async def edit_status(self, add: str = "", remove: str = "", next_update: str | None = None):
        s = status()
        if add:
            s["issues"].append(add[:200])
        if remove:
            s["issues"] = [] if remove.lower() == "all" else [i for i in s["issues"] if remove.lower() not in i.lower()]
        if next_update is not None:
            s["next_update"] = next_update or None
        db.kv_set("status", s)
        await self.render_status()

    async def render_status(self):
        """One card in #support: how the game is, known issues if any, then how to get help."""
        from .. import cards
        from .tickets import SupportCard
        s = status()
        name, colour = STATES.get(s["state"], STATES["ok"])
        from .tickets import eta_text
        lines = [f"Game: **{name}**" + (f", {self.players:,} playing" if self.players is not None else "")]
        lines += issue_lines()
        lines.append(f"We usually answer in {eta_text()}.")
        if s.get("next_update"):
            lines.append(f"Next update: {s['next_update']}")
        body = "\n".join(lines)
        accent = None if s["state"] == "ok" else colour   # grey when all is fine, colour only for problems
        await cards.post_card("support", channel(self.guild, "support"), SupportCard(body, accent),
                              banners=("support",))
        await self._drop_old_status_panel()

    async def _drop_old_status_panel(self):
        """The status board used to be its own message; remove that one (the bot's own post)."""
        row = db.panel("status")
        if not row:
            return
        try:
            msg = await self.guild.get_channel(row["channel_id"]).fetch_message(row["message_id"])
            await msg.delete()
        except (discord.HTTPException, AttributeError):
            pass
        db.run("DELETE FROM panels WHERE name='status'")

    @commands.Cog.listener()
    async def on_ready(self):
        await self.render_status()

    @tasks.loop(minutes=3)
    @guarded
    async def poll_game(self):
        try:
            g = await game_stats()
        except Exception as e:  # noqa: BLE001 - Roblox API hiccup, try next round
            log.warning("game stats: %s", e)
            return
        if g:
            self.players = g.get("playing")
            upd = g.get("updated")      # changes when the game is updated: the bug loop closes fixed bugs
            if upd:
                old = db.kv_get("game:updated")
                if old != upd:
                    db.kv_set("game:updated", upd)
                    if old is not None:
                        self.bot.dispatch("game_updated", old, upd)
            day = f"peak:{discord.utils.utcnow():%Y-%m-%d}"   # for the daily stats report
            if self.players and self.players > db.kv_get(day, 0):
                db.kv_set(day, self.players)
            await self.bot.change_presence(activity=discord.Activity(
                type=discord.ActivityType.watching, name=f"{self.players:,} players fly"))
        if self.guild:
            await self.render_status()

    @poll_game.before_loop
    async def _ready(self):
        await self.bot.wait_until_ready()


async def setup(bot):
    await bot.add_cog(News(bot))
