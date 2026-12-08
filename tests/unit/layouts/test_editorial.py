"""Tests of the editorial layout. All data is synthetic."""

from __future__ import annotations

from pathlib import Path

import pytest

import okasa as dt
from okasa.backends.svg import to_svg
from okasa.layouts import get_layout
from okasa.scene.primitives import Glyph, Group, Line, Scene, Text
from okasa.semantics.model import BoundData
from okasa.testing import check_scene, check_svg, text_overlaps
from okasa.themes import load_theme

# v0.2 layout tests read the frozen v0.2 copies of the examples that moved to 0.3
# (tests/unit/v02_copies.py). tests/integration covers the 0.3 examples.
from tests.unit.v02_copies import example_spec

ROOT = Path(__file__).resolve().parents[3]
EXAMPLES = ["quickstart", "aggregation", "method_stages", "surge_array"]


def _load(name: str) -> dt.Flow:
    doc = dt.load(example_spec(name))
    assert isinstance(doc, dt.Flow)
    return doc


def _texts(scene: Scene) -> list[str]:
    return [t.plain for t, _ in scene.texts()]


def _joined(scene: Scene) -> str:
    return "\n".join(_texts(scene))


def _groups(scene: Scene, role: str) -> list[Group]:
    return [i for i, _, _ in scene.walk() if isinstance(i, Group) and i.role == role]


@pytest.mark.parametrize("name", EXAMPLES)
@pytest.mark.parametrize("detail", ["full", "minimal"])
def test_every_node_and_edge_is_drawn(name: str, detail: str) -> None:
    flow = _load(name)
    scene = flow.scene(layout="editorial", detail=detail)
    model = flow.model()
    boxes = scene.node_boxes()
    assert set(boxes) == {n.id for n in model.nodes}
    ids = list(boxes)
    for i, a in enumerate(ids):
        for b in ids[i + 1 :]:
            assert not boxes[a].overlaps(boxes[b], tolerance=0.5), (a, b)
    edges: set[str] = set()
    for g in _groups(scene, "edge"):  # an edge merged into a one_of frame lists its model edges
        edges.update(
            g.data["edges"].split(",")
            if "edges" in g.data
            else [f"{g.data['source']}->{g.data['target']}"]
        )
    assert {k.split(":")[0] for k in edges} == {f"{e.source}->{e.target}" for e in model.edges}
    check_scene(scene)


def test_glyphs_stand_free_for_data_nodes(aggregation: dt.Flow) -> None:
    model = aggregation.model()
    scene = get_layout("editorial")().build(model, detail="full", theme=load_theme("light"))
    glyphs = [i for i, _, _ in scene.walk() if isinstance(i, Glyph)]
    assert len(glyphs) == sum(1 for n in model.nodes if n.is_data)
    assert {g.kind for g in glyphs} >= {"matrix", "tensor", "table"}


def test_ledger_lists_dimensions_and_nodes(aggregation: dt.Flow) -> None:
    scene = aggregation.scene(layout="editorial")
    text = _joined(scene)
    assert "Shape ledger" in text and "sizes declared. · = not a dimension of the array" in text
    ledger = _groups(scene, "ledger")[0]
    cells = [t.plain for t in ledger.children if hasattr(t, "plain")]
    model = aggregation.model()
    for dim in model.dims:
        assert dim.name in cells
    for node in model.nodes:
        if not node.is_op:
            assert any(c in node.short for c in cells if c) or node.short in " ".join(cells)
    assert "24,378" in cells and "?" in cells and "·" in cells


def test_minimal_detail_drops_extras() -> None:
    flow = _load("aggregation")
    scene = flow.scene(layout="editorial", detail="minimal")
    text = _joined(scene)
    assert not _groups(scene, "ledger") and not _groups(scene, "notation")
    assert "Shape ledger" not in text
    body = "\n".join(
        t
        for g in _groups(scene, "node")
        for t in [x.plain for x in g.children if hasattr(x, "plain")]
    )
    assert "24,378" not in body and " ?" not in body
    for dim in flow.model().dims:
        assert dim.name in text
    assert "not additive" in text
    assert "intersect · measure" not in text


def test_ledger_option_can_be_switched_off(aggregation: dt.Flow) -> None:
    assert not _groups(aggregation.scene(layout="editorial", ledger=False), "ledger")


