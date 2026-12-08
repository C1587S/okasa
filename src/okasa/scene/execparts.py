"""Shared drawing of execution facts: jobs, stores and the key that explains them.

Layouts that show how a flow runs (``hpc-plan``, ``hpc-swimlanes``,
``storage-map``) draw the same things: a job with its resources, an array, a
container, a data node with its storage tier. This module draws them once.

Each function draws into the canvas it is given. The caller creates the
``scene.group(node=..., role="node")``. ``measure_*`` and ``draw_*`` share one
code path, so the measured size always holds what is drawn. No size or mark
encodes a value: marks print their values as words.

Layout decisions (where a job sits, how edges run) stay in the layouts.
"""

from __future__ import annotations

import re
import statistics
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from okasa.provenance.retries import retries_of
from okasa.provenance.runtext import duration, implies_ran, memory
from okasa.scene.parts import (
    DEPENDENCIES,
    SIZE,
    dependency_edge,
    dim_chip,
    dim_chips,
    op_symbol,
    resource_marks,
    status_mark,
)
from okasa.scene.primitives import Box, Canvas, Group
from okasa.scene.shapes import draw_shape, folder_tab, frame_tag
from okasa.scene.text import ellipsize, text_width
from okasa.semantics.model import Dim, NodeView, SemanticModel
from okasa.spec.execution import ExecSpec, RunRecord, RunSet
from okasa.themes import Theme

__all__ = [
    "FAN",
    "JOB_WIDTH",
    "STORE_WIDTH",
    "TIERS",
    "TIME_NOTE",
    "RunTime",
    "body_box",
    "data_line",
    "dependency_meaning",
    "dependency_unmet",
    "draw_job",
    "draw_store",
    "drawn_times",
    "exec_key",
    "final_records",
    "has_fan",
    "measure_job",
    "measure_store",
    "run_summary",
    "run_time",
    "time_items",
    "wrap_tokens",
]

Point = tuple[float, float]

#: Height of the fan-out mark above an array and of the fan-in mark below it.
FAN = 16.0
#: Natural width of a job card, by detail.
JOB_WIDTH = {"full": 330.0, "minimal": 230.0}
#: Natural width of a store, by detail.
STORE_WIDTH = {"full": 240.0, "minimal": 190.0}
#: Storage tiers in the order that keys and lanes list them.
TIERS = ("scratch", "project", "home", "archive")

_PAD = 8.0
_SMALL = SIZE["small"]
_LABEL = SIZE["label"]
_MIN_JOB_W = 160.0
_STATUS = 16.0  # room kept at the right of a first row for a status mark
_SYM_R = 11.0

_STATE_WORDS = {"OUT_OF_MEMORY": "out of memory", "NODE_FAIL": "node failed"}

#: What a dependency word means, from the Slurm documentation (``sbatch --dependency``).
#: The first text is for an array source, the second for a plain job source.
_MEANING = {
    "afterok": ("all tasks must end with exit code 0", "after it ended with exit code 0"),
    "afterany": ("after every task ended", "after it ended"),
    "afternotok": ("if any task failed", "only if it failed"),
    "aftercorr": ("task n after task n", "task n after task n"),
    "after": ("after the first task started", "after it started"),
}


#: Why a job could not start: the rule of its dependency word, not met.
_UNMET = {
    "afterok": ("not every task ended with exit code 0", "it did not end with exit code 0"),
    "afterany": ("not every task ended", "it did not end"),
    "afternotok": ("the array did not fail", "it did not fail"),
    "aftercorr": ("its matching task did not end with exit code 0",) * 2,
    "after": ("its first task did not start", "it did not start"),
}


def dependency_unmet(word: str, array: bool) -> str:
    """Return why a job did not start when its dependency word was not met, or an empty text.

    ``array`` tells whether the job that the edge starts at is a job array. The
    text goes after ``never started:``, for example ``the array did not fail``.
    """
    pair = _UNMET.get(word)
    if pair is None:
        return ""
    return pair[0] if array else pair[1]


def dependency_meaning(word: str, array: bool) -> str:
    """Return what a dependency word means, as one short phrase.

    ``array`` tells whether the job that the edge starts at is a job array. The
    rule differs: ``afterok`` on an array needs every task to end with exit code 0.
    A word that Slurm does not define gives an empty text.
    """
    pair = _MEANING.get(word)
    if pair is None:
        return ""
    return pair[0] if array else pair[1]


def _lh(size: float) -> float:
    return size * 1.32


_STRONG = "/,="
_WEAK = "_"


def _split_token(token: str, width: float, size: float, family: str, weight: int) -> list[str]:
    """Split a token that is wider than a line, after ``/``, ``,`` or ``=``, then after ``_``."""
    parts: list[str] = []
    rest = token
    while text_width(rest, size, family, weight) > width and len(rest) > 1:
        fit = 1
        while fit < len(rest) and text_width(rest[: fit + 1], size, family, weight) <= width:
            fit += 1
        cut = fit
        for marks in (_STRONG, _WEAK):
            at = max(rest.rfind(m, 0, fit) for m in marks)
            if at >= 1:
                cut = at + 1
                break
        parts.append(rest[:cut])
        rest = rest[cut:]
    parts.append(rest)
    return parts


