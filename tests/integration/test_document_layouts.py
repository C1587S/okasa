"""Every draft fixture of the library's documents draws in every layout that takes a flow."""

from __future__ import annotations

from pathlib import Path

import pytest

from okasa.adapters.cil_documents import document_plan
from okasa.flow import Flow
from okasa.layouts import available_layouts, layouts_for
from okasa.spec.io import from_dict

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "cil_documents" / "draft"
READ = ("default", "join_multiply", "passthrough", "per_year", "pooled", "stage_aggregate",
        "stage_reduce", "warming")  # fmt: skip
CASES = [f"{name}.{kind}.json" for name in READ for kind in ("manifest", "dryrun")]


def _flow(name: str) -> Flow:
    plan = document_plan(FIXTURES / name, run_time="2026-01-01T00:00:00Z")
    assert plan.spec is not None, name
    return Flow.from_spec(from_dict(plan.spec)).bind_plan(plan)


def check(name: str, layouts: list[str] | None = None) -> None:
    flow = _flow(name)
    registry = available_layouts()
    fitting = [
        n for n in layouts_for("flow", flow.model()) if registry[n].__module__.startswith("okasa.")
    ]
    for layout in layouts or fitting:
        for detail in ("full", "minimal"):
            svg = flow.to_svg(None, layout, detail=detail)
            assert svg.startswith("<svg"), (name, layout, detail)


@pytest.mark.parametrize("name", CASES)
def test_a_fixture_draws_in_every_layout(name: str) -> None:
    check(name)
