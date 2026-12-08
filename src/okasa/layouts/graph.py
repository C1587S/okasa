"""Node-link graph with glyphs, groups, status marks and checks.

Nodes sit in layers. The layers run left to right, or top to bottom when the
figure must fit a narrow width. Data nodes are cards with a glyph and dimension
chips. Operations are circles with a label and the change of dimensions under
them. Stages are bands, and ``one_of`` and ``each_of`` groups are frames.
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from okasa.layouts import Detail, Layout, register
from okasa.provenance import plan_for
from okasa.provenance.doctext import guard_notes, is_document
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
    SIZE,
    broadcast_spans,
    chips_height,
    couples_spans,
    data_box,
    default_members,
    default_tag,
    default_tag_size,
    default_word,
    dim_chips,
    dim_ink,
    dim_spans,
    external_box,
    footer,
    group_frame,
    header_icon,
    icon_room,
    legend,
    node_icon,
    op_symbol,
    or_separator,
    paragraph,
    size_key_spans,
    snap_icons,
    status_mark,
    tall_notice,
    title_block,
    unchosen_members,
    without_guards,
)
from okasa.scene.primitives import Box, Canvas, Group, Scene, Span, Text
from okasa.scene.routing import (
    FrameEdge,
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

__all__ = ["GraphLayout"]

X0 = 32.0  # left margin
PAD = 14.0  # room around the graph for bands and frames
GLYPH = (56.0, 42.0)
CARD_PAD = 8.0
MIN_CARD = 150.0
ROW_CARD = 120.0  # least card width when a flow steps down into rows
MAX_CARD = 300.0
NARROW_CARD = 230.0
ALONE_EXTRA = 70.0  # extra width of a card that is alone in its layer
LR_CARD = 220.0
OP_RADIUS = 14.0
FRAME_TOP = 24.0
FRAME_SIDE = 10.0
HEAD_SIZE = 6.5
GROUP_KINDS = ("one_of", "each_of")
SQUEEZE_NOTE = "Long edges are packed close together to fit the width."


# ------------------------------------------------------------------ frame tags
GROUP_WORDS = {"one_of": "one of", "each_of": "each of"}
TAG_LINE = 13.0
NOTE_GAP = 4.0
BRACKET_ROOM = 12.0  # room above a frame, top to bottom, for the bracket of its edges
TAG_ROOM = 19.0  # height of the line that holds the tag of a default member
TIGHT = 26.0  # gap above a row of a grid that only continues the chains of the row above
GRID_FROM = 8  # a layer with more siblings than this is laid out as a grid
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
    """Assign layers. Return them with a flag that says whether stages are ordered.

    A layer is the longest path from a source. Two rules refine it when they
    can hold. Stages follow each other, so a stage never shares a layer with
    another. The members of one ``one_of`` or ``each_of`` group share a layer.
    Inputs share the first layer. With ``pull`` each one moves next to its first
    consumer instead: a flow with many inputs that cannot share one row.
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
    for use_stage, use_mates in ((True, True), (False, True), (False, False)):
        rank = _fixed_point(order, preds, stage_of, len(stages), mates, use_stage, use_mates)
        if rank is not None:
            break
    else:  # pragma: no cover - the last attempt always converges
        raise AssertionError("ranking failed")
    if pull:
        _pull_sources(order, rank, succs, preds, stage_of if use_stage else {}, mates)
    return rank, use_stage and bool(stages)


def _linked(group: GroupView, succs: dict[str, list[str]]) -> bool:
    """True when one member of a group feeds another one directly."""
    members = set(group.members)
    return any(s in members for m in group.members for s in succs.get(m, ()))


