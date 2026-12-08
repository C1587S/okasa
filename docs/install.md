# Install

This page shows how to install okasa and its extras. okasa needs Python 3.10 or later. It is tested on Python 3.10 to 3.13.

## From PyPI

```bash
pip install okasa
pip install "okasa[all]"
okasa --version
```

```text
okasa 1.0.0
```

- `pip install okasa` installs the core.
- `pip install "okasa[all]"` installs every extra.

To work on okasa itself, see [setup in contributing](https://github.com/C1587S/okasa/blob/master/CONTRIBUTING.md#setup).

## Extras

An extra is a group of optional packages. Install only the ones you need.

| Extra | Adds | Needed for |
| --- | --- | --- |
| `data` | xarray, zarr, h5netcdf, h5py, dask, pandas | `dt.open` for Zarr, NetCDF and CSV |
| `parquet` | pyarrow, pandas | `dt.open` for Parquet |
| `widget` | anywidget | `flow.widget()` in Jupyter and marimo |
| `export` | resvg-py, typst | PNG and PDF export, and `figure.png` of a publish folder |
| `adapters` | tomli, on Python 3.10 only | `okasa plan` on a TOML config. Python 3.11 and later need no extra |
| `prov` | prov | W3C PROV export, and the PROV records that a stamp writes beside an output |
| `all` | All of the above | |

Name the extras in brackets:

```bash
pip install "okasa[data,export]"
```

The core needs only `pydantic`, `pyyaml` and `rich`. The viewer, SVG, HTML, Excalidraw, Mermaid and DOT need no extra.

## Container

See [Cluster](cluster.md) for Docker and Apptainer.
