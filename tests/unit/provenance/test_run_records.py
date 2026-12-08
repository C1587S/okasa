"""Run records shown: the RUN section, badges, PROV times, diff table and HPC cards (M4)."""

from __future__ import annotations

from pathlib import Path

import pytest

import okasa as dt
from okasa.adapters import read
from okasa.provenance import PlanDocument, load_plan, plan_for, runs_from_plan
from okasa.provenance.diff import diff_plans
from okasa.provenance.runtext import cpu_hours, duration, memory
from okasa.scene.execparts import run_summary
from okasa.spec.execution import RunRecord

ROOT = Path(__file__).resolve().parents[3]
CIL = ROOT / "tests" / "fixtures" / "adapters" / "cil_regionalization" / "plan.run.synthetic.json"
DSCIM = ROOT / "tests" / "fixtures" / "adapters" / "dscim" / "plan.run.synthetic.json"
CIL_CONFIG = (
    ROOT / "tests" / "fixtures" / "adapters" / "cil_regionalization" / "config.synthetic.toml"
)
FOLLOWUP = ROOT / "examples" / "slurm_followup"


def _cil_flow() -> dt.Flow:
    """The flow the adapter derives from the synthetic cil config."""
    return read(str(CIL_CONFIG), adapter="cil_regionalization").flow


def _words(scene: object) -> list[str]:
    return [t.plain for t, _ in scene.texts()]  # type: ignore[attr-defined]


def test_formats() -> None:
    assert duration(2468) == "0:41:08" and duration(129600) == "36:00:00"
    assert duration(None) == "?"
    assert memory(1.2 * 1024**3) == "1.2 GiB" and memory(412 * 1024**2) == "412 MiB"
    assert memory(16 * 1024**3) == "16 GiB"
    assert cpu_hours(0.001) == "< 0.01" and cpu_hours(5.481) == "5.48"
    assert cpu_hours(1204.2) == "1,204"


def test_run_section_of_the_cil_example() -> None:
    text = load_plan(CIL).text("brief")
    assert "RUN   slurm · synthetic · partition demo-cpu · 2026-11-28 · cluster local time" in text
    assert "7301102_[0-7]" in text and "7 COMPLETED  tasks 0-3,5-7" in text
    assert "1 FAILED     task 4" in text
    assert "+1d 00:14:02" in text  # a later day
    assert "PENDING      ·" in text  # did not start: no number
    total = next(line for line in text.splitlines() if line.strip().startswith("total"))
    assert "4 jobs" in total and "2:18:31" in total and "7.9 GiB" in total
    assert "max RSS: peak of one task over all job steps, sampled every 30 s" in text
    assert text.index("RUN") < text.index("Concept") if "Concept" in text else True


def test_run_section_order_notes_and_width() -> None:
    document = load_plan(CIL)
    text = document.text("default", 80)
    assert text.index("TRACK") < text.index("RUN   slurm") < text.index("NOTES")
    notes = text[text.index("NOTES") :]
    assert "  run  git.commit    a1b2c3d" in notes
    assert "  2.2  user.note     task 4 hit one node." in notes
    assert "slurm." not in notes
    run = text[text.index("RUN   slurm") : text.index("NOTES")]
    assert all(len(line) <= 80 for line in run.splitlines())


def test_dscim_has_several_partitions_and_a_zone() -> None:
    text = load_plan(DSCIM).text("brief")
    head = next(line for line in text.splitlines() if line.startswith("RUN"))
    assert "partitions demo-bigmem, demo-cpu" in head and head.endswith("· UTC")
    assert "partition" in text and "OUT_OF_MEMORY" in text and "TIMEOUT" in text


def test_no_slurm_keys_no_run_section() -> None:
    document = load_plan(CIL)
    document.annotations.steps = {}
    assert "RUN" not in document.text()


def test_write_time_only_case() -> None:
    document = load_plan(CIL)
    document.annotations.steps = {}
    document.annotate(
        None,
        {
            "slurm.job_id": "4812290",
            "slurm.partition": "caslake",
            "slurm.start": "2026-11-28T21:58:02+00:00",
            "slurm.state": "RUNNING",
            "slurm.source": "env",
        },
    )
    text = document.text("brief")
    assert "RUNNING" in text and "run   4812290" in text
    assert "The job had not ended." in text
    assert "okasa annotate out/synthetic_extensive_rcp85.parquet --slurm 4812290" in text
    assert "elapsed: " not in text


