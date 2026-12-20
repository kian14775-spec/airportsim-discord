"""The bot's tiny public website (Railway). Two things happen here:
- "Sign in with Roblox" from Discord comes back to it (/roblox/callback).
- People can sign in on the page itself (/ -> /roblox/start). Then it shows what Roblox told us, what we use it for, and a
  code for Discord. This is the page Roblox looks at when it reviews the app, so the words here = the words on the app.
Plus the privacy + terms pages Roblox asks for, and /demo: the video of a real sign-in for its review. Starts only when Railway gives a PORT (or PUBLIC_URL is set), so local runs
and tests never open a port. Rules + flow: asbot/robloxauth.py, asbot/starlink.py (the code).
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

from .. import db, robloxauth as ra, starlink
from ..core import cfg, http, roblox_headshot, roblox_user

log = logging.getLogger("asbot.webauth")

DEMO = Path(__file__).resolve().parents[2] / "assets" / "web" / "demo.mp4"

PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>{title} - Airport Simulator</title>
<style>:root{{color-scheme:dark}}*{{box-sizing:border-box}}body{{margin:0;min-height:100vh;display:grid;place-items:center;
background:#0f1218;color:#e8ebf0;font:17px/1.5 system-ui,-apple-system,Segoe UI,Roboto,sans-serif}}
main{{width:min(760px,100%);padding:18px 24px}}h1{{font-size:30px;line-height:1.2;margin:0 0 10px}}
h2{{font-size:17px;margin:18px 0 8px}}p{{color:#b8bec9;margin:0 0 12px}}p b{{color:#e8ebf0}}.ok{{color:#57d38c}}.no{{color:#f0a35e}}
small{{color:#8b93a0}}a{{color:#8ab4ff}}.btn{{display:inline-block;background:#335fff;color:#fff;text-decoration:none;
font-weight:600;padding:12px 24px;border-radius:10px}}.btn:hover{{background:#5078ff}}.btn.grey{{background:#2a303c}}
.btn.grey:hover{{background:#3a4150}}.list{{border:1px solid #2a303c;border-radius:12px;margin:0 0 18px}}
.list>div{{display:grid;grid-template-columns:150px 1fr;gap:18px;padding:11px 18px;color:#b8bec9}}
.list>div+div{{border-top:1px solid #2a303c}}.list b{{display:block;color:#e8ebf0}}code{{color:#8ab4ff;font-size:14px}}
.me{{display:flex;gap:16px;align-items:center;margin:0 0 6px}}.me img{{width:68px;height:68px;border-radius:50%;background:#2a303c}}
.me b{{display:block;font-size:21px}}.me span{{color:#b8bec9}}.code{{font:700 30px/1.2 ui-monospace,Consolas,monospace;
letter-spacing:2px;color:#e8ebf0;margin:0 12px 0 0}}video{{display:block;max-width:100%;max-height:74vh;margin:0 auto 14px;
border-radius:12px;background:#000}}.list.steps>div{{grid-template-columns:44px 1fr}}@media(max-width:520px){{.list>div{{grid-template-columns:1fr;gap:4px}}}}
</style></head><body><main><h1 class="{tone}">{title}</h1>{body}</main></body></html>"""

APP = "Airport Simulator Link"
ABOUT = ("Sign in with Roblox for the Airport Simulator community. It shows the community which Roblox player you are. "
         "We only read your Roblox username and user ID.")                     # the same words as on the app at Roblox
# The two permissions, by the names Roblox shows on its own page.
WHY = (("Read User ID", "openid", "We keep your user ID next to your Discord account, so we know the account is yours, also when you "
                                  "change your name."),
       ("Read User Profile", "profile", "We only use your username. It becomes your name in our Discord community, and our helpers see "
                                        "it when you ask for help."))


def asked(values: tuple = ()) -> str:
    """The two things we ask Roblox for and what we use them for. With `values`: what Roblox said."""
    rows = "".join(f"<div><span><b>{n}</b><code>{scope}</code></span><span>"
                   + (f"<b>{html.escape(str(values[i]))}</b>" if values else "") + f"{why}</span></div>"
                   for i, (n, scope, why) in enumerate(WHY))
    return f'<div class="list">{rows}</div>'


PRIVACY = ("<p>When you press <b>Sign in with Roblox</b>, in our Discord server or on this website, Roblox tells us your Roblox "
           "user ID and username. We save those next to your Discord ID, so our helpers and the bot know which Roblox "
           "account is yours (your profile card, support tickets, staff applications).</p>"
           "<p>We never see your Roblox password, we don't keep any Roblox token, and we can't do anything on your "
           "Roblox account. We don't sell or share this with anyone.</p>"
           "<p>Want it removed? Press <b>Link Roblox</b> in the server, then <b>Remove my link</b>. It is gone at once.</p>"
           "<p><a href='/'>Back</a></p>")
HOME = (f"<p>{ABOUT}</p><p><b>You are signed out.</b></p>"
        "<p><a class='btn' href='/roblox/start'>Sign in with Roblox</a></p>"
        "<h2>What we ask Roblox for, and why</h2>" + asked()
        + "<p>We never see your password, and we can't change anything on your Roblox account.</p>"
        "<p><a href='/privacy'>Privacy</a> &nbsp; <a href='/terms'>Terms</a> &nbsp; <a href='GAME'>Play Airport Simulator</a></p>")
TERMS = ("<p>Linking your Roblox account is optional and free. Only link an account that is yours. Linking "
         "someone else's account, or trying to trick the bot, can get you removed from the server.</p>"
         "<p>The server rules and Discord's and Roblox's own terms apply. We can change or stop this feature at "
         "any time.</p><p><a href='/'>Back</a></p>")

