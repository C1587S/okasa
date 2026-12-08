"""A figurative map after Minard: one band follows the spine, its width is the count.

The band is as wide as the square root of the cells of the array it carries, on one
scale for every figure. It narrows at each reduction and widens where a join
adds dimensions. Arrays that join enter as narrower bands. A lower chart gives the
count at each station on a log scale. The spine, the changes and the counts come from
``okasa.scene.dimflow``.
"""

from __future__ import annotations

import math
import re
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from okasa.layouts import Layout, register
from okasa.provenance import coverage as cov
from okasa.provenance import plan_for
from okasa.provenance.doctext import (
    guards_line,
    is_document,
    plan_without_guards,
    sizes_declared,
)
from okasa.provenance.model import Output, PlanDocument, Step
from okasa.scene import dimflow
from okasa.scene.notation import Line, Piece, math_piece, text_piece
from okasa.scene.parts import PRESET_HOOK, SIZE, coverage_key, footer, gaps_below, paragraph
from okasa.scene.primitives import Canvas, Scene
from okasa.scene.text import text_width, wrap
from okasa.semantics.model import SemanticModel
from okasa.themes import Theme

MARGIN = 32.0
#: 144 px at 10,000,000 cells, in every figure.
K = 144.0 / math.sqrt(10_000_000)
FLOOR = 1.5
THIN = 3.0
CONCEPT_W = 16.0
TAPER = 24.0
MIN_SPACING = 160.0
TB_SPACING = 96.0
NOTE = 14.0
PITCH = 17.0
CAP = SIZE["small"]
CAP_PITCH = 14.0
NOTE_WRAP = 170.0
LANE = 72.0
TB_LANE = 20.0
STACK_GAP = 10.0
FLUSH_GAP = 2.0
LEADER = 600.0
WIDE = 24.0
MAX_STATIONS = 8
NARROW = 700.0
OUTLINE = 0.75
DASH = "2 2"
UNKNOWN_W = 1.0
KEY_LEN = 96.0
DECADE = 20.0
SUBTITLE = (
    "Band width is 144 px at 10,000,000 cells and grows with the square root of the count, "
    "the same in every figure. Bands of 1,085 cells or fewer are 1.5 px wide. "
    "Widths do not add up at a join."
)
SUBTITLE_GROWS = " The band widens where a join adds dimensions."
SUBTITLE_ROWS = (
    "Band width is 144 px at 10,000,000 rows and grows with the square root of the rows the "
    "run recorded, the same in every figure. Bands of 1,085 rows or fewer are 1.5 px wide. "
    "A dashed line is a step whose rows the document does not record."
)
STUB_LEN = 28.0
STUB_BAR = 8.0
STUB_GAP = 12.0
STUB_TB = 24.0
SAME_WIDTH = "Every band has the same width."
SPLIT_WIDTH = (
    "Every band has one width, except where the spec states coverage: there a band splits by count."
)
SUBTITLE_CONCEPT = f"Counts are unknown in concept mode. {SAME_WIDTH}"
SUBTITLE_DECLARED = " Sizes come from the spec."
SUBTITLE_SPLIT = " Where the spec states coverage, a band splits by count."
SUBTITLE_DOCUMENT = "The document records no counts. Every band has the same width."
STYLE_SENTENCE = "Positions carry no size. Band width follows the scale above."
STYLE_SENTENCE_CONCEPT = (
    "Positions carry no size. Counts are unknown, so every band has the same width."
)
CREDIT = "After Ch. J. Minard, 1869."
CHART_HEAD = "Cells at each station, log scale"
CHART_HEAD_ROWS = "Rows at each station, log scale"

_SUP = re.compile(r"\^([A-Za-z]{2,})")
_SIMPLE = re.compile(r"[^\^_\\{}]+")
_FALLBACK = re.compile(r"([→↦⊂↓])")
Point = tuple[float, float]
Rect = tuple[float, float, float, float]


def band_width(cells: int) -> float:
    """Width in px of a band that carries ``cells`` cells."""
    return max(FLOOR, K * math.sqrt(cells))


# ------------------------------------------------------------------ pieces


def _label(out: Output | None, name: str) -> Piece:
    """The symbol in notation, else the name in mono."""
    if out is not None and out.symbol:
        src = _SUP.sub(r"^{\\mathrm{\1}}", out.symbol)
        return math_piece(src, NOTE, family="math", italic=True)
    return text_piece(name, NOTE, family="mono")


def _word(text: str) -> Piece:
    return text_piece(text, NOTE, family="math", italic=True)


def _note_line(text: str) -> Line:
    """Words in italic serif. A sign that the serif lacks is its own upright piece.

    The renderer falls back for a whole run, so a sign inside a run would turn the
    words around it upright and sans.
    """
    pieces: list[Piece] = []
    for part in _FALLBACK.split(text):
        part = part.strip()
        if not part:
            continue
        if _FALLBACK.fullmatch(part):
            pieces.append(text_piece(part, NOTE, family="sans"))
        else:
            pieces.append(_word(part))
    return Line(tuple(pieces))


def _wrap_parts(
    parts: Sequence[str], room: float, size: float = NOTE, family: str = "math"
) -> list[str]:
    """Join parts with commas, breaking only between parts."""
    lines: list[str] = []
    cur = ""
    for i, part in enumerate(parts):
        piece = part + ("," if i < len(parts) - 1 else "")
        cand = f"{cur} {piece}".strip()
        if cur and text_width(cand, size, family) > room:
            lines.append(cur)
            cur = piece
        else:
            cur = cand
    if cur:
        lines.append(cur)
    return lines


def _decade(e: int) -> str:
    n = 10**e
    if n >= 1_000_000:
        return f"{n // 1_000_000} M"
    if n >= 1000:
        return f"{n // 1000} k"
    return str(n)


def _entry(e: tuple[str, str, str | None]) -> str:
    number, name, n = e
    return f"{number} {name} {n}" if n is not None else f"{number} {name}"


def _fmt(x: float) -> str:
    return f"{x:.2f}".rstrip("0").rstrip(".")


# ------------------------------------------------------------------ model


ROW_GAP = 8.0  # between two rows of labels


@dataclass
class _Station:
    step: Step
    out: Output | None
    n: int | None
    w: float | None
    head: Line
    words: list[str]
    alt: str
    count: str
    reads: list[str] = field(default_factory=list)
    u: float = 0.0
    partial: list[str] = field(default_factory=list)  # targets that arrive on part of the basis

    @property
    def height(self) -> float:
        lines = 1 + len(self.words) + (1 if self.alt else 0)
        return lines * PITCH + (1 + len(self.reads) + len(self.partial)) * CAP_PITCH

    def width(self) -> float:
        parts = [self.head.width, text_width(self.count, CAP, "mono")]
        parts += [_note_line(w).width for w in self.words]
        parts += [text_width(r, CAP, "mono") for r in self.reads]
        parts += [text_width(r, CAP, "mono") for r in self.partial]
        if self.alt:
            parts.append(text_width(self.alt, NOTE, "math"))
        return max(parts)


@dataclass
class _Band:
    """A side band, a branch out or an external input."""

    kind: str  # side, branch, external
    name: str
    n: int | None
    w: float | None
    k: int  # station where it joins, or leaves
    head: Line
    count: str
    rejoin: int | None = None
    u0: float = 0.0
    u1: float = 0.0
    sign: int = 1
    level: int = 0
    v: float = 0.0
    label_w: float = 0.0
    label_h: float = 0.0
    asc: float = 0.0
    flush: bool = False
    big: bool = False
    span: tuple[float, float] = (0.0, 0.0)
    uv: list[Point] = field(default_factory=list)
    rect: Rect = (0.0, 0.0, 0.0, 0.0)
    anchor: str = "start"
    lines: list[str] = field(default_factory=list)

    @property
    def t(self) -> float:
        return UNKNOWN_W if self.w is None else self.w


