"""The synthetic follow-up example: its plan holds submit times and no path, user or host."""

from __future__ import annotations

import json
import re
from pathlib import Path

from okasa.provenance import PlanDocument, runs_from_plan
from okasa.provenance.annotate import SLURM_KEYS
from okasa.provenance.slurm import is_synthetic, parse_sacct

FOLDER = Path(__file__).resolve().parents[3] / "examples" / "slurm_followup"


def test_every_file_of_the_example_says_synthetic() -> None:
    for name in ("slurm.synthetic.sacct", "runs.py", "build.py", "README.md"):
        assert "synthetic" in (FOLDER / name).read_text(encoding="utf-8").lower(), name
    assert is_synthetic((FOLDER / "slurm.synthetic.sacct").read_text(encoding="utf-8"))
    assert '"synthetic": true' in (FOLDER / "runs.json").read_text(encoding="utf-8")


def test_the_saved_sacct_file_has_a_submit_column_and_one_failed_task() -> None:
    rows = parse_sacct((FOLDER / "slurm.synthetic.sacct").read_text(encoding="utf-8"))
    assert all("Submit" in r for r in rows)
    states = [r["State"] for r in rows if "." not in r["JobID"]]
    assert states.count("FAILED") == 1 and states.count("RUNNING") == 1


def test_the_plan_holds_a_submit_time_and_only_allowed_keys() -> None:
    text = (FOLDER / "plan.run.synthetic.json").read_text(encoding="utf-8")
    plan = PlanDocument.from_json(text)
    steps = plan.annotations.steps
    assert steps["surge"]["slurm.submit"] == "2026-11-28T21:00:00"
    assert steps["annotate"]["slurm.state"] == "RUNNING"
    for values in steps.values():
        assert {k for k in values if k.startswith("slurm.")} <= SLURM_KEYS
    for word in ("user", "account", "/home", "/Users"):
        assert not re.search(rf'"slurm\.{word}', text)
    assert "/Users" not in text
    assert json.loads(text)["annotations"]["steps"]["surge"]["slurm.states"] == {
        "COMPLETED": 3,
        "FAILED": 1,
    }


def test_the_plan_makes_run_records_for_the_array_and_the_follow_up_job() -> None:
    plan = PlanDocument.from_json((FOLDER / "plan.run.synthetic.json").read_text(encoding="utf-8"))
    runs = runs_from_plan(plan)
    assert runs is not None and runs.synthetic is True
    assert {r.node for r in runs.records} == {"surge", "annotate"}
