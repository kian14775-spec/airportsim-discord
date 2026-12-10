"""Feedback forum (votes + "your idea shipped" DMs), livery templates + Livery of the Month,
join-to-create party voice, and Discord perks for the game."""
from __future__ import annotations

import asyncio
import datetime as dt
import io
import re
import zipfile
from dataclasses import dataclass
from pathlib import Path

import discord
from discord import app_commands
from discord.ext import commands, tasks
from discord.utils import MISSING

from .. import cards, db, opencloud
from ..paths import DATA, ROOT
from ..core import cfg, channel, embed, guarded, is_staff, log, log_staff, role, staff_only

UPVOTE = "👍"
TEMPLATES = DATA / "data" / "templates"          # extra templates staff add with /template_add (volume)
TEMPLATE_EXT = {".png", ".jpg", ".jpeg", ".psd", ".zip", ".pdn", ".kra"}
KITS_DIR = ROOT / "assets" / "liveries"         # the official kits ship with the bot (repo)
KITS = [  # folder, name members see, kind. Each folder: <Short>_template.png + <Short>_example.png
    ("b737-800", "Boeing 737-800", "Plane"), ("a320neo", "Airbus A320neo", "Plane"),
    ("atr72-600", "ATR 72-600", "Plane"), ("air-stairs", "Air stairs truck", "Ground vehicle"),
    ("baggage-cart", "Baggage cart", "Ground vehicle"), ("baggage-tug", "Baggage tug", "Ground vehicle"),
    ("cargo-loader", "Cargo loader", "Ground vehicle"), ("fuel-truck", "Fuel truck", "Ground vehicle"),
    ("pushback-tug", "Pushback tug", "Ground vehicle"), ("towbar", "Towbar", "Ground vehicle")]
ZIP_NAME = "Airport_Simulator_livery_templates.zip"
_zip_cache: bytes | None = None

HOW_TO_TXT = """Airport Simulator livery templates

Every folder has 2 pictures:
  _template.png = the grey shapes. Each shape is one part of the plane or vehicle, laid flat.
  _example.png  = a finished livery, so you can see what goes where.

How to make one and use it in the game:
  1. Open the template in a free drawing app.
     Phone: ibisPaint X.   PC: photopea.com, Paint.NET or GIMP.
  2. Add a NEW LAYER on top of the template and paint on that layer.
     Stay inside the grey shapes. Paint a little past the edges so no white lines show.
     Never move, resize or rotate the shapes.
  3. Hide the template layer and save as PNG, 2048 x 2048.
  4. Upload the PNG on create.roblox.com. Open Creator Dashboard > Images > your picture,
     turn on Open Use and copy its IMAGE ID (not the decal id).
  5. In the game open Liveries (or the plane spawner / the vehicle Garage), pick the plane or
     vehicle, press New custom livery, paste the Image ID and press Send. Staff check it.

Show it off in #liveries with the Showcase tag. The best livery every month wins Livery of the Month.
"""


TEMPLATES_NOTE = ("this post only holds the template menu. To show your livery or ask for tips, make your own "
                  "post here with the **Showcase** or **WIP** tag.")


def star() -> str:
    return cfg()["livery_contest"]["vote_emoji"]


def wants_templates(text: str) -> bool:
    """A support answer about livery templates: it gets the template menu under it (tickets.py)."""
    low = (text or "").lower()
    return "template" in low and "liver" in low


def template_menu() -> discord.ui.View:
    """The template menu on its own, for DMs (support replies). The persistent TemplatesCard answers it."""
    v = discord.ui.View(timeout=None)
    v.add_item(LiveryPick())
    return v


def template_files() -> list[Path]:
    TEMPLATES.mkdir(parents=True, exist_ok=True)
    return sorted(p for p in TEMPLATES.iterdir() if p.suffix.lower() in TEMPLATE_EXT)


@dataclass
class Kit:
    name: str
    kind: str
    files: list[Path]       # template first, then the example


def kits() -> list[Kit]:
    """The official kits, then anything staff added with /template_add (an upload with the same name
    as a kit is skipped, the kit wins). A menu holds 25."""
    out = []
    for folder, name, kind in KITS:
        files = sorted((KITS_DIR / folder).glob("*.png"), key=lambda p: ("_template" not in p.name, p.name))
        if files:
            out.append(Kit(name, kind, files))
    taken = {k.name.lower() for k in out}
    out += [Kit(p.stem, "Extra", [p]) for p in template_files() if p.stem.lower() not in taken]
    return out[:25]


