"""Tensor network: each tensor is a node and each dimension is one leg.

A leg keeps its direction in every cell. A dimension that the baseline has and
the variant lacks is a dashed ghost leg. A dimension that the variant adds is a
heavier leg with a dot. Operations sit on the connector between stages.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, field

from okasa.layouts import Layout, register
from okasa.scene import sheet
from okasa.scene.notation import note_paragraph, report
from okasa.scene.parts import (
    SIZE,
    dim_color,
    dim_dash,
    dim_ink,
    footer,
    fork_path,
    index_letters,
    op_symbol,
    op_symbol_width,
    paragraph,
    title_block,
)
from okasa.scene.primitives import Canvas, Scene, Span
from okasa.scene.text import text_width, wrap
from okasa.semantics.model import Dim, NodeView, VariantSetModel, VariantView
from okasa.themes import Theme

MARGIN = 32.0
DISC = 7.5  # radius of a tensor node
LETTER = 12.0  # size of the index letters
OP_R = 12.0  # radius of an operation mark
OP_GAP = 6.0
NARROW_LEG = 32.0
NARROW_STAGES = 3  # most stages in one band of the narrow mode
FAN = 22.0  # distance from the shared input to where the fan-out meets the rows
CLEAR = 26.0  # free distance between a node and the nearest operation mark
GHOST_DASH = "1 3"
QUANTILE_NOTE = "pointwise, not additive"
MOVED = "moved"


def _angles(n: int, step: float = 18.0) -> list[float]:
    """Return the leg angle in degrees of every slot, spread over an upper fan."""
    if n <= 1:
        return [90.0][:n]
    span = min(150.0, max(60.0, step * (n - 1)))
    return [90.0 + span / 2 - i * span / (n - 1) for i in range(n)]


def _op_width(symbol: str) -> float:
    """Width of the mark of an operation: a circle, or a pill for a wide symbol."""
    return op_symbol_width(symbol, r=OP_R)


def _is_quantile(op: NodeView) -> bool:
    notes = getattr(op.spec, "notes", None) or []
    return "Q" in op.symbol or any("not additive" in n for n in notes)


def _not_additive(op: NodeView) -> bool:
    notes = getattr(op.spec, "notes", None) or []
    return any("not additive" in n for n in notes)


def _expr_name(node: NodeView) -> str:
    short = node.short.strip()
    if " " not in short and len(short) <= 6:
        return short
    return short.split()[-1][0].upper() if short else "T"


@dataclass
class _Col:
    stage_id: str
    title: str
    lead: float
    gap: float
    x: float = 0.0
    left: float = 0.0


@dataclass
class _Ctx:
    model: VariantSetModel
    theme: Theme
    sym: dict[str, str]
    slot: dict[str, int]
    angle: list[float]
    leg: float
    half: float
    gmin: float
    full: bool
    narrow: bool
    clear: float = CLEAR
    ops: dict[tuple[str, str], list[tuple[NodeView, bool]]] = field(default_factory=dict)


@register("tensor-network")
class TensorNetworkLayout(Layout):
    """Tensor network: one node per tensor, one fixed leg per dimension."""

    supports = {"variants"}
    families = frozenset({"blueprint"})
    options = {"legend": True, "leg": 40.0}

    # ----- planning -----

    def _ctx(self, model: VariantSetModel, theme: Theme, full: bool, narrow: bool) -> _Ctx:
        leg = float(self.opt["leg"])
        angle = _angles(len(model.dims), 24.0 if narrow else 18.0)
        clear = CLEAR
        if narrow:
            leg = NARROW_LEG
            # Free distance that keeps legs and letters off the operation marks.
            reach = max((leg * abs(math.cos(math.radians(a))) for a in angle), default=0.0) + 22
            clear = float(round(reach))
        half = float(round(0.87 * (leg + 16) + 3))
        if narrow:
            half = max(half, clear)
        gmin = 2 * half + 22 if narrow else 2 * half + 44
        ctx = _Ctx(
            model,
            theme,
            index_letters(model.dims),
            {d.name: i for i, d in enumerate(model.dims)},
            angle,
            leg,
            half,
            gmin,
            full,
            narrow,
            clear,
        )
        for v in model.variants:
            for s in model.stages:
                ctx.ops[(v.id, s.id)] = self._row_ops(model, v, s.id)
        return ctx

    @staticmethod
    def _row_ops(
        model: VariantSetModel, variant: VariantView, stage_id: str
    ) -> list[tuple[NodeView, bool]]:
        """Operations into a stage. Skipped baseline operations stay in their place, dashed."""
        mine: list[tuple[NodeView, bool]] = [(o, False) for o in variant.stage_ops[stage_id]]
        base = model.variant(model.baseline).stage_ops.get(stage_id, ())
        skipped = {o.id for o in model.skipped(variant.id, stage_id)}
        for i, op in enumerate(base):
            if op.id in skipped:
                mine.insert(min(i, len(mine)), (op, True))
        return mine

    @staticmethod
    def _lead(items: Sequence[tuple[NodeView, bool]]) -> float:
        if not items:
            return 0.0
        return sum(_op_width(o.symbol) for o, _ in items) + OP_GAP * (len(items) - 1)

    def _columns(self, ctx: _Ctx, stage_ids: Sequence[str]) -> list[_Col]:
        titles = {s.id: s.title for s in ctx.model.stages}
        cols = []
        for sid in stage_ids:
            lead = max(self._lead(ctx.ops[(v.id, sid)]) for v in ctx.model.variants)
            gap = max(ctx.gmin, lead + 2 * ctx.clear) if lead else ctx.gmin
            cols.append(_Col(sid, titles[sid], lead, gap))
        return cols

    @staticmethod
    def _place(ctx: _Ctx, cols: Sequence[_Col], left: float) -> None:
        for k, col in enumerate(cols):
            if k == 0:
                col.left = left
                col.x = left + ctx.half if not col.lead else left - ctx.clear + col.gap
            else:
                col.left = cols[k - 1].x + ctx.clear
                col.x = cols[k - 1].x + col.gap

    @staticmethod
    def _expr_width(ctx: _Ctx) -> float:
        last = ctx.model.stages[-1].id
        widest = 0.0
        for v in ctx.model.variants:
            node = v.stage_nodes.get(last)
            if node is not None:
                widest = max(widest, _expr_len(ctx, node, v.dims_at(last)))
        return widest

    def _shared_input(self, model: VariantSetModel) -> bool:
        first = model.stages[0].id
        if len(model.stages) < 2:
            return False
        sets = [tuple(d.name for d in v.dims_at(first)) for v in model.variants]
        nodes = [v.stage_nodes.get(first) for v in model.variants]
        return all(n is not None for n in nodes) and all(s == sets[0] for s in sets)

    # ----- build -----

    def _shout(self, ctx: _Ctx, text: str) -> str:
        """Words in capitals in the blueprint family. Names keep their case."""
        return sheet.capitalise(text) if ctx.theme.family in self.families else text

    def build(self, model: VariantSetModel, *, detail: str, theme: Theme) -> Scene:
        full = detail == "full"
        scene = Scene(theme=theme, title=model.title)
        stage_ids = [s.id for s in model.stages]
        shared = self._shared_input(model)
        ctx = self._ctx(model, theme, full, narrow=False)
        expr_w = self._expr_width(ctx)

        cols = self._columns(ctx, stage_ids[1:] if shared else stage_ids)
        if shared:
            base = model.variant(model.baseline)
            inode = base.stage_nodes[stage_ids[0]]
            assert inode is not None
            need = max(
                min(text_width(inode.label, SIZE["small"]), 150.0),
                _expr_len(ctx, inode, base.dims_at(stage_ids[0])),
            )
            x_in = MARGIN + max(ctx.half, need - 8)
            self._place(ctx, cols, x_in + ctx.half + FAN)
        else:
            self._place(ctx, cols, MARGIN)
        natural = cols[-1].x + ctx.half + 4 + expr_w + MARGIN
        limit = self.width
        if limit is not None and natural > limit:
            return self._build_narrow(model, detail, theme, limit)

        inner = max(natural, 720.0 if limit is None else min(720.0, limit)) - 2 * MARGIN
        total = inner + 2 * MARGIN
        y = title_block(scene, model, theme, x=MARGIN, y=40, width=inner, detail=detail)
        y = self._band(
            scene,
            ctx,
            cols,
            y,
            inner,
            shared_x=x_in if shared else None,
            last=True,
            first=True,
            lead_left=cols[0].left if shared else MARGIN,
        )
        y = self._keys(scene, ctx, y + 4, inner)
        extra = ["Each leg is one dimension and keeps its direction in every cell."]
        if theme.family in self.families:
            y = sheet.place(scene, theme, model, None, MARGIN, y, inner)
        y = footer(scene, model, theme, x=MARGIN, y=y + 6, width=inner, detail=detail, extra=extra)
        scene.width, scene.height = total, y + 14
        scene.desc = self._desc(model)
        report(scene, model)
        return scene

    def _build_narrow(
        self, model: VariantSetModel, detail: str, theme: Theme, limit: float
    ) -> Scene:
        full = detail == "full"
        scene = Scene(theme=theme, title=model.title)
        ctx = self._ctx(model, theme, full, narrow=True)
        cols = self._columns(ctx, [s.id for s in model.stages])
        expr_w = self._expr_width(ctx)
        inner = limit - 2 * MARGIN
        chunks = self._chunks(ctx, cols, inner, expr_w)
        y = title_block(scene, model, theme, x=MARGIN, y=40, width=inner, detail=detail)
        for b, chunk in enumerate(chunks):
            y = self._band(
                scene,
                ctx,
                chunk,
                y,
                inner,
                shared_x=None,
                last=b == len(chunks) - 1,
                first=b == 0,
                lead_left=MARGIN,
            )
            y += 6
        y = self._keys(scene, ctx, y, inner)
        extra = ["Each leg is one dimension and keeps its direction in every cell."]
        if theme.family in self.families:
            y = sheet.place(scene, theme, model, None, MARGIN, y, inner)
        y = footer(scene, model, theme, x=MARGIN, y=y + 6, width=inner, detail=detail, extra=extra)
        scene.width, scene.height = limit, y + 14
        scene.desc = self._desc(model)
        report(scene, model)
        return scene

    @staticmethod
    def _desc(model: VariantSetModel) -> str:
        return (
            f"Tensor network of {len(model.variants)} variants of {model.title} across "
            f"{len(model.stages)} stages. Each leg is one of {len(model.dims)} dimensions."
        )

    def _chunks(self, ctx: _Ctx, cols: list[_Col], inner: float, expr_w: float) -> list[list[_Col]]:
        n = len(cols)
        chunks: list[list[_Col]] = [list(cols)]
        for lines in range(math.ceil(n / NARROW_STAGES), n + 1):
            per = math.ceil(n / lines)
            parts = [cols[i : i + per] for i in range(0, n, per)]
            ok = True
            for k, part in enumerate(parts):
                copy = [_Col(c.stage_id, c.title, c.lead, c.gap) for c in part]
                self._place(ctx, copy, MARGIN)
                end = copy[-1].x + ctx.half + 10
                if k == len(parts) - 1:
                    end += expr_w
                ok = ok and end <= MARGIN + inner
            chunks = [[_Col(c.stage_id, c.title, c.lead, c.gap) for c in p] for p in parts]
            if ok:
                break
        for part in chunks:
            self._place(ctx, part, MARGIN)
        return chunks

    # ----- one band: stage headings and one row per variant -----

    def _band(
        self,
        scene: Scene,
        ctx: _Ctx,
        cols: list[_Col],
        y: float,
        inner: float,
        *,
        shared_x: float | None,
        last: bool,
        first: bool,
        lead_left: float,
    ) -> float:
        c = ctx.theme.colors
        model = ctx.model
        head = scene.group(role="heading")
        lines_max = 1
        heads: list[tuple[_Col, list[str]]] = []
        for col in cols:
            width = max(2 * ctx.half, col.gap) - 8
            lines = wrap(self._shout(ctx, col.title), width, SIZE["label"], "sans", 600)
            heads.append((col, lines))
            lines_max = max(lines_max, len(lines))
        if shared_x is not None:
            title = model.stages[0].title
            width = 2 * ctx.half
            lines = wrap(self._shout(ctx, title), width, SIZE["label"], "sans", 600)
            heads.append((_Col(model.stages[0].id, title, 0, 0, x=shared_x), lines))
            lines_max = max(lines_max, len(lines))
        for col, lines in heads:
            for i, line in enumerate(lines):
                head.text(
                    col.x,
                    y + 12 + 14 * i,
                    line,
                    size=SIZE["label"],
                    fill=c.muted,
                    weight=600,
                    anchor="middle",
                )
        y += 12 + 14 * lines_max + 10

        row_tops: list[float] = []
        line_ys: list[float] = []
        for v in model.variants:
            top = y
            label_h = self._row_label(scene, ctx, v, lead_left, inner, top, first)
            line_y = top + label_h + 6 + ctx.leg + 30
            row_tops.append(top)
            line_ys.append(line_y)
            self._row(scene, ctx, v, cols, line_y, shared_x, lead_left, last)
            y = line_y + 40
        if shared_x is not None:
            self._input(scene, ctx, shared_x, line_ys)
        return y

    def _row_label(
        self,
        scene: Scene,
        ctx: _Ctx,
        v: VariantView,
        x: float,
        inner: float,
        top: float,
        first: bool,
    ) -> float:
        c = ctx.theme.colors
        small = SIZE["small"]
        room = inner + MARGIN - x
        tag = v.label.upper()
        # letter spacing is not part of the wrap measure, so wrap a little short
        tags = wrap(tag, 0.85 * room, small, "sans", 600) or [tag]
        for i, line in enumerate(tags):
            scene.text(
                x,
                top + 11 + 14 * i,
                line,
                size=small,
                fill=c.ink,
                weight=600,
                letter_spacing=0.08,
            )
        base = top + 11 + 14 * (len(tags) - 1)
        note = v.note if (ctx.full and first and v.note) else None
        if not note:
            return base - top + 5
        tag_w = text_width(tags[-1], small, "sans", 600, 0.08)
        if tag_w + 14 + text_width(note, small) <= room:
            scene.text(x + tag_w + 14, base, note, size=small, fill=c.muted)
            return base - top + 5
        end = paragraph(scene, x, base + 16, note, room, size=small, fill=c.muted)
        return end - top - small * 1.35 + 8

    # ----- rows -----

    def _row(
        self,
        scene: Scene,
        ctx: _Ctx,
        v: VariantView,
        cols: list[_Col],
        y: float,
        shared_x: float | None,
        lead_left: float,
        last: bool,
    ) -> None:
        c = ctx.theme.colors
        model = ctx.model
        stage_ids = [s.id for s in model.stages]
        # connector line under everything
        scene.line(
            cols[0].left if shared_x is not None else lead_left,
            y,
            cols[-1].x,
            y,
            stroke=c.edge,
            sw=1.25,
        )
        if shared_x is not None:
            first = model.stages[0].id
            inode = v.stage_nodes[first]
            assert inode is not None
            g = scene.group(
                node=f"{v.id}/{inode.id}", role="node", title=f"{v.label} · {inode.label}"
            )
            g.circle(cols[0].left, y, 3.2, fill=c.ink)
        for col in cols:
            node = v.stage_nodes.get(col.stage_id)
            items = ctx.ops[(v.id, col.stage_id)]
            self._ops(scene, ctx, v, col, items, y)
            if node is None:
                scene.circle(col.x, y, DISC, stroke=c.edge, sw=1, dash="2 3", fill=c.canvas)
            else:
                self._tensor(scene, ctx, v, node, col.stage_id, col.x, y)
        if last:
            sid = stage_ids[-1]
            node = v.stage_nodes.get(sid)
            if node is not None:
                self._expression(
                    scene,
                    ctx,
                    node,
                    v.dims_at(sid),
                    cols[-1].x + ctx.half + (10 if ctx.narrow else 4),
                    y,
                )

    def _ops(
        self,
        scene: Scene,
        ctx: _Ctx,
        v: VariantView,
        col: _Col,
        items: list[tuple[NodeView, bool]],
        y: float,
    ) -> None:
        if not items:
            return
        total = self._lead(items)
        x = col.left + (col.x - ctx.clear - col.left - total) / 2
        moved = {o.id for o in ctx.model.moved(v.id, col.stage_id)}
        for op, skipped in items:
            w = _op_width(op.symbol)
            if skipped:
                op_symbol(scene, x + w / 2, y, op.symbol, ctx.theme, r=OP_R, dashed=True)
            else:
                g = scene.group(
                    node=f"{v.id}/{op.id}", role="node", title=f"{v.label} · {op.label}"
                )
                op_symbol(g, x + w / 2, y, op.symbol, ctx.theme, r=OP_R)
                below = y + OP_R + 13
                if op.id in moved:  # the baseline has it at another stage: moved, not skipped
                    g.text(
                        x + w / 2,
                        below,
                        MOVED,
                        size=SIZE["small"],
                        fill=ctx.theme.colors.ink,
                        italic=True,
                        anchor="middle",
                    )
                    below += 14
                if _not_additive(op):
                    g.text(
                        x + w / 2,
                        below,
                        QUANTILE_NOTE,
                        size=SIZE["small"],
                        fill=ctx.theme.colors.muted,
                        italic=True,
                        anchor="middle",
                    )
            x += w + OP_GAP

    # ----- tensor node -----

    def _tensor(
        self,
        canvas: Canvas,
        ctx: _Ctx,
        v: VariantView | None,
        node: NodeView,
        stage_id: str,
        x: float,
        y: float,
        *,
        key: str | None = None,
        dims: Sequence[Dim] | None = None,
        added: Sequence[str] = (),
        removed: Sequence[str] = (),
    ) -> None:
        model, theme = ctx.model, ctx.theme
        c = theme.colors
        if v is not None:
            key = f"{v.id}/{node.id}"
            dims = v.dims_at(stage_id)
            added = model.added(v.id, stage_id)
            removed = model.removed(v.id, stage_id)
        assert key is not None and dims is not None
        g = canvas.group(node=key, role="node", title=node.label)
        present = {d.name for d in dims}
        legs = [
            (d, "solid" if d.name in present else "ghost")
            for d in model.dims
            if d.name in present or d.name in removed
        ]
        letters = []
        for d, kind in legs:
            i = ctx.slot[d.name]
            a = math.radians(ctx.angle[i])
            ca, sa = math.cos(a), math.sin(a)
            ex, ey = x + ctx.leg * ca, y - ctx.leg * sa
            if kind == "ghost":
                g.line(x, y, ex, ey, stroke=c.edge, sw=1, dash=GHOST_DASH, cap="butt")
                letters.append((d, i, ca, sa, ex, ey, False))
                continue
            heavy = d.name in added
            g.line(
                x,
                y,
                ex,
                ey,
                stroke=dim_color(theme, d),
                sw=4.5 if heavy else 2.5,
                dash=dim_dash(theme, d),
                cap="butt",
            )
            letters.append((d, i, ca, sa, ex, ey, heavy))
        g.circle(x, y, DISC, fill=c.ink)
        for d, i, ca, sa, ex, ey, heavy in letters:
            if heavy:
                g.circle(ex, ey, 3.6, fill=dim_color(theme, d))
            ghost = d.name not in present
            letter = ctx.sym[d.name]
            w = text_width(letter, LETTER, "serif", 600 if heavy else 400)
            off = 0.5 * (w * abs(ca) + LETTER * abs(sa)) + 3 + (4 if heavy else 0)
            off += 7 if i % 2 else 0
            lx, ly = ex + off * ca, ey - off * sa
            g.text(
                lx,
                ly + 0.3 * LETTER,
                letter,
                size=LETTER,
                fill=c.muted if ghost else dim_ink(theme, d),
                family="serif",
                italic=True,
                weight=600 if heavy else 400,
                anchor="middle",
            )

    def _input(self, scene: Scene, ctx: _Ctx, x: float, line_ys: list[float]) -> None:
        """Draw the shared input once, with the fan-out to every row."""
        model = ctx.model
        c = ctx.theme.colors
        base = model.variant(model.baseline)
        first = model.stages[0].id
        node = base.stage_nodes[first]
        assert node is not None
        y = sum(line_ys) / len(line_ys)
        x_end = x + ctx.half + FAN
        fan = scene.group(role="edge")
        for ly in line_ys:
            fan.path(fork_path(x + DISC, y, x_end, ly), stroke=c.edge, sw=1.25, cap="butt")
        self._tensor(scene, ctx, base, node, first, x, y)
        dims = base.dims_at(first)
        self._expression(scene, ctx, node, dims, x + 8, y + 26, anchor="end")
        room = max(60.0, x + 8 - MARGIN)
        for i, line in enumerate(wrap(node.label, room, SIZE["small"]) or [node.label]):
            scene.text(x + 8, y + 44 + 14 * i, line, size=SIZE["small"], fill=c.muted, anchor="end")

    def _expression(
        self,
        scene: Scene,
        ctx: _Ctx,
        node: NodeView,
        dims: Sequence[Dim],
        x: float,
        y: float,
        *,
        anchor: str = "start",
    ) -> None:
        spans = _expr_spans(ctx, node, dims)
        scene.text(
            x,
            y + 4,
            spans,
            size=12.5,
            fill=ctx.theme.colors.ink,
            family="serif",
            italic=True,
            anchor=anchor,
        )

    # ----- keys -----

    def _keys(self, scene: Scene, ctx: _Ctx, y: float, inner: float) -> float:
        if not self.opt["legend"]:
            return self._quantile_note(scene, ctx, y, inner, in_key=False)
        y = self._index_key(scene, ctx, y + 14, inner)
        y = self._marks_key(scene, ctx, y + 6, inner)
        if ctx.full:
            y = self._op_key(scene, ctx, y + 16, inner)
        else:
            y = self._quantile_note(scene, ctx, y + 6, inner, in_key=False)
        return y

    def _index_key(self, scene: Scene, ctx: _Ctx, y: float, inner: float) -> float:
        theme = ctx.theme
        c = theme.colors
        g = scene.group(role="legend")
        head = "Indices"
        lead = _key_lead()
        g.text(MARGIN, y, head, size=SIZE["small"], fill=c.muted, weight=700)
        dims = ctx.model.dims
        letter_w = max(text_width(ctx.sym[d.name], LETTER, "serif", 600) for d in dims)
        name_w = max(text_width(d.name, SIZE["small"], "mono", 600) for d in dims)
        item = 22 + 8 + letter_w + 6 + name_w + 18
        per = max(1, int((inner - lead) // item))
        for i, d in enumerate(dims):
            row, col = divmod(i, per)
            x = MARGIN + lead + col * item
            yy = y + row * 20
            g.line(
                x,
                yy - 4,
                x + 22,
                yy - 4,
                stroke=dim_color(theme, d),
                sw=3,
                dash=dim_dash(theme, d),
                cap="butt",
            )
            g.text(
                x + 30,
                yy,
                ctx.sym[d.name],
                size=LETTER,
                fill=dim_ink(theme, d),
                family="serif",
                italic=True,
                weight=600,
            )
            g.text(
                x + 30 + letter_w + 6,
                yy,
                d.name,
                size=SIZE["small"],
                fill=dim_ink(theme, d),
                family="mono",
                weight=600,
            )
        rows = math.ceil(len(dims) / per)
        return y + (rows - 1) * 20 + 10

    def _marks_key(self, scene: Scene, ctx: _Ctx, y: float, inner: float) -> float:
        model = ctx.model
        c = ctx.theme.colors
        base = model.variant(model.baseline)
        any_removed = any(model.removed(v.id, s.id) for v in model.variants for s in model.stages)
        added_dims = [
            d
            for v in model.variants
            for s in model.stages
            for d in v.dims_at(s.id)
            if d.name in model.added(v.id, s.id)
        ]
        any_skipped = any(model.skipped(v.id, s.id) for v in model.variants for s in model.stages)
        any_moved = any(model.moved(v.id, s.id) for v in model.variants for s in model.stages)
        if not (any_removed or added_dims or any_skipped or any_moved):
            return y
        g = scene.group(role="legend")
        head = "Marks"
        g.text(MARGIN, y + 12, head, size=SIZE["small"], fill=c.muted, weight=700)
        x = MARGIN + _key_lead()
        yy = y + 12
        entries: list[tuple[str, str]] = []
        if any_removed:
            entries.append(("ghost", f"absent here, present in {base.label}"))
        if added_dims:
            entries.append(("added", f"added here, absent in {base.label}"))
        if any_moved:
            entries.append(("move", f"operation of {base.label} at another position"))
        if any_skipped:
            entries.append(("skip", f"operation of {base.label} that is skipped"))
        for kind, full_text in entries:
            room = max(80.0, inner - _key_lead() - 30 - 18)
            lines = wrap(full_text, room, SIZE["small"]) or [full_text]
            w = (
                {"skip": 28.0, "move": text_width(MOVED, SIZE["small"])}.get(kind, 22.0)
                + 8
                + max(text_width(t, SIZE["small"]) for t in lines)
                + 18
            )
            if x > MARGIN + _key_lead() and x + w > MARGIN + inner:
                x, yy = MARGIN + _key_lead(), yy + 20
            if kind == "ghost":
                g.line(x, yy - 4, x + 22, yy - 4, stroke=c.edge, sw=1, dash=GHOST_DASH, cap="butt")
                tx = x + 30
            elif kind == "added":
                g.line(x, yy - 4, x + 18, yy - 4, stroke=c.muted, sw=4.5, cap="butt")
                g.circle(x + 18, yy - 4, 3.6, fill=c.muted)
                tx = x + 30
            elif kind == "move":
                g.text(x, yy, MOVED, size=SIZE["small"], fill=c.ink, italic=True)
                tx = x + text_width(MOVED, SIZE["small"]) + 8
            else:
                g.rect(x, yy - 12, 22, 16, stroke=c.ink, sw=1.2, rx=8, dash="4 3", fill=c.card)
                tx = x + 30
            for k, line in enumerate(lines):
                g.text(tx, yy + 14 * k, line, size=SIZE["small"], fill=c.muted)
            yy += 14 * (len(lines) - 1)
            x += w
        return yy + 10

    def _op_entries(self, ctx: _Ctx) -> list[tuple[NodeView, list[str], str]]:
        """Key entries by symbol, label and notes.

        Each entry carries the variants it covers and the muted suffix that names them.
        The suffix is empty when the entry covers every variant that uses the symbol.
        """
        seen: dict[tuple[str, str, tuple[str, ...]], tuple[NodeView, list[str]]] = {}
        users: dict[str, set[str]] = {}
        for v in ctx.model.variants:
            for s in ctx.model.stages:
                for op in v.stage_ops[s.id]:
                    key = (op.symbol, op.label, tuple(op.spec.notes))
                    entry = seen.setdefault(key, (op, []))
                    if v.label not in entry[1]:
                        entry[1].append(v.label)
                    users.setdefault(op.symbol, set()).add(v.label)
        out: list[tuple[NodeView, list[str], str]] = []
        for (symbol, _, _), (node, labels) in seen.items():
            partial = len(labels) < len(users[symbol])
            out.append((node, labels, ", ".join(labels) if partial else ""))
        return out

    def _op_key(self, scene: Scene, ctx: _Ctx, y: float, inner: float) -> float:
        c = ctx.theme.colors
        g = scene.group(role="legend")
        small = SIZE["small"]
        g.text(MARGIN, y + 4, "Operations", size=small, fill=c.muted, weight=700)
        x0 = MARGIN + _key_lead()
        width = inner + MARGIN - x0
        sym_w = 46.0
        cols = max(1, int((width + 20) // 290))
        col_w = (width - (cols - 1) * 20) / cols
        text_w = col_w - sym_w - 6
        row_top = y
        row_bottom = y
        for i, (node, _, applies) in enumerate(self._op_entries(ctx)):
            col = i % cols
            if col == 0 and i:
                row_top = row_bottom + 8
                row_bottom = row_top
            ex = x0 + col * (col_w + 20)
            mark_w = _op_width(node.symbol)
            tx, ty, room = ex + sym_w + 6, row_top + 4, text_w
            if mark_w > sym_w:  # a wide pill keeps its row, and the label goes below it
                op_symbol(g, ex + mark_w / 2, row_top, node.symbol, ctx.theme, r=OP_R)
                tx, ty, room = ex, row_top + OP_R + 15, col_w
            else:
                op_symbol(g, ex + sym_w / 2, row_top, node.symbol, ctx.theme, r=OP_R)
            ty = paragraph(g, tx, ty, node.label, room, size=small, fill=c.ink)
            for note in node.spec.notes:
                if "not additive" not in note.lower():
                    ty = note_paragraph(g, tx, ty, note, room, size=small, fill=c.muted)
            if applies:
                ty = paragraph(g, tx, ty, applies, room, size=small, fill=c.muted, weight=600)
            if _is_quantile(node):
                ty = paragraph(
                    g, tx, ty, QUANTILE_NOTE, room, size=small, fill=c.muted, italic=True
                )
            row_bottom = max(row_bottom, ty - 4, row_top + OP_R + 6)
        return row_bottom + OP_R

    def _quantile_note(
        self, scene: Scene, ctx: _Ctx, y: float, inner: float, *, in_key: bool
    ) -> float:
        """Minimal detail: the pointwise note, each with the variants it belongs to."""
        quant = [(n.symbol, labels) for n, labels, _ in self._op_entries(ctx) if _is_quantile(n)]
        if not quant:
            return y
        c = ctx.theme.colors
        g = scene.group(role="legend")
        small = SIZE["small"]
        x = MARGIN
        bottom = y + 8 + OP_R
        for sym, labels in quant:
            w = _op_width(sym)
            text = f"{QUANTILE_NOTE} · {', '.join(labels)}"
            item = w + 8 + text_width(text, small) + 12
            if x > MARGIN and x + item > MARGIN + inner:
                x, y = MARGIN, bottom + 6
                bottom = y + 8 + OP_R
            op_symbol(g, x + w / 2, y + 8, sym, ctx.theme, r=OP_R)
            ty = paragraph(
                g,
                x + w + 8,
                y + 12,
                text,
                max(60.0, MARGIN + inner - x - w - 8),
                size=small,
                fill=c.muted,
            )
            bottom = max(bottom, ty - 8)
            x += item
        return bottom + 6


def _key_lead() -> float:
    """Return the width of the heading column of the keys."""
    names = ("Indices", "Marks", "Operations")
    return max(text_width(n, SIZE["small"], "sans", 700) for n in names) + 16


def _expr_spans(ctx: _Ctx, node: NodeView, dims: Sequence[Dim]) -> list[Span]:
    c = ctx.theme.colors
    spans = [Span(_expr_name(node), fill=c.ink), Span("[", fill=c.muted, italic=False)]
    for i, d in enumerate(dims):
        if i:
            spans.append(Span(",", fill=c.muted, italic=False))
        spans.append(Span(ctx.sym[d.name], fill=dim_ink(ctx.theme, d), weight=600))
    spans.append(Span("]", fill=c.muted, italic=False))
    return spans


def _expr_len(ctx: _Ctx, node: NodeView, dims: Sequence[Dim]) -> float:
    return sum(
        text_width(s.text, 12.5, "serif", 600 if s.weight else 400)
        for s in _expr_spans(ctx, node, dims)
    )
