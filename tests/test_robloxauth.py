"""Sign in with Roblox (asbot/robloxauth.py): one-time links, PKCE, testers-only until Roblox's review."""
import asyncio
import base64
import hashlib
import os
import sys
import tempfile
from pathlib import Path
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("ASBOT_DATA", tempfile.mkdtemp())
os.environ.setdefault("GUILD_ID", "1347984080842788914")

from asbot import db, robloxauth as ra  # noqa: E402

ENV = {"ROBLOX_CLIENT_ID": "123", "ROBLOX_CLIENT_SECRET": "shh", "PUBLIC_URL": "https://bot.example.app/"}


def setup_env(**over):
    for k in ("ROBLOX_CLIENT_ID", "ROBLOX_CLIENT_SECRET", "PUBLIC_URL", "RAILWAY_PUBLIC_DOMAIN"):
        os.environ.pop(k, None)
    os.environ.update({**ENV, **over})


def test_configured_needs_id_and_address_the_secret_only_picks_who_redeems():
    setup_env()
    assert ra.configured() and ra.redirect_uri() == "https://bot.example.app/roblox/callback"
    os.environ.pop("PUBLIC_URL")
    assert not ra.configured()
    os.environ["RAILWAY_PUBLIC_DOMAIN"] = "asbot-production.up.railway.app"
    assert ra.configured() and ra.redirect_uri() == "https://asbot-production.up.railway.app/roblox/callback"
    assert ra.server_side()                      # secret set: the bot redeems the code
    os.environ.pop("ROBLOX_CLIENT_SECRET")
    assert ra.configured() and not ra.server_side()   # no secret: the member's browser redeems it
    os.environ.pop("ROBLOX_CLIENT_ID")
    assert not ra.configured()


def test_testers_only_until_review():
    setup_env()
    s = {"oauth": False, "oauth_testers": [42]}
    assert ra.offered_to(42, s) and not ra.offered_to(7, s)
    assert ra.offered_to(7, {"oauth": True})
    os.environ.pop("ROBLOX_CLIENT_ID")
    assert not ra.offered_to(42, s) and not ra.offered_to(7, {"oauth": True})   # not set up = never shown


def test_link_has_pkce_state_and_scopes():
    setup_env()
    url, state = ra.start(99, 1000.0)
    q = {k: v[0] for k, v in parse_qs(urlparse(url).query).items()}
    assert url.startswith(ra.AUTH_URL) and q["state"] == state and q["scope"] == "openid profile"
    assert q["client_id"] == "123" and q["redirect_uri"] == "https://bot.example.app/roblox/callback"
    row = db.one("SELECT * FROM oauth_pending WHERE state=?", state)
    want = base64.urlsafe_b64encode(hashlib.sha256(row["verifier"].encode()).digest()).rstrip(b"=").decode()
    assert q["code_challenge"] == want and q["code_challenge_method"] == "S256"
    assert q["nonce"] == ra.nonce_for(state) and q["nonce"] != ra.nonce_for("another state")
    assert "shh" not in url                                   # the secret never leaves the server
    assert ra.peek(state, 1001.0)["discord_id"] == 99 and ra.peek(state, 1001.0)   # peek doesn't use it up
    assert ra.peek(state, 1000.0 + ra.TTL + 1) is None and ra.peek("nope", 1001.0) is None


def test_state_is_one_time_and_expires():
    setup_env()
    _, s1 = ra.start(5, 1000.0)
    assert ra.take(s1, 1001.0)["discord_id"] == 5
    assert ra.take(s1, 1002.0) is None                        # used
    _, s2 = ra.start(5, 2000.0)
    assert ra.take(s2, 2000.0 + ra.TTL + 1) is None           # too old
    _, s3 = ra.start(6, 3000.0)
    _, s4 = ra.start(6, 3001.0)                               # a new click: the older link stops working
    assert ra.take(s3, 3002.0) is None and ra.take(s4, 3002.0)["discord_id"] == 6
    assert ra.take("", 1.0) is None and ra.take("x" * 500, 1.0) is None


