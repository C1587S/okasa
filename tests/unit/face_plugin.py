"""A toy face module for the registry tests. It registers itself on import, as a built-in face does.

Not a real face: it draws a plain box with one row per dimension (synthetic).
"""

from __future__ import annotations

from typing import Any

from okasa.faces import Face, FaceContext, FaceGeometry, register
from okasa.scene.primitives import Box, Group, Port
from okasa.scene.text import text_width

ROW = 20.0
PAD = 6.0


@register("tui")
class ToyRowFace(Face):
    """A box with a header and one row per dimension (test face)."""

    def measure(self, node: Any, ctx: FaceContext) -> FaceGeometry:
        dims = node.dims or ()
        texts = [text_width(node.label, 12, "sans")]
        texts += [text_width(d.name, 12, "mono") for d in dims]
        w = max(120.0, max(texts) + 2 * PAD)
        rows = {f"{node.id}#{d.name}": Box(0, ROW * (i + 1), w, ROW) for i, d in enumerate(dims)}
        ports = [Port(0, ROW / 2, node.id, None, "in", "left")]
        ports += [Port(w, ROW / 2, node.id, None, "out", "right")]
        for row, box in rows.items():
            ports.append(Port(0, box.cy, node.id, row, "in", "left"))
            ports.append(Port(w, box.cy, node.id, row, "out", "right"))
        return FaceGeometry(w, ROW * (1 + len(dims)), rows, {p.id: p for p in ports})

    def draw(self, group: Group, node: Any, geometry: FaceGeometry, ctx: FaceContext) -> None:
        c = ctx.theme.colors
        group.rect(0, 0, geometry.w, geometry.h, fill=c.card, stroke=c.edge)
        group.text(PAD, 14, node.label, size=12, fill=c.ink, family="sans")
        for row, box in geometry.rows.items():
            g = group.group(role="row", data={"row": row})
            g.text(PAD, box.y + 14, row.split("#", 1)[1], size=12, fill=c.ink, family="mono")
