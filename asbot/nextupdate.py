"""The next update: what goes in, and is every department ready? (the rules; cogs/nextupdate.py draws the card).

The list fills itself: everything the developers marked as fixed (Ready on the dev board). Each department says one
thing: "our part is ready" (**Sign**) or "not yet", with one line why.
    Quality Assurance   everything is tested          asked when nothing waits for a test any more
    Player Support      the answers are ready         asked after Quality Assurance signed
    Media               the patch notes are ready     asked after Quality Assurance signed
It never stops an update. When the update is out, the card starts again, and every "not yet" becomes a task.
The names go through the normal sign list (asbot/signoff.py, kind "update"), so they are on the Head's desk.
"""
from __future__ import annotations

from dataclasses import dataclass

from . import crew, db, devboard as dv, retest, signoff

TEAMS = ("qa", "support", "media")
ASK = {"qa": "Is everything tested?", "support": "Are the answers ready?", "media": "Are the patch notes ready?"}
LOOK = {"qa": "Every fix on the list got a test and a name.",
        "support": "Does the Help Center say what is true after this update?",
        "media": "Is there a text for players, and a picture or a clip?"}
ASK_AGAIN = 24 * 3600           # "not yet" is asked again a day later
HAND = 3600                     # **Sign my part** pressed before the bot asked: the question stays open this long


@dataclass(frozen=True)
class Line:
    """One department on the card."""
    team: str
    state: str                  # signed / notyet / waits / closed (nobody works there yet)
    text: str                   # "6 of 9 are tested"
    by: int | None = None       # who signed, or who said not yet
    why: str = ""               # the line with a "not yet"


def number() -> int:
    """Which update we are working on (it counts up every time one goes out)."""
    return int(db.kv_get("update_n", 1) or 1)


def ref(team: str, n: int | None = None) -> str:
    return f"update:{n or number()}:{team}"


def items() -> list:
    """Everything that is ready, the most important first."""
    return [r for r in dv.open_items() if r["status"] == "ready"]


def titles(rows: list) -> list[str]:
    """What the whole staff may read. A hole somebody could abuse is never named."""
    out = [r["title"] for r in rows if r["kind"] != "exploit"]
    n = len(rows) - len(out)
    return out + ([f"{n} safety fix" + ("es" if n > 1 else "")] if n else [])


def has_people(team: str, seats: dict | None = None) -> bool:
    seats = crew.all_seats() if seats is None else seats
    return any(s.team == team and s.status == "active" for s in seats.values())


def line(team: str, rows: list | None = None, seats: dict | None = None) -> Line:
    """What the card says about one department right now."""
    rows = items() if rows is None else rows
    if not has_people(team, seats):
        return Line(team, "closed", "Not open yet")
    r = signoff.last("update", ref(team))
    now_ids = {x["id"] for x in rows}
    if r is not None and r["state"] == "signed":
        new = now_ids - set(signoff.data(r).get("items") or [])
        if not new:
            return Line(team, "signed", "Ready", r["signer"])
        return Line(team, "waits", f"{len(new)} new since the last signature")
    if r is not None and r["state"] == "back":
        return Line(team, "notyet", "Not yet", r["signer"], r["reason"] or "")
    if team == "qa" and rows:
        left = sum(1 for x in rows if retest.wanted(x) and not retest.tested(x["id"]))
        return Line(team, "waits", f"{len(rows) - left} of {len(rows)} are tested" if left else ASK[team])
    if team != "qa" and rows and has_people("qa", seats) and line("qa", rows, seats).state != "signed":
        return Line(team, "waits", "After the tests")
    return Line(team, "waits", ASK[team]) if rows else Line(team, "idle", "Nothing to do yet")


def ask(team: str, rows: list | None = None) -> int:
    """Put the question on the desk of the Head of that department (no Head there: a Senior, then Kian and Dalz).
    Asking twice = still one question."""
    rows = items() if rows is None else rows
    seats, now = crew.all_seats(), db.now()
    heads = [u for u in crew.heads_of(team, seats) if signoff.here(u, now)]
    seniors = [s for s in seats.values() if s.team == team and s.status == "active" and s.rank in ("senior", "supervisor")]
    body = "\n".join(f"- {t}" for t in titles(rows)[:10]) + (f"\n- and {len(rows) - 10} more" if len(rows) > 10 else "")
    return signoff.add("update", ref(team), 0, f"The next update, {crew.NAMES[team]}", f"{body}\n\n{LOOK[team]}", team=team,
                       extra={"what": ASK[team], "items": [r["id"] for r in rows]},
                       first="head" if heads else "senior" if seniors else "boss")


def keep_up(now: float | None = None) -> list[str]:
    """Ask who should be asked now, and take back a question that is too early again. Returns the departments that were
    asked just now."""
    now = now or db.now()
    rows, seats = items(), crew.all_seats()
    asked = []
    for team in TEAMS:
        have = signoff.open_for("update", ref(team))
        if not rows or not has_people(team, seats):
            if have is not None:
                signoff.drop("update", ref(team))
            continue
        if team == "qa":
            ready = all(retest.tested(x["id"]) for x in rows if retest.wanted(x))
        else:
            ready = not has_people("qa", seats) or line("qa", rows, seats).state == "signed"
        if not ready:
            mine = float(signoff.data(have).get("hand") or 0) if have is not None else 0
            if have is not None and now - mine > HAND:         # somebody who opened it by hand may finish it
                signoff.drop("update", ref(team))
            continue
        now_is = line(team, rows, seats)
        if now_is.state == "signed":
            continue
        if now_is.state == "notyet" and now - (signoff.last("update", ref(team))["done_at"] or 0) < ASK_AGAIN:
            continue
        ask(team, rows)                   # the list on an open question stays up to date too
        if have is None:
            asked.append(team)
    return asked


def who_may(uid: int, seats: dict | None = None) -> list[str]:
    """The departments this person can speak for: Seniors and Heads their own, Kian and Dalz all of them."""
    seats = crew.all_seats() if seats is None else seats
    if uid in signoff.bosses():
        return [t for t in TEAMS if has_people(t, seats)]
    s = seats.get(uid)
    if s is None or s.status != "active":
        return []
    if s.rank == "ops":
        return [t for t in TEAMS if has_people(t, seats)]
    if s.rank == "head":
        return [s.team]
    no_head = not any(signoff.here(h, db.now()) for h in crew.heads_of(s.team, seats))
    return [s.team] if s.rank in ("senior", "supervisor") and no_head else []


def close(shipped: list) -> dict[str, str]:
    """The update is out: every "not yet" becomes a task for that department, and the next list starts empty."""
    n, left = number(), {}
    for team in TEAMS:
        r = signoff.last("update", ref(team))
        if r is not None and r["state"] == "back" and r["reason"]:
            left[team] = r["reason"]
            db.kv_set(f"update_left:{team}", ((db.kv_get(f"update_left:{team}") or []) + [[n, r["reason"][:300]]])[-8:])
        signoff.drop("update", ref(team))
    db.kv_set("update_last", {"at": db.now(), "things": len(shipped)})
    db.kv_set("update_n", n + 1)
    return left
