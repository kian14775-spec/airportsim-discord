"""Staff HQ step 10: Missions (My Desk -> Missions, count on the duty board) and the Media desk (weekly brief + submit
form in the media-desk forum). Rules: asbot/missions.py. Everything waits for the `crew_work` launch switch.

- Every 15 min: missions from real gaps, unclaimed ones whose gap is gone close, claims older than 48 h with no proof
  go back on the board (the person gets a DM).
- Proof -> a card in the team's -leads channel; anyone above the person approves (Miles + an active day) or sends it
  back with a reason (fresh 48 h).
- Monday 06:00 UTC: the Media brief (the week's dev-logs + what to clip) as the pinned post in media-desk, clip
  missions for Media, and the quiet-week flags for the week that ended.
"""
from __future__ import annotations

import discord
from discord.ext import commands, tasks

from .. import crew, db, missions as ms, points, ui
from ..core import channel, guarded, log, switch
from . import hq as hqmod

NONE = discord.AllowedMentions.none()
USERS = discord.AllowedMentions(users=True)
BRIEF_HOUR = 6   # UTC, Monday


def team_name(team: str | None) -> str:
    return hqmod.teams().get(team or "", team or "")


def is_on() -> bool:
    return switch("crew_work")


def week_no(week: str) -> int:
    return int(week.split("-W")[1])


# ---------------------------------------------------------------- views
class ProofModal(discord.ui.Modal, title="Send proof"):
    proof = discord.ui.TextInput(label="Link or a short line about what you did", style=discord.TextStyle.paragraph,
                                 max_length=500)

    def __init__(self, cog: "Missions", mid: int):
        super().__init__()
        self.cog, self.mid = cog, mid

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)
        await interaction.followup.send(await self.cog.proof(interaction.user, self.mid, str(self.proof)),
                                        ephemeral=True)


class ReasonModal(discord.ui.Modal, title="Send it back"):
    reason = discord.ui.TextInput(label="What's missing? They see this.", style=discord.TextStyle.paragraph,
                                  max_length=300)

    def __init__(self, cog: "Missions", what: str, rid: int):
        super().__init__()
        self.cog, self.what, self.rid = cog, what, rid

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)
        if self.what == "mission":
            out = await self.cog.decide(interaction.user, self.rid, False, str(self.reason))
        else:
            out = await self.cog.media_decide(interaction.user, self.rid, False, str(self.reason))
        await interaction.followup.send(out, ephemeral=True)


class SubmitModal(discord.ui.Modal, title="Submit a clip or post"):
    link = discord.ui.TextInput(label="Link (YouTube, TikTok, X, Instagram...)", max_length=300)
    note = discord.ui.TextInput(label="One line about it (optional)", required=False, max_length=300)

    def __init__(self, cog: "Missions"):
        super().__init__()
        self.cog = cog

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)
        await interaction.followup.send(await self.cog.media_submit(interaction.user, str(self.link), str(self.note)),
                                        ephemeral=True)


class MissionButton(discord.ui.DynamicItem[discord.ui.Button], template=r"asbot:mission:(?P<act>ok|no):(?P<mid>\d+)"):
    def __init__(self, act: str, mid: int):
        label, style = ("Approve", discord.ButtonStyle.success) if act == "ok" else ("Send it back", discord.ButtonStyle.secondary)
        super().__init__(discord.ui.Button(label=label, style=style, custom_id=f"asbot:mission:{act}:{mid}"))
        self.act, self.mid = act, mid

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["act"], int(match["mid"]))

    async def callback(self, interaction: discord.Interaction):
        cog: Missions = interaction.client.get_cog("Missions")
        m = ms.get(self.mid)
        if m is None or not cog.may_approve(interaction.user.id, m["claimed_by"]):
            return await interaction.response.send_message("Only someone above them can check this (never themselves).",
                                                           ephemeral=True)
        if self.act == "no":
            return await interaction.response.send_modal(ReasonModal(cog, "mission", self.mid))
        await interaction.response.defer(ephemeral=True, thinking=True)
        await interaction.followup.send(await cog.decide(interaction.user, self.mid, True), ephemeral=True)


