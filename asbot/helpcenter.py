"""Help Center: the fix before the ticket (#support, step 4c).

A member picks a topic, then their problem from a short list, and gets the answer straight away (That fixed it /
Still not working). Typed problems ("My problem isn't listed") are matched against each answer's example
sentences: "Is it one of these?" shows only when the match is clear, otherwise the ticket just opens.

Answers live in config/help_center.yaml, written from the live game's code (docs/revamp/help_center_facts.md).
Matching is plain Python (no AI, nothing paid): stemmed words weighted by how rare they are, 2-word phrases,
`must` word groups and `never` words. Every answer counts shown / fixed / still broken; one that keeps failing
pauses itself and Support leads get a card.
"""
from __future__ import annotations

import difflib
import math
import re

import yaml

from . import db, faq
from .core import ROOT, cfg

PATH = ROOT / "config" / "help_center.yaml"
WORD = re.compile(r"[a-z0-9]+")
STOP = set("""a an the i im i'm me my mine we us our you your u it its is are was were be been am to of in on at for
with and or but so do does did dont doesnt didnt cant wont isnt not no t s can could would will should how what
why when where who this that these those there here just get got have has had any some all now then if from up
out into about pls please plz help hi hello hey ok okay also still really very too like""".split())
# phrases joined into one word first, then single-word synonyms
PHRASES = [("push back", "pushback"), ("check in", "checkin"), ("check-in", "checkin"), ("game pass", "gamepass"),
           ("vip server", "private server"), ("private servers", "private server"), ("paint job", "livery"),
           ("air plane", "plane"), ("black screen", "blackscreen"), ("la palma", "lapalma")]
SYNONYM = {"aircraft": "plane", "airplane": "plane", "aeroplane": "plane", "jet": "plane", "planes": "plane",
           "cash": "money", "coins": "money", "coin": "money", "skin": "livery", "skins": "livery",
           "liveries": "livery", "xbox": "controller", "playstation": "controller", "ps4": "controller",
           "ps5": "controller", "gamepad": "controller", "pad": "controller", "phone": "mobile", "ipad": "mobile",
           "tablet": "mobile", "touch": "mobile", "laggy": "lag", "lagging": "lag", "fps": "lag", "flew": "fly",
           "flying": "fly", "flight": "fly", "flights": "fly", "bought": "buy", "purchased": "buy",
           "purchase": "buy", "pass": "gamepass", "gp": "gamepass", "glitch": "bug", "glitched": "bug",
           "bugged": "bug", "denied": "deny", "declined": "deny", "rejected": "deny", "accepted": "approve",
           "approved": "approve", "mod": "staff", "moderator": "staff", "hacker": "exploiter", "hacking": "exploiter",
           "exploiting": "exploiter", "exploit": "exploiter", "banned": "ban", "unban": "ban", "role": "job",
           "pending": "waiting", "wait": "waiting"}


def _stem(w: str) -> str:
    w = SYNONYM.get(w, w)
    if len(w) > 5 and w.endswith("ing"):
        w = w[:-3]
    elif len(w) > 4 and w.endswith("ed") and not w.endswith("eed"):
        w = w[:-2]
    if len(w) > 4 and w.endswith("ies"):
        w = w[:-3] + "y"
    elif len(w) > 3 and w.endswith("s") and not w.endswith("ss"):
        w = w[:-1]
    return SYNONYM.get(w, w)


def _norm(text: str) -> str:
    low = " " + re.sub(r"\s+", " ", (text or "").lower().replace("’", "'").replace("'", "")) + " "
    for a, b in PHRASES:
        low = low.replace(f" {a} ", f" {b} ").replace(f" {a}s ", f" {b} ")
    return low


def words(text: str) -> list[str]:
    """Every stemmed word, stopwords included (for must / never)."""
    return [_stem(w) for w in WORD.findall(_norm(text))]


def content(text: str) -> list[str]:
    """Stemmed words that carry meaning, in order."""
    return [w for w in (_stem(x) for x in WORD.findall(_norm(text)) if x not in STOP) if w and w not in STOP]


# ---------- the library ----------
_cache: dict = {}


def load() -> dict:
    """help_center.yaml and the saved answers, re-read when one of them changes (no restart needed after an edit)."""
    made_of = (PATH.stat().st_mtime, faq.version)
    if _cache.get("made_of") != made_of:
        with open(PATH, encoding="utf-8") as f:
            data = yaml.safe_load(f)
        for r in faq.for_players():                  # what helped one player helps the next one
            if r["topic"] in data["topics"]:
                data["answers"].append({"id": f"s{r['id']}", "title": r["title"], "text": r["answer"], "examples": []})
                data["topics"][r["topic"]].append(f"s{r['id']}")
        better = db.kv_get("hc_text") or {}          # what Support changed and a Senior signed (set_text)
        for a in data["answers"]:
            a["text"] = better.get(a["id"], a["text"]) if "text" in a else better.get(a["id"], "")
        data["by_id"] = {a["id"]: a for a in data["answers"]}
        _cache.clear()
        _cache.update(made_of=made_of, data=data, index=_build_index(data))
    return _cache["data"]


