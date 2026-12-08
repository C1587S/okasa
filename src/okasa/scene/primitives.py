"""Scene primitives: the renderer-neutral drawing vocabulary.

A layout builds a :class:`Scene` from these items. A backend turns the scene
into SVG or HTML. Items hold resolved colours and coordinates in pixels.
They hold no science and no file formats.
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field, replace
from functools import lru_cache
from typing import Any, Literal, get_args

from okasa.scene.text import text_width
from okasa.themes import Theme, load_theme

__all__ = [
    "PORT_ENDS",
    "PORT_SIDES",
    "Box",
    "Canvas",
    "Circle",
    "Glyph",
    "Group",
    "Item",
    "Line",
    "Outline",
    "Path",
    "Polygon",
    "Port",
    "Rect",
    "Scene",
    "Span",
    "Style",
    "Text",
    "Viewport",
]

PortEnd = Literal["in", "out"]
PortSide = Literal["left", "right", "top", "bottom"]
#: Valid values of :attr:`Port.end` and :attr:`Port.side`.
PORT_ENDS: tuple[str, ...] = get_args(PortEnd)
PORT_SIDES: tuple[str, ...] = get_args(PortSide)


@dataclass(frozen=True)
class Box:
    """An axis-aligned rectangle."""

    x: float
    y: float
    w: float
    h: float

    @property
    def x2(self) -> float:
        return self.x + self.w

    @property
    def y2(self) -> float:
        return self.y + self.h

    @property
    def cx(self) -> float:
        return self.x + self.w / 2

    @property
    def cy(self) -> float:
        return self.y + self.h / 2

    def moved(self, dx: float, dy: float) -> Box:
        return Box(self.x + dx, self.y + dy, self.w, self.h)

    def grown(self, pad: float) -> Box:
        return Box(self.x - pad, self.y - pad, self.w + 2 * pad, self.h + 2 * pad)

    def union(self, other: Box) -> Box:
        x, y = min(self.x, other.x), min(self.y, other.y)
        return Box(x, y, max(self.x2, other.x2) - x, max(self.y2, other.y2) - y)

    def overlaps(self, other: Box, tolerance: float = 0.0) -> bool:
        return (
            self.x + tolerance < other.x2
            and other.x + tolerance < self.x2
            and self.y + tolerance < other.y2
            and other.y + tolerance < self.y2
        )


def _union(boxes: Sequence[Box]) -> Box | None:
    if not boxes:
        return None
    out = boxes[0]
    for box in boxes[1:]:
        out = out.union(box)
    return out


@dataclass(frozen=True)
class Style:
    """Paint of a shape. ``None`` for fill or stroke means not painted."""

    fill: str | None = None
    stroke: str | None = None
    stroke_width: float = 1.0
    dash: str | None = None
    opacity: float | None = None
    fill_opacity: float | None = None
    stroke_opacity: float | None = None
    linecap: str | None = None
    linejoin: str | None = None
    dash_offset: float | None = None


@dataclass(frozen=True)
class Rect:
    x: float
    y: float
    w: float
    h: float
    rx: float = 0.0
    style: Style = field(default_factory=Style)

    def bbox(self) -> Box:
        return Box(self.x, self.y, self.w, self.h)


@dataclass(frozen=True)
class Circle:
    cx: float
    cy: float
    r: float
    style: Style = field(default_factory=Style)

    def bbox(self) -> Box:
        return Box(self.cx - self.r, self.cy - self.r, 2 * self.r, 2 * self.r)


@dataclass(frozen=True)
class Line:
    x1: float
    y1: float
    x2: float
    y2: float
    style: Style = field(default_factory=Style)

    def bbox(self) -> Box:
        x, y = min(self.x1, self.x2), min(self.y1, self.y2)
        return Box(x, y, abs(self.x2 - self.x1), abs(self.y2 - self.y1))


@dataclass(frozen=True)
class Polygon:
    """A closed polygon, or an open polyline when ``closed`` is False."""

    points: tuple[tuple[float, float], ...]
    closed: bool = True
    style: Style = field(default_factory=Style)

    def bbox(self) -> Box:
        xs = [p[0] for p in self.points]
        ys = [p[1] for p in self.points]
        return Box(min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys))


_NUMBER = re.compile(r"-?\d+(?:\.\d+)?(?:e-?\d+)?")


@dataclass(frozen=True)
class Path:
    """A path in SVG path syntax with absolute coordinates."""

    d: str
    style: Style = field(default_factory=Style)

    def bbox(self) -> Box:
        numbers = [float(n) for n in _NUMBER.findall(self.d)]
        xs, ys = numbers[0::2], numbers[1::2]
        if not xs or not ys:
            return Box(0, 0, 0, 0)
        return Box(min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys))


def _num(value: float) -> str:
    """A coordinate with at most two decimals, as a placed outline writes it."""
    text = f"{round(value, 2):.2f}".rstrip("0").rstrip(".")
    return "0" if text in ("-0", "") else text


@lru_cache(maxsize=1024)
def _tokens(cp: int) -> tuple[str, ...]:
    """Path tokens of an outline of the math table, in font units with y down."""
    from okasa.math import metrics  # here, not at the top: okasa.math draws with this module

    return metrics.glyph(cp).outline


@lru_cache(maxsize=1024)
def _outline_data(cp: int) -> str:
    """Path data of an outline in font units, written as compactly as the table holds it."""
    out: list[str] = []
    after_number = False
    for tok in _tokens(cp):
        if tok.isalpha():
            out.append(tok)
            after_number = False
        else:
            out.append((" " if after_number else "") + tok)
            after_number = True
    return "".join(out)


@lru_cache(maxsize=1024)
def _extent(cp: int) -> tuple[float, float, float, float] | None:
    """Least and greatest x and y of the points of an outline, in font units."""
    numbers = [float(t) for t in _tokens(cp) if not t.isalpha()]
    xs, ys = numbers[0::2], numbers[1::2]
    if not xs or not ys:
        return None
    return min(xs), min(ys), max(xs), max(ys)


def _span(lo: float, hi: float, k: float, origin: float) -> tuple[float, float]:
    """Placed and rounded ends of a range of font units. Rounding keeps the order of values."""
    a, b = float(_num(lo * k + origin)), float(_num(hi * k + origin))
    return min(a, b), max(a, b)


@dataclass(frozen=True)
class Outline:
    """A glyph of the math outline table, placed and scaled.

    The SVG backend stores each outline once per figure in ``<defs>`` and
    places it with ``<use>``. A backend without ``<use>`` draws
    :meth:`to_path`. The box and the paint are those of that path, so code that
    walks a scene sees an outline as it saw the placed path.

    Attributes
    ----------
    cp
        Code point of the outline in the table of :mod:`okasa.math.metrics`.
    x, y
        Origin of the outline: the left end of its baseline, in px.
    scale
        Pixels per font unit: the size in px over the units per em.
    style
        Paint. The glyphs of a formula paint ``currentColor``.
    """

    cp: int
    x: float
    y: float
    scale: float
    style: Style = field(default_factory=Style)

    def outline(self) -> str:
        """Return the path data of the outline in font units with y down, as ``<defs>`` holds it."""
        return _outline_data(self.cp)

    def to_path(self) -> Path:
        """Return the outline as a :class:`Path`, placed, with coordinates rounded to 0.01 px."""
        out: list[str] = []
        axis = 0
        after_number = False
        for tok in _tokens(self.cp):
            if tok.isalpha():
                out.append(tok)
                axis = 0
                after_number = False
                continue
            value = float(tok) * self.scale + (self.y if axis else self.x)
            axis ^= 1
            out.append((" " if after_number else "") + _num(value))
            after_number = True
        return Path("".join(out), self.style)

    def bbox(self) -> Box:
        """Return the box of the placed points of the outline. It equals ``to_path().bbox()``."""
        extent = _extent(self.cp)
        if extent is None:
            return Box(self.x, self.y, 0, 0)
        x0, x1 = _span(extent[0], extent[2], self.scale, self.x)
        y0, y1 = _span(extent[1], extent[3], self.scale, self.y)
        return Box(x0, y0, x1 - x0, y1 - y0)


@dataclass(frozen=True)
class Span:
    """A run of text with its own paint inside a :class:`Text`."""

    text: str
    fill: str | None = None
    weight: int | None = None
    italic: bool | None = None
    family: str | None = None


@dataclass(frozen=True)
class Text:
    """One line of text.

    Attributes
    ----------
    x, y
        Anchor point. ``y`` is the baseline.
    text
        A string, or spans for several paints on one line.
    family
        ``sans``, ``serif`` or ``mono``. The theme maps it to a font stack.
    anchor
        ``start``, ``middle`` or ``end``.
    rotate
        Rotation in degrees around the anchor point.
    letter_spacing
        Extra space per character in em.
    """

    x: float
    y: float
    text: str | tuple[Span, ...]
    size: float = 12.0
    fill: str = "#000000"
    family: str = "sans"
    weight: int = 400
    italic: bool = False
    anchor: str = "start"
    rotate: float | None = None
    letter_spacing: float = 0.0
    opacity: float | None = None

    @property
    def plain(self) -> str:
        """The text without paint."""
        if isinstance(self.text, str):
            return self.text
        return "".join(span.text for span in self.text)

    @property
    def width(self) -> float:
        if isinstance(self.text, str):
            return text_width(self.text, self.size, self.family, self.weight, self.letter_spacing)
        return sum(
            text_width(
                s.text,
                self.size,
                s.family or self.family,
                s.weight or self.weight,
                self.letter_spacing,
            )
            for s in self.text
        )

    def bbox(self) -> Box:
        w, h = self.width, self.size * 1.15
        x = self.x - (w if self.anchor == "end" else w / 2 if self.anchor == "middle" else 0)
        y = self.y - self.size * 0.86
        if self.rotate is not None and abs(abs(self.rotate) - 90) < 1e-6:
            # vertical text: the run extends along y instead of x
            before = w if self.anchor == "end" else w / 2 if self.anchor == "middle" else 0.0
            if self.rotate < 0:  # reads bottom to top
                return Box(self.x - self.size * 0.86, self.y - w + before, h, w)
            return Box(self.x - self.size * 0.29, self.y - before, h, w)
        return Box(x, y, w, h)


@dataclass(frozen=True)
class Glyph:
    """A reference to a registered glyph, drawn inside a box.

    The glyph registry expands it into primitives when the scene is rendered.
    """

    kind: str
    x: float
    y: float
    w: float
    h: float
    params: dict[str, Any] = field(default_factory=dict)

    def bbox(self) -> Box:
        return Box(self.x, self.y, self.w, self.h)


@dataclass(frozen=True)
class Port:
    """The point where an edge or a link meets a node or one of its rows.

    A port draws nothing and has no box. Backends skip it. Viewers and tests
    read it through :meth:`Scene.ports`.

    Attributes
    ----------
    x, y
        Anchor point, in the coordinates of the group that holds the port.
    node
        Id of the node.
    row
        Id of the row, for example ``tree#hierid``, or ``None`` for the node port.
    end
        ``in`` or ``out``.
    side
        ``left``, ``right``, ``top`` or ``bottom``: the side of the node it sits on.
    """

    x: float
    y: float
    node: str
    row: str | None
    end: PortEnd
    side: PortSide

    def __post_init__(self) -> None:
        if self.end not in PORT_ENDS:
            raise ValueError(f"unknown port end {self.end!r}. Ends: {', '.join(PORT_ENDS)}")
        if self.side not in PORT_SIDES:
            raise ValueError(f"unknown port side {self.side!r}. Sides: {', '.join(PORT_SIDES)}")

    @property
    def id(self) -> str:
        """``<end>:<row id or node id>``, for example ``in:tree#hierid``."""
        return f"{self.end}:{self.row if self.row is not None else self.node}"

    def bbox(self) -> None:
        """A port has no box."""
        return None

    def moved(self, dx: float, dy: float) -> Port:
        """Return the port shifted by an offset."""
        return replace(self, x=self.x + dx, y=self.y + dy)


