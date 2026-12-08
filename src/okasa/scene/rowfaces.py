"""What the row faces print, computed once from the model.

The ``tables`` layout places the row faces ``table`` and ``tui``. A face sees one
node and a context, never the model. This module turns the model into the facts
a row face prints: the change marks of each row, the step text under an
operation, the weights line, the header badge and status, and the default disc.
The layout computes them once with :func:`node_facts` and hands them to the face
in a :class:`RowFaceContext`.

Step text comes from the spec and from the checks of the model only.

Notation in step text is typeset with :func:`typeset_line`. A ``needs`` item
that holds a relation sign and parses is notation. Text between ``$…$`` is
notation. Everything else is words.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import ClassVar, Literal

from okasa.faces import Face, FaceContext
from okasa.math import MathError, formula, parse
from okasa.scene.primitives import Item, Text
from okasa.scene.text import text_width
from okasa.semantics.model import (
    Link,
    NodeView,
    RowChange,
    SemanticModel,
    Status,
    Track,
)
from okasa.spec.models import ConfigRef, DataNode, ExternalNode, OpNode

__all__ = [
    "ENTRY_MARKS",
    "EXIT_MARK",
    "FROM_MARK",
    "KEY_ORDER",
    "KEY_WORDS",
    "NOT_ADDITIVE",
    "NodeFacts",
    "RowFace",
    "RowFaceContext",
    "RowMark",
    "StepLine",
    "facts_of",
    "is_notation",
    "node_facts",
    "record_text",
    "size_sources",
    "split_notation",
    "typeset_line",
    "weights_line",
]

#: Entry mark of a dimension row, by the change of the row. ``source`` and ``pass`` get none.
ENTRY_MARKS: dict[RowChange, str] = {
    "introduce": "+",
    "contract": "Σ",
    "rename": "↦",
    "reduce": "↓",
    "select": "⊂",
    "unknown": "?",
}
#: Exit mark of a row of a data node whose links never reach a row of its name.
EXIT_MARK = "−"
#: Source note arrow, printed before the name of the source row of ``Σ`` and ``↦``.
FROM_MARK = "←"
#: Key words of the change marks.
KEY_WORDS: dict[str, str] = {
    "+": "new here",
    "Σ": "receives a contraction",
    "↦": "renamed",
    FROM_MARK: "from",
    "↓": "reduced to length 1",
    "⊂": "subset of labels",
    "?": "change not stated",
    EXIT_MARK: "leaves after this node",
}
#: Order of the marks in a key.
KEY_ORDER: tuple[str, ...] = ("+", "Σ", "↦", FROM_MARK, "↓", "⊂", "?", EXIT_MARK)
#: Renderer caveat of a statistic operator whose set holds a quantile.
NOT_ADDITIVE = "pointwise, not additive"
#: Mark printed after a size that documentation states.
STAR = "*"

_MATH = re.compile(r"\$([^$]+)\$")
_COMMAND = re.compile(r"\\[A-Za-z]+")
_RELATION_COMMAND = re.compile(r"\\(?:le|leq|ge|geq|ne|neq|in|notin)(?![A-Za-z])")
_RELATION_SIGNS = frozenset("=<>≤≥≠∈")
_PROSE = re.compile(r"(?<![\\A-Za-z])[A-Za-z]{2,}\s+[A-Za-z]{2,}(?![A-Za-z])")

LineKind = Literal["op", "needs", "warn", "fail", "warn_more", "caveat", "record", "weights"]


@dataclass(frozen=True)
class RowMark:
    """The change marks of one dimension row.

    Attributes
    ----------
    entry
        Mark in the entry gutter: ``+``, ``Σ``, ``↦``, ``↓``, ``⊂`` or ``?``.
    source
        Names of the source rows of ``Σ`` or ``↦``, printed after ``←``.
    exit
        Whether the row gets ``−``: no link of it reaches a row of its name
        after this node.
    """

    entry: str | None = None
    source: str | None = None
    exit: bool = False


@dataclass(frozen=True)
class StepLine:
    """One line of text under an operation, in print order.

    ``kind`` is ``op``, ``needs``, ``warn`` or ``fail`` (the line with the
    status shape and word), ``warn_more`` (the second part of such a line,
    after its colon), ``caveat``, ``record`` or ``weights`` (the weights line in
    a table footer). Notation in ``text`` stands between ``$…$``. ``indent`` is
    the hanging indent of the second and later parts of a ``needs`` line that
    wraps, in px, so that a part never reads as a new statement.
    """

    kind: LineKind
    text: str
    indent: float = 0.0


@dataclass(frozen=True)
class NodeFacts:
    """What a row face prints for one node besides its rows.

    Attributes
    ----------
    marks
        Row id to the change marks of that dimension row.
    lines
        Text under an operation, in print order. For a data node: caveats.
    weights
        The weights line of a node with ``normalization``.
    badge
        Text of the header badge: the format, or ``external`` and its system.
    status
        Status shape and word of the header, or ``None``.
    disc
        Whether the node is the marked member of a ``one_of`` group.
    on_track
        Whether a track passes the node: it holds a tracked row, or it is an
        operation on a tracked path.
    min_width
        Least width of the operation pill. Pills of one group share a width.
    slots
        Most lines that meet one end of the node. Beyond four, each line makes
        the pill or the table header 6 px taller.
    stars
        Row ids whose size is stated in documentation. The size prints with ``*``.
    """

    marks: Mapping[str, RowMark] = field(default_factory=dict)
    lines: tuple[StepLine, ...] = ()
    weights: str | None = None
    badge: str | None = None
    status: Status | None = None
    disc: bool = False
    on_track: bool = False
    min_width: float = 0.0
    slots: int = 0
    stars: frozenset[str] = frozenset()


@dataclass(frozen=True)
class RowFaceContext(FaceContext):
    """A face context with the facts of every node.

    Attributes
    ----------
    facts
        Node id to its facts. A node without an entry has no marks and no text.
    tracking
        Whether any track is drawn. Everything that is not on a track is dimmed.
    text_width
        Widest a line of step text may be before it wraps. ``None`` for no limit.
    max_width
        Widest a node may be. A name, label or footer line that would make it
        wider breaks into lines. Names are never cut. ``None`` for no limit.
    """

    facts: Mapping[str, NodeFacts] = field(default_factory=dict)
    tracking: bool = False
    text_width: float | None = None
    max_width: float | None = None

    def of(self, node_id: str) -> NodeFacts:
        """Return the facts of a node, or empty facts."""
        return self.facts.get(node_id) or _EMPTY


_EMPTY = NodeFacts()


class RowFace(Face):
    """Base class of the faces the ``tables`` layout places.

    The values that differ between the row faces live here, so the layout
    reads them from the face.

    Class attributes
    ----------------
    narrow_below
        Width in pixels below which each band flows top to bottom.
    """

    narrow_below: ClassVar[float] = 760.0


def facts_of(ctx: FaceContext, node_id: str) -> NodeFacts:
    """Return the facts of a node from any face context. Empty without a row face context."""
    return ctx.of(node_id) if isinstance(ctx, RowFaceContext) else _EMPTY


# ------------------------------------------------------------------ notation


def _parses(source: str) -> bool:
    try:
        parse(source)
    except MathError:
        return False
    return True


def is_notation(item: str) -> bool:
    """Return whether a ``needs`` or ``when`` item is notation.

    It is notation when it holds a relation sign (``=``, ``<``, ``>``, ``\\le``,
    ``\\ge``, ``\\in``, ``\\ne`` or their Unicode forms), reads as no prose (two
    plain words in a row) and parses with :mod:`okasa.math`. Everything else is
    words.
    """
    bare = _COMMAND.sub(" ", item)
    relation = bool(_RELATION_COMMAND.search(item)) or any(c in _RELATION_SIGNS for c in bare)
    if not relation or "$" in item or _PROSE.search(bare):
        return False
    return _parses(item)


def split_notation(text: str) -> list[tuple[str, bool]]:
    """Split a line into word pieces and notation pieces.

    Text between ``$…$`` is notation when it parses. A span that does not parse
    prints as words, without its dollar signs. Returns ``(piece, is_notation)``.
    """
    pieces: list[tuple[str, bool]] = []
    pos = 0
    for match in _MATH.finditer(text):
        if match.start() > pos:
            pieces.append((text[pos : match.start()], False))
        source = match.group(1)
        pieces.append((source, _parses(source)))
        pos = match.end()
    if pos < len(text):
        pieces.append((text[pos:], False))
    return pieces


def typeset_line(text: str, size: float, fill: str, family: str) -> tuple[float, list[Item]]:
    """Set one line of step text: words as text, notation as outlines.

    This is the one entry point for notation in row faces. Its signature is
    narrow on purpose, so it can be joined later with the shared notation helper
    of the older layouts.

    Parameters
    ----------
    text
        The source line. Notation stands between ``$…$``.
    size
        Type step in px. Words and notation take the same size.
    fill
        Paint of words and glyphs.
    family
        Preset of the words: ``sans``, ``mono`` or ``serif``.

    Returns
    -------
    tuple
        The measured width, and the items placed with the start of the baseline
        at ``(0, 0)``.
    """
    x = 0.0
    items: list[Item] = []
    space = text_width(" ", size, family)
    for piece, math in split_notation(text):
        if math:
            setting = formula(piece, size=size)
            items.extend(setting.items(x, 0.0, fill=fill))
            x += setting.width
            continue
        words = piece.strip()
        if not words:
            x += space * len(piece)
            continue
        x += space * (len(piece) - len(piece.lstrip()))
        items.append(Text(x, 0.0, words, size=size, fill=fill, family=family))
        x += text_width(words, size, family) + space * (len(piece) - len(piece.rstrip()))
    return x, items


def _needs_text(item: str) -> str:
    return f"needs ${item}$" if is_notation(item) else f"needs {item}"


# ------------------------------------------------------------------ facts


def weights_line(node: NodeView) -> str | None:
    """Return the weights line of a node with ``normalization``, else ``None``.

    The convention is ``W[source][destination]``: the first dimension is the
    source and the second the destination (``okasa.semantics.weights``).
    """
    spec = node.spec
    if not isinstance(spec, DataNode) or spec.normalization is None:
        return None
    word = spec.normalization
    names = node.dim_names
    if len(names) < 2:
        return word
    source, destination = names[0], names[1]
    if word == "per_source":
        return f"{word} · Σ over {destination} = 1 for each {source}"
    return f"{word} · Σ over {source} = 1 for each {destination}"


def record_text(ref: ConfigRef) -> str:
    """Return a config record as a figure prints it.

    A call argument prints ``call: <name> = <value>``. A TOML key prints its
    table in brackets, another key its dotted path. The value follows.
    """
    value = f" = {ref.value}" if ref.value is not None else ""
    if ref.argument:
        return f"call: {ref.key}{value}"
    if ref.file.endswith(".toml") and "." in ref.key:
        table, _, name = ref.key.rpartition(".")
        return f"[{table}] {name}{value}"
    return f"{ref.key}{value}"


def _statistic(spec: OpNode, symbol: str) -> bool:
    """True for a statistic operator whose set holds a quantile."""
    quantiles = spec.transform.quantiles
    return symbol == "Q" or (quantiles is not None and quantiles != [])


def _warn_checks(node: NodeView) -> list[str]:
    """Labels of the kind-against-normalization warnings of an operation."""
    spec = node.spec
    if not isinstance(spec, OpNode) or spec.needs_normalization is None:
        return []
    tail = f": {node.short} raises"
    return [c.label for c in node.checks if c.status == "warn" and c.label.endswith(tail)]


def _check_lines(node: NodeView, skip: Sequence[str] = ()) -> list[StepLine]:
    """The status line of each ``warn`` or ``fail`` check of a node in a plan.

    The form is the warn line: shape, word, the check, a colon,
    then its detail on the next line (critic C3, N6).
    """
    out: list[StepLine] = []
    for check in node.checks:
        if check.status not in ("warn", "fail") or check.label in skip:
            continue
        kind: LineKind = "fail" if check.status == "fail" else "warn"
        if check.detail:
            out.append(StepLine(kind, f"{check.label}:"))
            out.append(StepLine("warn_more", check.detail))
        else:
            out.append(StepLine(kind, check.label))
    return out


def _step_lines(
    node: NodeView, full: bool, selecting: Sequence[ConfigRef], plan: bool = False
) -> list[StepLine]:
    spec = node.spec
    assert isinstance(spec, OpNode)
    lines: list[StepLine] = []
    if full and spec.op:
        lines.append(StepLine("op", spec.op))
    for need in spec.needs:
        lines.append(StepLine("needs", _needs_text(need)))
    wanted = spec.needs_normalization
    if wanted is not None and not any(wanted in need for need in spec.needs):
        lines.append(StepLine("needs", f"needs {wanted}"))
    warned = _warn_checks(node)
    for label in warned:
        head, sep, tail = label.partition(": ")
        lines.append(StepLine("warn", head + sep.strip() if tail else label))
        if tail:
            lines.append(StepLine("warn_more", tail))
    if plan:  # a plan prints each warn or fail check as a status line
        lines.extend(_check_lines(node, warned))
    caveats = list(spec.caveats)
    # design: open. A statistic operator whose set holds a quantile: symbol Q or quantiles
    if _statistic(spec, node.symbol) and not any("not additive" in c for c in caveats):
        caveats.append(NOT_ADDITIVE)
    for check in node.checks:  # the short message of other warn and fail checks
        if check.status in ("warn", "fail") and check.label not in warned and not plan:
            caveats.append(check.label)
    lines.extend(StepLine("caveat", c) for c in caveats)
    if full:
        lines.extend(StepLine("record", record_text(ref)) for ref in selecting)
    return lines


def _badge(node: NodeView, full: bool) -> str | None:
    spec = node.spec
    if isinstance(spec, ExternalNode):
        if full and spec.system:
            return f"external · {spec.system}"
        return "external"
    if isinstance(spec, DataNode) and full and spec.format:
        return spec.format
    return None


class _Lineage:
    """Indexes of the model that the marks need."""

    def __init__(self, model: SemanticModel) -> None:
        self.model = model
        self.out_links: dict[str, list[Link]] = {}
        self.data_in: dict[str, list[str]] = {n.id: [] for n in model.nodes}
        self.data_out: dict[str, list[str]] = {n.id: [] for n in model.nodes}
        self.inputs: dict[str, list[str]] = {n.id: [] for n in model.nodes}
        self.fresh: dict[tuple[str, str], bool] = {}
        for edge in model.edges:
            for link in edge.links:
                self.out_links.setdefault(link.source, []).append(link)
            if edge.kind != "reference" and edge.source not in self.inputs[edge.target]:
                self.inputs[edge.target].append(edge.source)
            if edge.kind != "data":
                continue
            if edge.source not in self.data_in[edge.target]:
                self.data_in[edge.target].append(edge.source)
            if edge.target not in self.data_out[edge.source]:
                self.data_out[edge.source].append(edge.target)

    def name_of(self, row_id: str) -> str:
        return row_id.rpartition("#")[2]

    def leaves(self, node: NodeView, row_id: str, name: str) -> bool:
        """True when no link of the row reaches a row of its name after the node."""
        if not self.data_out[node.id]:
            return False  # a sink gets no exit mark
        links = self.out_links.get(row_id, [])
        return not any(k.target is not None and self.name_of(k.target) == name for k in links)

    def new_after_steps(self, node: NodeView, name: str) -> bool:
        """True when a step before the node introduces ``name`` and no data node lies between.

        The first data node after the step that introduces a row prints ``+``,
        also when the step feeds it through other steps (critic C2 item 20).
        """
        return any(
            self._fresh(source, name, set())
            for source in self.inputs[node.id]
            if self.model.node(source).is_op
        )

    def _fresh(self, op_id: str, name: str, seen: set[str]) -> bool:
        key = (op_id, name)
        if key in self.fresh:
            return self.fresh[key]
        if op_id in seen:
            return False
        seen.add(op_id)
        op = self.model.node(op_id)
        made = any(c.name == name and c.starts for c in op.changes)
        if not made:
            ops = [s for s in self.inputs[op_id] if self.model.node(s).is_op]
            data = [s for s in self.inputs[op_id] if not self.model.node(s).is_op]
            carried = any(name in {r.name for r in self.model.node(d).rows} for d in data)
            made = not carried and any(self._fresh(s, name, seen) for s in ops)
        self.fresh[key] = made
        return made

    def source_names(self, node: NodeView, name: str) -> str | None:
        """Names of the rows that a contraction or a rename of ``name`` came from."""
        for source in self.data_in[node.id]:
            producer = self.model.node(source)
            if name not in {r.name for r in producer.rows}:
                continue
            if not producer.is_op:
                return None
            change = next((c for c in producer.changes if c.name == name), None)
            if change is None or not change.source:
                return None
            return ", ".join(change.source)
        return None


def _marks(node: NodeView, lineage: _Lineage) -> dict[str, RowMark]:
    out: dict[str, RowMark] = {}
    for row in node.rows:
        if row.kind != "dim":
            continue  # change marks apply to dimension rows only
        entry = ENTRY_MARKS.get(row.change)
        if node.is_external and entry == "↓":
            entry = None  # an external node never uses ↓
        if row.change == "pass" and lineage.new_after_steps(node, row.name):
            entry = ENTRY_MARKS["introduce"]
        source = None
        if row.change in ("contract", "rename"):
            source = lineage.source_names(node, row.name)
        leaves = lineage.leaves(node, row.id, row.name)
        if entry or source or leaves:
            out[row.id] = RowMark(entry, source, leaves)
    return out


def _selecting(model: SemanticModel, node: NodeView) -> list[ConfigRef]:
    """Config records that select the node: a value on a ``one_of`` member, or a call argument."""
    member = bool(model.groups_of(node.id, "one_of"))
    return [ref for ref in node.config if ref.argument or (member and ref.value is not None)]


def size_sources(model: SemanticModel) -> dict[str, str]:
    """Return dimension name to where documentation states its size.

    The spec field is ``dimensions.<name>.size_source``, for example
    ``README.md:110``. Only a dimension with a size has one.
    """
    out: dict[str, str] = {}
    for name, dim in sorted(model.spec.dimensions.items()):
        source = getattr(dim, "size_source", None)
        if source and dim.size is not None:
            out[name] = str(source)
    return out


def _stars(node: NodeView, sources: Mapping[str, str]) -> frozenset[str]:
    """Rows whose printed size is the documented one: known, and not read from a file."""
    return frozenset(
        r.id
        for r in node.rows
        if r.kind == "dim" and r.name in sources and r.size is not None and r.origin != "bound"
    )


def _on_track(node: NodeView, tracks: Iterable[Track]) -> bool:
    return any(node.id in t.nodes for t in tracks)


def node_facts(
    model: SemanticModel, *, detail: str, tracks: Sequence[Track] = (), plan: bool = False
) -> dict[str, NodeFacts]:
    """Return the facts of every node of a flow.

    Parameters
    ----------
    model
        The resolved flow.
    detail
        ``full`` or ``minimal``. Minimal drops ``op`` text, records and badges,
        and keeps every mark, ``needs`` line, warning and caveat.
    tracks
        The tracks drawn in the figure.
    plan
        Whether the flow is the plan of a config (``meta.plan``). A node then
        shows a status only for ``warn`` and ``fail``, and prints the line of
        each such check under it. ``ok`` and ``unknown`` print no mark, since
        no file was read (critic C3, N6 and N7).
    """
    full = detail == "full"
    lineage = _Lineage(model)
    sources = size_sources(model)
    discs = {
        g.declared_default
        for g in model.groups
        if g.kind == "one_of" and g.declared_default is not None
    }
    out: dict[str, NodeFacts] = {}
    for node in model.nodes:
        spec = node.spec
        if node.is_op:
            assert isinstance(spec, OpNode)
            lines = tuple(_step_lines(node, full, _selecting(model, node), plan))
            out[node.id] = NodeFacts(
                lines=lines, disc=node.id in discs, on_track=_on_track(node, tracks)
            )
            continue
        tracked = {r for t in tracks for r in t.rows}
        # design: open. Caveats and selecting records of a data node print as footer lines
        checks = tuple(_check_lines(node)) if plan else ()
        caveats = tuple(StepLine("caveat", c) for c in spec.caveats)
        records = tuple(StepLine("record", record_text(r)) for r in _selecting(model, node))
        status = node.status
        if plan and status not in ("warn", "fail"):
            status = None  # ok only says the config checks passed: no mark in a plan
        out[node.id] = NodeFacts(
            marks=_marks(node, lineage),
            lines=checks + caveats + (records if full else ()),
            weights=weights_line(node),
            badge=_badge(node, full),
            status=status,
            disc=node.id in discs,
            on_track=any(r.id in tracked for r in node.rows),
            stars=_stars(node, sources),
        )
    return out
