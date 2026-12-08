"""Order of reductions: a lattice of dimension sets and commutative squares.

Panel a draws the per-cell steps of the run as a strip, in run order, and under it the
sets of dimensions an array passes through when the contracting and reducing steps of
one lineage run in every order. Panel b draws one square per pair of steps that are
adjacent in the run or become adjacent after swaps the plan declares, and says whether
the two orders agree. The verdict of every square is the one of
``okasa.provenance.commute.commutation``: declared properties only, never a case by
name.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, field

from okasa.layouts import Layout, register
from okasa.provenance import plan_for
from okasa.provenance.commute import (
    Commutation,
    commutation,
    is_pointwise,
    is_sum,
    removed,
)
from okasa.provenance.doctext import document_badge, is_document
from okasa.provenance.model import PlanDocument, Step
from okasa.scene.notation import Line, Piece, flow, is_math, math_piece, note_paragraph, text_piece
from okasa.scene.parts import (
    NOTES_SEE_LEGEND,
    PRESET_HOOK,
    SIZE,
    badge,
    gaps_below,
    mode_text,
    plan_sentence,
)
from okasa.scene.planparts import index_entries, index_key, stated_roles
from okasa.scene.primitives import Canvas, Scene
from okasa.scene.text import text_width, wrap
from okasa.semantics.model import SemanticModel
from okasa.themes import Theme
from okasa.vocab import conditions

MARGIN = 32.0
PANEL_GAP = 48.0
FULL_LIMIT = 1600.0
NARROW_LIMIT = 1000.0
NODE_H = 40.0
ROW_PITCH = 92.0
NODE_GAP = 48.0
SQUARE_W = 280.0
SQUARE_H = 112.0
SQUARE_GAP = 40.0
MAX_OPS = 8
MAX_SQUARES = 4
_NOTICE = "Positions and lengths carry no size."
_WORDS = {"=": "agree", "≠": "differ in general", "?": "property not declared"}
_CONDITIONAL = "agree under a condition"
_RANK = {"≠": 0, "=": 1, "?": 2}
#: The ``why`` of a swap of two steps on separate inputs. It is no verdict of ``commutation``.
INDEPENDENT = "independent"
_INDEPENDENT_TEXT = "independent: different inputs"


# ------------------------------------------------------------------ verdict words


def clause(ids: Sequence[str], plan: PlanDocument | None = None) -> str:
    """The conditions of a commutation as one clause, joined with "and".

    The sentences come from the vocabulary. A plan read from a document states no condition:
    its pairs come from its order constraints alone."""
    known = conditions()
    return " and ".join(known.get(i, i) for i in ids)


def verdict_word(found: Commutation) -> str:
    """The word printed under the glyph of a square."""
    return _CONDITIONAL if found.conditional else _WORDS[found.glyph]


def lattice_sentence(verdicts: Sequence[Commutation]) -> str:
    """The verdict line of panel a, from the verdicts of the squares of panel b."""
    glyphs = {v.glyph for v in verdicts}
    if "≠" in glyphs:
        return "Values can differ."
    if glyphs == {"="}:
        if any(v.conditional for v in verdicts):
            return "Values agree under the conditions of panel b."
        return "Values agree."
    return "Agreement not declared."


def _sentence(text: str) -> str:
    text = text.strip()
    return (text[:1].upper() + text[1:]).rstrip(".") + "." if text else ""


# ------------------------------------------------------------------ the lineage


@dataclass
class _Op:
    step: Step
    src: str | None  # the array it reads on the lineage
    out: str  # the array it makes on the lineage
    removed: tuple[str, ...]
    added: tuple[str, ...]
    label: str = ""  # TeX of the operator: the spec node's symbol, else built from the concept
    alt_of: int | None = None  # a sibling of the reduction at this index, on the same input
    siblings: int = 1  # for the first of a slot: the steps of the slot

    @property
    def pointwise(self) -> bool:
        return is_pointwise(self.step)


def _removed_added(step: Step) -> tuple[tuple[str, ...], tuple[str, ...]]:
    gone = [t.dim for t in step.transform if t.kind in ("contract-into", "reduce")]
    added = [t.into for t in step.transform if t.kind == "contract-into" and t.into]
    added += [t.dim for t in step.transform if t.kind == "introduce"]
    return tuple(gone), tuple(added)


def _is_reducing(step: Step) -> bool:
    return bool(removed(step))


class _Graph:
    """The arrays of a plan and the steps that make them."""

    def __init__(self, plan: PlanDocument) -> None:
        self.plan = plan
        self.made_by = {o.name: s for s in plan.steps for o in s.outputs}
        self.index = {s.id: i for i, s in enumerate(plan.steps)}
        self.arrays = {o.name: o for s in plan.steps for o in s.outputs}
        self._anc: dict[str, dict[str, Step]] = {}

    def ancestors(self, step: Step) -> dict[str, Step]:
        """The step and every step it depends on, by id."""
        if step.id not in self._anc:
            found = {step.id: step}
            for name in step.inputs:
                parent = self.made_by.get(name)
                if parent is not None and parent.id != step.id:
                    found.update(self.ancestors(parent))
            self._anc[step.id] = found
        return self._anc[step.id]

    def reductions(self, step: Step) -> int:
        return sum(1 for s in self.ancestors(step).values() if _is_reducing(s))

    def dims(self, name: str | None) -> list[str]:
        out = self.arrays.get(name or "")
        return [d.name for d in out.dims] if out is not None else []

    def main(self, step: Step) -> str | None:
        """The input the lineage follows: not an operand, the most reductions behind it, then
        the most dimensions. A weights array or a bound is never the lineage."""
        pool = [i for i in step.inputs if i not in step.operands and i in self.made_by]
        if not pool:
            return None
        return max(pool, key=lambda i: (self.reductions(self.made_by[i]), len(self.dims(i))))

    def derives(self, name: str, steps: Sequence[Step]) -> bool:
        """Whether array ``name`` depends on one of ``steps``."""
        parent = self.made_by.get(name)
        return parent is not None and any(s.id in self.ancestors(parent) for s in steps)


@dataclass
class _Lineage:
    """What the layout draws, found in the plan."""

    start: list[str] = field(default_factory=list)
    ops: list[_Op] = field(default_factory=list)  # reducing steps, slot by slot
    left_out: int = 0
    pre: list[Step] = field(default_factory=list)  # per-cell steps before the first reduction
    mid: list[Step] = field(default_factory=list)  # per-cell steps between reductions
    later: list[Step] = field(default_factory=list)  # per-cell steps after the last reduction
    side: list[Step] = field(default_factory=list)  # reducing steps not on the lineage
    #: Groups in run order. A group is one per-cell step, or the siblings of one slot.
    line: list[list[_Op]] = field(default_factory=list)


def _members(plan: PlanDocument) -> tuple[_Graph, list[Step]]:
    """The steps the final output depends on, in plan order, loads left out.

    Of the outputs that nothing reads, the one with most reductions behind it wins, then
    the later one.
    """
    graph = _Graph(plan)
    read = {i for s in plan.steps for i in s.inputs}
    best: tuple[tuple[int, int], Step] | None = None
    for index, step in enumerate(plan.steps):
        if step.op == "load" or all(o.name in read for o in step.outputs):
            continue
        key = (graph.reductions(step), index)
        if best is None or key >= best[0]:
            best = (key, step)
    if best is None:
        return graph, []
    found = graph.ancestors(best[1])
    return graph, [s for s in plan.steps if s.id in found and s.op != "load"]


def _slots(graph: _Graph, members: Sequence[Step]) -> tuple[list[list[Step]], list[Step]]:
    """Reducing steps as slots of siblings, and the reducing steps left out as side steps.

    Siblings read one array and remove the same dimensions, for example the mean and
    the quantiles of one array. A step is a side step when it removes a dimension its main
    input lacks, or when its input does not come from the slot before.
    """
    slots: dict[tuple[str | None, frozenset[str]], list[Step]] = {}
    side: list[Step] = []
    chain: list[Step] = []
    # The lattice follows the lineage of the value. An array that a later step takes only as a
    # fixed operand, a factor or a bound, is a side branch of that lineage.
    fixed = {name for step in graph.plan.steps for name in step.operands}
    for step in members:
        if not _is_reducing(step):
            continue
        if step.outputs and all(o.name in fixed for o in step.outputs):
            side.append(step)
            continue
        main = graph.main(step)
        if not removed(step) <= set(graph.dims(main)):
            side.append(step)
            continue
        key = (main, frozenset(removed(step)))
        if key in slots:
            slots[key].append(step)
            continue
        if chain and main is not None and not graph.derives(main, chain):
            side.append(step)
            continue
        slots[key] = [step]
        chain = slots[key]
    return list(slots.values()), side


def _analyse(model: SemanticModel, plan: PlanDocument) -> _Lineage:
    graph, members = _members(plan)
    result = _Lineage()
    slots, result.side = _slots(graph, members)
    if not slots:
        return result
    symbols = _symbols(plan)
    kept: list[list[_Op]] = []
    for slot in slots:
        group: list[_Op] = []
        for step in slot:
            gone, added = _removed_added(step)
            op = _Op(step, graph.main(step), step.outputs[0].name, gone, added)
            op.label = _operator_tex(model, step, gone, added, symbols)
            group.append(op)
        kept.append(group)
    result.left_out = max(0, len(kept) - MAX_OPS)
    kept = kept[result.left_out :]
    for group in kept:
        head = len(result.ops)
        group[0].siblings = len(group)
        for k, op in enumerate(group):
            op.alt_of = head if k else None
            result.ops.append(op)
    first = kept[0][0]
    if first.src and first.src in graph.arrays:
        result.start = graph.dims(first.src)
    else:  # the lineage starts at the step itself: undo its own change
        result.start = [d for d in graph.dims(first.out) if d not in first.added]
        result.start += [d for d in first.removed if d not in result.start]
    first_at = graph.index[first.step.id]
    last_at = graph.index[kept[-1][0].step.id]
    items = [(graph.index[g[0].step.id], g) for g in kept]
    for step in members:
        if not (is_pointwise(step) or step.couples):  # an opaque step is drawn, never as per cell
            continue
        at = graph.index[step.id]
        bucket = result.pre if at < first_at else result.mid if at < last_at else result.later
        bucket.append(step)
        if bucket is not result.later:
            op = _Op(step, graph.main(step), step.outputs[0].name if step.outputs else "", (), ())
            op.label = _operator_tex(model, step, (), (), symbols)
            items.append((at, [op]))
    result.line = [g for _, g in sorted(items, key=lambda t: t[0])]
    return result


def _concept(model: SemanticModel, step: Step) -> str | None:
    try:
        return getattr(model.node(step.id).spec, "concept", None) or None
    except KeyError:
        return None


def _collect(model: SemanticModel, plan: PlanDocument) -> tuple[list[str], list[_Op], int]:
    """The dimensions entering the first reduction, the reductions and how many were left out."""
    found = _analyse(model, plan)
    return found.start, found.ops, found.left_out


def _ordered(dims: Sequence[str], plan: PlanDocument) -> tuple[str, ...]:
    rank = {d.name: i for i, d in enumerate(plan.dims)}
    return tuple(sorted(dict.fromkeys(dims), key=lambda d: (rank.get(d, len(rank)), d)))


def _sym(symbols: dict[str, str], name: str) -> str:
    """The index letter of a dimension. A bare name of several letters is set upright."""
    found = symbols.get(name, name)
    return rf"\mathrm{{{found}}}" if len(found) > 1 and found.isalpha() else found


def _symbols(plan: PlanDocument) -> dict[str, str]:
    """One letter per dimension: the plan's symbol, else a free letter of its name."""
    out: dict[str, str] = {}
    used: set[str] = set()
    for d in plan.dims:
        if d.symbol and d.symbol not in used and len(d.symbol) <= 12:
            out[d.name] = d.symbol
            used.add(d.symbol)
    for d in plan.dims:
        if d.name not in out:
            pool = f"{d.name.lower()}abcdefghijklmnopqrstuvwxyz"
            letter = next((c for c in pool if c.isalpha() and c not in used), d.name)
            out[d.name] = letter
            used.add(letter)
    return out


