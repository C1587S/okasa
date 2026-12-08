"""Reference arithmetic for weighted aggregation, on small lists.

This is not an execution engine. It exists so that worked examples in figures
and in tests are computed, not typed by hand. The convention is
``W[source][destination]``.

- ``extensive`` (totals): ``y[a] = Σᵣ W[r][a] · x[r]`` with per-source weights,
  ``Σₐ W[r][a] = 1`` for each source ``r``. Totals are conserved.
- ``intensive`` (averages): the same sum with per-destination weights,
  ``Σᵣ W[r][a] = 1`` for each destination ``a``.
- ``ratio``: aggregate numerator and denominator as totals, then divide.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Literal

__all__ = ["aggregate", "aggregate_ratio", "normalization"]

Matrix = Sequence[Sequence[float]]
_TOL = 1e-9


def normalization(weights: Matrix) -> Literal["per_source", "per_destination", "both", "none"]:
    """Say which axis of a weight matrix sums to one."""
    rows = all(abs(sum(row) - 1.0) < _TOL for row in weights)
    cols = all(abs(sum(col) - 1.0) < _TOL for col in zip(*weights, strict=True))
    if rows and cols:
        return "both"
    if rows:
        return "per_source"
    if cols:
        return "per_destination"
    return "none"


def aggregate(
    weights: Matrix, values: Sequence[float], kind: Literal["extensive", "intensive"] = "extensive"
) -> list[float]:
    """Aggregate source values to destinations.

    Raises
    ------
    ValueError
        When the kind and the normalization of the weights do not match.
    """
    if len(weights) != len(values):
        raise ValueError(f"weights have {len(weights)} sources but there are {len(values)} values")
    found = normalization(weights)
    needed = "per_source" if kind == "extensive" else "per_destination"
    if found not in (needed, "both"):
        raise ValueError(
            f"{kind} aggregation needs {needed} weights, but the weights are normalized {found}"
        )
    return [
        sum(row[a] * x for row, x in zip(weights, values, strict=True))
        for a in range(len(weights[0]))
    ]


def aggregate_ratio(
    weights: Matrix, numerator: Sequence[float], denominator: Sequence[float]
) -> list[float]:
    """Aggregate a ratio: sum the numerator, sum the denominator, then divide."""
    top = aggregate(weights, numerator, "extensive")
    bottom = aggregate(weights, denominator, "extensive")
    return [t / b for t, b in zip(top, bottom, strict=True)]
