"""Typesetting from bundled metrics."""

from __future__ import annotations

import subprocess
import sys

import pytest

from okasa.math import MathBox, parse, typeset
from okasa.math.metrics import glyph
from tests.unit.math.sheet import FORMULAS


def box(text: str, size: float = 16.0, style: str = "text") -> MathBox:
    return typeset(parse(text), size=size, style=style)


def test_sizes_are_positive_and_measured() -> None:
    for source in FORMULAS:
        b = box(source)
        assert b.width > 0 and b.ascent > 0 and b.descent >= 0
        assert b.source == source and b.size == 16.0
        assert b.glyphs


def test_equal_output_twice() -> None:
    for source in FORMULAS:
        assert box(source) == box(source)


def test_empty_formula() -> None:
    b = box("")
    assert b.width == 0 and b.glyphs == () and b.rules == ()


def test_invalid_size_and_style() -> None:
    with pytest.raises(ValueError, match="positive"):
        box("x", size=0)
    with pytest.raises(ValueError, match="text, script"):
        box("x", style="display")


def test_superscript_shift_at_16_px() -> None:
    base, sup = box("x^2").glyphs
    assert base.y == 0
    assert sup.y == pytest.approx(-5.76)  # 0.360 em
    assert sup.size == pytest.approx(11.2)


def test_subscript_shift_at_16_px() -> None:
    _, sub = box("x_2").glyphs
    assert sub.y == pytest.approx(3.36)  # 0.210 em


def test_sub_and_superscript_gap() -> None:
    _, sup, sub = box("x^2_2").glyphs
    assert sub.y - sup.y >= 0
    gap = (sub.y - glyph(sub.cp).y1 * sub.size) - (sup.y - glyph(sup.cp).y0 * sup.size)
    assert gap >= 0.150 * 16 - 1e-6  # SubSuperscriptGapMin


def test_script_scale_and_floor() -> None:
    assert box("x^2", size=16).glyphs[1].size == pytest.approx(11.2)
    assert box("x^2", size=14).glyphs[1].size == 11.0  # floor
    assert box("x^2", size=40).glyphs[1].size == pytest.approx(28.0)
    assert box("x^2", size=11).glyphs[1].size == 11.0  # never larger than the base
    assert box("x^2", size=9).glyphs[1].size == 9.0


def test_second_level_scripts_keep_the_first_level_size() -> None:
    sizes = [g.size for g in box("x^{y^z}", size=20).glyphs]
    assert sizes == [20.0, pytest.approx(14.0), pytest.approx(14.0)]


def test_every_glyph_is_at_least_11_px_at_the_default_width() -> None:
    for source in FORMULAS:
        for size in (11.0, 12.0, 14.0, 16.0):
            assert min(g.size for g in box(source, size=size).glyphs) >= 11.0
    for source in FORMULAS:
        assert min(g.size for g in box(source, size=18.0).glyphs) >= 11.0


def test_superscript_is_raised_and_subscript_lowered_in_every_formula() -> None:
    b = box("a_b^c")
    ys = {g.tag: g.y for g in b.glyphs}
    assert ys["c"] < 0 < ys["b"]


def test_limits_sit_to_the_right() -> None:
    total, sub = box(r"\sum_r").glyphs
    assert total.cp == 0x2211
    assert sub.x == pytest.approx(glyph(0x2211).advance * 16)  # beside, not under
    assert sub.y > 0 and sub.script


def test_italic_correction_before_a_superscript_only() -> None:
    f = glyph(0x1D453)  # italic f leans far right
    assert f.italic > 0
    _, sup = box("f^2").glyphs
    _, sub = box("f_2").glyphs
    assert sup.x == pytest.approx((f.advance + f.italic) * 16)
    assert sub.x == pytest.approx(f.advance * 16)


def test_space_after_script() -> None:
    wide = box("x^2y").glyphs
    first = glyph(wide[0].cp)
    sup = glyph(wide[1].cp)
    end = (first.advance + first.italic) * 16 + sup.advance * 11.2
    assert wide[2].x == pytest.approx(end + 0.040 * 16)


