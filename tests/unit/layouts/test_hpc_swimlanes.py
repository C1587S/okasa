"""The hpc-swimlanes layout: lanes by place, steps left to right, movements between tiers."""

from __future__ import annotations

import itertools
import re
from pathlib import Path
from typing import Any

import pytest

import okasa as dt
from okasa.scene import Box, Group, Scene
from okasa.scene import Path as PathItem
from okasa.scene.primitives import Circle, Polygon, Rect
from okasa.spec import from_dict
from okasa.testing import check_scene, check_svg

ROOT = Path(__file__).resolve().parents[3]
SLURM = ROOT / "tests" / "fixtures" / "flows" / "surge_array.synthetic"
JOBS = ["prep", "surge", "post", "aggregate", "copy", "triage"]
DATA = ["tracks", "topo", "rundirs", "series", "peaks", "levels", "results", "failed"]
TIER = {
    "tracks": "project",
    "topo": "project",
    "results": "project",
    "rundirs": "scratch",
    "series": "scratch",
    "peaks": "scratch",
    "levels": "scratch",
    "failed": "scratch",
}


def slurm(runs: bool = False) -> dt.Flow:
    flow = dt.load(SLURM / "spec.yaml")
    assert isinstance(flow, dt.Flow)
    return flow.bind_runs(SLURM / "runs.json") if runs else flow


def groups(scene: Scene, role: str) -> list[Group]:
    return [i for i, _, _ in scene.walk() if isinstance(i, Group) and i.role == role]


def words(group: Group) -> list[str]:
    return [t.plain for t, _ in Scene(children=[group]).texts()]


def all_words(scene: Scene) -> list[str]:
    return [t.plain for t, _ in scene.texts()]


def lane_boxes(scene: Scene) -> list[tuple[str, Box]]:
    """Lane key and absolute box of every lane band, top to bottom."""
    out: list[tuple[str, Box]] = []
    for item, dx, dy in scene.walk():
        if isinstance(item, Group) and item.role == "lane":
            box = item.bbox()
            assert box is not None
            out.append((item.data["lane"], box.moved(dx, dy)))
    return sorted(out, key=lambda t: t[1].y)


def band(scene: Scene, lane: str) -> Box:
    found = [b for k, b in lane_boxes(scene) if k == lane]
    assert len(found) == 1
    return found[0]


def inside(inner: Box, outer: Box) -> bool:
    return (
        inner.x >= outer.x - 0.5
        and inner.x2 <= outer.x2 + 0.5
        and inner.y >= outer.y - 0.5
        and inner.y2 <= outer.y2 + 0.5
    )


def edge_groups(scene: Scene) -> list[Group]:
    return groups(scene, "edge")


def edge_paths(group: Group) -> list[list[tuple[float, float]]]:
    """The polyline of every path of an edge group (one path per stroke)."""
    out: list[list[tuple[float, float]]] = []
    for item in group.children:
        if isinstance(item, PathItem):
            nums = [float(v) for v in re.findall(r"-?\d+\.?\d*", item.d)]
            out.append(list(zip(nums[0::2], nums[1::2], strict=False)))
    return out


@pytest.mark.parametrize("theme", ["light", "dark", "print"])
@pytest.mark.parametrize("detail", ["full", "minimal"])
@pytest.mark.parametrize("width", [None, 700])
def test_renders_cleanly(theme: str, detail: str, width: int | None) -> None:
    flow = slurm(runs=True)
    scene = flow.scene(layout="hpc-swimlanes", detail=detail, theme=theme, width=width)
    check_scene(scene, max_width=width)
    check_svg(flow.to_svg(layout="hpc-swimlanes", detail=detail, theme=theme, width=width))
    assert scene.meta["layout"] == "hpc-swimlanes"


def test_natural_width_is_one_block_within_the_limit() -> None:
    scene = slurm(runs=True).scene(layout="hpc-swimlanes")
    assert scene.width <= 1440
    assert len(lane_boxes(scene)) == 3


def test_every_node_is_drawn_once() -> None:
    scene = slurm().scene(layout="hpc-swimlanes")
    drawn = [g.node for g in groups(scene, "node")]
    assert sorted(drawn) == sorted(JOBS + DATA)


def test_lanes_are_project_compute_scratch_from_top_to_bottom() -> None:
    scene = slurm().scene(layout="hpc-swimlanes")
    assert [k for k, _ in lane_boxes(scene)] == ["project", "compute", "scratch"]
    names = {g.title: words(g)[0] for g in groups(scene, "lane")}
    assert names == {"project": "project", "compute": "compute", "scratch": "scratch"}
    assert "home" not in all_words(scene) and "archive" not in all_words(scene)


