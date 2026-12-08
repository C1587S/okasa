"""The shade scale of a worked example: lightness linear in the value, without hue.

Colours mix in CIELAB (D65), on the straight line from ``ramp.low`` to ``ramp.high``,
so lightness L* is linear in the value and no hue appears. The mix is the only place a
colour is computed. A float here is a colour channel, never a toy value.
"""

from __future__ import annotations

from fractions import Fraction

__all__ = ["domain", "hex_to_lab", "lab_to_hex", "lightness", "mix", "position", "swatches"]

_WHITE = (0.95047, 1.0, 1.08883)
_EPS = 216 / 24389
_KAPPA = 24389 / 27


def _to_linear(c: float) -> float:
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def _from_linear(c: float) -> float:
    c = min(1.0, max(0.0, c))
    return 12.92 * c if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055


def hex_to_lab(color: str) -> tuple[float, float, float]:
    """Convert ``#RRGGBB`` to CIELAB (D65)."""
    r, g, b = (_to_linear(int(color[i : i + 2], 16) / 255) for i in (1, 3, 5))
    x = 0.4124564 * r + 0.3575761 * g + 0.1804375 * b
    y = 0.2126729 * r + 0.7151522 * g + 0.0721750 * b
    z = 0.0193339 * r + 0.1191920 * g + 0.9503041 * b

    def f(t: float) -> float:
        return t ** (1 / 3) if t > _EPS else (_KAPPA * t + 16) / 116

    fx, fy, fz = f(x / _WHITE[0]), f(y / _WHITE[1]), f(z / _WHITE[2])
    return 116 * fy - 16, 500 * (fx - fy), 200 * (fy - fz)


def lab_to_hex(lab: tuple[float, float, float]) -> str:
    """Convert CIELAB (D65) to ``#RRGGBB``, rounded to the nearest channel value."""
    L, a, b = lab
    fy = (L + 16) / 116
    fx, fz = fy + a / 500, fy - b / 200

    def inverse(t: float) -> float:
        return t**3 if t**3 > _EPS else (116 * t - 16) / _KAPPA

    x = inverse(fx) * _WHITE[0]
    y = (inverse(fy) if L > _KAPPA * _EPS else L / _KAPPA) * _WHITE[1]
    z = inverse(fz) * _WHITE[2]
    r = 3.2404542 * x - 1.5371385 * y - 0.4985314 * z
    g = -0.9692660 * x + 1.8760108 * y + 0.0415560 * z
    bl = 0.0556434 * x - 0.2040259 * y + 1.0572252 * z
    return "#" + "".join(f"{round(_from_linear(c) * 255):02X}" for c in (r, g, bl))


def lightness(color: str) -> float:
    """CIELAB L* of a colour."""
    return hex_to_lab(color)[0]


def mix(low: str, high: str, t: float) -> str:
    """The colour at position ``t`` from 0 (``low``) to 1 (``high``), on the line in CIELAB."""
    if t <= 0:
        return low
    if t >= 1:
        return high
    a, b = hex_to_lab(low), hex_to_lab(high)
    return lab_to_hex(
        (a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1]), a[2] + t * (b[2] - a[2]))
    )


def domain(values: list[Fraction]) -> tuple[Fraction, Fraction]:
    """The domain of a quantity: from min(0, smallest value) to the largest value."""
    if not values:
        return Fraction(0), Fraction(0)
    return min(Fraction(0), min(values)), max(values)


def position(value: Fraction, lo: Fraction, hi: Fraction) -> float:
    """Where a value sits in its domain, from 0 to 1. A domain of one point gives 0."""
    if hi <= lo:
        return 0.0
    return float((value - lo) / (hi - lo))


def swatches(low: str, high: str, count: int = 5) -> list[str]:
    """The colours of the shade key: ``count`` steps from ``low`` to ``high``."""
    return [mix(low, high, i / (count - 1)) for i in range(count)]
