"""Drawings of the view: safe by construction, small, deterministic, readable."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET

import pytest

import okasa as dt
from okasa.themes import load_theme
from okasa.view import ViewPayload
from okasa.view.art import glyph_art, notation_art, transform_art

SVG_NS = "http://www.w3.org/2000/svg"
LIGHT, DARK = load_theme("light"), load_theme("dark")
THEMES = {"paper": LIGHT, "dark": DARK}


def payload_of(doc: dt.Flow | dt.VariantSet) -> ViewPayload:
    return ViewPayload.model_validate(doc.view_payload())


def notation_keys(payload: ViewPayload) -> set[str]:
    """Keys of the assets that paint with ``currentColor`` and suit every theme."""
    arts = [n.notation for n in payload.nodes] + [e.notation for e in payload.edges]
    arts += [line.art for n in payload.nodes for line in n.needs]
    return {a.assets["*"] for a in arts if a is not None}


def local_uses(svg: str) -> list[tuple[str, str]]:
    """Each ``<use>`` of an asset as (href, tag of its target). The target is in the same asset."""
    root = ET.fromstring(svg)
    ns = f"{{{SVG_NS}}}"
    stored = {p.get("id"): p.tag for d in root.iter(f"{ns}defs") for p in d}
    return [
        (str(u.get("href")), stored.get(str(u.get("href"))[1:], "")) for u in root.iter(f"{ns}use")
    ]


def test_assets_are_safe(example: dt.Flow | dt.VariantSet) -> None:
    for key, svg in payload_of(example).assets.items():
        lowered = svg.lower()
        assert "<script" not in lowered, key
        assert not re.search(r"\son\w+\s*=", lowered), key
        for banned in ("xlink", "foreignobject", "<image", "<style", "<!", "<?xml"):
            assert banned not in lowered, (key, banned)
        # the one reference: a <use> that places a <path> of the asset's own <defs>
        uses = local_uses(svg)
        assert lowered.count("href=") == lowered.count("<use ") == len(uses), key
        for href, target in uses:
            assert href.startswith("#") and target == f"{{{SVG_NS}}}path", (key, href)
        urls = re.findall(r"https?://[^\s\"'<>]+", svg)
        assert set(urls) <= {SVG_NS}, (key, urls)
        assert "javascript:" not in lowered and "url(" not in lowered


def icon_keys(payload: ViewPayload) -> set[str]:
    """Keys of the icon assets: normalized pack icons on a 24 grid."""
    return {key for n in payload.nodes if n.icon is not None for key in n.icon.art.values()}


def test_assets_are_complete_clean_svg_elements(example: dt.Flow | dt.VariantSet) -> None:
    payload = payload_of(example)
    notation = notation_keys(payload)
    icons = icon_keys(payload)
    for key, svg in payload.assets.items():
        root = ET.fromstring(svg)
        assert root.tag == f"{{{SVG_NS}}}svg"
        if key in icons:  # one tone, sized by the viewer
            assert svg.startswith('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"')
            assert set(re.findall(r'(?:fill|stroke)="([^"]*)"', svg)) <= {"none", "currentColor"}
            continue
        assert re.fullmatch(
            r'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 [\d.]+ [\d.]+" '
            r'width="[\d.]+" height="[\d.]+">.*</svg>',
            svg,
            re.S,
        ), key
        w, h = (float(root.attrib[k]) for k in ("width", "height"))
        assert root.attrib["viewBox"] == f"0 0 {root.attrib['width']} {root.attrib['height']}"
        assert not svg.split(">", 1)[1].startswith("<rect width=")  # transparent background
        assert "<desc" not in svg
        if key in notation:  # one formula group, titled with its source
            assert svg.count("<title>") == 1 and w > 0 and 0 < h <= 80
        else:  # an operation disc holds its symbol as one titled formula group, nothing else
            assert svg.count("<title") == svg.count('role="img"'), key
            assert 0 < w <= 260 and 0 < h <= 400


def test_ids_never_collide_between_assets(example: dt.Flow | dt.VariantSet) -> None:
    seen: dict[str, str] = {}
    uses = 0
    for key, svg in payload_of(example).assets.items():
        own = re.findall(r'\sid="([^"]*)"', svg)
        for ident in own:
            assert ident not in seen, (ident, key, seen[ident])
            # a group is a<key>-<name>, an outline a<key>g<code point hex>
            assert re.fullmatch(rf"a{key}(-.+|g[0-9a-f]+)", ident), (key, ident)
            seen[ident] = key
        for href, _ in local_uses(svg):  # rewritten with its target, so it stays in its asset
            assert href[1:] in own and href.startswith(f"#a{key}g"), (key, href)
            uses += 1
    assert uses > 0, "the examples place outlines with <use>"


def test_equal_drawings_are_stored_once() -> None:
    flow = dt.Flow("Twins (synthetic)", id="twins")
    a = flow.data("a", dims=["x", "y"])
    b = flow.data("b", dims=["x", "y"])
    c = flow.data("c", dims=["x"])
    flow.op("f", [a], symbol="f")
    flow.op("g", [b], symbol="f")
    model = flow.model()
    assets: dict[str, str] = {}
    first = glyph_art(model.node(a), THEMES, assets)
    second = glyph_art(model.node(b), THEMES, assets)
    other = glyph_art(model.node(c), THEMES, assets)
    assert first == second and first != other
    assert first is not None and first.assets["paper"] != first.assets["dark"]
    assert set(first.assets) == {"paper", "dark"}
    assert len(assets) == 4
    op1 = glyph_art(model.node("f"), THEMES, assets)
    op2 = glyph_art(model.node("g"), THEMES, assets)
    assert op1 == op2 and op1 is not None and op1.name == "op"
    assert len(assets) == 6
    assert all(re.fullmatch(r"[0-9a-f]{12}", k) for k in assets)


def test_art_is_drawn_once_per_carried_theme() -> None:
    flow = dt.Flow("Themes (synthetic)", id="themes")
    flow.data("a", dims=["x", "y"])
    model = flow.model()
    themes = {name: load_theme(name) for name in ("paper", "schema", "terminal-tui")}
    assets: dict[str, str] = {}
    art = glyph_art(model.node("a"), themes, assets)
    assert art is not None and list(art.assets) == ["paper", "schema", "terminal-tui"]
    assert len(set(art.assets.values())) == len(assets)  # schema and paper differ in tokens


def test_glyph_art_by_kind() -> None:
    flow = dt.Flow("Kinds (synthetic)", id="kinds")
    d = flow.data("d", dims=["x"], glyph="matrix")
    o = flow.op("o", [d], reduce="x", symbol="Σ")
    e = flow.external("e", [o])
    model = flow.model()
    assets: dict[str, str] = {}
    data_art = glyph_art(model.node(d), THEMES, assets)
    op_art = glyph_art(model.node(o), THEMES, assets)
    ext_art = glyph_art(model.node(e), THEMES, assets)
    assert data_art and data_art.name == "matrix"
    assert op_art and "Σ" in assets[op_art.assets["paper"]]
    assert ext_art and ext_art.name == "external"
    assert "external" in assets[ext_art.assets["paper"]]
    assert transform_art(model.node(d), THEMES, assets) is None


def test_a_notation_symbol_is_typeset_in_its_disc() -> None:
    symbol = r"S^{\omega}_{q;\,b,g}\circ\operatorname{mean}_{t\in w}"
    flow = dt.Flow("Discs (synthetic)", id="discs")
    a = flow.data("a", dims=["x", "t"])
    flow.op("statistic", [a], reduce="t", symbol=symbol, id="s")
    flow.op("sum", [a], reduce="t", symbol="Σ", id="p")
    model = flow.model()
    assets: dict[str, str] = {}
    art = glyph_art(model.node("s"), THEMES, assets)
    assert art is not None and art.name == "op" and 0 < art.width <= 260
    svg = assets[art.assets["paper"]]
    assert "<text" not in svg and "<path" in svg, "outline paths, not the source as text"
    assert svg.count(f"<title>{symbol}</title>") == 1
    assert f'fill="{LIGHT.colors.ink}"' in svg and "currentColor" not in svg, "viewer drops color"
    assert svg != assets[art.assets["dark"]]
    plain = glyph_art(model.node("p"), THEMES, assets)
    assert plain is not None and plain.width == 34, "a short symbol keeps the circle"
    disc = assets[plain.assets["paper"]]
    assert disc.count("<title>Σ</title>") == 1 and disc.count("<path") == 1
    assert "currentColor" not in disc


def lane_flow() -> dt.Flow:
    flow = dt.Flow("Lanes (synthetic)", id="lanes")
    x = flow.data("x", dims=["region", "year", "draw"])
    w = flow.data("w", dims=["region", "district"])
    flow.op("contract", [x, w], contract={"region": "district"}, symbol="Σ", id="c")
    flow.op("mean", [x], reduce="draw", introduce=["stat"], symbol="μ", id="m")
    flow.op("noop", [x], symbol="f", id="n")
    return flow


def test_transform_art_draws_one_lane_per_input_dimension() -> None:
    model = lane_flow().model()
    assets: dict[str, str] = {}
    art = transform_art(model.node("m"), THEMES, assets)
    assert art is not None and art.name == "lanes"
    svg = assets[art.assets["paper"]]
    # three input lanes plus one introduced lane, each with a label
    for name in ("region", "year", "draw", "stat"):
        assert f">{name}<" in svg
    assert svg.count("<line") >= 4 + 1  # lanes, one cap, a guide
    assert 200 <= art.width <= 260
    sizes = [float(s) for s in re.findall(r'font-size="([\d.]+)"', svg)]
    assert sizes and min(sizes) >= 11
    assert svg != assets[art.assets["dark"]]
    # a reduced lane stops with a cap at the middle, a new lane starts with a dot
    assert svg.count("<circle") == 1


def test_transform_art_links_a_contraction() -> None:
    model = lane_flow().model()
    assets: dict[str, str] = {}
    art = transform_art(model.node("c"), THEMES, assets)
    assert art is not None
    svg = assets[art.assets["paper"]]
    assert "<path" in svg and "<polygon" in svg  # the link and its arrow head
    assert ">district<" in svg and ">region<" in svg and svg.count("<circle") == 0


def test_transform_art_needs_a_change() -> None:
    model = lane_flow().model()
    assert transform_art(model.node("n"), THEMES, {}) is None


def test_lane_dashes_follow_the_theme() -> None:
    model = lane_flow().model()
    assets: dict[str, str] = {}
    art = transform_art(model.node("m"), THEMES, assets)
    assert art is not None
    svg = assets[art.assets["paper"]]
    time_dash = LIGHT.role("time").dash
    assert time_dash and f'stroke-dasharray="{time_dash}"' in svg
    assert LIGHT.role("spatial").color in svg


@pytest.mark.parametrize("symbol", ["</script>", "&<>\"'", " x"])
def test_hostile_symbols_stay_inert(symbol: str) -> None:
    flow = dt.Flow("Hostile (synthetic)", id="h")
    a = flow.data("a", dims=["x"])
    flow.op("o", [a], reduce="x", symbol=symbol, id="o")
    assets: dict[str, str] = {}
    art = glyph_art(flow.model().node("o"), THEMES, assets)
    assert art is not None
    svg = assets[art.assets["paper"]]
    assert "<script" not in svg.lower()
    ET.fromstring(svg)
    notation, _ = notation_art(symbol, assets)
    ET.fromstring(assets[notation.assets["*"]])
    assert "<script" not in assets[notation.assets["*"]].lower()


def test_notation_art_paints_with_current_color() -> None:
    assets: dict[str, str] = {}
    art, warning = notation_art(r"W \in \mathbb{R}^{r \times a}", assets)
    svg = assets[art.assets["*"]]
    assert warning == "" and list(art.assets) == ["*"]
    assert 'fill="currentColor"' in svg and not re.search(r'(?:fill|stroke|color)="#', svg)
    assert "<text" not in svg and svg.count("<path") >= 5  # outline paths only, no font
    assert svg.count("<path") == 6 and svg.count("<use ") == 6  # W ∈ ℝ r × a, each once
    assert " fill=" not in "".join(re.findall(r"<use [^>]*>", svg)), "the group paints its uses"
    assert r"<title>W \in \mathbb{R}^{r \times a}</title>" in svg
    again, _ = notation_art(r"W \in \mathbb{R}^{r \times a}", assets)
    assert again == art and len(assets) == 1


def test_bad_notation_falls_back_to_mono_text() -> None:
    assets: dict[str, str] = {}
    art, warning = notation_art(r"\frac{a}{b}", assets, node="n", field="symbol")
    svg = assets[art.assets["*"]]
    assert "node 'n', field 'symbol'" in warning and "<text" in svg
    assert 'fill="currentColor"' in svg
