"""The PROV record and graph of a plan read from a spec, and the end of a step with retries."""

from __future__ import annotations

from pathlib import Path

import pytest

from okasa.provenance import PlanDocument
from okasa.provenance.build import spec_plan
from okasa.provenance.provgraph import prov_graph, run_parts
from okasa.provenance.retries import last_end

ROOT = Path(__file__).resolve().parents[3]
SPEC = ROOT / "docs" / "tutorial" / "months.yaml"
CIL = (
    ROOT / "tests" / "fixtures" / "adapters" / "cil_regionalization" / "plan.inspect.synthetic.json"
)


def _spec_plan() -> PlanDocument:
    return spec_plan(SPEC)


def test_a_spec_plan_has_a_plan_entity_and_an_agent_not_stated() -> None:
    graph = prov_graph(_spec_plan())
    agent = graph.element("software:not-stated")
    assert (agent.kind, agent.label) == ("agent", "software not stated")
    config = next(e for e in graph.elements if e.role == "config")
    assert config.hash_note == "prov:Plan"
    association = [r for r in graph.relations if r.kind == "wasAssociatedWith"]
    assert association and all(r.target == agent.id and r.plan == config.id for r in association)


def test_an_adapter_plan_keeps_its_tool_as_the_software_agent() -> None:
    plan = PlanDocument.from_json(CIL.read_text(encoding="utf-8"))
    graph = prov_graph(plan)
    tool = next(e for e in graph.elements if e.role == "tool")
    assert tool.label == plan.tool.name and tool.version == plan.tool.version
    assert all(r.plan is None for r in graph.relations)


def test_the_prov_record_types_the_spec_as_a_plan() -> None:
    pm = pytest.importorskip("prov.model")
    from okasa.provenance.prov import to_prov

    record = to_prov(_spec_plan())
    types = {str(r.identifier): r.get_asserted_types() for r in record.get_records(pm.ProvEntity)}
    config = next(v for k, v in types.items() if k.endswith("months.yaml"))
    assert pm.PROV["Plan"] in config
    agent = next(iter(record.get_records(pm.ProvAgent)))
    assert str(agent.identifier) == "software:not-stated"
    assert agent.get_attribute("prov:label") == {"software not stated"}
    for association in record.get_records(pm.ProvAssociation):
        assert association.get_attribute("prov:plan"), "the association names the plan"


def _with_retry(plan: PlanDocument, retry_end: str) -> PlanDocument:
    first = {
        "slurm.job_id": 7601001,
        "slurm.start": "2026-01-12T09:00:10",
        "slurm.end": "2026-01-12T09:05:22",
        "slurm.retries": [{"slurm.job_id": 7601013, "slurm.end": retry_end}],
    }
    out = plan.model_copy(deep=True)
    out.annotations.steps["monthly_mean"] = first
    return out


def test_a_step_ends_when_its_last_job_ends_the_retry_included() -> None:
    record = {
        "slurm.end": "2026-01-12T09:05:22",
        "slurm.retries": [
            {"slurm.end": "2026-01-12T09:15:05"},
            {"slurm.end": "2026-01-12T09:07:00"},
        ],
    }
    assert last_end(record) == "2026-01-12T09:15:05"
    assert last_end({"slurm.end": "2026-01-12T09:05:22"}) == "2026-01-12T09:05:22"
    assert last_end({}) is None


def test_the_graph_line_of_a_step_runs_to_the_end_of_its_retry() -> None:
    plan = _with_retry(_spec_plan(), "2026-01-12T09:15:05")
    _, lines = run_parts(plan)
    assert any("09:00:10 to 09:15:05" in text for texts in lines.values() for text in texts)


def test_the_prov_activity_ends_with_its_retry() -> None:
    pm = pytest.importorskip("prov.model")
    from okasa.provenance.prov import to_prov

    plan = _with_retry(_spec_plan(), "2026-01-12T09:15:05")
    activity = next(
        r for r in to_prov(plan).get_records(pm.ProvActivity) if "monthly_mean" in str(r.identifier)
    )
    assert activity.get_endTime().isoformat() == "2026-01-12T09:15:05"


def test_a_step_follows_the_spec_plan_and_does_not_use_it() -> None:
    """PROV-O: the plan is named by the association (prov:hadPlan), not by prov:used."""
    graph = prov_graph(_spec_plan())
    config = next(e for e in graph.elements if e.role == "config")
    assert not [r for r in graph.relations if r.kind == "used" and r.target == config.id]
    pm = pytest.importorskip("prov.model")
    from okasa.provenance.prov import to_prov

    record = to_prov(_spec_plan())
    used = [str(r.get_attribute("prov:entity")) for r in record.get_records(pm.ProvUsage)]
    assert used and not any("months.yaml" in u for u in used)


def test_the_prov_figure_draws_the_plan_once_from_the_association() -> None:
    import okasa

    flow = okasa.load(SPEC)
    assert isinstance(flow, okasa.Flow)
    groups = [item for item, _, _ in flow.scene(layout="prov").walk() if hasattr(item, "role")]
    kinds = [g.data.get("kind") for g in groups if g.role == "relation"]
    assert kinds.count("hadPlan") == 1
    assert "used" not in {g.data.get("kind") for g in groups if g.role == "bus"}
    assert [g for g in groups if g.role == "association"]
