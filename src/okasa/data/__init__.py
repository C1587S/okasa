"""Lazy data references and data cards. Needs the ``data`` extra.
Submodules are internal. Import from this package.

``okasa.open(path)`` returns a :class:`DataRef`. It reads metadata only and
never loads array values.
"""

from __future__ import annotations

import copy
from pathlib import Path
from typing import TYPE_CHECKING, Any

try:
    import pandas  # noqa: F401
    import xarray  # noqa: F401
except ImportError as error:  # pragma: no cover - exercised in a core-only environment
    raise ImportError(
        'okasa.data needs the "data" extra. Install it with: pip install "okasa[data]"'
    ) from error

from okasa.data.meta import FORMATS, SUFFIXES, supported
from okasa.semantics.model import BoundData

if TYPE_CHECKING:
    from okasa.scene.primitives import Scene

__all__ = ["DataRef", "open"]


class DataRef:
    """A lazy reference to a data file. It holds metadata, never array values."""

    def __init__(self, meta: dict[str, Any], dataset: Any = None) -> None:
        self._meta = meta
        self._dataset = dataset

    @property
    def format(self) -> str:
        """``ZARR``, ``NETCDF``, ``CSV`` or ``PARQUET``."""
        return str(self._meta["format"])

    @property
    def name(self) -> str:
        """File name."""
        return str(self._meta["name"])

    @property
    def path(self) -> str:
        """Path as given, made absolute."""
        return str(self._meta["path"])

    @property
    def sizes(self) -> dict[str, int]:
        """Dimension name to length."""
        return dict(self._meta["sizes"])

    @property
    def chunks(self) -> dict[str, int] | None:
        """Chunk length per dimension of the main variable, or None."""
        chunks = self._meta["chunks"]
        return None if chunks is None else dict(chunks)

    @property
    def dataset(self) -> Any:
        """The lazy ``xarray.Dataset`` of a Zarr or NetCDF file. Never loaded."""
        if self._dataset is None:
            raise AttributeError(f"{self.format} files have no xarray dataset")
        return self._dataset

    def describe(self) -> dict[str, Any]:
        """Return everything the data card shows, as a JSON-serializable dict."""
        return copy.deepcopy(self._meta)

    def summary(self) -> BoundData:
        """Return the metadata in the form that ``Flow.bind`` expects."""
        m = self._meta
        extra: dict[str, Any] = {}
        if m["coo"]:
            extra["coo"] = {k: v for k, v in m["coo"].items() if k != "thumbnail"}
        if m.get("grid"):
            extra["grid"] = [list(g) for g in m["grid"]]
        if m["coords"]:
            extra["coords"] = {k: [v[0], v[1]] for k, v in m["coords"].items()}
        return BoundData(
            format=self.format,
            name=self.name,
            path=self.path,
            sizes=self.sizes,
            chunks=self.chunks,
            dtype=m["dtype"],
            nbytes=m["nbytes"],
            disk_bytes=m["disk_bytes"],
            variables=tuple(v["name"] for v in m["variables"]),
            attrs=dict(m["attrs"]),
            lazy=bool(m["lazy"]),
            extra=extra,
        )

    def scene(self, theme: Any = "light", width: float = 420) -> Scene:
        """Build the data card as a scene."""
        from okasa.data.card import build_card

        return build_card(self._meta, theme=theme, width=width)

    def to_svg(
        self, path: str | Path | None = None, theme: Any = "light", width: float = 420
    ) -> str:
        """Render the data card to SVG. With ``path`` the file is also written."""
        from okasa.backends.svg import to_svg

        svg = to_svg(self.scene(theme=theme, width=width))
        if path is not None:
            Path(path).write_text(svg, encoding="utf-8")
        return svg

    def _repr_svg_(self) -> str:
        return self.to_svg()

    def _repr_html_(self) -> str:
        from okasa.notebook import svg_to_html

        return svg_to_html(self.to_svg())

    def __repr__(self) -> str:
        sizes = ", ".join(f"{k}={v}" for k, v in self._meta["sizes"].items())
        return f"DataRef({self.format} {self.name!r}{', ' + sizes if sizes else ''})"


def _detect(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix not in SUFFIXES:
        raise ValueError(
            f"cannot tell the format of {str(path)!r} from its suffix. "
            f"Pass format=. Supported: {supported()}"
        )
    return SUFFIXES[suffix]


def open(path: str | Path, *, format: str | None = None, scan: bool = False) -> DataRef:
    """Open a Zarr, NetCDF, CSV or Parquet file lazily.

    Parameters
    ----------
    path
        File or Zarr directory.
    format
        ``ZARR``, ``NETCDF``, ``CSV`` or ``PARQUET``. By default it follows the suffix.
    scan
        Parquet only. Read the columns to infer the grid, as for CSV.
    """
    p = Path(path).expanduser()
    if not p.exists():
        raise FileNotFoundError(f"no such file: {str(p)!r}. Supported: {supported()}")
    fmt = format.upper() if format else _detect(p)
    if fmt not in FORMATS:
        raise ValueError(f"unknown format {format!r} for {str(p)!r}. Supported: {supported()}")
    p = p.resolve()
    if fmt in ("ZARR", "NETCDF"):
        from okasa.data.xarray_adapter import read_xarray

        meta, ds = read_xarray(p, fmt)
        return DataRef(meta, ds)
    from okasa.data import tabular

    meta = tabular.read_csv(p) if fmt == "CSV" else tabular.read_parquet(p, scan=scan)
    return DataRef(meta)
