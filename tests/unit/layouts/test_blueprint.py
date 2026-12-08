"""The blueprint theme: plates with log sides, dimension lines, a title block."""

from __future__ import annotations

import hashlib
import itertools
import math
from pathlib import Path
from typing import Any

import pytest

import okasa as dt
from okasa.cli import main
from okasa.layouts import available_layouts, support
from okasa.provenance import PlanDocument
from okasa.scene import Group, Rect, Scene
from okasa.scene import Path as PathItem
from okasa.scene.primitives import Line, Polygon, Text
from okasa.spec.io import from_dict
from okasa.themes import load_theme
from tests.unit.v02_copies import example_spec

ROOT = Path(__file__).resolve().parents[3]
PLANS = {
    "cil": ROOT
    / "tests"
    / "fixtures"
    / "adapters"
    / "cil_regionalization"
    / "plan.inspect.synthetic.json",
    "dscim": ROOT / "tests" / "fixtures" / "adapters" / "dscim" / "plan.inspect.synthetic.json",
}
VARIANTS = example_spec("pipeline_variants")


def flow(name: str) -> tuple[dt.Flow, PlanDocument]:
    document = PlanDocument.from_json(PLANS[name].read_text(encoding="utf-8"))
    assert document.spec is not None
    spec = from_dict(document.spec, origin=PLANS[name].name)
    return dt.Flow.from_spec(spec).bind_plan(document), document  # type: ignore[arg-type]


def blocks(name: str, theme: str = "blueprint", **options: Any) -> Scene:
    return flow(name)[0].scene(layout="blocks", theme=theme, **options)


def concept(theme: str = "blueprint") -> Scene:
    spec = dt.load(example_spec("aggregation"))
    return spec.scene(layout="blocks", theme=theme, **{"sides": "log10"})


def plates(scene: Scene) -> dict[str, Group]:
    return {
        g.data["array"]: g for g, _, _ in _walk(scene) if isinstance(g, Group) and g.role == "plate"
    }


def _walk(scene: Scene) -> list[tuple[Any, float, float]]:
    return list(scene.walk())


def marks(group: Group) -> tuple[list[Any], list[Any]]:
    """The plate rectangle or rod line, and the depth paths."""
    main = [
        i
        for i in group.children
        if (isinstance(i, Rect) and i.style.stroke_width == 1.5)
        or (isinstance(i, Line) and i.style.stroke_width == 1.5)
    ]
    depth = [i for i in group.children if isinstance(i, PathItem)]
    return main, depth


def test_blueprint_tokens_load() -> None:
    theme = load_theme("blueprint")
    assert theme.family == "blueprint"
    assert theme.colors.canvas == "#1C4A86"
    assert theme.colors.ink == "#F2F6FB"
    assert theme.prefers.layout == "blocks"
    assert theme.prefers.options == {"sides": "log10"}
    assert not theme.role_hue


@pytest.mark.parametrize("layout", ["blocks", "plates", "tensor-network", "cube"])
def test_support_is_native(layout: str) -> None:
    assert support(layout, "blueprint").level == "native"
    assert available_layouts()[layout].families == frozenset({"blueprint"})


def test_each_side_is_40_log10_of_the_size() -> None:
    found = plates(blocks("cil"))
    main, _ = marks(found["tree"])
    rect = main[0]
    assert rect.w == pytest.approx(40 * math.log10(24378), abs=0.01)
    assert rect.h == pytest.approx(40 * math.log10(80), abs=0.01)
    main, _ = marks(found["leaves"])
    assert main[0].w == pytest.approx(40 * math.log10(222), abs=0.01)


def test_decade_option_scales_the_sides() -> None:
    main, _ = marks(plates(blocks("cil", decade=20.0))["tree"])
    assert main[0].w == pytest.approx(20 * math.log10(24378), abs=0.01)


def test_depth_lines_equal_the_other_dimensions() -> None:
    found = plates(blocks("cil"))
    assert len(marks(found["tree"])[1]) == 5  # b p g i s, size 1 included
    assert len(marks(found["out"])[1]) == 4  # 6 dimensions minus 2 sides
    dscim = plates(blocks("dscim"))
    assert all(len(marks(g)[1]) <= 6 for g in dscim.values())
    assert len(marks(dscim["dam_fair"] if "dam_fair" in dscim else dscim["c_ctl"])[1]) <= 6


def test_unknown_size_is_a_dashed_depth_line_and_no_side() -> None:
    found = plates(blocks("dscim"))
    main, depth = marks(found["fair"])
    assert any(d.style.dash == "2 2" for d in depth)
    assert main[0].w == pytest.approx(40 * math.log10(2237), abs=0.01)


def test_table_is_a_rod_from_its_rows() -> None:
    scene = blocks("cil")
    main, depth = marks(plates(scene)["wts"])
    rod = main[0]
    assert isinstance(rod, Line)
    assert rod.x2 - rod.x1 == pytest.approx(40 * math.log10(24378), abs=0.01)
    assert not depth
    plain = [t.plain for t, _ in scene.texts()]
    assert "rows = 24,378" in plain
    assert "24,378 rows · 195 kB" in plain
    assert "15,601,920 cells · 62 MB" in plain


