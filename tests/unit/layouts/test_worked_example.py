"""The worked-example layout."""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pytest
import yaml

import okasa as dt
from okasa.backends.svg import to_svg
from okasa.layouts import available_layouts, get_layout, layouts_for
from okasa.scene.primitives import Group, Rect, Scene, Text
from okasa.spec.worked import worked_from_dict
from okasa.testing import check_scene, check_svg, text_overlaps
from okasa.themes import load_theme
from okasa.worked import WorkedError
from okasa.worked.shade import hex_to_lab

ROOT = Path(__file__).resolve().parents[3]
REGION = ROOT / "examples" / "worked_regionalization" / "worked.yaml"
QUANT = ROOT / "examples" / "worked_quantiles" / "worked.yaml"
FIXTURES = ROOT / "tests" / "fixtures" / "worked"
EXAMPLES = {
    "regionalization": REGION,
    "quantiles": QUANT,
    "weighted_mean": FIXTURES / "weighted_mean.yaml",
    "ensemble": FIXTURES / "ensemble_order.yaml",
}
THEMES = ["paper", "print", "dark", "math"]
CASES = [
    (name, theme, detail, width)
    for name in EXAMPLES
    for theme in THEMES
    for detail in ("full", "minimal")
    for width in (None, 700)
]
IDS = [f"{n}-{t}-{d}-{w or 'natural'}" for n, t, d, w in CASES]


def example(name: str) -> dt.WorkedExample:
    ex = dt.load(EXAMPLES[name])
    assert isinstance(ex, dt.WorkedExample)
    return ex


def raw(path: Path) -> dict[str, Any]:
    data: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8"))
    return copy.deepcopy(data)


def texts(scene: Scene) -> list[str]:
    return [t.plain for t, _ in scene.texts()]


def groups(scene: Scene, role: str) -> list[Group]:
    return [i for i, _, _ in scene.walk() if isinstance(i, Group) and i.role == role]


def fills(scene: Scene) -> list[str]:
    """Fill of every cell, in drawing order."""
    out = []
    for cell in groups(scene, "cell"):
        rect = next(i for i in cell.children if isinstance(i, Rect))
        assert rect.style.fill is not None
        out.append(rect.style.fill)
    return out


# ------------------------------------------------------------------ registry


def test_the_layout_is_registered_for_its_own_kind_only() -> None:
    cls = get_layout("worked-example")
    assert "worked-example" in available_layouts()
    assert cls.supports == {"worked-example"} and cls.draws_nodes is False
    assert layouts_for("worked-example") == ["worked-example"]
    assert "worked-example" not in layouts_for("flow")
    assert "worked-example" not in layouts_for("variants")
    flow = dt.load(ROOT / "examples" / "quickstart" / "spec.yaml")
    with pytest.raises(ValueError, match="does not draw a flow"):
        flow.scene(layout="worked-example")


def test_a_flow_layout_does_not_draw_a_worked_example() -> None:
    with pytest.raises(ValueError, match="does not draw a worked example"):
        example("regionalization").scene(layout="lanes")


# ------------------------------------------------------------------ every case


@pytest.mark.parametrize(("name", "theme", "detail", "width"), CASES, ids=IDS)
def test_badge_and_footer_are_always_there(name: str, theme: str, detail: str, width: Any) -> None:
    scene = example(name).scene(theme=theme, detail=detail, width=width)
    check_scene(scene)
    svg = to_svg(scene)
    check_svg(svg)
    words = texts(scene)
    assert "ILLUSTRATIVE · toy values" in words
    footer = [t for g in groups(scene, "footer") for t in g.children if isinstance(t, Text)]
    assert footer[0].plain == "Illustrative values."  # exact, checked numbers: not schematic
    assert "okasa checked" in " ".join(words)
    if width:
        assert scene.width <= width
    assert text_overlaps(scene) == []


@pytest.mark.parametrize("name", EXAMPLES)
def test_the_scene_is_deterministic(name: str) -> None:
    assert to_svg(example(name).scene()) == to_svg(example(name).scene())


# ------------------------------------------------------------------ outlines


