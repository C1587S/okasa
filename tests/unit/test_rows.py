"""Tests of the row wrapping of long flows. All data is synthetic or from the examples."""

from __future__ import annotations

import itertools
import math
from pathlib import Path

import pytest

import okasa as dt
from okasa.backends.svg import to_svg
from okasa.scene.labels import sample_path
from okasa.scene.layered import LayerNode, layered_layout, route_path
from okasa.scene.primitives import Group, Scene
from okasa.scene.primitives import Path as PathItem
from okasa.scene.rows import (
    break_cost,
    check_direction,
    check_wrap_options,
    choose_breaks,
    crossing_edges,
    wrap_flow,
    wrap_rows,
)
from okasa.testing import check_scene

# v0.2 layout tests read the frozen v0.2 copies of the examples that moved to 0.3
# (tests/unit/v02_copies.py). tests/integration covers the 0.3 examples.
from tests.unit.v02_copies import example_spec

ROOT = Path(__file__).resolve().parents[2]
EXAMPLES = ["aggregation", "method_stages", "surge_array", "wide"]
LAYOUTS = ["graph", "editorial", "blocks"]
MARGIN = 84.0


def _load(name: str) -> dt.Flow:
    if name == "wide":
        return _wide()
    doc = dt.load(example_spec(name))
    assert isinstance(doc, dt.Flow)
    return doc


def _wide() -> dt.Flow:
    """A long synthetic chain with four stages and a weights input that names a port."""
    flow = dt.Flow("A long chain of steps (synthetic)", id="wide")
    weights = flow.data("weights", dims=["r"], id="weights", label="weights")
    prev = flow.data("input", dims=["r", "t"], id="d00", label="input values")
    stages: list[list[object]] = [[weights, prev] for _ in range(1)]
    for i in range(1, 17):
        op = flow.op(f"step {i}", [prev], id=f"o{i:02d}", symbol="Σ")
        if i % 4 == 1:
            flow.connect(weights, op, port="weights")
        prev = flow.data(f"result {i}", inputs=[op], id=f"d{i:02d}")
        if i % 4 == 1 and i > 1:
            stages.append([])
        stages[-1] += [op, prev]
    for k, members in enumerate(stages):
        flow.group("stage", members, id=f"s{k}", label=f"Stage {k + 1}", tag=chr(97 + k))
    return flow


def _chain(n: int = 8, skip: bool = True) -> tuple[list[LayerNode], list[tuple[str, str]]]:
    nodes = [LayerNode(f"n{i}", 80, 40) for i in range(n)]
    edges = [(f"n{i}", f"n{i + 1}") for i in range(n - 1)]
    if skip:
        edges += [("n0", f"n{n - 1}"), ("n1", f"n{n - 2}")]
    return nodes, edges


@pytest.mark.parametrize("layout", LAYOUTS)
@pytest.mark.parametrize("name", EXAMPLES)
def test_long_flows_wrap_at_natural_width(layout: str, name: str) -> None:
    flow = _load(name)
    scene = flow.scene(layout=layout)
    check_scene(scene, max_width=1400 + MARGIN)
    assert scene.width <= 1400 + 1
    model = flow.model()
    boxes = scene.node_boxes()
    assert set(boxes) == {n.id for n in model.nodes}
    assert to_svg(scene) == to_svg(flow.scene(layout=layout))


@pytest.mark.parametrize("layout", LAYOUTS)
def test_wrap_none_keeps_one_row(layout: str) -> None:
    flow = _wide()
    wide = flow.scene(layout=layout, wrap="none")
    assert wide.width > 2500
    assert flow.scene(layout=layout).width < wide.width


@pytest.mark.parametrize("layout", ["graph", "editorial"])
def test_stages_option_puts_each_stage_in_its_own_row(layout: str) -> None:
    flow = _load("aggregation")
    scene = flow.scene(layout=layout, wrap="stages")
    model = flow.model()
    boxes = scene.node_boxes()
    tops = []
    for g in model.groups:
        if g.kind == "stage":
            tops.append(min(boxes[m].y for m in g.members if m in boxes))
    assert tops == sorted(tops)
    assert len({round(t) for t in tops}) == len(tops)


def test_wrap_width_sets_the_target() -> None:
    flow = _load("aggregation")
    assert flow.scene(layout="graph", wrap_width=1100).width <= 1100 + 1


