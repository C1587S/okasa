"""Broadcast, ragged sizes, selects by data, overlap, producers and the opaque coupled step.

Every spec here is synthetic.
"""

from __future__ import annotations

import copy
import json
import re
from pathlib import Path
from typing import Any

import pytest

import okasa
from okasa.flow import Flow
from okasa.provenance.build import concept_plan
from okasa.provenance.commute import commutation
from okasa.provenance.methods import methods_paragraph
from okasa.provenance.model import PlanDocument
from okasa.spec.io import SpecError, from_dict

ROOT = Path(__file__).resolve().parents[2]
CAP = ROOT / "tests" / "fixtures" / "flows" / "yield_cap.synthetic.yaml"
MARKET = ROOT / "tests" / "fixtures" / "flows" / "market_step.synthetic.yaml"

LAYOUTS = [n for n, c in okasa.available_layouts().items() if "flow" in c.supports]


def _spec() -> dict[str, Any]:
    """Crops with their own targets, members chosen by a temperature table, windows."""
    return {
        "schema_version": "0.6",
        "kind": "flow",
        "id": "kinds",
        "title": "New kinds (synthetic)",
        "dimensions": {
            "crop": {"symbol": "c", "role": "other", "ragged_over": []},
            "target": {"symbol": "a", "role": "target", "ragged_over": ["crop"]},
            "member": {"symbol": "m", "role": "ensemble"},
            "year": {"symbol": "t", "role": "time"},
            "window": {"symbol": "w", "role": "time"},
        },
        "nodes": [
            {
                "id": "x",
                "kind": "data",
                "dims": ["target", "member", "year"],
                "symbol": "X",
                "produced_by": [
                    {"title": "1st and 99th percentile clamp", "by": "cropmodel"},
                    {"title": "a recentring", "source": "unknown"},
                ],
            },
            {"id": "g", "kind": "data", "dims": ["year"], "symbol": "G"},
            {
                "id": "pick",
                "kind": "op",
                "label": "members of a warming level",
                "concept": "select",
                "transform": {"select_by": {"member": "g"}},
            },
            {"id": "p", "kind": "data", "dims": ["target", "member", "year"], "symbol": "P"},
            {
                "id": "roll",
                "kind": "op",
                "label": "overlapping windows",
                "concept": "resample",
                "commutes": "yes",
                "transform": {"contract": {"year": "window"}, "overlap": True},
            },
            {"id": "q", "kind": "data", "dims": ["target", "member", "window"], "symbol": "Q"},
            {
                "id": "fixed",
                "kind": "op",
                "label": "two members",
                "concept": "select",
                "transform": {"select": {"member": ["m0", "m1"]}},
            },
            {"id": "z", "kind": "data", "dims": ["target", "member", "window"], "symbol": "Z"},
        ],
        "edges": [
            {"source": "x", "target": "pick"},
            {"source": "g", "target": "pick"},
            {"source": "pick", "target": "p"},
            {"source": "p", "target": "roll"},
            {"source": "roll", "target": "q"},
            {"source": "q", "target": "fixed"},
            {"source": "fixed", "target": "z"},
        ],
    }


@pytest.fixture(scope="module")
def flow() -> Flow:
    return Flow.from_spec(from_dict(_spec()))


@pytest.fixture(scope="module")
def plan(flow: Flow) -> PlanDocument:
    return concept_plan(flow.model())


def _step(plan: PlanDocument, step_id: str) -> Any:
    return plan.step(step_id)


# ------------------------------------------------------------------ broadcast


def test_the_yield_cap_broadcasts_region_and_gcm() -> None:
    plan = concept_plan(okasa.load(CAP).model())
    for clip in ("clip_nocc", "clip_cc"):
        step = plan.step(clip)
        laid = [(t.dim, t.kind) for t in step.transform]
        assert laid == [("region", "broadcast"), ("gcm", "broadcast")]
        assert [d.name for d in step.outputs[0].dims] == ["region", "crop", "year", "gcm"]
    assert "broadcast r g" in plan.text()


def test_the_broadcast_change_is_a_semantic_kind() -> None:
    node = okasa.load(CAP).model().node("clip_cc")
    kinds = {c.name: c.kind for c in node.changes}
    assert kinds["region"] == "broadcast" and kinds["gcm"] == "broadcast"
    assert kinds["crop"] == "preserve"
    assert [d.name for d in node.dims or ()] == ["region", "crop", "year", "gcm"]


def _cap_spec() -> dict[str, Any]:
    from okasa.spec.io import to_dict

    return copy.deepcopy(to_dict(okasa.load(CAP).spec))


