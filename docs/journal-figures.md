# Journal figures

This page shows how to export a figure at a journal size, and how to draw the same flow for several runs side by side.

The data of every figure on this page is synthetic. The commands run from the folder `docs/tutorial/`.

## Draw a journal figure

Draw the Sankey of `stations.yaml` at the width of a Nature double column. Write a vector PDF.

```bash
okasa render stations.yaml -l sankey --preset nature-2col -o fig.pdf
```

```text
wrote fig.legend.txt (565 bytes)
wrote fig.pdf (23,562 bytes)
```

![The sankey layout at nature-2col, drawn from stations.yaml](reference/figures/preset-nature-2col-sankey.svg)

The figure is 170.0 by 64.1 mm. One SVG unit is 1 pt. Text is 6.5 to 7 pt. Nothing is scaled after the layout, so type keeps its size. The preset draws the figure with the `print` theme. `-o fig.svg` writes an SVG whose `width` and `height` are in mm. `-o fig.png` writes a PNG.

## Presets

| Preset | Width mm | Max height mm | Source |
| --- | --- | --- | --- |
| `nature-1col` | 89 | 170 | [Nature final submission](https://www.nature.com/nature/for-authors/final-submission) |
| `nature-1.5col` | 120. `--width-mm` takes 120 to 136 | 170 | same |
| `nature-2col` | 183 | 170 | same |
| `science-1col` | `--width-mm` required | none | not verified |
| `science-2col` | `--width-mm` required | none | not verified |
| `agu` | `--width-mm` required | none | not verified |
| `ams-1col` | 80.4 (19 pc) | none | [AMS LaTeX documentation](https://ctan.math.washington.edu/tex-archive/obsolete/macros/latex/contrib/ametsoc/amsdocs.pdf). Not verified |
| `ams-wide` | 139.7 (33 pc). `--width-mm` takes 114.3 to 139.7 (27 to 33 pc) | none | same |
| `ams-2col` | 165.1 (39 pc) | none | same |
| `slide-16x9` | 338.67 | 190.5 | none. The PowerPoint widescreen size. An okasa choice |

- A pica (pc) is 1/6 inch, about 4.23 mm.
- Nature presets: text 5 to 7 pt, lines 0.25 to 1 pt, panel letters 8 pt bold lowercase. The body is 7 pt.
- okasa has no verified size for the Science and AGU presets. They refuse to run without a width:

```bash
okasa render stations.yaml -l sankey --preset science-1col -o fig.svg
```

```text
okasa: preset science-1col needs --width-mm: its size is not verified
```

Read the publisher's guide, then give the width. okasa warns that the size is not verified.

```bash
okasa render stations.yaml -l sankey --preset science-1col --width-mm 85 -o fig.svg
```

```text
okasa: warning: preset size not verified against the publisher's guide
wrote fig.legend.txt (620 bytes)
wrote fig.svg (9,087 bytes)
```

Here `85` is an example. It is not a Science rule. These presets use the general type and line rules above.

The AMS presets take their widths from the AMS LaTeX documentation: 19 pc (one column), 27 and 33 pc (`ams-wide`) and 39 pc (two columns). okasa warns that they are not verified. They use the general type and line rules.

```bash
okasa render stations.yaml -l sankey --preset ams-2col -o fig_ams.pdf
```

```text
okasa: warning: preset size not verified against the publisher's guide
wrote fig_ams.legend.txt (617 bytes)
wrote fig_ams.pdf (23,552 bytes)
```

- The slide preset has a body of 12 pt, so a slide is the 960 by 540 screen figure.
- Fonts: the SVG keeps text as text and embeds no font. The PDF embeds the first of `Inter`, `Helvetica`, `Arial` and `sans-serif` that the machine has. okasa ships no font file. Typeset notation is outlined paths. Nature asks for text that is not outlined, so check notation by hand. This is a known limit.

## Legend file

`-o fig.pdf` also writes `fig.legend.txt`. A journal prints the legend outside the figure. So okasa puts the title, the notes and the sources in this file, not in the figure.

```bash
okasa render stations.yaml -l sankey --preset nature-2col -o fig.svg
cat fig.legend.txt
```

```text
July temperature from stations to regions
Synthetic data. Values are illustrative. The spec declares sizes but no dtype, so no band has a size in bytes. Every band has one width, except where the spec states coverage: there the band that enters is wider and splits by count.
Schematic. Positions carry no size. Plan of stations. okasa drew this from the spec and ran nothing.
Coverage is stated in the spec. okasa did not measure it.
Index letters. s station · r region (spatial, inferred)
Preset nature-2col: 170.0 x 64.1 mm, 1 SVG unit = 1 pt, text 6.5 to 7 pt.
```

A PNG caption (`--caption`) is not allowed with a preset. The legend file is the caption.

## Figures that do not fit

A preset never scales a figure down and never folds groups. If the figure is wider than the preset, or taller than its maximum height, okasa writes nothing. It prints one note and exits with code 2.

```bash
okasa render towns.yaml -l reductions --preset nature-2col -o fig.pdf
```

```text
okasa: does not fit nature-2col: needs 217 mm tall, the most is 170 mm. Try --collapse 2.0 or --detail minimal.
```

Fit depends on the figure. For `towns.yaml`:

| Layout | `nature-1col` | `nature-1.5col` | `nature-2col` |
| --- | --- | --- | --- |
| `sankey` | fits | fits | fits |
| `lanes` | 231 mm tall, refused | fits | fits |
| `mission` | 183 mm tall, refused | fits | 193 mm tall, refused |
| `n2` | fits | fits | 195 mm tall, refused |
| `reductions` | 225 mm tall, refused | 221 mm tall, refused | 217 mm tall, refused |
| `graph` | 305 mm tall, refused | 227 mm tall, refused | fits |

- A long flow does not fit most presets. Try to fold groups with `--collapse`.
- Always read the note. It names the size the figure needs.

## Small multiples

Use small multiples to compare runs. `okasa multiples A B C …` draws the same flow for several plans, side by side. Steps keep their order and every panel has the same scale. The first input is the reference. The other panels are compared with it.

This example stamps the plan of `monthly.yaml` into a second output, then draws it beside `result.zarr` of chapter 5. The two flows differ, so the panels differ. The Python step uses xarray and Zarr. Install them with `pip install "okasa[data]"`.

```python
import xarray as xr

from okasa.provenance import spec_plan

ds = spec_plan("monthly.yaml").stamp(xr.Dataset())
ds.to_zarr("monthly.zarr", mode="w", zarr_format=2)
```

```bash
okasa multiples monthly.zarr result.zarr -o multiples.svg
```

```text
wrote multiples.svg (6,919 bytes)
```

- Each panel is a strip of steps, with the size of the dimension each step makes under it.
- A step that differs from the reference keeps full weight and prints `Δ`, then what changed. Unchanged steps are dimmed. No colour is used. This is how [`okasa diff`](text-view-and-stamps.md#compare-two-runs) marks changes.
- The header of a panel lists the config keys that differ.
- A step that is absent in a panel leaves an empty slot, marked `Δ absent`.

| Option | Use |
| --- | --- |
| `--adapter NAME` | The adapter of config files. Plans and stamped outputs need none |
| `--names a,b,c` | Panel names. The default is the file stems |
| `--sizes bytes` | Print the bytes of each step in place of its dimension |
| `--inspect` | Read sizes from the files of the configs |
| `--preset NAME`, `--width-mm MM` | Draw at a journal size. Panels get letters a, b, c |
| `--theme`, `--width`, `--scale` | As in `render`. `--scale` is for PNG |
| `-o FILE` | `.svg`, `.pdf` or `.png` |

With a preset, the same fit rule applies.

```bash
okasa multiples monthly.zarr result.zarr --names monthly,months --preset nature-2col -o multiples.pdf
```

```text
wrote multiples.legend.txt (455 bytes)
wrote multiples.pdf (29,220 bytes)
```

The exit code is 0 on success and 2 on an error or a figure that does not fit.
