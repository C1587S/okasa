"""Glyphs that explain a shallow water code such as GeoClaw.

Original schematic drawings. They use no data and encode no sizes. The number
of refinement levels, position marks or contour lines is a fixed symbol.
"""

from __future__ import annotations

import math
from collections.abc import Callable

from okasa.glyphs import GlyphContext, register_glyph
from okasa.scene.primitives import Box, Group

_MIN_TEXT = 11.0

Points = list[tuple[float, float]]


def _dash(ctx: GlyphContext) -> str | None:
    return "4 3" if ctx.unknown else None


def _unknown_frame(g: Group, w: float, h: float, ctx: GlyphContext) -> None:
    """A dashed outline around a glyph without a frame, when a size is unknown.

    The drawing itself stays solid, so a dashed path is never read as a forecast.
    """
    if ctx.unknown:
        c = ctx.theme.colors
        g.rect(0.5, 0.5, w - 1, h - 1, stroke=c.muted, sw=1, rx=2, dash=_dash(ctx))


def _pad(ctx: GlyphContext) -> float:
    """Room between the drawing and the dashed outline of an unknown size."""
    return 4.0 if ctx.unknown else 1.0


def _fit(w: float, h: float, aspect: float, pad: float = 1.0) -> Box:
    aw, ah = w - 2 * pad, h - 2 * pad
    bw = min(aw, ah * aspect)
    bh = bw / aspect
    return Box((w - bw) / 2, (h - bh) / 2, bw, bh)


def _map(box: Box, pts: Points) -> Points:
    """Map points from the unit square (0, 0 top left) into a box."""
    return [(box.x + box.w * u, box.y + box.h * v) for u, v in pts]


def _smooth(points: Points) -> str:
    """Smooth path through the points (Catmull-Rom as cubic Bezier segments)."""
    ext = [points[0], *points, points[-1]]
    out = [f"M{points[0][0]:.2f},{points[0][1]:.2f}"]
    for i in range(1, len(ext) - 2):
        p0, p1, p2, p3 = ext[i - 1], ext[i], ext[i + 1], ext[i + 2]
        c1 = (p1[0] + (p2[0] - p0[0]) / 6, p1[1] + (p2[1] - p0[1]) / 6)
        c2 = (p2[0] - (p3[0] - p1[0]) / 6, p2[1] - (p3[1] - p1[1]) / 6)
        out.append(f"C{c1[0]:.2f},{c1[1]:.2f} {c2[0]:.2f},{c2[1]:.2f} {p2[0]:.2f},{p2[1]:.2f}")
    return " ".join(out)


def _sample(fn: Callable[[float], float], box: Box, t0: float, t1: float, n: int = 24) -> Points:
    """Sample ``v = fn(u)`` for u in [t0, t1] in unit coordinates, mapped into the box."""
    return _map(box, [(t0 + (t1 - t0) * i / n, fn(t0 + (t1 - t0) * i / n)) for i in range(n + 1)])


def _poly(points: Points) -> str:
    return "M" + " L".join(f"{x:.2f},{y:.2f}" for x, y in points)


# amr --------------------------------------------------------------------------------------


def _grid(g: Group, box: Box, cols: int, rows: int, color: str, sw: float) -> None:
    for i in range(1, cols):
        x = box.x + box.w * i / cols
        g.line(x, box.y, x, box.y2, stroke=color, sw=sw)
    for i in range(1, rows):
        y = box.y + box.h * i / rows
        g.line(box.x, y, box.x2, y, stroke=color, sw=sw)


@register_glyph("amr")
def amr(g: Group, w: float, h: float, ctx: GlyphContext) -> None:
    """Adaptive mesh refinement: a coarse grid with two nested finer patches."""
    c = ctx.theme.colors
    box = _fit(w, h, 4 / 3)
    cw, ch = box.w / 4, box.h / 3
    g.rect(box.x, box.y, box.w, box.h, fill=c.card, stroke=c.ink, sw=1, dash=_dash(ctx))
    _grid(g, box, 4, 3, c.edge, 0.75)
    # level 2 covers 2 x 2 coarse cells and halves them
    p2 = Box(box.x + cw, box.y + ch, cw * 2, ch * 2)
    g.rect(p2.x, p2.y, p2.w, p2.h, fill=c.faint, stroke=c.ink, sw=1.25)
    _grid(g, p2, 4, 4, c.edge, 0.6)
    # level 3 covers 2 x 2 level-2 cells and halves them again
    p3 = Box(p2.x + p2.w / 4, p2.y + p2.h / 4, p2.w / 2, p2.h / 2)
    g.rect(p3.x, p3.y, p3.w, p3.h, fill=c.card, stroke=c.ink, sw=1.25)
    _grid(g, p3, 4, 4, c.edge, 0.5)


# wave -------------------------------------------------------------------------------------


def _bottom(u: float) -> float:
    """Sea floor rising to land on the right. 0 is the top of the box."""
    if u < 0.3:
        return 0.86
    if u > 0.92:
        return 0.3
    t = (u - 0.3) / 0.62
    return 0.86 - 0.56 * (3 * t * t - 2 * t * t * t)


