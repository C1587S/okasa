# 6. Source of a file

You will learn to ask a file where it came from, what you need to make it again, and which files nobody uses.

## Data

The output file of chapter 5, read back for its source and for what a rerun needs. This chapter needs `result.zarr` and `scratch/parts/` from chapter 5, so run chapter 5 first. `scratch/` also holds two files that no plan uses: `july_test.csv`, a test made by hand, and `old/2025-07.csv`, an older July part. All numbers are synthetic and the values are illustrative.

<!-- head: scratch/july_test.csv 4 -->
```text
city,temp_c
A,26.4
B,21.2
C,31.1
```

This chapter asks three things of the file: where it came from, what a rerun needs, and which files in `scratch/` no plan uses.

## Plan inside the file

There is no new spec. The plan is already inside `result.zarr`. `combine.py` put it there. One line stamps the dataset and the next one writes it.

<!-- not run: shows lines of combine.py -->
```python
ds = spec_plan("months.yaml").stamp(ds)
ds.to_zarr("result.zarr", mode="w", zarr_format=2)
```

## Show the source

Chapter 5 read the plan and the Slurm record back with `okasa show result.zarr`. The command `okasa methods` writes the same plan as a paragraph for a paper.

<!-- run -->
```bash
okasa methods result.zarr
```

<!-- output -->
```text
This paragraph describes a run of months (spec 0.6) as the spec file months.yaml states it. okasa 1.0.0 wrote it in concept mode from that file alone, without reading the input files, so the text states no sizes. The run reads the daily temperature, one file per month (months) with the dimensions city and day. It first averages the days of each month (P = mean[d ∈ m](T)). It then applies the step “combine the twelve months” (M = ∪(P)). The run writes parts and result.zarr. The spec file is identified by the first 12 characters of its SHA-256 hash, 7c5fe5cd01ee.
```

**Provenance** is the record of where a file came from. **PROV** is the W3C standard that writes provenance as a graph. The layout `prov` draws the plan as a PROV graph.

<!-- run -->
```bash
okasa render result.zarr --layout prov -o where-from.svg
```

![A provenance graph in rows, read from left to right. Its arrows point left, back in time. The folder months is read by the load step. The monthly mean step makes the parts. The combine step makes result.zarr. The spec file months.yaml and its hash are named once, as the plan. Synthetic run records.](figures/ch6-prov.svg)

- Ovals are arrays and files. An array and the file that a step writes share one oval, which shows the path. Rectangles are steps. Arrows point back in time, from `result.zarr` through each step to the folder `months`.
- The house is the software that ran. The spec does not name it, so the house says "software not stated".
- The spec `months.yaml` is drawn with its hash, as the plan of the steps (`prov:Plan`). A dot on the line from the steps to the house names it once, as `hadPlan`.
- Steps 2.1 and 2.2 carry their Slurm times. Step 2.1 ends at 09:15:05, when its retry ended. The load step ran no job, so it has no time.

`okasa annotate` also wrote this record beside the file, as `result_provenance.xml` and `result_provenance.json`.

## List what a rerun needs

The command `okasa needs` lists the files you need to make the output again. It takes them from the plan and checks each one.

<!-- run exit 1 -->
```bash
okasa needs result.zarr
```

<!-- output -->
```text
needs · result.zarr · config · months spec 0.6 · completeness not stated
INCOMPLETE LIST
  result.zarr: the plan does not say whether it is complete.
paths from ., confirmed by the hash of months.yaml · hashes up to 1 GiB

  role     path           steps                  hash      status
  config   months.yaml    -                      7c5fe5cd  present, hash matches
  source   data/months    reads 2.1              -         present, not hashed
             a folder
  derived  scratch/parts  writes 2.1, reads 2.2  -         present, not hashed
             a folder
  derived  result.zarr    writes 2.2             -         present, not hashed
             a folder

4 paths: 4 present. The list is incomplete.
```

- Each path has a role. `config` is the spec. A **source** is an input that no step of the plan writes. A **derived** file is one that a step of the plan writes.
- okasa found the folder of the paths by the **hash** of `months.yaml`. The hash matches, so the spec is the one that was stamped. A folder is checked by its path only, so it is "not hashed".
- A plan is **complete** when it says that it describes every step. This plan does not say, so the list may miss a file. `needs` exits with 1. Chapter 7 shows how a plan says it.

## Find unused files

The command `okasa orphans` finds files that nobody uses. It lists the files of a folder that no plan names. You give it the plans to read. The twelve parts are not listed, because the plan names `scratch/parts`. It exits with 1 when a plan it reads is incomplete, as here.

<!-- run exit 1 -->
```bash
okasa orphans scratch --plans result.zarr
```

<!-- output -->
```text
INCOMPLETE: 1 of 1 plans read is incomplete, so a file listed here may still be needed.
  result.zarr: the plan does not say whether it is complete.

FILES THAT NO KNOWN PLAN REFERENCES · in scratch
  path             size  note
  july_test.csv    33 B  no known plan references it
  old/2025-07.csv  45 B  no known plan references it

1 plan read, 1 incomplete, 0 not read. 0 records unmatched for a private or unresolvable path. 0 files above the hash limit matched by path only.
okasa deletes nothing. A file listed here may be needed by a run with no plan, or by a step a plan does not state.
```

## Key points

- The file carries its own plan. Every command of this chapter read the plan from `result.zarr`.
- If you edit `months.yaml`, its hash no longer matches. `needs` then finds no folder for the paths and marks each one "not checked". Pass `--root .` and the spec shows "present, hash differs".
- `orphans` lists only the files that no plan names. It deletes nothing, and says so.

Next: [steps that nobody described](7-steps-nobody-described.md).
