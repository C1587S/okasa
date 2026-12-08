#!/usr/bin/env python3
"""Generate the okasa brand assets under docs/assets/brand/.

The toad is drawn as centrelines. Each line is inked with a seeded wobble of
position and width, then stroked into a filled outline with round caps and
joins. The SVG files hold plain filled paths: no filters, no text, no external
references. The same input gives the same bytes on every run.

    uv run python scripts/brand/make_brand.py             # SVG, PNG, ICO
    uv run python scripts/brand/make_brand.py --svg-only  # SVG only

PNG export needs rsvg-convert. favicon.ico needs ImageMagick (magick).
The wordmark is Lato Bold 2.015 (SIL Open Font License 1.1), read from the
copy that ships with mkdocs, or from --font.
"""

from __future__ import annotations

import argparse
import importlib.util
import itertools
import math
import random
import shutil
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "docs" / "assets" / "brand"

GROUND = "#292419"  # Dark Gold ground
PIGMENT = "#D4AF37"  # Dark Gold pigment
STONE = "#F5F0E3"  # light ground, same hue as the pigment
BLACK = "#000000"
WHITE = "#FFFFFF"

SEED = 9  # fixed: the drawing is chosen once, by eye
W = 26.0  # stroke weight of the large mark, design units
TOE = 0.72 * W  # toes: same family, lighter
SMALL_W = 1.0  # stroke weight of the small mark, on a 16 unit grid: one pixel at 16 px

Point = tuple[float, float]
Poly = list[Point]


# --------------------------------------------------------------- geometry


def _sub(a: Point, b: Point) -> Point:
    return (a[0] - b[0], a[1] - b[1])


def _unit(v: Point) -> Point:
    n = math.hypot(v[0], v[1]) or 1.0
    return (v[0] / n, v[1] / n)


def _lerp(a: Point, b: Point, t: float) -> Point:
    return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)


def resample(points: list[Point], step: float) -> list[Point]:
    """Polyline through the points, resampled about every step, corners kept."""
    out = [points[0]]
    for a, b in itertools.pairwise(points):
        n = max(1, math.ceil(math.dist(a, b) / step))
        out.extend(_lerp(a, b, k / n) for k in range(1, n + 1))
    return out


def smooth(points: list[Point], step: float) -> list[Point]:
    """Catmull-Rom curve through the points, sampled about every step."""
    ext = [points[0], *points, points[-1]]
    out = [points[0]]
    for i in range(1, len(ext) - 2):
        p0, p1, p2, p3 = ext[i - 1], ext[i], ext[i + 1], ext[i + 2]
        n = max(2, math.ceil(math.dist(p1, p2) / step))
        for k in range(1, n + 1):
            t = k / n
            t2, t3 = t * t, t * t * t
            out.append(
                tuple(
                    0.5
                    * (
                        2 * p1[j]
                        + (-p0[j] + p2[j]) * t
                        + (2 * p0[j] - 5 * p1[j] + 4 * p2[j] - p3[j]) * t2
                        + (-p0[j] + 3 * p1[j] - 3 * p2[j] + p3[j]) * t3
                    )
                    for j in (0, 1)
                )
            )
    return out


def spiral(r0: float, r1: float, pitch: float, theta_end: float, step: float) -> list[Point]:
    """Archimedean spiral from radius r0 out to r1, ending at angle theta_end."""
    a = pitch / (2 * math.pi)
    theta0 = theta_end - (r1 - r0) / a
    out = []
    t = theta0
    while t < theta_end:
        r = r0 + a * (t - theta0)
        out.append((r * math.cos(t), r * math.sin(t)))
        t += step / max(r, 4.0)
    out.append((r1 * math.cos(theta_end), r1 * math.sin(theta_end)))
    return out


def _arc(c: Point, a0: float, delta: float, r: float) -> list[Point]:
    """Points on an arc from angle a0 over delta, end points included."""
    n = max(1, math.ceil(abs(delta) / (math.pi / 16)))
    return [
        (c[0] + r * math.cos(a0 + delta * k / n), c[1] + r * math.sin(a0 + delta * k / n))
        for k in range(n + 1)
    ]


def _wrap(a: float) -> float:
    while a <= -math.pi:
        a += 2 * math.pi
    while a > math.pi:
        a -= 2 * math.pi
    return a


