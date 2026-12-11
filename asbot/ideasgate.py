"""#ideas is for ideas only (Kian, 2026-12-11): is a new post an idea, or a bug report in the wrong place?

Bug reports go in a ticket now: the staff member who takes the ticket sends it to the developers. So the bot reads
every new post in #ideas and sorts it. No AI and no API, plain word rules that are scored:

    judge(title, text) -> Verdict
        kind "bug"     it reports something broken: the author is sent to a ticket (cogs/ideasgate.py)
        kind "unsure"  both an idea and a problem are in it: the author is asked which one it is
        kind "idea"    it stays

How it reads a post, in short:
- what it ASKS for ("please add", "it would be cool", "I suggest", "an option to", "instead of") is the idea score;
- what it REPORTS is the bug score: the words bug / glitch / broken, "fix", "still here", something from the game
  that goes wrong (asbot/gamewords.py: "won't close", "stuck", "on top of the plane"), and the way a report is
  told ("I noticed", "when I", "sometimes", "my friend ...");
- a post that opens with a request is an idea that explains itself: the trouble it names counts for less
  ("add an option to unlock the AI vehicles, because the AI gets stuck" is an idea);
- the title counts more than the text, and "not really a bug" is believed.

The second half of this file is the bot's list of the posts it spoke up on (table ideas_gate):
    open     the bot's card is on the post and waits for the author
    kept     the author or a staff member said it is an idea
    moved    the author opened a ticket with it: the post is gone
    removed  a bug report nobody answered: the post is gone
    quiet    "idea or bug?" was not answered: the question left, the post stays
    gone     somebody deleted the post
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from . import db, gamewords as gw
from .core import cfg

BUG_AT = 5.0           # this much bug score, and ...
BUG_LEAD = 2.5         # ... this far above the idea score: a bug report
UNSURE_AT = 3.5        # this much bug score, and no clear request next to it: ask the author
ASKED = 4.0            # an idea score from here on is a clear request
TITLE = 1.6            # trouble named in the title counts this much more
SOFT = 0.4             # trouble named after a request, or as its reason, counts this much

_WHO = r"(?:you|u|ya|yall|y'all|we|i|the\s+devs?|devs?|developers?|dalz|kian)"
_DO = (r"(?:add|make|get|have|put|bring|give|create|do|change|remove|update|release|introduce|build|allow|let|"
       r"consider|implement|include)")
_ASK = (
    r"(?:"
    rf"(?:pl(?:ease|s|z)\s+)?(?:{_WHO}\s+)?add(?:ing|ed)?\b"
    rf"|(?:can|could|would|will|may|might)\s+{_WHO}\s+(?:guys\s+|all\s+)?(?:pl(?:ease|s|z)\s+)?(?:maybe\s+)?"
    rf"(?:also\s+)?(?:just\s+)?{_DO}"
    r"|pl(?:ease|s|z)\s+(?:make|bring|give|put|let|allow|change|remove|update|create|ban|consider|implement)"
    r"|make\s+it\s+(?:so|possible|that)|make\s+(?:the\s+|them\s+|npcs?\s+|their\s+|a\s+|an\s+)"
    r"|allow(?:ing)?\s+(?:the\s+)?(?:players?|pilots?|us|people|users|passengers?|ground\s+crew|everyone)"
    r"|let\s+(?:the\s+)?(?:players?|pilots?|us|people|users|passengers?|everyone)|give\s+(?:us|players|pilots)"
    r"|we\s+(?:would\s+)?(?:still\s+)?(?:really\s+)?need|i\s+(?:really\s+)?(?:want|wish|hope)"
    r"|i(?:'d|\s+would)\s+(?:like|love|prefer|rather)|would\s+(?:love|like|prefer)"
    r"|(?:an?|the|more|current)\s+options?|options?\s+(?:to|for|in|where)|ability\s+to|features?"
    r"|should\s+(?:add|have|be\s+able|make|let|allow|get|just|also|be\s+(?:added|despawned|removed|changed|able))"
    r"|(?:it\s+|this\s+|that\s+)?would\s+(?:be|make|add|help|attract|give|also)"
    r"|will\s+be\s+(?:a\s+)?(?:great|more|cool|nice)"
    r"|could\s+be\s+(?:cool|nice|better|great|fun)|i\s+suggest|suggest(?:ions?|ing|ed)?|ideas?|how\s+about|what\s+if"
    r"|why\s+not\s+(?:add|make|just)|instead(?:\s+of)?|rather\s+th[ae]n"
    r"|more\s+(?:realistic|immersive|fun|funner|playable|planes?|aircraft|airports?|liver(?:y|ies)|jobs?|vehicles?|"
    r"stuff|options?|maps?|distances?|graphics|variety|bag\w*|big|content)"
    r"|new\s+(?:planes?|aircraft|airports?|liver(?:y|ies)|maps?|vehicles?|jobs?|features?|roles?|islands?|update)"
    r"|(?:next|future|upcoming)\s+updates?|can\s+i\s+have|for\s+(?:the\s+)?future|in\s+my\s+opinion"
    r"|i\s+think\s+(?:it|a|an|the|we|you|that|bigger)"
    r"|(?:why\s+)?ca\s?n'?t\s+we\s+(?:have|get|just)|why\s+(?:is|are)\s+there\s+no"
    r"|(?:there\s+(?:is|are)\s+)?no\s+(?:current\s+)?(?:way|option|setting|button|feature)s?\s+(?:to|for)"
    r")")
_VERB = (r"(?:add|remove|make|allow|let|give|bring|change|improve|increase|decrease|reduce|create|implement|"
         r"introduce|build|rework|revamp|optimi[sz]e|buff|nerf|become|ban)")
ASK = re.compile(rf"\b{_ASK}\b", re.I)
LEAD = re.compile(      # the post opens by asking for something ("Add ...", "Please make ...", "Remove ...")
    rf"^\W*(?:(?:hi|hey|hello|yo|so|ok|okay|um+|devs?|dear\s+devs?)[\s,!.:]+)*(?:{_ASK}|{_VERB})\b", re.I)
SAYS = re.compile(r"\b(?:bugs?|bugged|buggy|glitch(?:es|ed|y|ing)?|broken|broke|errors?|exploits?|unplayable|"
                  r"dup(?:e|es|ed|ing)|infinite\s+(?:money|cash|coins|xp|miles))\b", re.I)
META = re.compile(r"\bbugs?[- ]?reports?\s+(?:channel|forum|tag|section|post)s?\b", re.I)     # about the server, not a bug
NOT_BUG = re.compile(r"\b(?:not\s+(?:really\s+|actually\s+|exactly\s+|even\s+)?an?\s+(?:bug|glitch|problem|issue)|"
                     r"is\s?n'?t\s+(?:really\s+)?an?\s+(?:bug|glitch)|no\s+bugs?)\b", re.I)
FIX = re.compile(r"\b(?:fix(?:ed|ing|es)?|still\s+(?:here|there|happen\w*|broken|bugged|not\s+fixed|exists?|a\s+thing)|"
                 r"not\s+fixed|un-?fixed)\b", re.I)
TROUBLE = re.compile(r"\b(?:issues?|problems?)\b", re.I)
STORY = re.compile(
    r"\b(?:i(?:'ve|\s+have)?\s+(?:just\s+)?(?:notic|found|saw|seen|experienc)\w*"
    r"|when(?:ever)?\s+(?:i|you|u|we|my|the|a|they)\b"
    r"|after\s+(?:i|you|turning|landing|take\s?off|a|the|that)\b|every\s?time|sometimes|randomly|suddenly"
    r"|out\s+of\s+nowhere|for\s+no\s+reason|happen(?:s|ed|ing)?"
    r"|my\s+(?:friend|brother|sister|plane|game|screen|character|flight)|it\s+says"
    r"|i\s+(?:flew|landed|parked|joined|spawned|tried|pressed|clicked|loaded|boarded|bought|was|got|fully|then)"
    r"|then\s+(?:i|it|the)|kept\s+\w+ing|why\s+(?:do|does|did|is|are|am|ca)\w*)\b", re.I)
SPLIT = re.compile(r"[.!?\n;:]+|,\s*|\s+(?:and|but|so|then|also)\s+", re.I)
REASON = re.compile(r"^\W*(?:because|bc|cuz|cause|coz|since|as|so\s+that|that\s+way)\b", re.I)
# a crash in the game's own story ("I crash into someone", "it says you crashed") is not the game crashing
PLAY_CRASH = re.compile(r"crash\w*\s+(?:into|in\s+to|onto|on\s+landing|landings?|physics|damage|animation|effects?)|"
                        r"(?:say(?:s|ing)?|said|shows?|telling)\s+(?:that\s+)?(?:u|you|i)\s+crash\w*|"
                        r"(?:planes?|aircraft|jets?|pilots?|players?|someone|people|they)\s+(?:just\s+)?crash(?:es|ed)?\b",
                        re.I)
LABEL = re.compile(r"^\W*(?:suggest(?:ions?|ing)?|ideas?|(?:feature\s+)?requests?)\s*[:\-\u2013]", re.I)   # "Idea: ..."
POINTS = {"crash": 4.0, "black": 4.0, "lost": 3.0, "freeze": 3.5, "stuck": 3.0, "notwork": 3.5, "missing": 2.5,
          "cant": 2.5, "place": 2.5, "lag": 1.5, "wrong": 1.5, "keeps": 2.0, "still": 1.5, "negverb": 2.0,
          "none": 2.5, "blocked": 2.5, "odd": 1.5, "meant": 1.5}
_MORE = (   # trouble the game's own word list (gamewords.py) does not name
    ("none", r"no\s+\w+(?:\s+\w+)?\s+(?:spawn|show|appear|load|board|arrive|come|work)\w*|\b0\s*/\s*0\b|"
             r"nothing\s+(?:spawn|show|load|work|happen)\w*"),
    ("blocked", r"block(?:s|ed|ing)?|in\s+the\s+way|ca\s?n'?t\s+get\s+(?:past|through|out|in)"),
    ("keeps", r"kept\s+(?:on\s+)?\w+ing|circling|in\s+circles|looping|spinning"),
    ("place", r"(?:walk|go|goes|going|went|run|runs|drive|drives|fly|flies|pass|passes|phase|phases|fall|falls)\w*\s+"
              r"(?:right\s+|straight\s+)?through|out\s+of\s+bounds|under\s+the\s+map"),
    ("odd", r"gaps?|holes?|see[- ]through|messed\s+up|weird(?:ly)?|wtf|(?:does\s?n'?t|does\s+not|do\s?n'?t)\s+look\s+right"),
    ("meant", r"(?:is|was)\s+(?:this|that|it)\s+(?:on\s+purpose|intended|intentional|normal|meant|supposed)|"
              r"on\s+purpose\s+or\s+not|intended\s+or\s+not"),
)
MORE = [(k, re.compile(rf"(?:^|\b)(?:{r})(?:\b|$)", re.I)) for k, r in _MORE]
WORDS = {"crash": "a crash", "black": "a blank screen", "lost": "something lost", "freeze": "a freeze",
         "stuck": "something stuck", "notwork": "something not working", "missing": "something missing",
         "cant": "something you can't do", "place": "something in the wrong place", "lag": "lag",
         "wrong": "something that looks wrong", "keeps": "something that keeps happening",
         "still": "something that should not be possible", "negverb": "something that does not happen",
         "none": "something that never comes", "blocked": "something in the way", "odd": "something that looks odd",
         "meant": "a doubt whether it is meant to be so"}


@dataclass
class Verdict:
    kind: str                       # bug / unsure / idea
    bug: float = 0.0
    idea: float = 0.0
    why: list[str] = field(default_factory=list)      # what it found, in plain words (for staff)

    def reason(self) -> str:
        return "; ".join(self.why[:4]) or "nothing in it sounds broken"


def _clean(text: str) -> str:
    text = re.sub(r"https?://\S+|<[@#:][^>]*>|[*_`~|>#]+", " ", text or "")
    return re.sub(r"^\s*\[[+-]?\d+\]\s*", "", text).strip()         # an old "[+4] title" vote number


def _trouble(piece: str) -> tuple[str, float] | None:
    """The most telling trouble in one clause: (kind, points)."""
    s = gw.symptom(piece)
    if s is not None and s.kind == "crash" and PLAY_CRASH.search(piece):
        s = None
    best = (s.kind, POINTS.get(s.kind, 1.5)) if s is not None else None
    for kind, rx in MORE:
        if rx.search(piece) and (best is None or POINTS[kind] > best[1]):
            best = (kind, POINTS[kind])
    return best


def _symptoms(text: str, soft: bool) -> tuple[float, list[str]]:
    """What goes wrong in a text, clause by clause. Each kind of trouble counts once. After a request, and in a
    clause that gives a reason ("because the AI gets stuck"), it counts for less."""
    got: dict[str, float] = {}
    asked = soft
    for piece in SPLIT.split(text):
        piece = piece or ""
        if not piece.strip():
            continue
        if ASK.search(piece):
            asked = True
        t = _trouble(piece)
        if t is None:
            continue
        kind, w = t
        if asked or REASON.search(piece):
            w *= SOFT
        got[kind] = max(got.get(kind, 0.0), w)
    return min(sum(got.values()), 6.0), sorted(got, key=lambda k: -got[k])


def judge(title: str, text: str = "") -> Verdict:
    """Is this post an idea, a bug report, or can't the words tell?"""
    title, text = _clean(title), _clean(text)
    if text.lower() == title.lower():
        text = ""                                   # a post that only repeats its title
    both = f"{title}. {text}"
    why: list[str] = []
    # ---- what it asks for
    idea = 0.0
    t_lead, b_lead = bool(LEAD.search(title)), bool(LEAD.search(text))
    lead = t_lead or b_lead
    if t_lead or ASK.search(title):
        idea += 4.0
    idea += 2.5 * min(len(ASK.findall(text)), 2)
    if lead:
        idea += 1.5
    # ---- what it reports
    bug, hard = 0.0, False
    said_no = bool(NOT_BUG.search(both))
    t_soft = t_lead and not LABEL.match(title)       # "Add a way to fix broken engines": the title is a request,
    tw = SOFT if t_soft else 1.0                     # but "Suggestion: fix the lights" still says fix
    says_t = SAYS.search(META.sub(" ", title))
    says_b = SAYS.search(META.sub(" ", text))
    if says_t and not said_no:
        bug += 5.0 * tw
        hard = hard or not t_soft
        why.append(f'the title says "{says_t.group(0).lower()}"')
    elif says_b and not said_no:
        bug += 3.5 * (SOFT if lead else 1.0)
        hard = hard or not lead
        why.append(f'it says "{says_b.group(0).lower()}"')
    if FIX.search(title):
        bug += 5.0 * tw
        hard = hard or not t_soft
        why.append(f'the title says "{FIX.search(title).group(0).lower()}"')
    elif FIX.search(text):
        bug += 4.5 * (SOFT if lead else 1.0)
        hard = hard or not lead
        why.append(f'it says "{FIX.search(text).group(0).lower()}"')
    if TROUBLE.search(title):
        bug += 2.0 * tw
        hard = hard or not t_soft
    elif TROUBLE.search(text):
        bug += 1.5
    t_pts, t_kinds = _symptoms(LABEL.sub("", title), t_soft)
    b_pts, b_kinds = _symptoms(text, lead)
    bug += t_pts * TITLE + b_pts
    hard = hard or (bool(t_kinds) and not t_soft)
    kinds = list(dict.fromkeys(t_kinds + b_kinds))
    for k in kinds[:2]:
        why.append(f"it tells of {WORDS.get(k, 'a problem')}")
    story = bool(STORY.search(text))
    if story:
        bug += 1.0 if lead else 2.0
        why.append("it tells what happened")
    elif STORY.search(title):
        bug += 1.0
    if kinds or says_t or says_b or FIX.search(both):
        named = [h for h in gw.things(both) if not h.thing.generic]
        if named:
            bug += 1.0                               # something from the game is named with the trouble
        if gw.device_of(both) or gw.place_of(both) or gw.aircraft_of(both):
            bug += 0.5                               # where it happens, or on what: the way a report is told
    if said_no:
        bug *= 0.3
    # ---- the verdict
    proof = hard or (len(b_kinds) >= 2 and story and not lead)
    if proof and bug >= BUG_AT and bug - idea >= BUG_LEAD:
        kind = "bug"
    elif bug >= UNSURE_AT and bug > idea - 1.0 and (hard or idea < ASKED):
        kind = "unsure"
    else:
        kind = "idea"
    if idea and kind != "idea":
        why.append("it also asks for something")
    return Verdict(kind, round(bug, 1), round(idea, 1), why)


