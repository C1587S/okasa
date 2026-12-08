"""Plain-data snapshot of the v0.2 fields of a semantic model.

Only fields that exist in v0.2 are written, so additions of later versions
(rows, links, tracks, ``Check.key``) never change a snapshot. Regenerate the
stored copies only on purpose:

    python -c "from tests.unit.model_snapshot import write_snapshots; write_snapshots()"
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import okasa as dt
from okasa.semantics import SemanticModel, VariantSetModel

ROOT = Path(__file__).resolve().parents[2]
EXAMPLES = ROOT / "examples"
STORE = Path(__file__).resolve().parent / "fixtures" / "model_v02"

_DIM = ("name", "size", "role", "shade", "label", "symbol", "origin")
_CHANGE = ("name", "kind", "into", "source", "before", "after")
_CHECK = ("label", "status", "node", "detail")
_ISSUE = ("severity", "message", "node")
_NODE = (
    "id",
    "kind",
    "dims",
    "inputs",
    "outputs",
    "rank",
    "changes",
    "input_dims",
    "checks",
    "groups",
    "resolved_glyph",
    "label",
    "short",
    "symbol",
    "glyph",
    "status",
)
_EDGE = ("source", "target", "kind", "port", "label", "dims", "dependency", "key")
_GROUP = ("id", "kind", "members", "label", "sublabel", "tag", "default")

_FIELDS = {
    "DimChange": _CHANGE,
    "Check": _CHECK,
    "Issue": _ISSUE,
    "NodeView": _NODE,
    "EdgeView": _EDGE,
    "GroupView": _GROUP,
}


def _plain(value: Any) -> Any:
    name = type(value).__name__
    if name == "Dim":  # one compact list per dimension, in the order of _DIM
        return [getattr(value, f) for f in _DIM]
    if name in _FIELDS:
        return {f: _plain(getattr(value, f)) for f in _FIELDS[name]}
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    return value


def flow_snapshot(model: SemanticModel) -> dict[str, Any]:
    """Return the v0.2 fields of a flow model as plain data."""
    return {
        "id": model.id,
        "mode": model.mode,
        "nodes": _plain(model.nodes),
        "edges": _plain(model.edges),
        "groups": _plain(model.groups),
        "dims": _plain(model.dims),
        "main_path": list(model.main_path),
        "checks": _plain(model.checks),
        "issues": _plain(model.issues),
    }


def variants_snapshot(model: VariantSetModel) -> dict[str, Any]:
    """Return the v0.2 fields of a variant set model as plain data."""
    return {
        "id": model.id,
        "mode": model.mode,
        "baseline": model.baseline,
        "dims": _plain(model.dims),
        "issues": _plain(model.issues),
        "variants": [
            {
                "id": v.id,
                "label": v.label,
                "note": v.note,
                "model": flow_snapshot(v.model),
                "stage_nodes": {k: (n.id if n else None) for k, n in v.stage_nodes.items()},
                "stage_ops": {k: [n.id for n in ops] for k, ops in v.stage_ops.items()},
            }
            for v in model.variants
        ],
    }


def example_names() -> list[str]:
    """Names of the example folders that hold a spec."""
    return sorted(p.parent.name for p in EXAMPLES.glob("*/spec.yaml"))


def snapshot(name: str) -> dict[str, Any]:
    """Return the snapshot of one example in concept mode."""
    doc = dt.load(EXAMPLES / name / "spec.yaml")
    model = doc.model("concept")
    if isinstance(model, VariantSetModel):
        return variants_snapshot(model)
    return flow_snapshot(model)


def dumps(data: dict[str, Any]) -> str:
    """Stable JSON text of a snapshot."""
    return json.dumps(data, indent=0, ensure_ascii=False, sort_keys=True) + "\n"


def write_snapshots() -> None:
    """Write the stored snapshot of every example."""
    STORE.mkdir(parents=True, exist_ok=True)
    for name in example_names():
        (STORE / f"{name}.json").write_text(dumps(snapshot(name)), encoding="utf-8")
