"""Small synthetic files for the data adapter tests. Every file is labelled synthetic."""

from __future__ import annotations

import warnings
from pathlib import Path

import numpy as np
import pandas as pd
import xarray as xr


def _leaves(n_hier: int, n_year: int, n_batch: int, seed: int = 1) -> xr.Dataset:
    rng = np.random.default_rng(seed)
    dims = ("hierid", "year", "batch", "gcm", "rcp")
    shape = (n_hier, n_year, n_batch, 4, 2)
    values = rng.normal(size=shape).astype("float32")
    coords = {
        "hierid": [f"R{i:03d}" for i in range(n_hier)],
        "year": np.arange(2020, 2020 + n_year),
        "batch": np.arange(n_batch),
        "gcm": ["ACCESS", "CanESM", "GFDL", "MIROC"],
        "rcp": ["rcp45", "rcp85"],
    }
    var = xr.DataArray(values, dims=dims, coords=coords, attrs={"units": "deaths per 100k"})
    ds = xr.Dataset({"rebased": var, "scale": (("hierid",), rng.random(n_hier).astype("float32"))})
    ds.attrs = {"title": "synthetic leaves", "synthetic": "true", "source": "tests"}
    return ds


def write_leaves_zarr(
    directory: Path, *, zarr_format: int = 3, consolidated: bool | None = None
) -> Path:
    """Write the leaves store: hierid 40, year 20, batch 15, gcm 4, rcp 2, float32."""
    path = Path(directory) / "leaves.zarr"
    ds = _leaves(40, 20, 15).chunk({"hierid": 10, "year": 20, "batch": 5, "gcm": 4, "rcp": 1})
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        ds.to_zarr(path, mode="w", zarr_format=zarr_format, consolidated=consolidated)
    return path


def write_leaves_netcdf(directory: Path) -> Path:
    """Write a smaller NetCDF file with the same dimensions."""
    path = Path(directory) / "leaves.nc"
    ds = _leaves(12, 6, 3)
    encoding = {"rebased": {"chunksizes": (6, 6, 3, 4, 1)}}
    ds.to_netcdf(path, engine="h5netcdf", encoding=encoding)
    return path


def write_coo_netcdf(
    directory: Path,
    *,
    n_source: int = 40,
    n_target: int = 6,
    normalization: str = "per_source",
    broken: int = 0,
    name: str = "weights.nc",
    seed: int = 2,
) -> Path:
    """Write weights in COO long form. Some sources split over two targets.

    With ``per_source`` each source sums to one. With ``per_destination`` each
    target sums to one. ``broken`` scales the weights of that many groups by 0.5.
    """
    rng = np.random.default_rng(seed)
    src: list[int] = []
    tgt: list[int] = []
    wgt: list[float] = []
    if normalization == "per_source":
        for s in range(n_source):
            first = int(rng.integers(n_target))
            if s % 4 == 0 and n_target > 1:
                second = (first + 1) % n_target
                share = float(rng.uniform(0.2, 0.8))
                src += [s, s]
                tgt += [first, second]
                wgt += [share, 1.0 - share]
            else:
                src.append(s)
                tgt.append(first)
                wgt.append(1.0)
        group = np.array(src)
    else:
        for t in range(n_target):
            members = [s for s in range(n_source) if s % n_target == t]
            shares = rng.random(len(members)) + 0.1
            shares = shares / shares.sum()
            src += members
            tgt += [t] * len(members)
            wgt += [float(x) for x in shares]
        group = np.array(tgt)
    weight = np.array(wgt, dtype="float64")
    for g in range(broken):
        weight[group == g] *= 0.5
    ds = xr.Dataset(
        {
            "hierid": ("pair", np.array([f"R{i:04d}" for i in src])),
            "gid_1": ("pair", np.array([f"G{i}" for i in tgt])),
            "weight": ("pair", weight),
        },
        attrs={"normalization": normalization, "synthetic": "true", "title": "synthetic weights"},
    )
    path = Path(directory) / name
    ds.to_netcdf(path, engine="h5netcdf")
    return path


def csv_frame(*, drop_row: bool = False) -> pd.DataFrame:
    """Return a complete 5 x 4 x 3 grid with a value column and constant columns."""
    rng = np.random.default_rng(3)
    rows = [(f"R{a}", 2020 + b, f"g{c}") for a in range(5) for b in range(4) for c in range(3)]
    frame = pd.DataFrame(rows, columns=["hierid", "year", "gcm"])
    frame["value"] = rng.normal(size=len(frame)).round(4)
    frame["units"] = "deaths"
    frame["synthetic"] = "true"
    return frame.iloc[1:] if drop_row else frame


def write_grid_csv(directory: Path, *, drop_row: bool = False, name: str = "grid.csv") -> Path:
    """Write the grid table as CSV."""
    path = Path(directory) / name
    csv_frame(drop_row=drop_row).to_csv(path, index=False)
    return path


def write_grid_parquet(directory: Path, name: str = "grid.parquet") -> Path:
    """Write the grid table as Parquet in several row groups."""
    path = Path(directory) / name
    csv_frame().to_parquet(path, index=False, row_group_size=25)
    return path
