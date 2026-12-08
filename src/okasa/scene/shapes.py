"""Static drawing of node outlines.

The twelve shapes of :data:`okasa.shapes.SHAPES` are resizable outlines. Layouts
and exporters draw them with :func:`draw_shape`. A shape fills its box exactly
and returns the inner box where content can sit without touching the outline.
:func:`shape_inset` gives the same insets without drawing, so a layout can size
a node first.

Shapes hold no text. They encode no size: the outline follows the box that the
layout chose.
"""

from __future__ import annotations

import math
from collections.abc import Sequence

from okasa.scene.primitives import Box, Canvas
from okasa.shapes import SHAPES
from okasa.themes import Theme

__all__ = [
    "CHIP_PINS",
    "PAD",
    "RING",
    "draw_shape",
    "draw_tier_cylinder",
    "folder_tab",
    "frame_tag",
    "shape_inset",
    "stack_front",
]

#: Smallest padding between an outline and the content inside.
PAD = 8.0
#: Distance of the selection ring outside the box.
RING = 3.0

_KAPPA = 0.5523  # cubic Bezier handle length for a quarter ellipse

Point = tuple[float, float]


def _resolve(shape: str) -> str:
    return shape if shape in SHAPES else "card"


def _f(x: float, y: float) -> str:
    return f"{x:.2f},{y:.2f}"


# geometry of each shape, as a function of the box size ----------------------------------


def _card_r(w: float, h: float) -> float:
    return max(0.0, min(6.0, w / 4, h / 4))


def _cyl_ry(w: float, h: float) -> float:
    return max(1.5, min(7.0, h * 0.12, w * 0.18))


def _stack_step(w: float, h: float) -> float:
    """Offset between the three cards of a stack. Never below 3 px, so three cards show."""
    return max(3.0, min(4.0, w * 0.08, h * 0.08))


def stack_front(box: Box) -> Box:
    """Return the front card of a stack drawn in ``box``. The cards behind peek out right and up."""
    step = _stack_step(box.w, box.h)
    return Box(box.x, box.y + 2 * step, box.w - 2 * step, box.h - 2 * step)


def _fold(w: float, h: float) -> float:
    return max(3.0, min(10.0, w * 0.25, h * 0.3))


#: Pins per side of a ``chip``. Fixed: never a count of CPUs and never a function of width.
CHIP_PINS = 4


def _plate(w: float, h: float) -> tuple[float, float, float]:
    """Width, height and prompt room of the name plate of a job (the ``folder`` shape).

    The plate is 16 px high from a 54 px high box up. The prompt room on its
    left holds the prompt mark. The name room after it keeps the width that the
    tab of earlier versions had.
    """
    th = max(5.0, min(16.0, h * 0.3))
    pw = max(3.0, min(6.0, th * 0.4))
    tw = min(max(w * 0.38, th * 3) + pw, w * 0.8)
    return tw, th, pw


def _pin(w: float, h: float) -> float:
    return max(2.0, min(5.0, h * 0.1, w * 0.1))


def _tag(w: float, h: float) -> float:
    """Height of the band at the top of a frame that holds its tag."""
    return max(6.0, min(18.0, h * 0.3))


def _wall_gap(w: float, h: float, sw: float) -> float:
    """Distance between the outer and the inner wall of a frame. Both walls always show."""
    return max(3.0, sw + 1.5)


def _frame_mark(box: Box) -> Box:
    """The filled tag of a ``frame``: a small dark plate centred on the top wall.

    A layout or glyph that prints a tag word draws it over this mark.
    """
    t = _tag(box.w, box.h)
    th = max(4.0, min(8.0, t * 0.5))
    tw = max(8.0, min(28.0, box.w * 0.3))
    x = box.x + min(PAD, box.w * 0.12) + 3
    return Box(x, box.y + t / 2 - th / 2, tw, th)


def _hex_k(w: float, h: float) -> float:
    short = min(w, h)
    long = max(w, h)
    return min(short * 0.29, long * 0.25)


def folder_tab(box: Box) -> Box:
    """Return the name room of a ``folder`` (a job) drawn in ``box``.

    It is the part of the name plate after the prompt mark. Layouts print the
    job name there. Its bottom is the top edge of the card below the plate.
    """
    tw, th, pw = _plate(box.w, box.h)
    return Box(box.x + pw, box.y, tw - pw, th)


