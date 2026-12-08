"""The vendored cil_regionalization contract: files, validator, derivation, draft fixtures."""

from __future__ import annotations

import copy
import hashlib
import json
import re
from pathlib import Path
from typing import Any

import pytest

from okasa.adapters import contracts
from okasa.adapters.contracts import (
    ANNOTATION_KEYWORDS,
    SUPPORTED_KEYWORDS,
    SchemaError,
    derive_dryrun,
    dump,
    load_contract,
    strip_measurements,
    validate,
)
from okasa.cli import main
from tests.fixtures.cil_documents.draft import build
from tests.fixtures.cil_documents.draft.cases import (
    CASES,
    CITES,
    CONTRACT_ONLY,
    MANIFEST_ONLY,
    PRESERVING,
    ROOT,
    TRANSFORMING,
)

REPO = Path(__file__).resolve().parents[3]
VENDORED = REPO / "src" / "okasa" / "adapters" / "contracts" / "cil_regionalization"
FIXTURES = REPO / "tests" / "fixtures" / "cil_documents" / "draft"
READ_CASES = [name for name in CASES if name not in MANIFEST_ONLY]


@pytest.fixture(scope="module")
def contract() -> contracts.Contract:
    return load_contract("cil_regionalization")


@pytest.fixture(scope="module")
def schema(contract: contracts.Contract) -> dict[str, Any]:
    return contract.manifest_schema(contracts.DRAFT)


@pytest.fixture(scope="module")
def dryrun_schema(contract: contracts.Contract) -> dict[str, Any]:
    return contract.dryrun_schema(contracts.DRAFT)


# --- contract files ----------------------------------------------------------------------------


def test_source_record_hashes_match_the_files() -> None:
    source = json.loads((VENDORED / "SOURCE.json").read_text(encoding="utf-8"))
    assert source["library"] == "cil_regionalization"
    assert source["commit"] is None and source["draft"] is True
    assert set(source["files"]) == {"manifest.draft.schema.json", "ops.json"}
    for name, expected in source["files"].items():
        assert hashlib.sha256((VENDORED / name).read_bytes()).hexdigest() == expected, name


def test_load_contract_reports_the_draft(contract: contracts.Contract) -> None:
    assert contract.draft is True and contract.commit is None
    assert contract.versions() == ("draft",)
    assert contract.registry.list_version == 1 and contract.registry.draft is True


def test_a_hash_that_differs_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    real = contracts._read_bytes

    def tampered(name: str, file: str) -> bytes:
        data = real(name, file)
        return data + b" " if file == "ops.json" else data

    monkeypatch.setattr(contracts, "_read_bytes", tampered)
    with pytest.raises(SchemaError, match="ops.json differs from the hash"):
        load_contract.__wrapped__("cil_regionalization")  # type: ignore[attr-defined]


def test_a_missing_contract_is_a_schema_error() -> None:
    with pytest.raises(SchemaError):
        load_contract.__wrapped__("no_such_library")  # type: ignore[attr-defined]


def test_the_schema_uses_only_supported_keywords(schema: dict[str, Any]) -> None:
    assert contracts.unsupported_keywords(schema) == []
    assert contracts.unsupported_keywords(derive_dryrun(schema)) == []
    assert contracts.unsupported_keywords({"oneOf": [], "properties": {"a": {"format": "x"}}}) == [
        "format",
        "oneOf",
    ]
    assert not SUPPORTED_KEYWORDS & ANNOTATION_KEYWORDS


def test_x_measurement_is_only_a_keyword_of_a_property_schema(schema: dict[str, Any]) -> None:
    seen = 0
    for role, node in contracts.schema_nodes(schema):
        if "x-measurement" in node:
            seen += 1
            assert role == "property", f"x-measurement on a {role} schema"
            assert node["x-measurement"] is True
    assert seen >= 10


def test_registry_kinds_equal_the_schema_enum(
    contract: contracts.Contract, schema: dict[str, Any]
) -> None:
    enum = schema["$defs"]["step"]["properties"]["kind"]["enum"]
    assert sorted(contract.registry.kinds) == sorted(enum)
    raw = json.loads((VENDORED / "ops.json").read_text(encoding="utf-8"))
    assert [k["name"] for k in raw["kinds"]] == enum


def test_registry_names_are_unique_and_well_formed(
    contract: contracts.Contract, schema: dict[str, Any]
) -> None:
    pattern = re.compile(schema["$defs"]["name"]["pattern"])
    raw = json.loads((VENDORED / "ops.json").read_text(encoding="utf-8"))
    names = [op["name"] for op in raw["ops"]]
    assert len(names) == len(set(names)) == len(contract.registry.ops)
    assert all(pattern.search(n) for n in names)
    for op in contract.registry.ops.values():
        assert op.kinds and set(op.kinds) <= set(contract.registry.kinds), op.name
        assert op.meaning.endswith(".") and op.since >= 1
        if op.retired is not None:
            assert op.replaced_by in contract.registry.ops, (
                f"{op.name} is retired with no successor"
            )
    assert "conditions" not in raw  # a document states order constraints, with reasons


def test_the_statistics_ops_are_three_and_the_pooled_one_is_absent(
    contract: contracts.Contract,
) -> None:
    ops = contract.registry.ops
    for name in ("sample_mean", "sample_quantiles", "stack_statistics"):
        assert name in ops
    assert "pooled_statistics" not in ops
    for dropped in ("refuse_infinite_statistics", "read_leaf_block", "check_identity"):
        assert dropped not in ops
    for kept in ("exp", "add", "multiply", "min", "divide", "recentre"):
        assert kept in ops


