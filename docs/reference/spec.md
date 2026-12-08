# Spec format

This page lists every field that a spec can carry, one table per object.

A spec is a YAML or JSON file that describes a computation: its data, its steps and how they connect. An unknown key is an error. A typo in a field name fails, and the message names the node and the field. The JSON Schema is [spec.schema.json](../schemas/spec.schema.json). Print it with `okasa schema`.

## A small spec

This flow has a data node, an array job and a dependency between two jobs. Save it as `demo.yaml`. The data are synthetic.

<!-- example: nodes-yaml -->
```yaml
# Synthetic data. Values are illustrative.
schema_version: "0.6"
kind: flow
id: spec_demo
title: Spec demo
dimensions:
  station: {size: 12}
  month: {size: 12, role: time, symbol: m}
nodes:
  - id: readings
    label: Station readings
    dims: [station, month]
    units: degC
    glyph: series
    storage: {tier: scratch, path: scratch/readings.nc, retention: purged after 30 days}
    view: {shape: hexagon, face: ["Network=meta.network"], badges: [meta.network]}
    meta: {network: north}
  - id: mean
    label: Monthly mean
    kind: op
    inputs: [readings]
    symbol: mean
    transform: {reduce: [station]}
    formula: M = mean_s T
    exec:
      engine: slurm
      array: {range: 1-12, throttle: 4, over: month}
      resources: {cpus_per_task: 1, mem: 2G, time: "00:20:00"}
      container: {runtime: apptainer, image: stats.sif}
  - id: summary
    label: Summary
    kind: op
    exec: {engine: slurm, singleton: true}
edges:
  - {source: mean, target: summary, kind: control, dependency: afterok}
```

```bash
okasa render demo.yaml --layout hpc-plan -o demo.svg
```

```text
wrote demo.svg (17,271 bytes)
```

A node without `kind` is a data node. The shorthand `inputs: [a, b]` adds one data edge from each listed node. Every node can carry a `concept`, which names what it is and picks its icon. See [vocabulary](../vocabulary.md).

## schema_version

A spec declares `schema_version`. This build reads `"0.1"`, `"0.2"`, `"0.3"`, `"0.5"` and `"0.6"`. Declare `"0.6"` to use every field on this page. A spec that uses a field of a newer version than it declares fails, and the error names the version to set. A spec that declares nothing gets `"0.3"`, or the lowest later version that holds its fields.

## Every node

These fields exist on data nodes, operations and external nodes.

