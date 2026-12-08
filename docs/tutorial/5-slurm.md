# 5. Monthly means on Slurm

You will learn to describe Slurm jobs in a spec, and to attach what Slurm recorded, including a failed task and its retry.

## Data

Daily temperature for three cities, reduced to monthly means by one Slurm task per month. The folder `data/months/` holds the daily data of chapter 1 in twelve files, one for each month. The files hold the same 1,095 rows as `data/daily.csv`. The numbers are synthetic and the values are illustrative.

<!-- head: data/months/2025-07.csv 4 -->
```text
city,date,temp_c
A,2025-07-01,27.5
A,2025-07-02,26.2
A,2025-07-03,26.1
```

The monthly means are the same as in chapter 1. This time a cluster computes them with Slurm, a common job scheduler. One job runs a task for each month. A second job combines the twelve results.

You do not need a cluster to follow this chapter. The scripts run on a laptop. The Slurm commands are shown and not run. The record of what Slurm did is a made-up file.

## Spec

The spec `months.yaml` computes the monthly means of chapter 1 again. This time it also names the Slurm jobs and the files.

<!-- file: months.yaml -->
```yaml
# Synthetic data and synthetic jobs. Values are illustrative.
schema_version: "0.6"
kind: flow
id: months
title: Monthly mean temperature, one Slurm task per month
subtitle: Synthetic data and synthetic jobs. Values are illustrative.
dimensions:
  city: {size: 3}
  day: {size: 365, role: time}
  month: {size: 12, role: time}
nodes:
  - id: daily
    kind: data
    label: daily temperature, one file per month
    symbol: T
    dims: [city, day]
    storage: {tier: project, path: data/months/}
  - id: monthly_mean
    kind: op
    label: monthly mean
    symbol: "mean[d ∈ m]"
    transform: {contract: {day: month}}
    exec:
      engine: slurm
      job: month
      array: {range: 1-12, over: month}
      resources: {cpus_per_task: 1, mem: 2G, time: "00:20:00"}
      command: python month.py $SLURM_ARRAY_TASK_ID
  - id: parts
    kind: data
    label: one monthly mean per file
    symbol: P
    dims: [city, month]
    storage: {tier: scratch, path: scratch/parts/}
  - id: combine
    kind: op
    label: combine the twelve months
    symbol: ∪
    exec:
      engine: slurm
      job: combine
      resources: {cpus_per_task: 1, mem: 1G, time: "00:10:00"}
      command: python combine.py
  - id: result
    kind: data
    label: monthly mean temperature
    symbol: M
    dims: [city, month]
    storage: {tier: project, path: result.zarr}
edges:
  - {source: daily, target: monthly_mean}
  - {source: monthly_mean, target: parts}
  - {source: parts, target: combine}
  - {source: combine, target: result}
  - {source: monthly_mean, target: combine, kind: control, dependency: afterany}
```

- `exec` describes a Slurm **job**. The step `monthly_mean` is a job **array**: one job that runs the same command as twelve **tasks**, one for each month. The step `combine` is a single job.
- `storage` says where a data node lives. The **tier** is the kind of storage: `project` for files you keep, `scratch` for files that may be cleaned.
- A `control` edge carries no data. It orders two jobs. Its **dependency** `afterany` is the `--dependency` option of `sbatch`, the Slurm command that submits a job. It says when a job may start. okasa submits nothing.

## Scripts

`month.py` computes the mean temperature of each city for the months you give it. On a cluster, each task gives it one month. On a laptop, you can give it all twelve.

<!-- file: month.py -->
```python
"""One array task: the mean temperature of each city for one month. Synthetic data."""

import sys
from pathlib import Path

import pandas as pd

Path("scratch/parts").mkdir(parents=True, exist_ok=True)
for month in map(int, sys.argv[1:]):
    daily = pd.read_csv(f"data/months/2025-{month:02d}.csv")
    mean = daily.groupby("city", as_index=False)["temp_c"].mean().round(2)
    mean.insert(1, "month", month)
    mean.to_csv(f"scratch/parts/2025-{month:02d}.csv", index=False)
```

`combine.py` joins the twelve monthly parts into one file, `result.zarr`. One line of it is the **stamp**. The stamp writes the plan of `months.yaml` into the output file, so that the file can later tell where it came from. Chapter 6 reads it back. The script needs xarray and zarr. Install them with `pip install "okasa[data]"`.

<!-- file: combine.py -->
```python
"""The follow-up job: combine the twelve months into result.zarr and stamp it. Synthetic data."""

import pandas as pd

from okasa.provenance import spec_plan

parts = pd.concat(pd.read_csv(f"scratch/parts/2025-{m:02d}.csv") for m in range(1, 13))
ds = parts.set_index(["city", "month"]).to_xarray()
ds = spec_plan("months.yaml").stamp(ds)
ds.to_zarr("result.zarr", mode="w", zarr_format=2)
```

`month.sbatch` and `combine.sbatch` are the batch files that run the two scripts on a cluster. `month.sbatch` runs `python month.py "$SLURM_ARRAY_TASK_ID"` as an array of tasks 1 to 12.

## Commands

On a cluster, you submit the array. Task 7 fails, so you submit it again as a new job, a **retry**. Then you submit the combine job, which waits for both. The job numbers are made up.

<!-- not run: needs Slurm -->
```bash
ARRAY=$(sbatch --parsable month.sbatch)                      # job 7601001. Task 7 fails
RETRY=$(sbatch --parsable --array=7 month.sbatch)            # job 7601013 runs task 7 again
sbatch --dependency=afterany:$ARRAY:$RETRY combine.sbatch    # job 7601014
```