def test_weights_state_their_normalization() -> None:
    text = _joined(_load("aggregation").scene(layout="editorial"))
    assert "Σₐ W[r,a] = 1 for each source r" in text
    assert "rows" in text and "cols" in text


def test_stage_headings_and_groups() -> None:
    scene = _load("aggregation").scene(layout="editorial")
    text = _joined(scene)
    assert {"a", "b", "c"} <= set(_texts(scene))
    assert "Build weights" in text and "Summarize" in text
    assert "one of" in text and "or" in _texts(scene)
    stages = [g for g in _groups(scene, "group") if g.data.get("kind") == "stage"]
    assert len(stages) == 3


def test_interleaved_stages_fall_back_to_tags() -> None:
    flow = dt.Flow("Interleaved (synthetic)")
    a = flow.data("A", ["x"])
    b = flow.data("B", ["x"], inputs=[a])
    c = flow.data("C", ["x"], inputs=[b])
    d = flow.data("D", ["x"], inputs=[c])
    flow.stage("one", [a, c])
    flow.stage("two", [b, d])
    scene = flow.scene(layout="editorial")
    assert "Stages" in _texts(scene)
    check_scene(scene)


def test_inspect_mode(aggregation: dt.Flow) -> None:
    aggregation.bind(
        "leaves", BoundData("ZARR", "leaves_synthetic.zarr", sizes={"hierid": 24378, "year": 5})
    )
    aggregation.check("weights sum to one", True, node="weights")
    aggregation.check("coverage", None, node="apply")
    aggregation.check("negative values", False, node="aggregated")
    scene = aggregation.scene(layout="editorial")
    text = _joined(scene)
    assert "Checks" in text
    for label in ("weights sum to one", "coverage", "negative values"):
        assert label in text
    assert "ZARR  leaves_synthetic.zarr" in text
    assert "declared in the spec · derived from the changes" in text
    ledger = _groups(scene, "ledger")[0]
    assert "5" in [t.plain for t in ledger.children if hasattr(t, "plain")]
    marks = [i for i, _, _ in scene.walk() if getattr(i, "text", None) == "?"]
    assert marks
    check_scene(scene)


def test_concept_mode_has_no_checks(aggregation: dt.Flow) -> None:
    text = _joined(aggregation.scene(layout="editorial"))
    assert "Checks" not in text and "ZARR" not in text


@pytest.mark.parametrize("name", EXAMPLES)
@pytest.mark.parametrize("detail", ["full", "minimal"])
def test_narrow_width(name: str, detail: str) -> None:
    scene = _load(name).scene(layout="editorial", detail=detail, width=700)
    check_scene(scene, max_width=700)
    assert scene.meta["direction"] == "LR"
    check_svg(to_svg(scene))


def test_direction_can_be_forced(aggregation: dt.Flow) -> None:
    lr = aggregation.scene(layout="editorial", direction="LR", width=700)
    tb = aggregation.scene(layout="editorial", direction="tb", width=700)
    assert lr.meta["direction"] == "LR" and tb.meta["direction"] == "TB"
    with pytest.raises(ValueError, match="direction"):
        aggregation.scene(layout="editorial", direction="up")


def test_output_is_deterministic() -> None:
    flow = _load("aggregation")
    assert to_svg(flow.scene(layout="editorial")) == to_svg(flow.scene(layout="editorial"))


def test_quickstart_text_does_not_collide() -> None:
    assert text_overlaps(_load("quickstart").scene(layout="editorial")) == []


@pytest.mark.parametrize("name", EXAMPLES)
def test_text_overlap_count(name: str) -> None:
    count = len(text_overlaps(_load(name).scene(layout="editorial")))
    print(f"{name}: {count} text overlaps")
    assert count == 0


@pytest.mark.parametrize("name", EXAMPLES)
@pytest.mark.parametrize("width", [None, 700])
def test_no_text_ends_with_an_ellipsis_in_full_detail(name: str, width: int | None) -> None:
    options = {} if width is None else {"width": width}
    scene = _load(name).scene(layout="editorial", detail="full", **options)
    cut = [t.plain for t, _ in scene.texts() if t.plain.endswith("…")]
    assert cut == []


