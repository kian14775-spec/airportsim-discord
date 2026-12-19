"""Timed plans, Discord side (rules + file format: asbot/planner.py, the plans: config/planner.yaml).
Every minute: run each plan whose time has come, once. Seat steps go through HQ.set_seat / HQ.remove_seat as the
Director, so the Mentor, training, roles, records and the seat log behave exactly like a typed /seat command."""
from __future__ import annotations

import asyncio
import logging
import re

import discord
from discord.ext import commands, tasks

from .. import db, jobs, planner
from ..core import guarded
from . import hq as hqmod

log = logging.getLogger(__name__)


class Planner(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.loop.start()

    def cog_unload(self):
        self.loop.cancel()

    @tasks.loop(minutes=1)
    @guarded
    async def loop(self):
        hq = self.bot.get_cog("HQ")
        g = hq.hq() if hq else None
        if g is None or not g.chunked:   # seats need the full member list
            return
        for plan in planner.due(db.now()):
            planner.mark(plan["id"], ["started"])   # first: a crash half way must never repeat a seat change
            lines = await self.run(plan, hq, g)
            planner.mark(plan["id"], lines)
            text = f"Plan **{plan['id']}** ran by itself:\n" + "\n".join(f"- {x}" for x in lines)
            await hq.hq_log(text[:3900])

    @loop.before_loop
    async def _wait(self):
        await self.bot.wait_until_ready()

    async def run(self, plan: dict, hq, g: discord.Guild) -> list[str]:
        out: list[str] = []
        boss = (hqmod.director() or [self.bot.user.id])[0]
        reason = str(plan.get("reason") or f"plan {plan['id']}")
        for st in plan.get("seats") or []:
            try:
                if "remove" in st:
                    # force: skips the "who may remove whom" check (the Director's own seat: nobody may remove themselves)
                    out.append(await hq.remove_seat(boss, int(st["remove"]), reason, auto=bool(st.get("force")),
                                                    why=st.get("why", "mistake")))
                else:
                    m = g.get_member(int(st["set"]))
                    if m is None:
                        out.append(f"<@{st['set']}> isn't in Staff HQ: skipped.")
                        continue
                    out.append(await hq.set_seat(discord.Object(id=boss), m, st.get("team"), st["rank"], reason))
            except Exception as e:  # noqa: BLE001  (one bad step never stops the rest)
                log.exception("plan %s step %s", plan["id"], st)
                out.append(f"Step {st} failed: {type(e).__name__}")
        dev = self.bot.get_cog("DevDesk")
        for iid in plan.get("dev_back") or []:  # a dev item that is not for the developers goes back to the staff
            try:
                out.append(await dev.send_back(int(iid), boss) if dev else "The developers' desk is off.")
            except Exception as e:  # noqa: BLE001
                log.exception("plan %s dev_back %s", plan["id"], iid)
                out.append(f"Step dev_back {iid} failed: {type(e).__name__}")
        for name in plan.get("jobs") or []:     # one-off jobs (asbot/jobs/): each keeps its own progress
            try:
                out += await jobs.run(self.bot, str(name), plan)
            except Exception as e:  # noqa: BLE001
                log.exception("plan %s job %s", plan["id"], name)
                out.append(f"Job {name} failed: {type(e).__name__}: {str(e)[:150]}")
        sent = []
        for p in plan.get("posts") or []:
            ch = g.get_channel(int(p["channel"]))
            if ch is None:
                out.append(f"Channel {p['channel']} is gone: post skipped.")
                continue
            text = str(p["text"]).strip()
            users = [discord.Object(id=int(u)) for u in dict.fromkeys(re.findall(r"<@(\d+)>", text))]
            try:
                msg = await ch.send(text, allowed_mentions=discord.AllowedMentions(
                    users=users, roles=False, everyone=False))
                if p.get("pin"):
                    sent.append(msg)
                await asyncio.sleep(1)
            except discord.HTTPException as e:
                out.append(f"A post in <#{ch.id}> failed: {e}")
        for msg in reversed(sent):   # the pin list shows the newest pin first: pin backwards so it reads top-down
            try:
                await msg.pin(reason=reason)
                await asyncio.sleep(1)
            except discord.HTTPException as e:
                out.append(f"A pin failed: {e}")
        for ch in {m.channel.id: m.channel for m in sent}.values():   # "X pinned a message" notices are noise: take ours away again
            try:
                async for m in ch.history(limit=len(sent) * 2 + 10):
                    if m.type is discord.MessageType.pins_add and m.author.id == self.bot.user.id:
                        await m.delete()
            except discord.HTTPException as e:
                log.warning("plan %s pin notices: %s", plan["id"], e)
        if plan.get("posts"):
            out.append(f"{len(plan['posts'])} post(s) sent.")
        return out or ["Nothing to do."]


async def setup(bot):
    await bot.add_cog(Planner(bot))