def frame_tag(box: Box) -> Box:
    """Return the band of a ``frame`` that holds its tag, centred on the top edge."""
    t = _tag(box.w, box.h)
    return Box(box.x + PAD, box.y, max(0.0, box.w - 2 * PAD), t)


def shape_inset(shape: str, w: float, h: float) -> tuple[float, float, float, float]:
    """Return the insets (left, top, right, bottom) of the inner box of a shape.

    The inner box is where content can sit without touching the outline. It
    keeps at least :data:`PAD` from straight edges. Unknown shapes use ``card``.
    """
    s = _resolve(shape)
    p = PAD
    if s in ("rect", "card", "document"):
        return (p, p, p, p)
    if s == "pill":
        r = min(w, h) / 2
        if w >= h:
            a = max(0.0, h / 2 - p)
            side = max(p, r - math.sqrt(max(0.0, r * r - a * a)) + 4)
            return (side, p, side, p)
        a = max(0.0, w / 2 - p)
        end = max(p, r - math.sqrt(max(0.0, r * r - a * a)) + 4)
        return (p, end, p, end)
    if s == "circle":
        k = 1 - 1 / math.sqrt(2)
        return (w / 2 * k + 2, h / 2 * k + 2, w / 2 * k + 2, h / 2 * k + 2)
    if s == "diamond":
        return (w / 4 + 2, h / 4 + 2, w / 4 + 2, h / 4 + 2)
    if s == "hexagon":
        k = _hex_k(w, h)
        if w >= h:
            return (k + 4, p, k + 4, p)
        return (p, k + 4, p, k + 4)
    if s == "cylinder":
        ry = _cyl_ry(w, h)
        return (p, 2 * ry + 4, p, max(p, ry + 4))
    if s == "stack":
        step = _stack_step(w, h)
        return (p, 2 * step + p, 2 * step + p, p)
    if s == "folder":
        _, th, _ = _plate(w, h)
        return (p, th + p, p, p)
    if s == "chip":
        pin = _pin(w, h)
        return (p, pin + p, p, pin + p)
    # frame
    return (p, _tag(w, h) + 4, p, p)


def _inner(box: Box, inset: tuple[float, float, float, float]) -> Box:
    left, top, right, bottom = inset
    w = max(0.0, box.w - left - right)
    h = max(0.0, box.h - top - bottom)
    return Box(box.x + left, box.y + top, w, h)


# outlines -------------------------------------------------------------------------------


def _rounded(points: Sequence[Point], radii: Sequence[float]) -> str:
    """Closed path through ``points`` with each corner rounded by its radius."""
    n = len(points)
    parts: list[str] = []
    for i in range(n):
        px, py = points[i - 1]
        cx, cy = points[i]
        nx, ny = points[(i + 1) % n]
        r = radii[i]
        d1 = math.hypot(cx - px, cy - py) or 1.0
        d2 = math.hypot(nx - cx, ny - cy) or 1.0
        r = min(r, d1 / 2, d2 / 2)
        ax, ay = cx + (px - cx) * r / d1, cy + (py - cy) * r / d1
        bx, by = cx + (nx - cx) * r / d2, cy + (ny - cy) * r / d2
        parts.append(("M" if i == 0 else "L") + _f(ax, ay))
        if r > 0:
            parts.append("Q" + _f(cx, cy) + " " + _f(bx, by))
    return " ".join(parts) + " Z"


def _ellipse(cx: float, cy: float, rx: float, ry: float) -> str:
    kx, ky = _KAPPA * rx, _KAPPA * ry
    return (
        f"M{_f(cx + rx, cy)} "
        f"C{_f(cx + rx, cy + ky)} {_f(cx + kx, cy + ry)} {_f(cx, cy + ry)} "
        f"C{_f(cx - kx, cy + ry)} {_f(cx - rx, cy + ky)} {_f(cx - rx, cy)} "
        f"C{_f(cx - rx, cy - ky)} {_f(cx - kx, cy - ry)} {_f(cx, cy - ry)} "
        f"C{_f(cx + kx, cy - ry)} {_f(cx + rx, cy - ky)} {_f(cx + rx, cy)} Z"
    )


def _half_down(x1: float, x2: float, y: float, ry: float) -> str:
    """Lower half of an ellipse from (x1, y) to (x2, y), as path segments without a move."""
    cx, rx = (x1 + x2) / 2, (x2 - x1) / 2
    kx, ky = _KAPPA * rx, _KAPPA * ry
    return (
        f"C{_f(x1, y + ky)} {_f(cx - kx, y + ry)} {_f(cx, y + ry)} "
        f"C{_f(cx + kx, y + ry)} {_f(x2, y + ky)} {_f(x2, y)}"
    )


