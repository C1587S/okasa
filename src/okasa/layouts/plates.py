"""Plate stacks: one stack of plates per stage and variant.

Every dimension of the set has a fixed slot in the stack. A present dimension is
a filled plate in its role colour. An absent dimension is a ghost plate. A
dimension that a variant adds relative to the baseline gets a heavy outline and
a plus mark. A removed dimension gets a minus mark at its ghost. Operations sit
on the connectors between the stage columns.
"""

from __future__ import annotations

import math
from collections.abc import Set
from dataclasses import dataclass

from okasa.layouts import Layout, register
from okasa.scene import sheet
from okasa.scene.parts import (
    SIZE,
    dim_color,
    dim_ink,
    footer,
    fork_path,
    index_letters,
    legend,
    op_symbol,
    paragraph,
    title_block,
)
from okasa.scene.primitives import Canvas, Scene, Span
from okasa.scene.text import text_width, wrap
from okasa.semantics.model import Dim, NodeView, VariantSetModel, VariantView
from okasa.themes import Theme

MARGIN = 32.0
PAD_L = 20.0  # room after a stack for its marks
PAD_R = 14.0  # room before the next stack, with the index letters
LETTER_GAP = 3.0  # distance of an index letter from its plate
CONNECT_GAP = 12.0  # the connector ends this far before a stack
FAN = 40.0  # width of the fan out from the shared input
OP_GAP = 6.0
KEY_PITCH = 14.0  # slot pitch of the labelled key stack
ROW_GAP = 30.0
SMALL = SIZE["small"]
LINE = SMALL * 1.35
NOT_ADDITIVE = "pointwise, not additive"
SKIPPED = "skipped"
MOVED = "moved"
TITLE_ROW = 620.0  # the inner width where the title block keeps its badge on the title row
SCALES = (1.0, 0.9, 0.8, 0.7, 0.6)
NONE: frozenset[str] = frozenset()


@dataclass(frozen=True)
class _Geo:
    """Geometry of one plate stack. All slots share it."""

    pw: float  # front width of a plate
    sk: float  # horizontal skew of the top face
    pitch: float  # vertical step between slots

    @property
    def depth(self) -> float:
        return self.pitch * 0.6

    @property
    def edge(self) -> float:
        return self.pitch * 0.24

    @property
    def width(self) -> float:
        return self.pw + self.sk

    def height(self, slots: int) -> float:
        return max(0, slots - 1) * self.pitch + self.depth + self.edge

    def mid(self, slot: int) -> float:
        """Vertical centre of a slot, relative to the top of the stack."""
        return slot * self.pitch + (self.depth + self.edge) / 2


@dataclass(frozen=True)
class _OpItem:
    """An operation in a gap. A skipped one belongs to the baseline only.

    A moved one is the variant's own, at another stage than in the baseline.
    """

    node: NodeView
    skipped: bool
    moved: bool = False

    @property
    def width(self) -> float:
        symbol = self.node.symbol
        size = 16.0 if len(symbol) <= 1 else 14.0
        w = 2 * max(14.0, text_width(symbol, size, "serif") / 2 + 6)
        if self.skipped:
            return max(w, text_width(SKIPPED, SMALL) + 4)
        if self.moved:
            w = max(w, text_width(MOVED, SMALL) + 4)
        if _warns(self.node):
            return max(w, text_width(NOT_ADDITIVE, SMALL) + 4)
        return w


@dataclass(frozen=True)
class _Frame:
    """Measures of one layout attempt."""

    geo: _Geo
    gaps: tuple[float, ...]  # width before the stack of each stage


@dataclass(frozen=True)
class _Wide:
    """Horizontal positions of the wide layout."""

    key_x: float
    xs: dict[int, float]  # left edge of the stack of each column
    gap_left: dict[int, float]
    right: float  # right edge of the stacks and their marks


def _is_quantile(node: NodeView) -> bool:
    notes = " ".join(node.spec.notes).lower()
    return "Q" in node.symbol or "not additive" in notes


def _warns(node: NodeView) -> bool:
    """True when a note of the operation says that its result is not additive."""
    return any("not additive" in note.lower() for note in node.spec.notes)


