"""A computation painted as a frieze: one glyph per meaning, always with a legend (experimental).

The layout reads the plan as ``metro`` does and draws every step as a glyph on one main line.
Sources stack at the left, written files close the line, footprints give the direction of flow
and a shape track under each step states every size by text and by dots. The glyphs are painted
by hand-like strokes from ``okasa.scene.painted``, seeded by the mark so that the figure is the
same in every run.
"""

from __future__ import annotations

import hashlib
import math
import random
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Any

from okasa._experimental import experimental
from okasa.layouts import Layout, register
from okasa.provenance import plan_for
from okasa.provenance.doctext import array_title, plan_without_guards
from okasa.provenance.gaps import KIND_WORDS
from okasa.provenance.model import DimSize, Output, PlanDocument, Step, producer_text
from okasa.scene import dimflow
from okasa.scene.painted import Point, Poly, disc, ink, path_data, resample, smooth, spiral
from okasa.scene.parts import (
    PRESET_HOOK,
    SIZE,
    footer,
    gap_block,
    plan_coverage,
    plan_gaps,
)
from okasa.scene.primitives import Canvas, Scene
from okasa.scene.text import text_width, wrap
from okasa.semantics.model import SemanticModel
from okasa.themes import Theme

MARGIN = 32.0
PAD = 24.0
INPUT_W = 208.0
TEXT_W = 156.0
UPSTREAM_W = 72.0
GUTTER = 40.0
STEP = 176.0
G = 56.0
SOURCE_G = 40.0
LEGEND_G = 32.0
LABEL_GAP = 12.0
ROW_GAP = 40.0
MAX_WIDTH = 1600.0
MIN_WIDTH = 480.0
LANE_STEP = 10.0
MAX_LANES = 4
ENTRY = (-8.0, 0.0, 8.0, 16.0)
LINE_W = 2.5
CELL_W = 232.0
CELL_H = 48.0
MAX_DOTS = 10

SUBTITLE = (
    "EXPERIMENTAL · A computation painted as a frieze. "
    "Each glyph has one meaning, given in the legend."
)
HEADING = "Legend · one glyph, one meaning"
DOTS_SENTENCE = (
    "Dots: one dot per order of magnitude, counted as the digits of the size. "
    "The exact size is printed beside them."
)
DOTS_UNKNOWN = "An unknown size prints ? and has no dots."
FOOTPRINT_SENTENCE = (
    "Footprints mark the direction of flow. Their toes point to the step that reads."
)
MUISCA_SENTENCE = (
    "Glyphs are drawn freely in the manner of altiplano rock paintings. "
    "Their meanings belong to this diagram and make no claim about Muisca symbolism."
)
SCALE_SENTENCE = "Dots count orders of magnitude. Glyph size and position carry no size."

#: The glyphs of the figure, in the order of the legend: key, name, meaning.
LEGEND: dict[str, tuple[str, str]] = {
    "rings": ("data source", "an array the run reads"),
    "toad": ("shape kept", "values change, dimensions do not"),
    "ladder": ("regroup", "a mapping moves one dimension into another"),
    "spiral": ("reduction", "a dimension is consumed"),
    "comb": ("selection", "some labels of a dimension are kept"),
    "rays": ("new dimension", "the step adds a dimension, new or taken from another input"),
    "coupled": (
        "coupled",
        "an output cell may depend on every input cell along the named dimensions",
    ),
    "stone": ("not stated", "the plan does not say how dimensions change"),
    "rhombs": ("output", "an array written to a file"),
    "incomplete": (
        "incomplete",
        "a gap touches this step. A faded toad alone is a step the plan does not describe",
    ),
    "footprints": ("flow", "toes point to the step that reads"),
    "dots": ("size", "one dot per order of magnitude, the exact size beside"),
}
_NUMBER_WORDS = (
    "no",
    "one",
    "two",
    "three",
    "four",
    "five",
    "six",
    "seven",
    "eight",
    "nine",
    "ten",
)

Seg = tuple[float, float, float, float]


# ------------------------------------------------------------------ painting


def _rng(mark: str, glyph: str) -> random.Random:
    """The generator of a mark: the first 8 bytes of SHA-256 of its key, read big-endian."""
    digest = hashlib.sha256(f"rupestre|{mark}|{glyph}".encode()).digest()
    return random.Random(int.from_bytes(digest[:8], "big"))


def _line(pts: list[Point], w: float, rng: random.Random, jitter: float) -> Poly:
    return ink(resample(pts, 1.5), w, rng, jitter=jitter, wvar=0.14)


def _oval(cx: float, cy: float, rx: float, ry: float, a0: float) -> list[Point]:
    """A closed line that starts at a seeded angle and runs 2 pi + 0.35 rad."""
    n = max(24, int(2 * math.pi * max(rx, ry) / 1.5))
    span = 2 * math.pi + 0.35
    return [
        (cx + rx * math.cos(a0 + span * k / n), cy + ry * math.sin(a0 + span * k / n))
        for k in range(n + 1)
    ]


def _stone_points(cx: float, cy: float, u: float, rng: random.Random) -> list[Point]:
    radii = [rng.uniform(19, 23) * u for _ in range(7)]
    t0 = rng.uniform(0, 2 * math.pi)
    n = max(60, int(2 * math.pi * 23 * u * 1.1 / 1.5))
    span = 2 * math.pi + 0.35
    out: list[Point] = []
    for k in range(n + 1):
        t = t0 + span * k / n
        f = (t % (2 * math.pi)) / (2 * math.pi) * 7
        i = int(f) % 7
        a = f - int(f)
        a = a * a * (3 - 2 * a)
        r = radii[i] * (1 - a) + radii[(i + 1) % 7] * a
        out.append((cx + r * math.cos(t) * 1.08, cy + r * math.sin(t) * 0.9))
    return out


def _rhomb_points(cx: float, cy: float, r: float, start: int) -> list[Point]:
    corners = [(cx, cy - r), (cx + r, cy), (cx, cy + r), (cx - r, cy)]
    pts = [corners[(start + k) % 4] for k in range(5)]
    a, b = pts[0], pts[1]
    pts.append((a[0] + (b[0] - a[0]) * 0.15, a[1] + (b[1] - a[1]) * 0.15))
    return pts


def _paint_rings(cx: float, cy: float, u: float, w: float, rng: random.Random) -> list[Poly]:
    j = 0.7 * u
    out = [
        _line(_oval(cx, cy, r * u, r * u, rng.uniform(0, 2 * math.pi)), w, rng, j)
        for r in (8, 16, 24)
    ]
    out.append(disc((cx, cy), 3.2 * u))
    return out


def _paint_toad(cx: float, cy: float, u: float, w: float, rng: random.Random) -> list[Poly]:
    j = 0.7 * u

    def at(x: float, y: float) -> Point:
        return (cx + x * u, cy + y * u)

    body = _oval(cx, cy + 2 * u, 9.5 * u, 12 * u, rng.uniform(0, 2 * math.pi))
    out = [_line(body, w, rng, j), disc(at(0, 3), 2.6 * u)]
    out.append(_line(smooth([at(-6, -10), at(0, -17), at(6, -10)], 1.0), w, rng, j))
    for sx in (-1, 1):
        for a, b, c in (((9, -5), (19, -10), (22, -20)), ((9, 9), (20, 15), (23, 25))):
            sh, el, hd = at(sx * a[0], a[1]), at(sx * b[0], b[1]), at(sx * c[0], c[1])
            out.append(_line([sh, el, hd], w, rng, j))
            base = math.atan2(hd[1] - el[1], hd[0] - el[0])
            for spread in (-42, 0, 42):
                t = base + math.radians(spread)
                tip = (hd[0] + 4.2 * u * math.cos(t), hd[1] + 4.2 * u * math.sin(t))
                out.append(_line([hd, tip], w * 0.7, rng, 0.15 * u))
    return out


