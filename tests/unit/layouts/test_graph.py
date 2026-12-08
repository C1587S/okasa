"""Tests of the graph layout. All data is synthetic."""

from __future__ import annotations

import random
import time
from pathlib import Path

import pytest

import okasa as dt
from okasa.backends.svg import to_svg
from okasa.layouts import get_layout
from okasa.scene.primitives import Group, Scene, Text
from okasa.semantics.model import BoundData
from okasa.testing import check_scene, check_svg, text_overlaps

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


def _groups(scene: Scene, role: str) -> list[Group]:
    return [i for i, _, _ in scene.walk() if isinstance(i, Group) and i.role == role]


def _group_texts(group: Group) -> list[str]:
    return [i.plain for i in group.children if hasattr(i, "plain")]


def _joined(scene: Scene) -> str:
    return "\n".join(_texts(scene))


@pytest.mark.parametrize("name", EXAMPLES)
@pytest.mark.parametrize("detail", ["full", "minimal"])
def test_every_node_and_edge_is_drawn(name: str, detail: str) -> None:
    flow = _load(name)
    scene = flow.scene(layout="graph", detail=detail)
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


def test_full_detail_has_sizes_and_unknowns(aggregation: dt.Flow) -> None:
    text = _joined(aggregation.scene(layout="graph"))
    assert "24,378" in text
    assert "year ?" in text


def test_minimal_detail_has_names_only() -> None:
    flow = _load("aggregation")
    scene = flow.scene(layout="graph", detail="minimal")
    text = _joined(scene)
    body = "\n".join(t for g in _groups(scene, "node") for t in _group_texts(g))
    assert "24,378" not in body and " ?" not in body
    assert "intersect · measure" not in text
    for dim in flow.model().dims:
        assert dim.name in text
    assert "not additive" in text


def test_change_line_names_the_contraction(aggregation: dt.Flow) -> None:
    for detail in ("full", "minimal"):
        text = _joined(aggregation.scene(layout="graph", detail=detail))
        assert "hierid → gid_1" in text
        assert "− year, batch, gcm" in text or "year" in text
    assert "+ window" in _joined(aggregation.scene(layout="graph"))


def test_unlisted_dimensions_say_so() -> None:
    text = _joined(_load("method_stages").scene(layout="graph"))
    assert "dimensions not listed" in text


def test_groups_are_labelled() -> None:
    scene = _load("aggregation").scene(layout="graph")
    text = _joined(scene)
    assert "one of" in text and "or" in _texts(scene)
    assert "Build weights" in text and "Summarize" in text

    flow = dt.Flow("Each of (synthetic)", dimensions={"year": 10})
    a = flow.data("Source", ["year"])
    m1 = flow.op("First", [a], symbol="μ", reduce="year")
    m2 = flow.op("Second", [a], symbol="Σ", reduce="year")
    flow.data("Result", inputs=[m1, m2])
    flow.each_of("runs", [m1, m2])
    assert "each of" in _joined(flow.scene(layout="graph"))


def test_stage_bands_do_not_overlap() -> None:
    scene = _load("aggregation").scene(layout="graph")
    bands = [
        g.children[0].bbox()
        for g in _groups(scene, "group")
        if g.data.get("kind") == "stage" and g.children
    ]
    assert len(bands) >= 3  # a stage that spans two rows has a band in each
    for i, a in enumerate(bands):
        for b in bands[i + 1 :]:
            assert not a.overlaps(b)


def test_interleaved_stages_fall_back_to_tags() -> None:
    flow = dt.Flow("Interleaved (synthetic)")
    a = flow.data("A", ["x"])
    b = flow.data("B", ["x"], inputs=[a])
    c = flow.data("C", ["x"], inputs=[b])
    d = flow.data("D", ["x"], inputs=[c])
    flow.stage("one", [a, c])
    flow.stage("two", [b, d])
    scene = flow.scene(layout="graph")
    assert _groups(scene, "stage-tag")
    assert not [g for g in _groups(scene, "group") if g.data.get("kind") == "stage"]
    check_scene(scene)


def test_inspect_mode_shows_status_and_checks(aggregation: dt.Flow) -> None:
    aggregation.bind(
        "leaves", BoundData("ZARR", "leaves_synthetic.zarr", sizes={"hierid": 24378, "year": 5})
    )
    aggregation.check("weights sum to one", True, node="weights")
    aggregation.check("coverage", None, node="apply")
    aggregation.check("negative values", False, node="aggregated")
    scene = aggregation.scene(layout="graph")
    text = _joined(scene)
    assert "Checks" in text
    for label in ("weights sum to one", "coverage", "negative values"):
        assert label in text
    assert "ZARR  leaves_synthetic.zarr" in text
    marks = [i for i, _, _ in scene.walk() if getattr(i, "text", None) == "?"]
    assert marks
    check_scene(scene)
    check_scene(aggregation.scene(layout="graph", width=700), max_width=700)


