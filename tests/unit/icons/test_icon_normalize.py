"""Normalization to the grid: scale, centre, fold translate, round, scale strokes."""

from __future__ import annotations

from pathlib import Path

import pytest

from okasa.icons import IconWarning, load_pack, sanitize_icon
from okasa.icons.normalize import normalize
from okasa.icons.pathdata import parse_path

from .conftest import BOX, PACKS, write_pack

WIDE = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 48 24" fill="none" '
    'stroke="currentColor" stroke-width="3">'
    '<rect x="0" y="0" width="48" height="24"/></svg>'
)


def grid(text: str, size: int = 24) -> str:
    return normalize(sanitize_icon(text, file="synthetic.svg"), size).svg


def test_wide_view_box_becomes_a_centred_grid() -> None:
    svg = grid(WIDE)
    assert svg.splitlines()[0] == (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
        'stroke="currentColor" stroke-width="1.5">'
    )
    assert '<rect x="0" y="6" width="24" height="12"/>' in svg  # longer side fills, centred


def test_view_box_origin_is_moved_to_zero() -> None:
    text = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="10 20 24 24">'
        '<circle cx="22" cy="32" r="9"/></svg>'
    )
    assert '<circle cx="12" cy="12" r="9"/>' in grid(text)


def test_translate_is_folded() -> None:
    text = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" stroke="currentColor">'
        '<g transform="translate(2 3)"><line x1="1" y1="1" x2="5" y2="1" '
        'transform="translate(1)"/></g></svg>'
    )
    svg = grid(text)
    assert "transform" not in svg
    assert '<line x1="4" y1="4" x2="8" y2="4"/>' in svg


def test_two_decimals() -> None:
    text = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 72 72">'
        '<circle cx="1" cy="2" r="1"/></svg>'
    )
    assert '<circle cx="0.33" cy="0.67" r="0.33"/>' in grid(text)


def test_strokes_scale_with_the_geometry() -> None:
    text = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 48 48" stroke="currentColor">'
        '<line x1="0" y1="0" x2="48" y2="0" stroke-dasharray="4px,2"/>'
        '<line x1="0" y1="4" x2="48" y2="4" stroke-width="6"/></svg>'
    )
    svg = grid(text)
    assert 'stroke-width="0.5"' in svg.splitlines()[0]  # the default width of 1, scaled
    assert 'stroke-dasharray="2 1"' in svg
    assert 'stroke-width="3"' in svg
    drawn = normalize(sanitize_icon(text, file="s.svg"), 24)
    assert drawn.strokes == (0.5, 3.0)


def test_paths_become_absolute_and_scale() -> None:
    text = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 48 48" stroke="currentColor">'
        '<path d="m4 4h8v8l-4 4zM20 20a4 4 30 0 1 8 8c2 0 4 2 4 4s2 4 4 4q2 2 4 0t4 0"/></svg>'
    )
    d = grid(text).split(' d="')[1].split('"')[0]
    assert d == (
        "M2 2 L6 2 L6 6 L4 8 Z M10 10 A2 2 30 0 1 14 14 C15 14 16 15 16 16 S17 18 18 18 "
        "Q19 19 20 18 T22 18"
    )
    assert parse_path(d)[0] == ("M", (2.0, 2.0))


def test_arc_flags_without_separators() -> None:
    assert parse_path("M0 0a1 1 0 011 1")[1] == ("A", (1.0, 1.0, 0.0, 0.0, 1.0, 1.0, 1.0))
    with pytest.raises(ValueError, match="arc flag"):
        parse_path("M0 0a1 1 0 2 1 1 1")
    with pytest.raises(ValueError, match="must start with M"):
        parse_path("L1 1")
    with pytest.raises(ValueError, match="missing or bad"):
        parse_path("M0 0 C1 1 2 2")


def test_normalizing_twice_changes_nothing() -> None:
    once = grid(WIDE)
    assert grid(once) == once
    for pack in ("geometric", "math", "open"):
        for path in sorted((PACKS / pack).glob("*.svg"))[:12]:
            first = grid(path.read_text("utf-8"))
            assert grid(first) == first, path


def test_equal_input_gives_equal_bytes() -> None:
    assert grid(BOX) == grid(BOX)


def test_stroke_warning_lists_icons(tmp_path: Path) -> None:
    thin = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 48 48" fill="none" '
        'stroke="currentColor" stroke-width="2"><circle cx="24" cy="24" r="18"/></svg>'
    )
    folder = write_pack(tmp_path / "thin", {"box": BOX, "thin": thin}, id="thin")
    with pytest.warns(IconWarning, match=r"stroke differs from 1.5 by more than 25 % in: thin"):
        pack = load_pack(folder)
    assert any("thin" in w for w in pack.warnings)
    assert 'stroke-width="1"' in pack.icons["thin"].svg  # 2 at half scale
