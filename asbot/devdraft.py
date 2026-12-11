"""Send to devs: the bot writes the dev report from what the player wrote (Staff HQ v3, plan section 9).
Plain rules over the words, no AI, no API, free.

v2 (2026-12-11, Kian: "it gives inaccurate titles and just randomly pulls it out of the text"): the title is no
longer a sentence copied from the ticket. The bot finds every problem in the text (a thing in the game + what goes
wrong with it, asbot/gamewords.py) and writes the title from those parts:

    "press on the gpu it does not work and also placing and removing chocks"  -> Ground power and chocks don't work
    "its not letting me stow the ground power and remove the chocks, on ipad" -> Can't stow ground power and remove
                                                                                 chocks (mobile)
    "open the cargo door it wont close" (A320, La Palma)                      -> Cargo door won't close (A320, La Palma)
    four problems in one ticket                                               -> Passengers don't load (+3 more), and
                                                                                 the report lists all four

    draft(text, roblox=None) -> Draft      title, kind, area, device, place, aircraft, problems, steps, expected,
                                           tried, proof links, priority guess, a similar open dev item
    Draft.report() -> str                  a short text version
    Draft.body(...) -> str                 the dev item, one fact per line"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from . import devboard as dv, gamewords as gw

PROBLEM = re.compile(r"\b(can'?t|cannot|couldn'?t|doesn'?t|does not|didn'?t|did not|won'?t|will not|isn'?t|not working|"
                     r"broken|broke|stuck|crash\w*|freez\w*|missing|disappear\w*|bug\w*|glitch\w*|error|lost|lag\w*|"
                     r"kick\w*|wrong|never|no longer|keeps?|fall\w* through|fell through|invisible|can not|unable|"
                     r"fail\w*|frozen|froze|gone|ontop|on top of|float\w*|clip\w*|upside ?down|black screen|"
                     r"not letting|no response|nothing happens|unresponsive|teleport\w*|hangs|hung|hanging|forever|"
                     r"infinite\w*|every ?time|"
                     r"(?:too|very very|way too|extremely) (?:close|far|bright|dark|fast|slow|high|low|big|small|loud)|"
                     r"(?:not|don'?t|do not) (?:work|load|spawn|show|open|start|mov|sav|connect|respond|get|receiv|"
                     r"appear|close|board|come|arriv)\w*)\b", re.I)
SAY_HI = re.compile(r"^(hi|hey|hello|yo|sup|pls|please|help|plz|um+|so|ok|okay)[\s,!.:]+", re.I)
URL = re.compile(r"https?://\S+")
AIRCRAFT = gw.AIRCRAFT
STEP = re.compile(r"\b(when|after|then|every ?time|whenever|once|first|next|if i|as soon as|i (?:tried to|went|clicked|"
                  r"pressed|spawned|joined|opened))\b", re.I)
EXPECT = re.compile(r"\b(should|supposed to|expected|normally|used to|meant to)\b", re.I)
TRIED = re.compile(r"\b(tried|rejoin\w*|re-?join\w*|restart\w*|reinstall\w*|reset\w*|already|still)\b", re.I)
RETRY = re.compile(r"\b(tried|rejoin\w*|re-?join\w*|restart\w*|reinstall\w*|relog\w*)\b", re.I)   # not a problem itself
HABIT = re.compile(r"\bI (?:always|usually|normally|only|mostly) (?:use|play|join|fly)\b", re.I)    # "I always use my ..."
P1 = re.compile(r"\b(crash\w*|can'?t (?:join|play|load|spawn)|cannot (?:join|play|load)|lost (?:my )?(?:progress|data|"
                r"save|money|cash|items?)|exploit\w*|hack\w*|(?:paid|bought|robux).{0,40}(?:didn'?t|did not|never|not) "
                r"(?:get|receive|got))\b", re.I)
KINDS = {"Purchases": "purchase"}
FIX = ((r"\bwont\b", "won't"), (r"\bcant\b", "can't"), (r"\bdoesnt\b", "doesn't"), (r"\bdidnt\b", "didn't"),
       (r"\bisnt\b", "isn't"), (r"\bdont\b", "don't"), (r"\barent\b", "aren't"), (r"\bcouldnt\b", "couldn't"),
       (r"\bwasnt\b", "wasn't"), (r"\bim\b", "I'm"), (r"\bi\b", "I"), (r"\bu\b", "you"), (r"\bontop\b", "on top"))
CLAUSE = re.compile(r",\s*|;\s*|\s+(?:and|but|so|because)\s+(?=(?:i|it|its|it's|they|the|my|then|open|press|click|go|try|"
                    r"when|also|there|we|you|if|after|players?|people|everyone|no|some|now)\b)", re.I)
PAREN = re.compile(r"\([^()]{0,240}\)")
MAX_MAIN, MAX_TITLE = 70, 100
# what a clause may start with and still only be filler in front of the problem
LEAD = re.compile(
    r"^(?:(?:and|but|so|then|also|thus|well|like|basically|hi|hey|hello|pls|please|plz|help|ok|okay|um+|yeah|yes|uh+)\b[\s,!.:]*"
    r"|the (?:problem|issue|bug) is(?: that)?\s+|my (?:problem|issue|bug) is(?: that)?\s+"
    r"|i (?:have|got|found|noticed|see|saw|think there is|think i found) (?:a |an |this |that |the )?(?:problem|issue|bug|glitch)"
    r"(?: where| that| with|:)?\s+"
    r"|there(?:'s| is) (?:a |an |this )?(?:problem|issue|bug|glitch)(?: where| that| with|:)?\s+"
    r"|can (?:you|u) (?:pls |please )?(?:fix|help(?: me)?(?: with)?|look at|check)\s+"
    r"|(?:pls|please|plz) (?:fix|help(?: me)?(?: with)?)\s+|fix\s+|it says(?: that)?\s+|for some reason\s+)", re.I)
TRAIL = re.compile(r"[\s,]*\b(?:pls|please|plz|help|fix(?: it| this)?|thanks|thank you|idk why|for some reason|at all|lol|"
                   r"bruh|tho|though|or something|i think|as well|too|basically)\s*$", re.I)
ALSO = re.compile(r"\b(?:as well as|and also|also|same (?:with|for|goes for|thing with)|plus)\b(.*)$", re.I)
ACTION = re.compile(r"\b(?:trying to|try to|tried to|try and|want(?:ed)? to|going to|about to|able to|so i can|"
                    r"when i(?: try(?:ing)? (?:to|and))?|whenever i|if i|every ?time i)\s+(.+)$", re.I)
# only filler between the thing and what goes wrong ("it won't close"), so the thing is the subject
FILLER = re.compile(r"^[\s,]*(?:(?:it|they|them|this|that|these|those|both|all|just|still|now|also|then|always|simply|"
                    r"literally|really|sometimes|is|are|was|were|will|would|does|do|did|has|have|on aircraft|"
                    r"on the plane|for me)\b[\s,']*)*$", re.I)
# a thing behind one of these is where it happens, not what breaks ("passengers at the gate")
PREP = re.compile(r"\b(?:at|on|in|near|of|to|from|for|with|under|behind|inside|into|onto|by|beside|next to|through)\s+"
                  r"(?:the |my |a |an |this |that |your |their )?$", re.I)
AND = re.compile(r"^\s*(?:,|/|&|\+|(?:,\s*)?(?:and|or)(?: the| my| also)?)\s*$", re.I)
# a clause that opens with one of these has an action in front of its thing, not a describing word
JUNK_START = frozenset("""open opening press pressing click clicking close closing use using try trying tried when
    whenever if after before while i i'm we you they then once every everytime tap tapping hold holding put place placing
    remove removing get getting go going land landing spawn spawning join joining load loading start starting sit
    sitting enter entering board boarding drive driving connect connecting select selecting choose choosing pick
    picking turn turning walk walking fly flying taxi taxiing pull pulling push pushing request requesting ask asking
    at on in with during as also and but so because since upon stow stowing take taking install installing""".split())
TAIL_START = ("at", "on", "in", "when", "after", "while", "during", "if", "for", "with", "from", "to", "every",
              "whenever", "as", "until", "before", "since", "near", "behind", "under", "inside", "outside", "into",
              "onto", "through", "by", "once", "mid")
_CTX_WORDS = "|".join(w for _n, w in gw.DEVICES + gw.PLACES)
CONTEXT = re.compile(rf"\s*\(?\b(?:(?:tested |playing |i'?m |i am |im |i play )?(?:on|at|in|with|using|from) "
                     rf"(?:my |the |an? )?)(?:{_CTX_WORDS})\b(?: airport| device)?\)?", re.I)
PRONOUN_ONLY = re.compile(r"^(?:do |use |click |press |tap |get |make )?(?:it|them|that|this|anything|any of (?:it|them)|"
                          r"nothing|stuff|things?|me|us)?$", re.I)
GLUE = re.compile(r"[\s,]*(?:and |then )?(?:it(?:'s| is| just| goes| shows| gives| turns| only shows)?|there(?:'s| is)|"
                  r"i (?:just |only )?(?:get|see|got|have)|all i (?:see|get) is|(?:the|my) screen (?:is|goes|turns|stays)|"
                  r"just|only|to|into|i|we|you|they)?[\s,]*(?:a|an|the)?[\s,]*$", re.I)
QUESTION = re.compile(r"\b(?:can|could|may|how|is it|is there|are there|will|when|where|why|what|does|do you|should)\b"
                      r"[^?]*\?\s*$", re.I)
STRUCT = ("notwork", "stuck", "missing", "freeze", "lag", "lost")      # "<thing> <fixed verb>": these can be joined


@dataclass
class Draft:
    title: str
    kind: str = "bug"
    area: str = "Other"
    device: str = "Not said"
    place: str = ""
    aircraft: str = ""
    steps: list[str] = field(default_factory=list)
    expected: str = ""
    tried: str = ""
    proof: list[str] = field(default_factory=list)
    priority: int = 3
    roblox: str = ""
    similar: tuple | None = None          # (code, title, reports): the open item this one is added to
    problems: list[str] = field(default_factory=list)   # every problem found, the title's one first
    likely: tuple | None = None           # (code, title): an open item that is probably the same bug (not merged)

    def report(self) -> str:
        lines = [f"Area: {self.area} · Device: {self.device}"
                 + (f" · Where: {self.place}" if self.place else "") + (f" · Aircraft: {self.aircraft}" if self.aircraft else "")]
        if len(self.problems) > 1:
            lines.append("Problems:\n" + "\n".join(f"{i}. {s}" for i, s in enumerate(self.problems, 1)))
        if self.steps:
            lines.append("Steps:\n" + "\n".join(f"{i}. {s}" for i, s in enumerate(self.steps, 1)))
        if self.expected:
            lines.append(f"Expected: {self.expected}")
        if self.tried:
            lines.append(f"Already tried: {self.tried}")
        if self.proof:
            lines.append("Proof: " + " ".join(self.proof))
        if self.roblox:
            lines.append(f"Player: {self.roblox}")
        lines.append(f"Priority guess: P{self.priority}")
        return "\n".join(lines)

    def body(self, said: str, player: str = "", shots: int = 0, note: str = "") -> str:
        """The whole dev item, written by the bot: one fact per line, what the player said on top."""
        quote = " ".join((said or "").split())[:700]
        lines = ["**What the player said**", f"> {quote}" if quote else "> (nothing written)"]
        if len(self.problems) > 1:
            lines.append(f"**Problems in this report ({len(self.problems)})**\n"
                         + "\n".join(f"{i}. {s}" for i, s in enumerate(self.problems, 1)))
        lines += [f"**Area:** {self.area}", f"**Device:** {self.device}"]
        if self.place:
            lines.append(f"**Where:** {self.place}")
        if self.aircraft:
            lines.append(f"**Aircraft:** {self.aircraft}")
        if self.steps:
            lines.append("**Steps**\n" + "\n".join(f"{i}. {s}" for i, s in enumerate(self.steps, 1)))
        if self.expected:
            lines.append(f"**Should happen:** {self.expected}")
        if self.tried:
            lines.append(f"**Already tried:** {self.tried}")
        if self.proof:
            lines.append("**Links:** " + " ".join(self.proof))
        if player:
            lines.append(f"**Player:** {player}")
        if shots:
            lines.append(f"**Screenshots:** **{shots}**, in the message under this card")
        if self.likely:
            lines.append(f"**Maybe the same bug as:** {self.likely[0]} ({self.likely[1][:70]})")
        if note:
            lines.append(note)
        return "\n".join(lines)


def sentences(text: str) -> list[str]:
    text = URL.sub(" ", text or "")
    parts = re.split(r"(?<=[.!?])\s+|\n+|\s+(?:and then|but then)\s+", text)
    out = []
    for p in parts:
        p = p.strip(" -*•\t")
        while SAY_HI.match(p):
            p = SAY_HI.sub("", p, count=1).strip()
        for a, b in FIX:
            p = re.sub(a, b, p, flags=re.I)
        if len(p.split()) >= 3:
            out.append(p[0].upper() + p[1:])
    return out


# ---------- writing a title from the parts ----------
def _cap(s: str) -> str:
    s = re.sub(r"\s+", " ", s).strip(" ,;:-").rstrip(".!? ")
    return s[0].upper() + s[1:] if s else s


def _short(s: str, n: int = MAX_MAIN) -> str:
    return s if len(s) <= n else s[:n - 3].rsplit(" ", 1)[0].rstrip(" ,;:-") + "..."


def _no_context(s: str) -> str:
    """Without "on my ipad" / "at la palma": those go in the brackets at the end of the title."""
    return re.sub(r"\(\s*\)", "", CONTEXT.sub("", s)).strip()


def _strip_lead(c: str) -> str:
    prev = None
    while prev != c:
        prev = c
        c = LEAD.sub("", c, count=1).strip()
    return c


def _strip_trail(c: str) -> str:
    prev = None
    while prev != c:
        prev = c
        c = TRAIL.sub("", c)
    return c


def clean(c: str) -> str:
    """A clause as a title: no greeting, no "my"/"the" in front, no "pls fix" behind."""
    c = _no_context(_strip_lead(c))
    c = re.sub(r"^(?:my|the|a|an|our|this|that)\s+", "", c, flags=re.I)
    c = re.sub(r"^I\s+(?=(?:can'?t|cannot|can not|couldn'?t)\b)", "", c, flags=re.I)
    return _cap(_strip_trail(c))


def _words_from(c: str, pos: int, words: int = 9) -> str:
    """The clause from `pos` on, as far as it still belongs to this problem (9 words at most)."""
    rest = re.split(r"\s+(?:and|but|so|because)\s+", _no_context(c[pos:]).strip(" ,"))[0]
    return " ".join(_strip_trail(rest).strip(" ,.!?").split()[:words])


def _tail(c: str, pos: int, words: int = 8) -> str:
    """What follows the broken part, when it says where or when: " at the gate", " when I spawn the ATR"."""
    rest = _words_from(c, pos, words)
    return " " + rest if rest and rest.split()[0].lower() in TAIL_START else ""


def _lead_phrase(before: str) -> str:
    """ "after skipping the loading screen it's a" -> " after skipping the loading screen". """
    b = GLUE.sub("", _no_context(_strip_lead(before))).strip(" ,")
    bits = b.split()
    if not bits or bits[0].lower() not in TAIL_START:
        return ""
    if bits[0] != "I":
        bits[0] = bits[0].lower()
    return " " + " ".join(bits[:9])


def _low(name: str) -> str:
    return name if name.isupper() or name.startswith("AI ") else name[0].lower() + name[1:]


def _object(after: str) -> str:
    """What the player can't do: "stow the ground power and place or remove the chocks" -> "stow ground power and
    place or remove chocks". Empty when it only says "it" / "anything"."""
    t = re.split(r"\s+(?:because|but|so|even though|although|and (?:i|it|then|also|now)|when i|whenever)\b",
                 _no_context(after).strip(" ,"), flags=re.I)[0]
    t = re.sub(r"^(?:to|even|really|actually|just)\s+", "", t.strip(), flags=re.I)
    t = _strip_trail(t).strip(" ,.!?")
    if PRONOUN_ONLY.match(t):
        return ""
    for h in sorted(gw.things(t), key=lambda h: -h.start):        # "the gpu" -> "ground power"
        head = re.sub(r"(?:\b(?:the|my|a|an|any|some)\s+)$", "", t[:h.start], flags=re.I)
        t = head + (t[h.start:h.end] if h.thing.generic else _low(h.thing.name)) + t[h.end:]
    return " ".join(t.split()[:12])