def outline(pts: list[Point], half: list[float]) -> Poly:
    """Filled outline of a variable-width stroke with round caps and joins.

    Every outline winds the same way, so overlapping strokes unite under the
    nonzero fill rule.
    """
    n = len(pts)
    d = [_unit(_sub(pts[i + 1], pts[i])) for i in range(n - 1)]
    nrm = [(-y, x) for x, y in d]
    left: list[Point] = []
    right: list[Point] = []
    for i in range(n):
        p, h = pts[i], half[i]
        na = nrm[max(i - 1, 0)]
        nb = nrm[min(i, n - 2)]
        turn = _wrap(math.atan2(nb[1], nb[0]) - math.atan2(na[1], na[0]))
        if abs(turn) < math.radians(25):
            m = _unit((na[0] + nb[0], na[1] + nb[1]))
            k = h / max(m[0] * na[0] + m[1] * na[1], 0.5)
            left.append((p[0] + m[0] * k, p[1] + m[1] * k))
            right.append((p[0] - m[0] * k, p[1] - m[1] * k))
            continue
        ain = math.atan2(na[1], na[0])
        if turn > 0:  # the normal side is inside the turn
            left += [(p[0] + na[0] * h, p[1] + na[1] * h), (p[0] + nb[0] * h, p[1] + nb[1] * h)]
            right += _arc(p, ain + math.pi, turn, h)
        else:
            left += _arc(p, ain, turn, h)
            right += [(p[0] - na[0] * h, p[1] - na[1] * h), (p[0] - nb[0] * h, p[1] - nb[1] * h)]
    end = _arc(pts[-1], math.atan2(nrm[-1][1], nrm[-1][0]), -math.pi, half[-1])
    start = _arc(pts[0], math.atan2(-nrm[0][1], -nrm[0][0]), -math.pi, half[0])
    return left + end[1:-1] + right[::-1] + start[1:-1]


def disc(c: Point, r: float) -> Poly:
    """A filled dot that winds the same way as a stroke."""
    return outline([(c[0] - 0.01, c[1]), (c[0] + 0.01, c[1])], [r, r])


class Wobble:
    """Smooth, seeded variation along the arc length of a line."""

    def __init__(self, rng: random.Random, amp: float, lo: float, hi: float) -> None:
        self.terms = [
            (
                amp * rng.uniform(0.5, 1.0) / 2,
                2 * math.pi / rng.uniform(lo, hi),
                rng.uniform(0, 2 * math.pi),
            )
            for _ in range(3)
        ]

    def __call__(self, s: float) -> float:
        return sum(a * math.sin(k * s + p) for a, k, p in self.terms)


def ink(
    pts: list[Point],
    width: float,
    rng: random.Random,
    jitter: float = 1.6,
    wvar: float = 0.09,
    calm: float = 0.0,
) -> Poly:
    """Stroke a centreline as if painted: a slight wander and a varying width.

    `calm` is the share of the line, from its start, where the wobble fades in.
    """
    jx, jy = Wobble(rng, jitter, 60, 170), Wobble(rng, jitter, 60, 170)
    jw = Wobble(rng, wvar, 45, 130)
    s, acc, prev = [], 0.0, pts[0]
    for p in pts:
        acc += math.dist(prev, p)
        s.append(acc)
        prev = p
    ramp = calm * acc

    def fade(t: float) -> float:
        if t >= ramp:
            return 1.0
        u = t / ramp
        return u * u * (3 - 2 * u)

    moved = [(x + fade(t) * jx(t), y + fade(t) * jy(t)) for (x, y), t in zip(pts, s, strict=True)]
    half = [width / 2 * (1 + fade(t) * jw(t)) for t in s]
    return outline(moved, half)


def simplify(poly: Poly, tol: float) -> Poly:
    """Ramer-Douglas-Peucker on an open point list."""
    if len(poly) < 3:
        return poly
    keep = [False] * len(poly)
    keep[0] = keep[-1] = True
    stack = [(0, len(poly) - 1)]
    while stack:
        i, j = stack.pop()
        a, b = poly[i], poly[j]
        dx, dy = b[0] - a[0], b[1] - a[1]
        ln = math.hypot(dx, dy) or 1e-9
        far, idx = -1.0, -1
        for k in range(i + 1, j):
            p = poly[k]
            dist = abs(dy * (p[0] - a[0]) - dx * (p[1] - a[1])) / ln
            if dist > far:
                far, idx = dist, k
        if far > tol:
            keep[idx] = True
            stack += [(i, idx), (idx, j)]
    return [p for p, k in zip(poly, keep, strict=True) if k]


