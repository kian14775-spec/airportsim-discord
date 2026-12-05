# Staff HQ v4: Kian's notes -> plan (2026-12-05, s33)

Status: PLAN ONLY. Nothing built. Mini pitch for Kian: artifact "Staff HQ v4" (source
`Claude Coding/Discord Server Revamp/staff_hq_v4/index.html`). Builds on v3 (live today, commits 0733885..6b20063).

Kian's notes (voice, relayed + staff feedback), in one line each:
1. Staff systems heads can customise and build on, like a private-server settings panel (locked core, heads tune).
2. Every card simple, easy on the eye, facts only.
3. Undo for everything that removes or blocks (the wait after being removed from a seat).
4. Crew Agreement as a DM walkthrough, one point at a time, logged somewhere you can see.
5. Lock in every department from how the game + servers really work; weekly requirements incl. chatting in main
   (example: 15 messages, the bot checks); heads can change them.
6. Everything that uses a live picture feels alive: time online ticks every minute, like a real dashboard.
7. Hired / promoted = the bot DMs a step-by-step walkthrough ("mentor"): profile (plays on, language...), rules,
   trainer, first task.
8. Hiring messages in -supervisors deleted when the round is done; simpler review card.
9. Control Tower: resolved SEV cards deleted, kept in a log the right people can see.
10. Exile: "50% of it is yap". Xylor: the handbook card format (bold title line + one plain line under, quote bar);
    the dropdown says "Chapters".
11. (added) No credit for AFK sign-on; find and close every loophole in the staff systems.

## 1. What I checked (read-only)
- Bot code (23k lines). Found: seat removal starts a 180-day "can't apply" wait (hiring.removed_days) with no way to
  lift it; "Not this time" = 30 days, same. Training checks are hard-coded (training.CHECKS); requirement = 3 active
  days (crew.need_days); points/Miles kinds in points.py.
- HQ texts today: hq_guide.yaml 1,458 words + handbook.yaml 2,174 words = 3,632 words. Target: about 1,800 (Exile's
  half), handbook keeps the detail, cards lose it.
- Studio (place 84868482154810, the AS2 build that ships to the live game): in-game admin is OWNER-ONLY (UserId +
  rank 255 of group 35719109, AirModules/Admin). Private-server owners have their own panel (ServerAdmin). So staff
  have NO in-game powers: all Support work is in Discord. Game has a "Tester" badge (bug icon on the name tag,
  Config.Legacy) for early testers; QA tests in this place.
- Old staff hub (read-only, last 50 msgs per channel): Heads built their OWN training programmes as text walls:
  QA (Xylor): Stage 1 basics -> Stage 2 guided testing -> final assessment, resources channel, "react ✅ to confirm
  you read it". Moderation (thatoneguy43 + theearloflemsip): Stage 1 learning + knowledge checks -> Stage 2 practical
  scenarios -> Trial Moderator period. Activity checks were done by hand (polls: "6/11", "5/8"). Mod case logs in a
  forum: 4 of 9 cases = compromised accounts. PR (Wanda): social media + affiliates.
  -> Heads WANT to shape training + checks. Team Settings gives them that inside the system instead of text walls.
- Kian told old staff 12-05: everyone re-applies, hiring opens next week. So the Mentor must be ready before the
  first hires join.

