"""Slurm records: read ``sacct`` output into plan annotations.

Only the fields of the allowlist are stored. User, account, folder, command
line, node list, cluster and job name stay out unless a person names them with
``include``. Nothing here starts a job. :func:`run_sacct` is the one function
that runs a program, and its runner can be replaced in tests.
"""

from __future__ import annotations

import os
import re
import subprocess
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any, get_args

from okasa.provenance.annotate import SLURM_KEYS
from okasa.provenance.files import scrub
from okasa.provenance.retries import retries_of, retry_ids, task_states

if TYPE_CHECKING:
    from okasa.provenance.model import PlanDocument
    from okasa.spec.execution import RunSet

__all__ = [
    "FORMAT_FIELDS",
    "NOT_STORED",
    "SlurmError",
    "capture_env",
    "is_final",
    "is_synthetic",
    "parse_sacct",
    "record_from_rows",
    "run_sacct",
    "runs_from_plan",
    "selector_from_record",
]

#: Columns that ``sacct`` is asked for. Everything the allowlist needs, nothing else.
FORMAT_FIELDS = (
    "JobID",
    "State",
    "ExitCode",
    "Partition",
    "NNodes",
    "AllocCPUS",
    "Submit",
    "Start",
    "End",
    "ElapsedRaw",
    "TotalCPU",
    "CPUTimeRAW",
    "MaxRSS",
    "ReqMem",
)
#: The ``sacct`` columns never stored by default. ``--slurm-include`` lets one in.
NOT_STORED = (
    "User",
    "Account",
    "WorkDir",
    "SubmitLine",
    "NodeList",
    "Cluster",
    "MaxRSSNode",
    "JobName",
)
#: States after which the accounting record does not change.
_OPEN_STATES = frozenset({"PENDING", "RUNNING", "REQUEUED", "RESIZING", "SUSPENDED", "COMPLETING"})
_TIME_FORMAT = "%Y-%m-%dT%H:%M:%S%z"
_UNITS = {"": 1, "K": 1024, "M": 1024**2, "G": 1024**3, "T": 1024**4, "P": 1024**5}
_MEMORY = re.compile(r"^(\d+(?:\.\d+)?)([KMGTP]?)([cn]?)$", re.I)
_JOBID = re.compile(
    r"^(?P<job>\d+)(?:_(?P<task>\d+|\[[^\]]*\]))?(?:\+(?P<het>\d+))?"
    r"(?:\.(?P<step>[A-Za-z0-9_-]+))?$"
)
_ZONE = re.compile(r"([+-])(\d{2})(\d{2})$")
_MISSING_TIME = {"", "unknown", "none"}


class SlurmError(ValueError):
    """A Slurm file or command that cannot be read."""


# ------------------------------------------------------------------ value parsers


def _seconds(text: str) -> float | None:
    """TotalCPU: ``[D-][H:]M:S[.ffffff]`` as seconds."""
    text = text.strip()
    if not text:
        return None
    days = 0
    if "-" in text:
        head, text = text.split("-", 1)
        days = int(head)
    parts = text.split(":")
    if len(parts) > 3:
        raise SlurmError(f"{text!r} is not a CPU time like '1-02:03:04.5'")
    total = 0.0
    for part in parts:
        total = total * 60 + float(part)
    return days * 86400 + total


def _bytes(text: str, cpus: int | None = None, nodes: int | None = None) -> int | None:
    """MaxRSS and ReqMem: a number with K, M, G, T, P or no unit, powers of 1024."""
    text = text.strip()
    if not text:
        return None
    match = _MEMORY.match(text)
    if match is None:
        raise SlurmError(f"{text!r} is not a memory size like '4000M' or '16G'")
    number, unit, per = match.group(1), match.group(2).upper(), match.group(3).lower()
    value = float(number) * _UNITS[unit]
    if per == "c" and cpus:
        value *= cpus
    elif per == "n" and nodes:
        value *= nodes
    return round(value)


def _state(text: str) -> str:
    """State code without the ``+`` detail and without words such as ``by 123``."""
    return re.split(r"[+\s]", text.strip(), maxsplit=1)[0]


