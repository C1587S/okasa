"""Tests of the static node shapes. All drawings here are synthetic."""

from __future__ import annotations

import itertools
import re

import pytest

from okasa.backends import to_svg
from okasa.glyphs.sheet import shape_sheet
from okasa.scene import Scene
from okasa.scene.primitives import Box, Group, Line, Path, Polygon, Rect, Text
from okasa.scene.shapes import (
    CHIP_PINS,
    PAD,
    RING,
    draw_shape,
    folder_tab,
    frame_tag,
    shape_inset,
)
from okasa.shapes import SHAPES
from okasa.testing import check_scene, check_svg
from okasa.themes import load_theme

THEMES = ("light", "dark", "print")
BOXES = (Box(10, 20, 160, 64), Box(0, 0, 40, 28), Box(5, 5, 64, 64), Box(0, 0, 36, 90))


def _drawn(shape: str, box: Box, **kwargs: object) -> tuple[Group, Box]:
    g = Group()
    inner = draw_shape(g, shape, box, load_theme(), **kwargs)  # type: ignore[arg-type]
    return g, inner


def _without_ring(g: Group, selected: bool) -> list[object]:
    """The children of a drawn shape without the selection ring, which is drawn first."""
    return list(g.children[1:] if selected else g.children)


def _inside(inner: Box, outer: Box, tol: float = 1e-6) -> bool:
    return (
        inner.x >= outer.x - tol
        and inner.y >= outer.y - tol
        and inner.x2 <= outer.x2 + tol
        and inner.y2 <= outer.y2 + tol
    )


def test_twelve_shapes() -> None:
    assert len(SHAPES) == 12


@pytest.mark.parametrize("shape", SHAPES)
@pytest.mark.parametrize("box", BOXES)
def test_shape_draws_inside_its_box(shape: str, box: Box) -> None:
    g, inner = _drawn(shape, box)
    drawn = g.bbox()
    assert drawn is not None
    assert _inside(drawn, box, tol=0.01), (shape, drawn, box)
    assert _inside(inner, box), (shape, inner, box)
    assert not [t for t in g.children if isinstance(t, Text)], "shapes hold no text"


@pytest.mark.parametrize("shape", SHAPES)
@pytest.mark.parametrize("box", BOXES)
def test_inset_agrees_with_draw(shape: str, box: Box) -> None:
    _, inner = _drawn(shape, box)
    left, top, right, bottom = shape_inset(shape, box.w, box.h)
    assert min(left, top, right, bottom) > 0
    if box.w - left - right > 0 and box.h - top - bottom > 0:
        assert inner == Box(box.x + left, box.y + top, box.w - left - right, box.h - top - bottom)


@pytest.mark.parametrize("shape", SHAPES)
def test_large_shapes_keep_the_padding(shape: str) -> None:
    box = Box(0, 0, 240, 120)
    _, inner = _drawn(shape, box)
    assert inner.w > 0 and inner.h > 0
    if shape in ("rect", "card", "document", "folder", "chip", "stack", "frame", "cylinder"):
        assert inner.x - box.x >= 8 and box.x2 - inner.x2 >= 8


@pytest.mark.parametrize("shape", SHAPES)
def test_selection_ring_sits_outside_and_uses_select(shape: str) -> None:
    th = load_theme()
    box = Box(20, 20, 120, 60)
    g, _ = _drawn(shape, box, selected=True)
    drawn = g.bbox()
    assert drawn is not None
    assert _inside(drawn, box.grown(RING), tol=0.01)
    strokes = {
        child.style.stroke for child in g.children if getattr(child, "style", None) is not None
    }
    assert th.colors.select in strokes
    hues = {th.role(r).color for r in th.roles} | {s for r in th.roles for s in th.role(r).shades}
    assert not (strokes & hues), "selection never uses a role hue"
    ring = g.children[0]
    # Selection: the ring is solid. A dash means an unknown size only.
    assert ring.style.dash is None  # type: ignore[union-attr]
    assert ring.style.stroke == th.colors.select  # type: ignore[union-attr]
    assert ring.style.stroke_width == 1.0  # type: ignore[union-attr]
    assert ring.style.fill is None  # type: ignore[union-attr]


def test_unknown_shape_falls_back_to_card() -> None:
    box = Box(0, 0, 100, 50)
    a, inner_a = _drawn("not-a-shape", box)
    b, inner_b = _drawn("card", box)
    assert a.children == b.children
    assert inner_a == inner_b
    assert shape_inset("not-a-shape", 100, 50) == shape_inset("card", 100, 50)