def _fixed_point(
    order: list[str],
    preds: dict[str, list[str]],
    stage_of: dict[str, int],
    n_stages: int,
    mates: list[list[str]],
    use_stage: bool,
    use_mates: bool,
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
        if use_mates:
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
    """Move each source to the layer just before its first consumer."""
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


def _bands_possible(model: SemanticModel, rank: dict[str, int], ordered: bool) -> bool:
    """True when stage bands cannot overlap each other or cover other nodes."""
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


# ------------------------------------------------------------------ shapes


@dataclass
class _Shape:
    """A measured node. ``draw`` paints it with its top left corner at (x, y)."""

    w: float
    h: float
    draw: Callable[[Group, float, float], None]
    anchor: float | None = None  # port line from the top, for LR
    span: float | None = None
    pill: float = 0.0  # half width of an operation circle, for the port stubs


def _measure(spans: list[Span], size: float = SIZE["small"]) -> float:
    return Text(0, 0, tuple(spans), size).width


def _flow(words: list[tuple[list[Span], bool]], width: float) -> list[list[Span]]:
    """Fill words into lines no wider than ``width``. A flag asks for a wider gap."""
    lines: list[list[Span]] = []
    current: list[Span] = []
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
    """Measures and draws nodes for one figure."""

    def __init__(
        self,
        model: SemanticModel,
        theme: Theme,
        detail: str,
        select: str | None,
        icons: Callable[[NodeView], Icon | None] | None = None,
    ) -> None:
        self.model, self.theme, self.detail = model, theme, detail
        self.select = select
        self.icons = icons  # None: no pack was chosen, so no node draws an icon
        self.full = detail == "full"
        self.inspect = model.mode == "inspect"
        self.plan = plan_for(model)
        self.document = is_document(self.plan)
        self.steps = {st.id: st for st in self.plan.steps}
        self._cache: dict[tuple[str, float, float], _Shape] = {}
        self.defaults = default_members(model)
        self.unchosen = unchosen_members(model)
        # every operation of a group with a default keeps room for the tag, so they line up
        self.roomy = {
            m
            for g in model.groups
            if g.kind == "one_of" and g.default in self.defaults
            for m in g.members
        }

    # -- public

    def shape(self, node: NodeView, card_w: float, op_w: float) -> _Shape:
        key = (node.id, card_w, op_w)
        if key not in self._cache:
            if node.is_op:
                self._cache[key] = self._operation(node, op_w)
            elif node.is_external:
                self._cache[key] = self._external(node, card_w)
            else:
                self._cache[key] = self._data(node, card_w)
        return self._cache[key]

    def chip_width(self, dim: Dim) -> float:
        label = f"{dim.name} {dim.size_text}" if self.full else dim.name
        return SIZE["small"] + 3 + text_width(label, SIZE["small"], "mono", 600) + 11

    def min_card(self) -> float:
        widest = max(
            (self.chip_width(d) for n in self.model.nodes if n.dims for d in n.dims), default=0.0
        )
        return max(MIN_CARD, widest + 2 * CARD_PAD)

    def word_floor(self) -> float:
        """Least card width that keeps the longest word of a title whole."""
        need = 0.0
        for n in self.model.nodes:
            if n.is_op:
                continue
            word = max(
                (text_width(w, SIZE["label"], "sans", 600) for w in n.short.split()), default=0
            )
            need = max(need, word + 2 * CARD_PAD + GLYPH[0] * 0.75 + 10 + self._status_room(n) + 2)
        return need

    # -- cards

    def _status_room(self, node: NodeView) -> float:
        """Width that the status mark and its word take at the top right of a card."""
        if not (self.inspect and node.status is not None):
            return 0.0
        return 16.0 + text_width(STATUS_WORDS[node.status], SIZE["small"]) + 4.0

    def _head(self, node: NodeView, cw: float, left: float) -> tuple[list[str], float]:
        room = cw - left - CARD_PAD - self._status_room(node)
        return wrap(node.short, room, SIZE["label"], "sans", 600, 5), room

    def _chips(
        self, node: NodeView, cw: float
    ) -> tuple[float, Callable[[Group, float, float], None]]:
        """Height of the dimension block and a function that draws it."""
        theme = self.theme
        small = SIZE["small"]
        if not node.dims:
            if node.is_external:
                return 0.0, lambda g, x, y: None

            def note(g: Group, x: float, y: float) -> None:
                g.text(x, y + 9, "dimensions not listed", size=small, fill=theme.colors.muted)

            return 15.0, note
        dims = node.dims
        height = chips_height(dims, cw - 2 * CARD_PAD, size=self.full) - 5

        def chips(g: Group, x: float, y: float) -> None:
            dim_chips(
                g, x, y + 13, dims, theme, cw - 2 * CARD_PAD, size=self.full, inspect=self.inspect
            )

        return height, chips

    def _bound(self, node: NodeView, cw: float) -> list[str]:
        """The file line, on one line when it fits, else wrapped to two."""
        if not (self.inspect and node.bound is not None):
            return []
        text = f"{node.bound.format}  {node.bound.name}"
        room = cw - 2 * CARD_PAD
        if text_width(text, SIZE["small"], "mono") <= room:
            return [text]
        return wrap(text, room, SIZE["small"], "mono", 400, 2)

    def _data(self, node: NodeView, cw: float) -> _Shape:
        theme, c = self.theme, self.theme.colors
        icon = node_icon(self.icons, node, self.model.spec)
        # an icon in the header takes the place of the kind default glyph, and its room
        gw, gh = GLYPH if icon is None else (0.0, 0.0)
        if cw < NARROW_CARD:  # a narrow card gives its room to the title
            gw, gh = gw * 0.75, gh * 0.75
        left = CARD_PAD + gw + 10 if icon is None else CARD_PAD + icon_room(icon, theme)
        lines, _ = self._head(node, cw, left)
        tagged = node.id in self.defaults
        word = default_word(self.model, node.id)
        head = max(gh, len(lines) * 15.0 + (TAG_ROOM if node.id in self.defaults else 0.0))
        chips_h, draw_chips = self._chips(node, cw)
        bound = self._bound(node, cw)
        h = (
            CARD_PAD
            + head
            + 7
            + chips_h
            + (6 + 14 + 13 * (len(bound) - 1) if bound else 0)
            + CARD_PAD
        )
        selected = self.select == node.id
        # a dashed card means an unknown size, only that
        unknown = self.inspect and self.full and any(d.size is None for d in node.dims or ())

        def draw(g: Group, x: float, y: float) -> None:
            data_box(g, Box(x, y, cw, h), theme, selected=selected, unknown=unknown)
            if icon is None:
                g.glyph(node.glyph or "tensor", x + CARD_PAD, y + CARD_PAD, gw, gh, dims=node.dims)
            else:
                header_icon(g, icon, x + CARD_PAD, y + CARD_PAD + 11, theme)
            for i, line in enumerate(lines):
                g.text(
                    x + left,
                    y + CARD_PAD + 11 + i * 15,
                    line,
                    size=SIZE["label"],
                    fill=c.ink,
                    weight=600,
                )
            if tagged:  # inside the card, under its name: no edge passes there
                default_tag(
                    g, x + left, y + CARD_PAD + len(lines) * 15 + 2, theme, left=True, word=word
                )
            top = y + CARD_PAD + head + 7
            draw_chips(g, x + CARD_PAD, top)
            for i, line in enumerate(bound):
                g.text(
                    x + CARD_PAD,
                    top + chips_h + 6 + 9 + i * 13,
                    line,
                    size=SIZE["small"],
                    fill=c.muted,
                    family="mono",
                )
            first = text_width(lines[0], SIZE["label"], "sans", 600) if lines else 0.0
            self._status(g, node, x + cw - 11, y + 11, x + left + first + 8)

        return _Shape(cw, h, draw)

    def _external(self, node: NodeView, cw: float) -> _Shape:
        theme, c = self.theme, self.theme.colors
        icon = node_icon(self.icons, node, self.model.spec)
        left = CARD_PAD + icon_room(icon, theme)
        lines, _ = self._head(node, cw, left)
        system = getattr(node.spec, "system", None)
        tag = [Span("external", weight=600)]
        tag_lines = [tag]
        if system:
            joined = [*tag, Span("  " + system, family="mono")]
            if _measure(joined) <= cw - 2 * CARD_PAD:
                tag_lines = [joined]
            else:
                tag_lines = [
                    tag,
                    [Span(ellipsize(system, cw - 2 * CARD_PAD, 11, "mono"), family="mono")],
                ]
        chips_h, draw_chips = self._chips(node, cw)
        tagged = node.id in self.defaults
        word = default_word(self.model, node.id)
        room = TAG_ROOM if node.id in self.defaults else 0.0
        body = len(lines) * 15 + room + 4 + len(tag_lines) * 14
        h = CARD_PAD + body + (7 + chips_h if chips_h else 0) + CARD_PAD
        selected = self.select == node.id

        def draw(g: Group, x: float, y: float) -> None:
            external_box(g, Box(x, y, cw, h), theme, selected=selected)
            base = y + CARD_PAD + 11
            header_icon(g, icon, x + CARD_PAD, base, theme)
            for i, line in enumerate(lines):
                g.text(x + left, base + i * 15, line, size=SIZE["label"], fill=c.ink, weight=600)
            if tagged:
                default_tag(
                    g, x + CARD_PAD, base + len(lines) * 15 - 9, theme, left=True, word=word
                )
            base += len(lines) * 15 + room + 4 - 2
            for j, spans in enumerate(tag_lines):
                g.text(x + CARD_PAD, base + j * 14, spans, size=SIZE["small"], fill=c.muted)
            draw_chips(g, x + CARD_PAD, y + CARD_PAD + body + 7)
            first = text_width(lines[0], SIZE["label"], "sans", 600) if lines else 0.0
            self._status(g, node, x + cw - 11, y + 11 + 6, x + left + first + 8)

        return _Shape(cw, h, draw)

    # -- operations

    def _change_words(self, node: NodeView) -> list[tuple[list[Span], bool]]:
        theme, c = self.theme, self.theme.colors

        def name(text: str, dim: Dim | None) -> Span:
            fill = dim_ink(theme, dim) if dim is not None else c.muted
            return Span(text, fill=fill, weight=600, family="mono")

        def dim_of(ch: DimChange, which: str = "") -> Dim | None:
            if which == "into" and ch.into:
                return node.dim(ch.into)
            return ch.before or ch.after or node.dim(ch.name)

        changes = node.changed()
        words: list[tuple[list[Span], bool]] = []
        first, rest = self._key(node)  # a document contracts one column into a key of several

        def arrow(text: str) -> Span:
            return Span(text, fill=c.muted)

        for ch in changes:
            if ch.kind == "contract" and ch.into:
                into = dim_of(ch, "into")
                words.append(
                    (
                        [
                            name(ch.name, dim_of(ch)),
                            arrow(" → "),
                            name(ch.into, into or dim_of(ch)),
                            *(
                                x
                                for more in (rest if ch.into == first else ())
                                for x in (arrow(", "), name(more, node.dim(more)))
                            ),
                            *([Span(overlap_suffix(node), fill=c.muted)] if node.overlaps else []),
                        ],
                        True,
                    )
                )
        for ch in changes:
            if ch.kind == "rename" and ch.into:
                words.append(
                    (
                        [name(ch.name, dim_of(ch)), arrow(" ⇒ "), name(ch.into, node.dim(ch.into))],
                        True,
                    )
                )
        for ch in changes:
            if ch.kind == "select":
                size = ch.after.size if ch.after is not None else None
                tail = f"[{size}]" if self.full and size is not None else "[subset]"
                if node.decided_by(ch.name):
                    tail = " " + select_by_words(self.model, node, ch.name)
                subset = [Span("⊂ ", fill=c.muted)] if node.decided_by(ch.name) else []
                words.append(([*subset, name(ch.name, dim_of(ch)), Span(tail, fill=c.muted)], True))
            elif ch.kind == "drop":
                words.append(
                    ([name(ch.name, dim_of(ch)), Span(" = one label", fill=c.muted)], True)
                )
            elif ch.kind == "keep":
                words.append(([name(ch.name, dim_of(ch)), Span(" = 1", fill=c.muted)], True))
        for sign, kind in (("−", "reduce"), ("+", "introduce")):
            names = [ch for ch in changes if ch.kind == kind and ch.name not in rest]
            for k, ch in enumerate(names):
                spans: list[Span] = []
                if k == 0:
                    spans.append(Span(f"{sign} ", fill=c.muted, weight=600))
                spans.append(name(ch.name, dim_of(ch) or node.dim(ch.name)))
                if k < len(names) - 1:
                    spans.append(Span(",", fill=c.muted))
                words.append((spans, k == 0))
        if node.couples:
            words.append((couples_spans(node, theme), True))
        if broadcast_dims(node):
            words.append((broadcast_spans(node, theme), True))
        return words

    def _key(self, node: NodeView) -> tuple[str, list[str]]:
        """The first column of the key a document contracts one column into, and the others."""
        step = self.steps.get(node.id)
        if step is None or not self.document:
            return "", []
        first = next((t.into for t in step.transform if t.kind == "contract-into"), None)
        more = [t.dim for t in step.transform if t.kind == "introduce" and t.into]
        return (first, more) if first and more else ("", [])

    def _guards(self, node: NodeView, width: float) -> list[str]:
        """Caption lines under the label of a step that guards read: what each refuses."""
        step = self.steps.get(node.id)
        if step is None or not self.document:
            return []
        lines: list[str] = []
        for note in guard_notes(self.plan, step, short=True):
            lines += wrap(note, width, SIZE["small"], "sans", 400)
        return lines

    def _notes(self, node: NodeView) -> list[str]:
        notes = [n for n in node.spec.notes if n.strip()]
        additive = [n for n in notes if "not additive" in n.lower()]
        if not self.full:
            return additive[:1]
        rest = [n for n in notes if n not in additive]
        return [*additive, *rest]

    def _operation(self, node: NodeView, ow: float) -> _Shape:
        theme, c = self.theme, self.theme.colors
        small = SIZE["small"]
        symbol = node.symbol
        half = symbol_mark(symbol, r=OP_RADIUS).half
        selected = self.select == node.id
        label_lines = wrap(node.label, ow, SIZE["label"], "sans", 600 if selected else 400, 3)
        out = node.id in self.unchosen  # an alternative the config did not choose: title only
        change = [] if out else _flow(self._change_words(node), ow)
        guards = [] if out else self._guards(node, ow)
        bare = self.document and not getattr(node.spec, "symbol", None)  # no ƒ without notation
        notes = [] if out else self._notes(node)
        # one note per paragraph, never cut: notes carry the method
        paragraphs = [note_lines(note, ow, size=small) for note in notes]
        placed_notes, notes_h = stack(paragraphs, 14.8, gap=NOTE_GAP, top=small * 0.72)
        rows = formula_rows(node.spec if self.full and not out else None, ow, words_size=12.5)
        placed_rows, rows_h = stack([rows], 16.5, top=12.5 * 0.72)

        widths = [2 * half + 16]
        if self.inspect and node.status is not None:
            word_w = text_width(STATUS_WORDS[node.status], small)
            widths.append(2 * (half + 12 + word_w))
        widths += [text_width(t, SIZE["label"], "sans", 600) for t in label_lines]
        widths += [text_width(t, small, "sans", 400) for t in guards]
        widths += [_measure(line) for line in change]
        widths += [line.width for line, _ in placed_notes + placed_rows]
        w = math.ceil(max(widths)) + 4
        cy = 18.0
        y_label = cy + OP_RADIUS + 16
        tagged = node.id in self.defaults
        word = default_word(self.model, node.id)
        y_tag = y_label + len(label_lines) * 15 - 9
        roomy = node.id in self.roomy
        y_guard = y_label + len(label_lines) * 15 + (TAG_ROOM if roomy else 0.0)
        y_change = y_guard + len(guards) * 14.5 + (3 if guards else 0)
        y_notes = y_change + len(change) * 14.5 + (3 if change else 0)
        y_formula = y_notes + notes_h + (3 if placed_notes else 0)
        h = math.ceil(y_formula + rows_h + (3 if placed_rows else 0))
        h = max(h, math.ceil(y_label + 4 + (TAG_ROOM if roomy else 0.0)))

        def draw(g: Group, x: float, y: float) -> None:
            cx = x + w / 2
            if out:
                g.circle(cx, y + cy, OP_RADIUS, fill=c.card, stroke=c.muted, sw=1.2, dash="4 3")
            elif bare:  # a plain circle: the op has no symbol, and a placeholder says nothing
                g.circle(cx, y + cy, 10, fill=c.card, stroke=c.ink, sw=1.5)
            else:
                op_symbol(g, cx, y + cy, symbol, theme, selected=selected, r=OP_RADIUS)
            for i, line in enumerate(label_lines):
                g.text(
                    cx,
                    y + y_label + i * 15,
                    line,
                    size=SIZE["label"],
                    fill=c.muted if out else c.ink,
                    weight=600 if selected else 400,
                    anchor="middle",
                )
            for i, line in enumerate(guards):
                g.text(cx, y + y_guard + 11 + i * 14.5 - 3, line, size=small, fill=c.ink,
                       anchor="middle")  # fmt: skip
            if tagged:  # under the name of the operation: no edge passes there
                tw, _ = default_tag_size(word)
                default_tag(g, cx - tw / 2, y + y_tag, theme, left=True, word=word)
            for i, spans in enumerate(change):
                g.text(
                    cx,
                    y + y_change + 11 + i * 14.5 - 3,
                    spans,
                    size=small,
                    fill=c.muted,
                    anchor="middle",
                )
            for row, off in placed_notes:
                row.draw(g, cx, y + y_notes + 11 + off - 3, fill=c.muted, anchor="middle")
            for row, off in placed_rows:
                row.draw(g, cx, y + y_formula + 12 + off - 3, fill=c.ink, anchor="middle")
            self._status(g, node, cx + half - 1, y + cy - OP_RADIUS + 1, x + w - 4, right=True)

        return _Shape(w, h, draw, anchor=cy, span=2 * OP_RADIUS, pill=half)

    def _status(
        self,
        g: Group,
        node: NodeView,
        cx: float,
        cy: float,
        limit: float | None = None,
        *,
        right: bool = False,
    ) -> None:
        """Draw the status mark and its word, left of the mark or right of it with ``right``."""
        if not (self.inspect and node.status is not None):
            return
        status_mark(g, cx, cy, node.status, self.theme)
        word = STATUS_WORDS[node.status]
        small = SIZE["small"]
        fill = self.theme.colors.muted
        if right:
            g.text(cx + 9, cy + 4, word, size=small, fill=fill)
        else:
            g.text(cx - 9, cy + 4, word, size=small, fill=fill, anchor="end")


# ------------------------------------------------------------------ the layout


@dataclass
class _Plan:
    """Everything the drawing needs."""

    layout: LayeredLayout
    shapes: dict[str, _Shape]
    rank: dict[str, int]
    direction: str
    bands: bool
    frames: bool
    head_pad: float
    graph_w: float
    frame_top: float = FRAME_TOP
    squeeze: float = 1.0
    trunks: list[BundleRoute] = field(default_factory=list)


@register("graph")
class GraphLayout(Layout):
    """Node-link graph with glyphs, groups, status marks and checks. Best for branches.

    Options
    -------
    direction
        ``lr`` or ``tb``, in any case. The default ``lr`` goes left to right. When
        the figure is wider than ``width`` it steps down into rows, and only when
        no rows fit does it turn top to bottom, with a note. ``auto`` means ``lr``.
    select
        Id of a node to highlight.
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
        "select": None,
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
        card_w: float,
        cap: int | None,
        base: dict[str, int],
        ordered: bool,
        target: float | None = None,
        squeeze: float = 1.0,
        gap: float | None = None,
    ) -> _Plan:
        lr = direction == "LR"
        op_w = min(170.0, max(card_w - 20.0, 100.0)) if lr else min(max(card_w - 20, 150.0), 240.0)
        cluster = _clusters(model)
        tight: set[int] = set()  # rows that continue a chain of the row above
        rank = _split_rows(model, base, cluster, cap, tight) if cap else base
        alone = {r for r in set(rank.values()) if list(rank.values()).count(r) == 1}
        # a card alone in its layer has room to grow to the right: its title keeps its lines
        room = {
            n.id: min(MAX_CARD - card_w, ALONE_EXTRA)
            if (not lr and n.is_data and rank[n.id] in alone and getattr(self, "_grow", True))
            else 0.0
            for n in model.nodes
        }
        measured = {n.id: shapes.shape(n, card_w + room[n.id], op_w) for n in model.nodes}
        nodes = [
            LayerNode(
                n.id,
                measured[n.id].w,
                measured[n.id].h,
                rank=rank[n.id],
                cluster=cluster[n.id],
                anchor=measured[n.id].anchor if lr else (card_w / 2 if room[n.id] > 0 else None),
                span=measured[n.id].span if lr else None,
                side=(measured[n.id].anchor or 0.0, measured[n.id].pill)
                if not lr and measured[n.id].pill
                else None,
                mark=measured[n.id].anchor if not lr and measured[n.id].pill else None,
            )
            for n in model.nodes
        ]
        frames = any(c is not None for c in cluster.values())
        bands = _bands_possible(model, rank, ordered)
        head_pad = (
            46.0
            if shapes.full and any(g.sublabel for g in model.groups if g.kind == "stage")
            else 32.0
        )
        tag_extra = 0.0
        for g in model.groups:
            if g.kind in GROUP_KINDS:
                widths = [measured[m].w for m in g.members if m in measured]
                if widths:
                    lines = _tag_lines(g, max(widths) + 2 * FRAME_SIDE, shapes.full)
                    tag_extra = max(tag_extra, TAG_LINE * (len(lines) - 1))
        top = FRAME_TOP + tag_extra
        rank_gap = gap if (lr and gap) else 56.0 if lr else 56.0 + (top if frames else 0.0)
        extra: dict[int, float] = {}
        if bands and not lr:
            need = 12 + 8 + head_pad + (top + BRACKET_ROOM if frames else 0.0) + 20 - rank_gap
            for _, lo, _ in _stage_ranges(model, rank)[1:]:
                extra[lo] = max(0.0, need)
        for r in tight:  # one straight edge per column: a short gap is enough
            extra[r] = min(extra.get(r, 0.0), TIGHT - rank_gap)
        pad = (top, FRAME_SIDE) if (frames and lr) else (FRAME_SIDE, FRAME_SIDE)
        keep = frame_keeps(model, rank, FRAME_SIDE if lr else top, FRAME_SIDE)
        if shapes.full:  # a straight end for the port name of every input
            keep = port_keeps(model, rank, lr, FRAME_SIDE if lr else top, keep)
        if bands and not lr:  # the heading of a stage band is no place for a bend
            for _, lo, _ in _stage_ranges(model, rank)[1:]:
                before, after = keep.get(lo, (0.0, 0.0))
                heading = 8.0 + head_pad + (top + BRACKET_ROOM if frames else 0.0)
                keep = {**keep, lo: (max(before, heading), after)}

        pairs = [(e.source, e.target) for e in model.edges]
        bundles = [] if lr else find_bundles(pairs, rank)  # fans into a grid: one trunk
        bundled = frozenset(e for b in bundles for e in b.edges)

        def run(detached: frozenset[tuple[str, str]] = frozenset()) -> LayeredLayout:
            return layered_layout(
                nodes,
                pairs + align_edges(model, rank),
                direction=direction,
                rank_gap=rank_gap,
                node_gap=28.0 if lr else 24.0,
                cluster_pad=pad if frames else (0.0, 0.0),
                extra_gap=extra,
                squeeze=squeeze,
                columns=columns(model, rank),
                keep=keep,
                detached=detached | bundled,
                orthogonal=not getattr(self, "_loose", False),
            )

        layout = run()
        layout, trunks = route_bundles(layout, bundles)
        if lr and target is not None:
            layout = self._wrap(layout, model, rank, target, bands, frames, head_pad, top, run)
        return _Plan(
            layout,
            measured,
            rank,
            direction,
            bands,
            frames,
            head_pad,
            layout.width,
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
        bands: bool,
        frames: bool,
        head_pad: float,
        top: float,
        run: Callable[[frozenset[tuple[str, str]]], LayeredLayout],
    ) -> LayeredLayout:
        mode, _ = check_wrap_options(self.opt["wrap"], self.opt["wrap_width"])
        stages = [(lo, hi) for _, lo, hi in _stage_ranges(model, rank)] if bands else []
        together = []
        for g in model.groups:
            rs = [rank[m] for m in g.members if m in rank]
            if g.kind in GROUP_KINDS and rs and min(rs) < max(rs):
                together.append((min(rs), max(rs)))
        has_stages = bool(_stage_ranges(model, rank)) and not bands
        lead = (head_pad if bands else 0.0) + (top if frames else 0.0)
        lead += (10.0 if has_stages else 4.0) + 6.0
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
        # inputs in one row first, then inputs next to their first consumer. A flow
        # that still does not fit gives up the wider lone cards, then the straight
        # spine and the lanes
        tried: list[tuple[_Plan, bool, bool]] = []
        for loose, grow in ((False, True), (False, False), (True, False)):
            self._loose, self._grow = loose, grow
            for pull in (False, True):
                plan = self._arrange_as(model, shapes, avail, "tb", pull)
                if pull or _one_row(model, plan.rank):
                    if avail is None or plan.graph_w <= avail:
                        return plan
                    tried.append((plan, loose, grow))
        # a relayout while painting routes the same way
        plan, self._loose, self._grow = min(tried, key=lambda t: t[0].graph_w)
        return plan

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
            for loose in (False, True):
                self._loose, self._grow = loose, False
                if rows and avail is not None:
                    plan = pick_row_plan(
                        self._lr_sizes(shapes),
                        lambda size, pull: self._row_plan(model, shapes, avail, size, pull),
                        lambda p: p.layout,
                        lambda p: p.graph_w,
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
                        avail is None or plan.graph_w <= avail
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
                            p.graph_w,
                        ),
                    )
        self._loose, self._grow = False, True
        return None

    def _lr_sizes(self, shapes: _Shapes) -> list[tuple[float, float]]:
        """Card width and rank gap to try in rows, widest first."""
        top = max(LR_CARD, shapes.min_card())
        floor = max(ROW_CARD, shapes.min_card() - (MIN_CARD - ROW_CARD), shapes.word_floor())
        cards = sorted(
            {top, *(c for c in (200.0, 180.0, 165.0, 150.0, 135.0) if floor < c < top), floor},
            reverse=True,
        )
        return [(c, g) for c in cards for g in (56.0, 36.0)]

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
            return self._plan(
                model, shapes, "LR", max(LR_CARD, shapes.min_card()), None, base, ordered, target
            )
        width = avail if avail is not None else 700.0 - 84.0
        counts: dict[int, int] = {}
        for r in base.values():
            counts[r] = counts.get(r, 0) + 1
        k_max = max(counts.values(), default=1)
        card_min = shapes.min_card()
        # inputs keep one row: smaller cards first. A grid of siblings uses the old floors
        floors = (card_min,) if not pull or k_max > GRID_FROM else (max(card_min, 200.0), card_min)
        for floor in floors:
            for cap in cap_candidates(k_max):
                top = min(MAX_CARD, (width - (cap - 1) * 24.0) / cap)
                card = top
                while card >= floor - 1e-6:
                    plan = self._plan(
                        model, shapes, "TB", card, cap if cap < k_max else None, base, ordered
                    )
                    if plan.graph_w <= width and (pull or _one_row(model, plan.rank)):
                        return plan
                    card -= 20.0
        last = self._plan(model, shapes, "TB", card_min, 1, base, ordered)
        for squeeze in SQUEEZE:  # many long edges: pack their lanes
            if last.graph_w <= width:
                break
            last = self._plan(model, shapes, "TB", card_min, 1, base, ordered, None, squeeze)
        return last

    # ------------------------------------------------------------ build

    def build(self, model: SemanticModel, *, detail: Detail, theme: Theme) -> Scene:
        model = without_guards(model)  # a guard of a document is a line, not a node
        select = self.opt["select"]
        if select is not None and select not in {n.id for n in model.nodes}:
            raise ValueError(f"select: flow {model.id!r} has no node {select!r}")
        shapes = _Shapes(model, theme, detail, select, self.icon_resolver(model))
        # frames and status marks reach beyond the nodes: they keep the room at the right
        side = (
            PAD
            if model.mode == "inspect"
            or any(g.kind in GROUP_KINDS or g.kind == "stage" for g in model.groups)
            else 0.0
        )
        avail = None if self.width is None else self.width - (X0 + PAD + side + 24.0)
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


# ------------------------------------------------------------------ drawing


class _Painter:
    """Draws a planned graph into a scene."""

    def __init__(
        self,
        layout: GraphLayout,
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
        self.width = layout.width
        self.scene = Scene(theme=theme, title=model.title)
        self.taken: list[Box] = []
        self.movable: list[tuple[Group, float, float]] = []  # tags and titles that may slide
        self.whole: dict[str, tuple[Box, float]] = {}  # frames that hold all members
        self.member_boxes: dict[str, list[Box]] = {}  # the member boxes of those frames
        self.bracketed = False  # a bracket is drawn, so the key names it

    def paint(self) -> Scene:
        model, plan, scene = self.model, self.plan, self.scene
        content_w = self._content_width()
        probe = Group()
        top = title_block(probe, model, self.theme, x=X0, y=40, width=content_w, detail=self.detail)
        title_block(scene, model, self.theme, x=X0, y=40, width=content_w, detail=self.detail)
        stages = _stage_ranges(model, plan.rank)
        bands = plan.bands
        tags = bool(stages) and not bands
        lead = (plan.head_pad if bands else 0.0) + (plan.frame_top if plan.frames else 0.0)
        lead += 10.0 if tags else 4.0
        ox, oy = X0 + PAD, top + lead + 6.0
        self._offset = (ox, oy)
        boxes = {i: b.moved(ox, oy) for i, b in plan.layout.boxes.items()}
        routes = {
            k: tuple((x + ox, y + oy) for x, y in pts) for k, pts in plan.layout.routes.items()
        }
        bottom = oy + plan.layout.height + PAD

        if bands:
            self._bands(stages, boxes, ox, oy, bottom)
        self._frames(boxes)
        self._edges(boxes, routes)
        for node in model.nodes:
            g = scene.group(node=node.id, role="node", title=node.label)
            box = boxes[node.id]
            plan.shapes[node.id].draw(g, box.x, box.y)
        if tags:
            self._stage_tags(stages, boxes)
        clear_of_edges(scene, self.movable)
        label_edges(scene, self._requests, size=SIZE["small"], fill=self.theme.colors.muted)

        y = bottom + 24.0
        if tags:
            y = self._stage_key(stages, y, content_w)
        y = self._panels(y, content_w)
        if self.opt["legend"]:
            y = legend(scene, X0, y + 4, model.dims, self.theme, content_w, marks=self._marks())
        if model.mode == "inspect":
            y = self._key(y)
        y = self._unused_dims(y, content_w)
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
            guards=False,  # a guard is a line under the step it reads
        )
        scene.meta["layout"] = "graph"
        scene.meta["direction"] = plan.direction
        data = sum(1 for n in model.nodes if n.is_data)
        ops = sum(1 for n in model.nodes if n.is_op)
        scene.desc = (
            f"Graph of {model.title}: {data} data node{'s' if data != 1 else ''}, "
            f"{ops} operation{'s' if ops != 1 else ''}"
            + (f", {len(model.checks)} checks" if model.mode == "inspect" and model.checks else "")
            + "."
        )
        report(scene, model)
        return scene.fit()

    def _key(self, y: float) -> float:
        """The key of the three size styles, drawn in inspect mode."""
        c = self.theme.colors
        g = self.scene.group(role="legend")
        spans = size_key_spans(self.theme)
        g.text(X0, y + 14, spans, size=SIZE["small"], fill=c.muted)
        return y + 22

    def _unused_dims(self, y: float, width: float) -> float:
        """Name the flow-wide dimensions that no node of the figure carries."""
        used = {d.name for n in self.model.nodes for d in n.dims or ()}
        used |= {c.name for n in self.model.nodes for c in n.changes}
        used |= {c.into for n in self.model.nodes for c in n.changes if c.into}
        rest = [d for d in self.model.dims if d.name not in used]
        if not rest:
            return y
        spans = [Span("Also named in the spec  ", fill=self.theme.colors.muted)]
        for span in dim_spans(rest, self.theme, sizes=False, sep=", "):
            family = "mono" if span.weight else None
            spans.append(Span(span.text, span.fill, span.weight, None, family))
        g = self.scene.group(role="legend")
        g.text(X0, y + 14, spans, size=SIZE["small"], fill=self.theme.colors.muted)
        return y + 18

    # -- sizes

    def _content_width(self) -> float:
        floor = 640.0
        if self.width is not None:
            return self.width - X0 - 24.0
        return max(self.plan.graph_w + 2 * PAD, floor)

    def _marks(self) -> list[str]:
        model = self.model
        marks = ["data", "op"]
        if any(n.is_external for n in model.nodes):
            marks.append("external")
        kinds = {g.kind for g in model.groups}
        marks += [k for k in GROUP_KINDS if k in kinds]
        if self.bracketed:
            marks.append("bracket")
        if self.detail == "full":
            marks.append("unknown")
        if model.mode == "inspect":
            marks.append("status")
        return marks

    # -- stages

    def _band_box(
        self, lo: float, hi: float, ox: float, oy: float, row_top: float, row_bottom: float
    ) -> Box:
        pad = self.plan.head_pad + (self.plan.frame_top if self.plan.frames else 0.0)
        if self.plan.frames and not self.lr:  # the bracket of a frame sits above it
            pad += BRACKET_ROOM
        if self.lr:
            top = oy + row_top - pad
            return Box(lo - 12, top, hi - lo + 24, oy + row_bottom + PAD - top)
        gw = self.plan.layout.width
        return Box(ox - PAD, lo - pad, gw + 2 * PAD, hi - lo + pad + 12)

    def _pieces(
        self, stages: list[tuple[GroupView, int, int]], boxes: dict[str, Box], ox: float, oy: float
    ) -> list[tuple[GroupView, Box, bool, int]]:
        """Bands of the stages. A stage that spans several rows has one band per row.

        Each entry holds the stage, its band, whether it is the first band of the
        stage and the index of its row.
        """
        layout, rank = self.plan.layout, self.plan.rank
        out: list[tuple[GroupView, Box, bool, int]] = []
        rows = layout_rows(layout)
        for g, lo, hi in stages:
            if not self.lr:
                members = [boxes[m] for m in g.members if m in boxes]
                a, z = min(b.y for b in members), max(b.y2 for b in members)
                out.append((g, self._band_box(a, z, ox, oy, 0.0, 0.0), True, 0))
                continue
            for k, first_rank, last_rank, first in stage_pieces(layout, lo, hi):
                members = [
                    boxes[m] for m in g.members if m in boxes and first_rank <= rank[m] <= last_rank
                ]
                if not members:
                    continue
                a, z = min(b.x for b in members), max(b.x2 for b in members)
                box = self._band_box(a, z, ox, oy, rows[k].top, rows[k].bottom)
                out.append((g, box, first, k))
        return out

    def _bands(
        self,
        stages: list[tuple[GroupView, int, int]],
        boxes: dict[str, Box],
        ox: float,
        oy: float,
        bottom: float,
    ) -> None:
        pieces = self._pieces(stages, boxes, ox, oy)
        for n, (g, box, first, row) in enumerate(pieces):
            room = box.w - 20
            if self.lr:  # widen to the right when the heading is longer than the band
                need = self._heading_width(g, first) + 20
                follows = n + 1 < len(pieces) and pieces[n + 1][3] == row
                limit = pieces[n + 1][1].x - 8 - box.x if follows else need
                if need > box.w:
                    box = Box(box.x, box.y, min(need, max(limit, box.w)), box.h)
                room = box.w - 20
            stag = _short_tag(g.tag)
            lead_w = text_width(f"{stag}  ", 12, "sans", 700) if stag else 0
            title = _fitting_title(g.title, first, room - lead_w, 12.0)
            label = ellipsize(title, room - lead_w, 12, "sans", 600)
            sub = g.sublabel
            if sub and self.detail == "full" and first:
                sub = ellipsize(sub, room, SIZE["small"], "mono")
            else:
                sub = None
            frame = group_frame(
                self.scene,
                box,
                "stage",
                self.theme,
                label=label,
                tag=stag,
                sublabel=sub,
                detail=self.detail,
            )
            frame.title = g.title
            self.movable.append((gather_texts(frame, "stage-title"), box.x + 10, box.x2 - 10))

    def _heading_width(self, g: GroupView, first: bool = True) -> float:
        stag = _short_tag(g.tag)
        head = text_width(f"{stag}  ", 12, "sans", 700) if stag else 0.0
        head += text_width(g.title if first else f"{g.title} (continued)", 12, "sans", 600)
        if g.sublabel and self.detail == "full" and first:
            head = max(head, text_width(g.sublabel, SIZE["small"], "mono"))
        return min(head, 360.0)  # a far longer heading is cut

    def _stage_tags(self, stages: list[tuple[GroupView, int, int]], boxes: dict[str, Box]) -> None:
        c = self.theme.colors
        for g, _, _ in stages:
            letter = _short_tag(g.tag) or chr(97 + [s[0].id for s in stages].index(g.id))
            for m in g.members:
                box = boxes.get(m)
                if box is None:
                    continue
                node = self.model.node(m)
                x = (
                    box.x + 8
                    if not node.is_op
                    else box.x + box.w / 2 - self.plan.shapes[m].pill - 22
                )
                y = box.y - 8 if not node.is_op else box.y + 18 - 7
                grp = self.scene.group(role="stage-tag", data={"stage": g.id})
                w = max(16.0, text_width(letter, SIZE["small"], "sans", 700) + 10)
                grp.rect(x, y, w, 15, fill=c.ink, rx=3)
                grp.text(
                    x + w / 2,
                    y + 11.5,
                    letter,
                    size=SIZE["small"],
                    fill=c.canvas,
                    weight=700,
                    anchor="middle",
                )

    def _stage_key(self, stages: list[tuple[GroupView, int, int]], y: float, width: float) -> float:
        c = self.theme.colors
        g = self.scene.group(role="stage-key")
        x, size = X0, SIZE["small"]
        g.text(x, y, "Stages", size=size, fill=c.muted, weight=700)
        x += text_width("Stages", size, "sans", 700) + 12
        for k, (grp, _, _) in enumerate(stages):
            letter = _short_tag(grp.tag) or chr(97 + k)
            spans = [Span(letter + " ", fill=c.ink, weight=700), Span(grp.title, fill=c.muted)]
            w = _measure(spans) + 18
            if x > X0 + 60 and x + w > X0 + width:
                x, y = X0, y + size + 9
            if x + w > X0 + width:  # one entry wider than the line: wrap its title
                room = max(X0 + width - x - text_width(letter + " ", size, "sans", 700), 40.0)
                lines = wrap(grp.title, room, size)
                first = [Span(letter + " ", fill=c.ink, weight=700), Span(lines[0], fill=c.muted)]
                g.text(x, y, first, size=size, fill=c.muted)
                for extra in lines[1:]:
                    y += size + 3
                    g.text(
                        x + text_width(letter + " ", size, "sans", 700),
                        y,
                        extra,
                        size=size,
                        fill=c.muted,
                    )
                x += w
                continue
            g.text(x, y, spans, size=size, fill=c.muted)
            x += w
        return y + 18

    # -- groups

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
        theme, model = self.theme, self.model
        found: list[tuple[float, GroupView, list[str], Box]] = []
        for g in model.groups:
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
            by_rank: dict[int, list[str]] = {}  # members in several layers: one frame per layer
            for m in ids:
                by_rank.setdefault(self.plan.rank[m], []).append(m)
            for part in by_rank.values():
                box = self._frame_box(part, boxes, g)
                if box is not None:
                    found.append((-box.w * box.h, g, part, box))
        found.sort(key=lambda f: f[0])
        for _, g, ids, box in found:
            lines = _tag_lines(g, box.w, self.detail == "full")
            frame = _draw_frame(self.scene, box, g.kind, theme, lines)
            tag = next(c for c in frame.children if isinstance(c, Group))
            self.movable.append((tag, box.x + 8, box.x2 - 8))
            frame.title = f"{GROUP_WORDS[g.kind]}: {g.title}"
            w = max(text_width(ln, SIZE["small"]) for ln in lines)
            self.taken.append(Box(box.x + 10, box.y + 4, w, TAG_LINE * len(lines) + 1))
            if g.kind == "one_of" and len(ids) > 1:
                order = sorted(
                    ids, key=lambda i: (self.plan.rank[i], boxes[i].y if self.lr else boxes[i].x)
                )
                self._separators(frame, box, [(self.plan.rank[i], boxes[i]) for i in order])

    def _union(self, boxes: list[Box]) -> Box:
        out = boxes[0]
        for b in boxes[1:]:
            out = out.union(b)
        return out

    def _separators(self, canvas: Canvas, frame: Box, members: list[tuple[int, Box]]) -> None:
        for (ra, a), (rb, b) in itertools.pairwise(members):
            side_by_side = ra == rb and not self.lr
            if side_by_side:
                x = (a.x2 + b.x) / 2
                top, bottom = min(a.y, b.y) - 4, max(a.y2, b.y2) + 4  # this row only
                or_separator(canvas, x, top, bottom, self.theme)
            else:
                lo, hi = sorted((a.y2, b.y)) if self.lr else (a.y2, b.y)
                or_separator(
                    canvas, (lo + hi) / 2, frame.x + 8, frame.x2 - 8, self.theme, horizontal=True
                )

    # -- edges

    def _route(
        self, key: tuple[str, str], pts: tuple[Point, ...], *, head: bool = True, tail: bool = True
    ) -> list[Point]:
        """Add the stubs of operation circles to a route. ``head`` and ``tail`` select the ends."""
        out = list(pts)
        if not self.lr:
            return out
        source, target = self.plan.shapes[key[0]], self.plan.shapes[key[1]]
        if source.pill and head:
            x, y = out[0]
            out.insert(0, (x - source.w / 2 + source.pill, y))
        if target.pill and tail:
            x, y = out[-1]
            out.append((x + target.w / 2 - target.pill, y))
        return out

    def _merged(self, routes: dict[tuple[str, str], tuple[Point, ...]]) -> list[FrameEdge]:
        """Merge the edges of ``one_of`` groups that end at their frame."""
        merges = plan_merges(self.model)
        merged = frame_edges(
            merges, self.whole, routes, self.plan.direction, members=self.member_boxes
        )
        self.bracketed = bool(merged)
        return merged

    def _edges(
        self, boxes: dict[str, Box], routes: dict[tuple[str, str], tuple[Point, ...]]
    ) -> None:
        merged = self._merged(routes)
        hidden = hidden_pairs(merged)
        trim = HEAD_SIZE * 0.8
        full = self.detail == "full"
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
            pts = self._route(key, routes[key])
            self.routes_final[key] = pts
            g = self.scene.group(role="edge", data={"source": e.source, "target": e.target})
            g.title = f"{e.source} to {e.target}"
            dash = {"reference": "5 4", "control": "1.5 3.5"}.get(e.kind)
            self._stroke(g, pts, dash, trim)
            name = self.model.node(e.source).short
            self._request(g, pts[-1], e.port, name, key in between, full, e.source, e.target)
        for fe in merged:
            m = fe.merged
            member = m.pairs[0][1] if m.incoming else m.pairs[0][0]
            key = (m.outside, member) if m.incoming else (member, m.outside)
            pts = self._route(key, fe.points, head=m.incoming, tail=not m.incoming)
            for p in m.pairs:
                self.routes_final[p] = pts
            g = self.scene.group(role="edge", data=m.data())
            g.title = f"{m.source} to {m.target}"
            dash = {"reference": "5 4", "control": "1.5 3.5"}.get(m.kind)
            self._stroke(g, pts, dash, trim)
            draw_bracket(g, fe, self.theme, self.lr)
            name = self.model.node(m.outside).short if m.incoming else self._title(m.group)
            self._request(g, pts[-1], m.port, name, fe.rep in between, full, m.source, m.target)

    def _title(self, group: str) -> str:
        return next((g.title for g in self.model.groups if g.id == group), group)

    def _request(
        self,
        g: Group,
        tip: Point,
        port: str | None,
        name: str,
        between: bool,
        full: bool,
        source: str,
        target: str,
    ) -> None:
        """Ask for the label of a drawn edge: its port."""
        data = {"source": source, "target": target}
        if port and (full or between):
            self._requests.append(EdgeLabel(g, tip, port, "port", {**data, "port": port}))
        # a wire between rows runs unbroken from its source: it needs no name of the source

    def _stroke(self, g: Group, pts: list[Point], dash: str | None, trim: float) -> None:
        c = self.theme.colors
        d = route_path(pts, self.plan.direction, trim=trim)
        g.path(d, stroke=c.edge, sw=1.25, dash=dash, cap="butt" if dash else "round")
        x, y = pts[-1]
        g.arrow_head(x, y, route_angle(pts), fill=c.edge, size=HEAD_SIZE)

    @property
    def routes_final(self) -> dict[tuple[str, str], list[Point]]:
        if not hasattr(self, "_final"):
            self._final: dict[tuple[str, str], list[Point]] = {}
        return self._final

    # -- panels

    def _panels(self, y: float, width: float) -> float:
        model = self.model
        notation = list(model.spec.notation) if self.detail == "full" else []
        checks = list(model.checks) if model.mode == "inspect" else []
        if not notation and not checks:
            return y
        wide = width >= 900 and notation and checks
        panels: list[Callable[[float, float, float], float]] = []
        if notation:
            panels.append(lambda px, py, pw: self._notation(notation, px, py, pw))
        if checks:
            panels.append(lambda px, py, pw: self._checks(checks, px, py, pw))
        if wide:
            first = math.floor(width * 0.42)
            h1 = panels[0](X0, y, first)
            h2 = panels[1](X0 + first + 16, y, width - first - 16)
            return y + max(h1, h2) + 24
        for panel in panels:
            y += panel(X0, y, width) + 16
        return y + 8

    def _panel_frame(self, x: float, y: float, w: float, h: float, heading: str) -> Group:
        c = self.theme.colors
        g = self.scene.group(role="panel", title=heading)
        g.rect(x, y, w, h, fill=c.card, stroke=c.hair, sw=1, rx=4)
        g.text(x + 12, y + 21, heading, size=SIZE["heading"], fill=c.ink, weight=600)
        return g

    def _notation(self, lines: list[str], x: float, y: float, w: float) -> float:
        c = self.theme.colors
        probe = Group()
        cursor = y + 44
        for line in lines:
            cursor = paragraph(
                probe,
                x + 12,
                cursor,
                line,
                w - 24,
                size=12.5,
                fill=c.ink,
                family="serif",
                line_height=1.4,
            )
        h = cursor - y - 12.5 * 1.4 + 22
        g = self._panel_frame(x, y, w, h, "Notation")
        cursor = y + 44
        for line in lines:
            cursor = paragraph(
                g,
                x + 12,
                cursor,
                line,
                w - 24,
                size=12.5,
                fill=c.ink,
                family="serif",
                line_height=1.4,
            )
        return h

    def _check_rows(
        self, checks: list[Check], width: float
    ) -> list[tuple[Check, list[str], list[list[Span]], float]]:
        """Rows with the label lines, the lines under the label and the row height."""
        small = SIZE["small"]
        rows = []
        for ck in checks:
            lines = wrap(ck.label, width - 24, SIZE["label"], "sans", 400)
            where = ellipsize(ck.node or "flow", width - 24, small, "mono")
            full = ck.detail if self.detail == "full" else None
            head = Span(where, family="mono")
            under = [[head]]
            if full:
                if _measure([head, Span("  " + full)]) <= width - 24:
                    under = [[head, Span("  " + full)]]
                else:
                    under += [[Span(t)] for t in wrap(full, width - 24, small, max_lines=3)]
            height = len(lines) * 15.0 + 8.0 + 13.0 * len(under) + 2.0
            rows.append((ck, lines, under, height))
        return rows

    def _checks(self, checks: list[Check], x: float, y: float, w: float) -> float:
        c = self.theme.colors
        cols = 2 if w >= 640 and len(checks) > 1 else 1
        col_w = (w - 24 - (cols - 1) * 16) / cols
        per = math.ceil(len(checks) / cols)
        columns = [checks[i * per : (i + 1) * per] for i in range(cols)]
        sized = [self._check_rows(col, col_w) for col in columns]
        body = max((sum(r[3] for r in col) for col in sized), default=0.0)
        h = 44 + body + 8
        g = self._panel_frame(x, y, w, h, "Checks")
        small = SIZE["small"]
        for k, col in enumerate(sized):
            cx, cy = x + 12 + k * (col_w + 16), y + 44
            for ck, lines, under, height in col:
                status_mark(g, cx + 7, cy - 4, ck.status, self.theme, r=6.5)
                for i, line in enumerate(lines):
                    g.text(cx + 24, cy + i * 15, line, size=SIZE["label"], fill=c.ink)
                base = cy + len(lines) * 15
                for i, spans in enumerate(under):
                    g.text(cx + 24, base + i * 13, spans, size=small, fill=c.muted)
                cy += height
        return h
