"""Tests of the layered layout helper. All graphs are synthetic."""

from __future__ import annotations

import itertools
import math
import random
import re
import time
from pathlib import Path

import pytest

import okasa as dt
from okasa.scene.labels import sample_path
from okasa.scene.layered import LayerNode, layered_layout, route_path
from okasa.scene.primitives import Group, Rect
from okasa.scene.primitives import Path as PathItem
from okasa.scene.routing import CLEARANCE

# v0.2 layout tests read the frozen v0.2 copies of the examples that moved to 0.3
# (tests/unit/v02_copies.py). tests/integration covers the 0.3 examples.
from tests.unit.v02_copies import example_spec

ROOT = Path(__file__).resolve().parents[2]
GROUP_KINDS = ("one_of", "each_of")


def _nodes(names: str, w: float = 80, h: float = 40) -> list[LayerNode]:
    return [LayerNode(n, w, h) for n in names]


def _random_dag(n: int, seed: int) -> tuple[list[LayerNode], list[tuple[str, str]]]:
    rng = random.Random(seed)
    nodes = [
        LayerNode(f"n{i}", rng.choice([60, 90, 120]), rng.choice([30, 50, 80])) for i in range(n)
    ]
    edges: set[tuple[str, str]] = set()
    for j in range(1, n):
        for _ in range(rng.choice([1, 1, 2])):
            i = rng.randrange(max(0, j - 12), j)
            edges.add((f"n{i}", f"n{j}"))
    return nodes, sorted(edges)


def _overlaps(layout: object) -> list[tuple[str, str]]:
    boxes = layout.boxes  # type: ignore[attr-defined]
    ids = list(boxes)
    return [
        (a, b)
        for i, a in enumerate(ids)
        for b in ids[i + 1 :]
        if boxes[a].overlaps(boxes[b], tolerance=0.01)
    ]


def test_empty_graph_and_single_node() -> None:
    empty = layered_layout([], [])
    assert empty.boxes == {} and empty.width == 0
    single = layered_layout([LayerNode("a", 50, 20)], [], origin=(10, 20))
    box = single.boxes["a"]
    assert (box.x, box.y, box.w, box.h) == (10, 20, 50, 20)
    assert single.width == 50 and single.height == 20


def test_edges_point_forward_and_boxes_do_not_overlap() -> None:
    nodes, edges = _random_dag(60, 3)
    for direction in ("LR", "TB"):
        layout = layered_layout(nodes, edges, direction=direction)
        assert not _overlaps(layout)
        for s, t in edges:
            a, b = layout.boxes[s], layout.boxes[t]
            if direction == "LR":
                assert a.x2 <= b.x + 1e-6
            else:
                assert a.y2 <= b.y + 1e-6
            pts = layout.routes[(s, t)]
            axis = 0 if direction == "LR" else 1
            assert all(p[axis] <= q[axis] + 1e-6 for p, q in itertools.pairwise(pts))


def test_mixed_sizes_keep_the_gaps() -> None:
    nodes = [LayerNode("a", 40, 200), LayerNode("b", 100, 20), LayerNode("c", 60, 90)]
    layout = layered_layout(nodes, [], node_gap=30)
    assert not _overlaps(layout)
    boxes = sorted(layout.boxes.values(), key=lambda b: b.y)
    for upper, lower in itertools.pairwise(boxes):
        assert lower.y - upper.y2 >= 30 - 1e-6


def test_layers_keep_the_rank_gap_after_the_widest_node() -> None:
    nodes = [LayerNode("a", 50, 20), LayerNode("b", 120, 20), LayerNode("c", 30, 20)]
    layout = layered_layout(nodes, [("a", "c"), ("b", "c")], rank_gap=50)
    widest = max(layout.boxes["a"].x2, layout.boxes["b"].x2)
    assert layout.boxes["c"].x == pytest.approx(widest + 50)


def test_deterministic_and_independent_of_edge_order() -> None:
    nodes, edges = _random_dag(40, 7)
    first = layered_layout(nodes, edges)
    again = layered_layout(nodes, edges)
    assert first == again
    shuffled = list(edges)
    random.Random(1).shuffle(shuffled)
    other = layered_layout(nodes, shuffled)
    assert other.boxes == first.boxes or not _overlaps(other)
    assert other.ranks == first.ranks


