"""Extract the glyph subset of STIX Two Math into one data file.

Development tool. It needs fontTools, which is a development dependency and
never a runtime one. Run it again only when the subset or the font changes.

    python scripts/math/extract_stix.py /System/Library/Fonts/Supplemental/STIXTwoMath.otf

It writes ``src/okasa/math/data/okasa-math-outlines.json``. For each code point
of the subset the file holds the advance, the ink box, the italic correction
and the outline. It also holds the constants of the font's MATH table that the
typesetter needs. Equal input gives equal bytes.

The result is a Modified Version of the Font Software under the SIL Open Font
License 1.1. Pass ``--ofl PATH`` to copy the licence text next to the data.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import unicodedata
from pathlib import Path

from fontTools.pens.basePen import BasePen
from fontTools.pens.boundsPen import BoundsPen
from fontTools.ttLib import TTFont

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "src" / "okasa" / "math" / "data"
OUT = DATA / "okasa-math-outlines.json"
COPYRIGHT = (
    "Copyright 2001-2021 The STIX Fonts Project Authors (https://github.com/stipub/stixfonts)"
)
FORMAT = 1


def _assigned(cp: int) -> bool:
    return unicodedata.category(chr(cp)) != "Cn"


# Letterlike code points that stand in for gaps of the double-struck and script blocks.
LETTERLIKE = [
    0x210E, 0x2102, 0x210B, 0x210D, 0x2110, 0x2112, 0x2115, 0x2119,
    0x211A, 0x211B, 0x211D, 0x2124, 0x212C, 0x2130, 0x2131, 0x2133,
]  # fmt: skip
BASIC_LATIN = [
    0x21, 0x27, 0x28, 0x29, 0x2B, 0x2C, 0x2E, 0x2F,
    *range(0x30, 0x40), *range(0x41, 0x5B), 0x5B, 0x5D, *range(0x61, 0x7B), 0x7B, 0x7C, 0x7D,
]  # fmt: skip
GREEK_CAPITALS = [0x393, 0x394, 0x398, 0x39B, 0x39E, 0x3A0, 0x3A3, 0x3A5, 0x3A6, 0x3A8, 0x3A9]
OPERATORS = [
    0x2200, 0x2202, 0x2203, 0x2205, 0x2207, 0x2208, 0x2209, 0x220F, 0x2211, 0x2212,
    0x2216, 0x2218, 0x221D, 0x221E, 0x2223, 0x2229, 0x222A, 0x222B, 0x223C, 0x2248,
    0x2260, 0x2261, 0x2264, 0x2265, 0x2282, 0x2286, 0x2295, 0x2297, 0x22C5, 0x22C8,
    0x22EF,
]  # fmt: skip

SUBSET_BLOCKS: dict[str, list[int]] = {
    "basic latin": BASIC_LATIN,
    "latin-1": [0xB1, 0xB7, 0xD7],
    "modifier letters": [0x2C6, 0x2DC],
    "greek capitals": GREEK_CAPITALS,
    "punctuation": [0x2016, 0x2026, 0x2032],
    "letterlike": LETTERLIKE,
    "arrows": [0x2190, 0x2192, 0x2194, 0x21A6, 0x21D2],
    "operators": OPERATORS,
    "delimiters": [0x2308, 0x2309, 0x230A, 0x230B, 0x27E8, 0x27E9],
    "math italic": [*range(0x1D434, 0x1D455), *range(0x1D456, 0x1D468)],
    "math italic greek": [*range(0x1D6FC, 0x1D715), 0x1D716, 0x1D717, 0x1D719, 0x1D71A],
    "script capitals": [c for c in range(0x1D49C, 0x1D4B6) if _assigned(c)],
    "double-struck capitals": [c for c in range(0x1D538, 0x1D551) if _assigned(c)],
}

# Constants of the MATH table that the typesetter reads, in font units.
CONSTANTS = [
    "ScriptPercentScaleDown",
    "AxisHeight",
    "AccentBaseHeight",
    "SubscriptShiftDown",
    "SubscriptTopMax",
    "SubscriptBaselineDropMin",
    "SuperscriptShiftUp",
    "SuperscriptBottomMin",
    "SuperscriptBaselineDropMax",
    "SubSuperscriptGapMin",
    "SpaceAfterScript",
]


class OutlinePen(BasePen):  # type: ignore[misc]
    """Record an outline as absolute M, L, Q, C and Z commands with y pointing down."""

    def __init__(self, glyph_set: object) -> None:
        super().__init__(glyph_set)
        self.parts: list[str] = []

    @staticmethod
    def _n(value: float) -> str:
        v = round(-value if value == 0 else value, 1)
        return str(int(v)) if v == int(v) else f"{v:.1f}"

    def _pt(self, point: tuple[float, float]) -> str:
        return f"{self._n(point[0])} {self._n(-point[1])}"

    def _moveTo(self, pt: tuple[float, float]) -> None:
        self.parts.append("M" + self._pt(pt))

    def _lineTo(self, pt: tuple[float, float]) -> None:
        self.parts.append("L" + self._pt(pt))

    def _curveToOne(
        self, p1: tuple[float, float], p2: tuple[float, float], p3: tuple[float, float]
    ) -> None:
        self.parts.append("C" + " ".join(self._pt(p) for p in (p1, p2, p3)))

    def _qCurveToOne(self, p1: tuple[float, float], p2: tuple[float, float]) -> None:
        self.parts.append("Q" + " ".join(self._pt(p) for p in (p1, p2)))

    def _closePath(self) -> None:
        self.parts.append("Z")

    def _endPath(self) -> None:
        pass


def subset() -> list[int]:
    """Return the sorted code points of the subset."""
    cps = {cp for block in SUBSET_BLOCKS.values() for cp in block}
    return sorted(cps)


def build(font_path: Path) -> dict[str, object]:
    """Read the font and return the data file as a dictionary."""
    font = TTFont(str(font_path))
    cmap = font.getBestCmap()
    glyph_set = font.getGlyphSet()
    hmtx = font["hmtx"]
    info = font["MATH"].table.MathGlyphInfo.MathItalicsCorrectionInfo
    italics = {
        g: v.Value for g, v in zip(info.Coverage.glyphs, info.ItalicsCorrection, strict=True)
    }
    version = str(font["name"].getName(5, 3, 1, 0x409)).replace("Version ", "").split(" ")[0]
    glyphs: dict[str, object] = {}
    for cp in subset():
        name = cmap.get(cp)
        if name is None:
            raise SystemExit(f"STIX Two Math has no glyph for U+{cp:04X}")
        bounds = BoundsPen(glyph_set)
        glyph_set[name].draw(bounds)
        box = bounds.bounds or (0, 0, 0, 0)
        pen = OutlinePen(glyph_set)
        glyph_set[name].draw(pen)
        glyphs[f"{cp:X}"] = {
            "adv": hmtx[name][0],
            "box": [round(v) for v in box],
            "ital": italics.get(name, 0),
            "d": "".join(pen.parts),
        }
    table = font["MATH"].table.MathConstants
    constants = {
        key: getattr(getattr(table, key), "Value", getattr(table, key)) for key in CONSTANTS
    }
    return {
        "header": {
            "name": "okasa-math-outlines",
            "format": FORMAT,
            "derived_from": f"STIX Two Math {version}",
            "license": "SIL Open Font License 1.1",
            "copyright": COPYRIGHT,
            "notice": (
                f"derived from STIX Two Math {version}, SIL Open Font License 1.1. "
                "A subset in another format, so a Modified Version. See OFL.txt."
            ),
            "units_per_em": font["head"].unitsPerEm,
            "units": "font units. adv and ital are widths. box is [xMin, yMin, xMax, yMax] "
            "with y up. d is path data with y down, absolute M L Q C Z only.",
            "count": len(glyphs),
        },
        "constants": constants,
        "glyphs": glyphs,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("font", type=Path, help="path of STIXTwoMath.otf")
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument("--ofl", type=Path, help="licence text to copy next to the data")
    args = parser.parse_args(argv)
    data = build(args.font)
    text = json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=True) + "\n"
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(text, encoding="utf-8")
    if args.ofl:
        shutil.copyfile(args.ofl, args.out.parent / "OFL.txt")
    count = data["header"]["count"]  # type: ignore[index]
    print(f"{args.out}: {count} glyphs, {len(text.encode())} bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
