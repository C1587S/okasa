"""Mathematical notation for figures: parse, typeset, draw.
This package is internal.

Three plain steps. :func:`parse` reads the TeX-like subset of the math style into
a tree. :func:`typeset` measures it from bundled font metrics. :func:`to_items`
draws the box as scene items, with outlines from the bundled table. Nothing here
opens a font or imports a font library. The glyph data is a subset of STIX Two
Math under the SIL Open Font License 1.1 (``data/OFL.txt``).
"""

from okasa.math.draw import DEFAULT_MODE, Formula, formula, to_items
from okasa.math.errors import MathError
from okasa.math.parse import MathNode, parse
from okasa.math.typeset import MathBox, PlacedGlyph, Rule, typeset

__all__ = [
    "DEFAULT_MODE",
    "Formula",
    "MathBox",
    "MathError",
    "MathNode",
    "PlacedGlyph",
    "Rule",
    "formula",
    "parse",
    "to_items",
    "typeset",
]