def _paint_ladder(cx: float, cy: float, u: float, w: float, rng: random.Random) -> list[Poly]:
    j = 0.7 * u

    def at(x: float, y: float) -> Point:
        return (cx + x * u, cy + y * u)

    out = [
        _line([at(-12, -24), at(-12, 24)], w, rng, j),
        _line([at(12, -24), at(12, 24)], w, rng, j),
    ]
    for y in (-16, -5, 6, 17):
        out.append(_line([at(-12, y - 2.5), at(12, y + 2.5)], w, rng, j))
    return out


def _paint_spiral(cx: float, cy: float, u: float, w: float, rng: random.Random) -> list[Poly]:
    pts = spiral(3.0 * u, 23 * u, 7.5 * u, math.pi, 1.5)
    pts = [(cx + x, cy + y) for x, y in pts][::-1]  # the outer end first, on the left
    return [_line(pts, w, rng, 0.7 * u), disc((cx, cy), 3.0 * u)]


def _paint_comb(cx: float, cy: float, u: float, w: float, rng: random.Random) -> list[Poly]:
    j = 0.7 * u

    def at(x: float, y: float) -> Point:
        return (cx + x * u, cy + y * u)

    out = [_line([at(-21, -18), at(21, -18)], w, rng, j)]
    for i, x in enumerate((-18, -9, 0, 9, 18)):
        out.append(_line([at(x, -18), at(x, 20 if i % 2 == 0 else 0)], w, rng, j))
    return out


def _paint_rays(cx: float, cy: float, u: float, w: float, rng: random.Random) -> list[Poly]:
    out = [disc((cx, cy), 4.5 * u)]
    for k in range(8):
        t = math.radians(22.5 + 45 * k)
        a = (cx + 10 * u * math.cos(t), cy + 10 * u * math.sin(t))
        b = (cx + 23 * u * math.cos(t), cy + 23 * u * math.sin(t))
        out.append(_line([a, b], w, rng, 0.7 * u))
    return out


def _paint_stone(cx: float, cy: float, u: float, w: float, rng: random.Random) -> list[Poly]:
    return [_line(_stone_points(cx, cy, u, rng), w, rng, 0.7 * u)]


def _paint_coupled(cx: float, cy: float, u: float, w: float, rng: random.Random) -> list[Poly]:
    out = _paint_stone(cx, cy, u, w, rng)
    zig = [(-13, 0), (-8, -7), (-3, 7), (3, -7), (8, 7), (13, 0)]
    out.append(_line([(cx + x * u, cy + y * u) for x, y in zig], w * 0.8, rng, 0.2 * u))
    return out


def _paint_rhombs(cx: float, cy: float, u: float, w: float, rng: random.Random) -> list[Poly]:
    out = [
        _line(_rhomb_points(cx, cy, r * u, rng.randrange(4)), w, rng, 0.7 * u) for r in (8, 16, 24)
    ]
    out.append(disc((cx, cy), 2.6 * u))
    return out


_PAINTERS = {
    "rings": _paint_rings,
    "toad": _paint_toad,
    "ladder": _paint_ladder,
    "spiral": _paint_spiral,
    "comb": _paint_comb,
    "rays": _paint_rays,
    "coupled": _paint_coupled,
    "stone": _paint_stone,
    "rhombs": _paint_rhombs,
}


def paint(mark: str, glyph: str, cx: float, cy: float, size: float) -> str:
    """The path data of one glyph in a box of ``size`` px, seeded by the mark and the glyph."""
    u = size / 56.0
    w = max(1.5, 3.0 * u)
    return path_data(_PAINTERS[glyph](cx, cy, u, w, _rng(mark, glyph)), 0.12)


def _rounded(points: list[Point], radius: float = 10.0) -> list[Point]:
    """The polyline with each corner turned over a radius, as a sampled curve."""
    if len(points) < 3:
        return list(points)
    out = [points[0]]
    for i in range(1, len(points) - 1):
        a, p, b = points[i - 1], points[i], points[i + 1]
        la, lb = math.dist(a, p), math.dist(p, b)
        r = min(radius, la / 2, lb / 2)
        if r < 1e-6:
            out.append(p)
            continue
        s = (p[0] + (a[0] - p[0]) * r / la, p[1] + (a[1] - p[1]) * r / la)
        e = (p[0] + (b[0] - p[0]) * r / lb, p[1] + (b[1] - p[1]) * r / lb)
        for k in range(7):
            t = k / 6
            x = (1 - t) ** 2 * s[0] + 2 * (1 - t) * t * p[0] + t * t * e[0]
            y = (1 - t) ** 2 * s[1] + 2 * (1 - t) * t * p[1] + t * t * e[1]
            out.append((x, y))
    out.append(points[-1])
    return out


def painted_line(mark: str, points: list[Point]) -> str:
    """The path data of a painted line through ``points``, corners turned over 10 px."""
    curve = resample(_rounded(points), 1.5)
    return path_data([ink(curve, LINE_W, _rng(mark, "line"), jitter=0.9, wvar=0.14)], 0.12)


# ------------------------------------------------------------------ facts of the plan


@dataclass
class _Mark:
    """One drawn mark: a source, a step, a written file or the mark of steps before the tool."""

    id: str
    kind: str  # source, step, rhomb, upstream
    step: Step
    glyph: str
    number: str = ""
    title: str = ""
    subs: list[tuple[str, str]] = field(default_factory=list)  # (style, text)
    incomplete: list[str] = field(default_factory=list)
    also: list[str] = field(default_factory=list)
    faded: bool = False
    undescribed: bool = False
    output: Output | None = None
    blocks: list[tuple[str | None, list[tuple[str, int, str]]]] = field(default_factory=list)
    row: int = 0
    col: int = 0
    q: int = 0  # position on the main line
    low: bool = True  # narrow: the lowest block of its column, the one that has the line
    block_top: float = 0.0
    upstream: _Mark | None = None  # the mark of steps before the tool, for a source


@dataclass
class _Run:
    """A painted line between two marks, in row coordinates: x from the first column's left."""

    id: str
    src: _Mark
    dst: _Mark
    kind: str  # straight, rise, step
    lane: int = -1
    x_src: float = 0.0
    x_dst: float = 0.0


@dataclass
class _Row:
    index: int
    marks: list[_Mark] = field(default_factory=list)
    sources: list[_Mark] = field(default_factory=list)
    runs: list[_Run] = field(default_factory=list)
    lanes: int = 0  # lanes used under the glyphs
    above: int = 0  # lanes used above the glyphs, in narrow mode
    segs: list[Seg] = field(default_factory=list)
    breaks: bool = False  # the first step reads the last step of the row before
    top: float = 0.0
    y_line: float = 0.0
    bottom: float = 0.0
    rings_y: float = 0.0  # narrow: centre of the rings of the band
    glyph_top: float = 0.0
    band: float = 0.0  # narrow: height of the band of sources


def _dims(output: Output | None) -> list[DimSize]:
    return list(output.dims) if output is not None else []


def _clean(text: str) -> str:
    return " ".join(text.split())


def _file_name(file: str) -> str:
    return PurePosixPath(file).name


def _dims_key(output: Output) -> list[tuple[str, int | None, str]]:
    return [(d.name, d.size, d.size_text) for d in output.dims]


def _track(outputs: list[Output]) -> list[tuple[str | None, list[tuple[str, int, str]]]]:
    """The rows of a shape track: name, dots and size text for each dimension of each output."""

    def rows(output: Output) -> list[tuple[str, int, str]]:
        out = []
        for d in output.dims:
            dots = min(MAX_DOTS, len(str(d.size))) if d.size else 0
            out.append((d.name, dots, d.size_text))
        return out

    if not outputs:
        return []
    if all(_dims_key(o) == _dims_key(outputs[0]) for o in outputs):
        return [(None, rows(outputs[0]))]
    return [(o.name, rows(o)) for o in outputs]


def _list(words: list[str]) -> str:
    return ", ".join(words)


