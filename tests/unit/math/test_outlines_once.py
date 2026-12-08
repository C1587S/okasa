"""Each glyph outline is stored once per figure and placed with ``<use>``."""

from __future__ import annotations

import re
import struct
import xml.etree.ElementTree as ET
import zlib
from dataclasses import replace

import pytest

from okasa.backends.excalidraw import to_excalidraw
from okasa.backends.svg import to_svg
from okasa.math import metrics, parse, to_items, typeset
from okasa.scene import Group, Scene
from okasa.scene.notation import draw_formula, setting
from okasa.scene.primitives import Item, Outline, Path, Style, Viewport
from okasa.testing import check_svg
from okasa.themes import load_theme
from okasa.view.art import bake, notation_art, store

NS = "{http://www.w3.org/2000/svg}"
SOURCE = r"y_{a,t} = \sum_r W_{r,a}\, x_{r,t}"


def scene_of(*items: Item, title: str = "Outlines (synthetic)") -> Scene:
    scene = Scene(theme=load_theme("paper"), width=320, height=80, title=title, desc="synthetic")
    scene.children.extend(items)
    return scene


def formula_scene(source: str = SOURCE, fill: str = "#1F2D3D") -> Scene:
    scene = scene_of()
    draw_formula(scene, setting(source, 14.0), 10.0, 40.0, fill=fill)
    return scene


def expanded(items: list[Item]) -> list[Item]:
    """The same items with every outline drawn as its placed path."""
    out: list[Item] = []
    for item in items:
        if isinstance(item, Outline):
            out.append(item.to_path())
        elif isinstance(item, Group):
            out.append(replace(item, children=expanded(item.children)))
        else:
            out.append(item)
    return out


# ------------------------------------------------------------------ the scene item


@pytest.mark.parametrize(
    ("x", "y", "size"),
    [(0.0, 0.0, 16.0), (40.13, 60.07, 11.0), (-7.5, 3.333, 9.8), (512.0, 9.0, 23.4)],
)
def test_box_is_the_box_of_the_placed_path_for_every_outline(
    x: float, y: float, size: float
) -> None:
    k = size / metrics.table().units_per_em
    for cp in sorted(metrics.table().glyphs):
        item = Outline(cp, x, y, k, Style(fill="currentColor"))
        assert item.bbox() == item.to_path().bbox(), hex(cp)


def test_outline_is_the_table_path_in_font_units() -> None:
    item = Outline(0x1D465, 3.0, 4.0, 0.016)
    assert item.outline().startswith("M") and set(re.findall(r"[A-Za-z]", item.outline())) <= set(
        "MLQCZ"
    )
    assert re.findall(r"-?\d+(?:\.\d+)?", item.outline()) == [
        t for t in metrics.glyph(0x1D465).outline if not t.isalpha()
    ]
    unit = Outline(0x1D465, 0.0, 0.0, 1.0).to_path()
    assert unit.d == item.outline()  # placed at the origin with scale 1: the stored path


def test_items_see_an_outline_as_they_saw_the_path() -> None:
    scene = formula_scene()
    old = scene_of(*expanded(scene.children))
    assert scene.bbox() == old.bbox()
    for a, b in zip(scene.walk(), old.walk(), strict=True):
        assert a[0].bbox() == b[0].bbox() and a[1:] == b[1:]
        if isinstance(a[0], Outline):
            assert isinstance(b[0], Path) and a[0].style == b[0].style
    assert scene.fit().width == old.fit().width and scene.height == old.height


def test_an_unknown_code_point_fails_with_the_subset_error() -> None:
    with pytest.raises(Exception, match="not in the glyph subset"):
        Outline(0x1F600, 0, 0, 0.01).bbox()


# ------------------------------------------------------------------ SVG


def test_each_outline_is_stored_once_in_one_defs() -> None:
    svg = to_svg(formula_scene())
    root = check_svg(svg)
    (defs,) = root.findall(f"{NS}defs")
    assert list(root).index(defs) == 2  # after title and desc, before the canvas
    stored = [p.get("id") for p in defs]
    prefix = re.search(r'id="(dn[0-9a-f]{8})-title"', svg)
    assert prefix
    box = typeset(parse(SOURCE), size=14.0)
    codes = sorted({g.cp for g in box.glyphs})
    assert stored == [f"{prefix.group(1)}g{cp:x}" for cp in codes]  # a stable order
    uses = list(root.iter(f"{NS}use"))
    assert len(uses) == len(box.glyphs) > len(stored)
    for use, glyph in zip(uses, box.glyphs, strict=True):
        assert use.get("href") == f"#{prefix.group(1)}g{glyph.cp:x}"
    assert "xlink" not in svg  # href only, no namespace declaration


