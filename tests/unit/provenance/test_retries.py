"""A retry is part of its step, every storage path is a record, an unknown shape prints ``?``."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

import okasa as dt
from okasa.cli import main
from okasa.provenance import PlanDocument, find_plan, spec_plan
from okasa.provenance.retries import again_text, final_states, parse_ids, reruns
from okasa.provenance.runtext import run_lines
from okasa.scene import Scene
from okasa.spec import RunSet

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "retry"
SACCT = str(FIXTURES / "months.synthetic.sacct")


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    shutil.copy(FIXTURES / "months.yaml", tmp_path / "months.yaml")
    shutil.copy(FIXTURES / "unknown.yaml", tmp_path / "unknown.yaml")
    return tmp_path


@pytest.fixture
def plan_json(folder: Path) -> Path:
    path = folder / "plan.json"
    path.write_text(spec_plan(folder / "months.yaml").to_json(), encoding="utf-8")
    return path


def _annotate(path: Path, job: str, *extra: str, step: str = "monthly_mean") -> int:
    argv = ["annotate", str(path), "--slurm", job, "--slurm-file", SACCT, "--step", step]
    return main([*argv, *extra])


def _plan(path: Path) -> PlanDocument:
    found = find_plan(path)
    assert found is not None
    return found


@pytest.fixture
def retried(plan_json: Path) -> Path:
    assert _annotate(plan_json, "7601001") == 0
    assert _annotate(plan_json, "7601002", "--retry") == 0
    assert _annotate(plan_json, "7601003", step="combine") == 0
    return plan_json


@pytest.fixture
def flow(retried: Path, folder: Path) -> dt.Flow:
    loaded = dt.load(folder / "months.yaml")
    assert isinstance(loaded, dt.Flow)
    return loaded.bind_plan(retried)


def texts(scene: Scene) -> list[str]:
    return [t.plain for t, _ in scene.texts()]


# ------------------------------------------------------------------ annotate


def test_retry_keeps_the_step_record_and_stores_the_retry(retried: Path) -> None:
    step = _plan(retried).annotations.steps["monthly_mean"]
    assert step["slurm.job_id"] == "7601001"
    assert step["slurm.states"] == {"COMPLETED": 11, "FAILED": 1}
    (retry,) = step["slurm.retries"]
    assert retry["slurm.job_id"] == "7601002"
    assert retry["slurm.retry_of"] == "7"
    assert retry["slurm.states"] == {"COMPLETED": 1}
    assert "slurm.retries" not in retry


def test_retry_is_replaced_by_the_same_job(retried: Path) -> None:
    assert _annotate(retried, "7601002", "--retry") == 0
    assert len(_plan(retried).annotations.steps["monthly_mean"]["slurm.retries"]) == 1


def test_a_new_record_of_the_step_drops_its_retries(retried: Path) -> None:
    assert _annotate(retried, "7601001") == 0
    assert "slurm.retries" not in _plan(retried).annotations.steps["monthly_mean"]


def test_retry_of_for_a_job_that_is_not_an_array(plan_json: Path) -> None:
    assert _annotate(plan_json, "7601001") == 0
    assert _annotate(plan_json, "7601003", "--retry-of", "7") == 0
    (retry,) = _plan(plan_json).annotations.steps["monthly_mean"]["slurm.retries"]
    assert retry["slurm.retry_of"] == "7" and "slurm.states" not in retry


def test_retry_errors_change_nothing(plan_json: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert _annotate(plan_json, "7601001") == 0
    before = plan_json.read_text()
    assert _annotate(plan_json, "7601003", "--retry") == 2  # not an array, no task
    assert "--retry-of TASK" in capsys.readouterr().err
    assert _annotate(plan_json, "7601002", "--retry", step="combine") == 2  # no step record
    assert _annotate(plan_json, "7601002", "--retry-of", "x") == 2
    argv = ["annotate", str(plan_json), "--slurm", "7601002", "--slurm-file", SACCT, "--retry"]
    assert main(argv) == 2  # no step
    assert main(["annotate", str(plan_json), "--step", "monthly_mean", "--retry"]) == 2
    assert plan_json.read_text() == before


def test_python_api_takes_the_same_options(folder: Path) -> None:
    document = spec_plan(folder / "months.yaml")
    from okasa.provenance import slurm

    rows = slurm.parse_sacct(Path(SACCT).read_text())
    document.annotate("monthly_mean", slurm.record_from_rows(rows, "7601001"))
    record = slurm.record_from_rows(rows, "7601003")
    document.annotate("monthly_mean", record, retry=True, retry_of=7)
    (retry,) = document.annotations.steps["monthly_mean"]["slurm.retries"]
    assert retry["slurm.retry_of"] == "7"
    with pytest.raises(ValueError, match="belongs to a step"):
        document.annotate(None, record, retry=True, retry_of=7)


def test_ids_and_helpers() -> None:
    assert parse_ids("1-3,7") == [1, 2, 3, 7]
    assert parse_ids(7) == [7]
    with pytest.raises(ValueError):
        parse_ids("a")
    assert again_text({7: 2}) == "task 7 twice"
    assert again_text({3: 2, 7: 2, 9: 3}) == "tasks 3,7 twice, task 9 three times"


def test_final_states_and_reruns(retried: Path) -> None:
    values = _plan(retried).annotations.steps["monthly_mean"]
    assert dict(final_states(values)) == {"COMPLETED": 12}
    (run,) = reruns(values)
    assert (run.task, run.attempts) == (7, [("7601001", "FAILED"), ("7601002", "COMPLETED")])


# ------------------------------------------------------------------ RUN section


def test_run_section_has_a_row_for_the_retry(retried: Path) -> None:
    lines = run_lines(_plan(retried))
    text = "\n".join(lines)
    assert "1 FAILED      task 7" in text
    (row,) = [ln for ln in lines if "7601002_7" in ln]
    for part in ("COMPLETED", "0:0", "09:10:05", "0:05:00", "0.08", "596 MiB"):
        assert part in row
    assert any(ln.strip() == "retry of task 7. 12 of 12 tasks completed" for ln in lines)
    (total,) = [ln for ln in lines if ln.strip().startswith("total")]
    assert "3 jobs" in total and "1.05" in total and "0:16:00" in total
    assert lines.index(row) < next(i for i, ln in enumerate(lines) if "7601003" in ln)


def test_run_section_without_a_retry_is_as_before(plan_json: Path) -> None:
    _annotate(plan_json, "7601001")
    _annotate(plan_json, "7601003", step="combine")
    text = "\n".join(run_lines(_plan(plan_json)))
    assert "retry" not in text and "2 jobs" in text


def test_text_view_shows_the_retry(retried: Path) -> None:
    assert "retry of task 7. 12 of 12 tasks completed" in _plan(retried).text()


# ------------------------------------------------------------------ figures


def test_sequence_draws_the_retry_as_its_own_lifeline(flow: dt.Flow) -> None:
    said = texts(flow.scene(layout="slurm-sequence", detail="full"))
    for part in ("month · retry", "7601002", "array 7", "retry of task 7", "submit month · retry"):
        assert any(part in t for t in said), part
    assert any("start" in t and "afterany on month" in t for t in said)
    assert any(t.startswith("end") and "completed" in t for t in said)
    assert not any("mixed" in t for t in said)
    assert not any("13 of 12" in t for t in said)


def test_states_count_the_retry_and_say_the_task_ran_twice(flow: dt.Flow) -> None:
    said = texts(flow.scene(layout="slurm-states"))
    assert any("COMPLETED" in t for t in said)
    assert any(t == "13 · 1 job, 12 tasks" for t in said)
    footer = [t for t in said if t.startswith("Task 7 of month ran twice")]
    assert footer == ["Task 7 of month ran twice: FAILED in 7601001, COMPLETED in 7601002."]


def test_hpc_plan_card_says_completed_after_a_retry(flow: dt.Flow) -> None:
    said = texts(flow.scene(layout="hpc-plan"))
    assert any("12 of 12 completed after 1 retry" in t for t in said)
    assert not any("did not complete" in t for t in said)


def test_timeline_draws_the_retry_beside_the_array(flow: dt.Flow) -> None:
    said = texts(flow.scene(layout="timeline"))
    # how the first run ended, then how the retry left it, and the retry bar names its task
    joined = " ".join(said)  # the line wraps
    assert "11 completed, 1 failed, then 12 of 12 completed after 1 retry" in joined
    assert "retry · task 7" in said
    assert "12 tasks" in said
    assert not any(t == "2 tasks" for t in said)


# ------------------------------------------------------------------ run sets


def _run_set(folder: Path, again: bool) -> Path:
    records = []
    for n in range(1, 13):
        failed = n == 7
        records.append(
            {
                "node": "monthly_mean",
                "job_id": f"7601001_{n}",
                "task": n,
                "state": "FAILED" if failed else "COMPLETED",
                "start": f"2026-01-12T09:00:{10 + n:02d}",
                "end": f"2026-01-12T09:0{1 if failed else 5}:{10 + n:02d}",
            }
        )
    if again:
        records.append(
            {
                "node": "monthly_mean",
                "job_id": "7601002_7",
                "task": 7,
                "state": "COMPLETED",
                "start": "2026-01-12T09:10:05",
                "end": "2026-01-12T09:15:05",
            }
        )
    path = folder / ("again.runs.json" if again else "once.runs.json")
    doc = RunSet(id="months", synthetic=True, records=records)
    path.write_text(doc.model_dump_json(exclude_none=True), encoding="utf-8")
    return path


@pytest.mark.parametrize("layout", ["slurm-sequence", "timeline"])
def test_a_run_set_with_two_records_for_a_task_says_so(folder: Path, layout: str) -> None:
    loaded = dt.load(folder / "months.yaml")
    assert isinstance(loaded, dt.Flow)
    loaded.bind_runs(_run_set(folder, True))
    said = texts(loaded.scene(layout=layout, detail="full"))
    if layout == "slurm-sequence":
        assert any("13 records for 12 tasks: task 7 twice" in t for t in said)
    assert not any("13 of 12" in t for t in said)


def test_a_run_set_without_a_rerun_keeps_its_wording(folder: Path) -> None:
    loaded = dt.load(folder / "months.yaml")
    assert isinstance(loaded, dt.Flow)
    loaded.bind_runs(_run_set(folder, False))
    said = texts(loaded.scene(layout="slurm-sequence", detail="full"))
    assert not any("records for" in t for t in said)


def test_a_run_set_card_counts_the_last_record_of_a_task(folder: Path) -> None:
    loaded = dt.load(folder / "months.yaml")
    assert isinstance(loaded, dt.Flow)
    loaded.bind_runs(_run_set(folder, True))
    said = texts(loaded.scene(layout="hpc-plan"))
    assert any("12 of 12 completed after 1 retry" in t for t in said)


# ------------------------------------------------------------------ needs and orphans


def test_needs_lists_the_intermediate_path(
    folder: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    main(["needs", str(folder / "months.yaml"), "--json"])
    data = json.loads(capsys.readouterr().out)
    files = {f["path"]: f for f in data["files"]}
    assert files["scratch/parts"]["role"] == "derived"
    assert files["scratch/parts"]["writes"] == ["2.1"]
    assert files["scratch/parts"]["reads"] == ["2.2"]
    assert files["data/months"]["role"] == "source"
    assert files["result.zarr"]["role"] == "derived"


def test_needs_text_writes_before_reads(folder: Path, capsys: pytest.CaptureFixture[str]) -> None:
    main(["needs", str(folder / "months.yaml")])
    assert "writes 2.1, reads 2.2" in capsys.readouterr().out


def test_orphans_skip_the_files_of_an_intermediate_folder(
    retried: Path, folder: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (folder / "scratch" / "parts").mkdir(parents=True)
    for month in (1, 2, 3):
        (folder / "scratch" / "parts" / f"2025-{month:02d}.csv").write_text("a\n", encoding="utf-8")
    (folder / "scratch" / "july_test.csv").write_text("a\n", encoding="utf-8")
    (folder / "scratch" / "old").mkdir()
    (folder / "scratch" / "old" / "2025-07.csv").write_text("a\n", encoding="utf-8")
    main(["orphans", str(folder / "scratch"), "--plans", str(retried)])
    out = capsys.readouterr().out
    assert "july_test.csv" in out and "old/2025-07.csv" in out
    assert "parts/2025-01.csv" not in out


# ------------------------------------------------------------------ unknown shape


def test_an_unknown_shape_prints_a_question_mark(folder: Path) -> None:
    text = spec_plan(folder / "unknown.yaml").text()
    assert "3 c × 365 d → ?" in text
    assert "? → 3 c × 12 m" in text
    assert "→ 1" not in text and " 1 → " not in text
    rows = {ln.split()[0]: ln for ln in text.splitlines() if ln.strip()[:3] in ("2.1", "2.2")}
    assert rows["2.1"].split("  ")[-3:-1] == ["?", "?"] or rows["2.1"].count("?") >= 3
    assert rows["2.2"].count("?") >= 3 and "=" not in rows["2.2"].split("3 c × 12 m")[-1]
    assert "=" not in rows["2.1"].split("→")[-1]
    track = text[text.index("TRACK") :]
    cells = [ln.split() for ln in track.splitlines()[1:4]]
    assert [c[2:] for c in cells] == [["●", "?", "●"], ["●", "?", "·"], ["·", "?", "●"]]


def test_a_known_shape_is_not_a_question_mark(folder: Path) -> None:
    text = spec_plan(folder / "months.yaml").text()
    assert "3 c × 365 d → 3 c × 12 m" in text
    assert "→ ?" not in text


def test_other_layouts_do_not_draw_the_unknown_as_known(folder: Path) -> None:
    loaded = dt.load(folder / "unknown.yaml")
    assert isinstance(loaded, dt.Flow)
    metro = texts(loaded.scene(layout="metro"))
    assert not any("− city" in t or "− day" in t for t in metro)
    assert any(t == "2.1 · ?" for t in metro)
    ledger = texts(loaded.scene(layout="editorial"))
    assert "?" in ledger


def test_notation_does_not_call_a_dimension_unchanged_across_an_unknown_step(
    folder: Path,
) -> None:
    loaded = dt.load(folder / "unknown.yaml")
    assert isinstance(loaded, dt.Flow)
    said = " ".join(texts(loaded.scene(layout="notation")))
    assert "carried unchanged" not in said
    assert "not followed through a step that lists no dimensions" in said


def test_blocks_print_a_question_mark_for_a_step_with_unlisted_dimensions(folder: Path) -> None:
    loaded = dt.load(folder / "unknown.yaml")
    assert isinstance(loaded, dt.Flow)
    said = texts(loaded.scene(layout="blocks", theme="blueprint"))
    assert any(t.endswith("· ?") for t in said)
