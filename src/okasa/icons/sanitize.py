"""The strict SVG profile of icon packs. This is a security boundary.

Icons end up inside HTML pages, so the profile refuses instead of dropping.
Every refusal is an :class:`~okasa.icons.model.IconError` that names the file
and the element or attribute. Declarations (``DOCTYPE``, ``ENTITY``) and
processing instructions are refused before the text is parsed, so no entity
is ever expanded and nothing external is read. The parser is the one of
:mod:`okasa.glyphs.custom`.

The result is a small tree of checked values. :mod:`okasa.icons.normalize`
writes it back as SVG text on the grid.
"""

from __future__ import annotations

import math
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field

from okasa.glyphs.custom import local_name, parse_number, parse_points, parse_view_box
from okasa.icons.model import IconError
from okasa.icons.pathdata import Segment, parse_path
from okasa.scene.primitives import Box

__all__ = [
    "COLOURS",
    "DROPPED_ELEMENTS",
    "ELEMENTS",
    "LIMITS",
    "Element",
    "Sanitized",
    "sanitize_icon",
]

SVG_NS = "http://www.w3.org/2000/svg"
_XLINK_NS = "http://www.w3.org/1999/xlink"
_XML_NS = "http://www.w3.org/XML/1998/namespace"

#: Elements an icon may hold.
ELEMENTS: tuple[str, ...] = (
    "svg",
    "g",
    "path",
    "rect",
    "circle",
    "ellipse",
    "line",
    "polyline",
    "polygon",
)
#: Elements dropped on load with their content. The text of ``title`` may become the icon title.
DROPPED_ELEMENTS: tuple[str, ...] = ("title", "desc", "metadata")
#: Colours an icon may paint: one tone from the renderer.
COLOURS: tuple[str, ...] = ("none", "currentColor")
#: The limits of the profile.
LIMITS: dict[str, int] = {
    "bytes": 32 * 1024,
    "elements": 200,
    "depth": 8,
    "path_chars": 8000,
    "coordinate": 10_000,
}  # fmt: skip

_GEOMETRY: dict[str, tuple[str, ...]] = {
    "svg": ("viewBox", "width", "height"),
    "g": (),
    "path": ("d",),
    "rect": ("x", "y", "width", "height", "rx", "ry"),
    "circle": ("cx", "cy", "r"),
    "ellipse": ("cx", "cy", "rx", "ry"),
    "line": ("x1", "y1", "x2", "y2"),
    "polyline": ("points",),
    "polygon": ("points",),
}
_REQUIRED: dict[str, tuple[str, ...]] = {
    "path": ("d",),
    "rect": ("width", "height"),
    "circle": ("r",),
    "ellipse": ("rx", "ry"),
    "polyline": ("points",),
    "polygon": ("points",),
}
_LENGTHS = frozenset({"width", "height", "r", "rx", "ry"})
#: Presentation attributes kept, in the order they are written.
PAINT: tuple[str, ...] = (
    "fill",
    "fill-rule",
    "stroke",
    "stroke-width",
    "stroke-linecap",
    "stroke-linejoin",
    "stroke-dasharray",
    "opacity",
    "fill-opacity",
    "stroke-opacity",
)
_KEYWORDS: dict[str, tuple[str, ...]] = {
    "fill-rule": ("nonzero", "evenodd"),
    "stroke-linecap": ("butt", "round", "square"),
    "stroke-linejoin": ("miter", "round", "bevel"),
}
_OPACITIES = frozenset({"opacity", "fill-opacity", "stroke-opacity"})

_DECLARATION = re.compile(r"<!(?!--)\s*(\[CDATA\[|[A-Za-z]*)", re.IGNORECASE)
_XML_DECLARATION = re.compile(
    r"^<\?xml\s+version\s*=\s*([\"'])1\.\d\1"
    r"(?:\s+encoding\s*=\s*([\"'])[A-Za-z][A-Za-z0-9._-]*\2)?"
    r"(?:\s+standalone\s*=\s*([\"'])(?:yes|no)\3)?\s*\?>"
)
_FORBIDDEN_VALUE = re.compile(r"url\(|data:|javascript:", re.IGNORECASE)
_TRANSFORM = re.compile(r"\s*([A-Za-z]+)\s*\(([^()]*)\)\s*")
_SPACE = re.compile(r"\s+")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")

