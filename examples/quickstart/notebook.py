import marimo

__generated_with = "0.26.0"
app = marimo.App(width="medium")


@app.cell
def _():
    import marimo as mo

    import okasa as dt

    return dt, mo


@app.cell
def _(mo):
    mo.md(
        """
        # Okasa quickstart

        This notebook builds a small flow, draws it with a layout of your choice,
        opens it in the interactive viewer and reads a data card.

        The flow is schematic. The data file is synthetic.
        """
    )
    return


@app.cell
def _(dt):
    flow = dt.Flow("Ensemble mean of a gridded field", id="ensemble")
    _sims = flow.data("simulations", dims=["member", "time", "lat", "lon"])
    _mean = flow.op("ensemble mean", [_sims], reduce="member", symbol="μ")
    _field = flow.data("mean field", inputs=[_mean], glyph="raster")
    _avg = flow.op("area average", [_field], reduce=["lat", "lon"], symbol="Σ")
    flow.data("global series", inputs=[_avg], glyph="series")
    flow  # noqa: B018
    return (flow,)


@app.cell
def _(mo):
    mo.md(
        """
        ## Choose a look

        The layout, the detail and the theme change the static SVG.
        """
    )
    return


@app.cell
def _(flow, mo):
    layout = mo.ui.dropdown(flow.layouts(), value="lanes", label="Layout")
    detail = mo.ui.radio(["full", "minimal"], value="full", label="Detail")
    theme = mo.ui.radio(["light", "print", "dark"], value="light", label="Theme")
    mo.hstack([layout, detail, theme], justify="start", gap=2)
    return detail, layout, theme


@app.cell
def _(detail, flow, layout, mo, theme):
    mo.Html(flow.to_svg(layout=layout.value, detail=detail.value, theme=theme.value))
    return


@app.cell
def _(mo):
    mo.md(
        """
        ## Interactive viewer

        Click a node. Open the inspector. Click a dimension chip to trace it.
        This needs the `widget` extra.
        """
    )
    return


@app.cell
def _(flow, mo):
    from importlib.util import find_spec as _find

    if _find("anywidget") is None:
        viewer = None
        _out = mo.callout(
            mo.md("The `widget` extra is not installed. Run `uv sync --extra widget`."),
            kind="warn",
        )
    else:
        viewer = mo.ui.anywidget(flow.widget())
        _out = viewer
    _out  # noqa: B018
    return (viewer,)


@app.cell
def _(mo, viewer):
    if viewer is None:
        _out = mo.md("No widget, so no selection.")
    else:
        _id = viewer.value.get("selected")
        _nodes = {n["id"]: n for n in viewer.widget.payload["nodes"]}
        if _id in _nodes:
            _dims = ", ".join(d["name"] for d in _nodes[_id]["dims"]) or "none"
            _out = mo.md(f"Selected: `{_id}`. Dimensions: {_dims}.")
        else:
            _out = mo.md("Nothing is selected. Click a node above.")
    _out  # noqa: B018
    return


@app.cell
def _(mo):
    mo.md(
        """
        ## A data card

        The next cell writes a tiny **synthetic** NetCDF file into a temporary folder.
        `dt.open` reads its metadata only. Array values stay on disk.
        This needs the `data` extra.
        """
    )
    return


@app.cell
def _(dt, mo):
    import tempfile
    from importlib.util import find_spec as _find
    from pathlib import Path

    if _find("xarray") is None or _find("numpy") is None:
        _out = mo.callout(
            mo.md("The `data` extra is not installed. Run `uv sync --extra data`."),
            kind="warn",
        )
    else:
        import numpy as _np
        import xarray as _xr

        with tempfile.TemporaryDirectory() as _folder:
            _path = Path(_folder) / "surge_synthetic.nc"
            _surge = _xr.DataArray(
                _np.linspace(0, 2, 15, dtype="float32").reshape(5, 3),
                dims=["time", "gauge"],
                coords={"time": _np.arange(5), "gauge": ["g1", "g2", "g3"]},
                name="surge",
                attrs={"units": "m"},
            )
            _surge.to_dataset().to_netcdf(_path)
            _ref = dt.open(_path)
            _out = mo.vstack([mo.md(f"`{_ref}`"), mo.Html(_ref.to_svg())])
    _out  # noqa: B018
    return


if __name__ == "__main__":
    app.run()
