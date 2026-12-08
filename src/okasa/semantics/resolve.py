"""Resolve a spec into a semantic model.

Resolution walks the graph in topological order. It computes the dimensions of
every node, the change that every operation makes to every dimension, and the
sizes that are known. Nothing is computed on data.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import replace
from typing import Any, Literal

from okasa.nodetypes import check_types, effective_glyph
from okasa.roles import default_role_map
from okasa.semantics.lineage import build_lineage
from okasa.semantics.model import (
    BoundData,
    Check,
    Dim,
    DimChange,
    EdgeView,
    GroupView,
    Issue,
    NodeView,
    SemanticModel,
    VariantSetModel,
    VariantView,
)
from okasa.semantics.stepwords import op_caveats
from okasa.spec.execution import RunSet
from okasa.spec.io import SpecError
from okasa.spec.models import (
    DataNode,
    DimensionSpec,
    ExternalNode,
    FlowSpec,
    OpNode,
    Transform,
    VariantSetSpec,
)
from okasa.vocab import check_concepts

__all__ = ["MAIN_EXCLUDED_PORTS", "apply_transform", "resolve", "resolve_variants"]

#: Ports of an input that is never the main input of a step: a fixed operand, a bound or weights.
MAIN_EXCLUDED_PORTS = frozenset({"operand", "factor", "bound", "weights"})


class _Dims:
    """Flow-wide facts about dimensions: role, shade, label, declared size."""

    def __init__(
        self,
        declared: Mapping[str, DimensionSpec],
        roles: Mapping[str, str],
        order: Iterable[str],
    ) -> None:
        role_map = default_role_map()
        role_map.update({k.lower(): v for k, v in roles.items()})
        self.declared = declared
        self.order: list[str] = []
        for name in [*declared, *order]:
            if name not in self.order:
                self.order.append(name)
        self.role: dict[str, str] = {}
        self.shade: dict[str, int] = {}
        count: dict[str, int] = {}
        for name in self.order:
            spec = declared.get(name)
            role = spec.role if spec and spec.role else role_map.get(name.lower(), "other")
            self.role[name] = role
            self.shade[name] = count.get(role, 0)
            count[role] = count.get(role, 0) + 1

    def make(
        self,
        name: str,
        size: int | None = None,
        origin: str = "unknown",
        size_source: str | None = None,
    ) -> Dim:
        spec = self.declared.get(name)
        if size is None and spec is not None and spec.size is not None:
            size, origin, size_source = spec.size, "flow", spec.size_source
        return Dim(
            name=name,
            size=size,
            role=self.role.get(name, "other"),
            shade=self.shade.get(name, 0),
            label=spec.label if spec else None,
            symbol=spec.symbol if spec else None,
            origin=origin if size is not None else "unknown",
            size_source=size_source if size is not None else None,
            ragged_over=tuple(spec.ragged_over) if spec else (),
        )


def _names_in(spec: FlowSpec) -> list[str]:
    """Dimension names in order of first appearance."""
    names: list[str] = []

    def add(items: Iterable[str]) -> None:
        for item in items:
            if item not in names:
                names.append(item)

    for node in spec.nodes:
        if isinstance(node, OpNode):
            t = node.transform
            add(t.rename.values())
            add(t.contract.values())
            add(t.introduce)
            if isinstance(t.quantiles, list):
                add(["quantile"])
        else:
            add(node.dims or [])
    return names


def _topological(spec: FlowSpec) -> list[str]:
    """Kahn's algorithm. Ties keep the order of the spec."""
    order = {n.id: i for i, n in enumerate(spec.nodes)}
    indegree = dict.fromkeys(order, 0)
    out: dict[str, list[str]] = {n: [] for n in order}
    for edge in spec.edges:
        if edge.kind == "reference":
            continue
        indegree[edge.target] += 1
        out[edge.source].append(edge.target)
    ready = sorted((n for n, d in indegree.items() if d == 0), key=order.__getitem__)
    result: list[str] = []
    while ready:
        current = ready.pop(0)
        result.append(current)
        for target in out[current]:
            indegree[target] -= 1
            if indegree[target] == 0:
                ready.append(target)
        ready.sort(key=order.__getitem__)
    return result


