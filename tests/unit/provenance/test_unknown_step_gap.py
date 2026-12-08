"""A step the spec marks unknown, with no output dimensions, makes the plan incomplete."""

from __future__ import annotations

from typing import Any

import pytest

from okasa.flow import Flow
from okasa.provenance.build import concept_plan
from okasa.spec.io import from_dict


def _spec(plan: dict[str, Any] | None, out_dims: list[str] | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {"id": "out", "kind": "data", "symbol": "Q"}
    if out_dims is not None:
        out["dims"] = out_dims
    return {
        "schema_version": "0.6",
        "kind": "flow",
        "id": "unknown_step",
        "title": "A step nobody described (synthetic)",
        "dimensions": {"x": {"symbol": "x"}},
        "meta": {"plan": plan} if plan is not None else {},
        "nodes": [
            {"id": "src", "kind": "data", "dims": ["x"], "symbol": "B"},
            {"id": "run", "kind": "op", "op": "run it", "transform": {"unknown": True}},
            out,
        ],
        "edges": [{"source": "src", "target": "run"}, {"source": "run", "target": "out"}],
    }


def _plan(plan: dict[str, Any] | None, out_dims: list[str] | None = None) -> Any:
    return concept_plan(Flow.from_spec(from_dict(_spec(plan, out_dims))).model())


def test_an_unknown_step_adds_a_gap_when_the_spec_states_nothing() -> None:
    plan = _plan(None)
    assert plan.complete is False
    assert [(g.kind, g.step) for g in plan.gaps] == [("unknown-op", "run")]
    assert plan.gaps[0].text == "The spec does not say what this step does to the dimensions."


def test_a_spec_that_says_complete_stays_incomplete_and_the_gap_says_why() -> None:
    plan = _plan({"complete": True})
    assert plan.complete is False
    assert "says the plan is complete" in plan.gaps[0].text


def test_a_gap_the_spec_states_on_the_step_is_kept_alone() -> None:
    stated = {"complete": False, "gaps": [{"step": "run", "kind": "unknown-op", "text": "Mine."}]}
    plan = _plan(stated)
    assert [g.text for g in plan.gaps] == ["Mine."]


def test_declared_output_dims_make_no_gap() -> None:
    plan = _plan(None, out_dims=["x"])
    assert plan.complete is None and plan.gaps == []


@pytest.mark.parametrize("layout", ["lanes", "graph", "prov", "sankey"])
def test_a_figure_marks_the_plan_incomplete(layout: str) -> None:
    flow = Flow.from_spec(from_dict(_spec(None)))
    svg = flow.to_svg(None, layout)
    assert "INCOMPLETE" in svg
    assert "does not say what this step does" in svg
