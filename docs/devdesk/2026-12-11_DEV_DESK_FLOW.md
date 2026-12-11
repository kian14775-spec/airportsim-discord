# Dev Desk flow and the clean-up of 2026-12-11

Kian, 2026-12-11: every bug report in one place (the Dev Desk), all in New, with real titles and the evidence.
When a bug is marked fixed it goes to QA "like a proposal goes through the ranks", on a board that shows
whoever hosts a test session exactly what to test. Bugs first, ideas after.

This file is the full write-up. Kian's one-page version (with the item lists and the fix plan) is private:
`_local/2026-12-11_DEV_DESK_CLEANUP.md`, copied to `Claude Coding/Discord Server Revamp/`.
The checked list of bugs is private too (`_local/rebuild/`), because this repository is public.

## 1. The road of a bug

```
Player ticket ── Send to devs ──┐
Tester's QA bug ── confirmed ───┼──> DEV item, New (dev board post + Dev Desk card)
A developer adds it ────────────┘            │
                                             │  a developer fixes it
                                             ▼
                          Mark fixed: "DEV-12 fixed. Test: ..."   (or the Ready button)
                                             │
                                             ▼
        Ready for update ──> a fix check waits on the QA test board (#test-board)
                                             │  a tester presses Test a fix, or a session takes it
                                             ▼
                 It works ──> the dev card shows who tested it, the QA bugs go Verified
                 Still broken ──> the item is back with the developers, with the tester's words
                                             │
                                             ▼
        The game updates ──> Ready items ship; players who reported them hear "fixed in today's update"
```

One item per bug. A second report of the same bug joins the item (Merge), a report with two bugs is cut in two
(Split). Staff type nothing extra and nothing leaves Staff HQ.

Players report bugs in a ticket only. #ideas is for ideas (section 8): a bug report posted there is sent to a
ticket by the bot.

## 2. What the developers have (Dev Desk)

