# Plan format

A plan is the list of steps of one run, as plain data. okasa writes it as `plan.json` with `okasa plan --view plan` and `okasa show --json`, and a stamp writes it into an output file. This page lists its fields.

The JSON schema is `docs/schemas/plan.schema.json`. Print it with `okasa schema --kind plan`. The format is `okasa.plan`, version 1. Its schema has the `$id` `urn:x-okasa:plan:1` and is frozen for okasa 1.x. A field that is empty or unused is left out, and a missing field means its default. A plan of another format or version is refused. See [text view and stamps](../text-view-and-stamps.md) for how a plan is made and read.

Every path in a plan is relative, or begins with a root that a site file declares. A path inside the config folder is written relative to it. Any other absolute path keeps its last component. No field holds a private absolute path.

## Top level

| Field | Type | Meaning |
| --- | --- | --- |
| `format` | `"okasa.plan"` | marks a plan |
| `format_version` | `1` | the version of the format. A field added after 1.0 opens version 2, written only when a plan uses it |
| `tool` | object | `name`, `version` (a commit or tag, or `spec <version>` for a spec), `follows` (`repo@sha`), `adapter` |
| `config` | object | `path`, `sha256`, `format` (`toml` or `yaml`) of the config file |
| `call` | object or null | the same for a side file of call arguments |
| `okasa_version` | string | the okasa that made the plan |
| `run_time` | string | when the plan was made, ISO 8601 in UTC |
| `mode` | `concept` or `inspect` | concept reads no data. Inspect reads sizes from the config and from files |
| `groups` | list | `number` and `title` of each group of steps, `1 INGEST` first. A node's own `group` wins over the stage groups of the spec |
| `dims` | list | the dimensions, below |
| `arrays` | list | `name`, `symbol`, `meaning`, `dtype` of each array the steps use |
| `steps` | list | the steps, below |
| `spec` | object or null | the flow spec the plan came from. `okasa render` draws it |
| `annotations` | object | notes on the run and on steps, below. Left out when empty |
| `complete` | true, false or null | true when the plan states every step the run takes. null or left out when the plan does not say. |
| `gaps` | list | what the plan misses, below. A plan with gaps is not complete |
| `source` | `config`, `planned` or `as-run` | where the plan comes from: a config, a dry run or a manifest. Left out for `config` |
| `document` | object or null | the document a plan was read from, below. Experimental, for run documents only |
| `coverage` | object or null | what reaches the targets, from a manifest, below. Experimental, for run documents only. null in a planned plan, and in an as-run plan whose manifest does not record it |
| `order_constraints` | list | pairs of steps whose order must stay, as the document states them, below. Left out when empty |
| `stated_coverage` | list | coverage a spec states in `meta.plan.coverage`, with `dim`, `noun` and `source: spec`. okasa did not measure it. Left out when empty |

## Dimension

| Field | Meaning |
| --- | --- |
| `name` | name of the dimension in the plan |
| `symbol` | index letter, as plain text |
| `meaning` | what it is |
| `role` | spatial, target, time, ensemble, scenario, statistic, category, physical or other |
| `ragged_over` | the dimensions its length depends on. Then `size` is null. |
| `size` | length, or null when unknown in this mode |
| `values` | the labels the config names, when it does |
| `key` | the config key that sets it |

## Step

