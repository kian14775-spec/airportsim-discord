"""Link a Roblox account with a star. It works for everybody: also while Roblox hasn't approved our sign-in (robloxauth.py),
and for accounts that Roblox doesn't let sign in anywhere else.

They type their Roblox name. The bot picks the page of an old Roblox game that has no star from them yet. They press the star
(Favorite) there, then **Done**. Only the owner of an account can do that, and everybody's stars are public, so the bot
needs no key, no password and no rights on the account. The pages are made by Roblox itself (config verify.stars), so
nobody wins anything by those stars. Tried for real on 2026-12-20: a new star shows up after about 5 seconds, newest first.

Also here: the code from our website (cogs/webauth.py). Who signed in there types it where the name goes.
"""
from __future__ import annotations

import asyncio
import logging
import re
import secrets
from urllib.parse import quote

import aiohttp

from . import db

log = logging.getLogger("asbot.starlink")

TTL = 30 * 60              # so long a page counts
CODE_TTL = 10 * 60
PAGES = 8                  # 50 stars a page: so far back the bot looks for an old star
STARS = "https://games.roblox.com/v2/users/{}/favorite/games?accessFilter=2&limit=50&sortOrder=Desc"

SCHEMA = """
CREATE TABLE IF NOT EXISTS star_links (discord_id INTEGER PRIMARY KEY, roblox_id INTEGER NOT NULL, roblox_name TEXT NOT NULL,
    place INTEGER NOT NULL, game INTEGER NOT NULL, title TEXT NOT NULL, put_on INTEGER NOT NULL, created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS web_codes (code TEXT PRIMARY KEY, roblox_id INTEGER NOT NULL, roblox_name TEXT NOT NULL,
    created REAL NOT NULL);
"""
_ready = False


def tables() -> None:
    global _ready
    if not _ready:
        db.conn().executescript(SCHEMA)
        _ready = True


def spots() -> list[dict]:
    """The pages the bot can pick: {place, game, name}. `game` is what Roblox calls the universe id."""
    from .core import cfg
    return list((cfg().get("verify") or {}).get("stars") or [])


def what(text: str) -> tuple[str, str] | None:
    """What somebody typed: ("code", "48219037"), ("id", "156") from the link of a profile, ("name", "builderman"), or None."""
    t = text.strip()
    if re.fullmatch(r"\d{4} ?[-\u2013] ?\d{4}", t):           # a Roblox name never has a dash
        return "code", re.sub(r"\D", "", t)
    m = re.search(r"roblox\.com/(?:[a-z-]{2,7}/)?users/(\d{1,15})\b", t, re.I)
    if m:
        return "id", m[1]
    t = t.lstrip("@").strip()
    return ("name", t) if re.fullmatch(r"[A-Za-z0-9_]{3,20}", t) else None


async def find(session, who: tuple[str, str]) -> dict | None | bool:
    """The Roblox account {id, name} of a ("name", ...) or ("id", ...). None = there is none, False = Roblox doesn't answer."""
    try:
        if who[0] == "id":
            async with session.get(f"https://users.roblox.com/v1/users/{who[1]}") as r:
                if r.status in (400, 404):
                    return None
                d = await r.json() if r.status == 200 else False
                if d and d.get("isBanned"):
                    return None
        else:
            async with session.post("https://users.roblox.com/v1/usernames/users",
                                    json={"usernames": [who[1]], "excludeBannedUsers": True}) as r:
                d = ((await r.json()).get("data") or [None])[0] if r.status == 200 else False
    except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as e:
        log.warning("a Roblox name: %s", type(e).__name__)
        return False
    return {"id": int(d["id"]), "name": str(d["name"])} if d else d


async def stars(session, roblox_id: int, pages: int = 1) -> list[int] | None:
    """The games this account put a star on, the newest first. None = Roblox doesn't answer."""
    out, cursor = [], ""
    for _ in range(pages):
        try:
            async with session.get(STARS.format(roblox_id) + (f"&cursor={quote(cursor)}" if cursor else "")) as r:
                if r.status != 200:
                    log.warning("stars of an account: Roblox said %s", r.status)
                    return None
                d = await r.json()
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as e:
            log.warning("stars of an account: %s", type(e).__name__)
            return None
        out += [int(g["id"]) for g in d.get("data") or []]
        cursor = d.get("nextPageCursor") or ""
        if not cursor:
            break
    return out


async def begin(session, discord_id: int, roblox_id: int, name: str, now: float):
    """Pick a page for this person. None = Roblox doesn't answer."""
    tables()
    have = await stars(session, roblox_id, PAGES)
    if have is None:
        return None
    db.run("DELETE FROM star_links WHERE created<?", now - TTL)
    # Somebody else says this account is theirs, right now? Then they get different pages: one star never counts for both.
    others = {r["game"] for r in db.q("SELECT game FROM star_links WHERE roblox_id=? AND discord_id!=?", roblox_id, discord_id)}
    free = [p for p in spots() if p["game"] not in have]
    pick = ([p for p in free if p["game"] not in others] or free or spots())[0]
    db.run("INSERT OR REPLACE INTO star_links VALUES(?, ?, ?, ?, ?, ?, ?, ?)", discord_id, roblox_id, name,
           pick["place"], pick["game"], pick["name"], int(bool(free)), now)        # stars on all of them: take one away
    return task(discord_id, now)


def task(discord_id: int, now: float):
    """The page this person is on, or None (never started, or too long ago)."""
    tables()
    r = db.one("SELECT * FROM star_links WHERE discord_id=?", discord_id)
    return r if r is not None and now - r["created"] <= TTL else None


def forget(discord_id: int) -> None:
    tables()
    db.run("DELETE FROM star_links WHERE discord_id=?", discord_id)


async def check(session, discord_id: int, now: float) -> str:
    """"yes", "no" (the star isn't there yet), "old" (start again) or "quiet" (Roblox doesn't answer)."""
    t = task(discord_id, now)
    if t is None:
        return "old"
    have = await stars(session, t["roblox_id"], 1 if t["put_on"] else PAGES)
    if have is None:
        return "quiet"
    return "yes" if (t["game"] in have) == bool(t["put_on"]) else "no"


# ---------------------------------------------------------------- the code from the website
def new_code(roblox_id: int, name: str, now: float) -> str:
    """Somebody signed in on our website: this code links that account, once. "4821-9037"."""
    tables()
    db.run("DELETE FROM web_codes WHERE created<? OR roblox_id=?", now - CODE_TTL, roblox_id)
    while True:
        code = f"{secrets.randbelow(10 ** 8):08d}"
        if db.one("SELECT 1 FROM web_codes WHERE code=?", code) is None:
            break
    db.run("INSERT INTO web_codes VALUES(?, ?, ?, ?)", code, roblox_id, name, now)
    return f"{code[:4]}-{code[4:]}"


def is_code(text: str) -> bool:
    """Eight digits without the dash: a code that is open right now? (Otherwise it is somebody's name.)"""
    tables()
    return db.one("SELECT 1 FROM web_codes WHERE code=?", text) is not None


def take_code(code: str, now: float) -> tuple[int, str] | None:
    """(Roblox id, name) of this code, used up. None = wrong, used or too old."""
    tables()
    r = db.one("SELECT * FROM web_codes WHERE code=?", code)
    if r is None:
        return None
    db.run("DELETE FROM web_codes WHERE code=?", code)
    return (r["roblox_id"], r["roblox_name"]) if now - r["created"] <= CODE_TTL else None
