# Staff HQ v2: every channel explains itself (plan, 2026-12-04)

Kian's verdict on HQ v1: "I have no idea what is what. Not even me." Channels nobody understood (crew-room, the
-leads channels, help-desk, reports, appeals, media-desk, ops-log, member-log, management, staff-files,
livery-review), empty channels, a two-line handbook, an emoji-square duty board, a cluttered Control Tower card,
the test-session planner shown to everyone, no proper bug-report format, and a team called "Media" that we
don't have. Bar: professional, corporate, simple, creative, nothing cluttered or overdone. "You decide how it works."

Mock for Kian (one page, pictures): `Claude Coding/Discord Server Revamp/hq_v2_mock/index.html` (artifact link in
HANDOFF). Nothing below is live until he says yes.

## The 6 rules HQ v2 follows
1. **One sentence per channel.** If a channel can't be said in one plain sentence, it's merged or removed.
2. **Every channel opens with a guide.** Text channels: a pinned "About this channel" card at the top. Forums: a pinned "How this works" post. Each guide has the same 3 parts:
   *What it's for* · *Who uses it* · *What you do here*. No empty channel, ever.
3. **The Handbook holds everything.** A read-only forum, one page per post: the staff basics for everyone, one
   page per team, one for leaders. Each team's channels link to their page.
4. **Pictures, not emoji grids.** Boards are drawn (duty board, Control Tower, Dev Desk) in one look: an airport
   information display (charcoal, white type, signage yellow headings, one colour per team). Code: asbot/hqart.py.
5. **Planning tools live with the planners.** Staff see results (upcoming sessions, open bugs); the buttons to
   plan/approve live on My Desk (by rank) or in the team's supervisors channel.
6. **Nothing for later.** A channel exists only when its feature works. livery-review goes until step 9 is live.

## New map (old name -> new name)
Emoji + "・" prefix so the list scans at a glance. Renames keep every message (layout `was:`).

| Category | Channel | One sentence | Who sees it | Pinned |
|---|---|---|---|---|
| WELCOME | 👋・start-here (start-here) | Your first 5 minutes: sign the Crew Agreement, read your team page, open My Desk. | all staff | Welcome card (sign strip) with 3 steps + Crew Agreement card |
| | 📘・handbook (NEW forum) | Everything about working here, one page per post. | all staff, read-only | the pages themselves |
| | 📢・staff-news (crew-notices) | Promotions, Staff of the Week and changes for everyone. Only the bot and Kian post. | all staff | guide |
| CREW | 💬・crew-chat (crew-room) | Talk to the rest of the staff: questions, ideas, off-topic. | all staff | guide (one line) |
| | 🛫・duty-board (duty-board) | Sign on when you work, open My Desk, see who's on. | all staff | the live board (picture) |
| QA TEAM | 🐞・bug-reports (qa-bugs) | Every bug is one post: report it, reproduce it, verify the fix. | QA + bosses | "How to report a bug" post with the Report a bug form |
| | 🧪・test-sessions (test-sessions) | Upcoming test sessions: join one, get reminders, test together. | QA + bosses | Upcoming sessions board (Join); no planner |
| | 🔒・qa-supervisors (qa-leads) | For QA Supervisors + the Head of QA: approvals, Monday reports, planning sessions. | QA Supervisor+ | guide + Plan a session |
| SUPPORT TEAM | 🎫・tickets (help-desk) | Player help tickets (help, purchases, bugs): take the next one, reply through the bot. | Support + bosses | "How tickets work" post (+ Take next ticket) |
| | 🚩・player-reports (reports) | Reports about players or members: check the proof, act, close. | Support + bosses | "How reports work" post |
| | ⚖️・appeals (appeals) | Players asking for a punishment to be lifted. Senior Support and up; never the person who gave it. | Senior Support+ | "How appeals work" post |
| | 🔒・support-supervisors (support-leads) | For Support Supervisors + the Head of Support: approvals, Monday reports. | Support Supervisor+ | guide |
| CONTENT TEAM | 🎬・content-desk (media-desk) | This week's brief + where you send your clips and posts. | Content + bosses | the weekly brief (Submit button) |
| | 🔒・content-supervisors (media-leads) | For Content Supervisors + the Head of Content: approvals, Monday reports. | Content Supervisor+ | guide |
| CONTROL TOWER | 🛰・control-tower (control-tower) | Live safety incidents in the main server (raids, hacked accounts, reports): claim, act, resolve. | Support + Management | status board (picture) + guide |
| | 📜・staff-actions (ops-log) | A record of every action staff and the bot take (bans, timeouts, role changes), so anything can be checked later. | Management, read-only | guide |
| | 👁・chat-log (member-log) | Deleted and edited messages, joins and leaves in the main server (after launch). | Support + Management, read-only | guide |
| LEADERSHIP | 🏛・leadership (management) | Heads, the Ops Manager and the Director: plan, decide; the Monday brief lands here. | Management + bosses | guide |
| | 🗂・staff-files (staff-files) | One private file per staff member (notes, warnings, history). Kian only. | bosses | guide |
| DEVELOPERS | 🛠・dev-desk (dev-desk) | Kian + Dalz's live board of everything waiting on the game. | devs | Dev board (picture) + Add item |
| | 📋・dev-board (dev-board) | One post per dev item, searchable; the bot keeps each one up to date. | devs | guide post |
| ~~livery-review~~ | removed | Back with step 9 (needs the Roblox key). | | |

