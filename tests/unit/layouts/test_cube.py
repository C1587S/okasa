"""Tests of the cube comparison layout."""

from __future__ import annotations

from pathlib import Path

import pytest

import okasa as dt
from okasa.backends.svg import to_svg
from okasa.scene.parts import index_letters
from okasa.scene.primitives import Group, Polygon, Scene, Text
from okasa.testing import check_scene, check_svg, text_overlaps
from tests.unit.v02_copies import example_spec

ROOT = Path(__file__).resolve().parents[3]
EXAMPLE = example_spec("pipeline_variants")


@pytest.fixture(scope="module")
def example() -> dt.VariantSet:
    doc = dt.load(EXAMPLE)
    assert isinstance(doc, dt.VariantSet)
    return doc


def _docs(request: pytest.FixtureRequest, name: str) -> dt.VariantSet:
    return request.getfixturevalue(name)  # type: ignore[no-any-return]


def _cells(scene: Scene) -> list[tuple[Group, float, float]]:
    return [
        (item, dx, dy)
        for item, dx, dy in scene.walk()
        if isinstance(item, Group) and item.role == "cell"
    ]


def _all_text(scene: Scene) -> str:
    return "\n".join(t.plain for t, _ in scene.texts())


@pytest.mark.parametrize("name", ["example", "variants"])
@pytest.mark.parametrize("detail", ["full", "minimal"])
@pytest.mark.parametrize("theme", ["light", "dark", "print"])
@pytest.mark.parametrize("width", [None, 700])
def test_renders_and_is_deterministic(
    request: pytest.FixtureRequest, name: str, detail: str, theme: str, width: int | None
) -> None:
    doc = _docs(request, name)
    opts = {"width": width} if width else {}
    scene = doc.scene(layout="cube", detail=detail, theme=theme, **opts)
    check_scene(scene, max_width=width)
    svg = to_svg(scene)
    check_svg(svg)
    assert svg == to_svg(doc.scene(layout="cube", detail=detail, theme=theme, **opts))


def test_every_variant_and_stage_has_a_node_group(example: dt.VariantSet) -> None:
    model = example.model()
    boxes = example.scene(layout="cube").node_boxes()
    for variant in model.variants:
        for stage in model.stages:
            node = variant.stage_nodes[stage.id]
            assert node is not None
            assert f"{variant.id}/{node.id}" in boxes


def test_tile_counts_match_the_model(example: dt.VariantSet) -> None:
    model = example.model()
    scene = example.scene(layout="cube")
    for variant in model.variants:
        states: dict[str, int] = {"present": 0, "added": 0, "removed": 0}
        for cell, _, _ in _cells(scene):
            if cell.title and cell.title.startswith(f"{variant.label} ·"):
                states[cell.data["state"]] += 1
        stages = [s.id for s in model.stages]
        solid = sum(len(variant.dims_at(s)) for s in stages)
        added = sum(len(model.added(variant.id, s)) for s in stages)
        removed = sum(len(model.removed(variant.id, s)) for s in stages)
        assert states["present"] + states["added"] == solid
        assert states["added"] == added
        assert states["removed"] == removed
    assert any(c.data["state"] == "removed" for c, _, _ in _cells(scene))
    assert any(c.data["state"] == "added" for c, _, _ in _cells(scene))


def test_all_tiles_share_one_footprint(example: dt.VariantSet) -> None:
    scene = example.scene(layout="cube")
    sizes = set()
    for cell, _, _ in _cells(scene):
        index = 0 if cell.data["state"] == "removed" else 2  # the top face is drawn last
        polygon = cell.children[index]
        assert isinstance(polygon, Polygon)
        box = polygon.bbox()
        sizes.add((round(box.w, 3), round(box.h, 3)))
    assert len(sizes) == 1


def test_skipped_operation_is_named(example: dt.VariantSet) -> None:
    scene = example.scene(layout="cube", detail="minimal")
    assert "skips μ" in _all_text(scene)


def test_minimal_drops_text_but_keeps_the_key(example: dt.VariantSet) -> None:
    full = _all_text(example.scene(layout="cube", detail="full"))
    minimal = _all_text(example.scene(layout="cube", detail="minimal"))
    assert "READING" in full and "OPERATIONS" in full
    assert "READING" not in minimal and "OPERATIONS" not in minimal
    for name in (d.name for d in example.model().dims):
        assert name in minimal
    assert "raised tile" in minimal and "hollow dashed" in minimal
    assert "pointwise" in minimal and "additive" in minimal


def test_no_text_overlaps_at_natural_width(example: dt.VariantSet) -> None:
    assert text_overlaps(example.scene(layout="cube", detail="full")) == []


def test_narrow_keeps_dimension_names_and_text_size(example: dt.VariantSet) -> None:
    scene = example.scene(layout="cube", width=700)
    text = _all_text(scene)
    for name in (d.name for d in example.model().dims):
        assert name in text
    assert min(t.size for t, _ in scene.texts()) >= 11


def test_unknown_option_is_rejected(example: dt.VariantSet) -> None:
    with pytest.raises(ValueError):
        example.scene(layout="cube", sizes=True)


@pytest.mark.parametrize("width", [None, 700])
def test_minimal_keeps_the_caveats(example: dt.VariantSet, width: int | None) -> None:
    opts = {"width": width} if width else {}
    assert "Regional: not found" in _all_text(
        example.scene(layout="cube", detail="minimal", **opts)
    )


