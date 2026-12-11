"""Staff HQ v3 pictures, the "ops console" look (2026-12-05, Kian: no yellow, futuristic, like real analytics).

Dark navy ground, one cyan accent, green = live, orange/red only for problems. No emojis, no banners.
Drawn at 2x and scaled down so edges stay smooth. Each function takes plain data and returns PNG bytes
(about 40-80 ms, so a redraw after every change is cheap on Railway's free plan).
"""
from __future__ import annotations

import io
import math
import unicodedata
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFont

FONTS = Path(__file__).resolve().parents[1] / "assets" / "fonts"
S = 2
W = 1100
ART_V = 5       # raise when the look of a picture changes: cards that only redraw on new data (Control Tower) follow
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
TEAM = {"support": (52, 211, 153), "qa": (96, 165, 250), "content": (251, 113, 133), "dev": (167, 139, 250)}
TEAM_NAME = {"support": "SUPPORT", "qa": "QA", "content": "CONTENT", "dev": "DEV"}
TEAM_WORD = {"support": "Support", "qa": "QA", "content": "Content", "dev": "Dev"}   # in a sentence ("Qa" was a bug)
TEAM_ORDER = ("support", "qa", "content", "dev", None)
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
        self.sweeps: list[tuple] = []
        self.runners: list[tuple] = []
        self.radars: list[tuple] = []
        self.flaps: list[tuple] = []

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

    def sweep(self, x, y, w, h, r=5, colour=None):
        """A soft glow in the bar's own colour that drifts left to right over it: "still filling". Never white:
        Kian found a white light "a bit too much" (2026-12-10)."""
        self.sweeps.append((x, y, w, h, r, colour or CYAN))

    def runner(self, x0, y, x1, r, colour):
        """A small light that travels along a line from x0 to x1 (a plane on its route). It fades in and out."""
        self.runners.append((x0, y, x1, r, colour))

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

    FLAP_W, FLAP_H, FLAP_GAP = 22, 32, 2
    FLAP_CHARS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"

    def flap_row(self, x, y, cells: int, text: str, colour=None):
        """A row of an airport flip board: `cells` small tiles, the text in capitals, one letter per tile. In the
        GIF every letter spins through a few others and then settles, left to right, like a real board."""
        text = unicodedata.normalize("NFKD", text).upper()       # a flip board has plain capitals and digits only
        text = " ".join("".join(ch for ch in text if ch in self.FLAP_CHARS or ch in " -.'").split())
        if len(text) > cells:                                    # too long: whole words only, never half a word
            cut = text[:cells + 1].rsplit(" ", 1)[0] if " " in text[:cells + 1] else text[:cells]
            text = cut if len(cut) >= cells // 2 else text[:cells]
        for i in range(cells):
            self.rect(x + i * (self.FLAP_W + self.FLAP_GAP), y, self.FLAP_W, self.FLAP_H, fill=PANEL2, r=4)
        self.flaps.append((x, y, cells, text, colour or INK))

    def _flap_frame(self, fr: Image.Image, k: int, frames: int) -> None:
        step = self.FLAP_W + self.FLAP_GAP
        for x, y, cells, text, col in self.flaps:
            box = (int(x * S), int(y * S), int((x + cells * step) * S), int((y + self.FLAP_H) * S))
            patch = self.im.crop(box)
            d = ImageDraw.Draw(patch, "RGBA")
            for i, ch in enumerate(text):
                if ch == " ":
                    continue
                settle = 3 + i * (frames - 6) / 25                # the left letters stop first
                # frame 0 is the finished board: that is what people with "play GIFs" off see
                done = k == 0 or k >= settle or k == frames - 1
                shown = ch if done else self.FLAP_CHARS[(i * 7 + k * 13 + len(text)) % len(self.FLAP_CHARS)]
                cx = (i * step + self.FLAP_W / 2) * S
                d.text((cx, self.FLAP_H / 2 * S), shown, font=_font("num", 19), fill=col if done else DIM, anchor="mm")
            for i in range(cells):                                # the gap between the two halves of a flap
                x0 = i * step * S
                d.line([(x0, self.FLAP_H / 2 * S), (x0 + self.FLAP_W * S, self.FLAP_H / 2 * S)], fill=PANEL + (255,),
                       width=S)
            self._paste(fr, patch, box)

    def gif(self, frames: int = 12, ms: int = 160, hold: int | None = None, lead: int | None = None) -> bytes:
        """The picture as a looping GIF. Only the small moving parts differ between frames, so the file stays small
        (the static part is stored once) and drawing costs one resize plus a few tiny patches."""
        if not (self.pulses or self.sweeps or self.runners or self.radars or self.flaps):
            return self.png()
        base = self.im.resize((self.w, self.h), Image.LANCZOS).convert("RGB")
        rgb = []
        for k in range(frames):
            t = k / frames
            fr = base.copy()
            self._radar_frame(fr, t)                            # a radar beam is there in every frame, the first too
            self._flap_frame(fr, k, frames)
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
            for x0, y, x1, r, col in self.runners if k else ():
                box = (int((x0 - 3 * r) * S), int((y - 3 * r) * S), int((x1 + 3 * r) * S) + 1, int((y + 3 * r) * S) + 1)
                patch = self.im.crop(box)
                d = ImageDraw.Draw(patch, "RGBA")
                glow = 1 - abs(2 * t - 1) ** 2               # soft at both ends of the trip
                cx, cy = (x0 + (x1 - x0) * t) * S - box[0], y * S - box[1]
                for k2, a in ((2.4, 40), (1.6, 80)):
                    d.ellipse([cx - r * k2 * S, cy - r * k2 * S, cx + r * k2 * S, cy + r * k2 * S],
                              fill=col + (int(a * glow),))
                d.ellipse([cx - r * S, cy - r * S, cx + r * S, cy + r * S], fill=col + (int(255 * min(1, glow + 0.35)),))
                self._paste(fr, patch, box)
            for x, y, w, h, r, tint in self.sweeps if k else ():
                box = (int(x * S), int(y * S), int((x + w) * S), int((y + h) * S))
                patch = self.im.crop(box).convert("RGBA")
                glow = Image.new("RGBA", patch.size, (0, 0, 0, 0))
                gd = ImageDraw.Draw(glow)
                band = max(patch.size[0] * 0.22, 24)
                gx = -band + (patch.size[0] + band) * t
                for i in range(6):          # a soft-edged band: stacked strips, strongest in the middle
                    pad = band * i / 12
                    gd.rectangle([gx + pad, 0, gx + band - pad, patch.size[1]], fill=tint + (11,))
                mask = Image.new("L", patch.size, 0)
                ImageDraw.Draw(mask).rounded_rectangle([0, 0, patch.size[0] - 1, patch.size[1] - 1], radius=r * S,
                                                       fill=255)
                glow.putalpha(ImageChops.multiply(glow.getchannel("A"), mask))
                patch = Image.alpha_composite(patch, glow).convert("RGB")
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
        # `lead` / `hold`: how long the first / last frame stays (a flip board rests, spins, settles, rests again)
        slim[0].save(buf, "GIF", save_all=True, append_images=slim[1:], loop=0, disposal=1, transparency=255,
                     duration=[lead or ms] + [ms] * (frames - 2) + [hold or ms], optimize=False)
        return buf.getvalue()

    def _paste(self, frame: Image.Image, patch: Image.Image, box: tuple) -> None:
        """A patch drawn at 2x goes back into the 1x frame (box is in 2x pixels, snapped to whole 1x pixels)."""
        x0, y0 = box[0] // S, box[1] // S
        x1, y1 = -(-box[2] // S), -(-box[3] // S)
        full = self.im.crop((x0 * S, y0 * S, x1 * S, y1 * S))
        full.paste(patch, (box[0] - x0 * S, box[1] - y0 * S))
        frame.paste(full.resize((x1 - x0, y1 - y0), Image.LANCZOS).convert("RGB"), (x0, y0))


def spark(c: Canvas, x, y, w, h, vals, colour=CYAN):
    if len(vals) < 2:
        return
    top = max(vals) or 1
    pts = [(x + i * w / (len(vals) - 1), y + h - (v / top) * h) for i, v in enumerate(vals)]
    c.d.polygon([(px * S, py * S) for px, py in pts + [(x + w, y + h), (x, y + h)]], fill=colour + (34,))
    c.line(pts, colour + (230,), 2)
    c.dot(*pts[-1], 3.5, colour)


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


def wait_text(minutes: int | None) -> str:
    """A waiting time people can read at a glance: 45 min, 2h 49m, 3 days."""
    if minutes is None:
        return "-"
    if minutes < 90:
        return f"{minutes} min"
    if minutes < 48 * 60:
        return f"{minutes // 60}h {minutes % 60:02d}m"
    return f"{round(minutes / 1440)} days"


# ---------------------------------------------------------------- Ops Center (#ops-center, live)
@dataclass
class OnDuty:
    name: str
    team: str | None
    rank: str
    local: str              # "19:33"
    minutes_on: int
    doing: str = ""         # "Ticket 0041", "" = free


@dataclass
class Ops:
    clock: str                              # "14:33 UTC"
    now_hour: float                         # 14.55
    on: list[OnDuty]
    queue: dict[str, int]                   # {"tickets": 4, "bugs": 2, "incidents": 1}
    first_reply_min: int | None
    staff_total: int
    today: list[int]                        # people on, per UTC hour today
    forecast: list[int]                     # people usually on, per UTC hour (staff profiles)
    on_spark: list[int] = field(default_factory=list)
    queue_spark: list[int] = field(default_factory=list)
    sample: bool = False


def next_gap(forecast: list[int], now_hour: float, ahead: int = 12) -> tuple[int, int] | None:
    start = None
    for i in range(int(now_hour) + 1, int(now_hour) + 1 + ahead):
        empty = forecast[i % 24] == 0
        if empty and start is None:
            start = i
        elif not empty and start is not None:
            return start, i
    return (start, int(now_hour) + 1 + ahead) if start is not None else None


def ops_center(o: Ops) -> bytes:
    rows = o.on[:5]
    now_h = 64 + max(1, len(rows)) * 60 + (34 if len(o.on) > 5 else 0)
    h = 108 + 150 + 22 + now_h + 22 + 268 + PAD
    c = Canvas(h)
    y = c.header("OPS CENTER", o.clock, o.sample, live=True)

    # KPI tiles
    q = sum(o.queue.values())
    done_h = int(o.now_hour) + 1
    covered = sum(1 for i in range(done_h) if o.today[i] > 0)
    tiles = [("ON DUTY", str(len(o.on)), f"of {o.staff_total} staff", GREEN if o.on else MUTED, o.on_spark),
             ("QUEUE", str(q), "waiting for staff" if q else "all clear", INK if q else GREEN, []),
             ("FIRST REPLY", wait_text(o.first_reply_min), "usual wait, last 7 days",
              ORANGE if (o.first_reply_min or 0) > 60 else INK, []),
             ("COVERED TODAY", f"{covered} of {done_h}", "hours with someone on",
              GREEN if covered == done_h else INK, [])]
    tw = (c.w - 2 * PAD - 3 * 16) / 4
    for i, (label, val, sub, col, sp) in enumerate(tiles):
        x = PAD + i * (tw + 16)
        c.rect(x, y, tw, 150, fill=PANEL, outline=LINE, r=16)
        c.text(x + 20, y + 28, label, "label", 12, MUTED)
        c.text(x + 20, y + 78, val, "num", 46 if c.tw(val, "num", 46) <= tw - 40 else 36, col)
        c.text(x + 20, y + 124, c.fit(sub, "text", 18, tw - 40), "text", 18, MUTED)
        if sp:
            spark(c, x + tw - 104, y + 56, 84, 40, sp)
        if label == "QUEUE":
            for j, (k, v) in enumerate(list(o.queue.items())[:3]):
                c.text(x + tw - 20, y + 54 + j * 24, f"{v} {k if v != 1 else k.rstrip('s')}", "text", 17,
                       INK if v else DIM, anchor="rm")
    y += 150 + 22

    # Who is on now
    c.panel(PAD, y, c.w - 2 * PAD, now_h, "ON DUTY NOW", "")
    if rows:
        c.text(560, y + 30, "DOING", "label", 11, DIM)
        c.text(c.w - PAD - 150, y + 30, "THEIR TIME", "label", 11, DIM, anchor="rm")
        c.text(c.w - PAD - 22, y + 30, "ON FOR", "label", 11, DIM, anchor="rm")
    ry = y + 74
    if not rows:
        c.text(c.w / 2, ry + 4, "Nobody is signed on right now", "text", 22, MUTED, anchor="mm")
    for p in rows:
        col = team_colour(p.team)
        c.pulse(PAD + 32, ry, 6, GREEN)
        c.text(PAD + 50, ry, c.fit(p.name, "num", 21, 230), "num", 21, INK)
        cx = PAD + 50 + min(230, c.tw(p.name, "num", 21)) + 14
        cw = c.chip(cx, ry, TEAM_NAME.get(p.team or "", "STAFF"), col)
        c.text(cx + cw + 12, ry, p.rank, "text", 20, MUTED)
        if p.doing:
            c.rect(560, ry - 16, 8, 32, fill=CYAN + (200,), r=3)
            c.text(578, ry, c.fit(p.doing, "text", 20, 250), "text", 20, INK)
        else:
            c.text(560, ry, "free", "text", 20, DIM)
        hrs, mins = divmod(p.minutes_on, 60)
        c.text(c.w - PAD - 150, ry, p.local, "num", 20, INK, anchor="rm")
        c.text(c.w - PAD - 22, ry, f"{hrs}h {mins:02d}m" if hrs else f"{mins}m", "text", 20, MUTED, anchor="rm")
        if p is not rows[-1]:
            c.line([(PAD + 22, ry + 30), (c.w - PAD - 22, ry + 30)], LINE)
        ry += 60
    if len(o.on) > 5:
        c.text(PAD + 50, ry - 4, f"+{len(o.on) - 5} more", "text", 19, MUTED)
    y += now_h + 22

    # Today, hour by hour (UTC): solid = people were on, outline = usually on later today
    c.panel(PAD, y, c.w - 2 * PAD, 268, "PEOPLE ON TODAY, HOUR BY HOUR (UTC)", "")
    lx = c.w - PAD - 22
    for label, kind in (("nobody", "gap"), ("usually on", "fore"), ("were on", "on")):
        lx -= c.tw(label, "text", 18)
        c.text(lx, y + 30, label, "text", 18, MUTED)
        lx -= 22
        if kind == "on":
            c.rect(lx, y + 23, 14, 14, fill=CYAN, r=3)
        elif kind == "fore":
            c.rect(lx, y + 23, 14, 14, outline=CYAN + (170,), r=3, width=1)
        else:
            c.rect(lx, y + 23, 14, 14, outline=RED + (200,), r=3, width=1)
        lx -= 18
    gx, gy, gw, gh = PAD + 22, y + 62, c.w - 2 * PAD - 44, 120
    colw = gw / 24
    top = max(4, max(o.today + o.forecast)) * 1.18               # room for the number on top of the tallest bar
    now_n = None
    for i in range(24):
        x = gx + i * colw + 3
        bw = colw - 6
        past = i < int(o.now_hour) or i == int(o.now_hour)
        n = o.today[i] if past else o.forecast[i]
        bh = max(6, gh * n / top) if n else 0
        if past and n:
            c.rect(x, gy + gh - bh, bw, bh, fill=CYAN + (110 + min(145, 36 * n),), r=4)
            if i == int(o.now_hour):
                c.sweep(x, gy + gh - bh, bw, bh, r=4)             # this hour is still running
        elif not past and n:
            c.rect(x, gy + gh - bh, bw, bh, outline=CYAN + (170,), r=4, width=1)
        if n and i != int(o.now_hour):                            # how many people: the bar alone has no scale
            c.text(x + bw / 2, gy + gh - bh - 11, str(n), "num", 14, INK if past else MUTED, anchor="mm")
        elif n:
            now_n = (x + bw / 2, gy + gh - bh - 11, str(n))
        if not n:
            c.rect(x, gy + gh - 6, bw, 6, fill=(RED if past else RED[:3]) + (200 if past else 110,), r=2)
        if i % 3 == 0:
            c.text(x + bw / 2, gy + gh + 22, f"{i:02d}", "text", 17, DIM, anchor="mm")
    nx = gx + o.now_hour / 24 * gw
    c.line([(nx, gy - 8), (nx, gy + gh + 4)], INK + (220,), 2)
    c.text(nx, gy - 18, "now", "text", 16, INK, anchor="mm")
    if now_n:
        c.rect(now_n[0] - 11, now_n[1] - 10, 22, 20, fill=PANEL, r=6)
        c.text(now_n[0], now_n[1], now_n[2], "num", 14, INK, anchor="mm")
    gap = next_gap(o.forecast, o.now_hour)
    msg, col = ((f"Next gap: {hh(gap[0])} to {hh(gap[1])} UTC. Nobody is usually on then.", ORANGE) if gap
                else ("Someone is usually on in each of the next 12 hours.", GREEN))
    c.text(gx, y + 268 - 30, msg, "text", 20, col)
    return c.gif()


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
    y = c.header("STAFF ROSTER", f"{len(rows)} staff, {on} on now", sample)
    cols = {"name": PAD + 34, "rank": 300, "local": 470, "usual": 560, "last": 900, "week": c.w - PAD - 8}
    for k, label in (("name", "NAME"), ("rank", "RANK"), ("local", "LOCAL"), ("usual", "USUALLY ON (UTC)"),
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


# ---------------------------------------------------------------- Staff card (one person)
@dataclass
class StaffCard:
    name: str
    team: str | None
    rank: str
    staff_no: str
    since: str
    manager: str
    local: str
    tz: str
    languages: str
    devices: str
    week: tuple[int, int]
    streak: int
    last_work_h: float | None
    first_reply_min: int | None
    usual: list[list[int]]          # 7 x 24 flags, UTC, from their profile
    actual: list[list[float]]       # 7 x 24 minutes on (0-60), last 4 weeks averaged
    weeks8: list[int]               # active days per week, oldest first
    mix: list[tuple[str, int]]      # work in the last 30 days
    sample: bool = False


def staff_card(p: StaffCard) -> bytes:
    h = 108 + 560 + PAD
    c = Canvas(h)
    col = team_colour(p.team)
    y = c.header("STAFF FILE", p.staff_no, p.sample)
    # left: who
    c.rect(PAD, y, 330, 560, fill=PANEL, outline=LINE, r=16)
    initials = "".join(w[0] for w in p.name.split()[:2]).upper() or "?"
    c.dot(PAD + 74, y + 78, 46, PANEL2, ring=col)
    c.text(PAD + 74, y + 79, initials, "num", 30, col, anchor="mm")
    c.text(PAD + 138, y + 64, c.fit(p.name, "num", 24, 180), "num", 24, INK)
    c.text(PAD + 138, y + 94, c.fit(p.rank, "text", 20, 180), "text", 20, col)
    if p.team in TEAM_WORD:
        c.text(PAD + 138, y + 118, f"{TEAM_WORD[p.team]} team", "text", 17, MUTED)
    facts = [("REPORTS TO", p.manager), ("LOCAL TIME", f"{p.local}  ({p.tz})"), ("ON STAFF SINCE", p.since),
             ("LANGUAGES", p.languages), ("PLAYS ON", p.devices)]
    fy = y + 160
    for label, val in facts:
        c.text(PAD + 26, fy, label, "label", 11, DIM)
        c.text(PAD + 26, fy + 28, c.fit(val, "text", 21, 280), "text", 21, INK)
        fy += 76
    # right: numbers
    rx = PAD + 330 + 20
    rw = c.w - PAD - rx
    d, need = p.week
    last, lcol = ago(p.last_work_h)
    kpis = [("THIS WEEK", f"{d}/{need}", "active days", GREEN if d >= need else ORANGE),
            ("STREAK", f"{p.streak}", "green weeks in a row", INK), ("LAST WORK", last, "real work, not chat", lcol),
            ("FIRST REPLY", wait_text(p.first_reply_min), "usual wait, 30 days", INK)]
    kw = (rw - 3 * 12) / 4
    for i, (label, val, sub, vcol) in enumerate(kpis):
        x = rx + i * (kw + 12)
        c.rect(x, y, kw, 118, fill=PANEL, outline=LINE, r=14)
        c.text(x + 16, y + 26, label, "label", 10, MUTED)
        c.text(x + 16, y + 64, c.fit(val, "num", 32, kw - 30), "num", 32, vcol)
        c.text(x + 16, y + 98, c.fit(sub, "text", 16, kw - 30), "text", 16, MUTED)
    # usual vs actual week grid
    gy = y + 118 + 16
    c.panel(rx, gy, rw, 262, "USUAL HOURS AND REAL HOURS (UTC)", "")
    c.text(rx + rw - 22, gy + 30, "usually on", "text", 17, MUTED, anchor="rm")
    c.rect(rx + rw - 22 - c.tw("usually on", "text", 17) - 22, gy + 23, 14, 14, outline=col + (220,), r=3)
    ax = rx + rw - 22 - c.tw("usually on", "text", 17) - 40
    c.text(ax, gy + 30, "was on", "text", 17, MUTED, anchor="rm")
    c.rect(ax - c.tw("was on", "text", 17) - 22, gy + 23, 14, 14, fill=col, r=3)
    cx0, cy0 = rx + 70, gy + 56
    cw = (rw - 70 - 22) / 24
    ch = 24
    for di in range(7):
        c.text(rx + 22, cy0 + di * (ch + 4) + ch / 2, DAYS[di], "label", 10, DIM)
        for hi in range(24):
            x, yy = cx0 + hi * cw + 1, cy0 + di * (ch + 4)
            a = p.actual[di][hi]
            c.rect(x, yy, cw - 2, ch, fill=(col + (int(40 + 215 * min(1, a / 60)),)) if a else PANEL2, r=3)
            if p.usual[di][hi]:
                c.rect(x, yy, cw - 2, ch, outline=col + (230,), r=3, width=1)
    for hi in range(0, 24, 6):
        c.text(cx0 + hi * cw + cw / 2, cy0 + 7 * (ch + 4) + 8, f"{hi:02d}", "text", 15, DIM, anchor="mm")
    # last 8 weeks + work mix
    by = gy + 262 + 16
    bw_ = (rw - 12) / 2
    c.panel(rx, by, bw_, 144, "8 WEEKS", "")
    c.text(rx + bw_ - 22, by + 30, f"active days, line = goal ({need})", "text", 15, DIM, anchor="rm")
    colw = (bw_ - 44) / 8
    for i, v in enumerate(p.weeks8[-8:]):
        bh = 60 * min(v, 7) / 7
        x = rx + 22 + i * colw + 4
        c.rect(x, by + 128 - max(bh, 4), colw - 8, max(bh, 4), fill=(col if v >= need else ORANGE) + (220,), r=3)
        c.text(x + (colw - 8) / 2, by + 128 - max(bh, 4) - 10, str(v), "num", 13, INK if v else DIM, anchor="mm")
    ty = by + 128 - 60 * need / 7
    c.line([(rx + 22, ty), (rx + bw_ - 22, ty)], INK + (120,), 1)
    mx = rx + bw_ + 12
    c.panel(mx, by, bw_, 144, "WORK, LAST 30 DAYS", "")
    my = by + 64
    for i, (label, n) in enumerate(p.mix[:4]):
        x = mx + 22 + (i % 2) * (bw_ / 2 - 10)
        yy = my + (i // 2) * 44
        c.text(x, yy, str(n), "num", 24, INK)
        c.text(x + c.tw(str(n), "num", 24) + 10, yy + 1, label, "text", 18, MUTED)
    return c.png()


# ---------------------------------------------------------------- Coverage map (4 weeks)
def coverage_map(avg: list[list[float]], usual: list[int], sample: bool = False) -> bytes:
    """avg = 7 x 24 average people on (UTC, last 4 weeks); usual = people usually on per hour (profiles)."""
    h = 108 + 470 + PAD
    c = Canvas(h)
    y = c.header("COVERAGE", "last 4 weeks", sample)
    c.panel(PAD, y, c.w - 2 * PAD, 470, "AVERAGE PEOPLE ON, PER HOUR (UTC)", "")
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
    msg = (f"Biggest hole: {hh(bstart)}-{hh(bstart + best)} UTC, nobody plans to be on. Hire for it."
           if best else "Every hour has someone planned")
    c.text(PAD + 22, y + 470 - 28, msg, "text", 20, ORANGE if best else GREEN)
    return c.png()


# ---------------------------------------------------------------- Control Tower status (#control-tower)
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


def tower_status(s: TowerState, sample: bool = False) -> bytes:
    h = 108 + 196 + PAD
    c = Canvas(h)
    y = c.header("CONTROL TOWER", f"{s.on_duty} on duty", sample, live=True)
    total = sum(s.open_by_sev.values())
    worst = min((k for k, v in s.open_by_sev.items() if v), default=None)
    col = GREEN if not total else SEV_COL.get(worst, ORANGE)
    c.rect(PAD, y, 400, 196, fill=PANEL, outline=LINE, r=16)
    # the tower's radar: the beam turns all the time, every open incident is a dot in its severity colour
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
                label = f"SEV-{k}: {s.open_by_sev[k]}"
                if cx + c.tw(label, "label", 11) + 22 > PAD + 388:       # the next chip starts a new row
                    cx, cy = tx, cy + 32
                cx += c.chip(cx, cy, label, SEV_COL[k], 11) + 8
    else:
        c.text(tx, y + 134, "No open incidents", "text", 20, MUTED)
    tiles = [("NEW INCIDENTS", s.y_incidents, f"{s.y_resolved} of them solved"),
             ("NEW TICKETS", s.y_tickets_in, f"{s.y_tickets_closed} closed"),
             ("NEW BUGS", s.y_bugs, "found by testers"), ("TIMEOUTS", s.y_timeouts, "given by the bot")]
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


# ---------------------------------------------------------------- Dev board (#dev-desk)
@dataclass
class DevCard:
    code: str
    title: str
    priority: int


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
        c.text(x + 18, y + 32, name.upper(), "label", 12, MUTED)
        c.text(x + cw - 18, y + 32, str(len(items)), "num", 24, INK, anchor="rm")
        cy = y + 62
        for it in items[:show]:
            c.rect(x + 12, cy, cw - 24, card_h, fill=PANEL2, r=10)
            pc = PRIO_COL.get(it.priority, MUTED)
            c.text(x + 26, cy + 22, it.code, "label", 11, MUTED)
            c.chip(x + cw - 26 - (c.tw(f"P{it.priority}", "label", 11) + 22), cy + 22, f"P{it.priority}", pc, 11)
            for j, ln in enumerate(wrap(c, it.title, "text", 19, cw - 52)):
                c.text(x + 26, cy + 50 + j * 24, ln, "text", 19, INK)
            cy += card_h + 10
        if len(items) > show:
            c.text(x + 18, cy + 10, f"+ {len(items) - show} more", "text", 18, MUTED)
        if not items:
            c.text(x + cw / 2, y + 62 + card_h / 2, "Empty", "text", 19, DIM, anchor="mm")
    return c.png()


# ---------------------------------------------------------------- My Desk (one person's week, drawn on every open)
@dataclass
class DeskWeek:
    name: str
    title: str                          # "Head of Support"
    staff_no: str
    team: str | None
    local: str                          # "10:49"
    tz: str                             # "UTC+2", or "" when not set
    marks: list[str]                    # Monday..Sunday: work / leave / none / future
    today: int                          # 0..6
    goals: list[tuple[str, int, int]]   # (label, have, want); empty = this seat has no weekly numbers
    miles_week: int = 0
    miles_month: int = 0
    streak: int = 0
    state: str = "off"                  # on / off / leave
    sample: bool = False


DESK_W = 820
STATE_CHIP = {"on": ("SIGNED ON", GREEN), "off": ("SIGNED OFF", MUTED), "leave": ("ON LEAVE", ORANGE)}


def my_desk(p: DeskWeek) -> bytes:
    """The picture on top of My Desk: the week as 7 day tiles, a bar per weekly number, Miles and the streak.
    Narrower than the boards (820) with bigger type: it is read inline, on a phone too, not opened full size."""
    rows = p.goals[:5]
    gh = 62 + max(len(rows), 1) * 46
    gh = max(gh, 200)
    top, wk_h = 84, 186
    c = Canvas(top + wk_h + 16 + gh + PAD, DESK_W)
    col = team_colour(p.team) if p.team else CYAN
    iw = c.w - 2 * PAD
    # header: who + their local time
    name = c.fit(p.name.upper(), "label", 20, 260)
    c.text(PAD, 40, name, "label", 20, INK)
    right = p.local + (f"  {p.tz}" if p.tz else "")
    sub = ", staff no. ".join(x for x in (p.title, p.staff_no) if x)
    c.text(PAD + c.tw(name, "label", 20) + 16, 41, c.fit(sub, "text", 19, iw - c.tw(name, "label", 20) - 250), "text", 19,
           MUTED)
    c.text(c.w - PAD, 40, right, "num", 22, INK, anchor="rm")
    c.pulse(c.w - PAD - c.tw(right, "num", 22) - 18, 40, 6, GREEN)
    if p.sample:
        c.text(c.w - PAD - c.tw(right, "num", 22) - 40, 41, "SAMPLE", "label", 11, DIM, anchor="rm")
    c.line([(PAD, 68), (c.w - PAD, 68)], LINE)
    # the week: one tile per day
    y = top
    c.panel(PAD, y, iw, wk_h, "THIS WEEK")
    label, scol = STATE_CHIP.get(p.state, STATE_CHIP["off"])
    c.chip(PAD + iw - 22 - (c.tw(label, "label", 12) + 22), y + 30, label, scol, 12)
    gap = 10
    tw_ = (iw - 44 - 6 * gap) / 7
    ty, th = y + 54, 82
    for i, m in enumerate(p.marks[:7]):
        x = PAD + 22 + i * (tw_ + gap)
        if m == "work":
            c.rect(x, ty, tw_, th, fill=col + (235,), r=12)
            cx, cy = x + tw_ / 2, ty + th / 2 + 10
            c.line([(cx - 13, cy), (cx - 4, cy + 10), (cx + 14, cy - 10)], BG, 4.5)
            lab = BG
        elif m == "leave":
            c.rect(x, ty, tw_, th, fill=ORANGE + (30,), outline=ORANGE + (170,), r=12)
            c.text(x + tw_ / 2, ty + th / 2 + 12, "LEAVE", "label", 10, ORANGE, anchor="mm")
            lab = ORANGE
        elif m == "none":
            c.rect(x, ty, tw_, th, fill=PANEL2, r=12)
            c.line([(x + tw_ / 2 - 8, ty + th / 2 + 10), (x + tw_ / 2 + 8, ty + th / 2 + 10)], DIM, 3)
            lab = MUTED
        else:
            c.rect(x, ty, tw_, th, outline=LINE, r=12)
            lab = DIM
        if i == p.today:
            c.rect(x - 3, ty - 3, tw_ + 6, th + 6, outline=INK + (230,), r=14, width=2)
            if m != "work":
                lab = INK
        c.text(x + tw_ / 2, ty + 20, DAYS[i], "label", 11, lab, anchor="mm")
    done = sum(1 for m in p.marks if m == "work")
    need = next((w for lbl, _, w in p.goals if lbl.lower().startswith("active day")), 0)
    line = f"{done} of {need} days with real work" if need else f"{done} day{'s' if done != 1 else ''} with real work"
    c.text(PAD + 22, ty + th + 28, line, "text", 21, GREEN if need and done >= need else INK)
    c.text(PAD + iw - 22, ty + th + 28, "white frame = today", "text", 17, DIM, anchor="rm")
    # the weekly numbers: one bar each
    y += wk_h + 16
    gw = iw - 236 - 16
    c.panel(PAD, y, gw, gh, "YOUR NUMBERS THIS WEEK")
    if not rows:
        c.text(PAD + 22, y + 84, "No weekly numbers for your seat.", "text", 21, MUTED)
    ry = y + 70
    for lbl, have, want in rows:
        ok = have >= want
        c.text(PAD + 22, ry, c.fit(lbl, "text", 21, gw - 140), "text", 21, INK)
        val = f"{min(have, want)}/{want}"
        c.text(PAD + gw - 22, ry, val, "num", 20, GREEN if ok else INK, anchor="rm")
        bx, bw_ = PAD + 22, gw - 44
        c.rect(bx, ry + 16, bw_, 9, fill=PANEL2, r=5)
        if have > 0 and want > 0:
            c.rect(bx, ry + 16, max(12, bw_ * min(1, have / want)), 9, fill=(GREEN if ok else CYAN) + (240,), r=5)
        if not ok:
            c.sweep(bx, ry + 16, bw_, 9)           # still filling: a light runs over the bar
        ry += 46
    # Miles + streak
    kx, kw = PAD + gw + 16, 236
    kpis = [("MILES THIS WEEK", str(p.miles_week), INK), ("MILES THIS MONTH", str(p.miles_month), INK),
            ("GREEN WEEKS IN A ROW", str(p.streak), GREEN if p.streak else INK)]
    kh = (gh - 2 * 12) / 3
    for i, (lbl, val, vcol) in enumerate(kpis):
        ky = y + i * (kh + 12)
        c.rect(kx, ky, kw, kh, fill=PANEL, outline=LINE, r=14)
        c.text(kx + 18, ky + kh / 2 - 13, lbl, "label", 10, MUTED)
        c.text(kx + 18, ky + kh / 2 + 14, val, "num", 26, vcol)
    return c.gif()


# ---------------------------------------------------------------- Arrivals board (#crew-notices: a new seat or rank)
@dataclass
class Arrival:
    name: str
    title: str                      # "Support Trainee"
    team: str | None                # picture team key (support / qa / content / dev)
    staff_no: str                   # "AS-0042"
    boss: str = ""                  # who they report to
    promoted: bool = False          # a new rank, not a first seat
    date: str = ""                  # "10 DEC" (UTC), the day it happened


BOARD_W = 820
BOARD_H = 338


def arrivals_board(a: Arrival) -> bytes:
    """An airport flip board for the whole staff: who arrived (or got a new rank), their seat, staff number and
    boss. The letters spin and settle left to right, rest for a few seconds, then the board starts again."""
    col = team_colour(a.team)
    c = Canvas(BOARD_H, BOARD_W)
    c.text(PAD, 46, "NEW RANK" if a.promoted else "ARRIVALS", "label", 20, INK)
    word, wcol = ("UPGRADED", ORANGE) if a.promoted else ("LANDED", GREEN)
    cw = c.tw(word, "label", 13) + 22
    c.chip(c.w - PAD - cw, 46, word, wcol)
    c.dot(c.w - PAD - cw - 16, 46, 5, wcol)
    c.line([(PAD, 78), (c.w - PAD, 78)], LINE)
    px, py, pw, ph = PAD, 96, c.w - 2 * PAD, 210
    c.rect(px, py, pw, ph, fill=PANEL, outline=LINE, r=16)
    c.rect(px, py + 18, 5, ph - 36, fill=col, r=2)                # the team's colour on the edge
    x0 = px + 146
    step = Canvas.FLAP_W + Canvas.FLAP_GAP
    rows = [("PASSENGER", a.name, INK), ("NEW SEAT" if a.promoted else "SEAT", a.title, col),
            ("REPORTS TO", a.boss or "KIAN", INK)]
    for i, (label, text, tcol) in enumerate(rows):
        y = py + 20 + i * 46
        c.text(px + 24, y + 16, label, "label", 11, MUTED)
        c.flap_row(x0, y, 25, text, tcol)
    y = py + 20 + 3 * 46
    c.text(px + 24, y + 16, "STAFF NO", "label", 11, MUTED)
    c.flap_row(x0, y, 7, a.staff_no)
    if a.date:
        c.text(x0 + 14 * step + 4, y + 16, "DATE", "label", 11, MUTED)
        c.flap_row(x0 + 17 * step, y, 8, a.date)
    return c.gif(frames=22, ms=85, hold=6500, lead=1200)


# ---------------------------------------------------------------- Boarding pass (the welcome picture of a new seat)
@dataclass
class Pass:
    name: str
    title: str                      # "Support Trainee"
    team: str | None                # picture team key (support / qa / content / dev)
    staff_no: str                   # "AS-0042"
    boss: str = ""                  # who they report to
    promoted: bool = False          # a new rank, not a first seat


PASS_W = 820


def boarding_pass(p: Pass) -> bytes:
    """A boarding pass with the person's name on it: the first thing a new staff member sees (Kian, 2026-12-10:
    "when people join, they must be like, wow"). A light flies the route to Staff HQ and the gate light pulses."""
    h = 300
    c = Canvas(h, PASS_W)
    col = team_colour(p.team) if p.team else CYAN
    x, y, w, hh = 20, 20, c.w - 40, h - 40
    stub = 200                                          # the tear-off part on the right
    c.rect(x, y, w, hh, fill=PANEL, outline=LINE, r=22)
    c.rect(x, y, 10, hh, fill=col + (255,), r=5)        # the team's colour down the left edge
    tx = x + w - stub
    for i in range(int(hh // 14)):                      # the tear line
        c.rect(tx - 1, y + 8 + i * 14, 2, 7, fill=LINE, r=1)
    c.dot(tx, y, 11, BG)
    c.dot(tx, y + hh, 11, BG)
    # the main part
    lx = x + 40
    c.text(lx, y + 34, "BOARDING PASS", "label", 12, MUTED)
    c.text(tx - 30, y + 34, "AIRPORT SIMULATOR STAFF", "label", 10, DIM, anchor="rm")
    c.text(lx, y + 82, c.fit(p.name, "num", 38, tx - lx - 40), "num", 38, INK)
    c.text(lx, y + 122, c.fit(("Now " if p.promoted else "") + p.title, "text", 23, tx - lx - 40), "text", 23, col)
    # the route: where they come from -> Staff HQ
    ry = y + 172
    a, b = ("YOUR OLD SEAT", "YOUR NEW SEAT") if p.promoted else ("MAIN SERVER", "STAFF HQ")
    c.text(lx, ry, a, "label", 11, MUTED)
    ax = lx + c.tw(a, "label", 11) + 16
    bx = tx - 40 - c.tw(b, "label", 11) - 16
    step = 12
    for i in range(int((bx - ax) // step) + 1):
        c.rect(ax + i * step, ry - 1, 5, 2, fill=DIM, r=1)
    c.dot(ax, ry, 4, DIM)
    c.dot(bx, ry, 4, col)
    c.text(bx + 16, ry, b, "label", 11, INK)
    c.runner(ax, ry, bx, 5, col)
    # the facts under the route
    fy = y + 214
    cols = [("STAFF NO", p.staff_no), ("REPORTS TO", p.boss or "Kian"), ("GATE", "My Desk")]
    cw = (tx - lx - 30) / len(cols)
    for i, (label, val) in enumerate(cols):
        c.text(lx + i * cw, fy, label, "label", 9, DIM)
        c.text(lx + i * cw, fy + 24, c.fit(val, "num", 17, cw - 14), "num", 17, INK)
    # the stub: a bar code made from the staff number, and the gate light
    sx = tx + 28
    c.text(sx, y + 34, "BOARDING", "label", 10, MUTED)
    c.pulse(sx + 8, y + 70, 6, GREEN)
    c.text(sx + 26, y + 71, "NOW", "num", 22, GREEN)
    seed = sum(ord(ch) * (i + 7) for i, ch in enumerate(p.staff_no + p.name)) or 1
    bxx = sx
    by, bh = y + 108, 92
    while bxx < x + w - 30:
        seed = (seed * 1103515245 + 12345) % (2 ** 31)
        bw = 2 + seed % 4
        if bxx + bw > x + w - 28:
            break
        c.rect(bxx, by, bw, bh, fill=INK + (160,), r=0)
        bxx += bw + 2 + (seed >> 5) % 4
    c.text(sx, y + hh - 28, p.staff_no, "label", 11, MUTED)
    return c.gif()