def apply_transform(
    inputs: Sequence[Dim],
    transform: Transform,
    make: _Dims | None = None,
) -> tuple[tuple[Dim, ...], tuple[DimChange, ...], list[str]]:
    """Apply a transform to input dimensions.

    Parameters
    ----------
    inputs
        Ordered input dimensions (the union over all inputs of the operation).
    transform
        The change to apply.

    Returns
    -------
    dims
        Output dimensions in order.
    changes
        One entry per dimension seen on either side.
    problems
        Messages about names that the transform uses but the inputs do not have.
    """
    facts = make or _Dims({}, {}, [d.name for d in inputs])
    current: list[Dim] = list(inputs)
    changes: dict[str, DimChange] = {
        d.name: DimChange(d.name, "preserve", before=d, after=d) for d in inputs
    }
    problems: list[str] = []
    for name in transform.broadcast:
        if name in changes:
            changes[name] = DimChange(
                name, "broadcast", before=changes[name].before, after=changes[name].after
            )

    def find(name: str) -> int | None:
        for i, d in enumerate(current):
            if d.name == name:
                return i
        return None

    def missing(step: str, name: str) -> None:
        have = ", ".join(d.name for d in current) or "none"
        problems.append(
            f"transform.{step} names {name!r}, which is not a dimension of its inputs ({have})"
        )

    for name, labels in transform.select.items():
        i = find(name)
        if i is None:
            missing("select", name)
            continue
        before = current[i]
        if isinstance(labels, (list, tuple)):
            after = before.resized(len(labels), "derived")
            current[i] = after
            changes[name] = DimChange(name, "select", before=before, after=after)
        else:
            del current[i]
            changes[name] = DimChange(name, "drop", before=before)

    for name in transform.select_by:
        i = find(name)
        if i is None:
            missing("select_by", name)
            continue
        before = current[i]
        after = before.resized(None, "unknown")  # the labels come from data: no length in a plan
        current[i] = after
        changes[name] = DimChange(name, "select", before=before, after=after)

    for old, new in transform.rename.items():
        i = find(old)
        if i is None:
            missing("rename", old)
            continue
        if find(new) is not None:
            problems.append(
                f"transform.rename gives {old!r} the name {new!r}, which is already a dimension"
            )
            continue
        before = current[i]
        after = facts.make(new, before.size, "propagated", before.size_source)
        current[i] = after
        changes[old] = DimChange(old, "rename", into=new, before=before)
        changes[new] = DimChange(new, "renamed", source=(old,), after=after)

    for source, target in transform.contract.items():
        i = find(source)
        if i is None:
            missing("contract", source)
            continue
        before = current[i]
        j = find(target)
        existing = current[j] if j is not None else None
        after = existing or facts.make(target)
        previous = changes.get(target)
        sources = (*(previous.source if previous and previous.kind == "target" else ()), source)
        if j is None:
            current[i] = after
        else:
            del current[i]
            if not (previous and previous.kind == "target"):
                # the target takes the place of the first contracted source
                current.remove(after)
                current.insert(i - 1 if j < i else i, after)
        changes[source] = DimChange(source, "contract", into=target, before=before)
        changes[target] = DimChange(
            target,
            "target",
            source=sources,
            before=previous.before if previous else None,
            after=after,
        )

    keep = transform.keepdims
    for name in transform.reduce:
        i = find(name)
        if i is None:
            missing("reduce", name)
            continue
        before = current[i]
        kept = keep is True or (isinstance(keep, list) and name in keep)
        if kept:
            after = before.resized(1, "derived")
            current[i] = after
            changes[name] = DimChange(name, "keep", before=before, after=after)
        else:
            del current[i]
            changes[name] = DimChange(name, "reduce", before=before)

    introduce: dict[str, int | None] = dict(transform.introduce)
    if isinstance(transform.quantiles, list) and introduce.get("quantile") is None:
        introduce["quantile"] = len(transform.quantiles)
    for name, size in introduce.items():
        if find(name) is not None:
            problems.append(
                f"transform.introduce names {name!r}, which is already a dimension of the inputs"
            )
            continue
        derived = name == "quantile" and name not in transform.introduce
        after = facts.make(name, size, "derived" if derived else "declared")
        current.append(after)
        changes[name] = DimChange(name, "introduce", after=after)

    return tuple(current), tuple(changes.values()), problems