_UNITS = frozenset(
    {"s", "min", "h", "d", "cpu", "cpus", "tasks", "%", "G", "GiB", "MiB", "KiB", "GB", "MB", "B"}
)


def _bound_words(text: str) -> list[str]:
    """Split text at spaces, but keep a number with its unit and a ``/`` with both sides."""
    out: list[str] = []
    glue_next = False
    for word in text.split():
        numeric = out and re.fullmatch(r"[~<>≈]?[\d][\d.,:]*", out[-1].split(" ")[-1]) is not None
        if out and (glue_next or word == "/" or (numeric and word in _UNITS)):
            out[-1] += " " + word
        else:
            out.append(word)
        glue_next = word == "/"
    return out


def wrap_tokens(
    text: str,
    width: float,
    size: float,
    family: str = "sans",
    weight: int = 400,
    max_lines: int | None = None,
) -> list[str]:
    """Break text into lines that fit a width, never inside a word.

    Lines break at spaces. A token that is wider than a line breaks only after
    ``/``, ``,`` or ``=``, or after ``_`` when it has none of these. With
    ``max_lines`` the last line ends with an ellipsis when text is left over.
    """
    lines: list[str] = []
    current = ""
    for word in _bound_words(text):
        pieces = (
            [word]
            if text_width(word, size, family, weight) <= width
            else _split_token(word, width, size, family, weight)
        )
        for index, part in enumerate(pieces):
            glue = " " if current and index == 0 else ""
            if not current or text_width(current + glue + part, size, family, weight) <= width:
                current += glue + part
            else:
                lines.append(current)
                current = part
    if current:
        lines.append(current)
    if max_lines is not None and len(lines) > max_lines:
        kept = lines[:max_lines]
        kept[-1] = ellipsize(kept[-1].rstrip("…") + " …", width, size, family, weight)
        return kept
    return lines


def _para(
    canvas: Canvas,
    x: float,
    top: float,
    text: str,
    width: float,
    *,
    size: float = _SMALL,
    fill: str,
    family: str = "sans",
    weight: int = 400,
    italic: bool = False,
    max_lines: int | None = None,
) -> float:
    """Draw wrapped text from the top of its first line. Return the bottom."""
    lines = wrap_tokens(text, max(width, 30.0), size, family, weight, max_lines)
    for i, line in enumerate(lines):
        canvas.text(
            x,
            top + size * 0.95 + i * _lh(size),
            line,
            size=size,
            fill=fill,
            family=family,
            weight=weight,
            italic=italic,
        )
    return top + len(lines) * _lh(size)


def _job_name(node: NodeView) -> str:
    exec_ = node.exec
    return exec_.job if exec_ is not None and exec_.job else node.id


def _sym_half(symbol: str) -> float:
    size = 16.0 if len(symbol) <= 1 else 14.0
    return max(_SYM_R, text_width(symbol, size, "serif") / 2 + 6)


#: Footer line of a figure that draws a recorded time.
TIME_NOTE = (
    "requested: the walltime of the plan. recorded: elapsed from sacct, "
    "the longest task of an array."
)


@dataclass(frozen=True)
class RunTime:
    """What a job card prints of a record: the kind of time, the time, the peak memory."""

    word: str
    seconds: float | None
    rss: int | None


def run_time(node_id: str, runs: RunSet | None, plan: Any = None) -> RunTime | None:
    """The recorded time of a job, from the plan's annotations or from a run set, else ``None``.

    A job reads ``recorded``. An array reads ``longest task``, the longest elapsed time
    of one task, since the walltime limit applies per task. A job that did not start,
    or whose elapsed time is not recorded, has no recorded time. Nothing is guessed.
    """
    values = plan.annotations.steps.get(node_id) if plan is not None else None
    if values and "slurm.job_id" in values:
        rss = values.get("slurm.max_rss_bytes")
        if isinstance(values.get("slurm.states"), dict):
            both = [values, *retries_of(values)]
            longest = [v for r in both if (v := r.get("slurm.task_elapsed_max_s")) is not None]
            sizes = [v for r in both if (v := r.get("slurm.max_rss_bytes")) is not None]
            peak = max(sizes, default=rss)
            return RunTime("longest task", max(longest) if longest else None, peak)
        seconds = values.get("slurm.elapsed_s")
        state = str(values.get("slurm.state") or "")
        if seconds is None or not (
            implies_ran(state, values.get("slurm.exit_code")) or values.get("slurm.start")
        ):
            return None
        return RunTime("recorded", seconds, rss)
    records = [r for r in (runs.records if runs else ()) if r.node == node_id]
    ran = [r for r in records if r.elapsed is not None]
    if not ran:
        return None
    if len(records) > 1 or any(r.task is not None for r in records):
        return RunTime("longest task", max(r.elapsed for r in ran if r.elapsed is not None), None)
    return RunTime("recorded", ran[0].elapsed, None)


