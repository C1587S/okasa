"""Comparison cube: the comparison of variants drawn as a tensor.

The three axes are variant, stage and dimension. Each variant is one isometric
layer, stacked top to bottom with the baseline first. A layer is a grid of
stages by dimensions. Every present cell is a tile of the same footprint, so
no size is encoded by area or depth. A raised tile marks a dimension that the
variant adds to the baseline. A hollow dashed cell marks one that it removes.
"""

from __future__ import annotations

from dataclasses import dataclass

from okasa.layouts import Layout, register
from okasa.scene import sheet
from okasa.scene.parts import (
    SIZE,
    dim_color,
    dim_ink,
    footer,
    index_letters,
    legend,
    op_symbol,
    paragraph,
    title_block,
)
from okasa.scene.primitives import Canvas, Group, Scene
from okasa.scene.text import text_width, wrap
from okasa.semantics.model import Dim, NodeView, VariantSetModel, VariantView
from okasa.themes import Theme

MARGIN = 32.0
GAP = 0.08  # inset of a tile inside its cell, in cell units
MIN_DY = 13.5  # smallest vertical step: keeps 12 px axis labels apart
PANEL_W = 292.0
NOTE = "pointwise, not additive"
STAGE_OUT = 1.4  # distance of the stage labels beyond the grid, in cell units
CAPTION_W = 180.0  # width of the caption column at natural width
STAGE_W = 150.0  # widest line of a stage label
LETTER_MIN_DX = 20.0  # smallest tile step that still takes a letter on its top face


@dataclass(frozen=True)
class _Iso:
    """Isometric projection of a (stage, dimension) grid.

    Stage runs down to the right and dimension runs up to the right. Nearer
    cells have a larger ``stage - dimension`` and a larger screen y.
    """

    ox: float
    oy: float
    dx: float
    dy: float

    def at(self, s: float, d: float) -> tuple[float, float]:
        return self.ox + (s + d) * self.dx, self.oy + (s - d) * self.dy

    def footprint(self, s: int, d: int) -> list[tuple[float, float]]:
        """Left, bottom, right and top corners of the tile of one cell."""
        g = GAP
        return [
            self.at(s + g, d + g),
            self.at(s + 1 - g, d + g),
            self.at(s + 1 - g, d + 1 - g),
            self.at(s + g, d + 1 - g),
        ]


# ---------------------------------------------------------------------- colour


def _rgb(color: str) -> tuple[int, int, int]:
    return int(color[1:3], 16), int(color[3:5], 16), int(color[5:7], 16)


def _luma(color: str) -> float:
    r, g, b = _rgb(color)
    return 0.299 * r + 0.587 * g + 0.114 * b


def _mix(a: str, b: str, t: float) -> str:
    """Mix colour ``a`` towards colour ``b`` by the fraction ``t``."""
    ca, cb = _rgb(a), _rgb(b)
    r, g, bl = (round(x + (y - x) * t) for x, y in zip(ca, cb, strict=True))
    return f"#{r:02X}{g:02X}{bl:02X}"


def _tones(theme: Theme, base: str) -> tuple[str, str, str, str]:
    """Return the top, left, right and outline colours of a tile of one hue."""
    c = theme.colors
    dark, light = sorted((c.canvas, c.ink), key=_luma)
    return (
        _mix(base, light, 0.12),
        _mix(base, dark, 0.20),
        _mix(base, dark, 0.38),
        _mix(base, dark, 0.55),
    )


def _on(theme: Theme, fill: str) -> str:
    """Return the text colour, ink or canvas, that contrasts most with ``fill``."""
    c = theme.colors
    return max((c.ink, c.canvas), key=lambda t: abs(_luma(t) - _luma(fill)))


# ---------------------------------------------------------------------- tiles