class _Reading:
    """What the layout reads from a plan: marks, positions and reads."""

    def __init__(self, plan: PlanDocument, detail: str) -> None:
        self.plan = plan
        self.full = detail == "full"
        self.producers = dimflow.producers(plan)
        self.sources: list[_Mark] = []
        self.positions: list[_Mark] = []
        self.pos_of: dict[str, int] = {}
        ids = {s.id for s in plan.steps}
        kinds: dict[str, list[str]] = {}
        for gap in plan.gaps:
            if gap.step in ids and gap.step is not None:
                found = kinds.setdefault(gap.step, [])
                if gap.kind not in found:
                    found.append(gap.kind)
        for step in plan.steps:
            gaps = kinds.get(step.id, [])
            if step.op == "load":
                self.sources.append(self._source(step, gaps))
                continue
            if "upstream" in gaps:
                self.positions.append(self._upstream(step))
            self.pos_of[step.id] = len(self.positions)
            self.positions.append(self._step(step, gaps))
            for output in step.outputs:
                if output.file:
                    self.positions.append(self._rhomb(step, output))
        self.reads: dict[str, list[Step]] = {}
        for step in plan.steps:
            if step.op == "load":
                continue
            made: list[Step] = []
            for name in step.inputs:
                maker = self.producers.get(name)
                if maker is not None and maker is not step and maker not in made:
                    made.append(maker)
            self.reads[step.id] = made
        self.main: dict[str, Step | None] = {
            s.id: self.producers.get(self._main_name(s) or "") for s in plan.steps if s.op != "load"
        }

    def _array(self, name: str) -> Output | None:
        maker = self.producers.get(name)
        return next((o for o in maker.outputs if o.name == name), None) if maker else None

    def _main_name(self, step: Step) -> str | None:
        """The input the output keeps: the one whose dimensions differ least from the output."""
        out = {d.name for o in step.outputs for d in o.dims}
        sizes = {d.name: d.size for o in step.outputs for d in o.dims}
        best: tuple[int, int, int] | None = None
        pick: str | None = None
        for i, name in enumerate(step.inputs):
            array = self._array(name)
            if array is None:
                continue
            apart = sum(
                abs(d.size - got)
                for d in array.dims
                if d.size is not None and (got := sizes.get(d.name)) is not None
            )
            score = (len({d.name for d in array.dims} ^ out), apart, i)
            if best is None or score < best:
                best, pick = score, name
        return pick

    # -------------------------------------------------------------- marks

    def _incomplete(self, gaps: list[str]) -> list[str]:
        return [f"INCOMPLETE · {KIND_WORDS.get(k, k)}" for k in gaps if k != "upstream"]

    def _faded(self, step: Step, gaps: list[str]) -> tuple[bool, bool]:
        other = [k for k in gaps if k != "upstream"]
        return bool(other), "unknown-op" in other

    def _source(self, step: Step, gaps: list[str]) -> _Mark:
        output = step.outputs[0] if step.outputs else None
        name = output.name if output else step.id
        faded, _undescribed = self._faded(step, gaps)
        mark = _Mark(
            step.id,
            "source",
            step,
            "rings",
            number=step.number,
            title=array_title(self.plan, name) if output else step.title.split(" · ")[0],
            faded=faded,
            undescribed=False,
            output=output,
            blocks=_track(list(step.outputs)),
        )
        if output is not None and output.file:
            mark.subs.append(("mono", _file_name(output.file)))
        else:
            mark.subs.append(("cap", "file not stated"))
        if self.full:
            mark.subs.extend(("cap", producer_text(p)) for p in step.produced_by)
        mark.incomplete = self._incomplete(gaps)
        if "upstream" in gaps:
            mark.upstream = self._upstream(step)
        return mark

    def _upstream(self, step: Step) -> _Mark:
        mark = _Mark(
            f"{step.id}:upstream",
            "upstream",
            step,
            "toad",
            title="Not described",
            faded=True,
            undescribed=True,
        )
        mark.incomplete = [f"INCOMPLETE · {KIND_WORDS['upstream']}"]
        return mark

    def _rhomb(self, step: Step, output: Output) -> _Mark:
        return _Mark(
            f"{step.id}>{output.name}",
            "rhomb",
            step,
            "rhombs",
            title=array_title(self.plan, output.name),
            subs=[("mono", _file_name(output.file or ""))],
            output=output,
        )

    def _step(self, step: Step, gaps: list[str]) -> _Mark:
        glyph, own, lays = self._glyph(step)
        faded, undescribed = self._faded(step, gaps)
        if "unknown-op" in gaps:
            glyph = "toad"
        mark = _Mark(
            step.id,
            "step",
            step,
            glyph,
            number=step.number,
            title=step.title.split(" · ")[0].strip() or step.title,
            faded=faded,
            undescribed=undescribed,
            blocks=_track(list(step.outputs)),
        )
        mark.subs = [("cap", t) for t in own]
        if lays:
            mark.subs.append(("lays", "lays over " + _list(lays)))
        if len(step.outputs) > 1 and len(mark.blocks) == 1:
            mark.subs.append(
                ("cap", f"{len(step.outputs)} arrays: {_list([o.name for o in step.outputs])}")
            )
        mark.incomplete = self._incomplete(gaps)
        return mark

    def _glyph(self, step: Step) -> tuple[str, list[str], list[str]]:
        """The glyph of a step by the rules of section 3.2, its change lines and broadcasts.

        Changes are read against the main input, the one that is drawn as the line."""
        plan = self.plan
        main = self._main_name(step)
        seen = step
        if main is not None:
            order = [main] + [n for n in step.inputs if n != main]
            seen = step.model_copy(update={"inputs": order})
        entries = dimflow.changes(seen, plan, spine=[])
        empty = not entries
        lays = [t.dim for t in step.transform if str(t.kind) == "broadcast"]
        entries = [e for e in entries if e.dim not in lays]
        entries = self._joined_labels(step, entries)
        kinds = {e.kind for e in entries}

        def dims(*of: str) -> list[str]:
            return [e.dim for e in entries if e.kind in of and e.dim]

        lines: list[str] = []
        if "couples" in kinds:
            lines.extend(e.words for e in entries if e.kind == "couples")
        if empty:
            lines.append("not stated: no known input")
        elif kinds & {"unstated", "resized"}:
            lines.append("not stated: " + _list(dims("unstated", "resized")))
        if "replaced" in kinds:
            lines.append(_list([e.words for e in entries if e.kind == "replaced"]))
        if kinds & {"reduced", "removed"}:
            lines.append("reduces " + _list(dims("reduced", "removed")))
        picked = [e.words.removeprefix("⊂ ") for e in entries if e.kind == "subset"]
        if picked:
            lines.append("selects " + _list(picked))
        if "chosen" in kinds:
            lines.append("picks one label of " + _list(dims("chosen")))
        if "introduced" in kinds:
            lines.append("adds " + _list(dims("introduced")))
        renames = [f"{e.dim} to {e.into}" for e in entries if e.kind == "renamed"]
        if renames:
            lines.append("renames " + _list(renames))
        if "joins" in kinds:
            lines.append("joins " + _list(dims("joins")))
        if kinds == {"none"} and not lines:
            lines.append("no dimension changes")
        if empty or "couples" in kinds:
            glyph = "coupled" if "couples" in kinds else "stone"
        elif kinds & {"unstated", "resized"}:
            glyph = "stone"
        elif "replaced" in kinds:
            glyph = "ladder"
        elif kinds & {"reduced", "removed"}:
            glyph = "spiral"
        elif kinds & {"subset", "chosen"}:
            glyph = "comb"
        elif kinds & {"introduced", "joins"}:
            glyph = "rays"
        else:
            glyph = "toad"
        return glyph, lines, lays

    def _joined_labels(self, step: Step, entries: list[dimflow.Change]) -> list[dimflow.Change]:
        """A selection whose output has more labels than any input is a join, not a selection."""
        sizes: dict[str, int] = {}
        for name in step.inputs:
            for d in _dims(self._array(name)):
                if d.size is not None:
                    sizes[d.name] = max(sizes.get(d.name, 0), d.size)
        out = []
        for e in entries:
            more = e.size is not None and e.dim in sizes and e.size > sizes[e.dim]
            if e.kind == "subset" and more and e.dim:
                out.append(dimflow.Change("joins", e.dim))
            else:
                out.append(e)
        return out

    # -------------------------------------------------------------- also reads

    def first_reader(self, source: _Mark) -> int | None:
        """Position of the first step that reads the array of a source."""
        made = {o.name for o in source.step.outputs}
        found = [
            self.pos_of[s.id]
            for s in self.plan.steps
            if s.op != "load" and made & set(s.inputs) and s.id in self.pos_of
        ]
        return min(found) if found else None


