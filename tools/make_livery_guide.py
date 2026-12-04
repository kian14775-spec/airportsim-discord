"""Draw the picture in the Livery templates post: template -> paint on a layer -> finished PNG.

    python tools/make_livery_guide.py        # writes assets/banners/livery_guide.png
"""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT / "assets" / "liveries" / "b737-800"
OUT = ROOT / "assets" / "banners" / "livery_guide.png"
FONT = "C:/Windows/Fonts/bahnschrift.ttf"
BG, INK, SOFT, ACCENT = (22, 29, 40), (240, 243, 247), (150, 162, 178), (64, 156, 255)
W, PANEL, GAP, TOP = 1500, 440, 40, 120


def font(size: int, weight: str = "Bold") -> ImageFont.FreeTypeFont:
    f = ImageFont.truetype(FONT, size)
    try:
        f.set_variation_by_name(weight)
    except (OSError, ValueError):
        pass
    return f


def main():
    tpl = Image.open(KIT / "B737-800_template.png").convert("RGB")
    ex = Image.open(KIT / "B737-800_example.png").convert("RGB")
    half = tpl.copy()                                   # step 2: half painted over the template
    cut = int(tpl.width * 0.55)
    half.paste(ex.crop((0, 0, cut, tpl.height)), (0, 0))
    steps = [("1", "Pick a template", tpl), ("2", "Paint on a new layer", half), ("3", "Save it as a PNG", ex)]
    img = Image.new("RGB", (W, TOP + PANEL + 110), BG)
    d = ImageDraw.Draw(img)
    x0 = (W - 3 * PANEL - 2 * GAP) // 2
    for i, (num, label, pic) in enumerate(steps):
        x = x0 + i * (PANEL + GAP)
        d.ellipse((x, 34, x + 56, 90), fill=ACCENT)
        d.text((x + 28, 62), num, font=font(34), fill=INK, anchor="mm")
        d.text((x + 72, 62), label, font=font(34), fill=INK, anchor="lm")
        img.paste(pic.resize((PANEL, PANEL), Image.LANCZOS), (x, TOP))
        d.rectangle((x - 1, TOP - 1, x + PANEL, TOP + PANEL), outline=(60, 72, 90), width=2)
        if i < 2:
            ax = x + PANEL + GAP // 2
            d.polygon([(ax - 9, TOP + PANEL // 2 - 14), (ax + 9, TOP + PANEL // 2), (ax - 9, TOP + PANEL // 2 + 14)],
                      fill=SOFT)
    tip = "Stay inside the grey shapes  ·  never move or resize them  ·  keep it 2048 x 2048"
    d.text((W // 2, TOP + PANEL + 55), tip, font=font(30, "SemiBold"), fill=SOFT, anchor="mm")
    OUT.parent.mkdir(parents=True, exist_ok=True)
    img.save(OUT, optimize=True)
    print(OUT, img.size)


if __name__ == "__main__":
    main()