def test_jobs_and_data_sit_in_their_lanes() -> None:
    scene = slurm().scene(layout="hpc-swimlanes")
    boxes = scene.node_boxes()
    for job in JOBS:
        assert inside(boxes[job], band(scene, "compute")), job
    for node, tier in TIER.items():
        assert inside(boxes[node], band(scene, tier)), node


def test_jobs_follow_the_dependency_order_left_to_right() -> None:
    boxes = slurm().scene(layout="hpc-swimlanes").node_boxes()
    xs = [boxes[j].x for j in ("prep", "surge", "post", "aggregate", "copy")]
    assert xs == sorted(xs) and len(set(xs)) == 5
    assert boxes["triage"].x >= boxes["surge"].x2  # after the array, beside the main line


def test_data_sits_in_the_column_of_its_writer() -> None:
    boxes = slurm().scene(layout="hpc-swimlanes").node_boxes()
    for data, job in (("rundirs", "prep"), ("series", "surge"), ("peaks", "post")):
        assert abs(boxes[data].cx - boxes[job].cx) < 1
    assert abs(boxes["tracks"].cx - boxes["prep"].cx) < 1  # inputs sit over their first reader


def test_exactly_two_movements_are_labelled_and_counted() -> None:
    scene = slurm().scene(layout="hpc-swimlanes")
    labelled = {
        (g.data["source"], g.data["target"]): w
        for g in edge_groups(scene)
        for w in words(g)
        if "→" in w
    }
    assert labelled == {
        ("prep", "rundirs"): "project → scratch",
        ("copy", "results"): "scratch → project",
    }
    assert any("2 movements between storage tiers" in w for w in all_words(scene))


def test_movement_edges_are_stronger_than_other_data_edges() -> None:
    scene = slurm().scene(layout="hpc-swimlanes")
    strong, quiet = set(), set()
    for g in edge_groups(scene):
        pair = (g.data["source"], g.data["target"])
        if pair[0] in JOBS and pair[1] in JOBS:
            continue
        widths = {i.style.stroke_width for i in g.children if isinstance(i, PathItem)}
        (strong if max(widths) >= 1.8 else quiet).add(pair)
    assert strong == {
        ("tracks", "prep"),
        ("topo", "prep"),
        ("prep", "rundirs"),
        ("levels", "copy"),
        ("copy", "results"),
    }
    assert len(quiet) == 7


def test_dependency_words_name_source_and_target() -> None:
    scene = slurm().scene(layout="hpc-swimlanes")
    seen: dict[str, list[tuple[str, str]]] = {}
    for g in edge_groups(scene):
        for w in words(g):
            if w.startswith("after"):
                seen.setdefault(w, []).append((g.data["source"], g.data["target"]))
    assert sorted(seen["afterok"]) == [
        ("aggregate", "copy"),
        ("post", "aggregate"),
        ("prep", "surge"),
        ("surge", "post"),
    ]
    assert seen["afternotok"] == [("surge", "triage")]


def test_the_array_card_prints_its_range_and_counts() -> None:
    scene = slurm().scene(layout="hpc-swimlanes")
    text = [
        t.plain
        for t, _ in Scene(children=[g for g in groups(scene, "node") if g.node == "surge"]).texts()
    ]
    assert "array 0-199 %20" in text
    assert "200 tasks, 20 at a time" in text
    joined = " ".join(text)
    assert "apptainer" in joined and "solver.sif" in joined
    assert "8 cpu" in text and "16G" in text
    assert "requested 12:00:00" in joined
    assert not any("python" in w or "rsync" in w for w in all_words(scene))  # no commands


def test_cylinders_do_not_repeat_the_tier_word() -> None:
    scene = slurm().scene(layout="hpc-swimlanes")
    for g in groups(scene, "node"):
        if g.node in DATA:
            assert "project" not in words(g) and "scratch" not in words(g)
    results = next(g for g in groups(scene, "node") if g.node == "results")
    assert "/project/surge/results" in "".join(words(results))


def test_minimal_prints_no_path_and_no_resource_value() -> None:
    full = " | ".join(all_words(slurm(runs=True).scene(layout="hpc-swimlanes")))
    scene = slurm(runs=True).scene(layout="hpc-swimlanes", detail="minimal")
    minimal = all_words(scene)
    joined = " | ".join(minimal)
    assert len(joined) < len(full)
    for forbidden in ("/project", "$SCRATCH", "16G", "12:00:00", "8 cpu", "apptainer", "kept"):
        assert forbidden not in joined
    assert "synthetic run:" not in joined
    for needle in (
        "array 0-199 %20",
        "afterok",
        "afternotok",
        "project → scratch",
        "surge",
        "Gauge series",
    ):
        assert needle in joined
    for lane in ("project", "compute", "scratch"):
        assert lane in minimal