# ------------------------------------------------------------------ the lattice


@dataclass
class _Node:
    key: frozenset[int]
    dims: tuple[str, ...]
    on_flow: bool
    symbol: Line | None = None  # the array symbol in the corner
    lines: list[Line] = field(default_factory=list)
    x: float = 0.0
    y: float = 0.0
    w: float = 0.0
    h: float = NODE_H


@dataclass
class _Edge:
    a: frozenset[int]
    b: frozenset[int]
    op: int
    on_flow: bool
    alt: int = 0  # the sibling of the slot this edge draws


def _apply(dims: Sequence[str], op: _Op) -> list[str]:
    kept = [d for d in dims if d not in op.removed]
    return kept + [d for d in op.added if d not in kept]


def _can(dims: Sequence[str], op: _Op) -> bool:
    return set(op.removed) <= set(dims)


def _build_lattice(
    start: Sequence[str], ops: Sequence[_Op], plan: PlanDocument
) -> tuple[dict[frozenset[int], _Node], list[_Edge]]:
    """The sets reached by every order for k ≤ 3, else the flow path and one swap away."""
    k = len(ops)
    prefix = [frozenset(range(i)) for i in range(k + 1)]
    sets: dict[frozenset[int], list[str]] = {prefix[0]: list(start)}
    edges: list[_Edge] = []

    def add(a: frozenset[int], j: int) -> frozenset[int]:
        b = a | {j}
        sets.setdefault(b, _apply(sets[a], ops[j]))
        on_flow = a == prefix[len(a)] and j == len(a)
        if not any(e.a == a and e.op == j for e in edges):
            edges.append(_Edge(a, b, j, on_flow))
        return b

    if k <= 3 and not any(op.siblings > 1 for op in ops):
        frontier = [prefix[0]]
        for _ in range(k):
            nxt: list[frozenset[int]] = []
            for a in frontier:
                for j in range(k):
                    if j not in a and (
                        _can(sets[a], ops[j]) or (a == prefix[len(a)] and j == len(a))
                    ):
                        b = add(a, j)
                        if b not in nxt:
                            nxt.append(b)
            frontier = sorted(nxt, key=lambda s: sorted(s))
    else:
        for i in range(k):
            add(prefix[i], i)
        for i in range(k - 1):
            first, second = ops[i], ops[i + 1]
            apart = not set(first.removed) & set(second.removed)
            if apart and _can(sets[prefix[i]], first) and _can(sets[prefix[i]], second):
                alt = add(prefix[i], i + 1)
                sets.setdefault(prefix[i + 2], sets[prefix[i + 2]])
                if not any(e.a == alt and e.op == i for e in edges):
                    edges.append(_Edge(alt, prefix[i + 2], i, False))
    for e in list(edges):  # the siblings of a slot make parallel edges
        edges.extend(_Edge(e.a, e.b, e.op, e.on_flow, alt) for alt in range(1, ops[e.op].siblings))
    nodes = {key: _Node(key, _ordered(dims, plan), key in prefix) for key, dims in sets.items()}
    return nodes, edges


def _set_lines(dims: Sequence[str], symbols: dict[str, str], room: float) -> list[Line]:
    """``{r, t, b}`` as lines of notation. It breaks only after a comma."""
    letters = [_sym(symbols, d) for d in dims]
    if not letters:
        return [Line((math_piece(r"\{\}"),))]
    pieces = []
    for i, letter in enumerate(letters):
        head = r"\{" if i == 0 else ""
        tail = r"\}" if i == len(letters) - 1 else ","
        pieces.append(math_piece(f"{head}{letter}{tail}"))
    return flow(pieces, room)


@dataclass
class _Lattice:
    nodes: list[_Node]
    edges: list[_Edge]
    width: float
    height: float
    by_key: dict[frozenset[int], _Node]


def _place(
    start: Sequence[str],
    ops: Sequence[_Op],
    plan: PlanDocument,
    symbols: dict[str, str],
    tags: dict[frozenset[int], Line],
    room: float,
) -> _Lattice:
    """Place the nodes in rows. A set never wraps unless the rows do not fit ``room``."""
    by_key, edges = _build_lattice(start, ops, plan)
    lat = _arrange(by_key, edges, symbols, tags, room, wrap=False)
    if lat.width > room + 0.5:
        lat = _arrange(by_key, edges, symbols, tags, room, wrap=True)
    return lat


def _arrange(
    by_key: dict[frozenset[int], _Node],
    edges: list[_Edge],
    symbols: dict[str, str],
    tags: dict[frozenset[int], Line],
    room: float,
    *,
    wrap: bool,
) -> _Lattice:
    rows: dict[int, list[_Node]] = {}
    for node in by_key.values():
        rows.setdefault(len(node.key), []).append(node)
    widest = max(len(r) for r in rows.values())
    gap = NODE_GAP if widest == 1 else max(16.0, min(NODE_GAP, (room - 120.0 * widest) / widest))
    cap = max(80.0, min(220.0, (room - gap * (widest - 1)) / widest - 32.0)) if wrap else 1e9
    for node in by_key.values():
        node.lines = _set_lines(node.dims, symbols, cap)
        node.symbol = tags.get(node.key)
        width = max(line.width for line in node.lines) + 32.0
        if node.symbol:
            width = max(width, node.symbol.width + 16.0)
        if not node.on_flow:
            width = max(width, text_width("not computed", SIZE["small"]) + 16.0)
        node.w = max(width, 72.0)
        node.h = max(NODE_H, 14.0 + 20.0 * len(node.lines) + (14.0 if not node.on_flow else 0.0))
    pitch = max(ROW_PITCH, max(n.h for n in by_key.values()) + 32.0)
    for n in rows:
        rows[n] = sorted(rows[n], key=lambda s: (not s.on_flow, sorted(s.key)))

    def span(row: list[_Node], g: float) -> float:
        return sum(s.w for s in row) + g * (len(row) - 1)

    if not wrap:  # the widest gap at which the rows fit
        for g in (NODE_GAP, 32.0, 24.0, 16.0):
            gap = g
            if max(span(r, g) for r in rows.values()) <= room + 0.5:
                break
    total = max(span(r, gap) for r in rows.values())
    for n, row in rows.items():
        x = (total - span(row, gap)) / 2
        for s in row:
            s.x, s.y = x, n * pitch
            x += s.w + gap
    height = max(rows) * pitch + max(s.h for s in rows[max(rows)])
    return _Lattice(list(by_key.values()), edges, total, height, by_key)


# ------------------------------------------------------------------ squares


@dataclass
class _Square:
    a: _Op
    b: _Op
    result: Commutation
    corners: dict[str, Line]
    top: Line  # label of the first operation
    left: Line  # label of the second operation
    #: Steps between the pair in the run, each with the step it swaps with and the verdict.
    between: list[tuple[Step, Step, Commutation]] = field(default_factory=list)
    left_pad: float = 0.0
    right_pad: float = 0.0
    width: float = SQUARE_W
    corner_l: float = 0.0
    corner_r: float = 0.0
    why: list[Line] = field(default_factory=list)  # the verdict clause, in ink
    reason: list[Line] = field(default_factory=list)
    declared: str = ""  # the sentence the plan declares for a step that does not commute
    flowed: list[Line] = field(default_factory=list)
    plan: PlanDocument | None = None

    @property
    def height(self) -> float:
        rows = [*self.why, *self.reason, *self.flowed]
        return SQUARE_H + 36.0 + sum(_pitch(line) for line in rows) + 17.0


def _words(text: str, size: float) -> list[Piece]:
    """Words as pieces, so that a line breaks between them."""
    return [text_piece(w, size) for w in text.split()]


def _pitch(line: Line) -> float:
    """The distance to the next line: more for a line that holds notation."""
    return 21.0 if line.has_math else 14.0


WORDS_MAX = 18  # the longest name of an array printed in a corner
LABEL_MAX = 170.0  # the widest operator symbol of the spec drawn on an arrow


def _spec_symbol(model: SemanticModel, name: str | None) -> str | None:
    """The TeX symbol of a spec node, or ``None``."""
    if not name:
        return None
    try:
        raw = getattr(model.node(name).spec, "symbol", None)
    except KeyError:
        return None
    return str(raw) if raw and is_math(raw) else None


def _plain_symbol(model: SemanticModel, name: str) -> str | None:
    """The symbol of a spec node when it is a plain word such as ``clamp``."""
    try:
        raw = getattr(model.node(name).spec, "symbol", None)
    except KeyError:
        return None
    return str(raw) if raw and re.fullmatch(r"[A-Za-z][A-Za-z0-9 ]{0,15}", str(raw)) else None


def _operator_tex(
    model: SemanticModel,
    step: Step,
    gone: Sequence[str],
    added: Sequence[str],
    symbols: dict[str, str],
) -> str:
    """What the operator is called on an arrow: the spec's own symbol, else the concept.

    A sum with fixed weights is ``Σ`` only when the declared properties say so. A resample
    is ``mean`` from the indices it takes to the one it makes. An order statistic is ``Q``,
    a certainty equivalent ``CE``. A step that removes nothing is its symbol or its verb.
    """
    own = _spec_symbol(model, step.id)
    if own and math_piece(own).width <= LABEL_MAX and math_piece(own).formula is not None:
        return own
    if not gone:
        word = _plain_symbol(model, step.id) or step.op
        return rf"\mathrm{{{word}}}"
    letters = ",".join(_sym(symbols, d) for d in gone)
    if step.op == "resample" and is_sum(step):
        into = ",".join(_sym(symbols, d) for d in added)
        return (
            rf"\mathrm{{mean}}_{{{letters}\to {into}}}"
            if into
            else rf"\mathrm{{mean}}_{{{letters}}}"
        )
    if is_sum(step):
        return rf"\Sigma_{{{letters}}}"
    if step.order_statistic:
        return rf"Q_{{{letters}}}"
    if (_concept(model, step) or "") == "certainty-equivalent":
        return rf"\mathrm{{CE}}_{{{letters}}}"
    return rf"\mathrm{{{step.op}}}_{{{letters}}}"


_COMMUTES = {
    "yes": "commutes with sums",
    "when": "commutes with sums, under a condition",
    "no": "does not commute with sums",
}


def _props(op: _Op) -> str:
    step = op.step
    if step.n is not None:  # a step of a document: its own statement, never the vocabulary's
        word = {True: "linear on a fixed set of valued cells", False: "not linear"}
        said = (
            word[step.stated_linear] if step.stated_linear is not None else "linearity not stated"
        )
        return f"{step.title} · {said}"
    text = _COMMUTES.get(step.commutes or "", "commutation not declared")
    return f"{step.op} · {text}" + (" · order statistic" if step.order_statistic else "")


def _clean(text: str | None) -> str | None:
    """A plain-text fallback that carries no raw markup."""
    if text and not any(m in text for m in ("^", "_", "\\", "{")):
        return text
    return None


def _short(words: str) -> str:
    return words if len(words) <= WORDS_MAX else words[: WORDS_MAX - 1] + "…"


def _array_name(model: SemanticModel, plan: PlanDocument, name: str | None) -> tuple[str, str]:
    """``(tex, words)`` of an array: the spec symbol, else plain words.

    The words are the plan's plain symbol, else the spec's ``short`` or ``label``. Several
    arrays in one symbol, such as ``c^{cc},\\ c^{nc}``, are set in parentheses.
    """
    if not name:
        return "", ""
    tex = None if plan.source != "config" else _spec_symbol(model, name)
    if tex:
        pair = bool(re.search(r",\\?\s", tex)) and not tex.startswith("(")
        return (f"({tex})" if pair else tex), ""
    plain = next((o.symbol for s in plan.steps for o in s.outputs if o.name == name), None)
    if _clean(plain):
        return "", _short(str(plain))
    try:
        spec = model.node(name).spec
        words = _clean(getattr(spec, "short", None)) or _clean(getattr(spec, "label", None))
    except KeyError:
        words = None
    return "", _short(words or "")


