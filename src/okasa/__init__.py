"""okasa draws scientific computation as clear, reusable figures.

Describe a flow once. Draw it with any layout::

    import okasa as dt

    flow = dt.Flow("Spatial aggregation")
    x = flow.data("leaves", dims=["hierid", "year", "batch"])
    w = flow.data("weights", dims=["hierid", "gid_1"], glyph="matrix")
    y = flow.op("apply_weights", inputs=[x, w], contract={"hierid": "gid_1"}, symbol="Σ")
    flow.to_svg("aggregation.svg", layout="lanes")
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from okasa._experimental import ExperimentalWarning
from okasa._version import SCHEMA_VERSION, __version__
from okasa.flow import Flow, VariantSet, load
from okasa.layouts import Layout, available_layouts, register
from okasa.nodetypes import register_node_type
from okasa.notebook import Figure, Grid
from okasa.render import PresentationWarning, build_scene, render_svg
from okasa.semantics import Check, resolve, resolve_variants
from okasa.spec import FlowSpec, RunSet, SpecError, VariantSetSpec, json_schema, load_runs
from okasa.themes import available_themes, load_theme
from okasa.worked.document import WorkedExample

__all__ = [
    "SCHEMA_VERSION",
    "Check",
    "ExperimentalWarning",
    "Figure",
    "Flow",
    "FlowSpec",
    "Grid",
    "Layout",
    "PresentationWarning",
    "RunSet",
    "SpecError",
    "VariantSet",
    "VariantSetSpec",
    "WorkedExample",
    "__version__",
    "available_layouts",
    "available_themes",
    "build_scene",
    "json_schema",
    "load",
    "load_runs",
    "load_theme",
    "open",
    "register",
    "register_node_type",
    "render_svg",
    "resolve",
    "resolve_variants",
]


def open(path: str | Path, **options: Any) -> Any:
    """Open a Zarr, NetCDF, CSV or Parquet file lazily and return a data reference.

    Only metadata is read. Array values are never loaded. This needs the
    ``data`` extra: ``pip install "okasa[data]"``.
    """
    from okasa.data import open as open_data

    return open_data(path, **options)