# --------------------------------------------------------------- drawings


def toad(seed: int = SEED) -> list[Poly]:
    """The large mark: a toad seen from above, its back a spiral.

    Design units, body centre at the origin, y down. Drawn freely in the
    manner of altiplano rock paintings, not traced from any pictograph.
    """
    rng = random.Random(seed)
    polys: list[Poly] = []

    # back: a spiral turning clockwise out from a round inner end. Its outer end
    # runs on into the left hind leg as one line, so no loose tail is left.
    r0, r1, pitch, end = 16.0, 108.0, 44.0, math.radians(140)
    back = spiral(r0, r1, pitch, end, 3.0)
    a = pitch / (2 * math.pi)

    def body_edge(phi: float) -> float:
        return r1 - a * ((end - phi) % (2 * math.pi))

    # head: one arc above the back, ends turned down
    head = [(-56, -116), (-40, -140), (0, -150), (40, -140), (56, -116)]
    head = [(x + rng.uniform(-2, 2), y + rng.uniform(-2, 2)) for x, y in head]
    polys.append(ink(smooth(head, 3.0), W, rng))

    # limbs: shoulder, elbow, hand, mirrored by hand, not by copy
    limbs = (((80, -60), (150, -94), (170, -168)), ((80, 68), (154, 110), (174, 186)))
    for sx in (-1, 1):
        for i, (sh, el, hd) in enumerate(limbs):
            phi = math.atan2(sh[1], sx * sh[0]) % (2 * math.pi)
            r = body_edge(phi)
            shoulder = (r * math.cos(phi), r * math.sin(phi))
            elbow = (sx * el[0] + rng.uniform(-4, 4), el[1] + rng.uniform(-4, 4))
            hand = (sx * hd[0] + rng.uniform(-4, 4), hd[1] + rng.uniform(-4, 4))
            if sx == -1 and i == 1:
                leg = resample([back[-1], elbow, hand], 4.0)[1:]
                length = sum(math.dist(p, q) for p, q in itertools.pairwise(back))
                total = length + sum(
                    math.dist(p, q) for p, q in itertools.pairwise([back[-1], *leg])
                )
                polys.append(ink(back + leg, W, rng, calm=0.12 * length / total))
            else:
                polys.append(ink(resample([shoulder, elbow, hand], 4.0), W, rng))
            u = _unit(_sub(hand, elbow))
            base = math.atan2(u[1], u[0])
            for spread, length in ((-40, 32), (0, 36), (40, 32)):
                t = base + math.radians(spread + rng.uniform(-4, 4))
                length += rng.uniform(-2, 2)
                tip = (hand[0] + length * math.cos(t), hand[1] + length * math.sin(t))
                polys.append(ink(resample([hand, tip], 3.0), TOE, rng, jitter=0.6))
    return polys


def rounded_rect(x0: float, y0: float, x1: float, y1: float, r: float) -> list[Point]:
    """Closed centreline of a rectangle with round corners, from the top middle."""
    pts: list[Point] = [((x0 + x1) / 2, y0)]
    corners = (
        (x1 - r, y0 + r, -90),
        (x1 - r, y1 - r, 0),
        (x0 + r, y1 - r, 90),
        (x0 + r, y0 + r, 180),
    )
    for cx, cy, start in corners:
        for k in range(9):
            t = math.radians(start + 90 * k / 8)
            pts.append((cx + r * math.cos(t), cy + r * math.sin(t)))
    pts.append(pts[0])
    return pts


def toad_small() -> list[Poly]:
    """The small mark, on a 16 unit grid: a round ring, a centre dot, four limbs.

    For 24 to 48 px. The silhouette is an X, as in the block toad: hands and
    feet at the four corners, the body round and a little taller than wide
    (1:1.1), so it does not read as an eye. The head is a short
    thick bar, so it does not read as a shackle over the ring. No toes and no
    wobble: at this size they read as noise.
    """
    h = SMALL_W / 2
    ring = resample(rounded_rect(5.5, 6.3, 10.5, 11.7, 2.4), 0.25)
    polys = [outline(ring, [h] * len(ring)), disc((8.0, 9.0), 1.0)]
    polys.append(outline([(7.1, 4.0), (8.9, 4.0)], [0.85, 0.85]))
    # limbs start on the ring's centreline, so their round ends stay inside the ring stroke
    upper = ((6.2, 7.0), (3.0, 6.3), (1.6, 1.6))
    lower = ((6.2, 11.0), (3.0, 11.7), (1.6, 14.4))
    for sx in (-1, 1):
        for pts in (upper, lower):
            line = resample([(8 + sx * (x - 8), y) for x, y in pts], 0.25)
            polys.append(outline(line, [h] * len(line)))
    return polys