def set_text(aid: str, text: str, by: int) -> bool:
    """A better text for one answer, signed by a Senior. Players see it at once, also after a restart."""
    if get(aid) is None or not text.strip():
        return False
    if faq.own_id(aid) is not None:
        faq.update(faq.own_id(aid), answer=text[:1800])
    else:
        db.kv_set("hc_text", {**(db.kv_get("hc_text") or {}), aid: text.strip()[:1800]})
    _cache.clear()
    resume = globals().get("unpause")
    if resume:
        resume(aid)
    return True


def settings() -> dict:
    return {"threshold": 0.5, "lead": 0.15, "pause_after": 20, "pause_below": 0.4, "pending_minutes": 30,
            **(load().get("settings") or {})}


def enabled() -> bool:
    return bool((cfg().get("support") or {}).get("help_center"))


def get(aid: str) -> dict | None:
    return load()["by_id"].get(aid)


def topic_ids(topic: str) -> list[str]:
    """The list a member sees for a topic: answers that exist and aren't paused."""
    by_id = load()["by_id"]
    return [a for a in (load().get("topics") or {}).get(topic, []) if a in by_id and not paused(a)][:24]


def places() -> list[tuple[str, str]]:
    """Where an answer can be: (key, name) of every topic in the Help Center."""
    have = load().get("topics") or {}
    return [(t["key"], t["label"]) for t in cfg()["support"]["topics"] if t["key"] in have]


def place(topic: str) -> str:
    return dict(places()).get(topic, "Game help")


def guess_topic(text: str) -> str:
    """Where players would look for this: next to the answer that fits best."""
    found = ranked(text)[:1]
    for key, ids in (load().get("topics") or {}).items():
        if found and found[0][0] in ids:
            return key
    return "help"


def has_topic(topic: str) -> bool:
    return bool(topic_ids(topic))


def render(text: str, guild=None) -> str:
    """{#key} -> a link to that channel in the main server (or #key when it can't be found)."""
    def ch(m):
        key = m.group(1)
        if guild is not None:
            from .core import channel
            c = channel(guild, key)
            if c is not None:
                return c.mention
        return "#" + {"feedback": "ideas"}.get(key, key)
    return re.sub(r"\{#([a-z_]+)\}", ch, text).strip()


# ---------- matching ----------
def _bigrams(ws: list[str]) -> set[tuple[str, str]]:
    return set(zip(ws, ws[1:]))


def _build_index(data: dict) -> dict:
    docs = {}
    for a in data["answers"]:
        exs = [content(e) for e in a.get("examples") or []] + [content(a["title"])]
        docs[a["id"]] = [(set(e), _bigrams(e)) for e in exs if e]
    df: dict[str, int] = {}
    for exs in docs.values():
        for w in set().union(*(e for e, _ in exs)) if exs else ():
            df[w] = df.get(w, 0) + 1
    n = max(1, len(docs))
    idf = {w: math.log(1 + n / c) for w, c in df.items()}
    return {"docs": docs, "idf": idf, "vocab": sorted(df), "rare": math.log(1 + n)}


def _fix_typos(ws: list[str], index: dict) -> list[str]:
    """'templete' -> 'template', 'livry' -> 'livery' (only words the library knows)."""
    vocab = index["vocab"]
    out = []
    for w in ws:
        if w in index["idf"] or len(w) < 5:
            out.append(w)
            continue
        close = difflib.get_close_matches(w, vocab, n=1, cutoff=0.84)
        out.append(close[0] if close else w)
    return out


def _allowed(a: dict, all_words: set[str], low: str) -> bool:
    for group in a.get("must") or []:
        if not any((" " in str(g) and f" {g} " in low) or _stem(str(g).lower()) in all_words for g in group):
            return False
    for bad in a.get("never") or []:
        if (" " in str(bad) and f" {bad} " in low) or _stem(str(bad).lower()) in all_words:
            return False
    return True


