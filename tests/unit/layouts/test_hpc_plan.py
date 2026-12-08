"""The hpc-plan layout: jobs top to bottom, typed dependencies, data and tiers beside them."""

from __future__ import annotations

import itertools
import math
import re
from pathlib import Path
from typing import Any

import pytest

import okasa as dt
from okasa.scene import Group, Scene
from okasa.scene.parts import gap_block_height
from okasa.scene.primitives import Path as ScenePath
from okasa.scene.primitives import Rect, Text
from okasa.scene.text import text_width
from okasa.spec import from_dict
from okasa.testing import check_scene, check_svg

ROOT = Path(__file__).resolve().parents[3]
SLURM = ROOT / "tests" / "fixtures" / "flows" / "surge_array.synthetic"
JOBS = ["prep", "surge", "post", "aggregate", "copy", "triage"]
DATA = ["tracks", "topo", "rundirs", "series", "peaks", "levels", "results", "failed"]


def slurm(runs: bool = False) -> dt.Flow:
    flow = dt.load(SLURM / "spec.yaml")
    assert isinstance(flow, dt.Flow)
    return flow.bind_runs(SLURM / "runs.json") if runs else flow


def groups(scene: Scene, role: str) -> list[Group]:
    return [i for i, _, _ in scene.walk() if isinstance(i, Group) and i.role == role]


def words(group: Group) -> list[str]:
    return [t.plain for t, _ in Scene(children=[group]).texts()]


def node_group(scene: Scene, node_id: str) -> Group:
    found = [g for g in groups(scene, "node") if g.node == node_id]
    assert len(found) == 1, node_id
    return found[0]


def all_words(scene: Scene) -> list[str]:
    return [t.plain for t, _ in scene.texts()]


@pytest.mark.parametrize("theme", ["light", "dark", "print"])
@pytest.mark.parametrize("detail", ["full", "minimal"])
@pytest.mark.parametrize("width", [None, 700])
@pytest.mark.parametrize("direction", ["lr", "tb"])
def test_renders_cleanly(theme: str, detail: str, width: int | None, direction: str) -> None:
    flow = slurm(runs=True)
    opts: dict[str, Any] = {"direction": direction, "detail": detail, "theme": theme}
    scene = flow.scene(layout="hpc-plan", width=width, **opts)
    check_scene(scene, max_width=width)
    check_svg(flow.to_svg(layout="hpc-plan", width=width, **opts))
    assert scene.meta["layout"] == "hpc-plan"


def test_natural_width_stays_moderate() -> None:
    assert slurm(runs=True).scene(layout="hpc-plan", direction="tb").width <= 1400


def test_every_operation_and_data_node_is_drawn() -> None:
    scene = slurm().scene(layout="hpc-plan", direction="tb")
    drawn = {g.node for g in groups(scene, "node")}
    assert drawn == set(JOBS + DATA)


def test_jobs_run_top_to_bottom_in_dependency_order() -> None:
    boxes = slurm().scene(layout="hpc-plan", direction="tb").node_boxes()
    order = ["prep", "surge", "post", "aggregate", "copy"]
    ys = [boxes[j].y for j in order]
    assert ys == sorted(ys) and len(set(ys)) == 5
    assert len({round(boxes[j].cx) for j in order}) == 1  # one vertical line


def test_triage_has_a_job_column_between_the_main_jobs_and_the_data() -> None:
    boxes = slurm().scene(layout="hpc-plan", direction="tb").node_boxes()
    main = boxes["surge"]
    assert boxes["triage"].x >= main.x2 + 100  # not in the column of the main line
    for d in DATA:
        assert boxes[d].x >= boxes["triage"].x2 + 40  # and no job sits among the cylinders
    assert len({round(boxes[d].x) for d in DATA}) == 1


def test_array_shows_text_counts_and_the_dimension_chip() -> None:
    scene = slurm().scene(layout="hpc-plan", direction="tb")
    text = words(node_group(scene, "surge"))
    assert "array 0-199 %20" in text
    assert "200 tasks, 20 at a time" in text
    assert "storm 200" in text
    assert any("apptainer" in w and "solver.sif" in w for w in text)
    assert "checkpoint" in text


