"""The ``table`` face: geometry, ports, rows and pills."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

import okasa as dt
from okasa.faces import FaceContext, get_face
from okasa.faces.table import TableFace, balanced, baseline
from okasa.scene.primitives import Circle, Group, Rect, Scene, Text
from okasa.scene.rowfaces import (
    NodeFacts,
    RowFace,
    RowFaceContext,
    StepLine,
    node_facts,
    split_notation,
    typeset_line,
)
from okasa.scene.text import text_width, wrap
from okasa.semantics.model import NodeView, SemanticModel
from okasa.themes import load_theme
from tests.unit.v02_copies import example_spec

ROOT = Path(__file__).resolve().parents[3]
CIL = example_spec("aggregation")
FIXTURE = ROOT / "tests" / "fixtures" / "specs" / "schema_style.synthetic.yaml"


def _model(path: Path = CIL) -> SemanticModel:
    model = dt.load(path).model()
    assert isinstance(model, SemanticModel)
    return model


def _context(model: SemanticModel, **options: object) -> RowFaceContext:
    detail = str(options.pop("detail", "full"))
    theme = load_theme(str(options.pop("theme", "schema")))
    facts = node_facts(model, detail=detail)
    return RowFaceContext(theme, detail, facts=facts, **options)  # type: ignore[arg-type]


def _draw(face: TableFace, node: NodeView, ctx: FaceContext) -> tuple[Group, object]:
    geometry = face.measure(node, ctx)
    scene = Scene(theme=ctx.theme, title="Face (synthetic)")
    group = scene.group(node=node.id, role="node")
    face.draw(group, node, geometry, ctx)
    return group, geometry


def _texts(group: Group) -> list[Text]:
    out: list[Text] = []
    for child in group.children:
        if isinstance(child, Text):
            out.append(child)
        elif isinstance(child, Group):
            out.extend(_texts(child))
    return out


def test_registered_as_a_row_face() -> None:
    cls = get_face("table")
    assert cls is TableFace and issubclass(cls, RowFace)
    assert cls.narrow_below == 760
    assert cls.describe().startswith("A table per data node")


def test_table_geometry_and_ports() -> None:
    model = _model()
    face = TableFace()
    ctx = _context(model)
    geometry = face.measure(model.node("wts"), ctx)
    assert geometry.w % 4 == 0 and geometry.h % 4 == 0 and geometry.w >= 160
    ports = geometry.ports
    assert (ports["in:wts"].x, ports["in:wts"].y, ports["in:wts"].side) == (0, 14, "left")
    assert (ports["out:wts"].x, ports["out:wts"].y) == (geometry.w, 14)
    row = geometry.rows["wts#hierid"]
    assert (row.y, row.h) == (32, 22), "first row top at 32, space.row high"
    assert ports["in:wts#hierid"].y == ports["out:wts#hierid"].y == 43, "the row centre"
    assert ports["out:wts#hierid"].x == geometry.w


def test_table_ports_top_to_bottom() -> None:
    model = _model()
    ctx = _context(model, direction="TB")
    geometry = TableFace().measure(model.node("tree"), ctx)
    top, bottom = geometry.ports["in:tree"], geometry.ports["out:tree"]
    assert (top.x, top.y, top.side) == (geometry.w / 2, 0, "top")
    assert (bottom.x, bottom.y, bottom.side) == (geometry.w / 2, geometry.h, "bottom")
    assert geometry.ports["in:tree#year"].side == "left", "rows keep their side ports"


def test_baseline_follows_the_row_height() -> None:
    assert baseline(22) == 15 and baseline(20) == 14 and baseline(24) == 16


@pytest.mark.parametrize("theme", ["schema", "paper", "dark", "terminal-scope"])
def test_face_contract(theme: str) -> None:
    """Every drawn row has ports, drawing stays inside the node, text keeps the floor."""
    model = _model(FIXTURE)
    face = TableFace()
    ctx = _context(model, theme=theme)
    for node in model.nodes:
        group, geometry = _draw(face, node, ctx)
        box = group.bbox()
        assert box is not None
        assert box.x >= -0.01 and box.x2 <= geometry.w + 0.01  # type: ignore[attr-defined]
        assert box.y >= -0.01 and box.y2 <= geometry.h + 0.01  # type: ignore[attr-defined]
        drawn = {g.data["row"] for g in group.children if isinstance(g, Group) and g.role == "row"}
        assert drawn == set(geometry.rows)  # type: ignore[attr-defined]
        for row in drawn:
            assert f"in:{row}" in geometry.ports and f"out:{row}" in geometry.ports  # type: ignore[attr-defined]
        for text in _texts(group):
            assert text.size >= ctx.theme.fonts.min_size


def test_minimal_drops_variables_sizes_and_badge() -> None:
    model = _model(FIXTURE)
    face = TableFace()
    full = [t.plain for t in _texts(_draw(face, model.node("raw"), _context(model))[0])]
    group, geometry = _draw(face, model.node("raw"), _context(model, detail="minimal"))
    minimal = [t.plain for t in _texts(group)]
    assert {"value", "float32", "1,200", "zarr"} <= set(full)
    assert not {"value", "float32", "1,200", "zarr"} & set(minimal)
    assert "raw#value" not in geometry.rows  # type: ignore[attr-defined]


def test_header_order_badge_shape_word() -> None:
    model = _model()
    node = model.node("wts")
    facts = {"wts": NodeFacts(badge="parquet", status="warn")}
    ctx = RowFaceContext(load_theme("schema"), facts=facts)
    group, _ = _draw(TableFace(), node, ctx)
    texts = {t.plain: t for t in _texts(group)}
    badge, word = texts["parquet"], texts["warn"]
    shapes = [c for c in group.children if c.__class__.__name__ == "Polygon"]
    assert shapes, "the warn shape"
    shape_x = shapes[0].bbox().cx  # type: ignore[attr-defined]
    assert badge.x < shape_x < word.x, "badge, then shape, then word, right-aligned"
    assert word.fill == ctx.theme.colors.ink, "the status word is ink"


def test_reduced_row_prints_one_and_its_mark() -> None:
    model = _model(FIXTURE)
    group, _ = _draw(TableFace(), model.node("reduced"), _context(model))
    row = next(
        g for g in group.children if isinstance(g, Group) and g.data.get("row") == "reduced#batch"
    )
    assert [t.plain for t in _texts(row)] == ["↓", "E", "batch", "1"]


def test_pill_geometry_and_text_lines() -> None:
    model = _model(FIXTURE)
    face = TableFace()
    bare = RowFaceContext(load_theme("schema"))
    geometry = face.measure(model.node("rename_step"), bare)
    assert geometry.h == 28 and not geometry.rows
    assert geometry.ports["in:rename_step"].y == geometry.ports["out:rename_step"].y == 14
    assert geometry.ports["out:rename_step"].x % 4 == 0
    ctx = _context(model)
    geometry = face.measure(model.node("aggregate_int"), ctx)
    lines = ctx.of("aggregate_int").lines
    assert [line.kind for line in lines] == ["op", "needs", "warn", "warn_more", "record"]
    assert geometry.h == 28 + 14 * len(lines) + 6


def test_disc_moves_the_label() -> None:
    model = _model(FIXTURE)
    face = TableFace()
    ctx = _context(model)
    plain = RowFaceContext(ctx.theme, facts={"aggregate_ext": NodeFacts()})
    with_disc, _ = _draw(face, model.node("aggregate_ext"), ctx)
    without, _ = _draw(face, model.node("aggregate_ext"), plain)
    label = model.node("aggregate_ext").short
    x1 = next(t.x for t in _texts(with_disc) if t.plain == label)
    x0 = next(t.x for t in _texts(without) if t.plain == label)
    assert x1 - x0 == 10
    disc = next(c for c in with_disc.children if isinstance(c, Circle))
    assert disc.r * 2 == 4 and abs(disc.cx - (x1 - 7)) < 1e-6


def test_pills_take_a_shared_width() -> None:
    model = _model()
    facts = {"apply_ratio": NodeFacts(min_width=240.0)}
    ctx = RowFaceContext(load_theme("schema"), facts=facts)
    geometry = TableFace().measure(model.node("apply_ratio"), ctx)
    assert geometry.ports["out:apply_ratio"].x == 240.0


def test_a_long_name_breaks_under_the_width_cap() -> None:
    model = _model()
    long = "W" * 120
    node = model.node("wts")
    spec = node.spec.model_copy(update={"short": long})
    wide = NodeView(**{**node.__dict__, "spec": spec})
    ctx = RowFaceContext(load_theme("schema"), max_width=400.0)
    geometry = TableFace().measure(wide, ctx)
    assert geometry.w <= 400
    group, _ = _draw(TableFace(), wide, ctx)
    assert "".join(t.plain for t in _texts(group) if t.plain.startswith("W")) == long


def test_external_node_is_a_folded_table() -> None:
    model = _model()
    group, _ = _draw(TableFace(), model.node("fetch"), _context(model))
    assert "external · Zenodo" in [t.plain for t in _texts(group)]
    assert not any(isinstance(c, Rect) and c.w > 100 for c in group.children), "a path, not a rect"


def test_step_lines_keep_spec_order() -> None:
    model = _model(FIXTURE)
    facts = node_facts(model, detail="full")
    assert facts["mean_batch"].lines == (
        StepLine("op", "reduction"),
        StepLine("needs", "needs batch members are equally likely"),
        StepLine("caveat", "synthetic step"),
    )
    assert facts["stats"].lines[-1] == StepLine("caveat", "pointwise, not additive")
    assert facts["out"].lines == (
        StepLine("caveat", "synthetic output"),
        StepLine("caveat", "not for use"),
    )


# ------------------------------------------------------------------ fix round E6c (critic C2)


def test_typeset_line_returns_width_and_outlines() -> None:
    width, items = typeset_line("needs $x = 1$ here", 11.0, "#111111", "mono")
    words = [i for i in items if isinstance(i, Text)]
    assert [w.plain for w in words] == ["needs", "here"]
    math = [i for i in items if isinstance(i, Group) and i.role == "math"]
    assert len(math) == 1 and math[0].title == "x = 1"
    assert words[1].x > words[0].x and width > words[1].x
    assert typeset_line("plain words", 11.0, "#111111", "mono")[0] > 0
    assert split_notation("cost $x$ here") == [("cost ", False), ("x", True), (" here", False)]


def test_a_documented_size_prints_a_star() -> None:
    model = _model()
    facts = {"wts": NodeFacts(stars=frozenset({"wts#hierid"}))}
    group, _ = _draw(
        TableFace(), model.node("wts"), RowFaceContext(load_theme("schema"), facts=facts)
    )
    assert "24,378 *" in [t.plain for t in _texts(group)]


def test_balanced_captions_leave_no_lone_word() -> None:
    text = "aaaa bbbb cccc dddd eeee"
    width = text_width("aaaa bbbb cccc dddd", 11, "mono") + 2
    greedy = wrap(text, width, 11, "mono")
    even = balanced(text, width, 11, "mono")
    assert greedy == ["aaaa bbbb cccc dddd", "eeee"], "greedy leaves one word"
    assert even == ["aaaa bbbb cccc", "dddd eeee"]


def test_balanced_never_breaks_an_identifier() -> None:
    """Critic C3, item 21: global_consumption_ / calculation split one name."""
    text = "the global_consumption_calculation of the recipe"
    width = text_width("global_consumption_", 11, "mono") + 2
    lines = balanced(text, width, 11, "mono")
    assert "global_consumption_calculation" in lines
    assert all(not line.endswith("_") and not line.startswith("_") for line in lines)


def test_a_check_of_a_plan_prints_its_shape_word_and_sentence() -> None:
    """Critic C3, N6: a table that carries a warn or fail check prints its line."""
    model = _model()
    face = TableFace()
    lines = (StepLine("fail", "names repeat:"), StepLine("warn_more", "x"))
    facts = {"out": NodeFacts(lines=lines, status="fail")}
    ctx = RowFaceContext(load_theme("schema"), facts=facts)
    group, _ = _draw(face, model.node("out"), ctx)
    texts = [t.plain for t in _texts(group)]
    assert "fail  names repeat:" in texts and "x" in texts
    assert "fail" in texts, "the header word"
    words = [t for t in _texts(group) if t.plain.startswith("fail  ")]
    more = next(t for t in _texts(group) if t.plain == "x")
    assert more.x == words[0].x, "the second line starts at the x of the word"


def test_a_plan_shows_no_ok_and_no_unknown_status() -> None:
    from okasa.adapters import read

    flow = read(
        ROOT / "tests" / "fixtures" / "adapters" / "dscim" / "run.synthetic.yaml", adapter="dscim"
    ).flow
    model = flow.model()
    assert isinstance(model, SemanticModel)
    concept = node_facts(model, detail="full")
    plan = node_facts(model, detail="full", plan=True)
    assert {f.status for f in concept.values()} >= {"ok", "warn"}
    assert {n: f.status for n, f in plan.items() if f.status} == {"scc": "warn"}
    scc = [line.kind for line in plan["scc"].lines]
    assert scc[:2] == ["warn", "warn_more"]
    assert not any(line.kind == "warn" for line in concept["scc"].lines)


# ------------------------------------------------------------------ fix round E6e (critic C5)

SNAPSHOTS = ROOT / "tests" / "unit" / "adapters" / "snapshots"
FIGURES = [
    CIL,
    example_spec("damages"),
    SNAPSHOTS / "cil_regionalization.synthetic.yaml",
    SNAPSHOTS / "dscim_scc.run.synthetic.yaml",
]


def test_a_needs_line_that_wraps_hangs_12_px_in() -> None:
    """Critic C5, S6: the second part of a wrapped needs line read as a new statement."""
    model = _model()
    node = model.node("apply_ratio")
    ctx = _context(model, text_width=292.0)
    long = StepLine("needs", "needs no subtract_filename with denominator_col and one more key")
    facts = dict(ctx.facts)
    facts[node.id] = replace(facts[node.id], lines=(long, StepLine("needs", "needs n")))
    group, _ = _draw(TableFace(), node, replace(ctx, facts=facts))
    first = next(t for t in _texts(group) if t.plain.startswith("needs no"))
    parts = [t for t in _texts(group) if t.y > first.y and not t.plain.startswith("needs")]
    assert parts, "the long line wraps"
    assert all(t.x == first.x + 12 for t in parts), "its later parts hang 12 px in"
    assert " ".join([first.plain, *(t.plain for t in parts)]) == long.text
    short = next(t for t in _texts(group) if t.plain == "needs n")
    assert short.x == first.x, "a needs line that fits keeps the column"


@pytest.mark.parametrize("width", [None, 700])
@pytest.mark.parametrize("path", FIGURES, ids=["cil", "dscim", "cil-plan", "dscim-plan"])
def test_every_part_of_a_needs_line_is_a_statement_or_hangs(path: Path, width: int | None) -> None:
    """A wrapped needs line never reads as two conditions, in the figures and their plans."""
    model = _model(path)
    room = 292.0 if width is None else 700 - 2 * 32 - 2 * 36 - 2 * 22
    ctx = _context(model, text_width=min(292.0, room), max_width=room)
    face = TableFace()
    for node in model.nodes:
        if not node.is_op:
            continue
        for line in face._pill(node, ctx).lines:
            if line.kind == "needs":
                assert line.text.startswith("needs") or line.indent == 12, line.text
                assert not line.text.startswith("needs") or line.indent == 0, line.text
