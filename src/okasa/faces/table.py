"""The ``table`` face: a data node is a table with one row per dimension (schema style).

A data or external node is a header, one row per dimension, then one row per
variable under a rule, and a footer for the weights line. An operation is a pill
with its symbol and label, and the step text in one column under it.
The face reads the marks and the step text of a node from
:class:`~okasa.scene.rowfaces.RowFaceContext`. It never reads the model.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from okasa.faces import FaceContext, FaceGeometry, register
from okasa.icons import place_icon
from okasa.math import formula
from okasa.scene.notation import PLACEHOLDER
from okasa.scene.parts import status_mark
from okasa.scene.primitives import Box, Group, Port, Span
from okasa.scene.rowfaces import (
    FROM_MARK,
    STAR,
    NodeFacts,
    RowFace,
    StepLine,
    facts_of,
    split_notation,
    typeset_line,
)
from okasa.scene.text import text_width, wrap
from okasa.semantics.model import BARE_OPS, NodeView, Row
from okasa.themes import Theme

__all__ = ["CAPTION", "STEPS", "TableFace", "baseline", "ceil4"]

#: Type steps, in px.
STEPS: dict[str, float] = {
    "caption": 11.0,
    "body": 12.0,
    "subtitle": 13.0,
    "heading": 13.0,
    "symbol": 16.0,
    "title": 18.0,
}
CAPTION = STEPS["caption"]
BODY = STEPS["body"]
HEADING = STEPS["heading"]
SYMBOL = STEPS["symbol"]

HEAD = 28.0  # header height
NAME_X = 10.0  # name in the header, and the icon when a pack is chosen
ICON = 16.0  # the icon of a table header: full detail and a chosen pack only
ICON_NAME_X = 30.0  # the name after the icon
NAME_BASE = 19.0
ROWS_TOP = 32.0  # first row top
ENTRY_X = 11.0  # centre of the entry gutter
INITIAL_X = 23.0  # centre of the role initial
ROW_NAME_X = 32.0
EXIT_IN = 12.0  # centre of the exit gutter, from the right edge
SIZE_IN = 24.0  # right end of the size column, from the right edge
VAR_GAP = 4.0
FOOT_LINE = 22.0
FOOT_MORE = 14.0
MIN_W = 160.0
SHAPE = 12.0  # status shape
FOLD = 8.0  # folded corner of an external node
DISC_SHIFT = 10.0  # the label moves right on the member with the disc
DISC_R = 2.0  # 4 px across
PILL_H = 28.0
SYM_X = 12.0
LINE_X = 12.0
LINE_FIRST = 43.0
LINE_STEP = 14.0
WARN_TEXT = 16.0  # the word ``warn`` after the 12 px shape
STATUS_LINES = ("warn", "fail", "warn_more")  # lines that start at the x of the word
LABEL_STEP = 16.0  # a name or label that breaks takes a line of this height
SLOT = 6.0  # a pill or a header grows this much per line beyond four at one end
SLOTS_FREE = 4
CAPTION_CAP = 280.0  # widest line of step text under an operation, in px
HANG = 12.0  # the later parts of a needs line that wraps hang this far in (critic C5, S6)
FALLBACK_SYMBOL = {"ƒ": "f"}  # the default operator symbol in the notation subset


def ceil4(value: float) -> float:
    """Round up to the 4 px grid."""
    return float(math.ceil(value / 4.0 - 1e-9) * 4)


def baseline(row: float) -> float:
    """Baseline below the row top: text centred on the row by cap height."""
    return float(round(row / 2 + 4.4))


def _tw(text: str, size: float, family: str, weight: int = 400) -> float:
    return text_width(text, size, family, weight)


@dataclass(frozen=True)
class _Header:
    """The header of a table: name lines, and the badge and status beside or under them."""

    names: tuple[str, ...]
    inline: bool  # badge and status on the first line, right-aligned
    below: tuple[str, ...]  # badge lines under the name when they do not fit beside it
    status_below: bool
    h: float
    w: float


@dataclass(frozen=True)
class _Table:
    """The measured parts of one table."""

    w: float
    h: float
    head: _Header
    name_x: float
    rows: tuple[tuple[Row, float], ...]  # row and its top
    size_right: float | None
    dtype_x: float | None
    foot_top: float | None
    foot: tuple[StepLine, ...]
    unknown_dims: bool
    icon: Any = None  # the node's icon in the chosen pack, or None


@dataclass(frozen=True)
class _Pill:
    """The measured parts of one operation."""

    w: float
    h: float
    pill_w: float
    pill_h: float
    slot: float
    symbol: str
    labels: tuple[str, ...]
    lines: tuple[StepLine, ...]


@register("table")
class TableFace(RowFace):
    """A table per data node with a row per dimension, a pill per operation."""

    narrow_below = 760.0

    # ------------------------------------------------------------ measure

    def measure(self, node: NodeView, ctx: FaceContext) -> FaceGeometry:
        """Return the size, row boxes and ports of a table or a pill."""
        if node.is_op:
            pill = self._pill(node, ctx)
            core = PILL_H + grow(facts_of(ctx, node.id))
            ports = [
                Port(0.0, core / 2, node.id, None, "in", "left"),
                Port(pill.pill_w, core / 2, node.id, None, "out", "right"),
            ]
            return FaceGeometry(pill.w, pill.h, ports={p.id: p for p in ports})
        table = self._table(node, ctx)
        row_h = ctx.theme.space.row
        rows = {row.id: Box(0.0, top, table.w, row_h) for row, top in table.rows}
        port_y = (HEAD + grow(facts_of(ctx, node.id))) / 2
        if ctx.direction == "TB":
            node_ports = [
                Port(table.w / 2, 0.0, node.id, None, "in", "top"),
                Port(table.w / 2, table.h, node.id, None, "out", "bottom"),
            ]
        else:
            node_ports = [
                Port(0.0, port_y, node.id, None, "in", "left"),
                Port(table.w, port_y, node.id, None, "out", "right"),
            ]
        row_ports = [
            port
            for row, top in table.rows
            for port in (
                Port(0.0, top + row_h / 2, node.id, row.id, "in", "left"),
                Port(table.w, top + row_h / 2, node.id, row.id, "out", "right"),
            )
        ]
        by_id = {p.id: p for p in [*node_ports, *row_ports]}
        return FaceGeometry(table.w, table.h, rows=rows, ports=by_id)

    def _table(self, node: NodeView, ctx: FaceContext) -> _Table:
        theme, full = ctx.theme, ctx.detail == "full"
        facts = facts_of(ctx, node.id)
        t = theme.type
        row_h = theme.space.row
        limit = _limit(ctx)
        shown = [r for r in node.rows if r.kind == "dim" or full]
        dims = [r for r in shown if r.kind == "dim"]
        name_w = 0.0
        for row in shown:
            w = _tw(row.name, BODY, t.name)
            mark = facts.marks.get(row.id)
            if mark is not None and mark.source:
                w += 8 + _tw(f"{FROM_MARK} {mark.source}", CAPTION, t.name)
            name_w = max(name_w, w)
        if node.dims is None:  # design: open. Unknown dimensions print one row: ?
            name_w = _tw("?", BODY, t.name)
        size_w = max((_tw(_size(r, facts), CAPTION, t.number) for r in dims), default=0.0)
        size_w = size_w if full else 0.0
        # design: open. The dtype column exists per table, when one of its rows has a dtype
        dtype_w = max((_tw(r.dtype, CAPTION, t.number) for r in shown if r.dtype), default=0.0)
        dtype_w = dtype_w if full else 0.0
        rows_w = ROW_NAME_X + name_w + (16 + size_w if size_w else 0.0)
        rows_w += (12 + dtype_w if dtype_w else 0.0) + SIZE_IN
        icon = _icon(node, ctx)
        name_x = (ICON_NAME_X if icon is not None else NAME_X) + (DISC_SHIFT if facts.disc else 0.0)
        head = _header(node.short, facts, name_x, theme, limit)
        weights = [StepLine("weights", facts.weights)] if facts.weights else []
        # design: open. Caveats and records under a table break at 280 px or the table width
        room = max(CAPTION_CAP, rows_w - 20, head.w - 20)
        room = min(room, limit - 20) if limit else room
        foot_lines: list[StepLine] = []
        for line in [*weights, *facts.lines]:
            family = _family(line, theme)
            if line.kind in STATUS_LINES:  # a check of a plan: shape, word, then its text
                foot_lines.extend(_wrapped((line,), room + LINE_X, theme))
                continue
            if line.kind == "weights" or "$" in line.text:
                parts = wrap(line.text, limit - 20, CAPTION, family) if limit else [line.text]
            else:
                parts = balanced(line.text, room, CAPTION, family)
            foot_lines.extend(StepLine(line.kind, part) for part in parts)
        foot = tuple(foot_lines)
        foot_w = max((20 + _line_width(line, theme) for line in foot), default=0.0)
        w = ceil4(max(MIN_W, rows_w, head.w, foot_w))
        y = head.h + ROWS_TOP - HEAD
        placed: list[tuple[Row, float]] = []
        for i, row in enumerate(shown):
            if row.kind == "var" and (i == 0 or shown[i - 1].kind == "dim"):
                y += VAR_GAP
            placed.append((row, y))
            y += row_h
        if node.dims is None:
            y += row_h  # one row that says the dimensions are unknown
        foot_top = None
        if foot:
            foot_top = y
            y += 2 + FOOT_LINE + FOOT_MORE * (len(foot) - 1)
        h = ceil4(y + 4)
        size_right = None
        dtype_x = None
        if size_w:
            size_right = w - SIZE_IN - (12 + dtype_w if dtype_w else 0.0)
        if dtype_w:
            dtype_x = (size_right + 12) if size_right is not None else w - SIZE_IN - dtype_w
        return _Table(
            w,
            h,
            head,
            name_x,
            tuple(placed),
            size_right,
            dtype_x,
            foot_top,
            foot,
            node.dims is None,
            icon,
        )

    def _pill(self, node: NodeView, ctx: FaceContext) -> _Pill:
        theme = ctx.theme
        facts = facts_of(ctx, node.id)
        t = theme.type
        symbol = FALLBACK_SYMBOL.get(node.symbol, node.symbol)
        if node.symbol == PLACEHOLDER and BARE_OPS.get():
            symbol = ""  # a document plan: no ƒ for an operation without notation
        sym = formula(symbol, size=SYMBOL, node=node.id, field="symbol") if symbol else None
        slot = max(16.0, sym.width) if sym is not None else 0.0
        label = node.short
        shift = DISC_SHIFT if facts.disc else 0.0
        fixed = SYM_X + slot + 8 + shift + 14
        limit = _limit(ctx)
        labels = [label]
        if limit and fixed + _tw(label, BODY, t.label) > limit:
            # design: open. A label wider than the node may be breaks into lines
            labels = wrap(label, max(limit - fixed, 40.0), BODY, t.label)
        label_w = max(_tw(x, BODY, t.label) for x in labels)
        pill_w = max(ceil4(fixed + label_w), facts.min_width)
        pill_h = PILL_H + grow(facts) + LABEL_STEP * (len(labels) - 1)
        room = getattr(ctx, "text_width", None)
        if limit:
            room = min(room or limit, limit)
        lines = _wrapped(facts.lines, room, theme)
        text_w = max((_line_width(line, theme) for line in lines), default=0.0)
        w = max(pill_w, LINE_X + text_w + 2)
        h = pill_h + (LINE_STEP * len(lines) + 6 if lines else 0.0)
        return _Pill(w, h, pill_w, pill_h, slot, symbol, tuple(labels), lines)

    # ------------------------------------------------------------ draw

    def draw(self, group: Group, node: NodeView, geometry: FaceGeometry, ctx: FaceContext) -> None:
        """Draw a table or a pill at the origin of ``group``. Rows are row groups."""
        if node.is_op:
            self._draw_pill(group, node, ctx)
        else:
            self._draw_table(group, node, ctx)

    def _draw_table(self, g: Group, node: NodeView, ctx: FaceContext) -> None:
        theme = ctx.theme
        c, t, s = theme.colors, theme.type, theme.strokes
        facts = facts_of(ctx, node.id)
        table = self._table(node, ctx)
        w, h = table.w, table.h
        tracking = getattr(ctx, "tracking", False)
        dimmed = tracking and not facts.on_track
        sw = s.hair if dimmed else s.outline
        if node.is_external:
            _folded(g, w, h, theme.radius.card, fill=c.canvas, stroke=c.edge, sw=sw)
        else:
            g.rect(0, 0, w, h, fill=c.card, stroke=c.edge, sw=sw, rx=theme.radius.card)
        head_ink = c.muted if dimmed else c.ink
        head = table.head
        base = NAME_BASE + grow(facts) / 2
        if table.icon is not None:  # the one icon slot of the style: 16 px at x 10, in ink
            top = (HEAD + grow(facts)) / 2 - ICON / 2
            place_icon(g, table.icon, NAME_X, top, int(ICON), color=head_ink)
        if facts.disc:
            disc = c.muted if tracking and not facts.on_track else c.ink
            g.circle(table.name_x - 7, base - 0.3 * HEADING, DISC_R, fill=disc)
        for k, name in enumerate(head.names):
            g.text(
                table.name_x,
                base + LABEL_STEP * k,
                name,
                size=HEADING,
                fill=head_ink,
                family=t.label,
                weight=600,
            )
        y = base if head.inline else base + LABEL_STEP * len(head.names)
        for k, line in enumerate(head.below):
            g.text(
                w - NAME_X,
                y + LABEL_STEP * k - 1,
                line,
                size=CAPTION,
                fill=c.muted,
                family=t.name,
                anchor="end",
            )
        if not head.inline:
            y += LABEL_STEP * len(head.below)
        x = w - NAME_X  # the header right side: badge, 8 px, shape, 4 px, word
        if facts.status is not None:
            g.text(x, y - 1, facts.status, size=CAPTION, fill=c.ink, family=t.name, anchor="end")
            x -= _tw(facts.status, CAPTION, t.name) + 4
            status_mark(g, x - SHAPE / 2, y - 5, facts.status, theme, r=SHAPE / 2)
            x -= SHAPE + 8
        if facts.badge and head.inline:
            g.text(x, y - 1, facts.badge, size=CAPTION, fill=c.muted, family=t.name, anchor="end")
        g.line(0, head.h + 0.5, w, head.h + 0.5, stroke=c.hair, sw=1)
        row_h = theme.space.row
        base = baseline(row_h)
        for i, (row, top) in enumerate(table.rows):
            if row.kind == "var" and (i == 0 or table.rows[i - 1][0].kind == "dim"):
                y = top - VAR_GAP / 2
                g.line(8, y, w - 8, y, stroke=c.hair, sw=1)
            self._draw_row(g, row, top, table, facts, ctx)
        if table.unknown_dims:
            top = head.h + ROWS_TOP - HEAD
            g.text(ROW_NAME_X, top + base, "?", size=BODY, fill=c.muted, family=t.name)
        if table.foot_top is not None:
            y = table.foot_top
            g.line(8, y + 1.5, w - 8, y + 1.5, stroke=c.hair, sw=1)
            for k, foot in enumerate(table.foot):
                _draw_line(g, foot, y + 2 + 15 + FOOT_MORE * k, theme, dimmed, x=NAME_X)

    def _draw_row(
        self, g: Group, row: Row, top: float, table: _Table, facts: NodeFacts, ctx: FaceContext
    ) -> None:
        theme = ctx.theme
        c, t = theme.colors, theme.type
        row_h = theme.space.row
        base = top + baseline(row_h)
        w = table.w
        tracking = getattr(ctx, "tracking", False)
        on = row.id in ctx.tracked
        quiet = tracking and not on
        ink = c.muted if quiet else c.ink
        rg = g.group(role="row", data={"row": row.id}, title=row.label or None)
        if on:
            rg.rect(0.5, top + 1, theme.strokes.track_bar, row_h - 2, fill=c.track)
        mark = facts.marks.get(row.id)
        if mark is not None and mark.entry:
            rg.text(
                ENTRY_X,
                base,
                mark.entry,
                size=CAPTION,
                fill=ink,
                family=t.name,
                weight=600,
                anchor="middle",
            )
        if row.kind == "dim":
            initial = theme.role(row.role or "other")
            colour = c.muted if quiet else initial.color
            rg.text(
                INITIAL_X,
                base,
                initial.initial,
                size=CAPTION,
                fill=colour,
                family=t.name,
                weight=600,
                anchor="middle",
            )
        rg.text(ROW_NAME_X, base, row.name, size=BODY, fill=ink, family=t.name)
        if mark is not None and mark.source:
            x = ROW_NAME_X + _tw(row.name, BODY, t.name) + 8
            rg.text(
                x, base, f"{FROM_MARK} {mark.source}", size=CAPTION, fill=c.muted, family=t.name
            )
        if table.size_right is not None and row.kind == "dim":
            rg.text(
                table.size_right,
                base,
                _size(row, facts),
                size=CAPTION,
                fill=c.muted,
                family=t.number,
                anchor="end",
            )
        if table.dtype_x is not None and row.dtype:
            rg.text(table.dtype_x, base, row.dtype, size=CAPTION, fill=c.muted, family=t.number)
        if mark is not None and mark.exit:
            rg.text(
                w - EXIT_IN,
                base,
                "−",
                size=CAPTION,
                fill=ink,
                family=t.name,
                weight=600,
                anchor="middle",
            )

    def _draw_pill(self, g: Group, node: NodeView, ctx: FaceContext) -> None:
        theme = ctx.theme
        c, t, s = theme.colors, theme.type, theme.strokes
        facts = facts_of(ctx, node.id)
        pill = self._pill(node, ctx)
        tracking = getattr(ctx, "tracking", False)
        dimmed = tracking and not facts.on_track
        if tracking and facts.on_track:
            stroke, sw = c.track, 1.5
        elif dimmed:
            stroke, sw = c.edge, s.hair
        else:
            stroke, sw = c.ink, s.op
        core = PILL_H + grow(facts)
        g.rect(0, 0, pill.pill_w, pill.pill_h, fill=c.card, stroke=stroke, sw=sw, rx=core / 2)
        ink = c.muted if dimmed else c.ink
        if pill.symbol:
            sym = formula(pill.symbol, size=SYMBOL, node=node.id, field="symbol")
            x = SYM_X + (pill.slot - sym.width) / 2
            y = core / 2 + (sym.ascent - sym.descent) / 2
            sg = g.group(role="symbol", color=ink, aria_label=pill.symbol)
            for item in sym.items(x, y, fill="currentColor"):
                sg.add(item)
        label_x = SYM_X + pill.slot + 8 + (DISC_SHIFT if facts.disc else 0.0)
        label_y = 18 + (core - PILL_H) / 2
        if facts.disc:
            g.circle(label_x - 7, label_y - 0.3 * BODY, DISC_R, fill=ink)
        for k, label in enumerate(pill.labels):
            g.text(label_x, label_y + LABEL_STEP * k, label, size=BODY, fill=ink, family=t.label)
        y = pill.pill_h + LINE_FIRST - PILL_H
        for line in pill.lines:
            _draw_line(g, line, y, theme, dimmed)
            y += LINE_STEP


# ------------------------------------------------------------------ helpers


def _icon(node: NodeView, ctx: FaceContext) -> Any:
    """The icon of a table header, or ``None``.

    Only at full detail, and only when the caller chose a pack: the layout
    passes a resolver then. An operation
    shows its symbol, never an icon.
    """
    if node.is_op or ctx.detail != "full":
        return None
    return ctx.icon(node)


def _limit(ctx: FaceContext) -> float | None:
    value = getattr(ctx, "max_width", None)
    return float(value) if value else None


def _header(
    title: str, facts: NodeFacts, name_x: float, theme: Theme, limit: float | None
) -> _Header:
    """Lay out the header. Badge, shape and word sit beside the name, else under it."""
    t = theme.type
    extra = grow(facts)
    name_w = _tw(title, HEADING, t.label, 600)
    badge_w = _tw(facts.badge, CAPTION, t.name) if facts.badge else 0.0
    status_w = SHAPE + 4 + _tw(facts.status, CAPTION, t.name) if facts.status else 0.0
    right = (16 + badge_w if facts.badge else 0.0) + (8 + status_w if facts.status else 0.0)
    full_w = name_x + name_w + right + NAME_X
    if limit is None or full_w <= limit:
        return _Header((title,), True, (), False, HEAD + extra, full_w)
    # design: open. A name wider than the node may be breaks into lines. It is never cut
    names = tuple(wrap(title, limit - name_x - NAME_X, HEADING, t.label, 600))
    below = tuple(wrap(facts.badge, limit - 2 * NAME_X, CAPTION, t.name)) if facts.badge else ()
    lines = len(names) - 1 + len(below) + (1 if facts.status else 0)
    w = max(
        [name_x + _tw(n, HEADING, t.label, 600) + NAME_X for n in names]
        + [2 * NAME_X + _tw(b, CAPTION, t.name) for b in below]
        + [2 * NAME_X + status_w]
    )
    return _Header(names, False, below, bool(facts.status), HEAD + extra + LABEL_STEP * lines, w)


def _size(row: Row, facts: NodeFacts) -> str:
    """The printed size: ``1`` for a row reduced to length one, else the size or ``?``.

    A size that documentation states prints with ``*``.
    """
    mark = facts.marks.get(row.id)
    if mark is not None and mark.entry == "↓":
        return "1"
    if row.id in facts.stars:
        return f"{row.size_text} {STAR}"
    return row.size_text


def _family(line: StepLine, theme: Theme) -> str:
    """Records and the weights line name keys and rows: ``name``. Step text is prose: ``label``.

    No type preset is defined for step text. It takes the preset of the pill
    label above it, so a pill and its lines read as one block in every theme.
    """
    return theme.type.name if line.kind in ("record", "weights") else theme.type.label


def _line_text(line: StepLine) -> str:
    return f"{line.kind}  {line.text}" if line.kind in ("warn", "fail") else line.text


def _line_width(line: StepLine, theme: Theme) -> float:
    lead = (WARN_TEXT if line.kind in STATUS_LINES else 0.0) + line.indent
    family = _family(line, theme)
    if "$" in line.text:
        width, _ = typeset_line(_line_text(line), CAPTION, theme.colors.ink, family)
        return lead + width
    return lead + _tw(_line_text(line), CAPTION, family)


def _wrapped(
    lines: tuple[StepLine, ...], limit: float | None, theme: Theme
) -> tuple[StepLine, ...]:
    """Break lines wider than ``limit`` into balanced lines. Nothing is dropped.

    A line that holds notation is never broken: a formula is one unit. The
    later parts of a ``needs`` line hang 12 px in, so they read as the rest of
    the condition and never as a new one.
    """
    if limit is None:
        return lines
    out: list[StepLine] = []
    for line in lines:
        family = _family(line, theme)
        lead = WARN_TEXT if line.kind in STATUS_LINES else 0.0
        room = max(limit - LINE_X - lead, 80.0)
        if any(math for _, math in split_notation(line.text)):
            out.append(line)  # design: open. A line with notation stays one line
            continue
        if line.kind in ("warn", "fail"):
            word = _tw(f"{line.kind}  ", CAPTION, family)
            parts = balanced(line.text, room - word, CAPTION, family)
            out.append(StepLine(line.kind, parts[0]))
            out.extend(StepLine("warn_more", p) for p in parts[1:])
            continue
        parts = balanced(line.text, room, CAPTION, family)
        if line.kind == "needs" and len(parts) > 1:
            parts = balanced(line.text, room - HANG, CAPTION, family)
            out.append(StepLine(line.kind, parts[0]))
            out.extend(StepLine(line.kind, p, HANG) for p in parts[1:])
            continue
        out.extend(StepLine(line.kind, p) for p in parts)
    return tuple(out)


def _draw_line(
    g: Group, line: StepLine, y: float, theme: Theme, dimmed: bool, x: float = LINE_X
) -> None:
    c = theme.colors
    family = _family(line, theme)
    if line.kind in ("warn", "fail"):
        status_mark(g, x + SHAPE / 2, y - 4, line.kind, theme, r=SHAPE / 2)
        spans = [Span(f"{line.kind}  ", fill=c.ink), Span(line.text, fill=c.ink)]
        g.text(x + WARN_TEXT, y, spans, size=CAPTION, fill=c.ink, family=family)
        return
    if line.kind == "warn_more":
        g.text(x + WARN_TEXT, y, line.text, size=CAPTION, fill=c.ink, family=family)
        return
    quiet = line.kind in ("op", "record") or dimmed
    fill = c.muted if quiet else c.ink
    x += line.indent
    if any(math for _, math in split_notation(line.text)):
        sub = g.group(role="notation", dx=x, dy=y)
        for item in typeset_line(line.text, CAPTION, fill, family)[1]:
            sub.add(item)
        return
    text = "".join(piece for piece, _ in split_notation(line.text))
    g.text(x, y, text, size=CAPTION, fill=fill, family=family)


def _folded(g: Group, w: float, h: float, r: float, *, fill: str, stroke: str, sw: float) -> None:
    """The frame of an external node: a table with an 8 px folded top-right corner."""
    f = FOLD
    d = (
        f"M{r:.2f},0 L{w - f:.2f},0 L{w:.2f},{f:.2f} L{w:.2f},{h - r:.2f} "
        f"Q{w:.2f},{h:.2f} {w - r:.2f},{h:.2f} "
        f"L{r:.2f},{h:.2f} Q0,{h:.2f} 0,{h - r:.2f} L0,{r:.2f} Q0,0 {r:.2f},0 Z"
    )
    g.path(d, fill=fill, stroke=stroke, sw=sw, cap=None)
    g.path(f"M{w - f:.2f},0 L{w - f:.2f},{f:.2f} L{w:.2f},{f:.2f}", stroke=stroke, sw=sw, cap=None)


def grow(facts: NodeFacts) -> float:
    """Extra height of a pill or a table header for the lines beyond four at one end."""
    return SLOT * max(0, facts.slots - SLOTS_FREE)


def balanced(text: str, width: float, size: float, family: str) -> list[str]:
    """Break text into the fewest lines that fit ``width``, as even as they can be.

    The narrowest width that keeps the same number of lines is used, so the
    last line is never a lone word when a more even break exists. A line
    breaks between words only: an identifier such as ``global_consumption_
    calculation`` is never split at ``_``, and the line grows to hold it, up
    to the widest caption (critic C3, item 21).
    """
    widest = max((text_width(w, size, family) for w in text.split()), default=0.0)
    widest = min(widest, max(width, CAPTION_CAP))  # a word wider than a caption still breaks
    width = max(width, widest)
    lines = wrap(text, width, size, family)
    if len(lines) < 2:
        return lines
    lo, hi = max(width / len(lines), widest), width
    for _ in range(14):
        mid = (lo + hi) / 2
        if len(wrap(text, mid, size, family)) == len(lines):
            hi = mid
        else:
            lo = mid
    return wrap(text, hi, size, family)