def test_array_has_three_strokes_in_each_fan_mark() -> None:
    from okasa.scene import Line

    group = node_group(slurm().scene(layout="hpc-plan", direction="tb"), "surge")
    fans = [i for i in group.children if isinstance(i, Line) and i.style.stroke_width == 1.25]
    assert len(fans) == 6


def test_dependency_words_name_source_and_target() -> None:
    scene = slurm().scene(layout="hpc-plan", direction="tb")
    seen: dict[str, list[tuple[str, str]]] = {}
    for g in groups(scene, "edge"):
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


def _data_groups(scene: Scene) -> list[Group]:
    return [g for g in groups(scene, "edge") if g.data.get("access")]


def test_data_lines_are_thin_light_and_end_in_an_open_dot() -> None:
    from okasa.scene import Circle, Polygon
    from okasa.scene import Path as PathItem

    scene = slurm().scene(layout="hpc-plan", direction="tb")
    data_edges = _data_groups(scene)
    assert len(data_edges) == 12
    assert {g.data["access"] for g in data_edges} == {"read", "write"}
    for g in data_edges:
        paths = [i for i in g.children if isinstance(i, PathItem)]
        dots = [i for i in g.children if isinstance(i, Circle)]
        assert len(paths) == 1 and paths[0].style.stroke_width <= 1.0
        assert len(dots) == 1 and dots[0].style.fill is not None  # open: the card shows inside
        assert not [i for i in g.children if isinstance(i, Polygon)]  # no arrow head
        node = g.data["source"] if g.data["source"] in DATA else g.data["target"]
        box = scene.node_boxes()[node]
        assert box.x - 1 <= dots[0].cx <= box.x2 + 1  # the dot sits on the data node
        assert (paths[0].style.dash is not None) == (g.data["access"] == "write")


def test_data_lines_differ_from_dependencies_in_shape() -> None:
    from okasa.scene import Polygon

    scene = slurm().scene(layout="hpc-plan", direction="tb")
    deps = [g for g in groups(scene, "edge") if not g.data.get("access")]
    assert len(deps) == 5
    for g in deps:
        assert [i for i in g.children if isinstance(i, Polygon)]  # a filled arrow head
        assert any(w.startswith("after") for w in words(g))


def test_data_words_only_where_lines_run_together_or_are_long() -> None:
    scene = slurm().scene(layout="hpc-plan", direction="tb")
    labelled = [g for g in _data_groups(scene) if words(g)]
    assert labelled and all(words(g) in (["read"], ["write"]) for g in labelled)
    both = {g.data["target"] for g in labelled if g.data["access"] == "write"} & {
        g.data["source"] for g in labelled if g.data["access"] == "read"
    }
    assert {"rundirs", "series", "peaks", "levels"} <= both  # written and read at one node
    short = [g for g in _data_groups(scene) if g.data["source"] == "triage"]
    assert short and not words(short[0])


def test_the_key_lists_both_data_lines() -> None:
    legend = groups(slurm().scene(layout="hpc-plan", direction="tb"), "legend")[0]
    assert "reads data" in words(legend) and "writes data" in words(legend)
    hidden = slurm().scene(layout="hpc-plan", direction="tb", data="hide")
    assert "reads data" not in all_words(hidden)


def _vertical_runs(group: Group) -> list[tuple[float, float, float]]:
    import re

    from okasa.scene import Path as PathItem

    out: list[tuple[float, float, float]] = []
    for item in group.children:
        if isinstance(item, PathItem):
            nums = [float(n) for n in re.findall(r"-?\d+(?:\.\d+)?", item.d)]
            pts = list(zip(nums[0::2], nums[1::2], strict=False))
            for (x0, y0), (x1, y1) in itertools.pairwise(pts):
                if abs(x0 - x1) < 0.5 and abs(y1 - y0) > 10:
                    out.append((x0, min(y0, y1), max(y0, y1)))
    return out


