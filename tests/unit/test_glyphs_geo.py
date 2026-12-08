"""Tests of the glyphs for a shallow water code. All drawings here are schematic."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest

from okasa.glyphs import available_glyphs, draw_glyph
from okasa.glyphs.sheet import _SAMPLES
from okasa.scene.primitives import Group, Item, Path, Rect, Text
from okasa.semantics.model import Dim
from okasa.themes import Theme, load_theme

THEMES = ("light", "dark", "print")
SIZES = ((56.0, 44.0), (96.0, 72.0))
NAMES = ("amr", "wave", "gauge", "track", "topo", "riemann")
UNKNOWN = (Dim("x", None, "spatial"), Dim("y", 10, "spatial"))


def _walk(group: Group) -> Iterator[Item]:
    for child in group.children:
        yield child
        if isinstance(child, Group):
            yield from _walk(child)


def _allowed(th: Theme) -> set[str]:
    out = set(th.colors.model_dump().values()) | set(th.status.model_dump().values())
    for role in th.roles:
        out |= {th.role(role).color, *th.role(role).shades}
    return out


def _colours(group: Group) -> set[str]:
    out: set[str] = set()
    for item in _walk(group):
        if isinstance(item, Text):
            out.add(item.fill)
        style = getattr(item, "style", None)
        if style is not None:
            out |= {c for c in (style.fill, style.stroke) if c}
    return out


def _texts(group: Group) -> list[Text]:
    return [i for i in _walk(group) if isinstance(i, Text)]


def test_registered_with_descriptions() -> None:
    glyphs = available_glyphs()
    for name in NAMES:
        assert name in glyphs, name
        assert glyphs[name].strip(), name


@pytest.mark.parametrize("theme", THEMES)
@pytest.mark.parametrize("size", SIZES)
@pytest.mark.parametrize("name", NAMES)
@pytest.mark.parametrize("variant", ["sample", "plain", "label", "unknown"])
def test_glyph_draws_inside_with_theme_colours(
    theme: str, size: tuple[float, float], name: str, variant: str
) -> None:
    th = load_theme(theme)
    w, h = size
    params: dict[str, Any] = {
        "sample": dict(_SAMPLES.get(name, {})),
        "plain": {},
        "label": {"label": True},
        "unknown": {"dims": UNKNOWN},
    }[variant]
    g = draw_glyph(name, w, h, th, **params)
    box = g.bbox()
    assert box is not None, name
    assert box.x >= -1 and box.y >= -1 and box.x2 <= w + 1 and box.y2 <= h + 1, (name, box)
    for t in _texts(g):
        assert t.size >= 11, (name, t.plain)
        tb = t.bbox()
        assert tb.x >= -1 and tb.y >= -1 and tb.x2 <= w + 1 and tb.y2 <= h + 1, (name, t.plain)
    assert _colours(g) <= _allowed(th), (name, _colours(g) - _allowed(th))


@pytest.mark.parametrize("name", NAMES)
def test_geo_glyphs_use_no_role_hue_without_dimensions(name: str) -> None:
    th = load_theme()
    hues = {th.role(r).color for r in th.roles} | {s for r in th.roles for s in th.role(r).shades}
    g = draw_glyph(name, 96, 72, th, label=True)
    assert not (_colours(g) & hues), name


@pytest.mark.parametrize("name", NAMES)
def test_unknown_gives_a_dash(name: str) -> None:
    g = draw_glyph(name, 96, 72, load_theme(), dims=UNKNOWN)
    dashes = [i.style.dash for i in _walk(g) if getattr(i, "style", None)]
    assert "4 3" in dashes, name
    known = draw_glyph(name, 96, 72, load_theme(), dims=(Dim("x", 10, "spatial"),))
    assert "4 3" not in [i.style.dash for i in _walk(known) if getattr(i, "style", None)]


def test_wave_marks_h_and_b_only_with_room() -> None:
    th = load_theme()
    big = draw_glyph("wave", 96, 72, th, label=True)
    assert sorted(t.plain for t in _texts(big)) == ["B", "h"]
    assert _texts(draw_glyph("wave", 56, 44, th, label=True)) == []
    assert _texts(draw_glyph("wave", 96, 72, th)) == []


def test_amr_always_has_three_levels() -> None:
    th = load_theme()
    for size in SIZES:
        g = draw_glyph("amr", *size, th)
        patches = [i for i in _walk(g) if isinstance(i, Rect)]
        assert len(patches) == 3
        outer, mid, inner = patches
        assert outer.w > mid.w > inner.w
        assert outer.x <= mid.x <= inner.x and inner.x + inner.w <= mid.x + mid.w


@pytest.mark.parametrize("size", [(28.0, 22.0), *SIZES])
def test_gauge_is_a_fixed_place_not_a_series(size: tuple[float, float]) -> None:
    """The staff dominates. The trace is very short and there are no plot axes."""
    th = load_theme()
    w, h = size
    g = draw_glyph("gauge", w, h, th)
    staff = [i for i in _walk(g) if isinstance(i, Rect)]
    assert len(staff) == 1 and staff[0].h >= 0.6 * h
    traces = [i for i in _walk(g) if isinstance(i, Path) and i.style.stroke == th.colors.ink]
    assert len(traces) == 1 and traces[0].bbox().w <= 0.3 * w
    series = draw_glyph("series", w, h, th)
    assert [type(i) for i in _walk(g)] != [type(i) for i in _walk(series)]


@pytest.mark.parametrize("name", NAMES)
def test_deterministic(name: str) -> None:
    th = load_theme("print")
    assert draw_glyph(name, 96, 72, th).children == draw_glyph(name, 96, 72, th).children