def test_bad_wrap_options_are_rejected() -> None:
    flow = _load("quickstart")
    with pytest.raises(ValueError, match="wrap must be"):
        flow.scene(layout="graph", wrap="rows")
    with pytest.raises(ValueError, match="wrap_width"):
        flow.scene(layout="graph", wrap_width=10)
    with pytest.raises(ValueError, match="wrap_width"):
        check_wrap_options("auto", "wide")


def test_narrow_width_steps_down_into_rows() -> None:
    for layout in LAYOUTS:
        scene = _wide().scene(layout=layout, width=700)
        check_scene(scene, max_width=700)
        assert scene.meta["direction"] == "LR"


def test_choose_breaks_fall_between_stages() -> None:
    nodes, edges = _chain(10, skip=False)
    layout = layered_layout(nodes, edges)
    stages = [(0, 2), (3, 5), (6, 9)]
    assert choose_breaks(layout, mode="stages", target=1e9, stages=stages) == (3, 6)
    assert choose_breaks(layout, mode="none", target=100, stages=stages) == ()
    assert choose_breaks(layout, mode="auto", target=1e9, stages=stages) == ()
    breaks = choose_breaks(layout, mode="auto", target=layout.width / 2, stages=stages)
    assert set(breaks) <= {3, 6}
    flat = choose_breaks(layout, mode="auto", target=layout.width / 2)
    assert flat and all(0 < b < 10 for b in flat)


def test_breaks_do_not_cut_a_group() -> None:
    nodes, edges = _chain(10, skip=False)
    layout = layered_layout(nodes, edges)
    breaks = choose_breaks(layout, mode="auto", target=layout.width / 2, together=[(3, 6)])
    assert not {4, 5, 6} & set(breaks)


def test_rows_stack_and_connectors_avoid_nodes() -> None:
    nodes, edges = _chain(9)
    layout = layered_layout(nodes, edges)
    wrapped = wrap_rows(layout, (3, 6), lead=30, tail=18)
    assert len(wrapped.rows) == 3
    assert wrapped.width < layout.width
    for a, b in zip(wrapped.rows, wrapped.rows[1:], strict=False):
        assert b.top > a.bottom
    for key, pts in wrapped.routes.items():
        others = [b for i, b in wrapped.boxes.items() if i not in key]
        for (x1, y1), (x2, y2) in itertools.pairwise(pts):
            if abs(x1 - x2) < 1e-6 or abs(y1 - y2) < 1e-6:  # straight runs of a connector
                lo_x, hi_x = sorted((x1, x2))
                lo_y, hi_y = sorted((y1, y2))
                for b in others:
                    assert not (lo_x < b.x2 and b.x < hi_x and lo_y < b.y2 and b.y < hi_y), key
    # every edge across a break has a vertical run
    crossing = [
        k for k, p in wrapped.routes.items() if any(a[0] == b[0] for a, b in itertools.pairwise(p))
    ]
    assert ("n2", "n3") in crossing and ("n0", "n8") in crossing


def test_connector_path_has_rounded_corners() -> None:
    d = route_path([(0, 0), (50, 0), (50, 40), (10, 40), (10, 80), (60, 80)], "LR")
    assert d.count("Q") == 4
    assert "C" not in d


def test_wrap_flow_leaves_a_short_layout_alone() -> None:
    nodes, edges = _chain(4, skip=False)
    layout = layered_layout(nodes, edges)
    assert wrap_flow(layout, mode="auto", target=layout.width + 10, lead=20) is layout


def test_every_row_has_its_stage_heading() -> None:
    scene = _wide().scene(layout="graph")
    headings = _headings(scene)
    assert sum("continued" in h for h in headings) >= 1
    assert any(h.startswith("a") or "Preprocess" in h for h in headings)


def _headings(scene: Scene) -> list[str]:
    out = []
    for item, _, _ in scene.walk():
        if isinstance(item, Group) and item.role == "group" and item.data.get("kind") == "stage":
            out.append(item.title or "")
    return list(out) + [t.plain for t, _ in scene.texts() if "continued" in t.plain]


def _straight_segments(
    pts: tuple[tuple[float, float], ...],
) -> list[tuple[float, float, float, float]]:
    out = []
    for (x1, y1), (x2, y2) in itertools.pairwise(pts):
        if abs(x1 - x2) < 1e-6 or abs(y1 - y2) < 1e-6:
            out.append((min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2)))
    return out


