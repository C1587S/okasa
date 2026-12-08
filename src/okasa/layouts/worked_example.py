"""Worked example: arrays as cell grids with checked toy values, one highlighted cell.

The layout draws a :class:`okasa.worked.evaluate.Checked`. Each array is a grid of
cells whose digits are the values the author wrote and okasa checked. The shade
repeats the digit and has no hue, so it has no key: one footer line says what it means.
One cell has a bold outline, and the cells it comes from a thin one. A step that picks a
member (a quantile, a minimum, a maximum) outlines the member and stops there: the
choice depends on every member, so the cells behind the pick are not outlined.
Invariants, the formula and an optional code line sit below. Every figure says
ILLUSTRATIVE. The numbers are exact and checked, so the figure does not say "Schematic".
"""

from __future__ import annotations

from dataclasses import dataclass, field
from fractions import Fraction
from itertools import product

from okasa.layouts import Detail, Layout, register
from okasa.scene.notation import FORMULA, draw_formula, setting
from okasa.scene.parts import SIZE, badge, paragraph, status_mark
from okasa.scene.primitives import Box, Canvas, Group, Scene
from okasa.scene.text import text_width, wrap
from okasa.spec.worked import Row, Square, Squares, WorkedSpec, drawn_arrays
from okasa.themes import Theme
from okasa.worked.evaluate import Checked, CheckedInvariant, Explanation, highlight_cell
from okasa.worked.shade import domain, mix, position

__all__ = ["WorkedExampleLayout"]

BADGE = "ILLUSTRATIVE · toy values"
ILLUSTRATIVE = "Illustrative values."
SHADE = "Shade repeats each value: darker is larger."
SHARED = "Arrays of one quantity share a scale."
OUTLINE = "Bold outline: the cell explained."
OUTLINE_FEEDS = "Thin dark outline: the cells it comes from."
#: Stroke widths of the outlines: a source is thin, the cell explained is bold, 2.5 times wider.
FEED_SW = 1.0
BOLD_SW = 2.5
#: Operations that take the value of one member. Their outline stops at that member.
PICKS = ("quantile", "min", "max")

MARGIN = 32.0
CELL_H = 28.0
CELL_MIN_W = 40.0
CELL_PAD = 16.0
#: Narrower cells for a figure that does not fit its width: the digits keep their size.
COMPACT_MIN_W = 32.0
COMPACT_PAD = 12.0
COMPACT_ARROW_H = 104.0
BODY = 12.0
CAPTION = 11.0
PITCH = 15.0
ARRAY_GAP = 48.0
MULTI_GAP = 16.0
NOTE_MIN = 320.0
CHECK_MIN = 200.0
ROW_GAP = 36.0
ARROW_H = 150.0
ARROW_V = 96.0
REFUSED = {
    "terminal": "cannot hold a shade on a character grid",
    "patent": "has two colours, and a shade needs a ramp",
    "schema": "is a table theme, and a cell grid is not a table of nodes",
    "blueprint": "has no neutral ramp of its own",
}


@dataclass
class Fonts:
    """The families of the theme for each class of text."""

    title: str
    label: str
    name: str
    number: str


@dataclass
class Shade:
    """Fills by quantity. ``flat`` draws every cell in ``ramp.low`` (minimal detail)."""

    low: str
    high: str
    flat: bool
    domains: dict[str, tuple[Fraction, Fraction]]
    groups: dict[str, list[str]]

    def fill(self, group: str, value: Fraction | None) -> str:
        if self.flat or value is None:
            return self.low
        lo, hi = self.domains[group]
        return mix(self.low, self.high, position(value, lo, hi))


@dataclass
class Block:
    """The plan of one array: sizes, labels and where its cells go."""

    key: str
    orient: str  # "grid", "column", "row" or "cell"
    rows: list[str]
    cols: list[str]
    mults: list[str]
    cw: float
    left: float
    head: float
    title_w: float
    axes: bool
    titled: bool
    gx: float = 0.0
    gy: float = 0.0
    boxes: dict[tuple[int, ...], Box] = field(default_factory=dict)

    @property
    def grid_w(self) -> float:
        return len(self.cols) * self.cw

    @property
    def body_w(self) -> float:
        n = len(self.mults) or 1
        return self.left + n * self.grid_w + (n - 1) * MULTI_GAP

    @property
    def width(self) -> float:
        return max(self.body_w, self.title_w)

    @property
    def grid_h(self) -> float:
        return len(self.rows) * CELL_H


@dataclass
class Texts:
    """What goes under a block or a square: the arithmetic, the note, the checks."""

    explain: Explanation | None = None
    note: str = ""
    checks: list[str] = field(default_factory=list)
    #: The side label of the explained cell in a square, such as "Total first".
    lead: str = ""

    def empty(self) -> bool:
        return not (self.explain or self.note or self.checks)


def _sym_tex(key: str, spec: WorkedSpec) -> str:
    symbol = spec.symbol(key)
    return symbol if len(symbol) == 1 else f"\\mathrm{{{symbol}}}"


def _subs(spec: WorkedSpec, key: str) -> str:
    dims = spec.arrays[key].dims
    return f"_{{{','.join(dims)}}}" if dims else ""


def _label_tex(res_op: str, over: str, q: str | list[str] | None) -> str:
    if res_op in ("sum", "contract"):
        return f"\\sum_{{{over}}}"
    if res_op == "quantile":
        return "Q\\ \\mathrm{over}\\ " + over
    return f"\\mathrm{{{res_op}}}\\ \\mathrm{{over}}\\ {over}"