Categories renamed: START -> WELCOME, QA -> QA TEAM, SUPPORT -> SUPPORT TEAM, MEDIA -> CONTENT TEAM,
MANAGEMENT -> LEADERSHIP. Channel topics = the one sentence above.

## "Media" -> **Content Team**
They make clips, shorts, posts and trailers for the game's socials. Renamed everywhere: HQ role Media -> Content,
main role Media Team -> Content Team (`was:` keeps holders), config `hq.teams.media` label "Content" (the internal
key stays `media` so seats/tables don't move), all texts, launch message. Ranks read "Senior Content",
"Head of Content".

## 👋 start-here
1. **Welcome card** (slim HQ sign strip): "Welcome to Staff HQ, the place where Airport Simulator's staff work."
   Three numbered steps, each one line + its button:
   - Sign the Crew Agreement → **Read & agree** (opens the Agreement; your team channels open after).
   - Read your team's page → link buttons: **QA** · **Support** · **Content** · **Leaders** (to the handbook posts).
   - Open My Desk → **My Desk** (your week, missions, leave, ID card).
2. **Crew Agreement card**: 5 short sections with a heading each (Confidentiality, Respect, Staff powers,
   Talking to players, Your commitment), each 1-2 lines; **I agree** button; agreed people see "✓ Agreed on <date>".
The old "Open a Handbook page" select goes (the handbook forum replaces it; My Desk keeps a Handbook link).

## 📘 handbook (forum, read-only, bot-owned; one Components-V2 card per post, each with a numbered sign strip)
Everyone:
1. **Welcome aboard**: what Staff HQ is, your first day (Agreement → team page → My Desk → Sign on), who to ask.
2. **Map of Staff HQ**: every channel above, one line each, grouped by category.
3. **Your week**: active 3 days (what counts, what doesn't), quiet weeks (2 days), Sign on/off + Still on?,
   leave (≤14 days automatic, 15-30 Supervisor, 30+ Director), Miles, streaks, Staff of the Week.
4. **Ranks and growing**: Trainee → Junior → Senior → Supervisor → Head; what each does; training (14 days, buddy,
   5 checks); how promotions happen (Ready cards, who approves).
5. **Raise it + the chain**: who you report to, how Raise it works, 48 h auto-move up, problems about your manager.
6. **Code of conduct**: the standard (confidential, respectful, powers only for the job, through the bot, never ask
   for passwords), discipline ladder (Note → Warning → Final → Removal), appeals one level up, leaving (resign,
   Alumni, return within 90 days).
7. **Missions**: what they are, claim (48 h), proof, who approves, Miles.
Teams:
8. **QA Team**: what QA does; a bug's life (New → Reproduced → Confirmed → With devs → Fixed → Verified); a good
   report; severity S1-S4; exploits never public; test sessions (join, roll-call, Miles); verifying fixes.
9. **Support Team**: how tickets reach you (Take next ticket), first reply in 2 h, tone and canned replies, Ask a dev,
   closing (how it was solved + rating), reports and appeals rules, the Control Tower (SEV levels, claim, resolve).
10. **Content Team**: what we make, the Monday brief, how to submit, what gets approved, brand rules (no leaks, no
    unreleased builds, credit the game), Miles per piece.
Leaders:
11. **Leading a crew** (Supervisors + Heads): your crew, approvals (leave, missions, promotions), weekly check-ins,
    the Monday reports flow (your note moves up), Notes/Warnings, hiring rounds.

## Card redesigns
- **Duty board**: picture = "ON DUTY NOW" rows (team colour stripe, name, title, on since, their local time) +
  "When the crew is usually on" (24 bars, average people per UTC hour, "now" marker). Under it: My Desk · Sign on ·
  Sign off · Take leave · Missions (count). The red-hours line moves here only (not on the Tower too).
- **Control Tower**: picture = status block (ALL CLEAR green / N OPEN orange-red by SEV) + Yesterday as 4 tiles
  (Incidents · Tickets · New bugs · Timeouts). Open incidents stay one card each below.
- **Dev Desk**: picture = 4 columns New / Planned / Doing / Ready for update with counts and P-colour cards; text
  list under it with links, each item ONCE (v1 listed DEV-1 twice). Deleted posts close their item (fixed 99b79e3).
- **Bug reports**: Report a bug form (5 parts): title · what happened, step by step, and what should have happened ·
  device (PC / Mac / Phone / Tablet / Xbox / PlayStation / VR) · how often (every time / sometimes / once) · proof
  (screenshot or clip, optional upload). The post shows them as labelled lines. QA guide post explains a good report.
- **Test sessions**: #test-sessions shows only "Upcoming sessions" (date in your own time, focus, 3/8 joined, Join).
  **Plan a session** moves to My Desk (Senior QA and up) and the qa-supervisors guide. The stray empty message goes.
- **Supervisors channels + leadership + logs**: "About this channel" guide card.
- **Forums (tickets, player-reports, appeals, dev-board)**: pinned "How this works" post; before launch it also says
  "Tickets arrive here from launch day."

## No plane banners (Kian, 2026-12-04)
Kian doesn't like the big plane banners (main server ones too), so HQ uses none. Instead: a slim airport gate-sign
strip (hqart.sign: yellow code block + title) on the Welcome card and each handbook page, and the drawn boards.
Signs and boards are drawn at runtime into assets/banners/sign_*.png / board_*.png (git-ignored).

## Built 2026-12-04 (commit 477db5b)
Texts: config/hq_guide.yaml. Code: asbot/hqguide.py + cogs/hqguide.py (start-here, handbook, guides),
desk/tower/devdesk boards (hqart), cogs/qa.py Report a bug form, cogs/qasessions.py upcoming board, tickets forums
explain themselves before launch. Layout applied live from the PC (backups/), livery-review deleted (it was empty).

## Build order (after Kian's OK)
1. Layout: hq.yaml renames + handbook forum + livery-review out; server.yaml Media Team → Content Team.
   `layout.py preview` (expect: renames only, 1 new forum, 1 removed channel, 2 role renames), backup, apply from PC.
2. Texts: config `hq_text` rewritten (agreement sections, 11 handbook pages, channel guides); "Media" → "Content".
3. Cards: asbot/hqguide.py posts/keeps every guide + the handbook posts (cards.post_card / forum_card, idempotent).
4. Boards: duty board, Control Tower, Dev Desk use hqart pictures (re-render only when the data changes).
5. QA: Report a bug form (modal with selects + file upload), card fields; test sessions board + Plan on My Desk.
6. Tests for each, full suite, push, check every channel by REST, selftest.