def test_fixed_ranks_are_respected() -> None:
    nodes = [LayerNode("a", 40, 20), LayerNode("b", 40, 20, rank=3), LayerNode("c", 40, 20)]
    layout = layered_layout(nodes, [("a", "c")])
    assert layout.ranks == {"a": 0, "b": 3, "c": 1}
    assert layout.boxes["b"].x > layout.boxes["c"].x2
    with pytest.raises(ValueError, match="rank"):
        layered_layout([LayerNode("a", 1, 1, rank=2), LayerNode("b", 1, 1, rank=1)], [("a", "b")])


def test_cycles_and_bad_edges_are_rejected() -> None:
    with pytest.raises(ValueError, match="cycle"):
        layered_layout(_nodes("ab"), [("a", "b"), ("b", "a")])
    with pytest.raises(ValueError, match="unknown"):
        layered_layout(_nodes("a"), [("a", "z")])
    with pytest.raises(ValueError, match="direction"):
        layered_layout(_nodes("a"), [], direction="RL")


def test_long_edge_does_not_cross_a_node_of_a_middle_layer() -> None:
    nodes = _nodes("abcdx")
    edges = [("a", "b"), ("b", "c"), ("c", "d"), ("a", "d"), ("a", "x"), ("x", "c")]
    layout = layered_layout(nodes, edges)
    pts = layout.routes[("a", "d")]
    for name in ("b", "c", "x"):
        box = layout.boxes[name]
        for p, q in itertools.pairwise(pts):
            if abs(p[1] - q[1]) < 1e-6:  # flat run
                lo, hi = sorted((p[0], q[0]))
                if hi > box.x and lo < box.x2:
                    assert not box.y - 1 < p[1] < box.y2 + 1, name


def test_a_chain_is_straight() -> None:
    layout = layered_layout(_nodes("abcd"), [("a", "b"), ("b", "c"), ("c", "d")])
    centres = {round(b.cy, 6) for b in layout.boxes.values()}
    assert len(centres) == 1
    xs = [layout.boxes[n].x for n in "abcd"]
    assert xs == sorted(xs)


def test_chain_with_a_branch_stays_straight_on_the_main_line() -> None:
    nodes = _nodes("abcdef")
    edges = [("a", "b"), ("b", "c"), ("c", "d"), ("b", "e"), ("e", "f")]
    layout = layered_layout(nodes, edges)
    assert layout.boxes["a"].cy == pytest.approx(layout.boxes["b"].cy)
    assert not _overlaps(layout)


def test_clusters_stay_adjacent() -> None:
    nodes = [
        LayerNode("src", 60, 30),
        LayerNode("m1", 60, 30, cluster="g"),
        LayerNode("x", 60, 30),
        LayerNode("m2", 60, 30, cluster="g"),
        LayerNode("y", 60, 30),
        LayerNode("m3", 60, 30, cluster="g"),
        LayerNode("sink", 60, 30),
    ]
    edges = [("src", n) for n in ("m1", "x", "m2", "y", "m3")] + [
        (n, "sink") for n in ("m1", "x", "m2", "y", "m3")
    ]
    layout = layered_layout(nodes, edges)
    middle = next(layer for layer in layout.layers if "m1" in layer)
    where = sorted(middle.index(n) for n in ("m1", "m2", "m3"))
    assert where[-1] - where[0] == 2


def test_top_to_bottom_mirrors_the_rules() -> None:
    nodes = [LayerNode("a", 100, 30), LayerNode("b", 60, 50), LayerNode("c", 80, 50)]
    edges = [("a", "b"), ("a", "c")]
    layout = layered_layout(nodes, edges, direction="TB", rank_gap=40, node_gap=20)
    a, b, c = (layout.boxes[n] for n in "abc")
    assert b.y == pytest.approx(a.y2 + 40) and c.y == pytest.approx(a.y2 + 40)
    assert b.x2 + 20 <= c.x + 1e-6 or c.x2 + 20 <= b.x + 1e-6
    start = layout.routes[("a", "b")][0]
    end = layout.routes[("a", "b")][-1]
    assert start[1] == pytest.approx(a.y2) and end[1] == pytest.approx(b.y)
    assert layout.direction == "TB"


def test_ports_spread_along_the_side_without_crossing() -> None:
    nodes = [LayerNode("a", 60, 100), LayerNode("b", 60, 30), LayerNode("c", 60, 30)]
    layout = layered_layout(nodes, [("a", "b"), ("a", "c")])
    pb, pc = layout.routes[("a", "b")][0], layout.routes[("a", "c")][0]
    assert pb[0] == pytest.approx(layout.boxes["a"].x2)
    assert pb[1] != pc[1]
    below = layout.boxes["b"].cy > layout.boxes["c"].cy
    assert (pb[1] > pc[1]) == below