def _group(c: str, hits: list) -> list:
    """Which of the things named in a piece of text it is about: the last one that is not just a place ("at the
    gate"), plus the things joined to it by "and". Exact things win over a plain "plane" / "game"."""
    if not hits:
        return []
    i = len(hits) - 1
    while i > 0 and PREP.search(c[:hits[i].start]):
        i -= 1
    group = [hits[i]]
    while i > 0 and AND.match(c[hits[i - 1].end:hits[i].start]):
        i -= 1
        group.insert(0, hits[i])
    return [h for h in group if not h.thing.generic] or group


# kind -> (one thing, several things); None = worked out from the player's word
VERBS = {"stuck": ("is stuck", "are stuck"), "freeze": ("freezes", "freeze"), "lag": ("lags", "lag"),
         "missing": ("is missing", "are missing"), "notwork": ("doesn't work", "don't work"),
         "lost": ("lost", "lost")}


def _verbs(kind: str, word: str, names: list[str]) -> tuple[str, str]:
    w = word.lower()
    if kind == "notwork":
        if w.startswith("glitch"):
            return "glitches", "glitch"
        if w.startswith("bugg"):
            return "is bugged", "are bugged"
        if w.startswith("brok"):
            return "is broken", "are broken"
        if "respon" in w or "nothing" in w:
            return "doesn't respond", "don't respond"
    if kind == "stuck" and "mov" in w:
        return "won't move", "won't move"
    if kind == "missing" and re.search(r"show|appear|visible|there", w):
        return "doesn't show", "don't show"
    if kind == "lost" and (any(n in ("Gamepass", "Purchase", "Robux", "Uniform") for n in names)
                           or re.search(r"get|got|receiv", w)):
        return "not received", "not received"
    return VERBS[kind]