def test_use_numbers_are_rounded() -> None:
    svg = to_svg(formula_scene())
    places = re.findall(r'<use [^>]*transform="translate\(([^ ]+) ([^)]+)\) scale\(([^)]+)\)"', svg)
    assert places
    for x, y, s in places:
        for number in (x, y):
            assert "." not in number or len(number.split(".")[1]) <= 2
        assert len(s.replace("0.", "").lstrip("0").replace(".", "")) <= 5  # significant digits
        assert "e" not in s


def test_the_group_paints_and_no_use_carries_a_fill() -> None:
    svg = to_svg(formula_scene())
    root = ET.fromstring(svg)
    (group,) = [g for g in root.iter(f"{NS}g") if g.get("class") == "dn-math"]
    assert group.get("color") == "#1F2D3D" and group.get("fill") == "currentColor"
    assert group.get("role") == "img" and group.get("aria-label") == SOURCE
    assert group.findtext(f"{NS}title") == SOURCE
    assert all(u.get("fill") is None for u in root.iter(f"{NS}use"))
    stored = root.find(f"{NS}defs")
    assert stored is not None and len(stored) > 0
    assert all(p.get("fill") is None for p in stored)


def test_a_tracked_glyph_carries_its_own_fill() -> None:
    box = typeset(parse(r"W_{r,a}\,x"), size=14.0)
    items = to_items(
        box, 4, 30, fill="currentColor", underline={"a": "#7B3FF2"}, tracked_fill="#222"
    )
    root = ET.fromstring(to_svg(scene_of(*items)))
    fills = [u.get("fill") for u in root.iter(f"{NS}use")]
    assert fills.count("#222") == 1 and fills.count(None) == len(fills) - 1
    (group,) = list(root.iter(f"{NS}g"))
    assert group.get("fill") == "currentColor"


def test_a_tracked_glyph_in_a_muted_group_sits_in_a_nested_colour_group() -> None:
    from okasa.faces.notation import draw_math, math_piece

    theme = load_theme("paper")
    scene = scene_of()
    holder = scene.group()
    piece = math_piece(r"x_{r,a}", 14.0, colour="muted")
    draw_math(holder, piece, 4, 30, theme, tags={"a": 1})
    svg = to_svg(scene)
    tracked = re.search(
        r'<g class="dn-tracked" color="([^"]+)" fill="currentColor">\s*<use [^>]*/>', svg
    )
    assert tracked and tracked.group(1) == theme.colors.ink
    baked = bake(svg)
    assert f'class="dn-tracked" color="{theme.colors.ink}" fill="{theme.colors.ink}"' in baked
    outer = re.search(r'class="dn-math" color="([^"]+)" fill="([^"]+)"', baked)
    assert outer and outer.group(1) == outer.group(2) == theme.colors.muted
    check_svg(svg)


def test_outlines_outside_a_group_and_stroked_outlines() -> None:
    plain = Outline(0x3D, 10, 20, 0.014, Style(fill="#123456"))
    stroked = Outline(0x3D, 30, 20, 0.014, Style(fill=None, stroke="#654321", stroke_width=1.5))
    svg = to_svg(scene_of(plain, stroked))
    assert re.search(r'<use href="#dn[0-9a-f]{8}g3d" transform="[^"]+" fill="#123456"/>', svg)
    assert (
        f'<path d="{stroked.to_path().d}" fill="none" stroke="#654321"' in svg
    )  # no scaled stroke
    assert svg.count("<use ") == 1 and svg.count("<defs>") == 1
    inside = Viewport(x=0, y=0, w=50, h=50, children=[plain])
    assert 'fill="#123456"/>' in to_svg(scene_of(inside))
    check_svg(to_svg(scene_of(inside)))


