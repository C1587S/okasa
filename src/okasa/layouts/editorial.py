"""Editorial flow figure: lettered stage panels, free glyphs and a shape ledger.

This is the figure for a methods section. Glyphs stand free, without cards.
Each stage is a panel with a letter, a heading and a rule over its columns.
Operations are circles with the change of dimensions under them. A ledger below
the figure lists the size of every dimension on every data node. The figure
flows left to right, or top to bottom when it must fit a narrow width.
"""

from __future__ import annotations

import itertools
import math
import os
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from okasa.layouts import Detail, Layout, register
from okasa.scene.labels import EdgeLabel, clear_of_edges, gather_texts, label_edges
from okasa.scene.layered import (
    LayeredLayout,
    LayerNode,
    Point,
    layered_layout,
    route_angle,
    route_path,
)
from okasa.scene.notation import formula_rows, note_lines, report, stack, symbol_mark
from okasa.scene.parts import (
    ICON_SIZE,
    SIZE,
    broadcast_spans,
    couples_spans,
    default_members,
    default_tag,
    default_tag_size,
    default_word,
    dim_ink,
    dim_spans,
    external_box,
    footer,
    header_icon,
    icon_room,
    legend,
    node_icon,
    op_symbol,
    or_separator,
    paragraph,
    size_key_spans,
    size_span,
    size_state,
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
from okasa.semantics.model import Check, Dim, GroupView, NodeView, SemanticModel
from okasa.semantics.stepwords import broadcast_dims, overlap_suffix, select_by_words
from okasa.themes import Theme

if TYPE_CHECKING:
    from okasa.icons import Icon

__all__ = ["EditorialLayout"]

X0 = 32.0  # left margin
PAD = 14.0  # room around the figure for frames
WIDE_GLYPH = (96.0, 72.0)
NARROW_GLYPH = (72.0, 54.0)
LR_TEXT = 176.0  # width of the text column of a data node, left to right
LR_OP = 196.0
TB_MAX = 236.0
OP_RADIUS = 14.0
FRAME_TOP = 24.0
FRAME_SIDE = 10.0
HEAD_SIZE = 6.5
SMALL = SIZE["small"]
GROUP_KINDS = ("one_of", "each_of")
SQUEEZE_NOTE = "Long edges are packed close together to fit the width."
GROUP_WORDS = {"one_of": "one of", "each_of": "each of"}
DOT = "·"
HEADING_CAP = 360.0
NOTE_GAP = 4.0
BRACKET_ROOM = 12.0  # room above a frame, top to bottom, for the bracket of its edges
TAG_ROOM = 19.0  # height of the line that holds the tag of a default member
TIGHT = 26.0  # gap above a row of a grid that only continues the chains of the row above
TAG_LINE = 13.0
STATUS_WORDS = {"ok": "ok", "warn": "warning", "fail": "failed", "unknown": "not checked"}
ROW = 17.0  # height of a ledger row

Spans = list[Span]


# ------------------------------------------------------------------ frame tags


def _tag_lines(g: GroupView, width: float, full: bool) -> list[str]:
    """The tag of a frame, wrapped to the frame width. The text is never cut."""
    parts = [GROUP_WORDS[g.kind]]
    if g.label:
        parts.append(g.title)
    if g.sublabel and full:
        parts.append(g.sublabel)
    lines = wrap(" · ".join(parts), max(width - 20, 20.0), SIZE["small"])
    return [ln[2:] if k and ln.startswith("· ") else ln for k, ln in enumerate(lines)]


def _draw_frame(scene: Scene, box: Box, kind: str, theme: Theme, lines: list[str]) -> Group:
    """Draw an ``one_of`` (dashed) or ``each_of`` (solid) frame with its wrapped tag."""
    c = theme.colors
    g = scene.group(role="group", data={"kind": kind})
    dashed = kind == "one_of"
    g.rect(
        box.x,
        box.y,
        box.w,
        box.h,
        stroke=c.muted if dashed else c.edge,
        sw=1,
        rx=6,
        dash="5 4" if dashed else None,
    )
    tag = g.group(role="frame-tag")
    for i, line in enumerate(lines):
        tag.text(box.x + 10, box.y + 16 + i * TAG_LINE, line, size=SIZE["small"], fill=c.muted)
    return g


# ------------------------------------------------------------------ ranks


def _rank_nodes(model: SemanticModel, pull: bool = False) -> tuple[dict[str, int], bool]:
    """Assign layers. Return them with a flag that says whether stages follow each other.

    A layer is the longest path from a source. Two rules refine it when they
    can hold. A stage never shares a layer with an earlier stage. The members
    of one ``one_of`` or ``each_of`` group share a layer. Sources then move to
    the layer before their first consumer.
    """
    order = [n.id for n in model.nodes]
    preds: dict[str, list[str]] = {i: [] for i in order}
    succs: dict[str, list[str]] = {i: [] for i in order}
    for e in model.edges:
        preds[e.target].append(e.source)
        succs[e.source].append(e.target)
    stages = [g for g in model.groups if g.kind == "stage"]
    stage_of: dict[str, int] = {}
    for k, g in enumerate(stages):
        for m in g.members:
            stage_of.setdefault(m, k)
    mates = [
        [m for m in g.members if m in preds]
        for g in model.groups
        if g.kind in GROUP_KINDS and not _linked(g, succs)
    ]
    rank: dict[str, int] = {}
    use_stage = True
    for use_stage, use_mates in ((True, True), (False, True), (False, False)):
        found = _settle(order, preds, stage_of, len(stages), mates if use_mates else [], use_stage)
        if found is not None:
            rank = found
            break
    else:  # pragma: no cover - the last attempt always converges
        raise AssertionError("ranking failed")
    if pull:  # inputs that cannot share one row sit next to their first consumer
        _pull_sources(order, rank, succs, preds, stage_of if use_stage else {}, mates)
    return rank, use_stage and bool(stages)


def _linked(group: GroupView, succs: dict[str, list[str]]) -> bool:
    members = set(group.members)
    return any(s in members for m in group.members for s in succs.get(m, ()))


def _settle(
    order: list[str],
    preds: dict[str, list[str]],
    stage_of: dict[str, int],
    n_stages: int,
    mates: list[list[str]],
    use_stage: bool,
) -> dict[str, int] | None:
    rank = dict.fromkeys(order, 0)
    for _ in range(4 * len(order) + 20):
        changed = False
        lows = [0] * max(n_stages, 1)
        if use_stage:
            top = -1
            for k in range(n_stages):
                lows[k] = top + 1
                members = [rank[i] for i in order if stage_of.get(i) == k]
                if members:
                    top = max(top, max(members))
        for i in order:
            value = max((rank[p] + 1 for p in preds[i]), default=0)
            if use_stage and i in stage_of:
                value = max(value, lows[stage_of[i]])
            if value > rank[i]:
                rank[i], changed = value, True
        for group in mates:
            top_rank = max((rank[i] for i in group), default=0)
            for i in group:
                if rank[i] < top_rank:
                    rank[i], changed = top_rank, True
        if not changed:
            return rank
    return None


def _pull_sources(
    order: list[str],
    rank: dict[str, int],
    succs: dict[str, list[str]],
    preds: dict[str, list[str]],
    stage_of: dict[str, int],
    mates: list[list[str]],
) -> None:
    grouped = {i for g in mates for i in g}
    last: dict[int, int] = {}
    for i in order:
        if i in stage_of:
            last[stage_of[i]] = max(last.get(stage_of[i], 0), rank[i])
    for i in order:
        if preds[i] or not succs[i] or i in grouped:
            continue
        target = min(rank[s] for s in succs[i]) - 1
        if i in stage_of:
            target = min(target, last[stage_of[i]])
        rank[i] = max(rank[i], target)


def _stage_ranges(model: SemanticModel, rank: dict[str, int]) -> list[tuple[GroupView, int, int]]:
    out = []
    for g in model.groups:
        if g.kind == "stage":
            rs = [rank[m] for m in g.members if m in rank]
            if rs:
                out.append((g, min(rs), max(rs)))
    return out


def _panels_possible(model: SemanticModel, rank: dict[str, int], ordered: bool) -> bool:
    """True when the column ranges of the stages are separate and hold only their members."""
    ranges = _stage_ranges(model, rank)
    if not ordered or not ranges:
        return False
    for k, (g, lo, hi) in enumerate(ranges):
        if k and lo <= ranges[k - 1][2]:
            return False
        members = set(g.members)
        if any(lo <= rank[i] <= hi for i in rank if i not in members):
            return False
    return True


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


def _fitting_title(title: str, first: bool, room: float, size: float) -> str:
    """A stage heading that fits ``room``. A later piece of a stage says it continues."""
    if first:
        return title
    for text in (f"{title} (continued)", title, "(continued)"):
        if text_width(text, size, "sans", 600) <= room:
            return text
    return title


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


def _letter(group: GroupView, index: int) -> str:
    return ellipsize(group.tag, 40.0, 15, "sans", 600) if group.tag else chr(97 + index % 26)


def _heading_width(group: GroupView, index: int, full: bool) -> float:
    head = text_width(f"{_letter(group, index)}  ", 15, "sans", 600)
    head += text_width(group.title, SIZE["heading"], "sans", 600)
    if group.sublabel and full:
        head = max(head, text_width(group.sublabel, SMALL, "mono"))
    return min(head, HEADING_CAP)  # a far longer heading is cut


# ------------------------------------------------------------------ shapes


@dataclass
class _Shape:
    """A measured node. ``draw`` paints it with its top left corner at (x, y)."""

    w: float
    h: float
    draw: Callable[[Group, float, float], None]
    anchor: float | None = None  # port line from the top, left to right
    span: float | None = None
    body: float = 0.0  # width of the part that edges touch, left to right
    tag_at: tuple[float, float] = (0.0, 0.0)


def _measure(spans: Spans, family: str = "sans") -> float:
    return Text(0, 0, tuple(spans), SMALL, family=family).width


def _flow(words: list[tuple[Spans, bool]], width: float) -> list[Spans]:
    """Fill words into lines no wider than ``width``. A flag asks for a wider gap."""
    lines: list[Spans] = []
    current: Spans = []
    for spans, wide in words:
        gap = [Span("  " if wide else " ")] if current else []
        if current and _measure(current + gap + spans) > width:
            lines.append(current)
            current, gap = [], []
        current = current + gap + spans
    if current:
        lines.append(current)
    return lines


class _Shapes:
    """Measures and draws the nodes of one figure."""

    def __init__(
        self,
        model: SemanticModel,
        theme: Theme,
        detail: str,
        icons: Callable[[NodeView], Icon | None] | None = None,
    ) -> None:
        self.model, self.theme, self.detail = model, theme, detail
        self.icons = icons  # None: no pack was chosen, so no node draws an icon
        self.full = detail == "full"
        self.inspect = model.mode == "inspect"
        self.top = 9.0
        self._cache: dict[tuple[str, float, float, float, float], _Shape] = {}
        self.defaults = default_members(model)
        self.unchosen = unchosen_members(model)
        # every operation of a group with a default keeps room for the tag, so they line up
        self.roomy = {
            m
            for g in model.groups
            if g.kind == "one_of" and g.default in self.defaults
            for m in g.members
        }

    def reserve_tags(self) -> None:
        """Make room above every node for a stage letter."""
        self.top = 19.0
        self._cache.clear()

    def shape(
        self, node: NodeView, text_w: float, op_w: float, glyph: tuple[float, float]
    ) -> _Shape:
        key = (node.id, text_w, op_w, glyph[0], glyph[1])
        if key not in self._cache:
            if node.is_op:
                self._cache[key] = self._operation(node, op_w)
            elif node.is_external:
                self._cache[key] = self._external(node, text_w)
            else:
                self._cache[key] = self._data(node, text_w, glyph)
        return self._cache[key]

    def word_floor(self) -> float:
        """Least text width that keeps the longest word of a title, and a system name, whole."""
        need = 0.0
        for n in self.model.nodes:
            if n.is_op:
                continue
            for w in n.short.split():
                need = max(need, text_width(w, SIZE["label"], "sans", 400) + 4.0)
            system = getattr(n.spec, "system", None)
            if n.is_external and system:
                need = max(need, text_width(system, SMALL, "mono") + 16.0)
        return need

    def floor_width(self) -> float:
        """Width of the widest dimension word, the least width of a text column."""
        widest = 0.0
        for n in self.model.nodes:
            for d in n.dims or ():
                label = f"{d.name} {d.size_text}" if self.full else d.name
                widest = max(widest, text_width(label, SMALL, "mono", 600))
        return max(110.0, widest + 8)

    # -- shared pieces

    def _dim_lines(self, dims: tuple[Dim, ...], width: float) -> list[Spans]:
        lines: list[list[Dim]] = []
        current: list[Dim] = []
        for d in dims:
            trial = [*current, d]
            if (
                current
                and _measure(
                    dim_spans(trial, self.theme, sizes=self.full, inspect=self.inspect), "mono"
                )
                > width
            ):
                lines.append(current)
                current = [d]
            else:
                current = trial
        if current:
            lines.append(current)
        return [
            dim_spans(line, self.theme, sizes=self.full, inspect=self.inspect) for line in lines
        ]

    def _axes(self, node: NodeView) -> list[Spans]:
        """Two lines that label the axes of a matrix: index and dimension name."""
        c = self.theme.colors
        out: list[Spans] = []
        for word, dim in zip(("rows", "cols"), (node.dims or ())[:2], strict=False):
            spans = [Span(f"{word} ", fill=c.muted)]
            if dim.symbol:
                spans.append(Span(f"{dim.symbol} {DOT} ", fill=c.ink))
            spans.append(Span(dim.name, fill=dim_ink(self.theme, dim), weight=600))
            if self.full:
                spans.append(size_span(dim, self.theme, self.inspect))
            out.append(spans)
        return out

    def _dim_block(self, node: NodeView, width: float) -> list[Spans]:
        c = self.theme.colors
        if node.dims is None:
            return [[Span("dimensions not listed", fill=c.muted)]]
        if not node.dims:
            return []
        if node.glyph == "matrix" and len(node.dims) >= 2:
            return [*self._axes(node), *self._dim_lines(node.dims[2:], width)]
        return self._dim_lines(node.dims, width)

    def _normalization(self, node: NodeView, width: float) -> list[str]:
        """The statement of the normalization axis of a weight matrix."""
        spec = node.spec
        if node.glyph != "matrix" or getattr(spec, "normalization", None) is None:
            return []
        if self.full:
            for note in spec.notes:
                if "Σ" in note:
                    return wrap(note, width, 12.5, "serif", 400, 2)
        word = "source" if spec.normalization == "per_source" else "destination"  # type: ignore[union-attr]
        return [f"normalized per {word}"]

    def _status(
        self, g: Group, node: NodeView, cx: float, cy: float, limit: float | None = None
    ) -> None:
        """Draw the status mark with its word, to its right when it fits, else under it.

        ``limit`` is the right edge the word may reach.
        """
        if not (self.inspect and node.status is not None):
            return
        status_mark(g, cx, cy, node.status, self.theme)
        word = STATUS_WORDS[node.status]
        fill = self.theme.colors.muted
        edge = limit if limit is not None else cx + 9 + text_width(word, SMALL)
        if cx + 9 + text_width(word, SMALL) <= edge:
            g.text(cx + 9, cy + 4, word, size=SMALL, fill=fill)
        else:
            g.text(edge, cy + 18, word, size=SMALL, fill=fill, anchor="end")

    def _default(self, g: Group, node: NodeView, cx: float, y: float) -> None:
        """The tag of a default member, centred under its name. No edge passes there."""
        if node.id in self.defaults:
            word = default_word(self.model, node.id)
            tw, _ = default_tag_size(word)
            default_tag(g, cx - tw / 2, y, self.theme, left=True, word=word)

    def _lines_text(
        self, g: Group, cx: float, y: float, lines: list[Spans], step: float, **style: object
    ) -> float:
        for i, spans in enumerate(lines):
            g.text(cx, y + i * step, spans, anchor="middle", **style)  # type: ignore[arg-type]
        return y + len(lines) * step

    # -- data

    def _data(self, node: NodeView, text_w: float, glyph: tuple[float, float]) -> _Shape:
        c = self.theme.colors
        icon = node_icon(self.icons, node, self.model.spec)
        if icon is not None:
            return self._icon_data(node, text_w, icon)
        gw, gh = glyph
        label = node.label if self.full else node.short
        labels = wrap(label, text_w, SIZE["label"], "sans", 400, 3)
        dims = self._dim_block(node, text_w)
        norm = self._normalization(node, text_w)
        bound: list[str] = []
        if self.inspect and node.bound is not None:
            joined = f"{node.bound.format}  {node.bound.name}"
            room = max(text_w, 216.0)
            fits = text_width(joined, SMALL, "mono") <= room
            bound = [joined] if fits else wrap(joined, room, SMALL, "mono", 400, 2)
        widths = [gw]
        widths += [text_width(t, SIZE["label"]) for t in labels]
        widths += [_measure(s, "mono") for s in dims]
        widths += [text_width(t, 12.5, "serif") for t in norm]
        widths += [text_width(t, SMALL, "mono") for t in bound]
        w = math.ceil(max(widths)) + 4
        top = self.top
        y_label = top + gh + 16
        room = TAG_ROOM if node.id in self.defaults else 0.0
        y_dims = y_label + len(labels) * 14.5 - 3 + room
        y_norm = y_dims + len(dims) * 14.0 + (3 if norm else 0) + 11
        if norm:
            last = y_norm + (len(norm) - 1) * 16.0
        elif dims:
            last = y_dims + 10 + (len(dims) - 1) * 14.0
        else:
            last = y_label + (len(labels) - 1) * 14.5
        y_bound = last + 15.0  # first baseline of the file line, below the last line above it
        end = y_bound + (len(bound) - 1) * 13.0 + 6 if bound else y_norm + len(norm) * 16.0 - 8
        h = math.ceil(max(end, y_dims + len(dims) * 14.0)) + 4
        params = {"normalization": node.spec.normalization} if node.glyph == "matrix" else {}  # type: ignore[union-attr]

        def draw(g: Group, x: float, y: float) -> None:
            gx = x + (w - gw) / 2
            g.glyph(node.glyph or "tensor", gx, y + top, gw, gh, dims=node.dims, **params)
            cx = x + w / 2
            self._lines_text(
                g,
                cx,
                y + y_label,
                [[Span(t)] for t in labels],
                14.5,
                size=SIZE["label"],
                fill=c.ink,
            )
            self._default(g, node, cx, y + y_label + len(labels) * 14.5 - 9)
            self._lines_text(
                g, cx, y + y_dims + 10, dims, 14.0, size=SMALL, fill=c.muted, family="mono"
            )
            for i, t in enumerate(norm):
                g.text(
                    cx,
                    y + y_norm + i * 16.0,
                    t,
                    size=12.5 if self.full else SMALL,
                    fill=c.ink,
                    family="serif" if self.full else "sans",
                    anchor="middle",
                )
            for i, t in enumerate(bound):
                g.text(
                    cx,
                    y + y_bound + i * 13.0,
                    t,
                    size=SMALL,
                    fill=c.muted,
                    family="mono",
                    anchor="middle",
                )
            self._status(g, node, gx + gw + 1, y + top + 2, x + w - 2)

        return _Shape(w, h, draw, anchor=top + gh / 2, span=gh, body=gw, tag_at=((w - gw) / 2, 1.0))

    def _icon_data(self, node: NodeView, text_w: float, icon: Icon) -> _Shape:
        """A data node whose icon replaces the kind default glyph.

        The icon sits left of the first label line and the pair is centred.
        Edges meet that line, where the glyph was.
        """
        theme, c = self.theme, self.theme.colors
        lead = icon_room(icon, theme)
        label = node.label if self.full else node.short
        labels = wrap(label, text_w - lead, SIZE["label"], "sans", 400, 3)
        dims = self._dim_block(node, text_w)
        bound: list[str] = []
        if self.inspect and node.bound is not None:
            joined = f"{node.bound.format}  {node.bound.name}"
            room = max(text_w, 216.0)
            fits = text_width(joined, SMALL, "mono") <= room
            bound = [joined] if fits else wrap(joined, room, SMALL, "mono", 400, 2)
        first = lead + (text_width(labels[0], SIZE["label"]) if labels else 0.0)
        status = self.inspect and node.status is not None
        mark = 18 + text_width(STATUS_WORDS[node.status], SMALL) if status else 0.0  # type: ignore[index]
        widths = [first + 2 * mark]
        widths += [text_width(t, SIZE["label"]) for t in labels[1:]]
        widths += [_measure(s, "mono") for s in dims]
        widths += [text_width(t, SMALL, "mono") for t in bound]
        w = math.ceil(max(widths)) + 4
        top = self.top
        y_label = top + 16
        room = TAG_ROOM if node.id in self.defaults else 0.0
        y_dims = y_label + len(labels) * 14.5 - 3 + room
        last = y_dims + 10 + (len(dims) - 1) * 14.0 if dims else y_label + (len(labels) - 1) * 14.5
        y_bound = last + 15.0
        end = y_bound + (len(bound) - 1) * 13.0 + 6 if bound else y_dims + 3
        h = math.ceil(max(end, y_dims + len(dims) * 14.0)) + 4
        middle = y_label - 3.3  # the x-height centre of the first line, where the icon sits

        def draw(g: Group, x: float, y: float) -> None:
            cx = x + w / 2
            left = cx - first / 2
            shift = header_icon(g, icon, left, y + y_label, theme)
            if labels:
                g.text(left + shift, y + y_label, labels[0], size=SIZE["label"], fill=c.ink)
            self._lines_text(
                g,
                cx,
                y + y_label + 14.5,
                [[Span(t)] for t in labels[1:]],
                14.5,
                size=SIZE["label"],
                fill=c.ink,
            )
            self._default(g, node, cx, y + y_label + len(labels) * 14.5 - 9)
            self._lines_text(
                g, cx, y + y_dims + 10, dims, 14.0, size=SMALL, fill=c.muted, family="mono"
            )
            for i, t in enumerate(bound):
                g.text(
                    cx,
                    y + y_bound + i * 13.0,
                    t,
                    size=SMALL,
                    fill=c.muted,
                    family="mono",
                    anchor="middle",
                )
            self._status(g, node, cx + first / 2 + 9, y + middle, x + w - 2)

        # design: open. Without the glyph, edges meet the label line and stop 4 px short of it
        span, body = float(ICON_SIZE), min(first + 8, w)
        return _Shape(
            w, h, draw, anchor=middle, span=span, body=body, tag_at=((w - first) / 2, 1.0)
        )

    # -- external

    def _external(self, node: NodeView, text_w: float) -> _Shape:
        theme, c = self.theme, self.theme.colors
        pad = 8.0
        room = text_w - 2 * pad
        icon = node_icon(self.icons, node, self.model.spec)
        lead = icon_room(icon, theme)
        labels = wrap(node.label, room - lead, SIZE["label"], "sans", 600, 3)
        system = getattr(node.spec, "system", None)
        tag: Spans = [Span("external", weight=600)]
        if system:
            joined = [*tag, Span("  " + system, family="mono")]
            tag_lines = (
                [joined]
                if _measure(joined) <= room
                else [tag, [Span(ellipsize(system, room, SMALL, "mono"), family="mono")]]
            )
        else:
            tag_lines = [tag]
        dims = [] if node.dims is None else self._dim_block(node, room)
        widths = [text_width(t, SIZE["label"], "sans", 600) for t in labels]
        if labels and icon is not None:
            widths[0] += lead
        first = widths[0] if labels else 0.0
        widths += [_measure(s) for s in tag_lines] + [_measure(s, "mono") for s in dims]
        w = math.ceil(max(widths)) + 2 * pad
        top = self.top
        room = TAG_ROOM if node.id in self.defaults else 0.0
        y_tag = top + pad + len(labels) * 14.5 + 2 + room
        y_dims = y_tag + len(tag_lines) * 14.0 + 3
        h = math.ceil(y_dims + len(dims) * 14.0 + pad - (3 if not dims else 0))

        def draw(g: Group, x: float, y: float) -> None:
            external_box(g, Box(x, y + top, w, h - top), theme)
            cx = x + w / 2
            base = y + top + pad + 10
            for i, t in enumerate(labels):
                tx = cx
                if i == 0 and icon is not None:  # the icon and the first line, centred as one
                    tx = cx + lead / 2
                    header_icon(g, icon, cx - first / 2, base, theme)
                g.text(
                    tx,
                    base + i * 14.5,
                    t,
                    size=SIZE["label"],
                    fill=c.ink,
                    weight=600,
                    anchor="middle",
                )
            self._default(g, node, cx, base + len(labels) * 14.5 - 9)
            for j, spans in enumerate(tag_lines):
                g.text(
                    cx, y + y_tag + 10 + j * 14.0, spans, size=SMALL, fill=c.muted, anchor="middle"
                )
            self._lines_text(
                g, cx, y + y_dims + 10, dims, 14.0, size=SMALL, fill=c.muted, family="mono"
            )
            self._status(g, node, x + w - 11, y + top + 17, x + w - 2)

        return _Shape(w, h, draw, anchor=top + (h - top) / 2, body=w, tag_at=(1.0, 1.0))

    # -- operations

    def _change_words(self, node: NodeView) -> list[tuple[Spans, bool]]:
        theme, c = self.theme, self.theme.colors

        def name(text: str, dim: Dim | None) -> Span:
            fill = dim_ink(theme, dim) if dim is not None else c.muted
            return Span(text, fill=fill, weight=600, family="mono")

        changes = node.changed()
        words: list[tuple[Spans, bool]] = []
        for ch in changes:
            dim = ch.before or ch.after or node.dim(ch.name)
            if ch.kind == "contract" and ch.into:
                into = node.dim(ch.into) or dim
                words.append(
                    (
                        [
                            name(ch.name, dim),
                            Span(" → ", fill=c.muted),
                            name(ch.into, into),
                            *([Span(overlap_suffix(node), fill=c.muted)] if node.overlaps else []),
                        ],
                        True,
                    )
                )
            elif ch.kind == "rename" and ch.into:
                new = node.dim(ch.into)
                words.append(
                    ([name(ch.name, dim), Span(" ⇒ ", fill=c.muted), name(ch.into, new)], True)
                )
            elif ch.kind == "select":
                size = ch.after.size if ch.after is not None else None
                tail = f"[{size}]" if self.full and size is not None else "[subset]"
                if node.decided_by(ch.name):
                    tail = " " + select_by_words(self.model, node, ch.name)
                words.append(([name(ch.name, dim), Span(tail, fill=c.muted)], True))
            elif ch.kind == "drop":
                words.append(([name(ch.name, dim), Span(" = one label", fill=c.muted)], True))
            elif ch.kind == "keep":
                words.append(([name(ch.name, dim), Span(" = 1", fill=c.muted)], True))
        for sign, kind in (("−", "reduce"), ("+", "introduce")):
            same = [ch for ch in changes if ch.kind == kind]
            for k, ch in enumerate(same):
                spans: Spans = [Span(f"{sign} ", fill=c.muted, weight=600)] if k == 0 else []
                spans.append(name(ch.name, ch.before or ch.after or node.dim(ch.name)))
                if k < len(same) - 1:
                    spans.append(Span(",", fill=c.muted))
                words.append((spans, k == 0))
        if node.couples:
            words.append((couples_spans(node, theme), True))
        if broadcast_dims(node):
            words.append((broadcast_spans(node, theme), True))
        return words

    def _notes(self, node: NodeView) -> list[str]:
        notes = [n for n in node.spec.notes if n.strip()]
        additive = [n for n in notes if "not additive" in n.lower()]
        if not self.full:
            return additive[:1]
        rest = [n for n in notes if n not in additive]
        return [*additive, *rest]

    def _code(self, node: NodeView, width: float) -> list[str]:
        code = node.spec.code
        if not self.full or code is None or not code.path:
            return []
        text = os.path.basename(code.path)
        if code.language:
            text = f"{code.language} {DOT} {text}"
        return wrap(text, width, SMALL, "mono", 400, 3)

    def _operation(self, node: NodeView, ow: float) -> _Shape:
        theme, c = self.theme, self.theme.colors
        symbol = node.symbol
        half = symbol_mark(symbol, r=OP_RADIUS).half
        labels = wrap(node.label, ow, SIZE["label"], "sans", 400, 3)
        out = node.id in self.unchosen  # an alternative the config did not choose: title only
        change = [] if out else _flow(self._change_words(node), ow)
        paragraphs = [] if out else [note_lines(n, ow, size=SMALL) for n in self._notes(node)]
        placed_notes, notes_h = stack(paragraphs, 14.5, gap=NOTE_GAP, top=SMALL * 0.72)
        shown = node.spec if self.full and not out else None
        rows = formula_rows(shown, ow, words_size=12.5, max_lines=3)
        placed_rows, rows_h = stack([rows], 16.5, top=12.5 * 0.72)
        code = [] if out else self._code(node, ow)

        widths = [2 * half + 16]
        if self.inspect and node.status is not None:  # room for the word right of the mark
            widths.append(2 * (half + 12 + text_width(STATUS_WORDS[node.status], SMALL)))
        widths += [text_width(t, SIZE["label"]) for t in labels]
        widths += [_measure(line) for line in change]
        widths += [line.width for line, _ in placed_notes + placed_rows]
        widths += [text_width(t, SMALL, "mono") for t in code]
        w = math.ceil(max(widths)) + 4
        cy = self.top + OP_RADIUS
        y_label = cy + OP_RADIUS + 16
        y_change = y_label + len(labels) * 14.5 + (TAG_ROOM if node.id in self.roomy else 0.0)
        y_formula = y_change + len(change) * 14.5 + (3 if change else 0)
        y_notes = y_formula + rows_h + (3 if placed_rows else 0)
        y_code = y_notes + notes_h
        y_code += 3 if placed_notes else 0
        h = math.ceil(y_code + 14.5 * len(code) + 2)

        def draw(g: Group, x: float, y: float) -> None:
            cx = x + w / 2
            if out:
                g.circle(cx, y + cy, OP_RADIUS, fill=c.card, stroke=c.muted, sw=1.2, dash="4 3")
            else:
                op_symbol(g, cx, y + cy, symbol, theme, r=OP_RADIUS)
            for i, t in enumerate(labels):
                g.text(
                    cx,
                    y + y_label + i * 14.5,
                    t,
                    size=SIZE["label"],
                    fill=c.muted if out else c.ink,
                    anchor="middle",
                )
            self._default(g, node, cx, y + y_label + len(labels) * 14.5 - 9)
            for i, spans in enumerate(change):
                g.text(
                    cx,
                    y + y_change + 10 + i * 14.5,
                    spans,
                    size=SMALL,
                    fill=c.muted,
                    anchor="middle",
                )
            for line, off in placed_rows:
                line.draw(g, cx, y + y_formula + 12 + off, fill=c.ink, anchor="middle")
            for line, off in placed_notes:
                line.draw(g, cx, y + y_notes + 10 + off, fill=c.muted, anchor="middle")
            for i, t in enumerate(code):
                g.text(
                    cx,
                    y + y_code + 10 + i * 14.5,
                    t,
                    size=SMALL,
                    fill=c.muted,
                    family="mono",
                    anchor="middle",
                )
            self._status(g, node, cx + half - 1, y + cy - OP_RADIUS + 1, x + w - 2)

        return _Shape(
            w, h, draw, anchor=cy, span=2 * OP_RADIUS, body=2 * half, tag_at=(w / 2 - half, 1.0)
        )


# ------------------------------------------------------------------ the layout


@dataclass
class _Plan:
    """Everything the drawing needs."""

    layout: LayeredLayout
    shapes: dict[str, _Shape]
    rank: dict[str, int]
    direction: str
    panels: bool
    frames: bool
    head_pad: float
    glyph: tuple[float, float]
    extra: dict[int, float] = field(default_factory=dict)
    frame_top: float = FRAME_TOP
    squeeze: float = 1.0
    trunks: list[BundleRoute] = field(default_factory=list)


@register("editorial")
class EditorialLayout(Layout):
    """Paper-style methods figure: lettered stage panels, free glyphs and a shape ledger.

    Options
    -------
    direction
        ``lr`` or ``tb``, in any case. The default ``lr`` goes left to right. When
        the figure is wider than ``width`` it steps down into rows, and only when
        no rows fit does it turn top to bottom, with a note. ``auto`` means ``lr``.
    ledger
        Draw the shape ledger in full detail.
    legend
        Draw the legend.
    wrap
        ``auto``, ``stages`` or ``none``. A long flow left to right is cut into
        rows. ``stages`` starts a row at every stage. ``auto`` packs stages into
        rows no wider than the target width when the flow is wider than that.
        ``none`` keeps one row.
    wrap_width
        Target width of the figure for ``wrap="auto"`` when no ``width`` is
        given. Default 1400.
    """

    supports = {"flow"}
    options = {
        "direction": "lr",
        "ledger": True,
        "legend": True,
        "wrap": "auto",
        "wrap_width": 1400.0,
    }

    # ------------------------------------------------------------ planning

    def _plan(
        self,
        model: SemanticModel,
        shapes: _Shapes,
        direction: str,
        text_w: float,
        cap: int | None,
        base: dict[str, int],
        ordered: bool,
        target: float | None = None,
        squeeze: float = 1.0,
        gap: float | None = None,
    ) -> _Plan:
        lr = direction == "LR"
        glyph = WIDE_GLYPH if (lr or self.width is None) else NARROW_GLYPH
        op_w = min(LR_OP, text_w + 20.0) if lr else text_w + 14.0
        cluster = _clusters(model)
        tight: set[int] = set()  # rows that continue a chain of the row above
        rank = _split_rows(model, base, cluster, cap, tight) if cap else base
        measured = {n.id: shapes.shape(n, text_w, op_w, glyph) for n in model.nodes}
        nodes = [
            LayerNode(
                n.id,
                measured[n.id].w,
                measured[n.id].h,
                rank=rank[n.id],
                cluster=cluster[n.id],
                anchor=measured[n.id].anchor if lr else None,
                span=measured[n.id].span if lr else measured[n.id].body,
                side=(measured[n.id].anchor or 0.0, measured[n.id].body / 2)
                if n.is_op and not lr
                else None,
                mark=measured[n.id].anchor if n.is_op and not lr else None,
            )
            for n in model.nodes
        ]
        frames = any(c is not None for c in cluster.values())
        panels = _panels_possible(model, rank, ordered)
        has_sub = shapes.full and any(g.sublabel for g in model.groups if g.kind == "stage")
        head_pad = 48.0 if has_sub else 34.0
        tag_extra = 0.0
        for g in model.groups:
            if g.kind in GROUP_KINDS:
                member_w = [measured[m].w for m in g.members if m in measured]
                if member_w:
                    n_lines = len(_tag_lines(g, max(member_w) + 2 * FRAME_SIDE, shapes.full))
                    tag_extra = max(tag_extra, TAG_LINE * (n_lines - 1))
        top = FRAME_TOP + tag_extra
        rank_gap = gap if (lr and gap) else 60.0 if lr else 52.0 + (top if frames else 0.0)
        ranges = _stage_ranges(model, rank)
        extra: dict[int, float] = {}
        if panels and not lr:
            need = head_pad + (top + BRACKET_ROOM if frames else 0.0) + 14 - rank_gap
            for _, lo, _ in ranges[1:]:
                extra[lo] = max(0.0, need)
        for r in tight:  # one straight edge per column: a short gap is enough
            extra[r] = min(extra.get(r, 0.0), TIGHT - rank_gap)
        pad = (top, FRAME_SIDE) if (frames and lr) else (FRAME_SIDE, FRAME_SIDE)
        keep = frame_keeps(model, rank, FRAME_SIDE if lr else top, FRAME_SIDE)
        if shapes.full:  # a straight end for the port name of every input
            keep = port_keeps(model, rank, lr, FRAME_SIDE if lr else top, keep)
        if panels and not lr:  # the heading of a stage band is no place for a bend
            for _, lo, _ in ranges[1:]:
                before, after = keep.get(lo, (0.0, 0.0))
                heading = head_pad + 14 + (top + BRACKET_ROOM if frames else 0.0)
                keep = {**keep, lo: (max(before, heading), after)}

        pairs = [(e.source, e.target) for e in model.edges]
        bundles = [] if lr else find_bundles(pairs, rank)  # fans into a grid: one trunk
        bundled = frozenset(e for b in bundles for e in b.edges)

        def run(
            more: dict[int, float], detached: frozenset[tuple[str, str]] = frozenset()
        ) -> LayeredLayout:
            gaps = dict(extra)
            for k, v in more.items():
                gaps[k] = gaps.get(k, 0.0) + v
            return layered_layout(
                nodes,
                pairs + align_edges(model, rank),
                direction=direction,
                rank_gap=rank_gap,
                node_gap=34.0 if lr else 26.0,
                cluster_pad=pad if frames else (0.0, 0.0),
                extra_gap=gaps,
                squeeze=squeeze,
                columns=columns(model, rank),
                keep=keep,
                detached=detached | bundled,
                orthogonal=True,
            )

        layout = run({})
        more: dict[int, float] = {}
        if panels and lr:  # a heading that is wider than its columns pushes the next stage
            starts = [
                min(layout.boxes[i].x for i in rank if lo <= rank[i] <= hi) for _, lo, hi in ranges
            ]
            for k in range(len(ranges) - 1):
                need = _heading_width(ranges[k][0], k, shapes.full) + 24
                room = starts[k + 1] - 16 - starts[k]
                if need > room:
                    more[ranges[k + 1][1]] = need - room
            if more:
                layout = run(more)
                extra = {**extra, **more}
        if lr and target is not None:
            final = dict(more)
            layout = self._wrap(
                layout,
                model,
                rank,
                target,
                panels,
                frames,
                head_pad,
                top,
                lambda cut: run(final, cut),
            )
        layout, trunks = route_bundles(layout, bundles)
        return _Plan(
            layout,
            measured,
            rank,
            direction,
            panels,
            frames,
            head_pad,
            glyph,
            extra,
            top,
            squeeze,
            trunks,
        )

    def _wrap(
        self,
        layout: LayeredLayout,
        model: SemanticModel,
        rank: dict[str, int],
        target: float,
        panels: bool,
        frames: bool,
        head_pad: float,
        top: float,
        run: Callable[[frozenset[tuple[str, str]]], LayeredLayout],
    ) -> LayeredLayout:
        mode, _ = check_wrap_options(self.opt["wrap"], self.opt["wrap_width"])
        stages = [(lo, hi) for _, lo, hi in _stage_ranges(model, rank)] if panels else []
        together = []
        for g in model.groups:
            rs = [rank[m] for m in g.members if m in rank]
            if g.kind in GROUP_KINDS and rs and min(rs) < max(rs):
                together.append((min(rs), max(rs)))
        lead = (head_pad + 10 if panels else 4.0) + (top if frames else 0.0) + 6.0
        return wrap_flow(
            layout,
            mode=mode,
            target=target,
            stages=stages,
            together=together,
            lead=lead,
            relayout=run,
            split_from=0.0,
            cut_cost=break_cost(rank, [(a, b, w) for (a, b), w in flow_weights(model).items()]),
        )

    def _arrange(
        self, model: SemanticModel, shapes: _Shapes, avail: float | None, lr_ok: bool = True
    ) -> _Plan:
        want = check_direction(self.opt["direction"])
        if want == "lr" and lr_ok:
            plan = self._arrange_lr(model, shapes, avail)
            if plan is not None:
                return plan
        plan = self._arrange_as(model, shapes, avail, "tb", False)
        if _one_row(model, plan.rank) and (avail is None or plan.layout.width <= avail):
            return plan
        pulled = self._arrange_as(model, shapes, avail, "tb", True)  # inputs cannot share a row
        if not _one_row(model, plan.rank) or avail is None or pulled.layout.width <= avail:
            return pulled
        return min(plan, pulled, key=lambda p: p.layout.width)

    def _arrange_lr(
        self, model: SemanticModel, shapes: _Shapes, avail: float | None
    ) -> _Plan | None:
        """Left to right, in one row, then in rows that step down. ``None``: it does not fit."""
        mode, _ = check_wrap_options(self.opt["wrap"], self.opt["wrap_width"])
        if avail is not None and has_tall_layer(_rank_nodes(model, False)[0]):
            return None  # a column that tall reads as a grid
        weights = flow_weights(model)
        fed = {e.target for e in model.edges}
        sources = {n.id for n in model.nodes if n.id not in fed}
        for rows in (False, True):
            if not rows and (avail is None or mode != "auto"):
                continue  # no width, or a wrap mode of its own: one pass that wraps
            if rows and avail is not None:
                plan = pick_row_plan(
                    self._lr_sizes(shapes),
                    lambda size, pull: self._row_plan(model, shapes, avail, size, pull),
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
                plan = self._arrange_as(model, shapes, avail, "lr", pull, rows)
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

    def _lr_sizes(self, shapes: _Shapes) -> list[tuple[float, float]]:
        """Text width and rank gap to try in rows, widest first."""
        floor = max(shapes.floor_width(), shapes.word_floor())
        texts = sorted(
            {LR_TEXT, *(t for t in (160.0, 144.0, 128.0) if floor < t < LR_TEXT), floor},
            reverse=True,
        )
        return [(t, g) for t in texts if t <= LR_TEXT for g in (60.0, 40.0)] or [(LR_TEXT, 60.0)]

    def _row_plan(
        self,
        model: SemanticModel,
        shapes: _Shapes,
        avail: float,
        size: tuple[float, float],
        pull: bool,
    ) -> _Plan | None:
        base, ordered = _rank_nodes(model, pull)
        if not pull and not _one_row(model, base):
            return None
        _, wrap_width = check_wrap_options(self.opt["wrap"], self.opt["wrap_width"])
        target = target_width(avail, wrap_width)
        return self._plan(model, shapes, "LR", size[0], None, base, ordered, target, gap=size[1])

    def _arrange_as(
        self,
        model: SemanticModel,
        shapes: _Shapes,
        avail: float | None,
        want: str,
        pull: bool,
        rows: bool = False,
    ) -> _Plan:
        base, ordered = _rank_nodes(model, pull)
        _, wrap_width = check_wrap_options(self.opt["wrap"], self.opt["wrap_width"])
        if want == "lr":
            target = target_width(avail, wrap_width) if rows or avail is None else None
            return self._plan(model, shapes, "LR", LR_TEXT, None, base, ordered, target)
        width = avail if avail is not None else 700.0 - 84.0
        counts: dict[int, int] = {}
        for r in base.values():
            counts[r] = counts.get(r, 0) + 1
        k_max = max(counts.values(), default=1)
        floor = shapes.floor_width()
        for cap in cap_candidates(k_max):
            text_w = min(TB_MAX, (width - (cap - 1) * 26.0) / cap)
            while text_w >= floor - 1e-6:
                plan = self._plan(
                    model, shapes, "TB", text_w, cap if cap < k_max else None, base, ordered
                )
                if plan.layout.width <= width and (pull or _one_row(model, plan.rank)):
                    return plan
                text_w -= 16.0
        last = self._plan(model, shapes, "TB", floor, 1, base, ordered)
        for squeeze in SQUEEZE:  # many long edges: pack their lanes
            if last.layout.width <= width:
                break
            last = self._plan(model, shapes, "TB", floor, 1, base, ordered, None, squeeze)
        return last

    # ------------------------------------------------------------ build

    def build(self, model: SemanticModel, *, detail: Detail, theme: Theme) -> Scene:
        shapes = _Shapes(model, theme, detail, self.icon_resolver(model))
        avail = None if self.width is None else self.width - (X0 + PAD + PAD + 24.0)
        base, ordered = _rank_nodes(model)
        if not _panels_possible(model, base, ordered) and any(
            g.kind == "stage" for g in model.groups
        ):
            shapes.reserve_tags()
        plan = self._arrange(model, shapes, avail)
        scene = snap_icons(_Painter(self, model, theme, detail, shapes, plan).paint())
        want_lr = check_direction(self.opt["direction"]) == "lr"
        if want_lr and plan.direction == "LR" and self.width and scene.width > self.width + 1:
            # something beyond the layout, such as a long heading, still overflows
            plan = self._arrange(model, shapes, avail, lr_ok=False)
            scene = snap_icons(_Painter(self, model, theme, detail, shapes, plan).paint())
        if want_lr and plan.direction == "TB":
            warn_top_to_bottom(self.width)
        return scene


# ------------------------------------------------------------------ drawing


class _Painter:
    """Draws a planned figure into a scene."""

    def __init__(
        self,
        layout: EditorialLayout,
        model: SemanticModel,
        theme: Theme,
        detail: str,
        shapes: _Shapes,
        plan: _Plan,
    ) -> None:
        self.opt = layout.opt
        self.model, self.theme, self.detail = model, theme, detail
        self.shapes, self.plan = shapes, plan
        self.lr = plan.direction == "LR"
        self.full = detail == "full"
        self.width = layout.width
        self.scene = Scene(theme=theme, title=model.title)
        self.whole: dict[str, tuple[Box, float]] = {}  # frames that hold all members
        self.member_boxes: dict[str, list[Box]] = {}  # the member boxes of those frames
        self.bracketed = False  # a bracket is drawn, so the key names it
        self.drawn: dict[str, Box] = {}  # the drawn extent of every node
        self.movable: list[tuple[Group, float, float]] = []  # tags and titles that may slide

    # -- main

    def paint(self) -> Scene:
        model, plan, scene, c = self.model, self.plan, self.scene, self.theme.colors
        content_w = self._content_width()
        top = title_block(scene, model, self.theme, x=X0, y=40, width=content_w, detail=self.detail)
        stages = _stage_ranges(model, plan.rank)
        tags = bool(stages) and not plan.panels
        lead = (plan.head_pad + 10 if plan.panels else 4.0) + (
            plan.frame_top if plan.frames else 0.0
        )
        ox, oy = X0 + PAD + self._shift(), top + lead + 6.0
        self._offset = (ox, oy)
        boxes = {i: b.moved(ox, oy) for i, b in plan.layout.boxes.items()}
        routes = {
            k: tuple((x + ox, y + oy) for x, y in pts) for k, pts in plan.layout.routes.items()
        }
        bottom = oy + plan.layout.height + PAD
        if plan.panels:
            self._panels(stages, boxes, ox, oy)
        letters = {m: _letter(g, k) for k, (g, _, _) in enumerate(stages) for m in g.members}
        for node in model.nodes:  # the drawn extent of a node, for the ticks of a bracket
            probe = Group()
            self._draw_node(probe, node.id, boxes[node.id], letters if tags else {})
            self.drawn[node.id] = probe.bbox() or boxes[node.id]
        self._frames(boxes)
        self._edges(boxes, routes)
        for node in model.nodes:
            g = scene.group(node=node.id, role="node", title=node.label)
            self._draw_node(g, node.id, boxes[node.id], letters if tags else {})
        clear_of_edges(scene, self.movable)
        label_edges(scene, self._requests, size=SMALL, fill=c.muted)

        y = bottom + 20.0
        if tags:
            y = self._stage_key(stages, y, content_w)
        y = self._tables(y, content_w)
        if self.opt["legend"]:
            y = legend(scene, X0, y + 4, model.dims, self.theme, content_w, marks=self._marks())
        if model.mode == "inspect":
            y = self._key(y)
        extra = [SQUEEZE_NOTE] if plan.squeeze < 1.0 else []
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
        )
        scene.meta["layout"] = "editorial"
        scene.meta["direction"] = plan.direction
        data = sum(1 for n in model.nodes if n.is_data)
        ops = sum(1 for n in model.nodes if n.is_op)
        scene.desc = (
            f"Methods figure of {model.title}: {data} data node{'s' if data != 1 else ''} "
            f"and {ops} operation{'s' if ops != 1 else ''}"
            + (" with a shape ledger" if self._ledger_on() else "")
            + "."
        )
        _ = c
        report(scene, model)
        return scene.fit()

    def _shift(self) -> float:
        """Move the figure right so that it sits in the middle of a fixed width."""
        if self.width is None:
            return 0.0
        room = self.width - (X0 + 2 * PAD + 24.0)
        return max(0.0, math.floor((room - self.plan.layout.width) / 2))

    def _content_width(self) -> float:
        if self.width is not None:
            return self.width - X0 - 24.0
        return max(self.plan.layout.width + 2 * PAD, 640.0)

    def _key(self, y: float) -> float:
        """The key of the three size styles, drawn in inspect mode."""
        c = self.theme.colors
        g = self.scene.group(role="legend")
        spans = size_key_spans(self.theme)
        g.text(X0, y + 14, spans, size=SMALL, fill=c.muted)
        return y + 22

    def _marks(self) -> list[str]:
        model = self.model
        marks = ["op"]
        if any(n.is_external for n in model.nodes):
            marks.append("external")
        kinds = {g.kind for g in model.groups}
        marks += [k for k in GROUP_KINDS if k in kinds]
        if self.bracketed:
            marks.append("bracket")
        if self.full and any(d.size is None for n in model.nodes for d in n.dims or ()):
            marks.append("unknown")  # only when a size is drawn as ?
        if model.mode == "inspect":
            marks.append("status")
        return marks

    # -- stages

    def _panels(
        self, stages: list[tuple[GroupView, int, int]], boxes: dict[str, Box], ox: float, oy: float
    ) -> None:
        c = self.theme.colors
        plan = self.plan
        frame_pad = plan.frame_top if plan.frames else 0.0
        layout = plan.layout
        rows = layout_rows(layout)
        entries: list[tuple[int, GroupView, int, int, bool, int]] = []
        for k, (g, lo, hi) in enumerate(stages):
            if not self.lr:
                entries.append((k, g, lo, hi, True, 0))
                continue
            for row, a, z, first in stage_pieces(layout, lo, hi):
                entries.append((k, g, a, z, first, row))
        starts: list[float] = []
        for _, _, lo, hi, _, _ in entries:
            in_range = [b for i, b in boxes.items() if lo <= plan.rank[i] <= hi]
            starts.append(min(b.x for b in in_range) if self.lr else min(b.y for b in in_range))
        for n, (k, g, lo, hi, first, row) in enumerate(entries):
            in_range = [b for i, b in boxes.items() if lo <= plan.rank[i] <= hi]
            if self.lr:
                x1 = min(b.x for b in in_range) - 6
                x2 = max(b.x2 for b in in_range) + 6
                same = n + 1 < len(entries) and entries[n + 1][5] == row
                nxt = starts[n + 1] - 18 if same else math.inf
                x2 = min(max(x2, x1 + _heading_width(g, k, self.full) + 6), max(nxt, x2))
                rule = oy + rows[row].top - frame_pad - 10
            else:
                x1, x2 = ox - PAD, ox + plan.layout.width + PAD
                if self.width is not None:
                    x1, x2 = X0, X0 + self._content_width()
                rule = starts[n] - frame_pad - 10 - (BRACKET_ROOM if plan.frames else 0.0)
            sub = g.sublabel if self.full and first else None
            room = x2 - x1
            letter = _letter(g, k)
            if sub and text_width(sub, SMALL, "mono") > room - text_width(
                f"{letter}  ", 15, "sans", 600
            ):
                sub = None  # a narrow piece of a stage drops the line rather than cut it
            panel = self.scene.group(
                role="group", title=g.title, data={"kind": "stage", "stage": g.id}
            )
            panel.line(x1, rule, x2, rule, stroke=c.hair, sw=1.5)
            y_title = rule - (22 if sub else 8)
            lw = text_width(f"{letter}  ", 15, "sans", 600)
            shown = _fitting_title(g.title, first, room - lw, float(SIZE["heading"]))
            title = ellipsize(shown, room - lw, SIZE["heading"], "sans", 600)
            panel.text(x1, y_title, letter, size=15, fill=c.ink, weight=600)
            panel.text(x1 + lw, y_title, title, size=SIZE["heading"], fill=c.ink, weight=600)
            if sub:
                panel.text(
                    x1 + lw,
                    rule - 7,
                    ellipsize(sub, room - lw, SMALL, "mono"),
                    size=SMALL,
                    fill=c.muted,
                    family="mono",
                )
            self.movable.append((gather_texts(panel, "stage-title"), x1, x2))

    def _draw_node(self, g: Group, node: str, box: Box, letters: dict[str, str]) -> None:
        shape = self.plan.shapes[node]
        shape.draw(g, box.x, box.y)
        if node in letters:
            self._tag(g, letters[node], box.x + shape.tag_at[0], box.y + shape.tag_at[1])

    def _tag(self, g: Group, letter: str, x: float, y: float) -> None:
        c = self.theme.colors
        w = max(16.0, text_width(letter, SMALL, "sans", 600) + 10)
        g.rect(x, y, w, 15, fill=c.ink, rx=3)
        g.text(x + w / 2, y + 11.5, letter, size=SMALL, fill=c.canvas, weight=600, anchor="middle")

    def _stage_key(self, stages: list[tuple[GroupView, int, int]], y: float, width: float) -> float:
        c = self.theme.colors
        g = self.scene.group(role="stage-key")
        x = X0
        g.text(x, y, "Stages", size=SMALL, fill=c.muted, weight=600)
        x += text_width("Stages", SMALL, "sans", 600) + 12
        for k, (grp, _, _) in enumerate(stages):
            spans = [
                Span(f"{_letter(grp, k)}  ", fill=c.ink, weight=600),
                Span(grp.title, fill=c.muted),
            ]
            w = _measure(spans) + 18
            if x > X0 + 60 and x + w > X0 + width:
                x, y = X0, y + SMALL + 9
            if x + w > X0 + width:  # one entry wider than the line: wrap its title
                lead = text_width(f"{_letter(grp, k)}  ", SMALL, "sans", 600)
                lines = wrap(grp.title, max(X0 + width - x - lead, 40.0), SMALL)
                first = [Span(f"{_letter(grp, k)}  ", fill=c.ink, weight=600), Span(lines[0])]
                g.text(x, y, first, size=SMALL, fill=c.muted)
                for extra in lines[1:]:
                    y += SMALL + 3
                    g.text(x + lead, y, extra, size=SMALL, fill=c.muted)
                x += w
                continue
            g.text(x, y, spans, size=SMALL, fill=c.muted)
            x += w
        return y + 20

    # -- groups

    def _frame_box(self, ids: list[str], boxes: dict[str, Box], group: GroupView) -> Box | None:
        union = boxes[ids[0]]
        for i in ids[1:]:
            union = union.union(boxes[i])
        lines = _tag_lines(group, union.w + 2 * FRAME_SIDE, self.full)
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
                    lines = _tag_lines(g, whole.w, self.full)
                    self.whole[g.id] = (whole, FRAME_TOP + TAG_LINE * (len(lines) - 1))
                    self.member_boxes[g.id] = [self.drawn.get(i, boxes[i]) for i in ids]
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
            frame = _draw_frame(
                self.scene, box, g.kind, self.theme, _tag_lines(g, box.w, self.full)
            )
            frame.title = f"{GROUP_WORDS[g.kind]}: {g.title}"
            tag = next(c for c in frame.children if isinstance(c, Group))
            self.movable.append((tag, box.x + 8, box.x2 - 8))
            if g.kind == "one_of" and len(ids) > 1:
                order = sorted(
                    ids, key=lambda i: (self.plan.rank[i], boxes[i].y if self.lr else boxes[i].x)
                )
                self._separators(frame, box, [(self.plan.rank[i], boxes[i]) for i in order])

    def _separators(self, canvas: Canvas, frame: Box, members: list[tuple[int, Box]]) -> None:
        for (ra, a), (rb, b) in itertools.pairwise(members):
            if ra == rb and not self.lr:
                or_separator(
                    canvas, (a.x2 + b.x) / 2, min(a.y, b.y) - 4, max(a.y2, b.y2) + 4, self.theme
                )
            else:
                lo, hi = sorted((a.y2, b.y)) if self.lr else (a.y2, b.y)
                or_separator(
                    canvas, (lo + hi) / 2, frame.x + 8, frame.x2 - 8, self.theme, horizontal=True
                )

    # -- edges

    def _route(
        self,
        key: tuple[str, str],
        pts: tuple[Point, ...],
        boxes: dict[str, Box],
        *,
        head: bool = True,
        tail: bool = True,
    ) -> list[Point]:
        out = list(pts)
        if not self.lr:
            if head and len(out) > 1 and not self.model.node(key[0]).is_op:
                x, y = out[0]
                if out[1][1] > y + 12.0:  # a wire starts clear of the text under its glyph
                    out[0] = (x, y + 6.0)
            return out
        src, dst = self.plan.shapes[key[0]], self.plan.shapes[key[1]]
        if src.body < src.w - 1 and head:
            x, y = out[0]
            out.insert(0, (boxes[key[0]].cx + src.body / 2, y))
            out[1] = (x, y)
        if dst.body < dst.w - 1 and tail:
            x, y = out[-1]
            out.append((boxes[key[1]].cx - dst.body / 2, y))
        return out

    def _edges(
        self, boxes: dict[str, Box], routes: dict[tuple[str, str], tuple[Point, ...]]
    ) -> None:
        merges = plan_merges(self.model)
        merged = frame_edges(
            merges, self.whole, routes, self.plan.direction, members=self.member_boxes
        )
        self.bracketed = bool(merged)
        hidden = hidden_pairs(merged)
        between = self.plan.layout.entries  # edges between rows
        self._requests: list[EdgeLabel] = []
        ox, oy = self._offset
        for trunk in self.plan.trunks:  # a fan into a grid: one trunk, one drop per edge
            draw_bundle(self.scene, moved_bundle(trunk, ox, oy), self.theme, head=HEAD_SIZE)
            hidden = hidden | set(trunk.bundle.edges)
        for e in self.model.edges:
            key = (e.source, e.target)
            if key in hidden:
                continue
            pts = self._route(key, routes[key], boxes)
            g = self.scene.group(role="edge", data={"source": e.source, "target": e.target})
            g.title = f"{e.source} to {e.target}"
            self._stroke(g, pts, {"reference": "5 4", "control": "1.5 3.5"}.get(e.kind))
            name = self.model.node(e.source).short
            self._request(g, pts[-1], e.port, name, key in between, e.source, e.target)
        for fe in merged:
            m = fe.merged
            member = m.pairs[0][1] if m.incoming else m.pairs[0][0]
            key = (m.outside, member) if m.incoming else (member, m.outside)
            pts = self._route(key, fe.points, boxes, head=m.incoming, tail=not m.incoming)
            g = self.scene.group(role="edge", data=m.data())
            g.title = f"{m.source} to {m.target}"
            self._stroke(g, pts, {"reference": "5 4", "control": "1.5 3.5"}.get(m.kind))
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
        if port and (self.full or between):
            self._requests.append(EdgeLabel(g, tip, port, "port", {**data, "port": port}))
        # a wire between rows runs unbroken from its source: it needs no name of the source

    def _stroke(self, g: Group, pts: list[Point], dash: str | None) -> None:
        c = self.theme.colors
        d = route_path(pts, self.plan.direction, trim=HEAD_SIZE * 0.8)
        g.path(d, stroke=c.edge, sw=1.25, dash=dash, cap="butt" if dash else "round")
        x, y = pts[-1]
        g.arrow_head(x, y, route_angle(pts), fill=c.edge, size=HEAD_SIZE)

    # -- tables below the figure

    def _ledger_on(self) -> bool:
        return bool(self.opt["ledger"]) and self.full and any(not n.is_op for n in self.model.nodes)

    def _tables(self, y: float, width: float) -> float:
        model = self.model
        notation = list(model.spec.notation) if self.full else []
        checks = list(model.checks) if model.mode == "inspect" else []
        bottom = y
        if self._ledger_on():
            geo = self._ledger_geometry()
            one = geo.label_w + geo.col_w * len(geo.cols)
            side = 250.0
            if notation and one + 36 + side <= width:
                h1 = self._ledger(X0, y, one, geo)
                h2 = self._notation(notation, X0 + one + 36, y, width - one - 36)
                bottom = y + max(h1, h2) + 20
            else:
                bottom = y + self._ledger(X0, y, width, geo) + 20
                if notation:
                    bottom += self._notation(notation, X0, bottom, width) + 20
        elif notation:
            bottom = y + self._notation(notation, X0, y, width) + 20
        if checks:
            bottom += self._checks(checks, X0, bottom, width) + 20
        return bottom

    def _heading(self, g: Group, x: float, y: float, w: float, text: str, note: str = "") -> None:
        c = self.theme.colors
        g.text(x, y, text, size=SIZE["heading"], fill=c.ink, weight=600)
        if note:
            g.text(
                x + text_width(text, SIZE["heading"], "sans", 600) + 14,
                y,
                note,
                size=SMALL,
                fill=c.muted,
            )
        g.line(x, y + 9, x + w, y + 9, stroke=c.hair, sw=1)

    # ledger

    def _ledger_geometry(self) -> _Geometry:
        cols = [n for n in self.model.nodes if not n.is_op]
        names = max((text_width(d.name, SMALL, "mono", 600) for d in self.model.dims), default=40.0)
        label_w = 26.0 + names + 12.0
        col_w = 80.0
        while col_w < 140.0:
            heads = [wrap(n.short, col_w - 8, SMALL, "sans", 400, 2) for n in cols]
            if not any(t.endswith("…") for lines in heads for t in lines):
                break
            col_w += 6.0
        return _Geometry(cols, label_w, col_w, heads if cols else [])

    def _ledger(self, x: float, y: float, width: float, geo: _Geometry) -> float:
        c = self.theme.colors
        model = self.model
        note = (
            "ink: read from file metadata · muted: declared in the spec · italic: derived, not read"
            if model.mode == "inspect"
            else "sizes declared. · = not a dimension of the array"
            + (
                ". ? = not known without data"
                if any(d.size is None for n in model.nodes for d in n.dims or ())
                else ""
            )
        )
        g = self.scene.group(role="ledger", title="Shape ledger")
        self._heading(g, x, y + 12, width, "Shape ledger", note)
        per = max(1, int((width - geo.label_w) // geo.col_w))
        blocks = math.ceil(len(geo.cols) / per)
        per = math.ceil(len(geo.cols) / blocks)
        cursor = y + 30.0
        for b in range(blocks):
            idx = range(b * per, min(len(geo.cols), (b + 1) * per))
            w = geo.label_w + len(idx) * geo.col_w
            for j, k in enumerate(idx):
                cx = x + geo.label_w + (j + 0.5) * geo.col_w
                for i, t in enumerate(geo.heads[k]):
                    g.text(cx, cursor + 11 + i * 13.5, t, size=SMALL, fill=c.muted, anchor="middle")
            cursor += max((len(h) for h in geo.heads), default=1) * 13.5 + 8.0
            for r, dim in enumerate(model.dims):
                ry = cursor + r * ROW
                if r % 2 == 0:
                    g.rect(x - 4, ry, w + 4, ROW, fill=c.faint, fill_opacity=0.7)
                role = self.theme.role(dim.role)
                g.line(
                    x,
                    ry + ROW / 2,
                    x + 18,
                    ry + ROW / 2,
                    stroke=role.color,
                    sw=3,
                    dash=role.dash or None,
                )
                g.text(
                    x + 26,
                    ry + 12.5,
                    dim.name,
                    size=SMALL,
                    fill=dim_ink(self.theme, dim),
                    weight=600,
                    family="mono",
                )
                for j, k in enumerate(idx):
                    cx = x + geo.label_w + (j + 0.5) * geo.col_w
                    cell = geo.cols[k].dim(dim.name)
                    if cell is None:
                        unlisted = geo.cols[k].dims is None  # nothing is listed: not "has none"
                        g.text(
                            cx,
                            ry + 12.5,
                            "?" if unlisted else DOT,
                            size=SMALL,
                            fill=c.muted if unlisted else c.edge,
                            family="mono",
                            anchor="middle",
                        )
                    else:
                        state = size_state(cell, model.mode == "inspect")
                        ink = state in ("read", "plain") and cell.size is not None
                        g.text(
                            cx,
                            ry + 12.5,
                            cell.size_text,
                            size=SMALL,
                            fill=c.ink if ink else c.muted,
                            family="mono",
                            anchor="middle",
                            italic=state == "derived",
                        )
            cursor += len(model.dims) * ROW + 14.0
        return cursor - y - 14.0

    # notation and checks

    def _notation(self, lines: list[str], x: float, y: float, w: float) -> float:
        c = self.theme.colors
        g = self.scene.group(role="notation", title="Notation")
        self._heading(g, x, y + 12, w, "Notation")
        cursor = y + 36.0
        for line in lines:
            cursor = paragraph(
                g,
                x,
                cursor,
                line,
                w,
                size=12.5,
                fill=c.ink,
                family="serif",
                italic=True,
                line_height=1.4,
            )
        return cursor - y - 12.5 * 1.4 + 6

    def _checks(self, checks: list[Check], x: float, y: float, w: float) -> float:
        c = self.theme.colors
        cols = 2 if w >= 640 and len(checks) > 1 else 1
        col_w = (w - (cols - 1) * 24) / cols
        per = math.ceil(len(checks) / cols)
        g = self.scene.group(role="panel", title="Checks")
        self._heading(g, x, y + 12, w, "Checks")
        tallest = 0.0
        for k in range(cols):
            cx, cy = x + k * (col_w + 24), y + 38.0
            for ck in checks[k * per : (k + 1) * per]:
                status_mark(g, cx + 7, cy - 4, ck.status, self.theme, r=6.5)
                lines = wrap(ck.label, col_w - 24, SIZE["label"], "sans", 400)
                for i, line in enumerate(lines):
                    g.text(cx + 24, cy + i * 15, line, size=SIZE["label"], fill=c.ink)
                head = Span(ellipsize(ck.node or "flow", col_w - 24, SMALL, "mono"), family="mono")
                under = [[head]]
                if ck.detail and self.full:
                    if _measure([head, Span("  " + ck.detail)]) <= col_w - 24:
                        under = [[head, Span("  " + ck.detail)]]
                    else:
                        more = wrap(ck.detail, col_w - 24, SMALL, max_lines=3)
                        under += [[Span(t)] for t in more]
                for i, spans in enumerate(under):
                    g.text(cx + 24, cy + len(lines) * 15 + i * 13, spans, size=SMALL, fill=c.muted)
                cy += len(lines) * 15 + 10 + 13 * len(under)
            tallest = max(tallest, cy - y)
        return tallest - 8


@dataclass
class _Geometry:
    """Measures of the ledger."""

    cols: list[NodeView]
    label_w: float
    col_w: float
    heads: list[list[str]]