@pytest.mark.parametrize("width", [None, 700])
def test_data_and_dependency_lines_keep_24_px_apart_where_they_run_in_parallel(
    width: int | None,
) -> None:
    scene = slurm().scene(layout="hpc-plan", direction="tb", width=width)
    deps = [r for g in groups(scene, "edge") if not g.data.get("access") for r in _vertical_runs(g)]
    data = [r for g in _data_groups(scene) for r in _vertical_runs(g)]
    assert deps and data
    for dx, d0, d1 in deps:
        for x, y0, y1 in data:
            if min(d1, y1) - max(d0, y0) > 10:  # they run side by side
                assert abs(dx - x) >= 24.0, (dx, x)


def test_tiers_sit_on_their_data_nodes() -> None:
    scene = slurm().scene(layout="hpc-plan", direction="tb")
    for node, tier in (("tracks", "project"), ("rundirs", "scratch"), ("results", "project")):
        assert tier in words(node_group(scene, node))
    assert "/project/surge/results" in words(node_group(scene, "results"))
    assert "kept" in words(node_group(scene, "results"))


def test_minimal_keeps_names_and_drops_detail() -> None:
    full = all_words(slurm().scene(layout="hpc-plan", direction="tb", detail="full"))
    minimal = all_words(slurm().scene(layout="hpc-plan", direction="tb", detail="minimal"))
    assert len(" ".join(minimal)) < len(" ".join(full))
    joined = " | ".join(minimal)
    for needle in (
        "surge",
        "array 0-199 %20",
        "storm",
        "afterok",
        "afternotok",
        "scratch",
        "project",
    ):
        assert needle in joined
    for name in ("Synthetic storm tracks", "Gauge series", "Peak surge"):
        assert name in minimal
    for forbidden in ("python", "apptainer", "/project", "$SCRATCH", "16G", "12:00:00", "8 cpu"):
        assert forbidden not in joined
    assert "Execution plan. Describes how the steps run. Nothing is submitted." in minimal


def test_full_shows_commands_resources_paths_and_notes() -> None:
    scene = slurm().scene(layout="hpc-plan", direction="tb")
    joined = " | ".join(all_words(scene))
    for needle in (
        "python make_rundirs.py",
        "16G",
        "12:00:00",
        "8 cpu",
        "$SCRATCH/surge/storm_NNN",
    ):
        assert needle in joined
    assert "bind $SCRATCH/surge:/work" in joined


def test_runs_make_a_quiet_line_on_the_jobs_that_have_records() -> None:
    with_runs = slurm(runs=True).scene(layout="hpc-plan", direction="tb")
    marked = [
        j
        for j in JOBS
        if any(w.startswith("synthetic run:") for w in words(node_group(with_runs, j)))
    ]
    assert sorted(marked) == sorted(JOBS)
    surge = [w for w in words(node_group(with_runs, "surge")) if w.startswith("synthetic run:")]
    assert surge == ["synthetic run: 200 of 200 completed, median 1:02:30"]
    assert not any(
        w.startswith("synthetic run")
        for w in all_words(slurm().scene(layout="hpc-plan", direction="tb"))
    )
    outside = [w for g in groups(with_runs, "node") for w in words(g) if "synthetic run" in w]
    assert len(outside) == 6


def test_data_hide_draws_jobs_and_dependencies_only() -> None:
    scene = slurm().scene(layout="hpc-plan", direction="tb", data="hide")
    assert {g.node for g in groups(scene, "node")} == set(JOBS)
    assert all(g.data["source"] in JOBS and g.data["target"] in JOBS for g in groups(scene, "edge"))
    check_scene(scene)


def test_options_are_validated() -> None:
    with pytest.raises(ValueError, match="data must be"):
        slurm().scene(layout="hpc-plan", direction="tb", data="below")
    with pytest.raises(ValueError, match="no option 'bogus'"):
        slurm().scene(layout="hpc-plan", direction="tb", bogus=1)


def test_legend_option() -> None:
    assert "Key" in all_words(slurm().scene(layout="hpc-plan", direction="tb"))
    assert "Key" not in all_words(slurm().scene(layout="hpc-plan", direction="tb", legend=False))


def test_a_flow_without_execution_is_refused_with_advice(aggregation: dt.Flow) -> None:
    with pytest.raises(ValueError, match="Add `exec:`"):
        aggregation.to_svg(layout="hpc-plan", direction="tb")


