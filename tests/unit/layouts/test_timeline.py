"""The timeline layout: a Gantt chart of run records, read from the scene."""

from __future__ import annotations

import itertools
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest

import okasa as dt
from okasa.scene import Circle, Group, Line, Rect, Scene, Text
from okasa.scene import Path as PathItem
from okasa.spec import from_dict
from okasa.testing import check_scene, check_svg
from okasa.themes import load_theme

ROOT = Path(__file__).resolve().parents[3]
SLURM = ROOT / "tests" / "fixtures" / "flows" / "surge_array.synthetic"
T0 = datetime(2026, 3, 1, 9, 0)

THEMES = ("light", "dark", "print")


# ------------------------------------------------------------------ helpers


def slurm() -> dt.Flow:
    flow = dt.load(SLURM / "spec.yaml")
    assert isinstance(flow, dt.Flow)
    return flow.bind_runs(SLURM / "runs.json")


def groups(scene: Scene, role: str) -> list[Group]:
    return [i for i, _, _ in scene.walk() if isinstance(i, Group) and i.role == role]


def node_group(scene: Scene, node: str) -> Group:
    found = [g for g in groups(scene, "node") if g.node == node]
    assert len(found) == 1
    return found[0]


def texts_in(group: Group | Scene) -> list[str]:
    out: list[str] = []

    def visit(items: list[Any]) -> None:
        for item in items:
            if isinstance(item, Text):
                out.append(item.plain)
            elif isinstance(item, Group):
                visit(item.children)

    visit(group.children)
    return out


def all_texts(scene: Scene) -> list[str]:
    return [t.plain for t, _ in scene.texts()]


def bars(scene: Scene, node: str | None = None) -> list[Group]:
    source = node_group(scene, node) if node else scene
    runs = [
        g for g in groups_of(source) if g.role == "run" and g.data.get("mark") != "never-started"
    ]
    return runs


def groups_of(source: Group | Scene) -> list[Group]:
    out: list[Group] = []

    def visit(items: list[Any]) -> None:
        for item in items:
            if isinstance(item, Group):
                out.append(item)
                visit(item.children)

    visit(source.children)
    return out


def rect_of(group: Group) -> Rect:
    return next(i for i in group.children if isinstance(i, Rect))


def rec(
    node: str,
    job_id: str,
    state: str = "COMPLETED",
    *,
    submit: float | None = 0,
    start: float | None = None,
    end: float | None = None,
    task: int | None = None,
    rss: int | None = None,
    scope: str | None = "step",
    zone: timezone | None = None,
) -> dict[str, Any]:
    """A run record. Times are minutes after T0."""
    out: dict[str, Any] = {"node": node, "job_id": job_id, "state": state}
    if task is not None:
        out["task"] = task
    for key, value in (("submit", submit), ("start", start), ("end", end)):
        if value is not None:
            out[key] = (T0 + timedelta(minutes=value)).replace(tzinfo=zone).isoformat()
    if rss is not None:
        out["max_rss"] = rss
        out["scope"] = scope
    return out


def run_set(records: list[dict[str, Any]], *, synthetic: bool = True) -> dict[str, Any]:
    return {
        "id": "test_runs",
        "synthetic": synthetic,
        "source": "tests",
        "records": records,
    }


def small(title: str = "Two jobs (test)", *, exec_on_b: bool = True) -> dt.Flow:
    """Two operations. ``a`` runs as one job, ``b`` as an array. ``b`` waits for ``a``."""
    b_exec: dict[str, Any] = {
        "job": "beta",
        "array": {"range": "0-5", "throttle": 2},
        "resources": {"mem": "8G"},
    }
    spec = {
        "id": "small",
        "title": title,
        "nodes": [
            {
                "id": "a",
                "kind": "op",
                "label": "First step",
                "exec": {"engine": "slurm", "job": "alpha", "resources": {"mem": "4G"}},
            },
            {
                "id": "b",
                "kind": "op",
                "label": "Second step",
                "exec": b_exec if exec_on_b else None,
            },
        ],
        "edges": [{"source": "a", "target": "b", "kind": "control", "dependency": "afterok"}],
    }
    if not exec_on_b:
        del spec["nodes"][1]["exec"]  # type: ignore[index]
    parsed = from_dict(spec)
    assert isinstance(parsed, dt.FlowSpec)
    return dt.Flow.from_spec(parsed)