def _surface(u: float) -> float:
    return 0.4 - 0.1 * math.exp(-(((u - 0.32) / 0.12) ** 2))


@register_glyph("wave")
def wave(g: Group, w: float, h: float, ctx: GlyphContext) -> None:
    """Shallow water: a surface over a sloping bottom that rises to land.

    With ``label=True`` and room it marks the depth ``h`` and the bottom ``B``.
    """
    c = ctx.theme.colors
    _unknown_frame(g, w, h, ctx)
    box = _fit(w, h, 4 / 3, _pad(ctx))
    floor = _sample(_bottom, box, 0.0, 1.0, 30)
    g.polygon(
        [*floor, (box.x2, box.y2), (box.x, box.y2)], fill=c.faint, stroke=None, sw=1
    )  # quiet fill of the ground
    g.path(_poly(floor), stroke=c.edge, sw=1.25)
    # the shore: where the surface meets the bottom
    shore = next(i / 200 for i in range(200) if _bottom(i / 200) <= _surface(i / 200))
    g.path(_poly(_sample(_surface, box, 0.0, shore, 30)), stroke=c.ink, sw=1.5)
    room = bool(ctx.params.get("label")) and w >= 88 and h >= 64
    if room:
        u = 0.14
        x = box.x + box.w * u
        y1 = box.y + box.h * _surface(u) + 2
        y2 = box.y + box.h * _bottom(u) - 2
        g.line(x, y1 + 3, x, y2 - 3, stroke=c.muted, sw=1)
        g.arrow_head(x, y1, -math.pi / 2, fill=c.muted, size=4)
        g.arrow_head(x, y2, math.pi / 2, fill=c.muted, size=4)
        g.text(x + 4, (y1 + y2) / 2 + 4, "h", size=12, fill=c.ink, family="serif", italic=True)
        bx = box.x + box.w * 0.82
        g.text(bx, box.y2 - 5, "B", size=12, fill=c.ink, family="serif", italic=True)


# gauge ------------------------------------------------------------------------------------


def _shore(u: float) -> float:
    """Ground of the gauge glyph: sea floor on the left, rising to land on the right."""
    if u < 0.35:
        return 0.9
    if u > 0.85:
        return 0.42
    t = (u - 0.35) / 0.5
    return 0.9 - 0.48 * (3 * t * t - 2 * t * t * t)


_LEVEL = 0.5  # still water level of the gauge glyph, 0 is the top


@register_glyph("gauge")
def gauge(g: Group, w: float, h: float, ctx: GlyphContext) -> None:
    """Gauge: a tall staff at a fixed place near the shore, with a level mark.

    The staff dominates. A very short trace with an end dot says that it
    records. There is no plot, so it does not read as a time series.
    """
    c = ctx.theme.colors
    _unknown_frame(g, w, h, ctx)
    box = _fit(w, h, 4 / 3, _pad(ctx))
    # ground and water
    ground = _sample(_shore, box, 0.0, 1.0, 30)
    g.polygon([*ground, (box.x2, box.y2), (box.x, box.y2)], fill=c.faint)
    g.path(_poly(ground), stroke=c.edge, sw=1.25)
    shore = next(i / 200 for i in range(200) if _shore(i / 200) <= _LEVEL)
    level = box.y + box.h * _LEVEL
    g.line(box.x, level, box.x + box.w * shore, level, stroke=c.edge, sw=1.25, cap="butt")
    # the staff: a tall board with a scale, standing in the water near the shore
    bw = max(5.0, box.w * 0.11)
    sx = box.x + box.w * 0.44
    top = box.y + 1
    bottom = box.y + box.h * _shore(0.44 + bw / box.w / 2)
    g.rect(sx, top, bw, bottom - top, fill=c.card, stroke=c.ink, sw=1.5)
    for k in range(1, 8):
        y = top + (bottom - top) * k / 8
        g.line(sx, y, sx + bw * (0.4 if k % 2 else 0.7), y, stroke=c.ink, sw=1)
    # the level mark: a filled triangle that points at the staff at the water line
    tri = max(3.0, box.h * 0.09)
    x0 = sx - 1.5
    g.polygon(
        [(x0, level), (x0 - tri * 1.4, level - tri), (x0 - tri * 1.4, level + tri)], fill=c.ink
    )
    # a very short trace with an end dot: it records, at this place
    tx = sx + bw + max(3.0, box.w * 0.05)
    span = box.w * 0.24
    y0 = box.y + box.h * 0.16
    amp = max(1.5, box.h * 0.05)
    trace = [(tx + span * i / 12, y0 + amp * math.sin(i * math.pi / 4)) for i in range(13)]
    g.path(_poly(trace), stroke=c.ink, sw=1.25)
    ex, ey = trace[-1]
    g.circle(ex, ey, max(1.5, box.h * 0.035), fill=c.ink)


# track ------------------------------------------------------------------------------------