def _corner(array: tuple[str, str], dims: Sequence[str], symbols: dict[str, str]) -> Line:
    """``symbol[index]``. An array with no symbol prints its plain name before the index."""
    tex, words = array
    index = ",".join(_sym(symbols, d) for d in dims)
    pieces: list[Piece] = []
    if words:
        pieces.append(text_piece(words, SIZE["small"]))
    pieces.append(math_piece(f"{tex}[{index}]"))
    return Line(tuple(pieces))


def _tilde(array: tuple[str, str]) -> tuple[str, str]:
    """The array as the other order makes it: a tilde over its symbol."""
    tex, words = array
    if not tex:
        return "", words
    if tex.startswith("("):  # a pair of arrays: a prime, since a tilde would sit on the comma
        return tex + "'", ""
    made = "\\tilde{" + tex + "}"
    return (made, "") if math_piece(made).formula is not None else (tex + "'", "")


def _declared(model: SemanticModel, step: Step) -> str:
    """The note of a step that says it does not commute, in the words of its own declaration.

    It is a sentence of the notes of the node, for example "A ratio of two sums does not
    commute with a sum over another axis." Empty when the step states none."""
    if step.commutes != "no":
        return ""
    try:
        notes = getattr(model.node(step.id).spec, "notes", None) or []
    except KeyError:
        return ""
    return next((n for n in notes if "does not commute" in n and "\\" not in n), "")


def _agrees(plan: PlanDocument, graph: _Graph, a: _Op, b: _Op) -> Commutation | None:
    """The verdict of a swap when the plan declares it ``=``, else ``None``.

    Two steps with no data between them, neither reading what the other makes, run on
    separate arrays: their order changes no value."""
    if b.step.id not in graph.ancestors(a.step) and a.step.id not in graph.ancestors(b.step):
        return Commutation("=", why=INDEPENDENT)
    found = commutation(plan, a.step, b.step)
    return found if found.glyph == "=" else None


def _swaps(
    plan: PlanDocument, graph: _Graph, a: _Op, b: _Op, between: Sequence[list[_Op]]
) -> tuple[list[list[_Op]], list[tuple[Step, Step, Commutation]]] | None:
    """How the groups between ``a`` and ``b`` can leave, so that the pair becomes adjacent.

    The first ``m`` groups pass to the left of ``a``, the others to the right of ``b``. Each
    swap must be declared ``=``. Returns the groups that moved left and every swap, or
    ``None`` when no split works. The smallest ``m`` wins.
    """
    for m in range(len(between) + 1):
        notes: list[tuple[Step, Step, Commutation]] = []
        ok = True
        for k, group in enumerate(between):
            for other in group:
                partner, first, second = (a, a, other) if k < m else (b, other, b)
                found = _agrees(plan, graph, first, second)
                if found is None:
                    ok = False
                    break
                notes.append((other.step, partner.step, found))
            if not ok:
                break
        if ok:
            return list(between[:m]), notes
    return None


def _make_square(
    model: SemanticModel,
    plan: PlanDocument,
    symbols: dict[str, str],
    a: _Op,
    b: _Op,
    before: Sequence[str],
    adjacent: bool,
    notes: list[tuple[Step, Step, Commutation]],
) -> _Square:
    blank = ("", "")
    tl, tr, br = (
        (
            _array_name(model, plan, a.src),
            _array_name(model, plan, a.out),
            _array_name(model, plan, b.out),
        )
        if adjacent
        else (blank, blank, blank)
    )
    tilde = _tilde(tl)
    after_a = _ordered(_apply(before, a), plan)
    after_b = _ordered(_apply(before, b), plan)
    after_ab = _ordered(_apply(_apply(before, a), b), plan)
    corners = {
        "tl": _corner(tl, _ordered(before, plan), symbols),
        "tr": _corner(tr, after_a, symbols),
        "bl": _corner(tilde, after_b, symbols),
        "br": _corner(br, after_ab, symbols),
    }
    top = Line((math_piece(a.label),))
    left = Line((math_piece(b.label),))
    sq = _Square(a, b, commutation(plan, a.step, b.step), corners, top, left, notes, plan=plan)
    if sq.result.glyph == "≠" and not sq.result.order_statistic:
        sq.declared = _declared(model, a.step) or _declared(model, b.step)
    sq.corner_l = max(corners["tl"].width, corners["bl"].width)
    sq.corner_r = max(corners["tr"].width, corners["br"].width)
    word = text_width(verdict_word(sq.result), SIZE["label"]) + 16.0
    arrow = max(top.width + 32.0, 48.0, word)
    sq.left_pad = max(0.0, left.width + 10.0 - sq.corner_l / 2)
    sq.right_pad = max(0.0, left.width + 10.0 - sq.corner_r / 2)
    sq.width = max(SQUARE_W, sq.left_pad + sq.corner_l + arrow + sq.corner_r + sq.right_pad + 16.0)
    return sq


def _rank(sq: _Square) -> int:
    """``≠`` first, then a conditional ``=``, then ``?``, then ``=``."""
    glyph = sq.result.glyph
    if glyph == "=":
        return 1 if sq.result.conditional else 3
    return _RANK[glyph] if glyph == "≠" else 2


def _squares(
    model: SemanticModel, plan: PlanDocument, found: _Lineage, symbols: dict[str, str]
) -> list[_Square]:
    """A square for every pair of a reduction with another step that are adjacent in the run
    or become adjacent after swaps the plan declares. Ranked: ``≠``, conditional ``=``, ``?``,
    then ``=``. Two per-cell steps make no square. Siblings make none either."""
    if plan.source != "config":
        return _document_squares(model, plan, symbols)
    graph = _Graph(plan)
    line = found.line
    out: list[_Square] = []
    for i, first in enumerate(line):
        for j in range(i + 1, len(line)):
            for a in first:
                for b in line[j]:
                    if a.pointwise and b.pointwise:
                        continue
                    between = line[i + 1 : j]
                    plan_swaps = _swaps(plan, graph, a, b, between)
                    if plan_swaps is None:
                        continue
                    moved, notes = plan_swaps
                    before = graph.dims(a.src) or list(found.start)
                    for group in moved:
                        before = _apply(before, group[0])
                    if set(a.removed) & set(b.removed) or not (_can(before, a) and _can(before, b)):
                        continue
                    out.append(_make_square(model, plan, symbols, a, b, before, not between, notes))
    return _ranked(out)


def _dims_in(graph: _Graph, op: _Op) -> list[str]:
    own = graph.dims(op.src)
    if own:
        return own
    made = graph.dims(op.out)
    return [*(d for d in made if d not in op.added), *op.removed]


def _document_squares(
    model: SemanticModel, plan: PlanDocument, symbols: dict[str, str]
) -> list[_Square]:
    """The squares of a plan read from a document: one for each pair the document states ``no``
    or ``when``, and one ``?`` for each pair of two reductions it does not state.

    The verdict is ``commutation``: the document's own. A pair it states ``yes`` draws no square.
    A check changes no value, so it makes none."""
    graph = _Graph(plan)
    ops: list[_Op] = []
    for step in plan.steps:
        if step.n is None or step.op == "check" or not step.outputs:
            continue
        gone, added = _removed_added(step)
        op = _Op(step, graph.main(step), step.outputs[0].name, gone, added)
        op.label = _operator_tex(model, step, gone, added, symbols)
        ops.append(op)
    out: list[_Square] = []
    for i, a in enumerate(ops):
        for b in ops[i + 1 :]:
            found = commutation(plan, a.step, b.step)
            both = bool(a.removed and b.removed) and not set(a.removed) & set(b.removed)
            if not (found.glyph == "≠" or found.conditional or (found.glyph == "?" and both)):
                continue
            before = _dims_in(graph, a)
            before += [d for d in _dims_in(graph, b) if d not in before]
            adjacent = b.step.n == (a.step.n or 0) + 1 and a.out in b.step.inputs
            out.append(_make_square(model, plan, symbols, a, b, before, adjacent, []))
    return _ranked(out)


def _ranked(squares: list[_Square]) -> list[_Square]:
    """``≠`` first, then conditional ``=``, ``?`` and ``=``. Inside a rank, the pairs of two
    reductions come before the pairs with a per-cell step, and a per-cell step comes back
    only after every other has had one square."""
    base = sorted(
        squares, key=lambda s: (_rank(s), 0 if not (s.a.pointwise or s.b.pointwise) else 1)
    )
    seen: dict[str, int] = {}
    again: dict[tuple[str, tuple[str, ...], str], int] = {}
    keyed: list[tuple[int, int, int, int, int, _Square]] = []
    for k, sq in enumerate(base):
        each = sq.a if sq.a.pointwise else sq.b if sq.b.pointwise else None
        n = seen.get(each.step.id, 0) if each else 0
        if each:
            seen[each.step.id] = n + 1
        repeat = 0  # a square whose condition or reason is already drawn above comes later
        if sq.result.conditional or sq.result.glyph == "≠":
            said = (sq.result.glyph, sq.result.conditions, sq.result.reason)
            repeat = again.get(said, 0)
            again[said] = repeat + 1
        keyed.append((_rank(sq), repeat, n, 0 if each is None else 1, k, sq))
    return [t[-1] for t in sorted(keyed, key=lambda t: t[:5])]


def choose_squares(
    squares: Sequence[_Square], limit: int = MAX_SQUARES
) -> tuple[list[_Square], list[_Square]]:
    """The squares drawn and the pairs left out.

    A conditional ``=`` is always drawn when there is one, so that the figure says the
    condition. Two conditions that differ are both drawn, before a second square with a
    condition already drawn. They take the places of the lowest ranked squares."""
    shown, listed = list(squares[:limit]), list(squares[limit:])
    novel: list[_Square] = []
    for sq in squares:
        if sq.result.conditional and all(
            sq.result.conditions != n.result.conditions for n in novel
        ):
            novel.append(sq)
    need = novel[:2]
    for pick in need:
        if pick in shown:
            continue
        victim = next((s for s in reversed(shown) if s not in need), None)
        if victim is None:
            break
        shown.remove(victim)
        listed.remove(pick)
        listed.insert(0, victim)
        shown.append(pick)
    order = {id(sq): i for i, sq in enumerate(squares)}
    shown.sort(key=lambda sq: order[id(sq)])
    listed.sort(key=lambda sq: order[id(sq)])
    return shown, listed


def _keep_unstated(
    squares: Sequence[_Square], shown: list[_Square], listed: list[_Square]
) -> tuple[list[_Square], list[_Square]]:
    """A figure of a document always draws one pair the document does not state, when there is
    one: it takes the place of the last square drawn."""
    if any(sq.result.glyph == "?" for sq in shown):
        return shown, listed
    pick = next((sq for sq in listed if sq.result.glyph == "?"), None)
    if pick is None or not shown:
        return shown, listed
    victim = shown[-1]
    order = {id(sq): i for i, sq in enumerate(squares)}
    shown = sorted([*shown[:-1], pick], key=lambda sq: order[id(sq)])
    listed = sorted(
        [*(sq for sq in listed if sq is not pick), victim], key=lambda sq: order[id(sq)]
    )
    return shown, listed