| Field | Meaning |
| --- | --- |
| `id` | node id in the plan |
| `number` | group and position, for example `2.2` |
| `group` | number of its group |
| `op` | verb: `load`, `subtract`, `contract`, `resample`, `reduce`, `select`, `fit` and others. `?` when the spec says `transform: {unknown: true}`: okasa does not guess a verb that the spec leaves open. This is not an error |
| `title` | label of the step |
| `formula` | compact formula, for example `Y = Σr X W` |
| `formula_tex` | full formula lines in the notation of the spec |
| `inputs` | names of the arrays it reads |
| `outputs` | the arrays it makes, below |
| `transform` | what it does to each dimension, below |
| `linear` | true when it commutes with sums without condition, false when not, null otherwise. Follows `commutes` |
| `commutes` | `yes`, `no`, `when` or `unknown`. |
| `conditions` | ids of the conditions under which a `when` step commutes. Each has one sentence in the vocabulary |
| `operands` | inputs that are fixed operands, a factor or a bound. A swap with a reduction would not reduce them |
| `couples` | dimensions an opaque step couples |
| `produced_by` | for a load: the steps that made the input before the tool, below |
| `order_statistic` | true for a quantile, a median or a rank, null when unknown |
| `group_title` | title of its function group |
| `level` | processing level of what it makes: `D1`, `D2` or `D3`, or null |
| `config_keys` | the config keys that set it, the main one first. A call argument reads `call: <name>` |
| `note` | the order of the run, for example `keeps its order after 3.2: <the document's reason>`, or `not read: not found`. It never says which order is right |

An operation that feeds another one with no array node between makes an array named by the operation's id.

A step of a plan read from a document adds these fields. Each is left out when empty. In such a plan `commutes` is `unknown`, and `linear` and `order_statistic` are null. Whether two steps may change places comes only from `order_constraints`. The step id is the id the document gives the step. A load of an input has the id `in.<input id>` and no `n`.

| Field | Meaning |
| --- | --- |
| `n` | position of the step in the document |
| `pass`, `unit` | `aggregate` or `reduce`, and `leaf`, `block` or `run` |
| `dims_in` | the key columns the document says the step reads |
| `rows_in`, `rows_out` | rows read and made, summed over the units, when the manifest records them |
| `params` | the resolved values that change numbers, as the document states them |
| `stated_linear` | the document's `linear`, as written: linear on a fixed set of valued cells |
| `stated_transforms` | the document's `transforms`, as written: true when the step changes values |
| `meaning` | the registry's sentence for the op |

## Order constraint

An item of `order_constraints`. The document states that one step must run before another, and why. The steps between the two do not matter. A pair of steps with no item is not stated. okasa marks it incomplete and never draws it as commuting.

| Field | Meaning |
| --- | --- |
| `before` | id of the step that runs first |
| `after` | id of the step that runs later |
| `reason` | the document's sentence on the property that forces the order |

## Document

