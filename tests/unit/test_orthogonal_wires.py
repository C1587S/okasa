"""Tests of the orthogonal wires of the flow layouts. All data is synthetic."""

from __future__ import annotations

import itertools
import warnings
from pathlib import Path

import pytest

import okasa as dt
from okasa.scene.labels import sample_path
from okasa.scene.layered import LayerNode, layered_layout
from okasa.scene.primitives import Group, Scene
from okasa.scene.primitives import Path as PathItem
from okasa.scene.wires import WIRE_LANE

ROOT = Path(__file__).resolve().parents[2]
TOWNS = ROOT / "docs" / "tutorial" / "towns.yaml"
LAYOUTS = ["graph", "editorial", "compute", "blocks"]
SPINE = ["temperature", "weigh", "weighted", "sum_z", "total_z", "divide", "regional"]
INPUTS = ["temperature", "population", "membership"]


def _scene(layout: str, **options: object) -> tuple[Scene, dt.Flow]:
    flow = dt.load(TOWNS)
    assert isinstance(flow, dt.Flow)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return flow.scene(layout=layout, **options), flow


def _edge_paths(scene: Scene) -> list[tuple[dict[str, str], str, float, float]]:
    out = []
    for g, dx, dy in scene.walk():
        if isinstance(g, Group) and g.role == "edge":
            for child in g.children:
                if isinstance(child, PathItem):
                    out.append((g.data, child.d, dx + g.dx, dy + g.dy))
    return out


@pytest.mark.parametrize("layout", LAYOUTS)
@pytest.mark.parametrize("direction", ["TB", "LR"])
def test_no_wire_has_a_cubic_command(layout: str, direction: str) -> None:
    scene, _ = _scene(layout, direction=direction)
    paths = _edge_paths(scene)
    assert paths
    for data, d, _, _ in paths:
        assert "C" not in d, data


@pytest.mark.parametrize("layout", LAYOUTS)
def test_every_wire_is_horizontal_or_vertical(layout: str) -> None:
    scene, _ = _scene(layout, direction="TB")
    for data, d, dx, dy in _edge_paths(scene):
        pts = [(x + dx, y + dy) for x, y in sample_path(d, 4)]
        straight = 0
        for (x1, y1), (x2, y2) in itertools.pairwise(pts):
            if abs(x1 - x2) > 1e-6 and abs(y1 - y2) > 1e-6:
                straight += 1  # a rounded corner is cut into short diagonal pieces
        assert straight <= 4 * d.count("Q"), data


@pytest.mark.parametrize("layout", ["graph", "editorial", "compute"])
def test_inputs_share_one_row(layout: str) -> None:
    scene, _ = _scene(layout, direction="TB", width=700)
    boxes = scene.node_boxes()
    centres = [boxes[i].cy for i in INPUTS]
    assert max(centres) - min(centres) < 10.0, centres


@pytest.mark.parametrize("layout", ["graph", "editorial"])
def test_the_spine_is_one_straight_column(layout: str) -> None:
    scene, _ = _scene(layout, direction="TB", width=700)
    spine = set(itertools.pairwise(SPINE))
    xs = set()
    count = 0
    for data, d, dx, _dy in _edge_paths(scene):
        if (data["source"], data["target"]) in spine:
            count += 1
            assert "Q" not in d, data  # no bend: one straight run
            xs.add(round(float(d.split()[0][1:].split(",")[0]) + dx, 1))
    assert count == len(spine) and len(xs) == 1, xs


@pytest.mark.parametrize("layout", LAYOUTS)
def test_no_wire_runs_through_the_inside_of_a_box(layout: str) -> None:
    scene, flow = _scene(layout, direction="TB", width=700)
    ops = {n.id for n in flow.model().nodes if n.is_op}
    boxes = scene.node_boxes()
    # operations: the wire may sit beside the glyph, inside the room of its label
    solid = {i: b for i, b in boxes.items() if i not in ops or layout == "compute"}
    for data, d, dx, dy in _edge_paths(scene):
        for x, y in sample_path(d, 4):
            for name, box in solid.items():
                inner = box.grown(-1.5)
                if name in (data["source"], data["target"]):
                    continue
                assert not (inner.x < x + dx < inner.x2 and inner.y < y + dy < inner.y2), (
                    data,
                    name,
                )


@pytest.mark.parametrize("layout", LAYOUTS)
def test_towns_figure_has_one_crossing_and_it_is_far_from_a_head(layout: str) -> None:
    scene, _ = _scene(layout, direction="TB", width=700)
    segs = []
    tips = []
    for data, d, dx, dy in _edge_paths(scene):
        pts = [(x + dx, y + dy) for x, y in sample_path(d, 4)]
        tips.append(pts[-1])
        for a, b in itertools.pairwise(pts):
            segs.append((data["source"], data["target"], a, b))
    cross = []
    for i, (s1, t1, a, b) in enumerate(segs):
        for s2, t2, c, e in segs[i + 1 :]:
            if s1 == s2 or t1 == t2:  # wires that share an end may touch
                continue
            for (p, q), (r, s) in (((a, b), (c, e)), ((c, e), (a, b))):
                flat = abs(p[1] - q[1]) < 1e-6 and abs(p[0] - q[0]) > 1e-6
                upright = abs(r[0] - s[0]) < 1e-6 and abs(r[1] - s[1]) > 1e-6
                if flat and upright:
                    x, y = r[0], p[1]
                    inside_x = min(p[0], q[0]) + 0.5 < x < max(p[0], q[0]) - 0.5
                    inside_y = min(r[1], s[1]) + 0.5 < y < max(r[1], s[1]) - 0.5
                    if inside_x and inside_y:
                        cross.append((x, y))
    cross = sorted({(round(x), round(y)) for x, y in cross})
    assert len(cross) == 1, cross
    for tip in tips:
        assert ((cross[0][0] - tip[0]) ** 2 + (cross[0][1] - tip[1]) ** 2) ** 0.5 >= 24.0


