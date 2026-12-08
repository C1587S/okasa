"""Data preview of the inspector.

Only in inspect mode, and only from files the config names. The read is lazy and bounded:
at most :data:`MAX_LINE` values for the line and :data:`TABLE_ROWS` x :data:`TABLE_COLS`
for the head table. Every other dimension is fixed at its first label. Nothing is computed
over the array. The payload carries the strings, so the viewer formats nothing.

No adapter stores the code that runs a step, so the preview has no code line.
"""

from __future__ import annotations

import math
import warnings
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from okasa.provenance.model import Output, PlanDocument, Step
from okasa.view.payload import PreviewLine, PreviewRow, PreviewTable, PreviewView

__all__ = ["MAX_LINE", "TABLE_COLS", "TABLE_ROWS", "preview_views"]

MAX_LINE = 1000
TABLE_ROWS = 5
TABLE_COLS = 4
#: Rows read from the head of a Parquet file.
_PARQUET_ROWS = 5000
_GRIDS = (".zarr", ".nc", ".nc4", ".netcdf", ".h5", ".hdf5")

_CONCEPT = "No preview: concept mode."
_NO_FILE = "No preview: no file in the config."
_MISSING = "No preview: the file named in the config is not here."


def _number(value: float) -> str:
    return "NaN" if math.isnan(value) else f"{value:.3g}".replace("−", "-")


def _label(value: Any) -> str:
    text = str(value.item() if hasattr(value, "item") else value)
    return text[:10] if "T00:00:00" in text else text


def _find(plan: PlanDocument, file: str, roots: list[Path]) -> Path | None:
    config = Path(plan.config.path).parent
    for base in [*roots, Path.cwd(), Path.cwd() / config]:
        candidate = base / file
        if candidate.exists():
            return candidate
    return None


def _is_time(plan: PlanDocument, name: str) -> bool:
    found = plan.dim(name)
    return found is not None and found.role == "time"


def _units(var: Any) -> str | None:
    units = var.attrs.get("units")
    return str(units)[:24] if units else None


def _grid(path: Path, out: Output, plan: PlanDocument) -> PreviewView | None:
    import numpy as np

    from okasa.data.xarray_adapter import open_dataset

    ds = open_dataset(path, "ZARR" if path.suffix == ".zarr" or path.is_dir() else "NETCDF")
    names = [str(n) for n in ds.data_vars]
    if not names:
        return None
    pick = next((n for n in (out.name, out.symbol) if n in names), None)
    if pick is None:
        pick = max(names, key=lambda n: ds[n].nbytes)
    var = ds[pick]
    plan_dims = [d.name for d in out.dims]
    file_dims = [str(d) for d in var.dims]
    if all(d in file_dims for d in plan_dims) and plan_dims:
        pairs = {d: d for d in plan_dims}
    elif len(plan_dims) == len(file_dims):
        pairs = dict(zip(plan_dims, file_dims, strict=True))
    else:
        pairs = {d: d for d in file_dims}
    order = [d for d in file_dims if d in pairs.values()] or file_dims
    back = {v: k for k, v in pairs.items()}
    time = next((d for d in order if _is_time(plan, back.get(d, d))), None)
    other = [d for d in order if d != time]

    def first(dim: str) -> str:
        index = ds.indexes.get(dim)
        return _label(index[0]) if index is not None and len(index) else "0"

    def name(dim: str) -> str:
        return back.get(dim, dim)

    fixed = dict.fromkeys(order, 0)
    view = PreviewView(
        title=_title(out, [(name(d), first(d)) for d in other], name(time) if time else None),
        synthetic=_synthetic(ds.attrs, plan, path),
        units=_units(var),
    )
    if time is not None:
        n = int(var.sizes[time])
        stride = max(1, math.ceil(n / MAX_LINE))
        cut = var.isel({**fixed, time: slice(0, None, stride)})
        values = np.asarray(cut.values, dtype="float64") if cut.dtype.kind in "iuf" else None
        index = ds.indexes.get(time)
        ends = (
            (_label(index[0]), _label(index[-1]))
            if index is not None and len(index)
            else ("0", str(n - 1))
        )
        if values is not None:
            view.line = _line(values, ends, stride, n)
    if other and var.dtype.kind in "iuf":
        rows_dim = other[0]
        cols_dim = other[1] if len(other) > 1 else None
        cut_dims = {**fixed, rows_dim: slice(0, TABLE_ROWS)}
        if cols_dim:
            cut_dims[cols_dim] = slice(0, TABLE_COLS)
        view.table = _grid_table(ds, var, order, rows_dim, cols_dim, cut_dims, name, time)
    return view if (view.line or view.table) else None


def _grid_table(
    ds: Any,
    var: Any,
    order: list[str],
    rows_dim: str,
    cols_dim: str | None,
    cut_dims: dict[str, Any],
    name: Any,
    time: str | None,
) -> PreviewTable | None:
    import numpy as np

    cut = var.isel(cut_dims)
    data = np.asarray(cut.transpose(rows_dim, *([cols_dim] if cols_dim else []), ...).values)
    data = (
        data.reshape(data.shape[0], -1)
        if cols_dim is None
        else data.reshape(data.shape[0], data.shape[1])
    )
    row_index = ds.indexes.get(rows_dim)
    col_index = ds.indexes.get(cols_dim) if cols_dim else None
    labels = [
        _label(row_index[i]) if row_index is not None else str(i) for i in range(data.shape[0])
    ]
    columns = (
        [_label(col_index[i]) if col_index is not None else str(i) for i in range(data.shape[1])]
        if cols_dim
        else ["value"]
    )
    held = ""
    if time is not None:
        t_index = ds.indexes.get(time)
        held = f"{name(time)} = {_label(t_index[0]) if t_index is not None and len(t_index) else 0}"
    rows = [
        PreviewRow(label=labels[i], cells=[_number(float(x)) for x in data[i, : len(columns)]])
        for i in range(data.shape[0])
    ]
    return PreviewTable(head=held, corner=name(rows_dim), columns=columns, rows=rows)