def _letters(dims: list[Dim]) -> dict[str, str]:
    """Index letter of each dimension. Shared with the other comparison layouts."""
    return index_letters(dims)


def _row_ops(model: VariantSetModel, variant: VariantView, stage_id: str) -> list[_OpItem]:
    """Operations into a stage, with the skipped baseline operations in place.

    An operation that the baseline has at another stage is drawn where the variant has it,
    marked as moved. It leaves no ghost behind: it is not skipped.
    """
    base = list(model.variant(model.baseline).stage_ops.get(stage_id, ()))
    order = {n.id: i for i, n in enumerate(base)}
    moved = {n.id for n in model.moved(variant.id, stage_id)}
    items = [_OpItem(n, False, n.id in moved) for n in variant.stage_ops.get(stage_id, ())]
    for node in model.skipped(variant.id, stage_id):
        later = [
            k
            for k, it in enumerate(items)
            if it.node.id in order and order[it.node.id] > order[node.id]
        ]
        items.insert(later[0] if later else len(items), _OpItem(node, True))
    return items


def _items_width(items: list[_OpItem]) -> float:
    if not items:
        return 0.0
    return sum(it.width for it in items) + OP_GAP * (len(items) - 1)


def _name_lines(dims: list[Dim], theme: Theme, max_width: float) -> list[list[Span]]:
    """Print dimension names in role colours, broken into lines that fit."""
    lines: list[list[Span]] = [[]]
    width = 0.0
    sep = text_width(" · ", SMALL, "mono", 600)
    for dim in dims:
        w = text_width(dim.name, SMALL, "mono", 600)
        if lines[-1] and width + sep + w > max_width:
            lines.append([])
            width = 0.0
        if lines[-1]:
            lines[-1].append(Span(" · ", fill=theme.colors.muted))
            width += sep
        lines[-1].append(Span(dim.name, fill=dim_ink(theme, dim)))
        width += w
    return lines


def _lines_width(lines: list[list[Span]]) -> float:
    return max(
        (sum(text_width(s.text, SMALL, "mono", 600) for s in line) for line in lines), default=0.0
    )


