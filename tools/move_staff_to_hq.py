"""2026-12-05 (Kian: "move everything that shouldn't be in the main server to the staff hub, seating later"):
the main server's STAFF + LOGS channels go into a locked ARCHIVE category (same as Launch's archive step:
@everyone can't see it, Director + Founder can read, nobody types; messages are all kept). #bot-cmds stays
(members asked to see it). The emptied STAFF + LOGS categories are deleted. Tickets, logs and incidents already
go to Staff HQ through the config switches desks_live / logs_to_hq / tower_only.

    python tools/move_staff_to_hq.py        show what would happen (changes nothing)
    python tools/move_staff_to_hq.py go     do it (saves the old layout of these channels to backups/ first)
"""
from __future__ import annotations

import asyncio
import json
import sys
import time
from pathlib import Path

import discord

ROOT = Path(__file__).resolve().parents[1]
MAIN = 1347984080842788914
KEYS = ["staff_chat", "stats", "inbox", "log_security", "log_mod", "log_messages"]
CATS = ["staff", "logs_cat"]


def env() -> dict:
    return dict(line.split("=", 1) for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines() if "=" in line)


async def main(go: bool) -> int:
    ids = json.loads((ROOT / "seed" / "state" / f"ids_{MAIN}.json").read_text(encoding="utf-8"))
    client = discord.Client(intents=discord.Intents(guilds=True))
    rc = 0

    @client.event
    async def on_ready():
        nonlocal rc
        try:
            g = client.get_guild(MAIN)
            chans = [g.get_channel(ids.get(f"ch:{k}", 0)) for k in KEYS]
            cats = [g.get_channel(ids.get(f"cat:{k}", 0)) for k in CATS]
            arch = discord.utils.get(g.categories, name="ARCHIVE")
            print("ARCHIVE:", "exists" if arch else "will be made (hidden; Director + Founder read-only)")
            for k, c in zip(KEYS, chans):
                print(f"  #{c.name if c else k + ' (missing)'}: {c.category.name if c and c.category else '-'} -> ARCHIVE")
            for k, c in zip(CATS, cats):
                print(f"  category {c.name if c else k + ' (missing)'}: delete when empty")
            if not go:
                print("\nDry run. Run again with `go` to do it.")
                return
            backup = {"at": time.time(), "channels": {
                str(c.id): {"name": c.name, "category": c.category_id, "position": c.position,
                            "overwrites": {str(t.id): [o.pair()[0].value, o.pair()[1].value] for t, o in c.overwrites.items()}}
                for c in [*chans, *cats] if c}}
            out = ROOT / "backups" / f"move_staff_to_hq_{time.strftime('%Y-%m-%d_%H%M%S')}.json"
            out.parent.mkdir(exist_ok=True)
            out.write_text(json.dumps(backup, indent=1), encoding="utf-8")
            print("backup:", out)
            if arch is None:
                ow = {g.default_role: discord.PermissionOverwrite(view_channel=False)}
                for k in ("director", "founder"):
                    r = g.get_role(ids.get(f"role:{k}", 0))
                    if r:
                        ow[r] = discord.PermissionOverwrite(view_channel=True, read_message_history=True,
                                                            send_messages=False, send_messages_in_threads=False)
                arch = await g.create_category("ARCHIVE", overwrites=ow, reason="Staff work moved to Staff HQ (Kian)")
                print("made ARCHIVE")
            for c in chans:
                if c and c.category_id != arch.id:
                    await c.edit(category=arch, sync_permissions=True, reason="Moved to Staff HQ (Kian)")
                    print("moved", c.name)
            await asyncio.sleep(2)
            for c in cats:
                c = g.get_channel(c.id) if c else None
                if c is None:
                    continue
                if c.channels:
                    print(f"kept category {c.name}: still has {[x.name for x in c.channels]}")
                else:
                    await c.delete(reason="Empty after the move to Staff HQ (Kian)")
                    print("deleted empty category", c.name)
            print("done")
        except Exception as e:  # noqa: BLE001
            print("FAILED:", e)
            rc = 1
        finally:
            await client.close()

    await client.start(env()["DISCORD_TOKEN"].strip())
    return rc


if __name__ == "__main__":
    sys.exit(asyncio.run(main(len(sys.argv) > 1 and sys.argv[1] == "go")))
