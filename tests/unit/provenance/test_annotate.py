"""Annotations of a plan: keys, values, size, versions and the stamp round trip."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import xarray as xr

from okasa.provenance import PlanDocument, find_plan, plan
from okasa.provenance.annotate import MAX_BYTES
from okasa.provenance.stamp import history
from tests.unit.provenance.conftest import RUN_TIME


@pytest.fixture
def document(cil_demo: Path) -> PlanDocument:
    return plan(
        cil_demo / "config.synthetic.toml",
        adapter="cil_regionalization",
        inspect=True,
        run_time=RUN_TIME,
    )


def test_a_plan_without_annotations_is_written_as_before(document: PlanDocument) -> None:
    """A plan is format 1. It has no annotations key."""
    data = json.loads(document.to_json())
    assert data["format_version"] == 1
    assert "annotations" not in data
    assert PlanDocument.from_json(document.to_json()) == document


def test_annotations_read_back(document: PlanDocument) -> None:
    returned = document.annotate(None, {"user.note": "first run", "git.commit": "c700662"})
    assert returned is document
    document.annotate("2.2", {"user.score": 1.5, "user.tags": ["a", {"b": None}]})
    data = json.loads(document.to_json())
    assert data["format_version"] == 1
    assert data["annotations"]["steps"] == {
        "apply": {"user.score": 1.5, "user.tags": ["a", {"b": None}]}
    }
    assert PlanDocument.from_json(document.to_json()).to_json() == document.to_json()


def test_version_1_with_the_field_still_reads(document: PlanDocument) -> None:
    data = json.loads(document.to_json())
    data["annotations"] = {"run": {"user.a": 1}, "steps": {}}
    assert PlanDocument.model_validate(data).annotations.run == {"user.a": 1}


def test_none_removes_a_key_and_an_empty_plan_drops_the_annotations(
    document: PlanDocument,
) -> None:
    document.annotate("apply", {"user.a": 1})
    document.annotate("2.2", {"user.a": None})
    assert document.annotations.steps == {}
    data = json.loads(document.to_json())
    assert data["format_version"] == 1 and "annotations" not in data


@pytest.mark.parametrize(
    "key",
    ["note", "other.note", "user.", "user.Note", "user.a b", "slurm.account", "slurm.user"],
)
def test_bad_keys_are_refused(document: PlanDocument, key: str) -> None:
    with pytest.raises(ValueError, match="annotation key"):
        document.annotate(None, {key: 1})


@pytest.mark.parametrize(
    "value",
    ["/home/me", "~/x", "C:\\data", "c:/data", ["ok", "/nested"], {"k": "/nested"}],
)
def test_absolute_paths_are_refused(document: PlanDocument, value: object) -> None:
    with pytest.raises(ValueError, match="absolute path"):
        document.annotate(None, {"user.path": value})
    assert not document.annotations


@pytest.mark.parametrize("value", [float("nan"), float("inf"), {"a": float("-inf")}, {1, 2}])
def test_values_must_be_json(document: PlanDocument, value: object) -> None:
    with pytest.raises(ValueError):
        document.annotate(None, {"user.v": value})


def test_relative_paths_and_odd_text_are_fine(document: PlanDocument) -> None:
    document.annotate(None, {"user.a": "data/x.nc", "user.b": "c:", "user.c": " /x"})
    assert document.annotations.run["user.c"] == " /x"


def test_a_step_is_given_by_id_or_number(document: PlanDocument) -> None:
    document.annotate("apply", {"user.a": 1})
    document.annotate("2.2", {"user.b": 2})
    assert document.annotations.steps["apply"] == {"user.a": 1, "user.b": 2}
    with pytest.raises(ValueError, match="no step 'nope'"):
        document.annotate("nope", {"user.a": 1})


def test_the_size_limit_fails_and_changes_nothing(document: PlanDocument) -> None:
    document.annotate(None, {"user.small": "x"})
    before = document.annotations.model_copy(deep=True)
    with pytest.raises(ValueError, match="limit"):
        document.annotate("apply", {"user.ok": 1, "user.big": "x" * MAX_BYTES})
    assert document.annotations == before
    document.annotate(None, {"user.fits": "x" * (MAX_BYTES - 200)})


def test_slurm_keys_need_the_allowlist_or_an_include(document: PlanDocument) -> None:
    document.annotate(None, {"slurm.job_id": "1", "slurm.state": "COMPLETED"})
    with pytest.raises(ValueError, match="allowlist"):
        document.annotate(None, {"slurm.user": "me"})
    document.annotate(None, {"slurm.user": "me", "slurm.included": ["User"]})
    assert document.annotations.run["slurm.user"] == "me"
    # A field named by hand may hold a path. An ordinary key may not.
    document.annotate(None, {"slurm.workdir": "/work/x", "slurm.included": ["User", "WorkDir"]})


def test_annotations_of_unknown_steps_do_not_load(document: PlanDocument) -> None:
    data = json.loads(document.to_json())
    data["annotations"] = {"run": {}, "steps": {"ghost": {"user.a": 1}}}
    with pytest.raises(ValueError, match="ghost"):
        PlanDocument.model_validate(data)


# ------------------------------------------------------------------ stamps


def _make(kind: str, path: Path) -> object:
    ds = xr.Dataset({"value": (("target", "window"), np.zeros((7, 3), "float32"))})
    if kind == "nc":
        ds.to_netcdf(path, engine="h5netcdf")
    elif kind == "zarr":
        ds.to_zarr(path, mode="w")
    elif kind == "parquet":
        pd.DataFrame({"target": ["A"], "value": [1.0]}).to_parquet(path)
    elif kind == "svg":
        path.write_text('<svg xmlns="http://www.w3.org/2000/svg"><rect/></svg>', encoding="utf-8")
    else:
        path.write_text("a,b\n1,2\n", encoding="utf-8")
    return path


@pytest.mark.parametrize("kind", ["nc", "zarr", "parquet", "csv", "svg"])
def test_annotations_survive_a_stamp_and_a_second_stamp_replaces_the_plan(
    document: PlanDocument, tmp_path: Path, kind: str
) -> None:
    path = tmp_path / f"out.{kind}"
    _make(kind, path)
    document.stamp(path, slurm=False)
    document.annotate("apply", {"user.note": "checked"})
    document.stamp(path, slurm=False)
    found = find_plan(path)
    assert found is not None
    assert found.annotations.steps == {"apply": {"user.note": "checked"}}
    assert found.to_json() == document.to_json()
    if kind in ("nc", "zarr"):
        text = _history(path, kind)
        assert text.count(history(document).splitlines()[0]) == 1
        assert len(text.splitlines()) == len(history(document).splitlines())


def _history(path: Path, kind: str) -> str:
    if kind == "zarr":
        import zarr

        return str(zarr.open_group(str(path), mode="r").attrs["history"])
    import h5netcdf

    with h5netcdf.File(path, "r") as handle:
        return str(handle.attrs["history"])


def test_a_dataset_restamped_keeps_one_history(document: PlanDocument) -> None:
    ds = xr.Dataset({"v": ("x", np.zeros(2))})
    once = document.stamp(ds, slurm=False)
    twice = document.stamp(once, slurm=False)
    assert twice.attrs["history"] == once.attrs["history"]
