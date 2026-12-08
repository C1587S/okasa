"""Synthetic run records for the follow-up example.

Run this script to print the run set as JSON. ``runs.json`` holds its output.
A test checks that both agree.

The records are MADE UP. They imitate what ``sacct`` reports for the jobs of
``spec.yaml``: the four tasks of the array, one of which failed, and the
follow-up job that started when the last task had ended (``afterany``). The
times are the ones of ``slurm.synthetic.sacct``. No scheduler was queried and
nothing was run.
"""

from __future__ import annotations

from okasa.spec import RunSet, dumps_runs

SUBMIT = "2026-11-28T21:00:00"
#: Task id, state, exit code, start and end of the array tasks.
TASKS = (
    (0, "COMPLETED", "0:0", "2026-11-28T21:02:10", "2026-11-28T21:41:40"),
    (1, "COMPLETED", "0:0", "2026-11-28T21:02:12", "2026-11-28T21:35:09"),
    (2, "FAILED", "1:0", "2026-11-28T21:35:14", "2026-11-28T21:36:02"),
    (3, "COMPLETED", "0:0", "2026-11-28T21:41:46", "2026-11-28T22:10:21"),
)


def runs() -> RunSet:
    """Return the synthetic run set of this example."""
    records: list[dict] = [
        {
            "node": "surge",
            "job_id": f"7501201_{task}",
            "task": task,
            "state": state,
            "submit": SUBMIT,
            "start": start,
            "end": end,
            "scope": "step",
            "cpus": 8,
            "exit_code": code,
        }
        for task, state, code, start, end in TASKS
    ]
    records.append(
        {
            "node": "annotate",
            "job_id": "7501202",
            "state": "COMPLETED",
            "submit": SUBMIT,
            "start": "2026-11-28T22:10:51",
            "end": "2026-11-28T22:12:06",
            "scope": "step",
            "cpus": 1,
            "exit_code": "0:0",
        }
    )
    return RunSet.model_validate(
        {
            "id": "slurm_followup_run",
            "title": "Synthetic run of the array and its follow-up job",
            "flow": "slurm_followup",
            "synthetic": True,
            "source": "examples/slurm_followup/runs.py (fixed values, not sacct)",
            "records": records,
        }
    )


if __name__ == "__main__":
    print(dumps_runs(runs(), "json"), end="")
