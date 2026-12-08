"""Spec: round trips, schema export and validation errors."""

from __future__ import annotations

import copy
import json

import pytest

from okasa.spec import (
    FlowSpec,
    SpecError,
    VariantSetSpec,
    dumps,
    from_dict,
    json_schema,
    load_spec,
    loads,
    save_spec,
)
from tests.conftest import aggregation_dict, variants_dict


@pytest.mark.parametrize("fmt", ["yaml", "json"])
@pytest.mark.parametrize("make", [aggregation_dict, variants_dict])
def test_round_trip(fmt, make) -> None:
    spec = from_dict(make())
    text = dumps(spec, fmt)
    again = loads(text, fmt)
    assert again == spec
    assert dumps(again, fmt) == text  # deterministic serialization


def test_files_round_trip(tmp_path) -> None:
    spec = from_dict(aggregation_dict())
    for name in ("flow.yaml", "flow.yml", "flow.json"):
        path = save_spec(spec, tmp_path / name)
        assert load_spec(path) == spec
    with pytest.raises(SpecError, match="unknown spec format"):
        load_spec(tmp_path / "flow.txt")


def test_kind_is_detected() -> None:
    assert isinstance(from_dict(aggregation_dict()), FlowSpec)
    assert isinstance(from_dict(variants_dict()), VariantSetSpec)


def test_inputs_shorthand_becomes_edges() -> None:
    spec = from_dict(aggregation_dict())
    assert isinstance(spec, FlowSpec)
    assert [e.key for e in spec.edges][:2] == ["leaves->apply", "weights->apply"]
    assert "inputs" not in dumps(spec)


def test_schema_export() -> None:
    for kind in ("flow", "variants", "all"):
        schema = json_schema(kind)
        assert schema["$schema"].startswith("https://json-schema.org/")
        json.dumps(schema)  # serializable
    assert "nodes" in json_schema("flow")["properties"]
    assert "variants" in json_schema("variants")["properties"]
    with pytest.raises(ValueError, match="unknown schema kind"):
        json_schema("nope")


def test_unknown_sizes_stay_unknown() -> None:
    spec = from_dict(aggregation_dict())
    assert isinstance(spec, FlowSpec)
    leaves = spec.node("leaves")
    assert leaves.kind == "data" and leaves.sizes == {}
    assert spec.dimensions["hierid"].size == 24378
    text = dumps(spec)
    assert "size: 0" not in text and "null" not in text
    assert "introduce: [window]" in text  # a name without a size, not a zero


def test_duplicate_node_id_is_rejected() -> None:
    raw = aggregation_dict()
    raw["nodes"].append({"id": "leaves", "dims": ["year"]})
    with pytest.raises(SpecError, match="duplicate node id 'leaves'"):
        from_dict(raw)


def test_cycle_is_rejected_and_named() -> None:
    raw = aggregation_dict()
    raw["edges"] = [{"source": "out", "target": "leaves"}]
    with pytest.raises(SpecError, match=r"cycle: leaves -> apply -> .* -> leaves"):
        from_dict(raw)


def test_unknown_edge_end_is_named() -> None:
    raw = aggregation_dict()
    raw["edges"] = [{"source": "leaves", "target": "nowhere"}]
    with pytest.raises(SpecError, match="unknown target node 'nowhere'"):
        from_dict(raw)


def test_errors_name_the_node_and_the_field() -> None:
    raw = aggregation_dict()
    raw["nodes"][2]["transform"]["reduce"] = ["not a name"]
    with pytest.raises(SpecError) as info:
        from_dict(raw, origin="example.yaml")
    message = str(info.value)
    assert message.startswith("example.yaml: invalid spec")
    assert "nodes[2] (id 'apply')" in message
    assert "transform" in message and "not a valid dimension name" in message


def test_unknown_keys_are_rejected() -> None:
    raw = aggregation_dict()
    raw["nodes"][0]["dimz"] = ["a"]
    with pytest.raises(SpecError, match=r"nodes\[0\] \(id 'leaves'\)\.dimz"):
        from_dict(raw)