class Canvas:
    """Something that holds items. Scenes and groups share these helpers."""

    children: list[Item]

    def add(self, item: Item) -> Item:
        """Append an item and return it."""
        self.children.append(item)
        return item

    def rect(
        self,
        x: float,
        y: float,
        w: float,
        h: float,
        *,
        fill: str | None = None,
        stroke: str | None = None,
        sw: float = 1.0,
        rx: float = 0.0,
        dash: str | None = None,
        opacity: float | None = None,
        fill_opacity: float | None = None,
    ) -> Rect:
        style = Style(fill, stroke, sw, dash, opacity, fill_opacity)
        item = Rect(x, y, w, h, rx, style)
        self.children.append(item)
        return item

    def circle(
        self,
        cx: float,
        cy: float,
        r: float,
        *,
        fill: str | None = None,
        stroke: str | None = None,
        sw: float = 1.0,
        dash: str | None = None,
        opacity: float | None = None,
    ) -> Circle:
        item = Circle(cx, cy, r, Style(fill, stroke, sw, dash, opacity))
        self.children.append(item)
        return item

    def line(
        self,
        x1: float,
        y1: float,
        x2: float,
        y2: float,
        *,
        stroke: str,
        sw: float = 1.0,
        dash: str | None = None,
        cap: str | None = None,
        opacity: float | None = None,
        dash_offset: float | None = None,
    ) -> Line:
        style = Style(None, stroke, sw, dash, opacity, linecap=cap, dash_offset=dash_offset)
        item = Line(x1, y1, x2, y2, style)
        self.children.append(item)
        return item

    def polygon(
        self,
        points: Sequence[tuple[float, float]],
        *,
        fill: str | None = None,
        stroke: str | None = None,
        sw: float = 1.0,
        dash: str | None = None,
        opacity: float | None = None,
        fill_opacity: float | None = None,
        closed: bool = True,
    ) -> Polygon:
        style = Style(fill, stroke, sw, dash, opacity, fill_opacity, linejoin="round")
        item = Polygon(tuple((float(x), float(y)) for x, y in points), closed, style)
        self.children.append(item)
        return item

    def path(
        self,
        d: str,
        *,
        fill: str | None = None,
        stroke: str | None = None,
        sw: float = 1.0,
        dash: str | None = None,
        opacity: float | None = None,
        cap: str | None = "round",
    ) -> Path:
        style = Style(fill, stroke, sw, dash, opacity, linecap=cap, linejoin="round")
        item = Path(d, style)
        self.children.append(item)
        return item

    def text(
        self,
        x: float,
        y: float,
        text: str | Sequence[Span],
        *,
        size: float = 12.0,
        fill: str = "#000000",
        family: str = "sans",
        weight: int = 400,
        italic: bool = False,
        anchor: str = "start",
        rotate: float | None = None,
        letter_spacing: float = 0.0,
        opacity: float | None = None,
    ) -> Text:
        content = text if isinstance(text, str) else tuple(text)
        item = Text(
            x,
            y,
            content,
            size,
            fill,
            family,
            weight,
            italic,
            anchor,
            rotate,
            letter_spacing,
            opacity,
        )
        self.children.append(item)
        return item

    def group(
        self,
        *,
        id: str | None = None,
        node: str | None = None,
        role: str | None = None,
        title: str | None = None,
        dx: float = 0.0,
        dy: float = 0.0,
        opacity: float | None = None,
        data: dict[str, str] | None = None,
        color: str | None = None,
        aria_label: str | None = None,
    ) -> Group:
        item = Group(
            id=id,
            node=node,
            role=role,
            title=title,
            dx=dx,
            dy=dy,
            opacity=opacity,
            data=data or {},
            color=color,
            aria_label=aria_label,
        )
        self.children.append(item)
        return item

    def glyph(self, kind: str, x: float, y: float, w: float, h: float, **params: Any) -> Glyph:
        item = Glyph(kind, x, y, w, h, params)
        self.children.append(item)
        return item

    def arrow_head(
        self, x: float, y: float, angle: float, *, fill: str, size: float = 7.0
    ) -> Polygon:
        """Draw a filled arrow head with its tip at (x, y). ``angle`` is in radians."""
        c, s = math.cos(angle), math.sin(angle)
        bx, by = x - size * c, y - size * s
        half = 0.42 * size
        points = [(x, y), (bx + half * s, by - half * c), (bx - half * s, by + half * c)]
        return self.polygon(points, fill=fill)

    def arrow(
        self,
        x1: float,
        y1: float,
        x2: float,
        y2: float,
        *,
        stroke: str,
        sw: float = 1.2,
        dash: str | None = None,
        head: float = 7.0,
    ) -> None:
        """Draw a straight arrow from (x1, y1) to (x2, y2)."""
        angle = math.atan2(y2 - y1, x2 - x1)
        ex, ey = x2 - 0.8 * head * math.cos(angle), y2 - 0.8 * head * math.sin(angle)
        self.line(x1, y1, ex, ey, stroke=stroke, sw=sw, dash=dash)
        self.arrow_head(x2, y2, angle, fill=stroke, size=head)