# ---------- the posts the bot spoke up on ----------
SCHEMA = """
CREATE TABLE IF NOT EXISTS ideas_gate (thread_id INTEGER PRIMARY KEY, author_id INTEGER, verdict TEXT NOT NULL,
    state TEXT NOT NULL DEFAULT 'open', card_id INTEGER, until REAL NOT NULL, title TEXT NOT NULL DEFAULT '',
    text TEXT NOT NULL DEFAULT '', why TEXT NOT NULL DEFAULT '', note TEXT NOT NULL DEFAULT '',
    created REAL NOT NULL, done REAL);
"""
DEFAULTS = {"enabled": True, "remove_after_hours": 24, "ask_hours": 24}
FORM = 1500            # characters the ticket form takes


def tables() -> None:
    db.conn().executescript(SCHEMA)


def settings() -> dict:
    return {**DEFAULTS, **(cfg().get("ideas_gate") or {})}


def get(thread_id: int):
    return db.one("SELECT * FROM ideas_gate WHERE thread_id=?", thread_id)


def flag(thread_id: int, author_id: int | None, verdict: str, title: str, text: str, why: str, now: float):
    """The bot speaks up on this post. A bug report gets a time to go by, a question a time to leave by."""
    st = settings()
    hours = st["remove_after_hours"] if verdict == "bug" else st["ask_hours"]
    db.run("INSERT OR REPLACE INTO ideas_gate(thread_id, author_id, verdict, state, until, title, text, why, created) "
           "VALUES(?, ?, ?, 'open', ?, ?, ?, ?, ?)", thread_id, author_id, verdict, now + float(hours) * 3600,
           (title or "")[:200], (text or "")[:4000], (why or "")[:400], now)
    return get(thread_id)


