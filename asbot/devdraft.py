"""Send to devs: the bot drafts the dev report from what the player wrote (Staff HQ v3, plan section 9).
Plain rules over the words, no AI, no API, free. Staff see the draft in the Ask-a-dev form, fix anything, send.

    draft(text, roblox=None) -> Draft      title, kind, area, device, place, aircraft, steps, expected, tried,
                                           proof links, priority guess, a similar open dev item
    Draft.report() -> str                  the text that goes in the form (and on the dev item)"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from . import devboard as dv

PROBLEM = re.compile(r"\b(can'?t|cannot|couldn'?t|doesn'?t|does not|didn'?t|did not|won'?t|will not|isn'?t|not working|"
                     r"broken|broke|stuck|crash\w*|freez\w*|missing|disappear\w*|bug\w*|glitch\w*|error|lost|lag\w*|"
                     r"kick\w*|wrong|never|no longer|keeps?|fall\w* through|fell through|invisible|can not|unable|"
                     r"fail\w*|frozen|gone|ontop|on top of|floating|clip\w*|upside ?down|black screen|"
                     r"(?:not|don'?t|do not) (?:work|load|spawn|show|open|start|mov|sav|connect|respond)\w*)\b", re.I)
SAY_HI = re.compile(r"^(hi|hey|hello|yo|sup|pls|please|help|plz|um+|so|ok|okay)[\s,!.:]+", re.I)
URL = re.compile(r"https?://\S+")
AREAS = (  # (area, words); first match wins, so the most specific comes first
    ("Purchases", r"robux|gamepass|game pass|bought|purchase|paid|refund|dev product"),
    ("Passengers", r"passengers?|npcs?|pax|crew member"),
    ("Ground crew", r"baggage|bags?|pushback|push back|tug|chocks?|fuel\w*|catering|cargo|loader|belt|tow\w*"),
    ("Aircraft", r"a3[2-5]0\w*|737|747|777|787|atr|crj|embraer|dash ?8|plane|aircraft|jet|engine|landing gear|cockpit|"
                 r"flaps?|brakes?|braking|taxi|takeoff|take off|landing|fly|flight"),
    ("Airport", r"check-?in|gate|jet ?bridge|jetway|stand|runway|terminal|tower|atc|security|boarding"),
    ("Performance", r"lag\w*|fps|frame|slow|freez\w*|crash\w*|memory"),
    ("UI", r"button|menu|screen|ui|gui|text|shop|inventory|leaderboard|settings"),
)
DEVICES = (("Mobile", r"phone|mobile|iphone|android|ipad|tablet"), ("Console", r"xbox|playstation|ps[45]|console"),
           ("VR", r"\bvr\b|quest|oculus"), ("PC", r"\bpc\b|laptop|computer|mac\b|windows|keyboard|mouse"))
AIRCRAFT = re.compile(r"\b(a3[2-5]0(?:neo)?|b?7[3-8]7(?:-?\d{3})?|atr ?\d*|crj ?\d*|embraer|e1[79]5|dash ?8|"
                      r"cessna|c-?130)\b", re.I)
PLACES = ("La Palma", "Iloilo", "Tenerife", "Gran Canaria", "Lanzarote")
STEP = re.compile(r"\b(when|after|then|every ?time|whenever|once|first|next|if i|as soon as|i (?:tried to|went|clicked|"
                  r"pressed|spawned|joined|opened))\b", re.I)
EXPECT = re.compile(r"\b(should|supposed to|expected|normally|used to|meant to)\b", re.I)
TRIED = re.compile(r"\b(tried|rejoin\w*|re-?join\w*|restart\w*|reinstall\w*|reset\w*|already|still)\b", re.I)
P1 = re.compile(r"\b(crash\w*|can'?t (?:join|play|load|spawn)|cannot (?:join|play|load)|lost (?:my )?(?:progress|data|"
                r"save|money|cash|items?)|exploit\w*|hack\w*|(?:paid|bought|robux).{0,40}(?:didn'?t|did not|never|not) "
                r"(?:get|receive|got))\b", re.I)
KINDS = {"Purchases": "purchase"}
FIX = ((r"\bwont\b", "won't"), (r"\bcant\b", "can't"), (r"\bdoesnt\b", "doesn't"), (r"\bdidnt\b", "didn't"),
       (r"\bisnt\b", "isn't"), (r"\bim\b", "I'm"), (r"\bi\b", "I"), (r"\bu\b", "you"))
CLAUSE = re.compile(r",\s*|\s+(?:and|but|so)\s+(?=(?:i|it|the|my|then|open|press|click|go|try|when)\b)", re.I)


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
    similar: tuple | None = None          # (code, title, reports)

    def report(self) -> str:
        lines = [f"Area: {self.area} · Device: {self.device}"
                 + (f" · Where: {self.place}" if self.place else "") + (f" · Aircraft: {self.aircraft}" if self.aircraft else "")]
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
        lines = ["**What the player said**", f"> {quote}" if quote else "> (nothing written)",
                 f"**Area:** {self.area}", f"**Device:** {self.device}"]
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


def _title(sents: list[str]) -> str:
    def score(s: str) -> float:
        n = len(s.split())
        sc = 2.0 * len(PROBLEM.findall(s)) + (1.0 if AIRCRAFT.search(s) else 0) + 0.5 * sum(
            1 for _, w in AREAS if re.search(rf"\b(?:{w})\b", s, re.I))
        sc -= 0.15 * max(0, n - 14) + 0.5 * max(0, 4 - n)
        return sc
    if not sents:
        return "Untitled"
    best = max(sents, key=score)
    clauses = [c for c in CLAUSE.split(best) if c and len(c.split()) >= 3 and PROBLEM.search(c)]
    if len(best) > 70 and clauses:                  # a long sentence: keep the part that says what's broken
        best = re.sub(r"^(?:when|then|and|so)\s+", "", max(clauses, key=score), flags=re.I)
    best = re.sub(r"\s+", " ", best).rstrip(".!? ")
    best = best[0].upper() + best[1:]
    return best if len(best) <= 70 else best[:67].rsplit(" ", 1)[0] + "..."


def _first(pattern: str, text: str) -> bool:
    return bool(re.search(rf"\b(?:{pattern})\b", text, re.I))


def draft(text: str, roblox: str = "", reports: int = 1) -> Draft:
    sents = sentences(text)
    d = Draft(title=_title(sents), roblox=roblox)
    d.area = next((a for a, w in AREAS if _first(w, text)), "Other")
    d.kind = KINDS.get(d.area, "bug")
    if re.search(r"\b(exploit\w*|hack\w*|cheat\w*)\b", text, re.I):
        d.kind = "exploit"
    if d.kind == "bug" and not PROBLEM.search(text or ""):
        d.kind = "question"                         # nothing sounds broken: it's a question
    d.device = next((n for n, w in DEVICES if re.search(w, text, re.I)), "Not said")
    d.place = next((p for p in PLACES if p.lower() in text.lower()), "")
    m = AIRCRAFT.search(text)
    d.aircraft = m.group(0).upper().replace(" ", "") if m else ""
    ctx = [x for x in (d.aircraft, d.place) if x and x.lower() not in d.title.lower()]
    if ctx and len(d.title) < 55:
        d.title = f"{d.title} ({', '.join(ctx)})"
    steps = []
    for s in sents:
        if STEP.search(s) and not EXPECT.search(s):
            steps += [c.strip().rstrip(".") for c in CLAUSE.split(s) if c and len(c.split()) >= 2]
    if len(sents) == 1 and len(steps) == 1:
        steps = []                                  # one sentence: it's the title, not a step list
    d.steps = [c[0].upper() + c[1:] for c in steps][:6]
    d.expected = next((s for s in sents if EXPECT.search(s)), "")
    d.tried = next((s for s in sents if TRIED.search(s) and s not in d.steps), "")
    d.proof = URL.findall(text or "")[:5]
    d.similar = similar(d.kind, d.title)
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
