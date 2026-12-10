"""Dev Desk items (pure rules + storage, no Discord). The cog is asbot/cogs/devdesk.py.

One item = one thing Kian or Dalz may need to do in the game: DEV-12 · Bug · P2 · Doing · Kian.
Items arrive by themselves (Ask a dev on a ticket, a dev Raise it, QA later) or by /dev add.
The same request twice is merged into one item with a counter, so the devs never read it twice.

    add(kind, title, ...)          -> (item, merged)
    set_status / take / answer / set_priority
    board()                        -> everything the live #dev-desk card shows
    known_issues()                 -> the public bug list on the #support status card
    ship_ready()                   -> on a game update: Ready -> Shipped
    digest(uid)                    -> the Dev Desk line in a dev's Your day DM
    changelog(items)               -> a #dev-logs draft the devs edit and post
"""
from __future__ import annotations

import difflib
import json
import re

from . import db

KINDS = {"bug": "Bug", "question": "Question", "idea": "Idea", "note": "Note", "purchase": "Purchase fix",
         "exploit": "Exploit"}
TAG_OF_KIND = {"bug": "Bug", "question": "Question", "idea": "Idea", "note": "Note", "purchase": "Bug",
               "exploit": "Bug"}
STATUSES = {"new": "New", "planned": "Planned", "doing": "Doing", "ready": "Ready for update", "shipped": "Shipped",
            "wontfix": "Won't fix"}
TAG_OF_STATUS = {"new": "New", "planned": "Planned", "doing": "Doing", "ready": "Ready", "shipped": "Shipped",
                 "wontfix": "Won't fix"}
OPEN = ("new", "planned", "doing", "ready")
DOT = {1: "`P1`", 2: "`P2`", 3: "`P3`", 4: "`P4`"}
DEFAULT_P = {"exploit": 1, "purchase": 2, "bug": 3, "question": 3, "note": 3, "idea": 4}
PUBLIC_LABEL = {"new": "Investigating", "planned": "Being fixed", "doing": "Being fixed",
                "ready": "Fixed in the next update"}
WORD = re.compile(r"[a-z0-9]+")
SMALL = {"the", "a", "an", "is", "it", "in", "on", "of", "to", "and", "or", "my", "i", "can", "cant", "can't",
         "not", "when", "with", "for", "at", "be", "does", "doesnt", "do", "dont", "this", "that", "game"}


def tables() -> None:
    db.conn().executescript("""
    CREATE TABLE IF NOT EXISTS dev_items (id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL,
        title TEXT NOT NULL, body TEXT NOT NULL DEFAULT '', priority INTEGER NOT NULL DEFAULT 3,
        status TEXT NOT NULL DEFAULT 'new', owner INTEGER, reports INTEGER NOT NULL DEFAULT 1,
        reporters TEXT NOT NULL DEFAULT '[]', tickets TEXT NOT NULL DEFAULT '[]', links TEXT NOT NULL DEFAULT '[]',
        by_id INTEGER, thread_id INTEGER, answer TEXT, reason TEXT, public INTEGER NOT NULL DEFAULT 0,
        created REAL NOT NULL, updated REAL NOT NULL, shipped_at REAL, history TEXT NOT NULL DEFAULT '[]');
    """)


def code(item_id: int) -> str:
    return f"DEV-{item_id}"


def jl(v) -> list:
    try:
        return json.loads(v or "[]")
    except (TypeError, ValueError):
        return []


def get(item_id: int):
    tables()
    return db.one("SELECT * FROM dev_items WHERE id=?", item_id)


def by_thread(thread_id: int):
    tables()
    return db.one("SELECT * FROM dev_items WHERE thread_id=?", thread_id)


def _words(text: str) -> set[str]:
    return {w for w in WORD.findall(text.lower()) if w not in SMALL and len(w) > 1}


def same_request(a: str, b: str) -> bool:
    """Two titles that ask for the same thing ("trolley won't attach" / "the trolley doesnt attach")."""
    wa, wb = _words(a), _words(b)
    if not wa or not wb:
        return False
    jac = len(wa & wb) / len(wa | wb)
    ratio = difflib.SequenceMatcher(None, " ".join(sorted(wa)), " ".join(sorted(wb))).ratio()
    return jac >= 0.6 or ratio >= 0.85


