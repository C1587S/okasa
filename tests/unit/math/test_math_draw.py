"""Drawing boxes as scene items, the string helper and the golden sheet."""

from __future__ import annotations

import re
from pathlib import Path as FsPath

import pytest

from okasa.backends.svg import to_svg
from okasa.math import DEFAULT_MODE, MathError, formula, parse, to_items, typeset
from okasa.scene import Group, Scene
from okasa.scene.primitives import Outline, Rect, Text
from okasa.testing import check_svg
from okasa.themes import load_theme
from tests.unit.math.sheet import FORMULAS, sheet_svg

GOLDEN = FsPath(__file__).parent / "golden" / "compare_sheet.svg"
SOURCE = r"y_{a,t} = \sum_r W_{r,a}\, \bar{x}_{r,t}"


def items(fill: str = "#1F2D3D", **kw: object) -> list:  # type: ignore[type-arg]
    return to_items(typeset(parse(SOURCE), size=14.0), 40.0, 60.0, fill=fill, **kw)  # type: ignore[arg-type]


def group() -> Group:
    (found,) = items()
    assert isinstance(found, Group)
    return found


def test_default_mode_is_paths() -> None:
    assert DEFAULT_MODE == "paths"


def test_paths_mode_has_no_text() -> None:
    kids = group().children
    assert kids and not any(isinstance(k, Text) for k in kids)
    assert all(isinstance(k, (Outline, Rect)) for k in kids)
    box = typeset(parse(SOURCE), size=14.0)
    assert sum(isinstance(k, Outline) for k in kids) == len(box.glyphs)
    assert [k.cp for k in kids if isinstance(k, Outline)] == [g.cp for g in box.glyphs]
    assert sum(isinstance(k, Rect) for k in kids) == len(box.rules) == 1


def test_formula_group_title() -> None:
    g = group()
    assert g.title == SOURCE
    assert g.role == "math"
    svg = to_svg(scene_of(items()))
    assert f"<title>{SOURCE}</title>" in svg


def test_colour_comes_from_the_caller() -> None:
    for colour in ("#1F2D3D", "currentColor", "#E8EDF2"):
        g = to_items(typeset(parse(SOURCE), size=14.0), 0, 0, fill=colour)[0]
        assert isinstance(g, Group)
        fills = [k.style.fill for k in g.children if isinstance(k, (Outline, Rect))]
        assert len(fills) == len(g.children) and set(fills) == {colour}
    source = (FsPath(__file__).parents[3] / "src/okasa/math/draw.py").read_text()
    assert not re.search(r"#[0-9A-Fa-f]{3,6}\b", source)


def test_paths_are_placed_and_rounded() -> None:
    first = group().children[0]
    assert isinstance(first, Outline)
    box = typeset(parse(SOURCE), size=14.0)
    glyph = box.glyphs[0]
    assert (first.x, first.y) == (40.0 + glyph.x, 60.0 + glyph.y)
    assert first.scale == glyph.size / 1000
    assert 38 < first.bbox().x < 60 and 40 < first.bbox().y < 70  # near (40, 60)
    path = first.to_path()
    numbers = re.findall(r"-?\d+(?:\.\d+)?", path.d)
    assert all(len(n.split(".")[1]) <= 2 for n in numbers if "." in n)
    assert "e" not in path.d.lower().replace("m", "")
    assert set(re.findall(r"[A-Za-z]", path.d)) <= set("MLQCZ")
    assert set(re.findall(r"[A-Za-z]", first.outline())) <= set("MLQCZ")
    assert path.style == first.style


def test_position_moves_the_paths() -> None:
    box = typeset(parse("x"), size=16.0)
    a = to_items(box, 0, 0, fill="#000")[0]
    b = to_items(box, 10, 20, fill="#000")[0]
    assert isinstance(a, Group) and isinstance(b, Group)
    pa, pb = a.children[0], b.children[0]
    assert isinstance(pa, Outline) and isinstance(pb, Outline)
    assert pb.bbox().x == pytest.approx(pa.bbox().x + 10, abs=0.02)
    assert pb.bbox().y == pytest.approx(pa.bbox().y + 20, abs=0.02)


def test_modes() -> None:
    box = typeset(parse("x"), size=16.0)
    with pytest.raises(NotImplementedError, match="text"):
        to_items(box, 0, 0, fill="#000", mode="text")
    with pytest.raises(ValueError, match="paths, text"):
        to_items(box, 0, 0, fill="#000", mode="svg")  # type: ignore[arg-type]