def _verdict_pieces(sq: _Square) -> list[Piece]:
    """The clause of a verdict, in words. Nothing for an unconditional ``=``."""
    small = SIZE["small"]
    found = sq.result
    if found.glyph == "=":
        if found.conditions:
            return _words(f"=, if {clause(found.conditions, sq.plan)}.", small)
        return []
    if found.why == "couples":
        return _words("An opaque step couples cells. The plan claims nothing about order.", small)
    text = _sentence(sq.declared or found.reason) if (sq.declared or found.reason) else ""
    text = text or "The orders can differ."
    return _words(("≠ " if found.glyph == "≠" else "") + text, small)


def _between_pieces(sq: _Square) -> list[Piece]:
    if not sq.between:
        return []
    numbers = " and ".join(dict.fromkeys(k.number for k, _, _ in sq.between))
    verb = "sit" if len({k.number for k, _, _ in sq.between}) > 1 else "sits"
    said = [f"Not adjacent in the run. {numbers} {verb} between them and can swap out."]
    by_condition: dict[tuple[str, ...], list[str]] = {}
    apart: list[str] = []
    for step, partner, found in sq.between:
        pair = f"{step.number} with {partner.number}"
        if found.why == INDEPENDENT:  # no data between the two: no verdict is printed
            apart.append(pair)
        else:
            by_condition.setdefault(found.conditions, []).append(pair)
    for conditions_, pairs in by_condition.items():
        text = (
            " and ".join(pairs)
            + ": "
            + ("=" if not conditions_ else f"=, if {clause(conditions_, sq.plan)}")
        )
        said.append(text + ".")
    if apart:
        said.append(" and ".join(apart) + ": " + _INDEPENDENT_TEXT + ".")
    return _words(" ".join(said), SIZE["small"])


def _reason_lines(
    sq: _Square, symbols: dict[str, str], width: float, gaps: frozenset[str] = frozenset()
) -> None:
    sq.why = flow(_verdict_pieces(sq), width)
    ink: list[Piece] = []
    for op in (sq.a, sq.b):
        ink.append(math_piece(op.label))
        ink.extend(_words(_props(op) + ".", SIZE["small"]))
        if op.step.id in gaps:
            ink.extend(_words("INCOMPLETE: the plan has a gap at this step.", SIZE["small"]))
    sq.reason = flow(ink, width)
    muted = [
        text_piece("The run takes", SIZE["small"]),
        math_piece(sq.a.label),
        text_piece(", then", SIZE["small"], glue=True),
        math_piece(sq.b.label),
        text_piece(".", SIZE["small"], glue=True),
        *_between_pieces(sq),
    ]
    sq.flowed = flow(muted, width)


# ------------------------------------------------------------------ the layout


def _glyph(found: Commutation) -> Line:
    if found.glyph == "?":
        return Line((text_piece("?", 16),))
    return Line((math_piece("=" if found.glyph == "=" else r"\neq", 16),))


def _tags(
    model: SemanticModel, plan: PlanDocument, ops: Sequence[_Op], start_array: str | None
) -> dict[frozenset[int], Line]:
    """The array symbol printed in the corner of each node of the flow path."""
    tags: dict[frozenset[int], Line] = {}

    def line(name: str | None) -> Line | None:
        tex, words = _array_name(model, plan, name)
        if tex:
            return Line((math_piece(tex, SIZE["small"]),))
        return Line((text_piece(words, SIZE["small"]),)) if words else None

    first = line(start_array)
    if first is not None:
        tags[frozenset()] = first
    for i, op in enumerate(ops):
        made = line(op.out) if op.siblings == 1 else None  # a slot of siblings makes two arrays
        if made is not None:
            tags[frozenset(range(i + 1))] = made
    return tags


def _badge_text(model: SemanticModel, plan: PlanDocument) -> str:
    """The mode badge says the mode of the plan, which an adapter flow may differ from."""
    if is_document(plan):
        return document_badge(plan)
    if plan.mode == model.mode:
        return mode_text(model)
    return "INSPECT" if plan.mode == "inspect" else "CONCEPT · no data attached"


def _head(
    scene: Scene, model: SemanticModel, plan: PlanDocument, theme: Theme, width: float, detail: str
) -> float:
    """Title, subtitle, mode badge and source. Return the y of the first content."""
    c = theme.colors
    g = scene.group(role="title")
    badge_text = _badge_text(model, plan)
    badge_w = text_width(badge_text, SIZE["small"], "sans", 700, 0.04) + 14
    hook = PRESET_HOOK.get()  # a journal preset prints title and subtitle in the legend
    if hook is not None:
        hook.title, hook.subtitle, hook.mode = model.title, model.subtitle or "", badge_text
        return gaps_below(scene, model, theme, x=MARGIN, y=16.0, width=width)
    narrow = width < 620
    title_w = width if narrow else width - badge_w - 24
    y = 40.0
    for line in wrap(model.title, title_w, SIZE["title"], "sans", 600):
        g.text(MARGIN, y, line, size=SIZE["title"], fill=c.ink, weight=600)
        y += SIZE["title"] * 1.25
    y -= SIZE["title"] * 1.25
    if model.subtitle and detail == "full":
        y += 20
        for line in wrap(model.subtitle, title_w, 13.0):
            g.text(MARGIN, y, line, size=13.0, fill=c.muted)
            y += 18
        y -= 18
    if narrow:
        y += 24
        badge(g, MARGIN, y, badge_text, fill=c.ink, ink=c.canvas)
    else:
        badge(g, MARGIN + width, 38, badge_text, fill=c.ink, ink=c.canvas, anchor="end")
    return gaps_below(scene, model, theme, x=MARGIN, y=y + 40, width=width)


def _footer(
    scene: Scene, model: SemanticModel, theme: Theme, y: float, width: float, detail: str
) -> float:
    """Rule, notice, caveats and (in full detail) notes. Return the y below them."""
    c = theme.colors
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
    lines = [f"Schematic. {_NOTICE} {source}", *spec.caveats]
    if detail == "full":
        lines.extend(spec.notes)
    hook = PRESET_HOOK.get()
    if hook is not None:  # the full notice goes to the legend. The figure keeps the short one
        hook.notice, lines = lines, hook.short(_NOTICE)
        if detail == "full" and spec.notes:
            lines.append(NOTES_SEE_LEGEND)
    cursor = y + 20
    for line in lines:
        cursor = note_paragraph(g, MARGIN, cursor, line, width, size=SIZE["small"], fill=c.muted)
    return cursor


def _panel_head(
    scene: Scene,
    theme: Theme,
    x: float,
    y: float,
    letter: str,
    heading: str,
    subs: Sequence[str],
    width: float,
) -> float:
    """Panel letter, heading and subtitle lines. Return the y below them."""
    c = theme.colors
    g = scene.group(role="panel-title")
    g.text(x, y + 13, letter, size=SIZE["heading"], fill=c.ink, weight=600)
    g.text(x + 20, y + 13, heading, size=SIZE["heading"], fill=c.ink, weight=600)
    cursor = y + 33
    for sub in subs:
        for line in wrap(sub, max(width - 20, 120.0), 13.0):
            g.text(x + 20, cursor, line, size=13.0, fill=c.muted)
            cursor += 18
    return cursor + 22


def _draw_node(g: Canvas, theme: Theme, node: _Node, x: float, y: float) -> None:
    c = theme.colors
    g.rect(
        x,
        y,
        node.w,
        node.h,
        fill=c.card,
        stroke=c.edge,
        sw=1.0 if node.on_flow else 0.75,
        rx=theme.radius.card,
    )
    if node.symbol:
        node.symbol.draw(g, x + 6, y + 14, fill=c.muted)
    base = (
        y + (29 if node.on_flow and node.symbol else 25) if len(node.lines) == 1 else y + 24
    )  # the set, above "not computed"
    for line in node.lines:
        line.draw(g, x + node.w / 2, base, fill=c.ink, anchor="middle")
        base += 20
    if not node.on_flow:
        g.text(
            x + node.w / 2,
            y + node.h - 6,
            "not computed",
            size=SIZE["small"],
            fill=c.muted,
            anchor="middle",
        )


LABEL_H = 22.0


def _hits(
    rect: tuple[float, float, float, float], boxes: Sequence[tuple[float, float, float, float]]
) -> int:
    x, y, w, h = rect
    return sum(
        1
        for bx, by, bw, bh in boxes
        if x < bx + bw + 2 and bx < x + w + 2 and y < by + bh + 1 and by < y + h + 1
    )


def _label_spot(
    k: int,
    segs: dict[int, tuple[float, float, float, float]],
    width: float,
    boxes: Sequence[tuple[float, float, float, float]],
) -> tuple[float, float]:
    """Where the label of edge ``k`` goes: beside its own edge, clear of every other mark.

    Candidates run along the edge and to both sides. The first with no collision wins,
    else the one with fewest. The label stays next to its own edge, so two edges that
    cross never swap labels.
    """
    x1, y1, x2, y2 = segs[k]
    dxdy = (x2 - x1) / max(y2 - y1, 1.0)
    gap = 5.0 + LABEL_H / 2 * abs(dxdy)
    others = [v for i, v in segs.items() if i != k]
    best: tuple[int, int, tuple[float, float]] | None = None
    order = 0
    for t in (
        0.5,
        0.35,
        0.65,
        0.25,
        0.75,
        0.15,
        0.85,
        0.45,
        0.55,
        0.3,
        0.7,
        0.2,
        0.8,
        0.1,
        0.9,
        0.05,
        0.95,
        0.4,
        0.6,
        0.0,
        1.0,
    ):
        px, py = x1 + (x2 - x1) * t, y1 + (y2 - y1) * t
        for side in (1 if x2 > x1 + 1 else -1, -1 if x2 > x1 + 1 else 1):
            x = px + gap if side > 0 else px - gap - width
            rect = (x, py - LABEL_H / 2, width, LABEL_H)
            wires = [
                (min(a, c) - 1, min(b, d), abs(c - a) + 2, abs(d - b))
                for a, b, c, d in (_sample(o, rect) for o in others)
                if a is not None
            ]
            score = _hits(rect, [*boxes, *wires])
            if x < MARGIN:  # a label never leaves the canvas on the left
                score += 100
            if score == 0:
                return x, rect[1]
            if best is None or (score, order) < best[:2]:
                best = (score, order, (x, rect[1]))
            order += 1
    assert best is not None
    return best[2]


def _sample(
    seg: tuple[float, float, float, float], rect: tuple[float, float, float, float]
) -> tuple[float | None, float, float, float]:
    """The part of ``seg`` inside the vertical band of ``rect``, as a segment, or ``None``."""
    x1, y1, x2, y2 = seg
    top, bottom = rect[1] - 2, rect[1] + rect[3] + 2
    lo, hi = max(top, y1), min(bottom, y2)
    if hi < lo or y2 == y1:
        return None, 0.0, 0.0, 0.0
    f = (x2 - x1) / (y2 - y1)
    return x1 + f * (lo - y1), lo, x1 + f * (hi - y1), hi


