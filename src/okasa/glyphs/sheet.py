"""Contact sheets: every registered glyph, and the twelve node shapes."""

from __future__ import annotations

from typing import Any

from okasa.glyphs import available_glyphs
from okasa.scene.parts import badge
from okasa.scene.primitives import Box, Scene
from okasa.scene.shapes import draw_shape, folder_tab, frame_tag
from okasa.scene.text import wrap
from okasa.semantics.model import Dim
from okasa.shapes import SHAPES
from okasa.themes import Theme, load_theme

__all__ = ["glyph_sheet", "shape_sheet"]

_W, _H = 120.0, 90.0
_CELL_W = 152.0
_NOTICE = "Schematic. Shapes carry no sizes."

_DIMS = (
    Dim("region", 24, "spatial"),
    Dim("year", 80, "time"),
    Dim("batch", 15, "ensemble"),
    Dim("gcm", 33, "ensemble", 1),
    Dim("rcp", 2, "scenario"),
)

_SAMPLES: dict[str, dict[str, Any]] = {
    "tensor": {"dims": _DIMS},
    "matrix": {"dims": (_DIMS[0], Dim("gid_1", 3, "target")), "normalization": "per_source"},
    "table": {"dims": _DIMS[:3]},
    "map": {"dims": (_DIMS[0], Dim("gid_1", 3, "target")), "overlay": True},
    "raster": {"dims": (_DIMS[0], _DIMS[1])},
    "curve": {"shape": "u"},
    "damage": {},
    "series": {"pulse": True},
    "dist": {"quantiles": 3},
    "file": {"label": "CSV"},
    "scalar": {"dims": ()},
    "job": {},
    "job-array": {"range": "0-199", "throttle": 20, "label": True},
    "compute-node": {"cpus": 8},
    "container": {"tag": "sif"},
    "storage": {"tier": "project", "label": True},
    "queue": {},
    "retry": {"count": 2},
    "checkpoint": {},
    "resources": {},
    "dependency": {"label": True},
    "amr": {},
    "wave": {"label": True},
    "gauge": {},
    "track": {},
    "topo": {},
    "riemann": {},
}


#: Glyphs whose cell shows several variants side by side: (word printed below, params).
_VARIANTS: dict[str, tuple[tuple[str, dict[str, Any]], ...]] = {
    "storage": tuple((tier, {"tier": tier}) for tier in ("scratch", "project", "home", "archive")),
    "compute-node": (("", {"cpus": 8}), ("gpu", {"gpu": True})),
}


