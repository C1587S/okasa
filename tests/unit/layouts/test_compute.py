"""Tests of the compute layout. All data is synthetic."""

from __future__ import annotations

import itertools
from pathlib import Path

import pytest

import okasa as dt
from okasa.backends.svg import to_svg
from okasa.scene.primitives import Box, Group, Scene, Span, Text
from okasa.semantics.model import BoundData
from okasa.spec import from_dict
from okasa.testing import check_scene, check_svg, text_overlaps

# v0.2 layout tests read the frozen v0.2 copies of the examples that moved to 0.3
# (tests/unit/v02_copies.py). tests/integration covers the 0.3 examples.
from tests.unit.v02_copies import example_spec

ROOT = Path(__file__).resolve().parents[3]
EXAMPLES = ["quickstart", "aggregation", "surge_array"]


def _load(name: str) -> dt.Flow:
    doc = dt.load(example_spec(name))
    assert isinstance(doc, dt.Flow)
    return doc


def _groups(scene: Scene, role: str) -> list[Group]:
    return [i for i, _, _ in scene.walk() if isinstance(i, Group) and i.role == role]


def _joined(scene: Scene) -> str:
    return "\n".join(t.plain for t, _ in scene.texts())


def _node_group(scene: Scene, node: str) -> Group:
    found = [g for g in _groups(scene, "node") if g.node == node]
    assert len(found) == 1
    return found[0]


def _group_text(group: Group) -> str:
    return "\n".join(t.plain for t, _ in Scene(children=list(group.children)).texts())


@pytest.mark.parametrize("name", EXAMPLES)
@pytest.mark.parametrize("detail", ["full", "minimal"])
def test_every_node_and_edge_is_drawn(name: str, detail: str) -> None:
    flow = _load(name)
    scene = flow.scene(layout="compute", detail=detail)
    model = flow.model()
    boxes = scene.node_boxes()
    assert set(boxes) == {n.id for n in model.nodes}
    shapes = [n.id for n in model.nodes if not (n.is_data and n.inputs and n.outputs)]
    for i, a in enumerate(shapes):
        for b in shapes[i + 1 :]:
            assert not boxes[a].overlaps(boxes[b], tolerance=0.5), (a, b)
    edges: set[str] = set()
    for g in _groups(scene, "edge"):  # an edge merged into a one_of frame lists its model edges
        if "edges" in g.data:
            edges.update(g.data["edges"].split(","))
        else:
            edges.add(f"{g.data['source']}->{g.data['target']}")
    assert {k.split(":")[0] for k in edges} >= {f"{e.source}->{e.target}" for e in model.edges}
    check_scene(scene)
    check_svg(to_svg(scene))


def test_tensor_texts_name_dimensions_with_sizes(aggregation: dt.Flow) -> None:
    scene = aggregation.scene(layout="compute")
    text = _group_text(_node_group(scene, "aggregated"))
    assert "tensor[" in text
    for name in ("gid_1", "year", "batch"):
        assert name in text
    assert "?" in text
    leaves = _group_text(_groups(scene, "tensor")[0])
    assert "24,378" in leaves and "hierid" in leaves


def test_minimal_has_no_sizes_and_no_impl(aggregation: dt.Flow) -> None:
    scene = aggregation.scene(layout="compute", detail="minimal")
    text = _joined(scene)
    assert "24,378" not in text and "impl" not in text
    assert "tensor[gid_1, year" in text
    for name in ("hierid", "year", "batch", "gcm", "rcp", "window"):
        assert name in text


def test_not_additive_note_survives_minimal() -> None:
    flow = _load("aggregation")
    assert "not additive" in _joined(flow.scene(layout="compute", detail="minimal"))
    assert "impl" in _joined(flow.scene(layout="compute", detail="full"))


def test_header_band_and_dims_row(aggregation: dt.Flow) -> None:
    scene = aggregation.scene(layout="compute")
    box = _node_group(scene, "apply")
    text = _group_text(box)
    inside = Scene(children=list(box.children))
    symbols = [g.aria_label for g in _groups(inside, "math")]  # notation from the outline table
    assert symbols == ["Σ"]
    assert "hierid" in text and "→" in text and "gid_1" in text
    bands = [i for i in box.children if getattr(i, "h", None) == 20.0]
    assert bands


def test_operation_name_uses_op_kind() -> None:
    scene = _load("aggregation").scene(layout="compute")
    assert "Weighted contraction" in _joined(scene)


