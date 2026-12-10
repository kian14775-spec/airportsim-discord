"""Staff HQ texts: the start-here card, the Crew Agreement and one guide per channel (handbook: asbot/handbook.py).
Words live in config/hq_guide.yaml; the Discord side is cogs/hqguide.py. `{#key}` in a text = a clickable
link to that HQ channel (its layout key), so renames never break a text."""
from __future__ import annotations

import re

import yaml

from . import cards, cmdlinks
from .layout import sync
from .paths import ROOT

PATH = ROOT / "config" / "hq_guide.yaml"
_cache: tuple[float, dict] | None = None
LINK = re.compile(r"\{#(\w+)\}")


def data() -> dict:
    """The guide texts, re-read when the file changes."""
    global _cache
    m = PATH.stat().st_mtime
    if _cache is None or _cache[0] != m:
        with open(PATH, encoding="utf-8") as f:
            _cache = (m, yaml.safe_load(f) or {})
    return _cache[1]


def links(text: str, guild_id: int | None, cmds: bool = True) -> str:
    """{#key} -> <#channel id>; an unknown key becomes a plain #name so a text never shows braces.
    A backticked slash command becomes a command link when that server has the command (asbot/cmdlinks.py).
    `cmds=False` for a text that is read in a DM: a server's command can not be used there."""
    def one(m: re.Match) -> str:
        cid = sync.channel_id(guild_id, m[1]) if guild_id else None
        return f"<#{cid}>" if cid else "#" + m[1].replace("_", "-")
    out = LINK.sub(one, text or "")
    return cmdlinks.link(out, guild_id) if cmds else out


def guide(key: str) -> dict | None:
    return (data().get("guides") or {}).get(key)


# ---------- card parts ----------
def guide_text(key: str, guild_id: int | None) -> str | None:
    """The 3 short lines (v4 text diet): what it's for, then Who and You as bullets."""
    g = guide(key)
    if not g:
        return None
    return links(f"{g['what']}\n- **Who:** {g['who']}\n- **You:** {g['todo']}", guild_id)


def guide_parts(key: str, guild_id: int | None) -> list:
    g = guide(key)
    if not g:
        return []
    return [cards.title(g.get("title", "About this channel")), cards.text(guide_text(key, guild_id)),
            cards.small(links("The whole picture: {#handbook}", guild_id))]


def guide_section(key: str, guild_id: int | None) -> list:
    """The guide as one headed section, for boards that carry their own guide (Control Tower, Dev Desk)."""
    g = guide(key)
    return [cards.section(g.get("title", "About this channel"), guide_text(key, guild_id))] if g else []


def agreement_parts(guild_id: int | None) -> list:
    ag = data().get("agreement") or {}
    parts = [cards.title(ag.get("title", "Crew Agreement"), ag.get("intro")), cards.divider()]
    for head, body in ag.get("sections") or []:
        parts.append(cards.section(head, links(body, guild_id)))
    return parts


def agreement_done(guild_id: int | None) -> str:
    return links((data().get("agreement") or {}).get("done", "Thanks! Your channels are open."), guild_id)


def thread_url(guild_id: int, thread_id: int) -> str:
    return f"https://discord.com/channels/{guild_id}/{thread_id}"
