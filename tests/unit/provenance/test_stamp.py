"""Stamps on outputs, read back, and the CF attributes they carry."""

from __future__ import annotations

import re
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import xarray as xr

from okasa.provenance import PlanDocument, find_plan, load_plan, plan
from okasa.provenance.stamp import CF_METHODS, cell_methods, history
from tests.unit.provenance.conftest import RUN_TIME


@pytest.fixture(scope="module")
def document(cil_demo: Path) -> PlanDocument:
    return plan(
        cil_demo / "config.synthetic.toml",
        adapter="cil_regionalization",
        inspect=True,
        run_time=RUN_TIME,
    )


def _dataset() -> xr.Dataset:
    return xr.Dataset({"value": (("target", "window"), np.zeros((7, 3), "float32"))})


def test_cf_texts(document: PlanDocument) -> None:
    lines = history(document).splitlines()
    assert len(lines) == len(document.steps) + 1
    assert lines[0].startswith(RUN_TIME) and "plan of config.synthetic.toml" in lines[0]
    assert any("2.2 contract Y = Σr X W [data.kind]" in line for line in lines)
    methods = cell_methods(document)
    assert methods.startswith("hierid: sum (comment: step 2.2, into target)")
    assert "year: mean" in methods
    # the mean step 3.1 is a mean over the sample. The quantile step 3.2 has no word in CF
    # Table E.1, so it is not a method
    assert "batch: gcm: mean (comment: step 3.1 reduce)" in methods
    assert "quantile" not in methods and "3.2" not in methods
    assert any(line.split(": ", 1)[1].startswith("3.2 statistic") for line in lines)


def test_every_cell_method_is_a_word_of_cf_table_e1(document: PlanDocument) -> None:
    """CF 1.13 section 7.3: name: method pairs, the method from Appendix E, Table E.1."""
    text = re.sub(r"\([^)]*\)", "", cell_methods(document))  # drop the (comment: ...) parts
    words = re.findall(r"((?:[\w]+: )+)(\w+)", text)
    assert words, "the cil plan has contractions and reductions"
    assert {method for _, method in words} <= CF_METHODS
    assert {"quantile", "quantiles", "percentile"}.isdisjoint(CF_METHODS)


def test_a_quantile_step_is_left_out_of_cell_methods(document: PlanDocument) -> None:
    steps = [s for s in document.steps if s.order_statistic]
    assert [s.number for s in steps] == ["3.2"]
    only = document.model_copy(update={"steps": steps})
    assert cell_methods(only) == ""


def test_stamp_a_dataset_in_memory(document: PlanDocument) -> None:
    ds = _dataset()
    ds.attrs["history"] = "older line"
    stamped = document.stamp(ds)
    assert "okasa_plan" not in ds.attrs, "the input is not changed"
    assert stamped.attrs["history"].endswith("\nolder line")
    assert stamped["value"].attrs["cell_methods"] == cell_methods(document)
    assert stamped.attrs["provenance"].startswith("<?xml")
    assert load_plan(stamped) == document


@pytest.mark.parametrize("kind", ["nc", "zarr", "parquet", "csv", "svg"])
def test_stamp_a_file_and_read_it_back(document: PlanDocument, tmp_path: Path, kind: str) -> None:
    path = tmp_path / f"synthetic_extensive_rcp85.{kind}"
    if kind == "nc":
        _dataset().to_netcdf(path, engine="h5netcdf")
    elif kind == "zarr":
        _dataset().to_zarr(path, mode="w")
    elif kind == "parquet":
        pd.DataFrame({"target": ["A"], "value": [1.0]}).to_parquet(path)
    elif kind == "csv":
        pd.DataFrame({"target": ["A"], "value": [1.0]}).to_csv(path, index=False)
    else:
        path.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="4" height="4"/>')
    assert document.stamp(path) == path
    assert load_plan(path) == document
    assert (tmp_path / "synthetic_extensive_rcp85_provenance.xml").exists()
    assert (tmp_path / "synthetic_extensive_rcp85_provenance.json").exists()
    if kind == "nc":
        with xr.open_dataset(path, engine="h5netcdf") as ds:
            assert ds["value"].attrs["cell_methods"] == cell_methods(document)
            assert "provenance" in ds.attrs
    if kind == "zarr":
        with xr.open_zarr(path) as ds:
            assert ds.attrs["history"].splitlines()[0].startswith(RUN_TIME)
    if kind == "parquet":
        assert pd.read_parquet(path)["value"].tolist() == [1.0], "the data is kept"
    if kind == "csv":
        assert (tmp_path / "synthetic_extensive_rcp85.csv.plan.json").exists()
    if kind == "svg":
        document.stamp(path)
        assert path.read_text().count('id="okasa-plan"') == 1, "a second stamp replaces the first"


def test_a_frame_carries_the_plan_in_attrs(document: PlanDocument) -> None:
    frame = document.stamp(pd.DataFrame({"a": [1]}))
    assert load_plan(frame) == document


def test_files_without_a_plan(document: PlanDocument, tmp_path: Path) -> None:
    path = tmp_path / "plain.csv"
    path.write_text("a\n1\n")
    assert find_plan(path) is None and find_plan(tmp_path / "missing.nc") is None
    with pytest.raises(ValueError, match="holds no okasa plan"):
        load_plan(path)
    with pytest.raises(FileNotFoundError, match="does not exist"):
        document.stamp(tmp_path / "missing.nc")


def test_stamp_refuses_other_objects(document: PlanDocument) -> None:
    with pytest.raises(TypeError, match="cannot stamp a list"):
        document.stamp([1, 2])
