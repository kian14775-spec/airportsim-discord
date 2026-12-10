"""Step 10: Missions, the Media desk and quiet weeks (rules only; Discord side = cogs/missions.py).

Missions: small jobs the bot makes from real gaps, so there is always real work, also in a quiet week.
- Made from: support tickets nobody answered for 6 h, QA bugs with 1 repro, fixes waiting to be verified,
  player bug posts nobody checked for a day, problems the radar saw 3+ times that have no FAQ answer, and
  "clip this" jobs from the week's dev-logs (Media).
- Anyone seated in the mission's team claims it (lock 48 h, 2 at a time), sends proof, and someone above
  them in the chain approves (never themselves). Approved = Miles + an active day.
- A mission nobody claimed closes by itself when its gap is gone (someone answered the ticket...).

Media desk: a submit form (link + platform). A submission is an active day right away; a Supervisor (or anyone
above the person) approves -> Miles + a post in main #socials.

Quiet week: if a team had almost no incoming work last week, its bar drops from 3 to 2 days (crew.week_status).
"""
from __future__ import annotations

import re

from . import crew, db
from .core import cfg

SCHEMA = """
CREATE TABLE IF NOT EXISTS hq_missions (id INTEGER PRIMARY KEY AUTOINCREMENT, key TEXT NOT NULL UNIQUE,
    team TEXT NOT NULL, kind TEXT NOT NULL, title TEXT NOT NULL, body TEXT NOT NULL DEFAULT '', link TEXT,
    pts INTEGER NOT NULL, status TEXT NOT NULL DEFAULT 'open', claimed_by INTEGER, claimed_at REAL, proof TEXT,
    proof_at REAL, card_ch INTEGER, card_id INTEGER, decided_by INTEGER, note TEXT, created REAL NOT NULL, closed REAL);
CREATE TABLE IF NOT EXISTS hq_media (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, link TEXT NOT NULL,
    platform TEXT NOT NULL, note TEXT NOT NULL DEFAULT '', thread_id INTEGER, card_id INTEGER,
    status TEXT NOT NULL DEFAULT 'pending', decided_by INTEGER, reason TEXT, created REAL NOT NULL, decided REAL);
"""
OPEN = ("open", "claimed", "proof")
KINDS = {   # kind: (team, label)
    "ticket": ("support", "Answer a waiting ticket"),
    "faq": ("support", "Write a missing FAQ answer"),
    "player_bug": ("qa", "Check a player bug report"),
    "repro": ("qa", "Reproduce a bug"),
    "verify": ("qa", "Verify a fix"),
    "clip": ("media", "Clip the new update"),
}
PLATFORMS = {"youtube": "YouTube", "tiktok": "TikTok", "x": "X / Twitter", "instagram": "Instagram", "other": "Other"}
VIDEO_PLATFORMS = {"youtube", "tiktok"}
URL = re.compile(r"^https?://\S+$")
_ready = False


def tables() -> None:
    global _ready
    if not _ready:
        db.conn().executescript(SCHEMA)
        _ready = True


def settings() -> dict:
    s = (cfg().get("hq") or {}).get("missions") or {}
    return {"claim_hours": 48, "max_claims": 2, "max_open_per_team": 8, "unanswered_hours": 6, "verify_days": 3,
            "player_bug_hours": 24, "faq_days": 14, "faq_min_tickets": 3, "clips_per_week": 3,
            "pts": {"ticket": 3, "faq": 4, "player_bug": 2, "repro": 3, "verify": 3, "clip": 5},
            "quiet_below": {"support": 5, "qa": 3, "media": 1}, **s}


def now() -> float:
    return db.now()


# ---------------------------------------------------------------- reading
def get(mid: int):
    tables()
    return db.one("SELECT * FROM hq_missions WHERE id=?", mid)


def open_for(team: str | None) -> list:
    tables()
    return db.q("SELECT * FROM hq_missions WHERE status='open' AND team=? ORDER BY created", team or "")


def mine(uid: int) -> list:
    tables()
    return db.q("SELECT * FROM hq_missions WHERE claimed_by=? AND status IN ('claimed','proof') ORDER BY claimed_at", uid)