def _draw_lattice(
    scene: Scene,
    theme: Theme,
    lat: _Lattice,
    x0: float,
    y0: float,
    width: float,
    labels: Sequence[Sequence[str]],
) -> float:
    """Draw panel a. Return the y below the lattice."""
    c = theme.colors
    g = scene.group(role="lattice", title="Lattice of dimension sets")
    x0 += (width - lat.width) / 2
    outs: dict[frozenset[int], list[_Edge]] = {}
    ins: dict[frozenset[int], list[_Edge]] = {}
    for e in lat.edges:
        outs.setdefault(e.a, []).append(e)
        ins.setdefault(e.b, []).append(e)
    node = lat.by_key
    for lst in outs.values():
        lst.sort(key=lambda e: node[e.b].x)
    for lst in ins.values():
        lst.sort(key=lambda e: node[e.a].x)
    segs: dict[int, tuple[float, float, float, float]] = {}
    for k, e in enumerate(lat.edges):
        a, b = node[e.a], node[e.b]
        i, n = outs[e.a].index(e), len(outs[e.a])
        j, m = ins[e.b].index(e), len(ins[e.b])
        segs[k] = (
            x0 + a.x + a.w * (i + 1) / (n + 1),
            y0 + a.y + a.h,
            x0 + b.x + b.w * (j + 1) / (m + 1),
            y0 + b.y,
        )
    for k in sorted(segs, key=lambda k: lat.edges[k].on_flow):  # flow edges last, on top
        x1, y1, x2, y2 = segs[k]
        if lat.edges[k].on_flow:
            g.arrow(x1, y1, x2, y2, stroke=c.ink, sw=theme.strokes.op, head=6)
        else:
            g.arrow(x1, y1, x2, y2, stroke=c.edge, sw=1.0, head=6)
    obstacles = [(x0 + s.x, y0 + s.y, s.w, s.h) for s in lat.nodes]
    placed: list[tuple[float, float, float, float]] = []
    for k in sorted(segs, key=lambda k: not lat.edges[k].on_flow):  # the flow path first
        e = lat.edges[k]
        label = Line((math_piece(labels[e.op][e.alt], fill=c.ink if e.on_flow else c.muted),))
        spot = _label_spot(k, segs, label.width, [*obstacles, *placed])
        placed.append((spot[0], spot[1], label.width, LABEL_H))
        label.draw(g, spot[0], spot[1] + LABEL_H / 2 + 5, fill=c.ink, anchor="start")
    for s in lat.nodes:
        _draw_node(g, theme, s, x0 + s.x, y0 + s.y)
    return y0 + lat.height + 20


@dataclass
class _Chip:
    line: Line
    tag: str
    outside: bool  # a step before the tool, or one the plan does not declare
    dashed: bool = False
    step: Step | None = None  # the plan step it draws, when it draws one
    feeds: list[str] = field(default_factory=list)  # ids of the steps whose outputs it makes
    last: bool = False  # a gap that sits just before the first reduction


CHIP_H = 40.0
CHIP_GAP = 22.0


def _group_title(plan: PlanDocument, step: Step) -> str:
    return next((g.title for g in plan.groups if g.number == step.group), "").casefold()


#: What one call of a step of a document holds, as the tag of a chip.
_UNIT_WORDS = {"leaf": "per leaf", "block": "per block", "run": "whole run"}


def _gap_chip(gap_key: str | None) -> _Chip:
    """A dashed chip for a feature the adapter knows and does not model."""
    word = (gap_key or "step").split(".")[-1]
    line = Line((text_piece(f"{word} · not modelled", SIZE["label"]),))
    return _Chip(line, "see INCOMPLETE", True, dashed=True, last=True)


def _chips(
    model: SemanticModel, plan: PlanDocument, found: _Lineage, symbols: dict[str, str]
) -> list[_Chip]:
    """One chip per per-cell step before the first reduction, in run order.

    A step in the group "before the tool" is marked as outside the tool. A load that the
    plan says was made by steps before the tool adds a chip for each. The undeclared
    producer (the gap ``upstream``) is a dashed chip and is always the first. A feature the
    plan marks ``not-modelled`` is a dashed chip before the first reduction.
    """
    small = SIZE["small"]
    chips: list[_Chip] = []
    for step in found.pre:
        label = _operator_tex(model, step, (), (), symbols)
        line = Line((text_piece(step.number, SIZE["label"], weight=600), math_piece(label)))
        outside = "before the tool" in _group_title(plan, step)
        tag = "couples " + ", ".join(step.couples) if step.couples else "per cell"
        if is_document(plan) and not step.couples:  # the document says what a call holds
            tag = _UNIT_WORDS.get(step.unit or "", tag)
        chips.append(_Chip(line, "before the tool" if outside else tag, outside, step=step))
    done = {c.line.text for c in chips}
    for step in plan.steps:
        for made in step.produced_by:
            title = made.title if len(made.title) <= 34 else made.title[:33] + "…"
            # the number is the step the producer feeds: two producers of one step would read
            # as one, so they print their titles alone and the arrow says what they feed
            numbered = len(step.produced_by) == 1
            line = Line((text_piece(f"{step.number} {title}" if numbered else title, small),))
            if line.text not in done:
                tag = "before the tool" if made.source == "declared" else "source unknown"
                chips.append(_Chip(line, tag, True, feeds=[step.id]))
    graph = _Graph(plan)
    first_at = graph.index[found.ops[0].step.id] if found.ops else len(plan.steps)
    for gap in plan.gaps:
        if gap.kind != "not-modelled" or gap.step not in graph.index:
            continue
        at = graph.index[gap.step]
        mine = next((c for c in chips if c.step is not None and c.step.id == gap.step), None)
        if mine is not None or at <= first_at:
            chip = _gap_chip(gap.key)
            chips.insert(chips.index(mine) if mine else len(chips), chip)
    if any(g.kind == "upstream" for g in plan.gaps):
        line = Line((text_piece("steps before the tool", SIZE["label"]),))
        sources = [g.step for g in plan.gaps if g.kind == "upstream" and g.step]
        chips.insert(0, _Chip(line, "not declared", True, dashed=True, feeds=sources))
    return chips


def _chip_edges(plan: PlanDocument, chips: Sequence[_Chip]) -> list[tuple[int, int]]:
    """Data edges between chips: a chip whose step makes an array that another chip reads.

    A chip that stands for steps before the tool, with no step of its own, feeds the chips
    that read what the steps it names make. A gap chip has no edge."""
    made = {o.name: s.id for s in plan.steps for o in s.outputs}
    out: list[tuple[int, int]] = []
    for j, to in enumerate(chips):
        if to.step is None:
            continue
        for k, source in enumerate(chips):
            if k == j:
                continue
            if source.step is not None:
                hit = any(made.get(n) == source.step.id for n in to.step.inputs)
            else:
                hit = any(made.get(n) in source.feeds for n in to.step.inputs)
            if hit and (k, j) not in out:
                out.append((k, j))
    return out


def _chip_cells(
    chips: Sequence[_Chip], edges: Sequence[tuple[int, int]]
) -> list[tuple[int, float]]:
    """A column and a row for each chip: a chip sits one column after the last chip it reads.
    Its row is the mean of the rows it reads. A gap chip that has no edge sits last."""
    reads: dict[int, list[int]] = {i: [a for a, b in edges if b == i] for i in range(len(chips))}
    cols: dict[int, int] = {}

    def column(i: int, seen: frozenset[int] = frozenset()) -> int:
        if i not in cols:
            cols[i] = 1 + max(
                (column(a, seen | {i}) for a in reads[i] if a not in seen), default=-1
            )
        return cols[i]

    for i in range(len(chips)):
        column(i)
    for i, chip in enumerate(chips):
        if chip.last and not reads[i]:
            cols[i] = 1 + max((cols[k] for k in cols if not chips[k].last), default=-1)
    rows: dict[int, float] = {}
    taken: set[tuple[int, float]] = set()
    for i in sorted(range(len(chips)), key=lambda k: (cols[k], k)):
        known = [rows[a] for a in reads[i] if a in rows]
        row = sum(known) / len(known) if known else 0.0
        while any(c == cols[i] and abs(r - row) < 1.0 for c, r in taken):
            row += 1.0
        taken.add((cols[i], row))
        rows[i] = row
    return [(cols[i], rows[i]) for i in range(len(chips))]


def _strip_width(chips: Sequence[_Chip], plan: PlanDocument) -> float:
    """The width the strip of per-cell steps needs: its columns and the gaps between them."""
    if not chips:
        return 0.0
    small = SIZE["small"]
    cells = _chip_cells(chips, _chip_edges(plan, chips))
    widths = [0.0] * (1 + max(col for col, _ in cells))
    for chip, (col, _) in zip(chips, cells, strict=True):
        widths[col] = max(widths[col], max(chip.line.width, text_width(chip.tag, small)) + 16.0)
    return sum(widths) + CHIP_GAP * (len(widths) - 1) + 24.0


def _draw_strip(
    scene: Scene,
    theme: Theme,
    chips: Sequence[_Chip],
    x: float,
    y: float,
    width: float,
    plan: PlanDocument,
) -> float:
    """The strip of per-cell steps: boxes joined by the data edges of the plan, never by the
    order of the run. Two steps on separate inputs have no arrow between them. Return the y
    below it."""
    c = theme.colors
    small = SIZE["small"]
    opaque = any(chip.step is not None and chip.step.couples for chip in chips)
    kind = "Steps" if opaque else "Per-cell steps"
    if is_document(plan):  # the strip holds steps of every unit: the heading says so
        kind = "Steps before the first reduction"
    g = scene.group(role="prefix", title=f"{kind} in run order")
    g.text(x, y + 10, f"{kind}, in run order", size=small, fill=c.muted, weight=600)
    y += 18
    edges = _chip_edges(plan, chips)
    cells = _chip_cells(chips, edges)
    n_cols = 1 + max(col for col, _ in cells)
    widths = [0.0] * n_cols
    for chip, (col, _) in zip(chips, cells, strict=True):
        widths[col] = max(widths[col], max(chip.line.width, text_width(chip.tag, small)) + 16.0)
    starts = [0.0]
    for w in widths[:-1]:
        starts.append(starts[-1] + w + CHIP_GAP)
    pitch = CHIP_H + 12.0
    boxes: list[tuple[float, float, float]] = []
    for k, (chip, (col, row)) in enumerate(zip(chips, cells, strict=True)):
        cx, cy = x + starts[col], y + row * pitch
        w = max(chip.line.width, text_width(chip.tag, small)) + 16.0
        boxes.append((cx, cy, w))
        node = g.group(
            role="chip", data={"chip": str(k), "step": chip.step.id if chip.step else ""}
        )
        node.rect(
            cx, cy, w, CHIP_H, fill=c.card, stroke=c.ink if not chip.dashed else c.muted,
            sw=1.0, rx=theme.radius.card, dash="4 3" if chip.dashed else None,
        )  # fmt: skip
        chip.line.draw(node, cx + 8, cy + 17, fill=c.ink)
        node.text(cx + 8, cy + 32, chip.tag, size=small, fill=c.ink if chip.outside else c.muted)
    for a, b in edges:
        (ax, ay, aw), (bx, by, _) = boxes[a], boxes[b]
        x1, x2 = ax + aw, bx
        y1 = ay + CHIP_H / 2
        above = [k for k, j in edges if j == b and boxes[k][1] < by - 0.5]
        below = [k for k, j in edges if j == b and boxes[k][1] > by + 0.5]
        shift = 0.0
        if ay < by - 0.5:
            shift = -8.0 * (len(above) - above.index(a)) if len(above) > 0 else 0.0
        elif ay > by + 0.5:
            shift = 8.0 * (below.index(a) + 1)
        y2 = by + CHIP_H / 2 + shift
        edge = g.group(role="edge", data={"from": str(a), "to": str(b)})
        if abs(y1 - y2) < 0.5:
            edge.arrow(x1 + 2, y1, x2 - 2, y2, stroke=c.ink, sw=1.0, head=5)
            continue
        xm = x1 + (x2 - x1) / 2
        edge.line(x1 + 2, y1, xm, y1, stroke=c.ink, sw=1.0)
        edge.line(xm, y1, xm, y2, stroke=c.ink, sw=1.0)
        edge.arrow(xm, y2, x2 - 2, y2, stroke=c.ink, sw=1.0, head=5)
    return y + max(r for _, r in cells) * pitch + CHIP_H + 14.0


def _notes_a(found: _Lineage, plan: PlanDocument) -> str:
    """Steps the lattice leaves out, said in one sentence."""
    parts = []
    if found.later:
        names = ", ".join(f"{s.number} {s.title}" for s in found.later)
        parts.append(f"Per cell, after the last reduction: {names}.")
    if found.side:
        side = [_attached(s, plan) for s in found.side]
        if all(side):  # a fixed operand of a later step: a side branch
            parts.append("Not drawn: " + " ".join(side))
        else:
            names = ", ".join(f"{s.number} {s.title}" for s in found.side)
            parts.append(f"Reductions off this lineage, left out: {names}.")
    return " ".join(parts)