@dataclass
class _Stub:
    """What leaves a station and ends in a bar: targets of a manifest, or a band the spec splits.

    ``kind`` is ``loss`` or ``unrecorded`` (a line of no width) or ``split`` (a band of ``w`` px).
    """

    k: int
    kind: str
    text: tuple[str, str]
    w: float = 0.0
    sign: int = 1
    rect: Rect | None = None
    u: float = 0.0
    label: tuple[float, float, float] = (0.0, 0.0, 0.0)

    @property
    def width(self) -> float:
        """Width of the label."""
        return max(_note_line(self.text[0]).width, text_width(self.text[1], CAP, "mono"))


@dataclass
class _Again:
    """An array already drawn, read by a later station."""

    name: str
    src: int
    dst: int
    number: str


@dataclass
class _Facts:
    stations: list[_Station] = field(default_factory=list)
    bands: list[_Band] = field(default_factory=list)
    again: list[_Again] = field(default_factory=list)
    drawn: list[str] = field(default_factory=list)
    not_drawn: list[tuple[str, str, str | None]] = field(default_factory=list)
    sinks: list[tuple[str, str, str | None]] = field(default_factory=list)


def _count_text(out: Output | None, n: int | None, inspect: bool) -> str:
    text = dimflow.format_count(n) if inspect else "?"
    extra = dimflow.variables_text(out) if out is not None else ""
    return f"{text} · {extra}" if extra else text


class _Reading:
    """What the plan says: stations, bands, again lines and the undrawn arrays."""

    def __init__(self, plan: PlanDocument, output: str | None) -> None:
        self.plan = plan
        self.place = dimflow.place(plan, output)
        self.made = dimflow.producers(plan)
        #: An as-run plan read from a document takes its widths from the rows it records.
        self.rowed = (
            plan.source == "as-run" and plan.document is not None and plan.mode != "inspect"
        )
        self.rows = self._spine_rows() if self.rowed else []
        self.inspect = plan.mode == "inspect" or any(n is not None for n in self.rows)
        #: A spec file declares the sizes of its dimensions: they give counts, with no file read.
        self.declared = (
            not self.inspect
            and sizes_declared(plan)
            and any(dimflow.cells(o) is not None for s in plan.steps for o in s.outputs)
        )
        self.inspect = self.inspect or self.declared
        self.facts = _Facts()
        self._read()

    def _spine_rows(self) -> list[int | None]:
        """Rows of the band after each station, as the document records them.

        ``rows_out`` of the step, else ``rows_in`` of the next station when it reads only this
        one (a side input must be a load), else, for the last station, the rows of the file it
        writes. Nothing is added, divided or guessed.
        """
        spine = self.place.spine
        owner = {o.name: j for j, s in enumerate(spine) for o in s.outputs}
        out: list[int | None] = []
        for k, step in enumerate(spine):
            n = step.rows_out
            if n is None and k + 1 < len(spine):
                nxt = spine[k + 1]
                sources = {owner[i] for i in nxt.inputs if i in owner}
                others = [i for i in nxt.inputs if i not in owner and i in self.made]
                loads = all(self.made[i].op == "load" for i in others)
                if sources == {k} and loads:
                    n = nxt.rows_in
            if n is None and k + 1 == len(spine):
                n = next((o.rows for o in reversed(step.outputs) if o.rows is not None), None)
            out.append(n)
        return out

    def cells(self, out: Output | None) -> int | None:
        if not self.inspect or out is None:
            return None
        return dimflow.cells(out)

    def width(self, n: int | None) -> float | None:
        if not self.inspect:
            return CONCEPT_W
        return None if n is None else band_width(n)

    def array(self, name: str) -> Output | None:
        step = self.made.get(name)
        if step is None:
            return None
        return next((o for o in step.outputs if o.name == name), None)

    def _spine_out(self, k: int) -> Output | None:
        spine = self.place.spine
        if k + 1 < len(spine):
            name = dimflow.spine_input(self.plan, spine[k + 1], self.place)
            if name is not None:
                found = self.array(name)
                if found is not None:
                    return found
        elif self.place.output is not None:
            found = self.array(self.place.output)
            if found is not None:
                return found
        step = spine[k]
        return step.outputs[0] if step.outputs else None

    def _title(self, name: str) -> str:
        """The title of an array of a document plan: what an input is, else the step that makes it.

        A document names its arrays by ids such as ``in.tree``. A reader gets the title of the
        notation table, and the input's own words for a load."""
        step = self.made.get(name) or self.made.get(f"{name}.rows")
        if step is None:
            return name.removesuffix(".rows")
        if step.op == "load":
            meaning = next((a.meaning for a in self.plan.arrays if a.name == name), None)
            return (meaning or step.title).split(" · ")[0].strip().rstrip(".") or name
        return step.title or name.removesuffix(".rows")

    def _doc_head(self, out: Output | None, name: str, number: str = "") -> Line:
        """``Y · apply weights``: the symbol in notation, then the title. Else the title alone."""
        pieces: list[Piece] = []
        if out is not None and out.symbol:
            pieces += [_label(out, name), _word("·")]
        pieces.append(_word(self._title(name)))
        if number:
            pieces += [_word("·"), _word(number)]
        return Line(tuple(pieces))

    def _head(self, out: Output | None, name: str, number: str = "") -> Line:
        if is_document(self.plan):
            return self._doc_head(out, name, number)
        pieces = [_label(out, name)]  # a symbol says what the array is: the adapter id adds nothing
        if number:
            pieces += [_word("·"), _word(number)]
        return Line(tuple(pieces))

    def _read_entry(self, name: str) -> str:
        out = self.array(name)
        maker = self.made.get(name)
        label = (
            out.symbol if out is not None and out.symbol and _SIMPLE.fullmatch(out.symbol) else name
        )
        if is_document(self.plan):
            label = self._title(name)
        return f"{label} · {maker.number}" if maker is not None else label

    def _collapsed(self, step: Step, name: str, seen: set[tuple[int, str]]) -> list[Step] | None:
        """The members of an alternative set among the side inputs of ``step``, if two or more."""
        maker = self.made.get(name)
        if maker is None:
            return None
        names = set(self.place.side[step.id])
        for alt in self.place.alternatives:
            if maker.id not in {m.id for m in alt.members}:
                continue
            present = [m for m in alt.members if any(o.name in names for o in m.outputs)]
            return present if len(present) > 1 else None
        return None

    def _read(self) -> None:
        plan, place, facts = self.plan, self.place, self.facts
        spine = list(place.spine)
        if not spine:
            return
        outs = [self._spine_out(k) for k in range(len(spine))]
        for k, step in enumerate(spine):
            facts.stations.append(self._station(k, step, outs[k]))
        line = cov.partial_line(plan, short=True)
        if line:  # one line under the count of the sink: they arrive, on part of the basis
            facts.stations[-1].partial = _wrap_parts(line.split(" · "), NOTE_WRAP, CAP, "mono")
        drawn_at: dict[str, int] = {o.name: k for k, o in enumerate(outs) if o is not None}
        index = {s.id: k for k, s in enumerate(spine)}
        for k, step in enumerate(spine):  # branch outs first: a later reader sees them drawn
            for o in step.outputs:
                if o is outs[k] or o.name in drawn_at:
                    continue
                readers = [s for s in plan.steps if o.name in s.inputs]
                later = [index[s.id] for s in readers if s.id in index and index[s.id] > k]
                rejoin = min(later) if later else None
                n = self.cells(o)
                to = ", ".join(s.number for s in readers)
                count = _count_text(o, n, self.inspect) + (f" · to {to}" if to else "")
                facts.bands.append(
                    _Band(
                        "branch", o.name, n, self.width(n), k, self._head(o, o.name), count, rejoin
                    )
                )
                drawn_at[o.name] = rejoin if rejoin is not None else k
        for k, step in enumerate(spine):
            collapsed: set[tuple[int, str]] = set()
            for name in place.side[step.id]:
                if name in drawn_at and drawn_at[name] < k:
                    facts.again.append(_Again(name, drawn_at[name], k, step.number))
                    continue
                out = self.array(name)
                n = self.cells(out)
                maker = self.made.get(name)
                members = self._collapsed(step, name, collapsed)
                if members is not None:
                    key = (k, ",".join(m.id for m in members))
                    if key in collapsed:
                        drawn_at.setdefault(name, k)
                        continue
                    collapsed.add(key)
                    text = "one of " + ", ".join(m.number for m in members)
                    head = Line((_word(text),))
                else:
                    number = maker.number if maker is not None and maker.id not in index else ""
                    head = self._head(out, name, number)
                if out is None:
                    facts.bands.append(_Band("external", name, None, None, k, head, "?"))
                else:
                    count = _count_text(out, n, self.inspect)
                    facts.bands.append(_Band("side", name, n, self.width(n), k, head, count))
                drawn_at.setdefault(name, k)
        for a in facts.again:
            facts.stations[a.dst].reads.append(self._read_entry(a.name))
        for station in facts.stations:
            if station.reads:
                parts = ["also reads " + station.reads[0], *station.reads[1:]]
                station.reads = _wrap_parts(parts, NOTE_WRAP, CAP, "mono")
        facts.drawn = sorted(drawn_at)
        read = {n for s in plan.steps for n in s.inputs}
        for s in plan.steps:
            for o in s.outputs:
                if o.name in drawn_at:
                    continue
                n = dimflow.cells(o) if self.inspect else None
                shown = self._title(o.name) if is_document(plan) else o.name
                entry = (s.number, shown, dimflow.format_count(n) if self.inspect else None)
                (facts.not_drawn if o.name in read else facts.sinks).append(entry)

    def _station(self, k: int, step: Step, out: Output | None) -> _Station:
        n = self.rows[k] if self.rowed else self.cells(out)
        name = out.name if out is not None else ""
        if is_document(self.plan):  # an array the spec declares for a step it cannot follow
            name = name.removesuffix(".rows")
        document = is_document(self.plan)
        if k == 0:
            head = Line((_label(out, name), _word("·"), _word(name or step.op)))
            if not document and step.number:  # the number, like the side bands: no key needed
                head = Line((_label(out, name), _word("·"), _word(step.number)))
            if document:
                head = self._doc_head(out, name)
            words: list[str] = []
        else:
            head = Line((_label(out, name), _word("·"), _word(step.op)))
            if document:  # the title says the step: no id, no verb to repeat it
                head = self._doc_head(out, name)
            entries = dimflow.changes(step, self.plan, spine=self.place)
            parts = [e.words for e in entries if e.words]
            joins = [e.dim for e in entries if e.kind == "joins" and e.dim]
            if joins:
                parts = [p for p in parts if p != "no change"]
                parts += [f"joins {joins[0]}", *joins[1:]]
            words = _wrap_parts(parts, NOTE_WRAP)
        alt = self.place.alt_of(step)
        return _Station(
            step,
            out,
            n,
            self.width(n),
            head,
            words,
            alt.text if alt else "",
            _count_text(out, n, self.inspect),
        )