def test_modes_same_box() -> None:
    # Both modes read one box. The mode only changes the drawing, so a measurement
    # never depends on it. The text mode is not implemented in v0.3.
    box = typeset(parse(SOURCE), size=14.0)
    assert formula(SOURCE, size=14.0).box == box
    with pytest.raises(NotImplementedError):
        formula(SOURCE, size=14.0).items(0, 0, fill="#000", mode="text")


def test_tracked_letters_are_underlined() -> None:
    box = typeset(parse(r"W_{r,a}\,x"), size=14.0)
    track = {"a": "#7B3FF2"}
    g = to_items(box, 0, 0, fill="#111", underline=track, tracked_fill="#222")[0]
    assert isinstance(g, Group)
    marks = [k for k in g.children if isinstance(k, Rect)]
    assert len(marks) == 1 and marks[0].style.fill == "#7B3FF2" and marks[0].h == 1.0
    assert [k.style.fill for k in g.children if isinstance(k, Outline)].count("#222") == 1
    two = to_items(box, 0, 0, fill="#111", underline=track, lines=2)[0]
    assert isinstance(two, Group)
    pair = [k for k in two.children if isinstance(k, Rect)]
    assert len(pair) == 2 and pair[1].y - pair[0].y == pytest.approx(2.5)
    # a letter on the baseline is tracked only in a signature
    base = typeset(parse("a"), size=14.0)
    assert not [
        k
        for k in to_items(base, 0, 0, fill="#111", underline=track)[0].children  # type: ignore[attr-defined]
        if isinstance(k, Rect)
    ]
    sig = to_items(base, 0, 0, fill="#111", underline=track, all_letters=True)[0]
    assert len([k for k in sig.children if isinstance(k, Rect)]) == 1  # type: ignore[attr-defined]


def test_error_fallback() -> None:
    f = formula(r"\frac{a}{b}", size=12.0, node="W", field="symbol")
    assert f.box is None
    assert "'W'" in f.warning and "'symbol'" in f.warning and r"\frac" in f.warning
    assert f.width > 0 and f.ascent > 0 and f.descent > 0
    (text,) = f.items(5, 9, fill="#444")
    assert isinstance(text, Text)
    assert text.family == "mono" and text.text == r"\frac{a}{b}" and (text.x, text.y) == (5, 9)
    assert text.size == 12.0 and text.fill == "#444"


def test_error_fallback_without_a_node() -> None:
    f = formula("a $ b", size=12.0)
    assert f.box is None and "position 2" in f.warning


def test_strict_mode_raises() -> None:
    with pytest.raises(MathError) as info:
        formula(r"\text{x}", size=12.0, strict=True, node="W", field="symbol")
    assert "'W'" in str(info.value) and info.value.command == "text"
    with pytest.raises(MathError):
        formula(r"\text{x}", size=12.0, strict=True)


def test_valid_formula_measures_like_the_box() -> None:
    f = formula(SOURCE, size=14.0)
    box = typeset(parse(SOURCE), size=14.0)
    assert f.warning == "" and f.box == box
    assert (f.width, f.ascent, f.descent) == (box.width, box.ascent, box.descent)
    assert f.items(1, 2, fill="#000") == to_items(box, 1, 2, fill="#000")


def scene_of(children: list) -> Scene:  # type: ignore[type-arg]
    scene = Scene(theme=load_theme("light"), width=200, height=100, title="t", desc="d")
    scene.children.extend(children)
    return scene


def test_svg_is_valid_deterministic_and_has_no_text_element() -> None:
    first = to_svg(scene_of(items()))
    assert first == to_svg(scene_of(items()))
    root = check_svg(first)
    ns = "{http://www.w3.org/2000/svg}"
    assert not root.findall(f".//{ns}text")
    box = typeset(parse(SOURCE), size=14.0)
    assert len(root.findall(f".//{ns}use")) == len(box.glyphs) > 10
    stored = root.findall(f"{ns}defs/{ns}path")
    assert len(stored) == len({g.cp for g in box.glyphs}) < len(box.glyphs)  # each outline once


def test_golden_sheet() -> None:
    text = sheet_svg()
    assert text == sheet_svg()
    assert GOLDEN.read_text(encoding="utf-8") == text
    check_svg(text)
    assert len(FORMULAS) == 7


def test_sheet_size_is_reported() -> None:
    # Each outline once in <defs>, one <use> per glyph. It was 57.6 KB with one path per
    # glyph. Kept as a ceiling so growth is noticed.
    assert len(sheet_svg().encode()) < 30_000
