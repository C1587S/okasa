"""Volume Sankey: how many bytes each array holds as it moves through the flow.

This is the one layout where a drawn width states a size. In inspect mode a band is ``max(2, 6 ×
log10(bytes))`` px
wide, from ``output.bytes`` of the bound plan. In concept mode every band is 8 px
wide with dashed sides. The size is printed on every band. Step bars never stack
bands: log widths do not add. An array that a later step reads again keeps one
band to its first reader and a thin branch line to the others.
"""

from __future__ import annotations

import contextlib
import itertools
import math
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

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
from okasa.provenance.tex import tex_text
from okasa.scene.notation import Line, Piece, flow, is_math, math_piece, note_paragraph, text_piece
from okasa.scene.parts import (
    NOTES_SEE_LEGEND,
    PRESET_HOOK,
    SIZE,
    coverage_key,
    gaps_below,
    plan_sentence,
    without_guards,
)
from okasa.scene.planparts import index_entries, index_key, not_drawn, stated_roles
from okasa.scene.primitives import Canvas, Scene
from okasa.scene.text import text_width, wrap
from okasa.semantics.model import SemanticModel
from okasa.semantics.stepwords import producer_lines, unchosen_heading
from okasa.themes import Theme

MARGIN = 32.0
BAR_W = 4.0
MIN_COLUMN_GAP = 160.0
LABEL_ROOM = 176.0
ROW_GAP = 56.0
FULL_LIMIT = 1600.0
PX_PER_DECADE = 6.0
MIN_WIDTH = 2.0
CONCEPT_WIDTH = 8.0
SPLIT_BASE = 30.0  # a concept band that splits by a stated count: wide enough to see the share
SPLIT_GAP = 4.0  # between the part that goes on and the part left out
UNREAD_WIDTH = 1.0
ENDPOINT_GAP = 12.0
STUB = 56.0
AXIS_W = 104.0
DASH = "2 2"
PAD = 2.0  # clear space around a label
TAG_SHIFTS = ((0, 0), (0, -14), (0, 14), (-14, 0), (0, -28), (0, 28), (-28, -14))

SCALE_SENTENCE = (
    "Band width is 6 px per factor of 10 in bytes, log scale. "
    "Widths do not add up at a step. The printed size is the measure."
)
SAME_WIDTH = "Every band has the same width."
SPLIT_WIDTH = (
    "Every band has one width, except where the spec states coverage: "
    "there the band that enters is wider and splits by count."
)
CONCEPT_SENTENCE = f"Sizes are unknown in concept mode. {SAME_WIDTH}"
NO_BYTES_SENTENCE = (
    "The spec declares sizes but no dtype, so no band has a size in bytes. " + SAME_WIDTH
)
DECLARED_SENTENCE = "Sizes come from the spec."
STATED_STUB_SENTENCE = (
    "A dashed line ending in a bar marks entries left out, with no count in the spec. "
    "It has no width."
)
DOCUMENT_SENTENCE = "The document records no bytes. Every band has the same width."
UNREAD_SENTENCE = "A dashed line is an array whose size was not read."
NO_SIZE_SENTENCE = "No size was read from the files. Every band has the same width."
STUB_SENTENCE = "A line ending in a bar marks targets that do not arrive. It has no width."
STUB_LEN = 24.0
STUB_BAR = 8.0
STUB_BAR_W = 2.0


# ------------------------------------------------------------------ sizes


def band_width(nbytes: int) -> float:
    """The width of a band in px: 6 px per factor of 10 in bytes, at least 2 px."""
    return max(MIN_WIDTH, PX_PER_DECADE * math.log10(nbytes)) if nbytes > 0 else MIN_WIDTH


def size_text(nbytes: int | None) -> str:
    """Decimal SI units with three significant figures, trailing zeros dropped.

    ``62407680`` is ``62.4 MB``, ``1136640`` is ``1.14 MB``, ``1000000`` is ``1 MB``.
    ``None`` is ``?``. Unlike :func:`okasa.provenance.text.human_bytes`, the text view
    keeps its own rounding.
    """
    if nbytes is None:
        return "?"
    units = ("B", "kB", "MB", "GB", "TB")
    value = float(nbytes)
    for k, unit in enumerate(units):
        shown = float(f"{value:.3g}")
        if shown < 1000 or k == len(units) - 1:
            text = f"{shown:.3g}" if shown < 1000 else f"{shown:.0f}"
            if "e" in text:
                text = f"{shown:.0f}"
            return f"{text} {unit}"
        value /= 1000.0
    return "?"


def ratio_text(big: int | None, small: int | None) -> str:
    """``÷ 970`` for a shrink and ``× 3.2`` for a growth, two significant figures."""
    if not big or not small:
        return ""
    ratio = big / small
    sign, value = ("÷", ratio) if ratio >= 1 else ("×", 1 / ratio)
    shown = float(f"{value:.2g}")
    return f"{sign} {shown:,.0f}" if shown >= 10 else f"{sign} {shown:.2g}"


# ------------------------------------------------------------------ the plan as units and bands


@dataclass
class _Stub:
    """Something that leaves a step and ends in a bar: targets of a manifest, or a split band.

    ``kind`` is ``loss`` or ``unrecorded`` (a line of no width), or ``split`` (a band of ``w`` px
    that the spec states: ``left_out / total`` of the band that enters).
    """

    kind: str
    text: tuple[str, str]
    w: float = 0.0
    off: float = 0.0
    dashed: bool = False
    enter: str | None = None  # the band it splits from, when it is a split of a concept figure


@dataclass
class _Unit:
    """A step, or the steps of one folded group, drawn as one bar."""

    key: str
    label: str
    number: str
    steps: list[Step] = field(default_factory=list)
    load: bool = False
    col: int = 0
    v: float = 0.0
    lo: float = 0.0
    hi: float = 0.0
    stubs: list[_Stub] = field(default_factory=list)  # what leaves from this bar


@dataclass
class _Band:
    name: str
    tex: str | None
    title: str
    number: str
    nbytes: int | None
    src: _Unit
    readers: list[_Unit] = field(default_factory=list)
    w: float = CONCEPT_WIDTH
    v_out: float = 0.0
    v_in: float = 0.0
    branch_v: dict[str, float] = field(default_factory=dict)
    extra: str = ""  # the partial-targets line, under the label of the band written

    @property
    def first(self) -> _Unit | None:
        return self.readers[0] if self.readers else None


def _folded(model: SemanticModel) -> dict[str, tuple[str, str, str]]:
    """Member id of a folded node: its node id, group number and title."""
    found: dict[str, tuple[str, str, str]] = {}
    for node in model.nodes:
        meta = getattr(node.spec, "meta", None) or {}
        info = meta.get("folded") if isinstance(meta, dict) else None
        if isinstance(info, dict):
            for member in info.get("members", ()):
                found[str(member)] = (
                    node.id,
                    str(info.get("group", "")),
                    str(info.get("title", "")),
                )
    return found


