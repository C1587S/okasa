"""The optional spec fields of 0.3: validation at load, round trip, Flow keywords."""

from __future__ import annotations

from typing import Any

import pytest

import okasa as dt
from okasa.semantics import BoundData, resolve
from okasa.spec import DataNode, FlowSpec, OpNode, SpecError, dumps, from_dict, loads
from okasa.spec.models import ConfigRef, FormulaCases, VariableSpec


def _flow(*nodes: dict[str, Any], **doc: Any) -> FlowSpec:
    spec = from_dict({"id": "v03", "title": "Spec 0.3 (synthetic)", "nodes": list(nodes), **doc})
    assert isinstance(spec, FlowSpec)
    return spec


def _fails(match: str, *nodes: dict[str, Any], **doc: Any) -> str:
    with pytest.raises(SpecError, match=match) as info:
        _flow(*nodes, **doc)
    return str(info.value)


FULL: dict[str, Any] = {
    "dimensions": {"hierid": {"size": 24, "dtype": "str"}, "year": {"dtype": "int64"}},
    "symbols": [
        {"symbol": "\\eta", "label": "risk aversion", "value": 2},
        {"symbol": "t_0", "label": "pulse year"},
    ],
    "node_types": {"weights": {"icon": "geometric:sparse-matrix"}},
    "nodes": [
        {
            "id": "wts",
            "type": "weights",
            "dims": ["hierid", "GID_1"],
            "symbol": "W",
            "variables": {"weight": {"dtype": "float64", "units": "1", "label": "area weight"}},
            "normalization": "per_source",
            "concept": "sparse-matrix",
            "caveats": ["synthetic weights"],
            "config": [
                {
                    "file": "config.synthetic.toml",
                    "key": "weights.path",
                    "line": 4,
                    "value": "w.parquet",
                }
            ],
        },
        {
            "id": "tree",
            "dims": ["hierid", "year"],
            "variables": ["value"],
            "view": {"icon": "table"},
        },
        {
            "id": "apply",
            "kind": "op",
            "inputs": [{"source": "tree", "port": "values"}, {"source": "wts", "port": "weights"}],
            "transform": {"contract": {"hierid": "GID_1"}},
            "symbol": "S^{\\omega}_{q;\\,b,g}\\circ\\operatorname{mean}_{t\\in w}",
            "formula": {
                "lhs": "y_{a}",
                "cases": [
                    {"value": "\\sum_r W_{r,a} x_r", "when": "extensive"},
                    {"value": "\\sum_r w_{r,a} x_r", "when": "intensive"},
                ],
            },
            "needs": ["\\sum_a W_{r,a} = 1"],
            "needs_normalization": "per_source",
            "config": [
                {"file": "run.call.yaml", "key": "kind", "value": "extensive", "argument": True}
            ],
        },
        {"id": "out", "inputs": ["apply"], "dims": ["GID_1", "year"]},
    ],
    "layout_hints": {
        "arrange": "force",
        "direction": "LR",
        "force": {"seed": 7, "charge": -300, "link": 120, "collide": 1.0},
        "positions": {"wts": [420, 80], "apply": [700, 300]},
    },
}


def test_full_03_spec_round_trips() -> None:
    spec = _flow(**FULL)
    assert spec.schema_version == "0.3"
    for fmt in ("yaml", "json"):
        text = dumps(spec, fmt)
        assert loads(text, fmt) == spec
        assert dumps(loads(text, fmt), fmt) == text


def test_full_03_spec_fields() -> None:
    spec = _flow(**FULL)
    wts = spec.node("wts")
    assert isinstance(wts, DataNode)
    assert wts.symbol == "W" and wts.concept == "sparse-matrix"
    assert wts.variables == {
        "weight": VariableSpec(dtype="float64", units="1", label="area weight")
    }
    assert wts.config[0] == ConfigRef(
        file="config.synthetic.toml", key="weights.path", line=4, value="w.parquet"
    )
    assert spec.dimensions["year"].dtype == "int64"
    assert spec.node_types["weights"].icon == "geometric:sparse-matrix"
    assert [s.value for s in spec.symbols] == ["2", None]
    apply = spec.node("apply")
    assert isinstance(apply, OpNode)
    assert isinstance(apply.formula, FormulaCases)
    assert apply.needs_normalization == "per_source"
    assert apply.config[0].argument is True
    assert spec.layout_hints is not None and spec.layout_hints.positions["wts"] == (420.0, 80.0)


def test_variables_list_saves_as_list() -> None:
    spec = _flow({"id": "x", "dims": ["a"], "variables": ["v", "w"]})
    assert spec.node("x").variables == {"v": VariableSpec(), "w": VariableSpec()}  # type: ignore[union-attr]
    assert "variables: [v, w]" in dumps(spec)


