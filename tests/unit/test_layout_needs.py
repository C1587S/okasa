"""Layouts may need execution facts or run records. The pipeline says what is missing."""

from __future__ import annotations

from pathlib import Path

import pytest

import okasa as dt
from okasa.layouts import Layout, layouts_for, missing_needs, register
from okasa.scene import Scene
from okasa.scene.parts import title_block

ROOT = Path(__file__).resolve().parents[2]
SLURM = ROOT / "tests" / "fixtures" / "flows" / "surge_array.synthetic"


class _Titled(Layout):
    """Draws the title only. Enough to test the pipeline."""

    def build(self, model, *, detail, theme):
        scene = Scene(theme=theme, title=model.title, desc="Title only")
        title_block(scene, model, theme, width=self.width or 900, detail=detail)
        return scene.fit()


@register("test-needs-exec")
class NeedsExec(_Titled):
    """Test layout that needs execution facts."""

    needs = {"exec"}


@register("test-needs-runs")
class NeedsRuns(_Titled):
    """Test layout that needs execution facts and run records."""

    needs = {"exec", "runs"}


def _slurm() -> dt.Flow:
    flow = dt.load(SLURM / "spec.yaml")
    assert isinstance(flow, dt.Flow)
    return flow


def test_layouts_with_needs_are_not_offered_without_a_model() -> None:
    assert "test-needs-exec" not in layouts_for("flow")
    assert "test-needs-runs" not in layouts_for("flow")
    assert "lanes" in layouts_for("flow")


def test_layouts_are_offered_when_the_model_meets_their_needs(aggregation: dt.Flow) -> None:
    plain = layouts_for("flow", aggregation.model())
    assert "test-needs-exec" not in plain and "lanes" in plain
    flow = _slurm()
    with_exec = layouts_for("flow", flow.model())
    assert "test-needs-exec" in with_exec and "test-needs-runs" not in with_exec
    flow.bind_runs(SLURM / "runs.json")
    assert "test-needs-runs" in layouts_for("flow", flow.model())


def test_missing_needs_are_named_in_a_fixed_order(aggregation: dt.Flow) -> None:
    assert missing_needs(NeedsRuns, aggregation.model()) == ["exec", "runs"]
    assert missing_needs(NeedsRuns, _slurm().model()) == ["runs"]
    assert missing_needs(NeedsExec, _slurm().model()) == []


def test_rendering_without_what_a_layout_needs_gives_advice(aggregation: dt.Flow) -> None:
    with pytest.raises(ValueError, match=r"needs execution or storage facts.*Add `exec:`"):
        aggregation.to_svg(layout="test-needs-exec")
    with pytest.raises(ValueError, match=r"needs run records.*bind_runs"):
        _slurm().to_svg(layout="test-needs-runs")


def test_rendering_works_when_needs_are_met() -> None:
    flow = _slurm().bind_runs(SLURM / "runs.json")
    assert flow.to_svg(layout="test-needs-runs").startswith("<svg")
    assert flow.bind_runs(None).runs is None


def test_unknown_needs_are_rejected_at_registration() -> None:
    with pytest.raises(ValueError, match="needs must be a subset"):

        @register("test-needs-bad")
        class Bad(_Titled):
            """Test layout with an unknown need."""

            needs = {"gpu"}


def test_variant_layouts_cannot_declare_needs() -> None:
    with pytest.raises(ValueError, match="only flow layouts may declare needs"):

        @register("test-needs-variants")
        class BadKind(_Titled):
            """Test layout for variants with a need."""

            supports = {"variants"}
            needs = {"exec"}


def test_the_mode_badge_names_attached_run_records(aggregation: dt.Flow) -> None:
    from okasa.scene.parts import mode_text

    assert mode_text(aggregation.model()) == "CONCEPT · no data attached"
    flow = _slurm()
    assert mode_text(flow.model()) == "CONCEPT · no data attached"
    flow.bind_runs(SLURM / "runs.json")
    assert mode_text(flow.model()) == "CONCEPT · synthetic run records, no data files"
