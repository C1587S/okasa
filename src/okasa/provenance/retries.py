"""Retries of an array step: tasks that ran again in a new job.

A retry is part of its step. The plan keeps it under the record of the step, as
``slurm.retries``, a list of records with the same keys. Each holds ``slurm.retry_of``,
the array task ids that it ran again. This module reads those keys. It draws nothing.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

__all__ = [
    "Rerun",
    "again_text",
    "final_states",
    "last_end",
    "parse_ids",
    "reruns",
    "retries_of",
    "retry_ids",
    "task_states",
]

_IDS = re.compile(r"^\d+(?:-\d+)?(?:,\d+(?:-\d+)?)*$")
_TIMES = {2: "twice", 3: "three times", 4: "four times"}


def parse_ids(text: Any) -> list[int]:
    """Task ids from ``7``, ``3,7`` or ``1-3,7``. Raises ``ValueError`` for any other text."""
    if isinstance(text, bool) or not isinstance(text, (int, str)):
        raise ValueError(f"{text!r} are not task ids like 7 or 1-3,7")
    word = str(text).strip()
    if not _IDS.match(word):
        raise ValueError(f"{text!r} are not task ids like 7 or 1-3,7")
    ids: list[int] = []
    for part in word.split(","):
        first, _, last = part.partition("-")
        ids.extend(range(int(first), int(last or first) + 1))
    return ids


def retries_of(values: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """The retry records of a step record, in the order they were added."""
    found = values.get("slurm.retries")
    if not isinstance(found, list):
        return []
    return [r for r in found if isinstance(r, Mapping)]


def retry_ids(record: Mapping[str, Any]) -> list[int]:
    """The task ids that a retry record ran again. Empty when it names none."""
    for key in ("slurm.retry_of", "slurm.array_task"):
        value = record.get(key)
        if value not in (None, ""):
            try:
                return parse_ids(value)
            except ValueError:
                return []
    return []


def last_end(values: Mapping[str, Any]) -> str | None:
    """The end of a step: the latest ``slurm.end`` of its record and of its retries.

    The step ends when its last job ends, the retry included. Times that cannot be compared,
    as a time with a zone and one without, keep the order of the records and the last one wins.
    """
    found = [values.get("slurm.end"), *(r.get("slurm.end") for r in retries_of(values))]
    ends = [e for e in found if isinstance(e, str)]
    if not ends:
        return None
    try:
        return max(ends, key=datetime.fromisoformat)
    except ValueError:
        return ends[-1]
    except TypeError:
        return ends[-1]


def task_states(values: Mapping[str, Any]) -> dict[int, str]:
    """The state of each task of an array record. Empty when the record names no tasks."""
    where = values.get("slurm.task_ids")
    out: dict[int, str] = {}
    if isinstance(where, Mapping):
        for state, ids in where.items():
            try:
                for task in parse_ids(ids):
                    out[task] = str(state)
            except ValueError:
                continue
    return out


def _states_of(record: Mapping[str, Any]) -> dict[int, str]:
    """The state of each task a retry record ran. One state for all when it names no split."""
    split = task_states(record)
    if split:
        return split
    state = str(record.get("slurm.state") or "UNKNOWN")
    return dict.fromkeys(retry_ids(record), state)


def final_states(values: Mapping[str, Any]) -> Counter[str]:
    """The state counts of an array step after its retries. A retry replaces a task's state."""
    states = values.get("slurm.states")
    counts: Counter[str] = Counter()
    if isinstance(states, Mapping):
        counts.update({str(k): int(v) for k, v in states.items()})
    per_task = task_states(values)
    for record in retries_of(values):
        for task, state in _states_of(record).items():
            old = per_task.get(task)
            if old is not None:
                counts[old] -= 1
            counts[state] += 1
            per_task[task] = state
    return Counter({k: v for k, v in counts.items() if v > 0})


@dataclass
class Rerun:
    """A task that ran more than once: its attempts as (job id, state), oldest first."""

    task: int
    attempts: list[tuple[str, str]] = field(default_factory=list)


def reruns(values: Mapping[str, Any]) -> list[Rerun]:
    """The tasks of a step record that its retries ran again, by task id."""
    first = task_states(values)
    job = str(values.get("slurm.job_id", "?"))
    found: dict[int, Rerun] = {}
    for record in retries_of(values):
        name = str(record.get("slurm.job_id", "?"))
        for task, state in _states_of(record).items():
            run = found.get(task)
            if run is None:
                run = found[task] = Rerun(task, [(job, first[task])] if task in first else [])
            run.attempts.append((name, state))
    return [found[t] for t in sorted(found)]


def again_text(counts: Mapping[int, int]) -> str:
    """``task 7 twice``, or ``task 7 twice, tasks 3,5 three times``, from records per task."""
    groups: dict[int, list[int]] = {}
    for task, n in sorted(counts.items()):
        if n > 1:
            groups.setdefault(n, []).append(task)
    parts = []
    for n, tasks in sorted(groups.items()):
        word = "task" if len(tasks) == 1 else "tasks"
        parts.append(f"{word} {','.join(str(t) for t in tasks)} {_TIMES.get(n, f'{n} times')}")
    return ", ".join(parts)
