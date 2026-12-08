"""The semantic model: a spec after resolution.

Layouts read these objects. They are plain frozen dataclasses with no pixels.
Inspect mode adds sizes, chunks and checks. The shape of the model stays the same.
"""

from __future__ import annotations

from collections.abc import Mapping
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from typing import Any, Literal

from okasa.spec.execution import Dependency, ExecSpec, RunRecord, RunSet, StorageSpec
from okasa.spec.models import (
    ConfigRef,
    DataNode,
    ExternalNode,
    FlowSpec,
    OpNode,
    StageSpec,
    VariantSetSpec,
)

__all__ = [
    "BoundData",
    "ChangeKind",
    "Check",
    "Dim",
    "DimChange",
    "EdgeView",
    "GroupView",
    "Issue",
    "Link",
    "LinkKind",
    "NodeView",
    "Row",
    "RowChange",
    "SemanticModel",
    "Status",
    "Track",
    "TrackKind",
    "TrackStep",
    "VariantSetModel",
    "VariantView",
    "worst_status",
]

Status = Literal["ok", "warn", "fail", "unknown"]

#: How a row came to be.
RowChange = Literal[
    "source",  # declared on a node without inputs
    "pass",  # carried unchanged
    "introduce",  # created by the operation
    "rename",  # new name of an input row
    "contract",  # receives a contraction
    "reduce",  # reduced and kept with length one
    "select",  # a subset of labels
    "unknown",  # the change is not stated
]

#: What happens to a row as it crosses one edge.
LinkKind = Literal["pass", "rename", "contract", "reduce", "select", "unknown"]

#: Kinds of tracks, in the order ``SemanticModel.tracks`` lists them.
TrackKind = Literal["dim", "var", "labels", "config"]

ChangeKind = Literal[
    "preserve",  # the dimension passes through
    "contract",  # removed by a weighted contraction into another dimension
    "target",  # receives a contraction
    "reduce",  # removed by a reduction
    "keep",  # reduced but kept with length one
    "introduce",  # new dimension
    "select",  # a subset of labels is kept
    "drop",  # one label is selected and the dimension goes away
    "rename",  # old name, ends here
    "renamed",  # new name, starts here
    "broadcast",  # laid over an operand that lacks it, with no data
]

#: Changes after which the dimension is gone.
ENDING: frozenset[str] = frozenset({"contract", "reduce", "drop", "rename"})
#: Changes that create a dimension that was not an input.
STARTING: frozenset[str] = frozenset({"introduce", "renamed"})

_ORDER = {"fail": 3, "warn": 2, "unknown": 1, "ok": 0}


def worst_status(statuses: list[Status] | tuple[Status, ...]) -> Status | None:
    """Return the most severe status, or None for an empty list."""
    if not statuses:
        return None
    return max(statuses, key=lambda s: _ORDER[s])


@dataclass(frozen=True)
class Dim:
    """One dimension as it appears on a node.

    Attributes
    ----------
    size
        Length, or ``None`` when unknown. Unknown is never zero.
    role
        Semantic role. It selects colour and dash pattern in the theme.
    shade
        Index inside the role family. The first dimension of a role has shade 0.
    origin
        Where the size comes from: ``declared`` on the node, ``flow`` wide,
        ``bound`` from a file, ``propagated`` from an input, ``derived`` from
        the transform, or ``unknown``.
    size_source
        Where the size is stated, for example ``README.md:110``, when the size is
        the flow-wide ``dimensions.<name>.size`` that names a ``size_source``. It
        stays while that size propagates unchanged. A figure prints such a size
        with ``*`` and a footer line.
    ragged_over
        Dimensions the length depends on. A ragged dimension has no one size, so
        ``size`` is always ``None`` and a figure prints ``ragged by <dims>``.
    """

    name: str
    size: int | None = None
    role: str = "other"
    shade: int = 0
    label: str | None = None
    symbol: str | None = None
    origin: str = "unknown"
    size_source: str | None = None
    ragged_over: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.ragged_over and self.size is not None:  # a ragged dimension has no one size
            object.__setattr__(self, "size", None)
            object.__setattr__(self, "origin", "unknown")
            object.__setattr__(self, "size_source", None)

    @property
    def known(self) -> bool:
        """True when the size is known."""
        return self.size is not None

    @property
    def size_text(self) -> str:
        """Size for printing. Unknown prints as ``?``, a ragged dimension as ``ragged by …``."""
        if self.ragged_over:
            return f"ragged by {', '.join(self.ragged_over)}"
        return "?" if self.size is None else f"{self.size:,}"

    def resized(self, size: int | None, origin: str) -> Dim:
        """Return a copy with another size.

        The size source stays only when the size is carried unchanged.
        """
        carried = size is not None and size == self.size and origin in ("propagated", "flow")
        return replace(
            self,
            size=size,
            origin=origin if size is not None else "unknown",
            size_source=self.size_source if carried else None,
        )


