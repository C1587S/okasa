"""A line map: every dimension is a coloured line, every step a station across the lines.

A line ends where a step removes or replaces its dimension, and a new line starts in the
same slot. Inputs join as 45 degree branches. Lines run at 0, 45 and 90 degrees only. The
layout is for large flows and for readers outside the field, so it prints names, not
letters. Positions and lengths carry no size.
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from okasa.layouts import Layout, register
from okasa.provenance import plan_for
from okasa.provenance.doctext import (
    array_title,
    file_words,
    is_document,
    plan_without_guards,
)
from okasa.provenance.model import Output, PlanDocument, Step
from okasa.scene import dimflow
from okasa.scene.parts import PRESET_HOOK, SIZE, STATED_ROLES, footer, gaps_below
from okasa.scene.primitives import Canvas, Scene
from okasa.scene.text import text_width, wrap
from okasa.semantics.model import SemanticModel
from okasa.themes import Theme

MARGIN = 32.0
LINE_W = 8.0
CAP_W = 16.0
RING = 3.0
PAD = 6.0
RADIUS = 8.0
LABEL_W = 144.0
SUBTITLE = "Each line is a dimension. A line ends where a step removes or replaces it."
STYLE_SENTENCE = "Positions and lengths carry no size."
MAX_WIDTH = 1600.0
NARROW = 700.0
HEAD, CAPTION = 16.0, 14.0
FOLD_W = 44.0
TRANSFER_OFF = 40.0
LEGEND_PER_ROW = 4
STAGGER = math.sqrt(2.0) - 1.0
GAP_CAP = 1.3
CLEAR = 3.0
BEND_CLEAR = 8.0  # an ink line keeps this far from the bend of another line
MAX_TABS = 4  # a station names the lines it starts, up to this many
MAX_COLOURED = 3  # a branch of more lines than this is one 2 px ink line with a count
INK_W = 2.0
TAG_H = 14.0
LEVEL_SLACK = 40.0  # a tall label beside a capsule may slip this far along it
NEAR = 16.0  # a transfer label stays this close to its circle
MAX_WORD = 200.0  # a word wider than this is cut, so hostile text cannot widen the figure

Point = tuple[float, float]
Rect = tuple[float, float, float, float]  # x0, y0, x1, y1


# ------------------------------------------------------------------ nodes


@dataclass
class _Feed:
    """One array a step reads, as the map draws it."""

    name: str
    array: Output | None
    prod: _Node | None
    kind: str  # direct, transfer, external
    lacking: list[str]
    is_ref: bool = False
    quiet: bool = False  # adds no line and is read again: named in the reader's label


@dataclass
class _Node:
    """A station, a terminal or a sink. Geometry is in (u, v): u along the flow."""

    id: str
    kind: str  # station, load, sink, transfer
    step: Step | None = None
    array: Output | None = None
    number: str = ""
    title: str = ""
    col: float = 0.0
    row: int = 0
    ins: dict[str, int] = field(default_factory=dict)
    outs: dict[str, int] = field(default_factory=dict)
    all_out: list[str] = field(default_factory=list)
    changes: list[dimflow.Change] = field(default_factory=list)
    alt: str = ""
    wide: bool = False
    bundle: bool = False  # a terminal that sends one ink line for many lines
    also: list[str] = field(default_factory=list)  # quiet reads, named in the label
    joins: dict[str, int] = field(default_factory=dict)  # slots of branch lines that join
    tkind: str = ""  # transfer: lines, inline
    sources: list[str] = field(default_factory=list)
    anchor: _Node | None = None
    side: int = -1  # -1 above (left in TB), +1 below (right in TB)
    u: float = 0.0
    vc: float = 0.0
    t_off: float = TRANSFER_OFF
    label: list[tuple[str, str]] = field(default_factory=list)

    @property
    def slots(self) -> list[int]:
        return sorted({*self.ins.values(), *self.outs.values(), *self.joins.values()})


@dataclass
class _Run:
    """One line between two nodes."""

    dim: str
    src: _Node
    dst: _Node
    kind: str  # ref, branch, join, bundle, transfer, stub, sink
    points: list[Point] = field(default_factory=list)
    dims: list[str] = field(default_factory=list)  # every dimension a bundle stands for
    dslot: int | None = None  # slot at the reader, when it is not the slot of the name
    feed: _Feed | None = None

    @property
    def ink(self) -> bool:
        return self.kind == "bundle"

    @property
    def names(self) -> list[str]:
        return self.dims or [self.dim]


def _free(used: set[int]) -> int:
    k = 0
    while k in used:
        k += 1
    return k


# ------------------------------------------------------------------ routing


def route(
    starts: Sequence[Point],
    ends: Sequence[Point],
    stubs: Sequence[float],
    pitch: float,
    tail: float = 20.0,
    lead: float = 0.0,
) -> list[list[Point]]:
    """Polylines at 0, 45 and 90 degrees from each start to its end.

    Each line leaves horizontally for its stub, bends once toward its row and arrives
    horizontally for ``tail``. Lines that move the same way bend ``pitch * (sqrt 2 - 1)``
    apart, so they stay ``pitch`` apart through the bend. When the room is short the
    bundle turns in a staircase with a vertical run for each line.
    """
    n = len(starts)
    base = max((s[0] + a for s, a in zip(starts, stubs, strict=True)), default=0.0) + lead
    end_u = max((e[0] for e in ends), default=0.0) - tail
    room = max(end_u - base, 0.0)
    stag = pitch * STAGGER
    dys = [e[1] - s[1] for s, e in zip(starts, ends, strict=True)]
    out: list[list[Point]] = [[s, e] for s, e in zip(starts, ends, strict=True)]
    for sign in (1, -1):
        group = [i for i in range(n) if abs(dys[i]) > 1e-9 and (dys[i] > 0) == (sign > 0)]
        group.sort(key=lambda i: starts[i][1], reverse=sign > 0)
        cnt = len(group)
        if not cnt:
            continue
        need = max(abs(dys[i]) for i in group) + (cnt - 1) * stag
        for r, i in enumerate(group):
            s, e = starts[i], ends[i]
            if need <= room + 1e-9:
                d = abs(dys[i])
                ub = end_u - d - (cnt - 1 - r) * stag
                pts = [s, (ub, s[1]), (ub + d, e[1]), e]
            else:
                avail = max(room - (cnt - 1) * pitch, 0.0)
                d = min(abs(dys[i]), avail)
                v = abs(dys[i]) - d
                uv = base + r * pitch
                pts = [s, (uv, s[1]), (uv, s[1] + sign * v), (uv + d, e[1]), e]
            out[i] = _clean(pts)
    return out


def _clean(points: Sequence[Point]) -> list[Point]:
    """Drop repeated points and middle points of straight runs."""
    pts: list[Point] = []
    for p in points:
        if not pts or abs(p[0] - pts[-1][0]) > 1e-9 or abs(p[1] - pts[-1][1]) > 1e-9:
            pts.append(p)
    changed = True
    while changed:
        changed = False
        for i in range(1, len(pts) - 1):
            a, b, c = pts[i - 1], pts[i], pts[i + 1]
            d1 = (b[0] - a[0], b[1] - a[1])
            d2 = (c[0] - b[0], c[1] - b[1])
            if abs(d1[0] * d2[1] - d1[1] * d2[0]) < 1e-6 and d1[0] * d2[0] + d1[1] * d2[1] > 0:
                del pts[i]
                changed = True
                break
    return pts


def _near(p: Point, a: Point, b: Point, gap: float) -> bool:
    """True when ``p`` is within ``gap`` of the segment ``a`` to ``b``."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    n = dx * dx + dy * dy
    t = 0.0 if n == 0 else max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / n))
    return math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy) < gap


def rounded(points: Sequence[Point], radius: float = RADIUS) -> str:
    """SVG path data of a polyline with rounded corners."""
    if len(points) == 1:
        return f"M{points[0][0]:.2f} {points[0][1]:.2f}"
    d = f"M{points[0][0]:.2f} {points[0][1]:.2f}"
    for i in range(1, len(points) - 1):
        a, b, c = points[i - 1], points[i], points[i + 1]
        la, lc = math.dist(a, b), math.dist(b, c)
        cut = min(radius, la / 2, lc / 2)
        p = (b[0] + (a[0] - b[0]) * cut / la, b[1] + (a[1] - b[1]) * cut / la)
        q = (b[0] + (c[0] - b[0]) * cut / lc, b[1] + (c[1] - b[1]) * cut / lc)
        d += f" L{p[0]:.2f} {p[1]:.2f} Q{b[0]:.2f} {b[1]:.2f} {q[0]:.2f} {q[1]:.2f}"
    d += f" L{points[-1][0]:.2f} {points[-1][1]:.2f}"
    return d


def segment_hits(a: Point, b: Point, box: Rect, radius: float = 0.0) -> bool:
    """Whether the segment a-b comes within ``radius`` of the box (Liang-Barsky clip)."""
    x0, y0, x1, y1 = box[0] - radius, box[1] - radius, box[2] + radius, box[3] + radius
    dx, dy = b[0] - a[0], b[1] - a[1]
    t0, t1 = 0.0, 1.0
    for p, q in ((-dx, a[0] - x0), (dx, x1 - a[0]), (-dy, a[1] - y0), (dy, y1 - a[1])):
        if abs(p) < 1e-12:
            if q < 0:
                return False
            continue
        t = q / p
        if p < 0:
            if t > t1:
                return False
            t0 = max(t0, t)
        else:
            if t < t0:
                return False
            t1 = min(t1, t)
    return True


def boxes_overlap(a: Rect, b: Rect, pad: float = 0.0) -> bool:
    """Whether two boxes closer than ``pad`` overlap."""
    return not (
        a[2] + pad <= b[0] or b[2] + pad <= a[0] or a[3] + pad <= b[1] or b[3] + pad <= a[1]
    )


def collinear(a: Point, b: Point, c: Point, d: Point, tol: float = 8.0) -> bool:
    """Whether two segments run parallel within ``tol`` of one line, over some length."""
    ux, uy = b[0] - a[0], b[1] - a[1]
    vx, vy = d[0] - c[0], d[1] - c[1]
    lu, lv = math.hypot(ux, uy), math.hypot(vx, vy)
    if lu < 1e-9 or lv < 1e-9 or abs(ux * vy - uy * vx) > 1e-6 * lu * lv:
        return False
    ex, ey = ux / lu, uy / lu
    if abs((c[0] - a[0]) * ey - (c[1] - a[1]) * ex) >= tol:
        return False
    t0, t1 = sorted(
        ((c[0] - a[0]) * ex + (c[1] - a[1]) * ey, (d[0] - a[0]) * ex + (d[1] - a[1]) * ey)
    )
    return min(lu, t1) - max(0.0, t0) > 1.0


