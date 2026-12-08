"""The cil_regionalization adapter: flow, records and checks."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from okasa.adapters import AdapterError, read
from okasa.adapters._config import NOT_READ, toml_lines
from okasa.spec.models import OpNode
from tests.unit.adapters.helpers import (
    CIL,
    CIL_WL,
    cil_base,
    find,
    read_cil,
    warming_base,
)

Mutation = Callable[[dict[str, Any]], None]


def _ids(result: Any) -> list[str]:
    return [n.id for n in result.flow.spec.nodes]


# ---------------------------------------------------------------- the flow


def test_nodes_of_the_synthetic_config() -> None:
    result = read(CIL, adapter="cil_regionalization")
    assert _ids(result) == [
        "tree",
        "hist",
        "subtract",
        "diff",
        "wts",
        "apply",
        "apply_intensive",
        "apply_ratio",
        "leaves",
        "window_mean",
        "means",
        "smme",
        "mean",
        "quantiles",
        "stat_mean",
        "stat_quantiles",
        "stack",
        "statistics",
        "share",
        "weight_share",
        "attach_share",
        "out",
    ]
    model = result.flow.model()
    assert model.issues == ()
    assert model.main_path == (
        "tree",
        "subtract",
        "diff",
        "apply",
        "leaves",
        "window_mean",
        "means",
        "mean",
        "stat_mean",
        "stack",
        "statistics",
        "attach_share",
        "out",
    )
    sizes = {d.name: d.size for d in model.node("tree").dims or ()}
    assert sizes == {
        "hierid": None,
        "year": None,
        "batch": 2,
        "rcp": 1,
        "gcm": 2,
        "iam": 2,
        "ssp": 1,
    }
    out = {d.name: d.size for d in model.node("out").dims or ()}
    assert out == {"target": None, "rcp": 1, "iam": 2, "ssp": 1, "window": 3, "statistic": 6}
    assert result.flow.spec.node("tree").short == "tree · 7 leaves"
    assert result.flow.spec.schema_version == "0.6"


def test_kind_group_keeps_every_alternative_and_marks_the_configured_one() -> None:
    spec = read(CIL_WL, adapter="cil_regionalization").flow.spec
    group = next(g for g in spec.groups if g.id == "kind")
    assert group.members == ["apply", "apply_intensive", "apply_ratio"]
    assert group.default == "apply_intensive"
    needs = {m: spec.node(m).needs_normalization for m in group.members}
    assert needs == {
        "apply": "per_source",
        "apply_intensive": "per_destination",
        "apply_ratio": "per_source",
    }
    chosen = spec.node("apply_intensive").config
    assert [(r.key, r.value) for r in chosen] == [("data.kind", "intensive")]
    assert spec.node("apply").config == [] and spec.node("apply_ratio").config == []


def test_kind_not_stated_leaves_no_default(tmp_path: Path) -> None:
    data = cil_base()
    data["data"]["kind"] = "share"
    result = read_cil(tmp_path, data)
    group = next(g for g in result.flow.spec.groups if g.id == "kind")
    assert group.default is None and "not selected" in (group.sublabel or "")
    assert result.flow.model().issues == ()


def test_config_records_have_key_line_and_value() -> None:
    spec = read(CIL, adapter="cil_regionalization").flow.spec
    lines = CIL.read_text(encoding="utf-8").splitlines()
    by_key = {r.key: r for n in spec.nodes for r in n.config}
    quantiles = by_key["stats.quantiles"]
    assert quantiles.value == "[0.05, 0.17, 0.5, 0.83, 0.95]" and quantiles.dim == "statistic"
    assert quantiles.line is not None and lines[quantiles.line - 1].startswith("quantiles")
    assert by_key["tree.expect.gcm"].line is not None
    assert lines[by_key["tree.expect.gcm"].line - 1].startswith("gcm")
    assert by_key["weights.stem"].value == "weights" and by_key["weights.stem"].line == 7
    assert all(r.file == CIL.name for r in by_key.values())
    assert not any(r.argument for r in by_key.values())


def test_a_default_says_so(tmp_path: Path) -> None:
    data = cil_base()
    del data["weights"]["stem"]
    spec = read_cil(tmp_path, data).flow.spec
    stem = next(r for r in spec.node("wts").config if r.key == "weights.stem")
    assert stem.value == "weights (default)" and stem.line is None


def test_weights_node_says_the_normalization_is_unknown_until_read() -> None:
    node = read(CIL, adapter="cil_regionalization").flow.spec.node("wts")
    assert node.normalization is None
    assert any("normalization ? until the manifest is read" in c for c in node.caveats)


def test_warming_levels_draw_their_own_inputs() -> None:
    result = read(CIL_WL, adapter="cil_regionalization")
    ids = _ids(result)
    assert "gmst" in ids and "warming" in ids and "window_mean" not in ids and "smme" not in ids
    model = result.flow.model()
    assert {d.name for d in model.node("means").dims or ()} >= {"window", "warming_level"}
    warming = result.flow.spec.node("warming")
    assert isinstance(warming, OpNode) and isinstance(warming.formula, list)


def test_passthrough_has_no_spatial_aggregation(tmp_path: Path) -> None:
    data = cil_base()
    del data["weights"]
    data["data"]["kind"] = "intensive"
    result = read_cil(tmp_path, data)
    ids = _ids(result)
    assert "wts" not in ids and "apply" not in ids
    model = result.flow.model()
    assert model.issues == ()
    assert "hierid" in {d.name for d in model.node("out").dims or ()}
    assert "no [weights]: no spatial aggregation" in result.flow.spec.node("leaves").caveats


@pytest.mark.parametrize(
    "change",
    [
        {"stats": {"time_reduction": "per_year", "years": [2020, 2099]}},
        {"stats": {"time_reduction": "pooled"}},
        {"data": {"format": "csv", "kind": "ratio", "denominator_col": "pop"}},
        {"tree": {"subtract_filename": None}},
        {"stats": {"model_weights": None, "model_weight_level": None, "quantiles": []}},
    ],
)
def test_variants_resolve_without_issues(tmp_path: Path, change: dict[str, Any]) -> None:
    data = cil_base()
    for section, values in change.items():
        for key, value in values.items():
            if value is None:
                data[section].pop(key, None)
            else:
                data[section][key] = value
    result = read_cil(tmp_path, data)
    assert result.flow.model().issues == ()


def test_weights_toml_is_refused_by_schema_name(tmp_path: Path) -> None:
    path = tmp_path / "weights.toml"
    path.write_text('[project]\nname = "x"\n[regions]\npath = "r.parquet"\n', encoding="utf-8")
    with pytest.raises(AdapterError, match="weights TOML of 'cilreg run'"):
        read(path, adapter="cil_regionalization")


def test_toml_line_scan_handles_tables_arrays_and_multiline_values() -> None:
    text = (
        "# c\n[a]\nx = [\n  1,\n  2,\n]\ny = 'q = r'\n[a.b]\nz = 1\n[[a.p]]\nk = 1\n[[a.p]]\nk = "
        "2\n"
        'w."dotted.key" = 3\n'
    )
    lines = toml_lines(text)
    assert lines["a"] == 2 and lines["a.x"] == 3 and lines["a.y"] == 7
    assert lines["a.b.z"] == 9 and lines["a.p"] == 10 and lines["a.p.k"] == 11
    assert lines["a.p.w.dotted.key"] == 14


# ---------------------------------------------------------------- checks from the config alone


def _set(path: str, value: Any) -> Mutation:
    def change(data: dict[str, Any]) -> None:
        *head, last = path.split(".")
        node = data
        for part in head:
            node = node.setdefault(part, {})
        node[last] = value

    return change


def _del(path: str) -> Mutation:
    def change(data: dict[str, Any]) -> None:
        *head, last = path.split(".")
        node = data
        for part in head:
            node = node[part]
        node.pop(last)

    return change


def _both(*changes: Mutation) -> Mutation:
    def change(data: dict[str, Any]) -> None:
        for one in changes:
            one(data)

    return change


#: One row per condition of note 1.9 (config only), and the other rules of note 1.2.
CONFIG_ROWS: list[tuple[str, Mutation, str, str]] = [
    ("expect-keys", _del("tree.expect.gcm"), "tree.expect keys equal tree.levels", "tree.expect"),
    (
        "subtract-equals",
        _set("tree.subtract_filename", "v.nc4"),
        "tree.subtract_filename differs",
        "tree.subtract_filename",
    ),
    (
        "exclude-length",
        _set("tree.exclude", [["batch0"]]),
        "each tree.exclude entry",
        "tree.exclude",
    ),
    (
        "exclude-all",
        _set("tree.exclude", [["*", "*", "*"]]),
        "each tree.exclude entry",
        "tree.exclude",
    ),
    (
        "exclude-undeclared",
        _set("tree.exclude", [["batch9", "*", "*"]]),
        "each tree.exclude entry",
        "tree.exclude",
    ),
    (
        "netcdf-region-dim",
        _del("data.region_dim"),
        "data.format netcdf has data.region_dim",
        "data.region_dim",
    ),
    (
        "quantile-method-absent",
        _del("stats.quantile_method"),
        "stats.quantile_method is set",
        "stats.quantile_method",
    ),
    ("summation-absent", _del("stats.summation"), "stats.summation is set", "stats.summation"),
    (
        "time-reduction-absent",
        _del("stats.time_reduction"),
        "stats.time_reduction is set",
        "stats.time_reduction",
    ),
    (
        "linear-with-weights",
        _set("stats.quantile_method", "linear"),
        "quantile_method is not linear with model weights",
        "stats.quantile_method",
    ),
    (
        "weights-without-level",
        _del("stats.model_weight_level"),
        "stats.model_weights and stats.model_weight_level come together",
        "stats.model_weights",
    ),
    ("no-windows", _del("stats.windows"), "windows, warming levels or per_year", "stats.windows"),
    (
        "ratio-without-weights",
        _both(_del("weights"), _set("data.kind", "ratio"), _del("tree.subtract_filename")),
        "a ratio has [weights]",
        "data.kind",
    ),
    (
        "quantile-range",
        _set("stats.quantiles", [0.5, 1.5]),
        "stats.quantiles lie in [0, 1]",
        "stats.quantiles",
    ),
    (
        "quantile-duplicate",
        _set("stats.quantiles", [0.5, 0.5]),
        "stats.quantiles lie in [0, 1]",
        "stats.quantiles",
    ),
    ("unknown-key", _set("stats.pool", 1), "every key is a key", "stats.pool"),
    ("former-key", _set("stats.pool_years", True), "no former key", "stats.pool_years"),
    ("required-key", _del("data.version"), "the required keys are set", "data.version"),
    (
        "subtract-with-denominator",
        _set("data.denominator_col", "pop"),
        "tree.subtract_filename is not combined",
        "data.denominator_col",
    ),
    (
        "policies-without-weights",
        _both(_del("weights"), _set("policies.on_unmatched", "skip")),
        "without [weights], [policies]",
        "policies.on_unmatched",
    ),
    (
        "level-not-in-sample",
        _set("stats.sample_dims", ["batch"]),
        "stats.model_weight_level is in stats.sample_dims",
        "stats.model_weight_level",
    ),
    (
        "per-year-years",
        _set("stats.time_reduction", "per_year"),
        "per_year has stats.years",
        "stats.years",
    ),
    (
        "no-statistic",
        _both(_set("stats.include_mean", False), _set("stats.quantiles", [])),
        "at least one statistic",
        "stats.include_mean",
    ),
    ("bad-kind", _set("data.kind", "share"), "data.kind is extensive", "data.kind"),
    ("bad-format", _set("data.format", "zarr"), "data.format is parquet", "data.format"),
    (
        "region-col-with-weights",
        _set("data.region_col", "x"),
        "region_dim, region_labels and region_col",
        "data.region_col",
    ),
    ("workers", _set("run.n_workers", 0), "run.n_workers is an integer", "run.n_workers"),
]


@pytest.mark.parametrize(
    ("change", "label", "key"), [r[1:] for r in CONFIG_ROWS], ids=[r[0] for r in CONFIG_ROWS]
)
def test_config_row_fails(tmp_path: Path, change: Mutation, label: str, key: str) -> None:
    base = read_cil(tmp_path, cil_base())
    assert all(c.status == "ok" for c in base.checks if c.label.startswith(label))
    data = cil_base()
    change(data)
    check = find(read_cil(tmp_path, data), label)
    assert check.status == "fail" and check.key == key and check.detail


WARMING_ROWS: list[tuple[str, Mutation, str, str]] = [
    (
        "windows-and-warming",
        _set("stats.windows", [[2020, 2039]]),
        "not both stats.windows and [stats.warming_levels]",
        "stats.warming_levels",
    ),
    (
        "warming-with-weights",
        _both(_set("stats.model_weights", "/s.tsv"), _set("stats.model_weight_level", "gcm")),
        "warming levels without model weights",
        "stats.model_weights",
    ),
    (
        "counts-without-model-dims",
        _del("stats.model_dims"),
        "stats.model_dims names sample dimensions",
        "stats.model_dims",
    ),
    (
        "warming-write-reduced",
        _set("output.write_reduced", True),
        "output.write_reduced only with window_mean",
        "output.write_reduced",
    ),
    (
        "leaf-statistics-write-leaves",
        _set("output.write_leaves", False),
        "statistics from leaf files have output.write_leaves",
        "output.write_leaves",
    ),
    (
        "leaf-statistics-memory",
        _del("reduce"),
        "statistics from leaf files have a memory budget",
        "reduce.pandas.memory_gb",
    ),
    (
        "warming-missing-key",
        _del("stats.warming_levels.offset"),
        "[stats.warming_levels] sets every key",
        "stats.warming_levels.offset",
    ),
    (
        "member-outside",
        _set("stats.warming_levels.member", ["gcm", "ssp"]),
        "each warming member",
        "stats.warming_levels.member",
    ),
    (
        "warming-without-weights",
        _del("weights"),
        "warming levels have [weights]",
        "stats.warming_levels",
    ),
    (
        "half-width",
        _set("stats.warming_levels.half_width", 0),
        "half_width is greater than 0",
        "stats.warming_levels.half_width",
    ),
]


@pytest.mark.parametrize(
    ("change", "label", "key"), [r[1:] for r in WARMING_ROWS], ids=[r[0] for r in WARMING_ROWS]
)
def test_warming_row_fails(tmp_path: Path, change: Mutation, label: str, key: str) -> None:
    assert find(read_cil(tmp_path, warming_base()), label).status == "ok"
    data = warming_base()
    change(data)
    check = find(read_cil(tmp_path, data), label)
    assert check.status == "fail" and check.key == key


def test_every_config_check_of_the_synthetic_configs_passes() -> None:
    for path in (CIL, CIL_WL):
        result = read(path, adapter="cil_regionalization")
        assert [c.label for c in result.checks if c.status == "fail"] == []


def test_output_collision_warns_on_the_default_stem(tmp_path: Path) -> None:
    named = find(read_cil(tmp_path, cil_base()), "no other run writes")
    assert named.status == "unknown" and "Compare output.dir and output.stem" in (
        named.detail or ""
    )
    data = cil_base()
    del data["output"]["stem"]
    default = find(read_cil(tmp_path, data), "no other run writes the default stem")
    assert default.status == "warn" and default.key == "output.stem" and default.node == "out"


def test_leaves_collision_needs_the_other_configs() -> None:
    check = find(read(CIL_WL, adapter="cil_regionalization"), "no other stem in output.dir")
    assert check.status == "unknown" and "belong to the leaves of output stem" in (
        check.detail or ""
    )


def test_model_dims_are_not_needed_without_counts_under_stage_all() -> None:
    """Sign-off E6: the validator needs model_dims only with counts. The plan draws stage all."""
    check = find(read(CIL, adapter="cil_regionalization"), "stats.model_dims names")
    assert check.status == "ok" and "Stage reduce over a subset of leaves" in (check.detail or "")


# ---------------------------------------------------------------- checks with files

FILE_LABELS = [
    "every declared leaf and sibling exists",
    "kind 'extensive' needs per_source weights",
    "the manifest records id_fields",
    "the artifact records a source geometry version",
    "data.version equals the artifact source_version",
    "weight 'pop' is in the artifact",
    "the artifact has no partially covered source units",
    "no tree level is named like an id field",
    "every model value has a row in the SMME weights file",
    "an extensive value has no % units",
]


def test_file_checks_are_unknown_without_inspect() -> None:
    result = read(CIL, adapter="cil_regionalization")
    for label in FILE_LABELS:
        check = find(result, label)
        assert check.status == "unknown" and check.detail == NOT_READ, label
    coverage = find(result, "every source unit of the leaves has a row")
    assert coverage.status == "unknown" and "A plan does not" in (coverage.detail or "")


def test_unreachable_files_stay_unknown_with_inspect() -> None:
    result = read(CIL, adapter="cil_regionalization", inspect=True)
    for label in FILE_LABELS:
        check = find(result, label)
        assert check.status == "unknown" and check.detail != NOT_READ, label


MANIFEST = {
    "normalization": "per_source",
    "source_version": "geo-1",
    "regions_version": "adm1",
    "id_fields": ["GID_0", "GID_1"],
    "source_key_columns": ["hierid"],
    "weight_names": ["pop", "area"],
    "partial_coverage": {"count": 0},
}


def _tree(tmp: Path, data: dict[str, Any], *, missing: int = 0) -> None:
    """Write the leaf and sibling files of the base tree under tmp/tree."""
    data["tree"]["root"] = str(tmp / "tree")
    combos = [
        ("batch0", "rcp85", "gcm-a"),
        ("batch0", "rcp85", "gcm-b"),
        ("batch1", "rcp85", "gcm-a"),
    ]
    for index, combo in enumerate(combos):
        folder = tmp.joinpath("tree", *combo)
        folder.mkdir(parents=True, exist_ok=True)
        if index >= missing:
            (folder / "v.nc4").write_bytes(b"")
        (folder / "hist.nc4").write_bytes(b"")


def _artifact(tmp: Path, data: dict[str, Any], **manifest: Any) -> None:
    folder = tmp / "weights"
    folder.mkdir(exist_ok=True)
    body = {**MANIFEST, **manifest}
    (folder / "weights.manifest.json").write_text(
        json.dumps({k: v for k, v in body.items() if v is not ...})
    )
    data["weights"]["dir"] = "weights"  # relative to the config folder (note 1.1)


def test_manifest_is_read_with_inspect(tmp_path: Path) -> None:
    data = cil_base()
    _artifact(tmp_path, data)
    result = read_cil(tmp_path, data, inspect=True)
    node = result.flow.spec.node("wts")
    assert node.normalization == "per_source" and node.concept == "weights-per-source"
    assert any("source_version geo-1" in n for n in node.notes)
    for label in FILE_LABELS[1:8]:
        assert find(result, label).status == "ok", label
    model = result.flow.model()
    warn = [c for c in model.node("apply_intensive").checks if c.status == "warn"]
    assert warn and warn[0].label == "W here is per_source: apply · intensive raises"


@pytest.mark.parametrize(
    ("manifest", "label", "start"),
    [
        (
            {"normalization": "per_destination"},
            "kind 'extensive' needs per_source",
            "weights normalization mismatch",
        ),
        (
            {"normalization": ...},
            "kind 'extensive' needs per_source",
            "weights normalization mismatch: artifact records per_destination",
        ),
        (
            {"weight_names": ...},
            "the manifest records id_fields",
            "weights manifest at … does not record weight_names",
        ),
        (
            {"source_version": None},
            "the artifact records a source geometry version",
            "weights artifact records no source",
        ),
        (
            {"source_version": "geo-2"},
            "data.version equals the artifact",
            "geometry version mismatch",
        ),
        (
            {"weight_names": ["area"]},
            "weight 'pop' is in the artifact",
            "weight pop is not in this artifact",
        ),
        (
            {"partial_coverage": {"count": 3}},
            "the artifact has no partially covered",
            "weights artifact records 3 partially",
        ),
        (
            {"id_fields": ["gcm"]},
            "no tree level is named like an id field",
            "tree level gcm is also",
        ),
    ],
)
def test_manifest_rows_fail(
    tmp_path: Path, manifest: dict[str, Any], label: str, start: str
) -> None:
    data = cil_base()
    _artifact(tmp_path, data, **manifest)
    check = find(read_cil(tmp_path, data, inspect=True), label)
    assert check.status == "fail" and (check.detail or "").startswith(start), check


def test_missing_leaves_fail_with_the_count(tmp_path: Path) -> None:
    data = cil_base()
    _tree(tmp_path, data, missing=2)
    check = find(read_cil(tmp_path, data, inspect=True), "every declared leaf and sibling exists")
    assert (
        check.status == "fail"
        and check.detail == "pipeline: 2 of 3 declared leaves are missing on disk…"
    )
    data = cil_base()
    _tree(tmp_path, data)
    assert find(read_cil(tmp_path, data, inspect=True), "every declared leaf").status == "ok"


def test_smme_rows_are_compared_with_the_declared_models(tmp_path: Path) -> None:
    data = cil_base()
    data["stats"]["model_weights"] = "smme.tsv"
    (tmp_path / "smme.tsv").write_text("model\tweight\ngcm-a\t0.5\n", encoding="utf-8")
    check = find(read_cil(tmp_path, data, inspect=True), "every model value has a row")
    assert check.status == "fail" and (check.detail or "").startswith(
        "1 values of 'gcm' have no row (gcm-b)"
    )
    (tmp_path / "smme.tsv").write_text("model\tweight\ngcm-a\t0.5\ngcm-b\t0.5\n", encoding="utf-8")
    assert (
        find(read_cil(tmp_path, data, inspect=True), "every model value has a row").status == "ok"
    )


def test_gmst_rows_are_compared_with_the_declared_members(tmp_path: Path) -> None:
    data = warming_base()
    data["stats"]["warming_levels"]["gmst"] = "gmst.csv"
    (tmp_path / "gmst.csv").write_text(
        "gcm,rcp,year,temp\ngcm-a,rcp85,2000,0.1\n", encoding="utf-8"
    )
    check = find(read_cil(tmp_path, data, inspect=True), "every member the tree declares")
    assert check.status == "fail"
    assert (
        check.detail == "1 of the 2 members the tree declares have no row in the temperature table…"
    )


def test_percent_units_of_an_extensive_value_fail(tmp_path: Path) -> None:
    xr = pytest.importorskip("xarray")
    pytest.importorskip("h5netcdf")
    numpy = pytest.importorskip("numpy")
    data = cil_base()
    _tree(tmp_path, data)
    for leaf in (tmp_path / "tree").rglob("v.nc4"):
        array = xr.DataArray(numpy.zeros(2), dims=["region"], attrs={"units": "%"})
        xr.Dataset({"rebased": array}).to_netcdf(leaf, engine="h5netcdf")
    check = find(read_cil(tmp_path, data, inspect=True), "an extensive value has no % units")
    assert check.status == "fail" and "has units %, a ratio…" in (check.detail or "")


# ---------------------------------------------------------------- groups and levels


def _plan_steps(config: Path) -> dict[str, Any]:
    from okasa.provenance import plan

    return {s.id: s for s in plan(config, adapter="cil_regionalization").steps}


def test_steps_carry_group_number_title_and_level() -> None:
    steps = _plan_steps(CIL)
    expected = {
        "tree": (1, "INGEST", "D1"),
        "hist": (1, "INGEST", "D1"),
        "wts": (1, "INGEST", None),
        "smme": (1, "INGEST", None),
        "subtract": (2, "AGGREGATE", "D1"),
        "apply": (2, "AGGREGATE", "D2"),
        "window_mean": (2, "AGGREGATE", "D2"),
        "mean": (3, "STATISTICS", "D3"),
        "quantiles": (3, "STATISTICS", "D3"),
        "weight_share": (3, "STATISTICS", "D3"),
    }
    for step_id, (group, title, level) in expected.items():
        step = steps[step_id]
        assert (step.group, step.group_title, step.level) == (group, title, level), step_id


def test_warming_levels_aggregate_to_d2() -> None:
    steps = _plan_steps(CIL_WL)
    # warming levels run in pass 2, from the leaf files: the statistics group
    assert (steps["warming"].group, steps["warming"].level) == (3, "D2")
    assert steps["gmst"].level is None


def test_group_titles_are_stored_in_title_case() -> None:
    nodes = {n.id: n for n in read(CIL, adapter="cil_regionalization").flow.spec.nodes}
    assert nodes["tree"].group_title == "Ingest" and nodes["tree"].group == "1.0"
    assert nodes["quantiles"].group_title == "Statistics" and nodes["quantiles"].level == "D3"


def test_passthrough_goes_from_d1_to_d3(tmp_path: Path) -> None:
    data = cil_base()
    del data["weights"]
    data["data"]["kind"] = "intensive"
    nodes = {n.id: n for n in read_cil(tmp_path, data).flow.spec.nodes}
    assert nodes["leaves"].level == "D1" and nodes["means"].level == "D1"
    assert nodes["tree"].level == "D1" and nodes["quantiles"].level == "D3"
