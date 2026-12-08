"""Wrap a long left to right layout into rows.

A layered layout of a long flow is one very wide row. This module cuts the layers
into consecutive groups and stacks the groups top to bottom. Inside a row the
flow still runs left to right. The three layouts ``graph``, ``editorial`` and
``blocks`` share this code, so they wrap the same way.

An edge that crosses a row break is a *row connector*. It leaves the source on
its right side into the gap after the source layer (or the right margin when
that layer ends the row), runs down to a lane in the gutter below the row,
along the gutter, and down the gap before the target layer (or the left margin)
to enter the target on its left side. A connector that skips a row passes it in
the right margin. The path has right angles with rounded corners. Runs that
share a gutter, a gap or a margin get separate lanes. No connector crosses a
node, because gaps, gutters and margins hold no nodes.

Row breaks fall between stages. A stage that is wider than the target may be
cut between its layers when the caller allows it. A flow without stages breaks
between layers.
"""

from __future__ import annotations

import itertools
import math
import warnings
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, TypeVar

from okasa.scene.layered import LayeredLayout, Point, Row

if TYPE_CHECKING:
    from okasa.semantics.model import SemanticModel

T = TypeVar("T")

__all__ = [
    "SQUEEZE",
    "WRAP_MODES",
    "Bundle",
    "BundleRoute",
    "break_cost",
    "cap_candidates",
    "check_direction",
    "check_wrap_options",
    "choose_breaks",
    "crossing_edges",
    "find_bundles",
    "flow_weights",
    "grid_ranks",
    "has_tall_layer",
    "layout_rows",
    "moved_bundle",
    "pack_rows",
    "pick_row_plan",
    "route_bundles",
    "row_cuts",
    "row_of_rank",
    "stage_pieces",
    "target_width",
    "warn_top_to_bottom",
    "wrap_flow",
    "wrap_rows",
]

WRAP_MODES = ("auto", "stages", "none")

#: Distance between two lanes of a connector.
LANE = 16.0
#: Distance between two lanes of connectors in one gap between layers.
GAP_LANE = 8.0
#: Smallest target width for which a stage may be cut between layers.
SPLIT_FROM = 1000.0
#: Lane scales tried, in order, when a flow with very many long edges does not fit.
SQUEEZE = (0.6, 0.4, 0.3, 0.2, 0.12, 0.06, 0.03)
#: Page margin that surrounds the layout, left and right. Used for the default target.
MARGIN = 84.0
#: A layer with more nodes than this is too tall as a column: at a set width it becomes a grid.
TALL_LAYER = 24


def check_direction(value: object) -> str:
    """Validate the layout option ``direction``. Returns ``lr`` or ``tb``.

    The value is case-insensitive. ``auto`` is an alias of ``lr``.
    """
    word = str(value).lower()
    if word in ("lr", "auto"):
        return "lr"
    if word == "tb":
        return "tb"
    raise ValueError(f"direction must be 'lr' or 'tb', not {value!r}")


def warn_top_to_bottom(width: float | None) -> None:
    """Say that a flow turned top to bottom because it did not fit left to right."""
    at = f"{width:,.0f} px" if width else "the width"
    warnings.warn(
        f"drawn top to bottom: the flow does not fit left to right in {at}",
        UserWarning,
        stacklevel=5,
    )


def check_wrap_options(wrap: object, wrap_width: object) -> tuple[str, float]:
    """Validate the layout options ``wrap`` and ``wrap_width``."""
    if wrap not in WRAP_MODES:
        raise ValueError(f"wrap must be one of {', '.join(WRAP_MODES)}, not {wrap!r}")
    try:
        width = float(wrap_width)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        raise ValueError(f"wrap_width must be a number, not {wrap_width!r}") from None
    if width < 200:
        raise ValueError("wrap_width must be at least 200 pixels")
    return str(wrap), width


def target_width(avail: float | None, wrap_width: float, margin: float = MARGIN) -> float:
    """Width that the layout should not exceed.

    ``avail`` is the room that the caller gave, or ``None``. Without it the
    target is ``wrap_width`` less the page margin.
    """
    return avail if avail is not None else wrap_width - margin


def layout_rows(layout: LayeredLayout) -> tuple[Row, ...]:
    """The rows of a layout. A layout of one row gets one synthetic row."""
    if layout.rows:
        return layout.rows
    last = max(len(layout.layers) - 1, 0)
    left = min((b.x for b in layout.boxes.values()), default=0.0)
    return (Row(0, last, 0.0, layout.height, left, layout.width),)


def row_of_rank(layout: LayeredLayout, rank: int) -> int:
    """Index of the row that holds layer ``rank``."""
    for k, row in enumerate(layout_rows(layout)):
        if row.first <= rank <= row.last:
            return k
    return 0


def stage_pieces(layout: LayeredLayout, lo: int, hi: int) -> list[tuple[int, int, int, bool]]:
    """Split the layers ``lo`` to ``hi`` of a stage by row.

    Returns ``(row index, first layer, last layer, is first piece)`` per piece.
    """
    out: list[tuple[int, int, int, bool]] = []
    for k, row in enumerate(layout_rows(layout)):
        a, b = max(lo, row.first), min(hi, row.last)
        if a <= b:
            out.append((k, a, b, not out))
    return out


# --------------------------------------------------------------------- breaks


