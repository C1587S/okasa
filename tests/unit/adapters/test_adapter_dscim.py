"""The DSCIM adapter: flow, choices, FaIR nodes and checks."""

from __future__ import annotations

import itertools
from pathlib import Path
from typing import Any

import pytest

from okasa.adapters import AdapterError, read
from okasa.adapters._config import NOT_READ
from okasa.adapters.dscim import DISCOUNT_TYPES, RECIPES, family
from tests.unit.adapters.helpers import DSCIM, DSCIM_CALL, dscim_base, find, read_dscim

#: Node ids of the DSCIM flow, in table order. The plan keeps every one.
FLOW_IDS = [
    "sector_damages",
    "socioec",
    "reduce",
    "reduced",
    "econ",
    "global_damages",
    "gmst",
    "dfpts",
    "gc_agg",
    "gc_ext",
    "gc",
    "fit",
    "dfc",
    "dffit",
    "fair",
    "fair_prep",
    "conversion",
    "dam_fair",
    "cons",
    "c_ctl",
    "c_pulse",
    "md",
    "mdo",
    "dfac",
    "pv",
    "umd",
    "usc",
    "median",
    "scc",
    "udf",
]


def _group(result: Any, group_id: str) -> Any:
    return next(g for g in result.flow.spec.groups if g.id == group_id)


def test_every_node_of_the_research_flow_is_there() -> None:
    """The synthetic run does not list median, so its node is left out (sign-off D1)."""
    result = read(DSCIM, adapter="dscim")
    ids = {n.id for n in result.flow.spec.nodes}
    assert set(FLOW_IDS) - {"median"} <= ids and "median" not in ids
    members = {m for g in result.flow.spec.groups if g.kind == "one_of" for m in g.members}
    added = ids - set(FLOW_IDS) - members
    assert added == {"udfac", "upv"}
    assert not {"gdppc", "collapsed_pop"} & ids  # euler_ramsey, family K, risk_aversion
    model = result.flow.model()
    assert model.issues == ()
    assert model.main_path[0] == "sector_damages" and model.main_path[-1] == "scc"


def _steps(**kwargs: Any) -> dict[str, Any]:
    from okasa.provenance import plan

    document = plan(DSCIM, adapter="dscim", **kwargs)
    return {s.id: s for s in document.steps}


def test_no_step_reads_gdppc_on_the_default_path() -> None:
    steps = _steps()
    assert all("gdppc" not in s.inputs and "collapsed_pop" not in s.inputs for s in steps.values())
    assert "gdppc" not in steps and "collapsed_pop" not in steps


def test_gdppc_stays_where_the_gwr_branch_uses_it(tmp_path: Path) -> None:
    run, call = dscim_base()
    call["menu_discs"] = [["risk_aversion", "gwr_gwr"]]
    model = read_dscim(tmp_path, run, call).flow.model()
    assert model.node("gdppc") is not None and model.node("collapsed_pop") is not None


def test_global_consumption_reads_the_economy_only() -> None:
    steps = _steps()
    assert steps["gc_agg"].inputs == ["econ"]
    assert steps["gc_ext"].inputs == ["gc_agg", "econ"]
    assert steps["gc_ext"].op == "extrapolate"


def test_damage_points_read_costs_population_and_temperature() -> None:
    steps = _steps()
    assert steps["global_damages"].inputs == ["reduced", "econ", "gmst"]


def test_dffit_is_a_co_output_of_the_fit() -> None:
    steps = _steps()
    assert "predict" not in steps
    assert [o.name for o in steps["fit"].outputs] == ["dfc", "dffit"]


def test_kappa_is_an_input_of_md() -> None:
    steps = _steps()
    assert "conversion" in steps["md"].inputs


