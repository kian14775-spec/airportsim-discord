"""Live self-test against the real server (run while the bot runs; safe, staff-only side effects).

Checks: who can see what (step 8: everyone vs staff; Traveler is a badge), the bot's role height,
inbox ticket post + tag changes + close, party voice create/remove, panels present.
The test ticket post and party channel are deleted again at the end.

Layout ids come from the same place the bot reads them (asbot/paths.py STATE, via sync.load_state):
the volume on Railway; on the PC seed/state, the copy that ships to the bot.
"""
import asyncio
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.stdout.reconfigure(encoding="utf-8")

import discord  # noqa: E402
from dotenv import load_dotenv  # noqa: E402

from asbot import db  # noqa: E402
from asbot.layout import sync  # noqa: E402
from asbot.paths import STATE  # noqa: E402

results: list[tuple[bool, str]] = []


def check(ok: bool, text: str):
    results.append((ok, text))


def perms_for(ch: discord.abc.GuildChannel, roles: list[discord.Role]) -> discord.Permissions:
    """Effective permissions for an imaginary member holding `roles` (Discord's algorithm)."""
    g = ch.guild
    base = discord.Permissions(g.default_role.permissions.value)
    for r in roles:
        base.value |= r.permissions.value
    if base.administrator:
        return discord.Permissions.all()
    ow = ch.overwrites
    e = ow.get(g.default_role)
    if e:
        a, d = e.pair()
        base.value = (base.value & ~d.value) | a.value
    allow = deny = 0
    for r in roles:
        o = ow.get(r)
        if o:
            a, d = o.pair()
            allow |= a.value
            deny |= d.value
    base.value = (base.value & ~deny) | allow
    return base