def _half_up(x2: float, x1: float, y: float, ry: float) -> str:
    """Upper half of an ellipse from (x2, y) back to (x1, y), as path segments."""
    cx, rx = (x1 + x2) / 2, (x2 - x1) / 2
    kx, ky = _KAPPA * rx, _KAPPA * ry
    return (
        f"C{_f(x2, y - ky)} {_f(cx + kx, y - ry)} {_f(cx, y - ry)} "
        f"C{_f(cx - kx, y - ry)} {_f(x1, y - ky)} {_f(x1, y)}"
    )


def _hex_points(b: Box) -> list[Point]:
    k = _hex_k(b.w, b.h)
    if b.w >= b.h:
        return [
            (b.x + k, b.y),
            (b.x2 - k, b.y),
            (b.x2, b.cy),
            (b.x2 - k, b.y2),
            (b.x + k, b.y2),
            (b.x, b.cy),
        ]
    return [
        (b.cx, b.y),
        (b.x2, b.y + k),
        (b.x2, b.y2 - k),
        (b.cx, b.y2),
        (b.x, b.y2 - k),
        (b.x, b.y + k),
    ]


def _job(
    canvas: Canvas,
    b: Box,
    theme: Theme,
    *,
    paint: str | None,
    ink: str,
    mark: str | None,
    sw: float,
    dash: str | None,
) -> None:
    """A job: a card with a name plate on its top-left edge and a prompt mark.

    The plate is a separate square-cornered plate in ``faint``, flush with the
    left edge, sitting on the card. It has no slanted side and does not open into
    the card, so it does not read as a directory tab. The prompt mark ``>`` sits
    at its left. When the card has no room for content, the mark moves into the
    card, where it stays legible at key size. ``mark=None`` draws no prompt mark:
    the cards behind the front one of a job array.
    """
    c = theme.colors
    tw, th, pw = _plate(b.w, b.h)
    yt = b.y + th
    r = min(6.0, b.w / 4, (b.h - th) / 4)
    body = [(b.x, yt), (b.x2, yt), (b.x2, b.y2), (b.x, b.y2)]
    canvas.path(_rounded(body, [0.0, r, r, r]), cap=None, fill=paint, stroke=ink, sw=sw, dash=dash)
    pr = min(2.0, th / 4)
    plate = [(b.x, yt), (b.x, b.y), (b.x + tw, b.y), (b.x + tw, yt)]
    canvas.path(
        _rounded(plate, [0.0, pr, pr, 0.0]),
        cap=None,
        fill=c.faint if paint else None,
        stroke=ink,
        sw=sw,
        dash=dash,
    )
    if mark is None:
        return
    room = b.h - th - 2 * PAD
    if th >= 9 or room > 0:
        k = max(2.0, min(3.5, th * 0.22))
        x, cy = b.x + max(2.5, pw - 1.0), b.y + th / 2
    else:  # key size: the plate is too low, the prompt sits in the empty card
        k = max(2.0, min(3.5, (b.h - th) * 0.28))
        x, cy = b.x + max(3.0, b.w * 0.18), yt + (b.h - th) / 2
    canvas.polygon(
        [(x, cy - k), (x + k * 0.95, cy), (x, cy + k)],
        stroke=mark,
        sw=max(1.25, min(sw, 2.0)),
        closed=False,
    )


def _document_points(b: Box) -> list[Point]:
    f = _fold(b.w, b.h)
    return [(b.x, b.y), (b.x2 - f, b.y), (b.x2, b.y + f), (b.x2, b.y2), (b.x, b.y2)]


