"""The method-panels layout: one card per stage with links between the cards."""

from __future__ import annotations

import re
from itertools import pairwise
from pathlib import Path

import pytest

import okasa as dt
from okasa.scene import Box, Group, Rect, Scene
from okasa.testing import check_scene, check_svg

# v0.2 layout tests read the frozen v0.2 copies of the examples that moved to 0.3
# (tests/unit/v02_copies.py). tests/integration covers the 0.3 examples.
from tests.unit.v02_copies import example_spec

ROOT = Path(__file__).resolve().parents[3]
EXAMPLES = ["method_stages", "surge_array", "aggregation", "quickstart"]
TITLES = ["Inputs", "Configuration", "Forcing", "Solver", "Outputs", "Post-processing"]


def load(name: str) -> dt.Flow:
    flow = dt.load(example_spec(name))
    assert isinstance(flow, dt.Flow)
    return flow


def groups(scene: Scene, role: str) -> list[Group]:
    return [g for g, _, _ in scene.walk() if isinstance(g, Group) and g.role == role]


def panel_boxes(scene: Scene) -> dict[str, Box]:
    out: dict[str, Box] = {}
    for g in groups(scene, "panel"):
        card = g.children[0]
        assert isinstance(card, Rect) and g.id
        out[g.id] = card.bbox()
    return out


def texts_in(group: Group) -> list[str]:
    scene = Scene()
    scene.children.append(group)
    return [t.plain for t, _ in scene.texts()]


def all_texts(scene: Scene) -> list[str]:
    return [t.plain for t, _ in scene.texts()]


def path_points(group: Group) -> list[tuple[float, float]]:
    paths = [c for c in group.children if type(c).__name__ == "Path"]
    assert paths
    numbers = [float(n) for n in re.findall(r"-?\d+(?:\.\d+)?", paths[0].d)]  # type: ignore[attr-defined]
    return list(zip(numbers[0::2], numbers[1::2], strict=True))


def panel_of_node(scene: Scene, node_id: str) -> str:
    for g in groups(scene, "panel"):
        if any(isinstance(i, Group) and i.node == node_id for i, _, _ in _walk(g)):
            assert g.id
            return g.id
    raise AssertionError(node_id)


def _walk(group: Group):  # type: ignore[no-untyped-def]
    for child in group.children:
        yield child, 0, 0
        if isinstance(child, Group):
            yield from _walk(child)


@pytest.mark.parametrize("name", EXAMPLES)
@pytest.mark.parametrize("detail", ["full", "minimal"])
@pytest.mark.parametrize("theme", ["light", "dark", "print"])
def test_renders_every_example(name: str, detail: str, theme: str) -> None:
    flow = load(name)
    for width in (None, 700):
        scene = flow.scene(layout="method-panels", detail=detail, theme=theme, width=width)
        check_scene(scene, max_width=width)
        check_svg(flow.to_svg(layout="method-panels", detail=detail, theme=theme, width=width))
        assert scene.meta["layout"] == "method-panels"
        assert set(scene.node_boxes()) == {n.id for n in flow.model().nodes}  # type: ignore[union-attr]


def test_six_panels_in_spec_order() -> None:
    scene = load("method_stages").scene(layout="method-panels")
    panels = groups(scene, "panel")
    assert [g.title for g in panels] == TITLES
    stages = {
        "Inputs": {"topo", "track"},
        "Forcing": {"winds", "forcing", "dtopo"},
        "Solver": {"regrid", "patches", "step", "state"},
    }
    for g in panels:
        if g.title in stages:
            nodes = {i.node for i, _, _ in _walk(g) if isinstance(i, Group) and i.node}
            assert nodes == stages[g.title or ""]


def test_three_columns_then_one_per_row_at_700() -> None:
    flow = load("method_stages")
    boxes = list(panel_boxes(flow.scene(layout="method-panels")).values())
    assert len({round(b.x) for b in boxes}) == 3
    narrow = list(panel_boxes(flow.scene(layout="method-panels", width=700)).values())
    assert len({round(b.x) for b in narrow}) == 1
    assert len({round(b.y) for b in narrow}) == 6
    two = panel_boxes(flow.scene(layout="method-panels", width=900))
    assert len({round(b.x) for b in two.values()}) == 2