def set_card(thread_id: int, card_id: int | None) -> None:
    db.run("UPDATE ideas_gate SET card_id=? WHERE thread_id=?", card_id, thread_id)


def close(thread_id: int, state: str, note: str = "", now: float | None = None) -> bool:
    """An open entry is settled. False when it was settled before (two presses, a press and the timer)."""
    r = get(thread_id)
    if r is None or r["state"] != "open":
        return False
    db.run("UPDATE ideas_gate SET state=?, note=?, done=? WHERE thread_id=?", state, note[:200],
           db.now() if now is None else now, thread_id)
    return True


def due(now: float) -> list:
    return db.q("SELECT * FROM ideas_gate WHERE state='open' AND until<=? ORDER BY until", now)


def fill(title: str, text: str) -> str:
    """What the ticket form starts with: the member's own words, title first."""
    title, text = (title or "").strip(), (text or "").strip()
    if not text or text.lower() == title.lower():
        return title[:FORM]
    if text.lower().startswith(title.lower()) or not title:
        return text[:FORM]
    return f"{title}\n{text}"[:FORM]


def quote(text: str, n: int = 300) -> str:
    """A member's words as a short quote for a log line or a DM."""
    text = " ".join((text or "").split())
    return (text[: n - 1] + "…") if len(text) > n else text