# ------------------------------------------------------------------ geometry


def _smooth(u0: float, v0: float, u1: float, v1: float, steps: int = 24) -> list[Point]:
    pts: list[Point] = []
    for i in range(steps + 1):
        s = i / steps
        e = s * s * (3 - 2 * s)
        pts.append((u0 + (u1 - u0) * s, v0 + (v1 - v0) * e))
    return pts


def _inside(x: float, y: float, poly: Sequence[Point]) -> bool:
    hit = False
    n = len(poly)
    for i in range(n):
        ax, ay = poly[i]
        bx, by = poly[(i + 1) % n]
        if (ay > y) != (by > y) and x < ax + (y - ay) / (by - ay) * (bx - ax):
            hit = not hit
    return hit


def _hits(rect: Rect, poly: Sequence[Point], pad: float = 4.0) -> bool:
    """Whether a rectangle touches a filled polygon."""
    x0, y0, x1, y1 = rect[0] - pad, rect[1] - pad, rect[2] + pad, rect[3] + pad
    n = len(poly)
    for i in range(n):
        ax, ay = poly[i]
        bx, by = poly[(i + 1) % n]
        steps = max(1, int(math.hypot(bx - ax, by - ay) / 2.0))
        for j in range(steps + 1):
            s = j / steps
            x, y = ax + (bx - ax) * s, ay + (by - ay) * s
            if x0 <= x <= x1 and y0 <= y <= y1:
                return True
    return _inside((x0 + x1) / 2, (y0 + y1) / 2, poly)


def _meet(a: Rect, b: Rect, pad: float = 3.0) -> bool:
    return a[0] - pad < b[2] and b[0] - pad < a[2] and a[1] - pad < b[3] and b[1] - pad < a[3]


def _spans_meet(a: tuple[float, float], b: tuple[float, float]) -> bool:
    return not (a[1] < b[0] or a[0] > b[1])


# ------------------------------------------------------------------ drawing