def choose_breaks(
    layout: LayeredLayout,
    *,
    mode: str,
    target: float,
    stages: Sequence[tuple[int, int]] = (),
    together: Sequence[tuple[int, int]] = (),
    split: bool = True,
    zone: float = 0.0,
    cost: Callable[[int], float] | None = None,
) -> tuple[int, ...]:
    """Choose the layers that start a new row.

    Parameters
    ----------
    mode
        ``none``, ``stages`` or ``auto``. See :func:`wrap_flow`.
    target
        Width that a row may fill, with its two lane zones.
    stages
        First and last layer of each stage, in reading order. Empty when the
        flow has no stage bands.
    together
        First and last layer of groups that a break must not cut.
    split
        Allow a cut inside a stage when the stage alone is wider than the target.
    zone
        Width of one lane zone, which a row gives up on each side.
    cost
        Optional. Price of a break before a layer. With it, and without forced
        stage starts, the flow takes the fewest rows and, among those, the
        breaks of least total price. Without it every row is filled as far as it goes.
    """
    n = len(layout.starts)
    if mode == "none" or n < 2:
        return ()
    forbidden = {b for lo, hi in together for b in range(lo + 1, hi + 1)}
    stage_starts = sorted({lo for lo, _ in stages if 0 < lo < n} - forbidden)
    if mode == "stages" and not split:
        return tuple(stage_starts)
    if mode == "auto" and layout.width <= target:
        return ()
    every = [b for b in range(1, n) if b not in forbidden]
    between = stage_starts if stages else every
    forced = stage_starts if mode == "stages" else []

    def span(a: int, b: int) -> float:
        return layout.starts[b] + layout.depths[b] - layout.starts[a]

    if cost is not None and not forced:
        return _cheapest_breaks(n, between, every, span, zone, target, split, cost)
    breaks: list[int] = []
    a = 0
    while True:
        stop = min((b for b in forced if b > a), default=n)
        e = a
        while e + 1 < stop and span(a, e + 1) + 2 * zone <= target:
            e += 1
        if forced and e + 1 >= stop:  # the stage fits: the next stage starts a row
            if stop >= n:
                break
            breaks.append(stop)
            a = stop
            continue
        if e >= n - 1:
            break
        nxt = [b for b in between if a < b <= e + 1]
        if not nxt and split:
            nxt = [b for b in every if a < b <= e + 1]
        if nxt:
            b = max(nxt)
        else:  # nothing fits: take the next break after the row, and let the row be wide
            later = [b for b in (forced or between) if b > e + 1]
            if not later:
                break
            b = min(later)
        breaks.append(b)
        a = b
    return tuple(breaks)


def has_tall_layer(rank: dict[str, int]) -> bool:
    """True when some layer holds more nodes than ``TALL_LAYER``."""
    counts: dict[int, int] = {}
    for r in rank.values():
        counts[r] = counts.get(r, 0) + 1
    return max(counts.values(), default=0) > TALL_LAYER


def flow_weights(model: SemanticModel) -> dict[tuple[str, str], float]:
    """Weight of every edge for the choice of row breaks.

    An edge that leaves an operation weighs more: an operation and its output read
    best in one row.
    """
    data = {n.id for n in model.nodes if n.is_data}
    return {(e.source, e.target): 1.0 if e.source in data else 4.0 for e in model.edges}


def break_cost(
    rank: dict[str, int], edges: Sequence[tuple[str, str, float]]
) -> Callable[[int], float]:
    """Price of a break before a layer: the weights of the edges that it cuts.

    ``edges`` lists ``(source, target, weight)``. Give a larger weight to an edge
    that should stay inside a row, such as an operation and its output.
    """

    def cost(layer: int) -> float:
        return sum(w for s, t, w in edges if rank[s] < layer <= rank[t])

    return cost


def row_cuts(
    layout: LayeredLayout,
    weights: dict[tuple[str, str], float],
    sources: Collection[str] = (),
) -> float:
    """Total weight of the edges whose ends sit in two rows of a wrapped layout.

    An edge from one of ``sources`` that reaches two rows or more down costs extra.
    """
    total = 0.0
    for (a, b), w in weights.items():
        ra, rb = row_of_rank(layout, layout.ranks[a]), row_of_rank(layout, layout.ranks[b])
        if ra != rb:
            total += w
            if a in sources and abs(rb - ra) >= 2:
                total += 3.0 * w
    return total


def pick_row_plan(
    sizes: Sequence[tuple[float, float]],
    build: Callable[[tuple[float, float], bool], T | None],
    layout_of: Callable[[T], LayeredLayout],
    width_of: Callable[[T], float],
    avail: float,
    weights: dict[tuple[str, str], float],
    sources: Collection[str] = (),
) -> T | None:
    """Choose a plan for a flow that must step down into rows.

    ``sizes`` lists ``(card width, rank gap)`` from the widest to the narrowest.
    ``build(size, pull)`` returns a plan, or ``None`` when that plan is not allowed.
    The result has the fewest rows that any size gives. Among the plans with that
    row count it cuts the fewest weighted edges, and then takes the widest size.
    ``None``: no size fits ``avail``.
    """

    def rows_of(plan: T) -> int:
        return len(layout_rows(layout_of(plan)))

    def plans(size: tuple[float, float]) -> list[T]:
        got = [build(size, pull) for pull in (False, True)]
        return [p for p in got if p is not None and width_of(p) <= avail]

    least = plans(sizes[-1])
    if not least:
        return None
    fewest = min(rows_of(p) for p in least)
    best: list[tuple[float, int, T]] = []
    for k, size in enumerate(sizes):
        for p in plans(size):
            if rows_of(p) == fewest:
                best.append((row_cuts(layout_of(p), weights, sources), k, p))
    return min(best, key=lambda t: (t[0], t[1]))[2] if best else None


