# Layouts

This page lists the layouts of okasa and their options. A layout is one way to draw a flow, such as a graph, a table per node or a Gantt chart. The [gallery](gallery/index.md) shows each one.

## Choose a layout

The commands run from the folder `docs/tutorial/`. The data are synthetic.

```bash
okasa render monthly.yaml --layout graph -o out.svg
```

```text
wrote out.svg (14,229 bytes)
```

The same in Python:

```python
import okasa as dt

flow = dt.load("monthly.yaml")
flow.to_svg("out.svg", layout="graph")
```

## All 29 layouts

| Name | Draws | Best for | Needs | Key options |
| --- | --- | --- | --- | --- |
| `lanes` (default) | flow | What each step keeps, reduces or introduces, by dimension | | `step`, `lane_gap`, `legend`, `branches` |
| `graph` | flow | Branches, groups, status marks and checks | | `direction`, `select`, `legend`, `wrap`, `wrap_width` |
| `tables` | flow | The [schema style](schema-style.md): a table per node, a row per dimension, change marks and flags | | `face`, `track`, `net_labels`, `direction` |
| `notation` | flow | The [math style](notation.md): typeset objects, operators, signatures, definitions and a where block | | `face`, `track`, `part`, `stages`, `stubs` |
| `editorial` | flow | Paper-style panels with free glyphs and a shape ledger | | `direction`, `ledger`, `legend`, `wrap`, `wrap_width` |
| `blocks` | flow | Array blocks with code on the operations | | `direction`, `block`, `sides`, `decade`, `legend`, `wrap`, `wrap_width` |
| `compute` | flow | Operations as nodes and tensors as edges with their dimensions | | `direction`, `box`, `legend` |
| `method-panels` | flow | One card per stage: a methods figure for a paper or a talk | | `columns`, `links`, `legend` |
| `method-anatomy` | flow | One core stage in the middle: what goes in, what sets it, what comes out | | `core`, `before`, `after`, `legend` |
| `method-steps` | flow | A numbered table of operations: an algorithm box | | `also`, `numbers`, `legend` |
| `hpc-plan` | flow | One card per job, typed dependencies, data and tiers: a submission script | Execution facts | `data`, `direction`, `legend` |
| `hpc-swimlanes` | flow | Data by storage tier, jobs in a compute lane, movements between tiers | Execution facts | `lanes`, `legend` |
| `timeline` | flow | A Gantt chart of what a run did | Execution facts and run records | `lanes`, `sidebar`, `legend` |
| `slurm-sequence` | flow | A sequence diagram of a Slurm run: submit, start, end and read, in the order of the recorded times | Run records | |
| `slurm-states` | flow | The states of the jobs and tasks of a Slurm run, counted from records | Run records | |
| `mission` | flow | A functional flow sheet: numbered steps in function groups, level columns D1 to D3, gates, notes and a title block | | `placement` |
| `n2` | flow | An N² interface matrix, after the N² chart of systems engineering[^lano]: steps on the diagonal, what each step hands to the next. For large flows | | `track` |
| `reductions` | flow | Which orders of reduction agree: a lattice of dimension sets and commutative squares | | |
| `sankey` | flow | Where the data shrinks, as a Sankey diagram[^sankey]: band width from bytes, log scale | | |
| `prov` | flow | The W3C PROV graph of a plan: ovals, rectangles and a house, arrows back in time | | `direction` |
| `metro` | flow | A line map after Harry Beck's London Underground diagram[^beck]: a line per dimension, a station per step | | `direction`, `pitch`, `gap` |
| `rupestre` | flow | Experimental. A computation painted as a frieze: one glyph per meaning, a legend, footprints for flow, dots for sizes. | | `per_row` |
| `datasheet` | flow | A chip: numbered pins, buses with a slash, blocks and a pin table | | `direction`, `functions` |
| `minard` | flow | A figurative map after Minard's 1869 map of Napoleon's campaign in Russia[^minard]: one band as wide as the square root of its cells | | `output`, `chart` |
| `strings` | flow | A string diagram: a wire per dimension, a box where a step changes or joins wires | | `output`, `pitch` |
| `worked-example` | worked example | Toy values as cell grids, one cell explained, invariants checked and the formula below. See [worked examples](worked-examples.md) | A document of kind `worked-example` | |
| `plates` (default) | variant set | Plate stacks, one plate per dimension slot | | `legend`, `plate` |
| `tensor-network` | variant set | One node per tensor and one leg per dimension | | `legend`, `leg` |
| `cube` | variant set | Variants as layers of stage by dimension | | `legend`, `tile` |

