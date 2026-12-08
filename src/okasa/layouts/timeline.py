"""Run timeline: a Gantt chart of run records. One block per job, arrays packed into lanes.

Bar length and pending lines are run time on a linear axis. This is the one
place in the library where a length encodes a measured quantity. State is drawn
by shape and fill. Memory and counts are printed in a side column and never drawn
to scale. Dependencies are drawn in a gutter at the left of the plot, so no
connector runs backwards in time.
"""

from __future__ import annotations

import re
import statistics
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from okasa.layouts import Layout, register
from okasa.provenance.retries import final_states, retries_of
from okasa.scene.execparts import dependency_unmet
from okasa.scene.parts import (
    DEPENDENCIES,
    SIZE,
    badge,
    dependency_edge,
    footer,
    paragraph,
    title_block,
)
from okasa.scene.primitives import Canvas, Scene
from okasa.scene.text import text_width, wrap
from okasa.scene.timeaxis import format_duration, nice_step, nice_ticks, tick_label
from okasa.semantics.model import NodeView, SemanticModel
from okasa.spec.execution import RunRecord
from okasa.themes import Theme

MARGIN = 32.0
NATURAL_WIDTH = 1380.0
TASK_LANE_LIMIT = 60
MIN_BAR_WIDTH = 2.0
WAIT_LIMIT = 40  # an array block draws pending lines only up to this many records
LIMIT_CAP = 4.5  # width of the solid end bar of a timeout bar
RING_GAP = 6.0  # the release ring ends this far before the first bar
SHORT_BAR = 10.0  # a bar shorter than this carries its mark above it
TICK = 7.0  # side of the tile that holds the mark of a short bar
TICK_ROOM = 9.0  # free height between two lanes when a short bar needs its mark above
#: State families whose bars carry a mark.
_MARKED = ("fail", "oom", "limit", "stopped", "open")
BLOCK_GAP = 12.0
ANCHOR = 16.0  # where connectors meet a row, below its top
LANE_STEP = 14.0  # distance between the connectors of the dependency gutter
GUTTER_PAD = 18.0  # between the nearest connector and the plot
LABEL_GAP = 14.0  # between a dependency word and its connector
WHY_MARK = "\ue000"  # starts a line of the side column that is printed quiet
_RELEASING = frozenset({"afterok", "afterany", "afternotok"})

_FAIL = frozenset({"FAILED", "NODE_FAIL", "BOOT_FAIL", "OUT_OF_MEMORY"})
_LIMIT = frozenset({"TIMEOUT", "DEADLINE"})
_STOPPED = frozenset({"CANCELLED", "PREEMPTED"})
_OPEN = frozenset({"RUNNING", "SUSPENDED"})
_FAMILIES = ("ok", "fail", "oom", "limit", "stopped", "open", "unsure")
_FAMILY_NOTE = {
    "ok": "",
    "fail": "",
    "oom": "",
    "limit": " (hit a limit)",
    "stopped": "",
    "open": " (open end)",
    "unsure": " (outline)",
}


# ------------------------------------------------------------------ data


def _family(state: str) -> str:
    if state == "COMPLETED":
        return "ok"
    if state in _FAIL:
        return "fail"
    if state in _LIMIT:
        return "limit"
    if state in _STOPPED:
        return "stopped"
    if state in _OPEN:
        return "open"
    return "unsure"


def _kind(state: str) -> str:
    """The family of a state, with out of memory apart: it has its own mark and key entry."""
    return "oom" if state == "OUT_OF_MEMORY" else _family(state)


def _word(state: str) -> str:
    return state.lower().replace("_", " ")


def _epoch(value: datetime) -> float:
    """Seconds since the epoch. A time without a zone is read as UTC, only to compare."""
    return (value if value.tzinfo else value.replace(tzinfo=timezone.utc)).timestamp()


@dataclass
class _Run:
    """One record with its times in seconds since the start of the axis."""

    rec: RunRecord
    index: int
    submit: float | None
    start: float | None
    end: float | None
    open_end: bool = False
    lane: int = 0


@dataclass
class _Job:
    """The records of one operation."""

    node: NodeView
    name: str
    runs: list[_Run]
    array: bool
    lanes: int = 0
    note_pack: bool = False  # lanes by task were asked for and not possible
    started: list[_Run] = field(default_factory=list)
    idle: list[_Run] = field(default_factory=list)  # never started
    deps: list[tuple[str, str, str]] = field(default_factory=list)  # source id, name, type
    why: str = ""  # why it never started, when the records say
    span_states: dict[str, int] = field(default_factory=dict)  # plan record of an array: one bar
    span_final: dict[str, int] = field(default_factory=dict)  # the same after the retries
    retry_count: int = 0

    @property
    def span_tasks(self) -> int:
        return sum(self.span_states.values())

    @property
    def count(self) -> int:
        return len(self.runs)


def _origin(model: SemanticModel) -> tuple[float, datetime | None, float]:
    """Return the epoch of the axis start, its datetime and the span in seconds."""
    runs = model.runs
    stamps: list[tuple[float, datetime]] = []
    last = 0.0
    nodes = {n.id for n in model.nodes}
    for rec in runs.records if runs else ():
        if rec.node not in nodes:
            continue
        for value in (rec.submit, rec.start, rec.end):
            if value is not None:
                stamps.append((_epoch(value), value))
        if rec.start is not None and rec.end is None and rec.elapsed is not None:
            last = max(last, _epoch(rec.start) + rec.elapsed)
    if not stamps:
        return 0.0, None, 60.0
    first = min(stamps, key=lambda s: s[0])
    top = max(max(s[0] for s in stamps), last)
    return first[0], first[1], max(top - first[0], 60.0)


def _collect(model: SemanticModel, t0: float, span: float) -> list[_Job]:
    jobs: list[_Job] = []
    for node in model.nodes:
        records = model.runs_of(node.id)
        if not records:
            continue
        runs: list[_Run] = []
        for i, rec in enumerate(records):
            sub = None if rec.submit is None else _epoch(rec.submit) - t0
            start = None if rec.start is None else _epoch(rec.start) - t0
            end = None if rec.end is None else _epoch(rec.end) - t0
            open_end = False
            if start is not None and end is None:
                if rec.elapsed is not None:
                    end = start + rec.elapsed
                else:
                    end, open_end = span, True
            if _family(rec.state) == "open" and start is not None:
                open_end = True
            runs.append(_Run(rec, i, sub, start, end, open_end))
        spec = node.exec
        name = spec.job if spec is not None and spec.job else node.label
        array = (spec is not None and spec.array is not None) or len(runs) > 1
        job = _Job(node, name, runs, array)
        job.started = [r for r in runs if r.start is not None]
        job.idle = [r for r in runs if r.start is None]
        job.deps = _incoming(model, node.id)
        job.span_states = _span_states(model, node.id, runs)
        if job.span_states:
            job.array = True
            values = model.plan.annotations.steps.get(node.id, {}) if model.plan else {}
            if retries_of(values):
                job.span_final = dict(final_states(values))
                job.retry_count = len(retries_of(values))
        jobs.append(job)
    ordered = _ordered(model, jobs)
    _explain(ordered)
    return ordered