def _tile(
    canvas: Canvas,
    theme: Theme,
    iso: _Iso,
    s: int,
    d: int,
    dim: Dim,
    state: str,
    heights: tuple[float, float],
    letter: str | None = None,
) -> None:
    """Draw one cell: a low tile, a raised tile or a hollow dashed outline.

    The outline of a present tile is the first shade of its role, so light
    shades keep a visible edge. A raised tile has a heavier ink outline.
    """
    left, bottom, right, top = iso.footprint(s, d)
    if state == "removed":
        canvas.polygon(
            [left, bottom, right, top],
            stroke=dim_ink(theme, dim),
            sw=1.5,
            dash="3.5 2.5",
        )
        if letter:
            cx, cy = iso.at(s + 0.5, d + 0.5)
            canvas.text(
                cx,
                cy + 0.3 * SIZE["small"],
                letter,
                size=SIZE["small"],
                fill=theme.colors.muted,
                family="serif",
                italic=True,
                weight=600,
                anchor="middle",
            )
        return
    raised = state == "added"
    lift = heights[1] if raised else heights[0]
    c_top, c_left, c_right, _ = _tones(theme, dim_color(theme, dim))
    line = theme.colors.ink if raised else dim_ink(theme, dim)
    sw = 1.8 if raised else 1.0

    def up(p: tuple[float, float]) -> tuple[float, float]:
        return p[0], p[1] - lift

    canvas.polygon([up(left), up(bottom), bottom, left], fill=c_left, stroke=line, sw=sw)
    canvas.polygon([up(bottom), up(right), right, bottom], fill=c_right, stroke=line, sw=sw)
    canvas.polygon([up(left), up(bottom), up(right), up(top)], fill=c_top, stroke=line, sw=sw)
    if letter:
        cx, cy = iso.at(s + 0.5, d + 0.5)
        canvas.text(
            cx,
            cy - lift + 0.3 * SIZE["small"],
            letter,
            size=SIZE["small"],
            fill=_on(theme, c_top),
            family="serif",
            italic=True,
            weight=600,
            anchor="middle",
        )


# ---------------------------------------------------------------------- layout


def _symbol(op: NodeView) -> str:
    return str(getattr(op.spec, "symbol", None) or "")


def _is_quantile(op: NodeView) -> bool:
    symbol = getattr(op.spec, "symbol", None) or ""
    return "Q" in symbol or any("not additive" in n for n in op.spec.notes)


def _quantile_note(op: NodeView) -> str:
    for note in op.spec.notes:
        if "not additive" in note:
            return note
    return NOTE


def _operations(model: VariantSetModel) -> list[tuple[str, NodeView, str]]:
    """Key entries by symbol, label and notes, in stage order from the baseline.

    Each entry has the id of its first variant and a suffix naming the variants. The
    suffix is empty when the entry covers every variant that uses the symbol.
    """
    seen: dict[tuple[str, str, tuple[str, ...]], tuple[str, NodeView, list[str]]] = {}
    users: dict[str, set[str]] = {}
    ordered = sorted(model.variants, key=lambda v: v.id != model.baseline)
    for variant in ordered:
        for stage in model.stages:
            for op in variant.stage_ops.get(stage.id, ()):
                key = (_symbol(op), op.label, tuple(op.spec.notes))
                entry = seen.setdefault(key, (variant.id, op, []))
                if variant.label not in entry[2]:
                    entry[2].append(variant.label)
                users.setdefault(_symbol(op), set()).add(variant.label)
    out: list[tuple[str, NodeView, str]] = []
    for (symbol, _, _), (owner, op, labels) in seen.items():
        partial = len(labels) < len(users[symbol])
        out.append((owner, op, ", ".join(labels) if partial else ""))
    return out