def _variants(scene: Scene, name: str, x: float, y: float, th: Theme) -> None:
    """Draw the variants of one glyph in a grid of two columns in the 120 by 90 px area.

    An empty word means that the glyph prints its own label, at the same baseline.
    """
    items = _VARIANTS[name]
    rows = (len(items) + 1) // 2
    cw, ch = _W / 2, _H / rows
    for i, (word, params) in enumerate(items):
        gx, gy = x + (i % 2) * cw, y + (i // 2) * ch
        if word:
            scene.glyph(name, gx + 4, gy, cw - 8, ch - 15, **params)
            family = "mono" if name == "compute-node" else "sans"  # as the glyph prints it
            scene.text(
                gx + cw / 2, gy + ch - 3.5, word, size=11, fill=th.colors.ink, family=family,
                anchor="middle",
            )  # fmt: skip
        else:
            scene.glyph(name, gx + 4, gy, cw - 8, ch, **params)


def glyph_sheet(theme: str | Theme = "light", columns: int = 4) -> Scene:
    """Draw every registered glyph at 120 by 90 px with its name and description.

    ``storage`` shows its four tiers and ``compute-node`` shows a CPU node and a
    GPU node, side by side in the same area.
    """
    th = load_theme(theme)
    c = th.colors
    scene = Scene(theme=th, title="Glyphs", desc="Contact sheet of the registered glyphs")
    scene.text(24, 36, "Glyphs", size=18, weight=600, fill=c.ink)
    scene.text(24, 56, _NOTICE, size=11, fill=c.muted)
    glyphs = available_glyphs()
    columns = max(1, columns)
    top = 76.0
    text_w = _CELL_W - 12
    row_h = 0.0
    y = top
    for i, (name, description) in enumerate(glyphs.items()):
        col = i % columns
        if col == 0 and i:
            y += row_h
            row_h = 0.0
        x = 24 + col * (_CELL_W + 12)
        lines = wrap(description, text_w, 11, max_lines=3)
        height = 10 + _H + 10 + 16 + 14 * 3 + 4
        scene.rect(x, y, _CELL_W, height, fill=c.card, stroke=c.hair, rx=4)
        if name in _VARIANTS:
            _variants(scene, name, x + (_CELL_W - _W) / 2, y + 10, th)
        else:
            params = dict(_SAMPLES.get(name, {"dims": _DIMS[:2]}))
            scene.glyph(name, x + (_CELL_W - _W) / 2, y + 10, _W, _H, **params)
        scene.text(x + 8, y + 10 + _H + 20, name, size=12, family="mono", fill=c.ink)
        for k, line in enumerate(lines):
            scene.text(x + 8, y + 10 + _H + 36 + 14 * k, line, size=11, fill=c.muted)
        row_h = max(row_h, height + 12)
    scene.fit(margin=24)
    return scene


_SHAPE_MEANING = {
    "rect": "plain rectangle",
    "card": "data. The default",
    "pill": "operation",
    "circle": "operation symbol",
    "diamond": "decision",
    "hexagon": "event or case",
    "cylinder": "storage",
    "stack": "array of items or jobs",
    "document": "file or outside code",
    "folder": "a batch job",
    "chip": "compute node",
    "frame": "container",
}


def shape_sheet(theme: str | Theme = "light", columns: int = 4) -> Scene:
    """Draw the twelve node shapes with their names: plain, selected and at key size.

    The dotted rectangle in each shape is the inner box that the shape returns.
    The key size (24 by 16 px) is the size of the shapes in a figure key.
    """
    th = load_theme(theme)
    c = th.colors
    scene = Scene(theme=th, title="Node shapes", desc="The twelve node shapes of okasa")
    scene.text(24, 36, "Node shapes", size=18, weight=600, fill=c.ink)
    scene.text(
        24,
        56,
        "Outlines follow the box. They carry no sizes. Dotted: the inner box for content.",
        size=11,
        fill=c.muted,
    )
    columns = max(1, columns)
    cell_w, cell_h = 196.0, 140.0
    top = 76.0
    for i, name in enumerate(SHAPES):
        col, row = i % columns, i // columns
        x = 24 + col * (cell_w + 12)
        y = top + row * (cell_h + 12)
        scene.rect(x, y, cell_w, cell_h, fill=c.card, stroke=c.hair, rx=4)
        square = name in ("circle", "diamond")
        box = Box(x + 14, y + 14, 64 if square else 96, 64)
        inner = draw_shape(scene, name, box, th, stroke=c.ink)
        if inner.w > 0 and inner.h > 0:
            scene.rect(inner.x, inner.y, inner.w, inner.h, stroke=c.edge, sw=1, dash="1 2")
        if name == "frame":  # a sample tag over the filled tag on the top wall
            band = frame_tag(box)
            badge(scene, band.x, band.cy + 4, "image", fill=c.ink, ink=c.card)
        elif name == "folder":  # a sample job name where layouts print it
            tab = folder_tab(box)
            scene.text(tab.x + 9, tab.y + tab.h / 2 + 4, "job", size=11, weight=600, fill=c.ink)
        small = Box(x + 130, y + 18, 32, 32) if square else Box(x + 124, y + 18, 40, 30)
        draw_shape(scene, name, small, th, stroke=c.ink, selected=True)
        scene.text(x + 144, y + 66, "selected", size=11, fill=c.muted, anchor="middle")
        key = Box(x + 164, y + 96, 16, 16) if square else Box(x + 160, y + 96, 24, 16)
        draw_shape(scene, name, key, th, sw=1.0)
        scene.text(x + 172, y + 126, "key", size=11, fill=c.muted, anchor="middle")
        scene.text(x + 14, y + 104, name, size=12, family="mono", fill=c.ink)
        scene.text(x + 14, y + 122, _SHAPE_MEANING[name], size=11, fill=c.muted)
    scene.fit(margin=24)
    return scene
