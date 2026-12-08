# Slurm records

This page shows how to attach what Slurm reported about a job to the plan of a run, and how to read it back.

A **record** is what Slurm reported about one job. okasa stores it as a set of `slurm.*` annotations on the run or on one step of a plan.

The `sacct` and `sbatch` commands on this page need a Slurm cluster. The `okasa` commands read the synthetic `sacct` file of the tutorial.

The commands run from the folder `docs/tutorial/` after chapter 5 wrote `result.zarr`. Chapter 5 of the [tutorial](tutorial/5-slurm.md) shows the same commands step by step.

## Attach a record

`slurm.synthetic.sacct` is a synthetic `sacct` file. Attach job `7601001`, an array of twelve tasks, to the step `monthly_mean` of the plan inside `result.zarr`. Any stamped output works in place of it, and so does a `plan.json`.

```bash
okasa annotate result.zarr --slurm 7601001 --slurm-file slurm.synthetic.sacct --step monthly_mean
```

```text
annotated step monthly_mean of result.zarr: 21 set, 0 removed
```

Add the retry and the follow-up job the same way. The retry is explained [below](#retry).

```bash
okasa annotate result.zarr --slurm 7601013 --slurm-file slurm.synthetic.sacct --step monthly_mean --retry
okasa annotate result.zarr --slurm 7601014 --slurm-file slurm.synthetic.sacct --step combine
```

```text
annotated step monthly_mean of result.zarr: retry 7601013 added
annotated step combine of result.zarr: 17 set, 0 removed
```

Show the records. The `RUN` section has one row per annotated step and a total row.

```bash
okasa show result.zarr | sed -n '/^RUN/,/total/p'
```

```text
RUN   slurm · synthetic · partition demo-cpu · 2026-01-12 · cluster local time
  step   job             state         exit     start  elapsed  CPU h  max RSS
  2.1    7601001_[1-12]  mixed         1:0   09:00:10  0:05:12   0.95  586 MiB
                         11 COMPLETED  tasks 1-6,8-12
                         1 FAILED      task 7
         7601013_7       COMPLETED     0:0   09:10:05  0:05:00   0.08  596 MiB
                         retry of task 7. 12 of 12 tasks completed
  2.2    7601014         COMPLETED     0:0   09:15:10  0:01:00   0.02  244 MiB
  total  3 jobs          mixed         ·     09:00:10  0:16:00   1.05  596 MiB
```

- An array is one row. It lists the task ids per state.
- `elapsed` of an array and of the total runs from the first start to the last end.
- `CPU h` is CPU time allocated: elapsed time times CPUs, summed over tasks. It is not CPU time used and not a bill.
- `max RSS` is the peak of one task. MaxRSS is read as powers of 1024 and printed as `MiB` or `GiB`. The Slurm pages do not state the base. Slurm samples it, so short peaks can be missed.
- Free notes (`user.*`, `git.*`) go to a `NOTES` section. See [text view and stamps](text-view-and-stamps.md#annotations).

## Stored fields

okasa stores only these fields. It drops everything else in the accounting row.

| Keys | From `sacct` |
| --- | --- |
| `slurm.job_id`, `slurm.array_task`, `slurm.job_step` | JobID |
| `slurm.state`, `slurm.states` | State. An array has counts per state |
| `slurm.exit_code` | ExitCode |
| `slurm.partition`, `slurm.nodes`, `slurm.cpus` | Partition, NNodes, AllocCPUS |
| `slurm.submit`, `slurm.start`, `slurm.end`, `slurm.elapsed_s` | Submit, Start, End, ElapsedRaw |
| `slurm.cpu_hours`, `slurm.cpu_used_s` | CPUTimeRAW (allocated), TotalCPU (used) |
| `slurm.max_rss_bytes`, `slurm.req_mem_bytes` | MaxRSS, ReqMem |
| `slurm.tasks`, `slurm.task_ids`, `slurm.task_elapsed_max_s` | Array totals |
| `slurm.source`, `slurm.read_at`, `slurm.synthetic`, `slurm.included` | Where and when it was read |
| `slurm.retries`, `slurm.retry_of` | A list of records of jobs that ran tasks again, each with the keys above and the task ids it ran again |

okasa never stores the user, account, work directory, command line, host names, cluster and job name. A plan travels with its outputs, so these fields would travel too.

To store one on purpose, name it with `--slurm-include FIELD`, for example `--slurm-include Account`. The column must be in the `sacct` output. The plan then lists it in `slurm.included`, and the value is stored as `slurm.account`. A column that is not in the output is an error. The synthetic file of the tutorial has no `Account` column.

## Read from sacct

`sacct` prints the accounting record of past jobs. Run this on a login node and save the output. okasa needs the `--parsable2` format with a header line. Lines that start with `#` are comments.

```bash
SLURM_TIME_FORMAT=%Y-%m-%dT%H:%M:%S%z sacct -j 4812302 --array --parsable2 --units=K \
    --format=JobID,State,ExitCode,Partition,NNodes,AllocCPUS,Submit,Start,End,ElapsedRaw,TotalCPU,CPUTimeRAW,MaxRSS,ReqMem > slurm.sacct
```

On a login node, `okasa annotate` runs the same command for you.

```bash
okasa annotate result.zarr --slurm 4812302 --step combine
```

Without `sacct` on the path, it stops and says so. The exit code is 2.

```text
okasa: sacct was not found. Run this on a Slurm login node, or save the output of sacct --parsable2 and pass it with --slurm-file
```

## Retry

A task that fails can run again in a new job. The retry is part of its step. Annotate the step with the first job, then add the new job with `--retry`, as above. The record of the step stays and the job is stored in `slurm.retries`. The tasks it ran again are the array task ids of the job. A job that is not an array takes `--retry-of TASK`.

The text view prints one row under the step, with the line `retry of task 7. 12 of 12 tasks completed`. The total row counts the retry. `slurm-sequence` draws it as its own lifeline. `slurm-states` counts it and says which task ran twice. `hpc-plan` says `12 of 12 completed after 1 retry`.

## Job ids

| Selector | Records |
| --- | --- |
| `--slurm 4812302` | The job. For an array, the whole array as one record |
| `--slurm 4812302_4` | One task of an array |
| `--slurm 4812302.batch` | The batch step of the job. Its own state, times, CPU and MaxRSS |
| `--slurm 4812302.extern` | The extern step |

- Without `--step`, the record goes to the run. With `--step ID`, it goes to that step. `ID` is a step id or a number such as `2.2`.
- The job line gives partition, CPUs, nodes, requested memory and times.
- MaxRSS of a whole job is the maximum over its `.batch`, `.extern` and numbered steps.
- An array keeps its totals and the task ids per state. It does not keep one row per task.
- Heterogeneous jobs (`123+0`) are refused.

## Capture at write time

`plan.stamp()` inside a Slurm job adds a run record from the environment of the job. No action is needed.

```python
from okasa.provenance import spec_plan

p = spec_plan("months.yaml")
p.stamp("result.zarr")
```

It reads `SLURM_JOB_ID` (or `SLURM_ARRAY_JOB_ID` for an array), `SLURM_ARRAY_TASK_ID`, `SLURM_JOB_PARTITION`, `SLURM_JOB_NUM_NODES`, `SLURM_JOB_START_TIME` and `SLURM_STEP_ID`, stored as `slurm.job_step`. It stores the state as `RUNNING` and the source as `env`. It reads no variable that names a user, an account, a folder, a host or a cluster. `p.stamp(target, slurm=False)` turns it off.

This was run with those variables set by hand, as a synthetic job:

```json
{
  "slurm.job_id": "7601200",
  "slurm.array_task": 3,
  "slurm.partition": "demo-cpu",
  "slurm.nodes": 1,
  "slurm.start": "2026-01-12T09:00:00+00:00",
  "slurm.state": "RUNNING",
  "slurm.source": "env",
  "slurm.read_at": "2026-12-06T17:35:18+00:00"
}
```

A job cannot know its own end time or its memory peak. Finish the record after the job ends.

```bash
okasa annotate result.zarr --slurm auto
```

`--slurm auto` reads the stored job id and task, runs `sacct`, and replaces the record. It needs a stored `slurm.job_id`. Otherwise it says so and exits 2.

## Follow-up job

Slurm may write the accounting record of a job some time after the job ends. A small follow-up job handles this. It starts after the main job ends and runs `okasa annotate`. It waits and tries again while the state is not final.

The main job stamps its output. This is `combine.sbatch` of the tutorial in short:

```bash
#!/bin/bash
#SBATCH --job-name=combine
#SBATCH --partition=demo-cpu
#SBATCH --time=00:10:00
python combine.py
```

`combine.py` ends with `spec_plan("months.yaml").stamp(ds)`, as above.

The follow-up job annotates it. Save it as `annotate.sbatch`:

```bash
#!/bin/bash
#SBATCH --job-name=annotate
#SBATCH --partition=demo-cpu
#SBATCH --time=00:05:00
okasa annotate result.zarr --slurm auto --slurm-retries 10 --slurm-wait 30
```

Submit both from the login node. The second starts when the first has ended, however it ended.

```bash
JOB=$(sbatch --parsable combine.sbatch)
sbatch --dependency=afterany:$JOB annotate.sbatch
```

For an array, `afterany` waits for every task. If each task stamps its own output, annotate each one in a loop.

| Option | Default | Meaning |
| --- | --- | --- |
| `--slurm-retries N` | 5 | How many times to wait while the job is not over |
| `--slurm-wait S` | 30 | Seconds between two tries |

`PENDING`, `RUNNING`, `REQUEUED`, `RESIZING`, `SUSPENDED` and `COMPLETING` count as not final. A saved file (`--slurm-file`) is read once.

## Diagrams of a run

Two layouts draw the records. `slurm-sequence` is a sequence diagram of what Slurm and the jobs did. `slurm-states` counts the jobs and tasks in each state.

The example is `result.zarr` after the three annotate commands above: an array of twelve tasks, one of which failed and ran again, and a follow-up job that starts with `afterany`. Every record in it is synthetic.

```bash
okasa render result.zarr --layout slurm-sequence -o sequence.svg
```

```text
wrote sequence.svg (11,140 bytes)
```

![Sequence diagram of the array, its retry and the follow-up job](tutorial/figures/ch5-sequence.svg)

The follow-up job starts after the array and its retry. Its start row names both jobs that `afterany` waits for. The footer says when `okasa annotate` read the records.

```bash
okasa render result.zarr --layout slurm-states -o states.svg
```

```text
wrote states.svg (7,388 bytes)
```

![State diagram of the same records](gallery/slurm-states.svg)

Both layouts need records. Without them they stop and say so.

| Source | Draws | Cannot draw |
| --- | --- | --- |
| A plan with `slurm.*` annotations | Starts, ends, the array as one bar with its states, the read of the records. A submit message when the plan holds `slurm.submit` | Per-task bars |
| A run set, `--runs FILE` | Submit messages, and one bar for each task of an array of four tasks or fewer | The read of the records. A run set has no read time |

- Rows follow the recorded times. Spacing is order, not duration.
- A message that no record states is not drawn. Neither is a state or a transition that no record supports.
- A dependency is not a message between jobs. It is a clause of the start: `afterany on month: 7601001, 7601013`.
- A time that is not recorded prints `?`.
- The diagrams never draw a user, an account, a host or a folder. The records do not hold them.
- `slurm-states` leaves out `COMPLETING`. The records do not keep it.
- At `--width 700` a sequence with more than six lifelines moves its message labels to a numbered list.

## Where records show

| Place | What |
| --- | --- |
| `okasa show` | The `RUN` section |
| `okasa diff` | A table `ANNOTATIONS` |
| Figures | A badge under each step: elapsed time and peak memory. The `hpc-plan` and `hpc-swimlanes` layouts draw recorded times and say `recorded` or `requested`. `slurm-sequence` and `slurm-states` draw [the run itself](#diagrams-of-a-run) |
| Viewer | Badges, and a `Run` section in the inspector. See [viewer](viewer.md#run-records) |
| W3C PROV | Start and end become the times of the step activity. See [text view and stamps](text-view-and-stamps.md#w3c-prov) |

Limits:

- The requested walltime is not stored.