def _attached(step: Step, plan: PlanDocument) -> str:
    """``3.4 share of the weight basis, a side branch attached at 3.5 write the share…``.

    The step that takes an output of ``step`` as an operand, from the plan. Empty when none does,
    or when the plan is a document (its own words are written for it)."""
    if plan.source != "config":
        return ""
    names = {o.name for o in step.outputs}
    taker = next((s for s in plan.steps if names & set(s.operands)), None)
    if taker is None:
        return ""
    return f"{step.number} {step.title}, a side branch attached at {taker.number} {taker.title}."


def _path_count(lat: _Lattice, k: int) -> int:
    """How many orders of the ``k`` operations the lattice draws, from the empty set to the last."""
    count: dict[frozenset[int], int] = {frozenset(): 1}
    for node in sorted(lat.nodes, key=lambda n: len(n.key)):
        into = {e.a for e in lat.edges if e.b == node.key}
        if node.key:
            count[node.key] = sum(count.get(a, 0) for a in into)
    return count.get(frozenset(range(k)), 0)


def _verdict_line(
    scene: Scene,
    theme: Theme,
    lat: _Lattice,
    ops: Sequence[_Op],
    verdicts: Sequence[Commutation],
    symbols: dict[str, str],
    x: float,
    y: float,
    width: float,
) -> float:
    c = theme.colors
    g = scene.group(role="verdict")
    k = len(ops)
    if len(lat.nodes) == k + 1:
        text = "One order only." if k == 1 else "No two operations can swap."
        g.text(x, y + 12, text, size=SIZE["label"], fill=c.ink)
        return y + 28
    final = lat.by_key.get(frozenset(range(k)))
    if final is None:
        return y
    paths = _path_count(lat, k)
    head = "Both paths end in" if paths == 2 else f"All {paths} paths end in"
    pieces = [
        text_piece(head, SIZE["label"]),
        *[p for line in _set_lines(final.dims, symbols, width) for p in line.pieces],
        text_piece(". " + lattice_sentence(verdicts), SIZE["label"], glue=True),
    ]
    cursor = y + 12
    for line in flow(pieces, width):
        line.draw(g, x, cursor, fill=c.ink)
        cursor += 18
    return cursor + 8


def _rows_of(squares: Sequence[_Square], room: float, per_row: int = 2) -> list[list[_Square]]:
    rows: list[list[_Square]] = []
    for sq in squares:
        if (
            rows
            and len(rows[-1]) < per_row
            and sum(s.width for s in rows[-1]) + SQUARE_GAP + sq.width <= room + 0.5
        ):
            rows[-1].append(sq)
        else:
            rows.append([sq])
    return rows


def _draw_square(scene: Scene, theme: Theme, sq: _Square, x: float, y: float) -> float:
    c = theme.colors
    g = scene.group(role="square", title=f"{sq.a.step.number} and {sq.b.step.number}")
    cx_l = x + 8 + sq.left_pad + sq.corner_l / 2
    cx_r = x + sq.width - 8 - sq.right_pad - sq.corner_r / 2
    cy0 = y + 24
    cy1 = cy0 + SQUARE_H
    mid = (cy0 + cy1) / 2
    for key, cx, cy in (("tl", cx_l, cy0), ("tr", cx_r, cy0), ("bl", cx_l, cy1), ("br", cx_r, cy1)):
        sq.corners[key].draw(g, cx, cy + 5, fill=c.ink, anchor="middle")
    x_a, x_b = cx_l + sq.corner_l / 2 + 8, cx_r - sq.corner_r / 2 - 8
    for cy in (cy0, cy1):
        g.arrow(x_a, cy, x_b, cy, stroke=c.ink, sw=1.0, head=6)
        sq.top.draw(g, (x_a + x_b) / 2, cy - 12, fill=c.ink, anchor="middle")
    for cx, side in ((cx_l, "end"), (cx_r, "start")):
        g.arrow(cx, cy0 + 16, cx, cy1 - 18, stroke=c.ink, sw=1.0, head=6)
        sq.left.draw(g, cx - 8 if side == "end" else cx + 8, mid + 5, fill=c.ink, anchor=side)
    centre = (x_a + x_b) / 2
    lift = 10.0  # the verdict stands nearer the upper arrow, clear of the lower label
    _glyph(sq.result).draw(g, centre, mid - lift, fill=c.ink, anchor="middle")
    word = verdict_word(sq.result)
    g.text(centre, mid - lift + 8 + 12, word, size=SIZE["label"], fill=c.ink, anchor="middle")
    cursor = cy1 + 34
    for line in sq.why:
        line.draw(g, x, cursor, fill=c.ink)
        cursor += _pitch(line)
    cursor += 5.0 if sq.why else 0.0
    for line in sq.reason:
        line.draw(g, x, cursor, fill=c.ink)
        cursor += _pitch(line)
    for line in sq.flowed:
        line.draw(g, x, cursor, fill=c.muted)
        cursor += _pitch(line)
    return cursor


def _draw_squares(
    scene: Scene,
    theme: Theme,
    side: bool,
    shown: Sequence[_Square],
    listed: Sequence[_Square],
    x: float,
    y: float,
    width: float,
) -> float:
    c = theme.colors
    cursor = y
    for row in _rows_of(shown, width, 2 if side else 1):
        x_at = x
        bottom = cursor
        for sq in row:
            bottom = max(bottom, _draw_square(scene, theme, sq, x_at, cursor))
            x_at += sq.width + SQUARE_GAP
        cursor = bottom + SQUARE_GAP - 8
    if listed:
        g = scene.group(role="square-list")
        cursor = note_paragraph(
            g, x, cursor + 12, _left_out_text(listed), width, size=SIZE["small"], fill=c.ink
        )
    return cursor


def _left_out_text(listed: Sequence[_Square]) -> str:
    """How many pairs the figure does not draw, and what they say."""
    words = {
        "≠": "differ",
        "=": "agree",
        "c": "agree under a condition",
        "?": "not declared",
    }
    counts: dict[str, int] = {}
    for sq in listed:
        key = "c" if sq.result.conditional else sq.result.glyph
        counts[key] = counts.get(key, 0) + 1
    parts = [f"{n} {words[k]}" for k in ("≠", "c", "?", "=") if (n := counts.get(k))]
    n = len(listed)
    head = "1 more pair is not drawn" if n == 1 else f"{n} more pairs are not drawn"
    return f"{head}: {', '.join(parts)}."


def _key(
    scene: Scene,
    theme: Theme,
    model: SemanticModel,
    plan: PlanDocument,
    dims: Sequence[str],
    x: float,
    y: float,
    width: float,
) -> float:
    """The shared index key, for the dimensions drawn. Return the y below it."""
    used = set(dims)
    entries = [e for e in index_entries(model, plan) if e[0] in used]
    stated = stated_roles(model, plan)
    return index_key(
        scene.group(role="key"), entries, theme, x=x, y=y + 12, width=width, stated=stated
    )


# ------------------------------------------------------------------ plans read from a document
#
# A document plan draws no square and no lattice. A square needs four arrays and the lattice
# rebuilds orders the run never took, so both would state what the document does not state.
# Panel a is the path of the run, panel b the
# table of the pairs the document states.

PAIR_MARK_W = 24.0
PAIR_COL = 220.0
PAIR_COL_NARROW = 180.0
PAIR_STATE_MIN = 280.0
PAIR_GAP = 16.0
PAIR_LINE = 16.0
PAIR_SKIP = 8.0
PATH_W = 420.0
NO_PATH = "The document states no step that changes the key columns."
_RANK_KIND = {"no": 0, "when": 1, "yes": 2, "unknown": 3}


@dataclass
class _Pair:
    first: Step
    then: Step
    found: Commutation
    kind: str  # no, when, yes or unknown: the word the document states


@dataclass
class _Path:
    """The lineage panel a draws: nodes of key columns and the steps that join them."""

    nodes: list[_Node] = field(default_factory=list)
    parents: list[list[int]] = field(default_factory=list)
    depth: list[int] = field(default_factory=list)
    edges: list[tuple[int, int, Step]] = field(default_factory=list)
    steps: list[Step] = field(default_factory=list)  # the steps on the lineage, run order
    left_off: list[Step] = field(default_factory=list)  # reducing steps off the lineage


def _written(plan: PlanDocument) -> Step | None:
    """The last step that writes a file: the output the lineage ends at."""
    return next(
        (s for s in reversed(plan.steps) if s.op != "load" and any(o.file for o in s.outputs)),
        None,
    )


def _guard(step: Step) -> bool:
    return step.op == "check"


def _key_change(step: Step) -> bool:
    """True when the step changes the set of key columns, as the document states it."""
    out = {d.name for o in step.outputs[:1] for d in o.dims}
    if step.dims_in is not None and step.n is not None:  # a document states both sets
        return set(step.dims_in) != out
    return any(
        t.kind in ("contract-into", "reduce", "introduce")
        or (t.kind == "select" and t.dim not in out)
        for t in step.transform
    )


def _lineage(plan: PlanDocument) -> tuple[list[Step], list[Step]]:
    """The steps on the lineage of the written output, and the reducing steps left off it."""
    graph = _Graph(plan)
    final = _written(plan)
    if final is None:
        _, members = _members(plan)
    else:
        found = graph.ancestors(final)
        members = [s for s in plan.steps if s.id in found and s.op != "load"]
    members = [s for s in members if not _guard(s)]
    _, side = _slots(graph, members)
    skipped = {s.id for s in side}
    path = [s for s in members if s.id not in skipped]
    kept = {s.id for s in path}
    left = [
        s
        for s in plan.steps
        if s.n is not None and not _guard(s) and removed(s) and s.id not in kept
    ]
    return path, left


def _path(plan: PlanDocument, symbols: dict[str, str]) -> _Path:
    """Nodes: the first step of the lineage, then each step that changes the key columns.

    The set of a node is the document's ``dims_out``, in its order and never shortened. Two
    steps that read the same node and give the same set draw two edges into one node."""
    steps, left = _lineage(plan)
    out = _Path(steps=steps, left_off=left)
    made = {o.name: s for s in steps for o in s.outputs}
    where: dict[str, int] = {}
    everything = {o.name for s in plan.steps if s.op != "load" for o in s.outputs}
    graph = _Graph(plan)

    def producer(name: str, seen: frozenset[str] = frozenset()) -> Step | None:
        """The lineage step that makes ``name``. A side branch, the share step, is looked
        through: the path continues along the input it adds a column to."""
        if name in made:
            return made[name]
        side = graph.made_by.get(name)
        if side is None or side.id in seen or side.op == "load":
            return None
        main = graph.main(side)
        return producer(main, seen | {side.id}) if main else None

    for step in steps:
        found = [producer(n) for n in step.inputs if n not in step.operands]
        parents = [p for p in found if p is not None and p.id != step.id]
        known = list(dict.fromkeys(where[p.id] for p in parents if p.id in where))
        dims = tuple(d.name for d in step.outputs[0].dims) if step.outputs else ()
        if known and not (_key_change(step) or len(known) > 1):
            where[step.id] = known[0]  # no change: the step reads and leaves the same node
            continue
        if not dims:
            continue  # an empty key set is no node: the path starts at the first step with keys
        if not known and not parents and any(n in everything for n in step.inputs):
            continue  # it reads a step left off the lineage: no node of its own
        at = next(
            (i for i, n in enumerate(out.nodes) if n.dims == dims and out.parents[i] == known),
            None,
        )
        if at is None:
            at = len(out.nodes)
            out.nodes.append(_Node(frozenset({at}), dims, True))
            out.parents.append(known)
            out.depth.append(1 + max((out.depth[p] for p in known), default=-1))
        where[step.id] = at
        out.edges += [(p, at, step) for p in known]
    return out