@pytest.mark.parametrize("detail", ["full", "minimal"])
def test_quantile_regression_layer_says_pointwise(example: dt.VariantSet, detail: str) -> None:
    scene = example.scene(layout="cube", detail=detail)
    captions = [g for g, _, _ in scene.walk() if isinstance(g, Group) and g.role == "caption"]
    by_variant = {
        g.data["variant"]: " ".join(t.plain for t in g.children if isinstance(t, Text))
        for g in captions
    }
    assert "pointwise, not additive" in by_variant["quantreg"]
    assert all("not additive" not in v for k, v in by_variant.items() if k != "quantreg")


def test_every_layer_has_dimension_labels(example: dt.VariantSet) -> None:
    scene = example.scene(layout="cube")
    model = example.model()
    sym = index_letters(model.dims)
    axes = [
        g
        for g, _, _ in scene.walk()
        if isinstance(g, Group) and g.role == "axis" and g.data.get("axis") == "dimension"
    ]
    assert len(axes) == len(model.variants)
    names = [d.name for d in model.dims]
    letters = [sym[n] for n in names]
    for k, g in enumerate(axes):
        got = [t.plain for t in g.children if isinstance(t, Text)]
        assert got == (names if k == 0 else letters)


def test_stage_labels_do_not_share_a_line_with_dimension_names(example: dt.VariantSet) -> None:
    scene = example.scene(layout="cube")
    model = example.model()
    dims = {d.name for d in model.dims}
    stages = {s.title for s in model.stages}
    dim_y = [round(t.y) for t, _ in scene.texts() if t.plain in dims]
    stage_y = [round(t.y) for t, _ in scene.texts() if t.plain in stages]
    top = max(dim_y)
    assert not set(dim_y[: len(dims)]) & set(stage_y[: len(stages)])
    assert top > 0


@pytest.mark.parametrize("theme", ["light", "dark", "print"])
def test_present_tiles_are_outlined_in_the_role_colour(example: dt.VariantSet, theme: str) -> None:
    scene = example.scene(layout="cube", theme=theme)
    model = example.model()
    dims = {d.name: d for d in model.dims}
    checked = 0
    for cell, _, _ in _cells(scene):
        if cell.data["state"] != "present":
            continue
        top = cell.children[2]
        assert isinstance(top, Polygon)
        assert top.style.stroke == scene.theme.role(dims[cell.data["dim"]].role).color
        checked += 1
    assert checked > 20


def test_tiles_carry_letters_at_default_size_only(example: dt.VariantSet) -> None:
    model = example.model()
    sym = index_letters(model.dims)
    scene = example.scene(layout="cube")
    for cell, _, _ in _cells(scene):
        letters = [c for c in cell.children if isinstance(c, Text)]
        assert [t.plain for t in letters] == [sym[cell.data["dim"]]]
        assert letters[0].size >= 11
    narrow = example.scene(layout="cube", width=360)
    assert not any(isinstance(c, Text) for cell, _, _ in _cells(narrow) for c in cell.children)


def _long_caption_set() -> dt.VariantSet:
    """Six synthetic variants with a long label and a long note."""

    def chain(title: str) -> dt.Flow:
        flow = dt.Flow(title, dimensions={"year": {"size": 20}})
        a = flow.data("input", dims=["year", "batch"], stage="input")
        op = flow.op("mean", [a], symbol="μ", reduce="batch")
        flow.data("result", inputs=[op], stage="result")
        return flow

    names = ["base", *(f"v{i}" for i in range(1, 6))]
    labels = {n: f"Variant {i}" for i, n in enumerate(names)}
    labels["v3"] = "Long variant label " + "x" * 21  # 40 characters
    notes = dict.fromkeys(names, "Damage function " * 7 + "end")  # over 120 characters
    return dt.VariantSet.from_flows(
        "Long captions (synthetic)",
        {"input": "Input", "result": "Result"},
        {n: chain(labels[n]) for n in names},
        variant_notes=notes,
    )


@pytest.mark.parametrize("width", [None, 700])
def test_long_captions_stay_inside_the_canvas(width: int | None) -> None:
    doc = _long_caption_set()
    scene = doc.scene(layout="cube", detail="full", width=width)
    check_scene(scene, max_width=width)
    assert not text_overlaps(scene)
    assert "LONG VARIANT LABEL" in " ".join(t.plain for t, _ in scene.texts()).upper()


def test_operation_key_separates_variants(example: dt.VariantSet) -> None:
    plain = [t.plain for t, _ in example.scene(layout="cube", detail="full").texts()]
    fits = [i for i, t in enumerate(plain) if t == "OLS damage-function fit"]
    assert len(fits) == 3
    regional = [i for i in fits if plain[i + 1].startswith("Not found in the source")]
    assert len(regional) == 1
    assert "Regional" in plain[regional[0] + 1 : regional[0] + 4]
    stacked = [i for i, t in enumerate(plain) if t.startswith("aggregate FaIR damages (stack")]
    assert stacked
    assert "Quantile regression" in plain[stacked[0] : stacked[0] + 6]


def test_not_additive_is_not_attached_to_the_standard_variant(example: dt.VariantSet) -> None:
    plain = [t.plain for t, _ in example.scene(layout="cube", detail="full").texts()]
    at = [i for i, t in enumerate(plain) if t == "pointwise, not additive"]
    assert at
    for i in at:
        assert "Standard" not in plain[i - 1]


def test_removed_tile_carries_its_letter(example: dt.VariantSet) -> None:
    scene = example.scene(layout="cube", detail="full")
    hollow = [g for g, _, _ in _cells(scene) if g.data.get("state") == "removed"]
    assert hollow
    for g in hollow:
        assert any(isinstance(i, Text) for i in g.children)
