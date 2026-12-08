"""Method anatomy: the core of a code in the middle, what goes in and what comes out around it.

One stage is the core. Its operations sit in one large box. The data it reads enters
from the left, the files that set it enter from the top, its results leave to the
right and the later stages follow below.

The automatic core is chosen by one rule. Each stage scores the number of distinct data
nodes that enter its operations, or enter a data node that they write, and that no
operation of the stage writes. A source that lies inside the stage counts. Stages whose
operations are all external or have an unknown change are skipped, unless no other stage
is left. Ties go to the stage with more operations, then to the one whose operations
change more dimensions (an unknown change counts as one), then to the earlier one.
"""

from __future__ import annotations

import itertools
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Any

from okasa.layouts import Layout, register
from okasa.scene.notation import Line, formula_rows, note_lines, report, symbol_mark
from okasa.scene.parts import (
    ICON_SIZE,
    SIZE,
    chips_height,
    data_box,
    default_tag,
    dependency_edge,
    dim_chips,
    dim_spans,
    external_box,
    footer,
    group_frame,
    header_icon,
    icon_room,
    legend,
    node_icon,
    op_symbol,
    op_symbol_width,
    or_separator,
    snap_icons,
    status_mark,
    title_block,
)
from okasa.scene.primitives import Box, Canvas, Group, Scene, Span
from okasa.scene.text import ellipsize, text_width, wrap
from okasa.scene.wires import clean_route as _clean
from okasa.scene.wires import lane_ranks as _lane_ranks
from okasa.scene.wires import orthogonal_path as _rounded
from okasa.semantics.model import Dim, EdgeView, GroupView, NodeView, SemanticModel
from okasa.semantics.stages import OpChange, summarize_stage
from okasa.semantics.stepwords import OVERLAP_TAIL
from okasa.themes import Theme

if TYPE_CHECKING:
    from okasa.icons import Icon

MARGIN = 32.0
NATURAL_MAX = 1320.0
NARROW = 900.0  # below this width the areas are stacked
SMALL, LABEL = SIZE["small"], SIZE["label"]
PITCH = 1.32
LANE = 12.0  # least distance between two parallel arrows
CORE_W, UNIT_W, CHAIN_W, OUT_W = 410.0, 206.0, 190.0, 206.0
THEN_W = 236.0
ROW_GAP = 22.0  # between two blocks of the core, holds a short arrow
STACK_GAP = 16.0
MAX_TOP, MAX_LEFT, MAX_RIGHT = 5, 8, 8
PAD = 14.0
TOP_W = 164.0
TOP_GAP = 44.0
CORE_LPAD = 26.0  # room on the left of the core for lanes of its own
HEAD_H = 22.0  # an area heading
#: The symbol column holds marks up to this width. A wider pill puts its label below it.
SYMBOL_COLUMN = 64.0
Pt = tuple[float, float]


# ---------------------------------------------------------------------------- plan


@dataclass
class _Block:
    """One entry of the stack inside the core: an operation, a data node or alternatives."""

    kind: str  # "op", "data" or "alt"
    nodes: list[NodeView]
    group: GroupView | None = None
    exit: bool = False

    @property
    def ids(self) -> list[str]:
        return [n.id for n in self.nodes]


@dataclass
class _Link:
    """What the edges between one drawn thing and another say."""

    source: str
    target: str
    keys: tuple[str, ...]
    port: str = ""


@dataclass
class _Unit:
    """One entry of the left column: a node, or the alternatives of a ``one_of`` group."""

    nodes: list[NodeView]
    group: GroupView | None
    links: list[tuple[int, _Link]] = field(default_factory=list)  # (block index, link)
    chain: int | None = None
    feeds: list[tuple[str, str, str]] = field(default_factory=list)  # (op, member, edge key)
    side: list[_Link] = field(default_factory=list)  # to a later stage, target is its id


@dataclass
class _Chain:
    """A box of the column of earlier stages. ``first`` is the index of the first box of its run."""

    stage: GroupView
    nodes: list[NodeView]
    first: int = 0


@dataclass
class _Out:
    """One entry of the right column. ``op`` is the operation drawn on its arrow."""

    node: NodeView
    block: int
    op: NodeView | None = None
    link: _Link | None = None  # source to op, or source to node
    link2: _Link | None = None  # op to node


@dataclass
class _Plan:
    core: GroupView | None
    blocks: list[_Block] = field(default_factory=list)
    tops: list[tuple[NodeView, _Link]] = field(default_factory=list)
    units: list[_Unit] = field(default_factory=list)
    chains: list[_Chain] = field(default_factory=list)
    chain_links: list[tuple[int, str, int, str, str]] = field(default_factory=list)
    outs: list[_Out] = field(default_factory=list)
    absorbed: GroupView | None = None
    later: list[GroupView] = field(default_factory=list)
    also: list[NodeView] = field(default_factory=list)
    inner: list[tuple[int, int, tuple[str, ...]]] = field(default_factory=list)
    control: list[tuple[int, int, EdgeView]] = field(default_factory=list)
    entry: _Link | None = None  # from an output to the first later stage
    sequence: list[_Link | None] = field(default_factory=list)  # between later stages
    after_notes: dict[str, list[str]] = field(default_factory=dict)
    then_items: dict[str, list[NodeView]] = field(default_factory=dict)

    @property
    def core_id(self) -> str:
        return self.core.id if self.core else "core"


def _is_step(node: NodeView) -> bool:
    return node.is_op or node.is_external


def _stages(model: SemanticModel) -> list[GroupView]:
    return [g for g in model.groups if g.kind == "stage"]


def _auto_core(model: SemanticModel, stages: Sequence[GroupView]) -> GroupView:
    """The stage whose operations read the most data nodes that they do not make themselves.

    Stages whose every operation is external or has an unknown change are skipped, unless
    no other stage is left. Ties go to the stage with more operations, then to the one
    whose operations change more dimensions, then to the earlier one.
    """
    changes = {oc.node: oc for oc in summarize_stage(model, [n.id for n in model.nodes]).ops}
    data_edges = [e for e in model.edges if e.kind == "data"]
    scored: list[tuple[tuple[int, int, int, int, int], GroupView]] = []
    for index, g in enumerate(stages):
        ops = {m for m in g.members if _is_step(model.node(m))}
        made = {e.target for e in data_edges if e.source in ops}
        reads = {
            e.source
            for e in data_edges
            if (e.target in ops or e.target in made)
            and e.source not in made
            and model.node(e.source).is_data
        }
        known = any(not changes[o].not_derived for o in ops if o in changes)
        moves = sum(
            max(1, len(changes[o].added) + len(changes[o].removed) + len(changes[o].moved))
            if changes[o].not_derived
            else len(changes[o].added) + len(changes[o].removed) + len(changes[o].moved)
            for o in ops
            if o in changes
        )
        scored.append(((int(known), len(reads), len(ops), moves, -index), g))
    return max(scored, key=lambda item: item[0])[1]


def _pick_core(model: SemanticModel, option: str) -> GroupView | None:
    stages = _stages(model)
    if option != "auto":
        for g in stages:
            if g.id == option:
                return g
        known = ", ".join(g.id for g in stages) or "none"
        raise ValueError(
            f"layout 'method-anatomy': option core {option!r} is not a stage of this flow. "
            f"Stage ids: {known}"
        )
    if not stages:
        return None
    return stages[0] if len(stages) == 1 else _auto_core(model, stages)


def _core_ops(model: SemanticModel, core: GroupView | None) -> list[NodeView]:
    if core is not None:
        return [n for n in model.nodes if n.id in core.members and _is_step(n)]
    main = [model.node(i) for i in model.main_path if _is_step(model.node(i))]
    return main or [n for n in model.nodes if _is_step(n)]


def _inner_data(model: SemanticModel, ops: set[str], edges: list[EdgeView]) -> set[str]:
    """Data nodes that the core makes and the core reads, directly or through data nodes."""
    data = {n.id for n in model.nodes if n.is_data}
    made = set(ops)
    for _ in range(len(model.nodes)):
        more = {e.target for e in edges if e.source in made and e.target in data} - made
        if not more:
            break
        made |= more
    inner: set[str] = set()
    for node_id in sorted(made - ops):
        if any(e.source == node_id and e.target in made for e in edges):
            inner.add(node_id)
    for _ in range(len(model.nodes)):  # a node that only feeds an inner node counts too
        more = {
            n for n in made - ops - inner if any(e.source == n and e.target in inner for e in edges)
        }
        if not more:
            break
        inner |= more
    return inner


def _blocks(model: SemanticModel, stack: list[NodeView], ops: set[str]) -> list[_Block]:
    claimed: dict[str, GroupView] = {}
    for gr in model.groups:
        if gr.kind != "one_of":
            continue
        found = [m for m in gr.members if m in ops and m not in claimed]
        if len(found) > 1:
            for m in found:
                claimed[m] = gr
    blocks: list[_Block] = []
    done: set[str] = set()
    for node in stack:
        if node.id in done:
            continue
        alt = claimed.get(node.id)
        if alt is None:
            blocks.append(_Block("op" if _is_step(node) else "data", [node]))
            continue
        members = [model.node(m) for m in alt.members if claimed.get(m) is alt]
        members.sort(key=lambda n: (n.id != alt.default,))
        done.update(n.id for n in members)
        blocks.append(_Block("alt", members, alt))
    return blocks


def _keys(edges: Sequence[EdgeView]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(e.key for e in edges))


def _ports(edges: Sequence[EdgeView]) -> str:
    return " / ".join(dict.fromkeys(e.port.lower() for e in edges if e.port))


def _is_top(node: NodeView) -> bool:
    empty = node.dims is not None and len(node.dims) == 0
    return node.is_data and (empty or node.glyph == "code")


def _units(
    model: SemanticModel,
    cands: list[NodeView],
    data_edges: list[EdgeView],
    block_of: dict[str, int],
) -> list[_Unit]:
    ids = {n.id for n in cands}
    units: list[_Unit] = []
    done: set[str] = set()
    for node in cands:
        if node.id in done:
            continue
        frame = next(
            (
                g
                for g in model.groups_of(node.id, "one_of")
                if sum(1 for m in g.members if m in ids and m not in done) > 1
            ),
            None,
        )
        if frame is None:
            units.append(_Unit([node], None))
            done.add(node.id)
            continue
        members = [model.node(m) for m in frame.members if m in ids and m not in done]
        members.sort(key=lambda n: (n.id != frame.default,))
        units.append(_Unit(members, frame))
        done.update(n.id for n in members)
    for unit in units:
        member_ids = {n.id for n in unit.nodes}
        per_block: dict[int, list[EdgeView]] = {}
        for e in data_edges:
            if e.source in member_ids and e.target in block_of:
                per_block.setdefault(block_of[e.target], []).append(e)
        source = unit.group.id if unit.group else unit.nodes[0].id
        for b in sorted(per_block):
            es = per_block[b]
            unit.links.append((b, _Link(source, "", _keys(es), _ports(es))))
    return units


def _walk_back(
    model: SemanticModel,
    starts: list[str],
    stage: GroupView,
    claimed: set[str],
    data_edges: list[EdgeView],
) -> tuple[set[str], list[str]]:
    """Nodes of ``stage`` that lead to ``starts``, and the foreign nodes that feed them."""
    found: set[str] = set()
    foreign: list[str] = []
    todo = list(starts)
    while todo:
        x = todo.pop()
        if x in found:
            continue
        found.add(x)
        for e in data_edges:
            if e.target != x or e.source in claimed or e.source in found:
                continue
            if e.source in stage.members:
                todo.append(e.source)
            elif e.source not in foreign:
                foreign.append(e.source)
    return found, foreign


def _owner(stages: Sequence[GroupView], node_id: str) -> GroupView | None:
    return next((g for g in stages if node_id in g.members), None)