def test_the_cli_prints_the_vendored_and_the_derived_schema(
    capsys: pytest.CaptureFixture[str], schema: dict[str, Any]
) -> None:
    assert main(["schema", "--kind", "cil-manifest"]) == 0
    vendored = (VENDORED / "manifest.draft.schema.json").read_bytes()
    assert capsys.readouterr().out.encode() == vendored
    assert main(["schema", "--kind", "cil-dryrun"]) == 0
    assert capsys.readouterr().out == dump(derive_dryrun(schema))


def test_the_wheel_ships_the_contract_files() -> None:
    """Hatch packages src/okasa whole. No rule drops a json file, and git ignores none."""
    import fnmatch
    import re
    import subprocess

    pyproject = (REPO / "pyproject.toml").read_text(encoding="utf-8")
    wheel = pyproject.split("[tool.hatch.build.targets.wheel]")[1].split("\n[")[0]
    assert 'packages = ["src/okasa"]' in wheel
    assert "only-include" not in wheel
    # The wheel excludes drop caches only. None of them may match a file of the contract.
    excluded = re.findall(r'"([^"]+)"', wheel.split("exclude", 1)[1]) if "exclude" in wheel else []
    for name in ("manifest.draft.schema.json", "ops.json", "SOURCE.json"):
        path = VENDORED / name
        assert path.is_file()
        relative = path.relative_to(REPO).as_posix()
        for pattern in excluded:
            assert not fnmatch.fnmatch(relative, pattern), (
                f"the wheel exclude {pattern} drops {name}"
            )
            assert not fnmatch.fnmatch(name, pattern.split("/")[-1]), f"{pattern} drops {name}"
        ignored = subprocess.run(
            ["git", "check-ignore", "-q", str(path)], cwd=REPO, check=False
        ).returncode
        assert ignored == 1, f"git ignores {name}"
    assert contracts._read("cil_regionalization", "SOURCE.json")


# --- the validator -----------------------------------------------------------------------------


def test_type_names_and_lists() -> None:
    assert validate("a", {"type": "string"}) == []
    assert validate(3, {"type": ["string", "integer"]}) == []
    assert validate(None, {"type": ["object", "null"]}) == []
    assert validate(2.0, {"type": "integer"}) == []
    assert validate(2.5, {"type": "integer"}) == ["/: 2.5 is not of type integer"]
    assert validate({}, {"type": "array"}) == ["/: {} is not of type array"]
    assert validate(True, {"type": "number"}) == ["/: true is not of type number"]
    assert validate(True, {"type": "integer"}) == ["/: true is not of type integer"]
    assert validate(1, {"type": "boolean"}) == ["/: 1 is not of type boolean"]
    assert validate("a", {"type": ["integer", "null"]}) == ["/: 'a' is not of type integer or null"]


def test_enum_compares_type_and_value() -> None:
    schema = {"enum": ["yes", "no", None, 1]}
    assert validate("yes", schema) == [] and validate(None, schema) == []
    assert validate(1, schema) == []
    assert validate(True, schema) == ["/: true is not one of yes, no, null, 1"]
    assert validate("maybe", schema) == ["/: 'maybe' is not one of yes, no, null, 1"]
    assert validate(0, {"enum": [False]}) == ["/: 0 is not one of false"]


def test_const_refuses_a_boolean_for_a_number() -> None:
    assert validate(1, {"const": 1}) == []
    assert validate(True, {"const": 1}) == ["/: true is not the constant 1"]
    assert validate(1, {"const": True}) == ["/: 1 is not the constant true"]
    assert validate("manifest", {"const": "dry-run"}) == [
        "/: 'manifest' is not the constant 'dry-run'"
    ]


def test_properties_required_and_additional_properties() -> None:
    schema = {
        "type": "object",
        "required": ["a", "b"],
        "additionalProperties": False,
        "properties": {"a": {"type": "integer"}, "b": {"type": "string"}},
    }
    assert validate({"a": 1, "b": "x"}, schema) == []
    assert validate({"a": "1", "c": 0}, schema) == [
        "/: 'b' is a required property",
        "/a: '1' is not of type integer",
        "/c: 'c' is not an allowed property",
    ]
    open_schema = {"additionalProperties": {"type": "integer"}}
    assert validate({"x": 1}, open_schema) == []
    assert validate({"x": "1"}, open_schema) == ["/x: '1' is not of type integer"]
    assert validate({"x": 1}, {"additionalProperties": True}) == []


def test_object_keywords_apply_only_to_objects() -> None:
    schema = {
        "required": ["a"],
        "properties": {"a": {"type": "string"}},
        "additionalProperties": False,
    }
    for value in (None, 3, "s", [1]):
        assert validate(value, schema) == []
    assert validate([1], {"items": {"type": "string"}, "minItems": 2}) == [
        "/: [1] has fewer than 2 items",
        "/0: 1 is not of type string",
    ]
    assert validate({"0": 1}, {"items": {"type": "string"}, "minItems": 2}) == []


def test_items_min_items_and_the_path_of_an_error() -> None:
    schema = {"type": "array", "minItems": 1, "items": {"type": "object", "required": ["n"]}}
    assert validate([{"n": 1}], schema) == []
    assert validate([], schema) == ["/: [] has fewer than 1 items"]
    assert validate([{"n": 1}, {}], schema) == ["/1: 'n' is a required property"]


def test_numbers_and_strings() -> None:
    assert validate(0.5, {"minimum": 0, "maximum": 1}) == []
    assert validate(-1, {"minimum": 0}) == ["/: -1 is less than the minimum of 0"]
    assert validate(2, {"maximum": 1}) == ["/: 2 is more than the maximum of 1"]
    assert validate(True, {"minimum": 3}) == []
    assert validate("", {"minLength": 1}) == ["/: '' is shorter than 1 characters"]
    assert validate("ab", {"pattern": "b$"}) == []
    assert validate("ab", {"pattern": "^b"}) == ["/: 'ab' does not match the pattern '^b'"]
    assert validate(5, {"minLength": 3, "pattern": "x"}) == []