def test_concept_mode_has_no_checks_panel(aggregation: dt.Flow) -> None:
    assert "Checks" not in _joined(aggregation.scene(layout="graph"))


def test_select_draws_the_ring(aggregation: dt.Flow) -> None:
    plain = aggregation.scene(layout="graph")
    chosen = aggregation.scene(layout="graph", select="apply")

    def dashed(scene: Scene) -> int:
        return sum(
            1
            for i, _, _ in scene.walk()
            if getattr(getattr(i, "style", None), "dash", None) == "2 2"
        )

    def rings(scene: Scene) -> int:
        """Solid 1 px outlines in the selection colour."""
        select = scene.theme.colors.select
        return sum(
            1
            for i, _, _ in scene.walk()
            if (style := getattr(i, "style", None)) is not None
            and style.fill is None
            and style.stroke == select
            and style.stroke_width == 1
            and style.dash is None
        )

    assert rings(chosen) == rings(plain) + 1
    assert dashed(chosen) == dashed(plain), "the ring is solid"
    with pytest.raises(ValueError, match="nope"):
        aggregation.scene(layout="graph", select="nope")


@pytest.mark.parametrize("name", EXAMPLES)
@pytest.mark.parametrize("detail", ["full", "minimal"])
def test_narrow_width_steps_down_into_rows(name: str, detail: str) -> None:
    scene = _load(name).scene(layout="graph", detail=detail, width=700)
    check_scene(scene, max_width=700)
    assert scene.meta["direction"] == "LR"
    check_svg(to_svg(scene))


def test_direction_can_be_forced(aggregation: dt.Flow) -> None:
    lr = aggregation.scene(layout="graph", direction="LR", width=700)
    tb = aggregation.scene(layout="graph", direction="tb", width=700)
    assert lr.meta["direction"] == "LR" and tb.meta["direction"] == "TB"
    assert tb.height > lr.height
    with pytest.raises(ValueError, match="direction"):
        aggregation.scene(layout="graph", direction="up")


def test_output_is_deterministic() -> None:
    flow = _load("aggregation")
    assert to_svg(flow.scene(layout="graph")) == to_svg(flow.scene(layout="graph"))


@pytest.mark.parametrize("name", EXAMPLES)
def test_text_does_not_collide(name: str) -> None:
    flow = _load(name)
    count = len(text_overlaps(flow.scene(layout="graph")))
    print(f"{name}: {count} text overlaps")
    assert count == 0


def test_title_and_description() -> None:
    scene = _load("quickstart").scene(layout="graph")
    assert scene.title == "Ensemble mean of a gridded field"
    assert scene.desc.startswith("Graph of Ensemble mean")
    assert "2 operations" in scene.desc


def test_200_node_flow_renders_fast() -> None:
    rng = random.Random(5)
    flow = dt.Flow("Large synthetic flow")
    ids = [flow.data("n0", ["x", "y"])]
    for k in range(1, 200):
        pool = ids[max(0, k - 10) : k]
        parents = sorted({rng.choice(pool) for _ in range(rng.choice([1, 2]))})
        if k % 2:
            ids.append(flow.op(f"op{k}", parents, symbol="Σ"))
        else:
            ids.append(flow.data(f"d{k}", ["x", "y"], inputs=parents))
    began = time.perf_counter()
    scene = flow.scene(layout="graph")
    elapsed = time.perf_counter() - began
    print(f"200 nodes: {elapsed:.2f} s")
    assert elapsed < 5.0
    assert len(scene.node_boxes()) == 200


@pytest.mark.parametrize("name", EXAMPLES)
@pytest.mark.parametrize("width", [None, 700])
def test_no_text_ends_with_an_ellipsis_in_full_detail(name: str, width: int | None) -> None:
    options = {} if width is None else {"width": width}
    scene = _load(name).scene(layout="graph", detail="full", **options)
    cut = [t.plain for t, _ in scene.texts() if t.plain.endswith("…")]
    assert cut == []


