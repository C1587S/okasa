"""The corrections of the methods sign-off M3 to the cil_regionalization adapter.

Each test builds a tiny synthetic config in a temp folder. The ids E1 to E13 are
the rows of the sign-off.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from okasa.adapters import read
from okasa.spec.models import OpNode
from tests.unit.adapters.helpers import cil_base, find, read_cil, warming_base


def _dims(result: Any, node: str) -> list[str]:
    return [d.name for d in result.flow.model().node(node).dims or ()]


def _pooled() -> dict[str, Any]:
    """A pooled run that passes every config check."""
    data = cil_base()
    data["stats"]["time_reduction"] = "pooled"
    data["output"]["write_leaves"] = True
    data["reduce"] = {"pandas": {"memory_gb": 4}}
    return data


def _per_year() -> dict[str, Any]:
    """A per_year run that passes every config check."""
    data = _pooled()
    data["stats"]["time_reduction"] = "per_year"
    data["stats"]["years"] = [2020, 2099]
    del data["stats"]["windows"]
    return data


def _fails(result: Any) -> list[str]:
    return [c.label for c in result.checks if c.status == "fail"]


# ---------------------------------------------------------------- E1 write_reduced


@pytest.mark.parametrize(
    ("reduction", "status"),
    [("window_mean", "ok"), ("pooled", "fail"), ("per_year", "fail")],
)
def test_e1_write_reduced_only_with_window_mean(
    tmp_path: Path, reduction: str, status: str
) -> None:
    data = {"window_mean": cil_base, "pooled": _pooled, "per_year": _per_year}[reduction]()
    data["output"]["write_reduced"] = True
    check = find(read_cil(tmp_path, data), "output.write_reduced only with window_mean")
    assert check.status == status and check.key == "output.write_reduced"
    assert "montecarlo.py:1694-1714" in (check.detail or "")


def test_e1_write_reduced_fails_under_warming_levels(tmp_path: Path) -> None:
    data = warming_base()
    data["output"]["write_reduced"] = True
    assert data["stats"]["time_reduction"] == "window_mean"
    check = find(read_cil(tmp_path, data), "output.write_reduced only with window_mean")
    assert check.status == "fail"


# ---------------------------------------------------------------- E2 two time reductions


def test_e2_per_year_with_windows_fails(tmp_path: Path) -> None:
    data = _per_year()
    data["stats"]["windows"] = [[2020, 2039]]
    check = find(read_cil(tmp_path, data), "per_year has no stats.windows")
    assert check.status == "fail" and check.key == "stats.windows"
    assert find(read_cil(tmp_path, _per_year()), "per_year has no stats.windows").status == "ok"


def test_e2_per_year_with_warming_levels_fails(tmp_path: Path) -> None:
    data = warming_base()
    data["stats"]["time_reduction"] = "per_year"
    data["stats"]["years"] = [2020, 2099]
    check = find(read_cil(tmp_path, data), "per_year has no stats.windows")
    assert check.status == "fail" and check.key == "stats.warming_levels"
    assert "601-612" in (check.detail or "")


def test_e2_years_without_per_year_fails(tmp_path: Path) -> None:
    data = cil_base()
    data["stats"]["years"] = [2020, 2099]
    check = find(read_cil(tmp_path, data), "stats.years only with per_year")
    assert check.status == "fail" and "614-618" in (check.detail or "")
    assert not [c for c in read_cil(tmp_path, cil_base()).checks if "stats.years" in c.label]


def test_e2_years_in_reverse_order_fail(tmp_path: Path) -> None:
    data = _per_year()
    data["stats"]["years"] = [2099, 2020]
    check = find(read_cil(tmp_path, data), "stats.years first is not after last")
    assert check.status == "fail" and "596-600" in (check.detail or "")
    assert find(read_cil(tmp_path, _per_year()), "stats.years first").status == "ok"


# ---------------------------------------------------------------- E3 pooled, per_year


def test_e3_pooled_labels_rows_by_window_and_pools_the_years(tmp_path: Path) -> None:
    result = read_cil(tmp_path, _pooled())
    assert _fails(result) == []
    model = result.flow.model()
    assert model.issues == ()
    spec = result.flow.spec
    pooled = spec.node("pooled")
    assert isinstance(pooled, OpNode)
    assert not pooled.transform.unknown and pooled.caveats == []
    assert list(pooled.transform.introduce) == ["window"] and not pooled.transform.contract
    assert {"year", "window"} <= set(_dims(result, "means"))
    mean = spec.node("mean")
    assert isinstance(mean, OpNode) and "year" in mean.transform.reduce
    quantiles = spec.node("quantiles")
    assert isinstance(quantiles, OpNode) and "year" in quantiles.transform.reduce
    out = _dims(result, "out")
    assert "window" in out and "year" not in out
    formula = quantiles.formula
    assert formula is not None and "t \\in w" in str(mean.formula)


def test_e3_per_year_keeps_the_year_and_has_no_window(tmp_path: Path) -> None:
    result = read_cil(tmp_path, _per_year())
    assert _fails(result) == []
    assert result.flow.model().issues == ()
    node = result.flow.spec.node("per_year")
    assert isinstance(node, OpNode) and node.caveats == [] and node.concept == "select"
    assert "2020 \\le t \\le 2099" in str(node.formula)
    out = _dims(result, "out")
    assert "year" in out and "window" not in out


# ---------------------------------------------------------------- E4 warming levels and pooled


def test_e4_warming_levels_with_pooled_take_no_mean(tmp_path: Path) -> None:
    data = warming_base()
    data["stats"]["time_reduction"] = "pooled"
    result = read_cil(tmp_path, data)
    assert _fails(result) == []
    assert result.flow.model().issues == ()
    warming = result.flow.spec.node("warming")
    assert isinstance(warming, OpNode) and isinstance(warming.formula, list)
    assert "operatorname{mean}_{t" not in warming.formula[-1]
    assert not warming.transform.contract
    # the plan cannot draw the sample at a level, so the statistics state no change (a gap)
    stats = result.flow.spec.node("quantiles")
    assert isinstance(stats, OpNode) and stats.transform.unknown


def test_e4_warming_levels_with_window_mean_keep_the_mean() -> None:
    from tests.unit.adapters.helpers import CIL_WL

    warming = read(CIL_WL, adapter="cil_regionalization").flow.spec.node("warming")
    assert isinstance(warming, OpNode) and isinstance(warming.formula, list)
    assert "operatorname{mean}_{t \\in I_p}" in warming.formula[-1]
    # two steps that run at different times are drawn as one: no order is implied
    assert warming.transform.unknown and not warming.transform.contract


# ---------------------------------------------------------------- E5 leaves manifest


def test_e5_passthrough_writes_no_leaves_manifest(tmp_path: Path) -> None:
    data = cil_base()
    del data["weights"]
    data["data"]["kind"] = "intensive"
    data["data"]["region_col"] = "region"
    data["output"]["write_leaves"] = True
    notes = read_cil(tmp_path, data).flow.spec.node("leaves").notes
    assert notes and not any("manifest" in n for n in notes)
    data = cil_base()
    data["output"]["write_leaves"] = True
    notes = read_cil(tmp_path, data).flow.spec.node("leaves").notes
    assert any("leaves.manifest.json" in n for n in notes)


# ---------------------------------------------------------------- E6 model_dims


@pytest.mark.parametrize(
    ("model_dims", "counts", "status"),
    [(None, False, "ok"), ([], False, "fail"), (["gcm"], True, "ok"), (None, True, "fail")],
)
def test_e6_model_dims(
    tmp_path: Path, model_dims: list[str] | None, counts: bool, status: str
) -> None:
    data = cil_base()
    if model_dims is not None:
        data["stats"]["model_dims"] = model_dims
    if counts:
        data["stats"]["include_n_members"] = True
    check = find(read_cil(tmp_path, data), "stats.model_dims names sample dimensions")
    assert check.status == status
    assert "Stage reduce over a subset of leaves also needs it" in (check.detail or "")


# ---------------------------------------------------------------- E7, E8 small tables


def test_e7_gmst_rows_are_checked_whatever_join_says(tmp_path: Path) -> None:
    data = warming_base()
    data["stats"]["warming_levels"]["gmst"] = "gmst.csv"
    data["stats"]["warming_levels"]["join"] = "other"
    (tmp_path / "gmst.csv").write_text("gcm,rcp,year,temp\ngcm-a,rcp85,2000,0.1\n")
    check = find(read_cil(tmp_path, data, inspect=True), "every member the tree declares")
    assert check.status == "fail"


def test_e8_smme_match_is_exact_or_through_the_declared_row(tmp_path: Path) -> None:
    """model_weights.py:50-52: letter for letter, or the row declared for the member."""
    data = cil_base()
    data["tree"]["expect"]["gcm"] = ["surrogate_GCM-A", "GCM-B"]
    data["tree"]["exclude"] = [["batch1", "rcp85", "GCM-B"]]
    data["stats"]["model_weights"] = "smme.tsv"
    (tmp_path / "smme.tsv").write_text("model\tweight\nsurrogate_GCM-A\t0.5\nGCM-B\t0.5\n")
    check = find(read_cil(tmp_path, data, inspect=True), "every model value has a row")
    assert check.status == "ok", check
    # the old rule dropped surrogate_ and the star and folded the case: no longer a match
    (tmp_path / "smme.tsv").write_text("model\tweight\ngcm-a*\t0.5\ngcm-b\t0.5\n")
    check = find(read_cil(tmp_path, data, inspect=True), "every model value has a row")
    assert check.status == "fail" and "2 values" in (check.detail or "")
    # the row declared for each member makes the match
    data["stats"]["model_weight_names"] = {"surrogate_GCM-A": "gcm-a*", "GCM-B": "gcm-b"}
    check = find(read_cil(tmp_path, data, inspect=True), "every model value has a row")
    assert check.status == "ok", check


def test_e8_repeated_rows_and_shared_rows_are_refused(tmp_path: Path) -> None:
    data = cil_base()
    data["stats"]["model_weights"] = "smme.tsv"
    (tmp_path / "smme.tsv").write_text("model\tweight\ngcm-a\t0.5\ngcm-a\t0.5\ngcm-b\t1\n")
    check = find(read_cil(tmp_path, data, inspect=True), "every model value has a row")
    assert check.status == "fail" and "more than once" in (check.detail or "")
    (tmp_path / "smme.tsv").write_text("model\tweight\ngcm-a\t0.5\n")
    data["stats"]["model_weight_names"] = {"gcm-b": "gcm-a"}
    check = find(read_cil(tmp_path, data, inspect=True), "every model value has a row")
    assert check.status == "fail" and "would go to" in (check.detail or "")


# ---------------------------------------------------------------- E9 to E12 texts


def test_e9_window_holds_the_impact_span() -> None:
    from tests.unit.adapters.helpers import CIL_WL

    spec = read(CIL_WL, adapter="cil_regionalization").flow.spec
    notes = " ".join(spec.node("warming").notes)
    assert "window holds the impact span label, warming_level the level" in notes
    assert "at <level>" not in notes
    assert spec.dimensions["window"].label == "impact span of a period"


def test_e10_the_source_dimension_is_named_by_the_plan(tmp_path: Path) -> None:
    from tests.unit.adapters.test_adapter_cil import _artifact

    label = read_cil(tmp_path, cil_base()).flow.spec.dimensions["hierid"].label or ""
    assert "hierid is the plan's name" in label and "source key column" in label
    data = cil_base()
    _artifact(tmp_path, data, source_key_columns=["region_key"])
    label = read_cil(tmp_path, data, inspect=True).flow.spec.dimensions["hierid"].label or ""
    assert label.endswith("source key columns: region_key")


def test_e11_statistic_labels_are_those_the_tool_writes(tmp_path: Path) -> None:
    from okasa.adapters.cil_regionalization import quantile_label

    assert [quantile_label(q) for q in (0.05, 0.5, 0.025, 0.17, 1.0)] == [
        "q05",
        "q50",
        "q2.5",
        "q17",
        "q100",
    ]
    # the library tests percent == int(percent) with no rounding first (stats.py:1069-1073)
    assert quantile_label(0.07) == "q7"
    label = read_cil(tmp_path, cil_base()).flow.spec.dimensions["statistic"].label
    assert label == "statistic: mean, q05, q50, q95"
    data = cil_base()
    data["stats"]["quantiles"] = [0.5, 0.50000000001]
    check = find(read_cil(tmp_path, data), "stats.quantiles lie in [0, 1]")
    assert check.status == "fail" and "Repeated labels: q50" in (check.detail or "")


def test_e12_unmatched_sibling_rows_raise(tmp_path: Path) -> None:
    notes = " ".join(read_cil(tmp_path, cil_base()).flow.spec.node("subtract").notes)
    assert "a row of the sibling that the leaf lacks" in notes
    assert "montecarlo.py:3050-3071" in notes
    assert "are dropped" not in notes


# ---------------------------------------------------------------- unknowns the code settles


def test_the_reduced_table_is_described(tmp_path: Path) -> None:
    data = cil_base()
    data["output"]["write_reduced"] = True
    notes = " ".join(read_cil(tmp_path, data).flow.spec.node("out").notes)
    assert "one row per target, window and member" in notes and "not stated" not in notes


def test_no_check_says_not_stated_or_wording_not_in_the_note(tmp_path: Path) -> None:
    for data in (cil_base(), warming_base(), _pooled(), _per_year()):
        for check in read_cil(tmp_path, data).checks:
            detail = check.detail or ""
            assert "not stated" not in detail and "not in the note" not in detail, check


# ---------------------------------------------------------------- missing checks, ranked


def _passthrough() -> dict[str, Any]:
    """A NetCDF passthrough run that passes every config check."""
    data = cil_base()
    del data["weights"]
    data["data"]["kind"] = "intensive"
    data["data"]["region_col"] = "region"
    return data


def _csv_ratio(data: dict[str, Any]) -> None:
    """Turn the base config into a CSV ratio without a denominator column."""
    data["data"].update(kind="ratio", format="csv")
    data["data"].pop("region_dim")
    data["tree"].pop("subtract_filename")


#: One row per missing check of the sign-off: name, change, label, key.
MISSING: list[tuple[str, Any, str, str]] = [
    (
        "1-ratio-without-denominator",
        lambda d: _csv_ratio(d),
        "data.denominator_col is set for a ratio",
        "data.denominator_col",
    ),
    (
        "1-denominator-with-extensive",
        lambda d: d["data"].update(denominator_col="pop") or d["tree"].pop("subtract_filename"),
        "data.denominator_col is set for a ratio",
        "data.denominator_col",
    ),
    (
        "2-time-in-sample",
        lambda d: d["stats"].update(time_reduction="pooled", sample_dims=["batch", "gcm", "year"]),
        "stats.time_col is not in stats.sample_dims",
        "stats.sample_dims",
    ),
    (
        "5-window-reversed",
        lambda d: d["stats"].update(windows=[[2039, 2020]]),
        "each window has lo ≤ hi",
        "stats.windows",
    ),
    (
        "5-window-label-twice",
        lambda d: d["stats"].update(windows=[[2020, 2039], [2020, 2039]]),
        "each window has lo ≤ hi",
        "stats.windows",
    ),
    (
        "8-level-named-like-a-column",
        lambda d: d["tree"].update(
            levels=["batch", "rcp", "model_weight"],
            expect={"batch": ["b0"], "rcp": ["rcp85"], "model_weight": ["g"]},
            exclude=[],
        ),
        "no tree level is named like an output column",
        "tree.levels",
    ),
    (
        "9-reduce-kind",
        lambda d: d.update(reduce={"kind": "dask"}),
        "reduce.kind is pandas",
        "reduce.kind",
    ),
    (
        "9-memory-zero",
        lambda d: d.update(reduce={"pandas": {"memory_gb": 0}}),
        "reduce.pandas.memory_gb is greater than 0",
        "reduce.pandas.memory_gb",
    ),
]


@pytest.mark.parametrize(
    ("change", "label", "key"), [r[1:] for r in MISSING], ids=[r[0] for r in MISSING]
)
def test_missing_check_fails(tmp_path: Path, change: Any, label: str, key: str) -> None:
    assert all(c.status == "ok" for c in read_cil(tmp_path, cil_base()).checks if c.label == label)
    data = cil_base()
    change(data)
    check = find(read_cil(tmp_path, data), label)
    assert check.status == "fail" and check.key == key, check
    assert "Raises" in (check.detail or "") or "pydantic" in (check.detail or "")


def test_ratio_with_denominator_passes(tmp_path: Path) -> None:
    data = cil_base()
    data["data"].update(kind="ratio", format="csv", denominator_col="pop")
    data["data"].pop("region_dim")
    data["tree"].pop("subtract_filename")
    check = find(read_cil(tmp_path, data), "data.denominator_col is set for a ratio")
    assert check.status == "ok"
    needs = read_cil(tmp_path, data).flow.spec.node("apply_ratio").needs
    assert needs == ["no subtract_filename", "denominator_col"]  # critic S6


@pytest.mark.parametrize(
    ("change", "label", "key"),
    [
        (
            {"stats": {"time_reduction": "pooled"}},
            "without [weights], time_reduction is window_mean",
            "stats.time_reduction",
        ),
        ({"data": {"region_col": None}}, "without [weights], NetCDF leaves", "data.region_col"),
        (
            {"data": {"denominator_col": "pop"}, "tree": {"subtract_filename": None}},
            "without [weights], no data.denominator_col",
            "data.denominator_col",
        ),
    ],
)
def test_4_passthrough_rules(
    tmp_path: Path, change: dict[str, dict[str, Any]], label: str, key: str
) -> None:
    assert find(read_cil(tmp_path, _passthrough()), label).status == "ok"
    data = _passthrough()
    for section, values in change.items():
        for name, value in values.items():
            if value is None:
                data[section].pop(name)
            else:
                data[section][name] = value
    check = find(read_cil(tmp_path, data), label)
    assert check.status == "fail" and check.key == key


@pytest.mark.parametrize(
    ("change", "label", "key"),
    [
        (
            {"levels": [1.5, 1.5]},
            "levels, impact spans and level bands",
            "stats.warming_levels.levels",
        ),
        (
            {"levels": [1.5, 1.7]},
            "levels, impact spans and level bands",
            "stats.warming_levels.levels",
        ),
        (
            {
                "periods": [
                    {"gmst_span": [2040, 2059], "impact_span": [2040, 2059]},
                    {"gmst_span": [2060, 2079], "impact_span": [2040, 2059]},
                ]
            },
            "levels, impact spans and level bands",
            "stats.warming_levels.periods",
        ),
        (
            {"reference_period": [2005, 1986]},
            "every span is [first, last] in whole years",
            "stats.warming_levels.reference_period",
        ),
        (
            {"periods": [{"gmst_span": [2040.5, 2059], "impact_span": [2040, 2059]}]},
            "every span is [first, last] in whole years",
            "stats.warming_levels.periods.0.gmst_span",
        ),
    ],
)
def test_3_6_warming_bands_and_spans(
    tmp_path: Path, change: dict[str, Any], label: str, key: str
) -> None:
    assert find(read_cil(tmp_path, warming_base()), label).status == "ok"
    data = warming_base()
    data["stats"]["warming_levels"].update(change)
    check = find(read_cil(tmp_path, data), label)
    assert check.status == "fail" and check.key == key, check


def test_synthetic_configs_pass_the_new_checks() -> None:
    from tests.unit.adapters.helpers import CIL, CIL_WL

    for path in (CIL, CIL_WL):
        result = read(path, adapter="cil_regionalization")
        assert [c.label for c in result.checks if c.status == "fail"] == []
