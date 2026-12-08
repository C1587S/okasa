"""Safe custom SVG glyphs.

:func:`sanitize_svg` turns SVG text into scene primitives. It keeps a small
whitelist of shapes and presentation attributes. Everything else is dropped.
:func:`register_svg_glyph` registers the result as a glyph.

The strict profile of icon packs (``okasa.icons``) shares the
parser: :func:`local_name`, :func:`parse_number`, :func:`parse_points`,
:func:`parse_translate`, :func:`parse_view_box` and :func:`svg_items`.
"""

from __future__ import annotations

import dataclasses
import math
import re
import xml.etree.ElementTree as ET

from okasa.glyphs import GlyphContext, register_glyph
from okasa.scene.primitives import (
    Box,
    Circle,
    Group,
    Item,
    Line,
    Path,
    Polygon,
    Rect,
    Style,
    Viewport,
)
from okasa.themes import Theme

__all__ = [
    "local_name",
    "parse_number",
    "parse_points",
    "parse_translate",
    "parse_view_box",
    "register_svg_glyph",
    "sanitize_svg",
    "svg_items",
]

_MAX_CHARS = 200_000
_MAX_ELEMENTS = 2_000
_MAX_DEPTH = 16
_MAX_PATH = 20_000

_UNSAFE_DECL = re.compile(r"<!\s*(DOCTYPE|ENTITY)", re.IGNORECASE)
_PATH_DATA = re.compile(r"^[MmLlHhVvCcSsQqTtAaZz0-9eE+\-.,\s]*$")
_NUMBER = re.compile(r"^[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?(?:px)?$")
_FLOAT = re.compile(r"[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?")
_HEX = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")
_DASH = re.compile(r"^[0-9.,\s]+$")
_TRANSFORM = re.compile(r"\s*([A-Za-z]+)\s*\(([^()]*)\)\s*")

_TOKENS = frozenset({"currentcolor", "ink", "muted", "card", "edge"})
_NAMED = frozenset(
    {
        "black", "white", "gray", "grey", "silver", "red", "green", "blue", "yellow",
        "orange", "purple", "teal", "navy", "maroon", "olive", "brown", "pink", "lime",
        "aqua", "cyan", "magenta", "fuchsia",
    }
)  # fmt: skip
_SHAPES = frozenset({"rect", "circle", "ellipse", "line", "polyline", "polygon", "path"})
_LINECAPS = frozenset({"butt", "round", "square"})
_LINEJOINS = frozenset({"miter", "round", "bevel"})
_KAPPA = 0.5522847498


def local_name(tag: str) -> str:
    """Return the name of an element without its namespace. Comments give ``""``."""
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def parse_number(value: str | None, name: str, default: float | None = None) -> float:
    """Read a plain finite number, with an optional ``px`` suffix.

    Raises
    ------
    ValueError
        When the value is missing and there is no default, is not a plain
        number or is not finite. The message names the attribute.
    """
    if value is None:
        if default is None:
            raise ValueError(f"missing attribute {name!r}")
        return default
    text = value.strip()
    if not _NUMBER.match(text):
        raise ValueError(f"attribute {name!r} is not a plain number: {value!r}")
    number = float(text.removesuffix("px"))
    if not math.isfinite(number):
        raise ValueError(f"attribute {name!r} is not finite")
    return number


def _unit(value: str) -> float | None:
    text = value.strip()
    if not _NUMBER.match(text):
        return None
    number = float(text.removesuffix("px"))
    return min(1.0, max(0.0, number)) if math.isfinite(number) else None


def _colour(value: str) -> str | None:
    text = value.strip()
    low = text.lower()
    if low == "none" or _HEX.match(text):
        return low
    if low == "currentcolor":
        return "currentColor"
    if low in _TOKENS or low in _NAMED:
        return low
    return None


def _style_of(attrs: dict[str, str], inherited: dict[str, str]) -> Style:
    """Build a style from the allowed presentation attributes."""
    merged = {**inherited, **attrs}
    fill = _colour(merged["fill"]) if "fill" in merged else None
    stroke = _colour(merged["stroke"]) if "stroke" in merged else None
    width = 1.0
    if "stroke-width" in merged and _NUMBER.match(merged["stroke-width"].strip()):
        width = min(20.0, max(0.0, float(merged["stroke-width"].strip().removesuffix("px"))))
    dash = merged.get("stroke-dasharray", "").strip()
    cap, join = merged.get("stroke-linecap", "").strip(), merged.get("stroke-linejoin", "").strip()
    return Style(
        fill="currentColor" if fill is None else (None if fill == "none" else fill),
        stroke=None if stroke in (None, "none") else stroke,
        stroke_width=width,
        dash=dash if dash and _DASH.match(dash) else None,
        opacity=_unit(merged["opacity"]) if "opacity" in merged else None,
        fill_opacity=_unit(merged["fill-opacity"]) if "fill-opacity" in merged else None,
        stroke_opacity=_unit(merged["stroke-opacity"]) if "stroke-opacity" in merged else None,
        linecap=cap if cap in _LINECAPS else None,
        linejoin=join if join in _LINEJOINS else None,
    )