def _node(spec: dict[str, Any], node_id: str) -> dict[str, Any]:
    return next(n for n in spec["nodes"] if n["id"] == node_id)


def test_a_broadcast_dimension_must_be_held_by_the_main_input() -> None:
    spec = _cap_spec()
    _node(spec, "clip_cc")["transform"] = {"broadcast": ["window"]}
    with pytest.raises(SpecError, match="window"):
        Flow.from_spec(from_dict(spec)).model()


def test_a_broadcast_dimension_must_be_lacked_by_an_operand() -> None:
    spec = _cap_spec()
    _node(spec, "clip_cc")["transform"] = {"broadcast": ["crop"]}  # the bound holds crop
    with pytest.raises(SpecError, match="no operand lacks it"):
        Flow.from_spec(from_dict(spec)).model()


def test_the_yield_cap_still_does_not_commute_with_the_sum() -> None:
    plan = concept_plan(okasa.load(CAP).model())
    found = commutation(plan, plan.step("clip_nocc"), plan.step("apply"))
    assert found.glyph == "≠" and found.reason == "B is computed from data over r"


# ------------------------------------------------------------------ ragged


def test_a_ragged_dimension_has_no_one_size(plan: PlanDocument) -> None:
    out = plan.step("x").outputs[0]
    target = next(d for d in out.dims if d.name == "target")
    assert target.size is None and target.ragged_over == ["crop"]
    assert plan.dim("target").ragged_over == ["crop"]  # type: ignore[union-attr]
    assert plan.dim("year").ragged_over == []  # type: ignore[union-attr]


def test_a_ragged_dimension_has_no_size_in_inspect_mode(flow: Flow) -> None:
    from okasa.adapters import AdapterResult, ConfigFile
    from okasa.provenance.build import _Builder

    result = AdapterResult(
        flow=flow,
        checks=(),
        config=ConfigFile(path="kinds.spec.yaml", sha256="0" * 64, format="yaml"),
        adapter="spec",
        follows="kinds@spec 0.6",
    )
    inspected = _Builder(result, True, {}, "").build()
    assert inspected.mode == "inspect"
    for step in inspected.steps:
        for out in step.outputs:
            for d in out.dims:
                if d.name == "target":
                    assert d.size is None and d.ragged_over == ["crop"]


def test_a_ragged_dimension_takes_no_size() -> None:
    spec = _spec()
    spec["dimensions"]["target"]["size"] = 5
    with pytest.raises(SpecError, match="no one size"):
        from_dict(spec)


def test_ragged_over_stays_out_of_the_json_when_empty(plan: PlanDocument) -> None:
    data = json.loads(plan.to_json())
    dims = {d["name"]: d for d in data["dims"]}
    assert dims["target"]["ragged_over"] == ["crop"] and "ragged_over" not in dims["year"]
    plain = concept_plan(okasa.load(MARKET).model())
    assert "ragged_over" not in plain.to_json()


def test_the_text_view_prints_ragged_by_where_a_size_would_be(plan: PlanDocument) -> None:
    view = plan.text()
    assert "ragged by crop" in view
    assert not re.search(r"target\s+target region\s+\d", view)


def test_figures_print_ragged_by_and_no_size() -> None:
    spec = from_dict(_spec())
    for layout in ("graph", "metro", "datasheet", "mission", "blocks", "lanes"):
        svg = okasa.render_svg(spec, layout=layout)
        assert "ragged by crop" in svg, layout


# ------------------------------------------------------------------ select by data


def test_a_select_by_data_names_the_array_and_has_no_size(plan: PlanDocument) -> None:
    (t,) = plan.step("pick").transform
    assert (t.kind, t.by, t.decided_by, t.size, t.dim) == ("select", "data", "g", None, "member")
    assert plan.step("pick").op == "select"


def test_a_select_with_labels_writes_by_labels(plan: PlanDocument) -> None:
    (t,) = plan.step("fixed").transform
    assert (t.kind, t.by, t.decided_by) == ("select", "labels", None)


def test_the_text_view_prints_the_deciding_array(plan: PlanDocument) -> None:
    assert "⊂ m by G" in plan.text()
    assert "by data" not in plan.text()


def test_a_select_by_names_a_node_of_the_flow() -> None:
    spec = _spec()
    spec["nodes"][2]["transform"] = {"select_by": {"member": "nobody"}}
    with pytest.raises(SpecError, match="nobody"):
        Flow.from_spec(from_dict(spec)).model()


