# Icon packs

This page shows the three icon packs of okasa and how to choose one.

## Draw with a pack

The commands run from the folder `docs/tutorial/`. The data are synthetic.

```bash
okasa icons list
```

```text
geometric    63 icons  version 4  built in
           Geometric. Forms for data and operations. Grids, polygons, cylinders, stacked slices, curves. The default pack.
math         63 icons  version 3  built in
           Math. Notation for data and operations. Symbols, brackets, index structures, set and operator signs. For readers of the methods section.
open         63 icons  version 3  built in
           Open. Pictograms of things people know, for readers outside the field. Where no thing exists, the geometric form with fills. Same grid and stroke as every okasa pack.
```

Draw the contact sheet of a pack to see all its icons. Each icon appears at 16, 24 and 48 px.

```bash
okasa icons sheet --pack open -o open.svg
```

```text
wrote open.svg (175,238 bytes)
```

![The geometric pack at 16, 24 and 48 px](reference/figures/icons-geometric.svg)

The figure shows the `geometric` pack. Draw the sheet of another pack with the command above.

## Built-in packs

| Pack | Reader | Look |
| --- | --- | --- |
| `geometric` | Default. Anyone | Grids, polygons, cylinders, stacked slices |
| `math` | A reader of a methods section | Symbols, brackets, index structures |
| `open` | A reader outside the field | Pictograms of things people know |

Every pack draws the same 63 ids of the [vocabulary](vocabulary.md). All packs share one grid, one stroke width and one colour.

## Choose a pack

| Where | How |
| --- | --- |
| Command line | `--icons PACK`, where `PACK` is an id or a pack folder |
| Python | `icons="open"` in `to_svg`, `to_html`, `to_png`, `widget` |
| Viewer | View menu, section Icon pack |
| Theme | The `prefers` block of a theme names a pack. The terminal themes prefer `math` |

```python
import okasa as dt

flow = dt.load("monthly.yaml")
flow.to_html("monthly.html", icons="open")
```

## Pictogram of a node

- A node shows at most one pictogram.
- The pictogram comes from `view.icon`, then the `icon` of the node type, then the [concept](vocabulary.md) of the node.
- A node without a concept gets one from its format, its glyph or its operation.
- An operation with a `symbol` shows the symbol and no icon.
- A glyph set on a node (`view.glyph` or `glyph`) wins over the icon in the card face.
- The card face draws a data glyph that shows the dimensions of a node. An icon never does.

## Static figures

- A static figure draws icons only when you name a pack or the theme prefers one. Otherwise it draws none.
- The `math` theme draws no icons, with or without a pack. It draws symbols.
- The viewer draws the icon of the active pack. Change the pack in the View menu.
- `okasa glyphs --excalidrawlib FILE --icons PACK` adds the icons of a pack to the Excalidraw library.

```bash
okasa glyphs --excalidrawlib okasa.excalidrawlib --icons open
```

```text
wrote okasa.excalidrawlib (905,254 bytes)
```

To draw your own icons, see [use your own icons](own-icons.md).
