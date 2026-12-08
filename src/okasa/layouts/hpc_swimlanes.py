"""Swimlanes by place: where the data lives at each step and what moves between tiers.

Lanes run across the page: the storage tiers that occur, then compute, then
scratch. Steps run left to right. Jobs sit in the compute lane. Data sits in the
lane of its tier. A line that joins a tier to another tier is a movement.
"""

from __future__ import annotations

import heapq
import itertools
import math
import re
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from okasa.layouts import Layout, register
from okasa.scene.execparts import (
    TIME_NOTE,
    data_line,
    dependency_meaning,
    drawn_times,
    exec_key,
    has_fan,
    run_summary,
    run_time,
    time_items,
    wrap_tokens,
)
from okasa.scene.parts import (
    LABEL_OFFSET,
    SIZE,
    dependency_edge,
    dependency_label_box,
    dim_chip,
    footer,
    group_frame,
    legend,
    op_symbol,
    paragraph,
    resource_marks,
    status_mark,
    title_block,
)
from okasa.scene.primitives import Box, Canvas, Group, Scene, Span
from okasa.scene.shapes import draw_shape, folder_tab, shape_inset
from okasa.scene.text import ellipsize, text_width
from okasa.scene.wires import WIRE_RADIUS
from okasa.semantics.model import Dim, EdgeView, NodeView, SemanticModel
from okasa.spec.execution import RunSet
from okasa.themes import Theme

Point = tuple[float, float]

MARGIN = 32.0
NATURAL_MAX = 1440.0
CARD_W = {"full": 180.0, "minimal": 156.0}
CARD_MIN = {"full": 144.0, "minimal": 136.0}
LANE_W = {"full": 100.0, "minimal": 92.0}
LANE_W_NARROW = 96.0
PAD_TOP = 26.0
PAD_BOTTOM = 26.0
PAD_TOP_FRAME = 42.0
LANE_GAP = 14.0
LEVEL_GAP = 16.0
GRID = 13.0  # distance between two lines that run side by side: more than 12 px
NEAR = 12.5  # two parallel lines of different edges closer than this count as one corridor
STUB = 10.0
GUTTER_MIN = 56.0
STRIP_ONE = (30.0, 8.0)  # left and right strip of a figure with one block
STRIP_MANY = (58.0, 58.0)
HEAVY = 1.8
THIN = 1.0
WRITE_DASH = "4 3"
HEAVY_DASH = "6 4"
BRACKET_ROW = 22.0
HEADER = (
    "Where the data lives. {n} between storage tiers. "
    "Describes how the steps run. Nothing is submitted."
)
HEAVY_RULE = "Heavy line: a job moves data from one storage tier to another."
TIERS_ABOVE = ("project", "home", "archive")
LANE_TITLE = {"compute": "compute", "none": "storage not stated"}
_SMALL = SIZE["small"]
_LABEL = SIZE["label"]
_SYM_R = 10.0
_STATUS = 16.0
_DIRS: tuple[Point, ...] = ((1.0, 0.0), (-1.0, 0.0), (0.0, 1.0), (0.0, -1.0))
_OUT = {"right": (1.0, 0.0), "left": (-1.0, 0.0), "bottom": (0.0, 1.0), "top": (0.0, -1.0)}
_ARRIVE = {k: (-v[0], -v[1]) for k, v in _OUT.items()}
_OPPOSITE = {"right": "left", "left": "right", "bottom": "top", "top": "bottom"}

#: Room under the text of a project or archive cylinder: its tier mark is a band near the base.
TIER_MARK = 12.0


def _is_job(node: NodeView) -> bool:
    return node.is_op or (node.is_external and node.exec is not None)


def _lane_of(node: NodeView) -> str:
    if _is_job(node):
        return "compute"
    s = node.storage
    if s is not None and s.tier in ("project", "home", "archive", "scratch"):
        return str(s.tier)
    return "none"


def _lh(size: float) -> float:
    return size * 1.32


_GLUE = "\u2060"
_UNIT = re.compile(r"(?<=\d) (?=[A-Za-z%]{1,12}\b)")
_AFTER_UNIT = re.compile(r"(?<=\d\u2060[hm]) (?=\d)")


def _wrap(
    text: str,
    width: float,
    size: float,
    family: str = "sans",
    weight: int = 400,
    max_lines: int | None = None,
) -> list[str]:
    """Wrap with ``wrap_tokens`` and keep a number with its unit on one line."""
    glued = _AFTER_UNIT.sub(_GLUE, _UNIT.sub(_GLUE, text))
    lines = wrap_tokens(glued, width, size, family, weight, max_lines)
    return [line.replace(_GLUE, " ") for line in lines]


@dataclass
class _Item:
    node: NodeView
    job: bool
    lane: str
    col: int
    order: int
    branch: bool = False
    level: int = 0
    kind: str = "card"
    w: float = 0.0
    h: float = 0.0
    block: int = 0
    box: Box = field(default_factory=lambda: Box(0.0, 0.0, 0.0, 0.0))

    @property
    def id(self) -> str:
        return self.node.id


@dataclass
class _Block:
    c0: int
    c1: int
    top: float = 0.0
    lanes_top: float = 0.0
    bottom: float = 0.0
    brackets: int = 0
    lane_box: dict[str, Box] = field(default_factory=dict)
    col_x: dict[int, float] = field(default_factory=dict)


# measuring and painting -------------------------------------------------------------------


