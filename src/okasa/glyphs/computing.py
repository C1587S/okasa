"""Computing glyphs: jobs, arrays, compute nodes, containers, storage and scheduling marks.

Original drawings in the grammar of okasa. No logos and no product icons.
Every glyph is schematic. A count of cards, pins or marks is a fixed symbol.
It never states a number of tasks, CPUs or bytes. Values are printed as words.
"""

from __future__ import annotations

import math

from okasa.glyphs import GlyphContext, register_glyph
from okasa.scene.parts import DEPENDENCIES, dependency_edge
from okasa.scene.primitives import Box, Group
from okasa.scene.shapes import (
    CHIP_PINS,
    _frame_mark,
    _job,
    draw_shape,
    draw_tier_cylinder,
    folder_tab,
)
from okasa.scene.text import text_width

_MIN_TEXT = 11.0
_LABEL_H = 15.0  # room for one 11 px label line under a glyph
_STEP = 4.0  # offset of stacked cards, as in the tensor depth rule

TIERS = ("scratch", "project", "home", "archive")


def _dash(ctx: GlyphContext) -> str | None:
    return "4 3" if ctx.unknown else None


def _unknown_frame(g: Group, w: float, h: float, ctx: GlyphContext) -> None:
    """A dashed outline around a glyph without an outline of its own, for an unknown size.

    The marks inside stay solid, so a dash keeps one meaning.
    """
    if ctx.unknown:
        c = ctx.theme.colors
        g.rect(0.5, 0.5, w - 1, h - 1, stroke=c.muted, sw=1, rx=2, dash=_dash(ctx))


def _pad(ctx: GlyphContext) -> float:
    """Room between the drawing and the dashed outline of an unknown size."""
    return 4.0 if ctx.unknown else 1.0


def _fit(w: float, h: float, aspect: float, *, bottom: float = 0.0, pad: float = 1.0) -> Box:
    """Largest box with this width to height ratio, centred in the glyph above ``bottom``."""
    aw, ah = w - 2 * pad, h - bottom - 2 * pad
    bw = min(aw, ah * aspect)
    bh = bw / aspect
    return Box((w - bw) / 2, pad + (ah - bh) / 2, bw, bh)


def _label_room(w: float, h: float, text: str, family: str = "mono") -> bool:
    return h >= 58 and text_width(text, _MIN_TEXT, family) <= w - 2


def _label(g: Group, w: float, h: float, text: str, fill: str, family: str = "mono") -> None:
    g.text(w / 2, h - 3.5, text, size=_MIN_TEXT, fill=fill, family=family, anchor="middle")


def _script(g: Group, box: Box, ctx: GlyphContext) -> None:
    """A name bar in the plate and two script lines in the card: the command that the job runs."""
    c = ctx.theme.colors
    tab = folder_tab(box)
    body = Box(box.x, tab.y2, box.w, box.y2 - tab.y2)
    if tab.h >= 9 and tab.w >= 14:  # the job name, as a short bar after the prompt
        g.line(tab.x + 4, tab.cy, tab.x2 - 4, tab.cy, stroke=c.muted, sw=1.5, cap="butt")
    if body.h < 14:
        return
    x = body.x + max(4.0, body.w * 0.1)
    rows = (body.y + body.h * 0.38, body.y + body.h * 0.68)
    g.line(x, rows[0], body.x + body.w * 0.8, rows[0], stroke=c.muted, sw=1.5, cap="butt")
    g.line(x, rows[1], body.x + body.w * 0.6, rows[1], stroke=c.edge, sw=1.5, cap="butt")


def _job_card(g: Group, box: Box, ctx: GlyphContext, *, dash: str | None, script: bool) -> None:
    """A job card. Only the front card (``script=True``) carries the prompt and the script."""
    c = ctx.theme.colors
    if script:
        draw_shape(g, "folder", box, ctx.theme, fill=c.card, stroke=c.ink, sw=1.0, dash=dash)
        _script(g, box, ctx)
    else:
        _job(g, box, ctx.theme, paint=c.card, ink=c.ink, mark=None, sw=1.0, dash=dash)


@register_glyph("job")
def job(g: Group, w: float, h: float, ctx: GlyphContext) -> None:
    """One batch job: a card with a name plate and a prompt, holding the script it runs."""
    _job_card(g, _fit(w, h, 1.35), ctx, dash=_dash(ctx), script=True)


def _array_text(ctx: GlyphContext) -> str:
    rng = ctx.params.get("range")
    throttle = ctx.params.get("throttle")
    text = str(rng) if rng not in (None, "") else "?"
    if throttle not in (None, ""):
        text += f" %{throttle}"
    return text


