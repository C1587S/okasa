"""State diagram of the jobs of a Slurm run, from run records.

A node is a state that a record holds, with its count of jobs and tasks. An edge is drawn
only where a record supports it: a start (``PENDING`` to ``RUNNING``, ``RUNNING`` to a final
state) or the lack of one (``PENDING`` to a final state). Nothing that Slurm allows and the
records never show is drawn.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from okasa.layouts import Layout, register
from okasa.scene.parts import SIZE, footer, paragraph, status_mark, title_block
from okasa.scene.primitives import Canvas, Scene
from okasa.scene.slurmparts import (
    SOURCE_LINE,
    Facts,
    Member,
    needs_message,
    read_facts,
    says_records_synthetic,
    status_of,
    zone_sentence,
)
from okasa.scene.text import text_width, wrap
from okasa.scene.wires import orthogonal_path
from okasa.semantics.model import SemanticModel
from okasa.themes import Theme

MARGIN = 32.0
PAD = 12.0
COLUMN_GAP = 48.0
ROW_GAP = 16.0
CAP = SIZE["small"]
BODY = SIZE["label"]
SHAPE_R = 5.0
NODE_TEXT = 176.0  # widest line of a node before it wraps
OPEN = ("PENDING", "RUNNING", "REQUEUED", "SUSPENDED", "RESIZING", "COMPLETING")
#: The states of ``RunState`` that Slurm documents, in the order the footer lists them.
DOCUMENTED = (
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
)
COMPLETING_NOTE = "Slurm also passes through COMPLETING, which the records do not keep."


def _count(members: list[Member]) -> str:
    """``2 jobs, 7 tasks``: the single jobs and the array tasks in a list of members.

    The sentence above the diagram says that a job here is a job that is not an array.
    """
    jobs = sum(1 for m in members if not m.task)
    tasks = sum(1 for m in members if m.task)
    parts = []
    if jobs:
        parts.append(f"{jobs} job{'s' if jobs != 1 else ''}")
    if tasks:
        parts.append(f"{tasks} task{'s' if tasks != 1 else ''}")
    return ", ".join(parts)


@dataclass
class _Node:
    state: str
    members: list[Member]
    still: list[Member]  # members in this state when the records were read, if it is not final
    column: int
    lines: list[tuple[str, str]] = field(default_factory=list)  # text, family
    w: float = 0.0
    h: float = 0.0
    x: float = 0.0
    y: float = 0.0
    shape: str | None = None

    @property
    def cx(self) -> float:
        return self.x + self.w / 2

    @property
    def cy(self) -> float:
        return self.y + self.h / 2


@dataclass
class _Edge:
    source: str
    target: str
    kind: str  # run (right-hand bus), wait (under the nodes), back


def build_graph(members: list[Member]) -> tuple[list[_Node], list[_Edge]]:
    """The nodes and the edges that the members support. Used by the layout and by tests."""
    by_state: dict[str, list[Member]] = {}
    for m in members:
        by_state.setdefault(m.state, []).append(m)
    started = [m for m in members if m.started]
    nodes = [_Node("PENDING", list(members), by_state.get("PENDING", []), 0)]
    edges: list[_Edge] = []
    if started:
        nodes.append(_Node("RUNNING", started, by_state.get("RUNNING", []), 1))
        edges.append(_Edge("PENDING", "RUNNING", "run"))
    finals = [s for s in by_state if s not in ("PENDING", "RUNNING")]
    finals.sort(key=lambda s: (s != "COMPLETED", -len(by_state[s]), s))
    for state in finals:
        group = by_state[state]
        still = group if state in OPEN else []
        nodes.append(_Node(state, group, still, 2))
        if any(m.started for m in group):
            edges.append(_Edge("RUNNING", state, "run"))
        if any(not m.started for m in group):
            edges.append(_Edge("PENDING", state, "wait"))
        if state == "REQUEUED":
            edges.append(_Edge("REQUEUED", "PENDING", "back"))
    return nodes, edges


@register("slurm-states")
class SlurmStates(Layout):
    """State diagram of a Slurm run: the states of its jobs and tasks, counted from records."""

    supports = {"flow"}
    needs = {"runs"}
    needs_message = "slurm-states needs run records: a plan with slurm records, or --runs FILE."
    options = {}
    draws_nodes = False

    def build(self, model: SemanticModel, *, detail: str, theme: Theme) -> Scene:
        if model.runs is None:
            raise ValueError(needs_message("slurm-states"))
        facts = read_facts(model)
        return _Builder(self, model, facts, detail, theme).build()


class _Builder:
    def __init__(
        self, layout: SlurmStates, model: SemanticModel, facts: Facts, detail: str, theme: Theme
    ) -> None:
        self.layout = layout
        self.model = model
        self.facts = facts
        self.detail = detail
        self.theme = theme
        self.limit = layout.width
        self.m = 20.0 if layout.width is not None and layout.width < 900 else MARGIN
        self.scene = Scene(theme=theme, title=model.title)
        members = [m for job in facts.jobs for m in job.members]
        self.members = members
        self.nodes, self.edges = build_graph(members)

    # ---- nodes

    def _text(self, node: _Node) -> None:
        lines: list[tuple[str, str]] = [(node.state, "mono")]
        count = len(node.members)
        detail = _count(node.members)
        lines.append((f"{count} · {detail}", "cap"))
        if node.still:
            word = node.state.lower()
            text = f"{_count(node.still)} still {word} when read"
            lines += [(t, "cap") for t in wrap(text, NODE_TEXT, CAP, "mono", 400)]
        node.shape = status_of(node.state)
        node.lines = lines
        widths = []
        for i, (text, fam) in enumerate(lines):
            size = BODY if fam == "mono" else CAP
            w = text_width(text, size, "mono", 600 if fam == "mono" else 400)
            widths.append(w + (2 * SHAPE_R + 4 if i == 0 and node.shape else 0.0))
        node.w = max(widths) + 2 * PAD
        node.h = 2 * PAD + 15.0 + 14.0 * (len(lines) - 1)

    def _place(self, top: float) -> float:
        for node in self.nodes:
            self._text(node)
        cols: dict[int, list[_Node]] = {}
        for node in self.nodes:
            cols.setdefault(node.column, []).append(node)
        widths = {c: max(n.w for n in ns) for c, ns in cols.items()}
        heights = {c: sum(n.h for n in ns) + ROW_GAP * (len(ns) - 1) for c, ns in cols.items()}
        tall = max(heights.values())
        x = self.m
        starts: dict[int, float] = {}
        for c in sorted(cols):
            starts[c] = x
            x += widths[c] + COLUMN_GAP
        self.width = x - COLUMN_GAP + self.m
        for c, ns in cols.items():
            y = top + (tall - heights[c]) / 2
            for n in ns:
                n.x, n.y = starts[c], y
                n.w = widths[c]
                y += n.h + ROW_GAP
        self.tall = tall
        return top + tall

    # ---- drawing

    def build(self) -> Scene:
        scene, theme, model = self.scene, self.theme, self.model
        facts = self.facts
        floor = self._rough_width()
        total = max(self.limit or 0.0, floor) if self.limit else floor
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
        bottom = self._place(y + 12)
        low = bottom + 14.0 + 8.0 * sum(1 for e in self.edges if e.kind == "wait")
        top_back = y + 12 - 14.0
        self._draw_edges(bottom, top_back)
        self._draw_nodes()
        y = max(low, bottom) + 18
        y = self._footer(y, self.width - 2 * self.m)
        scene.meta["layout"] = "slurm-states"
        counts = ", ".join(f"{n.state} {len(n.members)}" for n in self.nodes)
        scene.desc = (
            f"State diagram of {model.title}: {counts}. Each edge is supported by a record"
            + (", synthetic" if facts.synthetic else "")
            + "."
        )
        scene.width = max(self.width, total if self.limit else 0.0)
        scene.height = y + 14
        return scene

    def _rough_width(self) -> float:
        for node in self.nodes:
            self._text(node)
        widths: dict[int, float] = {}
        for n in self.nodes:
            widths[n.column] = max(widths.get(n.column, 0.0), n.w)
        return sum(widths.values()) + COLUMN_GAP * (len(widths) - 1) + 2 * self.m

    def _reading(self, y: float, inner: float) -> float:
        facts = self.facts
        c = self.theme.colors
        day = facts.day()
        source = "from a run set" if facts.origin == "runs" else self._plan_source()
        text = (
            "Each node counts the jobs that are not arrays and the tasks of arrays that a record "
            "places in that state. "
            "An edge is drawn only where a record supports it. "
            + (f"Records of {day.isoformat()}" if day else "Records")
            + f", {source}."
        )
        zone = zone_sentence(facts.moments())
        if zone:
            text += f" {zone}"
        g = self.scene.group(role="reading")
        return paragraph(g, self.m, y, text, inner, size=SIZE["small"], fill=c.muted) - 4

    def _plan_source(self) -> str:
        sources = sorted({r.source for r in self.facts.reads})
        if sources == ["sacct-file"]:
            return "from a sacct file"
        if sources == ["sacct"]:
            return "from sacct"
        return "from the slurm annotations of a plan"

    def _draw_nodes(self) -> None:
        c = self.theme.colors
        for node in self.nodes:
            g = self.scene.group(role="node", title=node.state, data={"state": node.state})
            g.rect(node.x, node.y, node.w, node.h, fill=c.card, stroke=c.ink, sw=1.0, rx=6)
            y = node.y + PAD
            for i, (text, _) in enumerate(node.lines):
                x = node.x + PAD
                if i == 0:
                    y += BODY - 1
                    if node.shape:
                        status_mark(g, x + SHAPE_R, y - 4.0, node.shape, self.theme, r=SHAPE_R)
                        x += 2 * SHAPE_R + 4
                    g.text(x, y, text, size=BODY, fill=c.ink, family="mono", weight=600)
                    y += 4
                else:
                    y += 11.0
                    g.text(x, y, text, size=CAP, fill=c.ink, family="mono")
                    y += 3.0

    def _head(self, g: Canvas, x: float, y: float, angle: float) -> None:
        g.arrow_head(x, y, angle, fill=self.theme.colors.ink, size=7.0)

    def _draw_edges(self, bottom: float, top_back: float) -> None:
        g = self.scene.group(role="edges")
        by = {n.state: n for n in self.nodes}
        pending = by["PENDING"]
        running = by.get("RUNNING")
        finals = [n for n in self.nodes if n.column == 2]
        final_x = finals[0].x if finals else 0.0
        both = {
            e.target for e in self.edges if e.kind == "run" and e.target not in ("RUNNING",)
        } & {e.target for e in self.edges if e.kind == "wait"}
        bus = final_x - COLUMN_GAP / 2 - 6
        # PENDING to RUNNING
        if running is not None:
            self._line(g, pending.x + pending.w, pending.cy, running.x - 1, running.cy)
            self._head(g, running.x, running.cy, 0.0)
        # RUNNING to the final states, over one bus
        run_to = [
            by[e.target]
            for e in self.edges
            if e.kind == "run" and e.target in by and e.source == "RUNNING"
        ]
        if running is not None and run_to:
            ys = [n.cy - (5.0 if n.state in both else 0.0) for n in run_to]
            x0 = running.x + running.w
            for n, y in zip(run_to, ys, strict=True):
                self._wire(
                    g, [(x0, running.cy), (bus, running.cy), (bus, y), (n.x, y)], n.x, y, 0.0
                )
        # PENDING to a final state with no start: under the nodes, on its own bus
        wait = [e for e in self.edges if e.kind == "wait"]
        for i, e in enumerate(wait):
            n = by[e.target]
            level = bottom + 14.0 + 8.0 * i
            x_up = final_x - 12.0 + 4.0 * i
            y = n.cy + (5.0 if n.state in both else 0.0)
            x0 = pending.cx + 8.0 * i
            route = [
                (x0, pending.y + pending.h),
                (x0, level),
                (x_up, level),
                (x_up, y),
                (n.x, y),
            ]
            self._wire(g, route, n.x, y, 0.0)
        # REQUEUED back to PENDING, over the top
        for e in self.edges:
            if e.kind != "back":
                continue
            n = by[e.source]
            route = [
                (n.x + n.w, n.cy),
                (n.x + n.w + 12.0, n.cy),
                (n.x + n.w + 12.0, top_back),
                (pending.cx, top_back),
                (pending.cx, pending.y),
            ]
            self._wire(g, route, pending.cx, pending.y, math.pi / 2)

    def _wire(
        self, g: Canvas, route: list[tuple[float, float]], x: float, y: float, angle: float
    ) -> None:
        """Draw an orthogonal wire with rounded corners and its head at the last point."""
        d, _, _ = orthogonal_path(route, 7.0)
        g.path(d, stroke=self.theme.colors.ink, sw=1.0, cap="butt")
        self._head(g, x, y, angle)

    def _line(self, g: Canvas, x1: float, y1: float, x2: float, y2: float) -> None:
        g.line(x1, y1, x2 - 5.6, y2, stroke=self.theme.colors.ink, sw=1.0)

    # ---- footer

    def _footer(self, y: float, inner: float) -> float:
        facts = self.facts
        extra: list[str] = []
        if facts.synthetic and not says_records_synthetic(self.model):
            extra.append("The run records are synthetic.")
        reads = sorted({r.at.date().isoformat() for r in facts.reads if r.at})
        if reads and facts.origin == "plan":
            extra.append(f"Read {reads[-1]} from {self._plan_source().removeprefix('from ')}.")
        extra += [r.sentence for r in facts.reruns]
        extra.append(COMPLETING_NOTE)
        held = {n.state for n in self.nodes}
        absent = [s for s in DOCUMENTED if s not in held]
        extra.append("Slurm states not in these records: " + ", ".join(absent) + ".")
        extra.append(SOURCE_LINE)
        return footer(
            self.scene, self.model, self.theme, x=self.m, y=y, width=inner,
            detail="minimal", extra=extra,
        )  # fmt: skip
