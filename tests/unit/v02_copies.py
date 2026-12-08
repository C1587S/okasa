"""Paths of the synthetic flows that layout tests read by name.

A name is an example folder, a tutorial flow or a synthetic flow of
``tests/fixtures/flows``. The examples themselves are tested in
``tests/integration/test_examples.py``.
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FLOWS = ROOT / "tests" / "fixtures" / "flows"
TUTORIAL = ROOT / "docs" / "tutorial"

#: Flows that are not an example folder. Every file is synthetic.
NAMED = {
    "method_stages": FLOWS / "method_stages.synthetic.yaml",
    "surge_array": FLOWS / "surge_array.synthetic" / "spec.yaml",
    "aggregation": FLOWS / "aggregation.synthetic.yaml",
    "damages": FLOWS / "damages.synthetic.yaml",
    "towns": TUTORIAL / "towns.yaml",
    "ensemble": TUTORIAL / "ensemble.yaml",
    "monthly": TUTORIAL / "monthly.yaml",
    "stations": TUTORIAL / "stations.yaml",
    "market_step": FLOWS / "market_step.synthetic.yaml",
    "yield_cap": FLOWS / "yield_cap.synthetic.yaml",
    "orders.variants": TUTORIAL / "orders.variants.yaml",
    "pipeline_variants": FLOWS / "pipeline_variants.synthetic.yaml",
}


def example_spec(name: str) -> Path:
    """Return the spec file of a named flow."""
    return NAMED.get(name) or ROOT / "examples" / name / "spec.yaml"
