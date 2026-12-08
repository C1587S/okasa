"""The discount factors of a plan read what the configured discount type reads."""

from __future__ import annotations

from pathlib import Path

import pytest

from okasa.adapters import read
from tests.unit.adapters.helpers import ROOT

RUN = ROOT / "tests" / "fixtures" / "adapters" / "dscim" / "run.synthetic.yaml"
EULER_INPUTS = {"c_ctl", "collapsed_pop", "gc", "dfc", "fair_prep"}
#: euler_ramsey is family K. It collapses nothing, so the factor reads L of the econ data.
K_EULER_INPUTS = {"c_ctl", "econ", "gc", "dfc", "fair_prep"}


def _factor_inputs(tmp_path: Path, discount: str) -> set[str]:
    """Data inputs of the discount factors when the call selects one discount type."""
    call = tmp_path / "call.yaml"
    lines = [
        "# synthetic call arguments",
        "sectors: [synthetic_sector]",
        "pulse_years: [2020]",
        "menu_discs:",
        f"  - [risk_aversion, {discount}]",
        "eta_rhos:",
        "  - [1.421158116, 0.00461878399]",
        "USA: false",
        "AR: 6",
        "order: scc",
    ]
    call.write_text("\n".join(lines) + "\n", encoding="utf-8")
    spec = read(RUN, adapter="dscim", call=call).flow.spec
    return {e.source for e in spec.edges if e.target == "dfac" and e.kind == "data"}


@pytest.mark.parametrize(
    ("discount", "inputs"), [("euler_ramsey", K_EULER_INPUTS), ("euler_gwr", EULER_INPUTS)]
)
def test_an_euler_type_reads_no_extrapolated_consumption(
    tmp_path: Path, discount: str, inputs: set[str]
) -> None:
    assert _factor_inputs(tmp_path, discount) == inputs


@pytest.mark.parametrize("discount", ["naive_ramsey", "naive_gwr", "gwr_gwr"])
def test_a_naive_type_reads_only_the_extrapolated_consumption(
    tmp_path: Path, discount: str
) -> None:
    assert _factor_inputs(tmp_path, discount) == {"gc_ext"}
