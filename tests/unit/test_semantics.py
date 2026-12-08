"""Semantics: dimension transforms, sizes, groups, variants and checks."""

from __future__ import annotations

import pytest

import okasa as dt
from okasa.semantics import BoundData, Check, Dim, apply_transform, resolve, resolve_variants
from okasa.spec import SpecError, Transform, from_dict
from tests.conftest import aggregation_dict


def dims(*pairs: tuple[str, int | None]) -> list[Dim]:
    return [Dim(name, size) for name, size in pairs]


def names(result: tuple[Dim, ...]) -> list[str]:
    return [d.name for d in result]


def kinds(changes) -> dict[str, str]:
    return {c.name: c.kind for c in changes}


X = dims(("region", 25), ("year", 100), ("batch", 15))


def test_preserve() -> None:
    out, changes, problems = apply_transform(X, Transform())
    assert names(out) == ["region", "year", "batch"]
    assert set(kinds(changes).values()) == {"preserve"}
    assert not problems and Transform().is_identity


def test_contract_into_new_dimension_takes_the_place_of_the_source() -> None:
    out, changes, _ = apply_transform(X, Transform(contract={"region": "adm1"}))
    assert names(out) == ["adm1", "year", "batch"]
    assert kinds(changes)["region"] == "contract" and kinds(changes)["adm1"] == "target"
    target = next(c for c in changes if c.name == "adm1")
    assert target.source == ("region",) and target.starts
    assert out[0].size is None  # the target size is unknown unless declared
    assert [d.size for d in out[1:]] == [100, 15]  # other axes do not change


def test_contract_into_dimension_of_the_weights() -> None:
    inputs = [*X, Dim("adm1", 5)]  # union of the array and the weight matrix
    out, changes, _ = apply_transform(inputs, Transform(contract={"region": "adm1"}))
    assert names(out) == ["adm1", "year", "batch"]
    assert out[0].size == 5
    assert not next(c for c in changes if c.name == "adm1").starts


def test_reduce_removes_and_keepdims_keeps_length_one() -> None:
    out, changes, _ = apply_transform(X, Transform(reduce=["batch"]))
    assert names(out) == ["region", "year"]
    assert next(c for c in changes if c.name == "batch").ends
    out, changes, _ = apply_transform(X, Transform(reduce=["batch"], keepdims=True))
    assert names(out) == ["region", "year", "batch"]
    assert out[2].size == 1 and kinds(changes)["batch"] == "keep"


def test_introduce_appends_with_optional_size() -> None:
    out, changes, _ = apply_transform(X, Transform(introduce={"window": 2, "stat": None}))
    assert names(out) == ["region", "year", "batch", "window", "stat"]
    assert [d.size for d in out[-2:]] == [2, None]
    assert kinds(changes)["window"] == "introduce"


def test_multiple_quantiles_introduce_a_quantile_axis() -> None:
    out, changes, _ = apply_transform(X, Transform(reduce=["batch"], quantiles=[0.05, 0.5, 0.95]))
    assert names(out) == ["region", "year", "quantile"]
    assert out[-1].size == 3 and kinds(changes)["quantile"] == "introduce"
    out, _, _ = apply_transform(X, Transform(reduce=["batch"], quantiles=0.5))
    assert names(out) == ["region", "year"]  # one level adds no axis


def test_select_one_label_drops_and_a_list_keeps() -> None:
    out, changes, _ = apply_transform(X, Transform(select={"year": 2050}))
    assert names(out) == ["region", "batch"] and kinds(changes)["year"] == "drop"
    out, changes, _ = apply_transform(X, Transform(select={"year": [2050, 2090]}))
    assert names(out) == ["region", "year", "batch"]
    assert out[1].size == 2 and kinds(changes)["year"] == "select"


def test_rename_keeps_position_and_size() -> None:
    out, changes, _ = apply_transform(X, Transform(rename={"region": "hierid"}))
    assert names(out) == ["hierid", "year", "batch"] and out[0].size == 25
    assert kinds(changes)["region"] == "rename" and kinds(changes)["hierid"] == "renamed"


def test_unknown_names_are_reported() -> None:
    _, _, problems = apply_transform(X, Transform(reduce=["gcm"]))
    assert problems and "'gcm'" in problems[0] and "region, year, batch" in problems[0]
    _, _, problems = apply_transform(X, Transform(introduce=["year"]))
    assert problems and "already a dimension" in problems[0]


