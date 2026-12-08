"""The cil_regionalization adapter at 70c4ab5: keys, gaps, stages, producers, split statistics.

Every config here is synthetic. Each claim about the library cites a file and a line of
70c4ab5.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest

from okasa.adapters import AdapterError, read
from okasa.adapters import cil_regionalization as adapter
from okasa.adapters.cil_regionalization import (
    COMMIT,
    FOLLOWS,
    OPS,
    OUTPUT_COLUMNS,
    quantile_label,
    smme_row,
)
from okasa.provenance import plan
from okasa.provenance.stamp import cell_methods, cf_comment
from okasa.spec.models import OpNode
from tests.unit.adapters.helpers import (
    ADAPTERS,
    CIL,
    CIL_WL,
    cil_base,
    declare_synthetic_root,
    find,
    read_cil,
    warming_base,
    write_cil,
)
from tests.unit.adapters.test_adapter_cil import _artifact

SHAPED = ADAPTERS / "cil_regionalization"
DECLARED = """\
# synthetic: the steps before the tool of the synthetic config. Not a real run.
stage: all
produced_by:
  tree:
    - title: 1st and 99th percentile clamp of rebased, per leaf
      source: declared
      by: impact-calculations, before the library
      note: The winsorized variant of the leaf trees. The axes of per leaf are not stated.
  hist:
    - title: 1st and 99th percentile clamp of histclim, with its own bounds
      source: declared
      by: impact-calculations, before the library
      note: Winsorized separately from the tree. The axes of per leaf are not stated.