def count_open(team: str | None = None) -> int:
    tables()
    if team:
        return int(db.one("SELECT COUNT(*) n FROM hq_missions WHERE status='open' AND team=?", team)["n"])
    return int(db.one("SELECT COUNT(*) n FROM hq_missions WHERE status='open'")["n"])


def done_between(a: float, b: float, team: str | None = None) -> list:
    tables()
    if team:
        return db.q("SELECT * FROM hq_missions WHERE status='done' AND closed>=? AND closed<? AND team=?", a, b, team)
    return db.q("SELECT * FROM hq_missions WHERE status='done' AND closed>=? AND closed<?", a, b)


# ---------------------------------------------------------------- making missions
def add(key: str, kind: str, title: str, body: str = "", link: str | None = None, team: str | None = None,
        at: float | None = None) -> int | None:
    """Make a mission once per gap (a key is never reused, so a closed gap never comes back). None = exists or full."""
    tables()
    team = team or KINDS[kind][0]
    if count_open(team) >= int(settings()["max_open_per_team"]):
        return None
    pts = int(settings()["pts"].get(kind, 3))
    if not db.changes("INSERT OR IGNORE INTO hq_missions(key, team, kind, title, body, link, pts, created) "
                      "VALUES(?,?,?,?,?,?,?,?)", key, team, kind, title[:90], body[:400], link, pts, at or now()):
        return None
    return int(db.one("SELECT id FROM hq_missions WHERE key=?", key)["id"])


def _jl(v) -> list:
    return crew.jload(v)


