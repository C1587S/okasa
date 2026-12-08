"""Tests of the glyph library. All data here is synthetic."""

from __future__ import annotations

import pytest

from okasa.backends import to_svg
from okasa.glyphs import available_glyphs, draw_glyph
from okasa.glyphs.custom import register_svg_glyph, sanitize_svg
from okasa.glyphs.sheet import glyph_sheet
from okasa.scene.primitives import Group, Path, Rect, Scene, Text, Viewport
from okasa.semantics.model import Dim
from okasa.testing import check_scene, check_svg
from okasa.themes import load_theme

THEMES = ("light", "dark", "print")
SIZES = ((64.0, 48.0), (120.0, 90.0))
_ROLES = ("spatial", "time", "ensemble", "ensemble", "scenario")
_NAMES = ("region", "year", "batch", "gcm", "rcp")


def _dims(n: int, unknown: bool = False) -> tuple[Dim, ...]:
    shades = (0, 0, 0, 1, 0)
    out = [Dim(_NAMES[i], 10 + i, _ROLES[i], shades[i]) for i in range(n)]
    if unknown and out:
        out[0] = Dim(_NAMES[0], None, _ROLES[0])
    return tuple(out)


def _walk(group: Group):  # type: ignore[no-untyped-def]
    for child in group.children:
        yield child
        if isinstance(child, Group):
            yield from _walk(child)


def _texts(group: Group) -> list[Text]:
    return [i for i in _walk(group) if isinstance(i, Text)]


def _rects(group: Group) -> list[Rect]:
    return [i for i in group.children if isinstance(i, Rect)]


@pytest.mark.parametrize("theme", THEMES)
@pytest.mark.parametrize("size", SIZES)
@pytest.mark.parametrize("n", [0, 1, 2, 5])
@pytest.mark.parametrize("unknown", [False, True])
def test_every_glyph_draws_inside_its_box(
    theme: str, size: tuple[float, float], n: int, unknown: bool
) -> None:
    w, h = size
    th = load_theme(theme)
    for name in available_glyphs():
        g = draw_glyph(name, w, h, th, dims=_dims(n, unknown))
        box = g.bbox()
        assert box is not None, name
        tol = 1.0
        assert box.x >= -tol and box.y >= -tol, (name, box)
        assert box.x2 <= w + tol and box.y2 <= h + tol, (name, box)
        for t in _texts(g):
            assert t.size >= 11, (name, t.plain)


def test_descriptions_exist() -> None:
    glyphs = available_glyphs()
    for name in (
        "box", "tensor", "matrix", "table", "map", "raster", "curve", "damage",
        "series", "dist", "file", "code", "scalar",
    ):  # fmt: skip
        assert name in glyphs
    assert all(text.strip() for text in glyphs.values())


@pytest.mark.parametrize(
    ("name", "params"),
    [
        ("tensor", {"introduced": ("quantile",)}),
        ("matrix", {"normalization": "per_source"}),
        ("map", {"overlay": True}),
        ("curve", {"shape": "poly"}),
        ("series", {"pulse": True}),
        ("dist", {"quantiles": 5}),
        ("file", {"label": "ZARR"}),
    ],
)
@pytest.mark.parametrize("size", SIZES)
def test_glyph_parameters_stay_inside(
    name: str, params: dict[str, object], size: tuple[float, float]
) -> None:
    g = draw_glyph(name, *size, load_theme(), dims=_dims(3), **params)
    box = g.bbox()
    assert box is not None
    assert box.x >= -1 and box.y >= -1 and box.x2 <= size[0] + 1 and box.y2 <= size[1] + 1


@pytest.mark.parametrize("n", [3, 5, 9])
@pytest.mark.parametrize("size", SIZES)
def test_tensor_depth_rule(n: int, size: tuple[float, float]) -> None:
    dims = tuple(Dim(f"d{i}", 3, "other") for i in range(n))
    g = draw_glyph("tensor", *size, load_theme(), dims=dims)
    outlines = [r for r in _rects(g) if r.style.stroke == load_theme().colors.ink]
    assert len(outlines) == 4
    face, *behind = reversed(outlines)
    for k, r in enumerate(behind, start=1):
        assert r.x == pytest.approx(face.x + 4 * k)
        assert r.y == pytest.approx(face.y - 4 * k)
    labels = [t.plain for t in _texts(g)]
    assert labels == [f"+{n - 2}"]