# ------------------------------------------------------------------ text and tracks


def _title_lines(number: str, title: str, width: float) -> list[str]:
    """The title wrapped to ``width``. The first line leaves room for the number."""
    title = _clean(title)
    if not title:
        return []
    shift = text_width(number, SIZE["small"], "mono") + 4 if number else 0.0
    first = wrap(title, max(40.0, width - shift), SIZE["label"], "sans", 600)
    if len(first) <= 1:
        return first
    rest = title[len(first[0]) :].lstrip()
    return [first[0], *wrap(rest, width, SIZE["label"], "sans", 600)]


def _sub_lines(subs: list[tuple[str, str]], width: float) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for style, text in subs:
        family = "mono" if style == "mono" else "sans"
        weight = 600 if style == "inc" else 400
        out.extend((style, part) for part in wrap(text, width, SIZE["small"], family, weight))
    return out


def _row_lines(name: str, size: str, dots: int, width: float, name_w: float) -> int:
    need = name_w + dots * 7.5 + (8 if dots >= MAX_DOTS else 0) + 6
    if need + text_width(size, SIZE["small"], "mono") <= width:
        return 1
    return 1 if len(size) <= 5 and dots == 0 else 2  # a short size never wraps


def _track_height(
    blocks: list[tuple[str | None, list[tuple[str, int, str]]]], width: float
) -> float:
    total = 0.0
    for header, rows in blocks:
        total += 16.0 if header else 0.0
        name_w = max((text_width(n, SIZE["small"], "mono") for n, _, _ in rows), default=0.0) + 8
        for name, dots, size in rows:
            total += 16.0 + (14.0 if _row_lines(name, size, dots, width, name_w) == 2 else 0.0)
    return total


# ------------------------------------------------------------------ the layout


@register("rupestre")
class Rupestre(Layout):
    """Rock painting (experimental): a computation as a painted frieze, one glyph per meaning."""

    supports = {"flow"}
    tracks = False
    draws_nodes = False  # a figure derived from the plan: steps, not the nodes of the spec
    options = {"per_row": 7}

    def build(self, model: SemanticModel, *, detail: str, theme: Theme) -> Scene:
        experimental("rupestre")
        per_row = int(self.opt["per_row"])
        if not 2 <= per_row <= 12:
            raise ValueError(f"rupestre: per_row must be from 2 to 12, not {per_row}")
        plan = plan_without_guards(plan_for(model, declared=True))  # declared sizes are facts
        return _Frieze(model, plan, detail, theme, per_row, self.width).scene