def _main_input(
    spec: FlowSpec,
    node_id: str,
    sources: Sequence[str],
    dims_of: Mapping[str, tuple[Dim, ...] | None],
) -> str | None:
    """The input with most dimensions that is not on a port of an operand, a bound or weights."""
    ports = {
        e.source
        for e in spec.edges
        if e.target == node_id and e.kind == "data" and e.port in MAIN_EXCLUDED_PORTS
    }
    candidates = [s for s in sources if s not in ports and dims_of[s] is not None]
    return max(candidates, key=lambda s: len(dims_of[s] or ()), default=None)


def _broadcast_problems(
    node: OpNode,
    main: str | None,
    sources: Sequence[str],
    dims_of: Mapping[str, tuple[Dim, ...] | None],
) -> list[str]:
    """A broadcast dimension is held by the main input and lacked by at least one operand."""
    if main is None:
        return []
    held = {d.name for d in dims_of[main] or ()}
    others = [s for s in sources if s != main and dims_of[s] is not None]
    problems: list[str] = []
    for name in node.transform.broadcast:
        if name not in held:
            problems.append(
                f"transform.broadcast names {name!r}, which the main input {main!r} does not hold"
            )
        elif not any(name not in {d.name for d in dims_of[s] or ()} for s in others):
            problems.append(
                f"transform.broadcast names {name!r}, but no operand lacks it. Remove it"
            )
    return problems


def _ranks(order: list[str], edges: list[tuple[str, str]]) -> dict[str, int]:
    rank = dict.fromkeys(order, 0)
    incoming: dict[str, list[str]] = {n: [] for n in order}
    for a, b in edges:
        incoming[b].append(a)
    for node in order:
        if incoming[node]:
            rank[node] = 1 + max(rank[p] for p in incoming[node])
    return rank


def _main_path(spec: FlowSpec, order: list[str], skip: set[str]) -> tuple[str, ...]:
    """Longest path through the flow that avoids non-default alternatives."""
    if spec.main_path:
        return tuple(spec.main_path)
    position = {n.id: i for i, n in enumerate(spec.nodes)}
    incoming: dict[str, list[str]] = {n: [] for n in order}
    for edge in spec.edges:
        if edge.kind == "data" and edge.source not in skip and edge.target not in skip:
            incoming[edge.target].append(edge.source)
    best: dict[str, tuple[int, str | None]] = {}
    for node in order:
        if node in skip:
            continue
        length, parent = 1, None
        for p in incoming[node]:
            candidate = best[p][0] + 1
            if candidate > length:
                length, parent = candidate, p
        best[node] = (length, parent)
    if not best:
        return ()
    end = max(best, key=lambda n: (best[n][0], -position[n]))
    path: list[str] = []
    cursor: str | None = end
    while cursor is not None:
        path.append(cursor)
        cursor = best[cursor][1]
    return tuple(reversed(path))


def _fmt(names: Iterable[str]) -> str:
    return ", ".join(names) or "none"


_FORMAT_ALIASES = {"nc": "netcdf", "nc4": "netcdf", "h5": "netcdf", "pq": "parquet"}


def _format_key(name: str) -> str:
    """Normalize a format name, so that ``nc4`` and ``NETCDF`` compare equal."""
    key = name.strip().lower().lstrip(".")
    return _FORMAT_ALIASES.get(key, key)


