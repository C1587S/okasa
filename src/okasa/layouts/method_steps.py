"""Method steps: a numbered table of the operations of a flow, like an algorithm box.

One row per operation. Each row says what the step reads, what it writes and how
the dimensions change. Order and "from step N" carry the flow. No arrows are drawn.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Any

from okasa.layouts import Layout, register
from okasa.provenance import plan_for
from okasa.provenance.doctext import guard_notes, is_document, is_guard
from okasa.provenance.model import Gap, Step
from okasa.scene.notation import draw_lines, formula_rows, note_paragraph, report, symbol_mark
from okasa.scene.parts import (
    SIZE,
    broadcast_spans,
    couples_spans,
    dim_chips,
    dim_spans,
    external_box,
    footer,
    header_icon,
    icon_room,
    legend,
    node_icon,
    op_symbol,
    op_symbol_width,
    or_separator,
    paragraph,
    snap_icons,
    status_mark,
    title_block,
)
from okasa.scene.primitives import Box, Canvas, Group, Scene, Span
from okasa.scene.text import ellipsize, text_width, wrap
from okasa.semantics.model import Dim, GroupView, NodeView, SemanticModel
from okasa.semantics.stepwords import (
    OVERLAP_TAIL,
    broadcast_dims,
    select_by_words,
)
from okasa.themes import Theme

if TYPE_CHECKING:
    from okasa.icons import Icon

MARGIN = 32.0
NATURAL = 1180.0
NARROW = 900.0  # below this width the columns move under the operation
NUM_W = 28.0
DOC_NUM_W = 40.0  # a plan number such as 2.10 leads the row of a document plan
#: How an order note of a plan starts: from a config plan, or from a document's constraints.
_ORDER_NOTES = ("does not commute", "keeps its order")
GAP = 14.0
OP_R = 11.0
#: The symbol column holds marks up to this width. A wider pill puts its label below it.
SYMBOL_COLUMN = 64.0
GLYPH_W, GLYPH_H = 28.0, 22.0
ROW_PAD = 12.0
LINE = 1.35
SHARE_OP, SHARE_IO = 0.32, 0.21
MIN_GLYPH_ROOM = 150.0
SIDE_OUTPUTS = "Side outputs: steps that nothing later depends on"
FAILURE = "Runs only on failure"
SOURCES = "Sources"
NUMBERINGS = ("path", "flow")


# ---------------------------------------------------------------------------- plan


@dataclass
class _Item:
    """One entry of a reads or writes column."""

    node: NodeView | None = None
    text: str = ""  # a plain muted line when ``node`` is None
    port: str | None = None
    src: str | None = None  # label of the step that produces the node
    default: bool = False
    draw: bool = False  # True when the node group is drawn here


@dataclass
class _Row:
    node: NodeView
    mark: str
    also: bool
    stage: GroupView | None
    reads: list[_Item] = field(default_factory=list)
    writes: list[_Item] = field(default_factory=list)
    after: list[str] = field(default_factory=list)
    alt: bool = False  # an alternative under the numbered step
    group: GroupView | None = None  # the one_of group of the step, on every row of it
    head: bool = False  # first row of a group: it draws the group heading
    tail: bool = False  # last row of a group: it closes the bracket
    default: bool = False
    inputs: bool = False  # a band row that lists the source data of a stage
    failure: bool = False  # a step that runs only when another one failed
    others: list[str] = field(default_factory=list)  # kinds of its one_of group that did not run


def _letter(index: int) -> str:
    return chr(97 + index) if index < 26 else f"a{index - 25}"


def _alt_mark(mark: str, k: int) -> str:
    """Mark of the k-th alternative (k from 0) of the step ``mark``: 2b, 2c, ... or a.2."""
    if mark.isdigit() and k < 25:
        return f"{mark}{chr(98 + k)}"
    return f"{mark}.{k + 2}"


def _stage_of(model: SemanticModel, node_id: str) -> GroupView | None:
    return next(iter(model.groups_of(node_id, "stage")), None)


def _is_step(node: NodeView) -> bool:
    return node.is_op or node.is_external


def _guards(model: SemanticModel) -> set[str]:
    """Ids of the guards of a plan read from a document: steps of kind check.

    A guard has no row of its own. A line under the step it reads says what it refuses."""
    plan = plan_for(model)
    return {s.id for s in plan.steps if is_document(plan) and is_guard(s)}


def _selected(model: SemanticModel, gr: GroupView) -> str | None:
    """The member of a ``one_of`` group that the config selects, or ``None``.

    The plan marks the step a config key picks: ``config_keys`` is not empty for it and empty
    for the other members. Then the run took that member only."""
    if not gr.declared_default:
        return None
    steps = {s.id: s for s in plan_for(model).steps}
    chosen = steps.get(gr.declared_default)
    if chosen is None or not chosen.config_keys:
        return None
    if any(steps[m].config_keys for m in gr.members if m in steps and m != gr.declared_default):
        return None
    return gr.declared_default


def _units(
    model: SemanticModel, main: set[str]
) -> tuple[dict[str, list[NodeView]], dict[str, GroupView], dict[str, str], dict[str, list[str]]]:
    """Group the operations that are alternatives of one step.

    Return the members of each unit (the numbered one first), the group of each unit, the
    unit of every step and the kinds that did not run. A group whose member the config
    selects is drawn as that member alone: the others are listed in one line.
    """
    steps = {n.id: n for n in model.nodes if _is_step(n)}
    members_of: dict[str, list[NodeView]] = {}
    group_of: dict[str, GroupView] = {}
    others: dict[str, list[str]] = {}
    unit_of = {i: i for i in steps}
    claimed: set[str] = set()
    for gr in model.groups:
        if gr.kind != "one_of":
            continue
        members = [steps[m] for m in gr.members if m in steps and m not in claimed]
        if len(members) < 2:
            continue
        selected = _selected(model, gr)
        if selected is not None and selected in steps:
            first = steps[selected]
            members_of[first.id] = [first]
            others[first.id] = [m.short for m in members if m is not first]
        else:
            named = next((m for m in members if m.id in main), None)
            named = named or next((m for m in members if m.id == gr.default), None)
            first = named or members[0]
            members_of[first.id] = [first, *[m for m in members if m is not first]]
            group_of[first.id] = gr
        for m in members:
            unit_of[m.id] = first.id
            claimed.add(m.id)
    return members_of, group_of, unit_of, others


def _step_preds(model: SemanticModel, step_id: str) -> list[str]:
    """Steps that make what ``step_id`` reads, directly or through data nodes."""
    found: list[str] = []
    seen: set[str] = set()
    stack = [e.source for e in model.edges if e.kind == "data" and e.target == step_id]
    while stack:
        node_id = stack.pop()
        if node_id in seen:
            continue
        seen.add(node_id)
        if _is_step(model.node(node_id)):
            found.append(node_id)
        else:
            stack.extend(e.source for e in model.edges if e.kind == "data" and e.target == node_id)
    return found


def _sequence(
    model: SemanticModel,
    wanted: Sequence[str],
    unit_of: dict[str, str],
    members_of: dict[str, list[NodeView]],
    seen: set[str],
) -> list[str]:
    """Order units so that a unit comes after every unit it reads from."""
    out: list[str] = []
    visiting: set[str] = set()

    def add(unit: str) -> None:
        if unit in seen or unit in visiting:
            return
        visiting.add(unit)
        members = [m.id for m in members_of.get(unit, [])] or [unit]
        for member in members:
            for pred in _step_preds(model, member):
                add(unit_of[pred])
        visiting.discard(unit)
        seen.add(unit)
        out.append(unit)

    for unit in wanted:
        add(unit)
    return out


def _failure_steps(model: SemanticModel) -> set[str]:
    """Steps reached only through ``afternotok`` edges, and steps that only they lead to."""
    steps = {n.id for n in model.nodes if _is_step(n)}
    entering: dict[str, list[tuple[str, bool]]] = {}
    for e in model.edges:
        if e.kind != "data" and e.dependency and e.target in steps and e.source in steps:
            entering.setdefault(e.target, []).append((e.source, e.dependency == "afternotok"))
    failed = {t for t, es in entering.items() if all(bad for _, bad in es)}
    changed = True
    while changed:
        changed = False
        for step in steps - failed:
            sources = [src for src, _ in entering.get(step, [])] + _step_preds(model, step)
            if sources and all(src in failed for src in sources):
                failed.add(step)
                changed = True
    return failed


def _input_rows(model: SemanticModel) -> list[_Row]:
    """A heading row for each stage that holds only data that nothing makes."""
    rows: list[_Row] = []
    for group in model.groups:
        if group.kind != "stage":
            continue
        nodes = [model.node(m) for m in group.members]
        if nodes and all(n.is_data and not n.inputs for n in nodes):
            row = _Row(nodes[0], "", False, group, inputs=True)
            row.reads = [_Item(node=n, draw=True) for n in nodes]
            rows.append(row)
    return rows


def _outside(row: _Row) -> bool:
    """A row of the stage numbered 0: steps before the tool, which run before everything."""
    return row.stage is not None and row.stage.tag == "0"


def _with_inputs(inputs: list[_Row], rows: list[_Row]) -> list[_Row]:
    """The input bands come after the steps before the tool and before the passes."""
    lead = 0
    while lead < len(rows) and _outside(rows[lead]):
        lead += 1
    return [*rows[:lead], *inputs, *rows[lead:]]


def _stage_tags(rows: Sequence[_Row]) -> dict[str, str]:
    """One tag for each stage, in the order the figure draws them.

    The adapter's tags are kept when they are all different. Otherwise the stage 0 keeps its
    ``0`` and the others take a, b, c in run order, so that a tag never repeats."""
    order: list[GroupView] = []
    for row in rows:
        if row.stage is not None and row.stage not in order:
            order.append(row.stage)
    tags = [g.tag for g in order if g.tag]
    if len(tags) == len(set(tags)):
        return {g.id: g.tag for g in order if g.tag}
    out: dict[str, str] = {}
    letters = iter("abcdefghijklmnopqrstuvwxyz")
    for g in order:
        if g.tag == "0":
            out[g.id] = "0"
        elif g.tag:
            out[g.id] = next(letters)
    return out


def _entries(model: SemanticModel, op: NodeView, reading: bool) -> list[tuple[str, str | None]]:
    """Return (data node id or step id, port) pairs for the edges that enter or leave an op."""
    out: list[tuple[str, str | None]] = []
    guards = _guards(model)
    for edge in model.edges:
        if edge.kind != "data":
            continue
        other = edge.source if reading else edge.target
        if other in guards:  # a guard is neither read nor written: it hangs off a step
            continue
        if (edge.target if reading else edge.source) != op.id:
            continue
        pair = (other, edge.port)
        if pair not in out:
            out.append(pair)
    return out


def _one_of_units(
    model: SemanticModel, ids: Sequence[str]
) -> list[tuple[GroupView | None, list[str]]]:
    """Group the ids that are members of one ``one_of`` group that all feed the row."""
    units: list[tuple[GroupView | None, list[str]]] = []
    done: set[str] = set()
    for node_id in ids:
        if node_id in done:
            continue
        frame = next(
            (
                g
                for g in model.groups_of(node_id, "one_of")
                if len(g.members) > 1 and all(m in ids for m in g.members)
            ),
            None,
        )
        if frame is None:
            units.append((None, [node_id]))
            done.add(node_id)
            continue
        members = [m for m in frame.members if m != frame.default]
        if frame.default in frame.members:
            members.insert(0, frame.default or "")
        units.append((frame, members))
        done.update(members)
    return units


def _items(
    model: SemanticModel,
    row: _Row,
    reading: bool,
    labels: dict[str, str],
    order: dict[str, int],
) -> list[_Item]:
    pairs = _entries(model, row.node, reading)
    ports = dict(pairs)
    ids = list(dict.fromkeys(i for i, _ in pairs))
    out: list[_Item] = []

    def make(node_id: str, default: bool = False) -> _Item:
        node = model.node(node_id)
        if not node.is_data:
            where = labels.get(node_id)
            if reading and where:
                return _Item(text=f"result of step {where}")
            return _Item(text=node.short)
        src: str | None = None
        if reading:
            makers = [p for p in node.inputs if p in labels and p != row.node.id]
            if makers:
                src = labels[makers[0]]
        return _Item(node=node, port=ports.get(node_id), src=src, default=default)

    for frame, members in _one_of_units(model, ids):
        if frame is None:
            out.append(make(members[0]))
            continue
        out.append(_Item(text="one of:"))
        for k, member in enumerate(members):
            if k:
                out.append(_Item(text="or"))
            out.append(make(member, default=member == frame.declared_default))
    return out


def _plan(model: SemanticModel, numbers: str, also: bool) -> list[_Row]:
    guards = _guards(model)
    steps = [n for n in model.nodes if _is_step(n) and n.id not in guards]
    main = (
        [i for i in model.main_path if _is_step(model.node(i)) and i not in guards]
        if numbers == "path"
        else []
    )
    members_of, group_of, unit_of, others = _units(model, set(main))
    seen: set[str] = set()
    numbered = _sequence(
        model, list(dict.fromkeys(unit_of[i] for i in (main or [n.id for n in steps]))),
        unit_of, members_of, seen,
    )  # fmt: skip
    side: list[str] = []
    failing: list[str] = []
    if main and also:
        rest = list(dict.fromkeys(unit_of[n.id] for n in steps))
        later = _sequence(model, rest, unit_of, members_of, seen)
        failed = _failure_steps(model)
        for unit in later:
            ids = [m.id for m in members_of.get(unit, [])] or [unit]
            (failing if all(m in failed for m in ids) else side).append(unit)
    plan = plan_for(model)
    plan_numbers = {s.id: s.number for s in plan.steps if is_document(plan) and s.n is not None}
    if plan_numbers:  # a document states the order of the run: rows follow its ``n``
        position = {s.id: s.n for s in plan.steps if s.n is not None}
        big = len(position) + 1

        def by_n(units: list[str]) -> list[str]:
            return sorted(units, key=lambda u: position.get(u, big))

        numbered, side, failing = by_n(numbered), by_n(side), by_n(failing)
    elif numbers == "flow":  # the rows follow the order of the plan, so 1, 2, 3 match 2.1, 2.2, 2.3
        order = {s.id: i for i, s in enumerate(plan.steps)}
        if all(u in order for u in numbered):  # plan order is run order: a step never reads ahead
            numbered = sorted(numbered, key=lambda u: order[u])
    rows: list[_Row] = []
    labels: dict[str, str] = {}
    for block, units, start in (
        (False, numbered, 0),
        (True, side, 0),
        (True, failing, len(side)),
    ):
        for i, unit in enumerate(units):
            mark = _letter(i + start) if block else str(i + 1)
            members = members_of.get(unit) or [model.node(unit)]
            if unit in plan_numbers:  # a plan step: its own number leads the row
                mark = plan_numbers[unit]
            for k, node in enumerate(members):
                labels[node.id] = mark
                row = _Row(
                    node,
                    mark if k == 0 else _alt_mark(mark, k - 1),
                    block,
                    _stage_of(model, node.id),
                    alt=k > 0,
                    failure=units is failing,
                )
                row.others = others.get(unit, []) if k == 0 else []
                gr = group_of.get(unit)
                if gr is not None:
                    row.group = gr
                    row.head, row.tail = k == 0, k == len(members) - 1
                    row.default = gr.declared_default == node.id
                rows.append(row)
    order = {n.id: i for i, n in enumerate(steps)}
    for row in rows:
        row.reads = _items(model, row, True, labels, order)
        row.writes = _items(model, row, False, labels, order)
        for edge in model.edges:
            if (
                edge.kind != "data"
                and edge.dependency
                and edge.target == row.node.id
                and edge.source in labels
            ):
                text = f"after step {labels[edge.source]} ({edge.dependency})"
                if text not in row.after:
                    row.after.append(text)
    rows = _with_inputs(_input_rows(model), rows)
    # Each data node is drawn once: at its first writer, else at its first reader.
    owner: dict[str, int] = {}
    for i, row in enumerate(rows):
        for item in row.writes:
            if item.node is not None:
                owner.setdefault(item.node.id, i)
    written = set(owner)
    for i, row in enumerate(rows):
        for item in row.reads:
            if item.node is not None and item.node.id not in written:
                owner.setdefault(item.node.id, i)
    for i, row in enumerate(rows):
        for item in row.writes + row.reads:
            if item.node is not None:
                item.draw = owner[item.node.id] == i
        own_writes = {it.node.id for it in row.writes if it.node is not None}
        for item in row.reads:
            if item.node is not None and item.node.id in own_writes:
                item.draw = False
    return rows


# ---------------------------------------------------------------------------- text


def _fit_dims(dims: Sequence[Dim], width: float, sized: bool) -> list[Dim]:
    """Shorten the names of chips that are wider than ``width``."""
    font = SIZE["small"]
    room = width - (font + 3 + 11)
    out: list[Dim] = []
    for dim in dims:
        label = f"{dim.name} {dim.size_text}" if sized else dim.name
        if text_width(label, font, "mono", 600) > room:
            tail = text_width(f" {dim.size_text}", font, "mono", 600) if sized else 0.0
            dim = replace(dim, name=ellipsize(dim.name, room - tail, font, "mono", 600))
        out.append(dim)
    return out


def _symbol_width(symbol: str) -> float:
    """Width that a symbol takes in the symbol column. A wider pill puts its label below."""
    return min(op_symbol_width(symbol, r=OP_R), SYMBOL_COLUMN)


def _exec_text(node: NodeView) -> str:
    spec = node.exec
    if spec is None:
        return ""
    parts: list[str] = []
    if spec.job:
        parts.append(f"job {spec.job}")
    if spec.array is not None:
        parts.append("array " + spec.array.text.replace("%", " %"))
    res = spec.resources
    if res is not None:
        sizes: list[str] = []
        if res.cpus_per_task is not None:
            sizes.append(f"{res.cpus_per_task} cpu")
        for value in (res.mem, res.time, res.gres):
            if value:
                sizes.append(str(value))
        if sizes:
            parts.append(", ".join(sizes))
    if not parts and spec.engine:
        parts.append(spec.engine)
    return " · ".join(parts)


def _name_dim(model: SemanticModel, name: str) -> Dim:
    return next((d for d in model.dims if d.name == name), Dim(name=name))


def _trim(line: list[Span], width: float, size: float) -> list[Span]:
    """Shorten the longest span of a line until the line fits."""
    for _ in range(64):
        widths = [text_width(s.text, size, "mono", s.weight or 400) for s in line]
        over = sum(widths) - width
        if over <= 0 or not line:
            break
        k = max(range(len(line)), key=lambda i: widths[i])
        span = line[k]
        line = [
            *line[:k],
            replace(span, text=ellipsize(span.text, widths[k] - over - 1, size, "mono")),
            *line[k + 1 :],
        ]
    return line


def _list_lines(
    model: SemanticModel, theme: Theme, sign: str, names: list[str], width: float, size: float
) -> list[list[Span]]:
    """``+ x, y`` with hanging lines when the names do not fit one line."""
    muted = theme.colors.muted
    lines: list[list[Span]] = []
    line: list[Span] = [Span(f"{sign} ", fill=muted)]
    used = text_width(f"{sign} ", size, "mono")
    for i, name in enumerate(names):
        spans = dim_spans([_name_dim(model, name)], theme, sizes=False)
        w = text_width(name, size, "mono", 600) + (2 if i < len(names) - 1 else 0)
        if len(line) > 1 and used + w > width:
            lines.append(line)
            line, used = [Span("  ", fill=muted)], text_width("  ", size, "mono")
        line.extend(spans)
        used += w
        if i < len(names) - 1:
            line.append(Span(", ", fill=muted))
            used += text_width(", ", size, "mono")
    lines.append(line)
    return [_trim(ln, width, size) for ln in lines]


def _changes(
    model: SemanticModel,
    node: NodeView,
    theme: Theme,
    width: float,
    size: float,
    key: tuple[str, list[str]] | None = None,
) -> list[list[Span]]:
    """The change of dimensions of one operation, one change per line."""
    muted = theme.colors.muted
    if node.is_external:
        return [[Span("not derived", fill=muted)]]
    spec = node.spec
    unknown = bool(getattr(getattr(spec, "transform", None), "unknown", False))
    if unknown:
        return [[Span("not derived", fill=muted)]]
    moves: list[tuple[str, str]] = []
    removed: list[str] = []
    added: list[str] = []
    key_into, rest = key or ("", [])
    for change in node.changed():
        if change.kind == "introduce" and change.name in rest:
            continue  # a column of the key a contraction goes into
        if change.kind in ("contract", "rename") and change.into:
            moves.append((change.name, change.into))
        elif change.kind == "keep":
            moves.append((change.name, "1"))
        elif change.kind in ("reduce", "drop"):
            removed.append(change.name)
        elif change.kind == "introduce":
            added.append(change.name)
    picked = [c.name for c in node.changed() if c.kind == "select" and node.decided_by(c.name)]
    if not (moves or removed or added or node.couples or picked or broadcast_dims(node)):
        if node.dims is None:
            return [[Span("not derived", fill=muted)]]
        return [[Span("no change", fill=muted)]]
    lines: list[list[Span]] = []
    for before, into in moves:
        first = dim_spans([_name_dim(model, before)], theme, sizes=False)
        arrow = Span(" → ", fill=muted)
        last = (
            dim_spans([_name_dim(model, into)], theme, sizes=False)
            if into != "1"
            else [Span("1", fill=theme.colors.ink)]
        )
        for more in rest if into == key_into else ():
            last += [
                Span(", ", fill=theme.colors.muted),
                *dim_spans([_name_dim(model, more)], theme, sizes=False),
            ]
        line = [*first, arrow, *last]
        if node.overlaps and into != "1":
            line.append(Span(OVERLAP_TAIL, fill=muted))
        if sum(text_width(s.text, size, "mono", s.weight or 400) for s in line) > width:
            lines.append(_trim(first, width, size))
            lines.append(_trim([Span("→ ", fill=muted), *last], width, size))
        else:
            lines.append(line)
    if removed:
        lines.extend(_list_lines(model, theme, "−", removed, width, size))
    if added:
        lines.extend(_list_lines(model, theme, "+", added, width, size))
    for dim in picked:
        by = select_by_words(model, node, dim)
        first = dim_spans([_name_dim(model, dim)], theme, sizes=False)
        lines.append([Span("⊂ ", fill=muted), *first, Span(" " + by, fill=muted)])
    if broadcast_dims(node):
        lines.append(broadcast_spans(node, theme))
    if node.couples:
        lines.append(couples_spans(node, theme))
    return lines


# ---------------------------------------------------------------------------- painter


@dataclass
class _Ctx:
    model: SemanticModel
    theme: Theme
    full: bool
    sized: bool
    sym_w: float
    icons: Callable[[NodeView], Icon | None] | None = None  # None: no pack was chosen
    steps: dict[str, Step] = field(default_factory=dict)  # plan steps by node id (rule 9)
    gaps: dict[str, list[str]] = field(default_factory=dict)  # gap kinds by step id
    gap_rows: dict[str, list[Gap]] = field(default_factory=dict)  # not-modelled gaps by step id
    document: bool = False  # a plan read from a document: its numbers lead, guards are lines
    plan: Any = None
    raw: dict[str, bool] = field(default_factory=dict)  # ops the notation has no title for


def _raw_names(model: SemanticModel) -> dict[str, bool]:
    """Steps of a document whose op okasa has no title for: the name is an identifier."""
    return {g.step: True for g in plan_for(model).gaps if g.kind == "unknown-op" and g.step}


def _gaps_by_step(model: SemanticModel) -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    for gap in plan_for(model).gaps:
        if gap.step is not None:
            found.setdefault(gap.step, []).append(gap.kind.replace("-", " "))
    return found


def _gap_rows_by_step(model: SemanticModel) -> dict[str, list[Gap]]:
    """The gaps of kind ``not-modelled``: each is drawn as a dashed row before its step."""
    found: dict[str, list[Gap]] = {}
    for gap in plan_for(model).gaps:
        if gap.step is not None and gap.kind == "not-modelled":
            found.setdefault(gap.step, []).append(gap)
    return found


class _Painter:
    """Draws the cells of a row. Every method returns the y below what it drew."""

    def __init__(self, ctx: _Ctx) -> None:
        self.ctx = ctx
        self.c = ctx.theme.colors

    # ------------------------------------------------------------ data entries

    def _chips(self, g: Canvas, node: NodeView, x: float, y: float, w: float) -> float:
        """Draw the chips of a node under a label. ``y`` is the top. Return the y below."""
        ctx, c, small = self.ctx, self.c, SIZE["small"]
        dims = node.dims
        if dims is None:
            g.rect(x, y, 24, small + 8, fill=c.card, stroke=c.muted, sw=1.1, rx=3, dash="3 2")
            g.text(
                x + 12, y + small + 1, "?", size=small, fill=c.muted, weight=700, anchor="middle"
            )
            return y + small + 8 + 6
        if not dims:
            return y
        fitted = _fit_dims(dims, w, ctx.sized)
        return dim_chips(g, x, y + small + 2, fitted, ctx.theme, w, size=ctx.sized) - 3

    def item(self, canvas: Canvas, item: _Item, x: float, y: float, w: float) -> float:
        ctx, c, small, label = self.ctx, self.c, SIZE["small"], SIZE["label"]
        node = item.node
        if node is None:
            quiet = item.text in ("or", "one of:")
            base = y + small + 1
            lines = wrap(item.text, w, small, "sans", 400)
            for line in lines:
                canvas.text(x, base, line, size=small, fill=c.muted, italic=quiet)
                base += small * LINE
            return base - small * LINE + 8
        g = canvas.group(node=node.id, role="node", title=node.label) if item.draw else canvas
        glyph = w >= MIN_GLYPH_ROOM
        icon = node_icon(ctx.icons, node, ctx.model.spec, glyph=glyph)
        lead = icon_room(icon, ctx.theme)
        if icon is not None:
            glyph = False  # the icon replaces the kind default glyph, or stands where none fits
        tx = x + (GLYPH_W + 8 if glyph else 0.0)
        room = w - (GLYPH_W + 8 if glyph else 0.0)
        if glyph:
            g.glyph(node.glyph or "tensor", x, y + 1, GLYPH_W, GLYPH_H, dims=node.dims)
        mark = ctx.model.inspecting and node.bound is not None
        shift = 15.0 if mark else 0.0
        base = y + label + 2
        if mark:
            status_mark(g, tx + 6, base - 4, node.status or "unknown", ctx.theme, r=6)
        port_w = 0.0
        if item.port and ctx.full:
            port = item.port.lower()
            port_w = text_width(port, small, "sans", 400) + 8
            if port_w > 0.4 * room:  # a long port name takes its own line
                for part in wrap(port, room, small, "sans", 400):
                    g.text(tx, base, part, size=small, fill=c.muted)
                    base += small * LINE
                base += 1
                port_w = 0.0
            else:
                g.text(tx + shift, base, port, size=small, fill=c.muted)
        lines = wrap(node.short, room - shift - port_w - lead, label, "sans", 600)
        lead = header_icon(g, icon, tx + shift + port_w, base, ctx.theme)
        for line in lines:
            g.text(tx + shift + port_w + lead, base, line, size=label, fill=c.ink, weight=600)
            base += label * LINE
        base -= label * LINE
        notes = []
        if item.default:
            notes.append("default")
        if item.src:
            notes.append(f"from step {item.src}")
        if notes:
            base += small * LINE + 1
            g.text(tx, base, " · ".join(notes), size=small, fill=c.muted, italic=bool(item.default))
        bottom = self._chips(g, node, tx, base + 5, room)
        return max(bottom, base + 6, y + GLYPH_H + 4) + 4

    def column(self, g: Canvas, items: Sequence[_Item], x: float, y: float, w: float) -> float:
        for item in items:
            y = self.item(g, item, x, y, w)
        return y

    # ------------------------------------------------------------ change and operation

    def _key(self, node: NodeView) -> tuple[str, list[str]] | None:
        """The key a document contracts one column into: its first column and the others."""
        step = self.ctx.steps.get(node.id)
        if step is None or not self.ctx.document:
            return None
        first = next((t.into for t in step.transform if t.kind == "contract-into"), None)
        more = [t.dim for t in step.transform if t.kind == "introduce" and t.into]
        return (first, more) if first and more else None

    def change(self, g: Canvas, row: _Row, x: float, y: float, w: float) -> float:
        size = SIZE["label"]
        base = y + size + 2
        lines = _changes(self.ctx.model, row.node, self.ctx.theme, w, size, self._key(row.node))
        for spans in lines:
            g.text(x, base, spans, size=size, fill=self.c.ink, family="mono")
            base += size * 1.4
        return base - size * 1.4 + 8

    def operation(self, g: Canvas, row: _Row, x: float, y: float, w: float) -> float:
        ctx, c, small = self.ctx, self.c, SIZE["small"]
        node = row.node
        cx, cy = x + ctx.sym_w / 2, y + OP_R
        bare = ctx.document and not getattr(node.spec, "symbol", None)  # no ƒ for no notation
        words = {w.lower() for w in (node.label or "").replace("-", " ").split()}
        symbol = str(getattr(node.spec, "symbol", None) or "")
        if ctx.document and symbol.lower() in words:  # a title is not repeated by its symbol
            bare = True
        mark = symbol_mark(node.symbol, r=OP_R)
        below = not (node.is_external or bare) and mark.width > ctx.sym_w
        if node.is_external:
            external_box(g, Box(cx - 13, cy - 10, 26, 20), ctx.theme)
        elif not bare:
            op_symbol(g, x + mark.half if below else cx, cy, node.symbol, ctx.theme, r=OP_R)
        tx = x if below else x + ctx.sym_w + 10
        room = max(w - (tx - x), 60.0)
        name = node.label if ctx.full else node.short
        top = y + 2 * OP_R + 16 if below else cy + 4
        icon = node_icon(ctx.icons, node, ctx.model.spec)  # operations get none
        lead = header_icon(g, icon, tx, top, ctx.theme)
        label = SIZE["label"]
        raw = ctx.document and ctx.raw.get(node.id, False)
        end = paragraph(
            g, tx + lead, top, name, room - lead, size=label, fill=c.ink, weight=600,
            family="mono" if raw else "sans",
        )  # fmt: skip
        last = end - label * LINE

        def put(text: str, **kw: Any) -> None:
            nonlocal last
            size = float(kw.pop("size", small))
            draw = note_paragraph if kw.pop("notation", False) else paragraph
            last = (
                draw(g, tx, last + size * 1.5 + kw.pop("gap", 0.0), text, room, size=size, **kw)
                - size * LINE
            )

        spec = node.spec
        if node.is_external:
            system = getattr(spec, "system", None)
            put(
                "external" + (f" · {system}" if system and ctx.full else ""),
                fill=c.muted,
                italic=True,
            )
        elif (
            ctx.full
            and (verb := str(getattr(spec, "op", None) or ""))
            and not (ctx.document and verb.lower() in words)  # a title is not repeated by its verb
        ):
            put(verb, fill=c.muted)
        if row.default:
            put("default", fill=c.muted, italic=True)
        if row.others:
            put("Not run, the config picks one: " + ", ".join(row.others) + ".", fill=c.muted)
        plan_step = ctx.steps.get(node.id)
        if plan_step is not None and not ctx.document:
            put(f"plan step {plan_step.number}", fill=c.muted)
        if plan_step is not None and (plan_step.note or "").startswith(_ORDER_NOTES):
            note = (plan_step.note or "")[:1].upper() + (plan_step.note or "")[1:]
            # order note, rule 9: roman, italic is for variables
            put(note.rstrip(".") + ".", fill=c.ink)
        if ctx.document and ctx.full and plan_step is not None and plan_step.meaning:
            put(plan_step.meaning, fill=c.muted)  # the registry sentence, the meaning of the op
        for kind in ctx.gaps.get(node.id, ()):
            if kind == "not modelled":
                continue  # the dashed row before the step states it
            put(f"INCOMPLETE · {kind}. The plan does not state this step correctly.", fill=c.ink)
        if ctx.full:
            for line in row.after:
                put(line, fill=c.muted, italic=True)
            for note in spec.notes:
                put(note, fill=c.muted, gap=2.0, notation=True)
            rows = formula_rows(spec, room, words_size=12.5, italic=True)
            if rows:
                first = last + 12.5 * 1.5 + 3.0
                first += max(0.0, rows[0].ascent - 12.5 * 0.72)  # tall notation keeps clear
                last = draw_lines(g, rows, tx, first, pitch=12.5 * LINE, fill=c.ink) - 12.5 * LINE
            if spec.code and spec.code.path:
                lang = f" · {spec.code.language}" if spec.code.language else ""
                put(f"{spec.code.path}{lang}", fill=c.muted, family="mono", gap=2.0)
            exec_text = _exec_text(node)
            if exec_text:
                put(exec_text, fill=c.muted, gap=2.0)
        if ctx.document and plan_step is not None:
            for line in guard_notes(ctx.plan, plan_step):  # caveats on which data count
                put(line, fill=c.ink, gap=2.0)
        return max(last + 7, y + 2 * OP_R + 4)

    def label(self, g: Canvas, word: str, x: float, y: float) -> float:
        g.text(
            x, y + SIZE["small"] + 1, word,
            size=SIZE["small"], fill=self.c.muted, weight=700, letter_spacing=0.04,
        )  # fmt: skip
        return y + SIZE["small"] + 6

    def number(self, g: Canvas, row: _Row, x: float, y: float) -> None:
        c = self.c
        cy = y + OP_R
        if self.ctx.document:  # the plan number leads the row: no counter in a disc
            g.text(x, cy + 4, row.mark, size=SIZE["label"], fill=c.ink, family="mono")
            return
        if row.also:
            g.rect(x + 2, cy - 11, 22, 22, fill=c.ink, rx=4)
        else:
            w = max(11.0, text_width(row.mark, 12.0, "sans", 700) / 2 + 5)
            g.rect(x + 13 - w, cy - 11, 2 * w, 22, fill=c.ink, rx=11)
        g.text(x + 13, cy + 4, row.mark, size=12.0, fill=c.canvas, weight=700, anchor="middle")


# ---------------------------------------------------------------------------- layout


@register("method-steps")
class MethodSteps(Layout):
    """Method steps: a numbered table of operations with what each reads, writes and changes."""

    supports = {"flow"}
    options = {"also": True, "numbers": "path", "legend": True}

    def __init__(self, **options: Any) -> None:
        super().__init__(**options)
        self.num_w = NUM_W
        for key in ("also", "legend"):
            if not isinstance(self.opt[key], bool):
                raise ValueError(
                    f"layout 'method-steps': option {key} must be true or false, "
                    f"not {self.opt[key]!r}"
                )
        if self.opt["numbers"] not in NUMBERINGS:
            raise ValueError(
                "layout 'method-steps': option numbers must be 'path' or 'flow', "
                f"not {self.opt['numbers']!r}"
            )

    # ------------------------------------------------------------ geometry

    def _columns(self, total: float) -> dict[str, float]:
        inner = total - 2 * MARGIN
        op = SHARE_OP * inner
        io = SHARE_IO * inner
        left = MARGIN + self.num_w + GAP
        xs = {"op": left, "reads": left + op + GAP, "writes": left + op + io + 2 * GAP}
        xs["change"] = xs["writes"] + io + GAP
        return {
            **{f"x_{k}": v for k, v in xs.items()},
            "w_op": op,
            "w_io": io,
            "w_change": MARGIN + inner - xs["change"],
        }

    def build(self, model: SemanticModel, *, detail: str, theme: Theme) -> Scene:
        full = detail == "full"
        c = theme.colors
        total = self.width or NATURAL
        wide = total >= NARROW
        inner = total - 2 * MARGIN
        scene = Scene(theme=theme, title=model.title)
        scene.meta["layout"] = "method-steps"
        document = is_document(plan_for(model))
        self.num_w = DOC_NUM_W if document else NUM_W
        rows = _plan(model, self.opt["numbers"], self.opt["also"])
        sizes = [d.size for n in model.nodes for d in n.dims or ()]
        ctx = _Ctx(
            model,
            theme,
            full,
            full and any(s is not None for s in sizes),
            max((_symbol_width(n.symbol) for n in model.nodes if n.is_op), default=2 * OP_R),
            icons=self.icon_resolver(model),
            steps={st.id: st for st in plan_for(model).steps},
            gaps=_gaps_by_step(model),
            gap_rows=_gap_rows_by_step(model),
            document=document,
            plan=plan_for(model),
            raw=_raw_names(model),
        )
        if any(n.is_external for n in model.nodes):
            ctx.sym_w = max(ctx.sym_w, 26.0)
        painter = _Painter(ctx)
        cols = self._columns(total)

        y = title_block(scene, model, theme, x=MARGIN, y=40, width=inner, detail=detail)
        if not rows:
            scene.text(MARGIN, y, "This flow has no operations.", size=SIZE["label"], fill=c.muted)
            y += 28
        if rows and wide:
            y = self._heads(scene, cols, y, inner)
        stage_state = _StageState(
            any(g.kind == "stage" for g in model.groups), None, _stage_tags(rows)
        )
        block: str | None = None
        group_top = y
        for i, row in enumerate(rows):
            word = FAILURE if row.failure else SIDE_OUTPUTS if row.also else None
            if word is not None and word != block:
                block = word
                y = self._heading(scene, word, "", y, inner, full)
                stage_state.previous = None
            if not row.alt:
                y = self._stage_heading(scene, row, stage_state, y, inner, full)
            if not row.alt:
                for gap in ctx.gap_rows.get(row.node.id, ()):
                    y = self._gap_row(scene, gap, cols, y, total, wide)
            following = rows[i + 1] if i + 1 < len(rows) else None
            if row.head and row.group is not None:
                group_top = y
                y = self._group_head(scene, row.group, cols, y, total)
            if row.alt:
                or_separator(scene, y + 2, cols["x_op"], total - MARGIN, theme, horizontal=True)
            more = following is not None and not following.alt
            y = self._row(scene, painter, row, cols, y, total, wide, more)
            if row.tail and row.group is not None:
                self._bracket(scene, group_top, y, theme)
        y = self._unused(scene, painter, model, rows, cols, y, total, inner, wide, full)

        if full and model.spec.notation:
            scene.line(MARGIN, y, MARGIN + inner, y, stroke=c.hair, sw=1)
            y += 22
            scene.text(MARGIN, y, "Notation", size=SIZE["heading"], fill=c.ink, weight=600)
            y += 20
            for line in model.spec.notation:
                y = paragraph(
                    scene,
                    MARGIN,
                    y,
                    line,
                    inner,
                    size=12.5,
                    fill=c.ink,
                    family="serif",
                    italic=True,
                )
            y += 10
        if self.opt["legend"] and model.nodes:
            y = self._legend(scene, model, theme, y, inner)
        if full and not ctx.sized:
            # Chips print no sizes here, so the footer must not promise "?" for sizes.
            y = footer(
                scene, model, theme, x=MARGIN, y=y + 6, width=inner, detail="minimal",
                extra=tuple(model.spec.notes), node_notes=True,
            )  # fmt: skip
        else:
            y = footer(
                scene, model, theme, x=MARGIN, y=y + 6, width=inner, detail=detail, node_notes=True
            )
        scene.width = max(total, 1.0)
        scene.height = y + 20
        count = len([r for r in rows if not r.inputs])
        scene.desc = (
            f"Method steps of {model.title}: {count} operation{'s' if count != 1 else ''} "
            "in order, with what each reads, writes and changes."
        )
        report(scene, model)
        return snap_icons(scene)

    # ------------------------------------------------------------ parts

    def _heads(self, scene: Scene, cols: dict[str, float], y: float, inner: float) -> float:
        c = scene.theme.colors
        g = scene.group(role="group", data={"kind": "heads"})
        for key, word in (
            ("op", "operation"),
            ("reads", "reads"),
            ("writes", "writes"),
            ("change", "change"),
        ):
            g.text(
                cols[f"x_{key}"], y + 10, word.upper(),
                size=SIZE["small"], fill=c.muted, weight=700, letter_spacing=0.08,
            )  # fmt: skip
        g.line(MARGIN, y + 18, MARGIN + inner, y + 18, stroke=c.edge, sw=1)
        return y + 18

    def _heading(
        self, scene: Scene, title: str, note: str, y: float, inner: float, full: bool
    ) -> float:
        c = scene.theme.colors
        y += 14
        g = scene.group(role="group", data={"kind": "block"})
        g.text(MARGIN, y + 14, title, size=SIZE["heading"], fill=c.ink, weight=600)
        if note:
            x = MARGIN + text_width(title, SIZE["heading"], "sans", 600) + 10
            g.text(x, y + 14, note, size=SIZE["small"], fill=c.muted)
        g.line(MARGIN, y + 24, MARGIN + inner, y + 24, stroke=c.edge, sw=1)
        return y + 24

    def _stage_heading(
        self, scene: Scene, row: _Row, state: _StageState, y: float, inner: float, full: bool
    ) -> float:
        key = row.stage.id if row.stage else None
        if not state.has_stages or key == state.previous:
            return y
        previous, state.previous = state.previous, key
        c = scene.theme.colors
        if row.stage is None and previous is None:
            return y
        group = row.stage
        tag = state.tags.get(group.id, group.tag) if group is not None else ""
        text = "Other" if group is None else (f"{tag}  {group.title}" if tag else group.title)
        if group is not None and group.sublabel:
            text += f" · {group.sublabel}"
        text = ellipsize(text, inner - 20, SIZE["small"], "sans", 600)
        g = scene.group(role="group", data={"kind": "stage"})
        g.rect(MARGIN, y + 6, inner, 22, fill=c.faint, rx=4)
        g.text(MARGIN + 10, y + 21, text, size=SIZE["small"], fill=c.ink, weight=600)
        return y + 28

    def _group_head(
        self, scene: Scene, group: GroupView, cols: dict[str, float], y: float, total: float
    ) -> float:
        """The heading of a group of alternatives: "one of · recipe"."""
        c = scene.theme.colors
        g = scene.group(role="group", data={"kind": "one_of"})
        text = f"one of · {group.title}"
        if group.sublabel:
            text += f" · {group.sublabel}"
        x = cols["x_op"]
        end = paragraph(
            g, x, y + 14, text, total - MARGIN - x, size=SIZE["small"], fill=c.muted, italic=True
        )
        return end - SIZE["small"] * 1.35 + 8

    def _gap_row(
        self, scene: Scene, gap: Gap, cols: dict[str, float], y: float, total: float, wide: bool
    ) -> float:
        """A dashed row: a feature the plan knows and does not draw, before the step it touches."""
        c = scene.theme.colors
        g = scene.group(role="gap-row", data={"kind": gap.kind, "key": gap.key or ""})
        x = cols["x_op"] if wide else MARGIN + self.num_w + GAP
        word = (gap.key or "step").split(".")[-1]
        first = gap.text.split(". ")[0].rstrip(".") + "."
        top = y + ROW_PAD
        room = total - MARGIN - x - 16
        end = paragraph(
            g, x + 10, top + 17, f"{word} · not modelled", room - 10, size=SIZE["label"],
            fill=c.ink, weight=600,
        )  # fmt: skip
        end = paragraph(g, x + 10, end + 2, first + " The plan does not draw it.", room - 10,
                        size=SIZE["small"], fill=c.muted)  # fmt: skip
        g.rect(
            x, top, room + 16, end - top - 8, fill="none", stroke=c.muted, sw=1.0, rx=4, dash="4 3"
        )
        g.circle(MARGIN + 13, top + 11, 11, fill="none", stroke=c.muted, sw=1.0, dash="3 2")
        g.text(MARGIN + 13, top + 15, "!", size=12.0, fill=c.ink, weight=700, anchor="middle")
        return end + ROW_PAD - 8

    def _bracket(self, scene: Scene, top: float, bottom: float, theme: Theme) -> None:
        """A quiet dashed bracket on the left of the rows of one group."""
        c = theme.colors
        g = scene.group(role="group", data={"kind": "one_of"})
        x = MARGIN - 10
        top, bottom = top + 6, bottom - 4
        g.line(x, top, x, bottom, stroke=c.muted, sw=1, dash="4 3")
        g.line(x, top, x + 6, top, stroke=c.muted, sw=1)
        g.line(x, bottom, x + 6, bottom, stroke=c.muted, sw=1)

    def _row(
        self,
        scene: Scene,
        painter: _Painter,
        row: _Row,
        cols: dict[str, float],
        y: float,
        total: float,
        wide: bool,
        more: bool,
    ) -> float:
        c = scene.theme.colors
        top = y + ROW_PAD
        ctx = painter.ctx
        if row.inputs:
            group = scene.group(role="group", data={"kind": "inputs"})
        else:
            group = scene.group(
                node=row.node.id, role="node", title=row.node.label, data={"step": row.mark}
            )

        def draw_inputs(g: Canvas) -> float:
            """A quiet band: the label "Sources", then the data across the width."""
            x = cols["x_op"] if wide else MARGIN + self.num_w + GAP
            room = total - MARGIN - x
            end = painter.label(g, SOURCES, x, top)
            cell = max(120.0, cols["w_io"]) if wide else room
            per = max(1, int((room + 10) // (cell + 10)))
            for start in range(0, len(row.reads), per):
                bottoms = [
                    painter.column(g, [item], x + k * (cell + 10), end, cell)
                    for k, item in enumerate(row.reads[start : start + per])
                ]
                end = max(bottoms) + 2
            return end

        def draw(g: Canvas) -> float:
            if row.inputs:
                return draw_inputs(g)
            painter.number(g, row, MARGIN, top)
            if wide:
                ends = [
                    painter.operation(g, row, cols["x_op"], top, cols["w_op"]),
                    painter.column(g, row.reads, cols["x_reads"], top, cols["w_io"]),
                    painter.column(g, row.writes, cols["x_writes"], top, cols["w_io"]),
                    painter.change(g, row, cols["x_change"], top, cols["w_change"]),
                ]
                return max(ends)
            x = MARGIN + self.num_w + GAP
            end = painter.operation(g, row, x, top, total - MARGIN - x)
            tx = x + ctx.sym_w + 10
            room = total - MARGIN - tx
            for word, items in (("reads", row.reads), ("writes", row.writes)):
                if not items:
                    continue
                end = painter.label(g, word, tx, end)
                end = painter.column(g, items, tx, end, room)
            end = painter.label(g, "change", tx, end)
            return painter.change(g, row, tx, end, room)

        bottom = draw(Group())
        draw(group)
        bottom += ROW_PAD - 4
        if more:
            scene.line(MARGIN, bottom, total - MARGIN, bottom, stroke=c.hair, sw=1)
        return bottom

    def _unused(
        self,
        scene: Scene,
        painter: _Painter,
        model: SemanticModel,
        rows: list[_Row],
        cols: dict[str, float],
        y: float,
        total: float,
        inner: float,
        wide: bool,
        full: bool,
    ) -> float:
        drawn = {it.node.id for r in rows for it in r.reads + r.writes if it.node is not None}
        left = [n for n in model.nodes if n.is_data and n.id not in drawn]
        if not left:
            return y + 10
        shown = {r.node.id for r in rows}
        hidden = any((n.is_op or n.is_external) and n.id not in shown for n in model.nodes)
        title = "Other data" if hidden else "Not used by an operation"
        y = self._heading(scene, title, "", y, inner, full)
        w = max(120.0, (inner - 20) / (3 if wide else 1))
        per = 3 if wide else 1
        x0 = MARGIN
        y += 10
        for start in range(0, len(left), per):
            chunk = left[start : start + per]
            bottoms = []
            for k, node in enumerate(chunk):
                item = _Item(node=node, draw=True)
                bottoms.append(painter.item(scene, item, x0 + k * (w + 10), y, w))
            y = max(bottoms) + 4
        return y + 6

    def _legend(
        self, scene: Scene, model: SemanticModel, theme: Theme, y: float, inner: float
    ) -> float:
        c = theme.colors
        scene.line(MARGIN, y, MARGIN + inner, y, stroke=c.hair, sw=1)
        y += 22
        marks = ["op"]
        if any(n.is_external for n in model.nodes):
            marks.append("external")
        if any(n.dims is None for n in model.nodes):
            marks.append("unknown")
        if model.inspecting:
            marks.append("status")
        return legend(scene, MARGIN, y, model.dims, theme, inner, marks=marks) + 4


@dataclass
class _StageState:
    has_stages: bool
    previous: str | None = None
    tags: dict[str, str] = field(default_factory=dict)
