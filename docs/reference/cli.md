# CLI

This page shows each `okasa` command with one example.

Run `okasa <command> --help` for every option. `render`, `plan`, `show`, `methods`, `diff`, `needs`, `who-needs`, `orphans`, `annotate` and `multiples` also take `--sites FILE`. See [private paths and site files](../text-view-and-stamps.md#private-paths-and-site-files). The commands are `render`, `export`, `inspect`, `gallery`, `schema`, `layouts`, `glyphs`, `icons`, `plan`, `show`, `methods`, `diff`, `needs`, `who-needs`, `orphans`, `annotate`, `multiples` and `adapters`.

Run the examples from the folder `docs/tutorial/` of the repository. They use its files. Some use `result.zarr`, which chapter 5 of the tutorial writes.

## render

Draw a spec as SVG or in another format.

```bash
okasa render monthly.yaml --layout lanes --detail minimal -o monthly.svg
```

```text
wrote monthly.svg (12,805 bytes)
```

| Option | Use |
| --- | --- |
| `--layout`, `-l` | Layout name |
| `--detail` | `full` or `minimal` |
| `--mode` | `concept` or `inspect` |
| `--theme` | A theme name or a theme file. See [themes](../themes.md). Default `paper` |
| `--icons PACK` | An icon pack id or a pack folder. See [icon packs](../icons.md) |
| `--width` | Target width in pixels |
| `--variant` | Draw one variant of a variant set as a flow |
| `--bind NODE=PATH` | Bind a node to a file |
| `--runs FILE` | Add the run records of a flow. They show in the Runs section of the viewer and in `timeline` |
| `--collapse GROUPS` | Fold function groups into one node each, for example `2.0,3.0`. Every layout draws the folded flow |
| `--preset NAME` | Draw at a journal size. See [`--preset`](#-preset) |
| `--width-mm MM` | With `--preset`: the width in mm. Required for presets whose size is not verified |
| `--watch` | Redraw when the spec changes. See [`--watch`](#-watch) |
| `--option KEY=VALUE`, `-O` | Layout option |
| `--format`, `-f` | `svg`, `html`, `html-basic`, `png`, `pdf`, `excalidraw`, `mermaid` or `dot`. The default comes from the suffix of the output file, else `svg` |
| `--html` | Write the interactive viewer as one HTML file. Same as `--format html` |
| `--html-basic` | Write the basic HTML viewer: a static SVG with pan, zoom and details |
| `--scale` | PNG only: image pixels per figure pixel. Default 2 |
| `--caption TEXT` | PNG only: text under the figure. Default the title. `""` draws none |
| `--link URL` | PNG only: adds the line `Interactive view: URL` |
| `--style` | Excalidraw only: `clean` or `hand` |
| `--output`, `-o` | Output file. The default is standard output |

`render` also reads a worked example (`kind: worked-example`) and an output or a plan that holds run records. See [worked examples](../worked-examples.md) and [Slurm records](../slurm-records.md).

### --format

```bash
okasa render monthly.yaml --format pdf -o monthly.pdf
```

```text
wrote monthly.pdf (33,555 bytes)
```

PNG and PDF need the `export` extra. Install it with `pip install "okasa[export]"`. See [export formats](../export.md).

### --preset

Draw the figure at the size of a journal, with its type sizes and line weights. The names are `nature-1col`, `nature-1.5col`, `nature-2col`, `science-1col`, `science-2col`, `agu`, `ams-1col`, `ams-wide`, `ams-2col` and `slide-16x9`. The output is SVG, PDF or PNG, with a `.legend.txt` file beside it.

```bash
okasa render stations.yaml -l sankey --preset nature-2col -o fig.pdf
```

```text
wrote fig.legend.txt (565 bytes)
wrote fig.pdf (23,562 bytes)
```

`--width-mm MM` sets the width. The Science and AGU presets need it, because their sizes are not verified. okasa refuses a figure that does not fit and exits with code 2. See [journal figures](../journal-figures.md).

### --watch

Use `--watch` to redraw while you edit. `render`, `plan` and `show` take it. The command runs once, then again each time its spec, config, call file or bound file changes. Ctrl-C stops it.

```bash
okasa show monthly.yaml --brief --watch
```

A status line goes to standard error, so a text view on standard output stays clean:

```text
watching monthly.yaml · redrawn 11:25:38 · Ctrl-C stops
```

- With `-o FILE` the line says `wrote FILE`.
- An error keeps the last good view and shows `error` and the message in the line.
- On a terminal, the screen is cleared before a text view is redrawn.
- With `render --html`, the command also writes a sidecar `<page>.watch.js`. The open page loads it and reloads itself. See [viewer](../viewer.md#reload-on-change).
- It checks file times, so it needs no server and no network.

## inspect

Show the metadata of a data file, such as its variables and dimensions, without loading the values. Add `--json`, `--svg FILE` or `--html FILE` for other forms.

```bash
okasa inspect data/towns.csv
```

```text
CSV  towns.csv
  read:   rows scanned
  vars:   town, region, population_k, july_mean_c
```

## layouts

List the registered layouts. Add `--options` for their options, `--matrix` for how well each layout draws each theme, or `--json` for JSON.

```bash
okasa layouts
```

```text
lanes           flow      Dimension lanes: one line per dimension. Shows what is kept, reduced or introduced.
graph           flow      Node-link graph with glyphs, groups, status marks and checks. Best for branches.
tables          flow      Stage bands of tables and pills: the schema style, one quiet edge per node pair.
...
```

Only the first lines are shown here. The list depends on the layouts you have installed. See [layouts](../layouts.md) and, for `--matrix`, [themes](../themes.md#layouts-and-themes).

## glyphs

List the registered glyphs. A glyph is a small drawing of an object, such as a grid or a table. Add `--excalidrawlib FILE` to write them as an Excalidraw library. `--theme` and `--style` set the look of the library. `--icons PACK` adds the icons of a pack to the library.

```bash
okasa glyphs
```

```text
amr           Adaptive mesh refinement: a coarse grid with two nested finer patches.
box           Plain rounded box for objects without a specific glyph.
checkpoint    Checkpoint: a flag on a pole along a run. The run can resume there.
...
```

```bash
okasa glyphs --excalidrawlib okasa.excalidrawlib
```

```text
wrote okasa.excalidrawlib (506,181 bytes)
```

## schema

Print a JSON Schema. Editors and other tools use it to check a file. `--kind` chooses the schema:

| Kind | Schema of |
| --- | --- |
| `all` (default) | A spec: a flow or a variant set |
| `flow`, `variants` | A flow spec, or a variant set spec |
| `view` | The payload of the interactive viewer. Internal |
| `state` | The view state |
| `theme` | A theme file |
| `pack` | The `pack.yaml` of an icon pack |
| `plan` | A plan.json |
| `needs` | The answer of `okasa needs` |
| `worked-example` | A worked example. Experimental |
| `cil-manifest`, `cil-dryrun` | The documents that an [adapter](../adapters.md) reads. Experimental drafts |

```bash
okasa schema --kind flow -o spec.schema.json
```

```text
wrote spec.schema.json (66,096 bytes)
```

## gallery

Build the gallery of these docs from a clone of the repository. It is a tool for maintainers and is not frozen. See [stability](stability.md).

## export

Write a publish folder: the interactive page and the figure, ready for GitHub Pages or any static host. It takes `--layout`, `--detail`, `--mode`, `--theme`, `--icons`, `--width`, `--variant`, `--bind`, `--runs`, `--option` and `--scale` as in `render`, plus `--caption` and `--link`.

```bash
okasa export monthly.yaml --publish site/ --link https://example.org/monthly/
```

```text
wrote site/index.html (2,431,724 bytes)
wrote site/figure.svg (13,311 bytes)
wrote site/figure.png (71,614 bytes)
wrote site/view.json (215,639 bytes)
wrote site/THIRD_PARTY_LICENSES.txt (39,975 bytes)
wrote site/.nojekyll (0 bytes)
```

| Option | Use |
| --- | --- |
| `--publish DIR` | The folder to write. Required. Files with these names are replaced |
| `--layout`, `--detail`, `--mode`, `--theme`, `--icons`, `--width`, `--variant`, `--bind`, `--runs`, `--option` | As in `render` |
| `--scale`, `--caption`, `--link` | For `figure.png` |

See [export formats](../export.md#publish-folder).

## icons

List icon packs, check a pack folder and draw a contact sheet. A contact sheet shows every icon of a pack at several sizes.

```bash
okasa icons sheet --pack open -o open.svg
```

```text
wrote open.svg (175,238 bytes)
```

| Action | Options |
| --- | --- |
| `list` | `--pack ID` for the icons of one pack. `--json` |
| `check DIR` | `--strict` adds the design rules and the vocabulary coverage. `--verbose` with `--strict`: one line per icon. Exit code 1 on an error |
| `sheet` | `--pack ID` (required), `--theme`, `--columns`, `-o FILE` |

`okasa icons list` prints the packs. See [icon packs](../icons.md) and [use your own icons](../own-icons.md).

## plan

Draw the plan of a run from the config file of a research tool, with checks. An adapter reads the config. It knows the format of one tool. See [adapters](../adapters.md) for the list.

| Option | Use |
| --- | --- |
| `--adapter NAME` | Required. See `okasa adapters` |
| `--call FILE` | Call arguments that select the run, for adapters that need them. Default `<name>.call.yaml` beside the config |
| `--inspect` | Read small reachable files and test that paths exist |
| `--view` | `canvas` (default), `svg`, `png`, `pdf`, `spec`, `checks`, `plan` (plan.json), `prov` (W3C PROV records, one per output file, into the folder `-o`) or `rocrate` (`ro-crate-metadata.json` into the folder `-o`) |
| `--bind NODE=PATH` | With `--view plan`, `prov` or `rocrate`: read this file for a node |
| `--json` | With `--view checks`: JSON |
| `--layout`, `--detail`, `--theme`, `--icons`, `--width`, `--collapse`, `--option`, `--scale`, `--caption`, `--link` | As in `render`. Figures read the plan of the run: step numbers, groups, levels and, with `--inspect`, sizes in bytes |
| `--preset NAME`, `--width-mm MM` | Journal size, as in `render`. See [journal figures](../journal-figures.md) |
| `--watch` | Redraw when the config or a bound file changes. See [`--watch`](#-watch) |
| `--publish DIR` | Write a publish folder instead of one view |
| `--output`, `-o` | Output file. The default is standard output |

The exit code is 0, 1 when a check fails, or 2 on an error.

### Check statuses

| Status | Mark | Meaning |
| --- | --- | --- |
| `ok` | `ok` | The config meets the rule |
| `warn` | `WARN` | The config runs, and the plan names a risk |
| `fail` | `FAIL` | The tool would raise, or the config breaks a stated rule |
| `unknown` | `?` | The plan cannot decide. It needs a file, another config or a fact the source does not state |

- `unknown` is not `ok`. The detail of the check says what is missing.
- A check that needs a file says `not read. Pass --inspect`.
- Without `--inspect` the adapter reads only the config and the call file. Equal input then gives equal bytes on every machine.
- okasa writes the figure in every case except exit code 2.
- `--publish DIR` writes a [publish folder](../export.md#publish-folder) of the plan.

### Adapter rules

| May | May not |
| --- | --- |
| Read the config file and its call file | Import the tool it describes |
| Test that a path exists, with `--inspect` | Run a command or the tool |
| Read file metadata, with `--inspect` | Open a network connection |
| | Read array values |

A real config stays on your machine. Real configs are never committed to the okasa repository.

## show

Print a plan as text. The target is a spec, a config file, or an output that holds a plan.

```bash
okasa show monthly.yaml --brief
```

```text
monthly spec 0.6 · monthly.yaml (adf7ded8) · concept

1.0 INGEST
  1.1  load      T ← ?               3 c × 365 d                      ?

2.0 COMPUTE
  2.1  contract  M = mean[d ∈ m](T)  3 c × 365 d → 3 c × 12 m  d → m  ?

Concept: no data file was read. Sizes come from the spec and are ? where it states none. Bytes are ? unless a data node declares a dtype. ● marks a dimension a step holds.
```

| Option | Use |
| --- | --- |
| `--adapter NAME` | The adapter of a config file. Default: read from the sections of the config. Not needed for a stamped output or a plan.json |
| `--inspect` | Read real sizes, lazily, from the config and from the files it names |
| `--call FILE`, `--bind NODE=PATH` | As in `plan` |
| `--brief`, `--math` | Steps only, or the full formula under each step |
| `--json` | The plan as JSON |
| `--width COLUMNS` | Wrap the shape column so step lines fit this width. The default is the terminal width on a terminal, else one line per step |
| `--wide` | One line per step, never wrapped |
| `--watch` | Print again when the target changes. See [`--watch`](#-watch) |
| `--output`, `-o` | Output file. The default is standard output |

`okasa render <output>` draws the flow of the plan an output holds. See [text view and stamps](../text-view-and-stamps.md).

## methods

Print one paragraph for the methods section of a paper. okasa builds it from a plan. The target is a spec, a config file, an output that holds a plan, or a plan.json.

```bash
okasa methods stations.yaml
```

```text
This paragraph describes a run of stations (spec 0.6) as the spec file stations.yaml states it. okasa 1.0.0 wrote it in concept mode from that file alone, without reading the input files, so the text states no sizes. The run reads the mean July temperature per station with the dimensions station, and the region of each station with the dimensions station and region. It first averages the stations of each region (Y = mean[s ∈ r](X, M)). The spec states that 2 of the 12 stations are left out at the region mean, for the reason “no region in the lookup table”. okasa did not measure this. The spec file is identified by the first 12 characters of its SHA-256 hash, 940d839ce661.
```

| Option | Use |
| --- | --- |
| `--adapter NAME` | The adapter of a config file. Default: read from the sections of the config. Not needed for a stamped output or a plan.json |
| `--inspect` | Read real sizes from the config and from the files it names |
| `--call FILE`, `--bind NODE=PATH` | As in `plan` |
| `--verbose` | Add the config keys with their values and the full SHA-256 hashes |
| `--output`, `-o` | Output file. The default is standard output |

See [the methods paragraph](../text-view-and-stamps.md#methods-paragraph).

## diff

Compare two runs. A and B are stamped outputs, `plan.json` files, or config files read with `--adapter`. A stamped output carries the plan of the run that made it. This example compares an output with itself, so nothing differs.

```bash
okasa diff result.zarr result.zarr
```

```text
a: result.zarr · concept · 3 steps
b: result.zarr · concept · 3 steps

No difference in config, inputs, shapes, sizes or steps.
```

`diff` prints one table each for changes in config, input hashes, shapes, sizes and steps. The exit code is 0 when nothing differs, 1 when something differs, and 2 on an error.

| Option | Use |
| --- | --- |
| `--adapter NAME` | The adapter of config files |
| `--call-a FILE`, `--call-b FILE` | Call arguments of each run, for adapters that need them |
| `--inspect` | Read sizes and hashes from the files the configs name |
| `--json` | The diff as JSON |
| `--figure` | Draw the flow of B. Changed steps keep full weight and print `Δ config, shape`. The rest is dimmed. Write `.svg`, `.png`, or `.html` for the interactive viewer, with `-o` |
| `--layout`, `-l` | Layout of the figure. Default `mission`, which reads the plan |
| `--detail`, `--theme`, `--width`, `--scale`, `--option` | As in `render`. `-O track` is refused for a diff figure |
| `--output`, `-o` | Output file. The default is standard output |

`diff` also compares a dry run with a manifest: planned against as-run. See [text view and stamps](../text-view-and-stamps.md).

## needs, who-needs and orphans

These commands read plans and list files. okasa deletes nothing. See [files a run needs](../needs.md).

| Command | Lists |
| --- | --- |
| `needs` | The files a run needs, with hashes and status |
| `who-needs` | The plans that reference a file |
| `orphans` | The files under a folder that no plan references |

```bash
okasa who-needs data/months/2025-01.csv --plans result.zarr
```

```text
INCOMPLETE LIST
  result.zarr: the plan does not say whether it is complete.
who-needs · 2025-01.csv · 1 plan read under result.zarr · 0 skipped

  plan         role    steps      match
  result.zarr  source  reads 2.1  inside a named folder

1 plan references it. 1 plan is incomplete (unstated). Exit 1.
```

The exit code is 1 here because the plan does not say whether it is complete. `needs result.zarr` and `orphans scratch --plans result.zarr` print their own lists. See chapter 6 of the [tutorial](../tutorial/6-source-of-a-file.md).

| Option | Use |
| --- | --- |
| `--plans PATH` | A plan or a folder of plans, searched in every subfolder. Repeatable. Required by `who-needs` and `orphans` |
| `--root DIR` | The folder that relative paths start from. It replaces the root of a document. Repeatable |
| `--hash-limit SIZE`, `--no-hash` | Hash files up to `1GiB` by default. `SIZE` takes `500MB`, `0` or `none` |
| `--adapter`, `--call`, `--inspect` | `needs` only: the target is a config file, as in `show` |
| `--depth N` | `needs` only: follow each source to the plan that made it, `N` levels. Default 1. 0 turns it off |
| `--no-recurse` | `orphans` only: look only at the files of the folder itself |
| `--json`, `-o FILE` | The answer as JSON (`okasa.needs`). `-o` is the one file these commands write |
| `--sites FILE` | The site file that names the roots a path may show |

The exit code is 0 only when the answer is complete and every file was checked. It is 1 when it is not, and 2 on an error.

## annotate

Add notes or a Slurm record to the plan of a stamped output or a `plan.json`. okasa writes the plan back in the same form it was stamped in.

```bash
okasa annotate result.zarr --set user.note="checked by hand"
```

```text
annotated the run of result.zarr: 1 set, 0 removed
```

| Option | Use |
| --- | --- |
| `--set KEY=VALUE` | Add a key. A value that parses as JSON is stored as JSON, else as text. Repeat it |
| `--unset KEY` | Remove a key |
| `--step ID` | A step id or a number such as `2.2`. The default is the run |
| `--slurm JOBID` | Read the record of a job with `sacct`: `123`, `123_4` or `123.batch`. `auto` reads the stored job id |
| `--slurm-file FILE` | Read a saved `sacct --parsable2` file in place of running `sacct` |
| `--slurm-include FIELD` | Also store a column outside the allowlist, for example `Account` |
| `--retry` | With `--slurm` and `--step`: keep the record of the step and add the job as a retry of some of its tasks |
| `--retry-of TASK` | The task ids a retry ran again, such as `7` or `3,7`. For a retry that is not an array job. Implies `--retry` |
| `--slurm-retries N`, `--slurm-wait S` | With `--slurm auto`: wait while the job is not over. Defaults 5 and 30 s |

The exit code is 0, or 2 on an error. See [text view and stamps](../text-view-and-stamps.md#annotations) and [Slurm records](../slurm-records.md).

## multiples

Draw the same flow for several plans, side by side. The first input is the reference. Changes are marked by weight and `Δ`, with no colour.

```bash
okasa multiples result.zarr result.zarr -o multiples.svg
```

```text
wrote multiples.svg (7,792 bytes)
```

| Option | Use |
| --- | --- |
| `--adapter NAME` | The adapter of config files |
| `--names a,b,c` | Panel names. The default is the file stems |
| `--sizes {dims,bytes}` | Under each step: the size of its dimension, or the bytes of its output |
| `--inspect` | Read sizes from the files of the configs |
| `--preset NAME`, `--width-mm MM` | Draw at a journal size. Panels get letters |
| `--theme`, `--width`, `--scale` | As in `render` |
| `--output`, `-o` | `.svg`, `.pdf` or `.png` |

See [journal figures](../journal-figures.md#small-multiples).

## adapters

List the config adapters and the schema each follows. Add `--json` for JSON.

```bash
okasa adapters
```

See [adapters](../adapters.md) for the list.

## Terminal mark

The okasa toad prints only when standard output is a terminal. Piped, captured and scripted output is never changed.

- `okasa --version` prints the toad and the version. Piped, it prints exactly `okasa VERSION` and a newline.
- `okasa` with no command prints the toad, the usage line and one line per command. Piped, it prints `okasa VERSION` and the same list, with no glyphs and no colour.
- Every command prints a two-row header with its name before its output. Errors do not change.
- `okasa --help` prints no mark.

The mark never enters a figure.

Fallbacks:

- `NO_COLOR` and `TERM=dumb` turn the colour off. The glyphs stay.
- Without a UTF-8 encoding an ASCII toad replaces the block glyphs.
- A terminal narrower than 24 columns gets the header in place of the toad.
