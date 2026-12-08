"""The ``tables`` layout: stage bands of row faces, the schema style.

Stages are full-width bands in spec order, each with a rule and a heading. Inside
a band the flow runs left to right. Without ``width`` a figure takes its natural
width, up to 1,600 px. A band wider than that, or than ``width``, wraps into
exactly as many lines as it needs, at the cuts that the fewest edges cross. A
cut is crossed by two edges at most and no line holds a single node. When no cut
qualifies, the layout allows more crossings, then lines of one node. A band that
no cut wraps flows top to bottom, and a warning says so. The option ``direction``
is ``lr`` (the default) or ``tb``. With ``tb`` every band flows top to bottom.

One quiet edge joins each node pair, merged at the mark of a ``one_of`` or
``each_of`` group. A wire that leaves its band, or would run past a whole line
of its band, becomes a named out flag and in flag. The layout decides this, not
the theme: it is the same in every theme. A wire between two adjacent lines of
one band is always drawn. No two lines share an entry or exit point. No line
crosses a flag, a port name, a table, a pill or a step text. A tracked
dimension is drawn row to row and replaces the edges it rides on.

The fourth review (critic C5) added these. A brace spine or connector, and a
lane that a flag stub crosses, leave a 3 px gap on each side of the crossing
line. A flag ends 8 px from every foreign line and never sits on a drawn wire.
A main path lane keeps 14 px from the lanes beside it. A port name sits where
its line is the only one within 10 px. Four or more lines into one end join a
short bus with one arrowhead.

A plan (a spec with ``meta.plan``) shows only ``warn`` and ``fail`` checks on
its nodes, each with its sentence, and counts the checks in the footer. When the
caller or the theme names an icon pack, each table header holds the icon of its
node at full detail.

The layout places faces. It asks the face to measure and draw each node and
reads its ports. It never draws a row itself. The order inside a layer comes from
:mod:`okasa.scene.layered`. The group mark follows the family of the theme: a
brace in ``schema``, a frame in ``terminal``.

Options: ``face`` and ``track``, ``direction``, ``net_labels`` (named flags
replace every edge that changes band. On by default. Off, a wire to the next
band is drawn and a skip-band wire is a stub), ``ledger`` and ``grid``
(accepted with their defaults. They belong to the ``tui`` face and are not
built yet).
"""

from __future__ import annotations

import itertools
import math
import warnings
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field, replace
from typing import Any, ClassVar, Literal

from okasa.faces import FaceGeometry, available_faces, get_face
from okasa.faces.table import CAPTION_CAP, LINE_X, STEPS, ceil4
from okasa.layouts import Detail, Layout, register
from okasa.provenance.doctext import is_document
from okasa.roles import ROLES
from okasa.scene.labels import sample_path
from okasa.scene.layered import LayerNode, Point, layered_layout
from okasa.scene.parts import (
    call_sentence,
    gap_block_height,
    gaps_below,
    guard_lines,
    plan_sentence,
    role_inferred,
)
from okasa.scene.primitives import Box, Canvas, Group, Polygon, Rect, Scene, Text
from okasa.scene.primitives import Path as PathItem
from okasa.scene.rowfaces import (
    FROM_MARK,
    KEY_ORDER,
    KEY_WORDS,
    STAR,
    NodeFacts,
    RowFace,
    RowFaceContext,
    node_facts,
    size_sources,
)
from okasa.scene.text import text_width, wrap
from okasa.scene.wires import WIRE_LANE, WIRE_RADIUS
from okasa.semantics.model import GroupView, SemanticModel, Track
from okasa.semantics.stepwords import select_key_word
from okasa.themes import Theme

__all__ = ["NotBuiltWarning", "TablesLayout", "WrapWarning"]

MARGIN = 32.0
GUTTER = 36.0  # inside the margin: two lanes at 16 and 28 px from the content, more grow it
LANE0 = 16.0
PITCH = 6.0
LANE_PITCH = 12.0  # lanes of a gutter, a gap or a strip are this far apart
MAIN_GAP = 14.0  # a lane of the main path keeps this far from the lanes beside it
MAIN_GAP_LR = 20.0
LANES = 3  # lanes a gutter, a gap or a strip holds before it grows
STRIP0 = 34.0  # first run below a band rule
CONTENT = 52.0  # band content below its rule
BAND_END = 36.0  # next rule below the band content
LINE_GAP = 44.0  # between the lines of a wrapped band
WRAP_RUN = 26.0  # first run above a wrapped line
COL_GAP = 56.0
ITEM_GAP = 24.0
OR_GAP = 30.0
TB_GAP = 40.0
TB_LAYER = 52.0
NATURAL = 1600.0  # widest figure without a ``width``
MAX_CUT = 2  # edges that a wrap cut may cross
#: Widths below this step down into rows with more crossings, before a band turns.
ROWS_BELOW = 1000.0
#: Cut rules, strictest first: edges a cut may cross, and nodes a line holds at least.
#: A figure of a given width tries them in turn. One that no rule wraps flows top to bottom.
CUT_RULES = ((MAX_CUT, 2), (4, 2), (8, 2), (10_000, 2), (10_000, 1))
TITLE_BASE = 40.0
HEADING_BASE = 22.0
HEAD_ARROW = 6.0  # filled arrowhead 6 x 5
BUS = 8.0  # lines into a crowded end join a bus this far before it, which takes one arrowhead
BUS_HEADS = 4  # arrowheads at one end from which its lines join a bus (critic C5, S8)
DOT = 3.0
TAG = 14.0
CORNER = WIRE_RADIUS
STUB = 14.0
STUB_LINE = 14.0
FLAG_H = 14.0  # a flag is one caption line high. Flags stack 14 px apart. It never wraps
CONNECT = 16.0  # shortest line between a flag and the point it names
FAN = 6.0  # a shared row dot fans its lines out over this many px
LABEL_PITCH = 18.0  # slot pitch above a line that prints its port name
TAG_CLEAR = 12.0  # lines at a tagged row pass this far above or below its centre
TAG_X = FAN + 4  # a branch tag starts 4 px right of the fan, so no line touches it
AIR = 2.0  # no line comes closer than this to a flag, a name, a table or a pill
NAME_CLEAR = 10.0  # a port name sits where no other line comes closer than this
BRIDGE = 3.0  # a spine or a lane leaves this gap on each side of a line that crosses it
FLAG_END = 8.0  # no line of another net comes closer than this to either end of a flag
CLEAR_MAX = 160.0  # a flag moves this far at most to leave a line
UNNAMED_RULE = 20.0  # a flow without stages has one band without rule or heading
NOTICE_SENTENCE = "Table height counts rows, not data."
DISC_SENTENCE = "● marks the default."
PLAN_DISC_SENTENCE = "● marks the configured member."

GROUP_WORDS = {"one_of": "one of", "each_of": "each of"}
_Spans = dict[str, list[tuple[float, float, float]]]  # item to (y0, y1, reach) of its text
_Part = tuple[frozenset[str], list[Point], Box]  # a drawn line: its nets, polyline and box
_TYPES: frozenset[str] = frozenset({"one_of", "each_of"})


class NotBuiltWarning(UserWarning):
    """A choice of the ``tables`` layout that is not built yet. A default is used instead."""


class WrapWarning(UserWarning):
    """A band that cannot wrap at the width flows top to bottom. The message says what helps."""


# ------------------------------------------------------------------ data


@dataclass
class _GroupPlan:
    """A ``one_of`` or ``each_of`` group drawn as one item."""

    view: GroupView
    members: list[str]
    shared_in: list[str]
    shared_out: list[str]
    places: dict[str, Point] = field(default_factory=dict)
    gaps: list[float] = field(default_factory=list)  # y of each gap middle, relative
    left: float = 0.0
    right: float = 0.0
    mw: float = 0.0
    label: str = ""
    sub: str | None = None
    labels: list[str] = field(default_factory=list)  # the label, broken to the width
    subs: list[str] = field(default_factory=list)
    across: bool = False  # members side by side: a frame in a top-to-bottom flow

    @property
    def sides(self) -> set[str]:
        n = len(self.members)
        out = set()
        if self.shared_in and n > 1:
            out.add("in")
        if self.shared_out and n > 1:
            out.add("out")
        return out


@dataclass
class _Item:
    """A node, or a group of nodes, placed as one box."""

    id: str
    band: int
    w: float
    h: float
    anchor: float
    group: _GroupPlan | None = None
    x: float = 0.0
    y: float = 0.0
    line: int = 0
    col: int = 0
    col_left: float = 0.0
    col_right: float = 0.0
    base_h: float = 0.0  # height without the stub lines under it

    @property
    def box(self) -> Box:
        return Box(self.x, self.y, self.w, self.h)


@dataclass(frozen=True)
class _End:
    """One end of a drawn line."""

    kind: str  # tip, row, pill, side, top, bottom
    owner: str  # node id, or group id for a tip
    end: str  # in or out
    row: str | None = None
    k: int = 0  # which gap of a frame

    @property
    def key(self) -> tuple[str, str, str, str | None, int]:
        return (self.kind, self.owner, self.end, self.row, self.k)


@dataclass
class _Conn:
    """One drawn line: a quiet edge or a tracked link."""

    src: _End
    dst: _End
    src_item: str
    dst_item: str
    track: int | None = None
    links: list[str] = field(default_factory=list)
    edges: list[str] = field(default_factory=list)
    port: str | None = None
    mode: str = "route"  # same, route, stub, flag
    p0: Point = (0.0, 0.0)
    p1: Point = (0.0, 0.0)
    q0: Point | None = None  # the shared row dot a line fans out of
    q1: Point | None = None  # the shared row dot a line fans into
    sx: float = -math.inf  # the line runs straight to here before it bends
    ex: float = math.inf  # the line runs straight from here into its target
    label: bool = False  # the line prints its port name
    drop_lane: float = 0.0  # lanes are counted in pitches. A main path lane keeps 14 px
    drop_base: float = LANE0
    run_lane: float = 0.0
    desc_lane: float = 0.0
    orth: bool = False  # a same-line input of a member: orthogonal, outside the brace
    bypass: bool = False  # a main path line inside a band that passes whole lines beside them
    path: str = ""
    points: list[Point] = field(default_factory=list)
    head: str = ""  # direction of the arrowhead: right or down

    @property
    def pair(self) -> tuple[str, str]:
        return (self.src.owner, self.dst.owner)

    @property
    def ident(self) -> tuple[Any, ...]:
        return (self.src.key, self.dst.key, self.track)


@dataclass
class _Flag:
    """A named flag: an out flag where a net leaves, an in flag where it arrives."""

    kind: str  # in or out
    name: str
    x: float  # left end
    y: float  # middle
    w: float
    conns: list[_Conn]
    end: tuple[Any, ...]  # the end key the flag belongs to
    port: Point | None = None  # where its line meets the node. None: the flag touches it
    head: bool = True  # an arrowhead at the port
    home: float = 0.0  # its middle before stacks were moved apart: the gaps grow from it
    dot: Point | None = None  # the row dot its line fans out of or into
    lines: tuple[str, ...] = ()  # the name, on one line
    touch: Point | None = None  # the point a flag without a line touches
    down: bool = False  # its line drops into a top port: right, then down

    @property
    def h(self) -> float:
        return FLAG_H * max(1, len(self.lines))

    @property
    def box(self) -> Box:
        return Box(self.x, self.y - self.h / 2, self.w, self.h)


# ------------------------------------------------------------------ group marks


class _Mark:
    """How a group is drawn. The family of the theme picks the mark."""

    junction: ClassVar[bool] = True

    def measure(self, plan: _GroupPlan, geos: dict[str, FaceGeometry], fig: _Figure) -> _Item:
        raise NotImplementedError

    def in_point(self, item: _Item, k: int) -> Point:
        raise NotImplementedError

    def out_point(self, item: _Item, k: int) -> Point:
        raise NotImplementedError

    def spine(self, item: _Item, end: str) -> float:
        raise NotImplementedError

    def connectors(self, plan: _GroupPlan, end: str) -> bool:
        """True when the mark draws a line from its spine to each member on that side."""
        return False

    def draw(self, canvas: Canvas, item: _Item, fig: _Figure, lit: dict[str, list[float]]) -> None:
        raise NotImplementedError


def _stack(plan: _GroupPlan, geos: dict[str, FaceGeometry], top: float, left: float) -> float:
    """Stack the members top to bottom, 30 px apart. Return the bottom."""
    y = top
    plan.gaps = []
    for i, member in enumerate(plan.members):
        plan.places[member] = (left, y)
        y += geos[member].h
        if i < len(plan.members) - 1:
            plan.gaps.append(y + OR_GAP / 2)
            y += OR_GAP
    return y


def _gap_order(n: int) -> list[int]:
    """Gaps in the order shared edges take them: after member n // 2 first."""
    if n < 2:
        return []
    first = n // 2 - 1
    return [first, *[i for i in range(n - 1) if i != first]]


class _Brace(_Mark):
    """A curly brace for ``one_of`` and a square bracket for ``each_of`` (schema style)."""

    junction = True
    SIDE = 22.0  # room of a brace beside the members
    SPINE = 12.0
    TIP = 6.0
    CURL = 4.0

    def measure(self, plan: _GroupPlan, geos: dict[str, FaceGeometry], fig: _Figure) -> _Item:
        sides = plan.sides
        label_h = 18.0 + 14.0 * (len(plan.labels) - 1 + len(plan.subs))
        plan.left = self.SIDE if "in" in sides else 0.0
        plan.right = self.SIDE if "out" in sides else 0.0
        bottom = _stack(plan, geos, label_h, plan.left)
        plan.mw = max(geos[m].w for m in plan.members)
        caption = fig.caption_w
        w = max(
            [plan.left + plan.mw + plan.right]
            + [plan.left + caption(x) + 4 for x in [*plan.labels, *plan.subs]]
        )
        anchor = self._tip(plan, geos)
        return _Item(plan.view.id, 0, w, bottom, anchor, plan)

    def _tip(self, plan: _GroupPlan, geos: dict[str, FaceGeometry]) -> float:
        order = _gap_order(len(plan.members))
        if order:
            return plan.gaps[order[0]]
        first = plan.members[0]
        return plan.places[first][1] + _port_y(geos[first])

    def in_point(self, item: _Item, k: int) -> Point:
        plan = _plan(item)
        return (item.x + plan.left - self.SPINE - self.TIP, item.y + item.anchor)

    def out_point(self, item: _Item, k: int) -> Point:
        plan = _plan(item)
        return (item.x + plan.left + plan.mw + self.SPINE + self.TIP, item.y + item.anchor)

    def spine(self, item: _Item, end: str) -> float:
        plan = _plan(item)
        if end == "in":
            return item.x + plan.left - self.SPINE
        return item.x + plan.left + plan.mw + self.SPINE

    def connectors(self, plan: _GroupPlan, end: str) -> bool:
        return end in plan.sides

    def draw(self, canvas: Canvas, item: _Item, fig: _Figure, lit: dict[str, list[float]]) -> None:
        plan = _plan(item)
        theme = fig.theme
        c, t = theme.colors, theme.type
        g = canvas.group(role="group", data={"group": plan.view.id})
        x0 = item.x + plan.left
        for k, line in enumerate([*plan.labels, *plan.subs]):
            g.text(
                x0, item.y + 11 + 14 * k, line, size=STEPS["caption"], fill=c.muted, family=t.name
            )
        if plan.view.kind == "one_of":
            for gap in plan.gaps:
                g.text(
                    x0 + 14,
                    item.y + gap + 4,
                    "or",
                    size=STEPS["caption"],
                    fill=c.muted,
                    family=t.name,
                )
        tip = item.y + item.anchor
        square = plan.view.kind == "each_of"
        for end in ("in", "out"):
            if end not in plan.sides:
                continue
            on = end in lit
            stroke = c.track if on else c.edge
            sw = 1.5 if on else (theme.strokes.hair if fig.tracking else theme.strokes.edge)
            ends = [fig.connector(m, end) for m in plan.members]
            ys = [y for _, y in ends]
            y0, y1 = min(ys), max([*ys, *lit.get(end, [])])
            x = self.spine(item, end)
            side = -1.0 if end == "in" else 1.0
            gaps, bars = fig.bridges(plan.view.id, end, x, y0, y1, ends)
            draw = _bracket if square else _brace
            g.path(draw(x, y0, y1, tip, side, gaps), stroke=stroke, sw=sw, cap=None)
            for (xm, y), cuts in zip(ends, bars, strict=True):
                for a, b in _pieces(min(x, xm), max(x, xm), cuts):
                    g.line(a, y, b, y, stroke=stroke, sw=sw)


class _Frame(_Mark):
    """A thin solid frame titled ``one of`` or ``each of`` (terminal family, px values)."""

    junction = False
    PAD = 12.0
    TOP = 7.0  # room above the top rule for its title

    def measure(self, plan: _GroupPlan, geos: dict[str, FaceGeometry], fig: _Figure) -> _Item:
        plan.left = self.PAD
        plan.right = self.PAD
        plan.mw = max(geos[m].w for m in plan.members)
        word = GROUP_WORDS.get(plan.view.kind, "")
        label = plan.view.label or plan.view.id
        need = min(fig.caption_w(word) + fig.caption_w(label) + 56, fig.avail)
        need = max([need, *(fig.caption_w(x) + 2 * self.PAD for x in plan.subs)])
        top = self.TOP + self.PAD + 14.0 * len(plan.subs)  # the sublabel under the title
        side = sum(geos[m].w for m in plan.members) + TB_GAP * (len(plan.members) - 1)
        plan.across = fig.narrow and len(plan.members) > 1 and side + 2 * self.PAD <= fig.avail
        if plan.across:  # side by side in spec order, top-aligned, 40 px apart
            x = self.PAD
            plan.gaps = []
            for i, member in enumerate(plan.members):
                plan.places[member] = (x, top)
                x += geos[member].w
                if i < len(plan.members) - 1:
                    plan.gaps.append(x + TB_GAP / 2)
                    x += TB_GAP
            bottom = top + max(geos[m].h for m in plan.members) + self.PAD
            first = plan.members[0]
            anchor = plan.places[first][1] + _port_y(geos[first])
            return _Item(plan.view.id, 0, max(x + self.PAD, need), bottom, anchor, plan)
        bottom = _stack(plan, geos, top, self.PAD) + self.PAD
        w = max(plan.mw + 2 * self.PAD, need)
        order = _gap_order(len(plan.members))
        first = plan.members[0]
        anchor = plan.gaps[order[0]] if order else plan.places[first][1] + _port_y(geos[first])
        return _Item(plan.view.id, 0, w, bottom, anchor, plan)

    def _gap(self, item: _Item, k: int) -> float:
        """The gap a shared edge takes: its y, or its x when the members sit side by side."""
        plan = _plan(item)
        order = _gap_order(len(plan.members))
        if not order:
            return item.x + item.w / 2 if plan.across else item.y + item.anchor
        gap = plan.gaps[order[min(k, len(order) - 1)]]
        return item.x + gap if plan.across else item.y + gap

    def in_point(self, item: _Item, k: int) -> Point:
        if _plan(item).across:
            return (self._gap(item, k), item.y + self.TOP)
        return (item.x, self._gap(item, k))

    def out_point(self, item: _Item, k: int) -> Point:
        if _plan(item).across:
            return (self._gap(item, k), item.y + item.h)
        return (item.x + item.w, self._gap(item, k))

    def spine(self, item: _Item, end: str) -> float:
        return item.x if end == "in" else item.x + item.w

    def draw(self, canvas: Canvas, item: _Item, fig: _Figure, lit: dict[str, list[float]]) -> None:
        plan = _plan(item)
        theme = fig.theme
        c, t = theme.colors, theme.type
        g = canvas.group(role="group", data={"group": plan.view.id})
        top = item.y + self.TOP
        x0, x1, y1 = item.x, item.x + item.w, item.y + item.h
        word = GROUP_WORDS.get(plan.view.kind, "")
        label = plan.view.label or plan.view.id
        wx0 = x0 + self.PAD - 4
        wx1 = x0 + self.PAD + fig.caption_w(word) + 4
        lx1 = x1 - self.PAD + 4
        lx0 = x1 - self.PAD - fig.caption_w(label) - 4
        sw = theme.strokes.hair
        d = (
            f"M{wx0:.2f},{top:.2f} L{x0:.2f},{top:.2f} L{x0:.2f},{y1:.2f} L{x1:.2f},{y1:.2f} "
            f"L{x1:.2f},{top:.2f} L{lx1:.2f},{top:.2f} M{lx0:.2f},{top:.2f} L{wx1:.2f},{top:.2f}"
        )
        g.path(d, stroke=c.edge, sw=sw, cap=None)
        size = STEPS["caption"]
        g.text(x0 + self.PAD, top + 4, word, size=size, fill=c.muted, family=t.name)
        g.text(x1 - self.PAD, top + 4, label, size=size, fill=c.muted, family=t.name, anchor="end")
        for k, line in enumerate(plan.subs):  # a sublabel always prints
            g.text(
                x0 + self.PAD, top + 4 + 14 * (k + 1), line, size=size, fill=c.muted, family=t.name
            )
        if plan.view.kind == "one_of":
            for gap in plan.gaps:
                if plan.across:  # centred in the gap at the members' port height
                    x, y, anchor = x0 + gap, item.y + item.anchor + 4, "middle"
                else:  # at the left padding, centred in the gap
                    x, y, anchor = x0 + self.PAD, item.y + gap + 4, "start"
                g.text(
                    x, y, "or", size=size, fill=c.muted, family=t.name, italic=True, anchor=anchor
                )


def _plan(item: _Item) -> _GroupPlan:
    assert item.group is not None
    return item.group


def _port_y(geo: FaceGeometry) -> float:
    """Height of the node port line: where edges meet a table or a pill."""
    for port in geo.ports.values():
        if port.row is None and port.side in ("left", "right"):
            return port.y
    return min(14.0, geo.h / 2)


_Gap = tuple[float, float]  # the middle of a bridge gap along a line, and its half width


def _pieces(a: float, b: float, gaps: Sequence[_Gap]) -> list[tuple[float, float]]:
    """The parts of the span from ``a`` to ``b`` that the gaps leave, in the order a to b."""
    lo, hi = min(a, b), max(a, b)
    out: list[tuple[float, float]] = []
    cur = lo
    for g, half in sorted(gaps):
        g0, g1 = g - half, g + half
        if g1 <= cur or g0 >= hi:
            continue
        if g0 > cur:
            out.append((cur, g0))
        cur = max(cur, g1)
    if cur < hi:
        out.append((cur, hi))
    return out if a <= b else [(q, p) for p, q in reversed(out)]


def _vline(x: float, a: float, b: float, gaps: Sequence[_Gap]) -> str:
    """Path commands from ``(x, a)``, the current point, to ``(x, b)``, broken at the gaps."""
    if not gaps:
        return f"L{x:.2f},{b:.2f}"
    d, cur = [], a
    for p, q in _pieces(a, b, gaps):
        start = "" if abs(p - cur) < 0.01 else f"M{x:.2f},{p:.2f} "
        d.append(f"{start}L{x:.2f},{q:.2f}")
        cur = q
    if abs(cur - b) > 0.01:
        d.append(f"M{x:.2f},{b:.2f}")
    return " ".join(d)


