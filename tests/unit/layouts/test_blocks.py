"""Tests of the blocks layout. All data is synthetic."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

import okasa as dt
from okasa.backends.svg import to_svg
from okasa.layouts import get_layout
from okasa.scene.primitives import Group, Line, Polygon, Rect, Scene, Text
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


def _groups(scene: Scene, role: str) -> list[Group]:
    return [i for i, _, _ in scene.walk() if isinstance(i, Group) and i.role == role]


def _node_group(scene: Scene, node_id: str) -> Group:
    return next(g for g in _groups(scene, "node") if g.node == node_id)


def _descendants(group: Group) -> list[Any]:
    out: list[Any] = []
    for child in group.children:
        out.append(child)
        if isinstance(child, Group):
            out.extend(_descendants(child))
    return out


def _texts(group: Group) -> list[str]:
    return [i.plain for i in _descendants(group) if isinstance(i, Text)]


def _all_text(scene: Scene) -> str:
    return "\n".join(t.plain for t, _ in scene.texts())


def _front(scene: Scene, node_id: str) -> tuple[float, float]:
    """Width and height of the front face of a cuboid."""
    for item in _descendants(_node_group(scene, node_id)):
        if isinstance(item, Polygon) and len(item.points) == 4:
            xs = [p[0] for p in item.points]
            ys = [p[1] for p in item.points]
            return max(xs) - min(xs), max(ys) - min(ys)
    raise AssertionError("no front face")


@pytest.mark.parametrize("name", EXAMPLES)
@pytest.mark.parametrize("detail", ["full", "minimal"])
def test_every_node_and_edge_is_drawn(name: str, detail: str) -> None:
    flow = _load(name)
    scene = flow.scene(layout="blocks", detail=detail)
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
    check_svg(to_svg(scene))


def test_cuboids_have_one_footprint(aggregation: dt.Flow) -> None:
    scene = aggregation.scene(layout="blocks")
    big = _front(scene, "leaves")  # hierid has 24,378
    unknown = _front(scene, "aggregated")  # gid_1 is unknown
    assert big == unknown
    rects = [i for i in _descendants(_node_group(scene, "out")) if isinstance(i, Rect)]
    table = rects[0]
    assert (table.w, table.h) == big  # a table keeps the footprint
    sized = aggregation.scene(layout="blocks", block=80)
    assert _front(sized, "leaves") != big


def test_full_detail_prints_sizes_on_edges(aggregation: dt.Flow) -> None:
    scene = aggregation.scene(layout="blocks")
    leaves = _texts(_node_group(scene, "leaves"))
    assert "24,378" in leaves
    assert any("?" in t for t in _texts(_node_group(scene, "aggregated")))
    assert any("×" in t for t in leaves)


def test_unknown_edges_are_dashed(aggregation: dt.Flow) -> None:
    scene = aggregation.scene(layout="blocks")

    def dashed(node: str) -> int:
        group = _node_group(scene, node)
        return sum(1 for i in _descendants(group) if isinstance(i, Line) and i.style.dash == "4 3")

    assert dashed("aggregated") > 0
    assert dashed("leaves") > 0  # year and the others are unknown
    sizes = aggregation.scene(layout="blocks", detail="minimal")
    assert dashed("aggregated") == sum(
        1
        for i in _descendants(_node_group(sizes, "aggregated"))
        if isinstance(i, Line) and i.style.dash == "4 3"
    )


def test_minimal_detail_keeps_names_and_the_additive_note() -> None:
    flow = _load("aggregation")
    scene = flow.scene(layout="blocks", detail="minimal")
    text = _all_text(scene)
    body = "\n".join(t for g in _groups(scene, "node") for t in _texts(g))
    assert "24,378" not in body and " ?" not in body
    assert "intersect · measure" not in text
    for dim in flow.model().dims:
        assert dim.name in text
    assert "not additive" in text


def test_note_and_symbol_in_full_detail() -> None:
    flow = _load("aggregation")
    text = _all_text(flow.scene(layout="blocks"))
    assert "intersect · measure" in text
    assert "Σ" in text
    assert "hierid → GID_1" in text


def test_code_chip_uses_call_or_label() -> None:
    flow = dt.Flow("Code demo (synthetic)", id="code-demo")
    x = flow.data("x", dims=["a", "b"])
    w = flow.data("W", dims=["a", "c"])
    op = flow.op(
        "apply weights",
        [x, w],
        contract={"a": "c"},
        code={"call": 'apply_weights(x, W, kind="extensive")'},
    )
    flow.data("y", inputs=[op])
    other = flow.op("plain op", ["y"], reduce=["c"])
    flow.data("z", inputs=[other])
    scene = flow.scene(layout="blocks")
    chip = " ".join(_texts(_node_group(scene, op))[:2])
    assert chip == 'apply_weights(x, W, kind="extensive")'
    assert "apply weights" in _texts(_node_group(scene, op))
    assert "plain op" in _texts(_node_group(scene, other))
    assert "plain op" not in "".join(_texts(_node_group(scene, op)))


def test_long_code_wraps_in_three_lines() -> None:
    flow = dt.Flow("Long code (synthetic)", id="long-code")
    a = flow.data("a", dims=["t", "u"])
    call = "pooled_statistics(" + ", ".join(f"argument_{i}=value_{i}" for i in range(12)) + ")"
    op = flow.op("long", [a], reduce=["t"], code={"call": call})
    flow.data("b", inputs=[op])
    scene = flow.scene(layout="blocks")
    lines = [t for t in _texts(_node_group(scene, op)) if "argument" in t or "pooled" in t]
    assert 2 <= len(lines) <= 3
    assert max(len(t) for t in lines) * 0.602 * 11.5 <= 230


def _bound(aggregation: dt.Flow) -> dt.Flow:
    aggregation.bind(
        "leaves",
        BoundData(
            "ZARR",
            "leaves_synthetic.zarr",
            sizes={"hierid": 24378, "year": 15, "batch": 15, "gcm": 33, "rcp": 2},
            chunks={"hierid": 600, "year": 15, "batch": 40, "gcm": 1, "rcp": 2},
            dtype="float32",
            nbytes=768000,
        ),
    )
    aggregation.check("weights sum to one", True, node="weights")
    aggregation.check("coverage", None, node="apply")
    aggregation.check("negative values", False, node="aggregated")
    return aggregation


def _grid(scene: Scene, node: str) -> dict[str, int]:
    out: dict[str, int] = {}
    for g in _descendants(_node_group(scene, node)):
        if isinstance(g, Group) and g.role == "chunk-grid":
            out[g.data["dim"]] = sum(1 for i in g.children if isinstance(i, Line))
    return out


def test_inspect_mode_draws_chunks_checks_and_dtype(aggregation: dt.Flow) -> None:
    flow = _bound(aggregation)
    scene = flow.scene(layout="blocks")
    grid = _grid(scene, "leaves")
    # 41 chunks along hierid, capped at 8 cells: 7 lines on each of two faces
    assert grid == {"hierid": 14}
    text = "\n".join(_texts(_node_group(scene, "leaves")))
    assert "41 chunks of 600" in text
    assert "year 15 · 1 chunk" in text
    assert "ZARR · float32 · 768.0 kB" in text
    all_text = _all_text(scene)
    assert "Checks" in all_text and "negative values" in all_text
    assert "Grid lines count chunks" in all_text
    marks = [i for i, _, _ in scene.walk() if getattr(i, "text", None) == "?"]
    assert marks
    check_scene(scene)
    check_scene(flow.scene(layout="blocks", width=700), max_width=700)


def test_chunk_lines_are_literal(aggregation: dt.Flow) -> None:
    flow = _bound(aggregation)
    flow.bind(
        "leaves",
        BoundData(
            "ZARR",
            "l.zarr",
            sizes={"hierid": 24378, "year": 15, "batch": 15, "gcm": 33, "rcp": 2},
            chunks={"hierid": 6000, "year": 5, "batch": 15},
        ),
    )
    grid = _grid(flow.scene(layout="blocks"), "leaves")
    assert grid["hierid"] == 2 * (5 - 1)  # 5 chunks, 4 lines on each of two faces
    assert grid["year"] == 2 * (3 - 1)
    assert "batch" not in grid


def test_concept_mode_has_no_grid_and_says_so(aggregation: dt.Flow) -> None:
    scene = aggregation.scene(layout="blocks")
    assert not any(isinstance(i, Group) and i.role == "chunk-grid" for i, _, _ in scene.walk())
    text = _all_text(scene)
    assert "No chunks without data." in text
    assert "Edge length does not encode size." in text
    assert "Checks" not in text


@pytest.mark.parametrize("name", EXAMPLES)
@pytest.mark.parametrize("detail", ["full", "minimal"])
def test_narrow_width_steps_down_into_rows(name: str, detail: str) -> None:
    scene = _load(name).scene(layout="blocks", detail=detail, width=700)
    check_scene(scene, max_width=700)
    assert scene.meta["direction"] == "LR"


def test_direction_can_be_forced(aggregation: dt.Flow) -> None:
    assert aggregation.scene(layout="blocks", direction="LR").meta["direction"] == "LR"
    assert aggregation.scene(layout="blocks", direction="TB").meta["direction"] == "TB"
    with pytest.raises(ValueError, match="direction"):
        aggregation.scene(layout="blocks", direction="up")


def test_legend_option(aggregation: dt.Flow) -> None:
    assert _groups(aggregation.scene(layout="blocks"), "legend")
    assert not _groups(aggregation.scene(layout="blocks", legend=False), "legend")


def test_groups_are_framed() -> None:
    scene = _load("aggregation").scene(layout="blocks")
    kinds = {g.data.get("kind") for g in _groups(scene, "group")}
    assert "one_of" in kinds


@pytest.mark.parametrize("theme", ["light", "dark", "print"])
def test_themes_render(aggregation: dt.Flow, theme: str) -> None:
    check_svg(aggregation.to_svg(layout="blocks", theme=theme))


def test_output_is_deterministic() -> None:
    flow = _load("aggregation")
    a = flow.to_svg(layout="blocks")
    assert a == _load("aggregation").to_svg(layout="blocks")


def test_quickstart_has_no_text_overlaps() -> None:
    scene = _load("quickstart").scene(layout="blocks")
    assert text_overlaps(scene) == []
    assert scene.desc and scene.title


@pytest.mark.parametrize("name", EXAMPLES)
def test_text_overlap_counts_are_small(name: str) -> None:
    scene = _load(name).scene(layout="blocks")
    assert len(text_overlaps(scene)) <= 2


@pytest.mark.parametrize("name", EXAMPLES)
@pytest.mark.parametrize("width", [None, 700])
def test_no_text_ends_with_an_ellipsis_in_full_detail(name: str, width: int | None) -> None:
    options = {} if width is None else {"width": width}
    scene = _load(name).scene(layout="blocks", detail="full", **options)
    cut = [t.plain for t, _ in scene.texts() if t.plain.endswith("…")]
    assert cut == []


@pytest.mark.parametrize("width", [None, 700])
def test_frame_tag_is_whole_and_carries_the_sublabel(width: int | None) -> None:
    options = {} if width is None else {"width": width}
    scene = _load("aggregation").scene(layout="blocks", detail="full", **options)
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
    scene = aggregation.scene(layout="blocks", detail="full")
    assert text_overlaps(scene) == []


# ------------------------------------------------------------------ second critique


def _spans(group: Group) -> list[Any]:
    return [
        s
        for i in _descendants(group)
        if isinstance(i, Text) and not isinstance(i.text, str)
        for s in i.text
    ]


def _dash_lines(group: Group) -> int:
    return sum(1 for i in _descendants(group) if isinstance(i, Line) and i.style.dash)


def _file_bound(flow: dt.Flow) -> dt.Flow:
    flow.bind(
        "leaves",
        BoundData(
            "ZARR",
            "leaves_synthetic.zarr",
            sizes={"hierid": 24378, "year": 15, "batch": 15, "gcm": 33, "rcp": 2},
        ),
    )
    return flow


def test_inspect_prints_read_in_ink_and_declared_muted_upright(aggregation: dt.Flow) -> None:
    scene = _file_bound(aggregation).scene(layout="blocks")
    colors = scene.theme.colors
    read = [s for s in _spans(_node_group(scene, "leaves")) if s.text.strip() == "24,378"]
    assert read and all(s.fill == colors.ink and not s.italic for s in read)
    flow_wide = [s for s in _spans(_node_group(scene, "weights")) if s.text.strip() == "24,378"]
    assert flow_wide and all(s.fill == colors.muted and not s.italic for s in flow_wide)


def test_inspect_dashes_blocks_that_are_not_bound(aggregation: dt.Flow) -> None:
    concept = aggregation.scene(layout="blocks")
    bound = _file_bound(aggregation).scene(layout="blocks")
    # the weights block is not bound: dashed in inspect mode, and not before
    inspect_dashes = _dash_lines(_node_group(bound, "weights"))
    assert inspect_dashes > _dash_lines(_node_group(concept, "weights"))
    full = [i for i in _descendants(_node_group(bound, "weights")) if isinstance(i, Line)]
    assert any(i.style.dash == "4 3" for i in full)


def test_key_line_only_in_inspect_mode(aggregation: dt.Flow) -> None:
    key = "read from the file · declared in the spec · derived from the changes"
    assert key not in _all_text(aggregation.scene(layout="blocks"))
    assert key in _all_text(_file_bound(aggregation).scene(layout="blocks"))


def test_table_glyph_gives_a_table_block_not_a_cuboid() -> None:
    flow = _load("aggregation")
    scene = flow.scene(layout="blocks")
    tables = [n for n in flow.model().nodes if n.glyph == "table" and n.dims]
    assert tables
    for node in tables:
        group = _node_group(scene, node.id)
        assert not any(isinstance(i, Polygon) for i in _descendants(group)), node.id
        text = " ".join(_texts(group))
        for dim in node.dims or ():
            assert dim.name in text, (node.id, dim.name)
    minimal = flow.scene(layout="blocks", detail="minimal")
    assert "24,378" not in " ".join(_texts(_node_group(minimal, "tree")))


def test_code_breaks_at_a_separator_not_inside_a_word() -> None:
    from okasa.layouts.blocks import _wrap_code

    lines = _wrap_code("estimate_damage_functions.do", 100.0, 3)
    assert lines[0].endswith("_")
    assert "".join(lines) == "estimate_damage_functions.do"


def test_the_circled_plus_in_a_caption_is_drawn_from_the_outline_table() -> None:
    """In a serif font the glyph is about 6 px. It must look like the other symbols.

    Symbols come from the outline table in every theme, at the formula step.
    """
    scene = _load("method_stages").scene(layout="blocks")
    marks = [
        item
        for item, _, _ in scene.walk()
        if isinstance(item, Group) and item.role == "math" and item.aria_label == "⊕"
    ]
    assert marks
    for mark in marks:
        box = mark.bbox()
        assert box is not None and box.w >= 10.0  # as wide as the other symbols, not 6 px
    assert not any("⊕" in text.plain for text, _ in scene.texts())


def _tag_texts(frame: Group) -> list[Text]:
    """The texts of the tag of a frame. The tag is a group that may slide clear of edges."""
    tags = [c for c in frame.children if isinstance(c, Group) and c.role == "frame-tag"]
    return [t for g in tags for t in g.children if isinstance(t, Text)]


def test_minimal_prints_the_name_of_an_alternative_once() -> None:
    scene = _load("aggregation").scene(layout="blocks", detail="minimal")
    for node in ("apply", "apply_intensive", "apply_ratio"):
        texts = [t.plain for t in _all_texts(_node_group(scene, node))]
        assert any(t.startswith("apply_weights") for t in texts), (node, texts)
        assert not any(t.startswith("apply ·") for t in texts), (node, texts)


def _all_texts(group: Group) -> list[Text]:
    out: list[Text] = []
    for item in group.children:
        if isinstance(item, Text):
            out.append(item)
        elif isinstance(item, Group):
            out += _all_texts(item)
    return out


TOWNS = ROOT / "docs" / "tutorial" / "towns.yaml"


def _towns() -> dt.Flow:
    doc = dt.load(TOWNS)
    assert isinstance(doc, dt.Flow)
    return doc


def test_default_direction_is_left_to_right() -> None:
    assert get_layout("blocks").options["direction"] == "lr"
    assert _towns().scene(layout="blocks").meta["direction"] == "LR"


def test_towns_steps_down_into_rows_at_700() -> None:
    scene = _towns().scene(layout="blocks", width=700)
    check_scene(scene, max_width=700)
    assert scene.meta["direction"] == "LR"
    assert scene.width <= 700 + 0.5


def test_direction_is_case_insensitive_and_auto_means_lr() -> None:
    for word in ("lr", "LR", "auto"):
        assert _towns().scene(layout="blocks", direction=word).meta["direction"] == "LR"
    for word in ("tb", "TB"):
        assert _towns().scene(layout="blocks", direction=word, width=700).meta["direction"] == "TB"
    with pytest.raises(ValueError, match="direction must be 'lr' or 'tb', not 'x'"):
        _towns().scene(layout="blocks", direction="x")


def test_top_to_bottom_note_only_on_the_last_resort() -> None:
    import warnings

    with warnings.catch_warnings():
        warnings.simplefilter("error")
        _towns().scene(layout="blocks", width=700)
        _towns().scene(layout="blocks", direction="tb", width=700)
    with pytest.warns(
        UserWarning, match="drawn top to bottom: the flow does not fit left to right"
    ):
        scene = _towns().scene(layout="blocks", width=280)
    assert scene.meta["direction"] == "TB"
