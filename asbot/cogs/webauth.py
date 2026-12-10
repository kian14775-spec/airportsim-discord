"""The bot's tiny public website (Railway): where "Sign in with Roblox" comes back to, plus the privacy + terms
pages Roblox asks for when it reviews the app. Starts only when Railway gives a PORT (or PUBLIC_URL is set), so
local runs and tests never open a port. Rules + flow: asbot/robloxauth.py.
"""
from __future__ import annotations

import html
import logging
import os

import discord
from aiohttp import web
from discord.ext import commands

from .. import db, robloxauth as ra
from ..core import cfg, http

log = logging.getLogger("asbot.webauth")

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
                        web.get("/privacy", self.privacy), web.get("/terms", self.terms)])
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

    async def privacy(self, _req):
        return page("Privacy", PRIVACY)

    async def terms(self, _req):
        return page("Terms", TERMS)

    async def callback(self, req: web.Request):
        q = req.query
        if q.get("error"):
            return page("Nothing was linked", "<p>You pressed cancel on Roblox. That's fine: go back to Discord "
                        "and press <b>Link Roblox</b> whenever you want.</p>", "no")
        pending = ra.take(q.get("state", ""), db.now())
        if pending is None:
            return page("This link has expired", "<p>Sign-in links work once, for 10 minutes. Go back to Discord "
                        "and press <b>Link Roblox</b> again.</p>", "no", 400)
        got = await ra.who(http(), q.get("code", ""), pending["verifier"]) if q.get("code") else None
        if got is None:
            return page("Roblox didn't confirm it", "<p>Something went wrong on Roblox's side. Go back to Discord "
                        "and press <b>Link Roblox</b> again in a minute.</p>", "no", 502)
        roblox_id, roblox_name = got
        guild = self.bot.get_guild(self.bot.guild_id)
        member = guild.get_member(pending["discord_id"]) if guild else None
        if member is None and guild:
            try:
                member = await guild.fetch_member(pending["discord_id"])
            except discord.HTTPException:
                member = None
        if member is None:
            return page("Join the server first", "<p>You need to be in the Airport Simulator Discord server to "
                        "link. Join, then press <b>Link Roblox</b> again.</p>", "no", 400)
        from .verify import oauth_done
        await oauth_done(self.bot, member, roblox_id, roblox_name, q.get("state", ""))
        return page(f"You're verified, {roblox_name}",
                    "<p>Your Roblox account is linked. You can close this tab and go back to Discord.</p>", "ok")


async def setup(bot):
    await bot.add_cog(WebAuth(bot))