- **Dev Desk card** (#dev-desk): bugs to fix by area, what waits for a QA test, ideas apart.
  Buttons: Next bug, Work list, Mark fixed, Add item, My items.
- **Next bug**: the most urgent bug nobody is on, with the report, the code check and the test steps.
- **Work list**: every open item as one text file. Bugs first, grouped by area, most urgent on top.
  Ideas, questions and notes are at the end ("after the bugs").
- **Mark fixed**: paste lines like `DEV-12 fixed. Test: spawn a 737, open the cargo door, press Close.`
  Each item goes to Ready for update with its test steps, and onto the QA test board. Nothing else to do.
- **Item card** (dev board post): type, area, device, priority, status, owner, the report, How to test the fix,
  the QA line, links, how often it was asked. Tools: Edit, Merge, Split, Copy brief.
- Tags on the dev board: type, status, area (Aircraft, Ground crew, Passengers, Airport, Performance, UI),
  P1, Mobile, Tested.
- The report has two halves. Testers see the top half (what happens, steps, what should happen).
  Everything from "Code check" on is for developers only (`devboard.tester_text`).

## 3. What QA has

- **Test board** (#test-board, until the layout step ran: #test-sessions): To test, In a session, Passed,
  Still broken. One card, redrawn by itself.
- **Test a fix**: pick a waiting fix, read the test steps, say It works or Still broken (with what still goes
  wrong, the device, optional pictures).
- **Test sessions** start with the waiting fixes already on their checklist.
- **QA bug card**: Fixed for me / Still broken open the same form, so there is one way to test a fix.
- A fix nobody tested before the update stays on the board as "live in the game" for 14 days.

## 4. Send to devs writes better titles

`asbot/devdraft.py` + `asbot/gamewords.py`: the title is composed from what the member said (the thing, what
goes wrong, where), not cut from their first words. The same word list gives every item its area and device.
Staff can still correct the report with Edit.

## 5. The clean-up job (`devdesk_rebuild`)

Every report was read (QA bugs, open tickets, the dev board, #ideas, the old QA server) and checked against the
game's code in Studio, read-only. The result is one list. Each entry has a mode:

| mode | meaning | what the bot does |
|---|---|---|
| open | still a bug, or can't be told from the code; or an idea | one DEV item in New: real title, the report, the code check, test steps. Its QA bugs go to With devs, same-bug reports are merged, tickets are linked, pictures and clips are sent again under the item |
| verify | an old report that already looks fixed in the code | no dev board post. A Shipped item with a fix check on the test board; its QA bugs go to Fixed. It works = done. Still broken = it lands on the dev board as New |
| close | not a bug (works as built) | the QA card closes with the reason |
| add | more reports of something that is on the board already (older, closed tickets; a ticket that came later) | the item gets their tickets, their people, their pictures and one line in its report ("Also reported: ..."). Title, state and owner stay. Runs last, after the entry it adds to (`adds_to: <key>`); follows the item if it was merged since |

Rules the job keeps:

- Nobody is pinged, DMed or told anything. No P1 alerts.
- Everything open ends in New. Whoever took an item keeps it.
- A person's decision made after the list was written wins (a closed item stays closed, a settled QA bug stays).
- No doubles: an entry continues the dev item it names, or the one its QA bug is already on; a second item
  for the same bug is merged in.
- Safe to run twice. Progress is kept per entry in kv `rebuild1:<key>`. An entry that fails gets one more try
  after a minute, and the second plan finishes what a restart cut off.
- An item without a dev board post counts as not done.
- Miles for testers whose "I can reproduce it" was right are booked 15 minutes back, so the bot doesn't sign
  them on duty for old work.
- A closed ticket has no post any more. Its pictures come from the bot's own store (`asbot/transcripts.py`),
  its chat from the read-only export (`bug_export`).

### The sealed list

- Clear text: `_local/rebuild/*.yaml` (git-ignored). Field list: top of `tools/rebuild_pack.py`.
- Shipped file: `asbot/jobs/data/devdesk_rebuild.bin`, encrypted with a key made from the bot's own token
  (scrypt + Fernet). Only the running bot and the pack tool on Kian's PC can read it.
- `python tools/rebuild_pack.py --check` checks the list (unique keys, areas, lengths, every QA bug has exactly
  one place). `--show KEY` prints one report. `--dry` runs the whole list against a throw-away bot with no
  Discord and prints what the boards would hold. No flag = check, then seal.
- To add entries later: add them to a YAML file under new keys, seal again, add a plan with a new id that
  runs `devdesk_rebuild`. Entries that are done are skipped.
- Never name a YAML field `on`, `off`, `yes` or `no`: YAML reads those words as true or false.

### The plans (config/planner.yaml)

1. `bug-export-1`: read-only export of tickets, dev items and QA bugs into a private thread in #dev-desk
   (closed tickets live only in the bot's database).
2. `devdesk-rebuild-1`: `layout_step` (#test-board and the dev board's new tags, only if nothing else waits in
   the layout), then `devdesk_rebuild`.
3. `devdesk-rebuild-2`: `devdesk_rebuild` again (second pass).
4. `devdesk-rebuild-3`: `devdesk_rebuild` with the longer list (the closed tickets), then `bug_export_cleanup`
   (the export's private thread is deleted: it is read).
5. `devdesk-rebuild-4`: `devdesk_rebuild` with one more `add` entry (a ticket that got new words and a new
   picture after the export; `files_after` copies only what came later).
6. `ideas-cleanup-1`: `ideas_cleanup` (the old bug reports leave #ideas, see section 8).
7. `ideas-cleanup-2`: `ideas_cleanup` again (the QA posts of those reports lose their dead link).

Plans in the past run one after the other at the first start after a deploy. Each result lands in
#staff-actions ("Plan **id** ran by itself").

## 6. What ran, and what is left

Ran live on 2026-12-11, 15:55 to 16:01 UTC (plans 1 to 3), checked afterwards by reading Discord:

- 64 items on the dev board, all New (57 new posts, 7 rewritten, DEV-11 merged into DEV-10), 40 files copied.
- 18 old reports that look fixed wait on the new #test-board (DEV-12 to DEV-29, no dev board post).
- 7 QA cards closed as not a bug; 58 QA cards sorted (40 With devs, 18 Fixed), 9 merged as the same bug.
- The second pass found nothing left to do. Nobody was pinged.

Second pass over the closed tickets (plan 4, 11 entries: `_local/rebuild/06_closed_tickets.yaml`):

- 6 new entries: 4 bugs that are still in the code, 1 that looks fixed (test board), 1 idea.
- 5 `add` entries: older tickets about bugs that are on the board already.

Plan 4 ran at 17:01 UTC: 5 more items on the dev board in New (DEV-88 to DEV-92), 1 more old report on the test
board (DEV-87), 5 items got their older tickets ("Also reported: ..."), 11 files copied, the export thread
deleted. Plan 5 ran at 17:05 UTC: 1 item got a ticket's newer words and its second screenshot.

After all of it, checked by reading Discord: **69 items on the dev board, all New (54 bugs, 15 ideas), 19 fixes
to check on #test-board**, 101 entries on the list, none failed. Nobody was pinged.

Plans 6 and 7 ran at 17:16 and 17:25 UTC (section 8): 18 old bug reports left #ideas, the forum's tag Bug is
gone, 16 QA posts no longer link to a removed post.

Later tidy-up: the sealed file, the rebuild plans and the two finished jobs (`devdesk_rebuild`,
`ideas_cleanup`) can go; everything ran and is checked.

## 7. Files

| file | what |
|---|---|
| `asbot/devboard.py` | items, areas, devices, queue, merge, split, brief, work list, tester text, fix report parser |
| `asbot/cogs/devdesk.py` | Dev Desk card, item card, tools, Mark fixed, tickets to devs |
| `asbot/devdraft.py`, `asbot/gamewords.py` | titles and reports written from the member's words |
| `asbot/retest.py`, `asbot/cogs/retest.py` | fix checks, the test board, Test a fix, verdicts |
| `asbot/qa.py`, `asbot/cogs/qa.py` | QA bugs; `sort_out` and `join` for the clean-up |
| `asbot/qasessions.py`, `asbot/cogs/qasessions.py` | sessions take the waiting fixes |
| `asbot/jobs/` | `bug_export`, `layout_step`, `devdesk_rebuild` (+ `data/devdesk_rebuild.bin`), `ideas_cleanup` |
| `asbot/ideasgate.py`, `asbot/cogs/ideasgate.py` | #ideas is for ideas only: the rules, and the cards and buttons |
| `tools/rebuild_pack.py` | check, dry run and seal the list |
| `tests/test_jobs.py`, `test_retest.py`, `test_devdesk.py`, `test_devdraft.py`, `test_qa.py`, `test_planner.py`, `test_ideasgate.py` | offline tests |

## 8. #ideas is for ideas only

Kian, 2026-12-11: #ideas used to take bug reports too (tag Bug). Bugs now go in a ticket, and whoever claims the
ticket presses **Send to devs**. So the forum keeps ideas only, and the bot guards that with word rules (no AI,
no cost).

**A new post** is read once, title and text (`asbot/ideasgate.py`, `judge`):

| the bot reads | what happens |
|---|---|
| an idea | nothing |
| a bug report | a card on the post: **Report it in a ticket** (the ticket form opens with the member's own words; when the ticket is open the post's pictures go into the ticket and the post is removed) or **It's an idea** (the post stays, #staff-actions gets a card with **Remove the post** / **Keep it: it's an idea**) |
| a bug report, no answer in 24 hours | the post is removed; the author gets their words in a DM; #staff-actions gets the words and the pictures |
| can't tell | the card asks the author "idea or bug?". No answer in 24 hours: the question leaves, the post stays |

- Staff can overrule the bot both ways: **It's an idea** on the card keeps a post; right-click a message in a
  post > Apps > **Not an idea: bug report** marks one the bot let through.
- `/suggest` is read before it posts (a bug report is not posted: ticket form or "It's an idea: post it").
  `/bug` opens the bug ticket form.
- Nothing a member wrote or showed is lost. A file the bot can't copy (over 8 MB) = the post stays and staff
  are told to save it.
- Nobody is pinged. The only DM is the one that gives an author their words back.
- Settings: `config/bot.yaml` `ideas_gate:` (`enabled`, `remove_after_hours`, `ask_hours`).

**How the rules decide.** Two scores per post:

- *bug* points: the post says bug, glitch, broken or "fix"; a trouble is named (crash, black screen, stuck,
  does not work, missing, can't, falls through, lag, "still here"); it tells what happened ("I noticed", "when
  I", "sometimes"); a game thing or a device is named with the trouble. The title counts more than the text.
- *idea* points: the post asks for something (add, please make, can you, we need, it would be, option to, why
  can't we, more ..., new ...), most of all when it opens with the request.
- Trouble named after a request, or as its reason ("add X because Y is annoying"), counts for little: that is an
  idea with a reason.
- **Bug report** needs proof (the post says bug or fix, or the title names the trouble) and a clear lead over
  the idea score. A close call is **asked**, never removed.

Checked against all 78 posts that were in #ideas on 11 Dec: every bug report was found, no idea was flagged
or asked. `tests/test_ideasgate.py` holds made-up posts of each kind (the real ones are members' words).

**The old posts** (one-off job `ideas_cleanup`; Kian said yes to the exact list, it ran on 2026-12-11 at 17:16
UTC): the 18 old bug reports in #ideas (16 tagged Bug, 2 posted as Suggestion) are removed. Each one's bug is on
the dev board or the test board, or its QA card was closed as not a bug. Before a post goes, the job copies any
file Staff HQ does not hold yet (a copy = the same name and the same picture size in pixels; all 15 pictures
were there already, so nothing had to be copied). After it: the link comes off the QA bug and the dev item, and
the QA post's own first message says "that post is removed" where it linked to it (second run, 17:25 UTC, 16
posts). The forum's tag **Bug** is removed. #ideas now holds 60 posts, all ideas. A private copy of all 18 posts
(every message, file names) is in `_local/2026-12-11_ideas_bug_posts.json`.

The old Bug -> fix loop in #ideas (`asbot/cogs/bugs.py`) sleeps: it only acted on posts tagged Bug. It can be
deleted in a later tidy-up, with the tags Confirmed and Fixed that only it used.
