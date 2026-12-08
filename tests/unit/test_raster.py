"""PNG and PDF export. Needs the export extra."""

from __future__ import annotations

import struct
from pathlib import Path

import pytest

import okasa as dt
from okasa.backends.raster import svg_size, svg_to_pdf, svg_to_png

pytest.importorskip("resvg_py", reason="needs the export extra")
pytest.importorskip("typst", reason="needs the export extra")

ROOT = Path(__file__).resolve().parents[2]
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


def _svg(layout: str = "lanes", **options: object) -> str:
    return dt.load(ROOT / "examples" / "quickstart" / "spec.yaml").to_svg(layout=layout, **options)


def _png_size(data: bytes) -> tuple[int, int]:
    assert data[:8] == PNG_MAGIC and data[12:16] == b"IHDR"
    width, height = struct.unpack(">II", data[16:24])
    return width, height


def test_svg_size_reads_the_root_element() -> None:
    width, height = svg_size(_svg())
    assert width > 100 and height > 100
    with pytest.raises(ValueError, match="no width and height"):
        svg_size("<svg xmlns='http://www.w3.org/2000/svg'></svg>")


@pytest.mark.parametrize("scale", [1.0, 2.0, 3.0])
def test_png_has_the_scaled_size(scale: float) -> None:
    svg = _svg()
    width, height = svg_size(svg)
    got = _png_size(svg_to_png(svg, scale=scale))
    # the renderer rounds the scaled size to whole pixels
    assert abs(got[0] - width * scale) <= scale and abs(got[1] - height * scale) <= scale


def test_png_is_deterministic_and_not_blank() -> None:
    svg = _svg("graph")
    first = svg_to_png(svg)
    assert first == svg_to_png(svg)
    assert len(first) > 5_000, "a blank image would compress to almost nothing"


def test_png_scale_is_checked() -> None:
    for bad in (0, -1, 100):
        with pytest.raises(ValueError, match="scale must be between"):
            svg_to_png(_svg(), scale=bad)


def test_pdf_is_one_vector_page_of_the_figure_size() -> None:
    svg = _svg()
    width, height = svg_size(svg)
    pdf = svg_to_pdf(svg, title='Quick "start" \\ test')
    assert pdf.startswith(b"%PDF-") and pdf.rstrip().endswith(b"%%EOF")
    box = f"[0 0 {width:g} {height:g}]".encode()
    assert box in pdf, "the page must have the size of the figure in points"
    assert b"/Font" in pdf, "text must stay text, with fonts embedded"
    assert b"/Subtype /Image" not in pdf, "the figure must not be rasterized"


def test_pdf_is_deterministic() -> None:
    svg = _svg("graph", theme="print")
    assert svg_to_pdf(svg) == svg_to_pdf(svg)


@pytest.mark.parametrize("theme", ["light", "print", "dark"])
def test_every_theme_exports(theme: str) -> None:
    svg = _svg("compute", theme=theme)
    assert _png_size(svg_to_png(svg, scale=1.0))[0] > 100
    assert svg_to_pdf(svg).startswith(b"%PDF-")


def test_caption_and_link(monkeypatch: pytest.MonkeyPatch) -> None:
    flow = dt.load(ROOT / "examples" / "quickstart" / "spec.yaml")
    plain = flow.to_png(None, "graph", scale=1.0, caption="")
    assert plain == svg_to_png(flow.to_svg(layout="graph"), scale=1.0), '"" draws no caption'
    titled = flow.to_png(None, "graph", scale=1.0)
    linked = flow.to_png(None, "graph", scale=1.0, link="https://example.org/q/")
    assert titled == flow.to_png(None, "graph", scale=1.0), "equal input gives equal bytes"
    width, height = _png_size(plain)
    assert _png_size(titled)[0] == width and _png_size(titled)[1] > height
    assert _png_size(linked)[1] - _png_size(titled)[1] == 14, "the link line adds one 14 px line"
    seen: list[str] = []
    real = svg_to_png

    def spy(svg: str, *, scale: float = 2.0) -> bytes:
        seen.append(svg)
        return real(svg, scale=scale)

    monkeypatch.setattr("okasa.backends.raster.svg_to_png", spy)
    flow.to_png(None, "graph", caption="Ensemble mean", link="https://example.org/q/")
    assert ">Ensemble mean. Schematic.</text>" in seen[0]
    assert ">Interactive view: https://example.org/q/</text>" in seen[0]


def test_render_caption_and_link_flags(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from okasa.cli import main

    spec = str(ROOT / "examples" / "quickstart" / "spec.yaml")
    out = tmp_path / "q.png"
    flags = ["--caption", "Ensemble mean", "--link", "https://example.org/q/"]
    assert main(["render", spec, "-l", "graph", "--scale", "1", "-o", str(out), *flags]) == 0
    flow = dt.load(spec)
    expected = flow.to_png(
        None, "graph", scale=1.0, caption="Ensemble mean", link="https://example.org/q/"
    )
    assert out.read_bytes() == expected
    with pytest.raises(SystemExit, match="--caption and --link are for PNG"):
        main(["render", spec, "-o", str(tmp_path / "q.svg"), "--caption", "x"])
    assert main(["render", spec, "-o", str(out), "--link", "example.org"]) == 2
    assert "link 'example.org' is not a web address" in capsys.readouterr().err


def test_hostile_text_exports() -> None:
    flow = dt.Flow('</svg><script>alert(1)</script> "q" & #set page(width: 1pt) \\', id="hostile")
    a = flow.data("a", dims=["x"], label='#image("/etc/passwd")')
    flow.op("f", [a], reduce="x", symbol="Σ", notes=["] ) } #import"])
    svg = flow.to_svg(layout="graph")
    assert _png_size(svg_to_png(svg, scale=1.0))[0] > 100
    pdf = svg_to_pdf(svg, title=flow.spec.title)
    assert pdf.startswith(b"%PDF-")
    width, height = svg_size(svg)
    assert f"[0 0 {width:g} {height:g}]".encode() in pdf, "a title must not change the page"