def _formula_of(spec: WorkedSpec, key: str) -> str | None:
    """The formula of one result, generated from its operation."""
    res = spec.arrays[key].result
    if res is not None and res.op in ("multiply", "divide") and res.input and res.other:
        out = f"{_sym_tex(key, spec)}{_subs(spec, key)}"
        one = f"{_sym_tex(res.input, spec)}{_subs(spec, res.input)}"
        two = f"{_sym_tex(res.other, spec)}{_subs(spec, res.other)}"
        if res.op == "multiply":
            return f"{out} = {one} \\cdot {two}"
        return f"{out} = {one} \\, / \\, {two}"
    if res is None or res.input is None or res.over is None:
        return None
    inp = f"{_sym_tex(res.input, spec)}{_subs(spec, res.input)}"
    out = f"{_sym_tex(key, spec)}{_subs(spec, key)}"
    over = res.over
    w = ""
    if res.weights:
        w = f"{_sym_tex(res.weights, spec)}{_subs(spec, res.weights)}\\,"
    if res.op == "contract":
        wkey = res.weights or ""
        return f"{out} = \\sum_{{{over}}} {inp}\\,{_sym_tex(wkey, spec)}{_subs(spec, wkey)}"
    if res.op == "sum":
        return f"{out} = \\sum_{{{over}}} {w}{inp}"
    if res.op == "mean":
        if res.weights:
            tail = f"\\sum_{{{over}}} {_sym_tex(res.weights, spec)}{_subs(spec, res.weights)}"
            return f"{out} = (\\sum_{{{over}}} {w}{inp}) \\, / \\, ({tail})"
        return f"{out} = \\mathrm{{mean}}_{{{over}}}\\,{inp}"
    if res.op in ("min", "max"):
        return f"{out} = \\{res.op}_{{{over}}}\\,{inp}"
    q = res.q
    q_tex = "q" if isinstance(q, list) else str(q)
    return f"{out} = Q_{{{q_tex},\\,{over}}}\\,{w}{inp}"


def _prefix(spec: WorkedSpec, key: str) -> str:
    """The operator of a result, such as ``\\sum_r`` or ``Q_{0.5} over m``, for a square."""
    res = spec.arrays[key].result
    assert res is not None and res.over is not None
    if res.op == "quantile":
        q = res.q if not isinstance(res.q, list) else "q"
        return f"Q_{{{q}}}\\ \\mathrm{{over}}\\ {res.over}"
    return _label_tex(res.op, res.over, None)


