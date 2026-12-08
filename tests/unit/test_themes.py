"""Theme files load, cover every role and meet the palette rules.

Contrast is the WCAG ratio. Text 4.5:1. Marks that carry meaning (status fills,
edges, the track, selection, mark outlines) 3:1.
"""

from __future__ import annotations

import itertools
import math

import pytest

from okasa.themes import MARKS, ROLES, available_themes, default_role_map, load_theme

#: The eight built-in themes of v0.3, in their listed order.
THEMES = [
    "paper",
    "print",
    "dark",
    "schema",
    "math",
    "terminal-bricks",
    "terminal-tui",
    "terminal-scope",
    "blueprint",
    "patent",
]
#: Black and white themes: the three status fills equal ink, and word and shape carry the
#: status.
MONOCHROME = [
    name
    for name in THEMES
    if {load_theme(name).status.ok, load_theme(name).status.warn, load_theme(name).status.fail}
    == {load_theme(name).colors.ink}
]
#: Themes whose roles carry hue. The others set every role colour to ink.
HUED = [name for name in THEMES if load_theme(name).role_hue]
STATUS = ("ok", "warn", "fail")


def _luminance(hex_color: str) -> float:
    channels = [int(hex_color[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    linear = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def contrast(a: str, b: str) -> float:
    """WCAG contrast ratio between two colours."""
    hi, lo = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def grounds(name: str) -> list[str]:
    """Canvas and card of a theme. Text and marks sit on both."""
    c = load_theme(name).colors
    return [c.canvas, c.card]


def test_builtin_themes_exist() -> None:
    assert available_themes() == THEMES
    assert HUED == ["paper", "print", "dark", "schema"]


@pytest.mark.parametrize("name", THEMES)
def test_theme_covers_every_role(name: str) -> None:
    theme = load_theme(name)
    assert theme.name == name
    assert set(theme.roles) == set(ROLES)


@pytest.mark.parametrize("name", THEMES)
def test_text_contrast_is_at_least_4_5(name: str) -> None:
    """Every text pair reaches 4.5:1.

    Status colours are fills since v0.3: the word
    is printed in ink, so a fill needs 3:1 (next test). The ``?`` of unknown is
    text and keeps 4.5:1.
    """
    theme = load_theme(name)
    c = theme.colors
    for background in (*grounds(name), c.faint):
        assert contrast(c.ink, background) >= 4.5, (name, background)
        assert contrast(c.muted, background) >= 4.5, (name, background)
    assert contrast(c.code_ink, c.code_bg) >= 4.5, name
    assert contrast(c.chip_ink, c.track) >= 4.5, name
    for background in grounds(name):
        assert contrast(theme.status.unknown, background) >= 4.5, name
        if theme.role_hue:
            for role, style in theme.roles.items():
                assert contrast(style.color, background) >= 4.5, (name, role)


@pytest.mark.parametrize("name", THEMES)
def test_status_fills_reach_3_to_1(name: str) -> None:
    theme = load_theme(name)
    for background in grounds(name):
        for key in STATUS:
            assert contrast(getattr(theme.status, key), background) >= 3, (name, key)


@pytest.mark.parametrize("name", [n for n in THEMES if n not in MONOCHROME])
def test_status_fills_differ_in_grayscale(name: str) -> None:
    s = load_theme(name).status
    for a, b in itertools.combinations(STATUS, 2):
        assert contrast(getattr(s, a), getattr(s, b)) >= 1.5, (name, a, b)


@pytest.mark.parametrize("name", [n for n in THEMES if n not in MONOCHROME])
@pytest.mark.parametrize("cvd", [None, "protan", "deutan", "tritan"])
def test_status_fill_never_reads_as_ink(name: str, cvd: str | None) -> None:
    theme = load_theme(name)
    ink = lab(theme.colors.ink, cvd)
    for key in STATUS:
        gap = delta_e(lab(getattr(theme.status, key), cvd), ink)
        assert gap >= 12, (name, key, cvd, round(gap, 1))


def test_the_monochrome_themes_are_patent_and_blueprint() -> None:
    assert sorted(MONOCHROME) == ["blueprint", "patent"]


def test_unknown_theme_names_the_choices() -> None:
    with pytest.raises(ValueError, match="Built-in themes: paper, print, dark.*Aliases: light"):
        load_theme("neon")


def test_default_role_map() -> None:
    roles = default_role_map()
    assert roles["hierid"] == "spatial"
    assert roles["gid_1"] == "target"
    assert roles["quantile"] == "statistic"
    assert set(roles.values()) <= set(ROLES)


# --- Palette rules ------------------------------

#: Roles that often sit side by side. They must differ in CIELAB L*.
PAIRED_ROLES = [
    ("spatial", "target"),
    ("ensemble", "scenario"),
    ("time", "other"),
    ("scenario", "statistic"),
]

# Machado, Oliveira and Fernandes (2009), severity 1.0, on linear RGB.
_CVD = {
    "protan": (
        (0.152286, 1.052583, -0.204868),
        (0.114503, 0.786281, 0.099216),
        (-0.003882, -0.048116, 1.051998),
    ),
    "deutan": (
        (0.367322, 0.860646, -0.227968),
        (0.280085, 0.672501, 0.047413),
        (-0.011820, 0.042940, 0.968881),
    ),
    "tritan": (
        (1.255528, -0.076749, -0.178779),
        (-0.078411, 0.930809, 0.147602),
        (0.004733, 0.691367, 0.303900),
    ),
}


def _linear_rgb(hex_color: str) -> tuple[float, float, float]:
    c = [int(hex_color[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    r, g, b = (v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in c)
    return r, g, b


def _lab(rgb: tuple[float, float, float]) -> tuple[float, float, float]:
    r, g, b = rgb
    x = (0.4124564 * r + 0.3575761 * g + 0.1804375 * b) / 0.95047
    y = 0.2126729 * r + 0.7151522 * g + 0.0721750 * b
    z = (0.0193339 * r + 0.1191920 * g + 0.9503041 * b) / 1.08883

    def f(t: float) -> float:
        return t ** (1 / 3) if t > (6 / 29) ** 3 else t / (3 * (6 / 29) ** 2) + 4 / 29

    fx, fy, fz = f(x), f(y), f(z)
    return 116 * fy - 16, 500 * (fx - fy), 200 * (fy - fz)


def lab(hex_color: str, cvd: str | None = None) -> tuple[float, float, float]:
    """CIELAB (D65) of a colour, optionally as seen with a simulated dichromacy."""
    rgb = _linear_rgb(hex_color)
    if cvd is not None:
        m = _CVD[cvd]

        def row(i: int) -> float:
            value = m[i][0] * rgb[0] + m[i][1] * rgb[1] + m[i][2] * rgb[2]
            return min(1.0, max(0.0, value))

        rgb = (row(0), row(1), row(2))
    return _lab(rgb)


def delta_e(a: tuple[float, ...], b: tuple[float, ...]) -> float:
    """CIE76 colour difference."""
    return math.dist(a, b)


def _role_pool(name: str) -> list[str]:
    """Every role colour and every shade of a theme."""
    theme = load_theme(name)
    return [c for style in theme.roles.values() for c in (style.color, *style.shades)]


def test_l_star_helper_matches_reference() -> None:
    assert lab("#FFFFFF")[0] == pytest.approx(100, abs=0.05)
    assert lab("#000000")[0] == pytest.approx(0, abs=0.05)
    assert lab("#777777")[0] == pytest.approx(50.03, abs=0.1)


@pytest.mark.parametrize("name", THEMES)
def test_ink_reaches_7_to_1(name: str) -> None:
    theme = load_theme(name)
    for background in grounds(name):
        assert contrast(theme.colors.ink, background) >= 7


@pytest.mark.parametrize("name", THEMES)
@pytest.mark.parametrize("key", ["edge", "track", "select"])
def test_lines_reach_3_to_1(name: str, key: str) -> None:
    colors = load_theme(name).colors
    for background in grounds(name):
        assert contrast(getattr(colors, key), background) >= 3, (name, key)


@pytest.mark.parametrize("name", THEMES)
def test_track_stands_out_from_edges(name: str) -> None:
    """By luminance, or by weight: track 1 is at least twice as heavy as an edge."""
    theme = load_theme(name)
    lum = contrast(theme.colors.track, theme.colors.edge)
    assert lum >= 1.5 or theme.strokes.track >= 2 * theme.strokes.edge, (name, round(lum, 2))


@pytest.mark.parametrize("name", HUED)
def test_track_is_not_a_role_hue(name: str) -> None:
    track = lab(load_theme(name).colors.track)
    nearest = min(delta_e(track, lab(c)) for c in _role_pool(name))
    assert nearest >= 12, (name, round(nearest, 1))


@pytest.mark.parametrize("name", THEMES)
def test_reader_marks(name: str) -> None:
    """Outline 3:1, digit 4.5:1, and with hue at least 25 ΔE from every other meaning."""
    theme = load_theme(name)
    marks = [getattr(theme.marks, key) for key in MARKS]
    for mark in marks:
        for background in grounds(name):
            assert contrast(mark, background) >= 3, (name, mark)
        assert contrast(theme.colors.chip_ink, mark) >= 4.5, (name, mark)
    if len({m.upper() for m in marks}) == 1:
        assert marks[0] == theme.colors.ink, "a theme without mark hue draws marks in ink"
        return
    pool = [getattr(theme.status, key) for key in STATUS] + [theme.colors.track]
    if theme.role_hue:
        pool += _role_pool(name)
    for mark in marks:
        nearest = min(delta_e(lab(mark), lab(other)) for other in pool)
        assert nearest >= 25, (name, mark, round(nearest, 1))
    for a, b in itertools.combinations(marks, 2):
        assert delta_e(lab(a), lab(b)) >= 25, (name, a, b)


@pytest.mark.parametrize("name", THEMES)
def test_roles_have_a_second_channel(name: str) -> None:
    theme = load_theme(name)
    dashes = [style.dash for style in theme.roles.values()]
    initials = [style.initial for style in theme.roles.values()]
    assert len(set(dashes)) == len(dashes), "each role needs its own dash pattern"
    assert len(set(initials)) == len(initials), "each role needs its own initial"
    assert all(initials)


@pytest.mark.parametrize("name", THEMES)
def test_text_on_filled_role_chip(name: str) -> None:
    theme = load_theme(name)
    for role, style in theme.roles.items():
        assert contrast(theme.colors.chip_ink, style.color) >= 4.5, (name, role)


@pytest.mark.parametrize("name", THEMES)
def test_shades(name: str) -> None:
    theme = load_theme(name)
    canvas = theme.colors.canvas
    for role, style in theme.roles.items():
        if not theme.role_hue:
            assert style.shades == (), "a theme without role hue has no shades"
            assert style.color == theme.colors.ink, (name, role)
            continue
        assert len(style.shades) == 3, (name, role)
        assert style.shades[0] == style.color, (name, role)
        # second shade is used for lines and plates
        assert contrast(style.shades[1], canvas) >= 3, (name, role)
        # ordered from strongest to weakest against the canvas
        ratios = [contrast(shade, canvas) for shade in style.shades]
        assert ratios == sorted(ratios, reverse=True), (name, role)
        # neighbours in the family stay apart in lightness
        lights = [lab(shade)[0] for shade in style.shades]
        steps = [abs(a - b) for a, b in itertools.pairwise(lights)]
        assert min(steps) >= 10, (name, role)


@pytest.mark.parametrize("name", HUED)
@pytest.mark.parametrize(("a", "b"), PAIRED_ROLES)
def test_paired_roles_differ_in_lightness(name: str, a: str, b: str) -> None:
    theme = load_theme(name)
    gap = abs(lab(theme.role(a).color)[0] - lab(theme.role(b).color)[0])
    assert gap >= 15, (name, a, b, round(gap, 1))


@pytest.mark.parametrize("name", HUED)
@pytest.mark.parametrize("cvd", [None, "protan", "deutan", "tritan"])
def test_roles_stay_apart_under_colour_vision_deficiency(name: str, cvd: str | None) -> None:
    # Achieved minimum is 15.4 (paper, protan and deutan). The limits are 15 and 12.
    theme = load_theme(name)
    labs = {role: lab(style.color, cvd) for role, style in theme.roles.items()}
    roles = list(labs)
    worst = min(delta_e(labs[p], labs[q]) for i, p in enumerate(roles) for q in roles[i + 1 :])
    assert worst >= (15 if cvd is None else 12), (name, cvd, round(worst, 1))


@pytest.mark.parametrize("name", THEMES)
def test_status_and_selection_are_not_role_hues(name: str) -> None:
    theme = load_theme(name)
    c = theme.colors
    if theme.role_hue:
        role_labs = [lab(style.color) for style in theme.roles.values()]
        for key in STATUS:
            mark = getattr(theme.status, key)
            nearest = min(delta_e(lab(mark), other) for other in role_labs)
            assert nearest >= 24.6, (name, key, round(nearest, 1))
        assert c.select not in _role_pool(name), "selection never uses a role hue"
    # Selection never uses a status colour, a mark colour with hue, or the accent.
    # Themes without an accent (print, terminal-tui) track with ink.
    if name in MONOCHROME:  # status and selection are ink. Word, shape and weight tell them apart
        return
    assert c.select not in {getattr(theme.status, key) for key in (*STATUS, "unknown")}
    marks = {getattr(theme.marks, key) for key in MARKS}
    if len(marks) > 1:
        assert c.select not in marks
    if c.track != c.ink:
        assert c.select != c.track, name


@pytest.mark.parametrize("name", THEMES)
def test_dash_patterns(name: str) -> None:
    theme = load_theme(name)
    assert theme.role("spatial").dash == ""
    for role, style in theme.roles.items():
        if not style.dash:
            continue
        parts = [float(p) for p in style.dash.split()]
        assert len(parts) % 2 == 0, (name, role)
        assert all(p > 0 for p in parts), (name, role)


@pytest.mark.parametrize("name", THEMES)
def test_initials_differ_without_case(name: str) -> None:
    initials = [style.initial for style in load_theme(name).roles.values()]
    assert all(len(i) == 1 for i in initials)
    assert len({i.lower() for i in initials}) == len(initials)


def test_second_channel_is_shared_by_all_themes() -> None:
    """A role keeps its dash and initial in every theme."""
    reference = load_theme("paper").roles
    for name in THEMES[1:]:
        for role, style in load_theme(name).roles.items():
            assert style.dash == reference[role].dash, (name, role)
            assert style.initial == reference[role].initial, (name, role)
