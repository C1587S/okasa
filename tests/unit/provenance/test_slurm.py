"""Slurm records: the sacct parser, the allowlist, the environment capture."""

from __future__ import annotations

import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pytest

from okasa.provenance import PlanDocument, capture_env, parse_sacct, plan, record_from_rows
from okasa.provenance.annotate import SLURM_KEYS
from okasa.provenance.slurm import (
    SlurmError,
    _bytes,
    _seconds,
    _state,
    _time,
    is_final,
    is_synthetic,
    run_sacct,
    runs_from_plan,
    selector_from_record,
)
from okasa.scene.execparts import run_summary
from tests.unit.provenance.conftest import CIL, RUN_TIME

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "slurm"


def _rows(name: str) -> list[dict[str, Any]]:
    return parse_sacct((FIXTURES / name).read_text(encoding="utf-8"))


def test_every_fixture_says_synthetic() -> None:
    files = sorted(FIXTURES.glob("*.txt"))
    assert len(files) >= 6
    for file in files:
        assert is_synthetic(file.read_text(encoding="utf-8")), file.name
    assert not is_synthetic("JobID|State\n1|COMPLETED\n")


# ------------------------------------------------------------------ values


@pytest.mark.parametrize(
    ("text", "seconds"),
    [
        ("00:00.001", 0.001),
        ("05:12:30.250", 18750.25),
        ("1-02:03:04.5", 86400 + 7384.5),
        ("12:30", 750.0),
        ("", None),
    ],
)
def test_total_cpu(text: str, seconds: float | None) -> None:
    assert _seconds(text) == seconds


@pytest.mark.parametrize(
    ("text", "size"),
    [
        ("512", 512),
        ("2K", 2048),
        ("1M", 1024**2),
        ("1.5G", 1.5 * 1024**3),
        ("2T", 2 * 1024**4),
        ("1P", 1024**5),
        ("", None),
    ],
)
def test_memory_units_are_powers_of_1024(text: str, size: int | None) -> None:
    assert _bytes(text) == size


def test_memory_that_is_not_a_size_is_an_error() -> None:
    with pytest.raises(SlurmError, match="memory size"):
        _bytes("lots")


def test_legacy_memory_per_cpu_and_per_node() -> None:
    assert _bytes("4000Mc", cpus=4) == 4 * 4000 * 1024**2
    assert _bytes("16Gn", nodes=2) == 2 * 16 * 1024**3


@pytest.mark.parametrize(
    ("text", "code"),
    [
        ("COMPLETED", "COMPLETED"),
        ("CANCELLED by 1234", "CANCELLED"),
        ("TIMEOUT+", "TIMEOUT"),
        ("CANCELLED+ by 5", "CANCELLED"),
    ],
)
def test_state_loses_its_detail(text: str, code: str) -> None:
    assert _state(text) == code


@pytest.mark.parametrize(
    ("text", "iso"),
    [
        ("2026-11-20T08:00:00", "2026-11-20T08:00:00"),
        ("2026-11-20T08:00:00+0530", "2026-11-20T08:00:00+05:30"),
        ("2026-11-20T08:00:00-0800", "2026-11-20T08:00:00-08:00"),
        ("2026-11-20T08:00:00+00:00", "2026-11-20T08:00:00+00:00"),
        ("Unknown", None),
        ("None", None),
        ("", None),
    ],
)
def test_times(text: str, iso: str | None) -> None:
    assert _time(text) == iso


def test_a_bad_time_is_an_error() -> None:
    with pytest.raises(SlurmError, match="ISO 8601"):
        _time("yesterday")


# ------------------------------------------------------------------ parser


def test_parse_skips_comments_and_needs_a_header() -> None:
    rows = parse_sacct("# comment\n\nJobID|State|Start\n# more\n7|RUNNING+|Unknown\n")
    assert rows == [{"JobID": "7", "State": "RUNNING", "Start": None}]
    with pytest.raises(SlurmError, match="header"):
        parse_sacct("# only a comment\n")
    with pytest.raises(SlurmError, match="JobID"):
        parse_sacct("State|Start\nA|B\n")