def test_variables_map_with_empty_entry() -> None:
    spec = _flow({"id": "x", "variables": {"v": None, "w": {"units": "K"}}})
    assert dumps(loads(dumps(spec))) == dumps(spec)


def test_v02_spec_text_is_unchanged_by_new_defaults() -> None:
    spec = _flow({"id": "x", "dims": ["a"]}, {"id": "f", "kind": "op", "inputs": ["x"]})
    text = dumps(spec)
    for name in ("variables", "caveats", "config", "concept", "needs", "symbols", "layout_hints"):
        assert name not in text


def test_var_dim_clash_is_error() -> None:
    text = _fails("both a dimension and a variable", {"id": "x", "dims": ["a"], "variables": ["a"]})
    assert "'a'" in text and "Rename the variable" in text


def test_variable_listed_twice() -> None:
    _fails("'v' is listed twice", {"id": "x", "variables": ["v", "v"]})


def test_variable_name_checked() -> None:
    _fails("'1v' is not a valid name", {"id": "x", "variables": ["1v"]})


def test_variables_on_external() -> None:
    spec = _flow(
        {"id": "e", "kind": "external", "dims": ["t"], "variables": ["gmst"], "symbol": "T"}
    )
    assert list(spec.node("e").variables) == ["gmst"]  # type: ignore[union-attr]


@pytest.mark.parametrize("ref", ["raster", "geometric:raster", "a-1:b-2", "x9"])
def test_icon_reference_ok(ref: str) -> None:
    spec = _flow({"id": "x", "view": {"icon": ref}}, node_types={"t": {"icon": ref}})
    assert spec.node("x").view.icon == ref  # type: ignore[union-attr]


@pytest.mark.parametrize("ref", ["Raster", "geo:", ":raster", "a:b:c", "-x", "a_b", "a b"])
def test_icon_reference_refused(ref: str) -> None:
    text = _fails("is not an icon reference", {"id": "x", "view": {"icon": ref}})
    assert "'pack:id'" in text
    _fails("node type icon", node_types={"t": {"icon": ref}})


@pytest.mark.parametrize("concept", ["Raster", "sparse_matrix", "geometric:raster", "-x"])
def test_concept_refused(concept: str) -> None:
    _fails("is not a vocabulary id", {"id": "x", "concept": concept})


def test_concept_on_every_kind() -> None:
    spec = _flow(
        {"id": "x", "concept": "raster"},
        {"id": "f", "kind": "op", "concept": "contract"},
        {"id": "e", "kind": "external", "concept": "archive"},
    )
    assert [n.concept for n in spec.nodes] == ["raster", "contract", "archive"]


def test_formula_forms() -> None:
    spec = _flow(
        {"id": "a", "kind": "op", "formula": "y = x"},
        {"id": "b", "kind": "op", "formula": ["y = x", "z = y"]},
        {
            "id": "c",
            "kind": "op",
            "formula": {"lhs": "y", "cases": [{"value": "1", "when": "x > 0"}]},
        },
    )
    lines = [n.formula_lines for n in spec.nodes if isinstance(n, OpNode)]
    assert lines == [("y = x",), ("y = x", "z = y"), ("y = 1, x > 0",)]


@pytest.mark.parametrize(
    "formula,match",
    [
        (3, "formula must be text, a list of text or {lhs, cases}"),
        ({"lhs": "y", "cases": []}, "formula.cases: List should have at least 1 item"),
        ({"cases": [{"value": "1", "when": "x"}]}, "formula.lhs: Field required"),
        ({"lhs": "y", "cases": [{"value": "1"}]}, r"formula.cases\[0\].when: Field required"),
        ({"lhs": "y", "cases": [{"value": "1", "when": "x", "if": "z"}]}, "Extra inputs"),
        (["ok", 3], r"formula\[1\]: Input should be a valid string"),
    ],
)
def test_formula_errors_name_one_form(formula: Any, match: str) -> None:
    text = _fails(match, {"id": "f", "kind": "op", "formula": formula})
    assert "formula_" not in text  # the form tag is not a field
    assert text.count("\n  ") == 1  # one problem, not one per form


def test_op_symbol_limit_is_120() -> None:
    _flow({"id": "f", "kind": "op", "symbol": "S" * 120})
    _fails("at most 120 characters", {"id": "f", "kind": "op", "symbol": "S" * 121})
    _fails("at most 120 characters", {"id": "x", "symbol": "W" * 121})


@pytest.mark.parametrize("field", ["needs", "caveats"])
def test_lines_are_one_line_each(field: str) -> None:
    kind = {"kind": "op"} if field == "needs" else {}
    _fails("holds a line break", {"id": "f", **kind, field: ["a\nb"]})
    _fails("at least 1 character", {"id": "f", **kind, field: [""]})


