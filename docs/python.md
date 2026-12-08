# Python API

This page shows how to build a flow in Python, save and load it, draw it in a notebook, export it, and read the viewer back.

The flow on this page is schematic: it describes a method and runs nothing. The data are synthetic.

## Build and draw

<!-- example: python -->
```python
import okasa as dt

flow = dt.Flow("Monthly mean temperature in three cities", id="monthly")
daily = flow.data("daily temperature", dims=["city", "day"], symbol="T")
mean = flow.op("monthly mean", [daily], contract={"day": "month"}, symbol="mean[d ∈ m]")
flow.data("monthly mean temperature", inputs=[mean], symbol="M")

flow.to_svg("lanes.svg", layout="lanes")
flow.to_svg("graph.svg", layout="graph", detail="minimal")
print(flow)
```

```text
<okasa.Flow 'monthly': 3 nodes, 2 edges>
```

- `lanes` is the default layout. It draws one line per dimension.
- `graph` draws nodes and links with glyphs.
- See [layouts](layouts.md) for all options.

## Save and load the spec

The spec is the file that holds the flow. Every figure is drawn from it.

<!-- example: python -->
```python
flow.save("monthly.yaml")
same = dt.load("monthly.yaml")
print(same)
```

```text
<okasa.Flow 'monthly': 3 nodes, 2 edges>
```

`dt.load` returns a `Flow` or a `VariantSet`, depending on the `kind` of the file. Use `.json` for JSON. A file you write by hand is described in the [spec format](reference/spec.md).

## Show it in a notebook

A flow shows itself when it is the last value of a cell:

```python
flow
```

To choose a layout, use `show`:

```python
flow.show(layout="graph", width=700)
```

## Open the interactive page

<!-- example: python -->
```python
flow.to_html("monthly.html")
```

The file is one page. It has pan, zoom, groups that open and close, an inspector, search and a legend. It needs no network. Open it in a browser. See the [viewer](viewer.md).

## Export a PNG

Install it first with `pip install "okasa[export]"`. See [install](install.md).

```python
flow.to_png("monthly.png", scale=2)
```

Other formats are PDF, Excalidraw, Mermaid and DOT. See [export formats](export.md).

## Choose a theme

A theme sets colour and type, and may choose the layout. See [themes](themes.md).

```python
flow.to_svg("schema.svg", theme="schema", detail="minimal")
```

## Quickstart notebook

The folder [`examples/quickstart/`](https://github.com/C1587S/okasa/tree/master/examples/quickstart) of the repository holds a marimo notebook. It shows the main parts of the Python API in one place. Download that folder and run the commands from it.

- It builds a small flow in Python.
- It adds selectors for layout, detail and theme.
- It shows the viewer, and the selected node as Python reads it.
- It ends with a data card of a synthetic NetCDF file.

```bash
marimo edit notebook.py
```

To open it as an app without code:

```bash
marimo run notebook.py
```

Export a static page, with no Python needed to read it:

```bash
marimo export html notebook.py -o quickstart-notebook.html
```

The notebook needs the `data` and `widget` extras for the data card and the viewer. Install them with `pip install "okasa[data,widget]"`. A cell tells you when one is missing. See [install](install.md).

### Read the viewer back in Python

The widget is the same viewer as the standalone page. From Python you can read what the reader did and open tracks. This example runs from `docs/tutorial/`.

<!-- example: readback -->
```python
import okasa as dt

flow = dt.load("monthly.yaml")
w = flow.widget()  # in marimo: viewer = mo.ui.anywidget(w)
w.track("dim:city")  # opens the track in the viewer
w.selected, w.tracks, w.positions  # in a later cell, after the reader acted
flow.layout_hints(w.layout_hints())  # arrangement and moved nodes into the spec
flow.save("monthly.hints.yaml")
```

| Name | Returns |
| --- | --- |
| `w.selected` | Id of the selected node, group or edge. Set it to select |
| `w.tracks` | Open track ids in channel order, for example `["dim:city"]` |
| `w.positions` | Moved nodes: id to `(x, y)` in canvas units at zoom 1 |
| `w.marks` | The reader's colour marks: node id to `m1` … `m4` |
| `w.notes` | The reader's notes: node, group or edge id to text |
| `w.layout_hints()` | The arrangement and the moved nodes, for `flow.layout_hints(...)` |
| `w.track(*ids)` | Opens these tracks, at most four. `w.track()` closes them. An unknown id is an error that lists the tracks |

- In marimo, read `viewer.value` in the cell that reads back. That cell then runs again when the reader acts.
- Static figures ignore layout hints. The viewer opens with them.
- Marks and notes are the reader's view. They are not saved into the spec.

### Notebooks in the browser

marimo can run a notebook in the browser with WebAssembly. That runtime installs packages from PyPI by import name. okasa has not been tested in that runtime.