def test_steps_carry_group_number_title_and_level() -> None:
    steps = _steps()
    expected = {
        "sector_damages": (1, "INGEST", "D1"),
        "conversion": (1, "INGEST", None),
        "reduce": (2, "PREPROCESS", "D1"),
        "global_damages": (3, "RECIPE", "D2"),
        "gc_ext": (3, "RECIPE", "D2"),
        "fit": (4, "DAMAGE FUNCTION", "D2"),
        "fair_prep": (5, "CLIMATE PULSE", "D1"),  # global from the start (G2, lead decision)
        "cons": (5, "CLIMATE PULSE", "D2"),
        "md": (5, "CLIMATE PULSE", "D3"),
        "umd": (6, "SCC", "D2"),
        "pv": (6, "SCC", "D3"),
    }
    for step_id, (group, title, level) in expected.items():
        step = steps[step_id]
        assert (step.group, step.group_title, step.level) == (group, title, level), step_id


def test_collapsed_population_caveat_is_printed_for_a_gwr_type(tmp_path: Path) -> None:
    run, call = dscim_base()
    call["menu_discs"] = [["risk_aversion", "gwr_gwr"]]
    spec = read_dscim(tmp_path, run, call).flow.spec
    texts = [c for n in spec.nodes for c in n.caveats]
    assert any(t.startswith("constant_gwr collapses like the gwr types.") for t in texts)


def test_call_file_beside_the_run_file_selects_the_run() -> None:
    result = read(DSCIM, adapter="dscim")
    assert result.call is not None and result.call.path == str(DSCIM_CALL)
    recipe = _group(result, "recipe")
    assert recipe.members == ["recipe_adding_up", "recipe_risk_aversion", "recipe_equity"]
    assert recipe.default == "recipe_risk_aversion"
    discount = _group(result, "discount_type")
    assert discount.default == "dt_euler_ramsey" and len(discount.members) == 8
    record = result.flow.spec.node("recipe_risk_aversion").config[0]
    assert (record.key, record.value, record.argument) == ("menu_discs", "risk_aversion", True)
    assert record.file == DSCIM_CALL.name and record.line == 5
    assert result.flow.spec.node("recipe_adding_up").config == []


def test_without_a_call_file_the_choices_stay_open(tmp_path: Path) -> None:
    run, _ = dscim_base()
    result = read_dscim(tmp_path, run, None)
    assert result.call is None
    for group_id in ("recipe", "discount_type"):
        group = _group(result, group_id)
        assert group.default is None and "not selected" in (group.sublabel or "")
    check = find(result, "the call arguments select the run")
    assert check.status == "warn" and "does not select the run" in (check.detail or "")
    assert not any(r.argument for n in result.flow.spec.nodes for r in n.config)
    assert result.flow.model().issues == ()


def test_call_file_can_be_given(tmp_path: Path) -> None:
    _, call = dscim_base()
    call["menu_discs"] = [["adding_up", "constant"]]
    other = tmp_path / "other.yaml"
    import yaml

    other.write_text(yaml.safe_dump(call), encoding="utf-8")
    result = read(DSCIM, adapter="dscim", call=other)
    assert _group(result, "recipe").default == "recipe_adding_up"
    assert _group(result, "discount_type").default == "dt_constant"


def test_discount_types_in_three_families() -> None:
    assert [family(t) for t in DISCOUNT_TYPES] == ["K", "M", "G", "K", "K", "G", "G", "G"]
    spec = read(DSCIM, adapter="dscim").flow.spec
    assert spec.node("dt_constant_gwr").short == "constant_gwr · G"
    assert spec.node("dt_euler_ramsey").needs == []  # sign-off D4


def test_fit_type_is_a_choice_from_the_yaml() -> None:
    result = read(DSCIM, adapter="dscim")
    group = _group(result, "fit_type")
    assert group.members == ["fit_ols", "fit_quantreg"] and group.default == "fit_ols"
    record = result.flow.spec.node("fit_ols").config[0]
    assert record.key == "global_parameters.fit_type" and record.line == 4 and not record.argument


