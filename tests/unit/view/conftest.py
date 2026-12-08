"""Fixtures of the view tests. All content is synthetic."""

from __future__ import annotations

from pathlib import Path

import pytest

import okasa as dt

ROOT = Path(__file__).resolve().parents[3]
#: Toy inputs of the view tests. Name to spec path. All content is synthetic.
SPECS = {
    "quickstart": ROOT / "examples" / "quickstart" / "spec.yaml",
    "slurm_followup": ROOT / "examples" / "slurm_followup" / "spec.yaml",
    "slurm_stages": ROOT / "tests" / "fixtures" / "view" / "slurm_stages.synthetic.yaml",
    "towns": ROOT / "docs" / "tutorial" / "towns.yaml",
    "stations": ROOT / "docs" / "tutorial" / "stations.yaml",
    "ensemble": ROOT / "docs" / "tutorial" / "ensemble.yaml",
    "orders.variants": ROOT / "docs" / "tutorial" / "orders.variants.yaml",
}
EXAMPLES = list(SPECS)

#: What a real bundle may hold: the stand-in below has nothing of this kind.
STAND_IN_JS = "console.log('stand-in viewer');"
STAND_IN_CSS = "[data-okasa-viewer]{background:#fff}"


def load_example(name: str) -> dt.Flow | dt.VariantSet:
    """Load a toy input. A folder with ``runs.json`` gets its run records bound."""
    path = SPECS[name]
    doc = dt.load(path)
    runs = path.parent / "runs.json"
    if isinstance(doc, dt.Flow) and runs.exists():
        doc.bind_runs(runs)
    return doc


@pytest.fixture(params=EXAMPLES)
def example(request: pytest.FixtureRequest) -> dt.Flow | dt.VariantSet:
    return load_example(request.param)


@pytest.fixture
def stand_in_bundle(monkeypatch: pytest.MonkeyPatch) -> None:
    """Replace the built viewer with a tiny stand-in, so the tests need no frontend build."""
    monkeypatch.setattr("okasa.view.html._load_bundle", lambda: (STAND_IN_JS, STAND_IN_CSS))
