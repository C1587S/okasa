"""What the two Slurm diagrams read: the jobs of a flow with what their records say.

``slurm-sequence`` and ``slurm-states`` draw only what a record or a dependency edge of
the spec states. This module reads both sources the
same way, so the two figures agree: a run set bound to the flow (``--runs``), and the
``slurm.*`` annotations of a plan. It draws nothing.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from typing import Any

from okasa.provenance.retries import again_text, reruns, retries_of, retry_ids
from okasa.provenance.runtext import FAILED, clock, implies_ran, zone_text
from okasa.semantics.model import SemanticModel
from okasa.spec.execution import RunRecord

__all__ = [
    "SOURCE_LINE",
    "Facts",
    "Job",
    "Member",
    "Read",
    "Rerun",
    "epoch",
    "mixed_zones",
    "needs_message",
    "ranges",
    "read_facts",
    "read_stamp",
    "says_records_synthetic",
    "state_word",
    "status_of",
    "zone_sentence",
]

#: The Slurm pages that the state names and the dependency rules come from.
SOURCE_LINE = (
    "State names and dependency rules: Slurm 26.11, squeue, sacct, sbatch and job_array pages, "
    "read 2026-12-05."
)
_TASK_TAIL = re.compile(r"_\d+$")
_WORDS = {"OUT_OF_MEMORY": "out of memory", "NODE_FAIL": "node failed"}


def needs_message(layout: str) -> str:
    """The text of a layout that finds no run record."""
    return f"{layout} needs run records: a plan with slurm records, or --runs FILE."


def state_word(state: str) -> str:
    """A state as a lower case word: ``out of memory``."""
    return _WORDS.get(state, state.lower().replace("_", " "))


def status_of(state: str) -> str | None:
    """The status shape of a state: ``fail`` or ``warn``. ``None`` for any other."""
    if state in FAILED:
        return "fail"
    if state == "CANCELLED":
        return "warn"
    return None


def epoch(value: datetime) -> float:
    """Seconds for ordering within one zone. Never printed.

    A time without a zone is read as UTC, so a caller never compares it with a zoned time:
    see :func:`mixed_zones`.
    """
    return (value if value.tzinfo else value.replace(tzinfo=timezone.utc)).timestamp()


def says_records_synthetic(model: SemanticModel) -> bool:
    """True when a caveat of the spec already says that the run records are made up."""
    for text in model.spec.caveats:
        low = text.lower()
        if "run records" in low and ("synthetic" in low or "made up" in low):
            return True
    return False


def zone_sentence(moments: list[datetime]) -> str:
    """The sentence on the zone of the record times. Never claims a zone the records omit."""
    if not moments:
        return ""
    zone = zone_text(moments)
    if zone == "cluster local time":  # the words of the text view and the other figures
        return "Times in cluster local time, as recorded. The records state no zone."
    if zone == "times as recorded":
        return "Times as recorded, zone not stated."
    return f"Times in {zone}."


def mixed_zones(moments: list[datetime]) -> bool:
    """True when zoned and unzoned times are mixed: such times are not comparable."""
    return any(m.tzinfo is None for m in moments) and any(m.tzinfo is not None for m in moments)


def ranges(ids: list[int]) -> str:
    """Task ids as ranges: ``0-3,5``."""
    ordered = sorted(set(ids))
    parts: list[str] = []
    i = 0
    while i < len(ordered):
        j = i
        while j + 1 < len(ordered) and ordered[j + 1] == ordered[j] + 1:
            j += 1
        parts.append(str(ordered[i]) if i == j else f"{ordered[i]}-{ordered[j]}")
        i = j + 1
    return ",".join(parts)


@dataclass
class Member:
    """One job or one task, for the counts of a state diagram."""

    state: str
    started: bool
    task: bool


@dataclass
class Job:
    """A job of the spec with its records.

    ``tasks`` holds the per-task records of a run set. A plan keeps an array as totals, so
    its ``tasks`` is empty and ``members`` is built from the counts per state.
    """

    node: str
    name: str
    job_id: str
    order: int
    array: bool
    array_text: str | None
    declared: int | None
    state: str
    exit_code: str | None
    submit: datetime | None
    start: datetime | None
    end: datetime | None
    partition: str | None
    members: list[Member] = field(default_factory=list)
    tasks: list[RunRecord] = field(default_factory=list)
    task_ids: dict[str, str] = field(default_factory=dict)
    deps: list[tuple[str, str, str]] = field(default_factory=list)  # source node, name, word
    runs_annotate: bool = False
    retry_of: list[int] = field(default_factory=list)  # tasks that a retry job ran again
    read: tuple[str, str] | None = None  # source and time of the read, from a plan

    @property
    def key(self) -> str:
        """The node id, plus ``#retry`` and the job id for a retry, so lifelines stay apart."""
        return f"{self.node}#retry{self.job_id}" if self.retry_of else self.node

    @property
    def recorded(self) -> int:
        return len(self.members)

    @property
    def per_task(self) -> Counter[int]:
        """Records per task id of a run set. A task that ran again has more than one."""
        return Counter(t.task for t in self.tasks if t.task is not None)

    def again(self) -> str:
        """``task 7 twice`` when a run set holds more than one record for a task, else empty."""
        return again_text(self.per_task)

    @property
    def task_count(self) -> int:
        """The distinct tasks of a run set, or the records when no task has an id."""
        ids = self.per_task
        return len(ids) if ids else self.recorded

    @property
    def states(self) -> Counter[str]:
        return Counter(m.state for m in self.members)

    def ids_of(self, state: str) -> str:
        """The task ids of a state as ranges, or an empty text when they are not known."""
        if state in self.task_ids:
            return self.task_ids[state]
        got = [t.task for t in self.tasks if t.state == state and t.task is not None]
        return ranges([i for i in got if i is not None])