def test_flow_resolution(aggregation: dt.Flow) -> None:
    model = aggregation.model()
    assert model.mode == "concept"
    assert model.node("apply").dim_names == ("gid_1", "year", "batch", "gcm", "rcp")
    assert model.node("aggregated").dim_names == ("gid_1", "year", "batch", "gcm", "rcp")
    assert model.node("out").dim_names == ("gid_1", "rcp", "window", "quantile")
    assert model.node("leaves").dim("hierid").size == 24378  # flow-wide size
    assert model.node("leaves").dim("year").size is None  # unknown stays unknown
    assert model.node("out").dim("quantile").size == 3
    assert model.main_path == ("leaves", "apply", "aggregated", "stats", "out")
    assert [n.rank for n in model.nodes] == [0, 0, 1, 2, 3, 4]
    assert model.node("apply").inputs == ("leaves", "weights")


def test_roles_and_shades(aggregation: dt.Flow) -> None:
    model = aggregation.model()
    assert model.dim("hierid").role == "spatial"
    assert model.dim("gid_1").role == "target"
    assert (model.dim("batch").shade, model.dim("gcm").shade) == (0, 1)  # one family, two shades
    assert model.dim("hierid").label == "impact region"


def test_role_map_can_be_overridden() -> None:
    raw = aggregation_dict()
    raw["roles"] = {"gcm": "scenario"}
    raw["dimensions"]["year"] = {"role": "other"}
    model = resolve(from_dict(raw))
    assert model.dim("gcm").role == "scenario" and model.dim("year").role == "other"


def test_groups_and_alternatives() -> None:
    raw = aggregation_dict()
    raw["nodes"].insert(
        3,
        {
            "id": "apply_mean",
            "kind": "op",
            "inputs": ["leaves", "weights"],
            "transform": {"contract": {"hierid": "gid_1"}},
        },
    )
    raw["edges"] = [{"source": "apply_mean", "target": "aggregated"}]
    raw["groups"].append({"id": "kind", "kind": "one_of", "members": ["apply", "apply_mean"]})
    model = resolve(from_dict(raw))
    group = model.group("kind")
    assert group.default == "apply"  # first member unless stated
    assert [n.id for n in model.alternatives("apply")] == ["apply_mean"]
    assert model.is_default("apply") and not model.is_default("apply_mean")
    assert "apply_mean" not in model.main_path
    assert model.groups_of("apply", "stage")[0].id == "s1"


def test_declared_output_must_match_the_transform() -> None:
    raw = aggregation_dict()
    raw["nodes"][3]["dims"] = ["gid_1", "year"]
    with pytest.raises(SpecError, match="node 'aggregated': declared dims"):
        resolve(from_dict(raw))
    model = resolve(from_dict(raw), strict=False)
    assert any(i.severity == "error" and i.node == "aggregated" for i in model.issues)


def test_transform_must_name_input_dims() -> None:
    raw = aggregation_dict()
    raw["nodes"][4]["transform"]["reduce"] = ["year", "simulation"]
    with pytest.raises(SpecError, match="node 'stats': transform.reduce names 'simulation'"):
        resolve(from_dict(raw))


def test_unknown_transform_lets_the_declared_output_win() -> None:
    raw = aggregation_dict()
    raw["nodes"][2]["transform"] = {"unknown": True}
    raw["nodes"][3]["dims"] = ["gid_1", "year", "batch", "gcm", "rcp"]
    model = resolve(from_dict(raw))
    assert model.node("apply").dims is None
    assert model.node("aggregated").dim_names == ("gid_1", "year", "batch", "gcm", "rcp")


def test_binding_sets_sizes_and_propagates(aggregation: dt.Flow) -> None:
    leaves = BoundData(
        format="ZARR",
        name="leaves_synthetic.zarr",
        sizes={"hierid": 200, "year": 30, "batch": 15, "gcm": 4, "rcp": 2},
        chunks={"hierid": 100, "year": 30, "batch": 15, "gcm": 1, "rcp": 1},
        dtype="float32",
    )
    aggregation.bind("leaves", leaves)
    model = aggregation.model()
    assert model.mode == "inspect"
    assert model.node("leaves").dim("hierid").size == 200
    assert model.node("leaves").dim("hierid").origin == "bound"
    assert model.node("aggregated").dim("batch").size == 15  # propagated through the op
    labels = [c.label for c in model.node("leaves").checks]
    assert "dimensions match the file" in labels
    assert "hierid: 200 in the file, 24,378 declared" in labels
    assert model.node("leaves").status == "warn"
    assert aggregation.model(mode="concept").node("leaves").dim("hierid").size == 24378