def test_refs_are_local_and_apply_with_their_siblings() -> None:
    schema = {
        "$defs": {"id": {"type": "string", "pattern": "^[a-z]+$"}},
        "type": "object",
        "properties": {"a": {"$ref": "#/$defs/id", "minLength": 3}},
    }
    assert validate({"a": "abc"}, schema) == []
    assert validate({"a": "ab"}, schema) == ["/a: 'ab' is shorter than 3 characters"]
    with pytest.raises(SchemaError):
        validate({"a": "x"}, {"properties": {"a": {"$ref": "http://x/y"}}})
    with pytest.raises(SchemaError):
        validate({"a": "x"}, {"properties": {"a": {"$ref": "#/$defs/none"}}})


def test_a_ref_and_a_sibling_both_report() -> None:
    schema = {
        "$defs": {"id": {"pattern": "^[a-z]+$"}},
        "properties": {"a": {"$ref": "#/$defs/id", "minLength": 4}},
    }
    assert validate({"a": "AB"}, schema) == [
        "/a: 'AB' does not match the pattern '^[a-z]+$'",
        "/a: 'AB' is shorter than 4 characters",
    ]


def test_annotations_are_ignored() -> None:
    schema = {
        "$comment": "c",
        "title": "t",
        "description": "d",
        "x-measurement": True,
        "type": "null",
    }
    assert validate(None, schema) == []


def test_errors_never_quote_a_long_value() -> None:
    long = "x" * 80
    (error,) = validate(long, {"type": "integer"})
    assert long not in error and "a string of 80 characters" in error
    (error,) = validate(list(range(40)), {"type": "string"})
    assert "an array of 40 items" in error
    (error,) = validate(long, {"enum": ["a"]})
    assert error == "/: a string of 80 characters is not one of a"


def test_a_pointer_escapes_slash_and_tilde() -> None:
    schema = {"properties": {"a/b": {"type": "string"}, "c~d": {"type": "string"}}}
    assert validate({"a/b": 1, "c~d": 2}, schema) == [
        "/a~1b: 1 is not of type string",
        "/c~0d: 2 is not of type string",
    ]


def test_the_error_of_the_task_reads_as_documented(schema: dict[str, Any]) -> None:
    document = copy.deepcopy(CASES["default"])
    document["steps"][3]["transforms"] = "maybe"
    errors = validate(document, schema)
    assert errors == ["/steps/3/transforms: 'maybe' is not of type boolean or null"]


def test_the_draft_schema_has_no_position_tied_pair(schema: dict[str, Any]) -> None:
    step = schema["$defs"]["step"]["properties"]
    assert not {"commutes_with_next", "commutes_if", "commutes_with_earlier"} & set(step)
    assert {"id", "kind", "transforms", "linear"} <= set(step)
    assert "earlier_pair" not in schema["$defs"]
    assert schema["$defs"]["order_constraint"]["required"] == ["before", "after", "reason"]
    assert "order_constraints" in schema["required"]
    assert schema["properties"]["schema_version"]["const"] == "draft"
    assert "version 1" not in schema["title"] and "draft" in schema["title"]


# --- the derivation ----------------------------------------------------------------------------


def test_the_dryrun_schema_drops_the_measurements(
    schema: dict[str, Any], dryrun_schema: dict[str, Any]
) -> None:
    assert dryrun_schema["$id"] == "urn:cil-regionalization:dry-run:draft"
    assert dryrun_schema["properties"]["document"]["const"] == "dry-run"
    assert "x-dryrun" not in json.dumps(dryrun_schema)
    assert "x-measurement" not in json.dumps(dryrun_schema)
    for name in ("target_coverage", "refusals", "slurm", "slurm_after"):
        assert name not in dryrun_schema["properties"]
        assert name not in dryrun_schema["required"]
    assert dryrun_schema["required"] == [k for k in schema["required"] if k != "refusals"]
    assert dryrun_schema["properties"]["leaves"]["required"] == ["declared", "excluded"]
    assert dryrun_schema["$defs"]["pass"]["required"] == ["name"]
    assert sorted(dryrun_schema["$defs"]) == sorted(
        [
            "column",
            "config_key",
            "datetime",
            "input",
            "name",
            "order_constraint",
            "output",
            "pass",
            "producer",
            "relpath",
            "sha256",
            "step",
            "step_id",
        ]
    )
    assert dryrun_schema["additionalProperties"] is False
    assert "rows_in" not in dryrun_schema["$defs"]["step"]["properties"]
    assert "sha256" not in dryrun_schema["$defs"]["input"]["properties"]


def test_the_derivation_keeps_key_order_and_does_not_touch_its_input(
    schema: dict[str, Any],
) -> None:
    before = json.dumps(schema)
    derived = derive_dryrun(schema)
    assert json.dumps(schema) == before
    assert list(derived)[:5] == ["$schema", "$id", "title", "description", "$comment"]
    assert list(derived["properties"]) == [
        k for k, v in schema["properties"].items() if not v.get("x-measurement")
    ]
    assert derived["$comment"].startswith("Derived from the manifest schema")


def test_defs_that_nothing_reaches_are_removed_to_a_fixpoint() -> None:
    schema = {
        "properties": {
            "a": {"$ref": "#/$defs/one"},
            "m": {"x-measurement": True, "$ref": "#/$defs/two"},
        },
        "required": ["m"],
        "$defs": {
            "one": {"type": "string"},
            "two": {"$ref": "#/$defs/three"},
            "three": {"type": "integer"},
            "four": {"$ref": "#/$defs/one"},
        },
    }
    derived = derive_dryrun(schema)
    assert list(derived["$defs"]) == ["one"]
    assert "required" not in derived and list(derived["properties"]) == ["a"]


