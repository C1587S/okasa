"""Dimension lanes: one horizontal line per dimension.

The main path of the flow runs left to right. A lane ends with a cap where an
operation contracts or reduces its dimension. A lane starts with a dot where an
operation introduces one. Inputs that join from the side sit on the lanes they
carry. Branches that feed a side input get their own strip below.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from okasa.layouts import Layout, register
from okasa.provenance.doctext import is_document
from okasa.scene.notation import (
    FORMULA,
    draw_lines,
    formula_rows,
    label_beside,
    note_lines,
    note_paragraph,
    report,
    symbol_mark,
)
from okasa.scene.parts import (
    SIZE,
    broadcast_spans,
    couples_spans,
    dim_color,
    dim_dash,
    dim_ink,
    external_box,
    footer,
    header_icon,
    icon_room,
    index_letters,
    legend,
    node_icon,
    op_symbol,
    op_symbol_width,
    paragraph,
    snap_icons,
    status_mark,
    title_block,
)
from okasa.scene.primitives import Box, Canvas, Scene, Span
from okasa.scene.text import ellipsize, text_width, wrap
from okasa.semantics.model import Dim, DimChange, NodeView, SemanticModel
from okasa.semantics.stepwords import (
    broadcast_dims,
    overlap_suffix,
    select_by_words,
)
from okasa.themes import Theme

if TYPE_CHECKING:
    from okasa.icons import Icon

SizeText = Callable[[str, float, Dim, str], None]

MARGIN = 32.0
PILL = 9.0  # half width of a data pill
STEM_GAP = 6.0  # distance between the end of a lane and the stem of an operation
BOX_PAD = 8.0  # between the symbol mark and the box of its group


@dataclass
class _Strip:
    """One lane strip: a linear path with its side inputs."""

    title: str | None
    path: list[NodeView]
    side: dict[str, list[NodeView]] = field(default_factory=dict)


def _heading(node: NodeView) -> str:
    """The words above a column: the plain symbol, then the short label."""
    sym = _plain_symbol(node)
    return f"{sym} {node.short}" if sym else node.short


def _side_tag(side: NodeView, k: int) -> str:
    """The mark above a side input: its plain symbol, else its number."""
    return _plain_symbol(side) or str(k + 1)


def _side_words(side: NodeView, k: int) -> str:
    """The side input under the lanes, named by the mark above it: ``W population per town``."""
    sym = _plain_symbol(side)
    return f"{sym} {side.short}" if sym else f"({k + 1}) {side.short}"


def _plain_symbol(node: NodeView) -> str:
    """The symbol of a data node when it is plain letters, such as ``T``. Else empty.

    The heading prints it before the label, as the text view does. A symbol in TeX
    notation is not printed there: a heading is a line of words.
    """
    if node.is_op or node.is_external:
        return ""
    sym = (node.spec.symbol or "").strip()
    return sym if sym and len(sym) <= 3 and sym.isalnum() else ""


def _change_words(model: SemanticModel, *, ending: bool) -> str:
    """The changes the figure draws with a cap (``ending``) or a dot, in words. Else empty.

    The legend names only what the flow does, so a reader does not meet a word before
    the flow uses it, and a mark the figure does not draw has no legend entry.
    """
    changes = [ch for n in model.nodes if n.is_op for ch in n.changed()]
    pairs: list[tuple[str, str]]
    if ending:
        kinds = {ch.kind for ch in changes if ch.ends}
        pairs = [("reduce", "reduced"), ("drop", "reduced"), ("contract", "contracted")]
        pairs.append(("rename", "renamed"))
    else:
        kinds = {ch.kind for ch in changes if ch.starts}
        pairs = [("introduce", "introduced"), ("target", "target"), ("renamed", "renamed")]
    words = list(dict.fromkeys(w for k, w in pairs if k in kinds))
    if words == ["target"]:
        return "target of a contraction"
    return " or ".join(words)


def _reader_names(model: SemanticModel, readers: list[NodeView]) -> str:
    """Who reads a side branch: the step numbers of a plan, else the titles of the nodes."""
    plan = getattr(model, "plan", None)
    numbers = {s.id: s.number for s in plan.steps} if plan is not None else {}
    names = [numbers.get(n.id) or n.short for n in readers]
    return ", ".join(names)


def _stated_change(node: NodeView) -> str:
    """The change of dimensions the spec states for an operation: ``day → month``.

    Empty when the transform is unknown or absent. It is printed when the input is not known,
    so the change cannot be drawn on the lanes but is not undescribed either.
    """
    t = getattr(node.spec, "transform", None)
    if t is None or getattr(t, "unknown", False):
        return ""
    parts = [f"{a} → {b}" for a, b in (getattr(t, "contract", None) or {}).items()]
    removed = list(getattr(t, "reduce", None) or ())
    if removed:
        parts.append("− " + ", ".join(str(r) for r in removed))
    added = list(getattr(t, "introduce", None) or ())
    if added:
        parts.append("+ " + ", ".join(str(a) for a in added))
    return "  ".join(parts)


def _change_spans(model: SemanticModel, node: NodeView, theme: Theme) -> list[Span]:
    """One line that states what an operation does to dimensions, in role colours."""
    c = theme.colors
    spans: list[Span] = []

    def sep() -> None:
        if spans:
            spans.append(Span("  ", fill=c.muted))

    def name(change: DimChange, dim: Dim | None) -> Span:
        return Span(change.name, fill=dim_ink(theme, dim) if dim else c.ink, weight=600)

    for change in node.changed():
        if change.kind == "contract":
            sep()
            spans.append(name(change, change.before))
            spans.append(Span(" → ", fill=c.muted))
            target = next((x for x in node.changes if x.name == change.into), None)
            dim = target.after if target else None
            spans.append(
                Span(change.into or "?", fill=dim_ink(theme, dim) if dim else c.ink, weight=600)
            )
            if node.overlaps:
                spans.append(Span(overlap_suffix(node), fill=c.muted))
    removed = [x for x in node.changed() if x.kind in ("reduce", "drop")]
    if removed:
        sep()
        spans.append(Span("− ", fill=c.muted))
        for i, change in enumerate(removed):
            if i:
                spans.append(Span(", ", fill=c.muted))
            spans.append(name(change, change.before))
    added = [x for x in node.changed() if x.kind == "introduce"]
    if added:
        sep()
        spans.append(Span("+ ", fill=c.muted))
        for i, change in enumerate(added):
            if i:
                spans.append(Span(", ", fill=c.muted))
            spans.append(name(change, change.after))
    for change in node.changed():
        if change.kind == "rename":
            sep()
            spans.append(name(change, change.before))
            spans.append(Span(f" ⇒ {change.into}", fill=c.muted))
        elif change.kind == "select" and node.decided_by(change.name):
            sep()
            spans.append(name(change, change.after or change.before))
            spans.append(Span(" " + select_by_words(model, node, change.name), fill=c.muted))
        elif change.kind in ("keep", "select") and change.after is not None:
            sep()
            spans.append(name(change, change.after))
            spans.append(Span(f"[{change.after.size_text}]", fill=c.muted))
    for extra in (broadcast_spans(node, theme) if broadcast_dims(node) else [],) + (
        (couples_spans(node, theme),) if node.couples else ()
    ):
        if extra:
            sep()
            spans.extend(extra)
    return spans


def _chunks(
    path: list[NodeView], widths: dict[str, float], per_row: int, room: float
) -> list[list[NodeView]]:
    """Split a strip into rows of at most ``per_row`` columns whose widths fit ``room``."""
    out: list[list[NodeView]] = []
    current: list[NodeView] = []
    used = 0.0
    for node in path:
        w = widths[node.id]
        if current and (len(current) >= per_row or used + w > room + 1e-6):
            out.append(current)
            current, used = [], 0.0
        current.append(node)
        used += w
    if current:
        out.append(current)
    return out


def _wrap_spans(spans: list[Span], max_width: float, size: float) -> list[list[Span]]:
    """Break a list of spans into lines. A span is never split."""
    lines: list[list[Span]] = [[]]
    width = 0.0
    for span in spans:
        w = text_width(span.text, size, "mono", span.weight or 400)
        if lines[-1] and width + w > max_width and span.text.strip():
            lines.append([])
            width = 0.0
        if not lines[-1] and not span.text.strip():
            continue
        lines[-1].append(span)
        width += w
    return [line for line in lines if line]


@register("lanes")
class Lanes(Layout):
    """Dimension lanes: one line per dimension. Shows what is kept, reduced or introduced."""

    supports = {"flow"}
    options = {"step": 118.0, "lane_gap": 30.0, "legend": True, "branches": True}
    #: Icon resolver of the figure being built. ``None``: no pack was chosen.
    _icons: Callable[[NodeView], Icon | None] | None = None
    #: Index letter of each dimension, as the text view prints it.
    _letters: dict[str, str]

    # ------------------------------------------------------------------ structure

    def _strips(self, model: SemanticModel) -> tuple[list[_Strip], list[NodeView]]:
        """Split the flow into a main strip, side-branch strips and leftover nodes."""
        strips: list[_Strip] = []
        drawn: set[str] = set()
        order = {n.id: i for i, n in enumerate(model.nodes)}

        def ancestors(node_id: str) -> set[str]:
            seen: set[str] = set()
            stack = list(model.node(node_id).inputs)
            while stack:
                current = stack.pop()
                if current not in seen:
                    seen.add(current)
                    stack.extend(model.node(current).inputs)
            return seen

        def longest_path_to(end: str) -> list[NodeView]:
            allowed = {i for i in ancestors(end) if i not in drawn and model.is_default(i)} | {end}
            best: dict[str, tuple[int, str | None]] = {}
            for node in model.nodes:
                if node.id not in allowed:
                    continue
                length, parent = 1, None
                for p in node.inputs:
                    if p in best and best[p][0] + 1 > length:
                        length, parent = best[p][0] + 1, p
                best[node.id] = (length, parent)
            path: list[str] = []
            cursor: str | None = end
            while cursor is not None:
                path.append(cursor)
                cursor = best[cursor][1]
            return [model.node(i) for i in reversed(path)]

        def add(title: str | None, path: list[NodeView]) -> None:
            ids = {n.id for n in path}
            strip = _Strip(title, path)
            for node in path:
                sides = [model.node(i) for i in node.inputs if i not in ids and model.is_default(i)]
                if sides:
                    strip.side[node.id] = sides
            strips.append(strip)
            drawn.update(ids)
            pending = [s for sides in strip.side.values() for s in sides]
            for side in pending:
                drawn.add(side.id)
            if not self.opt["branches"]:
                return
            for side in sorted(pending, key=lambda n: order[n.id]):
                undrawn = [i for i in ancestors(side.id) if i not in drawn and model.is_default(i)]
                if undrawn:
                    names = _reader_names(model, [n for n in path if side.id in n.inputs])
                    add(f"Input to {names} · {side.short}", longest_path_to(side.id))

        add(None, [model.node(i) for i in model.main_path])
        # nodes that no strip reached: other sinks and their branches
        for node in reversed(model.nodes):
            if node.id not in drawn and model.is_default(node.id) and not node.outputs:
                add(f"Branch · {node.short}", longest_path_to(node.id))
        leftovers = [n for n in model.nodes if n.id not in drawn]
        return strips, leftovers

    # ------------------------------------------------------------------ drawing

    def build(self, model: SemanticModel, *, detail: str, theme: Theme) -> Scene:
        full = detail == "full"
        c = theme.colors
        self._icons = self.icon_resolver(model)  # None: no pack was chosen
        scene = Scene(theme=theme, title=model.title)
        strips, leftovers = self._strips(model)
        lane_gap = float(self.opt["lane_gap"]) if full else float(self.opt["lane_gap"]) - 4

        # each lane is labelled with the index letter of the text view, then its name
        self._letters = index_letters(model.dims)
        names = [self._lane_label(d) for d in model.dims]
        label_w = max((text_width(n, SIZE["label"], "mono", 600) for n in names), default=40.0) + 34
        label_w = min(label_w, 150.0) if self.width else label_w
        longest = max((len(s.path) for s in strips), default=1)
        step = float(self.opt["step"])
        if self.width:
            total = self.width
            room = total - 2 * MARGIN - label_w - 16
            per_row = max(2, int(room // 96))
            step = max(96.0, min(step, room / min(per_row, longest)))
            per_row = max(2, int(room // step))
            room = max(room, per_row * step)
        else:
            per_row = max(1, longest)  # a flow without nodes still draws its title
        widths = {n.id: self._column(n, step, full) for s in strips for n in s.path}
        if not self.width:
            widest = max((sum(widths[n.id] for n in s.path) for s in strips), default=step)
            total = max(720.0, 2 * MARGIN + label_w + 16 + widest + 24)
            room = widest
        inner = total - 2 * MARGIN

        y = title_block(scene, model, theme, x=MARGIN, y=40, width=inner, detail=detail)
        has_stages = any(g.kind == "stage" for g in model.groups)

        for strip in strips:
            if strip.title:
                scene.line(MARGIN, y, MARGIN + inner, y, stroke=c.hair, sw=1)
                scene.text(
                    MARGIN, y + 20, strip.title, size=SIZE["heading"], fill=c.ink, weight=600
                )
                y += 34
            start = 0
            for chunk in _chunks(strip.path, widths, per_row, room):
                previous = strip.path[start - 1] if start else None
                start += len(chunk)
                more = start < len(strip.path)
                y = self._row(
                    scene,
                    model,
                    theme,
                    strip,
                    chunk,
                    previous,
                    more,
                    y,
                    label_w,
                    widths,
                    lane_gap,
                    inner,
                    full,
                    has_stages,
                )
                y += 18

        y = self._panels(scene, model, theme, leftovers, y, inner, full)
        if self.opt["legend"]:
            y = self._legend(scene, model, theme, y, inner, full)
        y = footer(
            scene, model, theme, x=MARGIN, y=y + 6, width=inner, detail=detail, node_notes=True
        )
        scene.width, scene.height = total, y + 14
        report(scene, model)
        ops = sum(1 for n in model.nodes if n.is_op)
        scene.desc = (
            f"Dimension lanes of {model.title}: {len(model.dims)} dimensions, "
            f"{len(model.nodes) - ops} data nodes and {ops} operations."
        )
        return snap_icons(scene)

    def _column(self, node: NodeView, step: float, full: bool) -> float:
        """Width of the column of a node: the step, or wider for a wide symbol or notation.

        A pill and its group box keep 8 px to the column edge. Notation in a note
        that cannot break keeps 3 px on each side.
        """
        width = step
        if node.is_op:
            width = max(width, op_symbol_width(node.symbol) + 2 * BOX_PAD + 4)
        if full and node.is_op:
            for note in node.spec.notes:
                if "$" in note:
                    lines = note_lines(note, step - 6, size=SIZE["small"])
                    width = max(width, max((ln.width for ln in lines), default=0.0) + 6)
        return width

    def _row(
        self,
        scene: Scene,
        model: SemanticModel,
        theme: Theme,
        strip: _Strip,
        chunk: list[NodeView],
        previous: NodeView | None,
        more: bool,
        y0: float,
        label_w: float,
        widths: dict[str, float],
        lane_gap: float,
        inner: float,
        full: bool,
        has_stages: bool,
    ) -> float:
        c = theme.colors
        small = SIZE["small"]
        sides = {n.id: strip.side.get(n.id, []) for n in chunk}
        width = {n.id: widths[n.id] for n in chunk}

        # lanes of this row, in flow order
        used: set[str] = set()
        for node in chunk:
            used.update(node.dim_names)
            used.update(ch.name for ch in node.changes)
            for side in sides[node.id]:
                used.update(side.dim_names)
        if previous is not None:
            used.update(previous.dim_names)
        lanes = [d for d in model.dims if d.name in used]
        lane_dim = {d.name: d for d in lanes}

        document = is_document(getattr(model, "plan", None))
        two_lines = False
        if has_stages and document:  # a title is never cut: a band too narrow for it wraps
            widths_by_run: list[tuple[str | None, float]] = []
            for node in chunk:
                stage = next(iter(model.groups_of(node.id, "stage")), None)
                key = stage.id if stage else None
                if widths_by_run and widths_by_run[-1][0] == key:
                    widths_by_run[-1] = (key, widths_by_run[-1][1] + width[node.id])
                else:
                    widths_by_run.append((key, width[node.id]))
            for key, w in widths_by_run[:-1]:
                if key is None:
                    continue
                group = model.group(key)
                text = f"{group.tag}  {group.title}" if group.tag else group.title
                two_lines = two_lines or text_width(text, small, "sans", 600) + 18 > w
        stage_h = (38.0 if two_lines else 24.0) if has_stages else 0.0
        # a heading takes a third line before it is cut, when a column needs one
        label_lines = max(
            2,
            min(
                4,
                max(
                    (
                        len(wrap(_heading(n), width[n.id] - 8, SIZE["label"], "sans", 600))
                        for n in chunk
                    ),
                    default=2,
                ),
            ),
        )
        sublines = {n.id: self._subline(n, width[n.id] - 6) for n in chunk} if full else {}
        sub_rows = max((len(v) for v in sublines.values()), default=0)
        head = stage_h + label_lines * 15 + (max(sub_rows, 1) * 13 + 2 if full else 0) + 8
        circle_y = y0 + head + 18
        band_top = circle_y + 14 + 24
        lane_y = {d.name: band_top + i * lane_gap for i, d in enumerate(lanes)}
        band_bottom = band_top + max(0, len(lanes) - 1) * lane_gap

        x_lanes = MARGIN + label_w + 16
        xs: dict[str, float] = {}
        x_end = x_lanes
        if chunk and sides[chunk[0].id]:  # side inputs of the first column stay right of the names
            leading = sides[chunk[0].id]
            reach = 34.0 + (len(leading) - 1) * self._side_pitch(leading, full) + PILL + 28.0
            spare = (
                MARGIN + inner - x_lanes - sum(width[n.id] for n in chunk)
            )  # never past the edge
            x_end += max(0.0, min(reach - width[chunk[0].id] / 2, spare))
        for node in chunk:
            xs[node.id] = x_end + width[node.id] / 2
            x_end += width[node.id]
        x_in = x_lanes + 2

        guides = scene.group(role="lanes")
        for dim in lanes:
            ly = lane_y[dim.name]
            guides.line(x_lanes - 6, ly, x_end, ly, stroke=c.hair, sw=1, dash="1 5")
            guides.line(
                MARGIN,
                ly,
                MARGIN + 18,
                ly,
                stroke=dim_color(theme, dim),
                sw=3,
                dash=dim_dash(theme, dim),
            )
            label = self._lane_label(dim)
            if text_width(label, SIZE["label"], "mono", 600) > label_w - 26:
                label = dim.name  # the name comes first: the letter goes before the name is cut
            label = ellipsize(label, label_w - 26, SIZE["label"], "mono", 600)
            guides.text(
                MARGIN + 25,
                ly + 4,
                label,
                size=SIZE["label"],
                fill=dim_ink(theme, dim),
                family="mono",
                weight=600,
            )

        # stage headings above the columns
        if has_stages:
            run: list[tuple[str | None, float, float]] = []
            for node in chunk:
                stage = next(iter(model.groups_of(node.id, "stage")), None)
                key = stage.id if stage else None
                left, right = xs[node.id] - width[node.id] / 2, xs[node.id] + width[node.id] / 2
                if run and run[-1][0] == key:
                    run[-1] = (key, run[-1][1], right)
                else:
                    run.append((key, left, right))
            for k, (key, left, right) in enumerate(run):
                if key is None:
                    continue
                group = model.group(key)
                band = scene.group(role="group", data={"kind": "stage"})
                heading = f"{group.tag}  {group.title}" if group.tag else group.title
                need = text_width(heading, small, "sans", 600) + 18
                if k == len(run) - 1 and document:
                    right = max(right, left + need + 1)  # a title is never cut: the band grows
                head_lines = (
                    (wrap(heading, right - left - 18, small, "sans", 600) or [heading])[:2]
                    if two_lines
                    else [ellipsize(heading, right - left - 18, small, "sans", 600)]
                )
                band.rect(left + 3, y0, right - left - 6, 20 + 14 * (two_lines), fill=c.faint, rx=4)
                for n, line in enumerate(head_lines):
                    band.text(left + 10, y0 + 14 + 14 * n, line, size=small, fill=c.ink, weight=600)

        lines = scene.group(role="lanes")
        marks = scene.group(role="lanes")

        def lane_line(name: str, x1: float, x2: float) -> None:
            dim = lane_dim.get(name)
            if dim is None or x2 - x1 < 1:
                return
            lines.line(
                x1,
                lane_y[name],
                x2,
                lane_y[name],
                stroke=dim_color(theme, dim),
                sw=3,
                dash=dim_dash(theme, dim),
                dash_offset=x1,  # keeps the dash phase across segments of one lane
            )

        def unknown_line(x1: float, x2: float) -> None:
            """Connect two columns when the dimensions in between are not known."""
            uy = band_top - 17
            lines.line(x1, uy, x2, uy, stroke=c.edge, sw=1.25, dash="1 4")

        shown: dict[str, str] = {}

        def size_text(name: str, x: float, dim: Dim, anchor: str = "start") -> None:
            """Print a size above its lane, once per value along the row."""
            if not full or shown.get(name) == dim.size_text:
                return
            shown[name] = dim.size_text
            marks.text(
                x,
                lane_y[name] - 6,
                dim.size_text,
                size=small,
                fill=c.muted,
                family="mono",
                anchor=anchor,
            )

        # lanes between columns
        before_x: float | None = None
        flowing: tuple[Dim, ...] | None = None
        if previous is not None:
            before_x, flowing = x_in, previous.dims
            marks.text(
                x_in - 2, band_top - 16, "…", size=SIZE["label"], fill=c.muted, anchor="middle"
            )
        for node in chunk:
            x = xs[node.id]
            carried = {d.name for d in flowing or ()}
            side_x = x - 34.0
            for k, side in enumerate(sides[node.id]):
                sx = side_x - k * self._side_pitch(sides[node.id], full)
                for dim in side.dims or ():
                    if dim.name not in carried:
                        lane_line(dim.name, sx, x)
                self._pill(
                    scene,
                    theme,
                    side,
                    sx,
                    lane_y,
                    band_top,
                    band_bottom,
                    size_text,
                    side=True,
                    inspect=model.inspecting,
                    tag=_side_tag(side, k) if len(sides[node.id]) > 1 else None,
                )
            if before_x is not None:
                if flowing is None:
                    unknown_line(before_x, x - (STEM_GAP if node.is_op else PILL))
                    shown.clear()  # after a gap a size is stated again
                for dim in flowing or ():
                    change = next((ch for ch in node.changes if ch.name == dim.name), None)
                    stop = x - STEM_GAP if (change is not None and change.ends) else x
                    lane_line(dim.name, before_x, stop)
            before_x, flowing = x, node.dims

            if node.is_op:
                self._op(
                    scene,
                    marks,
                    model,
                    theme,
                    node,
                    x,
                    circle_y,
                    lane_y,
                    band_top,
                    band_bottom,
                    size_text,
                    bool(sides[node.id]),
                )
            elif node.is_external:
                g = scene.group(node=node.id, role="node", title=node.label)
                external_box(g, Box(x - 30, circle_y - 13, 60, 26), theme)
                g.text(x, circle_y + 4, "external", size=small, fill=c.muted, anchor="middle")
                g.line(x, circle_y + 13, x, band_bottom + 8, stroke=c.muted, sw=1, dash="4 3")
                for dim in node.dims or ():
                    g.circle(x, lane_y[dim.name], 3.5, fill=dim_color(theme, dim))
            else:
                self._pill(
                    scene,
                    theme,
                    node,
                    x,
                    lane_y,
                    band_top,
                    band_bottom,
                    size_text,
                    side=False,
                    inspect=model.inspecting,
                    header_y=y0 + head,
                )
        if more and before_x is not None:
            if flowing is None:
                unknown_line(before_x, x_end)
            for dim in flowing or ():
                lane_line(dim.name, before_x, x_end)
            marks.text(
                x_end + 2, band_top - 16, "…", size=SIZE["label"], fill=c.muted, anchor="middle"
            )

        # headers and notes
        below = band_bottom + 26
        bottom = below

        def has_text_below(n: NodeView) -> bool:
            return n.is_op or n.dims is None or bool(sides[n.id])

        for index, node in enumerate(chunk):
            x = xs[node.id]
            step = width[node.id]
            g = scene.group(node=node.id, role="node", title=node.label)
            ty = y0 + stage_h + 14
            sym = _plain_symbol(node)
            heading = _heading(node)
            title = wrap(heading, step - 8, SIZE["label"], "sans", 600, max_lines=label_lines)
            # a column has no glyph. Its icon stands left of the label when it fits the column
            icon = node_icon(self._icons, node, model.spec, glyph=False)
            lead = icon_room(icon, theme)
            first = text_width(title[0], SIZE["label"], "sans", 600) if title else 0.0
            if not title or first + lead > step - 8:
                icon, lead = None, 0.0
            for k, line in enumerate(title):
                tx = x
                if k == 0 and icon is not None:  # the icon and the first line, centred as one
                    header_icon(g, icon, x - (first + lead) / 2, ty, theme)
                    tx = x + lead / 2
                words: str | list[Span] = line
                if k == 0 and sym and line.startswith(f"{sym} "):  # the symbol in formula type
                    words = [Span(sym, family="serif", italic=True), Span(line[len(sym) :])]
                g.text(tx, ty, words, size=SIZE["label"], fill=c.ink, weight=600, anchor="middle")
                ty += 15
            sub_y = y0 + stage_h + 14 + label_lines * 15
            for line in sublines.get(node.id, ()):
                g.text(x, sub_y, line, size=small, fill=c.muted, family="mono", anchor="middle")
                sub_y += 13
            if model.inspecting and node.status is not None:
                # operations: a badge at the top right of the symbol. Data: on the column axis.
                if node.is_op:
                    corner = symbol_mark(node.symbol).half + 5
                    status_mark(g, x + corner, circle_y - 14, node.status, theme, r=7)
                else:
                    status_mark(g, x, circle_y - 2, node.status, theme, r=7)

            # notes may use the room of neighbours that print nothing below the lanes
            before = chunk[max(0, index - 1) : index]
            after = chunk[index + 1 : index + 2]
            room = step - 6
            if not any(has_text_below(n) for n in before + after):
                borrow = min(width[n.id] / 2 for n in [node, *before, *after])
                room = min(step - 18 + 2 * borrow, 2 * (x - MARGIN), 2 * (MARGIN + inner - x))
            ny = below
            if node.is_op:
                for group in model.groups_of(node.id):
                    if group.kind in ("one_of", "each_of"):
                        words = "one of" if group.kind == "one_of" else "each of"
                        text = f"{words} {len(group.members)}"
                        g.text(x, ny, text, size=small, fill=c.muted, anchor="middle", italic=True)
                        ny += 15
                for spans in _wrap_spans(_change_spans(model, node, theme), room, small):
                    g.text(x, ny, spans, size=small, fill=c.ink, family="mono", anchor="middle")
                    ny += 15
                stated = _stated_change(node) if node.dims is None else ""
                if stated:  # the spec states the change, but the input is not known
                    for line in wrap(stated, room, small, "mono"):
                        g.text(x, ny, line, size=small, fill=c.ink, family="mono", anchor="middle")
                        ny += 15
                notes = list(node.spec.notes)
                if not full:
                    notes = [n for n in notes if "not additive" in n]
                elif stated:
                    notes.insert(0, "input dimensions not listed")
                elif node.dims is None:
                    notes.insert(0, "change of dimensions not described")
                for note in notes:
                    ny = note_paragraph(
                        g, x, ny, note, room, size=small, fill=c.muted, anchor="middle"
                    )
                    ny += 3  # a small gap keeps two notes apart
            elif full and node.dims is None:
                ny = paragraph(
                    g,
                    x,
                    ny,
                    "dimensions not listed",
                    room,
                    size=small,
                    fill=c.muted,
                    anchor="middle",
                )
            if sides[node.id]:
                several = len(sides[node.id]) > 1
                joined = ", ".join(
                    _side_words(side, k) if several else side.short
                    for k, side in enumerate(sides[node.id])
                )
                ny = paragraph(
                    g,
                    x,
                    ny,
                    f"with {joined}",
                    room,
                    size=small,
                    fill=c.muted,
                    anchor="middle",
                    italic=True,
                )
            bottom = max(bottom, ny)
        return bottom

    @staticmethod
    def _side_pitch(sides: list[NodeView], full: bool) -> float:
        """Distance between two side inputs: 24 px, and room for a size printed beside one."""
        if not full:
            return 24.0
        sizes = [d.size_text for side in sides for d in side.dims or ()]
        wide = max((text_width(t, SIZE["small"], "mono") for t in sizes), default=0.0)
        return 24.0 + wide + 4.0

    def _subline(self, node: NodeView, room: float) -> list[str]:
        """Mono lines under the label: the bound file, the code or the format.

        A name that does not fit one line wraps to at most three. It is cut only after that.
        """
        spec = node.spec
        small = SIZE["small"]
        if node.bound is not None:
            text = f"{node.bound.format} {node.bound.name}"
        elif spec.code is not None:
            name = (spec.code.path or "").rstrip("/").rsplit("/", 1)[-1]
            both = " · ".join(p for p in (spec.code.language, name) if p)
            text = both if (text_width(both, small, "mono") <= room or not name) else name
        else:
            text = str(getattr(spec, "format", None) or getattr(spec, "system", None) or "")
        return wrap(text, room, small, "mono", max_lines=3)

    def _pill(
        self,
        scene: Scene,
        theme: Theme,
        node: NodeView,
        x: float,
        lane_y: dict[str, float],
        band_top: float,
        band_bottom: float,
        size_text: SizeText,
        *,
        side: bool,
        inspect: bool,
        header_y: float | None = None,
        tag: str | None = None,
    ) -> None:
        """Draw a data node as a capsule over the lanes it carries, with one dot per lane.

        ``tag`` is a short mark above a side input. The text under the lanes repeats it.
        """
        c = theme.colors
        g = scene.group(node=node.id, role="node", title=node.label)
        dims = [d for d in node.dims or () if d.name in lane_y]
        if node.dims is None:
            top, bottom = band_top, band_bottom
        elif dims:
            ys = [lane_y[d.name] for d in dims]
            top, bottom = min(ys), max(ys)
        else:
            top = bottom = (band_top + band_bottom) / 2
        half = PILL - 2 if side else PILL
        unknown = node.dims is None or (inspect and any(d.size is None for d in dims))
        if header_y is not None and top - 13 > header_y + 4:
            g.line(x, header_y + 2, x, top - 13, stroke=c.hair, sw=1)
        if tag:
            g.text(x, top - 17, tag, size=SIZE["small"], fill=c.muted, weight=600, anchor="middle")
        g.rect(
            x - half,
            top - 12,
            2 * half,
            bottom - top + 24,
            fill=c.card,
            stroke=c.muted if side else c.ink,
            sw=1 if side else 1.4,
            rx=half,
            dash="4 3" if unknown else None,
        )
        if node.dims is None:
            g.text(
                x,
                (top + bottom) / 2 + 4,
                "?",
                size=SIZE["small"],
                fill=c.muted,
                weight=600,
                anchor="middle",
            )
        for dim in dims:
            g.circle(x, lane_y[dim.name], 4.2 if not side else 3.4, fill=dim_color(theme, dim))
            if side:
                size_text(dim.name, x - half - 3, dim, "end")
            else:
                size_text(dim.name, x + half + 4, dim, "start")

    def _op(
        self,
        scene: Scene,
        marks: Canvas,
        model: SemanticModel,
        theme: Theme,
        node: NodeView,
        x: float,
        circle_y: float,
        lane_y: dict[str, float],
        band_top: float,
        band_bottom: float,
        size_text: SizeText,
        has_side: bool,
    ) -> None:
        """Draw an operation: its symbol above the lanes and a stem through the lanes it touches."""
        c = theme.colors
        g = scene.group(node=node.id, role="node", title=node.label)
        touched = [ch for ch in node.changed() if ch.name in lane_y]
        unknown = node.dims is None
        if unknown:
            stem_bottom = band_bottom + 8
        elif touched:
            stem_bottom = max(lane_y[ch.name] for ch in touched)
        else:
            stem_bottom = band_top - 10
        g.line(
            x, circle_y + 14, x, stem_bottom, stroke=c.ink, sw=1.5, dash="4 3" if unknown else None
        )
        boxed = [gr for gr in model.groups_of(node.id) if gr.kind in ("one_of", "each_of")]
        if boxed:
            dashed = boxed[0].kind == "one_of"
            box_half = symbol_mark(node.symbol).half + BOX_PAD
            g.rect(
                x - box_half,
                circle_y - 19,
                2 * box_half,
                38,
                stroke=c.muted if dashed else c.edge,
                sw=1,
                rx=6,
                dash="5 4" if dashed else None,
            )
        op_symbol(g, x, circle_y, node.symbol, theme, dashed=unknown)
        for change in touched:
            ly = lane_y[change.name]
            dim = change.after or change.before
            color = dim_color(theme, dim) if dim else c.ink
            if change.ends:
                g.line(x - STEM_GAP, ly - 6, x - STEM_GAP, ly + 6, stroke=c.ink, sw=2)
            elif change.kind in ("introduce", "renamed") or change.starts:
                g.circle(x, ly, 4.5, fill=color, stroke=c.card, sw=1)
                if change.after is not None:
                    size_text(change.name, x + 8, change.after, "start")
            elif change.kind == "target":
                g.circle(x, ly, 4.5, fill=color, stroke=c.card, sw=1)
            else:  # keep or select: the lane continues with another size
                g.circle(x, ly, 4.5, fill=c.card, stroke=color, sw=1.6)
                if change.after is not None:
                    size_text(change.name, x + 8, change.after, "start")
        contracted = [ch for ch in touched if ch.kind == "contract" and ch.into in lane_y]
        for change in contracted:
            y1, y2 = lane_y[change.name], lane_y[change.into or ""]
            if abs(y2 - y1) > 12:
                direction = 1 if y2 > y1 else -1
                g.arrow_head(x, y2 - direction * 5, direction * 1.5708, fill=c.ink, size=6)

    # ------------------------------------------------------------------ panels

    def _panels(
        self,
        scene: Scene,
        model: SemanticModel,
        theme: Theme,
        leftovers: list[NodeView],
        y: float,
        inner: float,
        full: bool,
    ) -> float:
        c = theme.colors
        small = SIZE["small"]
        one_of = [g for g in model.groups if g.kind == "one_of"]
        listed: set[str] = set()
        if one_of or leftovers:
            scene.line(MARGIN, y, MARGIN + inner, y, stroke=c.hair, sw=1)
            y += 22
        columns = 1 if inner < 640 else 2 if inner < 1100 else 3
        col_w = (inner - (columns - 1) * 24) / columns
        for group in one_of:
            heading = f"one of · {group.title}"
            if group.sublabel:
                heading += f" · {group.sublabel}"
            y = (
                paragraph(
                    scene, MARGIN, y, heading, inner, size=SIZE["heading"], fill=c.ink, weight=600
                )
                + 6
            )
            members = [model.node(i) for i in group.members]
            row_bottom = y
            for i, node in enumerate(members):
                col = i % columns
                if col == 0 and i:
                    y = row_bottom + 10
                x = MARGIN + col * (col_w + 24)
                g = scene.group(node=node.id, role="node", title=node.label)
                cy = y + 12
                if node.is_op:
                    mark = symbol_mark(node.symbol)
                    sx = x + 6 + mark.half
                    op_symbol(g, sx, cy, node.symbol, theme)
                    tx = sx + max(20.0, mark.half + 6)
                    if not label_beside(mark, col_w):  # the label goes below a wide pill
                        tx, cy = x + 6, cy + mark.r + 16
                elif node.is_external:
                    external_box(g, Box(x + 6, cy - 11, 28, 22), theme)
                    tx = x + 42
                else:
                    g.rect(x + 8, cy - 11, 24, 22, fill=c.card, stroke=c.edge, sw=1, rx=2)
                    tx = x + 42
                drawn_tag = "  (drawn)" if node.id == group.default else ""
                if node.is_external:
                    system = getattr(node.spec, "system", None)
                    drawn_tag += f"  ·  external{' · ' + system if system else ''}"
                ty = paragraph(
                    g,
                    tx,
                    cy - 2,
                    node.label + drawn_tag,
                    col_w - (tx - x),
                    size=SIZE["label"],
                    fill=c.ink,
                    weight=600,
                    max_lines=2,
                )
                for spans in _wrap_spans(
                    _change_spans(model, node, theme), col_w - (tx - x), small
                ):
                    g.text(tx, ty, spans, size=small, fill=c.ink, family="mono")
                    ty += 15
                notes = (
                    node.spec.notes if full else [n for n in node.spec.notes if "not additive" in n]
                )
                for note in notes[:2]:
                    ty = note_paragraph(
                        g, tx, ty, note, col_w - (tx - x), size=small, fill=c.muted, max_lines=2
                    )
                rows = formula_rows(
                    node.spec if full else None,
                    col_w - (tx - x),
                    size=FORMULA,
                    italic=True,
                    words_size=small,
                    max_lines=2,
                )
                if rows and rows[0].has_math:  # tall notation keeps clear of the line above
                    ty += rows[0].ascent - small * 0.72
                ty = draw_lines(g, rows, tx, ty, pitch=small * 1.35, fill=c.ink)
                row_bottom = max(row_bottom, ty)
                listed.add(node.id)
            y = row_bottom + 12
        rest = [n for n in leftovers if n.id not in listed]
        if rest:
            y = (
                paragraph(
                    scene,
                    MARGIN,
                    y,
                    "Not on a lane strip",
                    inner,
                    size=SIZE["heading"],
                    fill=c.ink,
                    weight=600,
                )
                + 4
            )
            for node in rest:
                g = scene.group(node=node.id, role="node", title=node.label)
                names = ", ".join(node.dim_names) or "dimensions not listed"
                y = paragraph(
                    g, MARGIN, y, f"{node.label}  ({names})", inner, size=small, fill=c.muted
                )
            y += 8
        if model.inspecting and model.checks:
            scene.line(MARGIN, y, MARGIN + inner, y, stroke=c.hair, sw=1)
            y += 22
            scene.text(MARGIN, y, "Checks", size=SIZE["heading"], fill=c.ink, weight=600)
            y += 20
            start, row_bottom = y, y
            per_col = -(-len(model.checks) // columns)
            for i, check in enumerate(model.checks):
                col, row = divmod(i, per_col)
                if row == 0:
                    y = start
                x = MARGIN + col * (col_w + 24)
                status_mark(scene, x + 8, y - 4, check.status, theme, r=7)
                where = f"  ·  {check.node}" if check.node else ""
                y = (
                    paragraph(
                        scene,
                        x + 24,
                        y,
                        check.label + where,
                        col_w - 24,
                        size=small,
                        fill=c.ink,
                        max_lines=3,
                    )
                    + 5
                )
                row_bottom = max(row_bottom, y)
            y = row_bottom + 6
        if full and model.spec.notation:
            scene.line(MARGIN, y, MARGIN + inner, y, stroke=c.hair, sw=1)
            y += 22
            scene.text(MARGIN, y, "Notation", size=SIZE["heading"], fill=c.ink, weight=600)
            y += 20
            for line in model.spec.notation:
                y = paragraph(
                    scene,
                    MARGIN,
                    y,
                    line,
                    inner,
                    size=12.5,
                    fill=c.ink,
                    family="serif",
                    italic=True,
                )
            y += 6
        return y

    def _lane_label(self, dim: Dim) -> str:
        """``c city``: the index letter of the text view, then the name.

        A name of one letter that is its own index letter is printed once.
        """
        letter = self._letters.get(dim.name, "")
        return dim.name if not letter or letter == dim.name else f"{letter} {dim.name}"

    def _legend(
        self, scene: Scene, model: SemanticModel, theme: Theme, y: float, inner: float, full: bool
    ) -> float:
        c = theme.colors
        small = SIZE["small"]
        scene.line(MARGIN, y, MARGIN + inner, y, stroke=c.hair, sw=1)
        y += 22
        g = scene.group(role="legend")
        ends, starts = _change_words(model, ending=True), _change_words(model, ending=False)
        items = [
            *([("cap", f"lane ends: {ends}")] if ends else []),
            *([("dot", f"lane starts: {starts}")] if starts else []),
            ("pill", "data node, one dot per dimension"),
        ]
        if any(n.dims is None for n in model.nodes):  # a dash outlines what is not known
            items += [
                ("unknown", "dashed outline: dimensions not known"),
                ("gap", "dimensions not known between columns"),
            ]
        x = MARGIN
        for kind, text in items:
            w = 34 + text_width(text, small) + 18
            if x > MARGIN and x + w > MARGIN + inner:
                x, y = MARGIN, y + small + 9
            if kind == "cap":
                g.line(x, y - 4, x + 16, y - 4, stroke=c.muted, sw=3)
                g.line(x + 18, y - 10, x + 18, y + 2, stroke=c.ink, sw=2)
            elif kind == "dot":
                g.circle(x + 5, y - 4, 4.5, fill=c.muted)
                g.line(x + 9, y - 4, x + 24, y - 4, stroke=c.muted, sw=3)
            elif kind == "unknown":
                g.rect(x + 3, y - 12, 14, 16, fill=c.card, stroke=c.ink, sw=1.4, rx=7, dash="4 3")
            elif kind == "gap":
                g.line(x, y - 4, x + 24, y - 4, stroke=c.edge, sw=1.25, dash="1 4")
            else:
                g.rect(x + 3, y - 12, 14, 16, fill=c.card, stroke=c.ink, sw=1.4, rx=7)
                g.circle(x + 10, y - 4, 3.2, fill=c.muted)
            g.text(x + 30, y, text, size=small, fill=c.muted)
            x += w
        y += small + 9
        marks = ["op"]
        if any(n.is_external for n in model.nodes):
            marks.append("external")
        if any(gr.kind == "one_of" for gr in model.groups):
            marks.append("one_of")
        if any(gr.kind == "each_of" for gr in model.groups):
            marks.append("each_of")
        if model.inspecting:
            marks.append("status")
        # the lane label names each dimension, and a letter beside the dash would read as
        # a symbol of the spec: the role legend shows the dash and the word only
        return legend(scene, MARGIN, y, model.dims, theme, inner, marks=marks, initials=False)
