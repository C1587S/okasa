"""SVG backend: turn a scene into one self-contained SVG string.

The output is valid XML with a title and a description. It has no scripts and
no remote references. Text stays selectable. Equal scenes give equal bytes.

A group writes its node as ``data-node`` and each key of its ``data`` as
``data-<key>``. A drawn row, ``Group(role="row", data={"row": id})``, gives
``class="dn-row" data-row="<row id>"``, and a drawn link gives ``data-link``. A group with ``color``
writes it as the ``color`` attribute, so
children painted ``currentColor`` take it. A group with
``aria_label`` writes ``role="img"`` and ``aria-label``. A
:class:`~okasa.scene.primitives.Port` writes nothing.

Each outline of the math table that a figure uses is stored once in one
``<defs>``, as ``<path id="<prefix>g<code point hex>">`` in font units. Each
:class:`~okasa.scene.primitives.Outline` places it with
``<use href="#<id>" transform="translate(x y) scale(s)"/>``. A group
writes the paint of its outlines as its own ``fill``, so a ``<use>`` carries a
fill only when its paint differs from the others of its group, as for a
tracked glyph. A stroked outline is written as a placed ``<path>``.
"""

from __future__ import annotations

import hashlib
import math
import re
from collections.abc import Sequence
from xml.sax.saxutils import escape as _escape
from xml.sax.saxutils import quoteattr as _quoteattr

from okasa.scene.primitives import (
    Circle,
    Glyph,
    Group,
    Item,
    Line,
    Outline,
    Path,
    Polygon,
    Port,
    Rect,
    Scene,
    Style,
    Text,
    Viewport,
)

__all__ = ["fmt", "to_svg"]

# Characters that XML 1.0 forbids: control characters, lone surrogates and two non-characters.
# U+E000 is also replaced, because the writer uses it to mark the id prefix.
_ILLEGAL = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ue000\ufffe\uffff]")


def _clean(text: str) -> str:
    """Replace characters that XML does not allow with the replacement character."""
    return _ILLEGAL.sub("\ufffd", text)


def escape(text: str) -> str:
    """Escape text for XML content."""
    return _escape(_clean(text))


def quoteattr(text: str) -> str:
    """Quote text as an XML attribute value."""
    return _quoteattr(_clean(text))


_PREFIX = "\ue000prefix\ue000"  # private-use marker, replaced by the id prefix at the end
_ID_PREFIX = re.compile(r"^[A-Za-z][A-Za-z0-9_-]*$")
SVG_NS = "http://www.w3.org/2000/svg"


def fmt(value: float) -> str:
    """Format a number with at most two decimals and no trailing zeros."""
    text = f"{round(float(value), 2):.2f}".rstrip("0").rstrip(".")
    return "0" if text in ("-0", "") else text


def _scale_text(value: float, digits: int = 5) -> str:
    """Format a scale factor with ``digits`` significant digits and no exponent."""
    if value == 0 or not math.isfinite(value):
        return "0" if value == 0 else str(value)
    places = max(0, digits - 1 - math.floor(math.log10(abs(value))))
    text = f"{value:.{places}f}"
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return "0" if text in ("-0", "") else text


def _outline_id(cp: int) -> str:
    """Return the id of an outline in ``<defs>`` without the figure prefix, ``g<hex>``."""
    return f"g{cp:x}"


def _attr(name: str, value: str) -> str:
    return f" {name}={quoteattr(value)}"


def _style(style: Style, *, shape: bool = True) -> str:
    out = _attr("fill", style.fill or "none") if shape else ""
    if style.fill_opacity is not None:
        out += _attr("fill-opacity", fmt(style.fill_opacity))
    if style.stroke:
        out += _attr("stroke", style.stroke) + _attr("stroke-width", fmt(style.stroke_width))
        if style.dash:
            out += _attr("stroke-dasharray", style.dash)
            if style.dash_offset:
                out += _attr("stroke-dashoffset", fmt(style.dash_offset))
        if style.stroke_opacity is not None:
            out += _attr("stroke-opacity", fmt(style.stroke_opacity))
        if style.linecap:
            out += _attr("stroke-linecap", style.linecap)
        if style.linejoin:
            out += _attr("stroke-linejoin", style.linejoin)
    if style.opacity is not None:
        out += _attr("opacity", fmt(style.opacity))
    return out


def _outline_fill(items: Sequence[Item]) -> str | None:
    """Return the paint a group writes for its outlines: the most frequent, the first on a tie.

    ``None`` when the group places no outline with ``<use>``. Every other child
    writes its own fill, so this paint reaches only the outlines.
    """
    placed = [i for i in items if isinstance(i, Outline) and not i.style.stroke]
    paints = [i.style.fill or "none" for i in placed]
    if not paints:
        return None
    return max(dict.fromkeys(paints), key=paints.count)


