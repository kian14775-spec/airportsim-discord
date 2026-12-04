# Help Center: verified game facts (read-only Studio, 2026-12-04)

Source: Studio "airportsim 2" (place 84868482154810) = the build Dalz publishes onto the LIVE Airport Simulator
(universe 8888610095, place 96895507707354). Confirmed live: Roblox API says the live game updated 2026-12-04 10:49 UTC,
590 playing, description = "Pilot the 737, A320 or ATR 72 between La Palma, Iloilo and Palanga ... load bags and push
back planes on the ramp, work in the terminal, or travel as a passenger. You can also paint your own airline livery."
Every Help Center answer must come from this file (or a new Studio read). Never invent features.

## Jobs (Air/Config C.Roles, status "active" = playable)
- Passenger (catch flights, collect stamps from every airport), Check-In Agent (check passengers in, weigh bags,
  print boarding passes; at the scale: PUT ON SCALE = G / pad Y), Ground Crew (load bags, marshal planes in, chock,
  refuel, push back), Pilot (737, A320, ATR 72). ATC row is "active" at level 3 but only live with Ops.Atc: the store
  description does not list it, so answers never promise ATC.
- COMING SOON (not playable): Security Officer, Gate Agent, Flight Attendant, Airport Manager.
- Each job has a player cap per airport that grows with players (full = pick another airport or job).
- Menu (UI/Menu): FLIGHT tab = job cards -> briefing (pay, staff, AIRPORT SELECT, START SHIFT / RESPAWN HERE);
  MAP tab; SERVERS tab; SHOP tab; Liveries (LiveryManager); SETTINGS tab. Profile panel: INVITE FRIENDS, PASSPORT.
  If the menu can't load, an emergency job picker appears.
- Guide (Client/Guide): pick a task on the JOBS panel -> one gold arrow over the goal (and at the screen edge when
  off screen) + a gold highlight on the thing to use (the tyre for chocks, the door, the jetway console ...).
  Settings > INTERFACE > Directions OFF = no arrow / highlight.
- Tasks nobody does are done by AI workers after a while, so nothing gets stuck.

## Money, XP, levels (Config C.LevelRoad, C.PilotPay, Jobs)
- Tasks pay cash + XP (more while a job is NEEDED at that airport).
- Pilots: only a PLANNED flight pays, when it completes (parked at the destination stand, passengers off):
  $600 + 250 XP, + $5 / 2 XP per passenger (max 48). Smooth landing bonus: <=200 fpm $200, <=400 $100, <=600 $50.
  Cancelled / ended legs and free flights pay nothing.