def test_long_note_wraps_and_never_cuts() -> None:
    document = load_plan(CIL)
    long = "word " * 40
    document.annotate(None, {"user.note": long.strip()})
    lines = document.text("default", 80).splitlines()
    kept = " ".join(line.strip() for line in lines[lines.index("NOTES") :] if "word" in line)
    assert kept.count("word") == 40 and all(len(line) <= 80 for line in lines if "word" in line)


def test_diff_lists_annotations_without_changing_sameness() -> None:
    a, b = load_plan(CIL), load_plan(CIL)
    b.annotate(None, {"user.purpose": "another"})
    b.annotate("apply", {"slurm.state": "FAILED"})
    diff = diff_plans(a, b)
    assert diff.same and diff.annotations
    keys = {(c.detail, c.what) for c in diff.annotations}
    assert ("run", "user.purpose") in keys and ("2.2", "slurm.state") in keys
    text = diff.text()
    assert "ANNOTATIONS" in text and text.rstrip().endswith("the figure does not mark them.")
    assert text.index("No difference") < text.index("ANNOTATIONS")


def test_array_tasks_have_no_invented_times() -> None:
    runs = runs_from_plan(load_plan(CIL))
    assert runs is not None and runs.synthetic
    tasks = [r for r in runs.records if r.job_id.startswith("7301102:")]
    assert len(tasks) == 8 and all(r.start is None and r.end is None for r in tasks)
    assert run_summary(tasks, False) == "7 completed, 1 failed"


def test_states_that_imply_a_run_do_not_read_as_idle() -> None:
    done = RunRecord(node="n", job_id="1", state="COMPLETED")
    assert run_summary([done], False) == "completed"
    gone = RunRecord(node="n", job_id="2", state="CANCELLED", exit_code="0:15")
    assert run_summary([gone], False) == "cancelled"
    never = RunRecord(node="n", job_id="3", state="CANCELLED")
    assert run_summary([never], False) == "cancelled (did not start)"


def test_badges_in_a_figure() -> None:
    flow = _cil_flow()
    flow.bind_plan(load_plan(CIL))
    scene = flow.scene(layout="mission")
    words = _words(scene)
    assert "0:05:12 · 1.2 GiB" in words and "span 0:42:18 · 7.9 GiB" in words
    assert "1 of 8 failed" in words and "cancelled" in words and "pending" in words
    assert any(w.startswith("Badges: recorded elapsed") for w in words)
    assert "Synthetic run records." in words
    minimal = _words(flow.scene(layout="mission", detail="minimal"))
    assert "0:05:12 · 1.2 GiB" not in minimal and "1 of 8 failed" in minimal


def test_no_badges_without_records() -> None:
    flow = _cil_flow()
    plan = load_plan(CIL)
    plan.annotations.steps = {}
    flow.bind_plan(plan)
    assert not any("Badges:" in w for w in _words(flow.scene(layout="mission")))


def _followup() -> tuple[dt.Flow, PlanDocument]:
    flow = dt.load(FOLLOWUP / "spec.yaml")
    document = plan_for(flow.model())
    document.annotate(
        "surge",
        {
            "slurm.job_id": "5502",
            "slurm.states": {"COMPLETED": 3, "FAILED": 1},
            "slurm.tasks": 4,
            "slurm.task_elapsed_max_s": 2468,
            "slurm.max_rss_bytes": int(7.9 * 1024**3),
            "slurm.start": "2026-11-28T10:10:00",
        },
    )
    return flow, document


@pytest.mark.parametrize("layout", ["hpc-plan", "hpc-swimlanes"])
def test_hpc_cards_say_recorded_or_requested(layout: str) -> None:
    flow, document = _followup()
    plain = " ".join(_words(flow.scene(layout=layout)))  # a resource line may wrap
    assert "requested 4:00:00" in plain and "recorded 0" not in plain
    assert "requested: the walltime" not in plain
    flow.bind_plan(document)
    scene = flow.scene(layout=layout)
    words = _words(scene)
    joined = " ".join(words)
    assert "longest task 0:41:08" in joined and "of 4:00:00" in joined
    assert "max RSS per task 7.9 GiB" in joined
    assert "requested 0:05:00" in joined  # the follow-up job has no record
    assert any(w.startswith("requested: the walltime of the plan") for w in words)
    assert not any("Badges:" in w for w in words)  # the HPC layouts print no badge


def test_render_command_draws_badges(tmp_path: Path) -> None:
    from okasa.cli import main

    out = tmp_path / "f.svg"
    assert main(["render", str(CIL), "--layout", "mission", "-o", str(out)]) == 0
    assert "Badges: recorded elapsed" in out.read_text(encoding="utf-8")


