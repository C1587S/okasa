"""Tests for okasa.data: lazy open, metadata, COO detection, tables, binding and cards."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest

# the data extra is optional. Without it this module is skipped, not an error
dask = pytest.importorskip("dask", reason="needs the data extra")
np = pytest.importorskip("numpy", reason="needs the data extra")
xr = pytest.importorskip("xarray", reason="needs the data extra")
pytest.importorskip("zarr", reason="needs the data extra")

from dask.callbacks import Callback  # noqa: E402

import okasa as dt  # noqa: E402
from okasa.testing import check_scene, check_svg  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import data_fixtures as fx  # noqa: E402

THEMES = ("light", "dark", "mono")


class NoCompute(Callback):
    """Fail on any dask compute."""

    def _start(self, dsk: Any) -> None:
        raise AssertionError("a dask compute was started")


def themes() -> list[str]:
    from okasa.themes import available_themes

    return available_themes()


# ------------------------------------------------------------------ 1. lazy


@pytest.mark.parametrize("kind", ["zarr", "netcdf", "coo"])
def test_open_computes_nothing(tmp_path: Path, kind: str) -> None:
    path = {
        "zarr": fx.write_leaves_zarr,
        "netcdf": fx.write_leaves_netcdf,
        "coo": fx.write_coo_netcdf,
    }[kind](tmp_path)
    with NoCompute():
        ref = dt.open(path)
        ref.describe()
        ref.summary()
        ref.to_svg()
        ref._repr_html_()
    for name, var in ref.dataset.data_vars.items():
        assert var.chunks is not None, name
        assert not var._in_memory, name


def test_guard_raises_on_compute(tmp_path: Path) -> None:
    ref = dt.open(fx.write_leaves_zarr(tmp_path))
    var = ref.dataset["rebased"]
    with NoCompute(), pytest.raises(AssertionError, match="dask compute"):
        var.compute()


# ------------------------------------------------------------------ 2. metadata


@pytest.mark.parametrize("zarr_format", [2, 3])
@pytest.mark.parametrize("consolidated", [None, False])
def test_zarr_metadata(tmp_path: Path, zarr_format: int, consolidated: bool | None) -> None:
    path = fx.write_leaves_zarr(tmp_path, zarr_format=zarr_format, consolidated=consolidated)
    ref = dt.open(path)
    assert ref.format == "ZARR"
    assert ref.name == "leaves.zarr"
    assert ref.sizes == {"hierid": 40, "year": 20, "batch": 15, "gcm": 4, "rcp": 2}
    assert ref.chunks == {"hierid": 10, "year": 20, "batch": 5, "gcm": 4, "rcp": 1}
    info = ref.describe()
    assert info["dtype"] == "float32"
    assert info["n_chunks"] == 4 * 1 * 3 * 1 * 2
    assert info["nbytes"] == 40 * 20 * 15 * 4 * 2 * 4
    assert {v["name"] for v in info["variables"]} == {"rebased", "scale"}
    rebased = next(v for v in info["variables"] if v["name"] == "rebased")
    assert rebased["units"] == "deaths per 100k"
    assert info["coords"]["hierid"] == ["R000", "R039", 40]
    assert info["coords"]["year"] == ["2020", "2039", 20]
    assert info["synthetic"] is True
    json.dumps(info)


def test_netcdf_metadata(tmp_path: Path) -> None:
    ref = dt.open(fx.write_leaves_netcdf(tmp_path))
    assert ref.format == "NETCDF"
    assert ref.sizes == {"hierid": 12, "year": 6, "batch": 3, "gcm": 4, "rcp": 2}
    assert ref.chunks == {"hierid": 6, "year": 6, "batch": 3, "gcm": 4, "rcp": 1}
    bound = ref.summary()
    assert bound.extra["coords"]["gcm"] == ["ACCESS", "MIROC"]
    assert bound.variables == ("rebased", "scale")
    assert bound.attrs["synthetic"] == "true"
    assert bound.lazy is True
    assert isinstance(ref.dataset, xr.Dataset)


def test_many_chunks_use_an_ellipsis(tmp_path: Path) -> None:
    ds = xr.Dataset({"v": (("t",), np.zeros(300, dtype="float32"))}, attrs={"synthetic": "true"})
    ds = ds.chunk({"t": 5})
    ds.to_zarr(tmp_path / "long.zarr", mode="w", consolidated=False)
    ref = dt.open(tmp_path / "long.zarr")
    assert ref.chunks == {"t": 5}
    assert ref.describe()["n_chunks"] == 60
    texts = [t.plain for t, _ in ref.scene().texts()]
    assert "…" in texts
    assert "300 · 60 × 5" in texts
    ref.to_svg(tmp_path / "long.svg")
    check_svg((tmp_path / "long.svg").read_text())


# ------------------------------------------------------------------ 3. COO


def test_coo_per_source(tmp_path: Path) -> None:
    ref = dt.open(fx.write_coo_netcdf(tmp_path))
    coo = ref.summary().extra["coo"]
    assert coo["normalization"] == "per_source"
    assert coo["source"] == "hierid"
    assert coo["target"] == "gid_1"
    assert coo["n_source"] == 40
    assert coo["checked"] == coo["sums_ok"] == 40
    assert coo["nnz"] == 40 + 10
    assert coo["read_bytes"] > 0
    assert ref.sizes == {"hierid": 40, "gid_1": 6}
    assert ref.chunks is None


def test_coo_broken_row(tmp_path: Path) -> None:
    ref = dt.open(fx.write_coo_netcdf(tmp_path, broken=1))
    coo = ref.summary().extra["coo"]
    assert coo["sums_ok"] == coo["checked"] - 1
    assert coo["checked"] == 40


def test_coo_per_destination(tmp_path: Path) -> None:
    path = fx.write_coo_netcdf(tmp_path, normalization="per_destination", n_target=5)
    coo = dt.open(path).summary().extra["coo"]
    assert coo["normalization"] == "per_destination"
    assert coo["checked"] == coo["sums_ok"] == 5
    texts = [t.plain for t, _ in dt.open(path).scene().texts()]
    assert any("for 5/5 destinations" in t for t in texts)


def test_coo_thumbnail_is_binned(tmp_path: Path) -> None:
    path = fx.write_coo_netcdf(tmp_path, n_source=500, n_target=120, name="big.nc")
    ref = dt.open(path)
    grid = ref.describe()["coo"]["thumbnail"]
    assert len(grid) <= 40 and all(len(r) <= 40 for r in grid)
    assert sum(sum(r) for r in grid) == ref.summary().extra["coo"]["nnz"]
    assert ref.sizes == {"hierid": 500, "gid_1": 120}
    assert "thumbnail" not in ref.summary().extra["coo"]


def test_coo_binds_with_checks(tmp_path: Path, aggregation: dt.Flow) -> None:
    aggregation.bind("weights", dt.open(fx.write_coo_netcdf(tmp_path)))
    labels = [c.label for c in aggregation.model().checks]
    assert "normalization is per_source" in labels
    assert any("for 40/40 sources" in label for label in labels)


# ------------------------------------------------------------------ 4. CSV


def test_csv_grid(tmp_path: Path) -> None:
    ref = dt.open(fx.write_grid_csv(tmp_path))
    info = ref.describe()
    assert ref.format == "CSV"
    assert ref.sizes == {"hierid": 5, "year": 4, "gcm": 3}
    assert ref.chunks is None
    assert info["lazy"] is False
    assert info["constants"] == {"units": "deaths", "synthetic": "True"}
    assert info["value_columns"] == ["value"]
    assert info["n_rows"] == 60
    assert len(info["preview"]) == 4
    bound = ref.summary()
    assert bound.lazy is False
    assert bound.extra["grid"] == [["hierid", 5], ["year", 4], ["gcm", 3]]


def test_csv_incomplete_grid(tmp_path: Path) -> None:
    ref = dt.open(fx.write_grid_csv(tmp_path, drop_row=True))
    assert ref.sizes == {}
    assert "grid" not in ref.summary().extra
    texts = [t.plain for t, _ in ref.scene().texts()]
    assert "no regular grid found" in texts


# ------------------------------------------------------------------ 5. Parquet


def test_parquet_metadata_and_scan(tmp_path: Path) -> None:
    pytest.importorskip("pyarrow")
    path = fx.write_grid_parquet(tmp_path)
    ref = dt.open(path)
    info = ref.describe()
    assert ref.format == "PARQUET"
    assert info["n_rows"] == 60
    assert info["row_groups"] == 3
    assert [c["name"] for c in info["columns"]][:3] == ["hierid", "year", "gcm"]
    assert info["lazy"] is True
    assert ref.sizes == {}
    scanned = dt.open(path, scan=True)
    assert scanned.sizes == {"hierid": 5, "year": 4, "gcm": 3}
    assert scanned.summary().lazy is False


# ------------------------------------------------------------------ 6. errors


def test_missing_file(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError, match="nothing.zarr") as error:
        dt.open(tmp_path / "nothing.zarr")
    assert "ZARR" in str(error.value)


def test_unknown_suffix(tmp_path: Path) -> None:
    path = tmp_path / "data.xyz"
    path.write_text("a,b\n1,2\n")
    with pytest.raises(ValueError, match=r"data\.xyz") as error:
        dt.open(path)
    assert "PARQUET" in str(error.value)
    assert dt.open(path, format="csv").format == "CSV"
    with pytest.raises(ValueError, match="unknown format"):
        dt.open(path, format="tiff")


# ------------------------------------------------------------------ 7. binding


def test_bind_ref_and_path(tmp_path: Path, aggregation: dt.Flow) -> None:
    path = fx.write_leaves_zarr(tmp_path)
    aggregation.bind("leaves", dt.open(path))
    model = aggregation.model()
    leaves = next(n for n in model.nodes if n.id == "leaves")
    assert leaves.bound is not None
    assert {d.name: d.size for d in leaves.dims or ()}["year"] == 20
    assert any(c.label == "dimensions match the file" for c in model.checks)
    aggregation.unbind()
    aggregation.bind("leaves", str(path))
    assert aggregation.bindings["leaves"].sizes["hierid"] == 40


# ------------------------------------------------------------------ 8. cards


def _all_refs(tmp_path: Path) -> list[Any]:
    refs = [
        dt.open(fx.write_leaves_zarr(tmp_path)),
        dt.open(fx.write_leaves_netcdf(tmp_path)),
        dt.open(fx.write_coo_netcdf(tmp_path)),
        dt.open(fx.write_grid_csv(tmp_path)),
        dt.open(fx.write_grid_csv(tmp_path, drop_row=True, name="bad.csv")),
    ]
    try:
        import pyarrow  # noqa: F401
    except ImportError:  # pragma: no cover
        return refs
    path = fx.write_grid_parquet(tmp_path)
    return [*refs, dt.open(path), dt.open(path, scan=True)]


def test_cards_pass_checks(tmp_path: Path) -> None:
    for ref in _all_refs(tmp_path):
        for theme in themes():
            for width in (420, 700):
                scene = ref.scene(theme=theme, width=width)
                check_scene(scene, max_width=width)
                assert scene.title == f"Data card: {ref.name}"
                svg = ref.to_svg(theme=theme, width=width)
                check_svg(svg)
                assert svg == ref.to_svg(theme=theme, width=width)


def test_card_notices(tmp_path: Path) -> None:
    for ref in _all_refs(tmp_path):
        texts = " ".join(t.plain for t, _ in ref.scene().texts())
        if ref.format == "CSV":
            assert "rows scanned (CSV has no lazy schema)" in texts
        elif ref.describe().get("coo"):
            assert "every weight entry read" in texts and "dense matrix not built" in texts
        elif ref.describe()["lazy"]:
            assert "not loaded" in texts
        if ref.describe()["synthetic"]:
            assert "SYNTHETIC" in texts
        if ref.format in ("ZARR", "NETCDF") and not ref.describe()["coo"]:
            assert "units unknown" in texts


def test_notebook_display(tmp_path: Path) -> None:
    ref = dt.open(fx.write_leaves_netcdf(tmp_path))
    assert ref._repr_svg_().startswith("<svg")
    assert "overflow-x:auto" in ref._repr_html_()
    out = tmp_path / "card.svg"
    svg = ref.to_svg(out)
    assert out.read_text(encoding="utf-8") == svg
    assert "leaves.nc" in repr(ref)


def test_no_dask_compute_in_card_rendering(tmp_path: Path) -> None:
    ref = dt.open(fx.write_leaves_zarr(tmp_path))
    with dask.config.set(scheduler="synchronous"), NoCompute():
        ref.scene(theme="dark", width=700)


def test_csv_with_one_text_index_column(tmp_path) -> None:
    """A table with one unique text column is a one-dimensional grid."""
    path = tmp_path / "weights_synthetic.csv"
    path.write_text("model,weight\nA,0.2\nB,0.3\nC,0.5\n", encoding="utf-8")
    ref = dt.open(path)
    assert ref.sizes == {"model": 3}
    ids = tmp_path / "ids_synthetic.csv"
    ids.write_text("row,value\n1,0.2\n2,0.3\n3,0.5\n", encoding="utf-8")
    assert dt.open(ids).sizes == {}  # a numeric row id is not an index