def gaps(t: float | None = None) -> list[dict]:
    """Every gap the bot can see in the database right now (dev-log clips come from the cog, it reads Discord)."""
    t = t or now()
    s = settings()
    out: list[dict] = []
    try:
        for r in db.q("SELECT id, topic, created FROM tickets WHERE status='open' AND first_reply IS NULL AND created<? "
                      "ORDER BY created LIMIT 20", t - s["unanswered_hours"] * 3600):
            h = int((t - r["created"]) // 3600)
            out.append({"key": f"ticket:{r['id']}", "kind": "ticket", "title": f"Ticket #{r['id']} waiting {h} h",
                        "body": f"A {r['topic']} ticket nobody answered yet. Open it on the help desk and reply.",
                        "link": None})
    except Exception:  # noqa: BLE001  (no tickets table in a test db)
        pass
    try:
        for r in db.q("SELECT id, title, repro, reporter_id FROM qa_bugs WHERE state='new' AND dup_of IS NULL "
                      "ORDER BY created LIMIT 20"):
            if len(_jl(r["repro"])) == 1:
                out.append({"key": f"repro:{r['id']}", "kind": "repro", "title": f"Reproduce QA-{r['id']}: {r['title']}",
                            "body": "One tester saw this bug. One more tester has to see it too.\n"
                                    "Try it yourself. Not for the person who reported it.",
                            "link": None, "not_by": [r["reporter_id"]] + _jl(r["repro"])})
        for r in db.q("SELECT id, title, state_at FROM qa_bugs WHERE state='fixed' AND state_at<? ORDER BY state_at LIMIT 20",
                      t - s["verify_days"] * 86400):
            out.append({"key": f"verify:{r['id']}", "kind": "verify", "title": f"Verify the fix for QA-{r['id']}: {r['title']}",
                        "body": "The devs say it's fixed. Check it on the new build and press Verified on the bug card.",
                        "link": None})
    except Exception:  # noqa: BLE001
        pass
    try:
        for r in db.q("SELECT thread_id, created FROM bugs WHERE state='new' AND repro='[]' AND norepro='[]' AND created<? "
                      "ORDER BY created LIMIT 20", t - s["player_bug_hours"] * 3600):
            out.append({"key": f"player_bug:{r['thread_id']}", "kind": "player_bug", "title": "Check a player bug report",
                        "body": "A player posted a bug and nobody checked it yet. Try it and press Reproduced or "
                                "Can't reproduce on the post.", "link": f"<#{r['thread_id']}>"})
    except Exception:  # noqa: BLE001
        pass
    out += faq_gaps(t)
    return out


def faq_gaps(t: float) -> list[dict]:
    """Problems the radar saw (3+ tickets about the same thing) in the last 2 weeks that the FAQ can't answer."""
    from . import faq
    s = settings()
    out = []
    try:
        rows = db.q("SELECT id, label, tickets FROM incidents WHERE opened>? ORDER BY opened DESC LIMIT 20",
                    t - s["faq_days"] * 86400)
    except Exception:  # noqa: BLE001
        return out
    for r in rows:
        if len(_jl(r["tickets"])) < int(s["faq_min_tickets"]) or faq.match(r["label"]):
            continue
        out.append({"key": f"faq:{r['id']}", "kind": "faq", "title": f"FAQ answer: {r['label']}",
                    "body": f"{len(_jl(r['tickets']))} players asked about this and the FAQ has no answer. Write one "
                            "with `/answer add` (keywords + a short answer).", "link": None})
    return out


def clip_gaps(devlogs: list[tuple[int, str, str]]) -> list[dict]:
    """devlogs = [(message_id, first_line, jump_url)], newest first."""
    out = []
    for mid, line, url in devlogs[:int(settings()["clips_per_week"])]:
        out.append({"key": f"clip:{mid}", "kind": "clip", "title": f"Clip: {line}"[:90],
                    "body": "Record a short clip or post about this update and send it on the Content desk "
                            "(Submit a clip or post).", "link": url})
    return out


def sync(found: list[dict], t: float | None = None) -> tuple[list[int], list[int]]:
    """Make missions for new gaps; close open (unclaimed) ones whose gap is gone. Returns (made, closed)."""
    t = t or now()
    tables()
    made = [m for g in found if (m := add(g["key"], g["kind"], g["title"], g.get("body", ""), g.get("link"), at=t))]
    live = {g["key"] for g in found}
    closed = []
    for r in db.q("SELECT id, key, kind FROM hq_missions WHERE status='open'"):
        if r["kind"] != "clip" and r["key"] not in live:   # clips stay for the week, the brief keeps them going
            if db.changes("UPDATE hq_missions SET status='expired', closed=? WHERE id=? AND status='open'", t, r["id"]):
                closed.append(r["id"])
    for r in db.q("SELECT id FROM hq_missions WHERE status='open' AND kind='clip' AND created<?", t - 7 * 86400):
        db.run("UPDATE hq_missions SET status='expired', closed=? WHERE id=?", t, r["id"])
        closed.append(r["id"])
    return made, closed


# What to do + what to send as proof, per kind ({link} = where it is). QA and Content jobs happen in the game.
HOWTO = {
    "ticket": "A player's ticket nobody answered yet. Open it{link}, press **Claim** and reply.\n**Proof:** the ticket number.",
    "faq": "Players keep asking this and there is no ready answer. Write a short one.\n**Proof:** paste your answer.",
    "player_bug": "**In the game:** try what the player describes{link}. If it happens to you too, press "
                  "**I can reproduce** on the post. If not, press **Can't reproduce**.\n"
                  "**Proof:** your device and what happened.",
    "repro": "**In the game:** follow the steps on the bug{link}. If it happens to you too, press "
             "**I can reproduce** on the bug card. If not, press **Can't reproduce**.\n"
             "**Proof:** your device and what happened.",
    "verify": "**In the game:** check that the fix works{link}. Then press **Fixed for me** or **Still broken** on "
              "the bug card.\n**Proof:** your device and what happened.",
    "clip": "**In the game:** record a short clip of this update{link}, post it on your account, then press "
            "**Submit content** in {desk}.\n**Proof:** the link to your post.",
}


def link_of(m) -> str | None:
    """Where the job is: the mission's own link, else the ticket's / bug's post in Staff HQ."""
    if m["link"]:
        return m["link"]
    kind, _, ref = m["key"].partition(":")
    try:
        if kind == "ticket":
            r = db.one("SELECT thread_id FROM tickets WHERE id=?", int(ref))
        elif kind in ("repro", "verify"):
            r = db.one("SELECT thread_id FROM qa_bugs WHERE id=?", int(ref))
        else:
            return None
    except Exception:  # noqa: BLE001  (no such table in a test db)
        return None
    return f"<#{r['thread_id']}>" if r and r["thread_id"] else None


def howto(m) -> str:
    """The directions for one mission: what to do, where, and what counts as proof."""
    link = link_of(m)
    return HOWTO.get(m["kind"], m["body"] or "").format(link=f" ({link})" if link else "", desk=content_desk())


def content_desk() -> str:
    """The Content desk channel in Staff HQ as a link (plain "#media-desk" before the bot knows the server)."""
    from . import hqguide
    from .core import cfg
    g = (cfg().get("hq") or {}).get("guild_id")
    return hqguide.links("{#media_desk}", int(g) if g else None, cmds=False)


def not_by(m) -> list[int]:
    """People who may not take a mission (the bug's reporter and the tester who already reproduced it)."""
    if m["kind"] != "repro":
        return []
    try:
        r = db.one("SELECT reporter_id, repro FROM qa_bugs WHERE id=?", int(m["key"].split(":")[1]))
    except Exception:  # noqa: BLE001
        return []
    return [r["reporter_id"]] + _jl(r["repro"]) if r else []


# ---------------------------------------------------------------- claim, proof, approve
def claim(mid: int, uid: int, t: float | None = None) -> str | None:
    """None = claimed, else the reason it can't be."""
    t = t or now()
    m = get(mid)
    s = crew.get(uid)
    if m is None or m["status"] != "open":
        return "Someone already took that one."
    if not (s and s.status == "active"):
        return "Missions are for staff with a seat."
    if s.team != m["team"]:
        return "That mission is for another team."
    if uid in not_by(m):
        return "You reported or already reproduced this bug. Someone else has to check it."
    if len(mine(uid)) >= int(settings()["max_claims"]):
        return f"You already have {settings()['max_claims']} missions. Finish one first."
    if not db.changes("UPDATE hq_missions SET status='claimed', claimed_by=?, claimed_at=? WHERE id=? AND status='open'",
                      uid, t, mid):
        return "Someone already took that one."
    return None


def drop(mid: int, uid: int) -> str | None:
    m = get(mid)
    if m is None or m["claimed_by"] != uid or m["status"] not in ("claimed", "proof"):
        return "That isn't your mission."
    db.run("UPDATE hq_missions SET status='open', claimed_by=NULL, claimed_at=NULL, proof=NULL, proof_at=NULL WHERE id=?", mid)
    return None


def send_proof(mid: int, uid: int, proof: str, t: float | None = None) -> str | None:
    m = get(mid)
    proof = (proof or "").strip()
    if m is None or m["claimed_by"] != uid or m["status"] != "claimed":
        return "That mission isn't waiting for your proof."
    if len(proof) < 5:
        return "Add a link or a short line about what you did."
    db.run("UPDATE hq_missions SET status='proof', proof=?, proof_at=? WHERE id=?", proof[:500], t or now(), mid)
    return None


def may_approve(actor: int, claimer: int, seats: dict, director: list[int], founders: list[int]) -> bool:
    """One level up or higher, never the person themselves."""
    if actor == claimer:
        return False
    if actor in director or actor in founders:
        return True
    return any(actor in lv for lv in crew.chain(claimer, seats, director, founders))


def decide(mid: int, actor: int, ok: bool, note: str = "", t: float | None = None) -> str | None:
    t = t or now()
    m = get(mid)
    if m is None or m["status"] != "proof":
        return "Already decided."
    if ok:
        if not db.changes("UPDATE hq_missions SET status='done', decided_by=?, note=?, closed=? WHERE id=? AND status='proof'",
                          actor, note[:300], t, mid):
            return "Already decided."
    else:   # back to them with the reason and a fresh 48 h
        if not db.changes("UPDATE hq_missions SET status='claimed', proof=NULL, proof_at=NULL, claimed_at=?, note=? "
                          "WHERE id=? AND status='proof'", t, note[:300], mid):
            return "Already decided."
    return None


def stale_claims(t: float | None = None) -> list:
    """Claimed 48 h ago with no proof: back on the board (the caller tells the person)."""
    t = t or now()
    rows = db.q("SELECT * FROM hq_missions WHERE status='claimed' AND claimed_at<?", t - settings()["claim_hours"] * 3600)
    for r in rows:
        db.run("UPDATE hq_missions SET status='open', claimed_by=NULL, claimed_at=NULL WHERE id=?", r["id"])
    return rows


def set_card(mid: int, ch: int, msg: int) -> None:
    db.run("UPDATE hq_missions SET card_ch=?, card_id=? WHERE id=?", ch, msg, mid)


# ---------------------------------------------------------------- media desk
def platform_of(link: str) -> str:
    low = link.lower()
    for key, bits in (("youtube", ("youtube.com", "youtu.be")), ("tiktok", ("tiktok.com",)),
                      ("x", ("twitter.com", "x.com")), ("instagram", ("instagram.com",))):
        if any(b in low for b in bits):
            return key
    return "other"


def submit(uid: int, link: str, note: str = "", t: float | None = None) -> tuple[int | None, str | None]:
    tables()
    link = (link or "").strip()
    if not URL.match(link):
        return None, "Paste the full link, starting with https://"
    if db.one("SELECT id FROM hq_media WHERE link=? AND status IN ('pending','approved')", link):
        return None, "That link was already sent."
    s = crew.get(uid)
    if not (s and s.status == "active" and s.team == "media"):
        return None, "The Content desk is for the Content Team."
    t = t or now()
    mid = db.run("INSERT INTO hq_media(user_id, link, platform, note, created) VALUES(?,?,?,?,?)",
                 uid, link, platform_of(link), (note or "").strip()[:300], t)
    crew.work(uid, "media_submitted", f"media:{mid}", t)   # sending real work counts as an active day
    return mid, None


def media(mid: int):
    tables()
    return db.one("SELECT * FROM hq_media WHERE id=?", mid)


def media_decide(mid: int, actor: int, ok: bool, reason: str = "", t: float | None = None) -> str | None:
    r = media(mid)
    if r is None or r["status"] != "pending":
        return "Already decided."
    if not db.changes("UPDATE hq_media SET status=?, decided_by=?, reason=?, decided=? WHERE id=? AND status='pending'",
                      "approved" if ok else "rejected", actor, reason[:300], t or now(), mid):
        return "Already decided."
    return None


def media_kind(platform: str) -> str:
    return "video" if platform in VIDEO_PLATFORMS else "social_post"


def set_media_post(mid: int, thread_id: int, card_id: int) -> None:
    db.run("UPDATE hq_media SET thread_id=?, card_id=? WHERE id=?", thread_id, card_id, mid)


# ---------------------------------------------------------------- quiet weeks
def incoming(team: str, a: float, b: float, devlog_count: int = 0) -> int:
    """How much work came in for a team between a and b."""
    n = 0
    try:
        if team == "support":
            n = int(db.one("SELECT COUNT(*) n FROM tickets WHERE created>=? AND created<?", a, b)["n"])
        elif team == "qa":
            n = int(db.one("SELECT COUNT(*) n FROM qa_bugs WHERE created>=? AND created<?", a, b)["n"])
            n += int(db.one("SELECT COUNT(*) n FROM bugs WHERE created>=? AND created<?", a, b)["n"])
        elif team == "media":
            n = devlog_count
    except Exception:  # noqa: BLE001
        pass
    return n


def mark_quiet(week: str, counts: dict[str, int]) -> list[str]:
    """Set the quiet flag per team for a finished week. Returns the quiet teams."""
    line = settings()["quiet_below"]
    quiet = []
    for team, n in counts.items():
        q = n < int(line.get(team, 0))
        db.kv_set(f"quiet:{team}:{week}", 1 if q else 0)
        if q:
            quiet.append(team)
    return quiet