def test_anchor_aligns_ports_not_centres() -> None:
    nodes = [LayerNode("a", 60, 30), LayerNode("op", 60, 120, anchor=15), LayerNode("b", 60, 30)]
    layout = layered_layout(nodes, [("a", "op"), ("op", "b")])
    a, op, b = (layout.boxes[n] for n in ("a", "op", "b"))
    assert a.cy == pytest.approx(op.y + 15) and b.cy == pytest.approx(op.y + 15)


def test_route_path_is_orthogonal_with_round_corners_and_trims() -> None:
    d = route_path([(0, 0), (50, 10), (100, 10)], "LR", trim=5)
    assert "C" not in d and d.startswith("M0.00,0.00 L")
    assert d.count("Q") == 2  # a diagonal step gets an elbow
    assert d.endswith("95.00,10.00")
    assert route_path([(0, 0)], "LR") == ""
    assert "C" not in route_path([(0, 0), (10, 50)], "TB")
    bend = route_path([(0, 0), (0, 20), (30, 20)], "TB")
    assert "Q0.00,20.00 6.00,20.00" in bend  # the corner radius is the wire radius


def test_random_dag_of_200_nodes_is_fast() -> None:
    nodes, edges = _random_dag(200, 11)
    began = time.perf_counter()
    layout = layered_layout(nodes, edges)
    elapsed = time.perf_counter() - began
    print(f"200 nodes, {len(edges)} edges: {elapsed:.2f} s")
    assert elapsed < 2.0
    assert len(layout.boxes) == 200 and not _overlaps(layout)


def test_cluster_pad_and_extra_gap() -> None:
    nodes = [
        LayerNode("a", 40, 20),
        LayerNode("m1", 40, 20, cluster="g"),
        LayerNode("x", 40, 20),
        LayerNode("b", 40, 20),
    ]
    edges = [("a", "m1"), ("a", "x"), ("m1", "b"), ("x", "b")]
    plain = layered_layout(nodes, edges, node_gap=20)
    padded = layered_layout(nodes, edges, node_gap=20, cluster_pad=(24, 10), extra_gap={2: 30})
    gap_plain = abs(plain.boxes["m1"].cy - plain.boxes["x"].cy)
    gap_padded = abs(padded.boxes["m1"].cy - padded.boxes["x"].cy)
    assert gap_padded >= gap_plain + 10 - 1e-6
    assert padded.boxes["b"].x == pytest.approx(plain.boxes["b"].x + 30)


# ------------------------------------------------------------------ straight zones


def test_edges_bend_only_between_the_straight_zones() -> None:
    nodes = [
        LayerNode("a", 40, 40),
        LayerNode("z", 90, 40),
        LayerNode("b", 40, 20),
        LayerNode("c", 80, 90),
    ]
    edges = [("a", "b"), ("z", "b"), ("b", "c")]
    layout = layered_layout(nodes, edges, keep={1: (30.0, 20.0)})
    gap = layout.starts[1] - (layout.starts[0] + layout.depths[0])
    assert gap >= 30.0 + 22.0
    pts = layout.routes[("a", "b")]
    # straight to the end of the first layer, and straight from the zone before the second
    assert pts[1] == (layout.starts[0] + layout.depths[0], pts[0][1])
    assert pts[-2] == (layout.starts[1] - 30.0, pts[-1][1])
    assert layout.steps[("a", "b")] == (0, 0, 1, 1)


def test_detached_edges_get_ports_but_no_lanes() -> None:
    nodes = _nodes("abcd")
    edges = [("a", "b"), ("b", "c"), ("c", "d"), ("a", "d")]
    plain = layered_layout(nodes, edges)
    cut = layered_layout(nodes, edges, detached=[("a", "d")])
    assert len(plain.routes[("a", "d")]) > 2
    assert len(cut.routes[("a", "d")]) == 2
    assert cut.height <= plain.height  # no lane pushes the chain aside


def test_orthogonal_route_path_top_to_bottom() -> None:
    d = route_path([(0, 0), (0, 20), (40, 20), (40, 60)], "TB")
    assert "Q" in d and "C" not in d


# ------------------------------------------------------------------ the examples


