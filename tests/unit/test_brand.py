"""The terminal mark: four cases, piped output, header, and the colours stay in the brand."""

from __future__ import annotations

import io
import re
from pathlib import Path

import pytest
from rich.console import Console

from okasa import _brand
from okasa._version import __version__
from okasa.cli import main

GOLD = "38;2;212;175;55"
GROUND = "48;2;41;36;25"
ANSI = re.compile(r"\x1b\[[0-9;]*m")


class _Stream(io.StringIO):
    def __init__(self, encoding: str) -> None:
        super().__init__()
        self._encoding = encoding

    @property
    def encoding(self) -> str:  # type: ignore[override]
        return self._encoding


def _console(width: int = 80, encoding: str = "utf-8", color: bool = True) -> Console:
    return Console(
        file=_Stream(encoding),
        force_terminal=True,
        width=width,
        color_system="truecolor" if color else None,
    )


def _text(console: Console) -> str:
    assert isinstance(console.file, io.StringIO)
    return console.file.getvalue()


def test_colour_is_exact_on_a_terminal() -> None:
    console = _console()
    with pytest.raises(SystemExit) as stop:
        main(["--version"], console)
    assert stop.value.code == 0
    out = _text(console)
    assert GOLD in out and GROUND in out
    assert "▄" in out and f"v{__version__}" in out


def test_no_color_keeps_glyphs(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NO_COLOR", "1")
    console = Console(file=_Stream("utf-8"), force_terminal=True, width=80)
    with pytest.raises(SystemExit):
        main(["--version"], console)
    out = _text(console)
    assert "38;2" not in out and "48;2" not in out
    assert "▄" in out


def test_ascii_encoding_uses_the_ascii_toad() -> None:
    console = _console(encoding="ascii")
    with pytest.raises(SystemExit):
        main(["--version"], console)
    out = _text(console)
    assert "\\|/" in out
    assert not any(ch in out for ch in "▄▐▌█▀")


def test_narrow_terminal_gets_the_header() -> None:
    console = _console(width=_brand.MIN_WIDTH - 1)
    with pytest.raises(SystemExit):
        main(["--version"], console)
    out = ANSI.sub("", _text(console))
    assert _brand.MINI[0] in out and _brand.MINI[1] in out
    assert _brand.TOAD[1] not in out and "okasa" in out


def test_piped_version_is_plain(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as stop:
        main(["--version"])
    assert stop.value.code == 0
    assert capsys.readouterr().out == f"okasa {__version__}\n"


def test_no_command_piped(capsys: pytest.CaptureFixture[str]) -> None:
    assert main([]) == 0
    out = capsys.readouterr().out
    assert out.startswith(f"okasa {__version__}\nusage: okasa")
    assert "  render " in out
    assert out.rstrip().endswith("Run okasa COMMAND --help for the options of a command.")
    assert "\x1b" not in out and "▄" not in out


def test_no_command_on_a_terminal() -> None:
    console = _console()
    assert main([], console) == 0
    out = _text(console)
    assert GOLD in out and "▄" in out
    assert "usage: okasa" in out and "Run okasa COMMAND --help" in out


def test_header_on_a_terminal_and_not_piped(capsys: pytest.CaptureFixture[str]) -> None:
    console = _console()
    assert main(["layouts"], console) == 0
    terminal = capsys.readouterr().out
    head = ANSI.sub("", _text(console)).splitlines()
    assert "okasa" in head[0] and head[1].rstrip().endswith("layouts")
    assert main(["layouts"]) == 0
    piped = capsys.readouterr().out
    assert piped == terminal
    assert "▄" not in piped and "\x1b" not in piped


_COLOURS = "D4AF37|292419"
_SUFFIXES = {".py", ".svg", ".json", ".yaml", ".yml", ".js", ".css", ".html", ".tsx", ".ts"}
#: Where the brand colours may be written: the terminal brand and the page templates.
_CHROME = {"_brand.py", "_chrome.py", "viewer.html"}


def _files(root: Path):
    return [p for p in root.rglob("*") if p.is_file() and p.suffix in _SUFFIXES]


def test_brand_colours_stay_in_the_brand_and_the_chrome() -> None:
    root = Path(_brand.__file__).parent
    static = root / "_static"
    for path in _files(root):
        if re.search(_COLOURS, path.read_text(errors="ignore"), re.I):
            assert path.name in _CHROME or static in path.parents, path


@pytest.mark.parametrize("folder", ["themes", "layouts", "scene", "glyphs", "faces", "math"])
def test_figure_code_holds_no_brand_colour(folder: str) -> None:
    root = Path(_brand.__file__).parent / folder
    for path in _files(root):
        assert not re.search(_COLOURS, path.read_text(errors="ignore"), re.I), path
    svg = Path(_brand.__file__).parent / "backends" / "svg.py"
    assert not re.search(_COLOURS, svg.read_text(), re.I)


def _mark_snippet() -> str:
    from okasa._chrome import mark_path

    return mark_path()[:40]


def test_render_output_holds_no_mark_and_no_brand_colour(tmp_path: Path) -> None:
    spec = Path(__file__).resolve().parents[2] / "examples" / "quickstart" / "spec.yaml"
    target = tmp_path / "figure.svg"
    assert main(["render", str(spec), "-o", str(target)]) == 0
    text = target.read_text()
    assert not re.search(_COLOURS, text, re.I)
    assert _mark_snippet() not in text and 'aria-label="okasa"' not in text


def test_figure_inside_the_page_holds_no_mark() -> None:
    import json

    import okasa as dt
    from okasa.view.html import to_interactive_html

    spec = Path(__file__).resolve().parents[2] / "examples" / "quickstart" / "spec.yaml"
    payload = dt.load(spec).view_payload()
    text = json.dumps(payload, default=str)
    assert not re.search(_COLOURS, text, re.I) and _mark_snippet() not in text
    page = to_interactive_html(payload)
    assert '<link rel="icon" type="image/svg+xml" href="data:image/svg+xml,' in page
    assert "img-src data: blob:" in page


def test_basic_page_has_icon_and_small_mark(aggregation) -> None:  # type: ignore[no-untyped-def]
    page = aggregation.to_html(layout="lanes", interactive=False)
    assert 'rel="icon"' in page and 'class="mark"' in page and 'aria-label="okasa"' in page
    assert _mark_snippet() in page
    head = page.split("<body>")[0]
    assert "https://" not in head.replace("http://www.w3.org", "")


def test_the_basic_figure_svg_holds_no_mark(aggregation) -> None:  # type: ignore[no-untyped-def]
    svg = aggregation.to_svg(layout="lanes")
    assert not re.search(_COLOURS, svg, re.I) and _mark_snippet() not in svg


def test_only_the_mini_toad_sits_on_the_ground() -> None:
    """The name and the command keep the terminal's own ground, as in the owner's preview."""
    import io

    from rich.console import Console

    from okasa._brand import BG, MINI, header

    console = Console(file=io.StringIO(), force_terminal=True, width=80, color_system="truecolor")
    group = header("1.0.0", console, "show")
    for line, toad in zip(group.renderables, MINI, strict=True):
        grounded = "".join(
            line.plain[span.start : span.end]
            for span in line.spans
            if BG.lower() in str(span.style).lower()
        )
        assert grounded == toad
        assert BG.lower() not in str(line.style).lower()