def test_svg_is_deterministic_and_two_figures_share_no_id() -> None:
    first = to_svg(formula_scene())
    assert first == to_svg(formula_scene())
    other = to_svg(formula_scene(r"x \in \mathbb{R}^{r}"))
    ids = [set(re.findall(r'\sid="([^"]+)"', svg)) for svg in (first, other)]
    assert ids[0] and ids[1] and not ids[0] & ids[1]
    named = to_svg(formula_scene(), id_prefix="fig1")
    assert 'id="fig1g3d"' in named and 'href="#fig1g3d"' in named


def test_a_figure_without_notation_has_no_defs() -> None:
    scene = scene_of()
    scene.rect(1, 1, 10, 10, fill="#000000")
    assert "<defs>" not in to_svg(scene) and "<use" not in to_svg(scene)


def test_the_figure_is_smaller_than_one_path_per_glyph() -> None:
    scene = formula_scene(r"x_{a} + x_{b} + x_{c} + x_{d} + x_{e} + x_{f} = y")
    now = len(to_svg(scene))
    before = len(to_svg(scene_of(*expanded(scene.children))))
    assert now < 0.6 * before


# ------------------------------------------------------------------ check_svg


def doc(body: str) -> str:
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"><title>t</title>'
        f'<desc>d</desc><defs><path id="pg3d" d="M0 0L5 0Z"/></defs>{body}</svg>'
    )


def test_check_svg_accepts_a_local_use() -> None:
    check_svg(doc('<use href="#pg3d" transform="translate(1 2) scale(0.01)"/>'))


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ('<use href="https://example.org/a.svg#pg3d"/>', "not href="),
        ('<use href="data:image/svg+xml;base64,AAAA#pg3d"/>', "not href="),
        ('<use href="#nope"/>', "No such <path>"),
        ("<use/>", "not href=None"),
        ('<rect id="box" width="1" height="1"/><use href="#box"/>', "No such <path>"),
        ('<path id="loose" d="M0 0Z"/><use href="#loose"/>', "No such <path>"),
    ],
)
def test_check_svg_refuses_any_other_use(body: str, message: str) -> None:
    with pytest.raises(AssertionError, match=re.escape(message)) as info:
        check_svg(doc(body))
    assert "names a <path> inside <defs> of the same figure" in str(info.value)


def test_check_svg_refuses_xlink_and_a_use_inside_defs() -> None:
    xlink = doc('<use xmlns:xlink="http://www.w3.org/1999/xlink" xlink:href="#pg3d"/>')
    with pytest.raises(AssertionError, match="xlink:href is not allowed"):
        check_svg(xlink)
    nested = doc("").replace("</defs>", '<use href="#pg3d"/></defs>')
    with pytest.raises(AssertionError, match="<use> inside <defs> is not allowed"):
        check_svg(nested)


# ------------------------------------------------------------------ view art


def test_store_rewrites_each_href_with_its_target() -> None:
    assets: dict[str, str] = {}
    art, _ = notation_art(SOURCE, assets)
    svg = assets[art.assets["*"]]
    key = art.assets["*"]
    ids = re.findall(r'\sid="([^"]+)"', svg)
    hrefs = re.findall(r'href="#([^"]+)"', svg)
    assert ids and hrefs and set(hrefs) <= set(ids)
    assert all(i.startswith(f"a{key}g") for i in ids)
    assert 'id="x' not in svg and 'href="#x' not in svg
    table: dict[str, str] = {}  # a data attribute that starts like the prefix is not an id
    key = store('<svg><g data-id="x-1" id="x-1"/></svg>', table)
    assert table[key] == f'<svg><g data-id="x-1" id="a{key}-1"/></svg>'


def test_bake_follows_the_nesting_of_groups() -> None:
    svg = (
        '<svg><g color="#111111" fill="currentColor"><use href="#a"/>'
        '<g color="#222222" fill="currentColor"><use href="#a"/></g>'
        '<rect fill="currentColor"/></g><rect fill="currentColor"/>'
        "<title>fill=&quot;currentColor&quot;</title></svg>"
    )
    out = bake(svg)
    assert out.count('fill="#111111"') == 2 and out.count('fill="#222222"') == 1
    assert out.endswith(
        '<rect fill="currentColor"/><title>fill=&quot;currentColor&quot;</title></svg>'
    )
    assert bake('<svg><g fill="currentColor"><use href="#a"/></g></svg>') == (
        '<svg><g fill="currentColor"><use href="#a"/></g></svg>'
    )  # notation for every theme stays on currentColor


