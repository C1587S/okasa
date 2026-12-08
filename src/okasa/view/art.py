"""Drawings of the interactive view, as small SVG assets.

A drawing that depends on the theme (a glyph, a lane strip, the static figure)
is made once per carried theme, with the same primitives and glyphs as the
static figures. Notation paints with ``currentColor``, so one drawing serves
every theme under the key ``*``. Each result is one
complete ``<svg>`` element with a transparent background. It is stored in an
asset table under a short content hash, so equal drawings are stored once.

The assets use only primitives of the SVG backend. They hold no script, no link
and no image. The only URL is the SVG namespace. The only reference is a
``<use href="#id">`` that places an outline of the asset's own ``<defs>``.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Callable, Mapping, MutableMapping

from okasa.backends.svg import fmt, to_svg
from okasa.scene.notation import setting
from okasa.scene.parts import dim_color, dim_dash, external_box, op_symbol, op_symbol_width
from okasa.scene.primitives import Box, Group, Scene
from okasa.scene.text import ellipsize, text_width
from okasa.semantics.model import Dim, DimChange, NodeView
from okasa.themes import Theme, load_theme
from okasa.view.payload import ANY_THEME, Art

__all__ = [
    "NOTATION_SIZE",
    "SIGNATURE_SIZE",
    "Themes",
    "figure_art",
    "glyph_art",
    "notation_art",
    "store",
    "transform_art",
]

#: Carried themes by name, in the order of the payload.
Themes = Mapping[str, Theme]

GLYPH_SIZE = (56.0, 42.0)  # as in the static graph
PAD = 3.0
STRIP_WIDTH = 252.0
ROW = 22.0
SMALL = 11.0
#: Size of node symbols and operator labels (step ``symbol``).
NOTATION_SIZE = 16.0
#: Size of index signatures and ``needs`` lines (step ``body``).
SIGNATURE_SIZE = 12.0

Draw = Callable[[Scene, Theme], None]

_SVG_NS = "http://www.w3.org/2000/svg"
_OPEN = re.compile(r"^<svg [^>]*>")
_CLUTTER = re.compile(r"<title id=\"[^\"]*\">.*?</title>|<desc id=\"[^\"]*\">.*?</desc>", re.S)
_TEMP_PREFIX = "x"
#: An id, or the reference of a ``<use>``, that carries the temporary prefix. The
#: SVG backend writes ``<prefix>-<name>`` for groups and ``<prefix>g<hex>`` for outlines.
_TEMP_ID = re.compile(rf'(?<=\s)(id="|href="#){_TEMP_PREFIX}(?=[-g])')
_TAG = re.compile(r"<[^>]*>")
#: A colour set on an element, and a paint that takes the inherited colour.
_COLOR = re.compile(r'\scolor="(#[0-9A-Fa-f]{3,8})"')
_CURRENT = re.compile(r'(?<=\s)(fill|stroke)="currentColor"')
_HOLDERS = ("g", "svg")  # elements whose colour their children inherit


def _scene(theme: Theme, width: float, height: float) -> Scene:
    return Scene(theme=theme, width=width, height=height, background="")


def bake(svg: str) -> str:
    """Paint what uses ``currentColor`` with the colour of the nearest group that sets one.

    A drawing made for one theme must not depend on a ``color`` attribute: the
    viewer keeps none, and its exports set none. Each formula group sets its
    colour. Its ``fill`` and its marks take that colour, and the
    ``<use>`` of an outline inherits the baked fill of its group. A drawing
    without such a group is returned as it is: notation art for every theme
    stays on ``currentColor``.
    """
    held: list[str | None] = [None]  # the colour of each open group, innermost last

    def step(match: re.Match[str]) -> str:
        tag = match.group(0)
        if tag.startswith("</"):
            if tag[2:-1].strip() in _HOLDERS and len(held) > 1:
                held.pop()
            return tag
        if tag.startswith(("<!", "<?")):
            return tag
        own = _COLOR.search(tag)
        ink = own.group(1) if own else held[-1]
        name = tag[1:].split(None, 1)[0].rstrip("/>")
        if name in _HOLDERS and not tag.endswith("/>"):
            held.append(ink)
        if ink is None:
            return tag
        return _CURRENT.sub(lambda m: f'{m.group(1)}="{ink}"', tag)

    return _TAG.sub(step, svg)


def _asset(scene: Scene) -> str:
    """Render a scene to one clean ``<svg>`` element. Ids use a temporary prefix."""
    text = bake(to_svg(scene, id_prefix=_TEMP_PREFIX))
    text = _CLUTTER.sub("", text)
    w, h = fmt(scene.width), fmt(scene.height)
    head = f'<svg xmlns="{_SVG_NS}" viewBox="0 0 {w} {h}" width="{w}" height="{h}">'
    text = _OPEN.sub(lambda _: head, text, count=1)
    return "".join(line.strip() for line in text.splitlines())


def store(svg: str, assets: MutableMapping[str, str]) -> str:
    """Store an asset under the first 12 hex digits of its hash and return the key.

    Ids that start with the temporary prefix get the key as their prefix, so no
    id of one asset collides with an id of another asset on the page. The
    ``href`` of each ``<use>`` changes with the id of its outline.
    """
    key = hashlib.sha256(svg.encode("utf-8")).hexdigest()[:12]
    if 'id="' in svg:
        svg = _TEMP_ID.sub(lambda m: f"{m.group(1)}a{key}", svg)
    assets.setdefault(key, svg)
    return key


def _art(
    name: str,
    size: tuple[float, float],
    themes: Themes,
    assets: MutableMapping[str, str],
    draw: Draw,
) -> Art:
    keys: dict[str, str] = {}
    for theme_name, theme in themes.items():
        scene = _scene(theme, *size)
        draw(scene, theme)
        keys[theme_name] = store(_asset(scene), assets)
    return Art(name=name, assets=keys, width=size[0], height=size[1])


# ------------------------------------------------------------------ figures and nodes


def figure_art(name: str, svgs: Mapping[str, str], assets: MutableMapping[str, str]) -> Art:
    """Store the static figure of a layout, one SVG per carried theme, and return its art.

    Each SVG is a complete document from the SVG backend. Its ids already carry
    a prefix made from its content, so they cannot collide.

    Parameters
    ----------
    name
        Name of the layout.
    svgs
        Theme name to the figure in that theme.
    """
    from okasa.backends.raster import svg_size

    if not svgs:
        raise ValueError("figure_art needs the figure in at least one theme")
    width, height = svg_size(next(iter(svgs.values())))
    keys: dict[str, str] = {}
    for theme_name, figure in svgs.items():
        svg = bake(figure)
        key = hashlib.sha256(svg.encode("utf-8")).hexdigest()[:12]
        assets.setdefault(key, svg)
        keys[theme_name] = key
    return Art(name=name, assets=keys, width=width, height=height)


def glyph_art(
    node: NodeView,
    themes: Themes,
    assets: MutableMapping[str, str],
    glyph: str | None = None,
) -> Art | None:
    """Draw the glyph of a node once per carried theme and store the assets.

    ``glyph`` names a registered glyph for a node that is not a data node, for
    example from its node type. Without it operations and external nodes keep
    their own mark.

    Data nodes get their glyph with the dimensions of the node. Operations get
    the symbol disc. External nodes get the folded mark of the static figures.

    Returns
    -------
    Art or None
        The drawing, with one key into ``assets`` per theme.
    """
    if glyph and not node.is_data:
        return _data_art(node, themes, assets, glyph)
    if node.is_op:
        return _symbol_art(node.symbol, themes, assets)
    if node.is_external:
        return _external_art(themes, assets)
    if node.is_data:
        return _data_art(node, themes, assets)
    return None


def _data_art(
    node: NodeView,
    themes: Themes,
    assets: MutableMapping[str, str],
    glyph: str | None = None,
) -> Art:
    gw, gh = GLYPH_SIZE
    name = glyph or node.glyph or "tensor"
    dims = node.dims or ()

    def draw(scene: Scene, theme: Theme) -> None:
        scene.glyph(name, PAD, PAD, gw, gh, dims=dims)

    return _art(name, (gw + 2 * PAD, gh + 2 * PAD), themes, assets, draw)


def _external_art(themes: Themes, assets: MutableMapping[str, str]) -> Art:
    def draw(scene: Scene, theme: Theme) -> None:
        external_box(scene, Box(PAD, PAD, 60, 26), theme)
        scene.text(
            PAD + 30, PAD + 17, "external", size=SMALL, fill=theme.colors.muted, anchor="middle"
        )

    return _art("external", (60 + 2 * PAD, 26 + 2 * PAD), themes, assets, draw)


def _symbol_art(symbol: str, themes: Themes, assets: MutableMapping[str, str]) -> Art:
    """The symbol disc of an operation as the figures draw it: notation in a circle or pill."""
    radius = 14.0
    width, height = op_symbol_width(symbol, r=radius) + 2 * PAD, 2 * radius + 2 * PAD

    def draw(scene: Scene, theme: Theme) -> None:
        op_symbol(scene, width / 2, height / 2, symbol, theme, r=radius)

    return _art("op", (width, height), themes, assets, draw)


# ------------------------------------------------------------------ notation


def notation_art(
    source: str,
    assets: MutableMapping[str, str],
    *,
    name: str = "notation",
    size: float = NOTATION_SIZE,
    node: str = "",
    field: str = "",
) -> tuple[Art, str]:
    """Typeset notation once for every theme and store the asset.

    The glyphs are outline paths painted with ``currentColor``. The formula
    group has the source as its ``title``, so the drawing reads without the
    paths. The viewer sets the colour, so the asset has the key ``*``.
    Bad notation never fails: it draws the source in the ``mono`` family. Text
    with words is not notation either, by the rule of
    :func:`okasa.scene.notation.setting`, which the static figures share.

    Parameters
    ----------
    source
        Notation text in the subset of :func:`okasa.math.parse`.
    size
        Base size in px.
    node, field
        Where the text comes from. They are named in the warning.

    Returns
    -------
    tuple
        The art and the warning text. The warning is empty when the text parsed.
    """
    typeset = setting(source, size)
    warning = typeset.warning
    if warning and node:
        warning = f"node {node!r}, field {field!r}: {warning}"
    width = round(typeset.width + 2 * PAD, 2)
    height = round(typeset.ascent + typeset.descent + 2 * PAD, 2)
    scene = _scene(load_theme("paper"), width, height)  # the paths take no colour of a theme
    items = typeset.items(PAD, PAD + typeset.ascent, fill="currentColor")
    if typeset.box is None:  # the mono fallback keeps the source as its title too
        items = [Group(role="math", title=source, children=items)]
    for item in items:
        scene.add(item)
    key = store(_asset(scene), assets)
    return Art(name=name, assets={ANY_THEME: key}, width=width, height=height), warning


# ------------------------------------------------------------------ lane strip


class _Lane:
    """One short lane of the strip: where it starts and where it stops."""

    def __init__(self, name: str, dim: Dim, *, starts: bool = False, ends: bool = False) -> None:
        self.name, self.dim = name, dim
        self.starts, self.ends = starts, ends
        self.ring = False  # the lane continues with another length


def _lane_dim(name: str, change: DimChange | None, known: Dim | None) -> Dim:
    if known is not None:
        return known
    if change is not None and (change.after or change.before) is not None:
        found = change.after or change.before
        assert found is not None
        return found
    return Dim(name)


def _lanes(node: NodeView) -> list[_Lane]:
    changes = {c.name: c for c in node.changes}
    if node.input_dims is not None:
        before = {d.name: d for d in node.input_dims}
    else:
        before = {c.name: c.before for c in node.changes if c.before is not None}
    lanes: list[_Lane] = []
    for name, dim in before.items():
        change = changes.get(name)
        lane = _Lane(name, _lane_dim(name, change, dim), ends=bool(change and change.ends))
        lane.ring = bool(change and change.kind in ("keep", "select"))
        lanes.append(lane)
    for change in node.changes:
        if change.name not in before and change.starts:
            lanes.append(_Lane(change.name, _lane_dim(change.name, change, None), starts=True))
    return lanes


def _beside_sources(lanes: list[_Lane], links: list[tuple[str, str]]) -> list[_Lane]:
    """Put each target lane right below its source lane, so links stay short."""
    for source, target in links:
        names = [lane.name for lane in lanes]
        if source in names and target in names:
            lane = lanes.pop(names.index(target))
            lanes.insert([x.name for x in lanes].index(source) + 1, lane)
    return lanes


def transform_art(node: NodeView, themes: Themes, assets: MutableMapping[str, str]) -> Art | None:
    """Draw an operation as a mini lane strip, before to after, once per carried theme.

    One short lane per input dimension, in the colour and dash pattern of its
    role. A lane stops with a cap at the middle when the dimension is reduced
    or contracted. A new lane starts at the middle with a dot. A contraction
    links the source lane to the target lane. Lane lengths carry no size.

    Returns
    -------
    Art or None
        ``None`` for nodes that are not operations or that change no dimension.
    """
    if not node.is_op or not node.changed():
        return None
    lanes = _lanes(node)
    if not lanes:
        return None
    links = [
        (c.name, c.into)
        for c in node.changed()
        if c.kind in ("contract", "rename") and c.into is not None
    ]
    lanes = _beside_sources(lanes, links)
    height = 24 + ROW * len(lanes) + 4

    def draw(scene: Scene, theme: Theme) -> None:
        _draw_strip(scene, theme, lanes, links)

    return _art("lanes", (STRIP_WIDTH, height), themes, assets, draw)


def _draw_strip(
    scene: Scene, theme: Theme, lanes: list[_Lane], links: list[tuple[str, str]]
) -> None:
    c = theme.colors
    label_w = min(124.0, max(text_width(lane.name, SMALL, "mono", 600) for lane in lanes))
    x0, x1 = 6 + label_w + 8, STRIP_WIDTH - 8
    mid = (x0 + x1) / 2
    stop, start = mid - 6, mid + 6
    scene.text(x0, 13, "before", size=SMALL, fill=c.muted)
    scene.text(x1, 13, "after", size=SMALL, fill=c.muted, anchor="end")
    scene.line(mid, 20, mid, 24 + ROW * len(lanes), stroke=c.hair, sw=1, dash="1 4")
    y_of: dict[str, float] = {}
    for i, lane in enumerate(lanes):
        y = 24 + ROW * i + ROW / 2
        y_of[lane.name] = y
        ink = dim_color(theme, lane.dim)
        dash = dim_dash(theme, lane.dim)
        label = ellipsize(lane.name, label_w, SMALL, "mono", 600)
        if lane.starts:
            scene.line(start, y, x1, y, stroke=ink, sw=3, dash=dash)
            scene.circle(start, y, 4.5, fill=ink, stroke=c.card, sw=1)
            scene.text(
                start - 12,
                y + 4,
                label,
                size=SMALL,
                fill=ink,
                family="mono",
                weight=600,
                anchor="end",
            )
            continue
        scene.text(6, y + 4, label, size=SMALL, fill=ink, family="mono", weight=600)
        if lane.ends:
            scene.line(x0, y, stop, y, stroke=ink, sw=3, dash=dash)
            scene.line(stop, y - 6, stop, y + 6, stroke=c.ink, sw=2)
        else:
            scene.line(x0, y, x1, y, stroke=ink, sw=3, dash=dash)
            if lane.ring:
                scene.circle(mid, y, 4.5, fill=c.card, stroke=ink, sw=1.6)
    for source, target in links:
        if source in y_of and target in y_of:
            _link(scene, c.muted, stop, y_of[source], start, y_of[target])


def _link(scene: Scene, color: str, x1: float, y1: float, x2: float, y2: float) -> None:
    d = f"M{fmt(x1)} {fmt(y1)} C{fmt(x1 + 8)} {fmt(y1)} {fmt(x2 - 8)} {fmt(y2)} {fmt(x2)} {fmt(y2)}"
    scene.path(d, stroke=color, sw=1.25)
    scene.arrow_head(x2 + 1, y2, 0.0, fill=color, size=5.0)
