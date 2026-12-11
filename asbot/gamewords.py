"""The game's own words, for the bot's plain word rules (no AI, no API): the things in the game, what can go wrong
with them, where it happens and on what device. devdraft.py writes dev titles with it, devboard.py files an item
under an area and spots two reports about the same thing.

    things(text)   -> [Hit]      every known thing in the text, in order ("gpu" -> Ground power)
    symptom(text)  -> Symptom    the first thing that sounds broken ("it wont close" -> negverb "won't close")
    area_of(text)  -> "Ground crew"
    device_of(text), place_of(text), aircraft_of(text)
    signature(text) -> (things, families)   for "is this the same bug?"
"""
from __future__ import annotations

import re
from dataclasses import dataclass

AREAS = ("Aircraft", "Ground crew", "Passengers", "Airport", "Performance", "UI", "Purchases", "Other")

# (name in a title, plural?, area, words). The most specific comes first: "cargo door" before "door".
# `generic` things (a plane, the game) only name a problem when nothing more exact is there.
_THINGS = (
    ("Ground power", False, "Ground crew", r"ground ?power(?: unit| cable| cart)?|gpu|power cable"),
    ("Chocks", True, "Ground crew", r"(?:wheel )?cho(?:ck|k)s?|chalks?|chokes"),
    ("Pushback tug", False, "Ground crew", r"push ?back (?:tug|truck|car|vehicle)|tow ?bar"),
    ("Pushback", False, "Ground crew", r"push(?:ing|ed)? ?back|pushback\w*"),
    ("Baggage claim", False, "Airport", r"baggage claim|bag claim|carousel"),
    ("Baggage cart", False, "Ground crew", r"(?:baggage|luggage|bag) (?:cart|trolley|trolly|train|tug)s?|troll(?:ey|y)s?|"
                                           r"dolly|dollies"),
    ("Belt loader", False, "Ground crew", r"belt ?loader|conveyor(?: belt)?|loader"),
    ("Bags", True, "Ground crew", r"baggage|luggage|bags?|suitcases?"),
    ("Cargo door", False, "Ground crew", r"cargo (?:door|hold|bay)s?|hold door"),
    ("Cargo", False, "Ground crew", r"cargo"),
    ("Fuel truck", False, "Ground crew", r"fuel(?:ing|ling)? (?:truck|tanker)|re-?fuel\w*|fuel(?:ing|ling)?"),
    ("Catering", False, "Ground crew", r"catering(?: truck)?"),
    ("Airstairs", True, "Ground crew", r"air ?stairs?|air ?steps?|passenger stairs|stairs"),
    ("Jetway", False, "Airport", r"jet ?(?:way|bridge)s?"),
    ("AI ground crew", False, "Ground crew", r"ai (?:ground ?)?(?:crew|staff|workers?|tug|vehicles?)|npc (?:ground ?)?crew"),
    ("Ground crew", False, "Ground crew", r"ground ?crew|ramp agents?"),
    ("Tug", False, "Ground crew", r"tugs?"),
    ("Passengers", True, "Passengers", r"passengers?|pax|npcs?"),
    ("Boarding", False, "Passengers", r"boarding|deboarding|disembark\w*"),
    ("Check-in", False, "Airport", r"check-? ?in(?: desk| counter)?s?"),
    ("Security", False, "Airport", r"security(?: check| scanner| lane)?"),
    ("Seat", False, "Passengers", r"seats?|seating"),
    ("Cockpit door", False, "Aircraft", r"(?:cockpit|flight ?deck) door"),
    ("Cockpit", False, "Aircraft", r"cockpit|flight ?deck"),
    ("MCDU", False, "Aircraft", r"mcdu|fmc|fms|cdu"),
    ("Navigation display", False, "Aircraft", r"nd(?: panel| screen)?|nav(?:igation)? display"),
    ("Autoland", False, "Aircraft", r"auto ?land"),
    ("Autopilot", False, "Aircraft", r"auto ?pilot"),
    ("Speedbrake", False, "Aircraft", r"speed ?brakes?|spoilers?"),
    ("Brakes", True, "Aircraft", r"brak(?:es?|ing)"),
    ("Flaps", True, "Aircraft", r"flaps?"),
    ("Landing gear", False, "Aircraft", r"landing gear|gears?|wheels?"),
    ("APU", False, "Aircraft", r"apu"),
    ("Engines", True, "Aircraft", r"engines?"),
    ("Yoke", False, "Aircraft", r"yoke|side ?stick"),
    ("Throttle", False, "Aircraft", r"throttles?|thrust levers?"),
    ("Steering", False, "Aircraft", r"steering|tiller|nose ?wheel"),
    ("Livery", False, "Aircraft", r"liver(?:y|ies)"),
    ("Checklist", False, "Aircraft", r"checklists?"),
    ("Uniform", False, "Other", r"uniforms?|outfits?"),
    ("Loading screen", False, "UI", r"loading ?screen"),
    ("Private server", False, "Other", r"private servers?|vip servers?"),
    ("Camera", False, "UI", r"camera"),
    ("Tutorial", False, "UI", r"tutorial|start-? ?up assistant|assistant"),
    ("Menu", False, "UI", r"(?:main )?menus?"),
    ("Buttons", True, "UI", r"buttons?"),
    ("Gamepass", False, "Purchases", r"game ?pass(?:es)?"),
    ("Robux", False, "Purchases", r"robux"),
    ("Purchase", False, "Purchases", r"purchase\w*|refund\w*|dev ?products?"),
    ("Money", False, "Other", r"money|cash|coins?|salary"),
    ("Progress", False, "Other", r"progress|save ?data|my data|xp"),
    ("Windows", True, "Aircraft", r"windows?"),
    ("Lights", True, "Aircraft", r"lights?"),
    ("Stand", False, "Airport", r"stands?|gates?|aprons?"),
    ("Runway", False, "Airport", r"runways?|taxiways?"),
    ("Terminal", False, "Airport", r"terminal|tower|atc"),
    ("UI", False, "UI", r"ui|gui|hud"),
)
_GENERIC = (
    ("Vehicle", False, "Ground crew", r"vehicles?|trucks?"),
    ("Screen", False, "UI", r"screens?|displays?"),
    ("Door", False, "Aircraft", r"doors?"),
    ("Plane", False, "Aircraft", r"planes?|aircraft|air ?planes?|jets?"),
    ("Game", False, "Other", r"game|servers?"),
)