def test_runs_add_one_quiet_line_to_each_job() -> None:
    scene = slurm(runs=True).scene(layout="hpc-swimlanes")
    lines = [w for g in groups(scene, "node") for w in words(g) if w.startswith("synthetic run")]
    assert len(lines) == 6
    assert not any("synthetic run" in w for w in all_words(slurm().scene(layout="hpc-swimlanes")))


def test_lane_notes_and_key() -> None:
    texts = all_words(slurm().scene(layout="hpc-swimlanes"))
    assert "kept (Results)" in texts and "slurm" in texts
    assert "Key" in texts
    quiet = all_words(slurm().scene(layout="hpc-swimlanes", legend=False))
    assert "Key" not in quiet


def box_hits(paths: list[list[tuple[float, float]]], box: Box) -> bool:
    return any(_path_hits(p, box) for p in paths)


def _path_hits(points: list[tuple[float, float]], box: Box) -> bool:
    inner = Box(box.x + 1, box.y + 1, box.w - 2, box.h - 2)
    for (x0, y0), (x1, y1) in itertools.pairwise(points):
        lo_x, hi_x = sorted((x0, x1))
        lo_y, hi_y = sorted((y0, y1))
        if lo_x < inner.x2 and hi_x > inner.x and lo_y < inner.y2 and hi_y > inner.y:
            return True
    return False


@pytest.mark.parametrize("width", [None, 700])
def test_no_edge_crosses_a_node(width: int | None) -> None:
    scene = slurm().scene(layout="hpc-swimlanes", width=width)
    boxes = scene.node_boxes()
    for g in edge_groups(scene):
        pts = edge_paths(g)
        for node, box in boxes.items():
            if node in (g.data["source"], g.data["target"]):
                continue
            assert not box_hits(pts, box), (
                f"{g.data['source']} to {g.data['target']} crosses {node}"
            )


def test_narrow_width_wraps_into_blocks_that_repeat_the_lane_names() -> None:
    scene = slurm().scene(layout="hpc-swimlanes", width=700)
    boxes = lane_boxes(scene)
    assert len(boxes) > 3
    compute = [b for k, b in boxes if k == "compute"]
    assert len(compute) > 1
    assert any("(continued)" in words(g) for g in groups(scene, "lane"))
    names = [words(g)[0] for g in groups(scene, "lane") if g.title == "compute"]
    assert names == ["compute"] * len(compute)
    node_boxes = scene.node_boxes()
    assert node_boxes["prep"].y < node_boxes["copy"].y  # later steps in later blocks
    assert scene.width <= 701


def test_lanes_option_is_validated() -> None:
    with pytest.raises(ValueError, match="lanes"):
        slurm().scene(layout="hpc-swimlanes", lanes="job")
    with pytest.raises(ValueError, match="no option 'bogus'"):
        slurm().scene(layout="hpc-swimlanes", bogus=1)
    slurm().scene(layout="hpc-swimlanes", lanes="tier")


def test_deterministic() -> None:
    for width in (None, 700):
        a = slurm(runs=True).to_svg(layout="hpc-swimlanes", width=width)
        b = slurm(runs=True).to_svg(layout="hpc-swimlanes", width=width)
        assert a == b


def test_a_flow_without_execution_is_refused(aggregation: dt.Flow) -> None:
    with pytest.raises(ValueError, match="Add `exec:`"):
        aggregation.to_svg(layout="hpc-swimlanes")


def _flow(raw_nodes: list[dict[str, Any]], extra: dict[str, Any] | None = None) -> dt.Flow:
    spec = from_dict(
        {
            "id": "mini",
            "title": "Mini (synthetic)",
            "dimensions": {"x": {}},
            "nodes": raw_nodes,
            **(extra or {}),
        }
    )
    assert isinstance(spec, dt.FlowSpec)
    return dt.Flow.from_spec(spec)


def _all_ways(flow: dt.Flow) -> list[Scene]:
    scenes = []
    for detail in ("full", "minimal"):
        for width in (None, 700):
            scene = flow.scene(layout="hpc-swimlanes", detail=detail, width=width)
            check_scene(scene, max_width=width)
            check_svg(flow.to_svg(layout="hpc-swimlanes", detail=detail, width=width))
            scenes.append(scene)
    return scenes


