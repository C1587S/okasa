# Use your own icons

This page shows how to make an icon pack from a folder of SVG files and use it in a figure.

## Use a pack from a folder

The folder [`examples/icon_pack_storms`](https://github.com/C1587S/okasa/tree/master/examples/icon_pack_storms) of the repository holds a synthetic pack of three icons. Download it into a folder `examples/`. The commands run from the folder that holds `examples/`.

```text
examples/icon_pack_storms/
  pack.yaml
  storm.svg
  track.svg
  gauge.svg
```

```yaml
format: 1
id: storms
name: Storm icons
version: 1
description: Synthetic example pack for the docs and the tests.
license: Original work made for the okasa examples.
fallback: geometric
grid: 24
stroke: 1.5
icons:
  storm: {title: Tropical cyclone, tags: [event, hazard]}
  track: {title: Storm track, tags: [path, position, time]}
  gauge: {title: Tide gauge, tags: [station, water-level]}
aliases:
  cyclone: storm
```

Check the pack, then draw its contact sheet, which shows every icon at several sizes.

```bash
okasa icons check examples/icon_pack_storms --strict
```

```text
check examples/icon_pack_storms (strict: sanitizer, vocabulary and design rules)
pack storms: 3 icons, 1 aliases, version 1
vocabulary: 0 of 63 ids drawn, 63 from the fallback pack 'geometric'
warning: examples/icon_pack_storms/pack.yaml: id 'storms' differs from the folder name
ok
```

```bash
okasa icons sheet --pack examples/icon_pack_storms -o storms.svg
```

```text
wrote storms.svg (8,735 bytes)
```

![The storms pack](reference/figures/icons-storms.svg)

## Draw with the pack

In Python, load the folder and name an icon as `pack:id`. This flow also saves itself as a spec:

<!-- example: own-icons -->
```python
import okasa as dt
from okasa.icons import load_pack

load_pack("examples/icon_pack_storms")
flow = dt.Flow("Synthetic storm ensemble")
flow.data("storms", dims=["storm", "time"], icon="storms:storm")
flow.data("grid", dims=["lat", "lon"], concept="raster")
flow.to_html("storms.html", icons="storms")
flow.save("storms.yaml")
```

Draw the saved spec with the pack:

```bash
okasa render storms.yaml -l graph --icons examples/icon_pack_storms -o figure.svg
```

```text
wrote figure.svg (8,335 bytes)
```

In a spec, set `view: {icon: "storms:storm"}` on a node, or `icon:` on a node type.

- An id that the pack does not draw, such as `raster`, comes from the `fallback` pack.
- A listed icon without its file is an error. An SVG file that is not listed is ignored with a warning.
- A pack id uses lower case letters, digits and `-`. It cannot be the id of a built-in pack.

## Rules for the files

| Rule | Value |
| --- | --- |
| Grid | One square. The longer side of the `viewBox` fills the grid. okasa scales and centres |
| Stroke | One width. A warning lists icons that differ by more than 25 % |
| Colour | `currentColor` or `none`. The renderer sets the colour |
| Size | At most 32 KB, 200 elements and 8,000 characters of path data per file |

## Refused content

okasa refuses some content in an icon file. The message names the file and the element or attribute. `okasa icons check` then exits with 1.

| In the file | Result |
| --- | --- |
| `script`, `style`, `use`, `text`, `image`, `foreignObject`, gradients and other elements outside `g path rect circle ellipse line polyline polygon` | `element <script> is refused` |
| `onclick` and other event handlers | `attribute 'onclick' is refused: no event handlers` |
| `style`, `href` and `xlink:href` attributes | refused |
| A value with `url(` or `data:` | refused |
| A colour such as `#ff0000` | `Icons paint one tone: none or currentColor` |
| `transform` other than `translate` | `Only translate is allowed` |
| `DOCTYPE` and `ENTITY` | refused before the file is parsed |

## Share a pack in a package

To share a pack, put `pack.yaml` and the SVG files in a Python package. Name the package in the entry point group `okasa.icon_packs`. The name of the entry point is the pack id.

```toml
[project.entry-points."okasa.icon_packs"]
storms = "my_package.icons"
```

okasa finds the pack when it lists packs. A pack whose entry point name differs from its id, or takes a built-in id, is skipped with a warning.

See [icon packs](icons.md) for the built-in packs.