- Every level-up pays once: $100 x level (L10 = $1,000). Ranks: Rookie (1), Junior (5), Officer (10), Senior (20),
  Captain (30, gold). Free liveries at levels 5 Norwegian, 10 KLM, 15 Qantas, 20 Turkish, 30 Japan Airlines
  (already owned = that livery's price in cash instead).

## Unlocks + shop (Config C.Unlocks, C.ShopCatalog, MonetizationIdsAS1)
- La Palma (SPC) is locked: visiting is free; to WORK / SPAWN a plane / PLAN a flight there: $7,500 in-game cash
  (Shop > AIRPORTS) or the La Palma pass (Robux, pass id 2098639680). Iloilo + Palanga are open.
- Liveries: Factory free; local airlines $2,500; world airlines $5,000 (in-game cash). Livery packs (Robux):
  Canary, Asia, Baltic, ATR, All. Name-tag colours $1,500 each; suitcase colours $2,000.
- Cash packs (Robux): CashS/M/L/XL/XXL, bigger = more cash per Robux (SAVE tag). Starter Pack = once only.
- VIP + Double Cash passes exist in config but are NOT minted on the live game (no buy button): never mention them.
- Shop opens from the menu SHOP tab or the HUD.

## Old game (AS1) players (Config C.Legacy, C.Classic)
- Old cash is NOT converted. Automatic one-time gifts on join: each old pass gives cash (Pilot $20,000, Ground Crew
  $10,000, ATC $10,000, Check-In $5,000, VIP $10,000 + VIP forever, Color Picker = suitcase colours); owning ANY old
  pass also gives free VIP + the Supporter name-tag colour + $10,000 + Supporter badge. Veteran cash by old playtime
  ($2,500 at join, +$2,500 at 1 h, +$5,000 at 10 h). Old cash dev products are honoured on the live place.
- CLASSIC button on the menu = Airport Simulator Classic subplace; says "not open yet" until Dalz publishes it.

## Private servers (Config C.PrivateServers, UI/Menu/Servers)
- SERVERS tab: BROWSE (filters ALL / FRIENDS / PRIVATE, a share-CODE box, JOIN), MY SERVERS (status LIVE / OFFLINE /
  EXPIRED, expiry, share code, JOIN, MANAGE: rename, access, new code, renew), CREATE (name, players 5 / 20 / 40,
  access PUBLIC / GROUP / FRIENDS / CODE, 7 or 30 days, BUY).
- Prices (Robux): 5 players 15 / 40, 20 players 35 / 99, 40 players 75 / 199 (7 / 30 days).
- Owners have their own server admin panel (ranks, bans, locks).

## Custom liveries (UI/LiveryEditor/Sheet, AirModules/CustomLiveries, UI/LiveryReview)
- Types: 737-800, A320neo, ATR 72-600. Price $5,000 in-game cash per submission. Max 10 waiting per player.
- Steps (the game's own words): 1 open the TEMPLATE and paint on it (square PNG 1024 or 2048); 2 upload it to Roblox
  (Creator Dashboard > Images) and turn on OPEN USE; 3 copy its IMAGE id (not the decal id); 4 paste it in the editor.
  A decal id gets "That is a DECAL id. Use the IMAGE id: Creator Dashboard > Images > your picture."
- "We check every livery. You get a message when done." Anyone can use it once approved.
- Deny reasons: Does not fit the plane template / Too blurry or hard to see / Made by someone else / Breaks the rules /
  Other. Refund of what you paid, except "Breaks the rules".
- The #liveries Discord channel has the Livery templates post + the picture guide of which part is which.

## Controls (Pure/FlightKeys, Client/Flight/Input, Client/Ramp/TugControls, Pure/PilotSettings)
- Flying, keyboard: D tap = start both engines (hold D = engines off, only stopped on the ground); W / S thrust;
  arrow keys = the stick; A = mouse control on / off (M too; Shift+A centres); G gear; R / F and Y / H, U / J are
  up / down pairs (flaps etc.); 1 outside, 2 cockpit, 3 wing, 4 gear, 5 tower, 6 orbit; N map; hold Alt = free pointer.
  Bottom-left hints show the 6 keys that matter right now; the full key list is in Settings > FLYING.
- Flying modes: Settings > FLYING: EASY / NORMAL / REALISTIC (Easy for first flights; wind calm by default).
- Gamepad = MSFS-style: left stick pitch / roll, A / B thrust more / less, LT / RT rudder (nose wheel on the ground),
  X brakes, D-pad up / down flaps, D-right gear, Y tap autopilot / hold pilot menu, hold RB = systems layer,
  hold LB = camera layer, R3 next view.
- Touch: on-screen controls; trim + rudder are automatic on touch.
- Pushback tug: hold W / RT / PUSH to push, S / LT / TOW to pull back, Q / B / LEAVE to step off (the tug stays
  hitched: Resume pushback).
- Settings > GRAPHICS: Graphics AUTO / PERFORMANCE, Detail HIGH / MEDIUM / LOW (lag). INTERFACE: Interface size,
  Hints, Directions, Reduce motion. AUDIO: Music, Sfx.
- In the sea: "Too deep! Back to shore" brings you back.