**Experimental. For run documents only.** Only an adapter that reads a run document, a manifest or a dry run, fills these fields. Reading run documents is an [experimental surface](stability.md#experimental-surfaces). A plan made from a spec or a config has no `document`.

The record of the document a plan was read from. The root of the document is never stored.

| Field | Meaning |
| --- | --- |
| `kind` | `manifest` or `dry-run`. null when the document was not read |
| `schema_version` | the document's version: `draft`, or an integer the tool publishes. null when it has none or it is neither |
| `sha256`, `path` | hash of the document's bytes, and its path under the private-path rules |
| `library` | `name`, `version` and `commit` of the tool that wrote it |
| `created`, `stage` | when the document was written, and the stage of the job |
| `ops_list_version`, `registry_list_version` | the op list the tool used, and the one okasa's copy holds |
| `contract` | `draft`, or the tool's commit of okasa's copy of the contract |
| `include_mean` | whether the statistics hold the mean row |
| `leaf_format` | `written` and `read`. null when the run writes and reads no leaf file |
| `leaves` | `declared`, `excluded`, `read`, `refused`, `written`. A count a dry run cannot hold is null |
| `passes` | `name`, `n_workers`, `started`, `ended`, `peak_worker_bytes`, `blocks`, per pass of the job |
| `refusals` | each refusal that fired: `check`, `step`, `unit`, `count`, `reason`. null in a dry run. An empty list says that none fired |
| `year_coverage` | `recorded` and the tool's `statement` |

## Coverage

**Experimental. For run documents only.** Only an adapter that reads a manifest fills the top-level `coverage`. Reading run documents is an [experimental surface](stability.md#experimental-surfaces). The last three rows also describe the entries of `stated_coverage`, which a spec states.

What reaches the targets, from a manifest. A field the manifest does not record is null and prints `not recorded`.

| Field | Meaning |
| --- | --- |
| `step` | id of the step the missing mass leaves from, or of the load of an input an earlier job wrote |
| `basis` | the column the shares are taken against |
| `targets` | targets of the weights artifact |
| `left_out` | `reason` and `count` of the targets left out |
| `partial` | `count` of the targets that rest on part of their basis, and the `smallest` share |
| `basis_behind` | the share of the weight basis behind the statistics. A lower bound |
| `weighted` | false when the run applies no weights. Then every other field is null |
| `dim`, `noun` | in an entry a spec states: the dimension that is counted, and what one entry is called |
| `source` | `spec` when a spec states the entry. okasa did not measure it |


## Output

| Field | Meaning |
| --- | --- |
| `name` | node id of the array |
| `symbol` | its symbol |
| `dims` | list of `name`, `size` (null when unknown) and `ragged_over` |
| `dims_unknown` | true when the config lists no dimensions for the array and states none. The text view prints `?` for its shape |
| `dtype` | element type, when known |
| `bytes` | the product of the sizes, or the rows of a table, times the item size |
| `rows` | rows of a table file |
| `file` | relative path of the file it is read from or written to |
| `sha256` | hash of that file, when it was read |
| `document_sha256` | for the load of an input that an earlier job wrote: the hash of that job's document. A reduce plan keeps it to find the aggregate plan. Written only when set |

## Transform

| Field | Meaning |
| --- | --- |
| `dim` | the dimension |
| `kind` | `contract-into`, `reduce`, `introduce`, `select` or `broadcast` |
| `into` | for `contract-into`: the dimension it goes into. When a contraction goes into a key of several columns, it names the first, and each other column of the key is an `introduce` whose `into` names that first column |
| `size` | for `introduce` and `select`: the new length, in inspect mode |
| `by` | for `select`: `labels` when the config names them, `data` when values decide |
| `decided_by` | for a select by data: the array whose values decide |
| `overlap` | for `contract-into`: true when one cell may fall into two targets. Absent means a partition |

## Gap

| Field | Meaning |
| --- | --- |
| `kind` | `unknown-op`, `unknown-key`, `not-modelled`, `upstream`, `newer-list`, `unknown-version` (a document of a version okasa does not read), `invalid-document` (a known version that fails its schema) and `conflict` (okasa's notation and the document disagree on `linear` or on the kind) |
| `text` | one sentence that says what is missing |
| `step` | id of the step it touches, when there is one |
| `key` | the config key it comes from, when there is one |
| `cite` | where the tool does it, as `repo@commit:file:line` |

## Producer

An item of `produced_by`.

| Field | Meaning |
| --- | --- |
| `title` | what the step did, in a few words |
| `source` | `declared` or `unknown` |
| `by` | the tool or script that ran it |
| `note` | one sentence, for example the bounds of a clip |

## Annotations

`annotations` holds two maps, `run` and `steps`. Steps are keyed by step id. The command line also takes a step number such as `2.2`.

```json
"annotations": {
  "run":   {"user.note": "first full run", "git.commit": "c700662"},
  "steps": {"leaves": {"slurm.job_id": "4812302", "slurm.elapsed_s": 2468}}
}
```

- A key is `namespace.name`. The namespaces are `slurm`, `user` and `git`. A name holds lowercase letters, digits, `_`, `-` and `.`.
- A value is any JSON value. NaN and infinity are refused. A string that starts with `/`, `~` or a drive letter such as `C:\` is refused.
- The annotations of one plan take at most 64 KiB as compact JSON. A write past the limit fails and changes nothing.
- A plan with no annotations has no `annotations` field.
- A `slurm.*` key must be on the allowlist of the [Slurm records](../slurm-records.md), or named in `slurm.included` of the same map.
- `okasa annotate` and `PlanDocument.annotate` change the annotations. They are the one mutable part of a plan.