The column "Needs" says what a layout reads beyond the nodes and edges.

- Execution facts are `exec` on an operation or `storage` on a data node. See the [spec format](reference/spec.md#exec).
- Run records come from `--runs FILE` or `flow.bind_runs(...)`. See [Slurm records](slurm-records.md).

`flow.layouts()` lists only the layouts that can draw that flow. A layout that lacks what it needs gives an error that says what to add.

## Layouts that read a plan

These layouts read the plan of a run, not only the spec. Among them are `mission`, `n2`, `reductions`, `sankey` and `prov`. The plan adds step numbers, function groups, levels, config keys and, in inspect mode, sizes in bytes. A plan comes from an adapter (see [adapters](adapters.md)), from a stamped output (`okasa render output.zarr`), or from `Flow.bind_plan`. Without one, the layout makes a concept plan from the spec.

```bash
okasa render towns.yaml -l mission -o mission.svg
okasa render towns.yaml -l n2 -o n2.svg
okasa render ensemble.yaml -l reductions -o reductions.svg
okasa render stations.yaml -l sankey -o sankey.svg
okasa render result.zarr -l prov -o prov.svg
```

```text
wrote mission.svg (26,940 bytes)
wrote n2.svg (23,733 bytes)
wrote reductions.svg (21,631 bytes)
wrote sankey.svg (9,901 bytes)
wrote prov.svg (16,195 bytes)
```

`result.zarr` is the output of chapter 5 of the tutorial.

| Layout | What it shows | Notes |
| --- | --- | --- |
| `mission` | A sheet in the manner of a functional flow block diagram. Each block has its number, verb, title, notation and config key. An `and` gate joins inputs. An `or` gate marks alternatives | Columns by level at full width, rows at 700 px |
| `n2` | Steps on the diagonal. Row i, column j holds the data step i hands to step j. Below the diagonal is the feedback zone. Degrees out and in, and one tracked dimension | Past 40 steps at 700 px it folds the largest groups and says so |
| `reductions` | Panel a: the sets of dimensions that every order of the reductions reaches. Panel b: squares that say `=`, `≠` or `?` | The sign comes from `linear` and `order_statistic` in the vocabulary |
| `sankey` | One band per array, its width 6 px per factor of 10 in bytes | Only in inspect mode. In concept mode every band has one width and the caption says so |
| `prov` | Entities are ovals, activities rectangles, the tool agent a house. Right to left, arrows point from the later element to the earlier one. Relations are named. `wasDerivedFrom` and `wasAttributedTo` are in the record and not drawn | Top to bottom when the graph is wider than `--width`. Steps fold only with `--collapse`. Hue only on the three `prov.*` fills |

### Processing levels

A node may state its `level`.

- `D1`: model output on native regions.
- `D2`: aggregated to target regions.
- `D3`: summary statistics.

`mission` draws the levels as columns. The viewer draws them as bands, with the toggle "Layer bands by level". To open the viewer with the bands on, pass `-O layers=true`. Nodes with no level get no band.

```bash
okasa render towns.yaml --html -O layers=true -o layers.html
```

```text
wrote layers.html (2,591,717 bytes)
```

### Fold a group

`--collapse 2.0` folds a function group into one node, in any layout. A folded node prints its number, its title and its number of steps. The arrays that leave the group are still drawn. In the viewer, a click on a group header folds and unfolds it.

```bash
okasa render towns.yaml --layout lanes --collapse 2.0 -o folded.svg
```

```text
wrote folded.svg (10,195 bytes)
```

### Run records

A plan with Slurm records draws them. See [Slurm records](slurm-records.md).

- Every plan layout draws a badge under each step: elapsed time and max RSS. A failed or cancelled step adds a mark and a word. `--detail minimal` keeps the marks and hides the numbers.
- `hpc-plan` and `hpc-swimlanes` print the record on the card instead of a badge. Each time says `recorded` or `requested`. Without a record the card prints the requested time of the spec.
- A record with no start time draws no time. okasa never guesses one.

## Direction

Flows run left to right. Set `direction` to `tb` for top to bottom, for example on a narrow page:

```bash
okasa render towns.yaml --layout graph -O direction=tb -o graph.svg
```

A flow that is wider than `width` steps down into rows. Inside each row it still runs left to right. A wire to the next row runs in the gap under the row. When no row fits, the layout draws top to bottom and prints a note.

These layouts take `direction`, with `lr` as the default: `graph`, `editorial`, `blocks`, `compute`, `tables`, `prov` and `hpc-plan`.

These layouts draw top to bottom by design:

| Layout | Why |
| --- | --- |
| `method-anatomy` | The core stage stands in the middle, with what goes in above it and what comes out below it. |
| `method-steps` | A numbered algorithm reads down, one step per line. |
| `method-panels` | The panels are cards read in order, row by row. |
| `datasheet` | It is a chip sheet with its pins and buses down the page. Its own `direction` option stays. |
| `mission` | Each sheet is one numbered column, read like a checklist. |
| `notation` | A derivation reads line by line, as on a page of math. |
| `strings` | Each wire is a dimension, and the steps follow it down. |
| `minard` | The band narrows down the page, with its labels at the side. |
| `slurm-sequence` | A sequence diagram puts time down the page. |

`metro` keeps its own `direction` option, with `auto` as the default. `lanes`, `sankey`, `plates`, `tensor-network`, `cube`, `hpc-swimlanes`, `timeline` and `rupestre` already run left to right. `n2`, `reductions`, `worked-example` and `slurm-states` have no direction of flow.

## Set a layout option

List the layouts that your installation has, with their options:

```bash
okasa layouts --options
```

Output for six of the layouts:

```text
method-panels   flow      Method panels: one card per stage with its data, operations and dimensions in and out.
                          options: width=None, columns='auto', links=True, legend=True
method-anatomy  flow      Method anatomy: one core stage in the middle, what goes in, sets it and comes out around it.
                          options: width=None, core='auto', before=True, after=True, legend=True
method-steps    flow      Method steps: a numbered table of operations with what each reads, writes and changes.
                          options: width=None, also=True, numbers='path', legend=True
hpc-plan        flow      Execution plan: one card per job in submission order, typed dependencies, data and tiers.
                          options: width=None, data='beside', legend=True, direction='lr'
hpc-swimlanes   flow      Swimlanes by place: data by storage tier, jobs in compute, movements between tiers.
                          options: width=None, lanes='tier', legend=True
timeline        flow      Run timeline: a Gantt chart of run records. Reads when each job ran and how it ended.
                          options: width=None, lanes='pack', sidebar=True, legend=True
```

Every layout also accepts `width`. Set an option with `--option KEY=VALUE` or as a keyword:

```bash
okasa render monthly.yaml -O step=140 -o out.svg
```

```python
flow.to_svg("out.svg", layout="lanes", step=140)
```

## Options by layout

| Layout | Option | Values | Effect |
| --- | --- | --- | --- |
| `graph`, `editorial`, `blocks`, `compute`, `tables`, `prov`, `hpc-plan` | `direction` | `lr`, `tb` | Direction of the flow. Default `lr` |
| `method-panels` | `columns` | `auto` or 1 to 4 | Panels per row |
| `method-panels` | `links` | `true`, `false` | Arrows between panels |
| `method-anatomy` | `core` | `auto` or a stage id | The stage in the middle. `auto` takes the stage that reads the most data. Name the stage when the pick is not the one you mean |
| `method-anatomy` | `before` | `true`, `false` | Draw the stages that feed the inputs |
| `method-anatomy` | `after` | `true`, `false` | Draw the stages after the outputs |
| `method-steps` | `numbers` | `path`, `flow` | Number the steps of the main path, or of the whole flow |
| `method-steps` | `also` | `true`, `false` | Add a block "Also" for operations off the main path |
| `hpc-plan` | `data` | `beside`, `hide` | Draw data nodes beside the jobs, or not |
| `timeline` | `lanes` | `pack`, `task` | Pack an array into running slots, or give each task a lane when the array is small |
| `timeline` | `sidebar` | `true`, `false` | Side column that compares requested and used memory |
| `mission` | `placement` | `flow`, `spine` | Where the steps sit |
| `blocks` | `sides` | `fixed`, `log10` | Block sides fixed, or log10 of the size with `decade` px per factor of 10 (default 40) |

```bash
okasa render months.yaml --layout method-panels -O columns=2 -o panels.svg
```

```text
wrote panels.svg (26,503 bytes)
```

## Options on every render

| Option | Values | Default |
| --- | --- | --- |
| `detail` | `full`, `minimal` | `full` |
| `mode` | `concept`, `inspect` | `inspect` when data is bound, else `concept` |
| `theme` | A theme name or a theme file. See [themes](themes.md) | `paper` |
| `icons` | An icon pack id or folder. See [icon packs](icons.md) | none in a static figure, unless the theme names a pack |
| `width` | target width in pixels | natural width |

### detail

Use `detail="minimal"` to hide sizes and notes. The structure stays the same.

A caveat is a short statement that keeps a figure honest, such as "not found in the source at this commit". Caveats show at every detail level. Add one with `flow.caveat("...")` or the `caveats` list of a spec.

```python
flow.to_svg("minimal.svg", detail="minimal")
```

### mode

Use `mode="concept"` to draw the method with no data. Use `mode="inspect"` to show bound files and checks. See [inspect mode](reference/spec.md#inspect-mode).

```python
flow.to_svg("concept.svg", mode="concept")
```

### theme

A theme may prefer a layout. Without `--layout`, `--theme schema` draws `tables` and `--theme math` draws `notation`. `okasa layouts --matrix` shows every pair.

```python
flow.to_svg("print.svg", theme="print")
```

```bash
okasa render monthly.yaml --theme dark -o dark.svg
```

### width

Use `width` to fit a notebook cell. Layouts reflow and keep text at the minimum size.

```python
flow.to_svg("narrow.svg", width=700)
```

```bash
okasa render monthly.yaml --width 700 -o narrow.svg
```

### wrap

Long flows run left to right in `graph`, `editorial` and `blocks`. Use the option `wrap` to cut them into rows.

| Value | Effect |
| --- | --- |
| `auto` (default) | Wraps only when the figure is wider than the target. Packs consecutive stages into rows that fit. Cuts inside a stage only when that stage alone is wider than the target. A flow without stages breaks between layers. |
| `stages` | Starts a new row at every stage. A stage that alone is wider than the target is cut between layers, like in `auto`. |
| `none` | Keeps one row. |

The target is `width` when you give it, else `wrap_width` (default 1400).

How edges between rows are drawn:

- An edge between rows has right angles with rounded corners. It leaves the source into the gap after its layer, runs along the gutter between the rows and enters the target through the gap before its layer.
- An edge that skips a row passes it in the right margin.
- Edges in one gutter, gap or margin get separate lanes.
- Port names and edge names sit beside the end of their own edge, never on a node, a text or another edge.
- Frame tags and stage titles move sideways to a place that no edge crosses.
- The heading of a stage that spans two rows repeats with "(continued)".

```bash
okasa render towns.yaml --layout graph --option wrap=stages -o rows.svg
```

### Alternatives in a frame

The members of a `one_of` group are alternatives. One edge to the group can then stand for the edges to every member.

- When one node feeds all members, one edge ends at the frame, on a bracket that spans the members.
- When all members feed one node, one edge starts on the bracket, on the opposite side.
- When the members sit in one line along the bracket, it has a short tick toward every member. It reads "any one of these".
- Members in a grid or a stack get no ticks. Ticks for the front members alone would leave the others out.
- When two or more members face the bracket, the edge meets it on an "or" between two of them, never in the column or row of a single member. Two edges on one "or" sit side by side.
- The key calls the bracket "one edge for all alternatives".
- A node that connects to only some members keeps its edges to those members.
- Groups of `each_of` keep the edge of every member.

### Very large flows

- At a set `width`, a layer with many siblings becomes a grid with as many columns as fit. A chain that continues each sibling stays in its column.
- Six or more edges between one node and the rows of a grid are drawn as one trunk beside the grid. The trunk has a branch into each row and prints the number of edges.
- When a flow with very many long edges still does not fit `width`, the lanes of the long edges are packed closer. The footer says so.
- A figure more than 8 times taller than it is wide gets the footer line "Very tall figure. Group nodes into stages or draw part of the flow."

To add a layout, see [write a layout](write-a-layout.md).

## References

[^lano]: Lano, R. J. (1977). *The N² Chart*. TRW Software Series, TRW-SS-77-04. Redondo Beach, California: TRW Defense and Space Systems Group. [The original booklet](https://neilsiegel.usc.edu/the-n2-chart/).
[^sankey]: Kennedy, A. B. W., and Sankey, H. R. (1898). The thermal efficiency of steam engines. Report of the committee appointed to the Council upon the subject of the definition of a standard or standards of thermal efficiency for steam engines, with an introductory note. *Minutes of the Proceedings of the Institution of Civil Engineers*, 134, 278–312. The flow diagram is plate 5. [doi:10.1680/imotp.1898.19100](https://doi.org/10.1680/imotp.1898.19100).
[^beck]: Beck, H. (designer) (1933). *London Underground Map*. London Passenger Transport Board. [Victoria and Albert Museum, E.815-1979](https://collections.vam.ac.uk/item/O1067382/london-underground-map-print-beck-harry/).
[^minard]: Minard, C.-J. (1869). *Carte figurative des pertes successives en hommes de l'armée française dans la Campagne de Russie 1812-13*. Map. Paris: Régnier & Dourdet. [Bibliothèque nationale de France](https://catalogue.bnf.fr/ark:/12148/cb40650878p).
