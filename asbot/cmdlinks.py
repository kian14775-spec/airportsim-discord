"""Slash commands as something to click. A text says `/records` in backticks; in a server where the bot has that
command, Discord can show it as a real command link (press it and the command is ready to send).

bot.py tells this module the command ids right after it registers the commands (`learn`). `link` turns the
backticked names into links for one server and leaves everything else as it was: a command the server does not
have, a text shown before the bot is ready, or `//` (the staff-note prefix) stay plain."""
from __future__ import annotations

import re

IDS: dict[int, dict[str, int]] = {}                       # server id -> {command name: command id}
CMD = re.compile("`/([a-z][a-z0-9-]*)((?: [a-z][a-z0-9-]*){0,2})`")


def learn(guild_id: int, commands) -> None:
    """`commands` = what tree.sync() returned for that server."""
    IDS[int(guild_id)] = {c.name: c.id for c in commands or []}


def link(text: str, guild_id: int | None) -> str:
    known = IDS.get(int(guild_id)) if guild_id else None
    if not known or "`/" not in (text or ""):
        return text or ""

    def one(m: re.Match) -> str:
        cid = known.get(m[1])
        return f"</{m[1]}{m[2]}:{cid}>" if cid else m[0]
    return CMD.sub(one, text)
