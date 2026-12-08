"""The quickstart notebook runs from top to bottom."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
NOTEBOOK = ROOT / "examples" / "quickstart" / "quickstart.ipynb"


def test_notebook_is_in_sync_with_its_source() -> None:
    pytest.importorskip("nbformat", reason="needs the dev group")
    before = NOTEBOOK.read_text(encoding="utf-8")
    done = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "make_notebook.py")],
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    assert NOTEBOOK.read_text(encoding="utf-8") == before, "run scripts/make_notebook.py"


def test_notebook_cells_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pytest.importorskip("xarray")
    nbformat = pytest.importorskip("nbformat")
    # the notebook writes synthetic files into a new temporary folder. Keep that
    # folder under the test's own path, so a test run leaves nothing behind
    import tempfile

    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    notebook = nbformat.read(NOTEBOOK, as_version=4)
    namespace: dict[str, object] = {"__name__": "__notebook__"}
    code = [cell.source for cell in notebook.cells if cell.cell_type == "code"]
    assert len(code) >= 6
    for source in code:
        exec(compile(source, "<quickstart.ipynb>", "exec"), namespace)
    flow = namespace["flow"]
    assert flow.model().mode == "inspect"  # type: ignore[attr-defined]
    grid = flow.compare(width=700)  # type: ignore[attr-defined]
    assert len(grid) >= 2 and "<svg" in grid._repr_html_()
    work = namespace["work"]
    assert (work / "quickstart.html").exists()  # type: ignore[operator]
    assert namespace["source"]._repr_svg_().startswith("<svg")  # type: ignore[attr-defined]