_FLATTEN = (
    "Apply the transform in your editor (ungroup, then convert objects to paths) and save again"
)


@dataclass
class Element:
    """One checked element.

    Attributes
    ----------
    tag
        One of :data:`ELEMENTS`.
    paint
        Kept presentation attributes, with colours written ``currentColor`` or ``none``.
    geometry
        Numeric geometry attributes.
    points
        Points of a ``polyline`` or ``polygon``.
    path
        Absolute segments of a ``path``.
    dx, dy
        The ``translate`` of the element.
    children
        Child elements of ``svg`` and ``g``.
    """

    tag: str
    paint: dict[str, str] = field(default_factory=dict)
    geometry: dict[str, float] = field(default_factory=dict)
    points: tuple[tuple[float, float], ...] = ()
    path: list[Segment] = field(default_factory=list)
    dx: float = 0.0
    dy: float = 0.0
    children: list[Element] = field(default_factory=list)


@dataclass(frozen=True)
class Sanitized:
    """A checked icon: its view box, its tree and the text of its ``title``."""

    view: Box
    root: Element
    title: str | None


def _qualified(name: str) -> str:
    """Write a parsed attribute or element name with its usual prefix."""
    if not name.startswith("{"):
        return name
    uri, _, local = name[1:].partition("}")
    if uri == SVG_NS:
        return local
    prefix = {_XLINK_NS: "xlink", _XML_NS: "xml"}.get(uri)
    return f"{prefix}:{local}" if prefix else f"{{{uri}}}{local}"


