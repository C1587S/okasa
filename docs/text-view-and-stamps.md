# Text view and stamps

This page shows how to read the plan of a run as text, how to write the plan into the files a run makes, and how to export it as RO-Crate and W3C PROV.

A **plan** is the list of steps that a spec or a config file makes a tool take. okasa reads it without running anything and without importing the tool. The examples run from the folder `docs/tutorial/` and use its synthetic files. Some use `result.zarr`, which chapter 5 writes. Chapter 6 of the [tutorial](tutorial/6-source-of-a-file.md) shows the same commands step by step.

## Read a plan

**Concept mode** reads no data. It shows symbols, and a size is `?` unless the spec states it.

```bash
okasa show towns.yaml
```

```text
towns spec 0.6 · towns.yaml (3b3b1e39) · concept

DIMS
  sym  name    meaning  size or values  set by
  t    town             10
  r    region           2

ARRAYS
  sym  name         meaning
  X    temperature  mean July temperature per town
  W    population   population per town
  M    membership   region of each town
  Z    weighted     temperature times population
  N    total_w      population per region
  S    total_z      sum of Z per region
  Y    regional     weighted mean July temperature per region

OPS
  ←   read from the file
  ·   multiply by the weight
  Σt  sum over t, weighted by M

1.0 INGEST
  1.1  load      X ← ?       10 t                     ?
  1.2  load      W ← ?       10 t                     ?
  1.3  load      M ← ?       10 t × 2 r               ?

2.0 COMPUTE
  2.1  map       Z = X · W   10 t              =      ?
  2.2  contract  N = Σt W M  10 t × 2 r → 2 r  t → r  ?
  2.3  contract  S = Σt Z M  10 t × 2 r → 2 r  t → r  ?
  2.4  map       Y = S / N   2 r               =      ?

TRACK          1.1  1.2  1.3  2.1  2.2  2.3  2.4
  t      town      ●    ●    ●    ●  ↘ r  ↘ r    ·
  r      region    ·    ·    ●    ·    ●    ●    ●

Concept: no data file was read. Sizes come from the spec and are ? where it states none. Bytes are ? unless a data node declares a dtype. ● marks a dimension a step holds.
```

**Inspect mode** reads the real sizes from a config file and from the files it names, as an adapter reads them. Pass `--inspect`. A gridded file gives its dimension sizes and element type from its header. A table gives the number of distinct values of its dimension columns and its row count. No array value is read. A spec has no config, so `--inspect` applies to the [adapters](adapters.md).

## Parts of the view

