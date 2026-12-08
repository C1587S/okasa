"""Excalidraw export: a scene as an editable ``.excalidraw`` file, glyphs as a library.

The export keeps shapes, text and arrows as separate Excalidraw elements, so a
figure can be edited by hand. Each node is one group, and each edge is an arrow
bound to invisible containers of its two nodes, so arrows follow when a node
moves.

The export loses what Excalidraw cannot express: font weight and italics, letter
spacing, the exact fonts of the theme, clip regions of viewports, separate fill
and stroke opacity (a colour is blended with the canvas instead) and the layout
that made the figure. Arrows keep at most 12 points of the drawn route.

A paint of ``currentColor`` takes the ``color`` of the nearest enclosing group,
else the theme's ``ink``. Icons and formulas paint that way. Excalidraw has no
references, so each outline of notation is drawn as its placed path. The library of
:func:`glyph_library` can also hold the icons of one pack.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from dataclasses import dataclass, replace
from typing import Any

from okasa._version import __version__
from okasa.backends._paths import Point, flatten_path, simplify
from okasa.scene.primitives import (
    Box,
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
from okasa.scene.text import text_width
from okasa.themes import Theme, load_theme

__all__ = ["dumps_excalidraw", "glyph_library", "to_excalidraw"]

#: Padding around the member nodes of a frame whose own box is not tagged in the scene.
_FRAME_PAD = 10.0

STYLES = ("clean", "hand")

#: Font ids of Excalidraw. See section 3 of the format note.
_FONT_SANS_CLEAN = 2  # Helvetica
_FONT_HAND = 5  # Excalifont
_FONT_CODE = 3  # Cascadia
_LINE_HEIGHT = 1.25
_TOP = 0.95  # distance from the top of a text box to its baseline, in em
_GAP = 4.0
_MAX_ARROW_POINTS = 12
_HEX = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")

_GLYPH_W, _GLYPH_H = 120.0, 90.0
_ICON = 48  # px, the inspector size of an icon


def _r(value: float) -> float:
    return round(float(value), 2) + 0.0


def _digest(*parts: object) -> str:
    return hashlib.sha1("\x1f".join(str(p) for p in parts).encode("utf-8")).hexdigest()


def _rgb(color: str) -> tuple[int, int, int] | None:
    if not _HEX.match(color):
        return None
    h = color[1:]
    if len(h) == 3:
        h = "".join(ch * 2 for ch in h)
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _blend(color: str, alpha: float | None, background: str) -> str:
    """Mix a colour with the canvas. Excalidraw has one opacity per element."""
    if alpha is None or alpha >= 1:
        return color
    fg, bg = _rgb(color), _rgb(background) or (255, 255, 255)
    if fg is None:
        return color
    mixed = [round(alpha * f + (1 - alpha) * b) for f, b in zip(fg, bg, strict=True)]
    return "#" + "".join(f"{c:02x}" for c in mixed)


def _stroke_style(dash: str | None) -> str:
    if not dash:
        return "solid"
    numbers = re.findall(r"\d+(?:\.\d+)?", dash)
    if not numbers or all(float(n) == 0 for n in numbers):
        return "solid"
    return "dotted" if float(numbers[0]) <= 3 else "dashed"


def _slug(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "-", text).strip("-")[:24] or "x"


@dataclass(frozen=True)
class _Ctx:
    """Placement of the items being written: offset, scale, opacity, open groups."""

    dx: float = 0.0
    dy: float = 0.0
    k: float = 1.0
    opacity: float = 1.0
    groups: tuple[str, ...] = ()  # provisional ids, outermost first
    color: str | None = None  # colour of the nearest group that sets one, for currentColor

    def pt(self, x: float, y: float) -> Point:
        return (self.dx + self.k * x, self.dy + self.k * y)

    def shifted(self, dx: float, dy: float) -> _Ctx:
        return replace(self, dx=self.dx + self.k * dx, dy=self.dy + self.k * dy)

    def box(self, box: Box) -> Box:
        x, y = self.pt(box.x, box.y)
        return Box(x, y, box.w * self.k, box.h * self.k)


def _outline_gap(point: Point, box: Box) -> float:
    """Distance from a point to the outline of a box. Zero is a point on the outline."""
    dx = max(box.x - point[0], 0.0, point[0] - box.x2)
    dy = max(box.y - point[1], 0.0, point[1] - box.y2)
    if dx or dy:
        return math.hypot(dx, dy)
    return min(point[0] - box.x, box.x2 - point[0], point[1] - box.y, box.y2 - point[1])


class _Export:
    def __init__(self, scene: Scene, style: str, scale: float, salt: str) -> None:
        self.scene = scene
        self.style = style
        self.scale = scale
        self.salt = salt
        self.elements: list[dict[str, Any]] = []
        self.counter = 0
        self.group_count = 0
        self.bound: dict[str, list[str]] = {}  # container id -> arrow ids
        self.containers: dict[str, dict[str, Any]] = {}
        self.made: set[str] = set()
        self.nodes = scene.node_boxes()
        self.background = (
            scene.theme.colors.canvas if scene.background is None else scene.background
        ) or "#ffffff"
        self.frames = self._frames()
        # Layouts without edges (lanes) get no containers: nothing would bind to them.
        self.bindable = any(
            g.role == "edge" and g.data.get("source") and g.data.get("target")
            for g, _, _ in self._groups()
        )

    # -- ids and elements

    def _frames(self) -> dict[str, Box]:
        """Frames that an edge names as its source or target, with their absolute boxes.

        A frame group tagged with the group id gives the box. Without a tag the
        box is the union of the member nodes, read from the edge keys that the
        merged edge lists in ``data["edges"]``.
        """
        ends = [
            (g, side)
            for g, _, _ in self._groups()
            if g.role == "edge"
            for side in ("source", "target")
            if g.data.get(side) and g.data[side] not in self.nodes
        ]
        wanted = {g.data[side] for g, side in ends}
        out: dict[str, Box] = {}
        for g, dx, dy in self._groups():
            key = g.id or g.data.get("group") or g.data.get("id")
            if g.role == "group" and key in wanted and key not in out:
                box = g.bbox()
                if box is not None:
                    out[key] = box.moved(dx, dy)
        for g, side in ends:
            key = g.data[side]
            if key in out:
                continue
            index = 0 if side == "source" else 1
            members = [
                pair.split("->")[index].split(":")[0]
                for pair in g.data.get("edges", "").split(",")
                if "->" in pair
            ]
            boxes = [self.nodes[m] for m in dict.fromkeys(members) if m in self.nodes]
            if boxes:
                box = boxes[0]
                for other in boxes[1:]:
                    box = box.union(other)
                out[key] = box.grown(_FRAME_PAD)
        return out

    def _groups(self) -> list[tuple[Group, float, float]]:
        return [(i, dx, dy) for i, dx, dy in self.scene.walk() if isinstance(i, Group)]

    def _new_element(
        self,
        kind: str,
        x: float,
        y: float,
        w: float,
        h: float,
        ctx: _Ctx,
        paint: dict[str, Any],
        ident: str | None = None,
    ) -> dict[str, Any]:
        self.counter += 1
        digest = _digest(self.salt, self.counter, kind)
        el: dict[str, Any] = {
            "id": ident or digest[:20],
            "type": kind,
            "x": _r(x),
            "y": _r(y),
            "width": _r(w),
            "height": _r(h),
            "angle": 0,
            "strokeColor": paint.get("strokeColor", "transparent"),
            "backgroundColor": paint.get("backgroundColor", "transparent"),
            "fillStyle": "solid",
            "strokeWidth": paint.get("strokeWidth", 1),
            "strokeStyle": paint.get("strokeStyle", "solid"),
            "roughness": 0 if self.style == "clean" else 1,
            "opacity": paint.get("opacity", 100),
            "groupIds": list(ctx.groups),
            "frameId": None,
            "roundness": None,
            "seed": int(digest[20:28], 16) % 2_000_000_000 + 1,
            "version": 1,
            "versionNonce": int(digest[28:36], 16) % 2_000_000_000,
            "isDeleted": False,
            "boundElements": [],
            "updated": 1,
            "link": None,
            "locked": False,
            "index": None,
        }
        self.elements.append(el)
        return el

    def _colour(self, value: str, ctx: _Ctx) -> str:
        """Resolve ``currentColor`` to the nearest group colour, else the theme's ink."""
        if value != "currentColor":
            return value
        return ctx.color or self.scene.theme.colors.ink

    def _paint(self, style: Style, ctx: _Ctx, *, filled: bool = True) -> dict[str, Any]:
        opacity = ctx.opacity * (1 if style.opacity is None else style.opacity)
        stroke = (
            _blend(self._colour(style.stroke, ctx), style.stroke_opacity, self.background)
            if style.stroke
            else None
        )
        fill = (
            _blend(self._colour(style.fill, ctx), style.fill_opacity, self.background)
            if style.fill and filled
            else None
        )
        width = style.stroke_width * ctx.k
        return {
            "strokeColor": stroke or "transparent",
            "backgroundColor": fill or "transparent",
            "strokeWidth": _r(width) if width > 0 else 1,
            "strokeStyle": _stroke_style(style.dash),
            "opacity": round(100 * max(0.0, min(1.0, opacity))),
        }

    def _open_group(self, ctx: _Ctx) -> tuple[_Ctx, str]:
        self.group_count += 1
        gid = f"g{self.group_count}"
        return replace(ctx, groups=(*ctx.groups, gid)), gid

    # -- walking

    def write(self, items: list[Item], ctx: _Ctx) -> None:
        for item in items:
            self.item(item, ctx)

    def item(self, item: Item, ctx: _Ctx) -> None:
        if isinstance(item, Group):
            self.group(item, ctx)
        elif isinstance(item, Rect):
            self.rect(item, ctx)
        elif isinstance(item, Circle):
            x, y = ctx.pt(item.cx - item.r, item.cy - item.r)
            d = 2 * item.r * ctx.k
            self._new_element("ellipse", x, y, d, d, ctx, self._paint(item.style, ctx))
        elif isinstance(item, Line):
            pts = [ctx.pt(item.x1, item.y1), ctx.pt(item.x2, item.y2)]
            self.polyline("line", pts, ctx, self._paint(item.style, ctx, filled=False))
        elif isinstance(item, Polygon):
            self.polygon(item, ctx)
        elif isinstance(item, Path):
            self.path(item, ctx)
        elif isinstance(item, Outline):
            self.path(item.to_path(), ctx)
        elif isinstance(item, Text):
            self.text(item, ctx)
        elif isinstance(item, Viewport):
            self.viewport(item, ctx)
        elif isinstance(item, Port):
            return  # a port is an anchor. It draws nothing
        elif isinstance(item, Glyph):
            raise TypeError("glyphs must be expanded before export")
        else:  # pragma: no cover - guarded by the Item union
            raise TypeError(f"unknown scene item {type(item).__name__}")

    def viewport(self, vp: Viewport, ctx: _Ctx) -> None:
        v = vp.view
        s = min(vp.w / v.w, vp.h / v.h) if v.w > 0 and v.h > 0 else 1.0
        tx = vp.x + (vp.w - v.w * s) / 2 - v.x * s
        ty = vp.y + (vp.h - v.h * s) / 2 - v.y * s
        inner = replace(ctx, dx=ctx.dx + ctx.k * tx, dy=ctx.dy + ctx.k * ty, k=ctx.k * s)
        self.write(vp.children, inner)

    def group(self, group: Group, ctx: _Ctx) -> None:
        inner = replace(
            ctx.shifted(group.dx, group.dy),
            opacity=ctx.opacity * (1 if group.opacity is None else group.opacity),
            color=group.color if group.color is not None else ctx.color,
        )
        if group.role == "edge" and self.edge(group, inner):
            return
        inner, _ = self._open_group(inner)
        if self.bindable and group.role == "node" and group.node in self.nodes:
            self.container("node", group.node, self.nodes[group.node], inner)
        key = group.id or group.data.get("group") or group.data.get("id")
        if group.role == "group" and key in self.frames:
            self.container("frame", key, self.frames[key], inner)
        self.write(group.children, inner)

    # -- containers for bindings

    def container_id(self, kind: str, name: str) -> str:
        return f"{kind}-{_slug(name)}-{_digest(self.salt, kind, name)[:8]}"

    def scaled(self, box: Box) -> Box:
        return Box(box.x * self.scale, box.y * self.scale, box.w * self.scale, box.h * self.scale)

    def container(self, kind: str, name: str, box: Box, ctx: _Ctx) -> None:
        """Write the invisible rectangle that arrows bind to. Once per name."""
        ident = self.container_id(kind, name)
        if ident in self.made:
            return
        self.made.add(ident)
        b = self.scaled(box)
        el = self._new_element("rectangle", b.x, b.y, b.w, b.h, ctx, {}, ident=ident)
        el["customData"] = {"okasa": {kind: name, "role": "container"}}
        self.containers[ident] = el

    # -- shapes

    def rect(self, item: Rect, ctx: _Ctx) -> None:
        x, y = ctx.pt(item.x, item.y)
        el = self._new_element(
            "rectangle", x, y, item.w * ctx.k, item.h * ctx.k, ctx, self._paint(item.style, ctx)
        )
        if item.rx > 0:
            el["roundness"] = {"type": 3, "value": _r(item.rx * ctx.k)}

    def polygon(self, item: Polygon, ctx: _Ctx) -> None:
        pts = [ctx.pt(x, y) for x, y in item.points]
        if item.closed and pts and pts[-1] != pts[0]:
            pts.append(pts[0])
        self.polyline("line", pts, ctx, self._paint(item.style, ctx, filled=item.closed))

    def path(self, item: Path, ctx: _Ctx) -> None:
        subs = flatten_path(item.d)
        filled = item.style.fill is not None
        inner = self._open_group(ctx)[0] if len(subs) > 1 else ctx
        paint = self._paint(item.style, inner)
        for sub in subs:
            pts = [inner.pt(x, y) for x, y in sub.points]
            if (sub.closed or filled) and pts[-1] != pts[0]:
                pts.append(pts[0])  # SVG fills an open subpath as if it were closed
            self.polyline("line", pts, inner, paint)

    def polyline(
        self,
        kind: str,
        pts: list[Point],
        ctx: _Ctx,
        paint: dict[str, Any],
        **extra: Any,
    ) -> dict[str, Any]:
        x0, y0 = pts[0]
        rel = [[_r(px - x0), _r(py - y0)] for px, py in pts]
        xs, ys = [p[0] for p in rel], [p[1] for p in rel]
        el = self._new_element(kind, x0, y0, max(xs) - min(xs), max(ys) - min(ys), ctx, paint)
        el.update(
            {
                "points": rel,
                "lastCommittedPoint": None,
                "startBinding": None,
                "endBinding": None,
                "startArrowhead": None,
                "endArrowhead": None,
            }
        )
        if kind == "arrow":
            el["elbowed"] = False
        el.update(extra)
        return el

    # -- text

    def font(self, family: str) -> int:
        if family == "mono":
            return _FONT_CODE
        return _FONT_SANS_CLEAN if self.style == "clean" else _FONT_HAND

    def text(self, item: Text, ctx: _Ctx) -> None:
        runs: list[tuple[str, str, str, int]] = []  # text, fill, family, weight
        if isinstance(item.text, str):
            runs.append((item.text, item.fill, item.family, item.weight))
        else:
            for span in item.text:
                runs.append(
                    (
                        span.text,
                        span.fill or item.fill,
                        span.family or item.family,
                        span.weight or item.weight,
                    )
                )
        size = item.size * ctx.k
        widths = [
            max(
                text_width(line, item.size, fam, weight, item.letter_spacing)
                for line in text.split("\n")
            )
            * ctx.k
            for text, _, fam, weight in runs
        ]
        total = sum(widths)
        ax, ay = ctx.pt(item.x, item.y)
        left = ax - (total if item.anchor == "end" else total / 2 if item.anchor == "middle" else 0)
        live = [i for i, run in enumerate(runs) if run[0].strip()]
        inner = ctx
        if len(live) > 1:
            inner, _ = self._open_group(ctx)
        offset = 0.0
        for i, (text, fill, family, _) in enumerate(runs):
            x, w = left + offset, widths[i]
            offset += w
            if i not in live:
                continue
            lines = text.count("\n") + 1
            h = lines * size * _LINE_HEIGHT
            y = ay - _TOP * size
            angle = 0.0
            if item.rotate:
                angle = math.radians(item.rotate)
                cx, cy = x + w / 2 - ax, y + h / 2 - ay
                rx = cx * math.cos(angle) - cy * math.sin(angle)
                ry = cx * math.sin(angle) + cy * math.cos(angle)
                x, y = ax + rx - w / 2, ay + ry - h / 2
            align = "left"
            if len(live) == 1:
                align = {"middle": "center", "end": "right"}.get(item.anchor, "left")
            opacity = ctx.opacity * (1 if item.opacity is None else item.opacity)
            paint = {
                "strokeColor": self._colour(fill, ctx),
                "strokeWidth": 1,
                "opacity": round(100 * max(0.0, min(1.0, opacity))),
            }
            el = self._new_element("text", x, y, w, h, inner, paint)
            el["angle"] = round(angle, 5) + 0.0
            el.update(
                {
                    "text": text,
                    "originalText": text,
                    "fontSize": _r(size),
                    "fontFamily": self.font(family),
                    "textAlign": align,
                    "verticalAlign": "top",
                    "containerId": None,
                    "lineHeight": _LINE_HEIGHT,
                    "autoResize": True,
                }
            )

    # -- edges

    def edge(self, group: Group, ctx: _Ctx) -> bool:
        """Write an edge group as an arrow. Return False when it has no drawn route."""
        pieces: list[list[Point]] = []
        style: Style | None = None
        head: Point | None = None
        rest: list[Item] = []
        for child in group.children:
            if isinstance(child, Path):
                pieces += [[ctx.pt(x, y) for x, y in s.points] for s in flatten_path(child.d)]
            elif isinstance(child, Line):
                pieces.append([ctx.pt(child.x1, child.y1), ctx.pt(child.x2, child.y2)])
            elif isinstance(child, Polygon) and not child.closed and child.style.stroke:
                pieces.append([ctx.pt(x, y) for x, y in child.points])
            elif isinstance(child, Polygon) and child.closed and len(child.points) == 3:
                head = ctx.pt(*child.points[0])  # arrow heads are written as arrow ends
                continue
            else:
                rest.append(child)
                continue
            style = style or getattr(child, "style", None)
        if not pieces or style is None:
            return False
        chains: list[list[Point]] = []
        for piece in pieces:
            if chains and math.dist(chains[-1][-1], piece[0]) < 1.5 * ctx.k:
                chains[-1].extend(piece[1:])
            else:
                chains.append(list(piece))
        main = 0
        if head is not None:
            main = min(range(len(chains)), key=lambda i: math.dist(chains[i][-1], head))
            if math.dist(chains[main][-1], head) > 0.5 * ctx.k:
                chains[main].append(head)
        paint = self._paint(style, ctx, filled=False)
        for i, chain in enumerate(chains):
            pts = simplify(chain, _MAX_ARROW_POINTS, unit=ctx.k)
            if i != main:
                self.polyline("line", pts, ctx, paint)
                continue
            self.arrow(pts, group, ctx, paint, head is not None)
        self.write(rest, ctx)
        return True

    def arrow(
        self, pts: list[Point], group: Group, ctx: _Ctx, paint: dict[str, Any], head: bool
    ) -> None:
        el = self.polyline("arrow", pts, ctx, paint, endArrowhead="arrow" if head else None)
        if group.data:
            el["customData"] = {"okasa": dict(sorted(group.data.items()))}
        ends = (
            ("startBinding", self._end(group.data.get("source"), ctx), pts[0]),
            ("endBinding", self._end(group.data.get("target"), ctx), pts[-1]),
        )
        for side, end, point in ends:
            if end is None:
                continue
            ident, box = end
            gap = max(1.0, _outline_gap(point, box))
            el[side] = {"elementId": ident, "focus": 0, "gap": _r(gap)}
            self.bound.setdefault(ident, []).append(el["id"])

    def _end(self, key: str | None, ctx: _Ctx) -> tuple[str, Box] | None:
        """Return the container id and scaled box that an edge end binds to."""
        if key is None:
            return None
        if key in self.nodes:
            return self.container_id("node", key), self.scaled(self.nodes[key])
        if key in self.frames:
            self.container("frame", key, self.frames[key], ctx)  # once per frame
            return self.container_id("frame", key), self.scaled(self.frames[key])
        return None

    # -- result

    def finish(self) -> list[dict[str, Any]]:
        for ident, arrows in self.bound.items():
            self.containers[ident]["boundElements"] = [{"id": a, "type": "arrow"} for a in arrows]
        uses: dict[str, int] = {}
        for el in self.elements:
            for gid in el["groupIds"]:
                uses[gid] = uses.get(gid, 0) + 1
        final = {
            gid: _digest(self.salt, "group", gid)[:20] for gid, n in uses.items() if n >= 2
        }  # a group of one element is not a group
        for el in self.elements:
            el["groupIds"] = [final[g] for g in reversed(el["groupIds"]) if g in final]
        return self.elements