class _Check:
    """Walk one parsed file and build the tree, or refuse."""

    def __init__(self, file: str) -> None:
        self.file = file
        self.path_chars = 0

    def refuse(self, where: str, what: str) -> IconError:
        return IconError(f"{self.file}: {where}: {what}" if where else f"{self.file}: {what}")

    def number(self, where: str, name: str, value: str) -> float:
        try:
            number = parse_number(value, name)
        except ValueError as error:
            raise self.refuse(where, f"attribute {name!r}: {error}") from None
        if abs(number) > LIMITS["coordinate"]:
            raise self.refuse(where, f"attribute {name!r} is {value!r}, outside ±10,000")
        if name in _LENGTHS and number < 0:
            raise self.refuse(where, f"attribute {name!r} is negative: {value!r}")
        return number

    def coordinates(self, where: str, name: str, values: list[float]) -> None:
        for value in values:
            if not math.isfinite(value):
                raise self.refuse(where, f"attribute {name!r} holds a number that is not finite")
            if abs(value) > LIMITS["coordinate"]:
                raise self.refuse(where, f"attribute {name!r} holds {value:g}, outside ±10,000")

    def paint(self, where: str, name: str, value: str) -> str:
        text = value.strip()
        if name in ("fill", "stroke"):
            low = text.lower()
            if low == "currentcolor":
                return "currentColor"
            if low == "none":
                return "none"
            raise self.refuse(
                where,
                f"attribute {name!r} has colour {value!r}. Icons paint one tone: "
                f"{' or '.join(COLOURS)}. The renderer chooses the colour",
            )
        if name in _KEYWORDS:
            if text not in _KEYWORDS[name]:
                choices = ", ".join(_KEYWORDS[name])
                raise self.refuse(where, f"attribute {name!r} is {value!r}. Use one of: {choices}")
            return text
        if name == "stroke-dasharray":
            if text == "none":
                return text
            parts = [p for p in re.split(r"[\s,]+", text) if p]
            if not parts:
                raise self.refuse(where, "attribute 'stroke-dasharray' is empty")
            lengths = [self.number(where, name, part) for part in parts]
            if any(length < 0 for length in lengths):
                raise self.refuse(where, "attribute 'stroke-dasharray' holds a negative length")
            return " ".join(repr(length) for length in lengths)
        number = self.number(where, name, text)
        if name in _OPACITIES and not 0 <= number <= 1:
            raise self.refuse(where, f"attribute {name!r} is {value!r}. Use a number from 0 to 1")
        if number < 0:
            raise self.refuse(where, f"attribute {name!r} is negative: {value!r}")
        return text.removesuffix("px")

    def translate(self, where: str, value: str) -> tuple[float, float]:
        dx = dy = 0.0
        pos = 0
        while pos < len(value):
            match = _TRANSFORM.match(value, pos)
            if match is None:
                raise self.refuse(where, f"attribute 'transform' {value.strip()!r} is not valid")
            name, args = match.group(1), match.group(2)
            if name != "translate":
                raise self.refuse(
                    where,
                    f"attribute 'transform' uses {name!r}. Only translate is allowed. {_FLATTEN}",
                )
            parts = [p for p in re.split(r"[\s,]+", args.strip()) if p]
            if not 1 <= len(parts) <= 2:
                raise self.refuse(where, f"translate({args}) needs one or two numbers")
            dx += self.number(where, "transform", parts[0])
            dy += self.number(where, "transform", parts[1]) if len(parts) == 2 else 0.0
            pos = match.end()
        return dx, dy

    def attributes(self, el: ET.Element, tag: str) -> Element:
        where = f"<{tag}>"
        out = Element(tag)
        geometry = _GEOMETRY[tag]
        for key, value in el.attrib.items():
            name = _qualified(key)
            local = local_name(key)
            if key.startswith("{"):
                if local == "href":
                    raise self.refuse(where, f"attribute {name!r} is refused: icons hold no links")
                raise self.refuse(
                    where, f"attribute {name!r} is refused: namespaced attributes are not allowed"
                )
            if key.lower().startswith("on"):
                raise self.refuse(where, f"attribute {key!r} is refused: no event handlers")
            if key == "style":
                raise self.refuse(
                    where, "attribute 'style' is refused. Write fill and stroke as attributes"
                )
            if key == "href":
                raise self.refuse(where, "attribute 'href' is refused: icons hold no links")
            if _FORBIDDEN_VALUE.search(_SPACE.sub("", value)):
                raise self.refuse(
                    where,
                    f"attribute {key!r} is refused: a value with url( or data: is not allowed",
                )
            if key in ("id", "class") or key.startswith("data-"):
                continue  # dropped on load
            if key in geometry:
                self.geometry(out, where, key, value)
            elif key in PAINT:
                out.paint[key] = self.paint(where, key, value)
            elif key == "transform" and tag != "svg":
                out.dx, out.dy = self.translate(where, value)
            else:
                allowed = ", ".join([*geometry, *PAINT, *(("transform",) if tag != "svg" else ())])
                raise self.refuse(
                    where, f"attribute {key!r} is not allowed on <{tag}>. Allowed: {allowed}"
                )
        missing = [k for k in _REQUIRED.get(tag, ()) if k not in el.attrib]
        if missing:
            raise self.refuse(where, f"needs {' and '.join(repr(k) for k in missing)}")
        return out

    def geometry(self, out: Element, where: str, key: str, value: str) -> None:
        if key == "viewBox":
            return  # read with the view box of the root
        if key == "points":
            try:
                out.points = parse_points(value, out.tag)
            except ValueError as error:
                raise self.refuse(where, f"attribute 'points': {error}") from None
            self.coordinates(where, key, [v for p in out.points for v in p])
            return
        if key == "d":
            self.path_chars += len(value)
            if self.path_chars > LIMITS["path_chars"]:
                raise self.refuse("", "path data is longer than 8,000 characters in all")
            try:
                out.path = parse_path(value)
            except ValueError as error:
                raise self.refuse(where, f"attribute 'd': {error}") from None
            self.coordinates(where, key, [v for _, args in out.path for v in args])
            return
        out.geometry[key] = self.number(where, key, value)

    def children(self, parent: ET.Element, holder: Element, depth: int) -> None:
        for el in parent:
            tag = local_name(el.tag)
            uri = el.tag[1:].partition("}")[0] if el.tag.startswith("{") else ""
            if uri not in ("", SVG_NS):
                raise self.refuse(
                    f"<{_qualified(el.tag)}>",
                    "element is not in the SVG namespace. Save the file as plain SVG",
                )
            if tag in DROPPED_ELEMENTS:
                continue
            if tag not in ELEMENTS or tag == "svg":
                kept = ", ".join(e for e in ELEMENTS if e != "svg")
                what = "a nested svg" if tag == "svg" else f"element <{tag}>"
                raise self.refuse("", f"{what} is refused. Icons hold only: {kept}")
            item = self.attributes(el, tag)
            if tag == "g":
                self.children(el, item, depth + 1)
            else:
                inner = [local_name(c.tag) for c in el if local_name(c.tag) not in DROPPED_ELEMENTS]
                if inner:
                    raise self.refuse(
                        f"<{tag}>", f"holds <{inner[0]}>. Only svg and g hold elements"
                    )
            holder.children.append(item)


