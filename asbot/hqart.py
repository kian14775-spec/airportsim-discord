"""Staff HQ board pictures (Pillow), shown at the top of the live cards instead of emoji grids.

Look: an airport information display. Dark charcoal panel, white type, signage yellow for headings (the colour of
airport wayfinding signs), one colour per team on a thin stripe. Drawn at 2x (1100 px wide) so it stays sharp in a
Discord card (~550 px). Pure functions: plain data in, PNG bytes out (cards attach them as files).
"""
from __future__ import annotations

import io
from dataclasses import dataclass

from PIL import Image, ImageDraw, ImageFont

W = 1100
BG = (17, 20, 26)
PANEL = (27, 32, 41)
PANEL2 = (34, 40, 51)
LINE = (48, 56, 70)
INK = (240, 242, 245)
MUTED = (150, 158, 172)
DIM = (92, 100, 115)
SIGN = (255, 196, 37)          # airport wayfinding yellow
GOOD = (64, 196, 120)
WARN = (255, 150, 60)
BAD = (240, 80, 80)
TEAM = {"qa": (79, 195, 247), "support": (102, 205, 130), "content": (255, 138, 101), "media": (255, 138, 101),
        "management": (217, 140, 95), None: (180, 186, 196)}
PRIO = {1: BAD, 2: WARN, 3: SIGN, 4: MUTED}


