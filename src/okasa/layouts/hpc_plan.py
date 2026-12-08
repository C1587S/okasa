"""An execution plan: one job card per step, in submission order, with typed dependencies.

Jobs run left to right. A plan wider than the target width steps down into rows. With
``direction="tb"`` they run down the page. An array is a stack with its range and throttle.
A container is a frame in the job. Dependencies are typed edges. Data sits above and below
the jobs, or beside them from top to bottom, in storage cylinders that print their tier.
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Sequence
from dataclasses import dataclass, field

from okasa.layouts import Layout, register
from okasa.scene.execparts import (
    FAN,
    JOB_WIDTH,
    STORE_WIDTH,
    TIME_NOTE,
    body_box,
    data_line,
    dependency_meaning,
    draw_job,
    draw_store,
    drawn_times,
    exec_key,
    has_fan,
    measure_job,
    measure_store,
    wrap_tokens,
)
from okasa.scene.parts import (
    LABEL_OFFSET,
    SIZE,
    dependency_edge,
    dependency_label_box,
    footer,
    group_frame,
    legend,
    plan_coverage,
    plan_gaps,
    status_mark,
    title_block,
)
from okasa.scene.primitives import Box, Canvas, Scene, Span
from okasa.scene.shapes import stack_front
from okasa.scene.text import text_width
from okasa.scene.wires import WIRE_RADIUS, clean_route
from okasa.semantics.model import Dim, EdgeView, NodeView, SemanticModel
from okasa.themes import Theme

Point = tuple[float, float]

MARGIN = 32.0
HEAD_W = 112.0  # left margin column for stage headings
GUTTER = 128.0  # between job column and data column when no job hangs off the main line
GUTTER_A = 196.0  # between the main job column and the column of jobs off the main line
GUTTER_B = 90.0  # between the column of jobs off the main line and the data column
SIDE_W = {"full": 300.0, "minimal": 230.0}  # width of the column of jobs off the main line
ROW_GAP = {"full": 80.0, "minimal": 46.0}
LANE_STEP = 7.0  # distance between the vertical runs of data lines
DGAP = 14.0  # between data nodes of one stack
INDENT = 72.0  # data stack indent when it moves below its job
LONG_LINE = 200.0  # a data line longer than this prints its word
SPACING = 13.0  # smallest distance between ports on one side
PLAN_NOTE = "Execution plan. Describes how the steps run. Nothing is submitted."
DATA_MODES = ("beside", "hide")
LR_GUTTER = {"full": 100.0, "minimal": 100.0}  # between two columns of a row
LR_INDENT = 60.0  # data stack indent in a column
LR_TRUNK = 40.0  # the data lines of a column run down at this distance from its left edge
LR_MIN_JOB = {"full": 240.0, "minimal": 200.0}  # narrowest job card of a left to right row
LR_BAND_GAP = {"full": 64.0, "minimal": 50.0}  # between two rows, where connectors run
LR_PAD = 40.0  # room at both sides of a stepped down figure for the connectors
LANE = 7.0  # between parallel wires in a gutter
SIDE_ROOM = 74.0  # more room right of a column that holds a job that runs on failure
TOP_PORT = 22.0  # first port of a job card, below its top edge
TB_NOTE = "Drawn top to bottom: left to right does not fit the target width."


@dataclass
class _Row:
    """One step of the plan: a job, the data above and beside it, and jobs that hang off it."""

    main: NodeView | None
    inputs: list[NodeView] = field(default_factory=list)
    writes: list[NodeView] = field(default_factory=list)
    side: list[tuple[NodeView, list[NodeView]]] = field(default_factory=list)


@dataclass
class _Place:
    node: NodeView
    box: Box
    kind: str  # "job" or "store"
    row: int
    side: bool = False
    ports: dict[str, Point] = field(default_factory=dict)


def _is_job(node: NodeView) -> bool:
    return node.is_op or (node.is_external and node.exec is not None)


def _plan(model: SemanticModel, show_data: bool) -> list[_Row]:
    """Assign every job to a row and every data node to the row that owns it."""
    jobs = [n for n in model.nodes if _is_job(n)]
    ids = {n.id for n in jobs}
    incoming: dict[str, list[EdgeView]] = {}
    for e in model.edges:
        if e.kind == "control" and e.source in ids and e.target in ids and e.source != e.target:
            incoming.setdefault(e.target, []).append(e)
    parent = {
        t: es[0].source
        for t, es in incoming.items()
        if all(e.dependency == "afternotok" for e in es)
    }

    def home(job: str) -> str:
        seen: set[str] = set()
        while job in parent and job not in seen:
            seen.add(job)
            job = parent[job]
        return job

    main = [n for n in jobs if home(n.id) == n.id]
    rows = [_Row(n) for n in main]
    row_of = {n.id: i for i, n in enumerate(main)}
    side_at: dict[str, tuple[NodeView, list[NodeView]]] = {}
    for n in jobs:
        if home(n.id) != n.id:
            entry: tuple[NodeView, list[NodeView]] = (n, [])
            side_at[n.id] = entry
            rows[row_of[home(n.id)]].side.append(entry)
    if not show_data:
        return rows
    loose: list[NodeView] = []
    for d in (n for n in model.nodes if not _is_job(n)):
        producers = [i for i in d.inputs if i in ids]
        readers = [i for i in d.outputs if i in ids]
        if producers:
            p = producers[0]
            if p in side_at:
                side_at[p][1].append(d)
            else:
                rows[row_of[p]].writes.append(d)
        elif readers:
            first = min(row_of[home(r)] for r in readers)
            rows[first].inputs.append(d)
        else:
            loose.append(d)
    if loose:
        rows.append(_Row(None, writes=loose))
    return rows


def _poly(points: Sequence[Point], radius: float = WIRE_RADIUS) -> str:
    """Return the path of a polyline with rounded corners."""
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


def _spread(top: float, bottom: float, wants: list[float]) -> list[float]:
    """Return port heights: close to what is wanted, ordered, at least SPACING apart."""
    out: list[float] = []
    last = top - SPACING
    for w in wants:
        last = max(w, last + SPACING)
        out.append(last)
    n = len(out)
    for i in range(n - 1, -1, -1):
        out[i] = min(out[i], bottom - SPACING * (n - 1 - i))
    if out and out[0] < top:
        step = (bottom - top) / max(n - 1, 1)
        out = [top + i * step for i in range(n)]
    return out


@register("hpc-plan")
class HpcPlan(Layout):
    """Execution plan: one card per job in submission order, typed dependencies, data and tiers.

    Options
    -------
    data
        ``beside`` draws the data nodes with their lines, ``hide`` draws jobs only.
    legend
        Draw the key.
    direction
        ``lr`` or ``tb``, in any case. The default ``lr`` runs the jobs left to right. A
        plan wider than ``width`` steps down into rows, and goes top to bottom, with a
        note, only when not even one job card fits. ``tb`` runs the jobs down the page.
    """

    supports = {"flow"}
    needs = {"exec"}
    options = {"data": "beside", "legend": True, "direction": "lr"}

    def build(self, model: SemanticModel, *, detail: str, theme: Theme) -> Scene:
        if self.opt["data"] not in DATA_MODES:
            raise ValueError(f"data must be 'beside' or 'hide', not {self.opt['data']!r}")
        want = str(self.opt["direction"]).lower()
        if want not in ("lr", "tb"):
            raise ValueError(f"direction must be 'lr' or 'tb', not {self.opt['direction']!r}")
        if want == "lr":
            lr = _LrBuilder(self, model, detail, theme)
            if lr.fits():
                return lr.build()
            return _Builder(self, model, detail, theme, notes=[TB_NOTE]).build()
        return _Builder(self, model, detail, theme).build()


class _Builder:
    direction = "TB"

    def __init__(
        self,
        layout: HpcPlan,
        model: SemanticModel,
        detail: str,
        theme: Theme,
        notes: Sequence[str] = (),
    ) -> None:
        self.notes = list(notes)
        self.layout = layout
        self.model = model
        self.detail = detail
        self.full = detail == "full"
        self.theme = theme
        self.scene = Scene(theme=theme, title=model.title)
        self.show_data = layout.opt["data"] == "beside"
        self.rows = _plan(model, self.show_data)
        self.dims: dict[str, Dim] = {d.name: d for d in model.dims}
        self.placed: dict[str, _Place] = {}
        self.below = False
        self.job_x = MARGIN
        self.side_x = MARGIN
        self.data_x = MARGIN
        self.job_w = JOB_WIDTH[detail]
        self.side_w = SIDE_W[detail]
        self.store_w = STORE_WIDTH[detail]
        self.row_gap = ROW_GAP[detail]
        self.has_side = any(r.side for r in self.rows)
        self.has_data = any(r.writes or r.inputs for r in self.rows)
        self.row_span: list[tuple[float, float]] = []
        self.lane = 0
        self.head_w = 0.0
        self.attach: dict[tuple[str, str], float] = {}
        self.data_pts: list[list[Point]] = []

    # sizes and columns ------------------------------------------------------------------

    def _job_edges(self) -> list[EdgeView]:
        ids = {n.id for n in self.model.nodes if _is_job(n)}
        seen: set[tuple[str, str]] = set()
        out: list[EdgeView] = []
        for e in self.model.edges:
            key = (e.source, e.target)
            if e.kind == "reference" or e.source not in ids or e.target not in ids or key in seen:
                continue
            seen.add(key)
            out.append(e)
        return out

    def _columns(self) -> float:
        """Decide beside or below, set column positions, return the total width."""
        heads = any(g.kind == "stage" for g in self.model.groups)
        head_w = HEAD_W if heads else 0.0
        right = self.has_side or self.has_data
        far = self._far_edges()
        left_w = ((210.0 if self.full else 90.0) + 8 * len(far)) if far else 0.0
        job = JOB_WIDTH[self.detail]
        tail = 0.0
        if self.has_side:
            tail += GUTTER_A + SIDE_W[self.detail]
        if self.has_data:
            tail += (GUTTER_B if self.has_side else GUTTER) + STORE_WIDTH[self.detail]
        natural = 2 * MARGIN + head_w + left_w + job + tail
        want = self.layout.width
        self.below = want is not None and natural > want
        self.job_x = MARGIN + head_w + left_w
        if self.below:
            assert want is not None
            left_w += 34.0  # room for the dependency words beside the main line
            self.job_x = MARGIN + head_w + left_w
            reserve = (120.0 if self.has_side else 90.0) if right else 20.0
            self.job_w = max(200.0, min(job, want - 2 * MARGIN - head_w - left_w - reserve))
            self.store_w = self.job_w - INDENT
            total = self.job_x + self.job_w + reserve + MARGIN
        else:
            self.job_w = job
            self.store_w = STORE_WIDTH[self.detail]
            self.side_w = SIDE_W[self.detail]
            self.side_x = self.job_x + self.job_w + GUTTER_A
            if self.has_side:
                self.data_x = self.side_x + self.side_w + GUTTER_B
            else:
                self.data_x = self.job_x + self.job_w + GUTTER
            total = natural
        self.head_w = head_w
        floor = min(704.0, want) if want else 704.0
        return max(total, floor)

    def _far_edges(self) -> list[EdgeView]:
        """Job edges that do not join neighbours in the main column."""
        main = {r.main.id: i for i, r in enumerate(self.rows) if r.main is not None}
        side = {s.id for r in self.rows for s, _ in r.side}
        out: list[EdgeView] = []
        for e in self._job_edges():
            if e.source in main and e.target in main and main[e.target] - main[e.source] == 1:
                continue
            if e.source in main and e.target in side and e.dependency == "afternotok":
                continue
            out.append(e)
        return out

    # placement --------------------------------------------------------------------------

    def _job(self, node: NodeView, width: float, side: bool) -> tuple[float, float]:
        return measure_job(
            node,
            self.theme,
            detail=self.detail,
            width=width,
            runs=self.model.runs,
            dims=self.dims,
            failure_only=side,
            plan=self.model.plan,
        )

    def _put_store(self, node: NodeView, x: float, y: float, width: float, row: int) -> float:
        w, h = measure_store(node, self.theme, detail=self.detail, width=width)
        self.placed[node.id] = _Place(node, Box(x, y, w, h), "store", row)
        return h

    def _put_job(
        self, node: NodeView, x: float, y: float, width: float, row: int, side: bool
    ) -> float:
        w, h = self._job(node, width, side)
        self.placed[node.id] = _Place(node, Box(x, y, w, h), "job", row, side)
        return h

    def _frame_rows(self) -> tuple[dict[int, float], dict[int, float]]:
        """Extra room above the first and below the last row of each one_of or each_of group."""
        main = {r.main.id: i for i, r in enumerate(self.rows) if r.main is not None}
        top: dict[int, float] = {}
        bottom: dict[int, float] = {}
        for g in self.model.groups:
            members = [main[m] for m in g.members if m in main]
            if g.kind != "stage" and members:
                top[min(members)] = 30.0
                bottom[max(members)] = 12.0
        return top, bottom

    def _place(self, y: float) -> float:
        top_extra, bottom_extra = self._frame_rows()
        for i, row in enumerate(self.rows):
            y0 = y + top_extra.get(i, 0.0)
            end = self._row_below(row, i, y0) if self.below else self._row_beside(row, i, y0)
            self.row_span.append((y0, end))
            y = end + self.row_gap + bottom_extra.get(i, 0.0)
        return y - self.row_gap

    def _row_beside(self, row: _Row, i: int, y0: float) -> float:
        """Place a row: job and data from the same top, side jobs in a column of their own."""
        job_h = 0.0
        if row.main is not None:
            job_h = self._put_job(row.main, self.job_x, y0, self.job_w, i, False)
        cur = y0
        for d in (*row.inputs, *row.writes):
            cur += self._put_store(d, self.data_x, cur, self.store_w, i) + DGAP
        bottom = max(y0 + job_h, cur - DGAP)
        sy = cur  # side jobs start below the data of the main job, so no data line crosses them
        for node, writes in row.side:
            jh = self._put_job(node, self.side_x, sy, self.side_w, i, True)
            wy = max(cur, sy)
            for d in writes:
                wy += self._put_store(d, self.data_x, wy, self.store_w, i) + DGAP
            cur = wy
            bottom = max(bottom, sy + jh, wy - DGAP)
            sy += jh + DGAP
        return bottom

    def _row_below(self, row: _Row, i: int, y0: float) -> float:
        """Place a row at a narrow width: the job, then its data and side jobs below it."""
        sx, sw = self.job_x + INDENT, self.store_w
        job_h = 0.0
        cur = y0
        for d in row.inputs:  # what the job reads comes first, so the figure reads downwards
            cur += self._put_store(d, sx, cur, sw, i) + DGAP
        job_y = cur
        if row.main is not None:
            job_h = self._put_job(row.main, self.job_x, job_y, self.job_w, i, False)
            cur = job_y + job_h + DGAP
        for d in row.writes:
            cur += self._put_store(d, sx, cur, sw, i) + DGAP
        for node, writes in row.side:
            cur += self._put_job(node, sx, cur, sw, i, True) + DGAP
            for d in writes:
                cur += self._put_store(d, sx + 26.0, cur, sw - 26.0, i) + DGAP
        return max(job_y + job_h, cur - DGAP)

    # drawing ----------------------------------------------------------------------------

    def build(self) -> Scene:
        scene, theme, model = self.scene, self.theme, self.model
        total = self._columns()
        inner = total - 2 * MARGIN
        y = title_block(scene, model, theme, x=MARGIN, y=40, width=inner, detail=self.detail)
        if any(n.exec is not None for n in model.nodes):
            # its own line under the title block, so a block of gaps never overprints it
            gap = bool(plan_gaps(model) or plan_coverage(model))
            scene.text(
                MARGIN,
                y + (6 if gap else -8),
                PLAN_NOTE,
                size=SIZE["small"],
                fill=theme.colors.muted,
            )
            y += 28 if gap else 14
        y = self._place(y + 8)
        self._frames()
        self._headings()
        for p in self.placed.values():
            self._draw_node(p)
        self._edges()
        y += 28
        y = self._key(y, inner)
        note = [TIME_NOTE] if self.detail == "full" and drawn_times(model) else []
        note += self.notes
        y = footer(
            scene, model, theme, x=MARGIN, y=y + 6, width=inner, detail=self.detail, extra=note
        )
        scene.meta["layout"] = "hpc-plan"
        scene.meta["direction"] = self.direction
        jobs = sum(1 for p in self.placed.values() if p.kind == "job")
        stores = len(self.placed) - jobs
        way = "left to right" if self.direction == "LR" else "top to bottom"
        scene.desc = (
            f"Execution plan of {model.title}: {jobs} steps from {way} with "
            f"typed dependencies and {stores} data nodes with their storage."
        )
        return scene.fit(margin=MARGIN, min_width=total)

    def _draw_node(self, p: _Place) -> None:
        node, box = p.node, p.box
        g = self.scene.group(node=node.id, role="node", title=node.label)
        axis = 18.0 if self.below and p.kind == "job" and not p.side else None
        if p.kind == "job":
            p.ports = draw_job(
                g,
                node,
                box,
                self.theme,
                detail=self.detail,
                runs=self.model.runs,
                dims=self.dims,
                axis=axis,
                failure_only=p.side,
                plan=self.model.plan,
            )
            body = body_box(node, box)
            self._default_word(g, node, body)
        else:
            p.ports = draw_store(g, node, box, self.theme, detail=self.detail)
            body = box
        if node.status is not None:
            status_mark(g, body.x2 - 9, body.y + 9, node.status, self.theme, r=6.0)

    def _default_word(self, g: Canvas, node: NodeView, body: Box) -> None:
        if any(grp.declared_default == node.id for grp in self.model.groups_of(node.id, "one_of")):
            offset = 24.0 if node.status is not None else 8.0
            g.text(
                body.x2 - offset,
                body.y + 12,
                "default",
                size=SIZE["small"],
                fill=self.theme.colors.muted,
                anchor="end",
            )

    def _frames(self) -> None:
        main = {p.node.id: p for p in self.placed.values() if p.kind == "job" and not p.side}
        for grp in self.model.groups:
            if grp.kind == "stage":
                continue
            boxes = [main[m].box for m in grp.members if m in main]
            if not boxes:
                continue
            u = boxes[0]
            for b in boxes[1:]:
                u = u.union(b)
            frame = Box(u.x - 12, u.y - 28, u.w + 24, u.h + 40)
            group_frame(
                self.scene, frame, grp.kind, self.theme, label=grp.title, detail=self.detail
            )

    def _headings(self) -> None:
        c = self.theme.colors
        spans: list[tuple[float, float, str, str, str | None]] = []
        for g in self.model.groups:
            if g.kind != "stage":
                continue
            boxes = [self.placed[m].box for m in g.members if m in self.placed]
            if boxes:  # a heading spans the rows of its own members only
                top = min(b.y for b in boxes)
                end = max(b.y2 for b in boxes)
                spans.append((top, end, g.tag or "", g.title, g.sublabel))
        spans.sort(key=lambda s: s[0])
        lanes: list[float] = []  # bottom of the last rule in each lane
        cursor = -1e9
        width = self.head_w - 28
        out = self.scene.group(role="stage-tag")
        for top, end, tag, title, sub in spans:
            lane = next((i for i, b in enumerate(lanes) if b < top - 1), len(lanes))
            if lane == len(lanes):
                lanes.append(end)
            lanes[lane] = end
            x_rule = MARGIN + self.head_w - 10 - 5 * lane
            out.line(x_rule, top, x_rule, end, stroke=c.edge, sw=1.5, cap="butt")
            y = max(top + 14, cursor + 6)
            first = True
            for line in wrap_tokens(title, width - (14 if tag else 0), SIZE["label"], "sans", 600):
                if first and tag:
                    out.text(
                        MARGIN,
                        y,
                        [Span(f"{tag}  ", weight=700), Span(line, weight=600)],
                        size=SIZE["label"],
                        fill=c.ink,
                    )
                else:
                    out.text(
                        MARGIN + (14 if tag else 0), y, line, size=SIZE["label"], fill=c.ink,
                        weight=600,
                    )  # fmt: skip
                first = False
                y += SIZE["label"] * 1.3
            if sub and self.full:
                for line in wrap_tokens(sub, width, SIZE["small"], "mono"):
                    out.text(MARGIN, y, line, size=SIZE["small"], fill=c.muted, family="mono")
                    y += SIZE["small"] * 1.3
            cursor = y - 8

    # edges ------------------------------------------------------------------------------

    def _edges(self) -> None:
        self.lane = 0
        placed = self.placed
        data_edges: list[EdgeView] = []
        for e in self.model.edges:
            if e.kind == "reference" or e.source == e.target:
                continue
            a, b = placed.get(e.source), placed.get(e.target)
            if a is None or b is None or a.kind == b.kind:
                continue
            data_edges.append(e)
        self._attach(data_edges)
        ports: dict[tuple[str, str], float] = {}
        for pl in placed.values():
            if pl.kind != "job" or pl.side:
                continue
            self._allocate(pl, data_edges, ports)
        routes: dict[tuple[str, str], list[Point]] = {}
        for e in data_edges:
            a, b = placed[e.source], placed[e.target]
            job, store = (a, b) if a.kind == "job" else (b, a)
            routes[(e.source, e.target)] = self._data_route(
                job,
                store,
                a.kind == "job",
                ports.get((e.source, e.target)),
                self.attach[(e.source, e.target)],
            )
        self.data_pts = list(routes.values())
        together = _together(routes)
        for e in data_edges:
            key = (e.source, e.target)
            self._hairline(e, routes[key], key in together)
        self._job_links(ports)

    def _attach(self, data_edges: list[EdgeView]) -> None:
        """Give each data line its own height on the data node: writes first, then reads."""
        placed = self.placed
        at: dict[str, list[EdgeView]] = {}
        for e in data_edges:
            store = e.target if placed[e.target].kind == "store" else e.source
            at.setdefault(store, []).append(e)
        for store, edges in at.items():
            edges.sort(
                key=lambda e: (
                    placed[e.source].kind != "job",
                    placed[e.source].box.cy + placed[e.target].box.cy,
                )
            )
            for i, e in enumerate(edges):
                self.attach[(e.source, e.target)] = (
                    placed[store].box.cy + (i - (len(edges) - 1) / 2) * 14.0
                )

    def _allocate(
        self, job: _Place, data_edges: list[EdgeView], ports: dict[tuple[str, str], float]
    ) -> None:
        """Give each right-side connection of a main job its own height on the card."""
        placed = self.placed
        body = body_box(job.node, job.box)
        reads = [e for e in data_edges if e.target == job.node.id]
        writes = [e for e in data_edges if e.source == job.node.id]
        deps = [
            e
            for e in self._job_edges()
            if e.source == job.node.id and e.target in placed and placed[e.target].side
        ]
        top, bottom = body.y + 22.0, body.y2 - 10.0
        wants: list[tuple[float, tuple[str, str]]] = []
        for e in reads:
            key = (e.source, e.target)
            wants.append((top if self.below else self.attach[key], key))
        if not self.below:
            wants += [(self.attach[(e.source, e.target)], (e.source, e.target)) for e in writes]
        wants += [(placed[e.target].box.cy, (e.source, e.target)) for e in deps]
        wants.sort(key=lambda w: w[0])
        for (_, key), y in zip(wants, _spread(top, bottom, [w[0] for w in wants]), strict=True):
            ports[key] = y

    def _next_lane(self, base: float) -> float:
        self.lane += 1
        return base + LANE_STEP * (self.lane % 6)

    def _hairline(self, e: EdgeView, pts: list[Point], together: bool) -> None:
        write = self.placed[e.source].kind == "job"
        grp = self.scene.group(
            role="edge",
            data={"source": e.source, "target": e.target, "access": "write" if write else "read"},
        )
        grp.title = f"{e.source} to {e.target}"
        data_line(grp, _poly(pts), pts[-1], self.theme, write=write)
        if together or _length(pts) > LONG_LINE:
            self._data_word(grp, pts, "write" if write else "read")

    def _data_word(self, grp: Canvas, pts: list[Point], word: str) -> None:
        """Print ``read`` or ``write`` on a horizontal run of a data line, near its data node."""
        c = self.theme.colors
        size = SIZE["small"]
        tw = text_width(word, size)
        runs = [(a, b) for a, b in itertools.pairwise(pts) if abs(a[1] - b[1]) < 0.5]
        if not runs:
            return
        last = (pts[-2], pts[-1])
        near = last in runs and _run_len(last) >= tw + 40
        a, b = last if near else max(runs, key=_run_len)
        if _run_len((a, b)) < tw + 24:
            return
        sign = 1.0 if b[0] > a[0] else -1.0
        cx = b[0] - sign * (tw / 2 + 14) if near else (a[0] + b[0]) / 2
        cy = a[1]
        grp.text(
            cx - tw / 2, cy - LABEL_OFFSET - 3, word, size=size, fill=c.muted
        )  # above the line

    def _data_route(
        self, job: _Place, store: _Place, write: bool, port_y: float | None, at: float
    ) -> list[Point]:
        """Return the route of a data line from the job to the data node."""
        jb, sb = job.box, store.box
        body = body_box(job.node, jb)
        if job.side:
            return self._side_route(job, store, at)
        y = port_y if port_y is not None else jb.cy
        if has_fan(job.node):  # a wire ends on the front card of a stack, not on the cards behind
            front = stack_front(body)
            y = min(max(y, front.y + 10.0), front.y2 - 10.0)
            jb = Box(jb.x, jb.y, front.x2 - jb.x, jb.h)
        if self.below:
            if write:
                x_t = jb.x + 46.0  # 28 px from the dependency line at 18
                return [(x_t, body.y2), (x_t, at), (sb.x, at)]
            xr = self._next_lane(jb.x2 + 14.0)
            return [(jb.x2, y), (xr, y), (xr, at), (sb.x2, at)]
        if abs(y - at) < 1.5:
            return [(jb.x2, at), (sb.x, at)]
        xl = self._next_lane(jb.x2 + 14.0)
        return [(jb.x2, y), (xl, y), (xl, at), (sb.x, at)]

    def _side_route(self, job: _Place, store: _Place, at: float) -> list[Point]:
        jb, sb = job.box, store.box
        body = body_box(job.node, jb)
        if self.below:
            x_t = sb.x - 14.0
            return [(x_t, body.y2), (x_t, at), (sb.x, at)]
        y = min(max(at, body.y + 22.0), body.y2 - 10.0)
        if abs(y - at) < 1.5:
            return [(jb.x2, at), (sb.x, at)]
        xm = (jb.x2 + sb.x) / 2
        return [(jb.x2, y), (xm, y), (xm, at), (sb.x, at)]

    def _job_links(self, ports: dict[tuple[str, str], float]) -> None:
        main_rows = [r.main.id for r in self.rows if r.main is not None]
        index = {m: i for i, m in enumerate(main_rows)}
        far = 0
        for e in self._job_edges():
            a, b = self.placed[e.source], self.placed[e.target]
            pts: list[Point]
            if e.source in index and e.target in index and index[e.target] - index[e.source] == 1:
                pts = [a.ports["bottom"], b.ports["top"]]
            elif a.kind == "job" and not a.side and b.side and e.dependency == "afternotok":
                y = ports.get((e.source, e.target), body_box(a.node, a.box).y2 - 12)
                ab, bb = a.box, b.box
                if self.below:
                    xr = ab.x2 + 76.0  # clear of the data lanes, which end 49 px from the card
                    pts = [(ab.x2, y), (xr, y), (xr, bb.cy), (bb.x2, bb.cy)]
                elif bb.y + 14.0 <= y <= bb.y2 - 10.0:  # straight into the side job
                    pts = [(ab.x2, y), (bb.x, y)]
                else:
                    xl = ab.x2 + GUTTER_A - 36.0
                    pts = [(ab.x2, y), (xl, y), (xl, bb.cy), (bb.x, bb.cy)]
            else:
                far += 1
                xl = min(a.box.x, b.box.x) - 44.0 - 8.0 * far
                pts = [
                    (a.box.x, a.box.cy),
                    (xl, a.box.cy),
                    (xl, b.box.cy),
                    (b.box.x, b.box.cy),
                ]
            self._link(e, pts)

    def _link(self, e: EdgeView, pts: list[Point]) -> None:
        g = self.scene.group(role="edge", data={"source": e.source, "target": e.target})
        g.title = f"{e.source} to {e.target}" + (f" ({e.dependency})" if e.dependency else "")
        if e.dependency == "afternotok":
            self._notok(g, pts, e)
            return
        if e.dependency:
            row_end = self.row_span[self.placed[e.source].row][1]
            if self.below and self._adjacent(e) and row_end > pts[0][1] + 1:
                # the line runs past the data of the row: put its word in the gap below the row
                dependency_edge(g, pts, self.theme, e.dependency, label=False)
                box: Box | None = self._gap_word(g, e.dependency, pts[0][0], row_end + 18.0)
            else:
                box = dependency_edge(
                    g, pts, self.theme, e.dependency, label=True, side=self._word_side(e, pts)
                )
            if box is not None and self.full:
                self._meaning(g, box, e, pts)
            return
        self._plain(g, pts)

    def _plain(self, g: Canvas, pts: list[Point]) -> None:
        """Draw a control edge that names no dependency: a quiet dashed arrow."""
        c = self.theme.colors
        end, prev = pts[-1], pts[-2]
        angle = math.atan2(end[1] - prev[1], end[0] - prev[0])
        cut = [*pts[:-1], (end[0] - 5.6 * math.cos(angle), end[1] - 5.6 * math.sin(angle))]
        g.path(_poly(cut), stroke=c.muted, sw=1.2, dash="5 4", cap="butt")
        g.arrow_head(end[0], end[1], angle, fill=c.muted, size=7.0)

    def _notok(self, g: Canvas, pts: list[Point], e: EdgeView) -> None:
        """Draw the afternotok line with its mark, word and meaning ON the line.

        The label sits where the line itself runs, at a place that is clear of every
        data line. On a vertical run the mark is on the line with the word below it.
        On a horizontal run the mark and the word follow each other along the line.
        """
        c = self.theme.colors
        fail = self.theme.status.fail
        end, prev = pts[-1], pts[-2]
        angle = math.atan2(end[1] - prev[1], end[0] - prev[0])
        tip = (end[0] - 5.6 * math.cos(angle), end[1] - 5.6 * math.sin(angle))
        d = _poly([*pts[:-1], tip])
        g.path(d, stroke=fail, sw=4.2, cap="butt")
        g.path(d, stroke=c.canvas, sw=1.8, cap="butt")
        g.arrow_head(end[0], end[1], angle, fill=fail, size=7.0)
        size = SIZE["small"]
        word = e.dependency or ""
        tw = text_width(word, size, "mono")
        text = dependency_meaning(word, has_fan(self.placed[e.source].node)) if self.full else ""
        room = 150.0
        if self.layout.width is not None:  # never run past the target width
            room = max(70.0, min(room, self.layout.width - MARGIN - max(x for x, _ in pts) - 10.0))
        lines = wrap_tokens(text, room, size) if text else []
        longest = max(itertools.pairwise(pts), key=lambda seg: math.dist(*seg))
        vertical = abs(longest[0][0] - longest[1][0]) < 0.5
        foot = self._notok_spot(pts, tw, len(lines), vertical)
        x, y = foot
        if vertical:
            self._mark(g, x, y)
            self._word(g, word, x, y + 17.0, tw)
            top, left, anchor = y + 27.0, x + 8.0, "start"
        else:
            bw = tw + 14.0 + 8.0
            self.scene_rect(g, x - bw / 2, y - (size + 6) / 2, bw, size + 6)
            self._mark(g, x - bw / 2 + 9.0, y)
            g.text(
                x - bw / 2 + 4 + 14, y + size * 0.36, word, size=size, fill=c.muted, family="mono"
            )
            top, left, anchor = y + (size + 6) / 2 + 1.0, x, "middle"
        for k, line in enumerate(lines):
            lw = text_width(line, size)
            lx = left - lw / 2 if anchor == "middle" else left
            g.rect(lx - 3, top + k * 14.0, lw + 6, 15, fill=c.canvas, rx=2)
            g.text(lx, top + k * 14.0 + 11.5, line, size=size, fill=c.muted)

    def scene_rect(self, g: Canvas, x: float, y: float, w: float, h: float) -> None:
        g.rect(x, y, w, h, fill=self.theme.colors.canvas, rx=2)

    def _mark(self, g: Canvas, x: float, y: float) -> None:
        self.scene_rect(g, x - 7, y - 7, 14, 14)
        status_mark(g, x, y, "fail", self.theme, r=5.0)

    def _word(self, g: Canvas, word: str, x: float, y: float, tw: float) -> None:
        size = SIZE["small"]
        self.scene_rect(g, x - tw / 2 - 4, y - (size + 6) / 2, tw + 8, size + 6)
        g.text(
            x - tw / 2, y + size * 0.36, word, size=size, fill=self.theme.colors.muted,
            family="mono",
        )  # fmt: skip

    def _notok_spot(self, pts: list[Point], tw: float, notes: int, vertical: bool) -> Point:
        """Pick the centre of the label on the line: the free place nearest to the middle."""
        runs = [
            (a, b)
            for a, b in itertools.pairwise(pts)
            if (abs(a[0] - b[0]) < 0.5 if vertical else abs(a[1] - b[1]) < 0.5)
        ]
        if not runs:
            runs = [max(itertools.pairwise(pts), key=lambda s: math.dist(*s))]
        runs.sort(key=lambda r: -math.dist(*r))
        best: Point | None = None
        for a, b in runs:
            n = max(1, int(math.dist(a, b) / 4))
            steps = sorted(range(n + 1), key=lambda i: abs(i - n / 2))
            for i in steps:
                t = i / n
                x, y = a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t
                if not self._near_data(x, y, tw, notes, vertical, a, b):
                    return (x, y)
            if best is None:
                best = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
        assert best is not None
        return best

    def _near_data(
        self, x: float, y: float, tw: float, notes: int, vertical: bool, a: Point, b: Point
    ) -> bool:
        """Tell whether a data line comes within 24 px of the mark or into the label."""
        if vertical:
            if min(a[1], b[1]) + 12 > y or y + 27.0 + 14.0 * notes > max(a[1], b[1]) - 4:
                return True
            boxes = [
                (x - 24, y - 12, x + 24, y + 12),
                (x - tw / 2 - 10, y + 6, x + tw / 2 + 10, y + 28),
            ]
            if notes:
                boxes.append((x, y + 27, x + 160, y + 27 + 14.0 * notes + 2))
        else:
            half = (tw + 22.0) / 2
            if x - half < min(a[0], b[0]) + 8 or x + half > max(a[0], b[0]) - 8:
                return True
            boxes = [
                (x - half - 24, y - 12, x - half + 24, y + 12),
                (x - half - 4, y - 11, x + half + 4, y + 11),
            ]
            if notes:
                boxes.append((x - 80, y + 10, x + 80, y + 12 + 14.0 * notes))
        return any(_hits(self.data_pts, bx) for bx in boxes)

    def _gap_word(self, g: Canvas, word: str, cx: float, cy: float) -> Box:
        c = self.theme.colors
        size = SIZE["small"]
        bw, bh = text_width(word, size, "mono"), size + 2.0
        x = cx + LABEL_OFFSET  # beside the line, never on it
        g.text(x, cy + size * 0.36, word, size=size, fill=c.muted, family="mono")
        return Box(x, cy - bh / 2, bw, bh)

    def _meaning(self, g: Canvas, box: Box, e: EdgeView, pts: list[Point]) -> None:
        """Print what the dependency word means, quiet and small, clear of the line."""
        assert e.dependency is not None
        placed = self.placed
        text = dependency_meaning(e.dependency, has_fan(placed[e.source].node))
        if not text:
            return
        c = self.theme.colors
        size = SIZE["small"]
        _, along_x = dependency_label_box(pts, e.dependency)
        top = box.y2 + 1
        if along_x:  # one line, centred under the line that carries the word
            lines, x, anchor = [text], box.cx, "middle"
            top = box.y2 + LABEL_OFFSET + 1
        elif not self._adjacent(e):  # a far edge runs in the left margin: text to its left
            lines, x, anchor = wrap_tokens(text, 150.0, size), box.x2, "end"
        else:
            room = placed[e.source].box.x2 - 6 - box.x
            width = max(room, 175.0)
            if text_width(text, size) > width:  # two balanced lines, not one word on the second
                width = text_width(text, size) / 2 + 30.0
            lines, x, anchor = wrap_tokens(text, width, size), box.x, "start"
        for k, line in enumerate(lines):
            tw = text_width(line, size)
            left = {"middle": x - tw / 2, "start": x, "end": x - tw}[anchor]
            y = top + k * 14.0
            g.rect(left - 3, y, tw + 6, 15, fill=c.canvas, rx=2)
            g.text(left, y + 11.5, line, size=size, fill=c.muted)

    def _word_side(self, e: EdgeView, pts: list[Point]) -> int:
        """Return 1 for the usual side of a dependency word, -1 for the left of a far edge."""
        assert e.dependency is not None
        _, along_x = dependency_label_box(pts, e.dependency)
        return 1 if along_x or self._adjacent(e) else -1

    def _adjacent(self, e: EdgeView) -> bool:
        index = {r.main.id: i for i, r in enumerate(self.rows) if r.main is not None}
        return e.source in index and e.target in index and index[e.target] - index[e.source] == 1

    # key and legend ---------------------------------------------------------------------

    def _key(self, y: float, inner: float) -> float:
        if not self.layout.opt["legend"]:
            return y
        y = exec_key(
            self.scene,
            MARGIN,
            y,
            self.theme,
            self.model,
            inner,
            detail=self.detail,
            data_lines=self.show_data,
            fans=True,  # an array card carries its fan marks
        )
        used: dict[str, Dim] = {}
        for p in self.placed.values():
            if p.kind == "job" and p.node.exec is not None and p.node.exec.array is not None:
                name = p.node.exec.array.over
                if name and name in self.dims:
                    used[name] = self.dims[name]
            elif p.kind == "store":
                for d in p.node.dims or ():
                    used[d.name] = d
        order = [d for d in self.model.dims if d.name in used]
        if order:
            y = legend(self.scene, MARGIN, y + 12, order, self.theme, inner)
        return y


@dataclass
class _Link:
    """A wire drawn from an earlier column to a later one, with the ports it needs."""

    key: tuple[str, str, str]
    src: _Place
    dst: _Place
    edge: EdgeView
    job_end: str = ""  # "src" or "dst": the end of a data link that is the job card
    sy: float = 0.0
    dy: float = 0.0


class _LrBuilder(_Builder):
    """The plan left to right: one column per step, rows that step down when it is too wide.

    A column holds the data a job reads above it, the job, then the data it writes below.
    Jobs of one row share a top, so the dependency between neighbours is one straight wire
    in the gutter. Wires that skip a column, or join two rows, run in the channel between
    the rows and in lanes beside the columns.
    """

    direction = "LR"

    def __init__(
        self,
        layout: HpcPlan,
        model: SemanticModel,
        detail: str,
        theme: Theme,
        notes: Sequence[str] = (),
    ) -> None:
        super().__init__(layout, model, detail, theme, notes)
        self.below = True  # job cards carry their fan marks at the left, as in the narrow figure
        self.gutter = LR_GUTTER[detail]
        self.pad = 0.0
        self.total = 0.0
        self.bands: list[list[int]] = []
        self.band_of: dict[int, int] = {}
        self.col_x: dict[int, float] = {}
        self.band_y0: list[float] = []
        self.job_top: list[float] = []
        self.band_bottom: list[float] = []
        self.head_h: list[float] = []
        self.heads: list[list[_Head]] = []
        self.lane_y: list[list[float]] = []
        self.lanes: dict[tuple[str, int], int] = {}
        self.step_of: dict[str, int] = {}

    # sizes and columns ------------------------------------------------------------------

    def fits(self) -> bool:
        """Choose the rows and the card width. Return ``False`` when not even one column fits."""
        n = len(self.rows)
        if n == 0:
            return False
        g, job, lo = self.gutter, JOB_WIDTH[self.detail], LR_MIN_JOB[self.detail]
        want = self.layout.width
        if want is None or 2 * MARGIN + n * job + (n - 1) * g <= want + 0.5:
            self.bands, self.job_w = [list(range(n))], job
        elif 2 * MARGIN + n * lo + (n - 1) * g <= want:
            self.bands = [list(range(n))]
            self.job_w = (want - 2 * MARGIN - (n - 1) * g) / n
        else:
            pad = LR_PAD + (SIDE_ROOM if self.has_side else 0.0)
            avail = want - 2 * MARGIN - 2 * pad
            k = int((avail + g) // (lo + g))
            if k < 1:
                return False
            bands = math.ceil(n / k)
            per = math.ceil(n / bands)
            self.bands = [list(range(i, min(i + per, n))) for i in range(0, n, per)]
            self.job_w = min(job, (avail - (per - 1) * g) / per)
            self.pad = pad
        self.store_w = self.job_w - LR_INDENT
        for b, steps in enumerate(self.bands):
            for j, i in enumerate(steps):
                self.band_of[i] = b
                self.col_x[i] = MARGIN + self.pad + j * (self.job_w + g)
        for i, row in enumerate(self.rows):
            for node in (row.main, *row.inputs, *row.writes):
                if node is not None:
                    self.step_of[node.id] = i
            for node, writes in row.side:
                self.step_of[node.id] = i
                for d in writes:
                    self.step_of[d.id] = i
        wide = max(len(b) for b in self.bands)
        total = 2 * MARGIN + 2 * self.pad + wide * self.job_w + (wide - 1) * g
        total += SIDE_ROOM if self.has_side and self.pad == 0 else 0.0
        self.total = max(total, min(704.0, want) if want else 704.0)
        return True

    def _columns(self) -> float:
        return self.total

    # placement --------------------------------------------------------------------------

    def _framed(self) -> set[int]:
        """The steps whose job stands in a one_of or each_of frame."""
        main = {r.main.id: i for i, r in enumerate(self.rows) if r.main is not None}
        return {
            main[m] for g in self.model.groups if g.kind != "stage" for m in g.members if m in main
        }

    def _plan_heads(self) -> None:
        """Lay the stage headings out above the columns of their members, row by row."""
        self.heads = [[] for _ in self.bands]
        self.head_h = [0.0] * len(self.bands)
        self.lane_y = [[0.0] for _ in self.bands]
        small, label = SIZE["small"], SIZE["label"]
        for grp in self.model.groups:
            if grp.kind != "stage":
                continue
            steps = {self.step_of[m] for m in grp.members if m in self.step_of}
            for b, band in enumerate(self.bands):
                mine = [i for i in band if i in steps]
                if not mine:
                    continue
                x0, x1 = self.col_x[min(mine)], self.col_x[max(mine)] + self.job_w
                tag = grp.tag or ""
                lines = wrap_tokens(grp.title, x1 - x0 - (14 if tag else 0), label, "sans", 600)
                sub = wrap_tokens(grp.sublabel, x1 - x0, small, "mono") if grp.sublabel else []
                sub = sub if self.full else []
                high = len(lines) * label * 1.3 + len(sub) * small * 1.3 + 6.0
                self.heads[b].append(_Head(x0, x1, high, lines, tag, sub))
        for b, items in enumerate(self.heads):
            items.sort(key=lambda it: it.x0)
            ends: list[float] = []  # right end of the last heading in each lane
            height: list[float] = []
            for item in items:
                lane = next((k for k, e in enumerate(ends) if e <= item.x0 + 1), len(ends))
                if lane == len(ends):
                    ends.append(item.x1)
                    height.append(item.high)
                ends[lane] = item.x1
                height[lane] = max(height[lane], item.high)
                item.lane = lane
            self.head_h[b] = sum(height) + (4.0 if height else 0.0)
            self.lane_y[b] = list(itertools.accumulate([0.0, *height]))

    def _place(self, y: float) -> float:
        self._plan_heads()
        framed = self._framed()
        for b, steps in enumerate(self.bands):
            rise: dict[int, float] = {}
            for i in steps:
                heights = [
                    measure_store(d, self.theme, detail=self.detail, width=self.store_w)[1]
                    for d in self.rows[i].inputs
                ]
                rise[i] = sum(h + DGAP for h in heights) + (30.0 if i in framed else 0.0)
            top = y + self.head_h[b] + max(rise.values())
            bottom = top
            for i in steps:
                bottom = max(bottom, self._column(i, top, rise[i]))
            self.band_y0.append(y)
            self.job_top.append(top)
            self.band_bottom.append(bottom)
            self.row_span.extend((top, bottom) for _ in steps)
            y = bottom + LR_BAND_GAP[self.detail]
        return y - LR_BAND_GAP[self.detail]

    def _column(self, i: int, top: float, rise: float) -> float:
        """Place the data above, the job and the data below of one step. Return its bottom."""
        row, x, sx = self.rows[i], self.col_x[i], self.col_x[i] + LR_INDENT
        cur = top - rise
        for d in row.inputs:
            alone = all(self.step_of.get(r, i) == i for r in d.outputs)
            wide = self.store_w + (40.0 if alone else 0.0)  # into the gutter, above the word
            cur += self._put_store(d, sx, cur, wide, i) + DGAP
        job_h = 0.0
        if row.main is not None:
            job_h = self._put_job(row.main, x, top, self.job_w, i, False)
        cur = top + job_h + DGAP
        for d in row.writes:
            cur += self._put_store(d, sx, cur, self.store_w, i) + DGAP
        for node, writes in row.side:
            cur += self._put_job(node, sx, cur, self.store_w, i, True) + DGAP
            for d in writes:
                cur += self._put_store(d, sx + 26.0, cur, self.store_w - 26.0, i) + DGAP
        return max(top + job_h, cur - DGAP)

    # frames and headings ----------------------------------------------------------------

    def _frames(self) -> None:
        main = {p.node.id: p for p in self.placed.values() if p.kind == "job" and not p.side}
        for grp in self.model.groups:
            if grp.kind == "stage":
                continue
            for band in self.bands:
                boxes = [main[m].box for m in grp.members if m in main and main[m].row in band]
                if not boxes:
                    continue
                u = boxes[0]
                for bx in boxes[1:]:
                    u = u.union(bx)
                frame = Box(u.x - 12, u.y - 28, u.w + 24, u.h + 40)
                group_frame(
                    self.scene, frame, grp.kind, self.theme, label=grp.title, detail=self.detail
                )

    def _headings(self) -> None:
        c = self.theme.colors
        small, label = SIZE["small"], SIZE["label"]
        out = self.scene.group(role="stage-tag")
        for b, items in enumerate(self.heads):
            for item in items:
                y = self.band_y0[b] + self.lane_y[b][item.lane] + label
                for k, line in enumerate(item.lines):
                    if k == 0 and item.tag:
                        spans = [Span(f"{item.tag}  ", weight=700), Span(line, weight=600)]
                        out.text(item.x0, y, spans, size=label, fill=c.ink)
                    else:
                        x = item.x0 + (14 if item.tag else 0)
                        out.text(x, y, line, size=label, fill=c.ink, weight=600)
                    y += label * 1.3
                for line in item.sub:
                    out.text(item.x0, y, line, size=small, fill=c.muted, family="mono")
                    y += small * 1.3

    # wires ------------------------------------------------------------------------------

    def _lane(self, kind: str, index: int) -> int:
        k = self.lanes.get((kind, index), 0)
        self.lanes[(kind, index)] = k + 1
        return k

    def _hop(self, a: Point, ca: int, b: Point, cb: int) -> list[Point]:
        """Route from the right edge ``a`` of column ``ca`` to the left edge ``b`` of ``cb``."""
        ba, bb = self.band_of[ca], self.band_of[cb]
        if ba == bb and cb == ca + 1:
            if abs(a[1] - b[1]) < 0.5:
                return [a, (b[0], a[1])]
            xm = b[0] - 16.0 - LANE * self._lane("L", cb)
            return [a, (xm, a[1]), (xm, b[1]), b]
        gap = ba if ba == bb else bb - 1
        ych = self.band_bottom[gap] + 18.0 + 8.0 * self._lane("C", gap)
        near = 14.0 + (SIDE_ROOM if self.rows[ca].side else 0.0)
        xs = self.col_x[ca] + self.job_w + near + LANE * self._lane("R", ca)
        xt = self.col_x[cb] - 16.0 - LANE * self._lane("L", cb)
        return [a, (xs, a[1]), (xs, ych), (xt, ych), (xt, b[1]), b]

    def _ports(self, links: list[_Link]) -> None:
        """Give every wire that leaves or enters a job its own height on the card edge."""
        outs: dict[str, list[_Link]] = {}
        ins: dict[str, list[_Link]] = {}
        for link in links:
            if link.src.kind == "job":
                outs.setdefault(link.src.node.id, []).append(link)
            if link.dst.kind == "job":
                ins.setdefault(link.dst.node.id, []).append(link)
        for table, is_out in ((outs, True), (ins, False)):
            for jid, group in table.items():
                job = self.placed[jid]
                body = body_box(job.node, job.box)
                ref = self.job_top[self.band_of[job.row]] + FAN + TOP_PORT
                low = body.y2 - 10.0

                def far(lk: _Link, out: bool = is_out, jid: str = jid) -> tuple[bool, int, float]:
                    other = lk.dst if out else lk.src
                    near = abs(self.step_of[other.node.id] - self.step_of[jid])
                    return (lk.key[0] != "dep", near, other.box.cy)

                deps = sum(1 for lk in group if lk.key[0] == "dep")
                for k, link in enumerate(sorted(group, key=far)):
                    gap = 20.0 if not is_out and deps and link.key[0] == "data" else 0.0
                    y = min(ref + SPACING * k + gap, low)
                    if is_out:
                        link.sy = y
                    else:
                        link.dy = y

    def _edges(self) -> None:
        self.lanes = {}
        placed = self.placed
        links: list[_Link] = []
        data_edges: list[EdgeView] = []
        for e in self.model.edges:
            if e.kind == "reference" or e.source == e.target:
                continue
            a, b = placed.get(e.source), placed.get(e.target)
            if a is None or b is None or a.kind == b.kind:
                continue
            data_edges.append(e)
        self._attach(data_edges)
        trunks: list[EdgeView] = []
        for e in data_edges:
            a, b = placed[e.source], placed[e.target]
            job, store = (a, b) if a.kind == "job" else (b, a)
            key = ("data", e.source, e.target)
            if job.side or job.row == store.row:
                trunks.append(e)
            elif store.row > job.row:
                links.append(_Link(key, job, store, e, "src"))
            else:
                links.append(_Link(key, store, job, e, "dst"))
        deps: list[_Link] = []
        for e in self._job_edges():
            a, b = placed[e.source], placed[e.target]
            if not b.side:
                deps.append(_Link(("dep", e.source, e.target), a, b, e))
        links += deps
        self._ports(links)
        routes: dict[tuple[str, str], list[Point]] = {}
        wires = {link.key: self._wire(link) for link in links}
        for e in trunks:
            a, b = placed[e.source], placed[e.target]
            job, store = (a, b) if a.kind == "job" else (b, a)
            routes[(e.source, e.target)] = self._trunk(
                job, store, self.attach[(e.source, e.target)]
            )
        for link in links:
            if link.key[0] == "data":
                pts = wires[link.key]
                routes[(link.edge.source, link.edge.target)] = (
                    pts[::-1] if link.job_end == "dst" else pts
                )
        self.data_pts = list(routes.values())
        together = _together(routes)
        for e in data_edges:
            pair = (e.source, e.target)
            self._hairline(e, routes[pair], pair in together)
        for link in deps:
            self._link(link.edge, wires[link.key])
        self._side_links(links)

    def _wire(self, link: _Link) -> list[Point]:
        src, dst = link.src, link.dst
        at = self.attach.get((link.edge.source, link.edge.target), 0.0)
        a = (self._right(src), link.sy) if src.kind == "job" else (src.box.x2, at)
        b = (dst.box.x, link.dy) if dst.kind == "job" else (dst.box.x, at)
        return self._hop(a, self.step_of[src.node.id], b, self.step_of[dst.node.id])

    def _right(self, job: _Place) -> float:
        """The right edge a wire leaves from: the edge of the back sheet of a stack."""
        return job.box.x2

    def _trunk(self, job: _Place, store: _Place, at: float) -> list[Point]:
        """A data line between a job and the data node above or below it in its own column."""
        jb, sb = job.box, store.box
        if job.side:
            return self._side_route(job, store, at)
        body = body_box(job.node, jb)
        x_t = jb.x + LR_TRUNK  # clear of the fan marks, which stand at 18
        if sb.y2 <= body.y + 0.5:
            return [(x_t, body.y), (x_t, at), (sb.x, at)]
        return [(x_t, body.y2), (x_t, at), (sb.x, at)]

    def _side_links(self, links: list[_Link]) -> None:
        """The afternotok lines from a main job to the job that runs only on its failure."""
        used: dict[str, int] = {}
        for e in self._job_edges():
            a, b = self.placed[e.source], self.placed[e.target]
            if not b.side:
                continue
            body = body_box(a.node, a.box)
            k = used.get(e.source, 0)
            used[e.source] = k + 1
            taken = sum(1 for lk in links if lk.src is a)
            ref = self.job_top[self.band_of[a.row]] + FAN + TOP_PORT
            y = min(ref + SPACING * (taken + k), body.y2 - 10.0)
            xr = a.box.x2 + 44.0
            self._link(e, [(self._right(a), y), (xr, y), (xr, b.box.cy), (b.box.x2, b.box.cy)])

    # words ------------------------------------------------------------------------------

    def _link(self, e: EdgeView, pts: list[Point]) -> None:
        g = self.scene.group(role="edge", data={"source": e.source, "target": e.target})
        g.title = f"{e.source} to {e.target}" + (f" ({e.dependency})" if e.dependency else "")
        if e.dependency == "afternotok":
            self._notok(g, pts, e)
        elif e.dependency and len(clean_route(pts)) > 2:
            dependency_edge(g, pts, self.theme, e.dependency, label=False)
            self._channel_word(g, e, pts)
        elif e.dependency:
            box = dependency_edge(g, pts, self.theme, e.dependency, label=True)
            if box is not None and self.full:
                self._meaning_lr(g, box, e, pts)
        else:
            self._plain(g, pts)

    def _channel_word(self, g: Canvas, e: EdgeView, pts: list[Point]) -> None:
        """Print the word above the longest horizontal run of a wire that bends, near its start."""
        assert e.dependency is not None
        c = self.theme.colors
        size = SIZE["small"]
        runs = [(a, b) for a, b in itertools.pairwise(clean_route(pts)) if abs(a[1] - b[1]) < 0.5]
        a, b = max(runs, key=lambda r: abs(r[1][0] - r[0][0]))
        tw = text_width(e.dependency, size, "mono")
        lo, hi = min(a[0], b[0]), max(a[0], b[0])
        x = lo + 10.0 if hi - lo >= tw + 20.0 else (lo + hi) / 2 - tw / 2
        h = size + 2.0
        box = Box(x, a[1] - LABEL_OFFSET - h, tw, h)
        g.text(box.x, box.y2 - 3, e.dependency, size=size, fill=c.muted, family="mono")
        if self.full:
            self._meaning_lr(g, box, e, [(lo, a[1]), (hi, a[1])], left=True)

    def _meaning_lr(
        self, g: Canvas, box: Box, e: EdgeView, pts: list[Point], left: bool = False
    ) -> None:
        """Print what the dependency word means, small, under the wire and clear of it."""
        assert e.dependency is not None
        text = dependency_meaning(e.dependency, has_fan(self.placed[e.source].node))
        if not text:
            return
        c = self.theme.colors
        size = SIZE["small"]
        _, along_x = dependency_label_box(pts, e.dependency)
        if along_x:
            run = max(abs(b[0] - a[0]) for a, b in itertools.pairwise(pts))
            width = run - 16.0 if run < 200.0 else 300.0
            width = max(width, 60.0)
            if text_width(text, size) > width:  # two balanced lines, not one word on the second
                width = text_width(text, size) / 2 + 20.0
            lines = wrap_tokens(text, width, size)
            top, x, anchor = box.y2 + LABEL_OFFSET + 1, box.cx, "middle"
            if run < 200.0:  # the gloss stands above the word: both on one side of the wire
                top = box.y - 2.0 - len(lines) * 14.0
            if left:
                x, anchor = box.x, "start"
        else:
            lines, x, anchor = wrap_tokens(text, 150.0, size), box.x, "start"
            top = box.y2 + 1
        for k, line in enumerate(lines):
            tw = text_width(line, size)
            x0 = x - tw / 2 if anchor == "middle" else x
            y = top + k * 14.0
            g.rect(x0 - 3, y, tw + 6, 15, fill=c.canvas, rx=2)
            g.text(x0, y + 11.5, line, size=size, fill=c.muted)


@dataclass
class _Head:
    """A stage heading above the columns of its members."""

    x0: float
    x1: float
    high: float
    lines: list[str]
    tag: str
    sub: list[str]
    lane: int = 0


def _hits(routes: Sequence[Sequence[Point]], box: tuple[float, float, float, float]) -> bool:
    """Tell whether any route has a point inside the box (x0, y0, x1, y1)."""
    x0, y0, x1, y1 = box
    for pts in routes:
        for (ax, ay), (bx, by) in itertools.pairwise(pts):
            n = max(1, int(math.hypot(bx - ax, by - ay) / 3))
            for i in range(n + 1):
                px, py = ax + (bx - ax) * i / n, ay + (by - ay) * i / n
                if x0 <= px <= x1 and y0 <= py <= y1:
                    return True
    return False


def _length(pts: Sequence[Point]) -> float:
    return sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in itertools.pairwise(pts))


def _run_len(run: tuple[Point, Point]) -> float:
    return abs(run[1][0] - run[0][0])


def _together(routes: dict[tuple[str, str], list[Point]]) -> set[tuple[str, str]]:
    """Return the data lines that share a stretch of at least 12 px with another one."""
    out: set[tuple[str, str]] = set()
    items = list(routes.items())
    for i, (ka, ra) in enumerate(items):
        for kb, rb in items[i + 1 :]:
            if _shares(ra, rb):
                out.update((ka, kb))
    return out


def _shares(ra: list[Point], rb: list[Point]) -> bool:
    for a0, a1 in itertools.pairwise(ra):
        for b0, b1 in itertools.pairwise(rb):
            for axis in (0, 1):
                other = 1 - axis
                flat = abs(a0[other] - a1[other]) < 0.5 and abs(b0[other] - b1[other]) < 0.5
                if not flat or abs(a0[other] - b0[other]) > 8.0:
                    continue
                lo = max(min(a0[axis], a1[axis]), min(b0[axis], b1[axis]))
                hi = min(max(a0[axis], a1[axis]), max(b0[axis], b1[axis]))
                if hi - lo >= 12.0:
                    return True
    return False


__all__ = ["HpcPlan"]