@dataclass(frozen=True)
class DimChange:
    """What one operation does to one dimension.

    Attributes
    ----------
    name
        The dimension this entry is about.
    kind
        See :data:`ChangeKind`.
    into
        For ``contract``: the target dimension. For ``rename``: the new name.
    source
        For ``target``: the contracted dimensions. For ``renamed``: the old name.
    before, after
        The dimension on the input side and on the output side. ``None`` when absent.
    """

    name: str
    kind: ChangeKind
    into: str | None = None
    source: tuple[str, ...] = ()
    before: Dim | None = None
    after: Dim | None = None

    @property
    def ends(self) -> bool:
        """True when the dimension is gone after the operation."""
        return self.kind in ENDING

    @property
    def starts(self) -> bool:
        """True when the dimension did not exist before the operation."""
        return self.kind in STARTING or (self.kind == "target" and self.before is None)


@dataclass(frozen=True)
class Check:
    """Result of one check.

    A check names a node, a config key, both or neither. ``key`` is a dotted
    config key path, for example ``data.kind``.
    """

    label: str
    status: Status = "unknown"
    node: str | None = None
    detail: str | None = None
    key: str | None = None


@dataclass(frozen=True)
class Row:
    """One dimension or variable of a node.

    Attributes
    ----------
    id
        ``<node id>#<name>``. In a variant set ``<variant id>/<node id>#<name>``.
    kind
        ``dim`` or ``var``. Dimensions come first, then variables.
    size
        Dimensions only. ``None`` prints ``?``.
    dtype
        Coordinate dtype of a dimension, or dtype of a variable.
    role, shade
        Dimensions only. Variables have no role.
    labels
        The known label set: a ``select`` list or quantile levels. At most 50.
    change
        How the row came to be. See :data:`RowChange`.
    origin
        Where the size comes from, as :attr:`Dim.origin`.
    """

    id: str
    node: str
    name: str
    kind: Literal["dim", "var"]
    label: str | None = None
    symbol: str | None = None
    size: int | None = None
    dtype: str | None = None
    role: str | None = None
    shade: int = 0
    labels: tuple[str, ...] | None = None
    change: RowChange = "unknown"
    origin: str = "unknown"
    ragged_over: tuple[str, ...] = ()

    @property
    def size_text(self) -> str:
        """Size for printing. Unknown prints as ``?``, a ragged dimension as ``ragged by …``."""
        if self.ragged_over:
            return f"ragged by {', '.join(self.ragged_over)}"
        return "?" if self.size is None else f"{self.size:,}"


@dataclass(frozen=True)
class Link:
    """One row crossing one edge.

    Attributes
    ----------
    id
        ``<edge key>#<source name>``, with the variant prefix in a variant set.
    edge
        Key of the edge it crosses.
    kind
        See :data:`LinkKind`.
    source
        Row id on the edge's source.
    target
        Row id on the edge's target, or ``None`` when the row does not continue
        past the target.
    """

    id: str
    edge: str
    kind: LinkKind
    source: str
    target: str | None = None


