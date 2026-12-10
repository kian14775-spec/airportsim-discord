"""The dev board gate (Kian, 2026-12-10): only what a developer must fix in the game goes to the developers.

Staff press one button on a ticket. Before anything is sent, the bot reads what the member wrote and decides:
- a game bug, a lost purchase or an exploit  -> it goes straight to the dev board, every field filled in by the bot
- a question, an idea, a thank-you            -> it does NOT go by itself: the bot says why and what to do instead.
  Staff can still say "it is a game bug" or "only a developer knows this" with one more press (no typing).

No AI: plain word rules (asbot/devdraft.py finds what sounds broken; asbot/helpcenter.py knows the answers players
already get). Pure rules here, the buttons live in asbot/cogs/devdesk.py.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from . import devdraft, helpcenter

# "I don't have a problem, I want to ask ..." / "just a question": the member says it is not a bug themselves
NOT_BROKEN = re.compile(r"\b(?:(?:do ?n'?t|do not|dont) have (?:a |any )?(?:problem|issue|bug)s?|no (?:problem|issue|bug)s?\b"
                        r"|not a (?:bug|problem|glitch)|just (?:a |one )?(?:quick )?question|quick question"
                        r"|(?:want|wanna|wanted|would like|need) (?:to )?(?:ask|know)|i have a question|wondering)\b", re.I)
ASKING = re.compile(r"^\s*(?:(?:hi|hey|hello|yo|pls|please|so|um+|ok|okay)[\s,!.:]+)*"
                    r"(?:can|could|may|is|are|am|do|does|did|how|what|where|when|why|who|which|will|would|should)\b"
                    r"|\?\s*$|\b(?:allowed to|is it ok(?:ay)? (?:to|if)|how (?:do|can|to|much|many|long))\b", re.I)

WHY = {
    "bug": "It sounds like something in the game is broken.",
    "purchase": "It is about a purchase that went wrong.",
    "exploit": "It is about an exploit or cheating.",
    "question": "Nothing in it sounds broken. It reads like a question.",
    "idea": "It asks for something new in the game. That is an idea, not a bug.",
    "empty": "The member has not said what is wrong yet.",
}


@dataclass
class Check:
    ok: bool                    # True = goes to the developers as it is
    kind: str                   # bug / purchase / exploit / question / idea / empty
    why: str                    # one plain line for the staff member
    answer: str | None = None   # a Help Center answer that fits (its id), when it is a question


def check(text: str) -> Check:
    """Does what the member wrote belong on the dev board?"""
    text = (text or "").strip()
    if len(text.split()) < 3:
        return Check(False, "empty", WHY["empty"])
    d = devdraft.draft(text)
    says_no = bool(NOT_BROKEN.search(text))
    if d.kind == "exploit" or (d.kind == "purchase" and devdraft.PROBLEM.search(text) and not says_no):
        return Check(True, d.kind, WHY[d.kind])
    if helpcenter.is_request(text):
        return Check(False, "idea", WHY["idea"])
    broken = len(devdraft.PROBLEM.findall(text))
    if d.kind == "bug" and not says_no and not (ASKING.search(text) and broken < 2 and text.rstrip().endswith("?")):
        return Check(True, "bug", WHY["bug"])
    try:
        hit = helpcenter.best(text) if helpcenter.enabled() else None
    except Exception:  # noqa: BLE001  (the Help Center file must never block a ticket button)
        hit = None
    return Check(False, "question", WHY["question"], hit)


TODO = {
    "question": "1. Answer the member yourself in this ticket.{hc}\n2. Not sure of the answer? Ask your Supervisor "
                "or Head.",
    "idea": "1. Tell the member to post it in {ideas}. Players vote there and the developers read it.\n"
            "2. Then close the ticket.",
    "empty": "1. Ask the member what goes wrong, and what they did just before.\n2. Then press **{button}** again.",
}


def todo(chk: Check, button: str, ideas: str = "**#ideas**") -> str:
    """What staff do instead, as a short numbered list. `button` = the ticket button they pressed, `ideas` = the
    #ideas channel as a clickable link when the caller knows the main server."""
    title = answer_title(chk.answer)
    hc = f"\n   The Help Center has an answer that fits: **{title}**." if title else ""
    return TODO.get(chk.kind, TODO["question"]).format(hc=hc, button=button, ideas=ideas)


def answer_title(aid: str | None) -> str:
    a = helpcenter.get(aid) if aid else None
    return str(a.get("title") or "") if a else ""