def _chains(
    model: SemanticModel,
    units: list[_Unit],
    core: GroupView | None,
    claimed: set[str],
    data_edges: list[EdgeView],
    stack_ids: set[str],
) -> list[_Chain]:
    """Boxes for the earlier stages that make an input of the core, stage by stage.

    A box holds only nodes of its own stage. A node of another stage that feeds it gets a box
    of its own stage above, and so on back. The list is in column order: for each box that
    feeds a unit, the boxes that lead to it come first.
    """
    stages = _stages(model)
    wanted: dict[str, list[str]] = {}
    for unit in units:
        for member in unit.nodes:
            for e in data_edges:
                if e.target != member.id or e.source in stack_ids:
                    continue
                op = model.node(e.source)
                if not _is_step(op) or op.id in claimed:
                    continue
                stage = next((g for g in stages if op.id in g.members and g is not core), None)
                if stage is not None:
                    wanted.setdefault(stage.id, []).append(op.id)
                    unit.feeds.append((op.id, member.id, e.key))
    boxes: dict[str, set[str]] = {}
    primary: dict[str, list[str]] = {}
    for stage in stages:
        if stage.id not in wanted:
            continue
        found, foreign = _walk_back(model, wanted[stage.id], stage, claimed, data_edges)
        boxes.setdefault(stage.id, set()).update(found)
        claimed |= found
        group = [stage.id]
        queue = list(foreign)
        while queue:  # the stages upstream, one box each
            q = queue.pop(0)
            if q in claimed:
                continue
            up = _owner(stages, q)
            if up is None or up is core:
                continue
            found, more = _walk_back(model, [q], up, claimed, data_edges)
            boxes.setdefault(up.id, set()).update(found)
            claimed |= found
            if up.id not in group:
                group.append(up.id)
            queue.extend(m for m in more if m not in queue)
        primary[stage.id] = group
    order = {g.id: i for i, g in enumerate(stages)}
    chains: list[_Chain] = []
    index: dict[str, int] = {}
    for group in primary.values():
        first = len(chains)
        for gid in sorted(group, key=lambda i: order[i]):
            if gid in index:
                continue
            index[gid] = len(chains)
            nodes = [n for n in model.nodes if n.id in boxes[gid]]
            chains.append(_Chain(stages[order[gid]], nodes, first))
    for unit in units:
        mine = [(op, m, k) for op, m, k in unit.feeds if _owner(stages, op) is not None]
        ops = {op for op, _, _ in mine}
        homes = [g.id for g in stages if g.id in index and ops & set(g.members)]
        unit.chain = min((index[h] for h in homes), default=None)
        if unit.chain is not None:
            home = chains[unit.chain].stage.members
            unit.feeds = [f for f in mine if f[0] in home]
        else:
            unit.feeds = []
    return chains


def _absorbable(
    model: SemanticModel,
    outputs: list[NodeView],
    core: GroupView | None,
    data_edges: list[EdgeView],
) -> GroupView | None:
    """The one later stage whose operations only turn the outputs of the core into data."""
    if core is None or not outputs:
        return None
    out_ids = {n.id for n in outputs}
    read = {e.source for e in data_edges if e.source in out_ids}
    readers = {e.target for e in data_edges if e.source in out_ids}
    if not out_ids <= read:
        return None
    for g in _stages(model):
        if g is core or not readers <= set(g.members):
            continue
        ops = [model.node(m) for m in g.members if _is_step(model.node(m))]
        data = [model.node(m) for m in g.members if model.node(m).is_data]
        if not ops or not data or len(data) > MAX_RIGHT:
            continue
        op_ids = {o.id for o in ops}

        def reads(i: str) -> set[str]:
            return {e.source for e in data_edges if e.target == i}

        pure_ops = all(reads(o.id) and reads(o.id) <= out_ids for o in ops)
        pure_data = all(reads(d.id) and reads(d.id) <= op_ids for d in data)
        writes = all(any(e.source == o.id for e in data_edges) for o in ops)
        if pure_ops and pure_data and writes:
            return g
    return None


def _make_plan(model: SemanticModel, core_opt: str, before: bool, after: bool) -> _Plan:
    core = _pick_core(model, core_opt)
    plan = _Plan(core)
    data_edges = [e for e in model.edges if e.kind == "data"]
    ops = _core_ops(model, core)
    if not ops:
        members = [n for n in model.nodes if core and n.id in core.members]
        plan.blocks = [_Block("data", [n]) for n in members]
        placed = {n.id for n in members}
        plan.also = [n for n in model.nodes if n.id not in placed]
        _inner_edges(plan, data_edges, model)
        return plan
    op_ids = {n.id for n in ops}
    inner = _inner_data(model, op_ids, data_edges)
    stack = [n for n in model.nodes if n.id in op_ids or n.id in inner]
    plan.blocks = _blocks(model, stack, op_ids)
    stack_ids = {n.id for n in stack}

    # what goes in
    seen: list[NodeView] = []
    for n in model.nodes:
        if n.id not in stack_ids and any(
            e.source == n.id and e.target in stack_ids for e in data_edges
        ):
            seen.append(n)
    block_of = {i: k for k, b in enumerate(plan.blocks) for i in b.ids}
    overflow: set[str] = set()
    tops = [n for n in seen if _is_top(n)]
    for n in tops[MAX_TOP:]:
        overflow.add(n.id)
    for n in tops[:MAX_TOP]:
        es = [e for e in data_edges if e.source == n.id and e.target in stack_ids]
        plan.tops.append((n, _Link(n.id, plan.core_id, _keys(es), _ports(es))))
    cands = [n for n in seen if not _is_top(n)]
    units = _units(model, cands, data_edges, block_of)
    kept = units[:MAX_LEFT]
    for unit in units[MAX_LEFT:]:
        overflow |= {n.id for n in unit.nodes}
    claimed = set(stack_ids) | {n.id for u in kept for n in u.nodes} | overflow
    claimed |= {n.id for n, _ in plan.tops}
    plan.units = kept
    if before:
        plan.chains = _chains(model, kept, core, claimed, data_edges, stack_ids)
        where = {n.id: i for i, ch in enumerate(plan.chains) for n in ch.nodes}
        for e in data_edges:
            i, j = where.get(e.source), where.get(e.target)
            if i is not None and j is not None and i != j:
                plan.chain_links.append((i, e.source, j, e.target, e.key))
    else:
        for unit in kept:
            unit.feeds = []

    # what comes out
    outputs = [
        n
        for n in model.nodes
        if n.is_data
        and n.id not in stack_ids
        and any(e.target == n.id and e.source in op_ids for e in data_edges)
    ]
    plan.absorbed = _absorbable(model, outputs, core, data_edges)
    if plan.absorbed is not None:
        _fan(model, plan, outputs, data_edges)
    else:
        for n in outputs[:MAX_RIGHT]:
            es = [e for e in data_edges if e.target == n.id and e.source in op_ids]
            first = min(block_of[e.source] for e in es)
            plan.outs.append(_Out(n, first, None, _Link(es[0].source, n.id, _keys(es))))
        overflow |= {n.id for n in outputs[MAX_RIGHT:]}

    placed = (set(claimed) - overflow) | {
        n.id for o in plan.outs for n in [o.node] + ([o.op] if o.op else [])
    }
    placed |= {n.id for b in plan.blocks for n in b.nodes}
    if plan.absorbed is not None:
        placed |= set(plan.absorbed.members)
    placed = _later(model, plan, placed, after)
    plan.also = [n for n in model.nodes if n.id not in placed]
    _inner_edges(plan, data_edges, model)
    _then_links(model, plan, data_edges)
    _side_links(plan, data_edges)
    _after_notes(model, plan)
    return plan


def _fan(
    model: SemanticModel, plan: _Plan, outputs: list[NodeView], data_edges: list[EdgeView]
) -> None:
    """Make an exit row for each output of the core and one arrow for each operation output."""
    assert plan.absorbed is not None
    for n in outputs:
        plan.blocks.append(_Block("data", [n], exit=True))
    index = {n.id: len(plan.blocks) - len(outputs) + k for k, n in enumerate(outputs)}
    ops = [model.node(m) for m in plan.absorbed.members if _is_step(model.node(m))]
    ops.sort(key=lambda n: n.rank)
    for op in ops:
        reads = [e for e in data_edges if e.target == op.id]
        writes = [e for e in data_edges if e.source == op.id]
        for w in writes:
            link = _Link(reads[0].source, op.id, _keys(reads[:1]))
            link2 = _Link(op.id, w.target, (w.key,))
            plan.outs.append(_Out(model.node(w.target), index[reads[0].source], op, link, link2))


def _later(model: SemanticModel, plan: _Plan, placed: set[str], after: bool) -> set[str]:
    """Choose the stages of the "then" chain and the nodes each box shows."""
    stages = _stages(model)
    if plan.core is None or not after:
        return placed
    start = stages.index(plan.core)
    for g in stages[start + 1 :]:
        if g is plan.absorbed:
            continue
        items = [n for n in model.nodes if n.id in g.members and n.id not in placed]
        if not items:
            continue
        ops = sorted((n for n in items if _is_step(n)), key=lambda n: n.rank)
        plan.later.append(g)
        plan.then_items[g.id] = ops + [n for n in items if not _is_step(n)]
        placed = placed | {n.id for n in items}
    return placed


def _inner_edges(plan: _Plan, data_edges: list[EdgeView], model: SemanticModel) -> None:
    block_of = {i: k for k, b in enumerate(plan.blocks) for i in b.ids}
    pairs: dict[tuple[int, int], list[EdgeView]] = {}
    for e in data_edges:
        a, b = block_of.get(e.source), block_of.get(e.target)
        if a is not None and b is not None and a != b:
            pairs.setdefault((a, b), []).append(e)
    for (a, b), es in sorted(pairs.items()):
        plan.inner.append((a, b, _keys(es)))
    for e in model.edges:
        a, b = block_of.get(e.source), block_of.get(e.target)
        if e.kind == "control" and e.dependency and a is not None and b is not None and a != b:
            plan.control.append((a, b, e))


def _then_links(model: SemanticModel, plan: _Plan, data_edges: list[EdgeView]) -> None:
    if not plan.later:
        return
    outs = {o.node.id for o in plan.outs}
    first = set(plan.later[0].members)
    es = [e for e in data_edges if e.source in outs and e.target in first]
    if es:
        plan.entry = _Link(es[0].source, plan.later[0].id, _keys(es))
    for a, b in itertools.pairwise(plan.later):
        es = [e for e in data_edges if e.source in set(a.members) and e.target in set(b.members)]
        plan.sequence.append(_Link(a.id, b.id, _keys(es)) if es else None)


def _side_links(plan: _Plan, data_edges: list[EdgeView]) -> None:
    """Edges from a node of the left column to a node of a later stage need an arrow too."""
    where = {n.id: g.id for g in plan.later for n in plan.then_items[g.id]}
    for unit in plan.units:
        ids = {n.id for n in unit.nodes}
        per: dict[str, list[EdgeView]] = {}
        for e in data_edges:
            if e.source in ids and e.target in where:
                per.setdefault(where[e.target], []).append(e)
        source = unit.group.id if unit.group else unit.nodes[0].id
        for stage_id, es in per.items():
            unit.side.append(_Link(source, stage_id, _keys(es), _ports(es)))


def _after_notes(model: SemanticModel, plan: _Plan) -> None:
    """Words for control edges that the figure does not draw as arrows."""
    for e in model.edges:
        if e.kind == "control" and e.dependency:
            source = model.node(e.source).short
            plan.after_notes.setdefault(e.target, []).append(f"after {source} · {e.dependency}")


# ---------------------------------------------------------------------------- text


@dataclass
class _Ctx:
    model: SemanticModel
    theme: Theme
    full: bool
    sized: bool
    sym_w: float
    changes: dict[str, OpChange]
    alts: dict[str, GroupView] = field(default_factory=dict)
    icons: Callable[[NodeView], Icon | None] | None = None  # None: no pack was chosen
    #: Data node to the step of "also in this flow" that makes it: an input card names it,
    #: so an array made in the flow never reads as a source.
    made_by: dict[str, NodeView] = field(default_factory=dict)


def _text(
    c: Canvas,
    x: float,
    top: float,
    text: str,
    w: float,
    size: float = SMALL,
    *,
    fill: str,
    weight: int = 400,
    family: str = "sans",
    italic: bool = False,
    anchor: str = "start",
    max_lines: int | None = None,
) -> float:
    """Draw wrapped text from ``top`` and return the top of the next line."""
    y = top
    for line in wrap(text, max(w, 20.0), size, family, weight, max_lines):
        c.text(
            x, y + size * 0.92, line,
            size=size, fill=fill, weight=weight, family=family, italic=italic, anchor=anchor,
        )  # fmt: skip
        y += size * PITCH
    return y


def _lines_at(
    c: Canvas, x: float, top: float, lines: Sequence[Line], size: float, fill: str
) -> float:
    """Draw lines that may hold notation from ``top``, as :func:`_text` does. Return the next top.

    A line of words takes ``size * PITCH``. Taller or deeper notation takes what it needs.
    """
    y = top
    for line in lines:
        lift = max(0.0, line.ascent - size * 0.92)
        line.draw(c, x, y + lift + size * 0.92, fill=fill)
        y += lift + max(size * PITCH, size * 0.92 + line.descent + 2.0)
    return y


def _note(
    c: Canvas, x: float, top: float, text: str, w: float, *, fill: str, max_lines: int | None = None
) -> float:
    """A note that may hold ``$…$`` notation. Without notation it is :func:`_text`."""
    if "$" not in text:
        return _text(c, x, top, text, w, fill=fill, max_lines=max_lines)
    lines = note_lines(text, max(w, 20.0), size=SMALL, max_lines=max_lines)
    return _lines_at(c, x, top, lines, SMALL, fill)


def _fit_dims(dims: Sequence[Dim], width: float, sized: bool) -> list[Dim]:
    """Shorten the names of chips that are wider than ``width``."""
    room = width - (SMALL + 3 + 11)
    out: list[Dim] = []
    for dim in dims:
        label = f"{dim.name} {dim.size_text}" if sized else dim.name
        if text_width(label, SMALL, "mono", 600) > room:
            tail = text_width(f" {dim.size_text}", SMALL, "mono", 600) if sized else 0.0
            dim = replace(dim, name=ellipsize(dim.name, max(room - tail, 20.0), SMALL, "mono", 600))
        out.append(dim)
    return out