MIXED = [
    {"id": "raw", "storage": {"tier": "project"}},
    {"id": "loose", "dims": None},
    {"id": "step", "kind": "op", "inputs": ["raw", "loose"], "exec": {"job": "run"}},
    {"id": "mid", "inputs": ["step"]},
    {"id": "plain", "kind": "op", "inputs": ["mid"]},
    {"id": "out", "inputs": ["plain"], "storage": {"tier": "scratch"}},
]


def test_mixed_flow_has_the_storage_not_stated_lane() -> None:
    scenes = _all_ways(_flow(MIXED))
    scene = scenes[0]
    assert [k for k, _ in lane_boxes(scene)] == ["project", "compute", "scratch", "none"]
    stated = next(g for g in groups(scene, "lane") if g.data["lane"] == "none")
    assert " ".join(words(stated)).startswith("storage not")
    assert "stated" in " ".join(words(stated))
    assert "no execution stated" in all_words(scene)
    boxes = scene.node_boxes()
    assert inside(boxes["mid"], band(scene, "none"))
    assert inside(boxes["plain"], band(scene, "compute"))
    # reads from project, writes where no tier is stated: not a movement
    assert any("0 movements" in w for w in all_words(scene))


def test_three_tiers_sit_above_compute_in_a_fixed_order() -> None:
    nodes = [
        {"id": "a", "storage": {"tier": "archive"}},
        {"id": "b", "storage": {"tier": "home"}},
        {"id": "c", "storage": {"tier": "project"}},
        {"id": "run", "kind": "op", "inputs": ["a", "b", "c"], "exec": {}},
        {"id": "z", "inputs": ["run"], "storage": {"tier": "scratch"}},
    ]
    scene = _all_ways(_flow(nodes))[0]
    assert [k for k, _ in lane_boxes(scene)] == ["project", "home", "archive", "compute", "scratch"]
    assert any("3 movements" in w for w in all_words(scene))


def test_a_flow_without_stages_a_single_job_and_unknown_dims() -> None:
    nodes = [
        {"id": "a", "dims": None, "storage": {"tier": "home"}},
        {"id": "run", "kind": "op", "inputs": ["a"], "exec": {"array": {"over": "x"}}},
        {"id": "b", "inputs": ["run"]},
    ]
    scenes = _all_ways(_flow(nodes))
    assert "array ?" in all_words(scenes[0])
    one = _flow([{"id": "only", "kind": "op", "exec": {"job": "solo"}}])
    _all_ways(one)
    assert "solo" in all_words(one.scene(layout="hpc-swimlanes"))


def test_one_of_groups_get_a_frame_and_the_default_word() -> None:
    nodes = [
        {"id": "j1", "kind": "op", "exec": {"job": "one"}},
        {"id": "d", "inputs": ["j1"], "storage": {"tier": "scratch"}},
        {"id": "j2", "kind": "op", "inputs": ["d"], "exec": {"job": "two"}},
        {"id": "j3", "kind": "op", "inputs": ["d"], "exec": {"job": "three"}},
    ]
    groups_ = [
        {"id": "alt", "kind": "one_of", "label": "pick", "members": ["j2", "j3"], "default": "j2"}
    ]
    flow = _flow(nodes, {"groups": groups_})
    scene = _all_ways(flow)[0]
    frames = [g for g in groups(scene, "group") if g.data.get("kind") == "one_of"]
    assert len(frames) == 1
    assert "default" in all_words(scene)


def test_plain_control_edges_and_non_adjacent_dependencies_render() -> None:
    nodes = [
        {
            "id": f"j{i}",
            "kind": "op",
            "exec": {"job": f"job{i}", **({"array": {"range": "0-3"}} if i in (1, 3) else {})},
        }
        for i in range(1, 5)
    ]
    raw = _flow(nodes).to_dict()
    raw["edges"] = [
        {"source": "j1", "target": "j2", "kind": "control", "dependency": "afterany"},
        {"source": "j2", "target": "j3", "kind": "control"},
        {"source": "j1", "target": "j3", "kind": "control", "dependency": "aftercorr"},
        {"source": "j3", "target": "j4", "kind": "control", "dependency": "after"},
    ]
    spec = from_dict(raw)
    assert isinstance(spec, dt.FlowSpec)
    flow = dt.Flow.from_spec(spec)
    scenes = _all_ways(flow)
    texts = all_words(scenes[0])
    assert "afterany" in texts and "aftercorr" in texts
    boxes = scenes[0].node_boxes()
    for g in edge_groups(scenes[0]):
        for node, box in boxes.items():
            if node not in (g.data["source"], g.data["target"]):
                assert not box_hits(edge_paths(g), box)