@pytest.mark.parametrize("shape", SHAPES)
def test_dash_reaches_the_outline(shape: str) -> None:
    g, _ = _drawn(shape, Box(0, 0, 120, 60), dash="4 3")
    dashes = [child.style.dash for child in g.children]
    assert "4 3" in dashes


@pytest.mark.parametrize("shape", SHAPES)
def test_drawing_is_deterministic(shape: str) -> None:
    box = Box(3, 4, 111, 57)
    assert _drawn(shape, box)[0].children == _drawn(shape, box)[0].children


def test_colours_come_from_the_theme() -> None:
    th = load_theme("dark")
    g = Group()
    draw_shape(g, "cylinder", Box(0, 0, 80, 60), th)
    fills = {child.style.fill for child in g.children}  # type: ignore[union-attr]
    strokes = {child.style.stroke for child in g.children}  # type: ignore[union-attr]
    assert th.colors.card in fills and th.colors.edge in strokes
    g = Group()
    draw_shape(g, "frame", Box(0, 0, 80, 60), th)
    walls = [child for child in g.children if isinstance(child, Rect) and child.h > 20]
    assert len(walls) == 2 and all(w.style.fill is None for w in walls), "the frame has no fill"
    g = Group()
    draw_shape(g, "card", Box(0, 0, 80, 60), th, fill="none", stroke=th.colors.ink, sw=2)
    rect = g.children[0]
    assert rect.style.fill is None and rect.style.stroke == th.colors.ink  # type: ignore[union-attr]


def test_tab_and_tag_lie_on_the_shape() -> None:
    box = Box(10, 10, 160, 80)
    tab = folder_tab(box)
    tag = frame_tag(box)
    assert _inside(tab, box) and tab.y == box.y and tab.h >= 11
    assert _inside(tag, box) and tag.y == box.y
    _, inner = _drawn("frame", box)
    assert inner.y >= tag.y2


@pytest.mark.parametrize("theme", THEMES)
def test_shape_sheet(theme: str) -> None:
    scene = shape_sheet(theme)
    check_scene(scene)
    svg = to_svg(scene)
    check_svg(svg)
    for name in SHAPES:
        assert f">{name}<" in svg


# details that must survive every size and the selection -----------------------------------

SIZES = (Box(0, 0, 24, 16), Box(0, 0, 40, 30), Box(0, 0, 90, 56), Box(0, 0, 240, 120))


@pytest.mark.parametrize("box", SIZES)
@pytest.mark.parametrize("selected", [False, True])
def test_chip_has_a_fixed_number_of_pins(box: Box, selected: bool) -> None:
    g, _ = _drawn("chip", box, selected=selected)
    pins = [i for i in g.children if isinstance(i, Line)]
    top = [p for p in pins if min(p.y1, p.y2) <= box.y + 0.01]
    bottom = [p for p in pins if max(p.y1, p.y2) >= box.y2 - 0.01]
    assert len(top) == len(bottom) == CHIP_PINS == 4
    xs = sorted(p.x1 for p in top)
    gaps = {round(b - a, 6) for a, b in itertools.pairwise(xs)}
    assert len(gaps) == 1, "pins are spaced evenly"


@pytest.mark.parametrize("box", SIZES)
@pytest.mark.parametrize("selected", [False, True])
def test_stack_shows_exactly_three_cards(box: Box, selected: bool) -> None:
    g, _ = _drawn("stack", box, selected=selected)
    cards = [i for i in _without_ring(g, selected) if isinstance(i, Rect)]
    assert len(cards) == 3
    xs = sorted(c.x for c in cards)
    back = max(c.style.stroke_width for c in cards[:2])
    for a, b in itertools.pairwise(xs):
        assert b - a >= 3.0, "a step of at least 3 px keeps the cards apart"
        assert b - a - back >= 1.5, "the outlines of the back cards do not merge"


@pytest.mark.parametrize("box", [Box(0, 0, 24, 18), *SIZES])
@pytest.mark.parametrize("selected", [False, True])
def test_frame_keeps_its_double_wall_and_tag(box: Box, selected: bool) -> None:
    g, inner = _drawn("frame", box, selected=selected)
    rects = [i for i in _without_ring(g, selected) if isinstance(i, Rect)]
    walls = [r for r in rects if r.style.fill is None]
    tags = [r for r in rects if r.style.fill is not None]
    assert len(walls) == 2 and len(tags) == 1
    outer, wall = walls
    gap = wall.x - outer.x
    assert gap - outer.style.stroke_width / 2 - wall.style.stroke_width / 2 >= 1.0
    tag = tags[0]
    assert tag.y < outer.y < tag.y + tag.h, "the tag sits on the top wall"
    assert tag.w >= 8 and tag.h >= 4
    if inner.h > 0:
        assert inner.y >= tag.y + tag.h


