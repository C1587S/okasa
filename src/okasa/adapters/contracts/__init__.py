"""Vendored contracts of the libraries okasa reads documents from.
This module is experimental. It warns once with ``okasa.ExperimentalWarning``.

A contract is a manifest schema per version, an op registry and a source record. A schema the
library has not published yet is the draft: its file is ``manifest.draft.schema.json`` and its
version is the text ``draft``. The files are
copies. The library's own files replace them on the day it publishes them. okasa never imports
the library. This module loads the copies, validates a document against a schema, derives the
dry-run schema from the manifest schema and strips the measurements from a document.
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from functools import cache
from importlib import resources
from typing import Any

__all__ = [
    "ANNOTATION_KEYWORDS",
    "DRAFT",
    "SUPPORTED_KEYWORDS",
    "Contract",
    "Registry",
    "RegistryOp",
    "SchemaError",
    "Version",
    "derive_dryrun",
    "dump",
    "load_contract",
    "strip_measurements",
    "validate",
]

#: The keywords the validator applies. A schema that uses another one is refused at load.
SUPPORTED_KEYWORDS: frozenset[str] = frozenset(
    {
        "type",
        "enum",
        "const",
        "properties",
        "required",
        "additionalProperties",
        "items",
        "$ref",
        "minimum",
        "maximum",
        "minItems",
        "minLength",
        "pattern",
    }
)
#: Keywords the validator reads and ignores.
ANNOTATION_KEYWORDS: frozenset[str] = frozenset(
    {
        "$schema",
        "$id",
        "$comment",
        "$defs",
        "title",
        "description",
        "x-measurement",
        "x-dryrun",
    }
)

_MAX_SHOWN = 60
_VERSION_FILE = re.compile(r"^manifest\.(?:v([0-9]+)|(draft))\.schema\.json$")
#: The version of a schema the library has not published.
DRAFT = "draft"
#: A schema version: an integer the library publishes, or ``draft``.
Version = int | str


class SchemaError(ValueError):
    """A contract file is missing, stale or uses a keyword the validator does not know."""


@dataclass(frozen=True)
class RegistryOp:
    """One op of the registry: a name, the list it came in and one sentence."""

    name: str
    since: int
    meaning: str
    kinds: tuple[str, ...]
    retired: int | None = None
    replaced_by: str | None = None


@dataclass(frozen=True)
class Registry:
    """The op registry of a contract."""

    list_version: int
    draft: bool
    ops: Mapping[str, RegistryOp]
    kinds: Mapping[str, str]


@dataclass(frozen=True)
class Contract:
    """The vendored files of one library."""

    name: str
    draft: bool
    commit: str | None
    registry: Registry

    def versions(self) -> tuple[Version, ...]:
        """The schema versions this copy holds: the draft first, then the integers ascending."""
        return _versions(self.name)

    def manifest_text(self, version: Version) -> str:
        """The vendored manifest schema of ``version``, as the file holds it."""
        if version not in self.versions():
            raise SchemaError(f"{self.name} has no manifest schema of version {version}")
        return _read(self.name, _schema_file(version))

    def manifest_schema(self, version: Version) -> dict[str, Any]:
        """The manifest schema of ``version``."""
        schema: dict[str, Any] = json.loads(self.manifest_text(version))
        return schema

    def dryrun_schema(self, version: Version) -> dict[str, Any]:
        """The dry-run schema of ``version``, derived from the manifest schema."""
        return copy.deepcopy(_dryrun(self.name, version))


def dump(value: Any) -> str:
    """The text of a JSON value as every contract file writes it."""
    return json.dumps(value, indent=2, ensure_ascii=False) + "\n"


# --- loading -----------------------------------------------------------------------------------


def _folder(name: str) -> Any:
    return resources.files("okasa.adapters.contracts") / name


def _read_bytes(name: str, file: str) -> bytes:
    path = _folder(name) / file
    try:
        data: bytes = path.read_bytes()
        return data
    except (FileNotFoundError, OSError) as error:
        raise SchemaError(f"contract {name} has no file {file}") from error


def _read(name: str, file: str) -> str:
    return _read_bytes(name, file).decode("utf-8")


def _schema_file(version: Version) -> str:
    return f"manifest.{version if version == DRAFT else f'v{version}'}.schema.json"


@cache
def _versions(name: str) -> tuple[Version, ...]:
    numbers: list[int] = []
    draft = False
    for entry in _folder(name).iterdir():
        match = _VERSION_FILE.match(entry.name)
        if match and match.group(2):
            draft = True
        elif match:
            numbers.append(int(match.group(1)))
    return ((DRAFT,) if draft else ()) + tuple(sorted(numbers))


def _registry(data: Mapping[str, Any]) -> Registry:
    ops: dict[str, RegistryOp] = {}
    for item in data["ops"]:
        ops[item["name"]] = RegistryOp(
            name=item["name"],
            since=item["since"],
            meaning=item["meaning"],
            kinds=tuple(item["kinds"]),
            retired=item.get("retired"),
            replaced_by=item.get("replaced_by"),
        )
    return Registry(
        list_version=data["list_version"],
        draft=bool(data.get("draft", False)),
        ops=ops,
        kinds={k["name"]: k["meaning"] for k in data["kinds"]},
    )


def _check_refs(name: str, version: Version, schema: Mapping[str, Any]) -> None:
    for _, node in schema_nodes(schema):
        ref = node.get("$ref")
        if ref is not None:
            try:
                _resolve(schema, ref)
            except SchemaError as error:
                raise SchemaError(f"contract {name}: manifest schema {version}: {error}") from error


@cache
def load_contract(name: str) -> Contract:
    """Load the vendored contract ``name``.

    Raises ``SchemaError`` when a file is missing, when a hash of ``SOURCE.json`` differs from the
    file, or when a schema uses a keyword the validator does not support.
    """
    from okasa._experimental import experimental

    experimental("documents")
    try:
        source = json.loads(_read(name, "SOURCE.json"))
    except json.JSONDecodeError as error:
        raise SchemaError(f"contract {name}: SOURCE.json is not JSON") from error
    for file, expected in source["files"].items():
        found = hashlib.sha256(_read_bytes(name, file)).hexdigest()
        if found != expected:
            raise SchemaError(f"contract {name}: {file} differs from the hash of SOURCE.json")
    versions = _versions(name)
    if not versions:
        raise SchemaError(f"contract {name} holds no manifest schema")
    for version in versions:
        schema = json.loads(_read(name, _schema_file(version)))
        _check_refs(name, version, schema)
        bad = unsupported_keywords(schema)
        if bad:
            raise SchemaError(
                f"contract {name}: manifest schema {version} uses keywords the validator "
                f"does not support: {', '.join(bad)}"
            )
    try:
        registry = _registry(json.loads(_read(name, "ops.json")))
    except (KeyError, TypeError, ValueError) as error:
        raise SchemaError(f"contract {name}: ops.json is malformed ({error!r})") from error
    return Contract(
        name=name,
        draft=bool(source.get("draft", False)),
        commit=source.get("commit"),
        registry=registry,
    )


@cache
def _dryrun(name: str, version: Version) -> dict[str, Any]:
    return derive_dryrun(load_contract(name).manifest_schema(version))


# --- walking a schema --------------------------------------------------------------------------


def _children(schema: Mapping[str, Any]) -> list[tuple[str, Mapping[str, Any]]]:
    """The sub-schemas of a node as (role, schema). A role is ``property`` for a value of
    ``properties`` and a keyword name for the others."""
    out: list[tuple[str, Mapping[str, Any]]] = []
    for key in ("properties", "$defs"):
        group = schema.get(key)
        if isinstance(group, Mapping):
            out.extend(("property" if key == "properties" else "def", v) for v in group.values())
    items = schema.get("items")
    if isinstance(items, Mapping):
        out.append(("items", items))
    extra = schema.get("additionalProperties")
    if isinstance(extra, Mapping):
        out.append(("additionalProperties", extra))
    return out


def schema_nodes(
    schema: Mapping[str, Any], role: str = "root"
) -> list[tuple[str, Mapping[str, Any]]]:
    """Every schema node under ``schema``, itself first, with its role."""
    found: list[tuple[str, Mapping[str, Any]]] = [(role, schema)]
    inner = schema.get("x-dryrun")
    if isinstance(inner, Mapping):
        found.append(("x-dryrun", inner))
    for child_role, child in _children(schema):
        found.extend(schema_nodes(child, child_role))
    return found


def unsupported_keywords(schema: Mapping[str, Any]) -> list[str]:
    """The keywords of ``schema`` that are neither supported nor annotations, sorted."""
    known = SUPPORTED_KEYWORDS | ANNOTATION_KEYWORDS
    return sorted({key for _, node in schema_nodes(schema) for key in node if key not in known})


# --- validation --------------------------------------------------------------------------------

_TYPES = {
    "object": lambda v: isinstance(v, dict),
    "array": lambda v: isinstance(v, list),
    "string": lambda v: isinstance(v, str),
    "boolean": lambda v: isinstance(v, bool),
    "null": lambda v: v is None,
    "integer": lambda v: (
        (isinstance(v, int) and not isinstance(v, bool))
        or (isinstance(v, float) and v.is_integer())
    ),
    "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
}


def _show(value: Any) -> str:
    """A value as an error quotes it. Nothing longer than 60 characters is quoted."""
    if isinstance(value, str):
        text = repr(value)
        return text if len(text) <= _MAX_SHOWN else f"a string of {len(value)} characters"
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (list, dict)):
        text = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
        if len(text) <= _MAX_SHOWN:
            return text
        return f"an {'array' if isinstance(value, list) else 'object'} of {len(value)} items"
    return str(value)


def _plain(value: Any) -> str:
    """A value as the list of an ``enum`` shows it."""
    if isinstance(value, str):
        return value
    return _show(value)


def _same(a: Any, b: Any) -> bool:
    """Equal in type and value. A boolean is never a number."""
    if isinstance(a, bool) or isinstance(b, bool):
        return isinstance(a, bool) and isinstance(b, bool) and a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return a == b
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(_same(x, y) for x, y in zip(a, b, strict=True))
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(_same(a[k], b[k]) for k in a)
    return type(a) is type(b) and a == b


def _pointer(path: tuple[str, ...]) -> str:
    return "/" + "/".join(p.replace("~", "~0").replace("/", "~1") for p in path)


def validate(instance: Any, schema: Mapping[str, Any]) -> list[str]:
    """Errors of ``instance`` against ``schema``, in document order, as ``<path>: <message>``.

    The validator applies the keywords of ``SUPPORTED_KEYWORDS``. A ``$ref`` is local to
    ``#/$defs``. An empty list means the instance is valid.
    """
    errors: list[str] = []
    _check(instance, schema, schema, (), errors)
    return errors


def _resolve(root: Mapping[str, Any], ref: str) -> Mapping[str, Any]:
    prefix = "#/$defs/"
    if not ref.startswith(prefix):
        raise SchemaError(f"$ref {ref!r} is not local to #/$defs")
    try:
        found = root["$defs"][ref[len(prefix) :]]
    except (KeyError, TypeError) as error:
        raise SchemaError(f"$ref {ref!r} has no target") from error
    if not isinstance(found, Mapping):
        raise SchemaError(f"$ref {ref!r} is not a schema")
    return found


def _check(
    value: Any,
    schema: Mapping[str, Any],
    root: Mapping[str, Any],
    path: tuple[str, ...],
    errors: list[str],
) -> None:
    def fail(message: str) -> None:
        errors.append(f"{_pointer(path)}: {message}")

    if "$ref" in schema:
        _check(value, _resolve(root, schema["$ref"]), root, path, errors)
    if "type" in schema:
        names = schema["type"] if isinstance(schema["type"], list) else [schema["type"]]
        if not any(_TYPES[n](value) for n in names):
            shown = " or ".join(names)
            fail(f"{_show(value)} is not of type {shown}")
            return
    if "enum" in schema and not any(_same(value, option) for option in schema["enum"]):
        fail(f"{_show(value)} is not one of {', '.join(_plain(o) for o in schema['enum'])}")
    if "const" in schema and not _same(value, schema["const"]):
        fail(f"{_show(value)} is not the constant {_show(schema['const'])}")
    if isinstance(value, str):
        if "minLength" in schema and len(value) < schema["minLength"]:
            fail(f"{_show(value)} is shorter than {schema['minLength']} characters")
        if "pattern" in schema and re.search(schema["pattern"], value) is None:
            fail(f"{_show(value)} does not match the pattern {_show(schema['pattern'])}")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if "minimum" in schema and value < schema["minimum"]:
            fail(f"{_show(value)} is less than the minimum of {_show(schema['minimum'])}")
        if "maximum" in schema and value > schema["maximum"]:
            fail(f"{_show(value)} is more than the maximum of {_show(schema['maximum'])}")
    if isinstance(value, dict):
        _check_object(value, schema, root, path, errors)
    if isinstance(value, list):
        if "minItems" in schema and len(value) < schema["minItems"]:
            fail(f"{_show(value)} has fewer than {schema['minItems']} items")
        items = schema.get("items")
        if isinstance(items, Mapping):
            for index, item in enumerate(value):
                _check(item, items, root, (*path, str(index)), errors)


def _check_object(
    value: dict[str, Any],
    schema: Mapping[str, Any],
    root: Mapping[str, Any],
    path: tuple[str, ...],
    errors: list[str],
) -> None:
    for name in schema.get("required", []):
        if name not in value:
            errors.append(f"{_pointer(path)}: {name!r} is a required property")
    properties = schema.get("properties", {})
    extra = schema.get("additionalProperties", True)
    for key, item in value.items():
        if key in properties:
            _check(item, properties[key], root, (*path, key), errors)
        elif extra is False:
            errors.append(f"{_pointer((*path, key))}: {key!r} is not an allowed property")
        elif isinstance(extra, Mapping):
            _check(item, extra, root, (*path, key), errors)


# --- derivation --------------------------------------------------------------------------------


def _is_measurement(schema: Any) -> bool:
    return isinstance(schema, Mapping) and schema.get("x-measurement") is True


def _drop_measurements(node: dict[str, Any]) -> None:
    properties = node.get("properties")
    if isinstance(properties, dict):
        gone = [name for name, sub in properties.items() if _is_measurement(sub)]
        for name in gone:
            del properties[name]
        required = node.get("required")
        if gone and isinstance(required, list):
            node["required"] = [n for n in required if n not in gone]
            if not node["required"]:
                del node["required"]
    for _, child in _children(node):
        if isinstance(child, dict):
            _drop_measurements(child)


def _apply_dryrun(node: dict[str, Any]) -> None:
    inner = node.get("x-dryrun")
    if isinstance(inner, dict):
        for key, value in inner.items():
            node[key] = value
        del node["x-dryrun"]
    for _, child in _children(node):
        if isinstance(child, dict):
            _apply_dryrun(child)


def _refs(node: Mapping[str, Any], skip_defs: bool) -> set[str]:
    found: set[str] = set()
    if isinstance(node.get("$ref"), str):
        found.add(node["$ref"])
    for role, child in _children(node):
        if skip_defs and role == "def":
            continue
        found |= _refs(child, skip_defs)
    return found


def _prune_defs(schema: dict[str, Any]) -> None:
    defs = schema.get("$defs")
    if not isinstance(defs, dict):
        return
    reached: set[str] = set()
    pending = _refs(schema, skip_defs=True)
    prefix = "#/$defs/"
    while pending:
        ref = pending.pop()
        name = ref[len(prefix) :] if ref.startswith(prefix) else ref
        if name in reached or name not in defs:
            continue
        reached.add(name)
        pending |= _refs(defs[name], skip_defs=False) - {f"{prefix}{n}" for n in reached}
    for name in [n for n in defs if n not in reached]:
        del defs[name]


def derive_dryrun(manifest: Mapping[str, Any]) -> dict[str, Any]:
    """The dry-run schema of a manifest schema, by the rule in the manifest schema's ``$comment``.

    First every property marked ``x-measurement`` leaves its object's ``properties`` and
    ``required``. Then each ``x-dryrun`` replaces the keywords it holds. Then each ``$defs`` entry
    that no ``$ref`` reaches from the root is removed, until none is left. Key order is kept.
    """
    schema: dict[str, Any] = copy.deepcopy(dict(manifest))
    _drop_measurements(schema)
    _apply_dryrun(schema)
    _prune_defs(schema)
    return schema


def strip_measurements(document: Mapping[str, Any], manifest: Mapping[str, Any]) -> dict[str, Any]:
    """The document without its measurements, as a dry run of the same run.

    ``manifest`` is the manifest schema. The walk follows ``$ref`` and ``items``. It drops each key
    whose property schema is a measurement, then sets ``document`` to ``dry-run``.
    """
    stripped = _strip(document, manifest, manifest)
    if not isinstance(stripped, dict):
        raise SchemaError("a document is an object")
    stripped["document"] = "dry-run"
    return stripped


def _strip(value: Any, schema: Mapping[str, Any], root: Mapping[str, Any]) -> Any:
    if "$ref" in schema:
        inner = _resolve(root, schema["$ref"])
        return _strip(value, {**inner, **{k: v for k, v in schema.items() if k != "$ref"}}, root)
    if isinstance(value, dict):
        properties = schema.get("properties", {})
        out: dict[str, Any] = {}
        for key, item in value.items():
            sub = properties.get(key)
            if sub is None:
                extra = schema.get("additionalProperties")
                out[key] = _strip(item, extra, root) if isinstance(extra, Mapping) else item
            elif not _is_measurement(sub):
                kept = _strip(item, sub, root)
                emptied = isinstance(item, dict) and item and kept == {}
                if emptied and key not in schema.get("required", []):
                    continue  # an optional object that held only measurements
                out[key] = kept
        return out
    if isinstance(value, list):
        items = schema.get("items")
        if isinstance(items, Mapping):
            return [_strip(item, items, root) for item in value]
    return copy.deepcopy(value)