def test_a_long_chain_wraps_and_still_renders() -> None:
    nodes: list[dict[str, Any]] = [{"id": "d0", "storage": {"tier": "project"}}]
    for i in range(1, 13):
        nodes.append({"id": f"j{i}", "kind": "op", "inputs": [f"d{i - 1}"], "exec": {}})
        tier = "scratch" if i % 3 else "home"
        nodes.append({"id": f"d{i}", "inputs": [f"j{i}"], "storage": {"tier": tier}})
    scenes = _all_ways(_flow(nodes))
    assert len({b.y for k, b in lane_boxes(scenes[1]) if k == "compute"}) > 1


# ---- R7 fixes after the critic review -------------------------------------------------------


def shared_corridors(scene: Scene) -> list[tuple[Any, ...]]:
    """Pairs of edges of different source and target that run side by side within 12 px."""
    edges = {(g.data["source"], g.data["target"]): edge_paths(g) for g in edge_groups(scene)}
    bad: list[tuple[Any, ...]] = []
    for (ka, pa), (kb, pb) in itertools.combinations(edges.items(), 2):
        for poly_a, poly_b in itertools.product(pa, pb):
            for (a0, a1), (b0, b1) in itertools.product(
                itertools.pairwise(poly_a), itertools.pairwise(poly_b)
            ):
                for along, across in ((0, 1), (1, 0)):
                    if abs(a0[across] - a1[across]) > 0.5 or abs(b0[across] - b1[across]) > 0.5:
                        continue
                    gap = abs(a0[across] - b0[across])
                    lo = max(min(a0[along], a1[along]), min(b0[along], b1[along]))
                    hi = min(max(a0[along], a1[along]), max(b0[along], b1[along]))
                    if gap <= 12 and hi - lo > 12:
                        bad.append((ka, kb, round(gap, 1), round(lo), round(hi)))
    return bad


def crossings(a: list[tuple[float, float]], b: list[tuple[float, float]]) -> int:
    """Number of places where two axis-parallel polylines cross at right angles."""
    count = 0
    for (a0, a1), (b0, b1) in itertools.product(itertools.pairwise(a), itertools.pairwise(b)):
        a_h, b_h = abs(a0[1] - a1[1]) < 0.5, abs(b0[1] - b1[1]) < 0.5
        if a_h == b_h:
            continue
        (h0, h1), (v0, v1) = ((a0, a1), (b0, b1)) if a_h else ((b0, b1), (a0, a1))
        if min(h0[0], h1[0]) < v0[0] < max(h0[0], h1[0]) and (
            min(v0[1], v1[1]) < h0[1] < max(v0[1], v1[1])
        ):
            count += 1
    return count


@pytest.mark.parametrize("runs", ["runs.json", "runs_failed.json"])
@pytest.mark.parametrize("detail", ["full", "minimal"])
@pytest.mark.parametrize("width", [None, 700])
def test_no_two_edges_share_a_corridor(runs: str, detail: str, width: int | None) -> None:
    flow = dt.load(SLURM / "spec.yaml")
    assert isinstance(flow, dt.Flow)
    scene = flow.bind_runs(SLURM / runs).scene(layout="hpc-swimlanes", detail=detail, width=width)
    assert shared_corridors(scene) == []


def test_the_triage_branch_has_its_own_column_to_the_right_of_surge() -> None:
    scene = slurm().scene(layout="hpc-swimlanes")
    boxes = scene.node_boxes()
    assert boxes["triage"].x >= boxes["surge"].x2
    assert boxes["post"].x >= boxes["triage"].x2
    assert abs(boxes["failed"].cx - boxes["triage"].cx) < 1
    assert boxes["triage"].y > boxes["post"].y  # below the main row
    paths = {(g.data["source"], g.data["target"]): edge_paths(g)[0] for g in edge_groups(scene)}
    after_ok = paths[("surge", "post")]
    for key in (("surge", "triage"), ("triage", "failed")):
        assert crossings(paths[key], after_ok) == 0, key
        assert min(x for x, _ in paths[key]) >= boxes["surge"].cx - 1, key
    assert min(x for x, _ in paths[("triage", "failed")]) >= boxes["triage"].x - 1


