"""Staff HQ v3 (Kian OK 2026-12-05: "handbook as one card, old forum deleted"): delete the old #handbook FORUM
(bot-written pages only) so `layout.py apply` can make the new #handbook text channel with the one handbook card.
A backup of every post (title, text, tags) goes to backups/ (git-ignored) first.

    python tools/hq_v3_handbook_swap.py        dry run: shows the forum and its posts
    python tools/hq_v3_handbook_swap.py go     backup + delete the forum
"""
from __future__ import annotations

import asyncio
import json
import sys
import time
from pathlib import Path

import discord

ROOT = Path(__file__).resolve().parents[1]
HQ = 1515668090619428917


def env() -> dict:
    return dict(line.split("=", 1) for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines() if "=" in line)


async def main(go: bool) -> int:
    ids = json.loads((ROOT / "seed" / "state" / f"ids_{HQ}.json").read_text(encoding="utf-8"))
    client = discord.Client(intents=discord.Intents(guilds=True))
    rc = 0

    @client.event
    async def on_ready():
        nonlocal rc
        try:
            g = client.get_guild(HQ)
            forum = g.get_channel(ids.get("ch:handbook", 0))
            if not isinstance(forum, discord.ForumChannel):
                print("No handbook forum (already swapped?):", forum)
                return
            posts = list(forum.threads)
            async for t in forum.archived_threads(limit=None):
                posts.append(t)
            humans = []
            backup = {"at": time.time(), "forum": {"id": forum.id, "name": forum.name}, "posts": []}
            for t in posts:
                try:
                    m = await t.fetch_message(t.id)
                    text = " ".join(c.content for c in m.components if hasattr(c, "content")) or m.content
                    author = m.author.id
                except discord.HTTPException:
                    text, author = "", t.owner_id
                if author != client.user.id:
                    humans.append(t.name)
                backup["posts"].append({"id": t.id, "name": t.name, "owner": t.owner_id,
                                        "tags": [x.name for x in t.applied_tags], "text": text})
            print(f"#{forum.name} ({forum.id}): {len(posts)} posts, {len(humans)} not by the bot {humans}")
            if humans:
                print("STOP: people wrote posts here; not deleting.")
                rc = 2
                return
            if not go:
                print("Dry run. Run again with `go` to back up and delete it.")
                return
            out = ROOT / "backups" / f"hq_handbook_forum_{time.strftime('%Y-%m-%d_%H%M%S')}.json"
            out.parent.mkdir(exist_ok=True)
            out.write_text(json.dumps(backup, indent=1), encoding="utf-8")
            print("backup:", out)
            await forum.delete(reason="Staff HQ v3: the handbook is one card now (Kian OK 2026-12-05)")
            print("deleted the old handbook forum")
        except Exception as e:  # noqa: BLE001
            print("ERROR", e)
            rc = 1
        finally:
            await client.close()

    await client.start(env()["DISCORD_TOKEN"])
    return rc


if __name__ == "__main__":
    sys.exit(asyncio.run(main(len(sys.argv) > 1 and sys.argv[1] == "go")))
