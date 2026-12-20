"""Roblox verify, the #rules-and-verify card (welcome, rules, verify + ping menus).

Two ways to link, and both end in link_member (link saved, Traveler, Unverified off, nickname = Roblox name):
1  A star (asbot/starlink.py): type your Roblox name, put a star on a page the bot picks, press Done. Works for everybody.
2  Sign in with Roblox (asbot/robloxauth.py + cogs/webauth.py): 2 clicks. Until Roblox has approved the app only the people
   in config `verify.oauth_testers` see it (Roblox allows 10). `verify.oauth: true` = everybody sees it first, and the star
   stays there as **Another way**.

The first way (a code in the Roblox profile) is gone: since August 2026 Roblox hides that text from bots.
"""
from __future__ import annotations

import asyncio

import discord
from discord.ext import commands

from .. import cards, db, robloxauth, starlink, timeline, ui
from ..core import cfg, channel, http, log_card, log_staff, main_guild_id, role, role_named, roblox_headshot
from ..panels import drop_panel

WAITING: dict[str, discord.Interaction] = {}   # sign-in state -> the private "Link your Roblox" reply (15 min max)


async def apply_verified(member: discord.Member, roblox_id: int, roblox_name: str) -> list[str]:
    """Give roles + nickname. Returns problems (e.g. role above the bot) for the reply."""
    problems = []
    verified, unverified = role(member.guild, "verified"), role_named(member.guild, "Unverified")
    try:
        if verified and verified not in member.roles:
            await member.add_roles(verified, reason=f"verified as {roblox_name}")
        if unverified and unverified in member.roles:
            await member.remove_roles(unverified, reason="verified")
    except discord.Forbidden:
        problems.append("I couldn't change your roles (my role is too low). Staff have been told.")
        await log_staff(member.guild, f"Verify: can't edit roles for {member.mention}. "
                                      "Move the bot's role above Traveler/Unverified.")
    if member.display_name != roblox_name and member.id != member.guild.owner_id:
        try:
            await member.edit(nick=roblox_name, reason="verified")
        except discord.Forbidden:
            pass
    return problems


class CheckView(discord.ui.View):
    """The "check now" button under an old code card. Codes are gone: it leads to the way that works now."""

    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="I've added it, check now", style=discord.ButtonStyle.success,
                       custom_id="asbot:verify:check")
    async def check(self, interaction: discord.Interaction, _):
        db.run("DELETE FROM pending_verify WHERE discord_id=?", interaction.user.id)
        await ask_link(interaction)


async def link_member(client, member: discord.Member, roblox_id: int, roblox_name: str, via: str) -> list[str]:
    """Every way to link ends here: save the link, roles + nickname, log, welcome DM. Returns problems."""
    db.run("DELETE FROM pending_verify WHERE discord_id=?", member.id)
    db.run("INSERT INTO links VALUES(?, ?, ?, ?) ON CONFLICT(discord_id) DO UPDATE SET roblox_id=excluded.roblox_id, "
           "roblox_name=excluded.roblox_name, linked_at=excluded.linked_at", member.id, roblox_id, roblox_name, db.now())
    problems = await apply_verified(member, roblox_id, roblox_name)
    timeline.add(member.id, "member", f"Verified as {roblox_name} ({via})")
    await log_staff(member.guild, "", kind="Verifications", event="verified", embed=log_card(
        "Verified", f"{member.mention} as [{roblox_name}](https://www.roblox.com/users/{roblox_id}/profile) "
        f"(`{roblox_id}`) · {via}", tone="good", user=member))
    await welcome_dm(member)
    client.dispatch("roblox_linked", member, roblox_id)
    return problems


def plain(name: str) -> str:
    return discord.utils.escape_markdown(name)


async def with_face(roblox_id: int, words: discord.ui.TextDisplay):
    """The words with the face of that Roblox account next to them."""
    face = await roblox_headshot(roblox_id)
    return discord.ui.Section(words, accessory=discord.ui.Thumbnail(face)) if face else words


