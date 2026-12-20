# How the bot is built

Python 3.12 + discord.py, runs 24/7 on Railway (free plan, volume at /data).

## Folders
| Path | What it is |
|---|---|
| `bot.py` | Starts the bot, loads every feature (cog), logging |
| `layout.py` | CLI: `preview` / `export [--perms]` the server layout; `apply --from-pc` only as a fallback (below) |
| `layout/server.yaml` | The whole main server: roles, sections, channels, permissions, forum tags |
| `layout/hq.yaml` | Staff HQ (the staff hub server), same engine; each server has its own file (`sync.layout_file`), an unknown server gets none |
| `config/bot.yaml` | Texts and settings: rules, FAQ answers, ticket topics, the numbers of the staff system (`hq:`) |
| `config/handbook.yaml` | The staff handbook, short pages in books. `tests/test_handbook.py` checks its numbers against the code |
| `config/hq_guide.yaml` | The other Staff HQ texts: #start-here, the Staff Agreement, what each rank may do, the guide cards |
| `asbot/ui.py` | The one visual style: palette + `card()`. Every message goes through it |
| `asbot/cards.py` | Components V2 cards: banner, sections, buttons inside one message |
| `asbot/core.py` | Shared helpers: settings, channel/role lookups by layout key, staff check, logs, Roblox API |
| `asbot/paths.py` | Where data lives (`DATA`, layout `STATE`) + the boot-time seed merge |
| `asbot/db.py` | SQLite on the volume (links, tickets, panels, applications...) |
| `asbot/panels.py` | Bot-owned messages that are posted once and edited in place |
| `asbot/starlink.py`, `asbot/robloxauth.py` | Linking a Roblox account: the star on an old Roblox game (works for everybody, public data, no key) + the codes from our website; Sign in with Roblox (OAuth, `verify.oauth_testers` only until Roblox approves the app, then `verify.oauth: true`) |
| `asbot/crew.py` | Staff HQ seats (pure rules): 3 departments, 4 ranks, who is above whom, finished tasks, the week, time off |
| `asbot/idcard.py` | The staff card picture (Pillow, drawn on demand) |
| `asbot/transcripts.py` | Closed-ticket history + the private viewer |
| `asbot/ticketlist.py` | The paged ticket browser (Open / Closed tabs) |
| `asbot/faq.py`, `asbot/ai.py` | Saved answers (with a topic = players find them in the Help Center, `helpcenter.load`); optional free-tier Gemini wording polish (off without a key) |
| `asbot/names.py`, `asbot/timeline.py` | Readable names on staff cards (`names.plain` = safe in any text); a member's history for the /staff lookup |
| `asbot/renamer.py` | Safe channel/thread renames (Discord allows 2 per 10 min) |
| `asbot/opencloud.py` | Roblox Open Cloud: game bans, DiscordPerks DataStore (needs a key) |
| `asbot/layout/` | Layout engine: model, planner (pure diff), executor, Discord backend, sync (state, preview, apply, backup) |
| `asbot/cogs/` | Features, one file each (below) |
| `seed/` | Shipped in the image: data for a fresh volume + ids new since the last deploy + one-off imports |
| `assets/banners/`, `assets/support_agent.png` | Card art (shipped). `assets/shots/` = source screenshots, PC only |
| `tools/` | PC scripts, not shipped: `selftest.py` (live permission/panel/ticket check), `automod_setup.py`, `roles_style.py` (role colours/order), `make_banners.py` |
| `tests/` | Offline tests: layout engine, sync (manual edits, backup, ids cache), seed merge, guard, logs |
| `deploy/`, `docs/` | Railway variable sync script; notes and audits (neither is shipped) |