def find_kit(name: str) -> Kit | None:
    return next((k for k in kits() if k.name.lower() == (name or "").lower()), None)


def kit_text(kit: Kit, liveries: str) -> str:
    """The words with a kit's pictures. `liveries` = the #liveries mention (or plain name in a DM)."""
    where = f"the Livery templates post in {liveries}"
    if len(kit.files) > 1:
        return (f"## {kit.name}\n**Template** (first picture): paint on a new layer on top of it.\n"
                f"**Example** (second picture): a finished livery, so you can see what goes where.\n"
                f"-# Save as PNG, 2048 x 2048. All the steps: {where}. On a phone: tap a picture, then the "
                f"download button.")
    return f"## {kit.name}\n-# All the steps: {where}."


def kits_zip() -> bytes:
    """Every official kit in one zip (a folder per kit) + the how-to, built once per boot."""
    global _zip_cache
    if _zip_cache is None:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("HOW TO PAINT A LIVERY.txt", HOW_TO_TXT)
            for k in kits():
                if k.kind != "Extra":
                    for p in k.files:
                        z.write(p, f"{k.name}/{p.name}")
        _zip_cache = buf.getvalue()
    return _zip_cache


class LiveryPick(discord.ui.Select):
    """Pick a plane or vehicle -> its template + example, privately. Lives on the Livery templates post
    (persistent) and in /help."""

    def __init__(self):
        opts = [discord.SelectOption(label=k.name[:100], value=k.name[:100], description=k.kind)
                for k in kits()] or [discord.SelectOption(label="Templates are being added", value="-")]
        super().__init__(placeholder="Choose a plane or vehicle", options=opts, custom_id="asbot:livery:pick")

    async def callback(self, interaction: discord.Interaction):
        await interaction.client.get_cog("Community").send_template(interaction, self.values[0])


class KitToDMs(discord.ui.View):
    """Under the private pictures: a copy in DMs stays (the private answer is gone once you leave the post) and
    is easy to save on a phone."""

    def __init__(self, kit_name: str):
        super().__init__(timeout=900)
        self.kit_name = kit_name

    @discord.ui.button(label="Send to my DMs", style=discord.ButtonStyle.secondary)
    async def to_dms(self, interaction: discord.Interaction, button: discord.ui.Button):
        kit = find_kit(self.kit_name)
        if kit is None:
            return await interaction.response.send_message("No template with that name any more.", ephemeral=True)
        await interaction.response.defer()
        lv = channel(interaction.guild, "liveries") if interaction.guild else None
        try:
            await interaction.user.send(kit_text(kit, lv.mention if lv else "#liveries"),
                                        files=[discord.File(p, filename=p.name) for p in kit.files])
        except discord.HTTPException:
            return await interaction.followup.send(
                "I can't DM you (your DMs are closed for this server). Tap a picture above, then the download "
                "button to save it.", ephemeral=True)
        button.disabled, button.label = True, "Sent to your DMs"
        await interaction.edit_original_response(view=self)


class LiveryGuide(discord.ui.Button):
    """The picture guide, privately (only the banner shows on the post itself: a second picture there made the
    forum preview show two pictures side by side, Kian 12-04: "ugly")."""

    def __init__(self):
        super().__init__(label="Picture guide", style=discord.ButtonStyle.primary, custom_id="asbot:livery:guide")

    async def callback(self, interaction: discord.Interaction):
        await interaction.response.send_message(
            "**How it works:** pick a template, paint on a new layer on top, then hide the template and save it as "
            "a PNG. The steps after that (upload + use it in the game) are in the post.",
            files=cards.files_for("livery_guide"), ephemeral=True)


class LiveryZip(discord.ui.Button):
    def __init__(self):
        super().__init__(label="Download all (zip)", style=discord.ButtonStyle.secondary,
                         custom_id="asbot:livery:all")

    async def callback(self, interaction: discord.Interaction):
        await interaction.response.send_message(
            "Every template in one zip. On a phone, pick one from the menu instead: zips are hard to open there.",
            file=discord.File(io.BytesIO(kits_zip()), filename=ZIP_NAME), ephemeral=True)


