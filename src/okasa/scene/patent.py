"""The marks of the patent family: numerals with leaders, cylinders, gates and the list.

A patent drawing is black line on white. Boxes hold words in capitals, reference numerals
lead to the parts with curved lines, and a numbered list explains every numeral. The numbering, the
leader geometry, the
cylinder, the gate and the description list live here, so a layout that declares
``families = {"patent"}`` can draw them (2.3). The module reads tokens from a theme. It
imports no layout and reads no plan.
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

from okasa.scene.notation import Line, Piece, flow
from okasa.scene.primitives import Box, Canvas
from okasa.scene.sheet import capitalise
from okasa.scene.text import text_width
from okasa.themes import Theme

__all__ = [
    "BODY",
    "CAPTION",
    "Entry",
    "Leader",
    "ListGroup",
    "capitalise",
    "caption",
    "cylinder_height",
    "draw_arrow",
    "draw_box",
    "draw_cylinder",
    "draw_leader",
    "draw_list",
    "draw_or_gate",
    "list_columns",
    "list_height",
    "numeral_for",
    "place_leader",
    "touches",
    "uses_hundreds",
]

#: Reference numeral size, and the text sizes of the list.
NUMERAL = 16.0
BODY = 12.0
HEADING = 13.0
CAPTION = 11.0
LINE = 16.0
ENTRY_GAP = 4.0
NUM_COL = 32.0
TEXT_X = 40.0
COLUMN_GAP = 48.0
#: Spacing of capitals in a box label, in em.
CAPS_SPACING = 0.06
ARROW_HEAD = 8.0
GATE_R = 14.0
LIP = 8.0
LEADER_DX = 24.0
LEADER_DY = -28.0
LEADER_C1 = (4.0, -16.0)
LEADER_C2 = (14.0, -26.0)
FRACTIONS = (0.75, 0.25)


# ------------------------------------------------------------------ numbering


def uses_hundreds(counts: Iterable[int]) -> bool:
    """True when any group has more than five items. Then every numeral steps in hundreds."""
    return any(n > 5 for n in counts)


def numeral_for(group: int, position: int, *, hundreds: bool = False) -> int:
    """The numeral of the item at ``position`` (1 is first) of a group.

    ``10 × group + 2 × (position − 1)``, or ``100 × group + …`` with ``hundreds``.
    """
    return (100 if hundreds else 10) * group + 2 * (position - 1)


# ------------------------------------------------------------------ leaders


@dataclass(frozen=True)
class Leader:
    """A numeral and its curved leader line.

    ``anchor`` is where the leader meets the part. ``mirrored`` sets the numeral to the
    left of the line end. ``d`` is the path. ``box`` holds the numeral and the curve.
    """

    numeral: str
    anchor: tuple[float, float]
    mirrored: bool
    d: str
    text_x: float
    text_y: float
    box: Box
    points: tuple[tuple[float, float], ...] = field(default=())

    @property
    def end(self) -> tuple[float, float]:
        return self.anchor[0] + (-1 if self.mirrored else 1) * LEADER_DX, (
            self.anchor[1] + LEADER_DY
        )


def _bezier(
    p0: tuple[float, float],
    p1: tuple[float, float],
    p2: tuple[float, float],
    p3: tuple[float, float],
    t: float,
) -> tuple[float, float]:
    u = 1 - t
    return (
        u**3 * p0[0] + 3 * u * u * t * p1[0] + 3 * u * t * t * p2[0] + t**3 * p3[0],
        u**3 * p0[1] + 3 * u * u * t * p1[1] + 3 * u * t * t * p2[1] + t**3 * p3[1],
    )


def _leader(numeral: str, anchor: tuple[float, float], mirrored: bool) -> Leader:
    sign = -1.0 if mirrored else 1.0
    ax, ay = anchor
    c1 = (ax + sign * LEADER_C1[0], ay + LEADER_C1[1])
    c2 = (ax + sign * LEADER_C2[0], ay + LEADER_C2[1])
    end = (ax + sign * LEADER_DX, ay + LEADER_DY)
    d = (
        f"M{ax:.2f} {ay:.2f}C{c1[0]:.2f} {c1[1]:.2f} {c2[0]:.2f} {c2[1]:.2f}"
        f" {end[0]:.2f} {end[1]:.2f}"
    )
    width = text_width(numeral, NUMERAL, "math")
    tx = end[0] - 4.0 if mirrored else end[0] + 4.0
    ty = end[1] + 2.0
    left = tx - width if mirrored else tx
    text_box = Box(left, ty - NUMERAL * 0.8, width, NUMERAL * 0.95)
    points = tuple(_bezier(anchor, c1, c2, end, k / 8) for k in range(1, 9))
    xs = [ax, end[0], text_box.x, text_box.x2]
    ys = [ay, end[1], text_box.y, text_box.y2]
    box = Box(min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys))
    return Leader(numeral, anchor, mirrored, d, tx, ty, box, points)


def _segment_hits(a: tuple[float, float], b: tuple[float, float], box: Box) -> bool:
    """Whether the segment ``ab`` enters ``box``. Sampled every 2 px."""
    steps = max(int(math.hypot(b[0] - a[0], b[1] - a[1]) / 2), 1)
    for k in range(steps + 1):
        x = a[0] + (b[0] - a[0]) * k / steps
        y = a[1] + (b[1] - a[1]) * k / steps
        if box.x < x < box.x2 and box.y < y < box.y2:
            return True
    return False


def _touches(
    lead: Leader, boxes: Sequence[Box], segments: Sequence[tuple[tuple[float, float], ...]]
) -> int:
    """Number of marks the leader or its numeral touches."""
    hits = 0
    text = Box(
        lead.text_x - (text_width(lead.numeral, NUMERAL, "math") if lead.mirrored else 0.0),
        lead.text_y - NUMERAL * 0.8,
        text_width(lead.numeral, NUMERAL, "math"),
        NUMERAL * 0.95,
    )
    for box in boxes:
        grown = box.grown(1.5)
        if text.overlaps(grown) or any(
            grown.x < x < grown.x2 and grown.y < y < grown.y2 for x, y in lead.points
        ):
            hits += 1
    curve = (lead.anchor, *lead.points)
    for path in segments:
        crossed = False
        for a, b in itertools.pairwise(path):
            lo = Box(
                min(a[0], b[0]) - 1, min(a[1], b[1]) - 1, abs(a[0] - b[0]) + 2, abs(a[1] - b[1]) + 2
            )
            if lo.overlaps(text) or any(
                _segment_hits(c, d, lo) for c, d in itertools.pairwise(curve)
            ):
                crossed = True
                break
        hits += int(crossed)
    return hits


#: Anchors tried along the top edge, as fractions of its length. Even places go right, odd left.
ANCHOR_FRACTIONS = (0.75, 0.25, 0.9, 0.1, 0.6, 0.4, 0.97, 0.03)


def place_leader(
    numeral: str,
    anchor_at: Sequence[tuple[float, float]],
    obstacles: Sequence[Box] = (),
    segments: Sequence[tuple[tuple[float, float], ...]] = (),
) -> Leader:
    """Place a numeral and its leader on the top edge of a part.

    ``anchor_at`` lists anchors along the edge, at 0.75, 0.25, 0.9, 0.1 and so on
    (``ANCHOR_FRACTIONS``). The leader goes up and right from an even place and up and
    left from an odd one. The first place where nothing is touched wins, else the one
    that touches least. ``obstacles`` are the boxes of the other marks and ``segments``
    the polylines of the arrows.
    """
    best: Leader | None = None
    best_hits = 0
    for k, anchor in enumerate(anchor_at):
        lead = _leader(numeral, anchor, k % 2 == 1)
        hits = _touches(lead, obstacles, segments)
        if hits == 0:
            return lead
        if best is None or hits < best_hits:
            best, best_hits = lead, hits
    assert best is not None
    return best


def touches(
    lead: Leader, boxes: Sequence[Box], segments: Sequence[tuple[tuple[float, float], ...]]
) -> int:
    """How many marks a placed leader or its numeral touches."""
    return _touches(lead, boxes, segments)


def draw_leader(canvas: Canvas, theme: Theme, lead: Leader) -> None:
    """The curve, 0.75 px ink, and the numeral, 16 px at weight 400."""
    c = theme.colors
    g = canvas.group(role="numeral", title=lead.numeral)
    g.path(lead.d, stroke=c.ink, sw=theme.strokes.hair, cap="butt")
    g.text(
        lead.text_x,
        lead.text_y,
        lead.numeral,
        size=NUMERAL,
        family="math",
        fill=c.ink,
        anchor="end" if lead.mirrored else "start",
    )


# ------------------------------------------------------------------ marks


def _caps_lines(
    canvas: Canvas,
    theme: Theme,
    lines: Sequence[str | Line],
    cx: float,
    top: float,
    h: float,
    *,
    first_caps: int | None = None,
) -> None:
    """Centre label lines in a band. Strings are capitals in 12 px, spaced 0.06 em."""
    c = theme.colors
    n = len(lines)
    base = top + (h - LINE * n) / 2 + 12.0
    for k, line in enumerate(lines):
        y = base + LINE * k
        if isinstance(line, str):
            canvas.text(
                cx,
                y,
                line,
                size=BODY,
                family="math",
                fill=c.ink,
                anchor="middle",
                letter_spacing=CAPS_SPACING,
            )
        else:
            line.draw(canvas, cx, y, fill=c.ink, anchor="middle")


def draw_box(canvas: Canvas, theme: Theme, box: Box, lines: Sequence[str | Line]) -> None:
    """A step box: card fill, 1.25 px ink outline, radius 0, the label centred."""
    c = theme.colors
    canvas.rect(box.x, box.y, box.w, box.h, fill=c.card, stroke=c.ink, sw=theme.strokes.outline)
    _caps_lines(canvas, theme, lines, box.cx, box.y, box.h)


def cylinder_height(lines: int) -> float:
    """Height of a storage cylinder with ``lines`` label lines: body 52 px or more, and two lips."""
    return max(52.0, LINE * lines + 16.0) + 2 * LIP


def draw_cylinder(canvas: Canvas, theme: Theme, box: Box, lines: Sequence[str | Line]) -> None:
    """A storage cylinder: a top ellipse, two sides and a bottom arc, 1.25 px ink.

    ``box`` holds the whole mark. The label sits in the body, under the front of the lip.
    """
    c = theme.colors
    sw = theme.strokes.outline
    x, x2 = box.x, box.x2
    top = box.y + LIP
    bottom = box.y2 - LIP
    k = 4.0 / 3.0 * LIP
    body = (
        f"M{x:.2f} {top:.2f}C{x:.2f} {top - k:.2f} {x2:.2f} {top - k:.2f} {x2:.2f} {top:.2f}"
        f"L{x2:.2f} {bottom:.2f}"
        f"C{x2:.2f} {bottom + k:.2f} {x:.2f} {bottom + k:.2f} {x:.2f} {bottom:.2f}Z"
    )
    lip = f"M{x2:.2f} {top:.2f}C{x2:.2f} {top + k:.2f} {x:.2f} {top + k:.2f} {x:.2f} {top:.2f}"
    canvas.path(body, fill=c.card, stroke=c.ink, sw=sw, cap="butt")
    canvas.path(lip, stroke=c.ink, sw=sw, cap="butt")
    _caps_lines(canvas, theme, lines, box.cx, top + LIP, bottom - top - LIP)


def cylinder_anchor(box: Box, fraction: float) -> tuple[float, float]:
    """The point of the top silhouette at ``fraction`` of the width."""
    u = (fraction - 0.5) * 2.0
    return box.x + fraction * box.w, box.y + LIP - LIP * math.sqrt(max(1 - u * u, 0.0)) * 0.75


def draw_or_gate(canvas: Canvas, theme: Theme, cx: float, cy: float) -> None:
    """A circle of 28 px with ``OR`` in 11 px capitals, 1 px ink."""
    c = theme.colors
    canvas.circle(cx, cy, GATE_R, fill=c.card, stroke=c.ink, sw=theme.strokes.edge)
    canvas.text(
        cx,
        cy + 4,
        "OR",
        size=CAPTION,
        family="math",
        fill=c.ink,
        anchor="middle",
        letter_spacing=CAPS_SPACING,
    )


def draw_arrow(
    canvas: Canvas, theme: Theme, points: Sequence[tuple[float, float]], *, head: float = ARROW_HEAD
) -> None:
    """An orthogonal arrow: 1 px ink line and a filled head of 8 × 6 px at the last point."""
    c = theme.colors
    pts = list(points)
    (ax, ay), (bx, by) = pts[-2], pts[-1]
    angle = math.atan2(by - ay, bx - ax)
    pts[-1] = (bx - 0.8 * head * math.cos(angle), by - 0.8 * head * math.sin(angle))
    canvas.polygon(pts, stroke=c.ink, sw=theme.strokes.edge, closed=False)
    canvas.arrow_head(bx, by, angle, fill=c.ink, size=head)


def caption(canvas: Canvas, theme: Theme, cx: float, y: float, number: int = 1) -> float:
    """``FIG. 1``: 18 px, weight 400, spaced 0.15 em, centred. ``y`` is the baseline."""
    canvas.text(
        cx,
        y,
        f"FIG. {number}",
        size=18.0,
        family="math",
        fill=theme.colors.ink,
        anchor="middle",
        letter_spacing=0.15,
    )
    return y + 18.0 * 0.3


# ------------------------------------------------------------------ the list


@dataclass
class Entry:
    """One numeral and what it names: the words of its description as pieces."""

    numeral: str
    pieces: list[Piece]


@dataclass
class ListGroup:
    """A heading ``1  INGEST`` and its entries."""

    number: int
    title: str
    entries: list[Entry] = field(default_factory=list)


def list_columns(entries: int, width: float) -> int:
    """Two columns for more than 8 entries on a figure 1,000 px wide or more, else one.

    ``width`` is the width of the whole figure.
    """
    return 2 if entries > 8 and width >= 1000.0 else 1


def _lines_of(entry: Entry, text_w: float) -> list[Line]:
    return flow(entry.pieces, text_w)


def _rows(
    groups: Sequence[ListGroup], text_w: float
) -> list[tuple[str, ListGroup, Entry | None, float]]:
    rows: list[tuple[str, ListGroup, Entry | None, float]] = []
    for group in groups:
        rows.append(("head", group, None, _HEAD_H))
        for entry in group.entries:
            n = max(len(_lines_of(entry, text_w)), 1)
            rows.append(("entry", group, entry, LINE * n + ENTRY_GAP))
    return rows


_HEAD_H = 22.0


def _split(
    rows: Sequence[tuple[str, ListGroup, Entry | None, float]], columns: int
) -> list[tuple[int, bool]]:
    """Row index where each column starts, and whether it starts inside a group.

    A column breaks between groups, at the boundary that gives the shortest tallest column.
    A group taller than half the list may break after an entry, and its heading then
    repeats. A tie goes to the group boundary.
    """
    if columns == 1:
        return [(0, False)]
    total = sum(r[3] for r in rows)
    best: tuple[int, bool] | None = None
    best_h = float("inf")
    run = 0.0
    heights: dict[int, float] = {}
    for i, row in enumerate(rows):
        if row[0] == "head":
            group_start = i
            heights[group_start] = 0.0
        heights[group_start] = heights.get(group_start, 0.0) + row[3]
    group_start = 0
    for i in range(1, len(rows)):
        run += rows[i - 1][3]
        if rows[i][0] == "head":
            group_start = i
            worst = max(run, total - run)
            if worst < best_h:
                best, best_h = (i, False), worst
            continue
        if rows[i - 1][0] == "head" or heights[group_start] * 2 <= total:
            continue
        worst = max(run, total - run + _HEAD_H)
        if worst < best_h:
            best, best_h = (i, True), worst
    return [(0, False), best] if best is not None else [(0, False)]


def _columns(
    rows: Sequence[tuple[str, ListGroup, Entry | None, float]], columns: int
) -> list[tuple[int, int, bool, float]]:
    """Each column as (first row, end row, repeats a heading, height)."""
    starts = [*_split(rows, columns), (len(rows), False)]
    out: list[tuple[int, int, bool, float]] = []
    for (a, cont), (b, _) in itertools.pairwise(starts):
        height = sum(r[3] for r in rows[a:b]) + (_HEAD_H if cont else 0.0)
        out.append((a, b, cont, height))
    return out


def list_height(groups: Sequence[ListGroup], width: float, columns: int | None = None) -> float:
    """Height of the description list at ``width``."""
    n = sum(len(g.entries) for g in groups)
    columns = columns or list_columns(n, width)
    col_w = (width - COLUMN_GAP * (columns - 1)) / columns
    rows = _rows(groups, col_w - TEXT_X)
    return max(h for _, _, _, h in _columns(rows, columns))


def draw_list(
    canvas: Canvas,
    theme: Theme,
    groups: Sequence[ListGroup],
    x: float,
    y: float,
    width: float,
    columns: int | None = None,
) -> float:
    """Draw the description list from ``y`` (the top). Return the y below it.

    One heading per group, ``1  INGEST`` at 13 px, weight 600. Each entry has its numeral
    right-aligned in a 32 px column and its text from 40 px, 12 px with a 16 px line.
    """
    c = theme.colors
    n = sum(len(g.entries) for g in groups)
    columns = columns or list_columns(n, width)
    col_w = (width - COLUMN_GAP * (columns - 1)) / columns
    text_w = col_w - TEXT_X
    rows = _rows(groups, text_w)
    bottom = y
    g = canvas.group(role="list", title="Description of the reference numerals")

    def heading(cx: float, cy: float, group: ListGroup, tail: str = "") -> None:
        g.text(
            cx,
            cy + 14,
            f"{group.number}  {group.title}{tail}",
            size=HEADING,
            family="math",
            fill=c.ink,
            weight=600,
        )

    for k, (a, b, cont, _) in enumerate(_columns(rows, columns)):
        cx = x + k * (col_w + COLUMN_GAP)
        cy = y
        if cont:
            heading(cx, cy, rows[a][1], ", continued")
            cy += _HEAD_H
        for kind, group, entry, h in rows[a:b]:
            if kind == "head":
                heading(cx, cy, group)
            elif entry is not None:
                base = cy + 12
                g.text(
                    cx + NUM_COL,
                    base,
                    entry.numeral,
                    size=BODY,
                    family="math",
                    fill=c.ink,
                    anchor="end",
                )
                for i, line in enumerate(_lines_of(entry, text_w)):
                    line.draw(g, cx + TEXT_X, base + LINE * i, fill=c.ink)
            cy += h
        bottom = max(bottom, cy)
    return bottom