def test_an_x_dryrun_replaces_keywords_in_place() -> None:
    schema = {
        "title": "manifest",
        "properties": {
            "d": {"const": "manifest", "x-dryrun": {"const": "dry-run", "title": "late"}}
        },
    }
    derived = derive_dryrun(schema)
    assert derived["properties"]["d"] == {"const": "dry-run", "title": "late"}


def test_strip_measurements_follows_refs_and_items(schema: dict[str, Any]) -> None:
    stripped = strip_measurements(CASES["default"], schema)
    assert stripped["document"] == "dry-run"
    for name in ("target_coverage", "refusals", "slurm", "slurm_after"):
        assert name not in stripped
    assert all("rows_in" not in s and "rows_out" not in s for s in stripped["steps"])
    assert all("sha256" not in i for i in stripped["inputs"])
    assert all("rows" not in o and "sha256" not in o for o in stripped["outputs"])
    assert all(set(p) <= {"name", "n_workers"} for p in stripped["passes"])
    assert stripped["leaves"] == {"declared": 3, "excluded": 0}
    assert CASES["default"]["document"] == "manifest"
    assert stripped["config"] == CASES["default"]["config"]


def test_strip_drops_an_optional_object_it_empties_and_keeps_a_required_one(
    schema: dict[str, Any],
) -> None:
    document = copy.deepcopy(CASES["stage_reduce"])
    stripped = strip_measurements(document, schema)
    assert "leaf_format" not in stripped
    assert "leaf_format" in CASES["stage_reduce"]
    both = strip_measurements(CASES["default"] | {"leaf_format": {"written": 3, "read": 3}}, schema)
    assert both["leaf_format"] == {"written": 3}
    small = {
        "required": ["a"],
        "properties": {
            "a": {"type": "object", "properties": {"m": {"x-measurement": True}}},
            "b": {"type": "object", "properties": {"m": {"x-measurement": True}}},
            "c": {"type": "object"},
        },
    }
    assert strip_measurements({"a": {"m": 1}, "b": {"m": 2}, "c": {}}, small) == {
        "a": {},
        "c": {},
        "document": "dry-run",
    }


def test_an_object_of_only_measurements_is_marked_itself(schema: dict[str, Any]) -> None:
    def resolved(node: dict[str, Any]) -> dict[str, Any]:
        ref = node.get("$ref")
        return schema["$defs"][ref.rsplit("/", 1)[1]] if ref else node

    for _, node in contracts.schema_nodes(schema):
        for name, sub in node.get("properties", {}).items():
            inner = resolved(sub).get("properties")
            if inner and all(p.get("x-measurement") for p in inner.values()):
                assert sub.get("x-measurement") is True, f"{name} holds only measurements"


def test_a_malformed_ops_file_and_a_dangling_ref_are_schema_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    real = contracts._read_bytes
    source = json.loads(real("cil_regionalization", "SOURCE.json"))

    def patched(file: str, data: bytes) -> Any:
        def reader(name: str, which: str) -> bytes:
            if which == "SOURCE.json":
                record = copy.deepcopy(source)
                record["files"][file] = hashlib.sha256(data).hexdigest()
                return json.dumps(record).encode()
            return data if which == file else real(name, which)

        return reader

    ops = json.loads(real("cil_regionalization", "ops.json"))
    del ops["ops"][0]["since"]
    monkeypatch.setattr(contracts, "_read_bytes", patched("ops.json", json.dumps(ops).encode()))
    with pytest.raises(SchemaError, match="ops.json is malformed"):
        load_contract.__wrapped__("cil_regionalization")  # type: ignore[attr-defined]
    schema = json.loads(real("cil_regionalization", "manifest.draft.schema.json"))
    schema["properties"]["stage"] = {"$ref": "#/$defs/nowhere"}
    monkeypatch.setattr(
        contracts, "_read_bytes", patched("manifest.draft.schema.json", json.dumps(schema).encode())
    )
    with pytest.raises(SchemaError, match="no target"):
        load_contract.__wrapped__("cil_regionalization")  # type: ignore[attr-defined]


# --- fixtures ----------------------------------------------------------------------------------


def test_the_committed_fixtures_equal_the_builders_output() -> None:
    expected = build.outputs()
    committed = sorted(p.name for p in FIXTURES.glob("*.json"))
    assert committed == sorted(expected), (
        "run: uv run python -m tests.fixtures.cil_documents.draft.build"
    )
    for name, text in expected.items():
        assert (FIXTURES / name).read_text(encoding="utf-8") == text, f"{name} is stale"


def test_the_case_list_is_the_one_of_the_spec() -> None:
    assert list(CASES) == [
        "default",
        "stage_aggregate",
        "stage_reduce",
        "warming",
        "pooled",
        "per_year",
        "join_multiply",
        "passthrough",
        "no_version",
        "newer_version",
    ]
    assert set(MANIFEST_ONLY) == {"no_version", "newer_version"}
    for name in READ_CASES:
        assert (FIXTURES / f"{name}.dryrun.json").is_file()
    for name in MANIFEST_ONLY:
        assert not (FIXTURES / f"{name}.dryrun.json").exists()


_CHANGED = ("document", "leaf_format", "leaves", "inputs", "outputs", "passes", "steps")


