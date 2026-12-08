"""Normalization of a checked icon to the square grid of its pack.

The view box is scaled uniformly so its longer side fills the grid, and
centred. ``translate`` is folded into the coordinates. Numbers are rounded to
two decimals. Strokes scale with the geometry. The output root is
``<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 G G">`` with the
presentation attributes of the source root.
"""

from __future__ import annotations

from dataclasses import dataclass
from xml.sax.saxutils import quoteattr

from okasa.icons.pathdata import map_path, write_path
from okasa.icons.sanitize import PAINT, SVG_NS, Element, Sanitized

__all__ = ["Normalized", "normalize", "number"]

#: Geometry attributes in the order they are written. Points are mapped, lengths scaled.
_POINT_PAIRS: dict[str, tuple[tuple[str, str], ...]] = {
    "rect": (("x", "y"),),
    "circle": (("cx", "cy"),),
    "ellipse": (("cx", "cy"),),
    "line": (("x1", "y1"), ("x2", "y2")),
}
_LENGTH_KEYS: dict[str, tuple[str, ...]] = {
    "rect": ("width", "height", "rx", "ry"),
    "circle": ("r",),
    "ellipse": ("rx", "ry"),
}


def number(value: float) -> str:
    """Write a number with at most two decimals and no trailing zeros."""
    text = f"{round(float(value), 2):.2f}".rstrip("0").rstrip(".")
    return "0" if text in ("-0", "") else text


@dataclass(frozen=True)
class Normalized:
    """A normalized icon.

    Attributes
    ----------
    svg
        The SVG text on the grid.
    strokes
        The stroke width on the grid of every stroked shape, in drawing order.
    """

    svg: str
    strokes: tuple[float, ...]


class _Writer:
    def __init__(self, scale: float, ox: float, oy: float) -> None:
        self.scale = scale
        self.ox = ox
        self.oy = oy
        self.lines: list[str] = []
        self.strokes: list[float] = []

    def point(self, x: float, y: float, dx: float, dy: float) -> tuple[float, float]:
        return (x + dx) * self.scale + self.ox, (y + dy) * self.scale + self.oy

    def paint(self, el: Element) -> str:
        out = ""
        for key in PAINT:
            if key not in el.paint:
                continue
            value = el.paint[key]
            if key == "stroke-width":
                value = number(float(value) * self.scale)
            elif key == "stroke-dasharray" and value != "none":
                value = " ".join(number(float(v) * self.scale) for v in value.split())
            out += f" {key}={quoteattr(value)}"
        return out

    def shape(self, el: Element, dx: float, dy: float) -> str:
        attrs = ""
        for kx, ky in _POINT_PAIRS.get(el.tag, ()):
            if kx in el.geometry or ky in el.geometry:
                x, y = self.point(el.geometry.get(kx, 0.0), el.geometry.get(ky, 0.0), dx, dy)
                attrs += f' {kx}="{number(x)}" {ky}="{number(y)}"'
        for key in _LENGTH_KEYS.get(el.tag, ()):
            if key in el.geometry:
                attrs += f' {key}="{number(el.geometry[key] * self.scale)}"'
        if el.tag in ("polyline", "polygon"):
            pairs = (self.point(x, y, dx, dy) for x, y in el.points)
            attrs += ' points="' + " ".join(f"{number(x)},{number(y)}" for x, y in pairs) + '"'
        if el.tag == "path":
            mapped = map_path(el.path, lambda x, y: self.point(x, y, dx, dy), self.scale)
            attrs += f" d={quoteattr(write_path(mapped, number))}"
        return attrs

    def write(
        self, items: list[Element], dx: float, dy: float, inherited: dict[str, str], depth: int
    ) -> None:
        pad = "  " * depth
        for el in items:
            ex, ey = dx + el.dx, dy + el.dy
            paint = {**inherited, **el.paint}
            if el.tag == "g":
                self.lines.append(f"{pad}<g{self.paint(el)}>")
                self.write(el.children, ex, ey, paint, depth + 1)
                self.lines.append(f"{pad}</g>")
                continue
            if paint.get("stroke", "none") != "none":
                self.strokes.append(float(paint.get("stroke-width", "1")) * self.scale)
            self.lines.append(f"{pad}<{el.tag}{self.shape(el, ex, ey)}{self.paint(el)}/>")


def normalize(icon: Sanitized, grid: int) -> Normalized:
    """Write a checked icon as SVG text on a ``grid`` × ``grid`` view box."""
    view = icon.view
    scale = grid / max(view.w, view.h)
    ox = (grid - view.w * scale) / 2 - view.x * scale
    oy = (grid - view.h * scale) / 2 - view.y * scale
    root = icon.root
    paint = dict(root.paint)
    if "stroke-width" not in paint and abs(scale - 1) > 1e-9:
        paint["stroke-width"] = "1"  # the SVG default, written so that it scales
    writer = _Writer(scale, ox, oy)
    head = writer.paint(Element("svg", paint=paint))
    writer.lines.append(f'<svg xmlns="{SVG_NS}" viewBox="0 0 {grid} {grid}"{head}>')
    writer.write(root.children, root.dx, root.dy, paint, 1)
    writer.lines.append("</svg>")
    return Normalized(svg="\n".join(writer.lines) + "\n", strokes=tuple(writer.strokes))
