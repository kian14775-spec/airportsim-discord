"""The staff handbook: short pages in books (config/handbook.yaml, re-read when it changes) and the grey "?" texts.
A book is who a page is for: everyone, one department, Seniors, Heads, liveries. cogs/hqguide.py shows it.
Search = the Help Center's word matcher (stems + synonyms) scored per part of a page, no AI, no API."""
from __future__ import annotations

import math

import yaml

from . import helpcenter as hc
from .paths import ROOT

PATH = ROOT / "config" / "handbook.yaml"
_cache: tuple[float, dict] | None = None


def data() -> dict:
    global _cache
    m = PATH.stat().st_mtime
    if _cache is None or _cache[0] != m:
        with open(PATH, encoding="utf-8") as f:
            _cache = (m, yaml.safe_load(f) or {})
    return _cache[1]


def books() -> dict[str, dict]:
    """key -> {title}, in reading order."""
    return dict(data().get("books") or {})


def chapters() -> list[dict]:
    """Every page. "Our promises" shows the Staff Agreement itself, so there is only one copy of it."""
    out = []
    for c in data().get("chapters") or []:
        if c.get("from") == "agreement":
            from . import hqguide
            c = {**c, "sections": (hqguide.data().get("agreement") or {}).get("sections") or []}
        out.append(c)
    return out


def of_book(book: str) -> list[int]:
    """The pages of one book (their place in the handbook)."""
    return [i for i, c in enumerate(chapters()) if c.get("book") == book]


def index(key: str) -> int | None:
    return next((i for i, c in enumerate(chapters()) if c["key"] == key), None)


def chapter(key: str) -> dict | None:
    i = index(key)
    return chapters()[i] if i is not None else None


def help_text(topic: str) -> str | None:
    return (data().get("help") or {}).get(topic)


# what people type -> the word on the page
SAY = {"stop being staff": "leaving", "quit": "leaving", "resign": "leaving", "step down": "leaving",
       "leave the team": "leaving", "leave staff": "leaving", "want to leave": "leaving",
       "holiday": "time off away", "vacation": "time off away", "leave": "time off away", "break": "time off away", "exam": "time off away",
       "exams": "time off away", "sick": "time off away",
       "promoted": "moving up", "promotion": "moving up", "rank up": "moving up", "boss": "head", "manager": "head",
       "inactive": "missed", "fired": "out", "kicked": "out", "danger": "emergency", "hurt themselves": "emergency",
       "rejected": "came back", "refused": "came back", "sent back": "came back", "password": "passwords",
       "refund": "purchase", "gamepass": "purchase", "changelog": "patch notes", "tiktok": "clip",
       "youtube": "creator", "youtuber": "creator", "exploit": "cheat", "exploiter": "cheat", "hacker": "cheat", "cheater": "cheat",
       "scam": "report player", "scammer": "report player", "ban": "bans", "rude": "angry", "mean": "angry",
       "what do i do": "press start button", "what to do": "press start button", "how does this work": "how it works", "new here": "how it works"}
# words that say nothing about what somebody looks for
FILLER = {hc._stem(w) for w in ("want", "take", "somebody", "someone", "something", "get", "make", "need", "gone", "know", "tell",
                                "go", "thing", "really", "please", "my", "me")}


def _q(text: str) -> set[str]:
    low = " " + "".join(ch if ch.isalnum() or ch == "'" else " " for ch in text.lower()) + " "
    low = " ".join(low.split()).join("  ")
    for a, b in SAY.items():
        low = low.replace(f" {a} ", f" {b} ")
    found = _words(low)
    return found - FILLER or found


def _words(text: str) -> set[str]:
    """The Help Center's stems, stemmed once more so "warnings" and "warning" meet."""
    return {hc._stem(w) for w in hc.content(text)}


def _sections() -> list[tuple[str, int, set, set, set]]:
    out = []
    for c in chapters():
        title = _words(c["title"] + " " + c.get("what", ""))
        for i, (head, body) in enumerate(c.get("sections") or []):
            out.append((c["key"], i, _words(head + " " + body), _words(head), title))
    return out


def search(query: str, limit: int = 3) -> list[tuple[str, int, float]]:
    """Best (page key, part, score) for a question. Rare words weigh more (a word on every page, like "staff", barely
    counts); words in a heading or a page title count extra."""
    q = _q(query)
    if not q:
        return []
    secs = _sections()
    n = len(secs)
    idf = {w: math.log((n + 1) / (1 + sum(1 for s in secs if w in s[2] or w in s[4]))) + 0.1 for w in q}
    out = []
    for key, i, words, head, title in secs:
        hit = (sum(idf[w] for w in q & words) + 0.6 * sum(idf[w] for w in q & head)
               + (0.6 if i else 1.2) * sum(idf[w] for w in q & title))       # the page called that: its first part
        if hit:
            out.append((key, i, hit))
    return sorted(out, key=lambda x: -x[2])[:limit]
