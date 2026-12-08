"""Scene primitives and the SVG backend: safety, ids and determinism."""

from __future__ import annotations

import xml.etree.ElementTree as ET

import pytest

from okasa.backends.svg import fmt, to_svg
from okasa.glyphs import available_glyphs, draw_glyph, expand_glyphs
from okasa.scene import Box, Scene, Span, text_width, wrap
from okasa.scene.parts import dim_chips, legend, op_symbol, status_mark
from okasa.semantics import Dim
from okasa.testing import check_scene, check_svg, text_overlaps
from okasa.themes import load_theme


def sample_scene(title: str = "Sample") -> Scene:
    theme = load_theme("light")
    scene = Scene(theme=theme, title=title, desc="A hand-built scene")
    node = scene.group(node="x", role="node", id="x", title="Node x")
    node.rect(20, 20, 120, 60, fill=theme.colors.card, stroke=theme.colors.ink, rx=2)
    node.text(30, 45, "leaves", size=12, fill=theme.colors.ink, weight=600)
    node.glyph(
        "tensor", 150, 20, 64, 48, dims=(Dim("region", 25, "spatial"), Dim("year", None, "time"))
    )
    scene.text(20, 110, [Span("region", fill="#037A8D", weight=600), Span(" × year")], size=11)
    scene.path("M20,130 C60,130 60,160 100,160", stroke=theme.colors.edge)
    scene.arrow(100, 160, 160, 160, stroke=theme.colors.edge)
    scene.circle(200, 150, 10, fill=theme.colors.card, stroke=theme.colors.ink)
    scene.polygon([(220, 140), (240, 140), (230, 160)], fill=theme.colors.grid)
    return scene.fit()


def test_fmt_is_stable() -> None:
    assert [fmt(v) for v in (1, 1.0, 1.5, 1.234, -0.001, 1e-9, 12.345)] == [
        "1", "1", "1.5", "1.23", "0", "0", "12.35",
    ]  # fmt: skip


def test_svg_is_valid_and_safe() -> None:
    root = check_svg(to_svg(sample_scene()))
    assert root.get("role") == "img"
    assert root.get("aria-labelledby", "").count("-") == 2
    node = root.find(".//{http://www.w3.org/2000/svg}g[@data-node='x']")
    assert node is not None and node.get("class") == "dn-node"


def test_svg_is_deterministic() -> None:
    assert to_svg(sample_scene()) == to_svg(sample_scene())
    assert to_svg(sample_scene()).encode() == to_svg(sample_scene()).encode()


def test_two_figures_share_no_ids() -> None:
    first = check_svg(to_svg(sample_scene("First")))
    second = check_svg(to_svg(sample_scene("Second")))
    ids_a = {el.get("id") for el in first.iter() if el.get("id")}
    ids_b = {el.get("id") for el in second.iter() if el.get("id")}
    assert ids_a and ids_b and not ids_a & ids_b
    page = f"<html>{to_svg(sample_scene('First'))}{to_svg(sample_scene('Second'))}</html>"
    all_ids = [el.get("id") for el in ET.fromstring(page).iter() if el.get("id")]
    assert len(all_ids) == len(set(all_ids))


def test_id_prefix_can_be_set_and_repeated_ids_are_made_unique() -> None:
    scene = sample_scene()
    scene.group(id="x")
    svg = to_svg(scene, id_prefix="fig1")
    root = check_svg(svg)
    ids = sorted(el.get("id") for el in root.iter() if el.get("id"))
    assert ids == ["fig1-desc", "fig1-title", "fig1-x", "fig1-x-2"]


def test_text_is_escaped() -> None:
    scene = Scene(title='<script>alert("x")</script>', desc="a & b")
    g = scene.group(node='n"<>&', title="<b>")
    g.text(10, 20, '</text><script>alert(1)</script> & "quoted"', size=12)
    g.text(10, 40, [Span("<tspan>&")], size=12)
    svg = to_svg(scene.fit())
    root = check_svg(svg)
    assert "<script" not in svg
    texts = [el.text for el in root.iter("{http://www.w3.org/2000/svg}text")]
    assert texts[0] == '</text><script>alert(1)</script> & "quoted"'
    assert root.find("{http://www.w3.org/2000/svg}title").text == '<script>alert("x")</script>'


def test_check_svg_rejects_unsafe_markup() -> None:
    head = (
        '<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10">'
        "<title>t</title><desc>d</desc>"
    )
    for bad in (
        "<script>1</script>",
        '<rect onclick="x()"/>',
        '<image href="https://example.org/a.png"/>',
        '<rect id="a"/><rect id="a"/>',
        '<rect fill="url(//example.org/x)"/>',
    ):
        with pytest.raises(AssertionError):
            check_svg(f"{head}{bad}</svg>")
    check_svg(f"{head}<rect/></svg>")