def _run(scene: Scene, style: str, scale: float, salt: str) -> _Export:
    if style not in STYLES:
        raise ValueError(f"unknown style {style!r}. Use one of: {', '.join(STYLES)}")
    if not scale > 0:
        raise ValueError(f"scale must be positive, got {scale!r}")
    from okasa.glyphs import expand_glyphs

    scene = expand_glyphs(scene)
    export = _Export(scene, style, scale, salt)
    export.write(scene.children, _Ctx(k=scale))
    export.finish()
    return export


def to_excalidraw(scene: Scene, *, style: str = "clean", scale: float = 1.0) -> dict[str, Any]:
    """Export a scene as an Excalidraw document.

    Nodes become groups with an invisible container each. Edges become arrows
    bound to the containers of their two nodes, so they follow when a node
    moves. Text stays editable text. Equal scenes give equal documents.

    Parameters
    ----------
    scene
        A built scene.
    style
        ``clean`` writes ``roughness`` 0 and a plain sans font. ``hand`` writes
        ``roughness`` 1 and the hand-drawn font.
    scale
        Factor for all coordinates, sizes, font sizes and stroke widths.

    Returns
    -------
    dict
        The ``.excalidraw`` document as plain data. Write it with
        :func:`dumps_excalidraw`.
    """
    export = _run(scene, style, scale, scene.title)
    return {
        "type": "excalidraw",
        "version": 2,
        "source": f"okasa {__version__}",
        "elements": export.elements,
        "appState": {
            "viewBackgroundColor": export.background if scene.background != "" else "transparent",
            "gridSize": 20,
            "gridModeEnabled": False,
        },
        "files": {},
    }


