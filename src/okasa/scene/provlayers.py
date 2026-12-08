"""Layers, order, coordinates and orthogonal routes of the PROV graph (layout ``prov``).

Everything is computed along ``u`` (the layers, outputs first) and ``v`` (across
them). A horizontal figure is ``x = u, y = v``. A vertical one is ``x = v, y = u``.
Every edge runs from the later element to the earlier one, so it always goes from
a layer to a higher layer. An edge that skips layers passes through a dummy node in
each, so it never crosses a shape. The relation name sits on the first segment of
its edge, clear of every other line and name.
"""

from __future__ import annotations

import itertools
import math
from dataclasses import dataclass, field

from okasa.scene.text import text_width

__all__ = ["BUS_NAMES", "NAME_GAP", "PLAN_NAME", "Edge", "Engine", "Node", "Seg", "bus_spread"]

ROW_GAP = 20.0
DUMMY_C = 8.0
TAIL_PITCH = 14.0
HEAD_PITCH = 8.0
TRACK = 6.0
TRAIL = 30.0
#: Space after the name of a relation in a horizontal figure: the name sets the gap.
HTRAIL = 4.0
ROOF_HALF = 5.0
NAME_H = 13.0
#: A relation name stands this far from its wire.
NAME_GAP = 6.0
#: The association dot sits this far from the middle of the line to the agent, toward the bus.
DOT_SHIFT = 8.0
CAPTION = 11.0
#: The names printed once on the two buses.
BUS_NAMES = ("wasAssociatedWith", "used")
#: The name of the branch from the association to the plan it names.
PLAN_NAME = "hadPlan"
#: Between two rows: the bus of the upper row, the channel of the connectors and their names.
ROWS_GAP = 100.0
#: The connector channel lies this far under the lowest shape of the upper row.
CHANNEL = 52.0
LANE = 7.0

Point = tuple[float, float]  # (u, v)
Box = tuple[float, float, float, float]  # u0, v0, u1, v1


@dataclass
class Node:
    """A drawn element, or a dummy that carries a long edge through a layer."""

    id: str
    kind: str  # entity, activity, agent, dummy
    role: str = ""
    name: object = None  # an okasa.scene.notation.Line
    second: str = ""
    third: str = ""
    w: float = 0.0
    h: float = 0.0
    members: tuple[str, ...] = ()
    files: tuple[str, ...] = ()  # file entities drawn in this oval: the files it is written to
    layer: int = 0
    pos: float = 0.0
    v: float = 0.0  # centre across
    u: float = 0.0  # start along
    a: float = 0.0  # extent along
    c: float = 0.0  # extent across
    tails: int = 0
    heads: int = 0
    more: list[str] = field(default_factory=list)  # wrapped rest of the name
    more_second: list[str] = field(default_factory=list)  # wrapped rest of the second line
    ptail: float = 0.0  # pitch of the tail ports
    phead: float = 0.0  # pitch of the head ports

    @property
    def real(self) -> bool:
        return self.kind != "dummy"

    @property
    def uc(self) -> float:
        return self.u + self.a / 2


@dataclass
class Edge:
    """A relation: the arrow points from ``src`` (later) to ``dst`` (earlier)."""

    kind: str
    src: str
    dst: str
    chain: list[Node] = field(default_factory=list)


@dataclass
class Seg:
    """The part of an edge between two neighbouring layers."""

    edge: int
    k: int
    a: Node
    b: Node
    first: bool
    vt: float = 0.0
    vh: float = 0.0
    rank: int = -1
    cut: bool = False
    pts: list[Point] = field(default_factory=list)


def bus_spread() -> float:
    """The distance between the two buses of a vertical figure: a name stands right of its bus."""
    return text_width(BUS_NAMES[0], CAPTION, "mono") + 2.0 + NAME_GAP + 12.0


def drop_cycles(nodes: list[Node], edges: list[Edge]) -> tuple[list[Edge], int]:
    """The edges without the ones that close a cycle (a fold can make one), and how many went."""
    out: dict[str, list[Edge]] = {}
    for e in edges:
        out.setdefault(e.src, []).append(e)
    state: dict[str, int] = {}
    back: set[int] = set()
    for root in nodes:
        if state.get(root.id, 0):
            continue
        state[root.id] = 1
        stack = [(root.id, iter(out.get(root.id, ())))]
        while stack:
            node, it = stack[-1]
            for e in it:
                seen = state.get(e.dst, 0)
                if seen == 1:
                    back.add(id(e))
                elif seen == 0:
                    state[e.dst] = 1
                    stack.append((e.dst, iter(out.get(e.dst, ()))))
                    break
            else:
                state[node] = 2
                stack.pop()
    return [e for e in edges if id(e) not in back], len(back)