def _span_states(model: SemanticModel, node: str, runs: list[_Run]) -> dict[str, int]:
    """Task states of an array whose plan record is one bar. Empty for any other job."""
    plan, rs = model.plan, model.runs
    if plan is None or rs is None or rs.id != "plan-annotations":
        return {}
    values = plan.annotations.steps.get(node, {})
    if len(runs) != 1 + len(retries_of(values)):
        return {}
    states = values.get("slurm.states")
    if not isinstance(states, dict) or runs[0].rec.task is not None:
        return {}
    return {str(k): int(v) for k, v in states.items()}


def _incoming(model: SemanticModel, node_id: str) -> list[tuple[str, str, str]]:
    """The dependency edges that end at a node: source id, source job name and type."""
    names = {}
    for n in model.nodes:
        spec = n.exec
        names[n.id] = spec.job if spec is not None and spec.job else n.label
    return [
        (e.source, names.get(e.source, e.source), e.dependency)
        for e in model.edges
        if e.target == node_id and e.dependency is not None
    ]


def _ordered(model: SemanticModel, jobs: list[_Job]) -> list[_Job]:
    """Order jobs by model order, so that every job comes after the jobs it waits for.

    Dependency edges are control edges, and the model order follows data edges only.
    A job that a placed job unlocks comes next, a job with nothing after it first.
    """
    by_id = {j.node.id: j for j in jobs}
    waits: dict[str, set[str]] = {i: set() for i in by_id}
    below: dict[str, set[str]] = {i: set() for i in by_id}
    for e in model.edges:
        if e.dependency is not None and e.source in by_id and e.target in by_id:
            waits[e.target].add(e.source)
            below[e.source].add(e.target)

    def weight(i: str) -> int:
        seen: set[str] = set()
        stack = [i]
        while stack:
            for child in below[stack.pop()]:
                if child not in seen:
                    seen.add(child)
                    stack.append(child)
        return len(seen)

    pending = [j.node.id for j in jobs]
    placed: list[str] = []
    last: str | None = None
    while pending:
        ready = [i for i in pending if waits[i] <= set(placed)]
        if not ready:  # a cycle of dependencies: keep the rest in model order
            ready = pending[:1]
        unlocked = [i for i in ready if last is not None and last in waits[i]]
        pool = unlocked or ready[:1]
        pick = min(pool, key=lambda i: (weight(i), pending.index(i)))
        placed.append(pick)
        pending.remove(pick)
        last = pick
    return [by_id[i] for i in placed]


def _pack(runs: list[_Run]) -> int:
    """Greedy interval scheduling. Return the number of lanes."""
    ordered = sorted(
        runs, key=lambda r: (r.start or 0.0, -1 if r.rec.task is None else r.rec.task, r.index)
    )
    ends: list[float] = []
    for run in ordered:
        start = run.start or 0.0
        end = run.end if run.end is not None else start
        for lane, last in enumerate(ends):
            if last <= start:
                ends[lane] = end
                run.lane = lane
                break
        else:
            run.lane = len(ends)
            ends.append(end)
    return len(ends)


def _by_task(runs: list[_Run]) -> int:
    tasks = sorted({r.rec.task for r in runs if r.rec.task is not None})
    rank = {t: i for i, t in enumerate(tasks)}
    for run in runs:
        run.lane = rank[run.rec.task] if run.rec.task is not None else 0
    return len(tasks)


def _assign_lanes(job: _Job, mode: str) -> None:
    if not job.array:
        for run in job.started:
            run.lane = 0
        job.lanes = 1 if job.started else 0
        return
    tasks = {r.rec.task for r in job.started}
    if mode == "task":
        if None not in tasks and 0 < len(tasks) <= TASK_LANE_LIMIT:
            job.lanes = _by_task(job.started)
            return
        job.note_pack = True
    job.lanes = _pack(job.started)


# ------------------------------------------------------------------ text of the side column


def _gib(size: int) -> str:
    gib = size / 2**30
    if gib >= 9.95:  # whole units from 10
        return f"{gib:.0f} GiB"
    return f"{gib:.1f} GiB" if gib >= 0.05 else f"{size / 2**20:.0f} MiB"


def _elapsed(run: _Run) -> float | None:
    if run.rec.elapsed is not None:
        return run.rec.elapsed
    if run.start is not None and run.end is not None:
        return run.end - run.start
    return None


def _state_counts(job: _Job) -> list[str]:
    counts: dict[str, int] = dict(job.span_states)
    if job.span_states:
        if set(counts) == {"COMPLETED"}:
            return []
        ordered = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
        return [f"{n} {_word(state)}" for state, n in ordered]
    for run in job.runs:
        counts[run.rec.state] = counts.get(run.rec.state, 0) + 1
    if set(counts) == {"COMPLETED"}:
        return []
    ordered = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    return [f"{n} {_word(state)}" for state, n in ordered]


def _memory_line(job: _Job) -> str:
    sized = [r for r in job.runs if r.rec.max_rss is not None]
    if not sized:
        return "max RSS not recorded"
    top = max(sized, key=lambda r: (r.rec.max_rss or 0, -r.index))
    text = f"max RSS {_gib(top.rec.max_rss or 0)}"
    spec = job.node.exec
    resources = spec.resources if spec is not None else None
    if resources is not None and resources.mem is not None:
        text += f" of {resources.mem} asked"
    elif resources is not None and resources.mem_per_cpu is not None:
        text += f" of {resources.mem_per_cpu} per CPU asked"
    scope = top.rec.scope if top.rec.scope is not None else "scope not stated"
    partial = f", {len(sized)} of {job.count} recorded" if len(sized) < job.count else ""
    return f"{text} ({scope}{partial})"


def _pending_line(job: _Job, waits: list[float]) -> str:
    """Words for the time before the start: what the job waited for, if the records say."""
    spec = job.node.exec
    array = spec.array if spec is not None else None
    if job.array:
        text = f"pending, median {format_duration(statistics.median(waits))}"
    else:
        text = f"pending {format_duration(waits[0])}"
    if array is not None and array.throttle:
        return f"{text} (throttle %{array.throttle})"
    if job.deps:
        return f"{text} (waits for {', '.join(name for _, name, _ in job.deps)})"
    return f"{text} (queue)"