@dataclass
class Unit:
    """One problem found in the text."""
    kind: str
    title: str
    score: float
    names: list[str] = field(default_factory=list)      # the things it is about, when the title is "<things> <verb>"
    verbs: tuple[str, str] | None = None
    rest: str = ""
    plural: bool = False

    def build(self) -> None:
        """ "<things> <verb><where/when>" again, after a thing was added."""
        if self.names and self.verbs:
            many = len(self.names) > 1 or self.plural
            self.title = f"{gw.join(self.names)} {self.verbs[1 if many else 0]}{self.rest}"


def _own_subject(pre: str) -> bool:
    """The words in front of the trouble name something themselves ("DIRECT mode isn't working"), so "it" is not
    the thing from the sentence before."""
    return not FILLER.match(_strip_lead(pre) if pre.strip() else pre)


def _unit(c: str, sent: str, sym, recent: list, action: str, prev: str = "") -> Unit | None:
    """One clause with trouble in it -> the problem it describes."""
    kind, w = sym.kind, sym.words
    hits = gw.things(c)
    before = [h for h in hits if h.end <= sym.start]
    after = [h for h in hits if h.start >= sym.end]
    pre = c[:sym.start]

    if kind == "crash":
        verb = "kicks players out" if w.lower().startswith("kick") else \
            "disconnects" if w.lower().startswith("disconnect") else "crashes"
        return Unit(kind, f"Game {verb}{_tail(c, sym.end) or _lead_phrase(pre)}", 0)
    if kind == "black":
        return Unit(kind, f"{_cap(w.lower())}{_tail(c, sym.end) or _lead_phrase(pre)}", 0)

    group = _group(c, before)
    intro = re.sub(r"^(?:my|the|a|an|our|this|that|some|all|both)(?:\s+|$)", "",
                   _strip_lead(c[:group[0].start]) if group else "", flags=re.I).strip()
    plain_subject = bool(group) and (not intro or intro.split()[0].lower().strip(",.'") in JUNK_START)
    direct = plain_subject and bool(FILLER.match(c[group[-1].end:sym.start]))
    exact = bool(group) and not group[0].thing.generic
    pronoun = not before and not _own_subject(pre)           # "it does not work": the thing named just before
    names = [h.thing.name for h in group]
    plural = any(h.thing.plural for h in group)

    if kind == "lost":                                       # what was lost stands behind the verb, or is "it"
        got = _group(c, after[:1] + [h for i, h in enumerate(after[1:], 1)
                                     if AND.match(c[after[i - 1].end:h.start])]) if after else []
        got = [h for h in got if not h.thing.generic]
        if got:
            names, plural = [h.thing.name for h in got], any(h.thing.plural for h in got)
            rest = _tail(c, got[-1].end) or _lead_phrase(pre)
        elif recent and not recent[0].thing.generic and PRONOUN_ONLY.match(_words_from(c, sym.end)) \
                and not (plain_subject and exact):
            names, plural, rest = [h.thing.name for h in recent], any(h.thing.plural for h in recent), ""
        elif plain_subject:
            rest = _tail(c, sym.end)
        else:
            return Unit(kind, clean(c), 0)
        u = Unit(kind, "", 0, names, _verbs(kind, w, names), rest, plural)
        u.build()
        return u

    if kind in STRUCT:
        if not plain_subject and pronoun and recent:
            names, plural = [h.thing.name for h in recent], any(h.thing.plural for h in recent)
        elif not plain_subject:
            if kind == "lag" and not before:
                names, plural = ["Game"], False
            else:
                return Unit(kind, clean(c), 0)
        if kind == "missing" and w.lower().startswith(("can't see", "cannot see", "cant see")):
            return Unit(kind, f"Can't see {gw.join(names).lower() if not names[0].isupper() else gw.join(names)}"
                              f"{_tail(c, sym.end)}", 0)
        u = Unit(kind, "", 0, names, _verbs(kind, w, names), _tail(c, sym.end), plural)
        u.build()
        return u

    if kind == "cant":
        if direct and exact:
            what = _words_from(c, sym.end, 8)
            return Unit(kind, f"{gw.join(names)} can't {what or 'be used'}", 0)
        obj = _object(c[sym.end:]) or _object(action)
        if obj:
            return Unit(kind, f"Can't {obj}", 0)
        if recent and not recent[0].thing.generic:
            return Unit(kind, f"Can't use {_low(gw.join([h.thing.name for h in recent]))}", 0)
        return Unit(kind, clean(c), 0)

    # keeps / negverb / place / wrong / still: the player's own words say it best
    if kind in ("negverb", "place", "keeps") and direct and exact:
        return Unit(kind, f"{gw.join(names)} {_words_from(c, sym.start)}", 0)
    if kind in ("negverb", "place", "keeps") and pronoun and recent and not recent[0].thing.generic:
        return Unit(kind, f"{gw.join([h.thing.name for h in recent])} {_words_from(c, sym.start)}", 0)
    if pronoun and prev and len(f"{prev} {c}".split()) <= 14:
        return Unit(kind, clean(f"{prev} and {c}"), 0)       # "they are on top": the clause before says who
    if pronoun and len(sent.split()) <= 16:
        return Unit(kind, clean(sent), 0)
    return Unit(kind, clean(c), 0)