def _bound_checks(
    node: DataNode | ExternalNode,
    dims: tuple[Dim, ...] | None,
    declared: dict[str, int | None],
    bound: BoundData,
) -> list[Check]:
    """Checks that follow from binding a file to a node."""
    checks: list[Check] = []
    names = [d.name for d in dims or ()]
    missing = [n for n in names if n not in bound.sizes]
    extra = [n for n in bound.sizes if n not in names]
    if dims is not None:
        if not missing and not extra:
            checks.append(Check("dimensions match the file", "ok", node.id, bound.name))
        if missing:
            checks.append(Check(f"not in the file: {_fmt(missing)}", "warn", node.id, bound.name))
        if extra:
            checks.append(Check(f"file also has: {_fmt(extra)}", "warn", node.id, bound.name))
    for name, size in declared.items():
        got = bound.sizes.get(name)
        if size is not None and got is not None and got != size:
            label = f"{name}: {got:,} in the file, {size:,} declared"
            checks.append(Check(label, "warn", node.id, bound.name))
    declared_format = getattr(node, "format", None)
    if (
        declared_format
        and bound.format
        and _format_key(declared_format) != _format_key(bound.format)
    ):
        label = f"format: {bound.format} in the file, {declared_format} declared"
        checks.append(Check(label, "warn", node.id, bound.name))
    coo = bound.extra.get("coo") if isinstance(bound.extra, Mapping) else None
    wanted = node.normalization if isinstance(node, DataNode) else None
    if coo and wanted:
        found = coo.get("normalization")
        ok = found == wanted
        label = f"normalization is {wanted}" if ok else f"normalization is {found}, not {wanted}"
        checks.append(Check(label, "ok" if ok else "fail", node.id))
    if coo and coo.get("checked") is not None:
        good, total = coo.get("sums_ok", 0), coo.get("checked", 0)
        axis = coo.get("normalization") or wanted or "per_source"
        formula = "Σₐ W[r,a] = 1" if axis == "per_source" else "Σᵣ W[r,a] = 1"
        unit = "sources" if axis == "per_source" else "destinations"
        label = f"{formula} for {good:,}/{total:,} {unit}"
        checks.append(Check(label, "ok" if good == total else "fail", node.id))
    return checks


def _normalization_checks(
    op: OpNode, inputs: Sequence[DataNode | OpNode | ExternalNode]
) -> list[Check]:
    """Compare ``needs_normalization`` with the ``normalization`` of each data input."""
    wanted = op.needs_normalization
    if wanted is None:
        return []
    checks: list[Check] = []
    for source in inputs:
        if not isinstance(source, DataNode) or source.normalization is None:
            continue
        found = source.normalization
        name = source.symbol or source.short_title  # the symbol when the weights have one
        detail = f"{op.id} needs {wanted} weights. {source.id}.normalization is {found}"
        if found == wanted:
            label = f"{name} here is {found}, as {op.short_title} needs"
            checks.append(Check(label, "ok", op.id, detail))
        else:
            label = f"{name} here is {found}: {op.short_title} raises"
            checks.append(Check(label, "warn", op.id, detail))
    return checks