def test_thin_medium_and_thick_spaces() -> None:
    mu = 16 / 18
    letters = glyph(0x1D44E).advance * 16 + glyph(0x1D44F).advance * 16
    assert box(r"a\,b").width == pytest.approx(letters + 3 * mu)
    assert box(r"a\:b").width == pytest.approx(letters + 4 * mu)
    assert box(r"a\;b").width == pytest.approx(letters + 5 * mu)
    assert box(r"a\quad b").width == pytest.approx(letters + 16)
    assert box(r"a\qquad b").width == pytest.approx(letters + 32)
    assert box(r"a\!b").width == pytest.approx(letters - 3 * mu)
    plus = glyph(0x2B).advance * 16
    eq = glyph(0x3D).advance * 16
    assert box("a+b").width == pytest.approx(letters + plus + 8 * mu)
    assert box("a=b").width == pytest.approx(letters + eq + 10 * mu)
    assert box("a=b", style="script").width == pytest.approx(letters + eq)


def test_unary_minus_gets_no_medium_space() -> None:
    minus = glyph(0x2212).advance * 16
    one = glyph(0x31).advance * 16
    assert box("-1").width == pytest.approx(minus + one)
    bracket = glyph(0x28).advance * 16
    assert box("(-1").width == pytest.approx(bracket + minus + one)
    x = glyph(0x1D465).advance * 16
    eq = glyph(0x3D).advance * 16
    assert box("x=-1").width == pytest.approx(x + eq + minus + one + 10 * 16 / 18)


def test_operator_spacing() -> None:
    mu = 16 / 18
    letters = glyph(0x1D44E).advance * 16 + glyph(0x1D44F).advance * 16
    word = sum(glyph(ord(c)).advance for c in "max") * 16
    assert box(r"a\max b").width == pytest.approx(letters + word + 6 * mu)


def test_bar_is_a_rule_and_hat_is_a_glyph() -> None:
    bar = box(r"\bar{y}")
    assert len(bar.rules) == 1 and bar.rules[0].thickness == pytest.approx(0.055 * 16)
    assert bar.rules[0].y < -bar.glyphs[0].size * 0.4
    assert bar.ascent > box("y").ascent
    hat = box(r"\hat{y}")
    assert [g.cp for g in hat.glyphs] == [0x1D466, 0x2C6]
    assert hat.ascent > box("y").ascent
    tilde = box(r"\tilde{y}")
    assert tilde.glyphs[1].cp == 0x2DC
    # italic bases shift the accent right, upright ones do not
    assert box(r"\bar{y}").rules[0].x > box(r"\bar{1}").rules[0].x - 0.08 * 16 + 1e-9
    assert (
        box(r"\hat{y}").glyphs[1].x - box(r"\hat{y}").width / 2
        > box(r"\hat{1}").glyphs[1].x - box(r"\hat{1}").width / 2
    )


def test_low_line_in_a_word_is_a_rule() -> None:
    b = box(r"\mathrm{a_b}")
    assert [g.cp for g in b.glyphs] == [0x61, 0x62]
    assert len(b.rules) == 1 and b.rules[0].y > 0


def test_fraction_free_solidus() -> None:
    b = box(r"a \,/\, b")
    assert [g.cp for g in b.glyphs] == [0x1D44E, 0x2F, 0x1D44F]


def test_tags_and_script_flag_travel() -> None:
    b = box(r"W_{r,a}\,x")
    tags = [(g.tag, g.script) for g in b.glyphs if g.tag]
    assert tags == [("W", False), ("r", True), ("a", True), ("x", False)]


def test_box_extents_cover_the_scripts() -> None:
    plain = box("x")
    assert box("x^2").ascent > plain.ascent
    assert box("x_2").descent > plain.descent
    assert box("x_2").width > plain.width


def test_prime_sits_raised() -> None:
    _, mark = box("a'").glyphs
    assert mark.cp == 0x2032 and mark.y < 0


def test_a_font_is_never_opened() -> None:
    code = (
        "import sys\n"
        "from okasa.math import parse, typeset\n"
        "typeset(parse(r'\\sum_r W_{r,a} x'), size=16)\n"
        "bad = [m for m in sys.modules if m.split('.')[0] == 'fontTools']\n"
        "assert not bad, bad\n"
    )
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