class _Writer:
    def __init__(self, scene: Scene) -> None:
        self.scene = scene
        self.fonts = scene.theme.fonts
        self.ids: dict[str, int] = {}
        self.lines: list[str] = []
        self.outlines: dict[int, Outline] = {}  # code point to its first placement

    def family(self, key: str) -> str:
        return str(getattr(self.fonts, key, self.fonts.sans))

    def unique(self, ident: str) -> str:
        count = self.ids.get(ident, 0) + 1
        self.ids[ident] = count
        return ident if count == 1 else f"{ident}-{count}"

    def write(self, items: Sequence[Item], depth: int, fill: str | None = None) -> None:
        """Write items. ``fill`` is the paint their group writes for its outlines."""
        pad = "  " * depth
        for item in items:
            if isinstance(item, Group):
                self.group(item, depth)
            elif isinstance(item, Outline):
                self.outline(item, pad, fill)
            elif isinstance(item, Rect):
                rx = _attr("rx", fmt(item.rx)) if item.rx else ""
                self.lines.append(
                    f'{pad}<rect x="{fmt(item.x)}" y="{fmt(item.y)}" width="{fmt(item.w)}" '
                    f'height="{fmt(item.h)}"{rx}{_style(item.style)}/>'
                )
            elif isinstance(item, Circle):
                self.lines.append(
                    f'{pad}<circle cx="{fmt(item.cx)}" cy="{fmt(item.cy)}" r="{fmt(item.r)}"'
                    f"{_style(item.style)}/>"
                )
            elif isinstance(item, Line):
                self.lines.append(
                    f'{pad}<line x1="{fmt(item.x1)}" y1="{fmt(item.y1)}" x2="{fmt(item.x2)}" '
                    f'y2="{fmt(item.y2)}"{_style(item.style, shape=False)}/>'
                )
            elif isinstance(item, Polygon):
                points = " ".join(f"{fmt(x)},{fmt(y)}" for x, y in item.points)
                tag = "polygon" if item.closed else "polyline"
                self.lines.append(f'{pad}<{tag} points="{points}"{_style(item.style)}/>')
            elif isinstance(item, Path):
                self.lines.append(f"{pad}<path{_attr('d', item.d)}{_style(item.style)}/>")
            elif isinstance(item, Text):
                self.text(item, pad)
            elif isinstance(item, Viewport):
                v = item.view
                self.lines.append(
                    f'{pad}<svg x="{fmt(item.x)}" y="{fmt(item.y)}" width="{fmt(item.w)}" '
                    f'height="{fmt(item.h)}" '
                    f'viewBox="{fmt(v.x)} {fmt(v.y)} {fmt(v.w)} {fmt(v.h)}" '
                    f'preserveAspectRatio="xMidYMid meet">'
                )
                self.write(item.children, depth + 1)
                self.lines.append(f"{pad}</svg>")
            elif isinstance(item, Port):
                continue  # an anchor for viewers and tests. It draws nothing
            elif isinstance(item, Glyph):
                raise TypeError("glyphs must be expanded before writing. Call expand_glyphs(scene)")
            else:  # pragma: no cover - guarded by the Item union
                raise TypeError(f"unknown scene item {type(item).__name__}")

    def group(self, group: Group, depth: int) -> None:
        pad = "  " * depth
        attrs = ""
        if group.id:
            # written by hand: the prefix marker must not pass through the text cleaner
            ident = re.sub(r"[^A-Za-z0-9_.-]", "_", self.unique(group.id))
            attrs += f' id="{_PREFIX}-{ident}"'
        if group.role:
            attrs += _attr("class", f"dn-{group.role}")
        if group.node:
            attrs += _attr("data-node", group.node)
        for key in sorted(group.data):
            attrs += _attr(f"data-{key}", group.data[key])
        if group.color is not None:
            attrs += _attr("color", group.color)  # for children painted currentColor
        fill = _outline_fill(group.children)
        if fill is not None:
            attrs += _attr("fill", fill)  # the paint of its outlines
        if group.aria_label is not None:
            attrs += ' role="img"' + _attr("aria-label", group.aria_label)
        if group.dx or group.dy:
            attrs += _attr("transform", f"translate({fmt(group.dx)} {fmt(group.dy)})")
        if group.opacity is not None:
            attrs += _attr("opacity", fmt(group.opacity))
        self.lines.append(f"{pad}<g{attrs}>")
        if group.title:
            self.lines.append(f"{pad}  <title>{escape(group.title)}</title>")
        self.write(group.children, depth + 1, fill)
        self.lines.append(f"{pad}</g>")

    def outline(self, item: Outline, pad: str, fill: str | None) -> None:
        """Place a stored outline with ``<use>``. A stroked one is written as its path."""
        if item.style.stroke:  # a stroke width would scale with the outline
            path = item.to_path()
            self.lines.append(f"{pad}<path{_attr('d', path.d)}{_style(path.style)}/>")
            return
        self.outlines.setdefault(item.cp, item)
        paint = item.style.fill or "none"
        own = "" if paint == fill else _attr("fill", paint)
        place = f"translate({fmt(item.x)} {fmt(item.y)}) scale({_scale_text(item.scale)})"
        # written by hand: the prefix marker must not pass through the text cleaner
        self.lines.append(
            f'{pad}<use href="#{_PREFIX}{_outline_id(item.cp)}"{_attr("transform", place)}'
            f"{own}{_style(item.style, shape=False)}/>"
        )

    def defs(self) -> list[str]:
        """Return the ``<defs>`` of the figure: each outline it places, once, by code point."""
        if not self.outlines:
            return []
        out = ["  <defs>"]
        for cp in sorted(self.outlines):
            ident = f"{_PREFIX}{_outline_id(cp)}"
            out.append(f'    <path id="{ident}"{_attr("d", self.outlines[cp].outline())}/>')
        out.append("  </defs>")
        return out

    def text(self, item: Text, pad: str) -> None:
        attrs = (
            f' x="{fmt(item.x)}" y="{fmt(item.y)}" font-size="{fmt(item.size)}"'
            + _attr("font-family", self.family(item.family))
            + _attr("fill", item.fill)
        )
        if item.anchor != "start":
            attrs += _attr("text-anchor", item.anchor)
        if item.weight != 400:
            attrs += _attr("font-weight", str(item.weight))
        if item.italic:
            attrs += ' font-style="italic"'
        if item.letter_spacing:
            attrs += _attr("letter-spacing", f"{fmt(item.letter_spacing)}em")
        if item.opacity is not None:
            attrs += _attr("fill-opacity", fmt(item.opacity))
        if item.rotate is not None:
            attrs += _attr("transform", f"rotate({fmt(item.rotate)} {fmt(item.x)} {fmt(item.y)})")
        if isinstance(item.text, str):
            if "  " in item.text or item.text != item.text.strip():
                attrs += ' xml:space="preserve"'
            body = escape(item.text)
        else:
            attrs += ' xml:space="preserve"'
            parts = []
            for span in item.text:
                a = ""
                if span.fill:
                    a += _attr("fill", span.fill)
                if span.weight is not None:
                    a += _attr("font-weight", str(span.weight))
                if span.italic is not None:
                    a += _attr("font-style", "italic" if span.italic else "normal")
                if span.family:
                    a += _attr("font-family", self.family(span.family))
                parts.append(f"<tspan{a}>{escape(span.text)}</tspan>")
            body = "".join(parts)
        self.lines.append(f"{pad}<text{attrs}>{body}</text>")