def test_parse_converts_the_known_columns() -> None:
    job, batch, extern = _rows("single_job.txt")
    assert job["ElapsedRaw"] == 2468 and job["CPUTimeRAW"] == 19744
    assert job["TotalCPU"] == pytest.approx(18750.25)
    assert job["ReqMem"] == 16000 * 1024**2 and job["MaxRSS"] is None
    assert batch["MaxRSS"] == 2097152 * 1024 and extern["MaxRSS"] == 1024 * 1024


# ------------------------------------------------------------------ records


def test_a_single_job() -> None:
    rec = record_from_rows(_rows("single_job.txt"), "900101")
    assert rec == {
        "slurm.job_id": "900101",
        "slurm.state": "COMPLETED",
        "slurm.exit_code": "0:0",
        "slurm.partition": "demo-short",
        "slurm.nodes": 1,
        "slurm.cpus": 8,
        "slurm.start": "2026-11-20T08:00:00+00:00",
        "slurm.end": "2026-11-20T08:41:08+00:00",
        "slurm.elapsed_s": 2468,
        "slurm.cpu_used_s": 18750.25,
        "slurm.cpu_hours": round(19744 / 3600, 6),
        "slurm.max_rss_bytes": 2097152 * 1024,
        "slurm.req_mem_bytes": 16000 * 1024**2,
    }


def test_a_step_reads_its_own_row() -> None:
    rec = record_from_rows(_rows("steps.txt"), "900300.1")
    assert rec["slurm.state"] == "CANCELLED"
    assert rec["slurm.job_step"] == "1"
    assert rec["slurm.elapsed_s"] == 300 and rec["slurm.max_rss_bytes"] == 1024 * 1024
    assert rec["slurm.partition"] == "demo-short"
    assert rec["slurm.req_mem_bytes"] == 32 * 1024**3
    batch = record_from_rows(_rows("steps.txt"), "900300.batch")
    assert batch["slurm.nodes"] == 1 and batch["slurm.max_rss_bytes"] == 512000 * 1024


def test_a_job_takes_the_largest_memory_of_its_steps() -> None:
    rec = record_from_rows(_rows("steps.txt"), "900300")
    assert rec["slurm.max_rss_bytes"] == 4194304 * 1024
    assert rec["slurm.cpu_used_s"] == pytest.approx(86400 + 2 * 3600 + 184.5)
    assert rec["slurm.cpu_hours"] == 16.0
    assert "slurm.job_step" not in rec


def test_an_array_is_one_record() -> None:
    rec = record_from_rows(_rows("array_mixed.txt"), "900200")
    assert rec["slurm.job_id"] == "900200"
    assert rec["slurm.array_task"] == "0-7" and rec["slurm.tasks"] == 8
    assert rec["slurm.states"] == {"COMPLETED": 6, "FAILED": 1, "TIMEOUT": 1}
    assert rec["slurm.start"] == "2026-11-20T09:00:00+00:00"
    assert rec["slurm.end"] == "2026-11-20T09:27:00+00:00"
    assert rec["slurm.elapsed_s"] == 27 * 60
    assert rec["slurm.task_ids"] == {"COMPLETED": "0-5", "FAILED": "6", "TIMEOUT": "7"}
    assert rec["slurm.task_elapsed_max_s"] == 1200
    assert rec["slurm.exit_code"] == "1:0", "the first code other than 0:0, in task order"
    assert rec["slurm.cpus"] == 4
    assert rec["slurm.max_rss_bytes"] == 3145728 * 1024
    assert "slurm.state" not in rec
    assert not is_final({"slurm.states": {"RUNNING": 1, "COMPLETED": 2}})
    assert is_final(rec)


def test_array_cpu_hours_are_summed() -> None:
    rec = record_from_rows(_rows("array_mixed.txt"), "900200")
    assert rec["slurm.cpu_hours"] == pytest.approx((6 * 2400 + 360 + 4800) / 3600, abs=1e-5)


def test_one_task_of_an_array() -> None:
    rec = record_from_rows(_rows("array_mixed.txt"), "900200_6")
    assert rec["slurm.state"] == "FAILED" and rec["slurm.array_task"] == 6
    assert rec["slurm.max_rss_bytes"] == 524288 * 1024
    assert "slurm.states" not in rec
    step = record_from_rows(_rows("array_mixed.txt"), "900200_7.batch")
    assert step["slurm.state"] == "CANCELLED" and step["slurm.job_step"] == "batch"
    with pytest.raises(SlurmError, match="step"):
        record_from_rows(_rows("array_mixed.txt"), "900200.batch")


