# Schema style

This page shows the `schema` theme, which draws each data node as a table with a row per dimension.

## Draw a schema

The figure draws `towns.yaml` of the tutorial at minimal detail. The data are synthetic. The commands run from the folder `docs/tutorial/`.

```bash
okasa render towns.yaml --theme schema --detail minimal -o schema.svg
```

```text
wrote schema.svg (22,217 bytes)
```

![towns.yaml in the schema style](reference/figures/schema-towns.svg)

The theme prefers the layout `tables` and the face `table`. You can also use the layout with another theme: pass `--layout tables` and the theme gives colour and type.

## Parts of the figure

| Part | Meaning |
| --- | --- |
| Table | A data node. The header holds the name |
| Row | A dimension. Variables follow under a rule |
| Initial | `S A T E C Q K P o` is the role of the dimension. The hue repeats it |
| Pill | An operation, with its symbol and name |
| Line | One quiet edge per pair of nodes |
| Band | A stage, under a heading and a rule |
| Brace | `one of`: exactly one member runs. The word `or` sits between members |
| Flag | A named exit and entry. It replaces a line that would cross a band or a table |
| Gap | A line that crosses a brace or one of its connectors runs whole. The brace has a 3 px gap there. It means "not joined" |
| Bus | Four or more lines into one operation join a short bus with one arrowhead. The sources are named, so the port name at the target is left out |
| Status | A shape and a word in the header: `ok`, `warn`, `fail`, `unknown`. A plan prints only `warn` and `fail` on a node |

### Change marks

A mark in the left gutter says how a row arrived. A mark in the right gutter says that the row leaves.

| Mark | Meaning |
| --- | --- |
| `+` | New here |
| `Σ` | Receives a contraction |
| `↦` | Renamed |
| `←` | From the row that follows the arrow |
| `↓` | Reduced to length 1 |
| `⊂` | Subset of labels |
| `?` | Change not stated |
| `−` | Leaves after this node |

The key under the figure lists only the marks that appear. A size is a printed number, and `?` means unknown. Full detail adds sizes, dtypes, variable rows and `op` text.

### Footer lines

| Key | Says |
| --- | --- |
| Roles | The initials that appear, with their words |
| Rows | The change marks that appear |
| Groups | Which `one_of` has no stated default |
| Notice | `Schematic. Table height counts rows, not data.` and the source. A plan adds the config file |

A size taken from documentation prints with `*` and a line under the figure that names the source.

## Width and wrap

Each band runs left to right. A band wider than the figure wraps into lines. Set the width with `--width`, and set `-O direction=tb` for top to bottom.

When a band cannot wrap at the width, the figure flows top to bottom. A note says at which width it would stay on one line.

```bash
okasa render towns.yaml --theme schema --width 400 -o narrow.svg
```

```text
okasa: note: layout 'tables': drawn top to bottom: the flow does not fit left to right in 400 px. The flow holds on one line at width=1800. Splitting a stage into smaller stages also keeps it left to right
wrote narrow.svg (30,023 bytes)
```

The note lists every band.

## Tracks

A track follows one dimension, variable, label set or config key along its path. The tracked line replaces the quiet edges it runs along. Everything else is dimmed.

```bash
okasa render towns.yaml --theme schema --detail minimal -O track=dim:town -o track.svg
```

```text
wrote track.svg (25,474 bytes)
```

![The track town](reference/figures/schema-towns-track.svg)

- Track ids are `dim:NAME`, `var:NAME`, `labels:NAME` and `config:KEY`.
- An unknown id is an error that lists the tracks of the flow.
- Repeat `-O track=ID` for a second track. A static figure shows at most two. The viewer opens up to four. See [viewer](viewer.md).

## Options of tables

| Option | Default | Effect |
| --- | --- | --- |
| `width` | 1,600 px at most | Target width |
| `track` | none | Track ids |
| `net_labels` | `true` in every theme | Named flags replace every line that leaves its band or passes a whole line of it |
| `face` | by theme | The face that draws nodes |
| `direction` | `lr` | `lr` or `tb` |

Icons in the table header are not part of the default look.
