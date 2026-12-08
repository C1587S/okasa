"""A spec states completeness by hand, as an adapter does."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

import okasa
from okasa.flow import Flow
from okasa.provenance.build import concept_plan
from okasa.spec.io import from_dict

ROOT = Path(__file__).resolve().parents[3]
GAP = "The topography was made by steps this spec does not show."


def _spec(plan: dict[str, Any] | None, producers: bool = False) -> dict[str, Any]:
    nodes: list[dict[str, Any]] = [
        {"id": "topo", "kind": "data", "dims": ["x"], "symbol": "B"},
        {"id": "run", "kind": "op", "op": "run the solver", "transform": {"unknown": True}},
        {"id": "out", "kind": "data", "dims": ["x"], "symbol": "Q"},
    ]
    if producers:
        nodes[0]["produced_by"] = [{"title": "made-up terrain", "by": "synthetic script"}]
    return {
        "schema_version": "0.6",
        "kind": "flow",
        "id": "by_hand",
        "title": "Spec with a stated completeness (synthetic)",
        "dimensions": {"x": {"symbol": "x"}},
        "meta": {"plan": plan} if plan is not None else {},
        "nodes": nodes,
        "edges": [
            {"source": "topo", "target": "run"},
            {"source": "run", "target": "out"},
        ],
    }


def _plan(plan: dict[str, Any] | None, **kw: bool) -> Any:
    return concept_plan(Flow.from_spec(from_dict(_spec(plan, **kw))).model())


def test_a_spec_that_states_nothing_keeps_complete_null() -> None:
    plan = _plan(None)
    assert plan.complete is None and plan.gaps == []
    assert "complete" not in plan.text().splitlines()[0]
    assert "incomplete" not in plan.text()


def test_a_spec_can_state_that_it_is_complete() -> None:
    plan = _plan({"complete": True, "gaps": []})
    assert plan.complete is True and plan.gaps == []
    assert json.loads(plan.to_json())["format_version"] == 1
    assert plan.text().splitlines()[0].endswith("complete")


@pytest.mark.parametrize("kind", ["upstream", "not-modelled", "unknown-op", "unknown-key"])
def test_a_spec_gap_of_each_kind_is_kept(kind: str) -> None:
    plan = _plan({"complete": False, "gaps": [{"kind": kind, "step": "topo", "text": GAP}]})
    assert plan.complete is False
    assert [(g.kind, g.step, g.text) for g in plan.gaps] == [(kind, "topo", GAP)]
    assert GAP in plan.text() and "incomplete, 1 gap" in plan.text()


def test_gaps_without_complete_make_the_plan_incomplete() -> None:
    plan = _plan({"gaps": [{"kind": "upstream", "step": "topo", "text": GAP}]})
    assert plan.complete is False and len(plan.gaps) == 1


def test_complete_true_with_a_gap_is_incomplete() -> None:
    plan = _plan({"complete": True, "gaps": [{"kind": "upstream", "text": GAP}]})
    assert plan.complete is False


def test_a_spec_gap_names_a_step_of_the_plan() -> None:
    with pytest.raises(ValueError, match="names step 'nowhere'"):
        _plan({"complete": False, "gaps": [{"kind": "upstream", "step": "nowhere", "text": GAP}]})


def test_a_spec_gap_has_a_kind_and_a_text() -> None:
    with pytest.raises(ValueError, match="kind and a text"):
        _plan({"complete": False, "gaps": [{"step": "topo"}]})
    with pytest.raises(ValueError, match="true or false"):
        _plan({"complete": "yes", "gaps": []})


def test_a_producer_of_a_data_node_reaches_the_plan() -> None:
    plan = _plan({"complete": True, "gaps": []}, producers=True)
    step = next(s for s in plan.steps if s.id == "topo")
    assert [p.title for p in step.produced_by] == ["made-up terrain"]
    assert "made before the tool: made-up terrain" in plan.text()


def test_the_flow_api_states_it() -> None:
    flow = okasa.Flow("By the API (synthetic)", id="by_api")
    topo = flow.data("Topography", dims=["x"], id="topo")
    run = flow.op("Run", inputs=[topo], id="run", unknown=True)
    flow.data("Result", dims=["x"], inputs=[run], id="out")
    flow.completeness(False, [{"kind": "upstream", "step": "topo", "text": GAP}])
    plan = concept_plan(flow.model())
    assert plan.complete is False and plan.gaps[0].text == GAP


def test_an_incomplete_synthetic_spec_is_marked_in_the_figure() -> None:
    spec = _spec({"gaps": [{"kind": "upstream", "step": "topo", "text": GAP}]}, producers=True)
    flow = Flow.from_spec(from_dict(spec))
    plan = concept_plan(flow.model())
    assert plan.complete is False
    assert [(g.kind, g.step) for g in plan.gaps] == [("upstream", "topo")]
    assert "INCOMPLETE" in okasa.render_svg(flow.spec, layout="lanes")


def test_the_dscim_example_is_complete_in_every_export() -> None:
    from okasa.provenance.model import PlanDocument
    from okasa.provenance.rocrate import rocrate_metadata

    path = ROOT / "tests" / "fixtures" / "adapters" / "dscim" / "plan.inspect.synthetic.json"
    plan = PlanDocument.model_validate_json(path.read_text(encoding="utf-8"))
    assert plan.complete is True and plan.format_version == 1
    assert "complete" in plan.text().splitlines()[0]
    assert "Complete: the plan states every step" in json.dumps(rocrate_metadata(plan))
    pytest.importorskip("prov")
    from okasa.provenance.prov import to_prov

    tool = plan.tool.model_copy(update={"version": "0000000"})
    record = to_prov(plan.model_copy(update={"tool": tool}))
    assert "okasa:complete" in record.serialize(format="json")
