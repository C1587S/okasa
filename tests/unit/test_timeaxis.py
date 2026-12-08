"""Time axis helpers: nice ticks and duration text."""

from __future__ import annotations

import pytest

from okasa.scene.timeaxis import format_duration, nice_step, nice_ticks, tick_label


@pytest.mark.parametrize(
    ("seconds", "text"),
    [
        (0, "0 s"),
        (45, "45 s"),
        (690, "11 min 30 s"),
        (600, "10 min"),
        (3780, "1 h 03 min"),
        (7200, "2 h"),
        (7080, "1 h 58 min"),
        (3599.6, "1 h"),
        (93600, "1 d 02 h"),
        (86400, "1 d"),
        (-5, "0 s"),
    ],
)
def test_format_duration(seconds: float, text: str) -> None:
    assert format_duration(seconds) == text


@pytest.mark.parametrize(
    ("span", "step"),
    [
        (300, 60),
        (3600, 600),
        (50000, 7200),
        (86400 * 3, 43200),
        (86400 * 30, 86400 * 5),
        (0, 60),
    ],
)
def test_nice_step(span: float, step: float) -> None:
    assert nice_step(span) == step


def test_nice_ticks_start_at_zero_and_stay_inside() -> None:
    ticks = nice_ticks(50000)
    assert ticks[0] == 0 and ticks[-1] <= 50000
    assert ticks == [0, 7200, 14400, 21600, 28800, 36000, 43200, 50400][: len(ticks)]
    assert len(ticks) == 7


def test_nice_ticks_of_a_huge_span_stay_bounded() -> None:
    assert len(nice_ticks(86400 * 4000)) < 200


def test_tick_labels() -> None:
    assert tick_label(0, 7200) == "0"
    assert tick_label(7200, 7200) == "2 h"
    assert tick_label(900, 900) == "15 min"
    assert tick_label(5400, 900) == "1 h 30 min"
    assert tick_label(86400 * 2, 86400) == "2 d"