def test_fair_nodes_and_the_two_meanings_of_rcp() -> None:
    result = read(DSCIM, adapter="dscim")
    spec = result.flow.spec
    assert spec.node("fair").kind == "external"
    assert "calls this coordinate rcp" in (spec.dimensions["emission_scenario"].label or "")
    model = result.flow.model()
    prep = {d.name: d.size for d in model.node("fair_prep").dims or ()}
    assert prep["gas"] == 1 and prep["emission_scenario"] == 2 and "pulse_year" not in prep
    assert model.row("fair_prep#emission_scenario").labels == ("ssp245", "ssp370")
    pulse = next(r for r in spec.node("fair_prep").config if r.key == "pulse_years")
    assert pulse.argument and pulse.value == "[2020]"
    assert (
        "emission_scenario is the FaIR file's rcp, not the damage rcp." in spec.node("fit").caveats
    )


def test_the_nine_caveats_are_printed(tmp_path: Path) -> None:
    run, call = dscim_base()
    run["global_parameters"]["fair_aggregation"] = ["ce", "mean", "median", "median_params"]
    spec = read_dscim(tmp_path, run, call).flow.spec
    texts = [*spec.caveats, *(c for n in spec.nodes for c in n.caveats)]
    for start in (
        "Global consumption depends on the recipe and on the discount type.",
        "The damage function coefficients depend on the discount type and on the recipe.",
        "ce takes the certainty equivalent first",
        "median_params uses no consumption",
        "median comes from the uncollapsed SCCs.",
        "Constant types add discrate (6 values) and have no factor file.",
        "emission_scenario is the FaIR file's rcp, not the damage rcp.",
        "menu_discs selects the recipe and the discount type.",
        "Dimensions are inferred.",
        "The growth of consumption under equity is capped.",
    ):
        assert any(t.startswith(start) for t in texts), start


@pytest.mark.parametrize(
    ("recipe", "dtype", "fit"),
    list(itertools.product(RECIPES, DISCOUNT_TYPES, ("ols", "quantreg"))),
)
def test_every_selection_resolves(tmp_path: Path, recipe: str, dtype: str, fit: str) -> None:
    run, call = dscim_base()
    call["menu_discs"] = [[recipe, dtype]]
    run["global_parameters"]["fit_type"] = fit
    model = read_dscim(tmp_path, run, call).flow.model()
    assert model.issues == ()
    scc = {d.name for d in model.node("scc").dims or ()}
    assert ("discrate" in scc) == (dtype.startswith("constant"))
    assert ("q" in scc) == (fit == "quantreg")


def test_family_g_keeps_ssp_and_model_as_labels(tmp_path: Path) -> None:
    run, call = dscim_base()
    call["menu_discs"] = [["equity", "naive_gwr"]]
    model = read_dscim(tmp_path, run, call).flow.model()
    pop = {d.name for d in model.node("collapsed_pop").dims or ()}
    assert pop == {"region", "year"}
    dfc = {d.name: d.size for d in model.node("dfc").dims or ()}
    assert dfc["ssp"] == 1 and dfc["model"] == 1


def test_waiter_schema_is_refused_by_name(tmp_path: Path) -> None:
    path = tmp_path / "testing_config.yaml"
    path.write_text(
        "global_parameters:\n  menu_type: risk_aversion\n  discounting_type: ramsey\n"
        "econvars: {}\nclimate: {}\n",
        encoding="utf-8",
    )
    with pytest.raises(AdapterError, match="Waiter schema of dscim"):
        read(path, adapter="dscim")


# ---------------------------------------------------------------- checks


def _run(change: Any) -> Any:
    def apply(run: dict[str, Any], call: dict[str, Any]) -> None:
        change(run, call)

    return apply


