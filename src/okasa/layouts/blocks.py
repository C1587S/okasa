"""Array blocks in the style of dask and xarray diagrams, with code on the operations.

Data nodes are blocks with a fixed footprint. Three or more dimensions give an
oblique cuboid whose three visible edges carry the first three dimensions. Two
dimensions give a flat rectangle. One dimension gives a bar. Operations are
code chips. Sizes are stated by labels only. Edge length never encodes a size.
"""

from __future__ import annotations

import dataclasses
import itertools
import math
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from okasa.layouts import Detail, Layout, register
from okasa.provenance import plan_for
from okasa.scene import blueprint, dimflow, sheet
from okasa.scene.labels import EdgeLabel, clear_of_edges, gather_texts, label_edges
from okasa.scene.layered import (
    LayeredLayout,
    LayerNode,
    Point,
    layered_layout,
    route_angle,
    route_path,
)
from okasa.scene.notation import (
    Line,
    Piece,
    formula_rows,
    note_lines,
    report,
    symbol_piece,
    text_piece,
)
from okasa.scene.parts import (
    CHOSEN_WORD,
    SIZE,
    broadcast_spans,
    couples_spans,
    default_members,
    default_tag,
    default_tag_size,
    default_word,
    dim_color,
    dim_dash,
    dim_ink,
    dim_spans,
    external_box,
    footer,
    header_icon,
    icon_room,
    legend,
    node_icon,
    or_separator,
    size_key_spans,
    size_span,
    snap_icons,
    status_mark,
    tall_notice,
    title_block,
    unchosen_members,
)
from okasa.scene.primitives import Box, Canvas, Group, Scene, Span, Text
from okasa.scene.routing import (
    align_edges,
    columns,
    draw_bracket,
    draw_bundle,
    frame_edges,
    frame_keeps,
    hidden_pairs,
    plan_merges,
    port_keeps,
)
from okasa.scene.rows import (
    SQUEEZE,
    BundleRoute,
    break_cost,
    cap_candidates,
    check_direction,
    check_wrap_options,
    find_bundles,
    flow_weights,
    grid_ranks,
    has_tall_layer,
    layout_rows,
    moved_bundle,
    pick_row_plan,
    route_bundles,
    row_cuts,
    stage_pieces,
    target_width,
    warn_top_to_bottom,
    wrap_flow,
)
from okasa.scene.text import ellipsize, text_width, wrap
from okasa.semantics.model import Check, Dim, DimChange, GroupView, NodeView, SemanticModel
from okasa.semantics.stepwords import broadcast_dims, overlap_suffix, select_by_words
from okasa.themes import Theme

if TYPE_CHECKING:
    from okasa.icons import Icon

__all__ = ["BlocksLayout"]

X0 = 28.0  # left margin
PAD = 14.0  # room around the graph for frames
FRAME_TOP = 24.0
FRAME_SIDE = 10.0
HEAD_SIZE = 6.5
CODE_SIZE = 11.5
MAX_CHIP = 230.0
ROW_CHIP = 150.0  # least text width when a flow steps down into rows
MAX_GRID = 8
GROUP_KINDS = ("one_of", "each_of")
GROUP_WORDS = {"one_of": "one of", "each_of": "each of"}
CODE_BREAKS = "-_/."
MARK = 11.0  # header mark of a table
STRIP = 26.0  # every coloured strip has this length
NOTICE = "Blocks are schematic. Edge length does not encode size."
Paint = Callable[[Group, float, float], None]


# ------------------------------------------------------------------ frame tags

TAG_LINE = 13.0
NOTE_GAP = 4.0
TAG_ROOM = 19.0  # height of the line that holds the tag of a default member
TIGHT = 26.0  # gap above a row of a grid that only continues the chains of the row above
STATUS_WORDS = {"ok": "ok", "warn": "warning", "fail": "failed", "unknown": "not checked"}


def _short_tag(tag: str | None) -> str | None:
    """A stage tag is a letter or a short word. A long one is cut."""
    return ellipsize(tag, 40.0, 12, "sans", 700) if tag else tag


def _tag_lines(g: GroupView, width: float, full: bool) -> list[str]:
    """The tag of a frame, wrapped to the frame width. The text is never cut."""
    parts = [GROUP_WORDS[g.kind]]
    if g.label:
        parts.append(g.title)
    if g.sublabel and full:
        parts.append(g.sublabel)
    lines = wrap(" · ".join(parts), max(width - 20, 20.0), SIZE["small"])
    return [ln[2:] if k and ln.startswith("· ") else ln for k, ln in enumerate(lines)]


def _draw_frame(
    scene: Scene, box: Box, kind: str, theme: Theme, lines: list[str], *, plain: bool = False
) -> Group:
    """Draw an ``one_of`` (dashed) or ``each_of`` (solid) frame with its wrapped tag.

    ``plain`` draws both solid with square corners. The tag names the kind.
    """
    c = theme.colors
    g = scene.group(role="group", data={"kind": kind})
    dashed = kind == "one_of" and not plain
    g.rect(
        box.x,
        box.y,
        box.w,
        box.h,
        stroke=c.muted if dashed else c.edge,
        sw=0.75 if plain else 1,
        rx=0 if plain else 6,
        dash="5 4" if dashed else None,
    )
    tag = g.group(role="frame-tag")
    for i, line in enumerate(lines):
        tag.text(box.x + 10, box.y + 16 + i * TAG_LINE, line, size=SIZE["small"], fill=c.muted)
    return g


# ------------------------------------------------------------------ small helpers


def _measure(spans: list[Span], size: float = SIZE["small"]) -> float:
    return Text(0, 0, tuple(spans), size).width


def _pack(units: list[list[Span]], width: float, gap: str, size: float) -> list[list[Span]]:
    """Fill units into lines no wider than ``width``."""
    lines: list[list[Span]] = []
    current: list[Span] = []
    for unit in units:
        joined = [*current, Span(gap), *unit] if current else list(unit)
        if current and _measure(joined, size) > width:
            lines.append(current)
            joined = list(unit)
        current = joined
    if current:
        lines.append(current)
    return lines


def _piece(span: Span, size: float, *, glue: bool) -> Piece:
    """A span of words as a piece of a line that also holds notation."""
    return text_piece(
        span.text,
        size,
        family=span.family or "sans",
        weight=span.weight or 400,
        italic=bool(span.italic),
        fill=span.fill,
        glue=glue,
    )


def _human_bytes(n: int | None) -> str:
    value = float(n or 0)
    for unit in ("B", "kB", "MB", "GB", "TB"):
        if value < 1000 or unit == "TB":
            return f"{int(value)} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1000
    return f"{value:.1f} TB"  # pragma: no cover


def _cut_at(token: str, cols: int) -> int:
    """Where to cut a token wider than ``cols``. A break after ``-``, ``_``, ``/`` or ``.`` wins."""
    cut = max(token.rfind(b, 0, cols) for b in CODE_BREAKS)
    return cut + 1 if cut >= 2 else cols


