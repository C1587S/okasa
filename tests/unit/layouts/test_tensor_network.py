"""Tests of the tensor-network layout."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import pytest

import okasa as dt
from okasa.backends.svg import to_svg
from okasa.layouts.tensor_network import GHOST_DASH, _angles, _expr_name
from okasa.scene.parts import index_letters
from okasa.scene.primitives import Group, Line, Rect, Scene, Text
from okasa.semantics.model import Dim
from okasa.testing import check_scene, check_svg, text_overlaps
from tests.unit.v02_copies import example_spec

ROOT = Path(__file__).resolve().parents[3]
EXAMPLE = example_spec("pipeline_variants")
THEMES = ["light", "print", "dark"]
LAYOUT = "tensor-network"


@pytest.fixture(scope="module")
def example() -> dt.VariantSet:
    doc = dt.load(EXAMPLE)
    assert isinstance(doc, dt.VariantSet)
    return doc


def _scene(doc: dt.VariantSet, **kw: Any) -> Scene:
    return doc.scene(layout=LAYOUT, **kw)


def _texts(scene: Scene) -> list[str]:
    return [t.plain for t, _ in scene.texts()]


def _node_groups(scene: Scene) -> dict[str, Group]:
    out: dict[str, Group] = {}
    for item, _, _ in scene.walk():
        if isinstance(item, Group) and item.node and item.role == "node":
            out.setdefault(item.node, item)
    return out


def _legs(group: Group) -> list[Line]:
    return [i for i in group.children if isinstance(i, Line)]


def _tensor_cells(doc: dt.VariantSet, scene: Scene) -> list[tuple[str, str, Group]]:
    """Return (variant id, stage id, group) of every cell that draws legs."""
    groups = _node_groups(scene)
    model = doc.model()
    cells = []
    for v in model.variants:
        for s in model.stages:
            node = v.stage_nodes.get(s.id)
            group = groups.get(f"{v.id}/{node.id}") if node else None
            if group is not None and _legs(group):
                cells.append((v.id, s.id, group))
    return cells


@pytest.mark.parametrize("which", ["example", "variants"])
@pytest.mark.parametrize("detail", ["full", "minimal"])
@pytest.mark.parametrize("theme", THEMES)
@pytest.mark.parametrize("width", [None, 700])
def test_renders_and_is_deterministic(
    request: pytest.FixtureRequest, which: str, detail: str, theme: str, width: int | None
) -> None:
    doc = request.getfixturevalue(which)
    scene = _scene(doc, detail=detail, theme=theme, width=width)
    check_scene(scene, max_width=width)
    svg = to_svg(scene)
    check_svg(svg)
    assert svg == to_svg(_scene(doc, detail=detail, theme=theme, width=width))
    assert scene.desc


@pytest.mark.parametrize("which", ["example", "variants"])
@pytest.mark.parametrize("width", [None, 700])
def test_every_node_and_operation_has_a_group(
    request: pytest.FixtureRequest, which: str, width: int | None
) -> None:
    doc = request.getfixturevalue(which)
    groups = _node_groups(_scene(doc, width=width))
    for v in doc.model().variants:
        for s in doc.model().stages:
            node = v.stage_nodes.get(s.id)
            if node is not None:
                assert f"{v.id}/{node.id}" in groups
            for op in v.stage_ops[s.id]:
                assert f"{v.id}/{op.id}" in groups


@pytest.mark.parametrize("width", [None, 700])
def test_leg_direction_is_fixed(example: dt.VariantSet, width: int | None) -> None:
    scene = _scene(example, width=width)
    model = example.model()
    angles = _angles(len(model.dims), 24.0 if width else 18.0)
    seen: dict[str, set[float]] = {}
    for vid, sid, group in _tensor_cells(example, scene):
        v = model.variant(vid)
        present = {d.name for d in v.dims_at(sid)} | set(model.removed(vid, sid))
        names = [d.name for d in model.dims if d.name in present]
        legs = _legs(group)
        assert len(legs) == len(names)
        for name, line in zip(names, legs, strict=True):
            angle = math.degrees(math.atan2(line.y1 - line.y2, line.x2 - line.x1))
            seen.setdefault(name, set()).add(round(angle, 3))
            assert angle == pytest.approx(angles[[d.name for d in model.dims].index(name)])
    assert all(len(a) == 1 for a in seen.values())
    assert len({next(iter(a)) for a in seen.values()}) == len(seen)


def test_solid_and_ghost_legs_follow_the_model(example: dt.VariantSet) -> None:
    scene = _scene(example)
    model = example.model()
    edge = scene.theme.colors.edge
    for vid, sid, group in _tensor_cells(example, scene):
        legs = _legs(group)
        ghosts = [ln for ln in legs if ln.style.dash == GHOST_DASH and ln.style.stroke == edge]
        assert len(ghosts) == len(model.removed(vid, sid))
        assert len(legs) - len(ghosts) == len(model.variant(vid).dims_at(sid))


def test_added_leg_is_heavier(example: dt.VariantSet) -> None:
    scene = _scene(example)
    model = example.model()
    checked = 0
    for vid, sid, group in _tensor_cells(example, scene):
        added = model.added(vid, sid)
        if not added:
            continue
        present = {d.name for d in model.variant(vid).dims_at(sid)} | set(model.removed(vid, sid))
        names = [d.name for d in model.dims if d.name in present]
        widths = {n: ln.style.stroke_width for n, ln in zip(names, _legs(group), strict=True)}
        for name, sw in widths.items():
            if name in added:
                checked += 1
                assert sw > 3.5
            elif name not in model.removed(vid, sid):
                assert sw < 3.5
    assert checked >= 4


@pytest.mark.parametrize("which", ["example", "variants"])
def test_skipped_operation_is_dashed(request: pytest.FixtureRequest, which: str) -> None:
    doc = request.getfixturevalue(which)
    model = doc.model()
    skipped = sum(len(model.skipped(v.id, s.id)) for v in model.variants for s in model.stages)
    assert skipped >= 1
    scene = _scene(doc)
    dashed = [
        i for i, _, _ in scene.walk() if isinstance(i, Rect) and i.style.dash == "4 3" and i.rx > 8
    ]
    assert len(dashed) == skipped
    # the mark in the keys uses a smaller rounded rectangle, so it is not counted


def test_row_end_expression_lists_the_last_letters(example: dt.VariantSet) -> None:
    scene = _scene(example)
    model = example.model()
    sym = index_letters(model.dims)
    texts = _texts(scene)
    last = model.stages[-1].id
    for v in model.variants:
        node = v.stage_nodes[last]
        assert node is not None
        expected = f"{_expr_name(node)}[{','.join(sym[d.name] for d in v.dims_at(last))}]"
        assert expected in texts
    assert "SCC[s,m,e]" in texts  # e: the FaIR emission scenario, not the damage rcp p
    assert "SCC[s,m,e,κ]" in texts


def test_shared_input_is_drawn_once(example: dt.VariantSet) -> None:
    texts = _texts(_scene(example))
    assert sum(1 for t in texts if t.startswith("D[")) == 1
    narrow = _texts(_scene(example, width=700))
    assert not any(t.startswith("D[") for t in narrow)


@pytest.mark.parametrize("which", ["example", "variants"])
@pytest.mark.parametrize("width", [None, 700])
def test_minimal_keeps_dimension_names_and_the_quantile_note(
    request: pytest.FixtureRequest, which: str, width: int | None
) -> None:
    doc = request.getfixturevalue(which)
    model = doc.model()
    full = _texts(_scene(doc, width=width))
    minimal = _texts(_scene(doc, detail="minimal", width=width))
    for d in model.dims:
        assert d.name in minimal
    assert "Operations" in full
    assert "Operations" not in minimal
    if which == "example":
        assert any("pointwise, not additive" in t for t in minimal)
    for v in model.variants:
        if v.note:
            assert v.note not in minimal


def test_letters_are_unique_withoutindex_letters(variants: dt.VariantSet) -> None:
    model = variants.model()
    assert all(d.symbol is None for d in model.dims)
    sym = index_letters(model.dims)
    assert len(set(sym.values())) == len(model.dims)
    texts = _texts(_scene(variants))
    for letter in sym.values():
        assert letter in texts


def test_derived_letters_avoid_clashes() -> None:
    dims = [
        Dim(name="batch"),
        Dim(name="b"),
        Dim(name="bb"),
        Dim(name="bbb", symbol="b"),
    ]
    sym = index_letters(dims)
    assert sym["bbb"] == "b"
    assert len(set(sym.values())) == 4


def test_no_text_overlaps(example: dt.VariantSet) -> None:
    assert text_overlaps(_scene(example)) == []
    assert text_overlaps(_scene(example, width=700)) == []


def test_legend_option_hides_the_keys(example: dt.VariantSet) -> None:
    scene = _scene(example, legend=False)
    assert "Indices" not in _texts(scene)


def test_minimal_keeps_the_caveats(example: dt.VariantSet) -> None:
    for width in (None, 700):
        assert any(
            "Regional: not found" in t
            for t in _texts(_scene(example, detail="minimal", width=width))
        )


@pytest.mark.parametrize("detail", ["full", "minimal"])
@pytest.mark.parametrize("width", [None, 700])
def test_pointwise_note_sits_by_the_quantile_operations(
    example: dt.VariantSet, detail: str, width: int | None
) -> None:
    scene = _scene(example, detail=detail, width=width)
    model = example.model()
    quant = model.variant("quantreg")
    ops = [o for s in model.stages for o in quant.stage_ops[s.id] if _not_additive_op(o)]
    assert ops
    local = [
        (t, g)
        for g, t in _row_texts(scene)
        if t.plain == "pointwise, not additive" and t.italic and t.size >= 11
    ]
    assert len(local) == len(ops)
    for other in ("standard", "gwr", "regional"):
        assert not any(
            o
            for s in model.stages
            for o in model.variant(other).stage_ops[s.id]
            if _not_additive_op(o)
        )


def _not_additive_op(op: object) -> bool:
    notes = getattr(getattr(op, "spec", None), "notes", None) or []
    return any("not additive" in n for n in notes)


def _row_texts(scene: Scene) -> list[tuple[Group, Text]]:
    out = []
    for item, _, _ in scene.walk():
        if isinstance(item, Group) and item.role == "node" and item.node:
            for child in item.children:
                if isinstance(child, Text):
                    out.append((item, child))
    return [(g, t) for g, t in out]


def test_narrow_legs_are_long_and_letters_apart(example: dt.VariantSet) -> None:
    scene = _scene(example, width=700)
    check_scene(scene, max_width=700)
    assert text_overlaps(scene) == []
    checked = 0
    for _, _, group in _tensor_cells(example, scene):
        for leg in _legs(group):
            assert math.hypot(leg.x2 - leg.x1, leg.y2 - leg.y1) >= 30.0
        letters = [c for c in group.children if isinstance(c, Text)]
        for i, a in enumerate(letters):
            for b in letters[i + 1 :]:
                checked += 1
                assert math.hypot(a.x - b.x, a.y - b.y) >= 12.0
    assert checked > 50


def test_narrow_mode_uses_few_stages_per_band(example: dt.VariantSet) -> None:
    scene = _scene(example, width=700)
    heads = [
        t.plain for t, _ in scene.texts() if t.plain in {s.title for s in example.model().stages}
    ]
    assert len(heads) == len(example.model().stages)
    ys = {round(t.y) for t, _ in scene.texts() if t.plain in heads}
    assert len(ys) >= 2


def test_ghost_legs_carry_a_muted_letter(example: dt.VariantSet) -> None:
    scene = _scene(example)
    model = example.model()
    sym = index_letters(model.dims)
    muted = scene.theme.colors.muted
    seen = 0
    for vid, sid, group in _tensor_cells(example, scene):
        gone = [sym[n] for n in model.removed(vid, sid)]
        if not gone:
            continue
        letters = [c for c in group.children if isinstance(c, Text) and c.fill == muted]
        assert sorted(t.plain for t in letters) == sorted(gone)
        assert all(t.weight == 400 for t in letters)
        seen += len(gone)
    assert seen >= 4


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
    scene = doc.scene(layout="tensor-network", detail="full", width=width)
    check_scene(scene, max_width=width)
    assert not text_overlaps(scene)
    assert "LONG VARIANT LABEL" in " ".join(t.plain for t, _ in scene.texts()).upper()


def _legend_texts(scene: Scene) -> list[str]:
    out: list[str] = []
    for item, _, _ in scene.walk():
        if isinstance(item, Group) and item.role == "legend":
            out.extend(t.plain for t, _ in _group_texts(item))
    return out


def _group_texts(group: Group) -> list[tuple[Text, int]]:
    return [(c, 0) for c in group.children if isinstance(c, Text)]


def test_operation_key_separates_variants(example: dt.VariantSet) -> None:
    plain = _legend_texts(example.scene(layout="tensor-network", detail="full"))
    fits = [i for i, t in enumerate(plain) if t == "OLS damage-function fit"]
    assert len(fits) == 3
    regional = [i for i in fits if plain[i + 1].startswith("Not found in the source")]
    assert len(regional) == 1
    assert "Regional" in plain[regional[0] + 1 : regional[0] + 4]
    stacked = [i for i, t in enumerate(plain) if t.startswith("aggregate FaIR damages (stack")]
    assert stacked
    assert "Quantile regression" in plain[stacked[0] : stacked[0] + 6]


def test_not_additive_is_not_attached_to_the_standard_variant(example: dt.VariantSet) -> None:
    for detail in ("full", "minimal"):
        plain = _legend_texts(example.scene(layout="tensor-network", detail=detail))
        at = [i for i, t in enumerate(plain) if t == "pointwise, not additive"]
        if detail == "full":
            assert at
            for i in at:
                assert "Standard" not in plain[i - 1]
        else:
            tagged = [t for t in plain if t.startswith("pointwise, not additive")]
            assert tagged
            assert all(t.endswith("Quantile regression") for t in tagged)