def test_deterministic() -> None:
    a = slurm(runs=True).to_svg(layout="hpc-plan", direction="tb")
    b = slurm(runs=True).to_svg(layout="hpc-plan", direction="tb")
    assert a == b


def _flow(nodes: list[dict[str, Any]], groups_: list[dict[str, Any]] | None = None) -> dt.Flow:
    spec = from_dict(
        {
            "id": "mini",
            "title": "Mini (synthetic)",
            "dimensions": {"x": {}},
            "nodes": nodes,
            "groups": groups_ or [],
        }
    )
    assert isinstance(spec, dt.FlowSpec)
    return dt.Flow.from_spec(spec)


def test_a_flow_without_stages_and_unknown_dims() -> None:
    flow = _flow(
        [
            {"id": "a", "dims": None, "storage": {"tier": "home"}},
            {"id": "run", "kind": "op", "inputs": ["a"], "exec": {"array": {"over": "x"}}},
            {"id": "b", "inputs": ["run"]},
        ]
    )
    for detail in ("full", "minimal"):
        for width in (None, 700):
            scene = flow.scene(layout="hpc-plan", direction="tb", detail=detail, width=width)
            check_scene(scene)
    assert "array ?" in all_words(flow.scene(layout="hpc-plan", direction="tb"))


def test_a_single_job_and_storage_only_flows() -> None:
    one = _flow([{"id": "only", "kind": "op", "exec": {"job": "solo"}}])
    check_scene(one.scene(layout="hpc-plan", direction="tb"))
    assert "solo" in all_words(one.scene(layout="hpc-plan", direction="tb"))
    stores = _flow([{"id": "d", "storage": {"tier": "archive"}}, {"id": "e", "kind": "op"}])
    scene = stores.scene(layout="hpc-plan", direction="tb")
    check_scene(scene)
    assert "no execution stated" in all_words(scene)


def test_non_adjacent_and_plain_control_edges_and_one_of_groups() -> None:
    nodes = [
        {"id": "j1", "kind": "op", "exec": {"job": "one", "array": {"range": "0-3"}}},
        {"id": "j2", "kind": "op", "exec": {"job": "two"}},
        {
            "id": "j3",
            "kind": "op",
            "exec": {"job": "three", "singleton": True, "array": {"range": "0-3"}},
        },
        {"id": "j4", "kind": "op", "exec": {"job": "four"}},
    ]
    raw = _flow(nodes).to_dict()
    raw["edges"] = [
        {"source": "j1", "target": "j2", "kind": "control", "dependency": "afterany"},
        {"source": "j2", "target": "j3", "kind": "control"},
        {"source": "j1", "target": "j3", "kind": "control", "dependency": "aftercorr"},
        {"source": "j3", "target": "j4", "kind": "control", "dependency": "after"},
    ]
    raw["groups"] = [
        {"id": "alt", "kind": "one_of", "label": "pick", "members": ["j2", "j3"], "default": "j2"}
    ]
    spec = from_dict(raw)
    assert isinstance(spec, dt.FlowSpec)
    flow = dt.Flow.from_spec(spec)
    for width in (None, 700):
        scene = flow.scene(layout="hpc-plan", direction="tb", width=width)
        check_scene(scene)
    words_ = all_words(flow.scene(layout="hpc-plan", direction="tb"))
    assert "default" in words_ and "afterany" in words_ and "aftercorr" in words_
    assert "three · singleton" in words_


def test_a_job_card_prints_the_notes_of_its_node_in_full_detail() -> None:
    scene = slurm().scene(layout="hpc-plan", direction="tb")
    triage = " ".join(words(node_group(scene, "triage")))
    assert "Runs only when the array failed (afternotok)." in triage
    surge = " ".join(words(node_group(scene, "surge")))
    assert "Each task reads" in surge and "SLURM_ARRAY_TASK_ID" in surge


def test_minimal_says_that_triage_runs_only_on_failure() -> None:
    scene = slurm().scene(layout="hpc-plan", direction="tb", detail="minimal")
    assert "runs only on failure" in words(node_group(scene, "triage"))
    assert "runs only on failure" not in words(node_group(scene, "surge"))
    full = slurm().scene(layout="hpc-plan", direction="tb")
    assert "runs only on failure" not in words(node_group(full, "triage"))


