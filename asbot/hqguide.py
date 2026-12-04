"""Staff HQ v2 texts: the welcome card, the Crew Agreement, the handbook pages and one guide per channel.
Words live in config/hq_guide.yaml; the Discord side is cogs/hqguide.py. `{#key}` in a text = a clickable
link to that HQ channel (its layout key), so renames never break a text."""
from __future__ import annotations

import re

import yaml

from . import cards, hqart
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


def links(text: str, guild_id: int | None) -> str:
    """{#key} -> <#channel id>; an unknown key becomes a plain #name so a text never shows braces."""
    def one(m: re.Match) -> str:
        cid = sync.channel_id(guild_id, m[1]) if guild_id else None
        return f"<#{cid}>" if cid else "#" + m[1].replace("_", "-")
    return LINK.sub(one, text or "")


def pages() -> list[dict]:
    return list(data().get("handbook") or [])


def page(key: str) -> dict | None:
    return next((p for p in pages() if p["key"] == key), None)


def guide(key: str) -> dict | None:
    return (data().get("guides") or {}).get(key)


# ---------- sign strips (rendered next to the banners so cards.post_card can attach them) ----------
def sign_name(key: str) -> str:
    return f"sign_{key}"


def make_sign(key: str, code: str, title: str, right: str = "") -> str:
    """Render (only when it changed) and return the banner name to pass to post_card / forum_card."""
    return cards.art(sign_name(key), hqart.sign(code, title, right))


def page_sign(i: int, p: dict) -> str:
    return make_sign(f"hb_{p['key']}", f"{i + 1:02d}", p["title"], p.get("tag", "").upper())


# ---------- card parts ----------
def guide_text(key: str, guild_id: int | None) -> str | None:
    """The 3-line "about this channel" body: what it's for, who uses it, what you do here."""
    g = guide(key)
    if not g:
        return None
    return links(f"**What it's for:** {g['what']}\n**Who uses it:** {g['who']}\n**What you do here:** {g['todo']}",
                 guild_id)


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


def page_parts(p: dict, guild_id: int | None, n: int, total: int) -> list:
    parts = [cards.title(p["title"], p.get("preview")), cards.divider()]
    for head, body in p.get("sections") or []:
        parts.append(cards.section(head, links(body, guild_id)))
    parts += [cards.divider(), cards.small(f"Staff handbook · page {n} of {total} · " + links("{#handbook}", guild_id))]
    return parts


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
