"""The bundled data: files, licence, coverage of the subset, no font at run time."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from importlib import resources
from pathlib import Path

import pytest

from okasa.math import MathError, metrics, parse
from okasa.math.parse import (
    BLACKBOARD_EXCEPTIONS,
    GREEK_LOWER,
    GREEK_UPPER,
    RAW,
    SCRIPT_EXCEPTIONS,
    SYMBOLS,
)

ROOT = Path(__file__).parents[3]
STIX = Path("/System/Library/Fonts/Supplemental/STIXTwoMath.otf")


def data_file(name: str) -> str:
    return resources.files("okasa.math.data").joinpath(name).read_text(encoding="utf-8")


def test_license_shipped() -> None:
    text = data_file("OFL.txt")
    assert "Copyright 2001-2021 The STIX Fonts Project Authors" in text
    assert "SIL OPEN FONT LICENSE Version 1.1" in text
    assert "Modified Version" in text


def test_outline_table_is_found_through_importlib_resources() -> None:
    folder = resources.files("okasa.math.data")
    assert folder.joinpath("okasa-math-outlines.json").is_file()
    assert folder.joinpath("OFL.txt").is_file()
    header = json.loads(data_file("okasa-math-outlines.json"))["header"]
    assert header["name"] == "okasa-math-outlines"
    assert header["derived_from"] == "STIX Two Math 2.13"
    assert header["notice"].startswith("derived from STIX Two Math 2.13, SIL Open Font License 1.1")
    assert header["license"] == "SIL Open Font License 1.1"
    assert header["copyright"].startswith("Copyright 2001-2021 The STIX Fonts Project Authors")
    assert header["count"] == 275


def test_reserved_font_name_is_not_used() -> None:
    for name in ("okasa-math-outlines.json", "OFL.txt"):
        assert "TM Math" not in data_file(name)
    assert "TM Math" not in (ROOT / "scripts/math/extract_stix.py").read_text()


def test_table_has_the_275_code_points() -> None:
    table = metrics.table()
    assert len(table.glyphs) == 275
    assert table.units_per_em == 1000
    for cp, g in table.glyphs.items():
        assert g.advance > 0 or cp in (0x2C6, 0x2DC), hex(cp)
        assert g.outline[0] == "M" and g.outline[-1] == "Z", hex(cp)
        assert g.y1 >= g.y0 and g.x1 >= g.x0


def test_math_constants_are_those_of_the_font() -> None:
    c = metrics.table().constants
    assert c["ScriptPercentScaleDown"] == 0.70
    assert c["SuperscriptShiftUp"] == 0.360 and c["SubscriptShiftDown"] == 0.210
    assert c["SubSuperscriptGapMin"] == 0.150 and c["SpaceAfterScript"] == 0.040
    assert c["SuperscriptBottomMin"] == 0.120 and c["SubscriptTopMax"] == 0.368
    assert c["SuperscriptBaselineDropMax"] == 0.230 and c["SubscriptBaselineDropMin"] == 0.160


def test_unknown_code_point_is_an_error() -> None:
    with pytest.raises(MathError, match="U\\+0020"):
        metrics.glyph(0x20)  # the space is not drawn


def test_every_code_point_the_parser_can_emit_is_in_the_table() -> None:
    cps = {cp for cp, _ in SYMBOLS.values()}
    cps |= set(GREEK_LOWER.values()) | set(GREEK_UPPER.values())
    cps |= {cp for cp, _ in RAW.values()}
    cps |= set(BLACKBOARD_EXCEPTIONS.values()) | set(SCRIPT_EXCEPTIONS.values())
    cps |= set(range(0x1D538, 0x1D551)) & set(metrics.table().glyphs)
    cps |= {0x2C6, 0x2DC, 0x2032}
    cps |= {ord(c) for c in "0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"}
    cps |= {0x1D44E + i for i in range(26)} - {0x1D455}
    cps |= {0x1D434 + i for i in range(26)} | {0x210E}
    missing = sorted(hex(cp) for cp in cps if cp not in metrics.table().glyphs)
    assert missing == []
    for letter in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
        parse(rf"\mathbb{{{letter}}}\mathcal{{{letter}}}\mathrm{{{letter}}}")
        for node in parse(rf"\mathbb{{{letter}}}\mathcal{{{letter}}}").children:
            assert node.cp in metrics.table().glyphs


def test_no_fonttools_at_runtime() -> None:
    code = (
        "import sys\n"
        "import okasa.math\n"
        "from okasa.math import formula\n"
        "formula(r'\\sum_r W_{r,a}', size=14).items(0, 0, fill='#000')\n"
        "assert not any(m.split('.')[0] == 'fontTools' for m in sys.modules)\n"
    )
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    for source in (ROOT / "src/okasa/math").glob("*.py"):
        assert "fontTools" not in source.read_text(), source.name


def test_fonttools_is_a_development_dependency_only() -> None:
    text = (ROOT / "pyproject.toml").read_text()
    runtime = text.split("dependencies = [", 1)[1].split("]", 1)[0]
    assert "fonttools" not in runtime.lower()


@pytest.mark.skipif(
    not STIX.exists() or importlib.util.find_spec("fontTools") is None,
    reason="needs STIX Two Math and fontTools",
)
def test_extraction_is_deterministic_and_matches_the_shipped_table() -> None:
    sys.path.insert(0, str(ROOT / "scripts" / "math"))
    try:
        import extract_stix
    finally:
        sys.path.pop(0)
    first = extract_stix.build(STIX)
    second = extract_stix.build(STIX)
    text = json.dumps(first, sort_keys=True, separators=(",", ":"), ensure_ascii=True) + "\n"
    assert (
        text == json.dumps(second, sort_keys=True, separators=(",", ":"), ensure_ascii=True) + "\n"
    )
    assert text == data_file("okasa-math-outlines.json")
    assert len(extract_stix.subset()) == 275