## 2. The idea in one line
Locked core (Kian) + Team Settings (Heads tune inside Kian's limits) + a Mentor that walks every person through
every change in DMs + boards that are alive + Records with Undo for everything. Fewer words everywhere.

## 3. Team Settings ("private server settings" for each team)
Where: a **Team Settings** button on the team's -supervisors card (Heads; Supervisors can view). Kian sees all teams.
Looks like a game's private-server panel: one card per section, each line = name, value, [-] [+] or a toggle, and a
small "Starts Mon 8 Dec" line when a change is waiting.

Sections (each with Reset to default):
| Section | What a Head can change | Kian's limit (locked core) |
|---|---|---|
| Your week | which countable things are required + the number | active days 2-5; main chats 0-50; others 0-20 |
| Training | add / remove / order their own steps (max 8) + training length | 3 core steps always (profile, agreement, team chapter); 7-30 days |
| Quiz | write questions with answers for the training quiz (DM, one at a time) | max 10 questions, pass mark 60-100% |
| Promotion | green weeks needed Junior -> Senior, buddy sign-off on/off | 4-8 weeks |
| Hiring | page-2 questions + interview questions | max 5 + 3 (Discord form limits) |
| Team chapter | their handbook chapter text | 120 words |
| Welcome line | one line from the Head in the Mentor's welcome DM | 25 words |

Rules that stop abuse:
- Team-wide only. No per-person rules. Exceptions = leave, or a "Pass this week" a Supervisor gives with a reason
  (max 2 per person per month, logged, shows in the staff file).
- Requirement changes start next Monday 00:00 UTC (nobody fails a week because the rules moved mid-week). Training
  changes apply to NEW trainees; running trainees keep their plan.
- One change per setting per week. Every change: one line in #staff-news ("QA week: test sessions 1 -> 2 from Mon
  8 Dec · Head of QA"), in Records > Settings with Undo, and in Kian's Your day DM.
- Kian can lock any setting (padlock: Heads see it, can't change it).

Countable things (the bot counts them; a Head picks from this list, can't invent new counters):
| Team | Counts |
|---|---|
| All | active days, main-server chats, test sessions attended, missions done |
| Support | tickets answered, tickets closed well, player reports handled, incidents claimed + resolved |
| QA | bugs logged, repro checks with a note, fixes verified, test sessions on the roll call |
| Content | submissions, approved submissions, Update Party hosted |
Training steps can also be "buddy ticks it" (anything a bot can't count, e.g. "pass the 5 mod scenarios").

## 4. The Mentor (DM walkthroughs)
One DM message that changes step by step (like a game tutorial), never 10 messages. "Step 3 of 8", [Back], and
"Finish later" (except the agreement). State saved, so a restart or a pause resumes at the same step. Not finished
in 24 h: one reminder, and My Desk shows "Finish setup (step 4 of 8)".
DMs closed: the same steps in a private thread in #start-here, one ping.

Hired (Trainee) flow:
1. Welcome: "Welcome to the QA Team, Sam. 8 short steps, about 5 minutes." + the Head's welcome line. [Start]
2. Plays on: [PC] [Mobile] [Console] [VR] (pick all that fit).
3. Language: menu (English, Spanish, Portuguese, French, German, Dutch, Polish, Turkish, Filipino, Other).
4. Your time: "Which clock matches yours right now?" menu of the current time in every zone ("14:32", "15:32"...).
   No UTC knowledge needed. Saved as the time zone.
5. When you're usually on: day buttons Mon-Sun + [Morning] [Afternoon] [Evening] [Night].
6. Crew Agreement: 5 points, one per screen, [I agree] each. Done = "Signed 5 Dec 14:32 · version 3".
7. Your team in 3 lines + [Read the full chapter].
8. Meet your buddy: "@Mia (Senior QA, 15:32 her time) is your buddy. Say hi in #crew-chat." + your first task
   with its button (e.g. [Join Saturday's test session]). Training starts: "0 of 6 done, it's on My Desk."
Promoted / moved team: 2-3 screens: "You're Junior QA now. What changes: ..." + new settings + [Got it].
Agreement changed (new version): everyone gets a 1-screen re-sign within 7 days.
Records: every signature (person, version, time) -> Records > Agreements + the staff file + a line in #staff-actions.

## 5. Records + Undo (one place for history, nothing lost)
Records = a menu on the #leadership card and on staff files: Agreements, Seats (hire/promote/remove), Warnings,
Incidents, Hiring rounds, Settings changes. Who sees: the person's chain (Supervisor, Head), Management, Kian.
Undo / Lift everywhere:
- Remove seat now asks WHY: Fired (180-day wait), Stepped down, Mistake / test (no wait, nothing in the file).
  Undo within 7 days puts the seat back (rank, buddy, history, roles).
- Any wait (180 / 30 days) has [Lift wait] for Heads (own team) + Kian, with a reason.
- Warnings: [Remove] (kept in Records as "removed by X: reason"). Promotions: [Undo] within 7 days. Leave decisions,
  Staff of the Week skip, settings changes: [Undo]. Bot timeouts: [Undo] already exists on Control Tower cards.
- /undo: your last 10 actions with an Undo button (15 min for everyday actions).

## 6. Live boards ("alive, not frozen")
Applies to every picture: Ops Center, Control Tower status, Dev board, and the private views (My file, Roster,
Coverage, Staff file).
- Redraw every 60 s while anything on it is live (someone on duty, an open incident, a live test session); on
  change (~1.5 s, built) otherwise. Times inside tick: "on for 1h 12m", "waiting 12m", the clock, the sparkline.
- Change markers: a number that moved since the last picture shows a small +2 / -1 for one minute; a new row "NEW".
- Under the picture, Discord's own live timestamps (free, tick by themselves in every viewer's app): "Updated a few
  seconds ago", "Next gap in 3 hours", and times in each viewer's OWN local time.
- Private views stay live for 14 minutes (Discord allows edits for 15), then show [Refresh].
- Cost guard (Railway free $1): egress is $0.05/GB. Pictures shrink from ~136 KB to ~50 KB (256-colour PNG), and a
  picture is only sent when its pixels changed. Ops Center live ~16 h/day = ~1.4 GB/month = ~$0.07. A meter in
  the selftest; if the month runs hot it drops to every 2 minutes by itself.

## 7. Clean channels (cards that finish, leave)
- Control Tower: Resolved -> the card shrinks to one line ("Resolved by Mia in 4 min") for 10 minutes, then is
  deleted. The full card lives in Records > Incidents (Support Supervisor+, Management, Kian), searchable by person.
- Hiring: review = one applicant per card (name, 3 answers, [Yes] [Maybe] [No], who voted). When the round is
  decided, every hiring card in -supervisors is deleted; Records > Hiring keeps the round. Applications still
  delete after 90 days (built).
- Rule for every bot card: when its job is done it goes; the history is in Records.

## 8. Text diet (Exile + Xylor + Kian)
- Card body max ~40 words. Lists in Xylor's format: `# Title`, `**Index:**`, quote bar, `1. **Title**` on its own
  line, one plain sentence under it. No tiny number badges, no "title · description" crammed on one line.
- Dropdowns: one word ("Chapters", "Views", "Settings", "Records").
- Handbook = the one full place (bullets, chapters max 120 words). Every other card: what it is + what to press.
- Target 3,632 -> ~1,800 words. I show a before/after count when built.

## 9. Departments, locked (from Studio + the old hub + the servers)
| Team | What they do | Default week (Head can tune) |
|---|---|---|
| Support | Discord only (no in-game powers): tickets (game help, purchases, liveries), player reports, appeals (Senior+), chat moderation in main, Control Tower incidents (hacked accounts = most cases) | 3 active days · 15 main chats · 3 tickets or reports handled |
| QA | Test updates in the AS2 test place before they go live, log bugs in the format, repro checks, verify fixes, test sessions | 3 active days · 15 main chats · 2 QA actions · roll call at 1 test session when one runs that week |
| Content | Clips, screenshots, posts for socials, creators + affiliates, Update Party with Support | 2 active days · 15 main chats · 1 submission |
| Management | Heads + Ops: Team Settings, hiring rounds, check-ins, promotions | 3 active days |
| Developers | Kian + Dalz: Dev Desk. No requirements | - |
Kian's example (15 chats) is the default for every team; Heads tune 0-50.

## 10. Loopholes found + fixes (Kian: no AFK farming, no fake credit)
| # | Loophole (found in code) | Fix |
|---|---|---|
| 1 | Sign on and go AFK to look busy | Sign on gives NOTHING (no Miles, no active day, no Staff of the Week). It only says "I'm around". Hours shown everywhere = WORK time (between real actions, gaps over 20 min cut), not signed-on time. "Still on?" at 45 min stays. |
| 2 | QA test session: Join + Leave count as work (qasessions.py) | Only the roll call DURING the live session counts, plus a logged bug or Done after 20+ min on the call. |
| 3 | QA "I can reproduce" vote = active day + Miles with no proof | Vote needs a one-line note (device + what you did). Miles only when the vote matches the final result. |
| 4 | Fast-reply Miles for a 1-word reply | Paid only when that ticket then closes well (no low rating, not reopened in 24 h). |
| 5 | Close tickets fast to farm "closed" | No credit for a ticket closed with no staff message, or reopened within 24 h. |
| 6 | Spam 15 messages in main for the chat goal | Bursts count once: 1 message per 2 minutes counts, so 15 = ~30 min of being around. Deleted by mods / AutoMod = not counted. Chat never counts as work or Miles (already the rule). |
| 7 | Leave to dodge the bar | 14 self-approved days per 60 days; more goes to the Supervisor. |
| 8 | Heads set 0 requirements for friends | Kian's limits, team-wide only, logged, in Kian's Your day DM. |
| 9 | Staff of the Week = whoever farmed the most Miles | Needs 2+ different kinds of work that week, green week, no warning; quality first (ratings, confirmed bugs). |
| 10 | Two accounts, two seats | One Roblox account = one seat (checked at hiring + profile). |
| 11 | Approving your own leave / promo / mission | Never your own; it goes one level up. (Check every approval path when building.) |
| 12 | Removed by mistake = locked out 6 months | Remove asks why; Undo + Lift wait (section 5). |
| 13 | DMs closed = Mentor stuck, "Still on?" never answered | Thread fallback; closed DMs = shift ends at the last action (built). |
| 14 | Bot restarts mid-walkthrough | Mentor state in the database, resumes at the same step. |

## 11. Build order (one run after Kian's yes; tests + selftest + live check each)
1 Text diet + Xylor card format + "Chapters" (every HQ card). 2 Loophole fixes 1-14. 3 Records + Undo + remove-why.
4 Mentor (hire, promote, agreement + re-sign, thread fallback). 5 Team Settings (week, training + quiz, promotion,
hiring, chapter, welcome line) + countable list + chat counter. 6 Departments + defaults into Team Settings.
7 Live boards engine (60 s, markers, live timestamps, 14-min private views, size + cost guard). 8 Clean channels
(Tower + hiring). 9 Deploy, selftest, walk every HQ channel, a test hire with an alt through the Mentor.

## 12. Kian's calls
1. Chat goal: bursts count once (1 per 2 min), so spam doesn't help but random chat does. OK?
2. 15 chats a week as the default for every team (Heads tune 0-50). OK?
3. Remove seat asks Fired / Stepped down / Mistake; only Fired starts the 180-day wait. OK?
4. Heads change settings inside your limits, starting next Monday, logged. OK?
5. Records (agreements, incidents, hiring) visible to the person's chain, Management and you. OK?
6. Build it all in one run?

## 13. Build status (2026-12-05, s34)
- ALL 8 build steps done and live (commits c19cc8a..b3c7e99, fix a7201a5). Deploy success, selftest 50/50, 31 suites ok.
- Kian's add-on done: Mentor walks every rank (hire + promotion), Heads get the Team Settings how-to with a button;
  application card redesigned (glance line, quick read, trimmed answers + Full answers, cards leave when done).
- Week goals switch on Monday 2026-12-07 (W50). Existing staff get no Mentor DMs.
- New commands: /records, /undo, /lift, /team-settings.
- Left: the alt hire through the Mentor (Kian's alt; steps in HANDOFF s34).