def limit_text(limit: str) -> str:
    """A Slurm time limit (``02:00:00``, ``30``, ``1-12:00:00``) as ``H:MM:SS``."""
    text = limit.strip()
    days, dash, rest = text.partition("-")
    if not dash:
        days, rest = "0", text
    parts = rest.split(":")
    try:
        nums = [int(p) for p in parts]
        d = int(days)
    except ValueError:
        return limit
    if dash:  # D-HH, D-HH:MM, D-HH:MM:SS
        h, m, sec = [*nums, 0, 0][:3]
    elif len(nums) == 1:  # minutes
        h, m, sec = 0, nums[0], 0
    elif len(nums) == 2:  # MM:SS
        h, m, sec = 0, nums[0], nums[1]
    else:
        h, m, sec = nums[:3]
    return duration(d * 86400 + h * 3600 + m * 60 + sec)


def time_items(
    note: RunTime | None, requested: str | None
) -> tuple[str | None, str | None, str | None]:
    """The time item, the ``of <requested>`` item and the max RSS item of a job card.

    Without a record the time reads ``requested 12:00:00`` and the others are ``None``.
    With none stated, nothing is printed.
    """
    requested = limit_text(requested) if requested else requested
    if note is None:
        return (f"requested {requested}" if requested else None), None, None
    time = f"{note.word} {duration(note.seconds)}"
    rss = None if note.rss is None else f"max RSS per task {memory(note.rss)}"
    return time, (f"of {requested}" if requested else None), rss


def drawn_times(model: SemanticModel) -> bool:
    """True when some job card of the model draws a recorded time."""
    return any(
        node.exec is not None and run_time(node.id, model.runs, model.plan) is not None
        for node in model.nodes
    )


def final_records(records: Sequence[RunRecord]) -> tuple[list[RunRecord], int]:
    """The records of a job with one record per task, and how many records were dropped.

    A task with several records ran again. The last one to start counts. Without start
    times the last one listed counts.
    """
    seen = Counter(r.task for r in records if r.task is not None)
    keep: dict[int, RunRecord] = {}
    for rec in records:
        if rec.task is None or seen[rec.task] == 1:
            continue
        old = keep.get(rec.task)
        newer = old is None or old.start is None or rec.start is None
        if newer or rec.start.timestamp() >= old.start.timestamp():  # type: ignore[union-attr]
            keep[rec.task] = rec
    finals = [r for r in records if r.task is None or seen[r.task] == 1 or keep[r.task] is r]
    return finals, len(records) - len(finals)


def run_summary(records: Sequence[RunRecord], synthetic: bool, times: bool = True) -> str | None:
    """Return the text of the run line of a job, or ``None`` without records.

    A single record reads as its state and elapsed time, for example
    ``completed in 12 min``. Records of one state read as ``200 of 200 completed``
    and the median elapsed time. Records of several states read as a count per
    state, for example ``194 completed, 3 failed, 2 timeout, 1 out of memory``.
    A state that no record started in says ``(did not start)``. Run sets that are
    synthetic start with ``synthetic run:``. ``times=False`` leaves out the elapsed
    time of a single record, for a card that draws the recorded time already.
    """
    if not records:
        return None
    records, again = final_records(records)

    def word(state: str) -> str:
        text = _STATE_WORDS.get(state, state.lower())
        idle = all(
            r.start is None and r.elapsed is None and not implies_ran(r.state, r.exit_code)
            for r in records
            if r.state == state
        )
        return f"{text} (did not start)" if idle else text

    if len(records) == 1 and records[0].task is None:
        rec = records[0]
        text = word(rec.state)
        if times and rec.elapsed is not None:
            text += f" in {duration(rec.elapsed)}"
    else:
        counts: dict[str, int] = {}
        for rec in records:
            counts[rec.state] = counts.get(rec.state, 0) + 1
        order = sorted(counts, key=lambda s: (-counts[s], s))
        if len(order) == 1:
            parts = [f"{counts[order[0]]} of {len(records)} {word(order[0])}"]
        else:
            parts = [f"{counts[s]} {word(s)}" for s in order]
        text = ", ".join(parts)
        if again:
            text += f" after {again} {'retry' if again == 1 else 'retries'}"
        spent = [r.elapsed for r in records if r.elapsed is not None]
        if spent:
            text += f", median {duration(statistics.median(spent))}"
    return f"synthetic run: {text}" if synthetic else text


_MAX_NOTES = 2
_ENDED_BADLY = frozenset(
    {"FAILED", "TIMEOUT", "OUT_OF_MEMORY", "NODE_FAIL", "BOOT_FAIL", "DEADLINE"}
)


def _run_status(
    records: Sequence[RunRecord], failure_only: bool = False
) -> tuple[str | None, str] | None:
    """Return the status mark and its word for a job that did not start or has failed records.

    A job that runs only on failure and never started had no work to do. It
    gets the words ``not needed`` and no mark.
    """
    if not records:
        return None
    records, _ = final_records(records)
    if all(
        r.start is None and r.elapsed is None and not implies_ran(r.state, r.exit_code)
        for r in records
    ):
        return (None, "not needed") if failure_only else ("warn", "did not start")
    bad = sum(1 for r in records if r.state in _ENDED_BADLY)
    if bad:
        return "fail", f"{bad} {'run' if bad == 1 else 'runs'} did not complete"
    return None


