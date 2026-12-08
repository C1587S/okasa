"""CSV and Parquet. CSV rows are scanned. Parquet reads footer metadata unless asked to scan."""

from __future__ import annotations

import itertools
import math
from pathlib import Path
from typing import Any

import pandas as pd

from okasa.data.meta import disk_size
from okasa.themes import default_role_map

PREVIEW_ROWS = 4
MAX_CANDIDATES = 10


def _candidates(frame: pd.DataFrame, unique: dict[str, int]) -> list[str]:
    roles = default_role_map()
    n = len(frame)
    out = []
    for name in frame.columns:
        key = str(name)
        count = unique[key]
        if count < 2 or count >= n:
            continue
        kind = frame[name].dtype.kind
        if kind == "b":
            continue
        if kind == "f" and key.lower() not in roles:
            continue
        out.append(key)
    return out[:MAX_CANDIDATES]


def infer_grid(frame: pd.DataFrame, unique: dict[str, int]) -> list[list[Any]] | None:
    """Find index columns whose unique counts multiply to the row count and are jointly unique.

    The search is conservative. Constant columns, row ids and float columns
    without a known dimension name are never index columns.
    """
    n = len(frame)
    names = _candidates(frame, unique)
    for size in range(len(names), 1, -1):
        for combo in itertools.combinations(names, size):
            if math.prod(unique[c] for c in combo) != n:
                continue
            if not frame.duplicated(subset=list(combo)).any():
                return [[c, unique[c]] for c in combo]
    return _single_index(frame, unique)


def _single_index(frame: pd.DataFrame, unique: dict[str, int]) -> list[list[Any]] | None:
    """Accept one column as the index of a one-dimensional table.

    The column must hold text, be unique in every row and be the only text
    column. A numeric column that is unique in every row may be a row id, so it
    never counts.
    """
    n = len(frame)
    text = [
        str(c)
        for c in frame.columns
        if not pd.api.types.is_numeric_dtype(frame[c]) and not pd.api.types.is_bool_dtype(frame[c])
    ]
    if n > 1 and len(text) == 1 and unique[text[0]] == n:
        return [[text[0], n]]
    return None


def _cell(value: Any) -> str:
    text = str(value)
    return text if len(text) <= 24 else text[:23] + "…"


def analyse_frame(frame: pd.DataFrame) -> dict[str, Any]:
    """Describe a table that is in memory: columns, constants, grid and preview."""
    unique = {str(c): int(frame[c].nunique(dropna=True)) for c in frame.columns}
    columns = [
        {"name": str(c), "dtype": str(frame[c].dtype), "unique": unique[str(c)]}
        for c in frame.columns
    ]
    constants = {
        str(c): _cell(frame[c].iloc[0]) for c in frame.columns if len(frame) and unique[str(c)] == 1
    }
    grid = infer_grid(frame, unique)
    index = [g[0] for g in grid] if grid else []
    values = [c["name"] for c in columns if c["name"] not in index and c["name"] not in constants]
    preview = [[_cell(v) for v in row] for row in frame.head(PREVIEW_ROWS).itertuples(index=False)]
    return {
        "columns": columns,
        "constants": constants,
        "grid": grid,
        "value_columns": values,
        "preview": preview,
        "n_rows": len(frame),
        "n_unique_rows": len(frame) - int(frame.duplicated().sum()),
    }


def _base(fmt: str, path: Path) -> dict[str, Any]:
    return {
        "format": fmt,
        "name": path.name,
        "path": str(path),
        "disk_bytes": disk_size(path),
        "attrs": {},
        "synthetic": False,
        "sizes": {},
        "chunks": None,
        "dtype": None,
        "nbytes": None,
        "n_chunks": None,
        "main": None,
        "chunk_lanes": [],
        "variables": [],
        "n_variables": 0,
        "coords": {},
        "coo": None,
    }


def _merge(meta: dict[str, Any], found: dict[str, Any]) -> None:
    meta.update(found)
    meta["sizes"] = {str(name): int(size) for name, size in found["grid"] or []}
    meta["variables"] = [
        {"name": c["name"], "dims": [], "dtype": c["dtype"], "units": None, "nbytes": None}
        for c in found["columns"]
    ]
    meta["n_variables"] = len(found["columns"])
    constants = found["constants"]
    meta["synthetic"] = str(constants.get("synthetic", "")).lower() == "true"
    meta["attrs"] = {}


def read_csv(path: Path) -> dict[str, Any]:
    """Scan a CSV file. It has no lazy schema, so all rows are read."""
    frame = pd.read_csv(path)
    meta = _base("CSV", path)
    meta.update({"lazy": False, "scanned": True, "row_groups": None})
    _merge(meta, analyse_frame(frame))
    return meta


def read_parquet(path: Path, *, scan: bool = False) -> dict[str, Any]:
    """Read Parquet footer metadata. With ``scan`` the columns are read to infer the grid."""
    try:
        import pyarrow.parquet as pq
    except ImportError as error:
        raise ImportError(
            'Parquet needs the "parquet" extra. Install it with: pip install "okasa[parquet]"'
        ) from error
    file = pq.ParquetFile(path)
    meta = _base("PARQUET", path)
    schema = file.schema_arrow
    columns = [{"name": f.name, "dtype": str(f.type), "unique": None} for f in schema]
    meta.update(
        {
            "lazy": not scan,
            "scanned": scan,
            "row_groups": int(file.metadata.num_row_groups),
            "n_rows": int(file.metadata.num_rows),
            "columns": columns,
            "constants": {},
            "grid": None,
            "value_columns": [],
            "preview": [],
        }
    )
    if scan:
        _merge(meta, analyse_frame(pd.read_parquet(path)))
        meta["row_groups"] = int(file.metadata.num_row_groups)
    else:
        meta["variables"] = [
            {"name": c["name"], "dims": [], "dtype": c["dtype"], "units": None, "nbytes": None}
            for c in columns
        ]
        meta["n_variables"] = len(columns)
    return meta
