"""The elements and relations of a plan's W3C PROV record, as plain data.

:func:`prov_graph` follows :func:`okasa.provenance.prov.to_prov` record by record
and needs no ``prov`` package. The ``prov`` layout draws it. A test
keeps the two equal when ``prov`` is installed.

Identifiers are the ones of the record: ``step:<id>``, ``array:<name>``,
``file:<path>``, ``software:<name>@<version>`` and ``okasa:plan``.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from typing import Literal

from okasa.provenance.model import Output, PlanDocument, Step
from okasa.provenance.prov import NOT_STATED
from okasa.provenance.retries import last_end

__all__ = ["ProvElement", "ProvGraph", "ProvRelation", "prov_graph"]

Kind = Literal["entity", "activity", "agent"]
#: What an element is, finer than its PROV kind.
Role = Literal["array", "file", "config", "call", "step", "before", "run", "tool", "okasa", "plan"]
RelationKind = Literal[
    "used",
    "wasGeneratedBy",
    "wasDerivedFrom",
    "wasAssociatedWith",
    "wasAttributedTo",
    "wasInformedBy",
]


@dataclass(frozen=True)
class ProvElement:
    """One entity, activity or agent of the record.

    Attributes
    ----------
    id
        The identifier in the PROV record.
    kind
        ``entity``, ``activity`` or ``agent``.
    role
        ``array``, ``file``, ``config``, ``call``, ``step``, ``before`` (a step made before
        the tool), ``run``, ``tool``, ``okasa`` or ``plan``.
    label
        The ``prov:label`` of the record. A step is ``2.2 contract``.
    ref
        The plan name behind it: a step id, an array name or a path.
    sha256
        Hex SHA-256 of a file, when the plan holds it.
    bytes
        Size in memory of an array, when known.
    symbol
        Plain symbol of an array.
    version
        Version of an agent.
    change
        For a step: what it does to the dimensions, such as ``r → a``.
    lines
        Extra text lines of the drawing, such as the start and end time of a run.
    hash_note
        A word after the file hash, such as ``first leaf`` for a tree of files.
    shape
        For an array: the size of each dimension, such as ``3 × 365``, ``?`` where unknown.
    title
        For a step: the words of the spec, such as ``monthly mean``.
    file
        For an array a step writes: the path of the file it is written to.
    """

    id: str
    kind: Kind
    role: Role
    label: str
    ref: str = ""
    sha256: str | None = None
    bytes: int | None = None
    symbol: str | None = None
    version: str | None = None
    change: str = ""
    lines: tuple[str, ...] = ()
    hash_note: str = ""
    shape: str = ""
    title: str = ""
    file: str = ""


@dataclass(frozen=True)
class ProvRelation:
    """One relation of the record. The arrow points from ``source`` to ``target``."""

    kind: RelationKind
    source: str
    target: str
    #: For ``wasAssociatedWith``: the ``prov:Plan`` of the association, as ``prov:hadPlan``.
    plan: str | None = None


@dataclass(frozen=True)
class ProvGraph:
    """The elements and relations of a record, in record order, without repeats."""

    elements: tuple[ProvElement, ...]
    relations: tuple[ProvRelation, ...]
    #: Plan step id to the ids of its elements, for the drawing.
    steps: Mapping[str, str] = field(default_factory=dict)

    def element(self, id: str) -> ProvElement:
        """Return an element by identifier."""
        for item in self.elements:
            if item.id == id:
                return item
        raise KeyError(id)

    def ids(self) -> set[str]:
        """The identifiers of every element."""
        return {e.id for e in self.elements}

    def edges(self) -> set[tuple[str, str, str]]:
        """Every relation as ``(kind, source, target)``."""
        return {(r.kind, r.source, r.target) for r in self.relations}


#: More dimensions than this print as a count: ``6 dims``. A long product fits no oval.
SHAPE_DIMS = 3


def _shape(out: Output) -> str:
    """``3 × 365``, ``?`` for a size not known, or ``6 dims`` past :data:`SHAPE_DIMS`."""
    if len(out.dims) > SHAPE_DIMS:
        return f"{len(out.dims)} dims"
    return " × ".join("?" if d.size is None else str(d.size) for d in out.dims)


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


def prov_graph(
    plan: PlanDocument,
    output: str | None = None,
    *,
    extra: Iterable[ProvElement] = (),
    lines: Mapping[str, tuple[str, ...]] | None = None,
) -> ProvGraph:
    """The elements and relations of ``to_prov(plan, output)``.

    Parameters
    ----------
    output
        Node id of an output. The graph then holds that output and only the steps,
        arrays and files it derives from. ``None`` gives every step.
    extra
        Elements to add after the record's own, such as the run activity
        (role ``run``). The graph draws them without relations.
    lines
        Extra text lines by element id, such as ``{"step:2.2": ("22:07:31 to 23:20:11",)}``.
    """
    from okasa.provenance.text import step_change_labels

    changes = step_change_labels(plan)
    elements: dict[str, ProvElement] = {}
    relations: dict[tuple[str, str, str], ProvRelation] = {}
    steps: dict[str, str] = {}

    def add(item: ProvElement) -> str:
        elements.setdefault(item.id, item)
        return item.id

    def relate(kind: RelationKind, source: str, target: str, plan: str | None = None) -> None:
        relations.setdefault((kind, source, target), ProvRelation(kind, source, target, plan))

    spec_plan = plan.tool.adapter == "spec"  # the spec is a prov:Plan. No software is named
    if spec_plan:
        tool = add(ProvElement("software:not-stated", "agent", "tool", NOT_STATED, ref=NOT_STATED))
    else:
        tool = add(
            ProvElement(
                f"software:{plan.tool.name}@{plan.tool.version}",
                "agent",
                "tool",
                plan.tool.name,
                ref=plan.tool.name,
                version=plan.tool.version,
            )
        )
    okasa = add(
        ProvElement(
            f"software:okasa@{plan.okasa_version}",
            "agent",
            "okasa",
            "okasa",
            ref="okasa",
            version=plan.okasa_version,
        )
    )
    files = [
        add(
            ProvElement(
                f"file:{plan.config.path}",
                "entity",
                "config",
                plan.config.path,
                ref=plan.config.path,
                sha256=plan.config.sha256,
                hash_note="prov:Plan" if spec_plan else "",
            )
        )
    ]
    config = files[0]
    if plan.call is not None:
        files.append(
            add(
                ProvElement(
                    f"file:{plan.call.path}",
                    "entity",
                    "call",
                    plan.call.path,
                    ref=plan.call.path,
                    sha256=plan.call.sha256,
                )
            )
        )
    outputs = {o.name: o for s in plan.steps for o in s.outputs}

    def array(name: str) -> str:
        out = outputs[name]
        maker = next((s for s in plan.steps if out in s.outputs), None)
        written = out.file if out.file and maker is not None and maker.op != "load" else ""
        return add(
            ProvElement(
                f"array:{name}",
                "entity",
                "array",
                out.symbol or name,
                ref=name,
                bytes=out.bytes,
                symbol=out.symbol,
                shape=_shape(out),
                file=written or "",
            )
        )

    for step in _ancestors(plan, output):
        activity = add(
            ProvElement(
                f"step:{step.id}",
                "activity",
                "step",
                f"{step.number} {step.op}",
                ref=step.id,
                change="" if (word := changes(step)) == "=" else word,
                title=step.title,
            )
        )
        steps[step.id] = activity
        # PROV-O (https://www.w3.org/TR/prov-o/#hadPlan): the plan of a spec is named by the
        # qualified association. A step follows it and does not use it, so no `used` points to it.
        relate("wasAssociatedWith", activity, tool, config if spec_plan else None)
        for k, producer in enumerate(step.produced_by, 1):
            earlier = add(
                ProvElement(
                    f"step:{step.id}.before{k}", "activity", "before", producer.title, ref=step.id
                )
            )
            relate("wasInformedBy", activity, earlier)
        for f in files:
            if not (spec_plan and f == config):
                relate("used", activity, f)
        inputs = [array(i) for i in step.inputs if i in outputs]
        for entity in inputs:
            relate("used", activity, entity)
        for out in step.outputs:
            made = array(out.name)
            relate("wasGeneratedBy", made, activity)
            for entity in inputs:
                relate("wasDerivedFrom", made, entity)
            if out.file is None:
                continue
            on_disk = add(
                ProvElement(
                    f"file:{out.file}",
                    "entity",
                    "file",
                    out.file.rsplit("/", 1)[-1],
                    ref=out.file,
                    sha256=out.sha256 or None,
                    # The plan hashes the first leaf of a tree of files, not the tree.
                    hash_note="first leaf"
                    if step.op == "load" and any(k.startswith("tree.") for k in step.config_keys)
                    else "",
                )
            )
            if step.op == "load":
                relate("used", activity, on_disk)
                relate("wasDerivedFrom", made, on_disk)
            else:
                relate("wasGeneratedBy", on_disk, activity)
                relate("wasDerivedFrom", on_disk, made)
    plan_entity = add(
        ProvElement("okasa:plan", "entity", "plan", f"okasa plan, {plan.mode}", ref="plan")
    )
    relate("wasAttributedTo", plan_entity, okasa)
    relate("wasDerivedFrom", plan_entity, config)
    for item in extra:
        add(item)
    out_elements = list(elements.values())
    if lines:
        out_elements = [replace(e, lines=(*e.lines, *lines.get(e.id, ()))) for e in out_elements]
    return ProvGraph(tuple(out_elements), tuple(relations.values()), steps)


def run_parts(plan: PlanDocument) -> tuple[list[ProvElement], dict[str, tuple[str, ...]]]:
    """The run activity and the time line of each recorded step.

    Returns the ``extra`` and ``lines`` arguments of :func:`prov_graph`. Times print
    ``HH:MM:SS to HH:MM:SS``, with ``+Nd`` for a later day than the earliest start of
    all records of the plan, the run included. A step that did not complete adds its
    state word, as the badge does: ``22:07:31 to 22:49:49 · timeout``, ``1 of 8 failed``.
    A plan without ``slurm.*`` records gives nothing.
    """
    from okasa.provenance.runtext import RunRow, clock, run_rows, run_status

    rows = run_rows(plan)
    starts = [r.start for r in rows if r.start is not None]
    first = min(starts) if starts else None

    def span(row: RunRow) -> str | None:
        start, end = row.values.get("slurm.start"), last_end(row.values)
        if start is None and end is None:
            return None
        return f"{clock(start, first)} to {clock(end, first)}"

    extra: list[ProvElement] = []
    lines: dict[str, tuple[str, ...]] = {}
    for row in rows:
        text = span(row)
        if row.node is None:
            job = row.values.get("slurm.job_id")
            extra.append(
                ProvElement(
                    f"run:{job if job is not None else 'plan'}",
                    "activity",
                    "run",
                    f"run {job}" if job is not None else "run",
                    lines=(text,) if text else (),
                )
            )
            continue
        word = run_status(row)[1]
        line = " · ".join(t for t in (text, word) if t)
        if line:
            lines[f"step:{row.node}"] = (line,)
    return extra, lines


def run_footer(plan: PlanDocument) -> list[str]:
    """Footer lines for :func:`run_parts`: the date and zone of its times, a synthetic mark."""
    from okasa.provenance.runtext import run_rows, zone_text

    rows = run_rows(plan)
    out: list[str] = []
    starts = [r.start for r in rows if r.start is not None]
    if starts:
        zone = zone_text([m for r in rows for m in (r.start, r.end) if m is not None])
        out.append(f"Slurm times from {min(starts):%Y-%m-%d}" + (f", {zone}." if zone else "."))
    if any(r.synthetic for r in rows):
        out.append("Synthetic run records.")
    return out