async def verified_card(roblox_id: int, roblox_name: str, problems: list[str], extra: str = "") -> cards.CardView:
    lines = [f"Linked to **{plain(roblox_name)}**.", *([extra] if extra else []), *problems]
    return cards.CardView(cards.container(await with_face(roblox_id, cards.title("You're verified", "\n".join(lines)))))


async def oauth_done(client, member: discord.Member, roblox_id: int, roblox_name: str, state: str) -> None:
    """Called by the web page after Roblox said who they are. Their private card in Discord changes by itself."""
    inter = WAITING.pop(state, None)
    problems = await link_member(client, member, roblox_id, roblox_name, "Sign in with Roblox")
    if inter:
        try:
            await inter.edit_original_response(view=await verified_card(roblox_id, roblox_name, problems))
        except discord.HTTPException:
            pass                                  # reply older than 15 min or dismissed: the welcome DM still went


async def ask_link(interaction: discord.Interaction) -> None:
    """Roblox's own sign-in for who can use it. For everybody else: type your name, then a star."""
    if not robloxauth.offered_to(interaction.user.id, cfg().get("verify")):
        return await interaction.response.send_modal(NameModal())
    url, state = robloxauth.start(interaction.user.id, db.now())
    await cards.show(interaction, cards.note(
        "Link your Roblox", "1. Press **Sign in with Roblox**.\n2. Press **Continue**, then **Confirm and Give Access**.\n"
                            "3. Come back here. That's it!",
        discord.ui.Button(label="Sign in with Roblox", url=url), LinkButton("name", "Another way"),
        small_line="We only see your Roblox name and ID, never your password. The button works once, for 10 minutes.\n"
                   "Roblox says no? Press Another way."))
    WAITING[state] = interaction
    for s in [s for s, i in WAITING.items() if i.is_expired()]:
        WAITING.pop(s, None)


# ---------------------------------------------------------------- the star
class NameModal(discord.ui.Modal, title="Link your Roblox"):
    def __init__(self):
        super().__init__(timeout=1800)
        self.name = discord.ui.TextInput(min_length=3, max_length=200, placeholder="builderman")
        self.add_item(discord.ui.Label(text="Your Roblox username", component=self.name,
                                       description="Not your display name. It's the one with the @ on your profile."))

    async def on_submit(self, interaction: discord.Interaction):
        await cards.wait(interaction)
        await name_typed(interaction, str(self.name))


class LinkButton(discord.ui.DynamicItem[discord.ui.Button], template=r"asbot:link:(?P<act>ask|name|done|remove)"):
    """The buttons on the private cards about linking. They still work after the bot was started again."""

    def __init__(self, act: str, label: str, main: bool = False):
        style = (discord.ButtonStyle.danger if act == "remove" else discord.ButtonStyle.primary if main
                 else discord.ButtonStyle.secondary)
        super().__init__(discord.ui.Button(label=label, style=style, custom_id=f"asbot:link:{act}"))
        self.act = act

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["act"], item.label or "Link Roblox", item.style == discord.ButtonStyle.primary)

    async def callback(self, interaction: discord.Interaction):
        if self.act == "name":
            return await interaction.response.send_modal(NameModal())
        await {"ask": ask_link, "done": star_done, "remove": remove_link}[self.act](interaction)


def again(label: str = "Try again") -> LinkButton:
    return LinkButton("name", label, main=True)


QUIET = "Roblox doesn't answer right now"