def font(size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.load_default(size=size)


def png(im: Image.Image) -> bytes:
    buf = io.BytesIO()
    im.save(buf, "PNG", optimize=True)
    return buf.getvalue()


def fit(d: ImageDraw.ImageDraw, text: str, size: int, width: int) -> tuple[str, ImageFont.FreeTypeFont]:
    """Same size always (rows line up); a long text is cut with an ellipsis."""
    f = font(size)
    if d.textlength(text, font=f) <= width:
        return text, f
    while text and d.textlength(text + "…", font=f) > width:
        text = text[:-1]
    return text.rstrip() + "…", f


def wrap(d: ImageDraw.ImageDraw, text: str, size: int, width: int, lines: int = 2) -> list[str]:
    """Up to `lines` lines; the last one gets an ellipsis if the text doesn't fit."""
    f, out, cur = font(size), [], ""
    words = text.split()
    while words:
        w = words[0]
        test = f"{cur} {w}".strip()
        if d.textlength(test, font=f) <= width:
            cur = test
            words.pop(0)
            continue
        if not cur:   # one word wider than the line
            cur = fit(d, w, size, width)[0]
            words.pop(0)
        out.append(cur)
        cur = ""
        if len(out) == lines:
            break
    if cur and len(out) < lines:
        out.append(cur)
    elif words and out:
        out[-1] = fit(d, out[-1] + " " + " ".join(words), size, width)[0]
    return out


def bold(d, xy, text, size, fill, **kw):
    d.text(xy, text, font=font(size), fill=fill, stroke_width=1, stroke_fill=fill, **kw)


def header(d: ImageDraw.ImageDraw, title: str, right: str = "", y: int = 0, h: int = 78) -> int:
    d.rectangle((0, y, W, y + h), fill=PANEL)
    d.rectangle((0, y + h - 4, W, y + h), fill=SIGN)
    bold(d, (36, y + h // 2 - 2), title, 34, SIGN, anchor="lm")
    if right:
        d.text((W - 36, y + h // 2 - 2), right, font=font(26), fill=INK, anchor="rm")
    return y + h


# ---------------------------------------------------------------- duty board
@dataclass
class OnDuty:
    name: str
    title: str          # "Senior QA"
    team: str | None
    since: str          # "13:20" (UTC)
    local: str          # "15:20" (their own clock)


def duty_board(people: list[OnDuty], coverage: list[float], now_hour: int, clock: str) -> bytes:
    """people on duty now + average people on per UTC hour over the last 4 weeks."""
    rows = people[:8]
    row_h = 74
    body_h = max(len(rows), 1) * row_h + 24 + (40 if len(people) > 8 else 0)
    cov_h = 270
    im = Image.new("RGB", (W, 78 + body_h + cov_h), BG)
    d = ImageDraw.Draw(im)
    y = header(d, "ON DUTY NOW", clock)
    y += 12
    if not rows:
        d.rounded_rectangle((24, y, W - 24, y + row_h - 10), 10, fill=PANEL)
        d.text((W // 2, y + (row_h - 10) // 2), "No one is signed on right now", font=font(28), fill=MUTED, anchor="mm")
        y += row_h
    for p in rows:
        d.rounded_rectangle((24, y, W - 24, y + row_h - 10), 10, fill=PANEL)
        d.rounded_rectangle((24, y, 34, y + row_h - 10), 4, fill=TEAM.get(p.team, TEAM[None]))
        name, f = fit(d, p.name, 30, 330)
        d.text((56, y + 18), name, font=f, fill=INK, stroke_width=1, stroke_fill=INK)
        title, f2 = fit(d, p.title, 22, 250)
        d.text((410, y + 23), title, font=f2, fill=MUTED)
        d.text((700, y + 23), f"on since {p.since}", font=font(22), fill=INK)
        d.text((W - 48, y + 23), f"{p.local} their time", font=font(22), fill=MUTED, anchor="ra")
        y += row_h
    if len(people) > 8:
        d.text((40, y), f"+ {len(people) - 8} more on duty", font=font(22), fill=MUTED)
        y += 40
    y += 12
    # coverage: one bar per UTC hour, height = average people on
    d.rectangle((0, y, W, y + cov_h), fill=PANEL)
    empty = [h for h in range(24) if (coverage[h] if h < len(coverage) else 0) <= 0]
    bold(d, (36, y + 30), "WHEN THE CREW IS USUALLY ON", 22, SIGN, anchor="lm")
    fresh = not any(v > 0 for v in coverage)
    note = "no shifts yet" if fresh else "every hour covered" if not empty else f"{len(empty)} h with nobody on"
    d.text((W - 36, y + 30), f"last 4 weeks · UTC · {note}", font=font(20), fill=MUTED, anchor="rm")
    top, base = y + 78, y + cov_h - 50
    left, right = 36, W - 36
    step = (right - left) / 24
    peak = max(max(coverage, default=0), 2.0)
    for h in range(24):
        v = coverage[h] if h < len(coverage) else 0
        x0 = left + h * step + 4
        x1 = left + (h + 1) * step - 4
        if v <= 0:
            d.rounded_rectangle((x0, base - 4, x1, base), 2, fill=LINE)
        else:
            bh = max(8, (base - top) * v / peak)
            d.rounded_rectangle((x0, base - bh, x1, base), 4, fill=SIGN if h != now_hour else INK)
        if h % 3 == 0:
            d.text(((x0 + x1) / 2, base + 12), f"{h:02d}", font=font(18), fill=MUTED, anchor="ma")
    if fresh:
        d.text((W // 2, (top + base) / 2), "Bars appear here as the crew signs on", font=font(24), fill=DIM,
               anchor="mm")
    nx = left + now_hour * step + step / 2
    d.polygon([(nx - 8, top - 22), (nx + 8, top - 22), (nx, top - 10)], fill=INK)
    d.text((nx, top - 26), "now", font=font(16), fill=INK, anchor="mb")
    return png(im)


# ---------------------------------------------------------------- control tower
@dataclass
class TowerState:
    open_by_sev: dict[int, int]       # {1: 0, 2: 1, 3: 2, 4: 0}
    on_duty: int
    y_incidents: int
    y_resolved: int
    y_tickets_in: int
    y_tickets_closed: int
    y_bugs: int
    y_timeouts: int


def tower_status(s: TowerState) -> bytes:
    im = Image.new("RGB", (W, 330), BG)
    d = ImageDraw.Draw(im)
    y = header(d, "CONTROL TOWER", f"{s.on_duty} on duty")
    total = sum(s.open_by_sev.values())
    worst = min((k for k, v in s.open_by_sev.items() if v), default=None)
    colour = GOOD if not total else (BAD if worst and worst <= 2 else WARN)
    # status block
    d.rounded_rectangle((24, y + 20, 420, 330 - 24), 14, fill=PANEL)
    d.ellipse((52, y + 60, 100, y + 108), fill=colour)
    bold(d, (122, y + 84), "ALL CLEAR" if not total else f"{total} OPEN", 44, INK, anchor="lm")
    sub = "No open incidents" if not total else " · ".join(f"SEV-{k}: {v}" for k, v in sorted(s.open_by_sev.items()) if v)
    d.text((54, y + 150), sub, font=font(22), fill=MUTED)
    d.text((54, y + 186), "Updates by itself", font=font(18), fill=DIM)
    # yesterday tiles
    bold(d, (450, y + 34), "YESTERDAY", 22, SIGN, anchor="lm")
    tiles = [("Incidents", str(s.y_incidents), f"{s.y_resolved} resolved"),
             ("Tickets", str(s.y_tickets_in), f"{s.y_tickets_closed} closed"),
             ("New bugs", str(s.y_bugs), "QA reports"),
             ("Timeouts", str(s.y_timeouts), "given by the bot")]
    tw = (W - 24 - 450 - 3 * 14) / 4
    for i, (label, big, small) in enumerate(tiles):
        x0 = 450 + i * (tw + 14)
        d.rounded_rectangle((x0, y + 60, x0 + tw, 330 - 24), 12, fill=PANEL2)
        d.text((x0 + 18, y + 78), label, font=font(20), fill=MUTED)
        bold(d, (x0 + 18, y + 108), big, 52, INK)
        d.text((x0 + 18, y + 176), small, font=font(18), fill=DIM)
    return png(im)


# ---------------------------------------------------------------- dev desk
@dataclass
class DevCard:
    code: str
    title: str
    priority: int


def dev_board(cols: dict[str, list[DevCard]]) -> bytes:
    """cols in order: New, Planned, Doing, Ready for update."""
    show = 4
    tallest = min(max((len(v) for v in cols.values()), default=0), show)
    chip = 84
    col_h = 92 + max(tallest, 1) * (chip + 10) + (40 if any(len(v) > show for v in cols.values()) else 10)
    im = Image.new("RGB", (W, 78 + 24 + col_h), BG)
    d = ImageDraw.Draw(im)
    total = sum(len(v) for v in cols.values())
    y = header(d, "DEV BOARD", f"{total} open")
    names = list(cols)
    cw = (W - 48 - (len(names) - 1) * 14) / len(names)
    for i, name in enumerate(names):
        x0 = 24 + i * (cw + 14)
        top = y + 24
        d.rounded_rectangle((x0, top, x0 + cw, top + col_h - 24), 12, fill=PANEL)
        d.text((x0 + 18, top + 22), name, font=font(22), fill=MUTED)
        bold(d, (x0 + cw - 18, top + 14), str(len(cols[name])), 40, INK, anchor="ra")
        cy = top + 80
        for c in cols[name][:show]:
            d.rounded_rectangle((x0 + 12, cy, x0 + cw - 12, cy + chip), 8, fill=PANEL2)
            d.rounded_rectangle((x0 + 12, cy, x0 + 18, cy + chip), 3, fill=PRIO.get(c.priority, MUTED))
            d.text((x0 + 30, cy + 8), c.code, font=font(16), fill=MUTED)
            for j, ln in enumerate(wrap(d, c.title, 19, int(cw - 52))):
                d.text((x0 + 30, cy + 30 + j * 24), ln, font=font(19), fill=INK)
            cy += chip + 10
        more = len(cols[name]) - show
        if more > 0:
            d.text((x0 + 18, cy + 4), f"+ {more} more", font=font(18), fill=MUTED)
        if not cols[name]:
            d.text((x0 + cw / 2, top + 80 + 60), "Empty", font=font(20), fill=DIM, anchor="mm")
    return png(im)


# ---------------------------------------------------------------- sign strip (slim header, like a gate sign)
def sign(code: str, title: str, right: str = "") -> bytes:
    """A slim airport sign: a yellow block with a short code (like a gate number), the title, a note on the right."""
    h = 120
    im = Image.new("RGB", (W, h), PANEL)
    d = ImageDraw.Draw(im)
    d.rectangle((0, h - 5, W, h), fill=SIGN)
    f = font(46)
    bw = max(int(d.textlength(code, font=f)) + 44, 96)
    d.rounded_rectangle((24, 18, 24 + bw, h - 23), 10, fill=SIGN)
    bold(d, (24 + bw / 2, (h - 5) / 2), code, 46, BG, anchor="mm")
    t, tf = fit(d, title.upper(), 40, W - bw - 90 - (int(d.textlength(right, font=font(24))) + 40 if right else 0))
    d.text((24 + bw + 28, (h - 5) / 2), t, font=tf, fill=INK, stroke_width=1, stroke_fill=INK, anchor="lm")
    if right:
        d.text((W - 32, (h - 5) / 2), right, font=font(24), fill=MUTED, anchor="rm")
    return png(im)