@dataclass
class Group(Canvas):
    """A set of items that belong together.

    Attributes
    ----------
    node
        Id of the spec node that this group draws. Backends expose it, so
        viewers can link a shape to its node.
    role
        What the group is: ``node``, ``edge``, ``group``, ``legend``, ``panel``, ...
    title
        Tooltip text.
    dx, dy
        Offset of all children.
    data
        Extra attributes. Backends write each key as ``data-<key>``, for example
        ``{"row": "tree#hierid"}`` for a drawn row.
    color
        Current colour of the group. Children painted ``currentColor`` take it.
        A formula sets it from the ``ink`` token.
    aria_label
        Text for assistive technology. Backends mark the group as an image
        with this label. The ``title`` stays.
    """

    children: list[Item] = field(default_factory=list)
    id: str | None = None
    node: str | None = None
    role: str | None = None
    title: str | None = None
    dx: float = 0.0
    dy: float = 0.0
    opacity: float | None = None
    data: dict[str, str] = field(default_factory=dict)
    color: str | None = None
    aria_label: str | None = None

    def bbox(self) -> Box | None:
        boxes = [b for b in (child.bbox() for child in self.children) if b is not None]
        box = _union(boxes)
        return box.moved(self.dx, self.dy) if box else None


@dataclass
class Viewport(Canvas):
    """A box that shows its children in their own coordinate system.

    The children are drawn in the coordinates of ``view`` and scaled to fit the
    box, keeping the aspect ratio. Use it for artwork with its own units, such
    as a custom SVG glyph. Text inside a viewport is scaled too, so the minimum
    text size does not hold there. Keep text outside.
    """

    x: float = 0.0
    y: float = 0.0
    w: float = 0.0
    h: float = 0.0
    view: Box = field(default_factory=lambda: Box(0, 0, 100, 100))
    children: list[Item] = field(default_factory=list)

    def bbox(self) -> Box:
        return Box(self.x, self.y, self.w, self.h)