ROWS: list[tuple[str, Any, str, str]] = [
    (
        "required-key",
        lambda r, c: r["paths"].pop("reduced_damages_library"),
        "the keys run_ssps reads are set",
        "fail",
    ),
    (
        "injected-key",
        lambda r, c: r["global_parameters"].update(eta=2.0),
        "global_parameters holds no key that run_ssps injects",
        "fail",
    ),
    (
        "unknown-recipe",
        lambda r, c: c.update(menu_discs=[["baseline", "constant"]]),
        "each recipe of menu_discs",
        "fail",
    ),
    (
        "unknown-discount",
        lambda r, c: c.update(menu_discs=[["equity", "ramsey"]]),
        "each discount type of menu_discs",
        "fail",
    ),
    (
        "quantreg-lengths",
        lambda r, c: r["global_parameters"].update(
            quantreg_quantiles=[0.1, 0.5], quantreg_weights=[1.0]
        ),
        "quantreg quantiles and weights have equal lengths",
        "fail",
    ),
    (
        "clip-gmsl",
        lambda r, c: r["global_parameters"].update(clip_gmsl=True),
        "clip_gmsl comes with",
        "fail",
    ),
    (
        "fit-type",
        lambda r, c: r["global_parameters"].update(fit_type="ridge"),
        "fit_type is ols or quantreg",
        "fail",
    ),
    (
        "fair-aggregation",
        lambda r, c: r["global_parameters"].update(fair_aggregation=["ce", "mode"]),
        "each fair_aggregation is",
        "fail",
    ),
    (
        "median-params-dims",
        lambda r, c: c.update(fair_dims_list=[["simulation", "rcp"]]),
        "median_params with fair_dims of simulation only",
        "warn",
    ),
    (
        "risk-aversion-quantreg",
        lambda r, c: r["global_parameters"].update(fit_type="quantreg"),
        "risk_aversion and equity are not combined with quantreg",
        "warn",
    ),
    (
        "climate-key",
        lambda r, c: r["AR6_ssp_climate"].update(pulse_year=2020),
        "AR6_ssp_climate has the required keys of Climate",
        "fail",
    ),
    ("order", lambda r, c: c.pop("order"), "call: order is scc", "warn"),
    ("collision", lambda r, c: None, "another run can overwrite these files", "warn"),
    (
        "eta-integral",
        lambda r, c: c.update(eta_rhos=[[2.0, 0.001]]),
        "eta prints as 2.0 in file names",
        "warn",
    ),
    (
        "empty-fair-aggregation",
        lambda r, c: r["global_parameters"].update(fair_aggregation=[]),
        "fair_aggregation is not empty",
        "warn",
    ),
    (
        "subset-dict",
        lambda r, c: r["global_parameters"].pop("subset_dict"),
        "global_parameters.subset_dict is set",
        "fail",
    ),
    (
        "unused-key",
        lambda r, c: r["global_parameters"].update(scc_quantiles=[0.5]),
        "no key that is stored and never used",
        "warn",
    ),
    (
        "unlisted-key",
        lambda r, c: r["global_parameters"].update(colour="x"),
        "global_parameters holds recipe keys",
        "warn",
    ),
    (
        "two-pairs",
        lambda r, c: c.update(menu_discs=[["equity", "constant"], ["adding_up", "constant"]]),
        "call: menu_discs selects one value",
        "warn",
    ),
    (
        "unknown-argument",
        lambda r, c: c.update(regenerate=True),
        "the call file names arguments",
        "warn",
    ),
    (
        "sector-missing",
        lambda r, c: c.update(sectors=["other"]),
        "sector other is in the run file",
        "fail",
    ),
    (
        "ext-method",
        lambda r, c: r["global_parameters"].update(ext_method="linear"),
        "ext_method is global_c_ratio",
        "fail",
    ),
]


@pytest.mark.parametrize(
    ("change", "label", "status"), [r[1:] for r in ROWS], ids=[r[0] for r in ROWS]
)
def test_check_row(tmp_path: Path, change: Any, label: str, status: str) -> None:
    run, call = dscim_base()
    change(run, call)
    check = find(read_dscim(tmp_path, run, call), label)
    assert check.status == status, check
    assert check.detail