def test_pending_tasks_in_a_group_count_as_tasks() -> None:
    rows = parse_sacct(
        "JobID|State|Start|End\n5_0|COMPLETED|2026-01-01T00:00:00|2026-01-01T00:01:00\n"
        "5_[1-3%2]|PENDING|Unknown|Unknown\n"
    )
    rec = record_from_rows(rows, "5")
    assert rec["slurm.tasks"] == 4 and rec["slurm.array_task"] == "0-3"
    assert rec["slurm.states"] == {"COMPLETED": 1, "PENDING": 3}
    assert "slurm.end" in rec


def test_legacy_req_mem_uses_the_cpu_count() -> None:
    rec = record_from_rows(_rows("legacy_reqmem.txt"), "900400")
    assert rec["slurm.req_mem_bytes"] == 4 * 4000 * 1024**2
    assert rec["slurm.start"] == "2026-11-22T12:00:00"


def test_a_heterogeneous_job_is_refused() -> None:
    with pytest.raises(SlurmError, match="heterogeneous"):
        record_from_rows(_rows("heterogeneous.txt"), "900500")
    with pytest.raises(SlurmError, match="heterogeneous"):
        record_from_rows(_rows("single_job.txt"), "900500+0")


def test_a_job_without_rows_is_an_error() -> None:
    with pytest.raises(SlurmError, match="no rows for job 1"):
        record_from_rows(_rows("single_job.txt"), "1")
    with pytest.raises(SlurmError, match="not a job id"):
        record_from_rows(_rows("single_job.txt"), "abc")


def test_the_allowlist_holds_back_user_account_folder_nodes_and_name() -> None:
    rec = record_from_rows(_rows("extra_columns.txt"), "900600")
    assert set(rec) <= SLURM_KEYS
    blob = json.dumps(rec)
    for secret in ("demo-user", "demo-acct", "/work/demo", "node[01-02]", "demo-job"):
        assert secret not in blob


def test_an_include_is_stored_and_named() -> None:
    rec = record_from_rows(_rows("extra_columns.txt"), "900600", include=["account", "WorkDir"])
    assert rec["slurm.account"] == "demo-acct" and rec["slurm.workdir"] == "run1"
    assert rec["slurm.included"] == ["Account", "WorkDir"]


def test_an_include_that_is_not_in_the_file_is_an_error() -> None:
    with pytest.raises(SlurmError, match="no column 'Cluster'"):
        record_from_rows(_rows("single_job.txt"), "900101", include=["Cluster"])
    with pytest.raises(SlurmError, match="already"):
        record_from_rows(_rows("single_job.txt"), "900101", include=["Partition"])


def test_an_included_record_passes_the_plan_checks() -> None:
    rec = record_from_rows(_rows("extra_columns.txt"), "900600", include=["User", "WorkDir"])
    document = _document()
    document.annotate("apply", rec)
    assert document.annotations.steps["apply"]["slurm.user"] == "demo-user"


# ------------------------------------------------------------------ run_sacct


