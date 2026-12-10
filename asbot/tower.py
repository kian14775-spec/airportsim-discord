"""Control Tower (Staff HQ, step 7): the rules for incidents. cogs/tower.py does Discord.

One incident = one live card in HQ #control-tower that grows instead of new messages: SEV-1..4, a timeline
(Detected -> Contained by the bot -> Claimed -> Resolved), the evidence, and buttons Claim / Undo / Ban / Escalate /
Resolve / ?.
SEV-1  raid, anti-nuke (a staff account or bot deleting / banning in bulk), a staff member banning too fast:
       pages Kian, the Ops Manager, every Head and the on-duty handlers by DM.
SEV-2  a hacked account or scammer: pages on-duty Senior Support+ (nobody on: the Head of Support, then Ops).
SEV-3  member reports (right-click a message -> Apps -> Report message) and honeypot catches: a card, the on-duty
       Support crew is mentioned once.
SEV-4  noise (auto-timeouts): no card, counted on the status card.
Who: Support Junior+ handles SEV-3, Senior+ SEV-1/2; Heads, the Ops Manager and Kian handle anything. Only the
claimer acts on a claimed card (Supervisor+ may step in). Claimed and idle 30 min = back in the queue.
Bans through the bot only: 5 an hour per person, the 6th freezes them for 24 h and opens a SEV-1.
"""
from __future__ import annotations

import json
import statistics

from . import crew, db

SCHEMA = """
CREATE TABLE IF NOT EXISTS tower_incidents (id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, sev INTEGER NOT NULL,
    guild_id INTEGER, subject_id INTEGER, status TEXT NOT NULL DEFAULT 'open', opened REAL NOT NULL,
    claimed_by INTEGER, claimed_at REAL, touched REAL, first_claim REAL, resolved_by INTEGER, resolved_at REAL,
    note TEXT, undone INTEGER NOT NULL DEFAULT 0, ch_id INTEGER, msg_id INTEGER, summary TEXT NOT NULL DEFAULT '',
    data TEXT NOT NULL DEFAULT '{}', log TEXT NOT NULL DEFAULT '[]');
"""
_ready = False
MIN = 60
KINDS = {   # kind -> (SEV, name, what Undo does or None)
    "raid": (1, "Raid", "End lockdown"),
    "nuke": (1, "Anti-nuke", "Give roles back"),
    "staff_nuke": (1, "Staff account hacked?", "Give roles back"),
    "ban_spree": (1, "Too many bans", "Unfreeze"),
    "hacked": (2, "Hacked account or scammer", "Remove timeout"),
    "report": (3, "Member report", "Remove timeout"),
    "honeypot": (3, "Honeypot catch", None),        # a softban: they can rejoin, nothing to undo
}
BANNABLE = {"nuke", "hacked", "report", "honeypot"}
NOISE_KEY = "tower_noise:"          # + YYYY-MM-DD -> auto-timeouts that day (SEV-4)


def tables() -> None:
    global _ready
    if not _ready:
        db.conn().executescript(SCHEMA)
        _ready = True


def settings() -> dict:
    from .core import cfg
    t = (cfg().get("hq") or {}).get("tower") or {}
    return {"idle_min": 30, "bans_per_hour": 5, "freeze_hours": 24, "reports_needed": 3, "reports_per_hour": 5,
            "report_timeout_hours": 24, **t}


def day(ts: float) -> str:
    import datetime as dt
    return dt.datetime.fromtimestamp(ts, dt.timezone.utc).strftime("%Y-%m-%d")


# ---------- incidents ----------
def get(iid: int):
    tables()
    return db.one("SELECT * FROM tower_incidents WHERE id=?", iid)


def data(inc) -> dict:
    return json.loads(inc["data"] or "{}")


def timeline(inc) -> list[tuple[float, str]]:
    return [tuple(x) for x in json.loads(inc["log"] or "[]")]


def add_log(iid: int, text: str, now: float | None = None) -> None:
    inc = get(iid)
    if inc is None:
        return
    lines = timeline(inc) + [(now or db.now(), text[:200])]
    db.run("UPDATE tower_incidents SET log=? WHERE id=?", json.dumps(lines[-40:]), iid)


def set_data(iid: int, **kw) -> None:
    inc = get(iid)
    d = {**data(inc), **kw}
    db.run("UPDATE tower_incidents SET data=? WHERE id=?", json.dumps(d), iid)