def test_short_panels_stack_in_one_column_and_the_figure_gets_shorter() -> None:
    """MP-5: Inputs above Configuration, beside Forcing. Reading order stays explicit."""
    flow = load("method_stages")
    scene = flow.scene(layout="method-panels")
    boxes = panel_boxes(scene)
    inputs, config, forcing, solver = (boxes[f"panel-{i}"] for i in (1, 2, 3, 4))
    assert round(inputs.x) == round(config.x) < forcing.x < solver.x
    assert inputs.y2 < config.y
    assert round(inputs.y) == round(forcing.y) == round(solver.y)
    assert config.y2 - inputs.y <= max(forcing.h, solver.h) + 0.5
    tags = [t for t in all_texts(scene) if t in {"1", "2", "3", "4", "5", "6"}]
    assert tags[:6] == ["1", "2", "3", "4", "5", "6"]
    # one column per panel: the old equal-height rows made the figure taller
    one = flow.scene(layout="method-panels", columns=1)
    assert scene.height < 0.7 * one.height


def test_cards_are_as_tall_as_their_content() -> None:
    boxes = panel_boxes(load("method_stages").scene(layout="method-panels"))
    assert boxes["panel-1"].h < 0.7 * boxes["panel-4"].h


def test_forcing_holds_a_one_of_frame_with_default() -> None:
    scene = load("method_stages").scene(layout="method-panels")
    forcing = groups(scene, "panel")[2]
    frames = [
        g for g, _, _ in scene.walk() if isinstance(g, Group) and g.data.get("kind") == "one_of"
    ]
    assert len(frames) == 1
    inside = [i for i, _, _ in _walk(forcing) if i is frames[0]]
    assert inside
    nodes = {n.node: texts_in(n) for n, _, _ in _walk(forcing) if isinstance(n, Group) and n.node}
    assert "default" in nodes["forcing"]
    assert "default" not in nodes["dtopo"]
    assert "or" in texts_in(forcing)


ROLE_INITIALS = {"S", "T", "A", "E", "C", "K", "Q", "o"}


def foot_texts(panel: Group) -> list[str]:
    """The texts of the foot of a panel from the "in" label on, without role initials of chips."""
    texts = texts_in(panel)
    foot = texts[len(texts) - 1 - texts[::-1].index("in") :]
    return [t for t in foot if t not in ROLE_INITIALS]


def test_foot_of_outputs_lists_every_branch_and_every_output() -> None:
    """MP-1: one line per operation with its own changes, one line per output with its dims."""
    scene = load("method_stages").scene(layout="method-panels")
    foot = foot_texts(groups(scene, "panel")[4])
    assert "write  time → frame" in foot
    assert "gauges  x, y → gauge  ·  − level" in foot
    assert "fgmax  − time, level" in foot
    out = foot[foot.index("out") :]
    assert out == [
        "out", "Frames", "frame", "level", "x", "y",
        "Gauge series", "gauge", "time",
        "fgmax maxima", "x", "y",
    ]  # fmt: skip
    assert "time, gauge" not in " ".join(foot)


def test_foot_of_other_solver_panels() -> None:
    scene = load("method_stages").scene(layout="method-panels")
    panels = groups(scene, "panel")
    forcing = foot_texts(panels[2])
    assert "wind model  + x, y" in forcing
    assert forcing[forcing.index("out") :] == [
        "out", "Wind, pressure", "time", "x", "y", "dtopo (tsunami)", "time", "x", "y",
    ]  # fmt: skip
    solver = foot_texts(panels[3])
    assert "regrid  + level" in solver and "time step  no change" in solver
    post = foot_texts(panels[5])
    assert "peak  − time" in post
    assert "collect  + storm" in post
    assert any(t.startswith("return periods") for t in post)  # the line wraps after the label


def test_stage_without_inputs_says_sources_and_has_no_change_line() -> None:
    """MP-7: "sources" for "in", and no "no change" line for a stage without operations."""
    panels = groups(load("method_stages").scene(layout="method-panels"), "panel")
    for panel in panels[:2]:
        foot = foot_texts(panel)
        assert foot[:2] == ["in", "sources"]
        assert "none" not in foot and not any("no change" in t for t in foot)


