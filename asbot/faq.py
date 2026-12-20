"""Saved answers: what helped one player, written down for everybody (the forms are in cogs/answers.py).

An answer with a topic is in the Help Center: players find it in the list of that topic, or when they type their problem
(helpcenter.load puts it next to the built-in ones, as s<number>). Answers from before 2026-12-20 have no topic: only staff
see those, as a one-click answer on a ticket, until somebody gives them one. Matching on a ticket is plain Python (no AI,
nothing paid): a few words count, small typos still match, and the answer with the most hits wins.
"""
from __future__ import annotations

import difflib
import re
import sqlite3

from . import db
from .core import cfg

db.conn().executescript("""
CREATE TABLE IF NOT EXISTS faq (id INTEGER PRIMARY KEY AUTOINCREMENT, keywords TEXT NOT NULL, answer TEXT NOT NULL,
    added_by INTEGER, created REAL NOT NULL, hits INTEGER NOT NULL DEFAULT 0, title TEXT, topic TEXT);
""")
for _col in ("title TEXT", "topic TEXT"):             # (a database from before they existed)
    try:
        db.conn().execute(f"ALTER TABLE faq ADD COLUMN {_col}")
    except sqlite3.OperationalError:
        pass

version = 0                    # goes up with every change: the Help Center reads its answers again
WORD = re.compile(r"[a-z0-9']+")
STOPWORDS = {"the", "and", "you", "your", "for", "this", "that", "with", "have", "please", "just", "then", "can",
             "will", "again", "game", "there", "they", "what", "when", "it's", "from", "into", "also", "help",
             "need", "doesn't", "dont", "don't", "cant", "can't", "how", "why", "does", "know", "want", "like"}


def guess_keywords(src: str) -> str:
    """A few words from the player's problem, for finding this answer again."""
    seen = []
    for w in WORD.findall(src.lower()):
        if len(w) > 3 and w not in STOPWORDS and w not in seen:
            seen.append(w)
    return ", ".join(seen[:4])


def entries() -> list[dict]:
    built_in = [{"id": f"b{i}", "keywords": [k.lower() for k in a["keywords"]], "answer": a["answer"], "hits": 0}
                for i, a in enumerate(cfg()["support"]["answers"])]
    saved = [{"id": r["id"], "keywords": [k.strip().lower() for k in r["keywords"].split(",") if k.strip()],
              "answer": r["answer"], "hits": r["hits"]}
             for r in db.q("SELECT * FROM faq ORDER BY id")]
    return saved + built_in   # staff answers first: they're the most specific


def _stem(w: str) -> str:
    """liveries -> livery, planes -> plane, servers -> server (good enough for trigger words)."""
    if len(w) > 4 and w.endswith("ies"):
        return w[:-3] + "y"
    if len(w) > 3 and w.endswith("s") and not w.endswith("ss"):
        return w[:-1]
    return w


stem = _stem


def _hit(keyword: str, low: str, words: list[str]) -> bool:
    if keyword in low:
        return True
    if " " in keyword:
        return False
    k = _stem(keyword)
    if any(_stem(w) == k for w in words):
        return True
    if len(k) < 5:
        return False
    # one long keyword word: small typos still match ("livry", "templete")
    return any(abs(len(w) - len(k)) <= 2 and difflib.SequenceMatcher(None, _stem(w), k).ratio() >= 0.84
               for w in words)


def ranked(text: str, skip: set | None = None) -> list[dict]:
    """Answers that match `text`, best first (ids in `skip` are left out)."""
    low = text.lower()
    words = WORD.findall(low)
    out = []
    for e in entries():
        if skip and e["id"] in skip:
            continue
        n = sum(1 for k in e["keywords"] if k and _hit(k, low, words))
        if n:
            out.append((n, e))
    out.sort(key=lambda x: -x[0])   # stable sort: staff answers stay ahead on a tie
    return [e for _, e in out]


def match(text: str, skip: set | None = None) -> dict | None:
    found = ranked(text, skip)
    return found[0] if found else None


def label(entry: dict) -> str:
    """Short name for staff: '4: livery, template', or only the words of a built-in one."""
    kw = ", ".join(entry["keywords"][:3])
    return f"{entry['id']}: {kw}" if isinstance(entry["id"], int) else kw


def own_id(aid: str) -> int | None:
    """"s12" in the Help Center -> saved answer 12. None = one of the built-in ones."""
    m = re.fullmatch(r"s(\d+)", str(aid))
    return int(m[1]) if m else None


def counted(entry: dict | None) -> None:
    if entry and isinstance(entry.get("id"), int):
        db.run("UPDATE faq SET hits = hits + 1 WHERE id=?", entry["id"])


def add(title: str, answer: str, by: int, topic: str) -> int:
    """A new answer. With this it is in the Help Center, so a second person said yes before."""
    global version
    version += 1
    title = " ".join(title.split())[:90]
    return db.run("INSERT INTO faq(keywords, answer, added_by, created, title, topic) VALUES(?,?,?,?,?,?)",
                  guess_keywords(title) or title.lower(), answer.strip(), by, db.now(), title, topic)


def update(fid: int, *, title: str = "", answer: str = "", topic: str = "") -> None:
    """Change what is given, the rest stays."""
    global version
    version += 1
    title = " ".join(title.split())[:90]
    if title:
        db.run("UPDATE faq SET title=?, keywords=? WHERE id=?", title, guess_keywords(title) or title.lower(), fid)
    if answer.strip():
        db.run("UPDATE faq SET answer=? WHERE id=?", answer.strip(), fid)
    if topic:
        db.run("UPDATE faq SET topic=? WHERE id=?", topic, fid)


def get(fid: int):
    return db.one("SELECT * FROM faq WHERE id=?", fid)


def remove(fid: int) -> None:
    global version
    version += 1
    db.run("DELETE FROM faq WHERE id=?", fid)


def for_players() -> list:
    """The ones in the Help Center, the newest first."""
    return db.q("SELECT * FROM faq WHERE topic IS NOT NULL AND title IS NOT NULL ORDER BY id DESC")


def name(r) -> str:
    """What staff see in a list: the problem, or a few words of an old one."""
    return r["title"] or r["keywords"]


# ---------- rough notes -> a full answer (no AI) ----------
def _sentence(s: str) -> str:
    s = s.strip(" .-•*\t")
    if not s:
        return ""
    s = s[0].upper() + s[1:]
    return s if s[-1] in ".!?" else s + "."


def write_answer(notes: str) -> str:
    """Turn notes like "rejoin, try another server, still broken = send a screenshot" into a
    friendly answer: one step -> one sentence, several -> numbered steps. Whoever wrote real sentences keeps their words."""
    notes = notes.strip()
    if not notes:
        return ""
    if re.search(r"[.!?][*_)\"]*\s+\S", notes) or re.search(r"^\s*(?:[-*•]|\d+[.)])\s", notes, re.M) \
            or (notes[0].isupper() and notes[-1] in ".!?"):
        return notes
    parts = [p.strip() for p in re.split(r"\n|;|,(?![^()]*\))| then | and then ", notes)]
    steps = [s for s in (_sentence(p) for p in parts) if s]
    if len(steps) == 1:
        return f"Try this: {steps[0]}"
    return "Try these steps:\n" + "\n".join(f"{i}. {s}" for i, s in enumerate(steps, 1))