class TemplatesCard(cards.CardView):
    """The Livery templates post in #liveries: get a template + the whole how-to, top to bottom. The steps follow
    the game's own custom livery flow (Air/UI/LiveryEditor + PilotSpawn/CustomEditor, checked in Studio 2026-12-04):
    paint -> upload to Roblox, Open Use on -> paste the IMAGE id in NEW CUSTOM LIVERY -> staff review."""

    def __init__(self):
        names = [k.name for k in kits()]
        super().__init__(cards.container(
            cards.title("Livery templates", "Make your own livery for any plane or ground vehicle and use it "
                                            "in the game. 5 easy steps."),
            cards.divider(),
            cards.section("1. Get a template", "Pick a plane or vehicle below (only you see it). You get 2 "
                                               "pictures: the **template** (grey shapes) and an **example** "
                                               "(a finished livery)."),
            cards.row(LiveryPick()),
            cards.row(LiveryGuide(), LiveryZip()) if names else cards.row(LiveryGuide()),
            cards.divider(),
            cards.section("2. Paint it", "Open the template in a free drawing app.\n"
                                         "**Phone:** ibisPaint X  ·  **PC:** photopea.com, Paint.NET or GIMP\n"
                                         "Add a **new layer on top** and paint on that layer. Every grey shape is "
                                         "one part of the plane, laid flat."),
            cards.section("3. Save it", "Hide the template layer. Save as **PNG**, size **2048 x 2048**."),
            cards.section("4. Upload it to Roblox", "On **create.roblox.com** upload your PNG. Then open "
                                                    "**Creator Dashboard > Images > your picture**, turn on "
                                                    "**Open Use** and copy its **Image ID** (not the Decal ID)."),
            cards.section("5. Use it in the game", "Open **Liveries** in the main menu (or the plane spawner / the "
                                                   "vehicle Garage), pick your plane or vehicle, press **New custom "
                                                   "livery**, paste the Image ID and press **Send**. Staff check "
                                                   "every livery and you get a message when it's done."),
            cards.divider(),
            cards.section("Tips", "• The two long shapes at the top are the **right side** (nose right) and the "
                                  "**left side** (nose left). The example shows what every shape is.\n"
                                  "• Paint a little **past the edges**, so no white lines show.\n"
                                  "• Never **move, resize or rotate** the shapes, or your paint lands in the wrong "
                                  "place.\n"
                                  "• A part that isn't on the template (like the big wings) keeps its normal paint.\n"
                                  "• \"Roblox does not show this picture yet\"? A new upload can take a few minutes "
                                  "to be checked. Make sure Open Use is on."),
            cards.divider(),
            cards.section("Show it off", "Make a new post here with the **Showcase** tag, your livery and the "
                                         "airline name. Not finished? Use the **WIP** tag and ask for tips."),
            cards.small(f"Every month the best livery wins Livery of the Month and can be added to the game. "
                        f"Vote with {star()}."),
            banner_name="liveries"))