def _title(out: Output, fixed: list[tuple[str, str]], time: str | None) -> str:
    name = out.symbol or out.name
    held = ", ".join(f"{d}={v}" for d, v in fixed)
    text = f"{name}[{held}]" if held else name
    return f"{text} over {time}" if time else text


def _synthetic(attrs: Mapping[str, Any], plan: PlanDocument, path: Path) -> bool:
    flag = str(attrs.get("synthetic", "")).strip().lower() in {"true", "1", "yes"}
    return flag or "synthetic" in plan.config.path.lower() or "synthetic" in path.name.lower()


def _line(values: Any, ends: tuple[str, str], stride: int, total: int) -> PreviewLine | None:
    import numpy as np

    finite = values[np.isfinite(values)]
    if finite.size == 0:
        return None
    return PreviewLine(
        values=[None if not math.isfinite(v) else float(v) for v in values.tolist()],
        first=ends[0],
        last=ends[1],
        low=_number(float(finite.min())),
        high=_number(float(finite.max())),
        nan=int(values.size - finite.size),
        stride=stride,
        total=total,
    )


def _parquet(path: Path, out: Output, plan: PlanDocument) -> PreviewView | None:
    import numpy as np
    import pyarrow.parquet as pq

    handle = pq.ParquetFile(path)
    batch = next(handle.iter_batches(batch_size=_PARQUET_ROWS), None)
    if batch is None:
        return None
    frame = batch.to_pandas()
    dims = {d.name for d in out.dims}
    keys = [c for c in frame.columns if str(c) in dims]
    numeric = [c for c in frame.columns if c not in keys and frame[c].dtype.kind in "iuf"]
    value = next((c for c in numeric if str(c) in (out.name, out.symbol)), None)
    value = value if value is not None else (numeric[-1] if numeric else None)
    time = next((c for c in keys if _is_time(plan, str(c))), None)
    other = [c for c in keys if c != time]
    view = PreviewView(
        title=_title(
            out,
            [(str(c), str(frame[c].iloc[0])) for c in other],
            str(time) if time is not None else None,
        )
        + " (first rows of the file)",
        synthetic=_synthetic({}, plan, path),
    )
    if value is not None and time is not None:
        sel = frame
        for c in other:
            sel = sel[sel[c] == frame[c].iloc[0]]
        sel = sel.head(MAX_LINE)
        if len(sel):
            view.line = _line(
                np.asarray(sel[value], dtype="float64"),
                (str(sel[time].iloc[0]), str(sel[time].iloc[-1])),
                1,
                len(sel),
            )
    cols = [str(c) for c in frame.columns[:TABLE_COLS]]
    head = frame.iloc[:TABLE_ROWS, :TABLE_COLS]
    view.table = PreviewTable(
        head="first rows",
        corner="row",
        columns=cols,
        rows=[
            PreviewRow(
                label=str(i),
                cells=[
                    _number(float(x)) if isinstance(x, (int, float, np.number)) else str(x)
                    for x in row
                ],
            )
            for i, row in enumerate(head.itertuples(index=False))
        ],
    )
    return view


def _one(plan: PlanDocument, out: Output, roots: list[Path]) -> PreviewView | None:
    if out.file is None:
        return None
    path = _find(plan, out.file, roots)
    if path is None:
        return PreviewView(message=_MISSING)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            if path.suffix.lower() == ".parquet":
                return _parquet(path, out, plan)
            if path.suffix.lower() in _GRIDS or path.is_dir():
                return _grid(path, out, plan)
    except Exception as error:  # a broken file must not break the viewer
        return PreviewView(
            message=f"No preview: the file could not be read ({type(error).__name__})."
        )
    return PreviewView(message=_NO_FILE)


def preview_views(
    plan: PlanDocument | None, roots: list[Path] | None = None
) -> dict[str, PreviewView]:
    """The preview of each node that the plan gives a file, keyed by node id.

    Parameters
    ----------
    plan
        The bound plan. Only a plan in inspect mode has files that were read.
    roots
        Folders searched first for the relative paths of the plan. The current
        folder and the folder of the config follow.

    A concept plan gives ``No preview: concept mode.`` for each step. A step whose files are
    absent gives ``No preview: no file in the config.``
    """
    if plan is None:
        return {}
    out: dict[str, PreviewView] = {}
    for step in plan.steps:
        _add(out, plan, step, roots or [])
    return out


def _add(out: dict[str, PreviewView], plan: PlanDocument, step: Step, roots: list[Path]) -> None:
    files = [o for o in step.outputs if o.file]
    if plan.mode != "inspect":
        out[step.id] = PreviewView(message=_CONCEPT)
        return
    if not files:
        out[step.id] = PreviewView(message=_NO_FILE)
        return
    for output in files:
        view = _one(plan, output, roots)
        if view is not None:
            out[output.name] = view
    out.setdefault(step.id, out.get(files[0].name) or PreviewView(message=_NO_FILE))