class _Painter:
    """Draws one figure. State is the checked example, the theme and the detail."""

    def __init__(self, checked: Checked, theme: Theme, detail: str, width: float | None) -> None:
        self.checked = checked
        self.spec = checked.spec
        self.theme = theme
        self.detail = detail
        self.width = width
        t = theme.type
        self.fonts = Fonts(t.title, t.label, t.name, t.number)
        self.shade = self._shade()
        self.highlight = self._highlight()
        self.feeds = self._feeds()
        self.compact = False

    # ---------------------------------------------------------------- state

    def _shade(self) -> Shade:
        spec = self.spec
        groups: dict[str, list[str]] = {}
        for key in drawn_arrays(spec):
            groups.setdefault(spec.arrays[key].quantity or f"@{key}", []).append(key)
        domains: dict[str, tuple[Fraction, Fraction]] = {}
        for name, keys in groups.items():
            values = [
                Fraction(text)
                for k in keys
                if self.checked.grids.get(k) is not None
                for text in spec.declared(k).values()
            ]
            domains[name] = domain(values)
        ramp = self.theme.ramp
        return Shade(ramp.low, ramp.high, self.detail == "minimal", domains, groups)

    def _highlight(self) -> tuple[str, tuple[int, ...]] | None:
        hl = self.spec.highlight
        if hl is None or self.checked.grids.get(hl.array) is None:
            return None
        return hl.array, highlight_cell(self.spec, hl)

    def _feeds(self) -> dict[str, set[tuple[int, ...]]]:
        """The cells the highlighted cell comes from, back to the inputs.

        A step in :data:`PICKS` takes the value of one member, but which member depends on
        all of them. Its outline marks the member and stops: the cells behind the pick are
        not what the value is made of.
        """
        if self.highlight is None:
            return {}
        spec, checked = self.spec, self.checked
        out: dict[str, set[tuple[int, ...]]] = {}

        def walk(key: str, index: tuple[int, ...]) -> None:
            res = spec.arrays[key].result
            if res is None or checked.grids.get(key) is None:
                return
            _, used, _ = checked.reduce(key, index)
            for item in used:
                for ref in (item.x_ref, item.w_ref):
                    if ref is None:
                        continue
                    seen = out.setdefault(ref[0], set())
                    if ref[1] not in seen:
                        seen.add(ref[1])
                        if res.op not in PICKS:
                            walk(*ref)

        walk(*self.highlight)
        return {k: v for k, v in out.items() if v}

    def _group_of(self, key: str) -> str:
        return self.spec.arrays[key].quantity or f"@{key}"

    def _value(self, key: str, index: tuple[int, ...]) -> Fraction | None:
        grid = self.checked.grids.get(key)
        return None if grid is None else Fraction(self.spec.declared(key)[index])

    # ---------------------------------------------------------------- blocks

    def orient(self, key: str) -> str:
        dims = self.spec.arrays[key].dims
        if not dims:
            return "cell"
        if len(dims) >= 2:
            return "grid"
        res = self.spec.arrays[key].result
        if res and res.input:
            src = self.spec.arrays[res.input].dims
            if len(src) >= 2 and dims[0] == src[1]:
                return "row"
        return "column"

    def plan(self, key: str, *, axes: bool = True, titled: bool = True) -> Block:
        spec = self.spec
        array = spec.arrays[key]
        dims = array.dims
        orient = self.orient(key)
        symbol = spec.symbol(key)
        if orient == "grid":
            rows, cols = spec.labels(dims[0]), spec.labels(dims[1])
            mults = spec.labels(dims[2]) if len(dims) == 3 else []
        elif orient == "column":
            rows, cols, mults = spec.labels(dims[0]), [symbol], []
        elif orient == "row":
            rows, cols, mults = [symbol], spec.labels(dims[0]), []
        else:
            rows, cols, mults = [""], [""], []
        texts = [str(v) for v in spec.declared(key).values()]
        widest = max((text_width(t, BODY, self.fonts.number) for t in texts), default=0.0)
        if self.checked.grids.get(key) is None:
            widest = text_width("?", BODY, self.fonts.number)
        if self.compact:
            cw = max(COMPACT_MIN_W, widest + COMPACT_PAD)
        else:
            cw = max(CELL_MIN_W, widest + CELL_PAD)
        labelled = orient in ("grid", "column", "row")
        label_w = max((text_width(r, CAPTION, self.fonts.name) for r in rows), default=0.0)
        axis_w = 0.0
        if axes and orient == "grid":
            axis_w = self._axis_width(dims[0])
        left = (max(label_w, axis_w) + 8.0) if labelled and (label_w or axis_w) else 0.0
        head = 0.0
        if titled or axes or labelled:
            head = (50.0 if axes else 36.0) if titled else 26.0
        if titled and orient == "column":  # nothing stands above a column but its title
            head = 30.0
        if mults:
            head += 16.0
        shape = self._shape_text(key)
        title_w = 0.0
        if titled:
            title_w = (
                setting(_sym_tex(key, spec), FORMULA).width
                + (8 + text_width(array.name, BODY, self.fonts.label) if array.name else 0)
                + 12
                + text_width(shape, CAPTION, self.fonts.name)
            )
        if not labelled:
            head = 0.0 if not titled else 22.0
        return Block(key, orient, rows, cols, mults, cw, left, head, title_w, axes, titled)

    def _shape_text(self, key: str) -> str:
        """The shape as the text view prints it: ``10 t``, ``5 m × 10 y``, ``1`` for a scalar.

        A row or a column has one axis. The figure does not add an axis of size 1.
        """
        dims = self.spec.arrays[key].dims
        if not dims:
            return "1"
        return " × ".join(f"{n} {d}" for n, d in zip(self.spec.shape(key), dims, strict=True))

    def _axis_width(self, dim: str) -> float:
        name = self.spec.dimensions[dim].name
        return setting(dim, FORMULA).width + 6 + text_width(name, CAPTION, self.fonts.label)

    def _cell_index(self, block: Block, r: int, c: int, m: int) -> tuple[int, ...]:
        if block.orient == "grid":
            return (r, c, m) if block.mults else (r, c)
        if block.orient == "column":
            return (r,)
        if block.orient == "row":
            return (c,)
        return ()

    def draw_block(
        self, canvas: Canvas, block: Block, x: float, grid_y: float, *, outline: bool = True
    ) -> None:
        """Draw an array with its top-left corner at ``x`` and its first row at ``grid_y``."""
        c = self.theme.colors
        spec, key, f = self.spec, block.key, self.fonts
        block.gx, block.gy = x + block.left, grid_y
        g = canvas.group(role="array", title=f"{key} {self._shape_text(key)}", data={"array": key})
        array = spec.arrays[key]
        top = grid_y - block.head
        if block.titled:
            cursor = x
            made = setting(_sym_tex(key, spec), FORMULA)
            draw_formula(g, made, cursor, top + 14, fill=c.ink)
            cursor += made.width
            if array.name:
                cursor += 8
                g.text(cursor, top + 14, array.name, size=BODY, fill=c.ink, family=f.label)
                cursor += text_width(array.name, BODY, f.label)
            g.text(
                cursor + 12,
                top + 14,
                self._shape_text(key),
                size=CAPTION,
                fill=c.muted,
                family=f.name,
            )
        n = len(block.mults) or 1
        dims = array.dims
        for m in range(n):
            gx = block.gx + m * (block.grid_w + MULTI_GAP)
            if block.mults:
                label = f"{dims[2]} = {block.mults[m]}"
                g.text(gx, top + 38, label, size=CAPTION, fill=c.muted, family=f.label)
            self._labels(g, block, gx, grid_y, first=m == 0)
            for r, c_ in product(range(len(block.rows)), range(len(block.cols))):
                index = self._cell_index(block, r, c_, m)
                box = Box(gx + c_ * block.cw, grid_y + r * CELL_H, block.cw, CELL_H)
                block.boxes[index] = box
                self._cell(g, block, index, box)
        if outline:
            self._outlines(g, block)

    def _labels(self, g: Group, block: Block, gx: float, grid_y: float, *, first: bool) -> None:
        c, f, spec = self.theme.colors, self.fonts, self.spec
        dims = spec.arrays[block.key].dims
        own = {block.key, spec.symbol(block.key)}  # a label equal to the array symbol repeats it
        if block.orient in ("grid", "column", "row"):
            if first:
                for r, label in enumerate(block.rows):
                    if label in own:
                        continue
                    g.text(
                        gx - 8,
                        grid_y + r * CELL_H + 18,
                        label,
                        size=CAPTION,
                        fill=c.ink,
                        family=f.name,
                        anchor="end",
                    )
            for k, label in enumerate(block.cols):
                if label in own:
                    continue
                g.text(
                    gx + (k + 1) * block.cw - 8,
                    grid_y - 6,
                    label,
                    size=CAPTION,
                    fill=c.ink,
                    family=f.name,
                    anchor="end",
                )
        if block.orient == "grid" and block.axes:
            self._axis(g, dims[1], gx + block.grid_w / 2, grid_y - 19, "middle")
            if first:
                self._axis(g, dims[0], gx - 8, grid_y - 6, "end")
        elif block.orient == "row" and block.axes:
            self._axis(g, dims[0], gx + block.grid_w / 2, grid_y - 19, "middle")

    def _axis(self, g: Group, dim: str, x: float, y: float, anchor: str) -> None:
        """The letter of an index in the formula type, then its name: ``t  year``."""
        c, f = self.theme.colors, self.fonts
        name = self.spec.dimensions[dim].name
        letter = setting(dim, FORMULA)
        total = letter.width + 6 + text_width(name, CAPTION, f.label)
        start = {"middle": x - total / 2, "end": x - total, "start": x}[anchor]
        draw_formula(g, letter, start, y, fill=c.ink)
        g.text(start + letter.width + 6, y, name, size=CAPTION, fill=c.muted, family=f.label)

    def _cell(self, g: Group, block: Block, index: tuple[int, ...], box: Box) -> None:
        c, f, spec = self.theme.colors, self.fonts, self.spec
        key = block.key
        value = self._value(key, index)
        text = str(spec.declared(key)[index]) if value is not None else "?"
        fill = self.shade.fill(self._group_of(key), value)
        name = self.checked.cell_name(key, index)
        cell = g.group(role="cell", title=f"{name} = {text}", data={"cell": name})
        cell.rect(box.x, box.y, box.w, box.h, fill=fill, stroke=c.hair, sw=0.75)
        cell.text(
            box.x2 - 8,
            box.y + 18,
            text,
            size=BODY,
            fill=c.ink,
            family=f.number,
            anchor="end",
        )

    def _outlines(self, g: Group, block: Block) -> None:
        c = self.theme.colors
        key = block.key
        for index in sorted(self.feeds.get(key, ())):
            box = block.boxes.get(index)
            if box is None:
                continue
            name = self.checked.cell_name(key, index)
            out = g.group(role="outline", title=f"{name} feeds the cell", data={"outline": "feeds"})
            out.rect(  # thin: a source. Only the cell explained is bold
                box.x + FEED_SW / 2,
                box.y + FEED_SW / 2,
                box.w - FEED_SW,
                box.h - FEED_SW,
                fill="none",
                stroke=c.ink,
                sw=FEED_SW,
            )
        if self.highlight and self.highlight[0] == key:
            box = block.boxes[self.highlight[1]]
            name = self.checked.cell_name(*self.highlight)
            out = g.group(
                role="outline", title=f"{name}, the cell explained", data={"outline": "highlight"}
            )
            out.rect(
                box.x + BOLD_SW / 2,
                box.y + BOLD_SW / 2,
                box.w - BOLD_SW,
                box.h - BOLD_SW,
                fill="none",
                stroke=c.ink,
                sw=BOLD_SW,
            )

    # ---------------------------------------------------------------- texts

    def texts_for(self, key: str) -> Texts:
        """The arithmetic, the note and the checks that belong under an array."""
        out = Texts()
        if self.highlight and self.highlight[0] == key:
            out.explain = self.checked.explain(*self.highlight)
            out.note = self.spec.highlight.note if self.spec.highlight else ""
        out.checks = [inv.text for inv in self.checked.invariants if self._home(inv) == key]
        return out

    def _home(self, inv: CheckedInvariant) -> str | None:
        if inv.kind in ("agree", "differ"):
            return None
        return inv.arrays[-1]

    def min_width(self, texts: Texts) -> float:
        if texts.empty():
            return 0.0
        width = NOTE_MIN if (texts.note or texts.explain) else CHECK_MIN
        if texts.explain and texts.explain.math:
            width = max(width, setting(texts.explain.math, FORMULA).width)
        return width

    def draw_texts(self, canvas: Canvas, texts: Texts, x: float, y: float, width: float) -> float:
        """Draw the arithmetic line, the note and the checks. Return the y below them."""
        c = self.theme.colors
        g = canvas.group(role="notes")
        cursor = y + 12.0
        sentence = ""
        if texts.lead and texts.explain and texts.explain.math:
            cursor = self._paragraph(g, x, cursor + 4, f"{texts.lead}.", width, c.ink)
        if texts.explain:
            if texts.explain.math:
                made = setting(texts.explain.math, FORMULA)
                if made.box is not None:
                    draw_formula(g, made, x, cursor + 12, fill=c.ink)
                    cursor += 26.0
                else:
                    sentence = texts.explain.sentence
            else:
                sentence = texts.explain.sentence
        if sentence and texts.lead:
            sentence = f"{texts.lead}. {sentence}"
        for line in (sentence, texts.note):
            if line:
                cursor = self._paragraph(g, x, cursor + 4, line, width, c.ink)
        for check in texts.checks:
            cursor += 6.0
            status_mark(g, x + 5, cursor + 2, "ok", self.theme, r=5.0)
            cursor = self._paragraph(g, x + 16, cursor + 6, f"checked: {check}", width - 16, c.ink)
            cursor -= 6.0
        return cursor + 2.0

    def _paragraph(self, g: Group, x: float, y: float, text: str, width: float, fill: str) -> float:
        for line in wrap(text, width, CAPTION, self.fonts.label):
            g.text(x, y, line, size=CAPTION, fill=fill, family=self.fonts.label)
            y += PITCH
        return y - 4.0

    # ---------------------------------------------------------------- row

    def draw_row(self, canvas: Canvas, order: list[str]) -> float:
        """Arrays left to right, wrapped to the width. Return the y below the last line."""
        avail = (self.width - 2 * MARGIN) if self.width else float("inf")
        texts = [self.texts_for(k) for k in order]
        blocks: list[Block] = []
        cols: list[float] = []
        for compact in (False, True):
            self.compact = compact
            blocks = [self.plan(k) for k in order]
            cols = [max(b.width, self.min_width(t)) for b, t in zip(blocks, texts, strict=True)]
            if max(cols) <= avail:
                break
        lines: list[list[int]] = []
        used = 0.0
        for i, w in enumerate(cols):
            if lines and used + ARRAY_GAP + w > avail:
                lines.append([])
                used = 0.0
            if not lines:
                lines.append([])
            used += (ARRAY_GAP if lines[-1] else 0.0) + w
            lines[-1].append(i)
        y = 0.0
        for line in lines:
            head = max(blocks[i].head for i in line)
            grid_y = y + head
            x = 0.0
            bottoms = []
            for i in line:
                blocks[i].head = head  # the titles of one line share a baseline
                self.draw_block(canvas, blocks[i], x, grid_y)
                below = grid_y + blocks[i].grid_h
                bottom = (
                    self.draw_texts(canvas, texts[i], x, below, cols[i])
                    if not texts[i].empty()
                    else below
                )
                bottoms.append(bottom)
                x += cols[i] + ARRAY_GAP
            y = max(bottoms) + ROW_GAP
        return y - ROW_GAP

    # ---------------------------------------------------------------- squares

    def _op_word(self, key: str) -> str:
        """The word of a step in a side label: ``median``, ``mean``, ``total``."""
        res = self.spec.arrays[key].result
        assert res is not None
        if res.op == "quantile":
            half = not isinstance(res.q, list) and Fraction(str(res.q)) == Fraction(1, 2)
            return "median" if half else "quantile"
        return {"sum": "total", "contract": "total"}.get(res.op, res.op)

    def _side_labels(self, sq: Square) -> tuple[str, str]:
        """The labels of the two results: the order of the steps that made each one."""
        return "total first", f"{self._op_word(sq.summary)} first"

    def _lead(self, sq: Square) -> str:
        """The side label of the explained cell, so its note names the path it explains."""
        if self.highlight is None:
            return ""
        first, second = self._side_labels(sq)
        key = self.highlight[0]
        if key == sq.sum_first:
            return first.capitalize()
        if key == sq.summary_first:
            return second.capitalize()
        return ""

    def _arrow_label(self, g: Group, key: str, x: float, y: float, anchor: str) -> None:
        c = self.theme.colors
        made = setting(_prefix(self.spec, key), FORMULA)
        start = {"middle": x - made.width / 2, "start": x, "end": x - made.width}[anchor]
        draw_formula(g, made, start, y, fill=c.ink)

    def _square_texts(self, sq: Square, keys: set[str], home: set[str]) -> Texts:
        """The explanation, the note and the checks under a square.

        ``keys`` are the arrays the square draws or reads. A check about one array sits
        under the square only when that array is in ``home``.
        """
        texts = Texts()
        if self.highlight and self.highlight[0] in home:
            texts.explain = self.checked.explain(*self.highlight)
            texts.note = self.spec.highlight.note if self.spec.highlight else ""
            texts.lead = self._lead(sq)
        texts.checks = [
            inv.text
            for inv in self.checked.invariants
            if set(inv.arrays) <= keys
            and (inv.kind in ("agree", "differ") or self._home(inv) in home)
        ]
        return texts

    def _results(
        self, g: Group, sq: Square, b1: Block, b2: Block, rx: float, b1_gy: float, bl_gy: float
    ) -> float:
        """Draw the two results at ``rx``, their side labels and the verdict. Return the right."""
        c, f = self.theme.colors, self.fonts
        mark = bool(self.highlight)
        self.draw_block(g, b1, rx, b1_gy, outline=mark)
        self.draw_block(g, b2, rx, bl_gy, outline=mark)
        first, second = self._side_labels(sq)
        side = rx + b2.body_w + 12
        g.text(side, b1_gy + 18, first, size=BODY, fill=c.ink, family=f.label)
        g.text(side, bl_gy + 18, second, size=BODY, fill=c.ink, family=f.label)
        verdict = self._verdict(sq.sum_first, sq.summary_first)
        if verdict:
            g.text(
                rx + b2.body_w / 2,
                (b1_gy + b1.grid_h + bl_gy) / 2 + 6,
                verdict,
                size=16.0,
                fill=c.ink,
                family=f.label,
                anchor="middle",
            )
        return side + max(text_width(t, BODY, f.label) for t in (first, second))

    def _formula_below(self, g: Group, sq: Square, x: float, bottom: float) -> tuple[float, float]:
        """Draw the formula of a square under ``bottom``. Return its width and the new bottom."""
        formula = self._square_formula(
            sq.input, sq.total, sq.summary, sq.sum_first, sq.summary_first
        )
        if not formula:
            return 0.0, bottom
        made = setting(formula, FORMULA)
        draw_formula(g, made, x, bottom + 34, fill=self.theme.colors.ink)
        return made.width, bottom + 34 + 6

    def draw_square(self, canvas: Canvas, index: int, x: float, y: float) -> tuple[float, float]:
        """Draw one commutative square at ``(x, y)``. Return its width and its height."""
        arrange = self.spec.arrange
        assert isinstance(arrange, Squares)
        sq = arrange.squares[index]
        c, f = self.theme.colors, self.fonts
        g = canvas.group(role="square", title=sq.title or f"square {index + 1}")
        arrow_h = COMPACT_ARROW_H if self.compact else ARROW_H
        tl = self.plan(sq.input)
        tr = self.plan(sq.total, axes=False)
        bl = self.plan(sq.summary, axes=False)
        b1 = self.plan(sq.sum_first, axes=False, titled=False)
        b2 = self.plan(sq.summary_first, axes=False, titled=False)
        keys = {sq.input, sq.total, sq.summary, sq.sum_first, sq.summary_first}
        mark = bool(self.highlight and self.highlight[0] in keys)
        top = y
        if sq.title:
            g.text(
                x, y + 13, sq.title, size=SIZE["label"] + 1, fill=c.ink, family=f.title, weight=600
            )
            top = y + 30
        tl_gy = top + tl.head
        tr_x = x + tl.width + arrow_h
        self.draw_block(g, tl, x, tl_gy, outline=mark)
        self.draw_block(g, tr, tr_x, tl_gy, outline=mark)
        bl_gy = tl_gy + max(tl.grid_h, tr.grid_h) + ARROW_V + bl.head
        self.draw_block(g, bl, x, bl_gy, outline=mark)
        b1_gy = bl_gy - b1.grid_h - 26.0
        right = self._results(g, sq, b1, b2, tr_x, b1_gy, bl_gy)
        # arrows
        ax = x + tl.left + tl.grid_w / 2
        mid = tl_gy + tl.grid_h / 2
        g.arrow(x + tl.width + 12, mid, tr_x - 6, mid, stroke=c.ink, sw=1.0, head=7.0)
        self._arrow_label(g, sq.total, (x + tl.width + tr_x) / 2, mid - 8, "middle")
        head_top = bl_gy - bl.head
        g.arrow(ax, tl_gy + tl.grid_h + 8, ax, head_top - 4, stroke=c.ink, sw=1.0, head=7.0)
        self._arrow_label(g, sq.summary, ax + 10, (tl_gy + tl.grid_h + head_top) / 2 + 5, "start")
        rx = tr_x + tr.left + tr.grid_w / 2
        g.arrow(rx, tl_gy + tr.grid_h + 8, rx, b1_gy - 8, stroke=c.ink, sw=1.0, head=7.0)
        self._arrow_label(g, sq.sum_first, rx + 10, (tl_gy + tr.grid_h + b1_gy) / 2 + 5, "start")
        my = bl_gy + bl.grid_h / 2
        g.arrow(x + bl.width + 12, my, tr_x - 6, my, stroke=c.ink, sw=1.0, head=7.0)
        self._arrow_label(g, sq.summary_first, (x + bl.width + tr_x) / 2, my - 8, "middle")
        width = right - x
        bottom = bl_gy + bl.grid_h
        texts = self._square_texts(sq, keys, keys)
        wide = max(width, NOTE_MIN)
        if not texts.empty():
            bottom = self.draw_texts(g, texts, x, bottom, wide)
        made_w, bottom = self._formula_below(g, sq, x, bottom)
        return max(width, made_w, wide), bottom - y

    def _shared(self, arrange: Squares) -> bool:
        """True when every square starts from the same input and the same total."""
        first = arrange.squares[0]
        return len(arrange.squares) > 1 and all(
            sq.input == first.input and sq.total == first.total for sq in arrange.squares
        )

    def draw_shared(self, canvas: Canvas, x: float, y: float) -> tuple[float, float]:
        """Draw squares that share their input and total. Return the width and the height.

        The input and its total are drawn once, at the top. Each square is a band below
        them: its summary, its two results, its checks and its formula. The arrows of the
        first band leave the input and the total. A later band starts its arrows under
        the symbols of the input and the total, at the same x, so nothing is drawn twice.
        """
        arrange = self.spec.arrange
        assert isinstance(arrange, Squares)
        c, f = self.theme.colors, self.fonts
        first = arrange.squares[0]
        arrow_h = COMPACT_ARROW_H if self.compact else ARROW_H
        tl = self.plan(first.input)
        tr = self.plan(first.total, axes=False)
        bands = [
            (
                sq,
                self.plan(sq.summary, axes=False),
                self.plan(sq.sum_first, axes=False, titled=False),
                self.plan(sq.summary_first, axes=False, titled=False),
            )
            for sq in arrange.squares
        ]
        left_w = max([tl.width, *(bl.width for _, bl, _, _ in bands)])
        tr_x = x + left_w + arrow_h
        mark = bool(self.highlight)
        top = canvas.group(role="square", title="input and total")
        tl_gy = y + tl.head
        self.draw_block(top, tl, x, tl_gy, outline=mark)
        self.draw_block(top, tr, tr_x, tl_gy, outline=mark)
        mid = tl_gy + tl.grid_h / 2
        top.arrow(x + tl.width + 12, mid, tr_x - 6, mid, stroke=c.ink, sw=1.0, head=7.0)
        self._arrow_label(top, first.total, (x + tl.width + tr_x) / 2, mid - 8, "middle")
        ax = x + tl.left + tl.grid_w / 2
        rx = tr_x + tr.left + tr.grid_w / 2
        width = tr_x + tr.width - x
        bottom = tl_gy + max(tl.grid_h, tr.grid_h)
        for i, (sq, bl, b1, b2) in enumerate(bands):
            g = canvas.group(role="square", title=sq.title or f"square {i + 1}")
            band = bottom + (14.0 if i == 0 else ROW_GAP)
            if sq.title:
                g.text(
                    x,
                    band + 13,
                    sq.title,
                    size=SIZE["label"] + 1,
                    fill=c.ink,
                    family=f.title,
                    weight=600,
                )
                band += 30
            if i == 0:
                left_start = tl_gy + tl.grid_h + 8
                right_start = tl_gy + tr.grid_h + 8
            else:  # the symbols of the input and the total stand where the arrows start
                for key, sx in ((first.input, ax), (first.total, rx)):
                    made = setting(_sym_tex(key, self.spec), FORMULA)
                    draw_formula(g, made, sx - made.width / 2, band + 12, fill=c.ink)
                left_start = right_start = band + 20
            bl_gy = band + ARROW_V + bl.head
            b1_gy = bl_gy - b1.grid_h - 26.0
            self.draw_block(g, bl, x, bl_gy, outline=mark)
            right = self._results(g, sq, b1, b2, tr_x, b1_gy, bl_gy)
            head_top = bl_gy - bl.head
            g.arrow(ax, left_start, ax, head_top - 4, stroke=c.ink, sw=1.0, head=7.0)
            self._arrow_label(g, sq.summary, ax + 10, (left_start + head_top) / 2 + 5, "start")
            g.arrow(rx, right_start, rx, b1_gy - 8, stroke=c.ink, sw=1.0, head=7.0)
            self._arrow_label(g, sq.sum_first, rx + 10, (right_start + b1_gy) / 2 + 5, "start")
            my = bl_gy + bl.grid_h / 2
            g.arrow(x + bl.width + 12, my, tr_x - 6, my, stroke=c.ink, sw=1.0, head=7.0)
            self._arrow_label(g, sq.summary_first, (x + bl.width + tr_x) / 2, my - 8, "middle")
            width = max(width, right - x)
            bottom = bl_gy + bl.grid_h
            keys = {sq.input, sq.total, sq.summary, sq.sum_first, sq.summary_first}
            home = {sq.summary, sq.sum_first, sq.summary_first}
            if i == 0:
                home |= {sq.input, sq.total}
            texts = self._square_texts(sq, keys, home)
            if not texts.empty():
                bottom = self.draw_texts(g, texts, x, bottom, max(width, NOTE_MIN))
            made_w, bottom = self._formula_below(g, sq, x, bottom)
            width = max(width, made_w)
        return width, bottom - y

    def _verdict(self, a: str, b: str) -> str | None:
        for inv in self.checked.invariants:
            if set(inv.arrays) == {a, b}:
                return "=" if inv.kind == "agree" else "≠"
        return None

    def _square_formula(
        self, x: str, total: str, summary: str, sum_first: str, summary_first: str
    ) -> str | None:
        spec = self.spec
        verdict = self._verdict(sum_first, summary_first)
        if verdict is None or any(
            self.checked.grids.get(k) is None for k in (total, summary, sum_first, summary_first)
        ):
            return None
        sx = _sym_tex(x, spec)
        left = f"{_prefix(spec, sum_first)}\\ ({_prefix(spec, total)}\\ {sx})"
        right = f"{_prefix(spec, summary_first)}\\ {_prefix(spec, summary)}\\ ({sx})"
        relation = "=" if verdict == "=" else "\\neq"
        return f"{left} {relation} {right}"

    def draw_squares(self, canvas: Canvas) -> float:
        arrange = self.spec.arrange
        assert isinstance(arrange, Squares)
        avail = (self.width - 2 * MARGIN) if self.width else float("inf")
        if self._shared(arrange):
            for compact in (False, True):
                self.compact = compact
                w, _ = self.draw_shared(Group(), 0.0, 0.0)
                if w <= avail:
                    break
            return self.draw_shared(canvas, 0.0, 0.0)[1]
        # measure each square on a scratch canvas, then place them
        sizes: list[tuple[float, float]] = []
        for compact in (False, True):
            self.compact = compact
            sizes = [self.draw_square(Group(), i, 0.0, 0.0) for i in range(len(arrange.squares))]
            if max(w for w, _ in sizes) <= avail:
                break
        total = sum(w for w, _ in sizes) + ARRAY_GAP * (len(sizes) - 1)
        side_by_side = total <= avail
        x = y = 0.0
        bottom = 0.0
        for i, (w, h) in enumerate(sizes):
            self.draw_square(canvas, i, x, y)
            if side_by_side:
                x += w + ARRAY_GAP
                bottom = max(bottom, y + h)
            else:
                y += h + ROW_GAP
                bottom = y - ROW_GAP
        return bottom

    # ---------------------------------------------------------------- the rest

    def formula_lines(self) -> list[str]:
        spec = self.spec
        if isinstance(spec.arrange, Squares):
            return []  # each square carries its own formula line
        out = []
        for key in drawn_arrays(spec):
            if self.checked.grids.get(key) is None:
                continue
            tex = _formula_of(spec, key)
            if tex:
                out.append(tex)
        return out

    def shade_line(self) -> str:
        """The footer line that says what the shade means. Empty when no cell is shaded.

        Every cell prints its value, so a ramp per quantity would repeat the digits. One
        line says how to read the shade instead.
        """
        if self.shade.flat:
            return ""
        live = [
            name
            for name, keys in self.shade.groups.items()
            if any(self.checked.grids.get(k) is not None for k in keys)
        ]
        if not live:
            return ""
        shared = any(len(self.shade.groups[name]) > 1 for name in live)
        return f"{SHADE} {SHARED}" if shared else SHADE

    def draw_code(self, canvas: Canvas, y: float) -> float:
        c, f = self.theme.colors, self.fonts
        code = self.spec.code
        assert code is not None
        g = canvas.group(role="code", title="code, not run by okasa")
        g.text(0, y + 11, code, size=CAPTION, fill=c.ink, family="mono")
        x = text_width(code, CAPTION, "mono") + 16
        g.text(x, y + 11, "code, not run by okasa", size=CAPTION, fill=c.muted, family=f.label)
        return y + 16.0


