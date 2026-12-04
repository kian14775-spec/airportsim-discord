# Server + staff revamp: audit and plan (2026-12-04, s28)

Status: PLAN ONLY. Nothing changed on Discord. Kian picks, then we build in phases.
**READ PART 9 ("Final pass", bottom) FIRST: it WINS over every earlier section (no rewards/status tiers, Staff of the Week, new build order).**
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

---

# v2 (2026-12-04, s28b): Kian's notes on the pitch, folded in

Kian: "go, as long as it passes your check". Changes he asked for:
- Corporate chain of command. Kian = top of the Discord side; Dalz + owners = Founders, focus on dev.
- Professional, on-subject role names. A face/ID card per staff member.
- Main layout keeps **announcements, dev-logs, socials** as 3 channels (no merged "updates").
- Creative incident cards, staff monitoring (time zones, activity), shifts / clock in-out, points,
  weekly requirements that aren't boring, a plan for quiet weeks, the QA side (test sessions, QA cards).
- No loopholes, nothing half done. Easy pitch for his final go. Build NOTHING before that go.

## v2.1 Chain of command (theme: the server runs like an airline)
| Grade | Seat | Who | Power |
|---|---|---|---|
| F | Founder | Dalz + game owners | Game + dev. Administrator. Not tracked. |
| 7 | Director of Operations | Kian | Top of the Discord side. Administrator. Hires/fires Heads, owns rules + handbook. |
| 6 | Operations Manager | 0-1 deputy (optional) | Covers when Kian is away. No Administrator. |
| 5 | Head of QA / Head of Community / Head of Media | 1 each | Run a department, approve promotions to Senior, staff files. |
| 4 | Supervisor (per dept) | 1 per 3-6 staff | Runs a crew: sessions, check-ins, approvals. |
| 3 | Senior | | Mentors trainees, can host/confirm. |
| 2 | Staff | | The core rank. |
| 1 | Trainee (14 days) | | Buddy + checklist. |
Developers keep their own role outside the ladder (press Fixed, see the dev queue, not tracked).

Titles per department (grade 1 -> 5):
- QA: Cadet Tester -> Test Pilot -> Senior Test Pilot -> QA Supervisor -> Head of QA
- Community (support + safety merged): Trainee Agent -> Community Agent -> Senior Agent -> Community Supervisor -> Head of Community
- Media: Trainee Producer -> Media Producer -> Senior Producer -> Media Supervisor -> Head of Media
- Partner Creators (Star Program, own channels) = members with perks, NOT staff, no targets.

Escalation path: Staff -> Supervisor -> Head -> Ops Manager -> Director -> Founders (only game/money).
Appeals always go one level ABOVE the person who acted, never back to them.

Roles: full ranks live in HQ. Main shows only: Founder, Director, Management, QA Team, Community Team,
Media Team, On Duty (hoisted, bot-only), Partner Creator, Booster, VIP, Livery of the Month, ping roles.
HQ rank -> main team role mirrored by the bot (one place to hire/fire). Administrator: Founders + Director.
Staff get NO ban perms in main: mod actions are bot buttons, rate-limited (5 bans/h per person -> freeze + SEV-1).
Server setting: 2FA required for moderation.
Migration: everyone keeps their seat (moderator/trial_mod/support_team -> Community, qa -> QA,
pr_team -> Media, star program -> Partner Creator). Kian assigns Heads/Supervisors.

## v2.2 Crew ID card
- PNG made by the bot (PIL), airport crew-badge look, department colour band.
- Shows: photo (Roblox headshot if linked, else avatar), name, staff no. AS-0042, title + department,
  home time zone + live local time, since, status tier, 7-day strip (on / off / leave), up to 4 stamps (badges).
- /id @staff in HQ (full). In main: /staff @user = slim public card (name, team, title) so members can
  check that someone really is staff (stops impersonation scams).
- Private: time zone only. No real names, ages, countries required (many staff are kids).
- Who sees stats: yourself, your Supervisor, your Head, the Director.

## v2.3 Shifts: Sign on / Sign off (builds on the existing Go on duty button)
- Duty board button or /signon. Gives the On Duty role in main (members see who's working now).
- New tickets / incidents ping on-duty staff first.
- Idle check: no action for 45 min -> "Still on?" DM button; no answer in 10 min -> auto sign-off,
  shift trimmed back to the last action. Shift cap 4 h, then re-confirm.
- Hours never earn Miles on their own. They feed coverage: the 24 h heatmap of who is usually on.
- Red hours (nobody usually on) are shown on the board; signing on in a red hour + doing work = "Night Owl" bonus.
- No fixed rota (volunteers, school). Supervisors can post an optional rota if a team wants one.

## v2.4 Miles + status (points renamed)
- Same rules as today's duty points (already capped), renamed Miles.
- Monthly status from Miles: Blue / Silver / Gold / Platinum. Shown on the ID card.
- Perks: card colour + stamp; Gold+ early test builds / sneak peeks; Platinum = Crew of the Month
  shortlist + shout-out in #announcements; status kept for the next month.
- Manual credit: reason required, max 10 Miles per giver per week, shown in the weekly report.

## v2.5 Weekly flight plan (requirements that aren't boring)
- Tiny weekly floor per grade (start: Trainee = checklist, Staff 8, Senior 12, Supervisor = 1 crew check-in + 1 session/brief).
- Quiet-week mode: if the work that existed this week (tickets, bug posts, incidents) is below a line,
  the week is auto-marked Quiet -> floors halve and the Missions board fills up.
- Missions board: claimable jobs with Miles, most made by the bot from real gaps:
  unanswered #support posts > 6 h, bugs with 1 repro, untagged bug posts, FAQ answers missing,
  "clip the new update", "test the A320 doors on mobile". Claim lock 48 h, proof needed, approved one level up.
- Team goal bar per department (e.g. QA: 30 confirmed bugs this month) -> everyone in the team gets a bonus stamp.
- Streak = on-time performance %: weeks green in a row. Exam season switch (Director): whole team floors -50% for a set window.

## v2.6 Leave, inactivity, lifecycle
- Leave button: dates + category (school/exams, holiday, personal, other). No back-dating.
  <=14 days auto-approved, 15-30 Supervisor, >30 Director. 3+ leaves in 60 days -> flagged to Supervisor.
  Floors pause; card shows "On leave until"; welcome-back DM on the day.
- Inactivity: 1 red week -> friendly DM; 2 -> Supervisor check-in card; 3 -> Head gets Keep / Final notice /
  Move to Alumni. The bot never removes anyone by itself.
- Lifecycle: Apply (dept form) -> Head/Supervisor Accept -> Trainee 14 days (buddy, handbook, 5-question DM quiz,
  shadow 2 sessions/tickets) -> promotion card when checklist done + 2 green weeks -> Staff -> Senior (Head approves)
  -> Supervisor (Director approves). Discipline: Note -> Warning -> Final -> Removal, in the staff file, appeal one level up.
  Resign button -> Alumni role (fast return within 90 days). On exit the bot removes every staff role in both servers
  + the Roblox test group rank.

## v2.7 QA (in HQ)
- Test session card: build, time (Discord timestamp = local time for everyone), slots "Join 3/8", focus checklist.
  Reminders 24 h + 15 min. At start a thread opens with a roll-call button. Log bug button -> form.
  End: debrief card to #dev-queue. Attendance Miles only with roll call + (>=1 item ticked or >=1 bug logged).
- QA bug card states: New -> Reproduced (2 testers, never the reporter) -> Confirmed (Senior+ sets severity)
  -> With devs -> Fixed (dev) -> Verified on the next build (another tester) -> Closed.
  Can't reproduce x3 -> Needs info -> auto-closed after 7 days. Duplicate merges into the original.
- Severity: S1 game-breaking / exploit / data loss (pings devs now, private), S2 major feature broken,
  S3 minor, S4 cosmetic. Exploits never go in public channels.
- Player bug posts in #ideas-and-bugs (bugs.py today) feed the same pipeline.
- #dev-queue: one pinned card, top bugs by severity x repro count, devs press Fixed.
- Supervisor spot-checks 1 in 10 confirmations; a wrong confirm takes the Miles back.
- Test place access through a Roblox group rank, removed automatically on exit. Leaking a build = removal.

## v2.8 Community + Media
- Tickets: first-reply target 2 h, escalation to Supervisor at 4 h. Miles only if the member replied
  (not self-made, not 1-message tickets). Close -> member rates 1-5 -> quality score on the card.
  "Ask the devs" button -> answer saved to the FAQ.
- Media: Monday brief made from the week's dev-logs ("what to clip"). Submit form (link, platform) ->
  Supervisor approves -> Miles + post in #socials.

## v2.9 Control Tower (incidents)
- #control-tower in HQ, one live card per incident, SEV-1..4, colour band, timeline
  Detected -> Contained (bot) -> Claimed -> Resolved, saved evidence, buttons Claim / Undo / Ban / Escalate / Resolve (note).
- SEV-1 (raid, nuke, hacked staff) pages Director + Heads + On Duty. SEV-2 scam wave / hacked member.
  SEV-3 user report. SEV-4 noise (folded into the daily report).
- Claim lock; idle 30 min after claim -> back to the queue. Only the claimer or a Supervisor+ resolves.
- Daily Ops report card 00:00 UTC: incidents, tickets, bugs, red hours.
- Honeypot (dont-post-here) + report button + 3-reporter auto-hide, as in v1.

## v2.10 Layouts
Main (11, +now-hiring while a round is open): dont-post-here | AIRPORT SIMULATOR: announcements, dev-logs, socials | COMMUNITY: general, media, lounge |
CREATE: liveries, airlines | HELP: support, ideas-and-bugs.
HQ: START (start-here, crew-notices) | CREW (crew-room, duty-board, missions, leave) |
QUALITY ASSURANCE (test-sessions, qa-bugs, dev-queue, builds) | COMMUNITY (tickets, reports, appeals) |
MEDIA (media-brief, media-submissions) | CONTROL TOWER (control-tower, ops-log) |
MANAGEMENT (management, staff-files, applications) | ARCHIVE.

## v2.11 Loophole check (each one has a fix in the design above)
chat farming (cap) · empty tickets (member reply + rating) · fake repro (2 testers, not reporter, spot-check, clawback) ·
AFK sign-on (idle check, active minutes, 4 h cap, hours earn no Miles) · leave dodging (no back-date, approvals, flag) ·
claim-and-sit (48 h / 30 min locks) · self-approval (always one level up) · friend approvals (approver on card, weekly audit sample) ·
hacked staff (no ban perms, rate limit -> freeze, 2FA) · build leaks (group rank auto-removed) · staff impersonation (/staff check) ·
quiet server (quiet-week mode) · bot down (AutoMod backup, Miles rebuilt from logs) · manual-credit abuse (reason, cap, report) ·
unfair bans (reason + evidence, appeal one level up) · kids' privacy (time zone only) · ex-staff access (exit removes everything).

## v2.12 Order of work (each step: tests + Kian checks before deploy)
1. Safety fixes in main (Administrator, "*", mod perms, junk roles, dead tickets) - 1 session
2. Staff HQ server + ranks + role mirror + migration - 2 sessions
3. ID card + sign on/off + Miles/status + leave + lifecycle - 2 sessions
4. QA: sessions, bug pipeline, dev queue (needs the bot in the QA server first to move its stuff) - 2 sessions
5. Control Tower: honeypot, incident cards, tickets SLA - 1-2 sessions
6. Front door (rules screening, onboarding, Roblox sign-in) + 12-channel main - 1-2 sessions
7. Missions board + Media brief + team goals - 1 session

---

# v2 part 2 (same day): Kian's extra notes, folded in
He asked: not overcomplicated, no "how does this work?", nothing cluttered; tutorials in fitting places;
hiring via a command that makes a temporary channel in main; applications through the bot; who reads them and when;
training / mentees (my call); promotions (my call); resigning; member activity; every situation and loophole thought through.

## S. Simple by design (the rules every system follows)
- A staff member learns 3 things: 1) Sign on when you work. 2) Handle the cards that ping you (the card says what to press).
  3) Keep your weekly bar green. Everything else (Miles, status, stamps, quiet weeks, missions made by the bot) is automatic.