@dataclass(frozen=True)
class Thing:
    name: str
    plural: bool
    area: str
    generic: bool = False


@dataclass(frozen=True)
class Hit:
    thing: Thing
    start: int
    end: int


_TABLE = [(Thing(n, p, a, False), re.compile(rf"\b(?:{w})\b", re.I)) for n, p, a, w in _THINGS] + \
         [(Thing(n, p, a, True), re.compile(rf"\b(?:{w})\b", re.I)) for n, p, a, w in _GENERIC]


def things(text: str) -> list[Hit]:
    """Every known thing in the text, left to right. A longer name wins the same words ("cargo door" is not also
    a "door"); the same thing twice is listed once (its first place)."""
    taken: list[tuple[int, int]] = []
    hits: list[Hit] = []
    for thing, rx in _TABLE:
        for m in rx.finditer(text or ""):
            if any(m.start() < e and m.end() > s for s, e in taken):
                continue
            taken.append((m.start(), m.end()))
            hits.append(Hit(thing, m.start(), m.end()))
    hits.sort(key=lambda h: h.start)
    seen, out = set(), []
    for h in hits:
        if h.thing.name not in seen:
            seen.add(h.thing.name)
            out.append(h)
    return out


def exact(hits: list[Hit]) -> list[Hit]:
    """The exact things; the generic ones (a plane, the game) only when nothing else is there."""
    return [h for h in hits if not h.thing.generic] or hits


def join(names: list[str]) -> str:
    """["Ground power", "Chocks"] -> "Ground power and chocks"."""
    names = [n if i == 0 or n.isupper() or n[:2] in ("AI",) else n[0].lower() + n[1:] for i, n in enumerate(names)]
    if len(names) <= 2:
        return " and ".join(names)
    return ", ".join(names[:-1]) + " and " + names[-1]


