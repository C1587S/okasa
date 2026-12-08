"""Check and apply annotations of a plan.

A key is ``namespace.name`` with the namespace ``slurm``, ``user`` or ``git``.
A value is plain JSON. A string that looks like an absolute path is refused,
since a plan holds relative paths only. A Slurm field a person names holds a path
only as the rules of private paths let any path show. All annotations of a plan take at most
64 KiB as compact JSON.
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from okasa.provenance.files import scrub

if TYPE_CHECKING:
    from okasa.provenance.model import PlanDocument

__all__ = [
    "MAX_BYTES",
    "NAMESPACES",
    "SLURM_KEYS",
    "apply_annotations",
    "check_annotations",
    "resolve_step",
]

#: Largest size of the annotations of one plan, as compact JSON in UTF-8.
MAX_BYTES = 64 * 1024
NAMESPACES = ("slurm", "user", "git")

#: The ``slurm.*`` keys that may be stored.
SLURM_KEYS = frozenset(
    {
        "slurm.job_id",
        "slurm.array_task",
        "slurm.job_step",
        "slurm.state",
        "slurm.states",
        "slurm.task_ids",
        "slurm.task_elapsed_max_s",
        "slurm.read_at",
        "slurm.tasks",
        "slurm.exit_code",
        "slurm.partition",
        "slurm.nodes",
        "slurm.cpus",
        "slurm.submit",
        "slurm.start",
        "slurm.end",
        "slurm.elapsed_s",
        "slurm.cpu_used_s",
        "slurm.cpu_hours",
        "slurm.max_rss_bytes",
        "slurm.req_mem_bytes",
        "slurm.source",
        "slurm.synthetic",
        "slurm.included",
        "slurm.retries",
        "slurm.retry_of",
    }
)

_NAME = re.compile(r"^[a-z0-9_.-]+$")
_ABSOLUTE = re.compile(r"^(?:[/~]|[A-Za-z]:[\\/])")


def _included(values: Mapping[str, Any]) -> set[str]:
    named = values.get("slurm.included")
    if not isinstance(named, list):
        return set()
    return {str(n).lower() for n in named}


def _check_key(key: str, included: set[str]) -> None:
    namespace, dot, name = key.partition(".")
    if not dot or not name:
        raise ValueError(f"annotation key {key!r} is not of the form namespace.name")
    if namespace not in NAMESPACES:
        raise ValueError(
            f"annotation key {key!r}: the namespace {namespace!r} is not one of "
            f"{', '.join(NAMESPACES)}"
        )
    if not _NAME.match(name):
        raise ValueError(
            f"annotation key {key!r}: the name may hold lowercase letters, digits, '_', '-' and '.'"
        )
    if namespace == "slurm" and key not in SLURM_KEYS and name not in included:
        raise ValueError(
            f"annotation key {key!r} is not on the Slurm allowlist. Name it in slurm.included "
            f"(okasa annotate --slurm-include) to store it"
        )


def _check_value(key: str, value: Any, *, paths: bool) -> None:
    if value is None or isinstance(value, (bool, int)):
        return
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError(f"annotation {key!r}: NaN and infinity are not JSON values")
        return
    if isinstance(value, str):
        if paths and _ABSOLUTE.match(value):
            raise ValueError(
                f"annotation {key!r}: {value!r} looks like an absolute path. "
                f"A plan holds relative paths only"
            )
        return
    if isinstance(value, (list, tuple)):
        for item in value:
            _check_value(key, item, paths=paths)
        return
    if isinstance(value, dict):
        for name, item in value.items():
            if not isinstance(name, str):
                raise ValueError(f"annotation {key!r}: object keys must be text")
            _check_value(key, item, paths=paths)
        return
    raise ValueError(f"annotation {key!r}: {type(value).__name__} is not a JSON value")


def _check_retries(value: Any, included: set[str]) -> None:
    """``slurm.retries`` is a list of records. A record holds ``slurm.*`` keys, no retries."""
    if not isinstance(value, list):
        raise ValueError("annotation 'slurm.retries' must be a list of Slurm records")
    for record in value:
        if not isinstance(record, dict):
            raise ValueError("annotation 'slurm.retries' must be a list of Slurm records")
        for name in record:
            if name == "slurm.retries":
                raise ValueError("a retry record cannot hold retries")
            _check_key(name, included | _included(record))


def _check_map(values: Mapping[str, Any]) -> None:
    included = _included(values)
    for key, value in values.items():
        _check_key(key, included)
        if key == "slurm.retries":
            _check_retries(value, included)
        name = key.partition(".")[2]
        # A field the person asked for by name may hold a path, such as WorkDir.
        _check_value(key, value, paths=not (key.startswith("slurm.") and name in included))


def check_annotations(run: Mapping[str, Any], steps: Mapping[str, Mapping[str, Any]]) -> None:
    """Raise ValueError when keys, values or the total size are not allowed."""
    _check_map(run)
    for values in steps.values():
        _check_map(values)
    size = len(
        json.dumps({"run": run, "steps": steps}, separators=(",", ":"), ensure_ascii=False).encode()
    )
    if size > MAX_BYTES:
        raise ValueError(f"annotations take {size:,} bytes. The limit is {MAX_BYTES:,}")


def resolve_step(plan: PlanDocument, step: str) -> str:
    """Return the id of a step given by id or by number such as ``2.2``."""
    for item in plan.steps:
        if item.id == step:
            return item.id
    for item in plan.steps:
        if item.number == step:
            return item.id
    ids = ", ".join(f"{s.number} {s.id}" for s in plan.steps[:8])
    raise ValueError(f"plan has no step {step!r}. Steps start: {ids}")


def _with_retry(
    target: dict[str, Any], values: Mapping[str, Any], retry_of: int | str | None
) -> dict[str, Any]:
    """The new ``slurm.retries`` of a step record: the record of a retry is added or replaced."""
    from okasa.provenance.retries import parse_ids, retry_ids

    if "slurm.job_id" not in target:
        raise ValueError(
            "a retry belongs to the record of its step. Annotate the step with --slurm first"
        )
    if "slurm.job_id" not in values or any(not k.startswith("slurm.") for k in values):
        raise ValueError("a retry is a Slurm record. Give it with --slurm JOBID")
    record = {k: v for k, v in values.items() if v is not None and k != "slurm.retries"}
    if retry_of is not None:
        record["slurm.retry_of"] = ",".join(str(t) for t in parse_ids(retry_of))
    else:
        ids = retry_ids(record)
        if not ids:
            raise ValueError(
                "a retry that is not an array job needs the task it ran again: --retry-of TASK"
            )
        record["slurm.retry_of"] = ",".join(str(t) for t in ids)
    kept = [
        r
        for r in target.get("slurm.retries", [])
        if r.get("slurm.job_id") != record["slurm.job_id"]
    ]
    return {"slurm.retries": [*kept, record]}


def apply_annotations(
    plan: PlanDocument,
    step: str | None,
    values: Mapping[str, Any],
    *,
    retry: bool = False,
    retry_of: int | str | None = None,
) -> None:
    """Change the annotations of a plan in place. A failed call changes nothing.

    With ``retry`` the ``slurm.*`` values are the record of a job that ran tasks of the step
    again. The record of the step stays, and the retry is added to ``slurm.retries``.
    """
    run = dict(plan.annotations.run)
    steps = {k: dict(v) for k, v in plan.annotations.steps.items()}
    target = run
    if step is not None:
        step_id = resolve_step(plan, step)
        target = steps.setdefault(step_id, {})
    if retry or retry_of is not None:
        if step is None:
            raise ValueError("a retry belongs to a step. Give --step")
        values = _with_retry(target, values, retry_of)
    for key, value in values.items():
        if value is None:
            target.pop(key, None)
        else:
            target[key] = scrub(value) if key.startswith("slurm.") else value
    steps = {k: v for k, v in steps.items() if v}
    check_annotations(run, steps)
    plan.annotations.run = run
    plan.annotations.steps = steps