def tl(flow: dt.Flow, records: list[dict[str, Any]], **kw: Any) -> Scene:
    flow.bind_runs(run_set(records, synthetic=kw.pop("synthetic", True)))
    return flow.scene(layout="timeline", **kw)


MIXED = [
    rec("a", "1", start=2, end=14, rss=2**30),
    rec("b", "2_0", task=0, start=20, end=60, rss=3 * 2**30),
    rec("b", "2_1", "FAILED", task=1, start=20, end=45),
    rec("b", "2_2", "TIMEOUT", task=2, start=45, end=120),
    rec("b", "2_3", "CANCELLED", task=3, start=60, end=70),
    rec("b", "2_4", "RUNNING", task=4, start=70, end=None),
    rec("b", "2_5", "PENDING", task=5, submit=0),
]


# ------------------------------------------------------------------ the example


@pytest.mark.parametrize("theme", THEMES)
@pytest.mark.parametrize("detail", ["full", "minimal"])
@pytest.mark.parametrize("width", [None, 700])
def test_example_renders_cleanly(theme: str, detail: str, width: int | None) -> None:
    flow = slurm()
    scene = flow.scene(layout="timeline", theme=theme, detail=detail, width=width)
    check_scene(scene, max_width=width)
    check_svg(flow.to_svg(layout="timeline", theme=theme, detail=detail, width=width))
    assert scene.meta["layout"] == "timeline"


def test_six_row_groups_follow_the_dependencies() -> None:
    scene = slurm().scene(layout="timeline")
    nodes = [g.node for g in groups(scene, "node")]
    assert nodes == ["prep", "surge", "triage", "post", "aggregate", "copy"]


def test_bars_and_the_never_started_mark() -> None:
    scene = slurm().scene(layout="timeline")
    assert len(bars(scene)) == 204
    never = [g for g in groups(scene, "run") if g.data.get("mark") == "never-started"]
    assert len(never) == 1 and never[0].data["state"] == "CANCELLED"
    why = " ".join(texts_in(node_group(scene, "triage")))
    assert "cancelled, never started: the array did not fail" in why


def test_the_array_packs_into_twenty_lanes_without_overlap() -> None:
    scene = slurm().scene(layout="timeline")
    lanes: dict[float, list[Rect]] = {}
    for bar in bars(scene, "surge"):
        rect = rect_of(bar)
        lanes.setdefault(rect.y, []).append(rect)
    assert len(lanes) == 20
    for rects in lanes.values():
        rects.sort(key=lambda r: r.x)
        for left, right in itertools.pairwise(rects):
            assert left.x + left.w <= right.x + 0.01
    assert "200 tasks in 20 lanes" in texts_in(node_group(scene, "surge"))
    assert "array 0-199%20" in texts_in(node_group(scene, "surge"))


def test_bar_length_is_linear_in_time() -> None:
    flow = slurm()
    scene = flow.scene(layout="timeline")
    assert flow.runs is not None
    elapsed = {r.job_id: r.elapsed for r in flow.runs.records}
    widths = {b.data["job"]: rect_of(b).w for b in bars(scene, "surge")}
    first, second = "4012345_0", "4012345_1"
    scale = widths[first] / (elapsed[first] or 1)
    assert abs(widths[second] - (elapsed[second] or 0) * scale) < 1.0
    # one scale for every job: the longest and the shortest agree
    for job_id in ("4012344", "4012346"):
        assert (
            abs(
                rect_of(bars(scene, "prep" if job_id == "4012344" else "post")[0]).w
                - (elapsed[job_id] or 0) * scale
            )
            < 1.0
        )


def test_header_and_badge_say_synthetic() -> None:
    scene = slurm().scene(layout="timeline")
    header = [t for t in all_texts(scene) if t.startswith("Run timeline")]
    assert header and "synthetic run records" in header[0] and "source:" in header[0]
    assert "SYNTHETIC" in all_texts(scene)
    assert "starts 2026-01-10 08:00" in all_texts(scene)


def test_a_real_run_set_prints_no_synthetic() -> None:
    scene = tl(small(), MIXED, synthetic=False)
    assert not any("synthetic" in t.lower() for t in all_texts(scene))
    assert "Run timeline · source: tests" in all_texts(scene)


def test_side_column_of_the_array() -> None:
    scene = slurm().scene(layout="timeline")
    lines = texts_in(node_group(scene, "surge"))
    assert "200 tasks" in lines
    assert any(re.fullmatch(r"run time median .+, longest .+", t) for t in lines)
    assert any(re.fullmatch(r"max RSS \d+(?:\.\d)? GiB of 16G asked \(step\)", t) for t in lines)
    prep = texts_in(node_group(scene, "prep"))
    assert "1 job" in prep and "run time 11 min 30 s" in prep