def _dim_of(model: SemanticModel, name: str) -> Dim:
    return next((d for d in model.dims if d.name == name), Dim(name=name))


def _names(model: SemanticModel, theme: Theme, names: Sequence[str]) -> list[Span]:
    spans: list[Span] = []
    for i, name in enumerate(names):
        if i:
            spans.append(Span(", ", fill=theme.colors.muted))
        spans.extend(dim_spans([_dim_of(model, name)], theme, sizes=False))
    return spans


def _change_lines(ctx: _Ctx, change: OpChange | None) -> list[list[Span]]:
    """One line for each move, removal and addition of an operation. Unknown says so."""
    if change is None:
        return []
    c, model, theme = ctx.theme.colors, ctx.model, ctx.theme
    if change.not_derived:
        return [[Span("not derived", fill=c.muted)]]
    if change.no_change:
        return [[Span("no change", fill=c.muted)]]
    lines: list[list[Span]] = []
    into_of: dict[str, list[str]] = {}
    for name, into in change.moved:
        into_of.setdefault(into, []).append(name)
    for into, names in into_of.items():
        end = _names(model, theme, [into]) if into != "1" else [Span("1", fill=c.ink)]
        tail = [Span(OVERLAP_TAIL, fill=c.muted)] if change.overlap and into != "1" else []
        lines.append([*_names(model, theme, names), Span(" → ", fill=c.muted), *end, *tail])
    if change.removed:
        lines.append([Span("− ", fill=c.muted), *_names(model, theme, change.removed)])
    if change.added:
        lines.append([Span("+ ", fill=c.muted), *_names(model, theme, change.added)])
    for dim, decider in change.by_data:
        lines.append(
            [
                Span("⊂ ", fill=c.muted),
                *_names(model, theme, [dim]),
                Span(f" by {decider}", fill=c.muted),
            ]
        )
    if change.broadcast:
        lines.append([Span("broadcast ", fill=c.muted), *_names(model, theme, change.broadcast)])
    if change.couples:
        lines.append([Span("couples ", fill=c.muted), *_names(model, theme, change.couples)])
    return lines


def _port_width(ports: Sequence[str]) -> float:
    """Room for the port names of the arrows into the core: the widest whole name, at most 100."""
    names = [t for p in ports for t in p.split(" / ")]
    return min(100.0, max((text_width(t, SMALL) for t in names), default=0.0))


def _port_lines(port: str, width: float) -> list[str]:
    """Lines of a port name. A name is never broken, it is shortened when it is too wide."""
    lines: list[str] = []
    cur = ""
    for name in port.split(" / "):
        name = ellipsize(name, width, SMALL)
        joined = f"{cur} / {name}" if cur else name
        if cur and text_width(joined, SMALL) > width:
            lines.append(cur)
            cur = name
        else:
            cur = joined
    if cur:
        lines.append(cur)
    return lines


def _width_of(line: Sequence[Span], size: float) -> float:
    return sum(text_width(s.text, size, "mono", s.weight or 400) for s in line)


def _break(line: list[Span], width: float, size: float) -> list[list[Span]]:
    """Split a line of spans after a comma when it is wider than ``width``."""
    if _width_of(line, size) <= width:
        return [line]
    out: list[list[Span]] = []
    cur: list[Span] = []
    for span in line:
        if cur and _width_of([*cur, span], size) > width and cur[-1].text.strip() == ",":
            out.append(cur)
            cur = [Span("  ")]
        cur.append(span)
    out.append(cur)
    fixed: list[list[Span]] = []
    for ln in out:  # a single span may still be too wide: shorten the longest
        for _ in range(8):
            over = _width_of(ln, size) - width
            if over <= 0:
                break
            k = max(range(len(ln)), key=lambda i: len(ln[i].text))
            room = text_width(ln[k].text, size, "mono", ln[k].weight or 400) - over - 1
            short = replace(ln[k], text=ellipsize(ln[k].text, room, size, "mono"))
            ln = [*ln[:k], short, *ln[k + 1 :]]
        fixed.append(ln)
    return fixed


def _span_lines(
    c: Canvas, x: float, top: float, lines: list[list[Span]], width: float, fill: str
) -> float:
    y = top
    for line in lines:
        for part in _break(line, width, SMALL):
            c.text(x, y + SMALL * 0.92, part, size=SMALL, fill=fill, family="mono")
            y += SMALL * PITCH
    return y


def _heading(c: Canvas, x: float, top: float, word: str, theme: Theme) -> None:
    c.text(
        x, top + SMALL, word.upper(),
        size=SMALL, fill=theme.colors.muted, weight=700, letter_spacing=0.08,
    )  # fmt: skip


# ---------------------------------------------------------------------------- painter


@dataclass
class _BGeom:
    """Where the parts of a block of the core are, relative to its top."""

    h: float
    cy: float  # where arrows meet the block
    top: float  # y of the top of its symbol or glyph
    bot: float
    members: dict[str, float] = field(default_factory=dict)


@dataclass
class _UGeom:
    h: float
    anchor: float  # y of the arrow that leaves the unit
    members: dict[str, float] = field(default_factory=dict)  # card centre of each node
    member_x: float = 0.0  # left edge of the cards


@dataclass
class _SGeom:
    """A stage box. ``ports`` maps a node id to (cy, top, bottom) relative to the box top."""

    h: float = 0.0
    ports: dict[str, tuple[float, float, float]] = field(default_factory=dict)


@dataclass
class _Col:
    """One column of a stage box: its left edge, width, spine and text area."""

    x: float
    w: float
    spine: float
    tx: float = 0.0
    tw: float = 0.0


