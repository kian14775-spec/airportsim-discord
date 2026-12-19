"""Staff HQ v3 pictures, the "ops console" look (2026-12-05, Kian: no yellow, futuristic, like real analytics).

Dark navy ground, one cyan accent, green = live, orange/red only for problems. No emojis, no banners.
Drawn at 2x and scaled down so edges stay smooth. Each function takes plain data and returns PNG bytes
(about 40-80 ms, so a redraw after every change is cheap on Railway's free plan).
"""
from __future__ import annotations

import io
import math
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFont

FONTS = Path(__file__).resolve().parents[1] / "assets" / "fonts"
S = 2
W = 1100
ART_V = 7       # raise when the look of a picture changes: cards that only redraw on new data (Safety desk) follow
PAD = 32

BG = (10, 15, 22)
PANEL = (16, 23, 33)
PANEL2 = (22, 31, 45)
LINE = (33, 45, 62)
INK = (234, 240, 246)
MUTED = (138, 151, 168)
DIM = (82, 95, 113)
CYAN = (91, 211, 245)
GREEN = (52, 211, 153)
ORANGE = (251, 146, 60)
RED = (248, 113, 113)
TEAM = {"qa": (96, 165, 250), "support": (52, 211, 153), "media": (251, 113, 133), "dev": (167, 139, 250)}
TEAM_NAME = {"qa": "QUALITY ASSURANCE", "support": "PLAYER SUPPORT", "media": "MEDIA", "dev": "DEVELOPERS"}
TEAM_ORDER = ("qa", "support", "media", "dev", None)
DAYS = ("MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN")


@lru_cache(None)
def _font(kind: str, size: int) -> ImageFont.FreeTypeFont:
    name = {"label": "Michroma-Regular.ttf", "num": "Montserrat-Bold.ttf", "text": "RobotoCondensed-Regular.ttf"}[kind]
    try:
        return ImageFont.truetype(str(FONTS / name), size * S)
    except OSError:
        return ImageFont.load_default(size=size * S)


def team_colour(team: str | None) -> tuple:
    return TEAM.get(team or "", MUTED)


