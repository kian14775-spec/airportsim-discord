"""Airport Simulator bot. Start: python bot.py  (on the server it runs as a service)."""
import asyncio
import logging
import os
from logging.handlers import RotatingFileHandler
from pathlib import Path

import discord
from discord.ext import commands
from dotenv import load_dotenv

from asbot import ui
from asbot.paths import DATA, seed_once

ROOT = Path(__file__).resolve().parent
COGS = ["asbot.cogs.admin", "asbot.cogs.health", "asbot.cogs.verify", "asbot.cogs.tickets",
        "asbot.cogs.news", "asbot.cogs.community", "asbot.cogs.forums", "asbot.cogs.ideasgate",
        "asbot.cogs.hub", "asbot.cogs.stats", "asbot.cogs.strikes",
        "asbot.cogs.modlog", "asbot.cogs.auditlog", "asbot.cogs.guard", "asbot.cogs.automod", "asbot.cogs.radar", "asbot.cogs.answers", "asbot.cogs.staffcmds", "asbot.cogs.profile",
        "asbot.cogs.pulse", "asbot.cogs.events", "asbot.cogs.creators",
        "asbot.cogs.hq", "asbot.cogs.signoff", "asbot.cogs.asks", "asbot.cogs.people", "asbot.cogs.desk", "asbot.cogs.devdesk", "asbot.cogs.qa",
        "asbot.cogs.qasessions", "asbot.cogs.retest", "asbot.cogs.nextupdate", "asbot.cogs.fixlog", "asbot.cogs.growth",
        "asbot.cogs.exits", "asbot.cogs.hiring", "asbot.cogs.tower", "asbot.cogs.launch",
        "asbot.cogs.missions", "asbot.cogs.reports", "asbot.cogs.hqguide", "asbot.cogs.webauth",
        "asbot.cogs.planner",
        "asbot.cogs.quiet", "asbot.cogs.records", "asbot.cogs.teamsettings", "asbot.cogs.mentor"]


def setup_logging() -> None:
    logs = DATA / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    file = RotatingFileHandler(logs / "bot.log", maxBytes=2_000_000, backupCount=5, encoding="utf-8")
    file.setFormatter(fmt)
    console = logging.StreamHandler()
    console.setFormatter(fmt)
    logging.basicConfig(level=logging.INFO, handlers=[file, console])


class AirportBot(commands.Bot):
    def __init__(self):
        intents = discord.Intents.default()
        intents.members = True            # verify + roles
        intents.message_content = True    # DM tickets
        super().__init__(command_prefix=commands.when_mentioned, intents=intents, max_messages=5000,
                         allowed_mentions=discord.AllowedMentions(everyone=False, roles=False))
        self.guild_id = int(os.environ["GUILD_ID"])

    async def setup_hook(self):
        from asbot import safety_net
        safety_net.install(self)
        for cog in COGS:
            await self.load_extension(cog)
        guild = discord.Object(self.guild_id)
        self.tree.copy_global_to(guild=guild)
        from asbot import cmdlinks
        cmdlinks.learn(self.guild_id, await self.tree.sync(guild=guild))   # guild sync = commands show up instantly
        from asbot.core import cfg
        hq = (cfg().get("hq") or {}).get("guild_id")
        if hq:   # Staff HQ only gets its own commands (cogs added with guilds=[hq]), never the member ones
            cmdlinks.learn(int(hq), await self.tree.sync(guild=discord.Object(int(hq))))

    async def on_ready(self):
        guild = self.get_guild(self.guild_id)
        if guild and guild.icon:
            ui.set_icon(guild.icon.url)   # small server icon in every card's footer
        logging.info("online as %s in %d server(s)", self.user, len(self.guilds))


async def main():
    load_dotenv(ROOT / ".env")
    seed_once()
    setup_logging()
    logging.info("data folder %s, seed in image: %s, state files: %s", DATA, (ROOT / "seed").exists(),
                 [p.name for p in (DATA / "state").glob("*.json")])
    bot = AirportBot()
    async with bot:
        await bot.start(os.environ["DISCORD_TOKEN"])   # reconnects on its own after drops


if __name__ == "__main__":
    asyncio.run(main())
