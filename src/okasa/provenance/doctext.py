"""The text view of a plan read from a document of the library.

The header says which moment the document records. The ``DOCUMENT`` section lists the leaves,
the refusals that fired and the config the document names. A measurement the document lacks
prints ``not recorded`` in a manifest and nothing in a dry run, since a dry run holds none.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import PurePosixPath

from okasa.provenance.model import PlanDocument, Step

__all__ = [
    "array_title",
    "closing_line",
    "document_badge",
    "document_lines",
    "document_sentence",
    "file_words",
    "guard_notes",
    "guards_line",
    "header",
    "is_document",
    "is_guard",
    "library_words",
    "pair_lines",
    "pass_lines",
    "plan_without_guards",
    "rows_text",
    "size_cell",
]

#: What the array of a step holds, where the step's own title names the wrong thing. The share
#: step adds a column to the statistics: its table is the statistics, not the share.
ARRAY_TITLES = {
    "weight_share": "the statistics with the share column",
    "target_coverage": "target coverage",
    "plan_blocks": "the block plan",
    "read_leaves": "the leaves read back",
    "attach_target_ids": "the statistics with the target ids",
}

NOT_RECORDED = "not recorded"


def _recorded(plan: PlanDocument) -> bool:
    """True when the document is a manifest: it holds measurements, and may lack some."""
    return plan.source == "as-run"


def header(plan: PlanDocument) -> str:
    """``cil_regionalization 70c4ab5 · as-run from x.json (manifest, schema 1, ...) · date``."""
    doc = plan.document
    assert doc is not None
    version = plan.tool.version if plan.tool.version != "?" else ""
    name = PurePosixPath(doc.path).name
    parts = [f"{plan.tool.name} {version}".rstrip()]
    where = f"{plan.source} from {name}"
    if doc.kind is not None and doc.schema_version is not None:
        schema = "draft schema" if doc.schema_version == "draft" else f"schema {doc.schema_version}"
        facts = [doc.kind, schema]
        if doc.ops_list_version is not None:
            facts.append(f"op list {doc.ops_list_version}")
        if doc.registry_list_version is not None:
            facts.append(f"okasa list {doc.registry_list_version}")
        where += f" ({', '.join(facts)})"
    else:
        where += f" ({plan.config.sha256[:8]})"
    parts += [where, plan.run_time[:10]]
    if plan.complete is not None:
        n = len(plan.gaps)
        parts.append("complete" if plan.complete else f"incomplete, {n} gap{'s' if n != 1 else ''}")
    return " · ".join(parts)


def rows_text(n: int) -> str:
    """``8,100 rows``, or ``1.2 M rows`` from one million."""
    return f"{n / 1e6:.1f} M rows" if n >= 1_000_000 else f"{n:,} rows"


def size_cell(plan: PlanDocument, step: Step) -> str:
    """What the size column holds for a step of a document.

    A manifest: the rows of the step, else ``?``. A write holds the rows of its file. A check
    holds nothing. A dry run has no column: its cell is empty and the layout drops the column.
    """
    if not _recorded(plan) or step.op in ("check", "load"):
        return ""
    if step.op == "write":
        found = next((o.rows for o in step.outputs if o.file and o.rows is not None), None)
        return rows_text(found) if found is not None else "?"
    return rows_text(step.rows_out) if step.rows_out is not None else "?"


def closing_line(plan: PlanDocument, cells: list[str]) -> str | None:
    """The line that closes the steps: what a ``?`` means, or who measures the rows."""
    if plan.source == "planned":
        return "Rows are measured by the run."
    return "? rows not recorded by the document." if "?" in cells else None


def array_title(plan: PlanDocument, name: str) -> str:
    """The title of an array of a document plan, never its id.

    A load has the words of its input (``Tree of leaf files``). The array of any other step is
    named by the title of the step that makes it. A written file has the words of its output."""
    made = {o.name: s for s in plan.steps for o in s.outputs}
    step = made.get(name) or made.get(f"{name}.rows")
    if step is None:
        return name.removesuffix(".rows")
    own = next((o for o in step.outputs if o.name == name), None)
    if name.endswith(".rows") and name.removesuffix(".rows") in ARRAY_TITLES:
        return ARRAY_TITLES[name.removesuffix(".rows")]
    if step.op == "load":
        meaning = next((a.meaning for a in plan.arrays if a.name == name), None)
        return (meaning or step.title).split(" · ")[0].strip().rstrip(".") or name
    if own is not None and own.file:
        return name.removeprefix("out.").replace("_", " ").capitalize()
    return step.title or name.removesuffix(".rows")


def file_words(plan: PlanDocument, name: str) -> str:
    """``Statistics · statistics.parquet``: the title of a written file and its file name."""
    made = {o.name: o for s in plan.steps for o in s.outputs}
    out = made.get(name)
    title = array_title(plan, name)
    made_by = next((s for s in plan.steps if any(o.name == name for o in s.outputs)), None)
    if out is None or not out.file or (made_by is not None and made_by.op == "load"):
        return title
    return f"{title} · {PurePosixPath(out.file).name}"


def is_guard(step: Step) -> bool:
    """True for a step of kind ``check``: it refuses data and changes no value."""
    return step.op == "check" and step.n is not None


#: The line under the pairs: a pair with no order constraint is not stated.
UNSTATED_LINE = (
    "Every other pair is not stated by the document. The plan is incomplete there, "
    "and okasa never reads it as commuting."
)


def pair_lines(plan: PlanDocument, width: int | None = None) -> list[str]:
    """The ``PAIRS`` section: the order constraints of the document, by the step that runs later.

    One row each: ``≠``, both steps with number and title, then the document's reason on its own
    line. Every other pair is not stated, and the last line says so."""
    import textwrap

    if not is_document(plan):
        return []
    width = width or 100
    by_id = {s.id: s for s in plan.steps}

    def number(step: Step) -> tuple[int, ...]:
        return tuple(int(p) if p.isdigit() else 0 for p in step.number.split("."))

    pairs = [
        (by_id[p.before], by_id[p.after], p.reason)
        for p in plan.order_constraints
        if p.before in by_id and p.after in by_id
    ]
    pairs.sort(key=lambda r: (number(r[1]), number(r[0])))
    if not pairs:
        return [
            "PAIRS  the document states no order constraint",
            *textwrap.wrap(UNSTATED_LINE, width, initial_indent="  ", subsequent_indent="  "),
        ]
    cells = [[f"{a.number} {a.title}", f"{b.number} {b.title}"] for a, b, _ in pairs]
    left = max(len(c[0]) for c in cells)
    body = []
    for (first, then), (_, _, reason) in zip(cells, pairs, strict=True):
        body.append(f"  ≠  {first.ljust(left)}  before  {then}")
        body += textwrap.wrap(reason, width, initial_indent="     ", subsequent_indent="     ")
    tail = textwrap.wrap(UNSTATED_LINE, width, initial_indent="  ", subsequent_indent="  ")
    return ["PAIRS  whose order the document fixes, by the step that runs later", *body, *tail]


def _clock(text: str | None) -> str:
    if text is None:
        return NOT_RECORDED
    try:
        return datetime.fromisoformat(text).strftime("%H:%M:%S")
    except ValueError:
        return text


def _memory(size: int | None) -> str:
    from okasa.provenance.runtext import memory

    return NOT_RECORDED if size is None else memory(size)


def pass_lines(plan: PlanDocument) -> list[str]:
    """One line per pass: workers, start, end, peak worker memory and blocks."""
    doc = plan.document
    if doc is None or not doc.passes:
        return []
    out = []
    for p in doc.passes:
        parts = [f"pass {p.name}"]
        if p.n_workers is not None:
            parts.append(f"{p.n_workers} workers")
        if _recorded(plan):
            parts += [
                f"started {_clock(p.started)}",
                f"ended {_clock(p.ended)}",
                f"peak worker memory {_memory(p.peak_worker_bytes)}",
                f"blocks {NOT_RECORDED if p.blocks is None else f'{p.blocks:,}'}",
            ]
        out.append("  " + " · ".join(parts))
    return out


def _number(plan: PlanDocument, step_id: str | None) -> str:
    found = next((s for s in plan.steps if s.id == step_id), None)
    return f"{found.number} {found.title}" if found is not None else (step_id or "the run")


def document_lines(plan: PlanDocument) -> list[str]:
    """The ``DOCUMENT`` section. Empty for a plan with no document record."""
    doc = plan.document
    if doc is None or doc.kind is None or doc.leaves is None:
        return []
    word = "dry run" if doc.kind == "dry-run" else "manifest"
    head = f"DOCUMENT  {word}"
    if doc.stage:
        head += f" · stage {doc.stage}"
    if doc.created:
        head += f" · created {doc.created}"
    if doc.include_mean is not None:
        head += f" · mean {'included' if doc.include_mean else 'left out'}"
    lines = [head]
    leaves = doc.leaves
    counts = [f"declared {leaves.declared}", f"excluded {leaves.excluded}"]
    if _recorded(plan):
        counts += [
            f"read {leaves.read if leaves.read is not None else NOT_RECORDED}",
            f"refused {leaves.refused if leaves.refused is not None else NOT_RECORDED}",
        ]
    lines.append("  leaves: " + " · ".join(counts))
    leaf = doc.leaf_format
    if leaf is not None and (leaf.written is not None or leaf.read is not None):
        parts = []
        if leaf.written is not None:
            parts.append(f"written {leaf.written}")
        if _recorded(plan):
            parts.append(f"read {leaf.read if leaf.read is not None else NOT_RECORDED}")
        lines.append("  leaf format: " + " · ".join(parts))
    if doc.refusals is not None:
        if not doc.refusals:
            lines.append("  refusals: none fired")
        for r in doc.refusals:
            where = f" at {_number(plan, r.step)}" if r.step else ""
            unit = f"{r.count} {r.unit}{'' if r.count == 1 else 's'}"
            lines.append(f"  refusal: {r.check}{where} · {unit} · {r.reason}")
    elif _recorded(plan):
        lines.append(f"  refusals: {NOT_RECORDED}")
    lines.append(f"  config: {PurePosixPath(plan.config.path).name} ({plan.config.sha256[:8]})")
    return lines


# ------------------------------------------------------------ the words of a figure


def is_document(plan: PlanDocument | None) -> bool:
    """True for a plan read from a document: ``planned`` or ``as-run`` with a document record."""
    return plan is not None and plan.source != "config" and plan.document is not None


def sizes_declared(plan: PlanDocument) -> bool:
    """True for the plan of a spec file that declares dimension sizes: no file was read.

    A concept plan made from a spec held in memory declares none, so this is false for it.
    """
    return (
        plan.mode == "concept"
        and plan.document is None
        and any(d.size is not None for s in plan.steps for o in s.outputs for d in o.dims)
    )


def library_words(plan: PlanDocument) -> str:
    """``cil_regionalization@70c4ab5``, or ``cil_regionalization, commit not recorded``."""
    doc = plan.document
    lib = doc.library if doc is not None else None
    name = lib.name if lib is not None else plan.tool.name
    commit = lib.commit if lib is not None else None
    return f"{name}@{commit[:7]}" if commit else f"{name}, commit not recorded"


def document_badge(plan: PlanDocument) -> str:
    """The mode badge of a figure of a document plan."""
    doc = plan.document
    if doc is None or doc.library is None:
        return "NOT READ"
    if plan.source == "planned":
        return "PLANNED · read from the dry run"
    return "AS-RUN · read from the manifest"


def document_sentence(plan: PlanDocument) -> str:
    """The style sentence of a figure of a document plan.

    It uses the document alone: its kind, its file and its library. Never the time okasa read it.
    ``Nothing was run.`` only for a planned plan.
    """
    doc = plan.document
    assert doc is not None
    name = PurePosixPath(doc.path).name
    if doc.library is None:
        return f"The document {name} was not read."
    if plan.source == "planned":
        text = f"Planned: read from the dry run {name}, written by {library_words(plan)}."
        text += " Nothing was run."
    else:
        text = f"As run: read from the manifest {name}, written by {library_words(plan)}."
    if plan.complete is False:
        n = len(plan.gaps)
        text += f" The plan is incomplete: {n} gap{'s' if n != 1 else ''}."
    return text


def guard_notes(plan: PlanDocument, step: Step, *, short: bool = False) -> list[str]:
    """One line for each guard that reads ``step``: ``guard 2.7 · refuses a leaf that …``.

    The words are the registry sentence, first letter in lower case. A refusal that fired adds
    ``· fired on 2 leaves``, from the document's refusals. With ``short`` the lines drop the
    number, and three or more guards give one line: ``3 guards: refuse_infinite, …``."""
    own = {o.name for o in step.outputs}
    made = {o.name: s for s in plan.steps for o in s.outputs}

    def last_read(guard: Step) -> Step | None:
        """The step a guard is drawn under: of the steps it reads, the one that runs last."""
        read = [made[n] for n in guard.inputs if n in made]
        return max(read, key=lambda s: s.n or 0, default=None)

    found = [g for g in plan.steps if is_guard(g) and own & set(g.inputs) and last_read(g) is step]
    refusals = (plan.document.refusals if plan.document else None) or []
    out = []
    for guard in found:
        meaning = guard.meaning or "refuses data"
        head = "guard" if short else f"guard {guard.number}"
        line = f"{head} · {meaning[:1].lower()}{meaning[1:]}".rstrip(".")
        for r in (r for r in refusals if r.step == guard.id):
            line += f" · fired on {r.count} {r.unit}{'' if r.count == 1 else 's'}"
        out.append(line)
    if short and len(found) >= 3:
        names = list(dict.fromkeys(g.title for g in found))
        return [f"{len(found)} guards: {', '.join(names[:2])}, …"]
    return out


def guards_line(plan: PlanDocument) -> str:
    """``Guards: 2.2 and 2.4 refuse statistics, 2.7 refuse a short window.`` Empty without guards.

    A guard moves no mass, so a figure of flow names them in one footer line, never in a band.
    Each guard has the title of the notation table, never the op name."""
    if not is_document(plan):
        return ""
    by_title: dict[str, list[str]] = {}
    for step in plan.steps:
        if is_guard(step):
            by_title.setdefault(step.title, []).append(step.number)
    if not by_title:
        return ""
    parts = []
    for title, numbers in by_title.items():
        head = numbers[0] if len(numbers) == 1 else f"{', '.join(numbers[:-1])} and {numbers[-1]}"
        parts.append(f"{head} {title}")
    return f"Guards: {', '.join(parts)}."


def plan_without_guards(plan: PlanDocument) -> PlanDocument:
    """A copy of a document plan with its guards left out, for a figure that draws flow.

    A guard moves no mass, so a band or a station for it says what the run did not do. Any other
    plan is returned as it is."""
    if not is_document(plan):
        return plan
    steps = [s for s in plan.steps if not is_guard(s)]
    if len(steps) == len(plan.steps):
        return plan
    return plan.model_copy(update={"steps": steps})
