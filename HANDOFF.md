# Airport Simulator Discord bot - HANDOFF

## RESUME HERE (2026-12-04, s28)
**STEP 7 CONTROL TOWER PUSHED (s28w, 2026-12-04, 0bb87d8, Kian's standing OK). Plan doc "Step 7 built". Guard hooks (hacked -> SEV-2, lockdown -> raid + end grows the card, anti-nuke -> nuke/staff_nuke with removed role ids, auto-timeouts -> SEV-4 count), bot.py COGS + tower, config `hq.tower` + launch switch `hq.tower_only: false`, Kian's Your day "Control Tower" line, tests/test_tower.py 19 ok (+ test_fixes FakeBot.get_cog), all 18 suites ok, pyflakes clean, all 33 cogs load offline (main right-click menus 3 of 5). DEPLOY SUCCESS 17:16 UTC, selftest 61/61, status card pinned in HQ #control-tower (read via REST: "All clear", Yesterday line, red hours). NOT tried live: no incident yet (no Report message click, no raid). NEXT = step 8 (front door + main layout: honeypot channel shown to Kian in the layout mock first, `ping_hiring` in ping_roles, retire #applications forum + staffapps, Alumni role, flip tower_only at launch). STILL WAITING ON KIAN: `/qa import` then `/qa import go:True` in HQ.**
**Before that (s28v): step 7 was half built; the notes below are what got finished in s28w.**
- Written (untracked, read them first): `asbot/tower.py` (rules: tower_incidents table, KINDS raid/nuke/staff_nuke/ban_spree = SEV-1, hacked = SEV-2, report/honeypot = SEV-3, SEV-4 noise counter; open_incident grows the open card about the same kind+person; can_handle (Support Junior+ SEV-3, Senior+ SEV-1/2, Heads/Ops/Kian all), can_override (Support Supervisor+/Head/Ops/Kian), may_act (claim first), claim lock + idle 30 min back to queue, escalate, can_undo, can_undo_sev1 (Kian/Ops only), resolve (counts as work), bans 5/h -> freeze 24 h + SEV-1 ban_spree, add_report/reporters, page_targets (SEV-1: Kian+Ops+Heads+on-duty; SEV-2: on-duty Senior+ else Head of Support else Ops; SEV-3 none, on-duty mentioned on the card), red_hours, yesterday() numbers, digest()) and `asbot/cogs/tower.py` (Tower cog: neutral-tone incident card + Claim/Undo/Ban/Kick unverified joins/Resolve/Escalate/? buttons `asbot:tower:*`, Ban/Resolve/Report modals, raise_() + post/refresh/page DMs, Undo per kind (raid = Guard.end_lockdown, nuke = roles back + timeout off, ban_spree = unfreeze, hacked/report = timeout off), "Report message" right-click menu (5/h per reporter; staff subject -> private DM to their manager or Kian; 3 different reporters on one message = delete + 24 h timeout + DM), honeypot listener on main layout key `honeypot` (softban + recovery DM; channel NOT in server.yaml: show it to Kian in the step-8 layout mock first), 1-min loop: idle claims + status card `tower_status` (Components V2 via cards.post_card, pinned, edits only on change: open by SEV, on duty, Yesterday line)).
- TODO to finish step 7, in order: (1) guard.py hooks: hacked() -> `Tower.raise_("hacked", g, member.id, reason, "Contained by the bot: N msgs deleted, 24 h timeout", {"timeout": True, "evidence": sample})`; start_lockdown() -> raise_("raid", g, None, reason, "Contained by the bot: joins + DMs paused"); contain() -> collect stripped role ids + timeout flag, kind `staff_nuke` if is_staff or active seat else `nuke`; punish() -> tw.note_noise(now); new launch switch `hq.tower_only: false` (true = skip the main #alerts log_staff for those). (2) bot.py COGS + "asbot.cogs.tower"; config `hq.tower:` {idle_min 30, bans_per_hour 5, freeze_hours 24, reports_needed 3, reports_per_hour 5, report_timeout_hours 24} + `tower_only: false`. (3) hq.py day_card: a "Control Tower" field from tw.digest for Kian. (4) tests/test_tower.py: claim lock, idle 30, may_act/override, can_undo, ban cap -> freeze + ban_spree, 3 reporters -> hide, staff subject -> lead DM, page targets per SEV, red_hours, views by state, guard hooks. (5) offline load of all cogs (main message context menus become 3 of max 5), all suites + pyflakes, plan doc "Step 7 built", commit, push (Kian's standing OK), check the deploy (curl the public GitHub deployments API for the commit -> statuses), tools/selftest.py, check the pinned status card in HQ #control-tower.
**Before that (s28u, 2026-12-04): STEP 6d hiring rounds LIVE (774f318, Kian's standing OK; Railway deploy success 16:5x UTC, selftest 61/61, /hiring registered in HQ + /application in main). STEP 6 DONE. What it is: plan doc "Step 6d built" (/hiring open in HQ -> temp #now-hiring in main with Apply / Is this for me? / My application, eligibility with exact dates, 2-page form, /application, blind Review next on one card per round in the team's -leads, Ranking -> Shortlist (2x seats) -> Interview thread in main #support -> Hire = Trainee seat + one-use HQ invite / Not this time = kind DM, Answer the rest, daily reminders, day 10 Kian, 90-day delete). Also: joining HQ with a seat now syncs roles + #start-here at once (helps /rejoin too); Kian's Your day DM has a Hiring line. tests/test_hiring.py 21 ok, all 17 suites ok, pyflakes clean, all cogs load offline (/application in main, /hiring in HQ). NOT tried live: no round opened (it would post in main #announcements). NEXT = step 7 Control Tower (incidents). TODO step 8: `ping_hiring` "Hiring alerts" role is in layout/server.yaml (created on the step-8 apply) -> add it to config ping_roles (pings menu); retire the old #applications forum + staffapps form. STILL WAITING ON KIAN: `/qa import` then `/qa import go:True` in HQ.**
**Before that (s28t, 2026-12-04): STEP 6c resign + rejoin pushed (Kian's standing OK). My Desk → Resign / Cancel resignation, Talk first? FYI to the manager, seat ends the day after the last day, Alumni saved, /rejoin within 90 days (Head approves, same seat, HQ invite). Plan doc "Step 6c built". tests/test_exits.py 10 ok, all 16 suites ok, pyflakes clean, selftest 61/61. NEXT = 6d hiring rounds (biggest piece of step 6; read plan doc section U + Part 9 first). TODO step 8: Alumni role in layout/server.yaml. STILL WAITING ON KIAN: `/qa import` then `/qa import go:True` in HQ.**
**Before that (s28s, 2026-12-04): STEP 6a+6b pushed (Kian's standing OK): training + buddies, promotion Ready cards, Staff of the Week, /seat warn. Plan doc "Step 6a + 6b built". asbot/training.py + asbot/growth.py + asbot/cogs/growth.py (+ hooks in hq.py set_seat/remove_seat, desk.py My Desk). tests/test_growth.py 19 ok, all 15 suites ok, pyflakes clean, selftest 61/61. Nobody is seated yet, so nothing fires live until people get seats. NEXT = 6c resign/rejoin, then 6d hiring. STILL WAITING ON KIAN: `/qa import` then `/qa import go:True` in HQ.**
**Before that (s28r, 2026-12-04): 5b deploy SUCCESS, pinned Test sessions card verified in #test-sessions.**
**Before that (s28r, 2026-12-04): STEP 5b QA test sessions built + pushed (Kian: "u can push when ur done, ok from me for everything"). What it is: plan doc "Step 5b built" (asbot/qasessions.py + asbot/cogs/qasessions.py, Plan a session card pinned in HQ #test-sessions, Join/Leave/Cancel, DMs 24 h + 15 min, roll-call thread, Log a bug tagged to the session, debrief to thread + #qa-leads, Miles only for roll call + bug/list). tests/test_qasessions.py 12 ok, all 14 suites ok, pyflakes clean, selftest 61/61. STEP 5 DONE. AFTER PUSH: check the pinned Test sessions card in #test-sessions. STILL WAITING ON KIAN: `/qa import` then `/qa import go:True` in HQ. NEXT = step 6 (hiring, training + buddies, promotions, Staff of the Week, resign/rejoin).**
**Before that (s28q, 2026-12-04): STEP 5a QA bug cards LIVE (Kian OK'd, pushed 8dd7e53, deploy SUCCESS 17:56 +02). Verified: online in 3 servers, no errors, selftest 61/61, /qa registered in HQ, pinned 'How QA bugs work' post with Log a bug in #qa-bugs. WAITING ON KIAN: run `/qa import` then `/qa import go:True` in HQ (only Kian/Dalz can).**
- Bot is in the old QA server "AS | Quality Assurance" (1559237080322678804) READ-ONLY (Kian added it; the profile "Add App" button only adds commands, the invite link with scope=bot worked). Audit: docs/revamp/qa_server_audit_2026-12-04.md, raw dump backups/qa_audit_2026-12-04/.
- What 5a is: plan doc "Step 5a built". asbot/qa.py + asbot/cogs/qa.py (+ devdesk.changed hook, tickets "Send to QA", core.known_guild gates in guard/stats/verify, config hq.qa). tests/test_qa.py 12 ok, all 13 suites ok, pyflakes clean.
- AFTER PUSH: check #qa-bugs in HQ has the pinned "How QA bugs work" post; Kian runs `/qa import` in HQ (preview, expect ~25) then `/qa import go:True`; check a few copied posts (pictures, reporter, old link); selftest.
- NEXT = 5b test sessions. Old QA server stays open until launch (testers keep using it; import again before launch picks up only new posts).
**Before that (s28p): STEP 4c Help Center LIVE (Kian OK'd, pushed a57da33, Railway deploy SUCCESS 17:26 +02). Verified: bot online, no errors in logs, selftest 61/61, #support card (read via REST) shows the new 3 steps + menu Game help / Liveries & creating / Purchase / Bug / Report / Something else. NOT clicked through by a person yet (browser pane not signed in to Discord): ask Kian to try it once, or check `railway logs` for errors from real members.**
- RAILWAY WARNING: "Config as Code (railway.toml) is deprecated ... keeps working until 2026-12-01" (already past, deploys still work). Run `railway config migrate` before it breaks a deploy.
- What it is: plan doc "Step 4c built". Switch `support.help_center: true`; new topic `livery`; 46 answers in config/help_center.yaml; asbot/helpcenter.py (matcher) + asbot/cogs/helpcenter_ui.py (screens) + tickets.py hooks; tests/test_helpcenter.py 13 ok, all 12 suites ok, pyflakes clean.
- STILL TO DO BY HAND: in #support check the card shows the new steps + "Liveries & creating"; pick Game help -> list -> an answer -> That fixed it; "My problem isn't listed" -> type "please add the 747" (idea card) and "my game is weird" (opens a ticket: close it again); run tools/selftest.py.
- NEXT after that = step 5 QA (sessions, bug cards, move QA-server open bugs; Kian must invite the bot to the QA server first). Later 4c bits (plan doc): staff Suggested replies, "Add this question" on close, HC stats in #stats, /help + plain DM into the same flow.
s28h (12-04): LIVE CHANGES (Kian OK'd in chat): Developer role = kiandevelops + dalzzzz only (main + hub), Bloxlink kicked.
- s28i (2026-12-04): FINAL PASS done, waiting on Kian's "go". Plan doc Part 9 WINS over all earlier sections: no staff prizes/status tiers (only what the bot gives), Staff of the Week auto-picked, posted in HQ #crew-notices only; new 10-step build order; Kian's hands-only list (go, Roblox key for 8888610095 incl. group write, register Roblox OAuth app, invite bot to QA server, approve launch msg). Pitch republished (version 1796392564-0676). Live game = universe 8888610095; AS2 = dev place only. Bot has NO Open Cloud key yet.
- s28j (2026-12-04): KIAN SAID GO. STEP 1 (safety, main) DONE LIVE: new role Director (Administrator, pos 29, hoisted) -> kiandevelops; Admin role Administrator OFF -> interim mod set (kick/ban/timeout/msgs/audit/nick/mute/move/threads), holders theearloflemsip/uhxylor/wandaviision; Trial Moderator ban OFF; verse_3d out of Admin + Co Owner, into new "Partner" (no perms); ARCHIVE (15 old ticket-#### + category) saved to backups/safety_2026-12-04/tickets (msgs + files) then deleted (Kian asked). LEFT: "*" role (Administrator: verse_3d, thatoneguy43, kiandevelops) sits ABOVE the bot -> only the owner dalzzzz can delete it or drag the bot role to the top. Owner/Trial Moderator/Unverified roles are still referenced in layout/server.yaml + config -> remove them in step 2 with the yaml rewrite. Kian rule: moving/renaming channels must keep messages (layout "was:" reuse, never re-create). NEXT = step 2 Staff HQ (build + test locally, Kian checks before deploy).
- s28k (2026-12-04): STEP 2 BUILT + TESTED, NOT DEPLOYED (local commit). New: layout/hq.yaml (12 roles, 8 categories, 20 channels for Staff HQ = the staff hub 1515668090619428917), asbot/crew.py (rules), asbot/cogs/hq.py (/seat, /org, /raise, /day, role mirror, access sync, left-HQ 24 h, launch switches off), config hq:, per-server layout files (sync.layout_file: unknown server = refused), HQ commands synced to HQ only. tests/test_hq.py 10 tests + all old suites green. Read-only preview vs live hub: creates everything, touches no old channel/role. BEFORE APPLY: hub needs Community ON (forums); hub "Airport Board" role has Administrator (5 people would see the hidden HQ) -> strip it like main; hub 2FA = owner (Kian) only. NEXT: Kian OK -> git push, enable Community, /layout apply in HQ, seat nobody yet (only Kian/Dalz build), then step 3 (My Desk, Roblox sign-in, crew ID...).
- s28o (2026-12-04, DONE in s28p): STEP 4c = Help Center. Studio facts DONE + saved: docs/revamp/help_center_facts.md (answers come ONLY from it). TODO, in order: (1) config/help_center.yaml ~40 answers {id, title, text, examples 5-10, must?, never?} + topic lists help / livery / purchase / bug / other (add support topic `livery` 'Liveries & creating' -> DESK_OF help_desk); (2) asbot/helpcenter.py: load, match (stemmed words + 2-word overlap vs examples, must groups, never words, show only above a threshold AND a clear lead; max 3), is_request ('can you add / please make' -> offer #ideas = layout key `feedback`), stats shown/fixed/broken in kv, auto-pause <40% fixed after 20 shows + card to Head of Support; (3) tickets.py: switch support.help_center; TopicSelect -> ephemeral 'Which one is it?' list -> answer card (That fixed it / Still not working -> IssueModal prefilled 'Tried: X'); Something else -> IssueModal -> confident 'Is it one of these?' (None of these = open ticket); with HC on the DM Support Agent does NOT auto-answer (helping=False); (4) tests/test_helpcenter.py incl. the bad old case: 'can you label which part of the livery template is which' must NOT get the template-location answer; (5) suite + pyflakes, docs, commit, ask Kian to push (Help Center goes live in #support). Live bot state: 4a+4b live (ffa64dd), hq.desks_live=false.
- s28n (2026-12-04): STEP 4a+4b LIVE (pushed ffa64dd; verified /dev in main+HQ, Dev Desk board card in #dev-desk, no errors; desks_live still false). Dev Desk (asbot/devboard.py + cogs/devdesk.py), Ask a dev, Known issues from the Dev Desk, password filter, HQ desks behind hq.desks_live=false (launch day switch). NEXT = 4c Help Center (curated topic lists + matcher with never-words + ~40 answers checked in Studio read-only), then push after Kian's OK.
- s28m (2026-12-04): STEP 3 LIVE (pushed a83a458 + 7b20416 board text fix; verified: hub cmds day desk id layout org raise seat, /staffcheck in main only, Agreement + Handbook pinned in #start-here, notices guide pinned, duty board card posted unpinned + self-editing). asbot/cogs/desk.py (My Desk, Sign on/off, Still on?, Take leave + approvals, /id crew card via asbot/idcard.py (Pillow), /desk, Handbook, Crew Agreement gate, ? help, pinned cards in start-here/crew-notices/duty-board) + global /staffcheck. crew.py: active days, Miles, streak, leave, shifts, coverage. Texts in config/bot.yaml hq_text. DeskButton ids = asbot:hqdesk:* (asbot:desk:* is duty.py). tests/test_desk.py 10 ok, full suite ok. Roblox OAuth NOT built (Kian registers the app first; bio-code link used for headshots). After deploy: check cards posted + /id /desk /staffcheck. NEXT = step 4.
- s28l (2026-12-04): STEP 2 LIVE. Hub: Community ON (verification low, filter all, rules=#start-here, updates=#management); hub Airport Board lost Administrator -> interim mod perms + explicit view/send overwrites on every old hub channel (verified: all 5 still see every old channel, nobody but Kian sees HQ); layout/hq.yaml applied FROM PC (12 roles, 8 cats, 20 channels; ids in seed/state/ids_1515668090619428917.json; paths.merge_seed_state now copies a new server ids file whole). Pushed (deploy). Backups: backups/hq_setup_2026-12-04/before.json. Kian to do: hub Server Settings > Safety Setup > Require 2FA for mod actions (owner only). Not seated anyone yet. Known: old cogs (auditlog/modlog/guard/verify...) also react to hub events (pre-existing, no key collisions) -> make main-only in step 7. Still open: "*" role in main (Dalz). NEXT = step 3.
verse_3d = honorary Partner (Dalz's business partner), Admin/"*" removal at the safety step. Pitch v2.6 (version 1796392047-5c82) +
plan doc "v2 part 8": Studio read (read-only, place 84868482154810 = AS2, universe 10769016711; bot config still points at
universe 8888610095 -> needs the AS2 universe + an Open Cloud key with DataStore/ordered/messaging/memorystore scopes).
Livery review station in a DEVELOPERS category (#livery-review), deciding exactly like CustomLiveries.decideAct (version lock,
queue remove, publish {k="d"}; game must JSON-decode string messages = 3-line Dev Desk item). #rp-servers -> #private-servers
live directory (owners only, one post per server, live status from MemoryStore AirServers_v1). Crew Agreement gate on day 1.
s28g (12-04): pitch v2.5 (version 1796391059-ee09) + plan doc "v2 part 7": reporting lines table (Trainee > Supervisor > Head >
Ops Manager > Director Kian; dev line = Kian + Dalz on the Dev Desk), bot-assigned managers, "Raise it" escalation (one level up,
48 h auto-escalate, 3 shortcuts: SEV-1, about your manager, game change -> Dev Desk), Monday reports roll up, one "Your day" DM for Kian.
STILL WAITING: Kian's final go + 3 answers (Developer role holders, Bloxlink, verse_3d).
s28f (12-04): pitch v2.4 (version 1796390950-d68b) + plan doc "v2 part 6": SUPPORT REVAMPED. One bug path = private via Support
(Help Center "Report a bug", dedupe vs known bugs); #ideas-and-bugs -> #ideas; Known issues list on the existing #support status card.
Help Center replaces keyword instant answers (faq.ranked fires on ONE keyword -> wrong answers): member picks topic -> picks issue ->
exact fix; free text only shows "Is it one of these?" when confident; examples + never-words matching, no AI; answers auto-pause <40%.
Tickets end to end (queue place/wait, staff rank shown, scam shield, resolution codes, game-pass check, report history, appeals).
Dev board fills itself (confirmed bugs, 3+ reports, exploits P1, Ask a dev, ideas past a vote line -> Accept/Decline).
s28e (12-04): pitch v2.3 (version 1796390631-d419) + plan doc "v2 part 5" = FINAL self-check vs a fresh read-only audit.
Requirement is now just "active 3 days a week" (staff said quotas are stupid / old system over complicated). Rank powers table,
rank-up kit (private DM + My Desk, one line in #crew-notices), HQ trimmed to 19 channels (7-9 visible each), full mapping of
every current channel + role. OPEN ASKS for Kian: Developer role (5 holders, only Kian + Dalz should), Bloxlink (has Admin,
posts in #bot-cmds), Co Owner verse_3d, ARFF Commissioner / Leg. Claude writes ALL content (handbook, guides, kits, forms).
s28d (12-04): pitch v2.2 (version 1796390372-f42d) + plan doc "v2 part 4": who-does-what table per team/rank;
FRESH START = all current staff reapply (Kian's call): build+test with only Kian/Dalz in HQ -> private Heads round -> launch day
(thank-you msg, old staff roles removed, Former staff role, big round opens the same minute) -> blind review, Founding crew stamp.
DEV DESK for Kian + Dalz (no dedicated devs): HQ DEVELOPMENT category, dev items DEV-123 (only confirmed bugs, Ask-a-dev, approved ideas,
/dev add notes), I'll take it, P1 instant DM else daily digest, Monday update planner, update day -> Shipped + DMs + changelog draft.
s28c (12-04): pitch updated (version 1796390223-5f50). Ranks are now ONE ladder in every team: Trainee > Junior > Senior >
Supervisor > Head (Kian rejected Test Pilot / Agent / Producer). "Community" team renamed Support. Tickets sorted into team desks in HQ
(help-desk, reports, appeals, bug topic = QA bug card, creator = media-leads, staff reports = private to their Head) + "Take next ticket";
"Ask a dev" form -> card in #dev-desk, dev answers on the card, relayed into the ticket (replaces the "Send to dev team" ping).
Plan doc section "v2 part 3".
s28b (12-04): PITCH V2 published (same artifact link, version 1796388360-1a5b), still PLAN ONLY. Plan doc has a "v2" + "v2 part 2" section:
chain of command (Founders > Director=Kian > Ops Manager > Heads QA/Community/Media > Supervisors > Senior > Staff > Trainee),
titles (Test Pilot / Community Agent / Media Producer), My Desk, crew ID card (PIL badge), Sign on/off + idle check, Miles + status,
quiet-week mode + missions, leave, hiring rounds (/hiring open -> temp #now-hiring, blind review in <team>-leads, interview thread),
flight training with a buddy, promotions, resign/rejoin, QA sessions + bug states S1-S4, Control Tower incidents, 20 loopholes, 19 what-ifs.
Kian rules: keep announcements / dev-logs / socials separate; staff systems must be SIMPLE (3 things to learn, help where it is used).
NEXT: wait for his "go" + answers to the Your-calls cards, then build in the order of work (safety fixes first). Build nothing before.

s28 (12-04): SERVER + STAFF REVAMP = PLAN ONLY, nothing changed on Discord. Full audit + 8 pitches:
docs/revamp/2026-12-04_SERVER_STAFF_REVAMP.md. Kian's mini page: artifact "AS Discord Revamp Pitch"
(https://claude.ai/artifact/AoGVqB4nmEDsvSn94qiFVx, source Claude Coding/Discord Server Revamp/pitch_2026-12-04.html).
Key numbers: 671 unverified (30%, 558 joined 90d+), 83 posters/30 d, 14/26 staff silent 30 d, 6 people with
Administrator (role "*" + Admin), bot not in the QA server. NEXT: Kian answers the 6 calls (HQ server, Community Team,
who keeps Admin, Roblox link optional, prune, invite bot to QA server), then build in the plan's order (quick
safety fixes first).
s27 (12-04): LIVERY TEMPLATES + TUTORIAL (09e5f6c, pushed = deployed). Source: Kian's download
`~/Downloads/Airport Simulator Livery Templates (all kits).zip` (10 kits: 737, A320neo, ATR72-600, 7 ground vehicles).
- Kits ship IN THE REPO: assets/liveries/<slug>/<Short>_template.png + _example.png (2048). Names + order: community.KITS.
  Staff /template_add uploads still work (volume data/templates, "Extra" kind, 10 MB cap; can't reuse a kit name).
- Verified READ-ONLY in Studio (AS2 place 84868482154810) against the game's own custom-livery data:
  CustomEditor.LAYOUTS (planes) + VehicleLiveryIds.LAYOUTS (vehicles): every template shape lies inside the game's
  paint areas (vehicles 100%, A320/ATR 99.9%). TRAP: the A320 CUSTOM layout has NO belly/roof strips (our Blender
  master texture does; that's only for the built-in liveries) -> the zip's A320 map is right. Only the A320 example
  was cleaned (2 stray bars outside any paint area, grey bg).
- In-game flow the tutorial follows (Air/UI/LiveryEditor, PilotSpawn/CustomEditor): paint -> upload on Roblox, Open
  Use on -> Creator Dashboard > Images > Image ID (not decal) -> Liveries / spawner / Garage -> New custom livery ->
  paste -> Send -> staff review (refund if declined).
- #liveries "Livery templates" post = TemplatesCard: banner + tools/make_livery_guide.py picture (3 panels) + picker
  (asbot:livery:pick, private template+example) + Download all zip (asbot:livery:all, with HOW TO txt) + 5 steps +
  tips + Show it off. /help -> Livery templates = same picker. FAQ answer fixed (pointed at a /template that never
  existed). Bot's own #liveries posts: no star, no "needs a picture" self-ping, never counted in Livery of the Month.
- 12-04 follow-up (c5686e5, live): post shows ONLY the banner (2 pictures looked ugly in the forum preview, Kian); the picture guide = "Picture guide" button (asbot:livery:guide, private).
- Old bot self-ping in the Livery of the Month post DELETED 12-04 (Kian OK; backups/lotm_selfping_*.json).
- Open: Members tag their own liveries "Template" (Qatar/Saudi posts): could make that tag mod-only.
s26d (11-16 18:00 UTC): STAFF AREA TIDY LIVE (ac136e0), seen in Discord, selftest 61/61.
- Rule (Kian): one card per job that updates in place; never a new message per report.
- #stats = 2 messages only: "Right now" (5 min, + Yesterday line + "Open a report" menu: today, last 7 days, support
  week, all private) and the Staff board. stats.py posts NOTHING daily/weekly any more (test guards it).
- #leads = 1 card, the Leads desk (duty.py desk_view): check-ins/promotions wait in kv duty:open, lead picks a name ->
  decides privately (ReviewButton/PromoButton call _desk_done) -> drops off. Report menu: last week + 30-day report.
  Monday close adds to the desk + ONE short note (old note deleted). No more cards per person.
- #mod-room DELETED (was empty; backup backups/channel_mod-room_*.json). Staff order: staff-chat, stats, inbox,
  applications, leads, creators-room; plain topics. Applied from the PC (layout.py apply --from-pc; preview clean
  before: topics + order only). seed/state/applied_* committed after. #bot-cmds (staff-made) not in the layout, left alone.
- tidy_channels.py now also removes RETIRED report posts: removed 21 daily + 3 weekly + 30-day + 1 old pin notice
  (backups/tidy_2026-11-16_175632.json). Re-check: "Nothing to tidy".
s26c (11-16 17:50 UTC): CARD REVAMP LIVE (7b0c529 + e3e068d), seen in Discord via Kian's Chrome.
- Kian's taste (memory feedback_discord-cards-clean.md): NO coloured side stripe on any card (cards.container ignores
  accent), NO progress bars (board = name + "3 / 10" + done), banners + headings + dividers only.
- rules-and-verify = 1 message: Welcome card + one card Rules -> Get started (Verify blue + Get help = /help privately,
  since unverified can't see #support) -> pings/platform menus.
- YAML trap fixed: a bare " #" in config/bot.yaml is a comment -> rule 5 lost "#support", app question lost "#chat...".
  Quote any yaml string with " #" in it (test guards both).
- Creators = every platform: Link my channels (YouTube/TikTok/Twitch + Kick/Instagram/X), Share a post (3/day, deduped
  by clean_url), Going live (Twitch/TikTok/YouTube/Kick, once per 4 h); YouTube still auto via RSS. Tables
  creator_links, creator_posts. Monthly top creators counts creator_posts.
- cards.pin_quietly (no "pinned a message" lines), forum_card lock, support card shows problems as a ⚠️ line.
- tools/tidy_channels.py (dry-run; --apply): removes ONLY the bot's own duplicate one-of-a-kind cards + pin notices in
  its card channels, backup to backups/tidy_*.json. Ran twice today: 3 pin notices + 1 old creators card removed.
  Channel check after the last deploy: "Nothing to tidy".
- Repo still PUBLIC (Kian didn't answer; don't re-ask unless he brings it up).
s26b (11-16 17:10 UTC): FIXED + LIVE. Cause: the Railway service's Source Repo was the OLD repo kian14775-spec/my-bot
(branch main), so pushes to airportsim-discord never deployed. Switched it (Kian's Chrome, Claude in Chrome) to
kian14775-spec/airportsim-discord, branch master, auto-deploy on; also set dashboard Custom Start Command `python bot.py`
(railway.json config-as-code ends 2026-12-01). s24 + s25 are LIVE (405725e), selftest 63/63 (Manage Events + role
height now pass). Push -> auto-deploy PROVEN (0095450 = card-race fix: on_ready + creators poll posted the
#creators-room card twice; cards.post_card now locks per card name; test added). Seen live: Staff board pinned in
#stats, Staff guide pinned in #staff-chat, creators card, #leads 30-day baseline report (20/26 staff show zero activity:
real data), #alerts clean. Not eyeballed: s24 banners on the public cards.
(Old s26b open items: the extra creators card is gone (s26c tidy); repo visibility still open.)
s25 = built EVERY system in the restructure plan (Kian, s24: "do whatever u wanna do so u can add everything" + "make sure
new staff know how to use or operate everything"). s24 hit the 5-h limit mid-build; its uncommitted start (points.py,
config, layout) was picked up. ALL BUILT + COMMITTED (640a031), NOT DEPLOYED. Live = s23b (c83c0053); s24 (banners v2 +
audit fixes, 90bed2b) is still undeployed too, so the next deploy ships s24 + s25 together.
- NEW (ARCHITECTURE.md "Staff Duty and friends"): asbot/points.py ledger; cogs duty.py (board pinned in #stats: My week /
  Go on duty / Go off duty / Take a break / How this works; Monday close -> DMs + #leads report + check-in and promotion
  cards with lead buttons; Thursday nudge; 30-day staff report; Staff guide card pinned in #staff-chat; team welcome DMs),
  bugs.py (QA card on Bug posts, Confirmed/Fixed tags, game update -> Done + "bug fixed" DMs), pulse.py ("Playing now"
  counter, one verify-reminder DM, question of the day 18:00 UTC, shot of the week, Wednesday poll reminder, boost card),
  events.py (Plan an event: Discord event + post + reminder + auto start/end + recap), creators.py (#creators-room card,
  YouTube RSS -> #socials). Hooks: tickets (solved/fast reply/on-duty pings), strikes (warn), news (support line
  "N staff on duty · usual reply ~X min", game_updated), hub (/staff: Staff Duty, Plan an event, Staff guide).
- Texts new staff read: config/bot.yaml `guide:`. Rules/targets: `duty:` (Mod 12, QA 10, PR 10; tune after 2 weeks).
  The first week after deploy is a warm-up (shown, not judged). The bot never demotes/promotes by itself.
- LAYOUT now matches live (PC `layout.py preview` is clean): dept roles external by live names (Public Relations Team,
  Quality Assurance, Star Program, Admin), ping roles plain (Announcements/Development/Social Media/Polls), staff's
  hand-made #general/#media member perms encoded as perms_extra. Apply only ADDS: voice #playing-now, #leads, #mod-room,
  #creators-room, Confirmed + Fixed tags, PR/QA access to #staff-chat + #stats.
- Tests: all 7 files pass (new tests/test_systems.py), pyflakes clean, tools/selftest.py checks the new rooms/perms.
State: LIVE 24/7 on RAILWAY (free plan, $1/mo credit; bot uses ~$0.5-0.85). Project "exquisite-reprieve", service "my-bot",
volume "my-bot-volume" at /data. Repo folder is `railway link`ed. NO copy runs on the PC.
RULE: nothing may cost money / eat the Railway credit, no paid AI. Deploys + live server deletes need Kian's OK.
Railway CLI is blocked on this PC (Smart App Control vs unsigned railway.exe) -> deploys = `git push` only.
Next:
1. Kian's two OPEN calls above. Then check in Discord: s24 banners on the public cards; `/layout preview` shows no
   changes (layout was applied from the PC in s26, 6223ec8).
2. Verify-reminder DMs started with this deploy: ~650 unverified members, max 4 per 10 min, once each ever
   (`pulse.verify_nudge_hours: 0` switches it off). Watch #alerts the first days.
3. After 2 weeks of real data: tune duty targets; maybe QA/PR Trial roles; QA hub bridge (invite the bot there), Open
   Cloud key (in-game perks), Frequent Flyer tiers, Discord native onboarding.
4. Old open items: 15 old Ticket Tool channels in ARCHIVE (ids in backups/cleanup_2026-10-31/), gaps in
   docs/2026-10-31_logs_security_ideas.md, `railway config migrate` before 2026-12-01, audit Medium items M3, M8-M14,
   M16-M18, M20, M22-M24, template_add disk check.

## Deploying (Railway)
- Code change: commit, then `git push` (master). Since 2026-11-16 the Railway service deploys from the GitHub (PUBLIC!)
  repo kian14775-spec/airportsim-discord (branch master): every push = a new deploy. Push from the terminal tab
  (git's GitHub login is saved via Git Credential Manager). The Railway CLI (`railway up`) is blocked on this PC by
  Windows Smart App Control (unsigned railway.exe), and the CLI login expired 11-05.
- GitHub deploys ignore .railwayignore (that file is for CLI uploads only); tools/tests/docs ship but never run.
- Logs/status: Railway dashboard in Kian's Chrome (the browser pane isn't signed in to Railway). From here: check the
  bot's own cards in Discord, `python tools/selftest.py`.
- First boot on an empty volume copies seed/ in. Later boots only ADD new seed ids; applied_* is copied only if missing.

## How layout changes work
Kian says what to change -> edit layout/server.yaml (keep `key`, add old names to `was`) -> `railway up` ->
in Discord `/layout preview` then `/layout apply` (runs ON Railway; its state on the volume is the truth).
Each apply writes DATA/backups/layout_<utc>.json first (newest 10). Perms for roles/members the yaml doesn't name are
left alone; encode hand-made perms with `external: true` roles + per-channel `perms_extra:` (ARCHITECTURE.md).
`python layout.py preview` / `export --perms` are read-only on the PC; a PC apply needs `--from-pc` + the state sync.

## Map
- asbot/layout/model.py (yaml -> specs), planner.py (pure diff), executor.py, discord_backend.py, sync.py (state, ids cache, preview/apply)
- asbot/core.py (guarded, disk_ok, lookups, logs), db.py, cards.py (banners), cogs/ (features; table in ARCHITECTURE.md)
- bot.py, layout.py (CLI), tools/ (selftest, make_banners, roles_style, automod_setup), tests/ (plain scripts), docs/

## Log
- 2026-10-25 s1: layout + bot features locked in chat; built layout engine, bot core, Oracle deploy; tests pass.
- 2026-10-25 s2: found old token in ~/my-bot/.env (same bot app); mapped layout onto existing roles (Traveler=verified, staff group); applied live, archived 15 old ticket channels; built all features; selftest 45/50.
- 2026-10-25 s3: moved hosting to Railway (Oracle card declined); volume + seed; old project vars removed; selftest 50/50.
- 2026-10-25 s3b: token reset via .env only (Notepad paste had glued GUILD_ID onto the token line; split it). selftest 50/50 on Railway.
- 2026-10-25 s4: small-caps layout (︱ prefix) + sections ᴡᴇʟᴄᴏᴍᴇ/ɴᴇᴡꜱ/ᴄᴏᴍᴍᴜɴɪᴛʏ/ʜᴀɴɢᴀʀ/ꜱᴜᴘᴘᴏʀᴛ/ʟᴏᴜɴɢᴇ/ꜱᴛᴀꜰꜰ applied from PC; seed state merged to Railway; selftest 50/50. ARCHIVE was renamed 'TRAILER INQUIRIES' by staff (still hidden) - left alone. Layout applies from PC are OK now: copy state/ids to seed/state + railway up (merge adds new ids).
- 2026-10-25 s5: 4 sections DIRECTORY/AIRPORT SIMULATOR/COMMUNITY/PLAYER HUB (+STAFF), plain '︱name' channels; empty bot-made sections removed (planner remove_category); deployed; selftest 50/50.
- 2026-10-25 s6: BOT REVAMP live: tickets (control card, dot titles, priority, 30-min nudge, 24h warn/48h auto-close, HTML transcripts to #transcripts + post removed, pinned inbox guide), support+status one message, logs split into threads, Bloxlink-aware verify + welcome DM, pings+platform menus, applications forum (votes/tags/lock), feedback (dup check, New tag, [+N] titles, weekly digest; Planned/Done staff-only), /rp create + stale archive, liveries Showcase image check + live contest board. Kicked Ticket Tool/Tickets v2/Appy/Reaction Roles; ARCHIVE renamed back. tools/cleanup_inbox.py moved old #1 to transcripts. selftest 52/52. Layout itself still undecided (Kian disliked all options; last proposal = disappearing-verify concept).
- 2026-10-25 s7: transcripts moved INTO the bot (asbot/transcripts.py): chat+files stored on close, private paged viewer via View transcript (Tickets log), Past tickets button, /ticket view|history|search; #transcripts channel removed (ticket 0001 imported from seed/import). selftest 51/51.
- 2026-10-25 s8: modern layout START(rules-and-verify, news) / HELP(support, ideas-and-bugs) / TALK(general, screenshots, lounge) / CREATE(liveries, airlines) / STAFF; Kian moved HELP to 2nd himself -> yaml matches. roles/updates/dev-logs archived (roles menu now under verify; /announce -> news). Party channels next to the hub are never counted as leftovers. selftest 41/41.
- 2026-10-25 s9: rules-and-verify top-level (layout 'top: true'), STAY TUNED (announcements, dev-logs = old updates channel w/ history, socials new), HELP, TALK, CREATE. Kian renamed NEWS->STAY TUNED himself; force_<guild>.json pins ch:devlogs on Railway. selftest 47/47.
- 2026-10-25 s10: CLEAN REVAMP: asbot/ui.py one card style (calm palette, footer icon); welcome = ONE message (rules, Verify, help+links, pings+platform menus); members see only /help /suggest /bug /rp; staff /staff panel (announce, status, issues, contest, member lookup, stats, health) + /ticket (view|history|search|reply|close|stats) + /template_add, hidden via moderate_members (Support Team/Board need Integrations override); logs = 3 threads; live staff summary card pinned in staff-chat; tickets Ask to close (member confirms, 24h auto) + Close now; Oracle deploy files removed; ARCHITECTURE.md + SETUP.md rewritten. Old banner/rules message in rules-and-verify is another app's: Kian may delete it. selftest 47/47.
- 2026-10-25 s11: support = ONE card (status line, issues, help text); STAFF #stats: live card pinned (moved from staff-chat) + daily report at midnight UTC (Discord joins/leaves/net/members/verified, Roblox visits/group/favourites gains from start-of-day snapshots + peak players + like %, support opened/handled/open/first reply/rating/apps); /staff -> Today's numbers. LAYOUT SAFETY: state/applied_<guild>.json remembers what was last set; manual renames/topics since then are KEPT (preview shows '! kept manual change'). I had reverted Kian's rp-servers rename + media topic once, restored from audit log. selftest 48/48.
- 2026-10-25 s12: relay_map links inbox<->DM copies: staff delete in inbox deletes DM copy; edits update the copy (edited); member delete/edit marks the inbox copy.
- 2026-10-25 s13: LEARNING FAQ (asbot/faq.py; right-click staff reply -> Apps -> Save as instant answer; staff answers first, hit counts; /staff -> Instant answers list/remove) + STRIKES (asbot/cogs/strikes.py; right-click member/message -> Warn; 1 warn DM, 2 = 1h, 3 = 24h, 4+ = 7d timeout + ban hint; 30-day expiry; /staff Warn + member lookup shows/removes strikes). selftest ok.
- 2026-10-26 s14: CARDS EVERYWHERE (Components V2, asbot/cards.py): banners from AS2 edit-mode shots (tools/make_banners.py, assets/banners; Kian: keep these 'original' banners, no accent line). Cards: rules-and-verify (Welcome/Rules/Get started), support, /help, /staff, stats live (pinned) + daily report, inbox guide, templates post, contest board, welcome DM, ticket-opened DM. 15 shots incl. test-play (LOT/Ryanair at PLQ) in assets/shots + Claude Coding/Discord Server Revamp/shots_to_pick.jpg; Kian picks later. Roles plan proposed (calm colours, Support Team up), NOT applied - 'later'. selftest 49/49.
- 2026-10-26 s15: stats cards = number-first lines in sections, pin notice removed; new banners: support=ILO check-in (int2), stats=SPC apron (play7), liveries=Jet2+loader (gc_loader), inbox=Norwegian+airstairs, contest=LOT tail (play4), help=coast; welcome/rules keep originals. cards re-upload changed banners (card_art hash). Railway uploads sometimes time out: retry; .railwayignore skips assets/shots, tools, tests. Studio test-play tips: hide PlayerGui on Client, _ShotFocus + RequestStreamAroundAsync on Server, client day cycle -> hold ClockTime on Client; play server can drop -> stop play. selftest 49/49.
- 2026-10-26 s16: banners Help=KLM (liv_klm), Contest=Southwest (liv_southwest), Inbox=Ryanair+bag carts (liv_ryanair_carts); liveries staged in a test play by setting Runtime.Aircraft.Px Livery attribute (client repaints after ~5-10 s); frame planes on the RIGHT (colour panel covers left 45%); avoid white-heavy liveries (Turkish) and sun glare. Kian: Welcome, Rules, Stats banners = keep.
- 2026-10-26 s17: stats live + daily = aligned code-block tables (table() helper, 41 chars wide), no emojis.
- 2026-10-26 s18: MOD LOGS cog (asbot/cogs/modlog.py, replaces Circle: msg delete/edit/purge, roles/nick, kicks, channel/role changes -> #logs threads Messages/Members/Moderation). KICKED Dyno, Mimu, Circle, Sapphire (Bloxlink kept). Dupes deleted (old roles/updates/applications channels, | Updates | role). Card polish: dividers, no emoji thread names (forum_card renames bot-owned posts). Support banner = Southwest zoomed (make_banners box param) on see-through dark grey (colour may be (r,g,b,opacity)); Support card = ui.SLATE grey edge, amber/red only when the game has problems, 1-2-3 steps, no topic list/emoji dot. selftest 48/48.
- 2026-10-26 s18b: STATS card revamp (grey ui.SLATE edge, amber/red only when tickets wait; title + "updated" line; divider between Tickets / Game / Community; totals as a table; short() = 12.3M). Daily report same style. Stats banner = ORIGINAL play7 runway shot (Kian: keep it, only fix text); make_banners panel now sizes to the subtitle too, so text never spills onto the photo.
- 2026-10-26 s18c: ROLES TIDY-UP applied (Kian OK'd plan): deleted ARFF Commissioner, Leg, LOA, | Scheduled Flight |, Unverified. Order top->bottom: Founder, Owner, Co Owner, Admin, Airport Board, Developer, Server Moderator, Trial Moderator, Support Team, PR Team, QA, Star Program, Server Booster, Airport VIP, Livery of the Month, Traveler, PC/Mobile/Console/VR, 4 ping roles, Ticket Blacklisted. Staff colours warm->cool (#D9534F ... #8FBF7F); ping/platform roles no colour. Layout tool never reorders roles (done via API, script in session scratchpad). selftest 47/47.
- 2026-10-26 s19: SUPPORT AGENT + easy instant answers + staff card V2 + Roblox account on tickets + headset icon (support only) + small-caps channels; offline sims pass; committed, deploy pending Kian's OK. Kian: no paid AI / no Railway credit use.
- 2026-10-26 s19b: deployed (2 uploads; 2nd retried after timeouts), 16 channels renamed to ︱small-caps, seed state synced, selftest 47/47, app emoji support_agent + /answer registered.
- 2026-10-26 s19c: small-caps channel names reverted to plain (Kian: can't search them); applied, seed synced, deployed, selftest 47/47. Never use small-caps/fancy unicode in channel names again.
- 2026-10-26 s20: ? staff commands (asbot/cogs/staffcmds.py, staff-only channels; ?help) + ticket list browser (asbot/ticketlist.py: Open/Closed/Mine/Search, Browse tickets button on inbox guide, /ticket list, /staff Tickets); ?delete = close without transcript (tdeleted kv). Committed; deploy waiting on Kian's OK.

- 2026-10-29: NEW asbot/cogs/securitylog.py (raid alert, ban/timeout with moderator, invites, bot/webhook added, powerful role given, server/channel/emoji changes, voice) -> new #logs threads "Security" + "Server". Ban/unban/timeout logs moved out of verify.py. Compiled OK, NOT yet deployed (railway up).
- 2026-10-31 s21: LOGS category (7 channels, created live) + modlog/auditlog/guard rewrite, AutoMod setup tool, server audit + ideas doc (docs/2026-10-31_logs_security_ideas.md). Committed; deploy + AutoMod apply + #logs delete wait on Kian's OK.
- 2026-10-31 s21b: deployed (2nd try; 1st upload failed), AutoMod tuned (5/6), mass-ping guard, /help fixed (Traveler slash cmds denied in general/media), old #logs deleted after backup, selftest 54/54. ARCHIVE tickets wait on Kian.
- 2026-11-01 s22: logs 7 -> 3 channels (Kian: minimal, modern), cut list muted, one-line joins/leaves, typo edits skipped, member timeline, live status card, tools/logs_merge.py, tests/test_logs.py. Deployed with Kian's OK, 3 channels renamed, all 3 seen posting, 4 old deleted after backup, selftest 50/50.
- 2026-11-05 s23: log cards show real names (asbot/names.py), join/leave cards with avatar + 'stayed X'; deployed, selftest 50/50; no real join/leave card seen yet.
- 2026-11-05 s23b: role order + gradients live; incident radar built (3+ members, same word or bug/purchase topic, 1 h), deployed.
- 2026-11-16 s24: audit (2 reports) + fixes (C1, H1-H6, layout C1/H1-H3, tidy), banners v2 from the AS2 aircraft hero shots (title behind the jet), server banner + splash, restructure plan (proposal). 56/56 offline tests. Committed 90bed2b, NOT deployed (needs Kian's OK).
- 2026-11-16 s25: built every restructure-plan system (Staff Duty, departments, bug loop, pulse, events, creators, on-duty routing, staff guide); layout yaml matched to live (role names, hand-made perms); 7 test files pass. Committed 640a031, NOT deployed (needs Kian's OK).
- 2026-11-16 s26b: FIXED: Railway source repo was the old my-bot repo -> switched to airportsim-discord/master in Kian's Chrome + dashboard start cmd; s24+s25 LIVE, selftest 63/63; push->deploy proven with the card-race fix (0095450). Repo found PUBLIC (no secrets in history).
- 2026-11-16 s26c: card revamp LIVE: no side stripes, no bars (Kian), rules + get started joined, YAML ' #' comment bug fixed (rule 5 + app question), creators on every platform (link/share/live), pin notices gone, tools/tidy_channels.py (ran: 3 pin notices + 1 old creators card removed, backups/tidy_*). Seen in Discord.
- 2026-11-16 s26d: staff area tidy LIVE: #stats = 2 updating cards (report menu, no daily posts), #leads = Leads desk card, #mod-room deleted (empty, backup), staff order + topics applied from PC, 26 old report posts removed (backup). selftest 61/61.
- 2026-11-16 s26e: FIX 'How this works' not responding: discord.py 2.7 Select refuses custom_id=None (GuidePick private copy) -> crashed every guide page; fixed + test builds every page_view; checked live. Guide wording: board says done (no bar).
- 2026-12-04 s27: livery templates LIVE path: 10 official kits in assets/liveries (checked vs the game's custom-livery layouts in Studio, read-only), Livery templates post = 5-step tutorial + picker + zip, /help picker, FAQ fix, bot posts excluded from stars/contest. 09e5f6c.
- 2026-12-04 s28b: pitch v2 (hierarchy, hiring, training, crew ID, QA, what-ifs) published; plan doc v2. Nothing applied.
- 2026-12-04 s28: read-only audit of both servers + revamp plan (docs/revamp/2026-12-04_SERVER_STAFF_REVAMP.md) + pitch artifact. Nothing applied.
- 2026-12-04 s28p: step 4c Help Center built + tested (46 answers, topic lists, Is it one of these?, ideas card, action buttons, auto-pause, livery topic). Committed, not pushed.
- 2026-12-04 s28p: Help Center pushed with Kian's OK (a57da33), deploy ok, selftest 61/61, live #support card verified via REST.
- 2026-12-04 s28q: bot added read-only to the old QA server, audited (25 open bugs); step 5a QA bug cards built + tested (12 tests). Committed, not pushed.
- 2026-12-04 s28q: step 5a pushed with Kian's OK (8dd7e53), deploy ok, selftest 61/61, guide post + /qa verified live.
- 2026-12-04 s28r: step 5b test sessions built, 12 tests, pushed with Kian's standing OK. Step 5 done; next = step 6.
- 2026-12-04 s28s: 5b deploy verified (pinned card). Step 6a+6b (training, buddies, Ready cards, Staff of the Week, /seat warn) built, 19 tests, pushed.
- 2026-12-04 s28t: 6a+6b deploy verified (/seat warn live). Step 6c resign/rejoin built, 10 tests, pushed. Next = 6d hiring.
- 2026-12-04 s28u: step 6d hiring rounds built, 21 tests, pushed (774f318). Step 6 done; next = step 7 Control Tower.
- 2026-12-04 s28v: step 7 Control Tower half built (tower.py + cogs/tower.py, uncommitted); paused by Kian. TODO list in RESUME.
- 2026-12-04 s28w: step 7 Control Tower finished: guard hooks, config, day line, 19 tests, pushed (0bb87d8). Next = step 8.