def test_a_data_edge_leaves_its_job_on_the_side_that_faces_the_data() -> None:
    for width in (None, 700):
        scene = slurm().scene(layout="hpc-swimlanes", width=width)
        boxes = scene.node_boxes()
        for g in edge_groups(scene):
            if "access" not in g.data or any(w.startswith("to ") for w in words(g)):
                continue  # a connector between blocks does not face its data
            write = g.data["access"] == "write"
            job, data = (g.data["source"], g.data["target"])[:: 1 if write else -1]
            x, y = edge_paths(g)[0][0]  # a data line starts at its job
            b, other = boxes[job], boxes[data]
            at_bottom, at_right = abs(y - b.y2) < 1, abs(x - b.x2) < 1
            at_left = abs(x - b.x) < 1
            at_top = abs(y - b.y) < 20 and not (at_left or at_right)
            where = (g.data, job, data)
            assert not (other.cy < b.cy - 1 and at_bottom), where
            assert not (other.cy > b.cy + 1 and at_top), where
            assert not (other.cx < b.cx - 1 and at_right), where
            assert not (other.cx > b.cx + 1 and at_left), where


MOVED = {
    ("tracks", "prep"),
    ("topo", "prep"),
    ("prep", "rundirs"),
    ("levels", "copy"),
    ("copy", "results"),
}


def heavy_edges(scene: Scene) -> set[tuple[str, str]]:
    out = set()
    for g in edge_groups(scene):
        if "access" not in g.data:
            continue
        widths = {i.style.stroke_width for i in g.children if isinstance(i, PathItem)}
        if max(widths) >= 1.8:
            out.add((g.data["source"], g.data["target"]))
    return out


@pytest.mark.parametrize("width", [None, 700])
def test_only_the_edges_of_a_movement_are_heavy(width: int | None) -> None:
    scene = slurm().scene(layout="hpc-swimlanes", width=width)
    assert heavy_edges(scene) == MOVED
    for g in edge_groups(scene):
        if "access" in g.data:
            circles = [i for i in g.children if isinstance(i, Circle)]
            assert len(circles) == 1  # an open dot on the data node, no arrow head
            assert not any(isinstance(i, Polygon) for i in g.children)
    labels = [w for g in edge_groups(scene) for w in words(g) if "→" in w]
    assert sorted(labels) == ["project → scratch", "scratch → project"]
    assert any("2 movements" in w for w in all_words(scene))


def test_reads_are_solid_and_writes_are_dashed() -> None:
    scene = slurm().scene(layout="hpc-swimlanes")
    for g in edge_groups(scene):
        if "access" in g.data:
            line = next(i for i in g.children if isinstance(i, PathItem))
            assert (line.style.dash is not None) == (g.data["access"] == "write"), g.data


NO_MOVE: list[dict[str, Any]] = [
    {"id": "src", "storage": {"tier": "scratch"}},
    {"id": "step", "kind": "op", "inputs": ["src"], "exec": {"job": "run"}},
    {"id": "out", "inputs": ["step"], "storage": {"tier": "scratch"}},
]


def test_the_key_states_the_rule_and_lists_only_what_is_drawn() -> None:
    scene = slurm().scene(layout="hpc-swimlanes")
    key = [w for g in groups(scene, "legend") for w in words(g)]
    assert "Heavy line: a job moves data from one storage tier to another." in key
    assert "reads data" in key and "writes data" in key
    for absent in ("container", "scratch", "project", "movement between tiers"):
        assert absent not in key
    for present in ("job", "job array", "afterok", "afternotok"):
        assert present in key
    quiet = _flow(NO_MOVE).scene(layout="hpc-swimlanes")
    assert not any("Heavy line" in w for g in groups(quiet, "legend") for w in words(g))


def test_a_job_inside_one_tier_or_from_nothing_is_not_a_movement() -> None:
    nodes: list[dict[str, Any]] = [
        *NO_MOVE,
        {"id": "gen", "kind": "op", "exec": {"job": "gen"}},
        {"id": "made", "inputs": ["gen"], "storage": {"tier": "scratch"}},
    ]
    scene = _all_ways(_flow(nodes))[0]
    assert heavy_edges(scene) == set()
    assert any("0 movements" in w for w in all_words(scene))
    assert not any("→" in w for w in all_words(scene))


def test_three_tiers_three_movements_are_three_labelled_paths() -> None:
    nodes: list[dict[str, Any]] = [
        {"id": "a", "storage": {"tier": "project"}},
        {"id": "j1", "kind": "op", "inputs": ["a"], "exec": {"job": "one"}},
        {"id": "b", "inputs": ["j1"], "storage": {"tier": "scratch"}},
        {"id": "j2", "kind": "op", "inputs": ["b"], "exec": {"job": "two"}},
        {"id": "c", "inputs": ["j2"], "storage": {"tier": "home"}},
        {"id": "j3", "kind": "op", "inputs": ["c"], "exec": {"job": "three"}},
        {"id": "d", "inputs": ["j3"], "storage": {"tier": "archive"}},
        {"id": "j4", "kind": "op", "inputs": ["b"], "exec": {"job": "four"}},
        {"id": "e", "inputs": ["j4"], "storage": {"tier": "scratch"}},
    ]
    for scene in _all_ways(_flow(nodes)):
        labels = sorted(w for g in edge_groups(scene) for w in words(g) if "→" in w)
        assert labels == ["home → archive", "project → scratch", "scratch → home"]
        assert any("3 movements" in w for w in all_words(scene))
        # j4 reads and writes scratch: its lines stay thin
        assert heavy_edges(scene) == {
            ("a", "j1"),
            ("j1", "b"),
            ("b", "j2"),
            ("j2", "c"),
            ("c", "j3"),
            ("j3", "d"),
        }