"""


def _declared(tmp: Path) -> Path:
    """The synthetic fixture config with a call file that declares the steps before the tool."""
    declare_synthetic_root(tmp)
    config = tmp / "run.toml"
    config.write_text(CIL.read_text(encoding="utf-8"), encoding="utf-8")
    (tmp / "run.call.yaml").write_text(DECLARED, encoding="utf-8")
    return config


def _plan(path: Path, **kw: Any) -> Any:
    return plan(path, adapter="cil_regionalization", run_time="2026-11-30T00:00:00Z", **kw)


def _pooled() -> dict[str, Any]:
    data = cil_base()
    data["stats"]["time_reduction"] = "pooled"
    data["output"]["write_leaves"] = True
    data["reduce"] = {"pandas": {"memory_gb": 4}}
    return data


def _call(tmp: Path, text: str) -> Path:
    config = write_cil(tmp, cil_base())
    (tmp / "run.call.yaml").write_text("# synthetic\n" + text, encoding="utf-8")
    return config


def _gaps(result: Any) -> list[dict[str, Any]]:
    return list(result.flow.spec.meta["plan"]["gaps"])


# ---------------------------------------------------------------- 7a.2 the pin


def test_the_adapter_follows_70c4ab5() -> None:
    assert FOLLOWS == "cil_regionalization@70c4ab5"
    assert COMMIT == "70c4ab5577878ffe2df7a7d3d191c8a35e5e8503"
    source = Path(adapter.__file__).read_text(encoding="utf-8")
    assert "c700662" not in source and "C@c" not in source
    # no citation of the older commit, and no fact marked as found on a branch
    assert "4f80503" not in source and "ad9462c" not in source and "branch only" not in source


def test_the_fixture_configs_name_70c4ab5() -> None:
    for path in SHAPED.glob("config.*.toml"):
        first = path.read_text(encoding="utf-8").splitlines()[0]
        assert first.startswith("# synthetic") and "c700662" not in first, path.name
        assert "4f80503" not in first and "ad9462c" not in first, path.name
        assert COMMIT in "".join(path.read_text(encoding="utf-8").splitlines()[:2]), path.name


@pytest.mark.parametrize("name", OUTPUT_COLUMNS)
def test_a_level_may_not_take_one_of_the_11_reserved_names(tmp_path: Path, name: str) -> None:
    data = cil_base()
    data["tree"]["levels"] = ["batch", "rcp", name]
    data["tree"]["expect"] = {"batch": ["b0"], "rcp": ["r"], name: ["x"]}
    del data["tree"]["exclude"]
    data["stats"]["sample_dims"] = ["batch"]
    del data["stats"]["model_weights"], data["stats"]["model_weight_level"]
    if name in {"window", "statistic", "warming_level"}:  # the plan itself names these dimensions
        with pytest.raises(AdapterError):
            read_cil(tmp_path, data)
        return
    check = find(read_cil(tmp_path, data), "no tree level is named like an output column")
    assert check.status == "fail" and name in (check.detail or "")
    assert "montecarlo.py:2772-2795" in (check.detail or "")


def test_there_are_eleven_reserved_names_and_the_id_fields_come_with_the_manifest(
    tmp_path: Path,
) -> None:
    assert len(OUTPUT_COLUMNS) == 11 and "plain_median" in OUTPUT_COLUMNS
    data = cil_base()
    _artifact(tmp_path, data, id_fields=["gcm"])
    label = "no tree level is named like an output column"
    check = find(read_cil(tmp_path, data, inspect=True), label)
    assert check.status == "fail" and "gcm" in (check.detail or "")
    assert find(read_cil(tmp_path, cil_base()), label).status == "ok"


def test_the_subtract_note_says_a_missing_row_raises(tmp_path: Path) -> None:
    notes = " ".join(read_cil(tmp_path, cil_base()).flow.spec.node("subtract").notes)
    assert "montecarlo.py:3050-3071" in notes and "statistics_input.py" in notes


# ---------------------------------------------------------------- 7a.2 keys and checks


def test_model_weight_names_is_a_known_free_key_table(tmp_path: Path) -> None:
    data = cil_base()
    data["stats"]["model_weight_names"] = {"gcm-a": "ACCESS", "gcm-b": "row"}
    result = read_cil(tmp_path, data)
    assert find(result, "every key is a key").status == "ok"
    assert find(result, "stats.model_weight_names declares one row").status == "ok"
    assert not [g for g in _gaps(result) if g["kind"] == "unknown-key"]


@pytest.mark.parametrize(
    ("names", "drop_weights", "detail"),
    [
        ({"a": ""}, False, "leaves one name empty"),
        ({"a": "row", "b": "row"}, False, "the row row is declared for a, b"),
        ({"a": "row"}, True, "names none"),
    ],
)
def test_model_weight_names_rules(
    tmp_path: Path, names: dict[str, str], drop_weights: bool, detail: str
) -> None:
    data = cil_base()
    data["stats"]["model_weight_names"] = names
    if drop_weights:
        del data["stats"]["model_weights"], data["stats"]["model_weight_level"]
    check = find(read_cil(tmp_path, data), "stats.model_weight_names declares one row")
    assert check.status == "fail" and detail in (check.detail or "")
    assert "montecarlo.py:546-570" in (check.detail or "")


def test_the_smme_match_is_exact_letter_for_letter() -> None:
    assert smme_row("surrogate_GCM-A") == "surrogate_GCM-A"
    assert smme_row("GCM-A") != smme_row("gcm-a") and smme_row("gcm-a*") == "gcm-a*"
    assert smme_row("m", {"m": "row"}) == "row" and smme_row("n", {"m": "row"}) == "n"


def test_the_label_rule_is_the_librarys_and_0_07_gives_q7() -> None:
    assert quantile_label(0.07) == "q7" and quantile_label(0.05) == "q05"
    assert quantile_label(0.025) == "q2.5" and quantile_label(0.5) == "q50"
    assert [quantile_label(q) for q in (0.01, 0.29, 0.57)] == ["q01", "q29", "q57"]


def test_targets_per_block_is_a_key_and_a_budget(tmp_path: Path) -> None:
    data = _pooled()
    data["reduce"] = {"pandas": {"targets_per_block": 64}}
    result = read_cil(tmp_path, data)
    assert find(result, "every key is a key").status == "ok"
    assert find(result, "reduce.pandas.targets_per_block is a whole number").status == "ok"
    budget = find(result, "statistics from leaf files have a memory budget")
    assert budget.status == "ok" and budget.key == "reduce.pandas.targets_per_block"


@pytest.mark.parametrize("value", [0, -3, 1.5, True])
def test_targets_per_block_is_a_whole_number_of_at_least_one(tmp_path: Path, value: Any) -> None:
    data = _pooled()
    data["reduce"] = {"pandas": {"targets_per_block": value}}
    check = find(read_cil(tmp_path, data), "reduce.pandas.targets_per_block is a whole number")
    assert check.status == "fail" and "reduce/base.py:50" in (check.detail or "")


def test_both_budgets_fail_and_neither_fails_where_blocks_are_used(tmp_path: Path) -> None:
    data = _pooled()
    data["reduce"] = {"pandas": {"memory_gb": 4, "targets_per_block": 8}}
    both = find(read_cil(tmp_path, data), "reduce.pandas takes memory_gb or targets_per_block")
    assert both.status == "fail" and "reduce/base.py:53-61" in (both.detail or "")
    data["reduce"] = {}
    neither = find(read_cil(tmp_path, data), "statistics from leaf files have a memory budget")
    assert neither.status == "fail"
    # window_mean in stage all needs no budget
    ok = find(read_cil(tmp_path, cil_base()), "statistics from leaf files have a memory budget")
    assert ok.status == "ok"


def test_stage_reduce_needs_a_budget_for_any_time_reduction(tmp_path: Path) -> None:
    config = _call(tmp_path, "stage: reduce\n")
    result = read(config, adapter="cil_regionalization")
    assert find(result, "statistics from leaf files have a memory budget").status == "fail"


# ---------------------------------------------------------------- 7a.3 completeness


def test_an_unknown_key_is_a_gap_beside_the_failed_check(tmp_path: Path) -> None:
    data = cil_base()
    data["stats"]["mystery"] = 3
    result = read_cil(tmp_path, data)
    assert find(result, "every key is a key").status == "fail"
    (gap,) = [g for g in _gaps(result) if g["kind"] == "unknown-key"]
    assert gap["key"] == "stats.mystery" and "config.py:65-69" in gap["cite"]
    document = _plan(write_cil(tmp_path, data))
    assert document.complete is False and "stats.mystery" in {g.key for g in document.gaps}


def test_a_join_is_a_not_modelled_gap_on_the_apply_step(tmp_path: Path) -> None:
    data = cil_base()
    data["join"] = [{"name": "area", "path": "a.parquet", "format": "parquet"}]
    result = read_cil(tmp_path, data)
    (gap,) = [g for g in _gaps(result) if g.get("key") == "join"]
    assert gap["kind"] == "not-modelled" and gap["step"] == "apply"
    assert "70c4ab5" in gap["cite"] and "3149-3154" in gap["cite"] and "708-709" in gap["cite"]
    assert "ad9462c" not in gap["cite"] and "branch" not in gap["text"]
    assert "on library main" in gap["text"] and "draws neither" in gap["text"]
    assert not [g for g in _gaps(result) if g["kind"] == "unknown-key"]
    assert find(result, "every key is a key").status == "ok"  # [[join]] is a key of main
    apply = result.flow.spec.node("apply")
    assert isinstance(apply, OpNode) and apply.commutes == "unknown" and not apply.conditions
    document = _plan(write_cil(tmp_path, data))
    assert document.step("apply").commutes == "unknown" and document.complete is False


def test_a_step_is_a_not_modelled_gap_on_the_apply_step(tmp_path: Path) -> None:
    data = cil_base()
    data["step"] = [{"op": "multiply", "at": "source", "constant": 2.0}]
    result = read_cil(tmp_path, data)
    (gap,) = [g for g in _gaps(result) if g.get("key") == "step"]
    assert gap["kind"] == "not-modelled" and gap["step"] == "apply"
    assert "3155-3164" in gap["cite"] and "708-709" in gap["cite"]
    assert find(result, "every key is a key").status == "ok"
    assert result.flow.spec.node("apply").commutes == "unknown"  # type: ignore[union-attr]


def test_factor_cols_is_refused_by_the_library_with_a_pointer_to_the_step(
    tmp_path: Path,
) -> None:
    data = cil_base()
    data["data"]["factor_cols"] = ["area"]
    result = read_cil(tmp_path, data)
    check = find(result, "data.factor_cols is not set")
    assert check.status == "fail" and check.key == "data.factor_cols"
    assert '[[step]] op = "multiply"' in (check.detail or "")
    assert "montecarlo.py:275-285" in (check.detail or "")
    assert not [g for g in _gaps(result) if g.get("key") == "data.factor_cols"]
    assert find(result, "every key is a key").status == "ok"  # it is refused by name, not unknown
    assert not [c for c in read_cil(tmp_path, cil_base()).checks if "factor_cols" in c.label]


def test_a_combine_config_is_refused_by_name(tmp_path: Path) -> None:
    data = {
        "combine": {"op": "add", "members": ["a", "b"]},
        "stats": {"sample_dims": ["batch"], "time_col": "year"},
        "output": {"dir": "out"},
    }
    with pytest.raises(AdapterError, match=r"combine config of 'cilreg pipeline'") as error:
        read_cil(tmp_path, data)
    assert "combine.py:757-760" in str(error.value) and "montecarlo.py:3368-3372" in str(
        error.value
    )


def test_a_join_config_has_an_incomplete_block_in_the_svg(tmp_path: Path) -> None:
    data = cil_base()
    data["join"] = [{"name": "area", "path": "a.parquet", "format": "parquet"}]
    svg = read_cil(tmp_path, data).flow.to_svg()
    assert "INCOMPLETE" in svg and "not linear: after" not in svg


def test_warming_levels_are_not_modelled_and_state_no_order(tmp_path: Path) -> None:
    result = read_cil(tmp_path, warming_base())
    gaps = {g["step"]: g for g in _gaps(result) if g["kind"] == "not-modelled"}
    assert set(gaps) == {"warming", "quantiles"} or set(gaps) == {"warming", "mean"}
    assert "1151, 2459-2477" in gaps["warming"]["cite"] and "2270-2283" in gaps["warming"]["cite"]
    spec = result.flow.spec
    assert spec.node("warming").transform.unknown  # type: ignore[union-attr]
    for step in ("mean", "quantiles"):
        node = spec.node(step)
        assert isinstance(node, OpNode) and node.transform.unknown and node.commutes == "unknown"
    notes = " ".join(spec.node("warming").notes)
    assert "before pass 1" in notes and "mc" not in notes.split("(")[0]
    assert result.flow.model().issues == ()
    assert not _plan(write_cil(tmp_path, warming_base())).complete


def test_without_a_call_file_the_tree_has_an_upstream_gap(tmp_path: Path) -> None:
    result = read_cil(tmp_path, cil_base())
    upstream = [(g["step"], g["text"]) for g in _gaps(result) if g["kind"] == "upstream"]
    assert [s for s, _ in upstream] == ["tree", "hist"]
    assert all("steps this plan does not show" in t for _, t in upstream)


# ---------------------------------------------------------------- 7a.3 and 7a.6 the call file


def test_the_default_stage_is_all_and_the_subtitle_says_so(tmp_path: Path) -> None:
    result = read_cil(tmp_path, cil_base())
    assert "drawn for stage all" in (result.flow.spec.subtitle or "")
    assert result.flow.spec.meta["plan"]["stage"] == "all" and result.call is None


def test_a_call_file_with_a_bad_stage_or_key_is_refused(tmp_path: Path) -> None:
    config = _call(tmp_path, "stage: both\n")
    with pytest.raises(AdapterError, match="not one of all, aggregate, reduce"):
        read(config, adapter="cil_regionalization")
    config = _call(tmp_path, "stage: all\nflavour: 1\n")
    with pytest.raises(AdapterError, match="flavour"):
        read(config, adapter="cil_regionalization")


def test_stage_aggregate_takes_no_statistics_and_the_output_is_the_leaves(tmp_path: Path) -> None:
    config = _call(tmp_path, "stage: aggregate\n")
    result = read(config, adapter="cil_regionalization")
    ids = [n.id for n in result.flow.spec.nodes]
    assert not {"mean", "quantiles", "statistics", "weight_share", "out", "smme"} & set(ids)
    assert "leaves" in ids and result.call is not None
    assert "drawn for stage aggregate" in (result.flow.spec.subtitle or "")
    leaves = result.flow.spec.node("leaves")
    assert any("montecarlo.py:1343-1350" in n for n in leaves.notes)
    assert result.flow.model().issues == ()
    check = find(result, "the config allows stage aggregate")
    assert check.status == "fail" and "write_leaves" in (check.detail or "")


def test_stage_reduce_draws_the_leaf_files_as_the_input(tmp_path: Path) -> None:
    data = cil_base()
    data["output"]["write_leaves"] = True
    config = write_cil(tmp_path, data)
    (tmp_path / "run.call.yaml").write_text("stage: reduce\n", encoding="utf-8")
    result = read(config, adapter="cil_regionalization")
    ids = [n.id for n in result.flow.spec.nodes]
    assert not {"tree", "hist", "subtract", "diff", "wts", "apply"} & set(ids)
    leaves = result.flow.spec.node("leaves")
    assert leaves.produced_by and leaves.produced_by[0].source == "declared"
    assert all(p.by == "cilreg pipeline --stage aggregate" for p in leaves.produced_by)
    notes = " ".join(leaves.notes)
    assert "montecarlo.py:35-37" in notes and "montecarlo.py:2340-2347" in notes
    assert result.flow.model().issues == ()
    document = _plan(config)
    assert [s.id for s in document.steps][:2] == ["leaves", "smme"]
    assert document.step("leaves").produced_by and document.complete is False  # upstream
    assert find(result, "the config allows stage reduce").status == "ok"


def test_a_call_file_declares_the_producers_and_removes_the_gap(tmp_path: Path) -> None:
    config = _declared(tmp_path)
    result = read(config, adapter="cil_regionalization")
    assert result.call is not None and result.call.path.endswith(".call.yaml")
    assert not [g for g in _gaps(result) if g["kind"] == "upstream"]
    assert result.flow.spec.meta["plan"]["complete"] is True
    spec = result.flow.spec
    for node, step in (("tree", "pre_tree_1"), ("hist", "pre_hist_1")):
        made = spec.node(node)
        assert made.produced_by and made.produced_by[0].by == (
            "impact-calculations, before the library"
        )
        pre = spec.node(step)
        assert isinstance(pre, OpNode) and pre.commutes == "no" and pre.concept == "transform"
        assert pre.group_title == "Before the tool"
    assert "not stated" in " ".join(spec.node("tree").produced_by[0].note.split(". ")[-1:])
    assert result.flow.model().issues == ()
    document = _plan(config)
    assert document.complete is True and document.gaps == []
    numbers = [(s.number, s.id) for s in document.steps]
    assert numbers[:4] == [
        ("1.1", "tree_in"),
        ("1.2", "hist_in"),
        ("1.3", "pre_tree_1"),
        ("1.4", "pre_hist_1"),
    ]
    assert document.groups[0].title == "BEFORE THE TOOL"


def test_a_producer_with_source_unknown_keeps_the_gap(tmp_path: Path) -> None:
    config = _call(
        tmp_path,
        "produced_by:\n  tree:\n    - title: a step nobody described\n      source: unknown\n"
        "  hist:\n    - title: clamp of histclim\n      source: declared\n",
    )
    result = read(config, adapter="cil_regionalization")
    upstream = [g for g in _gaps(result) if g["kind"] == "upstream"]
    assert [g["step"] for g in upstream] == ["pre_tree_1"]
    assert "not described" in upstream[0]["text"]
    assert result.flow.spec.node("pre_tree_1").commutes == "unknown"  # type: ignore[union-attr]
    assert result.flow.spec.node("pre_hist_1").commutes == "no"  # type: ignore[union-attr]


# ---------------------------------------------------------------- 7a.4 passes


def test_pooled_runs_in_pass_2_by_blocks_from_the_leaf_files(tmp_path: Path) -> None:
    result = read_cil(tmp_path, _pooled())
    groups = {g.id: g for g in result.flow.spec.groups}
    assert groups["apply_stage"].label == "Pass 1 · per leaf, in workers"
    assert groups["pass2"].label == "Pass 2 · per block of targets, from the leaf files"
    assert {"pooled", "means", "mean", "quantiles"} <= set(groups["pass2"].members)
    assert "pooled" not in groups["apply_stage"].members
    assert "window_mean" not in [n.id for n in result.flow.spec.nodes]
    assert any("montecarlo.py:1144, 1351-1362" in n for n in result.flow.spec.node("pooled").notes)
    pooled = _plan(write_cil(tmp_path, _pooled()))
    assert pooled.step("pooled").group == pooled.step("quantiles").group == 3
    assert pooled.step("apply").group == 2
    assert pooled.complete is False and not [g for g in pooled.gaps if g.kind == "not-modelled"]


def test_window_mean_runs_in_pass_1_in_the_worker(tmp_path: Path) -> None:
    result = read_cil(tmp_path, cil_base())
    groups = {g.id: g for g in result.flow.spec.groups}
    assert "window_mean" in groups["apply_stage"].members and "pass2" not in groups
    assert groups["summarize"].label == "Per run · pooled statistics, in the parent"
    notes = " ".join(result.flow.spec.node("window_mean").notes)
    assert "montecarlo.py:3263-3274" in notes and "montecarlo.py:3083-3084" in notes


def test_per_year_is_in_pass_2_and_keeps_the_year(tmp_path: Path) -> None:
    data = cil_base()
    data["stats"].update(time_reduction="per_year", years=[2020, 2099])
    del data["stats"]["windows"]
    data["output"]["write_leaves"] = True
    data["reduce"] = {"pandas": {"memory_gb": 4}}
    result = read_cil(tmp_path, data)
    groups = {g.id: g for g in result.flow.spec.groups}
    assert "per_year" in groups["pass2"].members
    assert result.flow.model().issues == ()


def test_regroup_is_a_note_on_the_reduced_file_and_no_gap(tmp_path: Path) -> None:
    data = cil_base()
    data["output"]["write_reduced"] = True
    result = read_cil(tmp_path, data)
    notes = " ".join(result.flow.spec.node("out").notes)
    assert "regroup.py:45-172" in notes and "docs/guide/arithmetic.md:8-18" in notes
    assert "groups targets before the statistics, in another run" in notes
    assert not [g for g in _gaps(result) if "regroup" in g["text"]]


# ---------------------------------------------------------------- 7a.7 outputs and refusals


def test_the_output_lists_its_columns_with_citations(tmp_path: Path) -> None:
    result = read_cil(tmp_path, cil_base())
    text = " ".join(result.flow.spec.node("out").notes)
    for word in ("plain_median", "weight_share", "671-683", "1146-1169"):
        assert word in text
    assert "stats.py:1069-1073" in text and "q05, q50, q95" in text


def test_the_share_is_a_column_that_travels_with_the_rows_and_there_is_no_coverage_array(
    tmp_path: Path,
) -> None:
    """G1, G2: no separate array and no step on the leaves. The rows carry the share."""
    result = read_cil(tmp_path, cil_base())
    spec = result.flow.spec
    assert "coverage" not in [n.id for n in spec.nodes]
    assert not [e for e in spec.edges if "coverage" in (e.source, e.target)]
    for node in ("leaves", "means", "out"):
        assert "weight_share" in spec.node(node).variables, node  # type: ignore[union-attr]
    leaves = " ".join(spec.node("leaves").notes)
    assert "apply.py:699-704" in leaves and "leaf file" not in leaves.replace("leaf files", "")
    written = cil_base()
    written["output"]["write_leaves"] = True
    (tmp_path / "w").mkdir()
    kept = " ".join(read_cil(tmp_path / "w", written).flow.spec.node("leaves").notes)
    assert "so does the leaf file (apply.py:699-704, montecarlo.py:3204-3206)" in kept
    assert "dropped from the leaf frame" not in " ".join(
        " ".join(n.notes) for n in spec.nodes if hasattr(n, "notes")
    )
    apply = " ".join(spec.node("apply").notes)
    assert "weight_share on the same rows as the value" in apply and "apply.py:699-704" in apply
    window = " ".join(spec.node("window_mean").notes)
    assert "smallest value over the years of the window that have a value" in window
    assert "stats.py:1183-1197" in window


def test_weight_share_reads_the_window_means_after_the_stack(tmp_path: Path) -> None:
    """G1: one step after stack, over the sample dimensions only, broadcast over statistic only."""
    result = read_cil(tmp_path, cil_base())
    document = _plan(write_cil(tmp_path, cil_base()))
    share = document.step("weight_share")
    assert share.commutes == "unknown" and share.inputs == ["means"]
    assert share.note is None
    assert [o.name for o in share.outputs] == ["share"]
    # the target, the kept levels and the window: no statistic, no sample dimension, no year
    assert [d.name for d in share.outputs[0].dims] == ["target", "rcp", "window"]
    reduced = [t.dim for t in share.transform if t.kind == "reduce"]
    assert set(reduced) == {"batch", "gcm"}
    spec = result.flow.spec
    notes = " ".join(spec.node("weight_share").notes)
    for cite in ("stats.py:1113-1122, 1146-1169", "stats.py:1461-1467", "stats.py:1497-1513"):
        assert cite in notes, cite
    assert "same share" not in notes  # the attach step says it
    formula = " ".join(share.formula_tex)
    # the members are indexed by the letters of the removed columns, batch and gcm
    assert "\\min_{(b,g)" in formula and "\\omega_{g} > 0" in formula and "\\sigma" in formula
    assert "\\omega_m" not in formula
    attach = document.step("attach_share")
    assert attach.inputs == ["statistics", "share"] and attach.operands == ["share"]
    assert [o.name for o in attach.outputs] == ["out"]
    laid = {t.dim for t in attach.transform if t.kind == "broadcast"}
    assert laid == {"statistic"}
    ids = [s.id for s in document.steps]
    assert ids.index("stack") < ids.index("weight_share") < ids.index("attach_share")
    edges = {(e.source, e.target) for e in spec.edges}
    assert ("means", "weight_share") in edges and ("statistics", "weight_share") not in edges
    assert ("stack", "weight_share") in {
        (e.source, e.target) for e in spec.edges if e.kind == "control"
    }


@pytest.mark.parametrize(
    ("reduction", "dims", "reduced"),
    [
        ("window_mean", ["target", "rcp", "window"], {"batch", "gcm"}),
        ("per_year", ["target", "rcp", "year"], {"batch", "gcm"}),
        ("pooled", ["target", "rcp", "window"], {"batch", "gcm", "year"}),
    ],
)
def test_weight_share_reduces_the_sample_dimensions_only_and_keeps_the_identity(
    tmp_path: Path, reduction: str, dims: list[str], reduced: set[str]
) -> None:
    """Pooled and per_year read the year rows. The identity keeps the window or the year."""
    data = cil_base()
    data["stats"]["time_reduction"] = reduction
    if reduction != "window_mean":
        data["output"]["write_leaves"] = True
        data["reduce"] = {"pandas": {"memory_gb": 4}}
    if reduction == "per_year":
        data["stats"].pop("windows")
        data["stats"]["years"] = [2020, 2030]
    share = _plan(write_cil(tmp_path, data)).step("weight_share")
    assert {t.dim for t in share.transform if t.kind == "reduce"} == reduced, reduction
    assert [d.name for d in share.outputs[0].dims] == dims, reduction
    notes = " ".join(read_cil(tmp_path, data).flow.spec.node("weight_share").notes)
    years = "the window means" if reduction == "window_mean" else "the year rows"
    assert f"Reads the share that {years} carry" in notes, reduction
    assert "Per block of targets, in the workers (pandas_blocks.py:1133-1149)" in notes or (
        reduction == "window_mean"
    )


def test_weight_share_runs_per_block_in_the_workers_not_in_the_parent(tmp_path: Path) -> None:
    """G3: by blocks the share is set in pass 2, and only the file is written in the parent."""
    result = read_cil(tmp_path, _pooled())
    groups = {g.id: g for g in result.flow.spec.groups}
    assert {"weight_share", "share", "attach_share"} <= set(groups["pass2"].members)
    assert groups["summarize"].members == ["out"]
    assert groups["summarize"].label == "Per run · in the parent"
    (tmp_path / "x").mkdir()
    other = {g.id: g for g in read_cil(tmp_path / "x", cil_base()).flow.spec.groups}
    assert {"weight_share", "attach_share"} <= set(other["summarize"].members)


def test_stage_reduce_reads_the_share_from_the_rows_of_the_leaf_files(tmp_path: Path) -> None:
    """G2: not from the leaves manifest, which lists the targets that a leaf left out."""
    data = cil_base()
    data["output"]["write_leaves"] = True
    config = write_cil(tmp_path, data)
    (tmp_path / "run.call.yaml").write_text("stage: reduce\n", encoding="utf-8")
    result = read(config, adapter="cil_regionalization")
    spec = result.flow.spec
    assert "coverage" not in [n.id for n in spec.nodes]
    notes = " ".join(spec.node("leaves").notes)
    assert "rows of the leaf files" in notes and "montecarlo.py:3204-3206" in notes
    assert "read from the leaves manifest" not in notes
    assert "weight_share" in spec.node("leaves").variables  # type: ignore[union-attr]
    share = _plan(config).step("weight_share")
    assert {t.dim for t in share.transform if t.kind == "reduce"} == {"batch", "gcm"}


def test_a_passthrough_run_has_no_share_at_all(tmp_path: Path) -> None:
    data = cil_base()
    del data["weights"]
    data["data"]["kind"] = "intensive"
    spec = read_cil(tmp_path, data).flow.spec
    ids = [n.id for n in spec.nodes]
    assert not {"weight_share", "attach_share", "share", "coverage"} & set(ids)
    assert not any(
        getattr(n, "variables", None) and "weight_share" in n.variables for n in spec.nodes
    )


def test_the_two_refusals_are_notes_and_checks(tmp_path: Path) -> None:
    data = cil_base()
    data["stats"]["quantile_method"] = "lower_step"
    del data["stats"]["model_weights"], data["stats"]["model_weight_level"]
    result = read_cil(tmp_path, data)
    refused = find(result, "statistics handed back as input are refused")
    assert refused.status == "ok" and "statistics_input.py:27-63" in (refused.detail or "")
    assert "montecarlo.py:2961-2974" in (refused.detail or "")
    crossing = find(result, "quantiles that cross are refused")
    assert crossing.status == "ok" and "stats.py:916-978" in (crossing.detail or "")
    assert "1506-1513" in (crossing.detail or "") and "stats.py:928-938" in (crossing.detail or "")
    notes = " ".join(result.flow.spec.node("quantiles").notes)
    assert "plain_median" in notes and "not a condition of commutation" in notes
    assert "stats.py:916-978" not in notes  # the check runs after the stack (stats.py:1506)
    stacked = " ".join(result.flow.spec.node("stack").notes)
    assert "stats.py:916-978" in stacked and "stats.py:928-938" in stacked
    other = read_cil(tmp_path, cil_base())
    assert "stats.py:928-938" not in find(other, "quantiles that cross").detail  # type: ignore[operator]


# ---------------------------------------------------------------- 7a.8 meanings


def test_dimension_meanings_are_plain(tmp_path: Path) -> None:
    result = read(CIL, adapter="cil_regionalization")
    dims = result.flow.spec.dimensions
    assert dims["batch"].label == "batch of Monte Carlo draws" and dims["gcm"].label == (
        "climate model"
    )
    assert dims["rcp"].label == "emissions scenario (RCP)" and dims["iam"].label == "economic model"
    assert dims["ssp"].label == "socioeconomic scenario (SSP)" and dims["year"].label == "year"
    assert dims["window"].label == "time window" and dims["statistic"].label.startswith("statistic")
    assert any("okasa's reading" in n and "iam" in n for n in result.flow.spec.notes)
    data = cil_base()
    data["tree"]["levels"] = ["batch", "rcp", "crop"]
    data["tree"]["expect"] = {"batch": ["b"], "rcp": ["r"], "crop": ["c"]}
    del data["tree"]["exclude"]
    data["stats"]["sample_dims"] = ["batch"]
    del data["stats"]["model_weights"], data["stats"]["model_weight_level"]
    other = read_cil(tmp_path, data).flow.spec.dimensions
    assert other["crop"].label == "tree level crop"


def test_the_methods_paragraph_of_the_config_reads_as_prose() -> None:
    from okasa.provenance.methods import methods_paragraph

    text = methods_paragraph(_plan(CIL))
    for words in (
        "batch of Monte Carlo draws",
        "climate model",
        "emissions scenario",
        "economic model",
        "socioeconomic scenario",
        "across the batches of Monte Carlo draws and the climate models, weighted by ω",
        "the quantiles 0.05, 0.17, 0.5, 0.83 and 0.95",
    ):
        assert words in text, words
    assert "mean takes order" not in text and "tree level" not in text
    assert "only if the inputs they sum have values in the same cells" in text
    assert "hierid" not in text and "gcm" not in text.replace("gcm-", "")


# ---------------------------------------------------------------- 8.1 and 8.2 split and commute


def test_the_op_table_declares_every_step() -> None:
    assert OPS["subtract"].commutes == "when" and OPS["subtract"].conditions == ("same-missing",)
    # a sum that skips NaN with min_count=1 (apply.py:684, 690, 696)
    assert (OPS["apply_weights:extensive"].commutes, OPS["apply_weights:extensive"].conditions) == (
        "when",
        ("same-missing",),
    )
    assert (OPS["apply_weights:intensive"].commutes, OPS["apply_weights:intensive"].conditions) == (
        "when",
        ("same-missing",),
    )
    assert OPS["apply_weights:ratio"].commutes == "no"
    assert OPS["window_mean"].commutes == "when" and OPS["window_mean"].conditions == (
        "same-missing",
    )
    assert OPS["label_years"].commutes == OPS["keep_years"].commutes == "yes"
    assert OPS["mean"].conditions == ("same-missing", "same-members")
    assert OPS["quantiles"].commutes == "no" and OPS["weight_share"].commutes == "unknown"
    assert all(o.cite for o in OPS.values())


def test_mean_and_quantiles_are_siblings_on_one_input(tmp_path: Path) -> None:
    result = read_cil(tmp_path, cil_base())
    spec = result.flow.spec
    ids = [n.id for n in spec.nodes]
    assert "stats" not in ids and "mean" in ids and "quantiles" in ids
    mean, quantiles = spec.node("mean"), spec.node("quantiles")
    assert isinstance(mean, OpNode) and isinstance(quantiles, OpNode)
    assert (mean.concept, mean.commutes, mean.conditions) == (
        "mean",
        "when",
        ["same-missing", "same-members"],
    )
    assert (quantiles.concept, quantiles.commutes) == ("quantiles", "no")
    edges = {(e.source, e.target) for e in spec.edges}
    # two steps never write one array: dimflow reads that as alternatives (scene/dimflow.py)
    assert {("means", "mean"), ("means", "quantiles"), ("mean", "stat_mean")} <= edges
    assert {("quantiles", "stat_quantiles"), ("stat_mean", "stack")} <= edges
    assert {("stat_quantiles", "stack"), ("stack", "statistics"), ("smme", "mean")} <= edges
    stack = spec.node("stack")
    assert isinstance(stack, OpNode) and stack.commutes == "yes"
    assert "stats.py:1497" in " ".join(stack.notes)
    assert result.flow.model().issues == ()
    assert any("plain_median" in n or "q50" in n for n in quantiles.notes) is False  # inverted_cdf


def test_the_statistics_follow_include_mean_and_the_quantiles(tmp_path: Path) -> None:
    data = cil_base()
    data["stats"]["include_mean"] = False
    ids = [n.id for n in read_cil(tmp_path, data).flow.spec.nodes]
    assert "quantiles" in ids and "mean" not in ids
    data = cil_base()
    data["stats"]["quantiles"] = []
    ids = [n.id for n in read_cil(tmp_path, data).flow.spec.nodes]
    assert "mean" in ids and "quantiles" not in ids


def test_each_kind_states_its_commutation(tmp_path: Path) -> None:
    for kind, expected in (("extensive", "when"), ("intensive", "when")):
        data = cil_base()
        data["data"]["kind"] = kind
        document = _plan(write_cil(tmp_path, data))
        member = {"extensive": "apply", "intensive": "apply_intensive"}[kind]
        step = document.step(member)
        assert step.commutes == expected
        assert step.conditions == ["same-missing"]
    assert _plan(write_cil(tmp_path, cil_base())).step("window_mean").conditions == ["same-missing"]
    ratio = cil_base()
    ratio["data"].update(kind="ratio", denominator_col="people")
    del ratio["tree"]["subtract_filename"]
    document = _plan(write_cil(tmp_path, ratio))
    assert document.step("apply_ratio").commutes == "no"
    assert "ratio of two sums" in " ".join(
        read_cil(tmp_path, ratio).flow.spec.node("apply_ratio").notes
    )


def test_cell_methods_reads_the_kind_and_never_calls_a_conditional_sum_a_mean(
    tmp_path: Path,
) -> None:
    extensive = _plan(write_cil(tmp_path, cil_base()))
    assert cell_methods(extensive).startswith("hierid: sum (comment: step")
    assert "batch: gcm: mean (comment: step" in cell_methods(extensive)  # the mean step
    intensive = cil_base()
    intensive["data"]["kind"] = "intensive"
    methods = cell_methods(_plan(write_cil(tmp_path, intensive)))
    assert methods.startswith("hierid: mean (comment: step")
    ratio = cil_base()
    ratio["data"].update(kind="ratio", denominator_col="people")
    del ratio["tree"]["subtract_filename"]
    document = _plan(write_cil(tmp_path, ratio))
    assert "hierid" not in cell_methods(document)
    left = cf_comment(document)
    assert "cell_methods leaves out steps with no CF method" in left
    assert document.step("apply_ratio").number in left


def test_no_plan_and_no_figure_says_not_linear_after(tmp_path: Path) -> None:
    for path in (CIL, CIL_WL):
        text = _plan(path).to_json()
        assert "not linear: after" not in text
        assert "not linear: after" not in read(path, adapter="cil_regionalization").flow.to_svg()
    for name in ("plan.inspect.synthetic.json", "plan.run.synthetic.json"):
        assert "not linear: after" not in (SHAPED / name).read_text(encoding="utf-8")


# ---------------------------------------------------------------- the fixture configs


def test_the_fixture_config_plans_and_shows_the_run_order() -> None:
    document = _plan(CIL)
    ops = [s.id for s in document.steps if s.op != "load"]
    cell = [i for i, s in enumerate(ops) if s in ("subtract", "apply", "apply_intensive")]
    order = [ops.index(x) for x in ("window_mean", "mean", "quantiles", "stack", "attach_share")]
    assert cell and max(cell) < order[0] < order[1] < order[2] < order[3] < order[4]
    # a control edge orders the share after the stack, as the run takes it
    assert ops.index("stack") < ops.index("weight_share") < ops.index("attach_share")
    text = document.text()
    steps = re.findall(r"^\s+\d\.\d\s+(\w+)\s", text, flags=re.M)
    kinds = [k for k in steps if k != "load"]
    assert kinds.index("resample") > kinds.index("contract")
    assert kinds[-5:] == ["reduce", "statistic", "join", "statistic", "join"]


def test_the_text_view_in_concept_mode_with_declared_producers(tmp_path: Path) -> None:
    text = _plan(_declared(tmp_path)).text()
    head = text.splitlines()[0]
    assert head.endswith("concept · complete") or "· complete" in head
    assert "BEFORE THE TOOL" in text and "3.2  contract" in text
    assert "GAPS" not in text


# ---------------------------------------------------------------- the methods sign-off


def test_the_cell_method_of_a_contraction_is_read_from_the_declared_kind(tmp_path: Path) -> None:
    """Defect 5: needs_normalization decides, never a "/" in the formula."""
    document = _plan(write_cil(tmp_path, cil_base()))
    step = document.step("apply")
    assert step.note is not None and step.note.startswith("per-source")
    slashed = step.model_copy(update={"formula_tex": ["Y = a / b"], "formula": "Y = a / b"})
    steps = [slashed if s.id == "apply" else s for s in document.steps]
    assert cell_methods(document.model_copy(update={"steps": steps})).startswith("hierid: sum")
    intensive = cil_base()
    intensive["data"]["kind"] = "intensive"
    other = _plan(write_cil(tmp_path, intensive))
    plain = other.step("apply_intensive").model_copy(update={"formula_tex": [], "formula": "Y"})
    steps = [plain if s.id == "apply_intensive" else s for s in other.steps]
    assert cell_methods(other.model_copy(update={"steps": steps})).startswith("hierid: mean")
    undeclared = plain.model_copy(update={"note": None})
    steps = [undeclared if s.id == "apply_intensive" else s for s in other.steps]
    assert "hierid" not in cell_methods(other.model_copy(update={"steps": steps}))
    # a plan that states no commutes keeps the older rule
    old = step.model_copy(update={"commutes": None, "linear": False, "note": None})
    steps = [old if s.id == "apply" else s for s in document.steps]
    assert cell_methods(document.model_copy(update={"steps": steps})).startswith("hierid: mean")


def test_the_comment_names_every_step_with_no_method_also_under_warming_levels(
    tmp_path: Path,
) -> None:
    """Defect 4: the span mean, the mean and the quantiles have unknown transforms."""
    document = _plan(write_cil(tmp_path, warming_base()))
    left = cf_comment(document)
    for step_id in ("warming", "mean", "quantiles"):
        assert document.step(step_id).number in left
    assert "hierid: mean" in cell_methods(document)
    assert "batch" not in cell_methods(document)


def test_a_variable_with_mean_and_quantile_rows_takes_no_sample_method(tmp_path: Path) -> None:
    """Defect 6: the word mean over the sample dims is false for the quantile rows."""
    import numpy as np
    import xarray as xr

    document = _plan(write_cil(tmp_path, cil_base()))
    ds = xr.Dataset(
        {
            "z": (("hierid", "window", "statistic"), np.zeros((2, 2, 4))),
            "mean_only": (("hierid", "window"), np.zeros((2, 2))),
        }
    )
    stamped = document.stamp(ds)
    both, alone = stamped["z"].attrs, stamped["mean_only"].attrs
    assert "batch: gcm: mean" not in both["cell_methods"]
    assert both["cell_methods"].startswith("hierid: sum")
    assert "year: mean" in both["cell_methods"]
    assert "statistic" in both["comment"] and "false for the quantile rows" in both["comment"]
    assert "mean over batch, gcm" in both["comment"]
    assert "batch: gcm: mean (comment: step" in alone["cell_methods"]
    assert "false for the quantile rows" not in alone.get("comment", "")
    # without the dims of a variable every step is listed, as before
    assert "batch: gcm: mean" in cell_methods(document)


def test_the_methods_paragraph_lists_the_tree_as_an_input_not_as_written(tmp_path: Path) -> None:
    """Defect 7: nodes made before the tool are inputs of the tool."""
    from okasa.provenance.methods import methods_paragraph

    text = methods_paragraph(_plan(_declared(tmp_path)))
    assert "The run writes synthetic_damages-levels" not in text
    assert "The run writes synthetic_extensive_rcp85.parquet." in text
    assert "(synthetic_damages-levels.nc4)" in text
    assert "(synthetic_damages-histclim-levels.nc4)" in text
    assert "Before the tool, “" in text and " makes the " in text
    assert "before the steps outside the tool" not in text
    assert "selects statistic" not in text and "stacks the statistic rows" in text


def test_the_op_table_marks_what_the_plan_does_not_draw() -> None:
    """Defect 13: an entry is drawn as a step, or marked as stated in notes with the reason."""
    undrawn = {name for name, op in OPS.items() if not op.drawn}
    assert undrawn == {"read_leaf", "attach_model_weight", "check_quantile_order"}
    assert all(OPS[name].why for name in undrawn)
    assert not any(OPS[name].why for name in OPS if name not in undrawn)


def test_every_drawn_op_is_a_step_of_some_plan(tmp_path: Path) -> None:
    ids: set[str] = set()
    per_year = _pooled()
    per_year["stats"].update(time_reduction="per_year", years=[2020, 2030])
    del per_year["stats"]["windows"]
    for i, data in enumerate((cil_base(), warming_base(), _pooled(), per_year)):
        (tmp_path / str(i)).mkdir()
        ids |= {s.id for s in _plan(write_cil(tmp_path / str(i), data)).steps}
    ratio = cil_base()
    ratio["data"].update(kind="ratio", denominator_col="people")
    del ratio["tree"]["subtract_filename"]
    ids |= {s.id for s in _plan(write_cil(tmp_path, ratio)).steps}
    named = {
        "subtract": "subtract",
        "apply_weights:extensive": "apply",
        "apply_weights:intensive": "apply_intensive",
        "apply_weights:ratio": "apply_ratio",
        "window_mean": "window_mean",
        "label_years": "pooled",
        "keep_years": "per_year",
        "mean": "mean",
        "quantiles": "quantiles",
        "weight_share": "weight_share",
    }
    assert {name for name, op in OPS.items() if op.drawn} == set(named)
    assert set(named.values()) <= ids
    assert not {"read_leaf", "attach_model_weight", "check_quantile_order"} & ids


def test_the_extra_refusals_are_notes_and_ok_checks_with_citations(tmp_path: Path) -> None:
    """Defect 12: infinite values, duplicate rows and a window with no rows."""
    result = read_cil(tmp_path, cil_base())
    for label, cites in (
        ("infinite values are refused", ("stats.py:1302, 1460, 1505",)),
        ("duplicate rows are refused", ("stats.py:1309-1318", "apply.py:627-632")),
        ("a window with no rows is refused", ("stats.py:1337-1341", "montecarlo.py:2311-2317")),
    ):
        check = find(result, label)
        assert check.status == "ok"
        assert all(c in (check.detail or "") for c in cites), label
    notes = " ".join(result.flow.spec.node("mean").notes)
    for cite in ("stats.py:1302, 1460, 1505", "stats.py:1309-1318", "montecarlo.py:2311-2317"):
        assert cite in notes


def test_a_published_smme_table_without_names_is_unknown_without_inspect(tmp_path: Path) -> None:
    """Open question 1: the library matches letter for letter (model_weights.py:50-52, 9-14)."""
    label = "the members are spelt as the rows of the SMME file"
    check = find(read_cil(tmp_path, cil_base()), label)
    assert check.status == "unknown" and check.key == "stats.model_weight_names"
    assert "model_weights.py:50-52" in (check.detail or "")
    assert "model_weights.py:9-14" in (check.detail or "")
    assert "--inspect" in (check.detail or "")
    declared = cil_base()
    declared["stats"]["model_weight_names"] = {"gcm-a": "GCM-A"}
    assert not [c for c in read_cil(tmp_path, declared).checks if c.label == label]
    plain = cil_base()
    del plain["stats"]["model_weights"], plain["stats"]["model_weight_level"]
    assert not [c for c in read_cil(tmp_path, plain).checks if c.label == label]


def test_stage_reduce_with_warming_levels_has_no_pass_1(tmp_path: Path) -> None:
    """Defect 8: the levels are assigned when the reduce starts (montecarlo.py:2583-2586)."""
    config = write_cil(tmp_path, warming_base())
    (tmp_path / "run.call.yaml").write_text("stage: reduce\n", encoding="utf-8")
    result = read(config, adapter="cil_regionalization")
    levels = next(g for g in result.flow.spec.groups if g.id == "levels")
    assert "pass 1" not in (levels.label or "") and "reduce starts" in (levels.label or "")
    gap = next(g for g in _gaps(result) if g["step"] == "warming")
    assert "no pass 1" in gap["text"] and "2583-2586" in gap["cite"]
    assert "before pass 1" not in gap["text"]
    notes = " ".join(result.flow.spec.node("warming").notes)
    assert "2583-2586" in notes and "before pass 1" not in notes
    (tmp_path / "all").mkdir()
    other = read_cil(tmp_path / "all", warming_base())
    group = next(g for g in other.flow.spec.groups if g.id == "levels")
    assert "Before pass 1" in (group.label or "")


def test_the_columns_note_follows_the_library_order(tmp_path: Path) -> None:
    """Defect 9: n_sample under pooled, warming_level before window, n_bin_members last."""
    pooled = _pooled()
    pooled["stats"]["include_n_members"] = True
    note = " ".join(read_cil(tmp_path, pooled).flow.spec.node("out").notes)
    assert "n_members, n_sample, n_models, weight_share" in note
    warming = " ".join(read_cil(tmp_path, warming_base()).flow.spec.node("out").notes)
    assert "warming_level, window, statistic" in warming
    assert "n_members, n_models, n_bin_members, weight_share" in warming
    plain = " ".join(read_cil(tmp_path, cil_base()).flow.spec.node("out").notes)
    assert "n_sample" not in plain and "n_models" not in plain


def test_the_budget_check_under_stage_reduce_cites_the_reduce_path(tmp_path: Path) -> None:
    """Defect 10: it raises in a dry run too (montecarlo.py:2595-2597 before 2599)."""
    label = "statistics from leaf files have a memory budget"
    data = cil_base()
    data["output"]["write_leaves"] = True
    config = write_cil(tmp_path, data)
    (tmp_path / "run.call.yaml").write_text("stage: reduce\n", encoding="utf-8")
    budget = find(read(config, adapter="cil_regionalization"), label)
    assert "montecarlo.py:2595-2597" in (budget.detail or "")
    assert "pandas_blocks.py:214-224, 277-278" in (budget.detail or "")
    (tmp_path / "b").mkdir()
    other = find(read_cil(tmp_path / "b", _pooled()), label)
    assert "montecarlo.py:1144-1149, 2423-2429" in (other.detail or "")


def test_the_model_weights_are_read_once_in_the_parent_not_in_pass_2(tmp_path: Path) -> None:
    """Defect 11: montecarlo.py:1182, 2329-2333 and pandas_blocks.py:1114-1115."""
    result = read_cil(tmp_path, _pooled())
    groups = {g.id: g for g in result.flow.spec.groups}
    assert "smme" in groups["model_weights"].members
    assert "smme" not in groups["pass2"].members
    assert "Before pass 1" in (groups["model_weights"].label or "")
    notes = " ".join(result.flow.spec.node("smme").notes)
    assert "montecarlo.py:1182" in notes and "pandas_blocks.py:1114-1115" in notes


def test_the_stack_and_the_order_of_the_run_are_cited_where_the_library_does_them(
    tmp_path: Path,
) -> None:
    """Defects 3 and 14."""
    spec = read_cil(tmp_path, cil_base()).flow.spec
    stack = " ".join(spec.node("stack").notes)
    assert "stats.py:1497" in stack and "1498" in stack and "pandas_blocks.py:373" in stack
    assert "stats.py:1348" not in stack and "stats.py:1506" in stack
    mean = " ".join(spec.node("mean").notes)
    assert "montecarlo.py:3191-3202, 3266-3272, 1379-1390" in mean
    assert "1140-1158" not in mean
    assert "1243-1384" in OPS["window_mean"].cite and "1124-1151" not in OPS["window_mean"].cite
    lines = Path(adapter.__file__).read_text(encoding="utf-8").splitlines()
    source = "\n".join(line for line in lines if not line.lstrip().startswith("#"))  # code only
    assert "1166-1173" not in source and "1346-1389" not in source


# ---------------------------------------------------------------- round 8: refusals and the ratio


def test_a_leaf_with_no_row_for_a_year_of_a_window_is_a_stated_refusal(tmp_path: Path) -> None:
    result = read_cil(tmp_path, cil_base())
    check = find(result, "a leaf with no row for a year of a window is refused")
    assert check.status == "ok" and check.key == "stats.windows"
    assert "montecarlo.py:2395-2408" in (check.detail or "") and "3254-3256" in (check.detail or "")
    assert "a year whose row holds no value is covered" in (check.detail or "").lower()
    notes = " ".join(result.flow.spec.node("window_mean").notes)
    assert "no row for a year of a window is refused" in notes and "2395-2408" in notes
    assert not [c for c in result.checks if c.label.startswith("a warming span")]


def test_by_blocks_the_short_window_is_refused_when_the_reduce_reads_the_leaves(
    tmp_path: Path,
) -> None:
    pooled = find(read_cil(tmp_path, _pooled()), "a leaf with no row for a year of a window")
    assert "2318-2321" in (pooled.detail or "")
    # per_year skips it
    data = cil_base()
    data["stats"].update(time_reduction="per_year", years=[2020, 2030])
    del data["stats"]["windows"]
    data["output"]["write_leaves"] = True
    data["reduce"] = {"pandas": {"memory_gb": 4}}
    (tmp_path / "y").mkdir()
    checks = read_cil(tmp_path / "y", data).checks
    assert not [c for c in checks if c.label.startswith("a leaf with no row")]


def test_warming_levels_refuse_a_year_with_no_value_in_a_span(tmp_path: Path) -> None:
    result = read_cil(tmp_path, warming_base())
    check = find(result, "a warming span with no value in a year is refused")
    assert check.status == "ok" and "pandas_blocks.py:899-926" in (check.detail or "")
    assert "a NaN counts as no value" in (check.detail or "")
    short = find(result, "a leaf with no row for a year of a window is refused")
    assert short.key == "stats.warming_levels.periods"
    notes = " ".join(result.flow.spec.node("warming").notes)
    assert "pandas_blocks.py:899-926" in notes and "2318-2321, 2395-2408" in notes


def test_the_ratio_sums_over_the_sources_with_both_sides_and_drops_zero_denominators(
    tmp_path: Path,
) -> None:
    data = cil_base()
    data["data"].update(kind="ratio", denominator_col="people")
    del data["tree"]["subtract_filename"]
    document = _plan(write_cil(tmp_path, data))
    ratio = document.step("apply_ratio")
    formula = " ".join(ratio.formula_tex)
    assert formula.count("r \\in C_{a,\\ldots}") == 2  # both sums run over the same sources
    notes = " ".join(read_cil(tmp_path, data).flow.spec.node("apply_ratio").notes)
    assert "Both sums run over the same sources C" in notes and "apply.py:670, 678-682" in notes
    assert "'zero denominator'" in notes and "apply.py:698, 707-710, 724-725" in notes
    assert "not a refusal" in notes


# ---------------------------------------------------------------- round 8: sign-off fixes


def _ratio_join(**join: Any) -> dict[str, Any]:
    data = cil_base()
    data["data"].update(kind="ratio", denominator_col="population")
    del data["tree"]["subtract_filename"]
    data["join"] = [
        {
            "name": "population",
            "path": "p.parquet",
            "format": "parquet",
            "value": "people",
            "keys": {"hierid": "hierid"},
            "at": "source",
            **join,
        }
    ]
    return data


def test_a_join_that_is_the_denominator_is_drawn_and_has_no_gap(tmp_path: Path) -> None:
    result = read_cil(tmp_path, _ratio_join())
    assert not [g for g in _gaps(result) if g.get("key") == "join"]
    spec = result.flow.spec
    assert "denominator_table" in [n.id for n in spec.nodes]
    assert ("denominator_table", "apply_ratio") in {(e.source, e.target) for e in spec.edges}
    notes = " ".join(spec.node("apply_ratio").notes)
    assert "D is the joined table" in notes and "montecarlo.py:3149-3154" in notes
    check = find(result, "every join is used by denominator_col")
    assert check.status == "ok" and "montecarlo.py:873-881" in (check.detail or "")
    assert result.flow.model().issues == ()


def test_a_denominator_join_allows_a_sibling_difference(tmp_path: Path) -> None:
    data = _ratio_join()
    data["tree"]["subtract_filename"] = "hist.nc4"
    result = read_cil(tmp_path, data)
    assert find(result, "tree.subtract_filename is not combined").status == "ok"


def test_an_unused_join_fails_and_a_step_or_a_file_join_keeps_the_gap(tmp_path: Path) -> None:
    data = _ratio_join()
    data["data"]["denominator_col"] = "people"
    unused = read_cil(tmp_path, data)
    check = find(unused, "every join is used by denominator_col")
    assert check.status == "fail" and "population" in (check.detail or "")
    with_step = _ratio_join()
    with_step["step"] = [{"op": "multiply", "at": "source", "constant": 2.0}]
    (tmp_path / "s").mkdir()
    assert [g for g in _gaps(read_cil(tmp_path / "s", with_step)) if g.get("key") == "join"]
    (tmp_path / "f").mkdir()
    at_file = _ratio_join(at="file")
    result = read_cil(tmp_path / "f", at_file)
    assert [g for g in _gaps(result) if g.get("key") == "join"]
    assert find(result, "a joined denominator is joined at source").status == "fail"
    (tmp_path / "k").mkdir()
    keyed = cil_base()
    keyed["join"] = [
        {
            "name": "a",
            "path": "a.parquet",
            "format": "parquet",
            "value": "v",
            "keys": {"r": "hierid"},
            "at": "source",
        },
        {
            "name": "b",
            "path": "b.parquet",
            "format": "parquet",
            "value": "w",
            "keys": {"a": "a"},
            "at": "source",
        },
    ]
    result = read_cil(tmp_path / "k", keyed)
    assert "b" in (find(result, "every join is used").detail or "")


def test_an_order_note_names_every_aggregation_it_does_not_commute_with(tmp_path: Path) -> None:
    document = _plan(write_cil(tmp_path, cil_base()))
    note = "does not commute with 2.2 and 2.3. The run takes it after both"
    assert document.step("quantiles").note == note
    assert (
        document.step("weight_share").note is None
    )  # a minimum of minima: the share changes no value


def test_the_counts_sentence_and_the_short_window_clause(tmp_path: Path) -> None:
    notes = " ".join(read_cil(tmp_path, cil_base()).flow.spec.node("weight_share").notes)
    assert "counts n_members and n_models first" in notes and "854-896, 1148-1149" in notes
    window = find(read_cil(tmp_path, cil_base()), "a leaf with no row for a year of a window")
    assert "mean is taken over the years with a value" in (window.detail or "")
    for data in (_pooled(), warming_base()):
        (tmp_path / str(id(data))).mkdir()
        other = find(
            read_cil(tmp_path / str(id(data)), data), "a leaf with no row for a year of a window"
        )
        assert "mean is taken" not in (other.detail or "")
    assert "pipelines/combine.py:757-760" in Path(adapter.__file__).read_text(encoding="utf-8")


def test_the_weights_formula_names_v_without_a_sibling_and_the_window_note_follows_the_weights(
    tmp_path: Path,
) -> None:
    plain = cil_base()
    plain["tree"].pop("subtract_filename", None)
    result = read_cil(tmp_path, plain)
    apply = str(result.flow.spec.node("apply").formula)  # type: ignore[union-attr]
    assert "V_{r" in apply and "X_{r" not in apply
    window = " ".join(result.flow.spec.node("window_mean").notes)  # type: ignore[union-attr]
    weighted = bool(plain.get("stats", {}).get("model_weights"))
    assert ("model weight" in window) == weighted