def _edge_words(scene: Scene, source: str, target: str) -> list[str]:
    found = [
        g for g in groups(scene, "edge") if (g.data["source"], g.data["target"]) == (source, target)
    ]
    assert len(found) == 1
    return words(found[0])


def test_the_edge_says_what_its_word_means_for_an_array_or_a_plain_job() -> None:
    scene = slurm().scene(layout="hpc-plan", direction="tb")
    array_rule = "all tasks must end with exit code 0"
    assert " ".join(_edge_words(scene, "surge", "post")).replace("  ", " ").startswith("afterok")
    assert array_rule.split()[0] in " ".join(_edge_words(scene, "surge", "post"))
    assert "if any task failed" in _edge_words(scene, "surge", "triage")
    plain = " ".join(_edge_words(scene, "post", "aggregate"))
    assert "afterok" in plain and "after it ended with" in plain
    assert "tasks" not in plain
    minimal = slurm().scene(layout="hpc-plan", direction="tb", detail="minimal")
    assert _edge_words(minimal, "surge", "post") == ["afterok"]
    assert _edge_words(minimal, "post", "aggregate") == ["afterok"]


def test_the_first_job_starts_at_the_top_and_inputs_sit_beside_it() -> None:
    flow = slurm()
    boxes = flow.scene(layout="hpc-plan", direction="tb").node_boxes()
    prep = boxes["prep"]
    assert abs(boxes["tracks"].y - prep.y) < 1.0  # inputs start at the top of the first reader
    # no empty band above the first job: the title block and the INCOMPLETE block
    assert prep.y < 130 + gap_block_height(flow.model(), 1000.0)
    for stage_job, store in (("surge", "rundirs"),):
        assert boxes[store].y < boxes[stage_job].y  # rundirs is written by prep, in its row


def test_stage_headings_span_only_their_own_rows() -> None:
    scene = slurm().scene(layout="hpc-plan", direction="tb")
    boxes = scene.node_boxes()
    rules = [
        (i.y1, i.y2)
        for i, _, _ in scene.walk()
        if hasattr(i, "x1")
        and hasattr(i, "y2")
        and getattr(i, "x1", 0) == getattr(i, "x2", 1)
        and i.x1 < 150
        and i.y2 - i.y1 > 50
    ]
    assert len(rules) == 5
    inputs = next(r for r in rules if abs(r[0] - boxes["tracks"].y) < 1)
    assert abs(inputs[1] - boxes["topo"].y2) < 1  # Inputs ends at its last data node
    reduce_ = next(r for r in rules if abs(r[0] - boxes["post"].y) < 1)
    assert abs(reduce_[1] - boxes["levels"].y2) < 1


def test_long_tokens_never_break_inside_a_name() -> None:
    from okasa.scene.execparts import wrap_tokens

    lines = wrap_tokens(
        "sacct -j $ARRAY_JOB -X -n -P --state=FAILED,TIMEOUT,OUT_OF_MEMORY,NODE_FAIL --format=x",
        260.0,
        11.0,
        "mono",
    )
    joined = "\n".join(lines)
    assert "OUT_OF_MEMORY" in joined and "NODE_FAIL" in joined
    assert not any(line.endswith("OUT_OF_") for line in lines)
    for line in lines:
        assert line.strip() == line
    path = wrap_tokens("$SCRATCH/surge/results/return_levels.nc", 150.0, 11.0, "mono")
    assert all(not ln.endswith("return_") for ln in path)
    assert "".join(path) == "$SCRATCH/surge/results/return_levels.nc"
    assert wrap_tokens("make .output", 70.0, 11.0, "mono") == ["make", ".output"]


def test_the_keys_list_only_what_is_drawn() -> None:
    minimal = slurm().scene(layout="hpc-plan", direction="tb", detail="minimal")
    key = " ".join(all_words(minimal))
    assert "container" not in key and "job array" in key
    legend_words = all_words(minimal)
    for role in ("spatial", "target", "time", "ensemble", "statistic"):
        # a role the spec does not state is keyed as inferred: "spatial, inferred"
        assert any(w == role or w == f"{role}, inferred" for w in legend_words), role
    full = all_words(slurm().scene(layout="hpc-plan", direction="tb"))
    assert "container" in full and "statistic" in full