def live(kind: str, subject_id: int | None):
    """The open (not resolved) incident of this kind about this person (or, for a raid, any open raid)."""
    tables()
    if subject_id is None:
        return db.one("SELECT * FROM tower_incidents WHERE kind=? AND status!='resolved' ORDER BY id DESC LIMIT 1", kind)
    return db.one("SELECT * FROM tower_incidents WHERE kind=? AND subject_id=? AND status!='resolved' "
                  "ORDER BY id DESC LIMIT 1", kind, subject_id)


def open_incident(kind: str, guild_id: int | None, subject_id: int | None, summary: str, extra: dict | None,
                  first_log: str, now: float) -> tuple[int, bool]:
    """(id, is it new). The same thing again while it's open grows the same card."""
    tables()
    old = live(kind, subject_id)
    if old:
        add_log(old["id"], first_log, now)
        if extra:
            set_data(old["id"], **extra)
        return old["id"], False
    sev = KINDS[kind][0]
    iid = db.run("INSERT INTO tower_incidents(kind, sev, guild_id, subject_id, opened, summary, data, log) "
                 "VALUES(?,?,?,?,?,?,?,?)", kind, sev, guild_id, subject_id, now, summary[:500],
                 json.dumps(extra or {}), json.dumps([(now, "Detected"), (now, first_log)] if first_log else
                                                     [(now, "Detected")]))
    return iid, True


def open_list() -> list:
    tables()
    return db.q("SELECT * FROM tower_incidents WHERE status!='resolved' ORDER BY sev, id")


# ---------- who can press what ----------
def can_handle(uid: int, sev: int, seats: dict, is_boss: bool) -> bool:
    if is_boss:
        return True
    s = seats.get(uid)
    if not s or s.status != "active":
        return False
    if s.rank in ("head", "ops"):
        return True
    if s.team != "support":
        return False
    return s.level >= crew.LEVEL["junior" if sev >= 3 else "senior"]


def can_override(uid: int, seats: dict, is_boss: bool) -> bool:
    """Act on a card someone else claimed: Support Supervisor+, any Head, Ops, Kian."""
    if is_boss:
        return True
    s = seats.get(uid)
    return bool(s and s.status == "active" and (s.rank in ("head", "ops") or
                                                (s.team == "support" and s.rank == "supervisor")))


def may_act(uid: int, inc, seats: dict, is_boss: bool) -> str | None:
    """Undo / Ban / Escalate / Resolve on a card: None = allowed, else why not."""
    if inc is None or inc["status"] == "resolved":
        return "This one is already resolved."
    if not can_handle(uid, inc["sev"], seats, is_boss):
        return "SEV-1 and SEV-2 are for Senior Support and up." if inc["sev"] <= 2 else "Support Juniors and up handle these."
    if inc["status"] != "claimed":
        return "Claim it first, so two people don't do the same thing."
    if inc["claimed_by"] != uid and not can_override(uid, seats, is_boss):
        return f"<@{inc['claimed_by']}> has it. A Supervisor or Head can step in."
    return None


def can_undo(inc, lockdown_on: bool) -> bool:
    """Is there something the bot did that Undo can take back?"""
    if inc is None or not KINDS[inc["kind"]][2] or inc["undone"] or inc["status"] == "resolved":
        return False
    d, k = data(inc), inc["kind"]
    if k == "raid":
        return lockdown_on
    if k in ("nuke", "staff_nuke"):
        return bool(d.get("roles") or d.get("timeout"))
    return k == "ban_spree" or bool(d.get("timeout"))


def can_undo_sev1(uid: int, seats: dict, is_boss: bool) -> bool:
    """Giving roles back after an anti-nuke, unfreezing: only Kian, a Founder or the Ops Manager."""
    s = seats.get(uid)
    return is_boss or bool(s and s.status == "active" and s.rank == "ops")


# ---------- state changes (only one press wins) ----------
def claim(iid: int, uid: int, now: float) -> str | None:
    inc = get(iid)
    if inc is None or inc["status"] == "resolved":
        return "This one is already resolved."
    if inc["status"] == "claimed":
        return "You have it already." if inc["claimed_by"] == uid else f"<@{inc['claimed_by']}> has it."
    if not db.changes("UPDATE tower_incidents SET status='claimed', claimed_by=?, claimed_at=?, touched=?, "
                      "first_claim=COALESCE(first_claim, ?) WHERE id=? AND status='open'", uid, now, now, now, iid):
        return "Someone claimed it a moment ago."
    add_log(iid, f"Claimed by <@{uid}>", now)
    return None