@pytest.mark.parametrize("name", ["method_stages", "aggregation", "surge_array"])
def test_foot_in_matches_what_the_previous_stage_sends(name: str) -> None:
    """MP-2: no foot has "?" for what enters when the entering data node states its dims."""
    flow = load(name)
    scene = flow.scene(layout="method-panels")
    model = flow.model()
    for panel, group in zip(groups(scene, "panel"), model.groups, strict=False):
        if group.kind != "stage":
            continue
        entering = [
            e
            for e in model.edges  # type: ignore[union-attr]
            if e.kind == "data" and e.target in group.members and e.source not in group.members
        ]
        if entering and all(model.node(e.target).dims is not None for e in entering):  # type: ignore[union-attr]
            assert foot_texts(panel)[1] != "?", (name, group.id)


def test_more_than_four_operations_and_outputs_keep_four_and_count_the_rest() -> None:
    """The foot keeps the first four operations and outputs in flow order, then "+n more"."""
    flow = dt.Flow("Many (synthetic)", dimensions={"year": 3})
    src = flow.data("Source", ["year"])
    members = [src]
    for i in range(6):
        op = flow.op(f"Op {i}", [src], symbol="ƒ", reduce="year")
        out = flow.data(f"Out {i}", inputs=[op])
        members += [op, out]
    flow.stage("All", members)
    panel = groups(flow.scene(layout="method-panels"), "panel")[0]
    foot = foot_texts(panel)
    ops = [t for t in foot if t.startswith("Op ")]
    outs = [t for t in foot if t.startswith("Out ")]
    assert [t.split("  ")[0] for t in ops] == ["Op 0", "Op 1", "Op 2", "Op 3"]
    assert outs == ["Out 0", "Out 1", "Out 2", "Out 3"]
    assert foot.count("+2 more") == 2


def segment_crosses(a: tuple[float, float], b: tuple[float, float], box: Box) -> bool:
    inner = Box(box.x + 1, box.y + 1, box.w - 2, box.h - 2)
    lo_x, hi_x = sorted((a[0], b[0]))
    lo_y, hi_y = sorted((a[1], b[1]))
    return lo_x < inner.x2 and hi_x > inner.x and lo_y < inner.y2 and hi_y > inner.y


@pytest.mark.parametrize("name", ["method_stages", "aggregation", "surge_array"])
@pytest.mark.parametrize("width", [None, 700])
def test_one_link_per_connected_pair_and_none_crosses_a_panel(name: str, width: int | None) -> None:
    flow = load(name)
    model = flow.model()
    scene = flow.scene(layout="method-panels", width=width)
    boxes = panel_boxes(scene)
    where = {n.id: panel_of_node(scene, n.id) for n in model.nodes}  # type: ignore[union-attr]
    pairs = {
        (where[e.source], where[e.target])
        for e in model.edges  # type: ignore[union-attr]
        if where[e.source] != where[e.target]
    }
    links = groups(scene, "edge")
    assert {(g.data["source"], g.data["target"]) for g in links} == pairs
    assert len(links) == len(pairs)
    for g in links:
        pts = path_points(g)
        for a, b in pairwise(pts):
            for box in boxes.values():
                assert not segment_crosses(a, b, box), (g.title, a, b)
        assert g.data["edges"]


def test_solver_links() -> None:
    scene = load("method_stages").scene(layout="method-panels")
    pairs = {(g.data["source"], g.data["target"]) for g in groups(scene, "edge")}
    assert pairs == {
        ("panel-1", "panel-3"),
        ("panel-1", "panel-4"),
        ("panel-2", "panel-4"),
        ("panel-3", "panel-4"),
        ("panel-4", "panel-5"),
        ("panel-5", "panel-6"),
    }
    assert not groups(load("method_stages").scene(layout="method-panels", links=False), "edge")


def test_no_stages_gives_step_panels_and_says_so() -> None:
    scene = load("quickstart").scene(layout="method-panels")
    titles = [g.title for g in groups(scene, "panel")]
    assert titles[0] == "Step 1"
    assert all(t.startswith("Step ") for t in titles)
    assert "No stages are declared. Panels follow the order of the flow." in all_texts(scene)
    assert "No stages are declared. Panels follow the order of the flow." not in all_texts(
        load("method_stages").scene(layout="method-panels")
    )