def resolve(
    spec: FlowSpec,
    bindings: Mapping[str, BoundData] | None = None,
    checks: Sequence[Check] = (),
    *,
    mode: Literal["concept", "inspect"] | None = None,
    strict: bool = True,
    dim_order: Sequence[str] = (),
    runs: RunSet | None = None,
    row_prefix: str = "",
    plan: Any = None,
    file_plan: Any = None,
) -> SemanticModel:
    """Resolve a flow spec.

    Resolution also computes the lineage: ``NodeView.rows``,
    ``EdgeView.links`` and ``SemanticModel.tracks``.

    Parameters
    ----------
    spec
        The flow to resolve.
    bindings
        Node id to metadata of a bound file. Any binding switches to inspect mode.
    checks
        Extra check results to attach, for example from an inspect script.
    mode
        ``concept`` ignores bindings and checks. ``inspect`` keeps them. The
        default is ``inspect`` when anything is bound or checked.
    strict
        Raise :class:`~okasa.spec.SpecError` when the spec is inconsistent.
        With ``False`` the problems are returned in ``model.issues``.
    dim_order
        Dimension names that come first in lane order. Variant sets pass one
        shared order, so a dimension keeps its shade in every variant.
    runs
        Run records of this flow. They are attached as they are. They change
        neither the mode nor any size.
    plan
        The plan of a run of this flow, attached as it is.
    file_plan
        The plan of the spec file this flow was read from, attached as it is.
    row_prefix
        Put in front of every row id and link id. Variant sets pass
        ``"<variant id>/"``, so ids stay unique across variants.
    """
    if mode == "concept":
        bindings, checks = None, ()
    bindings = dict(bindings or {})
    ids = {n.id for n in spec.nodes}
    issues: list[Issue] = []
    issues.extend(_run_issues(spec, runs))
    issues.extend(_exec_issues(spec))
    issues.extend(Issue("error", text, node_id or None) for node_id, text in check_types(spec))
    issues.extend(Issue("warning", text, node_id or None) for node_id, text in check_concepts(spec))
    for node_id in bindings:
        if node_id not in ids:
            issues.append(Issue("error", f"binding names unknown node {node_id!r}", node_id))
    for check in checks:
        if check.node is not None and check.node not in ids:
            issues.append(
                Issue(
                    "error", f"check {check.label!r} names unknown node {check.node!r}", check.node
                )
            )

    facts = _Dims(spec.dimensions, spec.roles, [*dim_order, *_names_in(spec)])
    order = _topological(spec)
    by_id = {n.id: n for n in spec.nodes}
    incoming: dict[str, list[str]] = {n: [] for n in order}
    outgoing: dict[str, list[str]] = {n: [] for n in order}
    data_in: dict[str, list[str]] = {n: [] for n in order}
    for edge in spec.edges:
        if edge.kind == "reference":
            continue  # reference edges do not order the graph
        if edge.source not in incoming[edge.target]:
            incoming[edge.target].append(edge.source)
        if edge.target not in outgoing[edge.source]:
            outgoing[edge.source].append(edge.target)
        if edge.kind == "data" and edge.source not in data_in[edge.target]:
            data_in[edge.target].append(edge.source)
    rank = _ranks(order, [(e.source, e.target) for e in spec.edges if e.kind != "reference"])
    member_of: dict[str, list[str]] = {n: [] for n in order}
    for group in spec.groups:
        for member in group.members:
            member_of[member].append(group.id)

    dims_of: dict[str, tuple[Dim, ...] | None] = {}
    views: dict[str, NodeView] = {}
    auto_checks: list[Check] = []
    extra_checks: dict[str, list[Check]] = {n: [] for n in order}
    for check in checks:
        if check.node in extra_checks:
            extra_checks[check.node].append(check)

    for node_id in order:
        node = by_id[node_id]
        sources = data_in[node_id]
        changes: tuple[DimChange, ...] = ()
        input_dims: tuple[Dim, ...] | None = None
        node_checks: list[Check] = []
        bound = bindings.get(node_id)

        if isinstance(node, OpNode):
            feeding = sources
            if node.transform.broadcast:
                main = _main_input(spec, node_id, sources, dims_of)
                feeding = [main] if main is not None else sources
                for text in _broadcast_problems(node, main, sources, dims_of):
                    issues.append(Issue("error", f"node {node_id!r}: {text}", node_id))
            for dim_name, decider in node.transform.select_by.items():
                if decider not in ids:
                    issues.append(
                        Issue(
                            "error",
                            f"node {node_id!r}: transform.select_by names {decider!r} for "
                            f"{dim_name!r}, which is not a node of the flow",
                            node_id,
                        )
                    )
            known = [dims_of[s] for s in feeding if dims_of[s] is not None]
            merged: list[Dim] = []
            for dims in known:
                for d in dims or ():
                    match = next((m for m in merged if m.name == d.name), None)
                    if match is None:
                        merged.append(d.resized(d.size, "propagated"))
                    elif match.size is None and d.size is not None:
                        merged[merged.index(match)] = d.resized(d.size, "propagated")
                    elif (
                        d.size is not None
                        and match.size != d.size
                        and d.name not in node.transform.select  # the step selects the years
                    ):
                        issues.append(
                            Issue(
                                "warning",
                                f"node {node_id!r}: inputs disagree on the size of {d.name!r} "
                                f"({match.size:,} and {d.size:,})",
                                node_id,
                            )
                        )
            all_known = len(known) == len(feeding)
            out: tuple[Dim, ...] | None
            if node.transform.unknown or (feeding and not known):
                out = None
                input_dims = tuple(merged) if known else None
            else:
                input_dims = tuple(merged)
                out, changes, problems = apply_transform(merged, node.transform, facts)
                if all_known:
                    for problem in problems:
                        issues.append(Issue("error", f"node {node_id!r}: {problem}", node_id))
            if bound is not None:
                issues.append(
                    Issue(
                        "error",
                        f"node {node_id!r}: only data and external nodes can be bound to a file",
                        node_id,
                    )
                )
            dims_of[node_id] = out
            node_checks.extend(_normalization_checks(node, [by_id[s] for s in sources]))
        else:
            declared = node.dims
            produced: tuple[Dim, ...] | None = None
            if isinstance(node, DataNode):
                # a data node without dims takes them from what produces it.
                # External code does not: its output is not its input.
                for s in sources:
                    if dims_of[s] is not None:
                        produced = dims_of[s]
                        break
            if declared is None:
                names = [d.name for d in produced] if produced is not None else None
                if names is None and bound is not None:
                    names = list(bound.sizes)
            else:
                names = list(declared)
            if names is None:
                dims_of[node_id] = None
            else:
                resolved: list[Dim] = []
                for name in names:
                    size: int | None = None
                    origin = "unknown"
                    stated: str | None = None
                    if bound is not None and name in bound.sizes:
                        size, origin = bound.sizes[name], "bound"
                    elif node.sizes.get(name) is not None:
                        size, origin = node.sizes[name], "declared"
                    else:
                        for s in sources:
                            upstream = next((d for d in dims_of[s] or () if d.name == name), None)
                            if upstream is not None and upstream.size is not None:
                                size, origin = upstream.size, "propagated"
                                stated = upstream.size_source
                                break
                    made = facts.make(name, size, origin, stated)
                    if bound is not None and name not in bound.sizes:
                        made = made.resized(None, "unknown")  # the file does not have it
                    resolved.append(made)
                dims_of[node_id] = tuple(resolved)
            if declared is not None:
                for s in sources:
                    upstream_node = by_id[s]
                    got = dims_of[s]
                    if not isinstance(upstream_node, OpNode) or got is None:
                        continue
                    if {d.name for d in got} != set(declared):
                        issues.append(
                            Issue(
                                "error",
                                f"node {node_id!r}: declared dims ({_fmt(declared)}) differ from "
                                f"the output of {s!r} ({_fmt(d.name for d in got)}). Add the "
                                f"missing change to the transform of {s!r}, or set "
                                f"transform.unknown",
                                node_id,
                            )
                        )
            if bound is not None:
                wanted: dict[str, int | None] = {}
                for name in [d.name for d in dims_of[node_id] or ()]:
                    declared_size = node.sizes.get(name)
                    if declared_size is None and name in spec.dimensions:
                        declared_size = spec.dimensions[name].size
                    wanted[name] = declared_size
                node_checks.extend(_bound_checks(node, dims_of[node_id], wanted, bound))

        node_checks.extend(extra_checks[node_id])
        auto_checks.extend(node_checks)
        shown = node
        if isinstance(node, (DataNode, ExternalNode)) and node.produced_by:
            # a step before the tool is stated on the node, so every layout that draws
            # the caveats of a node draws it too. The document spec is unchanged.
            lines = [p.text[0].upper() + p.text[1:] for p in node.produced_by]
            shown = node.model_copy(update={"caveats": [*node.caveats, *lines]})
        elif isinstance(node, OpNode):
            # what the change words and the formula cannot carry: the same route
            lines = op_caveats(node, changes, {n.id: n for n in spec.nodes})
            if lines:
                shown = node.model_copy(update={"caveats": [*node.caveats, *lines]})
        views[node_id] = NodeView(
            id=node_id,
            kind=node.kind,
            spec=shown,
            dims=dims_of[node_id],
            inputs=tuple(incoming[node_id]),
            outputs=tuple(outgoing[node_id]),
            rank=rank[node_id],
            changes=changes,
            input_dims=input_dims,
            bound=bound,
            checks=tuple(node_checks),
            groups=tuple(member_of[node_id]),
            resolved_glyph=(effective_glyph(node, spec) or "") if node.kind == "data" else "",
        )

    groups = tuple(
        GroupView(
            id=g.id,
            kind=g.kind,
            members=tuple(g.members),
            label=g.label,
            sublabel=g.sublabel,
            tag=g.tag,
            default=(g.default or g.members[0]) if g.kind == "one_of" else None,
            default_declared=g.kind == "one_of" and g.default is not None,
        )
        for g in spec.groups
    )
    skip = {m for g in groups if g.kind == "one_of" for m in g.members if m != g.default}
    edges = tuple(
        EdgeView(e.source, e.target, e.kind, e.port, e.label, dims_of[e.source], e.dependency)
        for e in spec.edges
    )
    lineage = build_lineage(spec, [views[n] for n in order], edges, prefix=row_prefix)
    issues.extend(lineage.issues)
    views = {n: replace(views[n], rows=lineage.rows[n]) for n in order}
    edges = tuple(replace(e, links=lineage.links[e.key]) for e in edges)

    flow_dims: list[Dim] = []
    for name in facts.order:
        sizes = {d.size for v in views.values() for d in (v.dims or ()) if d.name == name}
        sizes |= {
            c.before.size
            for v in views.values()
            for c in v.changes
            if c.name == name and c.before is not None
        }
        used = bool(sizes) or any(c.name == name for v in views.values() for c in v.changes)
        if not used:
            continue  # declared for the document but not part of this flow
        base = facts.make(name)
        if sizes:
            base = base.resized(next(iter(sizes)) if len(sizes) == 1 else None, "flow")
        size_sources = {
            d.size_source
            for v in views.values()
            for d in (v.dims or ())
            if d.name == name and d.size is not None
        }
        if base.size_source is not None and size_sources - {base.size_source}:
            base = replace(base, size_source=None)  # some node has the size from elsewhere
        flow_dims.append(base)

    flow_checks = [c for c in checks if c.node is None]
    errors = [i for i in issues if i.severity == "error"]
    if strict and errors:
        text = "\n  ".join(i.message for i in errors)
        raise SpecError(f"flow {spec.id!r} is not consistent\n  {text}")

    resolved_mode: Literal["concept", "inspect"] = mode or (
        "inspect" if (bindings or checks) else "concept"
    )
    return SemanticModel(
        spec=spec,
        mode=resolved_mode,
        nodes=tuple(views[n] for n in order),
        edges=edges,
        groups=groups,
        dims=tuple(flow_dims),
        main_path=_main_path(spec, order, skip),
        checks=(*auto_checks, *flow_checks),
        issues=tuple(issues),
        runs=runs,
        tracks=lineage.tracks,
        plan=plan,
        file_plan=file_plan,
    )