@register("plates")
class Plates(Layout):
    """Plate stacks: one stack per stage and variant, one plate per dimension slot.

    The ``blueprint`` family sets the stage headings in capitals and adds the title block.
    """

    supports = {"variants"}
    families = frozenset({"blueprint"})
    options = {"legend": True, "plate": 13.0}

    # ------------------------------------------------------------------ measures

    def _frame(self, model: VariantSetModel, scale: float) -> _Frame:
        geo = _Geo(58.0 * scale, 24.0 * scale, max(5.0, float(self.opt["plate"])))
        gaps: list[float] = []
        for j, stage in enumerate(model.stages):
            widest = max(_items_width(_row_ops(model, v, stage.id)) for v in model.variants)
            if widest == 0 and j == 0:
                gaps.append(0.0)
            else:
                gaps.append(PAD_L + PAD_R + max(widest + 20.0 * scale, 24.0 * scale + 4))
        return _Frame(geo, tuple(gaps))

    def _shared_input(self, model: VariantSetModel) -> bool:
        first = model.stages[0].id
        names = {tuple(d.name for d in v.dims_at(first)) for v in model.variants}
        has_ops = any(v.stage_ops.get(first) for v in model.variants)
        has_node = all(v.stage_nodes.get(first) is not None for v in model.variants)
        return len(names) == 1 and not has_ops and has_node and len(model.stages) > 1

    def _last_dims(self, model: VariantSetModel, variant: VariantView) -> list[Dim]:
        """Dimensions at the last stage that the variant has, in slot order."""
        for stage in reversed(model.stages):
            present = {d.name for d in variant.dims_at(stage.id)}
            if present:
                return [d for d in model.dims if d.name in present]
        return []

    def _wide_positions(
        self, frame: _Frame, cols: list[int], shared: bool, names_w: float
    ) -> _Wide:
        geo = frame.geo
        key_x = MARGIN + names_w + 10
        x = key_x + geo.width + 6
        xs: dict[int, float] = {}
        gap_left: dict[int, float] = {}
        for k, j in enumerate(cols):
            gap_left[j] = x
            gap = frame.gaps[j]
            if k == 0:
                gap = gap - PAD_L + FAN if shared else gap + 18.0
            xs[j] = x + gap
            x = xs[j] + geo.width
        return _Wide(key_x, xs, gap_left, x + PAD_L)

    def _narrow_frame(self, model: VariantSetModel, inner: float) -> tuple[_Frame, int]:
        """Shrink first, then wrap the stages into lines of equal length."""
        n = len(model.stages)
        for per_line in range(n, 0, -1):
            for scale in SCALES:
                frame = self._frame(model, scale)
                widest = max(
                    sum(frame.gaps[j] + frame.geo.width for j in range(i, min(n, i + per_line)))
                    for i in range(0, n, per_line)
                )
                if widest <= inner:
                    lines = math.ceil(n / per_line)
                    return self._frame(model, scale), math.ceil(n / lines)
        return self._frame(model, 0.5), 1

    # ------------------------------------------------------------------ build

    def build(self, model: VariantSetModel, *, detail: str, theme: Theme) -> Scene:
        full = detail == "full"
        scene = Scene(theme=theme, title=model.title)
        shared = self._shared_input(model)
        n_stages = len(model.stages)
        slots = len(model.dims)
        names_w = (
            max((text_width(d.name, SMALL, "mono", 600) for d in model.dims), default=40.0) + 8
        )
        cols = list(range(1, n_stages)) if shared else list(range(n_stages))
        end_w = max(
            _lines_width(_name_lines(self._last_dims(model, v), theme, 1e9)) for v in model.variants
        )

        wide: _Wide | None = None
        frame = self._frame(model, 1.0)
        for scale in SCALES:
            frame = self._frame(model, scale)
            wide = self._wide_positions(frame, cols, shared, names_w)
            if self.width is None or wide.right + end_w + MARGIN <= self.width:
                break
        else:
            wide = None
        per_line = n_stages
        if wide is not None:
            width = wide.right + end_w + MARGIN
            if self.width:  # room for the badge beside the title, as the target allows
                width = max(width, min(float(self.width), TITLE_ROW + 2 * MARGIN))
        else:
            assert self.width is not None
            frame, per_line = self._narrow_frame(model, self.width - 2 * MARGIN)
            width = self.width
        inner = width - 2 * MARGIN
        key_pitch = max(KEY_PITCH, frame.geo.pitch)

        y = title_block(scene, model, theme, x=MARGIN, y=40, width=inner, detail=detail)
        if wide is not None:
            y = self._draw_wide(
                scene, model, theme, frame, wide, cols, shared, names_w, key_pitch, y, full
            )
            y = self._op_key(scene, model, theme, MARGIN, y + 8, inner, full)
        else:
            y = self._draw_narrow(scene, model, theme, frame, per_line, inner, y, full)
            y = self._narrow_key(scene, model, theme, key_pitch, names_w, y, inner, full)
        if self.opt["legend"]:
            y = self._legend(scene, model, theme, y + 6, inner)
        if theme.family in self.families:
            y = sheet.place(scene, theme, model, None, MARGIN, y, inner)
        y = footer(scene, model, theme, x=MARGIN, y=y + 10, width=inner, detail=detail)
        scene.width, scene.height = float(math.ceil(width)), float(math.ceil(y + 16))
        scene.desc = (
            f"Plate stacks of {model.title}: {len(model.variants)} variants over "
            f"{n_stages} stages, one plate for each of {slots} dimensions."
        )
        return scene

    # ------------------------------------------------------------------ pieces

    def _plate(
        self, g: Canvas, theme: Theme, geo: _Geo, x: float, y: float, dim: Dim, state: str
    ) -> None:
        """Draw one plate. ``state`` is present, added or ghost."""
        c = theme.colors
        d, e = geo.depth, geo.edge
        if state == "ghost":
            g.polygon(
                [(x, y + d), (x + geo.pw, y + d), (x + geo.width, y), (x + geo.sk, y)],
                stroke=c.edge,
                sw=1.0,
                dash="1.5 2.5",
                opacity=0.55,
            )
            return
        g.polygon(
            [
                (x, y + d),
                (x + geo.sk, y),
                (x + geo.width, y),
                (x + geo.width, y + e),
                (x + geo.pw, y + d + e),
                (x, y + d + e),
            ],
            fill=dim_color(theme, dim),
            stroke=c.ink,
            sw=2.2 if state == "added" else 0.8,
        )
        g.line(x, y + d, x + geo.pw, y + d, stroke=c.ink, sw=0.8)
        g.line(x + geo.pw, y + d, x + geo.width, y, stroke=c.ink, sw=0.8)

    def _mark(self, g: Canvas, theme: Theme, cx: float, cy: float, plus: bool, name: str) -> None:
        """Draw a plus or minus mark. Its group data hold the mark and its box centre."""
        c = theme.colors
        m = g.group(role="mark", title=f"{'added' if plus else 'removed'}: {name}")
        r = 4.0 if plus else 3.0
        m.data["mark"] = "+" if plus else "−"
        m.line(cx - r, cy, cx + r, cy, stroke=c.ink, sw=1.8)
        if plus:
            m.line(cx, cy - r, cx, cy + r, stroke=c.ink, sw=1.8)

    def _stack(
        self,
        parent: Canvas,
        model: VariantSetModel,
        theme: Theme,
        geo: _Geo,
        x: float,
        y: float,
        present: Set[str],
        added: Set[str] = NONE,
        removed: Set[str] = NONE,
    ) -> None:
        letters = _letters(list(model.dims))
        for i, dim in enumerate(model.dims):
            top = y + i * geo.pitch
            mark_y = y + geo.mid(i)
            if dim.name in present:
                state = "added" if dim.name in added else "present"
                self._plate(parent, theme, geo, x, top, dim, state)
                parent.text(
                    x - LETTER_GAP,
                    mark_y + 4,
                    letters[dim.name],
                    size=SMALL,
                    fill=dim_ink(theme, dim),
                    family="mono",
                    weight=600,
                    anchor="end",
                )
                if dim.name in added:
                    self._mark(parent, theme, x + geo.width + 6, mark_y, True, dim.name)
            else:
                self._plate(parent, theme, geo, x, top, dim, "ghost")
                if dim.name in removed:
                    # neighbouring minus marks alternate sideways so they never read as "="
                    shift = 8.0 if i % 2 else 0.0
                    self._mark(parent, theme, x + geo.width + 6 + shift, mark_y, False, dim.name)

    def _cell(
        self,
        scene: Scene,
        model: VariantSetModel,
        theme: Theme,
        geo: _Geo,
        variant: VariantView,
        stage_id: str,
        x: float,
        y: float,
    ) -> None:
        node = variant.stage_nodes.get(stage_id)
        if node is None:
            return
        g = scene.group(node=f"{variant.id}/{node.id}", role="node", title=node.label)
        self._stack(
            g,
            model,
            theme,
            geo,
            x,
            y,
            {d.name for d in variant.dims_at(stage_id)},
            set(model.added(variant.id, stage_id)),
            set(model.removed(variant.id, stage_id)),
        )

    def _ops(
        self,
        scene: Scene,
        model: VariantSetModel,
        theme: Theme,
        variant: VariantView,
        stage_id: str,
        lx: float,
        rx: float,
        cy: float,
    ) -> None:
        """Draw the connector and the operations of one gap between ``lx`` and ``rx``."""
        c = theme.colors
        scene.line(lx, cy, rx, cy, stroke=c.edge, sw=1.2)
        items = _row_ops(model, variant, stage_id)
        x = (lx + rx) / 2 - _items_width(items) / 2
        for it in items:
            w = it.width
            cx = x + w / 2
            if it.skipped:
                g = scene.group(role="skipped", title=f"skipped: {it.node.label}")
                g.rect(cx - 15, cy - 15, 30, 30, fill=c.canvas, rx=15)
                op_symbol(g, cx, cy, it.node.symbol, theme, dashed=True)
                g.line(cx - 10, cy + 10, cx + 10, cy - 10, stroke=c.ink, sw=1.2)
                g.text(cx, cy + 29, SKIPPED, size=SMALL, fill=c.muted, anchor="middle", italic=True)
            else:
                g = scene.group(node=f"{variant.id}/{it.node.id}", role="node", title=it.node.label)
                op_symbol(g, cx, cy, it.node.symbol, theme)
                below = cy + 29
                if it.moved:
                    g.text(cx, below, MOVED, size=SMALL, fill=c.ink, anchor="middle", italic=True)
                    below += LINE
                if _warns(it.node):
                    g.text(
                        cx,
                        below,
                        NOT_ADDITIVE,
                        size=SMALL,
                        fill=c.muted,
                        anchor="middle",
                        italic=True,
                    )
            x += w + OP_GAP

    def _label_plan(
        self, variant: VariantView, width: float, full: bool, stacked: bool
    ) -> tuple[list[str], list[str], bool]:
        """Wrap the label and its note. Return both, and whether the note sits beside."""
        lines = wrap(variant.label.upper(), width * 0.85, SMALL, "sans", 600) or [""]
        if not (full and variant.note):
            return lines, [], False
        label_w = text_width(lines[0], SMALL, "sans", 600, 0.08)
        beside = not stacked and len(lines) == 1 and width - label_w - 12 >= 120
        room = width - label_w - 12 if beside else width
        return lines, wrap(variant.note, room, SMALL), beside

    def _label(
        self,
        scene: Scene,
        theme: Theme,
        variant: VariantView,
        x: float,
        y: float,
        width: float,
        full: bool,
        stacked: bool,
    ) -> float:
        """Draw the variant label and its note. Return the next free baseline."""
        c = theme.colors
        lines, note, beside = self._label_plan(variant, width, full, stacked)
        ty = y
        for line in lines:
            scene.text(x, ty, line, size=SMALL, fill=c.ink, weight=600, letter_spacing=0.08)
            ty += LINE
        nx = x + text_width(lines[0], SMALL, "sans", 600, 0.08) + 12 if beside else x
        ny = y if beside else ty
        for line in note:
            scene.text(nx, ny, line, size=SMALL, fill=c.muted)
            ny += LINE
        return max(ty, ny)

    def _label_height(self, variant: VariantView, width: float, full: bool) -> float:
        lines, note, beside = self._label_plan(variant, width, full, False)
        if beside:
            return max(len(lines), len(note)) * LINE
        return (len(lines) + len(note)) * LINE

    def _headings(
        self,
        scene: Scene,
        theme: Theme,
        titles: list[str],
        xs: list[float],
        geo: _Geo,
        room: float,
        y: float,
    ) -> float:
        """Draw stage headings centred over their stacks. Return the y below them."""
        bottom = y
        for title, x in zip(titles, xs, strict=True):
            ty = y
            if theme.family in self.families:
                title = sheet.capitalise(title)
            for line in wrap(title, room, SMALL, "sans", 600):
                scene.text(
                    x + geo.width / 2,
                    ty,
                    line,
                    size=SMALL,
                    fill=theme.colors.muted,
                    weight=600,
                    anchor="middle",
                )
                ty += LINE
            bottom = max(bottom, ty)
        return bottom

    def _key_stack(
        self,
        canvas: Canvas,
        model: VariantSetModel,
        theme: Theme,
        geo: _Geo,
        x: float,
        y: float,
        present: Set[str],
        side: str,
    ) -> None:
        """Draw the labelled stack. Names sit left of the stack or right of it."""
        self._stack(canvas, model, theme, geo, x, y, present)
        for i, dim in enumerate(model.dims):
            on = dim.name in present
            fill = dim_ink(theme, dim) if on else theme.colors.muted
            weight = 600 if on else 400
            ty = y + geo.mid(i) + 4
            if side == "left":
                canvas.text(
                    x - 18,
                    ty,
                    dim.name,
                    size=SMALL,
                    fill=fill,
                    family="mono",
                    weight=weight,
                    anchor="end",
                )
            else:
                canvas.text(
                    x + geo.width + 10,
                    ty,
                    dim.name,
                    size=SMALL,
                    fill=fill,
                    family="mono",
                    weight=weight,
                )

    # ------------------------------------------------------------------ wide

    def _draw_wide(
        self,
        scene: Scene,
        model: VariantSetModel,
        theme: Theme,
        frame: _Frame,
        wide: _Wide,
        cols: list[int],
        shared: bool,
        names_w: float,
        key_pitch: float,
        y0: float,
        full: bool,
    ) -> float:
        c = theme.colors
        geo = frame.geo
        slots = len(model.dims)
        key_geo = _Geo(geo.pw, geo.sk, key_pitch)
        key_h = key_geo.height(slots)
        first_stage = model.stages[0].id
        col0 = wide.xs[cols[0]]

        titles = [model.stages[j].title for j in cols]
        xs = [wide.xs[j] for j in cols]
        titles.insert(0, model.stages[0].title if shared else "slots")
        xs.insert(0, wide.key_x)
        min_gap = min((frame.gaps[j] for j in cols if frame.gaps[j] > 0), default=40.0)
        y = self._headings(scene, theme, titles, xs, geo, geo.width + min_gap - 6, y0 + 12)
        rows_top = y + 12

        row_h = geo.height(slots)
        room = wide.right - col0
        zones = [self._label_height(v, room, full) + 10 for v in model.variants]
        mids, at = [], rows_top
        for zone in zones:
            mids.append(at + zone + row_h / 2)
            at += zone + row_h + ROW_GAP
        # the key stands level with the middle of the two rows it forks into
        key_top = max(rows_top, (mids[0] + mids[-1]) / 2 - key_h / 2)

        base = model.variant(model.baseline)
        if shared:
            node = base.stage_nodes.get(first_stage)
            holder: Canvas = scene
            if node is not None:
                holder = scene.group(node=f"{base.id}/{node.id}", role="node", title=node.label)
            present = {d.name for d in base.dims_at(first_stage)}
            self._key_stack(holder, model, theme, key_geo, wide.key_x, key_top, present, "left")
        else:
            everything = {d.name for d in model.dims}
            self._key_stack(scene, model, theme, key_geo, wide.key_x, key_top, everything, "left")
        key_mid = key_top + key_h / 2
        key_right = wide.key_x + geo.width + 6

        ry = rows_top
        low = 0.0  # the lowest word under an operation, so the key below keeps clear of it
        for v, zone in zip(model.variants, zones, strict=True):
            self._label(scene, theme, v, col0, ry + 11, room, full, False)
            cell_y = ry + zone
            mid = cell_y + row_h / 2
            words = max(
                (
                    1 if it.skipped else int(it.moved) + int(_warns(it.node))
                    for j in cols
                    for it in _row_ops(model, v, model.stages[j].id)
                ),
                default=0,
            )
            if words:
                low = max(low, mid + 29 + 4 + (words - 1) * LINE)
            if shared:
                node0 = v.stage_nodes.get(first_stage)
                g: Canvas = scene
                if node0 is not None and v.id != base.id:
                    g = scene.group(node=f"{v.id}/{node0.id}", role="node", title=node0.label)
                g.path(fork_path(key_right, key_mid, key_right + FAN, mid), stroke=c.edge, sw=1.2)
            for k, j in enumerate(cols):
                if frame.gaps[j] > 0:
                    lx = wide.gap_left[j] + (FAN if shared and k == 0 else PAD_L)
                    self._ops(
                        scene,
                        model,
                        theme,
                        v,
                        model.stages[j].id,
                        lx,
                        wide.xs[j] - CONNECT_GAP,
                        mid,
                    )
                self._cell(scene, model, theme, geo, v, model.stages[j].id, wide.xs[j], cell_y)
            lines = _name_lines(self._last_dims(model, v), theme, 1e9)
            if lines and lines[0]:
                scene.text(wide.right, mid + 4, lines[0], size=SMALL, family="mono", weight=600)
            ry += zone + row_h + ROW_GAP
        return max(ry - ROW_GAP, rows_top + key_h, low + 4)

    # ------------------------------------------------------------------ narrow

    def _draw_narrow(
        self,
        scene: Scene,
        model: VariantSetModel,
        theme: Theme,
        frame: _Frame,
        per_line: int,
        inner: float,
        y: float,
        full: bool,
    ) -> float:
        c = theme.colors
        geo = frame.geo
        h = geo.height(len(model.dims))
        n = len(model.stages)
        min_gap = min((g for g in frame.gaps if g > 0), default=40.0)
        room = geo.width + min_gap - 6
        for v in model.variants:
            y = self._label(scene, theme, v, MARGIN, y + 11, inner, full, True) + 6
            for start in range(0, n, per_line):
                js = list(range(start, min(n, start + per_line)))
                x = MARGIN
                xs: dict[int, float] = {}
                for j in js:
                    xs[j] = x + frame.gaps[j]
                    x = xs[j] + geo.width
                titles = [model.stages[j].title for j in js]
                top = self._headings(scene, theme, titles, [xs[j] for j in js], geo, room, y) + 2
                mid = top + h / 2
                for j in js:
                    gx = xs[j] - frame.gaps[j]
                    if frame.gaps[j] > 0:
                        lx = gx + PAD_L
                        if j == start and start > 0:
                            scene.line(
                                gx + 2, mid, gx + PAD_L + 6, mid, stroke=c.edge, sw=1.2, dash="1 3"
                            )
                            lx = gx + PAD_L + 6
                        self._ops(
                            scene, model, theme, v, model.stages[j].id, lx, xs[j] - CONNECT_GAP, mid
                        )
                    self._cell(scene, model, theme, geo, v, model.stages[j].id, xs[j], top)
                if start + per_line < n:
                    scene.line(x + 4, mid, x + PAD_L + 4, mid, stroke=c.edge, sw=1.2, dash="1 3")
                y = top + h + 14
            dims = self._last_dims(model, v)
            one = _name_lines(dims, theme, 1e9)
            if x + PAD_L + _lines_width(one) <= MARGIN + inner:
                scene.text(x + PAD_L, mid + 4, one[0], size=SMALL, family="mono", weight=600)
            else:
                for line in _name_lines(dims, theme, inner):
                    scene.text(MARGIN, y, line, size=SMALL, family="mono", weight=600)
                    y += LINE
            y += 14
        return y

    def _narrow_key(
        self,
        scene: Scene,
        model: VariantSetModel,
        theme: Theme,
        key_pitch: float,
        names_w: float,
        y: float,
        inner: float,
        full: bool,
    ) -> float:
        """Slot key at the bottom. The operation key goes beside it when there is room."""
        c = theme.colors
        scene.line(MARGIN, y - 6, MARGIN + inner, y - 6, stroke=c.hair, sw=1)
        scene.text(
            MARGIN, y + 12, "Dimension slots, top to bottom", size=SMALL, fill=c.muted, weight=600
        )
        geo = _Geo(40.0, 16.0, key_pitch)
        top = y + 22
        everything = {d.name for d in model.dims}
        self._key_stack(scene, model, theme, geo, MARGIN, top, everything, "right")
        bottom = top + geo.height(len(model.dims))
        entries_x = MARGIN + geo.width + 10 + names_w + 28
        room = MARGIN + inner - entries_x
        if room >= 230:
            end = self._op_key(scene, model, theme, entries_x, top - 8, room, full, rule=False)
            return max(bottom, end) + 8
        return self._op_key(scene, model, theme, MARGIN, bottom + 6, inner, full, rule=False) + 4

    # ------------------------------------------------------------------ keys

    def _op_entries(self, model: VariantSetModel) -> list[tuple[NodeView, str]]:
        """Key entries by symbol, label and notes. Each carries the variants it applies to.

        The variants are named only when the symbol has several entries and the entry
        does not apply to all variants that use the symbol.
        """
        seen: dict[tuple[str, str, tuple[str, ...]], tuple[NodeView, list[str]]] = {}
        users: dict[str, set[str]] = {}
        for v in model.variants:
            for stage in model.stages:
                for node in v.stage_ops.get(stage.id, ()):
                    key = (node.symbol, node.label, tuple(node.spec.notes))
                    entry = seen.setdefault(key, (node, []))
                    if v.label not in entry[1]:
                        entry[1].append(v.label)
                    users.setdefault(node.symbol, set()).add(v.label)
        out: list[tuple[NodeView, str]] = []
        for (symbol, _, _), (node, labels) in seen.items():
            partial = len(labels) < len(users[symbol])
            out.append((node, ", ".join(labels) if partial else ""))
        return out

    def _op_key(
        self,
        scene: Scene,
        model: VariantSetModel,
        theme: Theme,
        x: float,
        y: float,
        width: float,
        full: bool,
        rule: bool = True,
    ) -> float:
        """Key of operation symbols. In minimal detail only the quantile note stays."""
        c = theme.colors
        entries = self._op_entries(model)
        if not full:
            entries = [e for e in entries if _is_quantile(e[0])]
        if not entries:
            return y
        if rule:
            scene.line(x, y, x + width, y, stroke=c.hair, sw=1)
        y += 22
        g = scene.group(role="legend")
        sym_w = 46.0
        cols = max(1, int((width + 20) // 270))
        col_w = (width - (cols - 1) * 20) / cols
        text_w = col_w - sym_w - 6
        row_top = y
        row_bottom = y
        for i, (node, applies) in enumerate(entries):
            col = i % cols
            if col == 0 and i:
                row_top = row_bottom + 8
                row_bottom = row_top
            ex = x + col * (col_w + 20)
            op_symbol(g, ex + sym_w / 2, row_top - 4, node.symbol, theme)
            ty = row_top
            tx = ex + sym_w + 6
            if full:
                ty = paragraph(g, tx, ty, node.label, text_w, size=SMALL, fill=c.ink)
                for note in node.spec.notes:
                    if "not additive" not in note.lower():
                        ty = paragraph(g, tx, ty, note, text_w, size=SMALL, fill=c.muted)
            if applies:
                ty = paragraph(g, tx, ty, applies, text_w, size=SMALL, fill=c.muted, weight=600)
            if _is_quantile(node):
                ty = paragraph(
                    g, tx, ty, NOT_ADDITIVE, text_w, size=SMALL, fill=c.muted, italic=True
                )
            row_bottom = max(row_bottom, ty, row_top + 22)
        return row_bottom + 4

    def _legend(
        self, scene: Scene, model: VariantSetModel, theme: Theme, y: float, inner: float
    ) -> float:
        """Key of the marks, then the roles."""
        c = theme.colors
        scene.line(MARGIN, y, MARGIN + inner, y, stroke=c.hair, sw=1)
        y += 20
        base = model.variant(model.baseline).label
        g = scene.group(role="legend")
        geo = _Geo(18.0, 8.0, 9.0)
        items = [
            ("ghost", "dimension absent"),
            ("plus", f"added, compared with {base}"),
            ("minus", f"removed, compared with {base}"),
        ]
        if any(model.moved(v.id, s.id) for v in model.variants for s in model.stages):
            items.append(("move", f"an operation of {base} at another position"))
        if any(model.skipped(v.id, s.id) for v in model.variants for s in model.stages):
            items.append(("skip", f"skipped, an operation of {base} that this variant lacks"))
        x = MARGIN
        extra = 0.0
        dummy = model.dims[0]
        for kind, text in items:
            lines = wrap(text, max(60.0, inner - 48 - 18), SMALL)
            w = 48 + max(text_width(t, SMALL) for t in lines) + 18
            if x > MARGIN and x + w > MARGIN + inner:
                x, y = MARGIN, y + extra + LINE + 8
                extra = 0.0
            top = y - 9
            if kind == "plus":
                self._plate(g, theme, geo, x + 2, top, dummy, "added")
                self._mark(g, theme, x + 36, top + geo.mid(0), True, "legend")
            elif kind == "skip":
                op_symbol(g, x + 12, y - 4, "f", theme, r=9.0, dashed=True)
            elif kind == "move":
                g.text(x + 2, y, MOVED, size=SMALL, fill=c.ink, italic=True)
            else:
                self._plate(g, theme, geo, x + 2, top, dummy, "ghost")
                if kind == "minus":
                    self._mark(g, theme, x + 36, top + geo.mid(0), False, "legend")
            for k, line in enumerate(lines):
                g.text(x + 48, y + k * LINE, line, size=SMALL, fill=c.muted)
            extra = max(extra, (len(lines) - 1) * LINE)
            x += w
        return legend(scene, MARGIN, y + extra + LINE + 10, model.dims, theme, inner)
