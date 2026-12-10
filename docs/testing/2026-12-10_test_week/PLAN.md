# Staff HQ test week (2026-12-10 to 2026-12-15)

Testers: The Earl of Lemsip, Jinx, Velar, geo, uhXylor. Kian = Director + developer. Dalz is out.
Rule: no help. Testers find everything from the server itself.
What gets posted: `part1_messages.txt` (8 posts). Part 2 draft is at the bottom of this file.

## 1. What I found before anyone tests (live read, 2026-12-10)

| # | Finding | Why it matters |
|---|---|---|
| 1 | **Slash commands are off for every non-admin in Staff HQ.** The HQ's base permission "Use Application Commands" is off and no channel turns it on. | `/desk /id /org /seat /raise /day /undo /records /lift /team-settings /hiring` do not exist for staff. Buttons still work. Kian is admin, so he never saw it. |
| 2 | The bot works on **seats**, not roles. Hand-given roles only open channels. | uhXylor holds a real QA Trainee seat; his Head + Management roles were hand-given and did nothing in the bot. |
| 3 | Hand-given roles show channels the seat should not. | geo (QA Trainee) sees #tickets, #control-tower, #staff-actions, #leadership. The "do I only see my team" test is useless until roles match seats. |
| 4 | Earl was seated Head of Support at 06:40 UTC and has not signed the Crew Agreement. | Until he does, Support has no working Head. |
| 5 | Dalz holds the one Operations Manager seat (not signed). | Raises and approvals that go up the chain park on him for 48 h. No tester can be Ops. |
| 6 | Kian gave himself a seat (Junior Support). `/seat remove` on yourself is refused, even for the Director. | Only way out is My Desk > Resign. Small, but a trap. |
| 7 | `hq.crew_work` is off. | Missions, the Content desk (Submit content), quiet check-in DMs and the Monday reports answer "starts on launch day". 4 systems can't be tested. |
| 8 | A hiring round is public: #now-hiring in the main server, a Hiring alerts ping and a line in #announcements. | The only way to test hiring end to end is a real round. |
| 9 | Game ban appeals need the Roblox Open Cloud key (not set). | Accept on an appeal can't unban in the game yet. Testers will hit it. |

## 2. The cast

One person in every position a decision needs. 5 people can't fill 3 teams at once, so seats change once.

### Part 1: Thu 10 to Sat 12 Dec (Support + QA, the new-hire path)
| Tester | Seat | Reports to | Main jobs |
|---|---|---|---|
| Earl | Head of Support | Kian | hiring round, Team Settings, records, remove + undo, appeals |
| Jinx | Support Supervisor | Earl | blind review, trains + promotes his Trainee, leave 15-30 days, warnings, incidents |
| uhXylor | none (Kian removes his QA Trainee seat) > applicant > Support Trainee | Jinx | player tickets, the real hiring path, the full new-hire walk |
| Velar | Head of QA | Kian | Team Settings, trains geo, bug confirm, test sessions |
| geo | QA Trainee | Velar (no QA Supervisor: empty seat skips up) | bugs, sessions, training, the 48 h unanswered raise |

### Part 2: Sun 13 to Tue 15 Dec (Ops, Content, exits, the Monday machinery)
| Tester | Seat | Set by |
|---|---|---|
| Earl | Operations Manager | Kian |
| Jinx | Head of Support | Kian |
| uhXylor | Junior Support > Senior Support | Jinx (as Head) |
| Velar | Head of QA (stays) | - |
| geo | Junior QA > Junior Content | Earl (as Ops: a cross-team move) |

## 3. Who tests what (every system has a doer and a decider)

