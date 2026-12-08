"""Shared fixtures. All data here is synthetic."""

from __future__ import annotations

from typing import Any

import pytest

import okasa as dt


def aggregation_dict() -> dict[str, Any]:
    """A small flow: leaves and weights, weighted contraction, pooled quantiles."""
    return {
        "id": "aggregation",
        "title": "Spatial aggregation (synthetic)",
        "dimensions": {"hierid": {"size": 24378, "label": "impact region"}},
        "nodes": [
            {"id": "leaves", "dims": ["hierid", "year", "batch", "gcm", "rcp"]},
            {
                "id": "weights",
                "dims": ["hierid", "gid_1"],
                "glyph": "matrix",
                "normalization": "per_source",
            },
            {
                "id": "apply",
                "kind": "op",
                "symbol": "Σ",
                "inputs": ["leaves", "weights"],
                "transform": {"contract": {"hierid": "gid_1"}},
            },
            {"id": "aggregated", "inputs": ["apply"]},
            {
                "id": "stats",
                "kind": "op",
                "symbol": "Q",
                "inputs": ["aggregated"],
                "transform": {
                    "reduce": ["year", "batch", "gcm"],
                    "introduce": ["window"],
                    "quantiles": [0.05, 0.5, 0.95],
                },
            },
            {"id": "out", "inputs": ["stats"], "glyph": "table"},
        ],
        "groups": [
            {
                "id": "s1",
                "kind": "stage",
                "label": "Apply",
                "members": ["leaves", "weights", "apply"],
            },
            {"id": "s2", "kind": "stage", "label": "Summarize", "members": ["stats", "out"]},
        ],
    }


def variants_dict() -> dict[str, Any]:
    """A two-variant set: a mean over batch versus keeping batch."""

    def chain(keep_batch: bool) -> list[dict[str, Any]]:
        reduced = ["batch", "year"] if keep_batch else ["year"]
        nodes: list[dict[str, Any]] = [
            {"id": "input", "stage": "input", "dims": ["batch", "year"]},
        ]
        if not keep_batch:
            nodes.append(
                {
                    "id": "mean",
                    "kind": "op",
                    "symbol": "μ",
                    "inputs": ["input"],
                    "transform": {"reduce": ["batch"]},
                }
            )
        nodes.append(
            {
                "id": "reduced",
                "stage": "reduced",
                "dims": reduced,
                "inputs": ["input" if keep_batch else "mean"],
            }
        )
        nodes.append(
            {
                "id": "fit",
                "kind": "op",
                "symbol": "f",
                "inputs": ["reduced"],
                "transform": {
                    "reduce": ["batch"] if keep_batch else [],
                    "introduce": ["q"] if keep_batch else [],
                },
            }
        )
        nodes.append({"id": "coef", "stage": "coef", "inputs": ["fit"]})
        return nodes

    return {
        "kind": "variants",
        "id": "two-variants",
        "title": "Two variants (synthetic)",
        "stages": [{"id": "input"}, {"id": "reduced"}, {"id": "coef", "label": "coefficients"}],
        "variants": [
            {"id": "standard", "label": "Standard", "nodes": chain(False)},
            {"id": "quantreg", "label": "Quantile regression", "nodes": chain(True)},
        ],
    }


@pytest.fixture
def aggregation() -> dt.Flow:
    from okasa.spec import from_dict

    spec = from_dict(aggregation_dict())
    assert isinstance(spec, dt.FlowSpec)
    return dt.Flow.from_spec(spec)


@pytest.fixture
def variants() -> dt.VariantSet:
    from okasa.spec import from_dict

    spec = from_dict(variants_dict())
    assert isinstance(spec, dt.VariantSetSpec)
    return dt.VariantSet(spec)