class _Painter:
    """Draws nodes. Each method draws into a canvas and returns the height or the geometry."""

    def __init__(self, ctx: _Ctx) -> None:
        self.ctx = ctx
        self.c = ctx.theme.colors
        self.notes: dict[str, list[str]] = {}

    # ---- data

    def chips(self, g: Canvas, node: NodeView, x: float, top: float, w: float) -> float:
        """Draw the chips of a node. Return the y below them. Nothing for empty dims."""
        ctx = self.ctx
        dims = node.dims
        if dims is None:
            g.rect(x, top, 24, SMALL + 8, fill=self.c.card, stroke=self.c.muted, sw=1.1, rx=3,
                   dash="3 2")  # fmt: skip
            g.text(x + 12, top + SMALL + 2, "?", size=SMALL, fill=self.c.muted, weight=700,
                   anchor="middle")  # fmt: skip
            return top + SMALL + 8
        if not dims:
            return top
        fitted = _fit_dims(dims, w, ctx.sized)
        dim_chips(g, x, top + SMALL + 2, fitted, ctx.theme, w, size=ctx.sized)
        return top + chips_height(fitted, w, size=ctx.sized) - 5

    def _mark(self, node: NodeView) -> bool:
        return self.ctx.model.inspecting and node.bound is not None

    def _node_glyph(
        self, g: Canvas, node: NodeView, x: float, y: float, w: float, h: float
    ) -> None:
        if node.is_data:
            g.glyph(node.glyph or "tensor", x, y, w, h, dims=node.dims)
        elif node.is_external:
            external_box(g, Box(x + w / 2 - 13, y + h / 2 - 10, 26, 20), self.ctx.theme)
        else:
            op_symbol(g, x + w / 2, y + h / 2, node.symbol, self.ctx.theme, r=11)

    def _icon(self, node: NodeView) -> Icon | None:
        """The icon of a data or external node, or ``None``. Operations keep their symbol."""
        return node_icon(self.ctx.icons, node, self.ctx.model.spec)

    def card_body(
        self, g: Canvas, node: NodeView, x: float, top: float, w: float, default: bool
    ) -> float:
        """A node as a card: glyph on the left, name and chips on the right.

        An icon stands left of the name. On a data node it replaces the glyph and its room.
        """
        gw, gh, pad = 40.0, 30.0, 8.0
        icon = self._icon(node)
        lead = icon_room(icon, self.ctx.theme)
        bare = icon is not None and node.is_data
        if bare:
            tx, gh = x + pad, 0.0
        else:
            self._node_glyph(g, node, x + pad, top + pad, gw, gh)
            tx = x + pad + gw + 8
        room = x + w - pad - tx
        if self._mark(node):
            status_mark(g, x + w - 12, top + 12, node.status or "unknown", self.ctx.theme, r=6)
            room -= 12
        header_icon(g, icon, tx, top + pad - 1 + LABEL * 0.92, self.ctx.theme)
        y = _text(
            g, tx + lead, top + pad - 1, node.short, room - lead, LABEL, fill=self.c.ink, weight=600
        )
        if default:
            default_tag(g, tx, y + 1, self.ctx.theme, left=True)
            y += SMALL + 9
        if node.is_data:
            bottom = self.chips(g, node, tx, y + 3, room)
            y = max(y, bottom + 3)
            maker = self.ctx.made_by.get(node.id)
            if maker is not None:
                words = f"made by {maker.short}, also in this flow"
                y = _text(g, tx, y + 2, words, room, SMALL, fill=self.c.muted, italic=True)
        return max(top + gh + 2 * pad, y + pad - 2) - top

    def card(
        self, c: Canvas, node: NodeView, x: float, top: float, w: float, *, default: bool = False
    ) -> float:
        """Draw a node card in its own node group. Return its height."""
        h = self.card_body(Group(), node, x, top, w, default)
        g = c.group(node=node.id, role="node", title=node.label)
        unknown = node.is_data and node.dims is None
        data_box(g, Box(x, top, w, h), self.ctx.theme, unknown=unknown)
        self.card_body(g, node, x, top, w, default)
        return h

    def data_row(
        self, g: Canvas, node: NodeView, gx: float, top: float, tx: float, tw: float,
        gw: float = 26.0, gh: float = 20.0,
    ) -> float:  # fmt: skip
        """A small data node: glyph, name and chips. Return the y below."""
        icon = self._icon(node)
        if icon is None:
            g.glyph(node.glyph or "tensor", gx, top, gw, gh, dims=node.dims)
        else:  # design: open. The icon takes the glyph's place on the spine, on the name's line
            header_icon(g, icon, gx + (gw - ICON_SIZE) / 2, top + 1 + LABEL * 0.92, self.ctx.theme)
        room = tw
        if self._mark(node):
            status_mark(g, tx + 6, top + 8, node.status or "unknown", self.ctx.theme, r=6)
            tx, room = tx + 15, room - 15
        y = _text(g, tx, top + 1, node.short, room, LABEL, fill=self.c.ink, weight=600)
        if node.is_data:
            y = max(y, self.chips(g, node, tx, y + 2, room) + 1)
        return max(y, top + gh)

    # ---- operations

    def change_lines(self, node: NodeView) -> list[list[Span]]:
        return _change_lines(self.ctx, self.ctx.changes.get(node.id))

    def op_row(
        self,
        g: Canvas,
        node: NodeView,
        spine: float,
        tx: float,
        top: float,
        tw: float,
        *,
        notes: Sequence[str] = (),
        room: float = 0.0,
    ) -> tuple[float, float]:
        """An operation inside the core. Return (bottom, centre of the symbol)."""
        ctx, c = self.ctx, self.c
        cy = top + 12
        mark = symbol_mark(node.symbol, r=11)
        below = not node.is_external and mark.width > ctx.sym_w  # the label goes below the pill
        if node.is_external:
            external_box(g, Box(spine - 13, cy - 10, 26, 20), ctx.theme)
        else:
            sx = spine - ctx.sym_w / 2 + mark.half if below else spine
            op_symbol(g, sx, cy, node.symbol, ctx.theme, r=11)
        name = node.label if ctx.full else node.short
        first = cy + 15 if below else top
        lead = header_icon(g, self._icon(node), tx, first + LABEL * 0.92, ctx.theme)
        y = _text(g, tx + lead, first, name, tw - room - lead, LABEL, fill=c.ink, weight=600)
        spec = node.spec
        if ctx.full:
            if node.is_external:
                system = getattr(spec, "system", None)
                text = f"external · {system}" if system else "external code"
                y = _text(g, tx, y, text, tw, fill=c.muted, italic=True)
            elif getattr(spec, "op", None):
                y = _text(g, tx, y, str(spec.op), tw, fill=c.muted)  # type: ignore[union-attr]
            for note in spec.notes:  # every note, at most three lines each
                y = _note(g, tx, y + 1, note, tw, fill=c.muted, max_lines=3)
            rows = formula_rows(spec, tw, words_size=12.5, italic=True)
            if rows:
                y = _lines_at(g, tx, y + 2, rows, 12.5, c.ink)
        for line in notes:
            y = _text(g, tx, y + 1, line, tw, fill=c.muted, italic=True)
        lines = self.change_lines(node)  # "no change" is said wherever the change is known
        if lines:
            y = _span_lines(g, tx, y + 2, lines, tw, c.ink)
        return max(y + 2, top + 26), cy

    def small_op(
        self, g: Canvas, node: NodeView, spine: float, tx: float, top: float, tw: float,
        *, changes: bool = False, default: bool = False,
    ) -> tuple[float, float]:  # fmt: skip
        """An operation inside a small stage box. Return (bottom, centre of the symbol)."""
        c = self.c
        cy = top + 10
        mark = symbol_mark(node.symbol, r=9.5)
        room = 2 * (tx - spine) - 4  # the widest mark that keeps clear of the label
        below = not node.is_external and mark.width > room  # the label goes below the pill
        if node.is_external:
            external_box(g, Box(spine - 12, cy - 9, 24, 18), self.ctx.theme)
        else:
            sx = spine - mark.r + mark.half if below else spine
            op_symbol(g, sx, cy, node.symbol, self.ctx.theme, r=9.5)
        first = cy + 13 if below else top - 1
        lead = header_icon(g, self._icon(node), tx, first + LABEL * 0.92, self.ctx.theme)
        y = _text(g, tx + lead, first, node.short, tw - lead, LABEL, fill=c.ink,
                  weight=600)  # fmt: skip
        lines = self.change_lines(node)
        if not changes:  # a compact feeding stage only says when a change is not derived
            lines = [ln for ln in lines if "".join(x.text for x in ln) == "not derived"]
        if lines:
            y = _span_lines(g, tx, y + 1, lines, tw, c.ink)
        if changes and self.ctx.full:  # a stage that follows says all its notes
            for note in node.spec.notes:
                y = _note(g, tx, y + 1, note, tw, fill=c.muted, max_lines=3)
        for line in ("default",) if default else ():
            y = _text(g, tx, y + 1, line, tw, fill=c.muted, italic=True)
        for line in self.notes.get(node.id, ()):
            y = _text(g, tx, y + 1, line, tw, fill=c.muted, italic=True)
        return max(y + 1, top + 21), cy

    # ---- blocks of the core

    def block(
        self, c: Canvas, blk: _Block, x: float, top: float, w: float, notes: dict[str, list[str]]
    ) -> _BGeom:
        """Draw one block of the core. ``x`` and ``w`` are those of the core box."""
        ctx = self.ctx
        spine = x + CORE_LPAD + ctx.sym_w / 2
        tx = x + CORE_LPAD + ctx.sym_w + 10
        tw = x + w - PAD - tx
        if blk.kind == "alt":
            return self._alt(c, blk, x, top, w, spine, tx, tw, notes)
        node = blk.nodes[0]
        g = c.group(node=node.id, role="node", title=node.label)
        if blk.kind == "op":
            bottom, cy = self.op_row(g, node, spine, tx, top, tw, notes=notes.get(node.id, ()))
            return _BGeom(bottom - top, cy - top, cy - top - 11, cy - top + 11, {node.id: cy - top})
        bottom = self.data_row(g, node, spine - 13, top, tx - 4, tw + 4)
        notes_of = getattr(node.spec, "notes", None)
        if self.ctx.full and notes_of:  # a data node of the core says its first note
            bottom = _note(
                g, tx - 4, bottom + 1, notes_of[0], tw + 4, fill=self.c.muted, max_lines=3
            )
        return _BGeom(bottom - top, 10, 0, 20, {node.id: 10})

    def _alt(
        self, c: Canvas, blk: _Block, x: float, top: float, w: float, spine: float, tx: float,
        tw: float, notes: dict[str, list[str]],
    ) -> _BGeom:  # fmt: skip
        assert blk.group is not None
        ctx = self.ctx
        group = blk.group

        def members(cv: Canvas) -> tuple[float, dict[str, float]]:
            y = top + 28
            cys: dict[str, float] = {}
            for k, node in enumerate(blk.nodes):
                if k:
                    or_separator(cv, y + 3, x + 18, x + w - 18, ctx.theme, horizontal=True)
                    y += 12
                g = cv.group(node=node.id, role="node", title=node.label)
                is_default = node.id == group.declared_default
                bottom, cy = self.op_row(
                    g, node, spine, tx, y, tw - 8, notes=notes.get(node.id, ()),
                    room=58.0 if is_default else 0.0,
                )  # fmt: skip
                if is_default:
                    default_tag(g, x + w - 16, y, ctx.theme)
                cys[node.id] = cy - top
                y = bottom + 4
            return y + 4, cys

        bottom, cys = members(Group())
        label = ellipsize(group.title, w - 16 - 20 - text_width("one of · ", SMALL), SMALL)
        group_frame(c, Box(x + 8, top, w - 16, bottom - top), "one_of", ctx.theme, label=label)
        members(c)
        first = next(iter(cys.values()))
        return _BGeom(bottom - top, first, 0, bottom - top, cys)

    # ---- left column

    def unit(
        self, c: Canvas, unit: _Unit, x: float, top: float, w: float, *, real: bool = True
    ) -> _UGeom:
        """Draw a unit of the left column: one card, or a frame of alternative cards."""
        if unit.group is None:
            node = unit.nodes[0]
            h = self.card(c if real else Group(), node, x, top, w)
            return _UGeom(h, h / 2, {node.id: h / 2}, x)
        frame = unit.group

        def body(cv: Canvas) -> tuple[float, dict[str, float]]:
            y = top + 26
            cys: dict[str, float] = {}
            for k, node in enumerate(unit.nodes):
                if k:
                    or_separator(cv, y + 6, x + 18, x + w - 18, self.ctx.theme, horizontal=True)
                    y += 14
                h = self.card(cv, node, x + 8, y, w - 16, default=node.id == frame.declared_default)
                cys[node.id] = y + h / 2 - top
                y += h + 2
            return y + 6, cys

        bottom, cys = body(Group())
        if real:
            label = ellipsize(frame.title, w - 20 - text_width("one of · ", SMALL), SMALL)
            group_frame(c, Box(x, top, w, bottom - top), "one_of", self.ctx.theme, label=label)
            body(c)
        h = bottom - top
        return _UGeom(h, h / 2, cys, x + 8)

    # ---- stage boxes

    def head(self, c: Canvas, stage: GroupView, x: float, top: float, w: float) -> float:
        """Tag, title and sublabel of a stage. Return the y below. Sublabels are always drawn."""
        col = self.c
        tx = x + PAD
        if stage.tag:
            tag = ellipsize(stage.tag, 40, SMALL, "sans", 700)
            bw = max(22.0, text_width(tag, SMALL, "sans", 700) + 12)
            c.rect(x + PAD, top + PAD - 2, bw, 20, fill=col.ink, rx=4)
            c.text(x + PAD + bw / 2, top + PAD + 12, tag, size=SMALL, fill=col.canvas, weight=700,
                   anchor="middle")  # fmt: skip
            tx = x + PAD + bw + 8
        room = x + w - PAD - tx
        y = _text(
            c, tx, top + PAD - 1, stage.title, room, SIZE["heading"], fill=col.ink, weight=600
        )
        if stage.sublabel:
            y = _text(c, tx, y, stage.sublabel, room, fill=col.muted, family="mono")
        return max(y, top + PAD + 22) + 6

    def stage_box(
        self,
        c: Canvas,
        stage: GroupView,
        items: list[NodeView],
        x: float,
        top: float,
        w: float,
        *,
        feed: bool,
        kind: str,
        connect: Any = None,
    ) -> _SGeom:
        """A compact box for a stage: the head, then its nodes in the order given.

        ``feed`` boxes show no changes. ``connect(a, b, points)`` is called for every pair
        of neighbours in a feed box, to let the caller draw the arrow between them.
        """
        col = self.c
        head_h = self.head(Group(), stage, x, top, w) - top

        ops = [n for n in items if _is_step(n)]
        heads: dict[str, str] = {}
        if not feed:
            items = self.reads_then_writes(items, heads)
        two = not feed and w >= 400 and bool(ops) and len(ops) < len(items)
        columns = [ops, [n for n in items if not _is_step(n)]] if two else [items]
        sym = max([24.0] + [_symbol_width(n.symbol) for n in ops if n.is_op])

        def content(cv: Canvas, real: bool) -> _SGeom:
            geom = _SGeom()
            bottom_all = top + head_h
            for k, members in enumerate(columns):
                cx0, cw = x + k * w / 2, (w / 2 if two else w)
                width = sym if ((members and members[0].is_op) or members is items) else 24.0
                col_box = _Col(cx0, cw, cx0 + PAD + width / 2)
                col_box.tx = col_box.spine + width / 2 + 8
                col_box.tw = cx0 + cw - PAD - col_box.tx
                y = self.box_column(
                    cv, members, col_box, top + head_h, top, geom,
                    feed=feed, real=real, connect=connect, heads=heads,
                )  # fmt: skip
                bottom_all = max(bottom_all, y)
            geom.h = bottom_all - top - (8 if feed else 0) + (2 if not feed else 0)
            return geom

        geom = content(Group(), False)
        g = c.group(role="group", data={"kind": kind, "stage": stage.id})
        g.rect(x, top, w, geom.h, fill=col.faint, fill_opacity=0.55, rx=6)
        g.rect(x, top, w, geom.h, stroke=col.hair, sw=1, rx=6)
        self.head(g, stage, x, top, w)
        if two:
            g.line(x + w / 2, top + head_h, x + w / 2, top + geom.h - 8, stroke=col.hair, sw=1)
        content(c, True)
        return geom

    def reads_then_writes(self, items: list[NodeView], heads: dict[str, str]) -> list[NodeView]:
        """Order the data of a box: what the box reads, then what it writes, each with a subhead."""
        steps = [n for n in items if _is_step(n)]
        data = [n for n in items if not _is_step(n)]
        ids = {n.id for n in steps}
        written = {e.target for e in self.ctx.model.edges if e.kind == "data" and e.source in ids}
        reads = [n for n in data if n.id not in written]
        writes = [n for n in data if n.id in written]
        if not reads or not writes:
            return items
        heads[reads[0].id] = "reads"
        heads[writes[0].id] = "writes"
        return [*steps, *reads, *writes]

    def box_column(
        self,
        cv: Canvas,
        members: Sequence[NodeView],
        col: _Col,
        y: float,
        top: float,
        geom: _SGeom,
        *,
        feed: bool,
        real: bool,
        connect: Any,
        heads: dict[str, str] | None = None,
    ) -> float:
        """Draw the nodes of one column of a stage box. Return the y below them."""
        heads = heads or {}
        prev: list[tuple[str, float]] = []
        theme = self.ctx.theme

        def put(
            canvas: Canvas,
            node: NodeView,
            y0: float,
            drawn: bool,
            default: bool = False,
            lead: bool = True,
        ) -> float:
            if lead and node.id in heads:
                _heading(canvas, col.x + PAD, y0, heads[node.id], theme)
                y0 += 17
            g = canvas.group(node=node.id, role="node", title=node.label)
            if _is_step(node):
                bottom, cy = self.small_op(
                    g, node, col.spine, col.tx, y0, col.tw, changes=not feed, default=default
                )
                t, b = cy - 10, cy + 10
            else:
                bottom = self.data_row(g, node, col.spine - 12, y0, col.tx, col.tw, 24.0, 18.0)
                if default:
                    default_tag(g, col.tx, bottom + 1, theme, left=True)
                    bottom += SMALL + 9
                cy, t, b = y0 + 9, y0, y0 + 18
            geom.ports[node.id] = (cy - top, t - top, b - top)
            if drawn and feed and prev and connect is not None:
                connect(prev[-1][0], node.id, [(col.spine, prev[-1][1]), (col.spine, t)])
            prev.append((node.id, b))
            return bottom + (16 if feed else 8)

        def body(
            canvas: Canvas, group: GroupView, nodes: list[NodeView], y0: float, drawn: bool
        ) -> float:
            yy = y0 + 22
            for i, node in enumerate(nodes):
                if i:
                    or_separator(
                        canvas, yy - 4, col.x + 14, col.x + col.w - 14, theme, horizontal=True
                    )
                    yy += 6
                yy = put(canvas, node, yy, drawn, node.id == group.declared_default, lead=False)
            return yy

        for group, nodes in _runs(members, self.ctx.alts):
            if group is None:
                y = put(cv, nodes[0], y, real)
                continue
            if nodes[0].id in heads:
                if real:
                    _heading(cv, col.x + PAD, y, heads[nodes[0].id], theme)
                y += 17
            end = body(Group(), group, nodes, y, False)
            room = col.w - 12 - 20 - text_width("one of · ", SMALL)
            box = Box(col.x + 6, y, col.w - 12, end - y - 4)
            group_frame(cv, box, "one_of", theme, label=ellipsize(group.title, room, SMALL))
            y = body(cv, group, nodes, y, real) + 2
        return y


def _runs(
    nodes: Sequence[NodeView], alts: dict[str, GroupView]
) -> list[tuple[GroupView | None, list[NodeView]]]:
    """Split nodes into runs. Neighbouring operations of one ``one_of`` group form a run."""
    runs: list[tuple[GroupView | None, list[NodeView]]] = []
    for node in nodes:
        group = alts.get(node.id)
        if group is not None and runs and runs[-1][0] is group:
            runs[-1][1].append(node)
        else:
            runs.append((group, [node]))
    out: list[tuple[GroupView | None, list[NodeView]]] = []
    for g, ns in runs:
        if g is not None and len(ns) > 1:
            out.append((g, ns))
        else:
            out.extend((None, [n]) for n in ns)
    return out


