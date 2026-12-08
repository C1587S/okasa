"""Stage summaries: which dimensions enter a set of nodes, leave it and change inside it.

The functions are pure. They read a resolved model and a set of node ids and
return plain data. They make no layout decisions, so any layout may reuse them.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass

from okasa.semantics.model import Dim, NodeView, SemanticModel
from okasa.semantics.stepwords import broadcast_dims, decider_name

__all__ = ["OpChange", "StageOutput", "StageSource", "StageSummary", "summarize_stage"]


@dataclass(frozen=True)
class OpChange:
    """What one operation of a stage does to dimensions.

    Attributes
    ----------
    node, label, symbol
        The operation, its short label and its symbol.
    added, removed
        Names introduced and names removed or reduced by this operation.
    moved
        Pairs ``(name, into)``. A contraction or a rename turns ``name`` into
        ``into``. A reduction that keeps a length of one gives ``into == "1"``.
    not_derived
        True when the change is not known: the transform is unknown, the output
        dimensions are unknown, or the node is external code whose output
        dimensions are declared and not derived.
    couples
        Dimensions an opaque operation couples. The change is then not empty.
    overlap
        True when a contraction may put one cell into two targets.
    by_data
        Pairs ``(name, decider)``: the labels kept of ``name`` come from the data array
        ``decider``, named by its symbol or its short label.
    broadcast
        Dimensions the operation lays over an operand that lacks them.
    """

    node: str
    label: str
    symbol: str = ""
    added: tuple[str, ...] = ()
    removed: tuple[str, ...] = ()
    moved: tuple[tuple[str, str], ...] = ()
    not_derived: bool = False
    couples: tuple[str, ...] = ()
    overlap: bool = False
    by_data: tuple[tuple[str, str], ...] = ()
    broadcast: tuple[str, ...] = ()

    @property
    def no_change(self) -> bool:
        """True when the change is known and empty."""
        return not (
            self.not_derived
            or self.added
            or self.removed
            or self.moved
            or self.couples
            or self.by_data
            or self.broadcast
        )


@dataclass(frozen=True)
class StageOutput:
    """A data node that leaves a stage or ends the flow in it.

    ``dims`` is ``None`` when the dimensions of the node are unknown.
    """

    node: str
    label: str
    dims: tuple[Dim, ...] | None


@dataclass(frozen=True)
class StageSource:
    """A data node inside a stage that nothing in the flow writes.

    ``dims`` is ``None`` when the dimensions of the node are unknown.
    """

    node: str
    label: str
    dims: tuple[Dim, ...] | None


@dataclass(frozen=True)
class StageSummary:
    """What a stage does to dimensions.

    Attributes
    ----------
    dims_in, dims_out
        Dimensions that enter and leave, in the order of ``model.dims``.
    unknown_in, unknown_out
        True when an edge that enters or leaves carries unknown dimensions.
    added, removed
        Names introduced and names removed or reduced by the operations.
    moved
        Pairs ``(name, into)`` of dimensions that a contraction or a rename turns
        into another dimension.
    unknown_ops
        True when an operation has unknown dimensions, so its change is not known.
    has_inputs
        True when a data edge enters the set from outside.
    ops
        One entry per operation or external node, in flow order, with its own changes.
    outputs
        One entry per data node that leaves the set or ends the flow in it.
    sources
        One entry per data node of the set that nothing in the flow writes.
    incoming
        The dimensions of ``dims_in`` with the size that the incoming nodes state.
        A size is ``None`` when two incoming nodes disagree or none states it.
    """

    dims_in: tuple[Dim, ...] = ()
    dims_out: tuple[Dim, ...] = ()
    unknown_in: bool = False
    unknown_out: bool = False
    added: tuple[str, ...] = ()
    removed: tuple[str, ...] = ()
    moved: tuple[tuple[str, str], ...] = ()
    unknown_ops: bool = False
    has_inputs: bool = False
    ops: tuple[OpChange, ...] = ()
    outputs: tuple[StageOutput, ...] = ()
    sources: tuple[StageSource, ...] = ()
    incoming: tuple[Dim, ...] = ()

    @property
    def changes_nothing(self) -> bool:
        """True when no operation adds, removes or moves a dimension."""
        return not (self.added or self.removed or self.moved)


def _ordered(model: SemanticModel, names: set[str]) -> tuple[Dim, ...]:
    return tuple(d for d in model.dims if d.name in names)


def _op_change(model: SemanticModel, node: NodeView) -> OpChange:
    added: list[str] = []
    removed: list[str] = []
    moved: list[tuple[str, str]] = []
    unknown = bool(getattr(getattr(node.spec, "transform", None), "unknown", False))
    not_derived = node.is_external or unknown or node.dims is None
    if not not_derived:
        for change in node.changed():
            if change.kind in ("contract", "rename") and change.into:
                moved.append((change.name, change.into))
            elif change.kind == "keep":
                moved.append((change.name, "1"))
            elif change.kind in ("reduce", "drop"):
                removed.append(change.name)
            elif change.kind == "introduce":
                added.append(change.name)
    return OpChange(
        node=node.id,
        label=node.short,
        symbol=node.symbol,
        added=tuple(dict.fromkeys(added)),
        removed=tuple(dict.fromkeys(removed)),
        moved=tuple(dict.fromkeys(moved)),
        not_derived=not_derived,
        couples=node.couples,
        overlap=node.overlaps,
        by_data=tuple(
            (c.name, decider_name(model, str(node.decided_by(c.name))))
            for c in node.changed()
            if c.kind == "select" and node.decided_by(c.name)
        ),
        broadcast=tuple(broadcast_dims(node)),
    )


def _op_changes(model: SemanticModel, inside: set[str]) -> tuple[OpChange, ...]:
    ops = [n for n in model.nodes if n.id in inside and (n.is_op or n.is_external)]
    return tuple(_op_change(model, n) for n in sorted(ops, key=lambda n: n.rank))


def _outputs(model: SemanticModel, inside: set[str]) -> tuple[StageOutput, ...]:
    """Data nodes that a data edge takes out of the set, and data nodes that end the flow."""
    found: dict[str, NodeView] = {}
    for edge in model.edges:
        if edge.kind != "data" or edge.source not in inside or edge.target in inside:
            continue
        source, target = model.node(edge.source), model.node(edge.target)
        carrier = source if source.is_data else target if target.is_data else None
        if carrier is not None:
            found.setdefault(carrier.id, carrier)
    for node in model.nodes:
        if node.id in inside and node.is_data and not node.outputs:
            found.setdefault(node.id, node)
    order = {n.id: i for i, n in enumerate(model.nodes)}
    ranked = sorted(found.values(), key=lambda n: order[n.id])
    return tuple(StageOutput(n.id, n.short, n.dims) for n in ranked)


def _sources(model: SemanticModel, inside: set[str]) -> tuple[StageSource, ...]:
    """Data nodes of the set that no edge of the flow writes, in flow order."""
    written = {e.target for e in model.edges if e.kind == "data"}
    found = [n for n in model.nodes if n.id in inside and n.is_data and n.id not in written]
    return tuple(StageSource(n.id, n.short, n.dims) for n in found)


def _incoming(model: SemanticModel, sized: dict[str, set[int | None]]) -> tuple[Dim, ...]:
    out: list[Dim] = []
    for dim in model.dims:
        if dim.name not in sized:
            continue
        sizes = sized[dim.name]
        size = next(iter(sizes)) if len(sizes) == 1 else None
        out.append(dim.resized(size, "propagated") if size is not None else dim.resized(None, ""))
    return tuple(out)


def summarize_stage(model: SemanticModel, node_ids: Collection[str]) -> StageSummary:
    """Summarize the dimensions that enter, leave and change in a set of nodes.

    ``dims_in`` is the union of the dimensions carried by data edges that come
    from outside the set. ``dims_out`` is the union of those on data edges that
    go outside. When no data edge leaves the set, the dimensions of its data
    nodes without successors stand in for them.
    """
    inside = set(node_ids)
    names_in: set[str] = set()
    names_out: set[str] = set()
    unknown_in = unknown_out = leaves = has_inputs = False
    sized: dict[str, set[int | None]] = {}
    for edge in model.edges:
        if edge.kind != "data":
            continue
        src, dst = edge.source in inside, edge.target in inside
        if dst and not src:
            has_inputs = True
            dims = edge.dims
            target = model.node(edge.target)
            if dims is None and target.is_data:
                dims = target.dims  # the data node states what arrives
            if dims is None:
                unknown_in = True
            else:
                names_in.update(d.name for d in dims)
                for d in dims:
                    sized.setdefault(d.name, set()).add(d.size)
        elif src and not dst:
            leaves = True
            if edge.dims is None:
                unknown_out = True
            else:
                names_out.update(d.name for d in edge.dims)
    if not leaves:
        for node in model.nodes:
            if node.id in inside and node.is_data and not node.outputs:
                if node.dims is None:
                    unknown_out = True
                else:
                    names_out.update(node.dim_names)

    added: list[str] = []
    removed: list[str] = []
    moved: list[tuple[str, str]] = []
    unknown_ops = False
    for node in model.nodes:
        if node.id not in inside or not node.is_op:
            continue
        if node.dims is None:
            unknown_ops = True
        for change in node.changed():
            if change.kind in ("contract", "rename") and change.into:
                moved.append((change.name, change.into))
            elif change.kind in ("reduce", "drop"):
                removed.append(change.name)
            elif change.kind == "introduce":
                added.append(change.name)
    return StageSummary(
        dims_in=_ordered(model, names_in),
        dims_out=_ordered(model, names_out),
        unknown_in=unknown_in,
        unknown_out=unknown_out,
        added=tuple(dict.fromkeys(added)),
        removed=tuple(dict.fromkeys(removed)),
        moved=tuple(dict.fromkeys(moved)),
        unknown_ops=unknown_ops,
        has_inputs=has_inputs,
        ops=_op_changes(model, inside),
        outputs=_outputs(model, inside),
        sources=_sources(model, inside),
        incoming=_incoming(model, sized),
    )