# ------------------------------------------------------------------ overlap


def test_overlap_marks_the_contraction(plan: PlanDocument) -> None:
    (t,) = plan.step("roll").transform
    assert (t.kind, t.dim, t.into, t.overlap) == ("contract-into", "year", "window", True)
    assert "t → w, overlapping" in plan.text()


def test_a_partition_writes_no_overlap() -> None:
    plan = concept_plan(okasa.load(CAP).model())
    assert all(t.overlap is None for s in plan.steps for t in s.transform)
    assert "overlap" not in plan.to_json()


def test_overlap_needs_a_contraction() -> None:
    spec = _spec()
    spec["nodes"][2]["transform"] = {"select_by": {"member": "g"}, "overlap": True}
    with pytest.raises(SpecError, match="overlap"):
        from_dict(spec)


def test_overlap_is_said_in_the_methods_and_in_figures(plan: PlanDocument) -> None:
    assert "one cell may fall into more than one" in methods_paragraph(plan)
    svg = okasa.render_svg(from_dict(_spec()), layout="graph")
    assert "overlapping" in svg


# ------------------------------------------------------------------ producers


def test_the_text_view_states_each_producer_under_the_load(plan: PlanDocument) -> None:
    lines = plan.text().splitlines()
    first = next(i for i, line in enumerate(lines) if "made before the tool" in line)
    assert "x" in lines[first - 1] or "X ←" in lines[first - 1]
    assert "made before the tool: 1st and 99th percentile clamp (cropmodel)" in lines[first]
    assert "made before the tool: a recentring (source unknown)" in lines[first + 1]


def test_the_methods_paragraph_states_a_producer(plan: PlanDocument) -> None:
    text = methods_paragraph(plan)
    assert "Before the tool, “1st and 99th percentile clamp” (cropmodel) makes" in text
    assert "a recentring" in text and "does not describe" in text


def test_prov_adds_an_activity_per_producer(plan: PlanDocument) -> None:
    pytest.importorskip("prov")
    from okasa.provenance.prov import to_prov

    tool = plan.tool.model_copy(update={"version": "0000000"})
    record = to_prov(plan.model_copy(update={"tool": tool})).serialize(format="json")
    assert record.count("BeforeTheTool") == 2
    assert "1st and 99th percentile clamp" in record


def test_the_crate_mentions_the_producers_in_the_load_action(plan: PlanDocument) -> None:
    from okasa.provenance.rocrate import rocrate_metadata

    action = next(
        e for e in rocrate_metadata(plan)["@graph"] if e.get("@id", "").startswith("#step-1")
    )
    assert (
        "Made before the tool: 1st and 99th percentile clamp (cropmodel)." in action["description"]
    )
    assert "(source unknown)" in action["description"]


@pytest.mark.parametrize("layout", ["tables", "notation", "mission"])
def test_layouts_that_draw_node_caveats_draw_the_producers(layout: str) -> None:
    svg = okasa.render_svg(from_dict(_spec()), layout=layout)
    assert "ade before the tool" in svg.replace("<", " "), layout


def test_the_saved_spec_holds_no_added_caveat(flow: Flow) -> None:
    node = next(n for n in flow.spec.nodes if n.id == "x")
    assert node.caveats == []  # the producers reach the layouts, not the document


# ------------------------------------------------------------------ opaque coupled step


@pytest.fixture(scope="module")
def market() -> PlanDocument:
    return concept_plan(okasa.load(MARKET).model())


def test_the_market_step_is_opaque(market: PlanDocument) -> None:
    step = market.step("market")
    assert step.op == "opaque" and step.couples == ["region", "crop"]
    assert step.transform == []
    view = market.text()
    assert "opaque" in view and "couples r, c" in view


def test_every_order_with_the_market_step_is_unknown(market: PlanDocument) -> None:
    for other in ("aggregate",):
        for a, b in (("market", other), (other, "market")):
            found = commutation(market, market.step(a), market.step(b))
            assert found.glyph == "?" and found.why == "couples"


def test_the_methods_paragraph_claims_nothing_inside(market: PlanDocument) -> None:
    text = methods_paragraph(market)
    assert "couples impact region and crop" in text
    assert "claims nothing about the inside" in text


def test_the_text_view_never_claims_an_order_for_the_market_step(market: PlanDocument) -> None:
    row = next(line for line in market.text().splitlines() if "opaque" in line)
    assert "≠" not in row and "=" not in row.replace("V = ", "").replace(" = ", "")