def test_the_run_line_counts_every_state_and_says_when_a_job_did_not_start() -> None:
    flow = slurm().bind_runs(SLURM / "runs_failed.json")
    scene = flow.scene(layout="hpc-plan", direction="tb")
    surge = " ".join(words(node_group(scene, "surge")))
    assert "synthetic run: 194 completed, 3 failed, 2 timeout, 1 out of memory, median" in surge
    post = [w for w in words(node_group(scene, "post")) if w.startswith("synthetic run:")]
    assert post == ["synthetic run: pending (did not start)"]
    check_scene(scene)
    for detail in ("full", "minimal"):
        for width in (None, 700):
            check_scene(
                flow.scene(layout="hpc-plan", direction="tb", detail=detail, width=width),
                max_width=width,
            )


def _tier_marks(group: Group) -> tuple[bool, bool]:
    """Return (pinched body, heavy band) found in the primitives of a node group."""
    paths = [i for i, _, _ in Scene(children=[group]).walk() if isinstance(i, ScenePath)]
    pinched = any("Q" in p.d for p in paths)
    band = any(p.style.stroke_width >= 2.0 and p.style.fill is None for p in paths)
    return pinched, band


@pytest.mark.parametrize("width", [None, 700])
def test_every_storage_node_carries_its_tier_mark(width: int | None) -> None:
    flow = slurm()
    scene = flow.scene(layout="hpc-plan", direction="tb", width=width)
    tiers = {n.id: n.storage.tier for n in flow.spec.nodes if getattr(n, "storage", None)}
    assert {"scratch", "project"} <= set(tiers.values())
    for nid, tier in tiers.items():
        pinched, band = _tier_marks(node_group(scene, nid))
        assert (pinched, band) == (tier == "scratch", tier == "project"), nid


def test_swimlanes_draws_the_same_tier_marks() -> None:
    flow = slurm()
    scene = flow.scene(layout="hpc-swimlanes")
    tiers = {n.id: n.storage.tier for n in flow.spec.nodes if getattr(n, "storage", None)}
    for nid, tier in tiers.items():
        pinched, band = _tier_marks(node_group(scene, nid))
        assert (pinched, band) == (tier == "scratch", tier == "project"), nid


def _points(d: str) -> list[tuple[float, float]]:
    nums = [float(n) for n in re.findall(r"-?\d+\.?\d*", d)]
    return list(zip(nums[0::2], nums[1::2], strict=False))


def _dist_to(pts: list[tuple[float, float]], p: tuple[float, float]) -> float:
    best = 1e9
    for (ax, ay), (bx, by) in itertools.pairwise(pts):
        dx, dy = bx - ax, by - ay
        t = (
            0.0
            if dx == dy == 0
            else max(0.0, min(1.0, ((p[0] - ax) * dx + (p[1] - ay) * dy) / (dx * dx + dy * dy)))
        )
        best = min(best, math.hypot(p[0] - ax - t * dx, p[1] - ay - t * dy))
    return best


@pytest.mark.parametrize("detail", ["full", "minimal"])
@pytest.mark.parametrize("width", [None, 700])
@pytest.mark.parametrize("failed", [False, True])
def test_afternotok_mark_and_word_sit_on_the_red_line(
    width: int | None, detail: str, failed: bool
) -> None:
    flow = slurm()
    flow = flow.bind_runs(SLURM / ("runs_failed.json" if failed else "runs.json"))
    scene = flow.scene(layout="hpc-plan", direction="tb", width=width, detail=detail)
    edge = next(
        g
        for g in groups(scene, "edge")
        if (g.data["source"], g.data["target"]) == ("surge", "triage")
    )
    prims = [i for i, _, _ in Scene(children=[edge]).walk()]
    red = next(p for p in prims if isinstance(p, ScenePath) and p.style.stroke_width == 4.2)
    line = _points(red.d)
    mark = next(p for p in prims if isinstance(p, Rect) and abs(p.w - 10.0) < 0.1)
    word = next(p for p in prims if isinstance(p, Text) and p.plain == "afternotok")
    mc = (mark.x + mark.w / 2, mark.y + mark.h / 2)
    wc = (word.x + text_width("afternotok", word.size, "mono") / 2, word.y - word.size * 0.36 + 0.0)
    assert _dist_to(line, mc) <= 6.0
    assert _dist_to(line, wc) <= 9.0
    for g in groups(scene, "edge"):
        if "access" not in g.data:
            continue
        for p in [i for i, _, _ in Scene(children=[g]).walk() if isinstance(i, ScenePath)]:
            data = _points(p.d)
            if len(data) < 2:
                continue
            for q in (mc, wc):
                dense = [
                    (ax + (bx - ax) * k / 20, ay + (by - ay) * k / 20)
                    for (ax, ay), (bx, by) in itertools.pairwise(data)
                    for k in range(21)
                ]
                assert min(math.hypot(q[0] - x, q[1] - y) for x, y in dense) > 12.0
            assert min(math.hypot(mc[0] - x, mc[1] - y) for x, y in dense) >= 24.0


