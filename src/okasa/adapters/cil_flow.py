"""The flow spec of a plan read from a cil_regionalization document (spec 4.9).
This module is internal.

Every layout draws this spec. It is written from the same data as the plan: one data node per
input and per output, one op node per step, and the edges of ``reads``, ``inputs`` and
``outputs``. A check changes no value and no step reads it, so it hangs off the step it reads.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING, Any

from okasa.adapters.cil_notation import DIM_NOTATION
from okasa.provenance.doctext import ARRAY_TITLES
from okasa.provenance.model import Gap, PlanGroup, Step
from okasa.spec.io import from_dict
from okasa.spec.models import FlowSpec

if TYPE_CHECKING:
    from okasa.adapters.cil_documents import _Reader

_TEX_SYMBOLS = {"V^hist": r"V^{\mathrm{hist}}", "ω": r"\omega"}


def _dimensions(steps: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """Every column name of ``dims_in`` and ``dims_out``, in first-seen order."""
    out: dict[str, Any] = {}
    for doc in steps:
        for name in [*doc["dims_in"], *doc["dims_out"]]:
            if name in out:
                continue
            symbol, role, meaning = DIM_NOTATION.get(name, (name, "other", ""))
            out[name] = {"symbol": symbol, "role": role, **({"label": meaning} if meaning else {})}
    return out


def build_flow(
    reader: _Reader,
    steps: Sequence[Step],
    groups: Sequence[PlanGroup],
    gaps: Sequence[Gap],
    kind: str,
) -> FlowSpec:
    """The spec of a read document. ``steps`` are the plan steps: the loads, then the document's."""
    data = reader.data
    docs: list[dict[str, Any]] = data["steps"]
    loads = [s for s in steps if s.op == "load"]
    ops = steps[len(loads) :]
    read_dims = reader._read_dims()
    nodes: list[dict[str, Any]] = []
    for inp, step in zip(data["inputs"], loads, strict=True):
        symbol = step.outputs[0].symbol or inp["id"]
        node: dict[str, Any] = {
            "id": step.id,
            "kind": "data",
            "label": step.title,
            "symbol": _TEX_SYMBOLS.get(symbol, symbol),
            "group": "1.0",
            "group_title": "Inputs",
        }
        if inp["id"] in read_dims:
            node["dims"] = list(read_dims[inp["id"]])
        if inp.get("format"):
            node["format"] = inp["format"]
        if step.produced_by:
            node["produced_by"] = [
                {"title": p.title, "source": p.source, "by": p.by, "note": p.note}
                for p in step.produced_by
            ]
        nodes.append(node)
    edges: list[dict[str, Any]] = []
    for doc, step in zip(docs, ops, strict=True):
        notation = reader.drawn.get(step.id)
        op: dict[str, Any] = {
            "id": step.id,
            "kind": "op",
            "label": step.title,
            "op": step.op,
            "transform": reader.changes[step.id],
            "commutes": step.commutes,
            "group": f"{step.group}.0",
            "group_title": step.group_title,
            "config": [
                {
                    "file": reader.place(data["config"]["path"]),
                    "key": key,
                    "value": reader.config_value(key),
                }
                for key in doc["keys"]
            ],
        }
        if notation is not None:
            if notation.formula_tex:
                op["formula"] = list(notation.formula_tex)
            if notation.concept:
                op["concept"] = notation.concept
            if notation.symbol:
                op["symbol"] = notation.symbol
        if step.level:
            op["level"] = step.level
        if step.meaning:
            op["caveats"] = [step.meaning]
        nodes.append(op)
        if step.id in reader.unknown:  # the spec model cannot follow it: a declared array
            rows = f"{step.id}.rows"
            held = ARRAY_TITLES.get(step.id.split(".")[0], step.title)
            node = {"id": rows, "kind": "data", "label": held, "dims": list(doc["dims_out"])}
            nodes.append(node)
            edges.append({"source": step.id, "target": rows, "kind": "data"})
        for name in dict.fromkeys(step.inputs):
            edges.append({"source": name, "target": step.id, "kind": "data"})
        for out_id in doc["outputs"]:
            file = next(o for o in data["outputs"] if o["id"] == out_id)
            nodes.append(
                {
                    "id": f"out.{out_id}",
                    "kind": "data",
                    "label": f"{out_id.replace('_', ' ').capitalize()}",
                    "dims": list(doc["dims_out"]),
                    **({"format": file["format"]} if file.get("format") else {}),
                }
            )
            edges.append({"source": step.id, "target": f"out.{out_id}", "kind": "data"})
    stages = [
        {
            "id": f"group_{g.number}",
            "kind": "stage",
            "label": g.title,
            "members": [s.id for s in ops if s.group == g.number],
        }
        for g in groups
        if g.number > 1
    ]
    library = data["library"]
    name = reader.target.name
    kind_word = "dry run" if kind == "dry-run" else "manifest"
    if reader.contract.draft:
        caveats = ["Read with okasa's draft copy of the cil_regionalization contract."]
    else:
        commit = (reader.contract.commit or "")[:7]
        caveats = [f"Read with the cil_regionalization contract at {commit}."]
    raw: dict[str, Any] = {
        "id": reader_id(reader),
        "title": f"cil_regionalization · stage {data['stage']} · {kind_word}",
        "subtitle": name,
        "provenance": {
            "repository": "cil_regionalization",
            "commit": library.get("commit"),
            "paths": [name],
        },
        "schematic": True,
        "dimensions": _dimensions(docs),
        "caveats": caveats,
        "nodes": nodes,
        "edges": edges,
        "groups": [g for g in stages if g["members"]],
        "meta": {
            "plan": {
                "adapter": "cil_regionalization",
                "follows": reader.follows,
                "source": "planned" if kind == "dry-run" else "as-run",
                "stage": data["stage"],
                "complete": not gaps,
                "gaps": [{"kind": g.kind, "text": g.text, "step": g.step} for g in gaps],
            }
        },
    }
    spec = from_dict(raw, origin=name)
    assert isinstance(spec, FlowSpec)
    return spec


def reader_id(reader: _Reader) -> str:
    """The id of the spec: the file stem, with characters outside ``[A-Za-z0-9_.-]`` as ``-``."""
    from okasa.adapters.cil_documents import _slug

    return _slug(reader.target.stem)
