"""Sign in with Roblox (Roblox's own OAuth 2.0, scopes openid + profile) - the 2-click way to link Roblox.

Link Roblox -> a private "Sign in with Roblox" button -> roblox.com asks "Allow?" -> Roblox sends the member back to
the bot's own web page (cogs/webauth.py, on Railway) -> the bot reads who they are -> linked, Traveler, nickname.
No codes to copy, no bio edits. Nothing here stores a Roblox token: the bot reads the user id + name once.

Needs (Creator Dashboard > OAuth 2.0 Apps, on an ID-verified Roblox account): an app with scopes `openid` +
`profile` and the redirect URL `<public url>/roblox/callback`, then the Railway variables ROBLOX_CLIENT_ID +
ROBLOX_CLIENT_SECRET (+ PUBLIC_URL, or Railway's own RAILWAY_PUBLIC_DOMAIN). PKCE is used on top of the secret.
Until Roblox reviews the app it is private = max 10 different people: config `verify.oauth_testers` (Discord ids)
see it; `verify.oauth: true` (after the review) = everyone. Roblox accounts under 13 can't use OAuth at all.
The old code-in-About way is gone: Roblox stopped showing About text to bots (August 2026), see cogs/verify.py.
"""
from __future__ import annotations

import base64
import hashlib
import logging
import os
import secrets
from urllib.parse import urlencode

from . import db

log = logging.getLogger("asbot.robloxauth")

AUTH_URL = "https://apis.roblox.com/oauth/v1/authorize"
TOKEN_URL = "https://apis.roblox.com/oauth/v1/token"
USERINFO_URL = "https://apis.roblox.com/oauth/v1/userinfo"
SCOPES = "openid profile"
TTL = 10 * 60          # a sign-in link works for 10 minutes, once
CALLBACK = "/roblox/callback"

SCHEMA = """CREATE TABLE IF NOT EXISTS oauth_pending (state TEXT PRIMARY KEY, discord_id INTEGER NOT NULL,
    verifier TEXT NOT NULL, created REAL NOT NULL)"""
_ready = False


def _tables() -> None:
    global _ready
    if not _ready:
        db.run(SCHEMA)
        _ready = True


def public_url() -> str:
    """https://... without a trailing slash, or '' when the bot has no public address yet."""
    url = (os.environ.get("PUBLIC_URL") or "").strip().rstrip("/")
    if not url and os.environ.get("RAILWAY_PUBLIC_DOMAIN"):
        url = "https://" + os.environ["RAILWAY_PUBLIC_DOMAIN"].strip().rstrip("/")
    return url


def redirect_uri() -> str:
    return public_url() + CALLBACK


def configured() -> bool:
    """Needs the app's client id + client secret + a public address. The secret is a must for a bot on a server:
    without it Roblox only lets the device that opened the sign-in page redeem the code (PKCE alone gave
    401 "Authorization code may not be used from this device", 2026-12-10)."""
    return bool(os.environ.get("ROBLOX_CLIENT_ID") and os.environ.get("ROBLOX_CLIENT_SECRET") and public_url())


def offered_to(discord_id: int, settings: dict | None) -> bool:
    """Show "Sign in with Roblox" to this member? On for everyone after Roblox's review, else testers only."""
    s = settings or {}
    if not configured():
        return False
    return bool(s.get("oauth")) or discord_id in {int(x) for x in (s.get("oauth_testers") or [])}


def _challenge(verifier: str) -> str:
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()


def start(discord_id: int, now: float) -> tuple[str, str]:
    """A fresh one-time sign-in link for this member -> (url, state). Older links of theirs stop working."""
    _tables()
    db.run("DELETE FROM oauth_pending WHERE discord_id=? OR created<?", discord_id, now - TTL)
    state, verifier = secrets.token_urlsafe(24), secrets.token_urlsafe(48)
    db.run("INSERT INTO oauth_pending VALUES(?, ?, ?, ?)", state, discord_id, verifier, now)
    q = {"client_id": os.environ.get("ROBLOX_CLIENT_ID", ""), "redirect_uri": redirect_uri(), "scope": SCOPES,
         "response_type": "code", "state": state, "code_challenge": _challenge(verifier),
         "code_challenge_method": "S256"}
    return f"{AUTH_URL}?{urlencode(q)}", state


def take(state: str, now: float) -> dict | None:
    """The pending sign-in for this state, used up (one go only). None = unknown, used or older than 10 min."""
    _tables()
    if not state or len(state) > 100:
        return None
    row = db.one("SELECT * FROM oauth_pending WHERE state=?", state)
    if row is None:
        return None
    db.run("DELETE FROM oauth_pending WHERE state=?", state)
    return dict(row) if now - row["created"] <= TTL else None


async def who(session, code: str, verifier: str) -> tuple[int, str] | None:
    """Swap Roblox's one-time code for the member's Roblox id + username. None if Roblox says no."""
    form = {"client_id": os.environ.get("ROBLOX_CLIENT_ID", ""), "grant_type": "authorization_code", "code": code,
            "code_verifier": verifier, "redirect_uri": redirect_uri()}
    if os.environ.get("ROBLOX_CLIENT_SECRET"):
        form["client_secret"] = os.environ["ROBLOX_CLIENT_SECRET"]
    async with session.post(TOKEN_URL, data=form) as r:
        if r.status != 200:
            log.warning("roblox sign-in: token said %s %s", r.status, (await r.text())[:200])
            return None
        token = (await r.json()).get("access_token")
    if not token:
        return None
    async with session.get(USERINFO_URL, headers={"Authorization": f"Bearer {token}"}) as r:
        if r.status != 200:
            return None
        info = await r.json()
    try:
        uid = int(info["sub"])
    except (KeyError, TypeError, ValueError):
        return None
    return uid, str(info.get("preferred_username") or info.get("name") or uid)
