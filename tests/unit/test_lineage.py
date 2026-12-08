"""Lineage: rows on nodes, links across edges, tracks through the flow."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

import okasa as dt
from okasa.semantics import Check, SemanticModel, VariantSetModel, resolve
from okasa.spec import FlowSpec, SpecError, from_dict
from tests.unit.v02_copies import example_spec

ROOT = Path(__file__).resolve().parents[2]
EXAMPLES = sorted(p.parent.name for p in (ROOT / "examples").glob("*/spec.yaml"))
#: The tables describe the v0.2 example, so these tests read its frozen
#: copy. The 0.3 example is tested in tests/integration/test_example_specs.py.
CIL = example_spec("cil_regionalization")


def _model(path: Path) -> SemanticModel:
    model = dt.load(path).model()
    assert isinstance(model, SemanticModel)
    return model


def _flow_models(name: str) -> list[SemanticModel]:
    model = dt.load(ROOT / "examples" / name / "spec.yaml").model()
    if isinstance(model, VariantSetModel):
        return [v.model for v in model.variants]
    assert isinstance(model, SemanticModel)
    return [model]


def _resolve(raw: dict[str, Any], *, strict: bool = True) -> SemanticModel:
    spec = from_dict({"schema_version": "0.3", "id": "t", "title": "Lineage (synthetic)", **raw})
    assert isinstance(spec, FlowSpec)
    return resolve(spec, strict=strict)


def _cil_raw() -> dict[str, Any]:
    raw: dict[str, Any] = yaml.safe_load(CIL.read_text(encoding="utf-8"))
    raw["schema_version"] = "0.3"
    return raw


def _node(raw: dict[str, Any], node_id: str) -> dict[str, Any]:
    return next(n for n in raw["nodes"] if n["id"] == node_id)


def _cil_with(**fields: dict[str, Any]) -> SemanticModel:
    raw = _cil_raw()
    for node_id, extra in fields.items():
        _node(raw, node_id).update(extra)
    spec = from_dict(raw)
    assert isinstance(spec, FlowSpec)
    return resolve(spec)


# ---------------------------------------------------------------- rows


def test_variant_row_ids_prefixed() -> None:
    model = dt.load(example_spec("orders.variants")).model()
    assert isinstance(model, VariantSetModel)
    for variant in model.variants:
        for node in variant.model.nodes:
            for row in node.rows:
                assert row.id == f"{variant.id}/{node.id}#{row.name}"
        for edge in variant.model.edges:
            for link in edge.links:
                assert link.id == f"{variant.id}/{edge.key}#{link.source.rpartition('#')[2]}"
                assert link.edge == edge.key
                assert link.source.startswith(f"{variant.id}/")
        for track in variant.model.tracks:
            assert all(r.startswith(f"{variant.id}/") for r in track.rows)
    ids = [r.id for v in model.variants for n in v.model.nodes for r in n.rows]
    assert len(ids) == len(set(ids))


@pytest.mark.parametrize("name", EXAMPLES)
def test_op_rows_are_output_dims(name: str) -> None:
    for model in _flow_models(name):
        for node in model.nodes:
            dims = tuple(r.name for r in node.rows if r.kind == "dim")
            assert dims == node.dim_names, node.id


def test_var_dim_clash_is_error() -> None:
    with pytest.raises(SpecError, match="both a dimension and a variable"):
        _resolve({"nodes": [{"id": "x", "dims": ["a"], "variables": ["a"]}]})
    flow = {
        "nodes": [
            {"id": "x", "dims": ["a"]},
            {"id": "f", "kind": "op", "inputs": ["x"]},
            {"id": "y", "inputs": ["f"], "variables": ["a"]},  # dims come from f
        ]
    }
    with pytest.raises(SpecError, match="variable 'a' has the name of one of its dimensions"):
        _resolve(flow)
    model = _resolve(flow, strict=False)
    assert [r.id for r in model.node("y").rows] == ["y#a"]
    assert model.row("y#a").kind == "dim"


def test_external_rows() -> None:
    model = _resolve(
        {
            "nodes": [
                {"id": "x", "dims": ["a", "b"]},
                {"id": "e", "kind": "external", "inputs": ["x"], "dims": ["a", "c"]},
                {"id": "s", "kind": "external", "dims": ["a"]},
            ]
        }
    )
    assert [(r.name, r.change) for r in model.node("e").rows] == [("a", "pass"), ("c", "unknown")]
    assert model.row("s#a").change == "source"


# ---------------------------------------------------------------- links


def _step(transform: dict[str, Any]) -> SemanticModel:
    return _resolve(
        {
            "nodes": [
                {"id": "x", "dims": ["r", "t", "batch"]},
                {"id": "f", "kind": "op", "inputs": ["x"], "transform": transform},
                {"id": "y", "inputs": ["f"]},
            ]
        }
    )


def _kinds(model: SemanticModel, edge: str = "x->f") -> dict[str, tuple[str, str | None]]:
    return {k.source.rpartition("#")[2]: (k.kind, k.target) for k in model.edge(edge).links}


LINK_STEPS: list[tuple[str, dict[str, Any], dict[str, tuple[str, str | None]]]] = [
    (
        "contract",
        {"contract": {"r": "a"}},
        {"r": ("contract", "f#a"), "t": ("pass", "f#t"), "batch": ("pass", "f#batch")},
    ),
    ("reduce", {"reduce": ["t"]}, {"r": ("pass", "f#r"), "t": ("reduce", None)}),
    ("keepdims", {"reduce": ["t"], "keepdims": True}, {"t": ("reduce", "f#t")}),
    ("select list", {"select": {"t": [2020, 2030]}}, {"t": ("select", "f#t")}),
    ("select label", {"select": {"t": 2020}}, {"t": ("select", None)}),
    ("rename", {"rename": {"t": "year"}}, {"t": ("rename", "f#year"), "r": ("pass", "f#r")}),
    (
        "unknown transform",
        {"unknown": True},
        {"r": ("unknown", None), "t": ("unknown", None), "batch": ("unknown", None)},
    ),
    (
        "quantiles",
        {"reduce": ["batch"], "quantiles": [0.05, 0.5, 0.95]},
        {"batch": ("reduce", None), "t": ("pass", "f#t")},
    ),
]


@pytest.mark.parametrize("name,transform,expected", LINK_STEPS, ids=[s[0] for s in LINK_STEPS])
def test_link_kinds(
    name: str, transform: dict[str, Any], expected: dict[str, tuple[str, str | None]]
) -> None:
    model = _step(transform)
    kinds = _kinds(model)
    for source, want in expected.items():
        assert kinds[source] == want, source
    # out of the operation every row passes by name
    for link in model.edge("f->y").links:
        assert link.kind == "pass"
        assert link.target == f"y#{link.source.rpartition('#')[2]}"


def test_step_rows() -> None:
    assert _step({"contract": {"r": "a"}}).row("f#a").change == "contract"
    keep = _step({"reduce": ["t"], "keepdims": True}).row("f#t")
    assert (keep.change, keep.size) == ("reduce", 1)
    picked = _step({"select": {"t": [2020, 2030]}}).row("f#t")
    assert (picked.change, picked.labels, picked.size) == ("select", ("2020", "2030"), 2)
    assert _step({"rename": {"t": "year"}}).row("f#year").change == "rename"
    q = _step({"quantiles": [0.05, 0.5, 0.95]}).row("f#quantile")
    assert (q.change, q.labels, q.size) == ("introduce", ("0.05", "0.5", "0.95"), 3)
    assert _step({"introduce": ["member"]}).row("f#member").change == "introduce"
    assert _step({"unknown": True}).node("f").rows == ()


def test_long_label_sets_are_not_carried() -> None:
    model = _step({"select": {"t": list(range(51))}})
    assert model.row("f#t").labels is None
    assert _step({"select": {"t": list(range(50))}}).row("f#t").labels is not None


def test_link_crosses_one_edge() -> None:
    for name in EXAMPLES:
        for model in _flow_models(name):
            for edge in model.edges:
                for link in edge.links:
                    assert link.edge == edge.key
                    assert model.row(link.source).node == edge.source
                    if link.target is not None:
                        assert model.row(link.target).node == edge.target
                    assert model.link(link.id) is link


def test_no_links_on_control_or_reference() -> None:
    model = _resolve(
        {
            "nodes": [
                {"id": "x", "dims": ["a"]},
                {"id": "f", "kind": "op", "inputs": ["x"]},
                {"id": "g", "kind": "op"},
                {"id": "doc", "dims": ["a"]},
            ],
            "edges": [
                {"source": "f", "target": "g", "kind": "control", "dependency": "afterok"},
                {"source": "x", "target": "doc", "kind": "reference"},
            ],
        }
    )
    assert model.edge("f->g").links == ()
    assert model.edge("x->doc").links == ()
    assert len(model.edge("x->f").links) == 1


def test_external_pass_by_name_else_unknown() -> None:
    model = _resolve(
        {
            "nodes": [
                {"id": "x", "dims": ["a", "b"], "variables": ["v"]},
                {"id": "e", "kind": "external", "inputs": ["x"], "dims": ["a"], "variables": ["v"]},
            ]
        }
    )
    assert _kinds(model, "x->e") == {
        "a": ("pass", "e#a"),
        "b": ("unknown", None),
        "v": ("pass", "e#v"),
    }


def test_variable_links_into_an_operation() -> None:
    model = _resolve(
        {
            "nodes": [
                {"id": "x", "dims": ["a"], "variables": ["v", "w"]},
                {"id": "f", "kind": "op", "inputs": ["x"]},
                {"id": "y", "inputs": ["f"], "variables": ["v"]},
            ]
        }
    )
    assert _kinds(model) == {"a": ("pass", "f#a"), "v": ("pass", "f#v"), "w": ("unknown", None)}
    assert model.row("f#v").change == "pass"
    assert model.row("y#v").change == "pass"


# ---------------------------------------------------------------- tracks


def test_contraction_into_a_new_dimension_starts_there() -> None:
    model = _step({"contract": {"r": "a"}})
    track = model.track("dim:a")
    assert track.rows == ("f#a", "y#a")
    assert track.starts == ("f",)


def test_rename_closes_both_ways() -> None:
    model = _resolve(
        {
            "nodes": [
                {"id": "x", "dims": ["lat"]},
                {"id": "f", "kind": "op", "inputs": ["x"], "transform": {"rename": {"lat": "y"}}},
                {"id": "d", "inputs": ["f"]},
                {"id": "other", "dims": ["y"]},
            ]
        }
    )
    lat, y = model.track("dim:lat"), model.track("dim:y")
    assert lat.rows == y.rows == ("x#lat", "f#y", "d#y", "other#y")
    assert "x->f#lat" in y.links
    assert lat.starts == ("x", "other")
    assert lat.ends == ("d", "other")


def _labels_flow() -> SemanticModel:
    return _resolve(
        {
            "nodes": [
                {"id": "x", "dims": ["t"]},
                {
                    "id": "s1",
                    "kind": "op",
                    "inputs": ["x"],
                    "transform": {"select": {"t": [1, 2, 3]}},
                },
                {"id": "y", "inputs": ["s1"]},
                {"id": "copy", "kind": "op", "inputs": ["y"]},
                {"id": "z", "inputs": ["copy"]},
                {"id": "s2", "kind": "op", "inputs": ["z"], "transform": {"select": {"t": [1, 2]}}},
                {"id": "w", "inputs": ["s2"]},
            ]
        }
    )


def test_labels_track_stops_at_new_select() -> None:
    model = _labels_flow()
    first = model.track("labels:s1#t")
    assert first.rows == ("s1#t", "y#t", "copy#t", "z#t")
    assert first.starts == ("s1",)
    assert first.ends == ("s2",)  # the new select ends it
    assert "z->s2#t" in first.links
    second = model.track("labels:s2#t")
    assert second.rows == ("s2#t", "w#t")
    assert model.row("z#t").labels == ("1", "2", "3")
    assert model.row("w#t").labels == ("1", "2")
    assert [t.id for t in model.tracks if t.kind == "labels"] == ["labels:s1#t", "labels:s2#t"]


def test_quantile_levels_make_a_labels_track() -> None:
    model = _step({"reduce": ["batch"], "quantiles": [0.05, 0.95]})
    track = model.track("labels:f#quantile")
    assert track.rows == ("f#quantile", "y#quantile")
    assert (track.starts, track.ends) == (("f",), ("y",))
    assert model.row("y#quantile").labels == ("0.05", "0.95")
    assert track.summary == "labels of f#quantile · from f · to y · 2 nodes"


def _config_flow() -> SemanticModel:
    return _resolve(
        {
            "nodes": [
                {"id": "x", "dims": ["batch", "t"]},
                {
                    "id": "stats",
                    "kind": "op",
                    "inputs": ["x"],
                    "transform": {"reduce": ["batch"], "quantiles": [0.1, 0.9]},
                    "config": [
                        {
                            "file": "run.synthetic.toml",
                            "key": "stats.quantiles",
                            "line": 9,
                            "value": "[0.1, 0.9]",
                            "dim": "quantile",
                        },
                        {"file": "run.synthetic.toml", "key": "stats.method"},
                    ],
                },
                {"id": "out", "inputs": ["stats"]},
                {
                    "id": "pick",
                    "kind": "op",
                    "inputs": ["out"],
                    "transform": {"select": {"quantile": [0.9]}},
                },
                {"id": "last", "inputs": ["pick"]},
                {
                    "id": "mean",
                    "kind": "op",
                    "inputs": ["last"],
                    "transform": {"reduce": ["quantile"]},
                },
                {
                    "id": "end",
                    "inputs": ["mean"],
                    "config": [{"file": "f.toml", "key": "stats.method"}],
                },
            ]
        }
    )


def test_config_track_forward() -> None:
    model = _config_flow()
    track = model.track("config:stats.quantiles")
    assert (track.kind, track.name, track.label, track.role) == (
        "config",
        "stats.quantiles",
        "stats.quantiles",
        "statistic",
    )
    assert track.rows == ("stats#quantile", "out#quantile", "pick#quantile", "last#quantile")
    assert track.starts == ("stats",)
    assert track.ends == ("mean",)  # a reduction ends it
    assert model.node("stats").config[0].line == 9


def test_config_key_without_a_row_names_its_nodes() -> None:
    track = _config_flow().track("config:stats.method")
    assert track.rows == () and track.links == ()
    assert track.nodes == track.starts == track.ends == ("stats", "end")


def test_config_key_naming_a_missing_row_warns() -> None:
    model = _resolve(
        {
            "nodes": [
                {"id": "x", "dims": ["a"], "config": [{"file": "c.toml", "key": "k", "dim": "q"}]}
            ]
        }
    )
    assert [i.severity for i in model.issues] == ["warning"]
    assert "config key 'k' names row 'q', which the node does not have. Rows: a" in str(
        model.issues[0]
    )
    assert model.track("config:k").nodes == ("x",)


def test_tracks_deterministic_order() -> None:
    model = _config_flow()
    kinds = [t.kind for t in model.tracks]
    assert kinds == sorted(kinds, key=["dim", "var", "labels", "config"].index)
    assert [t.id for t in model.tracks if t.kind == "dim"] == [
        "dim:batch",
        "dim:t",
        "dim:quantile",
    ]
    assert [t.id for t in model.tracks if t.kind == "config"] == [
        "config:stats.quantiles",
        "config:stats.method",
    ]
    again = _config_flow()
    assert again.tracks == model.tracks
    assert [n.rows for n in again.nodes] == [n.rows for n in model.nodes]
    assert [e.links for e in again.edges] == [e.links for e in model.edges]


@pytest.mark.parametrize("name", EXAMPLES)
def test_examples_have_lineage_and_no_new_issues(name: str) -> None:
    for model in _flow_models(name):
        assert not [i for i in model.issues if "config key" in i.message or "variable" in i.message]
        rows = [r for n in model.nodes for r in n.rows]
        assert rows, name
        for track in model.tracks:
            assert track.rows and track.starts and track.ends
            assert set(track.starts) <= set(track.nodes) and set(track.ends) <= set(track.nodes)


# ---------------------------------------------------------------- lookups


# ---------------------------------------------------------------- checks


@pytest.fixture
def cil_needs() -> SemanticModel:
    """A copy of the cil spec where each apply operation states the weights it needs."""
    return _cil_with(
        apply={"needs_normalization": "per_source"},
        apply_intensive={"needs_normalization": "per_destination"},
        apply_ratio={"needs_normalization": "per_source"},
    )


def test_check_key() -> None:
    assert Check("x").key is None
    flow = dt.Flow("Checks (synthetic)")
    node = flow.data("x", dims=["a"])
    flow.check("kind 'extensive' needs per_source weights", False, node=node, key="data.kind")
    check = flow.model().checks[0]
    assert (check.node, check.key, check.status) == ("x", "data.kind", "fail")


def test_node_config_property() -> None:
    model = _config_flow()
    assert [c.key for c in model.node("stats").config] == ["stats.quantiles", "stats.method"]
    assert model.node("x").config == ()


# ---------------------------------------------------------------- invariants

DIMS = ["a", "b", "c", "d"]
VARS = ["u", "v"]

TRANSFORMS = st.one_of(
    st.just({}),
    st.sampled_from(DIMS).map(lambda d: {"reduce": [d]}),
    st.sampled_from(DIMS).map(lambda d: {"reduce": [d], "keepdims": True}),
    st.tuples(st.sampled_from(DIMS), st.sampled_from([*DIMS, "g"]))
    .filter(lambda p: p[0] != p[1])
    .map(lambda p: {"contract": {p[0]: p[1]}}),
    st.tuples(st.sampled_from(DIMS), st.sampled_from(["e", "f"])).map(
        lambda p: {"rename": {p[0]: p[1]}}
    ),
    st.sampled_from(DIMS).map(lambda d: {"select": {d: ["l1", "l2"]}}),
    st.sampled_from(DIMS).map(lambda d: {"select": {d: "l1"}}),
    st.just({"introduce": ["g"]}),
    st.just({"quantiles": [0.1, 0.9]}),
    st.just({"unknown": True}),
)


@st.composite
def random_flows(draw: st.DrawFn) -> dict[str, Any]:
    count = draw(st.integers(2, 8))
    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []
    for i in range(count):
        kind = draw(st.sampled_from(["data", "data", "op", "op", "external"]))
        node: dict[str, Any] = {"id": f"n{i}", "kind": kind}
        if kind == "op":
            node["transform"] = draw(TRANSFORMS)
        else:
            dims = draw(
                st.sampled_from([None, [], 0, 0, 0]).flatmap(
                    lambda d: (
                        st.just(d)
                        if d != 0
                        else st.lists(st.sampled_from(DIMS), unique=True, min_size=1, max_size=4)
                    )
                )
            )
            if dims is not None:
                node["dims"] = dims
            variables = draw(st.lists(st.sampled_from(VARS), unique=True, max_size=2))
            if variables:
                node["variables"] = variables
            if draw(st.booleans()):
                node["config"] = [
                    {"file": "c.toml", "key": f"k{i % 2}", "dim": draw(st.sampled_from(DIMS))}
                ]
        nodes.append(node)
        least = 1 if kind == "op" else 0
        sources = st.lists(st.integers(0, i - 1), unique=True, min_size=least, max_size=3)
        for source in draw(sources) if i else []:
            edge_kind = draw(st.sampled_from(["data", "data", "data", "control", "reference"]))
            edges.append({"source": f"n{source}", "target": f"n{i}", "kind": edge_kind})
    return {"nodes": nodes, "edges": edges}


def _check_invariants(model: SemanticModel) -> None:
    rows = [r for n in model.nodes for r in n.rows]
    links = [k for e in model.edges for k in e.links]
    row_ids = [r.id for r in rows]
    assert len(row_ids) == len(set(row_ids)), "row ids are unique"
    assert len({k.id for k in links}) == len(links), "link ids are unique"
    assert len({t.id for t in model.tracks}) == len(model.tracks), "track ids are unique"
    by_id = {r.id: r for r in rows}
    for node in model.nodes:
        kinds = [r.kind for r in node.rows]
        assert kinds == sorted(kinds), "dimensions come before variables"
        assert tuple(r.name for r in node.rows if r.kind == "dim") == node.dim_names
        for row in node.rows:
            assert row.id == f"{node.id}#{row.name}"
    reached = {k.target for k in links if k.target is not None}
    for row in rows:
        if row.change not in ("source", "introduce", "unknown"):
            assert row.id in reached, f"{row.id} ({row.change}) has no incoming link"
    for edge in model.edges:
        if edge.kind != "data":
            assert edge.links == ()
        for link in edge.links:
            assert by_id[link.source].node == edge.source
            assert link.target is None or by_id[link.target].node == edge.target
    for track in model.tracks:
        members = set(track.rows)
        assert members <= set(row_ids)
        assert set(track.links) == {k.id for k in links if k.source in members}
        assert set(track.starts) <= set(track.nodes) and set(track.ends) <= set(track.nodes)
        assert track.starts and track.ends


@settings(max_examples=150, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(random_flows())
def test_lineage_invariants(raw: dict[str, Any]) -> None:
    model = _resolve(raw, strict=False)
    _check_invariants(model)
    again = _resolve(raw, strict=False)
    assert again.tracks == model.tracks
    assert [n.rows for n in again.nodes] == [n.rows for n in model.nodes]


@pytest.mark.parametrize("name", EXAMPLES)
def test_lineage_invariants_on_examples(name: str) -> None:
    for model in _flow_models(name):
        if model.id.startswith("dscim_scc_variants."):
            prefix = model.id.split(".", 1)[1] + "/"
            for node in model.nodes:
                assert all(r.id.startswith(prefix) for r in node.rows)
            continue
        _check_invariants(model)
