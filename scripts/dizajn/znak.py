"""The QMT mark without its text (15.12.2026). The owner, of the designer's
third round: "… change colors, fonts, styling, the qmt logo without the
text". The app has the logo as one PNG (static/logo.png, 450 x 512: the red
and grey mark over "QUALITY MOVEMENT TRAINING"); in the top bar it is 36 px
and the words cannot be read. The author's vector file is not in the repo,
so the mark is traced here from that PNG, once:

    python scripts/dizajn/znak.py            # writes scripts/dizajn/logo/
    python scripts/dizajn/znak.py --check    # and says how far the tracing is from the PNG

Each of the red half's six edges is a least-squares line through the PNG's
anti-aliased boundary (measured to a tenth of a pixel, the numbers below);
the corners are where the lines meet, and the grey half is the red one's
exact mirror (the two fitted halves agreed to 0.13 px). Drawn back over the
PNG, the mark differs by 0.24 of 255 on average, no pixel by more than 50
(--check): the edges' anti-aliasing, nothing else.

The files, which mapa.py copies into the designer's folder (logo/):
- qmt-znak.svg, qmt-znak.png: the mark alone on a transparent ground, the
  PNG 1600 px wide;
- qmt-znak-kvadrat.svg, qmt-znak-kvadrat.png: the mark on a white square
  (1024 px), placed for a round crop: the bar cuts the logo to a circle and
  a phone cuts an icon to one, so the triangle's three corners lie on a
  circle around the square's centre, 80% of its side (a maskable icon's
  safe zone).

A tracing, not the original: if the studio has the author's vector file,
that one replaces these.
"""

from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageStat

HERE = Path(__file__).resolve().parent
SOURCE = HERE.parents[1] / "src" / "qmt" / "web" / "static" / "logo.png"
OUT = HERE / "logo"
RED, GREY = (255, 0, 0), (102, 102, 102)          # the PNG's own two colours

# The fitted lines, in the PNG's pixels (x right, y down).
AXIS = 227.09                    # the mirror between the two halves
BAR, FOOT = -0.5780, -0.2685     # the bar's two edges: x by y; the foot's two edges: y by x
OUTER, INNER = 242.556, 293.692  # the bar's outer and inner edge: x = BAR * y + this
VERTICAL = 223.588               # the edge beside the gap, from the apex down
END_SLOPE, END = 0.02166, 205.30  # the foot's end: x = END_SLOPE * y + END (not quite vertical in the PNG)
TOP, BOTTOM = 310.656, 357.396   # the foot's upper and lower edge: y = FOOT * x + this


def halves() -> tuple[list[tuple[float, float]], list[tuple[float, float]]]:
    """The red half's six corners, clockwise from the apex, and the grey
    half, its mirror."""
    apex = (VERTICAL, (OUTER - VERTICAL) / -BAR)
    notch = (VERTICAL, (INNER - VERTICAL) / -BAR)
    y = (FOOT * INNER + TOP) / (1 - FOOT * BAR)
    inner = (BAR * y + INNER, y)
    y = (FOOT * END + TOP) / (1 - FOOT * END_SLOPE)
    end_top = (END_SLOPE * y + END, y)
    y = (FOOT * END + BOTTOM) / (1 - FOOT * END_SLOPE)
    end_bottom = (END_SLOPE * y + END, y)
    y = (FOOT * OUTER + BOTTOM) / (1 - FOOT * BAR)
    corner = (BAR * y + OUTER, y)
    red = [apex, notch, inner, end_top, end_bottom, corner]
    return red, [(2 * AXIS - x, y) for x, y in red]


def drawn(size: tuple[int, int], shapes, ground=None, over: int = 4) -> Image.Image:
    """Polygons drawn `over` times larger and brought down (smooth edges)."""
    big = Image.new("RGBA" if ground is None else "RGB", (size[0] * over, size[1] * over), ground or (0, 0, 0, 0))
    pen = ImageDraw.Draw(big)
    for points, colour in shapes:
        pen.polygon([(x * over, y * over) for x, y in points], fill=colour + ((255,) if ground is None else ()))
    return big.resize(size, Image.LANCZOS)


