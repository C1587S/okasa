"""Small helpers shared by the adapters. No array values are read here."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

FORMATS = ("ZARR", "NETCDF", "CSV", "PARQUET")

SUFFIXES = {
    ".zarr": "ZARR",
    ".nc": "NETCDF",
    ".nc4": "NETCDF",
    ".netcdf": "NETCDF",
    ".h5": "NETCDF",
    ".csv": "CSV",
    ".parquet": "PARQUET",
    ".pq": "PARQUET",
}


def supported() -> str:
    """Return the supported formats and suffixes as text for error messages."""
    return f"{', '.join(FORMATS)} (suffixes: {', '.join(SUFFIXES)})"


def short(value: Any, limit: int = 60) -> str:
    """Convert an attribute value to a short string."""
    if hasattr(value, "tolist"):
        value = value.tolist()
    text = str(value).replace("\n", " ").strip()
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def short_attrs(attrs: Mapping[str, Any]) -> dict[str, str]:
    """Convert a mapping of attributes to short strings, in file order."""
    return {str(k): short(v) for k, v in attrs.items()}


def is_synthetic(attrs: Mapping[str, str]) -> bool:
    """True when the file says that it holds synthetic data."""
    return str(attrs.get("synthetic", "")).strip().lower() in {"true", "1", "yes"}


def disk_size(path: Path) -> int:
    """Return the size on disk of a file or of a directory tree."""
    if path.is_dir():
        return sum(p.stat().st_size for p in path.rglob("*") if p.is_file())
    return path.stat().st_size


def human_bytes(n: int | float | None) -> str:
    """Format a byte count, for example ``1.5 MB``."""
    if n is None:
        return "unknown"
    value = float(n)
    for unit in ("B", "kB", "MB", "GB", "TB"):
        if value < 1000 or unit == "TB":
            return f"{int(value)} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1000
    return f"{value:.1f} TB"  # pragma: no cover