def test_impl_uses_the_call_when_given() -> None:
    spec = from_dict(
        {
            "id": "call",
            "title": "Call (synthetic)",
            "nodes": [
                {"id": "x", "dims": ["a", "b"]},
                {
                    "id": "f",
                    "kind": "op",
                    "symbol": "Σ",
                    "inputs": ["x"],
                    "transform": {"reduce": ["b"]},
                    "code": {"call": "apply_weights(x, W)", "language": "Python"},
                },
                {"id": "y", "inputs": ["f"]},
            ],
        }
    )
    assert isinstance(spec, dt.FlowSpec)
    flow = dt.Flow.from_spec(spec)
    assert "apply_weights(x, W)" in _joined(flow.scene(layout="compute"))
    assert "apply_weights" not in _joined(flow.scene(layout="compute", detail="minimal"))


@pytest.mark.parametrize("detail", ["full", "minimal"])
def test_external_node_has_a_folded_corner_and_a_solid_outline(detail: str) -> None:
    scene = _load("aggregation").scene(layout="compute", detail=detail)
    box = _node_group(scene, "fetch")
    assert "external" in _group_text(box) or detail == "minimal"
    polygons = [i for i in box.children if type(i).__name__ == "Polygon"]
    assert len(polygons) == 2, "body and fold"
    assert not any(getattr(getattr(i, "style", None), "dash", None) for i in box.children)


def test_external_node_keeps_its_fold_in_inspect_mode() -> None:
    flow = _load("aggregation")
    flow.bind("fetch", BoundData("CSV", "fetch_synthetic.csv", sizes={"hierid": 5}))
    scene = flow.scene(layout="compute", mode="inspect")
    box = _node_group(scene, "fetch")
    assert len([i for i in box.children if type(i).__name__ == "Polygon"]) >= 2  # body, fold


def test_inspect_mode_shows_status_sizes_and_checks(aggregation: dt.Flow) -> None:
    aggregation.bind(
        "leaves", BoundData("ZARR", "leaves_synthetic.zarr", sizes={"hierid": 24378, "year": 5})
    )
    aggregation.check("weights sum to one", True, node="weights")
    aggregation.check("coverage", None, node="apply")
    aggregation.check("negative values", False, node="aggregated")
    scene = aggregation.scene(layout="compute")
    text = _joined(scene)
    assert "Checks" in text
    for label in ("weights sum to one", "coverage", "negative values"):
        assert label in text
    assert "ZARR  leaves_synthetic.zarr" in text
    assert "year: 5" in text
    marks = [i for i, _, _ in scene.walk() if getattr(i, "text", None) == "?"]
    assert marks
    fail = _node_group(scene, "aggregated")
    assert any(type(i).__name__ == "Rect" for i in fail.children)
    check_scene(scene)
    check_scene(aggregation.scene(layout="compute", width=700), max_width=700)


def test_concept_mode_has_no_checks_panel(aggregation: dt.Flow) -> None:
    assert "Checks" not in _joined(aggregation.scene(layout="compute"))


def test_one_of_frames_are_tagged() -> None:
    scene = _load("aggregation").scene(layout="compute")
    tags = [
        g
        for g in _groups(scene, "group")
        if g.data.get("kind") == "one_of" and "one of" in _group_text(g)
    ]
    assert tags


def test_stage_letters_and_key() -> None:
    text = _joined(_load("aggregation").scene(layout="compute"))
    assert "Stages" in text and "Build weights" in text


@pytest.mark.parametrize("name", EXAMPLES)
@pytest.mark.parametrize("detail", ["full", "minimal"])
def test_narrow_width(name: str, detail: str) -> None:
    scene = _load(name).scene(layout="compute", detail=detail, width=700)
    check_scene(scene, max_width=700)
    check_svg(to_svg(scene))


def test_direction_lr(aggregation: dt.Flow) -> None:
    lr = aggregation.scene(layout="compute", direction="LR")
    tb = aggregation.scene(layout="compute", direction="tb")
    assert lr.meta["direction"] == "LR" and tb.meta["direction"] == "TB"
    assert aggregation.scene(layout="compute").meta["direction"] == "LR"
    assert lr.height < tb.height
    check_scene(lr)
    with pytest.raises(ValueError, match="direction must be 'lr' or 'tb', not 'up'"):
        aggregation.scene(layout="compute", direction="up")


def _towns(**options: object) -> Scene:
    doc = dt.load(ROOT / "docs" / "tutorial" / "towns.yaml")
    assert isinstance(doc, dt.Flow)
    return doc.scene(layout="compute", mode="concept", detail="minimal", **options)


def test_towns_run_left_to_right_in_700_px() -> None:
    natural = _towns()
    assert natural.meta["direction"] == "LR"
    assert natural.width > 700
    stepped = _towns(width=700)
    assert stepped.meta["direction"] == "LR"
    check_scene(stepped, max_width=700)
    assert "top to bottom" not in _joined(stepped)
    # rows: the boxes of the first operation and the last one are not side by side
    boxes = stepped.node_boxes()
    assert boxes["divide"].y > boxes["weigh"].y2


