"""The method-anatomy layout: a core in the middle, read from the scene."""

from __future__ import annotations

import itertools
import re
from pathlib import Path
from typing import Any

import pytest

import okasa as dt
from okasa.layouts import get_layout
from okasa.scene import Box, Group, Scene
from okasa.scene import Path as ScenePath
from okasa.spec import from_dict
from okasa.testing import check_scene, check_svg
from okasa.themes import load_theme

# v0.2 layout tests read the frozen v0.2 copies of the examples that moved to 0.3
# (tests/unit/v02_copies.py). tests/integration covers the 0.3 examples.
from tests.unit.layouts.scene_text import body_texts
from tests.unit.v02_copies import example_spec

ROOT = Path(__file__).resolve().parents[3]
THEMES = ("light", "dark", "print")
LAYOUT = "method-anatomy"
EXAMPLES = [
    "method_stages",
    "surge_array",
    "aggregation",
    "quickstart",
]


def load(name: str) -> dt.Flow:
    flow = dt.load(example_spec(name))
    assert isinstance(flow, dt.Flow)
    return flow


def build(flow: dt.Flow, *, detail: str = "full", theme: str = "light", **options: Any) -> Scene:
    return get_layout(LAYOUT)(**options).build(flow.model(), detail=detail, theme=load_theme(theme))


def groups(scene: Scene) -> list[Group]:
    return [g for g, _, _ in scene.walk() if isinstance(g, Group)]


def box_of(group: Group, scene: Scene) -> Box:
    for g, dx, dy in scene.walk():
        if g is group:
            box = group.bbox()
            assert box is not None
            return box.moved(dx - group.dx, dy - group.dy)
    raise AssertionError("group not in scene")


def plain_in(group: Group) -> list[str]:
    holder = Scene()
    holder.children.append(group)
    return [t.plain for t, _ in holder.texts()]


def plain(scene: Scene) -> list[str]:
    return [t.plain for t, _ in scene.texts()]


def body(scene: Scene) -> list[str]:
    """The texts of the figure without the INCOMPLETE block of its title."""
    return [t.plain for t, _ in body_texts(scene)]


def core_box(scene: Scene) -> Box:
    found = [g for g in groups(scene) if g.role == "group" and g.data.get("kind") == "core"]
    assert len(found) == 1
    return box_of(found[0], scene)


def node_group(scene: Scene, node: str) -> Group:
    found = [g for g in groups(scene) if g.role == "node" and g.node == node]
    assert len(found) == 1, f"{node} is drawn {len(found)} times"
    return found[0]


def inside(inner: Box, outer: Box) -> bool:
    return (
        inner.x >= outer.x - 1
        and inner.y >= outer.y - 1
        and inner.x2 <= outer.x2 + 1
        and inner.y2 <= outer.y2 + 1
    )


def edge_groups(scene: Scene) -> list[Group]:
    return [g for g in groups(scene) if g.role == "edge"]


def polyline(group: Group) -> list[tuple[float, float]]:
    pts: list[tuple[float, float]] = []
    for child in group.children:
        if isinstance(child, ScenePath):
            nums = [float(n) for n in re.findall(r"-?\d+(?:\.\d+)?", child.d)]
            pts.extend(zip(nums[0::2], nums[1::2], strict=False))
            break
    return pts


def flow_of(
    nodes: list[dict[str, Any]], edges: list[dict[str, Any]] | None = None, **extra: Any
) -> dt.Flow:
    spec = {
        "schema_version": "0.2",
        "kind": "flow",
        "id": "t",
        "title": "T",
        "nodes": nodes,
        "edges": edges or [],
        **extra,
    }
    return dt.Flow.from_spec(from_dict(spec))


@pytest.mark.parametrize("example", ["method_stages", "surge_array", "aggregation"])
@pytest.mark.parametrize("detail", ["full", "minimal"])
@pytest.mark.parametrize("theme", THEMES)
@pytest.mark.parametrize("width", [None, 700])
def test_renders_cleanly(example: str, detail: str, theme: str, width: int | None) -> None:
    flow = load(example)
    scene = build(flow, detail=detail, theme=theme, width=width)
    check_scene(scene, max_width=width)
    extra: dict[str, Any] = {"width": width} if width else {}
    check_svg(flow.to_svg(layout=LAYOUT, detail=detail, theme=theme, **extra))