def test_dependency_connectors_carry_source_target_and_type() -> None:
    scene = slurm().scene(layout="timeline")
    edges = groups(scene, "edge")
    assert len(edges) == 5
    words = [t for g in edges for t in texts_in(g)]
    assert words.count("afterok") == 4 and words.count("afternotok") == 1
    assert {(g.data["source"], g.data["target"]) for g in edges} == {
        ("prep", "surge"),
        ("surge", "post"),
        ("post", "aggregate"),
        ("aggregate", "copy"),
        ("surge", "triage"),
    }


def plot_x(scene: Scene) -> tuple[float, float]:
    """Left and right end of the time axis."""
    axis = groups(scene, "axis")[0]
    line = max((i for i in axis.children if isinstance(i, Line)), key=lambda i: i.x2 - i.x1)
    return line.x1, line.x2


def vertical_runs(group: Group) -> list[tuple[float, float, float]]:
    out: list[tuple[float, float, float]] = []
    for item in group.children:
        if isinstance(item, PathItem):
            nums = [float(n) for n in re.findall(r"-?\d+(?:\.\d+)?", item.d)]
            pts = list(zip(nums[0::2], nums[1::2], strict=False))
            out += [
                (a[0], a[1], b[1]) for a, b in itertools.pairwise(pts) if abs(a[0] - b[0]) < 0.5
            ]
    return out


def test_connectors_run_in_a_gutter_left_of_the_plot_and_downwards() -> None:
    for detail in ("full", "minimal"):
        scene = slurm().scene(layout="timeline", detail=detail)
        x0, _ = plot_x(scene)
        blocks = {g.node: g.bbox() for g in groups(scene, "node")}
        edges = groups(scene, "edge")
        assert len(edges) == 5
        for edge in edges:
            runs = vertical_runs(edge)
            assert runs
            for x, y0, y1 in runs:
                assert 32 + 190 < x < x0  # between the row labels and time zero
                assert y1 >= y0
            src, dst = blocks[edge.data["source"]], blocks[edge.data["target"]]
            assert src.y < dst.y  # row order is the dependency order: causality reads downwards
            for t in (i for i in edge.children if isinstance(i, Text)):
                assert t.bbox().x2 < x0 and t.bbox().x > 32 + 190 - 20  # words stay in the gutter


def test_the_gutter_words_are_kept_in_minimal_detail() -> None:
    scene = slurm().scene(layout="timeline", detail="minimal")
    words = [t for g in groups(scene, "edge") for t in texts_in(g)]
    assert sorted(words) == ["afternotok", "afterok", "afterok", "afterok", "afterok"]


def test_nothing_but_bars_marks_and_hairlines_is_inside_the_plot() -> None:
    for runs in ("runs.json", "runs_failed.json"):
        flow = dt.load(SLURM / "spec.yaml")
        assert isinstance(flow, dt.Flow)
        scene = flow.bind_runs(SLURM / runs).scene(layout="timeline")
        x0, x1 = plot_x(scene)
        for g in groups(scene, "node") + groups(scene, "edge"):
            for item, _, _ in Scene(children=[g]).walk():
                if isinstance(item, Text):
                    box = item.bbox()
                    assert box.x2 <= x0 or box.x >= x1, item.plain


def test_a_release_tick_sits_on_the_target_row_where_the_source_ended() -> None:
    scene = slurm().scene(layout="timeline")
    x0, x1 = plot_x(scene)
    ticks = {(g.data["source"], g.data["target"]): g for g in groups(scene, "release")}
    assert set(ticks) == {
        ("prep", "surge"),
        ("surge", "post"),
        ("post", "aggregate"),
        ("aggregate", "copy"),
    }  # triage never started: its diamond stays at the submission time and has no tick
    post = ticks[("surge", "post")]
    ring = next(i for i in post.children if isinstance(i, Circle))
    surge_end = max(rect_of(b).x + rect_of(b).w for b in bars(scene, "surge"))
    post_bar = rect_of(bars(scene, "post")[0])
    # at the latest end among the records of surge, or just before the first bar if that is later
    assert abs(ring.cx - min(surge_end, post_bar.x - 6.0)) < 1.0
    assert ring.cx + ring.r <= post_bar.x - 1.0  # the ring never covers the bar
    assert x0 < ring.cx < x1
    block = node_group(scene, "post").bbox()
    assert block is not None and block.y < ring.cy < block.y2


