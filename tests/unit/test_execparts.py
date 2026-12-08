"""Shared execution parts: sizes hold what is drawn, ports lie on the box, text is readable."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest

import okasa as dt
from okasa.scene import Line, Scene
from okasa.scene.execparts import (
    FAN,
    draw_job,
    draw_store,
    exec_key,
    measure_job,
    measure_store,
    run_summary,
)
from okasa.scene.primitives import Box, Group
from okasa.semantics import NodeView
from okasa.spec import from_dict
from okasa.spec.execution import RunRecord, RunSet
from okasa.themes import load_theme

ROOT = Path(__file__).resolve().parents[2]
THEMES = ("light", "dark", "print")
DETAILS = ("full", "minimal")


def _flow(nodes: list[dict[str, Any]]) -> dt.Flow:
    spec = from_dict(
        {
            "id": "parts",
            "title": "Parts (synthetic)",
            "dimensions": {"storm": {"size": 200, "role": "ensemble"}},
            "nodes": nodes,
        }
    )
    assert isinstance(spec, dt.FlowSpec)
    return dt.Flow.from_spec(spec)


def _nodes() -> dict[str, NodeView]:
    full_exec = {
        "engine": "slurm",
        "job": "surge",
        "array": {"range": "0-199", "throttle": 20, "over": "storm"},
        "resources": {"cpus_per_task": 8, "mem": "16G", "time": "12:00:00", "gres": "gpu:1"},
        "container": {"runtime": "apptainer", "image": "solver.sif", "binds": ["/a:/b", "/c:/d"]},
        "command": "apptainer exec solver.sif make .output --flag value --other value2",
        "checkpoint": True,
        "retries": 2,
        "singleton": True,
        "note": "A note on the job.",
    }
    storage = {"tier": "scratch", "path": "/s/p", "system": "lustre", "retention": "purged"}
    flow = _flow(
        [
            {"id": "src", "dims": ["storm"], "storage": storage},
            {"id": "plain", "kind": "data", "label": "A data node"},
            {
                "id": "full",
                "kind": "op",
                "symbol": "∂t",
                "op": "one storm",
                "inputs": ["src"],
                "exec": full_exec,
            },
            {"id": "bare", "kind": "op", "exec": {}},
            {"id": "noexec", "kind": "op", "symbol": "Σ", "inputs": ["plain"]},
            {"id": "unknown", "kind": "op", "exec": {"array": {}}},
            {
                "id": "long",
                "kind": "op",
                "exec": {"job": "a-very-long-job-name-that-clips-the-tab"},
            },
        ]
    )
    return {n.id: n for n in flow.model().nodes}


def _inside(group: Group, box: Box, tol: float = 1.5) -> None:
    scene = Scene(children=[group])
    for text, b in scene.texts():
        assert b.x >= box.x - tol and b.x2 <= box.x2 + tol, (text.plain, b, box)
        assert b.y >= box.y - tol and b.y2 <= box.y2 + tol, (text.plain, b, box)
    inner = group.bbox()
    assert inner is not None
    assert inner.x >= box.x - tol and inner.x2 <= box.x2 + tol, (inner, box)
    assert inner.y >= box.y - tol and inner.y2 <= box.y2 + tol, (inner, box)


def _words(group: Group) -> list[str]:
    return [t.plain for t, _ in Scene(children=[group]).texts()]


@pytest.mark.parametrize("theme_name", THEMES)
@pytest.mark.parametrize("detail", DETAILS)
@pytest.mark.parametrize("width", [1000.0, 260.0])
def test_job_size_holds_the_drawing(theme_name: str, detail: str, width: float) -> None:
    theme = load_theme(theme_name)
    for node in _nodes().values():
        if node.is_data:
            continue
        w, h = measure_job(node, theme, detail=detail, width=width)
        assert w <= max(width, 160.0)
        group = Group()
        box = Box(40.0, 30.0, w, h)
        ports = draw_job(group, node, box, theme, detail=detail)
        _inside(group, box)
        for name in ("top", "bottom", "left", "right", "fan_in", "fan_out"):
            px, py = ports[name]
            assert box.x - 0.01 <= px <= box.x2 + 0.01, (node.id, name)
            assert box.y - 0.01 <= py <= box.y2 + 0.01, (node.id, name)
        scene = Scene(children=[group], theme=theme)
        assert all(t.size >= theme.fonts.min_size for t, _ in scene.texts())


@pytest.mark.parametrize("theme_name", THEMES)
@pytest.mark.parametrize("detail", DETAILS)
def test_store_size_holds_the_drawing(theme_name: str, detail: str) -> None:
    theme = load_theme(theme_name)
    for node in _nodes().values():
        if not node.is_data:
            continue
        w, h = measure_store(node, theme, detail=detail, width=500.0)
        group = Group()
        box = Box(10.0, 10.0, w, h)
        ports = draw_store(group, node, box, theme, detail=detail)
        _inside(group, box)
        assert ports["left"] == (box.x, box.cy) and ports["right"] == (box.x2, box.cy)
        assert ports["top"] == (box.cx, box.y) and ports["bottom"] == (box.cx, box.y2)
        scene = Scene(children=[group], theme=theme)
        assert all(t.size >= theme.fonts.min_size for t, _ in scene.texts())


def test_full_job_states_everything_and_minimal_does_not() -> None:
    theme, node = load_theme(), _nodes()["full"]
    out: dict[str, str] = {}
    for detail in DETAILS:
        w, h = measure_job(node, theme, detail=detail, width=400.0)
        g = Group()
        draw_job(g, node, Box(0, 0, w, h), theme, detail=detail)
        out[detail] = " | ".join(_words(g))
    words = (
        "array 0-199 %20",
        "200 tasks, 20 at a time",
        "apptainer · solver.sif",
        "16G",
        "12:00:00",
        "8 cpu",
        "gpu:1",
        "checkpoint",
        "retries 2",
        "bind /a:/b",
        "A note on the job.",
        "one storm",
        "surge · singleton",
    )
    for word in words:
        assert word in out["full"], word
    assert "array 0-199 %20" in out["minimal"] and "storm" in out["minimal"]
    for word in ("16G", "apptainer", "checkpoint", "bind", "note", "200 tasks"):
        assert word not in out["minimal"]


def test_array_with_unknown_range() -> None:
    theme, node = load_theme(), _nodes()["unknown"]
    w, h = measure_job(node, theme, detail="full", width=400.0)
    g = Group()
    draw_job(g, node, Box(0, 0, w, h), theme, detail="full")
    words = _words(g)
    assert "array ?" in words and "? tasks" in words


def test_array_ports_are_the_apexes_of_the_fan_marks() -> None:
    theme, node = load_theme(), _nodes()["full"]
    w, h = measure_job(node, theme, detail="full", width=400.0)
    ports = draw_job(Group(), node, Box(0, 0, w, h), theme, detail="full", axis=30.0)
    assert ports["fan_out"] == ports["top"] == (30.0, 0.0)
    assert ports["fan_in"] == ports["bottom"] == (30.0, h)
    _, h2 = measure_job(_nodes()["bare"], theme, detail="full", width=400.0)
    assert h > h2 + 2 * FAN


def test_fan_marks_always_have_three_strokes_each() -> None:
    theme = load_theme()
    for node in (_nodes()["full"], _nodes()["unknown"]):
        w, h = measure_job(node, theme, detail="full", width=400.0)
        g = Group()
        draw_job(g, node, Box(0, 0, w, h), theme, detail="full")
        fans = [i for i in g.children if isinstance(i, Line) and i.style.stroke_width == 1.25]
        assert len(fans) == 6


def test_job_without_exec_is_a_quiet_pill() -> None:
    theme, node = load_theme(), _nodes()["noexec"]
    w, h = measure_job(node, theme, detail="full", width=400.0)
    g = Group()
    draw_job(g, node, Box(0, 0, w, h), theme, detail="full")
    assert "no execution stated" in _words(g)
    g2 = Group()
    draw_job(g2, node, Box(0, 0, w, h), theme, detail="minimal")
    assert "no execution stated" not in _words(g2)


def test_long_job_name_is_never_lost() -> None:
    theme, node = load_theme(), _nodes()["long"]
    w, h = measure_job(node, theme, detail="full", width=300.0)
    g = Group()
    draw_job(g, node, Box(0, 0, w, h), theme, detail="full")
    assert "a-very-long-job-name-that-clips-the-tab" in "".join(_words(g)).replace(" ", "")


def test_store_prints_tier_path_and_retention_only_in_full() -> None:
    theme, node = load_theme(), _nodes()["src"]
    texts: dict[str, str] = {}
    for detail in DETAILS:
        w, h = measure_store(node, theme, detail=detail, width=300.0)
        g = Group()
        draw_store(g, node, Box(0, 0, w, h), theme, detail=detail)
        texts[detail] = " | ".join(_words(g))
    for word in ("scratch", "/s/p", "purged", "· lustre", "storm 200"):
        assert word in texts["full"], word
    assert "scratch" in texts["minimal"]
    assert "/s/p" not in texts["minimal"] and "storm 200" not in texts["minimal"]
    assert "storm" in texts["minimal"]  # chips keep the dimension name


def _rec(
    i: int, state: str = "COMPLETED", elapsed: float | None = 600.0, task: int | None = None
) -> RunRecord:
    t0 = datetime(2026, 1, 1, tzinfo=timezone.utc)
    return RunRecord.model_validate(
        {
            "node": "n",
            "job_id": f"{100 + i}" if task is None else f"100_{task}",
            "task": task,
            "state": state,
            "start": t0,
            "end": t0 + timedelta(seconds=elapsed) if elapsed is not None else None,
        }
    )


def test_run_summary_texts() -> None:
    assert run_summary([], True) is None
    assert run_summary([_rec(0)], False) == "completed in 0:10:00"
    assert run_summary([_rec(0, elapsed=None)], True) == "synthetic run: completed"
    many = [_rec(i, task=i) for i in range(3)] + [_rec(9, "FAILED", 3700, task=9)]
    assert run_summary(many, False) == "3 completed, 1 failed, median 0:10:00"
    oom = [_rec(1, "OUT_OF_MEMORY", 30.0, task=1), _rec(2, "OUT_OF_MEMORY", 90.0, task=2)]
    assert run_summary(oom, False) == "2 of 2 out of memory, median 0:01:00"
    states = (
        [_rec(i, task=i) for i in range(194)]
        + [_rec(300 + i, "FAILED", 100.0, task=300 + i) for i in range(3)]
        + [_rec(400 + i, "TIMEOUT", 100.0, task=400 + i) for i in range(2)]
        + [_rec(500, "OUT_OF_MEMORY", 100.0, task=500)]
    )
    text = run_summary(states, False)
    assert text is not None
    assert text.startswith("194 completed, 3 failed, 2 timeout, 1 out of memory")
    pending = RunRecord(node="n", job_id="9", state="PENDING")
    assert run_summary([pending], False) == "pending (did not start)"
    assert run_summary([pending], True) == "synthetic run: pending (did not start)"


def test_runs_make_the_run_line() -> None:
    theme, node = load_theme(), _nodes()["bare"]
    record = _rec(0).model_copy(update={"node": node.id})
    runs = RunSet(id="r", synthetic=True, records=[record])
    w, h = measure_job(node, theme, detail="full", width=400.0, runs=runs)
    g = Group()
    draw_job(g, node, Box(0, 0, w, h), theme, detail="full", runs=runs)
    _inside(g, Box(0, 0, w, h))
    assert "synthetic run: completed" in _words(g) and "recorded 0:10:00" in _words(g)


def test_key_names_only_what_occurs() -> None:
    theme = load_theme()
    slurm = dt.load(ROOT / "tests" / "fixtures" / "flows" / "surge_array.synthetic" / "spec.yaml")
    assert isinstance(slurm, dt.Flow)
    scene = Scene(theme=theme)
    y = exec_key(scene, 10.0, 20.0, theme, slurm.model(), 800.0)
    words = [t.plain for t, _ in scene.texts()]
    for w in ("job", "job array", "container", "scratch", "project", "afterok", "afternotok"):
        assert w in words
    assert "home" not in words and "afterany" not in words and y > 20.0
    method = dt.load(ROOT / "tests" / "fixtures" / "flows" / "method_stages.synthetic.yaml")
    assert isinstance(method, dt.Flow)
    empty = Scene(theme=theme)
    assert exec_key(empty, 10.0, 20.0, theme, method.model(), 800.0) == 20.0
    assert not empty.children


def test_dependency_meaning_is_one_mapping_for_arrays_and_plain_jobs() -> None:
    from okasa.scene.execparts import dependency_meaning

    assert dependency_meaning("afterok", True) == "all tasks must end with exit code 0"
    assert dependency_meaning("afterany", True) == "after every task ended"
    assert dependency_meaning("afternotok", True) == "if any task failed"
    assert dependency_meaning("aftercorr", True) == "task n after task n"
    assert dependency_meaning("afterok", False) == "after it ended with exit code 0"
    assert dependency_meaning("afternotok", False) == "only if it failed"
    assert dependency_meaning("afterany", False) == "after it ended"
    assert dependency_meaning("made-up", True) == ""


def test_the_key_lists_the_container_only_when_it_is_drawn_and_data_lines_on_request() -> None:
    theme = load_theme()
    slurm = dt.load(ROOT / "tests" / "fixtures" / "flows" / "surge_array.synthetic" / "spec.yaml")
    assert isinstance(slurm, dt.Flow)

    def key(**kw: object) -> list[str]:
        scene = Scene(theme=theme)
        exec_key(scene, 10.0, 20.0, theme, slurm.model(), 900.0, **kw)  # type: ignore[arg-type]
        return [t.plain for t, _ in scene.texts()]

    assert "container" in key(detail="full")
    assert "container" not in key(detail="minimal")
    assert "reads data" not in key()
    assert {"reads data", "writes data"} <= set(key(data_lines=True))


def test_a_job_that_runs_only_on_failure_says_so_in_minimal_detail() -> None:
    theme = load_theme()
    node = _nodes()["bare"]
    w, h = measure_job(node, theme, detail="minimal", width=300.0, failure_only=True)
    g = Group()
    draw_job(g, node, Box(0, 0, w, h), theme, detail="minimal", failure_only=True)
    assert "runs only on failure" in _words(g)
    _inside(g, Box(0, 0, w, h))
    plain = Group()
    draw_job(plain, node, Box(0, 0, w, h), theme, detail="minimal")
    assert "runs only on failure" not in _words(plain)


def test_a_number_stays_with_its_unit_when_text_wraps() -> None:
    from okasa.scene.execparts import wrap_tokens

    for width in range(60, 140, 4):
        lines = wrap_tokens("median 58 / min over the whole run and 12 h of 4 GiB", width, 11.0)
        assert not any(line.endswith(("58", "/", "12", "4")) for line in lines[:-1]), lines
        assert not any(line.startswith(("/", "min", "h ", "GiB")) for line in lines), lines