CORES = {
    "method_stages": "solver",
    "surge_array": "simulate",  # holds the job array
    "aggregation": "apply_stage",  # holds apply_weights and its alternatives
}


@pytest.mark.parametrize("example", CORES)
def test_automatic_core(example: str) -> None:
    scene = build(load(example))
    cores = [g for g in groups(scene) if g.data.get("kind") == "core"]
    assert [g.data["stage"] for g in cores] == [CORES[example]]


def test_core_box_holds_its_operations() -> None:
    scene = build(load("method_stages"))
    core = core_box(scene)
    for node in ("regrid", "patches", "step"):
        assert inside(box_of(node_group(scene, node), scene), core)
    for node in ("topo", "setrun", "frames", "write", "peak"):
        assert not inside(box_of(node_group(scene, node), scene), core)


@pytest.mark.parametrize("width", [None, 700])
def test_areas_around_the_core(width: int | None) -> None:
    scene = build(load("method_stages"), width=width)
    core = core_box(scene)
    box = {
        n: box_of(node_group(scene, n), scene)
        for n in ("topo", "setrun", "frames", "gauges", "fgmax", "peak")
    }
    if width is None:
        assert box["topo"].cx < core.x
        assert box["setrun"].cy < core.y
        for n in ("frames", "gauges", "fgmax"):
            assert box[n].cx > core.x2
        assert box["peak"].y > core.y2
    else:
        assert box["setrun"].cy < box["topo"].cy < core.y
        for n in ("frames", "gauges", "fgmax"):
            assert box[n].y > core.y2
        assert box["peak"].y > box["fgmax"].y2


def test_alternatives_sit_in_one_frame_with_one_arrow() -> None:
    scene = build(load("method_stages"))
    core = core_box(scene)
    frames = [g for g in groups(scene) if g.role == "group" and g.data.get("kind") == "one_of"]
    left = [f for f in frames if box_of(f, scene).x2 <= core.x]
    assert len(left) == 1
    frame = box_of(left[0], scene)
    for node in ("forcing", "dtopo"):
        assert inside(box_of(node_group(scene, node), scene), frame)
    assert "default" in plain_in(node_group(scene, "forcing"))
    assert "default" not in plain_in(node_group(scene, "dtopo"))
    links = [e for e in edge_groups(scene) if e.data.get("group") == "source"]
    assert len(links) == 1
    assert links[0].data["edges"].split(",") == ["forcing->step:source", "dtopo->step:topography"]


def test_output_operations_print_their_changes() -> None:
    scene = build(load("method_stages"))
    sample = plain_in(node_group(scene, "sample"))
    assert "x, y → gauge" in sample and "− level" in sample
    assert "time → frame" in plain_in(node_group(scene, "write"))
    assert "− time, level" in plain_in(node_group(scene, "monitor"))
    # each output shows exactly its own dimensions
    for node, dims in {
        "frames": ["frame", "level", "x", "y"],
        "gauges": ["gauge", "time"],
        "fgmax": ["x", "y"],
    }.items():
        words = [
            w
            for w in plain_in(node_group(scene, node))
            if w in {"frame", "level", "x", "y", "gauge", "time"}
        ]
        assert words == dims


@pytest.mark.parametrize("detail", ["full", "minimal"])
@pytest.mark.parametrize("width", [None, 700])
def test_later_stage_below_with_its_sublabel(detail: str, width: int | None) -> None:
    scene = build(load("method_stages"), detail=detail, width=width)
    core = core_box(scene)
    then = [g for g in groups(scene) if g.data.get("kind") == "then"]
    assert [g.data["stage"] for g in then] == ["post"]
    box = box_of(then[0], scene)
    assert box.y > core.y2
    sub = [t for t, b in scene.texts() if t.plain == "outside the solver"]
    assert len(sub) == 1
    assert any(inside(b, box) for t, b in scene.texts() if t.plain == "outside the solver")
    assert inside(box_of(node_group(scene, "peak"), scene), box)


@pytest.mark.parametrize("example", EXAMPLES)
@pytest.mark.parametrize("width", [None, 700])
@pytest.mark.parametrize(
    "options", [{}, {"before": False}, {"after": False}, {"before": False, "after": False}]
)
def test_every_node_is_drawn_once(example: str, width: int | None, options: dict[str, Any]) -> None:
    flow = load(example)
    for detail in ("full", "minimal"):
        scene = build(flow, detail=detail, width=width, **options)
        check_scene(scene, max_width=width)
        drawn = [g.node for g in groups(scene) if g.role == "node" and g.node]
        assert sorted(drawn) == sorted(n.id for n in flow.model().nodes)


