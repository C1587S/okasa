"""The words of a step, from one place, in the text view, the payload, the crate and PROV.

The audit file holds the figures. This file holds the shared function and the exports. Every
spec here is synthetic.
"""

from __future__ import annotations

import json
from typing import Any

import pytest
import yaml

from okasa.flow import Flow
from okasa.provenance.build import concept_plan
from okasa.provenance.methods import methods_paragraph
from okasa.provenance.prov import to_prov
from okasa.provenance.rocrate import rocrate_metadata
from okasa.provenance.text import render_text, step_condition_note, step_extra_words
from okasa.semantics.stepwords import (
    condition_words,
    conditional_caveats,
    decider_name,
    node_caveat_lines,
    producer_lines,
)
from okasa.spec.io import from_dict
from tests.unit.test_phase8_audit import KITCHEN


def _flow() -> Flow:
    return Flow.from_spec(from_dict(yaml.safe_load(KITCHEN)))


@pytest.fixture(scope="module")
def plan() -> Any:
    return concept_plan(_flow().model())


def test_the_condition_sentence_comes_from_the_vocabulary() -> None:
    assert condition_words(["same-missing"]) == (
        "commutes with a sum only if the inputs it sums have values in the same cells"
    )
    assert condition_words([]) == ""


def test_a_step_that_commutes_under_a_condition_is_named_once_per_condition() -> None:
    lines = conditional_caveats(_flow().model())
    assert lines == [
        "Commutes with a sum only if the inputs it sums have values in the same cells: "
        "weighted mean, rolling means."
    ]


def test_the_array_that_decides_is_named_by_its_symbol_else_its_label() -> None:
    model = _flow().model()
    assert decider_name(model, "g") == "G"
    spec = yaml.safe_load(KITCHEN)
    next(n for n in spec["nodes"] if n["id"] == "g").pop("symbol")
    assert decider_name(Flow.from_spec(from_dict(spec)).model(), "g") == "Temperature table"


def test_a_producer_line_names_the_node() -> None:
    assert producer_lines(_flow().model()) == [
        "Yields: made before the tool: a recentring of the leaves (cropmodel)."
    ]
    assert node_caveat_lines(_flow().model(), conditions=False) == producer_lines(_flow().model())


def test_the_extra_words_of_the_steps(plan: Any) -> None:
    words = step_extra_words(plan)
    assert words(plan.step("roll")) == ["t → w, overlapping"]
    assert words(plan.step("pick")) == ["⊂ m by G"]
    assert words(plan.step("clip")) == ["broadcast r m"]
    assert words(plan.step("market")) == ["couples r, c"]
    assert words(plan.step("apply")) == []


def test_the_text_view_states_the_condition_of_a_conditional_step(plan: Any) -> None:
    note = step_condition_note(plan)(plan.step("apply"))
    assert note == "commutes with a sum only if the inputs it sums have values in the same cells"
    assert step_condition_note(plan)(plan.step("clip")) == ""
    assert note in render_text(plan, level="default", width=None)


def test_the_methods_paragraph_names_the_dimension_the_cell_falls_into(plan: Any) -> None:
    text = methods_paragraph(plan)
    assert "more than one time window" in text
    assert "two targets" not in text


def test_the_crate_action_names_the_change_words(plan: Any) -> None:
    crate = rocrate_metadata(plan)
    actions = {
        a["@id"]: a["description"] for a in crate["@graph"] if a.get("@type") == "CreateAction"
    }
    text = " ".join(actions.values())
    assert "couples r, c" in text
    assert "t → w, overlapping" in text
    assert "⊂ m by G" in text
    assert "broadcast r m" in text
    assert "commutes with a sum only if" in text


def test_the_prov_of_a_plan_made_from_a_spec_is_valid(plan: Any) -> None:
    """A spec plan names no software. The spec is a ``prov:Plan`` and the agent is not stated."""
    from okasa.provenance.prov import _local

    assert plan.tool.version.startswith("spec ")
    text = to_prov(plan).get_provn()
    assert "software:not-stated" in text and "software not stated" in text
    assert "software:kitchen" not in text
    assert "prov:type='prov:Plan'" in text
    assert _local("spec 0.6") == "spec_0.6"  # a space is not valid in a PROV name


def _node(payload: dict[str, Any], node_id: str) -> dict[str, Any]:
    return next(n for n in payload["nodes"] if n["id"] == node_id)


def test_the_payload_carries_the_phase8_fields() -> None:
    payload = json.loads(json.dumps(_flow().view_payload()))
    assert _node(payload, "market")["couples"] == ["region", "crop"]
    pick = {c["dim"]: c for c in _node(payload, "pick")["changes"]}
    assert pick["member"]["decided_by"] == "g"
    roll = {c["dim"]: c for c in _node(payload, "roll")["changes"]}
    assert roll["year"]["overlap"] is True
    apply = _node(payload, "apply")
    assert (apply["commutes"], apply["conditions"]) == ("when", ["same-missing"])
    target = next(d for d in _node(payload, "wts")["dims"] if d["name"] == "target")
    assert target["ragged_over"] == ["crop"]
    assert target["size"] is None


def test_the_flat_exports_list_what_they_lose() -> None:
    flow = _flow()
    for text in (flow.to_mermaid(), flow.to_dot()):
        head = "\n".join(text.splitlines()[:6])
        assert "Glyphs, dimension lanes, role colours and checks are lost" in head
        assert "Also lost: couples, overlap, ragged sizes, select by data, producers" in head