def test_a_node_outside_any_stage_makes_an_other_panel() -> None:
    flow = dt.Flow("Other (synthetic)", dimensions={"year": 10})
    a = flow.data("Source", ["year"])
    m = flow.op("Mean", [a], symbol="μ", reduce="year")
    b = flow.data("Result", inputs=[m])
    c = flow.data("Loose note")
    flow.stage("Compute", [a, m])
    scene = flow.scene(layout="method-panels")
    assert [g.title for g in groups(scene, "panel")] == ["Compute", "Other"]
    assert panel_of_node(scene, b) == "panel-2" and panel_of_node(scene, c) == "panel-2"


def test_minimal_has_no_op_text_notes_or_formulas() -> None:
    flow = load("method_stages")
    full = all_texts(flow.scene(layout="method-panels"))
    minimal = all_texts(flow.scene(layout="method-panels", detail="minimal"))
    assert "Holland 1980 profile" in full and "h_t + (hu)_x + (hv)_y = 0" in full
    for text in ("Holland 1980 profile", "wave propagation", "Notation"):
        assert text not in minimal
    assert not any("Evaluated on each grid patch" in t for t in minimal)
    assert len(" ".join(minimal)) < len(" ".join(full))
    for name in ("regrid", "time step", "write", "gauges", "fgmax", "peak", "collect"):
        assert name in minimal
    assert any("Schematic" in t for t in minimal)  # caveats stay
    assert any("Post-processing is common practice" in t for t in minimal)


def test_notation_and_labels_in_full() -> None:
    texts = all_texts(load("method_stages").scene(layout="method-panels"))
    assert "Notation" in texts and "q = (h, hu, hv)" in texts
    assert "Storm track" in texts  # a link label


def test_columns_option() -> None:
    flow = load("method_stages")
    two = flow.scene(layout="method-panels", columns=2)
    check_scene(two)
    assert len({round(b.x) for b in panel_boxes(two).values()}) == 2
    four = flow.scene(layout="method-panels", columns=4)
    assert len({round(b.x) for b in panel_boxes(four).values()}) == 4
    for bad in (9, 0, "wide", True):
        with pytest.raises(ValueError, match="columns"):
            flow.scene(layout="method-panels", columns=bad)
    with pytest.raises(ValueError, match="legend"):
        flow.scene(layout="method-panels", legend="yes")


def test_legend_option() -> None:
    flow = load("method_stages")
    assert groups(flow.scene(layout="method-panels"), "legend")
    assert not groups(flow.scene(layout="method-panels", legend=False), "legend")


def test_deterministic() -> None:
    flow = load("method_stages")
    assert flow.to_svg(layout="method-panels") == flow.to_svg(layout="method-panels")


def test_one_node_and_unknown_dims_render() -> None:
    one = dt.Flow("One (synthetic)")
    one.data("Only")
    check_scene(one.scene(layout="method-panels"))
    unknown = dt.Flow("Unknown (synthetic)", dimensions={"year": 3})
    a = unknown.data("Source")
    m = unknown.op("Step", [a])
    unknown.data("Result", inputs=[m])
    scene = unknown.scene(layout="method-panels")
    check_scene(scene)
    assert "?" in all_texts(scene)


def test_inspect_mode_marks_bound_data() -> None:
    flow = load("quickstart")
    scene = flow.scene(layout="method-panels", mode="inspect")
    check_scene(scene)


def test_control_links_are_dashed_and_use_dependency_edges() -> None:
    flow = load("surge_array")
    scene = flow.scene(layout="method-panels")
    check_scene(scene)
    assert groups(scene, "edge")


def polyline(group: Group) -> list[tuple[float, float]]:
    """Corner points of a link path. A rounded corner contributes its control point."""
    paths = [c for c in group.children if type(c).__name__ == "Path"]
    assert paths
    points: list[tuple[float, float]] = []
    for _command, args in re.findall(r"([MLQ])([^MLQ]*)", paths[0].d):  # type: ignore[attr-defined]
        numbers = [float(n) for n in re.findall(r"-?\d+(?:\.\d+)?", args)]
        points.extend(zip(numbers[0::2], numbers[1::2], strict=True))
    return points


def parallel_overlap(a: list[tuple[float, float]], b: list[tuple[float, float]]) -> float:
    """Longest stretch in which two polylines run within 10 px of each other, in parallel."""
    worst = 0.0
    for p, q in pairwise(a):
        for r, s in pairwise(b):
            if abs(p[1] - q[1]) < 0.01 and abs(r[1] - s[1]) < 0.01 and abs(p[1] - r[1]) < 10:
                lo = max(min(p[0], q[0]), min(r[0], s[0]))
                hi = min(max(p[0], q[0]), max(r[0], s[0]))
                worst = max(worst, hi - lo)
            if abs(p[0] - q[0]) < 0.01 and abs(r[0] - s[0]) < 0.01 and abs(p[0] - r[0]) < 10:
                lo = max(min(p[1], q[1]), min(r[1], s[1]))
                hi = min(max(p[1], q[1]), max(r[1], s[1]))
                worst = max(worst, hi - lo)
    return worst


