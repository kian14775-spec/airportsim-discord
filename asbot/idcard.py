"""The staff card picture: your name, title, number and what you did. Same calm dark look as the dashboard.

    png = render(CardData(...))   -> bytes

Redrawn every time it opens, so it is never out of date. It shows nothing private: no real name, no age, no country.
"""
from __future__ import annotations

import io
from dataclasses import dataclass, field

from PIL import Image, ImageDraw

from .opsart import CYAN, DESK_W, INK, LINE, MUTED, PAD, PANEL, PANEL2, S, Canvas, team_colour

H, SHORT_H = 400, 278          # a new person has no numbers yet: the short card
HEAD = "AIRPORT SIMULATOR STAFF"


@dataclass
class CardData:
    name: str
    staff_no: str
    title: str
    team: str | None = None                          # picture team key (support / qa / content)
    since: str = ""
    tasks: int = 0
    weeks: int = 0                                    # full weeks in a row
    stamps: list[str] = field(default_factory=list)
    photo: bytes | None = None                        # Roblox headshot PNG, if linked
    former: bool = False
    head: str = HEAD                                  # the small line on top: "WELCOME TO THE TEAM"


def initials(name: str) -> str:
    parts = [p for p in name.replace("_", " ").split() if p]
    return ((parts[0][0] + (parts[1][0] if len(parts) > 1 else parts[0][-1])) if parts else "?").upper()


def render(d: CardData) -> bytes:
    numbers = bool(d.tasks or d.weeks or d.stamps)
    c = Canvas(H if numbers else SHORT_H, DESK_W)
    col = MUTED if d.former else team_colour(d.team) if d.team else CYAN
    c.rect(0, 0, c.w, c.h, fill=PANEL, r=0)
    c.text(PAD, 40, d.head, "label", 14, MUTED)
    c.text(c.w - PAD, 40, d.staff_no, "num", 24, INK, anchor="rm")
    c.line([(PAD, 70), (c.w - PAD, 70)], LINE)
    # the face
    px, py, ps = PAD, 98, 148
    c.rect(px, py, ps, ps, fill=PANEL2, outline=col, r=24, width=3)
    drawn = False
    if d.photo:
        try:
            n = (ps - 10) * S
            ph = Image.open(io.BytesIO(d.photo)).convert("RGBA").resize((n, n), Image.LANCZOS)
            mask = Image.new("L", (n, n), 0)
            ImageDraw.Draw(mask).rounded_rectangle([0, 0, n, n], 20 * S, fill=255)
            mask.paste(0, mask=Image.eval(ph.getchannel("A"), lambda a: 255 - a))
            c.im.paste(ph.convert("RGB"), ((px + 5) * S, (py + 5) * S), mask)
            drawn = True
        except Exception:  # noqa: BLE001  (a broken picture never stops the card)
            pass
    if not drawn:
        c.text(px + ps / 2, py + ps / 2, initials(d.name), "num", 54, col, anchor="mm")
    x = px + ps + 32
    c.text(x, 124, c.fit(d.name, "num", 40, c.w - PAD - x), "num", 40, INK)
    c.text(x, 172, c.fit("Former staff" if d.former else d.title, "text", 30, c.w - PAD - x), "text", 30, col)
    c.text(x, 216, f"On staff since {d.since}" if d.since else "", "text", 24, MUTED)
    if not numbers:
        return c.png()
    # what they did
    y = 300
    fx = PAD
    for big, small in ((str(d.tasks), "task done" if d.tasks == 1 else "tasks done"),
                       (str(d.weeks), "full week in a row" if d.weeks == 1 else "full weeks in a row")):
        c.text(fx, y, big, "num", 40, INK)
        w = c.tw(big, "num", 40)
        c.text(fx + w + 12, y + 4, small, "text", 26, MUTED)
        fx += w + 12 + c.tw(small, "text", 26) + 48
    sx = PAD
    for st in d.stamps[:4]:
        sx += c.chip(sx, 360, st, col, 12) + 12
    return c.png()