class _Paint:
    """Paints the compact job card and the data shape. One code path for size and drawing."""

    def __init__(
        self,
        theme: Theme,
        detail: str,
        runs: RunSet | None,
        dims: dict[str, Dim],
        plan: Any = None,
    ) -> None:
        self.theme = theme
        self.full = detail == "full"
        self.runs = runs
        self.dims = dims
        self.plan = plan

    def para(
        self,
        cv: Canvas,
        x: float,
        top: float,
        text: str,
        width: float,
        *,
        size: float = _SMALL,
        fill: str,
        family: str = "sans",
        weight: int = 400,
        italic: bool = False,
        max_lines: int | None = None,
    ) -> float:
        lines = _wrap(text, max(width, 30.0), size, family, weight, max_lines)
        for i, line in enumerate(lines):
            cv.text(
                x,
                top + size * 0.95 + i * _lh(size),
                line,
                size=size,
                fill=fill,
                family=family,
                weight=weight,
                italic=italic,
            )
        return top + len(lines) * _lh(size)

    @staticmethod
    def job_kind(node: NodeView) -> str:
        if node.exec is None:
            return "pill"
        return "stack" if node.exec.array is not None else "folder"

    @staticmethod
    def job_name(node: NodeView) -> str:
        e = node.exec
        return e.job if e is not None and e.job else node.id

    def job_body(
        self, cv: Canvas, node: NodeView, kind: str, x: float, top: float, cw: float, w: float
    ) -> float:
        c = self.theme.colors
        e = node.exec
        y = top
        name = self.job_name(node)
        if kind == "stack" and e is not None and e.array is not None:
            for line in _wrap(name, cw - _STATUS, _LABEL, "sans", 700):
                cv.text(x, y + _LABEL, line, size=_LABEL, fill=c.ink, weight=700)
                y += _lh(_LABEL)
            text = f"array {e.array.text.replace('%', ' %')}"
            cv.text(x, y + _SMALL + 1, text, size=_SMALL, fill=c.ink, family="mono", weight=600)
            y += _lh(_SMALL) + 3
        elif kind == "folder":
            tab = folder_tab(Box(0.0, 0.0, w, 80.0))
            if ellipsize(name, tab.w - 16, _SMALL, "sans", 600) != name:
                y = self.para(cv, x, y, name, cw - _STATUS, fill=c.muted, weight=600) + 2
        y = self.op_row(cv, node, x, y, cw, first=(y == top))
        if kind == "pill":
            cv.text(x, y + _SMALL, "no execution stated", size=_SMALL, fill=c.muted)
            return y + _lh(_SMALL)
        if e is None:
            return y
        if self.full and e.array is not None:
            size = "?" if e.array.size is None else f"{e.array.size:,}"
            text = f"{size} tasks" + (f", {e.array.throttle} at a time" if e.array.throttle else "")
            cv.text(x, y + _SMALL + 1, text, size=_SMALL, fill=c.ink)
            y += _lh(_SMALL) + 2
        if self.full:
            y = self.exec_rows(cv, node, x, y, cw)
        return y

    def op_row(
        self, cv: Canvas, node: NodeView, x: float, y: float, cw: float, first: bool
    ) -> float:
        c = self.theme.colors
        symbol = node.symbol if node.is_op else ""
        indent = 0.0
        half = 0.0
        if symbol:
            size = 16.0 if len(symbol) <= 1 else 14.0
            half = max(_SYM_R, text_width(symbol, size, "serif") / 2 + 6)
            indent = 2 * half + 6
        lines = _wrap(
            node.label, max(cw - indent - (_STATUS if first else 0), 40), _LABEL, "sans", 600
        )
        height = max(2 * _SYM_R if symbol else 0.0, len(lines) * _lh(_LABEL))
        if symbol:
            op_symbol(cv, x + half, y + height / 2, symbol, self.theme, r=_SYM_R)
        for i, line in enumerate(lines):
            top = y + (height - len(lines) * _lh(_LABEL)) / 2
            cv.text(
                x + indent,
                top + _LABEL * 0.95 + i * _lh(_LABEL),
                line,
                size=_LABEL,
                fill=c.ink,
                weight=600,
            )
        return y + height + 3

    def exec_rows(self, cv: Canvas, node: NodeView, x: float, y: float, cw: float) -> float:
        c = self.theme.colors
        e = node.exec
        if e is None:
            return y
        if e.container is not None:
            tag = " · ".join(p for p in (e.container.runtime, e.container.image) if p)
            if tag:
                y = self.para(cv, x, y, tag, cw, fill=c.muted, family="mono", weight=600) + 1
        res = e.resources
        note = run_time(node.id, self.runs, self.plan)
        if res is not None or note is not None:
            mem = (
                res.mem
                if res is not None and res.mem is not None
                else (f"{res.mem_per_cpu}/cpu" if res is not None and res.mem_per_cpu else None)
            )
            time, time_of, rss = time_items(note, res.time if res is not None else None)
            used = resource_marks(
                cv, x, y, self.theme,
                cpus=res.cpus_per_task if res is not None else None,
                mem=mem, rss=rss, time=time, time_of=time_of,
                gres=res.gres if res is not None else None, width=cw,
            )  # fmt: skip
            y += used + (2 if used else 0)
        records = [r for r in self.runs.records if r.node == node.id] if self.runs else []
        line = run_summary(records, bool(self.runs and self.runs.synthetic), times=note is None)
        if line:
            y = self.para(cv, x, y + 2, line, cw, fill=c.muted)
        return y

    def measure_job(self, node: NodeView, w: float) -> float:
        kind = self.job_kind(node)
        inset = shape_inset(kind, w, 100.0)
        x, top, cw = inset[0], inset[1], w - inset[0] - inset[2]
        bottom = self.job_body(Group(), node, kind, x, top, cw, w)
        return max(60.0 if kind == "pill" else 76.0, bottom + inset[3])

    def draw_job(self, cv: Canvas, node: NodeView, box: Box) -> None:
        kind = self.job_kind(node)
        c = self.theme.colors
        draw_shape(cv, kind, box, self.theme)
        inset = shape_inset(kind, box.w, box.h)
        if kind == "folder":
            tab = folder_tab(box)
            name = self.job_name(node)
            if ellipsize(name, tab.w - 16, _SMALL, "sans", 600) == name:
                cv.text(tab.x + 9, tab.y + tab.h / 2 + 4, name, size=_SMALL, fill=c.ink, weight=600)
        self.job_body(
            cv, node, kind, box.x + inset[0], box.y + inset[1], box.w - inset[0] - inset[2], box.w
        )

    def store_body(
        self, cv: Canvas, node: NodeView, x: float, top: float, cw: float, cylinder: bool
    ) -> float:
        c = self.theme.colors
        y = top
        first = cw - (0.0 if cylinder else _STATUS)
        for i, line in enumerate(_wrap(node.label, first, _LABEL, "sans", 600)):
            cv.text(x, y + _LABEL * 0.95, line, size=_LABEL, fill=c.ink, weight=600)
            y += _lh(_LABEL)
            if i == 0:
                first = cw
        if node.dims:
            y = self.chips(cv, x, y + 15, node.dims, cw) - 4
        s = node.storage
        if self.full and s is not None and s.path:
            y = self.para(cv, x, y + 3, s.path, cw, fill=c.muted, family="mono", max_lines=3)
        return y

    def chips(self, cv: Canvas, x: float, y: float, dims: Sequence[Dim], width: float) -> float:
        """Draw dimension chips. Minimal drops sizes but keeps the mark of an unknown size."""
        font = _SMALL
        line = font + 13
        cx, cy = x, y
        for dim in dims:
            sized = self.full or dim.size is None
            label = f"{dim.name} {dim.size_text}" if sized else dim.name
            w = font + 3 + text_width(label, font, "mono", 600) + 11
            if cx > x and cx + w > x + width:
                cx, cy = x, cy + line
            dim_chip(cv, cx, cy, dim, self.theme, size=sized, font=font)
            cx += w + 5.0
        return cy + line - font + 2

    def measure_store(self, node: NodeView, w: float) -> float:
        cyl = node.storage is not None and _lane_of(node) != "none"
        inset = shape_inset("cylinder" if cyl else "card", w, 70.0)
        bottom = self.store_body(Group(), node, inset[0], inset[1], w - inset[0] - inset[2], cyl)
        tier = node.storage.tier if cyl and node.storage is not None else None
        low = TIER_MARK if tier in ("project", "archive") else 0.0  # the tier mark sits low
        return max(56.0 if cyl else 44.0, bottom + inset[3] + low)

    def draw_store(self, cv: Canvas, node: NodeView, box: Box) -> None:
        cyl = node.storage is not None and _lane_of(node) != "none"
        shape = "cylinder" if cyl else "card"
        tier = node.storage.tier if cyl and node.storage is not None else None
        draw_shape(cv, shape, box, self.theme, tier=tier)
        inset = shape_inset(shape, box.w, box.h)
        self.store_body(
            cv, node, box.x + inset[0], box.y + inset[1], box.w - inset[0] - inset[2], cyl
        )


# routing ----------------------------------------------------------------------------------


def _poly(points: Sequence[Point], radius: float = WIRE_RADIUS) -> str:
    pts = list(points)
    parts = [f"M{pts[0][0]:.2f},{pts[0][1]:.2f}"]
    for i in range(1, len(pts) - 1):
        (x0, y0), (x1, y1), (x2, y2) = pts[i - 1], pts[i], pts[i + 1]
        d1, d2 = math.hypot(x1 - x0, y1 - y0), math.hypot(x2 - x1, y2 - y1)
        r = min(radius, d1 / 2, d2 / 2)
        if r < 0.5:
            parts.append(f"L{x1:.2f},{y1:.2f}")
            continue
        ax, ay = x1 - (x1 - x0) / d1 * r, y1 - (y1 - y0) / d1 * r
        bx, by = x1 + (x2 - x1) / d2 * r, y1 + (y2 - y1) / d2 * r
        parts.append(f"L{ax:.2f},{ay:.2f} Q{x1:.2f},{y1:.2f} {bx:.2f},{by:.2f}")
    parts.append(f"L{pts[-1][0]:.2f},{pts[-1][1]:.2f}")
    return " ".join(parts)


def _backwards(points: Sequence[Point]) -> list[tuple[Point, Point]]:
    """The segments of a polyline from its end to its start, each read backwards."""
    return [(b, a) for a, b in reversed(list(itertools.pairwise(points)))]


def _clean(points: Sequence[Point]) -> list[Point]:
    """Drop repeated points and the middle points of straight runs."""
    out: list[Point] = []
    for p in points:
        if out and abs(out[-1][0] - p[0]) < 0.01 and abs(out[-1][1] - p[1]) < 0.01:
            continue
        out.append(p)
    i = 1
    while i < len(out) - 1:
        a, b, c = out[i - 1], out[i], out[i + 1]
        same_x = abs(a[0] - b[0]) < 0.01 and abs(b[0] - c[0]) < 0.01
        same_y = abs(a[1] - b[1]) < 0.01 and abs(b[1] - c[1]) < 0.01
        if same_x or same_y:
            del out[i]
        else:
            i += 1
    return out


def _hits(a: Point, b: Point, box: Box) -> bool:
    """True when the axis-parallel segment a-b enters the inside of box."""
    x0, x1 = sorted((a[0], b[0]))
    y0, y1 = sorted((a[1], b[1]))
    return (
        x0 < box.x2
        and x1 > box.x
        and y0 < box.y2
        and y1 > box.y
        and ((x1 - x0 > 0 and box.y < y0 < box.y2) or (y1 - y0 > 0 and box.x < x0 < box.x2))
    )