def test_layered_orthogonal_routes_have_no_diagonal() -> None:
    nodes = [LayerNode(n, 60, 30) for n in "abcdefg"]
    edges = [("a", "c"), ("b", "c"), ("a", "d"), ("c", "e"), ("d", "e"), ("b", "f"), ("f", "g")]
    edges += [("a", "g")]
    for direction in ("TB", "LR"):
        layout = layered_layout(nodes, edges, direction=direction, orthogonal=True)
        for key, pts in layout.routes.items():
            for a, b in itertools.pairwise(pts):
                assert abs(a[0] - b[0]) < 1e-6 or abs(a[1] - b[1]) < 1e-6, (key, a, b)
            assert len(layout.steps[key]) == len(pts)


def test_layered_channels_sit_on_the_lane_grid_and_apart() -> None:
    nodes = [LayerNode(n, 60, 30) for n in "abcdef"]
    edges = [("a", "d"), ("a", "e"), ("b", "d"), ("c", "f"), ("b", "f")]
    layout = layered_layout(nodes, edges, direction="TB", orthogonal=True)
    ys = set()
    for pts in layout.routes.values():
        for a, b in itertools.pairwise(pts):
            if abs(a[1] - b[1]) < 1e-6 and abs(a[0] - b[0]) > 1e-6:
                ys.add(a[1])
    assert ys
    for y in ys:
        assert abs(y / WIRE_LANE - round(y / WIRE_LANE)) < 1e-6, y
    ordered = sorted(ys)
    for lo, hi in itertools.pairwise(ordered):
        assert hi - lo >= WIRE_LANE - 1e-6


def test_layered_node_with_two_out_edges_has_one_port_and_a_t() -> None:
    nodes = [LayerNode(n, 60, 30) for n in "abc"]
    layout = layered_layout(nodes, [("a", "b"), ("a", "c")], direction="TB", orthogonal=True)
    first = {pts[0] for pts in layout.routes.values()}
    assert len(first) == 1
    runs = {
        a[1]
        for pts in layout.routes.values()
        for a, b in itertools.pairwise(pts)
        if abs(a[1] - b[1]) < 1e-6 and abs(a[0] - b[0]) > 1e-6
    }
    assert len(runs) == 1  # the branches split in the one channel


def test_layered_spine_is_one_column_and_side_entry_leaves_the_top_free() -> None:
    nodes = [
        LayerNode("x", 40, 20),
        LayerNode("y", 40, 20),
        LayerNode("op", 60, 50, side=(18.0, 14.0)),
        LayerNode("z", 40, 20),
        LayerNode("out", 40, 20),
    ]
    edges = [("x", "op"), ("y", "op"), ("op", "z"), ("z", "out")]
    layout = layered_layout(nodes, edges, direction="TB", orthogonal=True)
    assert layout.spine == ("x", "op", "z", "out")
    assert len({layout.boxes[i].cx for i in layout.spine}) == 1
    side = layout.routes[("y", "op")]
    top = layout.routes[("x", "op")]
    assert side[-1][1] == layout.boxes["op"].y + 18.0  # at the glyph height, from the side
    assert top[-1] == (layout.boxes["op"].cx, layout.boxes["op"].y)


def test_layered_orthogonal_is_deterministic() -> None:
    nodes = [LayerNode(n, 60, 30) for n in "abcdefgh"]
    edges = [("a", "d"), ("b", "d"), ("a", "e"), ("c", "e"), ("d", "f"), ("e", "g"), ("f", "h")]
    edges += [("g", "h"), ("a", "h")]
    one = layered_layout(nodes, edges, direction="TB", orthogonal=True)
    two = layered_layout(nodes, edges, direction="TB", orthogonal=True)
    assert one.routes == two.routes and one.boxes == two.boxes


def test_marked_nodes_hang_from_one_line_in_a_layer() -> None:
    nodes = [
        LayerNode("a", 40, 30, mark=10.0),
        LayerNode("b", 40, 60, mark=40.0),
        LayerNode("c", 40, 20, mark=5.0),
        LayerNode("d", 40, 20),
    ]
    layout = layered_layout(nodes, [("a", "d"), ("b", "d"), ("c", "d")], direction="TB")
    feet = {i: layout.boxes[i].y + m for i, m in (("a", 10.0), ("b", 40.0), ("c", 5.0))}
    assert max(feet.values()) - min(feet.values()) < 1e-6


def test_runs_of_one_gap_that_would_read_as_one_wire_take_two_lanes() -> None:
    nodes = [LayerNode(n, 60, 30) for n in "abcdef"]
    edges = [("a", "d"), ("c", "e"), ("b", "f")]
    layout = layered_layout(nodes, edges, direction="TB", orthogonal=True)
    ys = {
        a[1]
        for pts in layout.routes.values()
        for a, b in itertools.pairwise(pts)
        if abs(a[1] - b[1]) < 1e-6 and abs(a[0] - b[0]) > 1e-6
    }
    for lo, hi in itertools.pairwise(sorted(ys)):
        assert hi - lo >= WIRE_LANE - 1e-6