def _time(text: str) -> str | None:
    """A time as ISO 8601. The zone is kept when the file has one."""
    text = text.strip()
    if text.lower() in _MISSING_TIME:
        return None
    text = _ZONE.sub(r"\1\2:\3", text) if re.search(r"T\d\d:\d\d:\d\d[+-]\d{4}$", text) else text
    try:
        datetime.fromisoformat(text)
    except ValueError:
        raise SlurmError(f"{text!r} is not an ISO 8601 time") from None
    return text


def _int(text: str) -> int | None:
    text = text.strip()
    return int(text) if text else None


def _typed(row: dict[str, str]) -> dict[str, Any]:
    out: dict[str, Any] = dict(row)
    for key, value in row.items():
        lower = key.lower()
        if lower == "state":
            out[key] = _state(value)
        elif lower in ("elapsedraw", "cputimeraw", "nnodes", "alloccpus", "ncpus"):
            out[key] = _int(value)
        elif lower == "totalcpu":
            out[key] = _seconds(value)
        elif lower == "maxrss":
            out[key] = _bytes(value)
        elif lower in ("start", "end", "submit"):
            out[key] = _time(value)
        elif lower == "reqmem":
            match = _MEMORY.match(value.strip())
            out["ReqMemPer"] = match.group(3).lower() if match and match.group(3) else None
            out[key] = _bytes(value)
    return out


def _col(row: Mapping[str, Any], name: str) -> Any:
    for key, value in row.items():
        if key.lower() == name.lower():
            return value
    return None


# ------------------------------------------------------------------ parse


def is_synthetic(text: str) -> bool:
    """True when a saved ``sacct`` file has a ``# synthetic`` comment line."""
    return any(
        line.strip().lower().startswith("# synthetic") or line.strip().lower() == "#synthetic"
        for line in text.splitlines()
    )


