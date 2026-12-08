"""Journal presets: the registry, the stroke table, the fit check, the files a render writes."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from okasa.cli import main
from okasa.presets import (
    MM_PT,
    PRESETS,
    UNVERIFIED_WARNING,
    PresetError,
    apply_preset,
    get_preset,
    preset_tokens,
    resolve_width_mm,
    scale_path,
    stroke_map,
    svg_units,
)
from okasa.themes import load_theme
from tests.unit.v02_copies import example_spec

ROOT = Path(__file__).resolve().parents[2]
SPEC = str(example_spec("aggregation"))
NATURE = "https://www.nature.com/nature/for-authors/final-submission"
#: The AMS LaTeX documentation gives 19, 27, 33 and 39 picas.
AMS = (
    "https://ctan.math.washington.edu/tex-archive/obsolete/macros/latex/contrib/ametsoc/amsdocs.pdf"
)

TABLE = {
    "nature-1col": (89.0, 170.0, 5, 7, 7, 8, 0.25, 1.0, True),
    "nature-1.5col": (120.0, 170.0, 5, 7, 7, 8, 0.25, 1.0, True),
    "nature-2col": (183.0, 170.0, 5, 7, 7, 8, 0.25, 1.0, True),
    "science-1col": (None, None, 5, 7, 7, 8, 0.25, 1.0, False),
    "science-2col": (None, None, 5, 7, 7, 8, 0.25, 1.0, False),
    "agu": (None, None, 5, 7, 7, 8, 0.25, 1.0, False),
    "ams-1col": (80.4, None, 5, 7, 7, 8, 0.25, 1.0, False),
    "ams-wide": (139.7, None, 5, 7, 7, 8, 0.25, 1.0, False),
    "ams-2col": (165.1, None, 5, 7, 7, 8, 0.25, 1.0, False),
    "slide-16x9": (338.67, 190.5, 10, 24, 12, 14, 0.5, 2.0, True),
}
PAPER_THEMES = ["print", "paper", "schema", "math"]


def test_registry_equals_the_cited_table() -> None:
    assert list(PRESETS) == list(TABLE)
    for name, row in TABLE.items():
        p = PRESETS[name]
        got = (
            p.width_mm,
            p.max_height_mm,
            p.type_min,
            p.type_max,
            p.body,
            p.letter,
            p.line_min,
            p.line_max,
            p.verified,
        )
        assert got == row, name
    assert all(PRESETS[n].source == NATURE for n in TABLE if n.startswith("nature"))
    assert PRESETS["nature-1.5col"].width_range_mm == (120.0, 136.0)


def test_ams_presets_follow_the_pica_widths() -> None:
    pica = 25.4 / 6
    for name, picas in (("ams-1col", 19), ("ams-wide", 33), ("ams-2col", 39)):
        p = PRESETS[name]
        assert p.width_mm == pytest.approx(picas * pica, abs=0.05), name
        assert p.source == AMS and not p.verified and "403" in p.note
    low, high = PRESETS["ams-wide"].width_range_mm or (0.0, 0.0)
    assert low == pytest.approx(27 * pica, abs=0.05) and high == pytest.approx(33 * pica, abs=0.05)
    assert resolve_width_mm(get_preset("ams-1col"), None) == 80.4
    assert resolve_width_mm(get_preset("ams-wide"), 114.3) == 114.3
    with pytest.raises(PresetError, match="114.3 to 139.7"):
        resolve_width_mm(get_preset("ams-wide"), 165.1)


def test_unverified_presets_need_a_width() -> None:
    for name in ("science-1col", "science-2col", "agu"):
        with pytest.raises(PresetError, match="needs --width-mm"):
            resolve_width_mm(get_preset(name), None)
        assert resolve_width_mm(get_preset(name), 85.0) == 85.0
    assert resolve_width_mm(get_preset("nature-2col"), None) == 183.0
    with pytest.raises(PresetError, match="120 to 136"):
        resolve_width_mm(get_preset("nature-1.5col"), 140.0)
    with pytest.raises(PresetError, match="unknown preset"):
        get_preset("cell")


def test_type_steps_follow_the_body_size() -> None:
    t = preset_tokens(load_theme("print"), get_preset("nature-2col"))
    assert (t.caption, t.body, t.heading, t.formula, t.symbol, t.letter) == (6.5, 7, 7, 7, 7, 8)
    s = preset_tokens(load_theme("print"), get_preset("slide-16x9"))
    assert (s.caption, s.body, s.formula, s.symbol, s.letter) == (11, 12, 14, 16, 14)
    assert t.margin == pytest.approx(MM_PT)
    assert t.gap == pytest.approx(3 * MM_PT)


@pytest.mark.parametrize("preset", list(TABLE))
@pytest.mark.parametrize("theme", PAPER_THEMES)
def test_stroke_order_check(theme: str, preset: str) -> None:
    th, p = load_theme(theme), get_preset(preset)
    old, new = th.strokes.model_dump(), stroke_map(th, p)
    for key, value in new.items():
        assert p.line_min - 1e-9 <= value <= p.line_max + 1e-9, key
    for a in old:
        for b in old:
            if old[a] < old[b]:
                assert new[a] <= new[b] + 1e-9, (a, b)  # never inverted
            if old[a] == old[b]:
                assert new[a] == new[b], (a, b)  # equal stays equal
    if old["track"] >= 2 * old["edge"]:
        assert new["track"] >= 2 * new["edge"] - 1e-9
    for full in ("outline", "edge", "op"):
        if old["hair"] <= old[full] * 2 / 3 + 1e-9:
            assert new["hair"] <= new[full] * 2 / 3 + 1e-9, full


def test_dark_themes_only_in_a_slide() -> None:
    def never(theme: object, width: float) -> None:
        raise AssertionError("the theme check comes first")

    with pytest.raises(PresetError, match="for screens"):
        apply_preset(never, get_preset("nature-2col"), load_theme("dark"))
    with pytest.raises(PresetError, match="for screens"):
        apply_preset(never, get_preset("nature-2col"), load_theme("terminal-tui"))


def test_patent_prints_in_a_journal_preset_with_its_serif() -> None:
    """Patent is black on white, so a journal takes it. Blueprint stays a screen theme."""
    from okasa.presets import allowed_themes, preset_theme, preset_tokens

    preset = get_preset("ams-2col")
    assert "patent" in allowed_themes(preset, ["patent", "blueprint"])
    assert "blueprint" not in allowed_themes(preset, ["patent", "blueprint"])
    patent = load_theme("patent")
    styled = preset_theme(patent, preset_tokens(patent, preset))
    assert styled.fonts.sans == patent.fonts.sans
    assert styled.colors.canvas == "#FFFFFF"


def test_scale_path_keeps_arc_flags() -> None:
    assert scale_path("M10 20L30 40", 0.5) == "M5 10L15 20"
    assert scale_path("M0 0A4 6 0 1 0 8 8", 0.5) == "M0 0A2 3 0 1 0 4 4"
    assert scale_path("M0 0H10V20Z", 0.5) == "M0 0H5V10Z"


def test_svg_units_states_mm() -> None:
    svg = '<svg xmlns="x" width="100" height="50" viewBox="0 0 100 50"></svg>'
    out = svg_units(svg, 100, 50, "mm")
    assert 'width="35.28mm" height="17.64mm"' in out
    assert 'viewBox="0 0 100 50"' in out
    assert 'width="100" height="50"' in svg_units(svg, 100, 50, "pt")


def _render(tmp_path: Path, *argv: str, name: str = "fig.svg") -> tuple[int, Path]:
    out = tmp_path / name
    code = main(["render", SPEC, *argv, "-o", str(out)])
    return code, out


def test_render_pdf_is_vector(tmp_path: Path) -> None:
    pytest.importorskip("typst")
    code, out = _render(tmp_path, "--preset", "nature-2col", "-l", "sankey", name="fig.pdf")
    assert code == 0
    data = out.read_bytes()
    assert data.startswith(b"%PDF")
    assert b"/Subtype/Image" not in data and b"/Subtype /Image" not in data
    box = re.search(rb"/MediaBox\s*\[\s*0 0 ([0-9.]+) ([0-9.]+)\s*\]", data)
    assert box and float(box.group(1)) <= 183.0 * MM_PT + 0.5  # 1 unit = 1 pt
    assert b"/FontFile" in data  # text stays text, the engine embeds a subset


def test_figure_that_does_not_fit_writes_nothing(tmp_path: Path, capsys) -> None:
    code, out = _render(tmp_path, "--preset", "nature-1col", "-l", "lanes")
    assert code == 2
    assert not out.exists() and not (tmp_path / "fig.legend.txt").exists()
    err = capsys.readouterr().err
    assert "does not fit nature-1col: needs" in err and "mm tall" in err
    assert "--collapse 2.0 or --detail minimal" in err


def test_narrow_preset_can_fit(tmp_path: Path) -> None:
    code, out = _render(tmp_path, "--preset", "nature-1col", "-l", "sankey", "--detail", "minimal")
    assert code == 0
    head = re.search(r'width="([0-9.]+)mm" height="([0-9.]+)mm"', out.read_text())
    assert head and float(head.group(1)) <= 89.0 and float(head.group(2)) <= 170.0


def test_unverified_preset_warns_to_stderr_and_legend(tmp_path: Path, capsys) -> None:
    code, out = _render(tmp_path, "--preset", "science-2col", "--width-mm", "180", "-l", "sankey")
    assert code == 0
    assert UNVERIFIED_WARNING in capsys.readouterr().err
    assert UNVERIFIED_WARNING in (tmp_path / "fig.legend.txt").read_text()
    assert UNVERIFIED_WARNING not in out.read_text()


def test_ams_preset_draws_and_warns(tmp_path: Path, capsys) -> None:
    code, out = _render(tmp_path, "--preset", "ams-2col", "-l", "sankey")
    assert code == 0
    head = re.search(r'width="([0-9.]+)mm" height="([0-9.]+)mm"', out.read_text())
    assert head and float(head.group(1)) <= 165.1
    assert UNVERIFIED_WARNING in capsys.readouterr().err
    legend = (tmp_path / "fig.legend.txt").read_text()
    assert "Preset ams-2col" in legend and UNVERIFIED_WARNING in legend


def test_unverified_preset_needs_width(tmp_path: Path, capsys) -> None:
    code, out = _render(tmp_path, "--preset", "agu")
    assert code == 2 and not out.exists()
    assert "needs --width-mm" in capsys.readouterr().err


def test_preset_usage_errors_exit_2(tmp_path: Path, capsys) -> None:
    assert _render(tmp_path, "--preset", "nature-2col", "--width", "700")[0] == 2
    assert _render(tmp_path, "--preset", "nature-2col", "--theme", "dark")[0] == 2
    assert _render(tmp_path, "--preset", "nature-2col", "--caption", "x", name="a.png")[0] == 2
    assert _render(tmp_path, "--preset", "nature-2col", "-f", "html")[0] == 2
    assert _render(tmp_path, "--preset", "nope")[0] == 2
    capsys.readouterr()


def test_plan_view_takes_a_preset(tmp_path: Path) -> None:
    config = (
        ROOT / "tests" / "fixtures" / "adapters" / "cil_regionalization" / "config.synthetic.toml"
    )
    out = tmp_path / "p.svg"
    argv = ["plan", str(config), "--adapter", "cil_regionalization", "--view", "svg"]
    # the round 7 plan has the coverage, the share and the step that attaches it: the sankey
    # needs 171 mm of the 170 mm of the preset. The tool names the fix, --collapse 2.0
    code = main(
        [*argv, "--preset", "nature-2col", "-l", "sankey", "--collapse", "2.0", "-o", str(out)]
    )
    assert code == 0
    assert "Synthetic data." in (tmp_path / "p.legend.txt").read_text()
    assert "Synthetic data." in out.read_text()


def test_index_letters_name_one_dimension() -> None:
    import okasa
    from okasa.scene.planparts import index_entries

    entries = index_entries(okasa.load(SPEC).model(), None)
    letters = [letter for _, letter, _ in entries]
    assert len(letters) == len(set(letters))
    named = {name: letter for name, letter, _ in entries}
    assert named["hierid"] == "r" and named["rcp"] != "r" and named["lat"] != named["lon"]