class _Router:
    """Orthogonal routes on a grid of free lines. Avoids boxes, reuses nothing already drawn."""

    def __init__(self, many: bool) -> None:
        self.boxes: list[tuple[str, Box]] = []
        self.labels: list[Box] = []
        self.own: dict[str, Box] = {}
        self.base_x: list[float] = []
        self.base_y: list[float] = []
        self.used_h: list[tuple[float, float, float]] = []
        self.used_v: list[tuple[float, float, float]] = []
        self.light = many

    def usage(self, a: Point, b: Point) -> float:
        """Cost of a step. A line beside or on a line of another edge is a shared corridor."""
        cost = 0.0
        if abs(a[1] - b[1]) < 0.01:
            y, (x0, x1) = a[1], sorted((a[0], b[0]))
            for uy, lo, hi in self.used_h:
                d = abs(uy - y)
                if d < NEAR:
                    cost += (12.0 if d < 0.6 else 7.0) * max(0.0, min(hi, x1) - max(lo, x0))
            if not self.light:
                cost += 15.0 * sum(1 for ux, lo, hi in self.used_v if x0 < ux < x1 and lo < y < hi)
        else:
            x, (y0, y1) = a[0], sorted((a[1], b[1]))
            for ux, lo, hi in self.used_v:
                d = abs(ux - x)
                if d < NEAR:
                    cost += (12.0 if d < 0.6 else 7.0) * max(0.0, min(hi, y1) - max(lo, y0))
            if not self.light:
                cost += 15.0 * sum(1 for uy, lo, hi in self.used_h if y0 < uy < y1 and lo < x < hi)
        return cost

    def commit(self, pts: Sequence[Point]) -> None:
        for a, b in itertools.pairwise(pts):
            if abs(a[1] - b[1]) < 0.01:
                self.used_h.append((a[1], min(a[0], b[0]), max(a[0], b[0])))
            else:
                self.used_v.append((a[0], min(a[1], b[1]), max(a[1], b[1])))

    def obstacles(self, own: Sequence[str], window: Box) -> list[Box]:
        out: list[Box] = []
        for key, b in self.boxes:
            if not b.overlaps(window):
                continue
            if key in own:
                o = self.own.get(key, b)
                out.append(Box(o.x + 0.5, o.y + 0.5, o.w - 1, o.h - 1))
            else:
                out.append(b.grown(3.0))
        out += [b.grown(3.0) for b in self.labels if b.overlaps(window)]
        return out

    def route(
        self,
        s: Point,
        sdir: Point,
        g: Point,
        gdir: Point,
        *,
        own: Sequence[str],
        window: Box,
        extra_x: Sequence[float] = (),
        extra_y: Sequence[float] = (),
        stub_s: float = STUB,
        stub_g: float = STUB,
    ) -> tuple[float, list[Point]] | None:
        """Route from s (leaving along sdir) to g (arriving along gdir). Return cost and points."""
        s2 = (s[0] + sdir[0] * stub_s, s[1] + sdir[1] * stub_s)
        g2 = (g[0] - gdir[0] * stub_g, g[1] - gdir[1] * stub_g)
        obst = self.obstacles(own, window)
        for a, b in ((s, s2), (g2, g)):
            if any(_hits(a, b, o) for o in obst):
                return None
        xs = sorted(
            {round(x, 2) for x in (*self.base_x, *extra_x, s[0], s2[0], g[0], g2[0])
             if window.x - 1 <= x <= window.x2 + 1}
        )  # fmt: skip
        ys = sorted(
            {round(y, 2) for y in (*self.base_y, *extra_y, s[1], s2[1], g[1], g2[1])
             if window.y - 1 <= y <= window.y2 + 1}
        )  # fmt: skip
        found = self._search(s2, g2, xs, ys, obst)
        if found is None:
            return None
        cost, pts = found
        return cost + 2 * STUB, _clean([s, *pts, g])

    def _search(
        self, s: Point, g: Point, xs: list[float], ys: list[float], obst: list[Box]
    ) -> tuple[float, list[Point]] | None:
        xi = {x: i for i, x in enumerate(xs)}
        yi = {y: i for i, y in enumerate(ys)}
        start = (xi[round(s[0], 2)], yi[round(s[1], 2)])
        goal = (xi[round(g[0], 2)], yi[round(g[1], 2)])
        blocked: dict[tuple[int, int, int, int], bool] = {}

        def is_blocked(i: int, j: int, ni: int, nj: int) -> bool:
            key = (i, j, ni, nj)
            if key not in blocked:
                a, b = (xs[i], ys[j]), (xs[ni], ys[nj])
                blocked[key] = any(_hits(a, b, o) for o in obst)
            return blocked[key]

        def h(i: int, j: int) -> float:
            return abs(xs[i] - xs[goal[0]]) + abs(ys[j] - ys[goal[1]])

        best: dict[tuple[int, int, int], float] = {(start[0], start[1], 4): 0.0}
        parent: dict[tuple[int, int, int], tuple[int, int, int]] = {}
        heap: list[tuple[float, int, tuple[int, int, int]]] = [
            (h(*start), 0, (start[0], start[1], 4))
        ]
        counter = 0
        steps = 0
        while heap and steps < 30000:
            _, _, state = heapq.heappop(heap)
            i, j, d = state
            steps += 1
            if (i, j) == goal:
                pts = [(xs[i], ys[j])]
                while state in parent:
                    state = parent[state]
                    pts.append((xs[state[0]], ys[state[1]]))
                pts.reverse()
                return best[(i, j, d)], pts
            cost0 = best[state]
            for dd, (dx, dy) in enumerate(_DIRS):
                if d != 4 and dd // 2 == d // 2 and dd != d:
                    continue  # no turn back
                ni, nj = i + int(dx), j + int(dy)
                if not (0 <= ni < len(xs) and 0 <= nj < len(ys)) or is_blocked(i, j, ni, nj):
                    continue
                a, b = (xs[i], ys[j]), (xs[ni], ys[nj])
                step = abs(b[0] - a[0]) + abs(b[1] - a[1])
                cost = cost0 + step + (22.0 if d not in (4, dd) else 0.0) + self.usage(a, b)
                key = (ni, nj, dd)
                if cost < best.get(key, 1e18):
                    best[key] = cost
                    parent[key] = state
                    counter += 1
                    heapq.heappush(heap, (cost + h(ni, nj), counter, key))
        return None


# the layout -------------------------------------------------------------------------------


@register("hpc-swimlanes")
class HpcSwimlanes(Layout):
    """Swimlanes by place: data by storage tier, jobs in compute, movements between tiers."""

    supports = {"flow"}
    needs = {"exec"}
    options = {"lanes": "tier", "legend": True}

    def build(self, model: SemanticModel, *, detail: str, theme: Theme) -> Scene:
        if self.opt["lanes"] != "tier":
            raise ValueError(
                f"the option lanes must be 'tier', not {self.opt['lanes']!r}. "
                "Other values, such as 'job', are not available yet"
            )
        return _Builder(self, model, detail, theme).build()


