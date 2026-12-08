"""A formula written as a list or as cases renders in every layout and in the view payload."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from okasa.layouts import layouts_for
from okasa.render import render_svg
from okasa.semantics import resolve
from okasa.semantics.export import model_payload
from okasa.spec import from_dict
from okasa.testing import check_svg
from okasa.view import build_view

ROOT = Path(__file__).resolve().parents[2]
SPEC = ROOT / "examples" / "quickstart" / "spec.yaml"

FORMS = {
    "list": ["y_{a} = \\sum_r W_{r,a} x_{r}", "\\sum_a W_{r,a} = 1"],
    "cases": {
        "lhs": "y_{a}",
        "cases": [
            {"value": "\\sum_r W_{r,a} x_{r}", "when": "extensive"},
            {"value": "\\sum_r W_{r,a} x_{r} / \\sum_r W_{r,a}", "when": "intensive"},
        ],
    },
}


def _spec(form: str):
    raw = yaml.safe_load(SPEC.read_text(encoding="utf-8"))
    raw["schema_version"] = "0.3"
    for node in raw["nodes"]:
        if node["id"] == "area_average":
            node["formula"] = FORMS[form]
    return from_dict(raw)


@pytest.mark.parametrize("form", sorted(FORMS))
def test_every_layout_draws_a_structured_formula(form: str) -> None:
    spec = _spec(form)
    for layout in layouts_for("flow", resolve(spec)):
        svg = render_svg(spec, layout, detail="full")
        check_svg(svg)
        assert "FormulaCases" not in svg and "['" not in svg, layout


@pytest.mark.parametrize("form", sorted(FORMS))
def test_payloads_hold_a_structured_formula_as_lines(form: str) -> None:
    model = resolve(_spec(form))
    average = model_payload(model)["nodes"]["area_average"]
    assert isinstance(average["formula"], str) and "\\sum_r" in average["formula"]
    view = build_view(model)
    node = next(n for n in view.nodes if n.id == "area_average")
    section = next(s for s in node.sections if s.id == "formula")
    assert "\\sum_r" in (section.text or "")