- One home: **My Desk** (/desk, also a button on the duty board): your ID card, week bar, your open cards, missions,
  and the buttons Sign on/off, Take leave, Help, Resign. Replaces "My week".
- You only see your own team: HQ categories are per department, so a staff member sees about 10 channels, not 25.
- Same button language everywhere: green = do it, grey = other choice, red = danger, "?" = how this works (3 lines, private).
- Cut for simplicity: team goal bar, on-time %, Night Owl as a separate rule (now just a stamp). Exam season stays,
  but only the Director touches it; staff just see "floors halved this week".

## T. Help lives where you use it
- #start-here: the Handbook = one card with a topic menu (Getting started, Sign on, Cards, Miles, Leave, Promotions, Resign, Rules).
- Every working channel: one pinned "How this channel works" card at the top, max 3 steps.
- Every card: a "?" button with a 3-line private explanation of that card.
- Trainees: the training checklist IS the tutorial (learn by doing real work with a buddy).
- Can't find it? Ask in #crew-room; a Head answers and adds it to the Handbook (same loop as "Ask the devs").
- Members: the hiring card has "Is this for me?"; #support has "How to get help" on top.

## U. Hiring
1. Open: Heads (own team) and the Director run `/hiring open` (team, seats, close date max 14 days).
2. The bot creates ONE channel `#now-hiring` at the top of the AIRPORT SIMULATOR category (read-only for members),
   posts the team's card (what the job is, what you get, requirements, seats, closes <timestamp>, Apply, Is this for me?),
   pings the opt-in "Hiring alerts" role once, adds one line to #announcements.
   Two teams hiring = two cards in the same channel. When every round is closed, the channel deletes itself.
3. Apply button: instant eligibility check: 14+ days in the server, Discord account 90+ days, Roblox linked,
   no strike in 60 days, one application per round, 30-day wait after a "not this time". A fail says exactly why and when.
4. The form: 2 short pop-up pages (max 5 questions each, Discord limit) in the server, so closed DMs never block anyone.
   DMs are used for the receipt and updates; `/application` shows the status anywhere if DMs are closed.
   The form no longer asks exact age (privacy); Discord's own 13+ rule applies.
5. Where it goes: HQ #applications forum, one post per applicant, visible to that team's Supervisors + Head + Director only.
   Round 1 is BLIND: answers + facts (account age, active days, strikes), name hidden as "Applicant #12".
   Reviewers vote Yes / Maybe / No (No needs a one-line reason). "I know them" = step aside.
6. After close: the bot ranks by votes; the Head picks a shortlist (max 2x seats); names revealed.
7. Interview: the bot opens a private thread under #support (applicant + interviewer), 3 scenario questions from the team's bank,
   48 h window. QA's includes "spot the bug in this clip".
8. Decision: the Head presses Hire / Not this time. Supervisor+ seats need the Director. The Director gets an FYI card for every hire.
9. Everyone hears back (no ghosting): decisions due 7 days after close; daily reminder to the Head; day 10 goes to the Director.
   Not hired = kind DM + optional one-line feedback + the date they can apply again.
10. Hired = welcome DM + single-use HQ invite. HQ guard: anyone joining HQ who isn't on the hired list is kicked.
11. Privacy: applications deleted 90 days after the round. Cap 150 applications per round (closes early, says so).

## V. Training (Flight training, my call: yes, light, no separate training team)
- On HQ join: Trainee rank + team; the bot assigns a **Buddy**: a Senior in the same team, closest time zone, max 2 trainees each.
- 5 checks on My Desk (14 days): 1) set up your ID (time zone, Roblox) 2) read your team's 3 guide cards ("Got it")
  3) shadow 2 real tasks with your buddy 4) do 3 real tasks solo, buddy checks them 5) 10-min sign-off chat with the Supervisor.
- Trainee limits: can't resolve SEV-1/2 alone; first 3 tickets / confirms are co-signed by the buddy.
- One 7-day extension; not done after that = "not continuing" card to the Supervisor (kind DM, can reapply later).
- Buddy gets Miles + the Mentor stamp when the trainee graduates. Buddy silent 3 days = trainee reassigned automatically.

## W. Promotions
- Trainee -> Staff: automatic card when the 5 checks are done + 2 green weeks; the Supervisor presses Promote.
- Staff -> Senior: suggested card at 6 green weeks + Gold status once; the Supervisor recommends, the Head approves.
- Senior -> Supervisor: only when a seat is open: internal opening in #crew-notices, short form, Head + Director decide.
- Head: the Director picks. Ops Manager: the Director picks.
- On promotion: roles in both servers, new ID card, congrats post in #crew-notices. /org shows every seat (filled / vacant).
- Demotion only through the discipline ladder, by one level up, with a reason.

## X. Resigning and exits
- My Desk -> Resign: last day (today or a date within 14 days), optional reason, "Stay as Alumni?", confirm screen.
  No approval needed (volunteers can always leave). The Supervisor gets an FYI with a "Talk first?" button.
- Last day: every staff role removed in both servers + the Roblox test group rank, open claims handed back to the queue,
  ID marked "Former crew", Alumni role in main if wanted, optional goodbye post.
- Back within 90 days: /rejoin -> the Head approves -> same rank, no application, no training.
- Leaving HQ without resigning = resign after a 24 h grace period.
- Removal (fired): Head or Director via the staff file; no Alumni role; can't apply for 6 months.
- Supervisor/Head leaves: seat shows Vacant, the Director is pinged, their crew goes to the next level up until filled.

## Y. Members stay active (main)
- Kept: daily question, shot of the week, polls, Livery of the Month, "your bug was fixed" DMs.
- New: **Update Party** on update days: the announcement + a 1-hour in-game meetup hosted by Community/Media staff (event Miles).
- **Crew Spotlight** once a month in #announcements (Crew of the Month) so members see staff as real people.
- Fewer channels = every channel looks alive. Hiring alerts are an opt-in role, so being staff is something members aim for.

## Z. What if... (every situation, one answer)
| Situation | What happens |
|---|---|
| Applicant's DMs are closed | Form is in the server; /application shows status |
| HQ invite gets shared | Anyone not on the hired list is kicked from HQ |
| Alt account applies | Account + server age, Roblox link required; same Roblox = same person |
| Reviewer knows the applicant | Blind round 1 + "I know them" step-aside |
| Head never reviews | Daily reminders, day 10 -> Director |
| Member reports a staff member | Goes to that person's Head, never to them. About a Head -> Director. About the Director -> Founders |
| Two staff argue | Supervisor, then Head, noted in the staff file |
| Staff account hacked | SEV-1: staff roles stripped at once, frozen; restored after the owner proves 2FA is on |
| Buddy goes quiet | Trainee reassigned after 3 days |
| Head goes quiet | Director gets a card; their team goes to the Ops Manager / Director meanwhile |
| Director away | Ops Manager acts; if empty, Founders; SEV-1 still pages the Heads |
| Raid at 4 am, nobody on | Bot contains it alone (pause joins, kick, save evidence) and pages |
| Bot offline | Rules Screening + AutoMod still protect; buttons work again when it's back; Miles rebuilt from logs |
| Staff leaves HQ without resigning | Treated as a resign after 24 h |
| Promotion due while on leave | Waits until they're back |
| No hiring right now | No hiring channel exists; members can turn on Hiring alerts |
| Same person applies to two teams | One application per round; pick the team |
| 500 people apply | Eligibility filter + cap 150, round closes early and says so |
| Test build leaked | Removal + test group rank removed + Founders told |

## Fix after self-check: where approvals and applications live
- Forum/channel permissions are per channel, so "only that team sees it" needs one private channel per team:
  `qa-leads`, `community-leads`, `media-leads` (Supervisors + Heads of that team + Director). Applications are
  threads there; every approval card (leave >14 d, mission proof, promotion, check-in) lands there too.
  Rule for Supervisors: "if it needs your OK, it's in your -leads channel".
- The separate #leave and #applications channels are dropped (leave is a My Desk button).
- HQ categories per department are visible only to that department (+ Management), so each staff member sees ~10 channels.
- `#now-hiring` sits in main's AIRPORT SIMULATOR category only while a round is open.

---

# v2 part 3 (same day): Kian's feedback on rank names + ticket routing
Kian: "Test Pilot / Senior Test Pilot sounds stupid" (testers test the whole game); Agent / Producer "sounds weird".
Wants easy Junior / Senior style, not too many ranks. Also: work out what Support actually does, and sort tickets into
desks per team instead of one #inbox; "Send to dev team" just pings a dev, which is not efficient.

## Ranks (replaces the titles in v2.1)
- One ladder in every team: **Trainee -> Junior -> Senior -> Supervisor -> Head**. Title = step + team:
  QA Trainee, Junior QA, Senior QA, QA Supervisor, Head of QA; Support Trainee, Junior Support, Senior Support,
  Support Supervisor, Head of Support; Media Trainee, Junior Media, Senior Media, Media Supervisor, Head of Media.
- Trainee = first 14 days with a buddy (work checked). Junior = the normal staff rank. Senior = hard cases, buddy,
  hosts sessions, appeals (Support). Supervisor = leads 3-6. Head = runs the team, reports to the Director.
