"""Spec versions in v0.3: what is read, what is refused, what is saved."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

import okasa as dt
from okasa.spec import FlowSpec, SpecError, from_dict, json_schema, load_spec
from okasa.spec.models import FIELDS_SINCE, READABLE_VERSIONS, fields_newer_than
from tests.unit.model_snapshot import STORE, dumps, example_names, snapshot

ROOT = Path(__file__).resolve().parents[2]
SCHEMAS = ROOT / "docs" / "schemas"
#: A spec written in v0.2. The quickstart stays in 0.2.
V02_SPEC = ROOT / "examples" / "quickstart" / "spec.yaml"


def _raw(version: str, **node: Any) -> dict[str, Any]:
    return {
        "schema_version": version,
        "id": "versions",
        "title": "Versions (synthetic)",
        "nodes": [{"id": "x", "dims": ["a"]}, {"id": "f", "kind": "op", "inputs": ["x"]}],
        **node,
    }


@pytest.mark.parametrize("version", ["0.1", "0.2", "0.3", "0.5"])
def test_reads_01_02_03(version: str) -> None:
    spec = from_dict(_raw(version))
    assert spec.schema_version == version
    assert version in READABLE_VERSIONS


@pytest.mark.parametrize("version", ["0.4", "0.7", "0.10", "1.0"])
def test_refuses_04(version: str) -> None:
    with pytest.raises(SpecError, match=f"schema_version '{version}' is not supported") as info:
        from_dict(_raw(version))
    assert "'0.1', '0.2', '0.3', '0.5' and '0.6'" in str(info.value)


def test_new_flow_is_03() -> None:
    assert dt.SCHEMA_VERSION == "0.6"
    flow = dt.Flow("New (synthetic)")
    flow.data("x", dims=["a"])
    assert flow.spec.schema_version == "0.3"
    assert flow.to_dict()["schema_version"] == "0.3"


def _with_node_field(version: str, field: dict[str, Any]) -> dict[str, Any]:
    raw = _raw(version)
    raw["nodes"][0].update(field)
    return raw


def test_new_flow_with_a_05_field_is_05() -> None:
    flow = dt.Flow("Levels (synthetic)")
    flow.data("x", dims=["a"], level="D1", group="1.0", group_title="Ingest")
    assert flow.spec.schema_version == "0.5"
    assert flow.to_dict()["schema_version"] == "0.5"


@pytest.mark.parametrize("field", [{"level": "D2"}, {"group": "2.0"}, {"group_title": "Aggregate"}])
def test_05_field_needs_05(field: dict[str, Any]) -> None:
    with pytest.raises(SpecError, match="Set schema_version: '0.5'"):
        from_dict(_with_node_field("0.3", field))
    assert from_dict(_with_node_field("0.5", field)).schema_version == "0.5"


@pytest.mark.parametrize("bad", [{"level": "L4"}, {"group": "2.1"}, {"group": "0.0"}])
def test_05_field_values(bad: dict[str, Any]) -> None:
    with pytest.raises(SpecError):
        from_dict(_with_node_field("0.5", bad))


#: One use of every 0.3 field, as (where, value, the path the error names).
V03_USES: list[tuple[str, dict[str, Any], str]] = [
    ("data", {"concept": "raster"}, "nodes[0] (id 'x').concept"),
    ("data", {"caveats": ["synthetic"]}, "nodes[0] (id 'x').caveats"),
    ("data", {"config": [{"file": "c.toml", "key": "a.b"}]}, "nodes[0] (id 'x').config"),
    ("data", {"view": {"icon": "raster"}}, "nodes[0] (id 'x').view.icon"),
    ("data", {"symbol": "W"}, "nodes[0] (id 'x').symbol"),
    ("data", {"variables": ["weight"]}, "nodes[0] (id 'x').variables"),
    ("op", {"needs": ["x = (n, d)"]}, "nodes[1] (id 'f').needs"),
    ("op", {"needs_normalization": "per_source"}, "nodes[1] (id 'f').needs_normalization"),
    ("op", {"formula": ["a = b", "c = d"]}, "nodes[1] (id 'f').formula (a list or cases)"),
    (
        "op",
        {"formula": {"lhs": "y", "cases": [{"value": "x", "when": "x > 0"}]}},
        "nodes[1] (id 'f').formula (a list or cases)",
    ),
    ("op", {"symbol": "S" * 13}, "nodes[1] (id 'f').symbol (more than 12 characters)"),
    ("doc", {"symbols": [{"symbol": "\\eta", "label": "eta"}]}, "symbols"),
    ("doc", {"layout_hints": {"arrange": "force"}}, "layout_hints"),
    ("doc", {"dimensions": {"a": {"dtype": "int64"}}}, "dimensions.a.dtype"),
    (
        "doc",
        {"dimensions": {"a": {"size": 3, "size_source": "README.md:1"}}},
        "dimensions.a.size_source",
    ),
    ("doc", {"node_types": {"storm": {"icon": "storm"}}}, "node_types.storm.icon"),
]


def _with(where: str, value: dict[str, Any], version: str) -> dict[str, Any]:
    raw = _raw(version)
    if where == "doc":
        raw.update(value)
    else:
        raw["nodes"][0 if where == "data" else 1].update(value)
    return raw


@pytest.mark.parametrize("where,value,path", V03_USES, ids=[u[2] for u in V03_USES])
def test_02_file_with_03_field(where: str, value: dict[str, Any], path: str) -> None:
    for old in ("0.1", "0.2"):
        with pytest.raises(SpecError) as info:
            from_dict(_with(where, value, old))
        text = str(info.value)
        assert f"schema_version '{old}' does not have {path}" in text
        assert "Set schema_version: '0.3'" in text
    spec = from_dict(_with(where, value, "0.3"))
    assert fields_newer_than(spec, "0.2") == [path]


def test_every_03_field_has_a_case() -> None:
    covered = {path.split(").", 1)[-1] for _, _, path in V03_USES}
    for field in FIELDS_SINCE:
        name = field.removeprefix("nodes[].")
        if name.startswith(("dimensions.", "node_types.")) or FIELDS_SINCE[field] != "0.3":
            continue
        assert name in covered, f"no test case for the 0.3 field {field}"


def test_several_fields_are_named_together() -> None:
    raw = _with("data", {"concept": "raster", "symbol": "W"}, "0.2")
    with pytest.raises(SpecError, match="concept and nodes\\[0\\] \\(id 'x'\\).symbol"):
        from_dict(raw)


def test_02_string_formula_and_short_symbol_still_load() -> None:
    spec = from_dict(_with("op", {"formula": "y = Σ x", "symbol": "Σ" * 12}, "0.2"))
    assert spec.schema_version == "0.2"


def test_default_values_are_not_uses() -> None:
    raw = _with("data", {"caveats": [], "variables": {}, "config": []}, "0.2")
    assert from_dict(raw).schema_version == "0.2"


@pytest.mark.parametrize("name", example_names())
def test_v02_examples_unchanged(name: str) -> None:
    """Regenerate on purpose only: see tests/unit/model_snapshot.py."""
    stored = (STORE / f"{name}.json").read_text(encoding="utf-8")
    assert dumps(snapshot(name)) == stored


def test_v02_copy_loads_as_the_example() -> None:
    assert load_spec(V02_SPEC).schema_version == "0.2"


def test_saved_02_stays_02(tmp_path: Path) -> None:
    flow = dt.load(V02_SPEC)
    out = flow.save(tmp_path / "copy.yaml")
    assert out.read_text(encoding="utf-8").startswith("schema_version: '0.2'")
    assert isinstance(flow, dt.Flow)
    flow.data("extra", dims=["x"])  # a 0.2 edit keeps 0.2
    flow.save(tmp_path / "edited.yaml")
    assert load_spec(tmp_path / "edited.yaml").schema_version == "0.2"


def test_python_edit_bumps(tmp_path: Path) -> None:
    flow = dt.load(V02_SPEC)
    assert isinstance(flow, dt.Flow)
    assert flow.spec.schema_version == "0.2"
    flow.data("extra", dims=["x"], concept="table")
    assert flow.spec.schema_version == "0.3"
    flow.save(tmp_path / "bumped.yaml")
    again = load_spec(tmp_path / "bumped.yaml")
    assert again.schema_version == "0.3"
    assert again.node("extra").concept == "table"


def test_edited_01_flow_saves_02() -> None:
    spec = from_dict(_raw("0.1"))
    assert isinstance(spec, FlowSpec)
    flow = dt.Flow.from_spec(spec)
    assert flow.spec.schema_version == "0.1"  # unedited: as read
    flow.data("y", dims=["b"])
    assert flow.spec.schema_version == "0.2"  # edited: as in v0.2


def test_python_edit_keeps_symbols_and_hints() -> None:
    raw = _raw(
        "0.3",
        symbols=[{"symbol": "\\eta", "label": "risk aversion", "value": "2"}],
        layout_hints={"arrange": "force", "positions": {"x": [1, 2]}},
    )
    spec = from_dict(raw)
    assert isinstance(spec, FlowSpec)
    flow = dt.Flow.from_spec(spec)
    flow.data("y", dims=["b"])
    assert [s.symbol for s in flow.spec.symbols] == ["\\eta"]
    assert flow.spec.layout_hints is not None
    assert flow.spec.layout_hints.positions == {"x": (1.0, 2.0)}


SCHEMA_COPIES = {"spec.schema.json": lambda: json_schema("all")}


@pytest.mark.parametrize("name", sorted(SCHEMA_COPIES))
def test_schema_copies_fresh(name: str) -> None:
    """Regenerate with: okasa schema -o docs/schemas/spec.schema.json"""
    stored = json.loads((SCHEMAS / name).read_text(encoding="utf-8"))
    assert stored == SCHEMA_COPIES[name](), f"docs/schemas/{name} is stale"
    assert stored["$comment"].endswith("version 0.6")