@register_glyph("job-array")
def job_array(g: Group, w: float, h: float, ctx: GlyphContext) -> None:
    """Job array: three stacked job cards. Never the task count.

    ``range`` and ``throttle`` are printed below with ``label=True``. A stated but
    unknown range gives a dashed outline and ``?``.
    """
    c = ctx.theme.colors
    text = _array_text(ctx)
    stated_unknown = "range" in ctx.params and ctx.params.get("range") in (None, "")
    dash = "4 3" if ctx.unknown or stated_unknown else None
    show = bool(ctx.params.get("label")) and _label_room(w, h, text)
    area = _fit(w, h, 1.3, bottom=_LABEL_H if show else 0.0)
    step = max(3.0, min(_STEP, area.w * 0.08, area.h * 0.1))  # three cards show at every size
    cw, ch = area.w - 2 * step, area.h - 2 * step
    for k in (2, 1, 0):
        card = Box(area.x + k * step, area.y + (2 - k) * step, cw, ch)
        _job_card(g, card, ctx, dash=dash, script=k == 0)
    if show:
        _label(g, w, h, text, c.ink)


@register_glyph("compute-node")
def compute_node(g: Group, w: float, h: float, ctx: GlyphContext) -> None:
    """Compute node: a chip with four pins per side. A grid of cores marks a GPU.

    Only ``gpu=True`` draws the grid. Without it the chip holds one plain die.
    ``cpus`` is printed as a word, never as pins or cells.
    """
    c = ctx.theme.colors
    cpus = ctx.params.get("cpus")
    gpu = bool(ctx.params.get("gpu"))
    text = f"{cpus} cpu" if cpus not in (None, "") else ""
    below = bool(text) and _label_room(w, h, text)
    area = _fit(w, h, 1.3, bottom=_LABEL_H if below else 0.0)
    pin = max(3.0, min(5.0, area.h * 0.12))
    body = Box(area.x, area.y + pin, area.w, area.h - 2 * pin)
    g.rect(body.x, body.y, body.w, body.h, fill=c.card, stroke=c.ink, sw=1, rx=2, dash=_dash(ctx))
    pins = CHIP_PINS  # fixed. Never a count of CPUs
    span = body.w * 0.76
    for i in range(pins):
        px = body.x + (body.w - span) / 2 + span * (i + 0.5) / pins
        g.line(px, area.y, px, body.y, stroke=c.ink, sw=1.25, cap="butt")
        g.line(px, body.y2, px, area.y2, stroke=c.ink, sw=1.25, cap="butt")
    inside = bool(text) and not below and not gpu
    inside = inside and text_width(text, _MIN_TEXT, "mono") <= body.w - 6 and body.h >= 16
    side = min(body.h * 0.62, body.w * 0.5)
    die = Box(body.cx - side / 2, body.cy - side / 2, side, side)
    if inside:
        g.text(
            body.cx, body.cy + 4, text, size=_MIN_TEXT, fill=c.ink, family="mono", anchor="middle"
        )
    elif gpu:  # a grid of small cores: an accelerator. A fixed symbol, never a count
        n = 3
        cell = side / n
        g.rect(die.x, die.y, die.w, die.h, fill=c.faint, stroke=c.ink, sw=1)
        for i in range(1, n):
            g.line(die.x + i * cell, die.y, die.x + i * cell, die.y2, stroke=c.ink, sw=0.75)
            g.line(die.x, die.y + i * cell, die.x2, die.y + i * cell, stroke=c.ink, sw=0.75)
    else:  # one plain die, nothing to count
        g.rect(die.x, die.y, die.w, die.h, fill=c.faint, stroke=c.edge, sw=1)
    if below:
        _label(g, w, h, text, c.ink)