def test_no_release_tick_when_the_source_has_not_ended() -> None:
    records = [
        rec("a", "1", "RUNNING", start=1, end=None),
        rec("b", "2_0", task=0, start=30, end=40),
    ]
    scene = tl(small(), records)
    assert not groups(scene, "release")
    scene = tl(small(), [rec("a", "1", start=1, end=5), rec("b", "2_0", task=0, start=30, end=40)])
    assert len(groups(scene, "release")) == 1
    tick = groups(scene, "release")[0]
    start = rect_of(bars(scene, "b")[0]).x
    hair = [i for i in tick.children if isinstance(i, Line)]
    assert hair and abs(hair[0].x2 - start) < 0.5  # a hairline to the start of the first bar


def test_words_for_the_time_before_the_start() -> None:
    scene = slurm().scene(layout="timeline")
    assert "pending 40 s (queue)" in texts_in(node_group(scene, "prep"))
    surge = texts_in(node_group(scene, "surge"))
    assert any(re.fullmatch(r"pending, median 5 h 2\d min \(throttle %20\)", t) for t in surge)
    post = texts_in(node_group(scene, "post"))
    assert "pending 12 h 26 min (waits for surge)" in post
    assert not any(t.startswith("wait") for g in groups(scene, "node") for t in texts_in(g))
    key = " ".join(texts_in(groups(scene, "legend")[0]))
    assert "pending: from submission to start" in key and "wait from" not in key


def test_a_job_that_never_started_says_why_by_the_dependency_rule() -> None:
    flow = dt.load(SLURM / "spec.yaml")
    assert isinstance(flow, dt.Flow)
    scene = flow.bind_runs(SLURM / "runs_failed.json").scene(layout="timeline")
    for job in ("post", "aggregate", "copy"):
        text = " ".join(texts_in(node_group(scene, job)))
        assert "pending, never started: " in text
    post_text = " ".join(texts_in(node_group(scene, "post")))
    assert "not every task ended with exit code 0" in post_text
    assert "post never ran" in " ".join(texts_in(node_group(scene, "aggregate")))
    never = [g for g in groups(scene, "run") if g.data.get("mark") == "never-started"]
    assert len(never) == 3
    x0, _ = plot_x(scene)
    for g in never:
        assert x0 - 1 < g.children[0].bbox().cx < x0 + 5  # at the submission time, which is zero


def test_minimal_prints_no_memory_and_keeps_the_names() -> None:
    flow = slurm()
    full = flow.scene(layout="timeline", detail="full")
    minimal = flow.scene(layout="timeline", detail="minimal")
    assert not any("max RSS" in t for t in all_texts(minimal))
    assert any("max RSS" in t for t in all_texts(full))
    assert len(" ".join(all_texts(minimal)).split()) < len(" ".join(all_texts(full)).split())
    for name in ("prep", "surge", "triage", "post", "aggregate", "copy"):
        assert name in all_texts(minimal)
    assert "Prepare inputs" not in all_texts(minimal)
    assert "200 tasks" in all_texts(minimal)
    assert len(groups(minimal, "edge")) == 5
    assert "afternotok" in [t for g in groups(minimal, "edge") for t in texts_in(g)]
    assert "SYNTHETIC" in all_texts(minimal)


def test_waits_are_drawn_for_few_records_only() -> None:
    scene = slurm().scene(layout="timeline")

    def hairlines(node: str) -> int:
        return sum(
            1
            for i in node_group(scene, node).children
            if isinstance(i, PathItem) and i.style.stroke_width == 0.9
        )

    assert hairlines("surge") == 0 and hairlines("post") == 1
    assert any(t.startswith("pending, median") for t in texts_in(node_group(scene, "surge")))
    minimal = slurm().scene(layout="timeline", detail="minimal")
    assert not any(
        isinstance(i, PathItem) and i.style.stroke_width == 0.9
        for g in groups(minimal, "node")
        for i in g.children
    )


