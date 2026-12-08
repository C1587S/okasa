"""The grammar of the math style: notation strings from a resolved flow.

Pure functions. They read a :class:`~okasa.semantics.SemanticModel` and return
notation text in the subset of :func:`okasa.math.parse`, or plain words. Nothing
here draws. It builds index letters, the carried set, object and operator lines,
signatures, ``needs`` lines and caveats, provenance lines, equation numbers and
the rows of the definitions block.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import PurePosixPath

from okasa.math.errors import MathError
from okasa.math.parse import MathNode, operator_words, parse
from okasa.semantics.model import Dim, EdgeView, NodeView, SemanticModel
from okasa.spec.models import ConfigRef, DataNode, ExternalNode, FormulaCases, OpNode

__all__ = [
    "RELATIONS",
    "RESERVED",
    "Definition",
    "DefinitionRow",
    "Grammar",
    "Letter",
    "Need",
    "added_by_contraction",
    "analyse",
    "assign_letters",
    "carried_dims",
    "figure_order",
    "index_string",
    "input_slots",
    "is_notation",
    "label_warnings",
    "needs_lines",
    "object_tex",
    "operator_parts",
    "operator_tex",
    "output_dims",
    "prose_words",
    "provenance_lines",
    "script_tags",
    "signature_tex",
    "split_equation",
    "takes_quantile",
    "type_tex",
    "weights_input",
]

#: Letters that steps 3 and 4 never take: e, f, i, l, o (section 4).
RESERVED: frozenset[str] = frozenset("efilo")
#: Step 4: the fallback letters, in order.
FALLBACK = "jkmnuvs"
#: Step 2: strong conventions.
CONVENTIONS: dict[str, str] = {
    "lat": r"\varphi",
    "latitude": r"\varphi",
    "lon": r"\lambda",
    "longitude": r"\lambda",
}
#: An item with one of these is notation, else words (section 5 and 13).
RELATIONS: tuple[str, ...] = ("=", "<", ">", r"\le", r"\ge", r"\in", r"\ne", "≤", "≥", "≠", "∈")
#: More than this many letters before the ellipsis wrap the type (section 4).
WRAP_AFTER = 6
#: Operators of the standard set (section 5). Others are glossed.
STANDARD_HEADS: frozenset[int] = frozenset(
    {0x2211, 0x220F, 0x2229, 0x22C8, 0x2218, 0x2212, 0x2F, 0x223C, 0x2208, 0xD7, 0x222B}
)
STANDARD_WORDS: frozenset[str] = frozenset({"mean", "max", "min", "exp", "log", "fetch"})
#: Large operators: a script on them names a summed index, not a parameter slot.
LARGE_OPS: frozenset[int] = frozenset({0x2211, 0x220F, 0x222B})
#: Vocabulary ids whose removed indices the label does not name (section 5).
EXEMPT: frozenset[str] = frozenset({"fit", "intersect"})

_WORD_COMMANDS = re.compile(r"\\(?:mathrm|operatorname|mathbb|mathcal)\s*\{[^{}]*\}")
_COMMAND = re.compile(r"\\[A-Za-z]+")
_LETTERS = re.compile(r"[A-Za-z]{2,}")


# ---------------------------------------------------------------- small helpers


def is_notation(text: str) -> bool:
    """Return True when a ``needs`` item or a ``when`` text holds a relation."""
    stripped = _COMMAND.sub(lambda m: m.group() if m.group() in RELATIONS else " ", text)
    return any(rel in stripped for rel in RELATIONS)


def prose_words(source: str) -> list[str]:
    """Return the words of prose in a formula: runs of two or more plain letters.

    Command names and the arguments of ``\\mathrm``, ``\\operatorname``,
    ``\\mathbb`` and ``\\mathcal`` are not words. The math style refuses a
    formula with words (section 13): prose belongs in ``notes`` or ``caveats``.
    """
    text = _WORD_COMMANDS.sub(" ", operator_words(source))
    text = _COMMAND.sub(" ", text)
    return _LETTERS.findall(text)


def split_equation(source: str) -> tuple[str, str] | None:
    """Split a formula at its first top-level ``=``. ``None`` when there is none."""
    depth = 0
    i = 0
    while i < len(source):
        ch = source[i]
        if ch == "\\" and i + 1 < len(source):
            i += 2 if not source[i + 1].isalpha() else 1
            continue
        if ch in "{[(":
            depth += 1
        elif ch in "}])":
            depth -= 1
        elif ch == "=" and depth == 0:
            return source[:i].strip(), source[i + 1 :].strip()
        i += 1
    return None


def _walk(node: MathNode, in_script: bool = False) -> Iterable[tuple[MathNode, bool]]:
    yield node, in_script
    for child in node.children:
        yield from _walk(child, in_script)
    if node.base is not None:
        yield from _walk(node.base, in_script)
    for part in (node.sub, node.sup):
        if part is not None:
            yield from _walk(part, True)


def script_tags(source: str) -> set[str]:
    """Return the tags of the variables that stand in a script of a formula."""
    try:
        root = parse(source)
    except MathError:
        return set()
    return {n.tag for n, scripted in _walk(root) if scripted and n.kind == "glyph" and n.tag}


def _slot_tags(source: str) -> tuple[bool, set[str]]:
    """Whether a label has a parameter slot, and the tags in its slots.

    A slot is a script on anything but a large operator: ``Q_q``, ``S_q``,
    ``\\operatorname{mean}_{t\\in w}``, ``\\mathcal{A}_{a;n}``. A script on Σ
    names a summed index, not a parameter.
    """
    try:
        root = parse(source)
    except MathError:
        return False, set()
    found = False
    tags: set[str] = set()
    for node, _ in _walk(root):
        if node.kind != "scripts" or node.base is None:
            continue
        if node.base.kind == "glyph" and node.base.cp in LARGE_OPS:
            continue
        found = True
        for part in (node.sub, node.sup):
            if part is not None:
                tags |= {n.tag for n, _ in _walk(part) if n.kind == "glyph" and n.tag}
    return found, tags


def _base_letters(source: str) -> set[str]:
    """Tags of the variables of a symbol outside its subscripts: ``V`` of ``V_{r}``."""
    try:
        root = parse(source)
    except MathError:
        return set()
    out: set[str] = set()

    def visit(node: MathNode) -> None:
        if node.kind == "glyph" and node.tag:
            out.add(node.tag)
        for child in node.children:
            visit(child)
        if node.base is not None:
            visit(node.base)
        if node.sup is not None:
            visit(node.sup)

    visit(root)
    return out


def _bare_letters(source: str) -> set[str]:
    """Tags of the variables that stand bare in a symbol: ``t`` of ``t``, not of ``t_0``.

    A letter with a script, a prime or an accent names a value or a variant of
    that letter. It is not the letter itself.
    """
    try:
        root = parse(source)
    except MathError:
        return set()
    out: set[str] = set()

    def visit(node: MathNode) -> None:
        if node.kind == "glyph" and node.tag:
            out.add(node.tag)
        for child in node.children:
            visit(child)

    visit(root)
    return out


def _is_word(text: str) -> bool:
    return bool(re.fullmatch(r"[A-Za-z][A-Za-z0-9_,]*", text))


# ---------------------------------------------------------------- figure order


def figure_order(model: SemanticModel) -> list[NodeView]:
    """Nodes in figure order: the main path first, then the rest in flow order."""
    main = [model.node(n) for n in model.main_path if n in {v.id for v in model.nodes}]
    seen = {n.id for n in main}
    return [*main, *(n for n in model.nodes if n.id not in seen)]


def _op_inputs(model: SemanticModel, op: NodeView) -> list[EdgeView]:
    """Data edges into a node, main input first, then in spec order."""
    edges = [e for e in model.edges if e.target == op.id and e.kind == "data"]
    main = set(model.main_path)
    return sorted(edges, key=lambda e: (e.source not in main, e.port is not None))


def output_dims(model: SemanticModel, op: NodeView) -> tuple[Dim, ...] | None:
    """The output indices of an operation, in the order of the data node it writes.

    The indices are the operation's ``dims``. Their order is that of the
    ``dims`` of the data node it writes (section 4), so two members that write
    one node print one output string. An operation with ``transform.unknown``
    has no derived dimensions. Its output is what the data node declares.
    """
    written = next(
        (n.dims for n in model.successors(op.id) if n.is_data and n.dims is not None), None
    )
    if op.dims is None:
        return written
    if written is None:
        return op.dims
    order = {d.name: i for i, d in enumerate(written)}
    ranked = sorted(enumerate(op.dims), key=lambda p: (order.get(p[1].name, len(order)), p[0]))
    return tuple(d for _, d in ranked)


def _source_dims(model: SemanticModel, node: NodeView) -> tuple[Dim, ...] | None:
    """The indices an edge carries out of a node: an operation's output, else the node's."""
    return output_dims(model, node) if node.is_op else node.dims


def added_by_contraction(op: NodeView) -> list[str]:
    """Targets of a ``contract`` that no input carries: indices the contraction adds (section 5)."""
    ins = {d.name for d in op.input_dims or ()}
    return [c.name for c in op.changes if c.kind == "target" and c.name not in ins]


def _touched(model: SemanticModel, tracked: Iterable[str] = ()) -> set[str]:
    """Dimensions that a drawn operation contracts, reduces, introduces, selects or renames.

    A tracked dimension counts too: it leaves the carried set, so its letter shows (section 10).
    So do the dimensions of an operand that has only carried ones: as a whole
    input slot, a bare ``…`` would read as "and so on" (section 4).
    """
    out: set[str] = set(tracked)
    for node in model.nodes:
        if not node.is_op:
            continue
        out |= {c.name for c in node.changes if c.kind != "preserve"}
        out |= {c.into for c in node.changes if c.into}
        result = output_dims(model, node)
        ins = {d.name for d in node.input_dims or ()}
        outs = {d.name for d in result or ()}
        if node.input_dims is not None and result is not None:
            out |= ins ^ outs
    shown: set[str] = set()
    for node in model.nodes:  # a fully carried operand shows its letters
        if not node.is_op:
            continue
        for edge in _op_inputs(model, node):
            dims = _source_dims(model, model.node(edge.source))
            if dims and not any(d.name in out for d in dims):
                shown |= {d.name for d in dims}
    return out | shown


def carried_dims(model: SemanticModel, tracked: Iterable[str] = ()) -> tuple[str, ...]:
    """The carried set: dimensions that no drawn operation touches, in flow order.

    ``tracked`` names dimensions of an active track. They leave the set (section 10).
    """
    touched = _touched(model, tracked)
    return tuple(d.name for d in model.dims if d.name not in touched)


# ---------------------------------------------------------------- index letters


@dataclass(frozen=True)
class Letter:
    """The index letter of one dimension.

    Attributes
    ----------
    name
        The dimension.
    tex
        The letter in notation: ``r``, ``\\varphi``, ``r'`` or ``\\mathrm{rcp}``.
    tag
        The tag of its glyph in a typeset box, for underlines. Empty for names.
    step
        The rule of section 4 that gave it: 1 (spec), 2 (convention), 3 (name),
        4 (fallback list) or 5 (the name itself).
    role
        The role of the dimension.
    """

    name: str
    tex: str
    tag: str
    step: int
    role: str


def _variable_symbols(model: SemanticModel) -> list[str]:
    """Variable symbols of a flow: node symbols, variables, document symbols."""
    out: list[str] = []
    for node in model.nodes:
        spec = node.spec
        if isinstance(spec, (DataNode, ExternalNode)):
            if spec.symbol:
                out.append(spec.symbol)
            out += [var.symbol for var in spec.variables.values() if var.symbol]
    out += [item.symbol for item in model.spec.symbols]
    return out


def _variable_letters(model: SemanticModel) -> set[str]:
    """Letters that variable symbols use, bare or with a script or an accent.

    Steps 3 and 4 never derive one of these. ``t_0`` keeps ``t`` from a derived index.
    """
    out: set[str] = set()
    for symbol in _variable_symbols(model):
        out |= _base_letters(symbol)
    return out


def _bare_variable_letters(model: SemanticModel) -> set[str]:
    """Letters that a variable symbol uses bare. Only these clash with a declared index.

    A subscripted or decorated copy of an index letter, such as ``t_0`` for the
    pulse year, names a value of that index. That is standard and no clash.
    """
    out: set[str] = set()
    for symbol in _variable_symbols(model):
        out |= _bare_letters(symbol)
    return out


def _tag_of(tex: str) -> str:
    try:
        root = parse(tex)
    except MathError:
        return ""
    tags = [n.tag for n, _ in _walk(root) if n.kind == "glyph" and n.tag]
    return tags[0] if len(tags) == 1 else ""


def assign_letters(model: SemanticModel) -> tuple[dict[str, Letter], list[str]]:
    """Give one index letter to every dimension that an operation touches.

    Steps of section 4, in figure order, main path first. Returns the letters by
    dimension name and the warnings: one per clash, one per index letter that
    equals a variable symbol, then one note per letter that steps 2 to 5 gave.
    """
    letters, warnings, notes = _assign(model)
    return letters, warnings + notes


def _assign(
    model: SemanticModel, tracked: Iterable[str] = ()
) -> tuple[dict[str, Letter], list[str], list[str]]:
    """Letters, warnings and notes. A note says which rule gave a letter. It is information."""
    touched = _touched(model, tracked)
    names: list[str] = []
    for node in figure_order(model):
        for dim in [*(node.input_dims or ()), *(node.dims or ())]:
            if dim.name in touched and dim.name not in names:
                names.append(dim.name)
    names += [d.name for d in model.dims if d.name in touched and d.name not in names]
    variables = _variable_letters(model)
    bare = _bare_variable_letters(model)
    used: dict[str, str] = {}  # letter tex -> dimension
    out: dict[str, Letter] = {}
    warnings: list[str] = []
    notes: list[str] = []
    declared: dict[str, str] = {}
    for name in names:
        spec = model.spec.dimensions.get(name)
        symbol = (spec.symbol or "").strip() if spec is not None else ""
        if symbol:
            declared[name] = symbol
    claimed = set(declared.values())  # a derived letter never takes a declared one

    def free(tex: str, reserved: bool) -> bool:
        if tex in used or tex in claimed or tex in variables:
            return False
        return not (reserved and tex in RESERVED)

    def by_name(name: str) -> tuple[str, int]:
        if name.lower() in CONVENTIONS and free(CONVENTIONS[name.lower()], False):
            return CONVENTIONS[name.lower()], 2
        for ch in name.lower():
            if ch.isascii() and ch.isalpha() and free(ch, True):
                return ch, 3
        for ch in FALLBACK:
            if free(ch, True):
                return ch, 4
        return rf"\mathrm{{{name}}}", 5

    def put(name: str, tex: str, step: int) -> None:
        used[tex] = name
        out[name] = Letter(name, tex, "" if step == 5 else _tag_of(tex), step, model.dim(name).role)

    for name in [n for n in names if n in declared]:  # step 1 first, in figure order
        symbol = declared[name]
        if symbol not in used:
            put(name, symbol, 1)
            if (_tag_of(symbol) or symbol) in bare:
                warnings.append(f"index {symbol} of dimension {name!r} equals a variable symbol")
            continue
        other = used[symbol]
        if out[other].role == model.dim(name).role:
            tex, step = symbol + "'", 1
        else:
            tex, step = by_name(name)
        put(name, tex, step)
        warnings.append(
            f"dimensions {other!r} and {name!r} declare index {symbol}. {name!r} takes {tex}"
        )
    for name in [n for n in names if n not in declared]:
        tex, step = by_name(name)
        put(name, tex, step)
        notes.append(f"dimension {name!r} has no symbol: index {tex} by rule {step}")
    out = {n: out[n] for n in names}
    return out, warnings, notes


def index_string(
    dims: Sequence[Dim] | None, letters: Mapping[str, Letter], carried: Iterable[str]
) -> str:
    """Return the index string of a node: its letters in ``dims`` order, then ``…``.

    ``…`` stands for the carried dimensions the node has. Unknown dimensions
    give ``?``.
    """
    if dims is None:
        return "?"
    keep = set(carried)
    items = [letters[d.name].tex for d in dims if d.name in letters]
    if any(d.name in keep or d.name not in letters for d in dims):
        items.append(r"\ldots")
    if any(letters[d.name].step == 5 for d in dims if d.name in letters):
        return r"\,".join(items)
    return " ".join(items)


def type_tex(
    dims: Sequence[Dim] | None, letters: Mapping[str, Letter], carried: Iterable[str]
) -> list[str]:
    """Return the type ``\\in \\mathbb{R}^{…}`` of a data node, one item per line.

    More than six letters before ``…`` wrap after a ``×``. The second line is a
    superscript on an empty base, set 1 em in by the face.
    """
    if dims is None:
        return [r"\in \mathbb{R}^{?}"]
    keep = set(carried)
    items = [letters[d.name].tex for d in dims if d.name in letters]
    if any(d.name in keep or d.name not in letters for d in dims):
        items.append(r"\ldots")
    if not items:
        return [r"\in \mathbb{R}"]
    chunks = [items[i : i + WRAP_AFTER] for i in range(0, len(items), WRAP_AFTER)]
    if len(chunks) > 1 and chunks[-1] == [r"\ldots"]:
        chunks[-2].append(chunks.pop()[0])
    out: list[str] = []
    for k, chunk in enumerate(chunks):
        tail = r"\times" if k < len(chunks) - 1 else ""
        body = r"\times ".join(chunk) + tail
        out.append((r"\in \mathbb{R}^{" if k == 0 else "{}^{") + body + "}")
    return out


def object_tex(node: NodeView) -> str | None:
    """Return the symbol of a data or external node, or ``None`` when it has none."""
    spec = node.spec
    if isinstance(spec, (DataNode, ExternalNode)) and spec.symbol:
        return spec.symbol
    if isinstance(spec, ExternalNode) and _is_word(node.short) and len(node.short) <= 24:
        return rf"\operatorname{{{node.short}}}"
    return None


# ---------------------------------------------------------------- operators


def operator_tex(node: NodeView, letters: Mapping[str, Letter]) -> str | None:
    """Return the operator label of an operation: its ``symbol``, else a template.

    Templates of section 5 from ``transform``: a contraction ``\\sum_r``, a
    quantile ``Q_{q;\\,b}``, a reduction ``\\sum_{b,g}``, a rename ``r \\mapsto
    r'``. ``None`` when no template applies. The face then prints the short label.
    """
    spec = node.spec
    if not isinstance(spec, OpNode):
        return None
    if spec.symbol:
        return spec.symbol
    t = spec.transform

    def lt(names: Iterable[str]) -> str:
        return ",".join(letters[n].tex for n in names if n in letters)

    if t.contract:
        return rf"\sum_{{{lt(t.contract)}}}"
    if t.quantiles is not None and t.reduce:
        q = letters.get("quantile")
        head = f"{q.tex};\\," if q else ""
        return rf"Q_{{{head}{lt(t.reduce)}}}"
    if t.reduce:
        return rf"\sum_{{{lt(t.reduce)}}}"
    if t.rename:
        old, new = next(iter(t.rename.items()))
        if old in letters and new in letters:
            return rf"{letters[old].tex} \mapsto {letters[new].tex}"
    return None


def operator_parts(source: str) -> list[str]:
    """Split an operator label at its top-level compositions ``\\circ``."""
    parts: list[str] = []
    depth = 0
    start = 0
    i = 0
    while i < len(source):
        ch = source[i]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
        elif depth == 0 and source.startswith(r"\circ", i):
            parts.append(source[start:i].strip())
            start = i + len(r"\circ")
            i = start
            continue
        elif depth == 0 and ch == "∘":
            parts.append(source[start:i].strip())
            start = i + 1
        i += 1
    parts.append(source[start:].strip())
    return [p for p in parts if p]


def glossed(source: str, variables: set[str]) -> bool:
    """Whether an operator part is outside the standard set and needs a gloss.

    Script capitals, single-letter operators that are not variables (``Q``,
    ``S``), 𝔼 and operator names outside ``mean max min exp log fetch``.
    """
    try:
        root = parse(source)
    except MathError:
        return False
    head = root.children[0] if root.children else None
    while head is not None and head.kind == "scripts" and head.base is not None:
        head = head.base
    if head is None:
        return False
    if head.kind == "glyph":
        if head.cp in STANDARD_HEADS:
            return False
        if head.tag:
            return head.tag not in variables and head.tag.isupper()
        return 0x1D49C <= head.cp <= 0x1D4B5 or head.cp in (0x212C, 0x2130, 0x2131, 0x210B,
                                                           0x2110, 0x2112, 0x2133, 0x211B,
                                                           0x1D53C)  # fmt: skip
    if head.kind == "row" and head.children:
        word = "".join(chr(c.cp) for c in head.children if c.kind == "glyph")
        return word not in STANDARD_WORDS
    return False


def label_warnings(
    model: SemanticModel, op: NodeView, label: str | None, letters: Mapping[str, Letter]
) -> list[str]:
    """Check the removed and added indices of an operation against its label.

    Section 5: a removed index is named in a script of the label, except for
    ``fit`` and ``intersect``. An added index is declared by the spec, and named
    in a parameter slot when the label has one.
    """
    result = output_dims(model, op)
    if not isinstance(op.spec, OpNode) or result is None:
        return []
    ins: list[str] = []
    for edge in _op_inputs(model, op):
        for d in model.node(edge.source).dims or ():
            if d.name not in ins:
                ins.append(d.name)
    outs = [d.name for d in result]
    removed = [n for n in ins if n not in outs and n in letters]
    added = [n for n in outs if n not in ins and n in letters]
    out: list[str] = []
    tags = script_tags(label) if label else set()
    vocab = op.spec.concept or ""
    if vocab not in EXEMPT and not (label and (r"\cap" in label or "∩" in label)):
        for name in removed:
            letter = letters[name]
            if not letter.tag or letter.tag not in tags:
                out.append(f"operation {op.id} removes {letter.tex} but its label does not name it")
    t = op.spec.transform
    declared = set(t.introduce) | set(t.contract.values()) | set(t.rename.values())
    if isinstance(t.quantiles, list):
        declared.add("quantile")
    slot, slot_tags = _slot_tags(label) if label else (False, set())
    for name in added:
        letter = letters[name]
        if name not in declared:
            out.append(f"operation {op.id} adds {letter.tex} that the spec does not introduce")
        if slot and letter.tag and letter.tag not in slot_tags:
            out.append(f"operation {op.id} adds {letter.tex} but its label slot does not name it")
    return out


def signature_tex(
    model: SemanticModel,
    op: NodeView,
    letters: Mapping[str, Letter],
    carried: Iterable[str],
) -> str:
    """Return the signature of the edge out of an operation: ``rtbg…, ra → atbg…``.

    One index string per input slot in port order, main input first, then the
    output string in the order of the node the operation writes. The members
    of one ``one_of`` group that feed the operation are one slot, because
    exactly one of them runs: one string when they agree, else the
    alternatives in braces, ``{k | tda… | wdta…}`` (section 5). An operation
    whose output equals its inputs still has a signature. An operation whose
    transform is unknown prints ``?`` as its output string: the indices of
    the node it writes are not its claim.
    """
    keep = tuple(carried)
    ins: list[str] = []
    for slot in input_slots(model, op, letters, keep):
        texts = list(dict.fromkeys(slot))  # the strings the slot can take, in member order
        ins.append(texts[0] if len(texts) == 1 else r"\{" + r" \mid ".join(texts) + r"\}")
    spec = op.spec
    if isinstance(spec, OpNode) and spec.transform.unknown:
        out = "?"
    else:
        out = index_string(output_dims(model, op), letters, keep)
    return r",\ ".join(ins) + r" \to " + out if ins else r"\to " + out


def input_slots(
    model: SemanticModel,
    op: NodeView,
    letters: Mapping[str, Letter],
    carried: Iterable[str],
) -> list[list[str]]:
    """The input slots of an operation, each with the index string of every alternative.

    An input edge is a slot of its own. The members of one ``one_of`` group
    share one slot, at the place of the first of them. The members of an
    ``each_of`` group stay separate slots, because every one of them runs.
    """
    keep = tuple(carried)
    slots: list[list[str]] = []
    at: dict[str, int] = {}
    for edge in _op_inputs(model, op):
        text = index_string(_source_dims(model, model.node(edge.source)), letters, keep)
        group = next(iter(model.groups_of(edge.source, "one_of")), None)
        if group is not None and group.id in at:
            slots[at[group.id]].append(text)
            continue
        if group is not None:
            at[group.id] = len(slots)
        slots.append([text])
    return slots


def edge_change(
    source: NodeView, target: NodeView, letters: Mapping[str, Letter], carried: Iterable[str]
) -> str | None:
    """Return ``? src → tgt`` for a data to data edge that changes indices, else ``None``."""
    if source.dims is None or target.dims is None:
        return None
    if {d.name for d in source.dims} == {d.name for d in target.dims}:
        return None
    keep = tuple(carried)
    return (
        r"?\ "
        + index_string(source.dims, letters, keep)
        + r" \to "
        + index_string(target.dims, letters, keep)
    )


# ---------------------------------------------------------------- needs and caveats


@dataclass(frozen=True)
class Need:
    """One ``needs`` line: notation or words."""

    text: str
    notation: bool


def weights_input(model: SemanticModel, op: NodeView) -> NodeView | None:
    """Return the weights input of an operation, or ``None``.

    The data input that holds both ends of a contraction, else the input on the
    port ``weights``, else a data input that declares a ``normalization``.
    """
    spec = op.spec
    if not isinstance(spec, OpNode):
        return None
    pairs = set(spec.transform.contract.items())
    sources = [model.node(e.source) for e in _op_inputs(model, op)]
    data = [n for n in sources if n.is_data]
    for node in data:
        names = set(node.dim_names)
        if any(a in names and b in names for a, b in pairs):
            return node
    for edge in _op_inputs(model, op):
        if edge.port == "weights" and model.node(edge.source).is_data:
            return model.node(edge.source)
    return next((n for n in data if getattr(n.spec, "normalization", None)), None)


def normalization_tex(
    weights: NodeView, value: str, op: NodeView, letters: Mapping[str, Letter]
) -> str | None:
    """Return ``\\sum_a W_{r,a} = 1`` for ``per_source`` weights, ``\\sum_r …`` else.

    ``None`` when the weights have no symbol or the contraction is not stated.
    """
    symbol = object_tex(weights)
    spec = op.spec
    if symbol is None or not isinstance(spec, OpNode) or weights.dims is None:
        return None
    names = weights.dim_names
    pair = next(((a, b) for a, b in spec.transform.contract.items() if a in names and b in names),
                None)  # fmt: skip
    if pair is None or not all(n in letters for n in names):
        return None
    source, target = pair
    over = target if value == "per_source" else source
    subs = ",".join(letters[n].tex for n in names)
    return rf"\sum_{{{letters[over].tex}}} {symbol}_{{{subs}}} = 1"


def needs_lines(model: SemanticModel, op: NodeView, letters: Mapping[str, Letter]) -> list[Need]:
    """Return the ``needs`` lines of an operation (section 5).

    ``needs_normalization`` comes first, written with the letters of the weights,
    unless the ``needs`` list states it already. Then the ``needs`` items.
    """
    spec = op.spec
    if not isinstance(spec, OpNode):
        return []
    items = [Need(n, is_notation(n)) for n in spec.needs]
    if spec.needs_normalization:
        weights = weights_input(model, op)
        tex = (
            normalization_tex(weights, spec.needs_normalization, op, letters)
            if weights is not None
            else None
        )
        need = Need(tex, True) if tex else Need(spec.needs_normalization, False)
        flat = need.text.replace(" ", "")
        if all(n.text.replace(" ", "") != flat for n in items):
            items.insert(0, need)
    return items


POINTWISE = "pointwise, not additive"
#: Operator names that take a quantile (section 5): a median is the 0.5 quantile.
QUANTILE_WORDS: frozenset[str] = frozenset({"median", "quantile", "med"})
#: Heads of the quantile template ``Q`` and the statistic set ``S`` of section 5.
QUANTILE_HEADS: frozenset[str] = frozenset({"Q", "S"})


def _heads(source: str) -> list[MathNode]:
    """The head of each part of an operator label: the base under its scripts."""
    out: list[MathNode] = []
    for part in operator_parts(source):
        try:
            root = parse(part)
        except MathError:
            continue
        head = root.children[0] if root.children else None
        while head is not None and head.kind == "scripts" and head.base is not None:
            head = head.base
        if head is not None:
            out.append(head)
    return out


def takes_quantile(node: NodeView) -> bool:
    """Whether an operation takes a quantile, a median included (section 5).

    It does when its ``transform.quantiles`` is a list, when its label names a
    median or a quantile (``\\operatorname{median}_n``), or when it is a
    ``statistic`` whose label is the quantile ``Q`` or the statistic set ``S``.
    The role of an index decides nothing: an index of the statistic role can
    hold means or aggregations.
    """
    spec = node.spec
    if not isinstance(spec, OpNode):
        return False
    if isinstance(spec.transform.quantiles, list):
        return True
    for head in _heads(spec.symbol or ""):
        if head.kind == "row" and head.children:
            word = "".join(chr(c.cp) for c in head.children if c.kind == "glyph")
            if word.lower() in QUANTILE_WORDS:
                return True
        if head.kind == "glyph" and head.tag in QUANTILE_HEADS and spec.concept == "statistic":
            return True
    return False


def caveat_lines(node: NodeView) -> list[str]:
    """Return the caveats of a node. An operation that takes a quantile adds ``POINTWISE``."""
    lines = list(node.spec.caveats)
    if takes_quantile(node) and not any(POINTWISE in c.lower() for c in lines):
        lines.append(POINTWISE)
    return lines


# ---------------------------------------------------------------- provenance


def _file_label(path: str) -> str:
    return PurePosixPath(path.replace("\\", "/")).name


def _toml(path: str) -> bool:
    return path.lower().endswith(".toml")


def provenance_entries(
    records: Sequence[ConfigRef], *, values: bool, files: int
) -> list[tuple[str, list[str]]]:
    """Group config records into lines: ``(prefix, entries)``.

    The prefix is the file label (only when the figure has several files) and
    the parent once: ``[stats]`` for TOML, ``global_parameters.`` for YAML.
    """
    out: list[tuple[str, list[str]]] = []
    current: tuple[str, str] | None = None
    for rec in records:
        file = _file_label(rec.file)
        if rec.argument:
            entry = f"call: {rec.key}"
            parent = "\0call"
        else:
            parent, _, leaf = rec.key.rpartition(".")
            entry = leaf
        if values and rec.value is not None:
            entry += f" = {rec.value}"
        key = (file, parent)
        if key != current:
            lead = f"{file} " if files > 1 else ""
            if parent and parent != "\0call":
                lead += f"[{parent}] " if _toml(rec.file) else f"{parent}."
            out.append((lead, [entry]))
            current = key
        else:
            out[-1][1].append(entry)
    return out


def provenance_lines(
    node: NodeView,
    *,
    member: bool,
    files: int,
    width: float,
    measure: object = None,
) -> list[str]:
    """Return the provenance lines of a node (section 6).

    Records of the node's ``config`` without a ``dim`` (a size source goes to
    the where block). Values only on a ``one_of`` member. Keys of one parent
    share it. At most two lines of ``width`` px, then ``+n``. Without records the
    code path's base name, else nothing.
    """
    from okasa.scene.text import text_width

    records = [r for r in node.config if r.dim is None]
    if not records:
        code = node.spec.code
        return [_file_label(code.path)] if code is not None and code.path else []
    lines: list[str] = []
    shown = 0
    total = len(records)
    for lead, entries in provenance_entries(records, values=member, files=files):
        text = lead
        first = True
        for entry in entries:
            candidate = text + ("" if first else " · ") + entry
            if not first and text_width(candidate, 11, "mono") > width:
                lines.append(text)
                text = entry
            else:
                text = candidate
            first = False
            shown += 1
        lines.append(text)
    if len(lines) > 2:
        kept = lines[:2]
        hidden = total - _count_entries(kept)
        kept[-1] = f"{kept[-1]}  +{max(hidden, 1)}"
        return kept
    return lines


def _count_entries(lines: Sequence[str]) -> int:
    count = 0
    for line in lines:
        body = re.sub(r"^\S+\.(?:toml|ya?ml|json) ", "", line)
        body = re.sub(r"^\[[^\]]*\] ", "", body)
        count += len(body.split(" · "))
    return count


# ---------------------------------------------------------------- definitions


@dataclass(frozen=True)
class DefinitionRow:
    """One row of a definition: a right side, its condition and its number."""

    rhs: str
    when: str | None = None
    number: str | None = None
    lhs: str | None = None
    node: str = ""


@dataclass(frozen=True)
class Definition:
    """One definition of the block (section 7).

    Attributes
    ----------
    nodes
        The operations it defines.
    number
        The equation number of the diagram, ``1`` or ``3``.
    kind
        ``line`` (one equation), ``lines`` (a list, each with its own left
        side) or ``cases`` (a left side and one row per case).
    lhs
        Left side for ``line`` and ``cases``.
    rows
        The rows.
    notes
        The notes of the operations, in order.
    """

    nodes: tuple[str, ...]
    number: str
    kind: str
    lhs: str
    rows: tuple[DefinitionRow, ...]
    notes: tuple[str, ...] = ()


def _lhs_of(spec: OpNode) -> str | None:
    f = spec.formula
    if isinstance(f, FormulaCases):
        return f.lhs.strip()
    if isinstance(f, str):
        parts = split_equation(f)
        return parts[0] if parts else None
    return None


def _one_definition(node: NodeView, number: str) -> Definition | None:
    spec = node.spec
    assert isinstance(spec, OpNode)
    f = spec.formula
    notes = tuple(n for n in spec.notes if n.strip())
    if f is None:
        return None
    if isinstance(f, FormulaCases):
        rows = tuple(
            DefinitionRow(c.value, c.when, f"({number})" if i == 0 else None)
            for i, c in enumerate(f.cases)
        )
        return Definition((node.id,), number, "cases", f.lhs, rows, notes)
    if isinstance(f, str):
        parts = split_equation(f)
        lhs, rhs = parts if parts else ("", f)
        return Definition(
            (node.id,), number, "line", lhs, (DefinitionRow(rhs, None, f"({number})"),), notes
        )
    rows_l: list[DefinitionRow] = []
    for i, item in enumerate(f):
        parts = split_equation(item)
        lhs, rhs = parts if parts else ("", item)
        rows_l.append(DefinitionRow(rhs, None, f"({number}{chr(97 + i)})", lhs))
    return Definition((node.id,), number, "lines", "", tuple(rows_l), notes)


def definitions(
    model: SemanticModel, ops: Sequence[NodeView]
) -> tuple[list[Definition], dict[str, str]]:
    """Number the operations with a formula and build the definitions block.

    ``ops`` are the drawn operations in figure order. Members of a ``one_of``
    whose formulas share a left side form one cases construct numbered
    ``(na)``, ``(nb)``, with the kind word as condition. Returns the
    definitions and the number each operation prints in the diagram.
    """
    defs: list[Definition] = []
    labels: dict[str, str] = {}
    done: set[str] = set()
    n = 0
    for node in ops:
        spec = node.spec
        if node.id in done or not isinstance(spec, OpNode) or spec.formula is None:
            continue
        group = next(iter(model.groups_of(node.id, "one_of")), None)
        if group is not None:
            members = [model.node(m) for m in group.members]
            withf = [m for m in members if isinstance(m.spec, OpNode) and m.spec.formula]
            lhs = {_lhs_of(m.spec) for m in withf if isinstance(m.spec, OpNode)}
            if len(withf) > 1 and len(lhs) == 1 and None not in lhs:
                n += 1
                rows: list[DefinitionRow] = []
                notes: list[str] = []
                for i, m in enumerate(withf):
                    mspec = m.spec
                    assert isinstance(mspec, OpNode)
                    f = mspec.formula
                    value = f.cases[0].value if isinstance(f, FormulaCases) else None
                    if isinstance(f, str):
                        parts = split_equation(f)
                        value = parts[1] if parts else f
                    tag = f"{n}{chr(97 + i)}"
                    rows.append(DefinitionRow(value or "", m.short, f"({tag})", None, m.id))
                    labels[m.id] = tag
                    notes += [x for x in mspec.notes if x.strip()]
                    done.add(m.id)
                defs.append(
                    Definition(
                        tuple(m.id for m in withf), str(n), "cases", lhs.pop() or "",
                        tuple(rows), tuple(notes),
                    )
                )  # fmt: skip
                continue
        n += 1
        made = _one_definition(node, str(n))
        if made is not None:
            defs.append(made)
            labels[node.id] = str(n)
            done.add(node.id)
    return defs, labels


# ---------------------------------------------------------------- the whole grammar


@dataclass
class Grammar:
    """The notation of one flow: letters, the carried set and every node's lines.

    Build it with :func:`analyse`. ``warnings`` are problems of the spec.
    ``notes`` are information, such as the rule that gave a letter.
    """

    model: SemanticModel
    letters: dict[str, Letter]
    carried: tuple[str, ...]
    warnings: list[str] = field(default_factory=list)
    variables: set[str] = field(default_factory=set)
    notes: list[str] = field(default_factory=list)

    def letter(self, name: str) -> Letter | None:
        """Return the letter of a dimension, or ``None`` for a carried one."""
        return self.letters.get(name)

    def object_lines(self, node: NodeView) -> tuple[str | None, list[str]]:
        """Return the symbol and the type lines of a data node.

        An external node has no type: it is code outside the repository.
        """
        symbol = object_tex(node)
        if node.is_external:
            return symbol, []
        if symbol is not None and node.dims:
            letters = [self.letters[d.name] for d in node.dims if d.name in self.letters]
            whole = len(letters) == len(node.dims)
            if whole and {lt.tag for lt in letters} <= script_tags(symbol):
                return symbol, []  # the symbol states every index, as Ω_r, Ω_a
        return symbol, type_tex(node.dims, self.letters, self.carried)

    def operator(self, node: NodeView) -> str | None:
        """Return the operator label of an operation."""
        return operator_tex(node, self.letters)

    def signature(self, op: NodeView) -> str:
        """Return the signature of the edges out of an operation."""
        return signature_tex(self.model, op, self.letters, self.carried)

    def needs(self, op: NodeView) -> list[Need]:
        """Return the ``needs`` lines of an operation."""
        return needs_lines(self.model, op, self.letters)

    def first_in(self) -> dict[str, list[str]]:
        """Return, for each index an operation adds, the nodes where it first appears.

        An operation adds an index by ``transform.introduce`` or ``quantiles``,
        or by a ``contract`` into a target that no input carries (section 5).
        """
        out: dict[str, list[str]] = {}
        for node in self.model.nodes:
            if node.is_op:
                for name in self.added(node):
                    found = [
                        model_node.id
                        for model_node in self.model.successors(node.id)
                        if model_node.is_data and name in model_node.dim_names
                    ]
                    out.setdefault(name, []).extend(found or [node.id])
        return out

    def added(self, op: NodeView) -> list[str]:
        """Return the lettered indices an operation adds: introduced, or new contraction targets."""
        names = [c.name for c in op.changes if c.kind == "introduce"]
        names += added_by_contraction(op)
        return [n for n in dict.fromkeys(names) if n in self.letters]


def analyse(model: SemanticModel, tracked: Iterable[str] = ()) -> Grammar:
    """Read the notation of a flow: index letters, the carried set and the checks.

    ``tracked`` names the dimensions of an active track. They get a letter
    wherever they are carried (section 10).
    """
    tracked = tuple(tracked)
    letters, warnings, notes = _assign(model, tracked)
    grammar = Grammar(
        model, letters, carried_dims(model, tracked), warnings, _variable_letters(model), notes
    )
    for node in model.nodes:
        if node.is_op:
            grammar.warnings += label_warnings(model, node, grammar.operator(node), letters)
    for edge in model.edges:
        if edge.kind != "data":
            continue
        source, target = model.node(edge.source), model.node(edge.target)
        if source.is_data and target.is_data and edge_change(source, target, letters, ()):
            grammar.warnings.append(
                f"edge {edge.source}->{edge.target} changes indices without an operation"
            )
    return grammar