def _ring(canvas: Canvas, s: str, b: Box, color: str) -> None:
    """Selection ring: solid 1 px in the selection colour. It follows the shape.

    Solid since design language v2: a
    dashed outline means an unknown size and nothing else.
    """
    if s == "rect":
        canvas.rect(b.x, b.y, b.w, b.h, rx=2, stroke=color, sw=1.0)
    elif s in ("card", "folder", "document"):
        canvas.rect(b.x, b.y, b.w, b.h, rx=_card_r(b.w, b.h) + 2, stroke=color, sw=1.0)
    elif s == "pill":
        canvas.rect(b.x, b.y, b.w, b.h, rx=min(b.w, b.h) / 2, stroke=color, sw=1.0)
    elif s == "circle":
        if abs(b.w - b.h) < 0.5:
            canvas.circle(b.cx, b.cy, b.w / 2, stroke=color, sw=1.0)
        else:
            canvas.path(_ellipse(b.cx, b.cy, b.w / 2, b.h / 2), cap=None, stroke=color, sw=1.0)
    elif s == "diamond":
        pts = [(b.cx, b.y), (b.x2, b.cy), (b.cx, b.y2), (b.x, b.cy)]
        canvas.polygon(pts, stroke=color, sw=1.0)
    elif s == "hexagon":
        canvas.polygon(_hex_points(b), stroke=color, sw=1.0)
    else:  # cylinder, stack, chip, frame: a rounded box around the whole silhouette
        canvas.rect(b.x, b.y, b.w, b.h, rx=4, stroke=color, sw=1.0)


# cylinder and its tier marks --------------------------------------------------------------


def _plain_cylinder(
    canvas: Canvas, b: Box, paint: str | None, ink: str, sw: float, dash: str | None
) -> None:
    ry = _cyl_ry(b.w, b.h)
    yt, yb = b.y + ry, b.y2 - ry
    body = (
        f"M{_f(b.x, yt)} L{_f(b.x, yb)} {_half_down(b.x, b.x2, yb, ry)} "
        f"L{_f(b.x2, yt)} {_half_up(b.x2, b.x, yt, ry)} Z"
    )
    canvas.path(body, cap=None, fill=paint, stroke=ink, sw=sw, dash=dash)
    canvas.path(
        f"M{_f(b.x, yt)} {_half_down(b.x, b.x2, yt, ry)}",
        stroke=ink,
        sw=sw,
        dash=dash,
        cap=None,
    )


def _ellipse_half(x1: float, x2: float, y: float, ry: float) -> str:
    k = _KAPPA
    cx, rx = (x1 + x2) / 2, (x2 - x1) / 2
    y_mid, y_hand = y + ry, y + k * ry
    return (
        f"M{x1:.2f},{y:.2f} C{x1:.2f},{y_hand:.2f} {cx - k * rx:.2f},{y_mid:.2f} "
        f"{cx:.2f},{y_mid:.2f} C{cx + k * rx:.2f},{y_mid:.2f} {x2:.2f},{y_hand:.2f} "
        f"{x2:.2f},{y:.2f}"
    )


def _arc_to(x1: float, x2: float, y: float, ry: float, *, down: bool) -> str:
    """Half an ellipse from (x1, y) to (x2, y) as two cubic segments, without a move."""
    k = _KAPPA
    cx, rx = (x1 + x2) / 2, (x2 - x1) / 2
    s = 1 if down else -1
    ym, yh = y + s * ry, y + s * k * ry
    return (
        f"C{x1:.2f},{yh:.2f} {cx - k * rx:.2f},{ym:.2f} {cx:.2f},{ym:.2f} "
        f"C{cx + k * rx:.2f},{ym:.2f} {x2:.2f},{yh:.2f} {x2:.2f},{y:.2f}"
    )


def _pinched(cyl: Box, ry: float, waist: float) -> str:
    """Outline of a cylinder whose sides curve in to a waist at mid height: an hourglass."""
    yt, yb, ym = cyl.y + ry, cyl.y2 - ry, (cyl.y + cyl.y2) / 2
    x1, x2 = cyl.x, cyl.x2
    return (
        f"M{x1:.2f},{yt:.2f} Q{x1 + 2 * waist:.2f},{ym:.2f} {x1:.2f},{yb:.2f} "
        f"{_arc_to(x1, x2, yb, ry, down=True)} "
        f"Q{x2 - 2 * waist:.2f},{ym:.2f} {x2:.2f},{yt:.2f} "
        f"{_arc_to(x2, x1, yt, ry, down=False)} Z"
    )


