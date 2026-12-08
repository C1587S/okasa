"""Sequence diagram of what Slurm and the jobs did, from run records.

Lifelines run down the page: Slurm, the jobs of the spec that have a record, and the
``okasa annotate`` that read the records. Messages are drawn only when a record states
them. Rows follow the recorded times. The vertical axis is order, not duration.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from okasa.layouts import Layout, register
from okasa.provenance.runtext import FAILED
from okasa.scene.parts import SIZE, footer, paragraph, status_mark, title_block
from okasa.scene.primitives import Canvas, Scene
from okasa.scene.slurmparts import (
    SOURCE_LINE,
    Facts,
    Job,
    clock_of,
    epoch,
    mixed_zones,
    needs_message,
    ranges,
    read_facts,
    read_stamp,
    says_records_synthetic,
    state_word,
    status_of,
    zone_sentence,
)
from okasa.scene.text import text_width, wrap
from okasa.semantics.model import SemanticModel
from okasa.themes import Theme

MARGIN = 32.0
ROW = 32.0
FAILED_ROWS = 3  # an array bar gives a row to the end of at most this many failed tasks
LINE = 13.0
CAP = SIZE["small"]
LABEL_CAP = 240.0  # widest message label at natural width
MIN_GAP = 112.0
BAR = 8.0
TASK_BAR = 4.0
SHAPE_R = 5.0
SHAPE_W = 2 * SHAPE_R + 4
LIST_AT = 6  # more lifelines than this at a narrow width move the labels to a list
NARROW = 900.0
TASKS_AS_BARS = 4
DESC = "Rows follow the recorded times. Spacing is order, not duration."
_RANK = {"submit": 0, "end": 1, "last": 1, "start": 2}


def _w(text: str, size: float = CAP, family: str = "mono", weight: int = 400) -> float:
    return text_width(text, size, family, weight)


# ------------------------------------------------------------------ labels with shapes


Token = tuple[str, str]  # ("w", word) or ("s", "fail" | "warn")


def _tokens(text: str) -> list[Token]:
    return [("s", w[1:]) if w.startswith("§") else ("w", w) for w in text.split()]


def _line_width(line: list[Token]) -> float:
    total = 0.0
    prev_word = False
    for kind, value in line:
        if kind == "s":
            total += SHAPE_W
            prev_word = False
        else:
            total += _w(value) + (_w(" ") if prev_word else 0.0)
            prev_word = True
    return total


def _lines(text: str, width: float) -> list[list[Token]]:
    """Break a label into lines no wider than ``width``. A shape stays with its next word."""
    out: list[list[Token]] = []
    cur: list[Token] = []
    carry: list[Token] = []
    for token in _tokens(text):
        if token[0] == "s":
            carry.append(token)
            continue
        trial = [*cur, *carry, token]
        if cur and _line_width(trial) > width:
            out.append(cur)
            cur = [*carry, token]
        else:
            cur = trial
        carry = []
    cur += carry
    if cur:
        out.append(cur)
    return out or [[]]


def _paint_line(
    g: Canvas, theme: Theme, x: float, y: float, line: list[Token], *, anchor: str = "start"
) -> None:
    """Draw one line of tokens with its baseline at ``y``. A shape is drawn, never typed."""
    c = theme.colors
    cursor = x - _line_width(line) if anchor == "end" else x
    run: list[str] = []
    run_x = cursor

    def flush() -> float:
        if run:
            text = " ".join(run)
            g.text(run_x, y, text, size=CAP, fill=c.ink, family="mono")
            run.clear()
            return run_x + _w(text)
        return run_x

    for kind, value in line:
        if kind == "w":
            if not run:
                run_x = cursor
            run.append(value)
            cursor = run_x + _w(" ".join(run))
        else:
            cursor = flush()
            status_mark(g, cursor + SHAPE_R, y - 4.0, value, theme, r=SHAPE_R)
            cursor += SHAPE_W
            run_x = cursor
    flush()


# ------------------------------------------------------------------ events


@dataclass
class _Ev:
    kind: str
    job: int | None  # index of the job, None for the reads
    when: datetime | None
    text: str
    src: int  # lifeline of the sender, -1 for a found message
    dst: int
    order: int
    tie: str
    task: int | None = None  # index in the tasks of the job
    needs: list[int] = field(default_factory=list)  # ids of events that come first
    late: bool = False
    uid: int = 0
    row: int = -1
    lines: list[list[Token]] = field(default_factory=list)


def _clause(job: Job, jobs: list[Job] | None = None) -> str:
    """``afterok on prep``: the dependency words of the spec that end at a job.

    With ``jobs``, the step a job waits on names the jobs it ran as, retries included:
    ``afterany on month: 7601001, 7601013``.
    """
    words: dict[str, list[str]] = {}
    for src, name, word in job.deps:
        ids = [j.job_id for j in jobs or () if j.node == src]
        text = f"{name}: {', '.join(ids)}" if ids else name
        if text not in words.setdefault(word, []):
            words[word].append(text)
    if not words:
        return ""
    return " and ".join(f"{w} on {', '.join(n)}" for w, n in words.items())


def _end_words(job_state: str, code: str | None, full: bool) -> str:
    if job_state == "COMPLETED":
        return "completed"
    shape = status_of(job_state)
    word = state_word(job_state)
    text = f"§{shape} {word}" if shape else word
    if full and code and code != "0:0":
        text += f" {code}"
    return text


def order_events(events: list[_Ev]) -> list[_Ev]:
    """Order messages by recorded time. A message with no time follows what it depends on.

    Ties go by kind (submit, end, start), then spec order, then job id, so a job never
    starts before the end of a job it waits for at the same second. The reads come last:
    their time is in the zone of the annotate job and the jobs' times may be in another, so a
    read is placed by what it depends on, never by a comparison of clocks. A set of times that
    mixes zoned and unzoned times is not compared at all.
    """
    main = [e for e in events if not e.late]
    # times of different or unknown zones are not compared: such a set keeps the order of the spec
    mixed = mixed_zones([e.when for e in main if e.when is not None])
    mixed_late = mixed_zones([e.when for e in events if e.late and e.when is not None])
    late = sorted(
        (e for e in events if e.late),
        key=lambda e: (0.0 if mixed_late else _when(e), _RANK.get(e.kind, 3)),
    )
    known = sorted(
        (e for e in main if e.when is not None),
        key=lambda e: (
            0.0 if mixed or e.when is None else epoch(e.when),
            _RANK[e.kind],
            e.order,
            e.tie,
        ),
    )
    placed = list(known)
    for e in sorted((e for e in main if e.when is None), key=lambda e: (e.order, e.tie)):
        index = {x.uid: i for i, x in enumerate(placed)}
        after = [index[u] for u in e.needs if u in index]
        placed.insert((max(after) + 1) if after else len(placed), e)
    return [*placed, *late]


def _when(e: _Ev) -> float:
    return epoch(e.when) if e.when is not None else 0.0


# ------------------------------------------------------------------ the figure


@dataclass
class _Col:
    """A lifeline."""

    kind: str  # slurm, job, annotate
    name: str
    sub: list[str]
    job: Job | None = None
    pending: str = ""
    x: float = 0.0
    head_w: float = 0.0
    head_lines: list[tuple[str, str, int, str]] = field(default_factory=list)
    note_lines: list[list[Token]] = field(default_factory=list)
    head_h: float = 0.0
    note_h: float = 0.0
    bars: int = 1  # side by side
    side: list[list[Token]] = field(default_factory=list)
    side_w: float = 0.0

    @property
    def half(self) -> float:
        return (self.bars * TASK_BAR + (self.bars - 1)) / 2 if self.bars > 1 else BAR / 2


def _started_key(job: Job, mixed: bool = False) -> tuple[float, int, str]:
    return (epoch(job.start) if job.start and not mixed else 0.0, job.order, job.job_id)


def _order_jobs(jobs: list[Job]) -> list[Job]:
    """Jobs that started, by first start. Then the others in dependency order, ties by job id."""
    mixed = mixed_zones([j.start for j in jobs if j.start is not None])
    started = sorted((j for j in jobs if j.start is not None), key=lambda j: _started_key(j, mixed))
    rest = [j for j in jobs if j.start is None]
    placed: list[Job] = []
    left = sorted(rest, key=lambda j: (j.job_id, j.order))
    while left:
        names = {j.node for j in left}
        ready = [j for j in left if not any(d in names and d != j.node for d, _, _ in j.deps)]
        pick = (ready or left)[0]
        placed.append(pick)
        left.remove(pick)
    return [*started, *placed]


@register("slurm-sequence")
class SlurmSequence(Layout):
    """Sequence diagram of a Slurm run: submit, start, end and read, from run records."""

    supports = {"flow"}
    needs = {"runs"}
    needs_message = "slurm-sequence needs run records: a plan with slurm records, or --runs FILE."
    options = {}
    draws_nodes = False

    def build(self, model: SemanticModel, *, detail: str, theme: Theme) -> Scene:
        if model.runs is None:
            raise ValueError(needs_message("slurm-sequence"))
        facts = read_facts(model)
        return _Builder(self, model, facts, detail, theme).build()


class _Builder:
    def __init__(
        self, layout: SlurmSequence, model: SemanticModel, facts: Facts, detail: str, theme: Theme
    ) -> None:
        self.layout = layout
        self.model = model
        self.facts = facts
        self.full = detail == "full"
        self.detail = detail
        self.theme = theme
        self.scene = Scene(theme=theme, title=model.title)
        self.limit = layout.width
        self.narrow = layout.width is not None and layout.width < NARROW
        self.cols: list[_Col] = []
        self.events: list[_Ev] = []
        self.listing = False
        self.left = 0.0
        self.m = 20.0 if self.narrow else MARGIN
        self.jobs = _order_jobs(facts.jobs)

    # ---- lifelines

    def _clock(self, moment: datetime | None) -> str:
        return clock_of(moment, self.facts.first)

    def _columns(self) -> None:
        facts = self.facts
        sub = [f"partition {facts.partition}"] if facts.partition else []
        self.cols = [_Col("slurm", "Slurm", sub)]
        reading = [j for j in self.jobs if j.runs_annotate]
        for job in self.jobs:
            sub = [job.job_id]
            if job.array_text:
                sub.append(f"array {job.array_text}")
            col = _Col("job", job.name, sub, job)
            if job.start is None:
                col.pending = self._pending(job)
            if job.tasks and len(job.tasks) <= TASKS_AS_BARS and self._per_task(job):
                col.bars = len(job.tasks)
            self.cols.append(col)
        self.reader: int | None = None
        # A read by a job of the run is a message of its lifeline. A read by okasa annotate
        # outside the run is not: its clock may be in another zone, so it is not placed among
        # the recorded times. The footer names it.
        if facts.reads and reading:
            self.reader = next(i for i, c in enumerate(self.cols) if c.job is reading[0])

    @staticmethod
    def _per_task(job: Job) -> bool:
        return bool(job.tasks) and all(t.start is not None for t in job.tasks)

    def _pending(self, job: Job) -> str:
        shape = status_of(job.state)
        word = state_word(job.state) if job.state != "MIXED" else "pending"
        text = f"§{shape} {word}" if shape else word
        if job.deps:
            words: dict[str, list[str]] = {}
            for _, name, w in job.deps:
                words.setdefault(w, []).append(name)
            edges = ", ".join(f"{w} of {', '.join(n)}" for w, n in words.items())
            if job.state in ("PENDING", "REQUEUED"):
                text += " · waits on " + edges
            else:
                text += f" · {edges}" + (" not met" if self._unmet(job) else "")
        return text

    def _unmet(self, job: Job) -> bool:
        """True when the records show that a job that never ran waited on a dependency that was
        not met: afterok on a job that did not complete, afternotok on one that completed."""
        final = {j.node: j.state for j in self.jobs if not j.retry_of}
        if job.state != "CANCELLED" or not job.deps:
            return False
        for src, _, word in job.deps:
            state = final.get(src)
            if state == "COMPLETED":
                missed = word == "afternotok"
            elif state in FAILED or state == "CANCELLED":
                missed = word == "afterok"
            else:
                missed = False
            if not missed:
                return False
        return True

    # ---- messages

    def _label(self, text: str) -> str:
        return text

    def _ties(self) -> None:
        """A submit with the recorded time of an earlier submit says so, in full detail."""
        if not self.full:
            return
        seen: dict[datetime, str] = {}
        for ev in self.events:
            if ev.kind != "submit" or ev.when is None or ev.job is None:
                continue
            job = self.cols[ev.job].job
            if job is None:
                continue
            if ev.when in seen:
                ev.text += " · same recorded time"
            else:
                seen[ev.when] = job.name

    def _events(self) -> None:
        full = self.full
        uid = 0
        ends: dict[str, list[int]] = {}
        starts: dict[int, int] = {}
        pending_needs: list[tuple[_Ev, str]] = []

        def add(ev: _Ev) -> _Ev:
            nonlocal uid
            ev.uid = uid
            uid += 1
            self.events.append(ev)
            return ev

        for ci, col in enumerate(self.cols):
            job = col.job
            if job is None:
                continue
            tie = job.job_id
            clause = _clause(job, self.jobs)
            if job.submit is not None:
                t = f" {self._clock(job.submit)}" if full else ""
                add(_Ev("submit", ci, job.submit, f"submit {job.name}{t}", -1, 0, job.order, tie))
            if col.bars > 1:
                self._task_events(add, ci, col, job, clause, ends, pending_needs)
                continue
            self._failed_tasks(add, ci, job)
            start_ev = None
            if job.start is not None:
                t = f" {self._clock(job.start)}" if full else ""
                text = f"start{t}" + (f" · {clause}" if clause else "")
                start_ev = add(_Ev("start", ci, job.start, text, 0, ci, job.order, tie))
                starts[ci] = start_ev.uid
                pending_needs.append((start_ev, "deps"))
            if job.end is not None:
                t = f" {self._clock(job.end)}" if full else ""
                if job.array and not (job.retry_of and job.recorded == 1):
                    text = f"last end{t}"
                    kind = "last"
                else:
                    state = job.members[0].state if job.retry_of and job.members else job.state
                    text = f"end{t} · " + _end_words(state, job.exit_code, full)
                    kind = "end"
                ev = add(_Ev(kind, ci, job.end, text, ci, 0, job.order, tie))
                if start_ev is not None:
                    ev.needs.append(start_ev.uid)
                else:
                    pending_needs.append((ev, "deps"))
                ends.setdefault(job.node, []).append(ev.uid)
        for ev, _ in pending_needs:
            job = self.cols[ev.job].job if ev.job is not None else None
            if job is None:
                continue
            for dep, _, _ in job.deps:
                ev.needs += ends.get(dep, [])
        self._reads(add, ends)

    def _failed_tasks(self, add: Any, ci: int, job: Job) -> None:
        """An array drawn as one bar: a task that did not complete ends on a row of its own.

        Only for a few such tasks. More are counted beside the bar, as every state is.
        """
        if not job.array or job.retry_of:
            return
        ended = [
            (i, rec)
            for i, rec in enumerate(job.tasks)
            if rec.state != "COMPLETED" and rec.end is not None and rec.end != job.end
        ]
        if len(ended) > FAILED_ROWS:
            return
        for i, rec in ended:
            name = f"task {rec.task if rec.task is not None else i}"
            t = f" {self._clock(rec.end)}" if self.full else ""
            words = _end_words(rec.state, rec.exit_code, self.full)
            tie = f"{job.job_id}_{rec.task if rec.task is not None else i}"
            add(
                _Ev("end", ci, rec.end, f"end{t} · {name} · {words}", ci, 0, job.order, tie, task=i)
            )

    def _read_lines(self) -> list[str]:
        """The reads of okasa annotate outside the run, for the footer."""
        facts = self.facts
        if not facts.reads or self.reader is not None or not self.full:
            return []
        out = []
        for read in facts.reads:
            what = "sacct" if read.source == "sacct" else "the sacct file"
            stamp = read_stamp(read.at)
            if read.at is not None and read.at.tzinfo is None:
                stamp += " (zone not stated)"
            out.append(f"okasa annotate read {what} at {stamp}.")
        return list(dict.fromkeys(out))

    def _task_events(
        self,
        add: Any,
        ci: int,
        col: _Col,
        job: Job,
        clause: str,
        ends: dict[str, list[int]],
        pending_needs: list[tuple[_Ev, str]],
    ) -> None:
        full = self.full
        first = min(range(len(job.tasks)), key=lambda i: epoch(job.tasks[i].start))  # type: ignore[arg-type]
        for i, rec in enumerate(job.tasks):
            tie = f"{job.job_id}_{rec.task if rec.task is not None else i}"
            name = f"task {rec.task if rec.task is not None else i}"
            t = f" {self._clock(rec.start)}" if full else ""
            text = f"start{t} · {name}" + (f" · {clause}" if clause and i == first else "")
            s = add(_Ev("start", ci, rec.start, text, 0, ci, job.order, tie, task=i))
            if i == first:
                pending_needs.append((s, "deps"))
            if rec.end is not None:
                t = f" {self._clock(rec.end)}" if full else ""
                words = _end_words(rec.state, rec.exit_code, full)
                e = add(
                    _Ev(
                        "end",
                        ci,
                        rec.end,
                        f"end{t} · {name} · {words}",
                        ci,
                        0,
                        job.order,
                        tie,
                        task=i,
                    )
                )
                e.needs.append(s.uid)
                ends.setdefault(job.node, []).append(e.uid)

    def _reads(self, add: Any, ends: dict[str, list[int]]) -> None:
        facts = self.facts
        if not facts.reads or self.reader is None or not self.full:
            return  # minimal detail keeps no read message
        by_node = {c.job.key: i for i, c in enumerate(self.cols) if c.job is not None}
        for k, read in enumerate(facts.reads):
            if read.source == "sacct":
                what = (
                    "sacct -j " + ",".join(read.ids[:1]) + ("," + "…" if len(read.ids) > 1 else "")
                )
            else:
                what = "sacct file"
            stamp = read_stamp(read.at)
            if read.at is not None and read.at.tzinfo is None:
                stamp += " (zone not stated)"
            text = f"{what} read at {stamp}" + (" · synthetic" if facts.synthetic else "")
            jobs = [by_node[n] for n in read.jobs if n in by_node]
            arrays = sum(1 for i in jobs if getattr(self.cols[i].job, "array", False))
            single = len(jobs) - arrays
            parts = []
            if single:
                parts.append(f"{single} job{'s' if single != 1 else ''}")
            if arrays:
                parts.append(f"{arrays} array{'s' if arrays != 1 else ''}")
            back = f"records of {' and '.join(parts)}"
            a = add(_Ev("read", None, read.at, text, self.reader, 0, k, "", late=True))
            b = add(_Ev("records", None, read.at, back, 0, self.reader, k, "", late=True))
            a.needs = [u for ids in ends.values() for u in ids]
            b.needs = [a.uid]

    # ---- geometry

    def _side(self) -> None:
        """The words beside the bar of an array: how many tasks, then one line per state."""
        for col in self.cols:
            job = col.job
            if job is None or not job.array:
                continue
            states = job.states
            declared = job.declared
            head = self._head_text(job, declared)
            rows = [head]
            for state, n in sorted(states.items(), key=lambda kv: (-kv[1], kv[0])):
                shape = status_of(state)
                word = state_word(state)
                text = f"{n} {word}"
                ids = job.ids_of(state) if state != "COMPLETED" else ""
                if ids and len(ids) <= 20:
                    text += f", task{'s' if ('-' in ids or ',' in ids) else ''} {ids}"
                rows.append(f"§{shape} {text}" if shape else text)
            col.side = [t for r in rows for t in [_lines(r, 10_000)[0]]]
            col.side_w = max(_line_width(t) for t in col.side) + (
                SHAPE_W if any(status_of(s) for s in states) else 0.0
            )

    @staticmethod
    def _head_text(job: Job, declared: int | None) -> str:
        """The first side line of an array: how many tasks the records hold."""
        if job.retry_of:
            return f"retry of {'tasks' if len(job.retry_of) > 1 else 'task'} {ranges(job.retry_of)}"
        again = job.again()
        if again:
            of = job.task_count if declared in (None, job.task_count) else None
            tasks = f"{of}" if of is not None else f"{job.task_count} of {declared}"
            return f"{job.recorded} records for {tasks} tasks: {again}"
        if declared is not None and declared != job.recorded:
            return f"{job.recorded} of {declared} tasks recorded"
        return f"{job.recorded} tasks recorded"

    def _head_lines(self, col: _Col, width: float | None) -> list[tuple[str, str, int, str]]:
        """Lines of a head: text, family, weight, fill name."""
        out: list[tuple[str, str, int, str]] = []
        name_lines = [col.name] if width is None else wrap(col.name, width, 12.0, "sans", 600)
        for line in name_lines:
            out.append((line, "sans", 600, "ink"))
        for text in col.sub:
            kind = "muted" if col.kind != "job" else "ink"
            parts = [text] if width is None else wrap(text, width, CAP, "mono", 400)
            for part in parts:
                out.append((part, "mono", 400, kind))
        return out

    def _geometry(self) -> None:
        cols = self.cols
        n = len(cols)
        inner_limit = None if self.limit is None else self.limit - 2 * self.m
        self.listing = self.narrow and n > LIST_AT
        for col in cols:
            col.head_lines = self._head_lines(col, None)
            col.head_w = (
                max(
                    max(
                        _w(t, 12.0 if f == "sans" else CAP, f, wgt)
                        for t, f, wgt, _ in col.head_lines
                    ),
                    0.0,
                )
                + 16
            )
        # which lifeline each message label sits beside
        for ev in self.events:
            ev.lines = []
        submit = [e for e in self.events if e.kind == "submit"]
        if self.listing:
            self.left = 28.0
        elif submit:
            w = max(_w(e.text) for e in submit) + 24
            self.left = min(w, 140.0 if self.narrow else LABEL_CAP + 24)
        else:
            self.left = 24.0
        self.left = max(self.left, cols[0].head_w / 2)
        if self.limit is not None:
            self._fit_narrow(inner_limit or 0.0)
        else:
            self._fit_natural()
        for ev in self.events:
            ev.lines = self._wrap_event(ev)

    def _need(self, k: int) -> float:
        """Natural gap before lifeline ``k``: the widest label that ends there."""
        cols = self.cols
        need = MIN_GAP
        need = max(need, (cols[k].head_w + cols[k - 1].head_w) / 2 + 8)
        if not self.listing:
            for ev in self.events:
                far = max(ev.src, ev.dst)
                if far == k and ev.kind != "submit":
                    need = max(need, min(_w(ev.text), LABEL_CAP) + cols[k].half + 20)
        side = cols[k - 1].side_w
        if side and not self.listing:
            need = max(need, side + cols[k - 1].half + cols[k].half + 20)
        return need

    def _fit_natural(self) -> None:
        cols = self.cols
        x = self.m + self.left
        cols[0].x = x
        for k in range(1, len(cols)):
            x += self._need(k)
            cols[k].x = x
        tail = cols[-1]
        right = max(tail.head_w / 2, (tail.side_w + tail.half + 12) if not self.listing else 0.0)
        self.total = x + right + self.m

    def _fit_narrow(self, inner: float) -> None:
        cols = self.cols
        n = len(cols)
        assert self.limit is not None
        if self.listing:
            gap = (self.limit - 2 * self.m) / n
            self.left = max(gap / 2, 28.0)
        else:
            tail = cols[-1]
            right = max(tail.head_w / 2, tail.side_w + tail.half + 12)
            gap = (self.limit - 2 * self.m - self.left - right) / max(n - 1, 1)
        x = self.m + self.left
        cols[0].x = x
        for k in range(1, n):
            x += gap
            cols[k].x = x
        self.total = self.limit

    def _avail(self, ev: _Ev) -> float:
        far = max(ev.src, ev.dst)
        if ev.kind == "submit":
            return self.left - 16
        cols = self.cols
        return cols[far].x - cols[far - 1].x - cols[far].half - 14

    def _wrap_event(self, ev: _Ev) -> list[list[Token]]:
        if self.listing:
            return [[("w", "")]]
        width = min(self._avail(ev), LABEL_CAP if not self.narrow else 10_000)
        return _lines(ev.text, max(width, 40.0))

    # ---- drawing

    def build(self) -> Scene:
        scene, theme, model = self.scene, self.theme, self.model
        facts = self.facts
        self._columns()
        self._events()
        self.events = order_events(self.events)
        self._ties()
        self._side()
        self._geometry()
        total = self.total
        inner = total - 2 * self.m
        y = title_block(
            scene,
            model,
            theme,
            x=self.m,
            y=40,
            width=inner,
            detail=self.detail,
            stacked=inner < 700,
        )
        y = self._reading(y, inner)
        top = y + 8
        heads = self._heads(top)
        row_y = self._rows(heads + 26)
        bottom = (max(row_y.values()) if row_y else heads) + 28
        self._lifelines(top, heads, bottom)
        self._bars(row_y, bottom)
        self._arrows(row_y)
        self._draw_heads(top)
        self._draw_sides(row_y)
        y = bottom + 10
        if self.listing:
            y = self._list(y, inner)
        y = self._footer(y + 6, inner)
        scene.meta["layout"] = "slurm-sequence"
        scene.desc = (
            f"Sequence diagram of {model.title}: {len(self.jobs)} jobs with records, "
            f"{len(self.events)} messages in the order of the recorded times"
            + (", synthetic" if facts.synthetic else "")
            + ". Spacing is order, not duration."
        )
        scene.width = total
        scene.height = y + 14
        return scene

    def _reading(self, y: float, inner: float) -> float:
        facts = self.facts
        c = self.theme.colors
        day = facts.day()
        moments = facts.moments()
        source = {
            "plan": self._plan_source(),
            "runs": "from a run set",
        }[facts.origin]
        parts = [DESC]
        when = f"Records of {day.isoformat()}" if day else "Records"
        zone = zone_sentence(moments)
        parts.append(f"{when}, {source}. {zone}" if zone else f"{when}, {source}.")
        g = self.scene.group(role="reading")
        end = paragraph(g, self.m, y, " ".join(parts), inner, size=SIZE["small"], fill=c.muted)
        return end - 4

    def _plan_source(self) -> str:
        sources = sorted({r.source for r in self.facts.reads})
        if sources == ["sacct-file"]:
            return "from a sacct file"
        if sources == ["sacct"]:
            return "from sacct"
        return "from the slurm annotations of a plan"

    # heads --------------------------------------------------------------------------------

    def _heads(self, top: float) -> float:
        """Fix the head geometry. Return the y under the tallest head with its pending words."""
        bottom = top
        for k, col in enumerate(self.cols):
            if self.limit is not None:
                width = max(self._head_room(k) - 16, 56.0)
                col.head_lines = self._head_lines(col, width)
                col.head_w = (
                    max(
                        _w(t, 12.0 if f == "sans" else CAP, f, wgt)
                        for t, f, wgt, _ in col.head_lines
                    )
                    + 16
                )
            col.head_h = 16 + sum(LINE if f == "mono" else 15.0 for _, f, _, _ in col.head_lines)
            note = 0.0
            col.note_h = 0.0
            if col.pending:
                room = self._head_room(k)
                col.note_lines = _lines(col.pending, max(room - 4, 56.0))
                note = 6 + LINE * len(col.note_lines)
                col.note_h = note
            bottom = max(bottom, top + col.head_h + note)
        return bottom

    def _head_room(self, k: int) -> float:
        cols = self.cols
        nxt = cols[k + 1].x - cols[k].x if k + 1 < len(cols) else None
        prev = cols[k].x - cols[k - 1].x if k > 0 else None
        gaps = [g for g in (nxt, prev) if g is not None]
        return (min(gaps) if gaps else 140.0) - 6

    def _draw_heads(self, top: float) -> None:
        c = self.theme.colors
        for col in self.cols:
            job = col.job
            g = (
                self.scene.group(node=job.node, role="node", title=job.name)
                if job is not None
                else self.scene.group(role="head", title=col.name)
            )
            w = col.head_w
            g.rect(col.x - w / 2, top, w, col.head_h, fill=c.card, stroke=c.ink, sw=1.0, rx=6)
            y = top + 8
            for text, fam, weight, tone in col.head_lines:
                size = 12.0 if fam == "sans" else CAP
                y += 12.0 if fam == "sans" else LINE - 2
                g.text(
                    col.x, y, text, size=size, fill=c.ink if tone == "ink" else c.muted,
                    family=fam, weight=weight, anchor="middle",
                )  # fmt: skip
                y += 3.0 if fam == "sans" else 2.0
            y = top + col.head_h + 6
            for line in col.note_lines:
                y += LINE - 2
                _paint_line(g, self.theme, col.x - _line_width(line) / 2, y, line)
                y += 2.0

    # rows ---------------------------------------------------------------------------------

    def _rows(self, y0: float) -> dict[int, float]:
        """Give each message a row. Rows are 32 px apart or more, so labels never touch."""
        ys: dict[int, float] = {}
        y = y0
        first: dict[int, float] = {}
        for k, ev in enumerate(self.events):
            lines = 1 if self.listing else len(ev.lines)
            step = max(ROW, LINE * lines + 12)
            y = y + step if k else y + max(step - ROW, 0.0) + 6
            if ev.job is not None and ev.kind == "start" and ev.job not in first:
                first[ev.job] = y
            if ev.job is not None and ev.kind in ("end", "last") and ev.job in first:
                col = self.cols[ev.job]
                if col.side and not self.listing:  # the side list ends a row above the end
                    y = max(y, first[ev.job] + LINE * len(col.side) + 12)
            ys[k] = y
            ev.row = k
        # a side label that outruns the last row needs room below it
        return ys

    def _lifelines(self, top: float, heads: float, bottom: float) -> None:
        c = self.theme.colors
        g = self.scene.group(role="lifelines")
        for col in self.cols:
            y0 = top + col.head_h + col.note_h
            g.line(col.x, y0, col.x, bottom, stroke=c.edge, sw=0.75)

    def _bar_x(self, ci: int, ev: _Ev | None = None) -> float:
        """The x where an arrow meets lifeline ``ci``."""
        col = self.cols[ci]
        if ci == 0 or col.job is None or col.job.start is None:
            return col.x
        if col.bars > 1 and ev is not None and ev.task is not None:
            return col.x - col.half + ev.task * (TASK_BAR + 1)
        return col.x - BAR / 2

    def _bars(self, ys: dict[int, float], bottom: float) -> None:
        c = self.theme.colors
        g = self.scene.group(role="bars")
        for ci, col in enumerate(self.cols):
            job = col.job
            if job is None or job.start is None:
                continue
            mine = [e for e in self.events if e.job == ci]
            if col.bars > 1:
                for i in range(col.bars):
                    s = next((e for e in mine if e.kind == "start" and e.task == i), None)
                    e = next((e for e in mine if e.kind == "end" and e.task == i), None)
                    if s is None:
                        continue
                    y1 = ys[s.row]
                    y2 = ys[e.row] if e is not None else bottom - 10
                    x = col.x - col.half + i * (TASK_BAR + 1)
                    g.rect(x, y1, TASK_BAR, y2 - y1, fill=c.card, stroke=c.ink, sw=1.0)
                continue
            s = next((e for e in mine if e.kind == "start"), None)
            e = next((e for e in mine if e.kind in ("end", "last")), None)
            if s is None:
                continue
            y1 = ys[s.row]
            y2 = ys[e.row] if e is not None else self._open_end(ys, bottom)
            g.rect(col.x - BAR / 2, y1, BAR, y2 - y1, fill=c.card, stroke=c.ink, sw=1.0)

    def _open_end(self, ys: dict[int, float], bottom: float) -> float:
        return max(ys.values()) if ys else bottom - 10

    def _draw_sides(self, ys: dict[int, float]) -> None:
        if self.listing:
            return
        g = self.scene.group(role="array-states")
        for ci, col in enumerate(self.cols):
            if not col.side:
                continue
            start = next((e for e in self.events if e.job == ci and e.kind == "start"), None)
            if start is None:
                continue
            y = ys[start.row] + 4
            x = col.x + col.half + 8
            slot = any(t and t[0][0] == "s" for t in col.side)
            for i, line in enumerate(col.side):
                shift = SHAPE_W if (slot and not (line and line[0][0] == "s")) and i else 0.0
                _paint_line(g, self.theme, x + shift, y + i * LINE, line)

    def _arrows(self, ys: dict[int, float]) -> None:
        c = self.theme.colors
        g = self.scene.group(role="messages")
        words = self.scene.group(role="message-labels")
        for k, ev in enumerate(self.events):
            y = ys[k]
            if ev.src == -1:
                x1 = self.cols[0].x - self.left + 12
                x2 = self.cols[0].x
                g.circle(x1, y, 3.0, fill=c.ink)
                self._arrow(g, x1 + 3, x2, y)
                self._label_at(words, ev, x1 - 3, y, k)
                continue
            if ev.dst == 0:
                x1, x2 = self._bar_x(ev.src, ev), self.cols[0].x
            else:
                x1, x2 = self.cols[0].x, self._bar_x(ev.dst, ev)
            self._arrow(g, x1, x2, y)
            far = max(ev.src, ev.dst)
            near = self.cols[far - 1].x + 6
            self._label_at(words, ev, near, y, k)

    def _arrow(self, g: Canvas, x1: float, x2: float, y: float) -> None:
        c = self.theme.colors
        sign = 1.0 if x2 >= x1 else -1.0
        g.line(x1, y, x2 - sign * 5.6, y, stroke=c.ink, sw=1.0)
        g.arrow_head(x2, y, 0.0 if sign > 0 else 3.141592653589793, fill=c.ink, size=7.0)

    def _label_at(self, g: Canvas, ev: _Ev, x: float, y: float, k: int) -> None:
        c = self.theme.colors
        if self.listing:
            g.text(x, y - 5, str(k + 1), size=CAP, fill=c.ink, family="mono")
            return
        n = len(ev.lines)
        for i, line in enumerate(ev.lines):
            _paint_line(g, self.theme, x, y - 5 - LINE * (n - 1 - i), line)

    # list ---------------------------------------------------------------------------------

    def _list(self, y: float, inner: float) -> float:
        c = self.theme.colors
        g = self.scene.group(role="message-list")
        g.line(self.m, y, self.m + inner, y, stroke=c.hair, sw=1.0)
        y += 18
        digits = max(len(str(len(self.events))), 1)
        indent = _w("0" * digits) + 10
        for k, ev in enumerate(self.events):
            g.text(self.m, y, str(k + 1), size=CAP, fill=c.ink, family="mono")
            lines = _lines(ev.text, inner - indent)
            for i, line in enumerate(lines):
                _paint_line(g, self.theme, self.m + indent, y + i * LINE, line)
            y += LINE * len(lines)
            if ev.kind == "last":
                col = self.cols[ev.job] if ev.job is not None else None
                for row in col.side if col else []:
                    _paint_line(g, self.theme, self.m + indent + 12, y, row)
                    y += LINE
            y += 4
        return y

    # footer -------------------------------------------------------------------------------

    def _footer(self, y: float, inner: float) -> float:
        facts = self.facts
        extra: list[str] = []
        if facts.synthetic and not says_records_synthetic(self.model):
            extra.append("The run records are synthetic.")
        if not any(j.submit is not None for j in facts.jobs):
            extra.append("The records hold no submit time, so no submit message is drawn.")
        if facts.missing:
            extra.append(f"No record: {', '.join(facts.missing)}.")
        extra += self._read_lines()
        extra.append(SOURCE_LINE)
        return footer(
            self.scene, self.model, self.theme, x=self.m, y=y, width=inner,
            detail="minimal", extra=extra,
        )  # fmt: skip
