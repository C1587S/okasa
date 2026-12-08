"""The execution namespace: exec, storage, dependency edges, node types and run records."""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from okasa.semantics import resolve
from okasa.spec import (
    ArraySpec,
    ExecSpec,
    FlowSpec,
    Resources,
    RunRecord,
    RunSet,
    SpecError,
    dumps,
    from_dict,
    loads,
)
from okasa.spec.execution import array_size


def _raw() -> dict[str, Any]:
    return {
        "id": "ensemble",
        "title": "Storm ensemble",
        "dimensions": {"storm": 1000, "gauge": 12},
        "node_types": {
            "storm-run": {
                "label": "Storm run",
                "shape": "stack",
                "face": ["exec.array.over"],
                "inspector": {"Run": ["exec.job", "Memory=exec.resources.mem"]},
            }
        },
        "nodes": [
            {"id": "tracks", "dims": ["storm"], "storage": {"tier": "project"}},
            {
                "id": "prepare",
                "kind": "op",
                "inputs": ["tracks"],
                "exec": {"engine": "slurm", "job": "prep", "resources": {"time": "00:30:00"}},
            },
            {"id": "inputs", "dims": ["storm"], "inputs": ["prepare"]},
            {
                "id": "run",
                "kind": "op",
                "type": "storm-run",
                "inputs": ["inputs"],
                "transform": {"introduce": ["gauge"]},
                "view": {"badges": ["meta.status"]},
                "exec": {
                    "array": {"range": "0-999", "throttle": 50, "over": "storm"},
                    "resources": {"cpus_per_task": 8, "mem": "16G", "time": "02:00:00"},
                    "container": {"image": "solver.sif"},
                    "workdir": "scratch",
                },
            },
            {
                "id": "surge",
                "dims": ["storm", "gauge"],
                "inputs": ["run"],
                "storage": {"tier": "scratch", "retention": "purged after 30 days"},
            },
        ],
        "edges": [
            {"source": "prepare", "target": "run", "kind": "control", "dependency": "afterok"}
        ],
    }


def _flow() -> FlowSpec:
    doc = from_dict(_raw())
    assert isinstance(doc, FlowSpec)
    return doc


@pytest.mark.parametrize(
    ("text", "size"),
    [("0-999", 1000), ("7", 1), ("1,3,5", 3), ("0-15:4", 4), ("1-5,10-12", 8), ("0-9:3", 4)],
)
def test_array_size(text: str, size: int) -> None:
    assert array_size(text) == size
    assert ArraySpec(range=text).size == size


@pytest.mark.parametrize("text", ["", "a-b", "9-1", "0-9:0", "1,,2", "0-999%50"])
def test_bad_array_ranges_are_rejected(text: str) -> None:
    with pytest.raises(ValueError, match="array range|not an array range"):
        array_size(text)


def test_array_text_and_unknown_range() -> None:
    assert ArraySpec(range="0-999", throttle=50).text == "0-999%50"
    assert ArraySpec(range="0-999").text == "0-999"
    unknown = ArraySpec(over="storm")
    assert unknown.size is None
    assert unknown.text == "?"


def test_resources_validate_memory_and_time() -> None:
    assert Resources(mem="16G", time="1-12:00:00").mem == "16G"
    for bad in ({"mem": "lots"}, {"time": "two hours"}, {"cpus_per_task": 0}):
        with pytest.raises(ValidationError):
            Resources(**bad)
    with pytest.raises(ValidationError, match="mem or mem_per_cpu"):
        Resources(mem="16G", mem_per_cpu="2G")


def test_arrays_need_the_slurm_engine() -> None:
    with pytest.raises(ValidationError, match="has no job arrays"):
        ExecSpec(engine="local", array=ArraySpec(range="0-9"))


def test_singleton_is_a_job_property_not_an_edge() -> None:
    assert ExecSpec(singleton=True).singleton
    with pytest.raises(ValidationError, match="no singleton jobs"):
        ExecSpec(engine="local", singleton=True)
    raw = _raw()
    raw["edges"] = [
        {"source": "prepare", "target": "run", "kind": "control", "dependency": "singleton"}
    ]
    with pytest.raises(SpecError):
        from_dict(raw)


def test_flow_with_execution_round_trips() -> None:
    flow = _flow()
    again = loads(dumps(flow))
    assert again == flow
    assert dumps(again) == dumps(flow)
    assert loads(dumps(flow, "json"), "json") == flow