def _not_drawn(plan: PlanDocument, path: _Path) -> str:
    """What panel a leaves out, and why each step has no node.

    A step that a later step of the path reads, and that leaves the key columns of the input it
    follows as they are, is on the path: it changes no key, so it has no node. A step that
    nothing on the path reads is a side output. The words come from who reads the step."""
    graph = _Graph(plan)
    off = {s.id for s in path.left_off}
    on_path = {s.id for s in path.steps}
    readers: dict[str, list[Step]] = {}
    for step in plan.steps:
        if step.id not in on_path:
            continue
        for name in step.inputs:
            maker = graph.made_by.get(name)
            if (
                maker is not None
                and maker.id in off
                and step not in readers.setdefault(maker.id, [])
            ):
                readers[maker.id].append(step)

    def keeps_keys(step: Step) -> bool:
        main = graph.main(step)
        out = {d.name for o in step.outputs[:1] for d in o.dims}
        return main is not None and set(graph.dims(main)) == out

    def named(steps: list[Step]) -> str:
        return ", ".join(f"{s.number} {s.title}" for s in steps)

    same = [s for s in path.left_off if readers.get(s.id) and keeps_keys(s)]
    side = [s for s in path.left_off if not readers.get(s.id)]
    rest = [s for s in path.left_off if s not in same and s not in side]
    parts = []
    if same:
        parts.append(f"On the path, no key changes: {named(same)}.")
    if side:
        parts.append(f"{'Side output' if len(side) == 1 else 'Side outputs'}: {named(side)}.")
    for step in rest:
        numbers = ", ".join(r.number for r in readers[step.id])
        parts.append(f"Not drawn: {step.number} {step.title}, a side branch read by {numbers}.")
    return " ".join(parts)


def _sets(path: _Path, symbols: dict[str, str], room: float) -> None:
    """Set each node's lines, width and height."""
    for node in path.nodes:
        node.lines = _set_lines(node.dims, symbols, max(room - 24.0, 80.0))
        node.w = max(max((ln.width for ln in node.lines), default=0.0) + 24.0, 64.0)
        node.h = NODE_H + 20.0 * (len(node.lines) - 1)


def _arrange_path(path: _Path, width: float) -> float:
    """Rows by depth, each row centred. Return the height of the panel's drawing."""
    rows: dict[int, list[int]] = {}
    for i, d in enumerate(path.depth):
        rows.setdefault(d, []).append(i)
    skips = {a for a, b, _ in path.edges if path.depth[b] - path.depth[a] > 1}
    for row in rows.values():  # a node with an edge that skips a row sits last, at the edge's side
        row.sort(key=lambda i: (i in skips, i))
    y = 0.0
    for d in sorted(rows):
        row = rows[d]
        total = sum(path.nodes[i].w for i in row) + NODE_GAP * (len(row) - 1)
        x = max((width - total) / 2, 0.0)
        for i in row:
            node = path.nodes[i]
            node.x, node.y = x, y
            x += node.w + NODE_GAP
        y += max(path.nodes[i].h for i in row) + ROW_PITCH - NODE_H
    return max(y - (ROW_PITCH - NODE_H), 0.0) if rows else 0.0


def _edge_label(model: SemanticModel, step: Step, symbols: dict[str, str], fill: str) -> Line:
    """The operator and the number of a step. An op with no operator prints its title."""
    own = _spec_symbol(model, step.id)
    number = text_piece(step.number, SIZE["small"], family="mono", fill=fill)
    if own and math_piece(own).formula is not None:
        return Line((math_piece(own, fill=fill), number))
    return Line((text_piece(step.title, SIZE["small"], fill=fill), number))


def _draw_path(
    scene: Scene,
    theme: Theme,
    model: SemanticModel,
    path: _Path,
    symbols: dict[str, str],
    x0: float,
    y0: float,
    width: float,
) -> float:
    """Draw the nodes and the edges of panel a. Return the y below them."""
    c = theme.colors
    g = scene.group(role="lattice", title="Path of the run")
    height = _arrange_path(path, width)
    # an edge that skips a row runs down the right side, clear of the nodes between its ends
    long = {k for k, (a, b, _) in enumerate(path.edges) if path.depth[b] - path.depth[a] > 1}
    outs: dict[int, list[int]] = {}
    ins: dict[int, list[int]] = {}
    for k, (a, b, _) in enumerate(path.edges):
        if k not in long:
            outs.setdefault(a, []).append(k)
            ins.setdefault(b, []).append(k)
    for lst in outs.values():
        lst.sort(key=lambda k: path.nodes[path.edges[k][1]].x)
    for lst in ins.values():
        lst.sort(key=lambda k: path.nodes[path.edges[k][0]].x)
    labels = {k: _edge_label(model, st, symbols, c.ink) for k, (_, _, st) in enumerate(path.edges)}
    right = x0 + max(n.x + n.w for n in path.nodes)
    right += max((lb.width for lb in labels.values()), default=0.0) + 30.0 if long else 0.0
    segs: dict[int, tuple[float, float, float, float]] = {}
    for k, (a, b, _) in enumerate(path.edges):
        pa, pb = path.nodes[a], path.nodes[b]
        if k in long:
            bus = right + 18.0 * sorted(long).index(k)
            segs[k] = (bus, y0 + pa.y + pa.h / 2, bus, y0 + pb.y - 12.0)
            continue
        i, n = outs[a].index(k), len(outs[a])
        j, m = ins[b].index(k), len(ins[b])
        segs[k] = (
            x0 + pa.x + pa.w * (i + 1) / (n + 1),
            y0 + pa.y + pa.h,
            x0 + pb.x + pb.w * (j + 1) / (m + 1),
            y0 + pb.y,
        )
    for k, (x1, y1, x2, y2) in segs.items():
        if k not in long:
            g.arrow(x1, y1, x2, y2, stroke=c.ink, sw=theme.strokes.op, head=6)
            continue
        a, b, _ = path.edges[k]
        pa, pb = path.nodes[a], path.nodes[b]
        stroke, sw = c.ink, theme.strokes.op
        g.line(x0 + pa.x + pa.w, y1, x1, y1, stroke=stroke, sw=sw)
        g.line(x1, y1, x1, y2, stroke=stroke, sw=sw)
        g.line(x1, y2, x0 + pb.x + pb.w / 2, y2, stroke=stroke, sw=sw)
        g.arrow(
            x0 + pb.x + pb.w / 2, y2, x0 + pb.x + pb.w / 2, y0 + pb.y, stroke=stroke, sw=sw, head=6
        )
    obstacles = [(x0 + n.x, y0 + n.y, n.w, n.h) for n in path.nodes]
    placed: list[tuple[float, float, float, float]] = []
    for k in range(len(path.edges)):
        label = labels[k]
        spot = _label_spot(k, segs, label.width, [*obstacles, *placed])
        placed.append((spot[0], spot[1], label.width, LABEL_H))
        label.draw(g, spot[0], spot[1] + LABEL_H / 2 + 5, fill=c.ink, anchor="start")
    for node in path.nodes:
        _draw_node(g, theme, node, x0 + node.x, y0 + node.y)
    return y0 + height + NODE_H + 20


@dataclass
class _Pairs:
    rows: list[_Pair] = field(default_factory=list)
    agree: int = 0  # stated pairs that agree with no condition and are not rows
    unstated: list[tuple[Step, Step]] = field(default_factory=list)  # reducing pairs


def _pairs(plan: PlanDocument, path: _Path) -> _Pairs:
    """The pairs of the lineage the document states, from ``commutation`` alone.

    A row is a pair of the document's order constraints. A pair of reducing steps with no
    constraint is not stated, and is counted below the rows. No pair of a document is ever
    drawn as agreeing."""
    out = _Pairs()
    steps = [s for s in path.steps if s.n is not None]
    for i, a in enumerate(steps):
        for b in steps[i + 1 :]:
            found = commutation(plan, a, b)
            both = bool(removed(a) and removed(b))
            if found.glyph == "≠":
                out.rows.append(_Pair(a, b, found, "no"))
            elif found.conditional:
                out.rows.append(_Pair(a, b, found, "when"))
            elif found.glyph == "=":
                if both:
                    out.rows.append(_Pair(a, b, found, "yes"))
                else:
                    out.agree += 1
            elif both:
                out.unstated.append((a, b))
    out.rows.sort(key=lambda r: (_RANK_KIND[r.kind], _number(r.then), _number(r.first)))
    return out


def _number(step: Step) -> tuple[int, ...]:
    return tuple(int(p) if p.isdigit() else 0 for p in step.number.split("."))


def _count_lines(pairs: _Pairs) -> list[str]:
    lines = []
    if pairs.agree:
        n = pairs.agree
        what = (
            "1 more stated pair on this path agrees"
            if n == 1
            else f"{n} more stated pairs on this path agree"
        )
        lines.append(f"{what} with no condition. okasa show lists every stated pair.")
    if pairs.unstated:
        n = len(pairs.unstated)
        named = [f"{a.number} and {b.number}" for a, b in pairs.unstated[:3]]
        text = ", ".join(named) + (f" and {n - 3} more" if n > 3 else "")
        head = (
            "1 pair of reducing steps is not stated"
            if n == 1
            else (f"{n} pairs of reducing steps are not stated")
        )
        lines.append(
            f"{head}: {text}. {'It reads' if n == 1 else 'They read'} ?: the plan is incomplete "
            f"there, and okasa does not draw {'it' if n == 1 else 'them'} as agreeing."
        )
    return lines


def _step_cell(model: SemanticModel, plan: PlanDocument, step: Step, width: float) -> list[Line]:
    """``2.6  Σ_r  apply weights``. An op with no operator prints its title alone."""
    small, body = SIZE["small"], SIZE["label"]
    pieces = [text_piece(step.number, small, family="mono")]
    own = _spec_symbol(model, step.id)
    if own and math_piece(own).formula is not None:
        pieces.append(math_piece(own))
    raw = any(g.kind == "unknown-op" and g.step == step.id for g in plan.gaps)
    pieces.append(text_piece(step.title, body, family="mono" if raw else "sans"))
    return flow(pieces, width)


def _statement(plan: PlanDocument, row: _Pair) -> str:
    if row.kind == "no":  # the document's own reason, as written
        return row.found.reason if row.found.why == "constraint" else "differ in general"
    if row.kind == "when":
        return f"agree if {clause(row.found.conditions, plan)}"
    if row.kind == "yes":
        return "agree"
    return row.found.reason if row.found.reason.startswith("condition") else "stated as not known"


def _draw_pairs(
    scene: Scene,
    theme: Theme,
    model: SemanticModel,
    plan: PlanDocument,
    pairs: _Pairs,
    x: float,
    y: float,
    width: float,
) -> float:
    """The table of panel b and the two count lines. Return the y below them."""
    c = theme.colors
    small, body = SIZE["small"], SIZE["label"]
    g = scene.group(role="pairs", title="Pairs the document states")
    col = (
        PAIR_COL
        if width >= PAIR_MARK_W + 3 * PAIR_GAP + 2 * PAIR_COL + PAIR_STATE_MIN
        else (PAIR_COL_NARROW)
    )
    x_first = x + PAIR_MARK_W + PAIR_GAP
    x_then = x_first + col + PAIR_GAP
    x_state = x_then + col + PAIR_GAP
    room = max(x + width - x_state, 120.0)
    heads = (("first", x_first), ("then", x_then), ("the document states", x_state))
    for word, at in heads:
        g.text(at, y + 10, word, size=small, fill=c.muted)
    g.line(x, y + 16, x + width, y + 16, stroke=c.hair, sw=0.75)
    cursor = y + 16 + PAIR_SKIP
    for row in pairs.rows:
        first = _step_cell(model, plan, row.first, col)
        then = _step_cell(model, plan, row.then, col)
        state = flow(_words(_statement(plan, row), body), room)
        height = max(len(first), len(then), len(state)) * PAIR_LINE
        top = cursor + 12
        _glyph(row.found).draw(g, x + PAIR_MARK_W / 2, top + 2, fill=c.ink, anchor="middle")
        for lines, at in ((first, x_first), (then, x_then), (state, x_state)):
            for k, line in enumerate(lines):
                line.draw(g, at, top + k * PAIR_LINE, fill=c.ink)
        cursor += height + PAIR_SKIP
    cursor += 4
    notes = scene.group(role="square-list")
    for text in _count_lines(pairs):
        cursor = note_paragraph(notes, x, cursor + 8, text, width, size=small, fill=c.ink)
    return cursor