def _side_lines(job: _Job, full: bool) -> list[str]:
    if job.span_tasks:
        return _span_lines(job, full)
    n = job.count
    tasks = f"{n} {'tasks' if job.array and _tasked(job) else 'runs'}" if job.array else "1 job"
    lines = [tasks]
    lines.extend([", ".join(_state_counts(job))] if _state_counts(job) else [])
    if not full:
        return lines
    times = [t for t in (_elapsed(r) for r in job.started) if t is not None]
    if times and job.array:
        lines.append(
            f"run time median {format_duration(statistics.median(times))}, "
            f"longest {format_duration(max(times))}"
        )
    elif times:
        lines.append(f"run time {format_duration(times[0])}")
    elif not job.started:
        lines.append(f"{WHY_MARK}{job.why}" if job.why else "did not start")
    else:
        lines.append("run time not recorded")
    waits = [
        r.start - r.submit for r in job.started if r.start is not None and r.submit is not None
    ]
    if waits:
        lines.append(_pending_line(job, waits))
    elif job.started:
        lines.append("pending time not recorded")
    lines.append(_memory_line(job))
    return lines


def _after_retries(job: _Job) -> list[str]:
    """``12 of 12 completed after 1 retry``, or the counts of the final states with the tail."""
    tail = f" after {job.retry_count} {'retry' if job.retry_count == 1 else 'retries'}"
    final = job.span_final
    if len(final) == 1:
        state = next(iter(final))
        return [f"{final[state]} of {job.span_tasks} {_word(state)}{tail}"]
    ordered = sorted(final.items(), key=lambda kv: (-kv[1], kv[0]))
    return [", ".join(f"{n} {_word(s)}" for s, n in ordered) + tail]


def _span_lines(job: _Job, full: bool) -> list[str]:
    lines = [f"{job.span_tasks} tasks"]
    counts = _state_counts(job)
    if job.retry_count:  # how the first run ended, then how the retries left it
        after = _after_retries(job)[0]
        lines.append(f"{', '.join(counts)}, then {after}" if counts else after)
    else:
        lines.extend([", ".join(counts)] if counts else [])
    if not full:
        return lines
    run = job.started[0] if job.started else None
    time = _elapsed(run) if run is not None else None
    lines.append(f"span {format_duration(time)}" if time is not None else "span not recorded")
    for retry in job.runs[1:]:
        took = _elapsed(retry)
        if took is not None:
            lines.append(f"retry {format_duration(took)}")
    lines.append(_memory_line(job))
    return lines


def _tasked(job: _Job) -> bool:
    spec = job.node.exec
    return (spec is not None and spec.array is not None) or any(
        r.rec.task is not None for r in job.runs
    )


def _met(kind: str, source: _Job) -> bool | None:
    """Tell whether the records satisfy a dependency, or ``None`` when the type is not judged."""
    states = [r.rec.state for r in source.runs]
    if kind == "afterok":
        return all(s == "COMPLETED" for s in states)
    if kind == "afternotok":
        return any(_family(s) in ("fail", "limit") for s in states)
    if kind == "afterany":
        return all(r.end is not None for r in source.runs)
    return None


def _explain(jobs: list[_Job]) -> None:
    """Say why a job never started, from the first dependency that was not met."""
    by_id = {j.node.id: j for j in jobs}
    for job in jobs:
        if job.started or not job.idle:
            continue
        for source_id, _, kind in job.deps:
            source = by_id.get(source_id)
            if source is not None and _met(kind, source) is False:
                why = (
                    f"{source.name} never ran"
                    if not source.started
                    else dependency_unmet(kind, source.array)
                )
                job.why = f"{_word(job.idle[0].rec.state)}, never started: {why}"
                break


# ------------------------------------------------------------------ geometry


@dataclass
class _Geo:
    x0: float
    x1: float
    span: float
    total: float
    narrow: bool
    label_w: float
    side_x: float
    side_w: float

    def x(self, t: float) -> float:
        return self.x0 + t / self.span * (self.x1 - self.x0)

    def lane_x(self, lane: int) -> float:
        """Horizontal place of a connector in the dependency gutter. Lane 0 is nearest the plot."""
        return self.x0 - GUTTER_PAD - LANE_STEP * lane


@dataclass
class _Block:
    job: _Job
    labels: list[tuple[str, dict[str, Any]]]
    lines: list[str]
    body: float
    height: float
    offset: float  # distance from the block top to the first lane
    pitch: float
    bar_h: float
    top: float = 0.0
    widened: bool = False

    @property
    def anchor(self) -> float:
        """Height where dependency connectors meet the row: the line of its name."""
        return self.top + ANCHOR

    @property
    def room(self) -> float:
        """Free height between two lanes, where the mark of a short bar sits."""
        return min(TICK_ROOM, self.pitch - self.bar_h)


@dataclass
class _Conn:
    source: int
    target: int
    kind: str
    source_id: str
    target_id: str
    lane: int = 0


def _label_lines(job: _Job, full: bool, width: float) -> list[tuple[str, dict[str, Any]]]:
    out: list[tuple[str, dict[str, Any]]] = []
    big: dict[str, Any] = {"size": SIZE["label"], "weight": 600, "step": 16.0}
    small: dict[str, Any] = {"size": SIZE["small"], "weight": 400, "step": 14.0}
    mono: dict[str, Any] = {"size": SIZE["small"], "weight": 400, "step": 14.0, "family": "mono"}
    for line in wrap(job.name, width, SIZE["label"], "sans", 600):
        out.append((line, big))
    if not full:
        return out
    if job.node.label != job.name:
        out.extend((ln, {**small, "muted": True}) for ln in wrap(job.node.label, width, 11.0))
    spec = job.node.exec
    if job.array and spec is not None and spec.array is not None:
        out.extend((ln, mono) for ln in wrap(f"array {spec.array.text}", width, 11.0, "mono"))
    if job.span_tasks:
        out.extend(
            (ln, {**small, "muted": True}) for ln in wrap(f"{job.span_tasks} tasks", width, 11.0)
        )
    elif job.array:
        n = len(job.started)
        sentence = f"{job.count} tasks in {job.lanes} lanes" if n else f"{job.count} tasks"
        out.extend((ln, {**small, "muted": True}) for ln in wrap(sentence, width, 11.0))
    return out


# ------------------------------------------------------------------ drawing of bars