def test_formula_is_known_and_adding_up_eta_is_never_decided() -> None:
    """The synthetic formula is string 6 of the 12 (sign-off, main_recipe.py:68)."""
    result = read(DSCIM, adapter="dscim")
    assert find(result, "the sector formula is one of the 12 exact strings").status == "ok"
    assert (
        find(result, "reduce_damages is not called with adding_up and an eta").status == "unknown"
    )


def test_synthetic_run_has_no_failed_check() -> None:
    result = read(DSCIM, adapter="dscim")
    assert [c.label for c in result.checks if c.status == "fail"] == []
    assert not result.failed


# ---------------------------------------------------------------- checks with files


def test_file_checks_are_unknown_without_inspect() -> None:
    result = read(DSCIM, adapter="dscim")
    for label in (
        "the reduced damage files of the recipe exist",
        "the batch chunk of the sector damages is 15",
        "the FaIR file has the pulse year",
    ):
        assert find(result, label).detail == NOT_READ


def _reduced(tmp: Path, run: dict[str, Any], names: list[str]) -> None:
    lib = tmp / "reduced"
    folder = lib / "synthetic_sector"
    folder.mkdir(parents=True)
    for name in names:
        (folder / name).mkdir()
    run["paths"]["reduced_damages_library"] = str(lib)


def test_reduced_files_are_tested_with_inspect(tmp_path: Path) -> None:
    run, call = dscim_base()
    _reduced(tmp_path, run, ["risk_aversion_cc_eta1.421158116.zarr"])
    check = find(read_dscim(tmp_path, run, call, inspect=True), "the reduced damage files")
    assert check.status == "fail" and "Risk-aversion CEs not found" in (check.detail or "")
    assert "risk_aversion_no_cc_eta1.421158116.zarr" in (check.detail or "")


def test_adding_up_files_are_tested_with_inspect(tmp_path: Path) -> None:
    run, call = dscim_base()
    call["menu_discs"] = [["adding_up", "constant"]]
    _reduced(tmp_path, run, ["adding_up_cc.zarr", "adding_up_no_cc.zarr"])
    assert (
        find(read_dscim(tmp_path, run, call, inspect=True), "the reduced damage files").status
        == "ok"
    )
    run, call = dscim_base()
    call["menu_discs"] = [["adding_up", "constant"]]
    (tmp_path / "b").mkdir()
    _reduced(tmp_path / "b", run, ["adding_up_cc.zarr"])
    check = find(read_dscim(tmp_path, run, call, inspect=True), "the reduced damage files")
    assert check.status == "fail" and "Adding up reduced damages not found" in (check.detail or "")


@pytest.mark.parametrize(("chunk", "status"), [(15, "ok"), (5, "fail")])
def test_batch_chunk_from_zarr_metadata(tmp_path: Path, chunk: int, status: str) -> None:
    xr = pytest.importorskip("xarray")
    pytest.importorskip("zarr")
    numpy = pytest.importorskip("numpy")
    store = tmp_path / "damages.zarr"
    array = xr.DataArray(numpy.zeros((30, 2)), dims=["batch", "region"])
    xr.Dataset({"delta": array, "histclim": array}).chunk({"batch": chunk}).to_zarr(
        store, consolidated=False
    )
    run, call = dscim_base()
    run["sectors"]["synthetic_sector"]["sector_path"] = str(store)
    check = find(
        read_dscim(tmp_path, run, call, inspect=True), "the batch chunk of the sector damages"
    )
    assert check.status == status, check


def test_fair_labels_from_the_file_header(tmp_path: Path) -> None:
    xr = pytest.importorskip("xarray")
    pytest.importorskip("h5netcdf")
    numpy = pytest.importorskip("numpy")
    path = tmp_path / "fair.nc4"
    coords = {"gas": ["CO2_Fossil"], "rcp": ["ssp245"], "pulse_year": [2020]}
    array = xr.DataArray(numpy.zeros((1, 1, 1)), dims=["gas", "rcp", "pulse_year"], coords=coords)
    xr.Dataset({"pulse_temperature": array}).to_netcdf(path, engine="h5netcdf")
    run, call = dscim_base()
    run["AR6_ssp_climate"]["gmst_fair_path"] = str(path)
    check = find(read_dscim(tmp_path, run, call, inspect=True), "the FaIR file has the pulse year")
    assert check.status == "fail" and "rcp ssp370" in (check.detail or "")
    run["AR6_ssp_climate"]["emission_scenarios"] = ["ssp245"]
    check = find(read_dscim(tmp_path, run, call, inspect=True), "the FaIR file has the pulse year")
    assert check.status == "ok"