def problems(text: str) -> list[Unit]:
    """Every problem in the text, the most telling one first."""
    units: list[Unit] = []
    recent: list = []                    # the things named last, for "it" / "they"
    last: Unit | None = None
    for sent in sentences(PAREN.sub(" ", text or "")):
        action = prev = ""
        for c in (x.strip() for x in CLAUSE.split(sent) if x and x.strip()):
            hits = gw.things(c)
            sym = gw.symptom(c)
            if sym is None or EXPECT.search(c) or RETRY.search(c) or HABIT.search(c):
                m = ALSO.search(c) if sym is None else None
                more = [h for h in _group(m.group(1), gw.things(m.group(1))) if not h.thing.generic] if m else []
                if last is not None:
                    more = [h for h in more if h.thing.name.lower() not in last.title.lower()]
                if more and last is not None:                    # "... as well as the chocks"
                    if last.names and last.verbs:
                        last.names += [h.thing.name for h in more if h.thing.name not in last.names]
                        last.build()
                    elif last.kind == "cant":
                        last.title += f", same with {_low(gw.join([h.thing.name for h in more]))}"
                if sym is None:
                    a = ACTION.search(c)
                    action = a.group(1) if a else action
                    if hits:
                        recent = _group(c, hits)
                prev = c
                continue
            u = _unit(c, sent, sym, recent, action, prev)
            prev = c
            if hits:
                recent = _group(c, [h for h in hits if h.end <= sym.start] or hits)
            if u is None or len(u.title.split()) < 2:
                continue
            exact = bool(u.names) or any(not h.thing.generic for h in hits)
            n = len(units)
            u.score = gw.WEIGHT[sym.kind] + (1.5 if n == 0 else 0.5 if n == 1 else 0) + (1 if exact else 0)
            units.append(u)
            last = u
    # "ground power doesn't work" + "chocks don't work" = one problem
    merged: list[Unit] = []
    for u in units:
        twin = next((m for m in merged if u.names and m.names and m.kind == u.kind and m.verbs == u.verbs
                     and m.rest == u.rest), None)
        if twin is not None:
            twin.names += [n for n in u.names if n not in twin.names]
            twin.score = max(twin.score, u.score)
            twin.build()
        else:
            merged.append(u)
    out: list[Unit] = []
    for u in sorted(merged, key=lambda u: -u.score):              # stable: equal scores keep the text's order
        again = any(u.title.lower() == o.title.lower()
                    or (u.names and o.names and set(u.names) <= set(o.names)
                        and gw.FAMILY[u.kind] == gw.FAMILY[o.kind]) for o in out)
        if not again:
            out.append(u)
    return out


