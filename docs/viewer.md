# Viewer

This page shows how to make an interactive page from a flow, what a reader can do in it and how to use it in a notebook.

The commands run from the folder `docs/tutorial/`. The data are synthetic.

## Make a page

```python
import okasa as dt

flow = dt.load("monthly.yaml")
flow.to_html("monthly.html")
```

From the shell:

```bash
okasa render monthly.yaml --html -o monthly.html
```

```text
wrote monthly.html (2,431,724 bytes)
```

Open the file in a browser. It is one file. It needs no network and no server. The [gallery](gallery/index.md) links two pages made this way.

Try it: drag a node, or press `k` and choose a dimension to track.

## Two views in one page

A page has two views. A switch in the header chooses between them.

| View | Shows |
| --- | --- |
| Graph | The flow as an interactive graph. The browser lays it out. Groups open and close |
| Figure | The static figure of the layout you asked for, exactly as `to_svg` draws it. Pan, zoom and click a node to inspect it |

The Graph view is drawn with [React Flow](https://reactflow.dev/).

```bash
okasa render months.yaml --layout hpc-plan --html -o slurm.html
```

```text
wrote slurm.html (2,600,690 bytes)
```

This page opens on the graph. Its Figure view holds the `hpc-plan` figure. Without `--layout` the figure is the default layout.

In the Graph view, the layout name sets the starting style. `compute` opens compact. `blocks` opens with array blocks. Other names open as cards. Every view opens left to right. Pass `direction`, `theme` or `icons` to choose.

Search, tracks, arrangements and collapse act on the graph. They are off in the Figure view.

With run records, a node shows what its records say, for example `194 of 200 completed` and `6 of 200 failed`. A closed group counts its jobs, for example `1 of 2 jobs with failed runs`. An array is one job. A job that runs only on failure and had no failure reads `not needed`. The header says when the records are synthetic.

## Opening view

The page opens at 100 % on the top left of the first stage, with the stages stacked. When the whole flow is still readable fitted to the window, the page opens fitted. A note says what is in view. Press `f` to fit everything.

## Header and toolbar

One title line and one bar of controls.

| Part | Holds |
| --- | --- |
| Title line | The title, the mode chip (`concept`, `inspect` or `plan`), the chip `schematic` when the spec says so, and the switch between Graph and Figure |
| Bar | Fit, Arrange, Tracks, View, Legend, Inspector, Export and Help. Tracks shows only when the flow has tracks |

A `plan` chip means that an adapter read a config. okasa read no record of a run.

## Move nodes

| Action | How |
| --- | --- |
| Drag | Drag a node or a group. It is pinned where it stops. A pinned node stays in every arrangement |
| Nudge | `Alt` and an arrow key moves the focused node by 10 units. With `Shift`, by 40 |
| Release | `u` for the selected node, `Shift+U` for every node. Also in the Arrange menu |
| Arrange | `a` goes to the next arrangement. The Arrange menu names them |

| Arrangement | Draws |
| --- | --- |
| Layered | Rows of the flow, as the layout engine sets them |
| Force | A spring simulation. One seed gives one layout. The menu freezes it or takes the next seed |
| Radial | Rings around the first node |
| Manual | Nothing moves by itself |

[ELK](https://eclipse.dev/elk/), the Eclipse Layout Kernel, places the boxes of the layered and radial arrangements.

Switching the arrangement keeps the selection, the tracks, the marks and the notes. Force and radial draw no group frames, so groups can overlap there. Radial is weak on chains.

## Tracks

A track follows one thing along its path: a dimension, a variable, a set of labels or a config key.

- Press `k`, or open the Tracks menu. Click a row or a dimension. Up to four tracks are open at once.
- Track 1 is a single line. Track 2 is a double line. Tracks 3 and 4 repeat these and carry their number at each node.
- The track key under the header lists each open track with a sample of its line. The note says `Tracked. Everything else is dimmed.`
- `Esc` closes every track.
- A static figure shows at most two tracks. See [schema style](schema-style.md).
- Read tracks in the schema face. In the math face an edge can pass under a card, and a port name can sit on a neighbouring line.

## Marks, notes and hiding

| Action | Key | Result |
| --- | --- | --- |
| Mark | `m` | On a selected node: the next mark, 1 to 4, then none. A coloured outline and a square with the digit |
| Note | `n` | Opens a text box for the selection in the inspector. At most 1,000 characters, 500 notes |
| Hide | `h` | Hides the selected node and every node downstream of it. The header says how many |
| Show | `Shift+H` | Shows every hidden node |

Marks and notes belong to the reader. They never change the figure of the author, and they are not saved in the spec. The legend lists the marks under "Marks (view only)".

## Inspector

The inspector is the side panel with the details of what you selected. Click a node, a group, an edge or a tracked line. Press `i` to show or hide the panel.

| Selection | Sections |
| --- | --- |
| Node | In this order: caveats, what it needs, rows, config keys, checks, notes, the other sections (transform, formula, `meta`, run records), the tracks through it, code, provenance and "This view" with its mark and note. Provenance is collapsed to a count, such as `7 paths and notes` |
| Edge | What flows: the links by kind, row by row |
| Tracked line | Click it. The page selects the edge its links cross |

A size that the spec took from documentation prints with `*`, for example `365 *`. The inspector says where it was stated. An unknown size prints `?`.

## Canvas mode

Canvas mode gives the figure the whole window. Press `c`, or use the Canvas button. The viewer fills the window and shows the overview map. `Esc` leaves it.

## Keyboard keys

| Key | Action |
| --- | --- |
| `Tab` | Move through the toolbar, then through nodes and groups in flow order |
| Arrow keys | On a node: go to the nearest neighbour along the edges |
| `Enter`, `Space` | Select a node. Open or close a group |
| `Esc` | Close the menu, the help, canvas mode, every track, then the selection |
| `/`, `Ctrl+K` | Search |
| `f` | Fit the view |
| `g` | Switch between the graph and the static figure |
| `l`, `i` | Show or hide the legend, the inspector |
| `d` | Switch the direction of flow |
| `a` | Next arrangement |
| `Alt`+arrow, `u`, `Shift+U` | Nudge a node, release a pin, release all pins |
| `t` | Next theme |
| `w` | Animated flow on the edges. Never under reduced motion |
| `m`, `n`, `h`, `Shift+H` | Mark, note, hide, show hidden |
| `k` | Open the list of tracks |
| `c` | Canvas mode |
| `?` | Show or hide this list |

## Export the view

The Export menu writes the graph as SVG or PNG. In the Figure view it writes the figure.

- The export draws what the page shows: the layer bands by level, the diff marks (`Δ` lines and dimmed unchanged steps) and the badges.
- The SVG of the graph dims with opacity and does not draw table rows. Use the static render for print.
- The entry "Download this view (HTML)" writes the page with your tracks, marks, notes, positions and hidden nodes.

## View state

The view state records what a reader changed, such as the selection, the tracks and moved nodes. It is one JSON object. Every key is optional.

| Key | Holds |
| --- | --- |
| `selected` | Id of a node, group or edge |
| `collapsed`, `hidden` | Lists of ids |
| `viewport` | `x`, `y`, `zoom` |
| `arrange`, `direction`, `force` | Arrangement, `LR` or `TB`, and the force parameters |
| `positions` | Node id to `[x, y]` for pinned nodes |
| `tracks` | Up to four track ids, in order |
| `marks`, `notes` | Node id to `m1` to `m4`. Id to text |
| `theme`, `icons`, `detail`, `face` | Choices that override the page |

It is kept in three places.

| Place | Notes |
| --- | --- |
| URL hash | The viewer writes it. Above 16 KB the hash drops positions and notes and says so |
| Downloaded page | Stored in the page |
| Widget | `widget.view_state`, and the properties of the [widget](python.md#read-the-viewer-back-in-python) |

The viewer uses no browser storage. A reader's notes never leak between pages. `flow.layout_hints(...)` saves positions and the arrangement into the spec. See the [spec format](reference/spec.md#layout-hints).

## In a notebook

Install it first with `pip install "okasa[widget]"`. See [install](install.md).

In Jupyter, the widget is the last value of a cell:

```python
flow.widget()
```

Name a layout to add its figure as the Figure view: `flow.widget("lanes")`.

In marimo, wrap it:

```python
import marimo as mo

viewer = mo.ui.anywidget(flow.widget())
viewer
```

Read what the reader did from Python:

```python
import okasa as dt

widget = dt.load("monthly.yaml").widget()
widget.selected = "monthly_mean"
print(widget.selected, widget.selection)
print([d["name"] for d in widget.node["dims"]])
```

```text
monthly_mean node
['city', 'month']
```

| Attribute | Meaning |
| --- | --- |
| `widget.selected` | Id of the selected node, group or edge. Set it to select. `None` when nothing is selected |
| `widget.selection` | `node`, `group`, `edge` or `None` |
| `widget.node` | The payload entry of the selected node, or `None` |
| `widget.view_state` | The [view state](#view-state). Empty until the reader changes the view |
| `widget.payload` | The view payload. Metadata and small summaries only |

No array value is sent to the widget. See [Python API](python.md#quickstart-notebook) for a ready notebook.

## Network and scripts

- It never uses the network. The page has a Content-Security-Policy with `default-src 'none'` and `connect-src 'none'`. It cannot fetch, open a socket or load a font.
- It loads no script, font or image from a server. Everything is in the one file.
- Text from a spec never runs as code.

In a notebook the host page sets the policy. There the guarantee rests on the viewer code alone.

## Run records

A flow bound to a plan with `slurm.*` annotations shows its records. This page is made from `result.zarr` of chapter 5 after the three annotate commands of [Slurm records](slurm-records.md).

```bash
okasa render result.zarr --html -o run.html
```

```text
wrote run.html (2,509,129 bytes)
```

| Part | What it shows |
| --- | --- |
| Badge | Under each step card, as in the static figures: elapsed time and max RSS, for example `0:05:12 · 586 MiB`. A failed or cancelled step adds a mark and a word. A badge is not a control. A click on the node opens the Run section |
| `Run` section | In the inspector, after the node's own sections. State, exit code, job, partition, nodes and CPUs, start and end, elapsed, CPU allocated and used, max RSS, requested memory and source. An array adds one line per state with its task ids |
| `Annotations` list | The `user.*` and `git.*` notes of the step |
| `Preview` section | In inspect mode only, for a config an adapter reads with `--inspect`. A line over the time dimension and the first rows of the array, read lazily from the files the config names. At most 1,000 values for the line and 20 for the table. It says `synthetic file` when the file is synthetic |

The page and the text view print the same numbers. The header says when the records are synthetic. Concept mode reads no file, so it has no preview.

The viewer does not show the code of a step, the requested time in the `Run` section or notes of the whole run.

## Trace motion

**Experimental.** Trace motion may change in a minor release. See [stability](reference/stability.md).

Trace motion animates one track, stage by stage. Open one track and press `Trace motion` in the track key. Markers then walk the track.

Stages:

- A stage holds every node that is reached at the same depth of the track.
- The depth of a node is its longest path from a source, so a node waits for every node that feeds it.
- The markers of a stage move together, one for each stop.
- Stops shown together have no order between them. Two branches that run in parallel move in the same stages.
- The members of a `one_of` group that the track enters are one stop, because a run takes one of them. Its text reads `at one of:` and lists the members. When the document chose a member, the text names it first and says `chosen`. Every member is marked at once.
- The members of an `each_of` group are parallel stops of one stage.

Text:

- The first stage holds every source of the track. It reads `starts at` and the names.
- Each stage has one text line. It opens with the count, for example `Step 3 of 5.`
- When a stage holds more than one stop, the line says `At the same step:` and lists them.
- A stop reads, for example, `year → window at window means. Contracted. The track ends here.`
- The line names the stops when the markers arrive. While they travel it reads `Moving to` and the names.
- The lines of all stages are listed under the controls. A reader who never presses play loses no fact.
- The static track highlight does not change.

Controls:

- `Play` and `Pause`. The player never starts by itself.
- `Back` and `Forward` go from stage to stage. `Restart` returns to the first stage.
- `Slow`, `Normal` and `Fast` set the time of one step.
- All controls have names and a visible focus ring. They work from the keyboard.

With `prefers-reduced-motion: reduce` there is no autoplay and no tween. `Play` and the speeds are off. `Forward` and `Back` jump from stage to stage. The exported file then has one frame for each stage.

Each marker is a disc in the track colour with the digit of its channel. An even channel has a second ring, as it has a double line. It reads in grayscale. The nodes a stage marks have a ring, all members of a group together.

Motion shows the order of steps, not time. Every step takes the same time, whatever its length on the canvas. A long step is not a slow step. Speed is the choice of the reader and carries no data. The player prints this line while it is open. When a stage holds more than one stop or a group, it adds `Stops shown together have no order between them.`

The position of the player is view state. It is not in the URL hash or in the spec. Selecting another track starts again. The player is offered for one open track only.

`Export motion` writes a file for the reader to download.

- It is a WebM video when the browser has `MediaRecorder` and `canvas.captureStream`, and an animated GIF otherwise. The format list lets the reader choose GIF.
- Both come from the same frames: one frame for each position of the markers.
- Every frame carries the stage text, the figure title and the lines above.
- The file name holds the figure id and `_motion`, and no path.
- The frames are at most 960 px on the long side.

## Reload on change

Watch mode reloads an open page when its spec changes. `okasa render spec.yaml --html -o fig.html --watch` writes the page, and after each rewrite a small file beside it, `fig.html.watch.js`. A page opened from `file://` cannot fetch a file, but it can load a script beside it.

- The page loads the sidecar every 1.5 s.
- It shows the status line above the figure and reloads when the stamp changes.
- An error keeps the last good figure.
- The policy of a watch page also allows scripts from `'self'` and `file:`, and only a watch page does. `connect-src` stays `'none'`. The page still loads nothing from a network.

See the [CLI](reference/cli.md#-watch) for the status line.

## Page size

A page is the viewer bundle (2.0 MB, with the layout engine ELK inside) plus the payload. A small flow gives 2.4 MB. The icons, the figure of the Figure view and the payload grow with the flow.

## Basic viewer

The basic viewer is a static SVG with pan, zoom and node details. It is about 30 KB and needs no layout engine.

```bash
okasa render monthly.yaml --html-basic -o basic.html
```

```text
wrote basic.html (31,512 bytes)
```

In Python use `flow.to_html("basic.html", interactive=False)`.