def score(text: str, aid: str) -> float:
    load()
    index = _cache["index"]
    a = get(aid)
    q = _fix_typos(content(text), index)
    if not a or not q:
        return 0.0
    low = _norm(text)
    if not _allowed(a, set(words(text)) | set(q), low):
        return 0.0
    idf, rare = index["idf"], index["rare"]
    qs, qb = set(q), _bigrams(q)
    q_weight = sum(idf.get(w, rare) for w in qs)
    best = 0.0
    for ex, exb in index["docs"].get(aid, []):
        shared = sum(idf.get(w, rare) for w in qs & ex)
        if not shared:
            continue
        ex_weight = sum(idf.get(w, rare) for w in ex)
        cover = shared / ex_weight                    # how much of the example the member said
        dice = 2 * shared / (ex_weight + q_weight)    # ...without drowning in a long message
        phrase = 0.15 * len(qb & exb)                 # "private server", "livery template" in that order
        best = max(best, 0.6 * cover + 0.4 * dice + phrase)
    return round(min(best, 1.5), 3)


def ranked(text: str, topic: str | None = None, skip=()) -> list[tuple[str, float]]:
    """Every answer that fits, best first. `topic` puts that topic's answers first on a near tie."""
    ids = [a["id"] for a in load()["answers"] if a["id"] not in skip and not paused(a["id"])]
    mine = set(topic_ids(topic)) if topic else set()
    out = [(aid, score(text, aid) + (0.02 if aid in mine else 0)) for aid in ids]
    return sorted([x for x in out if x[1] > 0], key=lambda x: -x[1])


def suggest(text: str, topic: str | None = None, skip=()) -> list[str]:
    """Up to 3 answers for "Is it one of these?": only above the threshold, and only ones close to the best."""
    st = settings()
    found = ranked(text, topic, skip)
    if not found or found[0][1] < st["threshold"]:
        return []
    top = found[0][1]
    return [aid for aid, s in found[:3] if s >= st["threshold"] and s >= top * 0.75]


def best(text: str, topic: str | None = None, skip=()) -> str | None:
    """The one answer, but only when it clearly leads (used where only one answer can be shown)."""
    st = settings()
    found = ranked(text, topic, skip)
    if not found or found[0][1] < st["threshold"]:
        return None
    if len(found) > 1 and found[0][1] - found[1][1] < st["lead"]:
        return None
    return found[0][0]


REQUEST = re.compile(
    r"\b(?:can|could|will|would|pls|plz|please)\s+(?:you|u|ya|yall|the\s+devs?|devs?|dalz)\s+(?:please\s+|pls\s+)?"
    r"(?:add|make|put|bring|create|release|give\s+us|update|change|remove|introduce)\b"
    r"|\b(?:please|pls|plz)\s+(?:add|make|bring\s+back|put)\b"
    r"|\b(?:you\s+should|u\s+should|devs?\s+should|they\s+should)\s+(?:add|make|bring|put)\b"
    r"|\b(?:suggestion|i\s+suggest|feature\s+request)\b"
    r"|^\s*add\s+(?:a|an|more|the|new)\b", re.IGNORECASE)


def is_request(text: str) -> bool:
    """'can you add a 747' / 'please make a new airport' = an idea for the game, not a support problem."""
    return bool(text and REQUEST.search(text))


# ---------- what members say about each answer ----------
def stats(aid: str) -> dict:
    return {"shown": 0, "fixed": 0, "broken": 0, **(db.kv_get(f"hc_stats:{aid}") or {})}


def paused(aid: str) -> bool:
    return bool(db.kv_get(f"hc_paused:{aid}"))


def note(aid: str, what: str) -> bool:
    """Count shown / fixed / broken. True = this answer just paused itself (too many 'still not working')."""
    if not get(aid) or what not in ("shown", "fixed", "broken"):
        return False
    s = stats(aid)
    s[what] += 1
    db.kv_set(f"hc_stats:{aid}", s)
    if what == "shown" or paused(aid):
        return False
    st = settings()
    rated = s["fixed"] + s["broken"]
    if rated >= st["pause_after"] and s["fixed"] / rated < st["pause_below"]:
        db.kv_set(f"hc_paused:{aid}", db.now())
        return True
    return False


def unpause(aid: str) -> None:
    """Back in the lists with a clean count, so it gets a fair new try."""
    db.run("DELETE FROM kv WHERE key IN (?, ?)", f"hc_paused:{aid}", f"hc_stats:{aid}")


# ---------- a typed problem waiting for "None of these" ----------
def hold(user_id: int, **data) -> None:
    db.kv_set(f"hc_pending:{user_id}", {**data, "at": db.now()})


def held(user_id: int) -> dict | None:
    d = db.kv_get(f"hc_pending:{user_id}")
    if not d or db.now() - d.get("at", 0) > settings()["pending_minutes"] * 60:
        return None
    return d


def drop(user_id: int) -> None:
    db.run("DELETE FROM kv WHERE key=?", f"hc_pending:{user_id}")