class _Frieze:
    """The geometry and the drawing of one figure."""

    def __init__(
        self,
        model: SemanticModel,
        plan: PlanDocument,
        detail: str,
        theme: Theme,
        per_row: int,
        limit: float | None,
    ) -> None:
        self.model, self.plan, self.detail, self.theme = model, plan, detail, theme
        self.full = detail == "full"
        self.p = theme.rupestre
        # the shared footer and gap block take the text colours of the paint
        self.ptheme = theme.model_copy(
            update={
                "colors": theme.colors.model_copy(
                    update={"muted": theme.rupestre.muted, "ink": theme.rupestre.ink}
                )
            }
        )
        self.read = _Reading(plan, detail)
        self.rows: list[_Row] = []
        self.prints: list[tuple[float, float, float, bool]] = []  # heel x, y, ... drawn later
        self.facts: dict[str, Any] = {}
        self.upstream_w = (
            UPSTREAM_W if any(s.upstream is not None for s in self.read.sources) else 0.0
        )
        self.input_w = INPUT_W + self.upstream_w
        want = min(limit if limit else MAX_WIDTH, MAX_WIDTH)
        want = max(want, MIN_WIDTH)
        n = max(1, len(self.read.positions))
        fit = int((want - 2 * MARGIN - 2 * PAD - self.input_w - GUTTER) // STEP)
        self.narrow = fit < 3
        cols = max(1, int((want - 2 * MARGIN - 2 * PAD) // STEP)) if self.narrow else max(1, fit)
        self.cols = max(1, min(per_row, n, cols))
        self.step = STEP
        if self.narrow:
            self.step = min(1.3 * STEP, (want - 2 * MARGIN - 2 * PAD) / self.cols)
        self.total = self._width()
        self.scene = Scene(theme=theme, title=model.title, desc=self._desc(), background=None)
        self._arrange()
        self._draw()

    # -------------------------------------------------------------- numbers

    def _width(self) -> float:
        if self.narrow:
            return max(MIN_WIDTH, 2 * MARGIN + 2 * PAD + self.cols * self.step)
        return max(MIN_WIDTH, 2 * MARGIN + 2 * PAD + self.input_w + GUTTER + self.cols * STEP)

    def _desc(self) -> str:
        steps = len(self.read.positions)
        return (
            f"A frieze of {len(self.read.sources)} sources and {steps} marks. "
            "Each glyph has one meaning, given in the legend. Experimental."
        )

    @property
    def inner_left(self) -> float:
        return MARGIN + PAD

    @property
    def x_steps(self) -> float:
        return self.inner_left if self.narrow else self.inner_left + self.input_w + GUTTER

    def cx(self, col: int) -> float:
        return self.x_steps + self.step * (col + 0.5)

    # -------------------------------------------------------------- arrangement

    def _arrange(self) -> None:
        read, cols = self.read, self.cols
        nrows = max(1, math.ceil(len(read.positions) / cols))
        self.rows = [_Row(i) for i in range(nrows)]
        for q, mark in enumerate(read.positions):
            mark.q = q
            mark.row, mark.col = divmod(q, cols)
            self.rows[mark.row].marks.append(mark)
        first: dict[str, int | None] = {}
        for s in read.sources:
            first[s.id] = read.first_reader(s)
            reader = first[s.id]
            s.row = (reader // cols) if reader is not None else 0
            self.rows[s.row].sources.append(s)
        self.first = first
        for row in self.rows:
            row.sources.sort(
                key=lambda s: (
                    (first[s.id] % cols) if first[s.id] is not None else cols,  # type: ignore[operator]
                    read.sources.index(s),
                )
            )
            self._breaks(row)
        if self.narrow:
            self._assign_columns()
        self.also: dict[str, list[str]] = {}
        for row in self.rows:
            self._source_runs(row)
        for row in self.rows:
            self._step_runs(row)
        for mark in read.positions:
            mark.also = self.also.get(mark.id, [])

    def _breaks(self, row: _Row) -> None:
        if row.index == 0 or not row.marks:
            return
        head = row.marks[0]
        before = self.read.positions[row.index * self.cols - 1]
        row.breaks = (
            head.kind == "step"
            and before.kind == "step"
            and before.step is self.read.main.get(head.id)
        )

    def _note_also(self, reader: _Mark, number: str) -> None:
        found = self.also.setdefault(reader.id, [])
        if number not in found:
            found.append(number)

    # lane bookkeeping: segments are (x0, y0, x1, y1) in row coordinates, y from the main line

    @staticmethod
    def _hits(a: Seg, b: Seg) -> bool:
        ah, bh = a[1] == a[3], b[1] == b[3]
        if ah == bh:  # parallel: they clash when they share the line and overlap
            if ah and abs(a[1] - b[1]) < 4:
                return min(a[0], a[2]) - 10 < max(b[0], b[2]) and max(a[0], a[2]) + 10 > min(
                    b[0], b[2]
                )
            if not ah and abs(a[0] - b[0]) < 4:
                return min(a[1], a[3]) - 3 < max(b[1], b[3]) and max(a[1], a[3]) + 3 > min(
                    b[1], b[3]
                )
            return False
        h, v = (a, b) if ah else (b, a)
        return (
            min(h[0], h[2]) - 3 < v[0] < max(h[0], h[2]) + 3
            and min(v[1], v[3]) - 3 < h[1] < max(v[1], v[3]) + 3
        )

    def _free(self, row: _Row, segs: list[Seg]) -> bool:
        return not any(self._hits(s, t) for s in segs for t in row.segs)

    def _entry(
        self, taken: dict[str, list[float]], mark: _Mark, prefer: tuple[float, ...]
    ) -> float | None:
        used = taken.setdefault(mark.id, [])
        for off in prefer:
            if off not in used:
                used.append(off)
                return off
        return None

    def _source_runs(self, row: _Row) -> None:
        read = self.read
        taken: dict[str, list[float]] = getattr(self, "_taken", {})
        self._taken = taken
        # vertical stack of the source blocks, relative to the main line (wide mode)
        rel = -22.0
        rises = 0
        for i, source in enumerate(row.sources):
            q = self.first[source.id]
            number = source.number
            height = self._source_height(source)
            cy = rel + 22.0 if not self.narrow else -108.0
            rel += height + 24.0
            if q is None:
                continue
            reader = read.positions[q]
            for later in read.plan.steps:
                if later.op == "load" or later.id not in read.pos_of:
                    continue
                other = read.positions[read.pos_of[later.id]]
                if other is not reader and {o.name for o in source.step.outputs} & set(
                    later.inputs
                ):
                    self._note_also(other, number)
            if self.narrow:
                self._narrow_run(row, source, reader, taken)
                continue
            straight = i == 0 and reader.col == 0 and not row.breaks
            x_end = self.cx(reader.col) - self.x_steps
            if straight:
                row.segs.append((-GUTTER - 22.0, 0.0, x_end - G / 2 - 2, 0.0))
                row.runs.append(_Run(f"{source.id}>{reader.id}", source, reader, "straight"))
                continue
            placed = self._lane_route(row, source, reader, cy, rises, taken)
            if placed:
                rises += 1
            else:
                self._note_also(reader, number)

    def _lane_route(
        self,
        row: _Row,
        source: _Mark,
        reader: _Mark,
        cy: float,
        rises: int,
        taken: dict[str, list[float]],
    ) -> bool:
        x_rise = -GUTTER + 12.0 + LANE_STEP * rises
        off = self._peek(taken, reader, ENTRY)
        if off is None:
            return False
        x_end = self.cx(reader.col) - self.x_steps + off
        for k in range(MAX_LANES):
            ly = 40.0 + LANE_STEP * k
            segs: list[Seg] = [
                (-GUTTER - 22.0, cy, x_rise, cy),
                (x_rise, cy, x_rise, ly),
                (x_rise, ly, x_end, ly),
                (x_end, ly, x_end, G / 2 + 2),
            ]
            if self._free(row, segs):
                row.segs.extend(segs)
                self._entry(taken, reader, (off,))
                run = _Run(f"{source.id}>{reader.id}", source, reader, "rise", k, x_rise, x_end)
                row.runs.append(run)
                row.lanes = max(row.lanes, k + 1)
                return True
        return False

    def _peek(
        self, taken: dict[str, list[float]], mark: _Mark, prefer: tuple[float, ...]
    ) -> float | None:
        used = taken.get(mark.id, [])
        return next((o for o in prefer if o not in used), None)

    def _narrow_run(
        self, row: _Row, source: _Mark, reader: _Mark, taken: dict[str, list[float]]
    ) -> None:
        if not source.low:
            self._note_also(reader, source.number)
            return
        x_src = self.cx(source.col) - self.x_steps
        rings = -28.0 - 44.0 - 10.0 * MAX_LANES - 20.0
        if source.col == reader.col:
            off = self._peek(taken, reader, (0.0, -8.0, 8.0, 16.0))
            if off is not None:
                x = x_src + off
                seg = (x, rings + 22.0, x, -G / 2 - 2)
                if self._free(row, [seg]):
                    row.segs.append(seg)
                    self._entry(taken, reader, (off,))
                    row.runs.append(
                        _Run(f"{source.id}>{reader.id}", source, reader, "straight", -1, x_src, x)
                    )
                    return
        off = self._peek(taken, reader, (-8.0, 0.0, 8.0, 16.0))
        if off is not None:
            x_end = self.cx(reader.col) - self.x_steps + off
            for k in range(MAX_LANES):
                ly = -40.0 - LANE_STEP * k
                segs: list[Seg] = [
                    (x_src, rings + 22.0, x_src, ly),
                    (x_src, ly, x_end, ly),
                    (x_end, ly, x_end, -G / 2 - 2),
                ]
                if self._free(row, segs):
                    row.segs.extend(segs)
                    self._entry(taken, reader, (off,))
                    row.runs.append(
                        _Run(f"{source.id}>{reader.id}", source, reader, "rise", k, x_src, x_end)
                    )
                    row.above = max(row.above, k + 1)
                    return
        self._note_also(reader, source.number)

    def _step_runs(self, row: _Row) -> None:
        read, cols = self.read, self.cols
        taken: dict[str, list[float]] = self._taken
        deps: dict[str, int] = {}
        order: list[tuple[_Mark, Step]] = []
        for mark in row.marks:
            if mark.kind != "step":
                continue
            for maker in read.reads.get(mark.id, []):
                order.append((mark, maker))
        order.sort(key=lambda t: (read.pos_of.get(t[1].id, -1), t[0].col))
        for reader, maker in order:
            if maker.id not in read.pos_of:  # a source: its first reader has the line
                continue
            p, q = read.pos_of[maker.id], read.pos_of[reader.id]
            if maker is read.main.get(reader.id):
                if q - p == 1 and p // cols == q // cols:
                    continue  # footprints
                if q - p == 1 and reader.col == 0:
                    continue  # row break
            if p // cols != q // cols:
                self._note_also(reader, maker.number)
                continue
            if not self._step_lane(row, read.positions[p], reader, taken, deps):
                self._note_also(reader, maker.number)

    def _step_lane(
        self,
        row: _Row,
        maker: _Mark,
        reader: _Mark,
        taken: dict[str, list[float]],
        deps: dict[str, int],
    ) -> bool:
        off = self._peek(taken, reader, ENTRY)
        if off is None:
            return False
        n = deps.get(maker.id, 0)
        x0 = self.cx(maker.col) - self.x_steps + (30.0, 36.0)[min(n, 1)]
        x1 = self.cx(reader.col) - self.x_steps + off
        for k in range(MAX_LANES):
            ly = 40.0 + LANE_STEP * k
            segs: list[Seg] = [
                (x0, G / 2 + 2, x0, ly),
                (x0, ly, x1, ly),
                (x1, ly, x1, G / 2 + 2),
            ]
            if self._free(row, segs):
                row.segs.extend(segs)
                self._entry(taken, reader, (off,))
                deps[maker.id] = n + 1
                row.runs.append(_Run(f"{maker.id}>{reader.id}", maker, reader, "step", k, x0, x1))
                row.lanes = max(row.lanes, k + 1)
                return True
        return False

    # -------------------------------------------------------------- heights

    def _source_subs(self, source: _Mark) -> list[tuple[str, str]]:
        subs = list(source.subs)
        if not self.full:
            subs = subs[:1]
        subs.extend(("inc", t) for t in source.incomplete)
        return subs

    def _source_lines(self, source: _Mark, width: float) -> tuple[list[str], list[tuple[str, str]]]:
        titles = _title_lines(source.number, source.title, width)
        return titles, _sub_lines(self._source_subs(source), width)

    def _source_height(self, source: _Mark) -> float:
        width = TEXT_W if not self.narrow else STEP - 16.0
        titles, subs = self._source_lines(source, width)
        height = 16.0 * len(titles) + 14.0 * len(subs) + 4.0 + _track_height(source.blocks, width)
        if source.upstream is not None and not self.narrow:
            height = max(height, 40.0 + self._upstream_label_height(source.upstream, 84.0))
        if source.upstream is not None and self.narrow:
            height += self._upstream_label_height(source.upstream, width) + 72.0
        return height

    def _upstream_label_height(self, mark: _Mark, width: float) -> float:
        lines = len(wrap(mark.title, width, SIZE["label"], "sans", 600)) * 16.0
        lines += len(wrap(mark.incomplete[0], width, SIZE["small"], "sans", 600)) * 14.0
        return lines + 4.0

    def _mark_subs(self, mark: _Mark) -> list[tuple[str, str]]:
        subs = list(mark.subs)
        if not self.full and mark.kind == "step":
            subs = [s for s in subs if s[0] == "cap"][:1]
        elif not self.full:
            subs = subs[:1]
        subs.extend(("inc", t) for t in mark.incomplete)
        if mark.also:
            subs.append(("cap", "also reads " + ", ".join(mark.also)))
        return subs

    def _label(self, mark: _Mark) -> tuple[list[str], list[tuple[str, str]]]:
        width = STEP - 16.0
        number = mark.number if mark.kind != "rhomb" else ""
        return _title_lines(number, mark.title, width), _sub_lines(self._mark_subs(mark), width)

    def _label_height(self, mark: _Mark) -> float:
        titles, subs = self._label(mark)
        return 16.0 * len(titles) + 14.0 * len(subs) + 4.0

    # -------------------------------------------------------------- vertical placement

    def _place_rows(self, top: float) -> float:
        for row in self.rows:
            row.top = top
            top = self._place_narrow(row) if self.narrow else self._place_wide(row)
            top = row.bottom + ROW_GAP
        return top - ROW_GAP

    def _bottoms(self, row: _Row, y_line: float) -> float:
        label_top = y_line + 41.0 + LANE_STEP * row.lanes
        low = y_line + 28.0
        for mark in row.marks:
            low = max(low, label_top + self._label_height(mark))
        tracks = max(
            (
                _track_height(m.blocks, STEP - 16.0)
                for m in row.marks
                if m.kind == "step" and m.blocks
            ),
            default=0.0,
        )
        self.row_label[row.index] = label_top
        self.row_track[row.index] = low + 16.0
        return low + 16.0 + tracks if tracks else low

    def _place_wide(self, row: _Row) -> float:
        row.y_line = y_line = row.top + 36.0
        bottom = self._bottoms(row, y_line)
        stack = y_line - 22.0
        for source in row.sources:
            stack += self._source_height(source) + 24.0
        row.bottom = max(bottom, stack - 24.0)
        return row.bottom

    def _place_narrow(self, row: _Row) -> float:
        for source in row.sources:
            source.block_top += row.top
        row.rings_y = row.top + row.band - 20.0
        band_bottom = row.top + row.band
        row.glyph_top = band_bottom + 20.0 + LANE_STEP * row.above
        row.y_line = row.glyph_top + G / 2
        row.bottom = self._bottoms(row, row.y_line)
        return row.bottom

    row_track: dict[int, float]
    row_label: dict[int, float]

    # -------------------------------------------------------------- drawing

    def _draw(self) -> None:
        scene, theme, p = self.scene, self.theme, self.p
        self.row_track, self.row_label = {}, {}
        inner = self.total - 2 * MARGIN
        y = self._head(inner)
        stone_top = y
        self._place_rows(stone_top + PAD)
        stone_bottom = self.rows[-1].bottom + PAD
        flat = p.stone.upper() == theme.colors.canvas.upper()
        if not flat:
            scene.group(role="panel").rect(
                MARGIN, stone_top, inner, stone_bottom - stone_top, fill=p.stone, rx=10.0
            )
        self.marks_group = scene.group(role="frieze")
        self.facts = {
            "glyphs": {},
            "labels": {},
            "tracks": {},
            "rows": [],
            "reads_as_text": {},
        }
        self.drawn_prints = False
        for row in self.rows:
            self._draw_row(row)
        if flat:
            scene.group(role="rule").line(
                MARGIN,
                stone_bottom + 4,
                MARGIN + inner,
                stone_bottom + 4,
                stroke=theme.colors.hair,
                sw=0.75,
            )
        self._legend(stone_bottom + 24.0, inner)

    def _head(self, inner: float) -> float:
        scene, model, theme, p = self.scene, self.model, self.theme, self.p
        hook = PRESET_HOOK.get()
        if hook is not None:
            hook.title, hook.subtitle = model.title, SUBTITLE
            return self._gaps(24.0, inner)
        g = scene.group(role="title")
        y = 40.0
        for line in wrap(model.title, inner, SIZE["title"], "sans", 600):
            g.text(MARGIN, y, line, size=SIZE["title"], fill=p.ink, weight=600)
            y += SIZE["title"] * 1.25
        y += 2
        for line in wrap(SUBTITLE, inner, 13.0):
            g.text(MARGIN, y, line, size=13.0, fill=theme.rupestre.muted)
            y += 18
        shown = self._gaps(y + 14, inner)
        return shown if shown != y + 14 else y + 6

    def _gaps(self, y: float, inner: float) -> float:
        """The gap block, its warning triangle in ink: the paint has no other hue."""
        if not plan_gaps(self.model) and not plan_coverage(self.model):
            return y
        return (
            gap_block(
                self.scene, self.model, self.ptheme, x=MARGIN, y=y + 4, width=inner, hue=False
            )
            + 12
        )

    # -- one row

    def _draw_row(self, row: _Row) -> None:
        ids: list[str] = []
        for source in row.sources:
            self._draw_source(row, source)
            ids.append(source.id)
        for mark in row.marks:
            if mark.kind == "step" or mark.kind == "upstream" or mark.kind == "rhomb":
                self._draw_position(row, mark)
                ids.append(mark.id)
        self._draw_runs(row)
        self._draw_prints(row)
        self.facts["rows"].append(ids)

    def _faded_glyph(self, g: Canvas, mark: _Mark, cx: float, cy: float, size: float) -> None:
        p = self.p
        if mark.faded:
            g.path(paint(mark.id, mark.glyph, cx, cy, size * 0.78), fill=p.faded)
            g.circle(cx, cy, size / 2 + 2, stroke=p.pigment, sw=1.5, dash="4 4")
        else:
            g.path(paint(mark.id, mark.glyph, cx, cy, size), fill=p.pigment)

    # -- sources

    def _source_xy(self, row: _Row, source: _Mark) -> tuple[float, float, float]:
        """Left of the text, centre of the rings (x, y), and the top of the block."""
        if self.narrow:
            col_left = self.x_steps + self.step * source.col
            return col_left + 8.0, self.cx(source.col), source.block_top
        top = row.y_line - 22.0
        for other in row.sources:
            if other is source:
                break
            top += self._source_height(other) + 24.0
        return self.inner_left, self.inner_left + self.input_w - 20.0, top

    def _assign_columns(self) -> None:
        for row in self.rows:
            held: dict[int, list[_Mark]] = {}
            for source in row.sources:
                q = self.first[source.id]
                want = self.read.positions[q].col if q is not None else 0
                source.col = want  # over its first reader. A taken column takes a stack
                held.setdefault(source.col, []).append(source)
            for col in held.values():
                # The main input of the reader takes the line, so a stack never draws a
                # side input as the one the step changes.
                for q in {self.first[s.id] for s in col}:
                    if q is None:
                        continue
                    main = self.read.main.get(self.read.positions[q].id)
                    lead = next((s for s in col if main is not None and s.step.id == main.id), None)
                    if lead is not None:
                        col.remove(lead)
                        col.append(lead)
                for source in col:
                    source.low = source is col[-1]
            row.band = max(
                (sum(self._source_height(s) + 52.0 for s in col) for col in held.values()),
                default=0.0,
            )
            for col in held.values():  # bottom aligned: the lowest block has the line
                top = row.band
                for source in reversed(col):
                    top -= self._source_height(source) + 52.0
                    source.block_top = top  # relative to the top of the row

    def _draw_source(self, row: _Row, source: _Mark) -> None:
        p = self.p
        g = self.scene.group(node=source.step.id, role="node", title=source.title)
        x, cx, top = self._source_xy(row, source)
        width = TEXT_W if not self.narrow else STEP - 16.0
        titles, subs = self._source_lines(source, width)
        cy = top + self._source_height(source) + 32.0 if self.narrow else top + 22.0
        self._faded_glyph(g, source, cx, cy, SOURCE_G)
        y = top
        number = source.number
        for i, line in enumerate(titles):
            tx = x
            if i == 0 and number:
                g.text(x, y + 13, number, size=SIZE["small"], fill=p.muted, family="mono")
                tx = x + text_width(number, SIZE["small"], "mono") + 4
            g.text(tx, y + 13, line, size=SIZE["label"], fill=p.ink, weight=600)
            y += 16.0
        y = self._sub_text(g, x, y, subs, anchor="start")
        track_y = y + 4.0
        self._draw_track(g, x, track_y + 8.0, width, source.blocks, source.id)
        if source.upstream is not None:
            if self.narrow:
                label = self._upstream_label_height(source.upstream, width)
                self._draw_upstream_narrow(
                    source, x, cx, cy, top + self._source_height(source) - label - 72.0, width
                )
            else:
                self._draw_upstream_of_source(row, source, cx, cy)
        self.facts["glyphs"][source.id] = source.glyph
        self.facts["labels"][source.id] = self._logical(source, self._source_subs(source))
        self.facts["reads_as_text"][source.id] = []

    def _draw_upstream_of_source(self, row: _Row, source: _Mark, cx: float, cy: float) -> None:
        up = source.upstream
        assert up is not None
        p = self.p
        tx = cx - 20.0 - 32.0 - 20.0
        g = self.scene.group(node=source.step.id, role="gap", title=up.title)
        self._faded_glyph(g, up, tx, cy, SOURCE_G)
        for heel in (tx + 20.0 + 8.0, tx + 20.0 + 20.0):
            self._print(g, heel, cy, True, False)
        lx = tx + 14.0
        y = cy + 20.0 + 14.0
        for line in wrap(up.title, 84.0, SIZE["label"], "sans", 600):
            g.text(lx, y, line, size=SIZE["label"], fill=p.ink, weight=600, anchor="middle")
            y += 16.0
        y -= 2.0
        for line in wrap(up.incomplete[0], 84.0, SIZE["small"], "sans", 600):
            g.text(lx, y, line, size=SIZE["small"], fill=p.ink, weight=600, anchor="middle")
            y += 14.0
        self.drawn_prints = True
        self.facts["glyphs"][up.id] = "toad"
        self.facts["labels"][up.id] = [up.title, up.incomplete[0]]
        self.facts["reads_as_text"][up.id] = []

    def _draw_upstream_narrow(
        self, source: _Mark, x: float, cx: float, cy: float, y: float, width: float
    ) -> None:
        """The mark of steps before the tool, above the rings of a source in the narrow band."""
        up = source.upstream
        assert up is not None
        p = self.p
        g = self.scene.group(node=source.step.id, role="gap", title=up.title)
        y += 14.0
        for line in wrap(up.title, width, SIZE["label"], "sans", 600):
            g.text(x, y, line, size=SIZE["label"], fill=p.ink, weight=600)
            y += 16.0
        y -= 2.0
        for line in wrap(up.incomplete[0], width, SIZE["small"], "sans", 600):
            g.text(x, y, line, size=SIZE["small"], fill=p.ink, weight=600)
            y += 14.0
        ty = cy - 72.0
        self._faded_glyph(g, up, cx, ty, SOURCE_G)
        for heel in (ty + 20.0 + 8.0, ty + 20.0 + 20.0):
            self._print(g, cx, heel, True, False, 90.0)
        self.drawn_prints = True
        self.facts["glyphs"][up.id] = "toad"
        self.facts["labels"][up.id] = [up.title, up.incomplete[0]]
        self.facts["reads_as_text"][up.id] = []

    def _logical(self, mark: _Mark, subs: list[tuple[str, str]]) -> list[str]:
        """The title and the sub-labels as written, before they are wrapped."""
        return [_clean(mark.title), *[t for _, t in subs]]

    # -- positions

    def _draw_position(self, row: _Row, mark: _Mark) -> None:
        p = self.p
        cx, cy = self.cx(mark.col), row.y_line
        node = mark.step.id if mark.kind == "step" else mark.id
        role = {"step": "node", "rhomb": "sink", "upstream": "gap"}[mark.kind]
        if mark.kind == "rhomb":
            assert mark.output is not None
            node = mark.output.name
        g = self.scene.group(node=node, role=role, title=mark.title)
        self._faded_glyph(g, mark, cx, cy, G)
        titles, subs = self._label(mark)
        y = self._label_top_of(row)
        number = mark.number if mark.kind != "rhomb" else ""
        for i, line in enumerate(titles):
            if i == 0 and number:
                nw = text_width(number, SIZE["small"], "mono") + 4
                w = nw + text_width(line, SIZE["label"], "sans", 600)
                g.text(cx - w / 2, y + 13, number, size=SIZE["small"], fill=p.muted, family="mono")
                g.text(cx - w / 2 + nw, y + 13, line, size=SIZE["label"], fill=p.ink, weight=600)
            else:
                g.text(
                    cx, y + 13, line, size=SIZE["label"], fill=p.ink, weight=600, anchor="middle"
                )
            y += 16.0
        self._sub_text(g, cx, y, subs, anchor="middle")
        if mark.blocks and mark.kind == "step":
            self._draw_track(
                g,
                cx - STEP / 2 + 8.0,
                self.row_track[row.index] + 8.0,
                STEP - 16.0,
                mark.blocks,
                mark.id,
            )
        self.facts["glyphs"][mark.id] = mark.glyph
        self.facts["labels"][mark.id] = self._logical(mark, self._mark_subs(mark))
        self.facts["reads_as_text"][mark.id] = list(mark.also)

    def _label_top_of(self, row: _Row) -> float:
        return self.row_label[row.index]

    def _sub_text(
        self, g: Canvas, x: float, y: float, subs: list[tuple[str, str]], anchor: str
    ) -> float:
        p = self.p
        for style, text in subs:
            if style == "inc":
                g.text(x, y + 11, text, size=SIZE["small"], fill=p.ink, weight=600, anchor=anchor)
            elif style == "mono":
                g.text(
                    x, y + 11, text, size=SIZE["small"], fill=p.muted, family="mono", anchor=anchor
                )
            else:
                g.text(x, y + 11, text, size=SIZE["small"], fill=p.muted, anchor=anchor)
            y += 14.0
        return y

    # -- tracks

    def _draw_track(
        self,
        g: Canvas,
        x: float,
        y: float,
        width: float,
        blocks: list[tuple[str | None, list[tuple[str, int, str]]]],
        mark_id: str,
    ) -> None:
        p = self.p
        facts: list[tuple[str, int, str]] = []
        for header, rows in blocks:
            if header:
                g.text(x, y + 4, header, size=SIZE["small"], fill=p.muted, family="mono")
                y += 16.0
            name_w = (
                max((text_width(n, SIZE["small"], "mono") for n, _, _ in rows), default=0.0) + 8
            )
            for name, dots, size in rows:
                g.text(x, y + 4, name, size=SIZE["small"], fill=p.muted, family="mono")
                two = _row_lines(name, size, dots, width, name_w) == 2
                below = two and len(size) <= 5  # the dots go under the name, the size stays
                dx, dy = (x + 8.0, y + 14.0) if below else (x + name_w, y)
                for k in range(dots):
                    g.circle(dx + 2.5 + k * 7.5, dy, 2.5, fill=p.pigment)
                if dots >= MAX_DOTS:
                    g.text(dx + 2.5 + dots * 7.5 - 2, dy + 4, "+", size=SIZE["small"], fill=p.ink)
                g.text(
                    x + width,
                    y + 4 + (14.0 if two and not below else 0.0),
                    size,
                    size=SIZE["small"],
                    fill=p.ink,
                    family="mono",
                    anchor="end",
                )
                y += 16.0 + (14.0 if two else 0.0)
                facts.append((name, dots, size))
        self.facts["tracks"][mark_id] = facts

    # -- footprints

    def _print(
        self, g: Canvas, heel: float, y: float, faded: bool, flip: bool, angle: float = 0.0
    ) -> None:
        color = self.p.faded if faded else self.p.pigment
        off = 2.6 if flip else -2.6
        r = math.radians(angle)
        hx, hy = heel - off * math.sin(r), y + off * math.cos(r)
        g.circle(hx, hy, 2.6, fill=color)
        for a in (-40, 0, 40):
            t = r + math.radians(a)
            g.circle(hx + 5.0 * math.cos(t), hy + 5.0 * math.sin(t), 1.25, fill=color)

    def _trail(self, g: Canvas, x0: float, x1: float, y: float, faded: bool) -> None:
        span = x1 - x0 - 16.0
        n = max(1, int(span // 22.0))
        for k in range(n):
            heel = x0 + 8.0 + span * (k + 0.5) / n - 2.5
            self._print(g, heel, y, faded, k % 2 == 1)
        self.drawn_prints = True

    def _draw_prints(self, row: _Row) -> None:
        g = self.scene.group(role="edge")
        read, y = self.read, row.y_line
        for mark in row.marks:
            if mark.kind != "step":
                continue
            before = read.positions[mark.q - 1] if mark.q else None
            if before is None:
                continue
            if mark.col > 0:
                if before.kind == "upstream" or (
                    before.kind == "step" and before.step is read.main.get(mark.id)
                ):
                    self._trail(
                        g,
                        self.cx(before.col) + G / 2,
                        self.cx(mark.col) - G / 2,
                        y,
                        before.undescribed or mark.undescribed,
                    )
            elif row.breaks:
                faded = before.undescribed or mark.undescribed
                gl = self.cx(0) - G / 2
                for heel in (gl - 36.0, gl - 14.0):
                    self._print(g, heel, y, faded, False)
                label = f"from {before.number}"
                g.text(
                    gl - 6.0, y - 9.0, label, size=SIZE["small"], fill=self.p.muted, anchor="end"
                )
                gr = self.cx(before.col) + G / 2
                before_row = self.rows[before.row]
                for heel in (gr + 14.0, gr + 36.0):
                    self._print(g, heel, before_row.y_line, faded, False)
        # the last step of the row before leads here: its prints are drawn with that row

    # -- painted lines

    def _draw_runs(self, row: _Row) -> None:
        g = self.scene.group(role="edge")
        ox, oy = self.x_steps, row.y_line
        for run in row.runs:
            pts = self._points(row, run)
            g.path(painted_line(run.id, [(ox + x, oy + y) for x, y in pts]), fill=self.p.pigment)
            if run.kind == "step" and run.x_dst - run.x_src >= 60.0:
                mid, ly = ox + (run.x_src + run.x_dst) / 2, oy + pts[1][1]
                for k, shift in enumerate((-11.0, 11.0)):
                    self._print(g, mid + shift - 2.5, ly, False, k == 1)
                self.drawn_prints = True

    def _points(self, row: _Row, run: _Run) -> list[Point]:
        src_x = self.cx(run.src.col) - self.x_steps
        if run.kind == "straight" and not self.narrow:
            _, ring_x, _ = self._source_xy(row, run.src)
            return [
                (ring_x + 22.0 - self.x_steps, 0.0),
                (self.cx(run.dst.col) - self.x_steps - G / 2 - 2, 0.0),
            ]
        if self.narrow and run.src.kind == "source":
            y0 = row.rings_y - row.y_line + 22.0
            if run.kind == "straight":
                return [(run.x_dst, y0), (run.x_dst, -G / 2 - 2)]
            ly = -40.0 - LANE_STEP * run.lane
            ly = row.glyph_top - row.y_line - 12.0 - LANE_STEP * run.lane
            return [(run.x_src, y0), (run.x_src, ly), (run.x_dst, ly), (run.x_dst, -G / 2 - 2)]
        if run.src.kind == "source":
            ly = 40.0 + LANE_STEP * run.lane
            _, ring_x, top = self._source_xy(row, run.src)
            cy = top + 22.0 - row.y_line
            return [
                (ring_x + 22.0 - self.x_steps, cy),
                (run.x_src, cy),
                (run.x_src, ly),
                (run.x_dst, ly),
                (run.x_dst, G / 2 + 2),
            ]
        ly = 40.0 + LANE_STEP * run.lane
        del src_x
        return [(run.x_src, G / 2 + 2), (run.x_src, ly), (run.x_dst, ly), (run.x_dst, G / 2 + 2)]

    # -- legend

    def _legend(self, y: float, inner: float) -> None:
        scene, p = self.scene, self.p
        g = scene.group(role="legend")
        read = self.read
        drawn = {m.glyph for m in read.positions if m.kind != "upstream"}
        if read.sources:
            drawn.add("rings")
        keys: list[str] = [
            k
            for k in (
                "rings",
                "toad",
                "ladder",
                "spiral",
                "comb",
                "rays",
                "coupled",
                "stone",
                "rhombs",
            )
            if k in drawn
        ]
        if any(m.faded for m in [*read.positions, *read.sources]) or any(
            s.upstream is not None for s in read.sources
        ):
            keys.append("incomplete")
        if self.drawn_prints:
            keys.append("footprints")
        keys.append("dots")
        self.facts["legend"] = keys
        hook = PRESET_HOOK.get()
        heading = HEADING + (" · EXPERIMENTAL" if hook is not None else "")
        g.text(MARGIN, y + 12, heading, size=SIZE["heading"], fill=p.ink, weight=600)
        y += 30.0
        per = max(1, int((inner + 8) // CELL_W))
        rows = math.ceil(len(keys) / per)
        for r in range(rows):
            height = CELL_H
            for key in keys[r * per : (r + 1) * per]:
                lines = wrap(LEGEND[key][1], 188.0, SIZE["small"])
                height = max(height, 20.0 + 14.0 * len(lines))
            for c, key in enumerate(keys[r * per : (r + 1) * per]):
                self._legend_entry(g, key, MARGIN + c * CELL_W, y)
            y += height
        y += 4.0
        for sentence in self._sentences():
            for line in wrap(sentence, inner, SIZE["small"]):
                g.text(MARGIN, y + 11, line, size=SIZE["small"], fill=p.muted)
                y += 15.0
            y += 3.0
        extra: list[str] = []
        note = dimflow.external_note(self.plan)
        if note:
            extra.append(note)
        footer(
            scene,
            self.model,
            self.ptheme,
            x=MARGIN,
            y=y + 8.0,
            width=inner,
            detail=self.detail,
            extra=extra,
            scale=SCALE_SENTENCE,
        )
        scene.fit(margin=MARGIN, min_width=self.total)
        scene.meta["layout"] = "rupestre"
        scene.meta["rupestre"] = self.facts

    def _legend_entry(self, g: Canvas, key: str, x: float, y: float) -> None:
        p = self.p
        name, meaning = LEGEND[key]
        cx, cy = x + 16.0, y + 16.0
        if key == "dots":
            for k in range(4):
                g.circle(cx - 11.25 + k * 7.5, cy, 2.5, fill=p.pigment)
        elif key == "footprints":
            self._print(g, cx - 12.0, cy, False, False)
            self._print(g, cx + 2.0, cy, False, True)
        elif key == "incomplete":
            g.path(paint(f"legend:{key}", "toad", cx, cy, LEGEND_G * 0.78), fill=p.faded)
            g.circle(cx, cy, LEGEND_G / 2 + 2, stroke=p.pigment, sw=1.5, dash="4 4")
        else:
            g.path(paint(f"legend:{key}", key, cx, cy, LEGEND_G), fill=p.pigment)
        g.text(x + 44.0, y + 12.0, name, size=SIZE["label"], fill=p.ink, weight=600)
        for i, line in enumerate(wrap(meaning, 188.0, SIZE["small"])):
            g.text(x + 44.0, y + 27.0 + 14.0 * i, line, size=SIZE["small"], fill=p.muted)

    def _sentences(self) -> list[str]:
        sizes = [d.size for step in self.plan.steps for o in step.outputs for d in o.dims if d.size]
        first = DOTS_SENTENCE
        if sizes:
            top = max(sizes)
            n = min(MAX_DOTS, len(str(top)))
            first += f" {top:,} has {_NUMBER_WORDS[n]} dot{'s' if n != 1 else ''}."
        first += f" {DOTS_UNKNOWN}"
        return [first, FOOTPRINT_SENTENCE, MUISCA_SENTENCE]