def has_fan(node: NodeView) -> bool:
    """True when the job is an array, so its box holds a fan-out and a fan-in mark."""
    exec_ = node.exec
    return exec_ is not None and exec_.array is not None


def _kind(node: NodeView) -> str:
    """Shape kind of a job: ``folder``, ``stack`` or ``pill`` (no execution stated)."""
    if node.exec is None:
        return "pill"
    return "stack" if has_fan(node) else "folder"


def body_box(node: NodeView, box: Box) -> Box:
    """Return the drawn card of a job inside its box, without the fan marks of an array."""
    if has_fan(node):
        return Box(box.x, box.y + FAN, box.w, box.h - 2 * FAN)
    return box


def _records(node: NodeView, runs: RunSet | None) -> list[RunRecord]:
    if runs is None:
        return []
    return [r for r in runs.records if r.node == node.id]


# jobs -------------------------------------------------------------------------------------


def _fan_text(array_size: int | None, throttle: int | None) -> str:
    size = "?" if array_size is None else f"{array_size:,}"
    text = f"{size} tasks"
    if throttle:
        text += f", {throttle} at a time"
    return text


def _frame_content(
    canvas: Canvas, exec_: ExecSpec, x: float, top: float, w: float, theme: Theme, tag_long: bool
) -> float:
    """Draw command, image (when the tag is short) and binds. Return the bottom."""
    c = theme.colors
    y = top
    if exec_.command:
        y = _para(canvas, x, y, exec_.command, w, fill=c.ink, family="mono", max_lines=6)
    if tag_long and exec_.container is not None:
        y = _para(canvas, x, y + 2, exec_.container.image, w, fill=c.muted, family="mono")
    if exec_.container is not None and "--bind" not in (exec_.command or ""):
        for bind in exec_.container.binds:
            y = _para(canvas, x, y + 2, f"bind {bind}", w, fill=c.muted, family="mono", max_lines=3)
    return y


def _container_tag(exec_: ExecSpec, width: float) -> tuple[str, bool]:
    container = exec_.container
    if container is None:
        return "", False
    parts = [p for p in (container.runtime, container.image) if p]
    tag = " · ".join(parts)
    if text_width(tag, _SMALL, "mono", 600) <= width:
        return tag, False
    return container.runtime or "container", True


def _job_body(
    canvas: Canvas,
    node: NodeView,
    theme: Theme,
    detail: str,
    runs: RunSet | None,
    dims: Mapping[str, Dim] | None,
    x: float,
    top: float,
    cw: float,
    tab_clipped: bool,
    failure_only: bool = False,
    plan: Any = None,
) -> float:
    """Draw the rows of a job card from ``top``. Return the bottom of the last row."""
    c = theme.colors
    full = detail == "full"
    exec_ = node.exec
    y = top
    first_w = cw - _STATUS

    if exec_ is not None and exec_.array is not None:  # a stack has no tab: name and array here
        arr = exec_.array
        name = _job_name(node)
        if full and exec_.singleton:
            name += " · singleton"
        lines = wrap_tokens(name, first_w, _LABEL, "sans", 700)
        for line in lines:
            canvas.text(x, y + _LABEL, line, size=_LABEL, fill=c.ink, weight=700)
            y += _lh(_LABEL)
        text = f"array {arr.text.replace('%', ' %')}"
        canvas.text(x, y + _SMALL + 1, text, size=_SMALL, fill=c.ink, family="mono", weight=600)
        y += _lh(_SMALL) + 3
    elif tab_clipped:
        y = _para(canvas, x, y, _job_name(node), first_w, size=_SMALL, fill=c.muted, weight=600)
        y += 2

    # operation row: symbol and label
    symbol = node.symbol if node.is_op else ""
    indent = 0.0
    if symbol:
        half = _sym_half(symbol)
        indent = 2 * half + 8
    label_lines = wrap_tokens(
        node.label, max(cw - indent - (_STATUS if y == top else 0), 40), _LABEL, "sans", 600
    )
    height = max(2 * _SYM_R if symbol else 0.0, len(label_lines) * _lh(_LABEL))
    if symbol:
        op_symbol(canvas, x + half, y + height / 2, symbol, theme, r=_SYM_R)
    for i, line in enumerate(label_lines):
        canvas.text(
            x + indent,
            y + (height - len(label_lines) * _lh(_LABEL)) / 2 + _LABEL * 0.95 + i * _lh(_LABEL),
            line,
            size=_LABEL,
            fill=c.ink,
            weight=600,
        )
    y += height + 3

    op_text = getattr(node.spec, "op", None)
    if full and op_text:
        y = _para(canvas, x, y, op_text, cw, fill=c.muted) + 2

    if exec_ is not None and exec_.array is not None:
        arr = exec_.array
        if full:
            text = _fan_text(arr.size, arr.throttle)
            canvas.text(x, y + _SMALL + 1, text, size=_SMALL, fill=c.ink)
            y += _lh(_SMALL) + 2
        if arr.over:
            dim = (dims or {}).get(arr.over) or Dim(arr.over, arr.size, "other")
            dim_chip(canvas, x, y + 14, dim, theme, size=full)
            y += 24
        y += 2

    if exec_ is not None and full:
        y = _exec_rows(canvas, exec_, theme, x, y, cw, run_time(node.id, runs, plan))
    records = _records(node, runs)
    drawn = full and exec_ is not None and run_time(node.id, runs, plan) is not None
    run_line = run_summary(records, bool(runs and runs.synthetic), times=not drawn)
    if run_line:
        status = _run_status(records, failure_only)
        if status is not None:
            mark, word = status
            if mark is not None:
                status_mark(canvas, x + 6, y + 2 + _SMALL * 0.55, mark, theme, r=5.0)
            left = x + 17 if mark is not None else x
            canvas.text(left, y + 2 + _SMALL, word, size=_SMALL, fill=c.ink, weight=600)
            y += _lh(_SMALL) + 1
        y = _para(canvas, x, y + 2, run_line, cw, fill=c.muted) + 1
    if exec_ is not None and full and exec_.note:
        y = _para(canvas, x, y + 3, exec_.note, cw, fill=c.muted, italic=True)
    notes = list(node.spec.notes) if full else []
    if failure_only and not notes:
        notes = ["runs only on failure"]
    for note in notes[:_MAX_NOTES]:
        y = _para(canvas, x, y + 3, note, cw, fill=c.muted, italic=True)
    if len(notes) > _MAX_NOTES:
        more = len(notes) - _MAX_NOTES
        y = _para(
            canvas,
            x,
            y + 3,
            f"+{more} note{'s' if more > 1 else ''}",
            cw,
            fill=c.muted,
            italic=True,
        )
    return y