def to_svg(scene: Scene, *, id_prefix: str | None = None) -> str:
    """Render a scene to an SVG string.

    Parameters
    ----------
    id_prefix
        Prefix of every id in the figure. By default it is derived from the
        content, so two different figures in one page never share an id and the
        output stays deterministic.
    """
    from okasa.glyphs import expand_glyphs

    scene = expand_glyphs(scene)
    writer = _Writer(scene)
    writer.write(scene.children, 1)
    body = "\n".join(writer.lines)

    width, height = fmt(scene.width), fmt(scene.height)
    background = scene.theme.colors.canvas if scene.background is None else scene.background
    title = scene.title or "Okasa figure"
    head = [
        f'<svg xmlns="{SVG_NS}" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" role="img" '
        f'aria-labelledby="{_PREFIX}-title {_PREFIX}-desc">',
        f'  <title id="{_PREFIX}-title">{escape(title)}</title>',
        f'  <desc id="{_PREFIX}-desc">{escape(scene.desc or title)}</desc>',
        *writer.defs(),
    ]
    if background:
        head.append(f'  <rect width="{width}" height="{height}"{_attr("fill", background)}/>')
    text = "\n".join([*head, body, "</svg>"]) + "\n"

    if id_prefix is None:
        digest = hashlib.sha1(text.encode("utf-8")).hexdigest()[:8]
        id_prefix = f"dn{digest}"
    elif not _ID_PREFIX.match(id_prefix):
        raise ValueError(
            f"id_prefix {id_prefix!r} is not valid. Use a letter, then letters, digits, '_' or '-'"
        )
    return text.replace(_PREFIX, id_prefix)