class MediaButton(discord.ui.DynamicItem[discord.ui.Button], template=r"asbot:media:(?P<act>submit|ok|no):(?P<rid>\d+)"):
    def __init__(self, act: str, rid: int = 0):
        label, style = {"submit": ("Submit content", discord.ButtonStyle.primary),
                        "ok": ("Approve + post", discord.ButtonStyle.success),
                        "no": ("Not this one", discord.ButtonStyle.secondary)}[act]
        super().__init__(discord.ui.Button(label=label, style=style, custom_id=f"asbot:media:{act}:{rid}"))
        self.act, self.rid = act, rid

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["act"], int(match["rid"]))

    async def callback(self, interaction: discord.Interaction):
        cog: Missions = interaction.client.get_cog("Missions")
        if self.act == "submit":
            s = crew.get(interaction.user.id)
            if not (s and s.status == "active" and s.team == "media"):
                return await interaction.response.send_message("The Content desk is for the Content Team.", ephemeral=True)
            return await interaction.response.send_modal(SubmitModal(cog))
        r = ms.media(self.rid)
        if r is None or not cog.may_approve(interaction.user.id, r["user_id"]):
            return await interaction.response.send_message("Only someone above them can check this (never themselves).",
                                                           ephemeral=True)
        if self.act == "no":
            return await interaction.response.send_modal(ReasonModal(cog, "media", self.rid))
        await interaction.response.defer(ephemeral=True, thinking=True)
        await interaction.followup.send(await cog.media_decide(interaction.user, self.rid, True), ephemeral=True)


class MissionsView(discord.ui.View):
    """My Desk -> Missions (only the person sees it)."""

    def __init__(self, cog: "Missions", uid: int):
        super().__init__(timeout=600)
        self.cog, self.uid = cog, uid
        s = crew.get(uid)
        board = ms.open_for(s.team if s else None)[:25]
        mine = ms.mine(uid)
        if board:
            pick = discord.ui.Select(placeholder="Claim a mission", options=[
                discord.SelectOption(label=m["title"][:100], value=str(m["id"]), description=f"{m['pts']} Miles")
                for m in board])
            pick.callback = self.claim
            self.add_item(pick)
        if mine:
            opts = [discord.SelectOption(label=m["title"][:100], value=str(m["id"]),
                                         description="Waiting for a check" if m["status"] == "proof" else "Send proof")
                    for m in mine]
            proof = discord.ui.Select(placeholder="Send proof for...", options=opts)
            proof.callback = self.proof
            self.add_item(proof)
            back = discord.ui.Select(placeholder="Give a mission back", options=opts)
            back.callback = self.give_back
            self.add_item(back)

    async def claim(self, interaction: discord.Interaction):
        mid = int(interaction.data["values"][0])
        await interaction.response.send_message(await self.cog.claim(interaction.user, mid), ephemeral=True)

    async def proof(self, interaction: discord.Interaction):
        mid = int(interaction.data["values"][0])
        m = ms.get(mid)
        if m is None or m["claimed_by"] != interaction.user.id or m["status"] != "claimed":
            return await interaction.response.send_message("That one is already waiting for a check.", ephemeral=True)
        await interaction.response.send_modal(ProofModal(self.cog, mid))

    async def give_back(self, interaction: discord.Interaction):
        mid = int(interaction.data["values"][0])
        err = ms.drop(mid, interaction.user.id)
        self.cog.dirty()
        await interaction.response.send_message(err or "Given back. It's on the board again.", ephemeral=True)