# ---------------------------------------------------------------------------- arrows


def _alternatives(model: SemanticModel) -> dict[str, GroupView]:
    """The ``one_of`` group of each node that has alternatives."""
    out: dict[str, GroupView] = {}
    for g in model.groups:
        if g.kind == "one_of" and len(g.members) > 1:
            for m in g.members:
                out.setdefault(m, g)
    return out


def _symbol_width(symbol: str) -> float:
    """Width that a symbol takes in the symbol column. A wider pill puts its label below."""
    return min(op_symbol_width(symbol, r=11), SYMBOL_COLUMN)


@dataclass
class _Route:
    """One arrow between two columns, with its two ends and its lane."""

    source: str
    target: str
    keys: tuple[str, ...]
    ys: float
    ye: float
    port: str = ""
    rank: int = -1
    group: str | None = None
    out: int | None = None  # index of the entry of the right column it leads to
    unit: int | None = None


@dataclass
class _Geo:
    """Every measure of the wide figure."""

    core_x: float = 0.0
    core_w: float = CORE_W
    core_top: float = 0.0
    core_h: float = 0.0
    chain_x: float = MARGIN
    unit_x: float = MARGIN
    out_x: float = 0.0
    sym_cx: float = 0.0
    text_x: float = 0.0
    text_w: float = 0.0
    total: float = 0.0
    bottom: float = 0.0
    lane0_left: float = 0.0
    lane0_right: float = 0.0
    lane0_chain: float = 0.0
    port_w: float = 0.0
    pos: list[float] = field(default_factory=list)
    bgeo: list[_BGeom] = field(default_factory=list)
    ugeo: list[_UGeom] = field(default_factory=list)
    sgeo: list[_SGeom] = field(default_factory=list)
    unit_top: list[float] = field(default_factory=list)
    chain_top: dict[int, float] = field(default_factory=dict)
    out_top: list[float] = field(default_factory=list)
    out_h: list[float] = field(default_factory=list)
    out_card_h: list[float] = field(default_factory=list)
    left: list[_Route] = field(default_factory=list)
    side: list[_Route] = field(default_factory=list)  # from the left column to a later stage
    right: list[_Route] = field(default_factory=list)
    feed: list[_Route] = field(default_factory=list)
    clinks: list[_Route] = field(default_factory=list)
    top_x: list[float] = field(default_factory=list)
    top_w: float = 0.0
    top_h: list[float] = field(default_factory=list)
    top_y: float = 0.0
    entry_x: float = 0.0


THEN_GAP = 46.0
CAPTION_H = 24.0  # the line with the tag and title of the absorbed stage
CHAIN_GAP = 26.0  # between two boxes of one run of earlier stages
SIDE_END = 1.0e6  # the end of an arrow to a later stage is not known before the stage is placed


