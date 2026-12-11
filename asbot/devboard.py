"""Dev Desk items (pure rules + storage, no Discord). The cog is asbot/cogs/devdesk.py.

One item = one thing Kian or Dalz may need to do in the game: DEV-12 · Bug · P2 · Ground crew · Doing · Kian.
Items arrive by themselves (Send to devs on a ticket, a dev Raise it, a confirmed QA bug) or by /dev add.
The same request twice is merged into one item with a counter, so the devs never read it twice.

    add(kind, title, ...)          -> (item, merged)
    set_status / take / answer / set_priority / edit
    merge(a, into) / split(a, ...) -> two reports of one bug become one item; one report with two bugs becomes two
    find_same / find_likely        -> the open item with the same title / very likely the same bug
    board()                        -> everything the live #dev-desk card shows
    next_up(uid)                   -> the bug to do next
    brief(item) / worklist(items)  -> an item (or all of them) as plain text, to paste to the person who fixes it
    known_issues()                 -> the public bug list on the #support status card
    ship_ready()                   -> on a game update: Ready -> Shipped
    digest(uid)                    -> the Dev Desk line in a dev's Your day DM
    changelog(items)               -> a #dev-logs draft the devs edit and post

2026-12-11 (Kian: one place for every bug, "more efficient, easier, more fun to work with"): every item has an
area (Aircraft, Ground crew, ...) and a device, a "how to test" text for QA, and can be merged or split.
"""
from __future__ import annotations

import difflib
import json
import re

from . import db, gamewords as gw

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
AREAS = gw.AREAS
AREA_TAGS = ("Aircraft", "Ground crew", "Passengers", "Airport", "Performance", "UI")   # the forum has a tag for these
DEVICES = ("Mobile", "Console", "PC", "VR")
FIXABLE = ("bug", "purchase", "exploit")          # what "Next bug" hands out
WORD = re.compile(r"[a-z0-9]+")
SMALL = {"the", "a", "an", "is", "it", "in", "on", "of", "to", "and", "or", "my", "i", "can", "cant", "can't",
         "not", "when", "with", "for", "at", "be", "does", "doesnt", "do", "dont", "this", "that", "game"}
# the part of an item only the developers read (QA testers get the text above the first of these lines)
DEV_FROM = ("**Code check", "**Where in the code", "**Fix idea")        # from the first of these on
DEV_LINES = ("**Player:**", "**Bot check:**", "**Maybe the same bug as:**")   # and these single lines
MIGRATIONS = ["ALTER TABLE dev_items ADD COLUMN area TEXT NOT NULL DEFAULT ''",
              "ALTER TABLE dev_items ADD COLUMN device TEXT NOT NULL DEFAULT ''",
              "ALTER TABLE dev_items ADD COLUMN test TEXT NOT NULL DEFAULT ''",       # how QA tests the fix
              "ALTER TABLE dev_items ADD COLUMN merged_into INTEGER"]
_ready = False


def tables() -> None:
    global _ready
    if _ready:
        return
    c = db.conn()
    c.executescript("""
    CREATE TABLE IF NOT EXISTS dev_items (id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL,
        title TEXT NOT NULL, body TEXT NOT NULL DEFAULT '', priority INTEGER NOT NULL DEFAULT 3,
        status TEXT NOT NULL DEFAULT 'new', owner INTEGER, reports INTEGER NOT NULL DEFAULT 1,
        reporters TEXT NOT NULL DEFAULT '[]', tickets TEXT NOT NULL DEFAULT '[]', links TEXT NOT NULL DEFAULT '[]',
        by_id INTEGER, thread_id INTEGER, answer TEXT, reason TEXT, public INTEGER NOT NULL DEFAULT 0,
        created REAL NOT NULL, updated REAL NOT NULL, shipped_at REAL, history TEXT NOT NULL DEFAULT '[]');
    """)
    for sql in MIGRATIONS:
        try:
            c.execute(sql)
        except Exception:  # noqa: BLE001  (column already there)
            pass
    _ready = True


def code(item_id: int) -> str:
    return f"DEV-{item_id}"


def parse_code(text: str) -> int | None:
    """ "DEV-12", "dev 12", "#12", "12" -> 12."""
    m = re.fullmatch(r"\s*(?:dev)?[\s#-]*(\d{1,7})\s*", text or "", re.I)
    return int(m.group(1)) if m else None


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


def area_of(r) -> str:
    """The item's area (old items have none stored: worked out from the words)."""
    return r["area"] or gw.area_of(f"{r['title']}\n{r['body']}")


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