# ---------------------------------------------------------------- cog
class Missions(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        ms.tables()
        bot.add_dynamic_items(MissionButton, MediaButton)
        self.devlogs: list[tuple[int, str, str]] = []
        self.devlogs_at = 0.0
        self.loop.start()

    def cog_unload(self):
        self.loop.cancel()

    def hq(self) -> discord.Guild | None:
        gid = hqmod.conf().get("guild_id")
        return self.bot.get_guild(int(gid)) if gid else None

    def main(self) -> discord.Guild | None:
        return self.bot.get_guild(self.bot.guild_id)

    async def dm(self, uid: int, **kw):
        c = self.bot.get_cog("HQ")
        return await c.dm(uid, **kw) if c else None

    def dirty(self) -> None:
        d = self.bot.get_cog("Desk")
        if d:
            d.mark_board()

    def may_approve(self, actor: int, uid: int | None) -> bool:
        return bool(uid) and ms.may_approve(actor, uid, crew.all_seats(), hqmod.director(), hqmod.founders())

    # ---------- My Desk ----------
    def desk_card(self, uid: int) -> discord.Embed:
        s = crew.get(uid)
        board, mine = ms.open_for(s.team if s else None), ms.mine(uid)
        lines = []
        for m in mine:
            state = "Your proof is in. A lead checks it." if m["status"] == "proof" else \
                f"Send your proof <t:{int(m['claimed_at'] + ms.settings()['claim_hours'] * 3600)}:R> at the latest."
            lines.append(f"**{m['title']}**\nWorth **{m['pts']}** Miles. {state}\n{ms.howto(m)}")
        fields = [("Yours", "\n\n".join(lines)[:1024] or "None yet. Claim one below.", False)]
        open_lines = [f"- {m['title']} (**{m['pts']}** Miles)" + (f" {ln}" if (ln := ms.link_of(m)) else "") for m in board[:10]]
        if len(board) > 10:
            open_lines.append(f"…and {len(board) - 10} more")
        fields.append((f"Open for {team_name(s.team if s else None)} ({len(board)})",
                       "\n".join(open_lines) or "Nothing open right now. The bot adds missions when it finds a gap.", False))
        return ui.card("Missions", "Missions are small jobs the bot found. Pick one in the **Claim a mission** menu "
                       "and do it. Then send proof in the **Send proof for...** menu. A manager checks it. If it is "
                       "good, you get Miles (points) and the day counts as worked. You have "
                       f"**{ms.settings()['claim_hours']}** hours after you claim.", fields=fields, tone="brand")

    async def show(self, it: discord.Interaction) -> None:
        if not is_on():
            return await it.response.send_message("Missions start on launch day.", ephemeral=True)
        await it.response.send_message(embed=self.desk_card(it.user.id), view=MissionsView(self, it.user.id), ephemeral=True)

    async def claim(self, user: discord.abc.User, mid: int) -> str:
        err = ms.claim(mid, user.id)
        if err:
            return err
        self.dirty()
        m = ms.get(mid)
        return (f"It's yours for **{ms.settings()['claim_hours']}** hours: **{m['title']}**\n{ms.howto(m)}\n\n"
                + hqmod.hq_links("To find it again: open My Desk in {#duty_board}, press **Missions**, then **Yours**.\n"
                                 "Done? Send your proof from there."))

    async def proof(self, user: discord.abc.User, mid: int, text: str) -> str:
        err = ms.send_proof(mid, user.id, text)
        if err:
            return err
        await self.post_check(mid)
        return "Sent. Someone above you checks it, and you get a DM with the answer."

    def check_card(self, m, final: str | None = None) -> discord.Embed:
        body = ui.kv(("Who", hqmod.who(m["claimed_by"], crew.all_seats())), ("Mission", m["title"]),
                     ("Proof", m["proof"] or "-"))
        if m["link"]:
            body += f"\nWhere: {m['link']}"
        if final:
            body += f"\n\n{final}"
        return ui.card("Mission to check" if not final else "Mission checked", body,
                       tone="wait" if not final else ("good" if final.startswith("Approved") else "quiet"))

    async def post_check(self, mid: int) -> None:
        m = ms.get(mid)
        g = self.hq()
        ch = channel(g, f"{m['team']}_leads") if g else None
        boss = crew.manager(m["claimed_by"], crew.all_seats(), hqmod.director(), hqmod.founders())
        view = discord.ui.View(timeout=None)
        view.add_item(MissionButton("ok", mid))
        view.add_item(MissionButton("no", mid))
        if ch is None:
            if boss:
                await self.dm(boss, embed=self.check_card(m), view=view)
            return
        try:
            msg = await ch.send(f"<@{boss}>" if boss else None, embed=self.check_card(m), view=view, allowed_mentions=USERS)
            ms.set_card(mid, ch.id, msg.id)
        except discord.HTTPException as e:
            log.warning("mission %s card: %s", mid, e)

    async def close_card(self, m, final: str) -> None:
        if not (m["card_ch"] and m["card_id"]):
            return
        ch = self.bot.get_channel(m["card_ch"])
        if ch is None:
            return
        try:
            await ch.get_partial_message(m["card_id"]).edit(embed=self.check_card(m, final), view=None)
        except discord.HTTPException:
            pass

    async def decide(self, actor: discord.abc.User, mid: int, ok: bool, reason: str = "") -> str:
        m = ms.get(mid)
        if m is None or not self.may_approve(actor.id, m["claimed_by"]):
            return "Only someone above them can check this (never themselves)."
        err = ms.decide(mid, actor.id, ok, reason)
        if err:
            return err
        uid = m["claimed_by"]
        crew.work(actor.id, "mission_checked", f"mission_check:{mid}")
        if ok:
            user = self.bot.get_user(uid) or discord.Object(uid)
            got = points.award(user, "mission", f"mission:{mid}", pts=m["pts"], note=m["title"][:80], by_id=actor.id,
                               dept=m["team"])
            crew.work(uid, "mission", f"mission:{mid}")
            await self.close_card(m, f"Approved by <@{actor.id}>.")
            await self.dm(uid, embed=ui.card("Mission approved", f"**{m['title']}**\n+{got} Miles and an active day.",
                                             tone="good"))
            self.dirty()
            return "Approved. They got the Miles and a DM."
        await self.close_card(m, f"↩ Sent back by <@{actor.id}>: {reason}")
        await self.dm(uid, embed=ui.card("Mission sent back", f"**{m['title']}**\n{reason}\n\nYou have **{ms.settings()['claim_hours']}** more hours.\n"
                                         + hqmod.hq_links("Send new proof: open My Desk in {#duty_board} and press "
                                                          "**Missions**."), tone="wait"))
        return "Sent back. They got your reason by DM."

    # ---------- Media desk ----------
    def forum(self) -> discord.ForumChannel | None:
        g = self.hq()
        f = channel(g, "media_desk") if g else None
        return f if isinstance(f, discord.ForumChannel) else None

    @staticmethod
    def tags(forum: discord.ForumChannel, *names: str) -> list[discord.ForumTag]:
        return [t for t in forum.available_tags if t.name in names]

    def media_card(self, r, final: str | None = None) -> discord.Embed:
        body = ui.kv(("Who", hqmod.who(r["user_id"], crew.all_seats())), ("Where", ms.PLATFORMS.get(r["platform"], "Other")),
                     ("Link", r["link"]))
        if r["note"]:
            body += f"\n> {r['note']}"
        if final:
            body += f"\n\n{final}"
        else:
            body += ("\n\nA Supervisor (or anyone above them) approves it.\nThen the bot posts it in "
                     f"{hqmod.main_link('socials', 'socials')} in the main server.")
        return ui.card("Clip / post to check" if not final else "Checked", body,
                       tone="wait" if not final else ("good" if final.startswith("Approved") else "quiet"))

    async def media_submit(self, user: discord.abc.User, link: str, note: str) -> str:
        if not is_on():
            return "The Content desk opens on launch day."
        rid, err = ms.submit(user.id, link, note)
        if err:
            return err
        forum = self.forum()
        r = ms.media(rid)
        if forum is None:
            return "Saved, but the media-desk forum is missing. Tell Kian."
        boss = crew.manager(user.id, crew.all_seats(), hqmod.director(), hqmod.founders())
        view = discord.ui.View(timeout=None)
        view.add_item(MediaButton("ok", rid))
        view.add_item(MediaButton("no", rid))
        name = getattr(user, "display_name", str(user.id))
        try:
            made = await forum.create_thread(name=f"{ms.PLATFORMS.get(r['platform'], 'Post')} · {name}"[:100],
                                             content=(f"<@{boss}>" if boss else None), embed=self.media_card(r), view=view,
                                             applied_tags=self.tags(forum, "Submitted"), allowed_mentions=USERS)
            ms.set_media_post(rid, made.thread.id, made.message.id)
        except discord.HTTPException as e:
            log.warning("media %s post: %s", rid, e)
            return "Saved, but I couldn't post it on the Content desk. Tell Kian."
        return f"Sent to the Content desk ({made.thread.mention}). It counts as an active day already."

    async def media_decide(self, actor: discord.abc.User, rid: int, ok: bool, reason: str = "") -> str:
        r = ms.media(rid)
        if r is None or not self.may_approve(actor.id, r["user_id"]):
            return "Only someone above them can check this (never themselves)."
        err = ms.media_decide(rid, actor.id, ok, reason)
        if err:
            return err
        crew.work(actor.id, "media_checked", f"media_check:{rid}")
        uid = r["user_id"]
        if ok:
            user = self.bot.get_user(uid) or discord.Object(uid)
            got = points.award(user, ms.media_kind(r["platform"]), f"media:{rid}", note=r["link"][:80], by_id=actor.id,
                               dept="media")
            posted = await self.to_socials(r)
            soc = hqmod.main_link("socials", "socials")
            final = f"Approved by <@{actor.id}>." + (f" Posted in {soc}." if posted else f" The bot could not post it in {soc}.")
            await self.media_close(r, final, "Posted" if posted else "Approved")
            await self.dm(uid, embed=ui.card("Your post was approved", f"{r['link']}\n+{got} Miles"
                                             + (f".\nIt is in {soc} now." if posted else "."), tone="good"))
            return "Approved" + (f" and posted in {soc}." if posted else f", but posting in {soc} failed.")
        await self.media_close(r, f"↩ Not used ({reason}) · <@{actor.id}>", None)
        await self.dm(uid, embed=ui.card("Not used this time", f"{r['link']}\n{reason}", tone="wait"))
        return "Done. They got your reason by DM."

    async def to_socials(self, r) -> bool:
        g = self.main()
        ch = channel(g, "socials") if g else None
        if ch is None:
            return False
        user = self.bot.get_user(r["user_id"])
        who = user.display_name if user else "our Content Team"
        try:
            msg = await ch.send(f"🎬 New from the Content Team ({who}):\n{r['link']}", allowed_mentions=NONE)
            if isinstance(ch, discord.TextChannel) and ch.is_news():
                try:
                    await msg.publish()
                except discord.HTTPException:
                    pass
            return True
        except discord.HTTPException as e:
            log.warning("socials post: %s", e)
            return False

    async def media_close(self, r, final: str, tag: str | None) -> None:
        r = ms.media(r["id"])
        forum = self.forum()
        th = forum.guild.get_thread(r["thread_id"]) if forum and r["thread_id"] else None
        if th is None:
            return
        try:
            await th.get_partial_message(r["card_id"]).edit(embed=self.media_card(r, final), view=None)
            await th.edit(applied_tags=self.tags(forum, tag) if tag else [], archived=tag is None, locked=tag is None)
        except discord.HTTPException as e:
            log.warning("media %s close: %s", r["id"], e)

    async def read_devlogs(self, since: float) -> list[tuple[int, str, str]]:
        g = self.main()
        ch = channel(g, "devlogs") if g else None
        out = []
        if ch is None:
            return out
        import datetime as dt
        try:
            async for m in ch.history(limit=50, after=dt.datetime.fromtimestamp(since, dt.timezone.utc), oldest_first=False):
                line = next((x.strip("#*_ >") for x in (m.content or "").splitlines() if x.strip("#*_ >")), "")
                if not line and m.embeds:
                    line = m.embeds[0].title or ""
                if line:
                    out.append((m.id, line[:80], m.jump_url))
        except discord.HTTPException as e:
            log.warning("dev-logs read: %s", e)
        return out

    def brief_view(self, week: str, logs: list[tuple[int, str, str]], quiet: list[str]) -> discord.ui.LayoutView:
        from .. import cards
        shipped = "\n".join(f"· [{line}]({url})" for _, line, url in logs[:8]) or "No dev-logs this week."
        ideas = ("\n".join(f"· Clip: {line}" for _, line, _ in logs[:3]) if logs else
                 "· Your best landing or takeoff\n· A 20-second tour of one job\n· Screenshot of the week")
        parts = [cards.title(f"Content brief · week {week_no(week)}", "What shipped, and what to make this week."),
                 cards.divider(), cards.section("What shipped", shipped), cards.section("What to clip", ideas)]
        if "media" in quiet:
            parts.append(cards.small("Last week was quiet, so the bar was 2 days instead of 3."))
        from .desk import HelpButton
        parts += [cards.divider(), cards.row(MediaButton("submit"), HelpButton("hb_content")),
                  cards.small("Send the link when it's live.\nA Supervisor approves it. Then the bot posts it in "
                              f"{hqmod.main_link('socials', 'socials')}.")]
        return cards.CardView(cards.container(*parts))

    async def post_brief(self, week: str, logs, quiet: list[str]) -> bool:
        forum = self.forum()
        if forum is None:
            return False
        old = db.kv_get("media_brief_thread")
        try:
            made = await forum.create_thread(name=f"Content brief · week {week_no(week)}", view=self.brief_view(week, logs, quiet),
                                             applied_tags=self.tags(forum, "Brief"), allowed_mentions=NONE)
        except discord.HTTPException as e:
            log.warning("media brief: %s", e)
            return False
        if old:
            th = forum.guild.get_thread(int(old))
            try:
                if th is None:
                    th = await self.bot.fetch_channel(int(old))
                await th.edit(pinned=False, archived=True)
            except discord.HTTPException:
                pass
        try:
            await made.thread.edit(pinned=True)
        except discord.HTTPException as e:
            log.warning("brief pin: %s", e)
        db.kv_set("media_brief_thread", made.thread.id)
        return True

    # ---------- the loop ----------
    @tasks.loop(minutes=15)
    @guarded
    async def loop(self):
        if not is_on():
            return
        t = db.now()
        wk = crew.this_week(t)
        a, _ = crew.week_bounds(wk)
        if db.kv_get("missions_week") != wk and t >= a + BRIEF_HOUR * 3600:
            await self.monday(wk, t)
        if t - self.devlogs_at >= 3600:   # new dev-logs mid-week become clip missions within the hour
            self.devlogs, self.devlogs_at = await self.read_devlogs(a - 7 * 86400), t
        made, closed = ms.sync(ms.gaps(t) + ms.clip_gaps(self.devlogs), t)
        for r in ms.stale_claims(t):
            await self.dm(r["claimed_by"], embed=ui.card("Mission back on the board", f"**{r['title']}**\nNo proof after "
                                                         "48 h, so someone else can take it now. No problem.", tone="wait"))
            closed.append(r["id"])
        if made or closed:
            self.dirty()

    async def monday(self, wk: str, t: float) -> None:
        """Once a week: quiet flags for last week, the Media brief, clip missions."""
        last = crew.prev_weeks(wk, 1)[0]
        la, lb = crew.week_bounds(last)
        last_logs = await self.read_devlogs(la)
        n_last = sum(1 for mid, _, _ in last_logs if discord.utils.snowflake_time(mid).timestamp() < lb)
        counts = {team: ms.incoming(team, la, lb, n_last) for team in hqmod.teams()}
        quiet = ms.mark_quiet(last, counts)
        self.devlogs, self.devlogs_at = last_logs, t
        if await self.post_brief(wk, self.devlogs, quiet):
            db.kv_set("missions_week", wk)
            log.info("monday %s: quiet %s, brief posted, %d dev-logs", wk, quiet, len(self.devlogs))

    @loop.before_loop
    async def _ready(self):
        await self.bot.wait_until_ready()


async def setup(bot):
    gid = hqmod.conf().get("guild_id")
    if gid:
        await bot.add_cog(Missions(bot), guilds=[discord.Object(int(gid))])