# ---------------------------------------------------------------- PROV


def test_prov_times_and_attributes_round_trip(tmp_path: Path) -> None:
    pm = pytest.importorskip("prov.model")
    from prov.model import ProvDocument

    record = load_plan(DSCIM).to_prov()
    activities = {str(a.identifier): a for a in record.get_records(pm.ProvActivity)}
    fit = activities["step:fit"]
    assert fit.get_startTime().isoformat() == "2026-11-28T14:14:00+00:00"
    assert fit.get_endTime().isoformat() == "2026-11-28T18:14:00+00:00"
    assert "run:plan" in activities  # the run holds notes and no job id
    attrs = {str(k): v for k, v in fit.attributes}
    assert attrs["okasa:slurm.elapsed_s"] == 14400 and attrs["okasa:user.note"]
    assert "okasa:slurm.start" not in attrs
    for fmt in ("json", "xml"):
        text = record.serialize(None, format=fmt)
        again = ProvDocument.deserialize(content=text, format=fmt)
        back = {str(a.identifier): a for a in again.get_records(pm.ProvActivity)}
        assert back["step:fit"].get_startTime().isoformat() == "2026-11-28T14:14:00+00:00"
        assert back["step:fit"].get_endTime() is not None


def test_prov_naive_times_stay_naive_and_run_activity_has_job_id() -> None:
    pm = pytest.importorskip("prov.model")
    document = load_plan(CIL)
    document.annotate(
        None, {"slurm.job_id": "4812290", "slurm.start": "2026-11-28T21:58:02", "slurm.state": "X"}
    )
    activities = {str(a.identifier): a for a in document.to_prov().get_records(pm.ProvActivity)}
    run = activities["run:4812290"]
    assert run.get_startTime().isoformat() == "2026-11-28T21:58:02"
    assert run.get_startTime().tzinfo is None and run.get_endTime() is None
    start = activities["step:subtract"].get_startTime()
    assert start.isoformat() == "2026-11-28T21:58:02" and start.tzinfo is None


def test_not_stored_names() -> None:
    from okasa.provenance.slurm import NOT_STORED

    assert NOT_STORED == (
        "User", "Account", "WorkDir", "SubmitLine", "NodeList", "Cluster", "MaxRSSNode", "JobName"
    )  # fmt: skip


def test_array_count_on_the_badge_unless_a_status_line_gives_it() -> None:
    from okasa.provenance.runtext import run_rows
    from okasa.scene.badges import _numbers, _wrap

    plan = load_plan(CIL)
    rows = {r.node: r for r in run_rows(plan)}
    assert _numbers(rows["apply"]) == "span 0:42:18 · 7.9 GiB"  # "1 of 8 failed" gives it
    plan.annotations.steps["apply"]["slurm.states"] = {"COMPLETED": 8}
    rows = {r.node: r for r in run_rows(plan)}
    text = _numbers(rows["apply"])
    assert text == "span 0:42:18 · 7.9 GiB · 8 tasks"
    assert _wrap(text, 400) == [text]
    assert _wrap(text, 190) == ["span 0:42:18 · 7.9 GiB ·", "8 tasks"]  # never inside a part


def _followup_example() -> dt.Flow:
    flow = dt.load(FOLLOWUP / "spec.yaml")
    text = (FOLLOWUP / "plan.run.synthetic.json").read_text("utf-8")
    flow.bind_plan(PlanDocument.from_json(text))
    return flow


def test_mode_badge_names_the_run_records() -> None:
    flow, document = _followup()
    flow.bind_plan(document)
    assert "CONCEPT · run records, no data files" in _words(flow.scene(layout="hpc-plan"))
    flow = _followup_example()
    for layout in ("hpc-plan", "hpc-swimlanes", "timeline"):
        words = _words(flow.scene(layout=layout))
        assert "CONCEPT · synthetic run records, no data files" in words, layout
        assert "CONCEPT · no data read" not in words


def test_timeline_draws_plan_records_one_bar_per_step() -> None:
    from okasa.scene.primitives import Group

    scene = _followup_example().scene(layout="timeline")
    assert "span · 4 tasks" in _words(scene)
    runs = [g for g, _, _ in scene.walk() if isinstance(g, Group) and g.role == "run"]
    spans = [g for g in runs if g.data["mark"] == "span"]
    assert len(spans) == 1 and len(runs) == 2  # one per step
    rect = next(i for i in spans[0].children if i.__class__.__name__ == "Rect")
    assert rect.style.fill == scene.theme.colors.card
    assert rect.style.stroke == scene.theme.colors.ink