async def name_typed(it: discord.Interaction, text: str) -> None:
    """They typed who they are on Roblox (or the code from our website)."""
    got = starlink.what(text)
    if got and (got[0] == "code" or starlink.is_code(got[1])):
        who = starlink.take_code(got[1], db.now())
        if who is None:
            return await cards.show(it, cards.note("This code doesn't work anymore", "A code works once, for 10 minutes.\n"
                                                   "You can type your Roblox username too.", again()))
        return await link_now(it, *who, "our website")
    who = await starlink.find(http(), got) if got else None
    if who is False:
        return await cards.show(it, cards.note(QUIET, "Try it again in a minute.", again()))
    if who is None:
        return await cards.show(it, cards.note("I can't find that name", "Type your **username**, not your display name.\n"
                                               "It's the one with the **@** on your Roblox profile.", again()))
    t = await starlink.begin(http(), it.user.id, who["id"], who["name"], db.now())
    if t is None:
        return await cards.show(it, cards.note(QUIET, "Try it again in a minute.", again()))
    await cards.show(it, await star_card(t))


async def star_card(t, notice: str = "") -> cards.CardView:
    """Is this you? One page, one star, Done."""
    on = bool(t["put_on"])
    steps = (f"1. Press **Open the page**. It's an old Roblox game, {t['title']}.\n"
             + ("2. Press the **star** (Favorite) there, so it turns on.\n" if on
                else "2. Your **star** (Favorite) is on there. Press it, so it goes off.\n")
             + "3. Come back here and press **Done**.")
    return cards.CardView(cards.container(
        cards.text(notice) if notice else None,
        await with_face(t["roblox_id"], cards.title("Is this you?", f"**{plain(t['roblox_name'])}**")),
        cards.text(steps),
        cards.row(discord.ui.Button(label="Open the page", url=f"https://www.roblox.com/games/{t['place']}"),
                  LinkButton("done", "Done", main=True), LinkButton("name", "Not me")),
        cards.small("Only you can do that, so we know the account is yours. You can "
                    + ("take the star away after." if on else "put the star back after."))))


async def star_done(it: discord.Interaction) -> None:
    """They pressed Done. A new star needs about 5 seconds, so the bot looks a few times before it says no."""
    await cards.show(it, cards.note("One moment", "I'm looking for your star."))
    uid, said = it.user.id, "no"
    for pause in (0, 4, 5):
        await asyncio.sleep(pause)
        said = await starlink.check(http(), uid, db.now())
        if said != "no":
            break
    t = starlink.task(uid, db.now())
    if said == "old" or t is None:
        return await cards.show(it, cards.note("Let's start again", "That was too long ago.", again("Start again")))
    if said == "yes":
        starlink.forget(uid)
        return await link_now(it, t["roblox_id"], t["roblox_name"], "a star",
                              "You can take the star away now." if t["put_on"] else "You can put the star back now.")
    await cards.show(it, await star_card(t, f"**{QUIET}.** Press **Done** again in a minute." if said == "quiet" else
                                         f"**I can't see it yet.** Did you press the star on **{t['title']}**? Then press **Done** again."))


async def in_main(it: discord.Interaction) -> discord.Member | None:
    """Whoever pressed, as a member of the main server."""
    if it.guild_id == main_guild_id() and isinstance(it.user, discord.Member):
        return it.user
    g = it.client.get_guild(main_guild_id())
    try:
        return (g.get_member(it.user.id) or await g.fetch_member(it.user.id)) if g else None
    except discord.HTTPException:
        return None


async def link_now(it: discord.Interaction, roblox_id: int, roblox_name: str, via: str, extra: str = "") -> None:
    member = await in_main(it)
    if member is None:
        return await cards.show(it, cards.note("Join the server first", "Then press **Link Roblox** again."))
    problems = await link_member(it.client, member, roblox_id, roblox_name, via)
    await cards.show(it, await verified_card(roblox_id, roblox_name, problems, extra))


async def welcome_dm(member: discord.Member) -> None:
    """One short DM after verifying, with the places worth knowing."""
    g, game = member.guild, cfg()["game"]
    lines = [f"{label} in {channel(g, k).mention}" for k, label in (
        ("welcome", "Pick your pings"), ("support", "Get help"), ("chat", "Say hi"), ("rp_servers", "Find a player airline"))
        if channel(g, k)]
    view = cards.CardView(cards.container(
        cards.title(f"Welcome, {member.display_name}", "You're verified and all set."),
        cards.divider(),
        cards.section("A few places to start", "\n".join(lines)),
        cards.row(discord.ui.Button(label="Play the game", url=game["link"])),
        accent=ui.BRAND, banner_name="welcome"))
    try:
        await member.send(view=view, files=cards.files_for("welcome"))
    except discord.HTTPException:
        pass