| Part | What it holds |
| --- | --- |
| Header | tool and version · config file and the start of its SHA-256 · date · mode · completeness |
| GAPS | one line for each gap. Absent when the plan is complete. See [completeness](#completeness-and-gaps) |
| DIMS | symbol, name in the plan, meaning, size or the values the config names, the config key that sets it. Every dimension has its own symbol |
| ARRAYS | the symbols the flow uses: symbol, node id, meaning |
| OPS | one line per operator the formulas use |
| Steps | grouped by function: `1.0 INGEST` for loads, then one group per stage of the flow |
| TRACK | one row per dimension, one column per step. A size or `●` where the step holds the dimension. `↘ a` where it is contracted into `a`. `✕` where it is removed |
| NOTES | the long notes of a dimension or an array. The meaning columns hold one short phrase. Then the `user.*` and `git.*` annotations of the run and of steps |
| RUN | one row per step with a Slurm record, and a total row. See [Slurm records](slurm-records.md) |
| COVERAGE | the coverage a spec states, or the targets that arrive from a manifest |
| DOCUMENT, PAIRS | only in a plan read from a manifest or a dry run by an adapter: the document and the pairs of steps whose order it fixes, each with its reason |

The columns of a step are its number, its verb, a compact formula, its shape, its change, its size in bytes, a note and its main config key.

- A change reads `r → a` for a contraction of `r` into `a`, `b g → q` for a reduction that adds `q`, and `=` when the dimensions stay.
- A step that does not commute with a sum says which order the run takes, for example `does not commute with 2.2. The run takes it after 2.2`. This states the run, not a rule of science. See [commutation](#commutation-and-conditions).
- A shape gives each size and then the symbol of its dimension, for example `222 a × 3 w`. Shapes leave out dimensions of length 1, and the footer names them.
- A long table shows its rows.

| Option | View |
| --- | --- |
| `--brief` | header and steps |
| none | legends, steps and track |
| `--math` | the default view with the full formula under each step |
| `--json` | the plan as JSON |

`okasa show` reads a spec, a config file with `--adapter NAME`, or an output that holds a plan. `--bind NODE=PATH` reads another file for a node of a config.

## Completeness and gaps

A plan says whether it states every step the run takes. The header ends with `complete` or `incomplete, N gaps`. A `GAPS` section lists each gap.

| Kind | Meaning |
| --- | --- |
| `unknown-op` | the run takes an operation the adapter or the spec does not know |
| `unknown-key` | the config sets a key the adapter does not know |
| `not-modelled` | the adapter knows the feature and refuses to draw its order |
| `upstream` | the input was made by steps nobody declared |

Every view says so.

- Figures print `INCOMPLETE` under the title.
- The methods paragraph adds a sentence.
- `cell_methods` adds a CF `comment`.
- PROV and RO-Crate carry `okasa:complete` and the gaps.

A plan that states nothing has `complete: null`.

A spec states completeness by hand in `meta.plan.complete` and `meta.plan.gaps`. See the [spec format](reference/spec.md#metaplan) and chapter 7 of the [tutorial](tutorial/7-steps-nobody-described.md). A spec that lists gaps and no `complete` is incomplete. The Python API has `Flow.completeness(complete, gaps)`.

## Coverage stated in a spec

A step can leave entries out. A spec states how many in `meta.plan.coverage`, next to `meta.plan.complete`. The fields are in the [spec format](reference/spec.md#metaplan). okasa reads no value, so it prints the numbers you write. Chapter 4 of the [tutorial](tutorial/4-stations-left-out.md) shows it.

Every view says so. The text view has a `COVERAGE` section after the steps. `sankey` and `minard` split the band that enters the step: a band of `left_out / total` of its width leaves the flow and ends in a bar. Other figures print one line under the title, such as `2 of 12 stations left out at 2.1: no region in the lookup table.` The methods paragraph adds a sentence. Each of them says that the spec stated it and okasa did not measure it. In the plan the entries are `stated_coverage`, each with `source: spec`.

## Commutation and conditions

`commutes` says whether a step gives the same values before or after a sum over another dimension. Each step states `commutes`: `yes`, `no`, `when` or `unknown`. A `when` step lists condition ids. Each id has one sentence in the vocabulary.

| Step | `commutes` | Condition |
| --- | --- | --- |
| A weighted sum, a window mean | `when` | `same-missing`: the inputs have values in the same cells |
| A mean over members | `when` | `same-missing` and `same-members`: every target pools the same members |
| Quantiles | `no` | an order statistic never commutes with a sum |

The plan field `linear` is true only for `yes`. A conditional sum is never labelled a mean in `cell_methods`. Chapter 3 of the [tutorial](tutorial/3-order.md) shows an order that matters.

## Producers

A **producer** is a step that made the data before the tool read it. You declare it, so that it is never silent. A data node of a spec lists its producers in `produced_by`. The text view prints `made before the tool: <title> (<by>)` under its load step. A producer with no declared source prints `(source unknown)`. A config that cannot hold producers takes them from a side file. See [adapters](adapters.md).

## plan.json

`plan.json` is the plan as a JSON file. In Python, build the plan of a spec, print it and get it as JSON.

```python
from okasa.provenance import spec_plan

p = spec_plan("months.yaml")
print(p.text("brief"))
p.to_json()
```

```text
months spec 0.6 · months.yaml (7c5fe5cd) · concept

1.0 INGEST
  1.1  load      T ← months          3 c × 365 d                      ?    [storage].path

2.0 COMPUTE
  2.1  contract  P = mean[d ∈ m](T)  3 c × 365 d → 3 c × 12 m  d → m  ?
  2.2  map       M = ∪(P)            3 c × 12 m                =      ?

Concept: no data file was read. Sizes come from the spec and are ? where it states none. Bytes are ? unless a data node declares a dtype. ● marks a dimension a step holds.
```

The fields are in the [plan format](reference/plan-format.md). A plan holds relative paths only, or paths a site file declares (see below). A path the config gives as absolute is written relative to the config's folder when it lies inside it. A plan also holds the flow spec it came from, so a figure can be drawn from it.

## Private paths and site files

A plan shows no absolute path unless you declare its root. An absolute path outside the config folder keeps only its last component. This holds for the plan, the derived spec, notes, config records, every figure, the text view, the methods paragraph, PROV, RO-Crate, stamps, annotations and `okasa diff`. Paths with a `home_dirs` folder, and paths under `/Users/`, `/home/` or `~`, are always private. A `$VAR/...` path and a URI such as `gs://` stay as written.

A site file declares the roots that may show. It is named `okasa.sites.toml`.

```toml
# Roots that may be shown, and the name each one prints as.
[roots]
"/project/example-share" = "share:"
"/Volumes/example-share" = "share:"
"/project/surge" = "/project/surge"   # a name equal to the root keeps the path as written
```

The path `/project/example-share/gcp/outputs/x` prints as `share:gcp/outputs/x`. The longest root wins. Two roots with one name print the same text, so a plan made on the cluster and one made on a mounted drive do not differ in a path.

okasa uses the first of these. It never merges files.

1. `--sites FILE`, or the `sites` argument of `plan()`. The option exists on `render`, `plan`, `show`, `methods`, `diff`, `needs`, `who-needs`, `orphans`, `annotate` and `multiples`.
2. The environment variable `OKASA_SITES`.
3. The nearest `okasa.sites.toml` in the config folder or a parent folder.
4. `~/.config/okasa/sites.toml`.

With no file, no root is declared. A plan that shows a declared root needs its site file when you read it again.

## Stamp outputs

A **stamp** writes the plan into a file that a run makes, so that the file can later tell where it came from. `plan.stamp(target)` stamps an output. A dataset or a frame is copied and returned. A path is changed in place.

| Output | Where the plan goes |
| --- | --- |
| xarray dataset, Zarr store | attributes `okasa_plan`, `history` and `provenance`. `cell_methods` on each data variable |
| NetCDF | global attributes `okasa_plan`, `history` (one CF line per step) and `provenance` (PROV-XML). `cell_methods` on each data variable |
| Parquet | the key-value metadata `okasa_plan` |
| CSV, TSV, other files | a sidecar `<file>.plan.json` |
| SVG | a `<metadata id="okasa-plan">` block |
| pandas frame | `frame.attrs["okasa_plan"]` |

Every stamp also writes the PROV records of the output beside it, as `<stem>_provenance.xml` and `<stem>_provenance.json`. Chapter 5 of the tutorial stamps `result.zarr` with one line in `combine.py`. This stamps a CSV file with the plan of `towns.yaml`:

```python
from okasa.provenance import spec_plan

p = spec_plan("towns.yaml")
p.stamp("data/towns.csv")
```

This writes `data/towns.csv.plan.json` and the two PROV records, and leaves `towns.csv` as it was.

`cell_methods` lists every contraction and reduction in step order, for example `town: sum (comment: step 2.2, into region)`. Every method is a word of Appendix E of the CF conventions 1.13[^cf]. A step that takes quantiles has no word there, so it is not listed. `history` names it.

Read a stamped output back:

```bash
okasa show data/towns.csv --brief
okasa render result.zarr --theme schema -o plan.svg
```

`okasa render` draws the flow the plan holds. Its sizes are those the spec fixes.

## Annotations

An **annotation** is a note on the run or on one step of a plan. It can be a free note, the commit the run used, or a Slurm record.

```python
p.annotate(None, {"user.purpose": "rerun after the weights fix", "git.commit": "a1b2c3d"})
p.annotate("2.1", {"user.note": "task 4 hit one node"})
```

`annotate` returns the plan. A value of `None` removes the key. A failed call changes nothing. The same from the shell, on a stamped output or a `plan.json`:

```bash
okasa annotate result.zarr --set user.purpose="rerun after the weights fix"
okasa annotate result.zarr --set user.note="task 4 hit one node" --step monthly_mean
okasa annotate result.zarr --unset user.purpose
```

```text
annotated the run of result.zarr: 1 set, 0 removed
annotated step monthly_mean of result.zarr: 1 set, 0 removed
annotated the run of result.zarr: 0 set, 1 removed
```

The command writes the plan back the way it was stamped. A value that parses as JSON is stored as JSON, else as text. `--step` takes a step id or a number.

| Rule | Detail |
| --- | --- |
| Key | `namespace.name`. The namespaces are `user`, `git` and `slurm`. Any other is an error |
| `slurm.*` | Only the allowlist of [Slurm records](slurm-records.md), or a field named in `slurm.included` |
| Value | Any JSON value. NaN and infinity are refused |
| Paths | A text value that starts with `/`, `~` or a drive letter is refused. A plan holds relative paths only |
| Size | At most 64 KiB as compact JSON for the whole plan. A write past it fails and changes nothing |

Two refused writes, as run:

```bash
okasa annotate result.zarr --set foo=1
okasa annotate result.zarr --set user.dir=/home/me
```

```text
okasa: annotation key 'foo' is not of the form namespace.name
okasa: annotation 'user.dir': '/home/me' looks like an absolute path. A plan holds relative paths only
```

Annotations survive `stamp`, `show`, `diff` and the PROV export. The fields are in the [plan format](reference/plan-format.md#annotations).

### Annotations in the text view

`okasa show` prints `user.*` and `git.*` in `NOTES`, one line each, run first. This is the end of the view of `result.zarr` after the first two commands above:

```text
NOTES
  run  user.purpose  rerun after the weights fix
  2.1  user.note     task 4 hit one node
```

`slurm.*` goes to the `RUN` section.

`okasa diff` ends with an `ANNOTATIONS` table. See [compare two runs](#compare-two-runs).

## Methods paragraph

`okasa methods` prints one paragraph of prose for the methods section of a paper. It reads a spec, a config file, a stamped output or a plan.json, as `okasa show` does.

```bash
okasa methods result.zarr
```

```text
This paragraph describes a run of months (spec 0.6) as the spec file months.yaml states it. okasa 1.0.0 wrote it in concept mode from that file alone, without reading the input files, so the text states no sizes. The run reads the daily temperature, one file per month (months) with the dimensions city and day. It first averages the days of each month (P = mean[d ∈ m](T)). It then applies the step “combine the twelve months” (M = ∪(P)). The run writes parts and result.zarr. The spec file is identified by the first 12 characters of its SHA-256 hash, 7c5fe5cd01ee.
```

Every clause comes from the plan. The paragraph names:

- the tool and its version,
- the source of the plan and its mode,
- the inputs,
- the steps in the order the run takes them, and what the plan says of that order,
- whether the plan is complete,
- the files written and the config file.

Dimensions are named in words, from the meaning the plan gives them, with sizes when the plan holds them. A formula is copied from the plan as it stands, once, in brackets after the clause it supports. The text has no step numbers, no config keys and no full hash. It gives the first 12 characters of the hash of the config file.

A verb comes from the kind of the step and its declared properties: the transform, the weights and their rule, the statistic labels. It never comes from the name of a tool. A step that the plan gives no verb for is named by its title. Steps that change no value and no dimension, such as a stack, an attach, an order or a write, are named in one closing sentence. No step is left out.

Commutation is stated as the plan holds it. The paragraph says which steps the run takes after which, and that they do not commute. It says under which condition steps give the same values in either order, and that the plan does not settle it. It never says which order is right.

A plan read from a manifest or a dry run takes its order only from the document's `order_constraints`. The paragraph quotes the reason of each one. It then says that the document states no order for any other pair. okasa never reads such a pair as commuting.

`--verbose` adds the config keys with their values, by operation, and the full SHA-256 of the config file and of the call file.

A clause the plan cannot support is left out. A plan with no weights gets no clause about weights. A plan made without files states no size. A plan that states every step says so. A plan that does not says what it misses, one sentence for each gap. The paragraph does not say that the run happened.

## RO-Crate

RO-Crate is a standard way to describe a set of research files and how they were made. A plan exports as an RO-Crate 1.3 metadata file[^rocrate]. It needs no extra package.

```python
from okasa.provenance import spec_plan, write_rocrate

print(write_rocrate(spec_plan("months.yaml"), "crate"))
```

```text
crate/ro-crate-metadata.json
```

For a config read by an adapter, `okasa plan CONFIG --adapter NAME --view rocrate -o crate` writes the same file. The crate holds what the plan holds and nothing more.

| Plan | RO-Crate |
| --- | --- |
| input and output files | data entities `File`, with `sha256` when the plan read the file. A Zarr folder is a `Dataset` with a final slash and no hash |
| config file, call file | data entities, with `sha256` |
| tool and its version | `SoftwareApplication` with `softwareVersion` |
| okasa | `SoftwareApplication` |
| step | `CreateAction` with the tool as `instrument`, its inputs as `object` and its arrays and files as `result` |
| step times | `startTime` and `endTime`, from `slurm.start` and `slurm.end` when recorded. `actionStatus` follows `slurm.state` |
| array in memory | `Dataset` with an `@id` that starts with `#`, so it is not a data entity |

The paths are those of the plan. They are relative to the config folder and never absolute, as in `plan.json`. The crate root is that folder. Write the metadata file there, or copy the files to the same paths below another folder. A call file outside the config folder is a local entity with no path. The plan states no license, so the root says so in words.

## W3C PROV

PROV is the W3C standard for provenance, the record of where a file came from. A plan exports as W3C PROV[^prov] with the `prov` package, in PROV-JSON and PROV-XML. Install it with `pip install "okasa[prov]"`.

There is one record per output file, named the way ESMValTool names its records. A record holds the output and only the steps, arrays and files it derives from. It is written beside the output as `<stem>_provenance.xml` and `<stem>_provenance.json`. Every stamp writes it. NetCDF and Zarr outputs also carry the PROV-XML in the attribute `provenance`.

ESMValTool's tools load such records with the `prov` package and find the standard PROV structure. The attributes ESMValTool adds for its own recipes, authors and projects are absent, since an okasa plan has none.

```python
from okasa.provenance import spec_plan

record = spec_plan("months.yaml").to_prov("result")  # a prov.model.ProvDocument
```

The argument is the name of an array that a step makes. Leave it out for the whole plan.

| Plan | PROV |
| --- | --- |
| step | `prov:Activity` `step:<id>`, associated with the tool |
| array | `prov:Entity` `array:<id>`, generated by its step, derived from the step's inputs |
| file | `prov:Entity` `file:<relative path>`. A load uses it. A step generates an output file |
| config file, call file | `prov:Entity`, used by every step |
| tool and its version | `prov:SoftwareAgent` `software:<tool>@<version>` |
| okasa | `prov:SoftwareAgent`, to which the plan is attributed |
| dimension transforms | `okasa:contract_into`, `okasa:reduce`, `okasa:introduce`, `okasa:select` on the activity |
| completeness | `okasa:complete` and `okasa:gaps` on the plan entity, `okasa:gap` on the step a gap touches |
| other facts | `okasa:op`, `okasa:formula`, `okasa:linear`, `okasa:commutes`, `okasa:conditions`, `okasa:config_keys`, `okasa:note`, `okasa:dims`, `okasa:dtype`, `okasa:bytes`, `okasa:sha256` |

The prefixes are URNs: `okasa` is `urn:x-okasa:ns#`, and `file`, `array`, `step` and `software` are `urn:x-okasa:<prefix>:`.

A step with a Slurm record gets its start and end time. They are `prov:startTime` and `prov:endTime` in PROV-JSON and PROV-XML, and `prov:startedAtTime` and `prov:endedAtTime` in PROV-O. A run record makes one more activity, `run:<job id>`, with the times of the run. Every other `slurm.*` key is an `okasa:` attribute of its activity. Times without a zone are written as they are.

### PROV graph

The `prov` layout draws the record with the PROV conventions: ovals for entities, rectangles for activities, houses for agents, and named relations. Arrows point back in time, from the later element to the earlier one. Fills are muted versions of the PROV colours. A step with a record prints its start and end time.

```bash
okasa render result.zarr -l prov -o prov.svg
```

```text
wrote prov.svg (16,195 bytes)
```

![The PROV graph of result.zarr](tutorial/figures/ch6-prov.svg)

Fold groups with `--collapse`. The graph never folds by itself.

## Compare two runs

`okasa diff A B` compares two plans. A and B are stamped outputs, `plan.json` files, or config files read with `--adapter`. Steps are matched by id. This example compares the plan of `monthly.yaml` of chapter 1 with the plan inside `result.zarr`. First stamp the plan of `monthly.yaml` into an output:

```python
import xarray as xr

from okasa.provenance import spec_plan

ds = spec_plan("monthly.yaml").stamp(xr.Dataset())
ds.to_zarr("monthly.zarr", mode="w", zarr_format=2)
```

```bash
okasa diff monthly.zarr result.zarr
```

```text
a: monthly.zarr · concept · 2 steps
b: result.zarr · concept · 3 steps

CONFIG
                          a         b
  months.yaml  file hash  adf7ded8  7c5fe5cd

INPUTS
                 a  b
  1.1 T  months  ?  data/months

STEPS
                                              a                   b
  1.1  daily temperature, one file per month  T ← ?               T ← months
  2.1  monthly mean                           M = mean[d ∈ m](T)  P = mean[d ∈ m](T)
  2.2  combine the twelve months              -                   map

5 changes. Nodes of b touched: 3. - marks a value absent on that side. The figure marks the touched nodes.

ANNOTATIONS
  scope  key        a  b
  2.1    user.note  -  task 4 hit one node

1 annotation differ. They do not change the exit code and the figure does not mark them.
```

The exit code is 0 when nothing differs, 1 when something does, 2 on an error. The `ANNOTATIONS` table shows the one annotation left after the three annotate commands. Two runs of one spec are the same plan. They differ in their annotations only, and the exit code stays 0.

`--figure -o diff.svg` draws the flow of B. A changed step keeps full weight and prints `Δ`, then what changed. Every other step is dimmed. The figure uses no colour for the change, so it reads in grayscale. `--json` prints the same changes as data. The text view and the figure come from one model, `okasa.provenance.diff`.

## Long lines

A step line of a large flow in inspect mode can pass 150 characters. On a terminal, `okasa show` wraps the shape column to the terminal width. It breaks after `→` and `×`, and never between a size and its index letter. `--width 100` wraps to 100 columns anywhere, and `--wide` keeps one line per step. Only the shape column wraps. A long config key keeps its line, so a line can still pass the width.

## Limits of a plan

- Steps follow the flow the adapter or the spec states. Only the configured member of a choice is a step.
- In inspect mode a file that does not exist gives `not read: not found`, and its sizes stay `?`.
- A figure drawn from a stamped output shows the sizes the spec fixes, not the sizes read in inspect mode.

## References

[^cf]: Eaton, B., Gregory, J., Drach, B., Taylor, K., Hankin, S., et al. (2025). *NetCDF Climate and Forecast (CF) Metadata Conventions*, version 1.13, 17 December 2025. [cfconventions.org](https://cfconventions.org/Data/cf-conventions/cf-conventions-1.13/cf-conventions.html), [doi:10.5281/zenodo.17801666](https://doi.org/10.5281/zenodo.17801666).
[^rocrate]: Sefton, P., Ó Carragáin, E., Soiland-Reyes, S., Corcho, O., Garijo, D., et al. (2026). *RO-Crate Metadata Specification 1.3*. Zenodo. [researchobject.org](https://www.researchobject.org/ro-crate/specification/1.3/), [doi:10.5281/zenodo.20720080](https://doi.org/10.5281/zenodo.20720080).
[^prov]: Moreau, L., and Missier, P. (eds.) (2013). *PROV-DM: The PROV Data Model*. W3C Recommendation, 30 April 2013. World Wide Web Consortium. [w3.org](https://www.w3.org/TR/2013/REC-prov-dm-20130430/).
