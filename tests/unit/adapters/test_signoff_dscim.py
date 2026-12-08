"""The corrections of the methods sign-off M3 to the DSCIM adapter.

Each test changes the synthetic run file or its call file in a temp folder. The
ids D1 to D14 are the rows of the sign-off.
"""

from __future__ import annotations

import itertools
from pathlib import Path
from typing import Any

import pytest

from okasa.adapters import read
from okasa.adapters.dscim import DISCOUNT_TYPES, RECIPES
from okasa.spec.models import OpNode
from tests.unit.adapters.helpers import DSCIM, dscim_base, find, read_dscim


def _edges(result: Any) -> set[tuple[str, str]]:
    return {(e.source, e.target) for e in result.flow.spec.edges}


def _records(result: Any, node: str) -> list[str]:
    return [r.key for r in result.flow.spec.node(node).config]


# ---------------------------------------------------------------- D1 median


def test_d1_median_is_drawn_only_when_listed(tmp_path: Path) -> None:
    result = read(DSCIM, adapter="dscim")
    assert "median" not in {n.id for n in result.flow.spec.nodes}
    assert ("median", "scc") not in _edges(result) and ("pv", "scc") in _edges(result)
    assert result.flow.model().main_path[-2:] == ("pv", "scc")
    note = result.flow.spec.node("scc").notes[0]
    assert "does not list median" in note
    run, call = dscim_base()
    run["global_parameters"]["fair_aggregation"] = ["ce", "median"]
    listed = read_dscim(tmp_path, run, call)
    assert {("usc", "median"), ("median", "scc")} <= _edges(listed)
    assert listed.flow.model().issues == ()


@pytest.mark.parametrize(("recipe", "dtype"), list(itertools.product(RECIPES, DISCOUNT_TYPES)))
def test_d1_every_selection_resolves_with_median(tmp_path: Path, recipe: str, dtype: str) -> None:
    run, call = dscim_base()
    run["global_parameters"]["fair_aggregation"] = ["ce", "mean", "median", "median_params"]
    call["menu_discs"] = [[recipe, dtype]]
    model = read_dscim(tmp_path, run, call).flow.model()
    assert model.issues == ()
    assert model.node("median").inputs


# ---------------------------------------------------------------- D2 uncollapsed discounting


def test_d2_uncollapsed_factors_are_a_side_output() -> None:
    result = read(DSCIM, adapter="dscim")
    edges = _edges(result)
    assert ("udfac", "upv") not in edges and ("udfac", "udf") in edges
    upv = result.flow.spec.node("upv")
    assert isinstance(upv, OpNode) and upv.caveats == []
    whens = [c.when for c in upv.formula.cases]  # type: ignore[union-attr]
    assert "euler types, aggregation uncollapsed" in whens and "gwr_gwr" in whens
    assert {s for s, t in edges if t == "upv"} == {"umd", "c_ctl", "econ"}


@pytest.mark.parametrize(
    ("dtype", "inputs"),
    [
        ("constant", {"umd"}),
        ("naive_ramsey", {"umd", "gc_ext"}),
        ("gwr_gwr", {"umd", "gc_ext"}),
        ("euler_gwr", {"umd", "c_ctl", "collapsed_pop"}),
    ],
)
def test_d2_uncollapsed_present_value_reads_what_its_type_needs(
    tmp_path: Path, dtype: str, inputs: set[str]
) -> None:
    run, call = dscim_base()
    call["menu_discs"] = [["adding_up", dtype]]
    result = read_dscim(tmp_path, run, call)
    assert {s for s, t in _edges(result) if t == "upv"} == inputs
    assert result.flow.model().issues == ()


def test_d2_open_type_draws_every_factor_input(tmp_path: Path) -> None:
    run, _ = dscim_base()
    result = read_dscim(tmp_path, run, None)
    assert {s for s, t in _edges(result) if t == "upv"} == {
        "umd",
        "gc_ext",
        "c_ctl",
        "collapsed_pop",
    }
    assert result.flow.spec.node("upv").caveats == ["depends on discount type"]