def unclaim(iid: int, uid: int, now: float) -> str | None:
    if not db.changes("UPDATE tower_incidents SET status='open', claimed_by=NULL WHERE id=? AND status='claimed' "
                      "AND claimed_by=?", iid, uid):
        return "You don't have this one."
    add_log(iid, f"Put back in the queue by <@{uid}>", now)
    return None


def touch(iid: int, now: float) -> None:
    db.run("UPDATE tower_incidents SET touched=? WHERE id=?", now, iid)


def idle(now: float) -> list[int]:
    """Claimed but nothing pressed for 30 min: back in the queue."""
    tables()
    cut = now - settings()["idle_min"] * MIN
    out = []
    for r in db.q("SELECT id, claimed_by FROM tower_incidents WHERE status='claimed' AND COALESCE(touched, claimed_at)<?",
                  cut):
        if db.changes("UPDATE tower_incidents SET status='open', claimed_by=NULL WHERE id=? AND status='claimed'",
                      r["id"]):
            add_log(r["id"], f"Back in the queue: <@{r['claimed_by']}> was idle {settings()['idle_min']} min", now)
            out.append(r["id"])
    return out


def escalate(iid: int, uid: int, now: float) -> str | None:
    inc = get(iid)
    if inc["sev"] <= 1:
        return "It's already SEV-1."
    db.run("UPDATE tower_incidents SET sev=? WHERE id=?", inc["sev"] - 1, iid)
    touch(iid, now)
    add_log(iid, f"Escalated to SEV-{inc['sev'] - 1} by <@{uid}>", now)
    return None


def mark_undone(iid: int, uid: int, now: float) -> bool:
    if not db.changes("UPDATE tower_incidents SET undone=1 WHERE id=? AND undone=0", iid):
        return False
    touch(iid, now)
    add_log(iid, f"{KINDS[get(iid)['kind']][2]}: undone by <@{uid}>", now)
    return True


def resolve(iid: int, uid: int, note: str, now: float) -> bool:
    if not db.changes("UPDATE tower_incidents SET status='resolved', resolved_by=?, resolved_at=?, note=? "
                      "WHERE id=? AND status!='resolved'", uid, now, note.strip()[:300], iid):
        return False
    add_log(iid, f"Resolved by <@{uid}>: {note.strip()[:150]}", now)
    crew.work(uid, "incident", f"incident:{iid}", now)
    return True


# ---------- bans through the bot ----------
def bans_last_hour(uid: int, now: float) -> int:
    crew.tables()
    return db.one("SELECT COUNT(*) n FROM hq_work WHERE user_id=? AND kind='tower_ban' AND at>?", uid, now - 3600)["n"]


def note_ban(uid: int, iid: int, target: int, now: float) -> None:
    crew.work(uid, "tower_ban", f"towerban:{iid}:{target}", now)


def frozen(uid: int, now: float) -> bool:
    return (db.kv_get(f"tower_frozen:{uid}") or 0) > now


def freeze(uid: int, now: float) -> None:
    db.kv_set(f"tower_frozen:{uid}", now + settings()["freeze_hours"] * 3600)


def unfreeze(uid: int) -> None:
    db.kv_set(f"tower_frozen:{uid}", 0)


# ---------- member reports ----------
def add_report(iid: int, msg_id: int, reporter: int, link: str, text: str, why: str | None, now: float) -> int:
    """Save one reporter on one message. Returns how many different members reported that message."""
    d = data(get(iid))
    msgs = d.get("messages") or {}
    m = msgs.get(str(msg_id)) or {"link": link, "text": text[:500], "reporters": [], "why": []}
    if reporter not in m["reporters"]:
        m["reporters"].append(reporter)
        if why:
            m["why"].append(why[:150])
    msgs[str(msg_id)] = m
    set_data(iid, messages=msgs)
    return len(m["reporters"])


def reporters(inc) -> list[int]:
    out: list[int] = []
    for m in (data(inc).get("messages") or {}).values():
        out += [u for u in m["reporters"] if u not in out]
    return out


