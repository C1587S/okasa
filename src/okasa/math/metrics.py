"""The bundled glyph table: advances, ink boxes, italic corrections and outlines.

The table is ``data/okasa-math-outlines.json``. It is a subset of STIX Two Math
in another format (SIL Open Font License 1.1, see ``data/OFL.txt``). Nothing here
opens a font file, and nothing imports a font library.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import lru_cache
from importlib import resources

from okasa.math.errors import MathError

DATA_PACKAGE = "okasa.math.data"
TABLE_NAME = "okasa-math-outlines.json"
LICENSE_NAME = "OFL.txt"

_TOKEN = re.compile(r"[MLQCZ]|-?\d+(?:\.\d+)?")


@dataclass(frozen=True)
class GlyphMetrics:
    """Metrics and outline of one code point, in em for widths and boxes.

    Attributes
    ----------
    advance, italic
        Advance width and italic correction.
    x0, y0, x1, y1
        Ink box with y up. ``y1`` is the height above the baseline, ``-y0`` the depth.
    outline
        Path tokens in font units with y down: command letters and numbers.
    """

    advance: float
    italic: float
    x0: float
    y0: float
    x1: float
    y1: float
    outline: tuple[str, ...]


@dataclass(frozen=True)
class Table:
    """The whole table with its constants in em."""

    header: dict[str, object]
    constants: dict[str, float]
    glyphs: dict[int, GlyphMetrics]
    units_per_em: float


def read_text(name: str) -> str:
    """Return a data file of the package as text."""
    return resources.files(DATA_PACKAGE).joinpath(name).read_text(encoding="utf-8")


@lru_cache(maxsize=1)
def table() -> Table:
    """Load the outline table once."""
    raw = json.loads(read_text(TABLE_NAME))
    upm = float(raw["header"]["units_per_em"])
    glyphs: dict[int, GlyphMetrics] = {}
    for key, row in raw["glyphs"].items():
        x0, y0, x1, y1 = (v / upm for v in row["box"])
        glyphs[int(key, 16)] = GlyphMetrics(
            advance=row["adv"] / upm,
            italic=row["ital"] / upm,
            x0=x0,
            y0=y0,
            x1=x1,
            y1=y1,
            outline=tuple(_TOKEN.findall(row["d"])),
        )
    constants = {k: v / upm for k, v in raw["constants"].items()}
    # a percentage, not a length
    constants["ScriptPercentScaleDown"] = raw["constants"]["ScriptPercentScaleDown"] / 100.0
    return Table(raw["header"], constants, glyphs, upm)


def glyph(cp: int) -> GlyphMetrics:
    """Return the metrics of a code point of the subset."""
    found = table().glyphs.get(cp)
    if found is None:
        raise MathError(f"code point U+{cp:04X} is not in the glyph subset", 0)
    return found


def constant(name: str) -> float:
    """Return a constant of the font's MATH table in em."""
    return table().constants[name]