# ------------------------------------------------------------------ the plan


def _fold_plan(plan: PlanDocument, model: SemanticModel) -> tuple[PlanDocument, dict[str, int]]:
    """The plan with each folded group made one step. Returns it and the member counts."""
    folds: dict[str, dict[str, Any]] = {}
    for node in model.nodes:
        meta = node.spec.meta if isinstance(node.spec.meta, dict) else {}
        info = meta.get("folded")
        if isinstance(info, dict):
            folds[node.id] = info
    counts: dict[str, int] = {}
    if not folds:
        return plan, counts
    steps = list(plan.steps)
    for fid, info in folds.items():
        members = {str(m) for m in info.get("members", [])}
        inside = [s for s in steps if s.id in members]
        if not inside:
            continue
        written = {o.name for s in inside for o in s.outputs}
        outside_reads = {n for s in steps if s not in inside for n in s.inputs}
        read_anywhere = {n for s in steps for n in s.inputs}
        inputs: list[str] = []
        for s in inside:
            for n in s.inputs:
                if n not in written and n not in inputs:
                    inputs.append(n)
        outputs = [
            o
            for s in inside
            for o in s.outputs
            if o.name in outside_reads or o.name not in read_anywhere
        ]
        number = str(info.get("group", inside[0].number))
        folded = Step(
            id=fid,
            number=number,
            group=inside[0].group,
            op="fold",
            title=str(info.get("title") or inside[0].group_title or number),
            inputs=inputs,
            outputs=outputs,
        )
        at = steps.index(inside[0])
        steps = [s for s in steps if s not in inside]
        steps.insert(min(at, len(steps)), folded)
        counts[fid] = len(inside)
        spec = dict(plan.spec) if isinstance(plan.spec, dict) else None
        if spec is not None and isinstance(spec.get("main_path"), list):
            path: list[str] = []
            for node_id in spec["main_path"]:
                node_id = fid if node_id in members else node_id
                if node_id not in path:
                    path.append(node_id)
            spec["main_path"] = path
            plan = plan.model_copy(update={"spec": spec})
    return plan.model_copy(update={"steps": steps}), counts


def _title_words(title: str) -> str:
    return title.split(" · ")[0].strip() or title


# ------------------------------------------------------------------ the builder