def test_narrow_width_moves_the_side_column_under_each_block() -> None:
    scene = slurm().scene(layout="timeline", width=700)
    check_scene(scene, max_width=700)
    surge = node_group(scene, "surge")
    box = surge.bbox()
    assert box is not None
    lines = [t for t in surge.children if isinstance(t, Text) and t.plain.startswith("200 tasks ·")]
    x0, _ = plot_x(scene)
    assert (
        lines and abs(lines[0].x - x0) < 1 and lines[0].y > box.y + box.h / 2
    )  # clear of the gutter
    assert all(rect_of(b).h >= 6 for b in bars(scene))


def test_deterministic() -> None:
    first = slurm().to_svg(layout="timeline")
    assert first == slurm().to_svg(layout="timeline")


def test_three_themes_use_status_tokens() -> None:
    for name in THEMES:
        theme = load_theme(name)
        scene = tl(small(), MIXED, theme=name)
        fills = {rect_of(b).style.fill for b in bars(scene)}
        assert (
            theme.status.ok in fills and theme.status.fail in fills and theme.status.warn in fills
        )


# ------------------------------------------------------------------ state shapes


def _bar_of(scene: Scene, job_id: str) -> Group:
    return next(b for b in bars(scene) if b.data["job"] == job_id)


def test_state_shapes() -> None:
    theme = load_theme("light")
    scene = tl(small(), MIXED)
    ok, failed, timeout = (_bar_of(scene, j) for j in ("2_0", "2_1", "2_2"))
    cancelled, running = (_bar_of(scene, j) for j in ("2_3", "2_4"))
    assert (ok.data["mark"], rect_of(ok).style.fill) == ("none", theme.status.ok)
    assert (failed.data["mark"], rect_of(failed).style.fill) == ("cross", theme.status.fail)
    assert timeout.data["mark"] == "hatch-cap"
    assert cancelled.data["mark"] == "hatch" and rect_of(cancelled).style.fill is None
    assert any(isinstance(i, PathItem) for i in cancelled.children)  # the diagonal stroke
    assert running.data["mark"] == "open"
    # the cross is one path inside the bar, the cap is one vertical line inside it too
    cross = [i for i in failed.children if isinstance(i, PathItem)]
    box = rect_of(failed)
    assert len(cross) == 1 and cross[0].style.stroke == theme.colors.canvas
    assert box.x <= cross[0].bbox().x and cross[0].bbox().x2 <= box.x + box.w
    assert box.y <= cross[0].bbox().y and cross[0].bbox().y2 <= box.y + box.h
    tbox = rect_of(timeout)
    assert tbox.style.fill != theme.status.ok and tbox.style.stroke == theme.colors.ink
    rects = [i for i in timeout.children if isinstance(i, Rect)]
    assert not any(r.style.fill == theme.status.ok and r.style.fill_opacity is None for r in rects)
    hatch = [i for i in timeout.children if isinstance(i, PathItem)]
    assert len(hatch) == 1 and hatch[0].d.count("M") >= 3  # a few strokes inside the bar
    end_bar = [r for r in rects[1:] if r.style.fill == theme.colors.ink]
    assert len(end_bar) == 1 and end_bar[0].w >= 4.0
    assert tbox.x <= end_bar[0].x and end_bar[0].x + end_bar[0].w <= tbox.x + tbox.w + 0.01
    never = [g for g in groups(scene, "run") if g.data.get("mark") == "never-started"]
    assert [g.data["job"] for g in never] == ["2_5"]


def test_the_key_names_the_states_that_occur() -> None:
    scene = tl(small(), MIXED)
    key = " ".join(texts_in(groups(scene, "legend")[0]))
    for word in ("completed", "failed", "timeout", "cancelled", "running", "afterok"):
        assert word in key
    assert "A lane is a display row, not a compute node." in key
    assert "pending: from submission to start" in key  # started records have a pending line
    assert "never started, drawn at its submit time" in key


def test_footer_says_what_is_to_scale() -> None:
    scene = tl(small(), MIXED)
    assert (
        "Bars are run time and pending lines are waiting time, both on the time axis. "
        "Nothing else is drawn to scale." in all_texts(scene)
    )


# ------------------------------------------------------------------ options


def test_option_errors() -> None:
    with pytest.raises(ValueError, match="'lanes' must be 'pack' or 'task'"):
        slurm().scene(layout="timeline", lanes="rows")
    with pytest.raises(ValueError, match="sidebar"):
        slurm().scene(layout="timeline", sidebar="yes")
    with pytest.raises(ValueError, match="no option"):
        slurm().scene(layout="timeline", speed=3)