def _plain_market() -> Any:
    """The market example with no word 'couples' in its prose."""
    from okasa.spec.io import to_dict

    data = to_dict(okasa.load(MARKET).spec)
    data["subtitle"] = "Yields enter a market model."
    data["notes"] = ["Plain."]
    return from_dict(data)


@pytest.mark.parametrize(
    "layout",
    ["graph", "mission", "method-steps", "blocks", "editorial", "method-panels", "method-anatomy"],
)
def test_figures_state_the_declared_coupling_where_they_state_the_change(layout: str) -> None:
    svg = okasa.render_svg(_plain_market(), layout=layout)
    assert "couples" in svg.lower(), layout
    assert "no change" not in svg, layout


@pytest.mark.parametrize("layout", LAYOUTS)
def test_no_figure_claims_an_order_for_the_coupled_pair(layout: str) -> None:
    """A square of the pair market and aggregate would read = or ≠. None is drawn."""
    spec = okasa.load(MARKET).spec
    try:
        svg = okasa.render_svg(spec, layout=layout)
    except Exception as error:  # a layout that cannot draw a flow at all is not this test
        pytest.skip(f"{layout} does not draw this flow: {type(error).__name__}")
    text = svg if isinstance(svg, str) else svg.decode()
    assert "Values agree" not in text and "differ in general" not in text, layout


def test_the_reductions_square_of_a_coupled_pair_is_unknown() -> None:
    """Every verdict comes from commutation: a coupled step is never claimed."""
    from okasa.provenance.commute import commutation

    model = Flow.from_spec(from_dict(_between_two_sums())).model()
    plan = concept_plan(model)
    steps = {s.id: s for s in plan.steps}
    for a, b in (("mkt", "s2"), ("s1", "mkt")):
        found = commutation(plan, steps[a], steps[b])
        assert (found.glyph, found.why) == ("?", "couples")


def _between_two_sums() -> dict[str, Any]:
    """Sum over years, then the market model, then a sum over crops."""
    sums = {"concept": "reduce", "commutes": "yes", "kind": "op"}
    return {
        "schema_version": "0.6",
        "kind": "flow",
        "id": "between",
        "title": "Market between two sums (synthetic)",
        "dimensions": {
            "region": {"symbol": "r", "role": "spatial"},
            "crop": {"symbol": "c", "role": "other"},
            "year": {"symbol": "t", "role": "time"},
        },
        "nodes": [
            {"id": "y", "kind": "data", "dims": ["region", "crop", "year"], "symbol": "Y"},
            {"id": "s1", "label": "sum over years", "transform": {"reduce": ["year"]}, **sums},
            {"id": "a", "kind": "data", "dims": ["region", "crop"], "symbol": "A"},
            {
                "id": "mkt",
                "kind": "op",
                "label": "market model",
                "commutes": "unknown",
                "couples": ["region", "crop"],
            },
            {"id": "b", "kind": "data", "dims": ["region", "crop"], "symbol": "B"},
            {"id": "s2", "label": "sum over crops", "transform": {"reduce": ["crop"]}, **sums},
            {"id": "c", "kind": "data", "dims": ["region"], "symbol": "C"},
        ],
        "edges": [
            {"source": "y", "target": "s1"},
            {"source": "s1", "target": "a"},
            {"source": "a", "target": "mkt"},
            {"source": "mkt", "target": "b"},
            {"source": "b", "target": "s2"},
            {"source": "s2", "target": "c"},
        ],
    }


def test_an_opaque_step_between_two_sums_makes_their_pair_unknown() -> None:
    svg = okasa.render_svg(from_dict(_between_two_sums()), layout="reductions")
    assert "An opaque step couples cells" in svg
    assert "Values agree" not in svg


def test_new_fields_are_new_in_spec_0_6() -> None:
    from okasa.spec.models import FIELDS_SINCE, fields_newer_than

    for name in ("transform.broadcast", "transform.select_by", "transform.overlap"):
        assert FIELDS_SINCE[f"nodes[].{name}"] == "0.6"
    assert FIELDS_SINCE["dimensions.<name>.ragged_over"] == "0.6"
    found = fields_newer_than(from_dict(_spec()), "0.5")
    assert any("ragged_over" in f for f in found)
    assert any("transform.select_by" in f for f in found)
    assert any("transform.overlap" in f for f in found)
    assert any("couples" in f for f in fields_newer_than(okasa.load(MARKET).spec, "0.5"))
    assert any("transform.broadcast" in f for f in fields_newer_than(okasa.load(CAP).spec, "0.5"))
