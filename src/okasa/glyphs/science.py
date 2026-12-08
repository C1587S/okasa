"""Science glyphs: maps, rasters, curves, series, distributions, files and code.

All drawings are schematic. They use no data, no randomness and no sizes.
"""

from __future__ import annotations

import math
from collections.abc import Callable

from okasa.glyphs import GlyphContext, dim_color, register_glyph
from okasa.scene.primitives import Group
from okasa.scene.text import text_width

_MIN_TEXT = 11.0
_PAD = 2.0

Box4 = tuple[float, float, float, float]
Points = list[tuple[float, float]]


def _dash(ctx: GlyphContext) -> str | None:
    return "4 3" if ctx.unknown else None


def _role(ctx: GlyphContext, index: int, fallback: str) -> str:
    """Colour of the n-th dimension, or of a fallback role."""
    if len(ctx.dims) > index:
        return dim_color(ctx.theme, ctx.dims[index])
    return ctx.theme.role(fallback).color


def _axes(g: Group, w: float, h: float, ctx: GlyphContext) -> Box4:
    """Draw a left and a bottom axis. Return the plot box as (x0, y0, x1, y1)."""
    c = ctx.theme.colors
    x0, y0, x1, y1 = _PAD + 1, _PAD, w - _PAD, h - _PAD - 1
    g.line(x0, y0, x0, y1, stroke=c.edge, sw=1, dash=_dash(ctx))
    g.line(x0, y1, x1, y1, stroke=c.edge, sw=1, dash=_dash(ctx))
    return x0 + 3, y0 + 2, x1 - 1, y1 - 3


def _sample(fn: Callable[[float], float], box: Box4, n: int = 28) -> Points:
    """Sample ``fn`` on [0, 1] into points inside the box. ``fn`` maps to [0, 1], 1 is up."""
    x0, y0, x1, y1 = box
    pts = []
    for i in range(n + 1):
        t = i / n
        pts.append((x0 + (x1 - x0) * t, y1 - (y1 - y0) * min(1.0, max(0.0, fn(t)))))
    return pts


def _d(points: Points) -> str:
    return "M" + " L".join(f"{x:.2f} {y:.2f}" for x, y in points)


# map ----------------------------------------------------------------------------------------

_MESH_COLS, _MESH_ROWS = 4, 3
_MESH_JITTER = (
    ((0.0, 0.0), (0.0, 0.05), (0.0, -0.03), (0.0, 0.0), (0.0, 0.0)),
    ((0.0, 0.04), (0.06, -0.08), (-0.05, 0.1), (0.07, 0.04), (0.0, -0.05)),
    ((0.0, -0.05), (-0.07, 0.06), (0.08, -0.06), (-0.06, -0.1), (0.0, 0.04)),
    ((0.0, 0.0), (0.0, -0.04), (0.0, 0.05), (0.0, 0.0), (0.0, 0.0)),
)


def _mesh(w: float, h: float) -> list[Points]:
    x0, y0, x1, y1 = _PAD, _PAD, w - _PAD, h - _PAD
    cw, ch = (x1 - x0) / _MESH_COLS, (y1 - y0) / _MESH_ROWS
    rows = []
    for r in range(_MESH_ROWS + 1):
        row = []
        for k in range(_MESH_COLS + 1):
            jx, jy = _MESH_JITTER[r][k]
            row.append((x0 + (k + jx) * cw, y0 + (r + jy) * ch))
        rows.append(row)
    return rows


@register_glyph("map")
def map_glyph(g: Group, w: float, h: float, ctx: GlyphContext) -> None:
    """Adjacent regions with one highlighted. Optional second geography."""
    c = ctx.theme.colors
    mesh = _mesh(w, h)
    color = _role(ctx, 0, "spatial")
    for r in range(_MESH_ROWS):
        for k in range(_MESH_COLS):
            quad = [mesh[r][k], mesh[r][k + 1], mesh[r + 1][k + 1], mesh[r + 1][k]]
            chosen = (r, k) == (1, 1)
            g.polygon(
                quad,
                fill=color if chosen else c.faint,
                fill_opacity=0.75 if chosen else None,
                stroke=c.edge,
                sw=1,
                dash=_dash(ctx),
            )
    if ctx.params.get("overlay"):
        other = _role(ctx, 1, "target")
        x0, y0, x1, y1 = _PAD, _PAD, w - _PAD, h - _PAD
        xm, ym = x0 + (x1 - x0) * 0.46, y0 + (y1 - y0) * 0.55
        parts = (
            [(x0, y0), (xm, y0 + 1), (xm + 2, ym), (x0, ym + 3)],
            [(xm, y0 + 1), (x1, y0), (x1, ym - 2), (xm + 2, ym)],
            [(x0, ym + 3), (xm + 2, ym), (x1, ym - 2), (x1, y1), (x0, y1)],
        )
        for part in parts:
            g.polygon(part, stroke=other, sw=1.25)