async def unlink_member(member: discord.Member) -> bool:
    """Forget this member's Roblox account: link row gone, Traveler off, nickname back. False = there was no link."""
    link = db.one("SELECT * FROM links WHERE discord_id=?", member.id)
    if not link:
        return False
    db.run("DELETE FROM links WHERE discord_id=?", member.id)
    verified = role(member.guild, "verified")
    try:
        if verified and verified in member.roles:
            await member.remove_roles(verified, reason="Roblox link removed")
        if member.nick == link["roblox_name"] and member.id != member.guild.owner_id:
            await member.edit(nick=None, reason="Roblox link removed")
    except discord.Forbidden:
        pass
    timeline.add(member.id, "member", f"Removed their Roblox link ({link['roblox_name']})")
    await log_staff(member.guild, "", kind="Verifications", event="unlinked", embed=log_card(
        "Roblox link removed", f"{member.mention} removed their link to [{link['roblox_name']}]"
        f"(https://www.roblox.com/users/{link['roblox_id']}/profile) (`{link['roblox_id']}`)", user=member))
    return True


async def remove_link(it: discord.Interaction) -> None:
    """The promise of our privacy page: one press and the link is gone."""
    await cards.wait(it)
    member = await in_main(it)
    gone = member is not None and await unlink_member(member)
    await cards.show(it, cards.note("Your link is removed" if gone else "There is no link",
                                    "Press **Link Roblox** whenever you want to link again."))


async def start_verify(interaction: discord.Interaction):
    """Verify button and /help both land here."""
    link = db.one("SELECT * FROM links WHERE discord_id=?", interaction.user.id)
    if link:
        await cards.wait(interaction)
        problems = await apply_verified(interaction.user, link["roblox_id"], link["roblox_name"])
        return await cards.show(interaction, cards.note(
            "You're verified", "\n".join([f"Linked to **{plain(link['roblox_name'])}**.", *problems]),
            LinkButton("ask", "Link another account"), LinkButton("remove", "Remove my link")))
    verified = role(interaction.guild, "verified")
    if verified and verified in interaction.user.roles:   # verified earlier, e.g. through Bloxlink
        return await cards.show(interaction, cards.note(
            "One thing is missing", "Another bot verified you, so you can use the server already.\n"
            "But **this bot doesn't know your Roblox account yet**. Our helpers see it when you open a ticket, and staff need it.",
            LinkButton("ask", "Link my account", main=True)))
    await ask_link(interaction)


class VerifyButton(discord.ui.Button):
    def __init__(self):
        super().__init__(label="Link Roblox", style=discord.ButtonStyle.primary, custom_id="asbot:verify:start")

    async def callback(self, interaction: discord.Interaction):
        await start_verify(interaction)


class HelpButton(discord.ui.Button):
    """Opens /help privately, right here (no channel hop)."""

    def __init__(self):
        super().__init__(label="Get help", style=discord.ButtonStyle.secondary, custom_id="asbot:welcome:help")

    async def callback(self, interaction: discord.Interaction):
        from .hub import help_card
        await interaction.response.send_message(view=help_card(), files=cards.files_for("help"), ephemeral=True)


CARD_BANNERS = ("welcome", "rules", "verify")