@dataclass
class Rerun:
    """A task that ran more than once: its step, its name and its attempts (job, state)."""

    node: str
    name: str
    task: int
    attempts: list[tuple[str, str]]

    @property
    def sentence(self) -> str:
        what = ", ".join(f"{state} in {job}" for job, state in self.attempts)
        times = "twice" if len(self.attempts) == 2 else f"{len(self.attempts)} times"
        return f"Task {self.task} of {self.name} ran {times}: {what}."


@dataclass
class Read:
    """One read of Slurm by ``okasa annotate``: a source, a moment and the jobs it gave."""

    source: str
    at: datetime | None
    jobs: list[str]  # node ids
    ids: list[str]  # job ids


@dataclass
class Facts:
    """The jobs of a model with their records, and what the figure needs to say about them."""

    jobs: list[Job]
    missing: list[str]
    synthetic: bool
    origin: str  # "plan" or "runs"
    reads: list[Read]
    partition: str | None
    first: datetime | None
    reruns: list[Rerun] = field(default_factory=list)

    def moments(self) -> list[datetime]:
        out: list[datetime] = []
        for job in self.jobs:
            out += [t for t in (job.submit, job.start, job.end) if t is not None]
        return out

    def day(self) -> date | None:
        return self.first.date() if self.first is not None else None


def _time(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value)
        except ValueError:
            return None
    return None


def read_stamp(moment: datetime | None) -> str:
    """A read time as ``2026-11-29 00:00 UTC``. ``?`` when it is not known."""
    if moment is None:
        return "?"
    text = moment.strftime("%Y-%m-%d %H:%M")
    offset = moment.utcoffset()
    if offset is None:
        return text
    minutes = round(offset.total_seconds() / 60)
    if minutes == 0:
        return f"{text} UTC"
    sign = "+" if minutes > 0 else "-"
    return f"{text} UTC{sign}{abs(minutes) // 60:02d}:{abs(minutes) % 60:02d}"


def clock_of(moment: datetime | None, first: datetime | None) -> str:
    """``HH:MM:SS`` of a time, ``+1d HH:MM:SS`` on a later day, ``?`` when unknown."""
    if moment is None:
        return "?"
    return clock(moment.isoformat(), first)