def outlines(scene: Scene) -> dict[str, list[tuple[float, float]]]:
    """Stroke width and inset of every outline, by kind. Outline groups hold one rect each."""
    found: dict[str, list[tuple[float, float]]] = {"highlight": [], "feeds": []}
    for g in groups(scene, "outline"):
        rect = next(i for i in g.children if isinstance(i, Rect))
        assert g.data is not None
        found[g.data["outline"]].append((rect.style.stroke_width, 0.0))
        assert rect.style.stroke == scene.theme.colors.ink
    return found


@pytest.mark.parametrize(("name", "feeds"), [("regionalization", 6), ("quantiles", 1)])
@pytest.mark.parametrize("detail", ["full", "minimal"])
def test_the_highlight_is_bold_and_exactly_its_sources_are_thin(
    name: str, feeds: int, detail: str
) -> None:
    """2.5 px against 1 px: the cell explained is the one bold outline of the figure."""
    found = outlines(example(name).scene(detail=detail))
    assert [w for w, _ in found["highlight"]] == [2.5]
    assert [w for w, _ in found["feeds"]] == [1.0] * feeds


def test_a_weight_of_zero_does_not_feed_and_the_outlined_cells_are_the_terms() -> None:
    scene = example("regionalization").scene()
    titles = sorted(g.title or "" for g in groups(scene, "outline"))
    assert titles == [
        "W[s1, a1] feeds the cell",
        "W[s2, a1] feeds the cell",
        "W[s4, a1] feeds the cell",
        "X[s1, 2020] feeds the cell",
        "X[s2, 2020] feeds the cell",
        "X[s4, 2020] feeds the cell",
        "Y[a1, 2020], the cell explained",
    ]  # s3 gives a1 nothing (W = 0), so it is not outlined


def test_a_quantile_outlines_the_member_it_picks_and_stops() -> None:
    """The median of the totals depends on every total: the row behind m3 is not outlined."""
    scene = example("quantiles").scene()
    titles = [g.title or "" for g in groups(scene, "outline")]
    assert sorted(titles) == ["Qs, the cell explained", "S[m3] feeds the cell"]
    words = texts(scene)
    assert "Bold outline: the cell explained. Thin dark outline: the cells it comes from." in words


def test_the_note_and_the_arithmetic_name_the_highlighted_cell() -> None:
    words = texts(example("regionalization").scene())
    assert "Target a1 takes half of s1, all of s2 and a quarter of s4." in words
    quant = " ".join(texts(example("quantiles").scene()))
    assert "Q over m of S = 10: sorted 3, 10, 11, the middle value, member m3." in quant
    assert "checked: the two orders differ, 10 ≠ 4" in quant
    assert "checked: the two orders agree, 8 = 8" in quant


# ------------------------------------------------------------------ shade


def luma(color: str) -> str:
    r, g, b = (int(color[i : i + 2], 16) for i in (1, 3, 5))
    y = round(0.2126 * r + 0.7152 * g + 0.0722 * b)
    return f"#{y:02X}{y:02X}{y:02X}"