def _exec_rows(
    canvas: Canvas,
    exec_: ExecSpec,
    theme: Theme,
    x: float,
    top: float,
    cw: float,
    note: RunTime | None = None,
) -> float:
    """Draw command (in a container frame when there is one), resources and flags."""
    c = theme.colors
    y = top
    if exec_.container is not None:
        tag, long_tag = _container_tag(exec_, cw - 2 * _PAD - 16)
        probe = Group()
        inner_w = cw - 2 * _PAD
        content = _frame_content(probe, exec_, 0.0, 0.0, inner_w, theme, long_tag)
        h = max(60.0, 22.0 + content + _PAD)
        box = Box(x, y, cw, h)
        draw_shape(canvas, "frame", box, theme, stroke=c.muted, sw=1.0)
        tb = frame_tag(box)
        t = tb.h
        canvas.rect(
            tb.x + 3,
            box.y + t / 2 - 8,
            text_width(tag, _SMALL, "mono", 600) + 10,
            16,
            fill=c.card,
        )
        canvas.text(
            tb.x + 8, box.y + t / 2 + 4, tag, size=_SMALL, fill=c.ink, family="mono", weight=600
        )
        _frame_content(canvas, exec_, x + _PAD, box.y + 22.0, inner_w, theme, long_tag)
        y = box.y2 + 6
    elif exec_.command:
        y = _para(canvas, x, y, exec_.command, cw, fill=c.ink, family="mono", max_lines=6) + 4
    res = exec_.resources
    if res is not None or note is not None:
        mem = (
            res.mem
            if res is not None and res.mem is not None
            else (f"{res.mem_per_cpu}/cpu" if res is not None and res.mem_per_cpu else None)
        )
        time, time_of, rss = time_items(note, res.time if res is not None else None)
        used = resource_marks(
            canvas,
            x,
            y,
            theme,
            cpus=res.cpus_per_task if res is not None else None,
            mem=mem,
            rss=rss,
            time=time,
            time_of=time_of,
            gres=res.gres if res is not None else None,
            width=cw,
        )
        y += used + (3 if used else 0)
    return _flags(canvas, exec_, theme, x, y, cw)


def _flags(canvas: Canvas, exec_: ExecSpec, theme: Theme, x: float, y: float, cw: float) -> float:
    """Draw the checkpoint and retry marks, left to right. Return the bottom."""
    c = theme.colors
    items: list[tuple[str, str, float, dict[str, int]]] = []
    if exec_.checkpoint:
        items.append(("checkpoint", "checkpoint", 26.0, {}))
    if exec_.retries:
        items.append(("retry", f"retries {exec_.retries}", 20.0, {"count": exec_.retries}))
    if not items:
        return y
    cx = x
    for glyph, text, gw, params in items:
        w = gw + 5 + text_width(text, _SMALL)
        if cx > x and cx + w > x + cw:
            cx, y = x, y + 22
        canvas.glyph(glyph, cx, y, gw, 20.0, **params)
        canvas.text(cx + gw + 5, y + 14.5, text, size=_SMALL, fill=c.muted)
        cx += w + 12
    return y + 22


def _job_width(detail: str, width: float) -> float:
    return max(min(JOB_WIDTH.get(detail, JOB_WIDTH["full"]), width), _MIN_JOB_W)


