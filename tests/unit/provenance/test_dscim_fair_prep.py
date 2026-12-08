"""Step 5.2 of the DSCIM plan states the cuts the code makes, and the sizes follow them."""

from __future__ import annotations

from pathlib import Path

import pytest

from okasa.provenance import PlanDocument, plan

ROOT = Path(__file__).resolve().parents[3]
CONFIG = ROOT / "tests" / "fixtures" / "adapters" / "dscim" / "run.synthetic.yaml"
INSPECTED = ROOT / "tests" / "fixtures" / "adapters" / "dscim" / "plan.inspect.synthetic.json"
RUN_TIME = "2026-11-29T06:00:00Z"


@pytest.fixture(scope="module", params=["concept", "inspect"])
def document(request: pytest.FixtureRequest) -> PlanDocument:
    if request.param == "concept":
        return plan(CONFIG, adapter="dscim", run_time=RUN_TIME)
    return PlanDocument.from_json(INSPECTED.read_text(encoding="utf-8"))


def test_fair_prep_selects_year_and_pulse_year(document: PlanDocument) -> None:
    step = next(s for s in document.steps if s.number == "5.2")
    selected = {t.dim for t in step.transform if t.kind == "select"}
    # simple_storage.py:122, 164: the years are cut to the pulse year to 2300, and
    # sel(pulse_year=..., drop=True) removes the dimension.
    assert {"year", "pulse_year", "gas", "emission_scenario"} <= selected
    assert "pulse_year" not in {d.name for d in step.outputs[0].dims}
    assert "year" in {d.name for d in step.outputs[0].dims}


def test_year_sizes_follow_the_code() -> None:
    document = PlanDocument.from_json(INSPECTED.read_text(encoding="utf-8"))
    by_step = {s.number: s for s in document.steps}

    def years(number: str) -> list[int | None]:
        return [d.size for o in by_step[number].outputs for d in o.dims if d.name == "year"]

    # pulse year 2020 (call: pulse_years), ext_end_year 2300: 2020 to 2300 is 281 years.
    # main_recipe.py:529 fits 2020 to 2099, utils.py:429-440 extends the coefficients to 2300.
    assert years("4.1") == [281, 281]
    # simple_storage.py:122, 164 cut the FaIR years to the pulse year to 2300 (file: 2000 to 2300).
    assert years("5.1") == [301]
    assert years("5.2") == [281]
    # consumption, marginal damages and discount factors keep those years.
    for number in ("5.3", "5.4", "5.5", "6.1", "6.2", "6.3"):
        assert set(years(number)) == {281}, number
