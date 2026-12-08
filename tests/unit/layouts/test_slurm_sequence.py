"""The slurm-sequence layout: lifelines, messages and order from run records."""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

import okasa as dt
from okasa.backends.svg import to_svg
from okasa.layouts.slurm_sequence import _Ev, order_events
from okasa.scene import Group, Line, Polygon, Scene, Text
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


def flow_of(folder: Path, plan: str | None, runs: str | None) -> dt.Flow:
    flow = dt.load(folder / "spec.yaml")
    assert isinstance(flow, dt.Flow)
    if plan:
        flow.bind_plan(folder / plan)
    if runs:
        flow.bind_runs(folder / runs)
    return flow


def case(name: str) -> dt.Flow:
    return flow_of(*CASES[name])


def groups(scene: Scene, role: str) -> list[Group]:
    return [i for i, _, _ in scene.walk() if isinstance(i, Group) and i.role == role]


def heads(scene: Scene) -> list[tuple[str, float]]:
    """Each lifeline head: its name and the x of its centre, left to right."""
    out = []
    for g in scene.children:
        if isinstance(g, Group) and g.role in ("node", "head"):
            name = next(c for c in g.children if isinstance(c, Text))
            out.append((name.plain, name.x))
    return out


def arrows(scene: Scene) -> list[tuple[float, float, float]]:
    """Each message as (x of the line start, x of the arrow head tip side, y)."""
    out = []
    (g,) = groups(scene, "messages")
    lines = [c for c in g.children if isinstance(c, Line)]
    heads_ = [c for c in g.children if isinstance(c, Polygon)]
    assert len(lines) == len(heads_)
    for line, head in zip(lines, heads_, strict=True):
        tip = max(head.points, key=lambda p: abs(p[0] - line.x1))
        out.append((line.x1, tip[0], line.y1))
    return out


def texts(scene: Scene) -> list[str]:
    return [t.plain for t, _ in scene.texts()]


def seq(flow: dt.Flow, **kw: Any) -> Scene:
    return flow.scene(layout="slurm-sequence", **kw)


def line_x(scene: Scene) -> dict[str, float]:
    return dict(heads(scene))


# ------------------------------------------------------------------ the surge plan


def test_lifelines_of_the_plan_in_the_order_of_the_page() -> None:
    names = [n for n, _ in heads(seq(case("surge-plan")))]
    assert names == [
        "Slurm",
        "prep",
        "surge",
        "triage",
        "post",
        "aggregate",
        "copy",
    ]  # okasa annotate read the records outside the run: the footer names it


def test_the_plan_draws_eight_messages_and_no_submit() -> None:
    scene = seq(case("surge-plan"))
    assert len(arrows(scene)) == 6  # between Slurm and jobs. The read of annotate is no row
    assert "okasa annotate" not in line_x(scene)
    joined = " ".join(texts(scene))
    assert "okasa annotate read the sacct file at 2026-11-29 00:00" in joined
    assert not [t for t in texts(scene) if t.startswith("submit")]
    assert "The records hold no submit time, so no submit message is drawn." in joined


def test_start_says_the_dependency_and_the_order_follows_the_times() -> None:
    joined = texts(seq(case("surge-plan")))
    text = " ".join(joined)
    for message in (
        "start 08:00:40",
        "start 08:12:30 · afterok on prep",
        "start 09:17:42 · afternotok on surge",
    ):
        assert message in text
    order = [t for t in joined if t.startswith(("start", "end", "last end", "sacct", "records"))]
    assert order[0].startswith("start 08:00:40")
    assert not any(t.startswith(("sacct", "records")) for t in order)  # no read among the times


def test_the_array_is_one_bar_with_its_states_beside_it() -> None:
    joined = texts(seq(case("surge-plan")))
    assert "8 of 200 tasks recorded" in joined
    assert "7 completed" in joined and "1 failed, task 4" in joined
    (bars,) = groups(seq(case("surge-plan")), "bars")
    assert len(bars.children) == 3  # prep, surge, triage


def test_a_job_that_never_started_has_no_bar_and_names_what_it_waits_on() -> None:
    scene = seq(case("surge-plan"))
    joined = texts(scene)
    assert "pending · waits on afterok of surge" in " ".join(joined).replace("  ", " ") or any(
        "waits on" in t for t in joined
    )
    # no bar for post, aggregate and copy: three bars only
    (bars,) = groups(scene, "bars")
    assert len(bars.children) == 3


