"""The concept vocabulary: ids, lookup, inference and unknown concepts."""

from __future__ import annotations

from typing import Any

import pytest

import okasa as dt
from okasa.spec import DataNode, ExternalNode, OpNode, Transform, from_dict
from okasa.vocab import (
    KINDS,
    check_concepts,
    concept_ids,
    format_concept,
    infer_concept,
    lookup,
    node_concept,
    vocabulary,
)
from tests.conftest import variants_dict


def test_lookup_and_kinds() -> None:
    assert len(vocabulary()) == 63 and KINDS == ("data", "operation", "domain")
    assert lookup("raster").kind == "data"  # type: ignore[union-attr]
    assert lookup("discounting").id == "discount"  # type: ignore[union-attr]
    assert lookup("parquet").id == "table"  # type: ignore[union-attr]
    assert lookup("rastr") is None
    assert len(concept_ids()) == 63 and concept_ids("operation")[0] == "load"
    with pytest.raises(ValueError, match="unknown concept kind 'thing'. Kinds: data, operation"):
        concept_ids("thing")


def _op(**transform: Any) -> OpNode:
    return OpNode(id="o", transform=Transform(**transform))


def _data(**fields: Any) -> DataNode:
    return DataNode(id="d", **fields)


#: The rule, case by case: node, inferred concept.
INFERENCE: list[tuple[str, DataNode | OpNode | ExternalNode, str | None]] = [
    ("contract", _op(contract={"hierid": "gid_1"}), "contract"),
    ("contract first", _op(contract={"a": "b"}, quantiles=[0.5, 0.9]), "contract"),
    ("quantile list", _op(reduce=["draw"], quantiles=[0.05, 0.5, 0.95]), "statistic"),
    ("one quantile", _op(reduce=["draw"], quantiles=0.5), "reduce"),
    ("reduce", _op(reduce=["year"]), "reduce"),
    ("select", _op(select={"rcp": "rcp45"}), "select"),
    ("select before rename", _op(select={"x": "a"}, rename={"y": "z"}), "select"),
    ("only rename", _op(rename={"old": "new"}), "rename"),
    ("rename and introduce", _op(rename={"old": "new"}, introduce=["k"]), None),
    ("unknown transform", _op(unknown=True), None),
    ("identity", _op(), None),
    ("parquet", _data(format="parquet"), "table"),
    ("csv", _data(format="CSV"), "table"),
    ("zarr", _data(format="zarr"), "array-store"),
    ("nc", _data(format="nc"), "array-store"),
    ("netcdf", _data(format="netcdf"), "array-store"),
    ("h5", _data(format=".h5"), "array-store"),
    ("tif", _data(format="tif"), "raster"),
    ("shp", _data(format="shp"), "vector"),
    ("toml", _data(format="toml"), "config"),
    ("yaml", _data(format="yaml"), "config"),
    ("json", _data(format="json"), "config"),
    (
        "matrix with normalization",
        _data(glyph="matrix", normalization="per_source"),
        "sparse-matrix",
    ),
    (
        "view glyph matrix",
        _data(view={"glyph": "matrix"}, normalization="per_destination"),
        "sparse-matrix",
    ),
    ("matrix without normalization", _data(glyph="matrix"), None),
    (
        "format before glyph",
        _data(format="csv", glyph="matrix", normalization="per_source"),
        "table",
    ),
    ("other format", _data(format="gaugeNNNNN.txt"), None),
    ("plain data", _data(dims=["x"]), None),
    ("external", ExternalNode(id="e"), None),
]


@pytest.mark.parametrize(("case", "node", "expected"), INFERENCE, ids=[c[0] for c in INFERENCE])
def test_infer_concept(
    case: str, node: DataNode | OpNode | ExternalNode, expected: str | None
) -> None:
    assert infer_concept(node) == expected


def test_type_glyph_takes_part_in_inference() -> None:
    node = _data(normalization="per_source")
    assert infer_concept(node) is None
    assert infer_concept(node, glyph="matrix") == "sparse-matrix"


def test_format_spellings() -> None:
    formats = ("nc4", "HDF5", "GeoTIFF", "shapefile", "yml", "", None)
    assert [format_concept(f) for f in formats] == [
        "array-store", "array-store", "raster", "vector", "config", None, None,
    ]  # fmt: skip


def test_node_concept() -> None:
    assert node_concept(_data(concept="discounting")) == "discount"
    assert node_concept(_data(concept="raster", format="csv")) == "raster"  # own concept wins
    assert node_concept(_data(concept="rastr", format="csv")) == "table"  # unknown: ignored


def test_unknown_concept_warns() -> None:
    flow = dt.Flow("Concepts (synthetic)", id="concepts")
    flow.data("a", dims=["x"], concept="rastr")
    flow.data("b", dims=["x"], concept="raster")
    ((node, message),) = check_concepts(flow.spec)
    assert node == "a"
    assert message.startswith(
        "node 'a': concept 'rastr' is not in the vocabulary and is ignored. Did you mean 'raster'"
    )
    assert "Concepts: raster, vector, table" in message
    flow.to_svg(None, "lanes")  # a newer spec still renders


def test_unknown_concept_in_a_variant_set() -> None:
    raw = variants_dict()
    raw["variants"][1]["nodes"][0]["concept"] = "nope"
    assert [n for n, _ in check_concepts(from_dict(raw))] == ["quantreg/input"]


def test_unknown_concept_is_a_warning_issue_on_the_model() -> None:
    flow = dt.Flow("Concepts (synthetic)", id="concepts")
    flow.data("a", dims=["x"], concept="rastr")
    issues = flow.model().issues
    assert [(i.severity, i.node) for i in issues] == [("warning", "a")]
