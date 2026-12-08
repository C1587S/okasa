"""The slurm-states layout: states and transitions that records support, with their counts."""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path
from typing import Any

import pytest

import okasa as dt
from okasa.backends.svg import to_svg
from okasa.layouts.slurm_states import build_graph
from okasa.scene import Group, Scene, Text
from okasa.scene.slurmparts import Member
from okasa.spec import RunSet
from okasa.testing import check_scene, check_svg

ROOT = Path(__file__).resolve().parents[3]
GEO = ROOT / "tests" / "fixtures" / "flows" / "surge_array.synthetic"
FOLLOW = ROOT / "examples" / "slurm_followup"
THEMES = ("paper", "print", "dark")
CASES = {
    "surge-plan": (GEO, "plan.run.synthetic.json", None),
    "surge-runs": (GEO, None, "runs.json"),
    "surge-failed": (GEO, None, "runs_failed.json"),
    "followup-plan": (FOLLOW, "plan.run.synthetic.json", None),
    "followup-runs": (FOLLOW, None, "runs.json"),
}


def case(name: str) -> dt.Flow:
    folder, plan, runs = CASES[name]
    flow = dt.load(folder / "spec.yaml")
    assert isinstance(flow, dt.Flow)
    if plan:
        flow.bind_plan(folder / plan)
    if runs:
        flow.bind_runs(folder / runs)
    return flow


def states(flow: dt.Flow, **kw: Any) -> Scene:
    return flow.scene(layout="slurm-states", **kw)


def nodes(scene: Scene) -> dict[str, list[str]]:
    """Each state node with its lines of text."""
    out: dict[str, list[str]] = {}
    for item in scene.children:
        if isinstance(item, Group) and item.role == "node":
            out[item.title or ""] = [c.plain for c in item.children if isinstance(c, Text)]
    return out


def texts(scene: Scene) -> list[str]:
    return [t.plain for t, _ in scene.texts()]


# ------------------------------------------------------------------ nodes and counts


def test_the_plan_draws_four_states_with_the_counts_of_the_page() -> None:
    drawn = nodes(states(case("surge-plan")))
    assert list(drawn) == ["PENDING", "RUNNING", "COMPLETED", "FAILED"]
    assert drawn["PENDING"][1] == "13 · 5 jobs, 8 tasks"
    assert " ".join(drawn["PENDING"][2:]) == "3 jobs still pending when read"
    assert drawn["RUNNING"][1] == "10 · 2 jobs, 8 tasks"
    assert drawn["COMPLETED"][1] == "9 · 2 jobs, 7 tasks"
    assert drawn["FAILED"][1] == "1 · 1 task"


def test_the_counts_equal_the_counts_of_the_records() -> None:
    flow = case("surge-failed")
    run = flow.runs
    assert run is not None
    held = Counter(r.state for r in run.records)
    drawn = nodes(states(flow))
    for state, n in held.items():
        if state == "PENDING":
            continue
        assert drawn[state][1].split(" · ")[0] == str(n), state
    assert drawn["PENDING"][1].split(" · ")[0] == str(len(run.records))
    started = sum(1 for r in run.records if r.start is not None)
    assert drawn["RUNNING"][1].split(" · ")[0] == str(started)
    assert set(drawn) == {"PENDING", "RUNNING", *held} - set()


def test_a_state_no_record_holds_has_no_node() -> None:
    held_by = {
        "surge-plan": {"COMPLETED", "FAILED", "PENDING"},
        "followup-plan": {"COMPLETED", "FAILED", "RUNNING"},
    }
    for name in CASES:
        drawn = set(nodes(states(case(name))))
        run = case(name).runs
        held = {r.state for r in run.records} if run is not None else held_by[name]
        assert drawn <= {"PENDING", "RUNNING", *held}, name
        for state in ("TIMEOUT", "SUSPENDED", "REQUEUED", "COMPLETING", "PREEMPTED"):
            if state not in held:
                assert state not in drawn


def test_a_cancelled_record_with_no_start_goes_from_pending_and_not_through_running() -> None:
    members = [Member("COMPLETED", True, False), Member("CANCELLED", False, False)]
    node_list, edges = build_graph(members)
    pairs = {(e.source, e.target) for e in edges}
    assert pairs == {
        ("PENDING", "RUNNING"),
        ("RUNNING", "COMPLETED"),
        ("PENDING", "CANCELLED"),
    }
    assert [n.state for n in node_list] == ["PENDING", "RUNNING", "COMPLETED", "CANCELLED"]
    only = build_graph([Member("CANCELLED", False, False)])
    assert [n.state for n in only[0]] == ["PENDING", "CANCELLED"]
    assert {(e.source, e.target) for e in only[1]} == {("PENDING", "CANCELLED")}