def _pill_paint(
    canvas: Canvas, node: NodeView, theme: Theme, detail: str, x: float, top: float, cw: float
) -> float:
    c = theme.colors
    symbol = node.symbol if node.is_op else ""
    indent = 0.0
    half = 0.0
    if symbol:
        half = _sym_half(symbol)
        indent = 2 * half + 8
    lines = wrap_tokens(node.label, max(cw - indent - _STATUS, 40), _LABEL, "sans", 600)
    note = detail == "full"
    height = max(2 * _SYM_R, len(lines) * _lh(_LABEL) + (_lh(_SMALL) if note else 0))
    if symbol:
        op_symbol(canvas, x + half, top + height / 2, symbol, theme, r=_SYM_R)
    y0 = top + (height - len(lines) * _lh(_LABEL) - (_lh(_SMALL) if note else 0)) / 2
    for i, line in enumerate(lines):
        canvas.text(
            x + indent, y0 + _LABEL * 0.95 + i * _lh(_LABEL), line, size=_LABEL, fill=c.ink,
            weight=600,
        )  # fmt: skip
    if note:
        canvas.text(
            x + indent,
            y0 + len(lines) * _lh(_LABEL) + _SMALL * 0.95,
            "no execution stated",
            size=_SMALL,
            fill=c.muted,
        )
    return top + height


def _job_layout(
    node: NodeView, detail: str, w: float
) -> tuple[str, tuple[float, float, float, float], float]:
    """Return the shape kind, the insets of the content and the minimum card height."""
    kind = _kind(node)
    if kind == "pill":
        return kind, (14.0, 9.0, 14.0, 9.0), 46.0
    if kind == "stack":
        return kind, (_PAD, 16.0, 16.0, _PAD), 80.0
    return kind, (_PAD, 24.0, _PAD, _PAD), 80.0


def _tab_name(node: NodeView, detail: str) -> str:
    name = _job_name(node)
    if detail == "full" and node.exec is not None and node.exec.singleton:
        name += " · singleton"
    return name


def _tab_clipped(node: NodeView, detail: str, w: float) -> bool:
    if _kind(node) != "folder":
        return False
    tab = folder_tab(Box(0, 0, w, 80.0))
    name = _tab_name(node, detail)
    return ellipsize(name, tab.w - 16, _SMALL, "sans", 600) != name


def _paint_job(
    canvas: Canvas,
    node: NodeView,
    theme: Theme,
    detail: str,
    runs: RunSet | None,
    dims: Mapping[str, Dim] | None,
    box: Box,
    inset: tuple[float, float, float, float],
    failure_only: bool = False,
    plan: Any = None,
) -> float:
    left, top, right, _ = inset
    x, y, cw = box.x + left, box.y + top, box.w - left - right
    kind = _kind(node)
    if kind == "pill":
        return _pill_paint(canvas, node, theme, detail, x, y, cw)
    return _job_body(
        canvas,
        node,
        theme,
        detail,
        runs,
        dims,
        x,
        y,
        cw,
        _tab_clipped(node, detail, box.w),
        failure_only,
        plan,
    )


def measure_job(
    node: NodeView,
    theme: Theme,
    *,
    detail: str,
    width: float,
    runs: RunSet | None = None,
    dims: Mapping[str, Dim] | None = None,
    failure_only: bool = False,
    plan: Any = None,
) -> tuple[float, float]:
    """Return the size (width, height) that :func:`draw_job` needs for a job.

    ``width`` is the most the caller can give. The result is never wider. An
    array adds the room of its fan marks above and below. The height is the
    same for any box at least that wide.
    """
    w = _job_width(detail, width)
    kind, inset, floor = _job_layout(node, detail, w)
    scratch = Group()
    card = Box(0.0, 0.0, w, 1000.0)
    bottom = _paint_job(scratch, node, theme, detail, runs, dims, card, inset, failure_only, plan)
    h = max(floor, bottom + inset[3])
    if kind == "stack":
        h += 2 * FAN
    return w, h