# raster -------------------------------------------------------------------------------------


@register_glyph("raster")
def raster(g: Group, w: float, h: float, ctx: GlyphContext) -> None:
    """Grid of cells with a quiet value pattern, for a gridded field."""
    c = ctx.theme.colors
    cols, rows = 8, 6
    x0, y0 = _PAD, _PAD
    cw, ch = (w - 2 * _PAD) / cols, (h - 2 * _PAD) / rows
    color = _role(ctx, 0, "physical")
    for r in range(rows):
        for k in range(cols):
            v = 0.5 + 0.28 * math.sin(k * 0.8 + 0.6) + 0.22 * math.cos(r * 1.1 - k * 0.3)
            v = min(1.0, max(0.0, v))
            g.rect(
                x0 + k * cw + 0.4,
                y0 + r * ch + 0.4,
                cw - 0.8,
                ch - 0.8,
                fill=color,
                fill_opacity=0.12 + 0.7 * v,
            )
    g.rect(x0, y0, w - 2 * _PAD, h - 2 * _PAD, stroke=c.edge, sw=1, dash=_dash(ctx))


# curves -------------------------------------------------------------------------------------


def _shape(name: str) -> Callable[[float], float]:
    if name == "rising":
        return lambda t: 0.08 + 0.84 / (1 + math.exp(-9 * (t - 0.5)))
    if name == "poly":
        return lambda t: 0.5 + 1.26 * (t - 0.5) * (1 - 2.2 * (t - 0.5) ** 2)
    return lambda t: 0.1 + 0.85 * (2 * t - 1) ** 2  # u shape


@register_glyph("curve")
def curve(g: Group, w: float, h: float, ctx: GlyphContext) -> None:
    """Response function: axes, a smooth curve and a light uncertainty band."""
    c = ctx.theme.colors
    box = _axes(g, w, h, ctx)
    fn = _shape(str(ctx.params.get("shape") or "u"))
    spread = 0.1
    up = _sample(lambda t: fn(t) + spread * (0.5 + t), box)
    low = _sample(lambda t: fn(t) - spread * (0.5 + t), box)
    g.polygon(up + low[::-1], fill=ctx.theme.role("statistic").color, fill_opacity=0.22)
    g.path(_d(_sample(fn, box)), stroke=c.ink, sw=1.5)


_SCATTER = (
    (0.1, 0.05),
    (0.25, -0.04),
    (0.4, 0.07),
    (0.55, -0.06),
    (0.7, 0.09),
    (0.85, -0.08),
    (0.95, 0.05),
)


@register_glyph("damage")
def damage(g: Group, w: float, h: float, ctx: GlyphContext) -> None:
    """Quadratic damage function with a few scatter points around it."""
    c = ctx.theme.colors
    box = _axes(g, w, h, ctx)

    def fn(t: float) -> float:
        return 0.05 + 0.9 * t * t

    g.path(_d(_sample(fn, box)), stroke=c.ink, sw=1.5)
    x0, y0, x1, y1 = box
    color = ctx.theme.role("physical").color
    for t, off in _SCATTER:
        v = min(1.0, max(0.0, fn(t) + off))
        g.circle(x0 + (x1 - x0) * t, y1 - (y1 - y0) * v, 1.4, fill=color)


# series -------------------------------------------------------------------------------------

_LINES = (("ensemble", 0.62, 0.12, 5.0), ("scenario", 0.45, 0.2, 7.0), ("statistic", 0.3, 0.3, 6.0))


def _line(base: float, slope: float, freq: float, wave: float) -> Callable[[float], float]:
    return lambda t: base + slope * t + wave * math.sin(t * freq)


@register_glyph("series")
def series(g: Group, w: float, h: float, ctx: GlyphContext) -> None:
    """Time series. One line, or several when the data has ensemble or scenario dimensions."""
    c = ctx.theme.colors
    box = _axes(g, w, h, ctx)
    wave = 0.04
    if ctx.params.get("pulse"):
        split = 0.45

        def control(t: float) -> float:
            return 0.3 + 0.18 * t + wave * math.sin(t * 9)

        def pulse(t: float) -> float:
            return control(t) + (0.5 * (t - split) ** 0.7 if t > split else 0.0)

        x0, y0, x1, y1 = box
        xs = x0 + (x1 - x0) * split
        g.line(xs, y0, xs, y1, stroke=c.grid, sw=1, dash="2 2")
        pulse_color = ctx.theme.role("scenario").color
        g.path(_d(_sample(pulse, box)), stroke=pulse_color, sw=1.5)
        g.path(_d(_sample(control, box)), stroke=c.muted, sw=1.25)
        return
    many = not ctx.dims or any(d.role in ("ensemble", "scenario") for d in ctx.dims)
    for role, base, slope, freq in _LINES if many else _LINES[:1]:
        pts = _sample(_line(base, slope, freq, wave), box)
        g.path(_d(pts), stroke=ctx.theme.role(role).color, sw=1.25)


