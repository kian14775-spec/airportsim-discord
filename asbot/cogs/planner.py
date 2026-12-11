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
        for st in plan.get("training") or []:
            try:
                out.append(await self.train(st, boss))
            except Exception as e:  # noqa: BLE001
                log.exception("plan %s step %s", plan["id"], st)
                out.append(f"Step {st} failed: {type(e).__name__}")
        hiring = self.bot.get_cog("Hiring")
        for st in plan.get("apply") or []:      # the bot stands in for a tester who is away
            try:
                out.append(await hiring.stand_in_apply(int(st["user"]), st["team"]) if hiring else "Hiring is off.")
            except Exception as e:  # noqa: BLE001
                log.exception("plan %s step %s", plan["id"], st)
                out.append(f"Step {st} failed: {type(e).__name__}")
        dev = self.bot.get_cog("DevDesk")
        for iid in plan.get("dev_back") or []:  # a dev item that is not for the developers goes back to the staff
            try:
                out.append(await dev.send_back(int(iid), boss) if dev else "The Dev Desk is off.")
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


    async def train(self, st: dict, boss: int) -> str:
        """A Trainee whose buddy is away: start their training if it isn't on, and (checks / sign) do the buddy's or
        the Supervisor's part as the Director. The trainee's own part (ID, team guide, quiz) stays theirs."""
        from .. import crew, training as tr
        from .growth import train_card, train_view
        uid = int(st["user"])
        grow = self.bot.get_cog("Growth")
        s = crew.get(uid)
        if grow is None or s is None or s.status != "active" or s.rank != "trainee":
            return f"<@{uid}> isn't a Trainee: training step skipped."
        r, did = tr.get(uid), []
        if r is not None and r["state"] == "done":
            return f"<@{uid}> already finished training."
        if r is None or r["state"] != "on":
            await grow.start_training(uid, s.team)
            did.append("started")
        if st.get("checks"):
            n = 0
            for kind in ("shadow", "solo"):
                while tr.add_task(uid, kind, boss) is None:
                    n += 1
            for i in range(len(tr.steps_of(tr.get(uid)))):
                n += tr.tick_step(uid, i, boss) is None
            did.append(f"{n} buddy check(s) ticked")
        if st.get("sign") and not tr.get(uid)["signoff"]:
            err = tr.sign_off(uid, boss)
            did.append(f"sign-off not yet ({err})" if err else "signed off")
        await grow.after_check(uid)
        r = tr.get(uid)
        if r["state"] == "on":
            await grow.dm(uid, content="Your training is moving: the Director did the buddy's part, so you are not "
                                       "waiting on anyone for it. What is still open is below. You also find it "
                                       "on My Desk: press **Training**.", embed=train_card(r, True),
                          view=train_view(r, True))
        linked, tz = tr.id_parts(uid)
        half = " and ".join(w for w, ok in (("Roblox not linked with the bot", linked), ("time zone not set", tz)) if not ok)
        left = [tr.SHORT[k] + (f" ({half})" if k == "id" else "") for k, ok in tr.status(r).items() if not ok]
        return (f"Training <@{uid}>: {', '.join(did) or 'nothing to do'}. "
                + (f"Still open: {', '.join(left)}." if left else "All checks done."))


async def setup(bot):
    await bot.add_cog(Planner(bot))
