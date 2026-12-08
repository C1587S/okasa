"""Compute graph in the style of TensorBoard and Netron.

Operations are boxes with a header band. Tensors are edges. Each tensor is
named by a label on its edge that lists its dimensions. Inputs and outputs are
pills. External code is a dashed box. The graph flows left to right. A flow
that is wider than the width steps down into rows. The option ``direction``
set to ``tb`` flows it top to bottom.
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import PurePosixPath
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
from okasa.scene.notation import (
    LABEL_ROOM,
    Line,
    draw_formula,
    note_lines,
    report,
    stack,
    symbol_mark,
)
from okasa.scene.parts import (
    SIZE,
    broadcast_spans,
    couples_spans,
    default_tag,
    default_word,
    dim_ink,
    external_box,
    footer,
    group_frame,
    header_icon,
    icon_room,
    is_declared_default,
    legend,
    node_icon,
    on_fill,
    or_separator,
    size_key_spans,
    size_span,
    snap_icons,
    status_mark,
    tall_notice,
    title_block,
    unchosen_members,
)
from okasa.scene.primitives import Box, Canvas, Group, Scene, Span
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
    crossing_edges,
    find_bundles,
    grid_ranks,
    moved_bundle,
    route_bundles,
    wrap_rows,
)
from okasa.scene.text import ellipsize, text_width, wrap
from okasa.semantics.model import (
    BARE_OPS,
    Check,
    Dim,
    DimChange,
    EdgeView,
    GroupView,
    NodeView,
    SemanticModel,
)
from okasa.semantics.stepwords import (
    broadcast_dims,
    overlap_suffix,
    select_by_words,
)
from okasa.themes import Theme

if TYPE_CHECKING:
    from okasa.icons import Icon

__all__ = ["ComputeLayout"]

X0 = 32.0  # left margin
PAD = 14.0  # room around the graph for frames
BAND = 20.0  # header band of an operation
KEY_W = 34.0  # width of the key column of a body row
ROW = 14.0  # line height of mono text
MIN_BOX = 200.0
FRAMED_OP = 280.0  # least width of an operation when frames carry tags
MAX_LABEL = 300.0
RANK_GAP = {"TB": 34.0, "LR": 56.0}
ROW_GAP = 40.0  # layers of a flow that steps down into rows sit closer
NODE_GAP = 20.0
FRAME_TOP = 22.0
FRAME_SIDE = 10.0
HEAD_SIZE = 6.5
GROUP_KINDS = ("one_of", "each_of")
GROUP_WORDS = {"one_of": "one of", "each_of": "each of"}
UPRIGHT = set("ΣμΔ⋈∩⊕δ×÷+−·|")
SANS_SYMBOLS = set("⊕⋈∩")
SMALL = SIZE["small"]
STATUS_WORDS = {"ok": "ok", "warn": "warning", "fail": "failed", "unknown": "not checked"}
LABEL = SIZE["label"]
TAIL = "::tensor"
GRID_FROM = 8  # a layer with more siblings than this is laid out as a grid
TRUNK_GAP = 14.0  # room beside the grid for the trunk of a bundle


# ------------------------------------------------------------------ text


def _mono(text: str) -> float:
    return text_width(text, SMALL, "mono")


def _width(spans: list[Span]) -> float:
    return sum(_mono(s.text) for s in spans)


def _flow(words: list[tuple[list[Span], bool]], width: float) -> list[list[Span]]:
    """Fill words into lines no wider than ``width``. A flag asks for a wider gap."""
    lines: list[list[Span]] = []
    current: list[Span] = []
    for spans, wide in words:
        glue = bool(spans) and spans[0].text.startswith(", ")  # a suffix such as ", overlapping"
        gap = [Span("  " if wide else " ")] if current and not glue else []
        if current and _width(current + gap + spans) > width:
            lines.append(current)
            current, gap = [], []
            if glue:  # on a line of its own the suffix drops its comma
                spans = [replace(spans[0], text=spans[0].text[2:]), *spans[1:]]
        current = current + gap + spans
    if current:
        lines.append(current)
    return lines


NOUNS = {
    "table": "table",
    "matrix": "matrix",
    "series": "series",
    "map": "shapes",
    "raster": "raster",
}


def _noun(node: NodeView) -> str:
    """Word for the data of a node, from its glyph. Tensor is the fallback."""
    return NOUNS.get(node.glyph, "tensor")


def _size_span(dim: Dim, theme: Theme, inspect: bool, prefix: str = ": ") -> Span:
    """Size of a dimension. In inspect mode it takes the style of its origin.

    Read from a file: ink. Declared in the spec: muted. Derived: muted italic.
    Outside inspect mode every size is muted.
    """
    if inspect:
        return size_span(dim, theme, True, prefix)
    return Span(f"{prefix}{dim.size_text}", fill=theme.colors.muted)


def _tensor_lines(
    dims: tuple[Dim, ...] | None,
    theme: Theme,
    max_width: float,
    *,
    sizes: bool,
    noun: str = "tensor",
    inspect: bool = False,
) -> list[list[Span]]:
    """Lines of ``noun[name: size, ...]`` with each name in its role colour."""
    muted = theme.colors.muted
    if not dims:
        return [[Span(f"{noun}[not listed]", fill=muted)]]
    words: list[tuple[list[Span], bool]] = []
    for k, dim in enumerate(dims):
        spans: list[Span] = []
        if k == 0:
            spans.append(Span(f"{noun}[", fill=muted))
        spans.append(Span(dim.name, fill=dim_ink(theme, dim), weight=600))
        if sizes:
            spans.append(_size_span(dim, theme, inspect))
        spans.append(Span(",", fill=muted) if k < len(dims) - 1 else Span("]", fill=muted))
        words.append((spans, False))
    return _flow(words, max_width)


def _sentence(text: str) -> str:
    return text[:1].upper() + text[1:]


def _change_words(
    model: SemanticModel, node: NodeView, theme: Theme
) -> list[tuple[list[Span], bool]]:
    """The change of dimensions of an operation as words, in role colours."""
    muted = theme.colors.muted

    def name(text: str, dim: Dim | None) -> Span:
        fill = dim_ink(theme, dim) if dim is not None else muted
        return Span(text, fill=fill, weight=600)

    def dim_of(ch: DimChange, which: str = "") -> Dim | None:
        if which == "into" and ch.into:
            return node.dim(ch.into)
        return ch.before or ch.after or node.dim(ch.name)

    changes = node.changed()
    words: list[tuple[list[Span], bool]] = []
    for ch in changes:
        if ch.kind == "contract" and ch.into:
            into = dim_of(ch, "into") or dim_of(ch)
            words.append(
                (
                    [
                        name(ch.name, dim_of(ch)),
                        Span(" → ", fill=muted),
                        name(ch.into, into),
                    ],
                    True,
                )
            )
            if node.overlaps:  # its own word, so a narrow card wraps it to the next line
                words.append(([Span(overlap_suffix(node), fill=muted)], False))
    for ch in changes:
        if ch.kind == "rename" and ch.into:
            into = node.dim(ch.into)
            words.append(
                ([name(ch.name, dim_of(ch)), Span(" ⇒ ", fill=muted), name(ch.into, into)], True)
            )
    for ch in changes:
        if ch.kind == "select":
            size = ch.after.size if ch.after is not None else None
            tail = f"[{size}]" if size is not None else "[subset]"
            if node.decided_by(ch.name):
                tail = " " + select_by_words(model, node, ch.name)
            subset = [Span("⊂ ", fill=muted)] if node.decided_by(ch.name) else []
            words.append(([*subset, name(ch.name, dim_of(ch)), Span(tail, fill=muted)], True))
        elif ch.kind == "drop":
            words.append(([name(ch.name, dim_of(ch)), Span(" = one label", fill=muted)], True))
        elif ch.kind == "keep":
            words.append(([name(ch.name, dim_of(ch)), Span(" = 1", fill=muted)], True))
    for sign, kind in (("−", "reduce"), ("+", "introduce")):
        picked = [ch for ch in changes if ch.kind == kind]
        for k, ch in enumerate(picked):
            spans: list[Span] = []
            if k == 0:
                spans.append(Span(f"{sign} ", fill=muted, weight=600))
            spans.append(name(ch.name, dim_of(ch) or node.dim(ch.name)))
            if k < len(picked) - 1:
                spans.append(Span(",", fill=muted))
            words.append((spans, k == 0))
    if broadcast_dims(node):
        words.append((broadcast_spans(node, theme), True))
    if node.couples:
        words.append((couples_spans(node, theme), True))
    return words


def _impl_text(node: NodeView) -> str:
    code = getattr(node.spec, "code", None)
    if code is not None and code.call:
        return str(code.call)
    if code is not None and (code.language or code.path):
        parts = [code.language, PurePosixPath(code.path).name if code.path else None]
        return " · ".join(p for p in parts if p)
    return node.label


def _placed(
    lines: list[list[Span]] | list[Line],
) -> tuple[list[tuple[list[Span] | Line, float]], float]:
    """Lines of a body row with the offset of each baseline, and the height of the row.

    Lines of words sit ``ROW`` apart. Lines with notation take what they need.
    """
    if lines and isinstance(lines[0], Line):
        placed, height = stack(
            [[ln for ln in lines if isinstance(ln, Line)]], ROW, top=SMALL * 0.72
        )
        return [(ln, off) for ln, off in placed], height
    out: list[tuple[list[Span] | Line, float]] = [(lines[k], k * ROW) for k in range(len(lines))]
    return out, len(lines) * ROW


def _op_notes(node: NodeView, full: bool) -> list[str]:
    """Notes to print. Quantile operations always carry "pointwise, not additive"."""
    notes = list(node.spec.notes)
    extra = next((n for n in notes if "not additive" in n), None)
    spec = node.spec
    quantiles = getattr(getattr(spec, "transform", None), "quantiles", None)
    if extra is None and (node.symbol == "Q" or quantiles not in (None, [])):
        extra = "pointwise, not additive"
    shown = [notes[0]] if full and notes else []
    if extra is not None and extra not in shown:
        shown.append(extra)
    return shown


# ------------------------------------------------------------------ items


@dataclass
class _Item:
    """A measured thing the layered layout places. ``draw`` paints it at (x, y)."""

    id: str
    owner: str
    kind: str  # op, ext, pill or label
    w: float
    h: float
    draw: Callable[[Group, float, float], None]
    role: str = "node"
    title: str = ""


class _Items:
    """Measures and draws the items of one figure."""

    def __init__(
        self,
        model: SemanticModel,
        theme: Theme,
        detail: str,
        box_w: float,
        avail: float | None,
        letters: dict[str, str],
        min_h: dict[str, float],
        icons: Callable[[NodeView], Icon | None] | None = None,
    ) -> None:
        self.min_h = min_h
        self._op_w: float | None = None
        self.narrow = False  # operations may be narrower than their titles
        self.model, self.theme, self.detail = model, theme, detail
        self.icons = icons  # None: no pack was chosen, so no node draws an icon
        self.full = detail == "full"
        self.inspect = model.mode == "inspect"
        self.box_w = box_w
        self.avail = avail
        self.letters = letters
        self.max_label = MAX_LABEL if avail is None else min(MAX_LABEL, avail, box_w + 20)

    def build(self) -> list[_Item]:
        out: list[_Item] = []
        for node in self.model.nodes:
            if node.is_op:
                out.append(self._operation(node))
            elif node.is_external:
                out.append(self._external(node))
            elif not node.inputs:
                out.append(self._pill(node, "input"))
                out.append(self._label(node, node.id + TAIL, head=False))
            elif not node.outputs:
                out.append(self._label(node, node.id + TAIL, head=False))
                out.append(self._pill(node, "output"))
            else:
                out.append(self._label(node, node.id, head=True))
        return out

    def _mark(
        self, g: Group, node: NodeView, cx: float, cy: float, r: float = 7.0, dark: bool = False
    ) -> None:
        """Draw the status mark and its word to the left of it."""
        if self.inspect and node.status is not None:
            status_mark(g, cx, cy, node.status, self.theme, r=r)
            fill = on_fill(self.theme) if dark else self.theme.colors.muted
            word = STATUS_WORDS[node.status]
            g.text(cx - r - 3, cy + 4, word, size=SMALL, fill=fill, anchor="end")

    def _mark_after(self, g: Group, node: NodeView, name: str, cx: float, base: float) -> None:
        """A name, then its status mark and word, as one line centred at ``cx``."""
        assert node.status is not None
        r = 6.5
        word = STATUS_WORDS[node.status]
        nw, ww = text_width(name, SMALL), text_width(word, SMALL)
        x = cx - (nw + 6 + 2 * r + 4 + ww) / 2
        g.text(x, base, name, size=SMALL, fill=self.theme.colors.muted)
        status_mark(g, x + nw + 6 + r, base - 4, node.status, self.theme, r=r)
        g.text(x + nw + 6 + 2 * r + 4, base, word, size=SMALL, fill=self.theme.colors.muted)

    def _status_w(self, node: NodeView) -> float:
        """Width that a status mark and its word need. Zero without a status."""
        if not (self.inspect and node.status is not None):
            return 0.0
        return text_width(STATUS_WORDS[node.status], SMALL) + 24.0

    def _has_status(self, node: NodeView) -> bool:
        return self.inspect and node.status is not None

    # -- operations

    def _op_width(self) -> float:
        """One width for every operation: the longest title on one line, at most the box."""
        if self._op_w is None:
            need = 0.0
            for node in self.model.nodes:
                if not node.is_op:
                    continue
                member = is_declared_default(self.model, node.id) or node.id in unchosen_members(
                    self.model
                )
                name = node.label if member else node.short
                sym = node.symbol
                made = symbol_mark(sym).formula
                size = 16.0 if len(sym) <= 1 else 14.0
                if sym and all(ch in SANS_SYMBOLS for ch in sym):
                    size += 3.0
                sym_w = text_width(sym, size, "serif") if made is None else made.width
                tag = default_word(self.model, node.id)
                tag_w = (
                    text_width(tag, SMALL, "sans", 600) + 20.0
                    if is_declared_default(self.model, node.id)
                    else 0.0
                )
                chrome = 16 + sym_w + 8 + (16 if self.letters.get(node.id) else 0)
                chrome += self._status_w(node) + tag_w
                need = max(need, text_width(name, LABEL, "sans", 600) + chrome + 4.0)
            if any(g.kind in GROUP_KINDS for g in self.model.groups):
                need = max(need, FRAMED_OP)  # the tag of a frame needs room beside the wires
            self._op_w = max(need, 150.0)
        return self._op_w

    def _operation(self, node: NodeView) -> _Item:
        theme, c = self.theme, self.theme.colors
        w = self.box_w
        spec_op = getattr(node.spec, "op", None)
        member = is_declared_default(self.model, node.id) or node.id in unchosen_members(self.model)
        name = node.label if member else node.short  # a member of a one-of group: its title
        letter = self.letters.get(node.id)
        self._has_status(node)
        sym = node.symbol
        if self.avail is not None:  # every operation is as wide as the longest title needs
            w = min(self._op_width(), w) if self.narrow else self._op_width()
        made = symbol_mark(sym).formula  # the symbol in notation, or None for its text form
        sym_size = 16.0 if len(sym) <= 1 else 14.0
        # ⊕, ⋈ and ∩ are small in most serif fonts: draw them larger and in sans
        sym_family = "sans" if sym and all(ch in SANS_SYMBOLS for ch in sym) else "serif"
        if sym_family == "sans":
            sym_size += 3.0
        sym_w = text_width(sym, sym_size, "serif") if made is None else made.width
        italic = not all(ch in UPRIGHT for ch in sym)
        is_default = is_declared_default(self.model, node.id)
        word = default_word(self.model, node.id)
        tag_w = text_width(word, SMALL, "sans", 600) + 20.0 if is_default else 0.0
        chrome = 16 + sym_w + 8 + (16 if letter else 0) + self._status_w(node) + tag_w
        if self.avail is None:  # a long name may widen the box a little
            w = min(max(w, text_width(name, LABEL, "sans", 600) + chrome), w + 60)
        # the first line of the band holds at least the letter, the symbol and the status
        need = 16 + sym_w + (16 if letter else 0) + self._status_w(node)
        if made is not None:
            w = max(w, need)
        room = w - chrome
        # a wide symbol keeps the first line of the band, and a title that does not fit
        # beside it on one line goes below it
        fits = text_width(name, LABEL, "sans", 600) <= room
        below = made is not None and room < LABEL_ROOM and not fits
        tag_below = False  # the default tag moves to the title line when the symbol leaves no room
        if below:
            room = w - 16 - (16 if letter else 0)
            tag_below = is_default and need + tag_w > w
            room -= tag_w if tag_below else 0.0
        title_lines = wrap(name, room, LABEL, "sans", 600)
        sym_base = 14.5 if made is None else max(14.5, made.ascent + 2.0)
        sym_drop = 0.0 if made is None else max(0.0, sym_base + made.descent + 1.0 - BAND)
        if below:  # title lines of 15 px under the symbol line, with 3 px clear at the bottom
            title_top = BAND + sym_drop + 11.0
            band = BAND + sym_drop + len(title_lines) * 15.0 + 3.0
        else:
            title_top = 14.0
            band = BAND + sym_drop + (len(title_lines) - 1) * 15.0

        vw = w - 2 * 8 - KEY_W
        rows: list[tuple[str, list[list[Span]] | list[Line]]] = []
        words = _change_words(self.model, node, theme)
        if words:
            lines = _flow(words, vw)
        elif node.dims is None:
            lines = [[Span("not described", fill=c.muted)]]
        else:
            lines = [[Span("unchanged", fill=c.muted)]]
        rows.append(("dims", lines))
        if self.full:
            if spec_op:
                kind = wrap(_sentence(spec_op), vw, SMALL, "mono")
                rows.append(("kind", [[Span(t, fill=c.ink)] for t in kind]))
            text = _impl_text(node)
            if not (BARE_OPS.get() and text == node.label):  # a title is not repeated
                impl = wrap(text, vw, SMALL, "mono")
                rows.append(("impl", [[Span(t, fill=c.ink)] for t in impl]))
        for note in _op_notes(node, self.full):
            if "$" in note:  # notation in the note: words in mono, notation from the outlines
                rows.append(("note", note_lines(note, vw, size=SMALL, family="mono")))
                continue
            wrapped = wrap(note, vw, SMALL, "mono")
            rows.append(("note", [[Span(t, fill=c.muted)] for t in wrapped]))
        out = node.id in unchosen_members(self.model)  # the config did not choose it
        if out:
            rows = []  # the title only
        placed = [_placed(lines) for _, lines in rows]
        body = sum(height + 3 for _, height in placed)
        h = max(band + 7 + body + 3, self.min_h.get(node.id, 0.0))
        if out:
            h = band + 4.0
        ink = c.muted if out else c.canvas

        def draw(g: Group, x: float, y: float) -> None:
            g.rect(x, y, w, h, fill=c.card)
            if out:
                g.rect(x, y, w, h, stroke=c.muted, sw=1, dash="4 3")
            else:
                g.rect(x, y, w, band, fill=c.ink)
                g.rect(x, y, w, h, stroke=c.ink, sw=1)
            tx = x + 8
            if letter:
                g.text(tx, y + 14, letter, size=SMALL, fill=ink, weight=600, opacity=0.65)
                tx += 16
            for n, line in enumerate(title_lines):
                g.text(tx, y + title_top + n * 15, line, size=LABEL, fill=ink, weight=600)
            sx = x + w - 8 - self._status_w(node)
            if made is not None:
                draw_formula(g, made, sx - made.width, y + sym_base, fill=ink)
            else:
                g.text(
                    sx,
                    y + 14.5,
                    sym,
                    size=sym_size,
                    fill=ink,
                    family=sym_family,
                    italic=italic,
                    anchor="end",
                )
            self._mark(g, node, x + w - 12, y + BAND / 2, dark=True)
            if is_default and tag_below:
                default_tag(
                    g, x + w - 8, y + title_top - 11.5, theme, ink=on_fill(theme), word=word
                )
            elif is_default:
                right = sx - sym_w - 10
                default_tag(g, right, y + 2.5, theme, ink=on_fill(theme), word=word)
            cy = y + band + 7
            for (key, _), (lines, height) in zip(rows, placed, strict=True):
                g.text(x + 8, cy + 10, key, size=SMALL, fill=c.muted, family="mono")
                for spans, off in lines:
                    if isinstance(spans, Line):
                        spans.draw(g, x + 8 + KEY_W, cy + 10 + off, fill=c.muted)
                        continue
                    g.text(
                        x + 8 + KEY_W,
                        cy + 10 + off,
                        spans,
                        size=SMALL,
                        fill=c.ink,
                        family="mono",
                    )
                cy += height + 3

        return _Item(node.id, node.id, "op", w, h, draw, title=node.label)

    # -- external code

    def _external(self, node: NodeView) -> _Item:
        c = self.theme.colors
        system = getattr(node.spec, "system", None)
        tag: list[Span] = [Span("external", fill=c.muted, weight=600, family="sans")]
        if system:
            tag.append(Span("  " + system, fill=c.muted, family="mono"))
        wide = max(150.0, min(self.box_w, self._ext_text(node, tag) + 16))
        if system:  # the system name is shown in full
            wide = max(wide, min(self.box_w + 40, text_width(system, SMALL, "mono") + 16))
        if node.dims:  # the dimension lines fit inside the box, each name is one word
            first = _tensor_lines(node.dims, self.theme, wide - 16, sizes=self.full)
            wide = max(wide, max(_width(s) for s in first) + 16)
        inner = wide - 16
        icon = node_icon(self.icons, node, self.model.spec, glyph=False)
        lead = icon_room(icon, self.theme)
        if icon is not None:  # the icon takes room before the label, the box grows to keep it
            label_w = text_width(node.label, LABEL, "sans", 600)
            wide = max(wide, min(self.box_w, label_w + lead + 16))
            inner = wide - 16
        lines = wrap(node.label, inner - lead, LABEL, "sans", 600)
        tag_lines: list[list[Span]] = [tag]
        if _tag_width(tag) > inner:
            tag_lines = [tag[:1]]
            if system:
                for part in wrap(system, inner, SMALL, "mono"):
                    tag_lines.append([Span(part, fill=c.muted, family="mono")])
        dim_lines: list[list[Span]] = []
        if node.dims:  # like every other node, an external node shows its dimensions
            dim_lines = _tensor_lines(
                node.dims, self.theme, inner, sizes=self.full, inspect=self.inspect
            )
        self._has_status(node)
        h = 8 + len(lines) * 15 + 2 + len(tag_lines) * ROW + 8
        if dim_lines:
            h += len(dim_lines) * ROW + 4
        h = max(h, self.min_h.get(node.id, 0.0))
        w = wide + self._status_w(node)

        def draw(g: Group, x: float, y: float) -> None:
            external_box(g, Box(x, y, w, h), self.theme)
            cy = y + 8 + 11
            header_icon(g, icon, x + 8, cy, self.theme)
            for text in lines:
                g.text(x + 8 + lead, cy, text, size=LABEL, fill=c.ink, weight=600)
                cy += 15
            cy += -2
            for spans in tag_lines:
                g.text(x + 8, cy + 1, spans, size=SMALL, fill=c.muted)
                cy += 14
            cy += 4
            for spans in dim_lines:
                g.text(x + 8, cy, spans, size=SMALL, fill=c.ink, family="mono")
                cy += 14
            self._mark(g, node, x + w - 12, y + 12)

        return _Item(node.id, node.id, "ext", w, h, draw, title=node.label)

    def _ext_text(self, node: NodeView, tag: list[Span]) -> float:
        label = text_width(node.label, LABEL, "sans", 600)
        return max(min(label, self.box_w), _tag_width(tag))

    # -- pills

    def _pill(self, node: NodeView, word: str) -> _Item:
        c = self.theme.colors
        self._has_status(node)
        extra = self._status_w(node)
        cap = self.box_w + 40.0
        if self.avail is not None:
            cap = min(cap, self.avail)
        inner = cap - 36 - extra
        # design: open. A pill has no glyph, so the icon names the type of the data. A tensor
        # label on an edge is not a node card and gets no icon
        icon = node_icon(self.icons, node, self.model.spec, glyph=False)
        lead = icon_room(icon, self.theme)
        title = wrap(node.short, inner - lead, LABEL, "sans", 600)
        sub_lines = self._pill_lines(node, word, inner)
        if self.inspect and node.bound is not None:
            text = f"{node.bound.format}  {node.bound.name}"
            parts = [text] if _mono(text) <= inner else wrap(text, inner, SMALL, "mono")
            sub_lines += [[Span(t, fill=c.muted)] for t in parts]
        heads = [text_width(t, LABEL, "sans", 600) for t in title]
        if heads:
            heads[0] += lead
        widest = max(heads + [_width(s) for s in sub_lines])
        w = max(110.0, widest + 36 + extra)
        h = max(38.0, 14 + len(title) * 15 + len(sub_lines) * ROW)

        def draw(g: Group, x: float, y: float) -> None:
            g.rect(x, y, w, h, fill=c.card, stroke=c.edge, sw=1.25, rx=h / 2)
            cx = x + (w - extra) / 2
            cy = y + 7 + 11
            for k, text in enumerate(title):
                tx = cx
                if k == 0 and icon is not None:  # the icon and the first line, centred as one
                    tx = cx + lead / 2
                    header_icon(g, icon, cx - heads[0] / 2, cy, self.theme)
                g.text(tx, cy, text, size=LABEL, fill=c.ink, weight=600, anchor="middle")
                cy += 15
            cy -= 2
            for spans in sub_lines:
                g.text(cx, cy + 1, spans, size=SMALL, fill=c.muted, family="mono", anchor="middle")
                cy += ROW
            self._mark(g, node, x + w - 14, y + 11)

        return _Item(node.id, node.id, "pill", w, h, draw, title=node.label)

    def _pill_lines(self, node: NodeView, word: str, inner: float) -> list[list[Span]]:
        """The line under the title: the word, then each dimension with its name."""
        muted = self.theme.colors.muted
        if not node.dims:
            text = f"{word} · [not listed]" if self.full else word
            return [[Span(t, fill=muted)] for t in wrap(text, inner, SMALL, "mono")]
        words: list[tuple[list[Span], bool]] = []
        for k, dim in enumerate(node.dims):
            spans: list[Span] = []
            if k == 0:
                spans.append(Span(f"{word} · ", fill=muted))
            else:
                spans.append(Span("× ", fill=muted))
            spans.append(Span(dim.name, fill=dim_ink(self.theme, dim), weight=600))
            if self.full:
                spans.append(_size_span(dim, self.theme, self.inspect, " "))
            words.append((spans, False))
        return _flow(words, inner)

    # -- tensor labels

    def _label(self, node: NodeView, item_id: str, *, head: bool) -> _Item:
        c = self.theme.colors
        lines = _tensor_lines(
            node.dims,
            self.theme,
            self.max_label - 12,
            sizes=self.full,
            noun=_noun(node),
            inspect=self.inspect,
        )
        head_lines = wrap(node.short, self.max_label - 12, SMALL) if head else []
        status = head and self._has_status(node)
        widest = max(_width(spans) for spans in lines)
        for t in head_lines:
            widest = max(widest, text_width(t, SMALL))
        extra = self._status_w(node)
        w = widest + 12 + extra
        count = len(lines) + len(head_lines)
        h = count * ROW + 8
        role = "node" if item_id == node.id else "tensor"

        def draw(g: Group, x: float, y: float) -> None:
            g.rect(x, y, w, h, fill=c.canvas)
            inline = status and bool(head_lines)  # the mark follows the name it qualifies
            cx = x + w / 2 if inline else x + (w - extra) / 2
            cy = y + 4 + 10
            for k, t in enumerate(head_lines):
                if inline and k == 0:
                    self._mark_after(g, node, t, cx, cy)
                else:
                    g.text(cx, cy, t, size=SMALL, fill=c.muted, anchor="middle")
                cy += ROW
            for spans in lines:
                g.text(cx, cy, spans, size=SMALL, fill=c.ink, family="mono", anchor="middle")
                cy += ROW
            if status and not inline:
                self._mark(g, node, x + w - 9, y + 9, r=6.5)

        return _Item(item_id, node.id, "label", w, h, draw, role=role, title=node.label)


def _tag_width(tag: list[Span]) -> float:
    return sum(text_width(s.text, SMALL, s.family or "sans", s.weight or 400) for s in tag)


# ------------------------------------------------------------------ ranks


def _chain(model: SemanticModel, e: EdgeView) -> list[str]:
    """Ids of the items a model edge passes, from source to target."""
    source, target = model.node(e.source), model.node(e.target)
    head = [source.id]
    if source.is_data and not source.inputs:
        head = [source.id, source.id + TAIL]
    tail = [target.id]
    if target.is_data and target.inputs and not target.outputs:
        tail = [target.id + TAIL, target.id]
    out: list[str] = []
    for i in head + tail:
        if not out or out[-1] != i:
            out.append(i)
    return out


def _clusters(model: SemanticModel) -> dict[str, str | None]:
    out: dict[str, str | None] = {n.id: None for n in model.nodes}
    for g in model.groups:
        if g.kind in GROUP_KINDS:
            for m in g.members:
                if m in out and out[m] is None:
                    out[m] = g.id
    return out


def _linked(group: GroupView, model: SemanticModel) -> bool:
    """True when one member of a group feeds another one directly or through data."""
    members = set(group.members)
    for m in group.members:
        stack = list(model.node(m).outputs) if m in members else []
        seen: set[str] = set()
        while stack:
            i = stack.pop()
            if i in seen:
                continue
            seen.add(i)
            if i in members:
                return True
            stack.extend(model.node(i).outputs)
    return False


def _ranks(
    model: SemanticModel, items: list[_Item], edges: list[tuple[str, str]], pull: bool = False
) -> dict[str, int]:
    """Layers by the longest path. Alternatives share a layer. Inputs share the first layer.

    With ``pull`` each input moves next to its first user: a flow with many inputs
    that cannot share one row.
    """
    order = [i.id for i in items]
    preds: dict[str, list[str]] = {i: [] for i in order}
    succs: dict[str, list[str]] = {i: [] for i in order}
    for s, t in edges:
        preds[t].append(s)
        succs[s].append(t)
    mates = [
        [m for m in g.members if m in preds]
        for g in model.groups
        if g.kind in GROUP_KINDS and not _linked(g, model)
    ]
    rank = dict.fromkeys(order, 0)
    for _ in range(4 * len(order) + 20):
        changed = False
        for i in order:
            value = max((rank[p] + 1 for p in preds[i]), default=0)
            if value > rank[i]:
                rank[i], changed = value, True
        for mate in mates:
            top = max((rank[m] for m in mate), default=0)
            for m in mate:
                if rank[m] < top:
                    rank[m], changed = top, True
        if not changed:
            break
    grouped = {m for mate in mates for m in mate}
    kinds = {i.id: i.kind for i in items}
    for i in order:
        if pull and not preds[i] and succs[i] and i not in grouped and kinds[i] in ("op", "ext"):
            rank[i] = max(rank[i], min(rank[s] for s in succs[i]) - 1)
    for item in items:
        if item.kind == "pill" and item.id + TAIL in rank:
            tail = item.id + TAIL
            if succs[tail]:
                rank[tail] = max(rank[tail], min(rank[s] for s in succs[tail]) - 1)
            if pull:
                rank[item.id] = max(rank[item.id], rank[tail] - 1)
    return rank


def _split_rows(
    items: list[_Item],
    rank: dict[str, int],
    cluster: dict[str, str | None],
    avail: float,
) -> dict[str, int]:
    """Split layers that are wider than ``avail`` into several rows."""
    out: dict[str, int] = {}
    shift = 0
    depth = max(rank.values(), default=-1) + 1
    pos = {item.id: k for k, item in enumerate(items)}
    size = {item.id: item.w for item in items}
    for r in range(depth):
        ids = [i.id for i in items if rank[i.id] == r]
        first: dict[str, int] = {}
        for k, i in enumerate(ids):
            c = cluster[i]
            if c is not None:
                first.setdefault(c, k)
        ids.sort(key=lambda i: (first.get(cluster[i] or "", pos[i]), pos[i]))
        total = sum(size[i] for i in ids) + NODE_GAP * max(len(ids) - 1, 0)
        row, used, prev = 0, 0.0, None
        for k, i in enumerate(ids):
            c = cluster[i]
            gap = NODE_GAP
            if k and c != prev:
                gap += 2 * PAD if c is not None and prev is not None else PAD
            need = size[i] + (gap if used else 0.0)
            # a group of alternatives does not share a row, so one frame holds it
            apart = total > avail and k > 0 and c != prev and (c is not None or prev is not None)
            if used and (used + need > avail or apart):
                row += 1
                used, need = 0.0, size[i]
            used += need
            prev = c
            out[i] = r + shift + row
        rows = max((out[i] - r - shift for i in ids), default=0)
        shift += rows
    return out


def _grid_cap(items: list[_Item], rank: dict[str, int], avail: float) -> int:
    """Columns of a grid for layers of many siblings, or 0 when no layer is that full."""
    counts: dict[int, int] = {}
    for r in rank.values():
        counts[r] = counts.get(r, 0) + 1
    full = {r for r, n in counts.items() if n > GRID_FROM}
    if not full:
        return 0
    widest = max(i.w for i in items if rank[i.id] in full)
    room = avail - 2 * (TRUNK_GAP + 2.0)  # the trunks of the bundles run beside the grid
    return max(1, int((room + NODE_GAP) // (widest + NODE_GAP)))


def _compact(rank: dict[str, int]) -> dict[str, int]:
    """Renumber layers without gaps. The order stays."""
    used = sorted(set(rank.values()))
    index = {r: k for k, r in enumerate(used)}
    return {i: index[r] for i, r in rank.items()}


# ------------------------------------------------------------------ plan


def _beside(items: list[_Item], edges: list[tuple[str, str]]) -> dict[str, tuple[str, list[str]]]:
    """Tensor labels that can sit above the wire of their edge: label to source and targets."""
    labels = {i.id for i in items if i.kind == "label"}
    preds: dict[str, list[str]] = {}
    succs: dict[str, list[str]] = {}
    for s, t in dict.fromkeys(edges):
        preds.setdefault(t, []).append(s)
        succs.setdefault(s, []).append(t)
    direct = {e for e in edges if e[0] not in labels and e[1] not in labels}
    out: dict[str, tuple[str, list[str]]] = {}
    for i in items:
        if i.kind == "label" and len(preds.get(i.id, [])) == 1 and succs.get(i.id):
            src = preds[i.id][0]
            if not any((src, t) in direct for t in succs[i.id]):  # a second edge would share it
                out[i.id] = (src, succs[i.id])
    # a label next to another label keeps its layer: its wire would end on a lifted label
    return {
        k: (s, ts) for k, (s, ts) in out.items() if s not in out and not any(t in out for t in ts)
    }


def _attach(
    layout: LayeredLayout,
    by_id: dict[str, _Item],
    beside: dict[str, tuple[str, list[str]]],
) -> tuple[LayeredLayout, frozenset[tuple[str, str]]]:
    """Put each label 6 px above the first straight run of its wire, near the source.

    The wire of the label is drawn from the source to each target. The two
    segments of the old chain, source to label, are not drawn.
    """
    boxes = dict(layout.boxes)
    routes = dict(layout.routes)
    taken = list(boxes.values())
    wires = [seg for r in routes.values() for seg in itertools.pairwise(r)]
    hidden: set[tuple[str, str]] = set()
    for label, (src, targets) in beside.items():
        item = by_id[label]
        pts = layout.routes[(src, targets[0])]
        box = _spot(pts, item.w, item.h, taken, wires, layout.width)
        boxes[label] = box
        taken.append(box)
        routes[(src, label)] = pts[:2]
        hidden.add((src, label))
        for t in targets:
            routes[(label, t)] = layout.routes[(src, t)]
    top = min(b.y for b in boxes.values())
    if top < 0:  # a label above the first row needs room
        dy = -top
        boxes = {k: b.moved(0.0, dy) for k, b in boxes.items()}
        routes = {k: tuple((x, y + dy) for x, y in v) for k, v in routes.items()}
        layout = replace(layout, height=layout.height + dy)
    return replace(layout, boxes=boxes, routes=routes), frozenset(hidden)


def _spot(
    pts: tuple[Point, ...],
    w: float,
    h: float,
    taken: list[Box],
    wires: list[tuple[Point, Point]],
    limit: float,
) -> Box:
    """A box for a label of a wire, clear of every box and wire, nearest to the source.

    It sits 6 px above a straight run of the wire, the first run first. When no run is
    long enough, it sits beside the first long drop, as near its top as it fits.
    """

    def clear(box: Box) -> bool:
        if box.x < 0 or box.x2 > limit or any(box.overlaps(o) for o in taken):
            return False
        near = Box(box.x - 3, box.y - 3, box.w + 6, box.h + 6)
        return not any(
            near.overlaps(Box(min(a[0], b[0]), min(a[1], b[1]), abs(b[0] - a[0]), abs(b[1] - a[1])))
            for a, b in wires
        )

    pairs = list(itertools.pairwise(pts))
    cands: list[Box] = []
    for a, b in pairs:
        run = abs(b[0] - a[0])
        if abs(a[1] - b[1]) < 0.5 and run >= w + 8.0:
            sign = 1.0 if b[0] > a[0] else -1.0
            for k in range(int((run - w - 8.0) // 8.0) + 1):  # along the run, from its start
                x = a[0] + sign * (4.0 + 8.0 * k) - (0.0 if sign > 0 else w)
                cands.append(Box(x, a[1] - 6.0 - h, w, h))
            for k in range(int((run - w - 8.0) // 8.0) + 1):  # else 6 px under it
                x = a[0] + sign * (4.0 + 8.0 * k) - (0.0 if sign > 0 else w)
                cands.append(Box(x, a[1] + 6.0, w, h))
    for a, b in pairs:
        if abs(a[0] - b[0]) < 0.5 and abs(b[1] - a[1]) >= h + 8.0:
            top, bottom = sorted((a[1], b[1]))
            for side in (-1.0, 1.0):
                x = a[0] - 6.0 - w if side < 0 else a[0] + 6.0
                y = top + 4.0
                while y + h <= bottom - 4.0:
                    cands.append(Box(x, y, w, h))
                    y += 6.0
    for box in cands:
        if clear(box):
            return box
    if cands:
        return cands[0]
    a = pts[0]
    return Box(a[0] + 4.0, a[1] - 6.0 - h, w, h)


@dataclass(frozen=True)
class _Shape:
    """What a row cut needs to know of the flow."""

    kinds: dict[str, str]
    ranks: dict[str, int]
    edges: list[tuple[str, str]]
    fed: frozenset[str]


ROW_COST = 50.0  # one more row
NO_OP_COST = 60.0  # a row that starts with a tensor label, away from its operation
INPUT_COST = 10.0  # an input left of the cut, apart from its first user
WIDE_COST = 1000.0  # a row that is too wide


def _row_breaks(
    layout: LayeredLayout,
    shape: _Shape,
    together: list[tuple[int, int]],
    avail: float,
    zone: float,
) -> tuple[int, ...]:
    """The layers that start a new row. The cut that reads best, not the first that fits.

    A row starts with an operation or with inputs. An operation keeps the label of
    its output in its row. Few edges cross the cut. Groups that span layers stay whole.
    """
    n = len(layout.starts)
    forbidden = {b for lo, hi in together for b in range(lo + 1, hi + 1)}
    has_op = [False] * n
    for i, r in shape.ranks.items():
        if shape.kinds.get(i) != "label":
            has_op[r] = True

    def span(a: int, b: int) -> float:
        return layout.starts[b - 1] + layout.depths[b - 1] - layout.starts[a]

    def cut(b: int) -> float:
        cost = 0.0 if has_op[b] else NO_OP_COST
        for s, t in shape.edges:
            if shape.ranks[s] < b <= shape.ranks[t]:
                cost += INPUT_COST if s not in shape.fed else 1.0
        return cost

    best: dict[int, tuple[float, tuple[int, ...]]] = {0: (0.0, ())}
    for e in range(1, n + 1):
        for a in range(e):
            if a not in best:
                continue
            fits = span(a, e) + 2 * zone <= avail
            if not fits and e > a + 1:
                continue
            cost = best[a][0] + ROW_COST + (0.0 if fits else WIDE_COST) + (cut(a) if a else 0.0)
            if e not in best or cost < best[e][0] - 1e-9:
                best[e] = (cost, (*best[a][1], a) if a else best[a][1])
        if e < n and e in forbidden:
            best.pop(e, None)
    return best.get(n, (0.0, ()))[1]


@dataclass
class _Plan:
    direction: str
    box_w: float
    items: list[_Item]
    layout: LayeredLayout
    ranks: dict[str, int]
    frames: bool
    squeeze: float = 1.0
    trunks: list[BundleRoute] = field(default_factory=list)
    note: str = ""
    hidden: frozenset[tuple[str, str]] = frozenset()  # segments that a label beside a wire replaces

    @property
    def graph_w(self) -> float:
        """Width of the graph. Long edges may run outside the boxes."""
        reach = max((x for pts in self.layout.routes.values() for x, _ in pts), default=0.0)
        return max(self.layout.width, reach + 4.0)


class _Planner:
    def __init__(
        self,
        model: SemanticModel,
        theme: Theme,
        detail: str,
        letters: dict[str, str],
        icons: Callable[[NodeView], Icon | None] | None = None,
    ) -> None:
        self.model, self.theme, self.detail, self.letters = model, theme, detail, letters
        self.icons = icons
        self.cluster = _clusters(model)
        self.frames = any(g.kind in GROUP_KINDS for g in model.groups)
        self.pull = False  # inputs sit next to their first user, when they cannot share a row
        self.loose = False  # no straight spine and no lanes: a flow too wide for them

    def plan(
        self,
        direction: str,
        box_w: float,
        avail: float | None,
        slack: float = 0.0,
        squeeze: float = 1.0,
        wrap: bool = False,
    ) -> _Plan:
        items = self._items(box_w, avail, {})
        tall = self._group_heights(items)
        if tall:
            items = self._items(box_w, avail, tall)
        edges: list[tuple[str, str]] = []
        for e in self.model.edges:
            chain = _chain(self.model, e)
            edges.extend(itertools.pairwise(chain))
        for node in self.model.nodes:  # an isolated data node still shows its tensor
            if node.is_data and not node.inputs and not node.outputs:
                edges.append((node.id, node.id + TAIL))
        everything = items
        beside = _beside(items, edges) if wrap and direction == "LR" else {}
        if beside:  # a tensor label sits above its wire, so it holds no layer
            items = [i for i in items if i.id not in beside]
            edges = [e for e in edges if e[0] not in beside and e[1] not in beside]
            for src, targets in beside.values():
                edges += [(src, t) for t in targets if (src, t) not in edges]
        rank = _ranks(self.model, items, edges, self.pull)
        cluster = {
            i.id: self.cluster.get(i.owner) if i.kind != "label" or i.id == i.owner else None
            for i in items
        }
        if avail is not None and direction == "TB":
            cap = _grid_cap(items, rank, avail - slack)
            if cap:  # many siblings: a grid, chains kept together
                succs: dict[str, list[str]] = {i.id: [] for i in items}
                for s, t in edges:
                    succs[s].append(t)
                rank = grid_ranks([i.id for i in items], rank, succs, cluster, cap)
            else:
                rank = _split_rows(items, rank, cluster, avail - slack)
        rank = _compact(rank)
        bundles = find_bundles(edges, rank) if direction == "TB" else []
        bundled = frozenset(e for b in bundles for e in b.edges)
        framed = {rank[i.id] for i in items if cluster[i.id] is not None and i.kind != "label"}
        extra = {r: FRAME_TOP for r in framed if r > 0}
        tb = direction == "TB"
        nodes = [
            LayerNode(
                i.id,
                i.w,
                i.h,
                rank=rank[i.id],
                cluster=cluster[i.id],
                side=(BAND / 2, i.w / 2) if tb and i.kind == "op" else None,
            )
            for i in items
        ]
        pad = (PAD + 4, PAD + 4) if self.frames else (0.0, 0.0)
        rank_of = {i.id: rank[i.id] for i in items if i.kind in ("op", "ext")}
        lr = direction == "LR"
        keep = frame_keeps(self.model, rank_of, FRAME_SIDE if lr else FRAME_TOP, FRAME_SIDE)
        if self.detail == "full":  # a straight end for the port name of every input
            keep = port_keeps(self.model, rank_of, lr, FRAME_SIDE if lr else FRAME_TOP, keep)
        by_id = {i.id: i for i in everything}
        for label, (src, _) in beside.items():  # edges run straight under the label
            before, after = keep.get(rank[src], (0.0, 0.0))
            keep[rank[src]] = (before, max(after, by_id[label].w + 12.0))
        links = edges + [e for e in align_edges(self.model, rank_of) if e not in edges]

        def run(cut: frozenset[tuple[str, str]] = frozenset()) -> LayeredLayout:
            return layered_layout(
                nodes,
                links,
                direction=direction,
                rank_gap=ROW_GAP if wrap and avail is not None else RANK_GAP[direction],
                node_gap=NODE_GAP,
                cluster_pad=pad,
                extra_gap=extra,
                squeeze=squeeze,
                columns=columns(self.model, rank_of),
                keep=keep,
                detached=bundled | cut,
                orthogonal=not self.loose,
            )

        layout = run()
        layout, trunks = route_bundles(layout, bundles)
        if lr and wrap and avail is not None:
            room = max((i.h + 6.0 for i in everything if i.id in beside), default=0.0)
            layout = self._wrap(layout, items, rank, cluster, edges, avail, run, 18.0 + room, room)
        hidden: frozenset[tuple[str, str]] = frozenset()
        if beside:
            layout, hidden = _attach(layout, by_id, beside)
            rank = {**rank, **{lb: rank[src] for lb, (src, _) in beside.items()}}
        return _Plan(
            direction, box_w, everything, layout, rank, self.frames, squeeze, trunks, "", hidden
        )

    def _wrap(
        self,
        layout: LayeredLayout,
        items: list[_Item],
        rank: dict[str, int],
        cluster: dict[str, str | None],
        edges: list[tuple[str, str]],
        avail: float,
        run: Callable[[frozenset[tuple[str, str]]], LayeredLayout],
        tail: float = 18.0,
        under: float = 0.0,
    ) -> LayeredLayout:
        """Cut a left to right layout into rows that step down. See :func:`_row_breaks`."""
        if layout.width <= avail or len(layout.starts) < 2:
            return layout
        together = []
        for g in self.model.groups:
            rs = [rank[m] for m in g.members if m in rank]
            if g.kind in GROUP_KINDS and rs and min(rs) < max(rs):
                together.append((min(rs), max(rs)))
        side = FRAME_SIDE if self.frames else 14.0
        lead = (FRAME_TOP if self.frames else 0.0) + 14.0 + under
        shape = _Shape(
            {i.id: i.kind for i in items},
            rank,
            edges,
            frozenset(t for _, t in edges),
        )
        zone, best = side + 14.0, layout
        for _ in range(4):
            breaks = _row_breaks(layout, shape, together, avail, zone)
            if not breaks:
                return best
            base = run(crossing_edges(layout, breaks))
            best = wrap_rows(base, breaks, lead=lead, tail=tail, side=side)
            if best.width <= avail + 0.5:
                return best
            inner = max(r.right - r.left for r in best.rows)
            actual = (best.width - inner) / 2
            if actual <= zone + 0.5:
                break
            zone = actual
        return best if best.width < layout.width else layout

    def _items(self, box_w: float, avail: float | None, min_h: dict[str, float]) -> list[_Item]:
        made = _Items(
            self.model, self.theme, self.detail, box_w, avail, self.letters, min_h, self.icons
        )
        made.narrow = self.loose  # a flow too wide for one-line titles wraps them
        return made.build()

    def _many_siblings(self) -> bool:
        """True when some node feeds more than ``GRID_FROM`` nodes: they will form a grid."""
        outs: dict[str, int] = {}
        for e in self.model.edges:
            outs[e.source] = outs.get(e.source, 0) + 1
        return max(outs.values(), default=0) > GRID_FROM

    def _group_heights(self, items: list[_Item]) -> dict[str, float]:
        """Members of one group get the height of the tallest one."""
        height = {i.id: i.h for i in items if i.kind in ("op", "ext")}
        out: dict[str, float] = {}
        for g in self.model.groups:
            if g.kind in GROUP_KINDS:
                ids = [m for m in g.members if m in height]
                tall = max((height[m] for m in ids), default=0.0)
                for m in ids:
                    if height[m] < tall:
                        out[m] = max(out.get(m, 0.0), tall)
        return out

    def arrange(self, direction: str, box: float, width: float | None, wrap: bool = False) -> _Plan:
        if width is None:
            return self.plan(direction, box, None)
        avail = width - (X0 + PAD + (FRAME_SIDE if self.frames else 0.0) + 24.0)
        last: _Plan | None = None
        sizes = [box]
        while sizes[-1] - 20 >= MIN_BOX - 1e-6:
            sizes.append(sizes[-1] - 20)
        if sizes[-1] > MIN_BOX + 1e-6 and box > MIN_BOX:
            sizes.append(MIN_BOX)
        sizes += [s for s in (180.0, 160.0, 140.0, 120.0) if s < sizes[-1]]
        if direction == "TB" and self._many_siblings():
            sizes = [sizes[-1]]  # a grid: small boxes give more columns, so a shorter figure
        best: _Plan | None = None
        if wrap:  # rows: the fewest rows, then the largest boxes. The flow stays left to right
            ok = False
            for size in sizes:
                last = self.plan(direction, size, avail, 0.0, 1.0, True)
                fits = last.graph_w <= avail and (self.pull or _one_row(self.model, last.ranks))
                if best is None or (fits and not ok):
                    best, ok = last, fits
                elif (fits and _row_count(last) < _row_count(best)) or (
                    not ok and last.graph_w < best.graph_w
                ):
                    best = last
            assert best is not None
            return best
        for size in sizes:
            for slack in (0.0, 40.0, 80.0, 160.0, 320.0):
                last = self.plan(direction, size, avail, slack)
                if last.graph_w <= avail and (self.pull or _one_row(self.model, last.ranks)):
                    return last
                if best is None or last.graph_w < best.graph_w:
                    best = last
        assert best is not None
        # many long edges: pack their lanes, then try tighter boxes and rows
        tries = [(sizes[-1], 320.0, q) for q in SQUEEZE]
        tries += [(140.0, 320.0, SQUEEZE[-1]), (sizes[-1], 640.0, SQUEEZE[-1])]
        tries += [(140.0, 640.0, SQUEEZE[-1])]
        for size, slack, squeeze in tries:
            if best.graph_w <= avail:
                break
            last = self.plan(direction, size, avail, slack, squeeze)
            if last.graph_w < best.graph_w:
                best = last
        return best


# ------------------------------------------------------------------ layout


@register("compute")
class ComputeLayout(Layout):
    """Compute graph: operations are nodes and tensors are edges labelled with dimensions."""

    supports = {"flow"}
    options = {"direction": "lr", "legend": True, "box": 280.0}

    def build(self, model: SemanticModel, *, detail: Detail, theme: Theme) -> Scene:
        want = str(self.opt["direction"]).lower()
        if want not in ("lr", "tb"):
            raise ValueError(f"direction must be 'lr' or 'tb', not {self.opt['direction']!r}")
        box = max(MIN_BOX, float(self.opt["box"]))
        stages = [g for g in model.groups if g.kind == "stage"]
        letters: dict[str, str] = {}
        for k, g in enumerate(stages):
            for m in g.members:
                if m in {n.id for n in model.nodes if n.is_op}:
                    # a stage tag is a short mark. One that is far too long is shortened
                    letters.setdefault(m, ellipsize(g.tag or chr(97 + k), 40.0, SMALL, "sans", 600))
        planner = _Planner(model, theme, detail, letters, self.icon_resolver(model))
        if want == "tb":
            plan = self._search(planner, model, "TB", box, False)[0]
        else:
            # the ladder of smaller boxes first, then rows that step down, and only
            # then a turn to top to bottom
            plan, fits = self._search(planner, model, "LR", box, False)
            if not fits:
                plan, fits = self._search(planner, model, "LR", box, True)
            if not fits:
                plan = self._search(planner, model, "TB", box, False)[0]
                plan.note = (
                    "Drawn top to bottom: the flow does not fit left to right "
                    f"in {int(self.width or 0)} px."
                )
        return snap_icons(_Painter(self, model, theme, detail, plan, stages).paint())

    def _search(
        self, planner: _Planner, model: SemanticModel, direction: str, box: float, wrap: bool
    ) -> tuple[_Plan, bool]:
        """The first plan that fits the width, or the narrowest one and False.

        Inputs in one row first, then inputs next to their first user. A flow that
        still does not fit drops the straight spine and the lanes.
        """
        tried: list[_Plan] = []
        fitting: list[_Plan] = []
        for loose, pull in ((False, False), (False, True), (True, False), (True, True)):
            planner.loose, planner.pull = loose, pull
            plan = planner.arrange(direction, box, self.width, wrap)
            if pull or _one_row(model, plan.ranks):
                if self._fits(plan):
                    if not wrap:
                        return plan, True
                    fitting.append(plan)  # rows: the fewest rows wins, the first on a tie
                else:
                    tried.append(plan)
        if fitting:
            return min(fitting, key=_row_count), True
        return min(tried, key=lambda p: p.graph_w), False

    def _fits(self, plan: _Plan) -> bool:
        if self.width is None:
            return True
        return plan.graph_w <= self.width - (X0 + PAD + (FRAME_SIDE if plan.frames else 0.0) + 24.0)


def _row_count(plan: _Plan) -> int:
    return max(len(plan.layout.rows), 1)


def _one_row(model: SemanticModel, ranks: dict[str, int]) -> bool:
    """True when every input of the flow sits in one layer."""
    fed = {e.target for e in model.edges}
    return len({ranks[n.id] for n in model.nodes if n.id not in fed and n.id in ranks}) <= 1


class _Painter:
    def __init__(
        self,
        layout: ComputeLayout,
        model: SemanticModel,
        theme: Theme,
        detail: str,
        plan: _Plan,
        stages: list[GroupView],
    ) -> None:
        self.opt = layout.opt
        self.width = layout.width
        self.model, self.theme, self.detail, self.plan = model, theme, detail, plan
        self.stages = stages
        self.lr = plan.direction == "LR"
        self.scene = Scene(theme=theme, title=model.title)
        self.taken: list[Box] = []
        self.items = {i.id: i for i in plan.items}
        self.routes: dict[tuple[str, str], tuple[Point, ...]] = {}
        self.whole: dict[str, tuple[Box, float]] = {}  # frames that hold all members
        self.member_boxes: dict[str, list[Box]] = {}  # the member boxes of those frames
        self.bracketed = False  # a bracket is drawn, so the key names it
        self.movable: list[tuple[Group, float, float]] = []  # tags that may slide

    # -- main

    def paint(self) -> Scene:
        model, plan, scene = self.model, self.plan, self.scene
        content_w = self._content_width()
        probe = Group()
        top = title_block(probe, model, self.theme, x=X0, y=40, width=content_w, detail=self.detail)
        title_block(scene, model, self.theme, x=X0, y=40, width=content_w, detail=self.detail)
        lead = (FRAME_TOP if plan.frames else 0.0) + 8.0
        ox, oy = X0 + PAD, top + lead
        self._offset = (ox, oy)
        boxes = {i: b.moved(ox, oy) for i, b in plan.layout.boxes.items()}
        routes = {
            k: tuple((x + ox, y + oy) for x, y in pts) for k, pts in plan.layout.routes.items()
        }
        bottom = oy + plan.layout.height + PAD
        found = self._frame_boxes(boxes)
        merged = self._merged(routes)
        self.routes = {k: v for k, v in routes.items() if k not in self._hidden(merged)}
        for fe in merged:
            self.routes[fe.merged.pairs[0]] = fe.points
        ends = self._edges(routes, merged)
        self._frames(boxes, found)
        for item in plan.items:
            g = scene.group(node=item.owner, role=item.role, title=item.title)
            box = boxes[item.id]
            item.draw(g, box.x, box.y)
        self._defaults(boxes)
        clear_of_edges(scene, self.movable)
        self._ports(ends)

        y = bottom + 20.0
        if self.stages:
            y = self._stage_key(y, content_w)
        if model.mode == "inspect" and self.detail == "full":
            y = self._size_key(y)
        if model.mode == "inspect" and model.checks:
            y = self._checks(y, content_w)
        if self.opt["legend"]:
            y = legend(scene, X0, y + 4, model.dims, self.theme, content_w, marks=self._marks())
        y = self._unused_dims(y, content_w)
        extra = (
            ["Long edges are packed close together to fit the width."] if plan.squeeze < 1 else []
        )
        extra += [plan.note] if plan.note else []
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
        scene.meta["layout"] = "compute"
        scene.meta["direction"] = plan.direction
        ops = sum(1 for n in model.nodes if n.is_op)
        tensors = sum(1 for n in model.nodes if n.is_data)
        scene.desc = (
            f"Compute graph of {model.title}: {ops} operation{'s' if ops != 1 else ''} "
            f"and {tensors} tensor{'s' if tensors != 1 else ''}."
        )
        report(scene, model)
        return scene.fit()

    def _content_width(self) -> float:
        if self.width is not None:
            return self.width - X0 - 24.0
        return max(self.plan.graph_w + 2 * PAD, 640.0)

    def _defaults(self, boxes: dict[str, Box]) -> None:
        """Mark the default member of a ``one_of`` group that is not an operation.

        An operation carries the tag in its header band.
        """
        for g in self.model.groups:
            member = g.declared_default
            if g.kind != "one_of" or member not in boxes or len(g.members) < 2:
                continue
            if member is not None and not self.model.node(member).is_op:
                box = boxes[member]
                default_tag(
                    self.scene,
                    box.x2 - 8,
                    box.y2 - 21,
                    self.theme,
                    word=default_word(self.model, member),
                )

    def _marks(self) -> list[str]:
        model = self.model
        marks: list[str] = []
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

    # -- edges

    def _merged(self, routes: dict[tuple[str, str], tuple[Point, ...]]) -> list[FrameEdge]:
        """Edges of ``one_of`` groups that end at their frame, with their routes.

        A merge stands for the edges between one node and all members. The members
        are boxes, so each edge ends in one segment of the chain of the edge.
        """
        model, items = self.model, self.items
        boxed = {i for i, it in items.items() if it.kind in ("op", "ext")}
        merges = plan_merges(model, member_ok=lambda m: m in boxed)
        by_pair = {(e.source, e.target): e for e in model.edges}
        segments = []
        for m in merges:
            chains = [list(itertools.pairwise(_chain(model, by_pair[p]))) for p in m.pairs]
            pick = [c[-1] if m.incoming else c[0] for c in chains]
            if len({seg[0] if m.incoming else seg[1] for seg in pick}) != 1:
                continue
            segments.append(replace(m, pairs=tuple(pick)))
        frames = dict(self.whole.items())
        merged = frame_edges(
            segments, frames, routes, self.plan.direction, members=self.member_boxes
        )
        self.bracketed = bool(merged)
        return merged

    def _hidden(self, merged: list[FrameEdge]) -> set[tuple[str, str]]:
        return hidden_pairs(merged) - {fe.merged.pairs[0] for fe in merged}

    def _edges(
        self,
        routes: dict[tuple[str, str], tuple[Point, ...]],
        merged: list[FrameEdge],
    ) -> dict[tuple[str, str], Point]:
        """Draw every model edge. Return the end point of each, for port names."""
        drawn: set[tuple[str, str]] = set()
        ends: dict[tuple[str, str], Point] = {}
        cut = hidden_pairs(merged)
        ox, oy = self._offset
        for trunk in self.plan.trunks:  # a fan into a grid: one trunk, one drop per edge
            draw_bundle(
                self.scene,
                moved_bundle(trunk, ox, oy),
                self.theme,
                head=HEAD_SIZE,
                name=self._owner,
            )
            cut = cut | set(trunk.bundle.edges)
        owner: dict[tuple[str, str], Group] = {}  # the group of a merged edge draws its chain
        self.last: dict[tuple[str, str], Group] = {}  # the group that draws the arrow of an edge
        for fe in merged:
            m = fe.merged
            g = self.scene.group(role="edge", data=m.data())
            g.title = f"{m.source} to {m.target}"
            for pair in self._model_pairs(fe):
                owner[pair] = g
                if m.incoming:
                    ends[pair] = fe.points[-1]
                    self.last[pair] = g
            dash = {"reference": "5 4", "control": "1.5 3.5"}.get(m.kind)
            seg = m.pairs[0]
            head = m.incoming or (seg[1] == m.outside and self.items[seg[1]].kind != "label")
            self._stroke(g, fe.points, dash, head)
            draw_bracket(g, fe, self.theme, self.lr)
        for e in self.model.edges:
            chain = _chain(self.model, e)
            edge_group: Group | None = owner.get((e.source, e.target))
            dash = {"reference": "5 4", "control": "1.5 3.5"}.get(e.kind)
            segments = list(itertools.pairwise(chain))
            for k, seg in enumerate(segments):
                last = k == len(segments) - 1
                if last and (e.source, e.target) not in ends:
                    ends[(e.source, e.target)] = routes[seg][-1]
                if seg in drawn or seg in cut or seg in self.plan.hidden:
                    continue
                drawn.add(seg)
                if edge_group is None:
                    edge_group = self.scene.group(
                        role="edge", data={"source": e.source, "target": e.target}
                    )
                    edge_group.title = f"{e.source} to {e.target}"
                self._stroke(
                    edge_group, routes[seg], dash, last and self.items[seg[1]].kind != "label"
                )
                if last:
                    self.last[(e.source, e.target)] = edge_group
        return ends

    def _owner(self, item: str) -> str:
        """The model node that an item draws."""
        return self.items[item].owner

    def _model_pairs(self, fe: FrameEdge) -> list[tuple[str, str]]:
        """Model edges (source, target) that a merged edge stands for."""
        keys = set(fe.merged.edge_keys)
        return [(e.source, e.target) for e in self.model.edges if e.key in keys]

    def _stroke(self, g: Group, pts: tuple[Point, ...], dash: str | None, head: bool) -> None:
        c = self.theme.colors
        d = route_path(list(pts), self.plan.direction, trim=HEAD_SIZE * 0.8 if head else 0)
        g.path(d, stroke=c.edge, sw=1.25, dash=dash, cap="butt" if dash else "round")
        if head:
            x, y = pts[-1]
            g.arrow_head(x, y, route_angle(pts), fill=c.edge, size=HEAD_SIZE)

    def _ports(self, ends: dict[tuple[str, str], Point]) -> None:
        """Print the port of every edge that has one, beside the end of its own edge."""
        if self.detail != "full":
            return
        requests = []
        for e in self.model.edges:
            g = self.last.get((e.source, e.target))
            if e.port and g is not None:
                data = {"source": g.data["source"], "target": g.data["target"], "port": e.port}
                requests.append(EdgeLabel(g, ends[(e.source, e.target)], e.port, "port", data))
        seen: set[tuple[str, str, str]] = set()
        unique = []
        for r in requests:  # a merged edge prints its port once
            key = (r.data["source"], r.data["target"], r.text)
            if key not in seen:
                seen.add(key)
                unique.append(r)
        label_edges(self.scene, unique, size=SMALL, fill=self.theme.colors.muted)

    # -- groups

    def _member_box(self, node_id: str, boxes: dict[str, Box]) -> Box | None:
        return boxes.get(node_id)

    def _frame_box(self, ids: list[str], boxes: dict[str, Box], group: GroupView) -> Box | None:
        members = [b for i in ids if (b := boxes.get(i)) is not None]
        if not members:
            return None
        union = members[0]
        for b in members[1:]:
            union = union.union(b)
        box = Box(
            union.x - FRAME_SIDE,
            union.y - FRAME_TOP,
            union.w + 2 * FRAME_SIDE,
            union.h + FRAME_TOP + FRAME_SIDE,
        )
        others = [
            boxes[i.id] for i in self.plan.items if i.owner not in group.members and i.id in boxes
        ]
        return None if any(box.overlaps(b) for b in others) else box

    def _frame_boxes(self, boxes: dict[str, Box]) -> list[tuple[float, GroupView, list[str], Box]]:
        """Place the frames. Remember those that hold all members of their group."""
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
                    self.whole[g.id] = (whole, FRAME_TOP)
                    self.member_boxes[g.id] = [boxes[i] for i in ids]
                continue
            by_rank: dict[int, list[str]] = {}
            for m in ids:
                by_rank.setdefault(self.plan.ranks[m], []).append(m)
            for part in by_rank.values():
                box = self._frame_box(part, boxes, g)
                if box is not None:
                    found.append((-box.w * box.h, g, part, box))
        found.sort(key=lambda f: f[0])
        return found

    def _frames(
        self, boxes: dict[str, Box], found: list[tuple[float, GroupView, list[str], Box]]
    ) -> None:
        for _, g, ids, box in found:
            tag = GROUP_WORDS[g.kind]
            room = box.w - 20 - text_width(f"{tag} · ", SMALL)
            fits = g.label and text_width(g.title, SMALL) <= room
            label = g.title if fits else None
            frame = group_frame(self.scene, box, g.kind, self.theme, label=label)
            frame.title = f"{tag}: {g.title}"
            self.movable.append((gather_texts(frame, "frame-tag"), box.x + 8, box.x2 - 8))
            if g.kind == "one_of" and len(ids) > 1:
                order = sorted(
                    ids,
                    key=lambda i: (self.plan.ranks[i], boxes[i].y if self.lr else boxes[i].x),
                )
                self._separators(frame, box, [(self.plan.ranks[i], boxes[i]) for i in order])

    def _separators(self, canvas: Canvas, frame: Box, members: list[tuple[int, Box]]) -> None:
        for (ra, a), (rb, b) in itertools.pairwise(members):
            if ra == rb and not self.lr:
                x = (a.x2 + b.x) / 2
                top, bottom = min(a.y, b.y) - 4, max(a.y2, b.y2) + 4  # this row only
                or_separator(canvas, x, top, bottom, self.theme)
            else:
                lo, hi = sorted((a.y2, b.y)) if self.lr else (a.y2, b.y)
                or_separator(
                    canvas, (lo + hi) / 2, frame.x + 8, frame.x2 - 8, self.theme, horizontal=True
                )

    # -- stages, checks, extras

    def _stage_key(self, y: float, width: float) -> float:
        c = self.theme.colors
        g = self.scene.group(role="stage-key")
        x = X0
        g.text(x, y, "Stages", size=SMALL, fill=c.muted, weight=600)
        x += text_width("Stages", SMALL, "sans", 600) + 12
        for k, grp in enumerate(self.stages):
            # a tag or a title that is far too long is shortened, so the row keeps the width
            letter = ellipsize(grp.tag or chr(97 + k), 40.0, SMALL, "sans", 600)
            title = grp.title
            w = text_width(letter + "  " + title, SMALL, "sans", 600) + 18
            if x > X0 + 60 and x + w > X0 + width:
                x, y = X0, y + SMALL + 9
            if x + w > X0 + width:  # still too long on a fresh line: shorten the title
                room = X0 + width - x - text_width(letter + "  ", SMALL, "sans", 600) - 20
                title = ellipsize(title, max(40.0, room), SMALL, "sans", 600)
                w = text_width(letter + "  " + title, SMALL, "sans", 600) + 18
            spans = [Span(letter + "  ", fill=c.ink, weight=600), Span(title, fill=c.muted)]
            g.text(x, y, spans, size=SMALL, fill=c.muted)
            x += w
        return y + 18

    def _size_key(self, y: float) -> float:
        c = self.theme.colors
        g = self.scene.group(role="size-key")
        spans = size_key_spans(self.theme)
        g.text(X0, y, spans, size=SMALL, fill=c.muted)
        return y + 22

    def _checks(self, y: float, width: float) -> float:
        c = self.theme.colors
        cols = 2 if width > 900 else 1
        gap = 24.0
        col_w = (width - 24 - gap * (cols - 1)) / cols
        rows: list[tuple[Check, list[str], list[str], float]] = []
        for ck in self.model.checks:
            lines = wrap(ck.label, col_w - 36, LABEL, "sans", 400)
            spans = self._check_note(ck)
            plain = "".join(s.text for s in spans)
            notes = wrap(plain, col_w - 36, SMALL, "mono")
            rows.append((ck, lines, notes, len(lines) * 15.0 + len(notes) * 14.0 + 8.0))
        split = math.ceil(len(rows) / cols) if rows else 0
        columns = [rows[k * split : (k + 1) * split] for k in range(cols)]
        h = 44 + max((sum(r[3] for r in col) for col in columns), default=0.0) + 8
        g = self.scene.group(role="panel", title="Checks")
        g.rect(X0, y, width, h, fill=c.card, stroke=c.hair, sw=1, rx=4)
        g.text(X0 + 12, y + 21, "Checks", size=SIZE["heading"], fill=c.ink, weight=600)
        for k, col in enumerate(columns):
            x = X0 + 12 + k * (col_w + gap)
            cy = y + 44
            for ck, lines, notes, height in col:
                status_mark(g, x + 7, cy - 4, ck.status, self.theme, r=6.5)
                for i, line in enumerate(lines):
                    g.text(x + 24, cy + i * 15, line, size=LABEL, fill=c.ink)
                for i, line in enumerate(notes):
                    spans = self._check_note(ck) if len(notes) == 1 else [Span(line, family="mono")]
                    g.text(x + 24, cy + len(lines) * 15 + i * 14, spans, size=SMALL, fill=c.muted)
                cy += height
        return y + h + 16

    def _check_note(self, ck: Check) -> list[Span]:
        spans = [Span(ck.node or "flow", family="mono")]
        if ck.detail and self.detail == "full":
            spans.append(Span("  " + ck.detail, family="sans"))
        return spans

    def _unused_dims(self, y: float, width: float) -> float:
        """Name the flow-wide dimensions that no node of the figure carries."""
        model = self.model
        used = {d.name for n in model.nodes for d in n.dims or ()}
        used |= {ch.name for n in model.nodes for ch in n.changes}
        used |= {ch.into for n in model.nodes for ch in n.changes if ch.into}
        rest = [d for d in model.dims if d.name not in used]
        if not rest:
            return y
        c = self.theme.colors
        g = self.scene.group(role="legend")
        x = X0
        g.text(x, y + 14, "Also named in the spec", size=SMALL, fill=c.muted)
        cursor = x + text_width("Also named in the spec", SMALL) + 10
        cy = y + 14
        for k, dim in enumerate(rest):
            word = dim.name + ("," if k < len(rest) - 1 else "")
            w = _mono(word) + 6
            if cursor + w > X0 + width:
                cursor, cy = X0, cy + 15
            g.text(
                cursor,
                cy,
                word,
                size=SMALL,
                fill=dim_ink(self.theme, dim),
                family="mono",
                weight=600,
            )
            cursor += w
        return cy + 6