class _Builder:
    def __init__(self, layout: HpcSwimlanes, model: SemanticModel, detail: str, theme: Theme):
        self.layout = layout
        self.model = model
        self.detail = detail
        self.full = detail == "full"
        self.theme = theme
        self.scene = Scene(theme=theme, title=model.title)
        self.dims: dict[str, Dim] = {d.name: d for d in model.dims}
        self.paint = _Paint(theme, detail, model.runs, self.dims, model.plan)
        self.limit = layout.width or NATURAL_MAX
        self.narrow = layout.width is not None and layout.width < 900
        self.lane_w = LANE_W_NARROW if self.narrow else LANE_W[detail]
        self.card_w = CARD_W[detail]
        self.edges = [e for e in model.edges if e.kind != "reference" and e.source != e.target]
        self.items: dict[str, _Item] = {}
        self.lanes: list[str] = []
        self.blocks: list[_Block] = []
        self.gutters: dict[int, float] = {}
        self.left = STRIP_ONE[0]
        self.right = STRIP_ONE[1]
        self.band_w = 0.0
        self.router = _Router(len(model.nodes) > 60)
        self.slots: dict[tuple[str, str, str], int] = {}
        self.moves: list[tuple[str, str, str]] = []
        self.strong: set[tuple[str, str]] = set()
        self.move_text: dict[tuple[str, str], list[str]] = {}
        self.gaps: list[list[float]] = []
        self.cross_k = 0
        self.cross_chan: dict[tuple[str, str], tuple[int, int]] = {}
        self.own_h: set[tuple[float, float, float]] = set()
        self.own_v: set[tuple[float, float, float]] = set()
        self.cross_ends: dict[tuple[str, str], tuple[list[Point], list[Point]]] = {}

    # planning ---------------------------------------------------------------------------

    def _plan(self) -> None:
        model = self.model
        jobs = {n.id for n in model.nodes if _is_job(n)}
        preds: dict[str, list[str]] = {}
        succs: dict[str, list[str]] = {}
        for e in self.edges:
            preds.setdefault(e.target, []).append(e.source)
            succs.setdefault(e.source, []).append(e.target)
        col: dict[str, int] = {}
        for n in model.nodes:
            vals = [col[p] for p in preds.get(n.id, []) if p in col]
            if n.id in jobs:
                col[n.id] = 1 + max(vals) if vals else 0
            elif vals:
                col[n.id] = min(vals)
        for n in reversed(model.nodes):
            if n.id not in col:
                vals = [col[s] for s in succs.get(n.id, []) if s in col]
                col[n.id] = min(vals) if vals else 0
        branch: set[str] = set()
        for j in jobs:
            deps = [e for e in self.edges if e.target == j and e.kind == "control" and e.dependency]
            if deps and all(e.dependency == "afternotok" for e in deps):
                branch.add(j)
        for n in model.nodes:
            if n.id not in jobs:
                made = [p for p in preds.get(n.id, []) if p in jobs]
                if made and all(p in branch for p in made):
                    branch.add(n.id)
        col = self._branch_columns(col, branch, jobs, preds)
        for k, n in enumerate(model.nodes):
            self.items[n.id] = _Item(n, n.id in jobs, _lane_of(n), col[n.id], k, n.id in branch)
        cells: dict[tuple[str, int], list[_Item]] = {}
        for it in self.items.values():
            cells.setdefault((it.lane, it.col), []).append(it)
        for members in cells.values():
            members.sort(key=lambda i: (i.branch, i.order))
            for level, it in enumerate(members):
                it.level = level
        self._branch_rows()
        present = {it.lane for it in self.items.values()}
        self.lanes = [t for t in TIERS_ABOVE if t in present]
        self.lanes += [lane for lane in ("compute", "scratch", "none") if lane in present]
        self._fit(max(i.col for i in self.items.values()) + 1)
        for it in self.items.values():
            self._size(it)

    def _fit(self, ncols: int) -> None:
        """Take the widest card that gives the fewest blocks."""
        best: tuple[int, float] | None = None
        width = CARD_W[self.detail]
        while width >= CARD_MIN[self.detail]:
            self.card_w = width
            blocks = len(self._breaks(ncols))
            if best is None or blocks < best[0]:
                best = (blocks, width)
            width -= 4.0
        assert best is not None
        self.card_w = best[1]

    @staticmethod
    def _branch_columns(
        col: dict[str, int], branch: set[str], jobs: set[str], preds: dict[str, list[str]]
    ) -> dict[str, int]:
        """Move a branch, the jobs reached by ``afternotok`` and what they write, to own columns.

        A branch sits right of the job it hangs from. Everything after that job moves
        right by the width of the branch, so no line of the branch comes back across the
        main line.
        """
        root: dict[str, int] = {}
        for node in sorted((n for n in branch if n in jobs), key=lambda n: (col[n], n)):
            parents = [p for p in preds.get(node, []) if p in jobs]
            main = [col[p] for p in parents if p not in branch]
            inherited = [root[p] for p in parents if p in root]
            root[node] = max(main) if main else (max(inherited) if inherited else col[node] - 1)
        for node in sorted(branch - set(root)):
            made = [root[p] for p in preds.get(node, []) if p in root]
            root[node] = max(made) if made else col[node] - 1
        width: dict[int, int] = {}
        for node, at in root.items():
            width[at] = max(width.get(at, 1), col[node] - at)
        out: dict[str, int] = {}
        for node, c in col.items():
            if node in root:
                at = root[node]
                shift = sum(w for r, w in width.items() if r < at)
                out[node] = c + shift
            else:
                out[node] = c + sum(w for r, w in width.items() if r + 1 <= c)
        return out

    def _branch_rows(self) -> None:
        """Put the branch jobs on their own row of the compute lane, below the main row."""
        rows = [it for it in self.items.values() if it.lane == "compute" and it.job]
        if not any(it.branch for it in rows):
            return
        for it in rows:
            it.level = it.level if it.branch else it.level + 1

    def _size(self, it: _Item) -> None:
        it.w = self.card_w
        if it.job:
            it.kind = _Paint.job_kind(it.node)
            it.h = self.paint.measure_job(it.node, it.w)
        else:
            it.kind = "cylinder" if _lane_of(it.node) != "none" else "card"
            it.h = self.paint.measure_store(it.node, it.w)

    def _movements(self) -> None:
        """Find the jobs that read from one tier and write to another."""
        tiers = {i.id: i.lane for i in self.items.values() if not i.job}
        known = ("project", "home", "archive", "scratch")
        for it in self.items.values():
            if not it.job:
                continue
            reads = [e for e in self.edges if e.target == it.id and tiers.get(e.source) in known]
            writes = [e for e in self.edges if e.source == it.id and tiers.get(e.target) in known]
            ta_list = list(dict.fromkeys(tiers[e.source] for e in reads))
            tb_list = list(dict.fromkeys(tiers[e.target] for e in writes))
            for ta in ta_list:
                for tb in tb_list:
                    if ta == tb:
                        continue
                    self.moves.append((it.id, ta, tb))
                    for e in reads:
                        if tiers[e.source] == ta:
                            self.strong.add((e.source, e.target))
                    first = True
                    for e in writes:
                        if tiers[e.target] == tb:
                            self.strong.add((e.source, e.target))
                            if first:
                                self.move_text.setdefault((e.source, e.target), []).append(
                                    f"{ta} → {tb}"
                                )
                                first = False

    # columns, blocks and positions ------------------------------------------------------

    def _gutter_need(self) -> dict[int, float]:
        need: dict[int, float] = {}
        mono = _SMALL
        for e in self.edges:
            if not e.dependency:
                continue
            a, b = self.items[e.source], self.items[e.target]
            if b.col - a.col != 1:
                continue
            tw = text_width(e.dependency, mono, "mono")
            if a.lane == b.lane and a.level == b.level:
                lw = tw + 8 + (14 if e.dependency == "afternotok" else 0)
                width = lw + 12
            else:
                width = tw + 8 + 30
            need[a.col] = max(need.get(a.col, GUTTER_MIN), width)
        return need

    def _breaks(self, ncols: int) -> list[tuple[int, int]]:
        need = self._gutter_need()
        self.gutters = {c: min(need.get(c, GUTTER_MIN), 130.0) for c in range(ncols)}

        def span(a: int, b: int) -> float:
            return (b - a) * self.card_w + sum(self.gutters[c] for c in range(a, b - 1))

        total = 2 * MARGIN + self.lane_w + STRIP_ONE[0] + STRIP_ONE[1] + span(0, ncols)
        if total <= self.limit + 0.5:
            self.left, self.right = STRIP_ONE
            return [(0, ncols)]
        self.left, self.right = STRIP_MANY
        avail = self.limit - 2 * MARGIN - self.lane_w - self.left - self.right
        out: list[tuple[int, int]] = []
        a = 0
        while a < ncols:
            b = a + 1
            while b < ncols and span(a, b + 1) <= avail:
                b += 1
            out.append((a, b))
            a = b
        return out

    def _layout(self) -> None:
        ncols = max(i.col for i in self.items.values()) + 1
        spans = self._breaks(ncols)
        self.blocks = [_Block(a, b) for a, b in spans]
        for bi, blk in enumerate(self.blocks):
            for it in self.items.values():
                if blk.c0 <= it.col < blk.c1:
                    it.block = bi
        widths = []
        for blk in self.blocks:
            x = MARGIN + self.lane_w + self.left
            for c in range(blk.c0, blk.c1):
                blk.col_x[c] = x
                x += self.card_w + (self.gutters[c] if c < blk.c1 - 1 else 0.0)
            widths.append(x - MARGIN + self.right)
        self.band_w = max(widths)
        self._stages()
        self._cross_gaps()
        y = 40.0
        self.top_y = y

    def _stage_spans(self) -> list[tuple[str, str, int, int]]:
        out: list[tuple[str, str, int, int]] = []
        for g in self.model.groups:
            if g.kind != "stage":
                continue
            cols = [self.items[m].col for m in g.members if m in self.items]
            if cols:
                out.append((g.tag or "", g.title, min(cols), max(cols)))
        return out

    def _stages(self) -> None:
        self.stage_rows: list[list[tuple[str, str, int, int, int]]] = []
        for blk in self.blocks:
            rows: list[list[tuple[int, int]]] = []
            placed: list[tuple[str, str, int, int, int]] = []
            for tag, title, lo, hi in sorted(self._stage_spans(), key=lambda s: (s[2], s[3])):
                lo, hi = max(lo, blk.c0), min(hi, blk.c1 - 1)
                if lo > hi:
                    continue
                row = next(
                    (i for i, r in enumerate(rows) if all(hi < a or lo > b for a, b in r)),
                    len(rows),
                )
                if row == len(rows):
                    rows.append([])
                rows[row].append((lo, hi))
                placed.append((tag, title, lo, hi, row))
            blk.brackets = len(rows)
            self.stage_rows.append(placed)

    def _is_cross(self, e: EdgeView) -> bool:
        return self.items[e.source].block != self.items[e.target].block

    def _cross_gaps(self) -> None:
        """Count the connector lines in the gap below each block and give each its channels."""
        self.gap_lines = [0] * max(len(self.blocks) - 1, 0)
        self.cross_lines: dict[tuple[str, str], tuple[int, int, int, int]] = {}
        n_left = max(int((self.left - 4) // GRID), 1)
        n_right = max(int((self.right - 4) // GRID), 1)
        left_used: list[list[tuple[int, int]]] = [[] for _ in range(n_left)]
        right_used: list[list[tuple[int, int]]] = [[] for _ in range(n_right)]
        k = 0
        for e in self.edges:
            if not self._is_cross(e):
                continue
            a, b = sorted((self.items[e.source].block, self.items[e.target].block))
            ia = self.gap_lines[a]
            self.gap_lines[a] += 1
            ib = ia
            if b - 1 != a:
                ib = self.gap_lines[b - 1]
                self.gap_lines[b - 1] += 1
            self.cross_lines[(e.source, e.target)] = (k, ia, ib, b - 1)
            # positions: block i is 2i, the gap below block i is 2i + 1
            cl = self._channel(left_used, (2 * a + 1, 2 * b))
            cr = self._channel(right_used, (2 * a, 2 * a + 1))
            self.cross_chan[(e.source, e.target)] = (cl, cr)
            k += 1

    @staticmethod
    def _channel(used: list[list[tuple[int, int]]], span: tuple[int, int]) -> int:
        """The first channel whose lines do not overlap ``span``, else the least used."""
        for i, lines in enumerate(used):
            if all(span[1] < lo or span[0] > hi for lo, hi in lines):
                lines.append(span)
                return i
        i = min(range(len(used)), key=lambda j: len(used[j]))
        used[i].append(span)
        return i

    def _frame_lane(self) -> bool:
        jobs = {i for i, it in self.items.items() if it.job}
        return any(
            g.kind != "stage" and any(m in jobs for m in g.members) for g in self.model.groups
        )

    def _place(self, y0: float) -> float:
        frames = self._frame_lane()
        y = y0
        for bi, blk in enumerate(self.blocks):
            blk.top = y
            y += (blk.brackets * BRACKET_ROW + 8) if blk.brackets else 0.0
            blk.lanes_top = y
            for lane in self.lanes:
                members = [it for it in self.items.values() if it.lane == lane and it.block == bi]
                if not members:
                    continue  # a block shows only the lanes that hold something in it
                nlev = max((it.level for it in members), default=-1) + 1
                heights = [
                    max((it.h for it in members if it.level == lv), default=0.0)
                    for lv in range(nlev)
                ]
                pad_top = PAD_TOP_FRAME if (lane == "compute" and frames) else PAD_TOP
                order = list(range(nlev))
                if lane in (*TIERS_ABOVE, "compute"):
                    order.reverse()
                cursor = y + pad_top
                band: dict[int, tuple[float, float]] = {}
                for lv in order:
                    band[lv] = (cursor, heights[lv])
                    cursor += heights[lv] + (LEVEL_GAP if heights[lv] else 0.0)
                inner = cursor - (LEVEL_GAP if nlev and heights[order[-1]] else 0.0) - y - pad_top
                lane_h = max(pad_top + inner + PAD_BOTTOM, 60.0 if nlev == 0 else 0.0)
                for it in members:
                    by, bh = band[it.level]
                    it.box = Box(blk.col_x[it.col], by + (bh - it.h) / 2, it.w, it.h)
                blk.lane_box[lane] = Box(MARGIN, y, self.band_w, lane_h)
                y += lane_h + LANE_GAP
            blk.bottom = y - LANE_GAP
            if bi < len(self.blocks) - 1:
                y = blk.bottom + 22.0 + GRID * self.gap_lines[bi]
        return y

    # lines for the router ----------------------------------------------------------------

    def _grid(self) -> None:
        r = self.router
        r.boxes = [(it.id, it.box) for it in self.items.values()]
        for it in self.items.values():
            if it.kind == "folder":
                th = folder_tab(it.box).h
                r.own[it.id] = Box(it.box.x, it.box.y + th, it.box.w, it.box.h - th)
        xs: set[float] = set()
        ys: set[float] = set()
        x_left = MARGIN + self.lane_w + self.left
        for bi, blk in enumerate(self.blocks):
            k = 1
            while self.left - GRID * k >= 4:
                xs.add(x_left - GRID * k)
                k += 1
            last = blk.col_x[blk.c1 - 1] + self.card_w
            for c in range(blk.c0, blk.c1 - 1):
                a = blk.col_x[c] + self.card_w
                width = self.gutters[c]
                k = 1
                while GRID * k <= width - 6:
                    xs.add(a + GRID * k)
                    k += 1
            band_right = MARGIN + self.band_w
            k = 1
            while band_right - GRID * k > last + 4:
                xs.add(band_right - GRID * k)
                k += 1
                if k > 6:
                    break
            xs.add(last + min(GRID, (band_right - last) / 2))
            for lane, box in blk.lane_box.items():
                members = [i for i in self.items.values() if i.lane == lane and i.block == bi]
                if members:
                    top = min(i.box.y for i in members)
                    bottom = max(i.box.y2 for i in members)
                else:
                    top, bottom = box.y + PAD_TOP, box.y2 - PAD_BOTTOM
                ys.update({top - 7, top - 7 - GRID, bottom + 7, bottom + 7 + GRID})
                ys.add(box.y2 + LANE_GAP / 2)
                levels = sorted({(i.box.y, i.box.y2) for i in members})
                for (_, b0), (a1, _) in itertools.pairwise(levels):
                    if a1 > b0 + 4:
                        ys.add((a1 + b0) / 2)
        r.base_x = sorted(xs)
        r.base_y = sorted(ys)

    # drawing: lanes, stages, nodes ------------------------------------------------------

    def _lane_note(self, lane: str) -> str:
        """The note of a lane: the engine, or each retention with the nodes it comes from."""
        if not self.full or self.narrow:
            return ""
        members = sorted((i for i in self.items.values() if i.lane == lane), key=lambda i: i.order)
        if lane == "compute":
            names = sorted(
                {i.node.exec.engine for i in members if i.node.exec and i.node.exec.engine}
            )
            return ", ".join(names)
        notes: dict[str, list[str]] = {}
        for it in members:
            s = it.node.storage
            if s is not None and s.retention:
                text = re.sub(r"\s*\((.*)\)\s*$", r", \1", s.retention)
                notes.setdefault(text, []).append(it.node.label)
        shown = [f"{text} ({', '.join(names)})" for text, names in list(notes.items())[:2]]
        out = ". ".join(shown)
        if len(notes) > 2:
            out += f" +{len(notes) - 2}"
        return out

    def _draw_lanes(self) -> None:
        c = self.theme.colors
        for bi, blk in enumerate(self.blocks):
            for lane in self.lanes:
                if lane not in blk.lane_box:
                    continue
                box = blk.lane_box[lane]
                name = LANE_TITLE.get(lane, lane)
                g = self.scene.group(role="lane", title=name, data={"lane": lane})
                g.rect(box.x, box.y, box.w, box.h, fill=c.faint, fill_opacity=0.55, rx=6)
                y = box.y + 20
                for line in _wrap(name, self.lane_w - 14, SIZE["heading"], "sans", 700):
                    g.text(box.x + 10, y, line, size=SIZE["heading"], fill=c.ink, weight=700)
                    y += SIZE["heading"] * 1.25
                y -= 4
                if bi > 0:
                    g.text(box.x + 10, y + 12, "(continued)", size=_SMALL, fill=c.muted)
                    y += _lh(_SMALL)
                note = self._lane_note(lane)
                if note and box.y2 - y > 18:
                    room = max(int((box.y2 - y - 6) // _lh(_SMALL)), 1)
                    for line in _wrap(note, self.lane_w - 14, _SMALL, "sans", 400, min(room, 6)):
                        g.text(box.x + 10, y + 12, line, size=_SMALL, fill=c.muted)
                        y += _lh(_SMALL)

    def _draw_stages(self) -> None:
        c = self.theme.colors
        out = self.scene.group(role="stage-tag")
        for bi, blk in enumerate(self.blocks):
            for tag, title, lo, hi, row in self.stage_rows[bi]:
                top = blk.top + row * BRACKET_ROW
                x0 = blk.col_x[lo] + 1
                x1 = blk.col_x[hi] + self.card_w - 1
                yb = top + 17
                out.path(
                    f"M{x0:.1f},{yb + 4:.1f} L{x0:.1f},{yb:.1f} "
                    f"L{x1:.1f},{yb:.1f} L{x1:.1f},{yb + 4:.1f}",
                    stroke=c.muted,
                    sw=1.2,
                    cap="butt",
                )
                head = f"{tag}  " if tag else ""
                room = x1 - x0 - text_width(head, _LABEL, "sans", 700) - 4
                label = ellipsize(title, max(room, 20.0), _LABEL, "sans", 600)
                spans = [Span(head, weight=700), Span(label, weight=600)] if head else label
                out.text(x0, top + 12, spans, size=_LABEL, fill=c.ink, weight=600)
                self.router.labels.append(Box(x0, top, x1 - x0, 20.0))

    def _draw_frames(self) -> None:
        for grp in self.model.groups:
            if grp.kind == "stage":
                continue
            members = [self.items[m] for m in grp.members if m in self.items and self.items[m].job]
            by_block: dict[int, list[_Item]] = {}
            for it in members:
                by_block.setdefault(it.block, []).append(it)
            for bi in sorted(by_block):
                boxes = [i.box for i in by_block[bi]]
                u = boxes[0]
                for b in boxes[1:]:
                    u = u.union(b)
                frame = Box(u.x - 8, u.y - 26, u.w + 16, u.h + 34)
                group_frame(
                    self.scene, frame, grp.kind, self.theme, label=grp.title, detail=self.detail
                )

    def _draw_nodes(self) -> None:
        c = self.theme.colors
        for it in sorted(self.items.values(), key=lambda i: i.order):
            g = self.scene.group(node=it.id, role="node", title=it.node.label)
            if it.job:
                self.paint.draw_job(g, it.node, it.box)
                if any(x.declared_default == it.id for x in self.model.groups_of(it.id, "one_of")):
                    off = 24.0 if it.node.status is not None else 8.0
                    g.text(
                        it.box.x2 - off - (8 if it.kind == "stack" else 0),
                        it.box.y + 12 + (0 if it.kind != "folder" else 14),
                        "default",
                        size=_SMALL,
                        fill=c.muted,
                        anchor="end",
                    )
            else:
                self.paint.draw_store(g, it.node, it.box)
            if it.node.status is not None:
                status_mark(g, it.box.x2 - 10, it.box.y + 18, it.node.status, self.theme, r=6.0)

    # ports -------------------------------------------------------------------------------

    def _port(
        self,
        it: _Item,
        side: str,
        cls: str,
        *,
        take: bool,
        down: bool = True,
        lean: float = 1.0,
    ) -> Point:
        key = (it.id, side, cls)
        n = self.slots.get(key, 0)
        if take:
            self.slots[key] = n + 1
        b = it.box
        if side in ("top", "bottom"):
            lo, hi = b.x + 9.0, b.x2 - 9.0
            y = b.y2 if side == "bottom" else b.y
            if side == "top" and it.kind == "folder":
                tab = folder_tab(b)
                lo, y = tab.x2 + 9.0, b.y + tab.h
            offs = (
                [42.0 * lean, 56.0 * lean, -42.0 * lean]
                if cls == "dep"
                else [0.0, 14.0, -14.0, 28.0, -28.0, 42.0, -42.0, 56.0, -56.0]
            )
            x = (lo + hi) / 2 + offs[n % len(offs)]
            return (min(max(x, lo), hi), y)
        x = b.x2 if side == "right" else b.x
        if it.job:
            sign = 1.0 if down else -1.0
            offs = (
                [0.0, 16.0 * sign, -16.0 * sign, 32.0 * sign, -32.0 * sign]
                if cls == "dep"
                else [18.0, 32.0, 46.0, 60.0, 74.0]
            )
        else:
            offs = [0.0, 14.0, -14.0, 28.0, -28.0]
        y = b.cy + offs[n % len(offs)]
        return (x, min(max(y, b.y + 10.0), b.y2 - 10.0))

    @staticmethod
    def _faces(it: _Item, other: _Item) -> list[str]:
        """The sides of ``it`` that face ``other``, the one on the longer axis first."""
        dx, dy = other.box.cx - it.box.cx, other.box.cy - it.box.cy
        vert = "bottom" if dy > 0 else "top"
        horiz = "right" if dx > 0 else "left"
        if abs(dx) < 1.0:
            return [vert]
        if abs(dy) < 1.0 or abs(dx) > 0.5 * abs(dy):
            return [horiz]
        return [vert, horiz]

    def _sides(
        self, a: _Item, b: _Item, data: bool
    ) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
        """Side pairs to try. A data edge leaves a job on the side that faces its data."""
        if data:
            near = [(p, q) for p in self._faces(a, b) for q in self._faces(b, a)]
        else:
            dx, dy = b.box.cx - a.box.cx, b.box.cy - a.box.cy
            va, vb = ("bottom", "top") if dy > 0 else ("top", "bottom")
            ha, hb = ("right", "left") if dx > 0.5 else ("left", "right")
            near = [(ha, hb)] if abs(dy) < 1.0 else [(va, vb), (va, hb), (ha, vb), (ha, hb)]
        rest = [(p, q) for p in _OUT for q in _OUT if (p, q) not in near]
        return near, rest

    def _window(self, a: _Item, b: _Item) -> Box:
        ba, bb = self.blocks[a.block], self.blocks[b.block]
        top = min(ba.top, bb.top) - 30
        bottom = max(ba.bottom, bb.bottom) + 30
        return Box(MARGIN - 24, top, self.band_w + 48, bottom - top)

    def _connect(self, a: _Item, b: _Item, cls: str, data: bool) -> list[Point] | None:
        """Route an edge inside one block. Commit the ports of the best route."""
        window = self._window(a, b)
        best: tuple[float, list[Point], tuple[str, str]] | None = None
        a_down, b_down = b.box.cy > a.box.cy, a.box.cy > b.box.cy
        a_lean = 1.0 if b.box.cx >= a.box.cx else -1.0
        for group in self._sides(a, b, data):
            for sa, sb in group:
                s = self._port(a, sa, cls, take=False, down=a_down, lean=a_lean)
                g = self._port(b, sb, cls, take=False, down=b_down)
                res = self.router.route(
                    s, _OUT[sa], g, _ARRIVE[sb], own=(a.id, b.id), window=window
                )
                if res is not None and (best is None or res[0] < best[0]):
                    best = (res[0], res[1], (sa, sb))
            if best is not None:
                break
        if best is None:
            return None
        self._port(a, best[2][0], cls, take=True, down=a_down, lean=a_lean)
        self._port(b, best[2][1], cls, take=True, down=b_down)
        return best[1]

    def _skeleton(self, e: EdgeView) -> tuple[float, float, float, float]:
        """The connector lines of an edge between blocks: ``xl``, ``xr``, ``ya`` and ``yb``."""
        _, ia, ib, below_last = self.cross_lines[(e.source, e.target)]
        chan_l, chan_r = self.cross_chan[(e.source, e.target)]
        lo_block = min(self.items[e.source].block, self.items[e.target].block)
        x_left = MARGIN + self.lane_w + self.left
        xl = x_left - GRID * (1 + chan_l)
        xr = MARGIN + self.band_w - GRID * (1 + chan_r)
        ya = self.blocks[lo_block].bottom + 14.0 + GRID * ia
        yb = self.blocks[below_last].bottom + 14.0 + GRID * ib
        return xl, xr, ya, yb

    def _reserve(self) -> None:
        """Mark the connector lines of every edge between blocks before any edge is routed."""
        for e in self.edges:
            if self._is_cross(e):
                xl, xr, ya, yb = self._skeleton(e)
                self.router.commit([(xr, ya), (xl, ya), (xl, yb)])

    def _connect_cross(self, e: EdgeView, a: _Item, b: _Item, cls: str) -> list[Point] | None:
        xl, xr, ya, yb = self._skeleton(e)
        flip = a.block > b.block
        lo, hi = (b, a) if flip else (a, b)
        blo, bhi = self.blocks[lo.block], self.blocks[hi.block]
        win1 = Box(MARGIN - 24, blo.top - 20, self.band_w + 48, ya - blo.top + 30)
        win2 = Box(MARGIN - 24, yb - 10, self.band_w + 48, bhi.bottom - yb + 40)
        data = a.job != b.job
        first = self._best(lo, (xr, ya), win1, cls, data, out=True, xs=(xr,), ys=(ya,))
        second = self._best(hi, (xl, yb), win2, cls, data, out=False, xs=(xl,), ys=(yb,))
        if first is None or second is None:
            return None
        pts = [*first[1], (xl, ya), (xl, yb), *second[1][::-1]]
        pts = _clean(pts)
        self._port(lo, first[0], cls, take=True)
        self._port(hi, second[0], cls, take=True)
        # the two routes inside the blocks, each read from its job
        self.cross_ends[(e.source, e.target)] = (
            (second[1], first[1]) if flip else (first[1], second[1])
        )
        return pts[::-1] if flip else pts

    def _best(
        self,
        it: _Item,
        corner: Point,
        window: Box,
        cls: str,
        data: bool,
        *,
        out: bool,
        xs: Sequence[float],
        ys: Sequence[float],
    ) -> tuple[str, list[Point]] | None:
        """Route between a port of ``it`` and a virtual corner on a connector line.

        For ``out`` the route runs from the item to the corner. Otherwise it runs from the
        corner to the item and is returned reversed, so that it reads from the item.
        """
        best: tuple[float, str, list[Point]] | None = None
        if data:
            other = _Item(it.node, it.job, it.lane, 0, 0, box=Box(corner[0], corner[1], 1.0, 1.0))
            sides = self._faces(it, other)
        else:
            sides = list(_OUT)
        for pool in (sides, [s for s in _OUT if s not in sides]):
            for side in pool:
                p = self._port(it, side, cls, take=False)
                if out:
                    res = self.router.route(
                        p, _OUT[side], corner, (0.0, 1.0), own=(it.id,), window=window,
                        extra_x=xs, extra_y=ys, stub_g=GRID,
                    )  # fmt: skip
                else:
                    res = self.router.route(
                        corner, (0.0, 1.0), p, _ARRIVE[side], own=(it.id,),
                        window=window, extra_x=xs, extra_y=ys, stub_s=GRID,
                    )  # fmt: skip
                if res is not None and (best is None or res[0] < best[0]):
                    best = (res[0], side, res[1])
            if best is not None:
                break
        if best is None:
            return None
        return best[1], (best[2] if out else best[2][::-1])

    # edges -------------------------------------------------------------------------------

    def _edge_class(self, e: EdgeView) -> int:
        if e.dependency:
            return 0
        a, b = self.items[e.source], self.items[e.target]
        strong = (e.source, e.target) in self.strong
        if a.job != b.job:
            write = a.job
            return (1 if strong else 2) if write else (3 if strong else 4)
        return 5

    def _draw_edges(self) -> None:
        self._reserve()
        order = sorted(range(len(self.edges)), key=lambda i: (self._edge_class(self.edges[i]), i))
        for i in order:
            self._edge(self.edges[i])

    def _clear_row(self, a: _Item, b: _Item) -> bool:
        """True when nothing stands on the straight line from ``a`` to ``b``."""
        y = a.box.cy
        return not any(
            it.id not in (a.id, b.id)
            and it.box.y < y < it.box.y2
            and a.box.x2 < it.box.cx < b.box.x
            for it in self.items.values()
        )

    def _edge(self, e: EdgeView) -> None:
        a, b = self.items[e.source], self.items[e.target]
        data = a.job != b.job
        cls = "data" if data else "dep"
        straight = bool(
            e.dependency
            and a.job
            and b.job
            and a.block == b.block
            and b.col > a.col
            and abs(a.box.cy - b.box.cy) < 0.5
            and self._clear_row(a, b)
        )
        pts: list[Point] | None
        if straight:
            pts = [self._port(a, "right", cls, take=True), self._port(b, "left", cls, take=True)]
        elif self._is_cross(e):
            pts = self._connect_cross(e, a, b, cls)
        else:
            pts = self._connect(a, b, cls, data)
        if pts is None:
            pts = self._fallback(a, b)
        self.own_h, self.own_v = set(), set()
        if self._is_cross(e):
            xl, xr, ya, yb = self._skeleton(e)
            self.own_h = {(ya, min(xr, xl), max(xr, xl))}
            self.own_v = {(xl, min(ya, yb), max(ya, yb))}
        meta: dict[str, str] = {"source": e.source, "target": e.target, "edges": e.key}
        if data:
            meta["access"] = "write" if a.job else "read"
        g = self.scene.group(role="edge", data=meta)
        g.title = f"{e.source} to {e.target}" + (f" ({e.dependency})" if e.dependency else "")
        c = self.theme.colors
        if e.dependency:
            self._dependency(g, e, pts)
        elif data:
            strong = (e.source, e.target) in self.strong
            self._data_line(g, pts, write=a.job, heavy=strong)
            text = self.move_text.get((e.source, e.target))
            if text:
                self._word(g, pts, ", ".join(text), c.ink, 600, "sans")
        else:
            self._arrow(g, pts)
        if self._is_cross(e):
            self._ends(g, e, pts)
        self.router.commit(pts)

    def _fallback(self, a: _Item, b: _Item) -> list[Point]:
        s = (a.box.x2, a.box.cy)
        g = (b.box.x, b.box.cy)
        mid = (s[0] + g[0]) / 2
        return _clean([s, (mid, s[1]), (mid, g[1]), g])

    def _data_line(self, g: Canvas, pts: list[Point], *, write: bool, heavy: bool) -> None:
        """A data connection as in ``hpc-plan``: no arrow head, an open dot on the data node.

        A read is solid and a write is dashed. A movement is heavy and in the ink colour.
        """
        from_job = pts if write else pts[::-1]
        end = from_job[-1]
        if not heavy:
            data_line(g, _poly(from_job), end, self.theme, write=write)
            return
        c = self.theme.colors
        dash = HEAVY_DASH if write else None
        g.path(_poly(from_job), stroke=c.ink, sw=HEAVY, dash=dash, cap="butt")
        g.circle(end[0], end[1], 3.6, fill=c.card, stroke=c.ink, sw=1.6)

    def _arrow(self, g: Canvas, pts: list[Point]) -> None:
        """A control edge without a dependency word: a dashed arrow, as in ``hpc-plan``."""
        c = self.theme.colors
        end, prev = pts[-1], pts[-2]
        angle = math.atan2(end[1] - prev[1], end[0] - prev[0])
        cut = [*pts[:-1], (end[0] - 5.6 * math.cos(angle), end[1] - 5.6 * math.sin(angle))]
        g.path(_poly(cut), stroke=c.muted, sw=1.2, dash="5 4", cap="butt")
        g.arrow_head(end[0], end[1], angle, fill=c.muted, size=7.0)

    def _dependency(self, g: Canvas, e: EdgeView, pts: list[Point]) -> None:
        assert e.dependency
        word = e.dependency
        cross = self._is_cross(e)
        at_middle, along_x = dependency_label_box(pts, word)
        inline = not cross and self._free(at_middle)
        box = dependency_edge(g, pts, self.theme, word, label=inline)
        if cross or not inline:
            self._head_word(g, word, pts, e)
        elif box is not None:
            if self.full:
                self._meaning(g, box, e, along_x)
            self.router.labels.append(box)

    def _meaning(self, g: Canvas, box: Box, e: EdgeView, along_x: bool = False) -> None:
        """Print what the dependency word means, quiet and small, near the word."""
        assert e.dependency
        text = dependency_meaning(e.dependency, has_fan(self.items[e.source].node))
        if not text:
            return
        c = self.theme.colors
        size = _SMALL
        one = [text]
        two = _wrap(text, text_width(text, size) / 2 + 24.0, size)
        if along_x:  # the word is above its line: the meaning goes below the line
            box = Box(box.x, box.y, box.w, box.h + 2 * LABEL_OFFSET)
        for lines in (one, two):
            width = max(text_width(t, size) for t in lines) + 6
            height = 14.0 * len(lines) + 1
            for below in (True, False):
                top = box.y2 + 1 if below else box.y - 1 - height
                spot = Box(box.cx - width / 2, top, width, height)
                if not self._free(spot):
                    continue
                self.router.labels.append(spot)
                for k, line in enumerate(lines):
                    tw = text_width(line, size)
                    g.text(box.cx - tw / 2, top + k * 14.0 + 11.5, line, size=size, fill=c.muted)
                return

    def _head_word(
        self, g: Canvas, word: str, pts: list[Point], edge: EdgeView | None = None
    ) -> None:
        """Print the dependency word of a connector next to its arrow head."""
        box = self._tag(g, word, _backwards(pts), family="mono")
        if box is not None and self.full and edge is not None:
            self._meaning(g, box, edge)

    def _ends(self, g: Canvas, e: EdgeView, pts: list[Point]) -> None:
        """Label both ends of a connector between blocks: where it goes and where it comes from."""
        a, b = self.items[e.source], self.items[e.target]
        out_route, in_route = self.cross_ends.get((e.source, e.target), ([], []))
        line = list(itertools.pairwise(pts))
        back = _backwards(pts)
        if len(out_route) >= 2:
            near = list(itertools.pairwise(out_route))
            self._tag(g, f"to {self._name(b)}", near + line)
        if len(in_route) >= 2:
            near = list(itertools.pairwise(in_route))
            self._tag(g, f"from {self._name(a)}", near + back)

    @staticmethod
    def _name(it: _Item) -> str:
        text = _Paint.job_name(it.node) if it.job else it.node.short
        return ellipsize(text, 104.0, _SMALL, "sans", 400)

    def _tag(
        self,
        g: Canvas,
        text: str,
        segments: Sequence[tuple[Point, Point]],
        *,
        family: str = "sans",
    ) -> Box | None:
        """Print a small label on the first segment of ``segments`` that has a free place.

        The label sits 6 px beside the line, above a horizontal run and to its side on a
        vertical one. It has no backing.
        Return the box of the label, or ``None`` when there is no place.
        """
        c = self.theme.colors
        base = text_width(text, _SMALL, family)
        for (x0, y0), (x1, y1) in segments:
            my = (y0 + y1) / 2
            cands: list[Box] = []
            if abs(y0 - y1) < 0.01 and abs(x0 - x1) >= base + 24:
                w, h = base, _SMALL + 2.0
                length = abs(x0 - x1)
                sign = math.copysign(1.0, x1 - x0)
                # from the strip side inwards, as the lines of other edges leave room
                steps = [66.0 + 24.0 * k for k in range(int(max(length - w - 90, 0) // 24) + 1)]
                if length < w + 110:
                    steps = [(length - w) / 2]
                cands = [
                    Box(x0 + sign * (d + w / 2) - w / 2, y0 - LABEL_OFFSET - h, w, h) for d in steps
                ] + [Box(x0 + sign * (d + w / 2) - w / 2, y0 + LABEL_OFFSET, w, h) for d in steps]
            elif abs(x0 - x1) < 0.01 and abs(y0 - y1) >= _SMALL + 12:
                w, h = base, _SMALL + 2.0
                cands = [
                    Box(x0 + LABEL_OFFSET, my - h / 2, w, h),
                    Box(x0 - LABEL_OFFSET - w, my - h / 2, w, h),
                ]
            for pick in cands:
                if not self._free(pick):
                    continue
                self.router.labels.append(pick)
                g.text(
                    pick.x,
                    pick.cy + _SMALL * 0.36,
                    text,
                    size=_SMALL,
                    fill=c.muted,
                    family=family,
                )
                return pick
        return None

    def _word(
        self, g: Canvas, pts: list[Point], text: str, fill: str, weight: int, family: str
    ) -> None:
        """Print a short word 6 px beside an edge, where nothing else is. It has no backing."""
        w = text_width(text, _SMALL, family, weight)
        h = _SMALL + 2.0
        off = LABEL_OFFSET
        segs = sorted(
            itertools.pairwise(pts),
            key=lambda s: -(abs(s[0][0] - s[1][0]) + abs(s[0][1] - s[1][1])),
        )
        cands: list[Box] = []
        for (x0, y0), (x1, y1) in segs:
            mx, my = (x0 + x1) / 2, (y0 + y1) / 2
            if abs(y0 - y1) < 0.01 and abs(x0 - x1) >= w + 14:
                cands += [Box(mx - w / 2, my - off - h, w, h), Box(mx - w / 2, my + off, w, h)]
            elif abs(x0 - x1) < 0.01 and abs(y0 - y1) >= h + 6:
                cands += [Box(mx + off, my - h / 2, w, h), Box(mx - off - w, my - h / 2, w, h)]
        inside = [b for b in cands if self._inside(b)]
        pick = next((b for b in cands if self._free(b)), None)
        if pick is None and (inside or cands):
            pick = (inside or cands)[0]
        if pick is None:
            mx, my = pts[0]
            pick = Box(mx, my - h, w, h)
        self.router.labels.append(pick)
        g.text(
            pick.x, pick.cy + _SMALL * 0.36, text, size=_SMALL, fill=fill, family=family,
            weight=weight,
        )  # fmt: skip

    def _inside(self, box: Box) -> bool:
        return box.x >= MARGIN + self.lane_w and box.x2 <= MARGIN + self.band_w - 2

    def _free(self, box: Box) -> bool:
        if not self._inside(box):
            return False
        big = box.grown(2.0)
        if any(big.overlaps(b) for _, b in self.router.boxes):
            return False
        if any(big.overlaps(b) for b in self.router.labels):
            return False
        for line in self.router.used_h:
            y, lo, hi = line
            if line not in self.own_h and box.y < y < box.y2 and lo < box.x2 and hi > box.x:
                return False
        for line in self.router.used_v:
            x, lo, hi = line
            if line not in self.own_v and box.x < x < box.x2 and lo < box.y2 and hi > box.y:
                return False
        return True

    # key and header -----------------------------------------------------------------------

    def _key_model(self) -> SemanticModel:
        """The model that the shared key reads: no container and no tier, as they are not drawn."""
        nodes = []
        for n in self.model.nodes:
            spec = n.spec
            if n.exec is not None and n.exec.container is not None:
                spec = spec.model_copy(
                    update={"exec": n.exec.model_copy(update={"container": None})}
                )
            if n.storage is not None:
                spec = spec.model_copy(update={"storage": None})
            nodes.append(replace(n, spec=spec))
        return replace(self.model, nodes=tuple(nodes), _index={})

    def _key(self, y: float, inner: float) -> float:
        if not self.layout.opt["legend"]:
            return y
        c = self.theme.colors
        y = exec_key(
            self.scene, MARGIN, y, self.theme, self._key_model(), inner, detail=self.detail
        )
        g = self.scene.group(role="legend")
        kinds = {
            (self.items[e.source].job)
            for e in self.edges
            if self.items[e.source].job != self.items[e.target].job
        }
        items: list[tuple[str, str]] = []
        if True in kinds:
            items.append(("write", "writes data"))
        if False in kinds:
            items.insert(0, ("read", "reads data"))
        if self.moves:
            items.append(("heavy", HEAVY_RULE))
        x, base = MARGIN, y + 6
        for what, text in items:
            w = 40 + text_width(text, _SMALL) + 20
            if x > MARGIN and x + w > MARGIN + inner:
                x, base = MARGIN, base + 22
            mid = base - 4
            ink = c.ink if what == "heavy" else c.edge
            dash = WRITE_DASH if what == "write" else (HEAVY_DASH if what == "heavy" else None)
            g.path(
                f"M{x:.1f},{mid:.1f} L{x + 30:.1f},{mid:.1f}",
                stroke=ink,
                sw=HEAVY if what == "heavy" else THIN,
                dash=dash,
                cap="butt",
            )
            g.circle(x + 30, mid, 3.4 if what == "heavy" else 3.2, fill=c.card, stroke=ink, sw=1.4)
            g.text(x + 40, base, text, size=_SMALL, fill=c.muted)
            x += w
        return base + 12

    def _legend(self, y: float, inner: float) -> float:
        if not self.layout.opt["legend"]:
            return y
        used: dict[str, Dim] = {}
        for it in self.items.values():
            if it.job and it.node.exec is not None and it.node.exec.array is not None:
                name = it.node.exec.array.over
                if name in self.dims:
                    used[name] = self.dims[name]
            for d in it.node.dims or ():
                used[d.name] = d
        order = [d for d in self.model.dims if d.name in used]
        if not order:
            return y
        return legend(self.scene, MARGIN, y + 12, order, self.theme, inner)

    def _header(self, y: float, inner: float) -> float:
        n = len(self.moves)
        words = f"{n} movement" + ("" if n == 1 else "s")
        g = self.scene.group(role="subtitle")
        end = paragraph(
            g, MARGIN, y, HEADER.format(n=words), inner, size=_LABEL, fill=self.theme.colors.muted
        )
        return end - _LABEL * 1.35 + 20

    # build ---------------------------------------------------------------------------------

    def build(self) -> Scene:
        scene, theme, model = self.scene, self.theme, self.model
        self._plan()
        self._movements()
        self._layout()
        total = max(2 * MARGIN + self.band_w, 704.0 if self.limit >= 704 else self.limit)
        inner = total - 2 * MARGIN
        y = title_block(scene, model, theme, x=MARGIN, y=40, width=inner, detail=self.detail)
        y = self._header(y - 2, inner)
        bottom = self._place(y + 4)
        self._grid()
        for bi, blk in enumerate(self.blocks):
            self.gaps.append(
                [
                    blk.bottom,
                    blk.bottom
                    + 22.0
                    + GRID * (self.gap_lines[bi] if bi < len(self.gap_lines) else 0),
                ]
            )
        self._draw_lanes()
        self._draw_stages()
        self._draw_frames()
        self._draw_nodes()
        self._draw_edges()
        y = self._key(bottom + 24, inner)
        y = self._legend(y, inner)
        note = [TIME_NOTE] if self.detail == "full" and drawn_times(model) else []
        y = footer(
            scene, model, theme, x=MARGIN, y=y + 10, width=inner, detail=self.detail, extra=note
        )
        scene.meta["layout"] = "hpc-swimlanes"
        jobs = sum(1 for i in self.items.values() if i.job)
        scene.desc = (
            f"Swimlanes of {model.title}: {jobs} steps from left to right, {len(self.lanes)} lanes "
            f"by place and {len(self.moves)} movements between storage tiers."
        )
        return scene.fit(margin=MARGIN, min_width=total)


__all__ = ["HpcSwimlanes"]