def _vertices(d: str) -> list[tuple[float, float]]:
    """Waypoints of a drawn route: ends of lines and curves, and the corner of each rounded turn.

    Points in line with their neighbours are dropped, so every inner point is a turn.
    """
    tokens = re.findall(r"[MLCQ]|-?\d+(?:\.\d+)?", d)
    out: list[tuple[float, float]] = []
    k = 0
    while k < len(tokens):
        cmd = tokens[k]
        n = {"M": 2, "L": 2, "C": 6, "Q": 4}[cmd]
        vals = [float(t) for t in tokens[k + 1 : k + 1 + n]]
        k += 1 + n
        if cmd == "Q":  # a rounded turn: the line ran to the start of the arc
            if out:
                out.pop()
            out.append((vals[0], vals[1]))
            if k >= len(tokens):
                out.append((vals[2], vals[3]))
        else:
            out.append((vals[-2], vals[-1]))
    clean: list[tuple[float, float]] = []
    for p in out:
        if clean and math.dist(clean[-1], p) < 0.5:
            continue
        if len(clean) >= 2:
            (ax, ay), (bx, by) = clean[-2], clean[-1]
            cross = (bx - ax) * (p[1] - by) - (by - ay) * (p[0] - bx)
            ahead = (bx - ax) * (p[0] - bx) + (by - ay) * (p[1] - by) > 0
            if abs(cross) < 0.5 * math.dist((ax, ay), (bx, by)) and ahead:
                clean[-1] = p  # in line and ahead: the middle point is no turn
                continue
        clean.append(p)
    return clean


def _fold_backs(pts: list[tuple[float, float]]) -> list[int]:
    """Segments after which a route reverses along one axis within 20 px."""
    found = []
    segs = list(itertools.pairwise(pts))
    for i, (a, b) in enumerate(segs):
        for axis in (0, 1):
            d1 = b[axis] - a[axis]
            if abs(d1) < 1.0:
                continue
            for j in (i + 1, i + 2):
                if j >= len(segs):
                    break
                if any(abs(q[axis] - p[axis]) >= 1.0 for p, q in segs[i + 1 : j]):
                    break  # the route moved on along this axis
                c, e = segs[j]
                d2 = e[axis] - c[axis]
                if abs(d2) >= 1.0 and d1 * d2 < 0:
                    other = 1 - axis
                    if abs((a[other] + b[other]) / 2 - (c[other] + e[other]) / 2) < 20.0:
                        found.append(i)
    return found


def _stubs(pts: list[tuple[float, float]]) -> list[int]:
    """Segments shorter than 4 px between two turns."""
    return [i for i in range(1, len(pts) - 2) if math.dist(pts[i], pts[i + 1]) < 4.0]


@pytest.mark.parametrize("layout", ["graph", "editorial", "blocks", "compute"])
@pytest.mark.parametrize("name", ["aggregation", "surge_array", "method_stages"])
@pytest.mark.parametrize("width", [None, 700])
@pytest.mark.parametrize("detail", ["full", "minimal"])
def test_routes_have_no_fold_back_no_stub_and_keep_clear_of_frames(
    layout: str, name: str, width: int | None, detail: str, request: pytest.FixtureRequest
) -> None:
    if (layout, name, width, detail) == ("compute", "method_stages", 700, "minimal"):
        reason = "compute defect: at 700 px minimal the route patches -> step touches a frame"
        request.applymarker(pytest.mark.xfail(strict=True, reason=reason))
    flow = dt.load(example_spec(name))
    assert isinstance(flow, dt.Flow)
    options = {"width": width} if width else {}
    scene = flow.scene(layout=layout, detail=detail, **options)
    nodes = scene.node_boxes()
    members = {g.id: g.members for g in flow.model().groups}
    frames = []
    for g, dx, dy in scene.walk():
        if isinstance(g, Group) and g.role == "group" and g.data.get("kind") in GROUP_KINDS:
            rect = next(c for c in g.children if isinstance(c, Rect))
            frames.append(rect.bbox().moved(dx + g.dx, dy + g.dy))
    for g, dx, dy in scene.walk():
        if not (isinstance(g, Group) and g.role == "edge"):
            continue
        ends = [g.data["source"], g.data["target"], *members.get(g.data.get("group", ""), ())]
        centres = [(nodes[i].cx, nodes[i].cy) for i in ends if i in nodes]
        for child in g.children:
            if not isinstance(child, PathItem):
                continue
            pts = _vertices(child.d)
            assert not _fold_backs(pts), (g.data, pts)
            assert not _stubs(pts), (g.data, pts)
            line = [(x + dx + g.dx, y + dy + g.dy) for x, y in sample_path(child.d)]
            for box in frames:
                if any(box.x < x < box.x2 and box.y < y < box.y2 for x, y in centres):
                    continue  # the edge attaches to this frame
                band = box.grown(CLEARANCE - 0.5)
                inside = [p for p in line if band.x < p[0] < band.x2 and band.y < p[1] < band.y2]
                assert not inside, (g.data, box, inside[:3])
