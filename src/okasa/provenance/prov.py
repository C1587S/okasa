"""A plan as W3C PROV: one record per output file, the way ESMValTool writes them.

Steps are ``prov:Activity``, arrays and files are ``prov:Entity``, the tool and
its version are a ``prov:SoftwareAgent``. A plan read from a spec has no tool: the spec is a
``prov:Plan``, and the agent is the software that ran, which the spec does not name.
Dimension transforms and the other facts of a step are attributes in the ``okasa``
namespace. A record holds the output and every step and array it derives from. It is
written beside the output as ``<stem>_provenance.xml`` (PROV-XML) and
``<stem>_provenance.json`` (PROV-JSON).
Needs the ``prov`` extra.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from okasa.provenance.model import Output, PlanDocument, Step
from okasa.provenance.retries import last_end

if TYPE_CHECKING:
    from prov.model import ProvDocument

__all__ = ["NAMESPACES", "NOT_STATED", "prov_records", "to_prov", "write_prov"]

#: The label of the agent of a spec plan: the spec does not name the software that ran.
NOT_STATED = "software not stated"

#: Prefixes of an okasa PROV record and their URIs.
NAMESPACES = {
    "okasa": "urn:x-okasa:ns#",
    "file": "urn:x-okasa:file:",
    "array": "urn:x-okasa:array:",
    "step": "urn:x-okasa:step:",
    "software": "urn:x-okasa:software:",
    "run": "urn:x-okasa:run:",
}


def _require() -> Any:
    try:
        import prov.model as pm
    except ImportError as error:  # pragma: no cover - exercised without the extra
        raise ImportError(
            'W3C PROV needs the "prov" extra. Install it with: pip install "okasa[prov]"'
        ) from error
    return pm


def _ancestors(plan: PlanDocument, output: str | None) -> list[Step]:
    """The steps an output derives from, in plan order. Every step without an output."""
    if output is None:
        return list(plan.steps)
    made_by = {o.name: s for s in plan.steps for o in s.outputs}
    if output not in made_by:
        raise KeyError(f"plan has no output {output!r}")
    keep: set[str] = set()
    queue = [made_by[output]]
    while queue:
        step = queue.pop()
        if step.id in keep:
            continue
        keep.add(step.id)
        queue += [made_by[i] for i in step.inputs if i in made_by]
    return [s for s in plan.steps if s.id in keep]


def _dims(out: Output) -> str:
    return " ".join(
        f"{d.name}={d.size_text if d.ragged_over else '?' if d.size is None else d.size}"
        for d in out.dims
    )


def _transforms(step: Step) -> dict[str, str]:
    attrs: dict[str, str] = {}
    contract = [f"{t.dim}->{t.into}" for t in step.transform if t.kind == "contract-into"]
    reduce = [t.dim for t in step.transform if t.kind == "reduce"]
    introduce = [
        f"{t.dim}={'?' if t.size is None else t.size}"
        for t in step.transform
        if t.kind == "introduce"
    ]
    select = [
        f"{t.dim}={'?' if t.size is None else t.size}" for t in step.transform if t.kind == "select"
    ]
    overlap = [t.dim for t in step.transform if t.kind == "contract-into" and t.overlap]
    broadcast = [t.dim for t in step.transform if t.kind == "broadcast"]
    decided = [f"{t.dim}<-{t.decided_by}" for t in step.transform if t.decided_by]
    for name, items in (
        ("overlap", overlap),
        ("broadcast", broadcast),
        ("select_by", decided),
        ("contract_into", contract),
        ("reduce", reduce),
        ("introduce", introduce),
        ("select", select),
    ):
        if items:
            attrs[f"okasa:{name}"] = " ".join(items)
    return attrs


def _times(values: Mapping[str, Any]) -> tuple[datetime | None, datetime | None]:
    """``slurm.start`` and the end of the step as times. A time without a zone stays as it is.

    The step ends when its last job ends, the retry included."""
    found: list[datetime | None] = []
    for text in (values.get("slurm.start"), last_end(values)):
        try:
            found.append(datetime.fromisoformat(text) if isinstance(text, str) else None)
        except ValueError:
            found.append(None)
    return found[0], found[1]


def _annotation_attrs(values: Mapping[str, Any]) -> dict[str, Any]:
    """Every annotation but the two times as an ``okasa:`` attribute, named by its key."""
    attrs: dict[str, Any] = {}
    for key, value in values.items():
        if key in ("slurm.start", "slurm.end") or value is None:
            continue
        if isinstance(value, (dict, list)):
            value = json.dumps(value, separators=(",", ":"), ensure_ascii=False, sort_keys=True)
        attrs[f"okasa:{key}"] = value
    return attrs


def _local(text: str) -> str:
    """A part of a PROV-N name: a space and any other character it cannot write become ``_``."""
    return re.sub(r"[^A-Za-z0-9._\-]", "_", text)


def to_prov(plan: PlanDocument, output: str | None = None) -> ProvDocument:
    """The PROV record of one output of a plan, or of the whole plan.

    Parameters
    ----------
    output
        Node id of an output. The record then holds that output and only the steps,
        arrays and files it derives from. ``None`` gives every step.
    """
    pm = _require()
    doc = pm.ProvDocument()
    for prefix, uri in NAMESPACES.items():
        doc.add_namespace(prefix, uri)
    # PROV-O (https://www.w3.org/TR/prov-o/): a prov:Plan is an entity, a set of steps that an
    # agent may follow. The qualified association of an activity names the agent and the plan
    # (prov:hadPlan). A spec is such a plan. It does not name the software that ran it. A step
    # follows the plan and does not use it (prov:used is for an entity an activity consumes),
    # so the spec is named by the association only.
    spec_plan = plan.tool.adapter == "spec"
    if spec_plan:
        tool = doc.agent(
            "software:not-stated",
            {"prov:type": pm.PROV["SoftwareAgent"], "prov:label": NOT_STATED},
        )
    else:
        tool = doc.agent(
            f"software:{_local(plan.tool.name)}@{_local(plan.tool.version)}",
            {
                "prov:type": pm.PROV["SoftwareAgent"],
                "prov:label": plan.tool.name,
                "okasa:version": plan.tool.version,
                "okasa:follows": plan.tool.follows,
                "okasa:adapter": plan.tool.adapter,
            },
        )
    okasa = doc.agent(
        f"software:okasa@{plan.okasa_version}",
        {"prov:type": pm.PROV["SoftwareAgent"], "okasa:version": plan.okasa_version},
    )
    config_attrs: dict[str, Any] = {
        "prov:label": plan.config.path,
        "okasa:sha256": plan.config.sha256,
        "okasa:role": "config",
    }
    if spec_plan:
        config_attrs["prov:type"] = pm.PROV["Plan"]
    config = doc.entity(f"file:{plan.config.path}", config_attrs)
    files = [config]
    if plan.call is not None:
        files.append(
            doc.entity(
                f"file:{plan.call.path}",
                {
                    "prov:label": plan.call.path,
                    "okasa:sha256": plan.call.sha256,
                    "okasa:role": "call",
                },
            )
        )
    entities: dict[str, Any] = {}

    def array(out: Output) -> Any:
        if out.name not in entities:
            attrs: dict[str, Any] = {"prov:label": out.symbol or out.name, "okasa:dims": _dims(out)}
            if out.dtype:
                attrs["okasa:dtype"] = out.dtype
            if out.bytes is not None:
                attrs["okasa:bytes"] = out.bytes
            entities[out.name] = doc.entity(f"array:{out.name}", attrs)
        return entities[out.name]

    def file(out: Output) -> Any:
        assert out.file is not None
        attrs: dict[str, Any] = {"prov:label": Path(out.file).name}
        if out.sha256:
            attrs["okasa:sha256"] = out.sha256
        return doc.entity(f"file:{out.file}", attrs)

    outputs = {o.name: o for s in plan.steps for o in s.outputs}
    for step in _ancestors(plan, output):
        attrs: dict[str, Any] = {
            "prov:label": f"{step.number} {step.op}",
            "okasa:number": step.number,
            "okasa:op": step.op,
            "okasa:title": step.title,
            "okasa:formula": step.formula,
            "okasa:mode": plan.mode,
        }
        if step.linear is not None:
            attrs["okasa:linear"] = step.linear
        if step.commutes is not None:
            attrs["okasa:commutes"] = step.commutes
        if step.conditions:
            attrs["okasa:conditions"] = " ".join(step.conditions)
        if step.couples:
            attrs["okasa:couples"] = " ".join(step.couples)
        gaps = [g for g in plan.gaps if g.step == step.id]
        if gaps:
            attrs["okasa:gap"] = " | ".join(f"{g.kind}: {g.text}" for g in gaps)
        if step.config_keys:
            attrs["okasa:config_keys"] = " ".join(step.config_keys)
        if step.note:
            attrs["okasa:note"] = step.note
        attrs.update(_transforms(step))
        record = plan.annotations.steps.get(step.id, {})
        attrs.update(_annotation_attrs(record))
        started, ended = _times(record)
        activity = doc.activity(f"step:{step.id}", started, ended, attrs)
        doc.wasAssociatedWith(activity, tool, config if spec_plan else None)
        for k, producer in enumerate(step.produced_by, 1):
            before_attrs: dict[str, Any] = {
                "prov:type": doc.valid_qualified_name("okasa:BeforeTheTool"),
                "prov:label": producer.title,
                "okasa:source": producer.source,
            }
            if producer.by:
                before_attrs["okasa:by"] = producer.by
            if producer.note:
                before_attrs["okasa:note"] = producer.note
            earlier = doc.activity(f"step:{step.id}.before{k}", None, None, before_attrs)
            doc.wasInformedBy(activity, earlier)
        for f in files:
            if not (spec_plan and f is config):
                doc.used(activity, f)
        inputs = [array(outputs[i]) for i in step.inputs if i in outputs]
        for entity in inputs:
            doc.used(activity, entity)
        for out in step.outputs:
            made = array(out)
            doc.wasGeneratedBy(made, activity)
            for entity in inputs:
                doc.wasDerivedFrom(made, entity, activity)
            if out.file is None:
                continue
            on_disk = file(out)
            if step.op == "load":
                doc.used(activity, on_disk)
                doc.wasDerivedFrom(made, on_disk, activity)
            else:
                doc.wasGeneratedBy(on_disk, activity)
                doc.wasDerivedFrom(on_disk, made, activity)
    if plan.annotations.run:
        run = plan.annotations.run
        started, ended = _times(run)
        label = run.get("slurm.job_id")
        job = doc.activity(
            f"run:{label if label is not None else 'plan'}",
            started,
            ended,
            {"prov:label": "run", **_annotation_attrs(run)},
        )
        doc.wasAssociatedWith(job, okasa)
    plan_attrs: dict[str, Any] = {
        "prov:label": f"okasa plan, {plan.mode}",
        "okasa:run_time": plan.run_time,
    }
    if plan.complete is not None:
        plan_attrs["okasa:complete"] = plan.complete
    if plan.gaps:
        from okasa.provenance.gaps import gap_lines

        plan_attrs["okasa:gaps"] = " | ".join(gap_lines(plan))
    plan_entity = doc.entity("okasa:plan", plan_attrs)
    doc.wasAttributedTo(plan_entity, okasa)
    doc.wasDerivedFrom(plan_entity, config)
    return doc  # type: ignore[no-any-return]


def _stem(path: Path) -> str:
    return path.name[: -len(path.suffix)] if path.suffix else path.name


def write_prov(plan: PlanDocument, path: str | Path, output: str | None = None) -> list[Path]:
    """Write the record of one output beside its file: ``<stem>_provenance.xml`` and ``.json``."""
    target = Path(path)
    record = to_prov(plan, output)
    written = []
    for fmt, suffix in (("xml", ".xml"), ("json", ".json")):
        dest = target.with_name(f"{_stem(target)}_provenance{suffix}")
        text = (
            record.serialize(None, format=fmt, indent=2)
            if fmt == "json"
            else record.serialize(None, format=fmt)
        )
        dest.write_text(str(text), encoding="utf-8")
        written.append(dest)
    return written


def prov_records(plan: PlanDocument, folder: str | Path) -> list[Path]:
    """Write one record per output file of the plan into a folder. Return the files written.

    A plan whose outputs name no file gets one record of its last output.
    """
    dest = Path(folder)
    dest.mkdir(parents=True, exist_ok=True)
    pairs = plan.output_files()
    written: list[Path] = []
    if not pairs:
        last = [o for s in plan.steps if s.op != "load" for o in s.outputs]
        if last:
            written += write_prov(plan, dest / last[-1].name, last[-1].name)
        return written
    for _step, out in pairs:
        assert out.file is not None
        written += write_prov(plan, dest / Path(out.file).name, out.name)
    return written
