"""Job `bug_export` (read-only): everything the live bot knows about bugs, as one JSON file.

Why: closed tickets live only in the bot's database on Railway (the ticket post is deleted on close), so the Dev Desk
clean-up of 2026-12-11 could not read them any other way. The file goes into a private thread in #dev-desk that only
the bot is in (server admins can open it). Nothing is changed and nobody is pinged. `bug_export_cleanup` deletes
the thread again.
"""
from __future__ import annotations

import gzip
import io
import json
import logging

import discord

from .. import db
from ..core import channel

log = logging.getLogger("asbot")
TABLES = ("tickets", "ticket_messages", "dev_items", "qa_bugs", "qa_log", "qa_sessions")
KV = ("tcard:%", "ticket_dev:%", "ticket_qa:%", "dev_card:%", "tres:%")
KEY = "job:bug_export_thread"
BIG = 7_500_000


def collect() -> dict:
    """Every row of the bug tables and the ticket cards. Tables this bot never made are left out."""
    have = {r["name"] for r in db.q("SELECT name FROM sqlite_master WHERE type='table'")}
    out = {"at": db.now(), "tables": {}, "kv": {}}
    for t in TABLES:
        out["tables"][t] = [dict(r) for r in db.q(f"SELECT * FROM {t}")] if t in have else []
    for pat in KV:
        for r in db.q("SELECT key, value FROM kv WHERE key LIKE ?", pat):
            try:
                out["kv"][r["key"]] = json.loads(r["value"])
            except ValueError:
                out["kv"][r["key"]] = r["value"]
    return out


def pack(data: dict) -> tuple[bytes, str]:
    raw = json.dumps(data, ensure_ascii=False, default=str).encode("utf-8")
    if len(raw) > BIG:
        return gzip.compress(raw), "bug_export.json.gz"
    return raw, "bug_export.json"


def _desk(bot):
    hq = bot.get_cog("HQ")
    g = hq.hq() if hq else None
    return channel(g, "dev_desk") if g else None


async def _drop_old(bot) -> bool:
    tid = db.kv_get(KEY)
    if not tid:
        return False
    db.run("DELETE FROM kv WHERE key=?", KEY)
    try:
        th = bot.get_channel(int(tid)) or await bot.fetch_channel(int(tid))
        await th.delete()
        return True
    except discord.HTTPException as e:
        log.warning("bug export: old thread %s: %s", tid, e)
        return False


async def run(bot, plan: dict) -> list[str]:
    desk = _desk(bot)
    if desk is None:
        return ["bug_export: #dev-desk isn't there, nothing exported."]
    data = collect()
    raw, name = pack(data)
    await _drop_old(bot)
    try:
        th = await desk.create_thread(name="Bot export (the clean-up deletes this)",
                                      type=discord.ChannelType.private_thread, invitable=False)
        await th.send("Read-only export for the Dev Desk clean-up. The bot deletes this thread when it is done.",
                      file=discord.File(io.BytesIO(raw), name), allowed_mentions=discord.AllowedMentions.none())
    except discord.HTTPException as e:
        return [f"bug_export: couldn't post the file ({e})."]
    db.kv_set(KEY, th.id)
    n = {t: len(rows) for t, rows in data["tables"].items()}
    return [f"bug_export: {n['tickets']} tickets, {n['ticket_messages']} ticket messages, {n['dev_items']} dev items, "
            f"{n['qa_bugs']} QA bugs ({len(raw) // 1024} KB) in <#{th.id}>. Bot only. Nothing was changed."]


async def cleanup(bot, plan: dict) -> list[str]:
    return ["bug_export: the export thread is deleted." if await _drop_old(bot) else
            "bug_export: no export thread to delete."]