def test_art_for_one_theme_never_depends_on_color() -> None:
    import okasa as dt
    from okasa.view.art import glyph_art

    flow = dt.Flow("Disc (synthetic)", id="disc")
    a = flow.data("a", dims=["x"])
    flow.op("s", [a], reduce="x", symbol=r"\sum_x", id="s")
    assets: dict[str, str] = {}
    art = glyph_art(flow.model().node("s"), {"dark": load_theme("dark")}, assets)
    assert art is not None
    svg = assets[art.assets["dark"]]
    assert "<use " in svg and "currentColor" not in svg
    assert f'fill="{load_theme("dark").colors.ink}"' in svg


# ------------------------------------------------------------------ other backends


def test_excalidraw_draws_the_placed_path() -> None:
    scene = formula_scene()
    now = to_excalidraw(scene)["elements"]
    before = to_excalidraw(scene_of(*expanded(scene.children)))["elements"]
    assert now == before and now


def _pixels(png: bytes) -> tuple[int, int, bytes]:
    """Decode an 8-bit RGBA or RGB PNG without interlace into raw rows."""
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    pos, data = 8, b""
    width = height = channels = 0
    while pos < len(png):
        (size,) = struct.unpack(">I", png[pos : pos + 4])
        kind, body = png[pos + 4 : pos + 8], png[pos + 8 : pos + 8 + size]
        if kind == b"IHDR":
            width, height, depth, colour = struct.unpack(">IIBB", body[:10])
            assert depth == 8 and colour in (2, 6) and body[12] == 0
            channels = 4 if colour == 6 else 3
        elif kind == b"IDAT":
            data += body
        pos += 12 + size
    raw = zlib.decompress(data)
    stride = width * channels
    out = bytearray()
    prev = bytearray(stride)
    for row in range(height):
        kind, line = (
            raw[row * (stride + 1)],
            bytearray(raw[row * (stride + 1) + 1 : (row + 1) * (stride + 1)]),
        )
        for i in range(stride):
            left = line[i - channels] if i >= channels else 0
            up, corner = prev[i], prev[i - channels] if i >= channels else 0
            if kind == 1:
                line[i] = (line[i] + left) & 255
            elif kind == 2:
                line[i] = (line[i] + up) & 255
            elif kind == 3:
                line[i] = (line[i] + (left + up) // 2) & 255
            elif kind == 4:
                p = left + up - corner
                pa, pb, pc = abs(p - left), abs(p - up), abs(p - corner)
                line[i] = (
                    line[i] + (left if pa <= pb and pa <= pc else up if pb <= pc else corner)
                ) & 255
        out += line
        prev = line
    return width, height, bytes(out)


def test_png_draws_every_glyph_as_the_placed_paths_did() -> None:
    pytest.importorskip("resvg_py", reason="needs the export extra")
    from okasa.backends.raster import svg_to_png

    scene = formula_scene()
    now = _pixels(svg_to_png(to_svg(scene), scale=2.0))
    before = _pixels(svg_to_png(to_svg(scene_of(*expanded(scene.children))), scale=2.0))
    blank = _pixels(svg_to_png(to_svg(scene_of()), scale=2.0))
    assert now[:2] == before[:2]
    diff = [abs(a - b) for a, b in zip(now[2], before[2], strict=True)]
    assert max(diff) < 80 and sum(d > 25 for d in diff) < 40  # equal up to rounding
    assert sum(a != b for a, b in zip(now[2], blank[2], strict=True)) > 2000  # glyphs are drawn


def test_pdf_draws_every_glyph() -> None:
    pytest.importorskip("typst", reason="needs the export extra")
    from okasa.backends.raster import svg_to_pdf

    def fills(pdf: bytes) -> int:
        count = 0
        for stream in re.findall(rb"stream\r?\n(.*?)\r?\nendstream", pdf, re.S):
            try:
                text = zlib.decompress(stream)
            except zlib.error:
                continue
            count += len(re.findall(rb"(?:^|\s)f\*?(?:\s|$)", text))
        return count

    scene = formula_scene()
    now = fills(svg_to_pdf(to_svg(scene)))
    before = fills(svg_to_pdf(to_svg(scene_of(*expanded(scene.children)))))
    glyphs = len(typeset(parse(SOURCE), size=14.0).glyphs)
    assert now == before and now >= glyphs