def test_exec_and_storage_reach_the_model() -> None:
    model = resolve(_flow())
    run = model.node("run")
    assert run.exec is not None and run.exec.array is not None
    assert run.exec.array.size == 1000
    assert run.exec.array.over == "storm"
    assert run.spec.type == "storm-run"
    assert model.node("tracks").exec is None
    surge = model.node("surge")
    assert surge.storage is not None and surge.storage.tier == "scratch"
    assert run.storage is None
    assert model.has_exec
    edge = next(e for e in model.edges if e.source == "prepare" and e.target == "run")
    assert edge.kind == "control"
    assert edge.dependency == "afterok"
    assert all(e.dependency is None for e in model.edges if e is not edge)


def test_a_flow_without_execution_is_unchanged() -> None:
    flow = from_dict({"id": "f", "title": "F", "nodes": [{"id": "a", "dims": ["x"]}]})
    assert isinstance(flow, FlowSpec)
    model = resolve(flow)
    assert not model.has_exec
    assert model.runs is None
    assert "exec" not in dumps(flow)
    assert "node_types" not in dumps(flow)


def test_dependency_is_allowed_on_control_and_data_edges_only() -> None:
    raw = _raw()
    raw["edges"] = [{"source": "prepare", "target": "run", "dependency": "afterok", "port": "x"}]
    assert from_dict(raw)  # a data edge between two operations may carry a dependency
    raw["edges"] = [
        {"source": "prepare", "target": "run", "kind": "reference", "dependency": "afterok"}
    ]
    with pytest.raises(SpecError, match="needs kind 'control' or 'data'"):
        from_dict(raw)


def test_a_data_node_cannot_depend_on_a_job() -> None:
    raw = _raw()
    raw["edges"] = [
        {"source": "prepare", "target": "surge", "kind": "control", "dependency": "afterok"}
    ]
    with pytest.raises(SpecError, match=r"edge 'prepare->surge'.*'surge' is a data node"):
        from_dict(raw)


def test_unknown_tier_engine_and_shape_are_rejected() -> None:
    for path, value in (
        (("nodes", 0, "storage", "tier"), "tape"),
        (("nodes", 1, "exec", "engine"), "pbs"),
        (("node_types", "storm-run", "shape"), "star"),
    ):
        raw = _raw()
        cursor: Any = raw
        for key in path[:-1]:
            cursor = cursor[key]
        cursor[path[-1]] = value
        with pytest.raises(SpecError):
            from_dict(raw)


def test_node_type_inspector_shorthand() -> None:
    kind = _flow().node_types["storm-run"]
    assert [s.title for s in kind.inspector] == ["Run"]
    assert kind.inspector[0].fields == ["exec.job", "Memory=exec.resources.mem"]


def _runs(**fields: Any) -> RunSet:
    base: dict[str, Any] = {
        "id": "ensemble-run",
        "flow": "ensemble",
        "synthetic": True,
        "source": "synthetic generator",
        "records": [
            {
                "node": "prepare",
                "job_id": "4012344",
                "state": "COMPLETED",
                "start": "2026-01-10T08:00:00",
                "end": "2026-01-10T08:12:30",
                "max_rss": 1_500_000_000,
                "scope": "step",
            },
            {
                "node": "run",
                "job_id": "4012345_0",
                "task": 0,
                "state": "COMPLETED",
                "start": "2026-01-10T08:13:00",
                "end": "2026-01-10T09:40:00",
            },
            {"node": "run", "job_id": "4012345_1", "task": 1, "state": "TIMEOUT"},
        ],
    }
    return RunSet.model_validate({**base, **fields})


def test_run_records_derive_elapsed_and_keep_unknowns() -> None:
    runs = _runs()
    assert runs.records[0].elapsed == 750.0
    assert runs.records[1].elapsed == 5220.0
    assert runs.records[2].elapsed is None
    assert runs.records[2].max_rss is None
    assert runs.records[2].start is None


def test_run_set_must_say_whether_it_is_synthetic() -> None:
    with pytest.raises(ValidationError, match="synthetic"):
        RunSet.model_validate({"id": "r", "records": []})