def _depth(el: ET.Element) -> int:
    return 1 + max((_depth(child) for child in el), default=0)


def _title(root: ET.Element) -> str | None:
    for child in root:
        if local_name(child.tag) == "title":
            text = _SPACE.sub(" ", _CONTROL.sub(" ", "".join(child.itertext()))).strip()
            return text[:200] or None
    return None


def sanitize_icon(data: bytes | str, *, file: str) -> Sanitized:
    """Check one icon file against the strict profile and read it.

    Parameters
    ----------
    data
        The file content. Bytes must be UTF-8.
    file
        The name to put in messages, for example ``storms/storm.svg``.

    Raises
    ------
    IconError
        On the first refusal. The message starts with ``file`` and names the
        element or the attribute.
    """
    raw = data.encode("utf-8") if isinstance(data, str) else data
    if len(raw) > LIMITS["bytes"]:
        raise IconError(f"{file}: the file has {len(raw):,} bytes. The limit is 32 KB")
    try:
        text = raw.decode("utf-8-sig") if isinstance(data, bytes) else data
    except UnicodeDecodeError:
        raise IconError(f"{file}: the file is not UTF-8 text") from None
    found = _DECLARATION.search(text)
    if found is not None:
        word = found.group(1).upper()
        if word.startswith("["):
            raise IconError(f"{file}: CDATA sections (<![CDATA[) are refused. Icons hold no text")
        raise IconError(
            f"{file}: <!{word} is refused. DOCTYPE and ENTITY declarations are not allowed"
        )
    text = _XML_DECLARATION.sub("", text.lstrip("﻿"), count=1)
    if "<?" in text:
        raise IconError(f"{file}: processing instructions (<?...?>) are refused")
    try:
        root = ET.fromstring(text)
    except ET.ParseError as error:
        raise IconError(f"{file}: not well-formed XML: {error}") from None
    if root.tag not in ("svg", f"{{{SVG_NS}}}svg"):
        raise IconError(f"{file}: the root element must be svg, not <{_qualified(root.tag)}>")
    count = sum(1 for _ in root.iter())
    if count > LIMITS["elements"]:
        raise IconError(f"{file}: {count} elements. The limit is 200")
    if _depth(root) > LIMITS["depth"]:
        raise IconError(f"{file}: elements are nested more than 8 deep")
    check = _Check(file)
    top = check.attributes(root, "svg")
    try:
        view = parse_view_box(root)
    except ValueError as error:
        raise IconError(f"{file}: <svg>: {error}") from None
    check.coordinates("<svg>", "viewBox", [view.x, view.y, view.w, view.h])
    check.children(root, top, 1)
    return Sanitized(view=view, root=top, title=_title(root))
