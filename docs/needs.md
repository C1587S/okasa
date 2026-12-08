# Files a run needs

This page shows how to find the files a run needs, and the files that no run uses.

Three commands read plans and list files.

| Command | Lists |
| --- | --- |
| `okasa needs` | the files a run needs |
| `okasa who-needs` | the plans that use a file |
| `okasa orphans` | the files under a folder that no known plan uses |

- They read plans only, never a data value.
- They print no absolute path.
- okasa deletes nothing.

The examples run from the folder `docs/tutorial/` after chapter 5 wrote `result.zarr`. Chapter 6 of the [tutorial](tutorial/6-source-of-a-file.md) shows the same commands step by step.

## Files of a run

`needs` lists the files that a run reads and writes, and checks each one. It reads the plan from a stamped output, a `plan.json`, a sidecar, a config file with `--adapter`, or a manifest or dry run that an adapter reads. It lists the config, the call file, the document, the sources and the derived files. Each row gives the steps of the file, the first eight characters of its hash and its status.

<!-- needs-output: needs result.zarr -->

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

The spec `months.yaml` has the hash that the stamp records, so okasa trusts it and the paths start from its folder. A file that okasa did not compare is `present, not hashed`, and the reason is printed under the row. The plan does not say whether it is complete, so the exit code is 1.

With `--root DIR` the paths start from the folder you name. A file that okasa did not check has the status `not checked`, never `missing`.

## File status

| Status | When |
| --- | --- |
| `present, hash matches` | The file exists, the plan holds a hash and the file has it |
| `present, hash differs` | The same, and the hashes differ |
| `present, not hashed` | The file exists and okasa did not compare. The reason is printed under the row |
| `missing` | The path resolves and nothing is there |
| `not checked` | The path cannot be resolved. The reason is printed under the row |

| Reason | Meaning |
| --- | --- |
| `the plan holds no hash` | Nothing to compare. okasa never hashes a file the plan holds no hash of |
| `a folder` | A Zarr store, a tree or a folder of leaves |
| `pattern not expanded` | A tree has `{level}` parts. The folder is checked, the pattern is not |
| `larger than 1 GiB` | Above `--hash-limit` |
| `--no-hash` | Hashing is off |
| `it holds this plan` | The target is a stamped output. The stamp changed its bytes |
| `private path` | The plan keeps only the last component of a path outside its folder |
| `private path, or missing` | A bare name that is not under the base. It may be a private path or a missing file |
| `remote store` | `gs://`, `s3://`, `https://`. okasa uses no network |
| `variable` | A path that starts with `$` |
| `no base. Pass --root DIR` | A relative path and no folder to start from |

okasa hashes files up to 1 GiB. `--hash-limit SIZE` changes it. It takes `500MB`, `0` or `none`. `--no-hash` turns hashing off.

## Bases and roots

A plan holds relative paths. A **base** is the folder that okasa reads them from. okasa uses the first base that applies.

1. `--root DIR`. You name the folder. okasa trusts it. It replaces the root of a document, for a document written on a cluster and read on a mount.
2. The root of a manifest or dry run that you read directly. It is kept in memory.
3. The folder that holds the config of the plan, when the config has the hash the plan records. okasa looks in the folder of the plan file, then in each parent, then in the current folder.
4. For a plan made from a document, the same search with the document.
5. None. Relative paths are `not checked`.

