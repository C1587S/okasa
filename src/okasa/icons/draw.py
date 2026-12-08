"""Icons in scenes: the helper that places one icon, and the contact sheet of a pack.

In a scene an icon is a ``Viewport`` with the sanitized items of the icon,
inside a group that carries the colour. The items paint
``currentColor``, so the group's colour reaches every stroke and fill.
"""

from __future__ import annotations

import math
from pathlib import Path

from okasa.icons.model import Icon, IconPack
from okasa.scene.primitives import Box, Canvas, Group, Scene, Viewport
from okasa.themes import Theme, load_theme

__all__ = ["ICON_SIZES", "contact_sheet", "place_icon"]

#: The sizes an icon is drawn at, in pixels.
ICON_SIZES: tuple[int, ...] = (16, 24, 32, 48)


def place_icon(
    canvas: Canvas, icon: Icon, x: float, y: float, size: int = 16, *, color: str | None = None
) -> Group:
    """Draw an icon into a canvas and return the group that holds it.

    The group has role ``icon``, ``data-icon`` set to ``pack:id`` and the
    caller's colour. It holds one ``Viewport`` of ``size`` × ``size`` pixels
    with the icon's items. The box is placed on whole pixels, so axis-aligned
    strokes stay crisp.

    Parameters
    ----------
    canvas
        A scene or a group.
    icon
        An icon from :func:`okasa.icons.resolve_icon`.
    x, y
        Top-left corner of the icon box, rounded to whole pixels.
    size
        One of :data:`ICON_SIZES`.
    color
        The colour of the icon, for example the theme's ``ink``. ``None``
        leaves ``currentColor`` to the enclosing group.

    Raises
    ------
    ValueError
        When ``size`` is not one of :data:`ICON_SIZES`.
    """
    if size not in ICON_SIZES:
        sizes = ", ".join(str(s) for s in ICON_SIZES)
        raise ValueError(f"icon size {size!r} is not allowed. Sizes: {sizes} px")
    group = canvas.group(role="icon", data={"icon": icon.ref}, color=color)
    box = Viewport(
        x=float(round(x)),
        y=float(round(y)),
        w=float(size),
        h=float(size),
        view=Box(0.0, 0.0, float(icon.grid), float(icon.grid)),
    )
    box.children.extend(icon.items())
    group.add(box)
    return group


def contact_sheet(
    pack: IconPack,
    *,
    sizes: tuple[int, ...] = (16, 24, 48),
    columns: int = 6,
    theme: str | Path | Theme = "paper",
) -> Scene:
    """Return a scene with every icon of a pack at several sizes, with its id.

    The layout is a contact sheet: icons in
    ``pack.yaml`` order, one cell per icon, the sizes side by side on one
    baseline, the id below in the mono face.

    Raises
    ------
    ValueError
        When a size is not one of :data:`ICON_SIZES` or ``columns`` is below 1.
    """
    if columns < 1:
        raise ValueError(f"columns must be at least 1, not {columns!r}")
    tokens = load_theme(theme)
    colors = tokens.colors
    ids = list(pack.icons)
    big = max(sizes)
    longest = max((len(i) for i in ids), default=0)
    cell_w = math.ceil(max(sum(sizes) + 12 * len(sizes) + 16, 150, longest * 6.8 + 24))
    cell_h = big + 40
    rows = (len(ids) + columns - 1) // columns
    title = f"Icon pack {pack.id} · {len(ids)} icons · version {pack.version}"
    scene = Scene(
        theme=tokens,
        width=48 + columns * cell_w,
        height=88 + rows * cell_h + 24,
        title=title,
        desc=f"{pack.name}. {pack.description} {pack.license}".strip(),
    )
    scene.text(24, 34, title, size=16, weight=600, fill=colors.ink)
    note = " ".join(pack.description.split())
    if note:
        scene.text(24, 56, note, size=11, fill=colors.muted)
    for n, name in enumerate(ids):
        cx = 24 + (n % columns) * cell_w
        cy = 80 + (n // columns) * cell_h
        x = cx
        cell = scene.group(role="icon-cell", data={"icon": f"{pack.id}:{name}"})
        for size in sizes:
            place_icon(cell, pack.icons[name], x, cy + big - size, size, color=colors.ink)
            x += size + 12
        cell.text(cx, cy + big + 18, name, size=11, family="mono", fill=colors.muted)
    return scene
