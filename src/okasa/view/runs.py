"""Run records for the viewer: badge lines and the ``Run`` section of the inspector.

Every string is formatted here, with the formats of ``okasa.provenance.runtext`` and the
text of the static badge (``okasa.scene.badges``), so a figure and the viewer print the same
numbers. The viewer draws the strings and never formats a number.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from okasa.provenance.model import PlanDocument
from okasa.provenance.runtext import (
    RunRow,
    cpu_hours,
    duration,
    memory,
    run_rows,
    run_status,
    value_text,
    zone_text,
)
from okasa.provenance.slurm import NOT_STORED
from okasa.scene.badges import _numbers
from okasa.view.payload import RunField, RunLine, RunNote, RunTask, RunView

__all__ = ["run_views"]

_DOT = "·"

#: Keys that have a field of their own. Any other ``slurm.*`` key is a ``--slurm-include`` field.
_KNOWN = frozenset(
    {
        "slurm.job_id", "slurm.array_task", "slurm.job_step", "slurm.state", "slurm.states",
        "slurm.task_ids", "slurm.task_elapsed_max_s", "slurm.read_at", "slurm.tasks",
        "slurm.exit_code", "slurm.partition", "slurm.nodes", "slurm.cpus", "slurm.start",
        "slurm.end", "slurm.elapsed_s", "slurm.cpu_used_s", "slurm.cpu_hours",
        "slurm.max_rss_bytes", "slurm.req_mem_bytes", "slurm.source", "slurm.synthetic",
        "slurm.included", "slurm.retries", "slurm.retry_of",
    }
)  # fmt: skip


def _lines(row: RunRow) -> list[RunLine]:
    """The lines of the badge of one row. Numbers are marked, so ``minimal`` can hide them."""
    shape, word, numbers = run_status(row)
    out: list[RunLine] = []
    if word:
        out.append(RunLine(shape=shape, text=word, status=True))
    if numbers:
        out.append(RunLine(shape=None, text=_numbers(row), status=False))
    return out


def _when(row: RunRow) -> tuple[str, str | None]:
    if row.did_not_start:
        return _DOT, None
    moments = [m for m in (row.start, row.end) if m is not None]
    zone = zone_text(moments) if moments else ""
    start = row.start.strftime("%Y-%m-%d %H:%M:%S") if row.start else "?"
    end = row.end.strftime("%Y-%m-%d %H:%M:%S") if row.end else "?"
    return f"{start} → {end}", zone or None


def _cpu(row: RunRow) -> str:
    if row.did_not_start:
        return _DOT
    if row.write_only or row.cpu_hours is None:
        return "?"
    return f"{cpu_hours(row.cpu_hours)} CPU h (CPUTime)"


def _all_completed(row: RunRow) -> bool:
    if row.array:
        states = row.values.get("slurm.states")
        return isinstance(states, dict) and set(states) == {"COMPLETED"}
    return row.state == "COMPLETED"


def _cpu_share(row: RunRow, used: float) -> str | None:
    """``80 % of allocated``, only when every task completed. TotalCPU can miss children of a
    step ended by a signal."""
    if not _all_completed(row) or not row.cpu_hours:
        return None
    return f"{used / (row.cpu_hours * 3600) * 100:.0f} % of allocated"


def _memory_ratio(row: RunRow, req: Any) -> float | None:
    """Max RSS over the request, for one CPU on one node. Else the two numbers only."""
    v = row.values
    if row.rss is None or not req or v.get("slurm.cpus") != 1 or v.get("slurm.nodes") != 1:
        return None
    return float(row.rss) / float(req)


def _stored_lines(values: Mapping[str, Any]) -> tuple[str | None, str | None]:
    """The last lines of the section: what is not stored, and what was let in on request."""
    raw = values.get("slurm.included")
    included = [str(n) for n in raw] if isinstance(raw, list) else []
    let_in = {n.lower() for n in included}
    left = [n for n in NOT_STORED if n.lower() not in let_in]
    line = f"Not stored: {', '.join(left)}. Add one with --slurm-include FIELD." if left else None
    return line, (f"Stored on request: {', '.join(included)}." if included else None)


def _source(row: RunRow) -> str:
    if row.write_only:
        text = "captured at write time"
    else:
        read = str(row.values.get("slurm.read_at") or "")[:10]
        text = f"sacct, read {read}" if read else "sacct"
    return f"{text} · synthetic" if row.synthetic else text


def _count(row: RunRow) -> str:
    v: Mapping[str, Any] = row.values
    nodes, cpus = v.get("slurm.nodes"), v.get("slurm.cpus")
    if row.did_not_start:
        return _DOT
    c = "?" if cpus is None else cpus
    if row.array and row.tasks:
        return f"{row.tasks} tasks × {c} CPU"
    n = "?" if nodes is None else nodes
    return f"{n} {'node' if n == 1 else 'nodes'} · {c} {'CPU' if c == 1 else 'CPUs'}"


def _fields(row: RunRow) -> list[RunField]:
    """The fields of the Run section, in print order."""
    v: Mapping[str, Any] = row.values
    shape, word, _ = run_status(row)
    skipped = row.did_not_start
    state = "mixed" if row.mixed else row.state
    if row.write_only:
        state = "RUNNING" if row.state in ("UNKNOWN", "RUNNING") else row.state
    value = f"{word} · {state}" if word and word.lower() != state.lower() else (word or state)
    out = [RunField(label="state", value=value, shape=shape)]
    out.append(
        RunField(
            label="exit code", value=_DOT if skipped else (row.exit_code or "?"), unit="code:signal"
        )
    )
    out.append(RunField(label="job", value=row.job, copyable=True))
    step = v.get("slurm.job_step")
    out.append(RunField(label="job step", value=str(step) if step is not None else _DOT))
    out.append(RunField(label="partition", value=str(row.partition or "?")))
    out.append(RunField(label="nodes, CPUs", value=_count(row)))
    when, zone = _when(row)
    out.append(RunField(label="start, end", value=when, note=zone))
    if skipped:
        elapsed = _DOT
    elif row.write_only:
        elapsed = "?"
    else:
        elapsed = ("span " if row.array else "") + duration(row.elapsed)
    longest = (
        f"longest task {duration(row.longest)}"
        if row.array and row.longest is not None and not skipped
        else None
    )
    out.append(RunField(label="elapsed", value=elapsed, note=longest, unit="H:MM:SS"))
    out.append(RunField(label="CPU allocated", value=_cpu(row), unit="CPU h"))
    used = v.get("slurm.cpu_used_s")
    if used is not None and not skipped and not row.write_only:
        share = _cpu_share(row, used)
        out.append(
            RunField(
                label="CPU used", value=f"{cpu_hours(used / 3600)} CPU h (TotalCPU)", note=share
            )
        )
    req = v.get("slurm.req_mem_bytes")
    ratio = _memory_ratio(row, req)
    if skipped or row.write_only or row.rss is None:
        out.append(RunField(label="max RSS", value=_DOT if skipped else "?"))
    elif ratio is not None:
        asked = memory(req).replace(".0 ", " ")
        text = f"{memory(row.rss)} of {asked} requested · peak of one task, sampled"
        out.append(
            RunField(
                label="max RSS",
                value=memory(row.rss),
                note=text,
                ratio=ratio,
                percent=f"{ratio * 100:.0f} %",
                over=ratio > 1.0,
            )
        )
    else:
        note = f"{row.rss:,} B · peak of one task, sampled"
        out.append(RunField(label="max RSS", value=memory(row.rss), note=note))
    if req is not None and ratio is None:
        out.append(RunField(label="requested memory", value=memory(req)))
    out.append(RunField(label="source", value=_source(row)))
    for retry in row.retries:
        what = f"{retry.job} · {retry.state} · {duration(retry.elapsed)}"
        out.append(RunField(label="retry", value=what, note=row.retry_note))
    for key in sorted(k for k in v if k.startswith("slurm.") and k not in _KNOWN):
        out.append(RunField(label=key.removeprefix("slurm."), value=value_text(v[key])))
    return out


def _notes(plan: PlanDocument, step: str) -> list[RunNote]:
    values = plan.annotations.steps.get(step, {})
    return [
        RunNote(key=key, value=value_text(values[key]))
        for key in sorted(values)
        if key.startswith(("user.", "git."))
    ]


def run_views(plan: PlanDocument | None) -> dict[str, RunView]:
    """The run view of each step id that has a record or notes, from the bound plan.

    A step with only ``user.*`` or ``git.*`` notes gets a view with no record.
    Without annotations the result is empty.
    """
    if plan is None or not plan.annotations:
        return {}
    rows = {r.node: r for r in run_rows(plan) if r.node is not None}
    out: dict[str, RunView] = {}
    for step in plan.steps:
        notes = _notes(plan, step.id)
        row = rows.get(step.id)
        if row is None:
            if notes:
                out[step.id] = RunView(notes=notes)
            continue
        not_stored, on_request = _stored_lines(plan.annotations.steps.get(step.id, {}))
        out[step.id] = RunView(
            not_stored=not_stored,
            stored_on_request=on_request,
            badge=_lines(row),
            fields=_fields(row),
            tasks=[RunTask(count=n, state=s, ids=ids) for n, s, ids in row.mixed],
            notes=notes,
            synthetic=row.synthetic,
        )
    return out
