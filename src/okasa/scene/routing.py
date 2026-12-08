"""Edges that meet the frame of a ``one_of`` group.

The members of a ``one_of`` group are alternatives. When one node outside the
group feeds all members, or when all members feed one node outside, one edge
says it. That edge ends at the frame border, or starts there. It does not fan
out inside the frame. A node that connects to only some members keeps its direct
edges. ``each_of`` groups keep the edges of their members, because all members run.

The four flow layouts share this code, so they agree on which edges merge:

1. :func:`plan_merges` decides from the model which edges merge.
2. The layout draws the nodes and routes every edge as before.
3. :func:`frame_edges` replaces the member end of one route per merge by a point
   on the frame border and hides the other routes of the merge.
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

from okasa.scene.layered import Point, route_path
from okasa.scene.parts import SIZE, frame_bracket
from okasa.scene.primitives import Box, Canvas
from okasa.scene.rows import BundleRoute
from okasa.scene.text import text_width
from okasa.semantics.model import EdgeView, SemanticModel
from okasa.themes import Theme

__all__ = [
    "FrameEdge",
    "MergedEdge",
    "align_edges",
    "draw_bracket",
    "draw_bundle",
    "facing_members",
    "frame_edges",
    "frame_keeps",
    "hidden_pairs",
    "plan_merges",
    "port_keeps",
]

Pair = tuple[str, str]
MERGEABLE = ("data", "control")
#: Distance between two ports on one side of a frame.
PORT_GAP = 14.0


@dataclass(frozen=True)
class MergedEdge:
    """Edges of one outside node and all members of a ``one_of`` group.

    Attributes
    ----------
    group
        Id of the group.
    incoming
        True when the outside node feeds the group, false when the group feeds it.
    outside
        Id of the node outside the group.
    pairs
        ``(source, target)`` of the member edges, in member order.
    edge_keys
        Keys of the model edges that the merged edge stands for.
    """

    group: str
    incoming: bool
    outside: str
    pairs: tuple[Pair, ...]
    edge_keys: tuple[str, ...]
    kind: str
    port: str | None = None
    label: str | None = None

    @property
    def source(self) -> str:
        return self.outside if self.incoming else self.group

    @property
    def target(self) -> str:
        return self.group if self.incoming else self.outside

    def data(self) -> dict[str, str]:
        """Attributes for the scene group of the edge."""
        return {
            "source": self.source,
            "target": self.target,
            "group": self.group,
            "edges": ",".join(self.edge_keys),
        }


@dataclass(frozen=True)
class FrameEdge:
    """A merged edge with its route. The route ends at the bracket of the frame.

    Attributes
    ----------
    bracket
        The two ends of a short bar parallel to the side of the frame, a few
        pixels outside it. It spans the members, so the reader sees "into any
        of these" (or "out of any of these"). The edge ends or starts on it.
    first
        True for the first merged edge on its side of the frame. That one draws
        the bracket, so the bar is drawn once.
    ticks
        Positions along the bracket of its short ticks, one at the centre of
        each member. They say "any one of these". Empty when the layout did not
        pass the members.
    """

    merged: MergedEdge
    points: tuple[Point, ...]
    rep: Pair = ("", "")
    bracket: tuple[Point, Point] | None = None
    first: bool = True
    ticks: tuple[float, ...] = ()


def _reaches(model: SemanticModel, members: set[str]) -> bool:
    """True when one member feeds another one, directly or through other nodes."""
    succs: dict[str, list[str]] = {}
    for e in model.edges:
        succs.setdefault(e.source, []).append(e.target)
    for m in members:
        seen: set[str] = set()
        stack = list(succs.get(m, ()))
        while stack:
            i = stack.pop()
            if i in seen:
                continue
            seen.add(i)
            if i in members:
                return True
            stack.extend(succs.get(i, ()))
    return False


def _same(edges: Sequence[EdgeView]) -> bool:
    first = edges[0]
    return all((e.kind, e.port, e.label) == (first.kind, first.port, first.label) for e in edges)


def plan_merges(
    model: SemanticModel,
    *,
    rank: Mapping[str, int] | None = None,
    member_ok: Callable[[str], bool] | None = None,
) -> tuple[MergedEdge, ...]:
    """Decide which edges merge into the frame of a ``one_of`` group.

    Parameters
    ----------
    rank
        Layer of every node. A group merges only when all its members share a
        layer, because only then does one frame hold them all.
    member_ok
        Optional test for a member node. A layout that cannot end an edge at its
        member may exclude the group.

    Returns
    -------
    tuple of MergedEdge
        In group order, incoming merges before outgoing ones. An edge belongs to
        at most one merge.
    """
    known = {n.id for n in model.nodes}
    taken: set[str] = set()
    out: list[MergedEdge] = []
    for g in model.groups:
        members = [m for m in g.members if m in known]
        if g.kind != "one_of" or len(members) < 2 or len(set(members)) != len(members):
            continue
        if rank is not None and len({rank[m] for m in members}) != 1:
            continue
        if member_ok is not None and not all(member_ok(m) for m in members):
            continue
        if _reaches(model, set(members)):
            continue
        for incoming in (True, False):
            for outside, edges in _by_outside(model, members, incoming).items():
                merged = _merge(g.id, members, incoming, outside, edges, taken)
                if merged is not None:
                    out.append(merged)
                    taken.update(merged.edge_keys)
    return tuple(out)


def _by_outside(
    model: SemanticModel, members: list[str], incoming: bool
) -> dict[str, list[EdgeView]]:
    inside = set(members)
    found: dict[str, list[EdgeView]] = {}
    for e in model.edges:
        near, far = (e.target, e.source) if incoming else (e.source, e.target)
        if near in inside and far not in inside:
            found.setdefault(far, []).append(e)
    return found


def _merge(
    group: str,
    members: list[str],
    incoming: bool,
    outside: str,
    edges: list[EdgeView],
    taken: set[str],
) -> MergedEdge | None:
    by_member: dict[str, list[EdgeView]] = {}
    for e in edges:
        by_member.setdefault(e.target if incoming else e.source, []).append(e)
    if set(by_member) != set(members) or any(len(v) != 1 for v in by_member.values()):
        return None
    chosen = [by_member[m][0] for m in members]
    if not _same(chosen) or chosen[0].kind not in MERGEABLE:
        return None
    if any(e.key in taken for e in chosen):
        return None
    first = chosen[0]
    return MergedEdge(
        group,
        incoming,
        outside,
        tuple((e.source, e.target) for e in chosen),
        tuple(e.key for e in chosen),
        first.kind,
        first.port,
        first.label,
    )


def hidden_pairs(edges: Sequence[FrameEdge]) -> set[Pair]:
    """Layout keys of the member edges that the merged edges replace."""
    return {p for fe in edges for p in fe.merged.pairs}


def frame_edges(
    merges: Sequence[MergedEdge],
    frames: Mapping[str, tuple[Box, float]],
    routes: Mapping[Pair, Sequence[Point]],
    direction: str,
    members: Mapping[str, Sequence[Box]] | None = None,
) -> list[FrameEdge]:
    """Route the merged edges to the frames that were drawn.

    Parameters
    ----------
    frames
        Group id to the frame box and the height of its tag band, measured from
        the top of the frame. Only groups with one frame for all members belong
        here. A merge without a frame is left out, so its edges stay direct.
    routes
        The route of every member edge, from the layered layout.
    direction
        ``LR`` or ``TB``.
    members
        Optional. Group id to the boxes of its members. With it the bracket gets
        one tick per member when all members face it (a grid or a stack gets
        none), and an edge meets the bracket on an "or" between two members
        that face it, never in the column or row of a single member. Without
        it every edge meets the bracket at the middle of its side.
    """
    lr = direction == "LR"
    wanted = [m for m in merges if m.group in frames and all(p in routes for p in m.pairs)]
    cross = 1 if lr else 0
    out: list[FrameEdge] = []
    for group, incoming in sorted({(m.group, m.incoming) for m in wanted}, key=lambda k: k):
        same = [m for m in wanted if (m.group, m.incoming) == (group, incoming)]
        box, tag = frames[group]
        picked = [(m, _pick(m, routes, cross, incoming)) for m in same]
        # the edge that comes from higher up (or further left) takes the first slot
        picked.sort(key=lambda t: _near(routes[t[1]], cross, incoming))
        bar = _bracket(box, tag, lr, incoming)
        boxes = list(members.get(group, ())) if members else []
        ticks: tuple[float, ...] = ()
        stops: list[float] | None = None
        if len(boxes) > 1:
            axis = 1 if lr else 0
            front = facing_members(boxes, lr, incoming)
            # ticks name every member. When some members lie behind others, ticks for
            # the front ones alone would leave the rest out, so the bar has none
            if len(front) == len(boxes):
                ticks = tuple(_centre(b, lr) for b in front)
            approach = [_near(routes[pair], cross, incoming) for _, pair in picked]
            stops = _meeting_points(front, (bar[0][axis], bar[1][axis]), approach, lr)
        for slot, (m, pair) in enumerate(picked):
            if stops is None:
                point = _slot(box, tag, slot, len(picked), lr, incoming)
            else:
                point = _slot(box, tag, 0, 1, lr, incoming)
                point = (point[0], stops[slot]) if lr else (stops[slot], point[1])
            pts = _join(routes[pair], point, box, lr, incoming)
            out.append(FrameEdge(m, tuple(pts), pair, bar, slot == 0, ticks))
    order = {m: k for k, m in enumerate(merges)}
    out.sort(key=lambda fe: order[fe.merged])
    return out


#: Distance of a bracket from the frame border.
BRACKET = 9.0
#: Room between a bracket and the place where an edge stops bending.
STUB = 12.0
#: Space between the members of a group and the side of their frame.
FRAME_SIDE = 10.0


def _bracket(box: Box, tag: float, lr: bool, incoming: bool) -> tuple[Point, Point]:
    """A bar parallel to the side of the frame that faces the edge, over the members."""
    if lr:
        x = box.x - BRACKET if incoming else box.x2 + BRACKET
        return (x, box.y + tag), (x, box.y2 - FRAME_SIDE)
    y = box.y - BRACKET if incoming else box.y2 + BRACKET
    return (box.x + FRAME_SIDE, y), (box.x2 - FRAME_SIDE, y)


#: Least distance, along a bracket, between a meeting point and a member centre.
MEMBER_CLEAR = 8.0
#: Least distance, along a bracket, between two meeting points.
MEETING_GAP = 9.0


def _centre(box: Box, lr: bool) -> float:
    return box.cy if lr else box.cx


def _gaps(boxes: Sequence[Box], lr: bool) -> list[float]:
    """Positions along the bracket of the "or" between neighbouring members."""
    order = sorted(boxes, key=lambda b: _centre(b, lr))
    out: list[float] = []
    for a, b in itertools.pairwise(order):
        if _centre(b, lr) - _centre(a, lr) < 1.0:
            continue  # one behind the other: the "or" lies across the bracket
        near, far = (a.y2, b.y) if lr else (a.x2, b.x)
        mid = (near + far) / 2 if near < far else (_centre(a, lr) + _centre(b, lr)) / 2
        out.append(mid)
    return out


def facing_members(boxes: Sequence[Box], lr: bool, incoming: bool) -> list[Box]:
    """The members that face a bracket: no other member lies between them and the bar.

    Members in one line along the bar all face it. In a grid only the first row
    faces the bar of the edges that come in, and only the last row faces the bar
    of the edges that go out. In a stack across the bar only the nearest one does.
    """

    def depth(b: Box) -> float:  # smaller is nearer the bar
        if lr:
            return b.x if incoming else -b.x2
        return b.y if incoming else -b.y2

    out: list[Box] = []
    for b in boxes:
        lo, hi = _span(b, lr)
        hidden = any(
            o is not b
            and depth(o) < depth(b) - 1.0
            and min(hi, _span(o, lr)[1]) - max(lo, _span(o, lr)[0]) > 1.0
            for o in boxes
        )
        if not hidden:
            out.append(b)
    return out


def _span(box: Box, lr: bool) -> tuple[float, float]:
    """The extent of a member along the bracket."""
    return (box.y, box.y2) if lr else (box.x, box.x2)


def _meeting_points(
    boxes: Sequence[Box], span: tuple[float, float], approach: Sequence[float], lr: bool
) -> list[float]:
    """Where each merged edge meets the bracket, in the order of ``approach``.

    ``boxes`` are the members that face the bracket. The point lies on an "or"
    between two of them, outside the extent of every member, so the edge never
    ends in the column (or the row) of one alternative. For an even number of
    members the edge takes the "or" nearest the middle, for an odd number the
    one nearest its approach. Several edges on one "or" sit side by side around
    it. With one facing member the point lies between the end of the bracket
    and that member, clear of its centre. Two points are at least
    ``MEETING_GAP`` apart. The result is in the order of ``approach``.
    """
    lo, hi = min(span), max(span)
    centres = sorted(_centre(b, lr) for b in boxes)
    extents = [_span(b, lr) for b in boxes]

    def clear(t: float) -> bool:
        return all(abs(t - c) >= MEMBER_CLEAR for c in centres) and lo <= t <= hi

    def free(t: float) -> bool:
        return lo <= t <= hi and not any(a + 1.0 < t < b - 1.0 for a, b in extents)

    ors = _gaps(boxes, lr)
    gaps = [t for t in ors if free(t)] or [t for t in ors if clear(t)]
    ends = [t for t in ((lo + centres[0]) / 2, (centres[-1] + hi) / 2) if clear(t)]
    even = len(boxes) % 2 == 0
    home: list[float | None] = []  # the "or" that each edge takes, or None
    used: list[float] = []
    for want in approach:
        aim = (lo + hi) / 2 if even else min(max(want, lo), hi)
        unused = [t for t in gaps if t not in home]
        if unused:  # an "or" of its own
            pick = min(unused, key=lambda t: (abs(t - aim), t))
            home.append(pick)
        elif gaps:  # share the nearest "or": the edges sit side by side around it
            pick = min(gaps, key=lambda t: (abs(t - aim), t))
            home.append(pick)
        else:
            fits = [t for t in ends if all(abs(t - u) >= MEETING_GAP for u in used)]
            if fits:
                pick = min(fits, key=lambda t: (abs(t - aim), t))
            else:  # too many edges for the room: keep them apart anyway
                pick = (max(used) + MEETING_GAP) if used else aim
            home.append(None)
        used.append(pick)
    for gap in sorted({t for t in home if t is not None}):
        sharing = [k for k, t in enumerate(home) if t == gap]
        for i, k in enumerate(sharing):
            used[k] = gap + (i - (len(sharing) - 1) / 2) * MEETING_GAP
    order = sorted(range(len(approach)), key=lambda k: approach[k])
    ranked = sorted(used)
    out = [0.0] * len(approach)
    for rank, k in enumerate(order):
        out[k] = ranked[rank]
    return out


def _join(route: Sequence[Point], slot: Point, box: Box, lr: bool, incoming: bool) -> list[Point]:
    """The route of a member edge, cut off at the frame and led to its slot on the bracket.

    The cut route loses its member port and the straight run into it. The end
    runs straight across the layer axis to the slot when the route is orthogonal,
    then straight along the layer axis to the bracket.
    """
    along, cross = (0, 1) if lr else (1, 0)
    pts = list(route) if incoming else list(route)[::-1]
    member = pts[-1][cross]
    zone = pts[-2][along] if len(pts) > 2 else pts[-1][along]
    pts = _outside(pts[:-1], box, lr)
    if len(pts) > 1 and abs(pts[-1][cross] - member) < 0.5 and abs(pts[-1][along] - zone) < 0.5:
        pts.pop()  # the straight run into the member port
    sign = -1.0 if incoming else 1.0
    edge = (box.x if incoming else box.x2) if lr else (box.y if incoming else box.y2)
    tip = edge + sign * (BRACKET + 1.2)
    zone = min(zone, tip - STUB) if incoming else max(zone, tip + STUB)
    corner = len(pts) > 1 and abs(pts[-1][along] - pts[-2][along]) < 0.5
    if corner and abs(pts[-1][cross] - member) < 0.5:  # an orthogonal route turned to the member
        pts[-1] = _at(pts[-1][along], slot[cross], lr)
    where = slot[cross]
    if pts and 0.0 < abs(pts[-1][cross] - where) < 4.0:
        where = pts[-1][cross]  # a jog of a few pixels is no use: the edge runs straight on
    pts += [_at(zone, where, lr), _at(tip, where, lr)]
    return pts if incoming else pts[::-1]


def _at(along: float, cross: float, lr: bool) -> Point:
    return (along, cross) if lr else (cross, along)


def draw_bracket(canvas: Canvas, fe: FrameEdge, theme: Theme, lr: bool) -> None:
    """Draw the bracket of a merged edge into its group, once per side of a frame."""
    if fe.bracket is None or not fe.first:
        return
    sign = 1.0 if fe.merged.incoming else -1.0
    toward = (sign, 0.0) if lr else (0.0, sign)
    frame_bracket(canvas, fe.bracket[0], fe.bracket[1], theme, toward=toward, ticks=fe.ticks)


def _pick(
    m: MergedEdge, routes: Mapping[Pair, Sequence[Point]], cross: int, incoming: bool
) -> Pair:
    """The member edge whose route is kept.

    That is a shortest route, to a member in the layer nearest to the outside
    node, and among those the one whose far end lies in the middle.
    """
    short = min(len(routes[p]) for p in m.pairs)
    ends = sorted(
        (k for k in range(len(m.pairs)) if len(routes[m.pairs[k]]) == short),
        key=lambda k: (routes[m.pairs[k]][0 if incoming else -1][cross], k),
    )
    return m.pairs[ends[(len(ends) - 1) // 2]]


def _near(route: Sequence[Point], cross: int, incoming: bool) -> float:
    """Cross position from which the route approaches the frame.

    That is the last waypoint, seen from the member, that does not lie in line
    with the member port.
    """
    pts = list(route) if incoming else list(route)[::-1]
    member = pts[-1][cross]
    for p in reversed(pts[:-1]):
        if abs(p[cross] - member) > 0.5:
            return p[cross]
    return member


def _slot(box: Box, tag: float, k: int, n: int, lr: bool, incoming: bool) -> Point:
    """Port ``k`` of ``n`` on a side of the frame, around the middle of that side.

    Edges into the group meet the side that faces the flow (left, or top). Edges
    out of the group leave the opposite side. No port sits beside a single member.
    """
    offset = (k - (n - 1) / 2) * PORT_GAP
    if lr:
        return (box.x if incoming else box.x2, box.cy + offset)
    return (box.cx + offset, box.y if incoming else box.y2)


#: Least space between a frame border and an edge that does not attach to it.
CLEARANCE = 14.0


def frame_keeps(
    model: SemanticModel, rank: Mapping[str, int], before: float, after: float
) -> dict[int, tuple[float, float]]:
    """Straight zones around the layers that hold the members of a group.

    ``before`` and ``after`` are how far a frame reaches beyond its members
    along the layer axis. Edges bend only outside these zones, at least
    ``CLEARANCE`` pixels plus the room for a bracket away from the frame. Pass
    the result as ``keep`` to :func:`~okasa.scene.layered.layered_layout`.
    """
    room = BRACKET + STUB + 2.0
    out: dict[int, tuple[float, float]] = {}
    for g in model.groups:
        ranks = [rank[m] for m in g.members if m in rank]
        if g.kind not in ("one_of", "each_of") or not ranks:
            continue
        lo, hi = min(ranks), max(ranks)
        a, b = out.get(lo, (0.0, 0.0))
        out[lo] = (max(a, before + max(CLEARANCE, room)), b)
        a, b = out.get(hi, (0.0, 0.0))
        out[hi] = (a, max(b, after + max(CLEARANCE, room)))
    return out


def port_keeps(
    model: SemanticModel,
    rank: Mapping[str, int],
    lr: bool,
    before: float,
    keeps: Mapping[int, tuple[float, float]],
    size: float = 11.0,
) -> dict[int, tuple[float, float]]:
    """Add room for the port labels of the edges into each layer to ``keeps``.

    A port label sits beside the straight end of its edge. Left to right the
    straight run must be as long as the label. Top to bottom it must be as tall.
    An edge into a group may end on the bracket outside the frame, ``before``
    pixels beyond the members, so that room counts too.
    """
    grouped = {m for g in model.groups if g.kind in ("one_of", "each_of") for m in g.members}
    out = dict(keeps)
    for e in model.edges:
        if not e.port or e.target not in rank:
            continue
        need = (text_width(e.port, size) if lr else size * 1.15) + 14.0
        if e.target in grouped:
            need += before + BRACKET + 2.0
        r = rank[e.target]
        a, b = out.get(r, (0.0, 0.0))
        out[r] = (max(a, need), b)
    return out


def align_edges(model: SemanticModel, rank: Mapping[str, int]) -> list[Pair]:
    """Hidden edges that keep the members of a group in one straight column.

    When a group is split over several layers, each member gets a link to the
    next one. The layout then lines them up, so that one frame holds them. The
    links are used for placing only and are never drawn.
    """
    out: list[Pair] = []
    for g in model.groups:
        if g.kind not in ("one_of", "each_of"):
            continue
        members = sorted((m for m in g.members if m in rank), key=lambda m: rank[m])
        out += [(a, b) for a, b in itertools.pairwise(members) if rank[a] < rank[b]]
    return out


def columns(model: SemanticModel, rank: Mapping[str, int]) -> list[list[str]]:
    """Members of each group that sit in different layers, to be aligned in one column."""
    out: list[list[str]] = []
    for g in model.groups:
        members = [m for m in g.members if m in rank]
        if g.kind in ("one_of", "each_of") and len({rank[m] for m in members}) > 1:
            out.append(members)
    return out


def _outside(route: Sequence[Point], box: Box, lr: bool) -> list[Point]:
    """The route without its last waypoints inside the frame.

    A group split over several layers, top to bottom, has waypoints between its
    first and last member. They go. Left to right all members share one layer.
    """
    pts = list(route)
    while not lr and len(pts) > 1 and box.y - 1 <= pts[-1][1] <= box.y2 + 1:
        pts.pop()
    return pts


def _no_stub(node: str) -> float:
    return 0.0


def _as_is(node: str) -> str:
    return node


def draw_bundle(
    canvas: Canvas,
    route: BundleRoute,
    theme: Theme,
    *,
    head: float,
    stub: Callable[[str], float] = _no_stub,
    name: Callable[[str], str] = _as_is,
) -> None:
    """Draw a bundle: one trunk with its rails and its count, then one short drop per edge.

    Each drop is a group with the role ``edge`` and the source and target of its
    model edge, so viewers and exporters still find every edge. ``stub`` gives
    the extra length of a drop into a node whose top lies below its box.
    ``name`` turns an id of the layout into the id of its model node.
    """
    c = theme.colors
    b = route.bundle
    n = len(b.edges)
    g = canvas.group(role="edge-bundle", data={"node": name(b.hub), "edges": str(n)})
    g.title = f"{n} edges {'from' if b.outgoing else 'into'} {b.hub}"
    d = route_path(route.trunk, "TB", trim=0.0 if b.outgoing else head * 0.8)
    g.path(d, stroke=c.edge, sw=1.25)
    if not b.outgoing:
        g.arrow_head(route.trunk[-1][0], route.trunk[-1][1], math.pi / 2, fill=c.edge, size=head)
    for a, z in route.rails:
        g.line(a[0], a[1], z[0], z[1], stroke=c.edge, sw=1.25)
    x, y = route.count
    anchor = "start" if b.outgoing else "end"
    g.text(x, y, f"{n} edges", size=SIZE["small"], fill=c.muted, anchor=anchor)
    for (s, t), (p, q) in route.drops:
        s, t = name(s), name(t)
        eg = canvas.group(role="edge", data={"source": s, "target": t})
        eg.title = f"{s} to {t}"
        if b.outgoing:
            end = (q[0], q[1] + stub(t))
            eg.line(p[0], p[1], end[0], end[1] - head * 0.8, stroke=c.edge, sw=1.25)
            eg.arrow_head(end[0], end[1], math.pi / 2, fill=c.edge, size=head)
        else:
            eg.line(p[0], p[1], q[0], q[1], stroke=c.edge, sw=1.25)