def _cheapest_breaks(
    n: int,
    between: Sequence[int],
    every: Sequence[int],
    span: Callable[[int, int], float],
    zone: float,
    target: float,
    split: bool,
    cost: Callable[[int], float],
) -> tuple[int, ...]:
    """Fewest rows first, then the least total price of the breaks. Ties break late."""
    memo: dict[int, tuple[int, float, tuple[int, ...]]] = {}

    def best(a: int) -> tuple[int, float, tuple[int, ...]]:
        if a in memo:
            return memo[a]
        e = a
        while e + 1 < n and span(a, e + 1) + 2 * zone <= target:
            e += 1
        result: tuple[int, float, tuple[int, ...]] = (1, 0.0, ())
        if e < n - 1:
            nxt = [b for b in between if a < b <= e + 1]
            if not nxt and split:
                nxt = [b for b in every if a < b <= e + 1]
            if not nxt:  # nothing fits: take the next break after the row
                later = [b for b in between if b > e + 1]
                nxt = [min(later)] if later else []
            options = []
            for b in nxt:
                rows, price, rest = best(b)
                options.append((rows + 1, price + cost(b), (b, *rest)))
            if options:
                result = min(options, key=lambda o: (o[0], o[1], -o[2][0]))
        memo[a] = result
        return result

    return best(0)[2]


# ----------------------------------------------------------------------- wrap


@dataclass
class _Hop:
    """One edge that crosses a row break.

    It leaves its source into the gap after the source layer, or into the right
    margin when the source layer ends its row. It runs down that lane to a
    gutter, along the gutter, and down the gap before the target layer, or the
    left margin, to the height of its target port. A hop that skips rows passes
    them in the right margin.
    """

    key: tuple[str, str]
    src: int  # source row
    dst: int  # target row
    rs: int  # source layer
    rt: int  # target layer
    p0: Point = (0.0, 0.0)
    pt: Point = (0.0, 0.0)
    out_gap: bool = False  # leaves through a gap, else through the right margin
    in_gap: bool = False  # enters through a gap, else through the left margin
    g_out: float = 0.0  # gutter lane below the source row, for a hop through a gap that skips
    g_in: float = 0.0  # gutter lane above the target row
    x_out: float = 0.0
    x_in: float = 0.0
    x_right: float = 0.0
    port: float | None = None  # layout y of the target port, when the order of ports changed


def wrap_rows(
    layout: LayeredLayout,
    breaks: Sequence[int],
    *,
    lead: float,
    tail: float,
    side: float = 14.0,
) -> LayeredLayout:
    """Cut a left to right layout into rows at the given layers and stack them.

    An edge between rows travels only in the gaps between layers, in the
    gutters between rows and, when it skips a row, in the right margin. Its runs
    are straight and meet at rounded corners. Lanes of one gutter or one margin
    are at least ``LANE`` pixels apart. Lanes of one gap share its room for bends.

    Parameters
    ----------
    breaks
        First layer of every row but the first.
    lead
        Space above the content of every row but the first. It holds the heading
        of the stage and the tags of groups.
    tail
        Space below the content of every row, before the gutter.
    side
        Extent of bands and frames beyond the nodes, left and right. Lanes keep
        outside of it.
    """
    if layout.direction != "LR" or not breaks or not layout.starts:
        return layout
    n = len(layout.starts)
    bounds = [0, *sorted(set(breaks)), n]
    spans = list(itertools.pairwise(bounds))
    row_of = [0] * n
    for k, (a, b) in enumerate(spans):
        for r in range(a, b):
            row_of[r] = k

    routes = {key: _tag_points(layout, key) for key in layout.routes}
    hops = _find_hops(routes, row_of)
    hop_keys = {h.key for h in hops}
    extent = _row_extents(layout, spans, row_of, routes, hop_keys)
    widths = [layout.starts[b - 1] + layout.depths[b - 1] - layout.starts[a] for a, b in spans]
    inner = max(widths)
    gutters = _gutter_lanes(layout, hops, spans, len(spans) - 1)
    tops: list[float] = []
    for k in range(len(spans)):
        if k == 0:
            tops.append(0.0)
            continue
        height = extent[k - 1][1] - extent[k - 1][0]
        count = gutters[k - 1]
        gutter = 12.0 + LANE * (count - 1) if count else 10.0
        tops.append(tops[-1] + height + tail + gutter + lead)
    dy = [tops[k] - extent[k][0] for k in range(len(spans))]
    gut_top = [tops[k] + (extent[k][1] - extent[k][0]) + tail for k in range(len(spans) - 1)]

    for h in hops:
        p0, pt = layout.routes[h.key][0], layout.routes[h.key][-1]
        h.p0 = (p0[0] - layout.starts[spans[h.src][0]], p0[1] + dy[h.src])
        h.pt = (
            pt[0] - layout.starts[spans[h.dst][0]],
            (pt[1] if h.port is None else h.port) + dy[h.dst],
        )
        h.g_in = gut_top[h.dst - 1] + 6.0 + h.g_in * LANE
        h.g_out = gut_top[h.src] + 6.0 + h.g_out * LANE
    right, left = _margin_lanes(hops)
    lanes = max(right, left)
    zone = side + LANE * lanes + 6.0 if lanes else 0.0
    dx = [zone - layout.starts[a] for a, _ in spans]
    _gap_lanes(layout, hops, spans)
    for h in hops:
        h.p0 = (h.p0[0] + zone, h.p0[1])
        h.pt = (h.pt[0] + zone, h.pt[1])
        h.x_out += zone
        h.x_in += zone if h.in_gap else zone - side
        h.x_right += zone + inner + side

    def move(p: Point, rank: int) -> Point:
        k = row_of[rank]
        return (p[0] + dx[k], p[1] + dy[k])

    boxes = {
        i: b.moved(dx[row_of[layout.ranks[i]]], dy[row_of[layout.ranks[i]]])
        for i, b in layout.boxes.items()
    }
    out_routes: dict[tuple[str, str], tuple[Point, ...]] = {}
    steps: dict[tuple[str, str], tuple[int, ...]] = {}
    for key, pts in routes.items():
        if key in hop_keys:
            continue
        out_routes[key] = tuple(move(p, r) for p, r in pts)
        steps[key] = tuple(r for _, r in pts)
    entries: dict[tuple[str, str], Point] = {}
    for h in hops:
        out_routes[h.key], steps[h.key] = _connector(h)
        entries[h.key] = (h.x_in, h.g_in)
    rows = tuple(
        Row(
            a,
            b - 1,
            tops[k],
            tops[k] + extent[k][1] - extent[k][0],
            layout.starts[a] + dx[k],
            layout.starts[b - 1] + layout.depths[b - 1] + dx[k],
        )
        for k, (a, b) in enumerate(spans)
    )
    return LayeredLayout(
        boxes,
        out_routes,
        2 * zone + inner,
        rows[-1].bottom,
        "LR",
        dict(layout.ranks),
        layout.layers,
        tuple(s + dx[row_of[r]] for r, s in enumerate(layout.starts)),
        layout.depths,
        rows,
        entries,
        layout.keeps,
        steps,
    )