def _plain_title(sents: list[str]) -> str:
    """Nothing sounds broken (a question, an idea): the question itself, else the first thing they wrote."""
    if not sents:
        return "Untitled"
    for s in sents:
        m = QUESTION.search(s)
        if m:
            return _short(_cap(_strip_trail(m.group(0).rstrip("?! "))) + "?")
    return _short(clean(sents[0])) or "Untitled"


def _aircraft_names(title: str) -> str:
    """ "when I spawn the atr" -> "when I spawn the ATR 72"."""
    return AIRCRAFT.sub(lambda m: gw.aircraft_of(m.group(0)) or m.group(0), title)


def draft(text: str, roblox: str = "", reports: int = 1) -> Draft:
    text = text or ""
    sents = sentences(text)
    units = problems(text)
    main = _short(_aircraft_names(units[0].title)) if units else _plain_title(sents)
    d = Draft(title=main, roblox=roblox)
    d.problems = [_short(_aircraft_names(u.title), MAX_MAIN + 10) for u in units[:6]]
    d.area = gw.area_of(text)
    d.kind = KINDS.get(d.area, "bug")
    if re.search(r"\b(exploit\w*|hack\w*|cheat\w*)\b", text, re.I):
        d.kind = "exploit"
    if d.kind == "bug" and not PROBLEM.search(text):
        d.kind = "question"                         # nothing sounds broken: it's a question
    d.device = gw.device_of(text) or "Not said"
    d.place = gw.place_of(text)
    d.aircraft = gw.aircraft_of(text)
    if units or not main.endswith("?"):
        low = main.lower()
        private = bool(units) and any(h.thing.name == "Private server" for h in gw.things(text))
        ctx = [x for x in (d.aircraft, d.place, "private server" if private else "",
                           d.device.lower() if d.device != "Not said" else "") if x and x.lower() not in low]
        more = [f"+{len(units) - 1} more"] if len(units) > 1 else []
        for extra in (ctx + more, more):
            if extra and len(main) + len(", ".join(extra)) + 3 <= MAX_TITLE:
                d.title = f"{main} ({', '.join(extra)})"
                break
    steps = []
    for s in sents:
        if STEP.search(s) and not EXPECT.search(s):
            steps += [c.strip().rstrip(".") for c in CLAUSE.split(s) if c and len(c.split()) >= 2]
    if len(sents) == 1 and len(steps) == 1:
        steps = []                                  # one sentence: it's the title, not a step list
    d.steps = [c[0].upper() + c[1:] for c in steps][:6]
    d.expected = next((s for s in sents if EXPECT.search(s)), "")
    d.tried = next((s for s in sents if TRIED.search(s) and s not in d.steps), "")
    d.proof = URL.findall(text)[:5]
    d.similar = similar(d.kind, d.title)
    if d.similar is None and d.kind in ("bug", "purchase"):
        d.likely = likely(d.kind, f"{d.title}\n{text}")
    n = reports + (d.similar[2] if d.similar else 0)
    d.priority = 1 if (P1.search(text) or n >= 5 or d.kind == "exploit") else 2 if d.kind in ("bug", "purchase") else 3
    return d


def similar(kind: str, title: str):
    """An open dev item that asks the same (dv.add merges into it on send): (code, title, reports)."""
    try:
        r = dv.find_same(kind, title)
    except Exception:  # noqa: BLE001
        return None
    return (dv.code(r["id"]), r["title"], r["reports"]) if r else None


def likely(kind: str, text: str):
    """An open dev item that is probably the same bug in other words. Never merged by the bot: a developer
    presses Merge on the card. (code, title)"""
    try:
        r = dv.find_likely(kind, text)
    except Exception:  # noqa: BLE001
        return None
    return (dv.code(r["id"]), r["title"]) if r else None