def _brace(
    x: float, y0: float, y1: float, mid: float, side: float, gaps: Sequence[_Gap] = ()
) -> str:
    """A curly brace from y0 to y1 with its spine at x and its tip at mid, pointing to side.

    ``gaps`` break the spine where a line that is not the brace's crosses it.
    """
    a, t = 4.0 * side, 6.0 * side
    if y1 - y0 < 16:
        return (
            f"M{x:.2f},{y0:.2f} {_vline(x, y0, y1, gaps)} M{x:.2f},{mid:.2f} L{x + t:.2f},{mid:.2f}"
        )
    mid = min(max(mid, y0 + 8), y1 - 8)
    return (
        f"M{x - a:.2f},{y0:.2f} Q{x:.2f},{y0:.2f} {x:.2f},{y0 + 4:.2f} "
        f"{_vline(x, y0 + 4, mid - 4, gaps)} "
        f"Q{x:.2f},{mid:.2f} {x + t:.2f},{mid:.2f} Q{x:.2f},{mid:.2f} {x:.2f},{mid + 4:.2f} "
        f"{_vline(x, mid + 4, y1 - 4, gaps)} Q{x:.2f},{y1:.2f} {x - a:.2f},{y1:.2f}"
    )


def _bracket(
    x: float, y0: float, y1: float, mid: float, side: float, gaps: Sequence[_Gap] = ()
) -> str:
    """A square bracket from y0 to y1 with a tip at mid, pointing to side."""
    a, t = 4.0 * side, 6.0 * side
    return (
        f"M{x - a:.2f},{y0:.2f} L{x:.2f},{y0:.2f} {_vline(x, y0, y1, gaps)} "
        f"L{x - a:.2f},{y1:.2f} M{x:.2f},{mid:.2f} L{x + t:.2f},{mid:.2f}"
    )


def _crossings(pts: Sequence[Point], a: Point, b: Point) -> list[Point]:
    """Points where a polyline crosses the segment from ``a`` to ``b``."""
    (x3, y3), (x4, y4) = a, b
    out: list[Point] = []
    for (x1, y1), (x2, y2) in itertools.pairwise(pts):
        den = (x1 - x2) * (y3 - y4) - (y1 - y2) * (x3 - x4)
        if abs(den) < 1e-9:
            continue
        t = ((x1 - x3) * (y3 - y4) - (y1 - y3) * (x3 - x4)) / den
        u = -((x1 - x2) * (y1 - y3) - (y1 - y2) * (x1 - x3)) / den
        if 0.0 <= t <= 1.0 and 0.0 <= u <= 1.0:
            point = (x1 + t * (x2 - x1), y1 + t * (y2 - y1))
            if not out or math.dist(out[-1], point) > 0.5:
                out.append(point)
    return out


# ------------------------------------------------------------------ paths


def _dense(points: Sequence[Point], step: float = 4.0) -> list[Point]:
    """A polyline with a point every ``step`` px at most."""
    out = list(points[:1])
    for a, b in itertools.pairwise(points):
        n = max(1, math.ceil(math.dist(a, b) / step))
        out += [
            (a[0] + (b[0] - a[0]) * k / n, a[1] + (b[1] - a[1]) * k / n) for k in range(1, n + 1)
        ]
    return out


def _clean(points: Sequence[Point]) -> list[Point]:
    pts: list[Point] = []
    for p in points:
        if not pts or abs(p[0] - pts[-1][0]) > 0.01 or abs(p[1] - pts[-1][1]) > 0.01:
            pts.append(p)
    return pts


_Cut = tuple[Point, float]  # a point where another line crosses, and the half width of its gap


def _straight(a: Point, b: Point, gaps: Sequence[_Cut] = ()) -> str:
    """``L`` from the current point ``a`` to ``b``, broken at the gaps that lie on it."""
    length = math.dist(a, b)
    on: list[_Gap] = []
    ux = uy = 0.0
    if gaps and length > 0:
        ux, uy = (b[0] - a[0]) / length, (b[1] - a[1]) / length
        for (gx, gy), half in gaps:
            t = (gx - a[0]) * ux + (gy - a[1]) * uy
            if abs((gx - a[0]) * uy - (gy - a[1]) * ux) < 0.75 and 0.0 < t < length:
                on.append((t, half))
    if not on:
        return f"L{b[0]:.2f},{b[1]:.2f}"
    d, cur = [], 0.0
    for p, q in _pieces(0.0, length, on):
        pa, qa = (a[0] + ux * p, a[1] + uy * p), (a[0] + ux * q, a[1] + uy * q)
        start = "" if abs(p - cur) < 0.01 else f"M{pa[0]:.2f},{pa[1]:.2f} "
        d.append(f"{start}L{qa[0]:.2f},{qa[1]:.2f}")
        cur = q
    if abs(cur - length) > 0.01:
        d.append(f"M{b[0]:.2f},{b[1]:.2f}")
    return " ".join(d)


def _rounded(points: Sequence[Point], radius: float = CORNER, gaps: Sequence[_Cut] = ()) -> str:
    """An orthogonal polyline with corners rounded by ``radius``, clamped to half a segment.

    ``gaps`` break its straight parts where the stub of a flag crosses (critic C5, S3).
    """
    pts = _clean(points)
    if len(pts) < 2:
        return ""
    d = [f"M{pts[0][0]:.2f},{pts[0][1]:.2f}"]
    cur = pts[0]
    for i in range(1, len(pts) - 1):
        (xa, ya), (xb, yb), (xc, yc) = pts[i - 1], pts[i], pts[i + 1]
        l1 = math.hypot(xb - xa, yb - ya)
        l2 = math.hypot(xc - xb, yc - yb)
        r = min(radius, l1 / 2, l2 / 2)
        if r < 0.5:
            d.append(_straight(cur, (xb, yb), gaps))
            cur = (xb, yb)
            continue
        p = (xb - (xb - xa) / l1 * r, yb - (yb - ya) / l1 * r)
        q = (xb + (xc - xb) / l2 * r, yb + (yc - yb) / l2 * r)
        d.append(f"{_straight(cur, p, gaps)} Q{xb:.2f},{yb:.2f} {q[0]:.2f},{q[1]:.2f}")
        cur = q
    d.append(_straight(cur, pts[-1], gaps))
    path = " ".join(d)
    head, _, tail = path.rpartition(" M")
    return head if head and " " not in tail.strip() and "L" not in tail else path  # no lone move


def _curve(points: Sequence[Point], trim: float = 0.0, gaps: Sequence[_Cut] = ()) -> str:
    """A same-line edge: orthogonal runs with rounded corners. ``trim`` shortens the end.

    ``gaps`` break its straight parts where the stub of a flag crosses.
    """
    pts = _clean(points)
    if trim and len(pts) > 1:
        x, y = pts[-1]
        pts[-1] = (x - trim, y)
    return _rounded(pts, gaps=gaps)


def _stepped(
    points: Sequence[Point], avoid: Sequence[Box] = (), lane: tuple[bool, float] | None = None
) -> list[Point]:
    """Turn each change of height into a vertical run that keeps clear of ``avoid``.

    ``lane`` is ``(from_start, distance)``: the run sits that far from the start of its
    piece, or from its end, so that wires of one fan step in nested lanes and do not
    cross. Without a lane the run sits just before the end, else halfway.
    """
    pts = _clean(points)
    route: list[Point] = [pts[0]]
    for (ax, ay), (bx, by) in itertools.pairwise(pts):
        if abs(ay - by) >= 0.01 and abs(ax - bx) >= 0.01:
            lo, hi = sorted((ay, by))
            span = [bx - 2 * WIRE_LANE, (ax + bx) / 2, ax + 2 * WIRE_LANE, bx - WIRE_LANE]
            if lane is not None:
                span.insert(0, ax + lane[1] if lane[0] else bx - lane[1])
            ok = [
                x for x in span
                if ax < x < bx and not any(
                    box.x - 1 < x < box.x2 + 1 and box.y < hi and lo < box.y2 for box in avoid
                )
            ]  # fmt: skip
            xm = ok[0] if ok else (ax + bx) / 2
            route += [(xm, ay), (xm, by)]
        route.append((bx, by))
    return route


def _trim(points: list[Point], by: float) -> list[Point]:
    """Shorten the last segment by ``by`` px, so an arrowhead covers the end."""
    if len(points) < 2 or by <= 0:
        return points
    (xa, ya), (xb, yb) = points[-2], points[-1]
    length = math.hypot(xb - xa, yb - ya)
    if length <= by:
        return points
    k = (length - by) / length
    return [*points[:-1], (xa + (xb - xa) * k, ya + (yb - ya) * k)]


def _clip(a: Point, b: Point, box: Box) -> tuple[Point, Point] | None:
    """The part of the segment from ``a`` to ``b`` strictly inside ``box``, or ``None``."""
    x0, y0 = a
    dx, dy = b[0] - x0, b[1] - y0
    t0, t1 = 0.0, 1.0
    for p, q in ((-dx, x0 - box.x), (dx, box.x2 - x0), (-dy, y0 - box.y), (dy, box.y2 - y0)):
        if abs(p) < 1e-9:
            if q <= 0:
                return None
            continue
        t = q / p
        if p < 0:
            t0 = max(t0, t)
        else:
            t1 = min(t1, t)
    if t1 - t0 <= 1e-9:
        return None
    return (x0 + dx * t0, y0 + dy * t0), (x0 + dx * t1, y0 + dy * t1)


def _strike(points: Sequence[Point], box: Box, air: float) -> list[Point]:
    """Points where a polyline runs inside ``box`` grown by ``air``: the ends of each part."""
    grown = Box(box.x - air, box.y - air, box.w + 2 * air, box.h + 2 * air)
    out: list[Point] = []
    for a, b in itertools.pairwise(points):
        part = _clip(a, b, grown)
        if part is not None:
            out.extend(part)
    return out


def _owners(group: Group, model: SemanticModel) -> tuple[set[str], set[str]]:
    """Nodes and edges that a line group or a flag group draws."""
    nodes: set[str] = set()
    nets: set[str] = set()
    for key in group.data.get("edge", "").split():
        edge = model.edge(key)
        nodes |= {edge.source, edge.target}
        nets.add(key)
    for key in group.data.get("link", "").split():
        edge = model.edge(model.link(key).edge)
        nodes |= {edge.source, edge.target}
        nets.add(edge.key)
    return nodes, nets


def _struck_scene(scene: Scene, model: SemanticModel) -> bool:
    """True when a line of the figure comes within ``AIR`` of a text, a flag, a table or a pill.

    A line may touch only what it starts or ends at: its own nodes, its own flags
    and its own port names.
    """
    groups = {g.id: set(g.members) for g in model.groups}
    boxes: list[tuple[Box, set[str], set[str]]] = []
    lines: list[tuple[list[Point], set[str], set[str]]] = []

    def visit(
        items: Sequence[Any], dx: float, dy: float, ctx: tuple[str, set[str], set[str]]
    ) -> None:
        for item in items:
            if isinstance(item, Group):
                sub = ctx
                if item.role == "node" and item.node:
                    sub = ("node", {item.node}, set())
                elif item.role in ("edge", "link"):
                    sub = ("line", *_owners(item, model))
                elif item.role == "group":
                    gid = item.data.get("group", "")
                    sub = ("group", {f"group:{gid}"} | groups.get(gid, set()), set())
                elif item.role in ("band", "tag", "title", "footer"):
                    sub = (item.role, set(), set())
                if item.role in ("notation", "symbol", "icon") and ctx[0] == "node":
                    box = item.bbox()
                    if box is not None:
                        boxes.append((box.moved(dx, dy), ctx[1], ctx[2]))
                    continue
                visit(item.children, dx + item.dx, dy + item.dy, sub)
                continue
            kind, nodes, nets = ctx
            if isinstance(item, Text) and kind not in ("title", "footer"):
                own = {n for n in nodes if n.startswith("group:")} if kind == "group" else nodes
                boxes.append((item.bbox().moved(dx, dy), own, nets))
            elif (
                (isinstance(item, Rect) and kind == "node")
                or (isinstance(item, PathItem) and kind == "node" and item.style.fill)
                or (isinstance(item, Polygon) and kind == "line" and len(item.points) == 5)
            ):
                boxes.append((item.bbox().moved(dx, dy), nodes, nets))
            elif isinstance(item, PathItem) and kind in ("line", "group") and item.style.stroke:
                if item.style.stroke == scene.theme.colors.canvas:
                    continue  # the gap of a double track line
                for part in item.d.split("M")[1:]:
                    pts = [(x + dx, y + dy) for x, y in sample_path("M" + part, 24)]
                    lines.append((pts, nodes, nets))

    visit(list(scene.children), 0.0, 0.0, ("", set(), set()))
    for pts, nodes, nets in lines:
        for box, own_nodes, own_nets in boxes:
            if own_nets and (own_nets & nets or (not nets and own_nodes & nodes)):
                continue
            if not own_nets and own_nodes & nodes:
                continue
            if _strike(pts, box, AIR):
                return True
    return False


def _box_dist(box: Box, a: Point, b: Point) -> float:
    """Shortest distance between a box and the segment from ``a`` to ``b``."""
    if _clip(a, b, box) is not None:
        return 0.0

    def to_box(p: Point) -> float:
        return math.hypot(
            max(box.x - p[0], 0.0, p[0] - box.x2), max(box.y - p[1], 0.0, p[1] - box.y2)
        )

    def to_seg(p: Point) -> float:
        dx, dy = b[0] - a[0], b[1] - a[1]
        size = dx * dx + dy * dy
        t = (
            0.0
            if size == 0
            else max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / size))
        )
        return math.dist(p, (a[0] + t * dx, a[1] + t * dy))

    corners = [(box.x, box.y), (box.x2, box.y), (box.x, box.y2), (box.x2, box.y2)]
    return min(to_box(a), to_box(b), *(to_seg(c) for c in corners))


def _clearance(box: Box, lines: Sequence[_Part], reach: float = 40.0) -> float:
    """Shortest distance between a box and the lines that come within ``reach`` of it."""
    zone = box.grown(reach)
    best = reach
    for _, pts, near in lines:
        if not zone.overlaps(near, 0.0):
            continue
        for a, b in itertools.pairwise(pts):
            best = min(best, _box_dist(box, a, b))
    return best


def _overlap(a: Box, b: Box, pad: float = 2.0) -> float:
    """Vertical overlap of two boxes that also overlap horizontally, else 0."""
    if a.x >= b.x2 + pad or b.x >= a.x2 + pad:
        return 0.0
    return max(0.0, min(a.y2, b.y2) + pad - max(a.y, b.y))


def _cuts(
    depth: Sequence[float],
    gap: Sequence[float],
    avail: float,
    crossing: Sequence[int],
    nodes: Sequence[int],
    ends: Sequence[tuple[float, float]] | None = None,
    rule: tuple[int, int] = (MAX_CUT, 2),
) -> list[tuple[int, int]] | None:
    """Break the layers of a band into lines, or ``None`` when the band cannot wrap.

    A band that fits is one line. Else it breaks into the fewest lines that fit,
    which is ``ceil(total / avail)`` unless no break into that many lines fits.
    Every line fits, holds two nodes or more, and every cut is crossed by
    ``MAX_CUT`` edges at most. Of the cuts that qualify the layout takes those
    that the fewest edges cross, then the most even widths.
    """
    count = len(depth)
    if not count:
        return []
    ends = ends or [(0.0, 0.0)] * count

    def width_of(a: int, b: int) -> float:
        return ends[a][0] + sum(depth[a : b + 1]) + sum(gap[a:b]) + ends[b][1]

    total = sum(depth) + sum(gap[: count - 1])
    if width_of(0, count - 1) <= avail:
        return [(0, count - 1)]
    k, start = 1, 0  # greedy filling gives the fewest lines that fit
    for r in range(1, count):
        if width_of(start, r) > avail:
            k, start = k + 1, r
    k = max(k, math.ceil(total / avail))
    if k > count:
        return None
    widths = {(a, b): width_of(a, b) for a in range(count) for b in range(a, count)}
    held = {(a, b): sum(nodes[a : b + 1]) for a in range(count) for b in range(a, count)}

    def fits(a: int, b: int, cap: float) -> bool:
        return widths[(a, b)] <= cap and held[(a, b)] >= rule[1]

    def least(cap: float) -> list[list[float]]:
        """Per start layer and count of lines: the fewest crossed edges of the rest."""
        inf = math.inf
        out = [[inf] * (k + 1) for _ in range(count + 1)]
        out[count][0] = 0.0
        for a in range(count - 1, -1, -1):
            for j in range(1, k + 1):
                if j == 1:
                    out[a][1] = 0.0 if fits(a, count - 1, cap) else inf
                    continue
                for b in range(a, count - 1):
                    if crossing[b] <= rule[0] and fits(a, b, cap):
                        out[a][j] = min(out[a][j], crossing[b] + out[b + 1][j - 1])
        return out

    # the fewest crossed edges, then the narrowest widest line, then the first cuts
    fewest = least(avail)[0][k]
    if fewest == math.inf:
        return None
    caps = sorted({w for w in widths.values() if w <= avail})
    lo, hi = 0, len(caps) - 1
    while lo < hi:
        mid = (lo + hi) // 2
        if least(caps[mid])[0][k] == fewest:
            hi = mid
        else:
            lo = mid + 1
    cap = caps[lo]
    table = least(cap)
    lines: list[tuple[int, int]] = []
    start, left = 0, fewest
    for j in range(k, 1, -1):
        b = next(
            b
            for b in range(start, count - 1)
            if crossing[b] <= rule[0]
            and fits(start, b, cap)
            and crossing[b] + table[b + 1][j - 1] == left
        )
        lines.append((start, b))
        start, left = b + 1, left - crossing[b]
    lines.append((start, count - 1))
    return lines


# ------------------------------------------------------------------ the layout


@register("tables")
class TablesLayout(Layout):
    """Stage bands of tables and pills: the schema style, one quiet edge per node pair."""

    supports = {"flow"}
    faces = {"table", "tui"}
    tracks = True
    figure: _Figure | None = None  # the figure that the last build drew
    options = {"direction": "lr", "ledger": False, "grid": "px", "net_labels": True}

    def build(self, model: Any, *, detail: Detail, theme: Theme) -> Scene:
        """Build the figure of a flow. See the module docstring for the rules."""
        _check_options(self.opt)
        face = _face(self.face_name(theme) or "table")
        tracks = _tracks(model, self.track_ids)
        narrow_figure = self.width is not None and self.width < ROWS_BELOW
        rules = CUT_RULES if narrow_figure else CUT_RULES[:1]
        first: tuple[_Figure, Scene] | None = None
        for k, rule in enumerate(rules):
            fig = _Figure(self, model, detail, theme, face, tracks)
            fig.quiet, fig.rule = True, rule
            scene = fig.build()
            if first is None:
                first = (fig, scene)
            if fig.advice or (k and _struck_scene(scene, model)):
                continue
            if self.width is None or not fig.breaks_rules():
                self.figure = fig
                return scene
        assert first is not None
        fig, scene = first
        if self.width is not None and (
            (fig.advice and scene.width > self.width + 0.5) or fig.breaks_rules()
        ):
            # no row arrangement fits the width and keeps the rules: the flow turns top to bottom
            turned = _Figure(self, model, detail, theme, face, tracks)
            turned.narrow, turned.direction, turned.carried = True, "TB", dict(fig.advice)
            turned.turned = True
            turned.lane_pitch = PITCH
            turned.main_gap = MAIN_GAP
            self.figure = turned
            return turned.build()
        fig._warn_wrap()
        self.figure = fig
        return scene


def _check_options(opt: dict[str, Any]) -> None:
    if str(opt["direction"]).lower() not in ("lr", "tb"):
        raise ValueError(f"direction must be 'lr' or 'tb', not {opt['direction']!r}")
    if not isinstance(opt["net_labels"], bool):
        raise ValueError(f"net_labels must be true or false, not {opt['net_labels']!r}")
    if not isinstance(opt["ledger"], bool):
        raise ValueError(f"ledger must be true or false, not {opt['ledger']!r}")
    if opt["grid"] not in ("px", "cell"):
        raise ValueError(f"grid must be 'px' or 'cell', not {opt['grid']!r}")
    later = [name for name, default in (("ledger", False), ("grid", "px")) if opt[name] != default]
    if later:
        warnings.warn(
            f"layout 'tables': {'options' if len(later) > 1 else 'option'} "
            f"{' and '.join(later)} {'are' if len(later) > 1 else 'is'} not built yet. "
            f"The figure is drawn without {'them' if len(later) > 1 else 'it'}",
            NotBuiltWarning,
            stacklevel=4,
        )


def _face(name: str) -> RowFace:
    """The face to place. A face that is not installed yet falls back to ``table``."""
    if name not in available_faces():
        warnings.warn(
            f"layout 'tables': face {name!r} is not installed yet. Using 'table'",
            NotBuiltWarning,
            stacklevel=4,
        )
        name = "table"
    face = get_face(name)()
    if not isinstance(face, RowFace):
        raise ValueError(f"layout 'tables' places row faces. Face {name!r} is not one")
    return face


def _tracks(model: SemanticModel, ids: Sequence[str]) -> list[Track]:
    out = []
    for track_id in ids:
        try:
            out.append(model.track(track_id))
        except KeyError as error:
            raise ValueError(str(error.args[0])) from None
    return out