def _connector(h: _Hop) -> tuple[tuple[Point, ...], tuple[int, ...]]:
    """The orthogonal route of a hop, with the layer of each point."""
    x0, y0 = h.p0
    xt, yt = h.pt
    pts: list[tuple[Point, int]] = [((x0, y0), h.rs)]
    if h.out_gap:
        pts.append(((h.x_out, y0), h.rs))
        if h.dst > h.src + 1:  # skip rows in the right margin
            pts += [((h.x_out, h.g_out), h.rs), ((h.x_right, h.g_out), h.rs)]
            pts.append(((h.x_right, h.g_in), h.rt))
        else:
            pts.append(((h.x_out, h.g_in), h.rs))
    else:
        pts += [((h.x_right, y0), h.rs), ((h.x_right, h.g_in), h.rt)]
    pts += [((h.x_in, h.g_in), h.rt), ((h.x_in, yt), h.rt), ((xt, yt), h.rt)]
    clean: list[tuple[Point, int]] = []
    for p, r in pts:
        if clean and abs(clean[-1][0][0] - p[0]) < 1e-6 and abs(clean[-1][0][1] - p[1]) < 1e-6:
            continue
        clean.append((p, r))
    return tuple(p for p, _ in clean), tuple(r for _, r in clean)


def _port_y(layout: LayeredLayout, h: _Hop) -> float:
    return layout.routes[h.key][-1][1] if h.port is None else h.port


def _order_ports(layout: LayeredLayout, hops: list[_Hop], spans: list[tuple[int, int]]) -> None:
    """Order the ports of the hops into one target so that these wires do not cross.

    The wire of the later source row takes the upper lane of the gutter. Among
    sources of one row, the one further left does, or the lower one for wires that
    skip rows: these pass the right margin, so the higher one stays outside them.
    The upper lane takes the lowest port and the outer lane of the left margin, so
    no drop meets the run of another wire. The ports that the hops hold are shared
    out again in that order.
    """
    groups: dict[str, list[_Hop]] = {}
    for h in hops:
        groups.setdefault(h.key[1], []).append(h)
    for group in groups.values():
        if len(group) < 2:
            continue

        def lane_order(h: _Hop) -> tuple[int, float, tuple[str, str]]:
            if h.dst > h.src + 1:
                return (-h.src, -layout.routes[h.key][0][1], h.key)
            first = layout.starts[spans[h.src][0]]
            return (-h.src, layout.routes[h.key][0][0] - first, h.key)

        ports = sorted((layout.routes[h.key][-1][1] for h in group), reverse=True)
        for h, y in zip(sorted(group, key=lane_order), ports, strict=True):
            h.port = y