def _join(items: list[str]) -> str:
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " and " + items[-1]


@register("worked-example")
class WorkedExampleLayout(Layout):
    """Worked example: arrays as cell grids of checked toy values with one cell explained."""

    supports = {"worked-example"}
    options = {}
    draws_nodes = False

    def build(self, model: Checked, *, detail: Detail, theme: Theme) -> Scene:
        if theme.family not in ("paper", "math"):
            reason = REFUSED.get(theme.family, "is not one of them")
            raise ValueError(
                "layout 'worked-example' draws the paper, print, dark and math themes. "
                f"Theme {theme.name!r} {reason}"
            )
        spec = model.spec
        painter = _Painter(model, theme, detail, self.width)
        scene = Scene(theme=theme, title=spec.title, desc=spec.caption or spec.title)
        title = scene.group(role="title")
        content = scene.group(role="figure", title=spec.title)
        arrange = spec.arrange or Row(kind="row", order=drawn_arrays(spec))
        if isinstance(arrange, Squares):
            y = painter.draw_squares(content)
        else:
            y = painter.draw_row(content, list(arrange.order))
        y += 32.0
        for tex in painter.formula_lines():
            made = setting(tex, FORMULA)
            draw_formula(content, made, 0.0, y + 14, fill=theme.colors.ink)
            y += 26.0
        if spec.code and detail == "full":
            y = painter.draw_code(content, y + 4) + 8.0
        box = content.bbox()
        width = max(box.w if box else 0.0, 480.0)
        top = self._title(title, painter, width)
        content.dx, content.dy = MARGIN, top
        self._footer(scene, painter, MARGIN, top + max(y, box.y2 if box else 0.0) + 20.0, width)
        scene.meta["worked"] = {
            "outlines": {
                "highlight": 1 if painter.highlight else 0,
                "feeds": sum(len(v) for v in painter.feeds.values()),
            }
        }
        return scene.fit()

    def _title(self, canvas: Group, painter: _Painter, width: float) -> float:
        c, spec = painter.theme.colors, painter.spec
        f = painter.fonts
        y = 40.0
        narrow = width < 560
        badge_w = text_width(BADGE, SIZE["small"], "sans", 700, 0.04) + 14
        title_w = width if narrow else width - badge_w - 24
        cursor = y
        for line in wrap(spec.title, title_w, SIZE["title"], f.title, 600):
            canvas.text(
                MARGIN, cursor, line, size=SIZE["title"], fill=c.ink, family=f.title, weight=600
            )
            cursor += SIZE["title"] * 1.25
        cursor -= SIZE["title"] * 1.25
        if spec.subtitle and painter.detail == "full":
            cursor += 20
            cursor = (
                paragraph(
                    canvas,
                    MARGIN,
                    cursor,
                    spec.subtitle,
                    title_w,
                    size=SIZE["subtitle"],
                    fill=c.muted,
                    family=f.label,
                )
                - SIZE["subtitle"] * 1.35
            )
        if narrow:
            cursor += 24
            badge(canvas, MARGIN, cursor, BADGE, fill=c.ink, ink=c.canvas)
        else:
            badge(canvas, MARGIN + width, y - 2, BADGE, fill=c.ink, ink=c.canvas, anchor="end")
        return cursor + 28.0

    def _footer(self, scene: Scene, painter: _Painter, x: float, y: float, width: float) -> None:
        c, checked = painter.theme.colors, painter.checked
        f = painter.fonts
        g = scene.group(role="footer")
        g.line(x, y, x + width, y, stroke=c.hair, sw=1)
        lines: list[tuple[str, str]] = [(ILLUSTRATIVE, c.ink)]
        lines += [(note, c.ink) for note in checked.notes]
        counted = checked.results()
        n = len(checked.invariants)
        parts = []
        if len(counted) > 3:
            parts.append(f"every value of its {len(counted)} results")
        elif counted:
            parts.append(f"every value of {_join([painter.spec.symbol(k) for k in counted])}")
        if n:
            parts.append(f"{n} invariant{'s' if n != 1 else ''}")
        if parts:
            lines.append((f"okasa checked {' and '.join(parts)} on these values.", c.muted))
        if painter.highlight:
            outline = f"{OUTLINE} {OUTLINE_FEEDS}" if painter.feeds else OUTLINE
            lines.append((outline, c.muted))
        if painter.shade_line():
            lines.append((painter.shade_line(), c.muted))
        lines += [(m, c.muted) for m in _quantile_lines(checked)]
        cursor = y + 20
        for text, fill in lines:
            cursor = paragraph(
                g, x, cursor, text, width, size=SIZE["small"], fill=fill, family=f.label
            )


def _quantile_lines(checked: Checked) -> list[str]:
    spec = checked.spec
    seen: dict[str, str] = {}
    for key in drawn_arrays(spec):
        res = spec.arrays[key].result
        if res is None or res.op != "quantile" or checked.grids.get(key) is None:
            continue
        who = (
            f"members weighted by {spec.symbol(res.weights)}"
            if res.weights
            else "members weighted equally"
        )
        seen[f"Quantile method {res.method}, {who}."] = key
    return list(seen)