def test_check_scene_enforces_the_minimum_text_size_and_the_canvas() -> None:
    check_scene(sample_scene())
    small = Scene(title="t")
    small.text(10, 20, "tiny", size=9)
    with pytest.raises(AssertionError, match="below the minimum"):
        check_scene(small.fit())
    outside = Scene(title="t", width=50, height=50)
    outside.text(40, 20, "this text leaves the canvas", size=12)
    with pytest.raises(AssertionError, match="leaves the canvas"):
        check_scene(outside)
    with pytest.raises(AssertionError, match="wider than the target"):
        check_scene(sample_scene(), max_width=100)


def test_text_measurement_and_wrapping() -> None:
    assert text_width("", 12) == 0
    assert text_width("abc", 10, "mono") == pytest.approx(18.06)
    assert text_width("WWW", 12) > text_width("iii", 12)
    assert text_width("abc", 12, weight=700) > text_width("abc", 12)
    lines = wrap("one two three four five six seven", 60, 11)
    assert len(lines) > 1 and all(text_width(line, 11) <= 60 for line in lines)
    short = wrap("one two three four five six seven", 60, 11, max_lines=2)
    assert len(short) == 2 and short[-1].endswith("…")
    assert wrap("", 60, 11) == []


def test_boxes_and_overlaps() -> None:
    a, b = Box(0, 0, 10, 10), Box(5, 5, 10, 10)
    assert a.overlaps(b) and not a.overlaps(Box(20, 0, 5, 5))
    assert a.union(b) == Box(0, 0, 15, 15)
    scene = Scene(title="t")
    scene.text(10, 20, "first label", size=12)
    scene.text(12, 21, "second label", size=12)
    scene.text(10, 80, "far away", size=12)
    assert text_overlaps(scene.fit()) == [("first label", "second label")]


def test_glyphs_expand_and_fall_back() -> None:
    assert {"box", "tensor", "matrix", "table"} <= set(available_glyphs())
    theme = load_theme("light")
    group = draw_glyph("no-such-glyph", 40, 30, theme)
    assert group.children  # falls back to the plain box
    scene = sample_scene()
    expanded = expand_glyphs(scene)
    kinds = {type(item).__name__ for item, _, _ in expanded.walk()}
    assert "Glyph" not in kinds
    assert "Glyph" in {type(item).__name__ for item, _, _ in scene.walk()}  # original untouched


@pytest.mark.parametrize("theme_name", ["light", "print", "dark"])
def test_parts_render_in_every_theme(theme_name: str) -> None:
    theme = load_theme(theme_name)
    dims = [
        Dim("hierid", 24378, "spatial"),
        Dim("year", None, "time"),
        Dim("batch", 15, "ensemble"),
    ]
    scene = Scene(theme=theme, title="Parts")
    y = dim_chips(scene, 20, 30, dims, theme, max_width=160)
    assert y > 50  # wrapped to more than one row
    op_symbol(scene, 40, y + 30, "Σ", theme)
    op_symbol(scene, 100, y + 30, "Σδ", theme, selected=True)
    for i, status in enumerate(("ok", "warn", "fail", "unknown")):
        status_mark(scene, 160 + i * 24, y + 30, status, theme)
    legend(scene, 20, y + 80, dims, theme, 400, marks=("data", "op", "one_of", "unknown", "status"))
    svg = to_svg(scene.fit())
    check_svg(svg)
    check_scene(scene)
    assert "24,378" in svg and "year ?" in svg  # unknown stays a question mark


def test_viewport_scales_its_own_coordinates() -> None:
    from okasa.scene import Viewport

    scene = Scene(title="Viewport")
    port = Viewport(x=10, y=10, w=50, h=50, view=Box(0, 0, 1000, 1000))
    port.rect(0, 0, 1000, 1000, fill="#cccccc")
    port.path("M0,0 L1000,1000", stroke="#000000")
    scene.add(port)
    assert scene.fit().width == 84  # the box counts, not the inner coordinates
    root = check_svg(to_svg(scene))
    inner = root.find("{http://www.w3.org/2000/svg}svg")
    assert inner is not None and inner.get("viewBox") == "0 0 1000 1000"


def test_characters_that_xml_forbids_are_replaced() -> None:
    scene = Scene(title="control \x0b title", desc="nul \x00 here")
    g = scene.group(node="a\x01b", title="tip\x1f")
    g.text(10, 20, "vertical\x0btab and ￾", size=12)
    svg = to_svg(scene.fit())
    root = check_svg(svg)  # parses: no forbidden character is left
    assert "\x0b" not in svg and "\x00" not in svg and "￾" not in svg
    assert root.find("{http://www.w3.org/2000/svg}title").text == "control � title"