def test_sizes_must_name_dims() -> None:
    raw = aggregation_dict()
    raw["nodes"][0]["sizes"] = {"nope": 3}
    with pytest.raises(SpecError, match="sizes names"):
        from_dict(raw)


def test_group_rules() -> None:
    raw = aggregation_dict()
    raw["groups"].append({"id": "g", "kind": "stage", "members": ["leaves"]})
    with pytest.raises(SpecError, match="node 'leaves' is in two stage groups"):
        from_dict(raw)
    raw = aggregation_dict()
    raw["groups"].append({"id": "g", "kind": "one_of", "members": ["apply"], "default": "stats"})
    with pytest.raises(SpecError, match="default 'stats' is not one of its members"):
        from_dict(raw)
    raw = aggregation_dict()
    raw["groups"].append({"id": "g", "kind": "each_of", "members": ["ghost"]})
    with pytest.raises(SpecError, match="unknown member 'ghost'"):
        from_dict(raw)


def test_transform_rules() -> None:
    raw = aggregation_dict()
    raw["nodes"][4]["transform"] = {"reduce": ["year"], "introduce": ["year"]}
    with pytest.raises(SpecError, match="both removed and introduced"):
        from_dict(raw)
    raw = aggregation_dict()
    raw["nodes"][4]["transform"] = {"reduce": ["year"], "quantiles": [0.5, 1.5]}
    with pytest.raises(SpecError, match="between 0 and 1"):
        from_dict(raw)


def test_schema_version_is_checked() -> None:
    raw = aggregation_dict()
    raw["schema_version"] = "9.0"
    with pytest.raises(SpecError, match="schema_version '9.0' is not supported"):
        from_dict(raw)


def test_variant_rules() -> None:
    raw = variants_dict()
    raw["variants"][0]["nodes"][0]["stage"] = "missing"
    with pytest.raises(SpecError, match="unknown stage 'missing'"):
        from_dict(raw)
    raw = variants_dict()
    raw["baseline"] = "nope"
    with pytest.raises(SpecError, match="baseline 'nope' is not a variant id"):
        from_dict(raw)
    raw = variants_dict()
    raw["variants"].append(copy.deepcopy(raw["variants"][0]))
    with pytest.raises(SpecError, match="duplicate variant id"):
        from_dict(raw)


def test_variant_as_flow() -> None:
    spec = from_dict(variants_dict())
    assert isinstance(spec, VariantSetSpec)
    flow = spec.flow("quantreg")
    assert flow.id == "two-variants.quantreg"
    assert [n.id for n in flow.nodes] == ["input", "reduced", "fit", "coef"]


def test_newer_minor_schema_version_is_rejected() -> None:
    raw = aggregation_dict()
    raw["schema_version"] = "0.9"
    with pytest.raises(SpecError, match="schema_version '0.9' is not supported"):
        from_dict(raw)
    raw["schema_version"] = "abc"
    with pytest.raises(SpecError, match="not a version"):
        from_dict(raw)


def test_main_path_must_follow_edges() -> None:
    raw = aggregation_dict()
    raw["main_path"] = ["leaves", "stats"]
    with pytest.raises(SpecError, match="main_path has no edge from 'leaves' to 'stats'"):
        from_dict(raw)


def test_long_chains_do_not_hit_the_recursion_limit() -> None:
    nodes = [{"id": f"n{i}", "inputs": [f"n{i - 1}"] if i else []} for i in range(3000)]
    spec = from_dict({"id": "chain", "title": "Chain", "nodes": nodes})
    assert isinstance(spec, FlowSpec) and len(spec.edges) == 2999


def test_a_port_is_shaped_like_an_id() -> None:
    """A link id is ``source->target:port``. A space in a port would split a list of ids."""
    from okasa.spec.models import Edge

    assert Edge(source="a", target="b", port="weights").key == "a->b:weights"
    with pytest.raises(ValueError, match="port 'my port' is not a valid id"):
        Edge(source="a", target="b", port="my port")
