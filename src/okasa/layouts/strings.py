"""A string diagram of the spine: one wire per dimension, a box where a step acts.

Wires run left to right. A box touches only the wires its step changes or joins. A
dimension keeps its row from the first array to the last, and rows never swap. Arrays
that enter from outside are small boxes with a wire for each of their dimensions. The
spine, the changes and the counts come from ``okasa.scene.dimflow``. Positions and lengths carry no
size.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any

from okasa.layouts import Layout, register
from okasa.provenance import plan_for
from okasa.provenance.doctext import (
    array_title,
    file_words,
    is_document,
    plan_without_guards,
)
from okasa.provenance.model import Output, PlanDocument, Step
from okasa.provenance.tex import tex_text
from okasa.scene import dimflow
from okasa.scene.notation import (
    FORMULA,
    Line,
    Piece,
    draw_symbol,
    math_piece,
    symbol_mark,
    text_piece,
)
from okasa.scene.parts import PRESET_HOOK, SIZE, STATED_ROLES, footer, gaps_below, index_letters
from okasa.scene.primitives import Canvas, Scene
from okasa.scene.text import text_width, wrap
from okasa.semantics.model import SemanticModel
from okasa.themes import Theme

MARGIN = 32.0
WIRE_W = 2.0
BOX_SW = 1.5
PAD = 12.0
SIDE_H = 28.0
CONN_GAP = 8.0
WIRE_GAP = 14.0
HALO = 4.0
CONN_MIN = 24.0
BREAK = 4.0
STUB = 48.0
GAP = 48.0
GAP_TB = 36.0
MIN_BOX = 36.0
MIN_PITCH = 24.0
MANY = 3
NARROW = 700.0
CAP = SIZE["small"]
BODY = 12.0
SUBTITLE = "One wire per dimension. A box touches only the wires it changes or joins."
STYLE_SENTENCE = "Positions and lengths carry no size."
UNKNOWN_NOTE = "A name alone: the spec states no role and no size for that wire."
BOX_NOTE = "A box with a step number stands for that step's output."

_SUP = re.compile(r"\^([A-Za-z]{2,})")
_NOT_CHANGES = ("joins", "none")


def _math(source: str, size: float = FORMULA) -> Piece:
    return math_piece(_SUP.sub(r"^{\\mathrm{\1}}", source), size, family="math", italic=True)


#: Titles of the arrays of a plan read from a document, by array id. Set while a layout draws one.
_TITLES: ContextVar[dict[str, str] | None] = ContextVar("okasa_strings_titles", default=None)


def _mono(text: str, size: float = CAP) -> Piece:
    """A name in mono. For a document plan the title of the array, never its id."""
    titles = _TITLES.get()
    if titles is not None and text in titles:
        return text_piece(titles[text], size)
    return text_piece(text, size, family="mono")


def _shown(name: str) -> str:
    titles = _TITLES.get()
    return titles.get(name, name) if titles is not None else name


def _notation(out: Output) -> Piece:
    """The label of an array as its side box carries it: the symbol, else the name."""
    return _math(out.symbol, FORMULA) if out.symbol else _mono(out.name)


# ------------------------------------------------------------------ facts


@dataclass
class _Wire:
    """A dimension between two boxes. ``start`` and ``end`` are spine positions.

    ``start`` is ``-1`` at the left edge, else the box whose right edge begins the wire.
    ``end`` is ``None`` at the right edge, else the box whose left edge ends it.
    """

    dim: str
    row: int
    start: int
    end: int | None = None


@dataclass
class _Side:
    """An array that enters from outside, drawn as a small box with its wires."""

    name: str
    label: Piece
    tag: str
    dims: list[str]
    external: bool
    box_w: float = 0.0
    wires_text: str = ""
    above: bool = True
    u: float = 0.0
    run: int = 0
    out: bool = False
    alt: str = ""
    merged: list[str] = field(default_factory=list)


@dataclass
class _Box:
    k: int
    step: Step
    symbol: str
    alt: str
    touched: list[int]
    runs: list[tuple[int, int]]
    before: list[str]
    after: list[str]
    changes: list[str]
    untouched: list[int]
    sides: list[_Side] = field(default_factory=list)
    length: float = MIN_BOX
    u0: float = 0.0
    u1: float = 0.0
    big: int = 0
    sym: int = 0

    @property
    def cu(self) -> float:
        return (self.u0 + self.u1) / 2


@dataclass
class _Facts:
    wires: list[_Wire] = field(default_factory=list)
    boxes: dict[int, _Box] = field(default_factory=dict)
    rows: int = 0
    drawn: list[str] = field(default_factory=list)
    not_drawn: list[tuple[str, str]] = field(default_factory=list)
    off: list[str] = field(default_factory=list)
    first: Output | None = None
    out: Output | None = None
    spine: list[Step] = field(default_factory=list)


class _Reading:
    """What the plan says: wires, rows, boxes, side inputs and the arrays not drawn."""

    def __init__(self, plan: PlanDocument, model: SemanticModel, output: str | None) -> None:
        self.plan, self.model = plan, model
        self.place = dimflow.place(plan, output)
        self.made = dimflow.producers(plan)
        self.symbols = {n.id: n.symbol for n in model.nodes if n.is_op}
        self.facts = _Facts()
        self._read()

    def array(self, name: str) -> Output | None:
        step = self.made.get(name)
        if step is None:
            return None
        return next((o for o in step.outputs if o.name == name), None)

    def _spine_out(self, k: int) -> Output | None:
        spine = self.place.spine
        if k + 1 < len(spine):
            name = dimflow.spine_input(self.plan, spine[k + 1], self.place)
            found = self.array(name) if name else None
            if found is not None:
                return found
        elif self.place.output is not None:
            found = self.array(self.place.output)
            if found is not None:
                return found
        step = spine[k]
        return step.outputs[0] if step.outputs else None

    def _sides(self, k: int, previous: Step | None, own: str | None) -> list[_Side]:
        step = self.place.spine[k]
        names = list(self.place.side[step.id])
        if previous is not None:  # another array of the step before, such as C^pulse
            names += [
                n for n in step.inputs if n != own and n in {o.name for o in previous.outputs}
            ]
        on_spine = {s.id for s in self.place.spine}
        out: list[_Side] = []
        sets: dict[int, _Side] = {}
        for name in dict.fromkeys(names):
            arr = self.array(name)
            maker = self.made.get(name)
            found = self.place.alt_of(maker) if maker is not None else None
            if found is not None and id(found) in sets:
                kept = sets[id(found)]
                kept.merged.append(name)
                if maker is found.drawn:
                    self._fill(kept, name, arr, maker, on_spine)
                    kept.alt = found.text
                continue
            side = _Side(name, _mono(name), "", [], arr is None, merged=[name])
            self._fill(side, name, arr, maker, on_spine)
            if found is not None:
                side.alt = found.text
                sets[id(found)] = side
            out.append(side)
        return out

    def _fill(
        self, side: _Side, name: str, arr: Output | None, maker: Step | None, on_spine: set[str]
    ) -> None:
        side.name = name
        if arr is None:
            side.label, side.tag, side.dims, side.external = _mono(name), "", [], True
            return
        side.label = _math(arr.symbol, FORMULA) if arr.symbol else _mono(name, BODY)
        side.tag = maker.number if maker is not None and maker.id not in on_spine else ""
        side.dims, side.external = [d.name for d in arr.dims], False

    def _stubs(self, step: Step, out: Output | None) -> list[_Side]:
        """The outputs of a spine step other than the one the spine continues with."""
        keep = out.name if out is not None else None
        return [
            _Side(o.name, _notation(o), "", [d.name for d in o.dims], False, out=True,
                  merged=[o.name])
            for o in step.outputs
            if o.name != keep
        ]  # fmt: skip

    def _read(self) -> None:
        plan, place, facts = self.plan, self.place, self.facts
        spine = list(place.spine)
        facts.spine = spine
        if not spine:
            return
        outs = [self._spine_out(k) for k in range(len(spine))]
        facts.first, facts.out = outs[0], outs[-1]
        alive: dict[str, _Wire] = {}
        load = spine[0].op == "load"
        if load and outs[0] is not None:
            for i, d in enumerate(outs[0].dims):
                alive[d.name] = _Wire(d.name, i, -1)
            facts.wires.extend(alive.values())
            facts.rows = len(alive)
        for k, step in enumerate(spine):
            if k == 0 and load:
                continue
            previous = spine[k - 1] if k else None
            own = dimflow.spine_input(plan, step, place)
            sides = self._sides(k, previous, own) + self._stubs(step, outs[k])
            self._box(k, step, outs[k], alive, sides)
        facts.drawn = sorted(
            {o.name for o in outs if o is not None}
            | {n for b in facts.boxes.values() for s in b.sides for n in s.merged}
        )
        on_spine = {s.id for s in spine}
        facts.off = [s.number for s in plan.steps if s.id not in on_spine]
        for s in plan.steps:
            for o in s.outputs:
                if o.name not in facts.drawn:
                    facts.not_drawn.append((o.name, s.number))

    @staticmethod
    def _holding(box: _Box, rows: Sequence[int], fallback: int) -> int:
        """The piece of a box that holds most of the rows, else ``fallback``."""

        def held(i: int) -> int:
            a, b = box.runs[i]
            return sum(1 for r in rows if a <= r <= b)

        best = max(range(len(box.runs)), key=lambda i: (held(i), -i))
        return best if held(best) else fallback

    def _box(
        self, k: int, step: Step, out: Output | None, alive: dict[str, _Wire], sides: list[_Side]
    ) -> None:
        facts = self.facts
        after_names = [d.name for d in out.dims] if out is not None else []
        before_wires = list(alive.values())
        before_names = [w.dim for w in before_wires]
        chs = dimflow.changes(step, self.plan, spine=self.place)
        kind_of = {c.dim: c for c in chs if c.dim}
        into_of = {
            c.into: c.dim for c in chs if c.kind in ("replaced", "renamed") and c.into and c.dim
        }
        ended = [w for w in before_wires if w.dim not in after_names]
        started = [n for n in after_names if n not in alive]
        rows_of: dict[str, int] = {}
        claimed: set[str] = set()
        for n in started:
            old = into_of.get(n)
            if old in alive and old not in after_names:
                rows_of[n] = alive[old].row
                claimed.add(old)
        free = [w.row for w in ended if w.dim not in claimed]
        for n in started:
            if n in rows_of:
                continue
            c = kind_of.get(n)
            if c is not None and c.kind in ("introduced", "unstated") and free:
                rows_of[n] = free.pop(0)
            else:
                rows_of[n] = facts.rows
                facts.rows += 1
        touched_dims: list[str] = []
        for c in chs:
            if c.kind == "none" or c.dim is None:
                continue
            touched_dims.append(c.dim)
            if c.into:
                touched_dims.append(c.into)
        for s in sides:
            if not s.out:
                touched_dims += [d for d in s.dims if d in before_names]
        for n in started:
            if n not in touched_dims and kind_of.get(n) is None:
                touched_dims.append(n)
        row_of = {w.dim: w.row for w in before_wires} | rows_of
        touched = sorted({row_of[d] for d in touched_dims if d in row_of})
        if not touched:
            touched = sorted({row_of[d] for d in [*before_names, *started] if d in row_of})
        for w in ended:
            w.end = k
            del alive[w.dim]
        for n in started:
            wire = _Wire(n, rows_of[n], k)
            alive[n] = wire
            facts.wires.append(wire)
        occupied = {w.row for w in before_wires} | {rows_of[n] for n in started}
        untouched = sorted(occupied - set(touched))
        runs = _runs(touched, untouched)
        alt = self.place.alt_of(step)
        box = _Box(
            k,
            step,
            self.symbols.get(step.id) or "ƒ",
            alt.text if alt else "",
            touched,
            runs,
            before_names,
            after_names,
            [c.words for c in chs if c.words],
            untouched,
            sides,
        )
        box.big = max(range(len(runs)), key=lambda i: (runs[i][1] - runs[i][0], -i), default=0)
        changed = {d for c in chs if c.kind not in _NOT_CHANGES for d in (c.dim, c.into) if d} | {
            n for n in started if kind_of.get(n) is None or kind_of[n].kind != "joins"
        }
        box.sym = self._holding(box, [row_of[d] for d in changed if d in row_of], box.big)
        for s in sides:
            s.run = self._holding(box, [row_of[d] for d in s.dims if d in row_of], box.sym)
        facts.boxes[k] = box


def _alt_lines(alt: str) -> list[str]:
    """``one of 3.2, 3.3, 3.4`` as two lines, for the narrow gutter."""
    head, _, tail = alt.partition(" of ")
    return [f"{head} of", tail] if tail else ([alt] if alt else [])


def _runs(touched: Sequence[int], untouched: Sequence[int]) -> list[tuple[int, int]]:
    """Runs of touched rows. An occupied row that is not touched ends a run."""
    runs: list[tuple[int, int]] = []
    for r in touched:
        if runs and not any(runs[-1][1] < u < r for u in untouched):
            runs[-1] = (runs[-1][0], r)
        else:
            runs.append((r, r))
    return runs or [(0, 0)]


# ------------------------------------------------------------------ drawing


class _Draw:
    def __init__(
        self,
        layout: Strings,
        model: SemanticModel,
        detail: str,
        theme: Theme,
        plan: PlanDocument,
        reading: _Reading,
        tb: bool,
        pitch: float,
    ) -> None:
        self.layout, self.model, self.detail, self.theme = layout, model, detail, theme
        self.plan, self.reading, self.tb, self.pitch = plan, reading, tb, pitch
        self.facts = reading.facts
        self.inspect = plan.mode == "inspect"
        self.full = detail == "full"
        self.scene = Scene(theme=theme)
        self.scene.title = model.title
        self.colors = self._colors()
        self.symbol_of = {d.name: d.symbol for d in plan.dims}
        self.index = index_letters(model.dims)
        self.role_of = self._roles()
        self.x0 = 0.0
        self.y0 = 0.0
        self.u_left = 0.0
        self.u_end = 0.0
        self.v_lo = -PAD
        self.v_hi = (max(self.facts.rows, 1) - 1) * pitch + PAD
        self.depth = CONN_MIN
        self.left_w = 0.0
        self.right_w = 0.0
        self.sym_w = 0.0
        self.patches: list[tuple[float, int, float, str | None]] = []
        self._lay_out()

    # ---- helpers

    def _roles(self) -> dict[str, str]:
        """The spec's role, else the one inferred from the name, as in every other figure."""
        roles = {d.name: d.role for d in self.plan.dims}
        roles.update({d.name: d.role for d in self.model.dims if d.role != "other"})
        return roles

    def _colors(self) -> dict[str, str]:
        roles = self._roles()
        seen: dict[str, int] = {}
        out: dict[str, str] = {}
        names = [w.dim for w in sorted(self.facts.wires, key=lambda w: (w.row, w.start))]
        for box in self.facts.boxes.values():
            names += [d for s in box.sides for d in s.dims]
        for name in names:
            if name in out:
                continue
            role = roles.get(name, "other")
            k = seen.get(role, 0)
            seen[role] = k + 1
            out[name] = self.theme.role(role).shade(k % 2)
        return out

    def _letter(self, dim: str) -> Piece:
        symbol = self.symbol_of.get(dim) or self.index.get(dim)
        return _math(symbol) if symbol else _mono(dim, BODY)

    def v(self, row: int) -> float:
        return row * self.pitch

    def pt(self, u: float, v: float) -> tuple[float, float]:
        return (self.x0 + v, u) if self.tb else (u, self.y0 + v)

    def seg(
        self, g: Canvas, u0: float, v0: float, u1: float, v1: float, stroke: str, sw: float
    ) -> None:
        (xa, ya), (xb, yb) = self.pt(u0, v0), self.pt(u1, v1)
        g.line(xa, ya, xb, yb, stroke=stroke, sw=sw, cap="butt")

    def box_rect(
        self, g: Canvas, u0: float, v0: float, u1: float, v1: float, *, fill: str, sw: float
    ) -> None:
        (xa, ya), (xb, yb) = self.pt(u0, v0), self.pt(u1, v1)
        g.rect(
            min(xa, xb), min(ya, yb), abs(xb - xa), abs(yb - ya),
            fill=fill, stroke=self.theme.colors.ink, sw=sw,
        )  # fmt: skip

    def across(
        self, g: Canvas, u: float, va: float, vb: float, rows: Sequence[int], stroke: str, sw: float
    ) -> None:
        """A whole line across the wires at ``u``.

        A line as thin as a joiner or a leader stays whole and the wire it crosses opens
        for it. A wire line is broken by the wire it crosses, which is drawn over it.
        """
        lo, hi = sorted((va, vb))
        self.seg(g, u, lo, u, hi, stroke, sw)
        over = stroke if sw < WIRE_W else None
        self.patches += [(u, r, sw, over) for r in rows if lo < self.v(r) < hi]

    def crossings(self, g: Canvas) -> None:
        """Each crossed wire drawn on top, with a 4 px ``canvas`` halo around it on the line."""
        canvas = self.theme.colors.canvas
        reach = WIRE_W / 2 + HALO
        for u, row, sw, line in self.patches:
            color = self._wire_color(row, u)
            if color is None:
                continue
            v = self.v(row)
            if line is not None:
                half = sw / 2 + HALO
                self.seg(g, u - half, v, u + half, v, canvas, WIRE_W + 2.0)
                self.seg(g, u, v - reach, u, v + reach, line, sw)
                continue
            self.seg(g, u, v - reach, u, v + reach, canvas, sw + 2.0)
            half = sw / 2 + 3.0
            self.seg(g, u - half, v, u + half, v, color, WIRE_W)

    def _wire_color(self, row: int, u: float) -> str | None:
        f = self.facts
        for w in f.wires:
            if w.row != row:
                continue
            u0 = self.u_left if w.start < 0 else f.boxes[w.start].u1
            u1 = self.u_end if w.end is None else f.boxes[w.end].u0
            if u0 <= u <= u1:
                return self.colors[w.dim]
        return None

    # ---- layout

    def _side_widths(self, box: _Box) -> None:
        for s in box.sides:
            tag = self._note(s)
            tagw = text_width(tag, CAP, "mono") if tag else 0.0
            s.box_w = max(
                s.label.width + tagw, text_width(s.alt, CAP, "mono") if self._two(s) else 0.0
            )
            s.box_w += 16.0
            n = len(s.dims)
            if s.out:
                s.wires_text = ""
            else:
                s.wires_text = (
                    "? wires" if s.external or n == 0 else f"{n} wires" if n > MANY else ""
                )

    def _two(self, s: _Side) -> bool:
        """Top to bottom: ``one of`` goes on a second line, in a taller box."""
        return bool(s.alt) and self.tb

    def _note(self, s: _Side) -> str:
        if s.alt:
            return "" if self.tb else f" · {s.alt}"
        return f" · {s.tag}" if s.tag and self.full else ""

    def _assign(self, box: _Box) -> None:
        """The side of a connector follows the piece it enters, then the wires it crosses."""
        count = {True: 0, False: 0}
        last = len(box.runs) - 1
        for s in box.sides:
            a, b = box.runs[s.run]
            up = sum(1 for r in box.untouched if r < a) + 100 * s.run
            down = sum(1 for r in box.untouched if r > b) + 100 * (last - s.run)
            if self.tb:
                above = not (last > 0 and s.run == last)
            elif up != down:
                above = up < down
            else:
                above = count[True] <= count[False]
            s.above = above
            count[above] += 1

    def _lay_out(self) -> None:
        f = self.facts
        letters = [self._letter(w.dim).width for w in f.wires]
        lw = max(letters, default=14.0)
        gap = GAP_TB if self.tb else GAP
        for box in f.boxes.values():
            self._side_widths(box)
            self._assign(box)
        self.depth = CONN_MIN
        if self.tb:
            for box in f.boxes.values():
                for s in box.sides:
                    if s.wires_text:
                        self.depth = max(self.depth, text_width(s.wires_text, CAP, "mono") + 12.0)
        for box in f.boxes.values():
            self._box_length(box)
        first = f.first
        src = 0.0
        if first is not None:
            src = (_math(first.symbol) if first.symbol else _mono(first.name, BODY)).width
        self.u_left = MARGIN + (0.0 if self.tb else max(lw, src) + 8.0)
        cursor = self.u_left + (STUB if not self.tb else 44.0)
        slot_end = cursor
        for k in sorted(f.boxes):
            box = f.boxes[k]
            slot = max(box.length, *self._group_widths(box))
            centre = cursor + slot / 2
            box.u0, box.u1 = centre - box.length / 2, centre + box.length / 2
            self._place_sides(box)
            slot_end = cursor + slot
            cursor = slot_end + gap
        self.u_end = slot_end + (STUB if not self.tb else 44.0) if f.boxes else cursor + 120.0
        if self.tb:
            self._tb_gutters(lw)

    def _group_widths(self, box: _Box) -> list[float]:
        out = [0.0]
        for above in (True, False):
            group = [s for s in box.sides if s.above == above]
            if group:
                extent = [self._extent(s) for s in group]
                out.append(sum(extent) + CONN_GAP * (len(extent) - 1))
        return out

    def _extent(self, s: _Side) -> float:
        if self.tb:
            return 44.0 if self._two(s) else SIDE_H
        label = text_width(s.wires_text, CAP, "mono") + 16.0 if s.wires_text else 0.0
        return max(s.box_w, 2 * label)

    def _conn_us(self, s: _Side, centre: float) -> list[float]:
        if s.wires_text or s.external or not s.dims or s.out:
            return [centre]
        n = len(s.dims)
        return [centre + (i - (n - 1) / 2) * WIRE_GAP for i in range(n)]

    def _box_length(self, box: _Box) -> None:
        sym = symbol_mark(box.symbol)
        width = sym.formula.width if sym.formula is not None else sym.width - 12.0
        base = MIN_BOX if not self.tb else SIDE_H
        base = max(base, MIN_BOX if not self.tb else 0.0, (width + 20.0) if not self.tb else 0.0)
        if box.alt and not self.tb:
            alt_w = text_width(box.alt, CAP, "mono")
            base = max(base, alt_w + 16.0)
            if not self._alt_inside(box):
                base = max(base, width + 10.0 + alt_w + 20.0)
        span = 0.0
        for above in (True, False):
            group = [s for s in box.sides if s.above == above]
            if not group:
                continue
            total = sum(self._extent(s) for s in group) + CONN_GAP * (len(group) - 1)
            if self.tb and not above:  # the symbol sits at the top, the connectors at the foot
                span = max(span, total + (66.0 if box.alt else 44.0))
                continue
            cu = -total / 2
            us: list[float] = []
            for s in group:
                us += self._conn_us(s, cu + self._extent(s) / 2)
                cu += self._extent(s) + CONN_GAP
            span = max(span, 2 * max(abs(u) for u in us) + 16.0)
        box.length = max(base, span)

    def _place_sides(self, box: _Box) -> None:
        for above in (True, False):
            group = [s for s in box.sides if s.above == above]
            if not group:
                continue
            total = sum(self._extent(s) for s in group) + CONN_GAP * (len(group) - 1)
            cu = box.cu - total / 2
            if self.tb and not above:
                cu = box.u1 - 4.0 - total
            for s in group:
                s.u = cu + self._extent(s) / 2
                cu += self._extent(s) + CONN_GAP

    def _tb_gutters(self, lw: float) -> None:
        f = self.facts
        left = 0.0
        for box in f.boxes.values():
            for s in box.sides:
                if s.above:
                    left = max(left, s.box_w)
        self.left_w = (left + self.depth + PAD) if left else 0.0
        right = 0.0
        for box in f.boxes.values():
            sym = symbol_mark(box.symbol)
            w = sym.formula.width if sym.formula is not None else sym.width - 12.0
            alt = max((text_width(t, CAP, "mono") for t in _alt_lines(box.alt)), default=0.0)
            right = max(right, w, alt)
        self.sym_w = right
        self.right_w = max(right + PAD + 10.0, lw / 2 + 4.0)
        below = [s.box_w for b in f.boxes.values() for s in b.sides if not s.above]
        if below:
            self.right_w = max(self.right_w, PAD + self._below_depth() + max(below))
        first = f.first
        src = 0.0
        if first is not None:
            src = (_math(first.symbol) if first.symbol else _mono(first.name, BODY)).width + 14.0
        row0 = max((self._letter(w.dim).width / 2 for w in f.wires if w.row == 0), default=0.0)
        self.x0 = MARGIN + max(self.left_w + 6.0, row0, src)
        self.u_left = 0.0

    def _below_depth(self) -> float:
        """Top to bottom: from the last wire's edge to the near end of a right-hand connector.

        A right-hand box sits level with the foot of its box. The symbol sits at the top.
        """
        label = max(
            (text_width(s.wires_text, CAP, "mono") for b in self.facts.boxes.values()
             for s in b.sides if not s.above and s.wires_text),
            default=0.0,
        )  # fmt: skip
        return 10.0 + (label + 8.0 if label else 0.0)

    def _sym_u(self, box: _Box) -> float:
        """Where the symbol sits across the flow. The top when a connector ends below it."""
        if self.tb and any(not s.above for s in box.sides):
            return box.u0 + 16.0
        return box.cu

    # ---- marks

    def wires(self, g: Canvas) -> None:
        f = self.facts
        for w in f.wires:
            u0 = self.u_left if w.start < 0 else f.boxes[w.start].u1
            u1 = self.u_end if w.end is None else f.boxes[w.end].u0
            self.seg(g, u0, self.v(w.row), u1, self.v(w.row), self.colors[w.dim], WIRE_W)

    def letters(self, g: Canvas) -> None:
        f, ink = self.facts, self.theme.colors.ink
        for w in f.wires:
            piece = self._letter(w.dim)
            line = Line((piece,))
            v = self.v(w.row)
            if w.start < 0:
                u0 = self.u_left
                if self.tb:
                    x, y = self.pt(u0, v)
                    line.draw(g, x, y - 8.0, fill=ink, anchor="middle")
                else:
                    x, y = self.pt(u0 - 8.0, v)
                    line.draw(g, x, y + 5.0, fill=ink, anchor="end")
            else:
                x, y = self.pt(f.boxes[w.start].u1, v)
                if self.tb:
                    line.draw(g, x + 6.0, y + 14.0, fill=ink)
                else:
                    line.draw(g, x + 6.0, y - 5.0, fill=ink)
            if w.end is None:
                x, y = self.pt(self.u_end, v)
                if self.tb:
                    line.draw(g, x, y + 8.0 + 11.0, fill=ink, anchor="middle")
                else:
                    line.draw(g, x + 8.0, y + 5.0, fill=ink)

    def source(self, g: Canvas) -> None:
        """The first array, named above its wires."""
        f = self.facts
        if f.first is None or f.rows == 0:
            return
        label = _math(f.first.symbol, FORMULA) if f.first.symbol else _mono(f.first.name, BODY)
        x, y = self.pt(self.u_left, self.v(0))
        ink = self.theme.colors.ink
        if self.tb:
            Line((label,)).draw(g, x - 14.0, y - 8.0, fill=ink, anchor="end")
        else:
            Line((label,)).draw(g, x - 8.0, y - 24.0, fill=ink, anchor="end")

    def boxes(self, g: Canvas) -> None:
        c = self.theme.colors
        for k in sorted(self.facts.boxes):
            box = self.facts.boxes[k]
            if self.tb:
                self._leader(g, box)
            for a, b in box.runs:
                self.box_rect(g, box.u0, self.v(a) - PAD, box.u1, self.v(b) + PAD, fill=c.card,
                              sw=BOX_SW)  # fmt: skip
            for (_, b0), (a1, _) in zip(box.runs, box.runs[1:], strict=False):
                self.across(
                    g, box.cu, self.v(b0) + PAD, self.v(a1) - PAD, box.untouched, c.ink, BOX_SW
                )
            self._symbol(g, box)

    def _alt_inside(self, box: _Box) -> bool:
        """A piece of three rows or more holds ``one of`` under its symbol, clear of connectors."""
        a, b = box.runs[box.sym]
        return (b - a) * self.pitch >= 48.0

    def _alt(self, g: Canvas, box: _Box, mark: Any, cv: float) -> None:
        """``one of`` under the symbol in a tall piece, else beside it. A row is never covered."""
        c = self.theme.colors
        if self._alt_inside(box):
            g.text(box.cu, self.y0 + cv + 26.0, box.alt, size=CAP, fill=c.muted, family="mono",
                   anchor="middle")  # fmt: skip
            return
        sw = self._sym_w(mark)
        total = sw + 10.0 + text_width(box.alt, CAP, "mono")
        left = box.cu - total / 2
        draw_symbol(g, mark, left, self.y0 + cv, fill=c.ink, anchor="start")
        g.text(left + sw + 10.0, self.y0 + cv + 4.0, box.alt, size=CAP, fill=c.muted,
               family="mono")  # fmt: skip

    @staticmethod
    def _sym_w(mark: Any) -> float:
        return float(mark.formula.width if mark.formula is not None else mark.width - 12.0)

    def _leader(self, g: Canvas, box: _Box) -> None:
        """Top to bottom: a hairline from the piece that holds the symbol to the gutter."""
        b = box.runs[box.sym][1]
        gx = self.x0 + self.v(max(self.facts.rows, 1) - 1) + PAD + 10.0
        rows = [r for r in box.untouched if r > b]
        self.across(
            g, self._sym_u(box), self.v(b) + PAD, gx - self.x0 - 4.0, rows,
            self.theme.colors.edge, 0.5,
        )  # fmt: skip

    def _symbol(self, g: Canvas, box: _Box) -> None:
        c = self.theme.colors
        a, b = box.runs[box.sym]
        mark = symbol_mark(box.symbol)
        cv = (self.v(a) + self.v(b)) / 2
        if not self.tb:
            if not box.alt or self._alt_inside(box):
                draw_symbol(g, mark, box.cu, self.y0 + cv, fill=c.ink)
            if box.alt:
                self._alt(g, box, mark, cv)
            return
        gx = self.x0 + self.v(max(self.facts.rows, 1) - 1) + PAD + 10.0
        y = self.pt(self._sym_u(box), cv)[1]
        draw_symbol(g, mark, gx, y, fill=c.ink, anchor="start")
        for i, line in enumerate(_alt_lines(box.alt)):
            g.text(gx, y + 26.0 + 13.0 * i, line, size=CAP, fill=c.muted, family="mono")

    def sides(self, g: Canvas, conns: Canvas) -> None:
        c = self.theme.colors
        rows = self.facts.rows
        v_first, v_last = -PAD, self.v(max(rows, 1) - 1) + PAD
        for k in sorted(self.facts.boxes):
            box = self.facts.boxes[k]
            for s in box.sides:
                a, b = box.runs[s.run]
                if s.above:
                    inner = v_first - self.depth
                    edge = self.v(a) - PAD
                    near, far = inner, inner - (s.box_w if self.tb else SIDE_H)
                else:
                    inner = v_last + (self._below_depth() if self.tb else self.depth)
                    edge = self.v(b) + PAD
                    near, far = inner, inner + (s.box_w if self.tb else SIDE_H)
                self._connectors(conns, box, s, edge, near)
                ext = self._extent(s) if self.tb else s.box_w
                if not s.out:
                    self.box_rect(g, s.u - ext / 2, min(near, far), s.u + ext / 2,
                                  max(near, far), fill=c.card, sw=BOX_SW)  # fmt: skip
                self._side_label(g, s, near, far)

    def _connectors(self, g: Canvas, box: _Box, s: _Side, edge: float, near: float) -> None:
        c = self.theme.colors
        crossed = [r for r in box.untouched if (self.v(r) < edge) == (near < edge)]
        sign = 1.0 if near > edge else -1.0
        if s.out:
            self.across(g, s.u, edge, near, crossed, c.ink, 1.0)
            return
        if s.wires_text or s.external or not s.dims:
            sw, color = (6.0, c.edge) if s.wires_text and not s.external else (1.0, c.ink)
            self.across(g, s.u, edge, near, crossed, color, sw)
            text = s.wires_text or "? wires"
            if self.tb:
                x, y = self.pt(s.u, near)
                g.text(x - sign * 6.0, y - 6.0, text, size=CAP, fill=c.muted, family="mono",
                       anchor="end" if sign > 0 else "start")  # fmt: skip
            else:
                x, y = self.pt(s.u + 8.0, near - sign * 12.0)
                g.text(x, y + 4.0, text, size=CAP, fill=c.muted, family="mono")
            return
        for u, dim in zip(self._conn_us(s, s.u), s.dims, strict=True):
            self.across(g, u, edge, near, crossed, self.colors[dim], WIRE_W)
            self._conn_letter(g, u, dim, near, sign)

    def _conn_letter(self, g: Canvas, u: float, dim: str, near: float, sign: float) -> None:
        """The letter of a wire a short connector brings, beside it at the box end."""
        line = Line((self._letter(dim),))
        ink = self.theme.colors.ink
        if self.tb:
            x, y = self.pt(u, near - sign * 10.0)
            line.draw(g, x, y - 4.0, fill=ink, anchor="middle")
        else:
            x, y = self.pt(u + 4.0, near - sign * 12.0)
            line.draw(g, x, y + 5.0, fill=ink)

    def _side_label(self, g: Canvas, s: _Side, near: float, far: float) -> None:
        c = self.theme.colors
        mid = (near + far) / 2
        x, y = self.pt(s.u, mid)
        tag = self._note(s)
        tagw = text_width(tag, CAP, "mono") if tag else 0.0
        total = s.label.width + tagw
        left = x - total / 2
        if self._two(s):
            Line((s.label,)).draw(g, x - s.label.width / 2, y - 3.0, fill=c.ink)
            g.text(x, y + 14.0, s.alt, size=CAP, fill=c.muted, family="mono", anchor="middle")
            return
        Line((s.label,)).draw(g, left, y + 5.0, fill=c.ink)
        if tag:
            g.text(left + s.label.width, y + 4.0, tag, size=CAP, fill=c.muted, family="mono")

    def bracket(self, g: Canvas) -> None:
        f, c = self.facts, self.theme.colors
        ends = [w for w in f.wires if w.end is None]
        if not ends:
            return
        letter = max(self._letter(w.dim).width for w in ends)
        top, bot = min(w.row for w in ends), max(w.row for w in ends)
        if self.tb:
            u = self.u_end + 8.0 + 11.0 + 10.0
            va, vb = self.v(top), self.v(bot)
            (xa, ya), (xb, yb) = self.pt(u, va), self.pt(u, vb)
            g.line(xa, ya, xb, yb, stroke=c.ink, sw=1.0, cap="butt")
            g.line(xa, ya, xa, ya - 6.0, stroke=c.ink, sw=1.0, cap="butt")
            g.line(xb, yb, xb, yb - 6.0, stroke=c.ink, sw=1.0, cap="butt")
            label = f.out
            if label is not None:
                text = _math(label.symbol) if label.symbol else _mono(label.name, BODY)
                Line((text,)).draw(g, (xa + xb) / 2, ya + 22.0, fill=c.ink, anchor="middle")
            return
        x = self.u_end + 8.0 + letter + 10.0
        (xa, ya), (xb, yb) = self.pt(x, self.v(top)), self.pt(x, self.v(bot))
        g.line(xa, ya, xb, yb, stroke=c.ink, sw=1.0, cap="butt")
        g.line(xa, ya, xa - 6.0, ya, stroke=c.ink, sw=1.0, cap="butt")
        g.line(xb, yb, xb - 6.0, yb, stroke=c.ink, sw=1.0, cap="butt")
        if f.out is not None:
            text = _math(f.out.symbol) if f.out.symbol else _mono(f.out.name, BODY)
            Line((text,)).draw(g, x + 8.0, (ya + yb) / 2 + 5.0, fill=c.ink)

    # ---- legend

    def legend_entries(self) -> list[dict[str, Any]]:
        arrays = list(self.facts.drawn)
        sizes = dimflow.dim_sizes(self.plan, arrays)
        entries: list[dict[str, Any]] = []
        seen: set[str] = set()
        for w in sorted(self.facts.wires, key=lambda w: (w.row, w.start)):
            if w.dim in seen:
                continue
            seen.add(w.dim)
            found = sizes.get(w.dim, [])
            # a size the plan holds is a fact: read from the data, or declared by the spec
            text = ", ".join(dimflow.size_text(s) for s in found) or "?"
            role = self.role_of.get(w.dim, "other")
            stated = STATED_ROLES.get()
            inferred = role != "other" and stated is not None and w.dim not in stated
            entries.append(
                {
                    "dim": w.dim,
                    "row": w.row,
                    "symbol": self._letter(w.dim),
                    "role": "" if role == "other" else role + (", inferred" if inferred else ""),
                    "sizes": text if self.full else "",
                    "unknown": text == "?",
                    "bare": text == "?" and role == "other",
                }
            )
        if any(e["bare"] for e in entries):  # the note below the legend says it once
            for e in entries:
                e["sizes"] = "" if e["unknown"] else e["sizes"]
        return entries

    def _unknown(self, entries: list[dict[str, Any]]) -> bool:
        """Some wire has role ``other`` and size ``?``, as in a spec-only plan."""
        return any(e["bare"] for e in entries)

    def _columns(self, entries: list[dict[str, Any]]) -> tuple[float, float, float, float, bool]:
        quiet = self._unknown(entries)
        told = [e for e in entries if not e["bare"]]
        sym_w = max(e["symbol"].width for e in entries)
        name_w = max(text_width(e["dim"], BODY, "sans") for e in entries)
        role_w = max((text_width(e["role"], BODY, "sans") for e in told), default=0.0)
        size_w = max((text_width(e["sizes"], CAP, "mono") for e in told), default=0.0)
        col_w = 28.0 + 8.0 + sym_w + 8.0 + name_w
        col_w += 12.0 + role_w + (12.0 + size_w if size_w else 0.0) if told else 0.0
        return sym_w, name_w, role_w, col_w, quiet

    def legend(self, y: float, total: float, per_row: int) -> float:
        c = self.theme.colors
        g = self.scene.group(role="legend")
        entries = self.legend_entries()
        if not entries:
            return y
        sym_w, name_w, _role_w, col_w, quiet = self._columns(entries)
        step = col_w + 32.0
        for i, e in enumerate(entries):
            r, col = divmod(i, per_row)
            x = MARGIN + col * step
            yy = y + r * 22.0
            g.line(x, yy, x + 28.0, yy, stroke=self.colors[e["dim"]], sw=WIRE_W, cap="butt")
            Line((e["symbol"],)).draw(g, x + 36.0, yy + 5.0, fill=c.ink)
            nx = x + 36.0 + sym_w + 8.0
            g.text(nx, yy + 4.0, e["dim"], size=BODY, fill=c.ink)
            if e["bare"]:
                continue
            if e["role"]:
                g.text(nx + name_w + 12.0, yy + 4.0, e["role"], size=BODY, fill=c.muted)
            if e["sizes"]:
                g.text(x + col_w, yy + 4.0, e["sizes"], size=CAP, fill=c.ink, family="mono",
                       anchor="end")  # fmt: skip
        rows = -(-len(entries) // per_row)
        end = y + (rows - 1) * 22.0 + 12.0
        if quiet:
            end += 20.0
            g.text(MARGIN, end - 2.0, UNKNOWN_NOTE, size=BODY, fill=c.muted)
            end += 4.0
        return end

    def legend_width(self, per_row: int) -> float:
        entries = self.legend_entries()
        if not entries:
            return 0.0
        _s, _n, _r, col_w, quiet = self._columns(entries)
        n = min(per_row, len(entries))
        width = float(n * col_w + (n - 1) * 32.0)
        return max(width, text_width(UNKNOWN_NOTE, BODY, "sans")) if quiet else width

    # ---- page

    def natural_width(self) -> float:
        if self.tb:
            return self.x0 + self.v(max(self.facts.rows, 1) - 1) + self.right_w + MARGIN
        letter = max((self._letter(w.dim).width for w in self.facts.wires if w.end is None),
                     default=14.0)  # fmt: skip
        out = self.facts.out
        label = 0.0
        if out is not None:
            label = _math(out.symbol).width if out.symbol else _mono(out.name, BODY).width
        return self.u_end + 8.0 + letter + 10.0 + 8.0 + label + MARGIN

    def head(self, total: float) -> float:
        c = self.theme.colors
        hook = PRESET_HOOK.get()
        if hook is not None:
            hook.title, hook.subtitle = self.model.title, SUBTITLE
            return gaps_below(
                self.scene, self.model, self.theme, x=MARGIN, y=24.0, width=total - 2 * MARGIN
            )
        g = self.scene.group(role="title")
        inner = total - 2 * MARGIN
        y = 40.0
        for line in wrap(self.model.title, inner, SIZE["title"], "sans", 600):
            g.text(MARGIN, y, line, size=SIZE["title"], fill=c.ink, weight=600)
            y += SIZE["title"] * 1.25
        y += 2
        for line in wrap(SUBTITLE, inner, 13.0):
            g.text(MARGIN, y, line, size=13.0, fill=c.muted)
            y += 18
        return gaps_below(self.scene, self.model, self.theme, x=MARGIN, y=y + 8, width=inner)

    def render(self, total: float, per_row: int) -> None:
        scene, f = self.scene, self.facts
        inner = total - 2 * MARGIN
        y = self.head(total)
        if not f.spine or (f.rows == 0 and not f.boxes):
            self.footer(y + 24, inner)
            scene.fit(margin=MARGIN, min_width=total)
            scene.meta["layout"] = "strings"
            scene.meta["strings"] = self.meta()
            return
        v_top = -PAD - (self.depth + SIDE_H if self._any_side(True) else 0.0)
        v_bot = (
            self.v(max(f.rows, 1) - 1)
            + PAD
            + (self.depth + SIDE_H if self._any_side(False) else 0.0)
        )
        if self.tb:
            top = y + 36.0
            self.y0 = 0.0
            bottom = self.u_end + 48.0 + top
            self._shift(top)
        else:
            self.y0 = y + max(-v_top, 28.0) + 4.0
            bottom = self.y0 + v_bot
        wires = scene.group(role="wires")
        conns = scene.group(role="connectors")
        self.wires(wires)
        self.sides_group = scene.group(role="side-boxes")
        self.sides(self.sides_group, conns)
        self.boxes(scene.group(role="boxes"))
        self.crossings(scene.group(role="crossings"))
        self.letters(scene.group(role="letters"))
        self.source(scene.group(role="letters"))
        self.bracket(scene.group(role="bracket"))
        bottom = max(bottom, self.u_end + 56.0 if self.tb else bottom)
        end = self.legend(bottom + 32.0, total, per_row)
        self.footer(end + 24.0, inner)
        scene.fit(margin=MARGIN, min_width=total)
        scene.meta["layout"] = "strings"
        scene.meta["strings"] = self.meta()

    def _any_side(self, above: bool) -> bool:
        return any(s.above == above for b in self.facts.boxes.values() for s in b.sides)

    def _shift(self, top: float) -> None:
        self.u_left += top
        self.u_end += top
        for box in self.facts.boxes.values():
            box.u0 += top
            box.u1 += top
            for s in box.sides:
                s.u += top

    def footer(self, y: float, inner: float) -> None:
        f = self.facts
        extra = [STYLE_SENTENCE]
        if f.off:
            # a step off the path is often drawn, as the side box of its output: say which
            symbols = {
                o.name: o.symbol or _shown(o.name) for s in self.plan.steps for o in s.outputs
            }
            made = {
                side.tag: symbols.get(side.name, _shown(side.name))
                for box in f.boxes.values()
                for side in box.sides
                if side.tag
            }
            boxed = [f"{tex_text(made[n])} by {n}" for n in f.off if n in made]
            rest = [n for n in f.off if n not in made]
            if boxed and self.full:  # the boxes print their step numbers
                extra.append(BOX_NOTE)
            elif boxed:
                extra.append("Side boxes made off this path: " + ", ".join(boxed) + ".")
            if rest:
                extra.append("Other steps off this path: " + ", ".join(rest) + ".")
        note = dimflow.external_note(self.plan)
        if note:
            extra.append(note)
        if f.not_drawn:
            extra.append(
                "Arrays not drawn: " + ", ".join(f"{_shown(n)} ({s})" for n, s in f.not_drawn) + "."
            )
        footer(
            self.scene, self.model, self.theme, x=MARGIN, y=y, width=inner,
            detail=self.detail, extra=extra, conditions=False, node_notes=True,
        )  # fmt: skip

    def meta(self) -> dict[str, Any]:
        f = self.facts

        def side_of(s: _Side) -> dict[str, Any]:
            return {
                "array": s.name,
                "dims": list(s.dims),
                "wires": s.wires_text or len(s.dims),
                "external": s.external,
                "above": s.above,
                "run": s.run,
                "out": s.out,
                "alt": s.alt,
                "merged": list(s.merged),
            }

        return {
            "direction": "TB" if self.tb else "LR",
            "rows": f.rows,
            "pitch": self.pitch,
            "mode": self.plan.mode,
            "output": f.out.name if f.out else None,
            "wires": [
                {
                    "dim": w.dim,
                    "row": w.row,
                    "start": None if w.start < 0 else f.spine[w.start].number,
                    "end": None if w.end is None else f.spine[w.end].number,
                }
                for w in f.wires
            ],
            "boxes": [
                {
                    "number": b.step.number,
                    "symbol": b.symbol,
                    "alt": b.alt,
                    "before": list(b.before),
                    "after": list(b.after),
                    "touched_rows": list(b.touched),
                    "touched": sorted(
                        w.dim
                        for w in f.wires
                        if w.row in b.touched and w.start <= b.k and (w.end is None or w.end >= b.k)
                    ),
                    "runs": [list(r) for r in b.runs],
                    "symbol_run": b.sym,
                    "changes": list(b.changes),
                    "sides": [side_of(s) for s in b.sides],
                }
                for _, b in sorted(f.boxes.items())
            ],
            "drawn": list(f.drawn),
            "not_drawn": [list(e) for e in f.not_drawn],
            "off": list(f.off),
        }


@register("strings")
class Strings(Layout):
    """String diagram: one wire per dimension, a box where a step changes or joins wires."""

    supports = {"flow"}
    tracks = False
    draws_nodes = False
    options = {"output": None, "pitch": 32}

    def __init__(self, **options: Any) -> None:
        super().__init__(**options)
        out = self.opt["output"]
        self.opt["output"] = str(out) if out else None
        try:
            pitch = float(self.opt["pitch"])
        except (TypeError, ValueError):
            raise ValueError("strings: option pitch is a number of px, for example 32") from None
        if pitch < MIN_PITCH:
            raise ValueError(f"strings: option pitch is at least {MIN_PITCH:g} px")
        self.opt["pitch"] = pitch

    def build(self, model: SemanticModel, *, detail: str, theme: Theme) -> Scene:
        plan = plan_for(model, declared=True)  # the sizes a spec declares are facts
        if is_document(plan):
            plan = plan_without_guards(plan)  # a guard is a line of the footer
            token = _TITLES.set(
                {
                    o.name: file_words(plan, o.name) if o.file else array_title(plan, o.name)
                    for s in plan.steps
                    for o in s.outputs
                }
            )
            try:
                return self._build(model, plan, detail, theme)
            finally:
                _TITLES.reset(token)
        return self._build(model, plan, detail, theme)

    def _build(self, model: SemanticModel, plan: Any, detail: str, theme: Theme) -> Scene:
        output = self.opt["output"]
        names = sorted({o.name for s in plan.steps for o in s.outputs})
        if output is not None and output not in names:
            raise ValueError(
                f"strings: output {output!r} is not an array of the plan. "
                f"Arrays: {', '.join(names)}"
            )
        reading = _Reading(plan, model, output)
        pitch = float(self.opt["pitch"])
        if reading.facts.rows > 16 and pitch > MIN_PITCH:
            pitch = MIN_PITCH
        want = self.width

        def draw(tb: bool, p: float) -> _Draw:
            return _Draw(self, model, detail, theme, plan, reading, tb, p)

        tb = want is not None and want <= NARROW
        d = draw(tb, pitch)
        if not tb and want is not None and d.natural_width() > want:
            tb, d = True, draw(True, pitch)
        for narrower in (MIN_PITCH, 20.0, 16.0):
            if tb and want is not None and d.natural_width() > want and pitch > narrower:
                pitch = narrower
                d = draw(True, narrower)
        per_row = 1 if tb else 3
        total = max(d.natural_width(), 480.0)
        if not tb:
            while per_row > 1 and want is not None and d.legend_width(per_row) + 2 * MARGIN > want:
                per_row -= 1
            total = max(total, d.legend_width(per_row) + 2 * MARGIN)
        d.render(total, per_row)
        return d.scene
