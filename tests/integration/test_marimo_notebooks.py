"""The marimo notebooks of the examples run as plain scripts and export to static HTML."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

pytest.importorskip("marimo", reason="marimo is not installed (it is a development tool)")

ROOT = Path(__file__).resolve().parents[2]
NOTEBOOKS = sorted((ROOT / "examples").glob("*/notebook.py"))
TIMEOUT = 180


def test_the_quickstart_notebook_exists() -> None:
    names = {path.parent.name for path in NOTEBOOKS}
    assert "quickstart" in names


@pytest.mark.parametrize("notebook", NOTEBOOKS, ids=lambda p: p.parent.name)
def test_notebook_runs_as_a_script(notebook: Path) -> None:
    result = subprocess.run(
        [sys.executable, str(notebook)],
        capture_output=True,
        text=True,
        timeout=TIMEOUT,
        cwd=ROOT,
    )
    assert result.returncode == 0, result.stderr[-2000:]


def test_quickstart_exports_to_static_html(tmp_path: Path) -> None:
    out = tmp_path / "x.html"
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "marimo",
            "export",
            "html",
            str(ROOT / "examples" / "quickstart" / "notebook.py"),
            "-o",
            str(out),
        ],
        capture_output=True,
        text=True,
        timeout=TIMEOUT,
        cwd=ROOT,
    )
    assert result.returncode == 0, result.stderr[-2000:]
    assert out.exists() and out.stat().st_size > 10_000