| Field | Type | Meaning | Example |
| --- | --- | --- | --- |
| `id` | text | Unique id. Letters, digits, `_`, `-` and `.` | `readings` |
| `type` | text | Name of a [node type](../write-a-node-type.md) | `station` |
| `label` | text | Printed name. Falls back to the id | `Station readings` |
| `short` | text | Short label for compact nodes | `Tracks` |
| `description` | text | One sentence, shown in the inspector | `Synthetic tracks` |
| `notes` | list of text | Notes. Printed in full detail only | `[from the setup file]` |
| `code` | object | Where the code is. See [code reference](#code-reference) | `{path: run.py}` |
| `stage` | text | Stage id, in a variant set only | `fit` |
| `group` | text | Function group number, `<n>.0` | `2.0` |
| `group_title` | text | Title of the function group | `Aggregate` |
| `level` | `D1`, `D2` or `D3` | Processing level: model output on native regions, aggregated to target regions, summary statistics | `D2` |
| `view` | object | See [view hints](#view-hints) | `{shape: hexagon}` |
| `meta` | map | Free key-value pairs. They show in the inspector | `{network: north}` |
| `concept` | text | Vocabulary id that gives the default icon. Inferred when unset | `raster` |
| `caveats` | list of text | Short lines printed at every detail level | `[pointwise, not additive]` |
| `config` | list | Config keys that produced the node. See [config record](#config-record) | `[{file: run.toml, key: stats.quantiles}]` |

## Data node

An array, a table, a matrix or a file. Add `kind: data` or leave `kind` out.

| Field | Type | Meaning | Example |
| --- | --- | --- | --- |
| `kind` | `data` | Node kind | `data` |
| `dims` | list of text | Dimension names in order. `null` takes them from the producing operation | `[station, time]` |
| `sizes` | map | Sizes for this node only. They override flow-wide sizes. Keys must be in `dims` | `{time: 12}` |
| `glyph` | text | A registered glyph. See `okasa glyphs` | `series` |
| `format` | text | File format | `netcdf` |
| `units` | text | Units of the values | `degC` |
| `dtype` | text | Element type | `float32` |
| `normalization` | `per_source` or `per_destination` | Which sums of a weight matrix are one | `per_source` |
| `storage` | object | Where the data lives. See [storage](#storage) | `{tier: scratch}` |
| `symbol` | text, at most 120 characters | Name of the object in notation | `W` |
| `variables` | list or map | Variables the node holds, or name to a [variable](#variable). They share one name space with `dims` | `[weight]` |
| `produced_by` | list of objects | Steps that made the data before the tool read it. Each has a `title`, a `source` (`declared` or `unknown`), the tool that ran it (`by`) and a `note`. See [steps before the tool](#steps-before-the-tool) | `[{title: 1st and 99th percentile clamp, by: clamp.py}]` |

## Operation

A step that turns inputs into an output. Add `kind: op`.

| Field | Type | Meaning | Example |
| --- | --- | --- | --- |
| `kind` | `op` | Node kind | `op` |
| `symbol` | text, at most 120 characters | Operator symbol or notation | `Σ` |
| `op` | text | The kind of operation in words | `weighted contraction` |
| `transform` | object | Change of dimensions. See [transform](#transform) | `{reduce: [time]}` |
| `formula` | text, list or object | One line of notation, a list of lines, or [cases](#formula-cases) | `y = W x` |
| `exec` | object | How it runs. See [exec](#exec) | `{engine: slurm}` |
| `needs` | list of text | Conditions the step needs, each one line of notation or words | `[x = (n, d)]` |
| `needs_normalization` | `per_source` or `per_destination` | The normalization the step needs from its weights. A data input with another one gives a warning | `per_source` |
| `commutes` | `yes`, `no`, `when` or `unknown` | Whether the step commutes with a weighted sum over another axis. It wins over the concept | `no` |
| `conditions` | list of text | Ids of the conditions of the vocabulary under which it commutes. Only with `commutes: when` | `[same-missing]` |
| `couples` | list of text | Dimensions an opaque step couples. See [opaque coupled step](#opaque-coupled-step) | `[region, crop]` |

### Opaque coupled step

`couples` marks a step whose output cell may depend on every input cell along the listed dimensions, as a market model across regions and crops does. The plan draws a box and claims nothing inside. The text view prints `couples r, c` and the verb `opaque`. Every order against another step reads `?`.

### Steps before the tool

`produced_by` on a data node states what was done to the data before the tool read it. Every view shows it: the text view under the load step, the methods paragraph, PROV, RO-Crate and the caveats of the node in a figure.

## External node

Code or a service outside the described repository. Add `kind: external`. Its inside is not drawn.

| Field | Type | Meaning | Example |
| --- | --- | --- | --- |
| `kind` | `external` | Node kind | `external` |
| `dims` | list of text | Dimension names, as for a data node | `[station]` |
| `sizes` | map | Sizes for this node only | `{station: 12}` |
| `system` | text | Name of the outside system | `Solver` |
| `exec` | object | How it runs. See [exec](#exec) | `{engine: local}` |
| `symbol` | text, at most 120 characters | Name of the object in notation | `F` |
| `variables` | list or map | Variables, as for a data node | `[gmst]` |
| `produced_by` | list of objects | Steps made before the tool, as for a data node | `[{title: clamp, source: unknown}]` |

## Variable

One entry of `variables` in map form. A variable holds values, not an index.

| Field | Type | Meaning | Example |
| --- | --- | --- | --- |
| `dtype` | text | Element type of the values | `float64` |
| `units` | text | Units of the values | `K` |
| `label` | text | Human label | `area weight` |
| `symbol` | text | Name in notation | `V^{hist}` |

## Config record

One entry of `config`. Adapters write it. Each key is also the track `config:<key>`.

| Field | Type | Meaning | Example |
| --- | --- | --- | --- |
| `file` | text | Config path as given to the adapter. Required | `run.synthetic.toml` |
| `key` | text | Dotted key path. Required | `stats.quantiles` |
| `line` | whole number | First line of the key, when known. A hint | `12` |
| `value` | text, at most 200 characters | The value as short text | `[0.05, 0.5, 0.95]` |
| `dim` | text | The row the key concerns | `quantile` |
| `argument` | `true` or `false` | The value is a call argument, not a key of the file | `false` |

## Formula cases

A `formula` that defines one quantity by cases. It draws one brace with one row per case.

| Field | Type | Meaning | Example |
| --- | --- | --- | --- |
| `lhs` | text | Left side in notation. Required | `y_{a}` |
| `cases` | list | At least one case. Each case has `value` and `when` | |
| `value` | text | The value of one case. Required | `\sum_r W_{r,a} x_r` |
| `when` | text | The condition of one case, in notation or words. Required | `extensive` |

## Transform

How an operation changes dimensions. Steps apply in this order.

| Field | Type | Meaning | Example |
| --- | --- | --- | --- |
| `select` | map | Dimension to a label or a list of labels. One label drops the dimension | `{ssp: SSP2}` |
| `rename` | map | Old name to new name | `{lat: y}` |
| `contract` | map | Source dimension to target dimension | `{town: region}` |
| `reduce` | list or text | Dimensions removed | `[time]` |
| `keepdims` | `true` or list | Reduced dimensions that stay with length one | `[time]` |
| `introduce` | list or map | New dimensions, with an optional size | `{quantile: 3}` |
| `quantiles` | number or list | Levels. A list introduces `quantile` | `[0.05, 0.5, 0.95]` |
| `unknown` | `true` or `false` | The output dimensions cannot be derived. The declared output wins | `false` |
| `broadcast` | list or text | Dimensions an operand lacks and the step lays over it without data | `[region, gcm]` |
| `select_by` | map | Dimension to the id of the array whose values decide the labels kept | `{member: gmst}` |
| `overlap` | `true` or `false` | With `contract`: one cell may fall into two targets. Absent means a partition | `true` |
| `note` | text | A remark on the change | `pooled over models` |

### Broadcast, select_by and overlap

`broadcast` names dimensions that the main input holds and at least one operand lacks, as one cap per year laid over every region. The output keeps the dimensions of the main input. The main input is the input with most dimensions that is not on a port `operand`, `factor`, `bound` or `weights`.

`select_by` keeps labels that data decide, as warming membership from a temperature table. A plan states no length for it.

`overlap` says that windows overlap, so one cell may count in two targets. Without it a contraction is a partition.

## Code reference

Points to the code of a node. It is shown and never run.

| Field | Type | Meaning | Example |
| --- | --- | --- | --- |
| `path` | text | File path in the repository | `month.py` |
| `language` | text | Language | `python` |
| `call` | text | Function or command | `run_month()` |
| `lines` | text | Line range | `40-80` |

## Edge

A connection between two nodes. A node can name its sources with `inputs` instead.

| Field | Type | Meaning | Example |
| --- | --- | --- | --- |
| `source` | text | Id of the first node | `mean` |
| `target` | text | Id of the second node | `summary` |
| `kind` | `data`, `control` or `reference` | `data` carries an array. `control` orders steps. `reference` points to related material | `control` |
| `port` | text | Role of the input at the target | `weights` |
| `label` | text | Text on the edge | `afterok` |
| `dependency` | `after`, `afterok`, `afterany`, `afternotok` or `aftercorr` | Scheduler condition. Not on `reference` edges. Both ends must be operations or external nodes | `afterok` |

## Group

A set of nodes with a meaning. Group ids and node ids share one space.

| Field | Type | Meaning | Example |
| --- | --- | --- | --- |
| `id` | text | Unique id | `prepare` |
| `kind` | `stage`, `each_of` or `one_of` | `stage` is a phase. `each_of` members all run. `one_of` members are alternatives | `stage` |
| `label` | text | Printed title | `Prepare` |
| `sublabel` | text | Second line | `inputs` |
| `members` | list of text | Ids of the nodes. At least one | `[readings, mean]` |
| `default` | text | For `one_of`: the member that linear layouts follow | `mean` |
| `tag` | text | Short marker such as a panel letter | `A` |

## View hints

The `view` of a node. They are hints. A layout may ignore them.

| Field | Type | Meaning | Example |
| --- | --- | --- | --- |
| `shape` | text | `rect`, `card`, `pill`, `circle`, `diamond`, `hexagon`, `cylinder`, `stack`, `document`, `folder`, `chip` or `frame` | `hexagon` |
| `glyph` | text | A registered glyph. It beats the glyph of the type | `series` |
| `badges` | list of text | Field paths printed as markers. `[]` shows none | `[meta.network]` |
| `face` | list of text | Field paths printed on the node. `Label=path` sets the label. `[]` shows none | `["Network=meta.network"]` |
| `icon` | text | Icon reference, `id` or `pack:id`. It beats the icon of the type and of the concept | `geometric:raster` |

## Node type

A kind of node with its own look. It sits under `node_types:` of the document. See [write a node type](../write-a-node-type.md).

| Field | Type | Meaning | Example |
| --- | --- | --- | --- |
| `label` | text | Name of the type | `Station` |
| `description` | text | One sentence | `One synthetic station` |
| `shape` | text | Shape of nodes of this type | `hexagon` |
| `glyph` | text | A registered glyph | `series` |
| `face` | list of text | Field paths printed on the node | `["Network=meta.network"]` |
| `badges` | list of text | Field paths printed as markers | `[meta.network]` |
| `inspector` | list or map | Extra inspector sections. A map of title to field paths is allowed | `{Station: [meta.network]}` |
| `icon` | text | Icon reference of nodes of this type, `id` or `pack:id` | `station` |

An inspector section has two fields:

| Field | Type | Meaning | Example |
| --- | --- | --- | --- |
| `title` | text | Title of the section | `Station` |
| `fields` | list of text | Field paths. At least one | `[meta.network]` |

## exec

How an operation or an external node runs. okasa only describes it. It never runs anything.

| Field | Type | Meaning | Example |
| --- | --- | --- | --- |
| `engine` | `slurm`, `local` or `container` | Where it runs. Arrays and `singleton` need `slurm`. `container` needs a `container` entry | `slurm` |
| `job` | text | Job name | `mean` |
| `array` | object | Set when the step is a job array. See [array](#array) | `{range: 0-199}` |
| `resources` | object | Request per job or per task. See [resources](#resources) | `{mem: 8G}` |
| `container` | object | The image it runs in. See [container](#container) | `{image: stats.sif}` |
| `workdir` | `scratch`, `project`, `home` or `archive` | Storage tier of the working directory | `scratch` |
| `command` | text | The command line. It is shown, never run | `python run.py` |
| `retries` | whole number, 0 or more | How often a failed task is submitted again | `2` |
| `checkpoint` | `true` or `false` | The step writes restart files | `true` |
| `singleton` | `true` or `false` | Waits for earlier jobs with the same name (`--dependency=singleton`) | `true` |
| `note` | text | A remark | `one month per task` |

## array

A job array.

| Field | Type | Meaning | Example |
| --- | --- | --- | --- |
| `range` | text | Task ids in Slurm syntax | `0-199` |
| `throttle` | whole number | Most tasks at the same time (`%20`) | `20` |
| `over` | text | Dimension that the array runs over | `station` |

## resources

What one job asks of the scheduler. Names follow `sbatch`. An unset field means not stated.

| Field | Type | Meaning | Example |
| --- | --- | --- | --- |
| `nodes` | whole number | Number of nodes | `1` |
| `ntasks` | whole number | Number of tasks | `1` |
| `cpus_per_task` | whole number | CPUs per task | `4` |
| `mem` | text | Memory. Not with `mem_per_cpu` | `8G` |
| `mem_per_cpu` | text | Memory per CPU. Not with `mem` | `2G` |
| `gres` | text | Generic resources | `gpu:1` |
| `time` | text | Wall time limit | `01:00:00` |
| `partition` | text | Partition | `day` |
| `account` | text | Account | `lab` |
| `qos` | text | Quality of service | `normal` |

## container

The image that a step runs in.

| Field | Type | Meaning | Example |
| --- | --- | --- | --- |
| `runtime` | `apptainer`, `singularity`, `docker`, `podman` or `other` | Program that runs the image | `apptainer` |
| `image` | text | Image name or file. Required | `stats.sif` |
| `binds` | list of text | Host paths made visible inside, as `src[:dest[:opts]]` | `[/scratch/run:/work:rw]` |

## storage

Where a data node lives. The path is shown and never opened.

| Field | Type | Meaning | Example |
| --- | --- | --- | --- |
| `tier` | `scratch`, `project`, `home` or `archive` | The tier. Required | `scratch` |
| `path` | text | Location | `/scratch/run/readings.nc` |
| `system` | text | File system or service | `lustre` |
| `retention` | text | What happens over time | `purged after 30 days` |
| `external` | true or false | The path is outside the config folder. It shows as its last component, or under the name of a root that a site file declares. Set by `okasa plan` | `true` |

## Dimension

Facts about one dimension that hold for the whole flow. They sit under `dimensions:` of the document. In the short form, a number is a size and a word is a role.

| Field | Type | Meaning | Example |
| --- | --- | --- | --- |
| `size` | whole number | Length. Unset means unknown. Unknown is never zero | `200` |
| `role` | `spatial`, `target`, `time`, `ensemble`, `scenario`, `statistic`, `category`, `physical` or `other` | Meaning. It sets the colour | `category` |
| `label` | text | Human label | `station` |
| `symbol` | text | One-letter index for notation | `s` |
| `units` | text | Units | `years` |
| `dtype` | text | Element type of the coordinate labels | `int64` |
| `size_source` | text | Where a stated size comes from. Only with `size`. Figures print the size with `*` and a footer line | `README.md:110` |
| `ragged_over` | list of text | Dimensions the length depends on, as each crop covers its own targets. The dimension has no one size, so it takes no `size`. Every view prints `ragged by` and these names where a size would be | `[crop]` |

## Provenance

Where the content of a spec comes from.

| Field | Type | Meaning | Example |
| --- | --- | --- | --- |
| `repository` | text | Source repository | `example/repo` |
| `commit` | text | Commit | `abc1234` |
| `paths` | list of text | Files read | `[month.py]` |
| `url` | text | Link | `https://example.org` |
| `note` | text | A remark | `read from source` |

## Document

The top level of a flow file.

| Field | Type | Meaning | Example |
| --- | --- | --- | --- |
| `schema_version` | text | Spec version. See [schema_version](#schema_version) | `0.6` |
| `kind` | `flow` | Document kind | `flow` |
| `id` | text | Unique id. Required | `spec_demo` |
| `title` | text | Title. Required | `Spec demo` |
| `subtitle` | text | Second line | `synthetic` |
| `description` | text | A sentence about the flow | `A demo` |
| `provenance` | object | See [provenance](#provenance) | `{commit: abc1234}` |
| `schematic` | `true` or `false` | The figure is a sketch. Default `true` | `true` |
| `dimensions` | map | See [dimension](#dimension) | `{station: 12}` |
| `roles` | map | Dimension name to role. It overrides the default map | `{station: category}` |
| `node_types` | map | Name to [node type](#node-type) | `{station: {shape: hexagon}}` |
| `notation` | list of text | Lines of notation for the legend | `["s = station"]` |
| `notes` | list of text | Notes. Full detail only | `[a note]` |
| `caveats` | list of text | Statements printed at every detail level | `[not in the source]` |
| `meta` | map | Free key-value pairs | `{owner: lab}` |
| `nodes` | list | The nodes | |
| `edges` | list | The [edges](#edge) | |
| `groups` | list | The [groups](#group) | |
| `main_path` | list of text | Node ids of the main line. Each pair needs an edge | `[readings, mean]` |
| `symbols` | list | Symbols that are not index letters. See [symbol](#symbol) | `[{symbol: \eta, label: risk aversion}]` |
| `layout_hints` | object | Opening state of the interactive viewer. See [layout hints](#layout-hints) | `{arrange: force}` |

## Symbol

One entry of `symbols` of the document.

| Field | Type | Meaning | Example |
| --- | --- | --- | --- |
| `symbol` | text | The symbol in notation. Required | `\eta` |
| `label` | text | What it stands for. Required | `risk aversion` |
| `value` | text | Its value. Unset when the symbol has none | `2` |

## Layout hints

Positions and the arrangement saved from the interactive viewer. No figure and no check reads them.

| Field | Type | Meaning | Example |
| --- | --- | --- | --- |
| `arrange` | `layered`, `force`, `radial` or `manual` | Live arrangement | `force` |
| `direction` | `LR` or `TB` | Direction of the arrangement | `LR` |
| `force` | object | Parameters of the force arrangement. See [force](#force) | `{seed: 7}` |
| `positions` | map | Node id to `[x, y]` in canvas units. Unknown node ids are an error | `{readings: [420, 80]}` |

## force

Parameters of the force arrangement of the viewer.

| Field | Type | Meaning | Example |
| --- | --- | --- | --- |
| `seed` | whole number | Seed of the simulation. One seed gives one layout | `7` |
| `charge` | number | Repulsion between nodes | `-300` |
| `link` | number | Length of a link | `120` |
| `collide` | number | Strength of the collision force | `1.0` |
| `frozen` | `true` or `false` | The simulation is stopped | `false` |

## Run record

What the scheduler reported for one job or one array task. Field meanings follow `sacct`. See [Slurm records](../slurm-records.md).

| Field | Type | Meaning | Example |
| --- | --- | --- | --- |
| `node` | text | Id of the operation | `mean` |
| `job_id` | text | Job id as printed. Unique | `4012345_17` |
| `task` | whole number | Array task id | `17` |
| `state` | text | `COMPLETED`, `FAILED`, `TIMEOUT`, `OUT_OF_MEMORY` and the other `sacct` states. Default `UNKNOWN` | `COMPLETED` |
| `submit` | time | Submit time | `2026-01-05T10:00:00+00:00` |
| `start` | time | Start time | `2026-01-05T10:02:00+00:00` |
| `end` | time | End time. Not before `start` | `2026-01-05T10:40:00+00:00` |
| `elapsed` | seconds | Run time. Derived from `start` and `end` when unset | `2280` |
| `max_rss` | bytes | Largest resident memory | `5368709120` |
| `scope` | `step` or `job` | What `max_rss` was measured on | `step` |
| `cpus` | whole number | CPUs | `4` |
| `host` | text | Host name | `node012` |
| `exit_code` | text | Exit code as `sacct` prints it | `0:0` |

## Run set

A separate document with the run records of one flow.

| Field | Type | Meaning | Example |
| --- | --- | --- | --- |
| `schema_version` | text | Run set version. `0.1` | `0.1` |
| `kind` | `runs` | Document kind | `runs` |
| `id` | text | Unique id. Required | `demo_runs` |
| `title` | text | Title | `Demo runs` |
| `flow` | text | Id of the flow. Unset skips the check | `spec_demo` |
| `synthetic` | `true` or `false` | The records are made up. Required. Figures print it | `true` |
| `source` | text | Where the records come from | `sacct` |
| `records` | list | The [run records](#run-record) | |

## Variant set

A separate document that draws two or more versions of one flow side by side, such as two orders of the same steps. The tutorial file `orders.variants.yaml` is one. It has the fields of a [document](#document) except `nodes`, `edges`, `groups`, `main_path` and `layout_hints`, which each variant holds.

| Field | Type | Meaning | Example |
| --- | --- | --- | --- |
| `kind` | `variants` | Document kind | `variants` |
| `stages` | list | The rows that every variant shares. Each has an `id`, required, and a `label`. Required | `[{id: input, label: hot days}]` |
| `baseline` | text | Id of the variant the others are compared with | `total_first` |
| `variants` | list | The variants. Required | |

Each variant:

| Field | Type | Meaning | Example |
| --- | --- | --- | --- |
| `id` | text | Unique id. Required | `total_first` |
| `label` | text | Name in the figure | `Total first` |
| `note` | text | One line under the name | `sum over years, then percentiles` |
| `nodes`, `edges`, `groups` | list | As in a flow. A data node names its row with `stage` | |

## meta.plan

What you state by hand about the plan of a spec. It sits under `meta:` at the top of the document. okasa measures none of it. It prints what you write.

```yaml
meta:
  plan:
    complete: false
    gaps:
      - step: clean
        kind: unknown-op
        text: The cleaning script is not described.
    coverage:
      - step: region_mean
        dim: station
        noun: stations
        total: 12
        left_out:
          - {count: 2, reason: no region in the lookup table}
```

| Field | Type | Meaning | Example |
| --- | --- | --- | --- |
| `complete` | `true` or `false` | The spec states every step the run takes. Absent and no gaps: not stated, shown as `complete: null` in the plan | `true` |
| `gaps` | list | What is missing. A spec that lists gaps and no `complete` is incomplete. Each gap needs a `kind` and a `text` | |
| `coverage` | list | How many entries a step leaves out. See below | |

A gap has these fields. A `step` that is not a step of the plan is an error.

| Field | Type | Meaning | Example |
| --- | --- | --- | --- |
| `kind` | text | `unknown-op`, `unknown-key`, `not-modelled` or `upstream` | `unknown-op` |
| `text` | text | One sentence that says what is missing | `The cleaning script is not described.` |
| `step` | text | Id of the step it touches | `clean` |

A coverage entry says how many entries of one dimension enter a step and how many it leaves out. Counts are whole numbers of 0 or more and their sum is at most `total`. Coverage does not change completeness.

| Field | Type | Meaning | Example |
| --- | --- | --- | --- |
| `step` | text | A step of the plan. Required | `region_mean` |
| `dim` | text | A dimension that the input of the step holds. Required | `station` |
| `noun` | text | Name of the entries. Default `<dim> entries` | `stations` |
| `total` | whole number | Entries of `dim` that enter the step | `12` |
| `left_out` | list | Groups of entries left out, each with a `count` and a `reason`. `[]` means none. Absent means not recorded | `[{count: 2, reason: no lookup}]` |

Every view prints gaps and coverage. See [text view and stamps](../text-view-and-stamps.md#completeness-and-gaps).

## Inspect mode

Inspect mode reads the metadata of data files and checks it against the spec. It never computes and never loads array values. Bind a file to a node with `flow.bind`. This example reads `result.zarr` of chapter 5 of the tutorial and runs from `docs/tutorial/`.

```python
import okasa as dt

flow = dt.load("months.yaml")
flow.bind("result", "result.zarr")
flow.check("result is the last step", True, node="result")
print(flow.report())
```

```text
Monthly mean temperature, one Slurm task per month
mode: inspect
bound files:
  result     ZARR     result.zarr  (city 3, month 12)
checks (2):
  ok    dimensions match the file  [result]
  ok    result is the last step  [result]
```

- `flow.bind(node, data)` takes a path or a `dt.open` reference. `rename=` maps a dimension of the file to the name in the spec. `flow.unbind(node)` removes one binding.
- Binding sets the mode to `inspect`. `mode="concept"` draws the same flow without data.
- okasa checks the dimensions, the sizes, the format and the normalization of a weight matrix. A difference is a `warn`. A weight matrix that does not sum to one is a `fail`.
- `flow.check(text, status, node=...)` adds your own check. The status is `True`, `False`, `None` or `"warn"`. You compute it. okasa draws it.
- `okasa inspect FILE` prints the metadata of one file. See the [CLI](cli.md#inspect).