def _tex(model: SemanticModel, name: str) -> str | None:
    try:
        raw = getattr(model.node(name).spec, "symbol", None)
    except KeyError:
        return None
    if raw and "," not in raw and r"\ " not in raw and is_math(raw):
        return str(raw)
    return None


def _plain(text: str) -> str:
    return re.sub(r"[\s·]+", " ", text).strip().lower()


def _name_ok(name: str, out: Output, symbolic: bool = False) -> bool:
    """A name a reader can use: no code id, no ``result of``, not a sentence."""
    return bool(
        name
        and "_" not in name
        and not name.lower().startswith("result of")
        and name != out.name
        and len(name) <= 34
        and not (symbolic and len(name) < 7)
    )


def _title(model: SemanticModel, plan: PlanDocument, out: Output, step: Step) -> str:
    """A name for the array, never a code id.

    The meaning of the plan up to ``·`` without its own symbol. When that is a file
    name, a sentence or a code id, the short name of the spec node, then its label. A
    name that only repeats the array symbol is empty.
    """
    if is_document(plan) and step.op != "load" and step.title:
        return step.title  # a band label is the step title, never ``result of …``
    meaning = next((a.meaning for a in plan.arrays if a.name == out.name), None) or ""
    head = meaning.split(" · ")[0].strip().rstrip(".")
    if out.symbol:
        head = re.sub(rf"(?<!\w){re.escape(out.symbol)}(?!\w)", "", head)
    head = " ".join(head.split())
    if head and "+" not in head and not re.search(r"\.[A-Za-z0-9]{2,8}(\s|$)", head):
        candidates = [head]
    else:
        candidates = []
    spec = None
    with contextlib.suppress(KeyError):
        spec = model.node(out.name).spec
    if spec is not None:
        candidates += [getattr(spec, "short", None) or "", getattr(spec, "label", None) or ""]
    if step.op != "load" and step.title:
        candidates.append(step.title)
    symbols = {_plain(out.symbol or "")}
    if spec is not None and getattr(spec, "symbol", None):
        symbols.add(_plain(tex_text(spec.symbol)))
    symbolic = bool(out.symbol) or bool(spec is not None and getattr(spec, "symbol", None))
    for name in candidates:
        if name and _plain(name) in symbols:
            return ""
        if _name_ok(name, out, symbolic):
            return name
    for name in sorted((n for n in candidates if n), key=len, reverse=True)[:1]:
        return name.replace("_", " ")
    return out.symbol or out.name.replace("_", " ")


def _units_and_bands(model: SemanticModel, plan: PlanDocument) -> tuple[list[_Unit], list[_Band]]:
    fold = _folded(model)
    units: dict[str, _Unit] = {}
    owner: dict[str, _Unit] = {}
    for step in plan.steps:
        key, label, number = step.id, f"{step.number} {step.op}", step.number
        if step.id in fold:
            key, group, title = fold[step.id]
            label, number = f"{group} {title}".strip(), group
        unit = units.setdefault(key, _Unit(key, label, number))
        unit.steps.append(step)
        owner[step.id] = unit
    for unit in units.values():
        unit.load = all(s.op == "load" for s in unit.steps)
    ordered = [u for u in units.values() if u.load] + [u for u in units.values() if not u.load]
    ops = [u for u in ordered if not u.load]
    for i, unit in enumerate(ops):
        unit.col = i + 1
    if not any(u.load for u in ordered):
        for unit in ops:
            unit.col -= 1
    made: dict[str, tuple[_Unit, Step, Output]] = {}
    for step in plan.steps:
        for out in step.outputs:
            made.setdefault(out.name, (owner[step.id], step, out))
    readers: dict[str, list[_Unit]] = {}
    inner: set[str] = set()
    for step in plan.steps:
        for name in step.inputs:
            if name not in made:
                continue
            src = made[name][0]
            if owner[step.id] is src:
                inner.add(name)
            elif owner[step.id].col > src.col and owner[step.id] not in readers.setdefault(
                name, []
            ):
                readers[name].append(owner[step.id])
    bands: list[_Band] = []
    for name, (src, step, out) in made.items():
        if name in inner and not readers.get(name):
            continue  # an array that stays inside a folded group
        if (
            is_document(plan)
            and not out.file
            and not readers.get(name)
            and any(o.file for o in step.outputs)
        ):
            continue  # the array a step writes and its file are one band: the file
        tex, title = _tex(model, name), _title(model, plan, out, step)
        if is_document(plan) and tex and tex_text(tex).strip().lower() in title.lower().split():
            tex = None  # a title is not repeated by its symbol: ``stack stack the rows``
        band = _Band(name, tex, title, step.number, out.bytes, src)
        band.readers = sorted(readers.get(name, []), key=lambda u: u.col)
        bands.append(band)
    return ordered, bands


@dataclass
class _Totals:
    """Bytes in (the sum of every load) and bytes out (what the plan writes)."""

    loads: int
    unread: int
    nbytes_in: int | None
    out_name: str
    outs: int
    nbytes_out: int | None


def _totals(plan: PlanDocument, bands: Sequence[_Band]) -> _Totals:
    """In is the sum of the bytes of all loads, out the outputs written to files.

    When no output has a file, out is the output of the last step in plan order.
    A load whose size was not read adds nothing and is counted as unread.
    """
    loads = [o for s in plan.steps if s.op == "load" for o in s.outputs]
    known = [o.bytes for o in loads if o.bytes is not None]
    written = [o for _, o in plan.output_files()]
    if not written:
        last = next((s for s in reversed(plan.steps) if s.outputs), None)
        written = list(last.outputs) if last is not None else []
    by_name = {b.name: b for b in bands}

    def label(o: Output) -> str:
        sym = o.symbol or ""
        if sym and "^" not in sym and "_{" not in sym and "\\" not in sym:
            return sym
        band = by_name.get(o.name)
        return band.title if band is not None and band.title else o.name.replace("_", " ")

    sizes = [o.bytes for o in written]
    unknown = any(x is None for x in sizes)
    return _Totals(
        loads=len(loads),
        unread=len(loads) - len(known),
        nbytes_in=sum(known) if known else None,
        out_name=label(written[0]) if len(written) == 1 else f"{len(written)} files",
        outs=len(written),
        nbytes_out=None if unknown or not sizes else sum(x for x in sizes if x is not None),
    )


def totals_text(t: _Totals) -> str:
    """``in: 4 loads 125 MB → out: z 63.9 kB``."""
    count = f"{t.loads - t.unread} of {t.loads} loads" if t.unread else f"{t.loads} loads"
    if t.loads == 1:
        count = "1 load"
    return f"in: {count} {size_text(t.nbytes_in)} → out: {t.out_name} {size_text(t.nbytes_out)}"


# ------------------------------------------------------------------ geometry