Item = Rect | Circle | Line | Polygon | Path | Outline | Text | Glyph | Group | Viewport | Port


@dataclass
class Scene(Canvas):
    """A finished drawing, ready for a backend.

    Attributes
    ----------
    width, height
        Size in pixels. Call :meth:`fit` to set them from the content.
    title, desc
        Accessible title and description.
    theme
        The theme whose tokens the items use.
    background
        Fill of the canvas. ``None`` uses the canvas colour of the theme.
        An empty string gives a transparent canvas.
    meta
        Free data for viewers, for example the layout name.
    """

    theme: Theme = field(default_factory=load_theme)
    width: float = 0.0
    height: float = 0.0
    title: str = ""
    desc: str = ""
    background: str | None = None
    children: list[Item] = field(default_factory=list)
    meta: dict[str, Any] = field(default_factory=dict)

    def bbox(self) -> Box | None:
        boxes = [b for b in (child.bbox() for child in self.children) if b is not None]
        return _union(boxes)

    def fit(self, margin: float = 24.0, min_width: float = 0.0, min_height: float = 0.0) -> Scene:
        """Set width and height from the content plus a margin on the right and bottom."""
        box = self.bbox()
        if box is not None:
            self.width = max(min_width, math.ceil(box.x2 + margin))
            self.height = max(min_height, math.ceil(box.y2 + margin))
        return self

    def walk(self) -> Iterator[tuple[Item, float, float]]:
        """Yield every item with the absolute offset of its group."""

        def visit(
            items: Sequence[Item], dx: float, dy: float
        ) -> Iterator[tuple[Item, float, float]]:
            for item in items:
                yield item, dx, dy
                if isinstance(item, Group):
                    yield from visit(item.children, dx + item.dx, dy + item.dy)

        yield from visit(self.children, 0.0, 0.0)

    def texts(self) -> list[tuple[Text, Box]]:
        """Return every text item with its absolute bounding box."""
        return [(i, i.bbox().moved(dx, dy)) for i, dx, dy in self.walk() if isinstance(i, Text)]

    def ports(self) -> dict[str, Port]:
        """Return every port by id, at its absolute position, in drawing order.

        Raises
        ------
        ValueError
            When two ports share an id. A port id names one end of one row or node.
        """
        out: dict[str, Port] = {}
        for item, dx, dy in self.walk():
            if not isinstance(item, Port):
                continue
            if item.id in out:
                raise ValueError(
                    f"port {item.id!r} is drawn twice. A port id is "
                    "'<end>:<row id or node id>' and is unique in a scene"
                )
            out[item.id] = item.moved(dx, dy)
        return out

    def node_boxes(self) -> dict[str, Box]:
        """Return the absolute bounding box of every group that draws a node."""
        out: dict[str, Box] = {}
        for item, dx, dy in self.walk():
            if isinstance(item, Group) and item.node and item.role == "node":
                box = item.bbox()
                if box is not None:
                    box = box.moved(dx, dy)
                    out[item.node] = out[item.node].union(box) if item.node in out else box
        return out
