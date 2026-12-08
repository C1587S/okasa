"""The text view of a plan: a header, legends of dimensions and arrays, steps and a track.

Three levels: ``brief`` (header and steps), ``default`` (legends, steps, track) and
``math`` (the default view with the full formula under each step). The same plan
gives the concept view (no data, sizes ``?``) or the inspect view (real sizes).
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence

from okasa.provenance.model import Output, PlanDocument, Step, producer_text, ragged_text
from okasa.semantics.stepwords import OVERLAPPING, condition_words

__all__ = [
    "LEVELS",
    "compact_key",
    "human_bytes",
    "render_text",
    "step_change_labels",
    "step_condition_note",
    "step_extra_words",
]

LEVELS = ("brief", "default", "math")
_MANY = 8


def human_bytes(n: int | None) -> str:
    """Decimal units: ``117 MB``, ``1.1 MB``. ``?`` when unknown."""
    if n is None:
        return "?"
    value = float(n)
    for unit in ("B", "kB", "MB", "GB", "TB"):
        if value < 1000 or unit == "TB":
            if unit == "B":
                return f"{int(value)} B"
            return f"{value:.1f} {unit}" if value < 10 else f"{value:.0f} {unit}"
        value /= 1000
    return "?"


def compact_key(key: str | None) -> str:
    """``stats.quantiles`` as ``[stats].quantiles``. Call arguments stay as they are."""
    if not key:
        return ""
    if key.startswith("call:"):
        return key
    head, dot, last = key.rpartition(".")
    return f"[{head}].{last}" if dot else f"[{key}]"


def _split(text: str | None) -> tuple[str, str]:
    """The first sentence of a text, and the rest. Nothing is cut inside a sentence."""
    text = " ".join((text or "").split())
    head, sep, rest = text.partition(". ")
    # A colon opens a list. The values column holds it. A colon inside brackets is part of
    # the meaning and stays.
    return _before_colon(head).rstrip("."), (rest if sep else "").strip()


def _before_colon(text: str) -> str:
    """The text up to the first ``": "`` that is not inside brackets."""
    depth = 0
    for i, ch in enumerate(text):
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth = max(0, depth - 1)
        elif ch == ":" and depth == 0 and text[i + 1 : i + 2] == " ":
            return text[:i]
    return text


def _values(values: Sequence[str]) -> str:
    """All labels, or the first three and the last when there are many."""
    if len(values) <= _MANY:
        return ", ".join(values)
    return ", ".join([*values[:3], "…", values[-1]])


_FILE = re.compile(r"\.[A-Za-z0-9]{2,8}(\s|$|\+)")


def _array_meaning(meaning: str | None, symbol: str | None) -> tuple[str, str]:
    """A short meaning, and a note that holds the file names. The steps name the files."""
    text = " ".join((meaning or "").split())
    head, sep, _files = text.partition(" · ")
    if not sep and _FILE.search(text):
        return "output files", text
    if symbol:
        head = re.sub(rf"(?<!\w){re.escape(symbol)}(?!\w)", "", head)
    return " ".join(head.split()), ""


def _number(n: int | None) -> str:
    return "?" if n is None else f"{n:,}"


def _symbols(plan: PlanDocument) -> dict[str, str]:
    """One symbol per dimension. A missing or repeated symbol takes a free letter of the name."""
    out: dict[str, str] = {}
    used: set[str] = set()
    for d in plan.dims:
        if d.symbol and d.symbol not in used:
            out[d.name] = d.symbol
            used.add(d.symbol)
    for d in plan.dims:
        if d.name not in out:
            pool = f"{d.name.lower()}abcdefghijklmnopqrstuvwxyz"
            letter = next((c for c in pool if c.isalpha() and c not in used), d.name)
            out[d.name] = letter
            used.add(letter)
    return out


class _View:
    def __init__(self, plan: PlanDocument) -> None:
        self.plan = plan
        self.inspect = plan.mode == "inspect"
        #: A concept plan of a spec keeps the sizes the spec declares: they count as facts.
        self.declared = plan.mode == "concept" and any(d.size is not None for d in plan.dims)
        self.sized = self.inspect or self.declared
        self.symbols = _symbols(plan)

    def shape(self, output: Output | None) -> str:
        if output is None or output.dims_unknown:
            return "?"
        if not self.sized:
            return " ".join(self.symbols.get(d.name, d.name) for d in output.dims) or "scalar"
        if output.rows is not None:
            return f"{output.rows:,} rows"
        sizes = [
            f"{d.size_text if d.ragged_over else _number(d.size)} "
            f"{self.symbols.get(d.name, d.name)}"
            for d in output.dims
            if d.size != 1
        ]
        return " × ".join(sizes) or "1"

    def unknown_shape(self, step: Step) -> bool:
        """True when the spec lists no dimensions for an array that the step reads or makes."""
        made = {o.name: o for s in self.plan.steps for o in s.outputs}
        used = [made[i] for i in step.inputs if i in made]
        return any(o.dims_unknown for o in [*step.outputs, *used])

    def main_input(self, step: Step) -> Output | None:
        made = {o.name: o for s in self.plan.steps for o in s.outputs}
        found = [made[i] for i in step.inputs if i in made]
        return max(found, key=lambda o: len(o.dims), default=None)

    def change(self, step: Step) -> str:
        if step.op == "load":
            return ""
        if self.unknown_shape(step):
            return "?"
        gone = list(
            dict.fromkeys(
                self.symbols.get(t.dim, t.dim)
                for t in step.transform
                if t.kind in ("contract-into", "reduce")
            )
        )
        # a key of several columns: the contract-into names the first, an introduce with `into`
        # names the others. It reads r → (c, a)
        keys: dict[str, list[str]] = {}
        for t in step.transform:
            if t.kind == "contract-into":
                keys.setdefault(t.into or "", [])
        for t in step.transform:
            if t.kind == "introduce" and t.into in keys:
                keys[t.into or ""].append(t.dim)
        new = []
        for first, more in keys.items():
            letters = [self.symbols.get(d, d) for d in [first, *more]]
            new.append(letters[0] if len(letters) == 1 else f"({', '.join(letters)})")
        new += [
            self.symbols.get(t.dim, t.dim)
            for t in step.transform
            if t.kind == "introduce" and t.into not in keys
        ]
        picked = [
            self.symbols.get(t.dim, t.dim)
            for t in step.transform
            if t.kind == "select" and t.by != "data"
        ]
        parts = []
        if gone or new:
            overlap = any(t.overlap for t in step.transform if t.kind == "contract-into")
            parts.append(
                f"{' '.join(gone) or '∅'} → {' '.join(dict.fromkeys(new)) or '∅'}"
                + (f", {OVERLAPPING}" if overlap else "")
            )
        if picked:
            parts.append("select " + " ".join(picked))
        parts += self.data_words(step)
        return "  ".join(parts) or "="

    def data_words(self, step: Step) -> list[str]:
        """``⊂ m by G``, ``broadcast r m`` and ``couples r, c``: the changes a name cannot carry."""
        out = [
            f"⊂ {self.symbols.get(t.dim, t.dim)} by {self.array_symbol(t.decided_by)}"
            for t in step.transform
            if t.kind == "select" and t.by == "data"
        ]
        laid = [self.symbols.get(t.dim, t.dim) for t in step.transform if t.kind == "broadcast"]
        if laid:
            out.append("broadcast " + " ".join(laid))
        if step.couples:
            out.append("couples " + ", ".join(self.symbols.get(d, d) for d in step.couples))
        return out

    def overlap_words(self, step: Step) -> list[str]:
        """``t → w, overlapping`` for a contraction whose cells may fall into two targets."""
        return [
            f"{self.symbols.get(t.dim, t.dim)} → {self.symbols.get(t.into or '', t.into or '')}"
            f", {OVERLAPPING}"
            for t in step.transform
            if t.kind == "contract-into" and t.overlap
        ]

    def condition_note(self, step: Step) -> str:
        """``commutes with a sum only if <sentence>`` for a step that commutes under a condition."""
        if step.commutes != "when" or not step.conditions:
            return ""
        return condition_words(step.conditions)

    def array_symbol(self, name: str | None) -> str:
        found = next((a for a in self.plan.arrays if a.name == name), None)
        return (found.symbol if found and found.symbol else name) or "?"

    def row(self, step: Step) -> list[str]:
        out = step.outputs[0] if step.outputs else None
        shape = self.shape(out)
        if step.op != "load":
            before = self.shape(self.main_input(step))
            if step.dims_in is not None and not self.sized:
                before = " ".join(self.symbols.get(d, d) for d in step.dims_in) or "scalar"
            if before != shape:
                shape = f"{before} → {shape}"
        size = human_bytes(out.bytes) if out is not None else "?"
        if self.plan.document is not None:
            from okasa.provenance.doctext import size_cell

            size = size_cell(self.plan, step)
        key = compact_key(step.config_keys[0]) if step.config_keys else ""
        formula = step.formula
        if self.plan.document is not None and not formula and step.op != "load":
            formula = step.meaning or ""  # an op with no formula: okasa invents none
        return [
            step.number,
            step.op,
            formula,
            shape,
            self.change(step),
            size,
            ". ".join(t for t in (step.note or "", self.condition_note(step)) if t),
            key,
        ]


def step_extra_words(plan: PlanDocument) -> Callable[[Step], list[str]]:
    """The change words that a figure of steps adds to its own: overlap, select by data,
    broadcast and couples, for example ``t → w, overlapping`` and ``⊂ m by G``."""
    view = _View(plan)
    return lambda step: [*view.overlap_words(step), *view.data_words(step)]


def step_condition_note(plan: PlanDocument) -> Callable[[Step], str]:
    """``commutes with a sum only if <sentence>`` for each step that commutes under a condition."""
    return _View(plan).condition_note


def step_change_labels(plan: PlanDocument) -> Callable[[Step], str]:
    """The change string of the text view for each step: ``b g → q``, ``r → a``, ``=``."""
    return _View(plan).change


def _table(rows: Sequence[Sequence[str]], right: Sequence[int] = ()) -> list[str]:
    widths = [max(len(r[i]) for r in rows) for i in range(len(rows[0]))]
    lines = []
    for r in rows:
        cells = [
            (c.rjust(widths[i]) if i in right else c.ljust(widths[i])) for i, c in enumerate(r)
        ]
        lines.append("  " + "  ".join(cells).rstrip())
    return lines


def render_text(plan: PlanDocument, level: str = "default", width: int | None = None) -> str:
    """Return the text view of a plan. ``level`` is ``brief``, ``default`` or ``math``.

    ``width`` wraps the shape column so that each step line fits that many
    characters, where it can. ``None`` keeps one line per step (wide).
    """
    if level not in LEVELS:
        raise ValueError(f"unknown level {level!r}. Levels: {', '.join(LEVELS)}")
    view = _View(plan)
    lines = [_header(plan), ""]
    if plan.document is not None:
        from okasa.provenance.doctext import document_lines

        found = document_lines(plan)
        if found:
            lines += [*found, ""]
    if plan.gaps:
        from okasa.provenance.gaps import completeness, gap_lines

        lines += ["GAPS", f"  {completeness(plan)}"]
        lines += [f"  {line}" for line in gap_lines(plan)]
        lines.append("")
    if plan.document is not None:
        from okasa.provenance.coverage import text_lines

        found = text_lines(plan, width)
        if found:
            lines += [*found, ""]
    notes: list[str] = []
    unread = plan.document is not None and not plan.steps
    if level != "brief" and not unread:
        lines += [*_dims(plan, view, notes), "", *_arrays(plan, notes), ""]
        ops = _ops(plan, view)
        if ops:
            lines += [*ops, ""]
    lines += _steps(plan, view, level == "math", width)
    if plan.stated_coverage:
        from okasa.provenance.coverage import stated_lines

        lines += ["", *stated_lines(plan, width)]
    if plan.document is not None and plan.steps:
        from okasa.provenance.doctext import closing_line, size_cell

        closing = closing_line(plan, [size_cell(plan, st) for st in plan.steps])
        if closing:
            lines += ["", f"  {closing}"]
        from okasa.provenance.doctext import pair_lines

        pairs = pair_lines(plan, width)
        if pairs:
            lines += ["", *pairs]
    if level != "brief" and not unread:
        lines += ["", *_track(plan, view)]
    from okasa.provenance.runtext import annotation_lines, run_lines

    run = run_lines(plan, width)
    if plan.document is not None:
        from okasa.provenance.doctext import pass_lines

        passes = pass_lines(plan)
        if passes and run:
            run = [*run, *passes]
        elif passes:
            run = ["RUN   passes of the job", *passes]
    if run:
        lines += ["", *run]
    if level != "brief":
        free = annotation_lines(plan, width)
        if notes or free:
            lines += ["", "NOTES", *notes, *(["", *free] if notes and free else free)]
    lines += ["", *_footer(plan)]
    return "\n".join(lines).rstrip() + "\n"


def _header(plan: PlanDocument) -> str:
    if plan.document is not None:
        from okasa.provenance.doctext import header

        return header(plan)
    config = plan.config.path.rsplit("/", 1)[-1]
    parts = [
        f"{plan.tool.name} {plan.tool.version}",
        f"{config} ({plan.config.sha256[:8]})",
    ]
    if plan.call is not None:
        parts.append(f"call {plan.call.path.rsplit('/', 1)[-1]} ({plan.call.sha256[:8]})")
    parts += [plan.run_time[:10]] if plan.run_time else []
    parts.append(plan.mode)
    if plan.complete is not None:
        n = len(plan.gaps)
        parts.append("complete" if plan.complete else f"incomplete, {n} gap{'s' if n != 1 else ''}")
    return " · ".join(parts)


def _dims(plan: PlanDocument, view: _View, notes: list[str]) -> list[str]:
    if plan.document is not None:  # a document records no length: one line says so
        head = [["sym", "name", "meaning"]]
        for d in plan.dims:
            head.append([view.symbols[d.name], d.name, _split(d.meaning)[0]])
        return ["DIMS", *_table(head), "  Lengths: the document records none."]
    rows = [["sym", "name", "meaning", "size or values", "set by"]]
    for d in plan.dims:
        values = _values(d.values) if d.values else ""
        if d.ragged_over:
            what = ragged_text(d.ragged_over)
        elif view.sized and d.size is not None:
            what = f"{d.size:,}" + (f" ({values})" if values else "")
        else:
            what = values or "?"
        meaning, rest = _split(d.meaning)
        symbol = view.symbols[d.name]
        key = compact_key(d.key)
        if not key and (m := re.match(r"Set by (.+?)\.?$", rest)):
            key, rest = m.group(1), ""
        if rest:
            notes.append(f"  {symbol}  {d.name}: {rest if rest.endswith('.') else rest + '.'}")
        rows.append([symbol, d.name, meaning, what, key])
    return ["DIMS", *_table(rows)]


def _arrays(plan: PlanDocument, notes: list[str]) -> list[str]:
    rows = [["sym", "name", "meaning"]]
    for a in plan.arrays:
        if plan.document is not None and (a.meaning or "").startswith("result of "):
            continue  # a document lists inputs and written outputs, not every result
        meaning, files = _array_meaning(a.meaning, a.symbol)
        if files:
            notes.append(f"  {a.symbol or a.name}  {a.name}: {files}")
        rows.append([a.symbol or a.name, a.name, meaning])
    return ["ARRAYS", *_table(rows)]


_SUM = re.compile(r"Σ(\w+)")
_MEAN = re.compile(r"mean\[([^\]]+)\]")
_STAT = re.compile(r"(S\^\S+)\[(\w+);([^\]]+)\]")
_PRODUCT = re.compile(r"\S+ ([×·]) \S+")
_HEAD = re.compile(r"(\S+?)(\s?\|?\[[^\]]*\])?(?=[(\s]|$)")


def _ops(plan: PlanDocument, view: _View) -> list[str]:
    """One line per operator that the formulas use."""
    symbols = {a.name: a.symbol or a.name for a in plan.arrays}
    names = set(symbols.values()) | set(symbols)
    seen: dict[str, str] = {}
    for step in plan.steps:
        f = step.formula
        known = False
        extra = [symbols.get(i, i) for i in step.inputs[1:]]
        if step.op == "load" and "←" not in seen:
            seen["←"] = "read from the file"
        if " − " in f and "−" not in seen:
            seen["−"] = "difference"
        if m := _SUM.search(f):
            weights = f", weighted by {extra[-1]}" if extra else ""
            seen.setdefault(m.group(0), f"sum over {m.group(1)}{weights}")
            known = True
        if m := _MEAN.search(f):
            seen.setdefault(m.group(0), f"mean over {m.group(1)}")
            known = True
        if m := _STAT.search(f):
            across = " and ".join(x.strip() for x in m.group(3).split(","))
            weights = f", with model weights {extra[-1]}" if extra and "^" in m.group(1) else ""
            seen.setdefault(m.group(1), f"weighted quantiles across {across}{weights}")
            known = True
        if not known and step.op != "load" and " = " in f:
            rhs = f.split(" = ", 1)[1].split(" ∼ ", 1)[-1]
            head = _HEAD.match(rhs)
            token = head.group(0) if head else ""
            if product := _PRODUCT.fullmatch(rhs):
                token = product.group(1)  # the operator, not the array it reads
            if token and token not in names and "−" not in token:
                seen.setdefault(token, step.title.replace("_", " "))
    if not seen:
        return []
    return ["OPS", *_table([[k, v] for k, v in seen.items()])]


#: Narrowest shape column when wrapping, in characters.
_MIN_SHAPE = 16
#: Narrowest formula column when wrapping.
_MIN_FORMULA = 24
_FORMULA, _SHAPE, _SIZE = 2, 3, 5
_NOTE, _KEY = 6, 7
#: Longest line of a registry sentence in the formula column.
_SENTENCE = 60
_GAP = 2


def _wrap(text: str, limit: int) -> list[str]:
    """Split a shape so each piece fits: first after ``→``, then after ``×``.

    A size and its index letter (``24,378 r``) stay together. A concept shape
    (``r t b``) breaks between letters. The arrow ends a line with its input
    dims. The output dims follow on the next lines.
    """
    if len(text) <= limit:
        return [text]
    halves = text.split(" → ")
    lines: list[str] = []
    for k, half in enumerate(halves):
        arrow = " →" if k < len(halves) - 1 else ""
        sep = " × " if " × " in half else " "
        tokens = half.split(sep)
        pieces = [
            t + (sep.rstrip() if i < len(tokens) - 1 else arrow) for i, t in enumerate(tokens)
        ]
        rows: list[list[str]] = []
        for piece in pieces:
            if rows and len(" ".join([*rows[-1], piece])) <= limit:
                rows[-1].append(piece)
            else:
                rows.append([piece])
        # A last line of one input dim and an arrow would stand alone: take one dim along.
        if arrow and len(rows) > 1 and len(rows[-1]) == 1:
            rows[-1].insert(0, rows[-2].pop())
            if not rows[-2]:
                rows.pop(-2)
        lines += [" ".join(r) for r in rows]
    return lines


def _wrap_words(text: str, limit: int) -> list[str]:
    """Break text at spaces. A word longer than the limit breaks after ``.``, ``_`` or ``]``."""
    lines: list[str] = []
    current = ""
    for word in text.split(" "):
        parts = [word]
        while len(parts[-1]) > limit:
            tail = parts.pop()
            cut = max((i + 1 for i, ch in enumerate(tail[:limit]) if ch in "._]"), default=limit)
            parts += [tail[:cut], tail[cut:]]
        for part in parts:
            candidate = f"{current} {part}" if current else part
            if current and len(candidate) > limit:
                lines.append(current)
                current = part
            else:
                current = candidate
    if current:
        lines.append(current)
    return lines or [""]


def _steps(plan: PlanDocument, view: _View, math: bool, width: int | None = None) -> list[str]:
    rows = [view.row(s) for s in plan.steps]
    if not rows:
        return ["no steps"]
    document = plan.document is not None
    guards = [document and step.op == "check" and step.n is not None for step in plan.steps]
    ncol = len(rows[0])
    shown = [r for r, g in zip(rows, guards, strict=True) if not g] or rows
    widths = [max(len(r[i]) for r in shown) for i in range(ncol)]
    cells: list[list[list[str]]] = [[[c] for c in r] for r in rows]
    if document:  # a registry sentence in the formula column wraps
        for step, row, parts in zip(plan.steps, rows, cells, strict=True):
            if not step.formula and step.op != "load" and not guards[plan.steps.index(step)]:
                parts[_FORMULA] = _wrap_words(row[_FORMULA], _SENTENCE)
        widths[_FORMULA] = max(
            len(x) for c, g in zip(cells, guards, strict=True) if not g for x in c[_FORMULA]
        )
    planned = plan.source == "planned"
    tail_below = False
    if width is not None:
        fixed = [i for i in range(ncol) if i not in (_FORMULA, _SHAPE)]
        total = 2 + sum(widths) + _GAP * (ncol - 1)
        if total > width:
            # The note and the key move under the formula when they do not fit on the line.
            others = 2 + sum(widths[i] for i in fixed) + _GAP * (ncol - 1)
            avail = width - others - widths[_FORMULA]
            if avail < _MIN_SHAPE:
                tail_below = True
                gone = widths[_NOTE] + widths[_KEY] + 2 * _GAP
                avail += gone
                head_others = others - gone
                if width - head_others - widths[_FORMULA] < _MIN_SHAPE:
                    shape_w = _MIN_SHAPE
                    formula_w = max(_MIN_FORMULA, width - head_others - shape_w)
                    widths[_FORMULA] = min(widths[_FORMULA], formula_w)
                    for row, c in zip(rows, cells, strict=True):
                        c[_FORMULA] = _wrap_words(row[_FORMULA], widths[_FORMULA])
                    avail = width - head_others - widths[_FORMULA]
            limit = max(_MIN_SHAPE, avail)
            if widths[_SHAPE] > limit:
                for row, c in zip(rows, cells, strict=True):
                    c[_SHAPE] = _wrap(row[_SHAPE], limit)
            widths[_SHAPE] = max(len(line) for c in cells for line in c[_SHAPE])
            widths[_FORMULA] = max(len(line) for c in cells for line in c[_FORMULA])
    lines: list[str] = []
    titles = {g.number: g.title for g in plan.groups}
    current = None
    used = [
        i
        for i in range(ncol)
        if not (tail_below and i in (_NOTE, _KEY)) and not (planned and i == _SIZE)
    ]
    indent_tail = 2 + sum(widths[:_FORMULA]) + _GAP * _FORMULA
    for step, row, parts in zip(plan.steps, rows, cells, strict=True):
        if step.group != current:
            current = step.group
            if lines:
                lines.append("")
            lines.append(f"{step.group}.0 {titles.get(step.group, '')}".rstrip())
        if guards[plan.steps.index(step)]:
            name = re.sub(r"\.\d+$", "", step.id)
            head = f"{row[0].ljust(widths[0])}  {row[1].ljust(widths[1])}  {name}"
            lines.append(f"  {head}  {step.meaning or ''}".rstrip())
            continue
        depth = max(len(parts[i]) for i in used)
        for k in range(depth):
            out = []
            for i in used:
                text = parts[i][k] if k < len(parts[i]) else ""
                out.append(text.rjust(widths[i]) if i == _SIZE else text.ljust(widths[i]))
            lines.append("  " + (" " * _GAP).join(out).rstrip())
        lines += [" " * indent_tail + producer_text(p) for p in step.produced_by]
        if tail_below:
            tail = "  ".join(t for t in (row[_NOTE], row[_KEY]) if t)
            if tail:
                limit = max(20, (width or 80) - indent_tail)
                lines += [" " * indent_tail + t for t in _wrap_words(tail, limit)]
        if math and step.formula_tex:
            from okasa.provenance.tex import tex_text

            indent = " " * (2 + widths[0] + 2 + widths[1] + 2)
            lines += [indent + tex_text(line) for line in step.formula_tex]
    return lines


def _track(plan: PlanDocument, view: _View) -> list[str]:
    steps = plan.steps
    header = ["TRACK", "", *[s.number for s in steps]]
    rows = [header]
    for d in plan.dims:
        cells = []
        for step in steps:
            present = {od.name: od.size for o in step.outputs for od in o.dims}
            ragged = {od.name for o in step.outputs for od in o.dims if od.ragged_over}
            gone = next(
                (
                    t
                    for t in step.transform
                    if t.dim == d.name and t.kind in ("contract-into", "reduce")
                ),
                None,
            )
            if any(o.dims_unknown for o in step.outputs):
                cells.append("?")
            elif d.name in present:
                if d.name in ragged:
                    cells.append("ragged")
                else:
                    cells.append(_number(present[d.name]) if view.inspect else "●")
            elif gone is not None and gone.kind == "contract-into":
                cells.append("↘ " + view.symbols.get(gone.into or "", gone.into or "?"))
            elif gone is not None:
                cells.append("✕")
            else:
                cells.append("·")
        rows.append([view.symbols[d.name], d.name, *cells])
    lines = _table(rows, right=range(2, len(header)))
    return [lines[0].strip(), *lines[1:]]


def _footer(plan: PlanDocument) -> list[str]:
    if plan.document is not None:
        return [
            "Document: okasa read no data file and knows no length. "
            "● marks a dimension a step holds."
        ]
    if plan.mode == "concept" and any(d.size is not None for d in plan.dims):
        return [
            "Concept: no data file was read. "
            "Sizes come from the spec and are ? where it states none. "
            "Bytes are ? unless a data node declares a dtype. ● marks a dimension a step holds."
        ]
    if plan.mode == "concept":
        return ["Concept: no data file was read. Sizes are ?. ● marks a dimension a step holds."]
    short = [d.name for d in plan.dims if d.size == 1]
    left = f" Left out, length 1: {', '.join(short)}." if short else ""
    return [
        "Inspect: sizes from the config and from the files it names that could be read.",
        "Each size is followed by its dimension. Shapes leave out dimensions of length 1."
        + left
        + " Sizes in bytes are the product of the sizes and the item size.",
    ]