class _Map:
    """Maps (u along the flow, v across it) to the canvas: u is x when horizontal."""

    def __init__(self, vertical: bool) -> None:
        self.vertical = vertical

    def xy(self, u: float, v: float) -> tuple[float, float]:
        return (v, u) if self.vertical else (u, v)

    def pt(self, u: float, v: float) -> str:
        x, y = self.xy(u, v)
        return f"{x:.2f},{y:.2f}"

    def curve(self, u1: float, v1: float, u2: float, v2: float) -> str:
        """The cubic segment of a band side, from (u1, v1) to (u2, v2)."""
        du = (u2 - u1) * 0.5
        return f"C{self.pt(u1 + du, v1)} {self.pt(u2 - du, v2)} {self.pt(u2, v2)}"

    def rect(
        self, canvas: Canvas, u: float, v: float, du: float, dv: float, **style: object
    ) -> None:
        x, y = self.xy(u, v)
        w, h = (dv, du) if self.vertical else (du, dv)
        canvas.rect(x, y, w, h, **style)  # type: ignore[arg-type]


@dataclass
class _Frame:
    """Where the flow runs: ``u`` along it, ``v`` across it."""

    vertical: bool
    u0: float
    du: float
    v0: float
    v_avail: float

    def u(self, col: int) -> float:
        return self.u0 + col * self.du


Label = tuple[list[Line], str, float]


def _reason_rows(text: str, room: float) -> list[str]:
    """The reasons of a stub, on one line when they fit, else broken between reasons.

    A count stays with its word. A broken line ends with no mark."""
    rows: list[str] = []
    for part in text.split(" · "):
        joined = f"{rows[-1]} · {part}" if rows else part
        if rows and text_width(joined, SIZE["small"], "mono") <= room:
            rows[-1] = joined
        else:
            rows.append(part)
    return rows


class _Lines(list[Line]):
    """The lines of a label. ``extra`` are mono lines under the count, for the partial targets."""

    def __init__(self, items: Sequence[Line] = (), extra: Sequence[str] = ()) -> None:
        super().__init__(items)
        self.extra = list(extra)


def _label_height(lines: Sequence[Line]) -> float:
    return 18.0 * len(lines) + 14.0 + 14.0 * len(getattr(lines, "extra", ()))


def _band_path(
    m: _Map, band: _Band, u1: float, v1: float, u2: float, v2: float
) -> tuple[str, str, str]:
    """The fill and the two long sides of a band, as path data."""
    h = band.w / 2
    top = f"M{m.pt(u1, v1 - h)} {m.curve(u1, v1 - h, u2, v2 - h)}"
    low = f"M{m.pt(u1, v1 + h)} {m.curve(u1, v1 + h, u2, v2 + h)}"
    back = m.curve(u2, v2 + h, u1, v1 + h)
    return f"{top} L{m.pt(u2, v2 + h)} {back} Z", top, low


@dataclass
class _Box:
    """A region in (u, v) that a label must keep clear of, or may sit inside."""

    ua: float
    ub: float
    va: float
    vb: float
    ia: float = 0.0  # the v range that is inside the band along this slice
    ib: float = 0.0
    owner: str = ""
    kind: str = "box"  # band, line, bar or box


def _bezier(a: float, b: float, c: float, d: float, t: float) -> float:
    k = 1 - t
    return k**3 * a + 3 * k * k * t * b + 3 * k * t * t * c + t**3 * d


def _slices(
    owner: str, kind: str, w: float, u1: float, v1: float, u2: float, v2: float
) -> list[_Box]:
    """The side-by-side boxes that cover one band, in (u, v)."""
    du = (u2 - u1) * 0.5
    steps = 24
    pts = [
        (
            _bezier(u1, u1 + du, u2 - du, u2, i / steps),
            _bezier(v1, v1, v2, v2, i / steps),
        )
        for i in range(steps + 1)
    ]
    h = w / 2
    boxes = []
    for (ua, va), (ub, vb) in itertools.pairwise(pts):
        lo, hi = min(va, vb) - h, max(va, vb) + h
        boxes.append(_Box(ua, ub, lo, hi, max(va, vb) - h, min(va, vb) + h, owner, kind))
    return boxes


def _extent(
    spot: tuple[float, float, str], w: float, h: float
) -> tuple[float, float, float, float]:
    """The canvas box ``(x, y, w, h)`` of a label at a spot."""
    x, top, anchor = spot
    return (x if anchor == "start" else x - w, top, w, h)


def _blocked(box: tuple[float, float, float, float], own: str, boxes: Sequence[_Box]) -> bool:
    """True when a label box touches something it may not touch."""
    ua, ub, va, vb = box
    for o in boxes:
        if not (ua - PAD < o.ub and o.ua < ub + PAD and va - PAD < o.vb and o.va < vb + PAD):
            continue
        if o.kind == "band" and o.owner == own and o.ia <= va and vb <= o.ib:
            continue  # wholly inside its own band: allowed
        return True
    return False