@dataclass(frozen=True)
class TrackStep:
    """One stop of a trace motion along a track.

    A motion is a sequence of stages. A stage holds every stop reached at the same
    depth of the track, and the stops of a stage have no order between them. The
    members of a ``one_of`` group that the track enters are one stop: a run takes
    one of them.

    Attributes
    ----------
    node
        Node where the marker stops. For a group stop: the chosen member, else the
        first member in flow order.
    kind
        ``start`` where the track starts. Else the kind of the link that arrives:
        ``pass`` for a row carried unchanged, or the change
        (``rename``, ``contract``, ``reduce``, ``select``, ``unknown``).
    links
        Ids of the links the marker travels to reach the stop. Empty for a start.
    end
        True when the path stops here: the row goes no further.
    group
        Id of the ``one_of`` group when the stop stands for its members, else ``None``.
    members
        The members of the group that the track enters, in flow order. Empty
        for a stop that is not a group.
    chosen
        The member that the document or the config chose, else ``None``.
    """

    node: str
    kind: Literal["start", "pass", "rename", "contract", "reduce", "select", "unknown"]
    links: tuple[str, ...] = ()
    end: bool = False
    group: str | None = None
    members: tuple[str, ...] = ()
    chosen: str | None = None


@dataclass(frozen=True)
class Track:
    """A dimension, variable, label set or config key followed through the flow.

    Attributes
    ----------
    id
        ``<kind>:<name>``, for example ``dim:GID_1`` or ``config:stats.quantiles``.
    rows, links, edges, nodes
        Ids of what the track covers, in flow order. ``links`` are the links
        whose source is a track row. ``nodes`` holds the nodes of the rows and
        of the link targets.
    starts, ends
        Ids of the nodes where the track starts and where it stops.
    summary
        One line for a legend or a tooltip.
    stages
        The stages of a trace motion, in order. Each stage holds the stops reached at
        the same depth of the track, in flow order (see :class:`TrackStep`).
    """

    id: str
    kind: TrackKind
    name: str
    label: str
    role: str | None
    rows: tuple[str, ...]
    links: tuple[str, ...]
    edges: tuple[str, ...]
    nodes: tuple[str, ...]
    starts: tuple[str, ...]
    ends: tuple[str, ...]
    summary: str
    stages: tuple[tuple[TrackStep, ...], ...] = ()


@dataclass(frozen=True)
class Issue:
    """A problem found while resolving a spec."""

    severity: Literal["error", "warning"]
    message: str
    node: str | None = None

    def __str__(self) -> str:
        return self.message


@dataclass(frozen=True)
class BoundData:
    """Metadata of a file bound to a node. It never holds array values.

    Attributes
    ----------
    format
        ``ZARR``, ``NETCDF``, ``CSV`` or ``PARQUET``.
    sizes
        Dimension name to length.
    chunks
        Dimension name to chunk length of the main variable. ``None`` when not chunked.
    lazy
        False when rows had to be scanned to get the metadata (CSV).
    extra
        Format-specific findings. Known keys:

        - ``coo``: a sparse matrix in long form, with keys ``source``, ``target``,
          ``n_source``, ``n_target``, ``nnz``, ``normalization`` (attribute of the
          file or None), ``checked`` (number of groups whose sum was checked),
          ``sums_ok`` (number of groups that sum to one) and ``read_bytes``.
        - ``grid``: index columns of a long table, as a list of ``[name, size]``.
        - ``coords``: dimension name to ``[first, last]`` labels as text.
    """

    format: str
    name: str
    path: str | None = None
    sizes: Mapping[str, int] = field(default_factory=dict)
    chunks: Mapping[str, int] | None = None
    dtype: str | None = None
    nbytes: int | None = None
    disk_bytes: int | None = None
    variables: tuple[str, ...] = ()
    attrs: Mapping[str, str] = field(default_factory=dict)
    lazy: bool = True
    extra: Mapping[str, Any] = field(default_factory=dict)

    def renamed(self, mapping: Mapping[str, str]) -> BoundData:
        """Return a copy with file dimension names mapped to spec names."""
        if not mapping:
            return self
        sizes = {mapping.get(k, k): v for k, v in self.sizes.items()}
        chunks = None
        if self.chunks is not None:
            chunks = {mapping.get(k, k): v for k, v in self.chunks.items()}
        return replace(self, sizes=sizes, chunks=chunks)