class FakeResp:
    def __init__(self, status, data):
        self.status, self.data = status, data

    async def json(self):
        return self.data

    async def text(self):
        return str(self.data)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False


class FakeSession:
    def __init__(self, token_status=200, info=None):
        self.token_status, self.info, self.sent = token_status, info, {}

    def post(self, url, data=None):
        self.sent = data
        return FakeResp(self.token_status, {"access_token": "tok"} if self.token_status == 200 else {})

    def get(self, url, headers=None):
        assert headers["Authorization"] == "Bearer tok"
        return FakeResp(200 if self.info else 401, self.info or {})


def test_who_reads_id_and_name():
    setup_env()
    s = FakeSession(info={"sub": "1234567", "preferred_username": "Builderman", "name": "Bob"})
    assert asyncio.run(ra.who(s, "code1", "ver1")) == (1234567, "Builderman")
    assert s.sent["code_verifier"] == "ver1" and s.sent["grant_type"] == "authorization_code"
    assert s.sent["client_secret"] == "shh"
    assert asyncio.run(ra.who(FakeSession(token_status=400), "c", "v")) is None
    assert asyncio.run(ra.who(FakeSession(info={"name": "no sub"}), "c", "v")) is None


def test_callback_page_cancel_expired_and_success():
    """The real web page (cogs/webauth.py) on a local test server, Roblox + Discord faked."""
    from types import SimpleNamespace as NS
    from unittest import mock
    from aiohttp import web
    from aiohttp.test_utils import TestClient, TestServer
    from asbot.cogs import webauth, verify
    setup_env()
    member = NS(id=77)
    bot = NS(guild_id=1, get_guild=lambda gid: NS(get_member=lambda uid: member if uid == 77 else None))
    cog = webauth.WebAuth(bot)
    done = []

    async def fake_done(client, m, rid, name, state):
        done.append((m.id, rid, name))

    async def go():
        app = web.Application()
        app.add_routes([web.get(ra.CALLBACK, cog.callback), web.get("/privacy", cog.privacy)])
        async with TestClient(TestServer(app)) as c:
            r = await c.get(ra.CALLBACK + "?error=access_denied")
            assert r.status == 200 and "Nothing was linked" in await r.text()
            r = await c.get(ra.CALLBACK + "?state=nope&code=x")
            assert r.status == 400 and "expired" in await r.text()
            _, state = ra.start(77, db.now())
            with mock.patch.object(ra, "who", mock.AsyncMock(return_value=(555, "Pilot<b>"))),                     mock.patch.object(verify, "oauth_done", fake_done):
                r = await c.get(f"{ra.CALLBACK}?state={state}&code=abc")
                body = await r.text()
            assert r.status == 200 and "verified" in body and "Pilot&lt;b&gt;" in body and "<b>" not in body.split("<h1")[1][:80]
            assert done == [(77, 555, "Pilot<b>")]
            r = await c.get(f"{ra.CALLBACK}?state={state}&code=abc")      # same link twice: refused
            assert r.status == 400
            assert "password" in await (await c.get("/privacy")).text()
        from asbot import core
        if core._session:
            await core._session.close()
    asyncio.run(go())


def make_roblox(kid="k1"):
    """A stand-in for Roblox's signing key -> (sign(claims) -> id token, jwks)."""
    import json
    import jwt
    from cryptography.hazmat.primitives.asymmetric import ec
    key = ec.generate_private_key(ec.SECP256R1())
    jwk = {**json.loads(jwt.algorithms.ECAlgorithm.to_jwk(key.public_key())), "kid": kid, "alg": "ES256", "use": "sig"}
    return (lambda claims, k=key: jwt.encode(claims, k, algorithm="ES256", headers={"kid": kid})), {"keys": [jwk]}