@pytest.mark.parametrize("n", [0, 1, 2])
def test_tensor_without_depth(n: int) -> None:
    g = draw_glyph("tensor", 120, 90, load_theme(), dims=_dims(n))
    ink = load_theme().colors.ink
    assert len([r for r in _rects(g) if r.style.stroke == ink]) == 1
    assert _texts(g) == []


def test_tensor_removed_adds_a_ghost() -> None:
    th = load_theme()
    base = draw_glyph("tensor", 120, 90, th, dims=_dims(3))
    ghost = draw_glyph("tensor", 120, 90, th, dims=_dims(3), removed=("batch",))
    assert len(_rects(ghost)) == len(_rects(base)) + 1
    dotted = [r for r in _rects(ghost) if r.style.dash == "1 3"]
    assert len(dotted) == 1
    assert dotted[0].style.fill is None
    back = min(r.y for r in _rects(ghost) if r.style.stroke == th.colors.ink)
    assert dotted[0].y == pytest.approx(back - 4)


def test_tensor_introduced_adds_a_strip() -> None:
    th = load_theme()
    g = draw_glyph("tensor", 120, 90, th, dims=_dims(3), introduced=("quantile",))
    strips = [r for r in _rects(g) if r.h == 4 and r.style.fill == th.role("statistic").color]
    assert len(strips) == 1


def test_unknown_size_gives_dashed_outline() -> None:
    g = draw_glyph("tensor", 120, 90, load_theme(), dims=_dims(3, unknown=True))
    outlines = [r for r in _rects(g) if r.style.stroke == load_theme().colors.ink]
    assert outlines and all(r.style.dash for r in outlines)


def test_matrix_normalizations_differ() -> None:
    th = load_theme()
    dims = _dims(2)
    src = draw_glyph("matrix", 120, 90, th, dims=dims, normalization="per_source")
    dst = draw_glyph("matrix", 120, 90, th, dims=dims, normalization="per_destination")
    none = draw_glyph("matrix", 120, 90, th, dims=dims)
    assert src.children != dst.children
    assert src.children != none.children


@pytest.mark.parametrize("theme", THEMES)
def test_drawing_is_deterministic(theme: str) -> None:
    th = load_theme(theme)
    for name in available_glyphs():
        a = draw_glyph(name, 120, 90, th, dims=_dims(3))
        b = draw_glyph(name, 120, 90, th, dims=_dims(3))
        assert a.children == b.children, name


# custom glyphs ----------------------------------------------------------------------------