def _exec_issues(spec: FlowSpec) -> list[Issue]:
    """Check execution fields that need the whole flow: array dimensions and ``aftercorr``."""
    issues: list[Issue] = []
    known = {*spec.dimensions, *_names_in(spec)}
    arrays = set()
    for node in spec.nodes:
        run = getattr(node, "exec", None)
        if run is None or run.array is None:
            continue
        arrays.add(node.id)
        over = run.array.over
        if over is not None and over not in known:
            issues.append(
                Issue(
                    "error",
                    f"node {node.id!r}: exec.array.over names {over!r}, which is not a "
                    f"dimension of the flow. Dimensions: {', '.join(sorted(known)) or 'none'}",
                    node.id,
                )
            )
    for edge in spec.edges:
        if edge.dependency == "aftercorr" and not {edge.source, edge.target} <= arrays:
            issues.append(
                Issue(
                    "error",
                    f"edge {edge.key!r}: dependency 'aftercorr' needs exec.array on both "
                    f"{edge.source!r} and {edge.target!r}",
                    edge.target,
                )
            )
    return issues


def _run_issues(spec: FlowSpec, runs: RunSet | None) -> list[Issue]:
    """Check that run records name this flow and its operations."""
    if runs is None:
        return []
    issues: list[Issue] = []
    if runs.flow is not None and runs.flow != spec.id:
        issues.append(
            Issue("error", f"run set {runs.id!r} belongs to flow {runs.flow!r}, not {spec.id!r}")
        )
    kinds = {n.id: n.kind for n in spec.nodes}
    for node_id in dict.fromkeys(r.node for r in runs.records):
        if node_id not in kinds:
            issues.append(
                Issue("error", f"run set {runs.id!r} names unknown node {node_id!r}", node_id)
            )
        elif kinds[node_id] == "data":
            issues.append(
                Issue(
                    "error",
                    f"run set {runs.id!r} names data node {node_id!r}. Only operations run",
                    node_id,
                )
            )
    return issues


