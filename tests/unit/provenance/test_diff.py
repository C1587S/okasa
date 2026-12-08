"""The plan diff model and its text view. Synthetic configs only."""

from __future__ import annotations

from pathlib import Path

import pytest

from okasa.provenance import PlanDocument, plan
from okasa.provenance.diff import diff_plans, read_side
from tests.unit.provenance.conftest import CIL, DSCIM, RUN_TIME


def _cil(folder: Path, quantiles: str | None = None, *, inspect: bool = False) -> PlanDocument:
    text = (folder / "config.synthetic.toml").read_text(encoding="utf-8")
    if quantiles is not None:
        lines = [
            f"quantiles = {quantiles}" if line.startswith("quantiles = ") else line
            for line in text.splitlines()
        ]
        text = "\n".join(lines) + "\n"
    target = folder / f"config.{quantiles or 'base'}.synthetic.toml".replace(" ", "")
    target.write_text(text, encoding="utf-8")
    return plan(target, adapter="cil_regionalization", inspect=inspect, run_time=RUN_TIME)


def test_same_plan_has_no_change() -> None:
    a = plan(CIL, adapter="cil_regionalization", run_time=RUN_TIME)
    diff = diff_plans(a, a)
    assert diff.same and diff.changed_steps() == []
    assert "No difference" in diff.text()


def test_config_shape_and_size_in_inspect_mode(cil_demo: Path) -> None:
    a = _cil(cil_demo, inspect=True)
    b = _cil(cil_demo, "[0.05, 0.5, 0.95]", inspect=True)
    diff = diff_plans(a, b, labels=("a.toml", "b.toml"))
    kinds = [c.kind for c in diff.changes]
    assert kinds == ["config", "shape", "shape", "shape", "size", "size", "size"]
    config = diff.of_kind("config")[0]
    assert config.what == "[stats].quantiles" and config.b == "[0.05, 0.5, 0.95]"
    shape = diff.of_kind("shape")[-1]
    assert shape.a.endswith("× 6") and shape.b.endswith("× 4")
    statistic = b.step("quantiles")
    assert statistic.id in diff.changed_steps()
    text = diff.text()
    assert text.startswith("a: a.toml · inspect")
    assert "CONFIG" in text and "SHAPES" in text and "SIZES" in text
    assert "STEPS" not in text


def test_concept_diff_names_the_key_only(tmp_path: Path) -> None:
    (tmp_path / "config.synthetic.toml").write_text(CIL.read_text(encoding="utf-8"))
    a = _cil(tmp_path)
    b = _cil(tmp_path, "[0.5]")
    diff = diff_plans(a, b)
    assert [c.kind for c in diff.changes] == ["config"]


def test_input_and_step_changes() -> None:
    a = plan(CIL, adapter="cil_regionalization", run_time=RUN_TIME)
    load = a.steps[0]
    out = load.outputs[0].model_copy(update={"sha256": "ab" * 32})
    changed_load = load.model_copy(update={"outputs": [out]})
    last = a.steps[-1]
    changed_last = last.model_copy(update={"formula": "z = other(M)"})
    extra = last.model_copy(update={"id": "extra", "number": "3.9", "outputs": []})
    b = a.model_copy(update={"steps": [changed_load, *a.steps[1:-1], changed_last, extra]})
    diff = diff_plans(a, b)
    assert [c.kind for c in diff.changes] == ["input", "step", "step"]
    assert diff.of_kind("input")[0].b == "sha abababab"
    assert diff.changed_steps() == [load.id, last.id, "extra"]
    removed = diff_plans(b, a).of_kind("step")
    assert any(c.what == "3.9" and c.b == "" for c in removed)
    assert "-" in diff_plans(b, a).text()


def test_read_side_needs_an_adapter_for_a_config() -> None:
    with pytest.raises(ValueError, match="--adapter"):
        read_side(CIL)
    assert read_side(DSCIM, adapter="dscim").tool.adapter == "dscim"


def test_read_side_from_a_plan_json(tmp_path: Path) -> None:
    a = plan(CIL, adapter="cil_regionalization", run_time=RUN_TIME)
    path = tmp_path / "plan.json"
    path.write_text(a.to_json(), encoding="utf-8")
    assert read_side(path) == a