def test_the_run_set_with_a_cancelled_job_draws_that_edge() -> None:
    drawn = nodes(states(case("surge-runs")))
    assert list(drawn) == ["PENDING", "RUNNING", "COMPLETED", "CANCELLED"]
    assert drawn["CANCELLED"][1] == "1 · 1 job"
    members = [
        Member(r.state, r.start is not None, r.task is not None)
        for r in case("surge-runs").runs.records
    ]  # type: ignore[union-attr]
    _, edges = build_graph(members)
    assert ("RUNNING", "CANCELLED") not in {(e.source, e.target) for e in edges}


def test_requeued_has_an_edge_back_to_pending_only_when_a_record_holds_it() -> None:
    _, edges = build_graph([Member("REQUEUED", True, False)])
    assert ("REQUEUED", "PENDING") in {(e.source, e.target) for e in edges}
    _, plain = build_graph([Member("COMPLETED", True, False)])
    assert all(e.source != "REQUEUED" and e.target != "REQUEUED" for e in plain)


def test_the_follow_up_plan_has_a_failed_count_and_a_job_still_running() -> None:
    drawn = nodes(states(case("followup-plan")))
    assert list(drawn) == ["PENDING", "RUNNING", "COMPLETED", "FAILED"]
    assert drawn["FAILED"][1] == "1 · 1 task"
    assert drawn["COMPLETED"][1] == "3 · 3 tasks"
    assert " ".join(drawn["RUNNING"][2:]) == "1 job still running when read"


# ------------------------------------------------------------------ marks and words


def test_final_failed_states_have_a_shape_and_a_word_and_no_dash_no_role_colour() -> None:
    from okasa.themes import load_theme

    roles = {r.color.lower() for r in load_theme("paper").roles.values()}
    for name in CASES:
        svg = to_svg(states(case(name)))
        assert "stroke-dasharray" not in svg
        assert not roles & {c.lower() for c in re.findall(r"#[0-9a-fA-F]{6}", svg)}
    scene = states(case("surge-failed"))
    drawn = nodes(scene)
    for state in ("FAILED", "TIMEOUT", "OUT_OF_MEMORY"):
        node = next(i for i in scene.children if isinstance(i, Group) and i.title == state)
        kinds = {type(c).__name__ for c in node.children}
        assert "Rect" in kinds and state in drawn  # the box and the cross of the shape


# ------------------------------------------------------------------ footer and checks


@pytest.mark.parametrize("name", list(CASES))
def test_footer_lines(name: str) -> None:
    joined = " ".join(texts(states(case(name))))
    assert "run records are synthetic" in joined or "run records are made up" in joined
    assert "Slurm also passes through COMPLETING, which the records do not keep." in joined
    assert "Slurm states not in these records:" in joined
    assert (
        "State names and dependency rules: Slurm 26.11, squeue, sacct, sbatch and job_array "
        "pages, read 2026-12-05." in joined
    )


def test_the_footer_names_the_read_date_of_a_plan() -> None:
    joined = " ".join(texts(states(case("surge-plan"))))
    assert "Read 2026-11-29 from a sacct file." in joined


@pytest.mark.parametrize("name", list(CASES))
@pytest.mark.parametrize("theme", THEMES)
@pytest.mark.parametrize("detail", ["full", "minimal"])
@pytest.mark.parametrize("width", [None, 700])
def test_scene_and_svg_checks(name: str, theme: str, detail: str, width: int | None) -> None:
    kw: dict[str, Any] = {"theme": theme, "detail": detail}
    if width:
        kw["width"] = width
    scene = states(case(name), **kw)
    check_scene(scene, max_width=float(width) if width else None)
    svg = to_svg(scene)
    check_svg(svg)
    assert svg == to_svg(states(case(name), **kw))


@pytest.mark.parametrize("name", list(CASES))
def test_no_user_account_host_or_folder_in_the_svg(name: str) -> None:
    svg = to_svg(states(case(name)))
    for word in ("/Users", "/project", "$SCRATCH", "c101", "demo-user", "/home", "/work"):
        assert word not in svg, word


def test_without_records_the_layout_stops_with_a_clear_message() -> None:
    flow = dt.load(FOLLOW / "spec.yaml")
    assert isinstance(flow, dt.Flow)
    with pytest.raises(ValueError, match=r"slurm-states needs run records: a plan with slurm"):
        flow.scene(layout="slurm-states")


def test_a_run_set_with_no_started_job_draws_pending_and_the_final_state_only() -> None:
    flow = dt.load(FOLLOW / "spec.yaml")
    assert isinstance(flow, dt.Flow)
    run = RunSet.model_validate(
        {
            "id": "synthetic_cancelled",
            "synthetic": True,
            "flow": "slurm_followup",
            "records": [{"node": "annotate", "job_id": "7599905", "state": "CANCELLED"}],
        }
    )
    assert list(nodes(states(flow.bind_runs(run)))) == ["PENDING", "CANCELLED"]
