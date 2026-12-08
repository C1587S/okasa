# Export formats

This page shows how to write a figure as PNG, PDF, an Excalidraw scene, an Excalidraw library, Mermaid, DOT or a publish folder for a static host.

For a figure at a journal size, see [journal figures](journal-figures.md). The commands run from the folder `docs/tutorial/`. The data are synthetic.

## Export one flow

<!-- example: export -->
```python
import okasa as dt

flow = dt.load("monthly.yaml")
flow.to_png("figure.png", scale=2)
flow.to_pdf("figure.pdf")
flow.to_excalidraw("figure.excalidraw", style="clean")
flow.to_mermaid("figure.mmd")
flow.to_dot("figure.dot")
flow.to_html("figure.html")
```

The same from the shell. The file suffix sets the format, or `--format` does.

```bash
okasa render monthly.yaml --format png --scale 2 -o figure.png
```

```text
wrote figure.png (66,579 bytes)
```

## Formats and what they keep

| Format | Command | Python | Keeps | Loses | Extra |
| --- | --- | --- | --- | --- | --- |
| SVG | `--format svg` | `to_svg` | Everything. It is the reference | | none |
| HTML | `--format html` | `to_html` | The [interactive viewer](viewer.md) | | none |
| PNG | `--format png` | `to_png` | The look of the SVG, as pixels | Vector shape, selectable text | `export` |
| PDF | `--format pdf` | `to_pdf` | The look of the SVG, vector, text as text | Interactivity | `export` |
| Excalidraw | `--format excalidraw` | `to_excalidraw` | Shapes, text and arrows that stay editable | Font weight, italics, letter spacing, exact fonts, the layout | none |
| Excalidraw library | `okasa glyphs --excalidrawlib FILE` | none | Every glyph and node shape | | none |
| Mermaid | `--format mermaid` | `to_mermaid` | Nodes, edges, groups, labels, dimension names | Glyphs, lanes, colours, checks | none |
| DOT | `--format dot` | `to_dot` | Nodes, edges, groups, labels, dimension names | Glyphs, lanes, colours, checks | none |
| Journal preset | `--preset NAME` with `-o fig.pdf`, `fig.svg` or `fig.png` | none | Figure at the size and type of a journal. See [journal figures](journal-figures.md) | A figure that does not fit is refused | `export` for PDF and PNG |
| Publish folder | `okasa export --publish DIR` | `publish` | The interactive page, the figure as SVG and PNG, the payload | | `export` for the PNG only |

The column "Extra" names the optional dependencies that a format needs. Install it with `pip install "okasa[export]"`. See [install](install.md).

## PNG

Use `--scale` for the number of image pixels per figure pixel. The default is 2.

```bash
okasa render monthly.yaml --format png --scale 3 -o big.png
```

A PNG can carry a caption and a link line under the figure. This helps in Google Docs and Slides.

```bash
okasa render monthly.yaml -o monthly.png \
    --caption "Monthly mean temperature in three cities" --link https://example.org/monthly/
```

```text
wrote monthly.png (71,614 bytes)
```

| Line | Default |
| --- | --- |
| caption | The title. A schematic spec adds "Schematic." |
| link line | `Interactive view: <URL>` with `--link`. None without it |

- `--caption ""` draws no caption.
- The lines use the `caption` step of the type scale, left aligned under the figure, in the theme.
- A PNG holds no clickable link. Add the link in the document by hand.
- Python: `flow.to_png("monthly.png", caption="...", link="https://example.org/monthly/")`.

## Publish folder

A publish folder holds one figure for GitHub Pages or any static host.

<!-- example: publish -->
```python
import okasa as dt

flow = dt.load("monthly.yaml")
flow.publish("site", link="https://example.org/monthly/")
```

The same from the shell:

```bash
okasa export monthly.yaml --publish site/ \
    --link https://example.org/monthly/
```

```text
wrote site/index.html (2,431,724 bytes)
wrote site/figure.svg (13,311 bytes)
wrote site/figure.png (71,614 bytes)
wrote site/view.json (215,639 bytes)
wrote site/THIRD_PARTY_LICENSES.txt (39,975 bytes)
wrote site/.nojekyll (0 bytes)
```