def _gutter_lanes(
    layout: LayeredLayout, hops: list[_Hop], spans: list[tuple[int, int]], count: int
) -> list[int]:
    """Give every horizontal run of a hop a lane in its gutter. Return the lanes per gutter.

    Runs into the next row take the upper lanes, the one whose target port lies
    lower first, so that runs do not cross the drops of other runs. Runs out to
    the right margin take the lower lanes, the one whose target port lies higher
    first, so that they meet the margin in the order they leave it. Runs that do
    not overlap share a lane.
    """
    runs: dict[int, list[tuple[tuple[float, float], float, _Hop, str]]] = {}
    for h in hops:
        last = spans[h.src][1] - 1
        h.out_gap = h.rs < last
        h.in_gap = h.rt > spans[h.dst][0]
        lo = layout.starts[spans[h.dst][0]]
        x_in = layout.starts[h.rt] - lo if h.in_gap else -1e9
        if h.out_gap and h.dst > h.src + 1:
            x0 = layout.starts[h.rs] - layout.starts[spans[h.src][0]]
            runs.setdefault(h.src, []).append(((x0, 1e9), 0.0, h, "out"))
            runs.setdefault(h.dst - 1, []).append(((x_in, 1e9), 0.0, h, "in"))
        elif h.out_gap:
            x0 = layout.starts[h.rs] - layout.starts[spans[h.src][0]]
            span = (min(x0, x_in), max(x0, x_in))
            runs.setdefault(h.dst - 1, []).append((span, 0.0, h, "in"))
        else:
            runs.setdefault(h.dst - 1, []).append(((x_in, 1e9), 0.0, h, "in"))
    _order_ports(layout, hops, spans)
    out = [0] * count
    for g, items in runs.items():
        items.sort(
            key=lambda t: (
                t[3] == "out",
                _port_y(layout, t[2]) if t[3] == "out" else -_port_y(layout, t[2]),
                t[0],
                t[2].key,
            )
        )
        used: list[list[tuple[float, float]]] = []
        for (a, b), _, h, which in items:
            free = [k for k, taken in enumerate(used) if all(b < c or d < a for c, d in taken)]
            k = free[0] if free else len(used)
            if not free:
                used.append([])
            used[k].append((a - LANE, b + LANE))
            setattr(h, "g_in" if which == "in" else "g_out", float(k))
        out[g] = len(used)
    return out


def _margin_lanes(hops: list[_Hop]) -> tuple[int, int]:
    """Lanes in the right and the left margin. Return how many each margin needs."""
    right: list[list[tuple[float, float]]] = []
    for h in sorted(hops, key=lambda h: (h.g_in, h.p0[1], h.key)):
        if h.out_gap and h.dst == h.src + 1:
            continue
        lo = h.g_out if h.out_gap else h.p0[1]
        k = _free(right, lo, h.g_in)
        h.x_right = LANE * (k + 1)
    left: list[list[tuple[float, float]]] = []
    for h in sorted(hops, key=lambda h: (h.pt[1], h.g_in, h.key)):  # the lowest end goes outside
        if h.in_gap:
            continue
        k = _free(left, h.g_in, h.pt[1])
        h.x_in = -LANE * (k + 1)
    return len(right), len(left)


def _free(used: list[list[tuple[float, float]]], lo: float, hi: float) -> int:
    lo, hi = min(lo, hi) - LANE / 2, max(lo, hi) + LANE / 2
    for k, taken in enumerate(used):
        if all(hi < a or b < lo for a, b in taken):
            taken.append((lo, hi))
            return k
    used.append([(lo, hi)])
    return len(used) - 1


