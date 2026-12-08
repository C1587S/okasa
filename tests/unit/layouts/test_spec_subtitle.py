"""``sankey`` and ``minard`` show the subtitle of the spec before their own sentence."""

from __future__ import annotations

from pathlib import Path

import pytest

from okasa.flow import Flow
from okasa.spec.io import load_spec

SPEC = Path(__file__).resolve().parents[3] / "docs" / "tutorial" / "monthly.yaml"


@pytest.mark.parametrize("layout", ["sankey", "minard"])
def test_the_spec_subtitle_is_drawn(layout: str) -> None:
    flow = Flow.from_spec(load_spec(SPEC))
    svg = flow.to_svg(None, layout)
    assert "Synthetic data. Values are illustrative." in svg