# ---------------------------------------------------------------- D3 ext_method


def test_d3_ext_method_belongs_to_the_fit(tmp_path: Path) -> None:
    result = read(DSCIM, adapter="dscim")
    assert "global_parameters.ext_method" in _records(result, "fit")
    assert "global_parameters.ext_method" not in _records(result, "gc_ext")
    run, call = dscim_base()
    run["global_parameters"]["ext_method"] = "linear"
    check = find(read_dscim(tmp_path, run, call), "ext_method is global_c_ratio")
    assert check.status == "fail" and check.node == "fit"
    assert "UnboundLocalError (wording inferred)" in (check.detail or "")


# ---------------------------------------------------------------- D4, D5 fair_aggregation


def test_d4_euler_types_need_no_fair_aggregation(tmp_path: Path) -> None:
    spec = read(DSCIM, adapter="dscim").flow.spec
    assert all(spec.node(f"dt_{t}").needs == [] for t in ("euler_ramsey", "euler_gwr"))
    run, call = dscim_base()
    run["global_parameters"]["fair_aggregation"] = []
    result = read_dscim(tmp_path, run, call)
    assert not [c for c in result.checks if "has a non-empty fair_aggregation" in c.label]


def test_d5_empty_fair_aggregation_warns(tmp_path: Path) -> None:
    run, call = dscim_base()
    run["global_parameters"]["fair_aggregation"] = []
    result = read_dscim(tmp_path, run, call)
    check = find(result, "fair_aggregation is not empty")
    assert check.status == "warn" and "327-336" in (check.detail or "")
    assert not result.failed
    assert find(read(DSCIM, adapter="dscim"), "fair_aggregation is not empty").status == "ok"


# ---------------------------------------------------------------- D7 the last fit year


def test_d7_extrapolation_follows_ext_subset_end_year(tmp_path: Path) -> None:
    run, call = dscim_base()
    run["global_parameters"]["ext_subset_end_year"] = 2089
    spec = read_dscim(tmp_path, run, call).flow.spec
    node = spec.node("gc_ext")
    assert (
        isinstance(node, OpNode) and node.label == "extrapolate consumption per capita after 2089"
    )
    assert "extrapolated after 2089" in node.caveats
    assert [c.when for c in node.formula.cases] == ["t \\le 2089", "t > 2089"]  # type: ignore[union-attr]
    assert "2099" not in str(node.formula)


# ---------------------------------------------------------------- D6 to D14


def test_d6_regenerate_sccs_is_a_call_argument(tmp_path: Path) -> None:
    run, call = dscim_base()
    call["regenerate_sccs"] = False
    assert find(read_dscim(tmp_path, run, call), "the call file names arguments").status == "ok"


def test_d8_d9_notes_name_the_recipes() -> None:
    spec = read(DSCIM, adapter="dscim").flow.spec
    points = " ".join(spec.node("dfpts").notes)
    assert "risk_aversion and equity write a list string" in points
    assert "adding_up keeps the ssp values" in points and "(inferred)" not in points
    damages = " ".join(spec.node("global_damages").notes)
    assert "one joint population-weighted certainty equivalent over ssp, model and region" in (
        damages
    )


def test_d10_quantreg_keeps_the_batch() -> None:
    reduce = read(DSCIM, adapter="dscim").flow.spec.node("reduce")
    assert isinstance(reduce, OpNode)
    cases = reduce.formula.cases  # type: ignore[union-attr]
    assert ("c", "quantreg: no reduction") in [(c.value, c.when) for c in cases]


def test_d11_a_damage_function_path_skips_the_fit(tmp_path: Path) -> None:
    run, call = dscim_base()
    run["global_parameters"]["damage_function_path"] = "/synthetic/df"
    fit = read_dscim(tmp_path, run, call).flow.spec.node("fit")
    assert fit.caveats[0] == "not run: the coefficients and the fit are read from files"
    assert any(
        "/synthetic/df/risk_aversion_euler_ramsey_eta1.421158116_rho0.00461878399_"
        "damage_function_*.nc4" in n
        for n in fit.notes
    )
    assert "global_parameters.damage_function_path" in [r.key for r in fit.config]
    plain = read(DSCIM, adapter="dscim").flow.spec.node("fit")
    assert plain.caveats[0].startswith("emission_scenario")