def test_lanes_by_task_and_its_cap() -> None:
    scene = tl(small(), MIXED, lanes="task")
    lanes = {rect_of(b).y for b in bars(scene, "b")}
    assert len(lanes) == 5  # tasks 0 to 4 started. Task 5 never did
    many = [rec("b", f"9_{k}", task=k, start=k, end=k + 5) for k in range(61)]
    scene = tl(small(), many, lanes="task")
    assert "Packed instead: beta." in " ".join(texts_in(groups(scene, "legend")[0]))
    exactly = [rec("b", f"9_{k}", task=k, start=k, end=k + 5) for k in range(60)]
    scene = tl(small(), exactly, lanes="task")
    assert len({rect_of(b).y for b in bars(scene, "b")}) == 60


def test_sidebar_and_legend_can_be_switched_off() -> None:
    scene = slurm().scene(layout="timeline", sidebar=False, legend=False)
    check_scene(scene)
    assert not any("max RSS per task" in t for t in all_texts(scene))
    assert "Key" not in all_texts(scene)
    assert (
        "Bars are run time and pending lines are waiting time, both on the time axis. "
        "Nothing else is drawn to scale." in all_texts(scene)
    )


# ------------------------------------------------------------------ robustness


def test_records_that_all_have_no_start() -> None:
    scene = tl(small(), [rec("a", "1", "PENDING"), rec("b", "2_0", "PENDING", task=0, submit=None)])
    check_scene(scene)
    check_svg(small().bind_runs(run_set([rec("a", "1", "PENDING")])).to_svg(layout="timeline"))
    assert not bars(scene)
    assert "did not start" in texts_in(node_group(scene, "a"))


def test_records_without_any_time() -> None:
    scene = tl(small(), [rec("a", "1", "UNKNOWN", submit=None)])
    check_scene(scene)
    assert "no times recorded" in all_texts(scene)


def test_a_single_record() -> None:
    scene = tl(small(), [rec("a", "1", start=1, end=5)])
    check_scene(scene)
    assert len(bars(scene)) == 1 and len(groups(scene, "edge")) == 0
    scene = tl(small(), [rec("b", "2_0", task=0, start=1, end=5)], width=700)
    check_scene(scene, max_width=700)


def test_a_node_without_exec_still_gets_a_row() -> None:
    scene = tl(small(exec_on_b=False), MIXED)
    check_scene(scene)
    assert [g.node for g in groups(scene, "node")] == ["a", "b"]
    assert "Second step" in texts_in(node_group(scene, "b"))  # no job name: the label stands in
    assert "max RSS not recorded" not in texts_in(node_group(scene, "b"))[:1]


def test_zero_length_runs_are_two_pixels_wide() -> None:
    scene = tl(small(), [rec("a", "1", start=5, end=5), rec("b", "2_0", task=0, start=5, end=240)])
    widths = sorted(rect_of(b).w for b in bars(scene))
    assert widths[0] == 2.0
    assert "Bars shorter than 2 px are drawn 2 px wide." in all_texts(scene)
    scene = tl(small(), [rec("a", "1", start=5, end=60)])
    assert "Bars shorter than 2 px are drawn 2 px wide." not in all_texts(scene)


def test_one_failed_and_one_timed_out_task() -> None:
    records = [
        rec("a", "1", start=1, end=5),
        rec("b", "2_0", task=0, start=6, end=30),
        rec("b", "2_1", "FAILED", task=1, start=6, end=12),
        rec("b", "2_2", "TIMEOUT", task=2, start=12, end=60),
    ]
    scene = tl(small(), records)
    lines = texts_in(node_group(scene, "b"))
    assert "3 tasks" in lines
    assert "1 completed, 1 failed, 1 timeout" in lines
    check_svg(small().bind_runs(run_set(records)).to_svg(layout="timeline"))


def test_the_state_line_is_missing_when_all_completed() -> None:
    scene = tl(small(), [rec("a", "1", start=1, end=5)])
    assert not any("completed" in t for t in texts_in(node_group(scene, "a")))


def test_memory_text_keeps_unknown_unknown() -> None:
    scene = tl(small(), [rec("a", "1", start=1, end=5), rec("b", "2_0", task=0, start=1, end=9)])
    assert "max RSS not recorded" in texts_in(node_group(scene, "a"))
    partial = [
        rec("b", "2_0", task=0, start=1, end=9, rss=2**30, scope=None),
        rec("b", "2_1", task=1, start=1, end=9),
    ]
    lines = texts_in(node_group(tl(small(), partial), "b"))
    assert "max RSS 1.0 GiB of 8G asked (scope not stated, 1 of 2 recorded)" in " ".join(lines)