@pytest.mark.parametrize("name", READ_CASES)
def test_a_dryrun_is_its_manifest_without_measurements(
    name: str, schema: dict[str, Any], dryrun_schema: dict[str, Any]
) -> None:
    manifest = json.loads((FIXTURES / f"{name}.manifest.json").read_text(encoding="utf-8"))
    dryrun = json.loads((FIXTURES / f"{name}.dryrun.json").read_text(encoding="utf-8"))
    assert validate(manifest, schema) == []
    assert validate(dryrun, dryrun_schema) == []
    assert dryrun == strip_measurements(manifest, schema)
    assert manifest["document"] == "manifest" and dryrun["document"] == "dry-run"
    assert {k: v for k, v in manifest.items() if k in dryrun and k not in _CHANGED} == {
        k: v for k, v in dryrun.items() if k not in _CHANGED
    }
    assert [(s["n"], s["id"], s["transforms"]) for s in manifest["steps"]] == [
        (s["n"], s["id"], s["transforms"]) for s in dryrun["steps"]
    ]
    assert manifest["order_constraints"] == dryrun["order_constraints"]
    # each side refuses the other
    assert validate(manifest, dryrun_schema) and validate(dryrun, schema)


@pytest.mark.parametrize("name", (*MANIFEST_ONLY, "default"))
def test_the_version_cases(name: str, schema: dict[str, Any]) -> None:
    document = CASES[name]
    errors = validate(document, schema)
    if name == "default":
        assert errors == []
    elif name == "newer_version":
        assert errors[0] == "/schema_version: 1 is not the constant 'draft'"
        stripped = {k: v for k, v in document.items() if k not in ("schema_version", "$comment")}
        base = {
            k: v for k, v in CASES["default"].items() if k not in ("schema_version", "$comment")
        }
        assert stripped == base
    else:
        assert "schema_version" not in document
        assert errors and errors[0] == "/: 'schema_version' is a required property"


def test_no_version_has_the_key_set_of_a_manifest_written_today() -> None:
    expected = {
        "leaves", "n_leaves", "stage", "leaves_manifest", "artifact_sha256", "weight",
        "spatial_aggregation", "kind", "data_version", "artifact_source_version",
        "artifact_regions_version", "sample_dims", "windows", "quantiles", "quantile_method",
        "plain_median", "summation", "time_reduction", "years", "warming_levels",
        "target_coverage", "reduced", "model_weights", "model_weight_level",
        "model_weight_names", "model_dims", "model_weights_record", "subtract_filename",
        "excluded_leaves", "aggregate_threads", "package_versions",
    }  # fmt: skip
    document = CASES["no_version"]
    assert set(document) - {"$comment"} == expected
    assert {"n_leaves", "package_versions", "stage"} <= set(document)
    assert document["leaves"][0]["path"].startswith(ROOT + "/")
    leaf = document["leaves"][0]
    assert set(leaf) == {
        "leaf", "path", "rows_in", "rows_out", "rows_reduced", "coverage", "target_coverage",
        "output", "worker_peak_gb", "error",
    }  # fmt: skip


def test_every_case_carries_the_draft_mark() -> None:
    for name, document in CASES.items():
        mark = f"contract draft fixture · {name} · cil_regionalization 70c4ab5 · synthetic"
        assert document["$comment"] == mark
        assert next(iter(document)) == "$comment"
        if name != "no_version":
            assert document["root"] == ROOT


