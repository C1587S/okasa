"""Tests of the edges that meet the frame of a ``one_of`` group. All data is synthetic."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

import okasa as dt
from okasa.scene.labels import sample_path
from okasa.scene.primitives import Box, Group, Line, Polygon, Scene
from okasa.scene.primitives import Path as PathItem
from okasa.scene.routing import facing_members, plan_merges
from okasa.testing import check_scene

# v0.2 layout tests read the frozen v0.2 copies of the examples that moved to 0.3
# (tests/unit/v02_copies.py). tests/integration covers the 0.3 examples.
from tests.unit.v02_copies import example_spec

ROOT = Path(__file__).resolve().parents[2]
LAYOUTS = ["graph", "editorial", "blocks", "compute"]
DIMS = ["region", "year"]


def _alternatives(*, partial: bool = False, kind: str = "one_of", n: int = 3) -> dt.Flow:
    flow = dt.Flow("Alternatives (synthetic)")
    a = flow.data("input", dims=DIMS)
    side = flow.data("side", dims=DIMS)
    ops = [flow.op(f"recipe {i}", [a], symbol="f", reduce="year") for i in range(n)]
    if partial:
        flow.connect(side, ops[0])
    out = flow.data("result", inputs=[ops[0]])
    for op in ops[1:]:
        flow.connect(op, out)
    getattr(flow, kind)("Recipes", ops)
    return flow


def _edge_groups(scene: Scene) -> list[Group]:
    return [i for i, _, _ in scene.walk() if isinstance(i, Group) and i.role == "edge"]


def test_all_members_fed_by_one_node_merge() -> None:
    merges = plan_merges(_alternatives().model())
    assert [(m.incoming, m.outside) for m in merges] == [(True, "input"), (False, "result")]
    assert all(len(m.pairs) == 3 for m in merges)


def test_partial_and_each_of_groups_keep_member_edges() -> None:
    assert plan_merges(_alternatives(kind="each_of").model()) == ()
    merges = plan_merges(_alternatives(partial=True).model())
    assert {m.outside for m in merges} == {"input", "result"}  # side feeds one member only
    flow = dt.Flow("Some members (synthetic)")
    a = flow.data("input", dims=DIMS)
    x = flow.op("x", [a], symbol="f")
    y = flow.op("y", [], symbol="g")
    flow.one_of("Pair", [x, y])
    assert plan_merges(flow.model()) == ()


def test_members_that_feed_each_other_do_not_merge() -> None:
    flow = dt.Flow("Chain in a group (synthetic)")
    a = flow.data("input", dims=DIMS)
    x = flow.op("x", [a], symbol="f")
    y = flow.op("y", [x], symbol="g")
    flow.connect(a, y)
    flow.one_of("Pair", [x, y])
    assert plan_merges(flow.model()) == ()


@pytest.mark.parametrize("layout", LAYOUTS)
@pytest.mark.parametrize("width", [None, 700])
def test_one_edge_in_and_one_edge_out(layout: str, width: int | None) -> None:
    options = {"width": width} if width else {}
    scene = _alternatives(n=2 if width else 3).scene(layout=layout, **options)
    check_scene(scene, max_width=width)
    groups = _edge_groups(scene)
    merged = [g for g in groups if "edges" in g.data]
    assert len(merged) == 2
    assert len([k for g in merged for k in g.data["edges"].split(",")]) == (4 if width else 6)
    plain = [g for g in groups if "edges" not in g.data]
    assert not any("recipe" in g.data["source"] + g.data["target"] for g in plain)


@pytest.mark.parametrize("layout", LAYOUTS)
def test_each_of_keeps_member_edges(layout: str) -> None:
    scene = _alternatives(kind="each_of").scene(layout=layout)
    assert all("edges" not in g.data for g in _edge_groups(scene))
    assert len(_edge_groups(scene)) == 6


@pytest.mark.parametrize("layout", LAYOUTS)
def test_arrow_heads_stay_off_the_tag(layout: str) -> None:
    scene = _alternatives().scene(layout=layout)
    tags = [b for t, b in scene.texts() if t.plain.startswith("one of")]
    assert tags
    heads = [
        bb
        for g in _edge_groups(scene)
        for child in g.children
        if type(child).__name__ == "Polygon" and (bb := child.bbox()) is not None
    ]
    assert heads
    for head in heads:
        for tag in tags:
            assert not head.overlaps(tag), (head, tag)


@pytest.mark.parametrize("layout", LAYOUTS)
def test_example_merges_into_its_frame(layout: str) -> None:
    flow = dt.load(example_spec("aggregation"))
    assert isinstance(flow, dt.Flow)
    drawn = _edge_groups(flow.scene(layout=layout))
    assert any("edges" in g.data for g in drawn)


# ------------------------------------------------------------------ narrow width


def _merged_groups(scene: Scene) -> list[Group]:
    return [g for g in _edge_groups(scene) if "edges" in g.data]


@pytest.mark.parametrize("layout", LAYOUTS)
@pytest.mark.parametrize("name", ["aggregation"])
@pytest.mark.parametrize("width", [None, 700])
def test_examples_merge_one_edge_per_outside_node(
    layout: str, name: str, width: int | None
) -> None:
    flow = dt.load(example_spec(name))
    assert isinstance(flow, dt.Flow)
    options = {"width": width} if width else {}
    scene = flow.scene(layout=layout, **options)
    merges = plan_merges(flow.model())
    assert merges
    merged = _merged_groups(scene)
    pairs = [(g.data["source"], g.data["target"]) for g in merged]
    assert len(pairs) == len(set(pairs)) == len(merges), "one edge per outside node and group"
    hidden = {p for m in merges for p in m.pairs}
    for g in _edge_groups(scene):
        if "edges" not in g.data:
            assert (g.data["source"], g.data["target"]) not in hidden


def _bars(scene: Scene) -> list[tuple[tuple[float, float], tuple[float, float], str]]:
    """The bar of every bracket, with the group of its merged edge."""
    out = []
    for g, dx, dy in scene.walk():
        if isinstance(g, Group) and g.role == "edge" and "group" in g.data:
            for child in g.children:
                if isinstance(child, Group) and child.role == "bracket":
                    bar = child.children[0]
                    assert isinstance(bar, Line)
                    a = (bar.x1 + dx + g.dx, bar.y1 + dy + g.dy)
                    b = (bar.x2 + dx + g.dx, bar.y2 + dy + g.dy)
                    out.append((a, b, g.data["group"]))
    return out


def _on(p: tuple[float, float], bar: tuple[tuple[float, float], tuple[float, float]]) -> bool:
    (x1, y1), (x2, y2) = bar
    if abs(x1 - x2) < 1e-6:  # a vertical bar, left to right
        return abs(p[0] - x1) <= 2.5 and min(y1, y2) - 0.5 <= p[1] <= max(y1, y2) + 0.5
    return abs(p[1] - y1) <= 2.5 and min(x1, x2) - 0.5 <= p[0] <= max(x1, x2) + 0.5


def _ends(g: Group) -> tuple[tuple[float, float], tuple[float, float]]:
    """Start of the drawn edge and tip of its arrow head."""
    path = next(c for c in g.children if isinstance(c, PathItem))
    pts = sample_path(path.d)
    head = [c for c in g.children if isinstance(c, Polygon)]
    return pts[0], (head[0].points[0] if head else pts[-1])


def _check_brackets(flow: dt.Flow, scene: Scene) -> None:
    bars = _bars(scene)
    merged = _merged_groups(scene)
    assert merged and bars
    boxes = scene.node_boxes()
    groups = {g.id: g for g in flow.model().groups}
    for a, b, group in bars:  # a bracket spans all members of its group
        members = [boxes[m] for m in groups[group].members if m in boxes]
        vertical = abs(a[0] - b[0]) < 1e-6
        lo = min(m.y if vertical else m.x for m in members)
        hi = max(m.y2 if vertical else m.x2 for m in members)
        span = sorted((a[1], b[1]) if vertical else (a[0], b[0]))
        assert span[0] <= lo + 1 and span[1] >= hi - 1, (group, span, lo, hi)
    for g in merged:  # every merged edge ends (or starts) on a bracket of its group
        start, tip = _ends(g)
        end = tip if g.data["target"] == g.data["group"] else start
        mine = [(a, b) for a, b, group in bars if group == g.data["group"]]
        assert any(_on(end, bar) for bar in mine), (g.data, end, mine)


@pytest.mark.parametrize("layout", LAYOUTS)
@pytest.mark.parametrize("name", ["aggregation"])
@pytest.mark.parametrize("width", [None, 700])
def test_merged_edges_end_on_the_bracket_of_their_frame(
    layout: str, name: str, width: int | None
) -> None:
    flow = dt.load(example_spec(name))
    assert isinstance(flow, dt.Flow)
    options = {"width": width} if width else {}
    _check_brackets(flow, flow.scene(layout=layout, **options))


@pytest.mark.parametrize("layout", LAYOUTS)
@pytest.mark.parametrize("n", [2, 3, 4])
@pytest.mark.parametrize("direction", ["LR", "TB"])
def test_bracket_reads_as_any_member(layout: str, n: int, direction: str) -> None:
    flow = _alternatives(n=n)
    scene = flow.scene(layout=layout, direction=direction)
    check_scene(scene)
    _check_brackets(flow, scene)
    # one bracket for the edge in, one for the edge out, on opposite sides of the frame
    bars = _bars(scene)
    assert len(bars) == 2
    (a1, _, _), (a2, _, _) = bars
    assert (a1[0] != a2[0]) if direction == "LR" else (a1[1] != a2[1])


# ------------------------------------------------------------------- default tag


@pytest.mark.parametrize("layout", LAYOUTS)
@pytest.mark.parametrize("detail", ["full", "minimal"])
@pytest.mark.parametrize("width", [None, 700])
def test_default_member_is_marked(layout: str, detail: str, width: int | None) -> None:
    flow = dt.load(example_spec("aggregation"))
    assert isinstance(flow, dt.Flow)
    options = {"width": width} if width else {}
    scene = flow.scene(layout=layout, detail=detail, **options)
    tags = [i for i, _, _ in scene.walk() if isinstance(i, Group) and i.role == "default-tag"]
    groups = [g for g in flow.model().groups if g.kind == "one_of"]
    assert len(tags) == len(groups) == 2
    assert all(any(getattr(c, "plain", "") == "default" for c in t.children) for t in tags)


# ------------------------------------------------------- ticks, meeting points, key

KEY = "one edge for all alternatives"


def _ticks(scene: Scene) -> list[tuple[str, list[float]]]:
    """Group and positions along the bar of the ticks of every bracket (feet left out)."""
    out = []
    for g, dx, dy in scene.walk():
        if isinstance(g, Group) and g.role == "edge" and "group" in g.data:
            for child in g.children:
                if isinstance(child, Group) and child.role == "bracket":
                    bar, *rest = child.children
                    assert isinstance(bar, Line)
                    lines = [t for t in rest if isinstance(t, Line)]
                    assert len(lines) == len(rest) >= 2
                    vertical = abs(bar.x1 - bar.x2) < 1e-6
                    ox, oy = dx + g.dx, dy + g.dy
                    along = [(t.y1 + oy) if vertical else (t.x1 + ox) for t in lines[2:]]
                    out.append((g.data["group"], sorted(along)))
    return out


def _facing(scene: Scene, flow: dt.Flow, group: str, bar: tuple[Any, Any]) -> list[Box]:
    """The members of a group that face one of its brackets, from what was drawn."""
    boxes = scene.node_boxes()
    members = [boxes[m] for m in {g.id: g for g in flow.model().groups}[group].members]
    a, b = bar
    vertical = abs(a[0] - b[0]) < 1e-6
    incoming = (
        (a[0] < min(m.x for m in members)) if vertical else (a[1] < min(m.y for m in members))
    )
    return facing_members(members, vertical, incoming)


def _check_ticks_and_meeting_points(flow: dt.Flow, scene: Scene) -> None:
    bars = _bars(scene)
    assert bars
    for (a, b, group), (same, ticks) in zip(bars, _ticks(scene), strict=True):
        assert group == same
        vertical = abs(a[0] - b[0]) < 1e-6
        front = _facing(scene, flow, group, (a, b))
        members = {g.id: g for g in flow.model().groups}[group].members
        centres = sorted((m.cy if vertical else m.cx) for m in front)
        if len(front) < len(members):
            # a grid or a stack: ticks for the front members alone would leave the
            # others out, so the bar has none
            assert ticks == [], (group, ticks)
            continue
        assert len(ticks) == len(members), (group, ticks, centres)
        for tick, centre in zip(ticks, centres, strict=True):
            assert abs(tick - centre) <= 3.0, (group, tick, centre)
    for g in _merged_groups(scene):
        start, tip = _ends(g)
        end = tip if g.data["target"] == g.data["group"] else start
        a, b, _ = next(bar for bar in bars if bar[2] == g.data["group"] and _on(end, bar[:2]))
        vertical = abs(a[0] - b[0]) < 1e-6
        along = end[1] if vertical else end[0]
        front = _facing(scene, flow, g.data["group"], (a, b))
        for m in front:
            centre = m.cy if vertical else m.cx
            assert abs(along - centre) >= 6.0, (g.data, along, centre)
            if len(front) > 1:  # never inside the column (or row) of one alternative
                lo, hi = (m.y, m.y2) if vertical else (m.x, m.x2)
                assert not lo + 4.0 < along < hi - 4.0, (g.data, along, (lo, hi))


def _key_count(scene: Scene) -> int:
    return sum(t.plain.count(KEY) for t, _ in scene.texts())


@pytest.mark.parametrize("layout", LAYOUTS)
@pytest.mark.parametrize("n", [2, 3, 4])
@pytest.mark.parametrize("direction", ["LR", "TB"])
def test_bracket_has_a_tick_per_member_and_no_edge_at_a_member(
    layout: str, n: int, direction: str
) -> None:
    flow = _alternatives(n=n)
    scene = flow.scene(layout=layout, direction=direction)
    _check_ticks_and_meeting_points(flow, scene)
    assert _key_count(scene) == 1


@pytest.mark.parametrize("layout", LAYOUTS)
@pytest.mark.parametrize("name", ["aggregation"])
@pytest.mark.parametrize("width", [None, 700])
def test_examples_have_ticks_and_one_key_entry(layout: str, name: str, width: int | None) -> None:
    flow = dt.load(example_spec(name))
    assert isinstance(flow, dt.Flow)
    options = {"width": width} if width else {}
    scene = flow.scene(layout=layout, **options)
    _check_ticks_and_meeting_points(flow, scene)
    assert _key_count(scene) == 1


@pytest.mark.parametrize("layout", LAYOUTS)
@pytest.mark.parametrize("kind", ["each_of", "one_of"])
def test_key_names_the_bracket_only_when_one_is_drawn(layout: str, kind: str) -> None:
    if kind == "each_of":
        flow = _alternatives(kind=kind)
    else:  # every member has its own input and output, so no edge merges
        flow = dt.Flow("Separate paths (synthetic)")
        ops = []
        for i in range(3):
            src = flow.data(f"input {i}", dims=DIMS)
            op = flow.op(f"recipe {i}", [src], symbol="f", reduce="year")
            flow.data(f"result {i}", inputs=[op])
            ops.append(op)
        flow.one_of("Recipes", ops)
    scene = flow.scene(layout=layout)
    assert not _bars(scene)
    assert _key_count(scene) == 0


@pytest.mark.parametrize("layout", LAYOUTS)
def test_two_edges_on_one_side_meet_apart(layout: str) -> None:
    flow = dt.Flow("Two inputs (synthetic)")
    a = flow.data("input a", dims=DIMS)
    b = flow.data("input b", dims=DIMS)
    ops = [flow.op(f"recipe {i}", [a, b], symbol="f", reduce="year") for i in range(4)]
    out = flow.data("result", inputs=[ops[0]])
    for op in ops[1:]:
        flow.connect(op, out)
    flow.one_of("Recipes", ops)
    scene = flow.scene(layout=layout, direction="LR")
    _check_ticks_and_meeting_points(flow, scene)
    tips = [_ends(g)[1] for g in _merged_groups(scene) if g.data["target"] == g.data["group"]]
    assert len(tips) == 2
    assert abs(tips[0][1] - tips[1][1]) >= 8.0