BENIGN = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 20 10">
<g transform="translate(1, 1)" stroke="ink" fill="none">
<rect x="0" y="0" width="8" height="8" rx="1" fill="#ff0000"/>
<circle cx="14" cy="4" r="3" stroke-width="1.5"/>
<ellipse cx="10" cy="5" rx="2" ry="1"/>
<line x1="0" y1="9" x2="18" y2="9" stroke="muted" stroke-dasharray="2 2"/>
<polyline points="0,0 4,4 8,0"/>
<polygon points="0,0 4,4 8,0" fill="card"/>
<path d="M0 0 L5 5 C1 1 2 2 3 3 Z"/>
</g></svg>"""


def test_benign_icon_survives() -> None:
    view, items = sanitize_svg(BENIGN)
    assert (view.w, view.h) == (20, 10)
    group = items[0]
    assert isinstance(group, Group) and (group.dx, group.dy) == (1, 1)
    assert len(group.children) == 7
    scene = Scene(theme=load_theme(), width=60, height=40, title="t", desc="d")
    vp = Viewport(x=0, y=0, w=40, h=20, view=view)
    vp.children.extend(items)
    scene.add(vp)
    check_svg(to_svg(scene))


HOSTILE = [
    '<svg viewBox="0 0 1 1"><script>alert(1)</script><rect width="1" height="1"/></svg>',
    '<svg viewBox="0 0 1 1"><rect width="1" height="1" onclick="alert(1)" onload="x()"/></svg>',
    '<svg xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 1 1">'
    '<a href="javascript:alert(1)"><rect width="1" height="1" href="http://e.com"'
    ' xlink:href="http://e.com"/></a></svg>',
    '<svg viewBox="0 0 1 1"><rect width="1" height="1" fill="url(http://e.com/x#f)"'
    ' stroke="url(#a)"/></svg>',
    '<svg viewBox="0 0 1 1"><foreignObject><div>x</div></foreignObject>'
    '<image href="http://e.com/a.png"/><use href="#a"/><style>*{fill:red}</style>'
    '<text x="0" y="1">hi</text>'
    '<rect width="1" height="1" style="fill:red" id="a" class="b"/></svg>',
    '<svg viewBox="0 0 1 1"><g><script>x</script><rect width="1" height="1" fill="red"'
    ' data-x="1" onmouseover="1"/></g></svg>',
]


def test_hostile_input_never_reaches_output() -> None:
    forbidden = ("script", "alert", "onclick", "onload", "href", "url(", "foreignObject",
                 "image", "<use", "<style", "<text", "javascript", "http", "id=", "class=",
                 "style=", "onmouseover")  # fmt: skip
    for source in HOSTILE:
        view, items = sanitize_svg(source)
        scene = Scene(theme=load_theme(), width=60, height=40, title="t", desc="d")
        vp = Viewport(x=0, y=0, w=40, h=30, view=view)
        vp.children.extend(items)
        scene.add(vp)
        svg = to_svg(scene)
        check_svg(svg)
        body = svg.split("</desc>", 1)[1]
        for word in forbidden:
            assert word not in body, (word, source)


@pytest.mark.parametrize(
    "source",
    [
        '<!DOCTYPE svg [<!ENTITY x "y">]><svg viewBox="0 0 1 1"/>',
        '<!doctype svg><svg viewBox="0 0 1 1"/>',
        '<!ENTITY a "b"><svg viewBox="0 0 1 1"/>',
        '<svg viewBox="0 0 1 1"><g transform="rotate(45)"><rect width="1" height="1"/></g></svg>',
        '<svg viewBox="0 0 1 1"><path d="M0 0 L1 1 alert(1)"/></svg>',
        '<svg viewBox="0 0 1 1"><rect width="abc" height="1"/></svg>',
        '<svg viewBox="0 0 1"><rect width="1" height="1"/></svg>',
        "<svg><rect width='1' height='1'/></svg>",
        "<svg viewBox='0 0 1 1'><rect",
        '<html viewBox="0 0 1 1"/>',
    ],
)
def test_unsafe_or_invalid_input_is_rejected(source: str) -> None:
    with pytest.raises(ValueError):
        sanitize_svg(source)


def test_transform_error_names_the_transform() -> None:
    source = '<svg viewBox="0 0 1 1"><g transform="scale(2)"/></svg>'
    with pytest.raises(ValueError, match="scale"):
        sanitize_svg(source)


def test_unknown_colours_and_attributes_are_dropped() -> None:
    source = (
        '<svg width="10" height="10"><rect width="5" height="5" fill="rgb(1,2,3)"'
        ' stroke="expression(1)" stroke-linecap="evil" filter="x"/></svg>'
    )
    view, items = sanitize_svg(source)
    assert (view.w, view.h) == (10, 10)
    rect = items[0]
    assert isinstance(rect, Rect)
    assert rect.style.stroke is None and rect.style.linecap is None


def test_ellipse_becomes_a_path() -> None:
    _, items = sanitize_svg('<svg viewBox="0 0 4 4"><ellipse cx="2" cy="2" rx="2" ry="1"/></svg>')
    assert isinstance(items[0], Path)


def test_registered_custom_glyph_renders_in_a_scene() -> None:
    register_svg_glyph("custom_test_icon", BENIGN, "Synthetic test icon.\nSecond line.")
    assert available_glyphs()["custom_test_icon"] == "Synthetic test icon. Second line."
    th = load_theme("dark")
    scene = Scene(theme=th, width=200, height=120, title="custom", desc="custom glyph")
    scene.glyph("custom_test_icon", 10, 10, 120, 90)
    svg = to_svg(scene)
    check_svg(svg)
    check_scene(scene)
    assert th.colors.ink in svg and th.colors.muted in svg
    assert "<svg" in svg.split("</desc>", 1)[1]


def test_custom_glyph_needs_valid_input() -> None:
    with pytest.raises(ValueError):
        register_svg_glyph("custom_bad", "<!DOCTYPE x><svg/>", "bad")
    with pytest.raises(ValueError):
        register_svg_glyph("custom_empty", BENIGN, "  ")


# sheet ------------------------------------------------------------------------------------


@pytest.mark.parametrize("theme", THEMES)
def test_glyph_sheet(theme: str) -> None:
    scene = glyph_sheet(theme)
    check_scene(scene)
    svg = to_svg(scene)
    check_svg(svg)
    for name in available_glyphs():
        assert f">{name}<" in svg
    assert "Schematic" in svg


def test_glyph_sheet_columns() -> None:
    narrow, wide = glyph_sheet(columns=2), glyph_sheet(columns=6)
    assert narrow.width < wide.width
    assert narrow.height > wide.height
