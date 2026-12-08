"""Basic glyphs: box, tensor, matrix and table.

Depth rule for the tensor glyph: an array with three or more dimensions is
drawn as exactly three offset slices. The number of slices is a symbol. It
never states a size. Dimensions beyond the third are named by a ``+n`` label.
"""

from __future__ import annotations

from okasa.glyphs import GlyphContext, dim_color, register_glyph
from okasa.scene.primitives import Group
from okasa.scene.text import text_width
from okasa.themes import default_role_map

_MIN_TEXT = 11.0
_STEP = 4.0


def _outline_dash(ctx: GlyphContext) -> str | None:
    return "4 3" if ctx.unknown else None


@register_glyph("box")
def box(g: Group, w: float, h: float, ctx: GlyphContext) -> None:
    """Plain rounded box for objects without a specific glyph."""
    c = ctx.theme.colors
    g.rect(0.5, 0.5, w - 1, h - 1, fill=c.card, stroke=c.ink, sw=1, rx=4, dash=_outline_dash(ctx))
    for i, dim in enumerate(ctx.dims[:4]):
        g.rect(6 + i * 10, h - 9, 7, 3, fill=dim_color(ctx.theme, dim))


def _names(value: object) -> list[str]:
    """Normalize a parameter that holds one name or several names."""
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    return [getattr(v, "name", str(v)) for v in value]  # type: ignore[attr-defined]


@register_glyph("tensor")
def tensor(g: Group, w: float, h: float, ctx: GlyphContext) -> None:
    """Stacked slices. The face shows two dimensions, three slices the rest."""
    c = ctx.theme.colors
    dims = ctx.dims
    n = len(dims)
    depth_dims = max(0, n - 2)
    slices = 3 if depth_dims else 0
    removed = _names(ctx.params.get("removed"))
    introduced = _names(ctx.params.get("introduced"))
    step = _STEP
    behind = slices + (1 if removed else 0)  # steps behind the face, including the ghost
    depth = step * behind
    bar = 3.0
    label = f"+{depth_dims}" if depth_dims else ""
    label_w = text_width(label, _MIN_TEXT, "mono") + 2 if label else 0.0
    x0 = (bar + 3) if n else 1.0
    y0 = depth + 1.0
    fw = max(8.0, w - x0 - depth - label_w - 1)
    fh = max(8.0, h - y0 - (bar + 3 if n else 0.0) - 1)
    if n == 0:  # a single cell
        side = min(fw, fh, 22.0)
        x0, y0 = (w - side) / 2, (h - side) / 2
        fw = fh = side
    elif n == 1:  # one row of cells
        fh = min(fh, 16.0)
        y0 += (h - y0 - bar - 4 - fh) / 2
    dash = _outline_dash(ctx)
    if removed:  # ghost slice, one step behind the back slice
        k = behind
        g.rect(
            x0 + k * step,
            y0 - k * step,
            fw,
            fh,
            stroke=c.edge,
            sw=1,
            rx=1.5,
            dash="1 3",
        )
    for k in range(slices, -1, -1):
        g.rect(
            x0 + k * step, y0 - k * step, fw, fh, fill=c.card, stroke=c.ink, sw=1, rx=1.5, dash=dash
        )
    if n >= 1:
        cols = 4
        rows = 1 if n == 1 else 4
        for i in range(1, cols):
            g.line(
                x0 + fw * i / cols, y0 + 1, x0 + fw * i / cols, y0 + fh - 1, stroke=c.grid, sw=0.75
            )
        for i in range(1, rows):
            g.line(
                x0 + 1, y0 + fh * i / rows, x0 + fw - 1, y0 + fh * i / rows, stroke=c.grid, sw=0.75
            )
    if n >= 2:  # rows
        g.rect(0, y0, bar, fh, fill=dim_color(ctx.theme, dims[0]))
    if n >= 1:  # columns, or the only dimension
        col_dim = dims[1] if n >= 2 else dims[0]
        g.rect(x0, y0 + fh + 3, fw, bar, fill=dim_color(ctx.theme, col_dim))
    if introduced:
        seg = fw / len(introduced)
        for i, name in enumerate(introduced):
            role = default_role_map().get(name.lower(), "other")
            g.rect(x0 + i * seg, y0 + fh - 4, seg, 4, fill=ctx.theme.role(role).color)
    if label:
        g.text(w - 0.5, 10.5, label, size=_MIN_TEXT, fill=c.muted, family="mono", anchor="end")


