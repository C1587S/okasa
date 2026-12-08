"""Mark a plan diff on a built scene: changed steps keep full weight, the rest dims.

The diff uses no hue. A changed step
keeps its paint and gains a line ``Δ config, shape``. Every other node and every
edge that touches no changed step is dimmed with the dim values of the theme:
text in ``muted``, lines in ``edge`` at 0.75 px. The pass works on any layout
that tags its node groups with ``node=`` and ``role="node"``.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping, Sequence
from typing import Any

from okasa.scene.primitives import Box, Group, Item, Scene, Style, Text

__all__ = ["DIFF_KEY", "mark_diff"]

#: The key line printed under the figure.
DIFF_KEY = "Δ changed from A to B. Unchanged steps are dimmed."
_CAPTION = 11.0


def _dim_style(style: Style, theme: Any) -> Style:
    c = theme.colors
    keep = {None, c.canvas, getattr(c, "card", None), "none"}
    stroke = style.stroke if style.stroke in keep else c.edge
    fill = style.fill if style.fill in keep else c.edge
    width = min(style.stroke_width, 0.75) if style.stroke not in keep else style.stroke_width
    return dataclasses.replace(style, stroke=stroke, fill=fill, stroke_width=width)


def _dim(item: Item, theme: Any) -> Item:
    if isinstance(item, Text):
        if isinstance(item.text, str):
            return dataclasses.replace(item, fill=theme.colors.muted)
        spans = tuple(dataclasses.replace(s, fill=theme.colors.muted) for s in item.text)
        return dataclasses.replace(item, text=spans, fill=theme.colors.muted)
    if isinstance(item, Group):
        item.children = [_dim(child, theme) for child in item.children]
        if item.color is not None:
            item.color = theme.colors.muted
        return item
    style = getattr(item, "style", None)
    if isinstance(style, Style):
        return dataclasses.replace(item, style=_dim_style(style, theme))  # type: ignore[arg-type]
    return item


def _node_groups(scene: Scene) -> list[tuple[Group, float, float]]:
    return [
        (item, dx, dy)
        for item, dx, dy in scene.walk()
        if isinstance(item, Group) and item.role == "node" and item.node
    ]


def _edge_ends(group: Group) -> tuple[str, str] | None:
    source, target = group.data.get("source"), group.data.get("target")
    if source and target:
        return source, target
    key = group.data.get("edge") or group.id or ""
    if "->" in key:
        left, _, right = key.partition("->")
        return left, right.split(":", 1)[0]
    return None


def mark_diff(
    scene: Scene,
    changes: Mapping[str, Sequence[str]],
    theme: Any,
    *,
    only_in_a: Sequence[str] = (),
    new_in_b: Sequence[str] = (),
) -> Scene:
    """Dim what did not change and label what did. Returns the same scene, refit.

    Parameters
    ----------
    changes
        Node id to the kinds of change that touch it, for example
        ``{"stats": ["config", "shape"]}``.
    only_in_a
        Step labels that are in A and not in B, for the footer line.
    new_in_b
        Node ids of steps that are new in B. They print ``Δ new in B``.
    """
    changed = set(changes) | set(new_in_b)
    labelled: set[str] = set()
    boxes: list[Box] = []
    for group, dx, dy in _node_groups(scene):
        node = group.node or ""
        if node not in changed:
            _dim(group, theme)
            continue
        if node in labelled:
            continue
        labelled.add(node)
        box = group.bbox()
        if box is None:
            continue
        absolute = box.moved(dx, dy)
        if any(absolute.overlaps(b) for b in boxes):
            continue  # one block draws a step and its array: one change line
        boxes.append(absolute)
        for badge in scene.walk():
            # A run badge sits one line below the change line.
            if isinstance(badge[0], Group) and badge[0].role == "badge" and badge[0].node == node:
                badge[0].dy += _CAPTION + 3
        words = "new in B" if node in new_in_b else ", ".join(dict.fromkeys(changes[node]))
        group.children.append(
            Text(
                box.x - group.dx,
                box.y2 - group.dy + _CAPTION + 3,
                f"Δ {words}",
                size=_CAPTION,
                fill=theme.colors.ink,
                family="mono",
            )
        )
    # An edge keeps full weight only when the data it carries changed shape or size.
    reshaped = {n for n, kinds in changes.items() if {"shape", "size"} & set(kinds)}
    for item, _, _ in scene.walk():
        if isinstance(item, Group) and item.role == "edge":
            ends = _edge_ends(item)
            if ends is None or ends[0] not in reshaped:
                _dim(item, theme)
    box = scene.bbox() or Box(0, 0, 0, 0)
    lines = [DIFF_KEY]
    if only_in_a:
        lines.append(f"Not in B: {', '.join(only_in_a)}.")
    y = box.y2 + 20
    key = scene.group(role="legend")
    for line in lines:
        key.text(box.x, y, line, size=_CAPTION, fill=theme.colors.ink)
        y += _CAPTION + 6
    return scene.fit()
