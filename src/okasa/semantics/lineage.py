"""Lineage: rows on nodes, links across edges and tracks through a flow.

``resolve`` calls :func:`build_lineage` once, after the dimensions of every node
are known. Faces, static layouts and the view payload read the result. The
viewer never walks lineage. Nothing here reads data.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace

from okasa.semantics.model import (
    Dim,
    EdgeView,
    Issue,
    Link,
    LinkKind,
    NodeView,
    Row,
    RowChange,
    Track,
    TrackKind,
    TrackStep,
)
from okasa.spec.models import DataNode, ExternalNode, FlowSpec, OpNode, VariableSpec

__all__ = ["MAX_LABELS", "Lineage", "build_lineage"]

#: Longest label set a row carries. A longer set is known but not carried.
MAX_LABELS = 50

#: Row change of an operation output, by the change of its dimension.
_ROW_CHANGE: dict[str, RowChange] = {
    "preserve": "pass",
    "broadcast": "pass",
    "target": "contract",
    "keep": "reduce",
    "introduce": "introduce",
    "select": "select",
    "renamed": "rename",
}

#: Link kind into an operation, by the change of the input dimension. The
#: second value says whether the row continues, and under which name.
_INTO_OP: dict[str, tuple[LinkKind, str]] = {
    "preserve": ("pass", "same"),
    "broadcast": ("pass", "same"),
    "target": ("pass", "same"),  # the target arrives as an input, as GID_1 with the weights
    "select": ("select", "same"),
    "drop": ("select", "none"),  # one label selected: the dimension goes away
    "rename": ("rename", "into"),
    "contract": ("contract", "into"),
    "reduce": ("reduce", "none"),
    "keep": ("reduce", "same"),
}

#: Link kinds a config track follows forward.
_CONFIG_FOLLOWS: frozenset[str] = frozenset({"pass", "rename", "select"})

_TRACK_KINDS: tuple[TrackKind, ...] = ("dim", "var", "labels", "config")


@dataclass(frozen=True)
class Lineage:
    """The lineage of one flow.

    Attributes
    ----------
    rows
        Node id to its rows: dimensions first, then variables.
    links
        Edge key to the links that cross it.
    tracks
        Every track, by kind, then in flow order.
    issues
        Problems found on the way, for ``model.issues``.
    """

    rows: Mapping[str, tuple[Row, ...]]
    links: Mapping[str, tuple[Link, ...]]
    tracks: tuple[Track, ...]
    issues: tuple[Issue, ...]


def _label_text(value: object) -> str:
    return f"{value:g}" if isinstance(value, float) else str(value)


def _label_set(values: Iterable[object]) -> tuple[str, ...] | None:
    out = tuple(_label_text(v) for v in values)
    return out if len(out) <= MAX_LABELS else None


def _unique(items: Iterable[str]) -> list[str]:
    return list(dict.fromkeys(items))


class _Builder:
    """Rows, then links, then tracks, for nodes in topological order."""

    def __init__(
        self, spec: FlowSpec, nodes: Sequence[NodeView], edges: Sequence[EdgeView], prefix: str
    ) -> None:
        self.spec = spec
        self.nodes = list(nodes)
        self.edges = list(edges)
        self.prefix = prefix
        self.by_id = {n.id: n for n in nodes}
        self.rank = {n.id: i for i, n in enumerate(nodes)}
        self.data_in: dict[str, list[str]] = {n.id: [] for n in nodes}
        self.data_out: dict[str, list[str]] = {n.id: [] for n in nodes}
        for edge in edges:
            if edge.kind != "data":
                continue
            if edge.source not in self.data_in[edge.target]:
                self.data_in[edge.target].append(edge.source)
            if edge.target not in self.data_out[edge.source]:
                self.data_out[edge.source].append(edge.target)
        self.rows: dict[str, tuple[Row, ...]] = {}
        self.issues: list[Issue] = []

    # ------------------------------------------------------------------ rows

    def row_id(self, node: str, name: str) -> str:
        return f"{self.prefix}{node}#{name}"

    def named(self, node: str, name: str, kind: str) -> Row | None:
        """The row of a node with this name and kind, once the node is done."""
        return next((r for r in self.rows.get(node, ()) if r.name == name and r.kind == kind), None)

    def build_rows(self) -> None:
        for view in self.nodes:
            dims = list(view.dims or ())
            out = [self.dim_row(view, d) for d in dims]
            names = {d.name for d in dims}
            out += [self.var_row(view, name, var) for name, var in self.variables(view, names)]
            self.rows[view.id] = tuple(out)

    def dim_row(self, view: NodeView, dim: Dim) -> Row:
        change, labels = self.dim_change(view, dim.name)
        declared = self.spec.dimensions.get(dim.name)
        return Row(
            id=self.row_id(view.id, dim.name),
            node=view.id,
            name=dim.name,
            kind="dim",
            label=dim.label,
            symbol=dim.symbol,
            size=dim.size,
            dtype=declared.dtype if declared is not None else None,
            role=dim.role,
            shade=dim.shade,
            labels=labels,
            change=change,
            origin=dim.origin,
            ragged_over=dim.ragged_over,
        )

    def dim_change(self, view: NodeView, name: str) -> tuple[RowChange, tuple[str, ...] | None]:
        if isinstance(view.spec, OpNode):
            found = next((c for c in view.changes if c.name == name), None)
            change: RowChange = _ROW_CHANGE.get(found.kind, "unknown") if found else "unknown"
            transform = view.spec.transform
            if change == "select" and isinstance(transform.select.get(name), (list, tuple)):
                return change, _label_set(transform.select[name])
            if (
                change == "introduce"
                and name == "quantile"
                and isinstance(transform.quantiles, list)
            ):
                return change, _label_set(transform.quantiles)
            if change in ("pass", "contract"):  # the coordinate labels are those of the input
                for source in self.data_in[view.id]:
                    row = self.named(source, name, "dim")
                    if row is not None:
                        return change, row.labels
            return change, None
        return self.carried(view, name, "dim")

    def carried(
        self, view: NodeView, name: str, kind: str
    ) -> tuple[RowChange, tuple[str, ...] | None]:
        """Change of a data or external row: from the first producer that has the row."""
        sources = self.data_in[view.id]
        if not sources:
            return "source", None
        for source in sources:
            row = self.named(source, name, kind)
            if row is None:
                continue
            if isinstance(view.spec, ExternalNode):
                return "pass", None  # the output of outside code is not stated
            producer = self.by_id[source]
            return (row.change if producer.is_op else "pass"), row.labels
        return "unknown", None

    def variables(self, view: NodeView, dims: set[str]) -> list[tuple[str, VariableSpec]]:
        """Variables of a node in spec order. An operation takes those of the data it feeds."""
        if isinstance(view.spec, OpNode):
            found: dict[str, VariableSpec] = {}
            for target in self.data_out[view.id]:
                spec = self.by_id[target].spec
                if isinstance(spec, DataNode):
                    for name, var in spec.variables.items():
                        if name not in dims:
                            found.setdefault(name, var)
            return list(found.items())
        out: list[tuple[str, VariableSpec]] = []
        for name, var in view.spec.variables.items():
            if name in dims:  # dims taken from the producer. Declared dims fail at load
                self.issues.append(
                    Issue(
                        "error",
                        f"node {view.id!r}: variable {name!r} has the name of one of its "
                        f"dimensions ({', '.join(sorted(dims))}). Dimensions and variables "
                        f"share one name space. Rename the variable",
                        view.id,
                    )
                )
                continue
            out.append((name, var))
        return out

    def var_row(self, view: NodeView, name: str, var: VariableSpec) -> Row:
        if isinstance(view.spec, OpNode):
            change: RowChange
            if view.spec.transform.unknown:
                change = "unknown"
            elif any(self.named(s, name, "var") for s in self.data_in[view.id]):
                change = "pass"
            else:
                change = "introduce"
        else:
            change = self.carried(view, name, "var")[0]
        return Row(
            id=self.row_id(view.id, name),
            node=view.id,
            name=name,
            kind="var",
            label=var.label,
            symbol=var.symbol,
            dtype=var.dtype,
            change=change,
        )

    # ------------------------------------------------------------------ links

    def build_links(self) -> dict[str, tuple[Link, ...]]:
        return {edge.key: self.links_of(edge) for edge in self.edges}

    def links_of(self, edge: EdgeView) -> tuple[Link, ...]:
        if edge.kind != "data":
            return ()  # control and reference edges carry no rows
        target = self.by_id[edge.target]
        out = []
        for row in self.rows[edge.source]:
            kind, into = self.crossing(row, target)
            out.append(
                Link(
                    id=f"{self.prefix}{edge.key}#{row.name}",
                    edge=edge.key,
                    kind=kind,
                    source=row.id,
                    target=into.id if into is not None else None,
                )
            )
        return tuple(out)

    def crossing(self, row: Row, target: NodeView) -> tuple[LinkKind, Row | None]:
        """What happens to a row on the way into ``target``."""
        if not isinstance(target.spec, OpNode):
            into = self.named(target.id, row.name, row.kind)
            return ("pass", into) if into is not None else ("unknown", None)
        if target.spec.transform.unknown:
            return "unknown", None
        if row.kind == "var":
            into = self.named(target.id, row.name, "var")
            return ("pass", into) if into is not None else ("unknown", None)
        change = next((c for c in target.changes if c.name == row.name), None)
        if change is None or change.kind not in _INTO_OP:
            return "unknown", None
        kind, where = _INTO_OP[change.kind]
        name = change.into if where == "into" else row.name
        if where == "none" or name is None:
            return kind, None
        into = self.named(target.id, name, "dim")
        return (kind, into) if into is not None else ("unknown", None)

    # ------------------------------------------------------------------ tracks

    def build_tracks(self, links: Mapping[str, tuple[Link, ...]]) -> tuple[Track, ...]:
        self.all_rows = [r for n in self.nodes for r in self.rows[n.id]]
        self.row_by_id = {r.id: r for r in self.all_rows}
        self.position = {r.id: i for i, r in enumerate(self.all_rows)}
        self.all_links = [k for e in self.edges for k in links[e.key]]
        self.link_position = {k.id: i for i, k in enumerate(self.all_links)}
        self.edge_target = {e.key: e.target for e in self.edges}
        self.out_links: dict[str, list[Link]] = {r.id: [] for r in self.all_rows}
        self.in_links: dict[str, list[Link]] = {r.id: [] for r in self.all_rows}
        for link in self.all_links:
            self.out_links[link.source].append(link)
            if link.target is not None:
                self.in_links[link.target].append(link)
        tracks = [
            *self.name_tracks("dim"),
            *self.name_tracks("var"),
            *self.label_tracks(),
            *self.config_tracks(),
        ]
        order = {kind: i for i, kind in enumerate(_TRACK_KINDS)}
        return tuple(sorted(tracks, key=lambda t: order[t.kind]))  # stable: flow order stays

    def name_tracks(self, kind: TrackKind) -> list[Track]:
        """One track per name: every row of that name, closed under ``rename`` links."""
        rows = [r for r in self.all_rows if r.kind == kind]
        parent: dict[str, str] = {r.name: r.name for r in rows}

        def find(name: str) -> str:
            while parent[name] != name:
                parent[name] = parent[parent[name]]
                name = parent[name]
            return name

        for link in self.all_links:
            if link.kind == "rename" and link.target is not None:
                a, b = self.row_by_id[link.source].name, self.row_by_id[link.target].name
                if a in parent and b in parent:
                    parent[find(a)] = find(b)
        out = []
        for name in _unique(r.name for r in rows):
            members = [r.id for r in rows if find(r.name) == find(name)]
            first = next(r for r in rows if r.name == name)
            label = first.label or name
            if kind == "dim" and name in self.spec.dimensions:
                label = self.spec.dimensions[name].label or name
            out.append(self.assemble(kind, name, label, first.role, members))
        return out

    def label_tracks(self) -> list[Track]:
        """One track per row that fixes a label set, forward along ``pass`` while equal."""
        out = []
        for row in self.all_rows:
            if row.labels is None:
                continue
            same = [
                k
                for k in self.in_links[row.id]
                if k.kind == "pass" and self.row_by_id[k.source].labels == row.labels
            ]
            if same:
                continue  # carried from a row with the same set
            members = self.forward([row.id], lambda k: k.kind == "pass", row.labels)
            out.append(self.assemble("labels", row.id, row.label or row.name, row.role, members))
        return out

    def config_tracks(self) -> list[Track]:
        """One track per config key: the rows its records name, forward along links."""
        keys = _unique(c.key for n in self.nodes for c in n.spec.config)
        out = []
        for key in keys:
            holders = [n.id for n in self.nodes if any(c.key == key for c in n.spec.config)]
            seeds: list[str] = []
            for node in holders:
                for record in self.by_id[node].spec.config:
                    if record.key != key or record.dim is None:
                        continue
                    row_id = self.row_id(node, record.dim)
                    if row_id in self.row_by_id:
                        seeds.append(row_id)
                        continue
                    rows = ", ".join(r.name for r in self.rows[node]) or "none"
                    self.issues.append(
                        Issue(
                            "warning",
                            f"node {node!r}: config key {key!r} names row {record.dim!r}, which "
                            f"the node does not have. Rows: {rows}",
                            node,
                        )
                    )
            members = self.forward(_unique(seeds), lambda k: k.kind in _CONFIG_FOLLOWS, None)
            on_rows = {self.row_by_id[r].node for r in members}
            alone = [n for n in holders if n not in on_rows]
            role = self.row_by_id[members[0]].role if members else None
            out.append(self.assemble("config", key, key, role, members, alone))
        return out

    def forward(
        self, seeds: list[str], follow: Callable[[Link], bool], labels: tuple[str, ...] | None
    ) -> list[str]:
        """Rows reached from the seeds along the links that ``follow`` accepts.

        With ``labels``, a reached row must carry exactly that label set.
        """
        members = list(seeds)
        seen = set(seeds)
        frontier = list(seeds)
        while frontier:
            current = frontier.pop(0)
            for link in self.out_links[current]:
                target = link.target
                if target is None or target in seen or not follow(link):
                    continue
                if labels is not None and self.row_by_id[target].labels != labels:
                    continue
                seen.add(target)
                members.append(target)
                frontier.append(target)
        return sorted(members, key=self.position.__getitem__)

    def assemble(
        self,
        kind: TrackKind,
        name: str,
        label: str,
        role: str | None,
        rows: list[str],
        alone: Sequence[str] = (),
    ) -> Track:
        """A track from its rows. ``alone`` are nodes that belong to it without a row."""
        members = set(rows)
        links = sorted(
            (k for r in rows for k in self.out_links[r]), key=lambda k: self.link_position[k.id]
        )
        reached = {k.target for k in links if k.target in members}
        first = [self.row_by_id[r].node for r in rows if r not in reached]
        last = [self.row_by_id[r].node for r in rows if not self.out_links[r]]
        last += [self.edge_target[k.edge] for k in links if k.target not in members]
        covered = [self.row_by_id[r].node for r in rows]
        covered += [self.edge_target[k.edge] for k in links]
        starts = self.in_flow_order([*first, *alone])
        ends = self.in_flow_order([*last, *alone])
        nodes = self.in_flow_order([*covered, *alone])
        return Track(
            id=f"{kind}:{name}",
            kind=kind,
            name=name,
            label=label,
            role=role,
            rows=tuple(rows),
            links=tuple(k.id for k in links),
            edges=tuple(_unique(k.edge for k in links)),
            nodes=nodes,
            starts=starts,
            ends=ends,
            summary=_summary(kind, name, label, starts, ends, nodes),
            stages=self.stages_of(nodes, links),
        )

    def stages_of(
        self, nodes: Sequence[str], links: Sequence[Link]
    ) -> tuple[tuple[TrackStep, ...], ...]:
        """The stages of a trace motion.

        The depth of a node is its longest path from a source along the links of the
        track, so a node waits for every link into it. A stage holds the stops of one
        depth. The members of a ``one_of`` group that the track enters are one stop.
        """
        node_of = {k.id: self.row_by_id[k.source].node for k in links}
        into_of = {k.id: self.edge_target[k.edge] for k in links}
        owner = self.alternatives(nodes, [(node_of[k.id], into_of[k.id]) for k in links])
        unit = {n: owner[n][0] if n in owner else n for n in nodes}
        pairs = {(unit[node_of[k.id]], unit[into_of[k.id]]) for k in links}
        pairs = {(a, b) for a, b in pairs if a != b}
        depth = dict.fromkeys(unit.values(), 0)
        for _ in range(len(depth)):
            moved = False
            for a, b in pairs:
                if depth[b] < depth[a] + 1:
                    depth[b] = depth[a] + 1
                    moved = True
            if not moved:
                break
        stops: dict[int, list[tuple[int, TrackStep]]] = {}
        for u, d in depth.items():
            members = [n for n in nodes if unit[n] == u]
            group = owner.get(members[0])
            into = [k for k in links if unit[into_of[k.id]] == u and unit[node_of[k.id]] != u]
            leaves = any(unit[node_of[k.id]] == u and unit[into_of[k.id]] != u for k in links)
            shown = members[0]
            chosen = None
            if group is not None:
                chosen = group[2] if group[2] in members else None
                shown = chosen or members[0]
            arriving = [k for k in into if depth[unit[node_of[k.id]]] == d - 1]
            if not arriving:
                step = TrackStep(node=shown, kind="start")
            else:
                changing = [k for k in arriving if k.kind != "pass"]
                pool = changing or arriving
                leg = next((k for k in pool if into_of[k.id] == shown), pool[0])
                step = TrackStep(
                    node=shown,
                    kind=leg.kind,
                    links=(leg.id,),
                    end=leg.target is None or not leaves,
                )
            if group is not None:
                step = replace(step, group=group[1], members=tuple(members), chosen=chosen)
            stops.setdefault(d, []).append((self.rank[members[0]], step))
        return tuple(
            tuple(s for _, s in sorted(stops[d], key=lambda t: t[0])) for d in sorted(stops)
        )

    def alternatives(
        self, nodes: Sequence[str], joins: Sequence[tuple[str, str]]
    ) -> dict[str, tuple[str, str, str | None]]:
        """The ``one_of`` groups that the track enters, as one stop each.

        Maps each member to ``(unit, group id, chosen member)``. A group is one stop
        when the track enters two or more members and no link of the track joins two
        of them. A node belongs to the first group that takes it.
        """
        known = set(nodes)
        out: dict[str, tuple[str, str, str | None]] = {}
        for g in self.spec.groups:
            if g.kind != "one_of":
                continue
            entered = [m for m in g.members if m in known and m not in out]
            if len(entered) < 2:
                continue
            if any(a in entered and b in entered for a, b in joins):
                continue
            first = min(entered, key=self.rank.__getitem__)
            for m in entered:
                out[m] = (f"{g.id}@{first}", g.id, g.default)
        return out

    def in_flow_order(self, node_ids: Iterable[str]) -> tuple[str, ...]:
        return tuple(sorted(set(node_ids), key=self.rank.__getitem__))


def _summary(
    kind: TrackKind,
    name: str,
    label: str,
    starts: Sequence[str],
    ends: Sequence[str],
    nodes: Sequence[str],
) -> str:
    subject = {
        "dim": name,
        "var": f"variable {name}",
        "labels": f"labels of {name}",
        "config": f"config key {name}",
    }[kind]
    if kind in ("dim", "var") and label != name:
        subject += f" ({label})"
    count = f"{len(nodes)} node{'' if len(nodes) == 1 else 's'}"
    return (
        f"{subject} · from {', '.join(starts) or 'none'} · to {', '.join(ends) or 'none'} · {count}"
    )


def build_lineage(
    spec: FlowSpec,
    nodes: Sequence[NodeView],
    edges: Sequence[EdgeView],
    *,
    prefix: str = "",
) -> Lineage:
    """Compute rows, links and tracks of a resolved flow.

    Parameters
    ----------
    spec
        The flow spec. Variables, config records and dimension dtypes come from it.
    nodes
        Node views with resolved dimensions, in topological order.
    edges
        Edge views in spec order.
    prefix
        Put in front of every row id and link id, for example ``"v/"`` for the
        variant ``v`` of a variant set.
    """
    builder = _Builder(spec, nodes, edges, prefix)
    builder.build_rows()
    links = builder.build_links()
    tracks = builder.build_tracks(links)
    return Lineage(
        rows=dict(builder.rows),
        links=links,
        tracks=tracks,
        issues=tuple(builder.issues),
    )
