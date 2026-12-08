"""A plain flow spec file works with show, methods, needs, orphans and stamping."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from okasa import provenance
from okasa.cli import main
from okasa.flow import Flow
from okasa.provenance import concept_plan, load_plan, spec_plan
from okasa.spec.io import from_dict

SPEC = {
    "schema_version": "0.3",
    "kind": "flow",
    "id": "temps",
    "title": "Temperatures (synthetic)",
    "dimensions": {
        "city": {"label": "City", "size": 3},
        "day": {"label": "Day", "size": 365},
        "month": {"label": "Month", "size": 12},
    },
    "nodes": [
        {
            "id": "daily",
            "kind": "data",
            "label": "Daily temperature",
            "symbol": "T",
            "dims": ["city", "day"],
            "dtype": "float64",
            "storage": {"tier": "project", "path": "data/daily.csv"},
        },
        {
            "id": "monthly_mean",
            "kind": "op",
            "label": "monthly mean",
            "symbol": "mean",
            "concept": "contract",
            "transform": {"contract": {"day": "month"}},
        },
        {
            "id": "monthly",
            "kind": "data",
            "label": "Monthly temperature",
            "symbol": "M",
            "dims": ["city", "month"],
            "storage": {"tier": "project", "path": "out/monthly.csv"},
        },
    ],
    "edges": [
        {"source": "daily", "target": "monthly_mean", "kind": "data"},
        {"source": "monthly_mean", "target": "monthly", "kind": "data"},
    ],
}


def _write(folder: Path, spec: dict[str, Any] | None = None, name: str = "spec.yaml") -> Path:
    import yaml

    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    body = spec or SPEC
    path.write_text(
        json.dumps(body) if name.endswith(".json") else yaml.safe_dump(body, sort_keys=False),
        encoding="utf-8",
    )
    (folder / "data").mkdir(exist_ok=True)
    (folder / "data" / "daily.csv").write_text("city,day,t\na,1,1.0\n", encoding="utf-8")
    return path


@pytest.fixture
def spec(tmp_path: Path) -> Path:
    return _write(tmp_path / "work")


def test_the_config_is_the_spec_file(spec: Path) -> None:
    plan = spec_plan(spec)
    assert plan.config.path == "spec.yaml"
    assert plan.config.sha256 == hashlib.sha256(spec.read_bytes()).hexdigest()
    assert plan.config.format == "yaml"
    assert plan.run_time == "" and plan.mode == "concept"
    assert spec_plan(spec).to_json() == plan.to_json(), "the same on every call"
    assert "spec_plan" in provenance.__all__


def test_a_json_spec_is_read(tmp_path: Path) -> None:
    path = _write(tmp_path, name="flow.json")
    assert spec_plan(path).config.format == "json"


def test_a_file_that_is_not_a_flow_spec_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "variants.yaml"
    path.write_text("kind: variants\nid: v\nschema_version: '0.3'\nvariants: []\n")
    with pytest.raises((ValueError, TypeError)):
        spec_plan(path)


def test_the_header_has_no_empty_slot(spec: Path) -> None:
    head = spec_plan(spec).text().splitlines()[0]
    assert head == f"temps spec 0.3 · spec.yaml ({spec_plan(spec).config.sha256[:8]}) · concept"
    assert " ·  · " not in concept_plan(Flow.from_spec(from_dict(SPEC)).model()).text()


def test_declared_sizes_are_shown_and_bytes_need_a_dtype(spec: Path) -> None:
    plan = spec_plan(spec)
    assert {d.name: d.size for d in plan.dims} == {"city": 3, "day": 365, "month": 12}
    load, contract = plan.steps
    assert load.outputs[0].bytes == 3 * 365 * 8
    assert contract.outputs[0].bytes is None, "monthly declares no dtype"
    text = plan.text()
    assert "3 c × 365 d" in text and "3 c × 12 m" in text
    assert "8.8 kB" in text
    last = text.strip().splitlines()[-1]
    assert last.startswith("Concept: no data file was read. Sizes come from the spec")
    assert "Sizes are ?" not in text


def test_a_concept_plan_of_a_flow_in_memory_keeps_unknown_sizes() -> None:
    plan = concept_plan(Flow.from_spec(from_dict(SPEC)).model())
    assert all(d.size is None for d in plan.dims)
    assert (
        plan.text()
        .strip()
        .splitlines()[-1]
        .startswith("Concept: no data file was read. Sizes are ?")
    )


def test_sources_and_outputs_are_files_relative_to_the_spec(spec: Path) -> None:
    plan = spec_plan(spec)
    load, contract = plan.steps
    assert load.outputs[0].file == "data/daily.csv"
    assert contract.outputs[0].file == "out/monthly.csv"
    assert load.formula == "T ← daily.csv"
    assert str(spec.parent) not in plan.to_json()


def test_a_file_in_the_middle_and_a_path_outside_the_folder_name_no_file(tmp_path: Path) -> None:
    body = json.loads(json.dumps(SPEC))
    body["nodes"][0]["storage"]["path"] = "/project/daily.csv"
    body["nodes"][2]["storage"]["path"] = "../elsewhere/monthly.csv"
    plan = spec_plan(_write(tmp_path, body))
    assert [o.file for s in plan.steps for o in s.outputs] == [None, None]
    assert str(tmp_path) not in plan.to_json()


def test_show_methods_and_needs_accept_a_spec(
    spec: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["show", str(spec)]) == 0
    shown = capsys.readouterr().out
    assert shown == spec_plan(spec).text() and "daily.csv" in shown
    assert main(["methods", str(spec)]) == 0
    prose = capsys.readouterr().out
    assert "as the spec file spec.yaml states it" in prose and "config file" not in prose
    assert "averages the Days of each Month" in prose and "sums" not in prose
    assert main(["show", str(spec), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["config"]["path"] == "spec.yaml"


def test_a_contract_that_is_not_a_mean_is_still_a_sum(tmp_path: Path) -> None:
    body = json.loads(json.dumps(SPEC))
    body["nodes"][1].update({"label": "monthly total", "symbol": "Σ"})
    prose = provenance.methods_paragraph(spec_plan(_write(tmp_path, body)))
    assert "sums the values of the Days of each Month" in prose


def test_an_explicit_adapter_wins(spec: Path, capsys: pytest.CaptureFixture[str]) -> None:
    main(["show", str(spec), "--adapter", "dscim", "--brief"])
    assert capsys.readouterr().out.startswith("dscim ")


def test_inspect_needs_a_config_not_a_spec(spec: Path) -> None:
    with pytest.raises(SystemExit):
        main(["show", str(spec), "--inspect"])


def _stamped(spec: Path, kind: str) -> Path:
    """Stamp a made-up output of the spec: a CSV or a Zarr store."""
    out = spec.parent / "out"
    out.mkdir(exist_ok=True)
    if kind == "csv":
        target = out / "monthly.csv"
        target.write_text("city,month,t\na,1,1.0\n", encoding="utf-8")
    else:
        xr = pytest.importorskip("xarray")
        pytest.importorskip("zarr")
        target = out / "monthly.zarr"
        xr.Dataset({"t": (("city", "month"), [[1.0]])}).to_zarr(target, mode="w")
    spec_plan(spec).stamp(target)
    assert load_plan(target) is not None
    return target


@pytest.mark.parametrize("kind", ["csv", "zarr"])
def test_needs_lists_the_config_and_the_sources(
    spec: Path, kind: str, capsys: pytest.CaptureFixture[str]
) -> None:
    target = _stamped(spec, kind)
    main(["needs", str(target), "--json"])
    report = json.loads(capsys.readouterr().out)
    files = {f["path"]: f for f in report["files"]}
    assert files["spec.yaml"]["role"] == "config"
    assert files["spec.yaml"]["status"] == "present, hash matches"
    assert files["data/daily.csv"]["role"] == "source"
    assert files["data/daily.csv"]["status"].startswith("present")
    assert report["base"] == "config hash"
    assert str(spec.parent) not in json.dumps(report)


def test_a_missing_source_is_reported_missing(
    spec: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    target = _stamped(spec, "csv")
    (spec.parent / "data" / "daily.csv").unlink()
    main(["needs", str(target), "--json"])
    files = {f["path"]: f for f in json.loads(capsys.readouterr().out)["files"]}
    assert files["data/daily.csv"]["status"] == "missing"


def test_needs_reads_the_spec_itself(spec: Path, capsys: pytest.CaptureFixture[str]) -> None:
    main(["needs", str(spec), "--json"])
    files = {f["path"]: f for f in json.loads(capsys.readouterr().out)["files"]}
    assert files["spec.yaml"]["status"] == "present, hash matches"
    assert files["data/daily.csv"]["role"] == "source"


@pytest.mark.parametrize("kind", ["csv", "zarr"])
def test_orphans_do_not_list_the_config_or_the_sources(
    spec: Path, kind: str, capsys: pytest.CaptureFixture[str]
) -> None:
    target = _stamped(spec, kind)
    main(["orphans", str(spec.parent), "--plans", str(target.parent), "--json"])
    listed = json.dumps(json.loads(capsys.readouterr().out))
    assert "spec.yaml" not in listed and "daily.csv" not in listed


def test_root_gives_the_base_when_the_spec_is_not_beside_the_output(
    spec: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    target = _stamped(spec, "csv")
    moved = tmp_path / "elsewhere" / target.name
    moved.parent.mkdir()
    moved.write_bytes(target.read_bytes())
    (moved.parent / (target.name + ".plan.json")).write_bytes(
        (target.parent / (target.name + ".plan.json")).read_bytes()
    )
    main(["needs", str(moved), "--root", str(spec.parent), "--json"])
    files = {f["path"]: f for f in json.loads(capsys.readouterr().out)["files"]}
    assert files["data/daily.csv"]["status"].startswith("present")


def test_a_plan_read_from_a_stamp_says_no_data_file_was_read(
    spec: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    target = _stamped(spec, "csv")
    main(["show", str(target)])
    out = capsys.readouterr().out
    assert "no data file was read" in out
    assert "no file was read" not in out