# ---------- what goes wrong ----------
# (class, how bad for picking the main problem, the family for "same bug?", words). First match in this order.
_SYMPTOMS = (
    ("crash", 6.0, "crash", r"crash\w*|kick(?:s|ed)? (?:me|us|out|everyone)|disconnect\w*|error code ?\d+"),
    ("black", 5.0, "crash", r"(?:black|white|blank|gr[ae]y) screen"),
    ("lost", 5.0, "lost", r"lost|(?:did ?n'?t|did not|never) (?:get|got|receive|received)|"
                          r"not received|wiped|got reset|was reset"),
    ("freeze", 3.5, "broken", r"freez\w*|frozen|froze"),
    ("stuck", 4.0, "broken", r"stuck|wo ?n'?t move|(?:does ?n'?t|does not|do ?n'?t|not) mov\w+"),
    ("notwork", 3.0, "broken", r"not work\w*|(?:does ?n'?t|does not|do ?n'?t|do not|did ?n'?t|wo ?n'?t|is ?n'?t|are ?n'?t|"
                               r"stopped|never) work\w*|broken|broke|bugged|buggy|glitch\w*|no response|"
                               r"nothing happens|does nothing|unresponsive|(?:not|does ?n'?t|do ?n'?t|wo ?n'?t) respond\w*"),
    ("missing", 3.0, "missing", r"missing|disappear\w*|invisible|vanish\w*|not (?:showing|appearing|visible|there)|"
                                r"(?:does ?n'?t|do ?n'?t|wo ?n'?t|did ?n'?t|never) (?:show|appear)\w*|ca ?n'?t see|"
                                r"cannot see|is gone|are gone"),
    ("cant", 3.5, "broken", r"ca ?n'?t|cannot|can not|could ?n'?t|could not|unable to|not able to|"
                            r"(?:wo ?n'?t|does ?n'?t|does not|did ?n'?t|is ?n'?t|is not|not) let(?:ting)? (?:me|us|you|players?)"),
    ("place", 3.0, "place", r"fall\w* through|fell through|float\w*|clip\w*|on ?top(?: of)?|ontop|"
                            r"under the (?:map|ground|floor)|into the void|in the air|upside ?down|teleport\w*|"
                            r"sinks?|sunk|sinking|inside (?:the|of)|outside (?:the|of)"),
    ("lag", 1.0, "lag", r"lag\w*|low fps|fps drops?|stutter\w*"),
    ("wrong", 1.5, "wrong", r"wrong|incorrect|(?:too|very|really|super|extremely|way too) (?:very |really )?"
                            r"(?:close|far|bright|dark|fast|slow|high|low|big|small|loud|quiet|sensitive)|"
                            r"squashed|stretched"),
    ("keeps", 1.5, "broken", r"keeps? (?:on )?\w+ing|over and over|forever|endless\w*|infinite\w*|non-?stop|"
                             r"every ?time|hangs|hung|hanging"),
    ("still", 1.5, "wrong", r"can still|still (?:can|able to|possible)"),
    ("negverb", 2.0, "broken", r"(?:wo ?n'?t|will not|does ?n'?t|does not|do ?n'?t|do not|did ?n'?t|did not|never|"
                               r"no longer|is ?n'?t|are ?n'?t|not) "
                               r"(?!sure\b|know\b|really\b|a\b|the\b|that\b|even\b|have\b|want\b|think\b|mind\b|"
                               r"understand\b|only\b|just\b|yet\b)\w+"),
)
WEIGHT = {c: w for c, w, _f, _r in _SYMPTOMS}
FAMILY = {c: f for c, _w, f, _r in _SYMPTOMS}
_SYM = [(c, re.compile(rf"\b(?:{r})\b", re.I)) for c, _w, _f, r in _SYMPTOMS]


@dataclass(frozen=True)
class Symptom:
    kind: str
    start: int
    end: int
    words: str


def symptom(text: str) -> Symptom | None:
    """What sounds broken in this piece of text: the most telling kind that is in it (a crash beats a "doesn't")."""
    for kind, rx in _SYM:
        m = rx.search(text or "")
        if m:
            return Symptom(kind, m.start(), m.end(), m.group(0))
    return None


# ---------- where, on what ----------
DEVICES = (("Mobile", r"phones?|mobile|iphone|android|ipad|tablet|touch ?screen"),
           ("Console", r"xbox|playstation|ps[45]|console|controller"),
           ("VR", r"\bvr\b|quest|oculus"),
           ("PC", r"\bpc\b|laptop|computer|\bmac\b|windows|keyboard"))