class _Figure:
    """Builds one figure: measure, place, route, draw."""

    def __init__(
        self,
        layout: TablesLayout,
        model: SemanticModel,
        detail: str,
        theme: Theme,
        face: RowFace,
        tracks: list[Track],
    ) -> None:
        self.model, self.detail, self.theme, self.face = model, detail, theme, face
        self.full = detail == "full"
        self.icons = layout.icon_resolver(model)  # None unless the caller or theme chose a pack
        self.width = layout.width
        self.fixed = self.width is not None
        self.narrow = str(layout.opt["direction"]).lower() == "tb"
        self.direction = "TB" if self.narrow else "LR"
        self.lane_pitch = PITCH if self.narrow else LANE_PITCH  # a top to bottom figure keeps 6 px
        self.main_gap = MAIN_GAP if self.narrow else MAIN_GAP_LR
        self.rule = CUT_RULES[0]  # edges a cut may cross, and nodes a line holds at least
        self.turned = False  # a left to right try broke a rule, so this figure turned
        self.quiet = False  # the layout says what keeps a band wide, after it chose
        self.carried: dict[int, int] = {}  # the bands of a left to right try that did not fit
        self.limit = self.width or NATURAL
        self.net_labels = bool(layout.opt["net_labels"])
        self.tracks = tracks
        self.tracking = bool(tracks)
        self.tracked_rows = frozenset(r for t in tracks for r in t.rows)
        self.mark: _Mark = _Frame() if theme.family == "terminal" else _Brace()
        self.scene = Scene(theme=theme, title=model.title)
        self.nodes = {n.id: n for n in model.nodes}
        self.gutters = [GUTTER, GUTTER]
        self.gaps: dict[tuple[int, int], float] = {}  # (band, rank) to the gap after it
        self.extra_runs: dict[tuple[int, int], int] = {}  # (band, line) to runs past three
        self.pads: dict[str, tuple[float, float]] = {}  # room for flags beside a top-down item
        self.below: dict[str, float] = {}  # room for flags under a top-down item
        self.lead_need: dict[str, float] = {}  # reach of in flags left of an item
        self.trail_need: dict[str, float] = {}  # reach of names and out flags right of it
        self.tb_bands: set[int] = set()  # bands that flow top to bottom in a wide figure
        self.advice: dict[int, int] = {}  # such a band to the width that holds it on one line
        self.forced: set[tuple[Any, ...]] = set()  # lines without a lane: named flags
        self.slots: dict[str, int] = {}
        self.routes: dict[tuple[str, str], tuple[Point, ...]] = {}
        self.steps: dict[tuple[str, str], tuple[int, ...]] = {}
        self.pos: dict[str, Point] = {}
        self.order = {n.id: i for i, n in enumerate(model.nodes)}
        self.out_flags: list[_Flag] = []
        self.in_flags: list[_Flag] = []
        self.labels: list[tuple[float, float, str, str]] = []  # x, y, port name, edge ids
        self.connectors: dict[tuple[str, str], Point] = {}  # member and end to its connector
        self.flag_off: dict[tuple[Any, ...], Point] = {}  # a flag moved away from a line
        self.flag_strips: dict[tuple[int, int], float] = {}  # room above a line for in flags
        self.level: set[tuple[Any, ...]] = set()  # long lines that keep their height past a flag
        self.sx_rel: dict[tuple[Any, ...], float] = {}  # a line runs straight this far past
        self.ex_rel: dict[tuple[Any, ...], float] = {}  # a line runs straight this far into
        self.relocate: set[tuple[Any, str]] = set()  # end and name: crowded at the exit
        self.room_changed = False
        self.W = 0.0

    # ------------------------------------------------------------ helpers

    def caption_w(self, text: str) -> float:
        return text_width(text, STEPS["caption"], self.theme.type.name)

    def _caption_lines(self, text: str) -> list[str]:
        """A caption broken to the width a node may take."""
        room = self.avail - 2 * _Brace.SIDE
        return wrap(text, room, STEPS["caption"], self.theme.type.name) if text else []

    def heading_w(self, text: str) -> float:
        return text_width(text, STEPS["heading"], self.theme.type.title, 600)

    @property
    def avail(self) -> float:
        return self.limit - 2 * MARGIN - self.gutters[0] - self.gutters[1]

    @property
    def left(self) -> float:
        return MARGIN + self.gutters[0]

    def tb(self, band: int) -> bool:
        """True when the band flows top to bottom."""
        return self.narrow or band in self.tb_bands

    def connector(self, node_id: str, end: str) -> Point:
        """Where the brace connector meets a member: its place among the lines of that end."""
        return self.connectors.get((node_id, end)) or self.member_port(node_id, end)

    def member_port(self, node_id: str, end: str = "in") -> Point:
        """Absolute node port of a member: its pill end or table side at the port line."""
        x, y = self.pos[node_id]
        geo = self.geo[node_id]
        port = geo.ports.get(f"{end}:{node_id}")
        if port is not None and port.side in ("left", "right"):
            return (x + port.x, y + port.y)
        py = _port_y(geo)
        return (x if end == "in" else x + geo.w, y + py)

    # ------------------------------------------------------------ build

    def build(self) -> Scene:
        self._bands()
        self._facts()
        for _ in range(12):  # grow gaps, gutters, strips and crowded ends until all lines fit
            self._measure()
            self._items()
            self._place_all()
            self._plan_lines()
            if self._grow():
                continue
            if not self._clear():  # then flags and names leave the lines that cross them
                break
        self._draw()
        if not self.quiet:
            self._warn_wrap()
        return self.scene

    # ------------------------------------------------------------ bands

    def _bands(self) -> None:
        model = self.model
        order = {n.id: i for i, n in enumerate(model.nodes)}
        stages = [
            g for g in model.groups if g.kind == "stage" and any(m in order for m in g.members)
        ]
        self.stages: list[GroupView | None] = list(stages) or [None]
        band: dict[str, int] = {}
        for i, g in enumerate(stages):
            for m in g.members:
                if m in order:
                    band[m] = i
        if not stages:  # design: open. A flow without stages is one band without a heading
            band = dict.fromkeys(order, 0)
        for node in model.nodes:  # a node in no stage joins its nearest neighbour in flow order
            if node.id in band:
                continue
            near = [n for n in (*node.inputs, *node.outputs) if n in band]
            pool = near or [n for n in order if n in band]
            best = min(pool, key=lambda n: (abs(order[n] - order[node.id]), order[n]))
            band[node.id] = band[best]
        self.band_of = band

    # ------------------------------------------------------------ facts and items

    def _facts(self) -> None:
        self.facts: dict[str, NodeFacts] = node_facts(
            self.model, detail=self.detail, tracks=self.tracks, plan=self._is_plan()
        )
        self.groups = self._group_plans()
        self.out_ports: dict[str, set[str]] = {}  # node to the named ports of its out edges
        for e in self.model.edges:
            if e.port:
                self.out_ports.setdefault(e.source, set()).add(e.port)
        geos = {n.id: self.face.measure(n, self._context("LR")) for n in self.model.nodes}
        for plan in self.groups.values():  # pills of one group share a width
            pills = [m for m in plan.members if self.nodes[m].is_op]
            if len(pills) < 2:
                continue
            width = max(geos[m].ports[f"out:{m}"].x for m in pills)
            for m in pills:
                self.facts[m] = replace(self.facts[m], min_width=width)

    def _context(self, direction: Literal["LR", "TB"]) -> RowFaceContext:
        room = self.avail - 2 * _Brace.SIDE
        return RowFaceContext(
            self.theme,
            "full" if self.full else "minimal",
            direction,
            self.icons if self.full else None,  # a chosen pack, at full detail only
            self.tracked_rows,
            facts=dict(self.facts),
            tracking=self.tracking,
            text_width=min(LINE_X + CAPTION_CAP, room),
            max_width=room,
        )

    def ctx_of(self, node_id: str) -> RowFaceContext:
        """The face context of a node: the direction of its band."""
        return self.ctx_tb if self.tb(self.band_of[node_id]) else self.ctx_lr

    def _measure(self) -> None:
        for node_id, slots in self.slots.items():
            if slots != self.facts[node_id].slots:
                self.facts[node_id] = replace(self.facts[node_id], slots=slots)
        self.ctx_lr = self._context("LR")
        self.ctx_tb = self._context("TB")
        self.geo: dict[str, FaceGeometry] = {
            n.id: self.face.measure(n, self.ctx_of(n.id)) for n in self.model.nodes
        }

    def _group_plans(self) -> dict[str, _GroupPlan]:
        """One plan per ``one_of`` and ``each_of`` group whose members share a band."""
        model = self.model
        plans: dict[str, _GroupPlan] = {}
        taken: set[str] = set()
        preds: dict[str, list[str]] = {n.id: [] for n in model.nodes}
        succs: dict[str, list[str]] = {n.id: [] for n in model.nodes}
        for e in model.edges:
            if e.kind != "reference":  # design: open. Control edges are quiet edges too
                preds[e.target].append(e.source)
                succs[e.source].append(e.target)
        for g in model.groups:
            if g.kind not in _TYPES:
                continue
            members = [m for m in g.members if m in self.nodes and m not in taken]
            if not members or len({self.band_of[m] for m in members}) != 1:
                continue
            if self._reach_through(members, succs):
                continue  # one member feeds another through the flow: no single item
            inside = set(members)
            shared_in = _shared(members, preds, inside, model)
            shared_out = _shared(members, succs, inside, model)
            plan = _GroupPlan(g, members, shared_in, shared_out)
            plan.label = f"{GROUP_WORDS[g.kind]} · {g.title}"
            # design: open. The group sublabel prints in muted caption, like the label
            plan.sub = g.sublabel or None  # always printed
            plans[g.id] = plan
            taken |= inside
        self.group_of = {m: gid for gid, p in plans.items() for m in p.members}
        return plans

    @staticmethod
    def _reach_through(members: list[str], succs: dict[str, list[str]]) -> bool:
        inside = set(members)
        for start in members:
            seen: set[str] = set()
            stack = list(succs[start])
            while stack:
                n = stack.pop()
                if n in inside:
                    return True
                if n not in seen:
                    seen.add(n)
                    stack.extend(succs[n])
        return False

    def _items(self) -> None:
        self.items: dict[str, _Item] = {}
        self.item_of: dict[str, str] = {}
        for plan in self.groups.values():
            plan.labels = self._caption_lines(plan.label)
            plan.subs = self._caption_lines(plan.sub or "")
            plan.places = {}
        for node in self.model.nodes:
            gid = self.group_of.get(node.id)
            if gid is not None:
                self.item_of[node.id] = gid
                if gid not in self.items:
                    item = self.mark.measure(self.groups[gid], self.geo, self)
                    item.band = self.band_of[node.id]
                    self.items[gid] = item
                continue
            geo = self.geo[node.id]
            self.items[node.id] = _Item(node.id, self.band_of[node.id], geo.w, geo.h, _port_y(geo))
            self.item_of[node.id] = node.id
        for item_id, item in self.items.items():  # stub lines under a skip-band source
            item.base_h = item.h
            texts = self._stub_texts(item_id)
            if texts:
                item.h += STUB_LINE * len(texts) + 4
                item.w = max(item.w, max(self.caption_w(t) + 10 for t in texts))

    # ------------------------------------------------------------ placement

    def _item_edges(self) -> list[tuple[str, str]]:
        out: list[tuple[str, str]] = []
        for e in self.model.edges:
            if e.kind == "reference":
                continue
            a, b = self.item_of[e.source], self.item_of[e.target]
            if a != b and (a, b) not in out:
                out.append((a, b))
        return out

    def _band_ranks(self, ids: list[str], edges: list[tuple[str, str]]) -> dict[str, int]:
        """Longest path inside the band, then sources pulled next to their first target."""
        inside = set(ids)
        local = [(a, b) for a, b in edges if a in inside and b in inside]
        preds: dict[str, list[str]] = {i: [] for i in ids}
        succs: dict[str, list[str]] = {i: [] for i in ids}
        for a, b in local:
            preds[b].append(a)
            succs[a].append(b)
        rank: dict[str, int] = {}
        pending = list(ids)
        while pending:  # ids come in flow order, so a pass finds every ready item
            rest = []
            for i in pending:
                if all(p in rank for p in preds[i]):
                    rank[i] = max((rank[p] + 1 for p in preds[i]), default=0)
                else:
                    rest.append(i)
            if len(rest) == len(pending):  # a cycle: place what is left after the rest
                base = max(rank.values(), default=-1) + 1
                for i in rest:
                    rank[i] = base
                break
            pending = rest
        for i in reversed(ids):  # a source sits just before its nearest target
            if not preds[i] and succs[i]:
                rank[i] = max(rank[i], min(rank[s] for s in succs[i]) - 1)
        if (
            self.fixed and not self.narrow
        ):  # in rows, a table stands with its first consumer, not far before it
            for i in reversed(ids):
                node = self.nodes.get(i)
                if preds[i] and succs[i] and node is not None and not node.is_op:
                    rank[i] = max(rank[i], min(rank[s] for s in succs[i]) - 1)
        used = sorted(set(rank.values()))
        compact = {r: k for k, r in enumerate(used)}
        return {i: compact[r] for i, r in rank.items()}

    def _band_ids(self, band: int) -> list[str]:
        ids = [i for i, item in self.items.items() if item.band == band]
        ids.sort(key=self._flow_order)
        return ids

    def _crossing(self, ids: list[str], ranks: dict[str, int], count: int) -> list[int]:
        """Lines that cross the cut after each layer of a band: one per drawn quiet line."""
        inside = set(ids)
        seen: set[tuple[Any, ...]] = set()
        out = [0] * max(count - 1, 0)
        for e in self.model.edges:
            if e.kind == "reference":
                continue
            a, b = self.item_of[e.source], self.item_of[e.target]
            if a == b or a not in inside or b not in inside:
                continue
            key = (
                self._node_end(e.source, "out", e.target).key,
                self._node_end(e.target, "in", e.source).key,
            )
            if key in seen:
                continue
            seen.add(key)
            for r in range(min(ranks[a], ranks[b]), max(ranks[a], ranks[b])):
                out[r] += 1
        return out

    def _decide_bands(self, edges: list[tuple[str, str]]) -> bool:
        """Mark the bands that cannot wrap as top-to-bottom bands. True when one changed."""
        if self.narrow:
            return False
        changed = False
        for band in range(len(self.stages)):
            if band in self.tb_bands:
                continue
            ids = self._band_ids(band)
            if self._lines_of(band, ids, edges) is None:
                self.tb_bands.add(band)
                self.advice[band] = self._one_line_width(band, ids, edges)
                changed = True
        return changed

    def _one_line_width(self, band: int, ids: list[str], edges: list[tuple[str, str]]) -> int:
        """Figure width at which the band holds on one line."""
        ranks = self._band_ranks(ids, edges)
        count = max(ranks.values(), default=-1) + 1
        depth = [max(self.items[i].w for i in ids if ranks[i] == r) for r in range(count)]
        gap = [self.gaps.get((band, r), COL_GAP) for r in range(count - 1)]
        width = sum(depth) + sum(gap) + 2 * MARGIN + sum(self.gutters)
        return int(math.ceil(width / 100.0) * 100)

    def breaks_rules(self) -> bool:
        """True when a drawn line breaks a wiring rule that a step-down must keep.

        An out flag within 8 px of a drawn line of another net, a main path lane
        within ``MAIN_GAP`` of another lane, or a main path line that an off-path
        line crosses twice within 40 px.
        """
        lines = self._line_parts()
        for f in self.out_flags:
            nets, b = self._nets(f.conns), f.box
            near = Box(b.x - 7.5, b.y - 7.5, b.w + 15, b.h + 15)
            for others, pts, _ in lines:
                if (
                    others
                    and not others & nets
                    and any(_clip(p, q, near) for p, q in itertools.pairwise(pts))
                ):
                    return True
        routed = [c for c in self.conns if c.mode == "route" or c.orth]
        lanes: list[tuple[_Conn, str, float, float, float]] = []
        for c in routed:
            pts = c.points[1 if c.q0 else 0 : -1 if c.q1 else None]
            for (xa, ya), (xb, yb) in itertools.pairwise(pts[1:-1]):
                if abs(xa - xb) < 0.01 and abs(ya - yb) > 0.5:
                    lanes.append((c, "v", xa, min(ya, yb), max(ya, yb)))
                elif abs(ya - yb) < 0.01 and abs(xa - xb) > 0.5:
                    lanes.append((c, "h", ya, min(xa, xb), max(xa, xb)))
        for (c, ka, pa, a0, a1), (d, kb, pb, b0, b1) in itertools.combinations(lanes, 2):
            near_main = self._on_main(c) or self._on_main(d)
            shared = min(a1, b1) - max(a0, b0)
            close = abs(pa - pb) < self.main_gap - 0.5
            if c is not d and ka == kb and near_main and shared > 8 and close:
                return True
        drawn = [c for c in self.conns if c.mode in ("same", "route") and c.path]
        for m in (c for c in drawn if self._on_main(c)):
            mine = sample_path(m.path, 12)
            for o in drawn:
                if o is m or self._on_main(o):
                    continue
                other = sample_path(o.path, 12)
                hits = [p for a, b in itertools.pairwise(other) for p in _crossings(mine, a, b)]
                ends = [e for e in (m.p0, m.p1) if e in (o.p0, o.p1)]
                hits = [p for p in hits if all(math.dist(p, e) > 8 for e in ends)]
                if any(math.dist(p, q) < 40 for p, q in itertools.combinations(hits, 2)):
                    return True
        return False

    def _warn_wrap(self) -> None:
        """Say once which bands flow top to bottom in a wide figure, and what keeps them wide."""
        advice = self.advice or self.carried
        if not advice and not self.turned:
            return
        parts = []
        for band, width in sorted(advice.items()):
            stage = self.stages[band]
            name = f"band {stage.tag or ''} ({stage.title})".strip() if stage else "the flow"
            parts.append(f"{name} holds on one line at width={width}")
        at = (
            f"{self.width:,.0f} px"
            if self.width
            else f"its natural width (up to {NATURAL:,.0f} px)"
        )
        if self.turned and not parts:
            warnings.warn(
                f"layout 'tables': drawn top to bottom: the flow does not fit left to right "
                f"in {at} without breaking a wiring rule",
                WrapWarning,
                stacklevel=5,
            )
            return
        if self.carried or self.turned:
            head = f"drawn top to bottom: the flow does not fit left to right in {at}. "
        else:
            head = (
                f"at {at} {'a band' if len(parts) == 1 else 'some bands'} "
                f"{'does' if len(parts) == 1 else 'do'} not fit left to right in rows, so "
                f"{'it is' if len(parts) == 1 else 'they are'} drawn top to bottom. "
            )
        warnings.warn(
            "layout 'tables': "
            + head
            + ". ".join(p[0].upper() + p[1:] for p in parts)
            + ". Splitting a stage into smaller stages also keeps it left to right",
            WrapWarning,
            stacklevel=5,
        )

    def _lines_of(
        self, band: int, ids: list[str], edges: list[tuple[str, str]]
    ) -> list[tuple[int, int]] | None:
        ranks = self._band_ranks(ids, edges)
        count = max(ranks.values(), default=-1) + 1
        depth = [
            max((self.items[i].w for i in ids if ranks[i] == r), default=0.0) for r in range(count)
        ]
        gap = [self.gaps.get((band, r), COL_GAP) for r in range(count)]
        nodes = [sum(self._node_count(i) for i in ids if ranks[i] == r) for r in range(count)]
        ends = self._line_ends(ids, ranks, count)
        cross = self._crossing(ids, ranks, count)
        return _cuts(depth, gap, self.avail, cross, nodes, ends, self.rule)

    def _line_ends(
        self, ids: list[str], ranks: dict[str, int], count: int
    ) -> list[tuple[float, float]]:
        """Per layer: room its flags need left of a line it starts and right of one it ends.

        The gutter already holds what reaches less than 8 px from the margin.
        """
        room_l, room_r = self.gutters[0] - 8, self.gutters[1] - 8
        out = []
        for r in range(count):
            at = [i for i in ids if ranks[i] == r]
            lead = max((self.lead_need.get(i, 0.0) for i in at), default=0.0)
            trail = max((self.trail_need.get(i, 0.0) for i in at), default=0.0)
            out.append((max(0.0, lead - room_l), max(0.0, trail - room_r)))
        return out

    def _node_count(self, item_id: str) -> int:
        plan = self.items[item_id].group
        return len(plan.members) if plan is not None else 1

    def _place_all(self) -> None:
        edges = self._item_edges()
        if self._decide_bands(edges):
            self._measure()
            self._items()
        self.routes = {}
        self.steps = {}
        self.line_tops: dict[tuple[int, int], float] = {}
        self.line_bottoms: dict[tuple[int, int], float] = {}
        self.rules: list[float] = []
        self.content_tops: list[float] = []
        top = self._chrome_height()
        bottom = top
        for b in range(len(self.stages)):
            named = self.stages[b] is not None
            rule = top if named else top - UNNAMED_RULE
            self.rules.append(rule)
            first = rule + CONTENT + self._heading_extra(b)
            first += self.lane_pitch * self.extra_runs.get((b, 0), 0)
            if not named:
                first = top + 32 + self.lane_pitch * self.extra_runs.get((b, 0), 0)
            self.content_tops.append(first)
            ids = self._band_ids(b)
            if self.tb(b):
                bottom = self._place_tb(b, ids, edges, first)
            else:
                bottom = self._place_lr(b, ids, edges, first)
            top = bottom + BAND_END
        self.content_bottom = bottom
        self.gline: dict[tuple[int, int], int] = {}
        for k, key in enumerate(sorted(self.line_tops)):
            self.gline[key] = k
        self._fit_width()

    def _flow_order(self, item_id: str) -> int:
        plan = self.groups.get(item_id)
        if plan is not None:
            return min(self.order[m] for m in plan.members)
        return self.order[item_id]

    def _place_lr(
        self, band: int, ids: list[str], edges: list[tuple[str, str]], top: float
    ) -> float:
        ranks = self._band_ranks(ids, edges)
        count = max(ranks.values(), default=-1) + 1
        gap = [self.gaps.get((band, r), COL_GAP) for r in range(count)]
        lines = self._lines_of(band, ids, edges) or [(0, count - 1)]
        ends = self._line_ends(ids, ranks, count)
        y = top
        bottom = top
        for li, (a, b) in enumerate(lines):
            if li:
                y = bottom + LINE_GAP + self.lane_pitch * self.extra_runs.get((band, li), 0)
            line_ids = [i for i in ids if a <= ranks[i] <= b]
            inside = set(line_ids)
            local = [(s, t) for s, t in edges if s in inside and t in inside]
            # An item that no line of this band touches would drift far from the rest in the
            # layered layout: it is stacked under the others instead
            linked = {i for e in local for i in e}
            loose = [i for i in line_ids if i not in linked] if linked else []
            nodes = [
                LayerNode(
                    i, self.items[i].w, self.items[i].h, ranks[i] - a, anchor=self.items[i].anchor
                )
                for i in line_ids
            ]
            extra = {k: gap[a + k - 1] - COL_GAP for k in range(1, b - a + 1)}
            indent = ends[a][0] if ends else 0.0
            lay = layered_layout(
                nodes,
                local,
                direction="LR",
                rank_gap=COL_GAP,
                node_gap=ITEM_GAP,
                origin=(self.left + indent, y),
                extra_gap=extra,
            )
            for i in line_ids:
                item, r = self.items[i], ranks[i] - a
                item.x = lay.starts[r]
                item.y = lay.boxes[i].y
                item.line, item.col = li, ranks[i]
                item.col_left, item.col_right = lay.starts[r], lay.starts[r] + lay.depths[r]
            routes = dict(lay.routes)
            rest = [i for i in line_ids if i not in loose]
            lift = min((self.items[i].y for i in rest), default=y) - y if loose else 0.0
            if lift > 0.5:  # the slot a loose item left at the top closes up
                for i in rest:
                    self.items[i].y -= lift
                routes = {k: tuple((px, py - lift) for px, py in v) for k, v in routes.items()}
            below = max((self.items[i].y + self.items[i].h for i in rest), default=y)
            for i in loose:
                item, r = self.items[i], ranks[i] - a
                item.x = lay.starts[min(r, len(lay.starts) - 1)]
                item.y = below + ITEM_GAP
                item.line, item.col = li, ranks[i]
                item.col_left, item.col_right = item.x, item.x + item.w
                below = item.y + item.h
            self.routes.update(routes)
            self.steps.update(lay.steps)
            self.line_tops[(band, li)] = y
            bottom = max((self.items[i].y + self.items[i].h for i in line_ids), default=y)
            self.line_bottoms[(band, li)] = bottom
        self._place_members(ids)
        return bottom

    def _place_tb(
        self, band: int, ids: list[str], edges: list[tuple[str, str]], top: float
    ) -> float:
        ranks = self._band_ranks(ids, edges)
        inside = set(ids)
        local = [(s, t) for s, t in edges if s in inside and t in inside]
        nodes = [LayerNode(i, self.items[i].w, self.items[i].h, ranks[i]) for i in ids]
        lay = layered_layout(nodes, local, direction="TB") if nodes else None
        layers = lay.layers if lay is not None else ()
        y, bottom, li = top, top, 0
        done = {j for j, it in self.items.items() if it.band < band}
        boxes, room = top, 0.0

        def span(i: str) -> float:
            left, right = self.pads.get(i, (0.0, 0.0))
            return left + self.items[i].w + right

        for layer in layers:
            rows: list[list[str]] = []
            for i in layer:  # a layer wider than the width breaks into rows
                width = sum(span(j) for j in [*rows[-1], i]) if rows else 0.0
                width += TB_GAP * len(rows[-1]) if rows else 0.0
                if rows and width <= self.avail:
                    rows[-1].append(i)
                else:
                    rows.append([i])
            for row in rows:
                if li:
                    gap = max(TB_LAYER, room + 24.0)  # a flag under a table fits in the gap
                    y = boxes + gap + self.lane_pitch * self.extra_runs.get((band, li), 0)
                y += self.flag_strips.get((band, li), 0.0)  # in flags above the tables
                total = sum(span(i) for i in row) + TB_GAP * (len(row) - 1)
                x = self.left + max(0.0, (self.avail - total) / 2)
                xs: list[float] = []
                for i in row:
                    x += self.pads.get(i, (0.0, 0.0))[0]
                    xs.append(x)
                    x += self.items[i].w + self.pads.get(i, (0.0, 0.0))[1] + TB_GAP
                xs = self._on_spine(row, xs, done)
                for col, (i, x) in enumerate(zip(row, xs, strict=True)):
                    item = self.items[i]
                    item.x, item.y = x, y
                    item.line, item.col = li, col
                    item.col_left, item.col_right = x, x + item.w
                done.update(row)
                self.line_tops[(band, li)] = y
                boxes = max(y + self.items[i].h for i in row)
                room = max(self.below.get(i, 0.0) for i in row)
                bottom = boxes + room
                self.line_bottoms[(band, li)] = bottom
                li += 1
        self._square_operations(ids)
        self._place_members(ids)
        return bottom

    def _square_operations(self, ids: list[str]) -> None:
        """Move an operation that stands alone in its row over the table it fills."""
        spine = self._spine()
        for i in ids:
            item = self.items[i]
            if i in spine or i not in self.nodes or not self.nodes[i].is_op:
                continue
            below = {self.item_of[e.target] for e in self.model.edges if e.source == i}
            below = {j for j in below if j in self.nodes and not self.nodes[j].is_op}
            if len(below) != 1:
                continue
            child = self.items[next(iter(below))]
            alone = all(
                o.y != item.y for o in self.items.values() if o.id != i and o.band == item.band
            )
            if not alone or child.y <= item.y:
                continue
            x = child.x + child.w / 2 - item.w / 2
            if self._fits([i], [x]):
                item.x = x
                item.col_left, item.col_right = x, x + item.w

    def _spine(self) -> dict[str, float]:
        """The column centre of each run of the main path that can share one column.

        A run grows while every item of it keeps its flags inside the figure. A run of
        one item is left where it is.
        """
        ids = [
            n for n in self.model.main_path
            if n in self.items and self.items[n].group is None and self.tb(self.items[n].band)
        ]  # fmt: skip
        runs: list[tuple[list[str], float, float]] = []
        for n in ids:
            item = self.items[n]
            left, right = self.pads.get(n, (0.0, 0.0))
            lo = self.left + left + item.w / 2
            hi = self.left + self.avail - right - item.w / 2
            if runs and max(runs[-1][1], lo) <= min(runs[-1][2], hi):
                run, rlo, rhi = runs[-1]
                runs[-1] = ([*run, n], max(rlo, lo), min(rhi, hi))
            else:
                runs.append(([n], lo, hi))
        out: dict[str, float] = {}
        for run, lo, _ in runs:
            if len(run) > 1:
                centre = lo  # as far left as the flags allow: it leaves room right of the column
                out.update(dict.fromkeys(run, centre))
        return out

    def _on_spine(self, row: list[str], xs: list[float], placed: set[str]) -> list[float]:
        """The x of each item of a row, moved so the main path runs straight.

        An item on the main path goes to the column of its run, the others of its row move
        with it. A table that one operation fills goes under that operation. The row stays
        inside the figure, or it stays where it was.
        """
        spine = self._spine()
        pad = self.pads
        for k, i in enumerate(row):
            if i in spine:
                at = spine[i] - self.items[i].w / 2
                for gap in (TB_GAP, WIRE_LANE + 4.0):
                    moved = list(xs)
                    moved[k] = at
                    for j in range(k + 1, len(row)):
                        prev = row[j - 1]
                        moved[j] = (moved[j - 1] + self.items[prev].w + pad.get(prev, (0, 0))[1]
                                    + gap + pad.get(row[j], (0, 0))[0])  # fmt: skip
                    for j in range(k - 1, -1, -1):
                        nxt, here = row[j + 1], row[j]
                        moved[j] = (moved[j + 1] - pad.get(nxt, (0, 0))[0] - gap
                                    - pad.get(here, (0, 0))[1] - self.items[here].w)  # fmt: skip
                    if self._fits(row, moved):
                        return moved
                return xs
        if len(row) == 1:
            under = self._under_operation(row[0], placed)
            if under is not None:
                moved = [under - self.items[row[0]].w / 2]
                return moved if self._fits(row, moved) else xs
            column = self._input_column(row[0])
            if column is not None and self._fits(row, [column]):
                return [column]
        return xs

    def _input_column(self, i: str) -> float | None:
        """The shared left edge of the input tables, which no edge feeds: one column."""
        fed = {self.item_of[e.target] for e in self.model.edges}
        inputs = [
            j for j, it in self.items.items()
            if j not in fed and j in self.nodes and not self.nodes[j].is_op and it.group is None
        ]  # fmt: skip
        if i not in inputs or len(inputs) < 2:
            return None
        span = max(
            self.pads.get(j, (0.0, 0.0))[0] + self.items[j].w + self.pads.get(j, (0.0, 0.0))[1]
            for j in inputs
        )
        return self.left + (self.avail - span) / 2 + self.pads.get(i, (0.0, 0.0))[0]

    def _fits(self, row: list[str], xs: list[float], wide: bool = False) -> bool:
        """Whether a row, with the flags beside its items, lies inside the figure.

        ``wide`` lets it reach the page margin, as the flags of the operations beside do.
        """
        right = (self.limit - MARGIN if wide else self.left + self.avail) + 0.5
        return all(
            self.left <= x - self.pads.get(i, (0.0, 0.0))[0]
            and x + self.items[i].w + self.pads.get(i, (0.0, 0.0))[1] <= right
            for i, x in zip(row, xs, strict=True)
        )  # fmt: skip

    def _under_operation(self, i: str, placed: set[str]) -> float | None:
        """The centre of the one operation that fills table ``i``, when it is placed."""
        if i not in self.nodes or self.nodes[i].is_op:
            return None
        into = {self.item_of[e.source] for e in self.model.edges
                if self.item_of[e.target] == i and self.item_of[e.source] in placed}  # fmt: skip
        if len(into) != 1:
            return None
        above = self.items[next(iter(into))]
        if above.id not in self.nodes or not self.nodes[above.id].is_op:
            return None
        return above.x + above.w / 2

    def _place_members(self, ids: list[str]) -> None:
        for i in ids:
            item = self.items[i]
            if item.group is None:
                self.pos[i] = (item.x, item.y)
                continue
            for m, (dx, dy) in item.group.places.items():
                self.pos[m] = (item.x + dx, item.y + dy)

    def _fit_width(self) -> None:
        room_r = self.gutters[1] - 8
        right = max(
            (i.x + i.w + max(0.0, self.trail_need.get(i.id, 0.0) - room_r)
             for i in self.items.values()),
            default=self.left,
        )  # fmt: skip
        self.content_right = right
        natural = right + self.gutters[1] + MARGIN
        if self.narrow:
            self.W = max(self.limit, natural)
            self.content_right = max(right, self.W - MARGIN - self.gutters[1])
        else:
            t = self.theme.type
            title, sub = self._title_lines()
            heads = [text_width(line, STEPS["title"], t.title, 600) for line in title]
            heads += [text_width(line, STEPS["subtitle"], t.title) for line in sub]
            heads.append(self._key_width())
            heads += [self._heading_end(b) - MARGIN for b in range(len(self.stages))]
            self.W = max(natural, min(self.limit, max(heads) + 2 * MARGIN))
        self.W = math.ceil(self.W)

    # ------------------------------------------------------------ chrome geometry

    def _title_lines(self) -> tuple[list[str], list[str]]:
        """Title and subtitle, wrapped at the target width. The figure is at least as wide."""
        t = self.theme.type
        room = self.limit - 2 * MARGIN
        title = wrap(self.model.title, room, STEPS["title"], t.title, 600)
        sub = wrap(self.model.subtitle or "", room, STEPS["subtitle"], t.title)
        return title, sub

    def _key_width(self) -> float:
        if not self.tracking:
            return 0.0
        t = self.theme.type
        size = STEPS["subtitle"]
        names = [text_width(self._track_name(k), size, t.title) + 24 for k in self.tracks]
        tail = text_width("Tracked. Everything else is dimmed.", size, t.title)
        return (TAG + 8 + 36) * len(self.tracks) + sum(names) + tail

    def _chrome_height(self) -> float:
        """Top of the first band rule: 108 with a track key, else 88, plus wrapped lines."""
        title, sub = self._title_lines()
        extra = 24.0 * (len(title) - 1) + 18.0 * max(len(sub) - 1, 0)
        if not sub:
            extra -= 20.0
        gaps = gap_block_height(self.model, self.limit - 2 * MARGIN)
        return (108.0 if self.tracking else 88.0) + extra + gaps

    # ------------------------------------------------------------ connections

    def _node_end(self, node_id: str, end: str, partner: str) -> _End:
        gid = self.group_of.get(node_id)
        if gid is not None:
            plan = self.groups[gid]
            shared = plan.shared_in if end == "in" else plan.shared_out
            if end in plan.sides and partner in shared:
                k = shared.index(partner) if not self.mark.junction else 0
                return _End("tip", gid, end, None, k)
        node = self.nodes[node_id]
        if node.is_op:
            return _End("pill", node_id, end)
        if self.tb(self.band_of[node_id]):
            return _End("top" if end == "in" else "bottom", node_id, end)
        return _End("side", node_id, end)

    def _across(self, end: _End) -> bool:
        plan = self.groups.get(end.owner) if end.kind == "tip" else None
        return plan is not None and plan.across

    def _enters_top(self, end: _End) -> bool:
        """True for an end that a line enters from above: a table top, a frame top rule."""
        return end.kind == "top" or self._across(end)

    def _leaves_bottom(self, end: _End) -> bool:
        """True for an end that a line leaves downward: a table bottom, a frame bottom rule."""
        return end.kind == "bottom" or self._across(end)

    def _row_drawn(self, row_id: str | None) -> bool:
        if row_id is None:
            return False
        node = self.nodes.get(row_id.rpartition("#")[0])
        if node is None or node.is_op:
            return False
        return f"in:{row_id}" in self.geo[node.id].ports

    def _connections(self) -> list[_Conn]:
        model = self.model
        quiet: dict[tuple[Any, ...], _Conn] = {}
        for e in model.edges:
            s_end = self._node_end(e.source, "out", e.target)
            t_end = self._node_end(e.target, "in", e.source)
            key = (s_end.key, t_end.key)
            conn = quiet.get(key)
            if conn is None:
                conn = _Conn(s_end, t_end, self.item_of[e.source], self.item_of[e.target])
                conn.port = e.port
                quiet[key] = conn
            elif conn.port != e.port:
                conn.port = None
            conn.edges.append(e.key)
        tracked: dict[tuple[Any, ...], _Conn] = {}
        self.spine_rows: list[tuple[int, str, str, str]] = []  # track, member, row, end
        for ti, track in enumerate(self.tracks):
            for link_id in track.links:
                link = model.link(link_id)
                edge = model.edge(link.edge)
                s_end = self._node_end(edge.source, "out", edge.target)
                t_end = self._node_end(edge.target, "in", edge.source)
                spine = self.mark.junction  # a frame has no spine: the line ends at the rule
                if self._row_drawn(link.source):
                    if s_end.kind != "tip":
                        s_end = _End("row", edge.source, "out", link.source)
                    elif spine:
                        self.spine_rows.append((ti, edge.source, link.source, "out"))
                if self._row_drawn(link.target):
                    if t_end.kind != "tip":
                        t_end = _End("row", edge.target, "in", link.target)
                    elif spine:
                        self.spine_rows.append((ti, edge.target, str(link.target), "in"))
                at = (ti, s_end.key, t_end.key)
                conn = tracked.get(at)
                if conn is None:
                    conn = _Conn(s_end, t_end, self.item_of[edge.source], self.item_of[edge.target])
                    conn.track = ti
                    tracked[at] = conn
                conn.links.append(link.id)
                if edge.key not in conn.edges:
                    conn.edges.append(edge.key)
        self.spine_rows = list(dict.fromkeys(self.spine_rows))
        ridden = {c.pair for c in tracked.values()}
        conns = [c for c in quiet.values() if c.pair not in ridden]
        conns += list(tracked.values())
        for c in conns:
            c.mode = self._mode(c)
            a, b = self.items[c.src_item], self.items[c.dst_item]
            skip = self.gline[(b.band, b.line)] - self.gline[(a.band, a.line)]
            c.bypass = c.mode == "route" and skip >= 2
            member = c.dst.kind in ("pill", "side") and c.dst.owner in self.group_of
            c.orth = c.mode == "same" and member
        return conns

    def _mode(self, c: _Conn) -> str:
        """How a line is drawn. The layout decides, the same in every theme.

        A wire that leaves its band is a pair of flags, and one that would run
        past a whole line of its band. A wire between two adjacent lines of one
        band is always drawn: it never becomes a flag for want of a lane.
        """
        a, b = self.items[c.src_item], self.items[c.dst_item]
        if a.band != b.band:
            if self.net_labels or c.ident in self.forced:
                return "flag"
            if abs(a.band - b.band) >= 2:
                return "stub"
        ga, gb = self.gline[(a.band, a.line)], self.gline[(b.band, b.line)]
        if gb - ga >= 2 and a.band == b.band and self._on_main(c):
            return "route"  # the main path is drawn inside its band: beside the lines it passes
        if gb - ga >= 2 or gb < ga:
            return "flag"  # the wire would run past a whole line, or back up
        if gb == ga:
            if not self.tb(a.band) and b.col > a.col:
                return "same"
            return "flag"  # design: open. A wire back inside one line is a pair of flags
        return "route"

    def _on_main(self, c: _Conn) -> bool:
        """True when the line carries an edge of the spec's ``main_path``."""
        path = list(getattr(self.model.spec, "main_path", None) or [])
        pairs = set(itertools.pairwise(path))
        return any((self.model.edge(e).source, self.model.edge(e).target) in pairs for e in c.edges)

    def _top_stub(self, c: _Conn) -> bool:
        """A skip-band stub enters a table from the top. A pill or a tip takes an in flag."""
        return c.dst.kind in ("side", "top")

    def _stubs(self) -> list[tuple[str, str]]:
        """Source item and stub text of every skip-band edge into a table, per node pair."""
        out: list[tuple[str, str]] = []
        group_of = self.group_of
        for e in self.model.edges:
            a = self.band_of[e.source]
            b = self.band_of[e.target]
            if abs(a - b) < 2:
                continue
            src = group_of.get(e.source, e.source)
            text = self._stub_text(e.port, e.target)
            if (src, text) not in out:
                out.append((src, text))
        return out

    def _stub_texts(self, item_id: str) -> list[str]:
        if self.net_labels:
            return []
        return [text for src, text in self._stubs() if src == item_id]

    def _band_tag(self, band: int) -> str:
        stage = self.stages[band]
        if stage is None:
            return ""
        return stage.tag or stage.title

    def _stub_text(self, port: str | None, target: str) -> str:
        label = self._label(target, "in", None)
        text = f"→ {label} ({self._band_tag(self.band_of[target])})"
        return f"{port} {text}" if port and self.full else text

    def _label(self, node_id: str, end: str, partner: str | None) -> str:
        gid = self.group_of.get(node_id)
        if gid is not None and partner is not None:
            plan = self.groups[gid]
            shared = plan.shared_in if end == "in" else plan.shared_out
            if partner in shared and end in plan.sides:
                return plan.view.title
        return self.nodes[node_id].short

    # ------------------------------------------------------------ ports and lanes

    def _base(self, end: _End) -> Point:
        if end.kind == "tip":
            item = self.items[end.owner]
            return (
                self.mark.in_point(item, end.k)
                if end.end == "in"
                else self.mark.out_point(item, end.k)
            )
        x, y = self.pos[end.owner]
        node = self.nodes.get(end.owner)
        if node is not None and node.is_op and end.kind in ("top", "bottom"):
            geo = self.geo[end.owner]
            return (x + geo.w / 2, y if end.kind == "top" else y + geo.h)
        port = self.geo[end.owner].ports[f"{end.end}:{end.row or end.owner}"]
        return (x + port.x, y + port.y)

    def _plan_lines(self) -> None:
        self.room_changed = False
        self.strip_need: dict[tuple[int, int], float] = {}
        for _ in range(3):  # lines between bands that find no lane become flags
            self.conns = self._connections()
            self._square_ends()
            self._tags_rows()
            self.out_flags, self.in_flags, self.labels = [], [], []
            self.buses: dict[tuple[Any, ...], tuple[float, float, float, Point]] = {}
            self.pending: list[tuple[_Conn, str, str, tuple[Any, str]]] = []
            self.label_key: dict[str, tuple[Any, str]] = {}  # edges of a name to its end and name
            self.connectors = {}
            self.need: dict[str, int] = {}
            ends: dict[tuple[Any, ...], list[tuple[str, _Conn]]] = {}
            for c in self.conns:
                if c.mode == "stub":
                    c.p0, c.p1 = self._base(c.src), self._base(c.dst)
                    if not self._top_stub(c):  # its name is an in flag at the pill or tip
                        ends.setdefault(c.dst.key, []).append(("in", c))
                    continue
                ends.setdefault(c.src.key, []).append(("out", c))
                ends.setdefault(c.dst.key, []).append(("in", c))
            for key in sorted(ends, key=_key_order):
                self._spread(key, ends[key])
            routed = [c for c in self.conns if c.mode == "route" or c.orth]
            self._lanes(routed)
            if not self._overflow():
                break
        self._settle_flags()
        for c in self.conns:
            if c.mode == "same":
                self._same_path(c)
            elif c.mode == "route":
                self._route_path(c)
        self._clear_corners()
        self._apart()
        self._place_names()

    def _clear_corners(self) -> None:
        if self.narrow:
            return
        """Keep a wire that rises into its port from crossing another wire at a corner.

        A line inside a band rises at some x and runs right into its port. A drop of
        another net that spans that port height and turns near it would leave two
        runs on one height and a crossing at its corner. The rise moves right of the
        drop, so the crossing falls on the straight run of the other wire.
        """
        drops = [
            (d, a[0], min(a[1], b[1]), max(a[1], b[1]))
            for d in self.conns
            if d.mode == "route"
            for a, b in itertools.pairwise(d.points)
            if abs(a[0] - b[0]) < 0.5 and abs(a[1] - b[1]) > 1
        ]
        for c in self.conns:
            if c.mode != "same" or c.orth or len(c.points) < 4:
                continue
            pts = list(c.points)
            a, b, p = pts[-3], pts[-2], pts[-1]
            if abs(a[0] - b[0]) > 0.5 or abs(b[1] - p[1]) > 0.5:
                continue
            for d, x, lo, hi in drops:
                if set(d.edges) & set(c.edges) or not b[0] - 1 < x < p[0] - 1:
                    continue
                if not (lo - 1 <= p[1] <= hi + 1 and min(p[1] - lo, hi - p[1]) < 3 * CORNER):
                    continue
                moved = x + self.lane_pitch
                if moved + 2 * CORNER < p[0] and moved > pts[-4][0]:
                    pts[-3], pts[-2] = (moved, a[1]), (moved, b[1])
                    c.points = pts
                    c.path = _curve(pts)
                    break

    def _square_ends(self) -> None:
        """A drawn line leaves an operation by its bottom centre and enters one by its top.

        Only in a band that flows top to bottom, and only between two different bands,
        so that an operation and the table it fills share one x.
        """
        self.squared: set[str] = set()
        outs: dict[str, list[_Conn]] = {}
        ins: dict[str, list[_Conn]] = {}
        for c in self.conns:
            outs.setdefault(c.src.owner, []).append(c)
            ins.setdefault(c.dst.owner, []).append(c)
        for c in self.conns:
            if c.mode != "route":
                continue
            a, b = self.items[c.src_item], self.items[c.dst_item]
            if a.line >= b.line and a.band == b.band:
                continue
            if a.group is not None or b.group is not None:
                continue
            src_op = c.src.kind == "pill" and c.src.end == "out" and self.tb(a.band)
            dst_op = c.dst.kind == "pill" and c.dst.end == "in" and self.tb(b.band)
            if (
                src_op
                and c.dst.kind in ("top", "pill")
                and all(d.mode == "route" for d in outs[c.src.owner])
            ):
                c.src = _End("bottom", c.src.owner, "out")
            if dst_op and c.src.kind in ("bottom", "pill") and len(ins[c.dst.owner]) <= 2:
                c.dst = _End("top", c.dst.owner, "in")
                self.squared.add(c.dst.owner)

    def _tags_rows(self) -> None:
        """Rows with a track tag right of them: branch points and joins."""
        self.tag_rows: dict[str, int] = {}
        for k in range(len(self.tracks)):
            outs: dict[str, set[tuple[Any, ...]]] = {}
            ins: dict[str, set[tuple[Any, ...]]] = {}
            for c in self.conns:
                if c.track != k:
                    continue
                if c.src.kind == "row" and c.src.row:
                    outs.setdefault(c.src.row, set()).add(c.dst.key)
                if c.dst.kind == "row" and c.dst.row:
                    ins.setdefault(c.dst.row, set()).add(c.src.key)
            for row in sorted(set(outs) | set(ins), key=self._row_order):
                if len(outs.get(row, ())) > 1 or len(ins.get(row, ())) > 1:
                    self.tag_rows.setdefault(row, k)

    def _order(self, which: str, c: _Conn, flat: bool) -> tuple[float, float, float]:
        """Lines into one port in an order without crossings."""
        other = self._base(c.dst if which == "out" else c.src)
        if flat:
            return (0.0, other[0], 0.0)
        if c.mode == "route" or (c.orth and which == "in"):
            return (-1.0, -other[0], 0.0) if which == "in" else (1.0, -other[0], 0.0)
        virtual = self._virtual(c)  # exits in the order of the height they go to next
        if virtual:
            return (0.0, virtual[0 if which == "out" else -1][1], other[0])
        return (0.0, other[1], other[0])

    def _spread(self, key: tuple[Any, ...], ends: list[tuple[str, _Conn]]) -> None:
        """Give every line at one end its own point, and stack the flags of that end."""
        kind, owner, end = key[0], key[1], key[2]
        which0, c0 = ends[0]
        here = c0.src if which0 == "out" else c0.dst
        bx, by = self._base(here)
        flat = kind in ("top", "bottom") or self._across(here)
        junction = kind == "tip" and self.mark.junction
        wires = [(w, c) for w, c in ends if c.mode not in ("flag", "stub")]
        wires.sort(key=lambda e: self._order(e[0], e[1], flat))
        flagged = [c for _, c in ends if c.mode in ("flag", "stub")]
        if flat:
            top = end == "in" and self._enters_top(here)  # in flags sit above, left of the lines
            first = len(flagged) if top else 0
            n = len(wires) + first
            xs = [bx + ((k - (n - 1) / 2) * PITCH if n > 1 else 0.0) for k in range(n)]
            for k, (which, c) in enumerate(wires):
                self._set_end(which, c, (xs[first + k], by))
            if flagged and top and self._top_room(flagged, min(xs)):
                self._top_flags(here, flagged, xs[:first])
            elif flagged:
                self._side_flags(here, flagged)
            self._flat_labels(wires)
            return
        entries: list[tuple[str, str, Any]] = []  # kind, which, conn or conns
        for which, c in wires:
            entries.append(("wire", which, c))
        above = 0
        while above < len(entries) and self._above(entries[above], by):
            above += 1
        if flagged and end == "out":  # the out flag sits between same-line and routed lines
            at = next(
                (k for k, e in enumerate(entries) if e[0] == "wire" and e[2].mode == "route"),
                len(entries),
            )
            if kind == "pill" and self.facts[owner].lines and not self._rising(wires, by):
                at = 0  # above the lines, so it stays at the pill end and off its step text
            flags = [("flag", "out", group) for group in self._out_groups(flagged)]
            entries = [*entries[:at], *flags, *entries[at:]]
            above += len(flags) if at < above else 0
        elif flagged:
            for c in sorted(flagged, key=self._source_order):
                entries.append(("flag", "in", [c]))
        if self._phantom(here):  # the brace connector meets this member at its port line
            place = self._member_place(here)  # lines pass the ends of the spine, not cross it
            above = len(entries) if place == "first" else 0 if place == "last" else above
            entries = [*entries[:above], ("phantom", end, None), *entries[above:]]
        offsets = self._offsets(key, entries)
        plain = all(w == "wire" and not self._prints_port(obj) for w, _, obj in entries)
        if kind in ("pill", "side") and len(entries) > 1 and plain and not self.narrow:
            # the line that comes level with the port, or of the main path, enters it straight
            level = [
                (abs(self._base(obj.src if which == "in" else obj.dst)[1] - by), k)
                for k, (w, which, obj) in enumerate(entries)
                if w == "wire" and obj.mode == "same"
            ]
            main = [
                k for k, (w, _, obj) in enumerate(entries) if w == "wire" and self._on_main(obj)
            ]
            pick = (
                main[0] if main else min(level)[1] if level and min(level)[0] <= 2 * PITCH else None
            )
            if pick is not None:
                offsets = [o - offsets[pick] for o in offsets]
        reach = max((abs(o) for o in offsets), default=0.0)
        if kind in ("pill", "side"):  # the end holds every point 3 px inside its half height
            need = 4 + max(0, math.ceil((2 * (reach + 3) - 28 - 0.01) / PITCH))
            self.need[owner] = max(self.need.get(owner, 0), need)
        row = kind == "row"
        r = self._radius(owner) if kind == "pill" else 0.0
        side = -1.0 if end == "in" else 1.0
        bus = end == "in" and kind in ("pill", "side") and not self._phantom(here)
        bus = bus and self._heads(entries) >= BUS_HEADS
        for (what, which, obj), off in zip(entries, offsets, strict=True):
            y = by if junction else by + off
            x = bx
            if r and not junction:
                x += -side * (r - math.sqrt(max(0.0, r * r - off * off)))
            if row and (len(entries) > 1 or self._tagged(here)):
                x = bx + side * FAN
            if bus:  # every line ends on the bus, in its own place
                x = bx - BUS
            point = (x, y)
            if what == "wire":
                self._set_end(which, obj, point)
                if self._tagged(here):
                    obj.sx = max(obj.sx, bx + TAG_X + TAG + 6)
                if row and point != (bx, by):
                    if which == "out":
                        obj.q0 = (bx, by)
                    else:
                        obj.q1 = (bx, by)
            elif what == "flag":
                self._flag(which, obj, point, here, entries)
            elif what == "phantom":  # the brace connector takes its place among the lines
                self.connectors[(owner, end)] = point
        if bus:
            ys = [by + off for off in offsets]
            self.buses[key] = (bx - BUS, min(ys), max(ys), (bx, by))
            for f in self.in_flags:
                if f.end == key:
                    f.head = False
        self._port_labels(entries, offsets, bx, here)

    @staticmethod
    def _heads(entries: list[tuple[str, str, Any]]) -> int:
        """Arrowheads that would meet an end: its quiet lines and in flags. None with a track."""
        conns = [obj if what == "wire" else obj[0] for what, _, obj in entries if what != "phantom"]
        if any(c.track is not None for c in conns):
            return 0
        return len(conns)

    def _rising(self, wires: list[tuple[str, _Conn]], by: float) -> bool:
        """True when a line leaving an end goes up next: an out flag above it would sit on it."""
        for which, c in wires:
            if which != "out":
                continue
            if c.mode == "route":
                continue  # it drops in the gap
            nxt = (self._virtual(c) or [self._base(c.dst)])[0][1]
            if nxt < by - 0.5:
                return True
        return False

    def _set_end(self, which: str, c: _Conn, point: Point) -> None:
        if which == "out":
            c.p0 = point
        else:
            c.p1 = point

    def _above(self, entry: tuple[str, str, Any], y: float) -> bool:
        what, which, c = entry
        if what != "wire":
            return False
        other = self._base(c.dst if which == "out" else c.src)
        return (c.mode == "route" and which == "in") or other[1] < y

    def _phantom(self, end: _End) -> bool:
        """True when the end is a member port that a brace connector also meets."""
        gid = self.group_of.get(end.owner)
        if gid is None or end.kind not in ("pill", "side"):
            return False
        return self.mark.connectors(self.groups[gid], end.end)

    def _member_place(self, end: _End) -> str:
        """``first`` or ``last`` for the member at an end of the brace spine, else ``middle``.

        Lines of the first member pass above the spine and those of the last
        member below it, so they never cross it (critic C3, items 2 and 12).
        """
        members = self.groups[self.group_of[end.owner]].members
        if end.owner == members[0]:
            return "first"
        return "last" if end.owner == members[-1] else "middle"

    def _tagged(self, end: _End) -> bool:
        return end.kind == "row" and end.end == "out" and end.row in self.tag_rows

    def _offsets(self, key: tuple[Any, ...], entries: list[tuple[str, str, Any]]) -> list[float]:
        """Offsets of the entries along the end, 6 px apart, centred on the port.

        A line that prints a new port name takes 18 px above it. The connector of
        a brace stays on the port line. Lines at a tagged row pass the tag.
        """
        here_kind, end = key[0], key[2]
        if not entries:
            return []
        if here_kind == "row" and end == "out" and key[3] in self.tag_rows:
            m = len(entries)
            upper = m // 2
            return [-TAG_CLEAR - PITCH * (upper - 1 - i) for i in range(upper)] + [
                TAG_CLEAR + PITCH * i for i in range(m - upper)
            ]
        out = [0.0]
        names: set[str] = set()
        below = False  # the line before prints its name under it
        for k, (what, which, obj) in enumerate(entries):
            label = what == "wire" and which == "out" and self._prints_port(obj)
            label = label and (key, obj.port) not in self.relocate  # it sits along its line
            new = bool(label and obj.port and obj.port not in names)
            if new:
                names.add(obj.port)
            if k == 0:
                below = False
                continue
            pitch = LABEL_PITCH if below else PITCH
            below = False
            if end == "out" and "flag" in (what, entries[k - 1][0]):
                pitch = max(pitch, FLAG_H / 2 + FLAG_END + 1)  # no out flag on a drawn wire
            if new and entries[k - 1][0] == "phantom":
                below = True  # the brace connector is above: the name goes under the line
            elif new and entries[k - 1][0] == "flag":
                pitch = FLAG_H / 2 + LABEL_PITCH - 2  # the name sits between flag and line
            elif new:
                pitch = LABEL_PITCH
            out.append(out[-1] + pitch)
        shift = (out[0] + out[-1]) / 2  # a brace connector is centred with the lines
        return [o - shift for o in out]

    def _radius(self, node_id: str) -> float:
        port = self.geo[node_id].ports.get(f"in:{node_id}")
        return port.y if port is not None else 14.0

    def _source_order(self, c: _Conn) -> tuple[int, float, int]:
        a = self.items[c.src_item]
        return (self.gline.get((a.band, a.line), 0), self._base(c.src)[1], self.order.get(
            c.src.owner, 0))  # fmt: skip

    def _prints_port(self, c: _Conn) -> bool:
        if not (self.full and c.track is None and c.port is not None and c.mode != "flag"):
            return False
        return not self._repeats(c.port, c.src)

    def _repeats(self, port: str, end: _End) -> bool:
        """True when a port name only repeats the short label of its source (critic C3)."""
        if end.kind == "tip":
            label = self.groups[end.owner].view.title
        else:
            label = self.nodes[end.owner].short

        def norm(text: str) -> str:
            return " ".join(text.replace("_", " ").casefold().split())

        return norm(port) == norm(label)

    def _port_labels(
        self, entries: list[tuple[str, str, Any]], offsets: list[float], bx: float, here: _End
    ) -> None:
        """One port name per name at an out end, 5 px above its first line."""
        seen: set[str] = set()
        ends: list[float] = []
        for k, ((what, which, c), _off) in enumerate(zip(entries, offsets, strict=True)):
            if what != "wire" or which != "out" or not self._prints_port(c) or not c.port:
                continue
            if c.port in seen:
                continue
            seen.add(c.port)
            edges = " ".join(c.edges)
            self.label_key[edges] = (here.key, c.port)
            if (here.key, c.port) in self.relocate:  # crowded at the exit: along its line
                self.pending.append((c, c.port, edges, (here.key, c.port)))
                c.label = True
                continue
            x0, y0 = c.p0
            below = self._leaves_bottom(c.src) or (k > 0 and entries[k - 1][0] == "phantom")
            x0 = max(x0, bx)  # a name never sits on the pill end
            if below and here.kind == "pill" and not self._leaves_bottom(c.src):
                nx, ny = self.pos[here.owner]
                text_top = ny + 2 * self._radius(here.owner) + 4
                if y0 + 14 + 3 > text_top:  # under the line is the step text: pass it
                    x0 = max(x0, nx + self.geo[here.owner].w)
            self.labels.append((x0 + 6, y0 + 14 if below else y0 - 5, c.port, edges))
            ends.append(x0 + 6 + self.caption_w(c.port))
            c.label = True
        right = max(ends, default=-math.inf)
        for what, which, c in entries:
            if what == "wire" and which == "out" and right > -math.inf:
                c.sx = max(c.sx, right + 8)

    def _flat_labels(self, wires: list[tuple[str, _Conn]]) -> None:
        """Port names under an end that lines leave downward: one line, right of the lines."""
        named = [c for which, c in wires if which == "out" and self._prints_port(c) and c.port]
        if not named:
            return
        names = list(dict.fromkeys(c.port for c in named if c.port))
        edges = " ".join(e for c in named for e in c.edges)
        key = (named[0].src.key, " · ".join(names))
        self.label_key[edges] = key
        if key in self.relocate:  # crowded under the end: along the line
            self.pending.append((named[0], key[1], edges, key))
            for c in named:
                c.label = True
            return
        x = max(c.p0[0] for which, c in wires if which == "out") + 6
        y = named[0].p0[1] + 14
        self.labels.append((x, y, " · ".join(names), edges))
        for c in named:
            c.label = True

    def _name_nets(self, key: tuple[Any, str]) -> frozenset[str]:
        """The edges of the lines and out flags that carry a port name from one end."""
        end, name = key
        ports = set(name.split(" · "))
        out = {e for c in self.conns if c.src.key == end and c.port in ports for e in c.edges}
        for f in self.out_flags:
            if f.end == end:
                out |= {e for c in f.conns if c.port in ports for e in c.edges}
        return frozenset(out)

    def _place_names(self) -> None:
        """Place the port names that their exit leaves crowded (critic C5, S2 and item 2).

        A name sits where its own line is the only one within 10 px: the first
        such place from the source, else from the target end. A line that
        carries the same name from the same end is its own. A name that finds
        no such place is not printed.
        """
        self.moved_names: set[str] = set()
        if not self.pending:
            return
        lines = self._line_parts()
        boxes = [b for n in self.nodes for b in self._node_boxes(n)]
        boxes += [f.box for f in [*self.in_flags, *self.out_flags]]
        boxes += [self._text_box(x, y, n) for x, y, n, _ in self.labels]
        for band, stage in enumerate(self.stages):
            if stage is not None:
                rule = self.rules[band]
                boxes.append(Box(MARGIN, rule + 6, self._heading_end(band) - MARGIN, 20))
        for c, name, edges, key in self.pending:
            spot = self._spot(c, name, self._name_nets(key), lines, boxes)
            if spot is None:
                continue  # design: open. No place on its line is clear: it is not printed
            self.labels.append((spot[0], spot[1], name, edges))
            self.moved_names.add(edges)
            boxes.append(self._text_box(spot[0], spot[1], name))

    def _spot(
        self, c: _Conn, name: str, own: frozenset[str], lines: list[_Part], boxes: list[Box]
    ) -> Point | None:
        """The first place along a line where its name is clear, from either end."""
        path = _dense(sample_path(c.path, 12)) if c.path else []
        if len(path) < 2:
            return None
        w = self.caption_w(name)
        foreign = [part for part in lines if not part[0] & own]
        mine = [part for part in lines if part[0] & own]
        half = len(path) // 2
        for i in [*range(half), *range(len(path) - 1, half - 1, -1)]:
            (xa, ya), (xb, yb) = path[i : i + 2] if i + 1 < len(path) else path[i - 1 : i + 1]
            x, y = path[i]
            if abs(xb - xa) >= abs(yb - ya):  # along the line: above it, then under it
                left = x + 4 if xb >= xa else x - 4 - w
                places = [(left, y - 5), (left, y + 14)]
            else:  # beside the line: right of it, then left of it
                places = [(x + 6, y + 4), (x - 6 - w, y + 4)]
            for spot in places:
                if self._name_free(self._text_box(*spot, name), foreign, mine, boxes):
                    return spot
        return None

    def _name_free(
        self, box: Box, foreign: list[_Part], mine: list[_Part], boxes: list[Box]
    ) -> bool:
        """True when a name box keeps 10 px from other lines and touches nothing."""
        if box.x < MARGIN or box.x2 > self.W - MARGIN:
            return False
        if any(box.y - 2 < r < box.y2 + 2 for r in self.rules):
            return False
        if any(_overlap(box, b, 2.0) > 0 for b in boxes):
            return False
        if any(_strike(pts, box, 0.0) for _, pts, _ in mine):
            return False
        return _clearance(box, foreign) >= NAME_CLEAR + 0.5

    # ------------------------------------------------------------ flags

    def _flag_name(self, conns: list[_Conn], kind: str) -> str:
        """The name of a flag: the source, its band when the partner is in another band,
        and its port when the source has more than one outgoing port (critic C3, N8)."""
        c = conns[0]
        edge = self.model.edge(c.edges[0])
        name = self._label(edge.source, "out", edge.target)
        a, b = self.items[c.src_item], self.items[c.dst_item]
        if kind == "in" and a.band != b.band:
            tag = self._band_tag(a.band)
            name = f"{name} ({tag})" if tag else name
        port = self._flag_port(conns)
        return f"{name} · {port}" if port else name

    def _flag_port(self, conns: list[_Conn]) -> str:
        """The port a flag names: only when its source has more than one outgoing port."""
        end = conns[0].src
        if end.kind == "tip" or len(self.out_ports.get(end.owner, ())) < 2:
            return ""
        ports = dict.fromkeys(self.model.edge(e).port for c in conns for e in c.edges)
        return ", ".join(p for p in ports if p and not self._repeats(p, end))

    def _out_groups(self, conns: list[_Conn]) -> list[list[_Conn]]:
        """Flagged lines of one out end: one out flag per track and per named port."""
        groups: dict[tuple[int, str], list[_Conn]] = {}
        for c in conns:
            key = (-1 if c.track is None else c.track, self._flag_port([c]))
            groups.setdefault(key, []).append(c)
        return [groups[k] for k in sorted(groups)]

    def _flag_lines(self, name: str) -> tuple[str, ...]:
        """A flag never wraps. It grows (critic C3, N8).

        Only a name wider than half the figure breaks into lines, so that no
        flag leaves the canvas (design: open).
        """
        room = (self.limit - 2 * MARGIN) / 2 - 16
        if self.caption_w(name) <= room:
            return (name,)
        return tuple(wrap(name, room, STEPS["caption"], self.theme.type.name)) or (name,)

    def _flag_w(self, name: str) -> float:
        return max(self.caption_w(line) for line in self._flag_lines(name)) + 16

    def _flag(
        self,
        kind: str,
        conns: list[_Conn],
        point: Point,
        here: _End,
        entries: list[tuple[str, str, Any]],
    ) -> None:
        """Make one flag of an end. In flags of one end stack 14 px apart."""
        name = self._flag_name(conns, kind)
        w = self._flag_w(name)
        alone = len(entries) == 1
        bx, by = self._base(here)
        dot = (bx, by) if here.kind == "row" else None
        tracked = conns[0].track is not None
        if kind == "out":
            for c in conns:
                c.p0 = point
                c.q0 = dot if dot != point else None
            if alone and here.kind != "row":
                flag = _Flag("out", name, bx + 2, by, w, conns, here.key, None, False)
                if self.fixed and bx + 2 + w > self.limit - MARGIN:  # no room: under the item
                    item = self.items[self.item_of.get(here.owner, here.owner)]
                    flag.x = item.x + item.w - w
                    flag.y = item.y + item.h + 4 + FLAG_H / 2
                    flag.touch = (flag.x, flag.y)
            else:
                y = point[1]
                x = bx + CONNECT
                if self._tagged(here):  # the track tag sits right of the row: pass it
                    x = bx + TAG_X + TAG + 6
                if here.kind == "pill":  # below the pill end the step text starts: pass it
                    nx, ny = self.pos[here.owner]
                    core = 2 * self._radius(here.owner)
                    if y + FLAG_H / 2 + 2 > ny + core:  # it would touch the text: go past it
                        x = max(x, nx + self.geo[here.owner].w + 8)
                flag = _Flag("out", name, x, y, w, conns, here.key, point, False, dot=dot)
                for what, _, obj in entries:  # a same-line line that bends to it passes the flag
                    if what != "wire" or obj.mode != "same":
                        continue
                    other = self._base(obj.dst)
                    down = obj.p0[1] < y and other[1] > obj.p0[1]
                    up = obj.p0[1] > y and other[1] < obj.p0[1]  # critic C5, S7
                    if down or up:
                        obj.sx = max(obj.sx, x + w + 8)
            flag.lines = self._flag_lines(name)
            self.out_flags.append(flag)
            return
        for c in conns:
            c.p1 = point
            c.q1 = dot if dot != point else None
        head = not (here.kind == "tip" and self.mark.junction) and not tracked
        alone = alone and here.owner not in self.squared  # a drawn wire at the top: keep the fan
        if alone and here.kind not in ("row",) and not self._brace_in(here):
            flag = _Flag("in", name, bx - 2 - w, by, w, conns, here.key, None, head)
        else:
            flag = _Flag("in", name, 0.0, point[1], w, conns, here.key, point, head, dot=dot)
        flag.lines = self._flag_lines(name)
        self.in_flags.append(flag)

    def _ys(self, entries: list[tuple[str, str, Any]], by: float) -> list[float]:
        out = []
        for what, which, obj in entries:
            if what == "wire":
                out.append((obj.p0 if which == "out" else obj.p1)[1])
            else:
                out.append(by)
        return out

    def _brace_in(self, end: _End) -> bool:
        """True for a member end whose in flags sit outside the mark: left of a brace
        spine, or outside the frame, which always surrounds its members."""
        gid = self.group_of.get(end.owner)
        if gid is None or end.kind == "tip":
            return False
        return not self.mark.junction or "in" in self.groups[gid].sides

    def _top_room(self, conns: list[_Conn], x: float) -> bool:
        """True when the in flags of a top port fit left of its lines, inside the margin."""
        widest = max(self._flag_w(self._flag_name([c], "in")) for c in conns)
        return x - CORNER - widest >= MARGIN + 8

    def _top_flags(self, here: _End, conns: list[_Conn], xs: list[float]) -> None:
        """In flags of an end that takes its lines at the top (critic C3, N3).

        Each flag sits in the strip above the table, left of the lines into the
        port, and a short line drops from it into the port. The first flag sits
        lowest. Each further flag sits 14 px higher and drops further right.
        """
        by = self._base(here)[1]
        right = min(xs) - CORNER
        flags = sorted(conns, key=self._source_order)
        for k, c in enumerate(flags):
            name = self._flag_name([c], "in")
            w = self._flag_w(name)
            c.p1 = (xs[k], by)
            y = by - CONNECT - FLAG_H / 2 - FLAG_H * k
            head = c.track is None
            f = _Flag("in", name, right - w, y, w, [c], here.key, (xs[k], by), head, down=True)
            f.lines = self._flag_lines(name)
            self.in_flags.append(f)
        item = self.items[self.item_of.get(here.owner, here.owner)]
        need = ceil4(CONNECT + FLAG_H / 2 + FLAG_H * (len(flags) - 1) + FLAG_H / 2 + 4)
        key = (item.band, item.line)
        self.strip_need[key] = max(self.strip_need.get(key, 0.0), need)

    def _side_flags(self, here: _End, conns: list[_Conn]) -> None:
        """Flags beside a node that flows top to bottom, at its header, without a line.

        A flag that has no room beside the node goes under it (design: open).
        """
        item = self.items[self.item_of.get(here.owner, here.owner)]
        if here.kind == "tip":
            x, y = (item.x, item.y + item.anchor)
            right, bottom = item.x + item.w, item.y + item.h
        else:
            x, y = self.pos[here.owner]
            right, bottom = x + self.geo[here.owner].w, y + self.geo[here.owner].h
            y += _port_y(self.geo[here.owner])
        flags: list[_Flag] = []
        if here.end == "out":
            for group in self._out_groups(conns):
                name = self._flag_name(group, "out")
                for c in group:
                    c.p0 = (right, y)
                f = _Flag(
                    "out", name, right + 2, y, self._flag_w(name), group, here.key, None, False
                )
                f.touch = (right, y)
                flags.append(f)
        else:
            for c in sorted(conns, key=self._source_order):
                name = self._flag_name([c], "in")
                w = self._flag_w(name)
                c.p1 = (x, y)
                f = _Flag("in", name, x - 2 - w, y, w, [c], here.key, None, True)
                f.touch = (x, y)
                flags.append(f)
        under = False
        for f in flags:
            f.lines = self._flag_lines(f.name)
            under |= f.x < MARGIN + 8 or f.x + f.w > self.limit - MARGIN - 8
        top = bottom + 4 if under else y - FLAG_H / 2
        exits = [  # lines that leave the bottom of the node pass under it
            c.p0[0]
            for c in self.conns
            if c.src.owner == here.owner and c.src.kind == "bottom" and c.mode == "route"
        ]
        for f in flags:
            if under:
                f.x = x if f.kind == "in" else right - f.w
                if exits:  # an end of the flag keeps 8 px from them (critic C5, S3)
                    f.x = self._beside(f, min(exits) - FLAG_END, max(exits) + FLAG_END)
            f.y = top + f.h / 2
            top += f.h
        (self.out_flags if here.end == "out" else self.in_flags).extend(flags)

    def _beside(self, f: _Flag, left: float, right: float) -> float:
        """The x of a flag under a node, clear of the lines between ``left`` and ``right``.

        It keeps its side when that side has room, else it takes the other side.
        """
        lo, hi = MARGIN, self.limit - MARGIN
        if f.x + f.w <= left or f.x >= right:
            return f.x
        sides = [left - f.w, right] if f.kind == "in" else [right, left - f.w]
        return next((s for s in sides if lo <= s and s + f.w <= hi), f.x)

    @staticmethod
    def _flag_key(f: _Flag) -> tuple[Any, ...]:
        return (f.kind, f.end, f.name)

    def _settle_flags(self) -> None:
        """Place the in flags of each end in one stack. Lines into that end stay clear."""
        stacks: dict[tuple[Any, ...], list[_Flag]] = {}
        for f in self.in_flags:
            if f.port is not None and not f.down:
                stacks.setdefault(f.end, []).append(f)
        for key, flags in stacks.items():
            self._stack_in(key, flags)
        for f in self.in_flags:  # a flag that touches its node, but a descent passes between
            if f.port is None and not f.down:
                edge = self._lane_edge(_End(*f.end), f.box.y - AIR, f.box.y2 + AIR)
                if edge is not None and f.x + f.w > edge - FLAG_END:
                    f.port = f.touch or self._base(_End(*f.end))
                    f.x = edge - FLAG_END - f.w
        for f in self.in_flags:  # a same-line wire from below bends before the flags of its end
            for c in self.conns:
                if c.mode == "same" and c.dst.key == f.end and self._base(c.src)[1] > c.p1[1]:
                    c.ex = min(c.ex, f.x - 8)
        for f in [*self.in_flags, *self.out_flags]:  # a flag that a line struck moves away
            off = self.flag_off.get(self._flag_key(f))
            if off is not None:
                self._move_flag(f, off)

    def _move_flag(self, f: _Flag, off: Point) -> None:
        """Move a flag by an offset. A flag that touched its node gets a line to it."""
        if f.port is None:
            f.port = f.touch or self._base(_End(*f.end))
        f.x += off[0]
        f.y += off[1]

    def _stack_in(self, key: tuple[Any, ...], flags: list[_Flag]) -> None:
        end = _End(*key)
        bx = self._base(end)[0]
        slots = [f.port[1] for f in flags if f.port is not None]
        n = len(flags)
        middle = sum(slots) / n
        heights = [f.h for f in flags]
        top = middle - sum(heights) / 2
        ys = [top + sum(heights[:k]) + heights[k] / 2 for k in range(n)]
        item = self.items[self.item_of.get(end.owner, end.owner)]
        ceiling = self.line_tops.get((item.band, item.line), ys[0]) - 8
        if ys[0] - heights[0] / 2 < ceiling:  # the stack stays inside its line
            ys = [y + ceiling - (ys[0] - heights[0] / 2) for y in ys]
        wires = [
            c.p1[1]
            for c in self.conns
            if c.mode != "flag" and c.dst.key == key and c.p1[1] <= min(slots)
        ]
        if self._phantom(end):
            wires.append(self.connector(end.owner, end.end)[1])
        if wires:
            low = max(wires) + heights[0] / 2 + 8
            if ys[0] < low:
                ys = [y + low - ys[0] for y in ys]
        dy = max(abs(y - s) for y, s in zip(ys, slots, strict=True))
        reach = max(CONNECT, min(10 + dy, 3 * CONNECT))  # the fan stays short
        right = bx - reach
        if self._brace_in(end):
            item = self.items[self.item_of[end.owner]]
            right = min(right, self.mark.spine(item, "in") - _Brace.TIP - 8)
        top, bottom = ys[0] - heights[0] / 2, ys[-1] + heights[-1] / 2
        edge = self._lane_edge(end, top - AIR, bottom + AIR)
        if edge is not None:  # the stack ends 8 px before the descents it passes
            right = min(right, edge - FLAG_END)
        for f, y in zip(flags, ys, strict=True):
            f.x, f.y = right - f.w, y

    def _lane_edge(self, end: _End, y0: float, y1: float) -> float | None:
        """The leftmost descent into the column of an end that runs between two heights.

        An in flag ends 8 px before it and its stub crosses the descent through
        a bridge gap, so the flag never touches a foreign line (critic C5, S3).
        """
        item = self.items[self.item_of.get(end.owner, end.owner)]
        if self.tb(item.band):
            return None
        key = ("desc", item.band, item.line, item.col)
        xs = []
        for c in self.conns:
            if not (c.mode == "route" or c.orth) or self._enters_top(c.dst):
                continue
            if self._desc_key(c) != key:
                continue
            top = self._strip_y(c) if c.mode == "route" else (self._virtual(c) or [c.p0])[-1][1]
            if min(top, c.p1[1]) < y1 and y0 < max(top, c.p1[1]):
                xs.append(self._desc_x(c))
        return min(xs, default=None)

    def _apart(self) -> None:
        """Move a stack of flags down until it overlaps no other stack and no node."""
        stacks: dict[tuple[Any, ...], list[_Flag]] = {}
        for f in [*self.in_flags, *self.out_flags]:
            stacks.setdefault((f.kind, f.end), []).append(f)
        for f in [*self.in_flags, *self.out_flags]:
            f.home = f.y
        order = sorted(stacks, key=lambda k: (min(f.y for f in stacks[k]), k[0], _key_order(k[1])))
        placed: list[Box] = []
        boxes = [b for n in self.nodes for b in self._node_boxes(n)]
        for key in order:
            flags = stacks[key]
            for _ in range(12):
                move = 0.0
                for f in flags:
                    for box in [*placed, *boxes]:
                        move = max(move, _overlap(f.box, box))
                if move <= 0:
                    break
                for f in flags:
                    f.y += move
            placed.extend(f.box for f in flags)

    # ------------------------------------------------------------ obstacles

    def _clear(self) -> bool:
        """Move flags and port names off the lines that cross them (critic C3, N1 and N2).

        No line comes closer than 2 px to a flag or a port name of another net.
        A struck flag takes the nearest place that is clear: an in flag further
        left, an out flag further right, or one or two flag heights up or down,
        with a line to its port. A port name that another line comes within
        10 px of moves along its own line (critic C5, S2). The next pass widens
        the gaps around them. True when something moved.
        """
        lines = self._line_parts()
        flags = [*self.in_flags, *self.out_flags]
        self.box_of = {n: self._node_boxes(n) for n in self.nodes}
        moved = False
        for f in flags:
            if not self._flag_hit(f, f.x, f.y, lines, flags):
                continue
            key = self._flag_key(f)
            cur = self.flag_off.get(key, (0.0, 0.0))
            x0, y0 = f.x - cur[0], f.y - cur[1]
            offers = self._offers(f)
            if self._curves_through(f.box):  # a curve spans the gap: only up or down helps
                offers = [o for o in offers if not o[0]]
            best = next(
                (o for o in offers if not self._flag_hit(f, x0 + o[0], y0 + o[1], lines, flags)),
                None,
            )
            if best is None:  # no clear place: the lines through it or by its ends move instead
                reach = FLAG_END - AIR
                ends = Box(f.box.x - reach, f.box.y, f.box.w + 2 * reach, f.box.h)
                moved |= self._bend_around(f.box) | self._bend_around(ends, self._end_nets(f))
                continue
            if best == cur:
                continue
            self.flag_off[key] = best
            self._move_flag(f, (best[0] - cur[0], best[1] - cur[1]))
            lines = self._line_parts()
            moved = True
        for x, y, name, edges in self.labels:
            named = self.label_key.get(edges)
            if named is None or named in self.relocate:
                continue  # placed along its line, clear of the others
            own = self._name_nets(named)
            others = [part for part in lines if not part[0] & own]
            box = self._text_box(x, y, name)
            on = any(_strike(pts, box, 0.0) for nets, pts, _ in lines if nets & own)
            if on or _clearance(box, others) < NAME_CLEAR:  # beside its own line, never on it
                self.relocate.add(named)
                moved = True
        return moved

    def _curves_through(self, box: Box) -> bool:
        """True when a same-line curve crosses the box. It spans a gap that may still grow."""
        return any(
            c.mode == "same" and not c.orth and c.path
            and _strike(sample_path(c.path, 12), box, AIR)
            for c in self.conns
        )  # fmt: skip

    def _bend_around(self, box: Box, skip: frozenset[str] = frozenset()) -> bool:
        """Move the same-line lines that cross a box which cannot move. True when one moved.

        A long line keeps its height through the columns it skips. Another line
        runs straight past the box before it bends, or bends before the box and
        runs straight into its target. The next pass widens the gap. Lines of
        the edges in ``skip`` stay.
        """
        moved = False
        for c in self.conns:
            if c.mode != "same" or not c.path or not _strike(sample_path(c.path, 12), box, AIR):
                continue
            if skip & set(c.edges):
                continue
            if self._virtual(c) and c.ident not in self.level:
                self.level.add(c.ident)
                moved = True
                continue
            a, b = self.items[c.src_item], self.items[c.dst_item]
            after = box.x2 + AIR + 2 - a.col_right
            before = b.col_left - (box.x - AIR - 2)
            for store, value in ((self.sx_rel, after), (self.ex_rel, before)):
                if value > store.get(c.ident, 0.0) and self._bend_clears(c, store, value, box):
                    store[c.ident] = value
                    moved = True
                    break
        return moved

    def _bend_clears(
        self, c: _Conn, store: dict[tuple[Any, ...], float], value: float, box: Box
    ) -> bool:
        """True when the line with this straight part keeps clear of the box."""
        old = store.get(c.ident)
        store[c.ident] = value
        try:
            self._same_path(c)
            clear = not _strike(sample_path(c.path, 12), box, AIR)
        finally:
            if old is None:
                del store[c.ident]
            else:
                store[c.ident] = old
            self._same_path(c)
        return clear

    def _offers(self, f: _Flag) -> list[Point]:
        """Places a struck flag may take, nearest first: along its side, then up or down."""
        side = 1.0 if f.kind == "out" else -1.0
        rises = [0.0] if f.down else [k * FLAG_H / 2 for k in (0, -1, 1, -2, 2, -3, 3, -4, 4)]
        offers = [
            (side * dx, dy) for dx in range(0, int(CLEAR_MAX) + 1, 4) for dy in rises if dx or dy
        ]
        # a move along the side widens a gap, a move up or down does not: it costs less
        return sorted(offers, key=lambda o: (2 * abs(o[0]) + abs(o[1]), abs(o[1]), o[1]))

    def _flag_hit(
        self, f: _Flag, x: float, y: float, lines: list[_Part], flags: list[_Flag]
    ) -> bool:
        """True when a flag at ``x, y`` would touch a line, a node, a flag or a name.

        An edge or flag line of another net keeps 8 px from the flag on every side,
        so the flag never reads as a T on that line (critic C5, S3). The
        lines of its own end keep the 2 px of air: they meet the same port. So
        does a brace or a frame: a flag points into its group mark. Its own
        line to the port must not cross a flag, a name or a node either.
        """
        nets = self._nets(f.conns)
        box = Box(x, y - f.h / 2, f.w, f.h)
        if box.x < MARGIN or (self.fixed and box.x2 > self.limit - MARGIN):
            return True  # a flag stays inside the margins
        if self._struck(lines, box, nets):
            return True
        reach = FLAG_END - AIR  # _struck adds the air
        mates = self._end_nets(f)
        edges = [part for part in lines if part[0] and not part[0] & mates]
        if self._struck(
            edges, Box(x - reach, box.y - reach, f.w + 2 * reach, f.h + 2 * reach), nets
        ):
            return True
        wires = {frozenset(c.edges) for c in self.conns if c.mode in ("same", "route") and c.path}
        near = [
            part for part in lines if part[0] in wires and part[0] & mates and not part[0] & nets
        ]
        if self._struck(near, Box(x, box.y - reach, f.w, f.h + 2 * reach), nets):
            return True  # a line of its own end leaves the port: 8 px above or under the flag
        texts = [
            self._text_box(lx, ly, n) for lx, ly, n, e in self.labels if not nets & set(e.split())
        ]
        others = [g.box for g in flags if g is not f]
        boxes = [b for bs in self.box_of.values() for b in bs]
        if any(_overlap(box, b, 0.0) > 0 for b in [*boxes, *texts]):
            return True
        if any(_overlap(box, b, -0.5) > 0 for b in others):  # flags of a stack touch
            return True
        moved = replace(f, x=x, y=y, port=f.port or f.touch or self._base(_End(*f.end)))
        own = self._end_nodes(_End(*f.end))
        pts = sample_path(self._flag_path(moved), 12)
        mine = [b for n, bs in self.box_of.items() if n not in own for b in bs]
        return any(_strike(pts, b, AIR) for b in [*mine, *others, *texts])

    def _end_nets(self, f: _Flag) -> frozenset[str]:
        """The edges of every line and flag at the end of a flag: they meet one port."""
        flags = [g for g in [*self.in_flags, *self.out_flags] if g.end == f.end]
        out = {e for g in flags for e in self._nets(g.conns)}
        for c in self.conns:
            if (c.dst if f.kind == "in" else c.src).key == f.end:
                out.update(c.edges)
        return frozenset(out)

    def _end_nodes(self, end: _End) -> set[str]:
        """The nodes an end belongs to: the node, or the members of a group tip."""
        if end.kind == "tip":
            return set(self.groups[end.owner].members)
        return {end.owner}

    def _struck(self, lines: list[_Part], box: Box, nets: frozenset[str]) -> list[Point]:
        """Points where lines of other nets run within 2 px of a box."""
        grown = Box(box.x - AIR, box.y - AIR, box.w + 2 * AIR, box.h + 2 * AIR)
        out: list[Point] = []
        for own, pts, near in lines:
            if own & nets or not grown.overlaps(near, 0.0):
                continue
            out.extend(_strike(pts, box, AIR))
        return out

    @staticmethod
    def _nets(conns: list[_Conn]) -> frozenset[str]:
        return frozenset(e for c in conns for e in c.edges)

    def _text_box(self, x: float, y: float, text: str) -> Box:
        """The box of a caption line with its baseline at ``y``, as a scene measures it."""
        size = STEPS["caption"]
        return Box(x, y - 0.86 * size, self.caption_w(text), 1.15 * size)

    def _line_parts(self) -> list[_Part]:
        """Every drawn line as nets, polyline and box: edges, links, flag lines, spines."""
        out: list[tuple[frozenset[str], list[Point]]] = []
        for c in self.conns:
            if c.mode in ("same", "route") and c.path:
                out.append((frozenset(c.edges), sample_path(c.path, 12)))
        for f in [*self.in_flags, *self.out_flags]:
            d = self._flag_path(f)
            if d:
                out.append((self._nets(f.conns), sample_path(d, 12)))
        for key, (x, y0, y1, (px, py)) in self.buses.items():  # a bus is a line of its end
            nets = frozenset(self._bus_nets(key))
            out += [(nets, [(x, y0), (x, y1)]), (nets, [(x, py), (px, py)])]
        for gid, plan in self.groups.items():  # a spine or a frame is a line too
            item = self.items[gid]
            if isinstance(self.mark, _Frame):
                x0, y0, x1, y1 = item.x, item.y + _Frame.TOP, item.x + item.w, item.y + item.h
                out.append((frozenset(), [(x0, y0), (x0, y1), (x1, y1), (x1, y0)]))
                continue
            for end in sorted(plan.sides):
                ys = [self.connector(m, end)[1] for m in plan.members]
                x = self.mark.spine(item, end)
                out.append((frozenset(), [(x, min(ys)), (x, max(ys))]))
        parts: list[_Part] = []
        for nets, pts in out:
            xs, ys = [p[0] for p in pts], [p[1] for p in pts]
            near = Box(min(xs) - 0.5, min(ys) - 0.5, max(xs) - min(xs) + 1, max(ys) - min(ys) + 1)
            parts.append((nets, pts, near))
        return parts

    def _line_width(self, track: int | None) -> float:
        """Stroke width of a drawn line: a quiet edge, track 1 or the double track 2."""
        if track is None:
            return self._edge_style()[1]
        return self.theme.strokes.track if track == 0 else 4.0

    def _drawn_lines(self, own: tuple[Any, ...]) -> list[tuple[list[Point], float]]:
        """Every drawn edge, link and flag line, with half its stroke, but the lines of ``own``.

        ``own`` is the start of an end key: the lines that end there are left out.
        """
        out: list[tuple[list[Point], float]] = []
        for c in self.conns:
            if c.mode not in ("same", "route") or not c.path:
                continue
            if own in (c.src.key[: len(own)], c.dst.key[: len(own)]):
                continue
            out.append((sample_path(c.path, 12), self._line_width(c.track) / 2))
        for f in [*self.in_flags, *self.out_flags]:
            d = self._flag_path(f)
            if d and f.end[: len(own)] != own:
                out.append((sample_path(d, 12), self._line_width(f.conns[0].track) / 2))
        return out

    def bridges(
        self, gid: str, end: str, x: float, y0: float, y1: float, ends: Sequence[Point]
    ) -> tuple[list[_Gap], list[list[_Gap]]]:
        """Gaps in a spine and in its connectors where another line crosses them.

        A join has no dot in this style, so a crossing drawn at full ink reads as
        a join (critic C5, S1). The spine leaves a 3 px gap on each side of the
        crossing line, which is drawn whole. Lines that end at the tip of this
        side are the brace's own. Returns the gaps of the spine, by height, and
        of each connector, by x.
        """
        lines = self._drawn_lines(("tip", gid, end))
        spine = [
            (y, BRIDGE + half) for pts, half in lines for _, y in _crossings(pts, (x, y0), (x, y1))
        ]
        bars = [
            [
                (px, BRIDGE + half)
                for pts, half in lines
                for px, _ in _crossings(pts, (min(x, xm), ym), (max(x, xm), ym))
            ]
            for xm, ym in ends
        ]
        return spine, bars

    def _node_boxes(self, node_id: str) -> list[Box]:
        x, y = self.pos[node_id]
        geo = self.geo[node_id]
        port = geo.ports.get(f"out:{node_id}")
        if self.nodes[node_id].is_op and port is not None:  # the pill, then its text lines
            core = 2 * port.y
            lines = Box(x + LINE_X, y + core, geo.w - LINE_X, geo.h - core)
            return [Box(x, y, port.x, core), lines]
        return [Box(x, y, geo.w, geo.h)]

    # ------------------------------------------------------------ lanes

    def _overflow(self) -> bool:
        """Make room for a line that finds no lane inside the margins.

        A line between two bands (``net_labels`` off) becomes a pair of flags. A
        line inside one band is always drawn: the gutter widens, and an item of
        a top-to-bottom band moves away from the margin. True when a mode changed.
        """
        changed = False
        for c in self.conns:
            if c.mode != "route" or c.ident in self.forced or c.bypass:
                continue
            a, b = self.items[c.src_item], self.items[c.dst_item]
            if not (self.fixed or self.tb(a.band) or self.tb(b.band)):
                continue
            right = self.W - MARGIN - 8
            drop = 0.0 if self._leaves_bottom(c.src) else self._drop_x(c) - right
            desc = 0.0 if self._enters_top(c.dst) else MARGIN + 8 - self._desc_x(c)
            if drop <= 0 and desc <= 0:
                continue
            if a.band != b.band:
                self.forced.add(c.ident)
                changed = True
            else:
                self._make_room(c, drop, desc)
        if not self.fixed:
            return changed
        for key, lst in self.gutter_groups.items():
            gutter = self.gutters[1] if key[0] == "drop" else self.gutters[0]
            base = max(c.drop_base for c in lst) if key[0] == "drop" else LANE0
            room = min(LANES, max(0, math.floor((gutter - 8 - base) / self.lane_pitch) + 1))
            for c in lst:
                if (c.desc_lane if key[0] == "desc" else c.drop_lane) < room:
                    continue
                same = self.items[c.src_item].band == self.items[c.dst_item].band
                if c.ident not in self.forced and not same:
                    self.forced.add(c.ident)
                    changed = True
        return changed

    def _make_room(self, c: _Conn, drop: float, desc: float) -> None:
        """Move the items of a top-to-bottom band so that a line finds its lanes.

        A drop past the right margin moves its source left, a descent past the
        left margin moves its target right. A row is centred, so a pad moves
        the item by half its width.
        """
        for item_id, need, side in ((c.src_item, drop, 1), (c.dst_item, desc, 0)):
            item = self.items[item_id]
            if need <= 0 or not self.tb(item.band):
                continue
            pads = list(self.pads.get(item_id, (0.0, 0.0)))
            pads[side] += ceil4(2 * need + 4)
            self.pads[item_id] = (pads[0], pads[1])
            self.room_changed = True

    def _drop_key(self, c: _Conn) -> tuple[Any, ...]:
        a = self.items[c.src_item]
        return ("drop", c.src_item) if self.tb(a.band) else ("drop", a.band, a.line, a.col)

    def _desc_key(self, c: _Conn) -> tuple[Any, ...]:
        b = self.items[c.dst_item]
        return ("desc", c.dst_item) if self.tb(b.band) else ("desc", b.band, b.line, b.col)

    def _lanes(self, routed: list[_Conn]) -> None:
        self.lane_counts: dict[tuple[Any, ...], float] = {}  # lanes in pitches
        self.gutter_groups: dict[tuple[Any, ...], list[_Conn]] = {}
        groups: dict[tuple[Any, ...], list[_Conn]] = {}
        for c in routed:
            if not self._enters_top(c.dst):
                groups.setdefault(self._desc_key(c), []).append(c)
        for key, lst in groups.items():
            lst.sort(key=lambda c: (-c.p1[1], self._source_order(c)))
            inner = list(reversed(lst))  # the lowest entry takes the outermost descent
            for c, lane in zip(inner, self._spaced(inner), strict=True):
                c.desc_lane = lane
            self.lane_counts[key] = inner[-1].desc_lane + 1
            if self._first_col(key):
                self.gutter_groups[key] = inner
        groups = {}
        for c in routed:
            if c.mode != "route":
                continue
            b = self.items[c.dst_item]
            groups.setdefault(("strip", b.band, b.line), []).append(c)
        for key, lst in groups.items():
            runs = self._run_order(lst)
            for c, lane in zip(runs, self._spaced(runs), strict=True):
                c.run_lane = lane
            self.lane_counts[key] = runs[-1].run_lane + 1
        groups = {}
        for c in routed:
            if c.mode == "route" and not self._leaves_bottom(c.src):
                groups.setdefault(self._drop_key(c), []).append(c)
        for key, lst in groups.items():
            lst.sort(key=lambda c: (-c.p0[1], self._source_order(c)))
            base = max(self._drop_base(c) for c in lst)
            for c, lane in zip(lst, self._spaced(lst), strict=True):
                c.drop_lane = lane
                c.drop_base = base
            self.lane_counts[key] = lst[-1].drop_lane + 1
            if self._last_col(key):
                self.gutter_groups[key] = list(lst)

    def _spaced(self, lanes: list[_Conn]) -> list[float]:
        """Places of the lanes of one gutter, gap or strip, innermost first, in pitches.

        Lanes are 6 px apart. A main path lane keeps 14 px from the lanes beside
        it, so it never reads as one of a bundle (critic C5, S2 and S5).
        """
        out: list[float] = []
        for i, c in enumerate(lanes):
            if not i:
                out.append(0.0)
                continue
            wide = self._on_main(c) or self._on_main(lanes[i - 1])
            out.append(out[-1] + (self.main_gap / self.lane_pitch if wide else 1.0))
        return out

    def _first_col(self, key: tuple[Any, ...]) -> bool:
        if len(key) != 4:
            return False
        _, band, line, col = key
        cols = [i.col for i in self.items.values() if (i.band, i.line) == (band, line)]
        return bool(cols) and col == min(cols)

    def _last_col(self, key: tuple[Any, ...]) -> bool:
        if len(key) != 4:
            return False
        _, band, line, col = key
        cols = [i.col for i in self.items.values() if (i.band, i.line) == (band, line)]
        return bool(cols) and col == max(cols)

    def _run_order(self, runs: list[_Conn]) -> list[_Conn]:
        """Runs of one strip, top first, in the order with the fewest crossings.

        Of the orders that tie, the main path takes the outer run, the highest
        (critic C5, S2). Then the run that ends furthest left takes the highest
        place. Up to six runs every order is tried.
        """
        runs = sorted(runs, key=lambda c: (self._desc_x(c), c.p1[1], self._source_order(c)))
        if len(runs) < 2 or len(runs) > 6:
            return runs
        spans = {id(c): (self._drop_guess(c), self._desc_x(c)) for c in runs}
        main = {id(c) for c in runs if self._on_main(c)}

        def inside(x: float, span: tuple[float, float]) -> bool:
            return min(span) + 0.5 < x < max(span) - 0.5

        def cost(perm: Iterable[_Conn]) -> tuple[int, int]:
            order = list(perm)
            n = 0
            for i, upper in enumerate(order):
                for lower in order[i + 1 :]:
                    n += inside(spans[id(lower)][0], spans[id(upper)])
                    n += inside(spans[id(upper)][1], spans[id(lower)])
            return n, sum(i for i, c in enumerate(order) if id(c) in main)

        return list(min(itertools.permutations(runs), key=cost))

    def _drop_guess(self, c: _Conn) -> float:
        if c.bypass:  # it drops beside the lines it passes, right of them
            return max(i.x + i.w for i in self._passed(c)) + LANE0
        if self._leaves_bottom(c.src):
            return c.p0[0]
        a = self.items[c.src_item]
        if self.tb(a.band):
            return max(c.p0[0], a.x + a.w) + LANE0
        return a.col_right + LANE0

    def _drop_base(self, c: _Conn) -> float:
        a = self.items[c.src_item]
        right = a.col_right if not self.tb(a.band) else max(c.p0[0], a.x + a.w)
        return max(LANE0, c.sx - right + 8) if c.sx > -math.inf else LANE0

    def _desc_x(self, c: _Conn) -> float:
        if self._enters_top(c.dst):
            return c.p1[0]
        b = self.items[c.dst_item]
        if self.tb(b.band):
            x = c.p1[0]
            if b.group is not None and self.mark.junction:  # outside the brace, as left to right
                x = min(x, b.x)
            return x - LANE0 - self.lane_pitch * c.desc_lane
        return b.col_left - LANE0 - self.lane_pitch * c.desc_lane

    def _drop_x(self, c: _Conn) -> float:
        a = self.items[c.src_item]
        if self.tb(a.band):
            right = max(c.p0[0], a.x + a.w) if c.src.kind != "tip" else c.p0[0]
            return right + c.drop_base + self.lane_pitch * c.drop_lane
        return a.col_right + c.drop_base + self.lane_pitch * c.drop_lane

    def _strip_y(self, c: _Conn) -> float:
        b = self.items[c.dst_item]
        k = c.run_lane
        if self.tb(b.band) or b.line > 0:
            strip = self.flag_strips.get((b.band, b.line), 0.0)
            return self.line_tops[(b.band, b.line)] - strip - WRAP_RUN + self.lane_pitch * k
        if self.stages[b.band] is None:
            return self.content_tops[b.band] - 18 + self.lane_pitch * k
        return self.rules[b.band] + STRIP0 + self._heading_extra(b.band) + self.lane_pitch * k

    def _heading_end(self, band: int) -> float:
        stage = self.stages[band]
        if stage is None:
            return MARGIN
        broken = self._heading_lines(band)
        if broken is not None:
            heads, subs = broken
            widths = [self.heading_w(h) for h in heads] + [self.caption_w(x) for x in subs]
            return MARGIN + max(widths)
        x = MARGIN
        if stage.tag:
            x += self.heading_w(stage.tag) + 8
        x += self.heading_w(stage.title)
        if self.full and stage.sublabel:
            x += 12 + self.caption_w(stage.sublabel)
        return x

    def _heading_lines(self, band: int) -> tuple[list[str], list[str]] | None:
        """The heading broken into lines when it is wider than the figure, else ``None``."""
        stage = self.stages[band]
        if stage is None:
            return None
        room = self.limit - 2 * MARGIN
        width = self.heading_w(stage.title) + (self.heading_w(stage.tag) + 8 if stage.tag else 0)
        sub = stage.sublabel if self.full else None
        if width + (12 + self.caption_w(sub) if sub else 0.0) <= room:
            return None
        text = f"{stage.tag} {stage.title}" if stage.tag else stage.title
        heads = wrap(text, room, STEPS["heading"], self.theme.type.title, 600)
        subs = wrap(sub, room, STEPS["caption"], self.theme.type.name) if sub else []
        return heads, subs

    def _heading_extra(self, band: int) -> float:
        broken = self._heading_lines(band)
        if broken is None:
            return 0.0
        heads, subs = broken
        return 18.0 * (len(heads) - 1) + 14.0 * len(subs)

    # ------------------------------------------------------------ paths

    def _same_path(self, c: _Conn) -> None:
        # design: open. A same-line edge that skips a column follows the lanes of the engine
        x0, y0 = c.p0
        x1, y1 = c.p1
        a, b = self.items[c.src_item], self.items[c.dst_item]
        sx = max(x0, a.col_right, c.sx)  # leave the own column and the names straight, then bend
        sx = max(sx, a.col_right + self.sx_rel.get(c.ident, 0.0))  # past a flag in the gap
        ex = min(c.ex, b.col_left - self.ex_rel.get(c.ident, -math.inf))
        virtual = self._virtual(c)
        if c.orth:  # into a member: down a lane outside the brace, then into its port
            last = virtual[-1][1] if virtual else y0
            xl = self._desc_x(c)
            c.points = [*self._fan_start(c), (sx, y0), *virtual, (xl, last), (xl, y1), c.p1]
            c.points += self._fan_end(c)
            c.path = _rounded(c.points)
            c.head = "right"
            return
        tail = [(ex, y1)] if ex < x1 else []
        flags = [f.box.grown(8.0) for f in [*self.out_flags, *self.in_flags]]
        pts = [*self._fan_start(c), (sx, y0), *virtual, *tail, c.p1, *self._fan_end(c)]
        c.points = _stepped(pts, flags, self._fan_lane(c))
        c.path = _curve(c.points)
        c.head = "right"

    def _fan_lane(self, c: _Conn) -> tuple[bool, float] | None:
        """The nested lane of a wire that shares an end with others, one lane apart.

        Of the wires that leave one end, the one that goes farthest steps first. Of the
        wires that enter one end, the one that comes from farthest steps last.
        """
        same = [d for d in self.conns if d.mode == "same" and not d.orth]
        out = [d for d in same if d.src.key == c.src.key]
        into = [d for d in same if d.dst.key == c.dst.key]
        if len(out) > 1:
            far = sorted(out, key=lambda d: (-abs(d.p1[1] - d.p0[1]), d.dst.key))
            return True, WIRE_LANE * (1 + far.index(c))
        if len(into) > 1:
            far = sorted(into, key=lambda d: (-abs(d.p1[1] - d.p0[1]), d.src.key))
            return False, WIRE_LANE * (1 + far.index(c))
        return None

    def _fan_start(self, c: _Conn) -> list[Point]:
        return [c.q0, c.p0] if c.q0 is not None else [c.p0]

    def _fan_end(self, c: _Conn) -> list[Point]:
        return [c.q1] if c.q1 is not None else []

    def _virtual(self, c: _Conn) -> list[Point]:
        """The lane points of a long edge inside one line, from the layered engine."""
        a, b = self.items[c.src_item], self.items[c.dst_item]
        if b.col - a.col < 2:
            return []
        route = self.routes.get((c.src_item, c.dst_item))
        steps = self.steps.get((c.src_item, c.dst_item))
        if not route or not steps:
            return []
        ra, rb = min(steps), max(steps)
        twins = [
            d for d in self.conns if d.mode == "same" and (d.src_item, d.dst_item) == (
                c.src_item, c.dst_item)
        ]  # fmt: skip
        k = twins.index(c) if c in twins else 0
        off = PITCH * (k - (len(twins) - 1) / 2)
        points = [(x, y + off) for (x, y), s in zip(route, steps, strict=True) if ra < s < rb]
        if c.ident in self.level and points:  # it crossed a flag: keep its height if it can
            y0 = self._base(c.src)[1] + off
            level = [(x, y0) for x, _ in points]
            path = Box(a.col_right, y0 - CORNER, points[-1][0] - a.col_right, 2 * CORNER)
            ends = self._end_nodes(c.src) | self._end_nodes(c.dst)
            boxes = [b for n in self.nodes if n not in ends for b in self._node_boxes(n)]
            if not any(path.overlaps(b) for b in boxes):
                return level
        return points

    def _route_path(self, c: _Conn) -> None:
        (x0, y0), (x1, y1) = c.p0, c.p1
        yr = self._strip_y(c)
        b = self.items[c.dst_item]
        a = self.items[c.src_item]
        pts: list[Point] = self._fan_start(c)
        if c.bypass:
            pts += self._bypass(c)
            xd = pts[-1][0]
        elif self._leaves_bottom(c.src):
            xd = x0
        else:
            xd = self._drop_x(c)
            pts.append((xd, y0))
        if b.band != a.band and yr > y0 and not self.tb(b.band) and b.line == 0:
            he = self._heading_end(b.band) + 12
            inside = he + self.lane_pitch * c.drop_lane < self.content_right
            if xd < he and inside and self.stages[b.band] is not None:
                rule = self.rules[b.band]
                yj = rule - 12 - self.lane_pitch * c.drop_lane
                xj = he + self.lane_pitch * c.drop_lane
                pts += [(xd, yj), (xj, yj)]
                xd = xj
        pts.append((xd, yr))
        if self._enters_top(c.dst):
            pts += [(x1, yr), (x1, y1)]
            c.head = "down"
        else:
            xl = self._desc_x(c)
            pts += [(xl, yr), (xl, y1), (x1, y1)]
            c.head = "right"
        pts += self._fan_end(c)
        c.points = pts
        c.path = _rounded(pts)

    def _bypass(self, c: _Conn) -> list[Point]:
        """The first part of a main path line that passes whole lines of its band.

        It leaves its source line below the source, runs beside the lines it
        passes, right of them, or left when the right has no room, and ends
        at the height of its run.
        """
        a = self.items[c.src_item]
        between = self._passed(c)[1:]
        mates = sorted(
            (d for d in self.conns if d.bypass and self.items[d.src_item].band == a.band),
            key=lambda d: self._source_order(d),
        )
        k = mates.index(c) if c in mates else 0
        x0, y0 = c.p0
        below = self.line_bottoms[(a.band, a.line)] + 12 + self.lane_pitch * k
        passed = {a.id, *(i.id for i in between)}
        lanes = [  # the drops and descents beside the lines it passes keep their lanes
            x
            for d in self.conns
            if d.mode == "route" and not d.bypass
            for x, ok in (
                (self._drop_x(d), d.src_item in passed and not self._leaves_bottom(d.src)),
                (self._desc_x(d), d.dst_item in passed and not self._enters_top(d.dst)),
            )
            if ok
        ]  # fmt: skip
        right = max([a.x + a.w + LANE0, *(i.x + i.w + LANE0 for i in between)])
        right = max([right, *(x + MAIN_GAP for x in lanes)]) + MAIN_GAP * k
        left = min([a.x - LANE0, *(i.x - LANE0 for i in between)])
        left = min([left, *(x - MAIN_GAP for x in lanes)]) - MAIN_GAP * k
        xb = right if right <= self.W - MARGIN - 8 or left < MARGIN + 8 else left
        if self._leaves_bottom(c.src):
            return [(x0, below), (xb, below)]
        xs = max(x0, a.x + a.w) + LANE0 + self.lane_pitch * k
        return [(xs, y0), (xs, below), (xb, below)]

    def _passed(self, c: _Conn) -> list[_Item]:
        """The source item of a main path line that passes whole lines, then the items it passes."""
        a, b = self.items[c.src_item], self.items[c.dst_item]
        ga, gb = self.gline[(a.band, a.line)], self.gline[(b.band, b.line)]
        between = [
            i for i in self.items.values()
            if i.band == a.band and ga < self.gline[(i.band, i.line)] < gb
        ]  # fmt: skip
        return [a, *between]

    # ------------------------------------------------------------ growth

    def _grow(self) -> bool:
        """Widen gaps, gutters, strips and crowded ends. True when something changed."""
        changed = self.room_changed
        changed |= self._grow_gaps()
        for (kind, *rest), n in self.lane_counts.items():
            if kind == "strip" and n > LANES:
                band, line = rest
                runs = math.ceil(n - LANES - 1e-9)
                if self.extra_runs.get((band, line), 0) < runs:
                    self.extra_runs[(band, line)] = runs
                    changed = True
        for node_id, need in self.need.items():
            slots = need if need > 4 else 0
            if slots > self.slots.get(node_id, 0):
                self.slots[node_id] = slots
                changed = True
        for key, strip in self.strip_need.items():
            if strip > self.flag_strips.get(key, 0.0):
                self.flag_strips[key] = strip
                changed = True
        for key in [k for k in self.flag_strips if k not in self.strip_need]:
            del self.flag_strips[key]  # a strip no flag asks for any more closes up
            changed = True
        changed |= self._grow_pads()
        return changed

    def _grow_pads(self) -> bool:
        """Room beside an item of a top-to-bottom band for the flags at its sides."""
        pads: dict[str, list[float]] = {}
        for f in [*self.in_flags, *self.out_flags]:
            end = _End(*f.end)
            item_id = self.item_of.get(end.owner, end.owner)
            item = self.items[item_id]
            if not self.tb(item.band):
                continue
            left, right = pads.setdefault(item_id, [0.0, 0.0])
            if f.kind == "in":
                pads[item_id][0] = max(left, item.x - f.x + 4)
            else:
                pads[item_id][1] = max(right, f.x + f.w - (item.x + item.w) + 4)
        below: dict[str, float] = {}
        for f in [*self.in_flags, *self.out_flags]:
            end = _End(*f.end)
            item = self.items[self.item_of.get(end.owner, end.owner)]
            if self.tb(item.band) and f.box.y > item.y + item.h:
                pads.setdefault(item.id, [0.0, 0.0])
                need = f.box.y2 - (item.y + item.h) + 8
                below[item.id] = max(below.get(item.id, 0.0), ceil4(need))
        changed = below != self.below  # room under an item closes up when its flag moves
        self.below = below
        for item_id, (left, right) in pads.items():
            old = self.pads.get(item_id, (0.0, 0.0))
            new = (max(old[0], ceil4(left)), max(old[1], ceil4(right)))
            if new != old:
                self.pads[item_id] = new
                changed = True
        return changed

    def _grow_gaps(self) -> bool:
        changed = False
        drops: dict[tuple[int, int, int], tuple[float, float]] = {}  # lanes in pitches, base
        descs: dict[tuple[int, int, int], float] = {}
        for (kind, *rest), n in self.lane_counts.items():
            if kind == "drop" and len(rest) == 3:
                band, line, col = rest
                lane = ("drop", band, line, col)
                bases = [c.drop_base for c in self.conns if self._drop_key(c) == lane]
                drops[(band, line, col)] = (n, max(bases, default=LANE0))
            elif kind == "desc" and len(rest) == 3:
                band, line, col = rest
                descs[(band, line, col)] = n
        trail, lead = self._extents()
        gutter_l, gutter_r = GUTTER, GUTTER
        for (band, line, col), n in descs.items():  # in a fixed width the content narrows
            if self._first_col(("desc", band, line, col)):
                gutter_l = max(gutter_l, LANE0 + self.lane_pitch * (n - 1) + 8)
        for (band, line, col), (n, base) in drops.items():
            if self._last_col(("drop", band, line, col)):
                gutter_r = max(gutter_r, base + self.lane_pitch * (n - 1) + 8)
        for item_id, spans in lead.items():  # room for flags and names beside a line
            need = max(ext for _, _, ext in spans)
            if need > self.lead_need.get(item_id, 0.0):
                self.lead_need[item_id] = ceil4(need)
                changed = True
        for item_id, spans in trail.items():
            need = max(ext for _, _, ext in spans)
            if need > self.trail_need.get(item_id, 0.0):
                self.trail_need[item_id] = ceil4(need)
                changed = True
        if (gutter_l, gutter_r) != tuple(self.gutters) and not self.narrow:
            new = [max(self.gutters[0], gutter_l), max(self.gutters[1], gutter_r)]
            if new != self.gutters:
                self.gutters = new
                changed = True
        cols: dict[int, int] = {}
        for item in self.items.values():
            if not self.tb(item.band):
                cols[item.band] = max(cols.get(item.band, 0), item.col)
        for band, last in cols.items():
            for col in range(last + 1):
                n_out, base = drops.get((band, self._line_of(band, col), col), (0, LANE0))
                n_in = descs.get((band, self._line_of(band, col + 1), col + 1), 0)
                need = COL_GAP
                if n_out and n_in:
                    need = (
                        base
                        + self.lane_pitch * (n_out - 1)
                        + 6
                        + LANE0
                        + self.lane_pitch * (n_in - 1)
                    )
                elif n_out:
                    need = base + self.lane_pitch * (n_out - 1) + 16
                elif n_in:
                    need = LANE0 + self.lane_pitch * (n_in - 1) + 16
                text = self._gap_text(band, col, trail, lead)
                need = ceil4(max(COL_GAP, need, text + 16 if text else 0.0))
                if need > self.gaps.get((band, col), COL_GAP):
                    self.gaps[(band, col)] = need
                    changed = True
        return changed

    def _extents(self) -> tuple[_Spans, _Spans]:
        """Text and flags beside each item of a left-to-right band: y range and reach.

        Trail: right of the column (port names, out flags). Lead: left of it (in flags).
        """
        trail: _Spans = {}
        lead: _Spans = {}
        for c in self.conns:
            a, b = self.items[c.src_item], self.items[c.dst_item]
            if self.tb(a.band) or c.mode != "same" or b.col != a.col + 1:
                continue
            sx = max(c.sx, a.col_right + self.sx_rel.get(c.ident, 0.0))
            straight = max(0.0, sx - a.col_right)
            into = max(0.0, self.ex_rel.get(c.ident, 0.0))  # straight into a flag's column
            if straight <= 0 and c.ex == math.inf and not into:
                continue
            bend = min(96.0, max(24.0, 0.35 * abs(c.p1[1] - c.p0[1])))
            y0, y1 = sorted((c.p0[1], c.p1[1]))
            trail.setdefault(a.id, []).append((y0 - 12, y1 + 4, straight + bend + into))
        for x, y, name, edges in self.labels:
            if edges in self.moved_names:
                continue  # it sits along its line, not beside the column
            owner = self.model.edge(edges.split()[0]).source
            item = self.items[self.item_of[owner]]
            if not self.tb(item.band):
                reach = x + self.caption_w(name) - item.col_right + 8
                trail.setdefault(item.id, []).append((y - 11, y + 3, reach))
        for f in self.out_flags:
            item = self.items[self.item_of.get(f.end[1], f.end[1])]
            if not self.tb(item.band):
                spans = trail.setdefault(item.id, [])
                y0, y1 = f.home - FLAG_H / 2, f.home + FLAG_H / 2
                spans.append((y0, y1, f.x + f.w - item.col_right + 8))
        for f in self.in_flags:
            item = self.items[self.item_of.get(f.end[1], f.end[1])]
            if not self.tb(item.band):
                spans = lead.setdefault(item.id, [])
                y0, y1 = f.home - FLAG_H / 2, f.home + FLAG_H / 2
                spans.append((y0, y1, item.col_left - f.x + 8))
        return trail, lead

    def _gap_text(
        self,
        band: int,
        col: int,
        trail: _Spans,
        lead: _Spans,
    ) -> float:
        """Room a gap needs for text: the widest name or flag, or two that share a height."""
        left = [
            s for i in self.items.values() if (i.band, i.col) == (band, col)
            for s in trail.get(i.id, [])
        ]  # fmt: skip
        right = [
            s for i in self.items.values() if (i.band, i.col) == (band, col + 1)
            for s in lead.get(i.id, [])
        ]  # fmt: skip
        need = max([ext for _, _, ext in [*left, *right]], default=0.0)
        for a0, a1, ea in left:
            for b0, b1, eb in right:
                if a0 < b1 + 4 and b0 < a1 + 4:
                    need = max(need, ea + eb)
        return need

    def _line_of(self, band: int, col: int) -> int:
        for item in self.items.values():
            if item.band == band and item.col == col:
                return item.line
        return -1

    # ------------------------------------------------------------ drawing

    def _draw(self) -> None:
        scene = self.scene
        self._draw_title()
        self._draw_bands()
        for c in self.conns:
            if c.track is None and c.mode in ("same", "route"):
                self._draw_quiet(c)
        for key in sorted(self.buses, key=_key_order):
            self._draw_bus(key)
        self._draw_labels()
        lit = self._lit_sides()
        for gid in self.groups:
            self.mark.draw(scene, self.items[gid], self, lit.get(gid, {}))
        for node in self.model.nodes:
            x, y = self.pos[node.id]
            geo = self.geo[node.id]
            g = scene.group(node=node.id, role="node", title=node.label, dx=x, dy=y)
            self.face.draw(g, node, geo, self.ctx_of(node.id))
            for port in geo.ports.values():
                g.add(port)
        for c in self.conns:
            if c.mode == "stub":
                self._draw_stub(c)
        for flag in [*self.out_flags, *self.in_flags]:
            self._draw_flag(flag)
        for c in self.conns:
            if c.track is not None and c.mode in ("same", "route"):
                self._draw_tracked(c)
        self._draw_spine_rows()
        self._draw_tags()
        flags = [f.box for f in [*self.in_flags, *self.out_flags]]
        self.content_bottom = max([self.content_bottom, *(b.y2 for b in flags)])
        if not self.narrow:
            self.W = max([self.W, *(math.ceil(b.x2 + MARGIN) for b in flags)])
        bottom = self._draw_footer()
        scene.width = self.W
        scene.height = math.ceil(bottom + 22)
        scene.meta["layout"] = "tables"
        scene.meta["direction"] = self.direction
        scene.meta["face"] = self.face.name
        data = sum(1 for n in self.model.nodes if not n.is_op)
        ops = sum(1 for n in self.model.nodes if n.is_op)
        scene.desc = (
            f"Tables of {self.model.title}: {data} data node{'s' if data != 1 else ''} and "
            f"{ops} operation{'s' if ops != 1 else ''}. Schematic. {NOTICE_SENTENCE}"
        )

    def _draw_title(self) -> None:
        c, t = self.theme.colors, self.theme.type
        g = self.scene.group(role="title")
        title, sub = self._title_lines()
        y = TITLE_BASE
        for k, line in enumerate(title):
            g.text(
                MARGIN,
                y + 24 * k,
                line,
                size=STEPS["title"],
                fill=c.ink,
                family=t.title,
                weight=600,
            )
        y += 24 * (len(title) - 1) + 20
        for k, line in enumerate(sub):
            g.text(MARGIN, y + 18 * k, line, size=STEPS["subtitle"], fill=c.muted, family=t.title)
        y += 18 * max(len(sub) - 1, 0) + (20 if sub else 0)
        if self.tracking:
            self._draw_track_key(g, y)
            y += 20
        width = self.limit - 2 * MARGIN
        gaps_below(g, self.model, self.theme, x=MARGIN, y=y, width=width)

    def _track_name(self, track: Track) -> str:
        role = track.role or {"var": "variable", "labels": "labels", "config": "config"}.get(
            track.kind, track.kind
        )
        return f"{track.name} ({role})"

    def _draw_track_key(self, g: Group, y: float) -> None:
        c, t = self.theme.colors, self.theme.type
        x = MARGIN
        size = STEPS["subtitle"]
        for k, track in enumerate(self.tracks):
            self._tag(g, x, y - 11, k)
            x += TAG + 8
            self._track_line(g, f"M{x:.2f},{y - 4.5:.2f} L{x + 28:.2f},{y - 4.5:.2f}", k)
            x += 36
            name = self._track_name(track)
            g.text(x, y, name, size=size, fill=c.ink, family=t.title)
            x += text_width(name, size, t.title) + 24
        g.text(x, y, "Tracked. Everything else is dimmed.", size=size, fill=c.muted, family=t.title)

    def _draw_bands(self) -> None:
        c, t = self.theme.colors, self.theme.type
        for band, stage in enumerate(self.stages):
            if stage is None:
                continue
            rule = self.rules[band]
            g = self.scene.group(role="band", data={"stage": stage.id})
            g.line(MARGIN, rule + 0.5, self.W - MARGIN, rule + 0.5, stroke=c.hair, sw=1)
            x = MARGIN
            y = rule + HEADING_BASE
            broken = self._heading_lines(band)
            if broken is not None:
                heads, subs = broken
                for line in heads:
                    g.text(
                        x, y, line, size=STEPS["heading"], fill=c.ink, family=t.title, weight=600
                    )
                    y += 18
                for line in subs:
                    g.text(x, y - 4, line, size=STEPS["caption"], fill=c.muted, family=t.name)
                    y += 14
                continue
            if stage.tag:
                g.text(
                    x, y, stage.tag, size=STEPS["heading"], fill=c.ink, family=t.title, weight=600
                )
                x += self.heading_w(stage.tag) + 8
            g.text(x, y, stage.title, size=STEPS["heading"], fill=c.ink, family=t.title, weight=600)
            if self.full and stage.sublabel:
                x += self.heading_w(stage.title) + 12
                g.text(x, y, stage.sublabel, size=STEPS["caption"], fill=c.muted, family=t.name)

    def _edge_style(self) -> tuple[str, float]:
        s = self.theme.strokes
        return self.theme.colors.edge, (s.hair if self.tracking else s.edge)

    def _stub_cuts(self, c: _Conn) -> list[_Cut]:
        """Where the stub of an in flag of another net crosses a line: its bridge gaps.

        A stub that must cross a foreign lane to reach its port crosses it
        through a 3 px gap on each side, and is drawn whole (critic C5, S3).
        """
        if not c.path:
            return []
        mine = sample_path(c.path, 12)
        nets = set(c.edges)
        out: list[_Cut] = []
        for f in [*self.in_flags, *self.out_flags]:
            d = self._flag_path(f)
            if not d or nets & self._nets(f.conns):
                continue
            if f.port is not None and math.dist(f.port, c.p1) < 1.5:
                continue  # both end at one point of a group mark: a junction, not a crossing
            half = BRIDGE + self._line_width(f.conns[0].track) / 2
            stub = sample_path(d, 12)
            out += [(p, half) for a, b in itertools.pairwise(stub) for p in _crossings(mine, a, b)]
        return out

    def _bridged(self, c: _Conn, trim: float = 0.0) -> str:
        """The path of a line with the gaps where flag stubs cross it."""
        gaps = self._stub_cuts(c)
        if c.mode == "route" or c.orth:
            return _rounded(_trim(list(c.points), trim), gaps=gaps)
        return _curve(c.points, trim, gaps)

    def _draw_quiet(self, c: _Conn) -> None:
        colour, sw = self._edge_style()
        g = self.scene.group(role="edge", data={"edge": " ".join(c.edges)})
        junction = (c.dst.kind == "tip" and self.mark.junction) or c.dst.key in self.buses
        trim = 0.0 if junction else HEAD_ARROW - 1
        # A control edge orders steps and carries no array: dotted, as the other layouts do.
        control = bool(c.edges) and all(self.model.edge(k).kind == "control" for k in c.edges)
        g.path(self._bridged(c, trim), stroke=colour, sw=sw, dash="1.5 3.5" if control else None)
        if not junction:
            angle = math.pi / 2 if c.head == "down" else 0.0
            g.arrow_head(c.p1[0], c.p1[1], angle, fill=colour, size=HEAD_ARROW)

    def _bus_nets(self, key: tuple[Any, ...]) -> list[str]:
        """The edges of the lines and in flags that join the bus of an end."""
        edges = [e for c in self.conns if c.dst.key == key and c.mode != "flag" for e in c.edges]
        # in the order of the lines, never of a set: equal input gives equal bytes
        edges += [e for f in self.in_flags if f.end == key for c in f.conns for e in c.edges]
        return list(dict.fromkeys(edges))

    def _draw_bus(self, key: tuple[Any, ...]) -> None:
        """Lines into a crowded end join one short bus, which ends in one arrowhead.

        Four or more arrowheads at 6 px read as a comb (critic C5, S8). The
        lines keep their places and their order along the bus.
        """
        x, y0, y1, (px, py) = self.buses[key]
        colour, sw = self._edge_style()
        g = self.scene.group(role="edge", data={"edge": " ".join(self._bus_nets(key))})
        tip = px - (HEAD_ARROW - 1)
        d = f"M{x:.2f},{y0:.2f} L{x:.2f},{y1:.2f} M{x:.2f},{py:.2f} L{tip:.2f},{py:.2f}"
        g.path(d, stroke=colour, sw=sw)
        g.arrow_head(px, py, 0.0, fill=colour, size=HEAD_ARROW)

    def _draw_labels(self) -> None:
        """Port names: one per name at each out end."""
        c, t = self.theme.colors, self.theme.type
        for x, y, name, edges in self.labels:
            g = self.scene.group(role="edge", data={"edge": edges})
            g.text(x, y, name, size=STEPS["caption"], fill=c.muted, family=t.name)

    def _track_line(self, canvas: Canvas, d: str, k: int) -> None:
        c, s = self.theme.colors, self.theme.strokes
        if k == 0:
            canvas.path(d, stroke=c.track, sw=s.track)
            return
        canvas.path(d, stroke=c.track, sw=4.0)  # track 2: two 1 px lines, 2 px apart
        canvas.path(d, stroke=c.canvas, sw=2.0)

    def _draw_tracked(self, c: _Conn) -> None:
        assert c.track is not None
        g = self.scene.group(role="link", data={"link": " ".join(c.links)})
        self._track_line(g, self._bridged(c) if self._stub_cuts(c) else c.path, c.track)
        colour = self.theme.colors.track
        if c.src.kind == "row":
            x, y = c.q0 or c.p0
            g.circle(x, y, DOT, fill=colour)
        if c.dst.kind == "row":
            x, y = c.q1 or c.p1
            g.circle(x, y, DOT, fill=colour)

    def _lit_sides(self) -> dict[str, dict[str, list[float]]]:
        """Group sides that a tracked line touches, with the rows that join the spine."""
        out: dict[str, dict[str, list[float]]] = {}
        for c in self.conns:
            if c.track is None:
                continue
            for tip in (c.src, c.dst):
                if tip.kind == "tip":
                    out.setdefault(tip.owner, {}).setdefault(tip.end, [])
        for _, member, row, side in self.spine_rows:
            gid = self.group_of[member]
            y = self._row_point(member, row, side)[1]
            out.setdefault(gid, {}).setdefault(side, []).append(y)
        return out

    def _row_point(self, node: str, row: str, end: str) -> Point:
        x, y = self.pos[node]
        port = self.geo[node].ports[f"{end}:{row}"]
        return (x + port.x, y + port.y)

    def _draw_spine_rows(self) -> None:
        for k, member, row, end in self.spine_rows:
            gid = self.group_of[member]
            spine = self.mark.spine(self.items[gid], end)
            x, y = self._row_point(member, row, end)
            g = self.scene.group(role="link", data={"link": self._links_at(row, end)})
            self._track_line(g, f"M{x:.2f},{y:.2f} L{spine:.2f},{y:.2f}", k)
            g.circle(x, y, DOT, fill=self.theme.colors.track)

    def _links_at(self, row: str, end: str) -> str:
        ids = [
            link
            for c in self.conns
            if c.track is not None
            for link in c.links
            if (self.model.link(link).source if end == "out" else self.model.link(link).target)
            == row
        ]
        return " ".join(dict.fromkeys(ids))

    def _tag(self, canvas: Canvas, x: float, y: float, k: int) -> None:
        c, t = self.theme.colors, self.theme.type
        g = canvas.group(role="tag")
        g.rect(x, y, TAG, TAG, fill=c.card, stroke=c.track, sw=1.25, rx=2)
        g.text(
            x + TAG / 2,
            y + 11,
            str(k + 1),
            size=STEPS["caption"],
            fill=c.ink,
            family=t.name,
            weight=600,
            anchor="middle",
        )

    def _draw_tags(self) -> None:
        for k, track in enumerate(self.tracks):
            rows = set(track.rows)
            for start in track.starts:
                node = self.nodes[start]
                drawn = [r.id for r in node.rows if r.id in rows and self._row_drawn(r.id)]
                if drawn:
                    for row in drawn:
                        rx, ry = self._row_point(start, row, "in")
                        self._tag(self.scene, rx - 6 - TAG, ry - TAG / 2, k)
                else:
                    # design: open. A track that starts at an operation: the tag beside its
                    # in end, clear of every line end and arrowhead (critic C3, item 13)
                    self._tag(self.scene, *self._start_tag(start), k)
            for row, track_k in sorted(self.tag_rows.items(), key=lambda r: self._row_order(r[0])):
                if track_k != k:
                    continue
                owner = row.rpartition("#")[0]
                rx, ry = self._row_point(owner, row, "out")
                self._tag(self.scene, rx + TAG_X, ry - TAG / 2, k)

    def _start_tag(self, node_id: str) -> Point:
        """Top left of the tag of a track that starts at an operation.

        Left of its in end, under the lowest line that enters it, else over the
        highest, else above the pill. The first place that no line comes
        within 2 px of. A tag never covers a line end or an arrowhead.
        """
        px, py = self.member_port(node_id, "in")
        ends = [c.p1[1] for c in self.conns if c.dst.owner == node_id and c.mode != "stub"]
        ends += [f.port[1] for f in self.in_flags if f.end[1] == node_id and f.port]
        x = px - 6 - TAG
        top = self.pos[node_id][1]
        spots = [(x, py - TAG / 2)] if not ends else []
        spots += [
            (x, max([py, *ends]) + HEAD_ARROW / 2 + 4),
            (x, min([py, *ends]) - HEAD_ARROW / 2 - 4 - TAG),
            (px + 4, top - TAG - 4),
        ]
        lines = self._line_parts()
        for spot in spots:
            box = Box(spot[0], spot[1], TAG, TAG)
            if not self._struck(lines, box, frozenset()):
                return spot
        return spots[-1]

    def _row_order(self, row: str) -> tuple[int, str]:
        return (self.order.get(row.rpartition("#")[0], 0), row)

    # ------------------------------------------------------------ stubs and flags

    def _draw_stub(self, c: _Conn) -> None:
        """A skip-band edge into a table: a line under the source, a named stub at the target."""
        colour, sw = self._edge_style()
        if c.track is not None:
            colour, sw = self.theme.colors.track, 1.5
        muted = self.theme.colors.muted
        family = self.theme.type.name
        size = STEPS["caption"]
        edge = self.model.edge(c.edges[0])
        a = self.items[c.src_item]
        texts = self._stub_texts(c.src_item)
        text = self._stub_text(edge.port, edge.target)
        k = texts.index(text) if text in texts else 0
        g = self._line_group(c)
        g.text(
            a.x + 10,
            a.y + a.base_h + STUB_LINE * (k + 1),
            text,
            size=size,
            fill=muted,
            family=family,
        )
        if not self._top_stub(c):
            return  # the target end is an in flag
        source = self._label(edge.source, "out", edge.target)
        name = f"{source} ({self._band_tag(a.band)})"
        if edge.port and self.full:
            name += f" · {edge.port}"
        into = [
            s
            for s in self.conns
            if s.mode == "stub" and s.dst.owner == c.dst.owner and self._top_stub(s)
        ]
        j = into.index(c)
        x, y = self.pos[c.dst.owner]
        sx = x + 18 + PITCH * (len(into) - 1 - j)  # stubs of one table step up, 14 px apart
        top = y - STUB - STUB_LINE * j
        g.line(sx, top, sx, y - HEAD_ARROW + 1, stroke=colour, sw=sw)
        g.arrow_head(sx, y, math.pi / 2, fill=colour, size=HEAD_ARROW)
        # design: open. The stub name sits right of the stub, so it never leaves the margin
        g.text(sx + 6, top + 10, name, size=size, fill=muted, family=family)

    def _line_group(self, conns: _Conn | list[_Conn]) -> Group:
        """The group of one drawn line: ``data-link`` for a tracked line, else ``data-edge``."""
        group = conns if isinstance(conns, list) else [conns]
        if group[0].track is not None:
            links = [link for c in group for link in c.links]
            return self.scene.group(role="link", data={"link": " ".join(dict.fromkeys(links))})
        edges = [e for c in group for e in c.edges]
        return self.scene.group(role="edge", data={"edge": " ".join(dict.fromkeys(edges))})

    def _flag_path(self, flag: _Flag, trim: float = 0.0) -> str:
        """The line between a flag and the point it names. Empty for a flag that touches."""
        if flag.port is None:
            return ""
        x, y, w = flag.x, flag.y, flag.w
        if flag.down:  # right to the port column, then down into the top port
            pts = [(x + w, y), (flag.port[0], y), flag.port]
            return _rounded(_trim(pts, trim))
        pts = [(x + w, y), flag.port] if flag.kind == "in" else [flag.port, (x, y)]
        if flag.dot is not None and flag.dot != flag.port:  # the shared row dot fans out
            pts = [*pts, flag.dot] if flag.kind == "in" else [flag.dot, *pts]
        return _curve(pts, trim)

    def _draw_flag(self, flag: _Flag) -> None:
        """An out flag points right. An in flag is notched on the left."""
        theme = self.theme
        col, t = theme.colors, theme.type
        on = flag.conns[0].track is not None
        stroke = col.track if on else col.edge
        sw = 1.5 if on else theme.strokes.edge
        g = self._line_group(flag.conns)
        x, y, w, h = flag.x, flag.y, flag.w, flag.h
        if flag.port is not None:
            path = self._flag_path(flag, HEAD_ARROW - 1 if flag.head else 0.0)
            if on:
                self._track_line(g, path, flag.conns[0].track or 0)
            else:
                g.path(path, stroke=col.edge, sw=self._edge_style()[1])
            if flag.head and flag.kind == "in":
                angle = math.pi / 2 if flag.down else 0.0
                g.arrow_head(flag.port[0], flag.port[1], angle, fill=stroke, size=HEAD_ARROW)
        if flag.dot is not None and on:
            g.circle(flag.dot[0], flag.dot[1], DOT, fill=stroke)
        if flag.kind == "out":
            pts = [
                (x, y - h / 2),
                (x + w - 6, y - h / 2),
                (x + w, y),
                (x + w - 6, y + h / 2),
                (x, y + h / 2),
            ]
            g.polygon(pts, fill=col.card, stroke=stroke, sw=sw)
            for k, line in enumerate(flag.lines or (flag.name,)):
                base = y - h / 2 + 11 + FLAG_H * k
                g.text(x + 6, base, line, size=STEPS["caption"], fill=col.ink, family=t.name)
            return
        pts = [(x, y - h / 2), (x + w, y - h / 2), (x + w, y + h / 2), (x, y + h / 2), (x + 6, y)]
        g.polygon(pts, fill=col.card, stroke=stroke, sw=sw)
        for k, line in enumerate(flag.lines or (flag.name,)):
            base = y - h / 2 + 11 + FLAG_H * k
            g.text(x + 10, base, line, size=STEPS["caption"], fill=col.ink, family=t.name)

    # ------------------------------------------------------------ footer

    def _draw_footer(self) -> float:
        theme = self.theme
        c, t = theme.colors, theme.type
        size = STEPS["caption"]
        rule = self.content_bottom + BAND_END
        g = self.scene.group(role="footer")
        g.line(MARGIN, rule + 0.5, self.W - MARGIN, rule + 0.5, stroke=c.hair, sw=1)
        y = rule + 18
        right = self.W - MARGIN
        label_w = max(self.caption_w(h) for h in ("Roles", "Rows", "Groups")) + 10
        x_items = MARGIN + label_w
        roles = self._roles_used()
        if roles:
            dims = list(self.model.dims)
            items = [
                (
                    theme.role(r).initial,
                    r + (", inferred" if role_inferred(r, dims) else ""),
                    theme.role(r).color,
                )
                for r in roles
            ]
            y = self._key_line(g, "Roles", items, y, x_items, right) + 18
        marks = self._marks_used()
        if marks:
            words = {**KEY_WORDS, "⊂": select_key_word(self.model, KEY_WORDS["⊂"])}
            items = [(m, words[m], c.ink) for m in marks]
            y = self._key_line(g, "Rows", items, y, x_items, right) + 18
        y = self._sentence_line(g, None, self._sentences(), y, x_items, right)
        y = self._sentence_line(g, "Groups", self._group_sentences(), y, x_items, right)
        sans = t.title
        for caveat in self.model.spec.caveats:  # document caveats stay at every detail level
            for line in wrap(caveat, right - MARGIN, size, sans):
                g.text(MARGIN, y, line, size=size, fill=c.ink, family=sans)
                y += 16
        for line in [*self._star_lines(), *self._check_counts(), *guard_lines(self.model)]:
            for part in wrap(line, right - MARGIN, size, sans):
                g.text(MARGIN, y, part, size=size, fill=c.muted, family=sans)
                y += 16
        for line in wrap(self._notice(), right - MARGIN, size, sans):
            g.text(MARGIN, y, line, size=size, fill=c.muted, family=sans)
            y += 16
        return y - 16

    def _sentence_line(
        self, g: Group, head: str | None, sentences: list[str], y: float, x0: float, right: float
    ) -> float:
        if not sentences:
            return y
        c, t = self.theme.colors, self.theme.type
        size = STEPS["caption"]
        if head:
            g.text(MARGIN, y, head, size=size, fill=c.muted, family=t.name)
        x = x0
        for sentence in sentences:
            for k, part in enumerate(wrap(sentence, right - x0, size, t.name)):
                w = self.caption_w(part)
                if k or (x > x0 and x + w > right):
                    y += 16
                    x = x0
                g.text(x, y, part, size=size, fill=c.muted, family=t.name)
                x += w + 14
        return y + 18

    def _key_line(
        self,
        g: Group,
        head: str,
        items: list[tuple[str, str, str]],
        y: float,
        x0: float,
        right: float,
    ) -> float:
        c, t = self.theme.colors, self.theme.type
        size = STEPS["caption"]
        g.text(MARGIN, y, head, size=size, fill=c.muted, family=t.name)
        x = x0
        for mark, word, colour in items:
            mark_w = text_width(mark, size, t.name, 600)
            need = mark_w + 4 + self.caption_w(word)
            if x > x0 and x + need > right:
                y += 16
                x = x0
            g.text(x, y, mark, size=size, fill=colour, family=t.name, weight=600)
            g.text(x + mark_w + 4, y, word, size=size, fill=c.muted, family=t.name)
            x += need + 14
        return y

    def _roles_used(self) -> list[str]:
        used = {
            r.role or "other"
            for n in self.model.nodes
            if not n.is_op
            for r in n.rows
            if r.kind == "dim"
        }
        return [r for r in ROLES if r in used]

    def _marks_used(self) -> list[str]:
        used: set[str] = set()
        for node in self.model.nodes:
            if node.is_op:
                continue
            for mark in self.facts[node.id].marks.values():
                if mark.entry:
                    used.add(mark.entry)
                if mark.source:
                    used.add(FROM_MARK)
                if mark.exit:
                    used.add("−")
        return [m for m in KEY_ORDER if m in used]

    def _sentences(self) -> list[str]:
        """The sentences of the Rows key."""
        out = []
        drawn = [n for n in self.model.nodes if not n.is_op]
        if self.full and any(r.kind == "var" for n in drawn for r in n.rows):
            out.append("Rows under a rule are variables.")
        if self.full and any(r.kind == "dim" for n in drawn for r in n.rows):
            out.append("Sizes are printed. ? is unknown.")
        call = self._call_line()
        if call:
            out.append(call)
        return out

    def _call_line(self) -> str | None:
        """The call-argument line of the footer, when a ``call:`` text prints.

        A ``call:`` record or a ``call:`` sublabel prints it (critic C3, item 8).
        Every layout words it by one rule: :func:`okasa.scene.parts.call_sentence`.
        """
        texts = [line.text for f in self.facts.values() for line in f.lines]
        texts += [g.sublabel or "" for g in self.model.groups if g.kind in _TYPES]
        texts += [g.sublabel or "" for g in self.model.groups if g.kind == "stage" and self.full]
        if not any(t.startswith("call:") for t in texts):
            return None
        return call_sentence(self.model)

    def _plan(self) -> dict[str, Any]:
        """The ``meta.plan`` mapping of a spec derived from a config, else empty."""
        plan = self.model.spec.meta.get("plan")
        return dict(plan) if isinstance(plan, dict) else {}

    def _is_plan(self) -> bool:
        """A plan: a spec derived from a config. Its spec carries ``meta.plan``."""
        return bool(self._plan())

    def _group_sentences(self) -> list[str]:
        """The Groups key: the disc sentence, then one line per group without a default."""
        one_of = [p for p in self.groups.values() if p.view.kind == "one_of"]
        one_of += [
            _GroupPlan(g, list(g.members), [], [])
            for g in self.model.groups
            if g.kind == "one_of" and g.id not in self.groups
        ]
        if not one_of:
            return []
        marked = {gid for gid in (g.view.id for g in one_of) if self._has_disc(gid)}
        plan = self._is_plan()
        out = [PLAN_DISC_SENTENCE if plan else DISC_SENTENCE] if marked else []
        for g in one_of:
            if g.view.id in marked:
                continue
            title = g.view.title
            out.append(
                f"The config does not choose {title}."
                if plan
                else f"No default is stated for {title}."
            )
        return out

    def _has_disc(self, group_id: str) -> bool:
        group = next(g for g in self.model.groups if g.id == group_id)
        return any(self.facts[m].disc for m in group.members if m in self.facts)

    def _star_lines(self) -> list[str]:
        """The footer line of each place that states a printed size."""
        if not self.full:
            return []
        sources = size_sources(self.model)
        shown = {
            row.rpartition("#")[2]
            for n in self.model.nodes
            if not n.is_op
            for row in self.facts[n.id].stars
        }
        by_place: dict[str, list[str]] = {}
        for name, place in sources.items():
            if name in shown:
                by_place.setdefault(place, []).append(name)
        if not by_place:
            return []
        if len(by_place) == 1 and len(next(iter(by_place.values()))) == 1:
            place = next(iter(by_place))
            return [f"{STAR} stated in {place}, not read from the data or the config."]
        return [
            f"{STAR} {', '.join(names)}: stated in {place}, not read from the data or the config."
            for place, names in by_place.items()
        ]

    def _check_counts(self) -> list[str]:
        """The checks line of a plan: counts by status (critic C3, N7).

        It says that ``ok`` means the config checks passed and that no file was
        read, unless the plan was made with ``--inspect``. A spec without
        checks prints no line.
        """
        checks = list(getattr(self.model, "checks", ()) or ())
        if not self._is_plan() or not checks:
            return []
        if is_document(getattr(self.model, "plan", None)):
            return []  # a document has no config checks: the badge says what was read
        counts = ", ".join(
            f"{sum(c.status == s for c in checks)} {s}" for s in ("ok", "warn", "fail", "unknown")
        )
        read = self._plan().get("inspect") is True or any(
            getattr(n, "bound", None) is not None for n in self.model.nodes
        )
        return [f"Checks of the config: {counts}." + ("" if read else " No file was read.")]

    def _notice(self) -> str:
        """The notice line of the footer. A plan names its config file."""
        spec = self.model.spec
        prov = spec.provenance
        if self._plan():  # the sentence every layout prints for a plan
            return f"Schematic. {NOTICE_SENTENCE} {plan_sentence(self.model)}"
        # design: open. The model does not record its file yet. The notice names the id then
        source = getattr(self.model, "spec_file", None) or getattr(spec, "spec_file", None)
        text = f"Schematic. {NOTICE_SENTENCE} Source: {source or f'spec {spec.id}'}"
        if prov is not None and prov.repository and prov.commit:
            text += f", following {prov.repository} at {prov.commit[:7]}"
        return text + "."


def _key_order(key: tuple[Any, ...]) -> tuple[str, ...]:
    """Sort key of an end key, for a stable order of work."""
    return tuple("" if v is None else str(v) for v in key)


def _shared(
    members: list[str], links: dict[str, list[str]], inside: set[str], model: SemanticModel
) -> list[str]:
    """Nodes outside the group that every member links to, in flow order."""
    sets = [set(links[m]) - inside for m in members]
    common = set.intersection(*sets) if sets else set()
    return [n.id for n in model.nodes if n.id in common]