_TRACK = [(0.04, 0.9), (0.28, 0.8), (0.48, 0.62), (0.6, 0.42), (0.68, 0.22), (0.72, 0.05)]
_COAST = [(0.62, 0.0), (0.74, 0.3), (0.84, 0.46), (0.9, 0.72), (1.0, 0.9)]


@register_glyph("track")
def track(g: Group, w: float, h: float, ctx: GlyphContext) -> None:
    """Storm track: a path with position marks and one eye mark, toward a coast."""
    c = ctx.theme.colors
    _unknown_frame(g, w, h, ctx)
    box = _fit(w, h, 4 / 3, _pad(ctx))
    coast = _map(box, _COAST)
    g.polygon([*coast, (box.x2, box.y)], fill=c.faint)
    g.path(_smooth(coast), stroke=c.edge, sw=1)
    pts = _map(box, _TRACK)
    d = _smooth(pts[:-1])
    g.path(d, stroke=c.ink, sw=1.25)
    (x1, y1), (x2, y2) = pts[-2], pts[-1]
    angle = math.atan2(y2 - y1, x2 - x1)
    g.line(x1, y1, x2 - 4 * math.cos(angle), y2 - 4 * math.sin(angle), stroke=c.ink, sw=1.25)
    g.arrow_head(x2, y2, angle, fill=c.ink, size=max(4.5, box.h * 0.1))
    r = max(1.4, box.h * 0.035)
    for x, y in pts[:3]:
        g.circle(x, y, r, fill=c.ink)
    ex, ey = pts[3]
    eye = max(3.5, box.h * 0.1)
    g.circle(ex, ey, eye, fill=c.card, stroke=c.ink, sw=1.5)
    g.circle(ex, ey, r, fill=c.ink)


# topo -------------------------------------------------------------------------------------


@register_glyph("topo")
def topo(g: Group, w: float, h: float, ctx: GlyphContext) -> None:
    """Topography: contour lines of a hill and of the sea floor, and a shore line."""
    c = ctx.theme.colors
    box = _fit(w, h, 4 / 3)

    def shore(off: float) -> Points:
        return _map(
            box,
            [(0.0, 0.74 + off), (0.26, 0.66 + off), (0.46, 0.54 + off), (0.64, 0.5 + off),
             (0.82, 0.36 + off), (1.0, 0.3 + off)],
        )  # fmt: skip

    def loop(cx: float, cy: float, rx: float, ry: float) -> Points:
        wobble = (1.0, 0.88, 1.06, 0.92, 1.1, 0.9, 1.02, 0.86)
        pts = [
            (cx + rx * k * math.cos(i * math.pi / 4), cy + ry * k * math.sin(i * math.pi / 4))
            for i, k in enumerate(wobble)
        ]
        return _map(box, [*pts, pts[0], pts[1], pts[2]])[:-1]

    line = shore(0.0)
    g.polygon([(box.x, box.y), *line, (box.x2, box.y)], fill=c.faint)  # land above the shore
    for off in (0.14, 0.27):  # sea floor contours, parallel to the shore
        g.path(_smooth(shore(off)), stroke=c.edge, sw=0.75)
    g.path(_smooth(loop(0.56, 0.24, 0.3, 0.17)), stroke=c.edge, sw=0.85)  # a hill on land
    g.path(_smooth(loop(0.6, 0.22, 0.13, 0.075)), stroke=c.edge, sw=0.85)
    g.path(_smooth(line), stroke=c.ink, sw=1.5)
    g.rect(box.x, box.y, box.w, box.h, stroke=c.edge, sw=1, dash=_dash(ctx))


# riemann ----------------------------------------------------------------------------------


@register_glyph("riemann")
def riemann(g: Group, w: float, h: float, ctx: GlyphContext) -> None:
    """Riemann problem: a jump between two cells and two waves leaving it."""
    c = ctx.theme.colors
    _unknown_frame(g, w, h, ctx)
    box = _fit(w, h, 4 / 3, _pad(ctx))
    base = box.y2 - 1
    x0, xm, x1 = box.x + box.w * 0.06, box.cx, box.x2 - box.w * 0.06
    left, right = box.y + box.h * 0.42, box.y + box.h * 0.66
    g.rect(x0, left, xm - x0, base - left, fill=c.faint)
    g.rect(xm, right, x1 - xm, base - right, fill=c.faint)
    g.line(x0, left, xm, left, stroke=c.ink, sw=1.5, cap="butt")
    g.line(xm, right, x1, right, stroke=c.ink, sw=1.5, cap="butt")
    for x in (x0, x1):
        g.line(x, box.y + box.h * 0.3, x, base, stroke=c.edge, sw=1, cap="butt")
    g.line(xm, box.y + 1, xm, base, stroke=c.ink, sw=1, cap="butt")
    g.line(x0 - 1, base, x1 + 1, base, stroke=c.edge, sw=1, cap="butt")
    y = box.y + box.h * 0.17
    reach = box.w * 0.3
    head = max(4.5, box.h * 0.1)
    g.arrow(xm - 2, y, xm - reach, y, stroke=c.ink, sw=1.25, head=head)
    g.arrow(xm + 2, y, xm + reach, y, stroke=c.ink, sw=1.25, head=head)