_PRESENTATION = (
    "fill",
    "stroke",
    "stroke-width",
    "stroke-dasharray",
    "opacity",
    "fill-opacity",
    "stroke-opacity",
    "stroke-linecap",
    "stroke-linejoin",
)


def _attributes(el: ET.Element) -> dict[str, str]:
    """Keep only plain presentation attributes. Namespaced names and others are dropped."""
    return {k: v for k, v in el.attrib.items() if k in _PRESENTATION}


def parse_translate(text: str | None) -> tuple[float, float]:
    """Return the offset of a ``transform`` made of ``translate`` steps only.

    Raises
    ------
    ValueError
        For any other transform, or bad arguments. The message names the transform.
    """
    if text is None or not text.strip():
        return 0.0, 0.0
    dx = dy = 0.0
    pos = 0
    while pos < len(text):
        m = _TRANSFORM.match(text, pos)
        if not m:
            raise ValueError(f"unsupported transform {text.strip()!r}")
        name, args = m.group(1), m.group(2)
        if name != "translate":
            raise ValueError(f"unsupported transform {name!r}. Only translate is allowed")
        parts = [p for p in re.split(r"[\s,]+", args.strip()) if p]
        if not 1 <= len(parts) <= 2:
            raise ValueError(f"bad translate arguments {args!r}")
        dx += parse_number(parts[0], "translate")
        dy += parse_number(parts[1], "translate") if len(parts) == 2 else 0.0
        pos = m.end()
    return dx, dy


def parse_points(text: str | None, name: str) -> tuple[tuple[float, float], ...]:
    """Read the ``points`` of a ``polyline`` or ``polygon`` named ``name``.

    Raises
    ------
    ValueError
        When the text holds more than numbers or fewer than two complete points.
    """
    rest = _FLOAT.sub("", text or "")
    if re.sub(r"[\s,]", "", rest):
        raise ValueError(f"{name} points hold more than numbers")
    values = [float(v) for v in _FLOAT.findall(text or "")]
    if len(values) < 4 or len(values) % 2:
        raise ValueError(f"{name} needs at least two complete points")
    return tuple(zip(values[0::2], values[1::2], strict=True))


def _ellipse_path(cx: float, cy: float, rx: float, ry: float) -> str:
    kx, ky = rx * _KAPPA, ry * _KAPPA

    def p(*v: float) -> str:
        return " ".join(f"{n:.4g}" for n in v)

    return (
        f"M{p(cx - rx, cy)} C{p(cx - rx, cy - ky, cx - kx, cy - ry, cx, cy - ry)} "
        f"C{p(cx + kx, cy - ry, cx + rx, cy - ky, cx + rx, cy)} "
        f"C{p(cx + rx, cy + ky, cx + kx, cy + ry, cx, cy + ry)} "
        f"C{p(cx - kx, cy + ry, cx - rx, cy + ky, cx - rx, cy)} Z"
    )


def _shape(name: str, el: ET.Element, style: Style) -> Item | None:
    get, num = el.get, parse_number
    if name == "rect":
        w, h = num(get("width"), "width"), num(get("height"), "height")
        rx = num(get("rx"), "rx", 0.0)
        return Rect(
            num(get("x"), "x", 0.0), num(get("y"), "y", 0.0), max(w, 0.0), max(h, 0.0),
            max(rx, 0.0), style,
        )  # fmt: skip
    if name == "circle":
        return Circle(
            num(get("cx"), "cx", 0.0), num(get("cy"), "cy", 0.0),
            max(num(get("r"), "r"), 0.0), style,
        )  # fmt: skip
    if name == "ellipse":
        d = _ellipse_path(
            num(get("cx"), "cx", 0.0), num(get("cy"), "cy", 0.0),
            max(num(get("rx"), "rx"), 0.0), max(num(get("ry"), "ry"), 0.0),
        )  # fmt: skip
        return Path(d, style)
    if name == "line":
        return Line(
            num(get("x1"), "x1", 0.0), num(get("y1"), "y1", 0.0),
            num(get("x2"), "x2", 0.0), num(get("y2"), "y2", 0.0), style,
        )  # fmt: skip
    if name in ("polyline", "polygon"):
        return Polygon(parse_points(get("points"), name), name == "polygon", style)
    d = (get("d") or "").strip()
    if len(d) > _MAX_PATH or not _PATH_DATA.match(d):
        raise ValueError("path data holds characters other than commands and numbers")
    return Path(d, style) if d else None


