"""Staff HQ step 10: the Monday report roll-up (rules + wording: asbot/reports.py). Waits for the `crew_work` switch.

Crew report per Supervisor -> Head's team report -> Director's Monday brief. Each card has one "Add a note" button for
the person it's for; the next level is built when every note is in, or at the set hour anyway (nothing stalls).
"""
from __future__ import annotations

import discord
from discord.ext import commands, tasks

from .. import crew, db, reports as rp, ui
from ..core import channel, guarded, log, switch
from . import hq as hqmod

USERS = discord.AllowedMentions(users=True)


class NoteModal(discord.ui.Modal, title="Add your note"):
    note = discord.ui.TextInput(label="One line for the level above you", style=discord.TextStyle.paragraph,
                                max_length=500)

    def __init__(self, cog: "Reports", rid: int):
        super().__init__()
        self.cog, self.rid = cog, rid

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)
        await interaction.followup.send(await self.cog.add_note(interaction.user.id, self.rid, str(self.note)),
                                        ephemeral=True)


class NoteButton(discord.ui.DynamicItem[discord.ui.Button], template=r"asbot:report:note:(?P<rid>\d+)"):
    def __init__(self, rid: int):
        super().__init__(discord.ui.Button(label="Add a note", style=discord.ButtonStyle.primary,
                                           custom_id=f"asbot:report:note:{rid}"))
        self.rid = rid

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["rid"]))

    async def callback(self, interaction: discord.Interaction):
        cog: Reports = interaction.client.get_cog("Reports")
        r = rp.get(self.rid)
        if r is None or r["status"] != "waiting":
            return await interaction.response.send_message("This report already went to the next manager.",
                                                           ephemeral=True)
        if interaction.user.id not in cog.owners(r):
            return await interaction.response.send_message("Only the person this report is for can add the note.",
                                                           ephemeral=True)
        await interaction.response.send_modal(NoteModal(cog, self.rid))


