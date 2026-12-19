"""The other Staff HQ texts: the card in #start-here, the Staff Agreement, jobs and powers per rank, the few guide cards.
Words live in config/hq_guide.yaml (the handbook: asbot/handbook.py); the Discord side is cogs/hqguide.py. `{#key}` in a
text = a clickable link to that Staff HQ channel (its layout key), so renames never break a text."""
from __future__ import annotations

import re

import yaml

from . import cards, cmdlinks
from .layout import sync
from .paths import ROOT

PATH = ROOT / "config" / "hq_guide.yaml"
_cache: tuple[float, dict] | None = None
LINK = re.compile(r"\{#(\w+)\}")
# a channel that isn't there (yet): its real name, not its key
NAMES = {"duty_board": "dashboard", "crew_room": "staff-chat", "crew_notices": "staff-news", "help_desk": "tickets",
         "reports": "player-reports", "qa_bugs": "bug-reports", "management": "leadership", "control_tower": "safety-desk",
         "ops_log": "staff-actions", "member_log": "chat-log", "feedback": "ideas"}


def data() -> dict:
    """The guide texts, re-read when the file changes."""
    global _cache
    m = PATH.stat().st_mtime
    if _cache is None or _cache[0] != m:
        with open(PATH, encoding="utf-8") as f:
            _cache = (m, yaml.safe_load(f) or {})
    return _cache[1]


def links(text: str, guild_id: int | None, cmds: bool = True) -> str:
    """{#key} -> <#channel id>; a channel that isn't there becomes a plain #name so a text never shows braces.
    A backticked slash command becomes a command link when that server has the command (asbot/cmdlinks.py).
    `cmds=False` for a text that is read in a DM: a server's command can not be used there."""
    def one(m: re.Match) -> str:
        cid = sync.channel_id(guild_id, m[1]) if guild_id else None
        return f"<#{cid}>" if cid else "#" + NAMES.get(m[1], m[1].replace("_", "-"))
    out = LINK.sub(one, text or "")
    return cmdlinks.link(out, guild_id) if cmds else out


def guide(key: str) -> dict | None:
    return (data().get("guides") or {}).get(key)


def guide_text(key: str, guild_id: int | None) -> str:
    g = guide(key)
    return links(g.get("text", ""), guild_id) if g else ""


def guide_section(key: str, guild_id: int | None) -> list:
    """The guide as one headed part, for a board that carries its own guide."""
    g = guide(key)
    return [cards.section(g.get("title", "About this channel"), guide_text(key, guild_id))] if g else []


