"""Export a resolved model as plain data, for viewers and for tests."""

from __future__ import annotations

from typing import Any

from okasa.semantics.model import (
    BoundData,
    Check,
    Dim,
    EdgeView,
    NodeView,
    SemanticModel,
    VariantSetModel,
)
from okasa.spec.models import DataNode, ExternalNode, OpNode

__all__ = ["PAYLOAD_VERSION", "model_payload"]

#: Version of the payload that viewers read. It changes when keys change.
PAYLOAD_VERSION = "0.1"


def _dim(dim: Dim) -> dict[str, Any]:
    return {"name": dim.name, "size": dim.size, "role": dim.role, "origin": dim.origin}


def _check(check: Check) -> dict[str, Any]:
    return {
        "label": check.label,
        "status": check.status,
        "node": check.node,
        "detail": check.detail,
    }


def _bound(bound: BoundData) -> dict[str, Any]:
    return {
        "format": bound.format,
        "name": bound.name,
        "sizes": dict(bound.sizes),
        "chunks": dict(bound.chunks) if bound.chunks is not None else None,
        "dtype": bound.dtype,
        "nbytes": bound.nbytes,
        "disk_bytes": bound.disk_bytes,
        "variables": list(bound.variables),
        "lazy": bound.lazy,
    }


def _node(node: NodeView) -> dict[str, Any]:
    spec = node.spec
    out: dict[str, Any] = {
        "id": node.id,
        "kind": node.kind,
        "label": node.label,
        "dims": None if node.dims is None else [_dim(d) for d in node.dims],
        "inputs": list(node.inputs),
        "outputs": list(node.outputs),
        "groups": list(node.groups),
        "status": node.status,
        "checks": [_check(c) for c in node.checks],
        "notes": list(spec.notes),
        "description": spec.description,
    }
    if spec.code is not None:
        out["code"] = spec.code.model_dump(exclude_none=True)
    if isinstance(spec, OpNode):
        out["symbol"] = node.symbol
        out["op"] = spec.op
        out["formula"] = "\n".join(spec.formula_lines) or None
        out["changes"] = [
            {"dim": c.name, "kind": c.kind, "into": c.into, "source": list(c.source)}
            for c in node.changed()
        ]
    if isinstance(spec, DataNode):
        out["glyph"] = spec.glyph
        out["format"] = spec.format
        out["units"] = spec.units
        out["normalization"] = spec.normalization
    if isinstance(spec, ExternalNode):
        out["system"] = spec.system
    if node.bound is not None:
        out["bound"] = _bound(node.bound)
    return out


def _edge(edge: EdgeView) -> dict[str, Any]:
    return {
        "key": edge.key,
        "source": edge.source,
        "target": edge.target,
        "kind": edge.kind,
        "port": edge.port,
        "label": edge.label,
    }


def _flow(model: SemanticModel) -> dict[str, Any]:
    provenance = model.spec.provenance
    return {
        "payload_version": PAYLOAD_VERSION,
        "kind": "flow",
        "id": model.id,
        "title": model.title,
        "subtitle": model.subtitle,
        "mode": model.mode,
        "provenance": provenance.model_dump(exclude_none=True) if provenance else None,
        "nodes": {n.id: _node(n) for n in model.nodes},
        "edges": [_edge(e) for e in model.edges],
        "groups": [
            {"id": g.id, "kind": g.kind, "label": g.label, "members": list(g.members)}
            for g in model.groups
        ],
        "dims": [_dim(d) for d in model.dims],
        "checks": [_check(c) for c in model.checks],
    }


def model_payload(model: SemanticModel | VariantSetModel) -> dict[str, Any]:
    """Return a JSON-serializable description of a resolved model.

    Node ids in a variant set are prefixed with the variant id, as
    ``variant/node``, so they stay unique in one figure.
    """
    if isinstance(model, SemanticModel):
        return _flow(model)
    nodes: dict[str, Any] = {}
    edges: list[dict[str, Any]] = []
    for variant in model.variants:
        for node in variant.model.nodes:
            item = _node(node)
            item["variant"] = variant.id
            nodes[f"{variant.id}/{node.id}"] = item
        for edge in variant.model.edges:
            item = _edge(edge)
            item["source"] = f"{variant.id}/{edge.source}"
            item["target"] = f"{variant.id}/{edge.target}"
            item["variant"] = variant.id
            edges.append(item)
    provenance = model.spec.provenance
    return {
        "payload_version": PAYLOAD_VERSION,
        "kind": "variants",
        "id": model.id,
        "title": model.title,
        "subtitle": model.subtitle,
        "mode": model.mode,
        "provenance": provenance.model_dump(exclude_none=True) if provenance else None,
        "stages": [{"id": s.id, "label": s.title} for s in model.stages],
        "variants": [{"id": v.id, "label": v.label, "note": v.note} for v in model.variants],
        "baseline": model.baseline,
        "nodes": nodes,
        "edges": edges,
        "dims": [_dim(d) for d in model.dims],
        "checks": [_check(c) for c in model.checks],
    }