def contrast(a: str, b: str) -> float:
    def lum(color: str) -> float:
        lin = [
            c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
            for c in (int(color[i : i + 2], 16) / 255 for i in (1, 3, 5))
        ]
        return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]

    hi, lo = sorted((lum(a), lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


@pytest.mark.parametrize("theme", THEMES)
@pytest.mark.parametrize("name", EXAMPLES)
def test_ink_keeps_4_5_to_1_on_every_cell_in_colour_and_in_grey(name: str, theme: str) -> None:
    scene = example(name).scene(theme=theme)
    ink = scene.theme.colors.ink
    for fill in set(fills(scene)):
        assert contrast(ink, fill) >= 4.5, (fill, contrast(ink, fill))
        assert contrast(luma(ink), luma(fill)) >= 4.5


@pytest.mark.parametrize("theme", THEMES)
@pytest.mark.parametrize("name", EXAMPLES)
def test_every_cell_fill_lies_on_the_line_from_low_to_high_in_lab(name: str, theme: str) -> None:
    """No hue: the shade is the straight line in CIELAB, up to the rounding of 8-bit colour."""
    scene = example(name).scene(theme=theme)
    low, high = scene.theme.ramp.low, scene.theme.ramp.high
    a, b = hex_to_lab(low), hex_to_lab(high)
    axis = [y - x for x, y in zip(a, b, strict=True)]
    norm = sum(v * v for v in axis)
    for fill in set(fills(scene)):
        p = hex_to_lab(fill)
        t = sum((p[i] - a[i]) * axis[i] for i in range(3)) / norm
        assert -0.01 <= t <= 1.01
        off = sum((p[i] - (a[i] + t * axis[i])) ** 2 for i in range(3)) ** 0.5
        assert off < 1.5, (fill, off)


@pytest.mark.parametrize("theme", ["paper", "print", "math"])
def test_a_higher_value_is_darker(theme: str) -> None:
    from okasa.worked.shade import lightness

    scene = example("regionalization").scene(theme=theme)
    cells = {
        g.data["cell"]: f
        for g, f in zip(groups(scene, "cell"), fills(scene), strict=True)
        if g.data
    }
    assert lightness(cells["W[s2, a1]"]) < lightness(cells["W[s3, a1]"])  # 1 is darker than 0


def test_in_dark_a_higher_value_is_lighter() -> None:
    from okasa.worked.shade import lightness

    scene = example("regionalization").scene(theme="dark")
    cells = {
        g.data["cell"]: f
        for g, f in zip(groups(scene, "cell"), fills(scene), strict=True)
        if g.data
    }
    assert lightness(cells["W[s2, a1]"]) > lightness(cells["W[s3, a1]"])


@pytest.mark.parametrize("name", EXAMPLES)
def test_minimal_has_flat_cells_no_key_and_no_code_line(name: str) -> None:
    scene = example(name).scene(detail="minimal")
    assert set(fills(scene)) == {scene.theme.ramp.low}
    words = " ".join(texts(scene))
    assert "Shade repeats" not in words and "not run by okasa" not in words
    assert not groups(scene, "legend") and not groups(scene, "code")
    full = " ".join(texts(example(name).scene()))
    assert "Shade repeats each value: darker is larger." in full


def test_the_code_line_is_labelled_as_unchecked() -> None:
    words = texts(example("regionalization").scene())
    assert "Y = W.T @ X" in words and "code, not run by okasa" in words


def test_the_shade_has_one_footer_line_and_no_key() -> None:
    scene = example("regionalization").scene()
    assert not groups(scene, "legend")
    line = "Shade repeats each value: darker is larger. Arrays of one quantity share a scale."
    assert line in texts(scene)


def test_shapes_print_as_the_text_view_does() -> None:
    words = texts(example("weighted_mean").scene())
    assert "10 t" in words and "10 t × 2 r" in words
    assert not any(w.endswith("× 1") or w.startswith("1 ×") for w in words)


# ------------------------------------------------------------------ digits and ?


def test_numbers_keep_their_digits() -> None:
    data = raw(REGION)
    data["arrays"]["W"]["values"][1] = ["1.00", "0.0"]
    ex = dt.WorkedExample(worked_from_dict(data))
    words = texts(ex.scene())
    assert "1.00" in words and "0.0" in words


def test_a_method_outside_the_list_draws_question_marks_and_says_so() -> None:
    data = raw(QUANT)
    data["arrays"]["Qs"]["result"]["method"] = "hazen"
    scene = dt.WorkedExample(worked_from_dict(data)).scene()
    words = texts(scene)
    assert "okasa cannot check quantile method hazen. Its values are not shown." in words
    cells = {g.data["cell"]: g.title for g in groups(scene, "cell") if g.data}
    assert cells["Qs"] == "Qs = ?"
    qs = next(g for g in groups(scene, "cell") if g.data and g.data["cell"] == "Qs")
    assert texts_of(qs) == ["?"]


def texts_of(group: Group) -> list[str]:
    return [i.plain for i in group.children if isinstance(i, Text)]


def test_a_false_example_is_not_drawn() -> None:
    data = raw(REGION)
    data["arrays"]["Y"]["values"][0][0] = 8
    with pytest.raises(WorkedError, match=r"Y\[a1, 2020\]: declared 8, computed 7"):
        dt.WorkedExample(worked_from_dict(data)).to_svg()


# ------------------------------------------------------------------ themes


@pytest.mark.parametrize(
    ("theme", "reason"),
    [
        ("terminal-bricks", "character grid"),
        ("terminal-tui", "character grid"),
        ("terminal-scope", "character grid"),
        ("patent", "two colours"),
        ("schema", "table theme"),
        ("blueprint", "neutral ramp"),
    ],
)
def test_other_themes_are_refused_with_the_reason(theme: str, reason: str) -> None:
    with pytest.raises(ValueError, match=f"draws the paper, print, dark and math themes.*{reason}"):
        example("regionalization").scene(theme=theme)


def test_the_math_theme_sets_labels_in_the_math_preset() -> None:
    scene = example("regionalization").scene(theme="math")
    # the badge is the shared mode badge, set in sans in every theme
    families = {t.family for t, _ in scene.texts() if "ILLUSTRATIVE" not in t.plain}
    assert "sans" not in families
    assert "math" in families and "mono" in families
    paper = example("regionalization").scene(theme="paper")
    assert "sans" in {t.family for t, _ in paper.texts()}


def test_a_wide_array_wraps_at_700_and_notes_wrap_at_their_column() -> None:
    natural = example("regionalization").scene()
    narrow = example("regionalization").scene(width=700)
    assert natural.width > 700 >= narrow.width
    assert narrow.height > natural.height
    for text, box in narrow.texts():
        assert text.size >= 11.0
        assert box.x2 <= narrow.width


def test_squares_that_share_input_and_total_draw_them_once() -> None:
    scene = example("quantiles").scene()
    names = [g.data["array"] for g in groups(scene, "array") if g.data]
    assert names.count("X") == 1 and names.count("S") == 1
    words = texts(scene)
    assert "total first" in words and "median first" in words and "mean first" in words
    narrow = example("quantiles").scene(width=700)
    assert narrow.width <= 700
    quant = " ".join(texts(narrow))
    assert "Total first. Q over m of S = 10" in quant


def test_small_multiples_for_a_third_dimension() -> None:
    data = raw(REGION)
    data["dimensions"]["b"] = {"name": "scenario", "labels": ["b1", "b2"]}
    data["arrays"] = {"X": {"dims": ["r", "t", "b"], "values": [[[1, 2], [3, 4]]] * 4}}
    data.update(invariants=[], highlight=None, code=None, arrange={"kind": "row", "order": ["X"]})
    data.pop("highlight")
    scene = dt.WorkedExample(worked_from_dict(data)).scene()
    check_scene(scene)
    words = texts(scene)
    assert "b = b1" in words and "b = b2" in words
    assert len(groups(scene, "cell")) == 16


def test_cli_renders_a_worked_example_in_each_detail(tmp_path: Path) -> None:
    from okasa.cli import main

    out = tmp_path / "a.svg"
    assert (
        main(["render", str(REGION), "--detail", "minimal", "--width", "700", "-o", str(out)]) == 0
    )
    assert "ILLUSTRATIVE" in out.read_text(encoding="utf-8")
    assert main(["render", str(QUANT), "--layout", "worked-example", "-o", str(out)]) == 0
    assert main(["render", str(QUANT), "--theme", "patent", "-o", str(out)]) == 2


def test_png_and_pdf_when_the_export_extra_imports(tmp_path: Path) -> None:
    pytest.importorskip("resvg_py")
    data = example("quantiles").to_png(tmp_path / "q.png", width=700)
    assert data.startswith(b"\x89PNG")
    assert load_theme("paper").ramp.low == "#FFFFFF"


# ------------------------------------------------------------------ multiply, divide, size


def test_the_formulas_of_multiply_and_divide_typeset() -> None:
    from okasa.scene.notation import is_math

    scene = example("weighted_mean").scene()
    sources = [g.title or "" for g in groups(scene, "math")]
    assert any("\\cdot" in s and "XW" in s for s in sources)
    assert any(s.startswith("Y_") and "/" in s for s in sources)
    assert all(is_math(s) for s in sources)


def test_the_weighted_mean_formula_typesets() -> None:
    from okasa.layouts.worked_example import _formula_of
    from okasa.scene.notation import is_math

    data = raw(REGION)
    data["arrays"]["V"] = {"dims": ["r"], "values": [1, 1, 1, 1]}
    data["arrays"]["Y"]["result"] = {"op": "mean", "input": "X", "weights": "V", "over": "r"}
    spec = worked_from_dict(data)
    assert is_math(_formula_of(spec, "Y") or "")


def test_cells_get_narrower_only_when_the_width_asks() -> None:
    natural = example("ensemble").scene()
    narrow = example("ensemble").scene(width=700)
    assert natural.width > 700 >= narrow.width
