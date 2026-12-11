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
#ideas post / a developer ──────┘            │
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

Later tidy-up: the sealed file and the rebuild plans can go once plan 4 has run and is checked.

## 7. Files

| file | what |
|---|---|
| `asbot/devboard.py` | items, areas, devices, queue, merge, split, brief, work list, tester text, fix report parser |
| `asbot/cogs/devdesk.py` | Dev Desk card, item card, tools, Mark fixed, tickets to devs |
| `asbot/devdraft.py`, `asbot/gamewords.py` | titles and reports written from the member's words |
| `asbot/retest.py`, `asbot/cogs/retest.py` | fix checks, the test board, Test a fix, verdicts |
| `asbot/qa.py`, `asbot/cogs/qa.py` | QA bugs; `sort_out` and `join` for the clean-up |
| `asbot/qasessions.py`, `asbot/cogs/qasessions.py` | sessions take the waiting fixes |
| `asbot/jobs/` | `bug_export`, `layout_step`, `devdesk_rebuild` (+ `data/devdesk_rebuild.bin`) |
| `tools/rebuild_pack.py` | check, dry run and seal the list |
| `tests/test_jobs.py`, `test_retest.py`, `test_devdesk.py`, `test_devdraft.py`, `test_qa.py`, `test_planner.py` | offline tests |