def draw_job(
    canvas: Canvas,
    node: NodeView,
    box: Box,
    theme: Theme,
    *,
    detail: str,
    runs: RunSet | None = None,
    dims: Mapping[str, Dim] | None = None,
    axis: float | None = None,
    failure_only: bool = False,
    plan: Any = None,
) -> dict[str, Point]:
    """Draw an operation as a job card inside ``box`` and return its port points.

    An operation with ``exec`` is a folder with the job name on its tab. An array
    is a stack with the array text, the task line, the dimension chip and a
    fan-out mark above and a fan-in mark below. A container is a frame around the
    command. Resources, checkpoint, retries, singleton, the run line, the note of
    the job and the notes of the node follow. An operation without ``exec`` is a
    pill with a quiet note.

    Parameters
    ----------
    box
        Where to draw, at least as large as :func:`measure_job` says. The card
        fills it. An array keeps :data:`FAN` pixels above and below for its marks.
    runs
        Run records. The records of this node make the run line.
    plan
        The bound plan. Its ``slurm.*`` annotations give the recorded time of a card.
    dims
        Flow dimensions by name. They give the role colour of the array chip.
    axis
        Distance of the ``top`` and ``bottom`` ports from the left edge. The
        centre when ``None``. The fan marks follow it.
    failure_only
        The job runs only when another job failed. Minimal detail prints
        ``runs only on failure``. Full detail prints it when the node has no notes.

    Returns
    -------
    dict
        Points ``top``, ``bottom``, ``left`` and ``right`` on the box. For an
        array ``top`` is the apex of the fan-out mark (where the edge that starts
        the array ends) and ``bottom`` the apex of the fan-in mark. They are also
        named ``fan_out`` and ``fan_in``. Other jobs have no fan marks, so the
        two names are the ``top`` and ``bottom`` points.
    """
    c = theme.colors
    kind, inset, _ = _job_layout(node, detail, box.w)
    ax = box.x + (box.w / 2 if axis is None else min(max(axis, 0.0), box.w))
    ports: dict[str, Point] = {
        "top": (ax, box.y),
        "bottom": (ax, box.y2),
        "left": (box.x, box.cy),
        "right": (box.x2, box.cy),
    }
    ports["fan_out"], ports["fan_in"] = ports["top"], ports["bottom"]
    card = body_box(node, box)
    if kind == "pill":
        draw_shape(canvas, "pill", card, theme)
    elif kind == "stack":
        draw_shape(canvas, "stack", card, theme)
        _fan(canvas, ax, card, theme)
    else:
        draw_shape(canvas, "folder", card, theme)
        tab = folder_tab(card)
        text = ellipsize(_tab_name(node, detail), tab.w - 16, _SMALL, "sans", 600)
        canvas.text(tab.x + 9, tab.y + tab.h / 2 + 4, text, size=_SMALL, fill=c.ink, weight=600)
    _paint_job(canvas, node, theme, detail, runs, dims, card, inset, failure_only, plan)
    return ports


def _fan(canvas: Canvas, ax: float, card: Box, theme: Theme) -> None:
    """Draw three strokes from the apex above the stack and three to the apex below it."""
    c = theme.colors
    spread = 10.0
    top_y, bottom_y = card.y - FAN, card.y2 + FAN
    for dx in (-spread, 0.0, spread):
        canvas.line(ax, top_y + 1, ax + dx, card.y - 1, stroke=c.ink, sw=1.25, cap="round")
        canvas.line(ax + dx, card.y2 + 1, ax, bottom_y - 1, stroke=c.ink, sw=1.25, cap="round")


# stores -----------------------------------------------------------------------------------


def _store_width(detail: str, width: float) -> float:
    return max(min(STORE_WIDTH.get(detail, STORE_WIDTH["full"]), width), 120.0)


def _store_layout(node: NodeView) -> tuple[str, tuple[float, float, float, float], float]:
    if node.storage is not None:
        low = node.storage.tier in ("project", "archive")  # the mark sits low in the body
        return "cylinder", (_PAD, 18.0, _PAD, 24.0 if low else 11.0), 64.0
    return "card", (_PAD, _PAD, _PAD, _PAD), 44.0


def _store_paint(
    canvas: Canvas,
    node: NodeView,
    theme: Theme,
    detail: str,
    box: Box,
    inset: tuple[float, float, float, float],
) -> float:
    c = theme.colors
    full = detail == "full"
    x, y, cw = box.x + inset[0], box.y + inset[1], box.w - inset[0] - inset[2]
    storage = node.storage
    if storage is not None:
        canvas.text(x, y + _SMALL, storage.tier, size=_SMALL, fill=c.ink, weight=700)
        if full and storage.system:
            tw = text_width(storage.tier, _SMALL, "sans", 700) + 8
            canvas.text(x + tw, y + _SMALL, f"· {storage.system}", size=_SMALL, fill=c.muted)
        y += _lh(_SMALL) + 1
    first = cw - (_STATUS if storage is None else 0)
    for i, line in enumerate(wrap_tokens(node.label, first, _LABEL, "sans", 600)):
        canvas.text(x, y + _LABEL * 0.95, line, size=_LABEL, fill=c.ink, weight=600)
        y += _lh(_LABEL)
        if i == 0:
            first = cw
    if node.dims:
        y = dim_chips(canvas, x, y + 15, node.dims, theme, cw, size=full) - 4
    if full and storage is not None:
        if storage.path:
            y = _para(canvas, x, y + 3, storage.path, cw, fill=c.muted, family="mono", max_lines=4)
        if storage.retention:
            y = _para(canvas, x, y + 3, storage.retention, cw, fill=c.muted, italic=True)
    return y


def measure_store(
    node: NodeView, theme: Theme, *, detail: str, width: float
) -> tuple[float, float]:
    """Return the size (width, height) that :func:`draw_store` needs for a data node."""
    w = _store_width(detail, width)
    _, inset, floor = _store_layout(node)
    bottom = _store_paint(Group(), node, theme, detail, Box(0.0, 0.0, w, 1000.0), inset)
    return w, max(floor, bottom + inset[3])