class _Draw:
    def __init__(
        self,
        layout: Minard,
        model: SemanticModel,
        detail: str,
        theme: Theme,
        plan: PlanDocument,
        reading: _Reading,
        tb: bool,
        alternate: bool = True,
        signs: dict[int, int] | None = None,
        pin: bool = True,
    ) -> None:
        self.pin = pin
        self.layout, self.model, self.detail, self.theme = layout, model, detail, theme
        self.plan, self.tb, self.alternate = plan, tb, alternate
        self.signs = signs or {}
        self.facts = reading.facts
        self.inspect = reading.inspect
        self.declared = reading.declared
        self.rowed = reading.rowed
        self.full = detail == "full"
        self.scene = Scene(theme=theme)
        self.scene.background = theme.minard.paper
        self.scene.title = model.title
        self.stations = [replace(s) for s in self.facts.stations]
        self.bands = [replace(b) for b in self.facts.bands]
        known = [s.n for s in self.stations if s.n] + [b.n for b in self.bands if b.n]
        self.nmax = max(known, default=0)
        self.note_h = max((s.height for s in self.stations), default=0.0)
        widest = max((s.width() for s in self.stations), default=0.0)
        first = self.stations[0].width() if self.stations else 0.0
        second = self.stations[1].width() / 2 if len(self.stations) > 1 else 0.0
        self.stubs = self._stubs(reading)
        self.stub_w = max((st.width for st in self.stubs), default=0.0)
        if tb:
            self.spacing = max(TB_SPACING, self.note_h + 8.0)
        else:
            reach = TAPER + STUB_GAP + 8.0 + self.stub_w + 16.0 if self.stubs else 0.0
            self.spacing = max(MIN_SPACING, widest + 24.0, first + second + 16.0, reach)
        for k, s in enumerate(self.stations):
            s.u = k * self.spacing
        last = self.stations[-1].u if self.stations else 0.0
        self.run = 0.75 * self.spacing
        self.trans = (0.75 if tb else 0.45) * self.spacing
        self.lane = TB_LANE if tb else LANE
        self.u_end = last + (40.0 if tb else 0.6 * self.spacing)
        self.wmax = max([s.w or UNKNOWN_W for s in self.stations], default=UNKNOWN_W)
        self.notes_w = widest
        self.ox = 0.0
        self.oy = 0.0
        self.nx = 0.0
        self.top = 0.0
        self.bottom = 0.0
        self.right = 0.0
        self.polys: list[list[Point]] = []
        self.leaders: list[list[Point]] = []
        self.above = 0.0
        self.segments: list[tuple[str, int, list[Point], list[Point]]] = []

    # ---- measures

    def w_at(self, k: int) -> float:
        w = self.stations[k].w
        return UNKNOWN_W if w is None else w

    def half_span(self, u0: float, u1: float) -> float:
        """Largest half width of the spine over a stretch of the flow."""
        best = UNKNOWN_W
        for k, s in enumerate(self.stations):
            end = self.stations[k + 1].u if k + 1 < len(self.stations) else self.u_end
            if s.u <= u1 and end >= u0:
                best = max(best, self.w_at(k), self.w_at(k - 1) if k else 0.0)
        return best / 2

    def _grows(self, k: int) -> bool:
        if k == 0:
            return False
        a, b = self.stations[k - 1].w, self.stations[k].w
        return a is not None and b is not None and b > a

    def rel(self, u: float, v: float) -> Point:
        """A point of the flow in figure axes, before the offset of the page."""
        return (-v, u) if self.tb else (u, v)

    def xy(self, u: float, v: float) -> Point:
        x, y = self.rel(u, v)
        return (x + self.ox, y + self.oy)

    # ---- bands: extent, side, level, offset

    def _extents(self, b: _Band) -> None:
        st = self.stations
        s = st[b.k]
        b.lines = b.count.split(" · to ")
        b.lines = [b.lines[0]] + [f"to {x}" for x in b.lines[1:]]
        b.label_w = max([b.head.width, *(text_width(x, CAP, "mono") for x in b.lines)])
        b.asc = max(b.head.ascent, 11.0) + 2.0
        b.label_h = b.asc + CAP_PITCH * len(b.lines) + 3.0
        if b.kind == "branch":
            b.u0 = s.u + TAPER
            length = max(self.trans, 2 * b.t)
            if b.rejoin is not None:
                b.u1 = st[b.rejoin].u
                b.flush = b.rejoin == b.k + 1 or b.u1 - b.u0 < 2 * length
            else:
                b.u1 = b.u0 + length + (0.0 if self.tb else 30.0)
            return
        grows = self._grows(b.k)
        wj = self.w_at(b.k) if grows else self.w_at(b.k - 1) if b.k else self.w_at(b.k)
        b.big = (
            self.inspect
            and b.w is not None
            and b.k >= 1
            and b.t >= WIDE
            and b.t >= 0.9 * max(wj, self.w_at(b.k))
        )
        b.u0 = st[b.k - 1].u if b.big else s.u - self.run
        b.u1 = s.u + (TAPER if grows else 0.0)

    def _span(self, b: _Band) -> tuple[float, float]:
        if self.tb:
            if b.kind == "branch" and not b.flush and b.rejoin is None:
                return (b.u0 - 4, b.u1 + b.label_h + 12)
            return (b.u0 - 4, self._mid(b) + 6 if b.kind != "branch" else b.u1 + 6)
        if b.kind == "branch":
            if b.rejoin is None:
                return (b.u0 - 4, b.u1 + b.label_w + 20)
            return (b.u0 - 4, max(b.u1, b.u0 + b.label_w) + 6)
        mid = self._mid(b)
        if b.big:
            return (b.u0 - 4, max(mid, b.u0 + b.label_w) + 6)
        return (b.u0 - b.label_w - 14, mid + 6)

    def _mid(self, b: _Band) -> float:
        """Where a rising band has left its level: half way along its curve."""
        start = max(self.stations[b.k].u - self.run, b.u0)
        return start + (b.u1 - start) / 2

    def _occupy(self, b: _Band) -> float:
        """Room across the flow that the band and its label need."""
        if self.tb:
            return b.t
        below = b.big or b.kind == "branch"
        return b.t + 5 + b.label_h if below else max(b.t, b.label_h)

    def lanes(self) -> None:
        bands = self.bands
        for b in bands:
            self._extents(b)
            b.span = self._span(b)
        used: dict[tuple[int, int], list[tuple[float, float]]] = {}
        load = {1: 0.0, -1: 0.0}
        flat = {b.rejoin for b in bands if b.kind == "branch" and b.flush and b.rejoin is not None}
        fed = {b.k for b in bands if b.kind != "branch" and b.k not in flat}

        def priority(b: _Band) -> int:
            return 0 if b.flush else 2 if b.kind == "branch" else 1

        for i in sorted(range(len(bands)), key=lambda n: priority(bands[n])):
            b = bands[i]
            options = (1, -1) if self.tb and self.alternate and b.kind != "branch" else (1,)
            if self.tb and i in self.signs and b.kind != "branch":
                options = (self.signs[i],)
            if self._opposite(b, flat, fed):
                options = (-1,)
            choice: tuple[tuple[int, float, int], int] | None = None
            for sign in options:
                n = 0
                while any(_spans_meet(b.span, x) for x in used.get((sign, n), [])):
                    n += 1
                rank = (n, load[sign], -sign)
                if choice is None or rank < choice[0]:
                    choice = (rank, sign)
            assert choice is not None
            b.level, b.sign = choice[0][0], choice[1]
            used.setdefault((b.sign, b.level), []).append(b.span)
            load[b.sign] += b.t
        for b in bands:
            cum = 0.0
            for m in range(b.level):
                under = [
                    self._occupy(o)
                    for o in bands
                    if (o.sign, o.level) == (b.sign, m) and _spans_meet(b.span, o.span)
                ]
                if under:
                    cum += max(under) + STACK_GAP
            base = self.half_span(b.u0, b.u1)
            off = b.t / 2 + FLUSH_GAP if b.flush or b.big else max(self.lane, b.t / 2 + 12)
            b.v = b.sign * (base + off + cum)

    def _opposite(self, b: _Band, flat: set[int], fed: set[int]) -> bool:
        """Left to right: a band keeps off the lane that another band of its station holds.

        A side input of a station that a flush branch joins goes above the spine, so that
        it crosses no band. A branch out goes above when the next station has side inputs.
        """
        if b.kind == "branch":
            return not self.tb and not b.flush and b.k + 1 in fed
        return b.k in flat and (self.pin or not self.tb)

    def centre(self, b: _Band) -> list[Point]:
        """The centre line of a band in (u, v)."""
        st = self.stations
        s = st[b.k]
        sg = b.sign
        if b.kind == "branch":
            if b.flush:
                return [(b.u0, b.v), (b.u1, b.v)]
            length = max(self.trans, 2 * b.t)
            edge = sg * max(self.w_at(b.k) / 2 - b.t / 2, 0.0)
            out = _smooth(b.u0, edge, b.u0 + length, b.v)
            if b.rejoin is None:
                return [*out, (b.u1, b.v)]
            r = st[b.rejoin]
            back = sg * max(self.w_at(b.rejoin - 1) / 2 - b.t / 2, 0.0)
            return out + _smooth(r.u - length, b.v, r.u, back)
        grows = self._grows(b.k)
        wj = self.w_at(b.k) if grows else self.w_at(b.k - 1) if b.k else self.w_at(b.k)
        inset = sum(
            o.t
            for o in self.bands
            if o.kind != "branch" and (o.k, o.sign) == (b.k, b.sign) and o.level > b.level
        )
        end = sg * max(wj / 2 - b.t / 2 - inset, 0.0)
        start = max(s.u - self.run, b.u0)
        pts = [(b.u0, b.v)] if start > b.u0 else []
        return pts + _smooth(start, b.v, b.u1, end)

    def build_geometry(self) -> None:
        """Band shapes, labels and bounds, in figure axes."""
        self.segments = self._spine_segments()
        self.polys = [self._rel_poly(poly) for _, _, _, poly in self.segments]
        if not self.stations:
            return
        self.lanes()
        for b in self.bands:
            b.uv = self.centre(b)
            self.polys.append(self._rel_poly(self._ribbon(b)))
        self.place_stub()
        if not self.tb:  # the notes rise above the bands that run over the spine
            lift = [abs(b.v) + b.t / 2 + b.label_h + 14 for b in self.bands if b.sign < 0]
            self.above = max([0.0, *lift]) - self.wmax / 2 - 12
            self.above = max(self.above, 0.0)
        self.leaders = self._leaders()
        self.place_labels()
        self._bounds()

    # ---- the loss stub and the split band

    def _stubs(self, reading: _Reading) -> list[_Stub]:
        """Where something leaves the flow: targets of a manifest, or a band a spec splits.

        A spec that states coverage splits the band that enters the step, when that band is the
        spine: the station after it is ``arrive / total`` of the entering width and the part left
        out is a band of ``left_out / total`` of it. With no count in the spec it is the dashed
        stub. A band that is not the spine leaves as a stub of no width.
        """
        out: list[_Stub] = []
        kind = cov.stub_kind(self.plan)
        if kind is not None:
            at = cov.facts(self.plan).step_id
            for k, st in enumerate(self.stations):
                if (st.step.id == at) if kind == "loss" else (st.step.op == "contract"):
                    out.append(_Stub(k, kind, cov.loss_label(self.plan, short=True) or ("", "")))
                    break
        for e in cov.stated_splits(self.plan):
            where = self._station_of(e.step_id, reading)
            if where is None:
                continue
            text = cov.stated_label(e)
            if e.lost is None:
                out.append(_Stub(where, "unrecorded", text))
                continue
            step = self.stations[where].step
            holds = {
                o.name
                for s in self.plan.steps
                for o in s.outputs
                if any(d.name == e.dim for d in o.dims)
            }
            first = next((n for n in step.inputs if n in holds), None)
            spine = dimflow.spine_input(self.plan, step, reading.place) if where else None
            before = self.stations[where - 1].w if where else None
            if first is None or first != spine or before is None:
                out.append(_Stub(where, "loss", text))
                continue
            out.append(_Stub(where, "split", text, before * e.lost / e.total))
            self.stations[where].w = before * (e.arrive or 0) / e.total
        return out

    def _station_of(self, step_id: str, reading: _Reading) -> int | None:
        """The station of a step, else the first station that reads what the step makes."""
        for k, st in enumerate(self.stations):
            if st.step.id == step_id:
                return k
        made = {o.name for s in self.plan.steps if s.id == step_id for o in s.outputs}
        for k, st in enumerate(self.stations):
            if made & set(reading.place.side.get(st.step.id, ())):
                return k
        return len(self.stations) - 1 if self.stations else None

    def place_stub(self) -> None:
        """Place each stub on the lower side of the band, else the upper, clear of other bands.

        A stub of no width never changes a band. Left to right it leaves 12 px after the taper.
        Top to bottom it leaves the right edge, 24 px below the station. A second stub at one
        station keeps clear of the first.
        """
        label_h = 31.0
        taken: list[Rect] = []
        for n, st in enumerate(self.stubs):
            s = self.stations[st.k]
            half = self.w_at(st.k) / 2
            wide = st.width
            if self.tb:
                u = s.u + STUB_TB + 40.0 * sum(1 for t in self.stubs[:n] if t.k == st.k)
                st.sign = -1
                x1, y = self.rel(u, -(half + STUB_LEN))
                x = x1 + max(STUB_BAR, st.w) / 2 + 8.0
                st.rect = (x - 8.0, y - 13.0, x + wide, y + 18.0)
                st.label = (x, y - 2.0, y + 12.0)
                st.u = u
                taken.append(st.rect)
                continue
            u = s.u + TAPER + STUB_GAP
            rest = self.polys[len(self.segments) :]
            for sign in (1, -1):
                lo, hi = (
                    (half + 2.0, half + 2.0 + label_h)
                    if sign > 0
                    else (-half - 2.0 - label_h, -half - 2.0)
                )
                rect = (u - STUB_BAR / 2, lo, u + 8.0 + wide, hi)
                st.sign, st.rect, st.u = sign, rect, u
                top = lo + 14.0
                st.label = (u + 8.0, top, top + 14.0)
                if not any(_hits(rect, p) for p in rest) and not any(_meet(rect, t) for t in taken):
                    break
            taken.append(st.rect or rect)

    def stub_marks(self, g: Canvas) -> None:
        """Each stub: a 1 px ink line, or a band, an 8 px end bar across it, and two label lines."""
        c, mn = self.theme.colors, self.theme.minard
        for st in self.stubs:
            if st.rect is None:
                continue
            half = self.w_at(st.k) / 2
            sg, u = st.sign, st.u
            v1 = sg * (half + STUB_LEN)
            if st.kind == "split":
                w = max(st.w, 1.0) / 2
                edge = [(u - w, sg * half), (u - w, v1), (u + w, v1), (u + w, sg * half)]
                self.polygon(g, edge, mn.side, c.ink if self.inspect else None)
                if not self.inspect:
                    for x in (u - w, u + w):
                        (xa, ya), (xb, yb) = self.xy(x, sg * half), self.xy(x, v1)
                        g.line(xa, ya, xb, yb, stroke=c.ink, sw=OUTLINE, dash=DASH, cap="butt")
            else:
                dash = DASH if st.kind == "unrecorded" else None
                (x0, y0), (x1, y1) = self.xy(u, sg * half), self.xy(u, v1)
                g.line(x0, y0, x1, y1, stroke=c.ink, sw=1.0, dash=dash, cap="butt")
            bar = [(u - STUB_BAR / 2, v1 - 1), (u + STUB_BAR / 2, v1 - 1)]
            bar += [(u + STUB_BAR / 2, v1 + 1), (u - STUB_BAR / 2, v1 + 1)]
            g.polygon([self.xy(a, b) for a, b in bar], fill=c.ink)
            x, base1, base2 = st.label
            first, second = st.text
            _note_line(first).draw(g, x + self.ox, base1 + self.oy, fill=c.ink, anchor="start")
            g.text(
                x + self.ox,
                base2 + self.oy,
                second,
                size=CAP,
                fill=c.ink,
                family="mono",
                anchor="start",
            )

    def _leaders(self) -> list[list[Point]]:
        """The hairline of each station as a thin polygon. A label keeps off it."""
        reach = max(
            [
                self.wmax / 2 + 12,
                *(abs(b.v) + b.t / 2 + 2 * b.label_h + ROW_GAP + 14 for b in self.bands),
            ]
        )
        top = -(self.wmax / 2 + 12 + self.above)
        out: list[list[Point]] = []
        for s in self.stations:
            if self.tb:
                box = [
                    (s.u - 0.5, 0.0),
                    (s.u + 0.5, 0.0),
                    (s.u + 0.5, -LEADER),
                    (s.u - 0.5, -LEADER),
                ]
            else:
                box = [(s.u - 0.5, top), (s.u + 0.5, top), (s.u + 0.5, reach), (s.u - 0.5, reach)]
            out.append(self._rel_poly(box))
        return out

    def _edges(self, b: _Band) -> tuple[list[Point], list[Point]]:
        """The two edges of a band in (u, v), first to last."""
        half = max(b.t, FLOOR) / 2
        if b.kind == "branch" and b.flush and b.rejoin is not None:
            # A band beside the spine: it leaves the edge of the spine with the taper of
            # the spine, runs straight and tapers back into the next station.
            (u0, v), (u1, _) = b.uv[0], b.uv[-1]
            near, far = v - b.sign * half, v + b.sign * half
            run = min(TAPER, (u1 - u0) / 2)
            return (
                [(u0, near), (u1, near)],
                [(u0, near), (u0 + run, far), (u1 - run, far), (u1, near)],
            )
        return [(u, v - half) for u, v in b.uv], [(u, v + half) for u, v in b.uv]

    def _ribbon(self, b: _Band) -> list[Point]:
        a, z = self._edges(b)
        return a + z[::-1]

    def _rel_poly(self, poly: Sequence[Point]) -> list[Point]:
        return [self.rel(u, v) for u, v in poly]

    # ---- labels

    def _rect(self, b: _Band, how: str) -> tuple[Rect, str]:
        w, h = b.label_w, b.label_h
        xs, ys = self.rel(*b.uv[0])
        xe, ye = self.rel(*b.uv[-1])
        t = max(b.t, FLOOR)
        if not self.tb:
            if how == "left":
                return (xs - 6 - w, ys - h / 2, xs - 6, ys + h / 2), "end"
            if how.startswith("slide"):  # left of the start, clear of the hairline of a station
                gap = 6 + 8 * int(how[5:].removesuffix("r2"))
                drop = h + ROW_GAP if how.endswith("r2") else 0.0  # a second row of labels
                return (xs - gap - w, ys - h / 2 + drop, xs - gap, ys + h / 2 + drop), "end"
            if how == "below_start":
                return (xs, ys + t / 2 + 5, xs + w, ys + t / 2 + 5 + h), "start"
            if how == "above_start":
                return (xs, ys - t / 2 - 5 - h, xs + w, ys - t / 2 - 5), "start"
            if how == "right_end":
                top = ye - t / 2 + 6 if b.flush else ye - h / 2
                return (xe + 6, top, xe + 6 + w, top + h), "start"
            return (xe - w, ye + t / 2 + 5, xe, ye + t / 2 + 5 + h), "end"
        left = b.sign > 0
        inner = xs + t / 2 if left else xs - t / 2
        if how.startswith("in"):
            row = int(how[2:] or 0)
            bottom = ys - 5 - row * (h + 8)
            if left:
                return (xs - t / 2, bottom - h, xs - t / 2 + w, bottom), "start"
            return (xs + t / 2 - w, bottom - h, xs + t / 2, bottom), "end"
        if how.startswith("above"):
            row = int(how[5:] or 0)
            bottom = ys - 5 - row * (h + 8)
            if left:
                return (inner - 6 - w, bottom - h, inner - 6, bottom), "end"
            return (inner + 6, bottom - h, inner + 6 + w, bottom), "start"
        if how == "beside":
            if left:
                return (xs - t / 2 - 6 - w, ys - 2, xs - t / 2 - 6, ys - 2 + h), "end"
            return (xs + t / 2 + 6, ys - 2, xs + t / 2 + 6 + w, ys - 2 + h), "start"
        inner_e = xe + t / 2 if left else xe - t / 2
        top = ye + 5
        if left:
            return (inner_e - w, top, inner_e, top + h), "end"
        return (inner_e, top, inner_e + w, top + h), "start"

    def _ways(self, b: _Band) -> list[str]:
        if self.tb:
            if b.kind == "branch" and not b.flush:
                return ["below_end", "in0", "above0", "above1", "beside"]
            if b.flush:
                return ["in0", "above0", "below_end", "above1", "above2", "in1", "beside"]
            return ["in0", "in1", "in2", "above0", "above1", "above2", "beside"]
        if b.kind == "branch":
            if b.flush:
                if b.rejoin is not None:
                    return ["below_start", "below_end", "right_end"]
                return ["right_end", "below_start", "below_end"]
            if b.rejoin is None:
                return ["right_end", "below_end", "below_start"]
            return ["below_start", "below_end"]
        if b.sign < 0:
            return ["above_start", "left", "below_start"]
        slides = [f"slide{n}" for n in range(1, 11)]
        rows = [f"slide{n}r2" for n in range(0, 11)]  # when the first row has no free place
        ways = ["below_start", "left", *slides] if b.big else ["left", "below_start", *slides]
        return [*ways, *rows]

    def place_labels(self) -> None:
        placed: list[Rect] = [st.rect for st in self.stubs if st.rect is not None]
        for b in sorted(self.bands, key=lambda x: x.kind == "branch"):
            chosen: tuple[Rect, str] | None = None
            for how in self._ways(b):
                rect, anchor = self._rect(b, how)
                clear = not any(_hits(rect, p) for p in [*self.polys, *self.leaders])
                if clear and not any(_meet(rect, r) for r in placed):
                    chosen = (rect, anchor)
                    break
            if chosen is None:
                chosen = self._rect(b, self._ways(b)[0])
            b.rect, b.anchor = chosen
            placed.append(b.rect)

    def _bounds(self) -> None:
        xs = [p[0] for poly in self.polys for p in poly]
        ys = [p[1] for poly in self.polys for p in poly]
        for b in self.bands:
            xs += [b.rect[0], b.rect[2]]
            ys += [b.rect[1], b.rect[3]]
        for st in self.stubs:
            if st.rect is not None:
                xs += [st.rect[0], st.rect[2]]
                ys += [st.rect[1], st.rect[3]]
        lo, hi = min(xs), max(xs)
        if self.tb:
            self.ox = MARGIN - min(lo, -self.wmax / 2)
            sides = [
                p[0]
                for b, poly in zip(
                    self.bands, self.polys[len(self.polys) - len(self.bands) :], strict=True
                )
                if b.sign < 0
                for p in poly
            ]
            sides += [b.rect[2] for b in self.bands if b.sign < 0]
            reach = max([self.wmax / 2, *sides])
            self.nx = max(self.wmax / 2 + 16, reach + 12)
            for st in self.stubs:
                if st.rect is not None:
                    self.nx = max(self.nx, st.rect[2] + 12)
            self.top = min(min(ys), -self.note_h / 2 - 4)
            self.bottom = max(max(ys), self.u_end)
            self.right = self.ox + self.nx + self.notes_w + MARGIN
        else:
            self.ox = MARGIN - min(lo, 0.0)
            self.top = -(self.wmax / 2 + self.note_h + 16 + self.above)
            self.bottom = max(max(ys), self.wmax / 2 + 16)
            self.right = max(self.ox + self.u_end + 96.0, self.ox + hi + MARGIN)

    def natural_width(self) -> float:
        return self.right if not self.tb else 0.0

    def width_est(self) -> float:
        return self.right

    # ---- title and key

    def subtitle(self) -> str:
        if self.rowed and self.inspect:
            return SUBTITLE_ROWS
        split = any(st.kind == "split" for st in self.stubs)
        if not self.inspect:
            if is_document(self.plan):  # a document plan is no concept: it records no counts
                return SUBTITLE_DOCUMENT
            return SUBTITLE_CONCEPT.replace(SAME_WIDTH, SPLIT_WIDTH) if split else SUBTITLE_CONCEPT
        grows = any(self._grows(k) for k in range(len(self.stations)))
        text = SUBTITLE + (SUBTITLE_GROWS if grows else "")
        text += SUBTITLE_DECLARED if self.declared else ""
        return text + (SUBTITLE_SPLIT if split else "")

    def head(self, total: float) -> float:
        c = self.theme.colors
        hook = PRESET_HOOK.get()
        sub = self.subtitle()
        if hook is not None:
            hook.title = self.model.title
            hook.subtitle = " ".join(t for t in (self.model.subtitle, sub) if t)
            y = 24.0
        else:
            g = self.scene.group(role="title")
            inner = total - 2 * MARGIN
            y = 40.0
            for line in wrap(self.model.title, inner, SIZE["title"], "sans", 600):
                g.text(MARGIN, y, line, size=SIZE["title"], fill=c.ink, weight=600)
                y += SIZE["title"] * 1.25
            y += 2
            for words in (self.model.subtitle or "", sub):  # the spec's own subtitle first
                for line in wrap(words, inner, 13.0) if words else []:
                    g.text(MARGIN, y, line, size=13.0, fill=c.muted)
                    y += 18
            y += 8
        if self.inspect and self.nmax > 0:
            y = self.key(y, total - 2 * MARGIN)
        words = self.symbol_key()
        if words:
            group = self.scene.group(role="symbol-key")
            y = (
                paragraph(group, MARGIN, y + 20, words, total - 2 * MARGIN, size=CAP, fill=c.muted)
                - CAP * 0.4
            )
        lines = cov.key_lines(self.plan)
        if lines:  # under the scale key, before the INCOMPLETE block
            group = self.scene.group(role="coverage-key")
            y = coverage_key(group, self.theme, lines, x=MARGIN, y=y + 4, width=total - 2 * MARGIN)
        return gaps_below(
            self.scene,
            self.model,
            self.theme,
            x=MARGIN,
            y=y + 12,
            width=total - 2 * MARGIN,
            coverage=False,
        )

    def symbol_key(self) -> str:
        """One line that names every symbol the figure prints, from the titles of the arrays.

        Only a plan of a config has them: a document plan prints titles, not symbols."""
        if is_document(self.plan):
            return ""
        drawn = {o.name for s in self.plan.steps for o in s.outputs}
        seen: dict[str, str] = {}
        for a in self.plan.arrays:
            if a.name not in drawn or not a.symbol or a.symbol in seen:
                continue
            meaning = (a.meaning or "").split(" · ")[0].strip().rstrip(".")
            words = [w for w in meaning.split() if w != a.symbol]
            if not words or re.search(r"\.\w+$", meaning):  # a file name names no quantity
                continue
            first = words[0]
            if not (len(words) > 1 and words[1][:1].isupper()):
                first = first[:1].lower() + first[1:]
            seen[a.symbol] = " ".join([first, *words[1:]])
        return " · ".join(f"{sym} {text}" for sym, text in seen.items())

    def key(self, y: float, inner: float) -> float:
        """Bands of 96 px at 10^f, 10^(f-1) and 10^(f-2) cells, each ending in the 24 px taper."""
        c = self.theme.colors
        g = self.scene.group(role="scale-key")
        top = math.floor(math.log10(self.nmax))
        sizes = [10**e for e in (top, top - 1, top - 2) if e >= 0]
        # A band at the floor is drawn once, as the floor: two keys of one width say nothing.
        # When every band of the figure is at the floor, two larger counts show the scale.
        above = [n for n in sizes if band_width(n) > FLOOR]
        if not above:
            above = [100_000, 10_000]
        floor = int((FLOOR / K) ** 2)
        widths = [band_width(n) for n in above]
        texts = [f"{n:,} ({_fmt(round(band_width(n), 1))} px)" for n in above]
        if any(st.w is not None and st.w <= FLOOR for st in self.stations):
            widths.append(FLOOR)  # a band of the figure is at the floor: the key shows it
            texts.append(f"{floor:,} or fewer ({_fmt(FLOOR)} px)")
        extent = [KEY_LEN + 8 + text_width(t, CAP, "mono") for t in texts]
        row = sum(extent) + 24.0 * (len(texts) - 1) <= inner
        x, cy = MARGIN, y
        for i, w in enumerate(widths):
            mid = (y + widths[0] / 2) if row else cy + w / 2
            nxt = widths[i + 1] if i + 1 < len(widths) else FLOOR
            top_edge = [(x, mid - w / 2), (x + KEY_LEN - TAPER, mid - w / 2)]
            top_edge.append((x + KEY_LEN, mid - nxt / 2))
            poly = top_edge + [(px, 2 * mid - py) for px, py in top_edge[::-1]]
            g.polygon(poly, fill=self.theme.minard.band, stroke=c.ink, sw=OUTLINE)
            g.text(x + KEY_LEN + 8, mid + 4, texts[i], size=CAP, fill=c.muted, family="mono")
            if row:
                x += extent[i] + 24
            else:
                cy += max(w, 14.0) + 10
        return (y + widths[0]) if row else cy - 10

    # ---- marks

    def _spine_segments(self) -> list[tuple[str, int, list[Point], list[Point]]]:
        """Runs of the spine: kind, first station, top edge and polygon. ``line`` is unknown."""
        st = self.stations
        out: list[tuple[str, int, list[Point], list[Point]]] = []
        k = 0
        while k < len(st):
            end = st[k + 1].u if k + 1 < len(st) else self.u_end
            if st[k].w is None:
                box = [(st[k].u, -0.75), (end, -0.75), (end, 0.75), (st[k].u, 0.75)]
                out.append(("line", k, [(st[k].u, 0.0), (end, 0.0)], box))
                k += 1
                continue
            j = k
            while j + 1 < len(st) and st[j + 1].w is not None:
                j += 1
            top: list[Point] = [(st[k].u, -self.w_at(k) / 2)]
            for m in range(k + 1, j + 1):
                top += [(st[m].u, -self.w_at(m - 1) / 2), (st[m].u + TAPER, -self.w_at(m) / 2)]
            top.append((st[j + 1].u if j + 1 < len(st) else self.u_end, -self.w_at(j) / 2))
            bottom = [(u, -v) for u, v in top]
            out.append(("band", k, top, top + bottom[::-1]))
            k = j + 1
        return out

    def path_d(self, pts: Sequence[Point]) -> str:
        out = []
        for i, (u, v) in enumerate(pts):
            x, y = self.xy(u, v)
            out.append(f"{'M' if i == 0 else 'L'}{_fmt(x)} {_fmt(y)}")
        return " ".join(out)

    def polygon(self, g: Canvas, poly: Sequence[Point], fill: str, stroke: str | None) -> None:
        g.polygon([self.xy(u, v) for u, v in poly], fill=fill, stroke=stroke, sw=OUTLINE)

    def spine_band(self, g: Canvas) -> None:
        c, mn = self.theme.colors, self.theme.minard
        for kind, _, top, poly in self.segments:
            if kind == "line":
                g.path(self.path_d(top), stroke=c.ink, sw=1.0, dash=DASH, cap="butt")
                x, y = self.xy((top[0][0] + top[1][0]) / 2, 0.0)
                dx, dy = (6.0, 0.0) if self.tb else (0.0, -6.0)
                g.text(x + dx, y + dy, "?", size=CAP, fill=c.muted, family="mono", anchor="middle")
            elif self.inspect:
                self.polygon(g, poly, mn.band, c.ink)
            else:
                self.polygon(g, poly, mn.band, None)
                for edge in (top, [(u, -v) for u, v in top]):
                    g.path(self.path_d(edge), stroke=c.ink, sw=OUTLINE, dash=DASH, cap="butt")

    def side_bands(self, g: Canvas) -> None:
        c, mn = self.theme.colors, self.theme.minard
        for b in self.bands:
            if b.kind == "external" or (self.inspect and b.w is None):
                g.path(self.path_d(b.uv), stroke=c.ink, sw=1.0, dash=DASH, cap="butt")
            elif self.inspect and b.t < THIN:
                g.path(self.path_d(b.uv), stroke=c.ink, sw=b.t, cap="butt")
            else:
                a, z = self._edges(b)
                self.polygon(g, a + z[::-1], mn.side, c.ink if self.inspect else None)
                if not self.inspect:
                    for edge in (a, z):
                        g.path(self.path_d(edge), stroke=c.ink, sw=OUTLINE, dash=DASH, cap="butt")

    def band_labels(self, g: Canvas) -> None:
        c = self.theme.colors
        for b in self.bands:
            x0, y0, x1, _ = b.rect
            x = (x1 if b.anchor == "end" else x0) + self.ox
            base = y0 + self.oy + b.asc
            b.head.draw(g, x, base, fill=c.ink, anchor=b.anchor)
            for n, line in enumerate(b.lines, 1):
                g.text(
                    x, base + n * CAP_PITCH, line, size=CAP, fill=c.ink, family="mono",
                    anchor=b.anchor,
                )  # fmt: skip

    def notes(self, g: Canvas, bottom: float) -> None:
        c = self.theme.colors
        for k, s in enumerate(self.stations):
            if self.tb:
                nx = self.ox + self.nx
                y = s.u + self.oy - (s.height - CAP_PITCH) / 2 + PITCH - 6
                anchor = "start"
            else:
                nx = s.u + self.ox
                y = bottom - s.height + PITCH - 4
                anchor = "start" if k == 0 else "middle"
            s.head.draw(g, nx, y, fill=c.ink, anchor=anchor)
            y += PITCH
            for w in s.words:
                _note_line(w).draw(g, nx, y, fill=c.ink, anchor=anchor)
                y += PITCH
            if s.alt:
                g.text(
                    nx, y, s.alt, size=NOTE, fill=c.ink, family="math", italic=True, anchor=anchor
                )
                y += PITCH
            y -= 2
            for r in s.reads:
                g.text(nx, y, r, size=CAP, fill=c.muted, family="mono", anchor=anchor)
                y += CAP_PITCH
            g.text(nx, y, s.count, size=CAP, fill=c.ink, family="mono", anchor=anchor)
            for r in s.partial:
                y += CAP_PITCH
                g.text(nx, y, r, size=CAP, fill=c.ink, family="mono", anchor=anchor)

    def chart(self, g: Canvas, y: float) -> tuple[float, dict[int, float]]:
        """The lower chart. Returns the y of its floor and the y of each station point."""
        c = self.theme.colors
        pts = {k: s.n for k, s in enumerate(self.stations) if s.n}
        if not pts:
            return y, {}
        lo = math.floor(math.log10(min(pts.values())))
        hi = max(math.ceil(math.log10(max(pts.values()))), lo + 1)
        g.text(
            MARGIN, y, CHART_HEAD_ROWS if self.rowed else CHART_HEAD, size=SIZE["label"], fill=c.ink
        )
        floor_y = y + 24 + (hi - lo) * DECADE
        x1 = self.u_end + self.ox
        for e in range(lo, hi + 1):
            ry = floor_y - (e - lo) * DECADE
            g.line(MARGIN, ry, x1, ry, stroke=c.hair, sw=0.5)
            g.text(x1 + 8, ry + 4, _decade(e), size=CAP, fill=c.muted, family="mono")
        ys = {k: floor_y - (math.log10(n) - lo) * DECADE for k, n in pts.items()}
        run: list[Point] = []
        for k, s in enumerate(self.stations):
            if k in ys:
                run.append((s.u + self.ox, ys[k]))
                if k + 1 < len(self.stations) and (k + 1) in ys:
                    continue
            if len(run) > 1:
                d = " ".join(
                    f"{'M' if i == 0 else 'L'}{_fmt(a)} {_fmt(b)}" for i, (a, b) in enumerate(run)
                )
                g.path(d, stroke=c.ink, sw=1.25, cap="butt")
            run = []
        for k, v in ys.items():
            g.circle(self.stations[k].u + self.ox, v, 3.0, fill=c.ink)
        return floor_y, ys

    # ---- page

    def render(self, total: float) -> None:
        scene = self.scene
        inner = total - 2 * MARGIN
        y = self.head(total)
        if not self.stations:
            self.footer(y + 8, inner)
            scene.fit(margin=MARGIN, min_width=total)
            scene.meta["layout"] = "minard"
            scene.meta["minard"] = self.meta()
            return
        self.oy = y - self.top if not self.tb else y + 8 - self.top
        end = self.oy + self.bottom
        under = scene.group(role="bands")
        self.side_bands(under)
        self.spine_band(under)
        self.band_labels(scene.group(role="band-labels"))
        self.stub_marks(scene.group(role="coverage"))
        chart = self.inspect and self.full and bool(self.layout.opt["chart"]) and not self.tb
        ys: dict[int, float] = {}
        floor_y = end
        if chart:
            floor_y, ys = self.chart(scene.group(role="chart"), end + 48)
        marks = scene.group(role="stations")
        note_bottom = self.oy - self.wmax / 2 - 12 - self.above
        for k, s in enumerate(self.stations):
            c = self.theme.colors
            if self.tb:
                x = self.ox + self.nx - 6
                marks.line(self.ox, s.u + self.oy, x, s.u + self.oy, stroke=c.edge, sw=0.5)
            else:
                span = max(self.w_at(k), self.w_at(max(k - 1, 0))) / 2 + 6
                low = ys.get(k, self.oy + span)
                marks.line(
                    s.u + self.ox, note_bottom + 2, s.u + self.ox, low, stroke=c.edge, sw=0.5
                )
        self.notes(scene.group(role="notes"), note_bottom)
        self.footer((floor_y if chart else end) + 32, inner)
        scene.fit(margin=MARGIN, min_width=total)
        scene.meta["layout"] = "minard"
        scene.meta["minard"] = self.meta()

    def footer(self, y: float, inner: float) -> None:
        c = self.theme.colors
        self.scene.group(role="credit").text(MARGIN, y, CREDIT, size=CAP, fill=c.muted)
        split = any(st.kind == "split" for st in self.stubs)
        concept = STYLE_SENTENCE_CONCEPT
        if split:
            concept = concept.replace(
                "so every band has the same width.",
                "so every band has one width, except where the spec states coverage.",
            )
        extra = [] if self.inspect else [concept]
        stated = cov.footer_line(self.plan)
        if stated:
            extra.append(stated)
        note = dimflow.external_note(self.plan)
        if note:
            extra.append(note)
        f = self.facts
        if f.not_drawn:
            extra.append("Not drawn: " + ", ".join(_entry(e) for e in f.not_drawn) + ".")
        guards = guards_line(plan_for(self.model, declared=True))
        if guards:
            extra.append(guards)
        if f.sinks:
            extra.append("Sinks off the spine: " + ", ".join(_entry(e) for e in f.sinks) + ".")
        footer(
            self.scene, self.model, self.theme, x=MARGIN, y=y + 12, width=inner,
            detail=self.detail, extra=extra, node_notes=True,
            scale=STYLE_SENTENCE if self.inspect else None,
        )  # fmt: skip

    def meta(self) -> dict[str, Any]:
        found = self._meta()
        if self.stubs:
            found["stubs"] = [
                {"station": self.stations[st.k].step.number, "kind": st.kind, "width": st.w}
                for st in self.stubs
            ]
        return found

    def _meta(self) -> dict[str, Any]:
        return {
            "direction": "TB" if self.tb else "LR",
            "k": K,
            "mode": self.plan.mode,
            "rows": self.rowed,
            "stations": [
                {
                    "number": s.step.number,
                    "array": s.out.name if s.out else None,
                    "cells": s.n,
                    "width": s.w,
                    "changes": list(s.words),
                    "alt": s.alt,
                }
                for s in self.stations
            ],
            "bands": [
                {
                    "kind": b.kind,
                    "array": b.name,
                    "cells": b.n,
                    "width": b.w,
                    "station": b.k,
                    "sign": b.sign,
                }
                for b in self.bands
            ],
            "again": [
                {"array": a.name, "from": self.stations[a.src].step.number, "to": a.number}
                for a in self.facts.again
            ],
            "drawn": list(self.facts.drawn),
            "not_drawn": [list(e) for e in self.facts.not_drawn],
            "sinks": [list(e) for e in self.facts.sinks],
        }