#: True while a layout draws a plan read from a document. An operation without notation then has
#: no symbol: ``ƒ`` said "an operation", which every step is, and encoded nothing.
BARE_OPS: ContextVar[bool] = ContextVar("okasa_bare_ops", default=False)


@dataclass(frozen=True)
class NodeView:
    """A node with resolved dimensions.

    Attributes
    ----------
    dims
        Dimensions of the node (for an operation: of its output).
        ``None`` means unknown.
    inputs, outputs
        Ids of neighbour nodes, in edge order.
    rank
        Layer of the node. Sources have rank 0.
    changes
        For operations: one entry per dimension that the operation touches or passes.
    input_dims
        For operations: the ordered union of the dimensions of all inputs.
    rows
        Dimensions, then variables, as :class:`Row`. An operation
        has the rows of its output and a variable row for each variable of a
        data node it feeds.
    """

    id: str
    kind: str
    spec: DataNode | OpNode | ExternalNode
    dims: tuple[Dim, ...] | None = None
    inputs: tuple[str, ...] = ()
    outputs: tuple[str, ...] = ()
    rank: int = 0
    changes: tuple[DimChange, ...] = ()
    input_dims: tuple[Dim, ...] | None = None
    bound: BoundData | None = None
    checks: tuple[Check, ...] = ()
    groups: tuple[str, ...] = ()
    resolved_glyph: str = ""
    rows: tuple[Row, ...] = ()

    @property
    def config(self) -> tuple[ConfigRef, ...]:
        """The config keys that produced the node. Empty when none is stated."""
        return tuple(self.spec.config)

    @property
    def label(self) -> str:
        """Label to print."""
        return self.spec.title

    @property
    def short(self) -> str:
        """Short label for compact nodes."""
        return self.spec.short_title

    @property
    def is_data(self) -> bool:
        return self.kind == "data"

    @property
    def is_op(self) -> bool:
        return self.kind == "op"

    @property
    def is_external(self) -> bool:
        return self.kind == "external"

    @property
    def symbol(self) -> str:
        """Operation symbol. Empty for other nodes."""
        if isinstance(self.spec, OpNode):
            if not self.spec.symbol and BARE_OPS.get():
                return ""  # a plan read from a document: no ƒ for an operation without notation
            return self.spec.symbol or "ƒ"
        return ""

    @property
    def glyph(self) -> str:
        """Effective glyph name of a data node. Empty for other nodes.

        The order is ``view.glyph``, the own glyph, the glyph of the node type,
        then ``tensor``. ``resolve`` fills it in one place.
        """
        if not isinstance(self.spec, DataNode):
            return ""
        return self.resolved_glyph or self.spec.glyph or "tensor"

    @property
    def dim_names(self) -> tuple[str, ...]:
        """Names of the dimensions. Empty when unknown."""
        return tuple(d.name for d in self.dims or ())

    @property
    def exec(self) -> ExecSpec | None:
        """How the node runs. None for data nodes and when nothing is stated."""
        return None if isinstance(self.spec, DataNode) else self.spec.exec

    @property
    def storage(self) -> StorageSpec | None:
        """Where a data node lives. None for other nodes and when nothing is stated."""
        return self.spec.storage if isinstance(self.spec, DataNode) else None

    @property
    def status(self) -> Status | None:
        """Worst status of the checks on this node. None when there are no checks."""
        return worst_status([c.status for c in self.checks])

    def dim(self, name: str) -> Dim | None:
        """Return the dimension with this name, or None."""
        for d in self.dims or ():
            if d.name == name:
                return d
        return None

    def changed(self) -> tuple[DimChange, ...]:
        """Return the changes that are not a plain pass-through."""
        return tuple(c for c in self.changes if c.kind != "preserve")

    @property
    def couples(self) -> tuple[str, ...]:
        """Dimensions an opaque operation couples. Empty for any other node."""
        return tuple(getattr(self.spec, "couples", ()) or ())

    @property
    def overlaps(self) -> bool:
        """True when the contraction of this operation may put one cell into two targets."""
        return bool(getattr(getattr(self.spec, "transform", None), "overlap", False))

    def decided_by(self, name: str) -> str | None:
        """The id of the array whose values decide the labels kept of dimension ``name``."""
        decided = getattr(getattr(self.spec, "transform", None), "select_by", None) or {}
        return decided.get(name)


