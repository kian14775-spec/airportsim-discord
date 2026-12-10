# Staff HQ test week (2026-12-10 to 2026-12-15)

Testers: Jinx, The Earl of Lemsip, Velar, geo, uhXylor. Kian = Director + developer. Dalz is out.
Rule: no help. Testers find everything from the server itself.
The brief: `part1_messages.txt` (8 posts, pinned in #test-week). Part 2: `config/planner.yaml` (the bot posts it itself on Sunday).

## 1. Kian has nothing to type
- **Seats:** the bot set the whole cast itself on 2026-12-10 08:20 UTC (plan `tw1-cast`), and swaps Earl to Operations Manager on Sunday 13 Dec 08:00 UTC (plan `tw2-cast`) together with the 6 part 2 posts. How: `asbot/planner.py`, `config/planner.yaml`.
- **Only if you feel like it** (you are the game's developer in the test; the bot DMs you when it is your turn):
  answer the Ask a dev card, set a bug's Dev Desk item to Ready or Shipped so QA can re-test it, decide Jinx's 35-day leave.
  Skip them and those 3 paths simply stop at you; everything else still runs.

## 2. What I found before anyone tested (live read, 2026-12-10)

| # | Finding | Status |
|---|---|---|
| 1 | Slash commands were off for every non-admin in Staff HQ (base permission "Use Application Commands" off). Kian is admin, so he never saw it. | FIXED: on for @everyone in HQ; `tools/selftest.py` checks it |
| 2 | The bot works on seats, not roles. Hand-given roles only open channels. | FIXED: the restart reset everyone's roles to their seat |
| 3 | Hand-given roles showed channels the seat should not (a QA Trainee saw #leadership). | FIXED with 2 |
| 4 | Dalz held the one Operations Manager seat without signing: raises would park on him for 48 h. | FIXED: seat removed by the plan |
| 5 | Kian had given himself a Junior Support seat. `/seat remove` on yourself is refused, even for the Director. | Seat removed by the plan (force). The refusal itself is still there |
| 6 | `hq.crew_work` was off: Missions, the Content desk, quiet check-ins and the Monday reports said "starts on launch day". | ON for the test week |
| 7 | A hiring round is public (#now-hiring, Hiring alerts ping, #announcements line). | The #announcements line is off for the test (`hq.hiring.announce: false`) |
| 8 | Game ban appeals need the Roblox Open Cloud key (not set): Accept can't unban in the game. | Open. Testers will hit it |
| 9 | Nothing told you how to end leave early (Jinx, first tester finding). | FIXED: the approval reply and My Desk now say where I'm back is |
| 10 | A claimed mission gives no directions and no place to see it again (Jinx + geo, 08:18 UTC). | FIXED: the claim reply and Missions > Yours say what to do, where (link to the ticket / bug), and the proof. QA and Content missions say "In the game" |
| 12 | `/seat set` showed "The application did not respond" although it worked (Jinx). It answered after Discord's 3 seconds. | FIXED. A sweep found 35 more buttons / forms with the same fault: the 21 in Staff HQ are fixed, 15 in the main server (roles menu, feedback forms, party buttons, old duty cards) are open |
| 13 | `/hiring open` refusal did not say which team was picked or what to pick (Jinx was refused as Head of Support, most likely with another team chosen). | FIXED: names the team and tells a Head which one is theirs |
| 14 | Training "ID set up" stayed open for geo: verified by Bloxlink, so the bot had no Roblox account, and its Verify button said "already verified, nothing to do". | FIXED: Verify says the account is still missing (button is now the main one), the training card names the missing half and where to press |
| 15 | A Trainee is stuck when the only person above them is away (geo waited on Velar for the buddy checks). The bot only swaps a buddy after 3 quiet days. | Worked around: a plan step did the buddy's part as the Director. Sign-off still needs Velar or Kian. The gap itself is open |
| 16 | Team Settings card was shorthand ("shadow 2 · solo 3 · no quiz", "chapter 0 words"), unreadable for a new Head (Jinx). | FIXED: full sentences, one section per topic. About 40 more staff card texts were rewritten the same way (commit 18c615e) |
| 17 | A new seat shows no roles until the person signs the Crew Agreement, and the one who assigned it was not told (Kian saw "seat gives no roles"). | By design; the `/seat set` reply now says so. Earl has still not signed |
| 18 | 13 old hub roles still sat in Staff HQ. | 7 dead ones deleted (backup in `backups/`). The last 6 (Chief Executive Officer, Airport Board, Head of Moderation, Moderator, Quality Assurance, Moderation Mentor) deleted 2026-12-10 09:16 UTC on Kian's word ("Delete now"); backup with members and channel access in `backups/roles_hq_old6_2026-12-10_1116.json`. The OLD HUB category still exists but only admins see it now; 19 old-hub staff without a seat see only what everyone sees |
| 11 | The first brief was too heavy: a 4-line note template and 12 tasks each at once ("lots of tasks", "I feel stupid"). Two testers also thought they had to test in the game. | FIXED: brief v2, split by day, notes in plain words, "this server, not the game" |
| 19 | Slow buttons and forms: `/seat set` showed "the application did not respond" (Jinx). 36 handlers did slow work before answering. | FIXED for the 21 in Staff HQ (answer first, then work). 15 in the main server are open |
| 20 | Cards packed facts into one dotted row ("0 applied of 150 max · 0 shortlisted · ..."); staff log cards were one long line. | FIXED: one fact per line on the hiring round, applicant, votes, ranking, Records, Your day, missions, Team Settings history; staff log cards have a heading and one line per fact |
| 21 | My Desk was a wall of text with day marks. | FIXED: a picture drawn fresh on every open (day tiles, a bar per weekly number, Miles, green weeks) |
| 22 | A tester who is away blocks the others (uhXylor at school could not apply, so Jinx could not test review to hire). | FIXED: plan step `apply` lets the bot stand in (application filed like the real form, answers say TEST; the bot also answers in the interview thread, and the away person is not pinged). Kian's rule: the bot fills in wherever someone is away |
| 23 | `/hiring open` did not say what happens next (Jinx asked "then I need to hire? and done?"). | FIXED: the reply lists the 4 steps with the button names; the **?** on the round card explains 5 steps |
| 24 | Ops Center hour chart missed a shift in the first 10 minutes of a new hour. | FIXED (counted hour by hour) |
| 25 | Jinx pressed **Interview** and saw "nothing changed": the result line sat on top of a very long applicant card. | FIXED: the applicant card is short (who, votes, facts, "Just now", "What to do now", then the buttons); the answers are behind **Read their answers** |
| 26 | The interview made a thread in the MAIN server, so the Head had to leave Staff HQ (Kian: "that'd just be weird"). | FIXED: the applicant gets the questions by DM (button + form); answers and follow-ups land in a thread under the round card in Staff HQ. No bot thread is made in the main server any more |
| 27 | The stand-in gave one "(Test)" line for everything. | FIXED: one answer per question from `hq.hiring.stand_in` in config/bot.yaml; stand-ins get no DM and no ping |
| 28 | Applicant card said "Active this week (8 of 7 days)". | FIXED: 7 calendar days, never above 7 |
| 29 | Time zone form asked for "UTC+2"; Jinx's stayed UTC. | FIXED: it asks "What time is it for you right now?" and works the zone out |
| 30 | Ops Center and My Desk looked like dead pictures (Kian: "live like a website"). | FIXED: both are looping GIFs (the live dots pulse, a light runs over bars that are still filling). Ops Center redraws every minute, day and night. An open My Desk checks every 20 seconds and right after a desk button, for 14 minutes, then says how to get a new one |
| 31 | Welcome / hired / promoted messages did not say what to do. | FIXED: each says welcome (or well done), then a numbered list: setup, Handbook, My Desk, Raise it. A team move no longer says "well done". #crew-notices gets a welcome line for a new seat |
| 33 | The live pictures "flashed white" (Kian). The whole picture changed shade once per loop: frame 1 used a different colour mapping than the rest (820,000 pixels changed). | FIXED: every frame uses one mapping (a few hundred pixels change per frame now), no white light, a slower softer pulse (12 frames, 160 ms) |
| 34 | A player's question (ticket 0056, "can I upload a video in liveries") landed on the dev board as DEV-7. Kian: the bot must check it is a real game bug, and staff must not type the report. | FIXED: **Send to devs** is one press. `asbot/devgate.py` checks the member's words: game bug / purchase gone wrong / exploit go straight through; a question, an idea or an empty ticket get a "Not sent" card (why + what to do; 2 buttons to send it anyway). The bot writes the whole report (what the player said, area, device, where, aircraft, steps, priority, player) and copies the ticket's screenshots under the dev card. **Fix the report** lets staff correct it. Devs have **Not for devs** (item off the board, ticket back to Support). DEV-7 removed by plan `dev7-back` |
| 37 | Send to QA had no check and no screenshots (Kian: "Yes, add it"). | FIXED: same one press as Send to devs (`QA.send_from_ticket`): the bot checks it is a game bug, writes the report, copies the screenshots into the bug post. A question / idea gets a "Not sent to QA" card with **It is a game bug**; purchases and exploits are pointed to **Send to devs** (never on the QA board) |
| 38 | Jinx (Head of Support, 10:21 UTC): "Whats qa? Like the job and all that". The bot used "QA" without saying what it is. | ANSWERED in #test-week; the ticket guide's **Send to QA** line now says "QA is the team of testers" (goes out with the next deploy). To check: does the Handbook explain every team in one line? |
| 39 | Kian (screenshot of the Ops Center day chart): "make sure the pictures are accurate, easy to understand". Checked every number against its query. THREE were wrong: (a) Ops Center said 2 on duty, Control Tower 1 (the tower wanted an active seat, Kian has none); (b) the bar of the running hour showed 1 with 2 people on the list (the 20-minute no-AFK rule was used for presence); (c) the queue counted tickets that wait on the member ("waiting", "closing") as "waiting for staff". Also "of 4 staff" left the signed-on Director out, and the ticket desk card counted on-duty people from the old duty table. | FIXED (573e3a6 + next): `crew.signed_on()` is the one meaning of on duty (Ops Center, Control Tower, ticket desk card); an open shift counts to now in `people_per_hour`; queue = `status='open'`. Verified live 10:39 UTC: 2 of 5 on duty, running hour 2, queue 7 tickets (was 8) |
| 40 | The pictures had bars without numbers, "median", "5/11h", "169m", dotted labels, "Qa" on the staff file, and all hours in UTC. | FIXED: the count sits on every bar, column headers DOING / THEIR TIME / ON FOR, "usual wait" + "2h 49m", "5 of 11", legend were on / usually on / nobody, date on YESTERDAY, tiles say what they count; under the Ops Center picture one line gives the UTC time and the next gap on the reader's own clock (`Desk.board_clock`, Discord timestamps) |
| 41 | Text audit (agent, 30 findings): teams never explained, codes and channel names not clickable, numbers without meaning. | FIXED the top ones: handbook has "The teams" + a job line per team + what a seat is, Channels chapter one per line; QA-n codes link to their post; #ideas, #start-here, My Desk, #test-sessions, #staff-news are links in the welcome DM, leave DM, gate cards, session texts; priority has words ("P2 (fix in the next update)"); weekly report says what Green / Amber / Red mean and gives gaps as time spans. Second pass (Kian: "Yes, fix them"): incident titles read "Hacked account, SEV-2 (serious)" (`tw.sev_text`); slash commands in Staff HQ texts are command links (`asbot/cmdlinks.py`, ids learned at sync, off in DMs); every "My Desk → X" is "Open My Desk in #ops-center and press X"; leaders' channels, #socials and the Content desk are links; QA guide, session summary and the QA goal label in plain words. LEFT: old Staff Duty cog texts (not sure staff still see them), #now-hiring in the handbook (the channel only exists while a round is open) |
| 42 | Kian: "be creative idk do things". | DONE: the Control Tower's status light is a radar screen (beam turns once per 2.6 s, one blip per open incident in its severity colour). Only the radar and the header dot move (test `test_control_tower_radar`). Also DONE: an arrivals flip board under the welcome / promotion line in #crew-notices (name, seat, boss, staff number, date; letters spin, settle, rest; test `test_arrivals_board`). Not seen live yet: it needs a real hire or promotion. Idea not built yet: passport stamps on My Desk for green weeks |
| 35 | 15 main-server buttons / forms answered after slow work ("interaction failed" risk). | FIXED: 14 defer first (bugs, community x4, creators x2, forums x3, guard, hub x2, verify roles menu). Left: helpcenter "still" path (opens a form) |
| 36 | Ticket, duty, mod log, audit log, QA, tower, test-session cards still had dotted rows. | FIXED: one fact per line (53 texts) |
| 32 | Hiring: do the cards go away when hiring is done? | CHECKED: #now-hiring is deleted when the last round closes (seen live 09:15 UTC); the round card in the supervisors channel is deleted when every applicant has an answer, and one line stays in #staff-actions. The interview thread is closed and archived on the decision |

## 3. The cast

One person in every position a decision needs. 5 people can't fill 3 teams at once, so one seat changes on Sunday and testers move two more themselves.

### Part 1: Thu 10 to Sat 12 Dec (Support + QA, the new-hire path)
| Tester | Seat | Reports to | Main jobs |
|---|---|---|---|
| Jinx | Head of Support | Kian | opens the hiring round, Team Settings, records, remove + undo, appeals, takes over the incident |
| Earl | Support Supervisor | Jinx | blind review, trains + promotes the new Trainee, leave 15-30 days, warnings, claims the incident |
| uhXylor | none > applicant > Support Trainee | Earl | player tickets, the real hiring path, the full new-hire walk |
| Velar | Head of QA | Kian | Team Settings, trains geo, bug confirm, test session |
| geo | QA Trainee | Velar (no QA Supervisor: an empty seat skips up) | bugs, session, training, the raise nobody answers for 48 h |

Why Jinx is the Head: every Support path starts with the Head (the hiring round above all), and Jinx was the most active tester on day 1. Earl had not started 90 minutes after being seated; as Supervisor, anything Earl leaves can be done by the Head.

### Part 2: Sun 13 to Tue 15 Dec (Ops, Content, exits, the Monday machinery)
| Tester | Seat | Who makes the change |
|---|---|---|
| Earl | Operations Manager | the bot, Sunday 08:00 UTC |
| Jinx | Head of Support (stays) | - |
| uhXylor | Junior Support > Senior Support | Jinx |
| Velar | Head of QA (stays) | - |
| geo | QA > Junior Content | Earl (as Ops: a cross-team move) |

## 4. Who tests what (every system has a doer and a decider)

| System | Doer | Decider / other side | Refusal test |
|---|---|---|---|
| Hire through a round (public form, blind review, shortlist, interview, hire) | uhXylor applies | Jinx runs, Earl votes | Earl tries to hire, Velar tries to open a Support round |
| Mentor walk: hire | uhXylor (Trainee), Earl (Supervisor) | - | - |
| Mentor walk: promotion | Jinx + Velar (Trainee > Head), geo + uhXylor (Trainee > Junior), Earl (> Ops) | - | - |
| Mentor walk: team move | geo (QA > Content, part 2) | Earl (Ops) | Velar tries to move geo back |
| Crew Agreement gate | Earl, uhXylor | - | channels before signing |
| Handbook + search, channel guides, ? buttons | all | - | - |
| My Desk, ID card, /org, Ops Center, View menu | all | - | leader views as a Trainee |
| Week goals (days, 15 chats, team work) + anti-cheat | all | - | spam, deleted messages, idle sign-on |
| Leave up to 14 days, I'm back | all | auto | silly dates |
| Leave 15-30 days | uhXylor, geo, Velar | Earl / Velar / next level up | - |
| Leave over 30 days | Jinx | Kian | - |
| Raise it: normal, urgent, about my manager, game change | all | manager / one above / Kian | - |
| Raise it: 48 h auto move-up | geo | Velar must not answer | - |
| Raise it: Emergency | Earl (drill) | Kian + Heads paged | - |
| Training (buddy, checks, quiz, sign-off) | uhXylor, geo | Earl, Velar | - |
| Trainee > Junior | uhXylor, geo | Earl (Supervisor), Velar (Head) | Earl tries Senior |
| Note / Warning + undo | uhXylor gets both | Jinx (Note), Earl (Warning) | Jinx warns Velar |
| Seat remove (mistake) + undo | uhXylor | Jinx | Earl tries |
| Fired > 180-day wait > lift > undo (part 2) | uhXylor | Jinx | uhXylor tries to rejoin and to apply |
| Resign, cancel, real resign, rejoin | geo, Velar | their Head / Ops | - |
| Team Settings | Jinx, Velar, Earl (Ops, part 2) | - | Earl as Supervisor (view only) |
| Records, undo, lift | Jinx, Velar, Earl (Ops) | - | too-old undo |
| Tickets (Help Center, take, reply, staff note, Ask a dev, Send to QA, close, rating, no-reply auto-close) | Jinx, Earl answer | uhXylor, Velar, geo are the players; Kian answers the dev card | geo + Velar try to take one |
| Player reports | geo files | Jinx / Earl | - |
| Appeals | uhXylor files | Jinx (Senior+ only) | Earl, uhXylor as Trainee |
| Control Tower: report card, claim, idle 30 min, take over, resolve, undo the timeout | Earl + Velar + geo report uhXylor's message | Earl claims and goes quiet, Jinx takes over | uhXylor (Trainee), Velar, geo |
| Report about a staff member (goes private) | all (everyone list #11) | their manager | - |
| QA bug life (log, 2 testers, confirm + severity, devs, fixed, re-test) | geo, Velar | Kian = developer | geo confirms, tests their own |
| Bug from a player ticket | Support sends | Velar, geo | - |
| Test session (plan, join, reminders, roll call, wrap-up, cancel) | Velar hosts, geo joins | - | geo plans |
| Dev Desk (items, P1 DM, statuses) | Kian | - | - |
| Content desk (submit, yes to #socials, no) part 2 | geo | Earl (Ops) | - |
| Missions (part 2) | all | manager approves | never-finished claim |
| Monday: Staff of the Week, crew > team > leadership reports, new week goals | automatic 14-15 Dec | all read | - |
| Your day DM | all | - | - |
| Staff HQ door (join with no seat) | not tested: `lock_door` is off until launch | | |
| /launch | not tested: that is the real launch | | |

## 5. What a week can't show
- Junior > Senior needs 4-8 green weeks. Quiet DMs fire on day 5, 8 and 14. Supervisor / Head "Ready" cards need a record.
- SEV-1 and SEV-2 incidents (raid, hacked account, mass bans) can't be faked safely. Only the report card (SEV-3) is tested.
- The honeypot (#dont-post-here) softbans whoever posts: not on any tester's list.

## 6. Done on 2026-12-10
- 08:07 UTC: Staff HQ @everyone got Use Application Commands.
- 08:1x UTC (commit 510c0c9): `hq.crew_work: true`, `hq.hiring.announce: false`; the restart reset roles to seats.
- Temp channel #test-week (id 1580496155060604950, CREW category, not in layout/hq.yaml, member overwrites for the 5 testers).
- 08:20 UTC (commit ebd68e1): plan `tw1-cast` ran: Dalz, Kian's random seat and uhXylor's seat removed; Earl Support Supervisor, Jinx Head of Support, Velar Head of QA.
- The bot DMed Jinx how to end leave early and asked for a note.
- #test-week cleared (old brief, pin notices, chatter) and brief v2 posted + pinned; the 2 real findings so far re-posted as one message.
- 08:30 UTC: Jinx seated uhXylor as Support Trainee with `/seat set` (the hiring round was refused, finding 13). So the hiring round is NOT tested yet: it needs someone without a seat to apply (Jinx removes uhXylor's seat as a "mistake", uhXylor applies; both are on their lists).
- 08:38 UTC: plan `tw-geo-training` did geo's 5 buddy checks. Left for geo: link Roblox with the bot. Left for Velar: the sign-off.
- 08:4x UTC: bot posted "Fixed from your notes" in #test-week (findings 10, 12, 14, 16).
- Main server roles: nothing to delete. The dead ones went on 2026-12-05; every role left is in the layout or used by the bot (Ticket Blacklisted, Airport VIP, Partner, the admin role `*`).
- 08:50 UTC: plan `tw-uhxylor-reset` took uhXylor's seat back so the hiring round gets tested the real way.
- 08:54 UTC: Jinx opened the Support round (1 seat, 1 day). She called the new reply "perfect, everything is understandable".
- 09:04 UTC: plan `tw-uhxylor-apply`: the bot applied for uhXylor (at school). Jinx was told at 09:12 to review, close, shortlist, interview and hire it. Earl is away too; his vote is not needed.
- 09:15 UTC: Jinx closed the round, shortlisted the stand-in application and pressed Interview at 09:19 (old style: thread in main #support, the last one of its kind). At 09:35 she was told what changed and to press **Hire**.
- 09:41 UTC: Jinx asked Kian to answer the player-report ticket he opened by accident (she needs the player side of it).
- 09:46 UTC (commit 12cc17f): live pictures (findings 30) and the new welcome / hired / promoted messages (finding 31).
- Deploys today: 849646a, f443728, 56e81cd, 59edeea, 7af3356, 18c615e, 37cacef, ef12aeb, 320795e, b9423fd, 12cc17f (all on master).

## 7. After the week
- `hq.hiring.announce` back to true. Decide if `crew_work` stays on (it is a launch switch).
- Delete #test-week (after saving the notes) and the plans in `config/planner.yaml`.
- Every seat change of the week can be undone for 7 days with `/undo` (records keep them).
