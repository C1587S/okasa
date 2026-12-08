"""``okasa annotate``: notes, Slurm records from a file and from a fake sacct."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from okasa.cli import main
from okasa.provenance import PlanDocument, find_plan, plan
from tests.unit.provenance.conftest import CIL, RUN_TIME

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "slurm"


@pytest.fixture
def plan_json(tmp_path: Path) -> Path:
    document = plan(CIL, adapter="cil_regionalization", run_time=RUN_TIME)
    path = tmp_path / "plan.json"
    path.write_text(document.to_json(), encoding="utf-8")
    return path


def _plan(path: Path) -> PlanDocument:
    found = find_plan(path)
    assert found is not None
    return found


def test_set_and_unset_on_a_plan_file(plan_json: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code = main(["annotate", str(plan_json), "--set", "user.note=first run", "--set", "user.n=3"])
    assert code == 0
    assert capsys.readouterr().out.strip() == "annotated the run of plan.json: 2 set, 0 removed"
    assert _plan(plan_json).annotations.run == {"user.note": "first run", "user.n": 3}
    assert json.loads(plan_json.read_text())["format_version"] == 1
    assert main(["annotate", str(plan_json), "--unset", "user.n", "--unset", "user.note"]) == 0
    assert "annotations" not in json.loads(plan_json.read_text())


def test_a_value_that_is_json_stays_json(plan_json: Path) -> None:
    main(["annotate", str(plan_json), "--set", 'user.a={"b": [1, 2]}', "--set", "user.t=true"])
    assert _plan(plan_json).annotations.run == {"user.a": {"b": [1, 2]}, "user.t": True}


def test_errors_exit_2_and_change_nothing(
    plan_json: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    before = plan_json.read_text()
    for argv in (
        ["--set", "other.a=1"],
        ["--set", "user.a=/abs/path"],
        ["--set", "nokey"],
        ["--step", "nope", "--set", "user.a=1"],
        [],
        ["--slurm-file", str(FIXTURES / "single_job.txt")],
        ["--slurm-include", "User"],
    ):
        assert main(["annotate", str(plan_json), *argv]) == 2, argv
    assert plan_json.read_text() == before
    assert "okasa:" in capsys.readouterr().err
    assert main(["annotate", str(plan_json.parent / "none.json"), "--set", "user.a=1"]) == 2


def test_slurm_file_on_a_step(plan_json: Path) -> None:
    argv = ["annotate", str(plan_json), "--step", "2.2", "--slurm", "900200"]
    assert main([*argv, "--slurm-file", str(FIXTURES / "array_mixed.txt")]) == 0
    rec = _plan(plan_json).annotations.steps["apply"]
    assert rec["slurm.states"] == {"COMPLETED": 6, "FAILED": 1, "TIMEOUT": 1}
    assert rec["slurm.source"] == "sacct-file" and rec["slurm.synthetic"] is True
    assert rec["slurm.read_at"].endswith("+00:00")


def test_slurm_include_is_named_in_the_plan(plan_json: Path) -> None:
    file = str(FIXTURES / "extra_columns.txt")
    argv = ["annotate", str(plan_json), "--slurm", "900600", "--slurm-file", file]
    assert main([*argv, "--slurm-include", "Account"]) == 0
    run = _plan(plan_json).annotations.run
    assert run["slurm.account"] == "demo-acct" and run["slurm.included"] == ["Account"]
    assert "demo-user" not in plan_json.read_text()
    assert main([*argv, "--slurm-include", "Cluster"]) == 2
    # A new record replaces the old one, with its includes.
    assert main(argv) == 0
    assert "slurm.account" not in _plan(plan_json).annotations.run


def test_auto_reads_the_stored_job_and_waits_while_running(
    plan_json: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from okasa.provenance import slurm

    running = (FIXTURES / "single_job.txt").read_text().replace("COMPLETED", "RUNNING", 1)
    done = (FIXTURES / "single_job.txt").read_text()
    texts = [running, running, done]
    calls: list[tuple[str, tuple[str, ...]]] = []

    def fake(job: str, *, fields: Any = (), runner: Any = None) -> str:
        calls.append((job, tuple(fields)))
        return texts.pop(0)

    monkeypatch.setattr(slurm, "run_sacct", fake)
    assert main(["annotate", str(plan_json), "--set", "slurm.job_id=900101"]) == 0
    argv = ["annotate", str(plan_json), "--slurm", "auto", "--slurm-retries", "3"]
    assert main([*argv, "--slurm-wait", "0"]) == 0
    assert len(calls) == 3 and calls[0][0] == "900101"
    run = _plan(plan_json).annotations.run
    assert run["slurm.state"] == "COMPLETED" and run["slurm.source"] == "sacct"


def test_auto_gives_up_after_the_retries(plan_json: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from okasa.provenance import slurm

    running = (FIXTURES / "single_job.txt").read_text().replace("COMPLETED", "RUNNING", 1)
    calls: list[str] = []

    def fake(job: str, **kwargs: Any) -> str:
        calls.append(job)
        return running

    monkeypatch.setattr(slurm, "run_sacct", fake)
    main(["annotate", str(plan_json), "--set", "slurm.job_id=900101"])
    argv = ["annotate", str(plan_json), "--slurm", "auto", "--slurm-retries", "0"]
    assert main(argv) == 0 and len(calls) == 1
    assert _plan(plan_json).annotations.run["slurm.state"] == "RUNNING"


def test_auto_without_a_stored_job_is_an_error(plan_json: Path) -> None:
    assert main(["annotate", str(plan_json), "--slurm", "auto"]) == 2


def test_auto_with_a_file_takes_the_job_from_the_plan(plan_json: Path) -> None:
    file = str(FIXTURES / "array_mixed.txt")
    main(["annotate", str(plan_json), "--step", "apply", "--set", "slurm.job_id=900200"])
    main(["annotate", str(plan_json), "--step", "apply", "--set", "slurm.array_task=6"])
    argv = ["annotate", str(plan_json), "--step", "apply", "--slurm", "auto", "--slurm-file", file]
    assert main(argv) == 0
    rec = _plan(plan_json).annotations.steps["apply"]
    assert rec["slurm.state"] == "FAILED" and rec["slurm.array_task"] == 6


def test_a_stamped_csv_is_annotated_through_its_sidecar(tmp_path: Path) -> None:
    document = plan(CIL, adapter="cil_regionalization", run_time=RUN_TIME)
    out = tmp_path / "out.csv"
    out.write_text("a\n1\n", encoding="utf-8")
    document.stamp(out, slurm=False)
    assert main(["annotate", str(out), "--set", "git.commit=c700662"]) == 0
    assert _plan(out).annotations.run == {"git.commit": "c700662"}


def test_a_file_without_a_plan_is_an_error(tmp_path: Path) -> None:
    out = tmp_path / "out.csv"
    out.write_text("a\n", encoding="utf-8")
    assert main(["annotate", str(out), "--set", "user.a=1"]) == 2