def draw_store(
    canvas: Canvas, node: NodeView, box: Box, theme: Theme, *, detail: str
) -> dict[str, Point]:
    """Draw a data node inside ``box`` and return its port points.

    A node with ``storage`` is a cylinder. It prints the tier word, the label,
    dimension chips (full detail) and, in full detail, the system, the path and
    the retention note. A node without ``storage`` is a card with the label and
    the chips. Minimal detail prints the tier word and the label only.

    Returns
    -------
    dict
        Points ``top``, ``bottom``, ``left`` and ``right`` on the box.
    """
    kind, inset, _ = _store_layout(node)
    tier = node.storage.tier if node.storage is not None else None
    draw_shape(canvas, kind, box, theme, tier=tier)
    _store_paint(canvas, node, theme, detail, box, inset)
    return {
        "top": (box.cx, box.y),
        "bottom": (box.cx, box.y2),
        "left": (box.x, box.cy),
        "right": (box.x2, box.cy),
    }


# data lines and key ------------------------------------------------------------------------

_DOT = 3.2
_WRITE_DASH = "4 3"


def data_line(canvas: Canvas, path: str, end: Point, theme: Theme, *, write: bool) -> None:
    """Draw a data connection: a thin light line that ends in a small open dot.

    It has no arrow head, so it cannot be taken for a dependency. ``path`` runs
    from the job to ``end``, the point on the data node. A read is solid. A write
    is dashed. The dot is open, with the card colour inside.
    """
    c = theme.colors
    canvas.path(path, stroke=c.edge, sw=1.0, dash=_WRITE_DASH if write else None, cap="butt")
    canvas.circle(end[0], end[1], _DOT, fill=c.card, stroke=c.edge, sw=1.2)


def exec_key(
    canvas: Canvas,
    x: float,
    y: float,
    theme: Theme,
    model: SemanticModel,
    width: float,
    *,
    detail: str = "full",
    data_lines: bool = False,
    fans: bool = False,
) -> float:
    """Draw the key of the execution marks that occur in a flow. Return the y below it.

    ``fans`` keys the fan-out and fan-in marks of an array, for a figure that draws them.

    It explains a job, an array, a container, each storage tier that occurs and
    each dependency style that occurs. The container is listed only in full
    detail, the only detail that draws it. With ``data_lines`` it also explains
    the two data lines, reads and writes. It draws nothing and returns ``y`` when
    the flow states no execution.
    """
    c = theme.colors
    execs = [n.exec for n in model.nodes if n.exec is not None]
    tiers = [t for t in TIERS if any(n.storage and n.storage.tier == t for n in model.nodes)]
    deps = [d for d in DEPENDENCIES if any(e.dependency == d for e in model.edges)]
    items: list[tuple[str, str]] = []
    if execs:
        items.append(("job", "job"))
    if any(e.array for e in execs):
        items.append(("array", "job array"))
        if fans:
            items.append(("fan", "fans out to its tasks, fans in when they end"))
    if detail == "full" and any(e.container for e in execs):
        items.append(("container", "container"))
    items += [("tier", t) for t in tiers]
    items += [("dep", d) for d in deps]
    if data_lines and tiers:
        items += [("read", "reads data"), ("write", "writes data")]
    if not items:
        return y
    size = _SMALL
    row = 24.0
    g = canvas.group(role="legend")
    g.text(x, y, "Key", size=size, fill=c.muted, weight=700)
    cx, cy = x + text_width("Key", size, "sans", 700) + 12, y
    for what, name in items:
        swatch = 34.0 if what in ("dep", "read", "write") else 26.0
        font = "mono" if what == "dep" else "sans"
        w = swatch + 6 + text_width(name, size, font) + 18
        if cx > x and cx + w > x + width:
            cx, cy = x, cy + row
        top = cy - 12
        if what == "job":
            draw_shape(g, "folder", Box(cx, top, 24, 16), theme, sw=1.0)
        elif what == "array":
            draw_shape(g, "stack", Box(cx, top, 24, 16), theme, sw=1.0)
        elif what == "fan":  # the marks above and below an array, as drawn on it
            for dx in (-6.0, 0.0, 6.0):
                g.line(cx + 12, top - 2, cx + 12 + dx, top + 6, stroke=c.ink, sw=1.25, cap="round")
                g.line(
                    cx + 12 + dx, top + 10, cx + 12, top + 18, stroke=c.ink, sw=1.25, cap="round"
                )
        elif what == "container":
            draw_shape(g, "frame", Box(cx, top - 2, 24, 18), theme, stroke=c.muted, sw=1.0)
        elif what == "tier":
            # the storage glyph marks each tier without colour. A plain cylinder would not
            g.glyph("storage", cx, top - 4, 26, 22, tier=name)
        elif what in ("read", "write"):
            end = (cx + 30, cy - 4)
            data_line(g, f"M{cx},{cy - 4} L{end[0]},{end[1]}", end, theme, write=what == "write")
        else:
            dependency_edge(
                g, [(cx, cy - 4), (cx + 30, cy - 4)], theme, name, label=False, head=5.0
            )
        g.text(cx + swatch + 6, cy, name, size=size, fill=c.muted, family=font)
        cx += w
    return cy + 14
