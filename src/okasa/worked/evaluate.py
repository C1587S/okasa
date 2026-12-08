"""Exact evaluator and invariant checks of a worked example.

All arithmetic is rational: values are parsed from their decimal text into
:class:`fractions.Fraction`, and no float is made. A declared result must equal
the computed one exactly. The operations are a closed list. Anything else is
left unchecked, and the figure prints ``?`` for it.

Quantile definitions
--------------------
``inverted_cdf``
    Sort the members ascending, ties by position. Drop members of weight 0, since a
    member that weighs nothing is not a value of the quantile. The result is the first
    value whose cumulative share of the weight is at least ``q``. Without weights every
    member weighs 1, so the result is the value at position ``ceil(n q) - 1``, and the
    minimum for ``q = 0``. Checked against the ``inverted_cdf`` method of
    ``numpy.quantile`` (NumPy documentation, "Methods": the inverse of the empirical
    distribution function) and against ``cil_regionalization.stats``, whose
    ``QUANTILE_METHODS`` names it and which gives a member of weight 0 no quantile.
``linear``
    Unweighted only. With ``n`` sorted values ``x`` and ``h = (n - 1) q`` the result is
    ``x[floor(h)] + (h - floor(h)) (x[floor(h) + 1] - x[floor(h)])``. This is the
    default method of ``numpy.quantile`` (``method="linear"``) and the ``linear`` method
    of ``cil_regionalization.stats``, which has no weighted form. A weighted ``linear``
    quantile is left unchecked here too.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from fractions import Fraction
from itertools import product
from math import ceil, floor

from okasa.spec.io import SpecError
from okasa.spec.worked import (
    Agree,
    Differ,
    Highlight,
    Nonnegative,
    SameTotal,
    SumsTo,
    WorkedResult,
    WorkedSpec,
    drawn_arrays,
)

__all__ = [
    "ELEMENTWISE",
    "METHODS",
    "OPERATIONS",
    "Checked",
    "CheckedInvariant",
    "Explanation",
    "Grid",
    "WorkedError",
    "check",
    "decimal_text",
    "inverted_cdf",
    "linear_quantile",
]

#: The operations the evaluator computes.
OPERATIONS = ("contract", "sum", "mean", "quantile", "min", "max", "multiply", "divide")
#: The elementwise operations. They take ``input`` and ``other`` and no ``over``.
ELEMENTWISE = ("multiply", "divide")
#: The quantile methods the evaluator computes.
METHODS = ("inverted_cdf", "linear")

Index = tuple[int, ...]
Ref = tuple[str, Index]


class WorkedError(SpecError):
    """A worked example is false: a declared value or an invariant does not hold."""


@dataclass(frozen=True)
class Grid:
    """Computed values of an array, exact, by cell index."""

    dims: tuple[str, ...]
    cells: dict[Index, Fraction]


@dataclass(frozen=True)
class Item:
    """One term of a reduction: a member, its value and weight, and where they came from."""

    pos: int
    x: Fraction
    w: Fraction
    x_ref: Ref
    w_ref: Ref | None


@dataclass(frozen=True)
class CheckedInvariant:
    """An invariant that held. ``text`` is generated from its kind and its note."""

    kind: str
    text: str
    arrays: tuple[str, ...]


@dataclass(frozen=True)
class Explanation:
    """The arithmetic of one result cell, from its values.

    ``math`` is notation for the formula line. ``sentence`` is plain words. A quantile
    has a sentence only.
    """

    math: str | None
    sentence: str


# ------------------------------------------------------------------ numbers


def decimal_text(value: Fraction) -> str:
    """Return a Fraction that is a finite decimal as plain decimal text.

    Raises
    ------
    ValueError
        When the value has no finite decimal form, such as 1/3.
    """
    n, d = value.numerator, value.denominator
    twos = fives = 0
    while d % 2 == 0:
        d //= 2
        twos += 1
    while d % 5 == 0:
        d //= 5
        fives += 1
    if d != 1:
        raise ValueError(f"{value} is not a finite decimal")
    scale = max(twos, fives)
    scaled = abs(value.numerator) * 10**scale // value.denominator
    digits = str(scaled).rjust(scale + 1, "0")
    text = digits[:-scale] + "." + digits[-scale:] if scale else digits
    return ("-" if n < 0 else "") + text


def _is_finite_decimal(value: Fraction) -> bool:
    d = value.denominator
    for p in (2, 5):
        while d % p == 0:
            d //= p
    return d == 1


def inverted_cdf(values: list[Fraction], q: Fraction, weights: list[Fraction] | None = None) -> int:
    """Return the position in ``values`` of the ``inverted_cdf`` quantile.

    The first value, ascending with ties by position, whose cumulative share of the
    weight is at least ``q``. Members of weight 0 are dropped. Weights default to 1.
    """
    w = weights if weights is not None else [Fraction(1)] * len(values)
    order = sorted((i for i in range(len(values)) if w[i] > 0), key=lambda i: (values[i], i))
    total = sum((w[i] for i in order), Fraction(0))
    if not order or total <= 0:
        raise WorkedError("a quantile needs at least one member of weight above 0")
    running = Fraction(0)
    for i in order:
        running += w[i]
        if running >= q * total:
            return i
    return order[-1]


def linear_quantile(values: list[Fraction], q: Fraction) -> tuple[Fraction, int, int, Fraction]:
    """Return the ``linear`` quantile, the two positions it reads and the fraction.

    ``h = (n - 1) q``. The result is ``x[lo] + (h - lo)(x[lo + 1] - x[lo])`` on the sorted
    values. The positions are those of ``values``, not of the sorted list.
    """
    order = sorted(range(len(values)), key=lambda i: (values[i], i))
    h = (len(values) - 1) * q
    lo = floor(h)
    hi = min(lo + 1, len(values) - 1)
    frac = h - lo
    a, b = values[order[lo]], values[order[hi]]
    return a + frac * (b - a), order[lo], order[hi], frac


# ------------------------------------------------------------------ the check


@dataclass
class Checked:
    """A worked example with its values computed and its invariants held.

    Attributes
    ----------
    spec
        The document.
    grids
        Exact values by array key. ``None`` for an array okasa cannot check.
    notes
        One line per operation that okasa cannot check, in order.
    invariants
        The invariants that were checked and held. An invariant on an unchecked array is
        left out, since nothing was checked.
    """

    spec: WorkedSpec
    grids: dict[str, Grid | None] = field(default_factory=dict)
    unchecked: dict[str, str] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    invariants: list[CheckedInvariant] = field(default_factory=list)

    # ---- labels and text

    def cell_name(self, key: str, index: Index) -> str:
        """``Y[a1, 2020]`` for a cell. ``Y`` for an array without dimensions."""
        dims = self.spec.arrays[key].dims
        labels = ", ".join(self.spec.labels(d)[i] for d, i in zip(dims, index, strict=True))
        return f"{key}[{labels}]" if labels else key

    def text(self, key: str, index: Index) -> str:
        """The digits the author wrote for a cell."""
        return str(self.spec.declared(key)[index])

    def results(self) -> list[str]:
        """Keys of the arrays that are results, were drawn and were checked, in order."""
        shown = drawn_arrays(self.spec)
        return [k for k in shown if self.spec.arrays[k].result is not None and self.grids.get(k)]

    # ---- cells of the grid of a result

    def _result(self, key: str) -> WorkedResult:
        res = self.spec.arrays[key].result
        assert res is not None
        return res

    def items(self, key: str, index: Index) -> list[Item]:
        """The terms of one cell of a result: the members it is reduced from."""
        spec, res = self.spec, self._result(key)
        if res.op in ELEMENTWISE:
            return [self._pair(key, index)]
        assert res.input is not None and res.over is not None
        src = spec.arrays[res.input]
        axis = src.dims.index(res.over)
        grid = self.grids[res.input]
        assert grid is not None
        wgrid = self.grids[res.weights] if res.weights else None
        out: list[Item] = []
        replaced = res.op == "contract" or isinstance(res.q, list)
        for pos in range(len(spec.labels(res.over))):
            if replaced:
                xi = (*index[:axis], pos, *index[axis + 1 :])
            else:
                xi = (*index[:axis], pos, *index[axis:])
            w = Fraction(1)
            w_ref: Ref | None = None
            if res.weights and wgrid is not None:
                wdims = spec.arrays[res.weights].dims
                wi: Index
                if res.op == "contract":
                    wi = (pos, index[axis]) if wdims[0] == res.over else (index[axis], pos)
                else:
                    wi = (pos,)
                w, w_ref = wgrid.cells[wi], (res.weights, wi)
            out.append(Item(pos, grid.cells[xi], w, (res.input, xi), w_ref))
        return out

    def _pair(self, key: str, index: Index) -> Item:
        """The two operands of one cell of ``multiply`` or ``divide``.

        The second operand is broadcast along the dimensions it lacks.
        """
        spec, res = self.spec, self._result(key)
        assert res.input is not None and res.other is not None
        dims = spec.arrays[key].dims
        a, b = self.grids[res.input], self.grids[res.other]
        assert a is not None and b is not None
        at = dict(zip(dims, index, strict=True))
        bi = tuple(at[d] for d in spec.arrays[res.other].dims)
        return Item(0, a.cells[index], b.cells[bi], (res.input, index), (res.other, bi))

    def _q_of(self, key: str, index: Index) -> Fraction:
        res = self._result(key)
        if isinstance(res.q, list):
            axis = self.spec.arrays[res.input or ""].dims.index(res.over or "")
            return Fraction(res.q[index[axis]])
        return Fraction(res.q)

    def reduce(self, key: str, index: Index) -> tuple[Fraction, list[Item], int | None]:
        """Compute one cell of a result. Return its value, the terms that feed it, a pick.

        The pick is the position of the member a quantile, a minimum or a maximum takes, or
        ``None``.
        """
        res = self._result(key)
        items = self.items(key, index)
        if res.op in ELEMENTWISE:
            (pair,) = items
            if res.op == "multiply":
                return pair.x * pair.w, items, None
            if pair.w == 0:
                raise WorkedError(f"{self.cell_name(key, index)}: division by zero")
            return pair.x / pair.w, items, None
        if res.op in ("contract", "sum"):
            used = [i for i in items if i.w != 0]
            value = sum((i.w * i.x for i in used), Fraction(0))
            return value, used, None
        if res.op == "mean":
            used = [i for i in items if i.w != 0]
            total = sum((i.w for i in used), Fraction(0))
            if total <= 0:
                raise WorkedError(f"{self.cell_name(key, index)}: the weights sum to 0 or less")
            value = sum((i.w * i.x for i in used), Fraction(0)) / total
            return value, used, None
        if res.op in ("min", "max"):
            if res.op == "min":
                first = min(items, key=lambda i: (i.x, i.pos))
            else:
                first = max(items, key=lambda i: (i.x, -i.pos))
            return first.x, [first], first.pos
        q = self._q_of(key, index)
        xs = [i.x for i in items]
        if res.method == "inverted_cdf":
            at = inverted_cdf(xs, q, [i.w for i in items])
            return xs[at], [items[at]], at
        value, lo, hi, frac = linear_quantile(xs, q)
        used = [items[lo]] + ([items[hi]] if frac != 0 and hi != lo else [])
        return value, used, lo

    # ---- feeds and the arithmetic line

    def feeds(self, key: str, index: Index) -> dict[str, set[Index]]:
        """Every cell a cell is made of, through the whole chain back to declared inputs.

        A weight of 0 does not feed. The cell itself is not in the result.
        """
        out: dict[str, set[Index]] = {}

        def walk(k: str, idx: Index) -> None:
            if self.spec.arrays[k].result is None or self.grids.get(k) is None:
                return
            _, used, _ = self.reduce(k, idx)
            for item in used:
                for ref in (item.x_ref, item.w_ref):
                    if ref is None:
                        continue
                    seen = out.setdefault(ref[0], set())
                    if ref[1] not in seen:
                        seen.add(ref[1])
                        walk(*ref)

        walk(key, index)
        return {k: v for k, v in out.items() if v}

    def explain(self, key: str, index: Index) -> Explanation | None:
        """Generate the arithmetic of a highlighted cell from the values, or ``None``.

        ``None`` for a declared input, which has no arithmetic, and for an unchecked array.
        """
        spec = self.spec
        array = spec.arrays[key]
        if array.result is None or self.grids.get(key) is None:
            return None
        res = array.result
        _, used, pick = self.reduce(key, index)
        if res.op in ELEMENTWISE:
            return self._explain_pair(key, index, used[0])
        weighted = res.weights is not None
        head_tex = _symbol_tex(key, spec)
        labels = [spec.labels(d)[i] for d, i in zip(array.dims, index, strict=True)]
        if labels:
            sub = ",".join(f"\\mathrm{{{lab}}}" for lab in labels)
            head_tex += f"_{{{sub}}}"
        head_plain = " ".join([spec.symbol(key), ",".join(labels)]).strip()
        declared = self.text(key, index)
        if res.op in ("contract", "sum", "mean"):
            terms = [self._term(i, weighted) for i in used] or [("0", "0")]
            tex = " + ".join(t for t, _ in terms)
            plain = " + ".join(p for _, p in terms)
            if res.op == "mean":
                if weighted:
                    wsum = " + ".join(_wrap(self.text(*i.w_ref)) for i in used if i.w_ref)
                    tex = f"({tex}) / ({wsum})"
                    plain = f"({plain}) / ({wsum})"
                else:
                    tex = f"({tex}) / {len(used)}"
                    plain = f"({plain}) / {len(used)}"
            return Explanation(
                f"{head_tex} = {tex} = {_wrap(declared)}", f"{head_plain} = {plain} = {declared}"
            )
        if res.op in ("min", "max"):
            xs = ", ".join(_wrap(self.text(*i.x_ref)) for i in self.items(key, index))
            return Explanation(
                f"{head_tex} = \\{res.op}({xs}) = {_wrap(declared)}",
                f"{head_plain} = {res.op}({xs}) = {declared}",
            )
        return Explanation(None, self._quantile_sentence(key, index, used, pick))

    def _explain_pair(self, key: str, index: Index, item: Item) -> Explanation:
        spec = self.spec
        labels = [spec.labels(d)[i] for d, i in zip(spec.arrays[key].dims, index, strict=True)]
        head_tex = _symbol_tex(key, spec)
        if labels:
            head_tex += "_{" + ",".join(f"\\mathrm{{{lab}}}" for lab in labels) + "}"
        head_plain = " ".join([spec.symbol(key), ",".join(labels)]).strip()
        a, b = self.text(*item.x_ref), self.text(*(item.w_ref or item.x_ref))
        multiply = self._result(key).op == "multiply"
        tex_mark, plain_mark = ("\\cdot", "·") if multiply else ("/", "/")
        declared = self.text(key, index)
        return Explanation(
            f"{head_tex} = {_wrap(a)} {tex_mark} {_wrap(b)} = {_wrap(declared)}",
            f"{head_plain} = {a} {plain_mark} {b} = {declared}",
        )

    def _term(self, item: Item, weighted: bool) -> tuple[str, str]:
        x = _wrap(self.text(*item.x_ref))
        if not weighted or item.w_ref is None:
            return x, x
        w = self.text(*item.w_ref)
        return f"{_wrap(w)} \\cdot {x}", f"{w}·{x}"

    def _quantile_sentence(self, key: str, index: Index, used: list[Item], pick: int | None) -> str:
        spec, res = self.spec, self._result(key)
        assert res.input is not None and res.over is not None and pick is not None
        q = self._q_of(key, index)
        items = self.items(key, index)
        weighted = res.weights is not None
        members = [i for i in items if i.w != 0]
        order = sorted(members, key=lambda i: (i.x, i.pos))
        sorted_text = ", ".join(self.text(*i.x_ref) for i in order)
        qword = "Q" if q == Fraction(1, 2) else f"Q{decimal_text(q)}"
        tail = f"{qword} {_over(spec, res)} of {spec.symbol(res.input)}"
        label = spec.labels(res.over)[pick]
        name = spec.dimensions[res.over].name
        n = len(members)
        if res.method == "inverted_cdf":
            middle = q == Fraction(1, 2) and n % 2 == 1 and not weighted
            why = (
                "the middle value"
                if middle
                else f"the first value that reaches {decimal_text(q)} of the weight"
            )
        else:
            h = (len(items) - 1) * q
            if h.denominator == 1:
                why = f"the value at position {int(h)} of 0 to {len(items) - 1}"
            else:
                why = f"between positions {floor(h)} and {ceil(h)} of 0 to {len(items) - 1}"
        return f"{tail} = {self.text(key, index)}: sorted {sorted_text}, {why}, {name} {label}."


def _wrap(text: str) -> str:
    return f"({text})" if text.startswith("-") else text


def _over(spec: WorkedSpec, res: WorkedResult) -> str:
    return f"over {res.over}"


def _symbol_tex(key: str, spec: WorkedSpec) -> str:
    symbol = spec.symbol(key)
    return symbol if len(symbol) == 1 else f"\\mathrm{{{symbol}}}"


# ------------------------------------------------------------------ evaluation


def _fraction(text: str) -> Fraction:
    return Fraction(text)


def _expected_dims(spec: WorkedSpec, key: str, res: WorkedResult) -> tuple[str, ...]:
    """The dimensions a result must declare."""
    if res.op in ELEMENTWISE:
        return tuple(spec.arrays[res.input or ""].dims)
    src = spec.arrays[res.input or ""].dims
    axis = src.index(res.over or "")
    if res.op == "contract":
        wdims = spec.arrays[res.weights or ""].dims
        (new,) = [d for d in wdims if d != res.over]
        return (*src[:axis], new, *src[axis + 1 :])
    if isinstance(res.q, list):
        declared = spec.arrays[key].dims
        extra = [d for d in declared if d not in src]
        if len(extra) != 1:
            raise WorkedError(
                f"array {key}: a list of q adds one dimension that the input does not have"
            )
        return (*src[:axis], extra[0], *src[axis + 1 :])
    return (*src[:axis], *src[axis + 1 :])


def _structure(spec: WorkedSpec, key: str, res: WorkedResult) -> None:
    """Refuse a result that is not well formed. The evaluator is not asked to guess."""
    where = f"array {key}: {res.op}"
    if res.op in ELEMENTWISE:
        _structure_elementwise(spec, key, res, where)
        return
    if res.other is not None:
        raise WorkedError(f"{where} takes no `other`")
    if res.input is None or res.over is None:
        raise WorkedError(f"{where} needs `input` and `over`")
    if res.over not in spec.arrays[res.input].dims:
        raise WorkedError(f"{where}: {res.input} has no dimension {res.over!r}")
    if res.op == "contract":
        if res.weights is None:
            raise WorkedError(f"{where} needs `weights`")
        wdims = spec.arrays[res.weights].dims
        if len(wdims) != 2 or res.over not in wdims:
            raise WorkedError(
                f"{where}: weights {res.weights} are over {res.over!r} and one new dimension"
            )
    elif res.weights is not None:
        wdims = spec.arrays[res.weights].dims
        if list(wdims) != [res.over]:
            raise WorkedError(
                f"{where}: weights {res.weights} are one-dimensional, over {res.over!r}"
            )
    if res.op == "quantile":
        if res.q is None:
            raise WorkedError(f"{where} needs `q`")
        for q in res.q if isinstance(res.q, list) else [res.q]:
            if not 0 <= Fraction(q) <= 1:
                raise WorkedError(f"{where}: q {q} is not between 0 and 1")
        if res.method is None:
            raise WorkedError(f"{where} needs a method: {' or '.join(METHODS)}")
    if res.op not in ("contract", "quantile") and res.method is not None:
        raise WorkedError(f"{where} takes no method")
    expected = _expected_dims(spec, key, res)
    declared = tuple(spec.arrays[key].dims)
    if declared != expected:
        raise WorkedError(
            f"array {key}: dimensions {list(declared)} but the result has {list(expected)}"
        )
    if isinstance(res.q, list):
        (new,) = [d for d in declared if d not in spec.arrays[res.input].dims]
        if len(spec.labels(new)) != len(res.q):
            raise WorkedError(
                f"array {key}: {len(res.q)} values of q for "
                f"{len(spec.labels(new))} labels of {new!r}"
            )


def _structure_elementwise(spec: WorkedSpec, key: str, res: WorkedResult, where: str) -> None:
    if res.input is None or res.other is None:
        raise WorkedError(f"{where} needs `input` and `other`")
    for name, value in (
        ("over", res.over),
        ("weights", res.weights),
        ("q", res.q),
        ("method", res.method),
    ):
        if value is not None:
            raise WorkedError(f"{where} takes no `{name}`")
    first, second = spec.arrays[res.input].dims, spec.arrays[res.other].dims
    missing = [d for d in second if d not in first]
    if missing:
        raise WorkedError(
            f"{where}: {res.other} has dimensions {missing} that {res.input} does not have. "
            "The second array may lack dimensions of the first, not add them"
        )
    declared = tuple(spec.arrays[key].dims)
    if declared != tuple(first):
        raise WorkedError(
            f"array {key}: dimensions {list(declared)} but the result has {list(first)}"
        )


def _unsupported(res: WorkedResult) -> str | None:
    """The reason okasa cannot check a result, or ``None``."""
    if res.op not in OPERATIONS:
        return f"okasa cannot check {res.op}. Its values are not shown."
    if res.op == "quantile":
        if res.method not in METHODS:
            return f"okasa cannot check quantile method {res.method}. Its values are not shown."
        if res.method == "linear" and res.weights is not None:
            return (
                "okasa cannot check quantile method linear with weights. Its values are not shown."
            )
    return None


def check(spec: WorkedSpec) -> Checked:
    """Compute every result of a worked example and check every invariant.

    Raises
    ------
    WorkedError
        When a declared result differs from the computed one (the message names the cell,
        the declared and the computed value), when a computed value is not a finite
        decimal, or when an invariant fails.
    """
    done = Checked(spec)
    for key, array in spec.arrays.items():
        if array.result is None:
            done.grids[key] = Grid(
                tuple(array.dims),
                {i: _fraction(t) for i, t in spec.declared(key).items()},
            )
    visiting: set[str] = set()

    def evaluate(key: str) -> None:
        if key in done.grids:
            return
        if key in visiting:
            raise WorkedError(f"array {key}: results depend on each other in a loop")
        visiting.add(key)
        res = spec.arrays[key].result
        assert res is not None
        for ref in (res.input, res.weights, res.other):
            if ref is not None:
                evaluate(ref)
        reason = _unsupported(res)
        blocked = [
            r
            for r in (res.input, res.weights, res.other)
            if r is not None and done.grids[r] is None
        ]
        if reason is None and blocked:
            reason = done.unchecked[blocked[0]]
        if reason is not None:
            done.grids[key] = None
            done.unchecked[key] = reason
            if reason not in done.notes:
                done.notes.append(reason)
            return
        _structure(spec, key, res)
        shape = spec.shape(key)
        cells: dict[Index, Fraction] = {}
        done.grids[key] = Grid(tuple(spec.arrays[key].dims), cells)
        problems: list[str] = []
        declared = spec.declared(key)
        for index in product(*(range(n) for n in shape)):
            value, _, _ = done.reduce(key, index)
            cells[index] = value
            name = done.cell_name(key, index)
            if not _is_finite_decimal(value):
                problems.append(f"{name}: the computed value {value} is not a finite decimal")
            elif _fraction(declared[index]) != value:
                problems.append(
                    f"{name}: declared {declared[index]}, computed {decimal_text(value)}"
                )
        failures.extend(problems[:6])
        visiting.discard(key)

    failures: list[str] = []
    for key in spec.arrays:
        evaluate(key)
    _invariants(done, failures)  # a wrong value and a failed invariant are both reported
    try:
        _note_words(done)
    except WorkedError as error:
        failures.append(str(error))
    if len(failures) == 1:
        raise WorkedError(failures[0])
    if failures:
        raise WorkedError(
            f"a worked example is not true ({len(failures)} problems):\n  " + "\n  ".join(failures)
        )
    return done


# ------------------------------------------------------------------ invariants


def _slices(spec: WorkedSpec, key: str, axes: list[int]) -> dict[Index, list[Index]]:
    """Group the cells of an array by their index on ``axes``."""
    groups: dict[Index, list[Index]] = {}
    for index in product(*(range(n) for n in spec.shape(key))):
        groups.setdefault(tuple(index[a] for a in axes), []).append(index)
    return groups


def _noun(spec: WorkedSpec, key: str, over: str) -> str:
    dims = spec.arrays[key].dims
    if len(dims) == 2:
        return "each row" if dims.index(over) == 1 else "each column"
    return "each slice" if len(dims) > 2 else "the values"


def _invariants(done: Checked, failures: list[str]) -> None:
    spec = done.spec
    for inv in spec.invariants:
        note = f" ({inv.note})" if inv.note else ""
        arrays = tuple(getattr(inv, "arrays", None) or (inv.array,))  # type: ignore[union-attr]
        if any(done.grids[a] is None for a in arrays):
            continue  # nothing was checked, so nothing is claimed
        try:
            if isinstance(inv, SumsTo):
                text = _check_sums_to(done, inv)
            elif isinstance(inv, Nonnegative):
                text = _check_nonnegative(done, inv)
            elif isinstance(inv, SameTotal):
                text = _check_same_total(done, inv)
            else:
                text = _check_pair(done, inv)
        except WorkedError as error:
            failures.append(str(error))
            continue
        done.invariants.append(CheckedInvariant(inv.kind, text + note, arrays))


def _sum_text(value: Fraction) -> str:
    try:
        return decimal_text(value)
    except ValueError:
        return str(value)


def _check_sums_to(done: Checked, inv: SumsTo) -> str:
    spec = done.spec
    grid = done.grids[inv.array]
    assert grid is not None
    dims = spec.arrays[inv.array].dims
    if inv.over not in dims:
        raise WorkedError(f"invariant sums_to: {inv.array} has no dimension {inv.over!r}")
    axis = dims.index(inv.over)
    keep = [a for a in range(len(dims)) if a != axis]
    target = Fraction(inv.value)
    noun = _noun(spec, inv.array, inv.over)
    subject = inv.array if noun == "the values" else f"{noun} of {inv.array}"
    text = f"{subject} sums to {inv.value} over {inv.over}"
    for at, cells in _slices(spec, inv.array, keep).items():
        total = sum((grid.cells[c] for c in cells), Fraction(0))
        if total != target:
            where = ", ".join(
                f"{dims[a]} = {spec.labels(dims[a])[i]}" for a, i in zip(keep, at, strict=True)
            )
            raise WorkedError(
                f"invariant sums_to failed: {text}. At {where or 'the array'} "
                f"the sum is {_sum_text(total)}"
            )
    return text


def _check_nonnegative(done: Checked, inv: Nonnegative) -> str:
    grid = done.grids[inv.array]
    assert grid is not None
    for index, value in grid.cells.items():
        if value < 0:
            raise WorkedError(
                f"invariant nonnegative failed: no value of {inv.array} is below 0. "
                f"{done.cell_name(inv.array, index)} is {_sum_text(value)}"
            )
    return f"no value of {inv.array} is below 0"


def _check_same_total(done: Checked, inv: SameTotal) -> str:
    spec = done.spec
    a, b = inv.arrays
    totals: list[tuple[str, Fraction, Fraction]] = []
    for key in (a, b):
        if not set(inv.keep) <= set(spec.arrays[key].dims):
            raise WorkedError(f"invariant same_total: {key} must have the dimensions {inv.keep}")
    ga, gb = done.grids[a], done.grids[b]
    assert ga is not None and gb is not None
    # the order of ``keep`` is the order of the labels in both arrays
    sa = {
        k: sum((ga.cells[c] for c in cells), Fraction(0))
        for k, cells in _regroup(spec, a, inv.keep).items()
    }
    sb = {
        k: sum((gb.cells[c] for c in cells), Fraction(0))
        for k, cells in _regroup(spec, b, inv.keep).items()
    }
    for at in sa:
        totals.append((", ".join(at), sa[at], sb.get(at, Fraction(-1))))
    noun = " and ".join(spec.dimensions[k].name for k in inv.keep)
    if not inv.keep:
        ((_, x, y),) = totals
        if x != y:
            raise WorkedError(
                f"invariant same_total failed: the whole arrays have different totals. "
                f"{a} has {_sum_text(x)} and {b} has {_sum_text(y)}"
            )
        return f"{a} and {b} have the same total, {_sum_text(x)} = {_sum_text(y)}"
    for label, x, y in totals:
        if x != y:
            raise WorkedError(
                f"invariant same_total failed: each {noun} keeps its total. "
                f"At {label} {a} has {_sum_text(x)} and {b} has {_sum_text(y)}"
            )
    values = {x for _, x, _ in totals}
    if len(values) == 1:
        v = _sum_text(next(iter(values)))
        if len(totals) > 1:  # one equation for each slice, not one for all
            each = " · ".join(f"{label}: {v} = {v}" for label, _, _ in totals)
            return f"each {noun} keeps its total, {each}"
        return f"each {noun} keeps its total, {v} = {v}"
    return f"{a} and {b} have the same total in every {noun}"


def _regroup(spec: WorkedSpec, key: str, keep: list[str]) -> dict[tuple[str, ...], list[Index]]:
    dims = spec.arrays[key].dims
    axes = [dims.index(k) for k in keep]
    out: dict[tuple[str, ...], list[Index]] = {}
    for index in product(*(range(n) for n in spec.shape(key))):
        label = tuple(spec.labels(dims[a])[index[a]] for a in axes)
        out.setdefault(label, []).append(index)
    return out


def _check_pair(done: Checked, inv: Agree | Differ) -> str:
    spec = done.spec
    a, b = inv.arrays
    ga, gb = done.grids[a], done.grids[b]
    assert ga is not None and gb is not None
    if spec.shape(a) != spec.shape(b):
        raise WorkedError(f"invariant {inv.kind}: {a} and {b} have different shapes")
    equal = all(ga.cells[i] == gb.cells[i] for i in ga.cells)
    scalar = len(ga.cells) == 1
    word = "orders" if _in_square(spec, a, b) else "results"
    if isinstance(inv, Agree):
        if not equal:
            raise WorkedError(
                f"invariant agree failed: {a} and {b} are not equal ({_pair(done, a, b)})"
            )
        what = "agree"
        mark = "="
    else:
        if equal:
            raise WorkedError(
                f"invariant differ failed: {a} and {b} are equal ({_pair(done, a, b)})"
            )
        what = "differ"
        mark = "≠"
    base = f"the two {word} {what}"
    return f"{base}, {_pair(done, a, b, mark)}" if scalar else base


def _pair(done: Checked, a: str, b: str, mark: str = "and") -> str:
    ia = next(iter(done.spec.declared(a)))
    ib = next(iter(done.spec.declared(b)))
    return f"{done.text(a, ia)} {mark} {done.text(b, ib)}"


def _in_square(spec: WorkedSpec, a: str, b: str) -> bool:
    from okasa.spec.worked import Squares

    arrange = spec.arrange
    if not isinstance(arrange, Squares):
        return False
    return any({sq.sum_first, sq.summary_first} == {a, b} for sq in arrange.squares)


def _note_words(done: Checked) -> None:
    """A note may hold no number except a declared label. Check it here, once."""
    spec = done.spec
    labels = {lab for dim in spec.dimensions.values() for lab in dim.labels}
    names = {*spec.dimensions, *spec.arrays, *(spec.symbol(k) for k in spec.arrays)}
    allowed = labels | names
    texts: list[tuple[str, str]] = []
    if spec.highlight is not None and spec.highlight.note:
        texts.append(("highlight note", spec.highlight.note))
    texts += [(f"note of invariant {i.kind}", i.note) for i in spec.invariants if i.note]
    for where, text in texts:
        for word in text.split():
            bare = word.strip(".,;:!?()\"'")
            if any(ch.isdigit() for ch in bare) and bare not in allowed:
                raise WorkedError(
                    f"{where}: {bare!r} is a number that is not a declared label. "
                    "Numbers come from the generated lines"
                )


def highlight_cell(spec: WorkedSpec, hl: Highlight) -> Index:
    """The index of the highlighted cell in the dimensions of its array."""
    dims = spec.arrays[hl.array].dims
    return tuple(spec.labels(d).index(hl.cell[d]) for d in dims)
