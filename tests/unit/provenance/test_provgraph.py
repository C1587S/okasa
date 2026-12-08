"""prov_graph: the elements and relations of the PROV record, without the prov package."""

from __future__ import annotations

from pathlib import Path

import pytest

from okasa.provenance import PlanDocument
from okasa.provenance.provgraph import ProvElement, prov_graph

ROOT = Path(__file__).resolve().parents[3]
PLANS = {
    "cil": ROOT
    / "tests"
    / "fixtures"
    / "adapters"
    / "cil_regionalization"
    / "plan.inspect.synthetic.json",
    "dscim": ROOT / "tests" / "fixtures" / "adapters" / "dscim" / "plan.inspect.synthetic.json",
}


def _plan(name: str) -> PlanDocument:
    return PlanDocument.from_json(PLANS[name].read_text(encoding="utf-8"))


@pytest.mark.parametrize("name", PLANS)
def test_graph_equals_the_prov_record(name: str) -> None:
    pytest.importorskip("prov.model")
    from okasa.provenance.prov import to_prov

    plan = _plan(name)
    for output in (None, plan.steps[-1].outputs[0].name):
        record = to_prov(plan, output)
        nodes: set[str] = set()
        edges: set[tuple[str, str, str]] = set()
        for rec in record.get_records():
            if rec.identifier is not None:
                nodes.add(str(rec.identifier))
                continue
            ends = [str(v) for _, v in rec.formal_attributes if v is not None][:2]
            edges.add((type(rec).__name__, ends[0], ends[1]))
        graph = prov_graph(plan, output)
        assert graph.ids() == nodes
        names = {
            "used": "ProvUsage",
            "wasGeneratedBy": "ProvGeneration",
            "wasDerivedFrom": "ProvDerivation",
            "wasAssociatedWith": "ProvAssociation",
            "wasAttributedTo": "ProvAttribution",
            "wasInformedBy": "ProvCommunication",
        }
        assert {(names[k], s, t) for k, s, t in graph.edges()} == edges


def test_every_relation_names_two_elements() -> None:
    graph = prov_graph(_plan("dscim"))
    ids = graph.ids()
    assert all(r.source in ids and r.target in ids for r in graph.relations)
    kinds = {e.kind for e in graph.elements}
    assert kinds == {"entity", "activity", "agent"}


def test_an_output_keeps_only_its_ancestors() -> None:
    plan = _plan("cil")
    graph = prov_graph(plan, "leaves")
    steps = {e.ref for e in graph.elements if e.role == "step"}
    assert steps == {"tree", "hist", "wts", "subtract", "apply"}
    with pytest.raises(KeyError):
        prov_graph(plan, "nowhere")


def test_extra_elements_and_lines_are_the_hook_for_run_records() -> None:
    plan = _plan("cil")
    run = ProvElement("run:4812302", "activity", "run", "run 4812302")
    graph = prov_graph(plan, extra=[run], lines={"step:apply": ("22:07:31 to 23:20:11",)})
    assert graph.element("run:4812302") == run
    assert graph.element("step:apply").lines == ("22:07:31 to 23:20:11",)
    assert not [r for r in graph.relations if "run:4812302" in (r.source, r.target)]


def test_run_parts_reads_slurm_times_of_the_annotated_example() -> None:
    from pathlib import Path

    from okasa.provenance import PlanDocument
    from okasa.provenance.provgraph import run_parts

    root = Path(__file__).resolve().parents[3]
    plan = PlanDocument.from_json(
        (root / "tests/fixtures/adapters/cil_regionalization/plan.run.synthetic.json").read_text()
    )
    extra, lines = run_parts(plan)
    assert lines, "the annotated example has step records"
    assert lines["step:quantiles"] == ("pending",)  # no start: the word, no times
    assert all(" to " in text[0] for k, text in lines.items() if k != "step:quantiles")
    # +1d counts from the earliest start of all records, not from each step's own start
    assert lines["step:window_mean"][0].startswith("+1d 00:14:02 to +1d 00:16:33")
    assert lines["step:window_mean"][0].endswith("· cancelled")
    assert lines["step:apply"] == ("22:07:31 to 22:49:49 · 1 of 8 failed",)
    plan.annotate(None, {"slurm.job_id": "7300000", "slurm.start": "2026-11-28T21:00:00"})
    extra, _ = run_parts(plan)
    assert [e.id for e in extra] == ["run:7300000"]
    assert extra[0].lines == ("21:00:00 to ?",)


def test_run_footer_names_the_first_day_and_the_zone() -> None:
    from pathlib import Path

    from okasa.provenance import PlanDocument
    from okasa.provenance.provgraph import prov_graph, run_footer

    root = Path(__file__).resolve().parents[3]
    plan = PlanDocument.from_json(
        (root / "tests/fixtures/adapters/cil_regionalization/plan.run.synthetic.json").read_text()
    )
    assert run_footer(plan) == [
        "Slurm times from 2026-11-28, cluster local time.",
        "Synthetic run records.",
    ]
    graph = prov_graph(plan)
    changes = {e.ref: e.change for e in graph.elements if e.role == "step"}
    assert changes["quantiles"] == "b g → q" and changes["apply"] == "r → a"
    hashes = [e.sha256 for e in graph.elements if e.hash_note == "first leaf"]
    assert len(set(hashes)) == len(hashes) == 2  # the tree and its sibling differ
