"""Draw a measured formula as scene items, and set a formula from a string in one call.

The ``paths`` mode writes one :class:`~okasa.scene.primitives.Outline` per
glyph: the code point of a bundled outline, its origin and its scale. The SVG
backend stores each outline once per figure and places it with ``<use>``, so the
SVG needs no font. The ``text`` mode is behind the same interface and ships no
data in v0.3.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

from okasa.math import metrics
from okasa.math.errors import MathError
from okasa.math.parse import parse
from okasa.math.typeset import MathBox, typeset
from okasa.scene.primitives import Group, Item, Outline, Rect, Style, Text
from okasa.scene.text import text_width

__all__ = ["DEFAULT_MODE", "Formula", "formula", "to_items"]

Mode = Literal["paths", "text"]
MODES = ("paths", "text")
DEFAULT_MODE: Mode = "paths"
UNDERLINE_DROP = 0.16  # em below the baseline of the tracked letter
UNDERLINE_SHARE = 0.92  # of the advance
UNDERLINE_INSET = 0.04  # em
UNDERLINE_PX = 1.0
UNDERLINE_GAP = 1.5  # px between the two rules of track 2
FALLBACK_ASCENT = 0.78  # em
FALLBACK_DESCENT = 0.22  # em


def to_items(
    box: MathBox,
    x: float,
    y: float,
    *,
    fill: str,
    mode: Mode = DEFAULT_MODE,
    underline: Mapping[str, str] | None = None,
    all_letters: bool = False,
    tracked_fill: str | None = None,
    lines: int = 1,
) -> list[Item]:
    """Draw a box at a baseline point.

    Parameters
    ----------
    box
        The result of :func:`okasa.math.typeset`.
    x, y
        The left end of the baseline.
    fill
        Paint of the glyphs. The caller passes a token colour or ``currentColor``.
    mode
        ``paths`` (default). ``text`` is not implemented in v0.3.
    underline
        Maps the tag of a tracked index letter to the colour of its underline.
    all_letters
        Underline tracked letters at every level. By default only script letters,
        because in a signature every letter is an index.
    tracked_fill
        Paint of a tracked glyph when it differs from ``fill``.
    lines
        Number of underlines, 1 for track 1 and 2 for track 2.

    Returns
    -------
    list
        One group with the source as its ``title``. Its children are one ``Outline``
        per glyph, a ``Rect`` per rule and a ``Rect`` per underline.
    """
    if mode not in MODES:
        raise ValueError(f"unknown mode {mode!r}. Valid: {', '.join(MODES)}")
    if mode == "text":
        raise NotImplementedError(
            "math mode 'text' is not implemented in v0.3. Use mode='paths', which needs no font"
        )
    children: list[Item] = []
    marks: list[Item] = []
    for g in box.glyphs:
        hit = bool(underline and g.tag in underline and (g.script or all_letters))
        paint = tracked_fill if hit and tracked_fill else fill
        k = g.size / metrics.table().units_per_em
        children.append(Outline(g.cp, x + g.x, y + g.y, k, Style(fill=paint)))
        if hit and underline:
            adv = metrics.glyph(g.cp).advance * g.size
            top = y + g.y + UNDERLINE_DROP * g.size
            for j in range(2 if lines == 2 else 1):
                marks.append(
                    Rect(
                        x + g.x + UNDERLINE_INSET * g.size,
                        top + j * (UNDERLINE_PX + UNDERLINE_GAP),
                        adv * UNDERLINE_SHARE,
                        UNDERLINE_PX,
                        0.0,
                        Style(fill=underline[g.tag]),
                    )
                )
    for r in box.rules:
        children.append(Rect(x + r.x, y + r.y, r.w, r.thickness, 0.0, Style(fill=fill)))
    children.extend(marks)
    return [Group(role="math", title=box.source or None, children=children)]


@dataclass(frozen=True)
class Formula:
    """A formula set from a string, ready to measure and to draw.

    Attributes
    ----------
    source
        The notation text.
    size
        Base size in px.
    width, ascent, descent
        Measured size in px. For a fallback they are estimates of the mono text.
    box
        The typeset box, or ``None`` when the text was not valid notation.
    warning
        Empty when the formula parsed. Else the text of the warning for the model.
    """

    source: str
    size: float
    width: float
    ascent: float
    descent: float
    box: MathBox | None
    warning: str = ""

    def items(
        self,
        x: float,
        y: float,
        *,
        fill: str,
        mode: Mode = DEFAULT_MODE,
        underline: Mapping[str, str] | None = None,
        all_letters: bool = False,
        tracked_fill: str | None = None,
        lines: int = 1,
    ) -> list[Item]:
        """Draw at the baseline point ``(x, y)``. A fallback is one mono ``Text``."""
        if self.box is None:
            return [Text(x, y, self.source, size=self.size, fill=fill, family="mono")]
        return to_items(
            self.box,
            x,
            y,
            fill=fill,
            mode=mode,
            underline=underline,
            all_letters=all_letters,
            tracked_fill=tracked_fill,
            lines=lines,
        )


def formula(
    source: str,
    *,
    size: float,
    style: str = "text",
    strict: bool = False,
    node: str = "",
    field: str = "",
) -> Formula:
    """Parse and typeset a formula given as a string.

    A figure never fails on a formula. When the text is not valid notation, the
    result draws the source in the ``mono`` family and carries a warning. In
    strict mode the :class:`MathError` is raised instead.

    Parameters
    ----------
    source
        Notation text.
    size
        Base size in px.
    style
        ``text`` or ``script``, see :func:`okasa.math.typeset`.
    strict
        Raise on bad notation.
    node, field
        The node id and the field that hold the text. They are named in the
        warning and in the strict error.
    """
    try:
        box = typeset(parse(source), size=size, style=style)
    except MathError as err:
        if strict:
            raise (err.in_field(node, field) if node else err) from None
        where = f"node {node!r}, field {field!r}: " if node else ""
        warning = (
            f"{where}notation {source!r} is not valid: {err.message} at position {err.position}"
        )
        width = text_width(source, size, "mono")
        return Formula(
            source, size, width, FALLBACK_ASCENT * size, FALLBACK_DESCENT * size, None, warning
        )
    return Formula(source, size, box.width, box.ascent, box.descent, box)