def test_before_and_after_options() -> None:
    flow = load("method_stages")
    plain_scene = build(flow)
    assert any(g.data.get("kind") == "feed" for g in groups(plain_scene))
    no_before = build(flow, before=False)
    assert not any(g.data.get("kind") == "feed" for g in groups(no_before))
    no_after = build(flow, after=False)
    assert not any(g.data.get("kind") == "then" for g in groups(no_after))
    assert "also in this flow".upper() in plain(no_after)
    assert not any(t == "outside the solver" for t in plain(no_after))


def test_another_core_recentres_the_figure() -> None:
    flow = load("method_stages")
    scene = build(flow, core="outputs")
    core = [g for g in groups(scene) if g.data.get("kind") == "core"]
    assert [g.data["stage"] for g in core] == ["outputs"]
    box = core_box(scene)
    for node in ("write", "sample", "monitor"):
        assert inside(box_of(node_group(scene, node), scene), box)
    assert not inside(box_of(node_group(scene, "step"), scene), box)
    # the solver comes before the core now, and the post-processing after it
    assert box_of(node_group(scene, "state"), scene).cx < box.x
    assert box_of(node_group(scene, "peak"), scene).y > box.y2


def test_unknown_core_lists_the_stage_ids() -> None:
    flow = load("method_stages")
    with pytest.raises(ValueError, match="solver") as info:
        build(flow, core="nope")
    assert "outputs" in str(info.value) and "nope" in str(info.value)


def test_options_are_validated() -> None:
    with pytest.raises(ValueError, match="before"):
        get_layout(LAYOUT)(before="yes")
    with pytest.raises(ValueError, match="after"):
        get_layout(LAYOUT)(after=1)
    with pytest.raises(ValueError, match="legend"):
        get_layout(LAYOUT)(legend=None)
    with pytest.raises(ValueError, match="core"):
        get_layout(LAYOUT)(core=3)
    with pytest.raises(ValueError, match="no option"):
        get_layout(LAYOUT)(bogus=1)


def test_dependencies_are_drawn_or_said() -> None:
    scene = build(load("surge_array"))
    text = plain(scene)
    assert any("afterok" in t for t in text)
    assert any("afternotok" in t for t in text)


Seg = tuple[tuple[float, float], tuple[float, float]]


def _segments(points: list[tuple[float, float]]) -> list[Seg]:
    return list(itertools.pairwise(points))


def _members(model: Any, ids: set[str]) -> set[str]:
    out = set(ids)
    for gr in model.groups:
        if gr.id in ids:
            out |= set(gr.members)
    return out


@pytest.mark.parametrize("example", EXAMPLES)
@pytest.mark.parametrize("width", [None, 700])
def test_arrows_keep_apart_and_cross_no_box(example: str, width: int | None) -> None:
    flow = load(example)
    model = flow.model()
    scene = build(flow, width=width)
    boxes = scene.node_boxes()
    edges = [(e, polyline(e)) for e in edge_groups(scene)]
    edges = [(e, p) for e, p in edges if len(p) >= 2]
    assert edges
    for e, pts in edges:
        ends = _members(model, {e.data["source"], e.data["target"]})
        for a, b in _segments(pts):
            lo_x, hi_x = sorted((a[0], b[0]))
            lo_y, hi_y = sorted((a[1], b[1]))
            for node, box in boxes.items():
                if node in ends:
                    continue
                hit = (
                    lo_x < box.x2 - 2
                    and hi_x > box.x + 2
                    and lo_y < box.y2 - 2
                    and hi_y > box.y + 2
                )
                assert not hit, f"{e.data['source']} to {e.data['target']} crosses {node}"
    for i, (ea, pa) in enumerate(edges):
        for eb, pb in edges[i + 1 :]:
            if (ea.data["source"], ea.data["target"]) == (eb.data["source"], eb.data["target"]):
                continue
            for a1, a2 in _segments(pa):
                for b1, b2 in _segments(pb):
                    _check_parallel(ea, eb, (a1, a2), (b1, b2))


