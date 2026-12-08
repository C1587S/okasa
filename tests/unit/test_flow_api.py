"""Authoring API: the Python path and the file path give the same spec."""

from __future__ import annotations

from pathlib import Path

import pytest

import okasa as dt
from okasa.spec import SpecError


def build() -> dt.Flow:
    flow = dt.Flow("Spatial aggregation", source="spatial_aggregation@c700662")
    x = flow.data("leaves", dims=["hierid", "year", "batch", "gcm", "rcp"], glyph="tensor")
    w = flow.data("weights", dims=["hierid", "gid_1"], glyph="matrix", normalization="per_source")
    y = flow.op(
        "apply_weights",
        inputs={"values": x, "weights": w},
        contract={"hierid": "gid_1"},
        symbol="Σ",
    )
    z = flow.op(
        "pooled_quantiles",
        inputs=[y],
        reduce=["year", "batch", "gcm"],
        introduce=["window", "quantile"],
        symbol="Q",
    )
    flow.data("output", inputs=[z], glyph="table")
    flow.stage("Apply", [x, w, y])
    flow.dimension("hierid", 24378, label="impact region")
    return flow


def test_python_api_builds_a_valid_spec() -> None:
    flow = build()
    spec = flow.spec
    assert spec.id == "spatial_aggregation"
    assert (
        spec.provenance.repository == "spatial_aggregation" and spec.provenance.commit == "c700662"
    )
    assert [e.key for e in spec.edges][:2] == [
        "leaves->apply_weights:values",
        "weights->apply_weights:weights",
    ]
    model = flow.model()
    assert model.node("output").dim_names == ("gid_1", "rcp", "window", "quantile")
    assert model.node("leaves").dim("hierid").size == 24378


def test_spec_file_round_trip(tmp_path) -> None:
    flow = build()
    for name in ("flow.yaml", "flow.json"):
        path = flow.save(tmp_path / name)
        again = dt.load(path)
        assert isinstance(again, dt.Flow)
        assert again.spec == flow.spec
        assert again.to_yaml() == flow.to_yaml()


def test_errors_are_raised_early_and_name_the_node() -> None:
    flow = dt.Flow("t")
    flow.data("a", dims=["x"])
    with pytest.raises(SpecError, match="duplicate node id 'a'"):
        flow.data("a")
    with pytest.raises(SpecError, match="node 'b'.*not a valid dimension name"):
        flow.data("b", dims=["not valid"])
    flow.op("c", inputs=["a", "ghost"])
    with pytest.raises(SpecError, match="unknown source node 'ghost'"):
        _ = flow.spec
    with pytest.raises(ValueError, match="unknown status"):
        flow.check("x", "maybe")


def test_variant_set_from_flows(tmp_path) -> None:
    def chain(title: str, keep: bool) -> dt.Flow:
        flow = dt.Flow(title)
        a = flow.data("input", dims=["batch", "year"], stage="input")
        if keep:
            flow.data("reduced", dims=["batch", "year"], inputs=[a], stage="reduced")
        else:
            m = flow.op("mean", inputs=[a], reduce="batch", symbol="μ")
            flow.data("reduced", inputs=[m], stage="reduced")
        return flow

    vs = dt.VariantSet.from_flows(
        "Two variants",
        {"input": "input", "reduced": "reduced damages"},
        {"standard": chain("Standard", False), "quantreg": chain("Quantile regression", True)},
        variant_notes={"quantreg": "batch is kept"},
    )
    assert vs.variant_ids == ["standard", "quantreg"]
    model = vs.model()
    assert model.added("quantreg", "reduced") == ("batch",)
    assert model.variant("quantreg").note == "batch is kept"
    again = dt.load(vs.save(tmp_path / "variants.yaml"))
    assert isinstance(again, dt.VariantSet) and again.spec == vs.spec


def test_data_extra_is_named_when_missing(monkeypatch) -> None:
    import builtins
    import sys

    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name in ("xarray", "pandas"):
            raise ImportError(f"No module named {name!r}")
        return real_import(name, *args, **kwargs)

    for name in [m for m in sys.modules if m == "okasa.data" or m.startswith("okasa.data.")]:
        monkeypatch.delitem(sys.modules, name)
    monkeypatch.setattr(builtins, "__import__", fake_import)
    with pytest.raises(ImportError, match=r'needs the "data" extra.*okasa\[data\]'):
        dt.open("anything.zarr")


def test_caveats_survive_minimal_detail() -> None:
    flow = dt.Flow("Caveats")
    a = flow.data("a", dims=["x"])
    flow.op("step", [a], reduce="x", symbol="Σ")
    flow.note("A note for full detail only.")
    flow.caveat("Not found in the source at this commit.")
    full = flow.to_svg(layout="lanes")
    minimal = flow.to_svg(layout="lanes", detail="minimal")
    assert "A note for full detail only." in full and "Not found in the source" in full
    assert "A note for full detail only." not in minimal
    assert "Not found in the source at this commit." in minimal
    assert flow.spec.caveats == ["Not found in the source at this commit."]
    assert "caveats:" in flow.to_yaml()


def test_labels_in_other_scripts_get_their_own_ids() -> None:
    flow = dt.Flow("数据流")
    a = flow.data("海面温度", dims=["time"])
    b = flow.data("降水量", dims=["time"])
    c = flow.op("平均", inputs=[a, b])
    assert [a, b, c] == ["node", "node_2", "node_3"]
    assert "海面温度" in flow.to_svg() and "降水量" in flow.to_svg()
    # a name with ASCII letters keeps the strict rule: the same id twice is an error
    flow.data("SST 海面")
    with pytest.raises(SpecError, match="Pass id= to give this node its own id"):
        flow.data("SST 温度")


def test_an_empty_flow_renders_in_every_layout_and_format() -> None:
    flow = dt.Flow("empty")
    for layout in flow.layouts():
        assert flow.to_svg(layout=layout).startswith("<svg")
    assert flow.to_png()[:4] == b"\x89PNG"
    assert flow.to_pdf()[:4] == b"%PDF"
    assert '"type": "excalidraw"' in flow.to_excalidraw()


def test_a_width_that_is_not_positive_is_refused() -> None:
    flow = dt.load(Path(__file__).resolve().parents[2] / "examples" / "quickstart" / "spec.yaml")
    for width in (0, -5):
        with pytest.raises(ValueError, match="width must be a positive number of pixels"):
            flow.to_svg(layout="graph", width=width)