def _hatch(x: float, y: float, w: float, h: float, step: float = 5.0, mirror: bool = False) -> str:
    """Diagonal strokes inside a box, clipped to it. One path. ``mirror`` leans them back."""
    parts: list[str] = []
    start = x - h
    count = int((w + h) // step) + 1
    for k in range(min(count, 400)):
        s = start + k * step
        xa, ya = max(s, x), y + h - (max(s, x) - s)
        xb = min(s + h, x + w)
        yb = y + h - (xb - s)
        if xb > xa:
            if mirror:
                xa, xb = 2 * x + w - xa, 2 * x + w - xb
            parts.append(f"M{xa:.2f},{ya:.2f} L{xb:.2f},{yb:.2f}")
    return " ".join(parts)


def _tick(canvas: Canvas, family: str, cx: float, y: float, room: float, theme: Theme) -> None:
    """Draw the mark of a bar that is too short to hold it, above the bar, in the lane gap."""
    c, s = theme.colors, theme.status
    top, bottom = y - room, y - 0.5
    if family in ("fail", "oom"):
        # a small tile in the fail colour that holds the same mark as a long bar: a cross
        # for failed, a square for out of memory. The two differ without colour.
        side = max(3.0, min(TICK, room - 1.0))
        half = side / 2
        ty = y - 1.0 - side
        canvas.rect(cx - half, ty, side, side, fill=s.fail, rx=1)
        if family == "fail":
            k = max(1.0, half - 1.7)
            cy = ty + half
            d = (
                f"M{cx - k:.2f},{cy - k:.2f} L{cx + k:.2f},{cy + k:.2f} "
                f"M{cx - k:.2f},{cy + k:.2f} L{cx + k:.2f},{cy - k:.2f}"
            )
            canvas.path(d, stroke=c.canvas, sw=1.3, cap="butt")
        else:
            inner = max(1.4, side - 4.0)
            canvas.rect(cx - inner / 2, ty + (side - inner) / 2, inner, inner, fill=c.canvas)
    elif family == "limit":
        canvas.line(cx, top, cx, bottom, stroke=c.ink, sw=2, cap="butt")
    elif family == "stopped":
        canvas.polygon([(cx - 3, top), (cx + 3, top), (cx, bottom)], stroke=c.ink, sw=1.1)
    elif family == "open":
        canvas.line(cx, top, cx, bottom, stroke=c.ink, sw=1.4, dash="1.5 1.5", cap="butt")


def _paint(
    canvas: Canvas,
    family: str,
    x: float,
    y: float,
    w: float,
    h: float,
    theme: Theme,
    room: float = 0.0,
) -> str:
    """Draw one bar in the style of its state family. Return the name of its mark.

    The mark stays inside the box of the bar. A bar shorter than ``SHORT_BAR`` px
    carries its mark as a small tick above it, in the gap of ``room`` px between lanes.
    """
    c, s = theme.colors, theme.status
    short = w < SHORT_BAR
    tick = short and room >= 3.0
    if family == "ok":
        canvas.rect(x, y, w, h, fill=s.ok, rx=1)
        return "none"
    if family == "fail":
        canvas.rect(x, y, w, h, fill=s.fail, rx=1)
        if tick:
            _tick(canvas, family, x + w / 2, y, room, theme)
        elif not short:
            k = max(1.8, min(h / 2 - 1.8, 3.5))
            cx, cy = x + w - k - 2.5, y + h / 2
            d = (
                f"M{cx - k:.2f},{cy - k:.2f} L{cx + k:.2f},{cy + k:.2f} "
                f"M{cx - k:.2f},{cy + k:.2f} L{cx + k:.2f},{cy - k:.2f}"
            )
            canvas.path(d, stroke=c.canvas, sw=1.6, cap="butt")
        return "cross"
    if family == "oom":  # the fail colour with a small filled square: a memory block
        canvas.rect(x, y, w, h, fill=s.fail, rx=1)
        if tick:
            _tick(canvas, family, x + w / 2, y, room, theme)
        elif not short:
            side = max(3.0, min(h - 4.0, 6.0))
            canvas.rect(x + w - side - 2.0, y + (h - side) / 2, side, side, fill=c.canvas)
        return "square"
    if family == "limit":
        # an outlined body with hatching that leans the other way from a cancelled bar, and a
        # solid end bar. Without colour it is still not a filled bar.
        canvas.rect(x, y, w, h, fill=s.warn, fill_opacity=0.3, stroke=c.ink, sw=1.2, rx=1)
        if tick:
            _tick(canvas, family, x + w / 2, y, room, theme)
        elif not short:
            cap = min(LIMIT_CAP, w / 2)
            canvas.path(_hatch(x, y, w - cap, h, 4.0, True), stroke=c.ink, sw=0.9, cap="butt")
            canvas.rect(x + w - cap, y, cap, h, fill=c.ink)
        return "hatch-cap"
    if family == "stopped":
        canvas.rect(x, y, w, h, stroke=c.ink, sw=1.2, rx=1)
        canvas.path(_hatch(x, y, w, h), stroke=c.ink, sw=1, cap="butt")
        if tick:
            _tick(canvas, family, x + w / 2, y, room, theme)
        return "hatch"
    if family == "open":
        canvas.rect(x, y, w, h, fill=s.ok, fill_opacity=0.35, rx=1)
        canvas.path(
            f"M{x + w:.2f},{y:.2f} L{x:.2f},{y:.2f} L{x:.2f},{y + h:.2f} L{x + w:.2f},{y + h:.2f}",
            stroke=c.ink,
            sw=1.2,
            cap="butt",
        )
        canvas.line(x + w - 1, y, x + w - 1, y + h, stroke=c.ink, sw=1.6, dash="2 2", cap="butt")
        return "open"
    canvas.rect(x, y, w, h, stroke=s.unknown, sw=1.3, dash="3 2", rx=1)
    return "outline"


def _diamond(canvas: Canvas, cx: float, cy: float, r: float, theme: Theme) -> None:
    canvas.polygon(
        [(cx, cy - r), (cx + r, cy), (cx, cy + r), (cx - r, cy)],
        fill=theme.colors.card,
        stroke=theme.colors.ink,
        sw=1.4,
    )


def _ring(canvas: Canvas, cx: float, cy: float, theme: Theme) -> None:
    """The release mark: an open ring on the lane, where the job it waits for ended."""
    canvas.circle(cx, cy, 3.4, fill=theme.colors.card, stroke=theme.colors.ink, sw=1.4)


# ------------------------------------------------------------------ the layout


def _when(origin: datetime | None) -> str:
    if origin is None:
        return "no times recorded"
    text = origin.strftime("%Y-%m-%d %H:%M:%S" if origin.second else "%Y-%m-%d %H:%M")
    offset = origin.utcoffset()
    if offset is not None:
        minutes = int(offset.total_seconds() // 60)
        if minutes == 0:
            text += " UTC"
        else:
            sign = "+" if minutes > 0 else "-"
            text += f" {sign}{abs(minutes) // 60:02d}:{abs(minutes) % 60:02d}"
    return f"starts {text}"


def _has_short_mark(job: _Job, geo: _Geo) -> bool:
    """True when a run of the job is too short to hold the mark of its state."""
    for run in job.runs:
        if run.start is None or _kind(run.rec.state) not in _MARKED:
            continue
        end = run.end if run.end is not None else run.start
        if geo.x(end) - geo.x(run.start) < SHORT_BAR:
            return True
    return False


def _pitch(job: _Job, lanes: int) -> tuple[float, float]:
    """Return the distance between lanes and the bar height."""
    if not job.array or job.span_tasks:
        return 18.0, 14.0
    if lanes > 120:
        return 7.0, 6.0
    return 14.0, 9.0


def _assign_connector_lanes(conns: list[_Conn]) -> None:
    """Give each connector a lane of the gutter, so that the words find the gutter free.

    The word of a connector sits left of its line, at its arrow head. So a connector that
    leaves the row where another one arrives lies nearer the plot, and a short connector
    lies left of a long one that covers its rows. Connectors that never share a row may
    share a lane. Lane 0 is nearest the plot.
    """
    right_of: dict[int, list[int]] = {k: [] for k in range(len(conns))}
    for i, x in enumerate(conns):
        for j, y in enumerate(conns):
            if i == j or x.target < y.source or y.target < x.source:
                continue
            # y leaves the row where x arrives: y lies nearer the plot. Or x is the shorter one
            # of two that share rows: it lies left of y
            leaves = y.source == x.target
            shorter = x.source != y.target and (x.target - x.source, -x.source) < (
                y.target - y.source,
                -y.source,
            )
            if leaves or shorter:
                right_of[i].append(j)
    for _ in range(len(conns) + 1):
        changed = False
        for k, conn in enumerate(conns):
            lane = 1 + max((conns[j].lane for j in right_of[k]), default=-1)
            if lane != conn.lane:
                conn.lane, changed = lane, True
        if not changed:
            break


def _under_width(geo: _Geo) -> float:
    """Width of the text under a block at a narrow width. It starts at the plot."""
    return geo.total - MARGIN - 10 - geo.x0


def _word_width(kind: str) -> float:
    return text_width(kind, SIZE["small"], "mono")


def _gutter(conns: list[_Conn]) -> float:
    """Width of the dependency gutter: the words of the connectors and their lanes."""
    if not conns:
        return 0.0
    return max(LANE_STEP * c.lane + LABEL_GAP + _word_width(c.kind) + 4.0 for c in conns)


def _release_time(job: _Job) -> float | None:
    """The latest end among the records of a job, or ``None`` when one of them did not end."""
    if not job.runs or any(r.end is None or r.open_end for r in job.runs):
        return None
    return max(r.end for r in job.runs if r.end is not None)


@register("timeline")
class Timeline(Layout):
    """Run timeline: a Gantt chart of run records. Reads when each job ran and how it ended.

    Options
    -------
    lanes
        ``"pack"`` (default) packs the tasks of an array into running slots.
        ``"task"`` draws one lane per task, up to 60 tasks.
    sidebar
        Print tasks, states, run time, pending time and memory beside each job.
    legend
        Draw the key under the chart.
    """

    supports = {"flow"}
    needs = {"exec", "runs"}
    options = {"lanes": "pack", "sidebar": True, "legend": True}

    def __init__(self, **options: Any) -> None:
        super().__init__(**options)
        self._ticked: set[str] = set()
        if self.opt["lanes"] not in ("pack", "task"):
            raise ValueError(
                f"layout 'timeline': option 'lanes' must be 'pack' or 'task', "
                f"not {self.opt['lanes']!r}"
            )
        for name in ("sidebar", "legend"):
            if not isinstance(self.opt[name], bool):
                raise ValueError(f"layout 'timeline': option {name!r} must be true or false")

    # -------------------------------------------------------------- build

    def build(self, model: SemanticModel, *, detail: str, theme: Theme) -> Scene:
        full = detail == "full"
        c = theme.colors
        self._ticked = set()  # families whose short bars carry their mark above
        scene = Scene(theme=theme, title=model.title)
        scene.meta["layout"] = "timeline"
        runs = model.runs
        if runs is None:
            raise ValueError("layout 'timeline' needs run records. Use flow.bind_runs(...)")
        t0, origin, span = _origin(model)
        jobs = _collect(model, t0, span)
        for job in jobs:
            _assign_lanes(job, str(self.opt["lanes"]))
        conns = self._plan(model, jobs)
        geo = self._geometry(span, conns)
        inner = geo.total - 2 * MARGIN

        y = title_block(scene, model, theme, x=MARGIN, y=40, width=inner, detail=detail)
        y = self._header(scene, model, theme, origin, y, inner)
        if not jobs:
            scene.text(
                MARGIN,
                y + 14,
                "No run records match an operation of this flow.",
                size=SIZE["label"],
                fill=c.ink,
            )
            y = self._finish(scene, model, theme, detail, jobs, [], False, 0, y + 40, inner)
            scene.width, scene.height = geo.total, y + 14
            scene.desc = f"Run timeline of {model.title}: no run records match an operation."
            return scene

        max_ticks = max(3, int((geo.x1 - geo.x0) // 80))
        step = nice_step(span, max_ticks)
        ticks = nice_ticks(span, max_ticks)
        y = self._axis(scene, theme, geo, ticks, step, y + 6)
        blocks = self._measure(jobs, geo, full)
        for block in blocks:
            block.top = y
            y += block.height + BLOCK_GAP
        releases = _releases(jobs, conns)
        for k, block in enumerate(blocks):
            self._draw_block(scene, block, geo, theme, ticks, full, releases.get(k, []))
        self._draw_connectors(scene, blocks, conns, geo, theme)
        y = blocks[-1].top + blocks[-1].height + 22
        widened = any(b.widened for b in blocks)
        n_ticks = sum(len(v) for v in releases.values())
        y = self._finish(scene, model, theme, detail, jobs, conns, widened, n_ticks, y, inner)
        scene.width, scene.height = geo.total, y + 14
        n_runs = sum(j.count for j in jobs)
        scene.desc = (
            f"Run timeline of {model.title}: {n_runs} run records of {len(jobs)} jobs "
            f"on a time axis of {format_duration(span)}"
            + (", synthetic" if runs.synthetic else "")
            + ". Bar length is run time. Bar shape and fill show the state."
        )
        return scene

    def _geometry(self, span: float, conns: list[_Conn]) -> _Geo:
        total = self.width or NATURAL_WIDTH
        narrow = total < 1000
        label_w = 128.0 if narrow else 190.0
        x0 = MARGIN + label_w + _gutter(conns) + 18
        if self.opt["sidebar"] and not narrow:
            side_w = 250.0
            x1 = total - MARGIN - 10 - side_w - 28
        else:
            side_w = 0.0
            x1 = total - MARGIN - 18
        return _Geo(x0, x1, span, total, narrow, label_w, x1 + 28, side_w)

    # -------------------------------------------------------------- header and axis

    def _header(
        self,
        scene: Scene,
        model: SemanticModel,
        theme: Theme,
        origin: datetime | None,
        y: float,
        inner: float,
    ) -> float:
        c = theme.colors
        runs = model.runs
        assert runs is not None
        source = f" · source: {runs.source}" if runs.source else ""
        text = (
            f"Run timeline · synthetic run records{source}"
            if runs.synthetic
            else f"Run timeline{source}"
        )
        g = scene.group(role="header")
        x = MARGIN
        if runs.synthetic:
            x += badge(g, MARGIN, y, "SYNTHETIC", fill=c.ink, ink=c.canvas) + 12
        end = paragraph(g, x, y, text, MARGIN + inner - x, size=SIZE["label"], fill=c.ink)
        end = paragraph(g, MARGIN, end + 2, _when(origin), inner, size=SIZE["small"], fill=c.muted)
        return end + 6

    def _axis(
        self, scene: Scene, theme: Theme, geo: _Geo, ticks: list[float], step: float, y: float
    ) -> float:
        c = theme.colors
        g = scene.group(role="axis", title="Elapsed time")
        g.text(MARGIN + 10, y + 12, "Elapsed time", size=SIZE["small"], fill=c.muted, weight=600)
        for t in ticks:
            x = geo.x(t)
            label = tick_label(t, step)
            g.text(x, y + 12, label, size=SIZE["small"], fill=c.muted, anchor="middle")
            g.line(x, y + 18, x, y + 24, stroke=c.muted, sw=1, cap="butt")
        g.line(geo.x0, y + 24, geo.x1, y + 24, stroke=c.muted, sw=1, cap="butt")
        return y + 32

    # -------------------------------------------------------------- planning

    def _plan(self, model: SemanticModel, jobs: list[_Job]) -> list[_Conn]:
        """List the dependency connectors and give each one a lane of the gutter.

        Connectors whose rows touch or overlap never share a lane. Lane 0 is nearest the plot.
        """
        index = {job.node.id: i for i, job in enumerate(jobs)}
        conns: list[_Conn] = []
        for edge in model.edges:
            if edge.dependency is None or edge.source not in index or edge.target not in index:
                continue
            i, j = index[edge.source], index[edge.target]
            if i < j:
                conns.append(_Conn(i, j, edge.dependency, edge.source, edge.target))
        _assign_connector_lanes(conns)
        return conns

    def _measure(self, jobs: list[_Job], geo: _Geo, full: bool) -> list[_Block]:
        blocks: list[_Block] = []
        side_on = bool(self.opt["sidebar"])
        for job in jobs:
            lanes = job.lanes + (1 if job.idle and job.array else 0)
            if not job.array:
                lanes = 1
            pitch, bar_h = _pitch(job, lanes)
            if pitch - bar_h >= 3.0 and _has_short_mark(job, geo):
                pitch = bar_h + TICK_ROOM  # room for the mark tile above a short bar
            content = lanes * pitch - (pitch - bar_h) + 14
            labels = _label_lines(job, full, geo.label_w - 18)
            left_h = sum(float(opts["step"]) for _, opts in labels) + 14
            lines = _side_lines(job, full) if side_on else []
            body = max(content, left_h)
            under = 0.0
            if lines and not geo.narrow:
                rows = sum(len(wrap(ln, geo.side_w, SIZE["small"])) for ln in lines)
                body = max(body, rows * 14.0 + 14)
            elif lines:
                joined = " · ".join(ln.removeprefix(WHY_MARK) for ln in lines)
                rows = len(wrap(joined, _under_width(geo), SIZE["small"]))
                under = rows * 14.0 + 8
            offset = 7.0 if job.array else (body - content) / 2 + 7
            blocks.append(_Block(job, labels, lines, body, body + under, offset, pitch, bar_h))
        return blocks

    # -------------------------------------------------------------- one block

    def _draw_block(
        self,
        scene: Scene,
        block: _Block,
        geo: _Geo,
        theme: Theme,
        ticks: list[float],
        full: bool,
        releases: list[tuple[float, _Conn]],
    ) -> None:
        c = theme.colors
        job = block.job
        top = block.top
        g = scene.group(node=job.node.id, role="node", title=job.node.label)
        g.rect(MARGIN, top, geo.total - 2 * MARGIN, block.height, fill=c.card, stroke=c.hair, rx=3)
        grid = " ".join(
            f"M{geo.x(t):.2f},{top + 1:.2f} L{geo.x(t):.2f},{top + block.height - 1:.2f}"
            for t in ticks
        )
        g.path(grid, stroke=c.grid, sw=0.8, cap="butt")
        self._left_text(g, block, theme)

        waits: list[str] = []
        draw_waits = full and job.count <= WAIT_LIMIT
        for run in job.started:
            self._bar(g, block, run, geo, theme, waits if draw_waits else None)
        if waits:
            g.path(" ".join(waits), stroke=c.muted, sw=0.9, cap="butt")
        self._releases(g, block, geo, theme, releases)
        self._idle(g, block, geo, theme)
        if block.lines:
            self._side_text(g, block, geo, theme)

    def _left_text(self, g: Canvas, block: _Block, theme: Theme) -> None:
        c = theme.colors
        y = block.top + 8
        for text, opts in block.labels:
            size = float(opts["size"])
            y += size
            g.text(
                MARGIN + 10,
                y - 1,
                text,
                size=size,
                fill=c.muted if opts.get("muted") else c.ink,
                family=str(opts.get("family", "sans")),
                weight=int(opts["weight"]),
            )
            y += float(opts["step"]) - size

    def _bar(
        self,
        g: Canvas,
        block: _Block,
        run: _Run,
        geo: _Geo,
        theme: Theme,
        waits: list[str] | None,
    ) -> None:
        assert run.start is not None
        end = run.end if run.end is not None else run.start
        x = geo.x(run.start)
        w = geo.x(end) - x
        if w < MIN_BAR_WIDTH:
            w = MIN_BAR_WIDTH
            block.widened = True
        y = block.top + block.offset + run.lane * block.pitch
        h = block.bar_h
        rec = run.rec
        duration = _elapsed(run)
        title = f"{rec.job_id} · {_word(rec.state)}"
        if duration is not None:
            title += f" · {format_duration(duration)}"
        group = g.group(
            role="run", title=title, data={"job": rec.job_id, "state": rec.state, "mark": ""}
        )
        kind = _kind(rec.state)
        if (
            block.job.span_tasks and run.index == 0
        ):  # one outlined bar for an array: its tasks are not drawn
            group.rect(x, y, w, h, fill=theme.colors.card, stroke=theme.colors.ink, sw=1, rx=1)
            group.data["mark"] = "span"
            self._span_label(group, block.job, x, y, w, h, geo, theme)
            return
        group.data["mark"] = _paint(group, kind, x, y, w, h, theme, block.room)
        if block.job.span_tasks and run.index > 0:  # a retry of an array: say what it ran
            self._retry_label(group, run, x, y, w, h, geo, theme)
        if w < SHORT_BAR and block.room >= 3.0 and kind in _MARKED:
            self._ticked.add(kind)
        if (
            waits is not None
            and run.submit is not None
            and geo.x(run.start) - geo.x(run.submit) >= 1
        ):
            mid = y + h / 2
            waits.append(f"M{geo.x(run.submit):.2f},{mid:.2f} L{x:.2f},{mid:.2f}")

    @staticmethod
    def _retry_label(
        g: Canvas, run: _Run, x: float, y: float, w: float, h: float, geo: _Geo, theme: Theme
    ) -> None:
        """``retry · task 7`` beside the bar of a retry, left of it when there is room."""
        task = run.rec.task
        text = f"retry · task {task}" if task is not None else "retry"
        size = SIZE["small"]
        tw = text_width(text, size)
        base = y + h / 2 + size * 0.35
        if x - 6 - tw >= geo.x0:
            g.text(x - 6, base, text, size=size, fill=theme.colors.ink, anchor="end")
        else:
            g.text(x + w + 6, base, text, size=size, fill=theme.colors.ink)

    @staticmethod
    def _span_label(
        g: Canvas, job: _Job, x: float, y: float, w: float, h: float, geo: _Geo, theme: Theme
    ) -> None:
        text = f"span · {job.span_tasks} tasks"
        size = SIZE["small"]
        tw = text_width(text, size)
        base = y + h / 2 + size * 0.35
        if tw + 12 <= w:  # inside the bar
            g.text(x + 6, base, text, size=size, fill=theme.colors.ink)
        elif x + w + 6 + tw <= geo.x1 + 24:
            g.text(x + w + 6, base, text, size=size, fill=theme.colors.ink)
        else:
            g.text(x - 6, base, text, size=size, fill=theme.colors.ink, anchor="end")

    def _releases(
        self,
        g: Canvas,
        block: _Block,
        geo: _Geo,
        theme: Theme,
        releases: list[tuple[float, _Conn]],
    ) -> None:
        """Mark, on the first lane that started, when each job it waits for ended."""
        job = block.job
        if not job.started or not releases:
            return
        first = min(job.started, key=lambda r: (r.start or 0.0, r.lane, r.index))
        assert first.start is not None
        cy = block.top + block.offset + first.lane * block.pitch + block.bar_h / 2
        used: list[float] = []
        for t, conn in releases:
            # just before the first bar, so the ring never covers it. Earlier if the end is earlier
            x = min(geo.x(t), geo.x(first.start) - RING_GAP)
            while any(abs(x - u) < 8.0 for u in used):
                x -= 8.0
            used.append(x)
            group = g.group(
                role="release",
                title=f"{conn.source_id} ended, released {conn.target_id} ({conn.kind})",
                data={"source": conn.source_id, "target": conn.target_id, "dependency": conn.kind},
            )
            if geo.x(first.start) - x >= 1.5:
                group.line(x, cy, geo.x(first.start), cy, stroke=theme.colors.muted, sw=1.0)
            _ring(group, x, cy, theme)

    def _idle(self, g: Canvas, block: _Block, geo: _Geo, theme: Theme) -> None:
        job = block.job
        if not job.idle:
            return
        row = job.lanes if job.array else 0
        cy = block.top + block.offset + row * block.pitch + block.bar_h / 2
        for run in job.idle:
            x = geo.x(run.submit if run.submit is not None else 0.0)
            group = g.group(
                role="run",
                title=f"{run.rec.job_id} · {_word(run.rec.state)}, never started",
                data={"job": run.rec.job_id, "state": run.rec.state, "mark": "never-started"},
            )
            _diamond(group, x, cy, 6.0, theme)

    def _side_text(self, g: Canvas, block: _Block, geo: _Geo, theme: Theme) -> None:
        c = theme.colors
        if geo.narrow:
            text = " · ".join(ln.removeprefix(WHY_MARK) for ln in block.lines)
            width = _under_width(geo)
            paragraph(
                g,
                geo.x0,
                block.top + block.body + 4 + SIZE["small"],
                text,
                width,
                size=SIZE["small"],
                fill=c.ink,
                line_height=14 / SIZE["small"],
            )
            return
        y = block.top + 8 + SIZE["small"]
        for k, line in enumerate(block.lines):
            quiet = line.startswith(WHY_MARK)
            y = paragraph(
                g,
                geo.side_x,
                y,
                line.removeprefix(WHY_MARK),
                geo.side_w,
                size=SIZE["small"],
                fill=c.muted if quiet else c.ink,
                weight=600 if k == 0 else 400,
                line_height=14 / SIZE["small"],
            )

    # -------------------------------------------------------------- connectors

    def _draw_connectors(
        self, scene: Scene, blocks: list[_Block], conns: list[_Conn], geo: _Geo, theme: Theme
    ) -> None:
        """Draw each dependency in the gutter at the left of the plot, like a wiring diagram."""
        c = theme.colors
        size = SIZE["small"]
        spans = [
            (geo.lane_x(cn.lane), blocks[cn.source].anchor, blocks[cn.target].anchor)
            for cn in conns
        ]
        taken: list[tuple[float, float, float, float]] = []
        extents = [(b.top, b.top + b.height) for b in blocks]
        for k, conn in enumerate(conns):
            x, top, bottom = spans[k]
            g = scene.group(
                role="edge",
                data={"source": conn.source_id, "target": conn.target_id, "dependency": conn.kind},
            )
            g.title = f"{conn.source_id} to {conn.target_id} ({conn.kind})"
            dependency_edge(g, [(x, top), (x, bottom)], theme, conn.kind, label=False)
            w = _word_width(conn.kind)
            others = [s for m, s in enumerate(spans) if m != k]
            tb = blocks[conn.target]
            cy = _word_height(
                x, w, top, bottom, (tb.top, tb.top + tb.height), extents, others, taken
            )
            taken.append((x - LABEL_GAP - w, cy - 8, x - LABEL_GAP, cy + 8))
            g.text(
                x - LABEL_GAP,
                cy + size * 0.36,
                conn.kind,
                size=size,
                fill=c.muted,
                family="mono",
                anchor="end",
            )

    # -------------------------------------------------------------- key and footer

    def _finish(
        self,
        scene: Scene,
        model: SemanticModel,
        theme: Theme,
        detail: str,
        jobs: list[_Job],
        conns: list[_Conn],
        widened: bool,
        n_ticks: int,
        y: float,
        inner: float,
    ) -> float:
        if self.opt["legend"]:
            y = self._key(scene, theme, detail == "full", jobs, conns, widened, n_ticks, y, inner)
        # The timeline prints no sizes and no "?", so the footer must not promise one.
        # Minimal detail drops the notes, so full detail adds them back as extra lines.
        notes = tuple(model.spec.notes) if detail == "full" else ()
        return footer(
            scene,
            model,
            theme,
            x=MARGIN,
            y=y + 6,
            width=inner,
            detail="minimal",
            extra=[
                *notes,
                "Bars are run time and pending lines are waiting time, both on the time axis. "
                "Nothing else is drawn to scale.",
            ],
        )

    def _key(
        self,
        scene: Scene,
        theme: Theme,
        full: bool,
        jobs: list[_Job],
        conns: list[_Conn],
        widened: bool,
        n_ticks: int,
        y: float,
        inner: float,
    ) -> float:
        c = theme.colors
        size = SIZE["small"]
        g = scene.group(role="legend")
        g.line(MARGIN, y, MARGIN + inner, y, stroke=c.hair, sw=1)
        y += 20
        states = {
            r.rec.state
            for j in jobs
            for r in j.runs
            if r.start is not None and (not j.span_tasks or r.index > 0)
        }
        items: list[tuple[str, str, str]] = []
        for family in _FAMILIES:
            words = sorted(_word(s) for s in states if _kind(s) == family)
            if words:
                items.append(("bar", family, ", ".join(words) + _FAMILY_NOTE[family]))
        for n, family in enumerate(f for f in _MARKED if f in self._ticked):
            names = ", ".join(sorted(_word(s) for s in states if _kind(s) == family))
            lead = "short bars carry their mark above: " if n == 0 else "short bar: "
            items.append(("tick", family, lead + names))
        if any(j.span_tasks for j in jobs):
            items.append(("span", "", "array: first start to last end, tasks not drawn"))
        if any(j.idle for j in jobs):
            items.append(("diamond", "", "never started, drawn at its submit time"))
        if full and any(
            j.count <= WAIT_LIMIT and any(r.submit is not None for r in j.started) for j in jobs
        ):
            items.append(("wait", "", "pending: from submission to start"))
        if n_ticks:
            items.append(("release", "", "release: the job it waits for ended"))
        for kind in sorted({cn.kind for cn in conns}, key=_dep_order):
            items.append(("dep", kind, kind))
        g.text(MARGIN, y, "Key", size=size, fill=c.muted, weight=700)
        x = MARGIN + text_width("Key", size, "sans", 700) + 14
        start = x
        for what, arg, text in items:
            sample = {
                "bar": 30.0,
                "tick": 16.0,
                "diamond": 16.0,
                "span": 30.0,
                "wait": 24.0,
                "release": 24.0,
                "dep": 40.0,
            }[what]
            w = sample + 6 + text_width(text, size, "mono" if what == "dep" else "sans") + 18
            if x > start and x + w > MARGIN + inner:
                x, y = start, y + 18
            mid = y - 4
            if what == "bar":
                _paint(g, arg, x, mid - 4.5, 20.0, 9.0, theme)
            elif what == "tick":
                _paint(g, arg, x + 5, mid - 1.0, 6.0, 6.0, theme, TICK_ROOM)
            elif what == "span":
                g.rect(x, mid - 4.5, 20.0, 9.0, fill=c.card, stroke=c.ink, sw=1, rx=1)
            elif what == "diamond":
                _diamond(g, x + 8, mid, 6.0, theme)
            elif what == "wait":
                g.line(x, mid, x + sample, mid, stroke=c.muted, sw=0.9, cap="butt")
            elif what == "release":
                g.line(x, mid, x + sample - 6, mid, stroke=c.muted, sw=1.0, cap="butt")
                _ring(g, x + sample - 6, mid, theme)
            else:
                dependency_edge(g, [(x, mid), (x + sample, mid)], theme, arg, label=False)
            g.text(
                x + sample + 6,
                y,
                text,
                size=size,
                fill=c.muted,
                family="mono" if what == "dep" else "sans",
            )
            x += w
        y += 20
        notes: list[str] = []
        if any(j.array for j in jobs):
            notes.append("A lane is a display row, not a compute node.")
        request = _slurm_unit_note(jobs) if full and self.opt["sidebar"] else None
        if request:
            notes.append(request)
        packed = [j.name for j in jobs if j.note_pack]
        if packed:
            notes.append(
                f"Lanes by task need {TASK_LANE_LIMIT} tasks or fewer. Packed instead: "
                f"{', '.join(packed)}."
            )
        if widened:
            notes.append(
                f"Bars shorter than {MIN_BAR_WIDTH:g} px are drawn {MIN_BAR_WIDTH:g} px wide."
            )
        for note in notes:
            y = paragraph(g, MARGIN, y, note, inner, size=size, fill=c.muted)
        return y + 2


def _slurm_unit_note(jobs: list[_Job]) -> str | None:
    """Say how Slurm reads the first memory request that the side column prints."""
    for job in sorted(jobs, key=lambda j: -j.count):  # the array first: its request is the main one
        spec = job.node.exec
        res = spec.resources if spec is not None else None
        for request in (res.mem, res.mem_per_cpu) if res is not None else ():
            match = re.fullmatch(r"(\d+(?:\.\d+)?)([KMGT])", request or "")
            if match:
                return f"Slurm reads {request} as {match.group(1)} {match.group(2)}iB."
    return None


def _releases(jobs: list[_Job], conns: list[_Conn]) -> dict[int, list[tuple[float, _Conn]]]:
    """For each target row, when the jobs it waits for ended, for types that wait for an end."""
    out: dict[int, list[tuple[float, _Conn]]] = {}
    for conn in conns:
        if conn.kind not in _RELEASING:
            continue
        t = _release_time(jobs[conn.source])
        if t is not None and jobs[conn.target].started:
            out.setdefault(conn.target, []).append((t, conn))
    return out


def _word_height(
    x: float,
    w: float,
    top: float,
    bottom: float,
    target: tuple[float, float],
    extents: list[tuple[float, float]],
    others: list[tuple[float, float, float]],
    taken: list[tuple[float, float, float, float]],
) -> float:
    """Pick the height of a connector word: inside a row, level with the arrow head if possible.

    The word keeps clear of other connector lines and of other words. It starts at the
    arrow head, inside the target row, and moves up along the connector if it must.
    """
    left, right = x - LABEL_GAP - w, x - LABEL_GAP

    def free(cy: float) -> bool:
        inside = any(lo + 2 <= cy - 8 and cy + 8 <= hi - 2 for lo, hi in extents)
        busy = any(
            ox + 2 >= left and ox - 2 <= right and a < cy + 8 and b > cy - 8 for ox, a, b in others
        )
        crowded = any(
            lf < right and r > left and t < cy + 8 and bt > cy - 8 for lf, t, r, bt in taken
        )
        return inside and not busy and not crowded

    row = [target[0] + 10.0 + 2.0 * k for k in range(int((target[1] - target[0]) / 2))]
    row = [cy for cy in row if cy <= target[1] - 10.0]
    for cy in sorted(row, key=lambda c: abs(c - bottom)):
        if free(cy):
            return cy
    cy = bottom - 8.0  # nothing free in the target row: walk up the connector
    while cy - 8 >= top + 2:
        if free(cy):
            return cy
        cy -= 2.0
    return bottom


def _dep_order(kind: str) -> int:
    return DEPENDENCIES.index(kind) if kind in DEPENDENCIES else len(DEPENDENCIES)