@register("minard")
class Minard(Layout):
    """Figurative map: one band, as wide as the square root of its cells."""

    supports = {"flow"}
    tracks = False
    draws_nodes = False
    options = {"output": None, "chart": True}

    def __init__(self, **options: Any) -> None:
        super().__init__(**options)
        chart = self.opt["chart"]
        if isinstance(chart, str):
            chart = chart.strip().lower() in ("1", "true", "yes", "on")
        self.opt["chart"] = bool(chart)
        out = self.opt["output"]
        self.opt["output"] = str(out) if out else None

    @staticmethod
    def _narrow(draw: _Draw, make: Any, want: float, pin: bool = True) -> _Draw:
        """Try the sides of the side bands until the figure fits the wanted width."""
        best = draw
        free = [i for i, b in enumerate(draw.bands) if b.kind != "branch"]
        if len(free) <= 8:
            for pattern in range(2 ** len(free)):
                signs = {i: -1 if pattern >> n & 1 else 1 for n, i in enumerate(free)}
                made = make(True, True, signs, pin)
                if made.width_est() < best.width_est() - 0.5:
                    best = made
            return best
        signs = {i: draw.bands[i].sign for i in free}
        improved = True
        while improved and best.width_est() > want:
            improved = False
            for i in free:
                trial = {**signs, i: -signs[i]}
                made = make(True, True, trial, pin)
                if made.width_est() < best.width_est() - 0.5:
                    best, signs, improved = made, trial, True
        return best

    def build(self, model: SemanticModel, *, detail: str, theme: Theme) -> Scene:
        plan = plan_without_guards(
            plan_for(model, declared=True)
        )  # a guard moves no mass: one footer line
        output = self.opt["output"]
        names = sorted({o.name for s in plan.steps for o in s.outputs})
        if output is not None and output not in names:
            raise ValueError(
                f"minard: output {output!r} is not an array of the plan. Arrays: {', '.join(names)}"
            )
        reading = _Reading(plan, output)
        want = self.width

        def make(
            tb: bool,
            alternate: bool = True,
            signs: dict[int, int] | None = None,
            pin: bool = True,
        ) -> _Draw:
            made = _Draw(self, model, detail, theme, plan, reading, tb, alternate, signs, pin)
            made.build_geometry()
            return made

        tb = len(reading.facts.stations) > MAX_STATIONS or (want is not None and want <= NARROW)
        draw = make(tb)
        if not tb and want is not None and draw.natural_width() > want:
            tb = True
            draw = make(True)
        if tb and want is not None and draw.width_est() > want:
            draw = self._narrow(draw, make, want)
            if draw.width_est() > want:  # pinned sides cost width: let a band cross instead
                loose = self._narrow(make(True, True, None, False), make, want, False)
                draw = loose if loose.width_est() < draw.width_est() else draw
        draw.render(max(draw.width_est(), 480.0))
        return draw.scene