def test_towns_in_rows_hold_their_labels_beside_the_wires() -> None:
    scene = _towns(width=700)
    boxes = scene.node_boxes()
    assert scene.height < 900, "three rows at most"
    assert boxes["weigh"].y2 < boxes["sum_z"].y < boxes["divide"].y, "the flow steps down"
    assert text_overlaps(scene) == []
    assert "tensor[" in _joined(scene)


def test_towns_top_to_bottom_stays() -> None:
    tb = _towns(width=700, direction="tb")
    assert tb.meta["direction"] == "TB"
    check_scene(tb, max_width=700)
    assert "top to bottom" not in _joined(tb)


def test_top_to_bottom_note_only_as_last_resort() -> None:
    last = _towns(width=400)
    assert last.meta["direction"] == "TB"
    assert "does not fit left to right in 400 px" in _joined(last).replace("\n", " ")
    assert "left to right in" not in _joined(_towns(width=500))


def test_box_and_legend_options(aggregation: dt.Flow) -> None:
    assert "Roles" not in _joined(aggregation.scene(layout="compute", legend=False))
    wide = aggregation.scene(layout="compute", box=360)
    narrow = aggregation.scene(layout="compute", box=220)
    assert wide.node_boxes()["apply"].w > narrow.node_boxes()["apply"].w


def test_output_is_deterministic(aggregation: dt.Flow) -> None:
    assert aggregation.to_svg(layout="compute") == aggregation.to_svg(layout="compute")


def test_quickstart_has_no_text_overlaps() -> None:
    assert text_overlaps(_load("quickstart").scene(layout="compute")) == []


@pytest.mark.parametrize("theme", ["print", "dark"])
def test_other_themes(theme: str) -> None:
    check_scene(_load("method_stages").scene(layout="compute", theme=theme))


def _spans(scene: Scene) -> list[Span]:
    return [s for t, _ in scene.texts() if not isinstance(t.text, str) for s in t.text]


def test_pills_name_their_sizes() -> None:
    flow = _load("aggregation")
    full = flow.scene(layout="compute")
    spans = _spans(full)
    assert any(s.text == "hierid" for s in spans)
    assert any(s.text == " 24,378" for s in spans)
    assert "input · hierid 24,378 × GID_1 ?" in _joined(full).replace("\n", " ")
    minimal = _joined(flow.scene(layout="compute", detail="minimal")).replace("\n", " ")
    assert "input · hierid × GID_1" in minimal
    colours = {s.text: s.fill for s in spans if s.text in ("hierid", "GID_1")}
    assert colours["hierid"] is not None and colours["GID_1"] is not None


def test_minimal_keeps_labels_of_intermediate_data() -> None:
    text = _joined(_load("aggregation").scene(layout="compute", detail="minimal"))
    assert "W · per_source" in text and "Aggregated leaves" in text


def test_inspect_sizes_are_styled_by_origin(aggregation: dt.Flow) -> None:
    aggregation.bind("leaves", BoundData("ZARR", "leaves_synthetic.zarr", sizes={"year": 5}))
    scene = aggregation.scene(layout="compute", detail="full")
    sizes = [s for s in _spans(scene) if s.text.strip(": ") == "5"]
    read = [s for s in sizes if not s.italic]
    derived = [s for s in sizes if s.italic]
    assert read and derived
    colors = scene.theme.colors
    assert all(s.fill == colors.ink for s in read)
    assert all(s.fill == colors.muted for s in derived)
    text = _joined(scene)
    assert "read from the file · declared in the spec · derived from the changes" in text


def test_concept_mode_sizes_are_not_italic() -> None:
    scene = _load("aggregation").scene(layout="compute")
    assert not any(s.italic for s in _spans(scene))


def test_kind_row_only_in_full_detail() -> None:
    flow = _load("aggregation")
    full = _group_text(_node_group(flow.scene(layout="compute"), "apply"))
    mini = _group_text(_node_group(flow.scene(layout="compute", detail="minimal"), "apply"))
    assert "Weighted contraction" in full and "Weighted contraction" not in mini


#: A known compute defect on the method flow. Strict: a fix turns it into a failure.
_OVERLAP = (
    "compute defect: on the method flow the edge label 'raster[time: ?, x: ?, y: ?]' "
    "overlaps the 'default' tag of the one-of group"
)


@pytest.mark.parametrize(
    "name",
    [
        *EXAMPLES,
        pytest.param("method_stages", marks=pytest.mark.xfail(strict=True, reason=_OVERLAP)),
    ],
)
def test_no_text_ends_with_an_ellipsis(name: str) -> None:
    scene = _load(name).scene(layout="compute")
    assert [t.plain for t, _ in scene.texts() if t.plain.rstrip().endswith("…")] == []
    assert text_overlaps(scene) == []