@register("cube")
class Cube(Layout):
    """Comparison cube: variants as exploded isometric layers of stage by dimension."""

    supports = {"variants"}
    families = frozenset({"blueprint"})
    options = {"legend": True, "tile": 28.0}

    # ------------------------------------------------------------------ geometry

    def _caption_w(self) -> float:
        """Width of the caption column, smaller when the canvas is narrow."""
        if not self.width:
            return CAPTION_W
        return min(CAPTION_W, max(96.0, 0.26 * self.width))

    def _stage_lines(self, title: str) -> list[str]:
        """Stage title wrapped to the width of the stage labels."""
        room = STAGE_W if not self.width else min(STAGE_W, max(60.0, 0.2 * self.width))
        return wrap(title, room, SIZE["small"], "sans", 400) or [title]

    def _geometry(self, model: VariantSetModel, tile: float) -> tuple[_Iso, float]:
        """Return the projection of the first layer (with oy unset) and the right extent."""
        stages, dims = len(model.stages), len(model.dims)
        dx, dy = tile, max(tile / 2, MIN_DY)
        label = SIZE["label"]
        need = max(
            (
                text_width(d.name, label, "mono", 600) + 16 - (i + 0.5) * dx
                for i, d in enumerate(model.dims)
            ),
            default=0.0,
        )
        ox = MARGIN + max(0.0, need)
        # the caption is right aligned at x and needs a column of ``_caption_w``
        reach = (len(model.stages) - 2 + 8 / dy) * dx
        ox = max(ox, MARGIN + self._caption_w() + 16 - reach)
        right = ox + (stages + dims) * dx
        for k, stage in enumerate(model.stages):
            x = ox + (dims + k + 0.5 + STAGE_OUT) * dx + 10
            lines = self._stage_lines(stage.title)
            right = max(right, x + max(text_width(t, SIZE["small"], "sans", 400) for t in lines))
        return _Iso(ox, 0.0, dx, dy), right

    def _tile_size(self, model: VariantSetModel) -> float:
        tile = float(self.opt["tile"])
        if not self.width:
            return tile
        while tile > 6:
            _, right = self._geometry(model, tile)
            if right + MARGIN <= self.width:
                break
            tile -= 1.0
        return tile

    # ------------------------------------------------------------------ build

    def build(self, model: VariantSetModel, *, detail: str, theme: Theme) -> Scene:
        full = detail == "full"
        scene = Scene(theme=theme, title=model.title)
        tile = self._tile_size(model)
        iso, right = self._geometry(model, tile)
        heights = (max(3.0, 0.16 * tile), max(8.0, 0.42 * tile))
        n_stage, n_dim = len(model.stages), len(model.dims)

        if self.width:
            total = float(self.width)
            panel_x, panel_w = MARGIN, total - 2 * MARGIN
        else:
            panel_x, panel_w = right + 30, PANEL_W
            total = panel_x + panel_w + MARGIN
        inner = total - 2 * MARGIN

        y = title_block(scene, model, theme, x=MARGIN, y=40, width=inner, detail=detail)
        plane_h = (n_stage + n_dim) * iso.dy + heights[1] + 20
        oy = y + 8 + (n_dim + 1 + STAGE_OUT) * iso.dy + heights[1]
        layers_end = oy
        for i, variant in enumerate(model.variants):
            layer = _Iso(iso.ox, oy, iso.dx, iso.dy)
            self._layer(scene, model, theme, variant, layer, heights, first=i == 0, full=full)
            probe = Group()
            caption_end = self._caption(
                probe, model, theme, variant, _Iso(iso.ox, 0, iso.dx, iso.dy), full
            )
            below = max(n_stage * iso.dy + 10, caption_end + 8)
            layers_end = oy + below
            oy += max(plane_h, caption_end + 3.5 * iso.dy + 14)
        top = y + 8 + (n_dim + 1 + STAGE_OUT) * iso.dy + heights[1]

        if self.width:
            y = self._panel(scene, model, theme, panel_x, layers_end + 12, panel_w, full)
        else:
            side_end = self._panel(
                scene, model, theme, panel_x, top - n_dim * iso.dy, panel_w, full
            )
            y = max(layers_end, side_end)
        if self.opt["legend"]:
            y = legend(scene, MARGIN, y + 16, model.dims, theme, inner)
        if theme.family in self.families:
            y = sheet.place(scene, theme, model, None, MARGIN, y, inner)
        y = footer(scene, model, theme, x=MARGIN, y=y + 14, width=inner, detail=detail)
        scene.width, scene.height = total, y + 16
        scene.desc = (
            f"Comparison cube of {model.title}: {len(model.variants)} variants as layers, "
            f"{n_stage} stages by {n_dim} dimensions. Raised tiles are dimensions added "
            f"to {model.variant(model.baseline).label}. Hollow dashed cells are removed."
        )
        return scene

    # ------------------------------------------------------------------ layers

    def _layer(
        self,
        scene: Scene,
        model: VariantSetModel,
        theme: Theme,
        variant: VariantView,
        iso: _Iso,
        heights: tuple[float, float],
        *,
        first: bool,
        full: bool,
    ) -> None:
        c = theme.colors
        n_stage, n_dim = len(model.stages), len(model.dims)
        base = variant.id == model.baseline

        plane = scene.group(role="plane", data={"variant": variant.id})
        corners = [iso.at(0, 0), iso.at(n_stage, 0), iso.at(n_stage, n_dim), iso.at(0, n_dim)]
        plane.polygon(corners, fill=c.faint, stroke=c.grid, sw=1)
        for s in range(1, n_stage):
            plane.line(*iso.at(s, 0), *iso.at(s, n_dim), stroke=c.grid, sw=0.7, opacity=0.8)
        for d in range(1, n_dim):
            plane.line(*iso.at(0, d), *iso.at(n_stage, d), stroke=c.grid, sw=0.7, opacity=0.8)

        index = {d.name: i for i, d in enumerate(model.dims)}
        sym = index_letters(model.dims)
        show = iso.dx >= LETTER_MIN_DX
        for s, stage in enumerate(model.stages):
            node = variant.stage_nodes.get(stage.id)
            if node is not None:
                group = scene.group(node=f"{variant.id}/{node.id}", role="node", title=node.label)
            else:
                group = scene.group(role="cells", data={"variant": variant.id})
            here = {d.name: d for d in variant.dims_at(stage.id)}
            added = set() if base else set(model.added(variant.id, stage.id))
            gone = set() if base else set(model.removed(variant.id, stage.id))
            cells: list[tuple[int, Dim, str]] = []
            for name, dim in here.items():
                cells.append((index[name], dim, "added" if name in added else "present"))
            for name in gone:
                cells.append((index[name], model.dim(name), "removed"))
            for d, dim, state in sorted(cells, key=lambda t: -t[0]):  # back to front
                cell = group.group(
                    role="cell",
                    title=f"{variant.label} · {stage.title} · {dim.name} ({state})",
                    data={"state": state, "dim": dim.name, "stage": stage.id},
                )
                letter = sym[dim.name] if show else None
                _tile(cell, theme, iso, s, d, dim, state, heights, letter)

        if first:
            self._axes(scene, model, theme, iso)
        else:
            self._edge_letters(scene, model, theme, iso, variant, sym)
        self._caption(scene, model, theme, variant, iso, full)

    def _edge_letters(
        self,
        scene: Scene,
        model: VariantSetModel,
        theme: Theme,
        iso: _Iso,
        variant: VariantView,
        sym: dict[str, str],
    ) -> None:
        """Index letters of the dimensions beside the upper left edge of a layer."""
        g = scene.group(role="axis", data={"axis": "dimension", "variant": variant.id})
        for d, dim in enumerate(model.dims):
            x, y = iso.at(0, d + 0.5)
            g.text(
                x - 12,
                y + 4,
                sym[dim.name],
                size=SIZE["label"],
                fill=dim_ink(theme, dim),
                family="serif",
                italic=True,
                weight=600,
                anchor="end",
            )

    def _axes(self, scene: Scene, model: VariantSetModel, theme: Theme, iso: _Iso) -> None:
        """Dimension names beside the upper left edge, stage names beyond the upper right.

        The stage labels sit one step and a half further out, on a leader that
        continues the dimension direction. They never share a line with a
        dimension name.
        """
        c = theme.colors
        n_dim = len(model.dims)
        g = scene.group(role="axis", data={"axis": "dimension"})
        for d, dim in enumerate(model.dims):
            x, y = iso.at(0, d + 0.5)
            g.line(x - 11, y, x - 5, y, stroke=c.edge, sw=1)
            g.text(
                x - 15,
                y + 4,
                dim.name,
                size=SIZE["label"],
                fill=dim_ink(theme, dim),
                family="mono",
                weight=600,
                anchor="end",
            )
        g = scene.group(role="axis", data={"axis": "stage"})
        for s, stage in enumerate(model.stages):
            x, y = iso.at(s + 0.5, n_dim)
            x2, y2 = iso.at(s + 0.5, n_dim + STAGE_OUT)
            g.line(x, y, x2, y2, stroke=c.edge, sw=1)
            for k, line in enumerate(self._stage_lines(stage.title)):
                g.text(x2 + 6, y2 + 4 + k * 14, line, size=SIZE["small"], fill=c.ink)

    def _caption(
        self,
        scene: Canvas,
        model: VariantSetModel,
        theme: Theme,
        variant: VariantView,
        iso: _Iso,
        full: bool,
    ) -> float:
        """Draw variant label, note and skips beside the lower left edge. Return the bottom y."""
        c = theme.colors
        n_stage = len(model.stages)
        small = SIZE["small"]
        y = iso.oy + max((n_stage - 2) * iso.dy + 8, 20.0)  # below the dimension letters
        x = iso.at(n_stage - 2 + 8 / iso.dy, 0)[0] - 16
        room = max(40.0, x - MARGIN)
        g = scene.group(role="caption", data={"variant": variant.id})
        for line in wrap(variant.label.upper(), 0.85 * room, SIZE["label"], "sans", 600, 3):
            g.text(
                x,
                y,
                line,
                size=SIZE["label"],
                fill=c.ink,
                weight=600,
                anchor="end",
                letter_spacing=0.08,
            )
            y += 15
        if full and variant.note:
            y = paragraph(
                g, x, y + 2, variant.note, room, size=small, fill=c.muted, anchor="end", max_lines=8
            )
        ops = [op for st in model.stages for op in variant.stage_ops.get(st.id, ())]
        for op in ops:
            if _is_quantile(op):
                y = paragraph(
                    g, x, y + 2, _quantile_note(op), room, size=small, fill=c.muted, anchor="end"
                )
                break
        skipped: list[str] = []
        for stage in model.stages:
            for op in model.skipped(variant.id, stage.id):
                text = f"skips {_symbol(op) or op.label}"
                if text not in skipped:
                    skipped.append(text)
        moved = [  # the baseline has them at another stage: moved, in the variant's order
            _symbol(op) or op.label
            for stage in model.stages
            for op in model.moved(variant.id, stage.id)
        ]
        if moved:
            skipped.append("moved: " + ", ".join(dict.fromkeys(moved)))
        for text in skipped:
            y = paragraph(g, x, y + 2, text, room, size=small, fill=c.ink, anchor="end")
        return y

    # ------------------------------------------------------------------ panel

    def _panel(
        self,
        scene: Scene,
        model: VariantSetModel,
        theme: Theme,
        x: float,
        y: float,
        width: float,
        full: bool,
    ) -> float:
        c = theme.colors
        small = SIZE["small"]
        g = scene.group(role="panel")
        baseline = model.variant(model.baseline)

        def heading(y: float, text: str) -> float:
            lines = wrap(text.upper(), 0.8 * width, small, "sans", 700) or [text]
            for line in lines:
                g.text(x, y, line, size=small, fill=c.muted, weight=700, letter_spacing=0.1)
                y += 14
            return y + 4

        if full:
            first, last = model.stages[0].title, model.stages[-1].title
            y = heading(y, "Reading")
            for text in (
                f"Stage axis: {first} to {last}, along the upper right edge.",
                "Dimension axis: fixed order along the upper left edge. Colour is the role family.",
                f"Variant axis: {baseline.label} on top. Each other layer is compared with it.",
            ):
                y = paragraph(g, x, y, text, width, size=SIZE["label"], fill=c.ink) + 4
            y += 10

        y = heading(y, f"Differences vs {baseline.label}")
        dim = next((d for d in model.dims), None)
        if dim is not None:
            pitch = 30.0
            unit = _Iso(x + 2, y + 10, 11.0, 6.0)
            heights = (4.0, 9.0)
            samples = (
                ("present", "flat tile: present in both"),
                ("added", "raised tile: dimension added"),
                ("removed", "hollow dashed: dimension removed"),
            )
            for k, (state, text) in enumerate(samples):
                at = _Iso(unit.ox, unit.oy + k * pitch, unit.dx, unit.dy)
                sample = g.group(role="key", data={"state": state})
                _tile(sample, theme, at, 0, 0, dim, state, heights)
                g.text(x + 38, at.oy + 5, text, size=SIZE["label"], fill=c.ink)
            y += len(samples) * pitch + 6
            y = (
                paragraph(
                    g,
                    x,
                    y,
                    "Tiles mark presence only. They carry no size.",
                    width,
                    size=small,
                    fill=c.muted,
                )
                + 4
            )

        if full:
            y += 12
            y = heading(y, "Operations") + 14
            for owner, op, applies in _operations(model):
                node = scene.group(node=f"{owner}/{op.id}", role="node", title=op.label)
                op_symbol(node, x + 26, y - 4, _symbol(op) or "·", theme)
                top = paragraph(
                    node, x + 58, y, op.label, width - 58, size=SIZE["label"], fill=c.ink
                )
                for note in op.spec.notes:
                    if "not additive" not in note.lower():
                        top = paragraph(
                            node, x + 58, top, note, width - 58, size=small, fill=c.muted
                        )
                if applies:
                    top = paragraph(
                        node, x + 58, top, applies, width - 58, size=small, fill=c.muted, weight=600
                    )
                if _is_quantile(op):
                    top = paragraph(
                        node,
                        x + 58,
                        top,
                        NOTE,
                        width - 58,
                        size=small,
                        fill=c.muted,
                        italic=True,
                    )
                y = max(top, y + 22) + 12
        return y