| File | Content |
| --- | --- |
| `index.html` | The interactive page, the same as `render --html` |
| `figure.svg` | The static figure of the layout |
| `figure.png` | The same figure with caption and link line. Needs the `export` extra |
| `view.json` | The view payload of the page, for other tools |
| `THIRD_PARTY_LICENSES.txt` | The notices of the bundled viewer code |
| `.nojekyll` | Stops GitHub Pages from processing the folder |

- Files with these names are replaced. Other files in the folder stay.
- Equal input gives equal bytes.
- Without the `export` extra, okasa skips `figure.png` and prints one note. The command still succeeds.
- `export` takes these options of `render`: `--layout`, `--detail`, `--mode`, `--theme`, `--icons`, `--width`, `--variant`, `--bind`, `--runs`, `--option` and `--scale`, plus `--caption` and `--link`.
- `okasa plan CONFIG --adapter NAME --publish DIR` writes the same folder for the plan of a config. See [adapters](adapters.md).

To host it, copy the folder to any static host. On GitHub Pages, publish the folder from a branch.

## Google Docs and Slides

Google Docs and Slides cannot embed interactive HTML. Do this instead:

1. Host the publish folder on a static host, such as GitHub Pages.
2. Write the PNG with `--link` set to the address of that folder.
3. Paste the PNG into the document. Link the image or its caption to the address by hand.

## Support by host

| Action | `file://` | Static host |
| --- | --- | --- |
| Open `index.html`, all interaction, PNG export from the page | yes | yes |
| Open `figure.svg` and `figure.png` | yes | yes |
| Read `view.json` from another page | no, browsers block it | yes |
| Share a view by URL | the hash works in the same file | yes |

The page holds its payload inline. It never reads `view.json`, so it needs no server.

The page keeps the Content-Security-Policy of the [interactive viewer](viewer.md). A policy in the page cannot forbid framing. A host that must forbid framing sends that header itself. GitHub Pages cannot.

## PDF

The PDF has one page, the size of the figure. It is vector and its text stays text. It uses the fonts of the machine that runs okasa. A missing font changes the shape of the text a little.

```bash
okasa render monthly.yaml --format pdf -o figure.pdf
```

```text
wrote figure.pdf (33,555 bytes)
```

## Excalidraw scene

Use it to edit a figure by hand. Shapes become Excalidraw shapes. Text stays editable. Each node is one group. An edge is an arrow bound to its two nodes, so it follows when you move a node.

```bash
okasa render monthly.yaml --layout graph --format excalidraw --style hand -o figure.excalidraw
```

```text
wrote figure.excalidraw (115,807 bytes)
```

- `--style clean` draws straight strokes. It is the default.
- `--style hand` draws the hand-drawn look.
- Edges are arrows in layouts that draw edges between nodes, such as `graph`. The `lanes` layout draws lines per dimension and has no arrows.

To open the file, drag it into the [Excalidraw app](https://excalidraw.com).

## Excalidraw library

A library holds the glyphs and node shapes of okasa. Use it to draw by hand in the same style.

```bash
okasa glyphs --excalidrawlib okasa.excalidrawlib
```

```text
wrote okasa.excalidrawlib (506,181 bytes)
```

To add it, open the library panel in Excalidraw and choose to open a library file.

## Mermaid and DOT

Mermaid and DOT lose glyphs, dimension lanes, colours and checks. Use them for a wiki or a graph tool, not as a figure.

```bash
okasa render monthly.yaml --format mermaid -o figure.mmd
```

```text
wrote figure.mmd (451 bytes)
```

```text
---
title: "Monthly mean temperature in three cities"
---
%% Exported by okasa. Glyphs, dimension lanes, role colours and checks are lost.
%% Also lost: couples, overlap, ragged sizes, select by data, producers and commutation.
flowchart LR
  n_daily["daily temperature<br/>city, day"]
  n_monthly_mean(["mean[d ∈ m] monthly mean"])
  n_monthly["monthly mean temperature<br/>city, month"]
  n_daily --> n_monthly_mean
  n_monthly_mean --> n_monthly
```

`--format dot` writes the same graph in the Graphviz language. Both take `direction` in Python (`flow.to_mermaid(direction="TB")`).