@pytest.mark.parametrize("detach", [False, True])
def test_edges_between_rows_stay_in_gaps_gutters_and_margins(detach: bool) -> None:
    nodes, edges = _chain(12)
    edges += [("n2", "n11"), ("n3", "n9"), ("n0", "n7"), ("n4", "n7")]
    layout = layered_layout(nodes, edges)
    if detach:  # edges between rows take no lane inside a row
        cut = crossing_edges(layout, (3, 6, 9))
        layout = layered_layout(nodes, edges, detached=cut)
    wrapped = wrap_rows(layout, (3, 6, 9), lead=30, tail=18)
    rows = wrapped.rows
    assert len(rows) == 4
    verticals: list[tuple[float, float, float]] = []
    horizontals: list[tuple[float, float, float]] = []
    for key, pts in wrapped.routes.items():
        r_src = next(k for k, r in enumerate(rows) if r.first <= wrapped.ranks[key[0]] <= r.last)
        r_dst = next(k for k, r in enumerate(rows) if r.first <= wrapped.ranks[key[1]] <= r.last)
        if r_src == r_dst:
            continue
        # a connector is orthogonal and never runs through a node or a skipped row
        assert all(a[0] == b[0] or a[1] == b[1] for a, b in itertools.pairwise(pts)), key
        for x1, y1, x2, y2 in _straight_segments(pts):
            for k in range(r_src + 1, r_dst):
                row = rows[k]
                inside_x = x1 < row.right and row.left < x2
                inside_y = y1 < row.bottom and row.top < y2
                assert not (inside_x and inside_y), (key, k)
            for i, b in wrapped.boxes.items():
                if i not in key:
                    assert not (x1 < b.x2 and b.x < x2 and y1 < b.y2 and b.y < y2), (key, i)
            if x1 == x2 and y2 - y1 > 1:
                verticals.append((x1, y1, y2))
            elif y1 == y2 and x2 - x1 > 1:
                horizontals.append((y1, x1, x2))
        assert key in wrapped.entries
    # vertical lanes are apart where they share a range: 16 px in a margin, 8 px in a gap
    for i, (xa, ya1, ya2) in enumerate(verticals):
        for xb, yb1, yb2 in verticals[i + 1 :]:
            if ya1 < yb2 and yb1 < ya2 and xa != xb:
                assert abs(xa - xb) >= 7.9
    for i, (ya, xa1, xa2) in enumerate(horizontals):
        for yb, xb1, xb2 in horizontals[i + 1 :]:
            if xa1 < xb2 and xb1 < xa2 and ya != yb:
                is_gutter = all(
                    not (rows[k].top - 1 < ya < rows[k].bottom + 1) for k in range(len(rows))
                )
                if is_gutter:
                    assert abs(ya - yb) >= 15.9


def test_edges_between_rows_keep_port_names_and_drop_source_names() -> None:
    scene = _wide().scene(layout="graph")
    labels = [i for i, _, _ in scene.walk() if isinstance(i, Group) and i.role == "port"]
    assert labels
    assert not any(isinstance(i, Group) and i.role == "entry-label" for i, _, _ in scene.walk())


@pytest.mark.parametrize("layout", LAYOUTS)
def test_stages_option_also_splits_a_stage_that_is_too_wide(layout: str) -> None:
    scene = _wide().scene(layout=layout, wrap="stages")
    assert scene.width <= 1400 + 1


@pytest.mark.parametrize("layout", LAYOUTS)
@pytest.mark.parametrize("name", EXAMPLES)
def test_edges_between_rows_are_orthogonal_and_miss_every_node(layout: str, name: str) -> None:
    flow = _load(name)
    scene = flow.scene(layout=layout)
    boxes = scene.node_boxes()
    rows: list[tuple[float, float]] = []
    for g, dx, dy in scene.walk():
        if not (isinstance(g, Group) and g.role == "edge"):
            continue
        for child in g.children:
            if not isinstance(child, PathItem) or "Q" not in child.d:
                continue  # a connector has rounded corners
            pts = [(x + dx, y + dy) for x, y in sample_path(child.d)]
            # straight runs only: every piece moves along one axis, corners are short arcs
            long = [(a, b) for a, b in itertools.pairwise(pts) if math.dist(a, b) > 9.0]
            assert all(abs(a[0] - b[0]) < 0.6 or abs(a[1] - b[1]) < 0.6 for a, b in long), g.data
            ends = {g.data.get("source"), g.data.get("target")}
            for node, box in boxes.items():
                if node in ends:
                    continue
                inner = box.grown(-2.0)
                hit = [p for p in pts if inner.x < p[0] < inner.x2 and inner.y < p[1] < inner.y2]
                assert not hit, (g.data, node)
            rows.append((pts[0][1], pts[-1][1]))
    if name != "aggregation" or layout != "graph":
        assert rows, "the example wraps, so some edges run between rows"