PLACES = (("La Palma", r"la palma|\bspc\b|\blpx\b"), ("Iloilo", r"iloilo|\bilo\b"), ("Palanga", r"palanga|\bplq\b"),
          ("Guimaras", r"guimaras"), ("Tenerife", r"tenerife"), ("Gran Canaria", r"gran canaria"),
          ("Lanzarote", r"lanzarote"))
AIRCRAFT = re.compile(r"\b(a3[2-5]0(?: ?neo)?|b?7[3-8]7(?:-?\d{3})?|atr ?(?:72)?|sf-?50|vision ?jet|crj ?\d*|embraer|e1[79]5|"
                      r"dash ?8|cessna(?: ?172)?|c-?130)\b", re.I)


def device_of(text: str) -> str:
    return next((n for n, w in DEVICES if re.search(w, text or "", re.I)), "")


def place_of(text: str) -> str:
    return next((n for n, w in PLACES if re.search(w, text or "", re.I)), "")


def aircraft_of(text: str) -> str:
    m = AIRCRAFT.search(text or "")
    if not m:
        return ""
    a = re.sub(r"[\s-]+", "", m.group(1).upper())
    a = {"VISIONJET": "SF50", "ATR": "ATR 72", "ATR72": "ATR 72", "CESSNA": "Cessna 172", "CESSNA172": "Cessna 172",
         "A320NEO": "A320neo"}.get(a, a)
    return a[1:] if re.fullmatch(r"B7\d7.*", a) else a


_AREA_WORDS = (  # the old word rules, kept for texts that name no thing ("the fps is bad")
    ("Purchases", r"robux|game ?pass|bought|purchase\w*|refund\w*|dev ?product"),
    ("Performance", r"lag\w*|fps|frames?|slow|freez\w*|crash\w*|memory|stutter\w*|optimi[sz]\w*"),
    ("Passengers", r"passengers?|npcs?|pax|board\w*"),
    ("Ground crew", r"baggage|bags?|pushback|push back|tug|chocks?|fuel\w*|catering|cargo|loader|belt|tow\w*"),
    ("Aircraft", r"a3[2-5]0\w*|737|747|777|787|atr|crj|embraer|dash ?8|plane|aircraft|jet|engine|landing gear|cockpit|"
                 r"flaps?|brakes?|braking|taxi|takeoff|take off|landing|fly|flight"),
    ("Airport", r"check-?in|gate|jet ?bridge|jetway|stand|runway|terminal|tower|atc|security|boarding"),
    ("UI", r"button|menu|screen|ui|gui|text|shop|inventory|leaderboard|settings"),
)


def area_of(text: str) -> str:
    """Which part of the game a text is about. A purchase always wins; then the first exact thing named; then
    plain words; else Other."""
    text = text or ""
    if re.search(rf"\b(?:{_AREA_WORDS[0][1]})\b", text, re.I):
        return "Purchases"
    hits = [h for h in things(text) if not h.thing.generic and h.thing.area != "Other"]
    if hits:
        return hits[0].thing.area
    return next((a for a, w in _AREA_WORDS if re.search(rf"\b(?:{w})\b", text, re.I)), "Other")


def signature(text: str) -> tuple[frozenset, frozenset]:
    """(the exact things named, the kinds of trouble) of a report, to compare two reports."""
    names = frozenset(h.thing.name for h in things(text) if not h.thing.generic)
    fams = set()
    for piece in re.split(r"[.!?\n;]+|,\s*|\s+(?:and|but|also)\s+", text or ""):
        s = symptom(piece)
        if s:
            fams.add(FAMILY[s.kind])
    return names, frozenset(fams)


def same_bug(a: str, b: str) -> bool:
    """Two reports that are very likely about the same bug: they name the same things and the same kind of
    trouble, on the same kind of device (or one does not say)."""
    ta, fa = signature(a)
    tb, fb = signature(b)
    da, db_ = device_of(a), device_of(b)
    if da and db_ and da != db_:
        return False
    shared = ta & tb
    if not shared or not (fa & fb):
        return False
    return len(shared) >= 2 or (len(shared) == 1 and len(ta | tb) <= 2)