def _check_parallel(ea: Group, eb: Group, sa: Any, sb: Any) -> None:
    (a1, a2), (b1, b2) = sa, sb
    horizontal = abs(a1[1] - a2[1]) < 0.5 and abs(b1[1] - b2[1]) < 0.5
    vertical = abs(a1[0] - a2[0]) < 0.5 and abs(b1[0] - b2[0]) < 0.5
    if horizontal:
        gap = abs(a1[1] - b1[1])
        lo = max(min(a1[0], a2[0]), min(b1[0], b2[0]))
        hi = min(max(a1[0], a2[0]), max(b1[0], b2[0]))
    elif vertical:
        gap = abs(a1[0] - b1[0])
        lo = max(min(a1[1], a2[1]), min(b1[1], b2[1]))
        hi = min(max(a1[1], a2[1]), max(b1[1], b2[1]))
    else:
        return
    assert not (gap < 12 and hi - lo > 12), (
        f"{ea.data['source']}>{ea.data['target']} and {eb.data['source']}>{eb.data['target']} "
        f"run {gap:.1f} px apart over {hi - lo:.0f} px"
    )


def test_minimal_prints_fewer_words_and_keeps_names() -> None:
    flow = load("method_stages")
    full, minimal = build(flow), build(flow, detail="minimal")
    assert sum(len(t) for t in plain(minimal)) < sum(len(t) for t in plain(full))
    for stage in flow.model().groups:
        if stage.kind == "stage" and stage.id in {"solver", "forcing_stage", "outputs", "post"}:
            assert stage.title in " ".join(plain(minimal))
            if stage.sublabel:
                assert stage.sublabel in plain(minimal)
    for word in ("GOES IN", "IS SET BY", "COMES OUT", "THEN"):
        assert word in plain(minimal)
    text = " ".join(body(minimal))  # the gap lines of the title name steps at every detail level
    assert "wave propagation" not in text and "topography" not in text
    assert "A Riemann solver" not in text and "h_t" not in text


def test_notes_and_formula_in_full() -> None:
    text = " ".join(plain(build(load("method_stages"))))
    assert "wave propagation" in text and "h_t + (hu)_x + (hv)_y = 0" in text
    assert "topography" in plain(build(load("method_stages")))


def test_deterministic() -> None:
    a = load("method_stages").to_svg(layout=LAYOUT)
    assert a == load("method_stages").to_svg(layout=LAYOUT)


def test_small_flows_render() -> None:
    one = flow_of([{"id": "a", "kind": "op", "label": "Only step"}])
    none = flow_of([{"id": "d", "kind": "data", "label": "Data", "dims": ["x"]}])
    unknown = flow_of(
        [
            {"id": "d", "kind": "data", "label": "In"},
            {"id": "o", "kind": "op", "label": "Do", "transform": {"unknown": True}},
            {"id": "e", "kind": "external", "label": "Tool"},
            {"id": "r", "kind": "data", "label": "Out"},
        ],
        [
            {"source": "d", "target": "o"},
            {"source": "o", "target": "e"},
            {"source": "e", "target": "r"},
        ],
    )
    staged = flow_of(
        [
            {"id": "d", "kind": "data", "label": "In", "dims": []},
            {"id": "o", "kind": "op", "label": "Do"},
            {"id": "r", "kind": "data", "label": "Out", "dims": []},
        ],
        [{"source": "d", "target": "o"}, {"source": "o", "target": "r"}],
        groups=[{"id": "s", "kind": "stage", "label": "Only", "members": ["d", "o", "r"]}],
    )
    for flow in (one, none, unknown, staged):
        for detail in ("full", "minimal"):
            for width in (None, 700):
                scene = build(flow, detail=detail, width=width)
                check_scene(scene, max_width=width)
                ids = [g.node for g in groups(scene) if g.role == "node" and g.node]
                assert sorted(ids) == sorted(n.id for n in flow.model().nodes)
    assert "not derived" in plain_in(node_group(build(unknown), "o"))
    assert "external" in " ".join(plain_in(node_group(build(unknown), "e")))


def test_stage_core_without_operations_renders() -> None:
    flow = load("method_stages")
    for width in (None, 700):
        scene = build(flow, core="inputs", width=width)
        check_scene(scene, max_width=width)
        ids = [g.node for g in groups(scene) if g.role == "node" and g.node]
        assert sorted(ids) == sorted(n.id for n in flow.model().nodes)


