"""Steps 6.2 to 6.5 of DSCIM follow the run conditions of order_plate, not the discount type.

The runs are synthetic. Source: dscim@e900e00 src/dscim/menu/main_recipe.py:319-335, 1080-1084.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from okasa.adapters import read
from okasa.adapters.dscim import DISCOUNT_TYPES
from tests.unit.adapters.helpers import DSCIM, dscim_base, read_dscim

UNCOLLAPSED = {"umd", "udfac", "udf", "upv", "usc"}


def _ids(result: Any) -> set[str]:
    return {n.id for n in result.flow.spec.nodes}


def _run(tmp: Path, *, fit: str | None = None, fair: Any = None, order: str | None = None) -> Any:
    run, call = dscim_base()
    if fit is not None:
        run["global_parameters"]["fit_type"] = fit
    if fair is not None:
        run["global_parameters"]["fair_aggregation"] = fair
    if order is not None:
        call["order"] = order
    return read_dscim(tmp, run, call)


def _node(result: Any, node: str) -> Any:
    return next(n for n in result.flow.spec.nodes if n.id == node)


def test_the_synthetic_run_keeps_every_step_and_names_both_keys() -> None:
    result = read(DSCIM, adapter="dscim")
    assert (UNCOLLAPSED | {"pv", "scc"}) <= _ids(result)
    for node in ("pv", "upv"):
        keys = {r.key for r in _node(result, node).config}
        assert {"global_parameters.fit_type", "global_parameters.fair_aggregation"} <= keys


def test_the_two_are_not_alternatives() -> None:
    result = read(DSCIM, adapter="dscim")
    assert "does not replace" in " ".join(_node(result, "pv").notes)
    assert not any(e.source == "pv" and e.target in UNCOLLAPSED for e in result.flow.spec.edges)


def test_quantreg_without_median_draws_no_uncollapsed_step(tmp_path: Path) -> None:
    result = _run(tmp_path, fit="quantreg")
    ids = _ids(result)
    assert not UNCOLLAPSED & ids and {"pv", "scc"} <= ids
    assert result.flow.model().issues == ()


def test_quantreg_with_median_draws_the_uncollapsed_sccs_alone(tmp_path: Path) -> None:
    result = _run(tmp_path, fit="quantreg", fair=["ce", "median"])
    ids = _ids(result)
    assert {"upv", "usc", "median", "pv", "scc"} <= ids
    assert not {"umd", "udfac", "udf"} & ids
    assert "umd" not in {e.source for e in result.flow.spec.edges if e.target == "upv"}
    assert _node(result, "upv").config
    assert result.flow.model().issues == ()


def test_an_empty_fair_aggregation_draws_no_calculate_scc(tmp_path: Path) -> None:
    result = _run(tmp_path, fair=[])
    ids = _ids(result)
    assert not {"pv", "scc"} & ids
    assert ids >= UNCOLLAPSED
    assert result.flow.model().issues == ()


def test_another_order_draws_no_calculate_scc(tmp_path: Path) -> None:
    ids = _ids(_run(tmp_path, order="damage_function"))
    assert not {"pv", "scc"} & ids
    assert ids >= UNCOLLAPSED


@pytest.mark.parametrize("fit", ["ols", "quantreg"])
def test_the_groups_name_only_drawn_nodes(tmp_path: Path, fit: str) -> None:
    result = _run(tmp_path, fit=fit, fair=[])
    known = _ids(result) | {g.id for g in result.flow.spec.groups}
    for group in result.flow.spec.groups:
        assert set(group.members) <= known


@pytest.mark.parametrize("dtype", DISCOUNT_TYPES)
def test_quantreg_with_median_is_consistent_for_every_type(tmp_path: Path, dtype: str) -> None:
    run, call = dscim_base()
    run["global_parameters"].update(fit_type="quantreg", fair_aggregation=["ce", "median"])
    call["menu_discs"] = [["risk_aversion", dtype]]
    assert read_dscim(tmp_path, run, call).flow.model().issues == ()