def _job_parts(box: Box, **kwargs: object) -> tuple[list[Path], list[Polygon]]:
    g, _ = _drawn("folder", box, **kwargs)
    paths = [i for i in g.children if isinstance(i, Path)]
    marks = [i for i in g.children if isinstance(i, Polygon)]
    return paths, marks


@pytest.mark.parametrize("box", SIZES)
@pytest.mark.parametrize("selected", [False, True])
def test_job_differs_from_card_and_frame(box: Box, selected: bool) -> None:
    th = load_theme()
    paths, marks = _job_parts(box, selected=selected)
    assert len(paths) == 2, "a card and a name plate"
    assert len(marks) == 1, "the prompt mark"
    assert marks[0].style.fill is None
    assert paths[1].style.fill == th.colors.faint, "a light plate, never the dark tag of a frame"
    card, _ = _drawn("card", box)
    assert [type(i) for i in card.children] == [Rect]
    frame, _ = _drawn("frame", box)
    assert not [i for i in frame.children if isinstance(i, (Path, Polygon))]


@pytest.mark.parametrize("box", [Box(0, 0, 90, 56), Box(0, 0, 180, 100), Box(7, 3, 24, 16)])
def test_job_plate_has_no_slanted_side(box: Box) -> None:
    """A directory tab has a slanted side. The plate of a job has two vertical sides."""
    paths, _ = _job_parts(box)
    right = folder_tab(box).x2
    numbers = [float(n) for n in re.findall(r"-?\d+(?:\.\d+)?", paths[1].d)]
    for x in numbers[0::2]:
        assert x <= box.x + 2.01 or x >= right - 2.01, x


@pytest.mark.parametrize("box", [Box(0, 0, 90, 56), Box(0, 0, 280, 120), Box(3, 5, 200, 80)])
def test_job_name_room(box: Box) -> None:
    tab = folder_tab(box)
    assert tab.h >= 16, "room for an 11 px job name"
    assert tab.w - 16 >= 22
    _, marks = _job_parts(box)
    assert max(x for x, _ in marks[0].points) < tab.x + 9, "the prompt sits before the name"
    _, top, _, _ = shape_inset("folder", box.w, box.h)
    assert top == tab.h + PAD, "content starts below the plate"


@pytest.mark.parametrize("shape", SHAPES)
@pytest.mark.parametrize("box", SIZES)
def test_marks_stay_out_of_the_inner_box(shape: str, box: Box) -> None:
    """Prompt marks and tags never sit where content goes."""
    g, inner = _drawn(shape, box)
    if inner.w <= 0 or inner.h <= 0:
        return
    for item in g.children:
        filled_rect = isinstance(item, Rect) and item.style.fill == load_theme().colors.edge
        if not (filled_rect or (isinstance(item, Polygon) and shape == "folder")):
            continue
        mb = item.bbox()
        overlap_x = min(mb.x2, inner.x2) > max(mb.x, inner.x)
        overlap_y = min(mb.y2, inner.y2) > max(mb.y, inner.y)
        assert not (overlap_x and overlap_y), (shape, mb, inner)


def _prims(tier: str | None, **kw: object) -> list[object]:
    g, _ = _drawn("cylinder", Box(0, 0, 240, 100), tier=tier, **kw)
    return [i for i, _, _ in Scene(children=[g]).walk() if isinstance(i, (Path, Polygon))]


def test_cylinder_tier_marks_differ_and_stay_inside() -> None:
    box = Box(10, 20, 240, 100)
    seen = {}
    for tier in (None, "scratch", "project", "archive", "home"):
        g, _ = _drawn("cylinder", box, tier=tier)
        prims = [i for i, _, _ in Scene(children=[g]).walk() if isinstance(i, (Path, Polygon))]
        seen[tier] = [type(p).__name__ + str(getattr(p, "d", "")) for p in prims]
        for prim, _, _ in Scene(children=[g]).walk():
            if isinstance(prim, (Path, Polygon)):
                assert _inside(prim.bbox(), box.grown(1.0)), (tier, prim)
    assert len({tuple(v) for v in seen.values()}) == 5
    assert len(seen["project"]) == len(seen[None]) + 1
    assert len(seen["home"]) == len(seen[None]) + 1


def test_cylinder_without_tier_is_unchanged() -> None:
    assert [type(p) for p in _prims(None)] == [Path, Path]


def test_tier_cylinder_keeps_the_dash() -> None:
    for p in _prims("project", dash="4 3"):
        if isinstance(p, Path) and p.style.stroke_width < 2:
            assert p.style.dash == "4 3"