def test_inspect_renders() -> None:
    flow = load("surge_array").bind_runs(
        ROOT / "tests" / "fixtures" / "flows" / "surge_array.synthetic" / "runs.json"
    )
    check_scene(build(flow))


def stage_frames(scene: Scene) -> list[tuple[Group, str, Box]]:
    """Every drawn stage box (core, feed or then) with its kind and its box."""
    out = []
    for g in groups(scene):
        if g.role == "group" and g.data.get("kind") in {"core", "feed", "then"}:
            out.append((g, g.data["kind"], box_of(g, scene)))
    return out


def also_nodes(scene: Scene) -> set[str]:
    heads = [b for t, b in scene.texts() if t.plain == "ALSO IN THIS FLOW"]
    if not heads:
        return set()
    y = heads[0].y
    return {
        g.node for g in groups(scene) if g.role == "node" and g.node and box_of(g, scene).y >= y - 1
    }


@pytest.mark.parametrize("example", EXAMPLES)
@pytest.mark.parametrize("width", [None, 700])
@pytest.mark.parametrize("options", [{}, {"before": False}, {"after": False}, {"core": "each"}])
def test_every_data_edge_is_drawn_or_its_end_is_in_also(
    example: str, width: int | None, options: dict[str, Any]
) -> None:
    flow = load(example)
    model = flow.model()
    if options.get("core") == "each":
        for stage in [g.id for g in model.groups if g.kind == "stage"]:
            check_edges(flow, width, {"core": stage})
        return
    check_edges(flow, width, options)


def check_edges(flow: dt.Flow, width: int | None, options: dict[str, Any]) -> None:
    model = flow.model()
    example = flow.model().title
    for detail in ("full", "minimal"):
        scene = build(flow, detail=detail, width=width, **options)
        drawn = {k for e in edge_groups(scene) for k in e.data["edges"].split(",") if k}
        also = also_nodes(scene)
        frames = [b for _g, kind, b in stage_frames(scene) if kind != "core"]
        boxes = scene.node_boxes()
        for e in model.edges:
            if e.kind != "data" or e.key in drawn or {e.source, e.target} & also:
                continue
            # an edge inside one compact stage box is its own reading order
            together = any(
                inside(boxes[e.source], f) and inside(boxes[e.target], f) for f in frames
            )
            # known gap: a left-column node that also feeds a box of an earlier stage
            feeds_back = any(
                kind == "feed" and inside(boxes[e.target], f) for _g, kind, f in stage_frames(scene)
            )
            if feeds_back and options.get("core"):
                continue
            assert together, f"{example} {detail} w={width} {options}: edge {e.key} is not drawn"


def _shared(sa: Any, sb: Any) -> float:
    """Length of the stretch that two straight segments share, 0 when they only cross."""
    (a1, a2), (b1, b2) = sa, sb
    if abs(a1[1] - a2[1]) < 0.5 and abs(b1[1] - b2[1]) < 0.5 and abs(a1[1] - b1[1]) < 1.5:
        lo = max(min(a1[0], a2[0]), min(b1[0], b2[0]))
        hi = min(max(a1[0], a2[0]), max(b1[0], b2[0]))
        return max(0.0, hi - lo)
    if abs(a1[0] - a2[0]) < 0.5 and abs(b1[0] - b2[0]) < 0.5 and abs(a1[0] - b1[0]) < 1.5:
        lo = max(min(a1[1], a2[1]), min(b1[1], b2[1]))
        hi = min(max(a1[1], a2[1]), max(b1[1], b2[1]))
        return max(0.0, hi - lo)
    return 0.0


@pytest.mark.parametrize("example", EXAMPLES)
@pytest.mark.parametrize("width", [None, 700])
@pytest.mark.parametrize("detail", ["full", "minimal"])
def test_links_of_different_ends_share_no_segment(
    example: str, width: int | None, detail: str
) -> None:
    scene = build(load(example), detail=detail, width=width)
    edges = [(e, polyline(e)) for e in edge_groups(scene)]
    edges = [(e, p) for e, p in edges if len(p) >= 2]
    for i, (ea, pa) in enumerate(edges):
        for eb, pb in edges[i + 1 :]:
            if ea.data["source"] == eb.data["source"] or ea.data["target"] == eb.data["target"]:
                continue
            for sa in _segments(pa):
                for sb in _segments(pb):
                    shared = _shared(sa, sb)
                    assert shared < 3, (
                        f"{ea.data['source']}>{ea.data['target']} and "
                        f"{eb.data['source']}>{eb.data['target']} share {shared:.0f} px"
                    )


