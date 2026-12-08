"""Run records as text: formats, rows and the ``RUN`` section.

One source of numbers serves the text view, the badges of figures and the cards of
the HPC layouts. Every value comes from the ``slurm.*`` annotations of a plan.
A value that is not recorded prints ``?``. A value that does not apply prints ``·``.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING, Any

from okasa.provenance.retries import final_states, retries_of, retry_ids

if TYPE_CHECKING:
    from okasa.provenance.model import PlanDocument

__all__ = [
    "FAILED",
    "RAN",
    "RunRow",
    "annotation_lines",
    "clock",
    "cpu_hours",
    "duration",
    "implies_ran",
    "memory",
    "retry_sentence",
    "run_lines",
    "run_rows",
    "run_status",
    "total_row",
    "value_text",
    "zone_text",
]

#: States after which a job has not ended.
_OPEN = frozenset({"PENDING", "RUNNING", "REQUEUED", "RESIZING", "SUSPENDED", "COMPLETING"})
#: States that imply the job ran, whatever the start field says.
RAN = frozenset(
    {
        "COMPLETED",
        "FAILED",
        "TIMEOUT",
        "OUT_OF_MEMORY",
        "NODE_FAIL",
        "PREEMPTED",
        "DEADLINE",
        "RUNNING",
        "COMPLETING",
        "SUSPENDED",
    }
)


def implies_ran(state: str, exit_code: str | None = None) -> bool:
    """True for a state that only a job that ran can have. ``CANCELLED`` needs an exit code."""
    return state in RAN or (state == "CANCELLED" and exit_code not in (None, ""))


FAILED = frozenset({"FAILED", "TIMEOUT", "OUT_OF_MEMORY", "NODE_FAIL", "BOOT_FAIL", "DEADLINE"})


# ------------------------------------------------------------------ formats


def duration(seconds: float | None) -> str:
    """``H:MM:SS``. Hours are not split into days. ``?`` when not recorded."""
    if seconds is None:
        return "?"
    total = round(seconds)
    return f"{total // 3600}:{total % 3600 // 60:02d}:{total % 60:02d}"


def memory(size: float | None) -> str:
    """Binary units: ``412 MiB``, ``7.9 GiB``. One decimal below 10, else whole."""
    if size is None:
        return "?"
    value = float(size)
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if value < 1024 or unit == "TiB":
            if unit == "B":
                return f"{int(value)} B"
            text = f"{value:.1f}"
            return (
                f"{text} {unit}"
                if value < 10 and not text.startswith("10")
                else f"{value:.0f} {unit}"
            )
        value /= 1024
    return "?"


def cpu_hours(hours: float | None) -> str:
    """Two decimals below 100, else whole hours with a thousands comma."""
    if hours is None:
        return "?"
    if hours < 0.005:
        return "< 0.01"
    if round(hours, 2) < 100:
        return f"{hours:.2f}"
    return f"{round(hours):,}"


def _parse(text: Any) -> datetime | None:
    if not isinstance(text, str):
        return None
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        return None


def clock(text: Any, first: datetime | None = None) -> str:
    """``HH:MM:SS``, or ``+Nd HH:MM:SS`` when the day is after that of ``first``."""
    moment = _parse(text)
    if moment is None:
        return "?"
    days = (moment.date() - first.date()).days if first is not None else 0
    base = moment.strftime("%H:%M:%S")
    return f"+{days}d {base}" if days > 0 else base


def zone_text(moments: Sequence[datetime]) -> str:
    """The zone line text: ``cluster local time``, ``UTC`` or ``UTC+05:30``."""
    if not moments:
        return ""
    if all(m.tzinfo is None for m in moments):
        return "cluster local time"
    offsets = {m.utcoffset() for m in moments if m.tzinfo is not None}
    if len(offsets) != 1 or any(m.tzinfo is None for m in moments):
        return "times as recorded"
    offset = next(iter(offsets))
    assert offset is not None
    minutes = round(offset.total_seconds() / 60)
    if minutes == 0:
        return "UTC"
    sign = "+" if minutes > 0 else "-"
    return f"UTC{sign}{abs(minutes) // 60:02d}:{abs(minutes) % 60:02d}"


# ------------------------------------------------------------------ rows

_WORDS = {
    "FAILED": "failed",
    "TIMEOUT": "timeout",
    "OUT_OF_MEMORY": "out of memory",
    "NODE_FAIL": "node failed",
    "BOOT_FAIL": "boot failed",
    "DEADLINE": "deadline",
    "CANCELLED": "cancelled",
}


@dataclass
class RunRow:
    """The record of one step, or of the run, ready to print."""

    label: str
    values: Mapping[str, Any]
    node: str | None = None
    job: str = ""
    partition: str | None = None
    state: str = "UNKNOWN"
    mixed: list[tuple[int, str, str | None]] = field(default_factory=list)
    exit_code: str | None = None
    start: datetime | None = None
    end: datetime | None = None
    elapsed: float | None = None
    cpu_hours: float | None = None
    rss: int | None = None
    did_not_start: bool = False
    write_only: bool = False
    array: bool = False
    longest: float | None = None
    failed_tasks: int = 0
    tasks: int = 0
    synthetic: bool = False
    retries: list[RunRow] = field(default_factory=list)
    retry_note: str = ""


def _job_text(values: Mapping[str, Any]) -> str:
    job = str(values.get("slurm.job_id", "?"))
    task = values.get("slurm.array_task")
    if isinstance(values.get("slurm.states"), dict):
        text = f"{job}_[{task}]" if task not in (None, "") else job
    elif isinstance(task, int) and not isinstance(task, bool):
        text = f"{job}_{task}"
    else:
        text = job
    step = values.get("slurm.job_step")
    return f"{text}.{step}" if step is not None else text


def _row(label: str, node: str | None, values: Mapping[str, Any]) -> RunRow:
    states = values.get("slurm.states")
    ids = values.get("slurm.task_ids")
    row = RunRow(label=label, values=values, node=node, job=_job_text(values))
    row.partition = values.get("slurm.partition")
    row.exit_code = values.get("slurm.exit_code")
    row.start = _parse(values.get("slurm.start"))
    row.end = _parse(values.get("slurm.end"))
    row.elapsed = values.get("slurm.elapsed_s")
    row.cpu_hours = values.get("slurm.cpu_hours")
    row.rss = values.get("slurm.max_rss_bytes")
    row.synthetic = values.get("slurm.synthetic") is True
    row.write_only = values.get("slurm.source") == "env"
    counts: dict[str, int] = {}
    if isinstance(states, dict) and states:
        row.array = True
        counts = {str(k): int(v) for k, v in states.items()}
        order = sorted(counts, key=lambda s: (-counts[s], s))
        row.tasks = sum(counts.values())
        row.failed_tasks = sum(n for s, n in counts.items() if s in FAILED)
        if len(order) == 1:
            row.state = order[0]
        else:
            row.state = "mixed"
            where = ids if isinstance(ids, dict) else {}
            row.mixed = [(counts[s], s, where.get(s)) for s in order]
        row.longest = values.get("slurm.task_elapsed_max_s")
        pending = all(s in ("PENDING", "REQUEUED") for s in counts)
    else:
        row.state = str(values.get("slurm.state") or "UNKNOWN")
        pending = row.state == "PENDING"
    names = list(counts) if row.array else [row.state]
    ran = any(implies_ran(n, row.exit_code) for n in names)
    final = all(n not in _OPEN and n != "UNKNOWN" for n in names)
    row.did_not_start = row.start is None and not row.write_only and not ran and (pending or final)
    _add_retries(row, values)
    return row


def _retry_job(record: Mapping[str, Any]) -> str:
    """``7601002_7`` for a retry of one task, ``7601002_[3,7]`` for several."""
    job = str(record.get("slurm.job_id", "?"))
    ids = retry_ids(record)
    if len(ids) == 1:
        return f"{job}_{ids[0]}"
    return f"{job}_[{','.join(str(t) for t in ids)}]" if ids else job


def _tasks_of(ids: Sequence[int]) -> str:
    return _tasks_text(",".join(str(t) for t in ids))


def retry_sentence(row: RunRow) -> str:
    """``retry of task 7. 12 of 12 tasks completed`` for a step row with retries."""
    ids = sorted({t for r in row.retries for t in retry_ids(r.values)})
    text = f"retry of {_tasks_of(ids)}" if ids else "retry"
    if row.array and row.tasks:
        done = final_states(row.values).get("COMPLETED", 0)
        text += f". {done} of {row.tasks} tasks completed"
    return text


def _add_retries(row: RunRow, values: Mapping[str, Any]) -> None:
    for record in retries_of(values):
        retry = _row("", row.node, record)
        retry.job = _retry_job(record)
        row.retries.append(retry)
    if row.retries:
        row.retry_note = retry_sentence(row)


def run_rows(plan: PlanDocument) -> list[RunRow]:
    """The record of the run, then of each step, in step order. Empty without ``slurm.*``."""
    rows: list[RunRow] = []
    if any(k.startswith("slurm.") for k in plan.annotations.run):
        rows.append(_row("run", None, plan.annotations.run))
    for step in plan.steps:
        values = plan.annotations.steps.get(step.id)
        if values and any(k.startswith("slurm.") for k in values):
            rows.append(_row(step.number, step.id, values))
    return rows


def total_row(rows: Sequence[RunRow]) -> RunRow:
    """The total of step rows: job count, first start to last end, summed CPU, largest RSS."""
    ran = [r for r in rows if not r.did_not_start]
    total = RunRow(label="total", values={})
    total.job = f"{len(rows)} jobs"
    states = {r.state for r in rows}
    total.state = next(iter(states)) if len(states) == 1 else "mixed"
    starts = [r.start for r in ran if r.start is not None]
    ends = [r.end for r in ran if r.end is not None]
    total.start = min(starts) if starts and len(starts) == len(ran) else None
    if starts and ends and len(ends) == len(ran) and len(starts) == len(ran):
        total.elapsed = (max(ends) - min(starts)).total_seconds()
    if ran and all(r.cpu_hours is not None for r in ran):
        total.cpu_hours = sum(r.cpu_hours or 0.0 for r in ran)
    rss = [r.rss for r in ran if r.rss is not None]
    total.rss = max(rss) if rss and len(rss) == len(ran) else None
    total.did_not_start = not ran
    return total


# ------------------------------------------------------------------ the RUN section


def _cells(row: RunRow, first: datetime | None, with_exit: bool, dot: str = "·") -> list[str]:
    if row.did_not_start:
        start = elapsed = cpu = rss = dot
    else:
        start = clock(row.start.isoformat(), first) if row.start is not None else "?"
        elapsed = duration(row.elapsed)
        cpu = cpu_hours(row.cpu_hours)
        rss = memory(row.rss)
    if row.write_only:
        state = "RUNNING" if row.state in ("UNKNOWN", "RUNNING") else row.state
        elapsed = cpu = rss = "?"
    else:
        state = row.state
    exit_cell = dot if row.label == "total" or row.did_not_start else (row.exit_code or "?")
    cells = [row.label, row.job, state]
    if with_exit:
        cells.append(exit_cell)
    return [*cells, start, elapsed, cpu, rss]


def _tasks_text(ids: str | None) -> str:
    if not ids:
        return ""
    return f"task {ids}" if ids.isdigit() else f"tasks {ids}"


def run_lines(plan: PlanDocument, width: int | None = None) -> list[str]:
    """The ``RUN`` section as lines. Empty when the plan holds no ``slurm.*`` record.

    ``width`` wraps the footer lines. The table keeps its columns.
    """
    base = run_rows(plan)
    rows = [x for r in base for x in (r, *r.retries)]
    if not rows:
        return []
    steps = [r for r in rows if r.label != "run"]
    shown = [*rows, *([total_row(steps)] if len(steps) >= 2 else [])]
    notes = {id(r.retries[-1]): r.retry_note for r in base if r.retries}
    starts = [r.start for r in rows if r.start is not None]
    first = min(starts) if starts else None
    parts = ["slurm"]
    if any(r.synthetic for r in rows):
        parts.append("synthetic")
    names = sorted({r.partition for r in rows if r.partition})
    several = len(names) > 1
    if names:
        parts.append(("partitions " if several else "partition ") + ", ".join(names))
    if first is not None:
        parts.append(first.strftime("%Y-%m-%d"))
    zone = zone_text([m for r in rows for m in (r.start, r.end) if m is not None])
    if zone:
        parts.append(zone)
    head = "RUN   " + " · ".join(parts)
    with_exit = any(r.state != "COMPLETED" and not r.write_only for r in rows)
    header = ["step", "job", "state"] + (["exit"] if with_exit else [])
    header += ["start", "elapsed", "CPU h", "max RSS"]
    body = [_cells(r, first, with_exit) for r in shown]
    if several:
        header.insert(2, "partition")
        for cells, r in zip(body, shown, strict=True):
            cells.insert(2, r.partition or ("" if r.label == "total" else "?"))
    n_text = 4 if with_exit else 3
    n_text += 1 if several else 0
    state_at = 3 if several else 2
    # Sub-lines of a mixed array sit under the state column. The state column holds them.
    subs = {id(r): r.mixed for r in shown if r.label != "total"}
    table = [header, *body]
    widths = [max(len(row[i]) for row in table) for i in range(len(header))]
    for r in shown:
        for count, state, _ids in subs.get(id(r), []):
            widths[state_at] = max(widths[state_at], len(f"{count} {state}"))
    lines = [head]

    def put(cells: Sequence[str]) -> str:
        out = [
            c.ljust(widths[i]) if i < n_text else c.rjust(widths[i]) for i, c in enumerate(cells)
        ]
        return "  " + "  ".join(out).rstrip()

    lines.append(put(header))
    for cells, r in zip(body, shown, strict=True):
        lines.append(put(cells))
        for count, state, ids in subs.get(id(r), []):
            pad = " " * (2 + sum(widths[:state_at]) + 2 * state_at)
            sub = f"{count} {state}".ljust(widths[state_at])
            tail = _tasks_text(ids)
            lines.append((pad + sub + ("  " + tail if tail else "")).rstrip())
        if id(r) in notes:
            lines.append(" " * (2 + sum(widths[:state_at]) + 2 * state_at) + notes[id(r)])
    for line in _footer(rows, steps, shown, plan):
        lines += _wrap_line(line, width)
    return lines


def _wrap_line(line: str, width: int | None) -> list[str]:
    """A footer line wrapped at the width. Pieces after the first sit two spaces deeper."""
    if width is None or len(line) <= width:
        return [line]
    text = line.strip()
    head = _wrap_value(text, width - 2)[0]
    out = ["  " + head]
    rest = text[len(head) :].strip()
    if rest:
        out += ["    " + piece for piece in _wrap_value(rest, width - 4)]
    return out


def _footer(
    rows: Sequence[RunRow], steps: Sequence[RunRow], shown: Sequence[RunRow], plan: PlanDocument
) -> list[str]:
    if all(r.write_only for r in rows):
        job = rows[0].values.get("slurm.job_id", "?")
        files = plan.output_files()
        target = files[0][1].file if files and files[0][1].file else "<output>"
        return [
            "  Captured inside the job when the output was written. The job had not ended.",
            f"  For the final record: okasa annotate {target} --slurm {job}",
        ]
    lines = []
    spans = any(r.array for r in rows) or any(r.label == "total" for r in shown)
    lines.append(
        "  elapsed of an array and of the total: first start to last end, waits included."
        if spans
        else "  elapsed: wall time of the job."
    )
    lines.append("  CPU h: CPU time allocated (sacct CPUTime), summed over tasks.")
    lines.append(
        "  max RSS: peak of one task over all job steps, sampled every 30 s by default. "
        "Short peaks can be missed."
    )
    pending = [r.label for r in rows if r.write_only]
    if pending:
        lines.append(
            f"  Rows {', '.join(pending)} were captured inside the job when the output was "
            "written. The job had not ended."
        )
    return lines


# ------------------------------------------------------------------ NOTES: free annotations


def value_text(value: Any) -> str:
    if value is None:
        return "?"
    if isinstance(value, str):
        return value
    if isinstance(value, (list, tuple)) and not any(isinstance(v, (dict, list)) for v in value):
        return ", ".join(value_text(v) for v in value)
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False)


def _wrap_value(text: str, limit: int) -> list[str]:
    """Break a value at spaces, then inside long words. Nothing is cut."""
    if limit < 8 or len(text) <= limit:
        return [text]
    lines: list[str] = []
    current = ""
    for word in text.split(" "):
        while len(word) > limit:
            if current:
                lines.append(current)
                current = ""
            lines.append(word[:limit])
            word = word[limit:]
        candidate = f"{current} {word}" if current else word
        if len(candidate) > limit and current:
            lines.append(current)
            current = word
        else:
            current = candidate
    lines.append(current)
    return lines


def annotation_lines(plan: PlanDocument, width: int | None = None) -> list[str]:
    """``user.*`` and ``git.*`` annotations as lines for ``NOTES``, run first, then steps."""
    entries: list[tuple[str, str, str]] = []
    scopes = [("run", plan.annotations.run)]
    scopes += [
        (s.number, plan.annotations.steps[s.id])
        for s in plan.steps
        if s.id in plan.annotations.steps
    ]
    for scope, values in scopes:
        for key in sorted(values):
            if key.startswith(("user.", "git.")):
                entries.append((scope, key, value_text(values[key])))
    if not entries:
        return []
    w_scope = max(len(e[0]) for e in entries)
    w_key = max(len(e[1]) for e in entries)
    indent = 2 + w_scope + 2 + w_key + 2
    lines = []
    for scope, key, value in entries:
        limit = (width - indent) if width is not None else 10_000
        pieces = _wrap_value(value, limit)
        lines.append(f"  {scope.ljust(w_scope)}  {key.ljust(w_key)}  {pieces[0]}".rstrip())
        lines += [" " * indent + p for p in pieces[1:]]
    return lines


# ------------------------------------------------------------------ the status of a record


def run_status(row: RunRow) -> tuple[str | None, str, bool]:
    """The status shape, its word, and whether the numbers are printed.

    ``PENDING`` is the word ``pending`` with no shape. Only a final state with no start is
    ``did not start``. A completed record has no word.
    """
    if row.did_not_start and row.state in ("PENDING", "REQUEUED"):
        return None, row.state.lower(), False
    if row.did_not_start:
        return "warn", "did not start", False
    if row.write_only or row.state in ("RUNNING", "PENDING"):
        return None, row.state.lower() if row.state != "UNKNOWN" else "running", False
    if row.array:
        counts = dict(final_states(row.values))
        failed = sum(n for s, n in counts.items() if s in FAILED)
        cancelled = counts.get("CANCELLED", 0)
        if failed:
            return "fail", f"{failed} of {row.tasks} failed", True
        if cancelled:
            return "warn", f"{cancelled} of {row.tasks} cancelled", True
        return None, "", True
    if row.state in FAILED:
        return "fail", _WORDS[row.state], True
    if row.state == "CANCELLED":
        return "warn", "cancelled", True
    if row.state in ("COMPLETED", "UNKNOWN"):
        return None, "", True
    return None, row.state.lower().replace("_", " "), True