async def run(client: discord.Client):
    g = client.get_guild(int(os.environ["GUILD_ID"]))
    state = sync.load_state(g.id)
    print(f"layout ids: {STATE / f'ids_{g.id}.json'} ({len(state)} keys)")
    if not state:
        check(False, f"no layout ids in {STATE} (see asbot/paths.py)")
        return
    ch = lambda k: g.get_channel(state.get(f"ch:{k}"))
    traveler = g.get_role(state["role:verified"])
    unverified = discord.utils.get(g.roles, name="Unverified")
    mod = g.get_role(state["role:moderator"])
    public = ["welcome", "announcements", "devlogs", "socials", "chat", "media", "liveries", "rp_servers", "support", "feedback",
              "create_party"]
    # applications, leads, creators_room: deleted by Kian 2026-12-05 (staff work moves to Staff HQ)
    staff = ["staff_chat", "stats", "inbox", "log_security", "log_mod", "log_messages"]

    for key in public + staff:
        c = ch(key)
        if c is None:
            check(False, f"#{key} missing")
            continue
        # Step 8 front door: Discord's rules screen + Onboarding are the gate, so a plain member (no Traveler)
        # sees every public channel; Traveler is only a "Roblox linked" badge.
        anyone = perms_for(c, [])
        ver = perms_for(c, [traveler])
        stf = perms_for(c, [traveler, mod])
        if key == "welcome":
            check(anyone.view_channel and not anyone.send_messages, "everyone can read #welcome, can't type")
        elif key in public:
            check(anyone.view_channel, f"everyone can see #{c.name}")
        else:
            # 2026-12-05: staff + logs moved to Staff HQ; the old channels sit in the locked main ARCHIVE
            check(not anyone.view_channel and not ver.view_channel and not stf.view_channel,
                  f"#{c.name} is archived (hidden from members and mods)")
    for key in ("announcements", "devlogs", "socials", "support"):
        check(not perms_for(ch(key), []).send_messages, f"members can't post in #{ch(key).name}")
    check(perms_for(ch("chat"), []).send_messages, "members can chat in #chat")
    check(perms_for(ch("feedback"), []).send_messages, "members can make posts in #feedback")
    pot = ch("honeypot")
    check(pot is not None and perms_for(pot, []).send_messages, "#dont-post-here exists and catches posts")

    me = g.me.top_role
    for key in ("verified", "ping_announcements", "ping_devlogs", "ping_socials", "ping_polls", "ping_hiring",
                "plat_pc", "plat_mobile", "plat_console", "plat_vr"):
        r = g.get_role(state[f"role:{key}"])
        check(r < me, f"bot can give @{r.name}" + ("" if r < me else " -> MOVE THE BOT'S ROLE ABOVE IT"))
    if unverified:
        check(unverified < me, "bot can remove @Unverified" + ("" if unverified < me else " -> MOVE THE BOT'S ROLE"))

    # 2026-11-16 systems: Staff Duty rooms, the live counter, events, promotions (need /layout apply after deploy)
    for key in ():                       # leads + creators_room deleted by Kian 2026-12-05
        c = ch(key)
        check(c is not None, f"#{key} exists" + ("" if c else " -> run /layout preview + apply"))
        if c is None:
            continue
        if key == "live_count":
            p = perms_for(c, [traveler])
            check(p.view_channel and not p.connect, "members see the player counter but can't join it")
        else:
            check(not perms_for(c, [traveler]).view_channel, f"#{c.name} is hidden from members")
    gp = g.me.guild_permissions
    check(gp.administrator or gp.manage_events, "bot can make Discord events (Manage Events)")
    check(gp.administrator or gp.view_audit_log, "bot can read the audit log (Staff Duty actions)")
    for key in ("moderator", "trial_mod", "support_team", "qa", "pr_team"):
        r = g.get_role(state.get(f"role:{key}") or 0)
        if r:
            check(r < me, f"bot can promote/demote @{r.name}" + ("" if r < me else " -> MOVE THE BOT'S ROLE ABOVE IT"))

    for key in ("welcome", "support", "stats"):
        found = None
        async for m in ch(key).history(limit=25):
            if m.author.id == g.me.id and m.flags.components_v2:
                found = m
                break
        check(found is not None, f"{key} card posted (new layout)")

    inbox = ch("inbox")
    pinned = [t for t in inbox.threads if t.flags.pinned]
    check(any("How the inbox works" in t.name for t in pinned), "inbox guide pinned")
    tag = lambda n: next(t for t in inbox.available_tags if t.name == n)
    made = await inbox.create_thread(name="[self-test] ticket flow", content="Automatic test, ignore.",
                                     applied_tags=[tag("Open")])
    th = made.thread
    await th.edit(applied_tags=[tag("Waiting"), tag("Claimed"), tag("Urgent")])
    th = await client.fetch_channel(th.id)
    check({t.name for t in th.applied_tags} == {"Waiting", "Claimed", "Urgent"}, "ticket tags switch")
    await th.send("[self-test] member message")
    await th.send("// [self-test] staff note")
    from asbot import transcripts
    n = await transcripts.archive(999999, th, g.me.id)
    check(n >= 2 and len(transcripts.pages(999999)) >= 1, "closed ticket chat stored for the viewer")
    db.run("DELETE FROM ticket_messages WHERE ticket_id=999999")
    await th.delete()
    try:
        await client.fetch_channel(th.id)
        check(False, "closed ticket removed from inbox")
    except discord.NotFound:
        check(True, "closed ticket removed from inbox")

    hub = ch("create_party")
    vc = await g.create_voice_channel("[self-test] party", category=hub.category, overwrites=hub.overwrites)
    check(perms_for(vc, [traveler]).connect, "party channel joinable by members")
    await vc.delete(reason="self-test")
    check(True, "party channel removed")

    polls = g.get_role(state["role:ping_polls"])
    await g.me.add_roles(polls, reason="self-test")
    await g.me.remove_roles(polls, reason="self-test")
    check(True, "bot can give/remove a ping role it sits above")

    # Staff HQ: without this base permission no slash command exists for non-admin staff (found 2026-12-10;
    # Kian is admin, so he never saw it). The layout tool does not manage @everyone's base permissions.
    import yaml
    hq_id = ((yaml.safe_load((ROOT / "config" / "bot.yaml").read_text(encoding="utf-8")) or {}).get("hq") or {}).get("guild_id")
    hq = client.get_guild(int(hq_id)) if hq_id else None
    if hq:
        check(hq.default_role.permissions.use_application_commands,
              "Staff HQ: staff can use slash commands (@everyone has Use Application Commands)")


async def main():
    load_dotenv(ROOT / ".env")
    client = discord.Client(intents=discord.Intents(guilds=True))

    @client.event
    async def on_ready():
        try:
            await run(client)
        except Exception as e:  # noqa: BLE001
            check(False, f"crashed: {type(e).__name__}: {e}")
        finally:
            await client.close()

    await client.start(os.environ["DISCORD_TOKEN"])
    for ok, text in results:
        print(("PASS " if ok else "FAIL ") + text)
    print(f"\n{sum(ok for ok, _ in results)}/{len(results)} passed")


if __name__ == "__main__":
    asyncio.run(main())