@dataclass(frozen=True)
class EdgeView:
    """An edge with the dimensions it carries (those of its source).

    ``dependency`` is the scheduler condition of a control edge, for example ``afterok``.
    ``links`` are the rows that cross the edge. Control and reference
    edges have none.
    """

    source: str
    target: str
    kind: str = "data"
    port: str | None = None
    label: str | None = None
    dims: tuple[Dim, ...] | None = None
    dependency: Dependency | None = None
    links: tuple[Link, ...] = ()

    @property
    def key(self) -> str:
        base = f"{self.source}->{self.target}"
        return f"{base}:{self.port}" if self.port else base


@dataclass(frozen=True)
class GroupView:
    """A group. ``default`` is always set for ``one_of`` groups.

    When the spec names no default, ``default`` is the first member, for routing
    and the main path. ``default_declared`` says whether the spec named it. Only
    a declared default carries the default mark in a figure.
    """

    id: str
    kind: str
    members: tuple[str, ...]
    label: str | None = None
    sublabel: str | None = None
    tag: str | None = None
    default: str | None = None
    default_declared: bool = False

    @property
    def declared_default(self) -> str | None:
        """The default member when the spec names it, else ``None``."""
        return self.default if self.default_declared else None

    @property
    def title(self) -> str:
        return self.label or self.id