def good_claims(state, **over):
    import time
    return {"iss": ra.ISSUER, "aud": "123", "sub": "1234567", "exp": int(time.time()) + 300,
            "nonce": ra.nonce_for(state), "preferred_username": "Builderman", **over}


def test_id_token_is_only_trusted_when_roblox_signed_it_for_this_app_and_this_link():
    setup_env()
    sign, jwks = make_roblox()
    assert ra.read_id_token(sign(good_claims("s1")), jwks, "s1") == (1234567, "Builderman")
    assert ra.read_id_token(sign(good_claims("s1", preferred_username=None)), jwks, "s1") == (1234567, None)
    assert ra.read_id_token(sign(good_claims("s1")), jwks, "s2") is None              # made for another sign-in link
    assert ra.read_id_token(sign(good_claims("s1", aud="999")), jwks, "s1") is None   # made for another app
    assert ra.read_id_token(sign(good_claims("s1", iss="https://evil.example/")), jwks, "s1") is None
    assert ra.read_id_token(sign(good_claims("s1", exp=1000)), jwks, "s1") is None     # expired
    assert ra.read_id_token(sign(good_claims("s1", sub="not a number")), jwks, "s1") is None
    forged, _ = make_roblox()                                                          # same key id, someone else's key
    assert ra.read_id_token(forged(good_claims("s1")), jwks, "s1") is None
    assert ra.read_id_token(sign(good_claims("s1")), {"keys": []}, "s1") is None
    import jwt
    assert ra.read_id_token(jwt.encode(good_claims("s1"), "x" * 40, algorithm="HS256", headers={"kid": "k1"}), jwks,
                            "s1") is None                                              # wrong algorithm
    assert ra.read_id_token("", jwks, "s1") is None and ra.read_id_token("a.b.c", jwks, "s1") is None


def test_without_a_secret_the_browser_finishes_and_the_bot_checks_the_signature():
    """No ROBLOX_CLIENT_SECRET: the callback page carries the script, /roblox/finish links only on a good id token."""
    from types import SimpleNamespace as NS
    from unittest import mock
    from aiohttp import web
    from aiohttp.test_utils import TestClient, TestServer
    from asbot.cogs import webauth, verify
    setup_env()
    os.environ.pop("ROBLOX_CLIENT_SECRET")
    sign, jwks = make_roblox()
    member = NS(id=77)

    async def fetch_member(uid):
        return None
    bot = NS(guild_id=1, get_guild=lambda gid: NS(get_member=lambda uid: member if uid == 77 else None,
                                                  fetch_member=fetch_member))
    cog = webauth.WebAuth(bot)
    done = []

    async def fake_done(client, m, rid, name, state):
        done.append((m.id, rid, name))

    async def keys(session, now, fresh=False):
        return jwks

    async def go():
        app = web.Application()
        app.add_routes([web.get(ra.CALLBACK, cog.callback), web.post("/roblox/finish", cog.finish)])
        async with TestClient(TestServer(app)) as c:
            r = await c.get(ra.CALLBACK + "?state=nope&code=x")
            assert r.status == 400 and "expired" in await r.text()
            _, state = ra.start(77, db.now())
            verifier = db.one("SELECT * FROM oauth_pending WHERE state=?", state)["verifier"]
            who = mock.AsyncMock()
            with mock.patch.object(ra, "who", who):
                r = await c.get(f"{ra.CALLBACK}?state={state}&code=abc")
                body = await r.text()
            assert r.status == 200 and verifier in body and "/roblox/finish" in body and not who.called
            assert "abc" not in body and state not in body               # the page never echoes the address
            with mock.patch.object(ra, "signing_keys", keys), mock.patch.object(verify, "oauth_done", fake_done):
                r = await c.post("/roblox/finish", json={"state": state, "fail": "401 nope"})
                assert (await r.json()) == {"ok": False, "why": "roblox"} and ra.peek(state, db.now())
                r = await c.post("/roblox/finish", json={"state": state, "id_token": sign(good_claims("other"))})
                assert r.status == 400 and (await r.json())["why"] == "roblox" and done == []
                r = await c.post("/roblox/finish", json={"state": state, "id_token": sign(good_claims(state))})
                assert r.status == 400 and (await r.json())["why"] == "expired"   # the bad try used the link up
                _, state = ra.start(77, db.now())
                r = await c.post("/roblox/finish", json={"state": state, "id_token": sign(good_claims(state))})
                assert (await r.json()) == {"ok": True, "name": "Builderman"} and done == [(77, 1234567, "Builderman")]
                r = await c.post("/roblox/finish", json={"state": state, "id_token": sign(good_claims(state))})
                assert r.status == 400                                    # same answer twice: refused
                _, state = ra.start(5, db.now())                          # someone who isn't in the server
                r = await c.post("/roblox/finish", json={"state": state, "id_token": sign(good_claims(state))})
                assert (await r.json()) == {"ok": False, "why": "join"}
                r = await c.post("/roblox/finish", data="not json")
                assert r.status == 400
        from asbot import core
        if core._session:
            await core._session.close()
    asyncio.run(go())


