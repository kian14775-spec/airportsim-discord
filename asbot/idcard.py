"""The crew ID card picture (Pillow, drawn by the bot, no AI, no cost). Styled like an airport crew badge.

    png = render(CardData(...))   -> bytes

Redrawn on demand, so it is never out of date. Shows only what the plan allows: name, staff number, title,
team colour, local time, start date, who they report to, this week (7 days), streak, Staff of the Week count,
stamps. No real names, ages or countries.
"""
from __future__ import annotations

import io
from dataclasses import dataclass, field

from PIL import Image, ImageDraw, ImageFont

W, H = 760, 460
TEAM_COLOURS = {"qa": (79, 195, 247), "support": (129, 199, 132), "media": (244, 143, 177), None: (232, 163, 61)}
INK, MUTED, PAPER, AMBER = (22, 23, 26), (107, 112, 121), (244, 245, 247), (232, 163, 61)
GREEN, BLUE, GREY = (35, 165, 90), (66, 130, 189), (214, 217, 222)


@dataclass
class CardData:
    name: str
    staff_no: str
    title: str
    team: str | None
    local_time: str
    since: str
    reports_to: str
    week: list[str] = field(default_factory=list)   # 7 x "work" / "leave" / "none" / "future", Monday first
    streak: int = 0
    sotw: int = 0
    miles_month: int = 0
    stamps: list[str] = field(default_factory=list)
    photo: bytes | None = None                       # Roblox headshot PNG, if linked
    former: bool = False


def _font(size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.load_default(size=size)


def _initials(name: str) -> str:
    parts = [p for p in name.replace("_", " ").split() if p]
    return ((parts[0][0] + (parts[1][0] if len(parts) > 1 else parts[0][-1])) if parts else "?").upper()


def _fit(draw: ImageDraw.ImageDraw, text: str, size: int, width: int) -> ImageFont.FreeTypeFont:
    while size > 12 and draw.textlength(text, font=_font(size)) > width:
        size -= 1
    return _font(size)


def render(d: CardData) -> bytes:
    img = Image.new("RGB", (W, H), (30, 31, 34))
    card = Image.new("RGB", (W - 20, H - 20), PAPER)
    dr = ImageDraw.Draw(card)
    cw, ch = card.size
    team = TEAM_COLOURS.get(d.team, AMBER)
    # top band
    dr.rectangle([0, 0, cw, 58], fill=AMBER if not d.former else GREY)
    dr.text((22, 16), "AIRPORT SIMULATOR · CREW", font=_font(24), fill=INK, stroke_width=1, stroke_fill=INK)
    dr.text((cw - 22, 19), d.staff_no, font=_font(22), fill=INK, anchor="ra")
    # team stripe
    dr.rectangle([0, 58, cw, 66], fill=team)
    # photo
    px, py, ps = 24, 90, 150
    dr.rounded_rectangle([px, py, px + ps, py + ps], 14, fill=team)
    if d.photo:
        try:
            ph = Image.open(io.BytesIO(d.photo)).convert("RGBA").resize((ps, ps))
            mask = Image.new("L", (ps, ps), 0)
            ImageDraw.Draw(mask).rounded_rectangle([0, 0, ps, ps], 14, fill=255)
            card.paste(ph, (px, py), mask)
        except Exception:  # noqa: BLE001  (a broken picture never stops the card)
            d.photo = None
    if not d.photo:
        dr.text((px + ps / 2, py + ps / 2), _initials(d.name), font=_font(58), fill=INK, anchor="mm")
    # name + title
    x = px + ps + 26
    tw = cw - x - 22
    dr.text((x, 88), d.name, font=_fit(dr, d.name, 40, tw), fill=INK, stroke_width=1, stroke_fill=INK)
    dr.text((x, 136), d.title + ("  ·  FORMER CREW" if d.former else ""), font=_fit(dr, d.title, 26, tw),
            fill=(138, 97, 0) if not d.former else MUTED)
    rows = [("Local time", d.local_time), ("Crew since", d.since), ("Reports to", d.reports_to),
            ("This month", f"{d.miles_month} Miles")]
    y = 176
    for k, v in rows:
        dr.text((x, y), k, font=_font(18), fill=MUTED)
        dr.text((x + 130, y), v, font=_fit(dr, v, 18, tw - 130), fill=INK)
        y += 26
    # this week
    y = 286
    dr.text((24, y), "THIS WEEK", font=_font(16), fill=MUTED)
    for i, (lab, st) in enumerate(zip("MTWTFSS", (d.week + ["future"] * 7)[:7])):
        cx = 24 + i * 44
        col = {"work": GREEN, "leave": BLUE, "none": GREY}.get(st, PAPER)
        dr.rounded_rectangle([cx, y + 24, cx + 36, y + 60], 8, fill=col, outline=GREY, width=2)
        dr.text((cx + 18, y + 42), lab, font=_font(16), fill=INK if st != "work" else PAPER, anchor="mm")
    # badges on the right
    bx = 24 + 7 * 44 + 24
    if d.streak:
        dr.text((bx, y), "STREAK", font=_font(16), fill=MUTED)
        dr.text((bx, y + 26), f"{d.streak} green week" + ("s" if d.streak != 1 else ""), font=_font(22), fill=INK)
    if d.sotw:
        sx = bx + 200
        dr.text((sx, y), "STAFF OF THE WEEK", font=_font(16), fill=MUTED)
        dr.text((sx, y + 26), f"x {d.sotw}", font=_font(24), fill=(138, 97, 0), stroke_width=1, stroke_fill=(138, 97, 0))
    # stamps
    y = 372
    sx = 24
    for st in d.stamps[:5]:
        f = _font(16)
        w = dr.textlength(st, font=f) + 24
        if sx + w > cw - 20:
            break
        dr.rounded_rectangle([sx, y, sx + w, y + 32], 16, outline=team, width=3)
        dr.text((sx + w / 2, y + 16), st, font=f, fill=INK, anchor="mm")
        sx += w + 10
    if not d.stamps:
        dr.text((24, y + 6), "Stamps show up here as you earn them.", font=_font(16), fill=MUTED)
    img.paste(card, (10, 10))
    out = io.BytesIO()
    img.save(out, "PNG", optimize=True)
    return out.getvalue()