class _Runner:
    def __init__(self, *results: subprocess.CompletedProcess[str]) -> None:
        self.results = list(results)
        self.calls: list[tuple[list[str], dict[str, str]]] = []

    def __call__(self, command: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        self.calls.append((command, kwargs["env"]))
        return self.results.pop(0)


def _done(code: int, out: str = "", err: str = "") -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess([], code, out, err)


def test_run_sacct_builds_the_command() -> None:
    runner = _Runner(_done(0, "JobID\n"))
    assert run_sacct("123_4.batch", fields=["Account"], runner=runner) == "JobID\n"
    command, env = runner.calls[0]
    assert command[:3] == ["sacct", "-j", "123_4"]
    assert "--array" in command and "--parsable2" in command and "--units=K" in command
    assert command[-1].startswith("--format=JobID,State") and command[-1].endswith(",Account")
    assert env["SLURM_TIME_FORMAT"] == "%Y-%m-%dT%H:%M:%S%z"


def test_run_sacct_retries_without_array() -> None:
    runner = _Runner(_done(1, err="unrecognized option '--array'"), _done(0, "ok"))
    assert run_sacct("9", runner=runner) == "ok"
    assert "--array" in runner.calls[0][0] and "--array" not in runner.calls[1][0]


def test_run_sacct_errors_are_clear() -> None:
    with pytest.raises(SlurmError, match="sacct failed: boom"):
        run_sacct("9", runner=_Runner(_done(1, err="x"), _done(1, err="boom")))

    def missing(command: list[str], **kwargs: Any) -> Any:
        raise FileNotFoundError("sacct")

    with pytest.raises(SlurmError, match="sacct was not found"):
        run_sacct("9", runner=missing)


# ------------------------------------------------------------------ environment


def test_capture_env_reads_only_the_listed_variables() -> None:
    env = {
        "SLURM_JOB_ID": "5001",
        "SLURM_ARRAY_JOB_ID": "5000",
        "SLURM_ARRAY_TASK_ID": "3",
        "SLURM_JOB_PARTITION": "demo-array",
        "SLURM_JOB_NUM_NODES": "2",
        "SLURM_JOB_START_TIME": "1795420800",
        "SLURM_STEP_ID": "0",
        "USER": "demo-user",
        "SLURM_JOB_ACCOUNT": "demo-acct",
        "SLURM_SUBMIT_DIR": "/work/demo/submit",
        "SLURMD_NODENAME": "node07",
        "SLURM_JOB_NODELIST": "node[07-08]",
        "SLURM_CLUSTER_NAME": "democluster",
        "SLURM_SUBMIT_HOST": "login1",
    }
    rec = capture_env(env)
    assert rec == {
        "slurm.job_id": "5000",
        "slurm.array_task": 3,
        "slurm.partition": "demo-array",
        "slurm.nodes": 2,
        "slurm.start": "2026-11-23T08:00:00+00:00",
        "slurm.job_step": "0",
        "slurm.state": "RUNNING",
        "slurm.source": "env",
        "slurm.read_at": rec["slurm.read_at"],
    }
    assert rec["slurm.read_at"].endswith("+00:00")
    blob = json.dumps(rec)
    for secret in (
        "demo-user",
        "demo-acct",
        "/work/demo",
        "node07",
        "node[07",
        "democluster",
        "login1",
    ):
        assert secret not in blob


def test_capture_env_is_none_outside_a_job() -> None:
    assert capture_env({"USER": "demo-user"}) is None
    when = datetime(2026, 11, 29, 6, 0, 0, 5, tzinfo=timezone.utc)
    assert capture_env({"SLURM_JOB_ID": "7"}, now=when) == {
        "slurm.job_id": "7",
        "slurm.state": "RUNNING",
        "slurm.source": "env",
        "slurm.read_at": "2026-11-29T06:00:00+00:00",
    }


def test_stamp_adds_the_env_record_inside_a_job(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from okasa.provenance import find_plan

    document = _document()
    monkeypatch.setenv("SLURM_JOB_ID", "77")
    monkeypatch.setenv("SLURM_JOB_PARTITION", "demo-short")
    monkeypatch.setenv("USER", "demo-user")
    path = tmp_path / "out.csv"
    path.write_text("a\n1\n", encoding="utf-8")
    document.stamp(path)
    found = find_plan(path)
    assert found is not None
    assert found.annotations.run["slurm.job_id"] == "77"
    assert "demo-user" not in path.with_name("out.csv.plan.json").read_text(encoding="utf-8")
    assert not document.annotations, "the plan that was passed is not changed"
    document.stamp(path, slurm=False)
    assert not find_plan(path).annotations  # type: ignore[union-attr]
    # A plan that has a run record keeps it.
    document.annotate(None, {"slurm.job_id": "1", "slurm.source": "sacct"})
    document.stamp(path)
    assert find_plan(path).annotations.run["slurm.job_id"] == "1"  # type: ignore[union-attr]


# ------------------------------------------------------------------ run sets


def _document() -> PlanDocument:
    return plan(CIL, adapter="cil_regionalization", run_time=RUN_TIME)


def test_runs_from_plan_none_without_records() -> None:
    document = _document()
    document.annotate(None, {"slurm.job_id": "1"})
    assert runs_from_plan(document) is None


def test_runs_from_plan_for_jobs_and_arrays() -> None:
    document = _document()
    document.annotate("apply", record_from_rows(_rows("single_job.txt"), "900101"))
    document.annotate("quantiles", record_from_rows(_rows("array_mixed.txt"), "900200"))
    document.annotate(
        "hist", {**record_from_rows(_rows("single_job.txt"), "900101"), "slurm.synthetic": True}
    )
    runs = runs_from_plan(document)
    assert runs is not None and runs.synthetic
    by_node: dict[str, list[Any]] = {}
    for record in runs.records:
        by_node.setdefault(record.node, []).append(record)
    assert set(by_node) == {"apply", "quantiles", "hist"}
    (one,) = by_node["hist"]
    assert one.state == "COMPLETED" and one.elapsed == 2468 and one.host is None
    assert one.max_rss == 2097152 * 1024 and one.scope == "job"
    assert by_node["apply"][0].job_id == "900101@apply", "ids stay unique"
    tasks = by_node["quantiles"]
    assert len(tasks) == 8 and all(t.host is None and t.elapsed is None for t in tasks)
    assert run_summary(tasks, False) == "6 completed, 1 failed, 1 timeout"
    assert "did not start" not in run_summary(tasks, False)  # type: ignore[operator]


def test_runs_from_plan_for_one_task_keeps_its_number() -> None:
    document = _document()
    document.annotate("apply", record_from_rows(_rows("array_mixed.txt"), "900200_6.batch"))
    runs = runs_from_plan(document)
    assert runs is not None and not runs.synthetic
    (rec,) = runs.records
    assert rec.job_id == "900200_6" and rec.task == 6 and rec.state == "FAILED"
    assert rec.scope == "step"


def test_selector_from_a_stored_record() -> None:
    assert selector_from_record({"slurm.job_id": "5"}) == "5"
    assert selector_from_record({"slurm.job_id": "5", "slurm.array_task": 2}) == "5_2"
    assert selector_from_record({"slurm.job_id": "5", "slurm.array_task": "0-7"}) == "5"
    assert (
        selector_from_record(
            {"slurm.job_id": "5", "slurm.array_task": 2, "slurm.job_step": "batch"}
        )
        == "5_2.batch"
    )
    with pytest.raises(SlurmError, match="no stored"):
        selector_from_record({})


# ------------------------------------------------------------------ submit time

SUBMIT = (
    "JobID|State|ExitCode|Partition|NNodes|AllocCPUS|Submit|Start|End\n"
    "900800|COMPLETED|0:0|demo|1|1|2026-11-28T21:00:00+0000|2026-11-28T21:01:00+0000|"
    "2026-11-28T21:05:00+0000\n"
    "900801_0|COMPLETED|0:0|demo|1|1|2026-11-28T21:00:30|2026-11-28T21:02:00|2026-11-28T21:06:00\n"
    "900801_1|FAILED|1:0|demo|1|1|2026-11-28T21:00:10|2026-11-28T21:03:00|2026-11-28T21:04:00\n"
    "900802|PENDING|0:0|demo|1|0|2026-11-28T21:00:00|Unknown|Unknown\n"
)


def test_submit_is_on_the_allowlist_and_is_an_iso_time() -> None:
    assert "slurm.submit" in SLURM_KEYS
    rows = parse_sacct(SUBMIT)
    rec = record_from_rows(rows, "900800")
    assert rec["slurm.submit"] == "2026-11-28T21:00:00+00:00"  # the zone is kept
    assert set(rec) <= SLURM_KEYS


def test_an_array_keeps_its_first_submit_and_a_pending_job_keeps_its_submit() -> None:
    rows = parse_sacct(SUBMIT)
    assert record_from_rows(rows, "900801")["slurm.submit"] == "2026-11-28T21:00:10"
    pending = record_from_rows(rows, "900802")
    assert pending["slurm.submit"] == "2026-11-28T21:00:00" and "slurm.start" not in pending


def test_a_file_without_a_submit_column_gives_no_submit() -> None:
    assert "slurm.submit" not in record_from_rows(_rows("single_job.txt"), "900101")


def test_the_sacct_command_asks_for_submit_and_nothing_that_names_a_person() -> None:
    from okasa.provenance.slurm import FORMAT_FIELDS, NOT_STORED

    assert "Submit" in FORMAT_FIELDS
    assert not set(NOT_STORED) & set(FORMAT_FIELDS)
