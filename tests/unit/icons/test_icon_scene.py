"""Icons in scenes: the placing helper, colour by currentColor, the contact sheet."""

from __future__ import annotations

import pytest

from okasa.backends.svg import to_svg
from okasa.icons import ICON_SIZES, contact_sheet, get_pack, load_pack, place_icon
from okasa.scene.primitives import Box, Line, Rect, Scene, Viewport
from okasa.themes import load_theme

from .conftest import STORMS


def test_place_icon() -> None:
    theme = load_theme("paper")
    scene = Scene(theme=theme, title="Icon (synthetic)")
    icon = get_pack("geometric").icons["raster"]
    group = place_icon(scene, icon, 10.4, 20.6, 24, color=theme.colors.ink)
    assert group.role == "icon" and group.color == theme.colors.ink
    assert group.data == {"icon": "geometric:raster"}
    (box,) = group.children
    assert isinstance(box, Viewport)
    assert (box.x, box.y, box.w, box.h) == (10.0, 21.0, 24.0, 24.0)  # whole pixels
    assert box.view == Box(0, 0, 24, 24)
    assert [type(i) for i in box.children] == [Rect, Line, Line, Line, Line]
    assert all(i.style.stroke == "currentColor" for i in box.children)  # type: ignore[union-attr]
    svg = to_svg(scene.fit())
    assert f'class="dn-icon" data-icon="geometric:raster" color="{theme.colors.ink}"' in svg
    assert 'stroke="currentColor"' in svg


def test_icon_sizes() -> None:
    assert ICON_SIZES == (16, 24, 32, 48)
    with pytest.raises(ValueError, match="icon size 20 is not allowed. Sizes: 16, 24, 32, 48 px"):
        place_icon(Scene(), get_pack("math").icons["mean"], 0, 0, 20)


def test_contact_sheet() -> None:
    pack = load_pack(STORMS)
    scene = contact_sheet(pack, columns=2)
    cells = [g for g in scene.children if getattr(g, "role", None) == "icon-cell"]
    assert [c.data["icon"] for c in cells] == ["storms:storm", "storms:track", "storms:gauge"]  # type: ignore[union-attr]
    first = cells[0].children  # type: ignore[union-attr]
    assert [g.children[0].w for g in first[:3]] == [16.0, 24.0, 48.0]  # type: ignore[union-attr]
    texts = [t.plain for t, _ in scene.texts()]
    assert texts[0] == "Icon pack storms · 3 icons · version 1"
    assert "Synthetic" in texts[1] and texts[-1] == "gauge"
    assert to_svg(scene) == to_svg(contact_sheet(pack, columns=2))  # deterministic
    with pytest.raises(ValueError, match="columns must be at least 1"):
        contact_sheet(pack, columns=0)