def said(body: str) -> str:
    """The player's own words in a bot-written item (the quote under "What the player said")."""
    lines = [ln[2:] for ln in (body or "").splitlines() if ln.startswith("> ")]
    return " ".join(lines)


def find_likely(kind: str, text: str, skip: int | None = None):
    """An open item that is very likely the same bug in other words (same things in the game, same kind of trouble).
    Only a hint: the bot never merges on this, a developer presses Merge."""
    tables()
    if kind not in ("bug", "purchase"):
        return None
    for r in db.q("SELECT * FROM dev_items WHERE status IN ('new','planned','doing','ready') AND kind=? "
                  "ORDER BY id", kind):
        if r["id"] == skip:
            continue
        if gw.same_bug(text, f"{r['title']}\n{said(r['body']) or r['body'][:400]}"):
            return r
    return None


def _log(item_id: int, what: str, by: int | None) -> None:
    r = get(item_id)
    h = jl(r["history"])[-30:] + [{"at": db.now(), "what": what, "by": by}]
    db.run("UPDATE dev_items SET history=?, updated=? WHERE id=?", json.dumps(h), db.now(), item_id)


def add(kind: str, title: str, body: str = "", *, by: int | None = None, priority: int | None = None,
        ticket_id: int | None = None, reporter: int | None = None, link: str | None = None,
        public: bool | None = None, merge: bool = True, area: str | None = None, device: str | None = None,
        test: str = ""):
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
    words = f"{title}\n{body}"
    area = area if area in AREAS else gw.area_of(words)
    device = device if device in DEVICES else gw.device_of(words)
    now = db.now()
    iid = db.run("INSERT INTO dev_items(kind, title, body, priority, by_id, reporters, tickets, links, public, "
                 "created, updated, area, device, test) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)", kind, title, body[:3000],
                 p, by, json.dumps([reporter] if reporter else []), json.dumps([ticket_id] if ticket_id else []),
                 json.dumps([link] if link else []), int(pub and kind != "exploit"), now, now, area, device,
                 (test or "")[:900])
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


def edit(item_id: int, title: str, body: str, by: int | None, *, area: str | None = None, test: str | None = None,
         device: str | None = None) -> None:
    """Staff fixed what the bot wrote; a developer rewrote the item. None = leave that part as it is."""
    title = " ".join(title.split())[:120] or "Untitled"
    db.run("UPDATE dev_items SET title=?, body=?, updated=? WHERE id=?", title, body[:3000], db.now(), item_id)
    if area in AREAS:
        db.run("UPDATE dev_items SET area=? WHERE id=?", area, item_id)
    if device is not None and (device in DEVICES or device == ""):
        db.run("UPDATE dev_items SET device=? WHERE id=?", device, item_id)
    if test is not None:
        db.run("UPDATE dev_items SET test=? WHERE id=?", test[:900], item_id)
    _log(item_id, "report fixed", by)


def set_test(item_id: int, test: str, by: int | None) -> None:
    """How QA tests the fix (short steps)."""
    db.run("UPDATE dev_items SET test=? WHERE id=?", (test or "").strip()[:900], item_id)
    _log(item_id, "how to test written", by)


FIX_LINE = re.compile(r"^[\s>*•\-\d.)]*((?:DEV[\s#-]*\d{1,7}\b[\s,&+/]*(?:and\s+)?)+)[\s:.,-]*(.*)$", re.I)
TEST_PART = re.compile(r"\b(?:how\s+to\s+test|to\s+test|test(?:\s+it)?|check)\s*:\s*", re.I)


def parse_fixed(text: str) -> list[tuple[int, str]]:
    """A pasted fix report -> [(item id, how to test it)], each item once, in the order written.

        DEV-12 fixed. Test: spawn a 737 at La Palma, open the cargo door, press Close.
        DEV-14 and DEV-15 fixed (the tug now waits for the door).
          Test: 1. Ask for pushback with the cargo door open.
                2. The tug comes when the door has closed.

    The lines under an item belong to it until the next item. Without "Test:" the steps stay as they were ("").
    Only numbers ("12 14 15") work too."""
    out: dict[int, list[str]] = {}
    cur: list[int] = []
    for raw in (text or "").splitlines():
        m = FIX_LINE.match(raw)
        if m:
            cur = [i for i in dict.fromkeys(int(n) for n in re.findall(r"\d{1,7}", m.group(1))) if i not in out]
            for i in cur:                                  # an item named a second time: its first line counts
                out[i] = [m.group(2).strip()] if m.group(2).strip() else []
        elif raw.strip():
            for i in cur:
                out[i].append(raw.strip())
    if not out and re.fullmatch(r"[\d\s,;#&+-]+", text or ""):
        return [(int(n), "") for n in dict.fromkeys(re.findall(r"\d{1,7}", text))]
    res = []
    for iid, lines in out.items():
        body = "\n".join(lines)
        m = TEST_PART.search(body)
        res.append((iid, body[m.end():].strip()[:900] if m else ""))
    return res


