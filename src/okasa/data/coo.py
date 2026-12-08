"""Detect and validate a sparse matrix stored as COO long form in NetCDF.

Only the three variables of the triples are read, for validation. The dense
matrix is never built. The thumbnail is binned from the triples.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import xarray as xr

MAX_CELLS = 40
_ALIASES = {
    "per_source": "per_source",
    "per_row": "per_source",
    "source": "per_source",
    "per_destination": "per_destination",
    "per_target": "per_destination",
    "per_column": "per_destination",
    "destination": "per_destination",
    "target": "per_destination",
}


def _roles(ds: xr.Dataset) -> tuple[str, str, str] | None:
    """Return (source, target, weight) variable names when the file looks like COO."""
    if len(ds.sizes) != 1 or "weight" not in ds.variables:
        return None
    (dim,) = ds.sizes
    weight = ds["weight"]
    if weight.dims != (dim,) or weight.dtype.kind != "f":
        return None
    others = [str(n) for n in ds.variables if n != "weight" and ds[n].dims == (dim,)]
    others = [n for n in others if n != dim]
    if len(others) != 2:
        return None
    return others[0], others[1], "weight"


def _bin(index: np.ndarray, n: int, bins: int) -> np.ndarray:
    binned: np.ndarray = index.astype(np.int64) * bins // max(n, 1)
    clipped: np.ndarray = np.clip(binned, 0, bins - 1)
    return clipped


def _sums_ok(group: np.ndarray, weight: np.ndarray) -> tuple[int, int]:
    sums = np.bincount(group, weights=weight)
    sums = sums[np.bincount(group) > 0]
    return int(np.isclose(sums, 1.0, atol=1e-4).sum()), int(sums.size)


def analyse(
    source: np.ndarray, target: np.ndarray, weight: np.ndarray, attr: str | None
) -> dict[str, Any]:
    """Validate and bin the triples. ``attr`` is the normalization attribute, if any."""
    s_labels, s_idx = np.unique(source, return_inverse=True)
    t_labels, t_idx = np.unique(target, return_inverse=True)
    ns, nt = int(s_labels.size), int(t_labels.size)
    normalization = _ALIASES.get(str(attr).strip().lower()) if attr else None
    axis = normalization or "per_source"
    ok, checked = _sums_ok(t_idx if axis == "per_destination" else s_idx, weight)
    rows, cols = min(MAX_CELLS, ns), min(MAX_CELLS, nt)
    grid: np.ndarray = np.zeros((rows, cols), dtype=np.int64)
    np.add.at(grid, (_bin(s_idx, ns, rows), _bin(t_idx, nt, cols)), 1)
    return {
        "n_source": ns,
        "n_target": nt,
        "nnz": int(weight.size),
        "density": float(weight.size / (ns * nt)) if ns and nt else 0.0,
        "normalization": normalization,
        "attribute": None if attr is None else str(attr),
        "axis": axis,
        "checked": checked,
        "sums_ok": ok,
        "thumbnail": grid.tolist(),
    }


def detect_coo(path: Path, ds: xr.Dataset) -> dict[str, Any] | None:
    """Return the COO findings of a NetCDF file, or None when it is not a COO matrix."""
    roles = _roles(ds)
    if roles is None:
        return None
    src, tgt, wgt = roles
    attr = ds.attrs.get("normalization", ds[wgt].attrs.get("normalization"))
    # A plain read without dask: three small variables, for validation only.
    with xr.open_dataset(path, engine="h5netcdf") as raw:
        s, t, w = (np.asarray(raw[n].values) for n in (src, tgt, wgt))
    found = analyse(s, t, w.astype("float64"), attr)
    found.update(
        {
            "source": src,
            "target": tgt,
            "weight": wgt,
            "variables": [src, tgt, wgt],
            "read_bytes": int(s.nbytes + t.nbytes + w.nbytes),
        }
    )
    return found