@register("sankey")
class Sankey(Layout):
    """Volume Sankey: band width is the log of the bytes of each array, from inspect."""

    supports = {"flow"}

    def build(self, model: SemanticModel, *, detail: str, theme: Theme) -> Scene:
        scene = Scene(theme=theme, title=model.title)
        scene.meta["layout"] = "sankey"
        # a guard moves no mass: a footer line. A spec file gives the sizes it declares
        plan = plan_without_guards(plan_for(model, declared=True))
        model = without_guards(model)
        units, bands = _units_and_bands(model, plan)
        declared_dims = sizes_declared(plan)  # a spec file: the sizes it declares reach the layout
        sized = (plan.mode == "inspect" or declared_dims) and any(
            o.bytes is not None for s in plan.steps for o in s.outputs
        )
        mode = "inspect" if sized else "concept"
        declared = declared_dims and sized
        for band in bands:
            if mode == "concept":
                band.w = CONCEPT_WIDTH
            else:
                band.w = band_width(band.nbytes) if band.nbytes is not None else UNREAD_WIDTH
        unread = mode == "inspect" and any(b.nbytes is None for b in bands)
        stub = self._coverage(plan, units, bands)
        self._stated(plan, units, bands, mode)
        splits = any(st.kind == "split" for u in units for st in u.stubs)
        if mode == "inspect":
            sentences = [SCALE_SENTENCE]
            if declared:
                sentences.append(DECLARED_SENTENCE)
        elif is_document(plan):  # a document plan is no concept: it records no bytes
            sentences = [DOCUMENT_SENTENCE]
        elif plan.mode == "inspect":
            sentences = [NO_SIZE_SENTENCE]
        else:
            sentences = [NO_BYTES_SENTENCE if declared_dims else CONCEPT_SENTENCE]
            if splits:
                sentences = [sentences[0].replace(SAME_WIDTH, SPLIT_WIDTH)]
        if unread:
            sentences.append(UNREAD_SENTENCE)
        if stub:
            sentences.append(STUB_SENTENCE)
        if any(st.kind == "unrecorded" for u in units for st in u.stubs) and plan.stated_coverage:
            sentences.append(STATED_STUB_SENTENCE)

        ncols = max((u.col for u in units), default=0) + 1
        room = LABEL_ROOM
        labels: dict[str, Label] = {b.name: self._label(b, mode, room, theme) for b in bands}
        last = max([room] + [lb[2] for lb in labels.values()]) + 16.0 + STUB + BAR_W
        if self.width:
            total = max(float(self.width), 360.0)
        else:
            total = 2 * MARGIN + BAR_W + (ncols - 1) * (LABEL_ROOM + 20.0) + last
        fits = ncols < 2 or (total - 2 * MARGIN - BAR_W - last) / (ncols - 1) >= MIN_COLUMN_GAP
        vertical = not fits or total > FULL_LIMIT
        if vertical and not self.width:
            total = 700.0
        inner = total - 2 * MARGIN
        if vertical:
            n_loads = max(sum(1 for u in units if u.load), 1)
            room = max(72.0, min(LABEL_ROOM, (total - 2 * MARGIN - AXIS_W) / n_loads - 40.0))
        else:
            room = min(LABEL_ROOM, (total - 2 * MARGIN - BAR_W - last) / max(ncols - 1, 1) - 20.0)
        rooms = {b.name: room if (b.src.load or not vertical) else 220.0 for b in bands}
        labels = {b.name: self._label(b, mode, rooms[b.name], theme) for b in bands}
        # a word wider than its line would be cut in the middle: that label goes to the key
        forced = {
            b.name
            for b in bands
            if max([text_width(w, SIZE["label"], "sans") for w in b.title.split()] + [0.0])
            > rooms[b.name]
        }

        y = self._head(scene, model, theme, total, " ".join(sentences), mode, plan, bands, vertical)
        m = _Map(vertical)
        if vertical:
            left = MARGIN + AXIS_W
            above = max(
                (_label_height(labels[b.name][0]) for b in bands if b.src.load), default=0.0
            )
            frame = _Frame(True, y + 12.0 + above + 6.0, ROW_GAP, left, total - MARGIN - left)
        else:
            du = (total - 2 * MARGIN - BAR_W - last) / max(ncols - 1, 1)
            frame = _Frame(False, MARGIN, max(du, MIN_COLUMN_GAP), y + 12.0, 0.0)
        self._place(units, bands, labels, frame)
        end, keyed = self._draw(scene, theme, units, bands, labels, forced, m, frame, mode, total)
        end = self._key(scene, theme, keyed, mode, end + 12.0, inner)
        y = self._footer(scene, model, plan, theme, end + 24.0, inner, detail, mode)
        scene.width, scene.height = total, y + 14.0
        if any(u.stubs for u in units) and plan.stated_coverage:
            scene.meta["sankey"] = {  # the widths a spec's split gives, for a test to read
                "bands": [
                    {
                        "array": b.name,
                        "width": b.w,
                        "in": round(b.v_in, 2),
                        "out": round(b.v_out, 2),
                    }
                    for b in bands
                ],
                "splits": [
                    {"step": u.number, "kind": st.kind, "width": st.w, "at": round(u.v + st.off, 2)}
                    for u in units
                    for st in u.stubs
                ],
            }
        scene.desc = (
            f"Volume Sankey of {model.title}: {len(bands)} arrays through {len(units)} steps, "
            + (
                "band width is 6 px per factor of 10 in bytes."
                if mode == "inspect"
                else "sizes unknown, every band 8 px wide."
            )
        )
        return scene

    # ---------------------------------------------------------- coverage

    @staticmethod
    def _coverage(plan: PlanDocument, units: list[_Unit], bands: list[_Band]) -> bool:
        """Mark the bar the targets leave from, and the band that carries the partial line.

        Returns whether a stub is drawn. Nothing here sets a width.
        """
        kind = cov.stub_kind(plan)
        found = None
        if kind == "loss":
            at = cov.facts(plan).step_id
            found = next((u for u in units if any(s.id == at for s in u.steps)), None)
        elif kind == "unrecorded":
            found = next(
                (u for u in units if any(s.op == "contract" for s in u.steps)),
                None,
            )
        if found is not None and kind is not None:
            found.stubs.append(_Stub(kind, cov.loss_label(plan) or ("", "")))
        line = cov.partial_line(plan)
        if line:
            files = plan.output_files()
            last = next((s for s in reversed(plan.steps) if s.outputs), None)
            name = files[0][1].name if files else (last.outputs[-1].name if last else "")
            band = next((b for b in bands if b.name == name), None)
            if band is not None:
                band.extra = line
        return found is not None

    @staticmethod
    def _stated(plan: PlanDocument, units: list[_Unit], bands: list[_Band], mode: str) -> bool:
        """Split the band that enters a step where the spec states coverage.

        A band of ``left_out / total`` of the entering width leaves the flow and ends in a bar.
        With no counts recorded it is the dashed stub. In concept mode the bands after the step
        are ``arrive / total`` of the entering width. In sized mode a band keeps its own width,
        because log widths do not add. Returns whether something is drawn.
        """
        drawn = False
        for e in cov.stated_splits(plan):
            unit = next((u for u in units if any(s.id == e.step_id for s in u.steps)), None)
            step = next((s for s in plan.steps if s.id == e.step_id), None)
            if unit is None or step is None:
                continue
            holds = {
                o.name
                for s in plan.steps
                for o in s.outputs
                if any(d.name == e.dim for d in o.dims)
            }
            enter = next(
                (
                    b
                    for name in step.inputs
                    for b in bands
                    if b.name == name and name in holds and b.first is unit
                ),
                None,
            )
            text = cov.stated_label(e)
            if e.lost is None:
                unit.stubs.append(_Stub("unrecorded", text))
            elif enter is None:
                unit.stubs.append(_Stub("loss", text))
            else:
                concept = mode == "concept"
                if concept:  # a split of 8 px cannot be seen: the band that splits is wider
                    enter.w = SPLIT_BASE
                share = e.lost / e.total
                unit.stubs.append(
                    _Stub(
                        "split",
                        text,
                        enter.w * share,
                        dashed=concept,
                        enter=enter.name if concept else None,
                    )
                )
                if concept:
                    made = {o.name for o in step.outputs}
                    for b in bands:
                        if b.name in made and b.src is unit:
                            b.w = enter.w * (e.arrive or 0) / e.total
            drawn = True
        return drawn

    # ---------------------------------------------------------- labels

    @staticmethod
    def _label(band: _Band, mode: str, room: float, theme: Theme) -> Label:
        """Line 1 as notation and name, line 2 as text, and the widest width."""
        pieces: list[Piece] = []
        if band.tex:
            pieces.append(math_piece(band.tex, fill=theme.colors.ink))
        if band.title:
            pieces.append(text_piece(band.title, SIZE["label"], fill=theme.colors.ink))
        extra = wrap(band.extra, room, SIZE["small"], "mono") if band.extra else []
        lines = _Lines(flow(pieces, room), extra)
        size = size_text(band.nbytes) if mode == "inspect" else "?"
        second = f"{band.number} · {'bytes ?' if size == '?' else size}"  # a bare ? names nothing
        widths = [text_width(t, SIZE["small"], "mono") for t in (second, *extra)]
        return lines, second, max(widths + [ln.width for ln in lines])

    # ---------------------------------------------------------- placement

    @staticmethod
    def _place(units: list[_Unit], bands: list[_Band], labels: dict[str, Label], f: _Frame) -> None:
        """Set ``v`` of every bar and ``v_out``, ``v_in`` of every band."""
        made: dict[str, list[_Band]] = {}
        read: dict[str, list[_Band]] = {}
        for b in bands:
            made.setdefault(b.src.key, []).append(b)
            for r in b.readers:
                read.setdefault(r.key, []).append(b)

        def above(b: _Band) -> bool:
            return bool(b.readers) and b.w < _label_height(labels[b.name][0]) + 4.0

        loads = [u for u in units if u.load]
        cursor = f.v0
        pitch = 0.0
        if f.vertical and loads:
            widest = max((b.w for u in loads for b in made.get(u.key, [])), default=0.0)
            pitch = max(widest + 16.0, min(150.0, f.v_avail / len(loads)))
        for u in loads:
            outs = made.get(u.key, [])
            if f.vertical:
                u.v = cursor + max((b.w for b in outs), default=0.0) / 2
                cursor += pitch
            else:
                h, centre = 20.0, 10.0
                for b in outs:  # a narrow band carries its label above it
                    need = _label_height(labels[b.name][0])
                    if above(b):
                        need, mid = need + 4.0 + b.w, need + 4.0 + b.w / 2
                    else:
                        need, mid = max(b.w, need), max(b.w, need) / 2
                    if need > h:
                        h, centre = need, mid
                u.v = cursor + centre
                cursor += h + 18.0
            Sankey._ends(u, made, read, labels, f)
        previous = cursor
        for u in units:
            if u.load:
                continue
            ins = [b for b in read.get(u.key, []) if b.first is u]
            u.v = sum(b.v_out for b in ins) / len(ins) if ins else previous
            previous = u.v
            Sankey._ends(u, made, read, labels, f)
        if f.vertical:
            return
        # a label above a narrow band can reach over the top: move the whole figure down
        reach = min(
            (
                b.v_out - b.w / 2 - 4 - _label_height(labels[b.name][0])
                if above(b)
                else b.v_out - _label_height(labels[b.name][0]) / 2
                for b in bands
            ),
            default=f.v0,
        )
        shift = f.v0 - reach
        if shift > 0:
            for u in units:
                u.v += shift
            for b in bands:
                b.v_out += shift
                b.v_in += shift
                b.branch_v = {k: v + shift for k, v in b.branch_v.items()}

    @staticmethod
    def _ends(
        u: _Unit,
        made: dict[str, list[_Band]],
        read: dict[str, list[_Band]],
        labels: dict[str, Label],
        f: _Frame,
    ) -> None:
        """Band ends on the bar: each arrival has its own entry, 12 px from the next."""
        ins = sorted(read.get(u.key, []), key=lambda b: (b.v_out, b.name))
        outs = made.get(u.key, [])
        out_gap = ENDPOINT_GAP
        if outs and not f.vertical:
            out_gap = max(ENDPOINT_GAP, max(_label_height(labels[b.name][0]) for b in outs) + 4.0)
        lows, highs = [-1.0], [1.0]
        for b, off in zip(ins, Sankey._stack(u, ins), strict=True):
            if b.first is u:
                b.v_in = u.v + off
                lows.append(off - b.w / 2)
                highs.append(off + b.w / 2)
            else:
                b.branch_v[u.key] = u.v + off
                lows.append(off - 0.5)
                highs.append(off + 0.5)
        slots = len(outs) + len(u.stubs)
        for i, b in enumerate(outs):
            off = (i - (slots - 1) / 2) * out_gap
            b.v_out = u.v + off
            lows.append(off - b.w / 2)
            highs.append(off + b.w / 2)
        for j, st in enumerate(u.stubs):  # the outermost slots, 12 px from the last band
            st.off = (len(outs) + j - (slots - 1) / 2) * out_gap
        Sankey._split_from(u, ins, outs)
        for b in outs:
            lows.append(b.v_out - u.v - b.w / 2)
            highs.append(b.v_out - u.v + b.w / 2)
        for st in u.stubs:
            lows.append(st.off - max(st.w, 1.0) / 2)
            highs.append(st.off + max(st.w, 1.0) / 2)
        u.lo, u.hi = min(lows), max(highs)

    @staticmethod
    def _stack(u: _Unit, ins: Sequence[_Band]) -> list[float]:
        """Offsets of the arrivals on a bar: 12 px apart, more where a wide band needs it."""
        if not ins:
            return []
        widths = [b.w if b.first is u else 1.0 for b in ins]
        offs = [0.0]
        for a, b in itertools.pairwise(widths):
            offs.append(offs[-1] + max(ENDPOINT_GAP, (a + b) / 2 + SPLIT_GAP))
        mid = (offs[0] + offs[-1]) / 2
        return [o - mid for o in offs]

    @staticmethod
    def _split_from(u: _Unit, ins: Sequence[_Band], outs: Sequence[_Band]) -> None:
        """A concept split continues the band it splits from, so the share reads as one band.

        What goes on leaves level with the top of the entering band. What is left out leaves
        level with its bottom, a small gap below.
        """
        for st in u.stubs:
            enter = next((b for b in ins if b.name == st.enter and b.first is u), None)
            if enter is None:
                continue
            top = enter.v_in - enter.w / 2
            for b in outs:
                b.v_out = top + b.w / 2
                top += b.w + SPLIT_GAP
            bottom = max(top, enter.v_in + enter.w / 2 + SPLIT_GAP)
            st.off = bottom - st.w / 2 - u.v

    # ---------------------------------------------------------- drawing

    @staticmethod
    def _spots(
        b: _Band, width: float, height: float, f: _Frame, total: float, near: bool = False
    ) -> list[tuple[float, float, str]]:
        """Places for a label of this size, best first: ``(x, top, anchor)``.

        ``near`` is for a numbered tag: it sits against the source end of its own band, never
        beside the far end.
        """
        u1 = f.u(b.src.col) + BAR_W
        xmin = MARGIN + (AXIS_W if f.vertical else 0.0)
        found: list[tuple[float, float, str]] = []
        if not f.vertical:
            start = u1 + 8 if b.first else u1 + STUB + BAR_W + 8
            for shift in (0.0, 60.0, 140.0) if b.first and not near else (0.0,):
                x = start + shift
                found += [
                    (x, b.v_out - height / 2, "start"),
                    (x, b.v_out - b.w / 2 - 4 - height, "start"),
                    (x, b.v_out + b.w / 2 + 4, "start"),
                ]
        elif b.src.load:
            top = u1 - BAR_W - 6 - height
            found = [(b.v_out - b.w / 2, top, "start"), (b.v_out + b.w / 2, top, "end")]
        else:
            ends = [b.v_out] + ([b.v_in] if b.first else [])
            right, left = max(ends) + b.w / 2 + 6, min(ends) - b.w / 2 - 6
            if near:
                right, left = b.v_out + b.w / 2 + 6, b.v_out - b.w / 2 - 6
            for k in range(3):
                top = u1 + 2 + k * (height + 4)
                found += [(right, top, "start"), (left, top, "end")]
        ok = []
        for x, top, anchor in found:
            lo, hi = (x, x + width) if anchor == "start" else (x - width, x)
            if lo >= xmin - 0.5 and hi <= total - MARGIN + 0.5:
                ok.append((x, top, anchor))
        return ok

    def _draw(
        self,
        scene: Scene,
        theme: Theme,
        units: list[_Unit],
        bands: list[_Band],
        labels: dict[str, Label],
        forced: set[str],
        m: _Map,
        f: _Frame,
        mode: str,
        total: float,
    ) -> tuple[float, list[tuple[int, _Band, str]]]:
        c = theme.colors
        g = scene.group(role="bands", title="Bands")
        low = f.u0 if f.vertical else f.v0
        boxes: list[_Box] = []
        for b in bands:
            bg = g.group(node=b.name, role="node", title=b.title or b.name)
            u1 = f.u(b.src.col) + BAR_W
            first = b.first
            u2, v2 = (f.u(first.col), b.v_in) if first else (u1 + STUB, b.v_out)
            if mode == "inspect" and b.nbytes is None:
                d = f"M{m.pt(u1, b.v_out)} {m.curve(u1, b.v_out, u2, v2)}"
                bg.path(d, stroke=c.edge, sw=UNREAD_WIDTH, dash=DASH, cap="butt")
            else:
                fill, side_a, side_b = _band_path(m, b, u1, b.v_out, u2, v2)
                bg.path(fill, fill=c.hair, cap="butt")
                dash = DASH if mode == "concept" else None
                bg.path(side_a, stroke=c.edge, sw=theme.strokes.hair, dash=dash, cap="butt")
                bg.path(side_b, stroke=c.edge, sw=theme.strokes.hair, dash=dash, cap="butt")
            boxes += _slices(b.name, "band", b.w, u1, b.v_out, u2, v2)
            low = max(low, max(b.v_out, v2) + b.w / 2 if not f.vertical else u2)
            if not first:  # the last band ends in a bar
                bar_w = max(b.w, 2.0)
                m.rect(bg, u2, v2 - bar_w / 2, BAR_W, bar_w, fill=c.ink)
                boxes.append(_Box(u2, u2 + BAR_W, v2 - bar_w / 2, v2 + bar_w / 2, kind="bar"))
                low = max(low, u2 + BAR_W if f.vertical else v2 + bar_w / 2)
            for r in b.readers[1:]:
                ue, ve = f.u(r.col), b.branch_v[r.key]
                ub = f.u(first.col) + BAR_W if first else u1
                bg.path(
                    f"M{m.pt(ub, b.v_in)} {m.curve(ub, b.v_in, ue, ve)}",
                    stroke=c.edge,
                    sw=1.0,
                    cap="butt",
                )
                boxes += _slices(b.name, "line", 1.0, ub, b.v_in, ue, ve)
                low = max(low, ve + 6 if not f.vertical else ue)
        bars = scene.group(role="steps", title="Steps")
        for u in units:
            bar = bars.group(node=u.key, role="node", title=u.label)
            m.rect(bar, f.u(u.col), u.v + u.lo, BAR_W, max(u.hi - u.lo, 2.0), fill=c.ink)
            boxes.append(_Box(f.u(u.col), f.u(u.col) + BAR_W, u.v + u.lo, u.v + u.hi, kind="bar"))
            low = max(low, u.v + u.hi if not f.vertical else f.u(u.col) + 8)

        def uv(x: float, y: float, w: float, h: float) -> tuple[float, float, float, float]:
            return (y, y + h, x, x + w) if f.vertical else (x, x + w, y, y + h)

        def put(x: float, top: float, w: float, h: float, anchor: str) -> None:
            ua, ub, va, vb = uv(x if anchor == "start" else x - w, top, w, h)
            boxes.append(_Box(ua, ub, va, vb, owner="label"))

        stubs = scene.group(role="coverage", title="Targets left out")
        for u in units:
            for st in u.stubs:
                low = max(low, self._stub(stubs, theme, u, st, m, f, boxes, uv))
        text = scene.group(role="labels", title="Band labels")
        keyed: list[tuple[int, _Band, str]] = []
        tag_w = text_width("[00]", SIZE["small"], "mono")

        def tag(b: _Band, kind: str, spots: list[tuple[float, float, str]]) -> None:
            n = len(keyed) + 1
            keyed.append((n, b, kind))
            word = f"[{n}]"
            w = text_width(word, SIZE["small"], "mono")
            # When every near spot is taken, slide along the text line, one tag
            # width at a time, so two tags never print on top of each other.
            shifted = [
                (x + sign * k * (w + 4.0), top, anchor)
                for k in range(1, 4)
                for sign in (1.0, -1.0)
                for x, top, anchor in spots[:1]
            ]
            spot = next(
                (
                    s
                    for s in [*spots, *shifted]
                    if not _blocked(uv(*_extent(s, w, 14.0)), b.name, boxes)
                ),
                spots[0] if spots else None,
            )
            if spot is None:
                return
            x, top, anchor = spot
            put(x, top, w, 14.0, anchor)
            text.text(
                x, top + 11, word, size=SIZE["small"], fill=c.ink, family="mono", anchor=anchor
            )

        for b in bands:
            lines, second, width = labels[b.name]
            height = _label_height(lines)
            spots = self._spots(b, width, height, f, total)
            pick = None
            if b.name not in forced:
                pick = next(
                    (
                        s
                        for s in spots
                        if not _blocked(uv(*_extent(s, width, height)), b.name, boxes)
                    ),
                    None,
                )
            if pick is None:
                tag(b, "label", self._spots(b, tag_w, 14.0, f, total, near=True))
                continue
            x, top, anchor = pick
            put(x, top, width, height, anchor)
            for i, line in enumerate(lines):
                line.draw(text, x, top + 13 + 18 * i, fill=c.ink, anchor=anchor)
            text.text(
                x,
                top + 18 * len(lines) + 10,
                second,
                size=SIZE["small"],
                fill=c.ink,
                family="mono",
                anchor=anchor,
            )
            for n, more in enumerate(getattr(lines, "extra", ()), 1):
                text.text(
                    x,
                    top + 18 * len(lines) + 10 + 14 * n,
                    more,
                    size=SIZE["small"],
                    fill=c.ink,
                    family="mono",
                    anchor=anchor,
                )
            low = max(low, top + height)
        shifts = TAG_SHIFTS if not f.vertical else ((0, 0), (0, -14), (-14, 0), (0, 14))
        for b in bands:
            if len(b.readers) < 2:
                continue
            tentative: list[tuple[float, float, str, float, float]] = []
            fresh: list[_Box] = []
            failed = False
            for r in b.readers[1:]:
                word = f"also {r.number}"
                w = text_width(word, SIZE["small"], "mono")
                px, py = m.xy(f.u(r.col) - 6, b.branch_v[r.key] - 6)
                spot = next(
                    (
                        (px + dx, py + dy)
                        for dx, dy in shifts
                        if not _blocked(
                            uv(px + dx - w, py + dy - 10, w, 13.0), b.name, boxes + fresh
                        )
                    ),
                    None,
                )
                if spot is None:
                    failed = True
                    break
                ua, ub, va, vb = uv(spot[0] - w, spot[1] - 10, w, 13.0)
                fresh.append(_Box(ua, ub, va, vb, owner="label"))
                tentative.append((spot[0], spot[1], word, w, 13.0))
            if failed:  # one numbered tag at the start of the branches, the readers in the key
                first = b.first
                ub = (f.u(first.col) if first else f.u(b.src.col)) + BAR_W
                bx, by = m.xy(ub, b.v_in if first else b.v_out)
                spots = [
                    (bx + sx * dx, by + dy, "start" if sx > 0 else "end")
                    for dy in (-16.0, 0.0, 16.0, 32.0, -32.0)
                    for dx in (8.0, 28.0)
                    for sx in (1, -1)
                ]
                readers = ", ".join(r.number for r in b.readers[1:])
                tag(b, f"also read by {readers}", spots)
                continue
            for x, y, word, w, h in tentative:
                ua, ub, va, vb = uv(x - w, y - 10, w, h)
                boxes.append(_Box(ua, ub, va, vb, owner="label"))
                text.text(x, y, word, size=SIZE["small"], fill=c.muted, family="mono", anchor="end")
        axis = scene.group(role="axis", title="Steps")
        names = {u.col: u for u in reversed(units)}
        plain_loads = all(u.key == u.steps[0].id for u in units if u.load)
        cols = sorted(names)
        if f.vertical and cols:
            rule_x = MARGIN + AXIS_W - 12
            axis.line(
                rule_x, f.u(cols[0]) + 2, rule_x, f.u(cols[-1]) + 2, stroke=c.edge, sw=1, cap="butt"
            )
        for col in cols:
            u = names[col]
            word = "load" if col == 0 and u.load and plain_loads else u.label
            if f.vertical:
                y = f.u(col)
                axis.line(
                    MARGIN + AXIS_W - 12,
                    y + 2,
                    MARGIN + AXIS_W - 6,
                    y + 2,
                    stroke=c.edge,
                    sw=1,
                    cap="butt",
                )
                axis.text(MARGIN, y + 6, word, size=SIZE["small"], fill=c.ink, family="mono")
            else:
                x = f.u(col) + BAR_W / 2
                y = low + 20
                axis.line(x, y, x, y + 4, stroke=c.edge, sw=1, cap="butt")
                axis.text(
                    x, y + 18, word, size=SIZE["small"], fill=c.ink, family="mono", anchor="middle"
                )
        return (low + 40 if not f.vertical else low + 12), keyed

    @staticmethod
    def _stub(
        g: Canvas,
        theme: Theme,
        u: _Unit,
        st: _Stub,
        m: _Map,
        f: _Frame,
        boxes: list[_Box],
        uv: Callable[[float, float, float, float], tuple[float, float, float, float]],
    ) -> float:
        """The loss stub: a 1 px ink line, 24 px long, ending in an 8 px bar across it.

        It has no width: targets that are absent hold no bytes a file gave. Dashed when the
        document does not record the coverage. The label sits at the end, on the outer side.
        A split band that a spec states is drawn as a band of its own width (at least 1 px)
        in the style of the other bands, ending in the same bar.
        Returns the lowest v or u that the stub and its label reach.
        """
        c = theme.colors
        u0, v = f.u(u.col) + BAR_W, u.v + st.off
        u1 = u0 + STUB_LEN
        dash = DASH if st.kind == "unrecorded" else None
        if st.kind == "split":
            h = max(st.w, 1.0)
            m.rect(g, u0, v - h / 2, STUB_LEN, h, fill=c.hair)
            for edge in (v - h / 2, v + h / 2):
                (xa, ya), (xb, yb) = m.xy(u0, edge), m.xy(u1, edge)
                g.line(
                    xa,
                    ya,
                    xb,
                    yb,
                    stroke=c.edge,
                    sw=theme.strokes.hair,
                    dash=DASH if st.dashed else None,
                    cap="butt",
                )
        else:
            x0, y0 = m.xy(u0, v)
            x1, y1 = m.xy(u1, v)
            g.line(x0, y0, x1, y1, stroke=c.ink, sw=1.0, dash=dash, cap="butt")
        m.rect(g, u1, v - STUB_BAR / 2, STUB_BAR_W, STUB_BAR, fill=c.ink)
        boxes.append(_Box(u0, u1 + STUB_BAR_W, v - STUB_BAR / 2, v + STUB_BAR / 2, kind="bar"))
        first, second = st.text
        size = SIZE["label"]
        w1 = text_width(first, size, "sans")

        def placed(rows: list[str]) -> tuple[float, float, float, float]:
            wide = max(w1, *(text_width(r, SIZE["small"], "mono") for r in rows))
            high = 14.0 * len(rows)
            if f.vertical:
                return uv(v + STUB_BAR / 2 + 10, u0 + 4.0, wide, 20.0 + high)
            return uv(u1 + STUB_BAR_W + 8, v - 6, wide, 14.0 + high)

        def clear(rows: list[str]) -> bool:
            ua, ub, va, vb = placed(rows)
            return not any(
                b.kind in ("band", "line", "bar")
                and ua < b.ub
                and b.ua < ub
                and va < b.vb
                and b.va < vb
                for b in boxes
            )

        # one line when it fits clear of every band, else one reason on each line
        rows = _reason_rows(second, 1e9)
        if not clear(rows):
            rows = _reason_rows(second, 0.0)
        w2 = max(text_width(r, SIZE["small"], "mono") for r in rows)
        tall = 14.0 * len(rows)
        if f.vertical:
            x, y = v + STUB_BAR / 2 + 10, u0 + 12.0
            g.text(x, y + 4, first, size=size, fill=c.ink)
            for n, row in enumerate(rows):
                g.text(x, y + 20 + 14 * n, row, size=SIZE["small"], fill=c.ink, family="mono")
            box = uv(x, y - 8, max(w1, w2), 20.0 + tall)
            end = y + 14 + tall
        else:
            x, y = u1 + STUB_BAR_W + 8, v
            g.text(x, y + 5, first, size=size, fill=c.ink)
            for n, row in enumerate(rows):
                g.text(x, y + 19 + 14 * n, row, size=SIZE["small"], fill=c.ink, family="mono")
            box = uv(x, y - 6, max(w1, w2), 14.0 + tall)
            end = y + 10 + tall
        boxes.append(_Box(*box, owner="label"))
        return end

    # ---------------------------------------------------------- key

    @staticmethod
    def _key(
        scene: Scene,
        theme: Theme,
        keyed: list[tuple[int, _Band, str]],
        mode: str,
        y: float,
        width: float,
    ) -> float:
        """Labels that did not fit the figure, by number, one entry per line."""
        if not keyed:
            return y
        c = theme.colors
        g = scene.group(role="key", title="Key to bands")
        for n, b, kind in keyed:
            pieces = [text_piece(f"[{n}]  ", SIZE["small"], family="mono", fill=c.ink)]
            if b.tex:
                pieces.append(math_piece(b.tex, fill=c.ink))
            if b.title:
                pieces.append(text_piece(b.title, SIZE["label"], fill=c.ink))
            if kind == "label":
                size = size_text(b.nbytes) if mode == "inspect" else "?"
                size = "bytes ?" if size == "?" else size
                tail = f"{b.number} · {size}" + (f" · {b.extra}" if b.extra else "")
            else:
                tail = kind
            pieces.append(text_piece(tail, SIZE["small"], family="mono", fill=c.muted))
            for line in flow(pieces, width):
                line.draw(g, MARGIN, y + 13, fill=c.ink)
                y += 18.0
            y += 2.0
        return y

    # ---------------------------------------------------------- header and footer

    def _head(
        self,
        scene: Scene,
        model: SemanticModel,
        theme: Theme,
        total: float,
        subtitle: str,
        mode: str,
        plan: PlanDocument,
        bands: Sequence[_Band],
        vertical: bool,
    ) -> float:
        c = theme.colors
        g = scene.group(role="title")
        inner = total - 2 * MARGIN
        t = _totals(plan, bands) if mode == "inspect" else None
        total_text = totals_text(t) if t is not None else ""
        ratio = ratio_text(t.nbytes_in, t.nbytes_out) if t is not None else ""
        total_w = text_width(total_text, 13.0, "sans", 600)
        hook = PRESET_HOOK.get()  # a journal preset prints title and subtitle in the legend
        if hook is not None:
            hook.title, hook.subtitle = (
                model.title,
                " ".join(t for t in (model.subtitle, subtitle) if t),
            )
        corner = hook is None and not vertical and bool(total_text) and total_w < inner * 0.5
        title_w = inner - (total_w + 24 if corner else 0.0)
        y = 40.0 if hook is None else 16.0
        for line in [] if hook else wrap(model.title, title_w, SIZE["title"], "sans", 600):
            g.text(MARGIN, y, line, size=SIZE["title"], fill=c.ink, weight=600)
            y += SIZE["title"] * 1.25
        if corner:
            g.text(
                MARGIN + inner, 40.0, total_text, size=13.0, fill=c.ink, weight=600, anchor="end"
            )
            if ratio:
                g.text(MARGIN + inner, 58.0, ratio, size=SIZE["small"], fill=c.muted, anchor="end")
        y += 2
        # the spec's own subtitle, then the sentence of the layout
        for words in [] if hook else [model.subtitle or "", subtitle]:
            for line in wrap(words, title_w, 13.0) if words else []:
                g.text(MARGIN, y, line, size=13.0, fill=c.muted)
                y += 18
        if mode == "inspect" and not corner and total_text:
            y += 8
            shown = wrap(total_text, inner, 13.0, "sans", 600)
            for k, line in enumerate(shown):
                g.text(MARGIN, y + 6, line, size=13.0, fill=c.ink, weight=600)
                if ratio and k == len(shown) - 1:
                    g.text(
                        MARGIN + text_width(line, 13.0, "sans", 600) + 12,
                        y + 6,
                        ratio,
                        size=SIZE["small"],
                        fill=c.muted,
                    )
                y += 18
            y += 4
        key = cov.key_lines(plan)
        orphan = cov.partial_line(plan)
        if orphan and not any(b.extra for b in bands):  # the band written is not drawn
            key.insert(1, cov.KeyLine("", orphan, muted=False))
        if key:
            y = coverage_key(g, theme, key, x=MARGIN, y=y + 2, width=inner)
        if mode == "inspect":
            y = self._decades(g, theme, MARGIN, y + 8)
        return gaps_below(g, model, theme, x=MARGIN, y=y + 8, width=inner, coverage=False)

    @staticmethod
    def _decades(g: Canvas, theme: Theme, x: float, y: float) -> float:
        """Three short bands, 1 kB, 1 MB and 1 GB, to read the width of a decade."""
        c = theme.colors
        top = y
        for nbytes, name in ((10**3, "1 kB"), (10**6, "1 MB"), (10**9, "1 GB")):
            w = band_width(nbytes)
            g.rect(x, top + 27 - w / 2, 36, w, fill=c.hair)
            g.line(
                x, top + 27 - w / 2, x + 36, top + 27 - w / 2, stroke=c.edge, sw=0.75, cap="butt"
            )
            g.line(
                x, top + 27 + w / 2, x + 36, top + 27 + w / 2, stroke=c.edge, sw=0.75, cap="butt"
            )
            g.text(x + 44, top + 31, name, size=SIZE["small"], fill=c.ink, family="mono")
            x += 44 + text_width(name, SIZE["small"], "mono") + 24
        return top + 56

    def _footer(
        self,
        scene: Scene,
        model: SemanticModel,
        plan: PlanDocument,
        theme: Theme,
        y: float,
        width: float,
        detail: str,
        mode: str,
    ) -> float:
        c = theme.colors
        drawn = set(scene.node_boxes())
        rest = [n for n in model.nodes if n.id not in drawn]
        y = not_drawn(
            scene, rest, theme, x=MARGIN, y=y, width=width, heading=unchosen_heading(model)
        )
        entries = index_entries(model, plan)
        told = stated_roles(model, plan)
        y = index_key(scene, entries, theme, x=MARGIN, y=y, width=width, stated=told)
        y += 8.0
        g = scene.group(role="footer")
        g.line(MARGIN, y, MARGIN + width, y, stroke=c.hair, sw=1)
        spec = model.spec
        source = plan_sentence(model)
        if not source:
            source = f"Source: spec {spec.id}"
            prov = spec.provenance
            if prov and prov.repository:
                source += f", following {prov.repository}"
                if prov.commit:
                    source += f" at {prov.commit[:7]}"
            source += "."
        notice = "Positions carry no size."
        if mode == "inspect":
            notice += " Band width follows the scale above."
            read = sum(
                1
                for s in plan.steps
                if s.op == "load"
                for o in s.outputs
                if o.file and o.bytes is not None
            )
            synthetic = "synthetic" in plan.config.path.lower()
            if sizes_declared(plan):
                source += " Sizes come from the spec."
            else:
                source += f" Sizes read from {read} files" + (", synthetic." if synthetic else ".")
        lines = [f"Schematic. {notice} {source}", *spec.caveats, *producer_lines(model)]
        stated = cov.footer_line(plan)
        if stated:
            lines.insert(1, stated)
        guards = guards_line(plan_for(model, declared=True))
        if guards:
            lines.insert(1, guards)
        if detail == "full":
            lines.extend(spec.notes)
        hook = PRESET_HOOK.get()
        if hook is not None:  # the full notice goes to the legend. The figure keeps the short one
            hook.notice, lines = lines, hook.short(notice)
            if detail == "full" and spec.notes:
                lines.append(NOTES_SEE_LEGEND)
        cursor = y + 20
        for line in lines:
            cursor = note_paragraph(
                g, MARGIN, cursor, line, width, size=SIZE["small"], fill=c.muted
            )
        return cursor
