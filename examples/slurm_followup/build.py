"""A synthetic follow-up job that annotates a plan after a job array, on a Slurm cluster.

This script builds the flow of ``spec.yaml`` with the Python API. Run it to print
the spec as YAML. A test checks that both paths agree.

Everything here is SYNTHETIC: the jobs, the resources, the paths and the run
records. Only the meaning of the Slurm options follows the official
documentation. The pattern is the one of ``docs/slurm-records.md``: one array
job, then a small job that starts with ``--dependency=afterany`` and runs
``okasa annotate --slurm auto``.
"""

from __future__ import annotations

import okasa as dt

SLURM = "https://slurm.schedmd.com"
PROJECT = "/project/surge"
SCRATCH = "$SCRATCH/surge"


def build() -> dt.Flow:
    """Return the flow of this example."""
    flow = dt.Flow(
        "Storm surge array and its annotate job · synthetic",
        id="slurm_followup",
        subtitle=(
            "A job array of four made-up storms, and a follow-up job that annotates the plan "
            "when every task has ended. All jobs, resources and paths are synthetic."
        ),
        provenance={
            "url": f"{SLURM}/job_array.html",
            "note": "Everything is synthetic. The follow-up job follows docs/slurm-records.md. Nothing was run.",
        },
        dimensions={
            "storm": {"size": 4, "role": "ensemble", "label": "synthetic storm"},
            "time": {"symbol": "t"},
        },
    )
    tracks = flow.data(
        "Synthetic storm tracks",
        dims=["storm", "time"],
        id="tracks",
        glyph="track",
        short="Storm tracks",
        storage={"tier": "project", "path": f"{PROJECT}/tracks"},
        notes=["Made up. One track file for each storm."],
    )
    surge = flow.op(
        "Run the surge model",
        inputs=[tracks],
        id="surge",
        symbol="∂t",
        short="Surge model",
        op="one storm for each array task",
        exec={
            "engine": "slurm",
            "job": "surge",
            "array": {"range": "0-3", "throttle": 2, "over": "storm"},
            "resources": {"cpus_per_task": 8, "mem": "16G", "time": "04:00:00"},
            "workdir": "scratch",
            "command": "sh surge.sh",
        },
        meta={"source": f"{SLURM}/job_array.html"},
    )
    series = flow.data(
        "Gauge series",
        dims=["storm", "time"],
        inputs=[surge],
        id="series",
        glyph="gauge",
        storage={"tier": "scratch", "path": f"{SCRATCH}/storm_N/_output"},
    )
    annotate = flow.op(
        "Annotate the plan",
        inputs=[series],
        id="annotate",
        symbol="&",
        unknown=True,
        short="annotate",
        op="read the accounting records into the plan",
        exec={
            "engine": "slurm",
            "job": "annotate",
            "resources": {"cpus_per_task": 1, "mem": "1G", "time": "00:05:00"},
            "workdir": "scratch",
            "command": "okasa annotate plan.json --slurm auto --slurm-retries 10 --slurm-wait 30",
            "note": "Submitted with --dependency=afterany, so it starts after every task ended.",
        },
        meta={"source": f"{SLURM}/sbatch.html"},
    )
    plan = flow.data(
        "Plan with Slurm records",
        dims=[],
        inputs=[annotate],
        id="plan",
        glyph="file",
        format="json",
        storage={"tier": "project", "path": f"{PROJECT}/plan.json"},
    )
    flow.connect(surge, annotate, dependency="afterany")
    flow.notation(
        "sbatch --array=0-3%2 --cpus-per-task=8 --mem=16G --time=04:00:00 surge.sh",
        "sbatch --dependency=afterany:<surge> annotate.sbatch",
    )
    flow.caveat("Synthetic example. Jobs, resources, paths and run records are made up.")
    flow.caveat(
        "afterany starts the follow-up job once every task of the array has ended, "
        "however each task ended."
    )
    flow.note("Slurm options: slurm.schedmd.com/sbatch.html and job_array.html.")
    flow.main_path([tracks, surge, series, annotate, plan])
    return flow


if __name__ == "__main__":
    print(build().to_yaml(), end="")
