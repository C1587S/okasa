"""Audit of phase 8 (v0.9 features) against what each view states.

Each test is one defect found by the audit and is marked ``xfail(strict=True)``. When an
engineer fixes the defect the test passes, strict mode reports it, and the marker goes.
Every spec here is synthetic.
"""

from __future__ import annotations

import html
import json
import re
from pathlib import Path
from typing import Any

import pytest
import yaml

import okasa
from okasa.flow import Flow
from okasa.provenance.build import concept_plan
from okasa.provenance.commute import commutation
from okasa.provenance.diff import diff_plans
from okasa.provenance.diff_text import render_diff
from okasa.spec.io import from_dict

ROOT = Path(__file__).resolve().parents[2]
MARKET = ROOT / "tests" / "fixtures" / "flows" / "market_step.synthetic.yaml"

KITCHEN = """
schema_version: '0.6'
kind: flow
id: kitchen
title: Kitchen (synthetic)
dimensions:
  region: {role: spatial, label: impact region, symbol: r}
  crop: {role: other, label: crop, symbol: c}
  target: {role: target, label: target region, symbol: a, ragged_over: [crop]}
  member: {role: ensemble, label: member, symbol: m}
  year: {role: time, label: year, symbol: t}
  window: {role: time, label: time window, symbol: w}
nodes:
  - {id: x, kind: data, label: Yields, dims: [region, crop, member, year], symbol: Y,
     produced_by: [{title: a recentring of the leaves, by: cropmodel}]}
  - {id: market, kind: op, label: market model, concept: simulate, commutes: unknown,
     couples: [region, crop], symbol: M}
  - {id: v, kind: data, label: Values, dims: [region, crop, member, year], symbol: V}
  - {id: bnd, kind: data, label: Bound, dims: [crop, year], symbol: B}
  - {id: clip, kind: op, label: cap at the bound, concept: clip, commutes: 'no',
     transform: {broadcast: [region, member]}}
  - {id: capped, kind: data, label: Capped, dims: [region, crop, member, year], symbol: C}
  - {id: g, kind: data, label: Temperature table, dims: [year], symbol: G}
  - {id: pick, kind: op, label: members of a warming level, concept: select,
     transform: {select_by: {member: g}}}
  - {id: p, kind: data, label: Picked, dims: [region, crop, member, year], symbol: P}
  - {id: wts, kind: data, label: Weights, dims: [region, target, crop], symbol: W}
  - {id: apply, kind: op, label: weighted mean, concept: contract, commutes: when,
     conditions: [same-missing], transform: {contract: {region: target}}}
  - {id: a, kind: data, label: Aggregated, dims: [target, crop, member, year], symbol: A}
  - {id: roll, kind: op, label: rolling means, concept: resample, commutes: when,
     conditions: [same-missing], transform: {contract: {year: window}, overlap: true}}
  - {id: out, kind: data, label: Windows, dims: [target, crop, member, window], symbol: Z}
edges:
  - {source: x, target: market}
  - {source: market, target: v}
  - {source: v, target: clip, port: values}
  - {source: bnd, target: clip, port: bound}
  - {source: clip, target: capped}
  - {source: capped, target: pick}
  - {source: g, target: pick}
  - {source: pick, target: p}
  - {source: p, target: apply, port: values}
  - {source: wts, target: apply, port: weights}
  - {source: apply, target: a}
  - {source: a, target: roll}
  - {source: roll, target: out}
"""


def _spec() -> dict[str, Any]:
    return yaml.safe_load(KITCHEN)  # type: ignore[no-any-return]


def _node(spec: dict[str, Any], node_id: str) -> dict[str, Any]:
    return next(n for n in spec["nodes"] if n["id"] == node_id)


def _flow(spec: dict[str, Any] | None = None) -> Flow:
    return Flow.from_spec(from_dict(spec or _spec()))


_CACHE: dict[tuple[str, str], str] = {}


def _words(svg: str) -> str:
    return html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", svg)))


def _figure(layout: str, which: str = "kitchen") -> str:
    """The words of one figure. The market subtitle says 'couples', so it is not used for that."""
    key = (which, layout)
    if key not in _CACHE:
        flow = _flow() if which == "kitchen" else okasa.load(MARKET)
        _CACHE[key] = _words(flow.to_svg(layout=layout, detail="full"))
    return _CACHE[key]


def _plan() -> Any:
    return concept_plan(_flow().model())


# ------------------------------------------------------------------ wrong statements


def test_the_reductions_strip_does_not_call_an_opaque_step_per_cell() -> None:
    text = _figure("reductions", "market")
    assert not re.search(r"mathcal\{M\} per cell", text)


def test_a_select_decided_over_the_contracted_dimension_does_not_commute() -> None:
    plan = _plan()
    found = commutation(plan, plan.step("pick"), plan.step("roll"))
    assert found.glyph != "="


@pytest.mark.parametrize("layout", ["graph", "blocks", "editorial"])
def test_a_select_by_data_names_the_array_that_decides(layout: str) -> None:
    assert re.search(r"member by G|member by Temperature", _figure(layout))