class _Map:
    """Nodes, lines and slots of one plan. No drawing, no direction."""

    def __init__(self, plan: PlanDocument, pitch: float, counts: dict[str, int]) -> None:
        self.plan = plan
        self.pitch = pitch
        self.counts = counts
        self.place = dimflow.place(plan)
        self.order = {s.id: i for i, s in enumerate(plan.steps)}
        self.made = dimflow.producers(plan)
        self.drawn: dict[str, Step] = {}
        for s in plan.steps:
            alt = self.place.alt_of(s)
            self.drawn[s.id] = alt.drawn if alt else s
        self.res: dict[str, str] = {}  # an array of an undrawn alternative -> the drawn one
        for s in plan.steps:
            drawn = self.drawn[s.id]
            if drawn is s or not drawn.outputs:
                continue
            for k, o in enumerate(s.outputs):
                self.res[o.name] = drawn.outputs[min(k, len(drawn.outputs) - 1)].name
        self.nodes: dict[str, _Node] = {}
        self.runs: list[_Run] = []
        self.extra: list[_Node] = []
        self.feeds: dict[str, list[_Feed]] = {}
        self.named: set[str] = set()
        self.unlisted: list[str] = []

    def inputs_of(self, step: Step) -> list[str]:
        """The arrays a step reads, an undrawn alternative read as its drawn member."""
        return list(dict.fromkeys(self.res.get(n, n) for n in step.inputs))

    def node_of(self, step: Step | None) -> _Node | None:
        if step is None:
            return None
        return self.nodes.get(self.drawn[step.id].id)

    def array(self, name: str) -> Output | None:
        step = self.made.get(name)
        if step is None:
            return None
        return next((o for o in step.outputs if o.name == name), None)

    def reference(self, step: Step) -> str | None:
        known = [n for n in self.inputs_of(step) if self.array(n) is not None]
        if not known:
            return None
        wanted = dimflow.spine_input(self.plan, step, self.place)
        wanted = self.res.get(wanted, wanted) if wanted else wanted
        return wanted if wanted in known else known[0]

    # --------------------------------------------------------------- build

    def build(self) -> None:
        plan, place = self.plan, self.place
        steps = [s for s in plan.steps if self.drawn[s.id] is s]
        steps.sort(key=lambda s: (place.column[s.id], self.order[s.id]))
        for s in steps:
            node = _Node(
                id=s.id,
                kind="load" if s.op == "load" else "station",
                step=s,
                number=s.number,
                title=_title_words(s.title),
                col=float(place.column[s.id]),
                row=place.row[s.id],
                changes=dimflow.changes(s, plan, spine=place),
                wide=s.id in self.counts,
            )
            alt = place.alt_of(s)
            node.alt = alt.text if alt else ""
            node.all_out = list(dimflow.step_dims(s))
            self.nodes[s.id] = node
        self._feeds(steps)
        self._direct(steps)
        self._rows()
        for s in steps:
            if self.nodes[s.id].kind == "station":
                self._slots(self.nodes[s.id])
        self._rest(steps)
        self._sinks()
        self.runs = [
            r
            for r in self.runs
            if r.kind in ("bundle", "stub")
            or (r.dim in r.src.outs and (r.dslot is not None or r.dim in r.dst.ins))
        ]
        listed = {o.name for s in steps for o in s.outputs}
        every = [(o.name, s.number) for s in plan.steps for o in s.outputs]
        shown = (lambda n: array_title(plan, n)) if is_document(plan) else (lambda n: n)
        self.unlisted = sorted({f"{shown(n)} ({num})" for n, num in every if n not in listed})

    def _tag(self, f: _Feed) -> str:
        if f.kind == "external":
            return f"{f.name} · external"
        owner = self.made.get(f.name)
        name = array_title(self.plan, f.name) if is_document(self.plan) else f.name
        return f"{name} · {owner.number}" if owner is not None and owner.number else name

    def _feeds(self, steps: Sequence[Step]) -> None:
        """What each step reads and how it is drawn. The first reader of an array in
        column order takes it as a branch. Later readers get a transfer terminal."""
        readers: dict[str, list[Step]] = {}
        for s in steps:
            for name in self.inputs_of(s):
                readers.setdefault(name, []).append(s)
        first = {name: lst[0].id for name, lst in readers.items()}
        for s in steps:
            node = self.nodes[s.id]
            if node.kind == "load":
                continue
            ref = self.reference(s)
            provided: set[str] = set()
            feeds: list[_Feed] = []
            names = self.inputs_of(s)
            for name in ([ref] if ref else []) + [n for n in names if n != ref]:
                arr = self.array(name)
                prod = self.node_of(self.made.get(name))
                if arr is None or prod is None:
                    feeds.append(_Feed(name, None, None, "external", []))
                    continue
                lacking = [d.name for d in arr.dims if d.name not in provided]
                provided |= {d.name for d in arr.dims}
                direct = first.get(name) == s.id and not self._shadowed(name, s, readers)
                quiet = not lacking and name != ref and (not direct or prod.kind == "station")
                kind = "direct" if direct else "transfer"
                feeds.append(_Feed(name, arr, prod, kind, lacking, name == ref, quiet))
            self.feeds[s.id] = feeds
        self._unquiet(steps, set(first))
        for s in steps:
            node = self.nodes[s.id]
            node.also = [
                self._tag(f) for f in self.feeds.get(s.id, []) if f.quiet or f.kind == "external"
            ]
        for node in self.nodes.values():
            if node.kind == "load":
                node.outs = {d: k for k, d in enumerate(node.all_out)}

    def _shadowed(self, name: str, reader: Step, readers: dict[str, list[Step]]) -> bool:
        """Whether a later output of a station would run on the tracks of an earlier one.

        The lines of a station leave it by dimension. A second output with a dimension of
        a first output that another step reads would share its tracks and run through the
        stations between. It is drawn as a terminal at its reader instead.
        """
        owner = self.made.get(name)
        if owner is None:
            return False
        names = [o.name for o in owner.outputs]
        if name not in names:
            return False
        dims = {d.name for o in owner.outputs if o.name == name for d in o.dims}
        for earlier in owner.outputs[: names.index(name)]:
            used = {d.name for d in earlier.dims} & dims
            others = [r for r in readers.get(earlier.name, []) if r.id != reader.id]
            if used and others:
                return True
        return False

    def _unquiet(self, steps: Sequence[Step], read: set[str]) -> None:
        """A producer's lines must leave it. A quiet read whose dimensions no other
        line or sink of its producer carries is drawn after all."""
        covered: dict[str, set[str]] = {}
        for s in steps:
            node = self.nodes[s.id]
            for o in s.outputs:
                if o.name not in read:
                    covered.setdefault(node.id, set()).update(d.name for d in o.dims)
            for f in self.feeds.get(s.id, []):
                if (
                    f.kind == "direct"
                    and f.prod is not None
                    and f.array is not None
                    and not f.quiet
                ):
                    covered.setdefault(f.prod.id, set()).update(d.name for d in f.array.dims)
        for s in steps:
            for f in self.feeds.get(s.id, []):
                if not f.quiet or f.prod is None or f.array is None or f.kind != "direct":
                    continue
                dims = {d.name for d in f.array.dims}
                have = covered.setdefault(f.prod.id, set())
                if not dims <= have:
                    f.quiet = False
                    have |= dims

    def join_side(self, node: _Node, f: _Feed) -> int:
        """Side a joining array comes from: -1 above the bundle, +1 below."""
        if f.kind == "direct" and f.prod is not None and f.prod.row != node.row:
            return -1 if f.prod.row < node.row else 1
        if f.kind == "transfer":
            above = sum(1 for r in self.runs if r.dst is node and r.src.row < node.row)
            below = sum(1 for r in self.runs if r.dst is node and r.src.row > node.row)
            return -1 if below > above else 1
        return 1

    def _slots(self, node: _Node) -> None:
        s = node.step
        assert s is not None
        ins: dict[str, int] = {}
        feeds = [f for f in self.feeds.get(s.id, []) if f.array is not None and f.prod is not None]
        for k, f in enumerate(feeds):
            assert f.array is not None and f.prod is not None
            dims = [d.name for d in f.array.dims]
            if k == 0:
                carried = any(r.dst is node and r.kind in ("ref", "branch") for r in self.runs)
                if not carried:  # the lines start at a terminal here, so close the holes
                    dims.sort(key=lambda d, p=f.prod: p.outs.get(d, 10**6))  # type: ignore[misc]
                    ins.update({name: i for i, name in enumerate(dims)})
                    continue
                for name in dims:
                    slot = f.prod.outs.get(name)
                    if name not in ins and slot is not None and slot not in ins.values():
                        ins[name] = slot
        for f in feeds:
            assert f.array is not None and f.prod is not None
            dims = [d.name for d in f.array.dims]
            dims.sort(key=lambda d, p=f.prod: p.outs.get(d, 10**6))  # type: ignore[misc]
            new = [d for d in dims if d not in ins]
            joined = {
                r.dim: r for r in self.runs if r.dst is node and r.kind == "join" and r.feed is f
            }
            mine = [d for d in dims if d in new or d in joined]
            if not mine:
                continue
            used = [*ins.values(), *node.joins.values()]
            if self.join_side(node, f) < 0:
                base = min(used, default=0) - len(mine)
            else:
                base = max(used, default=-1) + 1
            for i, d in enumerate(mine):
                if d in joined:
                    joined[d].dslot = base + i
                    node.joins[f"{f.prod.id}:{d}"] = base + i
                else:
                    ins[d] = base + i
        node.ins = ins
        want = dimflow.step_dims(s)
        outs: dict[str, int] = {}
        if not ins:
            outs = {w: k for k, w in enumerate(want)}
        else:
            for tr in s.transform:
                if str(tr.kind) != "contract-into" or not tr.into:
                    continue
                if tr.dim in ins and tr.into in want:
                    outs[tr.into] = ins[tr.dim]
            for w in want:
                if w in ins and w not in outs:
                    outs[w] = ins[w]
            taken = set(outs.values())
            for w in want:
                if w not in outs:
                    outs[w] = _free(taken)
                    taken.add(outs[w])
        node.outs = {w: outs[w] for w in want}

    def _direct(self, steps: Sequence[Step]) -> None:
        for s in steps:
            node = self.nodes[s.id]
            for f in self.feeds.get(s.id, []):
                if f.kind != "direct" or f.prod is None or f.array is None or f.quiet:
                    continue
                dims = [d.name for d in f.array.dims]
                if f.is_ref:
                    for d in f.lacking:
                        self.runs.append(_Run(d, f.prod, node, "ref", feed=f))
                elif len(dims) > MAX_COLOURED:
                    label = f"{len(dims)} lines"
                    self.runs.append(_Run(label, f.prod, node, "bundle", dims=dims, feed=f))
                    if f.prod.kind == "load":
                        f.prod.bundle = True
                else:
                    for d in dims:
                        kind = "branch" if d in f.lacking else "join"
                        self.runs.append(_Run(d, f.prod, node, kind, feed=f))

    def _rest(self, steps: Sequence[Step]) -> None:
        for node in self.nodes.values():
            if (
                node.kind == "load"
                and not node.bundle
                and not any(r.src is node for r in self.runs)
            ):
                for name_ in node.outs:
                    self.runs.append(_Run(name_, node, node, "stub"))
        for s in steps:
            node = self.nodes[s.id]
            if node.kind == "station":
                self._transfers(node)

    def _transfers(self, node: _Node) -> None:
        s = node.step
        assert s is not None
        feeds = self.feeds.get(s.id, [])
        lines = [f for f in feeds if f.kind == "transfer" and f.lacking]
        taken = any(
            r.dst is node and r.kind in ("ref", "branch", "join", "bundle") for r in self.runs
        )

        def make(names: str, kind: str, src: Sequence[_Feed]) -> _Node:
            t = _Node(
                id=f"transfer:{s.id}:{names}",
                kind="transfer",
                tkind=kind,
                anchor=node,
                col=node.col,
                row=node.row,
                title=names,
                sources=[self._tag(f) for f in src],
            )
            self.extra.append(t)
            return t

        def lines_of(t: _Node, dims: list[str]) -> None:
            if len(dims) == 1:
                t.outs[dims[0]] = node.ins[dims[0]] if t.tkind == "inline" else 0
                run = _Run(dims[0], t, node, "transfer")
                self._dock(node, t, run)
                self.runs.append(run)
                return
            t.bundle = True
            t.outs = {d: k for k, d in enumerate(dims)}
            self.runs.append(_Run(f"{len(dims)} lines", t, node, "bundle", dims=list(dims)))

        if lines and not taken:
            t = make("+".join(f.name for f in lines), "inline", lines)
            lines_of(t, [d for f in lines for d in f.lacking])
        else:
            for f in lines:
                t = make(f.name, "lines", [f])
                t.side = self.join_side(node, f)
                lines_of(t, sorted(f.lacking, key=lambda x: node.ins[x]))

    @staticmethod
    def _dock(node: _Node, t: _Node, run: _Run) -> None:
        """A side line that would cross the lines of its reader docks at the end on its side."""
        if t.tkind != "lines" or not node.slots or run.dim not in node.ins:
            return
        slot = node.ins[run.dim]
        if t.side > 0 and slot < max(node.slots):
            run.dslot = max(node.slots) + 1
            for w, out in node.outs.items():  # the result leaves at the end of its own side
                if out == slot:
                    node.outs[w] = max(node.ins.values())
        elif t.side < 0 and slot > min(node.slots):
            run.dslot = min(node.slots) - 1
        else:
            return
        node.joins[f"{t.id}:{run.dim}"] = run.dslot

    # --------------------------------------------------------------- rows

    def _edges(self) -> list[list[Any]]:
        edges: dict[tuple[str, str], list[Any]] = {}
        for r in self.runs:
            if r.kind not in ("ref", "branch", "join", "bundle") or r.src is r.dst:
                continue
            e = edges.setdefault((r.src.id, r.dst.id), [r.src, r.dst, 0, r.kind])
            e[2] += 1
            if r.kind == "ref":
                e[3] = "ref"
        return list(edges.values())

    def _row_cost(self, n: _Node, row: int, edges: list[list[Any]], placed: set[str]) -> float:
        n.row = row
        ok = placed | {n.id}
        live = [e for e in edges if e[0].id in ok and e[1].id in ok]
        mine = [e for e in live if e[0] is n or e[1] is n]
        cost = 0.4 * abs(row)
        if n.id in self.named:
            for o in live:
                spans = min(o[0].row, o[1].row) <= row <= max(o[0].row, o[1].row)
                if o[1].col == n.col and n is not o[0] and n is not o[1] and spans:
                    cost += 6.0 * o[2]
        for e in mine:
            for o in live:
                if o is e or o[0].col != e[0].col or o[1].col != e[1].col:
                    continue
                if o[0] is e[0] or o[1] is e[1]:
                    continue
                if (e[0].row - o[0].row) * (e[1].row - o[1].row) < 0:
                    cost += e[2] * o[2]
        return cost

    def _rows(self) -> None:
        spine_ids = {self.drawn[s.id].id for s in self.place.spine}
        edges = self._edges()
        self.named = {n.id for n in self.nodes.values() if n.kind == "load" and not n.bundle}
        self.named |= {t.anchor.id for t in self.extra if t.tkind == "inline" and t.anchor}
        fixed = [n for n in self.nodes.values() if n.id in spine_ids]
        for n in fixed:
            n.row = 0
        movable = sorted(
            (n for n in self.nodes.values() if n.id not in spine_ids),
            key=lambda n: (n.col, self.order[n.id]),
        )
        placed = {n.id for n in fixed}
        taken = {(n.col, 0) for n in fixed}
        for sweep in range(3):
            for n in movable:
                if sweep > 0:
                    taken.discard((n.col, n.row))
                best: tuple[float, int] | None = None
                for k in range(1, 10**4):
                    for r in (k, -k):
                        if (n.col, r) in taken:
                            continue
                        c = self._row_cost(n, r, edges, placed)
                        if best is None or c < best[0] - 1e-9:
                            best = (c, r)
                    if best is not None and k >= 2:
                        break
                assert best is not None
                n.row = best[1]
                taken.add((n.col, n.row))
                placed.add(n.id)
        for t in self.extra:
            assert t.anchor is not None
            t.row = t.anchor.row

    def _sinks(self) -> None:
        read = {n for s in self.plan.steps if self.drawn[s.id] is s for n in self.inputs_of(s)}
        taken = {(n.col, n.row) for n in self.nodes.values()}
        for node in list(self.nodes.values()):
            s = node.step
            assert s is not None
            if node.kind != "station":
                continue
            for o in s.outputs:
                if o.name in read:
                    continue
                if is_document(self.plan) and not o.file and any(x.file for x in s.outputs):
                    continue  # the array a step writes and its file are one sink: the file
                col = node.col + 1
                busy = any(r.src is node and r.kind != "sink" for r in self.runs)
                cand = [] if busy else [node.row]
                for j in range(1, 8):
                    cand += [node.row + j, node.row - j]
                row = next(r for r in cand if (col, r) not in taken)
                taken.add((col, row))
                sink = _Node(
                    id=f"sink:{o.name}",
                    kind="sink",
                    step=s,
                    array=o,
                    number=s.number,
                    title=file_words(self.plan, o.name) if is_document(self.plan) else o.name,
                    col=col,
                    row=row,
                )
                sink.ins = {d.name: node.outs[d.name] for d in o.dims if d.name in node.outs}
                self.nodes[sink.id] = sink
                for d in sink.ins:
                    self.runs.append(_Run(d, node, sink, "sink"))


# ------------------------------------------------------------------ the drawing