def test_d11_a_camel_sector_needs_the_library(tmp_path: Path) -> None:
    run, call = dscim_base()
    run["sectors"]["CAMEL_synthetic"] = run["sectors"].pop("synthetic_sector")
    call["sectors"] = ["CAMEL_synthetic"]
    result = read_dscim(tmp_path, run, call)
    check = find(result, "a CAMEL sector has paths.ssp_damage_function_library")
    assert check.status == "fail" and "menu_runs.py:101-113" in (check.detail or "")
    assert result.flow.spec.node("fit").caveats[0].startswith("not run")
    run["paths"]["ssp_damage_function_library"] = "/synthetic/df_library"
    result = read_dscim(tmp_path, run, call)
    assert find(result, "a CAMEL sector has").status == "ok"
    assert not [c for c in read(DSCIM, adapter="dscim").checks if "CAMEL" in c.label]


def test_d12_sector_path_is_a_recipe_key(tmp_path: Path) -> None:
    run, call = dscim_base()
    run["global_parameters"]["sector_path"] = "/synthetic/damages/synthetic_sector.zarr"
    check = find(read_dscim(tmp_path, run, call), "global_parameters holds recipe keys")
    assert check.status == "ok"


def test_d13_q_only_under_quantreg(tmp_path: Path) -> None:
    assert "q" not in read(DSCIM, adapter="dscim").flow.spec.dimensions
    run, call = dscim_base()
    run["global_parameters"]["fit_type"] = "quantreg"
    assert read_dscim(tmp_path, run, call).flow.spec.dimensions["q"].size == 19


def test_d14_s10_document_caveats() -> None:
    caveats = read(DSCIM, adapter="dscim").flow.spec.caveats
    assert "Dimensions are inferred. Sizes are unknown unless the config fixes them." in caveats
    assert "Recipe and discount type are call arguments, not keys of the run file." not in caveats
    assert any(
        c.startswith("menu_discs selects the recipe and the discount type.") for c in caveats
    )


# ---------------------------------------------------------------- unknowns the code settles


def test_file_names_hold_the_recipe_and_the_default_save_files(tmp_path: Path) -> None:
    run, call = dscim_base()
    del run["global_parameters"]["save_files"]
    spec = read_dscim(tmp_path, run, call).flow.spec
    note = spec.node("dfc").notes[-1]
    assert note.startswith(
        "Written as /synthetic/results/AR6_ssp/synthetic_sector/2020/unmasked"
        "[/fair_collapsed_<dims>]/risk_aversion_euler_ramsey_"
    )
    assert "is in the default save_files" in note and "NAME" not in note
    assert spec.node("c_pulse").notes[-1].startswith("Not written by default")


def test_mask_folder(tmp_path: Path) -> None:
    run, call = dscim_base()
    call["masks"] = ["mask1"]
    result = read_dscim(tmp_path, run, call)
    assert "/2020/mask1[" in result.flow.spec.node("scc").notes[-1]
    check = find(result, "masks come with AR6_ssp_climate.ecs_mask_path")
    assert check.status == "warn" and "nothing is masked" in (check.detail or "")
    run["AR6_ssp_climate"]["ecs_mask_path"] = "/synthetic/climate/masks.nc4"
    assert find(read_dscim(tmp_path, run, call), "masks come with").status == "ok"
    (tmp_path / "run.call.yaml").unlink()
    assert "{mask}" in read_dscim(tmp_path, run, None).flow.spec.node("scc").notes[-1]


@pytest.mark.parametrize(
    ("quantiles", "weights", "status"),
    [
        (None, None, "ok"),
        ([0.5] * 19, None, "ok"),
        ([0.1, 0.5], None, "fail"),
        (None, [1.0], "fail"),
    ],
)
def test_quantreg_lengths_are_checked_under_every_fit_type(
    tmp_path: Path, quantiles: list[float] | None, weights: list[float] | None, status: str
) -> None:
    run, call = dscim_base()
    assert run["global_parameters"]["fit_type"] == "ols"
    for key, value in (("quantreg_quantiles", quantiles), ("quantreg_weights", weights)):
        if value is not None:
            run["global_parameters"][key] = value
    check = find(read_dscim(tmp_path, run, call), "quantreg quantiles and weights")
    assert check.status == status and check.node == "fit"