@dataclass(frozen=True)
class SemanticModel:
    """A resolved flow. This is what a flow layout receives.

    Attributes
    ----------
    mode
        ``concept`` when no data is bound. ``inspect`` when files or checks are attached.
    nodes
        All nodes in topological order. Ties keep the order of the spec.
    dims
        Every dimension of the flow, in lane order. The size is set only when
        one size holds on every node.
    main_path
        Node ids of the main line through the flow. Linear layouts follow it.
    runs
        Run records attached to the flow, or ``None``. Timelines read them.
    tracks
        Every track of the flow: by kind (``dim``, ``var``,
        ``labels``, ``config``), then in flow order.
    plan
        The plan of a run attached to the flow, or ``None``.
        Layouts get it, or a concept plan, with :func:`okasa.provenance.plan_for`.
    file_plan
        The plan of the spec file the flow was read from, or ``None``. It holds the sizes the
        spec declares. It is no run: nothing else reads it, and :func:`okasa.provenance.plan_for`
        returns it when no plan is attached.
    """

    spec: FlowSpec
    mode: Literal["concept", "inspect"]
    nodes: tuple[NodeView, ...]
    edges: tuple[EdgeView, ...]
    groups: tuple[GroupView, ...]
    dims: tuple[Dim, ...]
    main_path: tuple[str, ...]
    checks: tuple[Check, ...] = ()
    issues: tuple[Issue, ...] = ()
    runs: RunSet | None = None
    tracks: tuple[Track, ...] = ()
    plan: Any = None
    file_plan: Any = None
    _index: dict[str, NodeView] = field(default_factory=dict, repr=False, compare=False)
    _rows: dict[str, Row] = field(default_factory=dict, init=False, repr=False, compare=False)
    _links: dict[str, Link] = field(default_factory=dict, init=False, repr=False, compare=False)
    _tracks: dict[str, Track] = field(default_factory=dict, init=False, repr=False, compare=False)
    _edges: dict[str, EdgeView] = field(default_factory=dict, init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        self._index.update({n.id: n for n in self.nodes})
        self._rows.update({r.id: r for n in self.nodes for r in n.rows})
        self._links.update({k.id: k for e in self.edges for k in e.links})
        self._tracks.update({t.id: t for t in self.tracks})
        self._edges.update({e.key: e for e in self.edges})

    @property
    def id(self) -> str:
        return self.spec.id

    @property
    def title(self) -> str:
        return self.spec.title

    @property
    def subtitle(self) -> str | None:
        return self.spec.subtitle

    @property
    def inspecting(self) -> bool:
        """True in inspect mode."""
        return self.mode == "inspect"

    def node(self, node_id: str) -> NodeView:
        """Return the node with this id."""
        try:
            return self._index[node_id]
        except KeyError:
            raise KeyError(f"flow {self.id!r} has no node {node_id!r}") from None

    def dim(self, name: str) -> Dim:
        """Return the flow-wide view of a dimension."""
        for d in self.dims:
            if d.name == name:
                return d
        raise KeyError(f"flow {self.id!r} has no dimension {name!r}")

    def edge(self, key: str) -> EdgeView:
        """Return the edge with this key, for example ``tree->apply:values``."""
        try:
            return self._edges[key]
        except KeyError:
            known = ", ".join(self._edges) or "none"
            raise KeyError(f"flow {self.id!r} has no edge {key!r}. Edges: {known}") from None

    def row(self, row_id: str) -> Row:
        """Return the row with this id, for example ``tree#hierid``."""
        try:
            return self._rows[row_id]
        except KeyError:
            node = row_id.rpartition("#")[0].rpartition("/")[2]
            hint = "Row ids are '<node id>#<name>'"
            if node in self._index:
                rows = ", ".join(r.id for r in self._index[node].rows) or "none"
                hint = f"Rows of {node!r}: {rows}"
            raise KeyError(f"flow {self.id!r} has no row {row_id!r}. {hint}") from None

    def link(self, link_id: str) -> Link:
        """Return the link with this id, for example ``tree->apply:values#hierid``."""
        try:
            return self._links[link_id]
        except KeyError:
            key = link_id.rpartition("#")[0]
            key = key.split("/", 1)[1] if "/" in key.split("->", 1)[0] else key
            hint = "Link ids are '<edge key>#<row name>'"
            if key in self._edges:
                links = ", ".join(k.id for k in self._edges[key].links) or "none"
                hint = f"Links of {key!r}: {links}"
            raise KeyError(f"flow {self.id!r} has no link {link_id!r}. {hint}") from None

    def track(self, track_id: str) -> Track:
        """Return the track with this id, for example ``dim:GID_1``."""
        try:
            return self._tracks[track_id]
        except KeyError:
            known = ", ".join(self._tracks) or "none"
            raise KeyError(f"flow {self.id!r} has no track {track_id!r}. Tracks: {known}") from None

    def predecessors(self, node_id: str) -> tuple[NodeView, ...]:
        return tuple(self.node(i) for i in self.node(node_id).inputs)

    def successors(self, node_id: str) -> tuple[NodeView, ...]:
        return tuple(self.node(i) for i in self.node(node_id).outputs)

    def group(self, group_id: str) -> GroupView:
        for g in self.groups:
            if g.id == group_id:
                return g
        raise KeyError(f"flow {self.id!r} has no group {group_id!r}")

    def groups_of(self, node_id: str, kind: str | None = None) -> tuple[GroupView, ...]:
        """Return the groups that contain a node, optionally of one kind."""
        return tuple(
            g for g in self.groups if node_id in g.members and (kind is None or g.kind == kind)
        )

    def alternatives(self, node_id: str) -> tuple[NodeView, ...]:
        """Return the other members of the ``one_of`` groups of a node."""
        seen: list[str] = []
        for g in self.groups_of(node_id, "one_of"):
            seen.extend(m for m in g.members if m != node_id and m not in seen)
        return tuple(self.node(i) for i in seen)

    def is_default(self, node_id: str) -> bool:
        """False when the node is a non-default member of a ``one_of`` group."""
        return all(g.default == node_id for g in self.groups_of(node_id, "one_of"))

    def runs_of(self, node_id: str) -> tuple[RunRecord, ...]:
        """Return the run records of a node, in file order. Empty without runs."""
        if self.runs is None:
            return ()
        return tuple(r for r in self.runs.records if r.node == node_id)

    @property
    def has_exec(self) -> bool:
        """True when any node states how it runs or where it is stored."""
        return any(n.exec is not None or n.storage is not None for n in self.nodes)

    @property
    def ranks(self) -> tuple[tuple[NodeView, ...], ...]:
        """Nodes grouped by rank."""
        depth = max((n.rank for n in self.nodes), default=-1) + 1
        return tuple(tuple(n for n in self.nodes if n.rank == r) for r in range(depth))

    @property
    def status(self) -> Status | None:
        """Worst status of all checks. None when there are no checks."""
        return worst_status([c.status for c in self.checks])


@dataclass(frozen=True)
class VariantView:
    """One variant, resolved and aligned to the shared stages.

    Attributes
    ----------
    model
        The variant as a stand-alone resolved flow.
    stage_nodes
        Stage id to the data node at that stage. ``None`` when the variant has none.
    stage_ops
        Stage id to the operations that lead into that stage, in order.
    """

    id: str
    label: str
    note: str | None
    model: SemanticModel
    stage_nodes: Mapping[str, NodeView | None]
    stage_ops: Mapping[str, tuple[NodeView, ...]]

    def dims_at(self, stage_id: str) -> tuple[Dim, ...]:
        """Dimensions of the variant at a stage. Empty when the stage is absent."""
        node = self.stage_nodes.get(stage_id)
        return tuple(node.dims or ()) if node is not None else ()


@dataclass(frozen=True)
class VariantSetModel:
    """A resolved variant set. This is what a comparison layout receives.

    Attributes
    ----------
    dims
        Every dimension used by any variant, in a fixed order.
    baseline
        Id of the variant the others are compared with.
    """

    spec: VariantSetSpec
    mode: Literal["concept", "inspect"]
    stages: tuple[StageSpec, ...]
    variants: tuple[VariantView, ...]
    dims: tuple[Dim, ...]
    baseline: str
    issues: tuple[Issue, ...] = ()
    checks: tuple[Check, ...] = ()

    @property
    def id(self) -> str:
        return self.spec.id

    @property
    def title(self) -> str:
        return self.spec.title

    @property
    def subtitle(self) -> str | None:
        return self.spec.subtitle

    @property
    def inspecting(self) -> bool:
        """True in inspect mode."""
        return self.mode == "inspect"

    def variant(self, variant_id: str) -> VariantView:
        for v in self.variants:
            if v.id == variant_id:
                return v
        raise KeyError(f"variant set {self.id!r} has no variant {variant_id!r}")

    def dim(self, name: str) -> Dim:
        for d in self.dims:
            if d.name == name:
                return d
        raise KeyError(f"variant set {self.id!r} has no dimension {name!r}")

    def added(self, variant_id: str, stage_id: str) -> tuple[str, ...]:
        """Dimensions present in the variant but not in the baseline at a stage."""
        base = {d.name for d in self.variant(self.baseline).dims_at(stage_id)}
        mine = self.variant(variant_id).dims_at(stage_id)
        return tuple(d.name for d in mine if d.name not in base)

    def removed(self, variant_id: str, stage_id: str) -> tuple[str, ...]:
        """Dimensions present in the baseline but not in the variant at a stage."""
        mine = {d.name for d in self.variant(variant_id).dims_at(stage_id)}
        base = self.variant(self.baseline).dims_at(stage_id)
        return tuple(d.name for d in base if d.name not in mine)

    def _op_ids(self, variant_id: str) -> set[str]:
        """Ids of every operation of a variant, at any stage."""
        view = self.variant(variant_id)
        found = {n.id for ops in view.stage_ops.values() for n in ops}
        return found | {n.id for n in view.model.nodes if n.kind == "op"}

    def skipped(self, variant_id: str, stage_id: str) -> tuple[NodeView, ...]:
        """Baseline operations into a stage that the variant does not have at all.

        An operation the variant has at another stage is moved, not skipped: see :meth:`moved`.
        """
        mine = self._op_ids(variant_id)
        base = self.variant(self.baseline).stage_ops.get(stage_id, ())
        return tuple(n for n in base if n.id not in mine)

    def moved(self, variant_id: str, stage_id: str) -> tuple[NodeView, ...]:
        """Operations of the variant into a stage that the baseline has into another stage."""
        if variant_id == self.baseline:
            return ()
        base_here = {n.id for n in self.variant(self.baseline).stage_ops.get(stage_id, ())}
        base_all = self._op_ids(self.baseline)
        mine = self.variant(variant_id).stage_ops.get(stage_id, ())
        return tuple(n for n in mine if n.id not in base_here and n.id in base_all)