def test_two_thousand_records_render_in_seconds() -> None:
    many = [rec("a", "1", start=1, end=5)]
    many += [
        rec("b", f"2_{k}", task=k, start=10 + (k % 50) * 3, end=14 + (k % 50) * 3)
        for k in range(2000)
    ]
    began = time.perf_counter()
    scene = tl(small(), many)
    svg = small().bind_runs(run_set(many)).to_svg(layout="timeline")
    elapsed = time.perf_counter() - began
    check_svg(svg)
    assert elapsed < 20
    assert len(scene.texts()) < 120  # no text item for each bar
    assert len(bars(scene, "b")) == 2000


def test_time_zones_are_kept_in_the_header() -> None:
    zone = timezone(timedelta(hours=2))
    scene = tl(small(), [rec("a", "1", start=1, end=5, zone=zone)])
    assert "starts 2026-03-01 09:00 +02:00" in all_texts(scene)
    utc = tl(small(), [rec("a", "1", start=1, end=5, zone=timezone.utc)])
    assert "starts 2026-03-01 09:00 UTC" in all_texts(utc)


def test_an_empty_run_set_says_so() -> None:
    scene = tl(small(), [])
    check_scene(scene)
    assert "No run records match an operation of this flow." in all_texts(scene)


def test_run_records_of_unknown_operations_are_refused_by_the_flow() -> None:
    with pytest.raises(Exception, match="unknown node 'nope'"):
        tl(small(), [rec("nope", "1", start=1, end=5)])


def test_a_flow_without_run_records_is_refused_with_advice() -> None:
    flow = small()
    with pytest.raises(Exception, match="bind_runs"):
        flow.scene(layout="timeline")


def test_hostile_job_names_wrap() -> None:
    long_name = "a_very_long_job_name_without_any_break_" * 3
    flow = slurm()
    spec = flow.spec.model_copy(deep=True)
    flow = dt.Flow.from_spec(spec)
    node = next(n for n in spec.nodes if n.id == "surge")
    assert node.exec is not None
    node.exec.job = long_name  # type: ignore[assignment]
    flow.bind_runs(SLURM / "runs.json")
    scene = flow.scene(layout="timeline", width=700)
    check_scene(scene, max_width=700)


# ------------------------------------------------------------------ marks and failures


def test_short_bars_carry_their_mark_above_inside_the_lane_gap() -> None:
    # a failed task of three minutes on a twenty hour axis is far shorter than 10 px
    records = [
        rec("a", "1", start=0, end=1200),
        rec("b", "2_0", task=0, start=1, end=100),
        rec("b", "2_1", "FAILED", task=1, start=1, end=4),
        rec("b", "2_2", "TIMEOUT", task=2, start=5, end=7),
        rec("b", "2_3", "OUT_OF_MEMORY", task=3, start=8, end=9),
    ]
    scene = tl(small(), records)
    forms: dict[str, list[str]] = {}
    for job_id in ("2_1", "2_2", "2_3"):
        bar = _bar_of(scene, job_id)
        box = rect_of(bar)
        assert box.w < 10
        marks = [i for i in bar.children if i is not box]
        assert marks, job_id
        for m in marks:
            b = m.bbox()
            assert b.y2 <= box.y + 0.01 and b.y >= box.y - 9.0 - 0.01  # above, in the lane gap
            assert b.x >= box.x - 4.5 and b.x2 <= box.x + box.w + 4.5
        forms[job_id] = [type(m).__name__ for m in marks]
    # the mark of a short bar is the mark of a long one on a small tile: a cross for
    # failed, a square for out of memory. They differ without colour.
    assert forms["2_1"] == ["Rect", "Path"] and forms["2_3"] == ["Rect", "Rect"]
    tile = [i for i in _bar_of(scene, "2_3").children if isinstance(i, Rect)][1]
    assert tile.w >= 7.0 and tile.style.fill == scene.theme.status.fail
    key = " ".join(texts_in(groups(scene, "legend")[0]))
    assert "short bars carry their mark above: failed" in key
    assert "short bar: out of memory" in key
    check_scene(scene)