@register_glyph("container")
def container(g: Group, w: float, h: float, ctx: GlyphContext) -> None:
    """Container: a step inside a double-walled frame with a tag. Runs in an image.

    ``tag`` (for example ``sif``) is printed in the tag when there is room.
    """
    c = ctx.theme.colors
    tag = str(ctx.params.get("tag") or "")
    area = _fit(w, h, 1.35)
    tag_h = max(6.0, min(16.0, area.h * 0.3))
    words = bool(tag) and tag_h >= 15 and text_width(tag, _MIN_TEXT, "mono") <= area.w * 0.7
    frame = draw_shape(
        g, "frame", area, ctx.theme, fill=c.card, stroke=c.ink, sw=1.0, dash=_dash(ctx)
    )
    # the frame draws its filled tag on the top wall. A tag word widens it in place
    mark = _frame_mark(area)
    if words:
        top = mark.cy
        tw = max(mark.w, text_width(tag, _MIN_TEXT, "mono") + 10)
        g.rect(mark.x, top - 8, tw, 16.0, fill=c.ink, rx=2)
        g.text(mark.x + 5, top + 4, tag, size=_MIN_TEXT, fill=c.card, family="mono")
    # the wrapped step: a small card with one command line
    iw, ih = frame.w * 0.72, max(6.0, min(frame.h * 0.7, frame.h))
    inner = Box(frame.cx - iw / 2, frame.cy - ih / 2 + 1, iw, ih)
    g.rect(inner.x, inner.y, inner.w, inner.h, fill=c.card, stroke=c.edge, sw=1, rx=2)
    g.circle(inner.x + inner.h * 0.5, inner.cy, max(1.5, inner.h * 0.22), stroke=c.ink, sw=1)
    g.line(
        inner.x + inner.h, inner.cy, inner.x2 - inner.h * 0.5, inner.cy,
        stroke=c.muted, sw=1.5, cap="butt",
    )  # fmt: skip


@register_glyph("storage")
def storage(g: Group, w: float, h: float, ctx: GlyphContext) -> None:
    """Storage: a cylinder with one strong mark for each tier.

    ``tier``: ``scratch`` sides pinched in to a waist, like an hourglass (purged
    after a time), ``project`` one heavy band round the middle, ``home`` a filled
    roof above the lid, ``archive`` a filled base (kept for a long time). No tier:
    a plain cylinder. A dashed outline still means an unknown size, for every
    tier. ``label=True`` prints the tier word below.
    """
    c = ctx.theme.colors
    tier = str(ctx.params.get("tier") or "")
    show = bool(ctx.params.get("label")) and bool(tier) and _label_room(w, h, tier, "sans")
    area = _fit(w, h, 1.05, bottom=_LABEL_H if show else 0.0)
    roof = max(4.0, area.h * 0.18)  # room above for the home roof, kept for every tier
    cyl = Box(area.x + area.w * 0.1, area.y + roof, area.w * 0.8, area.h - roof)
    draw_tier_cylinder(
        g,
        cyl,
        tier,
        fill=c.card,
        stroke=c.ink,
        sw=1.0,
        dash=_dash(ctx),
        roof=(area.y, cyl.y + 0.5),
    )
    if show:
        _label(g, w, h, tier, c.ink, "sans")


@register_glyph("queue")
def queue(g: Group, w: float, h: float, ctx: GlyphContext) -> None:
    """Queue: jobs waiting in a line, with an entry arrow and a gate."""
    c = ctx.theme.colors
    _unknown_frame(g, w, h, ctx)
    area = _fit(w, h, 1.6, pad=_pad(ctx))
    rail_top, rail_bot = area.y + area.h * 0.18, area.y2 - area.h * 0.18
    arrow = area.w * 0.2
    left, right = area.x + arrow, area.x2 - 3
    g.line(left, rail_top, right, rail_top, stroke=c.edge, sw=1)
    g.line(left, rail_bot, right, rail_bot, stroke=c.edge, sw=1)
    g.line(
        area.x2 - 1.5, rail_top - 2, area.x2 - 1.5, rail_bot + 2, stroke=c.ink, sw=2.5, cap="butt"
    )
    n = 3  # fixed. Never a count of jobs
    gap = 3.0
    cw = (right - left - 4 - gap * (n + 1)) / n
    ch = (rail_bot - rail_top) - 6
    for i in range(n):
        x = left + gap + i * (cw + gap)
        y = rail_top + 3
        g.rect(x, y, cw, ch, fill=c.card, stroke=c.ink, sw=1, rx=1.5)
        g.line(x + 2.5, y + ch * 0.3, x + cw - 2.5, y + ch * 0.3, stroke=c.muted, sw=1.25)
    mid = (rail_top + rail_bot) / 2
    g.arrow(area.x, mid, left + gap - 1, mid, stroke=c.ink, sw=1.25, head=min(6.0, arrow * 0.6))


def _arc(
    cx: float, cy: float, r: float, a0: float, a1: float, n: int = 36
) -> list[tuple[float, float]]:
    return [
        (cx + r * math.cos(a0 + (a1 - a0) * i / n), cy + r * math.sin(a0 + (a1 - a0) * i / n))
        for i in range(n + 1)
    ]


