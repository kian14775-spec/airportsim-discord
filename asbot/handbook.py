"""Staff HQ v3 handbook: chapters + the grey "?" texts, from config/handbook.yaml (re-read when it changes).
Search = the Help Center's word matcher (stems + synonyms) scored per section, no AI, no API."""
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


def chapters() -> list[dict]:
    return list(data().get("chapters") or [])


def index(key: str) -> int | None:
    return next((i for i, c in enumerate(chapters()) if c["key"] == key), None)


def chapter(key: str) -> dict | None:
    i = index(key)
    return chapters()[i] if i is not None else None


def help_text(topic: str) -> str | None:
    return (data().get("help") or {}).get(topic)


# everyday words -> the words the handbook uses
SAY = {"who is my": "report to", "quit": "resign", "stop being staff": "resign", "step down": "resign", "boss": "manager",
       "holiday": "leave", "vacation": "leave", "exam": "leave", "break": "leave", "away": "leave",
       "promoted": "promotion", "rank up": "promotion", "inactive": "quiet", "fired": "removal",
       "clock in": "sign on", "clock out": "sign off", "shift": "sign on"}


def _q(text: str) -> set[str]:
    low = f" {text.lower()} "
    for a, b in SAY.items():
        low = low.replace(f" {a} ", f" {b} ")
    return _words(low)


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
    """Best (chapter key, section index, score) for a question. Rare words weigh more (a word in every chapter,
    like "staff", barely counts); words in a heading or chapter title count extra."""
    q = _q(query)
    if not q:
        return []
    secs = _sections()
    n = len(secs)
    idf = {w: math.log((n + 1) / (1 + sum(1 for s in secs if w in s[2] or w in s[4]))) + 0.1 for w in q}
    out = []
    for key, i, words, head, title in secs:
        hit = sum(idf[w] for w in q & words) + 0.6 * sum(idf[w] for w in q & head) + 0.6 * sum(idf[w] for w in q & title)
        if hit:
            out.append((key, i, hit))
    return sorted(out, key=lambda x: -x[2])[:limit]