def set_area(item_id: int, area: str, by: int | None) -> None:
    if area in AREAS:
        db.run("UPDATE dev_items SET area=? WHERE id=?", area, item_id)
        _log(item_id, f"area {area}", by)


BACK = "Sent back to staff: not a job for the developers"
MERGED = "Merged into {code}"


def send_back(item_id: int, by: int | None) -> None:
    """Not a game bug and not a developer question: off the board, back to the staff who sent it."""
    set_status(item_id, "wontfix", by, BACK)
    db.run("UPDATE dev_items SET public=0 WHERE id=?", item_id)


def merge(src: int, into: int, by: int | None) -> str | None:
    """Two items about one bug: `src` closes, its reporters, tickets, links and count join `into`.
    Returns why not, or None when done."""
    a, b = get(src), get(into)
    if a is None or b is None or src == into:
        return "That isn't another dev item."
    if a["status"] not in OPEN:
        return f"{code(src)} is already closed."
    if b["status"] not in OPEN:
        return f"{code(into)} is closed. Reopen it first, or merge the other way round."
    if "exploit" in (a["kind"], b["kind"]) and a["kind"] != b["kind"]:
        return "An exploit stays private: it can only be merged with another exploit."
    reps = list(dict.fromkeys(jl(b["reporters"]) + jl(a["reporters"])))
    ticks = list(dict.fromkeys(jl(b["tickets"]) + jl(a["tickets"])))
    links = list(dict.fromkeys(jl(b["links"]) + jl(a["links"])))[-10:]
    extra = f"\n\n**Also reported as {code(src)}:** {a['title']}"
    quote = said(a["body"])
    if quote:
        extra += f"\n> {quote[:500]}"
    body = b["body"] + (extra if len(b["body"]) + len(extra) <= 3000 else extra[:max(0, 3000 - len(b["body"]))])
    db.run("UPDATE dev_items SET reports=?, reporters=?, tickets=?, links=?, body=?, priority=?, public=?, "
           "owner=COALESCE(owner, ?) WHERE id=?", b["reports"] + a["reports"], json.dumps(reps), json.dumps(ticks),
           json.dumps(links), body, min(a["priority"], b["priority"]), int(bool(a["public"] or b["public"])),
           a["owner"], into)
    _log(into, f"{code(src)} merged in", by)
    set_status(src, "wontfix", by, MERGED.format(code=code(into)))
    db.run("UPDATE dev_items SET public=0, merged_into=? WHERE id=?", into, src)
    return None


def split(src: int, title: str, body: str, by: int | None):
    """One report held two bugs: a new item for the second one, with the same reporters, tickets and links."""
    a = get(src)
    if a is None:
        return None
    now = db.now()
    title = " ".join(title.split())[:120] or "Untitled"
    words = f"{title}\n{body}"
    iid = db.run("INSERT INTO dev_items(kind, title, body, priority, by_id, reporters, tickets, links, public, "
                 "created, updated, area, device, reports) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)", a["kind"], title,
                 body[:3000], a["priority"], by, a["reporters"], a["tickets"], a["links"], a["public"], now, now,
                 gw.area_of(words), gw.device_of(words) or a["device"], a["reports"])
    _log(iid, f"split off {code(src)}", by)
    _log(src, f"{code(iid)} split off", by)
    return get(iid)


def set_thread(item_id: int, thread_id: int) -> None:
    db.run("UPDATE dev_items SET thread_id=? WHERE id=?", thread_id, item_id)


def open_items() -> list:
    tables()
    return db.q("SELECT * FROM dev_items WHERE status IN ('new','planned','doing','ready') ORDER BY priority, id")


def queue(uid: int | None = None) -> list:
    """The bugs to fix, in the order to do them. For a developer: theirs first (Doing, then Planned), then the most
    urgent ones nobody has, the most reported first. Without one: every bug not yet Ready, the most urgent first."""
    items = [r for r in open_items() if r["kind"] in FIXABLE and r["status"] != "ready"]
    order = {"doing": 0, "planned": 1, "new": 2}
    if uid is None:
        return sorted(items, key=lambda r: (r["priority"], -r["reports"], r["id"]))
    mine = sorted((r for r in items if r["owner"] == uid),
                  key=lambda r: (order[r["status"]], r["priority"], -r["reports"], r["id"]))
    free = sorted((r for r in items if r["owner"] is None),
                  key=lambda r: (r["priority"], -r["reports"], order[r["status"]], r["id"]))
    return mine + free