def _strings(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [s for v in value.values() for s in _strings(v)]
    if isinstance(value, list):
        return [s for v in value for s in _strings(v)]
    return []


@pytest.mark.parametrize("name", list(CASES))
def test_no_private_or_climbing_text_in_a_case(name: str) -> None:
    for text in _strings(CASES[name]):
        assert "../" not in text and "home_dirs" not in text and "/Volumes/" not in text, text
        assert "/project/" not in text and "/Users/" not in text and "/home/" not in text, text
        if text.startswith("/"):
            assert text == ROOT or text.startswith(ROOT + "/"), text
    if name != "no_version":
        absolutes = [t for t in _strings(CASES[name]) if t.startswith("/")]
        assert absolutes == [ROOT]


_CITE = re.compile(
    r"^(cil_regionalization/[a-z_]+(/[a-z_]+)*\.py|docs/guide/[a-z]+\.md):[0-9]+(-[0-9]+)?$"
)


@pytest.mark.parametrize("name", list(CASES))
def test_a_citation_for_every_op_and_every_field(name: str) -> None:
    document, cites = CASES[name], CITES[name]
    ids = [step["id"] for step in document.get("steps", [])]
    assert sorted(cites["ops"]) == sorted(ids)
    for sid, found in cites["ops"].items():
        assert found, sid
        assert all(_CITE.match(c) for c in found), (sid, found)
    for key in document:
        assert key in cites["fields"], f"{name}: no citation for field {key}"
    for field, found in cites["fields"].items():
        assert found == CONTRACT_ONLY or all(_CITE.match(c) for c in found), (field, found)


def test_every_field_the_library_writes_today_is_cited_in_the_library() -> None:
    cited = CITES["no_version"]["fields"]
    assert all(v != CONTRACT_ONLY for k, v in cited.items() if k != "$comment")


# --- the order and the properties of the steps -------------------------------------------------


@pytest.mark.parametrize("name", READ_CASES)
def test_the_steps_obey_the_rules_of_the_contract(name: str, contract: contracts.Contract) -> None:
    document = CASES[name]
    steps = document["steps"]
    registry = contract.registry
    assert [s["n"] for s in steps] == list(range(1, len(steps) + 1))
    for step in steps:
        op = registry.ops[step["op"]]
        assert step["kind"] in op.kinds, (
            f"{step['op']} is a {step['kind']}, the registry says {op.kinds}"
        )
        assert all(r < step["n"] for r in step["reads"])
        assert all(steps[r - 1]["kind"] != "check" for r in step["reads"]), "a step reads a check"
        changes = step["kind"] in TRANSFORMING and step["op"] not in PRESERVING
        assert step["transforms"] is changes, step["op"]
        if step["linear"] is False:
            assert step["op"] in {
                "sample_quantiles", "weight_share", "assign_warming_levels",
            }  # fmt: skip
    inputs = {i["id"] for i in document["inputs"]}
    outputs = {o["id"] for o in document["outputs"]}
    assert all(set(s["inputs"]) <= inputs for s in steps)
    assert all(set(s["outputs"]) <= outputs for s in steps)
    assert {i for s in steps for i in s["inputs"]} == inputs
    assert {o for s in steps for o in s["outputs"]} == outputs
    assert [p["name"] for p in document["passes"]] == [
        p for p in ("aggregate", "reduce") if any(s["pass"] == p for s in steps)
    ]
    ids = [s["id"] for s in steps]
    assert len(ids) == len(set(ids))
    position = {s["id"]: s["n"] for s in steps}
    kind = {s["id"]: s["kind"] for s in steps}
    seen = set()
    for pair in document["order_constraints"]:
        assert position[pair["before"]] < position[pair["after"]], pair
        assert "check" not in (kind[pair["before"]], kind[pair["after"]])
        assert frozenset((pair["before"], pair["after"])) not in seen, "a pair is stated once"
        seen.add(frozenset((pair["before"], pair["after"])))
        assert pair["reason"].endswith(".")


def _ops(name: str) -> list[str]:
    return [s["op"] for s in CASES[name]["steps"]]


def test_default_follows_the_trace_of_the_stage_all_window_mean_path() -> None:
    assert _ops("default") == [
        "read_leaf", "refuse_statistics", "read_sibling", "refuse_statistics", "subtract",
        "apply_weights", "refuse_short_window", "window_mean", "label_levels",
        "attach_model_weight", "pool_leaves", "sample_mean", "sample_quantiles",
        "stack_statistics", "weight_share", "refuse_infinite", "check_quantile_order",
        "target_coverage", "order_rows", "write_statistics",
    ]  # fmt: skip
    document = CASES["default"]
    steps = {s["op"]: s for s in document["steps"]}
    assert document["stage"] == "all" and document["include_mean"] is True
    assert steps["sample_quantiles"]["linear"] is False and steps["sample_mean"]["linear"] is True
    assert steps["subtract"]["transforms"] is True and steps["pool_leaves"]["transforms"] is False
    assert steps["apply_weights"]["params"] == {
        "kind": "extensive",
        "weight": "pop",
        "basis": "pop_raw",
    }
    assert document["config"]["validated"]["stats"]["model_weight_level"] == "gcm"
    assert document["config"]["validated"]["stats"]["time_reduction"] == "window_mean"
    assert document["slurm"]["job_id"] and document["slurm_after"]["state"] == "COMPLETED"


def test_default_target_coverage_holds_nonzero_consistent_numbers() -> None:
    document = CASES["default"]
    cover = document["target_coverage"]
    assert document["steps"][cover["at_step"] - 1]["op"] == "apply_weights"
    left = {item["reason"]: item["count"] for item in cover["left_out"]}
    assert cover["targets"] == 33 and left == {"no data": 2, "no weight": 1}
    assert all(len(item["ids"]) == item["count"] for item in cover["left_out"])
    assert cover["partial"] == {"count": 2, "smallest": 0.62}
    arriving = cover["targets"] - sum(left.values())
    assert cover["partial"]["count"] <= arriving
    lower = cover["partial"]["smallest"] * cover["partial"]["count"] + (arriving - 2)
    assert lower / cover["targets"] <= cover["basis_behind"] <= arriving / cover["targets"]
    assert document["year_coverage"]["recorded"] is False and document["year_coverage"]["statement"]
    rows = document["outputs"][0]["rows"]
    assert rows == arriving * 2 * 4  # targets, windows, mean and three quantiles


def test_stage_aggregate_has_leaf_steps_and_no_statistics() -> None:
    ops = _ops("stage_aggregate")
    assert ops == [
        "read_leaf", "refuse_statistics", "apply_weights", "write_leaf", "split_targets",
        "write_leaves_manifest",
    ]  # fmt: skip
    document = CASES["stage_aggregate"]
    assert document["stage"] == "aggregate"
    assert [p["name"] for p in document["passes"]] == ["aggregate"]
    assert "target_coverage" not in document
    assert document["leaf_format"] == {"written": 3}


def test_stage_reduce_reads_the_leaves_of_an_earlier_job() -> None:
    document = CASES["stage_reduce"]
    ops = _ops("stage_reduce")
    assert ops[:6] == [
        "read_leaves_manifest", "check_leaf_identity", "refuse_short_window", "plan_blocks",
        "check_leaf_files", "read_leaves",
    ]  # fmt: skip
    assert ops[-1] == "write_statistics" and "read_leaf" not in ops and "apply_weights" not in ops
    leaves = next(i for i in document["inputs"] if i["role"] == "leaves")
    assert leaves["produced_by"] and len(leaves["document_sha256"]) == 64
    assert document["stage"] == "reduce" and document["leaf_format"] == {"read": 3}
    assert [p["name"] for p in document["passes"]] == ["reduce"]
    cover = document["target_coverage"]
    assert cover["at_input"] == "leaves" and "at_step" not in cover
    assert any(i["id"] == cover["at_input"] for i in document["inputs"])


def test_warming_runs_the_levels_first_and_the_spans_in_the_blocks() -> None:
    document = CASES["warming"]
    steps = document["steps"]
    ops = _ops("warming")
    assert ops[0] == "assign_warming_levels"
    assert (steps[0]["pass"], steps[0]["unit"]) == ("aggregate", "run")
    assert ops.index("assign_warming_levels") < ops.index("read_leaf")
    assert ops.index("check_whole_spans") + 1 == ops.index("warming_span_mean")
    assert "window_mean" not in ops and ops.count("count_members") == 2
    assert ops.index("split_warming_label") > ops.index("pool_blocks")
    assert ops.index("target_coverage") > ops.index("split_warming_label")
    assert steps[ops.index("check_whole_spans")]["reads"][0] == 1
    assert document["config"]["validated"]["stats"]["warming_levels"]["levels"] == [1.5, 2.0]
    last = steps[-1]["dims_out"]
    assert last.index("warming_level") + 1 == last.index("window")


def test_pooled_labels_years_and_counts_after_the_checks() -> None:
    document = CASES["pooled"]
    ops = _ops("pooled")
    assert "label_years" in ops and "window_mean" not in ops
    assert ops.index("read_leaves") < ops.index("label_years") < ops.index("label_levels")
    assert document["refusals"] == []
    assert document["leaves"] == {
        "declared": 3,
        "excluded": 0,
        "read": 3,
        "refused": 0,
        "written": 3,
    }
    stats = document["config"]["validated"]["stats"]
    assert stats["time_reduction"] == "pooled" and stats["model_dims"] == ["gcm"]
    mean = next(s for s in document["steps"] if s["op"] == "sample_mean")
    assert "year" in mean["dims_in"] and "year" not in mean["dims_out"]
    counts = [s for s in document["steps"] if s["op"] == "count_members"]
    assert [(c["kind"], c["params"]["adds"]) for c in counts] == [
        ("reduce", ["n_models"]),
        ("join", ["n_sample", "n_members"]),
    ]
    assert ops.index("check_quantile_order") < len(ops) - 1 - ops[::-1].index("count_members")
    share = next(s for s in document["steps"] if s["op"] == "weight_share")
    pool = next(s for s in document["steps"] if s["op"] == "pool_leaves")
    assert share["reads"][0] == pool["n"] and share["dims_in"] == pool["dims_out"]
    names = [c["name"] for c in document["outputs"][-1]["columns"]]
    assert names[-4:] == ["n_members", "n_sample", "n_models", "weight_share"]


def test_per_year_keeps_years_and_refuses_no_short_window() -> None:
    document = CASES["per_year"]
    ops = _ops("per_year")
    assert "keep_years" in ops and "refuse_short_window" not in ops and "label_years" not in ops
    stats = document["config"]["validated"]["stats"]
    assert stats["time_reduction"] == "per_year" and stats["windows"] == [] and stats["years"]
    assert document["refusals"] == []
    assert "year" in document["steps"][-1]["dims_out"]


def test_join_multiply_joins_at_the_source_and_multiplies_by_the_column() -> None:
    document = CASES["join_multiply"]
    ops = _ops("join_multiply")
    assert ops[:5] == ["read_leaf", "refuse_statistics", "join", "multiply", "apply_weights"]
    join, multiply = document["steps"][2], document["steps"][3]
    assert join["params"]["at"] == "source" and multiply["params"] == {
        "op": "multiply", "at": "source", "by": join["params"]["name"],
    }  # fmt: skip
    assert (join["transforms"], multiply["transforms"]) == (False, True)
    assert not {join["id"], multiply["id"]} & {
        end for p in document["order_constraints"] for end in (p["before"], p["after"])
    }  # the library states no order for them: not stated, never commuting
    assert "factor_cols" not in json.dumps(document["config"]["validated"])
    assert {i["role"] for i in document["inputs"]} == {"tree", "weights", "join_table"}
    config = document["config"]["validated"]
    assert config["join"][0]["at"] == "source" and config["step"][0]["by"] == "price"


def test_passthrough_has_no_weights_and_a_null_coverage() -> None:
    document = CASES["passthrough"]
    ops = _ops("passthrough")
    assert "passthrough" not in ops and "apply_weights" not in ops and "weight_share" not in ops
    assert "target_coverage" not in ops
    assert document["target_coverage"] is None
    assert "weights" not in document["config"]["validated"]
    assert all(i["role"] != "weights" for i in document["inputs"])
    tree = document["inputs"][0]
    assert tree["role"] == "tree" and "produced_by" not in tree


def _pairs(name: str) -> dict[tuple[str, str], str]:
    """``(after, before)`` to the reason, from the order constraints of a case."""
    return {(p["after"], p["before"]): p["reason"] for p in CASES[name]["order_constraints"]}


def test_default_states_the_pairs_that_matter() -> None:
    pairs = _pairs("default")
    assert list(pairs) == [
        ("sample_quantiles", "subtract"),
        ("sample_quantiles", "apply_weights"),
        ("sample_quantiles", "window_mean"),
        ("sample_quantiles", "pool_leaves"),
    ]
    for reason in pairs.values():
        assert reason.startswith("A quantile is not linear in the pooled draws")
    assert not any(after == "sample_mean" for after, _ in pairs)  # a mean gets no such edge


def test_every_case_states_its_pairs_and_cites_each() -> None:
    for name in READ_CASES:
        stated = {f"{after}>{before}" for after, before in _pairs(name)}
        assert stated == set(CITES[name]["pairs"]), name
        for found in CITES[name]["pairs"].values():
            assert found and all(_CITE.match(c) for c in found)
    assert ("sample_quantiles", "apply_weights") in _pairs("pooled")
    assert ("sample_quantiles", "window_mean") in _pairs("passthrough")
    assert ("sample_quantiles", "assign_warming_levels") in _pairs("warming")
    assert ("sample_mean", "assign_warming_levels") in _pairs("warming")
    assert ("sample_quantiles", "warming_span_mean") in _pairs("warming")
    assert not _pairs("stage_aggregate")


def test_a_check_is_in_no_pair_and_no_step_reads_one() -> None:
    for name in READ_CASES:
        steps = CASES[name]["steps"]
        kind = {s["id"]: s["kind"] for s in steps}
        for after, before in _pairs(name):
            assert kind[after] != "check" and kind[before] != "check"
        for step in steps:
            assert all(steps[r - 1]["kind"] != "check" for r in step["reads"])


def test_a_target_coverage_holds_exactly_one_anchor() -> None:
    for name in READ_CASES:
        cover = CASES[name].get("target_coverage")
        if cover is None:
            continue
        assert ("at_step" in cover) != ("at_input" in cover), name
        if "at_step" in cover:
            assert CASES[name]["steps"][cover["at_step"] - 1]["op"] == "apply_weights"


def test_the_leaf_file_and_the_columns_of_every_case() -> None:
    for name in READ_CASES:
        document = CASES[name]
        steps = {s["op"]: s for s in document["steps"]}
        if "write_leaf" in steps:
            assert steps["write_leaf"]["dims_out"] == ["target_ordinal", "ISO", "ID_1", "year"]
            leaves = next(o for o in document["outputs"] if o["id"] == "leaves")
            assert [c["name"] for c in leaves["columns"]] == [
                "target_ordinal", "ISO", "ID_1", "year", "total_damages", "weight_share",
            ]  # fmt: skip
        if "read_leaves" in steps:
            assert steps["read_leaves"]["dims_out"] == ["target_ordinal", "year"]
            if "write_leaf" in steps:
                assert steps["write_leaf"]["n"] in steps["read_leaves"]["reads"]
        stats = next((o for o in document["outputs"] if o["id"] == "statistics"), None)
        if stats is None:
            continue
        names = [c["name"] for c in stats["columns"]]
        last = document["steps"][-1]["dims_out"]
        assert names[: len(last)] == last
        assert names[-1] == ("weight_share" if "weight_share" in steps else "plain_median")
        assert "total_damages" in names and "plain_median" in names
    warming = next(o for o in CASES["warming"]["outputs"] if o["id"] == "statistics")
    assert [c["name"] for c in warming["columns"]][-5:] == [
        "plain_median", "n_members", "n_models", "n_bin_members", "weight_share",
    ]  # fmt: skip


# --- the same verdict from jsonschema, when it imports -----------------------------------------


def _variants(name: str) -> list[dict[str, Any]]:
    base = copy.deepcopy(CASES[name])
    out = [base]
    for mutate in (
        lambda d: d.update(root="synthetic"),
        lambda d: d["config"].update(path="../x.toml"),
        lambda d: d["steps"][0].update(transforms="maybe"),
        lambda d: d["steps"][0].pop("id"),
        lambda d: d.update(order_constraints=[{"before": "read_leaf", "after": "x"}]),
        lambda d: d["steps"][0].update(extra=1),
        lambda d: d["steps"][0].pop("params"),
        lambda d: d.update(include_mean=1),
        lambda d: d.update(schema_version=True),
        lambda d: d["library"].update(commit="XYZ"),
        lambda d: d["inputs"][0].update(path="/abs/path"),
        lambda d: d["leaves"].update(declared=-1),
        lambda d: d["passes"][0].update(name="other"),
        lambda d: d.update(created="2026-03-02"),
        lambda d: d.update(stage="x"),
        lambda d: d.update(refusals=[{"check": "BAD", "unit": "run", "count": 0, "reason": ""}]),
        lambda d: d.update(target_coverage={"at_step": 0}),
        lambda d: d.update(year_coverage={"recorded": True, "statement": "s"}),
    ):
        copy_ = copy.deepcopy(base)
        try:
            mutate(copy_)
        except (KeyError, IndexError, AttributeError, TypeError):
            continue
        out.append(copy_)
    return out


def test_jsonschema_and_the_validator_agree_on_every_fixture(
    schema: dict[str, Any], dryrun_schema: dict[str, Any]
) -> None:
    jsonschema = pytest.importorskip("jsonschema")
    pairs = ((schema, "manifest"), (dryrun_schema, "dryrun"))
    checked = 0
    for name in CASES:
        documents = [(name, CASES[name])]
        if name not in MANIFEST_ONLY:
            documents.append(
                (name, json.loads((FIXTURES / f"{name}.dryrun.json").read_text("utf-8")))
            )
        documents += [(name, v) for v in _variants(name)[1:]]
        for _, document in documents:
            for sch, _label in pairs:
                theirs = jsonschema.Draft202012Validator(sch).is_valid(document)
                ours = validate(document, sch) == []
                assert theirs == ours, (name, validate(document, sch)[:2])
                checked += 1
    assert checked > 200
    jsonschema.Draft202012Validator.check_schema(schema)
    jsonschema.Draft202012Validator.check_schema(dryrun_schema)


def test_no_registry_op_named_passthrough_and_the_counts_may_join(
    contract: contracts.Contract,
) -> None:
    assert "passthrough" not in contract.registry.ops
    assert contract.registry.ops["count_members"].kinds == ("reduce", "join")


def test_value_preserving_steps_are_linear_and_split_targets_reads_the_apply_step() -> None:
    preserving = {
        "label_levels", "attach_model_weight", "stack_statistics", "attach_target_ids",
        "order_rows", "split_warming_label", "pool_leaves", "pool_blocks", "label_years",
    }  # fmt: skip
    for name in READ_CASES:
        steps = CASES[name]["steps"]
        for step in steps:
            if step["op"] in preserving:
                assert step["linear"] is True, (name, step["op"])
            if step["op"] == "split_targets":
                (read,) = step["reads"]
                assert steps[read - 1]["op"] == "apply_weights"
                assert step["dims_in"] == ["ISO", "ID_1", "year"] and step["dims_out"] == [
                    "ISO",
                    "ID_1",
                ]
            if step["op"] == "target_coverage":
                ops = [steps[r - 1]["op"] for r in step["reads"]]
                assert ops in (["apply_weights", "weight_share"], ["weight_share"]), name
            if step["op"] == "weight_share":
                assert next(steps[r - 1]["op"] for r in step["reads"]) == "pool_leaves"
    assert CASES["warming"]["config"]["validated"]["stats"]["warming_levels"]["half_width"] == 0.25
    assert CASES["join_multiply"]["steps"][2]["params"]["keys"] == {"hierid": "hierid"}