class PartyPanel(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    async def _owner_check(self, interaction) -> bool:
        row = db.one("SELECT owner_id FROM parties WHERE channel_id=?", interaction.channel_id)
        if row and (row["owner_id"] == interaction.user.id or is_staff(interaction.user)):
            return True
        await interaction.response.send_message("Only the party owner can do that.", ephemeral=True)
        return False

    @discord.ui.button(label="Lock", style=discord.ButtonStyle.secondary, custom_id="asbot:party:lock")
    async def lock(self, interaction: discord.Interaction, _):
        if not await self._owner_check(interaction):
            return
        ch = interaction.channel
        verified = interaction.guild.default_role   # step 8: everyone can join voice, so lock @everyone
        ow = ch.overwrites_for(verified)
        locked = ow.connect is False
        ow.connect = None if locked else False
        await interaction.response.defer(ephemeral=True)
        await ch.set_permissions(verified, overwrite=ow)
        await interaction.followup.send("Unlocked." if locked else "Locked. Nobody new can join.",
                                        ephemeral=True)

    @discord.ui.button(label="Rename", style=discord.ButtonStyle.secondary, custom_id="asbot:party:rename")
    async def rename(self, interaction: discord.Interaction, _):
        if await self._owner_check(interaction):
            await interaction.response.send_modal(PartyModal("name"))

    @discord.ui.button(label="Player limit", style=discord.ButtonStyle.secondary, custom_id="asbot:party:limit")
    async def limit(self, interaction: discord.Interaction, _):
        if await self._owner_check(interaction):
            await interaction.response.send_modal(PartyModal("limit"))


class PartyModal(discord.ui.Modal):
    def __init__(self, what: str):
        super().__init__(title="Rename party" if what == "name" else "Player limit")
        self.what = what
        self.value = discord.ui.TextInput(label="New name" if what == "name" else "Max players (0 = no limit)",
                                          max_length=40 if what == "name" else 2)
        self.add_item(self.value)

    async def on_submit(self, interaction: discord.Interaction):
        ch = interaction.channel
        await interaction.response.defer(ephemeral=True)
        if self.what == "name":
            await ch.edit(name=self.value.value[:40])
        else:
            n = int(self.value.value) if self.value.value.isdigit() else 0
            await ch.edit(user_limit=min(n, 99))
        await interaction.followup.send("Done.", ephemeral=True)


class Community(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        bot.add_view(PartyPanel())
        bot.add_view(TemplatesCard())
        self.contest_auto.start()

    def cog_unload(self):
        self.contest_auto.cancel()

    @property
    def guild(self) -> discord.Guild:
        return self.bot.get_guild(self.bot.guild_id)

    @commands.Cog.listener()
    async def on_ready(self):
        await self.ensure_templates_post()
        await self.cleanup_parties()

    # ---------- feedback (votes; /suggest and /bug live in forums.py) ----------
    @commands.Cog.listener()
    async def on_thread_create(self, thread: discord.Thread):
        fb, lv = channel(thread.guild, "feedback"), channel(thread.guild, "liveries")
        if thread.parent_id not in {getattr(fb, "id", 0), getattr(lv, "id", 0)}:
            return
        if lv and thread.parent_id == lv.id and thread.owner_id == thread.guild.me.id:
            return   # the bot's own posts there (templates, contest board) are not entries
        emoji = UPVOTE if fb and thread.parent_id == fb.id else star()
        for _ in range(5):   # the starter message can lag a moment behind the thread
            try:
                starter = thread.starter_message or await thread.fetch_message(thread.id)
                await starter.add_reaction(emoji)
                return
            except discord.NotFound:
                await asyncio.sleep(1)
            except discord.HTTPException:
                return

    @commands.Cog.listener()
    async def on_thread_update(self, before: discord.Thread, after: discord.Thread):
        fb = channel(after.guild, "feedback")
        if not fb or after.parent_id != fb.id:
            return
        had = {t.name for t in before.applied_tags}
        now = {t.name for t in after.applied_tags}
        if "Done" in now and "Done" not in had and not db.one("SELECT 1 FROM shipped WHERE thread_id=?", after.id):
            db.run("INSERT INTO shipped VALUES(?, ?)", after.id, db.now())
            asyncio.create_task(self.notify_shipped(after))

    async def notify_shipped(self, thread: discord.Thread):
        users: dict[int, discord.abc.User] = {}
        try:
            starter = await thread.fetch_message(thread.id)
            for r in starter.reactions:
                if str(r.emoji) == UPVOTE:
                    async for u in r.users():
                        if not u.bot:
                            users[u.id] = u
        except discord.HTTPException:
            pass
        author_id = db.kv_get(f"feedback_author:{thread.id}") or thread.owner_id
        if author_id and author_id != self.bot.user.id:
            users.setdefault(author_id, self.bot.get_user(author_id) or await self.bot.fetch_user(author_id))
        upd = channel(thread.guild, "devlogs")
        latest = None
        if upd:
            async for m in upd.history(limit=1):
                latest = m.jump_url
        is_bug = "Bug" in {t.name for t in thread.applied_tags}
        e = embed("A bug you reported or upvoted is fixed" if is_bug else "An idea you backed just shipped",
                  (f"**{thread.name}** is fixed in today's update. Thanks for helping us find it!" if is_bug else
                   f"**{thread.name}** is now in Airport Simulator.")
                  + (f"\n[See the update]({latest})" if latest else "") + f"\n[View the post]({thread.jump_url})")
        sent = 0
        for u in users.values():
            try:
                await u.send(embed=e)
                sent += 1
            except discord.HTTPException:
                pass
            await asyncio.sleep(1.2)   # stay well under DM rate limits
        await thread.send(f"Marked as done. Told {sent} supporter(s).")

    # ---------- liveries ----------
    async def ensure_templates_post(self):
        forum = channel(self.guild, "liveries")
        if not isinstance(forum, discord.ForumChannel):
            return
        tags = [t for t in forum.available_tags if t.name == "Template"]
        await cards.forum_card("templates_thread", forum, "Livery templates", TemplatesCard(),
                               banners=("liveries",), tags=tags, note=TEMPLATES_NOTE)

    async def send_template(self, interaction: discord.Interaction, name: str):
        kit = find_kit(name)
        if not kit:
            return await interaction.response.send_message("No template with that name yet.", ephemeral=True)
        lv = channel(self.guild, "liveries") if self.guild else None
        text = kit_text(kit, lv.mention if lv else "#liveries")
        files = [discord.File(p, filename=p.name) for p in kit.files]
        dms = KitToDMs(kit.name) if interaction.guild else None    # in DMs already: nothing to send on
        if interaction.message is not None and interaction.message.id == db.kv_get("templates_thread"):
            # Re-draw the post so the menu shows "Choose a plane or vehicle" again: a menu that still shows your
            # pick sends nothing when you pick the same plane again. The pictures follow privately.
            await interaction.response.edit_message(view=TemplatesCard())
            await interaction.followup.send(text, files=files, view=MISSING if dms is None else dms,
                                            ephemeral=True)
        else:
            await interaction.response.send_message(text, files=files, view=MISSING if dms is None else dms,
                                                    ephemeral=True)

    @app_commands.command(description="Add or replace an extra livery template (the official kits ship with the bot)")
    @app_commands.default_permissions(moderate_members=True)
    @staff_only()
    async def template_add(self, interaction: discord.Interaction, name: str, file: discord.Attachment):
        ext = Path(file.filename).suffix.lower()
        if ext not in TEMPLATE_EXT or file.size > 10_000_000:   # bots can only send 10 MB back on this server
            return await interaction.response.send_message(
                f"Use {', '.join(sorted(TEMPLATE_EXT))} under 10 MB.", ephemeral=True)
        safe = re.sub(r"[^A-Za-z0-9 _.-]", "", name).strip()[:40] or "template"
        if any(k.name.lower() == safe.lower() and k.kind != "Extra" for k in kits()):
            return await interaction.response.send_message(
                f"**{safe}** is an official kit (it ships with the bot). Pick another name.", ephemeral=True)
        await interaction.response.defer(ephemeral=True, thinking=True)
        for old in template_files():
            if old.stem.lower() == safe.lower():
                old.unlink()
        await file.save(TEMPLATES / f"{safe}{ext}")
        await self.ensure_templates_post()
        await interaction.followup.send(f"Template **{safe}** saved.", ephemeral=True)

    async def start_contest(self, guild: discord.Guild) -> None:
        db.kv_set("contest_start", db.now())
        db.kv_set("contest_month", f"{dt.datetime.now(dt.timezone.utc):%Y-%m}")
        forum = channel(guild, "liveries")
        ann = channel(guild, "announcements")
        text = (f"**Livery of the Month is open!** Post your livery in {forum.mention if forum else '#liveries'} "
                f"with the **Showcase** tag and vote with {star()} on your favourites. Voting closes at the end of "
                "the month and the winner gets added to the game.")
        if ann:
            await ann.send(embed=embed("Livery of the Month", text))
        await log_staff(guild, "Livery of the Month started", kind="Bot")

    async def end_contest(self, guild: discord.Guild) -> str | None:
        """Pick the Showcase post with the most stars since the start, give the winner role, announce it.
        Returns the result text (None when no contest runs or nothing got votes)."""
        start = db.kv_get("contest_start")
        forum = channel(guild, "liveries")
        if not start or not isinstance(forum, discord.ForumChannel):
            return None
        since = dt.datetime.fromtimestamp(start, dt.timezone.utc)
        threads = list(forum.threads)
        async for th in forum.archived_threads(limit=200):
            threads.append(th)
        best = (0, None, None)
        for th in threads:
            if not th.created_at or th.created_at < since or th.owner_id == guild.me.id                     or "Showcase" not in {t.name for t in th.applied_tags}:
                continue
            try:
                starter = await th.fetch_message(th.id)
            except discord.HTTPException:
                continue
            votes = sum(max(0, r.count - (1 if r.me else 0)) for r in starter.reactions if str(r.emoji) == star())
            if votes > best[0]:
                best = (votes, th, starter.author)
        db.kv_set("contest_start", None)
        board = guild.get_thread(db.kv_get("contest_board") or 0)
        if board:   # the live top-5 post is done once the winner is out
            try:
                await board.edit(pinned=False, archived=True, locked=True)
            except discord.HTTPException:
                pass
        db.kv_set("contest_board", None)
        if not best[1]:
            await log_staff(guild, "Livery of the Month ended without votes", kind="Bot")
            return None
        votes, th, author = best
        winner = guild.get_member(author.id) if author else None
        win_role = role(guild, "livery_winner")
        if winner and win_role:
            for m in list(win_role.members):
                await m.remove_roles(win_role, reason="new Livery of the Month")
            await winner.add_roles(win_role, reason="Livery of the Month")
        if author:
            db.kv_set(f"livery_wins:{author.id}", db.kv_get(f"livery_wins:{author.id}", 0) + 1)
        text = f"{winner.mention if winner else 'Unknown'} wins with **{th.name}** ({votes} {star()}). {th.jump_url}"
        ann = channel(guild, "announcements")
        if ann:
            await ann.send(embed=embed("Livery of the Month winner", text))
        await th.send(f"This livery won Livery of the Month with {votes} votes!")
        await log_staff(guild, f"Livery of the Month: {text} (add it to the game)", kind="Bot")
        return text

    async def contest_start(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        await self.start_contest(interaction.guild)
        await interaction.followup.send("Contest started.", ephemeral=True)

    async def contest_end(self, interaction: discord.Interaction):
        if not db.kv_get("contest_start"):
            return await interaction.response.send_message("No contest running.", ephemeral=True)
        await interaction.response.defer(ephemeral=True, thinking=True)
        text = await self.end_contest(interaction.guild)
        await interaction.followup.send(f"Winner: {text}" if text else "Ended. No Showcase posts with votes.",
                                        ephemeral=True)

    @tasks.loop(hours=1)
    @guarded
    async def contest_auto(self):
        """Runs by itself: on the 1st of each month (UTC) last month's contest ends and a new one starts.
        Turn off with contest: {auto: false} in config/bot.yaml."""
        if not cfg().get("contest", {}).get("auto", True) or not self.guild:
            return
        now = dt.datetime.now(dt.timezone.utc)
        month = f"{now:%Y-%m}"
        if now.day != 1 or db.kv_get("contest_month") == month:
            return
        db.kv_set("contest_month", month)   # first: never run twice, even if ending fails half-way
        if db.kv_get("contest_start"):
            await self.end_contest(self.guild)
        await self.start_contest(self.guild)

    @contest_auto.before_loop
    async def _contest_ready(self):
        await self.bot.wait_until_ready()

    # ---------- party voice ----------
    @commands.Cog.listener()
    async def on_voice_state_update(self, member: discord.Member, before, after):
        hub = channel(member.guild, "create_party")
        if hub and after.channel and after.channel.id == hub.id:
            name = cfg()["party"]["name_format"].format(name=member.display_name)[:40]
            ow = dict(hub.overwrites)
            ow[member] = discord.PermissionOverwrite(view_channel=True, connect=True, move_members=True)
            vc = await member.guild.create_voice_channel(name, category=hub.category, overwrites=ow,
                                                         reason="party")
            db.run("INSERT INTO parties VALUES(?, ?)", vc.id, member.id)
            try:
                await member.move_to(vc)
            except discord.HTTPException:
                pass
            await vc.send(embed=embed("Your party", f"{member.mention} owns this channel. "
                                                    "It disappears when everyone leaves."), view=PartyPanel())
        if before.channel and before.channel != after.channel:
            await self._maybe_remove(before.channel)

    async def _maybe_remove(self, ch):
        if not db.one("SELECT 1 FROM parties WHERE channel_id=?", ch.id) or ch.members:
            return
        db.run("DELETE FROM parties WHERE channel_id=?", ch.id)
        try:
            await ch.delete(reason="party empty")
        except discord.HTTPException:
            pass

    async def cleanup_parties(self):
        for row in db.q("SELECT channel_id FROM parties"):
            ch = self.guild.get_channel(row["channel_id"])
            if ch is None:
                db.run("DELETE FROM parties WHERE channel_id=?", row["channel_id"])
            else:
                await self._maybe_remove(ch)

    # ---------- Discord perks for the game ----------
    @commands.Cog.listener()
    async def on_roblox_linked(self, member: discord.Member, roblox_id: int):
        await self.push_perks(member, roblox_id)

    @commands.Cog.listener()
    async def on_member_update(self, before: discord.Member, after: discord.Member):
        if before.premium_since != after.premium_since:
            link = db.one("SELECT roblox_id FROM links WHERE discord_id=?", after.id)
            if link:
                await self.push_perks(after, link["roblox_id"])

    async def push_perks(self, member: discord.Member, roblox_id: int):
        perks = {"member": True, "booster": member.premium_since is not None, "discordId": str(member.id),
                 "updated": int(db.now())}
        if not await opencloud.set_perks(roblox_id, perks) and opencloud.available():
            log.warning("perks: could not write for %s", roblox_id)


async def setup(bot):
    await bot.add_cog(Community(bot))