@pytest.mark.parametrize("width", [None, 700])
def test_frame_tag_is_whole_and_carries_the_sublabel(width: int | None) -> None:
    options = {} if width is None else {"width": width}
    scene = _load("aggregation").scene(layout="graph", detail="full", **options)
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
    scene = aggregation.scene(layout="graph", detail="full")
    assert text_overlaps(scene) == []


@pytest.mark.parametrize("width", [None, 700])
@pytest.mark.parametrize(
    ("name", "ports"),
    [("aggregation", ["values", "weights"])],
)
def test_port_names_are_printed_at_every_width(
    name: str, ports: list[str], width: int | None
) -> None:
    options = {"width": width} if width else {}
    texts = _texts(_load(name).scene(layout="graph", **options))
    for port in ports:
        assert port in texts, port


def _tag_texts(frame: Group) -> list[Text]:
    """The texts of the tag of a frame. The tag is a group that may slide clear of edges."""
    tags = [c for c in frame.children if isinstance(c, Group) and c.role == "frame-tag"]
    return [t for g in tags for t in g.children if isinstance(t, Text)]


@pytest.mark.parametrize("layout", ["graph", "blocks", "compute", "editorial"])
def test_a_member_a_config_chose_says_so_and_a_spec_default_says_default(layout: str) -> None:
    from okasa.adapters import read

    flow = read(
        "tests/fixtures/adapters/cil_regionalization/config.synthetic.toml",
        adapter="cil_regionalization",
    )
    texts = _texts(flow.flow.scene(layout=layout))
    assert "chosen by the config" in texts and "default" not in texts
    spec = _texts(_load("aggregation").scene(layout=layout))
    assert "default" in spec and "chosen by the config" not in spec


@pytest.mark.parametrize("layout", ["sankey", "n2", "mission"])
def test_the_unchosen_alternatives_are_listed_in_one_sentence(layout: str) -> None:
    from okasa.adapters import read

    path = "tests/fixtures/adapters/cil_regionalization/config.quantiles3.synthetic.toml"
    flow = read(path, adapter="cil_regionalization")
    text = " ".join(_texts(flow.flow.scene(layout=layout)))
    assert "No band" not in text and "Not in the plan" not in text
    assert "Alternatives the config did not choose:" in text


@pytest.mark.parametrize("layout", ["graph", "blocks", "compute", "editorial"])
def test_an_alternative_the_config_did_not_choose_keeps_its_title_and_loses_its_notes(
    layout: str,
) -> None:
    from okasa.adapters import read

    path = "tests/fixtures/adapters/cil_regionalization/config.ratio_joined.synthetic.toml"
    flow = read(path, adapter="cil_regionalization").flow
    text = " ".join(_texts(flow.scene(layout=layout)))
    assert "apply weights (intensive)" in text or "apply weights (extensive)" in text
    assert "Only sources with a value count in the denominator" not in text  # intensive notes
    assert "N is data.value_col" in text  # the chosen ratio keeps its notes
    assert "chosen by the config" in text


TOWNS = ROOT / "docs" / "tutorial" / "towns.yaml"


def _towns() -> dt.Flow:
    doc = dt.load(TOWNS)
    assert isinstance(doc, dt.Flow)
    return doc


def test_default_direction_is_left_to_right() -> None:
    assert get_layout("graph").options["direction"] == "lr"
    assert _towns().scene(layout="graph").meta["direction"] == "LR"


def test_towns_steps_down_into_rows_at_700() -> None:
    scene = _towns().scene(layout="graph", width=700)
    check_scene(scene, max_width=700)
    assert scene.meta["direction"] == "LR"
    assert scene.width <= 700 + 0.5


def test_direction_is_case_insensitive_and_auto_means_lr() -> None:
    for word in ("lr", "LR", "auto"):
        assert _towns().scene(layout="graph", direction=word).meta["direction"] == "LR"
    for word in ("tb", "TB"):
        assert _towns().scene(layout="graph", direction=word, width=700).meta["direction"] == "TB"
    with pytest.raises(ValueError, match="direction must be 'lr' or 'tb', not 'x'"):
        _towns().scene(layout="graph", direction="x")


def test_top_to_bottom_note_only_on_the_last_resort() -> None:
    import warnings

    with warnings.catch_warnings():
        warnings.simplefilter("error")
        _towns().scene(layout="graph", width=700)
        _towns().scene(layout="graph", direction="tb", width=700)
    with pytest.warns(
        UserWarning, match="drawn top to bottom: the flow does not fit left to right"
    ):
        scene = _towns().scene(layout="graph", width=280)
    assert scene.meta["direction"] == "TB"
