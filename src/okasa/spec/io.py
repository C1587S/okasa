"""Read and write specs as JSON or YAML, and export the JSON Schema.

Output is deterministic. Equal specs give equal text.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated, Any

import yaml
from pydantic import Field, TypeAdapter, ValidationError

from okasa._version import SCHEMA_VERSION
from okasa.spec.execution import RunSet
from okasa.spec.models import FORMULA_TAGS, FlowSpec, VariantSetSpec

__all__ = [
    "SpecError",
    "dumps",
    "dumps_runs",
    "json_schema",
    "load_runs",
    "load_spec",
    "loads",
    "save_spec",
    "to_dict",
]

Document = FlowSpec | VariantSetSpec

_ADAPTER: TypeAdapter[Any] = TypeAdapter(
    Annotated[FlowSpec | VariantSetSpec, Field(discriminator="kind")]
)


_TAGS = ("data", "op", "external", "flow", "variants")


class SpecError(ValueError):
    """A spec is not valid. The message names the node and the field."""


def _where(loc: tuple[Any, ...], raw: Any) -> str:
    """Turn a pydantic location into words, with the id of the node when known."""
    parts: list[str] = []
    cursor: Any = raw
    for item in loc:
        if isinstance(item, int):
            ident = None
            if isinstance(cursor, list) and item < len(cursor):
                cursor = cursor[item]
                if isinstance(cursor, dict):
                    ident = cursor.get("id")
            else:
                cursor = None
            parts[-1:] = [f"{parts[-1]}[{item}]" if parts else f"[{item}]"]
            if ident is not None:
                parts[-1] += f" (id {ident!r})"
            continue
        if item in FORMULA_TAGS:
            continue  # the form of a formula, not a field
        if (
            item in _TAGS
            and (parts or item in ("flow", "variants"))
            and not (isinstance(cursor, dict) and item in cursor)
        ):
            continue  # discriminator tag, not a field
        parts.append(str(item))
        cursor = cursor.get(item) if isinstance(cursor, dict) else None
    return ".".join(parts) if parts else "spec"


def _spec_error(error: ValidationError, raw: Any, origin: str | None) -> SpecError:
    lines = []
    for item in error.errors():
        message = item["msg"]
        if message.startswith("Value error, "):
            message = message[len("Value error, ") :]
        lines.append(f"{_where(tuple(item['loc']), raw)}: {message}")
    head = f"{origin}: " if origin else ""
    count = len(lines)
    title = "invalid spec" if count == 1 else f"invalid spec ({count} problems)"
    return SpecError(f"{head}{title}\n  " + "\n  ".join(lines))


def from_dict(raw: Any, origin: str | None = None) -> Document:
    """Validate plain data and return a spec.

    Raises
    ------
    SpecError
        When the data is not a valid spec.
    """
    if not isinstance(raw, dict):
        raise SpecError(f"{origin or 'spec'}: expected a mapping at the top level")
    data = dict(raw)
    data.setdefault("kind", "variants" if "variants" in data else "flow")
    try:
        doc: Document = _ADAPTER.validate_python(data)
    except ValidationError as error:
        raise _spec_error(error, data, origin) from None
    return doc


def _clean_node(node: Any) -> dict[str, Any]:
    body = node.model_dump(mode="json", exclude_defaults=True)
    body.pop("id", None)
    body.pop("kind", None)
    return {"id": node.id, "kind": node.kind, **body}


def to_dict(spec: Document) -> dict[str, Any]:
    """Return a spec as plain data. Defaults are left out. Key order is fixed."""
    body = spec.model_dump(mode="json", exclude_defaults=True)
    for key in ("schema_version", "kind", "id", "title"):
        body.pop(key, None)
    out: dict[str, Any] = {
        "schema_version": spec.schema_version,
        "kind": spec.kind,
        "id": spec.id,
        "title": spec.title,
        **body,
    }
    if isinstance(spec, FlowSpec):
        if spec.nodes:
            out["nodes"] = [_clean_node(n) for n in spec.nodes]
    else:
        variants = []
        for variant, dumped in zip(spec.variants, out["variants"], strict=True):
            item = dict(dumped)
            if variant.nodes:
                item["nodes"] = [_clean_node(n) for n in variant.nodes]
            variants.append(item)
        out["variants"] = variants
    return out


def dumps(spec: Document, format: str = "yaml") -> str:
    """Serialize a spec to YAML or JSON text."""
    data = to_dict(spec)
    if format == "json":
        return json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    if format in ("yaml", "yml"):
        return yaml.safe_dump(
            data, sort_keys=False, allow_unicode=True, default_flow_style=None, width=100
        )
    raise ValueError(f"unknown format {format!r}. Use 'yaml' or 'json'")


def loads(text: str, format: str = "yaml", origin: str | None = None) -> Document:
    """Parse YAML or JSON text and return a spec."""
    try:
        raw = json.loads(text) if format == "json" else yaml.safe_load(text)
    except (json.JSONDecodeError, yaml.YAMLError) as error:
        raise SpecError(f"{origin or 'spec'}: cannot parse {format}: {error}") from None
    return from_dict(raw, origin)


def _format_of(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix == ".json":
        return "json"
    if suffix in (".yaml", ".yml"):
        return "yaml"
    raise SpecError(f"{path}: unknown spec format {suffix!r}. Use .yaml, .yml or .json")


def load_spec(path: str | Path) -> Document:
    """Read a spec file. The suffix selects YAML or JSON."""
    path = Path(path)
    fmt = _format_of(path)
    return loads(path.read_text(encoding="utf-8"), fmt, origin=str(path))


def save_spec(spec: Document, path: str | Path) -> Path:
    """Write a spec file. The suffix selects YAML or JSON."""
    path = Path(path)
    path.write_text(dumps(spec, _format_of(path)), encoding="utf-8")
    return path


def load_runs(path: str | Path) -> RunSet:
    """Read a run set file. The suffix selects YAML or JSON.

    Raises
    ------
    SpecError
        When the file is not a valid run set.
    """
    path = Path(path)
    fmt = _format_of(path)
    text = path.read_text(encoding="utf-8")
    try:
        raw = json.loads(text) if fmt == "json" else yaml.safe_load(text)
    except (json.JSONDecodeError, yaml.YAMLError) as error:
        raise SpecError(f"{path}: cannot parse {fmt}: {error}") from None
    if not isinstance(raw, dict):
        raise SpecError(f"{path}: expected a mapping at the top level")
    try:
        return RunSet.model_validate(raw)
    except ValidationError as error:
        raise _spec_error(error, raw, str(path)) from None


def dumps_runs(runs: RunSet, format: str = "yaml") -> str:
    """Serialize a run set to YAML or JSON text. Equal run sets give equal text."""
    body = runs.model_dump(mode="json", exclude_none=True)
    records = body.pop("records", [])
    for key in ("schema_version", "kind", "id"):
        body.pop(key, None)
    data = {
        "schema_version": runs.schema_version,
        "kind": runs.kind,
        "id": runs.id,
        **body,
        "records": records,
    }
    if format == "json":
        return json.dumps(data, indent=1, ensure_ascii=False) + "\n"
    if format in ("yaml", "yml"):
        return yaml.safe_dump(
            data, sort_keys=False, allow_unicode=True, default_flow_style=None, width=100
        )
    raise ValueError(f"unknown format {format!r}. Use 'yaml' or 'json'")


def json_schema(kind: str = "all") -> dict[str, Any]:
    """Return the JSON Schema of the spec.

    Parameters
    ----------
    kind
        ``"flow"``, ``"variants"`` or ``"all"`` for both.
    """
    if kind == "flow":
        schema = FlowSpec.model_json_schema()
    elif kind == "variants":
        schema = VariantSetSpec.model_json_schema()
    elif kind == "all":
        schema = _ADAPTER.json_schema()
        schema["title"] = "Okasa spec"
    else:
        raise ValueError(f"unknown schema kind {kind!r}. Use 'flow', 'variants' or 'all'")
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$comment": f"okasa spec schema, version {SCHEMA_VERSION}",
        **schema,
    }