def draw_tier_cylinder(
    canvas: Canvas,
    cyl: Box,
    tier: str,
    *,
    fill: str | None,
    stroke: str,
    sw: float,
    dash: str | None,
    roof: tuple[float, float],
) -> None:
    """Draw a storage cylinder with the mark of its tier. The glyph and the shape share it.

    ``scratch`` pinches the sides to a waist (an hourglass), ``project`` adds one
    heavy band, ``archive`` fills the base and ``home`` adds a filled roof.
    ``roof`` gives the apex and the base height of the roof, so the glyph can put
    it above the lid and a node can keep it inside its box. An unknown tier draws
    a plain cylinder. The outline keeps ``dash``, so an unknown size stays visible.
    """
    ry = _cyl_ry(cyl.w, cyl.h)
    if tier == "scratch":
        canvas.path(
            _pinched(cyl, ry, min(cyl.w * 0.2, 7.0)),
            cap=None,
            fill=fill,
            stroke=stroke,
            sw=sw,
            dash=dash,
        )
        canvas.path(_ellipse_half(cyl.x, cyl.x2, cyl.y + ry, ry), stroke=stroke, sw=sw, dash=dash)
    else:
        _plain_cylinder(canvas, cyl, fill, stroke, sw, dash)
    yt, yb = cyl.y + ry, cyl.y2 - ry
    if tier == "project":  # one heavy band round the middle
        band = max(2.0, min(3.5, cyl.h * 0.08))
        y = yt + (yb - yt) * 0.55
        if cyl.h > 60:  # a tall node: the band sits low, clear of the text
            y = yb - ry - 1 - band
        canvas.path(_ellipse_half(cyl.x, cyl.x2, y, ry), stroke=stroke, sw=band, cap="butt")
    elif tier == "archive":  # a filled base: the lower third of the body is solid
        y = max(yt + (yb - yt) * 0.62, yb - 4.0)  # a thin foot on a tall node
        d = (
            f"{_ellipse_half(cyl.x, cyl.x2, y, ry)} L{cyl.x2:.2f},{yb:.2f} "
            f"{_arc_to(cyl.x2, cyl.x, yb, ry, down=True)} Z"
        )
        canvas.path(d, fill=stroke, stroke=stroke, sw=1.0, cap=None)
    elif tier == "home":  # a filled roof
        apex, base = roof
        half = min(cyl.w * 0.34, (base - apex) * 1.7)
        canvas.polygon(
            [(cyl.cx - half, base), (cyl.cx, apex), (cyl.cx + half, base)],
            fill=stroke,
            stroke=stroke,
            sw=1.0,
        )


