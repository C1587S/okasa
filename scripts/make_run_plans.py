"""Write the annotated plans of the adapter fixtures and the follow-up example.

Run it from anywhere: ``python scripts/make_run_plans.py``. It copies each
``plan.inspect.synthetic.json`` and runs ``okasa annotate`` on the copy: one
``--slurm-file`` per step and a few ``user.*`` and ``git.*`` notes. It writes

- ``tests/fixtures/adapters/cil_regionalization/plan.run.synthetic.json``
- ``tests/fixtures/adapters/dscim/plan.run.synthetic.json``
- ``examples/slurm_followup/plan.run.synthetic.json``, the same for the array and its follow-up job

The Slurm text is ``slurm.synthetic.sacct`` beside each plan. Every job id,
partition and time in it is made up. The read time is fixed, so the output is
the same on every run. ``--check`` writes nothing and exits 1 when a plan is
out of date.
"""

from __future__ import annotations

import argparse
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FOLDERS = {
    "cil_regionalization": ROOT / "tests" / "fixtures" / "adapters" / "cil_regionalization",
    "dscim": ROOT / "tests" / "fixtures" / "adapters" / "dscim",
    "slurm_followup": ROOT / "examples" / "slurm_followup",
}
READ_AT = "slurm.read_at=2026-11-29T00:00:00+00:00"
#: Per example: (step id, job) pairs of its sacct file, then notes on the run and on steps.
JOBS = {
    "cil_regionalization": [
        ("subtract", "7301101"),
        ("apply", "7301102"),
        ("window_mean", "7301103"),
        ("quantiles", "7301104"),
    ],
    "dscim": [
        ("reduce", "7302201"),
        ("gc_agg", "7302202"),
        ("fit", "7302203"),
        ("md", "7302204"),
        ("pv", "7302205"),
    ],
    "slurm_followup": [("surge", "7501201"), ("annotate", "7501202")],
}
#: The read time of an example that is not the fixed default. The follow-up job reads itself.
READ_AT_OF = {"slurm_followup": "slurm.read_at=2026-11-28T22:11:26+00:00"}
RUN_NOTES = {
    "cil_regionalization": [
        "git.commit=a1b2c3d",
        "git.dirty=false",
        "user.purpose=rerun after the weights fix",
    ],
    "dscim": ["git.commit=9f8e7d6", "user.purpose=damage function refit"],
    "slurm_followup": ["user.purpose=array with one failed task, then the annotate job"],
}
STEP_NOTES = {
    "cil_regionalization": [("apply", "user.note=task 4 hit one node. Resubmitted as 7301177")],
    "dscim": [("fit", "user.note=the four hour limit was too short")],
    "slurm_followup": [("surge", "user.note=task 2 failed. The annotate job ran all the same")],
}


def _base(folder: Path, example: str) -> str:
    """The plan to annotate: the inspect plan, or the concept plan of a spec."""
    source = folder / "plan.inspect.synthetic.json"
    if source.exists():
        return source.read_text(encoding="utf-8")
    import okasa as dt
    from okasa.provenance import plan_for

    flow = dt.load(folder / "spec.yaml")
    return plan_for(flow.model("concept")).to_json()


def plans() -> dict[Path, str]:
    """Each output path with the JSON text it should hold."""
    from okasa.cli import main as okasa
    from okasa.provenance.files import use_sites

    out: dict[Path, str] = {}
    for example, jobs in JOBS.items():
        folder = FOLDERS[example]
        site = folder / "okasa.sites.toml"  # roots that the example shows as written
        with tempfile.TemporaryDirectory() as tmp, use_sites(site if site.exists() else None):
            target = Path(tmp) / "plan.json"
            target.write_text(_base(folder, example), encoding="utf-8")
            sacct = str(folder / "slurm.synthetic.sacct")
            calls = [
                [
                    "--step",
                    step,
                    "--slurm",
                    job,
                    "--slurm-file",
                    sacct,
                    "--set",
                    READ_AT_OF.get(example, READ_AT),
                ]
                for step, job in jobs
            ]
            calls += [["--set", note] for note in RUN_NOTES[example]]
            calls += [["--step", step, "--set", note] for step, note in STEP_NOTES[example]]
            for call in calls:
                if okasa(["annotate", str(target), *call]) != 0:
                    raise SystemExit(f"okasa annotate failed for {example}: {call}")
            out[folder / "plan.run.synthetic.json"] = target.read_text(encoding="utf-8")
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="write nothing, exit 1 if stale")
    args = parser.parse_args(argv)
    stale = 0
    for path, text in plans().items():
        current = path.read_text(encoding="utf-8") if path.exists() else None
        if current == text:
            continue
        stale += 1
        if args.check:
            print(f"stale: {path.relative_to(ROOT)}", file=sys.stderr)
        else:
            path.write_text(text, encoding="utf-8")
            print(f"wrote {path.relative_to(ROOT)} ({len(text):,} bytes)", file=sys.stderr)
    return 1 if args.check and stale else 0


if __name__ == "__main__":
    raise SystemExit(main())
