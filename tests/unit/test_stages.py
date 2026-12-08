"""Stage summaries: dimensions in, out and changed."""

from __future__ import annotations

from pathlib import Path

import pytest

import okasa as dt
from okasa.semantics.stages import summarize_stage

# v0.2 layout tests read the frozen v0.2 copies of the examples that moved to 0.3
# (tests/unit/v02_copies.py). tests/integration covers the 0.3 examples.
from tests.unit.v02_copies import example_spec

ROOT = Path(__file__).resolve().parents[2]


def solver():  # type: ignore[no-untyped-def]
    return dt.load(example_spec("method_stages")).model()


def names(dims) -> list[str]:  # type: ignore[no-untyped-def]
    return [d.name for d in dims]


def test_solver_adds_level_and_takes_fields_in() -> None:
    summary = summarize_stage(solver(), ["regrid", "patches", "step", "state"])
    assert summary.added == ("level",)
    assert not summary.removed and not summary.moved
    assert names(summary.dims_in) == ["x", "y", "time"]
    assert names(summary.dims_out) == ["x", "y", "time", "level"]


def test_outputs_move_and_remove() -> None:
    summary = summarize_stage(solver(), ["write", "frames", "sample", "gauges", "monitor", "fgmax"])
    assert ("time", "frame") in summary.moved
    assert ("x", "gauge") in summary.moved and ("y", "gauge") in summary.moved
    assert summary.removed == ("level", "time")
    assert names(summary.dims_out) == ["time", "gauge"]


def test_stage_without_operations_changes_nothing() -> None:
    summary = summarize_stage(solver(), ["topo", "track"])
    assert summary.changes_nothing and not summary.dims_in
    assert names(summary.dims_out) == ["x", "y", "time"]


def test_last_stage_uses_its_sinks() -> None:
    summary = summarize_stage(solver(), ["levels", "rp"])
    assert names(summary.dims_out) == ["gauge", "return_period"]


def example(name: str):  # type: ignore[no-untyped-def]
    return dt.load(example_spec(name)).model()


def by_node(summary):  # type: ignore[no-untyped-def]
    return {o.node: o for o in summary.ops}


def test_forcing_has_one_operation_and_two_outputs() -> None:
    summary = summarize_stage(solver(), ["winds", "forcing", "dtopo"])
    assert [o.node for o in summary.ops] == ["winds"]
    assert summary.ops[0].added == ("x", "y") and not summary.ops[0].removed
    assert [o.node for o in summary.outputs] == ["forcing", "dtopo"]
    assert all(names(o.dims) == ["time", "x", "y"] for o in summary.outputs)
    assert summary.has_inputs


def test_solver_changes_are_per_operation_in_flow_order() -> None:
    summary = summarize_stage(solver(), ["regrid", "patches", "step", "state"])
    assert [o.node for o in summary.ops] == ["regrid", "step"]
    ops = by_node(summary)
    assert ops["regrid"].added == ("level",)
    assert ops["step"].no_change
    assert [o.node for o in summary.outputs] == ["state"]


def test_outputs_stage_lists_every_branch_with_its_own_dims() -> None:
    summary = summarize_stage(solver(), ["write", "frames", "sample", "gauges", "monitor", "fgmax"])
    ops = by_node(summary)
    assert ops["write"].moved == (("time", "frame"),) and not ops["write"].removed
    assert ops["sample"].moved == (("x", "gauge"), ("y", "gauge"))
    assert ops["sample"].removed == ("level",)
    assert ops["monitor"].removed == ("time", "level") and not ops["monitor"].moved
    assert not any(o.added for o in summary.ops)
    outs = {o.node: names(o.dims) for o in summary.outputs}
    assert outs == {
        "frames": ["frame", "level", "x", "y"],
        "gauges": ["gauge", "time"],
        "fgmax": ["x", "y"],
    }


def test_stage_without_inputs_or_operations() -> None:
    summary = summarize_stage(solver(), ["setrun"])
    assert not summary.has_inputs and not summary.ops
    assert [o.node for o in summary.outputs] == ["setrun"]


def test_unknown_operations_are_not_derived() -> None:
    model = example("surge_array")
    summary = summarize_stage(model, ["prep", "rundirs"])
    op = summary.ops[0]
    assert op.node == "prep" and op.not_derived and not op.no_change
    assert [o.node for o in summary.outputs] == ["rundirs"]
    assert names(summary.outputs[0].dims) == ["storm"]


@pytest.mark.parametrize("name", ["surge_array", "method_stages"])
def test_every_stage_reports_exactly_its_outputs_and_own_changes(name: str) -> None:
    model = example(name)
    for group in (g for g in model.groups if g.kind == "stage"):
        inside = set(group.members)
        summary = summarize_stage(model, group.members)
        expected: set[str] = set()
        for e in model.edges:
            if e.kind != "data" or e.source not in inside or e.target in inside:
                continue
            source, target = model.node(e.source), model.node(e.target)
            expected.add(source.id if source.is_data else target.id)
        expected |= {n.id for n in model.nodes if n.id in inside and n.is_data and not n.outputs}
        assert {o.node for o in summary.outputs} == expected, group.id
        for out in summary.outputs:
            assert out.dims == model.node(out.node).dims
        operations = {n.id for n in model.nodes if n.id in inside and not n.is_data}
        assert {o.node for o in summary.ops} == operations, group.id
        for op in summary.ops:
            touched = {c.name for c in model.node(op.node).changed()}
            made = set(op.added) | set(op.removed) | {a for a, _ in op.moved}
            assert made <= touched, (group.id, op.node)


FLOWS = [
    "method_stages",
    "surge_array",
    "quickstart",
]


def stage_sets(model):  # type: ignore[no-untyped-def]
    return [(g.id, [m for m in g.members if m in {n.id for n in model.nodes}])
            for g in model.groups if g.kind == "stage"]  # fmt: skip


@pytest.mark.parametrize("name", FLOWS)
def test_every_stage_balances(name: str) -> None:
    """In, the sources of the stage and the additions explain every change and output."""
    model = dt.load(example_spec(name)).model()
    for stage, members in stage_sets(model):
        summary = summarize_stage(model, members)
        if any(op.not_derived for op in summary.ops):
            continue
        known = set(names(summary.dims_in)) | set(summary.added)
        for source in summary.sources:
            known.update(d.name for d in source.dims)
        for op in summary.ops:
            known.update(op.added)
            known.update(into for _, into in op.moved if into != "1")
        used = {d for op in summary.ops for d in op.removed}
        used.update(before for op in summary.ops for before, _ in op.moved)
        used.update(d.name for out in summary.outputs for d in out.dims or ())
        assert used <= known, (name, stage, sorted(used - known))


def test_sources_of_a_stage_carry_their_dims() -> None:
    model = solver()
    summary = summarize_stage(model, ["topo", "track"])
    assert [s.node for s in summary.sources] == ["topo", "track"]
    assert names(summary.sources[0].dims) == ["x", "y"]
    assert not summarize_stage(model, ["regrid", "patches", "step", "state"]).sources


def test_incoming_sizes_come_from_the_incoming_nodes() -> None:
    model = example("surge_array")
    for _, members in stage_sets(model):
        summary = summarize_stage(model, members)
        sizes = {d.name: d.size for d in summary.incoming}
        assert set(sizes) == set(names(summary.dims_in))
    sized = {
        d.name: d.size
        for _, members in stage_sets(model)
        for d in summarize_stage(model, members).incoming
    }
    assert sized.get("storm") == 200
