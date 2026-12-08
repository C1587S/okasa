# slurm_followup

A synthetic job array of four tasks and a follow-up job that runs `okasa annotate --slurm auto`. It follows the pattern of [Slurm records](../../docs/slurm-records.md). The second job is submitted with `--dependency=afterany`. So it starts once every task has ended, however each one ended.

Everything is synthetic: jobs, resources, paths, job ids and run records. Only the meaning of the Slurm options follows the official documentation. One task failed, and the follow-up job ran all the same.

```bash
okasa render examples/slurm_followup/plan.run.synthetic.json --layout slurm-sequence -o sequence.svg
okasa render examples/slurm_followup/spec.yaml --runs examples/slurm_followup/runs.json --layout slurm-states -o states.svg
```

| File | Content |
| --- | --- |
| `spec.yaml` | The flow. Two jobs with `exec`, one `afterany` edge |
| `build.py` | The same flow with the Python API |
| `runs.py`, `runs.json` | Fixed run records of the four tasks and the follow-up job, with submit times. No scheduler was queried |
| `slurm.synthetic.sacct` | Made-up `sacct` text. The follow-up job is still `RUNNING`, because it reads its own record |
| `plan.run.synthetic.json` | The concept plan of `spec.yaml` annotated from that file by `scripts/make_run_plans.py` |

`runs.json` is the later state: the follow-up job is `COMPLETED` there, and `RUNNING` in the sacct file, which that job reads while it runs.

okasa describes execution. It never submits a job.