@register("reductions")
class Reductions(Layout):
    """Order of reductions: a lattice of dimension sets and squares of commuting operations."""

    supports = {"flow"}
    draws_nodes = False  # a derived figure: dimension sets and squares

    def build(self, model: SemanticModel, *, detail: str, theme: Theme) -> Scene:
        scene = Scene(theme=theme, title=model.title)
        scene.meta["layout"] = "reductions"
        plan = plan_for(model)
        if is_document(plan):
            return self._document(scene, model, plan, detail, theme)
        found = _analyse(model, plan)
        start, ops, left_out = found.start, found.ops, found.left_out
        symbols = _symbols(plan)
        c = theme.colors
        natural = max(self.width or FULL_LIMIT, 700.0)
        if not ops:
            y = _head(scene, model, plan, theme, natural - 2 * MARGIN, detail)
            scene.text(
                MARGIN,
                y + 14,
                "No lineage of this flow contracts or reduces a dimension, "
                "so there is no pair of reductions to compare.",
                size=SIZE["label"],
                fill=c.ink,
            )
            end = _footer(scene, model, theme, y + 48, natural - 2 * MARGIN, detail)
            scene.width, scene.height = natural, end + 14
            scene.desc = f"Order of reductions of {model.title}: no pair of reductions to compare."
            return scene

        primary = [op for op in ops if op.alt_of is None]
        slots: list[list[str]] = []
        for op in ops:
            if op.alt_of is None:
                slots.append([op.label])
            else:
                slots[-1].append(op.label)
        tags = _tags(model, plan, primary, primary[0].src)
        squares = _squares(model, plan, found, symbols)
        shown, listed = choose_squares(squares, 6 if plan.source != "config" else MAX_SQUARES)
        if plan.source != "config":
            shown, listed = _keep_unstated(squares, shown, listed)
        chips = _chips(model, plan, found, symbols)
        total, side = self._widths(
            start, primary, plan, symbols, tags, shown, _strip_width(chips, plan)
        )
        inner = total - 2 * MARGIN
        y = _head(scene, model, plan, theme, inner, detail)
        w_a, w_b = side if side else (inner, inner)
        lat = _place(start, primary, plan, symbols, tags, w_a)
        gap_ids = frozenset(g.step for g in plan.gaps if g.step)
        for sq in squares:
            _reason_lines(sq, symbols, sq.width, gap_ids)

        subs = ["Each node is the set of dimensions of an array. Each edge applies one operation."]
        if left_out:
            subs.append(
                f"The last {len(primary)} of {len(primary) + left_out} operations are shown."
            )
        ya = _panel_head(scene, theme, MARGIN, y, "a", "Lattice of dimension sets", subs, w_a)
        if chips:
            ya = _draw_strip(scene, theme, chips, MARGIN + 20, ya - 6, w_a - 20, plan)
        end_a = _draw_lattice(scene, theme, lat, MARGIN, ya, w_a, slots)
        end_a = _verdict_line(
            scene,
            theme,
            lat,
            primary,
            [s.result for s in squares],
            symbols,
            MARGIN + 20,
            end_a,
            w_a - 20,
        )
        aside = _notes_a(found, plan)
        if aside:
            g = scene.group(role="square-list")
            end_a = note_paragraph(
                g, MARGIN + 20, end_a + 4, aside, w_a - 20, size=SIZE["small"], fill=c.muted
            )
        sub_b = ["The verdict follows the properties the vocabulary declares for each operation."]
        if plan.source != "config":
            sub_b = [
                "The verdict is the one the document states for the pair. "
                "A pair the document does not state reads ?."
            ]
        if side:
            xb, yb = MARGIN + w_a + PANEL_GAP, y
        else:
            xb, yb = MARGIN, end_a + 16
        yb2 = _panel_head(scene, theme, xb, yb, "b", "Does the square commute?", sub_b, w_b)
        if squares:
            end_b = _draw_squares(scene, theme, bool(side), shown, listed, xb, yb2, w_b)
        else:
            text = (
                "Fewer than two operations on this lineage, so there is no pair to compare."
                if len(ops) < 2 and not found.line
                else "No pair of steps can sit side by side with both orders defined, so no "
                "square applies."
            )
            g = scene.group(role="square-list")
            end_b = note_paragraph(
                g, xb + 20, yb2 + 12, text, w_b - 20, size=SIZE["label"], fill=c.ink
            )
        if side:
            scene.line(
                xb - PANEL_GAP / 2,
                y,
                xb - PANEL_GAP / 2,
                max(end_a, end_b) - 8,
                stroke=c.hair,
                sw=1,
            )
        y = max(end_a, end_b) + 4
        shown_dims = [d for node in lat.nodes for d in node.dims]
        y = _key(scene, theme, model, plan, shown_dims, MARGIN, y, inner)
        y = _footer(scene, model, theme, y + 12, inner, detail)
        scene.width, scene.height = total, y + 14
        scene.desc = (
            f"Order of reductions of {model.title}: {len(primary)} operations on one lineage, "
            f"{len(squares)} pairs compared."
        )
        return scene

    def _document(
        self, scene: Scene, model: SemanticModel, plan: PlanDocument, detail: str, theme: Theme
    ) -> Scene:
        """The figure of a plan read from a document: the path of the run and the pairs table."""
        c = theme.colors
        symbols = _symbols(plan)
        path = _path(plan, symbols)
        pairs = _pairs(plan, path)
        found = _analyse(model, plan)
        chips = _chips(model, plan, found, symbols) if found.ops else []
        has_path = bool(path.edges or chips)
        w_a = max(PATH_W, _strip_width(chips, plan) + 20.0)
        wide = any(
            path.depth[b] - path.depth[a] > 1 or not _spec_symbol(model, st.id)
            for a, b, st in path.edges
        )
        w_a = (
            max(w_a, 600.0) if wide else w_a
        )  # room for a long label and for an edge that skips a row
        w_b = PAIR_MARK_W + 3 * PAIR_GAP + 2 * PAIR_COL + PAIR_STATE_MIN
        natural = 2 * MARGIN + w_a + PANEL_GAP + w_b
        if self.width:
            total = float(self.width)
            side = total >= NARROW_LIMIT and natural <= total
        elif natural <= FULL_LIMIT:
            total, side = max(natural, NARROW_LIMIT), True
        else:
            total, side = max(700.0, 2 * MARGIN + max(w_a, w_b)), False
        inner = total - 2 * MARGIN
        if side:
            extra = (total - natural) / 2
            w_a, w_b = w_a + extra, w_b + extra
        else:
            w_a = w_b = inner
        y = _head(scene, model, plan, theme, inner, detail)
        if not has_path and not pairs.rows:
            g = scene.group(role="square-list")
            end = note_paragraph(g, MARGIN, y + 14, NO_PATH, inner, size=SIZE["label"], fill=c.ink)
            end = _footer(scene, model, theme, end + 20, inner, detail)
            scene.width, scene.height = total, end + 14
            scene.desc = f"Order of reductions of {model.title}: {NO_PATH}"
            return scene
        sub_a = "Each node is the set of key columns after a step that changes it, in run order."
        ya = _panel_head(scene, theme, MARGIN, y, "a", "Path of the run", [sub_a], w_a)
        if chips:
            ya = _draw_strip(scene, theme, chips, MARGIN + 20, ya - 6, w_a - 20, plan)
        end_a = ya
        if path.edges:
            _sets(path, symbols, w_a - 20)
            end_a = _draw_path(scene, theme, model, path, symbols, MARGIN + 20, ya, w_a - 20)
        elif not chips:
            g = scene.group(role="square-list")
            end_a = note_paragraph(
                g, MARGIN + 20, ya + 4, NO_PATH, w_a - 20, size=SIZE["label"], fill=c.ink
            )
        if path.left_off:
            g = scene.group(role="square-list")
            end_a = note_paragraph(
                g,
                MARGIN + 20,
                end_a + 4,
                _not_drawn(plan, path),
                w_a - 20,
                size=SIZE["small"],
                fill=c.muted,
            )
        sub_b = (
            "Each row is two steps whose order the document fixes, in the order the run "
            "takes them, with the document's reason. okasa adds no pair."
        )
        xb, yb = (MARGIN + w_a + PANEL_GAP, y) if side else (MARGIN, end_a + 16)
        yb2 = _panel_head(scene, theme, xb, yb, "b", "Pairs the document states", [sub_b], w_b)
        if pairs.rows or pairs.agree or pairs.unstated:
            end_b = _draw_pairs(scene, theme, model, plan, pairs, xb + 20, yb2 - 8, w_b - 20)
        else:
            g = scene.group(role="square-list")
            end_b = note_paragraph(
                g,
                xb + 20,
                yb2 + 4,
                "The document states no pair of steps on this lineage.",
                w_b - 20,
                size=SIZE["label"],
                fill=c.ink,
            )
        if side:
            scene.line(
                xb - PANEL_GAP / 2, y, xb - PANEL_GAP / 2, max(end_a, end_b) - 8,
                stroke=c.hair, sw=1,
            )  # fmt: skip
        y = max(end_a, end_b) + 4
        shown = {d for n in path.nodes for d in n.dims}
        for row in pairs.rows:
            for step in (row.first, row.then):
                shown |= {t.dim for t in step.transform} | {
                    t.into for t in step.transform if t.into
                }
        y = _key(scene, theme, model, plan, sorted(shown), MARGIN, y, inner)
        y = _footer(scene, model, theme, y + 12, inner, detail)
        scene.width, scene.height = total, y + 14
        scene.desc = (
            f"Order of reductions of {model.title}: the path of the run and "
            f"{len(pairs.rows)} pairs the document states."
        )
        return scene

    def _widths(
        self,
        start: Sequence[str],
        ops: Sequence[_Op],
        plan: PlanDocument,
        symbols: dict[str, str],
        tags: dict[frozenset[int], Line],
        squares: Sequence[_Square],
        strip: float = 0.0,
    ) -> tuple[float, tuple[float, float] | None]:
        """The canvas width, and the widths of panels a and b when they sit side by side."""
        lat = _place(start, ops, plan, symbols, tags, 1000.0)
        lat_w = max(lat.width, strip)
        rows = _rows_of(squares, 2 * SQUARE_W + SQUARE_GAP + 200.0)
        w_b = max([sum(s.width for s in r) + SQUARE_GAP * (len(r) - 1) for r in rows] + [300.0])
        natural = 2 * MARGIN + lat_w + PANEL_GAP + w_b
        if self.width:
            total = float(self.width)
            if total >= NARROW_LIMIT and natural <= total:
                extra = (total - natural) / 2
                return total, (lat_w + extra, w_b + extra)
            return total, None
        if natural <= FULL_LIMIT:
            total = max(natural, NARROW_LIMIT)
            extra = (total - natural) / 2
            return total, (lat_w + extra, w_b + extra)
        stacked = 2 * MARGIN + max([lat.width] + [s.width for s in squares])
        return max(700.0, stacked), None
