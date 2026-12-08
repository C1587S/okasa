"""The RO-Crate export of a plan."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest

from okasa.cli import main
from okasa.provenance import PlanDocument, plan, rocrate_metadata, write_rocrate
from okasa.provenance.files import absolute_paths
from tests.unit.provenance.conftest import CIL, DSCIM, ROOT, RUN_TIME

ADAPTERS = ROOT / "tests" / "fixtures" / "adapters"
RUN_PLAN = ADAPTERS / "cil_regionalization" / "plan.run.synthetic.json"


def _by_id(document: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {e["@id"]: e for e in document["@graph"]}


def _refs(value: Any) -> list[str]:
    items = value if isinstance(value, list) else [value]
    return [i["@id"] for i in items]


@pytest.fixture(scope="module")
def inspected(cil_demo: Path, monkeypatch_module: pytest.MonkeyPatch) -> PlanDocument:
    monkeypatch_module.chdir(cil_demo)
    return plan(
        "config.synthetic.toml", adapter="cil_regionalization", inspect=True, run_time=RUN_TIME
    )


@pytest.fixture(scope="module")
def monkeypatch_module() -> Any:
    with pytest.MonkeyPatch.context() as patch:
        yield patch


@pytest.fixture(scope="module")
def run_plan() -> PlanDocument:
    return PlanDocument.from_json(RUN_PLAN.read_text(encoding="utf-8"))


def test_the_document_follows_the_structure_of_ro_crate_1_3(inspected: PlanDocument) -> None:
    document = rocrate_metadata(inspected)
    assert document["@context"] == "https://w3id.org/ro/crate/1.3/context"
    graph = _by_id(document)
    descriptor = graph["ro-crate-metadata.json"]
    assert descriptor["@type"] == "CreativeWork"
    assert descriptor["about"] == {"@id": "./"}
    assert descriptor["conformsTo"] == {"@id": "https://w3id.org/ro/crate/1.3"}
    root = graph["./"]
    assert root["@type"] == "Dataset"
    for key in ("name", "description", "datePublished", "license"):
        assert isinstance(root[key], str) and root[key]
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", root["datePublished"])
    # every entity has an @id and a @type, and every reference points at an entity
    known = set(graph)
    external = {"https://w3id.org/ro/crate/1.3"}
    for entity in document["@graph"]:
        assert "@type" in entity
        for key, value in entity.items():
            if key in ("@id", "@type"):
                continue
            if isinstance(value, dict) and set(value) == {"@id"}:
                assert value["@id"] in known | external or value["@id"].startswith(
                    "http://schema.org/"
                ), (entity["@id"], key)
            if isinstance(value, list) and value and isinstance(value[0], dict):
                for item in value:
                    assert item["@id"] in known, (entity["@id"], key, item)


def test_files_are_data_entities_with_the_hashes_of_the_plan(inspected: PlanDocument) -> None:
    graph = _by_id(rocrate_metadata(inspected))
    root = graph["./"]
    parts = _refs(root["hasPart"])
    assert parts and all(not p.startswith("#") for p in parts)
    hashes = {o.file: o.sha256 for s in inspected.steps for o in s.outputs if o.file and o.sha256}
    assert hashes, "inspect mode reads files and hashes them"
    for path, digest in hashes.items():
        entity = graph[path]
        assert entity["@type"] == "File" and entity["sha256"] == digest
        assert path in parts
    config = graph[Path(inspected.config.path).name]
    assert config["sha256"] == inspected.config.sha256
    assert any(graph[p]["@type"] == "File" for p in parts), (
        "inputs and outputs are Files or Datasets"
    )


def test_a_folder_is_a_dataset_with_a_slash_and_no_hash() -> None:
    document = rocrate_metadata(_dscim_plan())
    folders = [e for e in document["@graph"] if e["@id"].endswith(".zarr/")]
    assert folders and all(e["@type"] == "Dataset" and "sha256" not in e for e in folders)


def _dscim_plan() -> PlanDocument:
    return PlanDocument.from_json(
        (ADAPTERS / "dscim" / "plan.inspect.synthetic.json").read_text(encoding="utf-8")
    )


def test_the_tool_is_software_and_each_step_is_an_action(inspected: PlanDocument) -> None:
    graph = _by_id(rocrate_metadata(inspected))
    tool = graph["#tool-cil_regionalization"]
    assert tool["@type"] == "SoftwareApplication"
    assert tool["name"] == inspected.tool.name
    assert tool["softwareVersion"] == inspected.tool.version
    assert graph["#okasa"]["softwareVersion"] == inspected.okasa_version
    actions = [e for e in graph.values() if e["@type"] == "CreateAction"]
    assert [a["@id"] for a in actions] == [f"#step-{s.number}" for s in inspected.steps]
    for action, step in zip(actions, inspected.steps, strict=True):
        assert action["name"].startswith(step.number)
        assert action["instrument"] == {"@id": tool["@id"]}
        assert "startTime" not in action and "endTime" not in action  # none recorded
    # a load reads its file and makes its array. An operation reads arrays
    load = next(a for a in actions if a["@id"] == "#step-1.1")
    assert not _refs(load["object"])[0].startswith("#")
    assert _refs(load["result"])[0].startswith("#array-")
    later = next(a for a in actions if a["@id"] == "#step-2.2")
    assert all(i.startswith("#array-") for i in _refs(later["object"]))
    assert set(_refs(graph["./"]["mentions"])) >= {a["@id"] for a in actions}


def test_times_and_status_come_from_the_annotations(run_plan: PlanDocument) -> None:
    graph = _by_id(rocrate_metadata(run_plan))
    step = next(s for s in run_plan.steps if s.id in run_plan.annotations.steps)
    record = run_plan.annotations.steps[step.id]
    action = graph[f"#step-{step.number}"]
    assert action["startTime"] == record["slurm.start"]
    assert action["endTime"] == record["slurm.end"]
    assert action["actionStatus"] == {"@id": "http://schema.org/CompletedActionStatus"}
    bare = [
        graph[f"#step-{s.number}"] for s in run_plan.steps if s.id not in run_plan.annotations.steps
    ]
    assert bare and all("startTime" not in a for a in bare)


def test_paths_are_relative_and_nothing_private_is_written(
    inspected: PlanDocument, run_plan: PlanDocument
) -> None:
    for document in (inspected, run_plan, _dscim_plan()):
        crate = rocrate_metadata(document)
        text = json.dumps(crate)
        assert not absolute_paths(crate)
        assert "../" not in text and "/Users/" not in text and "/home/" not in text
        for entity in crate["@graph"]:
            ident = entity["@id"]
            assert not ident.startswith("/") and not re.match(r"[A-Za-z]:[\\/]", ident)


def test_a_call_file_outside_the_config_folder_is_not_a_data_entity() -> None:
    document = _dscim_plan().model_copy(deep=True)
    call = document.call.model_copy(update={"path": "elsewhere/run.call.yaml"})  # type: ignore[union-attr]
    config = document.config.model_copy(
        update={"path": "tests/fixtures/adapters/dscim/run.synthetic.yaml"}
    )
    graph = _by_id(rocrate_metadata(document.model_copy(update={"call": call, "config": config})))
    assert "#call-file" in graph and "elsewhere/run.call.yaml" not in graph
    assert "#call-file" not in _refs(graph["./"]["hasPart"])
    assert graph["run.synthetic.yaml"]["@type"] == "File"


def test_the_document_is_the_same_every_time(run_plan: PlanDocument) -> None:
    assert json.dumps(rocrate_metadata(run_plan)) == json.dumps(rocrate_metadata(run_plan))


def test_write_rocrate_writes_the_file(tmp_path: Path, run_plan: PlanDocument) -> None:
    path = write_rocrate(run_plan, tmp_path / "crate")
    assert path.name == "ro-crate-metadata.json"
    assert json.loads(path.read_text(encoding="utf-8")) == rocrate_metadata(run_plan)


def test_the_cli_view_writes_the_crate(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    out = tmp_path / "crate"
    argv = ["plan", str(CIL), "--adapter", "cil_regionalization", "--view", "rocrate"]
    assert main([*argv, "-o", str(out)]) == 0
    document = json.loads((out / "ro-crate-metadata.json").read_text(encoding="utf-8"))
    assert document["@graph"][0]["@id"] == "ro-crate-metadata.json"
    assert "wrote" in capsys.readouterr().err
    with pytest.raises(SystemExit, match="Name a folder with -o"):
        main(argv)


def test_the_dscim_crate_has_one_action_per_step(tmp_path: Path) -> None:
    out = tmp_path / "crate"
    assert (
        main(["plan", str(DSCIM), "--adapter", "dscim", "--view", "rocrate", "-o", str(out)]) == 0
    )
    graph = _by_id(json.loads((out / "ro-crate-metadata.json").read_text(encoding="utf-8")))
    actions = [e for e in graph.values() if e["@type"] == "CreateAction"]
    assert len(actions) == 20
    assert "run.synthetic.call.yaml" in graph
