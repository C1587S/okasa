"""Small multiples: grid, box size, difference marks without hue, the command."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from okasa.cli import main
from okasa.multiples import (
    build_panels,
    differing_keys,
    draw_multiples,
    slots_of,
)
from okasa.scene.primitives import Circle, Group, Line, Polygon, Rect, Text
from okasa.scene.primitives import Path as PathItem
from okasa.themes import load_theme

ROOT = Path(__file__).resolve().parents[2]
CIL = ROOT / "tests" / "fixtures" / "adapters" / "cil_regionalization"
BASE = str(CIL / "config.synthetic.toml")
WL = str(CIL / "config.warming_levels.synthetic.toml")
Q3 = str(CIL / "config.quantiles3.synthetic.toml")
W2 = str(CIL / "config.windows2.synthetic.toml")
PLAN_CIL = str(CIL / "plan.inspect.synthetic.json")
PLAN_DSCIM = str(ROOT / "tests" / "fixtures" / "adapters" / "dscim" / "plan.inspect.synthetic.json")


@pytest.fixture(scope="module")
def panels():
    return build_panels([BASE, Q3, W2], adapter="cil_regionalization")


def _nodes(scene) -> list[tuple[Group, float, float]]:
    return [(g, dx, dy) for g, dx, dy in scene.walk() if isinstance(g, Group) and g.role == "node"]


def test_panels_follow_the_arguments_and_compare_with_the_first(panels) -> None:
    assert [p.name for p in panels] == [
        "config.synthetic",
        "config.quantiles3.synthetic",
        "config.windows2.synthetic",
    ]
    assert panels[0].diff is None
    assert [c.what for c in panels[1].diff.changes if c.kind == "config"] == ["[stats].quantiles"]
    assert differing_keys(panels) == ["stats.quantiles", "stats.windows"]
    assert slots_of(panels) == [s.id for s in panels[0].plan.steps]


def test_same_box_width_in_every_panel(panels) -> None:
    scene = draw_multiples(panels, load_theme("paper"))
    widths = set()
    for group, _, _ in _nodes(scene):
        rect = next(c for c in group.children if isinstance(c, Rect))
        widths.add(rect.w)
        assert rect.h == 40.0
    assert len(widths) == 1 and widths.pop() >= 56.0


def test_grid_columns_and_balanced_rows() -> None:
    four = build_panels([BASE, WL, Q3, W2], adapter="cil_regionalization")
    # room for three panels in a row gives 2 x 2 for four, not 3 + 1
    from okasa.multiples import _plan_layout

    one = _plan_layout(four, "dims", None, 32.0, 24.0)
    strip_w = one.panel_w
    room_for_three = 3 * strip_w + 2 * 24.0 + 64.0
    lay = _plan_layout(four, "dims", room_for_three, 32.0, 24.0)
    assert lay.columns == 2
    scene = draw_multiples(four, load_theme("paper"), width=room_for_three)
    first = {}
    for g, dx, _ in _nodes(scene):
        rect = next(c for c in g.children if isinstance(c, Rect))
        first.setdefault(g.data["panel"], rect.x + dx)
    assert len(set(first.values())) == 2  # the third panel starts the second row


def test_a_panel_is_a_graph_of_data_edges_and_never_wraps(panels) -> None:
    from okasa.multiples import _plan_layout

    lay = _plan_layout(panels, "dims", 400.0, 32.0, 24.0)
    assert lay.columns == 1 and lay.cols == 7 and lay.lanes == 3
    scene = draw_multiples(panels, load_theme("paper"), width=400.0)
    columns = {
        round(g.bbox().x + dx, 1) for g, dx, _ in _nodes(scene) if g.data["panel"] == panels[0].name
    }
    assert len(columns) == 7  # a step sits one column after the last step it reads


ALLOWED = ("ink", "muted", "edge", "card", "canvas")


def _colours(item, theme) -> set[str]:
    allowed = {getattr(theme.colors, k).upper() for k in ALLOWED}
    found: set[str] = set()
    if isinstance(item, Text):
        found.add(item.fill.upper())
    elif isinstance(item, Rect | Circle | Line | Polygon | PathItem):
        for value in (item.style.fill, item.style.stroke):
            if value not in (None, "none"):
                found.add(value.upper())
    return found - allowed


def test_difference_marks_use_no_hue(panels) -> None:
    theme = load_theme("paper")
    scene = draw_multiples(panels, theme)
    hues: set[str] = set()
    for item, _, _ in scene.walk():
        hues |= _colours(item, theme)
    assert hues == set()  # ink, muted, edge, card and canvas only


def test_changed_steps_keep_full_weight_and_say_delta(panels) -> None:
    theme = load_theme("paper")
    scene = draw_multiples(panels, theme)
    by = {(g.data["panel"], g.data["step"]): g for g, _, _ in _nodes(scene)}
    ref = panels[0].name
    for step in panels[0].steps:
        box = next(c for c in by[ref, step].children if isinstance(c, Rect))
        assert box.style.stroke == theme.colors.edge  # the reference is all unchanged
        assert box.style.stroke_width == theme.strokes.hair
        assert not any("Δ" in t.plain for t in by[ref, step].children if isinstance(t, Text))
    changed = by[panels[1].name, "quantiles"]
    box = next(c for c in changed.children if isinstance(c, Rect))
    assert box.style.stroke == theme.colors.ink and box.style.stroke_width == theme.strokes.op
    texts = [t.plain for t in changed.children if isinstance(t, Text)]
    assert any(t.startswith("Δ config") for t in texts) and any(t.endswith("q") for t in texts)
    same = by[panels[1].name, "tree"]
    box = next(c for c in same.children if isinstance(c, Rect))
    assert box.style.stroke == theme.colors.edge
    muted = [t.fill for t in same.children if isinstance(t, Text)]
    assert muted and set(muted) == {theme.colors.muted}


def test_new_and_absent_steps() -> None:
    panels = build_panels([BASE, WL], adapter="cil_regionalization")
    scene = draw_multiples(panels, load_theme("paper"))
    texts = [i.plain for i, _, _ in scene.walk() if isinstance(i, Text)]
    assert any(t.startswith("Δ new") for t in texts)
    assert any(t.startswith("Δ absent · ") for t in texts)
    assert any(t.startswith("Δ new · ") for t in texts)  # a new step keeps its size line
    ids = slots_of(panels)
    assert set(ids) == {p.slot.get(s.id, s.id) for p in panels for s in p.plan.steps}
    roles = {g.role for g, _, _ in scene.walk() if isinstance(g, Group)}
    assert "absent" in roles


def test_header_and_footer(panels) -> None:
    scene = draw_multiples(panels, load_theme("paper"), synthetic=True)
    texts = [i.plain for i, _, _ in scene.walk() if isinstance(i, Text)]
    assert "reference" in "".join(texts)
    assert "[stats].quantiles = [0.05, 0.5, 0.95]" in texts
    assert "[stats].windows = [[2040, 2059], [2080, 2099]]" in texts
    assert "Δ differs from the first panel. Unchanged steps are dimmed." in texts
    assert any(t.startswith("Schematic. Box size carries no size. Plans: ") for t in texts)
    assert "Synthetic data." in " ".join(texts)


def test_bytes_and_dims_size_lines() -> None:
    plans = build_panels([PLAN_CIL, PLAN_CIL], names=["a", "b"])
    dims = [
        i.plain
        for i, _, _ in draw_multiples(plans, load_theme("paper")).walk()
        if isinstance(i, Text)
    ]
    assert "24,378 r" in dims and "222 a" in dims
    sized = draw_multiples(plans, load_theme("paper"), sizes="bytes")
    assert "1.1 MB" in [i.plain for i, _, _ in sized.walk() if isinstance(i, Text)]


def _run(tmp_path: Path, *argv: str, name: str = "m.svg") -> tuple[int, Path]:
    out = tmp_path / name
    return main(["multiples", *argv, "-o", str(out)]), out


def test_command_exit_codes(tmp_path: Path, capsys) -> None:
    assert _run(tmp_path, BASE, "--adapter", "cil_regionalization")[0] == 2  # one input
    assert _run(tmp_path, BASE, Q3)[0] == 2  # a config without an adapter
    assert _run(tmp_path, PLAN_CIL, PLAN_CIL, "--names", "only one")[0] == 2
    assert _run(tmp_path, PLAN_CIL, PLAN_CIL, name="m.txt")[0] == 2
    assert _run(tmp_path, str(tmp_path / "no.json"), PLAN_CIL)[0] == 2
    assert _run(tmp_path, PLAN_CIL, PLAN_CIL, "--width-mm", "90")[0] == 2  # needs --preset
    err = capsys.readouterr().err
    assert "at least two inputs" in err and "--adapter" in err


def test_preset_letters_legend_and_fit(tmp_path: Path, capsys) -> None:
    code, out = _run(
        tmp_path, BASE, Q3, "--adapter", "cil_regionalization", "--preset", "nature-2col"
    )
    assert code == 0
    svg = out.read_text()
    assert re.search(r'width="[0-9.]+mm" height="[0-9.]+mm"', svg)
    letters = re.findall(
        r'font-size="8" font-family="[^"]*" fill="[^"]*" font-weight="700">(.)<', svg
    )
    assert letters == ["a", "b"]
    legend = (tmp_path / "m.legend.txt").read_text()
    assert "a, config.synthetic: reference." in legend and "Synthetic data." in legend
    # four panels with different steps do not fit the height of a column
    code, out = _run(
        tmp_path,
        BASE,
        WL,
        Q3,
        W2,
        "--adapter",
        "cil_regionalization",
        "--preset",
        "nature-1col",
        name="n.svg",
    )
    assert code == 2 and not out.exists()
    assert "does not fit nature-1col" in capsys.readouterr().err


def test_header_keys_are_those_that_differ_in_most_panels() -> None:
    four = build_panels([BASE, WL, Q3, W2], adapter="cil_regionalization")
    keys = differing_keys(four)
    counts = {k: sum(1 for p in four[1:] if four[0].values.get(k) != p.values.get(k)) for k in keys}
    assert [counts[k] for k in keys] == sorted(counts.values(), reverse=True)
    assert counts[keys[0]] == max(counts.values())


def test_steps_match_by_id_then_by_number_and_verb() -> None:
    from okasa.multiples import match_steps

    ref, other = build_panels([PLAN_CIL, PLAN_DSCIM], names=["a", "b"])
    slot = match_steps(ref.plan, other.plan)
    by_id = {s.id: s for s in other.plan.steps}
    ref_by_id = {s.id: s for s in ref.plan.steps}
    assert slot
    for sid, mate in slot.items():  # a match shares the id, or the number and the verb
        a, b = by_id[sid], ref_by_id[mate]
        assert sid == mate or (a.number, a.op) == (b.number, b.op)


def test_absent_slot_names_the_verb_and_an_unmatched_panel_says_so() -> None:
    panels = build_panels([PLAN_CIL, PLAN_DSCIM], names=["a", "b"])
    texts = [
        i.plain
        for i, _, _ in draw_multiples(panels, load_theme("paper")).walk()
        if isinstance(i, Text)
    ]
    assert any(t.startswith("Δ absent · ") and "subtract" in t for t in texts)
    alone = build_panels([PLAN_CIL, PLAN_CIL], names=["a", "b"])
    alone[1].slot, alone[1].matched = {}, False
    texts = [
        i.plain
        for i, _, _ in draw_multiples(alone, load_theme("paper")).walk()
        if isinstance(i, Text)
    ]
    assert "no step matches the reference" in texts
    assert not any(t.startswith("Δ") and "differs" not in t for t in texts)


def test_an_absent_key_prints_a_dot_and_a_delta_line_stays_on_one_line() -> None:
    two = build_panels([BASE, WL], adapter="cil_regionalization")
    texts = [
        i.plain
        for i, _, _ in draw_multiples(two, load_theme("paper")).walk()
        if isinstance(i, Text)
    ]
    assert any(t.endswith(" ·") for t in texts) and not any("= —" in t for t in texts)
    assert any(t.startswith("Δ config") and " · " in t for t in texts)


# ------------------------------------------------------------------ the sector recipes (round 7)

MORTALITY = str(CIL / "config.windows2.synthetic.toml")
CORN = str(CIL / "config.warming_levels.synthetic.toml")
RATIO = str(CIL / "config.ratio_joined.synthetic.toml")


@pytest.fixture(scope="module")
def recipes():
    return build_panels(
        [MORTALITY, CORN, RATIO],
        adapter="cil_regionalization",
        names=["mortality", "corn", "ratio"],
    )


def _texts(panels_) -> list[str]:
    scene = draw_multiples(panels_, load_theme("paper"))
    return [i.plain for i, _, _ in scene.walk() if isinstance(i, Text)]


def test_steps_of_one_kind_share_a_slot_in_every_recipe(recipes) -> None:
    """The contraction is one slot in the three recipes, whatever its id."""
    slots = {
        panel.name: next(sid for sid, s in panel.steps.items() if s.op == "contract")
        for panel in recipes
    }
    assert len(set(slots.values())) == 1


def test_the_recipes_carry_delta_marks_against_the_first(recipes) -> None:
    found = _texts(recipes)
    assert any(t.startswith("Δ new") for t in found) and any("Δ config" in t for t in found)
    assert any(t.startswith("Δ") and "step" in t for t in found)  # a changed step, by the diff


def test_the_recipe_figure_passes_the_scene_checks(recipes) -> None:
    from okasa.testing import check_scene

    check_scene(draw_multiples(recipes, load_theme("paper")))


# ------------------------------------------------------------------ round 7, critic of M6


@pytest.fixture(scope="module")
def corn_first():
    """Corn is the first panel, so the slots of its edges are its own step ids."""
    return build_panels(
        [CORN, MORTALITY], adapter="cil_regionalization", names=["corn", "mortality"]
    )


def _walk_groups(group):
    def visit(item, dx, dy):
        if isinstance(item, Group):
            yield item, dx, dy
            for child in item.children:
                yield from visit(child, dx + item.dx, dy + item.dy)

    yield from visit(group, 0.0, 0.0)


def _corn_edges(scene) -> set[tuple[str, str]]:
    for g, _, _ in scene.walk():
        if isinstance(g, Group) and g.role == "panel" and g.data["panel"] == "corn":
            return {
                (e.data["from"], e.data["to"]) for e, _, _ in _walk_groups(g) if e.role == "edge"
            }
    raise AssertionError("no panel corn")


def test_m5_stack_attach_and_the_weight_share_have_their_own_words(recipes) -> None:
    found = _texts(recipes)
    for word in ("stack", "attach", "share", "quantiles"):
        assert word in found
    assert "join" not in found  # none of them is a [[join]] of the config
    assert "statistic" not in found
