"""The caption and the link line under a PNG, checked in the SVG before rasterizing."""

from __future__ import annotations

import re

import pytest

import okasa as dt
from okasa.backends.raster import (
    CAPTION_LINE,
    CAPTION_MARGIN,
    CAPTION_SIZE,
    caption_text,
    link_line,
    with_caption,
)
from okasa.backends.svg import quoteattr, to_svg
from okasa.themes import load_theme


def small_flow(*, schematic: bool = True) -> dt.Flow:
    flow = dt.Flow("Caption (synthetic)", id="caption", schematic=schematic)
    a = flow.data("a", dims=["x", "y"])
    flow.op("f", [a], reduce="y", symbol="Σ", id="f")
    return flow


def caption_texts(svg: str) -> list[str]:
    block = re.search(r'<g class="dn-caption">(.*?)</g>', svg, re.S)
    return re.findall(r">([^<]*)</text>", block.group(1)) if block else []


def test_caption_text_defaults() -> None:
    assert caption_text("Spatial aggregation", schematic=True) == "Spatial aggregation. Schematic."
    assert caption_text("Spatial aggregation", schematic=False) == "Spatial aggregation"
    assert caption_text("Done.", schematic=True) == "Done. Schematic."
    assert caption_text("T", schematic=True, caption="") == ""
    assert caption_text("T", schematic=False, caption="  Own   words ") == "Own words"
    assert caption_text("T", schematic=True, caption="Own words") == "Own words. Schematic."
    assert caption_text("T", schematic=True, caption="A schematic view") == "A schematic view"


def test_link_line() -> None:
    assert link_line("https://example.org/cil/") == "Interactive view: https://example.org/cil/"
    assert link_line(None) is None and link_line("") is None
    for bad in ("example.org", "file:///tmp/x.html", "https://a b", "site/index.html"):
        with pytest.raises(ValueError, match="is not a web address.*https://"):
            link_line(bad)


def test_caption_and_link_under_the_figure() -> None:
    scene = small_flow().scene("graph")
    out = with_caption(scene, "A caption. Schematic.", "https://example.org/x/")
    assert out is not scene and len(scene.children) + 1 == len(out.children)
    assert out.width == scene.width and out.height > scene.height + 2 * CAPTION_LINE
    svg = to_svg(out)
    assert caption_texts(svg) == [
        "A caption. Schematic.",
        "Interactive view: https://example.org/x/",
    ]
    theme = load_theme("paper")
    lines = re.findall(
        r'<text x="([\d.]+)" y="([\d.]+)" font-size="([\d.]+)"[^>]*fill="(#\w+)"', svg
    )
    tail = lines[-2:]
    assert [float(x) for x, _, _, _ in tail] == [CAPTION_MARGIN, CAPTION_MARGIN]  # left aligned
    assert all(float(size) == CAPTION_SIZE for _, _, size, _ in tail)
    assert (
        float(tail[0][1]) > scene.height and float(tail[1][1]) - float(tail[0][1]) == CAPTION_LINE
    )
    assert [fill for _, _, _, fill in tail] == [theme.colors.ink, theme.colors.muted]


def test_empty_caption_draws_none() -> None:
    scene = small_flow().scene("graph")
    assert with_caption(scene, "") is scene
    assert to_svg(with_caption(scene, "")) == to_svg(scene)
    only_link = to_svg(with_caption(scene, "", "https://example.org/"))
    assert caption_texts(only_link) == ["Interactive view: https://example.org/"]


def test_caption_wraps_to_the_figure_width() -> None:
    scene = small_flow().scene("graph", width=320)
    words = "A long caption that says what the figure shows, in several plain words, " * 3
    svg = to_svg(with_caption(scene, words.strip()))
    texts = caption_texts(svg)
    assert len(texts) > 2
    assert " ".join(texts) == " ".join(words.split())


@pytest.mark.parametrize("theme", ["paper", "math", "schema", "terminal-tui", "dark"])
def test_caption_follows_the_theme(theme: str) -> None:
    scene = small_flow().scene(theme=theme)
    svg = to_svg(with_caption(scene, "Caption", "https://example.org/"))
    tokens = load_theme(theme)
    block = re.search(r'<g class="dn-caption">(.*?)</g>', svg, re.S)
    assert block
    family = getattr(tokens.fonts, tokens.type.title)  # the title font of the theme
    assert block.group(1).count(f"font-family={quoteattr(family)}") == 2
    assert f'fill="{tokens.colors.ink}"' in block.group(1)
    assert f'fill="{tokens.colors.muted}"' in block.group(1)
    background = re.search(r'<rect width="([\d.]+)" height="([\d.]+)" fill="(#\w+)"/>', svg)
    assert background and background.group(3) == tokens.colors.canvas
    assert float(background.group(2)) > scene.height, "the canvas colour runs under the caption"


def test_hostile_caption_is_text() -> None:
    scene = small_flow().scene("graph")
    svg = to_svg(with_caption(scene, '</text><script>alert(1)</script> & "q"'))
    assert "<script>" not in svg and "&lt;script&gt;" in svg


def test_to_png_draws_the_default_caption(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[str] = []
    monkeypatch.setattr(
        "okasa.backends.raster.svg_to_png",
        lambda svg, *, scale=2.0: seen.append(svg) or b"png",
    )
    small_flow().to_png(None, "graph")
    small_flow(schematic=False).to_png(None, "graph", link="https://example.org/")
    small_flow().to_png(None, "graph", caption="")
    assert caption_texts(seen[0]) == ["Caption (synthetic). Schematic."]
    assert caption_texts(seen[1]) == [
        "Caption (synthetic)",
        "Interactive view: https://example.org/",
    ]
    assert caption_texts(seen[2]) == [] and seen[2] == small_flow().to_svg(None, "graph")
    with pytest.raises(ValueError, match="not a web address"):
        small_flow().to_png(None, "graph", link="www.example.org")