@register_glyph("retry")
def retry(g: Group, w: float, h: float, ctx: GlyphContext) -> None:
    """Retry: a loop arrow. A failed task is submitted again.

    ``count`` is printed inside the loop when there is room.
    """
    c = ctx.theme.colors
    count = ctx.params.get("count")
    _unknown_frame(g, w, h, ctx)
    side = min(w, h) - 2 * _pad(ctx)
    r = side / 2 - 2.5
    cx, cy = w / 2, h / 2
    a0, a1 = math.radians(-60), math.radians(235)
    pts = _arc(cx, cy, r, a0, a1)
    d = "M" + " L".join(f"{x:.2f},{y:.2f}" for x, y in pts[:-3])
    g.path(d, stroke=c.ink, sw=1.75, cap="butt")
    ex, ey = pts[-1]
    angle = a1 + math.pi / 2  # tangent of a counter-clockwise turn in screen space
    g.arrow_head(ex, ey, angle, fill=c.ink, size=max(5.0, r * 0.45))
    text = f"×{count}" if count not in (None, "") else ""
    if text and text_width(text, _MIN_TEXT, "mono") <= r * 1.5:
        g.text(cx, cy + 4, text, size=_MIN_TEXT, fill=c.ink, family="mono", anchor="middle")
    else:  # a small job card in the loop
        s = r * 0.7
        draw_shape(
            g, "folder", Box(cx - s * 0.6, cy - s * 0.45, s * 1.2, s * 0.9), ctx.theme,
            fill=c.card, stroke=c.ink, sw=1.0,
        )  # fmt: skip


@register_glyph("checkpoint")
def checkpoint(g: Group, w: float, h: float, ctx: GlyphContext) -> None:
    """Checkpoint: a flag on a pole along a run. The run can resume there."""
    c = ctx.theme.colors
    _unknown_frame(g, w, h, ctx)
    area = _fit(w, h, 1.3, pad=_pad(ctx))
    base = area.y2 - 4
    g.line(area.x + 1, base, area.x2 - 1, base, stroke=c.edge, sw=1.25)
    for t in (0.0, 1.0):
        x = area.x + 1 + (area.w - 2) * t
        g.line(x, base - 3, x, base + 3, stroke=c.edge, sw=1)
    px = area.x + area.w * 0.42
    top = area.y + area.h * 0.1
    g.line(px, base, px, top, stroke=c.ink, sw=1.5, cap="butt")
    fw, fh = area.w * 0.3, area.h * 0.28
    g.polygon(
        [
            (px, top),
            (px + fw, top),
            (px + fw * 0.78, top + fh / 2),
            (px + fw, top + fh),
            (px, top + fh),
        ],
        fill=c.ink,
    )
    g.circle(px, base, 2.2, fill=c.ink)


@register_glyph("resources")
def resources(g: Group, w: float, h: float, ctx: GlyphContext) -> None:
    """Resources: cpu, mem and time marks of fixed length. Values go apart."""
    c = ctx.theme.colors
    names = ("cpu", "mem", "time")
    row = min(14.0, (h - 2) / 3)
    word = text_width("time", _MIN_TEXT, "mono")
    mark = max(8.0, min(24.0, w - word - 10))
    total = mark + 5 + word
    x0 = (w - total) / 2
    y0 = (h - row * 3) / 2
    for i, name in enumerate(names):
        mid = y0 + row * (i + 0.5)
        g.line(x0, mid, x0 + mark, mid, stroke=c.ink, sw=2.5, cap="butt")
        g.line(x0 + mark, mid - 3, x0 + mark, mid + 3, stroke=c.ink, sw=1)
        g.text(x0 + mark + 5, mid + 3.8, name, size=_MIN_TEXT, fill=c.muted, family="mono")


@register_glyph("dependency")
def dependency(g: Group, w: float, h: float, ctx: GlyphContext) -> None:
    """Dependency edges: afterok solid, afterany dashed, afternotok failed."""
    c = ctx.theme.colors
    kinds = DEPENDENCIES[:3]
    words = bool(ctx.params.get("label", True))
    word_w = max(text_width(k, _MIN_TEXT, "mono") for k in kinds) + 6
    words = words and w - word_w >= 30 and h >= 3 * 14
    length = w - 2 - (word_w if words else 0)
    row = (h - 2) / 3
    for i, kind in enumerate(kinds):
        y = 1 + row * (i + 0.5)
        dependency_edge(g, [(1.0, y), (1.0 + length, y)], ctx.theme, kind, label=False, head=6.0)
        if words:
            g.text(w - 1, y + 3.8, kind, size=_MIN_TEXT, fill=c.muted, family="mono", anchor="end")