def test_the_failed_run_set_exercises_every_state() -> None:
    flow = dt.load(SLURM / "spec.yaml")
    assert isinstance(flow, dt.Flow)
    scene = flow.bind_runs(SLURM / "runs_failed.json").scene(layout="timeline")
    states: dict[str, int] = {}
    for g in groups(scene, "run"):
        states[g.data["state"]] = states.get(g.data["state"], 0) + 1
    assert states == {
        "COMPLETED": 196,
        "FAILED": 3,
        "TIMEOUT": 2,
        "OUT_OF_MEMORY": 1,
        "PENDING": 3,
    }
    key = " ".join(texts_in(groups(scene, "legend")[0]))
    assert "failed" in key and "out of memory" in key and "timeout (hit a limit)" in key
    assert "failed, out of memory" not in key
    side = texts_in(node_group(scene, "surge"))
    assert "194 completed, 3 failed, 2 timeout, 1 out of memory" in " ".join(side)
    for bar in bars(scene, "surge"):  # no mark leaves its bar or its lane
        box = rect_of(bar)
        for item in bar.children:
            if not isinstance(item, Rect):
                b = item.bbox()
                assert b.y >= box.y - 0.01 and b.y2 <= box.y + box.h + 0.01


@pytest.mark.parametrize("width", [None, 700])
@pytest.mark.parametrize("detail", ["full", "minimal"])
@pytest.mark.parametrize("theme", THEMES)
def test_the_failed_run_set_renders_cleanly(width: int | None, detail: str, theme: str) -> None:
    flow = dt.load(SLURM / "spec.yaml")
    assert isinstance(flow, dt.Flow)
    flow.bind_runs(SLURM / "runs_failed.json")
    scene = flow.scene(layout="timeline", detail=detail, theme=theme, width=width)
    check_scene(scene, max_width=width)
    check_svg(flow.to_svg(layout="timeline", detail=detail, theme=theme, width=width))


def test_memory_is_printed_in_gib_with_the_request_as_written_and_one_unit_note() -> None:
    scene = slurm().scene(layout="timeline")
    surge = " ".join(texts_in(node_group(scene, "surge")))
    assert re.search(r"max RSS \d+(?:\.\d)? GiB of 16G asked \(step\)", surge)
    notes = [t for t in texts_in(groups(scene, "legend")[0]) if t.startswith("Slurm reads")]
    assert notes == ["Slurm reads 16G as 16 GiB."]
    minimal = slurm().scene(layout="timeline", detail="minimal")
    assert not any(t.startswith("Slurm reads") for t in all_texts(minimal))


def test_out_of_memory_has_its_own_mark_and_key_entry() -> None:
    flow = dt.load(SLURM / "spec.yaml")
    assert isinstance(flow, dt.Flow)
    scene = flow.bind_runs(SLURM / "runs_failed.json").scene(layout="timeline")
    theme = scene.theme
    oom = [g for g in groups(scene, "run") if g.data["state"] == "OUT_OF_MEMORY"]
    assert len(oom) == 1 and oom[0].data["mark"] == "square"
    assert rect_of(oom[0]).style.fill == theme.status.fail
    squares = [i for i in oom[0].children if isinstance(i, Rect)]
    assert len(squares) == 2 and squares[1].style.fill == theme.colors.canvas
    assert not any(isinstance(i, PathItem) for i in oom[0].children)  # no cross
    failed = [g for g in groups(scene, "run") if g.data["state"] == "FAILED"]
    assert failed and all(g.data["mark"] == "cross" for g in failed)
    key = texts_in(groups(scene, "legend")[0])
    assert "out of memory" in key and "failed" in key


def test_the_key_shows_the_tick_form_only_when_it_occurs() -> None:
    records = [
        rec("a", "1", start=0, end=1200),
        rec("b", "2_0", task=0, start=1, end=100),
        rec("b", "2_1", "FAILED", task=1, start=1, end=4),
    ]
    key = " ".join(texts_in(groups(tl(small(), records), "legend")[0]))
    assert "short bars carry their mark above" in key
    key = " ".join(texts_in(groups(tl(small(), MIXED), "legend")[0]))
    assert "short bars carry their mark above" not in key


def test_the_footer_omits_the_unknown_size_sentence() -> None:
    scene = tl(small(), MIXED)
    assert not any("? marks an unknown size" in t for t in all_texts(scene))


def test_memory_has_whole_units_from_ten() -> None:
    from okasa.layouts.timeline import _gib

    assert _gib(int(16.0 * 2**30)) == "16 GiB"
    assert _gib(int(9.96 * 2**30)) == "10 GiB"
    assert _gib(int(7.9 * 2**30)) == "7.9 GiB"