@pytest.mark.parametrize("layout", ["graph", "blocks", "compute"])
def test_a_select_by_data_keeps_the_subset_sign(layout: str) -> None:
    assert re.search(r"⊂ member by G|⊂ member by Temperature", _figure(layout))


def test_the_stage_key_of_graph_separates_the_letter_from_the_title() -> None:
    from okasa.adapters import read

    flow = read(
        ROOT / "tests" / "fixtures" / "adapters" / "dscim" / "run.synthetic.yaml", adapter="dscim"
    ).flow
    text = _words(flow.to_svg(layout="graph", detail="full"))
    assert "aPreprocess" not in text and re.search(r"\ba Preprocess", text)


# ------------------------------------------------------------------ harmful silence


@pytest.mark.parametrize(
    "layout",
    ["lanes", "tables", "compute", "notation", "mission", "method-panels", "method-anatomy"],
)
def test_an_overlapping_contraction_is_not_drawn_as_a_partition(layout: str) -> None:
    assert "overlapping" in _figure(layout)


@pytest.mark.parametrize(
    "layout",
    [
        "lanes",
        "tables",
        "compute",
        "notation",
        "mission",
        "method-panels",
        "method-anatomy",
        "method-steps",
    ],
)
def test_a_select_decided_by_data_is_not_drawn_with_fixed_labels(layout: str) -> None:
    assert re.search(r"by G|by data|decided by", _figure(layout))


@pytest.mark.parametrize("layout", ["lanes", "tables", "compute", "notation", "mission"])
def test_an_opaque_step_says_what_it_couples(layout: str) -> None:
    assert re.search(r"couples (r|region)\b ?,", _figure(layout))


@pytest.mark.parametrize(
    "layout",
    [
        "graph",
        "lanes",
        "editorial",
        "blocks",
        "compute",
        "method-panels",
        "method-anatomy",
        "method-steps",
        "metro",
        "datasheet",
        "minard",
    ],
)
def test_a_declared_producer_before_the_tool_is_drawn(layout: str) -> None:
    assert "recentring" in _figure(layout)


@pytest.mark.parametrize("which", ["kitchen", "market"])
def test_method_steps_states_a_conditional_or_undeclared_commutation(which: str) -> None:
    text = _figure("method-steps", which)
    assert re.search(r"same cells|under a condition|not declared", text)


# ------------------------------------------------------------------ viewer payload


def _node_text(node_id: str) -> str:
    payload = _flow().view_payload()
    node = next(n for n in payload["nodes"] if n["id"] == node_id)
    return json.dumps(node, ensure_ascii=False)


def test_the_viewer_states_what_an_opaque_step_couples() -> None:
    assert "couple" in _node_text("market")


def test_the_viewer_states_that_a_select_is_decided_by_data() -> None:
    assert re.search(r"decided_by|by data|\"by\"", _node_text("pick"))


def test_the_viewer_states_that_a_contraction_overlaps() -> None:
    assert "overlap" in _node_text("roll")


def test_the_viewer_states_that_a_dimension_is_ragged() -> None:
    payload = _flow().view_payload()
    assert "ragged" in json.dumps(payload["dims"])


def test_the_viewer_states_commutation_and_conditions() -> None:
    assert re.search(r"commut|same-missing|same cells", _node_text("apply"))


# ------------------------------------------------------------------ diff


def _changed_text(edit: Any) -> str:
    base = _spec()
    changed = _spec()
    edit(changed)
    a = concept_plan(_flow(base).model())
    b = concept_plan(_flow(changed).model())
    return render_diff(diff_plans(a, b))


def _drop_overlap(s: dict[str, Any]) -> None:
    del _node(s, "roll")["transform"]["overlap"]


def _drop_ragged(s: dict[str, Any]) -> None:
    del s["dimensions"]["target"]["ragged_over"]
    s["dimensions"]["target"]["size"] = 5


def _drop_broadcast(s: dict[str, Any]) -> None:
    _node(s, "clip")["transform"] = {}


def _drop_producer(s: dict[str, Any]) -> None:
    del _node(s, "x")["produced_by"]


@pytest.mark.parametrize(
    ("edit", "word"),
    [
        (_drop_overlap, "overlap"),
        (_drop_ragged, "ragged"),
        (_drop_broadcast, "broadcast"),
        (_drop_producer, "before the tool|produced|recentring"),
    ],
    ids=["overlap", "ragged", "broadcast", "producer"],
)
def test_a_change_of_a_phase8_property_shows_in_the_diff(edit: Any, word: str) -> None:
    assert re.search(word, _changed_text(edit))


# ------------------------------------------------------------------ exports and crate


@pytest.mark.parametrize("fmt", ["mermaid", "dot"])
def test_a_flat_export_says_what_it_leaves_out_of_the_step(fmt: str) -> None:
    flow = okasa.load(MARKET)
    text = flow.to_mermaid() if fmt == "mermaid" else flow.to_dot()
    head = "\n".join(text.splitlines()[:6])
    assert re.search(r"couples|commutation|ragged|overlap|producers", head)


def test_the_crate_states_what_an_opaque_step_couples() -> None:
    from okasa.provenance.rocrate import rocrate_metadata

    crate = json.dumps(rocrate_metadata(_plan()), ensure_ascii=False)
    assert re.search(r"couples|coupled", crate)