def test_check_direction() -> None:
    assert [check_direction(v) for v in ("lr", "LR", "auto", "tb", "TB")] == [
        "lr",
        "lr",
        "lr",
        "tb",
        "tb",
    ]
    with pytest.raises(ValueError, match="direction must be 'lr' or 'tb', not 'x'"):
        check_direction("x")


def test_choose_breaks_prefers_the_cheaper_cut_with_the_same_rows() -> None:
    nodes, edges = _chain(10, skip=False)
    layout = layered_layout(nodes, edges)
    target = layout.width * 0.7
    plain = choose_breaks(layout, mode="auto", target=target)
    assert len(plain) == 1
    # a heavy edge at the plain break: with a price the break moves, the rows stay
    at = plain[0]
    cost = break_cost(layout.ranks, [(nodes[at - 1].id, nodes[at].id, 9.0)])
    priced = choose_breaks(layout, mode="auto", target=target, cost=cost)
    assert len(priced) == len(plain)
    assert priced[0] != at and cost(priced[0]) == 0.0


def test_split_from_allows_a_cut_inside_a_stage_at_any_width() -> None:
    nodes, edges = _chain(10, skip=False)
    layout = layered_layout(nodes, edges)
    target = layout.width / 2 + 40
    stages = [(0, 9)]
    default = wrap_flow(layout, mode="auto", target=target, stages=stages, lead=20)
    split = wrap_flow(layout, mode="auto", target=target, stages=stages, lead=20, split_from=0.0)
    assert not default.rows and len(split.rows) == 2


@pytest.mark.parametrize("layout", LAYOUTS)
def test_towns_at_700_shrinks_cards_before_adding_rows(layout: str) -> None:
    flow = dt.load(ROOT / "docs" / "tutorial" / "towns.yaml")
    assert isinstance(flow, dt.Flow)
    scene = flow.scene(layout=layout, width=700)
    check_scene(scene, max_width=700)
    assert scene.meta["direction"] == "LR"
    assert scene.height < 1300
    assert not any(isinstance(i, Group) and i.role == "entry-label" for i, _, _ in scene.walk())


def _crossings(routes: dict[tuple[str, str], tuple[tuple[float, float], ...]]) -> int:
    segs = {k: [(p, q) for p, q in itertools.pairwise(pts) if p != q] for k, pts in routes.items()}

    def meet(a: tuple[tuple[float, float], ...], b: tuple[tuple[float, float], ...]) -> bool:
        a_h = abs(a[0][1] - a[1][1]) < 1e-6
        b_h = abs(b[0][1] - b[1][1]) < 1e-6
        if a_h == b_h:
            return False
        h, v = (a, b) if a_h else (b, a)
        eps = 1e-6
        x, y = v[0][0], h[0][1]
        return (
            min(h[0][0], h[1][0]) + eps < x < max(h[0][0], h[1][0]) - eps
            and min(v[0][1], v[1][1]) + eps < y < max(v[0][1], v[1][1]) - eps
        )

    keys = sorted(segs)
    return sum(
        meet(p, q)
        for i, a in enumerate(keys)
        for b in keys[i + 1 :]
        for p in segs[a]
        for q in segs[b]
    )


@pytest.mark.parametrize("cut", [(3,), (2,), (2, 3)])
def test_cut_wires_into_one_target_do_not_cross(cut: tuple[int, ...]) -> None:
    nodes = [LayerNode(n, 80, 40) for n in "abcdt"]
    edges = [("a", "b"), ("b", "c"), ("c", "d"), ("d", "t"), ("a", "t"), ("b", "t"), ("c", "t")]
    layout = layered_layout(nodes, edges, orthogonal=True)
    wrapped = wrap_rows(layout, cut, lead=20, tail=18)
    cut_keys = crossing_edges(layout, cut)
    into = {k: r for k, r in wrapped.routes.items() if k[1] == "t" and k in cut_keys}
    assert len(into) >= 2
    assert _crossings(into) == 0