@pytest.mark.parametrize("width", [None, 700])
def test_frame_tag_is_whole_and_carries_the_sublabel(width: int | None) -> None:
    options = {} if width is None else {"width": width}
    scene = _load("aggregation").scene(layout="editorial", detail="full", **options)
    frames = [
        i
        for i, _, _ in scene.walk()
        if isinstance(i, Group) and i.role == "group" and i.data.get("kind") == "one_of"
    ]
    tags = [" ".join(t.plain for t in _tag_texts(f) if t.plain) for f in frames]
    joined = [t for t in tags if "normalization" in t]
    assert joined and "a mismatch raises" in joined[0] and "…" not in joined[0]


def test_inspect_status_words_and_file_line_do_not_collide(aggregation: dt.Flow) -> None:
    aggregation.bind(
        "leaves",
        BoundData("ZARR", "leaves_synthetic.zarr", sizes={"hierid": 24378, "year": 5}),
    )
    aggregation.check("coverage", None, node="apply")
    scene = aggregation.scene(layout="editorial", detail="full")
    assert text_overlaps(scene) == []


def _tag_texts(frame: Group) -> list[Text]:
    """The texts of the tag of a frame. The tag is a group that may slide clear of edges."""
    tags = [c for c in frame.children if isinstance(c, Group) and c.role == "frame-tag"]
    return [t for g in tags for t in g.children if isinstance(t, Text)]


@pytest.mark.parametrize("layout", ["graph", "editorial", "compute"])
def test_or_rules_of_a_grid_of_alternatives_do_not_cross(layout: str) -> None:
    """Three recipes at 700 px: two side by side, one below. One "or" per rule."""
    scene = _load("method_stages").scene(layout=layout, width=700)
    frames = [
        g
        for g, _, _ in scene.walk()
        if isinstance(g, Group) and g.role == "group" and g.data.get("kind") == "one_of"
    ]
    assert frames
    for frame in frames:
        lines = [c for c in frame.children if isinstance(c, Line)]
        flat = [ln for ln in lines if abs(ln.y1 - ln.y2) < 1e-6]
        upright = [ln for ln in lines if abs(ln.x1 - ln.x2) < 1e-6]
        for v in upright:  # a vertical rule stops before the horizontal rule
            for h in flat:
                lo, hi = sorted((v.y1, v.y2))
                left, right = sorted((h.x1, h.x2))
                assert not (lo < h.y1 < hi and left < v.x1 < right), (layout, v, h)
        ors = [c.bbox() for c in frame.children if isinstance(c, Text) and c.plain == "or"]
        for i, a in enumerate(ors):
            for b in ors[i + 1 :]:
                assert abs(a.cx - b.cx) + abs(a.cy - b.cy) > 30, (layout, a, b)


TOWNS = ROOT / "docs" / "tutorial" / "towns.yaml"


def _towns() -> dt.Flow:
    doc = dt.load(TOWNS)
    assert isinstance(doc, dt.Flow)
    return doc


def test_default_direction_is_left_to_right() -> None:
    assert get_layout("editorial").options["direction"] == "lr"
    assert _towns().scene(layout="editorial").meta["direction"] == "LR"


def test_towns_steps_down_into_rows_at_700() -> None:
    scene = _towns().scene(layout="editorial", width=700)
    check_scene(scene, max_width=700)
    assert scene.meta["direction"] == "LR"
    assert scene.width <= 700 + 0.5


def test_direction_is_case_insensitive_and_auto_means_lr() -> None:
    for word in ("lr", "LR", "auto"):
        assert _towns().scene(layout="editorial", direction=word).meta["direction"] == "LR"
    for word in ("tb", "TB"):
        assert (
            _towns().scene(layout="editorial", direction=word, width=700).meta["direction"] == "TB"
        )
    with pytest.raises(ValueError, match="direction must be 'lr' or 'tb', not 'x'"):
        _towns().scene(layout="editorial", direction="x")


def test_top_to_bottom_note_only_on_the_last_resort() -> None:
    import warnings

    with warnings.catch_warnings():
        warnings.simplefilter("error")
        _towns().scene(layout="editorial", width=700)
        _towns().scene(layout="editorial", direction="tb", width=700)
    with pytest.warns(
        UserWarning, match="drawn top to bottom: the flow does not fit left to right"
    ):
        scene = _towns().scene(layout="editorial", width=280)
    assert scene.meta["direction"] == "TB"