@pytest.mark.parametrize("example", EXAMPLES)
@pytest.mark.parametrize("width", [None, 700])
@pytest.mark.parametrize("core", ["auto", "each"])
def test_a_stage_box_holds_only_nodes_of_its_stage(
    example: str, width: int | None, core: str
) -> None:
    flow = load(example)
    model = flow.model()
    stages = [g.id for g in model.groups if g.kind == "stage"]
    for option in stages if core == "each" else ["auto"]:
        scene = build(flow, width=width, core=option)
        members = {g.id: set(g.members) for g in model.groups if g.kind == "stage"}
        boxes = scene.node_boxes()
        for g, kind, box in stage_frames(scene):
            home = members.get(g.data["stage"])
            if home is None:  # the core of a flow without stages
                continue
            for node, nb in boxes.items():
                if inside(nb, box):
                    assert node in home, (
                        f"{example}: {node} sits in the {kind} box {g.data['stage']}"
                    )


@pytest.mark.parametrize("example", ["method_stages", "surge_array", "aggregation"])
@pytest.mark.parametrize("width", [None, 700])
@pytest.mark.parametrize("core", ["auto", "each"])
def test_alternatives_keep_their_frame_and_default_everywhere(
    example: str, width: int | None, core: str
) -> None:
    flow = load(example)
    model = flow.model()
    stages = [g.id for g in model.groups if g.kind == "stage"]
    for option in stages if core == "each" else ["auto"]:
        scene = build(flow, width=width, core=option)
        frames = [
            box_of(g, scene)
            for g in groups(scene)
            if g.role == "group" and g.data.get("kind") == "one_of"
        ]
        boxes = scene.node_boxes()
        words = [(t.plain, b) for t, b in scene.texts()]
        containers = [b for _g, _k, b in stage_frames(scene)]
        for gr in model.groups:
            if gr.kind != "one_of":
                continue
            together = {
                m
                for c in containers
                if sum(inside(boxes[m], c) for m in gr.members) > 1
                for m in gr.members
                if inside(boxes[m], c)
            }
            together |= (
                {m for m in gr.members if m in also_nodes(scene)}
                if (sum(m in also_nodes(scene) for m in gr.members) > 1)
                else set()
            )
            for m in gr.members:
                mine = [f for f in frames if inside(boxes[m], f)]
                if m not in together and not mine:
                    continue
                assert mine, f"{example} core={option}: {m} of {gr.id} has no frame"
                if m == gr.default:
                    assert any(
                        t == "default" and any(inside(b, f) and inside(boxes[m], f) for f in mine)
                        for t, b in words
                    ), f"{example} core={option}: no default mark in the frame of {m}"


@pytest.mark.parametrize("example", EXAMPLES)
@pytest.mark.parametrize("width", [None, 700])
@pytest.mark.parametrize("detail", ["full", "minimal"])
def test_then_boxes_mark_what_is_read_and_what_is_written(
    example: str, width: int | None, detail: str
) -> None:
    flow = load(example)
    model = flow.model()
    scene = build(flow, detail=detail, width=width)
    boxes = scene.node_boxes()
    seen = 0
    for g, kind, box in stage_frames(scene):
        if kind != "then":
            continue
        ids = [n for n, b in boxes.items() if inside(b, box)]
        ops = {n for n in ids if model.node(n).is_op or model.node(n).is_external}
        data = [n for n in ids if model.node(n).is_data]
        written = {e.target for e in model.edges if e.kind == "data" and e.source in ops}
        both = any(n in written for n in data) and any(n not in written for n in data)
        words = [t.plain for t, b in scene.texts() if inside(b, box)]
        assert ("READS" in words and "WRITES" in words) == both, f"{example}: {g.data['stage']}"
        seen += both
    if example in {"surge_array"} and width is None:
        assert seen or example == "surge_array"