def test_binding_reports_missing_and_extra_dimensions(aggregation: dt.Flow) -> None:
    aggregation.bind(
        "leaves",
        BoundData("NETCDF", "x.nc", sizes={"region": 5, "year": 3}),
        rename={"region": "hierid"},
    )
    node = aggregation.model().node("leaves")
    assert node.dim("hierid").size == 5 and node.dim("batch").size is None
    labels = " | ".join(c.label for c in node.checks)
    assert "not in the file: batch, gcm, rcp" in labels


def test_a_file_in_another_format_than_declared_is_a_warning() -> None:
    def flow(declared: str) -> dt.Flow:
        f = dt.Flow("format check")
        f.data("table", dims=["year"], format=declared)
        return f

    bound = BoundData("NETCDF", "table.nc", sizes={"year": 3})
    other = flow("parquet").bind("table", bound).model().node("table")
    assert "format: NETCDF in the file, parquet declared" in [c.label for c in other.checks]
    assert other.status == "warn"
    for same in ("netcdf", "nc4", "NetCDF"):
        node = flow(same).bind("table", bound).model().node("table")
        assert not [c for c in node.checks if c.label.startswith("format:")]
        assert node.status == "ok"


def test_the_format_check_runs_for_every_bound_node_that_declares_a_format() -> None:
    f = dt.Flow("format check on several nodes")
    f.data("first", dims=["year"], format="parquet")
    f.data("second", dims=["year"], format="parquet")
    f.data("unbound", dims=["year"], format="parquet")
    f.bind("first", BoundData("CSV", "first.csv", sizes={"year": 3}))
    f.bind("second", BoundData("NETCDF", "second.nc", sizes={"year": 3}))
    f.check("a file exists", True, node="unbound", detail="unbound.csv")  # a check is no binding
    model = f.model()
    for node_id, found in (("first", "CSV"), ("second", "NETCDF")):
        labels = [c.label for c in model.node(node_id).checks]
        assert f"format: {found} in the file, parquet declared" in labels
    assert not [c for c in model.node("unbound").checks if c.label.startswith("format:")]


def test_weight_checks_from_a_sparse_matrix(aggregation: dt.Flow) -> None:
    coo = {
        "source": "hierid",
        "target": "gid_1",
        "n_source": 200,
        "n_target": 12,
        "nnz": 260,
        "normalization": "per_source",
        "checked": 200,
        "sums_ok": 200,
    }
    aggregation.bind(
        "weights",
        BoundData("NETCDF", "w.nc", sizes={"hierid": 200, "gid_1": 12}, extra={"coo": coo}),
    )
    checks = {c.label: c.status for c in aggregation.model().node("weights").checks}
    assert checks["normalization is per_source"] == "ok"
    assert checks["Σₐ W[r,a] = 1 for 200/200 sources"] == "ok"


def test_user_checks_and_statuses(aggregation: dt.Flow) -> None:
    aggregation.check("data_version = source_version", True, node="weights")
    aggregation.check("output already exists", "warn", node="out")
    aggregation.check("coverage", None)
    model = aggregation.model()
    assert model.mode == "inspect"
    assert model.node("weights").status == "ok" and model.node("out").status == "warn"
    assert model.status == "warn"
    assert Check("coverage", "unknown") in model.checks
    with pytest.raises(SpecError, match="unknown node 'ghost'"):
        resolve(aggregation.spec, checks=[Check("x", "ok", "ghost")])


def test_only_data_nodes_can_be_bound(aggregation: dt.Flow) -> None:
    aggregation.bind("apply", BoundData("CSV", "x.csv"))
    with pytest.raises(SpecError, match="only data and external nodes can be bound"):
        aggregation.model()


def test_variant_set_resolution(variants: dt.VariantSet) -> None:
    model = variants.model()
    assert model.baseline == "standard"
    standard, quantreg = model.variants
    assert [d.name for d in standard.dims_at("reduced")] == ["year"]
    assert [d.name for d in quantreg.dims_at("reduced")] == ["batch", "year"]
    assert [n.id for n in standard.stage_ops["reduced"]] == ["mean"]
    assert quantreg.stage_ops["reduced"] == ()
    assert [n.id for n in quantreg.stage_ops["coef"]] == ["fit"]
    assert model.added("quantreg", "reduced") == ("batch",)
    assert model.added("quantreg", "coef") == ("q",)
    assert model.removed("quantreg", "coef") == ()
    assert [n.id for n in model.skipped("quantreg", "reduced")] == ["mean"]
    assert [d.name for d in model.dims] == ["batch", "year", "q"]
    assert variants.flow("quantreg").model().node("coef").dim_names == ("year", "q")
    assert resolve_variants(variants.spec).variant("standard").label == "Standard"