def parse_sacct(text: str) -> list[dict[str, Any]]:
    """Read ``sacct --parsable2`` text into one dict per row.

    The first line that is not a comment is the header. Lines that start with
    ``#`` are comments. Known columns are converted: ``ElapsedRaw`` and
    ``CPUTimeRAW`` to int, ``TotalCPU`` to seconds, ``MaxRSS`` and ``ReqMem`` to
    bytes, ``State`` to its code and ``Start`` and ``End`` to ISO 8601 text or
    ``None``. A legacy ``ReqMem`` such as ``4000Mc`` keeps its per-CPU or
    per-node mark in ``ReqMemPer``.
    """
    lines = [ln for ln in text.splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
    if not lines:
        raise SlurmError("the sacct text has no header line. Run sacct with --parsable2")
    header = [h.strip() for h in lines[0].split("|")]
    if not any(h.lower() == "jobid" for h in header):
        raise SlurmError(f"the sacct header {lines[0]!r} has no JobID column")
    rows = []
    for number, line in enumerate(lines[1:], start=2):
        cells = line.split("|")
        if len(cells) < len(header):
            cells += [""] * (len(header) - len(cells))
        if len(cells) > len(header):
            raise SlurmError(
                f"sacct row {number} has {len(cells)} fields. The header has {len(header)}"
            )
        rows.append(_typed(dict(zip(header, cells, strict=True))))
    return rows


# ------------------------------------------------------------------ records


def _split_id(text: str) -> dict[str, Any]:
    match = _JOBID.match(text.strip())
    if match is None:
        raise SlurmError(f"{text!r} is not a job id like 123, 123_4, 123.batch or 123_4.batch")
    parts = match.groupdict()
    if parts["het"] is not None:
        raise SlurmError(
            f"{text!r} is a heterogeneous job (HetJobID+Offset). Record one component with "
            f"sacct, or leave it out"
        )
    return parts


def _task_ids(text: str) -> list[int]:
    if not text.startswith("["):
        return [int(text)]
    ids: list[int] = []
    for part in text.strip("[]").split("%")[0].split(","):
        if not part:
            continue
        span, _, stride = part.partition(":")
        first, _, last = span.partition("-")
        ids.extend(range(int(first), int(last or first) + 1, int(stride or 1)))
    return ids


def _ranges(ids: Iterable[int]) -> str:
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


def _clean(value: float) -> int | float:
    return int(value) if float(value).is_integer() else round(value, 6)


def _put(record: dict[str, Any], key: str, value: Any) -> None:
    if value is not None and value != "":
        record[key] = value


#: Keys that a job which never started cannot have measured. ``cpus`` and ``nodes`` are then
#: the request.
_MEASURED = (
    "slurm.elapsed_s",
    "slurm.cpu_hours",
    "slurm.cpu_used_s",
    "slurm.max_rss_bytes",
    "slurm.exit_code",
    "slurm.cpus",
    "slurm.nodes",
    "slurm.task_elapsed_max_s",
)


def _without_measures(rec: dict[str, Any]) -> dict[str, Any]:
    """Drop the measured keys of a record that has no start and no state that implies a run."""
    from okasa.provenance.runtext import implies_ran

    if rec.get("slurm.start"):
        return rec
    states = rec.get("slurm.states")
    names = list(states) if isinstance(states, dict) else [str(rec.get("slurm.state") or "")]
    code = rec.get("slurm.exit_code")
    if any(implies_ran(n, code) for n in names):
        return rec
    return {k: v for k, v in rec.items() if k not in _MEASURED}


def _span(starts: list[str], ends: list[str], started: int) -> tuple[str | None, str | None, Any]:
    first = min(starts, key=datetime.fromisoformat) if starts else None
    last = max(ends, key=datetime.fromisoformat) if ends else None
    if last is None or len(ends) < started or first is None:
        return first, None, None
    seconds = (datetime.fromisoformat(last) - datetime.fromisoformat(first)).total_seconds()
    return first, last, _clean(seconds)


def _single(job_line: dict[str, Any], steps: list[dict[str, Any]]) -> dict[str, Any]:
    rec: dict[str, Any] = {}
    cpus = _col(job_line, "AllocCPUS")
    nodes = _col(job_line, "NNodes")
    _put(rec, "slurm.state", _col(job_line, "State"))
    _put(rec, "slurm.exit_code", _col(job_line, "ExitCode"))
    _put(rec, "slurm.partition", _col(job_line, "Partition"))
    _put(rec, "slurm.nodes", nodes)
    _put(rec, "slurm.cpus", cpus)
    _put(rec, "slurm.submit", _col(job_line, "Submit"))
    _put(rec, "slurm.start", _col(job_line, "Start"))
    _put(rec, "slurm.end", _col(job_line, "End"))
    _put(rec, "slurm.elapsed_s", _col(job_line, "ElapsedRaw"))
    cpu_used = _col(job_line, "TotalCPU")
    _put(rec, "slurm.cpu_used_s", None if cpu_used is None else _clean(cpu_used))
    raw = _col(job_line, "CPUTimeRAW")
    _put(rec, "slurm.cpu_hours", None if raw is None else round(raw / 3600, 6))
    rss = [v for r in [job_line, *steps] if (v := _col(r, "MaxRSS")) is not None]
    _put(rec, "slurm.max_rss_bytes", max(rss) if rss else None)
    mem = _col(job_line, "ReqMem")
    per = _col(job_line, "ReqMemPer")
    if mem is not None and per == "c" and cpus:
        mem *= cpus
    elif mem is not None and per == "n" and nodes:
        mem *= nodes
    _put(rec, "slurm.req_mem_bytes", mem)
    return rec


def _array(lines: list[dict[str, Any]], steps: list[dict[str, Any]]) -> dict[str, Any]:
    rec: dict[str, Any] = {}
    ids: list[int] = []
    states: dict[str, int] = {}
    by_state: dict[str, list[int]] = {}
    for line in lines:
        found = _task_ids(_split_id(str(_col(line, "JobID")))["task"])
        ids.extend(found)
        state = _col(line, "State") or "UNKNOWN"
        states[state] = states.get(state, 0) + len(found)
        by_state.setdefault(state, []).extend(found)
    rec["slurm.task_ids"] = {k: _ranges(v) for k, v in sorted(by_state.items())}
    rec["slurm.array_task"] = _ranges(ids)
    rec["slurm.tasks"] = len(set(ids))
    rec["slurm.states"] = dict(sorted(states.items()))
    ordered = sorted(
        (r for r in lines if _col(r, "ExitCode")),
        key=lambda r: min(_task_ids(_split_id(str(_col(r, "JobID")))["task"])),
    )
    codes = [str(_col(r, "ExitCode")) for r in ordered]
    if codes:
        rec["slurm.exit_code"] = next((c for c in codes if c != "0:0"), "0:0")
    elapsed_all = [v for r in lines if (v := _col(r, "ElapsedRaw")) is not None]
    _put(rec, "slurm.task_elapsed_max_s", max(elapsed_all) if elapsed_all else None)
    for key, name in (("slurm.partition", "Partition"), ("slurm.req_mem_bytes", "ReqMem")):
        _put(rec, key, next((v for r in lines if (v := _col(r, name)) not in (None, "")), None))
    for key, name in (("slurm.nodes", "NNodes"), ("slurm.cpus", "AllocCPUS")):
        values = [v for r in lines if (v := _col(r, name))]
        _put(rec, key, max(values) if values else None)
    submits = [v for r in lines if (v := _col(r, "Submit"))]
    _put(rec, "slurm.submit", min(submits, key=datetime.fromisoformat) if submits else None)
    starts = [v for r in lines if (v := _col(r, "Start"))]
    ends = [v for r in lines if (v := _col(r, "End"))]
    first, last, elapsed = _span(starts, ends, len(starts))
    _put(rec, "slurm.start", first)
    _put(rec, "slurm.end", last)
    _put(rec, "slurm.elapsed_s", elapsed)
    used = [v for r in lines if (v := _col(r, "TotalCPU")) is not None]
    _put(rec, "slurm.cpu_used_s", _clean(sum(used)) if used else None)
    raw = [v for r in lines if (v := _col(r, "CPUTimeRAW")) is not None]
    _put(rec, "slurm.cpu_hours", round(sum(raw) / 3600, 6) if raw else None)
    rss = [v for r in [*lines, *steps] if (v := _col(r, "MaxRSS")) is not None]
    _put(rec, "slurm.max_rss_bytes", max(rss) if rss else None)
    return rec


def record_from_rows(
    rows: Sequence[Mapping[str, Any]], job: str, *, include: Sequence[str] = ()
) -> dict[str, Any]:
    """Build the ``slurm.*`` annotations of one job, task or step from parsed rows.

    Parameters
    ----------
    rows
        Rows from :func:`parse_sacct`.
    job
        The selector: ``JOBID``, ``JOBID_TASK``, ``JOBID.STEP`` or ``JOBID_TASK.STEP``.
        For a job that is an array, ``JOBID`` records the whole array as one record.
    include
        Columns outside the allowlist to store anyway, as ``slurm.<column in lowercase>``.
        The names go to ``slurm.included``.

    Raises
    ------
    ValueError
        For a heterogeneous job, a selector with no rows, or an included column
        that the rows do not have.
    """
    want = _split_id(job)
    if not rows:
        raise SlurmError("the sacct text has no rows")
    mine: list[dict[str, Any]] = []
    for row in rows:
        parts = _split_id(str(_col(row, "JobID")))
        if parts["job"] != want["job"]:
            continue
        mine.append({**row, "_task": parts["task"], "_step": parts["step"]})
    if not mine:
        raise SlurmError(f"the sacct text has no rows for job {want['job']}")
    task = want["task"]

    def of_task(row: dict[str, Any]) -> bool:
        if task is None:
            return True
        return row["_task"] is not None and int(task) in _task_ids(row["_task"])

    job_lines = [r for r in mine if r["_step"] is None and of_task(r)]
    step_rows = [r for r in mine if r["_step"] is not None and of_task(r)]
    if not job_lines:
        raise SlurmError(f"the sacct text has no job line for {job}")
    rec: dict[str, Any] = {"slurm.job_id": want["job"]}
    if want["step"] is not None:
        wanted = [r for r in step_rows if r["_step"] == want["step"]]
        if len(wanted) != 1:
            hint = " Give a task, as 123_4.batch" if len(wanted) > 1 else ""
            raise SlurmError(f"the sacct text has {len(wanted)} rows for step {job}.{hint}")
        own = wanted[0]
        head = job_lines[0]
        rec.update(_single(own, []))
        rec["slurm.job_step"] = want["step"]
        _put(rec, "slurm.partition", _col(head, "Partition"))
        _put(rec, "slurm.req_mem_bytes", _single(head, []).get("slurm.req_mem_bytes"))
        source = head
        if task is not None:
            rec["slurm.array_task"] = int(task)
    elif task is None and any(r["_task"] is not None for r in job_lines):
        rec.update(_array(job_lines, step_rows))
        source = job_lines[0]
    else:
        if len(job_lines) != 1:
            raise SlurmError(f"the sacct text has {len(job_lines)} job lines for {job}")
        rec.update(_single(job_lines[0], step_rows))
        source = job_lines[0]
        if task is not None:
            rec["slurm.array_task"] = int(task)
    return _with_included(_without_measures(rec), source, include)


def _with_included(
    rec: dict[str, Any], row: Mapping[str, Any], include: Sequence[str]
) -> dict[str, Any]:
    if not include:
        return rec
    names: list[str] = []
    for field in include:
        found = next((k for k in row if not k.startswith("_") and k.lower() == field.lower()), None)
        if found is None:
            have = ", ".join(k for k in row if not k.startswith("_"))
            raise SlurmError(f"the sacct text has no column {field!r}. Columns: {have}")
        key = f"slurm.{found.lower()}"
        if key in SLURM_KEYS or key in rec:
            raise SlurmError(f"{found} is stored already as {key}. Leave it out of the includes")
        rec[key] = scrub(row[found])
        names.append(found)
    rec["slurm.included"] = names
    return rec


# ------------------------------------------------------------------ reading sacct


def run_sacct(
    job: str,
    *,
    fields: Sequence[str] = (),
    runner: Callable[..., Any] | None = None,
) -> str:
    """Run ``sacct`` for a job and return its text.

    The command is ``sacct -j JOB --array --parsable2 --units=K --format=...``
    with ``SLURM_TIME_FORMAT`` set. Before Slurm 23.02 ``--array`` does not exist,
    so the command is tried again without it. ``fields`` adds columns to the
    format. ``runner`` replaces :func:`subprocess.run`, for tests.
    """
    run = runner or subprocess.run
    base = job.split(".", 1)[0]
    _split_id(job)
    columns = list(FORMAT_FIELDS)
    columns += [f for f in fields if f.lower() not in {c.lower() for c in columns}]
    command = [
        "sacct",
        "-j",
        base,
        "--array",
        "--parsable2",
        "--units=K",
        f"--format={','.join(columns)}",
    ]
    env = {**os.environ, "SLURM_TIME_FORMAT": _TIME_FORMAT}
    for attempt in (command, [c for c in command if c != "--array"]):
        try:
            done = run(attempt, capture_output=True, text=True, env=env, check=False)
        except FileNotFoundError:
            raise SlurmError(
                "sacct was not found. Run this on a Slurm login node, or save the output of "
                "sacct --parsable2 and pass it with --slurm-file"
            ) from None
        if done.returncode == 0:
            return str(done.stdout)
    detail = str(done.stderr).strip() or f"exit code {done.returncode}"
    raise SlurmError(f"sacct failed: {detail}")


def is_final(record: Mapping[str, Any]) -> bool:
    """True when the state of a record can no longer change."""
    states = record.get("slurm.states")
    if isinstance(states, dict):
        return not any(s in _OPEN_STATES for s in states)
    return record.get("slurm.state") not in _OPEN_STATES


def selector_from_record(values: Mapping[str, Any]) -> str:
    """The sacct selector of a stored record, for ``okasa annotate --slurm auto``."""
    job = values.get("slurm.job_id")
    if job is None:
        raise SlurmError("there is no stored slurm.job_id to read. Give --slurm JOBID")
    text = str(job)
    task = values.get("slurm.array_task")
    if isinstance(task, int) and not isinstance(task, bool):
        text += f"_{task}"
    step = values.get("slurm.job_step")
    if step is not None:
        text += f".{step}"
    return text


# ------------------------------------------------------------------ write-time capture


def _env_int(environ: Mapping[str, str], name: str) -> int | None:
    value = environ.get(name, "").strip()
    return int(value) if value.isdigit() else None


def read_time(now: datetime | None = None) -> str:
    """The time a record is read, as ISO 8601 in UTC, to the second."""
    moment = now or datetime.now(timezone.utc)
    return moment.astimezone(timezone.utc).replace(microsecond=0).isoformat()


def capture_env(
    environ: Mapping[str, str] | None = None, *, now: datetime | None = None
) -> dict[str, Any] | None:
    """The run record of a Slurm job, from its environment, or None outside a job.

    Only the job id, array id and task, partition, node count, start time and
    step id are read. No variable that names a user, account, folder, host or
    cluster is read.
    """
    env = os.environ if environ is None else environ
    job = env.get("SLURM_JOB_ID", "").strip()
    if not job:
        return None
    rec: dict[str, Any] = {"slurm.job_id": env.get("SLURM_ARRAY_JOB_ID", "").strip() or job}
    task = _env_int(env, "SLURM_ARRAY_TASK_ID")
    _put(rec, "slurm.array_task", task)
    _put(rec, "slurm.partition", env.get("SLURM_JOB_PARTITION", "").strip())
    _put(rec, "slurm.nodes", _env_int(env, "SLURM_JOB_NUM_NODES"))
    stamp = _env_int(env, "SLURM_JOB_START_TIME")
    if stamp:
        rec["slurm.start"] = datetime.fromtimestamp(stamp, tz=timezone.utc).isoformat()
    step = env.get("SLURM_STEP_ID", "").strip()
    _put(rec, "slurm.job_step", step)
    rec["slurm.state"] = "RUNNING"
    rec["slurm.source"] = "env"
    rec["slurm.read_at"] = read_time(now)
    return rec


# ------------------------------------------------------------------ run sets


def _record_group(node: str, values: Mapping[str, Any], spans: bool = False) -> list[Any]:
    from okasa.spec.execution import RunRecord, RunState

    job = str(values["slurm.job_id"])
    known = set(get_args(RunState))

    def make(**kw: Any) -> Any:
        base: dict[str, Any] = {
            "node": node,
            "cpus": values.get("slurm.cpus") or None,
            "exit_code": values.get("slurm.exit_code"),
        }
        base.update(kw)
        try:
            return RunRecord(**base)
        except ValueError:  # times with and without a zone
            base["end"] = base["elapsed"] = None
            return RunRecord(**base)

    states = values.get("slurm.states")
    start = values.get("slurm.start")
    if isinstance(states, dict) and spans and start and values.get("slurm.end"):
        # One record for the span of the array, first start to last end. No task is drawn.
        top = max(sorted(states), key=lambda k: int(states[k]))
        return [
            make(
                job_id=job,
                state=top if top in known else "UNKNOWN",
                start=start,
                end=values.get("slurm.end"),
                elapsed=values.get("slurm.elapsed_s"),
                max_rss=values.get("slurm.max_rss_bytes"),
                scope=None,
            ),
            *_retry_records(values, make, known, spans=True),
        ]
    if isinstance(states, dict):
        # One record per task, by state. The plan keeps no task times, so a task gets no start,
        # no end and no elapsed time. A time here would be made up. run_summary reads the state
        # to tell a task that ran from one that did not. A task that a retry ran again keeps its
        # first record and gets one more for each retry.
        again = task_states(values) if retries_of(values) else {}
        left = Counter({str(k): int(v) for k, v in states.items()})
        left.subtract(Counter(again[t] for t in _retried_ids(values) if t in again))
        out = []
        for state in sorted(left):
            for i in range(left[state]):
                out.append(
                    make(
                        job_id=f"{job}:{state}:{i}",
                        state=state if state in known else "UNKNOWN",
                    )
                )
        for tid in sorted(t for t in _retried_ids(values) if t in again):
            out.append(make(job_id=f"{job}_{tid}", task=tid, state=_known(again[tid], known)))
        return [*out, *_retry_records(values, make, known, spans=False)]
    task = values.get("slurm.array_task")
    task_id = task if isinstance(task, int) and not isinstance(task, bool) else None
    state = values.get("slurm.state", "UNKNOWN")
    rss = values.get("slurm.max_rss_bytes")
    return [
        make(
            job_id=f"{job}_{task_id}" if task_id is not None else job,
            task=task_id,
            state=state if state in known else "UNKNOWN",
            start=start,
            end=values.get("slurm.end"),
            elapsed=values.get("slurm.elapsed_s"),
            max_rss=rss,
            scope=None if rss is None else ("step" if "slurm.job_step" in values else "job"),
        )
    ]


def _known(state: str, known: set[str]) -> Any:
    return state if state in known else "UNKNOWN"


def _retried_ids(values: Mapping[str, Any]) -> set[int]:
    return {t for record in retries_of(values) for t in retry_ids(record)}


def _retry_records(
    values: Mapping[str, Any], make: Callable[..., Any], known: set[str], *, spans: bool
) -> list[Any]:
    """The run records of the retries of a step. They keep the task ids that they ran again."""
    out: list[Any] = []
    for record in retries_of(values):
        job = str(record.get("slurm.job_id", "?"))
        ids = retry_ids(record)
        one = len(ids) == 1
        times: dict[str, Any] = {}
        if spans:
            times = {
                "submit": record.get("slurm.submit"),
                "start": record.get("slurm.start"),
                "end": record.get("slurm.end"),
                "elapsed": record.get("slurm.elapsed_s"),
                "max_rss": record.get("slurm.max_rss_bytes"),
            }
        if spans:
            states = record.get("slurm.states")
            state = (
                max(sorted(states), key=lambda k: int(states[k]))
                if isinstance(states, dict) and states
                else str(record.get("slurm.state") or "UNKNOWN")
            )
            out.append(
                make(
                    job_id=job,
                    state=_known(state, known),
                    task=ids[0] if one else None,
                    exit_code=record.get("slurm.exit_code"),
                    **times,
                )
            )
            continue
        per_task = task_states(record)
        for task in ids:
            state = per_task.get(task) or str(record.get("slurm.state") or "UNKNOWN")
            out.append(
                make(
                    job_id=f"{job}_{task}",
                    task=task,
                    state=_known(state, known),
                    exit_code=record.get("slurm.exit_code"),
                    **times,
                )
            )
    return out


def runs_from_plan(plan: PlanDocument, *, spans: bool = False) -> RunSet | None:
    """The Slurm records of the steps of a plan as a run set, or None without records.

    The record of the run belongs to no step, so it is not turned into a run
    record. An array record becomes one run record per task state count. They
    carry no times, so ``run_summary`` reads ``6 of 8 completed`` and does not
    invent a median. ``host`` is never set. With ``spans`` an array that has a start and an
    end becomes one record from first start to last end, for ``timeline``.
    """
    from okasa.spec.execution import RunSet

    records: list[Any] = []
    seen: set[str] = set()
    for step in plan.steps:
        values = plan.annotations.steps.get(step.id)
        if not values or "slurm.job_id" not in values:
            continue
        for record in _record_group(step.id, values, spans):
            if record.job_id in seen:
                record = record.model_copy(update={"job_id": f"{record.job_id}@{step.id}"})
            seen.add(record.job_id)
            records.append(record)
    if not records:
        return None
    steps = [plan.annotations.steps[s.id] for s in plan.steps if s.id in plan.annotations.steps]
    sources = sorted({str(v["slurm.source"]) for v in steps if "slurm.source" in v})
    return RunSet(
        id="plan-annotations",
        title="Slurm records of the plan",
        synthetic=any(v.get("slurm.synthetic") is True for v in steps),
        source=", ".join(sources) or "plan annotations",
        records=records,
    )