- HQ roles: 3 team roles + 5 step roles = 8 roles; the bot builds the title. Main: QA Team / Support Team / Media Team.
- The "Community" department is renamed **Support** (it's what they do). Main's COMMUNITY category keeps its name.

## What each team does
- QA: test sessions, reproduce bugs, verify fixes, member bug reports.
- Support: help tickets, purchase problems, player/member reports, what the bot flags in chat (SEV-3), FAQ upkeep;
  Seniors: appeals; with Media: Update Party.
- Media: clips, socials posts, Update Party, creator/partnership requests.

## Ticket desks (tickets.py today: DM relay + one #inbox forum, topics help/bug/purchase/report/other)
Member side stays the same (DM the bot, pick a topic, short form, instant answers first). Routing:
| Topic | Desk (HQ) | Who |
|---|---|---|
| Game help, Something else | help-desk (forum) | Support |
| Purchase problem | help-desk, tag Purchase | Support (Junior+) |
| Bug or glitch | NOT a ticket: a QA bug card in qa-bugs; "Ask the reporter" relays questions by DM; member gets state updates | QA |
| Report a player / member | reports (forum), proof link required | Support |
| Appeal a ban/strike | appeals (forum) | Senior Support+, hidden from the staff member who acted |
| Creator / partnership | media-leads | Media Supervisors |
| Report a staff member | private card to that person's Head (about a Head -> Director, about the Director -> Founders) | Management |
- Move button: re-posts the ticket in another desk with its history; the relay follows.
- Desk queue card pinned in each desk: waiting, oldest wait, on duty, "Take next ticket" (oldest the person may handle),
  "My tickets". Rescue bonus +1 Mile for a ticket waiting > 1 h.
- Timers, member-replied rule, 1-5 rating and transcripts as in v2.8 (transcripts already built).

## Ask a dev (replaces "Send to dev team" ping)
- Button on a ticket -> short form (what's needed, what was checked, Roblox name, evidence auto-filled).
- The bot searches the FAQ first and merges same requests.
- Creates a Dev request card in **#dev-desk** (renamed from dev-queue; the bug top-list card is pinned there too).
- Dev buttons: Answer (text relayed into the ticket + optional Save to FAQ), Done, Need more info. The dev never opens the ticket.
- Member gets "the developers are on it". Normal requests: one daily digest to devs, no pings. Urgent (data loss, exploit): ping now.
- Trainees need a buddy co-sign to send one. Reminder to the dev desk after 48 h.
- Loopholes added: cherry-picking easy tickets (Take next + rescue bonus); dev spam (form, FAQ check, merge, digest).

---

# v2 part 4 (same day): duties, fresh start, a dev desk for Kian + Dalz
Kian: the core staff systems are agreed. Next: exactly which team does which duty; current staff all REAPPLY
(fresh start, everyone removed when the new system launches); and a better way to get things to the devs.
There is no dedicated dev, only Kian and Dalz, and they want their own log so bug reports don't get lost across tickets.

## Who does what (duty -> team -> lowest rank)
| Duty | Team | Rank |
|---|---|---|
| Join test sessions, tick focus items, log bugs | QA | Trainee (buddy) |
| Reproduce bugs, verify fixes, player bug cards, Ask the reporter | QA | Junior |
| Set severity, host a test session, send a bug to the dev board | QA | Senior |
| Schedule sessions, spot-check confirms | QA | Supervisor |
| Help desk tickets, purchase tickets, reports, bot chat flags (SEV-3) | Support | Junior (Trainee co-signed) |
| Appeals, SEV-1/2 claims, save fixes to the FAQ | Support | Senior |
| Clips, socials drafts, Update Party (with Support) | Media | Junior |
| Post on official accounts, creator / partnership requests | Media | Supervisor |
| Weekly brief edits, Crew Spotlight | Media | Head |
| Hiring rounds, promotions to Senior, staff files | every team | Head |
| Rules, handbook, Heads, Supervisor promotions, exam season | Director | Kian |
| Dev board, updates, changelog, answers to dev items | Devs | Kian + Dalz |
| Policing chat, routing, timers, reminders, Miles, reports | the bot | automatic |
Channels: #announcements = Director + devs; #dev-logs = devs (draft made by the bot); #socials = Media.

## Fresh start: everyone reapplies
1. Build + test everything with only Kian (and Dalz) inside HQ. Nothing changes for current staff until launch.
2. Heads first: a private round (current staff + anyone Kian invites) for Head of QA / Support / Media. Kian picks.
   The Heads go through the systems before anyone else (they review the big round).
3. Launch day, one go:
   - A thank-you message to the current staff, the bot removes every old staff role in main + old servers,
     and old staff get a **Former staff** role (a thank-you, no power).
   - The big round opens for all 3 teams (#now-hiring appears, Hiring alerts ping, announcement).
   - Old staff apply like everyone else. The blind review keeps it fair; good past work can be mentioned in the answers.
     Anyone rehired gets a **Founding crew** stamp on their ID.
4. The gap (about 7-10 days until hires finish training basics): the bot autopilot polices chat, instant answers handle
   easy tickets, Kian + the Heads take the rest. Round length 7 days, decisions 3 days after close for this first round.
5. After the round: the old STAFF HUB is rebuilt as HQ (or replaced), the QA server closes, the old #inbox is archived.
Watch out: removing everyone at once can upset people -> the message thanks them, explains why (a new system, everyone
gets the same fair chance), and the round opens the SAME minute so it doesn't feel like a firing.

## Dev Desk (for Kian + Dalz) - replaces "Ask a dev" cards in a staff channel
Goal: devs see only things worth their time, all in one list, nothing forgotten, quick from a phone.
- HQ category **DEVELOPMENT** (devs; Heads can read): `#dev-desk` (one live board card + the daily digest) and
  `dev-board` (forum: one post per item).
- **Dev item** = one post: ID (DEV-123), type (Bug, Purchase fix, Question, Idea, Exploit), priority P1-P4,
  status (New -> Planned -> Doing -> Ready for update -> Shipped, or Won't fix), owner (Kian / Dalz / nobody yet),
  "reported by N players", links to the tickets / bug card / idea post, evidence.
- What can become an item (the noise filter):
  - QA bugs only after Reproduced + Confirmed (Senior+ presses Send to devs). Severity S1-S4 -> P1-P4.
  - Ask a dev from a ticket (form first, FAQ check, same requests merged into one item with a counter).
  - Ideas from #ideas-and-bugs that a Head approves (top votes).
  - Devs' own notes: `/dev add` from anywhere (even the phone): title + optional note -> item. This is the "I'll forget" fix.
- Devs act on the card: **I'll take it** (owner, so Kian and Dalz never do the same thing twice), Planned, Doing,
  Ready for update, Answer (Question items: the answer goes back into the ticket + optional Save to FAQ), Won't fix (reason).
- Notifications: P1 (exploit, data loss, game-breaking) = instant DM to both devs. Everything else = one daily digest DM
  at the time each dev picks ("3 new, 1 question waiting 2 days, 2 ready"). No pings in channels.
- `#dev-desk` board card (live): counts per status, P1 list, "Next update" list, "Waiting on Kian / on Dalz", oldest open item.
  `/dev mine` = a private list of your items.
- Update day: when the game updates (already detected), every "Ready for update" item becomes Shipped, the reporters +
  upvoters get the existing "fixed / shipped" DM, QA gets "verify these" cards, and the bot writes a **changelog draft**
  from the shipped items, opened in the existing /announce composer for #dev-logs. Devs edit and post with one press.
- Monday: an "Update planner" card suggests what to plan for Saturday (by priority + player count).
- Exploit items are private (devs + Head of QA only).
- Old `#dev-queue` / `#dev-desk` in the QA category is replaced by this category.

---

# v2 part 5 (same day): final self-check against the LIVE servers
Kian: plan everything, I (Claude) do everything (tutorials, info, setup); rank-ups must instantly tell people what's new
without cluttering channels; check the current server so nothing is wrongly "corrected"; only Kian + Dalz work in Studio.
Fresh read-only audit (audit2.json in the scratchpad, 2026-12-04): main 43 channels / 32 roles / 2,202 members,
STAFF HUB 25 channels / 17 roles / 25 members, 2FA-for-mods OFF in the hub.

## What the live check changed in the plan
1. **Staff already said the old points system is over-complicated** (#leads, 12-02: "you can't enforce 2 bans a week",
   "anything but activity requirements from moderation is just stupid", "it's over complicated").
   -> The weekly requirement is now just **"active on 3 days a week"**. A day counts when you did one real piece of work
   (ticket reply, bug repro/verify, session, clip/post submitted, incident, mission). Chat doesn't count. No quotas, never
   "X bans". Supervisors: 3 days + 1 crew check-in. Miles stay only for status + stamps (fun, never a requirement).
   Quiet weeks: missions always exist (the bot makes them: verify old fixes, FAQ gaps, clips); if a team had almost no
   incoming work, the bar drops to 2 days automatically. Exam season switch dropped (Leave covers it). Fewer rules.
2. The old hub already had Moderation/QA **Mentorship** categories, Mentor/Mentee roles, "Stage 2 Passed",
   "Tester Of The Week" (all quiet since summer). -> Replaced by the buddy + 5 checks and Crew of the Month / stamps.
3. **Developer role has 5 holders in main** (verse_3d, minwww, xdev_35476, blaze028515, kiandevelops) and Dalz
   (dalzzzz) doesn't have it. Kian says only he + Dalz work in Studio. -> Developer = Kian + Dalz only, bot-managed;
   the Dev Desk is visible to Developers only (+ Heads read). The other 4: Kian's call (ASK, don't touch).
4. **#bot-cmds is still used**: Bloxlink (has ADMINISTRATOR) and esmBot post there, members type /help.
   -> Our slash commands answer privately anywhere, so #bot-cmds isn't needed for us. Bloxlink: ASK Kian whether it's
   still used (our Roblox sign-in replaces it). Until then: remove its Administrator at the minimum.
5. **Co Owner** = verse_3d + kiandevelops; verse_3d also has Admin, "*" and Developer. ASK where verse_3d sits.
6. **Founder + Owner** are duplicates (starxzs, dalzzzz both). Keep Founder only.
7. Bug testing now happens in a separate QA server (hub #discussion 11-28: "that's our new server, report bugs in ...");
   the bot is not in it. -> Still needed before step 4 (QA).
8. #creators-room (Star Program, members not staff) stays in main, visible to Partner Creators only (members still see 11).

## Fewer channels (no clutter) - HQ trimmed
- #missions dropped (Missions = a button on My Desk + a count on the duty board). #builds dropped (build notes live on
  the test session card). media-brief + media-submissions = one forum **media-desk** (brief = pinned post).
- HQ final: START start-here, crew-notices | CREW crew-room, duty-board | QA test-sessions, qa-bugs, qa-leads |
  SUPPORT help-desk, reports, appeals (Senior+), support-leads | MEDIA media-desk, media-leads |
  DEVELOPMENT dev-desk, dev-board | CONTROL TOWER control-tower (Support + Heads), ops-log (Heads + Director) |
  MANAGEMENT management, staff-files | ARCHIVE (old hub channels, read-only 30 days, then deleted).
  = 19 channels; a Junior sees 7-9 of them, a Supervisor one more.
- Rules: info goes to DMs, My Desk or private replies, never a new channel. Nothing automatic posts in #crew-room.
  Staff-wide news only in #crew-notices. Temporary things (hiring channel, interview threads, session threads)
  clean themselves up. A new channel is only added if an old one goes.

## Rank powers (who can press what)
| | Trainee | Junior | Senior | Supervisor | Head |
|---|---|---|---|---|---|
| Team's everyday work (tickets, bugs, clips) | with buddy co-sign | yes | yes | yes | yes |
| Hard cases (appeals, SEV-1/2, severity, host sessions, send to devs, save FAQ) | - | - | yes | yes | yes |
| Approve: leave 15-30 d, mission proof, Trainee -> Junior | - | - | - | yes | yes |
| Discipline: Note, Warning | - | - | - | yes | yes |
| Discipline: Final, Removal (Removal of Supervisor+ = Director) | - | - | - | - | yes |
| Hiring rounds, Junior -> Senior, team handbook | - | - | - | - | yes |
| Leave > 30 d, Supervisor/Head seats, rules | Director only |
No staff rank gets Studio, game edit access, Administrator or ban permission in main (bot buttons only).

## Rank-up kit (instant, no clutter)
- On any rank change the bot sends ONE private DM card: "You're now Senior QA" + what's new (3 bullets) + the buttons
  you now have + who you report to + "Open your new handbook page". Same card appears on My Desk ("New for you", 7 days).
- The Handbook is rank-aware: it opens on your rank's page; higher pages unlock when you get there.
- #crew-notices gets one line ("🎉 x is now Senior QA"). Demotions: private DM only, never posted.
- If DMs are closed: My Desk shows it, and the bot says "check My Desk" in the duty board's private reply.

## Everything I (Claude) write and set up (staff + Kian write nothing; Kian approves the launch message)
Handbook (8 topics x rank pages) · 1 pinned "how this channel works" card per channel (~17) · the "?" text for every
card type (~20) · 15 rank-up kits (5 ranks x 3 teams) · 9 training guide cards (3 per team) · 3 application forms +
3 interview banks (6 scenarios each) · hiring cards · launch / thank-you / Former-staff messages · 7 ticket topic forms ·
canned replies · the coverage + Monday report wording · tests for every flow before Kian sees it.

## Mapping: every current channel + role (nothing deleted without Kian's OK at build time)
Main channels: rules-and-verify -> removed (Rules Screening + Onboarding) · announcements, dev-logs, socials -> KEEP ·
liveries -> KEEP · rp-servers -> rename airlines · ENGAGE -> rename COMMUNITY (general, media, lounge KEEP) ·
bot-cmds -> ASK (Bloxlink) · support, ideas-and-bugs -> KEEP · alerts -> HQ control-tower · actions + activity -> HQ ops-log ·
staff-chat -> HQ crew-room · stats -> HQ duty-board · inbox -> HQ desks · applications -> -leads threads ·
leads -> HQ management · creators-room -> KEEP (Partner Creators only) · 15 ticket-#### -> transcripts saved, then removed ·
NEW: dont-post-here, now-hiring (temporary).
Main roles: * -> removed · Admin -> removed (Administrator only on Founder + Director) · Founder KEEP, Owner -> merged
into Founder · Co Owner -> ASK (verse_3d) · Airport Board -> Management · Developer -> Kian + Dalz only (ASK about 4) ·
Server Moderator, Trial Moderator, Support Team, Public Relations Team, Quality Assurance -> replaced by
QA Team / Support Team / Media Team at the fresh start · Star Program -> Partner Creator · ARFF Commissioner, Leg -> ASK ·
Unverified -> removed (empty) · Ticket Blacklisted, Server Booster, Airport VIP, Livery of the Month, Traveler,
PC/Mobile/Console/VR, Announcements/Development/Social Media/Polls ping roles -> KEEP ·
NEW: Director, Management, On Duty, Former staff, Alumni, Hiring alerts. Bloxlink bot -> Administrator off (ASK: keep bot?).
Hub: every old channel -> ARCHIVE read-only 30 days, then removed; old roles (Chief Executive Officer, Airport Board [has
Admin], Head of Moderation, Head of Quality Assurance, Moderator, Quality Assurance, Mentor/Mentee x4, Stage 2 Passed,
Tester Of The Week, LOA, Leg) -> replaced by the 8 rank roles + Founder / Director / Management / Developer; 2FA for mods ON.

---

# v2 part 6 (same day): support revamped end to end, one bug path, an automated dev board
Kian: the dev to-do board goes in HQ under a developers category; the bot should do almost everything (no manual adding);
decide ONE bug path (bug forum vs tickets do the same job); revamp the whole support system like the staff system;
instant answers are low quality (example: a member asked "can you label which part of the livery template is which?"
and got "all templates are in the pinned post", because faq.ranked() fires on any single keyword hit).
No AI that eats Railway (and no paid AI).

## Decision: one path for bugs = private, through Support. Public forum = ideas only.
- Today both #ideas-and-bugs (Bug tag) and tickets (bug topic) take bug reports -> duplicates, no follow-up questions
  on forum posts, exploits posted publicly.
- New: **Report a bug** lives in the Help Center (DM). The forum becomes **#ideas** (suggestions only).
- Players still see bugs are known: the existing game status card in #support gets a **Known issues** list fed
  automatically from the bug tracker: Investigating -> Being fixed -> Fixed in the next update (removed when shipped).
  No new channel.
- Dedupe in the form: "Is it one of these known bugs?" Yes = +1 on that bug and the member gets the "fixed" DM later
  (replaces forum upvotes). No = a new bug card for QA.
- Exploits: own option, private, straight onto the dev board as P1 (devs + Head of QA only).
- Migration: open Bug posts in #ideas-and-bugs become bug cards automatically (reporter kept, so the fixed DM still
  reaches them); the old posts get one closing note and are locked. Then the forum is renamed #ideas.

## Help Center (replaces the keyword "instant answers")
Principle: the member CHOOSES; the bot never guesses out loud.
1. Entry: the Get help button in #support, /help anywhere, or just DM the bot. One flow for all three.
2. "What's it about?": Game help · Liveries & creating · Purchase · Bug · Report someone · Appeal · Idea · Something else.
   (Idea -> a button that opens #ideas; never a ticket.)
3. "Which one is it?": a short list of the real top problems for that topic (4-8, curated, ordered by how often they come up)
   + "Something else". Picking one shows THAT fix (steps + a picture where it helps) with That fixed it / Still not working.
4. "Something else" -> one line in their own words -> the bot shows "Is it one of these?" (max 3) ONLY when it's confident,
   else goes straight on. "None of these" is always there.
5. Still not working -> the topic's short form (prefilled with what they already tried) -> ticket on the right desk.
Matching (no AI, cheap CPU): every answer has a title, 5-10 example phrasings, "must include one of" word groups and
"never if" words (e.g. the template-location answer never fires on "label / which part / colour"). Score = word + 2-word
overlap with the examples, minus never-words; show only above a threshold AND a clear lead over the next match.
Requests ("can you add / please make") are spotted and offered "post it as an idea" instead of a how-to.
Learning loop: each answer counts shown / fixed / still broken. Under 40% fixed after 20 shows -> auto-paused + a card to
the Head of Support. On close, staff can "Add this question to answer X" (a new example phrasing) or propose a new answer
(Senior+ approves). The bot STOPS auto-answering once a ticket exists; inside tickets it only suggests replies to staff
(a "Suggested replies" picker), the human chooses.
Library: I write the first ~40 answers myself and check each against the game in Studio (read-only) - e.g. a labelled
"which part is which" template guide (the picture guide already exists), jobs, pushback, private servers, purchases,
controls per device, liveries step by step.

## Tickets, end to end (inbox relay kept: member in DMs, staff in HQ desks)
Member side:
- Ticket card in DM: number, desk, "You're 2nd in line, usual wait ~20 min". If nobody is on duty: "Support is offline right
  now, usually answered within X h" (from the coverage data). Buttons: Add info, Close.
- Sees who helps them: "Mia · Senior Support" (staff only ever talk through the bot, so members can spot fakes).
- One open ticket at a time ("you already have #0142 open: add to it / close it and start a new one").
- Reply within 7 days after close = the same ticket reopens.
- Safety filter: a message with a password or a .ROBLOSECURITY cookie is never relayed; the member gets a "never share this"
  warning. Unknown links are shown to staff with a warning.
Staff side (desk post card): status, priority (auto: exploit urgent, purchase normal, appeal low), SLA timer, claimed by,
member profile (Roblox, account age, past tickets, strikes), what they already tried in the Help Center.
Buttons: Claim · Reply (templates picker + Suggested replies) · Move · Ask a dev · Close. Internal notes with //.
Close needs a **resolution**: Solved by staff · Solved by an answer · Needs a dev fix · Duplicate · No reply · Spam.
Then the 1-5 rating. Resolutions feed the Monday report and the answer library.
Per topic:
- Purchase: if Roblox is linked, the bot checks game-pass ownership itself (public inventory check) and shows it on the card;
  developer products can't be checked -> Ask a dev.
- Report someone: Roblox username checked to exist, proof required; the card shows "N other reports about this player".
- Appeal: started from the punishment DM (Appeal button, case prefilled), once per punishment, 30-day wait, never seen by
  the staff member who acted, outcome by DM.
- Spam: 3 "Spam" closes in 30 days -> Ticket Blacklisted role for 14 days automatically (role exists), appeal possible.
Edge cases: bot restarts mid-ticket -> on start it reads the DM history since the last relayed message and relays what it
missed; member leaves the server or blocks the bot -> ticket closes with a note; staff member leaves -> their tickets go back
to the queue; file too big -> the bot asks for a link; rating <= 2 with a comment -> a Supervisor review card.
Loopholes: "Solved by an answer" gives no Miles; early closes need a resolution and a reopen cancels the credit;
DM flood -> rate limit; staff can't DM members about tickets outside the bot (everything is logged).

## Dev board, automated (HQ DEVELOPMENT category: #dev-desk board card + dev-board forum)
Items appear by themselves, nobody adds them by hand (except /dev add notes):
- a bug card reaches Confirmed (QA) -> item; or 3+ different players report the same bug -> item marked "Unconfirmed, N reports"
  (so nothing waits on QA during the fresh-start gap); exploit reports -> P1 at once;
- Ask a dev from a ticket -> Question item (answer is relayed into the ticket);
- an idea in #ideas passes a vote line -> shows in an "Ideas to review" list on the board card; Accept = item (Planned),
  Decline = reason posted on the idea + tag, both by button.
Status moves by itself where it can: Ready -> Shipped on game update (DMs, Known issues cleanup, QA verify cards,
changelog draft). Card look: one neutral card, one coloured dot for priority, no rainbow, nothing extra.
Known issues on the #support status card mirror the board (Investigating / Being fixed / Fixed next update).

---

# v2 part 7 (same day): who reports to whom, and how things reach Kian + Dalz
Kian: make the reporting chain explicit (this rank supervises that one, reports to that one), up to Kian (Discord side)
and Kian + Dalz (development side). Development inquiries must reach them as cards on the board, never by hand-searching.
Anyone below (e.g. the Ops Manager) must have a clear way to report up.

## Two lines that meet at Kian
- **Staff line (Discord):** Trainee -> Junior/Senior -> Supervisor -> Head -> Operations Manager -> **Director (Kian)**.
  Founders (Dalz, starxzs) sit above for the game and money only; they are never in the day-to-day staff line.
- **Development line:** everything that needs the game changed goes to the **Dev Desk**, owned by **Kian + Dalz** together.
  Nobody else works in Studio. Dev priorities: Kian + Dalz decide together; P1 always first.

| Rank | Reports to | Supervises | Their inbox |
|---|---|---|---|
| Trainee | their Buddy (training) + Supervisor | - | My Desk |
| Junior | Supervisor | - | My Desk |
| Senior | Supervisor | their trainees (as Buddy) | My Desk |
| Supervisor | Head of the team | a crew of 3-6 (Juniors, Seniors, Trainees) | team -leads channel |
| Head | Ops Manager (or the Director while that seat is empty) | the team's Supervisors (and everyone in the team) | #management |
| Operations Manager | Director | the 3 Heads | #management |
| Director (Kian) | Founders, for game/money only | Ops Manager, Heads, the whole staff line | Director's desk (My Desk + daily brief) |
| Developers (Kian + Dalz) | each other | the Dev Desk | #dev-desk + daily brief |
- Everyone's manager is on their ID card ("Reports to: …") and My Desk. /org shows the whole tree.
- The bot assigns managers itself: a new hire goes to the Supervisor of their team with the fewest crew in the closest time zone;
  if a Supervisor leaves, their crew moves to another Supervisor (or the Head) automatically, with a DM to each person.

## Raise it (one escalation system for everything)
- One button: **Raise it**, on My Desk and on every card. A short form: what, how urgent, link (auto-filled from the card).
- It goes to **your manager, one level up**: a "Raised" card in their inbox (see table). No skipping levels, except:
  - SEV-1 incidents page everyone at once (Control Tower);
  - a problem ABOUT your manager goes one level above them, privately (staff-files);
  - anything needing a game change goes to the Dev Desk (Ask a dev / Send to devs / "Raise to devs" for Heads + Ops Manager).
- The receiver presses **Handle it** (with a short answer back to the raiser) or **Pass up** (one more level, with a note).
- **Nothing stalls:** a Raised card with no answer after 48 h moves up one level by itself, and the raiser is told.
- Every Raised card has an owner, a timer and an outcome; the raiser always gets the answer in a DM.

## Reports flow up automatically (people only add a line)
- Monday: the bot writes each Supervisor's crew report (active days, open work, leave, red flags) -> the Supervisor adds one
  optional note -> it rolls into the Head's team report -> the Head adds one note -> it rolls into the Director's Monday brief.
- Daily: Kian gets ONE "Your day" DM covering both of his hats: things waiting for the Director (approvals, Raised cards)
  + dev items (new, P1, questions waiting). Dalz gets the dev part only. Instant DMs only for SEV-1 and P1.
- Director's desk = Kian's My Desk in "Director view": "Needs you" (approvals, Raised cards, Supervisor/Head seats, removals
  of Supervisor+, leave over 30 days), the company snapshot (green/amber/red per team, coverage gaps, SLA, open P1s), and
  buttons. No extra channel: cards live in #management (normal) or staff-files (sensitive), and the desk collects them.

## Loophole check: the chain
- Manager ignores Raised cards -> 48 h auto-escalation, and the count of late answers is on the manager's own weekly report.
- Supervisor neglects the crew -> their requirement includes one crew check-in a week; crew can Raise it about them (goes to the Head).
- Head abuses power -> reports about a Head go to the Ops Manager/Director privately; Heads can't see them.
- Reports about the Director -> Founders. Reports about a Founder -> the other Founders (outside this system).
- Skipping the chain for small things -> the bot routes Raise it to your manager only; the direct-to-Director path exists only for
  the three exceptions above.
- Vacant seat (no Ops Manager, a Head leaves) -> that level's inbox auto-forwards to the next level up until filled.
- Kian away -> Ops Manager acts as Director (if seated), else the Founders; the "Your day" DM keeps waiting, nothing is lost.
- Kian and Dalz disagree on dev priority -> they decide together; P1 rules first (the board shows who owns what, no double work).
- Spamming Raise it -> max 3 open Raised cards per person; a "not needed" answer is fine and tracked kindly, not punished.

---

# v2 part 8 (same day): Kian's answers, livery review in Discord, private-server directory, game links
## Done live (Kian approved in chat 2026-12-04)
- Developer role = kiandevelops + dalzzzz only. Main: removed from verse_3d, minwww, xdev_35476, blaze028515; added to dalzzzz.
  Hub: removed from xdev_35476; added to kiandevelops (dalzzzz is not in the hub). Audit-log reason set.
- Bloxlink kicked from main (Kian: not needed). It had Administrator.
- verse_3d = Dalz's business partner, "just there": becomes an honorary **Partner** (no powers, not in the chain).
  Their Admin / "*" / Co Owner go at the safety-fix step (with the other Administrator clean-up).

## Studio findings (read-only, place "airportsim 2", placeId 84868482154810, universe 10769016711)
- WARNING: the bot's config talks to universe 8888610095 (place 96895507707354, the current live game). The livery queue,
  private servers etc. live in the AS2 universe 10769016711. The game links need the AS2 universe + an Open Cloud key with
  its scopes (DataStore read/write, ordered DataStore read/write, MessagingService publish, MemoryStore sorted-map read).
  Creating / extending the key = Kian (or me with his OK). opencloud.py already does user-restrictions (game bans) + DataStore.
- Custom liveries (AirModules/CustomLiveries + Air/Pure/LiveryCodes): players pay cash (737/A320/ATR $5,000, ground vehicles
  $2,500), paste an IMAGE id; record DataStore "AirCustomLiveries_v1" key "L_<CODE>" =
  {v, code, type, img, name, by, byName, at, paid, st, dAt, dBy, why, note, refund, rev, tv}; OrderedDataStore
  "AirCustomLiveryQueue_v1" "<CODE>" = submit time (pending only); MessagingService topic "AirLiveries_v1".
  DECIDE (in game, admins / Config Reviewers): UpdateAsync pending -> approved | denied (refund "due", or "none" for reason
  "rules") | approved -> removed; dAt, dBy (Roblox userId), why, note, refund, rev+1; then remove the queue entry; publish
  {k="d", u=owner, c=code, v=verdict, r=rev}. Refund is paid by the submitter's own server when it reconciles (every 120 s
  while pending, and at join) -> deciding from outside the game is safe if we write the record the same way.
  Reasons: template, blurry, copy, load, rules (no refund), other. Types also include VEH_* (vehicle liveries) and SRV_*
  (private-server loading pictures + menu logos, "approved by the game team first").
- Private servers (AirModules/Servers + Pure/ServerRules): sizes 5/20/50, access Public / Group / Friends / Code, a name,
  share codes, expiry; DataStore "AirPrivateServers_v1" "Owner_<userId>" = {servers = {[sid] = {sid, name, size, access, code,
  expires, ...}}} (ac / ps are secrets, never shown); live list = MemoryStore sorted map "AirServers_v1" (players, max,
  airports, uptime, name for private ones). No join-by-link yet (no LaunchData handling).
- Private-server owners have their own admin panel (ServerAdmin: ranks, bans, locks); game admins = user 491858101 + group
  35719109 rank 255.

## Livery review desk (Kian + Dalz only), in the dev category
- Bot polls the ordered queue every 2 min (Open Cloud), reads each record, and shows ONE review station card in
  `#livery-review`: the NEXT waiting livery, big: the picture + that type's template picture side by side (fit check),
  type (737 / A320neo / ATR / vehicle / server picture), name, player (Roblox name + link), paid, code, Roblox moderation
  state of the image (thumbnails API: Completed / Pending / Blocked -> "load" suggested), "12 waiting".
  Buttons: **Approve** · **Deny** (reason menu = the game's exact reasons; "Breaks the rules" = no refund, says so) ·
  **Skip** · **Remove an approved livery** (by code, from the card's menu).
- Decide = the same write as the game: read record + version -> only if st == pending (and rev unchanged) -> write
  st/dAt/dBy (the decider's linked Roblox id)/why/refund/rev+1 with matchVersion (optimistic lock; a conflict = "Already
  decided by X") -> delete the queue entry -> publish {k="d",...} to "AirLiveries_v1". The player's server pays the refund
  and shows the toast. Free-text notes are NOT written to the game (Roblox needs in-game text filtering); a note can go in
  the Discord DM only.
- Small game change for Kian/Dalz (Dev Desk item, 3 lines): onMessage should JSON-decode a string Data (Open Cloud sends
  strings). Until then, approve / deny still land within ~2 min (polls); "remove" applies on the next spawn.
- After: a decided log line in the card's thread (who, what, when) + undo window 2 min for approve (approve -> remove).
  Daily "Your day" DM: "12 liveries waiting". No ping per livery. Linked creators get a Discord DM with the verdict and,
  if approved, a "Share to #liveries" button (opt-in showcase, no clutter).
- Loopholes: double decisions (version lock); decider without a linked Roblox -> refused ("link your Roblox first");
  someone else in the channel -> Developer role check on every press; a deny of a paid livery always refunds except "rules".

## Private-server directory (replaces #rp-servers ads)
- Forum renamed **#private-servers** ("RP airlines and private servers, live from the game"). Members can't create posts by hand.
- **List my server** button on the pinned guide: needs a linked Roblox; the bot reads Owner_<uid> and shows their ACTIVE
  servers; pick one, add a short description + tags (region / time zone, language, style: realistic / casual / events).
  The bot creates the post. One post per server (no duplicates); owners get Edit / Bump (once a day) / Remove.
- The post card is filled from the game: name, owner, size, access (Public / Code shows the share code; Group / Friends
  explain who can join), and LIVE status from the server list: "🟢 Live · 12/20 at Tenerife" or "Offline", refreshed every
  10 min; a "Live now" tag on/off so people can filter. Expired or deleted server -> post closed and removed after 7 days;
  renewal brings it back.
- Join today: "Copy code" -> Servers tab -> Join by code. Dev Desk idea: read LaunchData so a "Join" button opens Roblox
  straight into that server.
- Moderation: Report button -> Support reports desk. No outside Discord invites in descriptions (AutoMod + bot check).
- Old ad posts in #rp-servers: archived with one note "list your real server with the button".

## More game <-> Discord links (from the Studio review; ranked by value)
1. In-game "Report a bug" with diagnostics attached (place version, server JobId, device, airport, job, last client errors,
   Blackbox health line) -> a bug card in QA, then the Dev Desk. Plus every dev item has **Copy for Claude**: one clean
   block (title, what happens, steps, expected, device, version, area, how many players, evidence, diagnostics).
2. Game bans from Discord for devs (Open Cloud user restrictions, already in opencloud.py): from a confirmed report card,
   logged, with the appeal flow.
3. Live stats in "Your day": players online, visits, favourites (public games API) - the #stats thing staff missed.
4. Server pictures (SRV_*) and vehicle liveries reviewed on the same livery desk.
5. Livery of the Month linked to in-game codes: entries by code, the winner's livery featured in game (Dev Desk idea).
6. Join-by-link for private servers (above).

## Final layout check after this
- Dev category = **DEVELOPERS** (Kian + Dalz; Heads can read dev-board only): #dev-desk (board card + daily brief),
  dev-board (items), livery-review (the review station). 3 channels, each one job (same lesson as announcements /
  dev-logs / socials: one channel = one purpose).
- Main: rp-servers -> **private-servers** (not "airlines").

## Info + tutorials placement, re-checked (staff are told nothing by hand)
- Day 1 in HQ: only #start-here is visible. The **Crew Agreement** card (confidentiality: nothing from HQ, tickets, reports,
  builds or player data leaves HQ; no screenshots; conduct; you represent the game) -> **I agree** unlocks your team's
  channels (the bot gives the access role). Then the 5 training checks start on My Desk.
- The Handbook (in #start-here) has a **Chain of command** page with the live /org tree, "Reports to" on every ID card.
- Per rank: rank-up kit DM + My Desk "New for you" + the rank-aware Handbook page. Per channel: one pinned 3-step card.
  Per card: the ? button. Nothing else, nowhere else.

## Correction (Kian, same day): the live game is the target
Airport Sim 2 (place 84868482154810) is only the WORK place; Dalz publishes it to the live **Airport Simulator**
(universe 8888610095, place 96895507707354, ~500 CCU). So every game link reads/writes the LIVE universe, which is what
config/bot.yaml already points at. Nothing to change in the bot config.
- The bot has NO Open Cloud key set locally (ROBLOX_OPENCLOUD_KEY empty in .env; check Railway). Needed: one key for
  universe 8888610095 with: DataStore read + write (AirCustomLiveries_v1, AirPrivateServers_v1, the perks store),
  ordered DataStore read + write (AirCustomLiveryQueue_v1), MessagingService publish (AirLiveries_v1),
  MemoryStore sorted-map read (AirServers_v1), user-restrictions read + write (game bans). Kian creates it on the
  Creator Hub and pastes it into Railway (Claude never handles the key value).
- The livery and private-server stores only exist in the live universe once those systems are published there; the bot
  checks at start and shows "not live yet" instead of erroring.

## Part 9: Final pass (Kian 2026-12-04, before "go"). WINS over every earlier section.
Kian: never promise staff anything Kian/Dalz must hand out (in-game items, Robux, early builds, roles we can't give).
Only what the bot gives by itself. Staff of the Week, announced in Staff HQ (#crew-notices), never in main.

### Removed everywhere
- Status tiers Blue/Silver/Gold/Platinum + their perks (card colour, Gold+ early test builds / sneak peeks,
  Platinum Crew of the Month shortlist). Crew of the Month / Crew Spotlight in #announcements. Night Owl bonus.
  Team goal bar + bonus stamp. "Founding crew" stamp. "Former staff" role (merged into Alumni).
  Livery of the Month "winner featured in the game" (stays a Discord contest; entries by in-game code only).
  Hiring card "You get early builds" -> "The job: test updates before they go live".
- Kept (all bot-given, nothing from devs): Miles, stamps on the ID card (100 BUGS, MENTOR, RED-HOUR COVER, streak),
  rescue +1 Mile for a ticket that waited > 1 h (anti cherry-pick scoring, not a prize).

### What Miles are for now
1. Staff of the Week. 2. Promotion readiness. 3. Weekly report "standout" line. Never prizes.

### Staff of the Week (bot, fully automatic)
- Monday 18:00 UTC. Score = checked work only (Miles after reopen / spot-check claw-backs) divided by the team's
  median for that week (fair across Support / QA / Media). Eligible: green week (3 active days), no Warning+ in 30 days,
  not picked in the last 4 weeks, not on leave, not a Head. Tie -> fewer picks so far, then earlier join date.
- Sunday 18:00 UTC: heads-up card to the winner's Head (private) with "Skip this week" (reason required, logged);
  no answer = posts. Skipped -> next eligible person. Nobody eligible -> no post that week.
- Post: one card in #crew-notices (HQ). ID card shows "Staff of the Week" for 7 days + a permanent count
  ("×2"); staff file entry. No role, no main-server post, no DM spam (one DM to the winner).

### Promotions (bot offers the button only when the rule is met)
- Trainee -> Junior: 5 training checks + 2 green weeks -> "Ready" card to Supervisor -> Promote.
- Junior -> Senior: 6 green weeks of the last 8 + top half of own team's Miles in 3 of them + no Warning in 60 days
  -> "Ready" card -> Supervisor recommends -> Head approves. (Replaces "Gold once".)
- Senior -> Supervisor: only when a seat opens; bot lists Seniors by record; Head + Kian decide.
- Head / Ops Manager: Kian picks.

### Holes found in the self-check (fixed)
- Fresh start day 1 has no Seniors to buddy -> Head may place an experienced rehire as Junior/Senior (reason
  logged); otherwise Supervisor/Head buddies (cap of 2 lifted for round 1).
- Small QA team stalls "2 testers" -> after 48 h with 1 reproduce, a Senior/Head confirms alone.
- Hiring needs "Roblox linked" but Roblox sign-in was in the last step -> moved to step 3.
- Order of work missed Support / Dev Desk / game links / reports -> new order below.
- Decision deadline mismatch (3 vs 7 days) -> 7 days, day 10 escalates to Kian.
- "Raise it" cards went to the shared -leads channel (a report about a Supervisor would be seen) -> private card on
  the manager's My Desk.
- Staff with DMs closed miss promotion / leave DMs -> everything also waits on My Desk; Crew Agreement asks them to
  allow DMs from HQ.
- Game-pass check needs a public inventory -> hidden = goes to Ask a dev.
- Update Party could be promised with no host -> only posted once 2 on-duty staff press "I'll host".
- Removal / leaving takes the test group rank -> the Roblox key also needs group membership write for that group.
- HQ "about 10 channels" vs "7-9" -> 7-9.
- Kian must register the Roblox OAuth app for "Sign in with Roblox" -> added to his to-do.

### Build order (final)
1 Safety fixes (main) · 2 Staff HQ: ranks, role mirror, chain, /org, Raise it, Your day DM ·
3 My Desk, Roblox sign-in, crew ID, Sign on/off, Miles, leave, Handbook + ? · 4 Support: Help Center, desks, known issues,
Ask a dev, Dev Desk · 5 QA: sessions, bug cards, move QA-server open bugs (bot invited first) ·
6 Hiring, training + buddies, promotions, Staff of the Week, resign/rejoin · 7 Control Tower ·
8 Front door + main layout, then the fresh-start launch · 9 Game links: livery review, private servers, game bans (key) ·
10 Missions, Media brief, Monday reports.

### Kian's hands-only list
1 say "go" · 2 Roblox key for universe 8888610095 (DataStore r/w, ordered DataStore r/w, MessagingService publish,
MemoryStore sorted-map read, user-restrictions r/w, group membership write) pasted into Railway, by step 9 ·
3 register the "Sign in with Roblox" OAuth app, by step 3 · 4 invite the bot to the QA server, by step 5 ·
5 approve the launch message. Every other call is made (see pitch "What's decided").

## Step 1 done live (2026-12-04, Kian "go")
- Director role (Administrator) -> Kian. Admin role: Administrator off, interim mod perms. Trial Moderator: ban off.
- verse_3d: Admin + Co Owner removed, Partner role (no perms) given.
- ARCHIVE category + 15 old tickets: saved to backups/safety_2026-12-04/tickets (gitignored), then deleted (Kian asked).
- Open: "*" role (Administrator, 3 holders) is above the bot: Dalz (server owner) deletes it or drags the bot role
  to the top, then the bot finishes it. Owner / Trial Moderator / Unverified go with the step-2 layout rewrite.
- Kian rule for every later step: moved or renamed channels keep their messages (rename in place / layout `was:`),
  never delete-and-recreate (#announcements, #dev-logs etc. hold important history).

## Step 2 built (2026-12-04): Staff HQ seats, chain, Raise it, Your day - tested, not deployed
- Staff HQ = the existing staff hub server. layout/hq.yaml adds 12 roles + 20 channels; old hub channels/roles are not
  in the file, so apply leaves them alone until launch day (then --archive-extras).
- Seats: /seat set|remove|info|timezone. Rules (asbot/crew.py): Head = own team up to Senior; Supervisor = own Trainee
  -> Junior; Ops = up to Senior anywhere; Supervisor/Head/Ops seats = Kian (or Founders). One Head per team, one Ops.
  Staff numbers AS-0001.. never reused. Trainee/Junior/Senior get the Supervisor with the smallest crew, then the
  closest time zone (max 6); none free = report to the Head. A Supervisor leaving re-homes their crew (DM each).
- Chain skips empty seats: crew -> Supervisor -> Head -> Ops -> Director -> Founders. /org shows every seat + vacancies.
- Raise it (/raise): Normal / Urgent / About my manager (privately one level above them) / Needs a game change
  (Kian + Dalz) / SEV-1 (Kian + Ops + every Head). DM card with Handle it / Pass up; answer goes back by DM. No answer:
  48 h (urgent 12 h, SEV-1 1 h) = moves up itself. Seats changing while it waits: it goes to the level above whoever
  holds it on today's chain; "about my manager" never goes back down. DMs closed = the raiser's team -leads channel.
- Your day DM (/day time|off|now): Kian = waiting on you, company (team sizes, vacant Head/Ops), dev items; Dalz =
  dev items only. Nothing waiting = no DM. Default 14:00 UTC (16:00 Kian).
- Role mirror: seat -> HQ team + rank roles (+ Management for Head/Ops); main team role + Management (keys in
  hq.main_roles; QA Team / Media Team / Management don't exist in main yet -> added in step 8, skipped until then).
  Rank-only channels (-leads, appeals) by member overwrite; only the bot's own overwrites are ever removed.
- Launch switches (off now): hq.mirror_enforce (main team roles only via HQ), hq.lock_door (unhired joiners removed).
- Apply needs: Community ON in the hub (forums), hub Airport Board loses Administrator (else 5 old leads see HQ early).

## Step 3 built (2026-12-04): My Desk, Sign on/off, leave, crew ID, Handbook - tested, not deployed
- My Desk = a private card (button in #start-here / #duty-board, or /desk): this week's active days (3 = green, 2 = amber),
  Miles this month, streak, leave, buttons for Sign on/off, Take leave, Crew ID, Raise it, time zone, Handbook.
- Active day = a day with real work (handled raise, confirmed bug, closed ticket, ...). Chat never counts. No quotas, no prizes.
- Sign on: max 4 h, then auto sign-off. 45 min with no action -> "Still on?" DM; no answer in 10 min (or DMs closed) -> signed off
  at the last real action. Not allowed while on leave. Gives the main On Duty role once it exists (step 8).
- Leave: up to 14 days approved at once; 15-30 days -> their manager (card in the team -leads channel); over 30 -> Kian (DM).
  Never approve your own, only the chain above. No back-dating, max 120 days, max 60 days ahead. 3+ leaves in 90 days = flag to manager.
  "I'm back" ends it early. Sign-off happens automatically when leave starts.
- Crew ID: picture drawn by the bot (no AI, no cost): name, AS-number, title, team stripe, local time, reports to, this week,
  streak, Staff of the Week count, stamps. Others see it only if they are up the chain or bosses.
- /staffcheck (main + HQ): anyone can check if a person is real staff; answer always says "staff never ask for passwords".
- Crew Agreement: a new seat sees only #start-here until they press Agree; then roles + channels open.
- Duty board in #duty-board: who is on now + 4-week coverage by hour, so gaps show without anyone counting.
- Not built: Sign in with Roblox (needs Kian to register the app). Headshots use the existing bio-code link.

## Step 4a + 4b built (2026-12-04): Dev Desk, Ask a dev, Known issues, desks behind the launch switch
- Dev Desk (live as soon as deployed, Kian + Dalz only): items DEV-n (Bug, Question, Idea, Note, Purchase fix, Exploit),
  P1-P4, New -> Planned -> Doing -> Ready -> Shipped / Won't fix, owner. Same request twice = one item with a counter.
  Exploits never go in the forum (private thread in #dev-desk). P1 = instant DM to both; everything else = the
  Dev Desk line in Your day. /dev add + /dev mine in main and HQ (admins see it; only Kian + Dalz can use it).
- Ask a dev (replaces "Send to dev team" ping, current #inbox too): form -> item with the ticket's problem + Roblox
  account; the member is told; the dev's Answer goes back into the ticket (or a DM if it closed).
  A "game change" Raise it is a Dev Desk item now, not a raise.
- Update day: Ready -> Shipped, each reporter gets one "fixed" DM, a changelog draft card on #dev-desk opens the
  #dev-logs composer prefilled.
- Known issues on the #support card = what staff typed + public Dev Desk bugs (Investigating / Being fixed /
  Fixed in the next update). The Support Agent's "known issue" reply uses both.
- Password / Roblox cookie in a member's DM is never relayed; they get a warning, staff see a note.
- Desks (switch `hq.desks_live`, OFF until launch): help/other/purchase/bug -> help-desk, report -> reports,
  appeal -> appeals. Pinned card per desk: Take next ticket (oldest you may handle; +1 Mile if it waited 1 h+),
  My tickets, Browse. Close now asks how it was solved (no credit for answer / duplicate / spam / no reply).
  Spam x3 in 30 days = 14-day ticket pause, lifts itself. Reopen within 7 days (cancels the close credit).
  Appeals: Senior Support+ only, never the person who punished. Report: the player must exist + proof link;
  the card shows other reports about them. 1-2 star ratings -> review card in #support-leads.
  Members see "Name · Senior Support" instead of "Support Agent" once the staff member has a seat.
- Not built yet: the Help Center (step 4c). Bug reports become QA cards in step 5.

## Step 4c built (2026-12-04): Help Center in #support - tested, not deployed
- Switch `support.help_center: true` (config/bot.yaml). Off = the old flow (form first + DM keyword answers).
- New topic **Liveries & creating** (`livery`, help desk). Menu order: Game help, Liveries & creating, Purchase,
  Bug, Report a player, Something else.
- Member flow (all private): topic -> "Which one is it?" list (config/help_center.yaml `topics`, 46 answers written
  from docs/revamp/help_center_facts.md) -> the fix with **That fixed it / Still not working**. Still not working ->
  the topic's form (hint: "You tried X. What happens instead?") -> ticket. **My problem isn't listed** -> form ->
  an idea ("can you add / please make") gets the #ideas card; a clear match or a known issue gets
  "Is it one of these?" (max 3 + "Yes, it's that" for a known issue + "None of these, open a ticket");
  anything else opens the ticket straight away. Report a player has no list (straight to the form).
- Answers that are an action show a button: Report it (the bug form, checked against known issues = the private
  bug path), Report a player, Appeal, Apply, Post an idea (link to #ideas-and-bugs).
- With the Help Center on, the DM Support Agent no longer guesses; a person answers. The staff card shows
  "Help Center: tried X, still not working" (+ a known-issue hint).
- Learning loop: shown / fixed / still broken per answer; under 40% fixed after 20 ratings = the answer pauses
  itself and a card goes to #support-leads (HQ, after launch) or the staff log (now) with **Turn it back on**.
- Matching (asbot/helpcenter.py): stemmed words weighted by rarity + 2-word phrases + typo fix vs the library's
  words, `must` groups, `never` words/phrases, threshold 0.5, others shown only within 75% of the best.
  The old bad case ("can you label which part of the livery template is which") gets the picture-guide answer,
  never the template download.
- Files: asbot/helpcenter.py, asbot/cogs/helpcenter_ui.py, config/help_center.yaml, tickets.py hooks,
  tests/test_helpcenter.py (13 tests).
- Later: "Suggested replies" picker for staff inside tickets, "Add this question to answer X" on close, a Help
  Center stats line in the #stats reports, /help + plain DMs opening the same flow (today a DM points to #support).

## Step 5a built (2026-12-04): QA bug cards in Staff HQ #qa-bugs - tested, not deployed
- Old QA server audited read-only (docs/revamp/qa_server_audit_2026-12-04.md): 25 open bugs, tags barely used.
- One bug = one post in #qa-bugs, numbered QA-n, with a card: **I can reproduce · Can't reproduce · Duplicate ·
  Confirm**. 2 testers who can (never the reporter) = Reproduced. Senior QA+ presses Confirm, picks S1-S4 ->
  a Dev Desk item (P = S; S1 = instant DM to Kian + Dalz; S1 + exploit words = private exploit thread).
  Small team: 1 reproduce + 48 h = a Senior may confirm alone. Kian / Dalz can always confirm.
  3 x can't and nobody can = Needs info -> closed after 7 days unless someone reproduces it.
- The Dev Desk drives Fixed: item Ready / Shipped -> the bug is Fixed and the testers who reproduced it get one
  ping in the post to re-test (**Fixed for me** = Verified + Miles to the reproducers; **Still broken** = back to the
  devs, item back to Doing). Won't fix closes the bug. Every reporter (players too) gets the Dev Desk "fixed" DM.
- Test-build bugs are NEVER on the public Known issues (only bugs that came from a player ticket can be).
- Sources: a tester's own post (gets a number + card), **Log a bug** on the pinned "How QA bugs work" post,
  **Send to QA** on bug / game-help tickets (player = reporter), `/qa import` (preview) then `/qa import go:True`
  (Kian / Dalz, HQ only): copies the old QA server's open bug posts once (not pinned, not tagged Fixed / Duplicate /
  Rejected / Cannot reproduce), with text, up to 4 pictures, reporter and a link to the old post.
- Old cogs now ignore other servers: auto-mod (guard), join/leave stats and verify only react in the main server
  (+ HQ for the auto-mod); the old QA server gets nothing.
- Files: asbot/qa.py, asbot/cogs/qa.py, devdesk.changed hook, tickets "Send to QA", core.known_guild,
  config hq.qa, tests/test_qa.py (12 tests).
- Next = 5b test sessions (card, Join 3/8, reminders, roll call, Log a bug inside, debrief to #qa-leads).

## Step 5b built (2026-12-04): QA test sessions in Staff HQ #test-sessions - tested, Kian OK'd the push
- #test-sessions holds a pinned "Test sessions" card with **Plan a session** (Senior QA+, Kian, Dalz: hosting is a
  Senior duty). The form: what (+ build), when in your own words (`sat 18:00`, `tomorrow 6pm`, `6/12 18:00`,
  `2026-12-06 18:00`), your UTC offset (filled from your seat), testers needed (1-25), a checklist (one per line).
- One card per session: the time in everyone's own clock, the checklist, **Joined 3/8** + names,
  **Join · Leave · Cancel** (host or QA Supervisor+ cancels; joined testers get a DM).
- DMs: 24 h before (only if it was planned before that) and 15 min before. At the start time a thread opens on the
  card with a roll call: **I'm here · Log a bug · I tested the list**. Walk-ins press I'm here and count.
  Log a bug = the normal QA bug card in #qa-bugs, tagged with the session.
- At the end: a debrief in the thread + #qa-leads (here / no-shows / finished the list / bugs logged / Miles), the
  thread is archived. Miles (`test_session`, 4) only for testers on the roll call who logged a bug OR finished
  the list. Joining alone earns nothing. If the bot was down the whole session it still runs start + debrief once.
- Files: asbot/qasessions.py, asbot/cogs/qasessions.py, qa_bugs.session_id, LogModal(session_id),
  tests/test_qasessions.py (12 tests). No slash command: buttons only.
- Step 5 done. Next = step 6 (hiring, training + buddies, promotions, Staff of the Week, resign/rejoin).

## Step 6a + 6b built (2026-12-04): training + buddies, promotion Ready cards, Staff of the Week, Notes/Warnings - pushed with Kian's standing OK
- **Training** (asbot/training.py): a new Trainee seat (/seat set or a later hire) starts training + gets a **buddy**:
  a Senior in the team, closest time zone, max 2 trainees; no Senior free = their Supervisor, then the Head (no cap).
  5 checks: 1 ID (time zone set + Roblox linked) 2 team guide ("Got it") 3 shadow 2 tasks (buddy presses)
  4 3 solo tasks checked (buddy presses) 5 sign-off chat (Supervisor / Head presses, only after 1-4).
  Trainee: DM + **My Desk → Training**. Buddy / Supervisor / Head: DM + **My Desk → My trainees** (+ "Waiting for you").
  Day 14 = one automatic 7-day extension (DM). Day 21 = card to the Supervisor with **End training** (seat ends,
  kind DM, can apply again). Buddy idle 3 days or seat gone = new buddy automatically. Graduated = buddy gets
  `buddy_grad` Miles (5) + the MENTOR stamp. Moved out of Trainee by hand (experienced rehire) = training skipped.
- **Promotions** (asbot/growth.py), checked once a day, a card in the team's -leads channel only when the rule is met:
  Trainee → Junior (training done + 2 green weeks since the seat): Supervisor / Head / Kian press **Promote**.
  Junior → Senior (6 green of the last 8 + top half of the team's Miles in 3 + no Warning in 60 days): Supervisor
  **Recommend** → Head (DM'd) **Approve**. **Not yet** = asked again after 4 weeks. Never while on leave. The press runs
  /seat set (roles, ID, #crew-notices line, rank kit DM). Senior → Supervisor and up stays Kian's call (/seat set).
- **Staff of the Week**: Sunday 18:00 UTC rank = week's Miles ÷ the team's median; eligible = green week, no Warning in
  30 days, not picked in 4 weeks, not on leave, not Head / Ops. Tie = fewer picks, then seated earlier. The Head gets a
  private DM with **Skip this week** (reason required, saved in the staff file; next person gets a new heads-up).
  Monday 18:00 UTC: one card in HQ #crew-notices + one DM. ID card: "STAFF OF THE WEEK" stamp 7 days + the ×N count.
- **/seat warn** (Note = private, Warning = DM'd): Supervisor+ above them in the chain, or Kian / Founders. Saved in the
  staff file (/seat info history). Warnings block Senior (60 days) and Staff of the Week (30 days).
- Files: asbot/training.py, asbot/growth.py, asbot/cogs/growth.py, hooks in cogs/hq.py (set_seat / remove_seat /
  /seat timezone) + cogs/desk.py (buttons, waiting list, tz flag, stamp), crew.warned_since / can_discipline,
  config rule buddy_grad, tests/test_growth.py (19 tests).
- Not in (on purpose, simple first): Trainee co-sign limits on tickets (desks aren't live yet; revisit at launch),
  the Senior → Supervisor "seat open" list.
- Next = 6c resign / rejoin (My Desk → Resign, Alumni, /rejoin within 90 days), then 6d hiring rounds.

## Step 6c built (2026-12-04): resign + rejoin - pushed with Kian's standing OK
- **My Desk → Resign**: last day in 0-14 days (0 = now), optional reason (managers only), Alumni yes/no, then an
  "Are you sure?" screen. No approval. Their manager gets an FYI DM with **Talk first?** (sends the person a kind
  "quick chat?" DM). **Cancel resignation** on My Desk until the last day. The day after the last day the seat ends
  through the normal removal (roles in both servers, training stops, raises move up); reason saved as "Resigned".
- Alumni: the choice is saved (kv `alumni:<id>`); the main-server role is given only if a layout role `alumni`
  exists. TODO step 8: add the Alumni role to layout/server.yaml (Part 9 merged "Former staff" into it).
- **/rejoin** (main server, where people who left still are): only after a resign or leaving HQ (24 h rule), within 90 days, not after a removal.
  Card in the team's -leads channel + DM to the Head (Supervisor+ seats: Kian). **Welcome back** = same team + rank
  via /seat set, no application, no training, a one-use 7-day HQ invite if they're not in HQ. **Not this time** = a
  kind DM ("apply in a future hiring round").
- Handbook "Rules + leaving" and "Miles + promotions" pages updated.
- Not in yet: the Roblox test group rank removal (needs the Open Cloud key, step 9); claimed tickets back to the queue
  (desks aren't live; at launch); optional goodbye post (left out: simple first).
- Files: asbot/exits.py, asbot/cogs/exits.py, cogs/desk.py buttons + waiting line, tests/test_exits.py (10 tests).
- Next = 6d hiring rounds (/hiring open, #now-hiring in main, eligibility, 2-page form, blind review in -leads,
  shortlist, interview thread, decisions in 7 days, invite + HQ guard, 90-day delete).

## Step 6d built (2026-12-04): hiring rounds - pushed with Kian's standing OK
- **Open**: `/hiring open` in Staff HQ (team, seats 1-10, days 1-14, default 7) by the team's Head, the Ops Manager,
  Kian or a Founder. One round per team at a time; two teams can hire at once.
  The bot makes **#now-hiring** at the top of AIRPORT SIMULATOR in main (same read-only perms as the category), posts
  the team's card (the job, what you get = seat + buddy + way up, "volunteer: no Robux, no items", seats, closes,
  what you need) with **Apply · Is this for me? · My application**, pings the opt-in **Hiring alerts** role once (if it
  exists), adds one line to #announcements (`hq.hiring.announce`). Last round closed = the channel deletes itself.
  `/layout` leaves #now-hiring alone (layout/sync.py ignore list).
- **Apply**: instant check with the exact reason + date: 14 days in the server, Discord account 90+ days, Roblox linked
  (the bot's Verify), no strike in 60 days, one application at a time, same Roblox on another Discord = blocked,
  30 days after a "not this time", 180 days after a removal (resigned people may apply), already staff = no.
  Form = 2 pop-up pages in the server (page 1 the same for all teams, page 2 the team's questions; config
  `hq.hiring`), no age question. Receipt DM with the "hear back by" date; **/application** (main) shows the status.
- **Review** (blind): ONE card per round in the team's -leads channel (#ops-log if none). **Review next** shows one
  application at a time as "Applicant #12" + answers + facts (account age, days in the server, strikes, chatted N of
  the last 7 days, Roblox linked). **Yes / Maybe / No (one line why) / I know them** (step aside), then the next one
  appears. Reviewers = that team's Supervisors + Head, Ops, Kian, Founders. A review counts as a day of real work.
- **After the close** (time, **Close now**, or 150 applications = closes early): **Ranking** (Head / Ops / Kian):
  by score (Yes 2 · Maybe 1 · No 0, averaged), open one → **Shortlist** (max 2 × seats; the name shows now) →
  **Interview** (private thread under main #support, applicant + interviewer, the team's 3 questions, 48 h) →
  **Hire** (= Trainee seat via /seat set: roles, buddy, training; + a one-use 7-day Staff HQ invite by DM) or
  **Not this time** (kind DM + optional one-line feedback + the date they can apply again). **Answer the rest** sends
  the kind no to everyone not shortlisted. Max hires = seats (Kian can go past it).
- **Nobody is ghosted**: from the day after the close, one DM a day to the Head (no Head: Ops, then Kian) while anyone
  waits; from day 10 Kian too. Kian's Your day DM has a Hiring line (open rounds, hires since yesterday, late rounds).
- **HQ door**: a hire has a seat before joining, so `lock_door` lets them in; joining HQ with a seat now syncs roles +
  #start-here at once (also fixes the same gap for /rejoin).
- **Privacy**: applications + votes are deleted 90 days after the round closed.
- The old position form (Help Center / ticket "Apply") hands over to the open round's card while one is open; it
  retires at launch (step 8).
- Files: asbot/hiring.py, asbot/cogs/hiring.py (Hiring = main + cards, HiringHQ = /hiring), hq.py (join sync, Your
  day line), staffapps.py hand-over, layout/sync.py, layout/server.yaml role `ping_hiring` "Hiring alerts",
  config `hq.hiring`, tests/test_hiring.py (21 tests).
- TODO step 8: add `ping_hiring` to the pings menu (config `ping_roles`) when the front door is redone; retire the old
  #applications forum + staffapps form.
- Step 6 done. Next = step 7 Control Tower (incidents).

## Step 7 built (2026-12-04): Control Tower (incidents) in Staff HQ #control-tower - pushed with Kian's standing OK
- **One live card per incident** in HQ #control-tower that grows instead of new messages: SEV, who, the evidence, a
  timeline (Detected -> Contained by the bot -> Claimed -> ... -> Resolved) and the buttons **Claim · Undo · Ban ·
  Kick unverified joins (raids) · Resolve · Escalate · ?**. The same thing again while open (same kind + person, or
  any open raid) adds a line to the same card.
- **SEV-1** raid, anti-nuke, a staff account nuking (`staff_nuke`), a staff member banning too fast (`ban_spree`):
  DMs Kian, the Ops Manager, every Head and the on-duty handlers. **SEV-2** hacked account / scammer: DMs on-duty
  Senior Support+ (nobody on = Head of Support, then Ops). **SEV-3** member reports + honeypot catches: the on-duty
  Support crew is mentioned once on the card. **SEV-4** auto-timeouts: no card, counted on the status card.
- **Who**: Support Junior+ handles SEV-3, Senior+ SEV-1/2; Heads, Ops and Kian anything. Claim first; only the claimer
  acts (Support Supervisor+, Heads, Ops, Kian may step in). Claimed and idle 30 min = back in the queue. Undo after a
  SEV-1 (roles back, unfreeze) = Kian or Ops only. Resolve needs one line and counts as a day of real work.
- **Bans through the Tower**: 5 an hour each; the 6th freezes that person's Tower buttons for 24 h and opens a SEV-1.
- **Member reports**: right-click a message -> Apps -> **Report message** (main), optional "what's wrong". 5 an hour
  per member. 3 different members on one message = the bot hides it + 24 h timeout until staff look + DMs the author.
  Reports about a staff member never make a card: a private DM to their manager (no seat: Kian). Resolving a report
  DMs the reporters a thank-you.
- **Honeypot**: posting in the main channel with layout key `honeypot` = softban + "your account may be hacked" DM +
  SEV-3 card. The channel is NOT in layout/server.yaml yet: show it to Kian in the step-8 layout mock first.
- **Status card** pinned in #control-tower (edits only on change): open by SEV + oldest waiting, who is on duty,
  Yesterday (incidents, resolved, SEV-1, claim time, auto-timeouts, tickets in/out, new QA bugs, red hours = UTC hours
  nobody signed on over 4 weeks). Kian's Your day DM gets a Control Tower line when something is open.
- **Guard hooks**: hacked -> SEV-2 (timeout + evidence), lockdown start -> raid (and lockdown end grows the card),
  anti-nuke -> nuke / staff_nuke with the removed roles (Undo gives them back), auto-timeouts -> SEV-4 count.
  Launch switch `hq.tower_only: false` = main #alerts still gets its cards too; true = the Tower only.
- Config `hq.tower` {idle_min 30, bans_per_hour 5, freeze_hours 24, reports_needed 3, reports_per_hour 5,
  report_timeout_hours 24}. Files: asbot/tower.py, asbot/cogs/tower.py, guard.py hooks, hq.py day line,
  tests/test_tower.py. Main right-click menus: 3 of max 5.
- NOT tried live: no incident has happened yet. TODO step 8: honeypot channel in the main layout, flip
  `tower_only` at launch.
- Next = step 8 (front door + main layout).

## Step 8 part 1 + 2 live (2026-12-04, Kian "yes" to each): main layout + the new front door
- Part 1 (3246430, 2eaa0df): roles QA Team, Media Team, Management, On Duty, Alumni, Hiring alerts; #dont-post-here
  (layout key `honeypot`, preset `trap`, pinned warning card from cogs/tower.py); ENGAGE -> COMMUNITY, rp-servers ->
  private-servers, ideas-and-bugs -> ideas (Bug tag staff-only). Hiring alerts in the pings menu.
- Part 2 (c993374, 5304dbb): Discord's rules screen (member verification form, 8 rules from `welcome.rules`) +
  Onboarding (2 questions: platform, pings incl. Hiring alerts; 10 default channels, never the honeypot) set by
  `tools/front_door.py apply`; layout presets give @everyone what Traveler had (Traveler = "Roblox linked" badge);
  #rules-and-verify stays for Link Roblox + menus until launch; welcome card "Link Roblox" (optional); verify-reminder
  DM off (`pulse.verify_nudge_hours: 0`); party Lock locks @everyone. Backups backups/layout_2026-12-04_173224.json +
  _174205.json. selftest updated to the new rule: 57/57.
- Undo part 2 if ever needed: revert the presets in layout/server.yaml + apply, and switch Onboarding/rules off in
  Server Settings.
- Next = part 3 (/launch in HQ). Before: Kian seats the 3 Heads, approves the launch message.

## Step 8 part 3 built (2026-12-04): /launch in Staff HQ - pushed, NOT pressed
- `/launch preview` (changes nothing) and `/launch go` (Launch -> "Yes, launch now"), Kian + Founders only.
  Blocked until: Head of QA, Support and Media seated, launch message + thank-you DM written (config `hq.launch`), no
  round already open.
- Steps, each saved when done (pressing again finishes only what's left): 1 old staff (roles `hq.launch.old_roles`)
  off, Alumni on, thank-you DM (seated people + Kian/Founders/devs kept; list saved in kv) · 2 `hq:launched` = the 5
  launch switches on for good (`core.switch`: desks_live, tower_only, lock_door, mirror_enforce, logs_to_hq) ·
  3 STAFF + LOGS channels + #bot-cmds into a locked ARCHIVE (Director/Founder can read), #creators-room into CREATE ·
  4 hiring rounds qa 4 / support 4 / media 2 seats, 7 days, no per-round announcement · 5 the launch message in
  #announcements (Announcements ping, {now_hiring} link, published). Summary in HQ #ops-log.
- After launch: main logs go to HQ (#alerts + #actions -> #ops-log, #activity -> new HQ #member-log); the #alerts
  status card stops (the Control Tower card replaces it); the old staff form says "we hire in rounds".
- #rules-and-verify stays (Discord's required rules channel; Link Roblox + menus live there).
- AFTER KIAN PRESSES IT (Claude, same day): drop the STAFF + LOGS categories from layout/server.yaml (creators_room
  into CREATE), `layout.py preview` must show no moves; rename Star Program -> Partner Creator; old hub channels
  -> archive after the round (plan "Fresh start" 5).
- Files: asbot/launch.py, asbot/cogs/launch.py, core.py (switch, launched, HQ log routing), guard/hq/tickets/staffapps
  switch reads, hiring.open(announce=), layout/hq.yaml member_log, tests/test_launch.py (8 tests).

## Step 10 built (2026-12-04): Missions, Media desk, quiet weeks, Monday reports - pushed (8c35099), waits for Launch
All of it sits behind the new launch switch `hq.crew_work` (in core.LAUNCH_SWITCHES, so Launch turns it on for good).
- **Missions** (asbot/missions.py + cogs/missions.py): every 15 min the bot turns real gaps into missions: tickets nobody
  answered for 6 h (support), QA bugs with 1 repro + Fixed bugs nobody verified for 3 days (qa), player bug posts nobody
  checked for 24 h (qa), radar problems (3+ tickets, last 14 days) with no FAQ answer (support), up to 3 "Clip: ..." jobs
  from the week's #dev-logs (media). Max 8 open per team; a gap makes a mission once (key never reused); an unclaimed one
  closes when its gap is gone; clips last 7 days. My Desk -> **Missions** (claim, send proof, give back), "Waiting for you"
  shows your claims, the duty board shows "Missions open: QA n · Support n · Media n". Claim = 48 h lock, 2 at a time, same
  team only, never your own bug. Proof -> card in the team's -leads channel pinging their manager; anyone above them in
  the chain approves (never themselves) -> Miles (rule `mission`, per-kind pts in config `hq.missions.pts`) + an active day
  for them and the checker; Send it back = reason by DM + a fresh 48 h. No proof in 48 h = back on the board + friendly DM.
- **Media desk** (forum media-desk): Monday 06:00 UTC a new pinned "Media brief · week N" post (what shipped = the week's
  dev-logs with links, what to clip, Submit a clip or post button); the old brief is unpinned + archived. Submit = link +
  one line -> a post tagged Submitted pinging their Supervisor; sending it counts as an active day at once. Approve + post
  -> Miles (YouTube/TikTok = video 6, else social_post 2) + the link posted in main #socials (published) + tag Posted;
  Not this one -> reason by DM, post archived.
- **Quiet weeks**: Monday, for the week that ended: incoming work per team (support = tickets, qa = QA bugs + player bug
  posts, media = dev-logs) under `hq.missions.quiet_below` {support 5, qa 3, media 1} -> that team's bar for that week is
  2 days instead of 3 (crew.week_status / need_for; My Desk shows "n of 2").
- **Monday reports** (asbot/reports.py + cogs/reports.py): 06:00 UTC one crew report per Supervisor with crew (each person:
  🟩/🟨/🟥/🟦, days n/need, Miles, missions open; red flags incl. "N red weeks in a row") in the team's -leads with Add a
  note; the Head's team report (numbers, missions done/open, quiet flag, every Supervisor's report + note, people with no
  Supervisor) when all notes are in or at 18:00; the Director's Monday brief (each team + Head's note, coverage gaps) when
  every Head noted or Tuesday 06:00 -> #management + DM to Kian. Nothing for the launch week itself.
- Tests: tests/test_missions.py 14 ok; all 20 suites ok; pyflakes clean; 36 cogs load offline.
- Not tried live (switch off until Launch). After Launch: watch the first missions appear on the duty board, the first
  brief in media-desk on Monday 06:00 UTC, the first crew reports the Monday after launch week.