class Reports(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        rp.tables()
        bot.add_dynamic_items(NoteButton)
        self.loop.start()

    def cog_unload(self):
        self.loop.cancel()

    def hq(self) -> discord.Guild | None:
        gid = hqmod.conf().get("guild_id")
        return self.bot.get_guild(int(gid)) if gid else None

    async def dm(self, uid: int, **kw):
        c = self.bot.get_cog("HQ")
        return await c.dm(uid, **kw) if c else None

    def owners(self, r) -> list[int]:
        if r["level"] == "team":
            return crew.heads_of(r["team"], crew.all_seats()) or [r["owner_id"]]
        return [r["owner_id"]]

    # ---------- cards ----------
    def card(self, r) -> discord.Embed:
        teams = hqmod.teams()
        name = teams.get(r["team"] or "", "")
        wk = int(r["week"].split("-W")[1])
        title = {"crew": f"Crew report · week {wk}", "team": f"{name} team report · week {wk}",
                 "brief": f"Monday brief · week {wk}"}[r["level"]]
        body = r["body"][:3690]      # room for the colour key below (an embed body holds 4096)
        if r["level"] != "brief":
            body += "\n\n-# Green = reached every weekly goal. Amber = one short. Red = more than that. Blue = on leave."
            if r["status"] == "waiting":
                body += ("\n-# You can press **Add a note** and write one line. It goes to the next manager together "
                         "with this report.")
            elif r["note"]:
                body += f"\n\n**Your note:** {r['note']}"
            if r["status"] == "rolled":
                body += "\n-# Sent to the next manager."
        return ui.card(title, body, tone="brand" if r["status"] == "waiting" else "quiet")

    def view(self, r) -> discord.ui.View | None:
        if r["status"] != "waiting" or r["level"] == "brief":
            return None
        v = discord.ui.View(timeout=None)
        v.add_item(NoteButton(r["id"]))
        return v

    async def post(self, rid: int, ch, ping: list[int]) -> None:
        r = rp.get(rid)
        if ch is None:
            return
        try:
            msg = await ch.send(" ".join(f"<@{u}>" for u in ping) or None, embed=self.card(r), view=self.view(r),
                                allowed_mentions=USERS)
            rp.set_msg(rid, ch.id, msg.id)
        except discord.HTTPException as e:
            log.warning("report %s post: %s", rid, e)

    async def refresh(self, rid: int) -> None:
        r = rp.get(rid)
        ch = self.bot.get_channel(r["ch"]) if r and r["ch"] else None
        if ch is None:
            return
        try:
            await ch.get_partial_message(r["msg"]).edit(embed=self.card(r), view=self.view(r))
        except discord.HTTPException:
            pass

    async def add_note(self, uid: int, rid: int, text: str) -> str:
        r = rp.get(rid)
        if r is None:
            return "This report is gone."
        err = rp.note(rid, uid, text, self.owners(r))
        if err:
            return err
        crew.work(uid, "report_note", f"report:{rid}")
        await self.refresh(rid)
        await self.step(db.now())
        return "Added. It goes to the next manager together with the report."

    # ---------- the roll-up ----------
    async def step(self, t: float) -> None:
        if not switch("crew_work"):
            return
        g = self.hq()
        if g is None:
            return
        wk = crew.this_week(t)
        last = crew.prev_weeks(wk, 1)[0]
        a, _ = crew.week_bounds(wk)
        seats, teams = crew.all_seats(), hqmod.teams()
        if not rp.stage(a, t, "crew_hour"):
            return
        if float(db.kv_get("hq:launched") or 0) >= a:   # launched this week: the first reports come next Monday
            return
        if db.kv_get("reports_crew") != last:
            db.kv_set("reports_crew", last)
            for s in sorted(seats.values(), key=lambda x: x.user_id):
                if s.status == "active" and s.rank == "supervisor" and s.team in teams and crew.crew_of(s.user_id, seats):
                    rid = rp.add(last, "crew", s.user_id, s.team, rp.crew_body(s.user_id, last, seats, teams), at=t)
                    if rid:
                        await self.post(rid, channel(g, f"{s.team}_leads"), [s.user_id])
        late = rp.stage(a, t, "team_hour")
        for team in teams:
            if rp.rows(last, "team", team):
                continue
            crew_rows = rp.rows(last, "crew", team)
            if not (late or rp.all_noted(crew_rows)):
                continue
            for r in crew_rows:
                rp.close(r["id"])
                await self.refresh(r["id"])
            heads = crew.heads_of(team, seats)
            body = rp.team_body(team, last, seats, teams, rp.rows(last, "crew", team))
            rid = rp.add(last, "team", heads[0] if heads else 0, team, body, status="waiting" if heads else "noted", at=t)
            if rid and heads:
                await self.post(rid, channel(g, f"{team}_leads"), heads)
        team_rows = {r["team"]: r for r in rp.rows(last, "team")}
        if rp.rows(last, "brief") or len(team_rows) < len(teams):
            return
        if not (rp.stage(a, t, "brief_hour") or rp.all_noted(list(team_rows.values()))):
            return
        for r in team_rows.values():
            rp.close(r["id"])
            await self.refresh(r["id"])
        rid = rp.add(last, "brief", 0, "", rp.brief_body(last, teams, {k: rp.get(v["id"]) for k, v in team_rows.items()},
                                                        seats), status="rolled", at=t)
        if not rid:
            return
        r = rp.get(rid)
        await self.post(rid, channel(g, "management"), [])
        for d in hqmod.director():
            await self.dm(d, embed=self.card(r))
        log.info("monday brief %s sent", last)

    @tasks.loop(minutes=10)
    @guarded
    async def loop(self):
        await self.step(db.now())

    @loop.before_loop
    async def _ready(self):
        await self.bot.wait_until_ready()


async def setup(bot):
    gid = hqmod.conf().get("guild_id")
    if gid:
        await bot.add_cog(Reports(bot), guilds=[discord.Object(int(gid))])
