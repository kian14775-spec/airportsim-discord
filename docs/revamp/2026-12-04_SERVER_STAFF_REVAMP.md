# Server + staff revamp: audit and plan (2026-12-04, s28)

Status: PLAN ONLY. Nothing changed on Discord. Kian picks, then we build in phases.
Mini version for Kian: the artifact "AS Discord Revamp Pitch" (Claude Coding/Discord Server Revamp/pitch_2026-12-04.html).

## 1. Audit (read-only, bot token, 2026-12-04)

Bot is in 2 servers: Airport Simulator (main) + "AS | STAFF HUB". The QA server Kian mentions is NOT visible to the
bot (never invited), so it was not audited. Raw dumps: session scratchpad audit.json / activity.json (not kept).

### Main server (1347984080842788914)
- 2,200 humans, ~195 online. Community + Discoverable on. Verification level 3, explicit filter 2, 2FA for mods on.
- 43 channels: 21 live + 15 old Ticket Tool channels in ARCHIVE (last messages 41-93 days ago) + 6 categories.
- Discord Onboarding: OFF (0 prompts). Rules Screening: not used. Gate = Traveler role from our Roblox-bio verify.
- Unverified (no Traveler): **671 = 30%**. By join age: 558 joined 90+ days ago, 82 30-90 d, 31 under 30 d.
  653 of them have no roles at all. The pulse verify-reminder DM (live since 11-16, once per member) has already
  reached this group, so most are dead or lurking accounts, and the Roblox-bio code is a heavy step for kids on mobile.
- What unverified see: only #rules-and-verify. Everything else needs Traveler.
- Activity, last 30 days: **755 human messages, 83 different posters (3.8% of members)**. #general 356, #media 86,
  #staff-chat 81, #leads 37, #alerts 23 (staff chatting in an alert channel), forum threads the rest.
  One staff member (uhxylor) wrote 265 = 35% of every human message.
- AutoMod: 7 native rules on (custom words, flagged words, spam content, profile names, invites, scam links, mentions).

### Roles (main): 32 roles
- Administrator permission on: `*` (3 people: verse_3d, thatoneguy43, kiandevelops), Admin (4: verse_3d,
  theearloflemsip, uhxylor, wandaviision). 6 different people can do anything. Biggest security risk in the server.
