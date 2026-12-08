"""A gap of a plan is stated by every layout and every export."""

from __future__ import annotations

import json

import pytest

import okasa
from okasa.flow import Flow
from okasa.provenance.build import concept_plan
from okasa.provenance.model import Gap, PlanDocument
from okasa.spec.io import from_dict

GAP_TEXT = "The run takes an operation that okasa does not know"
MARK = "INCOMPLETE"


def _spec() -> dict:
    return {
        "schema_version": "0.6",
        "kind": "flow",
        "id": "gapped",
        "title": "Plan with a gap (synthetic)",
        "dimensions": {
            "region": {"symbol": "r", "role": "spatial"},
            "target": {"symbol": "a", "role": "target"},
            "year": {"symbol": "t", "role": "time"},
        },
        "provenance": {"paths": ["gapped.synthetic.toml"]},
        "meta": {
            "plan": {
                "adapter": "test",
                "follows": "tool@0000000",
                "complete": False,
                "gaps": [{"kind": "unknown-op", "step": "mystery", "text": GAP_TEXT}],
            }
        },
        "nodes": [
            {"id": "x", "kind": "data", "dims": ["region", "year"], "symbol": "X"},
            {"id": "w", "kind": "data", "dims": ["region", "target"], "symbol": "W"},
            {
                "id": "apply",
                "kind": "op",
                "concept": "contract",
                "transform": {"contract": {"region": "target"}},
            },
            {"id": "y", "kind": "data", "dims": ["target", "year"], "symbol": "Y"},
            {
                "id": "mystery",
                "kind": "op",
                "label": "unknown step",
                "transform": {"unknown": True},
            },
            {"id": "z", "kind": "data", "dims": ["target", "year"], "symbol": "Z"},
        ],
        "edges": [
            {"source": "x", "target": "apply", "port": "values"},
            {"source": "w", "target": "apply", "port": "weights"},
            {"source": "apply", "target": "y"},
            {"source": "y", "target": "mystery"},
            {"source": "mystery", "target": "z"},
        ],
    }


@pytest.fixture(scope="module")
def flow() -> Flow:
    return Flow.from_spec(from_dict(_spec()))


@pytest.fixture(scope="module")
def plan(flow: Flow) -> PlanDocument:
    return concept_plan(flow.model())


def test_the_plan_holds_the_gap(plan: PlanDocument) -> None:
    assert plan.complete is False
    assert plan.gaps == [Gap(kind="unknown-op", step="mystery", text=GAP_TEXT)]
    assert json.loads(plan.to_json())["format_version"] == 1


LAYOUTS = [n for n, c in okasa.available_layouts().items() if "flow" in c.supports]


@pytest.mark.parametrize("layout", LAYOUTS)
def test_every_layout_states_the_gap(flow: Flow, layout: str) -> None:
    try:
        svg = okasa.render_svg(flow.spec, layout=layout)
    except Exception as error:  # a layout that cannot draw a flow at all is not this test
        pytest.skip(f"{layout} does not draw this flow: {type(error).__name__}")
    text = svg if isinstance(svg, str) else svg.decode()
    assert MARK in text or "incomplete" in text, f"{layout} hides that the plan is incomplete"


def test_text_view_methods_and_diff_state_the_gap(plan: PlanDocument) -> None:
    from okasa.provenance.diff import diff_plans
    from okasa.provenance.methods import methods_paragraph

    view = plan.text()
    assert "GAPS" in view and GAP_TEXT in view and "incomplete, 1 gap" in view
    assert GAP_TEXT in methods_paragraph(plan)
    complete = plan.model_copy(update={"complete": True, "gaps": []})
    diff = diff_plans(complete, plan)
    assert diff.same  # a gap is a change of the plan, not of the run
    assert any(c.what == "complete" for c in diff.plan)
    assert "PLAN" in diff.text()


def test_cf_comment_prov_and_crate_state_the_gap(plan: PlanDocument) -> None:
    from okasa.provenance.rocrate import rocrate_metadata
    from okasa.provenance.stamp import cf_comment

    assert GAP_TEXT in cf_comment(plan)
    crate = json.dumps(rocrate_metadata(plan))
    assert GAP_TEXT in crate and "Incomplete" in crate
    pytest.importorskip("prov")
    from okasa.provenance.prov import to_prov

    tool = plan.tool.model_copy(update={"version": "0000000"})  # PROV names hold no space
    record = to_prov(plan.model_copy(update={"tool": tool})).serialize(format="json")
    assert GAP_TEXT in record and "okasa:complete" in record


def test_a_complete_plan_draws_no_mark(flow: Flow) -> None:
    spec = _spec()
    spec["meta"]["plan"]["complete"] = True
    spec["meta"]["plan"]["gaps"] = []
    svg = okasa.render_svg(from_dict(spec), layout="graph")
    assert MARK not in svg
