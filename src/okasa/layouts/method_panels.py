"""Method panels: one card per stage, to explain what a scientific code does.

Each panel shows the data of its stage as glyphs, one line per operation and the
dimensions that enter, change and leave. Arrows link the panels. Every arrow has
its own route and its own lane.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from itertools import pairwise
from typing import TYPE_CHECKING, Any

from okasa.layouts import Layout, register
from okasa.scene.notation import draw_lines, formula_rows, note_paragraph, report, symbol_mark
from okasa.scene.parts import (
    ICON_SIZE,
    SIZE,
    dependency_edge,
    dim_chips,
    dim_ink,
    external_box,
    footer,
    group_frame,
    header_icon,
    icon_room,
    legend,
    node_icon,
    op_symbol,
    op_symbol_width,
    or_separator,
    paragraph,
    snap_icons,
    status_mark,
    title_block,
)
from okasa.scene.primitives import Box, Canvas, Group, Scene, Span
from okasa.scene.text import ellipsize, text_width, wrap
from okasa.scene.wires import WIRE_RADIUS
from okasa.semantics.model import Dim, EdgeView, GroupView, NodeView, SemanticModel
from okasa.semantics.stages import OpChange, StageSource, StageSummary, summarize_stage
from okasa.semantics.stepwords import OVERLAP_TAIL
from okasa.themes import Theme

if TYPE_CHECKING:
    from okasa.icons import Icon

MARGIN = 32.0
GUTTER = 64.0  # least width between two columns
PAD = 14.0  # inside a card
GLYPH_W, GLYPH_H = 64.0, 48.0
FRAME_PAD = 8.0
LANE_X = 12.0  # distance between two vertical lanes
STACK_GAP = 30.0  # between two cards of one column
BAND = 4  # nodes of a "Step" panel when no stages are declared
NATURAL_PANEL = {1: 560.0, 2: 460.0, 3: 360.0, 4: 280.0}
MIN_PANEL = 240.0
MIN_TOTAL = 720.0
OP_R = 12.0
#: The symbol column holds marks up to this width. A wider pill puts its label below it.
SYMBOL_COLUMN = 64.0
HERE = "from here"
LINE = 18.0  # height of one line of a foot, for counting
LONG_FOOT = 8  # lines of a foot beyond which the sources share one wrapped line
FOOT_MAX = 4  # operations and outputs that a foot lists before "+n more"
CHIP_MAX = 22  # a dimension name is cut only beyond this many characters
NO_STAGES = "No stages are declared. Panels follow the order of the flow."


# ---------------------------------------------------------------------------- panels


@dataclass
class _Panel:
    index: int
    title: str
    sublabel: str | None
    tag: str
    nodes: list[NodeView]
    stage: str = ""
    summary: StageSummary = field(default_factory=StageSummary)
    row: int = 0
    col: int = 0
    level: int = 0  # 0 on top of its column, 1 below another card
    stacked: bool = False

    @property
    def id(self) -> str:
        return f"panel-{self.index + 1}"

    @property
    def top_free(self) -> bool:
        return self.level == 0

    @property
    def bottom_free(self) -> bool:
        return not self.stacked or self.level == 1


def _bands(model: SemanticModel) -> list[list[NodeView]]:
    """Cut the flow into bands of about four nodes, at rank boundaries when possible."""
    ordered = sorted(model.nodes, key=lambda n: n.rank)
    bands: list[list[NodeView]] = []
    for node in ordered:
        if bands and (
            len(bands[-1]) >= 2 * BAND
            or (len(bands[-1]) >= BAND and bands[-1][-1].rank != node.rank)
        ):
            bands.append([])
        if not bands:
            bands.append([])
        bands[-1].append(node)
    return bands


def _make_panels(model: SemanticModel) -> tuple[list[_Panel], bool]:
    """Return the panels in reading order and whether the flow declares no stages."""
    stages = [g for g in model.groups if g.kind == "stage"]
    panels: list[_Panel] = []
    fallback = not stages
    if fallback:
        for i, band in enumerate(_bands(model)):
            panels.append(_Panel(i, f"Step {i + 1}", None, str(i + 1), band))
    else:
        placed: set[str] = set()
        for group in stages:
            nodes = [n for n in model.nodes if n.id in group.members and n.id not in placed]
            if not nodes:
                continue
            placed.update(n.id for n in nodes)
            panels.append(
                _Panel(
                    len(panels),
                    group.title,
                    group.sublabel,
                    group.tag or str(len(panels) + 1),
                    nodes,
                    stage=group.id,
                )
            )
        rest = [n for n in model.nodes if n.id not in placed]
        if rest:
            panels.append(_Panel(len(panels), "Other", None, str(len(panels) + 1), rest))
    for panel in panels:
        panel.summary = summarize_stage(model, [n.id for n in panel.nodes])
    return panels, fallback


def _frame_of(model: SemanticModel, node: NodeView, ids: set[str]) -> GroupView | None:
    """The ``one_of`` or ``each_of`` group that draws ``node`` as an alternative here."""
    return next(
        (
            gr
            for gr in model.groups_of(node.id)
            if gr.kind in ("one_of", "each_of") and sum(1 for m in gr.members if m in ids) >= 2
        ),
        None,
    )


def _branch_ops(model: SemanticModel, panel: _Panel) -> dict[str, NodeView]:
    """Operations that produce one member of a data alternative: they are drawn in its branch."""
    ids = {n.id for n in panel.nodes}
    out: dict[str, NodeView] = {}
    for node in panel.nodes:
        if not node.is_data or _frame_of(model, node, ids) is None:
            continue
        for op in panel.nodes:
            if not op.is_op or op.id in {o.id for o in out.values()}:
                continue
            targets = {e.target for e in model.edges if e.kind == "data" and e.source == op.id}
            if targets == {node.id} and _frame_of(model, op, ids) is None:
                out.setdefault(node.id, op)
    return out


# ---------------------------------------------------------------------------- links


@dataclass
class _Link:
    src: int
    dst: int
    edges: list[EdgeView]
    labels: list[str]
    kind: str = ""  # "stack" (inside one column) or "route"
    exit: str = ""  # side of the source card: top, bottom, left, right
    entry: str = ""
    c1: int = 0  # first channel (horizontal band between two rows)
    c2: int = 0  # last channel
    g_exit: int = -1  # gutter (vertical band) of a side exit
    g_mid: int = -1  # gutter that joins two channels
    g_entry: int = -1
    lines: list[str] = field(default_factory=list)  # wrapped label
    pts: list[tuple[float, float]] = field(default_factory=list)
    run: tuple[float, float, float] | None = None  # x from, x to, y of the label run
    label_x: float = 0.0

    @property
    def control_only(self) -> bool:
        return all(e.kind != "data" for e in self.edges)


def _links(model: SemanticModel, panels: list[_Panel]) -> list[_Link]:
    where = {n.id: p.index for p in panels for n in p.nodes}
    found: dict[tuple[int, int], _Link] = {}
    for edge in model.edges:
        a, b = where.get(edge.source), where.get(edge.target)
        if a is None or b is None or a == b:
            continue
        link = found.setdefault((a, b), _Link(a, b, [], []))
        link.edges.append(edge)
        if edge.kind != "data":
            continue
        source, target = model.node(edge.source), model.node(edge.target)
        carried = source if not source.is_op else target if not target.is_op else None
        if carried is not None and carried.short not in link.labels:
            link.labels.append(carried.short)
    return [found[k] for k in sorted(found)]


def _arrange(
    panels: list[_Panel], heights: dict[int, float], columns: int
) -> list[list[list[_Panel]]]:
    """Group panels into rows of columns. A column holds one card or two stacked cards.

    Two consecutive cards share a column when together they are no taller than
    the tallest card of the cards that the row would hold. Reading order stays
    left to right, and top to bottom inside a column.
    """
    rows: list[list[list[_Panel]]] = []
    i = 0
    while i < len(panels):
        ref = max(heights[p.index] for p in panels[i : i + columns])
        cols: list[list[_Panel]] = []
        while i < len(panels) and len(cols) < columns:
            p = panels[i]
            nxt = panels[i + 1] if i + 1 < len(panels) else None
            if (
                columns > 1
                and nxt is not None
                and heights[p.index] + STACK_GAP + heights[nxt.index] <= ref
            ):
                cols.append([p, nxt])
                i += 2
            else:
                cols.append([p])
                i += 1
        rows.append(cols)
    for r, cols in enumerate(rows):
        for c, column in enumerate(cols):
            for level, p in enumerate(column):
                p.row, p.col, p.level, p.stacked = r, c, level, len(column) > 1
    return rows


def _specs(links: list[_Link], panels: list[_Panel], columns: int) -> None:
    """Choose, for each link, the sides it uses and the channels and gutters it runs in."""
    for link in links:
        p, q = panels[link.src], panels[link.dst]
        if p.row == q.row and p.col == q.col:
            link.kind = "stack"
            down = p.level < q.level
            link.exit, link.entry = ("bottom", "top") if down else ("top", "bottom")
            continue
        link.kind = "route"
        right = q.col >= p.col
        if q.row > p.row:
            link.c1, link.c2 = p.row + 1, q.row
            free_p, free_q = p.bottom_free, q.top_free
            ex, en = "bottom", "top"
        elif q.row < p.row:
            link.c1, link.c2 = p.row, q.row + 1
            free_p, free_q = p.top_free, q.bottom_free
            ex, en = "top", "bottom"
        else:
            link.c1 = link.c2 = p.row
            free_p, free_q = p.top_free, q.top_free
            ex, en = "top", "top"
        if free_p:
            link.exit = ex
        else:
            link.exit = "right" if right else "left"
            link.g_exit = p.col + 1 if right else p.col
        if free_q:
            link.entry = en
        else:
            link.entry = "left" if right else "right"
            link.g_entry = q.col if right else q.col + 1
        if link.c1 != link.c2:
            link.g_mid = min(q.col + 1, columns)


def _lane_counts(links: list[_Link], columns: int) -> list[int]:
    counts = [0] * (columns + 1)
    for link in links:
        used = {g for g in (link.g_exit, link.g_mid, link.g_entry) if g >= 0}
        for g in used:
            counts[g] += 1
    return counts


def _gutter_widths(counts: list[int]) -> list[float]:
    last = len(counts) - 1
    out: list[float] = []
    for g, n in enumerate(counts):
        need = LANE_X * (n - 1) + 28.0 if n else 0.0
        out.append(need if g in (0, last) else max(GUTTER, need))
    return out


def _rounded(points: list[tuple[float, float]], head: float, radius: float = WIRE_RADIUS) -> str:
    """Return the path of a polyline with rounded corners. It stops short of the last point."""
    pts = [points[0]]
    for p in points[1:]:
        if math.hypot(p[0] - pts[-1][0], p[1] - pts[-1][1]) > 0.01:
            pts.append(p)
    ax, ay = pts[-2]
    bx, by = pts[-1]
    d = math.hypot(bx - ax, by - ay) or 1.0
    pts[-1] = (bx - (bx - ax) / d * head * 0.8, by - (by - ay) / d * head * 0.8)
    out = [f"M{pts[0][0]:.2f},{pts[0][1]:.2f}"]
    for i in range(1, len(pts) - 1):
        a, b, n = pts[i - 1], pts[i], pts[i + 1]
        d1, d2 = math.hypot(b[0] - a[0], b[1] - a[1]), math.hypot(n[0] - b[0], n[1] - b[1])
        r = min(radius, d1 / 2, d2 / 2)
        cross = (b[0] - a[0]) * (n[1] - b[1]) - (b[1] - a[1]) * (n[0] - b[0])
        if r < 0.5 or abs(cross) < 1e-6:
            out.append(f"L{b[0]:.2f},{b[1]:.2f}")
            continue
        p_in = (b[0] - (b[0] - a[0]) * r / d1, b[1] - (b[1] - a[1]) * r / d1)
        p_out = (b[0] + (n[0] - b[0]) * r / d2, b[1] + (n[1] - b[1]) * r / d2)
        out.append(
            f"L{p_in[0]:.2f},{p_in[1]:.2f} Q{b[0]:.2f},{b[1]:.2f} {p_out[0]:.2f},{p_out[1]:.2f}"
        )
    out.append(f"L{pts[-1][0]:.2f},{pts[-1][1]:.2f}")
    return " ".join(out)


def _simplify(points: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """Drop repeated points and the middle point of three points on one line."""
    out: list[tuple[float, float]] = []
    for p in points:
        if out and abs(p[0] - out[-1][0]) < 0.01 and abs(p[1] - out[-1][1]) < 0.01:
            continue
        out.append(p)
    i = 1
    while i < len(out) - 1:
        a, b, n = out[i - 1], out[i], out[i + 1]
        same_x = abs(a[0] - b[0]) < 0.01 and abs(b[0] - n[0]) < 0.01
        same_y = abs(a[1] - b[1]) < 0.01 and abs(b[1] - n[1]) < 0.01
        if same_x or same_y:
            del out[i]
        else:
            i += 1
    return out


# ---------------------------------------------------------------------------- drawing


@dataclass
class _Ctx:
    model: SemanticModel
    theme: Theme
    full: bool
    sized: bool  # chips print sizes
    sym_w: float  # width of the symbol column of operations
    icons: Callable[[NodeView], Icon | None] | None = None  # None: no pack was chosen


def fit_dims(dims: Sequence[Dim], width: float, sized: bool) -> list[Dim]:
    """Shorten the names that are longer than 22 characters, or wider than ``width``."""
    font = SIZE["small"]
    room = width - (font + 3 + 11) + 0.5
    out: list[Dim] = []
    for dim in dims:
        label = f"{dim.name} {dim.size_text}" if sized else dim.name
        if len(dim.name) > CHIP_MAX or text_width(label, font, "mono", 600) > room:
            tail = text_width(f" {dim.size_text}", font, "mono", 600) if sized else 0.0
            cap = min(room - tail, text_width("x" * CHIP_MAX, font, "mono", 600))
            if len(dim.name) > CHIP_MAX or text_width(label, font, "mono", 600) > room:
                dim = replace(dim, name=ellipsize(dim.name, cap, font, "mono", 600))
        out.append(dim)
    return out


def _chip_width(dim: Dim, sized: bool) -> float:
    font = SIZE["small"]
    label = f"{dim.name} {dim.size_text}" if sized else dim.name
    return font + 3 + text_width(label, font, "mono", 600) + 11


def _chips_width(dims: Sequence[Dim], sized: bool) -> float:
    return sum(_chip_width(d, sized) + 5.0 for d in dims)


def _symbol_width(symbol: str, r: float = OP_R) -> float:
    """Width that a symbol takes in the symbol column. A wider pill puts its label below."""
    return min(op_symbol_width(symbol, r=r), SYMBOL_COLUMN)


def _wrap_spans(spans: list[Span], width: float, size: float) -> list[list[Span]]:
    """Break spans into lines at span borders. A span is never split."""
    lines: list[list[Span]] = [[]]
    used = 0.0
    for span in spans:
        w = text_width(span.text, size, "mono", span.weight or 400)
        if span.text.strip() == "·" and not lines[-1]:
            continue
        if lines[-1] and used + w > width and span.text.strip():
            lines.append([])
            used = 0.0
            if span.text.strip() == "·":
                continue
        if not lines[-1] and not span.text.strip():
            continue
        lines[-1].append(span)
        used += w
    for line in lines:
        while line and line[-1].text.strip() == "·":
            line.pop()
    return [line for line in lines if line]


def _span_width(spans: Sequence[Span], size: float) -> float:
    return sum(text_width(s.text, size, "mono", s.weight or 400) for s in spans)


def _change_spans(ctx: _Ctx, op: OpChange) -> list[Span]:
    """The changes of one operation: ``x, y → gauge · − level · + storm``."""
    c = ctx.theme.colors
    model = ctx.model
    if op.not_derived:
        return [Span("not derived", fill=c.muted, italic=True)]

    def name(text: str) -> Span:
        dim = next((d for d in model.dims if d.name == text), None)
        return Span(text, fill=dim_ink(ctx.theme, dim) if dim else c.ink, weight=600)

    def names(items: Sequence[str]) -> list[Span]:
        spans: list[Span] = []
        for i, text in enumerate(items):
            if i:
                spans.append(Span(", ", fill=c.muted))
            spans.append(name(text))
        return spans

    groups: list[list[Span]] = []
    targets: dict[str, list[str]] = {}
    for before, into in op.moved:
        targets.setdefault(into, []).append(before)
    for into, befores in targets.items():
        end = [name(into)] if into != "1" else [Span("1", fill=c.ink, weight=600)]
        tail = [Span(OVERLAP_TAIL, fill=c.muted)] if op.overlap and into != "1" else []
        groups.append([*names(befores), Span(" → ", fill=c.muted), *end, *tail])
    for sign, items in (("− ", op.removed), ("+ ", op.added)):
        if items:
            groups.append([Span(sign, fill=c.muted), *names(items)])
    for dim, decider in op.by_data:
        groups.append([Span("⊂ ", fill=c.muted), name(dim), Span(f" by {decider}", fill=c.muted)])
    if op.broadcast:
        groups.append([Span("broadcast ", fill=c.muted), *names(op.broadcast)])
    if op.couples:
        groups.append([Span("couples ", fill=c.muted), *names(op.couples)])
    if not groups:
        return [Span("no change", fill=c.muted)]
    out: list[Span] = []
    for i, spans in enumerate(groups):
        if i:
            out.append(Span("  ·  ", fill=c.muted))
        out.extend(spans)
    return out


class _Painter:
    """Draws the inside of cards. It owns no state beyond the context."""

    def __init__(self, ctx: _Ctx) -> None:
        self.ctx = ctx
        self.c = ctx.theme.colors

    # ------------------------------------------------------------ header

    def header(self, g: Canvas, panel: _Panel, x: float, y: float, w: float) -> float:
        c, small = self.c, SIZE["small"]
        tag = ellipsize(panel.tag, 48.0, 12.0, "sans", 700)
        tag_w = max(22.0, text_width(tag, 12.0, "sans", 700) + 12)
        g.rect(x + PAD, y + PAD, tag_w, 22, fill=c.ink, rx=4)
        g.text(
            x + PAD + tag_w / 2,
            y + PAD + 16,
            tag,
            size=12.0,
            fill=c.canvas,
            weight=700,
            anchor="middle",
        )
        tx = x + PAD + tag_w + 9
        room = x + w - PAD - tx
        end = paragraph(
            g,
            tx,
            y + PAD + 16,
            panel.title,
            room,
            size=14.0,
            fill=c.ink,
            weight=600,
            line_height=1.2,
        )
        bottom = max(y + PAD + 22, end - 14.0 * 1.2 + 6)
        if panel.sublabel:  # a sublabel often carries a caveat: it is printed in every detail
            bottom = paragraph(g, tx, bottom + 11, panel.sublabel, room, size=small, fill=c.muted)
            bottom -= small * 1.35 - 3
        bottom += 10
        g.line(x + PAD, bottom, x + w - PAD, bottom, stroke=c.hair, sw=1)
        return bottom + 12

    # ------------------------------------------------------------ operation block

    def op_block(
        self,
        g: Canvas,
        op: NodeView,
        x: float,
        y: float,
        w: float,
        *,
        default: bool = False,
        alone_note: str = "",
    ) -> float:
        """Draw an operation: symbol, label and, in full detail, its text. Return y below."""
        ctx, c, small = self.ctx, self.c, SIZE["small"]
        cy = y + OP_R
        mark = symbol_mark(op.symbol, r=OP_R)
        below = not op.is_external and mark.width > ctx.sym_w  # the label goes below the pill
        if op.is_external:
            external_box(g, Box(x + ctx.sym_w / 2 - 13, cy - 9, 26, 18), ctx.theme)
        else:
            op_symbol(g, x + (mark.half if below else ctx.sym_w / 2), cy, op.symbol, ctx.theme,
                      r=OP_R)  # fmt: skip
        tx = x if below else x + ctx.sym_w + 9
        room = max(w - (tx - x), 60.0)
        top = cy + OP_R + 16 if below else cy + 4
        ty = paragraph(g, tx, top, op.short, room, size=SIZE["label"], fill=c.ink, weight=600)
        end = ty - SIZE["label"] * 1.35 + 6
        if default:
            end = paragraph(g, tx, end + 10, "default", room, size=small, fill=c.muted, italic=True)
            end -= small * 1.35 - 3
        if ctx.full:
            if alone_note:
                end = paragraph(
                    g, tx, end + 10, alone_note, room, size=small, fill=c.muted, italic=True
                )
                end -= small * 1.35 - 3
            text = getattr(op.spec, "op", None)
            if text:
                end = paragraph(g, tx, end + 11, str(text), room, size=small, fill=c.muted)
                end -= small * 1.35 - 3
            notes = getattr(op.spec, "notes", None) or []
            if notes:
                end = note_paragraph(g, tx, end + 12, notes[0], room, size=small, fill=c.muted)
                end -= small * 1.35 - 3
            rows = formula_rows(op.spec, room, words_size=12.5, italic=True)
            if rows:
                first = end + 14 + max(0.0, rows[0].ascent - 12.5 * 0.72)  # tall notation
                end = draw_lines(g, rows, tx, first, pitch=12.5 * 1.35, fill=c.ink)
                end -= 12.5 * 1.35 - 3
        return max(cy + OP_R, end)

    # ------------------------------------------------------------ data

    def _label(self, node: NodeView, width: float) -> list[str]:
        return wrap(node.short, width, SIZE["label"], "sans", 600)

    def _mark(self, node: NodeView) -> bool:
        return self.ctx.model.inspecting and node.bound is not None and not node.is_external

    def _chips_height(self, node: NodeView, width: float) -> float:
        dims = node.dims
        if dims is None:
            return 18.0
        if not dims:
            return 0.0
        fitted = fit_dims(dims, width, self.ctx.sized)
        return _chips_rows(fitted, width, self.ctx.sized) + 2

    def _branch_height(self, op: NodeView, width: float) -> float:
        end = self.op_block(Group(), op, 0.0, 0.0, width - 12)
        return end + 12

    def _icon(self, node: NodeView) -> Icon | None:
        """The icon left of the label of a data cell, or ``None``."""
        return node_icon(self.ctx.icons, node, self.ctx.model.spec)

    def _head(self, node: NodeView, icon: Icon | None) -> float:
        """Height above the label: the glyph, or nothing when an icon replaces the glyph."""
        return 0.0 if icon is not None and not node.is_external else GLYPH_H + 5

    def _cell_height(
        self, node: NodeView, width: float, default: bool, branch: NodeView | None
    ) -> float:
        shift = 14.0 if self._mark(node) else 0.0
        icon = self._icon(node)
        lines = self._label(node, width - 12 - shift - icon_room(icon, self.ctx.theme))
        h = self._head(node, icon) + len(lines) * SIZE["label"] * 1.35
        if default:
            h += 13
        h += self._chips_height(node, width - 12)
        if branch is not None:
            h += self._branch_height(branch, width)
        return h + 6

    def cell(
        self,
        parent: Canvas,
        node: NodeView,
        x: float,
        y: float,
        width: float,
        default: bool,
        branch: NodeView | None = None,
    ) -> None:
        c, small = self.c, SIZE["small"]
        cx = x + 6
        inner = width - 12
        icon = self._icon(node)
        head = self._head(node, icon)
        if branch is not None:
            bg = parent.group(node=branch.id, role="node", title=branch.label)
            end = self.op_block(bg, branch, cx, y, inner)
            mx = cx + GLYPH_W / 2 if head else cx + ICON_SIZE / 2  # into the glyph, or the icon
            bg.line(mx, end + 2, mx, end + 9, stroke=c.edge, sw=1.5)
            bg.arrow_head(mx, end + 11, math.pi / 2, fill=c.edge, size=7.0)
            y += self._branch_height(branch, width)
        g = parent.group(node=node.id, role="node", title=node.label)
        if node.is_external:
            external_box(g, Box(cx, y, GLYPH_W, GLYPH_H), self.ctx.theme)
            g.text(
                cx + GLYPH_W / 2,
                y + GLYPH_H / 2 + 4,
                "external",
                size=small,
                fill=c.muted,
                anchor="middle",
            )
        elif head:
            g.glyph(node.glyph or "tensor", cx, y, GLYPH_W, GLYPH_H, dims=node.dims)
        shift = 14.0 if self._mark(node) else 0.0
        base = y + head + 12
        if shift:
            status_mark(g, cx + 6, base - 4, node.status or "unknown", self.ctx.theme, r=6)
        lead = header_icon(g, icon, cx + shift, base, self.ctx.theme)
        for line in self._label(node, inner - shift - icon_room(icon, self.ctx.theme)):
            g.text(cx + shift + lead, base, line, size=SIZE["label"], fill=c.ink, weight=600)
            base += SIZE["label"] * 1.35
        base -= 4
        if default:
            g.text(cx, base, "default", size=small, fill=c.muted, italic=True)
            base += 13
        if node.dims is None:
            g.text(cx, base + 10, "?", size=small, fill=c.muted, family="mono", weight=600)
        elif node.dims:
            dim_chips(
                g,
                cx,
                base + 11,
                fit_dims(node.dims, inner, self.ctx.sized),
                self.ctx.theme,
                inner,
                size=self.ctx.sized,
            )

    def _cell_width(self, data: list[NodeView], room: float) -> float:
        """Width of a data cell: 150 px at most, wide enough for the widest chip."""
        need = 0.0
        cap = "x" * CHIP_MAX
        for node in data:
            for dim in node.dims or ():
                short = dim if len(dim.name) <= CHIP_MAX else replace(dim, name=cap)
                need = max(need, _chip_width(short, self.ctx.sized) + 12)
        per_row = max(1, min(len(data), int(room // 108)))
        base = min(room / per_row, 150.0)
        return min(max(base, need), room)

    def data(
        self,
        g: Canvas,
        panel: _Panel,
        x: float,
        y: float,
        w: float,
        branches: dict[str, NodeView],
        claimed: set[str],
    ) -> float:
        """Lay out the data nodes in rows that wrap. Return the y below them."""
        model = self.ctx.model
        data = [n for n in panel.nodes if not n.is_op and n.id not in claimed]
        if not data:
            return y
        room = w - 2 * PAD
        cell_w = self._cell_width(data, room)
        ids = {n.id for n in data}
        defaults = {
            n.id
            for n in data
            for gr in model.groups_of(n.id, "one_of")
            if gr.declared_default == n.id and len(gr.members) > 1
        }
        units: list[tuple[GroupView | None, list[NodeView]]] = []
        done: set[str] = set()
        for node in data:
            if node.id in done:
                continue
            frame = _frame_of(model, node, ids)
            if frame is None:
                units.append((None, [node]))
                done.add(node.id)
                continue
            members = [n for n in data if n.id in frame.members and n.id not in done]
            units.append((frame, members))
            done.update(m.id for m in members)

        cx, row_top, row_h = 0.0, y, 0.0
        left = x + PAD
        for frame, members in units:
            if frame is None:
                node = members[0]
                h = self._cell_height(node, cell_w, node.id in defaults, None)
                if cx > 0 and cx + cell_w > room + 0.5:
                    row_top, cx, row_h = row_top + row_h + 6, 0.0, 0.0
                self.cell(g, node, left + cx, row_top, cell_w, node.id in defaults)
                cx += cell_w
                row_h = max(row_h, h)
                continue
            if cx > 0:
                row_top, cx, row_h = row_top + row_h + 6, 0.0, 0.0
            inner_room = room - 2 * FRAME_PAD
            across = max(1, min(len(members), int(inner_room // cell_w)))
            fcell = cell_w
            if any(m.id in branches for m in members):
                across, fcell = 1, inner_room  # a branch with its operation gets the full width
            sub = [members[i : i + across] for i in range(0, len(members), across)]
            heights = [
                max(self._cell_height(m, fcell, m.id in defaults, branches.get(m.id)) for m in line)
                for line in sub
            ]
            fw = across * fcell + 2 * FRAME_PAD
            head = self.frame_head(g, frame, left, row_top, fw)
            fh = head + sum(heights) + FRAME_PAD
            group_frame(
                g,
                Box(left, row_top, fw, fh),
                frame.kind,
                self.ctx.theme,
                label=self._frame_label(frame, fw),
            )
            yy = row_top + head
            for r, line in enumerate(sub):
                for k, node in enumerate(line):
                    self.cell(
                        g, node, left + FRAME_PAD + k * fcell, yy, fcell,
                        node.id in defaults, branches.get(node.id),
                    )  # fmt: skip
                    if frame.kind == "one_of" and k:
                        or_separator(
                            g,
                            left + FRAME_PAD + k * fcell,
                            yy,
                            yy + heights[r] - 6,
                            self.ctx.theme,
                        )
                if frame.kind == "one_of" and r:
                    or_separator(
                        g, yy - 3, left + FRAME_PAD, left + FRAME_PAD + across * fcell,
                        self.ctx.theme, horizontal=True,
                    )  # fmt: skip
                yy += heights[r]
            row_top, cx, row_h = row_top + fh + 6, 0.0, 0.0
        return row_top + row_h + 4

    def _frame_label(self, frame: GroupView, width: float) -> str:
        words = "one of · " if frame.kind == "one_of" else "each of · "
        room = width - 20 - text_width(words, SIZE["small"])
        return ellipsize(frame.title, room, SIZE["small"])

    def frame_head(self, g: Canvas, frame: GroupView, x: float, y: float, w: float) -> float:
        """Print the sublabel of a frame under its tag. Return the height of the head."""
        small = SIZE["small"]
        if not frame.sublabel:
            return 24.0
        lines = wrap(frame.sublabel, w - 20, small)
        base = y + 31
        for line in lines:
            g.text(x + 10, base, line, size=small, fill=self.c.muted)
            base += small * 1.35
        return 24.0 + 14.0 + (len(lines) - 1) * small * 1.35

    # ------------------------------------------------------------ operations

    def operations(
        self,
        g: Canvas,
        panel: _Panel,
        x: float,
        y: float,
        w: float,
        branches: dict[str, NodeView],
        claimed: set[str],
    ) -> float:
        ctx, c = self.ctx, self.c
        model = ctx.model
        inside = {b.id for b in branches.values()}
        ops = [n for n in panel.nodes if (n.is_op or n.id in claimed) and n.id not in inside]
        if not ops:
            return y
        if any(not n.is_op for n in panel.nodes if n.id not in claimed) or inside:
            g.line(x + PAD, y - 4, x + w - PAD, y - 4, stroke=c.hair, sw=1)
            y += 8
        ids = {n.id for n in ops}
        done: set[str] = set()
        for op in ops:
            if op.id in done:
                continue
            frame = _frame_of(model, op, ids)
            if frame is None:
                done.add(op.id)
                note = ""
                if ctx.full:
                    others = [
                        gr for gr in model.groups_of(op.id) if gr.kind in ("one_of", "each_of")
                    ]
                    if others:
                        word = "one of" if others[0].kind == "one_of" else "each of"
                        note = f"{word} {len(others[0].members)}"
                og = g.group(node=op.id, role="node", title=op.label)
                end = self.op_block(og, op, x + PAD, y, w - 2 * PAD, alone_note=note)
                y = end + 10
                continue
            members = [n for n in ops if n.id in frame.members and n.id not in done]
            done.update(m.id for m in members)
            y = self._op_frame(g, frame, members, x, y, w) + 8
        return y

    def _op_frame(
        self, g: Canvas, frame: GroupView, members: list[NodeView], x: float, y: float, w: float
    ) -> float:
        """Draw operation alternatives in one frame, with "or" between them."""
        ctx = self.ctx
        left = x + PAD
        fw = w - 2 * PAD
        inner = fw - 2 * FRAME_PAD

        def blocks(canvas: Canvas, top: float, bars: bool) -> float:
            yy = top
            for k, op in enumerate(members):
                if k:
                    yy += 10
                if k and bars:
                    or_separator(
                        canvas, yy - 5, left + FRAME_PAD, left + fw - FRAME_PAD, ctx.theme,
                        horizontal=True,
                    )  # fmt: skip
                og = canvas.group(node=op.id, role="node", title=op.label)
                default = frame.kind == "one_of" and frame.declared_default == op.id
                yy = self.op_block(og, op, left + FRAME_PAD, yy, inner, default=default) + 8
            return yy

        head = self.frame_head(g, frame, left, y, fw)
        fh = blocks(Group(), 0.0, False) + head + FRAME_PAD - 8
        group_frame(
            g, Box(left, y, fw, fh), frame.kind, ctx.theme, label=self._frame_label(frame, fw)
        )
        blocks(g, y + head, frame.kind == "one_of")
        return y + fh

    # ------------------------------------------------------------ foot

    def foot(self, g: Canvas, panel: _Panel, x: float, y: float, w: float) -> float:
        """Draw what enters, what each operation changes and what leaves. Return y below."""
        c, small = self.c, SIZE["small"]
        summary = panel.summary
        g.line(x + PAD, y, x + w - PAD, y, stroke=c.hair, sw=1)
        col = 56.0
        if summary.sources:
            col = max(col, text_width(HERE, small, "mono", 600) + 10)
        cx = x + PAD + col
        room = w - 2 * PAD - col
        y += 8
        y = self._in_row(g, summary, x, cx, room, y)
        y = self._source_rows(g, panel, x, cx, room, y)
        shown_ops = summary.ops[:FOOT_MAX]
        for group in self._op_groups(shown_ops):
            if len(group) == 1:
                y = self._op_row(g, group[0][0], x, cx, room, y)
                continue
            g.text(cx, y + 11, "one of:", size=small, fill=c.muted, italic=True)
            y += 15
            for k, (op, default) in enumerate(group):
                if k:
                    g.text(cx, y + 9, "or", size=small, fill=c.muted, italic=True)
                    y += 12
                y = self._op_row(g, op, x, cx, room, y, default=default)
            y += 4
        if len(summary.ops) > FOOT_MAX:
            g.text(cx, y + 11, f"+{len(summary.ops) - FOOT_MAX} more", size=small, fill=c.muted)
            y += 18
        shown = summary.outputs[:FOOT_MAX]
        if not shown:
            g.text(x + PAD, y + 13, "out", size=small, fill=c.muted, family="mono", weight=600)
            g.text(cx, y + 13, "none", size=small, fill=c.muted, family="mono")
            y += 22
        for k, out in enumerate(shown):
            y = self._out_row(g, out.label, out.dims, "out" if k == 0 else "", x, cx, room, y)
        if len(summary.outputs) > FOOT_MAX:
            g.text(cx, y + 11, f"+{len(summary.outputs) - FOOT_MAX} more", size=small, fill=c.muted)
            y += 18
        return y + 2

    def _op_groups(self, ops: Sequence[OpChange]) -> list[list[tuple[OpChange, bool]]]:
        """Group operations that are alternatives of one ``one_of`` group, default first."""
        model = self.ctx.model
        by_id = {op.node: op for op in ops}
        out: list[list[tuple[OpChange, bool]]] = []
        done: set[str] = set()
        for op in ops:
            if op.node in done:
                continue
            frame = next(
                (
                    gr
                    for gr in model.groups_of(op.node, "one_of")
                    if sum(1 for m in gr.members if m in by_id) >= 2
                ),
                None,
            )
            if frame is None:
                done.add(op.node)
                out.append([(op, False)])
                continue
            members = [by_id[m] for m in frame.members if m in by_id and m not in done]
            members.sort(key=lambda m: m.node != frame.default)
            done.update(m.node for m in members)
            out.append([(m, m.node == frame.declared_default) for m in members])
        return out

    def _source_rows(
        self, g: Canvas, panel: _Panel, x: float, cx: float, room: float, y: float
    ) -> float:
        """The sources of the stage: one line each, or one wrapped line when the foot is long."""
        summary = panel.summary
        sources = summary.sources
        if not sources or not summary.ops:
            return y  # a stage of sources only: "in sources" and "out" already say it
        scratch = Group()
        lined = y
        for k, src in enumerate(sources):
            lined = self._out_row(
                scratch, src.label, src.dims, HERE if k == 0 else "", x, cx, room, lined
            )
        rest = self._rest_height(panel, x, cx, room)
        if (lined - y + rest) / LINE <= LONG_FOOT:
            for k, src in enumerate(sources):
                y = self._out_row(g, src.label, src.dims, HERE if k == 0 else "", x, cx, room, y)
            return y
        return self._source_flow(g, sources, x, cx, room, y)

    def _rest_height(self, panel: _Panel, x: float, cx: float, room: float) -> float:
        """Height of the in line, the operations and the outputs of a foot."""
        scratch = Group()
        summary = panel.summary
        y = self._in_row(scratch, summary, x, cx, room, 0.0)
        for op in summary.ops[:FOOT_MAX]:
            y = self._op_row(scratch, op, x, cx, room, y)
        for out in summary.outputs[:FOOT_MAX]:
            y = self._out_row(scratch, out.label, out.dims, "", x, cx, room, y)
        return y

    def _source_flow(
        self, g: Canvas, sources: Sequence[StageSource], x: float, cx: float, room: float, y: float
    ) -> float:
        """Sources as ``label chips`` items that share wrapped lines."""
        c, small = self.c, SIZE["small"]
        sized = self.ctx.sized
        g.text(x + PAD, y + 13, HERE, size=small, fill=c.muted, family="mono", weight=600)
        px, top = 0.0, y
        for src in sources:
            label = ellipsize(src.label, room, small, "sans", 600)
            lw = text_width(label, small, "sans", 600) + 8
            dims = fit_dims(src.dims or (), room, sized)
            item = lw + _chips_width(dims, sized)
            if px > 0 and px + item > room:
                px, top = 0.0, top + 22
            base = top + 13
            g.text(cx + px, base, label, size=small, fill=c.ink, weight=600)
            if src.dims is None:
                g.text(cx + px + lw, base, "?", size=small, fill=c.muted, family="mono")
                px += lw + 16
                continue
            if item > room:
                below = dim_chips(g, cx, base + 19, dims, self.ctx.theme, room, size=sized)
                top, px = below - 20, room
                continue
            dim_chips(g, cx + px + lw, base, dims, self.ctx.theme, room - px - lw, size=sized)
            px += item + 10
        return top + 22

    def _in_row(
        self, g: Canvas, summary: StageSummary, x: float, cx: float, room: float, y: float
    ) -> float:
        c, small = self.c, SIZE["small"]
        base = y + 13
        g.text(x + PAD, base, "in", size=small, fill=c.muted, family="mono", weight=600)
        dims = summary.incoming or summary.dims_in
        below = y + 20
        if dims:
            fitted = fit_dims(dims, room, self.ctx.sized)
            below = dim_chips(g, cx, base, fitted, self.ctx.theme, room - 14, size=self.ctx.sized)
            below -= 9
            if summary.unknown_in:
                g.text(cx + room - 8, base, "?", size=small, fill=c.muted, family="mono")
        else:
            if summary.unknown_in:
                text = "?"
            elif not summary.has_inputs:
                text = "sources"
            else:
                text = "none"
            g.text(cx, base, text, size=small, fill=c.muted, family="mono")
        return max(below, y + 20) + 4

    def _op_lines(self, op: OpChange, room: float, default: bool = False) -> list[list[Span]]:
        c, small = self.c, SIZE["small"]
        changes = _change_spans(self.ctx, op)
        name = Span(op.label, fill=c.ink, weight=600)
        tag = [Span("  default", fill=c.muted, italic=True)] if default else []
        if _span_width([name, *tag, Span("  "), *changes], small) <= room:
            return [[name, *tag, Span("  "), *changes]]
        lines = [
            [Span(part, fill=c.ink, weight=600)]
            for part in wrap(op.label, room, small, "mono", 600)
        ]
        if tag:
            lines[-1].extend(tag)
        lines.extend(_wrap_spans(changes, room, small))
        return lines

    def _op_row(
        self,
        g: Canvas,
        op: OpChange,
        x: float,
        cx: float,
        room: float,
        y: float,
        default: bool = False,
    ) -> float:
        small = SIZE["small"]
        lines = self._op_lines(op, room, default)
        height = max(22.0, 15.0 * len(lines) + 7)
        mid = x + PAD + 24
        node = self.ctx.model.node(op.node)
        symbol = op.symbol or "ƒ"
        mark = symbol_mark(symbol, r=9.0)
        own_row = not node.is_external and mark.width > 46.0  # wider than the key column
        if node.is_external:
            external_box(g, Box(mid - 13, y + 2, 26, 18), self.ctx.theme)
        elif own_row:  # the whole symbol on its own row, the lines below it
            op_symbol(g, x + PAD + mark.half, y + 11, symbol, self.ctx.theme, r=9.0)
            y += 22.0
        else:
            op_symbol(g, mid, y + 11, symbol, self.ctx.theme, r=9.0)
        base = y + 14
        for line in lines:
            g.text(cx, base, line, size=small, fill=self.c.ink, family="mono")
            base += 15.0
        return y + height

    def _out_row(
        self,
        g: Canvas,
        label: str,
        dims: tuple[Dim, ...] | None,
        tag: str,
        x: float,
        cx: float,
        room: float,
        y: float,
    ) -> float:
        """One labelled line of the foot with chips: an output or a source of the stage."""
        c, small = self.c, SIZE["small"]
        base = y + 13
        if tag:
            g.text(x + PAD, base, tag, size=small, fill=c.muted, family="mono", weight=600)
        lines = wrap(label, room, small, "sans", 600)
        for line in lines[:-1]:
            g.text(cx, base, line, size=small, fill=c.ink, weight=600)
            base += 14.0
        last = lines[-1] if lines else ""
        g.text(cx, base, last, size=small, fill=c.ink, weight=600)
        lw = text_width(last, small, "sans", 600) + 10
        if dims is None:
            g.text(cx + lw, base, "?", size=small, fill=c.muted, family="mono", weight=600)
            return base + 10
        if not dims:
            g.text(cx + lw, base, "no dimensions", size=small, fill=c.muted)
            return base + 10
        fitted = fit_dims(dims, room, self.ctx.sized)
        if lw + _chips_width(fitted, self.ctx.sized) <= room:
            dim_chips(g, cx + lw, base, fitted, self.ctx.theme, room - lw, size=self.ctx.sized)
            return base + 12
        below = dim_chips(g, cx, base + 19, fitted, self.ctx.theme, room, size=self.ctx.sized)
        return below - 7


def _chips_rows(dims: Sequence[Dim], width: float, sized: bool) -> float:
    """Height of chips that wrap at ``width``. It follows ``dim_chips``."""
    font = SIZE["small"]
    rows, cx = 1, 0.0
    for dim in dims:
        w = _chip_width(dim, sized)
        if cx > 0 and cx + w > width:
            rows, cx = rows + 1, 0.0
        cx += w + 5.0
    return rows * (font + 13) if dims else 0.0


@dataclass
class _Lane:
    """A horizontal lane of one link in one channel."""

    link: int
    lo: float
    hi: float
    lines: int
    y: float = 0.0


@register("method-panels")
class MethodPanels(Layout):
    """Method panels: one card per stage with its data, operations and dimensions in and out."""

    supports = {"flow"}
    options = {"columns": "auto", "links": True, "legend": True}

    def __init__(self, **options: Any) -> None:
        super().__init__(**options)
        cols = self.opt["columns"]
        if cols != "auto" and (isinstance(cols, bool) or cols not in (1, 2, 3, 4)):
            raise ValueError(
                f"layout 'method-panels': option columns must be 'auto' or 1 to 4, not {cols!r}"
            )
        for key in ("links", "legend"):
            if not isinstance(self.opt[key], bool):
                raise ValueError(
                    f"layout 'method-panels': option {key} must be true or false, "
                    f"not {self.opt[key]!r}"
                )

    # ------------------------------------------------------------ geometry

    def _columns(self, count: int) -> int:
        cols = self.opt["columns"]
        if cols == "auto":
            ref = self.width or 1320.0
            cols = 1 if ref < 800 else 2 if ref < 1100 else 3
        return max(1, min(int(cols), count))

    def _measure(
        self, painter: _Painter, panels: list[_Panel], pw: float
    ) -> tuple[
        dict[int, float], dict[int, float], dict[int, dict[str, NodeView]], dict[int, set[str]]
    ]:
        """Return body heights, foot heights, branch operations and claimed externals."""
        model = painter.ctx.model
        body: dict[int, float] = {}
        foot: dict[int, float] = {}
        branches: dict[int, dict[str, NodeView]] = {}
        claimed: dict[int, set[str]] = {}
        for panel in panels:
            branch = _branch_ops(model, panel)
            ops = {
                n.id for n in panel.nodes if n.is_op and n.id not in {b.id for b in branch.values()}
            }
            ext = {
                n.id
                for n in panel.nodes
                if n.is_external
                and any(
                    gr.kind in ("one_of", "each_of")
                    and any(m in ops for m in gr.members)
                    and sum(1 for m in gr.members if m in {k.id for k in panel.nodes}) >= 2
                    for gr in model.groups_of(n.id)
                )
            }
            branches[panel.index], claimed[panel.index] = branch, ext
            scratch = Group()
            top = painter.header(scratch, panel, 0.0, 0.0, pw)
            top = painter.data(scratch, panel, 0.0, top, pw, branch, ext)
            body[panel.index] = painter.operations(scratch, panel, 0.0, top, pw, branch, ext)
            foot[panel.index] = painter.foot(Group(), panel, 0.0, 0.0, pw)
        return body, foot, branches, claimed

    def build(self, model: SemanticModel, *, detail: str, theme: Theme) -> Scene:
        full = detail == "full"
        c = theme.colors
        scene = Scene(theme=theme, title=model.title)
        scene.meta["layout"] = "method-panels"
        panels, fallback = _make_panels(model)
        sizes = [d.size for n in model.nodes for d in n.dims or ()]
        ctx = _Ctx(
            model,
            theme,
            full,
            full and any(s is not None for s in sizes),
            max((_symbol_width(n.symbol) for n in model.nodes if n.is_op), default=2 * OP_R),
            icons=self.icon_resolver(model),
        )
        if any(n.is_external for n in model.nodes):
            ctx.sym_w = max(ctx.sym_w, 30.0)
        painter = _Painter(ctx)
        links = _links(model, panels) if self.opt["links"] else []

        columns = self._columns(len(panels))
        while True:
            solved = self._solve(painter, panels, links, columns)
            if solved is not None or columns == 1:
                break
            columns -= 1
        assert solved is not None
        total, pw, gw, rows, body, foot, branches, claimed = solved

        y = title_block(
            scene, model, theme, x=MARGIN, y=40, width=total - 2 * MARGIN, detail=detail
        )
        inner = total - 2 * MARGIN
        heights = {p.index: body[p.index] + 6 + foot[p.index] + 4 for p in panels}

        # x of the columns, widths of gutters
        col_x = [MARGIN + gw[0]]
        for k in range(1, columns):
            col_x.append(col_x[-1] + pw + gw[k])
        gut_x0 = [MARGIN] + [col_x[k - 1] + pw for k in range(1, columns)]
        gut_x0.append(col_x[-1] + pw)
        gut_w = list(gw)
        boxes: dict[int, Box] = {
            p.index: Box(col_x[p.col], 0.0, pw, heights[p.index]) for p in panels
        }

        plan = _RoutePlan(links, panels, boxes, gut_x0, gut_w, columns, full)
        gaps = plan.stack_gaps()

        # vertical positions of rows and channels
        nrows = len(rows)
        chan_h = [plan.channel_height(ch, nrows) for ch in range(nrows + 1)]
        chan_top: list[float] = []
        row_top: list[float] = []
        cursor = y
        for r, cols in enumerate(rows):
            chan_top.append(cursor)
            cursor += chan_h[r]
            row_top.append(cursor)
            row_h = 0.0
            for column in cols:
                top = cursor
                for p in column:
                    boxes[p.index] = replace(boxes[p.index], y=top)
                    top += heights[p.index] + gaps.get(p.index, STACK_GAP)
                row_h = max(row_h, top - gaps.get(column[-1].index, STACK_GAP) - cursor)
            cursor += row_h
        chan_top.append(cursor)
        cursor += chan_h[nrows]

        for panel in panels:
            self._draw_panel(
                scene, painter, panel, boxes[panel.index], body, foot,
                branches[panel.index], claimed[panel.index],
            )  # fmt: skip

        if links:
            plan.assemble(boxes, chan_top)
            self._draw_links(scene, theme, panels, links, full)
        y = cursor + 22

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
            y += 10
        if self.opt["legend"] and panels:
            y = self._legend(scene, model, theme, y, inner)
        extra = (NO_STAGES,) if fallback else ()
        if full and not ctx.sized:
            # Chips print no sizes here, so the footer must not promise "?" for sizes.
            extra = (*model.spec.notes, *extra)
            y = footer(
                scene,
                model,
                theme,
                x=MARGIN,
                y=y + 6,
                width=inner,
                detail="minimal",
                extra=extra,
                node_notes=True,
            )
        else:
            y = footer(
                scene,
                model,
                theme,
                x=MARGIN,
                y=y + 6,
                width=inner,
                detail=detail,
                extra=extra,
                node_notes=True,
            )
        scene.width = max(total, 1.0)
        scene.height = y + 20
        count = len(panels)
        scene.desc = (
            f"Method panels of {model.title}: {count} panel{'s' if count != 1 else ''}, "
            f"one for each {'step' if fallback else 'stage'}, with arrows between them."
        )
        report(scene, model)
        return snap_icons(scene)

    def _solve(
        self, painter: _Painter, panels: list[_Panel], links: list[_Link], columns: int
    ) -> (
        tuple[
            float, float, list[float], list[list[list[_Panel]]],
            dict[int, float], dict[int, float],
            dict[int, dict[str, NodeView]], dict[int, set[str]],
        ]
        | None
    ):  # fmt: skip
        """Find widths and the arrangement. Return None when the cards would be too narrow."""
        gw = [0.0] + [GUTTER] * (columns - 1) + [0.0]
        for _ in range(4):
            if self.width:
                total = self.width
                pw = (total - 2 * MARGIN - sum(gw)) / columns
            else:
                pw = NATURAL_PANEL[columns]
                total = max(MIN_TOTAL, 2 * MARGIN + sum(gw) + columns * pw)
            if pw < MIN_PANEL and columns > 1:
                return None
            body, foot, branches, claimed = self._measure(painter, panels, pw)
            heights = {p.index: body[p.index] + 6 + foot[p.index] + 4 for p in panels}
            rows = _arrange(panels, heights, columns)
            _specs(links, panels, columns)
            new = _gutter_widths(_lane_counts(links, columns))
            if new == gw:
                break
            gw = new
        if self.width:
            total = self.width
            pw = (total - 2 * MARGIN - sum(gw)) / columns
            if pw < MIN_PANEL and columns > 1:
                return None
            body, foot, branches, claimed = self._measure(painter, panels, pw)
        else:
            total = max(MIN_TOTAL, 2 * MARGIN + sum(gw) + columns * pw)
        return total, pw, gw, rows, body, foot, branches, claimed

    # ------------------------------------------------------------ parts

    def _draw_panel(
        self,
        scene: Scene,
        painter: _Painter,
        panel: _Panel,
        box: Box,
        body: dict[int, float],
        foot: dict[int, float],
        branches: dict[str, NodeView],
        claimed: set[str],
    ) -> None:
        c = painter.c
        data = {"title": panel.title}
        if panel.stage:
            data["stage"] = panel.stage
        g = scene.group(id=panel.id, role="panel", title=panel.title, data=data)
        g.rect(box.x, box.y, box.w, box.h, fill=c.card, stroke=c.edge, sw=1, rx=6)
        y = painter.header(g, panel, box.x, box.y, box.w)
        y = painter.data(g, panel, box.x, y, box.w, branches, claimed)
        painter.operations(g, panel, box.x, y, box.w, branches, claimed)
        painter.foot(g, panel, box.x, box.y2 - foot[panel.index] - 4, box.w)

    def _legend(
        self, scene: Scene, model: SemanticModel, theme: Theme, y: float, inner: float
    ) -> float:
        c = theme.colors
        scene.line(MARGIN, y, MARGIN + inner, y, stroke=c.hair, sw=1)
        y += 22
        marks = ["op"]
        if any(n.is_external for n in model.nodes):
            marks.append("external")
        if any(gr.kind == "one_of" for gr in model.groups):
            marks.append("one_of")
        if any(gr.kind == "each_of" for gr in model.groups):
            marks.append("each_of")
        if any(n.dims is None for n in model.nodes):
            marks.append("unknown")
        if model.inspecting:
            marks.append("status")
        return legend(scene, MARGIN, y, model.dims, theme, inner, marks=marks) + 4

    # ------------------------------------------------------------ links

    def _draw_links(
        self,
        scene: Scene,
        theme: Theme,
        panels: list[_Panel],
        links: list[_Link],
        full: bool,
    ) -> None:
        c = theme.colors
        small = SIZE["small"]
        for link in links:
            pts = link.pts
            keys = ",".join(e.key for e in link.edges)
            g = scene.group(
                role="edge",
                title=f"{panels[link.src].title} to {panels[link.dst].title}",
                data={
                    "source": panels[link.src].id,
                    "target": panels[link.dst].id,
                    "edges": keys,
                },
            )
            dependency = next((e.dependency for e in link.edges if e.dependency), None)
            if link.control_only and dependency:
                dependency_edge(g, pts, theme, dependency, label=full)
            else:
                dash = "5 4" if link.control_only else None
                g.path(_rounded(pts, 8.0), stroke=c.edge, sw=1.5, dash=dash)
                (px, py), (qx, qy) = pts[-2], pts[-1]
                g.arrow_head(qx, qy, math.atan2(qy - py, qx - px), fill=c.edge, size=8.0)
            if not link.control_only and link.lines:
                self._label(g, link, small, c.muted)

    def _label(self, g: Group, link: _Link, size: float, fill: str) -> None:
        """Print the wrapped label above the run of the last channel, or beside a vertical."""
        if link.run is not None and link.run[1] - link.run[0] >= 56:
            y = link.run[2]
            base = y - 6.0 - 13.0 * (len(link.lines) - 1)
            for line in link.lines:
                g.text(link.label_x, base, line, size=size, fill=fill, anchor="middle")
                base += 13.0
            return
        verticals = [(p, q) for p, q in pairwise(link.pts) if abs(p[0] - q[0]) < 0.01]
        if verticals:
            p, q = max(verticals, key=lambda s: abs(s[1][1] - s[0][1]))
            base = (p[1] + q[1]) / 2 + 4.0 - 6.5 * (len(link.lines) - 1)
            for line in link.lines:
                g.text(p[0] + 8.0, base, line, size=size, fill=fill)
                base += 13.0


class _RoutePlan:
    """Ports, lanes and polylines of the links. Every link has its own lane."""

    def __init__(
        self,
        links: list[_Link],
        panels: list[_Panel],
        boxes: dict[int, Box],
        gut_x0: list[float],
        gut_w: list[float],
        columns: int,
        full: bool,
    ) -> None:
        self.links, self.panels = links, panels
        self.gut_x0, self.gut_w = gut_x0, gut_w
        self.columns, self.full = columns, full
        self.boxes = boxes
        self.lane_in_gutter: dict[tuple[int, int], int] = {}
        self.gutter_n = [0] * (columns + 1)
        for i, link in enumerate(links):
            for g in sorted({g for g in (link.g_exit, link.g_mid, link.g_entry) if g >= 0}):
                self.lane_in_gutter[(i, g)] = self.gutter_n[g]
                self.gutter_n[g] += 1
        self.port_x: dict[tuple[int, str], float] = {}
        self._ports_x()
        self.lanes: dict[int, list[_Lane]] = {}
        self._lanes()
        self.stub_y: dict[tuple[int, str], float] = {}

    # ------------------------------------------------------------ x geometry

    def lane_x(self, link: int, g: int) -> float:
        n = self.gutter_n[g]
        k = self.lane_in_gutter[(link, g)]
        start = self.gut_x0[g] + (self.gut_w[g] - LANE_X * (n - 1)) / 2
        return start + LANE_X * k

    def _ports_x(self) -> None:
        uses: dict[tuple[int, str], list[tuple[float, int, str]]] = {}
        for i, link in enumerate(self.links):
            if link.kind != "route":
                continue
            p, q = self.panels[link.src], self.panels[link.dst]
            if link.exit in ("top", "bottom"):
                uses.setdefault((p.index, link.exit), []).append((self._cx(q), i, "exit"))
            if link.entry in ("top", "bottom"):
                uses.setdefault((q.index, link.entry), []).append((self._cx(p), i, "entry"))
        for (panel, _side), items in uses.items():
            box = self.boxes[panel]
            for k, (_, i, role) in enumerate(sorted(items)):
                self.port_x[(i, role)] = box.x + box.w * (k + 1) / (len(items) + 1)
        self._separate_ports()
        for i, link in enumerate(self.links):
            if link.kind == "stack":
                x = self.boxes[self.panels[link.src].index].x + self.boxes[link.src].w / 2
                self.port_x[(i, "exit")] = x
                self.port_x[(i, "entry")] = x

    def _separate_ports(self) -> None:
        """Keep the vertical runs in one channel at least ``LANE_X`` apart.

        Exits of the row above and entries of the row below meet in one channel.
        Their ports may fall on one x. The ports are nudged to the right until they are apart.
        A link whose exit and entry share one x is a straight line and counts once.
        """
        per_channel: dict[int, list[tuple[float, int, str]]] = {}
        for i, link in enumerate(self.links):
            if link.kind != "route":
                continue
            if link.exit in ("top", "bottom"):
                per_channel.setdefault(link.c1, []).append((self.port_x[(i, "exit")], i, "exit"))
            if link.entry in ("top", "bottom"):
                per_channel.setdefault(link.c2, []).append((self.port_x[(i, "entry")], i, "entry"))
        for items in per_channel.values():
            items.sort()
            cursor = -1e9
            last: tuple[float, int, str] | None = None
            for x, i, role in items:
                if last is not None and last[1] == i and abs(last[0] - x) < 1.0:
                    self.port_x[(i, role)] = self.port_x[(i, last[2])]
                    continue
                x = max(x, cursor + LANE_X)
                self.port_x[(i, role)] = x
                cursor = x
                last = (x, i, role)

    def _cx(self, panel: _Panel) -> float:
        box = self.boxes[panel.index]
        return box.x + box.w / 2

    def _xs(self, i: int) -> tuple[float, float, float]:
        """x of the exit vertical, of the middle vertical, of the entry vertical."""
        link = self.links[i]
        xe = (
            self.port_x[(i, "exit")]
            if link.exit in ("top", "bottom")
            else self.lane_x(i, link.g_exit)
        )
        xn = (
            self.port_x[(i, "entry")]
            if link.entry in ("top", "bottom")
            else self.lane_x(i, link.g_entry)
        )
        xm = self.lane_x(i, link.g_mid) if link.g_mid >= 0 else xe
        return xe, xm, xn

    def _label_text(self, link: _Link) -> str:
        return ", ".join(link.labels)

    def _lanes(self) -> None:
        for i, link in enumerate(self.links):
            link.lines = []
            if link.kind != "route":
                continue
            xe, xm, xn = self._xs(i)
            last_lo, last_hi = (xm, xn) if link.c1 != link.c2 else (xe, xn)
            lines = 0
            if not link.control_only and link.labels:
                width = max(abs(last_hi - last_lo) - 12.0, 96.0)
                link.lines = wrap(self._label_text(link), width, SIZE["small"], "sans", 400)
                lines = len(link.lines)
            if link.c1 != link.c2:
                self.lanes.setdefault(link.c1, []).append(_Lane(i, min(xe, xm), max(xe, xm), 0))
            self.lanes.setdefault(link.c2, []).append(
                _Lane(i, min(last_lo, last_hi), max(last_lo, last_hi), lines)
            )
        for lanes in self.lanes.values():
            lanes.sort(key=lambda lane: (-(lane.hi - lane.lo), lane.lo, lane.link))

    # ------------------------------------------------------------ y geometry

    @staticmethod
    def _pitch(lane: _Lane) -> float:
        return 16.0 + 13.0 * lane.lines

    def channel_height(self, ch: int, nrows: int) -> float:
        lanes = self.lanes.get(ch, [])
        if lanes:
            return 10.0 + sum(self._pitch(lane) for lane in lanes) + 6.0
        return 0.0 if ch in (0, nrows) else 34.0

    def stack_gaps(self) -> dict[int, float]:
        """Gap below the upper card of a stack. It grows when a link label sits in it."""
        gaps: dict[int, float] = {}
        for link in self.links:
            if link.kind != "stack":
                continue
            top = min(link.src, link.dst, key=lambda k: self.panels[k].level)
            lines = 0
            if not link.control_only and link.labels:
                link.lines = wrap(
                    self._label_text(link), self.boxes[top].w / 2 - 20, SIZE["small"], "sans", 400
                )
                lines = len(link.lines)
            gaps[top] = max(gaps.get(top, STACK_GAP), 18.0 + 13.0 * lines + 6.0)
        return gaps

    def assemble(self, boxes: dict[int, Box], chan_top: list[float]) -> None:
        self.boxes = boxes
        for ch, lanes in self.lanes.items():
            y = chan_top[ch] + 10.0
            for lane in lanes:
                y += self._pitch(lane)
                lane.y = y - 5.0
        lane_y: dict[tuple[int, int], float] = {
            (lane.link, ch): lane.y for ch, lanes in self.lanes.items() for lane in lanes
        }
        self._stubs()
        for i, link in enumerate(self.links):
            p, q = boxes[link.src], boxes[link.dst]
            if link.kind == "stack":
                x = self.port_x[(i, "exit")]
                start = p.y2 if link.exit == "bottom" else p.y
                end = q.y if link.entry == "top" else q.y2
                link.pts = [(x, start), (x, end)]
                continue
            pts: list[tuple[float, float]] = []
            xe, xm, xn = self._xs(i)
            if link.exit == "bottom":
                pts.append((xe, p.y2))
            elif link.exit == "top":
                pts.append((xe, p.y))
            else:
                ys = self.stub_y[(i, "exit")]
                pts.extend([(p.x2 if link.exit == "right" else p.x, ys), (xe, ys)])
            y1 = lane_y[(i, link.c1)]
            pts.append((xe, y1))
            y2 = y1
            if link.c1 != link.c2:
                y2 = lane_y[(i, link.c2)]
                pts.extend([(xm, y1), (xm, y2)])
            pts.append((xn, y2))
            lo = xm if link.c1 != link.c2 else xe
            link.run = (min(lo, xn), max(lo, xn), y2)
            if link.entry == "top":
                pts.append((xn, q.y))
            elif link.entry == "bottom":
                pts.append((xn, q.y2))
            else:
                ys = self.stub_y[(i, "entry")]
                pts.extend([(xn, ys), (q.x if link.entry == "left" else q.x2, ys)])
            link.pts = _simplify(pts)
        self._place_labels()

    def _place_labels(self) -> None:
        """Centre each label in the widest stretch of its run that no other link crosses."""
        verticals = [
            (i, p[0], min(p[1], q[1]), max(p[1], q[1]))
            for i, link in enumerate(self.links)
            for p, q in pairwise(link.pts)
            if abs(p[0] - q[0]) < 0.01
        ]
        for i, link in enumerate(self.links):
            if link.run is None or not link.lines:
                continue
            lo, hi, y = link.run
            width = max(text_width(line, SIZE["small"]) for line in link.lines) + 12.0
            cuts = sorted(
                x for j, x, y0, y1 in verticals if j != i and y0 + 2 < y < y1 - 2 and lo < x < hi
            )
            gaps = [(b - a, (a + b) / 2) for a, b in pairwise([lo, *cuts, hi])]
            fitting = [gp for gp in gaps if gp[0] >= width]
            mid = (lo + hi) / 2
            if fitting:
                link.label_x = min(fitting, key=lambda gp: abs(gp[1] - mid))[1]
            else:
                link.label_x = max(gaps)[1]

    def _stubs(self) -> None:
        """y of the stubs on the sides of the cards. Stubs of one gutter never share a y."""
        uses: dict[tuple[int, str], list[tuple[float, int, str]]] = {}
        for i, link in enumerate(self.links):
            if link.kind != "route":
                continue
            p, q = self.panels[link.src], self.panels[link.dst]
            if link.exit in ("left", "right"):
                uses.setdefault((p.index, link.exit), []).append((self.boxes[q.index].y, i, "exit"))
            if link.entry in ("left", "right"):
                uses.setdefault((q.index, link.entry), []).append(
                    (self.boxes[p.index].y, i, "entry")
                )
        for (panel, side), items in uses.items():
            box = self.boxes[panel]
            step = min(16.0, max(10.0, (box.h - 80.0) / max(len(items), 1)))
            offset = 0.0 if side == "right" else 8.0
            for k, (_, i, role) in enumerate(sorted(items)):
                self.stub_y[(i, role)] = box.y + 44.0 + offset + step * k