def dumps_excalidraw(document: dict[str, Any]) -> str:
    """Return the document as JSON text with 2-space indent and a trailing newline."""
    return json.dumps(document, indent=2, ensure_ascii=False) + "\n"


def glyph_library(
    theme: str | Theme = "light",
    *,
    names: list[str] | tuple[str, ...] | None = None,
    style: str = "clean",
    shapes: bool = True,
    icons: str | None = None,
) -> dict[str, Any]:
    """Build an Excalidraw library with one item per glyph and per node shape.

    Each item holds the drawing at a fixed size with its name under it, all in
    one group. Shape items are named ``shape <name>``. Icon items are named
    ``icon <pack>:<id>`` and show the icon at 48 px in the theme's ink.

    Parameters
    ----------
    theme
        Theme name, theme file or theme object.
    names
        Glyph names. By default every registered glyph.
    style
        ``clean`` or ``hand``, as in :func:`to_excalidraw`.
    shapes
        Also add the twelve node shapes of ``okasa.shapes``.
    icons
        Also add every icon of this pack, in ``pack.yaml`` order: a pack id or
        a pack folder.

    Returns
    -------
    dict
        The ``.excalidrawlib`` document, version 2.
    """
    from okasa.glyphs import available_glyphs, draw_glyph
    from okasa.glyphs.sheet import _SAMPLES
    from okasa.scene.primitives import Box
    from okasa.scene.shapes import draw_shape
    from okasa.shapes import SHAPES

    tokens = load_theme(theme)
    chosen = list(available_glyphs()) if names is None else list(names)
    items: list[dict[str, Any]] = []

    def add(kind: str, name: str, label: str, scene: Scene) -> None:
        export = _run(scene, style, 1.0, f"library:{kind}:{name}")
        items.append(
            {
                "id": f"okasa-{kind}-{_slug(name)}-{_digest('library', kind, name)[:8]}",
                "status": "unpublished",
                "created": 1,
                "name": label,
                "elements": export.elements,
            }
        )

    def caption(item: Any, label: str) -> None:
        item.text(
            _GLYPH_W / 2, _GLYPH_H + 18, label, size=12, fill=tokens.colors.ink, anchor="middle"
        )

    for name in chosen:
        scene = Scene(theme=tokens, title=f"glyph {name}", background="")
        item = scene.group(role="library-item")
        item.add(draw_glyph(name, _GLYPH_W, _GLYPH_H, tokens, **dict(_SAMPLES.get(name, {}))))
        caption(item, name)
        add("glyph", name, name, scene)
    for name in SHAPES if shapes else ():
        scene = Scene(theme=tokens, title=f"shape {name}", background="")
        item = scene.group(role="library-item")
        draw_shape(item, name, Box(0.0, 0.0, _GLYPH_W, _GLYPH_H), tokens)
        caption(item, name)
        add("shape", name, f"shape {name}", scene)
    if icons is not None:
        from okasa.icons import activate, get_pack, place_icon

        pack = get_pack(activate(icons))
        for name, icon in pack.icons.items():
            scene = Scene(theme=tokens, title=f"icon {icon.ref}", background="")
            item = scene.group(role="library-item")
            x, y = (_GLYPH_W - _ICON) / 2, (_GLYPH_H - _ICON) / 2
            place_icon(item, icon, x, y, _ICON, color=tokens.colors.ink)
            caption(item, name)
            add("icon", icon.ref, f"icon {icon.ref}", scene)
    return {
        "type": "excalidrawlib",
        "version": 2,
        "source": f"okasa {__version__}",
        "libraryItems": items,
    }