def test_failed_and_unstarted_jobs_carry_a_status_mark_and_word() -> None:
    scene = slurm().bind_runs(SLURM / "runs_failed.json").scene(layout="hpc-plan", direction="tb")
    assert "did not start" in words(node_group(scene, "post"))
    assert "6 runs did not complete" in words(node_group(scene, "surge"))
    ok = slurm().bind_runs(SLURM / "runs.json").scene(layout="hpc-plan", direction="tb")
    assert "did not start" not in words(node_group(ok, "post"))
    assert not any("did not complete" in w for w in words(node_group(ok, "surge")))
    # a failure handler that never ran had no work: quiet words, no warning
    triage = words(node_group(ok, "triage"))
    assert "not needed" in triage and "did not start" not in triage
    assert "not needed" not in words(node_group(scene, "triage"))


def test_the_surge_card_does_not_repeat_the_bind_and_caps_its_notes() -> None:
    scene = slurm().scene(layout="hpc-plan", direction="tb")
    surge = words(node_group(scene, "surge"))
    assert not any(w.startswith("bind ") for w in surge)  # the command holds --bind already
    notes = [w for w in surge if w.startswith("+") and "note" in w]
    assert len(notes) == 1


def test_the_plan_note_does_not_overprint_the_gap_block() -> None:
    """The gap line of the INCOMPLETE block and the note under the subtitle keep apart."""
    scene = slurm().scene(layout="hpc-plan", direction="tb")
    boxes = {t.plain: b for t, b in scene.texts()}
    note = boxes["Execution plan. Describes how the steps run. Nothing is submitted."]
    gap = next(b for text, b in boxes.items() if text.startswith("steps before the tool"))
    assert gap.y2 <= note.y or note.y2 <= gap.y


@pytest.mark.parametrize("route", [[(40.0, 20.0), (40.0, 120.0)], [(20.0, 60.0), (160.0, 60.0)]])
@pytest.mark.parametrize("side", [1, -1])
def test_dependency_word_sits_beside_its_line_with_no_backing(
    route: list[tuple[float, float]], side: int
) -> None:
    from okasa.scene.parts import LABEL_OFFSET, dependency_edge, dependency_label_box
    from okasa.themes import load_theme

    scene = Scene(theme=load_theme("paper"), title="Dependency word (synthetic)")
    g = scene.group(role="edge")
    box = dependency_edge(g, route, scene.theme, "afterany", label=True, side=side)
    assert box is not None
    assert dependency_label_box(route, "afterany", side=side)[0] == box
    assert not [i for i in g.children if isinstance(i, Rect)]
    if route[0][0] == route[1][0]:
        gap = min(abs(box.x - route[0][0]), abs(box.x2 - route[0][0]))
    else:
        gap = min(abs(box.y - route[0][1]), abs(box.y2 - route[0][1]))
    assert gap == pytest.approx(LABEL_OFFSET)


def test_direction_defaults_to_left_to_right_and_sets_the_meta() -> None:
    flow = slurm()
    assert flow.scene(layout="hpc-plan").meta["direction"] == "LR"
    assert flow.scene(layout="hpc-plan", direction="TB").meta["direction"] == "TB"
    assert flow.scene(layout="hpc-plan", direction="Lr").meta["direction"] == "LR"


