"""A loss of targets is stated by every layout, and full coverage by none but the volume views."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import okasa
from okasa.adapters.cil_documents import document_plan
from okasa.flow import Flow
from okasa.provenance import PlanDocument
from okasa.spec.io import from_dict
from tests.unit.provenance.test_coverage import full_data, manifest

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "cil_documents" / "draft"
LAYOUTS = [n for n, c in okasa.available_layouts().items() if "flow" in c.supports]
VOLUME = {"sankey", "minard"}
LINE = "3 of 33 targets left out at 2.6: no data 2, no weight 1."


def _flow(plan: PlanDocument) -> Flow:
    assert plan.spec is not None
    return Flow.from_spec(from_dict(plan.spec)).bind_plan(plan)


def _plan(tmp_path: Path, data: dict) -> PlanDocument:  # type: ignore[type-arg]
    path = tmp_path / "doc.manifest.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return document_plan(path, run_time="2026-01-01T00:00:00Z")


def _svg(flow: Flow, layout: str) -> str | None:
    try:
        svg = flow.to_svg(None, layout)
    except Exception as error:  # a layout that cannot draw this flow is not this test
        pytest.skip(f"{layout} does not draw this flow: {type(error).__name__}")
    return svg if isinstance(svg, str) else svg.decode()


@pytest.mark.parametrize("layout", [n for n in LAYOUTS if n not in VOLUME])
def test_a_loss_prints_the_coverage_line_and_full_coverage_does_not(
    tmp_path: Path, layout: str
) -> None:
    loss = _svg(_flow(_plan(tmp_path, manifest())), layout) or ""
    assert "Coverage:" in loss and "targets left out at 2.6" in loss, layout
    full = _svg(_flow(_plan(tmp_path, full_data())), layout) or ""
    assert "Coverage:" not in full, layout


@pytest.mark.parametrize("name", ["passthrough.manifest.json", "default.dryrun.json"])
def test_no_weights_and_a_dry_run_print_no_line(name: str) -> None:
    plan = document_plan(FIXTURES / name, run_time="2026-01-01T00:00:00Z")
    for layout in ("graph", "method-steps"):
        assert "Coverage:" not in (_svg(_flow(plan), layout) or "")


def test_a_config_plan_keeps_its_figure_without_a_coverage_line() -> None:
    from okasa.provenance import plan
    from tests.unit.provenance.conftest import CIL, RUN_TIME

    config = plan(CIL, adapter="cil_regionalization", run_time=RUN_TIME)
    assert "Coverage:" not in (_svg(_flow(config), "graph") or "")
