"""A plan bound to a flow, and the concept plan of a bare spec."""

from __future__ import annotations

from pathlib import Path

import pytest

import okasa as dt
from okasa.provenance import concept_plan, plan, plan_for
from okasa.spec import SpecError
from tests.unit.provenance.conftest import CIL, ROOT, RUN_TIME

SPEC = ROOT / "examples" / "quickstart" / "spec.yaml"


def test_concept_plan_of_a_spec_is_stable() -> None:
    flow = dt.load(SPEC)
    first, second = concept_plan(flow.model()), concept_plan(flow.model())
    assert first == second
    assert first.tool.adapter == "spec" and first.mode == "concept" and first.run_time == ""
    assert first.steps[0].number == "1.1" and first.groups[0].title == "INGEST"


def test_plan_for_prefers_the_bound_plan(tmp_path: Path) -> None:
    document = plan(CIL, adapter="cil_regionalization", run_time=RUN_TIME)
    flow = dt.Flow.from_spec(dt.load(SPEC).spec)
    assert flow.plan is None
    assert plan_for(flow.model()).tool.adapter == "spec"
    flow.bind_plan(document)
    assert flow.model().plan is document
    assert plan_for(flow.model()) is document
    path = tmp_path / "plan.json"
    path.write_text(document.to_json(), encoding="utf-8")
    assert flow.bind_plan(path).plan == document
    assert flow.bind_plan(None).plan is None


def test_bind_plan_refuses_a_file_without_one(tmp_path: Path) -> None:
    path = tmp_path / "empty.json"
    path.write_text("{}", encoding="utf-8")
    with pytest.raises(SpecError, match="holds no okasa plan"):
        dt.Flow("x (synthetic)").bind_plan(path)


def test_stated_groups_and_levels_win() -> None:
    flow = dt.Flow("Levels (synthetic)")
    x = flow.data("x", dims=["r"], level="D1")
    agg = flow.op("agg", [x], contract={"r": "a"}, group="2.0", group_title="Aggregate")
    flow.data("y", inputs=[agg], level="D2")
    document = plan_for(flow.model())
    steps = {s.id: s for s in document.steps}
    assert set(steps) == {"x", "agg"}, steps
    assert steps["x"].number == "1.1" and steps["x"].level == "D1"
    assert steps["agg"].number == "2.1" and steps["agg"].group_title == "AGGREGATE"
    assert steps["agg"].level == "D2"
    assert [g.title for g in document.groups] == ["INGEST", "AGGREGATE"]