def _gap_lanes(layout: LayeredLayout, hops: list[_Hop], spans: list[tuple[int, int]]) -> None:
    """Place the vertical runs of hops in the room for bends of their gaps.

    The x of each run is relative to the start of its row.
    """
    keep = layout.keeps or tuple((0.0, 0.0) for _ in layout.starts)
    runs: list[tuple[int, int, float, float, _Hop]] = []  # gap, 0 in or 1 out, y range, hop
    for h in hops:
        if h.in_gap:
            runs.append((h.rt - 1, 0, h.g_in, h.pt[1], h))
        if h.out_gap:
            end = h.g_out if h.dst > h.src + 1 else h.g_in
            runs.append((h.rs, 1, h.p0[1], end, h))
    # drops into a row are placed first, then runs out of a row
    # a drop from a lower lane stands nearer the target: the upper lane goes outside it

    def turns_right(h: _Hop) -> bool:
        if h.dst > h.src + 1 or not h.in_gap:
            return h.dst > h.src + 1
        here = layout.starts[h.rs] - layout.starts[spans[h.src][0]]
        there = layout.starts[h.rt] - layout.starts[spans[h.dst][0]]
        return there > here

    def order(t: tuple[int, int, float, float, _Hop]) -> tuple[object, ...]:
        gap, out, y0, y1, h = t
        if not out:
            return (0, gap, False, -y0, h.key)
        # a run out that turns right: the one that leaves the gap first stands right of the others
        right = turns_right(h)
        return (1, gap, right, -y1 if right else y0, h.key)

    runs.sort(key=order)
    placed: list[tuple[float, float, float]] = []  # x, y range of the runs placed so far
    for gap, out, y0, y1, h in runs:
        row = next(k for k, (a, b) in enumerate(spans) if a <= gap < b)
        base = layout.starts[spans[row][0]]
        lo = layout.starts[gap] + layout.depths[gap] + keep[gap][1] - base
        hi = layout.starts[gap + 1] - keep[gap + 1][0] - base
        n = max(1, int((hi - lo - 4.0) // GAP_LANE) + 1)
        mid = (lo + hi) / 2
        xs = [mid + (k - (n - 1) / 2) * GAP_LANE for k in range(n)]
        # the middle of the gap first, then the left side for a drop, the right side for a run out
        xs.sort(key=lambda x: ((x > mid + 0.1) if not out else (x < mid - 0.1), abs(x - mid)))
        a, b = min(y0, y1) - 4.0, max(y0, y1) + 4.0

        def room(x: float, a: float = a, b: float = b) -> float:
            near = [abs(x - px) for px, pa, pb in placed if pa < b and a < pb]
            return min(near, default=math.inf)

        x = next((x for x in xs if room(x) >= GAP_LANE - 0.1), None)
        if x is None:  # a crowded gap: the lane that keeps furthest from the others
            x = max(xs, key=room)
        placed.append((x, a, b))
        if out:
            h.x_out = x
        else:
            h.x_in = x


def _tag_points(layout: LayeredLayout, key: tuple[str, str]) -> list[tuple[Point, int]]:
    """Points of a route with the layer that each one belongs to."""
    pts = layout.routes[key]
    steps = layout.steps.get(key)
    if steps is None or len(steps) != len(pts):
        a, b = layout.ranks[key[0]], layout.ranks[key[1]]
        steps = tuple([a] * (len(pts) - 1) + [b])
    return list(zip(pts, steps, strict=True))


def _row_extents(
    layout: LayeredLayout,
    spans: list[tuple[int, int]],
    row_of: list[int],
    routes: dict[tuple[str, str], list[tuple[Point, int]]],
    hops: set[tuple[str, str]],
) -> list[tuple[float, float]]:
    lo = [float("inf")] * len(spans)
    hi = [float("-inf")] * len(spans)
    for i, box in layout.boxes.items():
        k = row_of[layout.ranks[i]]
        lo[k], hi[k] = min(lo[k], box.y), max(hi[k], box.y2)
    for key, pts in routes.items():
        if key in hops:
            continue
        for (_, y), r in pts:
            k = row_of[r]
            lo[k], hi[k] = min(lo[k], y), max(hi[k], y)
    return [
        (a if a != float("inf") else 0.0, b if b != float("-inf") else 0.0)
        for a, b in zip(lo, hi, strict=True)
    ]


def _find_hops(
    routes: dict[tuple[str, str], list[tuple[Point, int]]], row_of: list[int]
) -> list[_Hop]:
    """Edges whose ends lie in different rows."""
    hops: list[_Hop] = []
    for key, pts in sorted(routes.items()):
        a, b = row_of[pts[0][1]], row_of[pts[-1][1]]
        if a != b:
            hops.append(_Hop(key, a, b, pts[0][1], pts[-1][1]))
    return hops


# ----------------------------------------------------------------- the driver


def crossing_edges(layout: LayeredLayout, breaks: Sequence[int]) -> frozenset[tuple[str, str]]:
    """Edges of a layout whose ends lie on two sides of a row break."""
    bounds = sorted(set(breaks))

    def row(rank: int) -> int:
        return sum(1 for b in bounds if rank >= b)

    return frozenset(
        key for key in layout.routes if row(layout.ranks[key[0]]) != row(layout.ranks[key[1]])
    )


def wrap_flow(
    layout: LayeredLayout,
    *,
    mode: str,
    target: float,
    stages: Sequence[tuple[int, int]] = (),
    together: Sequence[tuple[int, int]] = (),
    lead: float,
    tail: float = 18.0,
    side: float = 14.0,
    relayout: Callable[[frozenset[tuple[str, str]]], LayeredLayout] | None = None,
    split_from: float = SPLIT_FROM,
    cut_cost: Callable[[int], float] | None = None,
) -> LayeredLayout:
    """Wrap a left to right layout according to the option ``wrap``.

    ``none`` returns the layout. ``stages`` starts a new row at every stage. ``auto``
    wraps only when the layout is wider than ``target``. It packs consecutive
    stages into rows that fit, and cuts inside a stage only when the stage alone
    is wider than the target and the target is at least 1,000 px. A flow without
    stages breaks between layers.

    Parameters
    ----------
    target
        Width that the layout, with its lane zones, should not exceed.
    stages
        First and last layer of every stage band, in order. Pass nothing when the
        flow has no bands.
    together
        First and last layer of every group that a break must not cut.
    lead, tail, side
        Space above and below the content of a row, and the extent of bands and
        frames beyond the nodes. See :func:`wrap_rows`.
    relayout
        Optional. Lay the flow out again with the given edges detached. An edge
        between rows then takes no lane inside the rows it leaves and enters.
    split_from
        Smallest target for which a stage may be cut between layers. Pass 0 to
        allow it at any width.
    cut_cost
        Optional price of a break before a layer. See :func:`choose_breaks`.
    """
    if layout.direction != "LR" or mode == "none":
        return layout
    zone = side + 14.0
    best = layout
    cache: dict[frozenset[tuple[str, str]], LayeredLayout] = {}
    for _ in range(4):
        breaks = choose_breaks(
            layout,
            mode=mode,
            target=target,
            stages=stages,
            together=together,
            split=target >= split_from,
            zone=zone,
            cost=cut_cost,
        )
        if not breaks:
            return best
        base = layout
        if relayout is not None:
            cut = crossing_edges(layout, breaks)
            if cut not in cache:
                cache[cut] = relayout(cut)
            base = cache[cut]
        wrapped = wrap_rows(base, breaks, lead=lead, tail=tail, side=side)
        best = wrapped
        if wrapped.width <= target + 0.5:
            return wrapped
        inner = max(r.right - r.left for r in wrapped.rows)
        actual = (wrapped.width - inner) / 2
        if actual <= zone + 0.5:
            break
        zone = actual
    return best if best.width < layout.width else layout


def cap_candidates(widest: int) -> list[int]:
    """Row sizes to try, from ``widest`` down to 1. Large values are thinned out."""
    caps = set(range(min(widest, 8), 0, -1)) | {widest}
    size = widest
    while size > 8:
        size //= 2
        caps.add(size)
    return sorted((c for c in caps if c >= 1), reverse=True)


def pack_rows(ids: Sequence[str], cluster: dict[str, str | None], cap: int) -> list[list[str]]:
    """Split the nodes of one layer into rows of at most ``cap`` nodes.

    ``ids`` must list the nodes of one group next to each other. A group of
    alternatives never shares a row with other nodes when the layer is split, so
    its members stay together in one frame, in one row or in rows below each other.
    """
    if len(ids) <= cap:
        return [list(ids)] if ids else []
    rows: list[list[str]] = []
    current: list[str] = []
    k = 0
    while k < len(ids):
        c = cluster[ids[k]]
        if c is None:
            current.append(ids[k])
            k += 1
            if len(current) == cap:
                rows.append(current)
                current = []
            continue
        if current:
            rows.append(current)
            current = []
        unit = [i for i in ids[k:] if cluster[i] == c]
        k += len(unit)
        rows.extend(unit[j : j + cap] for j in range(0, len(unit), cap))
    if current:
        rows.append(current)
    return rows


# ------------------------------------------------------------ grids and bundles

#: An edge set this large between one node and a grid is drawn as one trunk.
BUNDLE_MIN = 6
#: Distance between a trunk and the nodes beside it.
TRUNK_GAP = 14.0
#: Distance between a branch line and the row of nodes it serves.
RAIL_GAP = 9.0


def grid_ranks(
    order: Sequence[str],
    rank: dict[str, int],
    succs: dict[str, list[str]],
    cluster: dict[str, str | None],
    cap: int,
    tight: set[int] | None = None,
) -> dict[str, int]:
    """Split every layer with more than ``cap`` nodes into rows of at most ``cap``.

    Siblings of one layer then form a grid: they sit side by side, so they read
    as parallel work. When the next layers continue each sibling one to one
    (every node has one successor there and that one has no other input from
    the layer), the chains stay together: a band holds a row of siblings, then
    the row of their successors under them, and so on. Layers that fit keep one
    row. ``order`` lists the node ids in model order. When ``tight`` is given,
    it receives the rows that continue a chain: only straight edges from the row
    above reach them, so the gap above them may be small.
    """
    pos = {i: k for k, i in enumerate(order)}
    depth = max(rank.values(), default=-1) + 1
    layers: list[list[str]] = [[] for _ in range(depth)]
    for i in order:
        layers[rank[i]].append(i)
    preds: dict[str, list[str]] = {i: [] for i in order}
    for s in order:
        for t in succs.get(s, ()):
            preds[t].append(s)
    out: dict[str, int] = {}
    shift = 0
    r = 0
    while r < depth:
        ids = _cluster_order(layers[r], cluster, pos)
        if len(ids) <= cap:
            for i in ids:
                out[i] = r + shift
            r += 1
            continue
        chains = {i: [i] for i in ids}
        c = 1
        while r + c < depth and _one_to_one(chains, layers[r + c], rank, succs, preds, r + c):
            for chain in chains.values():
                chain.append(next(w for w in succs[chain[-1]] if rank[w] == r + c))
            c += 1
        bands = pack_rows(ids, cluster, cap)
        for j, band in enumerate(bands):
            for head in band:
                for k, node in enumerate(chains[head]):
                    out[node] = r + shift + j * c + k
            if tight is not None:
                tight.update(r + shift + j * c + k for k in range(1, c))
        shift += len(bands) * c - c
        r += c
    return out


def _cluster_order(
    ids: list[str], cluster: dict[str, str | None], pos: dict[str, int]
) -> list[str]:
    """The nodes of a layer with the members of one group next to each other."""
    first: dict[str, int] = {}
    for k, i in enumerate(ids):
        c = cluster.get(i)
        if c is not None:
            first.setdefault(c, k)
    return sorted(ids, key=lambda i: (first.get(cluster.get(i) or "", pos[i]), pos[i]))


def _one_to_one(
    chains: dict[str, list[str]],
    nxt: list[str],
    rank: dict[str, int],
    succs: dict[str, list[str]],
    preds: dict[str, list[str]],
    layer: int,
) -> bool:
    """True when every chain continues into its own node of the next layer, and nothing else."""
    if len(nxt) != len(chains):
        return False
    seen: set[str] = set()
    for chain in chains.values():
        tail = chain[-1]
        ahead = [w for w in succs.get(tail, ()) if rank[w] == layer]
        if len(ahead) != 1 or ahead[0] in seen:
            return False
        if [p for p in preds[ahead[0]] if rank[p] == layer - 1] != [tail]:
            return False
        seen.add(ahead[0])
    return seen == set(nxt)


@dataclass(frozen=True)
class Bundle:
    """Many edges between one node (the hub) and nodes in several rows of a grid.

    ``outgoing`` is true when the hub feeds the others, false when they feed it.
    """

    hub: str
    outgoing: bool
    edges: tuple[tuple[str, str], ...]


def find_bundles(edges: Sequence[tuple[str, str]], rank: dict[str, int]) -> list[Bundle]:
    """Edge sets of one node with at least ``BUNDLE_MIN`` nodes over two rows or more."""
    out: list[Bundle] = []
    taken: set[tuple[str, str]] = set()
    for outgoing in (True, False):
        by_hub: dict[str, list[tuple[str, str]]] = {}
        for e in edges:
            if e not in taken:
                by_hub.setdefault(e[0] if outgoing else e[1], []).append(e)
        for hub, group in by_hub.items():
            others = [e[1] if outgoing else e[0] for e in group]
            if len(group) >= BUNDLE_MIN and len({rank[o] for o in others}) >= 2:
                out.append(Bundle(hub, outgoing, tuple(group)))
                taken.update(group)
    return out


@dataclass(frozen=True)
class BundleRoute:
    """The drawing of a bundle, top to bottom.

    Attributes
    ----------
    trunk
        One orthogonal line between the hub and the side of the grid, then
        along the grid. It ends at the hub with the arrow when the hub is fed.
    rails
        One short branch line per row of the grid, from the trunk to the
        farthest port of that row.
    drops
        Per edge, the short run between its rail and the port of its node.
    count
        Where to print the number of edges, as a text anchor and baseline.
    """

    bundle: Bundle
    trunk: tuple[Point, ...]
    rails: tuple[tuple[Point, Point], ...]
    drops: tuple[tuple[tuple[str, str], tuple[Point, Point]], ...]
    count: Point


def route_bundles(
    layout: LayeredLayout, bundles: Sequence[Bundle]
) -> tuple[LayeredLayout, list[BundleRoute]]:
    """Route bundles of a top to bottom layout. Their edges must be detached.

    A bundle out of a hub has its trunk left of all nodes, a bundle into a hub
    right of them. The layout moves right when a trunk needs the room, and grows
    wider for a trunk on the right. Return the layout and the routes.
    """
    if layout.direction != "TB" or not bundles:
        return layout, []
    lo_x = min(b.x for b in layout.boxes.values())
    hi_x = max(b.x2 for b in layout.boxes.values())
    left = [b for b in bundles if b.outgoing]
    right = [b for b in bundles if not b.outgoing]
    shift = max(0.0, TRUNK_GAP + LANE * (len(left) - 1) + 2.0 - lo_x) if left else 0.0
    moved = _shift(layout, shift)
    routes: list[BundleRoute] = []
    for k, b in enumerate(left):
        routes.append(_bundle_route(moved, b, lo_x + shift - TRUNK_GAP - LANE * k))
    for k, b in enumerate(right):
        routes.append(_bundle_route(moved, b, hi_x + shift + TRUNK_GAP + LANE * k))
    reach = hi_x + shift + TRUNK_GAP + LANE * (len(right) - 1) + 2.0 if right else 0.0
    return replace(moved, width=max(moved.width, reach)), routes


def moved_bundle(route: BundleRoute, dx: float, dy: float) -> BundleRoute:
    """A bundle route moved by an offset, for drawing."""

    def m(p: Point) -> Point:
        return (p[0] + dx, p[1] + dy)

    return BundleRoute(
        route.bundle,
        tuple(m(p) for p in route.trunk),
        tuple((m(a), m(b)) for a, b in route.rails),
        tuple((e, (m(a), m(b))) for e, (a, b) in route.drops),
        m(route.count),
    )


def _shift(layout: LayeredLayout, dx: float) -> LayeredLayout:
    if not dx:
        return layout
    boxes = {i: b.moved(dx, 0.0) for i, b in layout.boxes.items()}
    routes = {k: tuple((x + dx, y) for x, y in pts) for k, pts in layout.routes.items()}
    return replace(layout, boxes=boxes, routes=routes, width=layout.width + dx)


def _bundle_route(layout: LayeredLayout, b: Bundle, x: float) -> BundleRoute:
    hub = layout.boxes[b.hub]
    others = sorted({layout.ranks[e[1] if b.outgoing else e[0]] for e in b.edges})
    rails: list[tuple[Point, Point]] = []
    drops: list[tuple[tuple[str, str], tuple[Point, Point]]] = []
    rail_y: dict[int, float] = {}
    for r in others:
        if b.outgoing:  # in the gap above the row
            rail_y[r] = layout.bend(r - 1)[1] - RAIL_GAP if r > 0 else layout.starts[r] - RAIL_GAP
        else:  # in the gap below the row
            rail_y[r] = layout.bend(r)[0] + RAIL_GAP
    for e in b.edges:
        other = e[1] if b.outgoing else e[0]
        route = layout.routes[e]
        port = route[-1] if b.outgoing else route[0]
        y = rail_y[layout.ranks[other]]
        drops.append((e, ((port[0], y), port) if b.outgoing else (port, (port[0], y))))
    for r in others:
        xs = [d[1][0][0] for d in drops if layout.ranks[d[0][1] if b.outgoing else d[0][0]] == r]
        far = max(xs) if b.outgoing else min(xs)
        rails.append(((x, rail_y[r]), (far, rail_y[r])))
    lo, hi = layout.bend(layout.ranks[b.hub] if b.outgoing else layout.ranks[b.hub] - 1)
    if b.outgoing:
        run = lo + 0.4 * (hi - lo)
        trunk = ((hub.cx, hub.y2), (hub.cx, run), (x, run), (x, rail_y[others[-1]]))
        count = (x + 8.0, run - 5.0)
    else:
        run = hi - 0.4 * (hi - lo)
        trunk = ((x, rail_y[others[0]]), (x, run), (hub.cx, run), (hub.cx, hub.y))
        count = (x - 8.0, run - 5.0)
    return BundleRoute(b, trunk, tuple(rails), tuple(drops), count)