def find_same(kind: str, title: str):
    tables()
    for r in db.q("SELECT * FROM dev_items WHERE status IN ('new','planned','doing','ready') AND kind=? "
                  "ORDER BY id", kind):
        if same_request(r["title"], title):
            return r
    return None


def _log(item_id: int, what: str, by: int | None) -> None:
    r = get(item_id)
    h = jl(r["history"])[-30:] + [{"at": db.now(), "what": what, "by": by}]
    db.run("UPDATE dev_items SET history=?, updated=? WHERE id=?", json.dumps(h), db.now(), item_id)


def add(kind: str, title: str, body: str = "", *, by: int | None = None, priority: int | None = None,
        ticket_id: int | None = None, reporter: int | None = None, link: str | None = None,
        public: bool | None = None, merge: bool = True):
    """New item, or +1 on the open item that asks the same. Returns (row, merged)."""
    tables()
    kind = kind if kind in KINDS else "note"
    title = " ".join(title.split())[:120] or "Untitled"
    hit = find_same(kind, title) if merge and kind != "note" else None
    if hit:
        reps, ticks, links = jl(hit["reporters"]), jl(hit["tickets"]), jl(hit["links"])
        if reporter and reporter not in reps:
            reps.append(reporter)
        if ticket_id and ticket_id not in ticks:
            ticks.append(ticket_id)
        if link and link not in links:
            links.append(link)
        db.run("UPDATE dev_items SET reports=reports+1, reporters=?, tickets=?, links=? WHERE id=?",
               json.dumps(reps), json.dumps(ticks), json.dumps(links[-10:]), hit["id"])
        if body:
            _log(hit["id"], f"same request: {body[:200]}", by)
        else:
            _log(hit["id"], "same request again", by)
        return get(hit["id"]), True
    p = priority or DEFAULT_P.get(kind, 3)
    pub = (kind in ("bug", "purchase")) if public is None else public
    now = db.now()
    iid = db.run("INSERT INTO dev_items(kind, title, body, priority, by_id, reporters, tickets, links, public, "
                 "created, updated) VALUES(?,?,?,?,?,?,?,?,?,?,?)", kind, title, body[:3000], p, by,
                 json.dumps([reporter] if reporter else []), json.dumps([ticket_id] if ticket_id else []),
                 json.dumps([link] if link else []), int(pub and kind != "exploit"), now, now)
    _log(iid, "added", by)
    return get(iid), False


def set_status(item_id: int, status: str, by: int | None, reason: str | None = None) -> None:
    assert status in STATUSES
    db.run("UPDATE dev_items SET status=?, reason=COALESCE(?, reason), shipped_at=CASE WHEN ?='shipped' THEN ? "
           "ELSE shipped_at END WHERE id=?", status, reason, status, db.now(), item_id)
    _log(item_id, f"status {STATUSES[status]}" + (f": {reason}" if reason else ""), by)


def take(item_id: int, uid: int) -> None:
    db.run("UPDATE dev_items SET owner=? WHERE id=?", uid, item_id)
    _log(item_id, "taken", uid)


def set_priority(item_id: int, p: int, by: int | None) -> None:
    db.run("UPDATE dev_items SET priority=? WHERE id=?", max(1, min(4, p)), item_id)
    _log(item_id, f"priority P{p}", by)


def answer(item_id: int, text: str, by: int) -> None:
    db.run("UPDATE dev_items SET answer=?, status=CASE WHEN kind='question' THEN 'shipped' ELSE status END, "
           "shipped_at=CASE WHEN kind='question' THEN ? ELSE shipped_at END WHERE id=?", text[:1800], db.now(),
           item_id)
    _log(item_id, "answered", by)


def edit(item_id: int, title: str, body: str, by: int | None) -> None:
    """Staff fixed what the bot wrote."""
    db.run("UPDATE dev_items SET title=?, body=?, updated=? WHERE id=?", " ".join(title.split())[:120] or "Untitled",
           body[:3000], db.now(), item_id)
    _log(item_id, "report fixed", by)