def test_link_button_signs_in_testers_and_tells_the_rest_it_is_paused():
    """2026-12-10: Roblox hides About text from bots, so no member is ever handed a code again."""
    from types import SimpleNamespace
    from unittest import mock
    from asbot.cogs import verify
    setup_env()
    assert not hasattr(verify, "UsernameModal") and "code" not in verify.PAUSED.split("old way")[0]

    def inter(uid):
        sent = []

        async def send_message(*a, **kw):
            sent.append((a, kw))
        return SimpleNamespace(user=SimpleNamespace(id=uid), is_expired=lambda: False, sent=sent,
                               response=SimpleNamespace(send_message=send_message))

    with mock.patch.object(verify, "cfg", lambda: {"verify": {"oauth": False, "oauth_testers": [42]}}):
        a, b = inter(7), inter(42)
        asyncio.run(verify.ask_link(a))
        asyncio.run(verify.ask_link(b))
    (args, kw), = a.sent
    assert args == (verify.PAUSED,) and kw == {"ephemeral": True}
    (args, kw), = b.sent
    buttons = kw["view"].children
    assert len(buttons) == 1 and buttons[0].url.startswith(ra.AUTH_URL) and kw["ephemeral"]
    verify.WAITING.clear()


def test_linked_member_can_link_again_or_remove_the_link():
    """A linked tester sees both buttons; Remove my link deletes the row, takes Traveler off and resets the nickname."""
    from types import SimpleNamespace
    from unittest import mock
    from asbot.cogs import verify

    async def go():
        labels = [b.label for b in verify.LinkedView().children]
        assert labels == ["Link a different account", "Remove my link"]
        db.run("INSERT OR REPLACE INTO links VALUES(?, ?, ?, ?)", 555, 1234567, "Builderman", 1.0)
        traveler, calls = object(), []

        async def remove_roles(*r, reason=None):
            calls.append(("roles", r))

        async def edit(nick="?", reason=None):
            calls.append(("nick", nick))

        async def log_staff(*a, **kw):
            calls.append(("log", kw.get("event")))
        member = SimpleNamespace(id=555, nick="Builderman", roles=[traveler], mention="<@555>", remove_roles=remove_roles,
                                 edit=edit, guild=SimpleNamespace(owner_id=1))
        with (mock.patch.object(verify, "role", lambda g, k: traveler),
              mock.patch.object(verify, "log_staff", log_staff),
              mock.patch.object(verify, "log_card", lambda *a, **kw: None)):
            assert await verify.unlink_member(member) is True
            assert db.one("SELECT * FROM links WHERE discord_id=?", 555) is None
            assert calls == [("roles", (traveler,)), ("nick", None), ("log", "unlinked")]
            assert await verify.unlink_member(member) is False        # nothing left to remove
    asyncio.run(go())


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