def test_needs_normalization_values() -> None:
    text = _fails("needs_normalization", {"id": "f", "kind": "op", "needs_normalization": "rows"})
    assert "'per_source' or 'per_destination'" in text
    _fails("Extra inputs", {"id": "x", "needs_normalization": "per_source"})  # operations only


@pytest.mark.parametrize(
    "record,match",
    [
        ({"key": "a.b"}, "file: Field required"),
        ({"file": "c.toml"}, "key: Field required"),
        ({"file": "c.toml", "key": "a..b"}, "is not a dotted key path"),
        ({"file": "c.toml", "key": " a"}, "is not a dotted key path"),
        ({"file": "c.toml", "key": "a", "line": 0}, "greater than or equal to 1"),
        ({"file": "c.toml", "key": "a", "value": "x" * 201}, "at most 200 characters"),
        ({"file": "c.toml", "key": "a", "dim": "1q"}, "not a valid dimension name"),
        ({"file": "c.toml", "key": "a", "colour": "red"}, "Extra inputs"),
    ],
)
def test_config_record_checked(record: dict[str, Any], match: str) -> None:
    _fails(match, {"id": "x", "config": [record]})


def test_config_value_scalars_become_text() -> None:
    spec = _flow(
        {
            "id": "x",
            "config": [
                {"file": "c.toml", "key": "a", "value": 0.5},
                {"file": "c.toml", "key": "b", "value": True},
                {"file": "c.toml", "key": "c", "value": 3},
            ],
        }
    )
    assert [c.value for c in spec.node("x").config] == ["0.5", "true", "3"]


def test_symbols_checked() -> None:
    _fails(
        "'a' is listed twice",
        symbols=[{"symbol": "a", "label": "x"}, {"symbol": "a", "label": "y"}],
    )
    _fails("label: Field required", symbols=[{"symbol": "a"}])


def test_layout_hints_checked() -> None:
    text = _fails(
        "layout_hints.positions names unknown node 'ghost'",
        {"id": "x"},
        layout_hints={"positions": {"ghost": [1, 2]}},
    )
    assert "Nodes: x" in text
    _fails("finite number", {"id": "x"}, layout_hints={"positions": {"x": [float("nan"), 2]}})
    _fails(
        "'layered', 'force', 'radial' or 'manual'", {"id": "x"}, layout_hints={"arrange": "grid"}
    )
    _fails("'LR' or 'TB'", {"id": "x"}, layout_hints={"direction": "RL"})


def test_flow_keywords_icon_and_concept() -> None:
    flow = dt.Flow("Synthetic storm ensemble")
    storms = flow.data("storms", dims=["storm", "time"], icon="storms:storm")
    grid = flow.data("grid", dims=["lat", "lon"], concept="raster", view={"shape": "card"})
    peak = flow.op("peak", [storms], reduce="time", concept="reduce", icon="reduce",
                   needs=["storm \\in S"], needs_normalization="per_source", caveats=["synthetic"],
                   formula=["p = \\max_t s"])  # fmt: skip
    ext = flow.external("service", [peak], dims=["storm"], icon="archive", symbol="F",
                        variables=["surge"])  # fmt: skip
    spec = flow.spec
    assert spec.node(storms).view.icon == "storms:storm"  # type: ignore[union-attr]
    view = spec.node(grid).view
    assert view is not None and (view.shape, view.icon) == ("card", None)
    assert spec.node(grid).concept == "raster"
    op = spec.node(peak)
    assert isinstance(op, OpNode)
    assert (op.concept, op.view.icon if op.view else None) == ("reduce", "reduce")
    assert op.needs == ["storm \\in S"] and op.caveats == ["synthetic"]
    assert spec.node(ext).symbol == "F"  # type: ignore[union-attr]
    assert spec.schema_version == "0.3"


def test_flow_icon_merges_into_view_hints() -> None:
    flow = dt.Flow("Icons (synthetic)")
    node = flow.data("x", view=dt.spec.ViewHints(glyph="matrix"), icon="sparse-matrix")
    view = flow.spec.node(node).view
    assert view is not None and (view.glyph, view.icon) == ("matrix", "sparse-matrix")


def test_flow_bad_icon_names_the_node() -> None:
    flow = dt.Flow("Icons (synthetic)")
    with pytest.raises(SpecError, match="node 'x': view.icon: .*'Bad' is not an icon reference"):
        flow.data("x", icon="Bad")


def test_flow_symbols_keyword() -> None:
    flow = dt.Flow("Symbols (synthetic)", symbols=[{"symbol": "\\kappa", "label": "kappa"}])
    flow.data("x")
    assert flow.spec.symbols[0].symbol == "\\kappa"
    assert flow.spec.schema_version == "0.3"