def bracket_rows(scene: Scene) -> list[tuple[float, float, float]]:
    """(y, x0, x1) of every stage bracket."""
    out = []
    for g in groups(scene, "stage-tag"):
        for item in g.children:
            if isinstance(item, PathItem):
                nums = [float(v) for v in re.findall(r"-?\d+\.?\d*", item.d)]
                xs, ys = nums[0::2], nums[1::2]
                out.append((min(ys), min(xs), max(xs)))
    return sorted(out)


def test_stage_brackets_cover_only_their_nodes_and_never_overlap() -> None:
    for width in (None, 700):
        scene = slurm().scene(layout="hpc-swimlanes", width=width)
        rows = bracket_rows(scene)
        for (y0, a0, a1), (y1, b0, b1) in itertools.combinations(rows, 2):
            if abs(y0 - y1) < 1:
                assert a1 <= b0 + 0.5 or b1 <= a0 + 0.5, "brackets of one row overlap"
    scene = slurm().scene(layout="hpc-swimlanes")
    boxes = scene.node_boxes()
    texts = all_words(scene)
    for title in ("Inputs", "Prepare", "Simulate", "Reduce", "Publish"):
        assert any(t.endswith(title) for t in texts), title
    rows = bracket_rows(scene)
    simulate = next(r for r in rows if abs(r[1] - boxes["surge"].x) < 3)
    assert abs(simulate[2] - boxes["failed"].x2) < 3  # surge to the branch column only
    reduce_ = next(r for r in rows if abs(r[1] - boxes["post"].x) < 3)
    assert abs(reduce_[2] - boxes["levels"].x2) < 3 and reduce_[1] > simulate[2]


def test_interleaved_stages_stack_on_two_rows() -> None:
    nodes: list[dict[str, Any]] = [
        {"id": f"j{i}", "kind": "op", "exec": {"job": f"job{i}"}} for i in range(1, 5)
    ]
    raw = _flow(nodes).to_dict()
    raw["edges"] = [
        {"source": f"j{i}", "target": f"j{i + 1}", "kind": "control", "dependency": "afterok"}
        for i in range(1, 4)
    ]
    raw["groups"] = [
        {"id": "s1", "kind": "stage", "label": "First", "members": ["j1", "j3"], "tag": "1"},
        {"id": "s2", "kind": "stage", "label": "Second", "members": ["j2", "j4"], "tag": "2"},
    ]
    spec = from_dict(raw)
    assert isinstance(spec, dt.FlowSpec)
    scene = _all_ways(dt.Flow.from_spec(spec))[0]
    rows = bracket_rows(scene)
    assert len(rows) == 2 and abs(rows[0][0] - rows[1][0]) > 10
    assert "1  First" in all_words(scene) and "2  Second" in all_words(scene)


def test_lane_notes_name_the_node_they_come_from() -> None:
    scene = slurm().scene(layout="hpc-swimlanes")
    lanes = {g.data["lane"]: " ".join(words(g)) for g in groups(scene, "lane")}
    assert "kept (Results)" in lanes["project"]
    assert "not kept, site policy, synthetic (Run directories)" in lanes["scratch"]


def test_a_lane_prints_at_most_two_notes_then_a_count() -> None:
    nodes: list[dict[str, Any]] = [{"id": "job", "kind": "op", "exec": {"job": "j"}}]
    for i, keep in enumerate(("kept", "purged after 30 days", "archived yearly")):
        nodes.append(
            {"id": f"d{i}", "inputs": ["job"], "storage": {"tier": "scratch", "retention": keep}}
        )
    scene = _all_ways(_flow(nodes))[0]
    lane = next(g for g in groups(scene, "lane") if g.data["lane"] == "scratch")
    note = " ".join(words(lane))
    assert "kept (" in note and "purged after 30 days (" in note
    assert "archived yearly" not in note and "+1" in note