A **site file** gives a name to each root folder that a plan may show. See [private paths and site files](text-view-and-stamps.md#private-paths-and-site-files). A path can begin with such a name, as in `lab:data/x.csv`. okasa then tries each root of that name, and the first path that exists wins. `--sites FILE` names the site file.

## Plans that use a file

`who-needs` tells you which plans use a file, for example before you move it. `who-needs FILE --plans PATH` reads the plans under `PATH`. A folder is searched in every subfolder. Hidden folders, `node_modules`, `.venv`, `_build` and `__pycache__` are left out. A `.json` is a plan, or a document an adapter claims. A Parquet, NetCDF, HDF5, SVG or Zarr file is read for a plan it holds. Other files are not looked at. Each file left out is counted with its reason.

A plan references a file in three ways.

| Match | Rule |
| --- | --- |
| `same path` | The file resolves to the path of a record of the plan |
| `same bytes, other path` | The plan holds a SHA-256 and the file has it. A moved or renamed copy |
| `inside a named folder` | The plan names a folder or a tree and the file lies in it |

A file that shares only a name with a record is `same name only`. It is a hint in its own table and is never counted as a reference.

<!-- needs-output: who-needs data/months/2025-01.csv --plans result.zarr -->

```text
INCOMPLETE LIST
  result.zarr: the plan does not say whether it is complete.
who-needs · 2025-01.csv · 1 plan read under result.zarr · 0 skipped

  plan         role    steps      match
  result.zarr  source  reads 2.1  inside a named folder

1 plan references it. 1 plan is incomplete (unstated). Exit 1.
```

## Files no plan names

`orphans` finds files that may be left over. `orphans FOLDER --plans PATH` lists the files under a folder that no known plan references. A file is referenced by path, by bytes or by a folder a plan names. Hidden files and folders are left out. A Zarr store counts as one file. A plan file that was read is not listed. `--no-recurse` looks only at the folder itself.

<!-- needs-output: orphans scratch --plans result.zarr -->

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

The answer is never certain. A run may have no plan. A plan may be incomplete. A path may be private, so only a hash can match it. Each line says `no known plan references it`. The footer counts the plans read, the plans that were incomplete or not read, the records that could not be matched, and the files above the hash limit that matched by path only. No option acts on files, and no output is a command that a shell could run.

## Incomplete lists

An incomplete plan makes an incomplete list. All three commands print the causes in one block before the table, one line per incomplete or unread plan. `orphans` opens the block with a line that says a file listed may still be needed. The footer keeps the counts. `--json` lists every cause.

| Cause | What the list lacks |
| --- | --- |
| A gap `upstream` | The files that made the input |
| A gap `unknown-op`, `unknown-key`, `not-modelled` or `newer-list` | Files the step reads or writes |
| A gap `unknown-version` or `invalid-document`, or a plan that fails to load | All files of that plan. The plan is named as not read |
| `complete` is null | The plan does not say whether it is complete |
| A tree folder with a pattern | The files under the folder that match the pattern are not checked one by one. The folder is checked, so the exit code is never 0 |
| A source made by a plan that was not followed | The files of that plan |

A gap `conflict` changes no file and adds no line.

## Chains

With `--plans`, `needs` follows each source to the plan that made it. A plan made it when it writes the same path, writes the same bytes, or has the hash of the document that the load records. The sources of that plan are listed as `needed through` the file. `--depth 1` is the default. `--depth 0` turns chains off. A plan already on the path is not entered again and the footer says `cycle at <plan>`.


## Exit codes and JSON

| Code | Meaning |
| --- | --- |
| 0 | The answer is complete and every file was checked. `needs`: nothing missing, differing or unchecked. `who-needs`: a plan references the file and every plan was read and complete. `orphans`: every plan was read and complete, and every record was resolved |
| 1 | Anything else. Listing files is not a failure |
| 2 | A usage or read error |

A script that reads 0 as a go-ahead gets 0 only when okasa checked everything it states.

`--json` prints one object of format `okasa.needs`. The schema is [`docs/schemas/needs.schema.json`](schemas/needs.schema.json). Print it with `okasa schema --kind needs`. `-o FILE` writes the answer to a file. It is the one file these commands write.

| Key | Holds |
| --- | --- |
| `complete`, `certain` | `certain` is true exactly when the exit code is 0 |
| `incomplete` | Each cause, with `plan`, `kind`, `step` and `text` |
| `plans`, `skipped` | The plans found, read or not, and the files left out with their reasons |
| `files` | `needs`: one record per file |
| `references` | `who-needs`: each record that matches, with `match` |
| `unreferenced` | `orphans`: `path`, `size` and `same_name` |
| `counts`, `notes` | Totals by status, and the sentences of the footer |

## Limits of the lists

- Remote stores are listed and never checked. okasa uses no network.
- A plan that names a tree keeps it as a folder and a pattern. The pattern is not expanded.
- A plan does not name every file. `orphans` lists a file that no plan names. That is the honest answer.
- A folder that a scheduler purges looks like any missing path. okasa does not know why a file is gone.
- Files above the hash limit match by path only.
- `--root` applies to every plan read, not only the target.
