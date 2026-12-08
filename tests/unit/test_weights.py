"""Worked example of weighted aggregation. All numbers are synthetic."""

from __future__ import annotations

import pytest

from okasa.semantics.weights import aggregate, aggregate_ratio, normalization

# W[source][destination], per source: each row sums to one.
W = [[0.80, 0.20, 0.00], [0.30, 0.60, 0.10], [0.00, 0.40, 0.60], [0.00, 0.00, 1.00]]
X = [100.0, 80.0, 60.0, 40.0]


def test_extensive_worked_example() -> None:
    assert normalization(W) == "per_source"
    y = aggregate(W, X, "extensive")
    assert y == pytest.approx([104.0, 92.0, 84.0])
    assert sum(y) == pytest.approx(sum(X)) == pytest.approx(280.0)  # totals are conserved


def test_intensive_needs_per_destination_weights() -> None:
    with pytest.raises(ValueError, match="intensive aggregation needs per_destination weights"):
        aggregate(W, X, "intensive")
    # an independent per-destination fixture: each column sums to one
    per_destination = [[0.5, 0.0], [0.5, 0.25], [0.0, 0.75]]
    assert normalization(per_destination) == "per_destination"
    rates = [10.0, 20.0, 40.0]
    assert aggregate(per_destination, rates, "intensive") == pytest.approx([15.0, 35.0])
    with pytest.raises(ValueError, match="extensive aggregation needs per_source weights"):
        aggregate(per_destination, rates, "extensive")


def test_ratio_is_sum_over_sum_then_divide() -> None:
    deaths = [10.0, 40.0, 30.0, 20.0]
    population = [1000.0, 2000.0, 1000.0, 4000.0]
    ratio = aggregate_ratio(W, deaths, population)
    top = aggregate(W, deaths)
    bottom = aggregate(W, population)
    assert ratio == pytest.approx([t / b for t, b in zip(top, bottom, strict=True)])
    # it is not the weighted average of the source ratios
    naive = aggregate(W, [d / p for d, p in zip(deaths, population, strict=True)])
    assert ratio != pytest.approx(naive)


def test_shape_mismatch_is_an_error() -> None:
    with pytest.raises(ValueError, match="4 sources but there are 2 values"):
        aggregate(W, [1.0, 2.0])