# The video of a real sign-in (assets/web/demo.mp4), for Roblox's review. The seconds = where each step starts in it.
STEPS = ((0, "Our page, signed out. It says what we ask for, and why."),
         (6, "Roblox asks which account."),
         (10, "Roblox shows what we ask for: Read User ID and Read User Profile."),
         (25, "The player gives access. Roblox sends them back to us."),
         (27, "Signed in. Our page shows both permissions, and what we use each one for."),
         (50, "Signed out again."))
WATCH = ("<video id='v' src='/demo.mp4?v=2' controls playsinline preload='auto'></video>"
         "<p>A real sign-in, recorded from the screen at normal speed. Nothing is cut.</p><div class='list steps'>"
         + "".join(f"<div><a href='/demo.mp4?v=2#t={t}' onclick='v.currentTime={t};v.play();return false'>0:{t:02d}</a><span>{what}</span></div>"
                   for t, what in STEPS)
         + "</div><h2>What we ask Roblox for, and why</h2>" + asked()
         + "<p><a href='/'>Try it yourself</a> &nbsp; <a href='/privacy'>Privacy</a> &nbsp; <a href='/terms'>Terms</a></p>")


# What the callback page can say: key -> (title, body). Used by the server-made pages and by FINISH_JS.
SAY = {
    "ok": ("You're verified", "<p>Your Roblox account is linked. You can close this tab and go back to Discord.</p>"),
    "expired": ("This link has expired", "<p>Sign-in links work once, for 10 minutes. Go back to Discord and press "
                "<b>Link Roblox</b> again, or <a href='/'>start here</a>.</p>"),
    "roblox": ("Roblox didn't confirm it", "<p>Something went wrong on Roblox's side. Go back to Discord and press "
               "<b>Link Roblox</b> again in a minute, or <a href='/'>start here</a>.</p>"),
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
    if (d.ok && d.page) {                              // they signed in on our website, not from Discord
      document.querySelector('main').innerHTML = d.page;
      document.title = document.querySelector('h1').textContent;
      return;
    }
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
        app.add_routes(self.routes())
        self.runner = web.AppRunner(app, access_log=None)   # no access log: the callback URL carries a one-time code
        await self.runner.setup()
        await web.TCPSite(self.runner, "0.0.0.0", int(port or 8080)).start()
        log.info("web: listening on %s (public %s)", port or 8080, ra.public_url() or "not set")

    def routes(self) -> list:
        return [web.get("/", self.home), web.get("/health", self.health), web.get("/roblox/start", self.start),
                web.get(ra.CALLBACK, self.callback), web.post("/roblox/finish", self.finish),
                web.get("/privacy", self.privacy), web.get("/terms", self.terms),
                web.get("/demo", self.watch), web.get("/demo.mp4", self.demo)]

    async def cog_unload(self):
        if self.runner:
            await self.runner.cleanup()

    async def home(self, _req):
        return page(APP, HOME.replace("GAME", html.escape(cfg()["game"]["link"], quote=True)))

    async def start(self, _req):
        """Sign in right here on the website."""
        if not ra.configured():
            return page("Not right now", "<p>The sign-in is switched off at the moment.</p><p><a href='/'>Back</a></p>", "no", 503)
        raise web.HTTPFound(ra.start_web(db.now()), headers={"Cache-Control": "no-store"})

    @staticmethod
    async def signed_in(roblox_id: int, name: str) -> str:
        """What somebody sees after they signed in on the website: who they are, what we use, and the code for Discord."""
        face, who = await roblox_headshot(roblox_id), html.escape(name)
        img = f'<img alt="" src="{html.escape(face, quote=True)}">' if face else ""
        return ("<h1 class='ok'>You're signed in</h1>"
                f"<div class='me'>{img}<div><b>{who}</b><span>This is how our community sees you.</span></div></div>"
                "<h2>What Roblox told us, and what we use it for</h2>" + asked((roblox_id, name))
                + "<h2>Last step: your Discord account</h2><p>Press <b>Link Roblox</b> in our Discord server and type this code. "
                f"It works once, for 10 minutes.</p><div class='me'><p class='code'>{starlink.new_code(roblox_id, name, db.now())}</p>"
                "<a class='btn grey' href='/'>Sign out</a></div>")

    async def health(self, _req):
        return web.Response(text="ok")

    async def watch(self, req):
        """The link for Roblox's app review: the video, what happens when, and what each permission is for.
        A tool that isn't a browser (it doesn't ask for a page) gets the video itself."""
        if "text/html" not in req.headers.get("Accept", ""):
            return await self.demo(req)
        return page("How the sign-in works", WATCH)

    async def demo(self, _req):
        """The video itself (under 1 minute)."""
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
                        "and press <b>Link Roblox</b> whenever you want, or <a href='/'>start here</a>.</p>", "no")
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
        if not pending["discord_id"]:
            body = await self.signed_in(*got)
            return page("You're signed in", body.split("</h1>", 1)[1], "ok")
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
        if not pending["discord_id"]:               # they started on the website
            return web.json_response({"ok": True, "page": await self.signed_in(roblox_id, roblox_name)})
        why = await self.link(pending, roblox_id, roblox_name, state)
        if why:
            return web.json_response({"ok": False, "why": why}, status=400)
        return web.json_response({"ok": True, "name": roblox_name})


async def setup(bot):
    await bot.add_cog(WebAuth(bot))
