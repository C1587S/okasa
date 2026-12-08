"""The plates layout: slots, ghosts, marks, skipped operations, widths."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest

import okasa as dt
from okasa.backends.svg import to_svg
from okasa.scene.primitives import Group, Polygon, Scene, Text
from okasa.semantics.model import VariantSetModel
from okasa.testing import check_scene, check_svg, text_overlaps
from tests.unit.v02_copies import example_spec

EXAMPLE = example_spec("pipeline_variants")
NARROW = 700


@pytest.fixture(scope="module")
def example() -> dt.VariantSet:
    doc = dt.load(EXAMPLE)
    assert isinstance(doc, dt.VariantSet)
    return doc


def _model(doc: dt.VariantSet) -> VariantSetModel:
    model = doc.model()
    assert isinstance(model, VariantSetModel)
    return model


def _groups(scene: Scene) -> Iterator[Group]:
    for item, _, _ in scene.walk():
        if isinstance(item, Group):
            yield item


def _node_groups(scene: Scene) -> dict[str, Group]:
    return {g.node: g for g in _groups(scene) if g.node and g.role == "node"}


def _count(group: Group, ghost: bool) -> int:
    """Count plates of a stack: ghost plates are the dotted polygons without fill."""
    n = 0
    for item in group.children:
        if isinstance(item, Polygon):
            dotted = item.style.dash is not None and item.style.fill is None
            n += int(dotted == ghost)
    return n


def _marks(group: Group) -> list[str]:
    return [
        g.data["mark"]
        for g in group.children
        if isinstance(g, Group) and g.role == "mark" and "mark" in g.data
    ]


def _all_texts(scene: Scene) -> str:
    return " | ".join(t.plain for t, _ in scene.texts())


@pytest.mark.parametrize("fixture_name", ["example", "variants"])
@pytest.mark.parametrize("detail", ["full", "minimal"])
@pytest.mark.parametrize("theme", ["light", "dark", "print"])
@pytest.mark.parametrize("width", [None, NARROW])
def test_renders_and_is_deterministic(
    request: pytest.FixtureRequest, fixture_name: str, detail: str, theme: str, width: int | None
) -> None:
    doc: dt.VariantSet = request.getfixturevalue(fixture_name)
    kw: dict[str, Any] = {"layout": "plates", "detail": detail, "theme": theme, "width": width}
    scene = doc.scene(**kw)
    check_scene(scene, max_width=width)
    svg = to_svg(scene)
    check_svg(svg)
    assert svg == to_svg(doc.scene(**kw))
    assert scene.desc


@pytest.mark.parametrize("fixture_name", ["example", "variants"])
@pytest.mark.parametrize("width", [None, NARROW])
def test_every_variant_stage_and_operation_has_a_node_group(
    request: pytest.FixtureRequest, fixture_name: str, width: int | None
) -> None:
    doc: dt.VariantSet = request.getfixturevalue(fixture_name)
    model = _model(doc)
    groups = _node_groups(doc.scene(layout="plates", width=width))
    for v in model.variants:
        for stage in model.stages:
            node = v.stage_nodes[stage.id]
            if node is not None:
                assert f"{v.id}/{node.id}" in groups
            for op in v.stage_ops.get(stage.id, ()):
                assert f"{v.id}/{op.id}" in groups


@pytest.mark.parametrize("fixture_name", ["example", "variants"])
@pytest.mark.parametrize("width", [None, NARROW])
def test_plate_count_equals_dimension_count(
    request: pytest.FixtureRequest, fixture_name: str, width: int | None
) -> None:
    doc: dt.VariantSet = request.getfixturevalue(fixture_name)
    model = _model(doc)
    groups = _node_groups(doc.scene(layout="plates", width=width))
    checked = 0
    for v in model.variants:
        for stage in model.stages:
            node = v.stage_nodes[stage.id]
            if node is None:
                continue
            group = groups[f"{v.id}/{node.id}"]
            present, ghosts = _count(group, False), _count(group, True)
            if present + ghosts == 0:
                # a shared input is drawn once, in the group of the baseline
                assert stage.id == model.stages[0].id and v.id != model.baseline
                continue
            assert present + ghosts == len(model.dims)
            assert ghosts == len(model.dims) - len(v.dims_at(stage.id))
            checked += 1
    assert checked >= len(model.variants) * (len(model.stages) - 1) + 1


def test_added_and_removed_dimensions_are_marked(example: dt.VariantSet) -> None:
    model = _model(example)
    groups = _node_groups(example.scene(layout="plates"))
    seen_plus = seen_minus = 0
    for v in model.variants:
        for stage in model.stages:
            node = v.stage_nodes[stage.id]
            assert node is not None
            marks = _marks(groups[f"{v.id}/{node.id}"])
            plus = len(model.added(v.id, stage.id))
            minus = len(model.removed(v.id, stage.id))
            assert marks.count("+") == plus
            assert marks.count("−") == minus
            seen_plus += plus
            seen_minus += minus
    assert seen_plus and seen_minus
    base = model.variant(model.baseline)
    for stage in model.stages:
        node = base.stage_nodes[stage.id]
        assert node is not None
        assert not _marks(groups[f"{base.id}/{node.id}"])


def test_skipped_baseline_operation_is_dashed(example: dt.VariantSet) -> None:
    model = _model(example)
    assert [n.id for n in model.skipped("quantreg", "reduced")] == ["mean"]
    scene = example.scene(layout="plates")
    skipped = [g for g in _groups(scene) if g.role == "skipped"]
    assert len(skipped) == 1
    assert any(getattr(i, "style", None) is not None and i.style.dash for i in skipped[0].children)
    assert "skipped" in _all_texts(scene)


ORDERS = example_spec("orders.variants")


@pytest.mark.parametrize("layout", ["plates", "tensor-network", "cube"])
def test_an_operation_in_another_position_is_moved_not_skipped(layout: str) -> None:
    """Percentiles first runs both steps of Total first, in the other order. Synthetic spec."""
    doc = dt.load(ORDERS)
    assert isinstance(doc, dt.VariantSet)
    model = _model(doc)
    for stage in model.stages:
        assert not model.skipped("percentiles_first", stage.id)
    assert [n.id for n in model.moved("percentiles_first", "middle")] == ["pct"]
    assert [n.id for n in model.moved("percentiles_first", "result")] == ["total"]
    assert not any(model.moved("total_first", s.id) for s in model.stages)
    found = _all_texts(doc.scene(layout=layout))
    assert "moved" in found and "skip" not in found


def test_minimal_has_no_notes_but_keeps_names_and_the_quantile_note(
    example: dt.VariantSet,
) -> None:
    model = _model(example)
    full = _all_texts(example.scene(layout="plates", detail="full"))
    minimal = _all_texts(example.scene(layout="plates", detail="minimal"))
    assert "mean over batch · OLS fit" in full
    assert "mean over batch · OLS fit" not in minimal
    assert "sums over region" in full
    assert "sums over region" not in minimal
    for note in model.spec.notes:
        assert note not in minimal
    for dim in model.dims:
        assert dim.name in minimal
    assert "pointwise, not additive" in minimal
    assert "pointwise, not additive" in full


@pytest.mark.parametrize("width", [None, NARROW])
def test_dimension_names_are_printed_at_the_end_of_every_row(
    example: dt.VariantSet, width: int | None
) -> None:
    model = _model(example)
    scene = example.scene(layout="plates", width=width)
    texts = [t.plain for t, _ in scene.texts()]
    for v in model.variants:
        last = v.dims_at(model.stages[-1].id)
        joined = " · ".join(d.name for d in model.dims if d.name in {x.name for x in last})
        assert joined in texts


def test_options_are_few_and_checked(example: dt.VariantSet) -> None:
    thin = example.scene(layout="plates", plate=6.0)
    thick = example.scene(layout="plates", plate=12.0)
    assert thick.height > thin.height
    plain = example.scene(layout="plates", legend=False)
    assert plain.height < example.scene(layout="plates").height
    with pytest.raises(ValueError, match="no option"):
        example.scene(layout="plates", size=3)


def test_rejects_a_flow(aggregation: dt.Flow) -> None:
    with pytest.raises(ValueError, match="does not draw a flow"):
        aggregation.scene(layout="plates")


def test_text_overlaps_of_the_example(example: dt.VariantSet) -> None:
    assert text_overlaps(example.scene(layout="plates")) == []
    narrow = text_overlaps(example.scene(layout="plates", width=NARROW))
    assert len(narrow) == 0, narrow


def _own_texts(group: Group) -> list[str]:
    return [i.plain for i in group.children if isinstance(i, Text)]


def test_caveats_survive_minimal_detail(example: dt.VariantSet) -> None:
    assert "Regional: not found" in _all_texts(example.scene(layout="plates", detail="minimal"))


def test_operation_key_separates_operations_that_differ(example: dt.VariantSet) -> None:
    texts = [t.plain for t, _ in example.scene(layout="plates").texts()]
    assert texts.count("OLS damage-function fit") == 3
    assert "sums over region, pools gcm and rcp" in texts
    assert any(t.startswith("Not found in the source") for t in texts)
    assert texts.count("aggregate FaIR damages") == 1
    assert any(t.startswith("aggregate FaIR damages (stack") for t in texts)
    assert "Standard, GWR, Regional" in texts
    assert "Regional" in texts


@pytest.mark.parametrize("detail", ["full", "minimal"])
def test_not_additive_sits_in_the_quantile_regression_row(
    example: dt.VariantSet, detail: str
) -> None:
    groups = _node_groups(example.scene(layout="plates", detail=detail))
    for key, group in groups.items():
        local = [t for t in group.children if isinstance(t, Text) and "pointwise" in t.plain]
        if key.startswith("quantreg/") and key.split("/")[1] in {"fit", "aggregate"}:
            assert [t.plain for t in local] == ["pointwise, not additive"]
            assert local[0].size >= 11
            assert local[0].italic
        else:
            assert not local


def test_every_present_plate_has_a_letter(example: dt.VariantSet) -> None:
    model = _model(example)
    scene = example.scene(layout="plates")
    groups = _node_groups(scene)
    checked = 0
    for v in model.variants:
        for stage in model.stages:
            node = v.stage_nodes[stage.id]
            assert node is not None
            group = groups[f"{v.id}/{node.id}"]
            if _count(group, False) + _count(group, True) == 0:
                continue
            if stage.id == model.stages[0].id and v.id == model.baseline:
                continue  # the shared input also holds the labelled key
            assert len(_own_texts(group)) == len(v.dims_at(stage.id))
            checked += 1
    assert checked
    words = [t.plain for t, _ in scene.texts()]
    for symbol in ("b", "g", "r", "s", "m", "p", "t", "n", "q", "κ"):
        assert symbol in words


def test_minus_marks_of_the_gwr_row_do_not_overlap(example: dt.VariantSet) -> None:
    model = _model(example)
    groups = _node_groups(example.scene(layout="plates"))
    seen = 0
    for stage in model.stages:
        node = model.variant("gwr").stage_nodes[stage.id]
        assert node is not None
        boxes = [
            b
            for g in groups[f"gwr/{node.id}"].children
            if isinstance(g, Group) and g.role == "mark" and (b := g.bbox()) is not None
        ]
        for i, a in enumerate(boxes):
            for b in boxes[i + 1 :]:
                assert not a.grown(1.5).overlaps(b.grown(1.5))
        seen += len(boxes)
    assert seen >= 6


def test_the_fork_of_the_shared_input_is_orthogonal_with_no_curve() -> None:
    from okasa.scene.parts import fork_path

    d = fork_path(10.0, 50.0, 90.0, 20.0)
    assert "C" not in d
    assert d.count("Q") == 1  # the elbow only: the T on the trunk is square
    assert fork_path(10.0, 50.0, 90.0, 50.0).count("Q") == 0
