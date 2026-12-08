"""Write examples/quickstart/quickstart.ipynb from the cells below.

The notebook is kept as source here, so it stays readable in reviews.
Run it with ``uv run python scripts/make_notebook.py``.
"""

from __future__ import annotations

from pathlib import Path

import nbformat
from nbformat.v4 import new_code_cell, new_markdown_cell, new_notebook

TARGET = Path(__file__).resolve().parents[1] / "examples" / "quickstart" / "quickstart.ipynb"

CELLS: list[tuple[str, str]] = [
    (
        "md",
        "# Okasa quickstart\n\n"
        "This notebook shows a flow, the five flow layouts side by side, a data card and "
        "inspect mode.\n\n"
        "Nothing here runs a pipeline. The data file is synthetic.",
    ),
    (
        "md",
        "## 1. Describe a flow\n\nA flow has data nodes and operation nodes. "
        "An operation says how it changes dimensions.",
    ),
    (
        "code",
        "import okasa as dt\n\n"
        'flow = dt.Flow("Ensemble mean of a gridded field", dimensions={"member": 30})\n'
        'x = flow.data("simulations", dims=["member", "time", "lat", "lon"])\n'
        'm = flow.op("ensemble mean", [x], reduce="member", symbol="μ")\n'
        'y = flow.data("mean field", inputs=[m], glyph="raster")\n'
        'a = flow.op("area average", [y], reduce=["lat", "lon"], symbol="Σ")\n'
        'z = flow.data("global series", inputs=[a], glyph="series")\n'
        "flow",
    ),
    (
        "md",
        "## 2. One spec, many layouts\n\n"
        "`flow.show(layout=...)` draws one layout. `flow.compare()` draws all of them.",
    ),
    ("code", "dt.available_layouts()"),
    ("code", "flow.compare(columns=2, width=700)"),
    (
        "md",
        "## 3. Less detail, other themes\n\n"
        'Use `detail="minimal"` to hide sizes and notes. The structure stays the same.',
    ),
    ("code", 'flow.show(layout="graph", detail="minimal", theme="print", width=700)'),
    (
        "md",
        "## 4. A data card\n\n"
        "`dt.open` reads metadata only. It never loads array values. "
        "The cell below writes a small synthetic Zarr store first.",
    ),
    (
        "code",
        "import tempfile\nfrom pathlib import Path\n\n"
        "import numpy as np\nimport xarray as xr\n\n"
        "work = Path(tempfile.mkdtemp(prefix='okasa-quickstart-'))\n"
        "rng = np.random.default_rng(0)\n"
        "synthetic = xr.Dataset(\n"
        '    {"tas": (("member", "time", "lat", "lon"), rng.normal(288, 2, (30, 12, 18, 36)).astype("float32"), {"units": "K"})},\n'
        '    coords={"member": range(30), "time": range(12), "lat": np.linspace(-85, 85, 18), "lon": np.linspace(0, 350, 36)},\n'
        '    attrs={"synthetic": "true"},\n'
        ")\n"
        'path = work / "simulations_synthetic.zarr"\n'
        'synthetic.chunk({"member": 10, "time": 12, "lat": 18, "lon": 36}).to_zarr(path, mode="w")\n\n'
        "source = dt.open(path)\nsource",
    ),
    (
        "md",
        "## 5. Inspect mode\n\n"
        "Bind a node to the file. The figure then shows sizes, chunks and checks from the "
        "metadata. Nothing is computed.",
    ),
    (
        "code",
        "flow.bind(x, source)\n"
        'flow.check("30 ensemble members", source.sizes["member"] == 30, node=x)\n'
        "print(flow.report())\n"
        'flow.show(layout="lanes", mode="inspect", width=700)',
    ),
    (
        "md",
        "## 6. Save and share\n\n"
        "The spec is plain YAML or JSON. The HTML export is one file that works offline.",
    ),
    (
        "code",
        'flow.save(work / "quickstart.yaml")\n'
        'flow.to_html(work / "quickstart.html", layout="graph")\n'
        "sorted(p.name for p in work.iterdir())",
    ),
]


def main() -> None:
    cells = [
        new_markdown_cell(text) if kind == "md" else new_code_cell(text) for kind, text in CELLS
    ]
    for index, cell in enumerate(cells):
        cell["id"] = f"cell-{index:02d}"  # stable ids, so the file does not change between runs
    notebook = new_notebook(cells=cells)
    notebook.metadata["kernelspec"] = {
        "display_name": "Python 3",
        "language": "python",
        "name": "python3",
    }
    notebook.metadata["language_info"] = {"name": "python"}
    nbformat.validate(notebook)
    TARGET.write_text(nbformat.writes(notebook) + "\n", encoding="utf-8")
    print(f"wrote {TARGET}")


if __name__ == "__main__":
    main()