# ---------- paging ----------
SEV_WORD = {1: "very serious", 2: "serious", 3: "small"}


def sev_text(sev: int) -> str:
    """"SEV-2 (serious)": the number alone means nothing to a new staff member."""
    return f"SEV-{sev} ({SEV_WORD[sev]})" if sev in SEV_WORD else f"SEV-{sev}"


def on_duty(seats: dict) -> set[int]:
    """Signed-on people with an active seat: who can be paged for an incident. For "how many are on duty" on a
    card or picture use crew.signed_on(), the same list the Ops Center shows."""
    return {u for u, s in seats.items() if s.status == "active" and crew.open_shift(u)}


def page_targets(sev: int, seats: dict, director: list[int], founders: list[int]) -> list[int]:
    """Who gets a DM for a new (or escalated) incident."""
    duty = [u for u in on_duty(seats) if can_handle(u, sev, seats, False)]
    if sev <= 1:
        heads = [u for s in seats.values() if s.status == "active" and s.rank == "head" for u in [s.user_id]]
        top = director or founders
        return list(dict.fromkeys(top + crew.ops_of(seats) + heads + duty))
    if sev == 2:
        return duty or crew.heads_of("support", seats) or crew.ops_of(seats)
    return []


def mention_targets(sev: int, seats: dict) -> list[int]:
    """SEV-3: the on-duty Support crew is mentioned once on the new card."""
    return sorted(u for u in on_duty(seats) if can_handle(u, sev, seats, False)) if sev >= 3 else []


# ---------- the status card ----------
def note_noise(now: float) -> None:
    k = NOISE_KEY + day(now)
    db.kv_set(k, (db.kv_get(k) or 0) + 1)


def red_hours(cov: list[int]) -> str:
    """'02-06, 14' style list of UTC hours nobody was signed on (over the last 4 weeks)."""
    hrs = [h for h, n in enumerate(cov) if n == 0]
    if not hrs:
        return "none"
    if len(hrs) == 24:
        return "every hour (nobody signed on yet)"
    out, start = [], hrs[0]
    for a, b in zip(hrs, hrs[1:] + [None]):
        if b != a + 1:
            out.append(f"{start:02d}" if start == a else f"{start:02d}-{a + 1:02d}")
            start = b
    return ", ".join(out) + " UTC"


def yesterday(now: float) -> dict:
    """Numbers for the previous UTC day."""
    tables()
    import datetime as dt
    d0 = dt.datetime.fromtimestamp(now, dt.timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    a, b = (d0 - dt.timedelta(days=1)).timestamp(), d0.timestamp()
    inc = db.q("SELECT * FROM tower_incidents WHERE opened>=? AND opened<?", a, b)
    waits = [(r["first_claim"] - r["opened"]) / 60 for r in inc if r["first_claim"]]
    out = {"incidents": len(inc), "resolved": sum(1 for r in inc if r["status"] == "resolved"),
           "sev1": sum(1 for r in inc if r["sev"] == 1),
           "claim_min": round(statistics.median(waits)) if waits else None,
           "noise": db.kv_get(NOISE_KEY + day(a)) or 0}
    try:
        out["tickets_in"] = db.one("SELECT COUNT(*) n FROM tickets WHERE created>=? AND created<?", a, b)["n"]
        out["tickets_out"] = db.one("SELECT COUNT(*) n FROM tickets WHERE closed>=? AND closed<?", a, b)["n"]
    except Exception:  # noqa: BLE001
        out["tickets_in"] = out["tickets_out"] = 0
    try:
        out["bugs"] = db.one("SELECT COUNT(*) n FROM qa_bugs WHERE created>=? AND created<?", a, b)["n"]
    except Exception:  # noqa: BLE001
        out["bugs"] = 0
    out["red"] = red_hours(crew.coverage(now - 28 * 86400, now))
    return out


def digest(now: float) -> str | None:
    """One line for Kian's Your day DM."""
    rows = open_list()
    if not rows:
        return None
    oldest = (now - min(r["opened"] for r in rows)) / 3600
    s1 = sum(1 for r in rows if r["sev"] == 1)
    return f"{len(rows)} open" + (f" ({s1} SEV-1)" if s1 else "") + f". The oldest is {oldest:.0f} hours old."
