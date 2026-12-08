"""The plan document built from the two synthetic configs."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from okasa.provenance import PlanDocument, plan, plan_schema
from okasa.provenance.files import Sites, absolute_paths, find_sites, relative, scrub
from tests.unit.provenance.conftest import CIL, DSCIM, RUN_TIME


@pytest.fixture(scope="module")
def cil() -> PlanDocument:
    return plan(CIL, adapter="cil_regionalization", run_time=RUN_TIME)


@pytest.fixture(scope="module")
def dscim() -> PlanDocument:
    return plan(DSCIM, adapter="dscim", run_time=RUN_TIME)


def test_top_level_names_the_tool_the_config_and_okasa(cil: PlanDocument) -> None:
    assert (cil.tool.name, cil.tool.version, cil.tool.adapter) == (
        "cil_regionalization",
        "70c4ab5",
        "cil_regionalization",
    )
    assert cil.config.path.endswith("config.synthetic.toml") and len(cil.config.sha256) == 64
    assert cil.mode == "concept" and cil.run_time == RUN_TIME
    assert cil.okasa_version


def test_steps_follow_the_flow_in_groups(cil: PlanDocument) -> None:
    assert [g.title for g in cil.groups] == ["INGEST", "AGGREGATE", "STATISTICS"]
    assert [(s.number, s.op) for s in cil.steps] == [
        ("1.1", "load"),
        ("1.2", "load"),
        ("1.3", "load"),
        ("1.4", "load"),
        ("2.1", "subtract"),
        ("2.2", "contract"),
        ("2.3", "resample"),
        ("3.1", "reduce"),
        ("3.2", "statistic"),
        ("3.3", "join"),
        ("3.4", "statistic"),
        ("3.5", "join"),
    ]
    contract = cil.step("apply")
    assert contract.formula == "Y = Σr X W"
    assert [t.model_dump(exclude_none=True) for t in contract.transform] == [
        {"dim": "hierid", "kind": "contract-into", "into": "target"}
    ]
    # a sum that skips NaN commutes under a condition (apply.py:684, 690, 696)
    assert contract.commutes == "when" and contract.conditions == ["same-missing"]
    assert contract.config_keys[0] == "data.kind"


def test_only_the_configured_member_of_a_choice_is_a_step(cil: PlanDocument) -> None:
    ids = {s.id for s in cil.steps}
    assert "apply" in ids and not {"apply_intensive", "apply_ratio"} & ids


def test_a_step_that_is_not_linear_names_the_contraction_it_follows(cil: PlanDocument) -> None:
    """Rule 9: the note states the order of the run, not a requirement."""
    stats = cil.step("quantiles")
    assert stats.linear is False
    assert stats.note == "does not commute with 2.2 and 2.3. The run takes it after both"
    kinds = {(t.dim, t.kind) for t in stats.transform}
    assert kinds == {("batch", "reduce"), ("gcm", "reduce"), ("statistic", "introduce")}


def test_concept_mode_knows_no_size(cil: PlanDocument) -> None:
    sizes = [d.size for s in cil.steps for o in s.outputs for d in o.dims]
    assert set(sizes) == {None}
    assert all(o.bytes is None and o.sha256 is None for s in cil.steps for o in s.outputs)
    batch = cil.dim("batch")
    assert batch is not None and batch.values == ["batch0", "batch1"]
    assert batch.key == "tree.expect.batch" and batch.size is None


def test_dscim_plan_covers_the_run(dscim: PlanDocument) -> None:
    titles = [g.title for g in dscim.groups]
    assert titles[0] == "INGEST" and titles[-1] == "SCC"
    loads = {s.id for s in dscim.steps if s.op == "load"}
    assert {"sector_damages", "econ", "gmst", "fair", "conversion"} <= loads
    assert "scc" in {o.name for s in dscim.steps for o in s.outputs}
    assert dscim.call is not None and dscim.call.path.endswith("run.synthetic.call.yaml")
    numbers = [tuple(map(int, s.number.split("."))) for s in dscim.steps]
    assert numbers == sorted(numbers), "steps are in group order"


@pytest.mark.parametrize("name", ["cil", "dscim"])
def test_no_absolute_path_anywhere(name: str, request: pytest.FixtureRequest) -> None:
    document: PlanDocument = request.getfixturevalue(name)
    data = json.loads(document.to_json())
    assert absolute_paths(data, find_sites(CIL.parent)) == []
    assert "../" not in document.to_json()
    assert str(Path.home()) not in document.to_json()


@pytest.mark.parametrize("name", ["cil", "dscim"])
def test_json_round_trip_and_schema(name: str, request: pytest.FixtureRequest) -> None:
    document: PlanDocument = request.getfixturevalue(name)
    assert PlanDocument.from_json(document.to_json()) == document
    jsonschema = pytest.importorskip("jsonschema")
    jsonschema.validate(json.loads(document.to_json()), plan_schema())


def test_the_embedded_spec_loads_as_a_flow(cil: PlanDocument) -> None:
    import okasa as dt
    from okasa.spec.io import from_dict

    assert cil.spec is not None
    flow = dt.Flow.from_spec(from_dict(cil.spec))  # type: ignore[arg-type]
    assert flow.model().node("apply").kind == "op"


def test_paths_are_made_relative(tmp_path: Path) -> None:
    base = tmp_path / "a" / "b"
    base.mkdir(parents=True)
    assert relative("data/x.nc", base) == "data/x.nc"
    assert relative(base / "data" / "x.nc", base) == "data/x.nc"
    assert relative(tmp_path / "x.nc", base, Sites()) == "x.nc"
    text = "Loaded from /synthetic/w/weights.parquet and x. Formula a \\,/\\, b, ratio Y/L."
    assert scrub(text, base, Sites()).startswith("Loaded from weights.parquet and x.")
    shown = Sites((("/synthetic", "/synthetic"),))
    scrubbed = scrub(text, base, shown)
    assert "/synthetic/w/weights.parquet" in scrubbed
    assert absolute_paths(scrubbed, shown) == []
    assert "\\,/\\, b" in scrubbed and "Y/L" in scrubbed and scrubbed.endswith("Y/L.")


@given(
    parts=st.lists(st.sampled_from(["a", "b", "..", ".", "c d", "x.nc"]), max_size=8),
    absolute=st.booleans(),
    depth=st.integers(0, 6),
)
def test_relative_never_climbs(parts: list[str], absolute: bool, depth: int) -> None:
    base = Path("/w") / Path(*[f"d{i}" for i in range(depth)]) if depth else Path("/w")
    text = ("/" if absolute else "") + "/".join(parts)
    out = relative(text, base)
    assert out != ".." and not out.startswith("../")
    if not absolute:
        assert "/../" not in out


def test_scrub_keeps_external_and_drops_private(tmp_path: Path) -> None:
    base = tmp_path.joinpath(*"abcdef")
    base.mkdir(parents=True)
    kept = "see /project/surge/tracks and /tmp then run --pwd /work/x with $SCRATCH/a"
    assert scrub(kept, base, Sites()) == "see tracks and tmp then run --pwd x with $SCRATCH/a"
    declared = Sites((("/work", "/work"), ("/tmp", "/tmp"), ("/project/surge", "/project/surge")))
    assert scrub(kept, base, declared) == kept
    mine = Path.home() / "secret" / "data.nc"
    assert scrub(f"read {mine} now", base) == "read data.nc now"
    assert scrub(f"read {base}/g/h.nc now", base) == "read g/h.nc now"
    assert relative("../up/x.nc", base) == "x.nc"
    assert relative("/home/someone/data/y.nc", base) == "y.nc"
    assert relative("C:\\Users\\me\\z.nc", base) == "z.nc"


def test_storage_outside_the_config_folder_is_marked(tmp_path: Path) -> None:
    from okasa.provenance.files import mark_external

    spec = {
        "nodes": [
            {"id": "a", "storage": {"tier": "project", "path": "/project/p"}},
            {"id": "b", "storage": {"tier": "home", "path": "../up/q"}},
            {"id": "c", "storage": {"tier": "home", "path": "data/q"}},
        ]
    }
    declared = Sites((("/project", "/project"),))
    nodes = mark_external(spec, tmp_path, declared)["nodes"]
    assert nodes[0]["storage"] == {"tier": "project", "path": "/project/p", "external": True}
    private = mark_external(spec, tmp_path, Sites())["nodes"]
    assert private[0]["storage"] == {"tier": "project", "path": "p", "external": True}
    assert nodes[1]["storage"] == {"tier": "home", "path": "q", "external": True}
    assert nodes[2]["storage"] == {"tier": "home", "path": "data/q"}


def test_schema_copy_is_fresh() -> None:
    """Regenerate with: okasa schema --kind plan -o docs/schemas/plan.schema.json"""
    from tests.unit.provenance.conftest import ROOT

    stored = json.loads((ROOT / "docs" / "schemas" / "plan.schema.json").read_text())
    assert stored == plan_schema()


def test_found_files_outside_the_config_folder_keep_their_name(tmp_path: Path) -> None:
    from okasa.provenance.files import found_path

    base = tmp_path / "a" / "b" / "c"
    base.mkdir(parents=True)
    assert found_path(base / "data" / "x.nc", base) == "data/x.nc"
    assert found_path("/scratch/user/run/x.nc", base) == "x.nc"
    assert found_path(tmp_path / "y.nc", base) == "y.nc"
    assert found_path("../z.nc", base) == "z.nc"