The combine job uses `afterany`, because job 7601001 ended with a failed task. With `afterok`, the combine job could never start. `afterany` lets it start once both jobs have ended, however they ended.

On a laptop, every task succeeds. Run the twelve tasks and the combine step.

<!-- run -->
```bash
python month.py 1 2 3 4 5 6 7 8 9 10 11 12
python combine.py
```

`sacct` is the Slurm command that prints the record of past jobs. The file `slurm.synthetic.sacct` is a made-up record in its format, with the failed task.

The command `okasa annotate` adds the record of each job to the step that it ran. It writes into the plan inside `result.zarr`. The flag `--retry` says that job 7601013 ran a task again.

<!-- run -->
```bash
okasa annotate result.zarr --slurm 7601001 --slurm-file slurm.synthetic.sacct --step monthly_mean
okasa annotate result.zarr --slurm 7601013 --slurm-file slurm.synthetic.sacct --step monthly_mean --retry
okasa annotate result.zarr --slurm 7601014 --slurm-file slurm.synthetic.sacct --step combine
```

<!-- output -->
```text
annotated step monthly_mean of result.zarr: 21 set, 0 removed
annotated step monthly_mean of result.zarr: retry 7601013 added
annotated step combine of result.zarr: 17 set, 0 removed
```

Each line counts the fields of the record that okasa stored.

## Text view

First, read the plan from the spec. It holds what you asked for.

<!-- run -->
```bash
okasa show months.yaml --brief
```

<!-- output -->
```text
months spec 0.6 · months.yaml (7c5fe5cd) · concept

1.0 INGEST
  1.1  load      T ← months          3 c × 365 d                      ?    [storage].path

2.0 COMPUTE
  2.1  contract  P = mean[d ∈ m](T)  3 c × 365 d → 3 c × 12 m  d → m  ?
  2.2  map       M = ∪(P)            3 c × 12 m                =      ?

Concept: no data file was read. Sizes come from the spec and are ? where it states none. Bytes are ? unless a data node declares a dtype. ● marks a dimension a step holds.
```

`T ← months` now names the folder of `storage.path`. The last column, `[storage].path`, is the field of the spec that gave it.

Then read the same plan from `result.zarr`. Its section `RUN` holds what Slurm recorded.

<!-- run -->
```bash
okasa show result.zarr --brief
```

<!-- output -->
```text
months spec 0.6 · months.yaml (7c5fe5cd) · concept

1.0 INGEST
  1.1  load      T ← months          3 c × 365 d                      ?    [storage].path

2.0 COMPUTE
  2.1  contract  P = mean[d ∈ m](T)  3 c × 365 d → 3 c × 12 m  d → m  ?
  2.2  map       M = ∪(P)            3 c × 12 m                =      ?

RUN   slurm · synthetic · partition demo-cpu · 2026-01-12 · cluster local time
  step   job             state         exit     start  elapsed  CPU h  max RSS
  2.1    7601001_[1-12]  mixed         1:0   09:00:10  0:05:12   0.95  586 MiB
                         11 COMPLETED  tasks 1-6,8-12
                         1 FAILED      task 7
         7601013_7       COMPLETED     0:0   09:10:05  0:05:00   0.08  596 MiB
                         retry of task 7. 12 of 12 tasks completed
  2.2    7601014         COMPLETED     0:0   09:15:10  0:01:00   0.02  244 MiB
  total  3 jobs          mixed         ·     09:00:10  0:16:00   1.05  596 MiB
  elapsed of an array and of the total: first start to last end, waits included.
  CPU h: CPU time allocated (sacct CPUTime), summed over tasks.
  max RSS: peak of one task over all job steps, sampled every 30 s by default. Short peaks can be missed.

Concept: no data file was read. Sizes come from the spec and are ? where it states none. Bytes are ? unless a data node declares a dtype. ● marks a dimension a step holds.
```

- The plan said 12 tasks. The run took 13: task 7 failed and ran again as job 7601013, and then 12 of 12 tasks had completed.
- `mixed` is not a Slurm state. okasa writes it when the tasks or the jobs of a row ended in different states.
- The array ran for 0:05:12 from its first start to its last end. So no task came near the limit of 0:20:00 that the spec asks for.
- The times are the local time of the cluster. The record does not name the zone.

## Figure

The layout `slurm-sequence` draws the jobs in the order that Slurm recorded them. Each job has a line. Time runs down the page, and the spacing shows order, not duration.

<!-- run -->
```bash
okasa render result.zarr --layout slurm-sequence -o sequence.svg
```

![A sequence diagram. The array of twelve tasks runs and task 7 fails. A retry runs task 7 again. The combine job starts when the retry ends. Synthetic run records.](figures/ch5-sequence.svg)

- The figure counts one failed task, task 7. The stamp keeps an array as totals, so the figure shows no time for the failure. The sacct file says that the task ended at 09:00:52.
- The retry has its own line. The combine job starts at 09:15:10, after the retry ends.
- `afterany on month: 7601001, 7601013` says that the combine job waits for both jobs of step `month`, the array and its retry.
- The footer says when `okasa annotate` read the sacct file.

## Key points

- A retry belongs to its step, as the RUN section shows. It adds no step to the plan.
- The plan and the Slurm record now travel inside `result.zarr`. Chapter 6 reads them from the file alone.
- **Planned** is what the spec asks for. **As-run** is what Slurm recorded. The layout `hpc-plan` draws both on one card. See the [`exec` fields](../reference/spec.md#exec) and [Slurm records](../slurm-records.md).
- The record is made up. It holds no host name and no user name.

Next: [the source of a file](6-source-of-a-file.md).