def next_up(uid: int | None = None):
    """The bug to do next (None = nothing waits)."""
    q = queue(uid)
    return q[0] if q else None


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
    areas: dict[str, int] = {}
    for r in items:
        if r["kind"] in FIXABLE and r["status"] != "ready":
            a = area_of(r)
            areas[a] = areas.get(a, 0) + 1
    week = now - 7 * 86400
    shipped = db.one("SELECT COUNT(*) n FROM dev_items WHERE status='shipped' AND shipped_at>=? AND kind IN "
                     "('bug','purchase','exploit')", week)["n"]
    return {"counts": counts, "p1": p1, "ready": ready, "waiting": waiting, "nobody": nobody, "oldest": oldest,
            "questions": questions, "age_days": (now - oldest["created"]) / 86400 if oldest else 0,
            "areas": dict(sorted(areas.items(), key=lambda kv: (-kv[1], kv[0]))), "fixed_week": shipped,
            "bugs": sum(1 for r in items if r["kind"] in FIXABLE and r["status"] != "ready")}


def tester_text(r, limit: int = 700) -> str:
    """What a QA tester may read of an item: what goes wrong and the steps, never the code notes or the player."""
    out = []
    for ln in (r["body"] or "").splitlines():
        if ln.startswith(DEV_FROM):
            break
        if ln.startswith(DEV_LINES):
            continue
        out.append(ln)
    text = "\n".join(out).strip()
    return text if len(text) <= limit else text[:limit - 3].rsplit(" ", 1)[0] + "..."


def brief(r, qa_line: str = "") -> str:
    """One item as plain text, ready to paste to whoever fixes it."""
    head = [code(r["id"]), KINDS[r["kind"]], f"P{r['priority']}", area_of(r)]
    if r["device"]:
        head.append(r["device"])
    head.append(STATUSES[r["status"]])
    lines = [" · ".join(head), f"Title: {r['title']}", "", (r["body"] or "(no details)").replace("**", "")]
    if r["test"]:
        lines += ["", "How to test the fix:", r["test"]]
    facts = [f"Reports: {r['reports']}"]
    if jl(r["tickets"]):
        facts.append("Tickets: " + ", ".join(f"{t:04d}" for t in jl(r["tickets"])))
    if qa_line:
        facts.append(qa_line)
    lines += ["", " · ".join(facts)]
    if jl(r["links"]):
        lines.append("Links: " + " ".join(jl(r["links"])))
    return "\n".join(lines)


def worklist(items, qa_lines: dict | None = None) -> str:
    """Every open item as one text file: the bugs first, grouped by area with the most urgent on top, then the
    ideas, questions and notes (they wait until the bugs are done)."""
    bugs = [r for r in items if r["kind"] in FIXABLE]
    rest = [r for r in items if r["kind"] not in FIXABLE]
    groups: dict[str, list] = {}
    for r in bugs:
        groups.setdefault(area_of(r), []).append(r)

    def block(name: str, rows: list) -> list[str]:
        part = ["=" * 70, f"{name} ({len(rows)})", "=" * 70, ""]
        for r in sorted(rows, key=lambda r: (r["priority"], -r["reports"], r["id"])):
            part += [brief(r, (qa_lines or {}).get(r["id"], "")), "", "-" * 70, ""]
        return part

    out = [f"Airport Simulator: dev work list ({len(items)} open items)",
           f"{len(bugs)} bugs to fix first, {len(rest)} ideas and other items after them.", ""]
    for area in AREAS:
        if groups.get(area):
            out += block(area.upper(), groups[area])
    if rest:
        out += block("AFTER THE BUGS: IDEAS, QUESTIONS AND NOTES", rest)
    out += ["=" * 70, "WHEN ITEMS ARE FIXED", "=" * 70, "",
            "Write one line per fixed item, with how a tester checks it in the game:", "",
            "DEV-12 fixed. Test: spawn a 737 at La Palma, open the cargo door, press Close. It must close.", "",
            'Paste those lines into "Mark fixed" on the Dev Desk card. The items go to Ready for update and',
            "onto the QA test board, with the test steps, by themselves."]
    return "\n".join(out)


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
