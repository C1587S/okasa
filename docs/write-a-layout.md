# Write a layout

This page shows how to add a layout and a glyph to okasa.

## A minimal layout

A layout is one class. This one draws the steps of a flow in reading order and wraps to the target width.

<!-- example: layout -->
```python
from okasa.layouts import Layout, register
from okasa.scene import SIZE, Box, Scene, data_box, edge, ellipsize, footer, op_symbol, title_block


@register("steps")
class Steps(Layout):
    """Steps: the nodes of a flow in reading order. Best for short linear flows."""

    supports = {"flow"}
    options = {"step": 140.0, "row_gap": 90.0}

    def build(self, model, *, detail, theme):
        c, step, gap = theme.colors, float(self.opt["step"]), float(self.opt["row_gap"])
        columns = max(1, int(((self.width or 900.0) - 64) // step))
        scene = Scene(
            theme=theme, title=model.title, desc=f"{len(model.nodes)} steps in reading order."
        )
        width = columns * step
        top = title_block(scene, model, theme, width=width, detail=detail)
        centres = {}
        for i, node in enumerate(model.nodes):
            row, col = divmod(i, columns)
            cx, cy = 32 + step * (col + 0.5), top + 30 + gap * row
            centres[node.id] = (cx, cy)
            group = scene.group(node=node.id, role="node", title=node.label)
            if node.kind == "op":
                op_symbol(group, cx, cy, node.spec.symbol or "ƒ", theme)
            else:
                data_box(group, Box(cx - 14, cy - 14, 28, 28), theme)
            label = ellipsize(node.short, step - 16, SIZE["label"])
            group.text(cx, cy + 34, label, size=SIZE["label"], fill=c.ink, anchor="middle")
        for e in model.edges:
            (x1, y1), (x2, y2) = centres[e.source], centres[e.target]
            if y1 == y2:
                edge(scene, x1 + 16, y1, x2 - 16, y2, theme)
        rows = (len(model.nodes) - 1) // columns + 1
        footer(scene, model, theme, y=top + 30 + gap * rows, width=width, detail=detail)
        return scene.fit()
```

Use it after the class is defined. This runs from the folder `docs/tutorial/`:

```python
import okasa as dt

flow = dt.load("monthly.yaml")
flow.to_svg("steps.svg", layout="steps", width=700)
```

## Parts of a layout

| Part | Rule |
| --- | --- |
| `@register("name")` | Names the layout. The class needs a docstring. Its first line is the description. |
| `supports` | `{"flow"}`, `{"variants"}` or both. |
| `options` | Option names with defaults. Unknown options raise an error. `width` is always accepted. |
| `build(model, *, detail, theme)` | Returns a `Scene`. |
| `scene.group(node=id, role="node")` | Draw every node in such a group. Viewers use it to find nodes. |
| `scene.fit()` | Sets the scene size from the content. Call it last. |
| `self.width` | Target width in pixels, or `None`. Reflow to respect it. |

Rules:

- Use theme tokens (`theme.colors`). Do not hard-code colours.
- Keep text at or above `SIZE["small"]`.
- Do not import another layout. Share code through `okasa.scene` and `okasa.glyphs`.
- Variant set layouts receive a `VariantSetModel` and key nodes as `"<variant id>/<node id>"`.

Shared parts are the names that `okasa.scene` exports.

## Test it

```python
from okasa.testing import check_scene, check_svg

scene = flow.scene(layout="steps")
check_scene(scene)
check_svg(flow.to_svg(layout="steps"))
```

- `check_scene` checks the size, the title, the minimum text size and that text stays inside the canvas.
- `check_svg` checks valid XML, a title and description, unique ids, and no scripts or remote references.
- `text_overlaps(scene)` lists overlapping texts.


## Ship it as a package

A package of your own can add layouts through an entry point. okasa loads it on first use.

```toml
[project.entry-points."okasa.layouts"]
steps = "my_package.steps"
```

The value is a module. Importing it runs `@register`. A broken plugin gives a warning and does not stop okasa.

```bash
okasa layouts
```

## Add a glyph

A glyph is a small drawing of an object. Select it with `glyph="name"` on a node.

```python
from okasa.glyphs import register_glyph


@register_glyph("badge")
def badge(group, w, h, ctx):
    """A rounded box with a bar."""
    c = ctx.theme.colors
    group.rect(0.5, 0.5, w - 1, h - 1, fill=c.card, stroke=c.ink, sw=1, rx=4)
    group.rect(4, h / 2 - 2, w - 8, 4, fill=c.muted)
```

- The function draws inside the box from `(0, 0)` to `(w, h)`.
- `ctx.theme` holds the tokens. `ctx.dims` holds the dimensions of the node.
- The function needs a docstring.
- A taken name is an error unless `replace=True`.
- Packages register glyphs through the entry point group `okasa.glyphs`.

To use a plain SVG file as a glyph:

```python
from okasa.glyphs import register_svg_glyph

register_svg_glyph(
    "dot",
    '<svg viewBox="0 0 10 10"><circle cx="5" cy="5" r="4" stroke="ink" fill="none"/></svg>',
    "A circle.",
)
```

okasa cleans the SVG first. It drops scripts, images and remote references. List glyphs with `okasa glyphs`.