def _names(model: SemanticModel) -> dict[str, str]:
    out: dict[str, str] = {}
    for n in model.nodes:
        spec = n.exec
        out[n.id] = spec.job if spec is not None and spec.job else n.label
    return out


def _deps(model: SemanticModel, node: str, names: dict[str, str]) -> list[tuple[str, str, str]]:
    return [
        (e.source, names.get(e.source, e.source), e.dependency)
        for e in model.edges
        if e.target == node and e.dependency is not None
    ]


def _spec_job(
    model: SemanticModel, node_id: str, order: int, names: dict[str, str]
) -> dict[str, Any]:
    node = next(n for n in model.nodes if n.id == node_id)
    spec = node.exec
    array = spec.array if spec is not None else None
    command = (spec.command or "") if spec is not None else ""
    return {
        "node": node_id,
        "name": names[node_id],
        "order": order,
        "array_text": None if array is None else array.text.replace("%", " %"),
        "declared": None if array is None else array.size,
        "deps": _deps(model, node_id, names),
        "runs_annotate": "okasa annotate" in command,
        "spec_array": array is not None,
    }


def _span(records: list[RunRecord]) -> tuple[datetime | None, datetime | None, datetime | None]:
    subs = [r.submit for r in records if r.submit is not None]
    starts = [r.start for r in records if r.start is not None]
    ends = [r.end for r in records if r.end is not None]
    first = min(starts, key=epoch) if starts else None
    last = max(ends, key=epoch) if ends and len(ends) >= len(starts) else None
    return (min(subs, key=epoch) if subs else None), first, last


def _from_runs(base: dict[str, Any], records: list[RunRecord]) -> Job:
    array = base.pop("spec_array") or len(records) > 1 or any(r.task is not None for r in records)
    ordered = sorted(records, key=lambda r: (r.task if r.task is not None else -1, r.job_id))
    submit, start, end = _span(ordered)
    members = [Member(r.state, r.start is not None, array) for r in ordered]
    job_id = _TASK_TAIL.sub("", ordered[0].job_id) if array else ordered[0].job_id
    codes = [r.exit_code for r in ordered if r.exit_code]
    return Job(
        job_id=job_id,
        array=array,
        state=ordered[0].state if not array else "MIXED",
        exit_code=next((c for c in codes if c != "0:0"), codes[0] if codes else None),
        submit=submit,
        start=start,
        end=end,
        partition=None,
        members=members,
        tasks=ordered if array else [],
        **base,
    )


def _from_plan(base: dict[str, Any], values: dict[str, Any]) -> Job:
    states = values.get("slurm.states")
    start = _time(values.get("slurm.start"))
    array = isinstance(states, dict)
    members: list[Member] = []
    task_ids: dict[str, str] = {}
    if isinstance(states, dict):
        for state in sorted(states):
            ran = start is not None and state != "CANCELLED" and implies_ran(state)
            members += [Member(str(state), ran, True) for _ in range(int(states[state]))]
        ids = values.get("slurm.task_ids")
        if isinstance(ids, dict):
            task_ids = {str(k): str(v) for k, v in ids.items()}
    else:
        state = str(values.get("slurm.state", "UNKNOWN"))
        members = [Member(state, start is not None, False)]
    base.pop("spec_array", None)
    return Job(
        job_id=str(values["slurm.job_id"]),
        array=array,
        state="MIXED" if array else str(values.get("slurm.state", "UNKNOWN")),
        exit_code=values.get("slurm.exit_code"),
        submit=_time(values.get("slurm.submit")),
        start=start,
        end=_time(values.get("slurm.end")),
        partition=values.get("slurm.partition"),
        members=members,
        task_ids=task_ids,
        read=_read_of(values),
        **base,
    )


def _read_of(values: dict[str, Any]) -> tuple[str, str] | None:
    source = values.get("slurm.source")
    if source not in ("sacct", "sacct-file"):
        return None
    return str(source), str(values.get("slurm.read_at", ""))