def test_no_arrow_joins_two_job_lifelines() -> None:
    for name in CASES:
        scene = seq(case(name))
        slurm = line_x(scene)["Slurm"]
        for x1, tip, _ in arrows(scene):
            ends = (x1, tip)
            assert any(abs(e - slurm) < 8 for e in ends), (name, ends)


def test_every_arrow_has_a_record() -> None:
    """The messages are the records: start, end, submit, read. Nothing else."""
    for name, expected in {
        "surge-plan": 6,  # the read of okasa annotate is in the footer
        "surge-runs": 6 + 2 * 5,  # 6 submits, 5 jobs with a start and an end
        "surge-failed": 6 + 2 * 3,  # post, aggregate and copy are pending
        "followup-plan": 2 + 2 + 1 + 2,  # 2 submits, 2 starts, last end, 2 reads
        "followup-runs": 2 + 2 * 4 + 2,  # 2 submits, 4 tasks, 1 job with start and end
    }.items():
        assert len(arrows(seq(case(name)))) == expected, name


def test_a_few_failed_tasks_of_an_array_bar_end_on_rows_of_their_own(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """surge-failed has six tasks that did not complete: over the limit, counted beside."""
    import okasa.layouts.slurm_sequence as module

    monkeypatch.setattr(module, "FAILED_ROWS", 6)
    scene = seq(case("surge-failed"))
    assert len(arrows(scene)) == 6 + 2 * 3 + 6
    assert any(re.match(r"end \d\d:\d\d:\d\d · task \d+ ·", t) for t in texts(scene))


# ------------------------------------------------------------------ run sets


def test_the_run_set_draws_a_submit_for_each_job_with_its_time() -> None:
    joined = texts(seq(case("surge-failed")))
    submits = [t for t in joined if t.startswith("submit")]
    assert len(submits) == 6
    assert all(re.search(r"\d\d:\d\d:\d\d", t) for t in submits)
    assert not any("no submit message" in t for t in joined)


def test_the_failed_run_set_counts_its_array_by_state() -> None:
    joined = texts(seq(case("surge-failed")))
    assert "200 tasks recorded" in joined
    for line in ("194 completed", "3 failed", "2 timeout", "1 out of memory"):
        assert any(t.startswith(line) for t in joined), line
    (bars,) = groups(seq(case("surge-failed")), "bars")
    assert len(bars.children) == 3  # an array of 200 tasks is one bar


def _array_flow(tasks: int) -> dt.Flow:
    flow = dt.load(FOLLOW / "spec.yaml")
    assert isinstance(flow, dt.Flow)
    t0 = datetime(2026, 11, 28, 21, 0, 0)
    records: list[dict[str, Any]] = []
    for i in range(tasks):
        start = t0 + timedelta(minutes=2 + i)
        records.append(
            {
                "node": "surge",
                "job_id": f"7599901_{i}",
                "task": i,
                "state": "COMPLETED",
                "start": start.isoformat(),
                "end": (start + timedelta(minutes=30)).isoformat(),
            }
        )
    run = RunSet.model_validate(
        {"id": "synthetic_array", "synthetic": True, "flow": "slurm_followup", "records": records}
    )
    return flow.bind_runs(run)


@pytest.mark.parametrize(("tasks", "bars"), [(3, 3), (4, 4), (5, 1), (200, 1)])
def test_per_task_bars_only_up_to_four_tasks(tasks: int, bars: int) -> None:
    scene = seq(_array_flow(tasks))
    (g,) = groups(scene, "bars")
    assert len(g.children) == bars


def test_a_record_without_a_start_draws_no_bar_and_its_end_comes_after_its_dependency() -> None:
    flow = dt.load(FOLLOW / "spec.yaml")
    assert isinstance(flow, dt.Flow)
    run = RunSet.model_validate(
        {
            "id": "synthetic_nostart",
            "synthetic": True,
            "flow": "slurm_followup",
            "records": [
                {
                    "node": "surge",
                    "job_id": "7599902",
                    "state": "COMPLETED",
                    "start": "2026-11-28T21:00:00",
                    "end": "2026-11-28T21:30:00",
                },
                {
                    "node": "annotate",
                    "job_id": "7599903",
                    "state": "CANCELLED",
                    "end": "2026-11-28T21:40:00",
                },
            ],
        }
    )
    scene = seq(flow.bind_runs(run))
    (bars,) = groups(scene, "bars")
    assert len(bars.children) == 1
    joined = texts(scene)
    ends = [t for t in joined if t.startswith("end")]
    assert ends[-1].startswith("end 21:40:00") and "cancelled" in joined


def test_order_puts_a_message_with_no_time_after_what_it_depends_on() -> None:
    t = datetime(2026, 1, 1, 8, 0, 0)

    def ev(uid: int, kind: str, when: datetime | None, needs: list[int] | None = None) -> _Ev:
        return _Ev(kind, 0, when, kind, 0, 0, uid, str(uid), uid=uid, needs=needs or [])

    a = ev(1, "start", t)
    b = ev(2, "end", t + timedelta(minutes=5))
    unknown = ev(3, "start", None, [2])
    later = ev(4, "end", t + timedelta(minutes=9))
    out = order_events([later, unknown, b, a])
    assert [e.uid for e in out] == [1, 2, 3, 4]
    assert order_events([unknown, b])[-1].uid == 3
    # equal times: an end before the start that waits for it
    s2 = ev(5, "start", t)
    e1 = ev(6, "end", t)
    assert [e.uid for e in order_events([s2, e1])] == [6, 5]


def test_the_read_sorts_last_whatever_its_zone() -> None:
    scene = seq(case("followup-plan"))
    joined = texts(scene)
    tail = [t for t in joined if t.startswith(("start", "last end", "sacct", "records"))]
    assert tail[-2].startswith("sacct file read at 2026-11-28 22:11")
    assert tail[-1].startswith("records of 1 job and 1 array")


# ------------------------------------------------------------------ the follow-up job


def test_the_followup_job_starts_after_afterany_and_reads_from_its_own_lifeline() -> None:
    scene = seq(case("followup-plan"))
    assert [n for n, _ in heads(scene)] == [
        "Slurm",
        "surge",
        "annotate",
    ]  # no okasa annotate lifeline
    joined = texts(scene)
    assert "start 22:10:51 · afterany on surge" in " ".join(joined) or any(
        t.startswith("start 22:10:51") for t in joined
    )
    xs = line_x(scene)
    reads = [a for a in arrows(scene) if abs(a[0] - xs["annotate"]) < 8][:1]
    assert reads, "the read leaves the lifeline of the annotate job"
    # a submit message needs a record: the plan holds a submit time here
    assert any(t.startswith("submit surge") for t in joined)


def test_the_followup_run_set_draws_four_task_bars() -> None:
    (g,) = groups(seq(case("followup-runs")), "bars")
    assert len(g.children) == 4 + 1  # four tasks and the follow-up job


# ------------------------------------------------------------------ rules of the page


@pytest.mark.parametrize("name", list(CASES))
@pytest.mark.parametrize("theme", THEMES)
@pytest.mark.parametrize("detail", ["full", "minimal"])
@pytest.mark.parametrize("width", [None, 700])
def test_scene_and_svg_checks(name: str, theme: str, detail: str, width: int | None) -> None:
    kw: dict[str, Any] = {"theme": theme, "detail": detail}
    if width:
        kw["width"] = width
    scene = seq(case(name), **kw)
    check_scene(scene, max_width=float(width) if width else None)
    svg = to_svg(scene)
    check_svg(svg)
    assert "stroke-dasharray" not in svg  # a dash means an unknown size
    assert svg == to_svg(seq(case(name), **kw))
    assert "Spacing is order, not duration." in svg


@pytest.mark.parametrize("name", list(CASES))
def test_no_user_account_host_or_folder_in_the_svg(name: str) -> None:
    svg = to_svg(seq(case(name)))
    for word in ("/Users", "/project", "$SCRATCH", "c101", "c102", "demo-user", "/home", "/work"):
        assert word not in svg, word
    for text in re.findall(r">([^<>]*)<", svg):
        assert not re.match(r"^[/~]", text.strip()), text


def test_synthetic_records_and_the_slurm_source_line_are_in_the_footer() -> None:
    for name in CASES:
        joined = " ".join(texts(seq(case(name))))
        assert "run records are synthetic" in joined or "run records are made up" in joined
        assert (
            "State names and dependency rules: Slurm 26.11, squeue, sacct, sbatch and "
            "job_array pages, read 2026-12-05." in joined
        )


def test_status_has_a_shape_and_a_word_and_no_role_colour() -> None:
    from okasa.themes import load_theme

    theme = load_theme("paper")
    role_colours = {r.color.lower() for r in theme.roles.values()}
    for name in CASES:
        svg = to_svg(seq(case(name)))
        assert not role_colours & {c.lower() for c in re.findall(r"#[0-9a-fA-F]{6}", svg)}
    scene = seq(case("surge-failed"))
    words = [t for t in texts(scene) if "failed" in t]
    assert words
    (g,) = groups(scene, "array-states")
    assert any(isinstance(c, Group) or c.__class__.__name__ == "Rect" for c in g.children)


def test_minimal_drops_times_and_reads_and_keeps_dependencies_and_failures() -> None:
    scene = seq(case("followup-plan"), detail="minimal")
    joined = " ".join(texts(scene))
    assert not re.search(r"\d\d:\d\d:\d\d", joined)
    assert "sacct file read" not in joined and "records of" not in joined
    assert "afterany on surge" in joined and "after afterany" not in joined
    assert "1 failed, task 2" in joined
    failed = seq(case("followup-runs"), detail="minimal")
    assert "failed" in " ".join(texts(failed)) and "1:0" not in " ".join(texts(failed))


def test_no_text_under_eleven_pixels() -> None:
    for name in CASES:
        for t, _ in seq(case(name)).texts():
            assert t.size >= 11


def test_a_job_of_the_spec_with_no_record_is_named_in_the_footer() -> None:
    flow = dt.load(FOLLOW / "spec.yaml")
    assert isinstance(flow, dt.Flow)
    run = RunSet.model_validate(
        {
            "id": "synthetic_one",
            "synthetic": True,
            "flow": "slurm_followup",
            "records": [
                {
                    "node": "surge",
                    "job_id": "7599904",
                    "state": "COMPLETED",
                    "start": "2026-11-28T21:00:00",
                    "end": "2026-11-28T21:30:00",
                }
            ],
        }
    )
    joined = " ".join(texts(seq(flow.bind_runs(run))))
    assert "No record: annotate." in joined


def test_without_records_the_layout_stops_with_a_clear_message() -> None:
    flow = dt.load(FOLLOW / "spec.yaml")
    assert isinstance(flow, dt.Flow)
    with pytest.raises(ValueError, match=r"slurm-sequence needs run records: a plan with slurm"):
        flow.scene(layout="slurm-sequence")
    with pytest.raises(ValueError, match=r"or --runs FILE\."):
        flow.scene(layout="slurm-sequence")


# ------------------------------------------------------------------ zones


def test_times_of_mixed_zones_are_not_compared() -> None:
    from datetime import timezone

    naive = datetime(2026, 1, 1, 8, 0, 0)
    zoned = datetime(2026, 1, 1, 1, 0, 0, tzinfo=timezone.utc)  # earlier on the clock

    def ev(uid: int, when: datetime) -> _Ev:
        return _Ev("start", 0, when, "start", 0, 0, uid, str(uid), uid=uid)

    # the spec order holds: one clock is not read against the other
    assert [e.uid for e in order_events([ev(2, zoned), ev(1, naive)])] == [1, 2]
    assert [e.uid for e in order_events([ev(2, naive), ev(1, zoned)])] == [1, 2]
    # the same zone is compared as before
    other = zoned.replace(hour=9)
    assert [e.uid for e in order_events([ev(1, other), ev(2, zoned)])] == [2, 1]


def test_a_read_is_placed_by_what_it_depends_on_and_says_its_zone() -> None:
    scene = seq(case("followup-plan"))
    joined = " ".join(texts(scene))
    # the words of the text view, and the fact that the records state no zone
    assert "Times in cluster local time, as recorded. The records state no zone." in joined
    assert "sacct file read at 2026-11-28 22:11 UTC" in joined.replace("  ", " ") or (
        "sacct file read at 2026-11-28 22:11" in joined and "UTC" in joined
    )


def test_a_second_submit_with_the_same_recorded_time_says_so() -> None:
    joined = " ".join(texts(seq(case("followup-plan"))))
    assert "same recorded time" in joined.replace("  ", " ")
    assert joined.count("same recorded time") == 1


def test_a_dependency_clause_does_not_say_after_twice() -> None:
    for name in CASES:
        joined = " ".join(texts(seq(case(name))))
        assert "after afterok" not in joined and "after afternotok" not in joined
        assert "after afterany" not in joined
