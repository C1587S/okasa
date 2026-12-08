"""A small layered layout for directed acyclic graphs.

The method follows Sugiyama. It has four steps:

1. Rank assignment. Each node gets a layer by the longest path, or a given one.
2. Long edges get one virtual node per crossed layer, so they run between nodes.
3. Ordering. Barycenter sweeps reduce crossings. Nodes with the same cluster stay
   adjacent inside a layer.
4. Coordinates. Each layer is packed without overlap and pulled towards the
   median of its neighbours, so chains come out straight.

The module is pure Python and deterministic. Equal input gives equal output.
Nothing depends on dict order, set order or hashing. Ties break by input order.

Two axes appear in the code. The *layer axis* is the direction of flow. The
*cross axis* runs inside a layer. For ``LR`` the layer axis is x. For ``TB`` it
is y.

Example
-------
>>> nodes = [LayerNode("a", 40, 20), LayerNode("b", 40, 20)]
>>> layout = layered_layout(nodes, [("a", "b")])
>>> layout.boxes["b"].x > layout.boxes["a"].x2
True
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from okasa.scene.primitives import Box
from okasa.scene.wires import WIRE_LANE, WIRE_RADIUS, lane_ranks, orthogonal_path

__all__ = [
    "LayerNode",
    "LayeredLayout",
    "Row",
    "layered_layout",
    "route_angle",
    "route_path",
]

Point = tuple[float, float]

#: Cross-axis size of a virtual node, which carries a long edge through a layer.
_VIRTUAL = 8.0
#: Gap between a virtual node and its neighbours in a layer.
_VIRTUAL_GAP = 10.0
#: Largest distance between two ports on one side of a node.
_PORT_STEP = 10.0
_SWEEPS = 12
_ROUNDS = 10


@dataclass(frozen=True)
class LayerNode:
    """A node to place.

    Attributes
    ----------
    id
        Unique id.
    w, h
        Size in pixels.
    rank
        Fixed layer, or ``None`` to compute it by the longest path.
    cluster
        Nodes of one layer with the same cluster stay adjacent when possible.
    anchor
        Position of the ports along the cross axis, measured from the start of
        the node (top for ``LR``, left for ``TB``). ``None`` means the middle.
        Use it for a node whose connection point is not its centre.
    span
        Length along the cross axis over which several ports are spread.
        ``None`` means the whole cross size of the node.
    side
        For ``TB`` and ``orthogonal``: ``(offset, half)``. A secondary input enters
        the node from the side, at ``offset`` from the top of the node and ``half``
        from its centre line. ``None`` means every input enters at the top.
    mark
        For ``TB``: height of a line in the node, measured from its top, for example
        the foot of its glyph. When every node of a layer has one, they hang from
        one common line instead of sitting centred in the layer.
    """

    id: str
    w: float
    h: float
    rank: int | None = None
    cluster: str | None = None
    anchor: float | None = None
    span: float | None = None
    side: tuple[float, float] | None = None
    mark: float | None = None


@dataclass(frozen=True)
class Row:
    """One row of a wrapped layout (see :mod:`okasa.scene.rows`).

    Attributes
    ----------
    first, last
        First and last layer of the row.
    top, bottom
        Vertical extent of the row content, in the coordinates of the layout.
    left, right
        Horizontal extent of the layers of the row.
    """

    first: int
    last: int
    top: float
    bottom: float
    left: float
    right: float


@dataclass(frozen=True)
class LayeredLayout:
    """The result of :func:`layered_layout`.

    Attributes
    ----------
    boxes
        Node id to its placed box.
    routes
        Edge ``(source, target)`` to waypoints from the source port to the target
        port. Long edges pass through flat runs inside the layers they cross.
    ranks
        Node id to its layer.
    layers
        Node ids of each layer, in cross-axis order.
    width, height
        Size of the box that holds all nodes, measured from the origin.
    direction
        ``LR`` or ``TB``.
    starts, depths
        Start and size of every layer along the layer axis.
    rows
        Empty for a layout of one row. A wrapped layout lists its rows.
    entries
        For an edge between rows, the corner where it turns into its target row.
    keeps
        For every layer, the room before and after it along the layer axis in
        which edges run straight. Edges bend only between these zones.
    steps
        For every route, the layer that each of its points belongs to.
    spine
        Node ids of the main chain, in flow order. Empty unless ``orthogonal``.
    """

    boxes: dict[str, Box]
    routes: dict[tuple[str, str], tuple[Point, ...]]
    width: float
    height: float
    direction: str
    ranks: dict[str, int]
    layers: tuple[tuple[str, ...], ...]
    starts: tuple[float, ...] = ()
    depths: tuple[float, ...] = ()
    rows: tuple[Row, ...] = ()
    entries: dict[tuple[str, str], Point] = field(default_factory=dict)
    keeps: tuple[tuple[float, float], ...] = ()
    steps: dict[tuple[str, str], tuple[int, ...]] = field(default_factory=dict)
    spine: tuple[str, ...] = ()

    def bend(self, layer: int) -> tuple[float, float]:
        """The room after ``layer`` in which edges may bend, along the layer axis."""
        keep = self.keeps or tuple((0.0, 0.0) for _ in self.starts)
        lo = self.starts[layer] + self.depths[layer] + keep[layer][1]
        if layer + 1 < len(self.starts):
            return lo, self.starts[layer + 1] - keep[layer + 1][0]
        return lo, lo + 40.0


def route_path(
    points: Sequence[Point],
    direction: str = "LR",
    *,
    trim: float = 0.0,
    radius: float = WIRE_RADIUS,
) -> str:
    """Return the SVG path of a route: straight runs with rounded corners.

    The path is always orthogonal. A diagonal step between two waypoints gets an
    elbow halfway along the layer axis.

    Parameters
    ----------
    trim
        Shorten the end of the path along its last run. Use it to leave room for
        an arrow head: the run stops ``trim`` before the tip.
    radius
        Corner radius.
    """
    pts = _unjog(_dedupe(_orthogonal(points, direction == "TB")))
    if len(pts) < 2:
        return ""
    d, _, _ = orthogonal_path(pts, trim / 0.8, radius)
    return d


def route_angle(points: Sequence[Point]) -> float:
    """Direction of the last run of a route, in radians, for the arrow head."""
    pts = _dedupe(points)
    if len(pts) < 2:
        return 0.0
    (ax, ay), (bx, by) = pts[-2], pts[-1]
    return math.atan2(by - ay, bx - ax)


#: A step between two runs that is shorter than this is no step: the runs join.
JOG = 3.0


def _unjog(pts: list[Point]) -> list[Point]:
    """Remove steps of a few pixels between two parallel runs. The tip stays where it is."""
    pts = list(pts)
    for _ in range(len(pts)):
        for i in range(1, len(pts) - 2):
            a, b = pts[i], pts[i + 1]
            if not 0.0 < math.dist(a, b) < JOG:
                continue
            axis = 0 if abs(a[1] - b[1]) < 1e-6 else 1  # the step is along this axis
            if i + 2 == len(pts) - 1:  # the last run holds the tip: move the run before
                for j in (i - 1, i):
                    q = list(pts[j])
                    q[axis] = b[axis]
                    pts[j] = (q[0], q[1])
            else:
                for j in (i + 1, i + 2):
                    q = list(pts[j])
                    q[axis] = a[axis]
                    pts[j] = (q[0], q[1])
            pts = _dedupe(pts)
            break
        else:
            break
    return pts


def _orthogonal(points: Sequence[Point], tb: bool) -> list[Point]:
    out: list[Point] = []
    for p in points:
        if out and not _straight(out[-1], p):
            (x1, y1), (x2, y2) = out[-1], p
            if tb:
                out += [(x1, (y1 + y2) / 2), (x2, (y1 + y2) / 2)]
            else:
                out += [((x1 + x2) / 2, y1), ((x1 + x2) / 2, y2)]
        out.append(p)
    return out


def _straight(a: Point, b: Point) -> bool:
    return abs(a[0] - b[0]) < 1e-6 or abs(a[1] - b[1]) < 1e-6


def _dedupe(points: Sequence[Point]) -> list[Point]:
    out: list[Point] = []
    for p in points:
        if not out or abs(out[-1][0] - p[0]) > 1e-6 or abs(out[-1][1] - p[1]) > 1e-6:
            out.append(p)
    return out


# ---------------------------------------------------------------------- ranks


def _assign_ranks(nodes: Sequence[LayerNode], edges: Sequence[tuple[str, str]]) -> list[int]:
    index = {n.id: i for i, n in enumerate(nodes)}
    preds: list[list[int]] = [[] for _ in nodes]
    succs: list[list[int]] = [[] for _ in nodes]
    for s, t in edges:
        preds[index[t]].append(index[s])
        succs[index[s]].append(index[t])
    indegree = [len(p) for p in preds]
    ready = [i for i, d in enumerate(indegree) if d == 0]
    order: list[int] = []
    while ready:
        i = ready.pop(0)
        order.append(i)
        for j in succs[i]:
            indegree[j] -= 1
            if indegree[j] == 0:
                ready.append(j)
    if len(order) != len(nodes):
        raise ValueError("the graph has a cycle")
    rank = [0] * len(nodes)
    for i in order:
        base = max((rank[p] + 1 for p in preds[i]), default=0)
        given = nodes[i].rank
        if given is not None:
            if given < base:
                raise ValueError(
                    f"node {nodes[i].id!r} has rank {given}, but its inputs need {base}"
                )
            rank[i] = given
        else:
            rank[i] = base
    return rank


# ------------------------------------------------------------------- ordering


class _Graph:
    """Real and virtual nodes as integers. Real nodes come first, in input order."""

    def __init__(
        self,
        nodes: Sequence[LayerNode],
        edges: Sequence[tuple[str, str]],
        detached: frozenset[tuple[str, str]] = frozenset(),
    ) -> None:
        self.nodes = nodes
        self.n_real = len(nodes)
        self.rank = _assign_ranks(nodes, edges)
        self.cluster: list[str | None] = [n.cluster for n in nodes]
        self.chains: list[tuple[int, list[int], int]] = []  # source, virtual ids, target
        self.preds: list[list[int]] = [[] for _ in nodes]
        self.succs: list[list[int]] = [[] for _ in nodes]
        self.detached: list[bool] = []
        index = {n.id: i for i, n in enumerate(nodes)}
        for s, t in edges:
            a, b = index[s], index[t]
            self.detached.append((s, t) in detached)
            if (s, t) in detached:  # drawn by the caller: no lanes, no pull on the order
                self.chains.append((a, [], b))
                continue
            chain = [a]
            for layer in range(self.rank[a] + 1, self.rank[b]):
                self.rank.append(layer)
                self.cluster.append(None)
                self.preds.append([])
                self.succs.append([])
                chain.append(len(self.rank) - 1)
            chain.append(b)
            for u, v in itertools.pairwise(chain):
                self.succs[u].append(v)
                self.preds[v].append(u)
            self.chains.append((a, chain[1:-1], b))
        self.count = len(self.rank)
        depth = max(self.rank, default=-1) + 1
        self.layers: list[list[int]] = [[] for _ in range(depth)]
        for i in range(self.count):
            self.layers[self.rank[i]].append(i)

    def segments(self, layer: int) -> list[tuple[int, int]]:
        return [(u, v) for u in self.layers[layer] for v in self.succs[u]]


def _group_units(layer: list[int], cluster: list[str | None]) -> list[list[int]]:
    """Split a layer into units. A unit is one node or all nodes of one cluster."""
    units: list[list[int]] = []
    where: dict[str, int] = {}
    for i in layer:
        name = cluster[i]
        if name is None:
            units.append([i])
        elif name in where:
            units[where[name]].append(i)
        else:
            where[name] = len(units)
            units.append([i])
    return units


def _sort_layer(layer: list[int], bary: dict[int, float], cluster: list[str | None]) -> list[int]:
    pos = {v: k for k, v in enumerate(layer)}
    units = _group_units(layer, cluster)
    keyed = []
    for unit in units:
        unit.sort(key=lambda v: (bary[v], pos[v]))
        mean = sum(bary[v] for v in unit) / len(unit)
        keyed.append((mean, pos[unit[0]], unit))
    keyed.sort(key=lambda k: (k[0], k[1]))
    return [v for _, _, unit in keyed for v in unit]


def _crossings(graph: _Graph, pos: list[int]) -> int:
    total = 0
    for layer in range(len(graph.layers) - 1):
        segs = [(pos[u], pos[v]) for u, v in graph.segments(layer)]
        for i, (a1, b1) in enumerate(segs):
            for a2, b2 in segs[i + 1 :]:
                if (a1 - a2) * (b1 - b2) < 0:
                    total += 1
    return total


def _positions(graph: _Graph) -> list[int]:
    pos = [0] * graph.count
    for layer in graph.layers:
        for k, v in enumerate(layer):
            pos[v] = k
    return pos


def _order(graph: _Graph) -> None:
    """Reduce crossings with barycenter sweeps. Keep the best order found."""
    layers = graph.layers
    if len(layers) < 2:
        return
    for k, layer in enumerate(layers):  # clusters adjacent from the start
        layers[k] = [v for unit in _group_units(layer, graph.cluster) for v in unit]
    best = [list(layer) for layer in layers]
    best_score = _crossings(graph, _positions(graph))
    for sweep in range(_SWEEPS):
        down = sweep % 2 == 0
        pos = _positions(graph)
        rng = range(1, len(layers)) if down else range(len(layers) - 2, -1, -1)
        for k in rng:
            neighbours = graph.preds if down else graph.succs
            bary = {}
            for v in layers[k]:
                ns = neighbours[v]
                bary[v] = sum(pos[u] for u in ns) / len(ns) if ns else float(pos[v])
            layers[k] = _sort_layer(layers[k], bary, graph.cluster)
            for i, v in enumerate(layers[k]):
                pos[v] = i
        score = _crossings(graph, _positions(graph))
        if score < best_score:
            best, best_score = [list(layer) for layer in layers], score
        if best_score == 0:
            break
    graph.layers = best


def _keep_columns_in_order(graph: _Graph, groups: dict[int, list[int]]) -> None:
    """Order the members of straight columns the same way in every layer.

    Two columns that are both straight cannot swap sides between layers. The
    slots that column members take in a layer stay, and the members are put in
    the order of their columns.
    """
    unique = list({id(g): g for g in groups.values()}.values())
    if len(unique) < 2:
        return
    where: dict[int, int] = {}
    for k, g in enumerate(unique):
        for v in g:
            where[v] = k
    sums = [0.0] * len(unique)
    counts = [0] * len(unique)
    for layer in graph.layers:
        for i, v in enumerate(layer):
            c = where.get(v)
            if c is not None:
                sums[c] += i / max(len(layer) - 1, 1)
                counts[c] += 1
    key = [sums[k] / counts[k] if counts[k] else 0.0 for k in range(len(unique))]
    for layer in graph.layers:
        slots = [i for i, v in enumerate(layer) if v in where]
        members = sorted((layer[i] for i in slots), key=lambda v: (key[where[v]], slots[0]))
        for i, v in zip(slots, members, strict=True):
            layer[i] = v


# ---------------------------------------------------------------- coordinates


def _isotonic(desired: list[float], weight: list[float], gap: list[float]) -> list[float]:
    """Positions closest to ``desired`` (weighted least squares) that keep order.

    ``gap[i]`` is the least distance between item i and item i + 1.
    """
    n = len(desired)
    offset = [0.0] * n
    for i in range(1, n):
        offset[i] = offset[i - 1] + gap[i - 1]
    blocks: list[list[float]] = []  # weighted sum, weight, count
    for i in range(n):
        blocks.append([weight[i] * (desired[i] - offset[i]), weight[i], 1.0])
        while len(blocks) > 1 and blocks[-2][0] / blocks[-2][1] > blocks[-1][0] / blocks[-1][1]:
            top = blocks.pop()
            blocks[-1][0] += top[0]
            blocks[-1][1] += top[1]
            blocks[-1][2] += top[2]
    out: list[float] = []
    for total, w, count in blocks:
        out.extend([total / w] * int(count))
    return [q + o for q, o in zip(out, offset, strict=True)]


def _median(values: list[float]) -> float:
    ordered = sorted(values)
    m = len(ordered) // 2
    return ordered[m] if len(ordered) % 2 else (ordered[m - 1] + ordered[m]) / 2


def _cross_axis(
    graph: _Graph,
    above: list[float],
    below: list[float],
    node_gap: float,
    cluster_pad: tuple[float, float],
    lane_gap: float = _VIRTUAL_GAP,
    column: dict[int, list[int]] | None = None,
    soft: dict[int, list[int]] | None = None,
    pad: Sequence[float] | None = None,
) -> list[float]:
    """Return the cross position of the port line of every node.

    ``column`` groups end on one exact cross position. ``soft`` groups are pulled
    together. ``pad`` is extra room that a node needs on both sides.
    """
    n_real = graph.n_real
    layers = graph.layers
    pos = [0.0] * graph.count

    def gap(a: int, b: int) -> float:
        if a >= n_real and b >= n_real:
            return lane_gap
        base = node_gap if a < n_real and b < n_real else max(lane_gap, node_gap / 2)
        if graph.cluster[a] != graph.cluster[b]:
            if graph.cluster[a] is not None:
                base += cluster_pad[1]
            if graph.cluster[b] is not None:
                base += cluster_pad[0]
        return base

    room = list(pad) if pad is not None else [0.0] * graph.count

    def separations(layer: list[int]) -> list[float]:
        return [
            below[a] + room[a] + gap(a, b) + room[b] + above[b]
            for a, b in itertools.pairwise(layer)
        ]

    for layer in layers:  # start packed
        packed = _isotonic([0.0] * len(layer), [1.0] * len(layer), separations(layer))
        for v, p in zip(layer, packed, strict=True):
            pos[v] = p

    def place(layer: list[int], strict: bool = False) -> None:
        desired, weight = [], []
        for v in layer:
            ns = [pos[u] for u in graph.preds[v]] + [pos[u] for u in graph.succs[v]]
            want = _median(ns) if ns else pos[v]
            w = (3.0 if v >= n_real else 1.0) if ns else 0.2
            if column and v in column:  # nodes of one column pull each other into line
                mean = sum(pos[u] for u in column[v]) / len(column[v])
                want, w = (mean, 1e5) if strict else ((want + 4 * mean) / 5, 5.0)
            elif soft and v in soft:
                mean = sum(pos[u] for u in soft[v]) / len(soft[v])
                want, w = (want + 2 * mean) / 3, 3.0
            desired.append(want)
            weight.append(w)
        for v, p in zip(layer, _isotonic(desired, weight, separations(layer)), strict=True):
            pos[v] = p

    for _ in range(_ROUNDS):
        for layer in layers:
            place(layer)
        for layer in reversed(layers):
            place(layer)
    if column:
        for k in range(120):
            for layer in layers:
                place(layer, True)
            if k >= 3 and all(
                max(pos[u] for u in col) - min(pos[u] for u in col) < 0.01
                for col in column.values()
            ):
                break
        for col in {id(c): c for c in column.values()}.values():
            if max(pos[u] for u in col) - min(pos[u] for u in col) < 0.05:
                mean = sum(pos[u] for u in col) / len(col)
                for u in col:
                    pos[u] = mean  # the rest of the error is no reason for a jog
    return pos


# ----------------------------------------------------------------- wires

#: Distance between a side wire and the body of its node.
SIDE_GAP = 16.0
#: Two runs of one lane that end nearer than this look like one wire: they take two lanes.
APART = 10 * WIRE_LANE
#: Least room between a channel and the edge of its gap.
CHANNEL_MARGIN = 12.0


def _primaries(graph: _Graph, edges: Sequence[tuple[str, str]]) -> tuple[dict[int, int], list[int]]:
    """The primary input edge of each node, and the edges of the spine.

    The primary input of a node is the edge from the end of the longest chain. Ties
    go to the nearer layer, then to the first edge. The spine follows primary
    inputs back from the end of the longest chain.
    """
    n = graph.n_real
    depth = [1] * n
    prime: dict[int, int] = {}
    order = sorted(range(n), key=lambda i: (graph.rank[i], i))
    into: list[list[int]] = [[] for _ in range(n)]
    for k, (_, _, b) in enumerate(graph.chains):
        if not graph.detached[k]:
            into[b].append(k)
    for v in order:
        best: tuple[int, int, int] | None = None
        for k in into[v]:
            a = graph.chains[k][0]
            key = (-depth[a], graph.rank[v] - graph.rank[a], k)
            if best is None or key < best:
                best = key
        if best is not None:
            prime[v] = best[2]
            depth[v] = 1 + depth[graph.chains[best[2]][0]]
    has_out = {graph.chains[k][0] for k in range(len(edges)) if not graph.detached[k]}
    sinks = [i for i in range(n) if i not in has_out]
    if not sinks:
        return prime, []
    end = max(sinks, key=lambda i: (depth[i], i))
    spine: list[int] = []
    while end in prime:
        k = prime[end]
        spine.append(k)
        end = graph.chains[k][0]
    spine.reverse()
    return prime, spine


def _merge_groups(groups: Sequence[Sequence[int]], rank: Sequence[int]) -> list[list[int]]:
    """Join groups that share a member, in order of priority.

    Two nodes of one layer never share a group: a member that would break this is
    left out. Earlier groups win.
    """
    comps: list[list[int]] = []
    where: dict[int, int] = {}
    for g in groups:
        target: int | None = None
        for x in g:
            k = where.get(x)
            if target is None:
                if k is None:
                    comps.append([x])
                    k = len(comps) - 1
                    where[x] = k
                target = k
                continue
            if k == target:
                continue
            mine = {rank[u] for u in comps[target]}
            theirs = comps[k] if k is not None else [x]
            if mine & {rank[u] for u in theirs}:
                continue
            for u in theirs:
                where[u] = target
            comps[target] += theirs
            if k is not None:
                comps[k] = []
    return [c for c in comps if len(c) > 1]


def _chain_groups(
    graph: _Graph, prime: dict[int, int], spine: list[int]
) -> tuple[list[int], list[list[int]]]:
    """The nodes of the spine, and the other chains of primary inputs, as groups."""

    def nodes_of(k: int) -> list[int]:
        a, virtual, b = graph.chains[k]
        return [a, *virtual, b]

    spine_nodes: list[int] = []
    for k in spine:
        spine_nodes += [v for v in nodes_of(k) if v not in spine_nodes]
    used = {graph.chains[k][0] for k in spine}
    linked: list[list[int]] = []
    for v in sorted(prime, key=lambda i: (graph.rank[i], i)):
        k = prime[v]
        if k in spine or graph.chains[k][0] in used:
            continue
        used.add(graph.chains[k][0])
        linked.append(nodes_of(k))
    return spine_nodes, _merge_groups(linked, graph.rank)


@dataclass
class _Item:
    """The horizontal runs that one gap holds for one source."""

    start: float
    ends: list[float]
    lane: int = 0

    @property
    def lo(self) -> float:
        return min([self.start, *self.ends])

    @property
    def hi(self) -> float:
        return max([self.start, *self.ends])


def _lane_cost(order: Sequence[int], items: Sequence[_Item]) -> int:
    total = 0
    for pos, i in enumerate(order):
        for j in order[pos + 1 :]:
            a, b = items[i], items[j]  # a lies nearer the start side
            if a.lo + 0.5 < b.start < a.hi - 0.5:
                total += 1
            total += sum(1 for e in a.ends if b.lo + 0.5 < e < b.hi - 0.5)
            if any(abs(e - b.start) < 0.5 for e in a.ends):
                total += 1000  # the end of a would run along the start of b
    return total


def _lane_order(items: Sequence[_Item]) -> list[int]:
    """Items from the start side to the far side, with the fewest crossings."""
    n = len(items)
    if n <= 6:
        perms = [list(p) for p in itertools.permutations(range(n))]
        return min(perms, key=lambda p: (_lane_cost(p, items), p))
    spans = [(it.start, max(it.ends, key=lambda e: abs(e - it.start))) for it in items]
    ranks = lane_ranks(spans, False)
    order = sorted(range(n), key=lambda i: (ranks[i], i))
    improved = True
    while improved:
        improved = False
        for k in range(n - 1):
            swapped = [*order[:k], order[k + 1], order[k], *order[k + 2 :]]
            if _lane_cost(swapped, items) < _lane_cost(order, items):
                order, improved = swapped, True
    return order


def _assign_lanes(items: Sequence[_Item]) -> int:
    """Set ``lane`` of every item. Return the number of lanes."""
    count = 0
    placed: list[tuple[_Item, int]] = []
    for i in _lane_order(items):
        it = items[i]
        lane = 0
        for other, k in placed:
            if it.lo <= other.hi + APART and other.lo <= it.hi + APART:
                lane = max(lane, k + 1)
        placed.append((it, lane))
        it.lane = lane
        count = max(count, lane + 1)
    return count


def _channels(lo: float, hi: float, count: int) -> list[float]:
    """``count`` channel positions on multiples of one lane, centred in the gap lo to hi."""
    first = math.ceil((lo + CHANNEL_MARGIN) / WIRE_LANE)
    last = math.floor((hi - CHANNEL_MARGIN) / WIRE_LANE)
    free = last - first + 1
    if free < count:  # too tight for the grid: spread evenly
        return [lo + (hi - lo) * (k + 1) / (count + 1) for k in range(count)]
    start = first + round((free - count) * 0.67)  # nearer the target: crossings sit mid-run
    return [(start + k) * WIRE_LANE for k in range(count)]


# ------------------------------------------------------------------- the main


def layered_layout(
    nodes: Sequence[LayerNode],
    edges: Sequence[tuple[str, str]],
    *,
    direction: str = "LR",
    rank_gap: float = 64.0,
    node_gap: float = 28.0,
    origin: Point = (0.0, 0.0),
    cluster_pad: tuple[float, float] = (0.0, 0.0),
    extra_gap: Mapping[int, float] | None = None,
    squeeze: float = 1.0,
    columns: Sequence[Sequence[str]] = (),
    keep: Mapping[int, tuple[float, float]] | None = None,
    detached: Collection[tuple[str, str]] = (),
    orthogonal: bool = False,
    strict_chains: bool = True,
) -> LayeredLayout:
    """Place nodes in layers and route the edges.

    Edges always point forward: to the right for ``LR``, down for ``TB``. In
    ``LR`` an edge leaves the middle of the right side of a node and enters the
    middle of the left side of the next. In ``TB`` it leaves at the bottom and
    enters at the top. Edges that share a side spread their ports along it, in
    the order that avoids crossings.

    An edge runs straight from its port to the end of its layer and bends only
    in the gap between two layers. An edge that spans several layers runs straight
    through a lane in each of them.

    Parameters
    ----------
    nodes
        The nodes, in a stable order. Ties in every step break by this order.
    edges
        ``(source, target)`` pairs. Duplicates are dropped. A cycle, an unknown
        id or a rank that points backwards raises ``ValueError``.
    direction
        ``LR`` or ``TB``.
    rank_gap
        Space between layers, after the largest node of a layer.
    node_gap
        Space between nodes of one layer.
    origin
        Top left corner of the layout.
    cluster_pad
        Extra clearance along the cross axis, before and after a cluster, towards
        nodes that are not in it. Use it to make room for a frame.
    extra_gap
        Extra space before the layer with the given index, on top of ``rank_gap``.
    columns
        Groups of node ids that should share one cross position, although they sit
        in different layers. Use it to stack alternatives straight down.
    squeeze
        Scale of the lanes that carry long edges through a layer, between 0 and 1.
        Use a small value to fit a flow with very many long edges in a narrow width.
    keep
        Layer index to the room before and after that layer in which edges run
        straight. Use it to keep bends away from a frame that reaches beyond its
        layer. The gap between two layers grows to hold both zones and a bend.
    detached
        Edges that get ports but no lanes and no pull on the order. Their route
        is their two ports. The caller draws them, for example between rows.
    orthogonal
        Route every edge in right angles. The bends of an edge lie in channels
        inside the gap between two layers, one lane apart, ordered to cross least.
        The longest chain of nodes that ends at the main output sits on one cross
        position. A node with several outgoing edges has one port, and its edges
        split in the first channel. A node with ``side`` takes its secondary inputs
        from the side. Gaps grow to hold their channels and are equal. With
        ``strict_chains`` false the other chains of primary inputs are only pulled
        into line, so a crowded row may spread less.
    """
    if direction not in ("LR", "TB"):
        raise ValueError(f"direction must be 'LR' or 'TB', not {direction!r}")
    ids = [n.id for n in nodes]
    if len(set(ids)) != len(ids):
        raise ValueError("node ids must be unique")
    known = set(ids)
    clean: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for s, t in edges:
        if s not in known or t not in known:
            raise ValueError(f"edge {s!r} -> {t!r} names an unknown node")
        if s == t:
            raise ValueError(f"edge {s!r} -> {t!r} is a self loop")
        if (s, t) not in seen:
            seen.add((s, t))
            clean.append((s, t))
    if not nodes:
        return LayeredLayout({}, {}, 0.0, 0.0, direction, {}, ())

    lr = direction == "LR"
    graph = _Graph(nodes, clean, frozenset(detached))
    _order(graph)

    def extent(n: LayerNode) -> tuple[float, float]:  # (layer axis, cross axis)
        return (n.w, n.h) if lr else (n.h, n.w)

    above = [0.0] * graph.count
    below = [0.0] * graph.count
    for i, n in enumerate(nodes):
        _, cross = extent(n)
        above[i] = cross / 2 if n.anchor is None else n.anchor
        below[i] = cross - above[i]
    for i in range(graph.n_real, graph.count):
        above[i] = below[i] = _VIRTUAL * squeeze / 2
    index = {n.id: i for i, n in enumerate(nodes)}
    column: dict[int, list[int]] = {}
    for col in columns:
        ids_ = [index[i] for i in col if i in index]
        if len(ids_) > 1:
            for i in ids_:
                column[i] = ids_
    prime: dict[int, int] = {}
    spine_edges: list[int] = []
    soft: dict[int, list[int]] | None = None
    pad = [0.0] * graph.count
    if orthogonal:
        prime, spine_edges = _primaries(graph, clean)
        spine_nodes, chains = _chain_groups(graph, prime, spine_edges)
        given = [list(g) for g in {id(g): g for g in column.values()}.values()]
        lanes = [list(v) for _, v, _ in graph.chains if len(v) > 1]  # one long edge runs straight
        merged = _merge_groups(
            [spine_nodes, *lanes, *given, *(chains if strict_chains else [])], graph.rank
        )
        column = {i: g for g in merged for i in g}
        soft = {i: g for g in chains if len(g) > 1 for i in g if i not in column}
        if not lr:
            for i, n in enumerate(nodes):
                if n.side is not None and n.cluster is None:
                    pad[i] = max(0.0, n.side[1] + SIDE_GAP + 6.0 - extent(n)[1] / 2)

    def place() -> list[float]:
        return _cross_axis(
            graph, above, below, node_gap, cluster_pad, _VIRTUAL_GAP * squeeze, column, soft, pad
        )

    def spread(pos: list[float]) -> float:
        lo = min(pos[i] - above[i] - pad[i] for i in range(graph.count))
        return max(pos[i] + below[i] + pad[i] for i in range(graph.count)) - lo

    cross_pos = place()
    if column:  # columns keep one order when that makes the figure no wider
        free = [list(layer) for layer in graph.layers]
        _keep_columns_in_order(graph, column)
        kept = place()
        if spread(kept) <= spread(cross_pos) + 1.0:
            cross_pos = kept
        else:
            graph.layers = free
    shift = min(cross_pos[i] - above[i] - pad[i] for i in range(graph.count))
    cross0 = origin[1] if lr else origin[0]
    cross_pos = [p - shift + cross0 for p in cross_pos]

    ports_out, ports_in, sides = _ports(
        graph, cross_pos, above, below, nodes, prime if orthogonal and not lr else None, orthogonal
    )
    spans = [
        (
            cross_pos[v] - above[v] - pad[v] - (14.0 if graph.cluster[v] else 6.0),
            cross_pos[v] + below[v] + pad[v] + (14.0 if graph.cluster[v] else 6.0),
        )
        for v in range(graph.count)
    ]
    wiring = _wiring(graph, cross_pos, ports_out, ports_in, sides, spans) if orthogonal else None
    need = [0.0] * len(graph.layers)
    if wiring is not None:
        for r, count in wiring.lanes.items():
            need[r] = WIRE_LANE * (count + 2)
    base_gap = max([rank_gap, *need]) if orthogonal else rank_gap

    # layer axis: every layer is as deep as its largest node
    lines: dict[int, float] = {}
    if not lr:  # nodes with a ``mark`` in one layer line up on it
        for k, layer in enumerate(graph.layers):
            real = [v for v in layer if v < graph.n_real]
            if real and all(nodes[v].mark is not None for v in real):
                lines[k] = max(_mark(nodes[v]) for v in real)
    keeps = [(keep or {}).get(k, (0.0, 0.0)) for k in range(len(graph.layers))]
    start: list[float] = []
    depth: list[float] = []
    cursor = origin[0] if lr else origin[1]
    for k, layer in enumerate(graph.layers):
        if k:
            gap = base_gap + (extra_gap or {}).get(k, 0.0)
            room = keeps[k - 1][1] + keeps[k][0] + max(BEND, need[k - 1])
            cursor += max(gap, room) - base_gap
        real = [v for v in layer if v < graph.n_real]
        size = max((extent(nodes[v])[0] for v in real), default=0.0)
        if lines.get(k) is not None:  # nodes hang from one line: the depth holds the longest hang
            hang = lines[k]
            below_line = max(extent(nodes[v])[0] - _mark(nodes[v]) for v in real)
            size = hang + below_line
        start.append(cursor)
        depth.append(size)
        cursor += size + base_gap

    boxes: dict[str, Box] = {}
    for v, n in enumerate(nodes):
        layer_size, cross_size = extent(n)
        r = graph.rank[v]
        if r in lines:
            a0 = start[r] + lines[r] - _mark(n)
        else:
            a0 = start[r] + (depth[r] - layer_size) / 2
        c0 = cross_pos[v] - above[v]
        boxes[n.id] = (
            Box(a0, c0, layer_size, cross_size) if lr else Box(c0, a0, cross_size, layer_size)
        )

    zones = _Zones(start, depth, keeps)
    channel: dict[int, list[float]] = {}
    if wiring is not None:
        for r, count in wiring.lanes.items():
            lo, hi = zones.gap(r)
            channel[r] = _channels(lo, hi, count)
    routes: dict[Pair, tuple[Point, ...]] = {}
    steps: dict[Pair, tuple[int, ...]] = {}
    for k, (s, t) in enumerate(clean):
        a, virtual, b = graph.chains[k]
        ra, rb = graph.rank[a], graph.rank[b]
        out_c, in_c = ports_out[(a, k)], ports_in[(b, k)]
        first = _point(boxes[nodes[a].id], out_c, lr, False)
        last = _point(boxes[nodes[b].id], in_c, lr, True)
        if graph.detached[k]:
            routes[(s, t)], steps[(s, t)] = (first, last), (ra, rb)
            continue
        if wiring is not None:
            routes[(s, t)], steps[(s, t)] = _wire(
                k,
                graph,
                boxes,
                nodes,
                cross_pos,
                wiring,
                channel,
                zones,
                first,
                in_c,
                sides.get(k),
                lr,
            )
            continue
        along = 0 if lr else 1
        pts: list[Point] = [first]
        layer = [ra]
        if zones.after(ra) - first[along] > SHORT:  # a run shorter than that is no run
            pts.append(_flat(zones.after(ra), out_c, lr))
            layer.append(ra)
        for v in virtual:
            r = graph.rank[v]
            c = cross_pos[v]
            pts += [_flat(zones.before(r), c, lr), _flat(zones.after(r), c, lr)]
            layer += [r, r]
        if last[along] - zones.before(rb) > SHORT:
            pts.append(_flat(zones.before(rb), in_c, lr))
            layer.append(rb)
        pts.append(last)
        layer.append(rb)
        routes[(s, t)], steps[(s, t)] = tuple(pts), tuple(layer)

    x2 = max(b.x2 for b in boxes.values())
    y2 = max(b.y2 for b in boxes.values())
    if orthogonal:  # lanes and side wires belong to the extent
        reach = max(cross_pos[v] + below[v] + pad[v] for v in range(graph.count))
        x2, y2 = (x2, max(y2, reach)) if lr else (max(x2, reach), y2)
    layers = tuple(tuple(nodes[v].id for v in layer if v < graph.n_real) for layer in graph.layers)
    ranks = {n.id: graph.rank[i] for i, n in enumerate(nodes)}
    return LayeredLayout(
        boxes,
        routes,
        x2 - origin[0],
        y2 - origin[1],
        direction,
        ranks,
        layers,
        tuple(start),
        tuple(depth),
        keeps=tuple(keeps),
        steps=steps,
        spine=_spine_ids(graph, spine_edges),
    )


#: Least room for a bend between the straight zones of two layers.
BEND = 22.0
#: A straight run into or out of a port shorter than this is left out.
SHORT = 6.0

Pair = tuple[str, str]
Ports = dict[tuple[int, int], float]


@dataclass(frozen=True)
class _Zones:
    """Where the straight zones of the layers begin and end along the layer axis."""

    start: list[float]
    depth: list[float]
    keeps: list[tuple[float, float]]

    def before(self, r: int) -> float:
        return self.start[r] - self.keeps[r][0]

    def after(self, r: int) -> float:
        return self.start[r] + self.depth[r] + self.keeps[r][1]

    def gap(self, r: int) -> tuple[float, float]:
        """The room for bends after layer ``r``."""
        lo = self.after(r)
        return (lo, self.before(r + 1)) if r + 1 < len(self.start) else (lo, lo + 40.0)


def _flat(layer_pos: float, cross: float, lr: bool) -> Point:
    return (layer_pos, cross) if lr else (cross, layer_pos)


def _point(box: Box, cross: float, lr: bool, entering: bool) -> Point:
    if lr:
        return (box.x if entering else box.x2, cross)
    return (cross, box.y if entering else box.y2)


def _ports(
    graph: _Graph,
    cross_pos: list[float],
    above: list[float],
    below: list[float],
    nodes: Sequence[LayerNode],
    prime: dict[int, int] | None = None,
    bundle: bool = False,
) -> tuple[
    dict[tuple[int, int], float], dict[tuple[int, int], float], dict[int, tuple[int, float]]
]:
    """Cross position of the port of each edge at its source and at its target.

    Keys are (node, edge index). Ports on one side are ordered by the cross
    position of the next waypoint, which avoids crossings next to the node.

    With ``bundle`` the edges that leave one node share its port. With ``prime``
    the secondary inputs of a node that has a ``side`` enter from its sides. The
    third result maps such an edge to its side (-1 or 1) and the cross position of
    its wire.
    """
    sides = _sides(graph, cross_pos, nodes, prime) if prime is not None else {}
    outs: list[list[tuple[float, int]]] = [[] for _ in nodes]
    ins: list[list[tuple[float, int]]] = [[] for _ in nodes]
    for k, (a, virtual, b) in enumerate(graph.chains):
        if graph.detached[k]:  # it leaves towards the far side and arrives from the near one
            outs[a].append((math.inf, k))
            ins[b].append((-math.inf, k))
            continue
        first = virtual[0] if virtual else b
        last = virtual[-1] if virtual else a
        outs[a].append((cross_pos[first], k))
        if k not in sides:
            ins[b].append((cross_pos[last], k))

    def spread(
        v: int, items: list[tuple[float, int]], one: bool = False
    ) -> dict[tuple[int, int], float]:
        items = sorted(items)
        n = len(items)
        if one and n > 1:  # a source with two wires or more leaves by one port and branches
            return {(v, k): cross_pos[v] for _, k in items}
        given = nodes[v].span
        span = above[v] + below[v] if given is None else given
        step = min(_PORT_STEP, span / (n + 1)) if n else 0.0
        return {(v, k): cross_pos[v] + (i - (n - 1) / 2) * step for i, (_, k) in enumerate(items)}

    out_ports: dict[tuple[int, int], float] = {}
    in_ports: dict[tuple[int, int], float] = {}
    for v in range(len(nodes)):
        out_ports.update(spread(v, outs[v], bundle))
        in_ports.update(spread(v, ins[v]))
    for k, (_, x) in sides.items():
        in_ports[(graph.chains[k][2], k)] = x
    if bundle:
        _snap_ports(graph, cross_pos, out_ports, in_ports, sides)
    return out_ports, in_ports, sides


def _sides(
    graph: _Graph, cross_pos: list[float], nodes: Sequence[LayerNode], prime: dict[int, int]
) -> dict[int, tuple[int, float]]:
    """The edges that enter a node from its side: at most one on each side."""
    taken: dict[int, set[int]] = {}
    out: dict[int, tuple[int, float]] = {}
    for k, (a, virtual, b) in enumerate(graph.chains):
        side = nodes[b].side
        if graph.detached[k] or side is None or nodes[b].cluster is not None or prime.get(b) == k:
            continue
        near = virtual[-1] if virtual else a
        want = -1 if cross_pos[near] < cross_pos[b] - 0.5 else 1
        used = taken.setdefault(b, set())
        if want in used:
            want = -want
        if want in used:
            continue
        used.add(want)
        out[k] = (want, cross_pos[b] + want * (side[1] + SIDE_GAP))
    return out


@dataclass
class _Wiring:
    """The channel runs of every gap: items by gap, and the item that holds each edge."""

    items: dict[int, list[_Item]]
    held: dict[tuple[int, int], _Item]
    lanes: dict[int, int]
    stations: dict[int, list[tuple[int, float]]]


#: A lane that would jog by less than this runs straight on instead.
SNAP = 8.0


def _snap_ports(
    graph: _Graph, cross_pos: list[float], out_ports: Ports, in_ports: Ports, sides: dict[int, Any]
) -> None:
    """Move a port by a few pixels onto the line of the port it meets, so no wire jogs."""
    for k, (a, _, b) in enumerate(graph.chains):
        if graph.detached[k]:
            continue
        out_c, in_c = out_ports[(a, k)], in_ports[(b, k)]
        if not 0.01 < abs(out_c - in_c) <= SNAP:
            continue
        if k in sides:  # the wire beside the node may slide a little
            in_ports[(b, k)] = out_c
            continue
        near = [v for (n, j), v in in_ports.items() if n == b and j != k]
        if all(abs(v - out_c) >= 4.0 for v in near):
            in_ports[(b, k)] = out_c
            continue
        shared = [v for (n, j), v in out_ports.items() if n == a and j != k]
        if all(abs(v - in_c) >= 4.0 for v in shared):
            out_ports[(a, k)] = in_c


def _mark(node: LayerNode) -> float:
    return node.mark if node.mark is not None else 0.0


def _free_column(graph: _Graph, room: list[tuple[float, float]], x: float, k: int) -> bool:
    """True when a straight run at ``x`` through every layer between the ends meets nothing.

    ``room`` holds the span that each node and each lane occupies on the cross axis.
    """
    a, virtual, b = graph.chains[k]
    own = set(virtual)
    for layer in range(graph.rank[a] + 1, graph.rank[b]):
        for u in graph.layers[layer]:
            if u not in own and room[u][0] < x < room[u][1]:
                return False
    return True


def _wiring(
    graph: _Graph,
    cross_pos: list[float],
    ports_out: Ports,
    ports_in: Ports,
    sides: dict[int, tuple[int, float]],
    room: list[tuple[float, float]],
) -> _Wiring:
    n_out: dict[int, int] = {}
    for k, (a, _, _) in enumerate(graph.chains):
        if not graph.detached[k]:
            n_out[a] = n_out.get(a, 0) + 1
    items: dict[int, list[_Item]] = {}
    shared: dict[tuple[int, int], _Item] = {}
    held: dict[tuple[int, int], _Item] = {}
    stations_of: dict[int, list[tuple[int, float]]] = {}
    for k, (a, virtual, b) in enumerate(graph.chains):
        if graph.detached[k]:
            continue
        stations = [(graph.rank[a], ports_out[(a, k)])]
        out_c = ports_out[(a, k)]
        straight = bool(virtual) and _free_column(graph, room, out_c, k)
        for v in virtual:
            c = out_c if straight else cross_pos[v]
            stations.append(
                (graph.rank[v], stations[-1][1] if abs(c - stations[-1][1]) < SNAP else c)
            )
        stations.append((graph.rank[b], ports_in[(b, k)]))
        for j in range(len(stations) - 2, 0, -1):  # the lane runs on straight into the port
            if abs(stations[j][1] - stations[-1][1]) >= SNAP:
                break
            stations[j] = (stations[j][0], stations[-1][1])
        stations_of[k] = stations
        for i, ((gap, c0), (_, c1)) in enumerate(itertools.pairwise(stations)):
            if abs(c0 - c1) < 0.01:
                continue
            item = shared.get((gap, a)) if i == 0 and n_out[a] > 1 else None
            if item is None:
                item = _Item(c0, [])
                items.setdefault(gap, []).append(item)
                if i == 0 and n_out[a] > 1:
                    shared[(gap, a)] = item
            if not any(abs(e - c1) < 0.01 for e in item.ends):
                item.ends.append(c1)
            held[(k, gap)] = item
    lanes = {gap: _assign_lanes(group) for gap, group in sorted(items.items())}
    return _Wiring(items, held, lanes, stations_of)


def _spine_ids(graph: _Graph, spine: list[int]) -> tuple[str, ...]:
    ids: list[str] = []
    for k in spine:
        a, _, b = graph.chains[k]
        for v in (a, b):
            if graph.nodes[v].id not in ids:
                ids.append(graph.nodes[v].id)
    return tuple(ids)


def _wire(
    k: int,
    graph: _Graph,
    boxes: dict[str, Box],
    nodes: Sequence[LayerNode],
    cross_pos: list[float],
    wiring: _Wiring,
    channel: dict[int, list[float]],
    zones: _Zones,
    first: Point,
    in_c: float,
    side: tuple[int, float] | None,
    lr: bool,
) -> tuple[tuple[Point, ...], tuple[int, ...]]:
    """The waypoints of an edge: straight runs, with its bends in the channels of the gaps."""
    a, _, b = graph.chains[k]
    ra, rb = graph.rank[a], graph.rank[b]
    along = 0 if lr else 1
    out_c = first[1 - along]
    pts: list[Point] = [first]
    layer = [ra]
    if zones.after(ra) - first[along] > SHORT:
        pts.append(_flat(zones.after(ra), out_c, lr))
        layer.append(ra)
    box = boxes[nodes[b].id]
    inner = wiring.stations[k][1:-1]
    stops = [(r, c, True) for r, c in inner] + [(rb, in_c, False)]
    here, gap = out_c, ra
    for r, c, through in stops:
        if abs(here - c) > 0.01:
            at = channel[gap][wiring.held[(k, gap)].lane]
            pts += [_flat(at, here, lr), _flat(at, c, lr)]
            layer += [gap, gap + 1]
        if through:
            pts += [_flat(zones.before(r), c, lr), _flat(zones.after(r), c, lr)]
            layer += [r, r]
        here, gap = c, r
    shape = nodes[b].side
    if side is not None and shape is not None:
        offset, half = shape
        y = box.y + offset
        pts += [_flat(zones.before(rb), in_c, lr), (in_c, y), (cross_pos[b] + side[0] * half, y)]
        layer += [rb, rb, rb]
    else:
        last = _point(box, here, lr, True)
        if last[along] - zones.before(rb) > SHORT:
            pts.append(_flat(zones.before(rb), here, lr))
            layer.append(rb)
        pts.append(last)
        layer.append(rb)
    return tuple(pts), tuple(layer)