- Trial Moderator (0 people) has Ban; Server Moderator (5) does not. Upside down.
- Roles back after the 10-26 cleanup: ARFF Commissioner (1), Leg (1). Unverified (0 members, unused).
- Owner = Founder (same 2 people), Co Owner (2): 3 layers that mean the same thing.
- Staff 26 people with a staff role. **14 of 26 wrote nothing anywhere in 30 days.** QA: 13, 9 silent
  (QA work happens in game and can't be seen from Discord, which is itself a gap).

### AS | STAFF HUB (1515668090619428917)
- 24 humans, 19 channels in 6 categories (Central, QA, QA Mentorship, Moderation, Moderation Mentorship, Utility).
- 10 messages in 30 days. Most channels silent 47-154 days. Live: QA discussion (today), bug-reports (5 d).
- Its own role set (CEO, Head of Moderation, Head of QA, Moderator, Mentor/Mentee, LOA, Tester Of The Week,
  Stage 2 Passed) that doesn't match the main server's names (Owner, Server Moderator...). LOA role: 0 people.
- Verification level 0, no 2FA: fine for a private server, but staff there hold real power in main.

### What the bot already does (so the plan upgrades, not rebuilds)
guard.py (spam, fake links, hacked accounts, raids, anti-nuke, status card), strikes.py (warn ladder), tickets.py
(DM tickets + fix-it-first answers), radar.py (same problem x3 -> alert), duty.py (points, board, breaks, Monday
close, check-ins, promotions), bugs.py (QA loop), staffapps.py, modlog/auditlog (3 log channels), pulse.py (verify
nudge), creators.py, events.py. Kian's feeling "nobody does their job" matches the data, and the duty system exists
since 11-16 but staff don't use it much and it can't see QA in-game work.

## 2. Problems, ranked
1. 6 people with Administrator (+ `*` role nobody can explain). One hacked account = server gone.
2. 30% unverified; the verify step is hard (Roblox bio code) and the gate is a channel, not Discord's own flow.
3. 14/26 staff inactive; no time zones, no LOA in use, no view of in-game work (QA), no consequences ladder anyone sees.
4. Staff spread over 3 servers (main STAFF + LOGS categories, STAFF HUB, QA server) with 2 role naming schemes.
5. Main server carries 21 staff/log/archive channels members never see; 15 dead ticket channels.
6. Quiet community: 83 posters/month. Revamp must make joining + first message easy, not add channels.
7. Role clutter: 32 roles, upside-down mod perms, returned junk roles.
8. Alerts channel used for chat; alerts are per-event messages, not one card per incident.

## 3. Plan (pitches)

### P1 Front door: Discord's own rules + one-tap Roblox link
- Turn on Discord **Rules Screening** (members must press Agree before they can talk/react/DM). Native, works for
  100% of joins, no DM needed. Rules live there, not in a channel.
- Turn on **Onboarding**: 2 questions (platform, pings) + Server Guide (welcome, 3 to-dos, resource pages).
  Replaces #rules-and-verify entirely.
- Access: agreeing = full member access (Discord's "pending" blocks talking until they agree).
- Roblox link becomes **optional + rewarded**: "Sign in with Roblox" (official OAuth 2.0, openid + profile scopes,
  one tap, no bio code) served by the bot on Railway's free https domain. Reward: in-game Discord perk (DiscordPerks
  DataStore already built; needs Open Cloud key) + /profile + Livery of the Month entry. Old bio-code stays as backup.
- Welcome DM = nice extra (guide + link button), never the gate.
- Legacy 671: after the new gate is live, everyone who never agreed is "pending" only for new joins; old members get
  access as normal. Then after 30 days run Discord's own Prune (roleless + inactive 30 d) once, with a public note.
- Negatives: Discord says screening adds drop-off; content is visible to unlinked members (guard + AutoMod + honeypot
  cover spam); OAuth app must be made on Kian's Roblox account (he does that step); prune lowers the member count
  (social proof) so only inactive + roleless go.
- Why not DM-first: many users block DMs from server members, mass DMs from a new bot look like scam bots and can get
  the bot flagged, and a DM can't block access anyway.

### P2 Main server = 12 channels
START: (no channel; onboarding + rules screening)
AIRPORT SIMULATOR: announcements, updates (dev-logs + socials feed merged)
COMMUNITY: general, media, lounge (voice + join-to-create parties)
CREATE: liveries, airlines (rp-servers renamed)
HELP: support (card: instant answers + ticket), ideas-and-bugs
TRAP: dont-post-here (honeypot, top of list)
Everything staff/log/archive moves to Staff HQ (P3). bot-cmds goes (/help works anywhere). Old ticket channels:
export transcripts to the bot DB, then delete.

### P3 One Staff HQ server
- Rebuild "AS | STAFF HUB" into Staff HQ (bot is already admin there). Close the QA server after QA moves in.
- Layout: WELCOME (start-here, handbook), TEAM (announcements, chat, duty board), QA (test-sessions, bug-triage forum),
  CREATORS (content-plan, uploads), COMMUNITY (inbox forum = tickets, reports, appeals), LEADS (desk, staff-files),
  LOGS (alerts, actions, activity), ARCHIVE.
- Role sync: HQ is the source of truth. Give "QA" in HQ -> bot gives the hidden main role + updates the roster.
  Remove -> removed in both. One place to hire/fire.
- Mod actions happen from HQ cards by buttons; the bot executes in main. Nobody needs Ban/Kick perms in main.
- Negatives: staff need both servers; cross-server code (layout engine is single-guild today: needs a second
  layout file + state); migration window where tickets/logs move (do it in one evening, bot posts the new home).

### P4 Staff teams (cut to 4 + leadership)
- Leadership: Owner (2), Admin (max 2, no more Administrator for anyone else), Team Leads (1 per team).
- QA Team: Trial QA -> QA -> Senior QA. Job: test sessions, verify bugs. Measured by sessions + verified bugs.
- Creator Team (PR + Star Program merged): Creators (own TikTok/YouTube about the game) + Media (edits for the
  official accounts). Measured by posts linked/shared (creators.py already counts).
- Community Team (Support + Moderation merged, 3-5 people): handles only what the bot escalates: tickets the
  bot couldn't answer, member reports, appeals. Unknown answer -> "Ask the devs" button -> dev desk thread in HQ;
  the dev's answer is saved to the answer library so the bot answers it itself next time.
- No standalone moderator team: bot autopilot (P6) does the policing, Community Team reviews the edge cases.
- Developers: own role, not tracked by duty points.
- Negatives: fewer titles = fewer "rewards" to hand out (keep rank steps inside teams); merging Support + Mods needs
  a short handbook page each.

### P5 Staff Passport + accountability
- On hire, a 6-field form: time zone, country, usual hours, team, Roblox name, birthday month (optional).
- Passport card per person (HQ staff-files, one forum post each): local time now, team, start date, 7-day activity
  strip, streak, last action, LOA status, notes from leads.
- Activity = real work, not chat: tickets handled, bugs verified, test sessions (from the game, P7), videos posted,
  reviews done, plus on-duty time. Chat counts a little (capped).
- LOA button: dates + reason -> LOA role, targets paused, auto-return day, leads see it, member gets a "welcome
  back" DM. Over 30 days needs a lead OK.
- Inactivity ladder (automatic, visible): week 1 under target -> friendly DM; week 2 -> lead check-in card; week 3 ->
  "remove or keep?" card with one tap. The bot never removes anyone by itself.
- Weekly Monday report card in LEADS: who's green/amber/red per team, coverage by time zone (gaps at what hours).
- Optional phase: a small web dashboard served by the bot (Discord login, staff only), same data. Free on Railway.
- Negatives: tracking can feel like surveillance -> staff see their own "My week" and the same rules for all;
  numbers can be gamed -> count outcomes, caps per day; time zone is self-reported.

### P6 Moderation autopilot
- Honeypot channel at the top: anything posted -> delete everywhere + softban (ban/unban, 1 day of messages) +
  recovery DM + incident card with Undo. Staff/bots exempt.
- One incident = one card in HQ #alerts that updates as it grows (raid, hacked account, report, scam wave),
  with severity colour words and buttons (Undo, Ban, Timeout, Ignore). Resolved cards fold into a daily summary.
- Member reports: right-click message -> Report -> card to Community Team; 3 reports from different members on one
  message -> auto-hide + timeout until reviewed.
- Keep: guard spam/fake links/raid/anti-nuke, strikes ladder, AutoMod native rules as the backup layer when the bot
  is down. #alerts becomes bot-only (staff talk in threads under a card).
- Negatives: honeypot catches curious humans (warning text + softban not ban + Undo button); bot downtime =
  native AutoMod only (health watchdog already restarts).

### P7 Game <-> Discord (needs Studio + an Open Cloud key, later)
- In-game "Report player" -> HQ incident card (bot HTTP endpoint with a secret; Roblox servers can't post to Discord
  webhooks directly).
- QA test sessions logged from the game -> Passport activity.
- Linked-account perk in game (DiscordPerks DataStore, built) -> the reason to link Roblox.
- Game status auto-posts (server count, update live) already partly in news.py.

### P8 Quick fixes (do first, small)
- Administrator: only Owner role. Remove the `*` role. Admin role loses Administrator (gets specific perms).
- Fix Trial Moderator Ban; delete ARFF Commissioner, Leg, Unverified (empty/legacy) after Kian confirms.
- Archive ticket channels -> transcripts -> delete. Remove bot-cmds.
- Make the "Template" forum tag mod-only.

## 4. Order of work
1. P8 quick fixes (needs Kian's yes on each role) - 1 session.
2. P6 honeypot + incident cards - 1 session.
3. P3 Staff HQ build + role sync + move logs/tickets - 2 sessions.
4. P4 teams + P5 passport/LOA/ladder - 2 sessions.
5. P1 front door (needs Kian: Roblox OAuth app, Onboarding settings in Discord) + P2 layout - 1-2 sessions.
6. P7 game links - when Studio + Open Cloud key are ready.

## 5. Decisions Kian must make
- Separate Staff HQ server (recommended) or staff category in main?
- Merge Support + Moderators into Community Team, no standalone mods?
- Who keeps Administrator (recommend: the 2 owners only)?
- Roblox link optional (recommended) or still required?
- OK to prune inactive roleless members 30 days after the new front door?
- Invite the bot to the QA server so it can be audited/migrated?