class Canvas:
    """Design units are 1100 px wide; everything is multiplied by S when drawn."""

    def __init__(self, h: int, w: int = W):
        self.w, self.h = w, h
        self.im = Image.new("RGB", (w * S, h * S), BG)
        self.d = ImageDraw.Draw(self.im, "RGBA")
        self.pulses: list[tuple] = []
        self.radars: list[tuple] = []

    def rect(self, x, y, w, h, fill=None, outline=None, r=12, width=1):
        self.d.rounded_rectangle([x * S, y * S, (x + w) * S - 1, (y + h) * S - 1], radius=r * S,
                                 fill=fill, outline=outline, width=width * S)

    def line(self, pts, fill, width=1):
        self.d.line([(x * S, y * S) for x, y in pts], fill=fill, width=max(1, int(width * S)), joint="curve")

    def dot(self, x, y, r, fill, ring=None):
        self.d.ellipse([(x - r) * S, (y - r) * S, (x + r) * S, (y + r) * S], fill=fill, outline=ring,
                       width=S if ring else 0)

    def text(self, x, y, s, kind, size, fill, anchor="lm"):
        self.d.text((x * S, y * S), s, font=_font(kind, size), fill=fill, anchor=anchor)

    def tw(self, s, kind, size) -> float:
        return self.d.textlength(s, font=_font(kind, size)) / S

    def fit(self, s, kind, size, maxw) -> str:
        if self.tw(s, kind, size) <= maxw:
            return s
        while s and self.tw(s + "…", kind, size) > maxw:
            s = s[:-1]
        return s.rstrip() + "…"

    def chip(self, x, y, label, colour, size=13) -> float:
        """Outlined pill, centred on y. Returns its width."""
        w = self.tw(label, "label", size) + 22
        self.rect(x, y - 13, w, 26, fill=colour + (28,), outline=colour + (150,), r=13)
        self.text(x + w / 2, y + 1, label, "label", size, colour, anchor="mm")
        return w

    def panel(self, x, y, w, h, title="", right=""):
        self.rect(x, y, w, h, fill=PANEL, outline=LINE, r=16)
        if title:
            self.text(x + 22, y + 30, title, "label", 13, MUTED)
        if right:
            self.text(x + w - 22, y + 30, right, "text", 19, MUTED, anchor="rm")

    def header(self, title, right="", sample=False, live=False) -> int:
        self.text(PAD, 46, title, "label", 22, INK)
        x = self.w - PAD
        if right:
            self.text(x, 46, right, "num", 26, INK, anchor="rm")
            x -= self.tw(right, "num", 26) + 16
        if live:
            self.pulse(x - 6, 46, 6, GREEN)
            x -= 28
        if sample:
            self.text(x, 47, "SAMPLE DATA", "label", 11, DIM, anchor="rm")
        self.line([(PAD, 88), (self.w - PAD, 88)], LINE)
        return 108

    def png(self) -> bytes:
        im = self.im.resize((self.w, self.h), Image.LANCZOS).convert("RGB")
        # v4 live boards: 256 colours look the same on these flat dark cards and are ~60% smaller, so a board can
        # redraw every minute for cents a month (Railway egress)
        im = im.quantize(colors=256, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
        buf = io.BytesIO()
        im.save(buf, "PNG", optimize=True)
        return buf.getvalue()

    # ---- moving parts (the picture is saved as a short looping GIF, so a board never looks frozen) ----
    def pulse(self, x, y, r, colour):
        """A dot with a ring that keeps spreading out: "this is live"."""
        self.dot(x, y, r, colour)
        self.pulses.append((x, y, r, colour))

    def radar(self, x, y, r, blips=()):
        """A radar screen: rings, a soft green beam that turns once per loop, and a blip per (angle, distance 0-1,
        colour) that lights up when the beam passes it and then fades. The rings are drawn once; the beam and the
        blips are the moving part."""
        for k in (1, 2 / 3, 1 / 3):
            rr = r * k
            self.d.ellipse([(x - rr) * S, (y - rr) * S, (x + rr) * S, (y + rr) * S],
                           fill=(13, 30, 30) if k == 1 else None, outline=GREEN + (70 if k == 1 else 38,), width=S)
        self.line([(x - r, y), (x + r, y)], GREEN + (30,))
        self.line([(x, y - r), (x, y + r)], GREEN + (30,))
        self.radars.append((x, y, r, list(blips)))

    def _radar_frame(self, fr: Image.Image, t: float) -> None:
        for x, y, r, blips in self.radars:
            box = (int((x - r - 8) * S), int((y - r - 8) * S), int((x + r + 8) * S) + 1, int((y + r + 8) * S) + 1)
            patch = self.im.crop(box).convert("RGBA")
            cx, cy = x * S - box[0], y * S - box[1]
            rr = (r - 1) * S
            lead = 360 * t - 90                                  # the beam starts at the top and turns clockwise
            beam = Image.new("RGBA", patch.size, (0, 0, 0, 0))
            bd = ImageDraw.Draw(beam)
            for i in range(8):                                   # the trail: strongest right behind the beam
                bd.pieslice([cx - rr, cy - rr, cx + rr, cy + rr], lead - 64 + i * 8, lead, fill=GREEN + (11,))
            ex = cx + rr * math.cos(math.radians(lead))
            ey = cy + rr * math.sin(math.radians(lead))
            bd.line([(cx, cy), (ex, ey)], fill=GREEN + (150,), width=S)
            patch = Image.alpha_composite(patch, beam)
            d = ImageDraw.Draw(patch, "RGBA")
            for ang, dist, col in blips:
                since = ((lead + 90) - ang) % 360 / 360          # 0 = the beam just passed it, 1 = it comes back
                glow = (1 - since) ** 2
                bx = cx + rr * dist * math.cos(math.radians(ang - 90))
                by = cy + rr * dist * math.sin(math.radians(ang - 90))
                d.ellipse([bx - 9 * S, by - 9 * S, bx + 9 * S, by + 9 * S], fill=col + (int(60 * glow),))
                d.ellipse([bx - 4 * S, by - 4 * S, bx + 4 * S, by + 4 * S], fill=col + (int(110 + 145 * glow),))
            self._paste(fr, patch.convert("RGB"), box)

    def gif(self, frames: int = 12, ms: int = 160) -> bytes:
        """The picture as a looping GIF. Only the small moving parts differ between frames, so the file stays small
        (the static part is stored once) and drawing costs one resize plus a few tiny patches."""
        if not (self.pulses or self.radars):
            return self.png()
        base = self.im.resize((self.w, self.h), Image.LANCZOS).convert("RGB")
        rgb = []
        for k in range(frames):
            t = k / frames
            fr = base.copy()
            self._radar_frame(fr, t)                            # a radar beam is there in every frame, the first too
            rgb.append(fr)
            for x, y, r, col in self.pulses if k else ():
                reach = r * 3.2
                box = (int((x - reach) * S), int((y - reach) * S), int((x + reach) * S) + 1, int((y + reach) * S) + 1)
                patch = self.im.crop(box)
                d = ImageDraw.Draw(patch, "RGBA")
                ease = 1 - (1 - t) ** 2                      # quick at first, then it drifts out: calm, not a blink
                rr = r * (1 + 1.6 * ease) * S
                cx, cy = x * S - box[0], y * S - box[1]
                d.ellipse([cx - rr, cy - rr, cx + rr, cy + rr], outline=col + (int(130 * (1 - t)),), width=max(2, S))
                d.ellipse([cx - r * S, cy - r * S, cx + r * S, cy + r * S], fill=col)
                self._paste(fr, patch, box)
        # every frame, the first one too, goes through the SAME colour mapping: else the still parts (all the white
        # text) come out a shade different in frame 1 and the whole picture flickers once per loop
        first = rgb[0].quantize(colors=255, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
        out = [fr.quantize(palette=first, dither=Image.Dither.NONE) for fr in rgb]
        # a GIF frame is one rectangle, and the moving parts sit far apart: so every pixel that did not change since
        # the frame before becomes "see-through" (index 255, kept free above). Long see-through runs cost nearly nothing.
        slim = [out[0]]
        for prev, cur in zip(out, out[1:]):
            same = ImageChops.difference(Image.frombytes("L", cur.size, cur.tobytes()),       # same colour number
                                         Image.frombytes("L", prev.size, prev.tobytes())).point(
                lambda v: 0 if v else 255)
            d = cur.copy()
            d.paste(255, mask=same)
            slim.append(d)
        buf = io.BytesIO()
        slim[0].save(buf, "GIF", save_all=True, append_images=slim[1:], loop=0, disposal=1, transparency=255,
                     duration=ms, optimize=False)
        return buf.getvalue()

    def _paste(self, frame: Image.Image, patch: Image.Image, box: tuple) -> None:
        """A patch drawn at 2x goes back into the 1x frame (box is in 2x pixels, snapped to whole 1x pixels)."""
        x0, y0 = box[0] // S, box[1] // S
        x1, y1 = -(-box[2] // S), -(-box[3] // S)
        full = self.im.crop((x0 * S, y0 * S, x1 * S, y1 * S))
        full.paste(patch, (box[0] - x0 * S, box[1] - y0 * S))
        frame.paste(full.resize((x1 - x0, y1 - y0), Image.LANCZOS).convert("RGB"), (x0, y0))


def ago(hours: float | None) -> tuple[str, tuple]:
    if hours is None:
        return "never", RED
    if hours < 1:
        return "now", GREEN
    if hours < 24:
        return f"{int(hours)}h ago", INK
    days = int(hours // 24)
    return f"{days}d ago", RED if days >= 10 else ORANGE if days >= 5 else INK


def hh(h: int) -> str:
    return f"{h % 24:02d}:00"


# ---------------------------------------------------------------- the dashboard (#dashboard, live)
@dataclass
class Dept:
    """One department: what came in, what waits for a second name, what got done."""
    name: str                   # "Quality Assurance"
    team: str                   # qa / support / media
    todo: int
    sign: int
    done: int                   # finished tasks this week
    line: str = ""              # "Longest wait: 5 hours"
    late: bool = False          # over the goal of the department: the line turns orange


@dataclass
class Here:
    name: str
    team: str | None
    doing: str = ""             # "Testing fixes"


@dataclass
class Board:
    clock: str                  # "14:33 UTC"
    depts: list[Dept]
    here: list[Here]


DESK_W = 820                    # pictures people open on a phone are narrower, so the words stay big
DASH_COLS = ((494, "to do"), (620, "to sign"), (780, "done this week"))


def dashboard(b: Board) -> bytes:
    """Three departments, three numbers each, and who is here. Nothing to learn: it reads like a score board."""
    row_h, here = 100, b.here[:6]
    here_h = 40 + max(1, (len(here) + 1) // 2) * 44 + (30 if len(b.here) > 6 else 0)
    c = Canvas(104 + 34 + row_h * len(b.depts) + 20 + here_h + 24, DESK_W)
    c.text(PAD, 48, "DASHBOARD", "label", 22, INK)
    c.text(c.w - PAD, 48, b.clock, "num", 24, MUTED, anchor="rm")
    c.pulse(c.w - PAD - c.tw(b.clock, "num", 24) - 20, 48, 6, GREEN)
    y = 92
    for x, label in DASH_COLS:
        c.text(x, y + 10, label, "text", 21, MUTED, anchor="rm")
    y += 34
    for d in b.depts:
        col = team_colour(d.team)
        c.rect(PAD - 12, y, c.w - 2 * PAD + 24, row_h - 12, fill=PANEL, r=14)
        c.dot(PAD + 14, y + 32, 7, col)
        c.text(PAD + 36, y + 32, c.fit(d.name, "num", 25, 372), "num", 25, INK)
        c.text(PAD + 36, y + 64, c.fit(d.line or "Nothing waits", "text", 21, 350), "text", 21, ORANGE if d.late else MUTED)
        for (x, _), n, hot in zip(DASH_COLS, (d.todo, d.sign, d.done), (False, False, True)):
            c.text(x, y + 44, str(n), "num", 34, DIM if not n else GREEN if hot else INK, anchor="rm")
        y += row_h
    y += 8
    c.text(PAD, y + 22, "HERE NOW", "label", 13, MUTED)
    if not here:
        c.text(PAD, y + 62, "Nobody right now. Press Start and be the first.", "text", 23, MUTED)
    half = (c.w - 2 * PAD) / 2
    for i, p in enumerate(here):
        x, yy = PAD + (i % 2) * half, y + 62 + (i // 2) * 44
        c.pulse(x + 8, yy, 5, GREEN)
        name = c.fit(p.name, "num", 21, 190)
        c.text(x + 26, yy, name, "num", 21, INK)
        left = x + 26 + c.tw(name, "num", 21) + 12
        if p.doing and x + half - 16 - left > 60:
            c.text(left, yy, c.fit(p.doing, "text", 20, x + half - 16 - left), "text", 20, team_colour(p.team))
    if len(b.here) > 6:
        c.text(PAD, y + here_h - 14, f"and {len(b.here) - 6} more", "text", 20, MUTED)
    return c.gif()


# ---------------------------------------------------------------- the picture in #start-here
def start_art(depts: list[tuple[str, str, str]], ranks: list[tuple[str, str]]) -> bytes:
    """How staff works in one look: three departments with their one question, and four steps up."""
    step_h = 188
    c = Canvas(34 + 62 * len(depts) + 22 + step_h + 30, DESK_W)
    y = 34
    for name, line, team in depts:
        c.dot(PAD + 10, y + 26, 8, team_colour(team))
        c.text(PAD + 36, y + 26, name, "num", 25, INK)
        c.text(c.w - PAD, y + 26, line, "text", 23, MUTED, anchor="rm")
        y += 62
    y += 22
    base, n, low = y + step_h, len(ranks), 82
    w = (c.w - 2 * PAD - (n - 1) * 10) / n
    for i, (name, verb) in enumerate(ranks):
        h = low + i * (step_h - low) / max(1, n - 1)
        x = PAD + i * (w + 10)
        shade = 40 + round(150 * i / max(1, n - 1))
        c.rect(x, base - h, w, h, fill=PANEL2, r=12)
        c.rect(x, base - h, w, 5, fill=CYAN + (shade,), r=2)
        c.text(x + 18, base - h + 30, c.fit(name, "num", 21, w - 30), "num", 21, INK)
        c.text(x + 18, base - h + 56, c.fit(verb, "text", 20, w - 30), "text", 20, MUTED)
    return c.png()


# ---------------------------------------------------------------- Roster (leaders, private view)
@dataclass
class RosterRow:
    name: str
    team: str | None
    rank: str
    local: str
    usual: list[int]                # 24 flags, UTC
    last_work_h: float | None
    week: tuple[int, int]           # (active days, needed)
    status: str = "off"             # on / off / leave


def roster(rows: list[RosterRow], now_hour: float, sample: bool = False) -> bytes:
    groups = [(t, [r for r in rows if r.team == t]) for t in TEAM_ORDER]
    groups = [(t, g) for t, g in groups if g]
    h = 108 + 40 + sum(44 + 52 * len(g) for _, g in groups) + PAD
    c = Canvas(h)
    on = sum(1 for r in rows if r.status == "on")
    y = c.header("EVERYONE", f"{len(rows)} staff, {on} here now", sample)
    cols = {"name": PAD + 34, "rank": 300, "local": 470, "usual": 560, "last": 900, "week": c.w - PAD - 8}
    for k, label in (("name", "NAME"), ("rank", "RANK"), ("local", "TIME"), ("usual", "USUALLY HERE (UTC)"),
                     ("last", "LAST WORK")):
        c.text(cols[k], y + 8, label, "label", 11, DIM)
    c.text(cols["week"], y + 8, "WEEK", "label", 11, DIM, anchor="rm")
    y += 40
    uw = 310
    for team, g in groups:
        col = team_colour(team)
        c.text(PAD, y + 22, TEAM_NAME.get(team or "", "OTHER"), "label", 12, col)
        c.line([(PAD + c.tw(TEAM_NAME.get(team or "", "OTHER"), "label", 12) + 14, y + 22), (c.w - PAD, y + 22)], LINE)
        y += 44
        for r in g:
            cy = y + 24
            c.rect(PAD, y + 2, c.w - 2 * PAD, 46, fill=PANEL, r=10)
            dot = {"on": GREEN, "leave": DIM, "quiet": ORANGE}.get(r.status, None)
            if dot:
                c.dot(PAD + 16, cy, 5.5, dot)
            else:
                c.dot(PAD + 16, cy, 5.5, None, ring=DIM)
            c.text(cols["name"], cy, c.fit(r.name, "num", 19, 250), "num", 19, INK)
            c.text(cols["rank"], cy, "On leave" if r.status == "leave" else r.rank, "text", 19,
                   MUTED if r.status != "leave" else DIM)
            c.text(cols["local"], cy, r.local, "text", 19, INK)
            cw = uw / 24
            for i, f in enumerate(r.usual):
                c.rect(cols["usual"] + i * cw + 1, cy - 9, cw - 2, 18, fill=(col + (200,)) if f else PANEL2, r=2)
            nx = cols["usual"] + now_hour / 24 * uw
            c.line([(nx, cy - 14), (nx, cy + 14)], INK, 1.5)
            text, tcol = ("on leave", DIM) if r.status == "leave" else ago(r.last_work_h)
            c.text(cols["last"], cy, text, "text", 19, tcol)
            d, need = r.week
            c.text(cols["week"], cy, f"{d}/{need}", "num", 19,
                   GREEN if d >= need else (DIM if r.status == "leave" else ORANGE if d else RED), anchor="rm")
            y += 52
    return c.png()


# ---------------------------------------------------------------- Coverage map (4 weeks)
def coverage_map(avg: list[list[float]], usual: list[int], sample: bool = False) -> bytes:
    """avg = 7 x 24 average people on (UTC, last 4 weeks); usual = people usually on per hour (profiles)."""
    h = 108 + 470 + PAD
    c = Canvas(h)
    y = c.header("BUSY HOURS", "last 4 weeks", sample)
    c.panel(PAD, y, c.w - 2 * PAD, 470, "HOW MANY PEOPLE ARE HERE, PER HOUR (UTC)", "")
    gx, gy = PAD + 80, y + 64
    cw = (c.w - 2 * PAD - 80 - 22) / 24
    ch = 34
    top = max(1.0, max(max(r) for r in avg))
    for di in range(7):
        c.text(PAD + 22, gy + di * (ch + 6) + ch / 2, DAYS[di], "label", 11, DIM)
        for hi in range(24):
            v = avg[di][hi]
            x, yy = gx + hi * cw + 2, gy + di * (ch + 6)
            if v <= 0.05:
                c.rect(x, yy, cw - 4, ch, fill=RED + (34,), outline=RED + (120,), r=4)
            else:
                c.rect(x, yy, cw - 4, ch, fill=CYAN + (int(50 + 205 * min(1, v / top)),), r=4)
    ry = gy + 7 * (ch + 6) + 18
    c.text(PAD + 22, ry + 16, "PLAN", "label", 11, DIM)
    for hi in range(24):
        x = gx + hi * cw + 2
        n = usual[hi]
        c.rect(x, ry, cw - 4, 32, outline=(CYAN if n else RED) + (170,), r=4)
        c.text(x + (cw - 4) / 2, ry + 16, str(n), "text", 16, INK if n else RED, anchor="mm")
        if hi % 3 == 0:
            c.text(x + (cw - 4) / 2, ry + 54, f"{hi:02d}", "text", 15, DIM, anchor="mm")
    # biggest hole in the plan (wraps past midnight)
    best, cur, start, bstart = 0, 0, 0, 0
    for i in range(48):
        if usual[i % 24] == 0:
            if cur == 0:
                start = i
            cur += 1
            if cur > best and cur <= 24:
                best, bstart = cur, start
        else:
            cur = 0
    msg = (f"Nobody is usually here from {hh(bstart)} to {hh(bstart + best)} UTC. Look for people who are."
           if best else "Somebody is usually here in every hour")
    c.text(PAD + 22, y + 470 - 28, msg, "text", 20, ORANGE if best else GREEN)
    return c.png()


# ---------------------------------------------------------------- Safety desk status (#safety-desk)
@dataclass
class TowerState:
    open_by_sev: dict[int, int]       # {1: 0, 2: 1, 3: 2}
    on_duty: int
    y_incidents: int
    y_resolved: int
    y_tickets_in: int
    y_tickets_closed: int
    y_bugs: int
    y_timeouts: int
    y_label: str = "YESTERDAY"          # "YESTERDAY, 9 DEC"
    blips: list = field(default_factory=list)   # (incident id, sev) per open incident: its dot on the radar


SEV_COL = {1: RED, 2: ORANGE, 3: CYAN}
SEV_WORD = {1: "VERY SERIOUS", 2: "SERIOUS", 3: "SMALL"}


def tower_status(s: TowerState, sample: bool = False) -> bytes:
    h = 108 + 196 + PAD
    c = Canvas(h)
    y = c.header("SAFETY DESK", f"{s.on_duty} here now", sample, live=True)
    total = sum(s.open_by_sev.values())
    worst = min((k for k, v in s.open_by_sev.items() if v), default=None)
    col = GREEN if not total else SEV_COL.get(worst, ORANGE)
    c.rect(PAD, y, 400, 196, fill=PANEL, outline=LINE, r=16)
    # the radar: the beam turns all the time, every open incident is a dot in its severity colour
    # (the same incident always sits in the same place: its number decides the spot)
    c.radar(PAD + 100, y + 98, 74, [((i * 137) % 360, 0.3 + ((i * 53) % 60) / 100, SEV_COL.get(sev, CYAN))
                                    for i, sev in s.blips[:12]])
    tx = PAD + 196
    c.text(tx, y + 44, "RIGHT NOW", "label", 12, MUTED)
    c.text(tx, y + 92, "ALL CLEAR" if not total else f"{total} OPEN", "num", 30, col if total else INK)
    if total:
        cx, cy = tx, y + 138
        for k in (1, 2, 3):
            if s.open_by_sev.get(k):
                label = f"{s.open_by_sev[k]} {SEV_WORD[k]}"
                if cx + c.tw(label, "label", 11) + 22 > PAD + 388:       # the next chip starts a new row
                    cx, cy = tx, cy + 32
                cx += c.chip(cx, cy, label, SEV_COL[k], 11) + 8
    else:
        c.text(tx, y + 134, "Nothing is wrong", "text", 20, MUTED)
    tiles = [("ALARMS", s.y_incidents, f"{s.y_resolved} of them solved"),
             ("NEW TICKETS", s.y_tickets_in, f"{s.y_tickets_closed} closed"),
             ("NEW BUGS", s.y_bugs, "found by testers"), ("TIME-OUTS", s.y_timeouts, "given by the bot")]
    x0 = PAD + 400 + 16
    c.text(x0, y + 12, s.y_label, "label", 12, MUTED)
    tw = (c.w - PAD - x0 - 3 * 12) / 4
    for i, (label, n, sub) in enumerate(tiles):
        x = x0 + i * (tw + 12)
        c.rect(x, y + 30, tw, 166, fill=PANEL, outline=LINE, r=14)
        c.text(x + 16, y + 58, label, "label", 10, MUTED)
        c.text(x + 16, y + 112, str(n), "num", 42, INK)
        c.text(x + 16, y + 166, c.fit(sub, "text", 17, tw - 28), "text", 17, MUTED)
    return c.gif(frames=24, ms=110)                              # a full turn of the beam in about 2.6 seconds


# ---------------------------------------------------------------- the next update (#next-update)
@dataclass
class UpdateRow:
    name: str                           # "Quality Assurance"
    team: str
    state: str                          # signed / notyet / waits / idle (nothing on the list yet) / closed
    word: str                           # "Ready", "Not yet", "Waits"
    line: str                           # "6 of 9 are tested", "Signed by Velar"


UPD_COL = {"signed": GREEN, "notyet": ORANGE, "waits": INK, "closed": DIM}


def update_board(ready: int, rows: list[UpdateRow]) -> bytes:
    """What is ready for the next update, and a green tick for every department that says its part is done."""
    row_h = 92
    c = Canvas(92 + row_h * len(rows) + 14, DESK_W)
    label = f"{ready} thing{'' if ready == 1 else 's'} ready"
    c.text(PAD, 48, "NEXT UPDATE", "label", 22, INK)
    c.text(c.w - PAD, 48, label, "num", 24, INK if ready else MUTED, anchor="rm")
    c.pulse(c.w - PAD - c.tw(label, "num", 24) - 20, 48, 6, GREEN)
    y = 92
    for r in rows:
        col = UPD_COL.get(r.state, INK)
        c.rect(PAD - 12, y, c.w - 2 * PAD + 24, row_h - 12, fill=PANEL, r=14)
        _tick(c, PAD + 24, y + 40, 19, r.state == "signed", GREEN)
        wide = c.tw(r.word, "num", 25) if r.word else 0
        room = c.w - 2 * PAD - 64 - wide - 24
        c.text(PAD + 64, y + 28, c.fit(r.name, "num", 25, room), "num", 25, DIM if r.state == "closed" else INK)
        c.text(PAD + 64, y + 58, c.fit(r.line, "text", 21, room), "text", 21, MUTED)
        if r.word:
            c.text(c.w - PAD, y + 40, r.word, "num", 25, col, anchor="rm")
        y += row_h
    return c.gif()


# ---------------------------------------------------------------- Dev board (#dev-desk)
@dataclass
class DevCard:
    code: str
    title: str
    priority: int                       # 0 = not shown (testers don't need it, the bot picks the order)


PRIO_COL = {1: RED, 2: ORANGE, 3: CYAN, 4: MUTED}


def wrap(c: Canvas, text: str, kind: str, size: int, width: float, lines: int = 2) -> list[str]:
    words, out, cur = text.split(), [], ""
    for w in words:
        nxt = f"{cur} {w}".strip()
        if c.tw(nxt, kind, size) <= width:
            cur = nxt
            continue
        if cur:
            out.append(cur)
        cur = w
        if len(out) == lines:
            break
    if cur and len(out) < lines:
        out.append(cur)
    if len(out) == lines and " ".join(out) != " ".join(words):
        out[-1] = c.fit(out[-1] + " …", kind, size, width)
    return [c.fit(x, kind, size, width) for x in out[:lines]]


def dev_board(cols: dict[str, list[DevCard]], sample: bool = False, title: str = "DEV BOARD",
              right: str | None = None) -> bytes:
    """cols in order, e.g. New, Planned, Doing, Ready. The QA test board is the same drawing with its own title."""
    show, card_h = 4, 92
    tallest = min(max((len(v) for v in cols.values()), default=0), show)
    more = any(len(v) > show for v in cols.values())
    col_h = 66 + max(tallest, 1) * (card_h + 10) + (34 if more else 6)
    c = Canvas(108 + col_h + PAD)
    total = sum(len(v) for v in cols.values())
    y = c.header(title, f"{total} open" if right is None else right, sample)
    names = list(cols) or ["New"]
    cw = (c.w - 2 * PAD - (len(names) - 1) * 14) / len(names)
    for i, name in enumerate(names):
        x = PAD + i * (cw + 14)
        items = cols.get(name, [])
        c.rect(x, y, cw, col_h, fill=PANEL, outline=LINE, r=16)
        c.text(x + 18, y + 32, c.fit(name, "num", 22, cw - 90), "num", 22, INK)
        c.text(x + cw - 18, y + 32, str(len(items)), "num", 24, INK if items else MUTED, anchor="rm")
        cy = y + 62
        for it in items[:show]:
            c.rect(x + 12, cy, cw - 24, card_h, fill=PANEL2, r=10)
            c.text(x + 26, cy + 22, it.code, "text", 16, MUTED)
            if it.priority:
                pc = PRIO_COL.get(it.priority, MUTED)
                c.chip(x + cw - 26 - (c.tw(f"P{it.priority}", "label", 11) + 22), cy + 22, f"P{it.priority}", pc, 11)
            for j, ln in enumerate(wrap(c, it.title, "text", 19, cw - 52)):
                c.text(x + 26, cy + 50 + j * 24, ln, "text", 19, INK)
            cy += card_h + 10
        if len(items) > show:
            c.text(x + 18, cy + 10, f"+ {len(items) - show} more", "text", 18, MUTED)
        if not items:
            c.text(x + cw / 2, y + 62 + card_h / 2, "Empty", "text", 19, DIM, anchor="mm")
    return c.png()


# ---------------------------------------------------------------- the strip on top of My Desk: who you are, your week
@dataclass
class Strip:
    name: str
    title: str                          # "Senior QA Tester"
    team: str | None = None             # picture team key (support / qa / content)
    days: int = 0
    need_days: int = 0                  # 0 = no week to show (Kian, Dalz)
    chats: int = 0
    need_chats: int = 0
    path: str = ""                      # "To Senior" / "Training"
    path_text: str = ""                 # "12 of 20 tasks, 18 of 30 days"


STRIP_H = 168


def _tick(c: Canvas, x, y, r, done: bool, col) -> None:
    if done:
        c.dot(x, y, r, col + (255,))
        c.line([(x - r * .42, y + r * .02), (x - r * .1, y + r * .34), (x + r * .46, y - r * .32)], BG, 4)
    else:
        c.d.ellipse([(x - r) * S, (y - r) * S, (x + r) * S, (y + r) * S], outline=LINE, width=3 * S)


def desk_strip(p: Strip) -> bytes:
    """One calm strip: your name and rank, a tick for every day with a finished task, your messages, your way up.
    Drawn every time My Desk opens, so it is small and quick (a PNG, no moving parts)."""
    c = Canvas(STRIP_H, DESK_W)
    col = team_colour(p.team) if p.team else CYAN
    c.rect(0, 0, c.w, c.h, fill=PANEL, r=0)
    right = c.w - PAD
    if p.need_chats:
        big = str(min(p.chats, p.need_chats))
        of = f"/{p.need_chats}"
        ok = p.chats >= p.need_chats
        wide = max(c.tw(big, "num", 40) + c.tw(of, "num", 24), c.tw("messages", "text", 24))
        x0 = right - wide
        c.text(x0, 60, big, "num", 40, GREEN if ok else INK)
        c.text(x0 + c.tw(big, "num", 40) + 2, 66, of, "num", 24, MUTED)
        c.text(x0, 106, "messages", "text", 24, MUTED)
        right = x0 - 46
    if p.need_days:
        r, gap = 21, 14
        wide = p.need_days * 2 * r + (p.need_days - 1) * gap
        x0 = right - wide
        for i in range(p.need_days):
            _tick(c, x0 + r + i * (2 * r + gap), 58, r, i < p.days, GREEN if p.days >= p.need_days else col)
        c.text(x0, 106, f"{min(p.days, p.need_days)} of {p.need_days} days", "text", 24, MUTED)
        right = x0 - 40
    c.text(PAD, 54, c.fit(p.name, "num", 34, right - PAD), "num", 34, INK)
    c.text(PAD, 98, c.fit(p.title, "text", 26, right - PAD), "text", 26, col)
    if p.path:
        c.text(PAD, 140, c.fit(f"{p.path}: {p.path_text}", "text", 22, c.w - 2 * PAD), "text", 22, MUTED)
    return c.png()