def test_concept_plates_are_80_by_80_with_unknown_labels_and_no_grid() -> None:
    scene = concept()
    found = plates(scene)
    main, _ = marks(found["tree"])
    assert (main[0].w, main[0].h) == (80.0, 80.0)
    texts = [t.plain for t, _ in scene.texts()]
    assert any("= ?" in t for t in texts)
    grid = [
        i
        for g in found.values()
        for i in g.children
        if isinstance(i, Line) and i.style.stroke_width == 0.5
    ]
    assert not grid


def test_inspect_has_a_decade_grid_at_1_2_5() -> None:
    group = plates(blocks("cil"))["tree"]
    xs = sorted(
        {
            round(i.x1, 2)
            for i in group.children
            if isinstance(i, Line) and i.x1 == i.x2 and i.style.stroke_width == 0.5
        }
    )
    steps = {round(b - a, 2) for a, b in itertools.pairwise(xs)}
    assert {round(40 * math.log10(2), 2), round(40 * (1 - math.log10(5)), 2)} <= steps


def _rules(scene: Scene) -> None:
    for text, _ in scene.texts():
        assert text.size >= 11, text.plain
    for item, _, _ in scene.walk():
        style = getattr(item, "style", None)
        if style is not None:
            assert style.dash in (None, "2 2"), style.dash
            assert style.opacity is None and style.fill_opacity is None
        if isinstance(item, Text | Group):
            assert item.opacity is None


@pytest.mark.parametrize("name", ["cil", "dscim"])
def test_no_small_text_dash_or_opacity(name: str) -> None:
    _rules(blocks(name))


def test_concept_obeys_the_same_rules() -> None:
    _rules(concept())


def test_operations_are_callouts_with_changes() -> None:
    plain = [t.plain for t, _ in blocks("cil").texts()]
    # the member a config chose carries its title, not the operation word
    assert any(t.startswith("2.") and "→" in t for t in plain)
    assert not any(t.startswith("2.1 CONTRACT") for t in plain)
    assert any(t.startswith("3.2 STATISTIC") for t in plain)


def test_title_block_in_capitals() -> None:
    plain = [t.plain for t, _ in blocks("cil").texts()]
    assert {"TITLE", "SPEC", "SHEET", "DATA", "REVISION"} <= set(plain)


def test_log_sides_work_in_another_theme() -> None:
    scene = blocks("cil", theme="paper", sides="log10")
    main, _ = marks(plates(scene)["tree"])
    assert main[0].w == pytest.approx(40 * math.log10(24378), abs=0.01)
    plain = [t.plain for t, _ in scene.texts()]
    assert not any(t == "TITLE" for t in plain)


def test_fixed_sides_do_not_depend_on_sizes() -> None:
    a = blocks("cil", theme="paper").texts()
    assert a  # fixed sides keep the footprint: no plate group exists
    assert not plates(blocks("cil", theme="paper"))


def test_bad_options_raise() -> None:
    with pytest.raises(ValueError, match="sides"):
        blocks("cil", sides="sqrt")
    with pytest.raises(ValueError, match="decade"):
        blocks("cil", sides="log10", decade=0)


@pytest.mark.parametrize("layout", ["plates", "tensor-network", "cube"])
def test_variant_layouts_draw_the_title_block_in_blueprint_only(layout: str) -> None:
    variants = dt.load(VARIANTS)
    blue = [t.plain for t, _ in variants.scene(layout=layout, theme="blueprint").texts()]
    paper = [t.plain for t, _ in variants.scene(layout=layout, theme="paper").texts()]
    assert "TITLE" in blue and "TITLE" not in paper


# SHA-256 of the SVG that the CLI wrote before the title block moved into okasa.scene.sheet
# and before blocks gained `sides`. A default theme must not change by one byte.
BEFORE = {
    ("aggregation", "mission", "paper"): (
        "1ea2d6b2133d76e09d9dc86ddf1ef8abade6fd0ab8a386f6aad79d426853206b"
    ),
    ("aggregation", "blocks", "paper"): (
        "bbeaf970ca5afe84f281045c52c7be031b3f0df12c59edaee16d112010053ad4"
    ),
    ("aggregation", "blocks", "dark"): (
        "99210f98c3602e74d111573fb8d4bf851825efb7535739e23dd9a0814198e20c"
    ),
    ("pipeline_variants", "plates", "paper"): (
        "3d4f444a34e034dcab76395352c1d792c468552a5920977cf0bb2a4f5aa886ca"
    ),
    ("pipeline_variants", "tensor-network", "paper"): (
        "aad604b3d2f161d86a79f1326d5a67a733f704b3b0a3a3f1b15558d668d56a30"
    ),
    ("pipeline_variants", "cube", "paper"): (
        "11e465368fa5f61bb9dbe18d78bc1fe70969e053c9c1998b29bcdd4c070eacf1"
    ),
}


@pytest.mark.parametrize(("source", "layout", "theme"), list(BEFORE))
def test_default_themes_are_byte_equal(
    source: str, layout: str, theme: str, tmp_path: Path
) -> None:
    out = tmp_path / "figure.svg"
    argv = ["render", str(example_spec(source)), "-l", layout, "--theme", theme]
    assert main([*argv, "-o", str(out)]) == 0
    assert hashlib.sha256(out.read_bytes()).hexdigest() == BEFORE[(source, layout, theme)]


def test_polygons_are_filled_heads() -> None:
    group = plates(blocks("cil"))["tree"]
    heads = [i for i in group.children if isinstance(i, Polygon)]
    assert len(heads) == 4  # two heads on each of the two dimension lines