# The 16 px mark is drawn pixel by pixel, from the same silhouette, so it stays sharp.
# Limbs follow the block toad: a vertical forearm, then a diagonal to the body.
PIXELS = (
    "................",
    ".#............#.",
    ".#............#.",
    ".#............#.",
    "..#...####...#..",
    "...#........#...",
    "....#.####.#....",
    ".....#....#.....",
    ".....#.##.#.....",
    ".....#.##.#.....",
    ".....#....#.....",
    "....#.####.#....",
    "...#........#...",
    "..#..........#..",
    ".##..........##.",
    "................",
)


def pixel_path() -> str:
    """Path data for PIXELS, one rectangle per horizontal run."""
    out = []
    for y, row in enumerate(PIXELS):
        x = 0
        while x < len(row):
            if row[x] == "#":
                n = len(row[x:]) - len(row[x:].lstrip("#"))
                out.append(f"M{x} {y}h{n}v1h-{n}z")
                x += n
            else:
                x += 1
    return "".join(out)


# --------------------------------------------------------------- the wordmark


def find_font(explicit: str | None) -> Path:
    if explicit:
        return Path(explicit)
    spec = importlib.util.find_spec("mkdocs")
    if spec is None or spec.origin is None:
        raise SystemExit("Lato Bold not found: install the dev group or pass --font")
    return Path(spec.origin).parent / "themes" / "readthedocs" / "css" / "fonts" / "lato-bold.woff"


class Wordmark:
    """Lowercase `okasa` in Lato Bold, as outlines. Font units, baseline at y = 0."""

    TEXT = "okasa"
    TRACK = -10  # font units between letters, a slight tightening at display size

    def __init__(self, font_path: Path) -> None:
        from fontTools.pens.boundsPen import BoundsPen
        from fontTools.ttLib import TTFont

        self.font = TTFont(str(font_path))
        version = self.font["name"].getDebugName(5) or ""
        licence = self.font["name"].getDebugName(13) or ""
        if "2.015" not in version or "Open Font License" not in licence:
            raise SystemExit(f"unexpected font: {version!r}")
        self.glyphs = self.font.getGlyphSet()
        cmap = self.font.getBestCmap()
        self.names = [cmap[ord(ch)] for ch in self.TEXT]
        self.offsets, x = [], 0
        for name in self.names:
            self.offsets.append(x)
            x += self.font["hmtx"][name][0] + self.TRACK
        xs, ys = [], []
        for name, off in zip(self.names, self.offsets, strict=True):
            pen = BoundsPen(self.glyphs)
            self.glyphs[name].draw(pen)
            x0, y0, x1, y1 = pen.bounds
            xs += [x0 + off, x1 + off]
            ys += [y0, y1]
        self.bounds = (min(xs), min(ys), max(xs), max(ys))  # y up
        self.x_height = self.font["OS/2"].sxHeight

    def path(self, scale: float, left: float, baseline: float) -> str:
        """SVG path data with the ink's left edge at `left` and the baseline at `baseline`."""
        from fontTools.pens.svgPathPen import SVGPathPen
        from fontTools.pens.transformPen import TransformPen

        pen = SVGPathPen(self.glyphs, ntos=fmt)
        for name, off in zip(self.names, self.offsets, strict=True):
            tx = left + (off - self.bounds[0]) * scale
            self.glyphs[name].draw(TransformPen(pen, (scale, 0, 0, -scale, tx, baseline)))
        return pen.getCommands()


# --------------------------------------------------------------- SVG output


def fmt(v: float, nd: int = 1) -> str:
    s = f"{v:.{nd}f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def bbox(polys: list[Poly]) -> tuple[float, float, float, float]:
    xs = [p[0] for poly in polys for p in poly]
    ys = [p[1] for poly in polys for p in poly]
    return min(xs), min(ys), max(xs), max(ys)


