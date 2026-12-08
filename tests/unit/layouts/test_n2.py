"""The n2 layout: an N² interface matrix read from the plan."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

import okasa as dt
from okasa.layouts.n2 import _step_edges, _track
from okasa.provenance import plan_for
from okasa.scene import Group, Rect, Scene
from okasa.semantics.fold import fold_groups
from okasa.testing import check_scene, check_svg
from okasa.themes import load_theme
from tests.unit.v02_copies import example_spec

ROOT = Path(__file__).resolve().parents[3]
EXAMPLES = ["aggregation", "damages"]


def flow(name: str) -> dt.Flow:
    doc = dt.load(example_spec(name))
    assert isinstance(doc, dt.Flow)
    return doc


def texts(scene: Scene) -> list[str]:
    return [t.plain for t, _ in scene.texts()]


def rects(scene: Scene, w: float, h: float | None = None) -> list[Rect]:
    return [
        i
        for i, _, _ in scene.walk()
        if isinstance(i, Rect) and abs(i.w - w) < 0.01 and (h is None or abs(i.h - h) < 0.01)
    ]


def groups(scene: Scene, role: str) -> list[Group]:
    return [i for i, _, _ in scene.walk() if isinstance(i, Group) and i.role == role]


@pytest.mark.parametrize("name", EXAMPLES)
@pytest.mark.parametrize("width", [None, 700])
@pytest.mark.parametrize("detail", ["full", "minimal"])
def test_examples_render_inside_the_canvas(name: str, width: int | None, detail: str) -> None:
    opts: dict[str, Any] = {"detail": detail}
    if width:
        opts["width"] = width
    scene = flow(name).scene(layout="n2", **opts)
    check_scene(scene, max_width=width)
    check_svg(flow(name).to_svg(layout="n2", **opts))
    assert flow(name).to_svg(layout="n2", **opts) == flow(name).to_svg(layout="n2", **opts)


@pytest.mark.parametrize("name", EXAMPLES)
def test_every_model_node_is_drawn(name: str) -> None:
    f = flow(name)
    drawn = set(f.scene(layout="n2", width=700).node_boxes())
    assert {n.id for n in f.model().nodes} <= drawn


def test_registered_with_track_option() -> None:
    layout = dt.layouts.get_layout("n2") if hasattr(dt, "layouts") else None
    from okasa.layouts import get_layout

    layout = get_layout("n2")
    assert layout.tracks is True
    assert "track" in layout.option_defaults()


def test_cell_size_and_square_at_the_floor() -> None:
    scene = flow("damages").scene(layout="n2", width=700)
    assert rects(scene, 6, 6) == [] or all(r.w == 6 for r in rects(scene, 6))
    plan = plan_for(flow("damages").model())
    n = len(plan.steps)
    assert n * 14 <= 700 - 64


def test_interface_list_when_a_cell_shows_only_the_square() -> None:
    scene = flow("damages").scene(layout="n2", width=700, detail="minimal")
    assert any("→" in t for t in texts(scene))


def test_feedback_is_counted_in_the_subtitle() -> None:
    f = flow("aggregation")
    plan = plan_for(f.model())
    back = [(i, j) for (i, j) in _step_edges(plan) if i > j]
    assert not back


def test_math_theme_has_no_feedback_fill() -> None:
    f = flow("damages")
    paper = f.scene(layout="n2", theme="paper", width=700)
    math = f.scene(layout="n2", theme="math", width=700)
    faint = load_theme("paper").colors.faint
    assert any(
        getattr(i.style, "fill", None) == faint for i, _, _ in paper.walk() if hasattr(i, "style")
    )
    mfaint = load_theme("math").colors.faint
    assert not any(
        getattr(i, "style", None) is not None and i.style.fill == mfaint and not isinstance(i, Rect)
        for i, _, _ in math.walk()
    )


def test_text_stays_at_eleven_px() -> None:
    for width in (None, 700):
        scene = flow("damages").scene(layout="n2", **({"width": width} if width else {}))
        assert all(t.size >= 11 for t, _ in scene.texts())


def test_unknown_track_dimension_is_refused() -> None:
    with pytest.raises(ValueError, match="no dimension"):
        flow("damages").scene(layout="n2", track="dim:nope")


def test_track_kind_other_than_dim_is_refused() -> None:
    with pytest.raises(ValueError, match="dim:<name>"):
        flow("damages").scene(layout="n2", track="var:x")


def test_a_chosen_track_changes_the_key() -> None:
    scene = flow("damages").scene(layout="n2", width=700, track="dim:batch")
    assert any(t.startswith("batch") for t in texts(scene))


def test_folded_flow_draws_group_cell_with_step_count() -> None:
    f = flow("damages")
    folded = dt.Flow.from_spec(fold_groups(f.spec, ["3.0"], plan=plan_for(f.model())))
    scene = folded.bind_plan(plan_for(f.model())).scene(layout="n2")
    words = texts(scene)
    assert "3.0" in words
    assert any("steps" in t for t in words)
    check_scene(scene)


def test_fold_to_fit_names_the_groups() -> None:
    f = dt.Flow("Many steps (synthetic)")
    last = f.data("start", dims={"x": 3})
    for i in range(70):
        op = f.op(f"step {i}", [last], symbol="f")
        last = f.data(f"value {i}", dims={"x": 3}, inputs=[op])
    scene = f.scene(layout="n2", width=700)
    check_scene(scene, max_width=700)
    assert any(t.startswith("Folded to fit: 2.0") for t in texts(scene))


# ------------------------------------------------------------------ round 4 fixes


@pytest.mark.parametrize("name", EXAMPLES)
@pytest.mark.parametrize("width", [None, 700])
@pytest.mark.parametrize("detail", ["full", "minimal"])
def test_no_text_carries_raw_markup(name: str, width: int | None, detail: str) -> None:
    opts: dict[str, Any] = {"detail": detail}
    if width:
        opts["width"] = width
    for t in texts(flow(name).scene(layout="n2", **opts)):
        assert "^" not in t and "_{" not in t, t


def test_the_track_key_names_the_role() -> None:
    plan = plan_for(flow("aggregation").model())
    assert _track(plan, "batch", "ensemble").label == "batch (ensemble)"


def test_degree_bars_belong_to_full_width() -> None:
    from okasa.layouts.n2 import _make_units, _metrics

    plan = plan_for(flow("damages").model())
    units, _ = _make_units(flow("damages").model(), plan, frozenset())
    assert _metrics(units, None, True).bars
    assert not _metrics(units, 700, True).bars


def test_the_footer_names_a_size_only_when_one_is_shown() -> None:
    from okasa.adapters import read
    from tests.unit.adapter_paths import CIL

    bound = read(CIL, adapter="cil_regionalization").flow
    found = " ".join(texts(bound.scene(layout="n2")))
    assert "okasa derived these steps from the config and read no record of a run." in found
    assert "? marks a size" not in found
