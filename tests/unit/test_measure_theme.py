"""Text is measured in the font a theme draws. Terminal themes draw sans with mono."""

from __future__ import annotations

from pathlib import Path

import pytest

import okasa as dt
from okasa.render import measure_families
from okasa.scene.text import measured_as, text_width, wrap
from okasa.testing import check_scene
from okasa.themes import load_theme
from tests.unit.v02_copies import example_spec

ROOT = Path(__file__).resolve().parents[2]


def test_measured_as_maps_a_family_inside_the_block_only() -> None:
    label = "Aggregated leaves"
    sans, mono = text_width(label, 12, "sans"), text_width(label, 12, "mono")
    assert sans != mono
    with measured_as({"sans": "mono"}):
        assert text_width(label, 12, "sans") == mono
        assert text_width(label, 12, "serif") == text_width(label, 12, "serif")
        with measured_as({}):
            assert text_width(label, 12, "sans") == sans
        assert wrap(label, mono - 1, 12) == wrap(label, mono - 1, 12, "mono")
    assert text_width(label, 12, "sans") == sans


def test_math_family_is_measured_like_serif() -> None:
    assert text_width("x over y", 14, "math") == text_width("x over y", 14, "serif")


@pytest.mark.parametrize("name", dt.available_themes())
def test_measure_families_follow_the_stacks(name: str) -> None:
    theme = load_theme(name)
    terminal = theme.family == "terminal"
    expected = dict.fromkeys(("sans", "serif", "math"), "mono") if terminal else {}
    assert measure_families(theme) == expected


@pytest.mark.parametrize("layout", ["lanes", "graph", "editorial"])
def test_terminal_text_stays_inside_the_canvas_as_drawn(layout: str) -> None:
    theme = load_theme("terminal-tui")
    scene = dt.load(example_spec("aggregation")).scene(layout=layout, theme=theme)
    with measured_as(measure_families(theme)):
        check_scene(scene)