def test_fair_dims_default_is_simulation(tmp_path: Path) -> None:
    run, call = dscim_base()
    assert "fair_dims_list" not in call
    check = find(read_dscim(tmp_path, run, call), "median_params with fair_dims")
    assert check.status == "ok" and "[[simulation]]" in (check.detail or "")


def test_usa_and_ar_are_required(tmp_path: Path) -> None:
    run, call = dscim_base()
    assert find(read_dscim(tmp_path, run, call), "call: USA and AR are given").status == "ok"
    del call["AR"]
    check = find(read_dscim(tmp_path, run, call), "call: USA and AR are given")
    assert check.status == "fail" and check.key == "AR"


def test_settled_texts_drop_inferred(tmp_path: Path) -> None:
    run, call = dscim_base()
    run["global_parameters"]["scc_quantiles"] = [0.5]
    run["AR6_ssp_climate"]["pulse_year"] = 2020
    result = read_dscim(tmp_path, run, call)
    for label in (
        "no key that is stored and never used",
        "AR6_ssp_climate has the required keys",
        "global_parameters.subset_dict is set",
        "call: menu_discs selects one value",
    ):
        assert "inferred" not in (find(result, label).detail or ""), label
    assert "menu_runs.py:44-45" in (find(result, "call: menu_discs selects").detail or "")


# ---------------------------------------------------------------- missing checks


def test_formula_string_6_is_known(tmp_path: Path) -> None:
    run, call = dscim_base()
    run["sectors"]["synthetic_sector"]["formula"] = "damages ~ -1 + anomaly"
    check = find(read_dscim(tmp_path, run, call), "the sector formula is one of the 12")
    assert check.status == "unknown" and "main_recipe.py:68" in (check.detail or "")


@pytest.mark.parametrize(
    ("formula", "status"),
    [
        ("damages ~ -1 + anomaly + np.power(anomaly, 2)", "fail"),
        ("damages ~ -1 + gmsl + np.power(gmsl, 2)", "ok"),
        ("damages ~ -1 + anomaly + np.power(anomaly, 2) + gmsl + np.power(gmsl, 2)", "ok"),
    ],
)
def test_clip_gmsl_with_another_formula_fails(tmp_path: Path, formula: str, status: str) -> None:
    run, call = dscim_base()
    run["global_parameters"]["clip_gmsl"] = True
    run["sectors"]["synthetic_sector"]["formula"] = formula
    check = find(read_dscim(tmp_path, run, call), "clip_gmsl comes with")
    assert check.status == status


def test_subset_dict_keys_are_coordinates(tmp_path: Path) -> None:
    assert find(read(DSCIM, adapter="dscim"), "subset_dict names coordinates").status == "ok"
    run, call = dscim_base()
    run["global_parameters"]["subset_dict"] = {"SSP": ["SSP2"]}
    check = find(read_dscim(tmp_path, run, call), "subset_dict names coordinates")
    assert check.status == "warn" and check.key == "global_parameters.subset_dict.SSP"


def test_relative_paths_resolve_against_the_working_directory_of_the_run(tmp_path: Path) -> None:
    """Settled: dscim passes paths as they are (menu_runs.py:87). The plan cannot know the
    working directory of the run, so the check stays unknown and says why."""
    run, call = dscim_base()
    run["paths"]["reduced_damages_library"] = "reduced"
    run["sectors"]["synthetic_sector"]["sector_path"] = "damages.zarr"
    result = read_dscim(tmp_path, run, call, inspect=True)
    for label in ("the reduced damage files", "the batch chunk of the sector damages"):
        check = find(result, label)
        assert check.status == "unknown" and "working directory of the run" in (check.detail or "")