def test_an_invalid_direction_raises() -> None:
    with pytest.raises(ValueError, match="direction must be 'lr' or 'tb', not 'x'"):
        slurm().scene(layout="hpc-plan", direction="x")


def test_jobs_advance_left_to_right_in_time_order() -> None:
    boxes = slurm().scene(layout="hpc-plan").node_boxes()
    order = ["prep", "surge", "post", "aggregate", "copy"]
    xs = [boxes[j].x for j in order]
    assert xs == sorted(xs) and len(set(xs)) == 5
    assert max(boxes[j].y for j in order) - min(boxes[j].y for j in order) < 20  # one row


@pytest.mark.parametrize("width", [700, 750, 1000])
@pytest.mark.parametrize("detail", ["full", "minimal"])
def test_a_wide_plan_steps_down_into_rows_inside_the_width(width: int, detail: str) -> None:
    scene = slurm(runs=True).scene(layout="hpc-plan", width=width, detail=detail)
    check_scene(scene, max_width=width)
    assert scene.meta["direction"] == "LR"
    boxes = scene.node_boxes()
    order = ["prep", "surge", "post", "aggregate", "copy"]
    rows = sorted({round(boxes[j].y) for j in order})
    assert len(rows) >= 2
    for a, b in itertools.pairwise(order):  # a row runs left to right, then the next row starts
        assert boxes[b].x > boxes[a].x or boxes[b].y > boxes[a].y


def test_a_narrow_width_falls_back_to_top_to_bottom_with_a_note() -> None:
    scene = slurm().scene(layout="hpc-plan", width=300)
    assert scene.meta["direction"] == "TB"
    assert any(w.startswith("Drawn top to bottom") for w in all_words(scene))
    plain = slurm().scene(layout="hpc-plan", direction="tb", width=300)
    assert not any(w.startswith("Drawn top to bottom") for w in all_words(plain))


def test_left_to_right_wires_are_orthogonal_with_rounded_corners() -> None:
    scene = slurm().scene(layout="hpc-plan")
    for g in groups(scene, "edge"):
        for p in g.children:
            if isinstance(p, ScenePath):
                nums = [float(v) for v in re.findall(r"-?\d+\.?\d*", p.d)]
                pts = list(zip(nums[0::2], nums[1::2], strict=False))
                for (ax, ay), (bx, by) in itertools.pairwise(pts):
                    if "Q" not in p.d:
                        assert abs(ax - bx) < 0.6 or abs(ay - by) < 0.6 or "C" in p.d


def test_a_dependency_wire_leaves_a_stack_at_the_edge_of_its_back_sheet() -> None:
    scene = slurm().scene(layout="hpc-plan")
    boxes = scene.node_boxes()
    wires = [
        g
        for g in groups(scene, "edge")
        if g.data.get("source") == "surge" and g.data.get("target") == "post"
    ]
    assert wires
    path = next(c for c in wires[0].children if isinstance(c, ScenePath))
    x0 = float(re.findall(r"M(-?[\d.]+),", path.d)[0])
    assert x0 == pytest.approx(boxes["surge"].x2, abs=1.5)


def test_a_data_line_enters_a_job_well_below_the_dependency_head() -> None:
    scene = slurm().scene(layout="hpc-plan", width=1000)
    deps = {}
    for g in groups(scene, "edge"):
        if g.data.get("access") or "target" not in g.data:
            continue
        path = next((c for c in g.children if isinstance(c, ScenePath)), None)
        if path is not None:
            ys = re.findall(r"(-?[\d.]+),(-?[\d.]+)", path.d)
            deps.setdefault(g.data["target"], []).append(float(ys[-1][1]))
    for g in groups(scene, "edge"):
        if g.data.get("access") != "read":
            continue
        path = next(c for c in g.children if isinstance(c, ScenePath))
        pts = re.findall(r"(-?[\d.]+),(-?[\d.]+)", path.d)
        start = float(pts[0][1])
        for y in deps.get(g.data["target"], []):
            if abs(start - y) < 40:  # on the same card edge: never closer than 20 px
                assert abs(start - y) >= 19.5