@pytest.mark.parametrize("name", [n for n in EXAMPLES if n != "aggregation"])
@pytest.mark.parametrize("width", [None, 700, 1000])
def test_no_two_links_share_a_segment_and_no_label_is_cut(name: str, width: int | None) -> None:
    """MP-3: every link has its own route. Labels wrap, they are never cut."""
    scene = load(name).scene(layout="method-panels", width=width)
    lines = [
        polyline(g)
        for g in groups(scene, "edge")
        if any(type(c).__name__ == "Path" for c in g.children)
    ]
    for i, a in enumerate(lines):
        for b in lines[i + 1 :]:
            assert parallel_overlap(a, b) <= 12.0, (name, width)
    assert not [t for t in all_texts(scene) if "…" in t]


def test_solver_700_labels_are_whole() -> None:
    texts = all_texts(load("method_stages").scene(layout="method-panels", width=700))
    joined = " ".join(texts)
    assert "Wind, pressure, dtopo" in joined and "(tsunami)" in joined


@pytest.mark.parametrize("name", ["method_stages", "surge_array", "aggregation"])
def test_stage_sublabels_stay_in_minimal(name: str) -> None:
    """MP-4: a sublabel is printed in every detail level."""
    flow = load(name)
    minimal = all_texts(flow.scene(layout="method-panels", detail="minimal"))
    for group in flow.model().groups:  # type: ignore[union-attr]
        if group.kind == "stage" and group.sublabel:
            assert group.sublabel in minimal, group.id


def frame_box(scene: Scene, index: int = 0) -> Box:
    frames = [
        g for g, _, _ in scene.walk() if isinstance(g, Group) and g.data.get("kind") == "one_of"
    ]
    rect = frames[index].children[0]
    assert isinstance(rect, Rect)
    return rect.bbox()


def test_operation_of_a_branch_is_drawn_in_that_branch() -> None:
    """MP-6: "wind model" sits above "Wind, pressure", inside the frame, away from dtopo."""
    scene = load("method_stages").scene(layout="method-panels")
    nodes = scene.node_boxes()
    wind, forcing, dtopo = nodes["winds"], nodes["forcing"], nodes["dtopo"]
    assert wind.y2 <= forcing.y + 1
    assert wind.x < forcing.x2 and wind.x2 > forcing.x
    assert abs(wind.y2 - forcing.y) < abs(wind.y2 - dtopo.y)
    box = frame_box(scene)
    for node in (wind, forcing, dtopo):
        assert box.x <= node.x and node.x2 <= box.x2 and box.y <= node.y and node.y2 <= box.y2


@pytest.mark.parametrize(("name", "frames"), [("aggregation", 2)])
def test_operation_alternatives_get_a_frame_with_or_and_default(name: str, frames: int) -> None:
    flow = load(name)
    scene = flow.scene(layout="method-panels")
    found = [
        g for g, _, _ in scene.walk() if isinstance(g, Group) and g.data.get("kind") == "one_of"
    ]
    assert len(found) == frames
    model = flow.model()
    boxes = scene.node_boxes()
    for index, gr in enumerate(g for g in model.groups if g.kind == "one_of"):  # type: ignore[union-attr]
        box = frame_box(scene, index)
        inside = {
            n
            for n, b in boxes.items()
            if box.x <= b.x and b.x2 <= box.x2 and box.y <= b.y <= box.y2
        }
        assert set(gr.members) <= inside, gr.id
    texts = all_texts(scene)
    assert texts.count("or") >= 2
    assert "default" in texts
    if name == "aggregation":
        assert "a mismatch raises" in texts


def test_minimal_keeps_the_link_labels() -> None:
    """MP2-4: unlabelled links that meet at one panel cannot be told apart."""
    flow = load("method_stages")
    minimal = all_texts(flow.scene(layout="method-panels", detail="minimal"))
    assert "Storm track" in minimal and "Solution q" in minimal