def test_run_set_rejects_bad_records() -> None:
    with pytest.raises(ValidationError, match="end is before start"):
        RunRecord(node="run", job_id="1", start="2026-01-10T09:00:00", end="2026-01-10T08:00:00")
    with pytest.raises(ValidationError, match="listed twice"):
        _runs(
            records=[{"node": "run", "job_id": "1"}, {"node": "run", "job_id": "1"}],
        )


def test_runs_attach_to_the_model() -> None:
    model = resolve(_flow(), runs=_runs())
    assert model.runs is not None
    assert model.mode == "concept"
    assert [r.job_id for r in model.runs_of("run")] == ["4012345_0", "4012345_1"]
    assert model.runs_of("tracks") == ()


def test_runs_of_another_flow_or_of_data_nodes_are_errors() -> None:
    with pytest.raises(SpecError, match="belongs to flow 'other'"):
        resolve(_flow(), runs=_runs(flow="other"))
    with pytest.raises(SpecError, match="unknown node 'nope'"):
        resolve(_flow(), runs=_runs(records=[{"node": "nope", "job_id": "1"}]))
    with pytest.raises(SpecError, match="Only operations run"):
        resolve(_flow(), runs=_runs(records=[{"node": "surge", "job_id": "1"}]))


# ------------------------------------------------------------------ fixes of the review


def test_naive_and_aware_times_together_are_a_clear_error() -> None:
    with pytest.raises(ValidationError, match="no time zone while another time has one"):
        RunRecord(node="run", job_id="1", start="2026-01-10T09:00:00", end="2026-01-10T10:00:00Z")
    both = RunRecord(
        node="run", job_id="1", start="2026-01-10T09:00:00Z", end="2026-01-10T10:00:00Z"
    )
    assert both.elapsed == 3600.0


def test_aftercorr_needs_arrays_on_both_ends() -> None:
    raw = _raw()
    raw["edges"] = [
        {"source": "prepare", "target": "run", "kind": "control", "dependency": "aftercorr"}
    ]
    with pytest.raises(SpecError, match=r"'prepare->run'.*aftercorr.*exec.array on both"):
        resolve(from_dict(raw))  # type: ignore[arg-type]
    raw["nodes"][1]["exec"]["array"] = {"range": "0-9"}
    assert resolve(from_dict(raw))  # type: ignore[arg-type]


def test_array_over_must_name_a_dimension_of_the_flow() -> None:
    raw = _raw()
    raw["nodes"][3]["exec"]["array"]["over"] = "planet"
    with pytest.raises(SpecError, match=r"exec.array.over names 'planet'"):
        resolve(from_dict(raw))  # type: ignore[arg-type]


def test_run_scope_and_states() -> None:
    assert RunRecord(node="run", job_id="1", scope="job").scope == "job"
    with pytest.raises(ValidationError):
        RunRecord(node="run", job_id="1", scope="task")  # type: ignore[arg-type]
    for state in ("BOOT_FAIL", "DEADLINE", "SUSPENDED"):
        assert RunRecord(node="run", job_id="1", state=state).state == state  # type: ignore[arg-type]


def test_engine_may_be_unstated() -> None:
    assert ExecSpec().engine is None
    assert ExecSpec(array=ArraySpec(range="0-9"), singleton=True).array is not None
    with pytest.raises(ValidationError, match="needs a container entry"):
        ExecSpec(engine="container")
    assert ExecSpec(engine="container", container={"image": "a.sif"}).container.runtime is None  # type: ignore[arg-type,union-attr]


def test_run_set_version_id_and_job_ids() -> None:
    with pytest.raises(ValidationError, match="not supported"):
        _runs(schema_version="1.0")
    with pytest.raises(ValidationError, match="not supported"):
        _runs(schema_version="0.9")
    with pytest.raises(ValidationError, match="not a valid id"):
        _runs(id="bad id")
    with pytest.raises(ValidationError, match="listed twice"):
        _runs(records=[{"node": "run", "job_id": "1"}, {"node": "prepare", "job_id": "1"}])
    with pytest.raises(ValidationError, match="has task 3, but its id ends in _4"):
        _runs(records=[{"node": "run", "job_id": "99_4", "task": 3}])
    assert _runs(records=[{"node": "run", "job_id": "99_4", "task": 4}])


def test_unknown_run_node_issue_names_the_node() -> None:
    model = resolve(_flow(), runs=_runs(records=[{"node": "nope", "job_id": "1"}]), strict=False)
    issue = next(i for i in model.issues if "unknown node" in i.message)
    assert issue.node == "nope"
