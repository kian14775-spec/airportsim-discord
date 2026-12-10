"""The bot's tiny public website (Railway): where "Sign in with Roblox" comes back to, plus the privacy + terms
pages Roblox asks for when it reviews the app. Starts only when Railway gives a PORT (or PUBLIC_URL is set), so
local runs and tests never open a port. Rules + flow: asbot/robloxauth.py.
"""
from __future__ import annotations

import html
import json
import logging
import os
from pathlib import Path

import discord
from aiohttp import web
from discord.ext import commands

from .. import db, robloxauth as ra
from ..core import cfg, http, roblox_user

log = logging.getLogger("asbot.webauth")

DEMO = Path(__file__).resolve().parents[2] / "assets" / "web" / "demo.mp4"

PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>{title} · Airport Simulator</title>
<style>body{{margin:0;min-height:100vh;display:grid;place-items:center;background:#0f1218;color:#e8ebf0;
font:16px/1.5 system-ui,-apple-system,Segoe UI,Roboto,sans-serif}}main{{max-width:520px;padding:32px}}
h1{{font-size:26px;margin:0 0 12px}}p{{color:#b8bec9;margin:0 0 12px}}.ok{{color:#57d38c}}.no{{color:#f0a35e}}
small{{color:#7d8590}}a{{color:#8ab4ff}}</style></head><body><main><h1 class="{tone}">{title}</h1>{body}
<small>Airport Simulator Discord</small></main></body></html>"""

PRIVACY = ("<p>When you press <b>Sign in with Roblox</b> in our Discord server, Roblox tells our bot your Roblox "
           "user id and username. We save those next to your Discord id so staff and the bot know which Roblox "
           "account is yours (your profile card, support tickets, staff applications).</p>"
           "<p>We never see your Roblox password, we don't keep any Roblox token, and we can't do anything on your "
           "Roblox account. We don't sell or share this with anyone.</p>"
           "<p>Want it removed? Open a ticket in #support and ask, or leave the server.</p>")
HOME = ("<p>This is the bot of the <b>Airport Simulator</b> Discord server, the community of the Roblox game "
        "Airport Simulator.</p>"
        "<p><b>Sign in with Roblox</b> links your Roblox account to your Discord account in that server. Press "
        "<b>Link Roblox</b> in the server, press <b>Confirm and Give Access</b> on Roblox, done. Your nickname in the server becomes "
        "your Roblox name and you get the Traveler role.</p>"
        "<p><a href='/privacy'>Privacy</a> · <a href='/terms'>Terms</a> · <a href='{game}'>Play Airport Simulator</a></p>")
TERMS = ("<p>Linking your Roblox account is optional and free. Only link an account that is yours. Linking "
         "someone else's account, or trying to trick the bot, can get you removed from the server.</p>"
         "<p>The server rules and Discord's and Roblox's own terms apply. We can change or stop this feature at "
         "any time.</p>")


# What the callback page can say: key -> (title, body). Used by the server-made pages and by FINISH_JS.
SAY = {
    "ok": ("You're verified", "<p>Your Roblox account is linked. You can close this tab and go back to Discord.</p>"),
    "expired": ("This link has expired", "<p>Sign-in links work once, for 10 minutes. Go back to Discord and press "
                "<b>Link Roblox</b> again.</p>"),
    "roblox": ("Roblox didn't confirm it", "<p>Something went wrong on Roblox's side. Go back to Discord and press "
               "<b>Link Roblox</b> again in a minute.</p>"),
    "join": ("Join the server first", "<p>You need to be in the Airport Simulator Discord server to link. Join, then "
             "press <b>Link Roblox</b> again.</p>"),
}

# Runs on the callback page when the bot has no client secret (ra.server_side). The member's browser swaps Roblox's
# one-time code for the signed id token (Roblox allows that from the device that signed in) and posts it to
# /roblox/finish. The code leaves the address bar at once. Nothing is kept in the browser.
FINISH_JS = """
(async () => {
  const q = new URLSearchParams(location.search), code = q.get('code'), state = q.get('state');
  history.replaceState(null, '', location.pathname);
  const h = document.querySelector('h1'), p = document.querySelector('main p');
  const show = (key, name) => {
    h.textContent = S.say[key][0] + (name ? ', ' + name : '');
    h.className = key === 'ok' ? 'ok' : 'no';
    p.outerHTML = S.say[key][1];
    document.title = S.say[key][0];
  };
  const post = (body) => fetch('/roblox/finish', {method: 'POST', headers: {'Content-Type': 'application/json'},
                                                  body: JSON.stringify(body)});
  try {
    const r = await fetch(S.token, {method: 'POST', headers: {'Content-Type': 'application/x-www-form-urlencoded'},
      body: new URLSearchParams({client_id: S.client, grant_type: 'authorization_code', code: code,
                                 code_verifier: S.verifier, redirect_uri: S.redirect})});
    const t = await r.json().catch(() => ({}));
    if (!r.ok || !t.id_token) {
      post({state: state, fail: r.status + ' ' + JSON.stringify({error: t.error, why: t.error_description})});
      return show('roblox');
    }
    const f = await post({state: state, id_token: t.id_token});
    const d = await f.json().catch(() => ({}));
    show(d.ok ? 'ok' : (S.say[d.why] ? d.why : 'roblox'), d.ok ? d.name : '');
  } catch (e) {
    post({state: state, fail: 'browser: ' + e}).catch(() => {});
    show('roblox');
  }
})();
"""


def page(title: str, body: str, tone: str = "", status: int = 200) -> web.Response:
    return web.Response(text=PAGE.format(title=html.escape(title), body=body, tone=tone), status=status,
                        content_type="text/html", headers={"Cache-Control": "no-store", "X-Frame-Options": "DENY",
                                                           "Referrer-Policy": "no-referrer"})


class WebAuth(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.runner: web.AppRunner | None = None

    async def cog_load(self):
        port = os.environ.get("PORT")
        if not port and not os.environ.get("PUBLIC_URL"):
            return                                  # local run / tests: no web server
        app = web.Application()
        app.add_routes([web.get("/", self.home), web.get("/health", self.health), web.get(ra.CALLBACK, self.callback),
                        web.post("/roblox/finish", self.finish),
                        web.get("/privacy", self.privacy), web.get("/terms", self.terms),
                        web.get("/demo.mp4", self.demo)])
        self.runner = web.AppRunner(app, access_log=None)   # no access log: the callback URL carries a one-time code
        await self.runner.setup()
        await web.TCPSite(self.runner, "0.0.0.0", int(port or 8080)).start()
        log.info("web: listening on %s (public %s)", port or 8080, ra.public_url() or "not set")

    async def cog_unload(self):
        if self.runner:
            await self.runner.cleanup()

    async def home(self, _req):
        return page("Airport Simulator bot", HOME.format(game=html.escape(cfg()["game"]["link"], quote=True)))

    async def health(self, _req):
        return web.Response(text="ok")

    async def demo(self, _req):
        """The demo video of the sign-in that Roblox's app review asks for (a public link, under 1 minute)."""
        if not DEMO.exists():
            raise web.HTTPNotFound()
        return web.FileResponse(DEMO, headers={"Cache-Control": "public, max-age=3600"})

    async def privacy(self, _req):
        return page("Privacy", PRIVACY)

    async def terms(self, _req):
        return page("Terms", TERMS)

    async def callback(self, req: web.Request):
        q = req.query
        if q.get("error"):
            return page("Nothing was linked", "<p>You pressed cancel on Roblox. That's fine: go back to Discord "
                        "and press <b>Link Roblox</b> whenever you want.</p>", "no")
        state = q.get("state", "")
        if not ra.server_side():                    # no secret: the member's browser finishes it (ra.server_side)
            pending = ra.peek(state, db.now())
            if pending is None or not q.get("code"):
                return page(*SAY["expired"], "no", 400)
            setup = json.dumps({"verifier": pending["verifier"], "client": os.environ.get("ROBLOX_CLIENT_ID", ""),
                                "redirect": ra.redirect_uri(), "token": ra.TOKEN_URL, "say": SAY}).replace("<", "\\u003c")
            return page("Finishing sign-in…", "<p>One moment.</p><script>const S = " + setup + ";" + FINISH_JS
                        + "</script>")
        pending = ra.take(state, db.now())
        if pending is None:
            return page(*SAY["expired"], "no", 400)
        got = await ra.who(http(), q.get("code", ""), pending["verifier"]) if q.get("code") else None
        if got is None:
            return page(*SAY["roblox"], "no", 502)
        why = await self.link(pending, got[0], got[1], state)
        if why:
            return page(*SAY[why], "no", 400)
        return page(f"You're verified, {got[1]}", SAY["ok"][1], "ok")

    async def link(self, pending: dict, roblox_id: int, roblox_name: str, state: str) -> str | None:
        """Link the Discord member of this pending sign-in. Returns None, or the SAY key of what went wrong."""
        guild = self.bot.get_guild(self.bot.guild_id)
        member = guild.get_member(pending["discord_id"]) if guild else None
        if member is None and guild:
            try:
                member = await guild.fetch_member(pending["discord_id"])
            except discord.HTTPException:
                member = None
        if member is None:
            return "join"
        from .verify import oauth_done
        await oauth_done(self.bot, member, roblox_id, roblox_name, state)
        return None

    async def finish(self, req: web.Request):
        """The callback page posts here: {state, id_token} from the member's browser, or {state, fail} to log why
        Roblox said no. The id token is only trusted after ra.read_id_token checked Roblox's signature."""
        try:
            data = await req.json()
        except (ValueError, web.HTTPException):
            data = None
        if not isinstance(data, dict):
            return web.json_response({"ok": False, "why": "roblox"}, status=400)
        state = str(data.get("state") or "")
        if data.get("fail"):
            log.warning("roblox sign-in: browser token step said %s", str(data["fail"])[:300])
            return web.json_response({"ok": False, "why": "roblox"})
        pending = ra.take(state, db.now())
        if pending is None:
            return web.json_response({"ok": False, "why": "expired"}, status=400)
        token, got = str(data.get("id_token") or ""), None
        for fresh in (False, True):                 # second go with newly fetched keys, in case Roblox rotated them
            got = ra.read_id_token(token, await ra.signing_keys(http(), db.now(), fresh), state)
            if got:
                break
        if got is None:
            log.warning("roblox sign-in: id token refused for discord id %s", pending["discord_id"])
            return web.json_response({"ok": False, "why": "roblox"}, status=400)
        roblox_id, roblox_name = got
        if not roblox_name:                         # the token had no name: ask Roblox's public users API
            roblox_name = (await roblox_user(roblox_id) or {}).get("name") or str(roblox_id)
        why = await self.link(pending, roblox_id, roblox_name, state)
        if why:
            return web.json_response({"ok": False, "why": why}, status=400)
        return web.json_response({"ok": True, "name": roblox_name})


async def setup(bot):
    await bot.add_cog(WebAuth(bot))