def place(polys: list[Poly], box: tuple[float, float, float, float]) -> tuple[list[Poly], float]:
    """Scale and centre the drawing into box (x, y, w, h). Returns polys and scale."""
    x0, y0, x1, y1 = bbox(polys)
    bx, by, bw, bh = box
    k = min(bw / (x1 - x0), bh / (y1 - y0))
    ox = bx + (bw - (x1 - x0) * k) / 2 - x0 * k
    oy = by + (bh - (y1 - y0) * k) / 2 - y0 * k
    return [[(ox + x * k, oy + y * k) for x, y in poly] for poly in polys], k


def path_data(polys: list[Poly], tol: float, nd: int = 1) -> str:
    out = []
    for poly in polys:
        pts = simplify(poly, tol)
        head = f"M{fmt(pts[0][0], nd)} {fmt(pts[0][1], nd)}L"
        out.append(head + " ".join(f"{fmt(x, nd)} {fmt(y, nd)}" for x, y in pts[1:]) + "Z")
    return "".join(out)


def svg(w: float, h: float, body: list[str]) -> str:
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{fmt(w)}" height="{fmt(h)}" '
        f'viewBox="0 0 {fmt(w)} {fmt(h)}" role="img" aria-label="okasa">\n'
        + "\n".join(body)
        + "\n</svg>\n"
    )


def p(d: str, fill: str) -> str:
    return f'<path fill="{fill}" d="{d}"/>'


def ground(w: float, h: float, fill: str, rx: float = 0) -> str:
    r = f' rx="{fmt(rx)}"' if rx else ""
    return f'<rect width="{fmt(w)}" height="{fmt(h)}"{r} fill="{fill}"/>'


INKS = {"gold": PIGMENT, "dark": GROUND, "black": BLACK, "white": WHITE}
TILES = {"gold-on-dark": (PIGMENT, GROUND), "dark-on-light": (GROUND, STONE)}


def lockup(big: list[Poly], word: Wordmark, kind: str) -> tuple[float, float, str, str]:
    """Mark and wordmark. Returns width, height, mark path, word path."""
    mark_h = 256.0
    x0, y0, x1, y1 = bbox(big)
    mark_w = (x1 - x0) * mark_h / (y1 - y0)
    wx0, wy0, wx1, wy1 = word.bounds
    pad = 24.0
    if kind == "horizontal":
        s = 0.40 * mark_h / wy1  # k at 0.40 of the mark: stems within 15% of the mark stroke
        gap = 0.24 * mark_h
        word_w = (wx1 - wx0) * s
        width = pad + mark_w + gap + word_w + pad
        height = pad + mark_h + pad
        marks, _ = place(big, (pad, pad, mark_w, mark_h))
        centre = pad + mark_h * 0.5
        baseline = centre + word.x_height * s / 2
        words = word.path(s, pad + mark_w + gap, baseline)
    else:
        s = 1.0 * mark_w / (wx1 - wx0)
        gap = 0.12 * mark_h
        word_w = (wx1 - wx0) * s
        width = pad + max(mark_w, word_w) + pad
        top = (wy1) * s
        height = pad + mark_h + gap + top - wy0 * s + pad
        marks, _ = place(big, ((width - mark_w) / 2, pad, mark_w, mark_h))
        baseline = pad + mark_h + gap + top
        words = word.path(s, (width - word_w) / 2, baseline)
    return width, height, path_data(marks, 0.15), words


# --------------------------------------------------------------- main


def write(name: str, text: str) -> Path:
    path = OUT / name
    path.write_text(text, encoding="utf-8")
    return path