class _Draw:
    """Draws a map. Geometry is (u, v): u along the flow, v across. ``tb`` swaps them."""

    def __init__(
        self,
        layout: Metro,
        model: SemanticModel,
        detail: str,
        theme: Theme,
        tb: bool,
        plan: PlanDocument,
        counts: dict[str, int],
        *,
        pitch: float | None = None,
        label_w: float = LABEL_W,
        cut: bool = False,
        grow: float = 1.0,
    ) -> None:
        self.model, self.detail, self.theme, self.tb = model, detail, theme, tb
        self.full = detail == "full"
        self.plan = plan
        self.pitch = float(pitch if pitch is not None else layout.opt["pitch"])
        self.gap = float(layout.opt["gap"]) * grow
        self.grow = grow
        self.label_w = label_w
        self.word_max = 96.0 if cut else MAX_WORD  # cut a token only to fit a width
        self.map = _Map(plan, self.pitch, counts)
        self.map.build()
        self.counts = counts
        self.scene = Scene(theme=theme, title=model.title)
        self.colors = self._colors()
        self.vrow: dict[int, float] = {}
        self.ou = self.ov = 0.0
        self.stubs: list[list[Point]] = []
        self.caps: dict[str, Rect] = {}
        self.name_boxes: list[Rect] = []
        self.label_box: dict[str, Rect] = {}
        self.label_at: dict[str, tuple[float, float, str]] = {}
        self.crowded: list[str] = []
        self.args: tuple[bool, float | None, float, bool] = (tb, pitch, label_w, cut)
        self.width = 0.0
        self._measure()

    # ------------------------------------------------------------ helpers

    def xy(self, u: float, v: float) -> Point:
        return (v + self.ov, u + self.ou) if self.tb else (u + self.ou, v + self.ov)

    def _roles(self) -> dict[str, str]:
        """Role of each dimension: the spec's, else the one inferred from its name, as in every
        other figure. The plan's role is the last resort."""
        roles = {d.name: d.role for d in self.plan.dims}
        roles.update({d.name: d.role for d in self.model.dims if d.role != "other"})
        return roles

    def _role_words(self, name: str, roles: dict[str, str]) -> str:
        """The role in the key: ``spatial, inferred`` when the spec does not state it."""
        role = roles.get(name, "other")
        stated = STATED_ROLES.get()
        if role != "other" and stated is not None and name not in stated:
            return f"{role}, inferred"
        return role

    def _colors(self) -> dict[str, str]:
        seen: dict[str, int] = {}
        out: dict[str, str] = {}
        roles = self._roles()
        names = list(roles)
        for s in self.plan.steps:
            for o in s.outputs:
                names.extend(d.name for d in o.dims)
        for name in names:
            if name in out:
                continue
            role = roles.get(name, "other")
            k = seen.get(role, 0)
            seen[role] = k + 1
            out[name] = self.theme.role(role).shade(k % 2)
        return out

    def _label_lines(self, node: _Node) -> list[tuple[str, str]]:
        lines: list[tuple[str, str]] = []
        if node.kind == "sink":
            assert node.array is not None
            text, _ = dimflow.array_label(node.array)
            if is_document(self.plan):  # the title of the output and its file, never its id
                text = node.title
            lines.append(("name", text))
            if self.full:
                lines.append(("cap", dimflow.bytes_text(node.array.bytes)))
            return lines
        if node.kind == "transfer":
            return [("cap", t) for t in node.sources]
        s = node.step
        assert s is not None
        cap_w = self.label_w + (0 if self.tb else 24)
        for part in self._wrap(
            node.title, self.label_w, SIZE["heading"], "sans", 600, self.word_max
        ):
            lines.append(("head", part))
        if node.id in self.counts:
            sub = f"{node.number} · {self.counts[node.id]} steps"
        else:
            words = [self._words(node, c) for c in node.changes if c.words]
            sub = f"{node.number} · {', '.join(words)}" if words else node.number
        extra = [sub, node.alt, f"also reads {', '.join(node.also)}" if node.also else ""]
        for text in extra:
            for part in self._parts(text, cap_w, self.word_max):
                lines.append(("cap", part))
        if self.full and s.outputs:
            lines.append(("cap", dimflow.bytes_text(s.outputs[0].bytes)))
        return lines

    def _words(self, node: _Node, c: dimflow.Change) -> str:
        """The words of a change. A drop is ``−``. A new size the plan gives is printed.

        ``?`` stays for a size the config does not fix.
        """
        gone = c.dim not in dimflow.step_dims(node.step) if node.step and c.dim else False
        if c.kind == "unstated" and gone:
            return f"− {c.dim}"  # the dimension is gone, in both modes
        if c.kind == "resized" and c.size is not None and c.dim:
            before = c.before
            if self.full and before is not None and c.size < before:
                return f"⊂ {c.dim} {c.size}"
            return f"{c.dim} → {c.size}" if self.full else f"? {c.dim}"
        if self.full and c.words.startswith("⊂") and c.size is not None:
            return f"{c.words} {c.size}"
        return c.words

    @staticmethod
    def _wrap(
        text: str,
        width: float,
        size: float,
        family: str,
        weight: int = 400,
        limit: float = MAX_WORD,
    ) -> list[str]:
        """Wrap at spaces only. A word is never cut, so a long one sets the width."""
        lines: list[str] = []
        cur = ""
        for word in text.split():
            if text_width(word, size, family, weight) > limit:
                if cur:
                    lines.append(cur)
                    cur = ""
                lines.extend(wrap(word, limit, size, family, weight))
                continue
            cand = f"{cur} {word}" if cur else word
            if not cur or text_width(cand, size, family, weight) <= width:
                cur = cand
            else:
                lines.append(cur)
                cur = word
        if cur:
            lines.append(cur)
        return lines

    @staticmethod
    def _parts(text: str, width: float, limit: float = MAX_WORD) -> list[str]:
        """Wrap a caption after ``, `` only, so a mark stays with its name."""
        if not text:
            return []
        pieces = text.split(", ")
        pieces = [p + "," for p in pieces[:-1]] + [pieces[-1]]
        lines: list[str] = []
        cur = ""
        for piece in pieces:
            if text_width(piece, SIZE["small"], "mono") > limit:
                if cur:
                    lines.append(cur)
                    cur = ""
                lines.extend(wrap(piece, limit, SIZE["small"], "mono"))
                continue
            cand = f"{cur} {piece}" if cur else piece
            if not cur or text_width(cand, SIZE["small"], "mono") <= width:
                cur = cand
            else:
                lines.append(cur)
                cur = piece
        lines.append(cur)
        return lines

    @staticmethod
    def _h(lines: Sequence[tuple[str, str]]) -> float:
        return sum(HEAD if k in ("head", "name") else CAPTION for k, _ in lines)

    @staticmethod
    def _w(lines: Sequence[tuple[str, str]]) -> float:
        w = 0.0
        for k, t in lines:
            if k in ("head", "name"):
                w = max(w, text_width(t, SIZE["heading"], "sans", 600))
            else:
                w = max(w, text_width(t, SIZE["small"], "mono"))
        return w

    @staticmethod
    def _tw(text: str) -> float:
        return text_width(text, SIZE["small"], "mono")

    def ext(self, n: _Node) -> tuple[float, float]:
        """Label extent along u and along v."""
        w, h = self._w(n.label), self._h(n.label)
        return (h, w) if self.tb else (w, h)

    @property
    def gl(self) -> float:
        """Distance between a capsule and its label."""
        return 10.0 if self.tb else 8.0

    def all_nodes(self) -> list[_Node]:
        return [*self.map.nodes.values(), *self.map.extra]

    # ------------------------------------------------------------ frames

    def frame_h(self, r: int) -> float:
        return (self.frame_n[r] - 1) * self.pitch + LINE_W

    def v_of(self, n: _Node, slot: int) -> float:
        if n.kind == "transfer":
            if n.tkind == "inline" and not n.bundle:
                assert n.anchor is not None
                return self.v_of(n.anchor, slot)
            return n.vc
        if n.bundle:
            return self.vrow[n.row]
        if n.kind == "load":
            return self.vrow[n.row] + (slot - (len(n.outs) - 1) / 2) * self.pitch
        top = self.vrow[n.row] - self.frame_h(n.row) / 2 + LINE_W / 2
        return top + (slot - self.slot_lo[n.row]) * self.pitch

    def cap_range(self, n: _Node) -> tuple[float, float]:
        if n.kind == "transfer" and n.tkind == "inline" and not n.bundle:
            slots = n.slots or [0]
        elif n.kind == "transfer" or n.bundle:
            slots = [0]
        else:
            slots = n.slots or [0]
        if n.bundle or n.kind == "transfer":
            v = self.v_of(n, 0)
            return v - CAP_W / 2 - 2, v + CAP_W / 2 + 2
        lo = self.v_of(n, min(slots)) - LINE_W / 2 - PAD
        hi = self.v_of(n, max(slots)) + LINE_W / 2 + PAD
        if lo > hi - CAP_W:
            mid = (lo + hi) / 2
            return mid - CAP_W / 2 - 2, mid + CAP_W / 2 + 2
        return lo, hi

    def cap_w(self, n: _Node) -> float:
        return FOLD_W if n.wide else CAP_W

    def cap_rect(self, n: _Node) -> Rect:
        lo, hi = self.cap_range(n)
        w = self.cap_w(n)
        return (n.u - w / 2 - 1.5, lo - 1.5, n.u + w / 2 + 1.5, hi + 1.5)

    # ------------------------------------------------------------ measure

    def _measure(self) -> None:
        m = self.map
        nodes = self.all_nodes()
        for n in nodes:
            n.label = self._label_lines(n)
        self.rows = sorted({n.row for n in m.nodes.values()}) or [0]
        self.slot_lo: dict[int, int] = {}
        self.frame_n: dict[int, int] = {}
        for r in self.rows:
            slots = [
                x
                for n in m.nodes.values()
                if n.row == r and not n.bundle and n.kind != "load"
                for x in n.slots
            ]
            lo = min([0, *slots])
            hi = max(
                [
                    0,
                    *slots,
                    *[len(n.outs) - 1 for n in m.nodes.values() if n.row == r and not n.bundle],
                ]
            )
            self.slot_lo[r] = lo
            self.frame_n[r] = hi - lo + 1
        self._sides()
        self._rows_v()
        if self.tb:
            self._tune_sides()
        self._place_transfers()
        self._columns()
        self._geometry()
        self._names()
        self._place_labels()
        self._extents()

    def _sides(self) -> None:
        """Label side of each node, and the side of each side terminal."""
        m = self.map
        around: dict[str, dict[int, int]] = {n.id: {-1: 0, 1: 0} for n in m.nodes.values()}
        into: dict[str, dict[int, int]] = {n.id: {-1: 0, 1: 0} for n in m.nodes.values()}
        for r in m.runs:
            if r.kind in ("transfer", "stub") or r.src is r.dst or r.src.kind == "transfer":
                continue
            for a, b in ((r.src, r.dst), (r.dst, r.src)):
                s = (b.row > a.row) - (b.row < a.row)
                if s:
                    around[a.id][s] += 1
                    if a is r.dst:
                        into[a.id][s] += 1
        self.thick: dict[str, float] = {}
        by_anchor: dict[str, list[_Node]] = {}
        for t in m.extra:
            assert t.anchor is not None
            by_anchor.setdefault(t.anchor.id, []).append(t)
        for aid, ts in by_anchor.items():
            a = m.nodes[aid]
            count = {-1: 0, 1: 0}
            for t in sorted(ts, key=lambda t: {"lines": 0, "inline": 1}[t.tkind]):
                if t.tkind == "inline":
                    t.side = 0
                    continue
                count[t.side] += 1
        for rw in self.rows:
            end = {-1: -1e9, 1: -1e9}
            for n in sorted((x for x in m.nodes.values() if x.row == rw), key=lambda x: x.col):
                lu, _ = self.ext(n)
                lo = n.col * self.gap - lu / 2
                best = (1e9, -1)
                for d in (-1, 1):
                    score = 100 * around[n.id][d] + (1 if d > 0 else 0)
                    if lo - end[d] < 8:
                        score += 50
                    if score < best[0]:
                        best = (score, d)
                n.side = best[1]
                end[n.side] = n.col * self.gap + lu / 2

    def _t_half(self, t: _Node) -> float:
        return 10.0

    def _t_thick(self, t: _Node) -> float:
        _, lv = self.ext(t)
        if self.tb:
            return 2 * self._t_half(t) + 6.0
        return 2 * self._t_half(t) + 6.0 + lv + 6.0

    def _items(self, r: int, side: int) -> list[tuple[float, float, float]]:
        """Space a row needs on one side: (u from, u to, height) of labels and terminals."""
        items: list[tuple[float, float, float]] = []
        for n in self.map.nodes.values():
            if n.row == r and n.side == side:
                lu, lv = self.ext(n)
                c = n.col * self.gap
                items.append((c - lu / 2, c + lu / 2, lv + self.gl))
        stacks: dict[str, float] = {}
        for t in self.map.extra:
            if t.row == r and t.side == side and t.anchor is not None:
                stacks[t.anchor.id] = stacks.get(t.anchor.id, 0.0) + self._t_thick(t) + 6.0
        for aid, stack in stacks.items():
            c = self.map.nodes[aid].col * self.gap
            items.append((c - 110.0, c + CAP_W, 20.0 + stack))
        return items

    def _room(self, r: int, side: int) -> float:
        return max((h for *_, h in self._items(r, side)), default=0.0)

    def _cover(self, r: int) -> list[tuple[float, float]]:
        """Where on the flow axis a row has a capsule, a terminal or a line of its own."""
        out = [
            (n.col * self.gap - 40.0, n.col * self.gap + 40.0)
            for n in self.all_nodes()
            if n.row == r
        ]
        for run in self.map.runs:
            if run.src.row == r and run.dst.row == r and run.src is not run.dst:
                out.append((run.src.col * self.gap, run.dst.col * self.gap))
        return out

    @staticmethod
    def _hit(spans: list[tuple[float, float]], a0: float, a1: float) -> bool:
        return any(a0 < hi and lo < a1 for lo, hi in spans)

    def _between(self, prev: int, r: int) -> float:
        """Distance between the capsules of two rows for the labels that sit between.
        A label only counts against a row that has something where the label is."""
        lower, upper = self._items(prev, 1), self._items(r, -1)
        c_prev, c_next = self._cover(prev), self._cover(r)
        need = 0.0
        for a0, a1, ha in lower:
            if self._hit(c_next, a0, a1):
                need = max(need, ha)
        for b0, b1, hb in upper:
            if self._hit(c_prev, b0, b1):
                need = max(need, hb)
        for a0, a1, ha in lower:
            for b0, b1, hb in upper:
                if a0 < b1 and b0 < a1:
                    need = max(need, ha + hb)
        return max(need + (6.0 if self.tb else 12.0), self.pitch + 8.0 + 14.0)

    def _reach(self) -> float:
        """How far across the map the rows and their labels reach."""
        last = self.rows[-1]
        return self.vrow[last] + self.frame_h(last) / 2 + PAD + RING + self._room(last, 1)

    def _tune_sides(self) -> None:
        """Top to bottom, a label that sits between two rows costs width. Flip a label to its
        other side when that narrows the map."""
        best = self._reach()
        for _ in range(2):
            moved = False
            for n in sorted(self.map.nodes.values(), key=lambda n: (n.row, n.col)):
                n.side = -n.side
                self._rows_v()
                got = self._reach()
                if got < best - 1e-6:
                    best, moved = got, True
                else:
                    n.side = -n.side
            self._rows_v()
            if not moved:
                break

    def _rows_v(self) -> None:
        def half(r: int) -> float:
            return self.frame_h(r) / 2 + PAD + RING

        v = 0.0
        prev = self.rows[0]
        for k, r in enumerate(self.rows):
            if k == 0:
                v = self._room(r, -1) + half(r)
            else:
                between = self._between(prev, r) * self.grow
                v += half(prev) + between + half(r)
            self.vrow[r] = v
            prev = r

    def _place_transfers(self) -> None:
        by_anchor: dict[str, list[_Node]] = {}
        for t in self.map.extra:
            assert t.anchor is not None
            by_anchor.setdefault(t.anchor.id, []).append(t)
        for aid, ts in by_anchor.items():
            a = self.map.nodes[aid]
            lo, hi = self.cap_range(a)
            stack = {-1: 0.0, 1: 0.0}
            for t in sorted(ts, key=lambda t: {"lines": 0, "inline": 1}[t.tkind]):
                if t.tkind == "inline":
                    t.t_off = CAP_W + TRANSFER_OFF
                    if t.bundle:
                        t.t_off = max(t.t_off, self._tw(f"{len(t.outs)} lines") + 34.0)
                    t.vc = (lo + hi) / 2
                    continue
                half = self._t_half(t)
                near = 20.0 + stack[t.side]
                t.vc = lo - near - half if t.side < 0 else hi + near + half
                stack[t.side] += self._t_thick(t) + 6.0
                t.t_off = CAP_W + TRANSFER_OFF
                if not t.bundle:
                    (d,) = t.outs
                    need = 20.0 + abs(self.v_of(a, a.ins[d]) - t.vc) + 4.0
                    t.t_off = max(t.t_off, need)
                else:
                    edge = lo if t.side < 0 else hi
                    t.t_off = max(t.t_off, 24.0 + abs(edge - t.vc) + 30.0)

    @staticmethod
    def dslot(r: _Run) -> int:
        slot = r.dslot if r.dslot is not None else r.dst.ins[r.dim]
        return slot

    def _stub_of(self, r: _Run) -> float:
        return 12.0 if r.src.kind == "transfer" else 24.0

    def _groups(self) -> list[list[_Run]]:
        groups: dict[tuple[str, str, str], list[_Run]] = {}
        for r in self.map.runs:
            key = (r.src.id, r.dst.id, "x" if r.kind in ("bundle", "stub") else "b")
            if key[2] == "x":
                key = (*key[:2], f"{r.kind}:{r.dim}")
            groups.setdefault(key, []).append(r)
        return list(groups.values())

    def _columns(self) -> None:
        m = self.map
        cols = sorted({n.col for n in m.nodes.values()})
        idx = {c: i for i, c in enumerate(cols)}
        gaps = [self.gap] * max(len(cols) - 1, 0)
        pad = 16.0
        for g in self._groups():
            src, dst = g[0].src, g[0].dst
            if g[0].kind in ("stub",) or src is dst:
                continue
            if g[0].kind == "transfer":
                continue
            if idx[src.col] + 1 != idx[dst.col] or src.col == dst.col:
                continue
            if g[0].kind == "bundle":
                lo, hi = self.cap_range(src)
                dlo, dhi = self.cap_range(dst)
                run = abs((lo + hi) / 2 - (dlo + dhi) / 2)
                need = 24.0 + min(run, 48.0) + 22.0
                gaps[idx[src.col]] = max(gaps[idx[src.col]], min(need, GAP_CAP * self.gap))
                continue
            dys = [self.v_of(dst, self.dslot(r)) - self.v_of(src, src.outs[r.dim]) for r in g]
            up = [abs(d) for d in dys if d < -1e-9]
            down = [abs(d) for d in dys if d > 1e-9]
            need = 0.0
            for grp in (up, down):
                if grp:
                    need = max(need, max(grp) + (len(grp) - 1) * self.pitch * STAGGER)
            need += 24.0 + 20.0
            i = idx[src.col]
            gaps[i] = max(gaps[i], min(need, GAP_CAP * self.gap))
        for n in self.all_nodes():
            j = idx[n.col]
            if j == 0:
                continue
            names = self._name_list(n)
            if not names:
                continue
            w = max(self._tw(t) for t, _ in names)
            lead = n.t_off if n.kind == "transfer" else 0.0
            if self.tb:
                lead = lead if n.kind == "transfer" else 0.0
            gaps[j - 1] = max(gaps[j - 1], lead + pad + w + 14.0 + 44.0)
        for n in m.nodes.values():  # a name on a line that starts here needs a run to sit on
            if n.kind != "station" or idx[n.col] >= len(gaps):
                continue
            for d in self._starting(n):
                need = self._tw(d) + 8.0 + 14.0 + 10.0
                gaps[idx[n.col]] = max(gaps[idx[n.col]], min(need, 1.6 * self.gap))
        u = 0.0
        self.col_u: dict[float, float] = {}
        for i, c in enumerate(cols):
            self.col_u[c] = u
            if i < len(gaps):
                u += gaps[i]
        for n in m.nodes.values():
            n.u = self.col_u[n.col]
        for t in m.extra:
            assert t.anchor is not None
            t.u = t.anchor.u - t.t_off

    def _name_list(self, n: _Node) -> list[tuple[str, int]]:
        """Names set before a terminal, one on each line it sends."""
        if n.kind == "load" and not n.bundle:
            return list(n.outs.items())
        if n.kind == "transfer" and not n.bundle:
            return list(n.outs.items())
        return []

    def _after_list(self, n: _Node) -> list[tuple[str, int]]:
        """Names set after a sink, one on each line it takes."""
        return list(n.ins.items()) if n.kind == "sink" else []

    # ------------------------------------------------------------ geometry

    def _geometry(self) -> None:
        self.stubs = []
        placed: list[tuple[Point, Point, _Run]] = []

        def clash(pts: list[Point], r: _Run) -> bool:
            for a, b in itertools.pairwise(pts):
                for c, d, o in placed:
                    if o.dim == r.dim and (o.dst is r.dst or o.src is r.src):
                        continue
                    if collinear(a, b, c, d):
                        return True
                    apart = o.src is not r.src and o.dst is not r.dst
                    if (r.ink or o.ink) and apart and bends_near(pts, c, d, r, o):
                        return True
            return False

        def bends_near(pts: list[Point], c: Point, d: Point, r: _Run, o: _Run) -> bool:
            """A bend of ``r`` within ``BEND_CLEAR`` of the edge of another line."""
            gap = BEND_CLEAR + ((INK_W if r.ink else LINE_W) + (INK_W if o.ink else LINE_W)) / 2
            return any(_near(p, c, d, gap) for p in pts[1:-1])

        def keep(pts: list[Point], r: _Run) -> None:
            for a, b in itertools.pairwise(pts):
                placed.append((a, b, r))

        for g in self._groups():
            kind = g[0].kind
            src, dst = g[0].src, g[0].dst
            if kind == "stub":
                for r in g:
                    v = self.v_of(src, src.outs[r.dim])
                    r.points = [(src.u, v), (src.u + 32.0 + CAP_W / 2, v)]
                    keep(r.points, r)
                continue
            if kind == "bundle":
                for off in (14.0, 28.0, 42.0, 56.0, 70.0, 84.0):
                    g[0].points = self._ink(g[0], off)
                    if not clash(g[0].points, g[0]):
                        break
                keep(g[0].points, g[0])
                continue
            starts = [(src.u, self.v_of(src, src.outs[r.dim])) for r in g]
            ends = [(dst.u, self.v_of(dst, self.dslot(r))) for r in g]
            stubs = [self._stub_of(r) for r in g]
            tail0 = 8.0 if src.kind == "transfer" else 20.0
            best: list[list[Point]] | None = None
            for lead, extra in itertools.product(range(0, 9), (0.0, 14.0, 28.0, 42.0)):
                got = route(starts, ends, stubs, self.pitch, tail0 + extra, lead * 14.0)
                if best is None:
                    best = got
                if not any(clash(p, r) for r, p in zip(g, got, strict=True)):
                    best = got
                    break
            assert best is not None
            for r, pts in zip(g, best, strict=True):
                r.points = pts
                keep(pts, r)

    def _ink(self, r: _Run, off: float = 14.0) -> list[Point]:
        """The one ink line of a bundle: from its source to the edge of its reader."""
        src, dst = r.src, r.dst
        dlo, dhi = self.cap_range(dst)
        if src.kind == "transfer" and src.tkind == "inline":
            return [(src.u, src.vc), (dst.u, src.vc)]
        slo, shi = self.cap_range(src)
        dc = (dlo + dhi) / 2
        sv = (slo + shi) / 2
        if src.kind == "station":
            sv = slo if dc < sv else shi
        ev = dlo if sv < dc else dhi
        sign = 1 if ev > sv else -1
        lvl = ev - sign * off
        run = abs(lvl - sv)
        if (lvl - sv) * sign > 0 and src.u + 24.0 + run + 8.0 <= dst.u:
            pts = [
                (src.u, sv),
                (src.u + 24.0, sv),
                (src.u + 24.0 + run, lvl),
                (dst.u, lvl),
                (dst.u, ev),
            ]
        elif (lvl - sv) * sign > 0:
            d1 = min(run, 14.0)
            x1 = src.u + 24.0
            pts = [
                (src.u, sv),
                (x1, sv),
                (x1 + d1, sv + sign * d1),
                (x1 + d1, lvl),
                (dst.u, lvl),
                (dst.u, ev),
            ]
        else:
            room = dst.u - (src.u + 24.0) - 12.0
            dd = max(min(abs(ev - sv), room), 0.0)
            pts = [(src.u, sv), (dst.u - dd, sv), (dst.u, sv + sign * dd), (dst.u, ev)]
        return _clean(pts)

    # ------------------------------------------------------------ names and labels

    def _names(self) -> None:
        """Names on the lines: before a terminal, after a sink, on a line at its start, and
        the count on a bundle. Each is a box in (u, v) that labels keep clear of."""
        self.names: list[tuple[str, float, float, Rect, str]] = []
        h = 6.4 if self.tb else 6.0
        for n in self.all_nodes():
            for d, slot in self._name_list(n):
                w = self._tw(d)
                v = self.v_of(n, slot)
                u_end = n.u - CAP_W / 2 - 8.0
                self.names.append((d, u_end, v, (u_end - w, v - h, u_end, v + 12.2 - h), "end"))
            for d, slot in self._after_list(n):
                w = self._tw(d)
                v = self.v_of(n, slot)
                u0 = n.u + CAP_W / 2 + 8.0
                self.names.append((d, u0, v, (u0, v - h, u0 + w, v + 12.2 - h), "start"))
        self._tags()

    def _free(self, box: Rect, skip: _Run | None, blocks: list[Rect], pad: float = 2.0) -> bool:
        for r in self.map.runs:
            if r is skip or (skip is not None and r.src is skip.src and r.dim == skip.dim):
                continue  # the line itself, and its other branch from the same station
            w = (INK_W if r.ink else LINE_W) / 2
            for a, b in itertools.pairwise(r.points):
                if segment_hits(a, b, box, w + pad):
                    return False
        return not any(boxes_overlap(box, o, pad) for o in blocks)

    def _slide(self, r: _Run, width: float, height: float, dv: float) -> list[Rect]:
        """Boxes ``width`` long on the flow axis along a run, ``dv`` off its line."""
        out: list[Rect] = []
        pts = r.points
        for i, (a, b) in enumerate(itertools.pairwise(pts)):
            if abs(a[1] - b[1]) > 1e-6 or b[0] <= a[0]:
                continue
            lo = a[0] + (14.0 if i == 0 else 10.0)
            hi = b[0] - (10.0 if i < len(pts) - 2 else 6.0)
            u0 = lo
            while u0 + width <= hi + 1e-9:
                out.append((u0, a[1] + dv, u0 + width, a[1] + dv + height))
                u0 += 8.0
        return out

    @staticmethod
    def _beside(r: _Run, width: float, height: float, gap: float = 5.0) -> list[Rect]:
        """Boxes right and left of the across-the-flow runs of a line, along the run."""
        out: list[Rect] = []
        for a, b in itertools.pairwise(r.points):
            if abs(a[0] - b[0]) > 1e-6 or abs(a[1] - b[1]) < height + 12.0:
                continue
            lo, hi = sorted((a[1], b[1]))
            v = lo + 8.0
            while v + height <= hi - 8.0 + 1e-9:
                out.append((a[0] + gap, v, a[0] + gap + width, v + height))
                out.append((a[0] - gap - width, v, a[0] - gap, v + height))
                v += 6.0
        return out

    @staticmethod
    def _aside(r: _Run, width: float, height: float) -> list[Rect]:
        """Boxes on either side of the 45 degree parts of a line."""
        out: list[Rect] = []
        for a, b in itertools.pairwise(r.points):
            du, dv = b[0] - a[0], b[1] - a[1]
            if abs(du) < 20.0 or abs(abs(du) - abs(dv)) > 1e-3:
                continue
            for k in range(1, int(abs(du) // 8)):
                t = k * 8.0 / abs(du)
                x, y = a[0] + du * t, a[1] + dv * t
                if du * dv < 0:
                    out.append((x + 6.0, y, x + 6.0 + width, y + height))
                    out.append((x - 6.0 - width, y - height, x - 6.0, y))
                else:
                    out.append((x + 6.0, y - height, x + 6.0 + width, y))
                    out.append((x - 6.0 - width, y, x - 6.0, y + height))
        return out

    def _starting(self, n: _Node) -> list[str]:
        """Lines whose first segment on the trunk starts at this station: new dimensions
        and lines that join from a branch or leave a bundle. A station that takes a bundle
        of more than ``MAX_TABS`` such lines leaves them to the names at the sinks."""
        carried = {r.dim for r in self.map.runs if r.dst is n and r.kind == "ref"}
        drawn = {
            r.dim
            for r in self.map.runs
            if r.src is n and r.kind in ("ref", "branch", "join", "sink")
        }
        new = [d for d in n.outs if d not in n.ins and d in drawn]
        joined = [d for d in n.outs if d in n.ins and d not in carried and d in drawn]
        return new + joined if len(new) + len(joined) <= MAX_TABS else new

    def _tags(self) -> None:
        """A name on each line that starts at a station, and a count on each bundle."""
        blocks: list[Rect] = [self.cap_rect(n) for n in self.all_nodes()]
        blocks.extend(x[3] for x in self.names)
        self.tags: list[tuple[str, Rect, str, str]] = []
        self.untagged: list[str] = []
        for n in self.map.nodes.values():
            if n.kind != "station":
                continue
            for d in self._starting(n):
                runs = [
                    r
                    for r in self.map.runs
                    if r.src is n and r.dim == d and r.kind in ("ref", "branch", "join", "sink")
                ]
                if not runs:
                    continue
                runs.sort(key=lambda r: r.kind != "ref")  # the trunk line first
                w = self._tw(d) + 8.0
                off = LINE_W / 2 + 6.0  # the name sits 6 px beside the line, never on it
                aside = [
                    box
                    for dv in (-off - 12.0, off)
                    for box in self._slide(runs[0], w - 2.0, 12.0, dv)
                    + self._beside(runs[0], w - 2.0, 12.0, off)
                ] + self._aside(runs[0], w - 2.0, 12.0)
                got = next((b for b in aside if self._free(b, runs[0], blocks)), None)
                kind = "side"
                if got is None:  # no room beside it: the name sits on the line, on a backing
                    cand = self._slide(runs[0], w, TAG_H, -TAG_H / 2)
                    got = next((b for b in cand if self._free(b, runs[0], blocks)), None)
                    kind = "tag"
                if got is None:
                    self.untagged.append(d)
                    continue
                self.tags.append((d, got, kind, f"{runs[0].src.id}>{runs[0].dst.id}:{d}"))
                blocks.append(got)
        for r in self.map.runs:
            if not r.ink:
                continue
            w = self._tw(r.dim) + 6.0
            cand = [box for dv in (-15.0, 3.0) for box in self._slide(r, w, 12.0, dv)]
            cand += self._beside(r, w, 12.0) + self._aside(r, w, 12.0)
            boxes = [box for box in cand if self._free(box, r, blocks)]
            if boxes:
                self.tags.append((r.dim, boxes[0], "note", f"{r.src.id}>{r.dst.id}:{r.dim}"))
                blocks.append(boxes[0])
            else:
                self.untagged.append(r.dim)
        for text, box, kind, _ in self.tags:
            self.names.append((text, (box[0] + box[2]) / 2, (box[1] + box[3]) / 2, box, kind))

    def _segments(self) -> list[tuple[Point, Point, float]]:
        segs: list[tuple[Point, Point, float]] = []
        for r in self.map.runs:
            for a, b in itertools.pairwise(r.points):
                segs.append((a, b, (INK_W if r.ink else LINE_W) / 2 + CLEAR))
        return segs

    def _options(self, n: _Node, side: int) -> list[tuple[str, float, float]]:
        """Candidate boxes of a label: anchor, u0 and v0."""
        lo, hi = self.cap_range(n)
        lu, lv = self.ext(n)
        out: list[tuple[str, float, float]] = []
        u = n.u
        if n.kind == "transfer" and not self.tb:
            mid = (lo + hi) / 2 - lv / 2
            out.append(("end", u - CAP_W / 2 - 8 - lu, mid))
            out.append(("start", u + CAP_W / 2 + 8, mid))
            out.append(("middle", u - lu / 2, lo - 6 - lv))
            out.append(("middle", u - lu / 2, hi + 6))
        if self.tb and n.kind == "transfer":
            for outward in (0.0, 14.0, 28.0, 48.0, 72.0):
                for dv in (0.0, -40.0, 40.0, -80.0, 80.0, -120.0, 120.0):
                    out.append(
                        ("middle", u - CAP_W / 2 - 6 - lu - outward, (lo + hi) / 2 - lv / 2 + dv)
                    )
                    if abs(dv) >= 40.0:
                        out.append(
                            ("middle", u + CAP_W / 2 + 6 + outward, (lo + hi) / 2 - lv / 2 + dv)
                        )
            for du in (0.0, -lu / 2, lu / 2):  # beside the circle
                out.append(("end", u - lu / 2 + du, lo - 6 - lv))
                out.append(("start", u - lu / 2 + du, hi + 6))
            return out
        if self.tb:
            shifts = [0, -24, 24, -48, 48, -72, 72, -96, 96, -144, 144, -200, 200]
            for outward in (0.0, 12.0, 28.0, 48.0, 72.0):
                v0 = lo - self.gl - lv - outward if side < 0 else hi + self.gl + outward
                for s in shifts:
                    out.append(("end" if side < 0 else "start", u - lu / 2 + s, v0))
            mid = (lo + hi) / 2 - lv / 2
            out.append(("middle", u + CAP_W / 2 + 4, mid))
            out.append(("middle", u - CAP_W / 2 - 4 - lu, mid))
            return out
        for outward in (0.0, 12.0, 26.0, 44.0):
            v0 = lo - self.gl - lv - outward if side < 0 else hi + self.gl + outward
            opts = [
                ("middle", u - lu / 2),
                ("start", u - 8),
                ("end", u + 8 - lu),
                ("middle", u - lu / 2 + 28),
                ("middle", u - lu / 2 - 28),
                ("start", u + 20),
                ("end", u - 20),
                ("middle", u - lu / 2 + 56),
                ("middle", u - lu / 2 - 56),
                ("start", u + 48),
                ("end", u - 48),
            ]
            for anchor, u0 in opts:
                if anchor == "end" and u0 == u - 20:
                    u0 = u - 20 - lu
                if anchor == "end" and u0 == u - 48:
                    u0 = u - 48 - lu
                out.append((anchor, u0, v0))
        return out

    def _penalty(
        self, box: Rect, segs: list[tuple[Point, Point, float]], blocks: list[Rect]
    ) -> int:
        bad = 0
        x0, y0, x1, y1 = box
        for a, b, r in segs:
            if max(a[0], b[0]) + r < x0 or min(a[0], b[0]) - r > x1:
                continue
            if max(a[1], b[1]) + r < y0 or min(a[1], b[1]) - r > y1:
                continue
            if segment_hits(a, b, box, r):
                bad += 1
        for o in blocks:
            if boxes_overlap(box, o, 2.0):
                bad += 1
        return bad

    def _own(self, n: _Node, box: Rect, slack: float = 0.0) -> bool:
        """True when the box reads as the label of ``n``: its column is the nearest one,
        and a transfer label stays within ``NEAR`` of its circle."""
        c = (box[0] + box[2]) / 2
        if self.tb:  # the label sits beside its capsule: the capsule is level with it
            lo, hi = self.cap_range(n)
            level = box[0] - 4.0 - slack <= n.u <= box[2] + 4.0 + slack
            du = max(box[0] - (n.u + CAP_W / 2), n.u - CAP_W / 2 - box[2], 0.0)
            if not level and not (du <= NEAR and box[1] < hi and lo < box[3]):
                return False
        elif any(abs(c - m.u) < abs(c - n.u) - 0.5 for m in self.all_nodes()):
            return False
        if n.kind == "transfer":
            lo, hi = self.cap_range(n)
            du = max(box[0] - (n.u + CAP_W / 2), n.u - CAP_W / 2 - box[2], 0.0)
            dv = max(box[1] - hi, lo - box[3], 0.0)
            return math.hypot(du, dv) <= NEAR
        return True

    def _place_labels(self) -> None:
        segs = self._segments()
        blocks: list[Rect] = [self.cap_rect(n) for n in self.all_nodes()]
        blocks.extend(x[3] for x in self.names)
        order = sorted(
            self.all_nodes(),
            key=lambda n: (n.kind == "transfer", n.kind == "sink", n.col, n.row),
        )
        for n in order:
            lu, lv = self.ext(n)
            first = n.side if n.side else -1
            sides = [first, -first]
            best: tuple[int, str, float, float] | None = None
            for slack in (
                0.0,
                LEVEL_SLACK,
                2 * LEVEL_SLACK,
            ):  # a tall label may slip a little along its capsule
                for side in sides:
                    for anchor, u0, v0 in self._options(n, side):
                        box = (u0, v0, u0 + lu, v0 + lv)
                        if not self._own(n, box, slack):
                            continue
                        bad = self._penalty(box, segs, blocks)
                        if best is None or bad < best[0]:
                            best = (bad, anchor, u0, v0)
                        if bad == 0:
                            break
                    if best is not None and best[0] == 0:
                        break
                if best is not None and best[0] == 0:
                    break
            if best is None:  # no candidate reads as its own: take the nearest, and say so
                anchor, u0, v0 = min(
                    ((a, x, y) for side in sides for a, x, y in self._options(n, side)),
                    key=lambda o: abs(o[1] + lu / 2 - n.u),
                )
                best = (1, anchor, u0, v0)
            bad, anchor, u0, v0 = best
            if bad:
                self.crowded.append(n.id)
            box = (u0, v0, u0 + lu, v0 + lv)
            self.label_box[n.id] = box
            self.label_at[n.id] = (u0, v0, anchor)
            blocks.append(box)

    def _extents(self) -> None:
        boxes: list[Rect] = []
        for n in self.all_nodes():
            self.caps[n.id] = self.cap_rect(n)
            boxes.append(self.caps[n.id])
        boxes.extend(self.label_box.values())
        boxes.extend(x[3] for x in self.names)
        for r in self.map.runs:
            for p in r.points:
                boxes.append((p[0] - 4, p[1] - 4, p[0] + 4, p[1] + 4))
        boxes = boxes or [(0.0, 0.0, 1.0, 1.0)]
        self.umin = min(b[0] for b in boxes)
        self.umax = max(b[2] for b in boxes)
        self.vmin = min(b[1] for b in boxes)
        self.vmax = max(b[3] for b in boxes)
        if self.tb:
            self.width = self.vmax - self.vmin + 2 * MARGIN
        else:
            self.width = self.umax - self.umin + 2 * MARGIN

    # ------------------------------------------------------------ drawing

    def render(self, total: float) -> None:
        scene = self.scene
        inner = total - 2 * MARGIN
        y = self._head(total)
        if self.tb:
            self.ov = MARGIN - self.vmin
            self.ou = y + 4 - self.umin
        else:
            self.ou = MARGIN - self.umin
            self.ov = y + 8 - self.vmin
        runs = scene.group(role="lines")
        self._runs(runs)
        stations = scene.group(role="stations")
        for n in self.map.nodes.values():
            self._node(stations, n)
        for t in self.map.extra:
            self._terminal(stations, t)
        names = scene.group(role="names")
        for text, u_a, v, nbox, kind in self.names:
            self._name(names, text, u_a, v, nbox, kind)
        labels = scene.group(role="labels")
        for n in self.all_nodes():
            self._label(labels, n)
        box = scene.bbox()
        bottom = box.y2 if box else y
        y = self._legend(scene, MARGIN, bottom + 32, inner)
        extra = [STYLE_SENTENCE]
        note = dimflow.external_note(self.plan)
        if note:
            extra.append(note)
        if self.map.unlisted:
            extra.append("Not drawn: " + ", ".join(self.map.unlisted) + ".")
        footer(
            scene,
            self.model,
            self.theme,
            x=MARGIN,
            y=y + 20,
            width=inner,
            detail=self.detail,
            extra=extra,
            node_notes=True,
        )
        scene.fit(margin=MARGIN, min_width=total)
        scene.meta["layout"] = "metro"
        scene.meta["metro"] = self._meta()

    def _head(self, total: float) -> float:
        scene, model, theme = self.scene, self.model, self.theme
        c = theme.colors
        hook = PRESET_HOOK.get()
        if hook is not None:
            hook.title, hook.subtitle = model.title, SUBTITLE
            return gaps_below(scene, model, theme, x=MARGIN, y=24.0, width=total - 2 * MARGIN)
        g = scene.group(role="title")
        inner = total - 2 * MARGIN
        y = 40.0
        for line in wrap(model.title, inner, SIZE["title"], "sans", 600):
            g.text(MARGIN, y, line, size=SIZE["title"], fill=c.ink, weight=600)
            y += SIZE["title"] * 1.25
        y += 2
        if self.full:
            for line in wrap(SUBTITLE, inner, 13.0):
                g.text(MARGIN, y, line, size=13.0, fill=c.muted)
                y += 18
        return gaps_below(scene, model, theme, x=MARGIN, y=y + 14, width=inner)

    def _runs(self, g: Canvas) -> None:
        c = self.theme.colors
        for r in self.map.runs:
            round_cap = r.src.kind in ("load", "transfer") or r.dst.kind == "sink"
            pts = [self.xy(u, v) for u, v in r.points]
            if r.ink:
                g.path(rounded(pts), stroke=c.ink, sw=INK_W, cap="butt")
                continue
            g.path(
                rounded(pts),
                stroke=self.colors.get(r.dim, c.ink),
                sw=LINE_W,
                cap="round" if round_cap else "butt",
            )

    def _capsule(self, g: Canvas, u: float, lo: float, hi: float, w: float) -> None:
        c = self.theme.colors
        if self.tb:
            x, y = lo + self.ov, u - w / 2 + self.ou
            g.rect(x, y, hi - lo, w, fill=c.card, stroke=c.ink, sw=RING, rx=RADIUS)
        else:
            x, y = u - w / 2 + self.ou, lo + self.ov
            g.rect(x, y, w, hi - lo, fill=c.card, stroke=c.ink, sw=RING, rx=RADIUS)

    def _shape(self, g: Canvas, n: _Node) -> None:
        c = self.theme.colors
        lo, hi = self.cap_range(n)
        circle = hi - lo <= CAP_W + 4.5 and not n.wide
        if circle:
            x, y = self.xy(n.u, (lo + hi) / 2)
            g.circle(x, y, CAP_W / 2, fill=c.card, stroke=c.ink, sw=RING)
        else:
            self._capsule(g, n.u, lo, hi, self.cap_w(n))

    def _node(self, canvas: Canvas, n: _Node) -> None:
        node_id = n.id if n.kind in ("station", "load") else None
        g = canvas.group(node=node_id, role="station" if node_id else "sink", title=n.title)
        if n.bundle:
            lo, hi = self.cap_range(n)
            x, y = self.xy(n.u, (lo + hi) / 2)
            g.circle(
                x, y, CAP_W / 2, fill=self.theme.colors.card, stroke=self.theme.colors.ink, sw=RING
            )
            return
        self._shape(g, n)

    def _terminal(self, canvas: Canvas, t: _Node) -> None:
        g = canvas.group(role="transfer", title=t.title)
        self._shape(g, t)

    def _name(self, g: Canvas, text: str, u: float, v: float, box: Rect, kind: str) -> None:
        c = self.theme.colors
        size = SIZE["small"]
        anchor = {"end": "end", "start": "start"}.get(kind, "middle")
        if kind == "tag":
            x0, y0 = self.xy(box[0], box[1])
            x1, y1 = self.xy(box[2], box[3])
            g.rect(min(x0, x1), min(y0, y1), abs(x1 - x0), abs(y1 - y0), fill=c.canvas, rx=3.0)
        fill = c.muted if kind == "note" else c.ink
        if self.tb:
            x, y = self.xy(u, v - 3.0)
            g.text(x, y, text, size=size, fill=fill, family="mono", anchor=anchor, rotate=90)
        else:
            x, y = self.xy(u, v + 4)
            g.text(x, y, text, size=size, fill=fill, family="mono", anchor=anchor)

    def _label(self, g: Canvas, n: _Node) -> None:
        c = self.theme.colors
        u0, v0, anchor = self.label_at[n.id]
        lu, lv = self.ext(n)
        if self.tb:
            x0, y0 = v0 + self.ov, u0 + self.ou
            x = x0 + lv if anchor == "end" else x0 + lv / 2 if anchor == "middle" else x0
        else:
            y0 = v0 + self.ov
            x = {"start": u0, "middle": u0 + lu / 2, "end": u0 + lu}[anchor] + self.ou
        acc = 0.0
        for kind, text in n.label:
            step = HEAD if kind in ("head", "name") else CAPTION
            base = y0 + acc + step - 3
            acc += step
            if kind in ("head", "name"):
                g.text(x, base, text, size=SIZE["heading"], fill=c.ink, weight=600, anchor=anchor)
            else:
                g.text(
                    x, base, text, size=SIZE["small"], fill=c.muted, family="mono", anchor=anchor
                )

    # ------------------------------------------------------------ legend

    def legend_order(self) -> list[str]:
        order: dict[str, tuple[int, int, int]] = {}
        spine_ids = {self.map.drawn[s.id].id for s in self.map.place.spine}
        k = 0
        for r in sorted(self.map.runs, key=lambda r: r.src.col):
            if r.ink or r.dim in order:
                continue
            on_spine = r.src.id in spine_ids or r.dst.id in spine_ids
            order[r.dim] = (0 if on_spine else 1, r.src.outs.get(r.dim, 0), k)
            k += 1
        for n in self.map.nodes.values():
            for d in n.all_out:
                if d not in order:
                    order[d] = (2, n.outs.get(d, 0), k)
                    k += 1
        return sorted(order, key=lambda d: order[d])

    def _legend(self, scene: Scene, x: float, y: float, width: float) -> float:
        c = self.theme.colors
        g = scene.group(role="legend")
        names = self.legend_order()
        if not names:
            return y
        roles = self._roles()
        words = {d: self._role_words(d, roles) for d in names}
        sizes = dimflow.dim_sizes(self.plan)
        ragged = dimflow.ragged_dims(self.plan)
        size_text = {
            d: ragged.get(d) or ", ".join(dimflow.size_text(s) for s in sizes.get(d, [None]))
            for d in names
        }
        name_w = max(self._tw(d) for d in names)
        role_w = max(self._tw(words[d]) for d in names)
        size_w = max(self._tw(t) for t in size_text.values()) if self.full else 0.0
        entry = 40 + name_w + 12 + role_w + (12 + size_w if self.full else 0) + 28
        per = max(1, min(LEGEND_PER_ROW, int((width + 28) // entry)))
        g.text(x, y + 12, "Lines", size=SIZE["heading"], fill=c.ink, weight=600)
        y += 30
        rows = (len(names) + per - 1) // per
        for k, d in enumerate(names):
            col, row = k // rows, k % rows
            ex, ey = x + col * entry, y + row * 24
            g.line(
                ex,
                ey + 6,
                ex + 32,
                ey + 6,
                stroke=self.colors.get(d, c.ink),
                sw=LINE_W,
                cap="round",
            )
            g.text(ex + 40, ey + 10, d, size=SIZE["small"], fill=c.ink, family="mono")
            g.text(
                ex + 40 + name_w + 12,
                ey + 10,
                words[d],
                size=SIZE["small"],
                fill=c.muted,
                family="mono",
            )
            if self.full:
                g.text(
                    ex + entry - 28,
                    ey + 10,
                    size_text[d],
                    size=SIZE["small"],
                    fill=c.muted,
                    family="mono",
                    anchor="end",
                )
        return y + rows * 24

    # ------------------------------------------------------------ facts for tests

    def _box_xy(self, b: Rect) -> list[float]:
        x0, y0 = self.xy(b[0], b[1])
        x1, y1 = self.xy(b[2], b[3])
        return [
            round(min(x0, x1), 3),
            round(min(y0, y1), 3),
            round(max(x0, x1), 3),
            round(max(y0, y1), 3),
        ]

    def _meta(self) -> dict[str, Any]:
        stations: dict[str, Any] = {}
        drawn_in: dict[str, set[str]] = {}
        drawn_out: dict[str, set[str]] = {}
        for r in self.map.runs:
            if r.kind == "stub":
                continue
            drawn_out.setdefault(r.src.id, set()).update(r.names)
            drawn_in.setdefault(r.dst.id, set()).update(r.names)
        for n in self.map.nodes.values():
            if n.kind == "sink":
                continue
            stations[n.id] = {
                "drawn_in": sorted(drawn_in.get(n.id, set())),
                "drawn_out": sorted(drawn_out.get(n.id, set())),
                "also": list(n.also),
                "number": n.number,
                "kind": n.kind,
                "in": list(n.ins),
                "out": list(n.all_out),
                "ends": [d for d in n.ins if d not in n.all_out],
                "starts": [d for d in n.all_out if d not in n.ins],
            }
        lines = []
        for r in self.map.runs:
            pts = [self.xy(u, v) for u, v in r.points]
            lines.append(
                {
                    "dim": r.dim,
                    "from": r.src.id,
                    "to": r.dst.id,
                    "kind": r.kind,
                    "dims": list(r.names),
                    "key": f"{r.src.id}>{r.dst.id}:{r.dim}",
                    "points": [[round(x, 3), round(y, 3)] for x, y in pts],
                }
            )
        on = [key for *_, key in self.tags]
        names = [
            {
                "text": t,
                "kind": k,
                "box": self._box_xy(b),
                "on": on[i - (len(self.names) - len(on))] if k in ("tag", "side", "note") else "",
            }
            for i, (t, _, _, b, k) in enumerate(self.names)
        ]
        return {
            "direction": "TB" if self.tb else "LR",
            "pitch": self.pitch,
            "stations": stations,
            "sinks": [n.title for n in self.map.nodes.values() if n.kind == "sink"],
            "transfers": [t.id for t in self.map.extra],
            "lines": lines,
            "stubs": [],
            "names": names,
            "untagged": list(self.untagged),
            "capsules": {k: self._box_xy(b) for k, b in self.caps.items()},
            "crowded": list(self.crowded),
            "labels": {k: self._box_xy(b) for k, b in self.label_box.items()},
            "legend": self.legend_order(),
        }


@register("metro")
class Metro(Layout):
    """Line map: each dimension a coloured line, each step a station across the lines."""

    supports = {"flow"}
    tracks = False
    draws_nodes = False  # a figure derived from the plan: steps, not the nodes of the spec
    options = {"direction": "auto", "pitch": 14, "gap": 136}

    def build(self, model: SemanticModel, *, detail: str, theme: Theme) -> Scene:
        direction = str(self.opt["direction"])
        if direction not in ("auto", "LR", "TB"):
            raise ValueError(f"metro: direction must be auto, LR or TB, not {direction!r}")
        plan, counts = _fold_plan(plan_without_guards(plan_for(model)), model)
        limit = self.width

        def draw(
            tb: bool,
            pitch: float | None = None,
            label_w: float = LABEL_W,
            cut: bool = False,
            grow: float = 1.0,
        ) -> _Draw:
            made = _Draw(
                self,
                model,
                detail,
                theme,
                tb,
                plan,
                counts,
                pitch=pitch,
                label_w=label_w,
                cut=cut,
                grow=grow,
            )
            made.args = (tb, pitch, label_w, cut)
            return made

        first = draw(direction == "TB")
        d = first
        if direction == "auto":
            wide = d.width > MAX_WIDTH or (
                limit is not None and (d.width > limit or limit <= NARROW)
            )
            if wide:
                d = draw(True)
        if d.tb and limit is not None and d.width > limit:
            pitch = float(self.opt["pitch"])
            plain = d if d.word_max >= MAX_WORD else draw(True)
            for p, lw, cut in (
                (pitch, 112.0, False),
                (min(pitch, 13.0), 96.0, False),
                (min(pitch, 13.0), 80.0, False),
                (min(pitch, 13.0), 64.0, False),
                (min(pitch, 13.0), 48.0, False),
                (min(pitch, 10.0), 80.0, False),
                (min(pitch, 10.0), 64.0, False),
                (min(pitch, 10.0), 48.0, False),
                (min(pitch, 10.0), 64.0, True),
                (min(pitch, 10.0), 48.0, True),
            ):
                tried = draw(True, p, lw, cut)
                if tried.width < d.width or d.tb is False:
                    d = tried
                if not cut and p >= 13.0 and tried.width < plain.width:
                    plain = tried
                if d.width <= limit:
                    break
            if d.width > limit:
                d = plain  # nothing fits: the narrowest map that cuts no word and keeps its pitch
            if d.width > limit and not first.tb and first.width < d.width:
                d = first  # no top to bottom map fits, the left to right one is narrower
        for grow in (1.15, 1.3, 1.5, 2.0):  # a label that has no place of its own gets room
            if not d.crowded:
                break
            more = draw(*d.args, grow=grow)
            fits = limit is None or more.width <= limit or d.width > limit
            if fits and len(more.crowded) < len(d.crowded):
                d = more
        d.render(max(d.width, 480.0))
        return d.scene
