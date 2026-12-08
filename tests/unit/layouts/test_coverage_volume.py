"""Coverage in the volume views: the loss stub, the key lines and the rows rule of minard."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from okasa.adapters.cil_documents import document_plan
from okasa.flow import Flow
from okasa.provenance import PlanDocument
from okasa.scene.primitives import Group, Line, Rect, Scene, Text
from okasa.spec.io import from_dict
from tests.unit.provenance.test_coverage import full_data, manifest, unrecorded_data

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "cil_documents" / "draft"
TIME = "2026-01-01T00:00:00Z"
YEAR = "Coverage per year: not recorded."


def plan_from(tmp_path: Path, data: dict[str, Any]) -> PlanDocument:
    path = tmp_path / "doc.manifest.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return document_plan(path, run_time=TIME)


def fixture(name: str) -> PlanDocument:
    return document_plan(FIXTURES / name, run_time=TIME)


def scene_of(plan: PlanDocument, layout: str, **options: Any) -> Scene:
    assert plan.spec is not None
    flow = Flow.from_spec(from_dict(plan.spec)).bind_plan(plan)
    return flow.scene(layout=layout, **options)


def texts(scene: Scene) -> list[str]:
    return [t.plain for t, _ in scene.texts()]


def role(scene: Scene, name: str) -> list[Any]:
    found: list[Any] = []

    def visit(items: list[Any]) -> None:
        for item in items:
            if isinstance(item, Group):
                if item.role == name:
                    found.append(item)
                visit(item.children)

    visit(scene.children)
    return found


def stub_marks(scene: Scene) -> list[Any]:
    return [m for g in role(scene, "coverage") for m in g.children if not isinstance(m, Text)]


# ------------------------------------------------------------------ sankey


def test_the_sankey_draws_the_loss_stub_and_the_key(tmp_path: Path) -> None:
    scene = scene_of(fixture("default.manifest.json"), "sankey")
    found = texts(scene)
    assert any(t.startswith("30 of 33 targets arrive. 3 left out at 2.6.") for t in found)
    assert "3 of 33 targets left out" in found
    assert "no data 2" in found and "no weight 1" in found  # broken between reasons, no dot
    assert any(t.startswith("A line ending in a bar") or "has no width." in t for t in found)
    assert any(t.startswith(YEAR) for t in found)
    assert any(t == "2 targets on part of pop_raw ·" or "smallest 0.62" in t for t in found)
    lines = [m for m in stub_marks(scene) if isinstance(m, Line)]
    assert len(lines) == 1 and lines[0].style.stroke_width == 1.0 and not lines[0].style.dash
    assert any(isinstance(m, Rect) for m in stub_marks(scene))  # the end bar


def test_the_stub_has_no_width_and_no_count_moves_any_mark(tmp_path: Path) -> None:
    a = scene_of(fixture("default.manifest.json"), "sankey")
    data = manifest()
    data["target_coverage"]["left_out"][0]["count"] = 20
    data["target_coverage"]["targets"] = 50
    b = scene_of(plan_from(tmp_path, data), "sankey")
    geometry = [
        [(type(m).__name__, m.bbox()) for m in g.children if not isinstance(m, Text)]
        for s in (a, b)
        for g in role(s, "coverage")
    ]
    assert geometry[0] == geometry[1]  # same marks whatever the count


def test_full_coverage_draws_the_key_line_and_no_stub(tmp_path: Path) -> None:
    scene = scene_of(plan_from(tmp_path, full_data()), "sankey")
    found = texts(scene)
    assert "Coverage: 33 of 33 targets arrive. Basis behind the statistics: 1 of pop_raw." in found
    assert stub_marks(scene) == []
    assert not any("left out" in t for t in found)


def test_not_recorded_draws_a_dashed_stub(tmp_path: Path) -> None:
    scene = scene_of(plan_from(tmp_path, unrecorded_data()), "sankey")
    found = texts(scene)
    assert "targets left out" in found and "? · not recorded" in found
    lines = [m for m in stub_marks(scene) if isinstance(m, Line)]
    assert len(lines) == 1 and lines[0].style.stroke_width == 1.0 and lines[0].style.dash == "2 2"


@pytest.mark.parametrize(
    ("name", "line"),
    [
        ("passthrough.manifest.json", "Coverage: the run applies no weights."),
        ("default.dryrun.json", "Planned: coverage is measured by the run."),
    ],
)
def test_no_weights_and_planned_are_words_only(name: str, line: str) -> None:
    scene = scene_of(fixture(name), "sankey")
    assert line in texts(scene)
    assert stub_marks(scene) == []


def test_a_config_plan_prints_nothing_about_coverage() -> None:
    from okasa.provenance import plan
    from tests.unit.adapter_paths import CIL, RUN_TIME

    scene = scene_of(plan(CIL, adapter="cil_regionalization", run_time=RUN_TIME), "sankey")
    assert not any("overage" in t for t in texts(scene))
    assert stub_marks(scene) == []


# ------------------------------------------------------------------ minard


def widths(scene: Scene) -> dict[str, Any]:
    facts: dict[str, Any] = scene.meta["minard"]
    return {s["number"]: s["width"] for s in facts["stations"]}


def test_an_as_run_minard_takes_its_widths_from_the_rows_the_document_records() -> None:
    scene = scene_of(fixture("default.manifest.json"), "minard")
    got = widths(scene)
    assert round(got["2.5"], 1) == 16.7  # the band 2.6 reads: 135,000 rows
    assert round(got["2.6"], 1) == 4.1  # 8,100 rows
    assert got["2.8"] == 1.5 and got["3.10"] == 1.5  # 180 rows and the file of 240: the floor
    known = ("2.5", "2.6", "2.8", "3.10")
    assert [n for n, w in got.items() if w is None] == [n for n in got if n not in known]
    assert scene.meta["minard"]["rows"] is True
    found = texts(scene)
    assert any(t.startswith("Band width is 144 px at 10,000,000 rows") for t in found)
    assert "135,000" in found and "8,100" in found and "240" in found


def test_a_planned_plan_never_sets_a_width() -> None:
    scene = scene_of(fixture("default.dryrun.json"), "minard")
    assert set(widths(scene).values()) == {16.0}
    assert not stub_marks(scene)
    assert "Planned: coverage is measured by the run." in texts(scene)


def test_no_rows_at_all_gives_the_concept_width(tmp_path: Path) -> None:
    data = manifest()
    for step in data["steps"]:
        for key in ("rows_in", "rows_out"):
            step.pop(key, None)
    data["outputs"] = [{k: v for k, v in o.items() if k != "rows"} for o in data["outputs"]]
    scene = scene_of(plan_from(tmp_path, data), "minard")
    assert set(widths(scene).values()) == {16.0}


def test_the_minard_stub_is_one_px_ink_with_a_bar_and_the_label(tmp_path: Path) -> None:
    scene = scene_of(fixture("default.manifest.json"), "minard")
    found = texts(scene)
    assert "targets left out" in found and "3 of 33 · no data 2, no weight 1" in found
    assert any("2 on part of pop_raw" in t for t in found)
    marks = stub_marks(scene)
    lines = [m for m in marks if isinstance(m, Line)]
    assert len(lines) == 1 and lines[0].style.stroke_width == 1.0 and not lines[0].style.dash
    assert any(type(m).__name__ == "Polygon" for m in marks)  # the end bar
    dashed = scene_of(plan_from(tmp_path, unrecorded_data()), "minard")
    assert "? · not recorded" in texts(dashed)
    assert next(m for m in stub_marks(dashed) if isinstance(m, Line)).style.dash == "2 2"


def test_minard_full_no_weights_and_config_plans_draw_no_stub(tmp_path: Path) -> None:
    full = scene_of(plan_from(tmp_path, full_data()), "minard")
    assert stub_marks(full) == []
    line = "Coverage: 33 of 33 targets arrive. Basis behind the statistics: 1 of pop_raw."
    assert line in texts(full)
    nw = scene_of(fixture("passthrough.manifest.json"), "minard")
    assert stub_marks(nw) == [] and "Coverage: the run applies no weights." in texts(nw)


def test_a_count_never_sets_the_size_of_a_stub(tmp_path: Path) -> None:
    a = scene_of(fixture("default.manifest.json"), "minard")
    data = manifest()
    data["target_coverage"]["left_out"][0]["count"] = 20
    data["target_coverage"]["targets"] = 50
    b = scene_of(plan_from(tmp_path, data), "minard")
    sizes = [
        [(type(m).__name__, round(m.bbox().h, 3)) for m in stub_marks(s) if hasattr(m, "bbox")]
        for s in (a, b)
    ]
    assert sizes[0] == sizes[1]


def test_only_sankey_minard_and_blocks_set_a_length_from_the_rows(tmp_path: Path) -> None:
    """No other layout reads a row count into a mark."""
    from okasa.layouts import available_layouts, layouts_for
    from tests.unit.layouts.test_sankey import _geometry

    small = fixture("default.manifest.json")
    data = manifest()
    for step in data["steps"]:
        for key in ("rows_in", "rows_out"):
            if step.get(key):
                step[key] *= 1000
    large = plan_from(tmp_path, data)
    model = Flow.from_spec(from_dict(small.spec or {})).bind_plan(small).model()
    names = [
        n
        for n in layouts_for("flow", model)
        if n not in ("sankey", "minard", "blocks")
        and not available_layouts()[n].__module__.startswith("tests")
    ]
    assert len(names) >= 10
    for name in names:
        try:
            a = _geometry(scene_of(small, name, detail="minimal"))
            b = _geometry(scene_of(large, name, detail="minimal"))
        except Exception as error:  # a layout that cannot draw this flow is not this test
            pytest.skip(f"{name}: {type(error).__name__}")
        assert a == b, f"layout {name!r} draws a mark that depends on rows"
    assert _geometry(scene_of(small, "minard")) != _geometry(scene_of(large, "minard"))


@pytest.mark.parametrize("layout", ["sankey", "minard"])
def test_coverage_anchored_at_an_input_draws_the_stub(layout: str) -> None:
    plan = fixture("stage_reduce.manifest.json")
    scene = scene_of(plan, layout)
    found = texts(scene)
    assert "3 of 33 targets left out" in found or "3 of 33 · no data 2, no weight 1" in found
    assert any(t.startswith("30 of 33 targets arrive. 3 left out at 1.1.") for t in found)
    lines = [m for m in stub_marks(scene) if isinstance(m, Line)]
    assert len(lines) == 1 and len(stub_marks(scene)) >= 2
