"""Parts shared by the layouts that draw a plan: the index key and the nodes left out.

``mission``, ``n2`` and ``sankey`` draw the steps of a plan. A node of the
flow that no step covers, such as an alternative the plan does not follow, is
named in one wrapped line, so the figure never hides a node and never draws
a mark for it that means nothing.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable
from typing import Any

from okasa.scene.primitives import Canvas
from okasa.scene.text import text_width, wrap

__all__ = ["index_entries", "index_key", "not_drawn", "stated_roles"]

_SEP = ", "


def not_drawn(
    canvas: Canvas,
    nodes: Iterable[Any],
    theme: Any,
    *,
    x: float,
    y: float,
    width: float,
    size: float = 11.0,
    heading: str = "Not in the plan:",
) -> float:
    """Name each node in one wrapped line after ``heading``. Return the next baseline.

    Each name is its own node group (``node=<id>``), so a reader of the SVG, the
    viewer and the tests can find it. Nothing is drawn when ``nodes`` is empty.
    """
    items = list(nodes)
    if not items:
        return y
    c = theme.colors
    canvas.text(x, y, heading, size=size, fill=c.muted, weight=600)
    cursor = x + text_width(heading, size, "sans", 600) + 6.0
    pitch = size * 1.35
    for k, node in enumerate(items):
        label = str(getattr(node, "label", None) or node.id)
        word = label + (_SEP if k < len(items) - 1 else ".")
        w = text_width(word, size, "sans")
        if cursor + w > x + width and cursor > x:
            y += pitch
            cursor = x
        group = canvas.group(node=node.id, role="node", title=label)
        if w <= width:
            group.text(cursor, y, word, size=size, fill=c.muted)
            cursor += w + 3.0
            continue
        lines = wrap(word, width, size, "sans")  # a name longer than the line breaks
        for j, line in enumerate(lines):
            if j:
                y += pitch
            group.text(x, y, line, size=size, fill=c.muted)
        cursor = x + text_width(lines[-1], size, "sans") + 3.0
    return y + pitch + 4.0


def index_key(
    canvas: Canvas,
    dims: Iterable[tuple[str, str | None, str | None]],
    theme: Any,
    *,
    x: float,
    y: float,
    width: float,
    size: float = 11.0,
    stated: Collection[str] | None = None,
) -> float:
    """One wrapped key line for index letters: ``letter name (role)``. Return the next baseline.

    ``dims`` holds ``(name, letter, role)``. Every dimension name is printed, so minimal detail
    keeps the names. The role follows the name in brackets. ``stated`` names the dimensions
    whose role the spec states: any other role was inferred, and the key says so.
    """
    from okasa.scene.parts import paragraph, to_legend

    parts = []
    for name, letter, role in dims:
        tail = ""
        if role and role != "other":
            inferred = stated is not None and name not in stated
            tail = f" ({role}, inferred)" if inferred else f" ({role})"
        parts.append(f"{letter or name[:1]} {name}{tail}")
    if not parts:
        return y
    text = "Index letters. " + " · ".join(parts)
    if to_legend(text):  # a journal preset prints the key in the legend file
        return y
    return paragraph(canvas, x, y, text, width, size=size, fill=theme.colors.muted) + 4.0


def stated_roles(model: Any, plan: Any = None) -> set[str] | None:
    """Names of the dimensions whose role the spec states, for :func:`index_key`.

    Any other role of a spec's plan was inferred from the name of the dimension. ``None``
    for the plan of an adapter, whose roles the tool states.
    """
    tool = getattr(plan, "tool", None)
    if tool is not None and getattr(tool, "adapter", "spec") != "spec":
        return None
    declared = getattr(getattr(model, "spec", None), "dimensions", None) or {}
    return {str(name) for name, dim in declared.items() if getattr(dim, "role", None)}


def index_entries(model: Any, plan: Any = None) -> list[tuple[str, str | None, str | None]]:
    """``(name, letter, role)`` of every dimension, the same in every layout.

    The role is the spec's, else the plan's. The letter is the spec's symbol as
    plain text, else the plan's, else a free letter of the name. A letter names
    one dimension: the spec's symbols are placed first, then the plan's, then
    the free letters. Plan dimensions come first, in plan order.
    """
    from okasa.provenance.tex import tex_text

    spec_dims = {d.name: d for d in getattr(model, "dims", ())}
    rows: dict[str, list[Any]] = {}
    wanted: dict[str, tuple[str | None, str | None]] = {}
    for d in getattr(plan, "dims", ()) or ():
        own = spec_dims.get(d.name)
        role = own.role if own is not None and own.role != "other" else d.role
        spec_letter = tex_text(own.symbol) if own is not None and own.symbol else None
        rows[d.name] = [d.name, None, role]
        wanted[d.name] = (spec_letter, d.symbol)
    for name, d in spec_dims.items():
        if name not in rows:
            rows[name] = [name, None, d.role]
            wanted[name] = (tex_text(d.symbol) if d.symbol else None, None)
    used: set[str] = set()
    for rank in (0, 1):
        for name, row in rows.items():
            letter = wanted[name][rank]
            if row[1] is None and letter and letter not in used:
                row[1] = letter
                used.add(letter)
    for name, row in rows.items():
        if row[1] is None:
            pool = [ch for ch in name.lower() if ch.isalpha()] or ["x"]
            pick = next((ch for ch in pool if ch not in used), None)
            k = 2
            while pick is None:
                pick = f"{pool[0]}{k}" if f"{pool[0]}{k}" not in used else None
                k += 1
            row[1] = pick
            used.add(pick)
    return [(r[0], r[1], r[2]) for r in rows.values()]