def build_svgs(word: Wordmark) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    big = toad()
    small = toad_small()

    # large mark, 512 canvas
    flat, _ = place(big, (32, 32, 448, 448))
    d = path_data(flat, 0.2)
    for name, fill in INKS.items():
        write(f"mark-{name}.svg", svg(512, 512, [p(d, fill)]))
    tile, _ = place(big, (96, 96, 320, 320))
    dt = path_data(tile, 0.2)
    for name, (fg, bg) in TILES.items():
        write(f"mark-{name}.svg", svg(512, 512, [ground(512, 512, bg), p(dt, fg)]))

    # small mark, 16 grid, drawn in place
    ds = path_data(small, 0.01, nd=2)
    for name, fill in INKS.items():
        write(f"mark-small-{name}.svg", svg(16, 16, [p(ds, fill)]))
    for name, (fg, bg) in TILES.items():
        write(f"mark-small-{name}.svg", svg(16, 16, [ground(16, 16, bg, rx=2), p(ds, fg)]))
    # pixel drawing, the 16 px asset
    dp = pixel_path()
    for name, fill in INKS.items():
        write(f"mark-pixel-{name}.svg", svg(16, 16, [p(dp, fill)]))
    for name, (fg, bg) in TILES.items():
        write(f"mark-pixel-{name}.svg", svg(16, 16, [ground(16, 16, bg, rx=2), p(dp, fg)]))
    write("favicon.svg", svg(16, 16, [ground(16, 16, GROUND, rx=2), p(dp, PIGMENT)]))

    # wordmark alone: k height 160 units
    wx0, wy0, wx1, wy1 = word.bounds
    s = 160 / wy1
    pad = 16.0
    ww, wh = (wx1 - wx0) * s + 2 * pad, (wy1 - wy0) * s + 2 * pad
    dw = word.path(s, pad, pad + wy1 * s)
    for name, fill in INKS.items():
        write(f"wordmark-{name}.svg", svg(ww, wh, [p(dw, fill)]))

    # lockups
    for kind in ("horizontal", "stacked"):
        lw, lh, dm, dword = lockup(big, word, kind)
        for name, fill in INKS.items():
            write(f"lockup-{kind}-{name}.svg", svg(lw, lh, [p(dm, fill), p(dword, fill)]))
        if kind == "horizontal":
            write("logo-light.svg", svg(lw, lh, [p(dm, GROUND), p(dword, GROUND)]))
            write("logo-dark.svg", svg(lw, lh, [p(dm, PIGMENT), p(dword, PIGMENT)]))
            # social preview: 1280 x 640, the lockup centred on the ground
            k = 820 / lw
            tx, ty = fmt((1280 - lw * k) / 2), fmt((640 - lh * k) / 2)
            body = [
                ground(1280, 640, GROUND),
                f'<g transform="translate({tx} {ty}) scale({k:.4f})">',
                p(dm, PIGMENT),
                p(dword, PIGMENT),
                "</g>",
            ]
            write("social-preview.svg", svg(1280, 640, body))
    # apple touch icon: large mark on the ground, square, no transparency
    da = path_data(place(big, (30, 30, 120, 120))[0], 0.1)
    write("apple-touch-icon.svg", svg(180, 180, [ground(180, 180, GROUND), p(da, PIGMENT)]))


def rsvg(src: Path, dst: Path, w: int, h: int | None = None) -> None:
    cmd = ["rsvg-convert", "-w", str(w)]
    if h:
        cmd += ["-h", str(h)]
    subprocess.run([*cmd, "-o", str(dst), str(src)], check=True)


def build_rasters() -> None:
    if not shutil.which("rsvg-convert"):
        raise SystemExit("rsvg-convert not found: rerun with --svg-only")
    png = OUT / "png"
    png.mkdir(exist_ok=True)
    for name in ("gold-on-dark", "dark-on-light", "black", "white"):
        rsvg(OUT / f"mark-{name}.svg", png / f"mark-{name}-512.png", 512)
    rsvg(OUT / "mark-small-gold-on-dark.svg", png / "mark-small-gold-on-dark-32.png", 32)
    for kind, w in (("horizontal", 960), ("stacked", 480)):
        for name in ("gold", "dark"):
            rsvg(OUT / f"lockup-{kind}-{name}.svg", png / f"lockup-{kind}-{name}-{w}.png", w)
    rsvg(OUT / "apple-touch-icon.svg", OUT / "apple-touch-icon.png", 180)
    rsvg(OUT / "social-preview.svg", OUT / "social-preview.png", 1280, 640)
    if not shutil.which("magick"):
        raise SystemExit("magick not found: favicon.ico not written")
    with tempfile.TemporaryDirectory() as tmp:
        parts = []
        # 16 px from the pixel drawing, 32 and 48 px from the small mark
        for size, src in (
            (16, "favicon.svg"),
            (32, "mark-small-gold-on-dark.svg"),
            (48, "mark-small-gold-on-dark.svg"),
        ):
            part = Path(tmp) / f"{size}.png"
            rsvg(OUT / src, part, size)
            parts.append(str(part))
        subprocess.run(["magick", *parts, str(OUT / "favicon.ico")], check=True)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--svg-only", action="store_true", help="skip PNG and ICO export")
    ap.add_argument("--font", help="path to Lato Bold 2.015 (woff or ttf)")
    args = ap.parse_args()
    build_svgs(Wordmark(find_font(args.font)))
    if not args.svg_only:
        build_rasters()


if __name__ == "__main__":
    main()