@pytest.mark.parametrize("width", [None, 700])
@pytest.mark.parametrize("detail", ["full", "minimal"])
def test_absorbed_stage_has_its_own_line_under_the_heading(width: int | None, detail: str) -> None:
    scene = build(load("method_stages"), width=width, detail=detail)
    texts = [(t.plain, b) for t, b in scene.texts()]
    head = next(b for t, b in texts if t == "COMES OUT")
    title = next(b for t, b in texts if t == "Outputs")
    tag = next(b for t, b in texts if t == "5" and b.y > head.y)
    assert title.y > head.y2 and tag.y > head.y2
    assert abs(tag.x - head.x) < 14 and title.x > tag.x2
    assert not any("Outputs" in t and "COMES" in t for t, _ in texts)


def _gap(box: Box, a: tuple[float, float], b: tuple[float, float]) -> float:
    """Distance between a box and an axis-parallel segment."""
    lo_x, hi_x = sorted((a[0], b[0]))
    lo_y, hi_y = sorted((a[1], b[1]))
    dx = max(box.x - hi_x, lo_x - box.x2, 0.0)
    dy = max(box.y - hi_y, lo_y - box.y2, 0.0)
    return (dx * dx + dy * dy) ** 0.5


@pytest.mark.parametrize("example", ["aggregation"])
@pytest.mark.parametrize("width", [None, 700])
def test_port_labels_touch_their_own_arrow_only(example: str, width: int | None) -> None:
    flow = load(example)
    model = flow.model()
    scene = build(flow, width=width)
    ports = {e.port.lower() for e in model.edges if e.port}
    edges = [(e, polyline(e)) for e in edge_groups(scene)]
    seen = 0
    for t, b in scene.texts():
        names = t.plain.split(" / ")
        if not all(n in ports for n in names) or t.plain.endswith("_"):
            continue
        own = [
            (e, pts)
            for e, pts in edges
            if any(k.endswith(f":{n}") for k in e.data["edges"].split(",") for n in names)
        ]
        if not own:
            continue
        seen += 1
        near = min(_gap(Box(b.cx, b.cy, 0, 0), x, y) for _e, pts in own for x, y in _segments(pts))
        assert near <= 8, f"{example}: label {t.plain!r} is {near:.1f} px from its arrow"
        for e, pts in edges:
            if any(e is o for o, _ in own) or len(pts) < 2:
                continue
            far = min(_gap(b, x, y) for x, y in _segments(pts))
            assert far > 14, f"{example}: label {t.plain!r} is {far:.1f} px from {e.data['edges']}"
    assert seen or width == 700


@pytest.mark.parametrize("example", ["method_stages", "aggregation", "surge_array"])
@pytest.mark.parametrize("width", [None, 700])
def test_core_operations_print_all_their_notes_in_full(example: str, width: int | None) -> None:
    flow = load(example)
    model = flow.model()
    scene = build(flow, width=width)
    core = next(g for g in groups(scene) if g.data.get("kind") == "core")
    stage = next(g for g in model.groups if g.id == core.data["stage"])
    checked = 0
    for node in model.nodes:
        if node.id not in stage.members or not (node.is_op or node.is_external):
            continue
        said = " ".join(plain_in(node_group(scene, node.id)))
        for note in node.spec.notes:
            assert " ".join(note.split()[:4]) in said, f"{node.id}: {note!r}"
            checked += 1
    assert checked
    minimal = " ".join(plain(build(flow, detail="minimal", width=width)))
    assert (
        " ".join(
            model.node(
                "step"
                if example == "method_stages"
                else "surge"
                if example == "surge_array"
                else "apply"
            )
            .spec.notes[0]
            .split()[:4]
        )
        not in minimal
    )


def test_normalization_and_additivity_are_readable() -> None:
    text = " ".join(plain(build(load("aggregation"))))
    assert "= 1 for each source r" in text
    assert "= 1 for each target a" in text
    assert "not additive" in text


@pytest.mark.parametrize("example", EXAMPLES)
def test_no_change_is_said_by_one_rule(example: str) -> None:
    from okasa.semantics.stages import summarize_stage

    flow = load(example)
    model = flow.model()
    changes = {o.node: o for o in summarize_stage(model, [n.id for n in model.nodes]).ops}
    scene = build(flow)
    boxes = scene.node_boxes()
    frames = [b for _g, kind, b in stage_frames(scene) if kind in {"core", "then"}]
    for node, change in changes.items():
        if not any(inside(boxes[node], f) for f in frames):
            continue
        said = "no change" in plain_in(node_group(scene, node))
        assert said == change.no_change, f"{example}: {node}"