| System | Doer | Decider / other side | Refusal test |
|---|---|---|---|
| Hire through a round (public form, blind review, shortlist, interview, hire) | uhXylor applies | Earl runs, Jinx votes | Jinx tries to hire, Velar tries to open a Support round |
| Mentor walk: hire | uhXylor (Trainee), Earl (Head) | - | - |
| Mentor walk: promotion | Velar + Jinx (Trainee > leader), geo + uhXylor (Trainee > Junior) | - | - |
| Mentor walk: team move | geo (QA > Content, part 2) | Earl (Ops) | Velar tries the same move |
| Crew Agreement gate | Earl, uhXylor | - | channels before signing |
| Handbook + search, channel guides, ? buttons | all | - | - |
| My Desk, ID card, /org, Ops Center, View menu | all | - | Roster / Staff file as a Trainee |
| Week goals (days, 15 chats, team work) + anti-cheat | all | - | spam, deleted messages, idle sign-on |
| Leave up to 14 days, I'm back | all (Jinx is on leave now) | auto | past date, 200 days, overlap |
| Leave 15-30 days | uhXylor, geo, Velar | Jinx / Velar / next level up | - |
| Leave over 30 days | Earl | Kian | - |
| Raise it: normal, urgent, about my manager, game change | all | manager / one above / Kian | - |
| Raise it: 48 h auto move-up | geo | Velar must not answer | - |
| Raise it: Emergency | Jinx (drill) | Kian + Heads paged | - |
| Training (buddy, checks, quiz, sign-off) | uhXylor, geo | Jinx, Velar | trainee checks his own task |
| Trainee > Junior | uhXylor, geo | Jinx (Supervisor), Velar (Head) | Jinx tries Senior |
| Note / Warning + undo | uhXylor gets both | Earl (Note), Jinx (Warning) | Earl warns Velar |
| Seat remove (mistake) + undo | uhXylor | Earl | Jinx tries |
| Fired > 180-day wait > /lift > undo (part 2) | uhXylor | Jinx (Head) | uhXylor tries /rejoin and to apply |
| Resign, cancel, real resign, /rejoin | geo | his Head | - |
| Team Settings + Lock | Earl, Velar | Kian locks one | Jinx (view only) |
| Records, /undo, /lift | Earl, Velar | - | Trainees |
| Tickets (Help Center, take, reply, // note, Ask a dev, Send to QA, close, rating, no-reply auto-close) | Jinx, Earl answer | uhXylor, Velar, geo are the players; Kian answers the dev card | geo takes a ticket |
| Player reports | geo files | Jinx / Earl | - |
| Appeals | uhXylor files | Earl (Senior+ only) | Jinx, uhXylor as Trainee |
| Control Tower: report card, claim, idle 30 min, step in, resolve, undo | geo + Velar + Jinx report uhXylor's message | Jinx claims, Earl steps in | uhXylor (Trainee), Velar (QA Head can) |
| Report about a staff member (goes private) | all (everyone list #12) | their manager | - |
| QA bug life (log, 2 testers, confirm + severity, devs, fixed, re-test) | geo, Velar | Kian = developer on the Dev Desk | geo confirms, tests his own |
| Bug from a player ticket | Support sends | Velar, geo | - |
| Test sessions (plan, join, reminders, roll call, wrap-up, cancel) | Velar hosts, geo joins | - | geo plans |
| Dev Desk (items, P1 DM, statuses) | Kian | - | Earl tries /dev |
| Content desk (submit, approve to #socials, decline) part 2 | geo | Earl (Ops) | - |
| Missions (part 2) | all | manager approves | - |
| Monday: Staff of the Week, crew > team > leadership reports, new week goals | automatic 14-15 Dec | all read | - |
| Your day DM | all | - | - |
| Staff HQ door (join with no seat) | not tested: `lock_door` is off until launch | | |
| /launch | not tested: that is the real launch | | |

## 4. What only Kian can do

Before the start (4 commands, type them in the HQ):
```
/seat remove member:@Dalz        (why: Mistake)
/seat remove member:@uhXylor     (why: Mistake - NOT Fired, or he can't apply for 180 days)
/seat set member:@Velar team:QA rank:Head
/seat set member:@Jinx team:Support rank:Supervisor
```
During the week (you are the developer and the top of the chain):
- Answer the Ask a dev card and move the bug's Dev Desk item to Ready or Shipped (so QA can re-test it).
- Decide Earl's 35-day leave. Answer raises that reach you. Lock one Team Setting.
- Honeypot (#dont-post-here) with your alt, not a tester: it softbans whoever posts.
- Sunday 13 Dec, part 2: `/seat set @Earl rank:Operations Manager`, then `/seat set @Jinx team:Support rank:Head`.

## 5. What a week can't show
- Junior > Senior needs 4-8 green weeks. Quiet DMs fire on day 5, 8 and 14. Supervisor / Head "Ready" cards need a record.
- SEV-1 and SEV-2 incidents (raid, hacked account, mass bans) can't be faked safely. Only the report card (SEV-3) is tested.

## 6. Part 2 post (draft, Sunday 13 Dec)
- Earl (Ops): move geo to Content; approve and decline his submissions (approve = PUBLIC in #socials, only a real clip); answer raises from 2 teams; open every supervisors channel; undo an incident action only Ops can.
- Jinx (Head of Support): promote uhXylor to Senior; remove him as Fired; see what blocks him; lift it; undo the removal; Team Settings.
- uhXylor (Senior): appeals; step up on incident cards; buddy duties; try /rejoin and applying while fired.
- geo (Content): the Content mentor walk; submit 2 things; missions; resign for real with 0 days, then /rejoin.
- Velar (Head of QA, now with no Trainee): who does geo's open work go to; Monday crew report; the verified bug.
- Everyone, Monday + Tuesday: Staff of the Week, the Monday reports, did the new weekly goals start, was My Desk right for last week.

## 7. Done on 2026-12-10 (08:00-08:15 UTC)
- Staff HQ @everyone got Use Application Commands (slash commands now work for staff). `tools/selftest.py` checks it.
- `hq.crew_work: true`, `hq.hiring.announce: false` (commit 510c0c9, deployed). After the week: put `announce` back to true.
- The restart reset every seated person's roles to their seat (hand-given extras gone).
- Temp channel #test-week (id 1580496155060604950, CREW category, not in layout/hq.yaml): the 8 brief posts, pinned. Member overwrites for the 5 testers. Delete it after the week.
- Pointer ping in #crew-chat.
- First tester finding (Jinx, 08:04 UTC, #crew-chat): on leave and can't find how to end it ("I'm back" is on My Desk, he didn't find it).
- Already failing before this work: `tests/test_ops.py` test_ops_numbers (depends on the time of day).