## Features (`asbot/cogs/`)
| File | Feature |
|---|---|
| `verify.py` | Welcome message (rules, Link Roblox, role menus), the two ways to link a Roblox account (a star, or Sign in with Roblox), welcome DM |
| `webauth.py` | The bot's small public website: sign in with Roblox (from Discord or on the page itself, which ends with a code for Discord), privacy, terms, `/demo` with the video of a real sign-in for Roblox's review |
| `tickets.py` | Tickets: the player talks to the bot in DMs, staff answer in one post in Staff HQ #tickets. A Trainee's answer waits for the buddy; purchases and unbans wait for Kian or Dalz; private ones only they see. Password filter on member DMs |
| `devdesk.py` | The Dev Desk for Kian + Dalz: #dev-board (one post per item, buttons), #dev-desk live card, /dev, answers back into tickets, update day. Rules in `asbot/devboard.py` |
| `answers.py` | Saved answers: one form (/answer add, a ticket's menu, right-click a good answer), shown the way players see it, then a second name. Kian and Dalz save at once |
| `radar.py` | 3+ players with the same problem within an hour: Player Support is asked, a Senior signs, then it is on the support card |
| `staffcmds.py` | Quick `?` commands for staff in ticket posts and staff channels (`?help`) |
| `strikes.py` | Warn (right-click, /staff): the punishment grows by itself; from 24 h on a Senior signs |
| `news.py` | Announcements composer (can open prefilled), game status on the support card (Known issues = typed ones + public Dev Desk bugs), player count |
| `forums.py` | Ideas-and-bugs (votes, duplicates, digest), airlines (/rp), liveries contest board |
| `community.py` | Feedback votes + "your idea shipped", templates, contest start/end, lounge voice, perks |
| `profile.py` | /profile (and right-click > Apps > Profile): Roblox account, liveries, wins, airline, badges |
| `stats.py` | #stats in the main server: one live card with reports |
| `hub.py` | /help (members), /staff (look a member up, warn) |
| `modlog.py` | Logs -> #activity: messages (7-day text store, image copies, who deleted), one-line joins and leaves, boosts; names and voice only go on the timeline |
| `auditlog.py` | Audit log entries (staff action + who + reason) -> #actions, or #alerts when dangerous |
| `automod.py` | Reads every message and looks after the chat by itself: words, GIFs, ads, scams, fake links, spam, hacked accounts. Small things go quietly; every step has a Wrong button and the bot learns from it. Rules in `asbot/automod.py`, words and numbers in `config/automod.yaml` |
| `guard.py` | Raid lockdown (/lockdown), anti-nuke, setup check, live status card in #alerts |
| `pulse.py` | "Playing now" counter channel, one verify-reminder DM, question of the day, shot of the week, poll reminder, boost thank-you |
| `events.py` | Plan an event (My Desk, More): a Senior signs it, the bot does the Discord event, the post, the reminder, the recap |
| `creators.py` | Creators: link a channel, YouTube RSS (no key), new game videos in #socials with credit |
| `admin.py` | /layout preview / apply (admins), in the main server and Staff HQ |
| `hq.py` | Staff HQ seats: /seat, /day, right-click > Apps > Make tester, the roles that come with a seat (Staff HQ + main server), who sees which channel |
| `desk.py` | My Desk: one private card, one next thing to do, **Start**. Also /desk and the global `/staffcheck` (is this person real staff?) |
| `signoff.py` `missions.py` `growth.py` `mentor.py` `quiet.py` `exits.py` `people.py` `hiring.py` `asks.py` `teamsettings.py` `launch.py` `nextupdate.py` `qa.py` `retest.py` `qasessions.py` `tower.py` `reports.py` `records.py` `hqguide.py` | The staff system, see below. Each cog has its rules in `asbot/<same name>.py` |
| `health.py` | Watchdog restart, error replies |

## Commands
Members: `/help`, `/suggest`, `/bug`, `/rp create`, `/profile`, `/staffcheck`, `/rejoin`.
Staff need no commands: one button, **Start**, opens My Desk (pinned in #dashboard and #start-here, also `/desk`).
Shortcuts for staff: `/staff`, `/ticket ...`, `/answer ...`, `/sign`, `/records`, `/undo`, `?` commands in a
ticket, right-click a message: Warn, Report message, Save as an answer. Kian and Dalz: `/launch`, `/seat`, `/dev`, `/lockdown`.
Admins: `/layout`.

## Layout changes
The server layout is `layout/server.yaml`; the bot keeps "layout key -> Discord id" in `ids_<guild>.json`
and the yaml's names/topics at the last apply in `applied_<guild>.json`, both in `STATE` (`asbot/paths.py`):
the volume (`/data/state`) on Railway. **The volume is the truth.**

1. Edit `layout/server.yaml` (keep `key`; add old names to `was`), commit + `git push` (= deploy).
2. In Discord: `/layout preview`, read every line, then `/layout apply` (runs ON Railway).
3. Before changing anything, apply saves the current values of everything the plan touches (names, topics,
   every overwrite with its target and type, role settings, positions) to `/data/backups/layout_<utc>.json`;
   the newest 10 are kept. The "Done" reply names the file.

What apply owns, and what it leaves alone:
- **Permissions:** a channel's overwrites for `@everyone` and the yaml's own roles are set to the preset;
  overwrites for anything else (Server Booster, Admin, other bots, single members, any role not in the yaml)
  are never changed or removed, even when the same channel's perms are rewritten. A stray overwrite for a
  role the yaml *does* list is drift and is removed. The preview shows the exact change per target, e.g.
  `@Traveler: allow -attach_files; deny +mention_everyone` (`+x` = added to that list, `-x` = taken off it)
  and lists the overwrites left as they are.
- **Hand edits:** a channel/section name or topic changed in Discord is kept on every later apply until the
  yaml itself changes that field (the preview says `kept manual change: ...`; copy it into the yaml).
- **External roles:** `- {key: booster, name: Server Booster, external: true}` in `roles:` references a role
  Discord or another bot owns. It is matched by name (`was` works) among all roles, never created, renamed or
  edited; missing = an error in the preview. It can be used in presets, groups and `perms_extra`, and its
  overwrite is managed only on channels that name it. Listing a Discord-managed role without
  `external: true` is an error (the bot would otherwise make a duplicate).
- **`perms_extra:`** per channel, merged on top of the channel's preset (or its section's):
  ```yaml
  - key: chat
    name: general
    perms_extra:
      verified: {deny: [attach_files]}           # Traveler keeps the rest of the preset
      booster:  {allow: [attach_files, embed_links]}
  ```
  Per target, the extra `allow`/`deny` flags win and the preset's other flags stay; a target the preset
  doesn't name gets exactly these flags. To encode a hand-made perm, copy its exact flags from
  `python layout.py export --perms` (read-only). Member overwrites stay out of the yaml (they survive applies).

Applying from the PC (fallback only, e.g. the bot is down): `python layout.py apply --from-pc`. On the PC,
`STATE` is `seed/state/`, which can be behind the volume. Afterwards commit `seed/state/` and deploy:
on boot the volume gets the keys that are new in the seed. An existing key whose id changed (a channel the PC
re-made) needs that key in `seed/state/force_<guild>.json`, which boot applies once. Then run `/layout preview`
on Railway: it must say "Server already matches the layout."

Seed rules on boot (`paths.seed_once`): a fresh volume gets all of `seed/`; otherwise `applied_*` is copied
only when the volume has none, ids keys are added only when new in the seed (`seeded_<guild>.json` remembers
what was offered, so a key the volume dropped is not brought back), and nothing on the volume is overwritten.

## The staff system (2026-12-20)
Three departments (`qa` Quality Assurance, `support` Player Support, `media` Media & Communications), four ranks (`trainee`,
`junior` = Staff, `senior`, `head`), Kian and Dalz above. Keys never change, only words. `supervisor` and `ops` are old ranks
that still load, nobody gets them any more.
- **One next step.** `guide.steps(uid)` puts everything that waits for a person in order; `cogs/desk.py` shows the first one with
  one button. A button is `GoButton(act, arg)` = `asbot:go:<act>:<arg>`; pressing it calls `go_<act>` on Desk, else on the one cog
  that has it. After every result: back to the desk with one line about what happened.
- **Two names.** Everything a player sees, loses or is punished for goes through `signoff.add(kind, ref, maker, ...)`. `signoff.KINDS`
  says who signs, after how many hours more people are asked, and the words on the card. A signed thing calls `signed_<kind>` on
  the cog that has it, a sent-back one `back_<kind>`. The maker and the person it is about never sign. Nothing passes by itself.
  **Sign** carries a short number of the words on the card (`asbot:sig:<act>:<id>:<rev>`): other words than the ones somebody read =
  they read them again. Every card shows all of what goes out. `signoff.looks()` says in words who looks first ("Your buddy"), and
  names only people who exist.
- **A tester for a while** (`retest.is_temp`): right-click somebody in the main server, Apps, **Make tester**. A Quality Assurance
  seat without training, buddy or quiz: the setup, then fixes with steps. A fix is in the "live game" (everybody) or the "test game"
  (Kian or Dalz let them in first, the bot asks them by DM). The link of the test game is in the database, never in the code.
- **Tickets** never close while we owe the answer (`tickets.waits_for_us`). A Trainee's first 3 answers are read first
  (`missions.answers_read`), other tasks don't count for that. Blocking a player for spam takes 3 closes by 2 people. Someone took one
  and forgot it: free again after half a day. A report about somebody on staff is a private ticket from the first second, also
  when it comes from **Report message**; only `hqmod.is_boss` reads those, and no list or number shows that one exists.
- **A hacked staff account** (trap channel, scam, spam): `tower.staff_account` closes the seat at once, all rights are gone, they get
  "Is this still you?" and Kian or Dalz decides. Nobody else can open it again.
- **Finished tasks.** `crew.work(uid, kind, ref)` counts one (the same `ref` only once); the week = 3 days with one + 15 messages. `missions.TASKS` = every task.
- **Before the launch** (`core.launched()` is no) seats work, but nothing is posted in the main server and nobody is counted.
  `/launch` = one card that asks twice: test seats end, hiring opens, the main server's staff channels close.
  Somebody who got Director or Founder in Staff HQ by hand is not a boss for the bot: the launch card says so first.
- **Plans `staff-hq-1` and `staff-hq-2`** (config/planner.yaml) put the layout of Staff HQ in at the first start of this code. The
  second one finished the first, which stopped at a kind of channel discord.py can't read. So never use `guild.fetch_channels()`:
  it fails for the whole server when there is one such channel (Staff HQ has `server-hub`). Read raw, like `delete_category`.
- Questions of the try-outs and the quiz are private: they are not in this repo. Kian adds the file on the launch card.
- **Tests play it:** `tests/world.py` is a pretend Discord in memory. The real bot runs in it and people press real buttons
  (`tests/test_journey_*.py`). It refuses what Discord refuses: too long, too many parts, no right to do it.
  `tools/look.py` makes pictures of the cards.

## Rules for new code
- Messages: `ui.card(...)` (or `core.embed`) only, never raw colours.
- Logs: `core.log_staff(guild, text, kind=..., event=...)` or `embed=core.log_card(...)`; kinds map to the 3 LOGS channels in `core.LOG_CHANNELS`; `logs: muted:` in config/bot.yaml switches events off. `timeline.add(user_id, kind, text)` adds a line to a member's history in the /staff lookup.
- Channels/roles: look up by layout key (`core.channel(guild, "inbox")`), never by name or id. The ids file is
  cached in memory and re-read only when it changes on disk.
- Long-lived buttons: persistent `custom_id` (`asbot:<feature>:...`), registered in the cog's `__init__`.
- Deploy: commit + `git push` to master (Railway deploys from the GitHub repo). Layout changes: see "Layout changes" above.
- Tests: `.venv\Scripts\python tests\<file>.py` for each file in `tests/` (or `pytest tests` after
  `pip install -r requirements-dev.txt`). Nothing in `tests/` connects to Discord.