def draw_shape(
    canvas: Canvas,
    shape: str,
    box: Box,
    theme: Theme,
    *,
    fill: str | None = None,
    stroke: str | None = None,
    sw: float = 1.2,
    dash: str | None = None,
    selected: bool = False,
    tier: str | None = None,
) -> Box:
    """Draw a node outline that exactly occupies ``box``. Return the inner box.

    Parameters
    ----------
    shape
        One of :data:`okasa.shapes.SHAPES`. Unknown names fall back to ``card``.
    fill
        Fill colour. ``None`` uses the ``card`` token (no fill for ``frame``).
        ``"none"`` paints no fill.
    stroke
        Outline colour. ``None`` uses the ``edge`` token.
    sw
        Outline width in pixels.
    dash
        Dash pattern of the outline, for example ``"4 3"`` for an unknown size.
    selected
        Draw the selection of the theme: an outline of ``strokes.select`` in
        ``select`` and a solid 1 px ring 3 px outside the box. Never a role
        hue. The dash is dropped.
    tier
        Only for ``cylinder``. A storage tier (``scratch``, ``project``, ``home``,
        ``archive``) draws the mark of that tier inside the box, as the
        ``storage`` glyph does. The outline keeps its dash on top of the mark.

    Shapes: ``rect``, ``card`` (rounded), ``pill`` (stadium), ``circle``
    (an ellipse when the box is not square), ``diamond``, ``hexagon``,
    ``cylinder`` (storage), ``stack`` (three offset cards, the front one holds the
    content), ``document`` (folded corner), ``folder`` (card with a tab: a job),
    ``chip`` (compute node with pins on the top and bottom edges) and ``frame``
    (container: a double-walled frame with a band for a tag on its top edge).
    """
    s = _resolve(shape)
    c = theme.colors
    b = box
    if fill is None:
        paint: str | None = None if s == "frame" else c.card
    else:
        paint = None if fill in ("none", "") else fill
    ink = stroke or c.edge
    if selected:
        _ring(canvas, s, b.grown(RING), c.select)
        ink, sw, dash = c.select, theme.strokes.select, None

    if s == "rect":
        canvas.rect(b.x, b.y, b.w, b.h, fill=paint, stroke=ink, sw=sw, dash=dash)
    elif s == "card":
        canvas.rect(
            b.x, b.y, b.w, b.h, rx=_card_r(b.w, b.h), fill=paint, stroke=ink, sw=sw, dash=dash
        )
    elif s == "pill":
        canvas.rect(
            b.x, b.y, b.w, b.h, rx=min(b.w, b.h) / 2, fill=paint, stroke=ink, sw=sw, dash=dash
        )
    elif s == "circle":
        if abs(b.w - b.h) < 0.5:
            canvas.circle(b.cx, b.cy, b.w / 2, fill=paint, stroke=ink, sw=sw, dash=dash)
        else:
            canvas.path(
                _ellipse(b.cx, b.cy, b.w / 2, b.h / 2),
                cap=None,
                fill=paint,
                stroke=ink,
                sw=sw,
                dash=dash,
            )
    elif s == "diamond":
        pts = [(b.cx, b.y), (b.x2, b.cy), (b.cx, b.y2), (b.x, b.cy)]
        canvas.polygon(pts, fill=paint, stroke=ink, sw=sw, dash=dash)
    elif s == "hexagon":
        canvas.polygon(_hex_points(b), fill=paint, stroke=ink, sw=sw, dash=dash)
    elif s == "cylinder":
        if tier:
            ry = _cyl_ry(b.w, b.h)
            draw_tier_cylinder(
                canvas,
                b,
                tier,
                fill=paint,
                stroke=ink,
                sw=sw,
                dash=dash,
                roof=(b.y + 0.5, b.y + 2 * ry - 1),
            )
        else:
            _plain_cylinder(canvas, b, paint, ink, sw, dash)
    elif s == "stack":  # always exactly three cards. The back two keep a thin outline
        step = _stack_step(b.w, b.h)
        r = min(3.0, b.w / 8, b.h / 8)
        cw, ch = b.w - 2 * step, b.h - 2 * step
        for k in (2, 1, 0):
            canvas.rect(
                b.x + k * step,
                b.y + (2 - k) * step,
                cw,
                ch,
                rx=r,
                fill=paint,
                stroke=ink,
                sw=sw if k == 0 else min(sw, 1.25),
                dash=dash,
            )
    elif s == "document":
        f = _fold(b.w, b.h)
        canvas.polygon(_document_points(b), fill=paint, stroke=ink, sw=sw, dash=dash)
        corner = [(b.x2 - f, b.y), (b.x2 - f, b.y + f), (b.x2, b.y + f)]
        canvas.polygon(corner, fill=c.faint if paint else None, stroke=ink, sw=min(sw, 1.0))
    elif s == "folder":  # a job: card, name plate and prompt mark
        _job(
            canvas, b, theme, paint=paint, ink=ink, mark=c.select if selected else c.ink,
            sw=sw, dash=dash,
        )  # fmt: skip
    elif s == "chip":
        pin = _pin(b.w, b.h)
        canvas.rect(
            b.x,
            b.y + pin,
            b.w,
            b.h - 2 * pin,
            rx=min(2.0, b.h / 8),
            fill=paint,
            stroke=ink,
            sw=sw,
            dash=dash,
        )
        span = b.w - 2 * min(PAD, b.w / 5)
        x0 = b.x + (b.w - span) / 2
        for i in range(CHIP_PINS):  # fixed count, spaced evenly at every width
            px = x0 + span * (i + 0.5) / CHIP_PINS
            canvas.line(px, b.y, px, b.y + pin, stroke=ink, sw=1.25, cap="butt")
            canvas.line(px, b.y2 - pin, px, b.y2, stroke=ink, sw=1.25, cap="butt")
    else:  # frame: double wall and a filled tag on the top wall, at every size
        t = _tag(b.w, b.h)
        top = b.y + t / 2
        gap = _wall_gap(b.w, b.h, sw)
        r = min(8.0, b.w / 6, (b.h - t / 2) / 4)
        canvas.rect(b.x, top, b.w, b.y2 - top, rx=r, fill=paint, stroke=ink, sw=sw, dash=dash)
        canvas.rect(
            b.x + gap,
            top + gap,
            max(0.0, b.w - 2 * gap),
            max(0.0, b.y2 - top - 2 * gap),
            stroke=c.edge if not selected else c.select,
            sw=0.75,
            rx=max(0.0, r - gap),
            dash=dash,
        )
        mark = _frame_mark(b)
        canvas.rect(mark.x, mark.y, mark.w, mark.h, fill=ink, rx=1.5)
    return _inner(b, shape_inset(s, b.w, b.h))
