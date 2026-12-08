"""The index and feedback test of commutation, with the synthetic yield cap."""

from __future__ import annotations

from pathlib import Path

import pytest

import okasa
from okasa.provenance.build import concept_plan
from okasa.provenance.commute import commutation, computed_over
from okasa.provenance.model import PlanDocument, Step

ROOT = Path(__file__).resolve().parents[3]
CAP = ROOT / "tests" / "fixtures" / "flows" / "yield_cap.synthetic.yaml"


@pytest.fixture(scope="module")
def cap_plan() -> PlanDocument:
    return concept_plan(okasa.load(CAP).model())


def _steps(plan: PlanDocument) -> dict[str, Step]:
    return {s.id: s for s in plan.steps}


def test_the_cap_does_not_commute_with_the_spatial_sum(cap_plan: PlanDocument) -> None:
    """A maximum over regions fed back as a bound: feedback, so the orders differ."""
    s = _steps(cap_plan)
    for clip in ("clip_nocc", "clip_cc"):
        assert s[clip].operands == ["bound"]
        found = commutation(cap_plan, s[clip], s["apply"])
        assert found.glyph == "≠"
        assert found.reason == "B is computed from data over r"
        assert commutation(cap_plan, s["apply"], s[clip]) == found


def test_the_bound_is_computed_over_regions(cap_plan: PlanDocument) -> None:
    assert computed_over(cap_plan, "bound") == {"region"}
    assert computed_over(cap_plan, "effect") == {"region"}  # through the bound


def test_two_clips_come_before_the_difference(cap_plan: PlanDocument) -> None:
    """Both arms are capped, then differenced: the plan holds two clips, not one."""
    s = _steps(cap_plan)
    order = [x.id for x in cap_plan.steps]
    assert order.index("clip_nocc") < order.index("change")
    assert order.index("clip_cc") < order.index("change")
    assert s["change"].inputs == ["capped_cc", "capped_nocc"] or set(s["change"].inputs) == {
        "capped_cc",
        "capped_nocc",
    }


def test_a_difference_commutes_under_the_conditions_of_the_sum(cap_plan: PlanDocument) -> None:
    s = _steps(cap_plan)
    found = commutation(cap_plan, s["change"], s["apply"])
    assert found.glyph == "=" and found.conditions == ("same-missing",)


def test_window_mean_against_weights_is_conditional(cap_plan: PlanDocument) -> None:
    s = _steps(cap_plan)
    found = commutation(cap_plan, s["apply"], s["window_mean"])
    assert found.glyph == "=" and found.conditional
    assert found.conditions == ("same-missing",)


def test_a_quantile_does_not_commute_with_a_sum(cap_plan: PlanDocument) -> None:
    s = _steps(cap_plan)
    for other in ("apply", "window_mean"):
        found = commutation(cap_plan, s[other], s["quantiles"])
        assert found.glyph == "≠" and found.order_statistic


def test_a_factor_that_carries_the_summed_index_breaks_the_swap() -> None:
    """X_r F_r against a sum over r: F varies with r. Admitted as linear it would read =."""
    spec = {
        "schema_version": "0.6",
        "kind": "flow",
        "id": "factor",
        "title": "factor",
        "dimensions": {"region": {"symbol": "r"}, "target": {"symbol": "a", "role": "target"}},
        "nodes": [
            {"id": "x", "kind": "data", "dims": ["region"], "symbol": "X"},
            {"id": "f", "kind": "data", "dims": ["region"], "symbol": "F"},
            {"id": "w", "kind": "data", "dims": ["region", "target"], "symbol": "W"},
            {"id": "mul", "kind": "op", "concept": "transform", "commutes": "yes"},
            {"id": "xf", "kind": "data", "dims": ["region"]},
            {
                "id": "sum",
                "kind": "op",
                "concept": "contract",
                "transform": {"contract": {"region": "target"}},
            },
            {"id": "y", "kind": "data", "dims": ["target"]},
        ],
        "edges": [
            {"source": "x", "target": "mul", "port": "values"},
            {"source": "f", "target": "mul", "port": "factor"},
            {"source": "mul", "target": "xf"},
            {"source": "xf", "target": "sum", "port": "values"},
            {"source": "w", "target": "sum", "port": "weights"},
            {"source": "sum", "target": "y"},
        ],
    }
    from okasa.flow import Flow
    from okasa.spec.io import from_dict

    plan = concept_plan(Flow.from_spec(from_dict(spec)).model())
    s = _steps(plan)
    found = commutation(plan, s["mul"], s["sum"])
    assert found.glyph == "≠" and found.reason == "F varies with r"


def test_an_opaque_coupled_step_is_never_claimed(cap_plan: PlanDocument) -> None:
    s = _steps(cap_plan)
    coupled = s["change"].model_copy(update={"couples": ["region", "crop"]})
    assert commutation(cap_plan, coupled, s["apply"]).glyph == "?"


_SELECT = """
schema_version: '0.6'
kind: flow
id: select_by_data
title: A select decided by data (synthetic)
dimensions:
  region: {role: spatial, label: region, symbol: r}
  member: {role: ensemble, label: member, symbol: m}
  year: {role: time, label: year, symbol: t}
nodes:
  - {id: x, kind: data, label: Yields, dims: [region, member, year], symbol: Y}
  - {id: g, kind: data, label: Temperature, dims: [DECIDER], symbol: G}
  - {id: pick, kind: op, label: pick members, concept: select, COMMUTES
     transform: {select_by: {member: g}}}
  - {id: p, kind: data, label: Picked, dims: [region, member, year], symbol: P}
  - {id: sum_t, kind: op, label: sum over years, concept: contract, commutes: 'yes',
     transform: {reduce: [year]}}
  - {id: s, kind: data, label: Summed, dims: [region, member], symbol: S}
edges:
  - {source: x, target: pick}
  - {source: g, target: pick}
  - {source: pick, target: p}
  - {source: p, target: sum_t}
  - {source: sum_t, target: s}
"""


def _select_plan(decider: str, commutes: str = "") -> PlanDocument:
    import yaml

    from okasa.flow import Flow
    from okasa.spec.io import from_dict

    text = _SELECT.replace("DECIDER", decider).replace("COMMUTES", commutes)
    return concept_plan(Flow.from_spec(from_dict(yaml.safe_load(text))).model())


def test_a_select_decided_over_a_reduced_dimension_does_not_commute() -> None:
    plan = _select_plan("year", "commutes: 'yes',")
    s = _steps(plan)
    found = commutation(plan, s["pick"], s["sum_t"])
    assert (found.glyph, found.reason) == ("≠", "G varies with t")
    assert commutation(plan, s["sum_t"], s["pick"]) == found


def test_a_select_decided_by_an_array_without_that_dimension_commutes() -> None:
    plan = _select_plan("member", "commutes: 'yes',")
    s = _steps(plan)
    assert commutation(plan, s["pick"], s["sum_t"]).glyph == "="


def test_a_select_decided_by_data_with_no_declaration_is_unknown() -> None:
    plan = _select_plan("member")
    s = _steps(plan)
    assert s["pick"].commutes == "unknown"
    assert s["pick"].linear is None
    assert commutation(plan, s["pick"], s["sum_t"]).glyph == "?"
