"""Quickstart: a generic five-node flow in under ten lines.

This script builds the same flow as ``spec.yaml`` with the Python API.
Run it to print the spec as YAML. A test checks that both paths agree.
"""

from __future__ import annotations

import okasa as dt


def build() -> dt.Flow:
    """Return the flow of this example."""
    flow = dt.Flow(
        "Ensemble mean of a gridded field",
        id="quickstart",
        subtitle="A generic five-node flow. It describes a method and runs nothing.",
        dimensions={
            "member": {"size": 30, "label": "ensemble member"},
            "time": {},
            "lat": {},
            "lon": {},
        },
    )
    x = flow.data("simulations", dims=["member", "time", "lat", "lon"])
    m = flow.op("ensemble mean", [x], reduce="member", symbol="μ")
    y = flow.data("mean field", inputs=[m], glyph="raster")
    a = flow.op(
        "area average", [y], reduce=["lat", "lon"], symbol="Σ", notes=["weighted by cell area"]
    )
    flow.data("global series", inputs=[a], glyph="series")
    return flow


if __name__ == "__main__":
    print(build().to_yaml(), end="")