def test_flow_dimension_dtype() -> None:
    flow = dt.Flow("Dtypes (synthetic)")
    flow.dimension("year", 20, dtype="int64")
    flow.data("x", dims=["year"])
    assert flow.spec.dimensions["year"].dtype == "int64"


# ------------------------------------------------------------ size_source

#: A synthetic flow: a size stated in a README, carried through a mean over years.
SOURCED: dict[str, Any] = {
    "dimensions": {
        "region": {"size": 24, "size_source": "README.md:110", "symbol": "r"},
        "year": 30,
    },
    "nodes": [
        {"id": "tree", "dims": ["region", "year"]},
        {"id": "mean", "kind": "op", "inputs": ["tree"], "transform": {"reduce": ["year"]}},
        {"id": "out", "inputs": ["mean"], "dims": ["region"]},
        {"id": "pick", "kind": "op", "inputs": ["out"], "transform": {"select": {"region": ["a"]}}},
        {
            "id": "renamed",
            "kind": "op",
            "inputs": ["tree"],
            "transform": {"rename": {"region": "r2"}},
        },
    ],
}


def _dims(model: Any, node: str) -> dict[str, tuple[int | None, str | None]]:
    return {d.name: (d.size, d.size_source) for d in model.node(node).dims or ()}


def test_size_source_round_trips_and_saves_after_size() -> None:
    spec = _flow(**SOURCED)
    assert spec.dimensions["region"].size_source == "README.md:110"
    text = dumps(spec)
    assert "region: {size: 24, symbol: r, size_source: 'README.md:110'}" in text
    assert loads(text) == spec
    assert "size_source" not in dumps(_flow({"id": "x", "dims": ["a"]}, dimensions={"a": 3}))


def test_size_source_needs_a_size() -> None:
    text = _fails(
        "size_source 'README.md:110' needs a size",
        dimensions={"a": {"size_source": "README.md:110"}},
    )
    assert "Set size, or remove size_source" in text
    assert "dimensions.a" in text  # the error names the dimension
    _fails("holds a line break", dimensions={"a": {"size": 2, "size_source": "a\nb"}})
    _fails("at least 1 character", dimensions={"a": {"size": 2, "size_source": ""}})


def test_size_source_is_carried_while_the_size_propagates() -> None:
    model = dt.Flow.from_spec(_flow(**SOURCED)).model()
    assert _dims(model, "tree") == {"region": (24, "README.md:110"), "year": (30, None)}
    assert _dims(model, "mean") == {"region": (24, "README.md:110")}
    assert _dims(model, "out") == {"region": (24, "README.md:110")}
    assert _dims(model, "renamed")["r2"] == (24, "README.md:110")
    assert _dims(model, "pick") == {"region": (1, None)}  # a selection sets another size
    flow = {d.name: (d.size, d.size_source) for d in model.dims}
    assert flow["region"] == (None, None)  # two sizes in the flow: no flow-wide size
    model = dt.Flow.from_spec(_flow(**_unpicked())).model()
    flow = {d.name: (d.size, d.size_source) for d in model.dims}
    assert flow["region"] == (24, "README.md:110") and flow["year"] == (30, None)


def _unpicked() -> dict[str, Any]:
    """SOURCED without the selection, so the flow has one size of region."""
    return {**SOURCED, "nodes": [n for n in SOURCED["nodes"] if n["id"] != "pick"]}


def test_size_source_is_dropped_when_a_node_states_or_reads_the_size() -> None:
    raw = _unpicked()
    raw["nodes"] = [{**raw["nodes"][0], "sizes": {"region": 24}}, *raw["nodes"][1:]]
    model = dt.Flow.from_spec(_flow(**raw)).model()
    assert _dims(model, "tree")["region"] == (24, None)  # declared on the node
    assert _dims(model, "out")["region"] == (24, None)
    assert {d.name: d.size for d in model.dims}["region"] == 24
    assert {d.name: d.size_source for d in model.dims}["region"] is None
    bound = {"tree": BoundData(format="NETCDF", name="tree.nc", sizes={"region": 24, "year": 30})}
    model = resolve(_flow(**_unpicked()), bound)
    assert _dims(model, "tree")["region"] == (24, None)  # read from the file
    assert _dims(model, "out")["region"] == (24, None)
    assert {d.name: d.size_source for d in model.dims}["region"] is None


def test_flow_dimension_size_source() -> None:
    flow = dt.Flow("Sizes (synthetic)")
    flow.dimension("region", 24, size_source="README.md:110")
    flow.data("x", dims=["region"])
    assert flow.spec.dimensions["region"].size_source == "README.md:110"
    assert flow.spec.schema_version == "0.3"