def _retry_jobs(base: dict[str, Any], values: dict[str, Any]) -> list[Job]:
    """One job for each retry of a step record. It shares the node and waits on nothing."""
    out = []
    for record in retries_of(values):
        ids = retry_ids(record)
        mine = {**base, "name": f"{base['name']} · retry", "deps": [], "runs_annotate": False}
        mine["array_text"] = ranges(ids) if ids else None
        mine["declared"] = None
        job = _from_plan(mine, dict(record))
        job.retry_of = ids
        out.append(job)
    return out


def _reads(model: SemanticModel, jobs: list[Job]) -> list[Read]:
    if model.plan is None:
        return []
    groups: dict[tuple[str, str], Read] = {}
    for job in jobs:
        if job.read is None:
            continue
        source, at = job.read
        read = groups.setdefault((source, at), Read(source, _time(at), [], []))
        read.jobs.append(job.key)
        read.ids.append(job.job_id)
    return sorted(groups.values(), key=lambda r: (epoch(r.at) if r.at else 0.0, r.source))


def read_facts(model: SemanticModel) -> Facts:
    """Read the jobs of a model that have a record, in spec order.

    A run set bound to the flow is one source. A plan with ``slurm.*`` annotations is the
    other, and the model holds it as the run set ``plan-annotations``. A job of the spec with
    no record goes to ``missing``.
    """
    runs = model.runs
    if runs is None:
        raise ValueError(needs_message("the slurm layouts"))
    names = _names(model)
    from_plan = runs.id == "plan-annotations" and model.plan is not None
    steps = model.plan.annotations.steps if from_plan and model.plan is not None else {}
    jobs: list[Job] = []
    missing: list[str] = []
    rerun: list[Rerun] = []
    order = 0
    for node in model.nodes:
        spec = node.exec
        if not (node.is_op or (node.is_external and spec is not None)) and not (
            from_plan and "slurm.job_id" in steps.get(node.id, {})
        ):
            continue
        base = _spec_job(model, node.id, order, names)
        retries: list[Job] = []
        if from_plan:
            values = steps.get(node.id)
            job = None
            if values and "slurm.job_id" in values:
                retries = _retry_jobs(base, dict(values))
                job = _from_plan(base, dict(values))
                rerun += _reruns(node.id, base["name"], dict(values))
        else:
            records = [r for r in runs.records if r.node == node.id]
            job = _from_runs(base, records) if records else None
        if job is not None:
            jobs += [job, *retries]
            order += 1
        elif spec is not None and spec.job:
            missing.append(spec.job)
    jobs.sort(key=lambda j: j.order)
    partition = next((j.partition for j in jobs if j.partition), None)
    first = None
    for job in jobs:
        for t in (job.submit, job.start, job.end):
            if t is not None and (first is None or epoch(t) < epoch(first)):
                first = t
    return Facts(
        jobs=jobs,
        missing=missing,
        synthetic=runs.synthetic,
        origin="plan" if from_plan else "runs",
        reads=_reads(model, jobs) if from_plan else [],
        partition=partition,
        first=first,
        reruns=rerun if from_plan else _run_set_reruns(jobs),
    )


def _reruns(node: str, name: str, values: dict[str, Any]) -> list[Rerun]:
    return [Rerun(node, name, r.task, r.attempts) for r in reruns(values)]


def _run_set_reruns(jobs: list[Job]) -> list[Rerun]:
    """The tasks that a run set records more than once, in the order of their records."""
    out = []
    for job in jobs:
        for task, count in sorted(job.per_task.items()):
            if count < 2:
                continue
            tries = sorted((t for t in job.tasks if t.task == task), key=_try_key)
            attempts: list[tuple[str, str]] = [
                (_TASK_TAIL.sub("", t.job_id), t.state) for t in tries
            ]
            out.append(Rerun(job.node, job.name, task, attempts))
    return out


def _try_key(record: RunRecord) -> tuple[float, str]:
    return (epoch(record.start) if record.start else 0.0, record.job_id)
