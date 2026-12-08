# Themes

This page lists the ten themes of okasa and shows how to choose one.

## Render with a theme

The commands run from the folder `docs/tutorial/`. The data are synthetic.

```bash
okasa render monthly.yaml --theme schema --detail minimal -o schema.svg
```

```text
wrote schema.svg (11,658 bytes)
```

The same in Python:

```python
import okasa as dt

flow = dt.load("monthly.yaml")
flow.to_svg("schema.svg", theme="schema", detail="minimal")
```

A theme sets colour and type. It also names the layout, the node face and the icon pack that suit it. The face is how a node is drawn, such as a card or a table. Your own options win over these choices.

## All ten themes

<!-- generated: themes -->
| Theme | Family | Layout | Face | Icons | Role hue |
| --- | --- | --- | --- | --- | --- |
| `paper` | paper | `any` | `card` | `geometric` | yes |
| `print` | paper | `any` | `card` | `geometric` | yes |
| `dark` | paper | `any` | `card` | `geometric` | yes |
| `schema` | schema | `tables` | `table` | `geometric` | yes |
| `math` | math | `notation` | `notation` | `geometric` | no |
| `terminal-bricks` | terminal | `bricks` | `tui` | `math` | no |
| `terminal-tui` | terminal | `tables` | `tui` | `math` | no |
| `terminal-scope` | terminal | `tables` | `table` | `math` | no |
| `blueprint` | blueprint | `blocks` | `card` | `geometric` | no |
| `patent` | patent | `mission` | `card` | `geometric` | no |
<!-- /generated -->

Each figure draws `monthly.yaml` at minimal detail.

| Theme | Figure | Use |
| --- | --- | --- |
| `paper` | ![paper](reference/figures/theme-paper.svg) | Default. Notebooks, screens and docs |
| `print` | ![print](reference/figures/theme-print.svg) | Papers, posters and grayscale printing |
| `dark` | ![dark](reference/figures/theme-dark.svg) | Slides and dark notebooks |
| `schema` | ![schema](reference/figures/theme-schema.svg) | Tables with a row per dimension. See [schema style](schema-style.md) |
| `math` | ![math](reference/figures/theme-math.svg) | Typeset notation. See [math notation](notation.md) |
| `terminal-bricks` | ![terminal-bricks](reference/figures/theme-terminal-bricks.svg) | Green phosphor, for wide screens |
| `terminal-tui` | ![terminal-tui](reference/figures/theme-terminal-tui.svg) | Amber phosphor, for screens at least 700 px wide |
| `terminal-scope` | ![terminal-scope](reference/figures/theme-terminal-scope.svg) | Cyan on black, tables with named flags |
| `blueprint` | ![blueprint](reference/figures/theme-blueprint.svg) | White lines on blue, with dimension lines. Prefers `blocks` with `sides: log10`. Also for `plates`, `tensor-network` and `cube`. |
| `patent` | ![patent](reference/figures/theme-patent.svg) | Black and white drawing with numbered boxes and a description list. Prefers `mission` with `placement: spine`. |

## Choose a theme

| Where | How |
| --- | --- |
| Command line | `--theme NAME` or `--theme FILE.yaml` |
| Python | `theme="NAME"` in `to_svg`, `to_html`, `to_png`, `widget` |
| Viewer | The View menu, or the key `t` |

- `light` is an alias of `paper`.
- An unknown name is an error that lists the themes and the aliases.
- A theme file is YAML. `okasa schema --kind theme` prints its schema.

## Layouts and themes

A theme may prefer a layout. Without `--layout`, okasa draws the preferred layout. With `--layout`, okasa draws your layout with the colour and type of the theme. `okasa layouts --matrix` prints how each layout draws each theme.

See [icon packs](icons.md) for the icon column and [schema style](schema-style.md) for the `schema` theme.