def _wrap_code(text: str, width: float, max_lines: int) -> list[str]:
    """Break code into lines of at most ``width`` pixels. Long tokens are cut."""
    cols = max(8, int(width // (0.602 * CODE_SIZE)))
    lines: list[str] = []
    line = ""
    for token in re.findall(r"\S+\s*", " ".join(text.split())):
        if len((line + token).rstrip()) <= cols:
            line += token
            continue
        if line:
            lines.append(line.rstrip())
        line = token
        while len(line.rstrip()) > cols:
            cut = _cut_at(line, cols)
            lines.append(line[:cut])
            line = line[cut:]
    if line.strip():
        lines.append(line.rstrip())
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        lines[-1] = lines[-1][: cols - 1].rstrip() + "…"
    return lines or [""]


def _chunks(node: NodeView, dim: Dim, inspect: bool) -> tuple[int, int, int] | None:
    """Return ``(cells drawn, chunks counted, chunk length)`` for a bound dimension."""
    bound = node.bound
    if not inspect or bound is None or not bound.chunks or dim.size is None:
        return None
    length = bound.chunks.get(dim.name)
    if not length or length <= 0:
        return None
    count = math.ceil(dim.size / length)
    return min(count, MAX_GRID), count, int(length)


def _chunk_text(info: tuple[int, int, int] | None) -> str:
    if info is None:
        return ""
    _, count, length = info
    return "1 chunk" if count == 1 else f"{count:,} chunks of {length:,}"


# ------------------------------------------------------------------ ranks


def _linked(group: GroupView, succs: dict[str, list[str]]) -> bool:
    members = set(group.members)
    return any(s in members for m in group.members for s in succs.get(m, ()))


def _settle(
    order: list[str], preds: dict[str, list[str]], mates: list[list[str]]
) -> dict[str, int] | None:
    rank = dict.fromkeys(order, 0)
    for _ in range(4 * len(order) + 20):
        changed = False
        for i in order:
            value = max((rank[p] + 1 for p in preds[i]), default=0)
            if value > rank[i]:
                rank[i], changed = value, True
        for group in mates:
            top = max((rank[i] for i in group), default=0)
            for i in group:
                if rank[i] < top:
                    rank[i], changed = top, True
        if not changed:
            return rank
    return None


def _rank_nodes(model: SemanticModel, pull: bool = False) -> dict[str, int]:
    """Layers by the longest path. Alternatives share a layer. Inputs share the first one."""
    order = [n.id for n in model.nodes]
    preds: dict[str, list[str]] = {i: [] for i in order}
    succs: dict[str, list[str]] = {i: [] for i in order}
    for e in model.edges:
        preds[e.target].append(e.source)
        succs[e.source].append(e.target)
    mates = [
        [m for m in g.members if m in preds]
        for g in model.groups
        if g.kind in GROUP_KINDS and not _linked(g, succs)
    ]
    rank = _settle(order, preds, mates) or _settle(order, preds, []) or dict.fromkeys(order, 0)
    grouped = {i for g in mates for i in g}
    for i in order:  # with ``pull`` an input sits next to its first user
        if pull and not preds[i] and succs[i] and i not in grouped:
            rank[i] = max(rank[i], min(rank[s] for s in succs[i]) - 1)
    return rank


def _one_row(model: SemanticModel, rank: dict[str, int]) -> bool:
    """True when every input of the flow sits in one layer."""
    fed = {e.target for e in model.edges}
    return len({rank[n.id] for n in model.nodes if n.id not in fed}) <= 1


def _clusters(model: SemanticModel) -> dict[str, str | None]:
    out: dict[str, str | None] = {n.id: None for n in model.nodes}
    for g in model.groups:
        if g.kind in GROUP_KINDS:
            for m in g.members:
                if m in out and out[m] is None:
                    out[m] = g.id
    return out


def _split_rows(
    model: SemanticModel,
    rank: dict[str, int],
    cluster: dict[str, str | None],
    cap: int,
    tight: set[int] | None = None,
) -> dict[str, int]:
    """Split layers that hold more than ``cap`` nodes into rows: a grid of siblings.

    See :func:`okasa.scene.rows.grid_ranks`.
    """
    succs: dict[str, list[str]] = {n.id: [] for n in model.nodes}
    for e in model.edges:
        succs[e.source].append(e.target)
    return grid_ranks([n.id for n in model.nodes], rank, succs, cluster, cap, tight)


# ------------------------------------------------------------------ blueprint facts


class _Plates:
    """The facts a plate and a callout print, read from the plan of a model.

    A plate draws the output of the plan whose name is the node id, so its sizes, rows
    and bytes are the plan's own. A node with no output draws from its resolved
    dimensions, with every size unknown.
    """

    def __init__(self, model: SemanticModel, plan: Any) -> None:
        self.model, self.plan = model, plan
        self.outputs = {o.name: o for step in plan.steps for o in step.outputs}
        self.steps = {step.id: step for step in plan.steps}
        self.dims = {d.name: d for d in plan.dims}
        data = [n for n in model.nodes if not n.is_op]
        self.numbers = {n.id: i for i, n in enumerate(data, start=1)}

    def number(self, node: NodeView) -> int:
        return self.numbers.get(node.id, 0)

    def symbol(self, name: str) -> str:
        found = self.dims.get(name)
        if found is not None and found.symbol:
            return str(found.symbol)
        view = next((d for d in self.model.dims if d.name == name), None)
        return str(view.symbol) if view is not None and view.symbol else name

    def _role(self, name: str) -> str:
        found = self.dims.get(name)
        if found is not None:
            return str(found.role)
        view = next((d for d in self.model.dims if d.name == name), None)
        return view.role if view is not None else "other"

    def array(self, node: NodeView) -> blueprint.Array | None:
        output = self.outputs.get(node.id)
        if output is not None:
            axes = tuple(
                blueprint.Axis(d.name, self.symbol(d.name), d.size, self._role(d.name))
                for d in output.dims
            )
            return blueprint.Array(
                node.id, output.symbol, axes, output.rows, output.bytes, dimflow.cells(output)
            )
        if node.dims is None:
            return None
        axes = tuple(blueprint.Axis(d.name, d.symbol or d.name, None, d.role) for d in node.dims)
        return blueprint.Array(node.id, getattr(node.spec, "symbol", None), axes)

    def callout(self, node: NodeView, *, titled: bool = False) -> str:
        """``2.2 CONTRACT · r → a``. A node with no step has no number and keeps its label.

        With ``titled`` the title of the node replaces the operation word: ``2.1 apply weights
        (extensive) · r → a``, for the member a config chose among alternatives."""
        step = self.steps.get(node.id)
        if step is not None:
            entries = dimflow.changes(step, self.plan)
            words = [self._words(e) for e in entries if e.words and e.kind != "none"]
            head = f"{step.number} {node.label if titled else step.op.upper()}"
        else:
            words = self._model_words(node)
            head = sheet.capitalise(node.label)
        return head + (" · " + ", ".join(words) if words else "")

    def _words(self, entry: dimflow.Change) -> str:
        if entry.dim is None:  # no dimensions are listed for the step: its words are "?"
            return entry.words
        a = self.symbol(entry.dim)
        b = self.symbol(entry.into) if entry.into else ""
        marks = {
            "replaced": f"{a} → {b}",
            "removed": f"− {a}",
            "reduced": f"↓ {a}",
            "introduced": f"+ {a}",
            "subset": f"⊂ {a}",
            "chosen": f"− {a}",
            "renamed": f"{a} ↦ {b}",
            "unstated": f"? {a}",
            "resized": f"? {a}",
        }
        return marks.get(entry.kind, entry.words)

    def _model_words(self, node: NodeView) -> list[str]:
        out = []
        for c in node.changes:
            a = self.symbol(c.name)
            if c.kind == "contract" and c.into:
                out.append(f"{a} → {self.symbol(c.into)}")
            elif c.kind == "reduce":
                out.append(f"− {a}")
            elif c.kind == "introduce":
                out.append(f"+ {a}")
        return out


# ------------------------------------------------------------------ shapes


@dataclass
class _Shape:
    """A measured node. ``draw`` paints it with its top left corner at (x, y).

    ``anchor_lr`` and ``anchor_tb`` place the ports along the cross axis. The stubs
    are the distances between the box and the point where an edge meets the mark.
    """

    w: float
    h: float
    draw: Paint
    anchor_lr: float | None = None
    anchor_tb: float | None = None
    span_lr: float | None = None
    span_tb: float | None = None
    lr_in: float = 0.0
    lr_out: float = 0.0
    tb_in: float = 0.0
    side: tuple[float, float] | None = None  # (height of the mark centre, half its width)
    foot: float | None = None  # height of the foot of the mark, from the top of the box


def _finish(
    tmp: Group,
    *,
    port_y: float | None = None,
    port_x: float | None = None,
    span_lr: float | None = None,
    span_tb: float | None = None,
    lr_in: float | None = None,
    lr_out: float | None = None,
    tb_in: float | None = None,
    node_left: float | None = None,
    node_right: float | None = None,
    node_top: float | None = None,
    side: tuple[float, float] | None = None,
    foot: float | None = None,
) -> _Shape:
    """Turn drawn items in local coordinates into a shape with its box."""
    box = tmp.bbox() or Box(0, 0, 1, 1)
    if foot is None and port_y is not None and node_top is not None:
        foot = node_top + 2 * (port_y - node_top)  # the mark is centred on its port line

    def paint(g: Group, x: float, y: float) -> None:
        sub = g.group(dx=x - box.x, dy=y - box.y)
        sub.children.extend(tmp.children)

    return _Shape(
        box.w,
        box.h,
        paint,
        anchor_lr=None if port_y is None else port_y - box.y,
        anchor_tb=None if port_x is None else port_x - box.x,
        span_lr=span_lr,
        span_tb=span_tb,
        lr_in=0.0 if lr_in is None or node_left is None else node_left - box.x + lr_in,
        lr_out=0.0 if lr_out is None or node_right is None else box.x2 - node_right + lr_out,
        tb_in=0.0 if tb_in is None or node_top is None else node_top - box.y + tb_in,
        side=None if side is None else (side[0] - box.y, side[1]),
        foot=None if foot is None else foot - box.y,
    )


class _Shapes:
    """Measures and draws nodes for one figure."""

    def __init__(
        self,
        model: SemanticModel,
        theme: Theme,
        detail: str,
        block: float,
        icons: Callable[[NodeView], Icon | None] | None = None,
        sides: str = "fixed",
        decade: float = 40.0,
        caps: bool = False,
    ) -> None:
        self.model, self.theme, self.detail = model, theme, detail
        self.log, self.decade, self.caps = sides == "log10", decade, caps
        self.plan = plan_for(model) if self.log else None
        self.plates = _Plates(model, self.plan) if self.plan is not None else None
        self.icons = icons  # None: no pack was chosen, so no node draws an icon
        self.full = detail == "full"
        self.inspect = model.mode == "inspect"
        self.b = block
        self.fw = round(block * 1.3)
        self.fh = round(block * 0.85)
        self.dx = round(block * 0.4)
        self.dy = round(block * 0.3)
        self._cache: dict[tuple[str, float, float], _Shape] = {}
        self._dashed = False
        self._twins = self._same_change()
        self.defaults = default_members(model)
        self.unchosen = unchosen_members(model)
        # every operation of a group with a default keeps room for the tag, so they line up
        self.roomy = {
            m
            for g in model.groups
            if g.kind == "one_of" and g.default in self.defaults
            for m in g.members
        }

    def _default(self, g: Canvas, node: NodeView, cx: float, top: float) -> float:
        """The tag of a default member, centred at ``cx``. Return the height it takes."""
        if node.id not in self.defaults:
            return TAG_ROOM if node.is_op and node.id in self.roomy else 0.0
        word = default_word(self.model, node.id)
        tw, _ = default_tag_size(word)
        default_tag(g, cx - tw / 2, top, self.theme, left=True, word=word)
        return TAG_ROOM

    def _same_change(self) -> set[str]:
        """Operations of a ``one_of`` group whose chip reads like that of another member."""
        out: set[str] = set()
        for g in self.model.groups:
            if g.kind != "one_of":
                continue
            seen: dict[str, str] = {}
            for node in self.model.nodes:
                if node.id not in g.members or not node.is_op:
                    continue
                code = getattr(getattr(node.spec, "code", None), "call", None)
                line = (code or node.label).strip()  # the text of its chip
                if line in seen:
                    out.update((node.id, seen[line]))
                seen.setdefault(line, node.id)
        return out

    def shape(self, node: NodeView, wrap_w: float, tag: str | None) -> _Shape:
        key = (node.id, wrap_w, 0.0)
        if key not in self._cache:
            # dashed means an unknown size, whatever the origin of the sizes that are known
            self._dashed = self.inspect and any(d.size is None for d in node.dims or ())
            plate = self._plate(node) if self.plates is not None and not node.is_op else None
            if plate is not None:
                shape = plate
            elif node.is_op and self.caps and self.plates is not None:
                shape = self._callout(node)
            elif node.is_op:
                shape = self._operation(node, wrap_w, tag)
            elif node.is_external:
                shape = self._external(node, wrap_w, tag)
            else:
                shape = self._data(node, wrap_w, tag)
            self._cache[key] = shape
        return self._cache[key]

    # -- blueprint marks

    def _plate(self, node: NodeView) -> _Shape | None:
        """A front plate of the array, or ``None`` when the plan holds no array for the node."""
        assert self.plates is not None and self.plan is not None
        array = self.plates.array(node)
        if array is None:
            return None
        tmp = Group()
        plate = blueprint.draw_plate(
            tmp,
            self.theme,
            array,
            number=self.plates.number(node),
            inspect=self.plan.mode == "inspect",
            decade=self.decade,
            full=self.full,
            caps=self.caps,
        )
        return _finish(
            tmp, port_y=plate.cy, port_x=plate.x + plate.w / 2,
            span_lr=min(10.0, plate.h * 0.3), span_tb=max(plate.w * 0.4, 4.0),
            lr_in=0, lr_out=0, tb_in=0, node_left=plate.x, node_right=plate.x2, node_top=plate.y,
        )  # fmt: skip

    def _callout(self, node: NodeView) -> _Shape:
        """An operation as a label over an arrow: ``2.2 CONTRACT · r → a``."""
        assert self.plates is not None
        chosen = node.id in self.defaults and default_word(self.model, node.id) == CHOSEN_WORD
        lines = wrap(self.plates.callout(node, titled=chosen), 240.0, SIZE["label"], "sans", 400, 3)
        if chosen:
            lines.append(CHOSEN_WORD.upper())  # the blueprint family sets words in capitals
        elif node.id in self.unchosen:
            lines.append("NOT CHOSEN")  # a word and a thin line, never a dash: it means unknown
        w = max(max((text_width(t, SIZE["label"]) for t in lines), default=0.0) + 16.0, 72.0)
        tmp = Group()
        y = blueprint.draw_callout(tmp, self.theme, lines, width=w, muted=node.id in self.unchosen)
        return _finish(
            tmp, port_y=y, port_x=w / 2, span_lr=4, span_tb=w * 0.3,
            lr_in=0, lr_out=0, tb_in=0, node_left=0, node_right=w, node_top=0,
        )  # fmt: skip

    # -- shared pieces

    def _status(self, g: Canvas, node: NodeView, cx: float, cy: float) -> None:
        if self.inspect and node.status is not None:
            status_mark(g, cx, cy, node.status, self.theme)
            if self.full:
                g.text(
                    cx + 9,
                    cy + 4,
                    STATUS_WORDS[node.status],
                    size=SIZE["small"],
                    fill=self.theme.colors.muted,
                )

    def _tag(self, g: Canvas, tag: str | None, x: float, y: float) -> None:
        if not tag:
            return
        c = self.theme.colors
        w = max(16.0, text_width(tag, SIZE["small"], "sans", 700) + 10)
        g.rect(x, y, w, 15, fill=c.ink, rx=3)
        g.text(
            x + w / 2, y + 11.5, tag, size=SIZE["small"], fill=c.canvas, weight=700, anchor="middle"
        )

    def _edge(self, g: Canvas, p: Point, q: Point, dim: Dim | None) -> None:
        unknown = dim is None or dim.size is None or self._dashed
        g.line(
            p[0],
            p[1],
            q[0],
            q[1],
            stroke=self.theme.colors.edge,
            sw=1.3,
            dash="4 3" if unknown else None,
            cap="butt" if unknown else "round",
        )

    def _strip(
        self, g: Canvas, centre: Point, unit: Point, dim: Dim, length: float = STRIP
    ) -> None:
        """A coloured strip of fixed length centred on a point. Length is never a size."""
        half = length / 2
        p = (centre[0] - unit[0] * half, centre[1] - unit[1] * half)
        q = (centre[0] + unit[0] * half, centre[1] + unit[1] * half)
        self._bar(g, p, q, dim)

    def _bar(self, g: Canvas, p: Point, q: Point, dim: Dim) -> None:
        g.line(
            p[0],
            p[1],
            q[0],
            q[1],
            stroke=dim_color(self.theme, dim),
            sw=3.2,
            dash=dim_dash(self.theme, dim),
            cap="butt",
        )

    def _size(self, dim: Dim, prefix: str = " ") -> Span:
        """A size, in the style of where it comes from (see ``size_state``)."""
        return size_span(dim, self.theme, self.inspect, prefix)

    def _dim_units(
        self, dims: list[Dim], *, lead: bool, mark: str = "× ", node: NodeView | None = None
    ) -> list[list[Span]]:
        """One unit per dimension: its name and, in full detail, its size."""
        c = self.theme.colors
        units: list[list[Span]] = []
        for k, d in enumerate(dims):
            unit = [Span(mark, fill=c.muted)] if (mark and (lead or k)) else []
            unit.append(Span(d.name, fill=dim_ink(self.theme, d), weight=600))
            if self.full:
                unit.append(self._size(d))
                info = _chunks(node, d, self.inspect) if node is not None else None
                if info is not None:
                    unit.append(Span(f" · {_chunk_text(info)}", fill=c.muted))
            units.append(unit)
        return units

    def _label(
        self, dim: Dim, info: tuple[int, int, int] | None, *, sizes: bool = True
    ) -> list[Span]:
        c = self.theme.colors
        spans = [Span(dim.name, fill=dim_ink(self.theme, dim), weight=600)]
        if self.full and sizes:
            spans.append(self._size(dim))
        if self.full and info is not None:
            spans.append(Span(f" · {_chunk_text(info)}", fill=c.muted))
        return spans

    def _side_label(
        self,
        g: Canvas,
        dim: Dim,
        info: tuple[int, int, int] | None,
        x: float,
        mid: float,
        symbol: bool,
    ) -> None:
        """Label of the left edge. Name above, size and chunks below, right aligned."""
        c, size = self.theme.colors, SIZE["small"]
        name = f"{dim.symbol} · {dim.name}" if symbol and dim.symbol else dim.name
        head = [Span(name, fill=dim_ink(self.theme, dim), weight=600)]
        rest: list[Span] = []
        if self.full:
            rest.append(self._size(dim, ""))
            if info is not None:
                rest.append(Span(f" · {_chunk_text(info)}", fill=c.muted))
        if rest:
            g.text(x, mid - 2.5, head, size=size, fill=c.ink, anchor="end")
            g.text(x, mid + 11.5, rest, size=size, fill=c.ink, anchor="end")
        else:
            g.text(x, mid + 4, head, size=size, fill=c.ink, anchor="end")

    def _extra(self, node: NodeView, shown: int) -> list[Dim]:
        return list(node.dims or ())[shown:]

    def _under(
        self, g: Canvas, node: NodeView, cx: float, y: float, wrap_w: float, shown: int
    ) -> float:
        """Draw the text below a block. ``y`` is the first baseline. Return the next one."""
        c, small = self.theme.colors, SIZE["small"]
        extra = self._extra(node, shown)
        if extra:
            units = self._dim_units(extra, lead=shown > 0, node=node if shown == 0 else None)
            for line in _pack(units, wrap_w, " ", small):
                g.text(cx, y, line, size=small, fill=c.ink, anchor="middle")
                y += 14.0
        y += 3.0
        # design: open. A block is drawn from the dimensions, not from the glyph, so the icon
        # names the type beside it even when a glyph is stated
        icon = node_icon(self.icons, node, self.model.spec, glyph=False)
        lead = icon_room(icon, self.theme)
        for k, text_line in enumerate(
            wrap(node.short, wrap_w - lead, SIZE["label"], "sans", 600, 2)
        ):
            tx = cx
            if k == 0 and icon is not None:  # the icon and the first line, centred as one
                tx = cx + lead / 2
                pair = lead + text_width(text_line, SIZE["label"], "sans", 600)
                header_icon(g, icon, cx - pair / 2, y, self.theme)
            g.text(tx, y, text_line, size=SIZE["label"], fill=c.ink, weight=600, anchor="middle")
            y += 15.0
        y += self._default(g, node, cx, y - 9.0)
        if self.full:
            info = self._info(node)
            if info:
                text = ellipsize(info, max(wrap_w, 150.0), small, "mono")
                g.text(cx, y, text, size=small, fill=c.muted, family="mono", anchor="middle")
                y += 14.0
            for note in node.spec.notes:
                if "Σ" in note and node.glyph == "matrix":
                    y += 2.0
                    for text_line in wrap(note, wrap_w, small, "serif", 400):
                        g.text(
                            cx,
                            y,
                            text_line,
                            size=small,
                            fill=c.muted,
                            family="serif",
                            anchor="middle",
                        )
                        y += 14.0
                    break
        return y

    def _info(self, node: NodeView) -> str:
        bound = node.bound if self.inspect else None
        if bound is not None:
            parts = [
                bound.format,
                bound.dtype,
                _human_bytes(bound.nbytes) if bound.nbytes else None,
            ]
            return " · ".join(p for p in parts if p)
        declared = getattr(node.spec, "format", None)
        dtype = getattr(node.spec, "dtype", None)
        return " · ".join(p for p in (declared.upper() if declared else None, dtype) if p)

    # -- data blocks

    def _data(self, node: NodeView, wrap_w: float, tag: str | None) -> _Shape:
        dims = node.dims
        if dims is None or len(dims) == 0:
            return self._plain(
                node, wrap_w, tag, "dimensions not listed" if dims is None else "scalar"
            )
        if node.glyph == "table":
            return self._table(node, wrap_w, tag)
        if node.glyph == "matrix" and len(dims) >= 2:
            return self._flat(node, wrap_w, tag, matrix=True)
        if len(dims) >= 3:
            return self._cuboid(node, wrap_w, tag)
        if len(dims) == 2:
            return self._flat(node, wrap_w, tag, matrix=False)
        return self._line(node, wrap_w, tag)

    def _plain(self, node: NodeView, wrap_w: float, tag: str | None, text: str) -> _Shape:
        c, small = self.theme.colors, SIZE["small"]
        tmp = Group()
        w = max(float(self.fw), text_width(text, small) + 18.0)
        h = round(self.fh * 0.62)
        unknown = node.dims is None  # a scalar has no size to be unknown
        tmp.rect(
            0, 0, w, h, fill=c.card, stroke=c.edge, sw=1.3, rx=2, dash="4 3" if unknown else None
        )
        tmp.text(w / 2, h / 2 + 4, text, size=small, fill=c.muted, anchor="middle")
        self._under(tmp, node, w / 2, h + 16, wrap_w, 0)
        self._status(tmp, node, w + 9, 16)
        self._tag(tmp, tag, w + 5, -10)
        return _finish(
            tmp, port_y=h / 2, port_x=w / 2, span_lr=8, span_tb=w * 0.5,
            lr_in=0, lr_out=0, tb_in=0, node_left=0, node_right=w, node_top=0,
        )  # fmt: skip

    def _line(self, node: NodeView, wrap_w: float, tag: str | None) -> _Shape:
        assert node.dims
        c = self.theme.colors
        dim = node.dims[0]
        info = _chunks(node, dim, self.inspect)
        tmp = Group()
        w, h = float(self.fw), round(self.b * 0.22)
        tmp.rect(0, 0, w, h, fill=c.faint, stroke=None)
        if info and info[0] > 1:
            grid = tmp.group(role="chunk-grid", data={"dim": dim.name})
            for i in range(1, info[0]):
                x = w * i / info[0]
                grid.line(x, 0, x, h, stroke=c.edge, sw=0.8)
        self._edge(tmp, (0, 0), (w, 0), dim)
        self._edge(tmp, (0, h), (w, h), dim)
        self._edge(tmp, (0, 0), (0, h), None if dim.size is None else dim)
        self._edge(tmp, (w, 0), (w, h), None if dim.size is None else dim)
        self._strip(tmp, (w / 2, h + 6), (1.0, 0.0), dim)
        tmp.text(
            w / 2, h + 21, self._label(dim, info), size=SIZE["small"], fill=c.ink, anchor="middle"
        )
        self._under(tmp, node, w / 2, h + 37, wrap_w, 1)
        self._status(tmp, node, w + 9, h / 2)
        self._tag(tmp, tag, w + 5, -10)
        return _finish(
            tmp, port_y=h / 2, port_x=w / 2, span_lr=6, span_tb=w * 0.5,
            lr_in=0, lr_out=0, tb_in=0, node_left=0, node_right=w, node_top=0,
        )  # fmt: skip

    def _table(self, node: NodeView, wrap_w: float, tag: str | None) -> _Shape:
        """A long table: header band, a few row lines, one header mark per dimension."""
        assert node.dims
        c = self.theme.colors
        dims = list(node.dims)
        first = dims[0]
        info = _chunks(node, first, self.inspect)
        w, h, band = float(self.fw), float(self.fh), 14.0
        tmp = Group()
        tmp.rect(0, 0, w, h, fill=c.card)
        tmp.rect(0, 0, w, band, fill=c.faint)
        for k in range(1, 4):
            y = band + (h - band) * k / 4
            tmp.line(0, y, w, y, stroke=c.hair, sw=1.0)
        if info and info[0] > 1:
            grid = tmp.group(role="chunk-grid", data={"dim": first.name})
            for i in range(1, info[0]):
                y = band + (h - band) * i / info[0]
                grid.line(0, y, w, y, stroke=c.edge, sw=0.8)
        tmp.rect(0, 0, w, h, stroke=c.edge, sw=1.3, dash="4 3" if self._dashed else None)
        shown = dims[:5]
        for k, d in enumerate(shown):
            self._strip(tmp, (w * (k + 0.5) / len(shown), band / 2), (1.0, 0.0), d, MARK)
        self._under(tmp, node, w / 2, h + 16, wrap_w, 0)
        self._status(tmp, node, w + 9, 16)
        self._tag(tmp, tag, w + 5, -10)
        return _finish(
            tmp, port_y=h / 2, port_x=w / 2, span_lr=10, span_tb=w * 0.6,
            lr_in=0, lr_out=0, tb_in=0, node_left=0, node_right=w, node_top=0,
        )  # fmt: skip

    def _flat(self, node: NodeView, wrap_w: float, tag: str | None, *, matrix: bool) -> _Shape:
        assert node.dims
        c = self.theme.colors
        d0, d1 = node.dims[0], node.dims[1]
        i0, i1 = _chunks(node, d0, self.inspect), _chunks(node, d1, self.inspect)
        tmp = Group()
        w, h = float(self.fw), float(self.fh)
        tmp.rect(0, 0, w, h, fill=c.card)
        if matrix:
            n = 8
            cw, ch = w / n, h / n
            for i in range(n):
                for j in {i, (3 * i + 1) % n if i % 2 == 0 else i}:
                    tmp.rect(
                        j * cw + 1.5, i * ch + 1.5, cw - 3, ch - 3, fill=c.edge, opacity=0.55, rx=1
                    )
        self._grid_flat(tmp, w, h, d0, d1, i0, i1)
        self._edge(tmp, (0, 0), (w, 0), d1)
        self._edge(tmp, (0, h), (w, h), d1)
        self._edge(tmp, (0, 0), (0, h), d0)
        self._edge(tmp, (w, 0), (w, h), d0)
        self._strip(tmp, (-6, h / 2), (0.0, 1.0), d0)
        self._strip(tmp, (w / 2, h + 6), (1.0, 0.0), d1)
        self._side_label(tmp, d0, i0, -12, h / 2, matrix)
        name1 = f"{d1.symbol} · " if matrix and d1.symbol else ""
        label = self._label(d1, i1)
        if name1:
            label = [Span(name1, fill=c.muted), *label]
        tmp.text(w / 2, h + 21, label, size=SIZE["small"], fill=c.ink, anchor="middle")
        self._under(tmp, node, w / 2, h + 37, wrap_w, 2)
        self._status(tmp, node, w + 9, 16)
        self._tag(tmp, tag, w + 5, -10)
        return _finish(
            tmp, port_y=h / 2, port_x=w / 2, span_lr=10, span_tb=w * 0.6,
            lr_in=-3, lr_out=0, tb_in=0, node_left=0, node_right=w, node_top=0, foot=h,
        )  # fmt: skip

    def _grid_flat(
        self,
        g: Canvas,
        w: float,
        h: float,
        d0: Dim,
        d1: Dim,
        i0: tuple[int, int, int] | None,
        i1: tuple[int, int, int] | None,
    ) -> None:
        c = self.theme.colors
        if i0 and i0[0] > 1:
            grid = g.group(role="chunk-grid", data={"dim": d0.name})
            for i in range(1, i0[0]):
                grid.line(0, h * i / i0[0], w, h * i / i0[0], stroke=c.edge, sw=0.8)
        if i1 and i1[0] > 1:
            grid = g.group(role="chunk-grid", data={"dim": d1.name})
            for i in range(1, i1[0]):
                grid.line(w * i / i1[0], 0, w * i / i1[0], h, stroke=c.edge, sw=0.8)

    def _cuboid(self, node: NodeView, wrap_w: float, tag: str | None) -> _Shape:
        assert node.dims
        c, small = self.theme.colors, SIZE["small"]
        d0, d1, d2 = node.dims[:3]
        infos = [_chunks(node, d, self.inspect) for d in (d0, d1, d2)]
        w, h, dx, dy = float(self.fw), float(self.fh), float(self.dx), float(self.dy)
        tmp = Group()
        tmp.polygon([(0, 0), (w, 0), (w, h), (0, h)], fill=c.card)
        tmp.polygon([(0, 0), (w, 0), (w + dx, -dy), (dx, -dy)], fill=c.faint)
        tmp.polygon([(w, 0), (w + dx, -dy), (w + dx, h - dy), (w, h)], fill=c.hair)
        self._grid_cuboid(tmp, (d0, d1, d2), infos)
        for x in (0.0, w, w + dx):  # edges of the first dimension
            top = 0.0 if x < w + dx else -dy
            self._edge(tmp, (x, top), (x, top + h), d0)
        for y0, xs in ((0.0, 0.0), (h, 0.0), (-dy, dx)):  # edges of the second dimension
            self._edge(tmp, (xs, y0), (xs + w, y0), d1)
        for p in ((0.0, 0.0), (w, 0.0), (w, h)):  # edges of the third dimension
            self._edge(tmp, p, (p[0] + dx, p[1] - dy), d2)
        # bars and labels
        self._strip(tmp, (-6, h / 2), (0.0, 1.0), d0)
        self._strip(tmp, (w / 2, h + 6), (1.0, 0.0), d1)
        length = math.hypot(dx, dy)
        nx, ny = -dy / length, -dx / length
        p = (dx * 0.5 + nx * 6.5, -dy * 0.5 + ny * 6.5)
        self._strip(tmp, p, (dx / length, -dy / length), d2)
        tmp.text(
            p[0] - 6, p[1] - 1.5, self._label(d2, infos[2]), size=small, fill=c.ink, anchor="end"
        )
        self._side_label(tmp, d0, infos[0], -12, h / 2, False)
        tmp.text(w / 2, h + 21, self._label(d1, infos[1]), size=small, fill=c.ink, anchor="middle")
        self._under(tmp, node, (w + dx) / 2, h + 37, wrap_w, 3)
        self._status(tmp, node, w + dx + 9, -dy + h / 2 - 8)
        self._tag(tmp, tag, w + dx + 4, -dy - 8)
        return _finish(
            tmp, port_y=h - 5, port_x=(w + dx) / 2, span_lr=10, span_tb=w * 0.6,
            lr_in=-3, lr_out=0, tb_in=-1, node_left=0, node_right=w + dx, node_top=-dy, foot=h,
        )  # fmt: skip

    def _grid_cuboid(
        self,
        g: Canvas,
        dims: tuple[Dim, Dim, Dim],
        infos: list[tuple[int, int, int] | None],
    ) -> None:
        c = self.theme.colors
        w, h, dx, dy = float(self.fw), float(self.fh), float(self.dx), float(self.dy)
        for k, (dim, info) in enumerate(zip(dims, infos, strict=True)):
            if not info or info[0] < 2:
                continue
            grid = g.group(role="chunk-grid", data={"dim": dim.name})
            for i in range(1, info[0]):
                t = i / info[0]
                segs: list[tuple[Point, Point]]
                if k == 0:  # rows: front and side face
                    segs = [((0, h * t), (w, h * t)), ((w, h * t), (w + dx, h * t - dy))]
                elif k == 1:  # columns: front and top face
                    segs = [((w * t, 0), (w * t, h)), ((w * t, 0), (w * t + dx, -dy))]
                else:  # depth: top and side face
                    segs = [
                        ((dx * t, -dy * t), (w + dx * t, -dy * t)),
                        ((w + dx * t, -dy * t), (w + dx * t, h - dy * t)),
                    ]
                for p, q in segs:
                    grid.line(p[0], p[1], q[0], q[1], stroke=c.edge, sw=0.8)

    # -- external

    def _external(self, node: NodeView, wrap_w: float, tag: str | None) -> _Shape:
        c, small, pad = self.theme.colors, SIZE["small"], 8.0
        system = getattr(node.spec, "system", None)
        room = max(150.0, wrap_w) - 2 * pad - 8
        icon = node_icon(self.icons, node, self.model.spec, glyph=False)
        lead = icon_room(icon, self.theme)
        lines = wrap(node.short, room - lead, SIZE["label"], "sans", 600, 2)
        tag_spans = [Span("external", weight=600)]
        if system:
            tag_spans.append(Span("  " + system, family="mono"))
        dim_lines: list[list[Span]] = []
        if node.dims:
            units = self._dim_units(list(node.dims), lead=False, mark="")
            dim_lines = _pack(units, room, ", ", small)
        widths = [lead + text_width(t, SIZE["label"], "sans", 600) for t in lines]
        widths += [_measure(tag_spans, small), *[_measure(s, small) for s in dim_lines]]
        w = max(150.0, math.ceil(max(widths)) + 2 * pad + 8)
        room = TAG_ROOM if node.id in self.defaults else 0.0
        body = len(lines) * 15 + room + 4 + 14 + len(dim_lines) * 14
        h = pad + body + pad
        tmp = Group()
        external_box(tmp, Box(0, 0, w, h), self.theme)
        y = pad + 11
        header_icon(tmp, icon, pad, y, self.theme)
        for line in lines:
            tmp.text(pad + lead, y, line, size=SIZE["label"], fill=c.ink, weight=600)
            y += 15
        if node.id in self.defaults:
            default_tag(
                tmp, pad, y - 9, self.theme, left=True, word=default_word(self.model, node.id)
            )
        y += room
        y += 1
        tmp.text(pad, y, tag_spans, size=small, fill=c.muted)
        y += 15
        for spans in dim_lines:
            tmp.text(pad, y, spans, size=small, fill=c.muted)
            y += 14
        self._status(tmp, node, w - 14, 18)
        self._tag(tmp, tag, w - 22, -9)
        return _finish(
            tmp, port_y=h / 2, port_x=w / 2, span_lr=h * 0.5, span_tb=w * 0.5,
            lr_in=0, lr_out=0, tb_in=0, node_left=0, node_right=w, node_top=0,
        )  # fmt: skip

    # -- operations

    def _change_words(self, node: NodeView) -> list[list[Span]]:
        theme, c = self.theme, self.theme.colors

        def name(text: str, dim: Dim | None) -> Span:
            fill = dim_ink(theme, dim) if dim is not None else c.muted
            return Span(text, fill=fill, weight=600, family="mono")

        def dim_of(ch: DimChange) -> Dim | None:
            return ch.before or ch.after or node.dim(ch.name)

        changes = node.changed()
        words: list[list[Span]] = []
        for ch in changes:
            if ch.kind == "contract" and ch.into:
                into = node.dim(ch.into) or dim_of(ch)
                words.append(
                    [
                        name(ch.name, dim_of(ch)),
                        Span(" → ", fill=c.muted),
                        name(ch.into, into),
                        *([Span(overlap_suffix(node), fill=c.muted)] if node.overlaps else []),
                    ]
                )
            elif ch.kind == "rename" and ch.into:
                words.append(
                    [
                        name(ch.name, dim_of(ch)),
                        Span(" ⇒ ", fill=c.muted),
                        name(ch.into, node.dim(ch.into)),
                    ]
                )
            elif ch.kind == "select":
                size = ch.after.size if ch.after is not None else None
                tail = f"[{size}]" if self.full and size is not None else "[subset]"
                if node.decided_by(ch.name):
                    tail = " " + select_by_words(self.model, node, ch.name)
                subset = [Span("⊂ ", fill=c.muted)] if node.decided_by(ch.name) else []
                words.append([*subset, name(ch.name, dim_of(ch)), Span(tail, fill=c.muted)])
            elif ch.kind == "drop":
                words.append([name(ch.name, dim_of(ch)), Span(" = one label", fill=c.muted)])
            elif ch.kind == "keep":
                words.append([name(ch.name, dim_of(ch)), Span(" = 1", fill=c.muted)])
        for sign, kind in (("−", "reduce"), ("+", "introduce")):
            names = [ch for ch in changes if ch.kind == kind]
            for k, ch in enumerate(names):
                spans: list[Span] = []
                if k == 0:
                    spans.append(Span(f"{sign} ", fill=c.muted, weight=600))
                spans.append(name(ch.name, dim_of(ch) or node.dim(ch.name)))
                if k < len(names) - 1:
                    spans.append(Span(",", fill=c.muted))
                words.append(spans)
        if node.couples:
            words.append(couples_spans(node, self.theme))
        if broadcast_dims(node):
            words.append(broadcast_spans(node, self.theme))
        return words

    def _notes(self, node: NodeView) -> list[str]:
        notes = [n.strip() for n in node.spec.notes if n.strip()]
        additive = [n for n in notes if "not additive" in n.lower()]
        if not self.full:
            if not additive:
                return []
            pieces = re.split(r"(?<=[.:;])\s+", additive[0])
            kept = [p for p in pieces if "not additive" in p.lower()]
            return [kept[0].rstrip(".:;")] if kept else additive[:1]
        return [*additive, *[n for n in notes if n not in additive]]

    def _unchosen_operation(self, node: NodeView, wrap_w: float) -> _Shape:
        """An alternative the config did not choose: a dashed chip with its title only."""
        c = self.theme.colors
        lines = wrap(node.label, max(wrap_w, 120.0) - 16, SIZE["label"], "sans", 400, 2)
        cw = max(96.0, math.ceil(max(text_width(s, SIZE["label"]) for s in lines)) + 16.0)
        ch = len(lines) * 15.0 + 10.0
        tmp = Group()
        tmp.rect(0, 0, cw, ch, stroke=c.muted, sw=1, rx=5, dash="4 3")
        for i, line in enumerate(lines):
            tmp.text(
                cw / 2, 5 + 11 + i * 15, line, size=SIZE["label"], fill=c.muted, anchor="middle"
            )
        return _finish(
            tmp, port_y=ch / 2, port_x=cw / 2, span_lr=ch * 0.7, span_tb=cw * 0.6,
            lr_in=0, lr_out=0, tb_in=0, node_left=0, node_right=cw, node_top=0,
        )  # fmt: skip

    def _operation(self, node: NodeView, wrap_w: float, tag: str | None) -> _Shape:
        if node.id in self.unchosen:
            return self._unchosen_operation(node, wrap_w)
        c, small = self.theme.colors, SIZE["small"]
        code = getattr(getattr(node.spec, "code", None), "call", None)
        shown = (code or node.label).strip()
        limit = min(MAX_CHIP, max(wrap_w, 120.0))
        lines = _wrap_code(shown, limit - 16, 3)
        cw = max(96.0, math.ceil(max(len(s) for s in lines) * 0.602 * CODE_SIZE) + 16.0)
        ch = len(lines) * 15.0 + 10.0
        tmp = Group()
        tmp.rect(0, 0, cw, ch, fill=c.code_bg, rx=5)
        for i, line in enumerate(lines):
            tmp.text(8, 5 + 11 + i * 15, line, size=CODE_SIZE, fill=c.code_ink, family="mono")
        room = max(limit, cw)
        cx, y = cw / 2, ch + 15.0
        y += self._default(tmp, node, cx, ch + 4.0)  # under the chip: no edge passes there

        def centred(spans: list[Span] | str, size: float, fill: str, **kw: object) -> None:
            nonlocal y
            tmp.text(cx, y, spans, size=size, fill=fill, anchor="middle", **kw)  # type: ignore[arg-type]
            y += size + 3.5

        def centred_line(line: Line, size: float, fill: str) -> None:
            """A line that may hold notation. Tall notation moves its neighbours apart."""
            nonlocal y
            y += max(0.0, line.ascent - size * 0.86)
            line.draw(tmp, cx, y, fill=fill, anchor="middle")
            y += size + 3.5 + max(0.0, line.descent - size * 0.29)

        title = node.label if self.full else node.short
        twin = not self.full and node.id in self._twins  # alike chips need their names
        if title.strip() != shown and ((self.full and code) or twin):
            for line in wrap(title, room, SIZE["label"], "sans", 400, 2):
                centred(line, SIZE["label"], c.ink)
        change = _pack(self._change_words(node), room, "  ", small)
        inline = symbol_piece(node.symbol, fill=c.ink) if self.full and node.symbol else None
        op = getattr(node.spec, "op", None)
        if inline is not None:  # the symbol in notation, then the gloss or the first change
            if op:
                kind = wrap(str(op), max(room - 24.0, 40.0), small, "sans", 400, 3)
                centred_line(Line((inline, text_piece(kind[0], small))), small, c.muted)
                for line in kind[1:]:
                    centred(line, small, c.muted)
            else:
                spans = change[0] if change else []
                first = [_piece(s, small, glue=k > 0) for k, s in enumerate(spans)]
                centred_line(Line((inline, *first)), small, c.muted)
                change = change[1:]
        elif self.full and node.symbol:
            plain = all(ch in "⊕⋈∩" for ch in node.symbol)  # these glyphs are small in serif
            mark = Span(
                node.symbol,
                fill=c.ink,
                weight=700 if plain else 600,
                family="sans" if plain else "serif",
            )
            if op:
                kind = wrap(str(op), max(room - 24.0, 40.0), small, "sans", 400, 3)
                centred([mark, Span("  " + kind[0], fill=c.muted)], small, c.muted)
                for line in kind[1:]:
                    centred(line, small, c.muted)
            elif change:
                change[0] = [mark, Span("  "), *change[0]]
            else:
                change = [[mark]]
        for spans in change:
            centred(spans, small, c.muted)
        for k, note in enumerate(self._notes(node)):
            if k:
                y += NOTE_GAP
            for row in note_lines(note, room, size=small, max_lines=None if self.full else 2):
                centred_line(row, small, c.muted)
        rows = formula_rows(node.spec if self.full else None, room, words_size=12.5, max_lines=3)
        for row in rows:
            centred_line(row, 12.5, c.ink)
        self._status(tmp, node, cw - 2, -3)
        self._tag(tmp, tag, 0, -17)
        return _finish(
            tmp, port_y=ch / 2, port_x=cw / 2, span_lr=ch * 0.7, span_tb=cw * 0.6,
            lr_in=0, lr_out=0, tb_in=0, node_left=0, node_right=cw, node_top=0,
            side=(ch / 2, cw / 2),
        )  # fmt: skip


# ------------------------------------------------------------------ the layout


@dataclass
class _Plan:
    layout: LayeredLayout
    shapes: dict[str, _Shape]
    rank: dict[str, int]
    direction: str
    bands: bool
    frames: bool
    head_pad: float
    block: float
    frame_top: float = FRAME_TOP
    squeeze: float = 1.0
    trunks: list[BundleRoute] = field(default_factory=list)


@register("blocks")
class BlocksLayout(Layout):
    """Array blocks with code on the operations. Best for showing how arrays change.

    Options
    -------
    direction
        ``lr`` or ``tb``, in any case. The default ``lr`` goes left to right. When
        the figure is wider than ``width`` it steps down into rows, and only when
        no rows fit does it turn top to bottom, with a note. ``auto`` means ``lr``.
    legend
        Draw the legend.
    block
        Base edge length of a block in pixels. Every block has the same footprint.
    wrap
        ``auto``, ``stages`` or ``none``. A long flow left to right is cut into
        rows. ``stages`` starts a row at every stage. ``auto`` packs stages into
        rows no wider than the target width when the flow is wider than that.
        ``none`` keeps one row.
    wrap_width
        Target width of the figure for ``wrap="auto"`` when no ``width`` is
        given. Default 1400.
    sides
        ``fixed`` keeps every block at one footprint. ``log10`` draws each array as a
        front plate whose sides are ``decade`` px per factor of 10 of a size, read from
        the plan.
    decade
        Pixels per factor of 10 with ``sides: log10``. Default 40.

    The ``blueprint`` family is native. Under it operations are arrow callouts, words
    are set in capitals and a title block closes the sheet.
    """

    supports = {"flow"}
    families = frozenset({"blueprint"})
    options = {
        "direction": "lr",
        "legend": True,
        "block": 64.0,
        "wrap": "auto",
        "wrap_width": 1400.0,
        "sides": "fixed",
        "decade": 40.0,
    }

    # ------------------------------------------------------------ planning

    def _sides(self) -> str:
        sides = str(self.opt["sides"])
        if sides not in ("fixed", "log10"):
            raise ValueError(f"sides must be 'fixed' or 'log10', not {sides!r}")
        return sides

    def _decade(self) -> float:
        decade = float(self.opt["decade"])
        if not decade > 0:
            raise ValueError("decade must be a positive number of pixels")
        return decade

    def _plan(
        self,
        model: SemanticModel,
        theme: Theme,
        detail: str,
        direction: str,
        block: float,
        wrap_w: float,
        cap: int | None,
        base: dict[str, int],
        target: float | None = None,
        squeeze: float = 1.0,
        gap: float | None = None,
    ) -> _Plan:
        lr = direction == "LR"
        shapes = _Shapes(
            model,
            theme,
            detail,
            block,
            self.icon_resolver(model),
            sides=self._sides(),
            decade=self._decade(),
            caps=theme.family in self.families,
        )
        cluster = _clusters(model)
        tight: set[int] = set()  # rows that continue a chain of the row above
        rank = _split_rows(model, base, cluster, cap, tight) if cap else base
        stages = _stage_ranges(model, rank)
        bands = lr and _bands_possible(model, rank, stages)
        tags = _tag_letters(model, stages) if stages and not bands else {}
        measured = {n.id: shapes.shape(n, wrap_w, tags.get(n.id)) for n in model.nodes}
        nodes = [
            LayerNode(
                n.id,
                measured[n.id].w,
                measured[n.id].h,
                rank=rank[n.id],
                cluster=cluster[n.id],
                anchor=measured[n.id].anchor_lr if lr else measured[n.id].anchor_tb,
                span=measured[n.id].span_lr if lr else measured[n.id].span_tb,
                side=None if lr or not n.is_op else measured[n.id].side,
                mark=None if lr else measured[n.id].foot,
            )
            for n in model.nodes
        ]
        frames = any(c is not None for c in cluster.values())
        head_pad = 40.0 if detail == "full" and any(g.sublabel for _, g, _, _ in stages) else 28.0
        tag_extra = 0.0
        for g in model.groups:
            if g.kind in GROUP_KINDS:
                member_w = [measured[m].w for m in g.members if m in measured]
                if member_w:
                    n_lines = len(_tag_lines(g, max(member_w) + 2 * FRAME_SIDE, detail == "full"))
                    tag_extra = max(tag_extra, TAG_LINE * (n_lines - 1))
        top = FRAME_TOP + tag_extra
        rank_gap = gap if (lr and gap) else 64.0 if lr else 52.0 + (top if frames else 0.0) + 14.0
        extra = dict.fromkeys(tight, TIGHT - rank_gap)  # one straight edge per column
        pad = (top, FRAME_SIDE) if (frames and lr) else (FRAME_SIDE, FRAME_SIDE)
        keep = frame_keeps(model, rank, FRAME_SIDE if lr else top, FRAME_SIDE)
        if detail == "full":  # a straight end for the port name of every input
            keep = port_keeps(model, rank, lr, FRAME_SIDE if lr else top, keep)

        pairs = [(e.source, e.target) for e in model.edges]
        bundles = [] if lr else find_bundles(pairs, rank)  # fans into a grid: one trunk
        bundled = frozenset(e for b in bundles for e in b.edges)

        def run(detached: frozenset[tuple[str, str]] = frozenset()) -> LayeredLayout:
            return layered_layout(
                nodes,
                pairs + align_edges(model, rank),
                direction=direction,
                rank_gap=rank_gap,
                node_gap=30.0 if lr else 26.0,
                extra_gap=extra,
                cluster_pad=pad if frames else (0.0, 0.0),
                squeeze=squeeze,
                columns=columns(model, rank),
                keep=keep,
                detached=detached | bundled,
                orthogonal=True,
            )

        layout = run()
        layout, trunks = route_bundles(layout, bundles)
        if lr and target is not None:
            mode, _ = check_wrap_options(self.opt["wrap"], self.opt["wrap_width"])
            together = []
            for g in model.groups:
                rs = [rank[m] for m in g.members if m in rank]
                if g.kind in GROUP_KINDS and rs and min(rs) < max(rs):
                    together.append((min(rs), max(rs)))
            lead = (head_pad if bands else 0.0) + (top if frames else 0.0) + 14.0
            layout = wrap_flow(
                layout,
                mode=mode,
                target=target,
                stages=[(lo, hi) for _, _, lo, hi in stages] if bands else [],
                together=together,
                lead=lead,
                relayout=run,
                split_from=0.0,
                cut_cost=break_cost(rank, [(a, b, w) for (a, b), w in flow_weights(model).items()]),
            )
        return _Plan(
            layout,
            measured,
            rank,
            direction,
            bands,
            frames,
            head_pad,
            block,
            top,
            squeeze,
            trunks,
        )

    def _arrange(
        self,
        model: SemanticModel,
        theme: Theme,
        detail: str,
        avail: float | None,
        lr_ok: bool = True,
    ) -> _Plan:
        self._sides()
        want = check_direction(self.opt["direction"])
        block = float(self.opt["block"])
        if block < 24:
            raise ValueError("block must be at least 24 pixels")
        if want == "lr" and lr_ok:
            plan = self._arrange_lr(model, theme, detail, avail, block)
            if plan is not None:
                return plan
        plan = self._arrange_as(model, theme, detail, avail, "tb", block, False)
        if _one_row(model, plan.rank):
            return plan
        return self._arrange_as(model, theme, detail, avail, "tb", block, True)  # no room for a row

    def _arrange_lr(
        self, model: SemanticModel, theme: Theme, detail: str, avail: float | None, block: float
    ) -> _Plan | None:
        """Left to right, in one row, then in rows that step down. ``None``: it does not fit."""
        mode, _ = check_wrap_options(self.opt["wrap"], self.opt["wrap_width"])
        if avail is not None and has_tall_layer(_rank_nodes(model, False)):
            return None  # a column that tall reads as a grid
        weights = flow_weights(model)
        fed = {e.target for e in model.edges}
        sources = {n.id for n in model.nodes if n.id not in fed}
        for rows in (False, True):
            if not rows and (avail is None or mode != "auto"):
                continue  # no width, or a wrap mode of its own: one pass that wraps
            if rows and avail is not None:
                plan = pick_row_plan(
                    [(w, g) for w in (MAX_CHIP, 200.0, 175.0, ROW_CHIP) for g in (64.0, 44.0)],
                    lambda size, pull: self._row_plan(
                        model, theme, detail, avail, block, size, pull
                    ),
                    lambda p: p.layout,
                    lambda p: p.layout.width,
                    avail,
                    weights,
                    sources,
                )
                if plan is not None:
                    return plan
                continue
            fits: list[_Plan] = []
            for pull in (False, True):
                plan = self._arrange_as(model, theme, detail, avail, "lr", block, pull, rows)
                if (pull or _one_row(model, plan.rank)) and (
                    avail is None or plan.layout.width <= avail
                ):
                    if avail is None:
                        return plan
                    fits.append(plan)
            if fits:
                return min(
                    fits,
                    key=lambda p: (
                        row_cuts(p.layout, weights, sources),
                        len(layout_rows(p.layout)),
                        p.layout.width,
                    ),
                )
        return None

    def _row_plan(
        self,
        model: SemanticModel,
        theme: Theme,
        detail: str,
        avail: float,
        block: float,
        size: tuple[float, float],
        pull: bool,
    ) -> _Plan | None:
        base = _rank_nodes(model, pull)
        if not pull and not _one_row(model, base):
            return None
        _, wrap_width = check_wrap_options(self.opt["wrap"], self.opt["wrap_width"])
        target = target_width(avail, wrap_width)
        return self._plan(
            model, theme, detail, "LR", block, size[0], None, base, target, gap=size[1]
        )

    def _arrange_as(
        self,
        model: SemanticModel,
        theme: Theme,
        detail: str,
        avail: float | None,
        want: str,
        block: float,
        pull: bool,
        rows: bool = False,
    ) -> _Plan:
        base = _rank_nodes(model, pull)
        _, wrap_width = check_wrap_options(self.opt["wrap"], self.opt["wrap_width"])
        if want == "lr":
            target = target_width(avail, wrap_width) if rows or avail is None else None
            return self._plan(model, theme, detail, "LR", block, MAX_CHIP, None, base, target)
        width = avail if avail is not None else 700.0 - 2 * X0 - 24.0
        width -= 2 * PAD
        counts: dict[int, int] = {}
        for r in base.values():
            counts[r] = counts.get(r, 0) + 1
        k_max = max(counts.values(), default=1)
        for cap in cap_candidates(k_max):
            for scale, shrink in itertools.product((1.0, 0.82, 0.68), (1.0, 0.8, 0.65)):
                size = max(24.0, block * scale)
                cell = min(MAX_CHIP, (width - (cap - 1) * 26.0) / cap) * shrink
                if cell < 150.0:
                    continue
                plan = self._plan(
                    model, theme, detail, "TB", size, cell, cap if cap < k_max else None, base
                )
                if plan.layout.width <= width and (pull or _one_row(model, plan.rank)):
                    return plan
        small = max(24.0, block * 0.68)
        last = self._plan(model, theme, detail, "TB", small, 150.0, 1, base)
        for squeeze in SQUEEZE:  # many long edges: pack their lanes
            if last.layout.width <= width:
                break
            last = self._plan(model, theme, detail, "TB", small, 150.0, 1, base, None, squeeze)
        return last

    # ------------------------------------------------------------ build

    def build(self, model: SemanticModel, *, detail: Detail, theme: Theme) -> Scene:
        avail = None if self.width is None else self.width - (X0 + 24.0)
        room = None if avail is None else avail - 2 * PAD
        plan = self._arrange(model, theme, detail, room)
        scene = snap_icons(_Painter(self, model, theme, detail, plan).paint())
        want_lr = check_direction(self.opt["direction"]) == "lr"
        if want_lr and plan.direction == "LR" and self.width and scene.width > self.width + 1:
            # something beyond the layout, such as a long heading, still overflows
            plan = self._arrange(model, theme, detail, room, lr_ok=False)
            scene = snap_icons(_Painter(self, model, theme, detail, plan).paint())
        if want_lr and plan.direction == "TB":
            warn_top_to_bottom(self.width)
        return scene


def _stage_ranges(
    model: SemanticModel, rank: dict[str, int]
) -> list[tuple[int, GroupView, int, int]]:
    out = []
    for k, g in enumerate(g for g in model.groups if g.kind == "stage"):
        rs = [rank[m] for m in g.members if m in rank]
        if rs:
            out.append((k, g, min(rs), max(rs)))
    return out


def _bands_possible(
    model: SemanticModel, rank: dict[str, int], stages: list[tuple[int, GroupView, int, int]]
) -> bool:
    """True when stage headings can sit above clean, ordered column ranges."""
    if not stages:
        return False
    for idx, (_, g, lo, hi) in enumerate(stages):
        if idx and lo <= stages[idx - 1][3]:
            return False
        members = set(g.members)
        if any(lo <= rank[i] <= hi for i in rank if i not in members):
            return False
    return True


def _tag_letters(
    model: SemanticModel, stages: list[tuple[int, GroupView, int, int]]
) -> dict[str, str]:
    out: dict[str, str] = {}
    for k, g, _, _ in stages:
        letter = _short_tag(g.tag) or chr(97 + k)
        for m in g.members:
            out.setdefault(m, letter)
    return out


# ------------------------------------------------------------------ drawing


class _Painter:
    """Draws a planned figure into a scene."""

    def __init__(
        self, layout: BlocksLayout, model: SemanticModel, theme: Theme, detail: str, plan: _Plan
    ) -> None:
        self.opt = layout.opt
        self.model, self.theme, self.detail, self.plan = model, theme, detail, plan
        self.lr = plan.direction == "LR"
        self.width = layout.width
        self.log = layout._sides() == "log10"
        self.caps = theme.family in layout.families
        self.plan_doc = plan_for(model) if self.log else None
        self.scene = Scene(theme=theme, title=model.title)
        self.final: dict[tuple[str, str], list[Point]] = {}
        self.whole: dict[str, tuple[Box, float]] = {}  # frames that hold all members
        self.member_boxes: dict[str, list[Box]] = {}  # the member boxes of those frames
        self.bracketed = False  # a bracket is drawn, so the key names it
        self.movable: list[tuple[Group, float, float]] = []  # tags and titles that may slide

    def _content_width(self) -> float:
        if self.width is not None:
            return self.width - X0 - 24.0
        return max(self.plan.layout.width + 2 * PAD, 640.0)

    def paint(self) -> Scene:
        model, plan, scene = self.model, self.plan, self.scene
        content_w = self._content_width()
        top = self._title(content_w)
        stages = _stage_ranges(model, plan.rank)
        lead = (
            (plan.head_pad if plan.bands else 0.0) + (plan.frame_top if plan.frames else 0.0) + 14.0
        )
        ox, oy = X0 + PAD, top + lead
        self._offset = (ox, oy)
        boxes = {i: b.moved(ox, oy) for i, b in plan.layout.boxes.items()}
        routes = {
            k: tuple((x + ox, y + oy) for x, y in pts) for k, pts in plan.layout.routes.items()
        }
        bottom = oy + plan.layout.height + PAD
        self._frames(boxes)
        self._edges(routes)
        for node in model.nodes:
            g = scene.group(node=node.id, role="node", title=node.label)
            box = boxes[node.id]
            plan.shapes[node.id].draw(g, box.x, box.y)
        if plan.bands:
            self._headings(stages, boxes, top + 4.0, oy, lead)
        clear_of_edges(scene, self.movable)
        label_edges(scene, self._requests, size=SIZE["small"], fill=self.theme.colors.muted)
        y = bottom + 20.0
        if stages and not plan.bands:
            y = self._stage_key(stages, y)
        y = self._checks_panel(y, content_w)
        if self.log:
            y = self._sheet(y, content_w)
        else:
            if self.opt["legend"]:
                y = legend(scene, X0, y + 4, model.dims, self.theme, content_w, marks=self._marks())
            if model.inspecting:
                y = self._key(y)
        y = self._unused_dims(y, content_w)
        extra = [] if self.log else [NOTICE]
        if plan.squeeze < 1.0:
            extra.append("Long edges are packed close together to fit the width.")
        scale = self._style_sentence() if self.log and self._inspect() else None
        if self.log and scale is None:
            extra.append(self._style_sentence())
        elif not self.log:
            extra.append(
                "Grid lines count chunks, up to 8 along an edge."
                if model.inspecting
                else "No chunks without data."
            )
        footer(
            scene,
            model,
            self.theme,
            x=X0,
            y=y + 6,
            width=content_w,
            detail=self.detail,
            extra=[*extra, *tall_notice(y, content_w + X0 + 24.0)],
            node_notes=True,
            scale=scale,
        )
        scene.meta["layout"] = "blocks"
        scene.meta["direction"] = plan.direction
        data = sum(1 for n in model.nodes if not n.is_op)
        ops = sum(1 for n in model.nodes if n.is_op)
        scene.desc = (
            f"Array blocks of {model.title}: {data} array{'s' if data != 1 else ''} "
            f"and {ops} operation{'s' if ops != 1 else ''} with their code."
        )
        report(scene, model)
        return scene.fit()

    # -- blueprint

    def _inspect(self) -> bool:
        return self.plan_doc is not None and self.plan_doc.mode == "inspect"

    def _shout(self, text: str) -> str:
        return sheet.capitalise(text) if self.caps else text

    def _subtitle(self) -> str:
        decade = f"{float(self.opt['decade']):g}"
        if self._inspect():
            return (
                f"Side length is {decade} px per factor of 10 in size, log scale. "
                "Grid lines at 1, 2 and 5 in each decade. A size of 1 has no length. "
                "Plate area is not size."
            )
        return "Sizes are unknown in concept mode. Every plate has the same sides."

    def _style_sentence(self) -> str:
        if self._inspect():
            return "Side length follows the scale above. Depth lines count dimensions."
        return "Plate size carries no size."

    def _title(self, width: float) -> float:
        """The title, then with ``sides: log10`` the sentence that states the scale."""
        model = self.model
        if not self.log:
            return title_block(
                self.scene, model, self.theme, x=X0, y=40, width=width, detail=self.detail
            )
        spec = model.spec.model_copy(update={"subtitle": self._shout(self._subtitle())})
        shown = dataclasses.replace(model, spec=spec)
        return title_block(self.scene, shown, self.theme, x=X0, y=40, width=width, detail="full")

    def _dimension_key(self, y: float, width: float) -> float:
        """One entry per dimension drawn: its symbol and its name."""
        assert self.plan_doc is not None
        c = self.theme.colors
        plates = self.plan.shapes
        used: list[str] = []
        for step in self.plan_doc.steps:
            for out in step.outputs:
                if out.name in plates:
                    used += [d.name for d in out.dims if d.name not in used]
        by_name = {d.name: d for d in self.plan_doc.dims}
        units = []
        for name in used:
            found = by_name.get(name)
            sym = found.symbol if found is not None and found.symbol else name
            units.append([Span(sym, italic=True, family="math"), Span(f" {name}", family="mono")])
        if not units:
            return y
        g = self.scene.group(role="legend")
        head = self._shout("Dimensions")
        lead = text_width(head, SIZE["small"], "sans", 700) + 12
        lines = _pack(units, max(width - lead, 160.0), "   ", SIZE["small"])
        g.text(X0, y + 14, head, size=SIZE["small"], fill=c.muted, weight=700)
        for k, line in enumerate(lines):
            g.text(X0 + lead, y + 14 + 15 * k, line, size=SIZE["small"], fill=c.muted)
        return y + 20 + 15 * (len(lines) - 1)

    def _sheet(self, y: float, width: float) -> float:
        """The dimension key at the left and, with the blueprint family, the title block."""
        assert self.plan_doc is not None
        tb_w = sheet.TB_W
        beside = width >= tb_w + 360.0
        key_w = width - tb_w - 32.0 if beside and self.caps else width
        end = y
        if self.opt["legend"]:
            end = self._dimension_key(y + 4, key_w)
        if self.caps:
            top = y + 8 if beside else end + 8
            x = X0 + width - tb_w if beside else X0
            sheet.draw(self.scene, self.theme, self.model, self.plan_doc, x, top, tb_w, caps=True)
            end = max(end, top + sheet.height(self.model, self.plan_doc, tb_w, caps=True))
        return end

    def _marks(self) -> list[str]:
        model = self.model
        marks = ["data"]
        if any(n.is_external for n in model.nodes):
            marks.append("external")
        kinds = {g.kind for g in model.groups}
        marks += [k for k in GROUP_KINDS if k in kinds]
        if self.bracketed:
            marks.append("bracket")
        if self.detail == "full":
            marks.append("unknown")
        if model.inspecting:
            marks.append("status")
        return marks

    def _key(self, y: float) -> float:
        """The key of the three size styles, drawn in inspect mode."""
        c = self.theme.colors
        g = self.scene.group(role="legend")
        spans = size_key_spans(self.theme)
        g.text(X0, y + 14, spans, size=SIZE["small"], fill=c.muted)
        return y + 22

    def _unused_dims(self, y: float, width: float) -> float:
        used = {d.name for n in self.model.nodes for d in n.dims or ()}
        used |= {c.name for n in self.model.nodes for c in n.changes}
        used |= {c.into for n in self.model.nodes for c in n.changes if c.into}
        rest = [d for d in self.model.dims if d.name not in used]
        if not rest:
            return y
        spans = [Span("Also named in the spec  ", fill=self.theme.colors.muted)]
        for span in dim_spans(rest, self.theme, sizes=False, sep=", "):
            spans.append(
                Span(span.text, span.fill, span.weight, None, "mono" if span.weight else None)
            )
        g = self.scene.group(role="legend")
        lines = _pack([[s] for s in spans[1:]], width - 150, "", SIZE["small"])
        g.text(X0, y + 14, [spans[0], *(lines[0] if lines else [])], size=SIZE["small"],
               fill=self.theme.colors.muted)  # fmt: skip
        for k, line in enumerate(lines[1:], 1):
            g.text(
                X0 + 150, y + 14 + k * 14, line, size=SIZE["small"], fill=self.theme.colors.muted
            )
        return y + 18 + 14 * max(0, len(lines) - 1)

    # -- stages

    def _headings(
        self,
        stages: list[tuple[int, GroupView, int, int]],
        boxes: dict[str, Box],
        y: float,
        oy: float = 0.0,
        lead: float = 0.0,
    ) -> None:
        c = self.theme.colors
        layout, rank = self.plan.layout, self.plan.rank
        rows = layout_rows(layout)
        entries: list[tuple[int, GroupView, float, float, bool, int]] = []
        for k, g, lo, hi in stages:
            for row, a, z, first in stage_pieces(layout, lo, hi):
                members = [boxes[m] for m in g.members if m in boxes and a <= rank[m] <= z]
                if members:
                    xs = (min(b.x for b in members) - 6, max(b.x2 for b in members) + 6)
                    entries.append((k, g, xs[0], xs[1], first, row))
        for n, (k, g, x_lo, x_hi, first, row) in enumerate(entries):
            same = n + 1 < len(entries) and entries[n + 1][5] == row
            limit = (entries[n + 1][2] - 14 if same else x_hi + 200) - x_lo
            limit = max(limit, x_hi - x_lo)
            tag = _short_tag(g.tag) or chr(97 + k)
            shown = self._shout(g.title if first else f"{g.title} (continued)")
            title = ellipsize(
                shown, limit - text_width(f"{tag}  ", 12, "sans", 700), 12, "sans", 600
            )
            top = y if row == 0 else oy + rows[row].top - lead + 4.0
            grp = self.scene.group(role="stage-heading", data={"stage": g.id})
            grp.title = g.title
            grp.text(
                x_lo,
                top + 14,
                [Span(f"{tag}  ", weight=700), Span(title)],
                size=12.0,
                fill=c.ink,
                weight=600,
            )
            grp.line(x_lo, top + 22, max(x_hi, x_lo + 24), top + 22, stroke=c.hair, sw=1.2)
            if g.sublabel and self.detail == "full" and first:
                grp.text(
                    x_lo,
                    top + 36,
                    ellipsize(g.sublabel, limit, SIZE["small"], "mono"),
                    size=SIZE["small"],
                    fill=c.muted,
                    family="mono",
                )
            right = max(x_hi, x_lo + limit)
            self.movable.append((gather_texts(grp, "stage-title"), x_lo, right))

    def _stage_key(self, stages: list[tuple[int, GroupView, int, int]], y: float) -> float:
        c = self.theme.colors
        g = self.scene.group(role="stage-key")
        x, size, width = X0, SIZE["small"], self._content_width()
        g.text(x, y, "Stages", size=size, fill=c.muted, weight=700)
        x += text_width("Stages", size, "sans", 700) + 12
        for k, grp, _, _ in stages:
            spans = [
                Span(f"{_short_tag(grp.tag) or chr(97 + k)}  ", fill=c.ink, weight=700),
                Span(grp.title, fill=c.muted),
            ]
            w = _measure(spans) + 18
            if x > X0 + 60 and x + w > X0 + width:
                x, y = X0, y + size + 9
            if x + w > X0 + width:  # one entry wider than the line: wrap its title
                head = f"{_short_tag(grp.tag) or chr(97 + k)}  "
                lead = text_width(head, size, "sans", 700)
                lines = wrap(grp.title, max(X0 + width - x - lead, 40.0), size)
                g.text(
                    x,
                    y,
                    [Span(head, fill=c.ink, weight=700), Span(lines[0])],
                    size=size,
                    fill=c.muted,
                )
                for extra in lines[1:]:
                    y += size + 3
                    g.text(x + lead, y, extra, size=size, fill=c.muted)
                x += w
                continue
            g.text(x, y, spans, size=size, fill=c.muted)
            x += w
        return y + 18

    # -- groups

    def _union(self, boxes: list[Box]) -> Box:
        out = boxes[0]
        for b in boxes[1:]:
            out = out.union(b)
        return out

    def _frame_box(self, ids: list[str], boxes: dict[str, Box], group: GroupView) -> Box | None:
        union = self._union([boxes[i] for i in ids])
        lines = _tag_lines(group, union.w + 2 * FRAME_SIDE, self.detail == "full")
        top = FRAME_TOP + TAG_LINE * (len(lines) - 1)
        box = Box(
            union.x - FRAME_SIDE,
            union.y - top,
            union.w + 2 * FRAME_SIDE,
            union.h + top + FRAME_SIDE,
        )
        others = [b for i, b in boxes.items() if i not in group.members]
        return None if any(box.overlaps(b) for b in others) else box

    def _frames(self, boxes: dict[str, Box]) -> None:
        found: list[tuple[float, GroupView, list[str], Box]] = []
        for g in self.model.groups:
            if g.kind not in GROUP_KINDS:
                continue
            ids = [m for m in g.members if m in boxes]
            if not ids:
                continue
            whole = self._frame_box(ids, boxes, g)
            if whole is not None:
                found.append((-whole.w * whole.h, g, ids, whole))
                if len(ids) == len(g.members):
                    lines = _tag_lines(g, whole.w, self.detail == "full")
                    self.whole[g.id] = (whole, FRAME_TOP + TAG_LINE * (len(lines) - 1))
                    self.member_boxes[g.id] = [boxes[i] for i in ids]
                continue
            by_rank: dict[int, list[str]] = {}
            for m in ids:
                by_rank.setdefault(self.plan.rank[m], []).append(m)
            for part in by_rank.values():
                box = self._frame_box(part, boxes, g)
                if box is not None:
                    found.append((-box.w * box.h, g, part, box))
        found.sort(key=lambda f: f[0])
        for _, g, ids, box in found:
            lines = _tag_lines(g, box.w, self.detail == "full")
            frame = _draw_frame(self.scene, box, g.kind, self.theme, lines, plain=self.caps)
            tag = next(c for c in frame.children if isinstance(c, Group))
            self.movable.append((tag, box.x + 8, box.x2 - 8))
            frame.title = f"{GROUP_WORDS[g.kind]}: {g.title}"
            if g.kind == "one_of" and len(ids) > 1:
                order = sorted(
                    ids, key=lambda i: (self.plan.rank[i], boxes[i].y if self.lr else boxes[i].x)
                )
                for a, b in itertools.pairwise(order):
                    self._separator(frame, box, a, b, boxes)

    def _separator(self, frame: Canvas, box: Box, a: str, b: str, boxes: dict[str, Box]) -> None:
        ba, bb = boxes[a], boxes[b]
        if self.plan.rank[a] == self.plan.rank[b] and not self.lr:
            top = min(ba.y, bb.y) - 4
            bottom = max(ba.y2, bb.y2) + 4
            or_separator(frame, (ba.x2 + bb.x) / 2, top, bottom, self.theme)
        else:
            lo, hi = sorted((ba.y2, bb.y)) if self.lr else (ba.y2, bb.y)
            or_separator(frame, (lo + hi) / 2, box.x + 8, box.x2 - 8, self.theme, horizontal=True)

    # -- edges

    def _stubs(
        self,
        key: tuple[str, str],
        pts: list[Point],
        *,
        head: bool = True,
        tail: bool = True,
    ) -> list[Point]:
        shapes = self.plan.shapes
        src, dst = shapes[key[0]], shapes[key[1]]
        if self.lr:
            if src.lr_out and head:
                pts.insert(0, (pts[0][0] - src.lr_out, pts[0][1]))
            if dst.lr_in and tail:
                pts.append((pts[-1][0] + dst.lr_in, pts[-1][1]))
        elif dst.tb_in and tail:
            pts.append((pts[-1][0], pts[-1][1] + dst.tb_in))
        return pts

    def _edges(self, routes: dict[tuple[str, str], tuple[Point, ...]]) -> None:
        merges = plan_merges(self.model)
        merged = frame_edges(
            merges, self.whole, routes, self.plan.direction, members=self.member_boxes
        )
        self.bracketed = bool(merged)
        hidden = hidden_pairs(merged)
        between = self.plan.layout.entries  # edges between rows
        self._requests: list[EdgeLabel] = []
        ox, oy = self._offset
        shapes = self.plan.shapes
        for trunk in self.plan.trunks:  # a fan into a grid: one trunk, one drop per edge
            draw_bundle(
                self.scene,
                moved_bundle(trunk, ox, oy),
                self.theme,
                head=HEAD_SIZE,
                stub=lambda node: shapes[node].tb_in,
            )
            hidden = hidden | set(trunk.bundle.edges)
        for e in self.model.edges:
            key = (e.source, e.target)
            if key in hidden:
                continue
            pts = self._stubs(key, list(routes[key]))
            self.final[key] = pts
            g = self.scene.group(role="edge", data={"source": e.source, "target": e.target})
            g.title = f"{e.source} to {e.target}"
            into_callout = self.caps and self.model.node(e.target).is_op
            self._stroke(g, pts, self._dash(e.kind), head=not into_callout)
            name = self.model.node(e.source).short
            self._request(g, pts[-1], e.port, name, key in between, e.source, e.target)
        for fe in merged:
            m = fe.merged
            member = m.pairs[0][1] if m.incoming else m.pairs[0][0]
            key = (m.outside, member) if m.incoming else (member, m.outside)
            pts = self._stubs(key, list(fe.points), head=m.incoming, tail=not m.incoming)
            for p in m.pairs:
                self.final[p] = pts
            g = self.scene.group(role="edge", data=m.data())
            g.title = f"{m.source} to {m.target}"
            self._stroke(g, pts, self._dash(m.kind))
            draw_bracket(g, fe, self.theme, self.lr)
            title = next((x.title for x in self.model.groups if x.id == m.group), m.group)
            name = self.model.node(m.outside).short if m.incoming else title
            self._request(g, pts[-1], m.port, name, fe.rep in between, m.source, m.target)

    def _request(
        self,
        g: Group,
        tip: Point,
        port: str | None,
        name: str,
        between: bool,
        source: str,
        target: str,
    ) -> None:
        """Ask for the label of a drawn edge: its port."""
        data = {"source": source, "target": target}
        if port and (self.detail == "full" or between):
            self._requests.append(EdgeLabel(g, tip, port, "port", {**data, "port": port}))
        # a wire between rows runs unbroken from its source: it needs no name of the source

    def _dash(self, kind: str) -> str | None:
        if self.caps:  # a dash means an unknown size in this family. No other mark is dashed
            return None
        return {"reference": "5 4", "control": "1.5 3.5"}.get(kind)

    def _stroke(self, g: Group, pts: list[Point], dash: str | None, *, head: bool = True) -> None:
        c = self.theme.colors
        ink = c.ink if self.caps else c.edge
        d = route_path(pts, self.plan.direction, trim=HEAD_SIZE * 0.8 if head else 0.0)
        g.path(d, stroke=ink, sw=1.25, dash=dash, cap="butt" if dash else "round")
        if head:
            x, y = pts[-1]
            g.arrow_head(x, y, route_angle(pts), fill=ink, size=HEAD_SIZE)

    # -- checks

    def _checks_panel(self, y: float, width: float) -> float:
        checks = list(self.model.checks) if self.model.inspecting else []
        if not checks:
            return y
        c = self.theme.colors
        cols = 2 if width >= 640 and len(checks) > 1 else 1
        col_w = (width - 24 - (cols - 1) * 16) / cols
        per = math.ceil(len(checks) / cols)
        columns = [checks[i * per : (i + 1) * per] for i in range(cols)]
        rows = [[(ck, *self._check_lines(ck, col_w)) for ck in col] for col in columns]
        body = max(
            (
                sum(len(lines) * 15.0 + 10.0 + 13.0 * len(under) for _, lines, under in col)
                for col in rows
            ),
            default=0.0,
        )
        h = 44 + body + 4
        g = self.scene.group(role="panel", title="Checks")
        g.rect(X0, y, width, h, fill=c.card, stroke=c.hair, sw=1, rx=4)
        g.text(X0 + 12, y + 21, "Checks", size=SIZE["heading"], fill=c.ink, weight=600)
        for k, col in enumerate(rows):
            cx, cy = X0 + 12 + k * (col_w + 16), y + 44
            for ck, lines, under in col:
                self._check_row(g, ck, lines, under, cx, cy)
                cy += len(lines) * 15.0 + 10.0 + 13.0 * len(under)
        return y + h + 20.0

    def _check_lines(self, ck: Check, width: float) -> tuple[list[str], list[list[Span]]]:
        """Label lines and the lines under the label."""
        small = SIZE["small"]
        lines = wrap(ck.label, width - 24, SIZE["label"], "sans", 400)
        head = Span(ellipsize(ck.node or "flow", width - 24, small, "mono"), family="mono")
        under = [[head]]
        if ck.detail and self.detail == "full":
            if _measure([head, Span("  " + ck.detail)]) <= width - 24:
                under = [[head, Span("  " + ck.detail)]]
            else:
                under += [[Span(t)] for t in wrap(ck.detail, width - 24, small, max_lines=3)]
        return lines, under

    def _check_row(
        self,
        g: Group,
        ck: Check,
        lines: list[str],
        under: list[list[Span]],
        x: float,
        y: float,
    ) -> None:
        c = self.theme.colors
        status_mark(g, x + 7, y - 4, ck.status, self.theme, r=6.5)
        for i, line in enumerate(lines):
            g.text(x + 24, y + i * 15, line, size=SIZE["label"], fill=c.ink)
        for i, spans in enumerate(under):
            g.text(x + 24, y + len(lines) * 15 + i * 13, spans, size=SIZE["small"], fill=c.muted)
