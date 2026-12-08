"""Plates with dimension lines: the marks of ``blocks`` with ``sides: log10``.

An array is a front plate. Each side is ``decade`` px per factor of 10 of the size
of one dimension, so a length is an order of magnitude, read against a log grid. The blueprint theme
is the native look.
The marks also draw in any other theme.

Nothing here estimates a size. A size the plan does not hold prints ``?`` and gives
the dimension no length. The module reads tokens from a theme and facts from the
plan. It imports no layout.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from math import log10

from okasa.provenance.text import human_bytes
from okasa.scene.dimflow import format_count
from okasa.scene.notation import FORMULA, Line, Piece, math_piece
from okasa.scene.parts import SIZE
from okasa.scene.primitives import Canvas, Span, Text
from okasa.scene.text import text_width
from okasa.themes import Theme

__all__ = [
    "CONCEPT_SIDE",
    "Array",
    "Axis",
    "Plate",
    "choose_sides",
    "draw_callout",
    "draw_plate",
    "side_length",
]

#: Side of a plate in concept mode, where no size is known.
CONCEPT_SIDE = 80.0
#: Most depth lines on a plate. The label lists every dimension.
MAX_DEPTH = 6
#: Offset of one depth line, right and up.
DEPTH_STEP = 5.0
DIM_OFFSET = 14.0
EXT_PAST = 4.0
EXT_GAP = 2.0
HEAD_LEN = 7.0
HEAD_WIDTH = 3.0
POINT = 6.0
DASH = "2 2"
GRID_PAD = 24.0
DEPTH_WRAP = 150.0
LABEL = 12.0
CAPTION = 11.0


@dataclass(frozen=True)
class Axis:
    """One dimension of an array: its name, symbol, size (``None`` when unknown) and role."""

    name: str
    symbol: str
    size: int | None
    role: str = "other"


@dataclass(frozen=True)
class Array:
    """What a plate draws, from one output of the plan.

    ``rows`` is not ``None`` for a table. ``nbytes`` is the size in memory that the plan
    states. ``cells`` is ``okasa.scene.dimflow.cells`` of the output, ``None`` when unknown.
    """

    name: str
    symbol: str | None
    axes: tuple[Axis, ...]
    rows: int | None = None
    nbytes: int | None = None
    cells: int | None = None


@dataclass(frozen=True)
class Plate:
    """Where a drawn plate sits, in the local coordinates of the group it was drawn in."""

    x: float
    y: float
    w: float
    h: float

    @property
    def x2(self) -> float:
        return self.x + self.w

    @property
    def y2(self) -> float:
        return self.y + self.h

    @property
    def cy(self) -> float:
        return self.y + self.h / 2


def _symbol_piece(symbol: str) -> Piece:
    """The symbol in notation. ``V^hist`` is tried as ``V^{hist}`` when it does not set."""
    first = math_piece(symbol, FORMULA)
    if first.is_math:
        return first
    braced = math_piece(re.sub(r"([\^_])([A-Za-z]{2,})", r"\1{\2}", symbol), FORMULA)
    return braced if braced.is_math else first


def side_length(size: int, decade: float) -> float:
    """Length of a side: ``decade`` px per factor of 10. The size is 2 or more."""
    return decade * log10(size)


def choose_sides(
    axes: Sequence[Axis], inspect: bool
) -> tuple[Axis | None, Axis | None, list[Axis]]:
    """The horizontal side, the vertical side and the other dimensions.

    In inspect mode only a dimension of size 2 or more can be a side. In concept mode
    every dimension can. Horizontal: the first spatial, else the first target, else the
    first that is not time, else the first. Vertical: the first time dimension, else
    the next one. The others keep array order.
    """
    eligible = [a for a in axes if not inspect or (a.size is not None and a.size >= 2)]
    horizontal: Axis | None = None
    for role in ("spatial", "target"):
        horizontal = next((a for a in eligible if a.role == role), None)
        if horizontal:
            break
    if horizontal is None:
        horizontal = next((a for a in eligible if a.role != "time"), None)
    if horizontal is None and eligible:
        horizontal = eligible[0]
    rest = [a for a in eligible if a is not horizontal]
    vertical = next((a for a in rest if a.role == "time"), None) or (rest[0] if rest else None)
    sides = {id(horizontal), id(vertical)}
    return horizontal, vertical, [a for a in axes if id(a) not in sides]


def _label_spans(axis: Axis, inspect: bool) -> tuple[Span, ...]:
    """``r = 24,378``: the symbol in the math face, then the size in mono."""
    shown = format_count(axis.size if inspect else None)
    return (
        Span(axis.symbol, italic=True, family="math"),
        Span(f" = {shown}", family="mono"),
    )


def _depth_text(others: Sequence[Axis], inspect: bool) -> list[str]:
    """``× b 2 × g 2``, wrapped at whole entries."""
    parts = [f"× {a.symbol} {format_count(a.size if inspect else None)}" for a in others]
    lines: list[str] = []
    current = ""
    for part in parts:
        trial = f"{current} {part}".strip()
        if current and text_width(trial, CAPTION, "mono") > DEPTH_WRAP:
            lines.append(current)
            current = part
        else:
            current = trial
    if current:
        lines.append(current)
    return lines


def _head(g: Canvas, theme: Theme, x: float, y: float, ux: float, uy: float) -> None:
    """A filled head 7 × 3 px with its tip at (x, y). (ux, uy) points from the body to the tip."""
    bx, by = x - ux * HEAD_LEN, y - uy * HEAD_LEN
    px, py = -uy * HEAD_WIDTH, ux * HEAD_WIDTH
    g.polygon([(x, y), (bx + px, by + py), (bx - px, by - py)], fill=theme.colors.ink)


def _dimension(
    g: Canvas,
    theme: Theme,
    *,
    vertical: bool,
    a: float,
    b: float,
    at: float,
    near: float,
    label: tuple[Span, ...],
) -> None:
    """A dimension line between the extension lines at ``a`` and ``b``, at ``at``.

    ``near`` is the coordinate of the plate edge the extension lines start from. The
    label has a knock-out and sits on the line. A vertical one reads bottom to top.
    A line too short for its heads draws them outside, pointing in.
    """
    c = theme.colors
    lo, hi = min(a, b), max(a, b)
    sign = 1.0 if at > near else -1.0
    tip, start = at + sign * EXT_PAST, near + sign * EXT_GAP
    for pos in (lo, hi):
        if vertical:
            g.line(start, pos, tip, pos, stroke=c.ink, sw=0.75)
        else:
            g.line(pos, start, pos, tip, stroke=c.ink, sw=0.75)
    short = hi - lo < 2 * HEAD_LEN + 4
    reach = HEAD_LEN + 3 if short else 0.0
    inward = 1.0 if short else -1.0
    if vertical:
        g.line(at, lo - reach, at, hi + reach, stroke=c.ink, sw=0.75)
        _head(g, theme, at, lo, 0.0, -inward)
        _head(g, theme, at, hi, 0.0, inward)
    else:
        g.line(lo - reach, at, hi + reach, at, stroke=c.ink, sw=0.75)
        _head(g, theme, lo, at, -inward, 0.0)
        _head(g, theme, hi, at, inward, 0.0)
    mid = (lo + hi) / 2
    width = Text(0, 0, label, LABEL + 1).width
    if vertical:
        g.rect(at - 9, mid - width / 2 - 2, 18, width + 4, fill=c.canvas)
        g.text(at + 4.5, mid, label, size=LABEL + 1, fill=c.ink, anchor="middle", rotate=-90)
    else:
        g.rect(mid - width / 2 - 2, at - 9, width + 4, 18, fill=c.canvas)
        g.text(mid, at + 4.5, label, size=LABEL + 1, fill=c.ink, anchor="middle")


def draw_plate(
    g: Canvas,
    theme: Theme,
    array: Array,
    *,
    number: int,
    inspect: bool,
    decade: float,
    full: bool,
    caps: bool = True,
) -> Plate:
    """Draw one array with its plate at the origin of ``g``. Return where the plate is.

    Inspect mode: sides of ``decade`` × log10(size), the decade grid, the cells and
    bytes. Concept mode: 80 × 80 px, ``?`` for every size and no grid. A table, an
    output with ``rows``, is a rod of the length of its row count.
    """
    c = theme.colors
    axes = array.axes
    table = inspect and array.rows is not None
    others: list[Axis]
    horizontal: Axis | None
    vertical: Axis | None
    if table:
        horizontal = vertical = None
        others = list(axes)
        rows = array.rows or 0
        w = side_length(rows, decade) if rows >= 2 else 0.0
        h = 0.0
        shape = "rod" if rows >= 2 else "point"
    else:
        horizontal, vertical, others = choose_sides(axes, inspect)
        sides = [s for s in (horizontal, vertical) if s is not None]
        if len(sides) == 2:
            shape = "plate"
        elif len(sides) == 1:
            shape = "rod"
        else:
            shape = "point"
        if not inspect:
            w = CONCEPT_SIDE if horizontal else 0.0
            h = CONCEPT_SIDE if vertical else 0.0
        else:
            w = side_length(horizontal.size, decade) if horizontal and horizontal.size else 0.0
            h = side_length(vertical.size, decade) if vertical and vertical.size else 0.0
    depth = others if shape == "plate" else []
    n = min(len(depth), MAX_DEPTH)
    if shape == "point":
        w = h = POINT
    elif shape == "rod":
        h = 0.0
    plate = Plate(0.0, 0.0, w, h)

    # -- the grid: a scale, so inspect only
    deco = g.group(role="plate", data={"array": array.name})
    if inspect and shape != "point":
        _grid(deco, theme, plate, decade, n, depth_label_w=0.0)

    # -- plate, depth lines
    if shape == "plate":
        deco.rect(0, 0, w, h, stroke=c.ink, sw=1.5)
    elif shape == "rod":
        deco.line(0, 0, w, 0, stroke=c.ink, sw=1.5)
    else:
        deco.rect(0, 0, POINT, POINT, fill=c.ink)
    for k, axis in enumerate(depth[:n], start=1):
        d = DEPTH_STEP * k
        unknown = inspect and axis.size is None
        deco.path(
            f"M{d:.2f},{-d:.2f} L{w + d:.2f},{-d:.2f} L{w + d:.2f},{h - d:.2f}",
            stroke=c.ink,
            sw=0.75,
            dash=DASH if unknown else None,
            cap="butt",
        )

    # -- dimension lines
    if table:
        _dimension(
            deco, theme, vertical=False, a=0.0, b=w, at=DIM_OFFSET, near=0.0,
            label=(Span(f"rows = {format_count(array.rows)}", family="mono"),),
        )  # fmt: skip
    else:
        if horizontal is not None:
            _dimension(
                deco, theme, vertical=False, a=0.0, b=w, at=h + DIM_OFFSET, near=h,
                label=_label_spans(horizontal, inspect),
            )  # fmt: skip
        if vertical is not None and shape == "plate":
            _dimension(
                deco, theme, vertical=True, a=0.0, b=h, at=-DIM_OFFSET, near=0.0,
                label=_label_spans(vertical, inspect),
            )  # fmt: skip

    # -- depth label: the other dimensions, up to three lines, ending at the top depth line
    top = -DEPTH_STEP * n
    lines = _depth_text(others, inspect) if others and not table else []
    if table and others:
        names = ", ".join(a.symbol for a in others)
        lines = [f"columns {names}"]
    lx = w + DEPTH_STEP * n + 6
    low = top + 4 if shape == "plate" else top - 8  # a rod and a point have an edge at y = 0
    for k, text in enumerate(lines[:3]):
        back = len(lines[:3]) - 1 - k
        deco.text(lx, low - 13 * back, text, size=CAPTION, fill=c.muted, family="mono")
    label_top = low - 13 * max(len(lines[:3]) - 1, 0) - 10 if lines else top

    # -- detail label
    base = min(top, label_top) - 8
    heading = f"DETAIL {number}" if caps else f"Detail {number}"
    spacing = 0.06
    first = base - (13 if full else 0)
    deco.text(
        0, first, heading + " ·", size=SIZE["heading"], fill=c.ink, weight=600,
        letter_spacing=spacing,
    )  # fmt: skip
    head_w = text_width(heading + " ·", SIZE["heading"], "sans", 600, spacing)
    name = array.symbol or array.name
    if array.symbol:
        Line((_symbol_piece(array.symbol),)).draw(deco, head_w + 6, first, fill=c.ink)
    else:
        deco.text(head_w + 6, first, name, size=SIZE["label"], fill=c.ink, family="mono")
    if full:
        count = array.rows if array.rows is not None else array.cells
        unit = "rows" if array.rows is not None else "cells"
        words = f"{format_count(count if inspect else None)} {unit} · "
        words += human_bytes(array.nbytes if inspect else None)
        deco.text(0, base, words, size=CAPTION, fill=c.muted, family="mono")
    return plate


def _grid(
    g: Canvas, theme: Theme, plate: Plate, decade: float, n: int, *, depth_label_w: float
) -> None:
    """The decade grid around a plate: lines at 1, 2 and 5 of each decade, both ways.

    The origin is the lower left corner of the plate, so a side reads against it.
    """
    c = theme.colors
    reach = DIM_OFFSET + EXT_PAST + 18
    x0 = -reach - GRID_PAD
    x1 = plate.x2 + DEPTH_STEP * n + GRID_PAD
    y0 = -DEPTH_STEP * n - GRID_PAD
    y1 = plate.y2 + reach + GRID_PAD
    offsets = (0.0, decade * log10(2), decade * log10(5))
    colors = (c.grid, c.hair, c.hair)
    lo_k = int(x0 // decade) - 1
    for k in range(lo_k, int(x1 // decade) + 2):
        for off, col in zip(offsets, colors, strict=True):
            x = k * decade + off
            if x0 <= x <= x1:
                g.line(x, y0, x, y1, stroke=col, sw=0.5)
    # horizontal lines measured up from the lower left corner of the plate
    base = plate.y2
    lo_j = int((base - y1) // decade) - 1
    for j in range(lo_j, int((base - y0) // decade) + 2):
        for off, col in zip(offsets, colors, strict=True):
            y = base - (j * decade + off)
            if y0 <= y <= y1:
                g.line(x0, y, x1, y, stroke=col, sw=0.5)


def draw_callout(
    g: Canvas, theme: Theme, lines: Sequence[str], *, width: float, muted: bool = False
) -> float:
    """An operation callout: its lines over an arrow of 1.25 px. Return the height of the arrow.

    The head is drawn by the edge that leaves the callout. With ``muted`` the words are muted
    and the arrow is a 0.5 px line: an alternative the config did not choose. It is never
    dashed, since a dash means an unknown size in this family.
    """
    c = theme.colors
    step = 14.0
    y = step * len(lines) + 4.0
    for k, line in enumerate(lines):
        g.text(
            width / 2,
            step * (k + 1) - 3.0,
            line,
            size=SIZE["label"],
            fill=c.muted if muted else c.ink,
            anchor="middle",
        )
    g.line(
        0, y, width, y, stroke=c.muted if muted else c.ink, sw=0.5 if muted else 1.25, cap="butt"
    )  # fmt: skip
    return y