@register_glyph("matrix")
def matrix(g: Group, w: float, h: float, ctx: GlyphContext) -> None:
    """Sparse weight matrix. Ticks mark the axis that is normalized."""
    c = ctx.theme.colors
    dims = ctx.dims
    norm = str(ctx.params.get("normalization") or "")
    bar = 3.0
    x0, y0 = bar + 3, bar + 3
    mw, mh = w - x0 - 6, h - y0 - 6
    rows, cols = 7, 6
    cw, ch = mw / cols, mh / rows
    row_color = dim_color(ctx.theme, dims[0]) if dims else c.ink
    col_color = dim_color(ctx.theme, dims[1]) if len(dims) > 1 else c.ink
    g.rect(x0, y0, mw, mh, fill=c.card, stroke=c.ink, sw=1, dash=_outline_dash(ctx))
    for r in range(rows):  # a banded pattern: each source row touches one or two targets
        first = min(cols - 1, r * cols // rows)
        for k, opacity in ((first, 0.9), (first + 1, 0.45)):
            if k < cols and (k == first or r % 2 == 0):
                g.rect(
                    x0 + k * cw + 1,
                    y0 + r * ch + 1,
                    cw - 2,
                    ch - 2,
                    fill=col_color,
                    fill_opacity=opacity,
                )
    g.rect(0, y0, bar, mh, fill=row_color)
    g.rect(x0, 0, mw, bar, fill=col_color)
    if norm == "per_source":  # a sum bracket at the end of each row: ->|
        xe = x0 + mw
        for r in range(rows):
            yc = y0 + (r + 0.5) * ch
            g.line(xe + 1, yc, xe + 4, yc, stroke=c.muted, sw=1)
            g.line(xe + 4.5, yc - ch * 0.3, xe + 4.5, yc + ch * 0.3, stroke=c.muted, sw=1)
    elif norm == "per_destination":  # a sum bracket under each column
        ye = y0 + mh
        for k in range(cols):
            xc = x0 + (k + 0.5) * cw
            g.line(xc, ye + 1, xc, ye + 4, stroke=c.muted, sw=1)
            g.line(xc - cw * 0.3, ye + 4.5, xc + cw * 0.3, ye + 4.5, stroke=c.muted, sw=1)


@register_glyph("table")
def table(g: Group, w: float, h: float, ctx: GlyphContext) -> None:
    """Table with one header mark per dimension column."""
    c = ctx.theme.colors
    dims = ctx.dims
    g.rect(0.5, 0.5, w - 1, h - 1, fill=c.card, stroke=c.ink, sw=1, rx=2, dash=_outline_dash(ctx))
    head = min(12.0, h * 0.28)
    g.rect(1, 1, w - 2, head, fill=c.faint)
    n = max(1, min(len(dims), 5)) if dims else 3
    colw = (w - 8) / n
    for i in range(n):
        color = dim_color(ctx.theme, dims[i]) if i < len(dims) else c.muted
        g.rect(4 + i * colw + 1, head / 2 - 1, colw - 4, 3, fill=color)
    rows = max(2, int((h - head - 4) // 8))
    for r in range(1, rows + 1):
        y = head + (h - head - 2) * r / (rows + 1)
        g.line(4, y, w - 4, y, stroke=c.grid, sw=0.75)
    for i in range(1, n):
        x = 4 + i * colw
        g.line(x, head + 1, x, h - 3, stroke=c.grid, sw=0.75)