def _ancestors(model: SemanticModel, node_id: str) -> set[str]:
    seen: set[str] = set()
    stack = list(model.node(node_id).inputs)
    while stack:
        current = stack.pop()
        if current not in seen:
            seen.add(current)
            stack.extend(model.node(current).inputs)
    return seen


def resolve_variants(
    spec: VariantSetSpec,
    bindings: Mapping[str, Mapping[str, BoundData]] | None = None,
    *,
    mode: Literal["concept", "inspect"] | None = None,
    strict: bool = True,
) -> VariantSetModel:
    """Resolve a variant set.

    Parameters
    ----------
    bindings
        Variant id to (node id to bound file metadata).
    """
    bindings = {} if mode == "concept" else (bindings or {})
    stage_ids = [s.id for s in spec.stages]
    views: list[VariantView] = []
    issues: list[Issue] = []
    names: list[str] = list(spec.dimensions)
    flows = {variant.id: spec.flow(variant.id) for variant in spec.variants}
    for flow in flows.values():  # one shared order, so shades agree across variants
        for name in _names_in(flow):
            if name not in names:
                names.append(name)
    for variant in spec.variants:
        model = resolve(
            flows[variant.id],
            bindings.get(variant.id),
            mode=mode,
            strict=strict,
            dim_order=names,
            row_prefix=f"{variant.id}/",
        )
        issues.extend(model.issues)
        stage_nodes: dict[str, NodeView | None] = dict.fromkeys(stage_ids)
        for node in model.nodes:
            if node.is_data and node.spec.stage in stage_nodes:
                stage_nodes[node.spec.stage] = node
        stage_ops: dict[str, tuple[NodeView, ...]] = {}
        before: set[str] = set()
        for stage_id in stage_ids:
            at_stage = stage_nodes[stage_id]
            if at_stage is None:
                stage_ops[stage_id] = ()
                continue
            ancestors = _ancestors(model, at_stage.id)
            fresh = ancestors - before
            stage_ops[stage_id] = tuple(n for n in model.nodes if n.id in fresh and not n.is_data)
            before = ancestors | {at_stage.id}
        views.append(
            VariantView(variant.id, variant.title, variant.note, model, stage_nodes, stage_ops)
        )
        for d in model.dims:
            if d.name not in names:
                names.append(d.name)

    facts = _Dims(spec.dimensions, spec.roles, names)
    dims = tuple(facts.make(name) for name in facts.order)
    return VariantSetModel(
        spec=spec,
        mode=mode or ("inspect" if bindings else "concept"),
        stages=tuple(spec.stages),
        variants=tuple(views),
        dims=dims,
        baseline=spec.baseline_id,
        issues=tuple(issues),
    )
