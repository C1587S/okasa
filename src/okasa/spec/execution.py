"""The execution namespace: how a step runs, where data lives, what a run did.

These models are optional additions to a flow. They describe execution. They
never start a job and never talk to a scheduler. A flow without them is
unchanged.

- :class:`ExecSpec` sits on an operation or an external node (``exec:``).
- :class:`StorageSpec` sits on a data node (``storage:``).
- A ``control`` edge may carry a ``dependency`` such as ``afterok``.
- :class:`RunSet` is a separate document with what a run reported, for timelines.

Names follow Slurm, because it is the first engine. Other engines map onto the
same fields.
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

__all__ = [
    "ArraySpec",
    "ContainerSpec",
    "Dependency",
    "Engine",
    "ExecSpec",
    "Resources",
    "RunRecord",
    "RunSet",
    "RunState",
    "StorageSpec",
    "Tier",
]

Engine = Literal["slurm", "local", "container"]

#: Scheduler condition on a control edge. Names are those of ``sbatch --dependency``.
#: ``singleton`` is not here. It names no other job, so it is a field of :class:`ExecSpec`.
Dependency = Literal["after", "afterok", "afterany", "afternotok", "aftercorr"]

#: Where data lives. ``scratch`` is fast and not kept. ``archive`` is slow and kept.
Tier = Literal["scratch", "project", "home", "archive"]

#: State of a job or task, as ``sacct`` reports it.
RunState = Literal[
    "PENDING",
    "RUNNING",
    "COMPLETED",
    "FAILED",
    "TIMEOUT",
    "CANCELLED",
    "OUT_OF_MEMORY",
    "NODE_FAIL",
    "PREEMPTED",
    "BOOT_FAIL",
    "DEADLINE",
    "SUSPENDED",
    "REQUEUED",
    "RESIZING",
    "REVOKED",
    "UNKNOWN",
]

Count = Annotated[int, Field(ge=1)]

_ARRAY_PART = re.compile(r"^(\d+)(?:-(\d+)(?::(\d+))?)?$")
_MEMORY = re.compile(r"^\d+(?:\.\d+)?[KMGT]?$")
_TIME = re.compile(r"^(?:\d+-)?\d+(?::\d{1,2}){0,2}$")
_RUN_VERSION = "0.1"
_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")
_TASK_SUFFIX = re.compile(r"_(\d+)$")


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


def array_size(spec: str) -> int:
    """Return the number of tasks of a Slurm array range such as ``0-999`` or ``1,3,5-9:2``."""
    total = 0
    for part in spec.split(","):
        match = _ARRAY_PART.match(part.strip())
        if not match:
            raise ValueError(f"{spec!r} is not an array range like '0-999', '1,3,5' or '0-15:4'")
        first = int(match.group(1))
        last = int(match.group(2)) if match.group(2) is not None else first
        step = int(match.group(3)) if match.group(3) is not None else 1
        if last < first or step < 1:
            raise ValueError(f"array range {spec!r}: {part!r} runs backwards or has step 0")
        total += (last - first) // step + 1
    return total


class ArraySpec(_Model):
    """A job array: many tasks from one submission.

    Attributes
    ----------
    range
        Task ids in Slurm syntax, for example ``0-999``, ``1,3,5`` or ``0-15:4``.
        ``None`` means the range is not known.
    throttle
        Largest number of tasks that run at the same time (the ``%50`` in
        ``--array=0-999%50``). ``None`` means no limit is stated.
    over
        Dimension that the array runs over, one task per label, for example ``storm``.
    """

    range: str | None = None
    throttle: Count | None = None
    over: str | None = None

    @field_validator("range")
    @classmethod
    def _valid_range(cls, value: str | None) -> str | None:
        if value is not None:
            array_size(value)
        return value

    @property
    def size(self) -> int | None:
        """Number of tasks. ``None`` when the range is unknown."""
        return array_size(self.range) if self.range is not None else None

    @property
    def text(self) -> str:
        """The array as ``sbatch`` writes it, for example ``0-999%50``. Unknown prints ``?``."""
        base = self.range if self.range is not None else "?"
        return f"{base}%{self.throttle}" if self.throttle else base


class Resources(_Model):
    """What one job, or one task of an array, asks the scheduler for.

    Field names are the ``sbatch`` options with ``-`` written as ``_``. Every
    field is optional. ``None`` means not stated, never zero.

    Attributes
    ----------
    mem, mem_per_cpu
        Memory with a unit suffix, for example ``16G``. Without a suffix the unit is
        MiB, as for ``sbatch --mem``.
    time
        Wall time limit, for example ``02:00:00`` or ``1-12:00:00``.
    gres
        Generic resources, for example ``gpu:1``.
    """

    nodes: Count | None = None
    ntasks: Count | None = None
    cpus_per_task: Count | None = None
    mem: str | None = None
    mem_per_cpu: str | None = None
    gres: str | None = None
    time: str | None = None
    partition: str | None = None
    account: str | None = None
    qos: str | None = None

    @field_validator("mem", "mem_per_cpu")
    @classmethod
    def _valid_memory(cls, value: str | None) -> str | None:
        if value is not None and not _MEMORY.match(value):
            raise ValueError(f"memory {value!r} is not like '16G', '4000M' or '4000'")
        return value

    @field_validator("time")
    @classmethod
    def _valid_time(cls, value: str | None) -> str | None:
        if value is not None and not _TIME.match(value):
            raise ValueError(f"time {value!r} is not like '02:00:00', '30' or '1-12:00:00'")
        return value

    @model_validator(mode="after")
    def _one_memory(self) -> Resources:
        if self.mem is not None and self.mem_per_cpu is not None:
            raise ValueError("resources: give mem or mem_per_cpu, not both")
        return self


class ContainerSpec(_Model):
    """The container image a step runs in.

    Attributes
    ----------
    runtime
        Program that runs the image, for example ``apptainer``. ``None`` means not stated.
    image
        Image name or file, for example ``solver.sif``.
    binds
        Host paths made visible inside the container. Each entry is
        ``src[:dest[:opts]]``, for example ``/scratch/run:/work:rw``.
    """

    runtime: Literal["apptainer", "singularity", "docker", "podman", "other"] | None = None
    image: str
    binds: list[str] = Field(default_factory=list)


class ExecSpec(_Model):
    """How an operation runs. It describes. It never runs anything.

    Attributes
    ----------
    engine
        ``slurm`` for a batch job, ``local`` for a process on the submitting
        machine, ``container`` for a container started without a scheduler.
        ``None`` means not stated. Arrays and ``singleton`` then are allowed.
    job
        Job name (``--job-name``).
    array
        Set when the step is a job array.
    resources
        Request per job, or per task of an array.
    container
        Image that the step runs in.
    workdir
        Storage tier of the working directory.
    command
        The command line, as text. It is shown, never executed.
    retries
        How often a failed task is submitted again. ``None`` means not stated.
    checkpoint
        True when the step writes restart files and can resume.
    singleton
        True when the job waits for every earlier job with the same name and
        user (``--dependency=singleton``). It is a property of the job, not an
        edge, because it names no other job.
    """

    engine: Engine | None = None
    job: str | None = None
    array: ArraySpec | None = None
    resources: Resources | None = None
    container: ContainerSpec | None = None
    workdir: Tier | None = None
    command: str | None = None
    retries: Annotated[int, Field(ge=0)] | None = None
    checkpoint: bool | None = None
    singleton: bool = False
    note: str | None = None

    @model_validator(mode="after")
    def _engine_fits(self) -> ExecSpec:
        schedulable = self.engine in ("slurm", None)
        if not schedulable and self.array is not None:
            raise ValueError(f"exec: engine {self.engine!r} has no job arrays. Use engine 'slurm'")
        if not schedulable and self.singleton:
            raise ValueError(f"exec: engine {self.engine!r} has no singleton jobs. Use 'slurm'")
        if self.engine == "container" and self.container is None:
            raise ValueError("exec: engine 'container' needs a container entry with an image")
        return self


class StorageSpec(_Model):
    """Where a data node lives.

    Attributes
    ----------
    tier
        ``scratch``, ``project``, ``home`` or ``archive``.
    path
        Location, as text. It is shown, never opened.
    system
        File system or service name, for example ``lustre``.
    retention
        What happens to the data over time, for example ``purged after 30 days``.
    external
        Set by a plan when the path lies outside the config folder.
    """

    tier: Tier
    path: str | None = None
    system: str | None = None
    retention: str | None = None
    external: bool | None = None


class RunRecord(_Model):
    """What the scheduler reported for one job or one array task.

    Field meanings follow ``sacct``.

    Attributes
    ----------
    node
        Id of the operation in the flow that this record belongs to.
    job_id
        Job id as the scheduler prints it, for example ``4012345_17``.
    task
        Array task id. ``None`` for a job that is not an array.
    start, end
        Start and end of the run. ``None`` when the job did not start or did not end.
    elapsed
        Run time in seconds. Derived from ``start`` and ``end`` when not given.
    max_rss
        Largest resident memory in bytes. ``None`` when not measured.
    scope
        What ``max_rss`` was measured on. ``step`` is one job step, such as the
        batch step. Slurm reports ``MaxRSS`` per step, not per job. ``job`` is the
        whole job. ``None`` means the scope is not known.
    """

    node: str
    job_id: str
    task: Annotated[int, Field(ge=0)] | None = None
    state: RunState = "UNKNOWN"
    submit: datetime | None = None
    start: datetime | None = None
    end: datetime | None = None
    elapsed: Annotated[float, Field(ge=0)] | None = None
    max_rss: Annotated[int, Field(ge=0)] | None = None
    scope: Literal["step", "job"] | None = None
    cpus: Count | None = None
    host: str | None = None
    exit_code: str | None = None

    @model_validator(mode="after")
    def _times_ok(self) -> RunRecord:
        times = {"submit": self.submit, "start": self.start, "end": self.end}
        aware = {name: t.tzinfo is not None for name, t in times.items() if t is not None}
        if len(set(aware.values())) > 1:
            naive = [n for n, a in aware.items() if not a]
            raise ValueError(
                f"run {self.job_id!r}: {', '.join(naive)} has no time zone while another time has "
                f"one. Give every time a zone, for example '+00:00', or none"
            )
        if self.start is not None and self.end is not None:
            if self.end < self.start:
                raise ValueError(f"run {self.job_id!r}: end is before start")
            if self.elapsed is None:
                self.elapsed = (self.end - self.start).total_seconds()
        return self


class RunSet(_Model):
    """Run records of one flow. A separate document from the flow spec.

    Attributes
    ----------
    flow
        Id of the flow the records belong to. ``None`` skips the check.
    schema_version
        Version of the run set format. The major version must match.
    synthetic
        True when the records are made up. It must be stated. Figures print it.
    source
        Where the records come from, for example ``sacct`` or a generator script.
    """

    schema_version: str = _RUN_VERSION
    kind: Literal["runs"] = "runs"
    id: str
    title: str | None = None
    flow: str | None = None
    synthetic: bool
    source: str | None = None
    records: list[RunRecord] = Field(default_factory=list)

    @field_validator("id")
    @classmethod
    def _valid_id(cls, value: str) -> str:
        if not _ID.match(value):
            raise ValueError(
                f"run set id {value!r} is not a valid id. Use letters, digits, '_', '-' and '.'"
            )
        return value

    @field_validator("schema_version")
    @classmethod
    def _known_version(cls, value: str) -> str:
        try:
            major, minor = (int(part) for part in value.split(".")[:2])
        except ValueError:
            raise ValueError(f"schema_version {value!r} is not a version like '0.1'") from None
        ours_major, ours_minor = (int(part) for part in _RUN_VERSION.split("."))
        if major != ours_major or minor > ours_minor:
            raise ValueError(
                f"schema_version {value!r} is not supported. This build reads run sets of "
                f"{_RUN_VERSION!r}. Upgrade okasa to read a newer run set"
            )
        return value

    @model_validator(mode="after")
    def _unique_tasks(self) -> RunSet:
        seen: set[str] = set()
        for record in self.records:
            if record.job_id in seen:
                raise ValueError(f"run set {self.id!r}: job {record.job_id!r} is listed twice")
            seen.add(record.job_id)
            suffix = _TASK_SUFFIX.search(record.job_id)
            if record.task is not None and suffix and int(suffix.group(1)) != record.task:
                raise ValueError(
                    f"run set {self.id!r}: job {record.job_id!r} has task {record.task}, "
                    f"but its id ends in _{suffix.group(1)}"
                )
        return self