def check(red, grey) -> str:
    """How far the tracing is from the PNG, over the mark's part of it."""
    area = (0, 0, 450, 352)
    mine = drawn((450, 512), [(red, RED), (grey, GREY)], ground=(255, 255, 255), over=8).crop(area)
    diff = ImageChops.difference(mine, Image.open(SOURCE).convert("RGB").crop(area)).convert("L")
    hist = diff.histogram()
    return (f"against logo.png: mean difference {ImageStat.Stat(diff).mean[0]:.2f} of 255, "
            f"{sum(hist[41:])} pixels off by more than 40, the largest {max(i for i, n in enumerate(hist) if n)}")


def main() -> None:
    red, grey = halves()
    left, top = min(x for x, _ in red), min(y for _, y in red)
    w, h = max(x for x, _ in grey) - left, max(y for _, y in red) - top
    red = [(x - left, y - top) for x, y in red]               # in a box of its own from here on
    grey = [(x - left, y - top) for x, y in grey]

    def points(shape) -> str:
        return " ".join(f"{x:.2f},{y:.2f}" for x, y in shape)

    OUT.mkdir(exist_ok=True)
    (OUT / "qmt-znak.svg").write_text(
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w:.2f} {h:.2f}" width="{w:.2f}" height="{h:.2f}" '
        'role="img" aria-label="QMT">\n'
        "  <!-- QMT: the mark without the text. Traced on 15.12.2026 from the app's logo.png (450 x 512 px),\n"
        "       each edge a fitted straight line, the two halves exact mirrors. Not the author's original\n"
        "       vector file: if the studio has that one, it is the better source. -->\n"
        f'  <polygon fill="#ff0000" points="{points(red)}"/>\n'
        f'  <polygon fill="#666666" points="{points(grey)}"/>\n</svg>\n', encoding="utf-8")
    wide = 1600
    k = wide / w
    drawn((wide, round(h * k)), [([(x * k, y * k) for x, y in red], RED), ([(x * k, y * k) for x, y in grey], GREY)]
          ).save(OUT / "qmt-znak.png", optimize=True)

    # the square: the circle through the triangle's three corners, around the centre
    radius = ((w / 2) ** 2 + h ** 2) / (2 * h)                # its centre is this far under the apex
    side = 1000.0
    k = 0.80 * side / (2 * radius)

    def placed(shape):
        return [(side / 2 + (x - w / 2) * k, side / 2 + (y - radius) * k) for x, y in shape]

    (OUT / "qmt-znak-kvadrat.svg").write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1000 1000" width="1000" height="1000" role="img" '
        'aria-label="QMT">\n'
        "  <!-- QMT: the mark without the text, on a white square, placed for a round crop (the app's top bar,\n"
        "       a phone's icon): its three corners lie on a circle of 80% of the side around the centre.\n"
        "       The same tracing as qmt-znak.svg (15.12.2026). -->\n"
        '  <rect width="1000" height="1000" fill="#ffffff"/>\n'
        f'  <polygon fill="#ff0000" points="{points(placed(red))}"/>\n'
        f'  <polygon fill="#666666" points="{points(placed(grey))}"/>\n</svg>\n', encoding="utf-8")
    px = 1024 / side
    drawn((1024, 1024), [([(x * px, y * px) for x, y in placed(red)], RED),
                         ([(x * px, y * px) for x, y in placed(grey)], GREY)], ground=(255, 255, 255)
          ).save(OUT / "qmt-znak-kvadrat.png", optimize=True)
    print(f"the mark {w:.2f} x {h:.2f} → {OUT}")
    if "--check" in sys.argv[1:]:
        print(check(*halves()))


if __name__ == "__main__":
    main()