# distribution -------------------------------------------------------------------------------


def _density(t: float) -> float:
    x = 0.04 + t * 0.96
    return x * x * math.exp(-7.5 * x)


@register_glyph("dist")
def dist(g: Group, w: float, h: float, ctx: GlyphContext) -> None:
    """Density curve with quantile markers."""
    c = ctx.theme.colors
    x0, y0, x1, y1 = _axes(g, w, h, ctx)
    n = 60
    ys = [_density(i / n) for i in range(n + 1)]
    top = max(ys)
    pts = [(x0 + (x1 - x0) * i / n, y1 - (y1 - y0) * 0.95 * ys[i] / top) for i in range(n + 1)]
    g.polygon([(x0, y1), *pts, (x1, y1)], fill=c.faint, stroke=c.edge, sw=1)
    total = sum(ys)
    count = max(0, min(int(ctx.params.get("quantiles", 3)), 7))
    color = ctx.theme.role("statistic").color
    acc = 0.0
    marks: list[int] = []
    for i, v in enumerate(ys):
        acc += v
        while len(marks) < count and acc / total >= (len(marks) + 1) / (count + 1):
            marks.append(i)
    for i in marks:
        g.line(pts[i][0], y1, pts[i][0], pts[i][1], stroke=color, sw=1.5)


# file and code ------------------------------------------------------------------------------


@register_glyph("file")
def file_icon(g: Group, w: float, h: float, ctx: GlyphContext) -> None:
    """Document icon with a folded corner and a short format label."""
    c = ctx.theme.colors
    ih = h - 2
    iw = min(w - 2, ih * 0.78)
    x0, y0 = (w - iw) / 2, 1.0
    fold = max(6.0, iw * 0.26)
    right, bottom = x0 + iw, y0 + ih
    g.polygon(
        [(x0, y0), (right - fold, y0), (right, y0 + fold), (right, bottom), (x0, bottom)],
        fill=c.card,
        stroke=c.edge,
        sw=1,
        dash=_dash(ctx),
    )
    g.polygon(
        [(right - fold, y0), (right - fold, y0 + fold), (right, y0 + fold)],
        fill=c.faint,
        stroke=c.edge,
        sw=1,
    )
    label = str(ctx.params.get("label") or "")
    fits = bool(label) and text_width(label, _MIN_TEXT, "mono") <= iw - 6 and ih >= 34
    if fits:
        baseline = y0 + ih * 0.76
        g.text(
            (x0 + right) / 2, baseline, label, size=_MIN_TEXT, fill=c.ink, family="mono",
            anchor="middle",
        )  # fmt: skip
        limit = baseline - 12
    else:
        limit = bottom - 4
    for i in range(4):
        y = y0 + fold + 5 + i * 5
        if y < limit:
            g.line(x0 + 4, y, right - 4 - (6 if i % 2 else 0), y, stroke=c.grid, sw=1.5)


@register_glyph("code")
def code(g: Group, w: float, h: float, ctx: GlyphContext) -> None:
    """Script icon: lines of code in a box, for scripts and notebooks."""
    c = ctx.theme.colors
    g.rect(0.5, 0.5, w - 1, h - 1, fill=c.card, stroke=c.muted, sw=1, rx=2, dash=_dash(ctx))
    head = min(8.0, h * 0.18)
    g.rect(1, 1, w - 2, head, fill=c.faint)
    left, right = 6.0, w - 6
    rows = max(3, min(6, int((h - head - 6) // 7)))
    lens = (0.55, 0.8, 0.65, 0.4, 0.7, 0.5)
    indent = (0, 0, 1, 1, 0, 0)
    for i in range(rows):
        y = head + 6 + i * (h - head - 10) / max(1, rows - 1)
        x = left + indent[i] * 6 + (6 if i == 0 else 0)
        end = min(right, x + (right - left) * lens[i])
        if i == 0:
            g.polygon(
                [(left, y - 2.5), (left + 3.5, y), (left, y + 2.5)],
                closed=False,
                stroke=ctx.theme.role("statistic").color,
                sw=1.25,
            )
        g.line(x, y, end, y, stroke=c.muted, sw=1.5)


@register_glyph("scalar")
def scalar(g: Group, w: float, h: float, ctx: GlyphContext) -> None:
    """Single value mark on a short scale, for a result without dimensions."""
    c = ctx.theme.colors
    y = h / 2
    x0, x1 = _PAD + 2, w - _PAD - 2
    g.line(x0, y, x1, y, stroke=c.edge, sw=1, dash=_dash(ctx))
    for x in (x0, x1):
        g.line(x, y - 4, x, y + 4, stroke=c.edge, sw=1)
    r = max(3.0, min(w, h) * 0.13)
    g.circle(x0 + (x1 - x0) * 0.62, y, r, fill=_role(ctx, 0, "statistic"), stroke=c.ink, sw=1)