class _Figure:
    """Lays out and draws the areas of one figure."""

    def __init__(self, model: SemanticModel, plan: _Plan, ctx: _Ctx, scene: Scene) -> None:
        self.model, self.plan, self.ctx, self.scene = model, plan, ctx, scene
        self.p = _Painter(ctx)
        self.p.notes = plan.after_notes
        self.theme = ctx.theme
        self.col = ctx.theme.colors
        self.cards: dict[str, Box] = {}  # where the cards of the right column are

    # ------------------------------------------------------------ arrows

    def arrow(
        self,
        pts: Sequence[Pt],
        source: str,
        target: str,
        keys: Sequence[str],
        *,
        group: str | None = None,
        head: float = 7.0,
        canvas: Canvas | None = None,
    ) -> None:
        data = {"source": source, "target": target, "edges": ",".join(keys)}
        if group:
            data["group"] = group
        g = (canvas or self.scene).group(role="edge", data=data)
        g.title = f"{source} to {target}"
        if len(_clean(pts)) < 2:
            return
        d, tip, angle = _rounded(pts, head)
        g.path(d, stroke=self.col.edge, sw=1.25)
        g.arrow_head(tip[0], tip[1], angle, fill=self.col.edge, size=head)

    def route(self, r: _Route, xs: float, xe: float, lanes: float) -> list[Pt]:
        """Points of an arrow from (xs, ys) to (xe, ye) with its vertical run at a lane."""
        if r.rank < 0:
            return [(xs, r.ys), (xe, r.ys)]
        x = lanes + r.rank * LANE
        return [(xs, r.ys), (x, r.ys), (x, r.ye), (xe, r.ye)]

    # ------------------------------------------------------------ measures

    def run_of(self, geo: _Geo, k: int) -> tuple[list[int], dict[int, float]]:
        """The boxes of one run of the column (stage by stage) and the offset of each."""
        chains = self.plan.chains
        run = [i for i, c in enumerate(chains) if c.first == chains[k].first]
        offs: dict[int, float] = {}
        y = 0.0
        for i in run:
            offs[i] = y
            y += geo.sgeo[i].h + CHAIN_GAP
        return run, offs

    def chain_items(self, chain: _Chain) -> list[NodeView]:
        return list(chain.nodes)

    def out_text(self, o: _Out, width: float) -> tuple[list[str], list[list[Span]]]:
        assert o.op is not None
        label = wrap(o.op.short, width, LABEL, "sans", 600)
        return label, self.p.change_lines(o.op)

    def geometry(self, core_w: float, y0: float) -> _Geo:
        plan, p, ctx = self.plan, self.p, self.ctx
        geo = _Geo(core_w=core_w)
        nb = len(plan.blocks)
        geo.bgeo = [p.block(Group(), b, 0.0, 0.0, core_w, plan.after_notes) for b in plan.blocks]
        head_h = p.head(Group(), plan.core, 0.0, 0.0, core_w) + 4 if plan.core else 0.0
        if plan.tops:
            geo.top_w = TOP_W if len(plan.tops) <= 3 else 132.0
            geo.top_h = [p.card(Group(), n, 0.0, 0.0, geo.top_w) for n, _ in plan.tops]
            geo.top_y = y0 + HEAD_H
            geo.core_top = geo.top_y + max(geo.top_h) + TOP_GAP
        else:
            geo.core_top = y0
        floor = geo.core_top + HEAD_H + 2
        floor_out = floor + (CAPTION_H if plan.absorbed is not None else 0.0)
        geo.ugeo = [p.unit(Group(), u, 0.0, 0.0, UNIT_W, real=False) for u in plan.units]
        geo.sgeo = [
            p.stage_box(Group(), ch.stage, self.chain_items(ch), 0.0, 0.0, CHAIN_W, feed=True,
                        kind="feed")
            for ch in plan.chains
        ]  # fmt: skip
        fan = plan.absorbed is not None
        text_w = 0.0
        if fan:
            wide = 0.0
            for o in plan.outs:
                label, lines = self.out_text(o, 400.0)
                wide = max(wide, max([text_width(s, LABEL, "sans", 600) for s in label] or [0.0]))
                wide = max(wide, *[_width_of(ln, SMALL) for ln in lines], 0.0)
            text_w = min(max(wide, 70.0), 132.0)
        geo.text_w = text_w
        geo.out_card_h = [p.card(Group(), o.node, 0.0, 0.0, OUT_W) for o in plan.outs]
        geo.out_h = list(geo.out_card_h)
        if fan:
            for i, o in enumerate(plan.outs):
                label, lines = self.out_text(o, text_w)
                above = len(label) * LABEL * PITCH
                below = sum(len(_break(ln, text_w, SMALL)) for ln in lines) * SMALL * PITCH
                geo.out_h[i] = max(geo.out_card_h[i], 2 * max(above, below) + 14)

        def positions(extra: list[float]) -> list[float]:
            out: list[float] = []
            y = head_h
            for i in range(nb):
                y += extra[i]
                out.append(y)
                y += geo.bgeo[i].h + ROW_GAP
            return out

        extra = [0.0] * nb
        pos = positions(extra)
        atts: list[tuple[int, int, str, int]] = []
        for ui, u in enumerate(plan.units):
            if u.links:
                atts.append((u.links[0][0], ui, "L", ui))
        if not fan:
            atts.extend((o.block, 1000 + oi, "R", oi) for oi, o in enumerate(plan.outs))
        atts.sort()
        geo.unit_top = [0.0] * len(plan.units)
        geo.out_top = [0.0] * len(plan.outs)
        prev_u = prev_c = floor - STACK_GAP
        prev_o = floor_out - STACK_GAP
        aligned: set[int] = set()
        for b, _, side, i in atts:
            cy = geo.core_top + pos[b] + geo.bgeo[b].cy
            if side == "L":
                u, ug = plan.units[i], geo.ugeo[i]
                desired = cy - ug.anchor
                lo = max(prev_u + STACK_GAP, floor)
                shift = 0.0
                new_chain = u.chain is not None and u.chain not in geo.chain_top and bool(u.feeds)
                if new_chain and u.chain is not None:
                    sg = geo.sgeo[u.chain]
                    op, member, _k = u.feeds[0]
                    shift = ug.members[member] - sg.ports[op][0]
                top = max(desired, lo)
                if b not in aligned and top > desired + 0.5:
                    extra[b] += top - desired
                    pos = positions(extra)
                aligned.add(b)
                geo.unit_top[i] = top
                prev_u = top + ug.h
                if new_chain and u.chain is not None:
                    run, offs = self.run_of(geo, u.chain)
                    ct = max(top + shift - offs[u.chain], prev_c + STACK_GAP, floor)
                    for k in run:
                        geo.chain_top[k] = ct + offs[k]
                    prev_c = ct + offs[run[-1]] + geo.sgeo[run[-1]].h
            else:
                h = geo.out_h[i]
                desired = cy - h / 2
                top = max(desired, prev_o + STACK_GAP, floor_out)
                if b not in aligned and top > desired + 0.5:
                    extra[b] += top - desired
                    pos = positions(extra)
                aligned.add(b)
                geo.out_top[i] = top
                prev_o = top + h
        if fan:
            y = floor_out
            for i in range(len(plan.outs)):
                geo.out_top[i] = y
                y += geo.out_h[i] + STACK_GAP
        geo.pos = pos
        core_h = (pos[-1] + geo.bgeo[-1].h + PAD) if nb else head_h + PAD
        if fan and plan.outs:
            core_h = max(core_h, geo.out_top[-1] + geo.out_h[-1] - geo.core_top + PAD)
        geo.core_h = core_h
        self.routes(geo)
        self.columns(geo)
        geo.bottom = max(
            geo.core_top + core_h,
            max((geo.unit_top[i] + geo.ugeo[i].h for i in range(len(plan.units))), default=0.0),
            max((geo.out_top[i] + geo.out_h[i] for i in range(len(plan.outs))), default=0.0),
            max((geo.chain_top[k] + geo.sgeo[k].h for k in geo.chain_top), default=0.0),
        )
        del ctx
        return geo

    def routes(self, geo: _Geo) -> None:
        """Both ends of every arrow between the columns and the core."""
        plan = self.plan
        # arrows that enter the core from the left: one per link of a unit
        ctx_ports = self.ctx.full
        into: dict[int, list[tuple[int, int]]] = {}
        for ui, u in enumerate(plan.units):
            for li, (b, _link) in enumerate(u.links):
                into.setdefault(b, []).append((ui, li))
        for ui, u in enumerate(plan.units):
            for li, (b, link) in enumerate(u.links):
                k = len(u.links) + len(u.side)
                ys = geo.unit_top[ui] + geo.ugeo[ui].anchor + (li - (k - 1) / 2) * 14
                refs = into[b]
                m, j = len(refs), refs.index((ui, li))
                cy = geo.core_top + geo.pos[b] + geo.bgeo[b].cy
                gap = (
                    40 if ctx_ports and any(plan.units[a].links[c][1].port for a, c in refs) else 14
                )
                ye = cy + (j - (m - 1) / 2) * gap
                if m == 1 and abs(ys - ye) < 10:
                    ye = ys
                src = u.group.id if u.group else u.nodes[0].id
                tgt = plan.core_id if plan.blocks[b].kind != "op" else plan.blocks[b].nodes[0].id
                if plan.blocks[b].kind == "alt":
                    tgt = plan.blocks[b].nodes[0].id
                geo.left.append(
                    _Route(
                        src,
                        tgt,
                        link.keys,
                        ys,
                        ye,
                        link.port,
                        group=u.group.id if u.group else None,
                        unit=ui,
                    )
                )
            k = len(u.links) + len(u.side)
            for sj, link in enumerate(u.side):
                ys = geo.unit_top[ui] + geo.ugeo[ui].anchor + (len(u.links) + sj - (k - 1) / 2) * 14
                src = u.group.id if u.group else u.nodes[0].id
                geo.side.append(
                    _Route(src, link.target, link.keys, ys, SIDE_END, link.port,
                           group=u.group.id if u.group else None, unit=ui)
                )  # fmt: skip
        busy = [y for r in geo.left for y in (r.ys, r.ye)]
        for r in geo.side:  # a side arrow keeps 12 px from the other arrows at its start
            half = geo.ugeo[r.unit or 0].h / 2 - 6
            base = r.ys
            for step in range(0, 40):
                shift = (step + 1) // 2 * 6 * (1 if step % 2 else -1)
                if abs(shift) <= half and all(abs(base + shift - y) >= 12 for y in busy):
                    r.ys = base + shift
                    break
            busy.append(r.ys)
        both = [*geo.left, *geo.side]
        ranks = _lane_ranks([(r.ys, r.ye) for r in both], same_side=False)
        for r, k in zip(both, ranks, strict=True):
            r.rank = k
        # arrows from the chains to the units
        for ui, u in enumerate(plan.units):
            if u.chain is None:
                continue
            for op, member, key in u.feeds:
                ys = geo.chain_top[u.chain] + geo.sgeo[u.chain].ports[op][0]
                ye = geo.unit_top[ui] + geo.ugeo[ui].members[member]
                geo.feed.append(_Route(op, member, (key,), ys, ye, unit=ui))
        arriving: dict[tuple[int, str], list[_Route]] = {}
        for r in geo.feed:
            arriving.setdefault((r.unit or 0, r.target), []).append(r)
        for rs in arriving.values():  # alternatives that make one node get an end each
            for k, r in enumerate(rs):
                r.ye += (k - (len(rs) - 1) / 2) * 14
        ranks = _lane_ranks([(r.ys, r.ye) for r in geo.feed], same_side=False)
        for r, k in zip(geo.feed, ranks, strict=True):
            r.rank = k
        # arrows between the boxes of the column of earlier stages, along its left edge
        for i, src, j, dst, key in plan.chain_links:
            if i in geo.chain_top and j in geo.chain_top:
                ys = geo.chain_top[i] + geo.sgeo[i].ports[src][0]
                ye = geo.chain_top[j] + geo.sgeo[j].ports[dst][0]
                geo.clinks.append(_Route(src, dst, (key,), ys, ye))
        ranks = _lane_ranks([(r.ys, r.ye) for r in geo.clinks], same_side=True)
        for r, k in zip(geo.clinks, ranks, strict=True):
            r.rank = k
        # arrows that leave the core to the right
        outs_of: dict[int, list[int]] = {}
        for oi, o in enumerate(plan.outs):
            outs_of.setdefault(o.block, []).append(oi)
        for oi, o in enumerate(plan.outs):
            same = outs_of[o.block]
            j, m = same.index(oi), len(same)
            cy = geo.core_top + geo.pos[o.block] + geo.bgeo[o.block].cy
            ys = cy + (j - (m - 1) / 2) * 14
            ye = geo.out_top[oi] + geo.out_h[oi] / 2
            if m == 1 and abs(ys - ye) < 10:
                ye = ys
            olink = o.link
            assert olink is not None
            geo.right.append(_Route(olink.source, olink.target, olink.keys, ys, ye, out=oi))
        ranks = _lane_ranks([(r.ys, r.ye) for r in geo.right], same_side=False)
        for r, k in zip(geo.right, ranks, strict=True):
            r.rank = k

    def columns(self, geo: _Geo) -> None:
        """The x positions of the columns and the width of the figure."""
        plan, ctx = self.plan, self.ctx
        n_links = max((r.rank for r in geo.clinks), default=-1) + 1
        x = max(MARGIN, 22.0 + LANE * (n_links - 1))
        geo.chain_x = x
        n_feed = max((r.rank for r in geo.feed), default=-1) + 1
        if plan.chains:
            geo.lane0_chain = x + CHAIN_W + 14
            x += CHAIN_W + 28 + LANE * max(n_feed - 1, 0)
        geo.unit_x = x
        if plan.units:
            n_left = max((r.rank for r in [*geo.left, *geo.side]), default=-1) + 1
            ports = [r.port for r in geo.left if r.port] if ctx.full else []
            geo.port_w = _port_width(ports)
            geo.lane0_left = x + UNIT_W + 14
            x += UNIT_W + 14 + LANE * max(n_left - 1, 0) + 22 + geo.port_w
        geo.core_x = x
        right = x + geo.core_w
        n_right = max((r.rank for r in geo.right), default=-1) + 1
        geo.lane0_right = right + 14
        if plan.outs and plan.absorbed is not None:
            lanes_end = right + 14 + LANE * max(n_right - 1, 0) + 14
            half = max([11.0] + [symbol_mark(o.op.symbol, r=11).half for o in plan.outs if o.op])
            geo.sym_cx = lanes_end + 1 + half
            geo.text_x = geo.sym_cx + half + 8
            geo.out_x = geo.text_x + geo.text_w + 12
        else:
            geo.out_x = right + 14 + LANE * max(n_right - 1, 0) + 26
        total = (geo.out_x + OUT_W) if plan.outs else right
        if plan.tops:
            row = len(plan.tops) * geo.top_w + (len(plan.tops) - 1) * 14
            x0 = max(MARGIN, geo.core_x + (geo.core_w - row) / 2)
            geo.top_x = [x0 + k * (geo.top_w + 14) for k in range(len(plan.tops))]
            total = max(total, x0 + row)
        if plan.entry is not None:
            geo.entry_x = total + 18
            total += 18
        geo.total = max(total + MARGIN, 720.0)

    # ------------------------------------------------------------ drawing

    def draw(self, geo: _Geo) -> None:
        """Draw the columns, the core and the arrows between them."""
        plan, p, scene = self.plan, self.p, self.scene
        theme = self.theme
        top = geo.core_top
        if plan.tops:
            _heading(scene, geo.top_x[0], geo.top_y - HEAD_H, "is set by", theme)
        if plan.units:
            _heading(scene, geo.unit_x, top, "goes in", theme)
        if plan.outs:
            _heading(scene, geo.out_x, top, "comes out", theme)
            self.absorbed_caption(scene, geo.out_x, top, OUT_W)
        self.core_box(geo, scene)
        # chains and units
        for k, chain in enumerate(plan.chains):
            if k in geo.chain_top:
                connect = self.connector(chain)
                items = self.chain_items(chain)
                p.stage_box(
                    scene, chain.stage, items, geo.chain_x, geo.chain_top[k], CHAIN_W,
                    feed=True, kind="feed", connect=connect,
                )  # fmt: skip
        for ui, u in enumerate(plan.units):
            p.unit(scene, u, geo.unit_x, geo.unit_top[ui], UNIT_W)
        for r in geo.clinks:
            lx = geo.chain_x - 8 - max(r.rank, 0) * LANE
            pts = [(geo.chain_x, r.ys), (lx, r.ys), (lx, r.ye), (geo.chain_x, r.ye)]
            self.arrow(pts, r.source, r.target, r.keys, head=6.0)
        for r in geo.feed:
            u = plan.units[r.unit or 0]
            xe = geo.unit_x + geo.ugeo[r.unit or 0].member_x
            self.arrow(self.route(r, geo.chain_x + CHAIN_W, xe, geo.lane0_chain),
                       r.source, r.target, r.keys)  # fmt: skip
            del u
        for r in geo.left:
            pts = self.route(r, geo.unit_x + UNIT_W, geo.core_x, geo.lane0_left)
            self.arrow(pts, r.source, r.target, r.keys, group=r.group)
            if r.port and self.ctx.full:
                self.port_label(r.port, geo.core_x - 10, r.ye, geo.port_w, self.scene)
        # top row
        for k, (node, link) in enumerate(plan.tops):
            x = geo.top_x[k]
            h = p.card(scene, node, x, geo.top_y, geo.top_w)
            cx = x + geo.top_w / 2
            self.arrow([(cx, geo.top_y + h), (cx, top)], link.source, link.target, link.keys)
            if link.port and self.ctx.full:
                y = (geo.top_y + h + top) / 2
                self.port_label(link.port, cx + _port_width([link.port]) / 2, y, 100.0, scene)
        self.right_column(geo)

    def absorbed_caption(self, cv: Canvas, x: float, top: float, width: float) -> None:
        """Name the stage whose operations sit on the arrows of the right column.

        The tag box and the title go on their own line under the heading.
        """
        stage = self.plan.absorbed
        if stage is None:
            return
        col = self.col
        y = top + HEAD_H - 2
        bw = -8.0
        if stage.tag:
            tag = ellipsize(stage.tag, 40, SMALL, "sans", 700)
            bw = max(18.0, text_width(tag, SMALL, "sans", 700) + 10)
            cv.rect(x, y, bw, 17, fill=col.ink, rx=3)
            cv.text(x + bw / 2, y + 12.5, tag, size=SMALL, fill=col.canvas, weight=700,
                    anchor="middle")  # fmt: skip
        title = ellipsize(stage.title, max(width - bw - 8, 40.0), SMALL, "sans", 600)
        cv.text(x + bw + 8, y + 12.5, title, size=SMALL, fill=col.ink, weight=600)

    def core_box(self, geo: _Geo, cv: Canvas) -> None:
        """The box of the core with its blocks and the short arrows between them."""
        plan, p, col = self.plan, self.p, self.col
        top = geo.core_top
        if plan.blocks or plan.core is not None:
            g = cv.group(role="group", data={"kind": "core", "stage": plan.core_id})
            g.rect(geo.core_x, top, geo.core_w, geo.core_h, fill=col.card, stroke=col.ink, sw=1.6,
                   rx=8)  # fmt: skip
            if plan.core is not None:
                p.head(g, plan.core, geo.core_x, top, geo.core_w)
        for b, blk in enumerate(plan.blocks):
            p.block(cv, blk, geo.core_x, top + geo.pos[b], geo.core_w, plan.after_notes)
        self.inner_arrows(geo, cv)

    def connector(self, chain: _Chain) -> Any:
        edges = {(e.source, e.target): e.key for e in self.model.edges if e.kind == "data"}

        def connect(a: str, b: str, pts: list[Pt]) -> None:
            key = edges.get((a, b))
            if key:
                self.arrow(pts, a, b, [key], head=6.0)

        return connect

    def port_label(self, port: str, x_right: float, y: float, width: float, cv: Canvas) -> None:
        """A port name on its own arrow: centred on the line, with a backing of the canvas."""
        lines = _port_lines(port, max(width, 40.0))
        h = len(lines) * SMALL * PITCH
        tw = max(text_width(ln, SMALL) for ln in lines)
        cv.rect(x_right - tw - 4, y - h / 2 - 1, tw + 8, h + 2, fill=self.col.canvas)
        for k, line in enumerate(lines):
            cv.text(
                x_right, y - h / 2 + k * SMALL * PITCH + SMALL * 0.92, line,
                size=SMALL, fill=self.col.muted, anchor="end",
            )  # fmt: skip

    def inner_arrows(self, geo: _Geo, cv: Canvas) -> None:
        plan, p = self.plan, self.p
        spine = geo.core_x + CORE_LPAD + self.ctx.sym_w / 2
        lanes = 0
        for a, b, keys in plan.inner:
            src = plan.blocks[a].nodes[0].id
            dst = plan.blocks[b].nodes[0].id
            ta, tb = geo.core_top + geo.pos[a], geo.core_top + geo.pos[b]
            if b == a + 1:
                pts = [(spine, ta + geo.bgeo[a].bot), (spine, tb + geo.bgeo[b].top)]
                self.arrow(pts, src, dst, keys, head=6.0, canvas=cv)
            elif lanes < 2:
                x = geo.core_x + 6 + 12 * lanes
                lanes += 1
                ya, yb = ta + geo.bgeo[a].cy, tb + geo.bgeo[b].cy
                xl = spine - 14
                self.arrow(
                    [(xl, ya), (x, ya), (x, yb), (xl, yb)], src, dst, keys, head=6.0, canvas=cv
                )
        for a, b, e in plan.control:
            if lanes >= 2:
                break
            x = geo.core_x + 6 + 12 * lanes
            lanes += 1
            ta, tb = geo.core_top + geo.pos[a], geo.core_top + geo.pos[b]
            ya, yb = ta + geo.bgeo[a].cy, tb + geo.bgeo[b].cy
            xl = spine - 14
            g = cv.group(
                role="edge",
                data={"source": e.source, "target": e.target, "edges": e.key},
            )
            assert e.dependency is not None
            dependency_edge(g, [(xl, ya), (x, ya), (x, yb), (xl, yb)], self.theme, e.dependency,
                            label=False)  # fmt: skip
        del p

    def right_column(self, geo: _Geo) -> None:
        plan, p, scene, col = self.plan, self.p, self.scene, self.col
        core_right = geo.core_x + geo.core_w
        for r in geo.right:
            oi = r.out or 0
            o = plan.outs[oi]
            top = geo.out_top[oi] + (geo.out_h[oi] - geo.out_card_h[oi]) / 2
            h = p.card(scene, o.node, geo.out_x, top, OUT_W)
            self.cards[o.node.id] = Box(geo.out_x, top, OUT_W, h)
            if o.op is None:
                pts = self.route(r, core_right, geo.out_x, geo.lane0_right)
                self.arrow(pts, r.source, r.target, r.keys)
                continue
            ye = geo.out_top[oi] + geo.out_h[oi] / 2
            r.ye = ye
            # the arrow runs to the symbol, and a second one from the symbol to the card
            half = symbol_mark(o.op.symbol, r=11).half
            first = list(self.route(r, core_right, geo.sym_cx, geo.lane0_right))
            first[-1] = (geo.sym_cx - half, first[-1][1])
            self.arrow(first, r.source, o.op.id, [o.link.keys[0]] if o.link else r.keys)
            g = scene.group(node=o.op.id, role="node", title=o.op.label)
            op_symbol(g, geo.sym_cx, ye, o.op.symbol, self.theme, r=11)
            label, lines = self.out_text(o, geo.text_w)
            y = ye - 5 - len(label) * LABEL * PITCH
            for text in label:
                g.text(geo.text_x, y + LABEL * 0.92, text, size=LABEL, fill=col.ink, weight=600)
                y += LABEL * PITCH
            _span_lines(g, geo.text_x, ye + 5, lines, geo.text_w, col.ink)
            keys2 = o.link2.keys if o.link2 else ()
            self.arrow([(geo.sym_cx + half, ye), (geo.out_x, ye)], o.op.id, o.node.id, keys2)
        del core_right

    # ------------------------------------------------------------ then and also

    def then_w(self, total: float, x0: float = MARGIN) -> float:
        inner = total - MARGIN - x0
        n = len(self.plan.later)
        if n > 2:
            return min(THEN_W, inner)
        return min(inner, 470.0 if n == 1 else (inner - THEN_GAP) / 2)

    def then(
        self,
        y: float,
        total: float,
        *,
        stacked: bool,
        entry: list[Pt] | None = None,
        x0: float = MARGIN,
        cv: Canvas | None = None,
    ) -> float:
        """Draw the stages that follow, as a chain of compact boxes. Return the y below."""
        plan, p = self.plan, self.p
        cv = cv if cv is not None else self.scene
        if not plan.later:
            return y
        inner = total - MARGIN - x0
        w = self.then_w(total, x0)
        _heading(cv, x0, y, "then", self.theme)
        items = [plan.then_items[g.id] for g in plan.later]
        geos = [
            p.stage_box(Group(), g, it, 0.0, 0.0, w, feed=False, kind="then")
            for g, it in zip(plan.later, items, strict=True)
        ]
        per_row = 1 if stacked else max(1, int((inner + THEN_GAP) // (w + THEN_GAP)))
        pos: list[tuple[float, float]] = []
        row_bottom: list[float] = []
        top = y + HEAD_H
        for start in range(0, len(geos), per_row):
            chunk = range(start, min(start + per_row, len(geos)))
            for col, _i in enumerate(chunk):
                pos.append((x0 + col * (w + THEN_GAP), top))
            row_bottom.append(top + max(geos[i].h for i in chunk))
            top = row_bottom[-1] + THEN_GAP
        for i, g in enumerate(plan.later):
            x, t = pos[i]
            p.stage_box(cv, g, items[i], x, t, w, feed=False, kind="then")
        if entry is not None and plan.entry is not None:
            bx, by = pos[0][0] + w / 2, pos[0][1]
            self.arrow(
                [*entry, (bx, by)], plan.entry.source, plan.entry.target, plan.entry.keys, canvas=cv
            )
        for i, link in enumerate(plan.sequence):
            if link is None:
                continue
            (xa, ta), (xb, tb) = pos[i], pos[i + 1]
            if ta == tb:
                ya = ta + 28
                self.arrow([(xa + w, ya), (xb, ya)], link.source, link.target, link.keys, canvas=cv)
            else:
                row = pos.index((xa, ta)) // per_row
                gap = row_bottom[row] + THEN_GAP / 2
                bottom = ta + geos[i].h
                self.arrow(
                    [(xa + w / 2, bottom), (xa + w / 2, gap), (xb + w / 2, gap), (xb + w / 2, tb)],
                    link.source, link.target, link.keys, canvas=cv,
                )  # fmt: skip
        self.then_pos = pos
        return row_bottom[-1]

    def also_cell(
        self,
        cv: Canvas,
        nodes: list[NodeView],
        group: GroupView | None,
        x: float,
        top: float,
        w: float,
    ) -> float:
        """One cell of the block "also in this flow": a node, or a frame of alternatives."""
        p, theme = self.p, self.theme

        def one(c: Canvas, node: NodeView, nx: float, y: float, nw: float, default: bool) -> float:
            g = c.group(node=node.id, role="node", title=node.label)
            if _is_step(node):
                return p.small_op(g, node, nx + 12, nx + 32, y, nw - 32, default=default)[0]
            bottom = p.data_row(g, node, nx, y, nx + 34, nw - 34)
            if default:
                default_tag(g, nx + 34, bottom + 1, theme, left=True)
                bottom += SMALL + 9
            return bottom

        if group is None:
            return one(cv, nodes[0], x, top, w, False)

        def body(c: Canvas) -> float:
            y = top + 24
            for k, node in enumerate(nodes):
                if k:
                    or_separator(c, y + 2, x + 14, x + w - 14, theme, horizontal=True)
                    y += 10
                y = one(c, node, x + 8, y, w - 16, node.id == group.declared_default) + 4
            return y

        end = body(Group())
        label = ellipsize(group.title, w - 20 - text_width("one of · ", SMALL), SMALL)
        group_frame(cv, Box(x, top, w, end - top), "one_of", theme, label=label)
        body(cv)
        return end

    def also(self, y: float, total: float, cv: Canvas | None = None) -> float:
        """Nodes that fit no other place, under the tag and title of their stage."""
        plan, col = self.plan, self.col
        scene = cv if cv is not None else self.scene
        if not plan.also:
            return y
        stages = _stages(self.model)
        inner = total - 2 * MARGIN
        _heading(scene, MARGIN, y, "also in this flow", self.theme)
        w = min(236.0, inner)
        per_row = max(1, int((inner + 16) // (w + 16)))
        top = y + HEAD_H
        sections: list[tuple[GroupView | None, list[NodeView]]] = []
        for g in [*stages, None]:
            nodes = [n for n in plan.also if _owner(stages, n.id) is g]
            if nodes:
                sections.append((g, nodes))
        for stage, nodes in sections:
            if stage is not None:
                if stage.tag:
                    tag = ellipsize(stage.tag, 40, SMALL, "sans", 700)
                    bw = max(18.0, text_width(tag, SMALL, "sans", 700) + 10)
                    scene.rect(MARGIN, top, bw, 17, fill=col.ink, rx=3)
                    scene.text(MARGIN + bw / 2, top + 12.5, tag, size=SMALL, fill=col.canvas,
                               weight=700, anchor="middle")  # fmt: skip
                else:
                    bw = -8.0
                title = ellipsize(stage.title, inner - bw - 12, SMALL, "sans", 600)
                scene.text(MARGIN + bw + 8, top + 12.5, title, size=SMALL, fill=col.ink,
                           weight=600)  # fmt: skip
                top += 24
            cells = _runs(nodes, self.ctx.alts)
            for start in range(0, len(cells), per_row):
                bottoms: list[float] = []
                for k, (group, members) in enumerate(cells[start : start + per_row]):
                    x = MARGIN + k * (w + 16)
                    bottoms.append(self.also_cell(scene, members, group, x, top, w))
                top = max(bottoms) + 12
            top += 4
        return top

    then_pos: list[tuple[float, float]] = []

    def side_arrows(self, geo: _Geo, bus: float) -> None:
        """Arrows from the left column down to the stages that follow the core."""
        plan = self.plan
        w = self.then_w(geo.total)
        index = {g.id: i for i, g in enumerate(plan.later)}
        entry_x = self.then_pos[0][0] + w / 2
        taken: list[float] = [entry_x]
        for r in geo.side:
            i = index[r.target]
            bx, by = self.then_pos[i]
            lx = geo.lane0_left + r.rank * LANE
            tx = min(max(lx, bx + 16), bx + w - 16)
            while any(abs(tx - t) < 14 for t in taken):
                tx += 14
            taken.append(tx)
            pts = [(geo.unit_x + UNIT_W, r.ys), (lx, r.ys), (lx, bus), (tx, bus), (tx, by)]
            self.arrow(pts, r.source, r.target, r.keys, group=r.group)

    # ------------------------------------------------------------ stacked figure

    def fan_text_w(self) -> float:
        """Width of the words that sit on the arrows of the right column."""
        wide = 0.0
        for o in self.plan.outs:
            label, lines = self.out_text(o, 400.0)
            wide = max(wide, max([text_width(s, LABEL, "sans", 600) for s in label] or [0.0]))
            wide = max(wide, *[_width_of(ln, SMALL) for ln in lines], 0.0)
        return min(max(wide, 70.0), 132.0)

    def strip_width(self) -> float:
        plan = self.plan
        n = len(plan.tops) + sum(len(u.links) + len(u.side) for u in plan.units) + len(plan.outs)
        n += len(plan.chain_links)
        port_w = self.narrow_port_w()
        return 0.0 if n == 0 else 16.0 + LANE * (n - 1) + (port_w + 16.0 if port_w else 0.0)

    def narrow_port_w(self) -> float:
        """Room for the port names on the last stretch of the arrows into the core."""
        if not self.ctx.full:
            return 0.0
        return _port_width(
            [link.port for u in self.plan.units for _b, link in u.links if link.port]
        )

    def narrow(
        self, y0: float, total: float, ranks: list[int] | None, cv: Canvas
    ) -> tuple[float, list[tuple[float, float]]]:
        """Stack the areas top to bottom. Arrows run down a strip of lanes on the left.

        With ``ranks`` None no arrow is drawn and the spans of the arrows are collected.
        A second pass draws them in their lanes.
        """
        plan, p = self.plan, self.p
        x0 = MARGIN + self.strip_width()
        w0 = total - MARGIN - x0
        spans: list[tuple[float, float]] = []
        port_w = self.narrow_port_w()
        room = port_w + 16.0 if port_w else 0.0

        def lane_arrow(
            ys: float, ye: float, x_from: float, x_to: float, source: str, target: str,
            keys: Sequence[str], group: str | None = None, lead: Pt | None = None,
            port: str = "",
        ) -> None:  # fmt: skip
            spans.append((ys, ye))
            if ranks is None:
                return
            lane = x0 - 10 - room - max(ranks[len(spans) - 1], 0) * LANE
            pts = [(x_from, ys), (lane, ys), (lane, ye), (x_to, ye)]
            if lead is not None:  # an output leaves from the bottom edge of the core
                pts.insert(0, lead)
            self.arrow(pts, source, target, keys, group=group, canvas=cv)
            if port and self.ctx.full:
                self.port_label(port, x_to - 8, ye, port_w, cv)

        y = y0
        top_ys: list[float] = []
        if plan.tops:
            _heading(cv, x0, y, "is set by", self.theme)
            y += HEAD_H
            for node, _link in plan.tops:
                h = p.card(cv, node, x0, y, min(TOP_W + 40, w0))
                top_ys.append(y + h / 2)
                y += h + 14
            y += 4
        units: list[tuple[int, float, _UGeom]] = []
        if plan.units:
            _heading(cv, x0, y, "goes in", self.theme)
            y += HEAD_H
            uw = min(w0, 460.0)
            done: set[int] = set()
            for ui, u in enumerate(plan.units):
                if u.chain is not None and u.chain not in done and u.feeds:
                    done.add(u.chain)
                    cw = min(w0, CHAIN_W + 70)
                    first = plan.chains[u.chain].first
                    run = [i for i, c in enumerate(plan.chains) if c.first == first]
                    tops_c: dict[int, float] = {}
                    sgs: dict[int, _SGeom] = {}
                    for i in run:
                        ch = plan.chains[i]
                        sgs[i] = p.stage_box(
                            cv, ch.stage, self.chain_items(ch), x0, y, cw, feed=True,
                            kind="feed", connect=self.connector(ch),
                        )  # fmt: skip
                        tops_c[i] = y
                        y += sgs[i].h + CHAIN_GAP
                    y -= CHAIN_GAP
                    for i, src, j, dst, key in plan.chain_links:
                        if i in tops_c and j in tops_c:
                            lane_arrow(
                                tops_c[i] + sgs[i].ports[src][0], tops_c[j] + sgs[j].ports[dst][0],
                                x0, x0, src, dst, [key],
                            )  # fmt: skip
                    sg = sgs[u.chain]
                    y_chain = tops_c[u.chain]
                    unit_top = y + 34
                    uw = max(uw, min(w0, cw + 14 + 12 * len(u.feeds) + 20))
                    for j, (op, member, key) in enumerate(u.feeds):
                        ys = y_chain + sg.ports[op][0]
                        lx = x0 + cw + 14 + j * LANE
                        if ranks is not None:
                            self.arrow(
                                [(x0 + cw, ys), (lx, ys), (lx, unit_top)], op, member, [key],
                                canvas=cv,
                            )  # fmt: skip
                    y = unit_top
                ug = p.unit(cv, u, x0, y, uw)
                units.append((ui, y, ug))
                y += ug.h + 18
        geo = _Geo(core_w=min(w0, 600.0), core_x=x0, core_top=y + 6)
        geo.bgeo = [
            p.block(Group(), b, 0.0, 0.0, geo.core_w, plan.after_notes) for b in plan.blocks
        ]
        head_h = p.head(Group(), plan.core, 0.0, 0.0, geo.core_w) + 4 if plan.core else 0.0
        cur = head_h
        for g in geo.bgeo:
            geo.pos.append(cur)
            cur += g.h + ROW_GAP
        geo.core_h = (cur - ROW_GAP + PAD) if geo.bgeo else head_h + PAD
        self.core_box(geo, cv)
        for k, (_node, link) in enumerate(plan.tops):
            lane_arrow(
                top_ys[k], geo.core_top + 8 + 12 * k, x0, x0, link.source, link.target, link.keys
            )
        into: dict[int, list[tuple[int, int]]] = {}
        for ui, u in enumerate(plan.units):
            for li, (b, _l) in enumerate(u.links):
                into.setdefault(b, []).append((ui, li))
        tops = {ui: (t, ug) for ui, t, ug in units}
        for ui, u in enumerate(plan.units):
            t, ug = tops[ui]
            for li, (b, link) in enumerate(u.links):
                refs = into[b]
                j, m = refs.index((ui, li)), len(refs)
                ys = t + ug.anchor + (li - (len(u.links) + len(u.side) - 1) / 2) * 14
                gap = (
                    40
                    if self.ctx.full and any(plan.units[a].links[c][1].port for a, c in refs)
                    else 14
                )
                ye = geo.core_top + geo.pos[b] + geo.bgeo[b].cy + (j - (m - 1) / 2) * gap
                target = plan.blocks[b].nodes[0].id
                src = u.group.id if u.group else u.nodes[0].id
                lane_arrow(ys, ye, x0, x0, src, target, link.keys, u.group.id if u.group else None,
                           port=link.port)  # fmt: skip
        y = geo.core_top + geo.core_h + max(40.0, 20.0 + 12.0 * len(plan.outs))
        if plan.outs:
            _heading(cv, x0, y, "comes out", self.theme)
            self.absorbed_caption(cv, x0, y, min(w0, 300.0))
            y += HEAD_H + (CAPTION_H if plan.absorbed is not None else 0.0)
            y = self.narrow_outs(cv, geo, y, x0, w0, lane_arrow)
        entry = None
        if plan.entry is not None and plan.entry.source in self.cards:
            box = self.cards[plan.entry.source]
            xr = min(box.x2 + 14, total - 10)
            bus = y + 24
            first_x = x0 + self.then_w(total, x0) / 2
            entry = [(box.x2, box.cy), (xr, box.cy), (xr, bus), (first_x, bus)]
        if plan.later:
            y = self.then(y + 58, total, stacked=True, entry=entry, x0=x0, cv=cv)
            self.narrow_side(x0, tops, lane_arrow)
        if plan.also:
            y = self.also(y + 40 if plan.later else y + 36, total, cv)
        return y + 24, spans

    def narrow_side(
        self, x0: float, tops: dict[int, tuple[float, _UGeom]], lane_arrow: Any
    ) -> None:
        """Arrows from the units down the strip to the left edge of the later stages."""
        plan = self.plan
        index = {g.id: i for i, g in enumerate(plan.later)}
        used: dict[str, int] = {}
        for ui, u in enumerate(plan.units):
            t, ug = tops[ui]
            for sj, link in enumerate(u.side):
                k = len(u.links) + len(u.side)
                ys = t + ug.anchor + (len(u.links) + sj - (k - 1) / 2) * 14
                j = used.get(link.target, 0)
                used[link.target] = j + 1
                ye = self.then_pos[index[link.target]][1] + 30 + 14 * j
                lane_arrow(ys, ye, x0, x0, link.source, link.target, link.keys,
                           u.group.id if u.group else None)  # fmt: skip

    def narrow_outs(
        self, cv: Canvas, geo: _Geo, y: float, x0: float, w0: float, lane_arrow: Any
    ) -> float:
        plan, p = self.plan, self.p
        fan = plan.absorbed is not None
        text_w = self.fan_text_w() if fan else 0.0
        for oi, o in enumerate(plan.outs):
            bottom = geo.core_top + geo.core_h
            ys = bottom + 10 + 12 * oi
            lead = (min(x0 + 30 + 14 * oi, x0 + geo.core_w - 12), bottom)
            link = o.link
            assert link is not None
            if o.op is None:
                cw = min(w0, OUT_W + 60)
                h = p.card(Group(), o.node, x0, y, cw)
                p.card(cv, o.node, x0, y, cw)
                self.cards[o.node.id] = Box(x0, y, cw, h)
                lane_arrow(ys, y + h / 2, lead[0], x0, link.source, link.target, link.keys,
                           lead=lead)  # fmt: skip
                y += h + 14
                continue
            half = symbol_mark(o.op.symbol, r=11).half  # 11 for the circle, more for a pill
            sym_cx = x0 + 9 + half
            text_x = sym_cx + half + 8
            card_x = text_x + text_w + 12
            cw = max(150.0, min(OUT_W, x0 + w0 - card_x))
            h = p.card(Group(), o.node, card_x, y, cw)
            label, lines = self.out_text(o, text_w)
            above = len(label) * LABEL * PITCH
            below = sum(len(_break(ln, text_w, SMALL)) for ln in lines) * SMALL * PITCH
            row = max(h, 2 * max(above, below) + 14)
            cy = y + row / 2
            p.card(cv, o.node, card_x, cy - h / 2, cw)
            self.cards[o.node.id] = Box(card_x, cy - h / 2, cw, h)
            lane_arrow(ys, cy, lead[0], sym_cx - half, link.source, o.op.id, link.keys[:1],
                       lead=lead)  # fmt: skip
            g = cv.group(node=o.op.id, role="node", title=o.op.label)
            op_symbol(g, sym_cx, cy, o.op.symbol, self.theme, r=11)
            ty = cy - 5 - above
            for text in label:
                g.text(text_x, ty + LABEL * 0.92, text, size=LABEL, fill=self.col.ink, weight=600)
                ty += LABEL * PITCH
            _span_lines(g, text_x, cy + 5, lines, text_w, self.col.ink)
            keys2 = o.link2.keys if o.link2 else ()
            self.arrow([(sym_cx + half, cy), (card_x, cy)], o.op.id, o.node.id, keys2, canvas=cv)
            y += row + 14
        return y


# ---------------------------------------------------------------------------- layout


@register("method-anatomy")
class MethodAnatomy(Layout):
    """Method anatomy: one core stage in the middle, what goes in, sets it and comes out around it.

    The core lists its operations in one large box. Data that it reads enters from the
    left, files and parameters that set it enter from the top, its results leave to the
    right and the later stages follow below.

    Options
    -------
    core
        Id of the stage in the middle. ``"auto"`` takes the stage whose operations read the
        most data that the stage does not make itself. See the module docstring.
    before
        Draw the earlier stages that make the inputs of the core. Default ``True``.
    after
        Draw the stages that follow the core. Default ``True``. When false their nodes go
        to the block "Also in this flow".
    legend
        Draw the legend. Default ``True``.
    """

    supports = {"flow"}
    options = {"core": "auto", "before": True, "after": True, "legend": True}

    def __init__(self, **options: Any) -> None:
        super().__init__(**options)
        for key in ("before", "after", "legend"):
            if not isinstance(self.opt[key], bool):
                raise ValueError(
                    f"layout 'method-anatomy': option {key} must be true or false, "
                    f"not {self.opt[key]!r}"
                )
        if not isinstance(self.opt["core"], str) or not self.opt["core"]:
            raise ValueError(
                "layout 'method-anatomy': option core must be 'auto' or a stage id, "
                f"not {self.opt['core']!r}"
            )

    def build(self, model: SemanticModel, *, detail: str, theme: Theme) -> Scene:
        full = detail == "full"
        c = theme.colors
        plan = _make_plan(model, self.opt["core"], self.opt["before"], self.opt["after"])
        if plan.core is None and plan.blocks:
            plan.core = GroupView("core", "stage", (), "Core", None, None)
        sized = full and any(d.size is not None for n in model.nodes for d in n.dims or ())
        sym_w = max([26.0] + [_symbol_width(n.symbol) for n in model.nodes if n.is_op])
        changes = {oc.node: oc for oc in summarize_stage(model, [n.id for n in model.nodes]).ops}
        also = {n.id for n in plan.also if n.is_op}
        made_by = {
            e.target: model.node(e.source)
            for e in model.edges
            if e.kind == "data" and e.source in also
        }
        ctx = _Ctx(
            model,
            theme,
            full,
            sized,
            sym_w,
            changes,
            _alternatives(model),
            self.icon_resolver(model),
            made_by,
        )
        scene = Scene(theme=theme, title=model.title)
        scene.meta["layout"] = "method-anatomy"
        fig = _Figure(model, plan, ctx, scene)
        limit = self.width
        total, y = self._figure(fig, scene, model, detail, theme, limit)
        inner = total - 2 * MARGIN
        if full and model.spec.notation:
            scene.line(MARGIN, y, MARGIN + inner, y, stroke=c.hair, sw=1)
            y += 22
            scene.text(MARGIN, y, "Notation", size=SIZE["heading"], fill=c.ink, weight=600)
            y += 12
            for line in model.spec.notation:
                y = _text(scene, MARGIN, y + 4, line, inner, 12.5, fill=c.ink, family="serif",
                          italic=True)  # fmt: skip
            y += 8
        if self.opt["legend"] and model.nodes:
            scene.line(MARGIN, y, MARGIN + inner, y, stroke=c.hair, sw=1)
            y = legend(scene, MARGIN, y + 22, model.dims, theme, inner, marks=self._marks(fig)) + 4
        shown = "minimal" if full and not sized else detail
        extra = tuple(model.spec.notes) if full and not sized else ()
        y = footer(
            scene,
            model,
            theme,
            x=MARGIN,
            y=y + 6,
            width=inner,
            detail=shown,
            extra=extra,
            node_notes=True,
        )
        scene.width = max(limit or 0.0, total)
        scene.height = y + 20
        ops = len([n for n in model.nodes if _is_step(n)])
        scene.desc = (
            f"Anatomy of {model.title}: "
            + (f"the stage {plan.core.title}" if plan.core else "no operation")
            + f" in the middle with {len(plan.units)} inputs, {len(plan.tops)} settings and "
            f"{len(plan.outs)} outputs around it, out of {ops} operation{'s' if ops != 1 else ''}."
        )
        report(scene, model)
        return snap_icons(scene)

    def _marks(self, fig: _Figure) -> list[str]:
        model, plan = fig.model, fig.plan
        marks = ["op"]
        if any(n.is_external for n in model.nodes):
            marks.append("external")
        if any(u.group is not None for u in plan.units) or any(
            b.kind == "alt" for b in plan.blocks
        ):
            marks.append("one_of")
        if any(n.dims is None for n in model.nodes):
            marks.append("unknown")
        if model.inspecting:
            marks.append("status")
        return marks

    def _figure(
        self,
        fig: _Figure,
        scene: Scene,
        model: SemanticModel,
        detail: str,
        theme: Theme,
        limit: float | None,
    ) -> tuple[float, float]:
        """Place the areas. Return the width of the figure and the y below the last area."""
        core_w = CORE_W
        stacked = limit is not None and limit < NARROW
        geo = fig.geometry(core_w, 0.0)
        if not stacked:
            for _ in range(3):
                cap = NATURAL_MAX if limit is None else limit
                if geo.total <= cap + 0.5:
                    break
                new = max(330.0, core_w - (geo.total - cap))
                if new >= core_w:
                    break
                core_w = new
                geo = fig.geometry(core_w, 0.0)
            stacked = limit is not None and geo.total > limit + 0.5
        if stacked:
            assert limit is not None
            total = limit
            y0 = title_block(
                scene, model, theme, x=MARGIN, y=40, width=total - 2 * MARGIN, detail=detail
            )
            _y, spans = fig.narrow(y0, total, None, Group())
            ranks = _lane_ranks(spans, same_side=True)
            fig.cards.clear()
            return total, fig.narrow(y0, total, ranks, scene)[0]
        total = geo.total if limit is None else max(limit, geo.total)
        y0 = title_block(
            scene, model, theme, x=MARGIN, y=40, width=total - 2 * MARGIN, detail=detail
        )
        geo = fig.geometry(core_w, y0)
        fig.draw(geo)
        return total, self._below(fig, geo, total)

    def _below(self, fig: _Figure, geo: _Geo, total: float) -> float:
        plan = fig.plan
        y = geo.bottom
        entry: list[Pt] | None = None
        if plan.entry is not None and plan.entry.source in fig.cards:
            box = fig.cards[plan.entry.source]
            bus = y + 24
            first_x = MARGIN + fig.then_w(total) / 2
            entry = [(box.x2, box.cy), (geo.entry_x, box.cy), (geo.entry_x, bus), (first_x, bus)]
        y = fig.then(y + 58, total, stacked=False, entry=entry) if plan.later else y
        if plan.later:
            fig.side_arrows(geo, geo.bottom + 40)
        if plan.also:
            y = fig.also(y + 40 if plan.later else y + 36, total)
        return y + 24