def test_shades_agree_across_variants() -> None:
    """A dimension keeps its shade in every variant, whatever the order of its nodes."""
    raw = {
        "kind": "variants",
        "id": "shades",
        "title": "Shades",
        "stages": [{"id": "input"}],
        "variants": [
            {"id": "a", "nodes": [{"id": "x", "stage": "input", "dims": ["gcm", "batch"]}]},
            {"id": "b", "nodes": [{"id": "x", "stage": "input", "dims": ["batch", "gcm"]}]},
        ],
    }
    model = resolve_variants(from_dict(raw))
    shades = [{d.name: d.shade for d in v.model.node("x").dims or ()} for v in model.variants]
    assert shades[0] == shades[1] == {"gcm": 0, "batch": 1}
    assert {d.name: d.shade for d in model.dims} == {"gcm": 0, "batch": 1}


def test_unused_declared_dimensions_are_not_lanes() -> None:
    raw = aggregation_dict()
    raw["dimensions"]["never_used"] = {"size": 3}
    model = resolve(from_dict(raw))
    assert "never_used" not in [d.name for d in model.dims]


def test_rename_onto_an_existing_name_is_an_error() -> None:
    _, _, problems = apply_transform(X, Transform(rename={"region": "year"}))
    assert problems and "already a dimension" in problems[0]


def test_reference_edges_do_not_order_the_graph() -> None:
    raw = aggregation_dict()
    raw["edges"] = [{"source": "out", "target": "leaves", "kind": "reference"}]
    model = resolve(from_dict(raw))  # a backward reference is not a cycle
    assert model.node("leaves").rank == 0 and model.node("leaves").inputs == ()
    assert [e.kind for e in model.edges].count("reference") == 1


def test_external_nodes_do_not_inherit_the_dimensions_of_their_inputs() -> None:
    raw = {
        "id": "ext",
        "title": "External",
        "nodes": [
            {"id": "a", "dims": ["x", "y"]},
            {"id": "tool", "kind": "external", "inputs": ["a"]},
            {"id": "b", "dims": ["z"], "inputs": ["tool"]},
            {"id": "copy", "inputs": ["a"]},
        ],
    }
    model = resolve(from_dict(raw))
    assert model.node("tool").dims is None  # unknown, not (x, y)
    assert model.node("b").dim_names == ("z",)
    assert model.node("copy").dim_names == ("x", "y")  # a data node still inherits


# ---------------------------------------------------------------- years of different length


def _two_year_axes(select: bool) -> dict:
    """An op reads a series of 90 years and one of 283 years, and may select the years."""
    transform: dict = {"select": {"year": list(range(2018, 2100))}} if select else {}
    return {
        "schema_version": "0.3",
        "kind": "flow",
        "id": "years",
        "title": "Years",
        "dimensions": {"year": {"role": "time"}, "ssp": {}},
        "nodes": [
            {"id": "a", "kind": "data", "dims": ["ssp", "year"], "sizes": {"year": 90}},
            {"id": "b", "kind": "data", "dims": ["ssp", "year"], "sizes": {"year": 283}},
            {"id": "both", "kind": "op", "transform": transform},
            {"id": "out", "kind": "data"},
        ],
        "edges": [
            {"source": "a", "target": "both"},
            {"source": "b", "target": "both"},
            {"source": "both", "target": "out"},
        ],
    }


def test_inputs_of_two_year_lengths_warn_unless_the_step_selects_the_years() -> None:
    warned = resolve(from_dict(_two_year_axes(select=False))).issues
    assert [i.node for i in warned] == ["both"]
    assert "inputs disagree on the size of 'year' (90 and 283)" in warned[0].message
    assert resolve(from_dict(_two_year_axes(select=True))).issues == ()


def test_a_selection_of_another_dimension_does_not_hide_the_warning() -> None:
    raw = _two_year_axes(select=False)
    raw["nodes"][2]["transform"] = {"select": {"ssp": ["SSP2"]}}
    assert any("disagree" in i.message for i in resolve(from_dict(raw)).issues)
