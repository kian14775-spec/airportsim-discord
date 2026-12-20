"""Sign in with Roblox (Roblox's own OAuth 2.0, scopes openid + profile) - the 2-click way to link Roblox.

Link Roblox -> a private "Sign in with Roblox" button -> roblox.com asks "Allow?" -> Roblox sends the member back to
the bot's own web page (cogs/webauth.py, on Railway) -> the bot reads who they are -> linked, Traveler, nickname.
No codes to copy, no bio edits. Nothing here stores a Roblox token: the bot reads the user id + name once.

Needs (Creator Dashboard > OAuth 2.0 Apps, on an ID-verified Roblox account): an app with scopes `openid` +
`profile` and the redirect URL `<public url>/roblox/callback`, then the Railway variable ROBLOX_CLIENT_ID (+ PUBLIC_URL,
or Railway's own RAILWAY_PUBLIC_DOMAIN). No client secret is needed: see server_side().
Until Roblox approves the app it is private = max 10 different people: config `verify.oauth_testers` (Discord ids)
see it; `verify.oauth: true` (after the yes) = everyone. Some accounts can't use OAuth at all (Roblox's own rule): they, and
everybody until then, link with a star (starlink.py). The same sign-in is on our own website too (discord_id 0): that is
what Roblox's review looks at, and it ends with a code for Discord.
"""
from __future__ import annotations

import base64
import hashlib
import logging
import os
import secrets
from urllib.parse import urlencode

import jwt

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
    """Needs the app's client id + a public address. The client secret is optional, see server_side()."""
    return bool(os.environ.get("ROBLOX_CLIENT_ID") and public_url())


def server_side() -> bool:
    """Who swaps Roblox's one-time code for the answer?
    True (ROBLOX_CLIENT_SECRET set): the bot does, with the secret (who()).
    False (no secret, how it runs since 2026-12-10): the member's own browser does, on the callback page. Roblox
    refuses a server that has no secret (401 "Authorization code may not be used from this device") but lets the
    device that opened the sign-in redeem the code with PKCE alone. The browser hands the bot Roblox's signed
    id token and the bot checks the signature (read_id_token), so the bot holds no Roblox secret at all."""
    return bool(os.environ.get("ROBLOX_CLIENT_SECRET"))


def offered_to(discord_id: int, settings: dict | None) -> bool:
    """Show "Sign in with Roblox" to this member? On for everyone after Roblox's review, else testers only."""
    s = settings or {}
    if not configured():
        return False
    return bool(s.get("oauth")) or discord_id in {int(x) for x in (s.get("oauth_testers") or [])}


def _challenge(verifier: str) -> str:
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()


def start(discord_id: int, now: float, prompt: str = "") -> tuple[str, str]:
    """A fresh one-time sign-in link for this member -> (url, state). Older links of theirs stop working.
    discord_id 0 = somebody on our website. `prompt` = which of Roblox's pages they always see."""
    _tables()
    db.run("DELETE FROM oauth_pending WHERE created<? OR discord_id=? AND discord_id!=0", now - TTL, discord_id)
    state, verifier = secrets.token_urlsafe(24), secrets.token_urlsafe(48)
    db.run("INSERT INTO oauth_pending VALUES(?, ?, ?, ?)", state, discord_id, verifier, now)
    q = {"client_id": os.environ.get("ROBLOX_CLIENT_ID", ""), "redirect_uri": redirect_uri(), "scope": SCOPES,
         "response_type": "code", "state": state, "code_challenge": _challenge(verifier),
         "code_challenge_method": "S256", "nonce": nonce_for(state), **({"prompt": prompt} if prompt else {})}
    return f"{AUTH_URL}?{urlencode(q)}", state


def start_web(now: float) -> str:
    """The same for somebody on our own website: Roblox always shows them what they allow ("consent"; it refuses that without
    "select_account", seen live 2026-12-20). Only the newest 1000 count, so nobody can fill the table."""
    url, _ = start(0, now, "select_account consent")
    db.run("DELETE FROM oauth_pending WHERE discord_id=0 AND state NOT IN (SELECT state FROM oauth_pending WHERE discord_id=0 "
           "ORDER BY created DESC, rowid DESC LIMIT 1000)")
    return url


def nonce_for(state: str) -> str:
    """Roblox copies this into the id token, which ties a signed answer to this one sign-in link."""
    return _challenge("nonce:" + state)


def peek(state: str, now: float) -> dict | None:
    """The pending sign-in for this state without using it up (the callback page needs its verifier)."""
    _tables()
    if not state or len(state) > 100:
        return None
    row = db.one("SELECT * FROM oauth_pending WHERE state=?", state)
    return dict(row) if row is not None and now - row["created"] <= TTL else None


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


ISSUER = "https://apis.roblox.com/oauth/"
JWKS_URL = "https://apis.roblox.com/oauth/v1/certs"
JWKS_TTL = 3600
_jwks: tuple[float, dict] | None = None


async def signing_keys(session, now: float, fresh: bool = False) -> dict:
    """Roblox's public signing keys (JWKS), kept for an hour. {} if Roblox can't be reached."""
    global _jwks
    if _jwks and not fresh and now - _jwks[0] < JWKS_TTL:
        return _jwks[1]
    try:
        async with session.get(JWKS_URL) as r:
            data = await r.json() if r.status == 200 else {}
    except Exception as e:                       # network trouble: the page tells the member to try again
        log.warning("roblox sign-in: signing keys: %s", e)
        data = {}
    if isinstance(data, dict) and data.get("keys"):
        _jwks = (now, data)
        return data
    return _jwks[1] if _jwks else {}


def read_id_token(token: str, jwks: dict, state: str) -> tuple[int, str | None] | None:
    """Check an id token the member's browser got from Roblox -> (Roblox id, username or None).
    None unless ALL hold: signed by one of Roblox's keys (ES256), issued by Roblox, made for this app (aud = our
    client id), not expired, and carrying the nonce of this sign-in link. So a browser can't make one up, reuse
    one from another app, or replay one from another sign-in."""
    if not token or len(token) > 8000:
        return None
    try:
        kid = jwt.get_unverified_header(token).get("kid")
        jwk = next(k for k in jwks.get("keys", []) if k.get("kid") == kid)
        claims = jwt.decode(token, jwt.PyJWK(jwk, algorithm="ES256").key, algorithms=["ES256"],
                            audience=os.environ.get("ROBLOX_CLIENT_ID", ""), issuer=ISSUER, leeway=60,
                            options={"require": ["exp", "sub", "aud", "iss"]})
        if not secrets.compare_digest(str(claims.get("nonce", "")), nonce_for(state)):
            return None
        return int(claims["sub"]), (claims.get("preferred_username") or claims.get("name") or None)
    except (jwt.PyJWTError, StopIteration, KeyError, TypeError, ValueError):
        return None