def test_wrapped_text_keeps_numbers_with_units_and_file_names_whole() -> None:
    for runs in (False, True):
        for width in (None, 700):
            lines = all_words(slurm(runs=runs).scene(layout="hpc-swimlanes", width=width))
            for line in lines:
                assert not line.endswith(("storm_", "failed.", "results/peaks."))
            for lone in ("min", "s", "txt", "nc", "h", "NNN", "tasks"):
                assert lone not in lines, lone
            for first, second in itertools.pairwise(lines):
                number_then_unit = re.search(r"\d$", first) and re.match(r"^(min|s|h)\b", second)
                assert not number_then_unit, (first, second)


def test_minimal_keeps_the_unknown_size_marks_on_chips() -> None:
    scene = slurm(runs=True).scene(layout="hpc-swimlanes", detail="minimal")
    texts = all_words(scene)
    for chip in ("x ?", "y ?", "time ?", "failed_storm ?"):
        assert chip in texts, chip
    assert "storm" in texts and "storm 200" not in texts  # known sizes stay out of minimal
    dashed = sum(
        1
        for g in groups(scene, "node")
        for r in g.children
        if isinstance(r, Rect) and r.style.dash is not None
    )
    assert dashed >= 5
    # only the badge of the title block and the caveat of the spec speak of run records
    saying = [w for w in texts if "run record" in w]
    assert len(saying) == 2 and any(w.startswith("CONCEPT") for w in saying)
    assert not any(w.startswith("synthetic run") for w in texts)


def _distance_to_segment(
    p: tuple[float, float], a: tuple[float, float], b: tuple[float, float]
) -> float:
    (px, py), (ax, ay), (bx, by) = p, a, b
    dx, dy = bx - ax, by - ay
    length = dx * dx + dy * dy
    t = 0.0 if length == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / length))
    return float(((px - (ax + t * dx)) ** 2 + (py - (ay + t * dy)) ** 2) ** 0.5)


def test_a_dependency_word_stays_at_its_line_at_700_px() -> None:
    scene = slurm().scene(layout="hpc-swimlanes", width=700)
    for item, dx, dy in scene.walk():
        if not (isinstance(item, Group) and item.role == "edge"):
            continue
        paths = edge_paths(item)
        for text, box in Scene(children=[item]).texts():
            if not text.plain.startswith("after"):
                continue
            sample = [
                (box.x + dx + box.w * u, box.y + dy + box.h * v)
                for u in (0.0, 0.5, 1.0)
                for v in (0.0, 0.5, 1.0)
            ]
            near = min(
                _distance_to_segment(p, a, b)
                for p in sample
                for path in paths
                for a, b in itertools.pairwise(path)
            )
            assert near <= 10, (item.data, text.plain, near)


NAMES = {
    "post": "post",
    "triage": "triage",
    "surge": "surge",
    "aggregate": "aggregate",
    "series": "Gauge series",
    "peaks": "Peak surge",
}


def test_connectors_between_blocks_are_labelled_at_both_ends() -> None:
    scene = slurm().scene(layout="hpc-swimlanes", width=700)
    cross = []
    for g in edge_groups(scene):
        ws = words(g)
        out = [w for w in ws if w.startswith("to ")]
        back = [w for w in ws if w.startswith("from ")]
        assert bool(out) == bool(back), (g.data, ws)
        if out:
            cross.append((g.data["source"], g.data["target"]))
            assert out == [f"to {NAMES[g.data['target']]}"], ws
            assert back == [f"from {NAMES[g.data['source']]}"], ws
    assert len(cross) == 5
    natural = slurm().scene(layout="hpc-swimlanes")
    assert not any(w.startswith(("to ", "from ")) for g in edge_groups(natural) for w in words(g))


def test_dependency_meaning_is_printed_in_full_and_not_in_minimal() -> None:
    full = all_words(slurm().scene(layout="hpc-swimlanes"))
    assert "all tasks must end with exit code 0" in full
    scene = slurm().scene(layout="hpc-swimlanes", detail="minimal")
    on_edges = [w for g in edge_groups(scene) for w in words(g)]
    assert not any("exit code" in w or "if any task" in w for w in on_edges)


def test_failed_runs_show_counts_per_state_and_pending_jobs() -> None:
    flow = dt.load(SLURM / "spec.yaml")
    assert isinstance(flow, dt.Flow)
    scene = flow.bind_runs(SLURM / "runs_failed.json").scene(layout="hpc-swimlanes")
    nodes = {g.node: " ".join(words(g)) for g in groups(scene, "node")}
    assert "194 completed, 3 failed, 2 timeout, 1 out of memory" in nodes["surge"]
    for job in ("post", "aggregate", "copy"):
        assert "pending (did not start)" in nodes[job]