BACK = "Sent back to staff: not a job for the developers"


def send_back(item_id: int, by: int | None) -> None:
    """Not a game bug and not a developer question: off the board, back to the staff who sent it."""
    set_status(item_id, "wontfix", by, BACK)
    db.run("UPDATE dev_items SET public=0 WHERE id=?", item_id)


def set_thread(item_id: int, thread_id: int) -> None:
    db.run("UPDATE dev_items SET thread_id=? WHERE id=?", thread_id, item_id)


def open_items() -> list:
    tables()
    return db.q("SELECT * FROM dev_items WHERE status IN ('new','planned','doing','ready') ORDER BY priority, id")


def board(devs: list[int]) -> dict:
    items = open_items()
    now = db.now()
    counts = {s: sum(1 for r in items if r["status"] == s) for s in OPEN}
    p1 = [r for r in items if r["priority"] == 1 and r["status"] != "ready"]
    ready = [r for r in items if r["status"] == "ready"]
    waiting = {u: [r for r in items if r["owner"] == u and r["status"] != "ready"] for u in devs}
    nobody = [r for r in items if r["owner"] is None and r["status"] in ("new", "planned")]
    oldest = min(items, key=lambda r: r["created"]) if items else None
    questions = [r for r in items if r["kind"] == "question" and not r["answer"]]
    return {"counts": counts, "p1": p1, "ready": ready, "waiting": waiting, "nobody": nobody, "oldest": oldest,
            "questions": questions, "age_days": (now - oldest["created"]) / 86400 if oldest else 0}


def known_issues() -> list[str]:
    """Public bug items for players: 'Trolleys won't attach · Being fixed'."""
    tables()
    out = []
    for r in db.q("SELECT * FROM dev_items WHERE public=1 AND status IN ('new','planned','doing','ready') "
                  "AND kind IN ('bug','purchase') ORDER BY priority, id LIMIT 6"):
        out.append(f"{r['title']} · {PUBLIC_LABEL[r['status']]}")
    return out


def ship_ready() -> list:
    tables()
    rows = db.q("SELECT * FROM dev_items WHERE status='ready' ORDER BY priority, id")
    for r in rows:
        set_status(r["id"], "shipped", None, None)
    return rows


def digest(uid: int) -> str | None:
    """One line for a dev's Your day DM. None = nothing worth a DM."""
    items = open_items()
    if not items:
        return None
    since = db.now() - 86400
    new = sum(1 for r in items if r["created"] >= since)
    q = [r for r in items if r["kind"] == "question" and not r["answer"]]
    mine = sum(1 for r in items if r["owner"] == uid and r["status"] != "ready")
    ready = sum(1 for r in items if r["status"] == "ready")
    bits = []
    if new:
        bits.append(f"{new} new")
    if q:
        oldest = (db.now() - min(r["created"] for r in q)) / 86400
        bits.append(f"{len(q)} question{'s' if len(q) != 1 else ''} waiting" + (f" (oldest {oldest:.0f} d)"
                                                                                if oldest >= 1 else ""))
    if mine:
        bits.append(f"{mine} on you")
    if ready:
        bits.append(f"{ready} ready for the update")
    p1 = sum(1 for r in items if r["priority"] == 1 and r["status"] != "ready")
    if p1:
        bits.insert(0, f"{p1} P1")
    return " · ".join(bits) or f"{len(items)} open"


def changelog(items) -> str:
    """A #dev-logs draft from shipped items: fixes first, then the rest. Devs edit before posting."""
    fixes = [r for r in items if r["kind"] in ("bug", "purchase")]
    other = [r for r in items if r["kind"] in ("idea", "note")]
    lines = []
    if other:
        lines.append("**New and changed**")
        lines += [f"• {r['title']}" for r in other]
    if fixes:
        if lines:
            lines.append("")
        lines.append("**Fixes**")
        lines += [f"• Fixed: {r['title']}" for r in fixes]
    return "\n".join(lines)