# ---------------------------------------------------------------- year sizes

#: Year size of every step of the synthetic plan that has the year dimension.
#: The demo files hold 2010 to 2099 (90 years). Pulse year 2020, ext_end_year 2300.
#: The code cuts the economic data to pulse - 2 through 2099 (simple_storage.py:350, 363),
#: and global consumption runs to ext_end_year (main_recipe.py:846-855). The fit and the
#: pulse stages run from the pulse year to 2300. FaIR holds 2000 to 2300.
YEAR_SIZES = {
    "1.1": 90,  # sector damages, as the file
    "1.2": 90,  # socioec
    "1.3": 90,  # econ
    "1.4": 90,  # gmst
    "2.1": 90,  # reduced damages, as the file
    "3.1": 82,  # 2018 to 2099
    "3.2": 283,  # 2018 to 2300
    "3.3": 82,  # 2018 to 2099
    # 4.1: 80 fitted years (main_recipe.py:529, utils.py:401), then the years after
    # ext_subset_end_year up to the last year of global consumption (utils.py:382, 429-440): 281
    "4.1": 281,  # 2020 to 2300
    "5.1": 301,  # the FaIR file
    "5.2": 281,
    "5.3": 281,
    "5.4": 281,
    "5.5": 281,
    "6.1": 281,
    "6.2": 281,
    "6.3": 281,
}


@pytest.mark.parametrize("name", ["plan.inspect.synthetic.json", "plan.run.synthetic.json"])
def test_year_size_of_every_dscim_step_is_pinned(name: str) -> None:
    import json

    from tests.unit.adapters.helpers import ADAPTERS

    plan = json.loads((ADAPTERS / "dscim" / name).read_text(encoding="utf-8"))
    found: dict[str, set[int]] = {}
    for step in plan["steps"]:
        for out in step["outputs"]:
            for dim in out["dims"]:
                if dim["name"] == "year":
                    found.setdefault(step["number"], set()).add(dim["size"])
    assert found == {k: {v} for k, v in YEAR_SIZES.items()}


def _year(model: Any, node: str) -> int | None:
    return next(d.size for d in model.node(node).dims if d.name == "year")


@pytest.mark.parametrize(
    ("pulse", "end", "cut", "consumption"),
    [(2020, 2300, 82, 283), (2025, 2200, 77, 178), (2010, 2300, 92, 293)],
)
def test_year_sizes_follow_the_pulse_year_and_ext_end_year(
    tmp_path: Path, pulse: int, end: int, cut: int, consumption: int
) -> None:
    run, call = dscim_base()
    call["pulse_years"] = [pulse]
    run["global_parameters"]["ext_end_year"] = end
    model = read_dscim(tmp_path, run, call).flow.model()
    assert _year(model, "dfpts") == cut  # pulse - 2 to 2099
    assert _year(model, "gc") == consumption  # pulse - 2 to ext_end_year
    assert _year(model, "dfc") == end - pulse + 1  # pulse to ext_end_year
    if end == 2300:  # FaIR always runs to 2300, so a shorter ext_end_year disagrees with it
        assert model.issues == ()


def test_year_size_stays_open_without_a_pulse_year(tmp_path: Path) -> None:
    run, call = dscim_base()
    del call["pulse_years"]
    model = read_dscim(tmp_path, run, call).flow.model()
    assert _year(model, "dfpts") is None and _year(model, "gc") is None