class _Walker:
    def __init__(self) -> None:
        self.count = 0

    def children(self, parent: ET.Element, inherited: dict[str, str], depth: int) -> list[Item]:
        if depth > _MAX_DEPTH:
            raise ValueError("svg is nested too deeply")
        out: list[Item] = []
        for el in parent:
            name = local_name(el.tag)
            if name != "g" and name not in _SHAPES:
                continue  # dropped with its children
            self.count += 1
            if self.count > _MAX_ELEMENTS:
                raise ValueError("svg has too many elements")
            dx, dy = parse_translate(el.get("transform"))
            attrs = _attributes(el)
            if name == "g":
                inner = {k: v for k, v in {**inherited, **attrs}.items() if k != "opacity"}
                group = Group(dx=dx, dy=dy, opacity=_unit(attrs.get("opacity", "")))
                group.children = self.children(el, inner, depth + 1)
                out.append(group)
                continue
            item = _shape(name, el, _style_of(attrs, inherited))
            if item is None:
                continue
            if dx or dy:
                wrap = Group(dx=dx, dy=dy)
                wrap.children.append(item)
                item = wrap
            out.append(item)
        return out


def parse_view_box(root: ET.Element) -> Box:
    """Return the view box of an ``svg`` element, else its ``width`` and ``height``.

    Raises
    ------
    ValueError
        When neither is given, the numbers are bad or the size is not positive.
    """
    raw = root.get("viewBox")
    if raw is not None:
        parts = [p for p in re.split(r"[\s,]+", raw.strip()) if p]
        if len(parts) != 4:
            raise ValueError("viewBox needs four numbers")
        x, y, w, h = (parse_number(p, "viewBox") for p in parts)
    else:
        if root.get("width") is None or root.get("height") is None:
            raise ValueError("svg needs a viewBox or a width and a height")
        x, y = 0.0, 0.0
        w = parse_number(root.get("width"), "width")
        h = parse_number(root.get("height"), "height")
    if w <= 0 or h <= 0:
        raise ValueError("the view box must have a positive size")
    return Box(x, y, w, h)


def sanitize_svg(svg_text: str) -> tuple[Box, list[Item]]:
    """Convert SVG text into a view box and scene primitives.

    Only ``g`` (with ``translate`` transforms), ``rect``, ``circle``,
    ``ellipse``, ``line``, ``polyline``, ``polygon`` and ``path`` are kept,
    with a short list of presentation attributes. Colours are ``none``, hex,
    a short list of names, or the tokens ``currentColor``, ``ink``, ``muted``,
    ``card`` and ``edge``. Scripts, images, links, styles, text, event
    handlers and ``url(...)`` values never reach the output.

    Raises
    ------
    ValueError
        For a DOCTYPE or ENTITY declaration, invalid XML, an unsupported
        transform, bad numbers or bad path data.
    """
    if len(svg_text) > _MAX_CHARS:
        raise ValueError("svg text is too large")
    if _UNSAFE_DECL.search(svg_text):
        raise ValueError("DOCTYPE and ENTITY declarations are not allowed")
    try:
        root = ET.fromstring(svg_text)
    except ET.ParseError as error:
        raise ValueError(f"invalid svg: {error}") from error
    if local_name(root.tag) != "svg":
        raise ValueError("the root element must be svg")
    return svg_items(root)


def svg_items(root: ET.Element) -> tuple[Box, list[Item]]:
    """Convert a parsed ``svg`` element into its view box and scene primitives.

    The lenient walk of :func:`sanitize_svg`: elements other than ``g`` and the
    seven shapes are dropped with their children. The caller has already
    refused declarations and parsed the text.
    """
    view = parse_view_box(root)
    inherited = _attributes(root)
    return view, _Walker().children(root, inherited, 0)


def _resolve_colour(value: str | None, theme: Theme) -> str | None:
    if value is None:
        return None
    c = theme.colors
    table = {"currentColor": c.ink, "ink": c.ink, "muted": c.muted, "card": c.card, "edge": c.edge}
    return table.get(value, value)


def _resolve(items: list[Item], theme: Theme) -> list[Item]:
    out: list[Item] = []
    for item in items:
        if isinstance(item, Group):
            clone = dataclasses.replace(item, children=_resolve(item.children, theme))
            out.append(clone)
        elif isinstance(item, (Rect, Circle, Line, Polygon, Path)):
            style = dataclasses.replace(
                item.style,
                fill=_resolve_colour(item.style.fill, theme),
                stroke=_resolve_colour(item.style.stroke, theme),
            )
            out.append(dataclasses.replace(item, style=style))
    return out


def register_svg_glyph(name: str, svg_text: str, description: str) -> None:
    """Register a custom SVG as a glyph.

    The SVG is sanitized when this function runs, so errors surface early. The
    glyph draws the kept shapes in a viewport that fits the box.

    Parameters
    ----------
    name
        Glyph name, used as ``glyph="name"`` in specs.
    svg_text
        SVG source. See :func:`sanitize_svg` for what is kept.
    description
        One-line description shown in the glyph list.
    """
    view, items = sanitize_svg(svg_text)
    line = " ".join(description.split())
    if not line:
        raise ValueError("a custom glyph needs a description")

    def draw(g: Group, w: float, h: float, ctx: GlyphContext) -> None:
        vp = Viewport(x=1.0, y=1.0, w=max(1.0, w - 2), h=max(1.0, h - 2), view=view)
        vp.children.extend(_resolve(items, ctx.theme))
        g.add(vp)

    draw.__doc__ = line
    register_glyph(name)(draw)
