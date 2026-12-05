# Front door fix - plan (2026-12-05, s31) - PLAN ONLY, nothing changed on Discord

Kian: "#rules-and-verify gone (floats outside a category), people report Travelers can't see channels like bot
commands, most members unverified + dead accounts, joining must be easy so nobody leaves."

## Live read (read-only REST, 2026-12-05 ~12:00 UTC; raw dump in the session scratchpad, not in the repo)
- 2,222 people + 1 bot. Traveler 1,537 · no Traveler 685 (31%): 558 joined 90d+ ago, 82 30-90d, 13 7-30d, 32 this week.
- No roles at all: 653. Discord Prune count (no roles + inactive): 7 days 447, **30 days 376**.
- New front door works: 19 joined since 12-04 17:42 UTC, 19/19 passed the rules screen + Onboarding, 0 pending.
  13 of the 19 skipped Link Roblox -> they count as "unverified" although nothing is wrong. That is why the number grows.
- verification_level 3 = HIGH: a new member can't type for their first 10 minutes.
- Permissions: every public channel is open to @everyone EXCEPT **#bot-cmds** (@everyone deny View, Traveler allow).
  Cause: #bot-cmds is staff-made and not in layout/server.yaml, so the step-8 part-2 preset switch never touched it.
  Also Onboarding puts only the 10 default channels in a new member's list: #bot-cmds and #lounge (voice) are not in it.
- #bot-cmds use, last month: 14 messages (Bloxlink 5, gone; esmBot 1, a user app). launch.py ARCHIVE_NAMES archives it.
- No category: #dont-post-here (honeypot, on purpose at the top) + #rules-and-verify (= Discord's Community rules
  channel, 1 bot message from 10-26: Welcome + Link Roblox + pings/platform menus).
- Discord rule: a Community server must have a rules channel (it can be switched to another channel, not removed).

## Plan (Claude's picks) - order matters
1. **Prune once** (needs Kian's yes: it kicks): Discord Prune, 30 days, no-role members only (~376). Kick, not ban;
   they can rejoin with any invite; their messages stay. Member count ~2,223 -> ~1,847. MUST run before step 2.
2. **Everyone is a Traveler**: the bot gives Traveler the moment someone passes the rules screen; backfill everyone
   without it. "Unverified" stops existing. Roblox link = optional, lives on /profile (Link Roblox button) + welcome DM;
   still sets the nickname. Code: verify.py (give on accept, link no longer = role), guard raid button
   "Kick unverified joins" -> "kick joins from the last N minutes", pulse, tickets "verified" mark -> read the link
   table, staffcmds public check, selftest rule, hiring text (bot.yaml:427).
3. **#rules-and-verify -> #rules**: rename (same id, Discord's rules setting stays valid), move to the top of AIRPORT
   SIMULATOR, one clean card (banner + the same 8 rules as the door), no buttons/menus. Pings + platform = Discord's own
   "Channels & Roles" (Onboarding). Alternative if Kian wants it fully gone: point Discord's rules setting at
   #announcements (only if Discord accepts; that channel then shows the rules icon) and delete the channel.
4. **#bot-cmds open to everyone**: add it to layout/server.yaml (never hand-made again), @everyone view, add #bot-cmds +
   #lounge to the Onboarding default channels, drop it from launch.py ARCHIVE_NAMES.
5. **Verification level HIGH -> MEDIUM** (account 5+ min old, no 10-minute wait in our server). Raids stay covered by
   Guard lockdown + AutoMod + the honeypot + the Control Tower.
6. Text: welcome DM ("You're verified" -> plain welcome, "pick your pings" -> Channels & Roles), hiring eligibility.
7. Check: permission matrix for a brand-new member (every public channel visible + in their list), selftest, tests,
   Kian joins with an alt once (or watch the next real joins in HQ #member-log).