def _pav(values: list[float]) -> list[float]:
    """Least-squares non-decreasing fit (pool adjacent violators)."""
    blocks: list[list[float]] = []
    for v in values:
        blocks.append([v, 1.0])
        while len(blocks) > 1 and blocks[-2][0] / blocks[-2][1] > blocks[-1][0] / blocks[-1][1]:
            s, n = blocks.pop()
            blocks[-1][0] += s
            blocks[-1][1] += n
    out: list[float] = []
    for s, n in blocks:
        out += [s / n] * int(n)
    return out


def _separation(x: Node, y: Node, squeeze: float = 1.0) -> float:
    """The distance between the centres of two neighbours. ``squeeze`` closes the gaps of lines."""
    if x.real and y.real:
        return (x.c + y.c) / 2 + ROW_GAP
    if x.real or y.real:
        return (x.c + y.c) / 2 + 9.0 * squeeze
    return max(2.0, 7.0 * squeeze)


def _touch(a: Box, b: Box, pad: float) -> bool:
    return a[0] < b[2] + pad and b[0] < a[2] + pad and a[1] < b[3] + pad and b[1] < a[3] + pad


class Engine:
    """Lays the graph out. Call :meth:`run`, then read the nodes, segments and pieces.

    Parameters
    ----------
    nodes
        The real nodes of the layered graph, with ``a`` and ``c`` set.
    edges
        The edges to draw.
    vertical
        Run top to bottom instead of right to left.
    cap
        With ``vertical``: the width a layer may use. A fuller layer is split.
    associated
        Ids of the activities the tool agent is associated with.
    agent, configs
        Agent and config entities below the graph, or none.
    breaks
        Horizontal only. Layer numbers where a row ends and the one above it starts. The rows
        step down: the top row holds the highest layers, the first inputs.
    plans
        The configs are the ``prov:Plan`` the association names. No activity uses them: one
        branch leaves the association, at a dot on the line to the agent, for each.
    """

    def __init__(
        self,
        nodes: list[Node],
        edges: list[Edge],
        *,
        vertical: bool,
        cap: float | None,
        associated: list[str],
        agent: Node | None,
        configs: list[Node],
        plans: bool = False,
        breaks: tuple[int, ...] = (),
    ) -> None:
        self.vertical = vertical
        self.breaks = breaks
        self.ranges: list[tuple[int, int]] = []  # layers of each row, the top row first
        self.rowof: list[int] = []
        self.collect = 0.0  # where the buses of the rows meet, beyond the left lanes
        self.wires: list[tuple[list[Point], bool]] = []  # rows: association wires, head or not
        self.plans = plans
        self.cap = cap
        self.nodes = nodes
        self.edges, self.dropped = drop_cycles(nodes, edges)
        self.associated = associated
        self.agent = agent
        self.configs = configs
        self.layers: list[list[Node]] = []
        self.dummies: list[Node] = []
        self.segs: list[Seg] = []
        self.extra: dict[int, float] = {}
        self.start: list[float] = []
        self.span: list[float] = []
        self.lead: list[float] = []
        self.tracks: list[int] = []
        self.names: dict[int, Box] = {}
        self.fixed: list[tuple[Point, Point]] = []  # lines of the buses, drops and lanes
        self.drops: list[tuple[str, list[Point]]] = []  # kind, path
        self.bus: dict[str, tuple[float, float, float]] = {}  # name -> v, u0, u1
        self.bus_name: dict[str, Box] = {}
        self.agent_path: list[Point] = []
        self.config_paths: list[list[Point]] = []
        self.plan_paths: list[list[Point]] = []  # from the association to each plan
        self.plan_dot: Point | None = None  # the association, on the line to the agent
        self.plan_names: list[Box] = []
        self.pitch_tail = 10.0 if vertical else TAIL_PITCH
        self.bounds: Box = (0.0, 0.0, 0.0, 0.0)
        self.spine_v: float | None = None  # the centre line of the main flow

    # ---------------------------------------------------------------- layering

    def _layers(self) -> None:
        floor = {n.id: 0 for n in self.nodes}
        incoming: dict[str, list[str]] = {n.id: [] for n in self.nodes}
        for e in self.edges:
            incoming[e.dst].append(e.src)
        for _ in range(500):
            depth: dict[str, int] = {}

            def at(i: str, depth: dict[str, int] = depth) -> int:
                if i not in depth:
                    depth[i] = max([floor[i], *(at(s) + 1 for s in incoming[i])])
                return depth[i]

            for n in self.nodes:
                n.layer = at(n.id)
            if self.cap is None or not self._push(floor):
                break

    def _push(self, floor: dict[str, int]) -> bool:
        """Push the last nodes of a layer that is too full down one layer."""
        assert self.cap is not None
        by = {n.id: n for n in self.nodes}
        last = max(n.layer for n in self.nodes)
        for k in range(last + 1):
            members = [n for n in self.nodes if n.layer == k]
            crossing = sum(1 for e in self.edges if by[e.src].layer < k < by[e.dst].layer)
            used = crossing * (DUMMY_C + 4.0) + sum(n.c + ROW_GAP for n in members)
            if used - ROW_GAP <= self.cap * 0.86 or len(members) < 2:
                continue
            while used - ROW_GAP > self.cap * 0.86 and len(members) > 1:
                n = members.pop()
                floor[n.id] = k + 1
                used -= n.c + ROW_GAP
            return True
        return False

    def _chains(self) -> None:
        count = max(n.layer for n in self.nodes) + 1
        self.layers = [[] for _ in range(count)]
        for n in self.nodes:
            self.layers[n.layer].append(n)
        by = {n.id: n for n in self.nodes}
        for i, e in enumerate(self.edges):
            src, dst = by[e.src], by[e.dst]
            chain = [src]
            for k in range(src.layer + 1, dst.layer):
                d = Node(f"dummy:{i}:{k}", "dummy", layer=k, c=DUMMY_C)
                d.tails = d.heads = 1
                self.dummies.append(d)
                self.layers[k].append(d)
                chain.append(d)
            chain.append(dst)
            e.chain = chain
            for j in range(len(chain) - 1):
                self.segs.append(Seg(i, chain[j].layer, chain[j], chain[j + 1], j == 0))

    def _rows(self) -> None:
        count = len(self.layers)
        edges = sorted({b for b in self.breaks if 0 < b < count})
        marks = [0, *edges, count]
        self.ranges = [(marks[i], marks[i + 1]) for i in range(len(marks) - 1)][::-1]
        self.rowof = [0] * count
        for r, (a, b) in enumerate(self.ranges):
            for k in range(a, b):
                self.rowof[k] = r
        for s in self.segs:
            s.cut = self.rowof[s.k] != self.rowof[s.k + 1]

    def row_cuts(self, cap: float) -> tuple[int, ...] | None:
        """Where to cut the layers into rows no longer than ``cap``, or ``None`` if none will do.

        Call after :meth:`run` of a figure in one row. A cut stands between an activity and the
        entity it used, and one relation crosses it, so a generation pair never splits. The
        fewest rows win, then the shortest longest row.
        """
        count = len(self.layers)
        crossing: dict[int, set[int]] = {}
        for s in self.segs:
            crossing.setdefault(s.k, set()).add(s.edge)
        ok = {0}
        for k in range(1, count):
            edges = crossing.get(k - 1, set())
            if len(edges) <= 1 and all(self.edges[i].kind == "used" for i in edges):
                ok.add(k)
        trail = TRAIL if self.vertical else HTRAIL
        gap = [self.lead[k] + self.tracks[k] * TRACK + trail for k in range(count - 1)]

        def length(a: int, b: int) -> float:
            return sum(self.span[a:b]) + sum(gap[a : b - 1])

        best: dict[int, tuple[int, float, tuple[int, ...]]] = {0: (0, 0.0, ())}
        for end in range(1, count + 1):
            found: tuple[int, float, tuple[int, ...]] | None = None
            for start in ok:
                if start >= end or start not in best or length(start, end) > cap:
                    continue
                rows, longest, cuts = best[start]
                cand = (
                    rows + 1,
                    max(longest, length(start, end)),
                    (*cuts, start) if start else cuts,
                )
                if found is None or cand[:2] < found[:2]:
                    found = cand
            if found is not None and (end == count or end in ok):
                best[end] = found
        return best[count][2] if count in best else None

    def _stack(self) -> None:
        """Move each row below the one above it, keeping a gap for its bus and the connectors."""
        top = 0.0
        for r, (a, b) in enumerate(self.ranges):
            nodes = [n for k in range(a, b) for n in self.layers[k]]
            low = min(n.v - n.c / 2 for n in nodes)
            high = max(n.v + n.c / 2 for n in nodes)
            shift = 0.0 if r == 0 else top + ROWS_GAP - low
            for n in nodes:
                n.v += shift
            top = high + shift

    def _row_low(self, r: int) -> float:
        a, b = self.ranges[r]
        return max(n.v + n.c / 2 for k in range(a, b) for n in self.layers[k])

    def _grow(self) -> None:
        """A node grows across until its ports keep their pitch."""
        by = {n.id: n for n in self.nodes}
        for e in self.edges:
            by[e.src].tails += 1
            by[e.dst].heads += 1
        for n in self.nodes:
            need = max((n.tails - 1) * self.pitch_tail, (n.heads - 1) * HEAD_PITCH) + 16.0
            if self.cap is not None:  # a node never grows past the width: its ports crowd
                need = min(need, max(self.cap, n.c))
            n.c = max(n.c, need)
            room = max(n.c - 16.0, 0.0)
            n.ptail = min(self.pitch_tail, room / (n.tails - 1)) if n.tails > 1 else self.pitch_tail
            n.phead = min(HEAD_PITCH, room / (n.heads - 1)) if n.heads > 1 else HEAD_PITCH
            if self.vertical:
                n.w = n.c
            else:
                n.h = n.c

    # ---------------------------------------------------------------- order

    def _neighbours(self) -> tuple[dict[int, list[Node]], dict[int, list[Node]]]:
        up: dict[int, list[Node]] = {}
        down: dict[int, list[Node]] = {}
        for s in self.segs:
            down.setdefault(id(s.a), []).append(s.b)
            up.setdefault(id(s.b), []).append(s.a)
        return up, down

    def _crossings(self) -> int:
        total = 0
        for k in range(len(self.layers) - 1):
            pairs = [(s.a.pos, s.b.pos) for s in self.segs if s.k == k]
            for i, (a1, b1) in enumerate(pairs):
                for a2, b2 in pairs[i + 1 :]:
                    if (a1 - a2) * (b1 - b2) < 0:
                        total += 1
        return total

    def _order(self) -> None:
        for layer in self.layers:
            for i, n in enumerate(layer):
                n.pos = float(i)
        up, down = self._neighbours()
        best = [list(layer) for layer in self.layers]
        best_cost = self._crossings()
        for sweep in range(24):
            forward = sweep % 2 == 0
            ks = range(1, len(self.layers)) if forward else range(len(self.layers) - 2, -1, -1)
            near = up if forward else down
            for k in ks:
                layer = self.layers[k]

                def key(n: Node, near: dict[int, list[Node]] = near) -> tuple[float, float]:
                    links = near.get(id(n), [])
                    return (sum(x.pos for x in links) / len(links) if links else n.pos, n.pos)

                layer.sort(key=key)
                for i, n in enumerate(layer):
                    n.pos = float(i)
            cost = self._crossings()
            if cost < best_cost:
                best_cost, best = cost, [list(layer) for layer in self.layers]
        for layer, kept in zip(self.layers, best, strict=True):
            layer[:] = kept
            for i, n in enumerate(layer):
                n.pos = float(i)

    # ---------------------------------------------------------------- across

    def _offsets(self, layer: list[Node]) -> list[float]:
        """Offsets of the nodes of a layer. Long edges crowd together when the width needs it."""
        for squeeze in (1.0, 0.6, 0.4, 0.25, 0.1):
            offsets = [0.0]
            for i in range(1, len(layer)):
                offsets.append(offsets[-1] + _separation(layer[i - 1], layer[i], squeeze))
            fits = self.cap is None or offsets[-1] + layer[0].c / 2 + layer[-1].c / 2 <= self.cap
            if fits:
                break
        return offsets

    def _place(self) -> None:
        for layer in self.layers:
            for n, o in zip(layer, self._offsets(layer), strict=True):
                n.v = o + layer[0].c / 2
        up, down = self._neighbours()
        for sweep in range(14):
            forward = sweep % 2 == 0
            ks = range(len(self.layers)) if forward else range(len(self.layers) - 1, -1, -1)
            near = up if forward else down
            for k in ks:
                layer = self.layers[k]
                want = []
                for n in layer:
                    links = near.get(id(n), [])
                    want.append(sum(x.v for x in links) / len(links) if links else n.v)
                offsets = self._offsets(layer)
                fit = _pav([w - o for w, o in zip(want, offsets, strict=True)])
                if self.cap is not None and layer:  # keep every layer inside the width
                    fit = [max(f, -layer[0].c / 2) for f in fit]
                    room = [self.cap - o - n.c / 2 for n, o in zip(layer, offsets, strict=True)]
                    for i in range(len(room) - 2, -1, -1):
                        room[i] = min(room[i], room[i + 1])
                    fit = [min(f, r) for f, r in zip(fit, room, strict=True)]
                for n, f, o in zip(layer, fit, offsets, strict=True):
                    n.v = f + o

    def _fit(self) -> None:
        """Move each layer inside the width when it fits, keeping its order and gaps."""
        if self.cap is None:
            return
        for layer in self.layers:
            low = min(n.v - n.c / 2 for n in layer)
            high = max(n.v + n.c / 2 for n in layer)
            shift = -low if low < 0 or high - low > self.cap else min(0.0, self.cap - high)
            for n in layer:
                n.v += shift

    def _spine(self) -> None:
        """Put the layers that hold one element on one line, so the main flow runs straight.

        The line is the centre of the widest of them. Every other one is narrower, so it fits.
        """
        singles = [layer[0] for layer in self.layers if len(layer) == 1 and layer[0].real]
        if len(singles) < 2:
            return
        spine = max(singles, key=lambda n: (n.c, -n.v)).v
        self.spine_v = spine
        for n in singles:
            n.v = spine

    def _ports(self) -> None:
        outs: dict[int, list[Seg]] = {}
        ins: dict[int, list[Seg]] = {}
        for s in self.segs:
            outs.setdefault(id(s.a), []).append(s)
            ins.setdefault(id(s.b), []).append(s)
        for segs in outs.values():
            node = segs[0].a
            segs.sort(key=lambda s: s.b.v)
            for i, s in enumerate(segs):
                s.vt = node.v + (i - (len(segs) - 1) / 2) * node.ptail if node.real else node.v
        for segs in ins.values():
            node = segs[0].b
            segs.sort(key=lambda s: s.a.v)
            for i, s in enumerate(segs):
                s.vh = node.v + (i - (len(segs) - 1) / 2) * node.phead if node.real else node.v
        for s in self.segs:
            if abs(s.vt - s.vh) < 0.5:
                s.vh = s.vt

    # ---------------------------------------------------------------- along

    def _lead(self, k: int) -> float:
        names = [
            text_width(self.edges[s.edge].kind, CAPTION, "mono") + 2
            for s in self.segs
            if s.k == k and s.first
        ]
        base = (6.0 + NAME_H + 8.0) if self.vertical else (6.0 + max(names, default=0.0) + 10.0)
        return base + self.extra.get(k, 0.0)

    def _rank(self, k: int) -> int:
        """Give each bending segment of gap ``k`` a track. Return how many tracks."""
        bends = [s for s in self.segs if s.k == k and s.vt != s.vh]

        def within(x: float, s: Seg) -> int:
            lo, hi = sorted((s.vt, s.vh))
            return int(lo + 0.5 < x < hi - 0.5)

        def score(a: Seg) -> float:
            total = 0.0
            for b in bends:
                if b is not a:
                    total += (within(a.vt, b) + within(b.vh, a)) - (
                        within(b.vt, a) + within(a.vh, b)
                    )
            return total

        placed: list[Seg] = []
        for s in sorted(bends, key=lambda s: (-score(s), min(s.vt, s.vh))):
            lo, hi = sorted((s.vt, s.vh))
            rank = 0
            for p in placed:
                plo, phi = sorted((p.vt, p.vh))
                if lo - 4 < phi and plo < hi + 4:
                    rank = max(rank, p.rank + 1)
            s.rank = rank
            placed.append(s)
        return max((s.rank for s in bends), default=-1) + 1

    @staticmethod
    def _uedge(n: Node, v: float, side: int) -> float:
        if n.kind == "entity" and n.c > 0:
            t = min(1.0, abs(v - n.v) / (n.c / 2))
            return n.uc + side * (n.a / 2) * math.sqrt(max(0.0, 1.0 - t * t))
        return n.uc + side * n.a / 2

    def _geometry(self) -> None:
        count = len(self.layers)
        self.tracks = [self._rank(k) for k in range(count - 1)]
        self.span = [max((n.a for n in layer if n.real), default=0.0) for layer in self.layers]
        self.lead = [self._lead(k) for k in range(count - 1)]
        trail = TRAIL if self.vertical else HTRAIL
        cursor = 24.0
        self.start = []
        for k in range(count):
            self.start.append(cursor)
            if k < count - 1:
                cut = self.rowof[k] != self.rowof[k + 1]
                cursor = (
                    24.0
                    if cut
                    else (cursor + self.span[k] + self.lead[k] + self.tracks[k] * TRACK + trail)
                )
        ends = [max(self.start[k] + self.span[k] for k in range(a, b)) for a, b in self.ranges]
        far = max(ends)
        for (a, b), end in zip(self.ranges, ends, strict=True):
            for k in range(a, b):  # the rows line up at the left: the first inputs
                self.start[k] += far - end
        m = sum(1 for s in self.segs if s.cut)
        self.collect = far + 14.0 + LANE * m + 14.0
        if len(self.ranges) > 1:  # the name of the bus stands between the drop and the collector
            last = [
                self.start[k] + self.span[k] / 2
                for k in range(*self.ranges[-1])
                for n in self.layers[k]
                if n.id in self.associated
            ]
            along = text_width(BUS_NAMES[0], CAPTION, "mono") + 2.0
            self.collect = max(self.collect, max(last, default=0.0) + along + 16.0)
        lane = 0
        for k, layer in enumerate(self.layers):
            for n in layer:
                n.u = self.start[k] + (self.span[k] - n.a) / 2 if n.real else self.start[k]
                if not n.real:
                    n.a = self.span[k]
        for s in self.segs:
            ut = self._uedge(s.a, s.vt, 1) if s.a.real else self.start[s.k] + self.span[s.k]
            uh = self._uedge(s.b, s.vh, -1) if s.b.real else self.start[s.k + 1]
            if s.cut:
                row = self.rowof[s.k + 1]
                a, b = self.ranges[row]
                right = min(self.start[k] for k in range(a, b)) - 28.0 - LANE * lane
                left = far + 14.0 + LANE * lane
                ych = self._row_low(row) + CHANNEL
                s.pts = [
                    (ut, s.vt),
                    (left, s.vt),
                    (left, ych),
                    (right, ych),
                    (right, s.vh),
                    (uh, s.vh),
                ]
                lane += 1
            elif s.vt == s.vh:
                s.pts = [(ut, s.vt), (uh, s.vh)]
            else:
                uc = self.start[s.k] + self.span[s.k] + self.lead[s.k] + s.rank * TRACK
                s.pts = [(ut, s.vt), (uc, s.vt), (uc, s.vh), (uh, s.vh)]

    # ---------------------------------------------------------------- buses

    def _node_box(self, n: Node) -> Box:
        return (n.u, n.v - n.c / 2, n.u + n.a, n.v + n.c / 2)

    def _buses(self) -> None:
        """The association and config buses, the agent and the config entities below the graph."""
        self.fixed, self.drops, self.bus, self.config_paths = [], [], {}, []
        self.wires = []
        self.agent_path, self.plan_paths, self.plan_dot, self.plan_names = [], [], None, []
        acts = [n for n in self.nodes if n.id in self.associated]
        if self.agent is None or not acts:
            return
        everyone = [*self.nodes, *self.dummies]
        vb = [self._row_low(r) + 26.0 for r in range(len(self.ranges))]
        v1 = vb[-1]
        row_ends: dict[int, list[float]] = {}
        spread = bus_spread() if self.vertical else 20.0
        v2 = v1 + spread if self.configs and not self.plans else None
        top = (v2 if v2 is not None else v1) + 28.0
        agent = self.agent
        ends: dict[str, list[float]] = {"assoc": [], "used": []}
        for n in acts:
            for kind, shift, vbus, lane in (
                ("assoc", -4.0 if v2 is not None else 0.0, vb[self.rowof[n.layer]], 9.0),
                ("used", 4.0, v2, 15.0),
            ):
                if vbus is None:
                    continue
                ud = n.uc + shift
                vs = n.v + n.c / 2
                blocked = any(
                    m is not n and m.v > n.v and m.u - 1 < ud < m.u + m.a + 1
                    for m in self.layers[n.layer]
                    if m.real
                )
                if blocked:
                    ul = self.start[n.layer] - lane
                    vj = vs + (7.0 if kind == "assoc" else 11.0)
                    path = [(ud, vs), (ud, vj), (ul, vj), (ul, vbus)]
                else:
                    path = [(ud, vs), (ud, vbus)]
                self.drops.append((kind, path))
                ends[kind].append(path[-1][0])
                if kind == "assoc":
                    row_ends.setdefault(self.rowof[n.layer], []).append(path[-1][0])
        if self.vertical:
            # The buses run down the right side. The agent and the config files sit below
            # the layers, left of the buses, and each bus turns left into its target.
            below = max(n.u + n.a for n in everyone) + 30.0
            right = v1 - 24.0

            def centre(n: Node) -> float:
                """On the spine of the flow when it fits left of the buses, else against them."""
                if self.spine_v is not None and self.spine_v + n.c / 2 <= right:
                    return self.spine_v
                return right - n.c / 2

            agent.u = below
            agent.v = centre(agent)
            head = agent.u + agent.a / 2 + ROOF_HALF
            self.agent_path = [(head, v1), (head, agent.v + agent.c / 2)]
            ends["assoc"].append(head)
            cursor = agent.u + agent.a + 14.0
            for cfg in self.configs:
                cfg.u = cursor
                cfg.v = centre(cfg)
                cursor += cfg.a + 14.0
                if v2 is not None:
                    self.config_paths.append([(cfg.uc, v2), (cfg.uc, cfg.v + cfg.c / 2)])
                    ends["used"].append(cfg.uc)
        else:
            last = [n for n in acts if self.rowof[n.layer] == len(self.ranges) - 1] or acts
            umid = sum(n.uc for n in last) / len(last)
            agent.u = umid - agent.a / 2
            agent.v = top + agent.c / 2
            self.agent_path = [(umid, v1), (umid, top)]
            ends["assoc"].append(umid)
            row_ends.setdefault(len(self.ranges) - 1, []).append(umid)
            cursor = agent.u + agent.a + 28.0
            if len(self.ranges) > 1:  # in rows the files stand right of the agent, inside the rows
                cursor = agent.u - 28.0
            for cfg in self.configs:
                if len(self.ranges) > 1:
                    cfg.u = cursor - cfg.a
                    cursor = cfg.u - 20.0
                else:
                    cfg.u = cursor
                    cursor += cfg.a + 20.0
                cfg.v = agent.v
                if v2 is not None:
                    self.config_paths.append([(cfg.uc, v2), (cfg.uc, cfg.v - cfg.c / 2)])
                    ends["used"].append(cfg.uc)
        if self.plans:
            self._plan_branch(agent)
        if len(self.ranges) > 1 and not self.vertical:
            self._tie(vb, row_ends, umid, top)
        else:
            self.bus["assoc"] = (v1, min(ends["assoc"]), max(ends["assoc"]))
        if v2 is not None:
            self.bus["used"] = (v2, min(ends["used"]), max(ends["used"]))
        for _, path in self.drops:
            self._fix(path)
        for wire, _ in self.wires:
            self._fix(wire)
        self._fix(self.agent_path)
        for path in self.config_paths:
            self._fix(path)
        for path in self.plan_paths:
            self._fix(path)

    def _tie(
        self, vb: list[float], row_ends: dict[int, list[float]], umid: float, top: float
    ) -> None:
        """Join the drops of the rows into one wire to the agent, with a collector at the left.

        Each drop runs down to the bus of its row and along it to the collector. The drop of
        the first row goes on down the collector and along the last bus to the agent, as one
        wire. A bus ends at its drop or at a junction, never in the open.
        """
        last = len(self.ranges) - 1
        first = min(row_ends)
        joined = first != last
        spine = [(umid, vb[last]), (umid, top)]
        if joined:
            spine = [(self.collect, vb[first]), (self.collect, vb[last]), *spine]
        rows: dict[int, list[list[Point]]] = {}
        for kind, path in self.drops:
            if kind == "assoc":
                r = min(range(len(vb)), key=lambda i: abs(vb[i] - path[-1][1]))
                rows.setdefault(r, []).append(path)
        ends = [umid]
        for r, paths in rows.items():
            paths.sort(key=lambda p: abs(p[-1][0] - (self.collect if joined else umid)))
            for i, path in enumerate(paths):
                ud = path[-1][0]
                target = self.collect if r != last else umid
                if r == last:
                    ends.append(ud)
                if r == first and i == 0:
                    self.wires.append(([*path, *spine], True))
                elif (r == last and joined and umid - 0.5 <= ud <= self.collect + 0.5) or abs(
                    ud - target
                ) < 0.5:
                    self.wires.append((path, False))
                else:
                    self.wires.append(([*path, (target, vb[r])], False))
        if joined:
            ends.append(self.collect)
        self.bus["assoc"] = (vb[last], min(ends), max(ends))

    def _plan_branch(self, agent: Node) -> None:
        """A dot on the line to the agent is the association. A branch runs to each plan.

        PROV-O names the plan of an association with ``prov:hadPlan``. The branch carries
        that name once, beside its middle, where no other line runs.
        """
        if not self.configs or len(self.agent_path) < 2:
            return
        (ua, va), (_, vb) = self.agent_path[0], self.agent_path[-1]
        width = text_width(PLAN_NAME, CAPTION, "mono") + 2
        if self.vertical:  # the line to the agent runs across, at u = ua
            vj = min((va + vb) / 2 + DOT_SHIFT, va - 2 * ROOF_HALF)
            self.plan_dot = (ua, vj)
            for cfg in self.configs:
                end = cfg.v + cfg.c / 2
                self.plan_paths.append([(ua, vj), (cfg.uc, vj), (cfg.uc, end)])
            um = (ua + self.configs[0].uc) / 2
            self.plan_names.append(
                (um - NAME_H / 2, vj + NAME_GAP, um + NAME_H / 2, vj + NAME_GAP + width)
            )
        else:  # the line to the agent runs along v, at u = ua
            vj = (va + vb) / 2
            self.plan_dot = (ua, vj)
            for cfg in self.configs:
                self.plan_paths.append([(ua, vj), (cfg.uc, vj), (cfg.uc, cfg.v - cfg.c / 2)])
            first = self.configs[0]
            um = (agent.u + agent.a + first.u) / 2
            if first.u < agent.u:
                um = (first.u + first.a + agent.u) / 2
            self.plan_names.append(
                (um - width / 2, vj + NAME_GAP, um + width / 2, vj + NAME_GAP + NAME_H)
            )

    def _fix(self, path: list[Point]) -> None:
        for p, q in itertools.pairwise(path):
            self.fixed.append((p, q))

    def _bus_names(self) -> None:
        """Print each bus name once, on the bus, clear of every line that meets it."""
        self.bus_name = {}
        for name, (v, u0, u1) in list(self.bus.items()):
            label = BUS_NAMES[0] if name.startswith("assoc") else BUS_NAMES[1]
            width = text_width(label, CAPTION, "mono") + 2
            along = NAME_H if self.vertical else width
            across = width if self.vertical else NAME_H
            blockers = sorted(
                {
                    p[0]
                    for p, q in self.fixed
                    if p[0] == q[0] and min(p[1], q[1]) - 0.5 <= v <= max(p[1], q[1]) + 0.5
                }
            )
            stops = [u0, *[b for b in blockers if u0 <= b <= u1], u1]
            spot: float | None = None
            for a, b in itertools.pairwise(stops):
                if b - a >= along + 10:
                    spot = (a + b) / 2
                    break
            if spot is None and len(self.ranges) > 1:  # the collector is made wide enough
                spot = (u0 + u1) / 2
            elif spot is None:
                u1 = u1 + along + 14.0
                self.bus[name] = (v, u0, u1)
                spot = u1 - along / 2 - 5.0
            if self.vertical:  # right of the bus
                lo, hi = v + NAME_GAP, v + NAME_GAP + across
            else:  # above the bus
                lo, hi = v - NAME_GAP - across, v - NAME_GAP
            self.bus_name[name] = (spot - along / 2, lo, spot + along / 2, hi)

    # ---------------------------------------------------------------- names

    def _obstacles(self) -> list[tuple[int, Box]]:
        found: list[tuple[int, Box]] = []
        for s in self.segs:
            for j, (p, q) in enumerate(zip(s.pts, s.pts[1:], strict=False)):
                owner = s.edge * 1000 + s.k * 10 + j if s.first else -1
                found.append((owner if j == 0 and s.first else -1, self._line_box(p, q)))
        found += [(-1, self._line_box(p, q)) for p, q in self.fixed]
        for n in [*self.nodes]:
            found.append((-1, self._node_box(n)))
        if self.agent is not None and self.bus:
            found.append((-1, self._node_box(self.agent)))
        return found

    @staticmethod
    def _line_box(p: Point, q: Point) -> Box:
        return (
            min(p[0], q[0]) - 1.5,
            min(p[1], q[1]) - 1.5,
            max(p[0], q[0]) + 1.5,
            max(p[1], q[1]) + 1.5,
        )

    def _solve_names(self) -> set[int]:
        """Place every relation name. Return the gaps where one could not be placed."""
        obstacles = self._obstacles()
        self.names = {}
        failed: set[int] = set()
        placed: list[Box] = []
        for s in self.segs:
            if not s.first:
                continue
            label = self.edges[s.edge].kind
            wb = text_width(label, CAPTION, "mono") + 2
            if s.cut:  # under the channel, near the foot of the line that re-enters the row
                u, v = s.pts[3][0] + 8.0, s.pts[3][1] + NAME_GAP
                self.names[s.edge] = (u, v, u + wb, v + NAME_H)
                placed.append(self.names[s.edge])
                continue
            own = -2  # a name keeps clear of its own wire too
            ut = s.pts[0][0]
            end = (s.pts[1][0] - 3.0) if len(s.pts) == 4 else (s.pts[-1][0] - HEAD_PITCH - 3.0)
            along, across = (NAME_H, wb) if self.vertical else (wb, NAME_H)
            v = s.vt
            if self.vertical:  # right of the wire, then left
                options = [(NAME_GAP, "right"), (-NAME_GAP - across, "left")]
            else:  # above the wire, then below
                options = [(-NAME_GAP - across, "above"), (NAME_GAP, "below")]
            best: tuple[int, Box] | None = None
            u = ut + 6.0
            while u + along <= end:
                for dv, _ in options:
                    box = (u, v + dv, u + along, v + dv + across)
                    hits = sum(
                        1 for owner, other in obstacles if owner != own and _touch(box, other, 1.0)
                    ) + sum(1 for other in placed if _touch(box, other, 2.0))
                    if best is None or hits < best[0]:
                        best = (hits, box)
                    if hits == 0:
                        break
                if best is not None and best[0] == 0:
                    break
                u += 4.0
            if best is None:
                best = (
                    1,
                    (ut + 6.0, v + options[0][0], ut + 6.0 + along, v + options[0][0] + across),
                )
            if best[0]:
                failed.add(s.k)
            self.names[s.edge] = best[1]
            placed.append(best[1])
        return failed

    # ---------------------------------------------------------------- run

    def run(self) -> None:
        """Lay the graph out. With no node there is nothing to do but the bounds."""
        if not self.nodes:
            return
        self._grow()
        self._layers()
        self._chains()
        self._order()
        self._place()
        self._fit()
        self._spine()
        self._rows()
        self._stack()
        self._ports()
        step = 14.0 if self.vertical else 10.0
        for _ in range(16):
            self._geometry()
            self._buses()
            self._bus_names()
            failed = self._solve_names()
            if not failed:
                break
            for k in failed:
                self.extra[k] = self.extra.get(k, 0.0) + step
        self._bounds()

    def _bounds(self) -> None:
        boxes: list[Box] = [self._node_box(n) for n in self.nodes]
        for s in self.segs:
            boxes += [self._line_box(p, q) for p, q in zip(s.pts, s.pts[1:], strict=False)]
        boxes += [self._line_box(p, q) for p, q in self.fixed]
        boxes += list(self.names.values()) + list(self.bus_name.values()) + self.plan_names
        for name, (v, u0, u1) in self.bus.items():
            boxes.append((u0, v, u1, v))
            del name
        if self.agent is not None and self.bus:
            boxes.append(self._node_box(self.agent))
            boxes += [self._node_box(c) for c in self.configs]
        self.bounds = (
            min(b[0] for b in boxes),
            min(b[1] for b in boxes),
            max(b[2] for b in boxes),
            max(b[3] for b in boxes),
        )