def _check_columns(scene: Scene) -> int:
    panel = _groups(scene, "panel")[0]
    texts = Scene(children=list(panel.children)).texts()
    return len({round(t.x) for t, _ in texts if t.plain == "apply"})


def test_checks_use_two_columns_when_wide(aggregation: dt.Flow) -> None:
    for k in range(6):
        aggregation.check(f"check number {k}", True, node="apply")
    assert _check_columns(aggregation.scene(layout="compute", width=1400)) == 2
    assert _check_columns(aggregation.scene(layout="compute", width=700)) == 1


def test_an_edge_does_not_clip_the_frame_of_a_group_it_is_not_part_of() -> None:
    import re

    scene = _load("aggregation").scene(layout="compute")
    frames = [
        g.children[0].bbox()
        for g in _groups(scene, "group")
        if g.data.get("kind") == "one_of" and g.children
    ]
    smme = next(
        g
        for g in _groups(scene, "edge")
        if g.data.get("source") == "smme" and "edges" not in g.data
    )
    path = next(c for c in smme.children if type(c).__name__ == "Path")
    nums = [float(n) for n in re.findall(r"-?\d+\.?\d*", path.d)]  # type: ignore[attr-defined]
    points = [(nums[i], nums[i + 1]) for i in range(0, len(nums) - 1, 2)]
    for box in frames:
        assert box is not None
        assert not any(box.x - 1 < x < box.x2 + 1 and box.y - 1 < y < box.y2 + 1 for x, y in points)


def test_an_external_node_shows_its_dimensions() -> None:
    scene = _load("aggregation").scene(layout="compute")
    texts = " ".join(t.plain for t, _ in _texts_of(_node_group(scene, "fetch")))
    assert "hierid" in texts and "GID_1" in texts


def test_a_status_mark_follows_the_name_it_qualifies() -> None:
    flow = dt.Flow("Status (synthetic)")
    a = flow.data("input", dims=["region"])
    op = flow.op("scale", [a], symbol="f")
    mid = flow.data("scaled", inputs=[op], dims=["region"])
    flow.op("sum", [mid], symbol="Σ", reduce="region")
    flow.bind("input", BoundData(format="CSV", name="x.csv", path="x.csv", sizes={"region": 4}))
    flow.check("looks odd", "warn", node="scaled")
    scene = flow.scene(layout="compute")
    texts = list(_texts_of(_node_group(scene, "scaled")))
    name = next(b for t, b in texts if t.plain == "scaled")
    word = next(b for t, b in texts if t.plain == "warning")
    assert abs(name.y - word.y) < 0.5, "on the line of the name"
    assert 0 < word.x - name.x2 < 30, "right after the name, with the mark between them"


def _texts_of(group: Group) -> list[tuple[Text, Box]]:
    out = []
    for item in group.children:
        if isinstance(item, Text):
            out.append((item, item.bbox()))
        elif isinstance(item, Group):
            out += _texts_of(item)
    return out


@pytest.mark.parametrize("name", ["towns", "stations", "months"])
def test_no_connector_label_sits_on_a_wire_in_rows_at_700(name: str) -> None:
    """A label knocks out what lies under it, so no wire may pass a label box."""
    import re

    doc = dt.load(ROOT / "docs" / "tutorial" / f"{name}.yaml")
    assert isinstance(doc, dt.Flow)
    scene = doc.scene(layout="compute", mode="concept", detail="minimal", width=700)
    assert scene.meta["direction"] == "LR"
    canvas = scene.theme.colors.canvas
    labels = [
        item.bbox().moved(dx, dy)
        for item, dx, dy in scene.walk()
        if type(item).__name__ == "Rect" and item.style.fill == canvas
    ]
    assert labels
    for group, _, _ in ((i, a, b) for i, a, b in scene.walk() if isinstance(i, Group)):
        if group.role != "edge":
            continue
        for item in group.children:
            if type(item).__name__ != "Path":
                continue
            pts = [(float(x), float(y)) for x, y in re.findall(r"(-?[\d.]+),(-?[\d.]+)", item.d)]
            for (x0, y0), (x1, y1) in itertools.pairwise(pts):
                steps = max(int(max(abs(x1 - x0), abs(y1 - y0)) // 2), 1)
                for k in range(steps + 1):
                    x, y = x0 + (x1 - x0) * k / steps, y0 + (y1 - y0) * k / steps
                    for box in labels:
                        assert not (box.x < x < box.x2 and box.y < y < box.y2), (
                            f"a wire of {group.data} runs under a label at {x:.0f},{y:.0f}"
                        )
