"""Zarr and NetCDF through xarray. Variables stay dask-backed. Nothing is computed."""

from __future__ import annotations

import math
import warnings
from pathlib import Path
from typing import Any

import xarray as xr

from okasa.data.coo import detect_coo
from okasa.data.meta import disk_size, is_synthetic, short, short_attrs

MAX_VARIABLES = 40


def open_dataset(path: Path, fmt: str) -> xr.Dataset:
    """Open a store as a lazy dataset. Zarr v2 and v3, consolidated or not."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        if fmt == "ZARR":
            return xr.open_zarr(path, consolidated=None)
        return xr.open_dataset(path, engine="h5netcdf", chunks={})


def _label(value: Any) -> str:
    text = str(value.item() if hasattr(value, "item") else value)
    return text[:10] if "T00:00:00" in text else text


def _coords(ds: xr.Dataset) -> dict[str, list[Any]]:
    """First label, last label and count of each index coordinate."""
    out: dict[str, list[Any]] = {}
    for dim in ds.dims:
        if dim in ds.indexes:
            index = ds.indexes[str(dim)]
            if len(index):
                out[str(dim)] = [_label(index[0]), _label(index[-1]), len(index)]
    return out


def _variable(name: str, var: xr.DataArray) -> dict[str, Any]:
    return {
        "name": str(name),
        "dims": [str(d) for d in var.dims],
        "dtype": str(var.dtype),
        "units": short(var.attrs["units"]) if "units" in var.attrs else None,
        "nbytes": int(var.nbytes),
    }


def _main(ds: xr.Dataset) -> str | None:
    names = [str(n) for n in ds.data_vars]
    return max(names, key=lambda n: ds[n].nbytes) if names else None


def read_xarray(path: Path, fmt: str) -> tuple[dict[str, Any], xr.Dataset]:
    """Return the metadata dictionary and the lazy dataset of a Zarr or NetCDF file."""
    ds = open_dataset(path, fmt)
    attrs = short_attrs(ds.attrs)
    meta: dict[str, Any] = {
        "format": fmt,
        "name": path.name,
        "path": str(path),
        "disk_bytes": disk_size(path),
        "lazy": True,
        "scanned": False,
        "attrs": attrs,
        "synthetic": is_synthetic(attrs),
        "sizes": {str(k): int(v) for k, v in ds.sizes.items()},
        "chunks": None,
        "dtype": None,
        "nbytes": None,
        "n_chunks": None,
        "main": None,
        "chunk_lanes": [],
        "variables": [_variable(str(n), ds[n]) for n in list(ds.data_vars)[:MAX_VARIABLES]],
        "n_variables": len(ds.data_vars),
        "coords": _coords(ds),
        "coo": None,
    }
    coo = detect_coo(path, ds) if fmt == "NETCDF" else None
    if coo is not None:
        meta["coo"] = coo
        meta["sizes"] = {coo["source"]: coo["n_source"], coo["target"]: coo["n_target"]}
        meta["coords"] = {}
        meta["variables"] = [v for v in meta["variables"] if v["name"] in coo["variables"]]
        meta["nbytes"] = coo["read_bytes"]
        meta["main"] = "weight"
        return meta, ds
    main = _main(ds)
    if main is not None:
        var = ds[main]
        meta["main"] = main
        meta["dtype"] = str(var.dtype)
        meta["nbytes"] = int(var.nbytes)
        if var.chunks is not None:
            lanes = [
                {
                    "dim": str(dim),
                    "size": int(sum(sizes)),
                    "chunk": int(sizes[0]),
                    "n": len(sizes),
                    "sizes": [int(s) for s in sizes[:24]],
                }
                for dim, sizes in zip(var.dims, var.chunks, strict=True)
            ]
            meta["chunk_lanes"] = lanes
            meta["chunks"] = {lane["dim"]: lane["chunk"] for lane in lanes}
            meta["n_chunks"] = math.prod(lane["n"] for lane in lanes)
    return meta, ds
