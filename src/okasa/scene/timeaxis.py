"""Time axis helpers: nice tick steps and short duration text.

Used by the ``timeline`` layout. Times are seconds.
"""

from __future__ import annotations

__all__ = ["format_duration", "nice_step", "nice_ticks", "tick_label"]

_MIN = 60.0
_HOUR = 3600.0
_DAY = 86400.0

#: Tick steps in seconds: 1, 2, 5, 10, 15, 30 min, 1, 2, 3, 6, 12 h, 1, 2, 5, 10, 30 days.
_STEPS = tuple(
    s
    for s in (
        _MIN,
        2 * _MIN,
        5 * _MIN,
        10 * _MIN,
        15 * _MIN,
        30 * _MIN,
        _HOUR,
        2 * _HOUR,
        3 * _HOUR,
        6 * _HOUR,
        12 * _HOUR,
        _DAY,
        2 * _DAY,
        5 * _DAY,
        10 * _DAY,
        30 * _DAY,
    )
)


def format_duration(seconds: float) -> str:
    """Return a duration as short text, for example ``45 s``, ``11 min 30 s`` or ``1 h 03 min``.

    Under one hour seconds are kept. From one hour the value is rounded to whole
    minutes. From one day it is written as days and hours.
    """
    total = max(0, round(seconds))
    if total < 60:
        return f"{total} s"
    if total < 3600:
        minutes, rest = divmod(total, 60)
        return f"{minutes} min {rest} s" if rest else f"{minutes} min"
    minutes_total = round(total / 60)
    if minutes_total < 1440:
        hours, minutes = divmod(minutes_total, 60)
        return f"{hours} h {minutes:02d} min" if minutes else f"{hours} h"
    hours_total = round(minutes_total / 60)
    days, hours = divmod(hours_total, 24)
    return f"{days} d {hours:02d} h" if hours else f"{days} d"


def nice_step(span_seconds: float, max_ticks: int = 8) -> float:
    """Return the smallest nice step that gives at most ``max_ticks`` intervals."""
    span = max(float(span_seconds), 1.0)
    for step in _STEPS:
        if span / step <= max_ticks:
            return step
    return _STEPS[-1] * max(1.0, float(int(span / (_STEPS[-1] * max_ticks)) + 1))


def nice_ticks(span_seconds: float, max_ticks: int = 8) -> list[float]:
    """Return tick positions in seconds from ``0`` up to the span, at a nice step."""
    span = max(float(span_seconds), 0.0)
    step = nice_step(span, max_ticks)
    count = int(span // step + 1e-9)
    return [k * step for k in range(count + 1)]


def tick_label(seconds: float, step: float) -> str:
    """Return the label of a tick: ``0``, ``30 min``, ``1 h 30 min``, ``2 h`` or ``1 d``."""
    if seconds <= 0:
        return "0"
    if step >= _DAY:
        return f"{seconds / _DAY:g} d"
    if step >= _HOUR:
        return f"{seconds / _HOUR:g} h"
    return format_duration(seconds)