class WelcomeCard(cards.CardView):
    """#rules-and-verify, one message, three cards that read top to bottom (Kian's pictures, 2026-12-05):
    Welcome (what this place is + Play) -> Rules -> Verify (Link Roblox, what you get, pings + platform menus)."""

    def __init__(self, guild: discord.Guild | None = None):
        w = cfg()["welcome"]
        links = [discord.ui.Button(label=label, url=url) for label, url in (w.get("links") or {}).items()]
        rules = "\n".join(f"**{i}.** {r}" for i, r in enumerate(w["rules"], 1))
        menus = [cards.row(RoleGroupSelect(g)) for g, (key, _, _) in ROLE_GROUPS.items() if cfg().get(key)]
        super().__init__(
            cards.container(cards.title(w["title"], w["intro"]),
                            cards.text(w.get("what", "")) if w.get("what") else None,
                            cards.row(*links) if links else None, banner_name="welcome"),
            cards.container(cards.title("Rules", "Short and simple. Please read them once."),
                            cards.text(rules),
                            cards.small("Breaking the rules can mean a strike, a timeout or a ban."), banner_name="rules"),
            cards.container(cards.title("Verify", "Link your Roblox account so everyone knows who you are in game."),
                            cards.text("**You get:** the **Traveler** role · your Roblox name as your nickname · "
                                       "your **/profile** card · the right to apply for staff"),
                            cards.row(VerifyButton(), HelpButton()),
                            cards.divider(),
                            *menus,
                            cards.small("Pick what pings you and what you play on. Change it any time."),
                            banner_name="verify"))


# Role menus under the verify panel in rules-and-verify. "pings" lets you pick several, "platform" one.
ROLE_GROUPS = {"pings": ("ping_roles", "Choose what pings you", True),
               "platform": ("platform_roles", "What do you play on?", False)}


class RoleGroupSelect(discord.ui.Select):
    def __init__(self, group: str):
        key, placeholder, multi = ROLE_GROUPS[group]
        self.group, self.items = group, cfg().get(key, [])
        opts = [discord.SelectOption(label=p["label"], description=p.get("description"), value=p["role"])
                for p in self.items]
        super().__init__(placeholder=placeholder, min_values=0, max_values=len(opts) if multi else 1,
                         options=opts, custom_id=f"asbot:roles:{group}")

    async def callback(self, interaction: discord.Interaction):
        member, chosen = interaction.user, set(self.values)
        add, remove = [], []
        for p in self.items:
            r = role(member.guild, p["role"])
            if r is None:
                continue
            if p["role"] in chosen and r not in member.roles:
                add.append(r)
            elif p["role"] not in chosen and r in member.roles:
                remove.append(r)
        await interaction.response.defer(ephemeral=True)
        try:
            if add:
                await member.add_roles(*add, reason="roles panel")
            if remove:
                await member.remove_roles(*remove, reason="roles panel")
        except discord.Forbidden:
            await log_staff(member.guild, "Roles panel: my role is below a menu role. Move it up.")
            return await interaction.followup.send("I can't give that role right now. Staff have been told.",
                                                   ephemeral=True)
        now = [p["label"] for p in self.items if p["role"] in chosen]
        if self.group == "pings":
            text = ("You'll get pings for: " + ", ".join(now)) if now else "You won't get any pings."
        else:
            text = f"Platform set to {now[0]}." if now else "Platform cleared."
        await interaction.followup.send(text, ephemeral=True)


class Verify(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        bot.add_view(WelcomeCard())
        bot.add_view(CheckView())
        bot.add_dynamic_items(LinkButton)

    @commands.Cog.listener()
    async def on_ready(self):
        guild = self.bot.get_guild(self.bot.guild_id)
        if guild is None:
            return
        await cards.post_card("welcome", channel(guild, "welcome"), WelcomeCard(guild),
                              banners=CARD_BANNERS)
        await drop_panel(guild, "roles")   # roles used to be a second message; now part of the welcome one

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member):
        if member.guild.id != main_guild_id():
            return
        link = db.one("SELECT * FROM links WHERE discord_id=?", member.id)
        if link:   # rejoined: verified again straight away
            await apply_verified(member, link["roblox_id"], link["roblox_name"])

    # joins, leaves, bans and timeouts are logged in modlog.py / auditlog.py


async def setup(bot):
    await bot.add_cog(Verify(bot))
