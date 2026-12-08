"""Hostile text and degenerate inputs through every registered layout.

All inputs are synthetic. A new layout gets this coverage for free: register it
and these tests find it.
"""

from __future__ import annotations

from collections.abc import Callable

import pytest

import okasa as dt
from okasa._chrome import favicon_link
from okasa.backends.svg import to_svg
from okasa.layouts import available_layouts, get_layout, layouts_for
from okasa.scene.labels import sample_path
from okasa.scene.primitives import Group, Text
from okasa.semantics.model import BoundData
from okasa.spec import SpecError
from okasa.testing import check_scene, check_svg, count_elements

NARROW = 700
WIDTHS = [None, NARROW]
DETAILS = ["full", "minimal"]


def _layouts(kind: str) -> list[str]:
    """Registered layouts for a kind, without the toy layouts that tests define."""
    registry = available_layouts()
    return [n for n in layouts_for(kind) if not registry[n].__module__.startswith("tests")]


FLOW_LAYOUTS = _layouts("flow")
VARIANT_LAYOUTS = _layouts("variants")

HOSTILE = {
    "script": "<script>alert(1)</script>",
    "quotes": "\"quotes\" and 'single'",
    "entity": "&amp; &lt;b&gt;",
    "cdata": "]]>",
    "long_word": "W" * 300,
    "emoji": "\U0001f680 \U0001f600 ✓",
    "rtl": "שלום עולם مرحبا",
    "empty": "",
}


def _check(doc: dt.Flow | dt.VariantSet, layout: str, *, detail: str, width: int | None) -> None:
    """Build the scene, check it, check the SVG and check the HTML export."""
    options: dict[str, object] = {"detail": detail}
    if width is not None:
        options["width"] = width
    scene = doc.scene(layout=layout, **options)
    check_scene(scene, max_width=width)
    check_svg(to_svg(scene))
    assert doc.to_svg(layout=layout, **options) == to_svg(scene), "output is not deterministic"


def _check_html(doc: dt.Flow | dt.VariantSet, layout: str) -> None:
    """Both HTML exports hold their two script elements and nothing a text injected."""
    for interactive in (True, False):
        html = doc.to_html(layout=layout, interactive=interactive)
        found = count_elements(html)
        assert found.get("script") == 2, "the HTML export must hold exactly two script elements"
        assert html.lower().count("</script") == 2, "a text closed a script element"
        for tag in ("iframe", "object", "embed", "img", "base", "form"):
            assert tag not in found, f"the HTML export holds a <{tag}> element"
        # One link only: the inline favicon of the page chrome, a data URI that loads nothing.
        assert found.get("link", 0) == 1, "the HTML export holds a <link> beyond the favicon"
        assert html.count(favicon_link()) == 1, "the one <link> is not the inline favicon"


# ---------------------------------------------------------------- hostile text


def _hostile_flow(text: str, only: str | None = None, *, keep_title: bool = False) -> dt.Flow:
    """A flow with ``text`` in every text slot, or only in the slot named ``only``."""

    def t(slot: str, fallback: str = "text") -> str:
        return text if only in (None, slot) else fallback

    flow = dt.Flow(
        "Hostile text (synthetic)" if keep_title else t("title", "Hostile text (synthetic)"),
        subtitle=t("subtitle"),
        description=t("description"),
        dimensions={"year": {"size": 20, "label": t("dim_label"), "symbol": "y"}},
    )
    a = flow.data(
        "source",
        dims=["year", "gcm"],
        id="a",
        label=t("label", "source"),
        short=t("short"),
        notes=[t("note")],
        units=t("units"),
        format=t("format"),
        code={"path": t("code_path"), "call": t("code_call")},
    )
    op = flow.op(
        "reduce",
        [a],
        id="op",
        label=t("op_label", "reduce"),
        symbol=t("symbol", "Σ")[:12],  # the spec allows at most 12 characters in a symbol
        formula=t("formula"),
        notes=[t("op_note")],
        reduce="gcm",
        op=t("op_kind"),
    )
    b = flow.data("result", id="b", label=t("result_label", "result"), inputs=[op])
    flow.external("service", [b], id="ext", label=t("external_label", "service"), dims=["year"])
    flow.stage(t("stage_label"), ["a", "op"], id="s1", sublabel=t("stage_sub"), tag=t("tag", "A"))
    flow.one_of(t("group_label"), ["b", "ext"], id="o1", sublabel=t("group_sub"))
    flow.connect("a", "ext", kind="reference", label=t("edge_label"))
    flow.note(t("flow_note"))
    flow.notation(t("notation"))
    name = t("file_name", "file.csv")
    flow.bind(
        "a",
        BoundData(
            format="CSV",
            name=name,
            path=name,
            sizes={"year": 20},
            variables=(t("variable"),),
            attrs={t("attr_key"): t("attr_value")},
        ),
    )
    flow.check(t("check_label"), True, node="a", detail=t("check_detail"))
    return flow


SLOTS = [
    "subtitle",
    "description",
    "dim_label",
    "label",
    "short",
    "note",
    "units",
    "code_path",
    "op_label",
    "symbol",
    "formula",
    "op_note",
    "op_kind",
    "result_label",
    "external_label",
    "stage_label",
    "stage_sub",
    "tag",
    "group_label",
    "group_sub",
    "edge_label",
    "flow_note",
    "notation",
    "file_name",
    "variable",
    "attr_value",
    "check_label",
    "check_detail",
]


@pytest.mark.parametrize("layout", FLOW_LAYOUTS)
@pytest.mark.parametrize("kind", HOSTILE)
@pytest.mark.parametrize("width", WIDTHS)
def test_hostile_text_in_every_slot(layout: str, kind: str, width: int | None) -> None:
    text = HOSTILE[kind]
    flow = _hostile_flow(text, keep_title=not text)  # an empty title has its own test
    _check(flow, layout, detail="full", width=width)
    _check_html(flow, layout)


@pytest.mark.parametrize("layout", FLOW_LAYOUTS)
@pytest.mark.parametrize("kind", ["script", "long_word"])
@pytest.mark.parametrize("slot", SLOTS)
@pytest.mark.parametrize("width", WIDTHS)
def test_hostile_text_in_one_slot(layout: str, kind: str, slot: str, width: int | None) -> None:
    flow = _hostile_flow(HOSTILE[kind], only=slot)
    _check(flow, layout, detail="full", width=width)


@pytest.mark.parametrize("layout", FLOW_LAYOUTS)
@pytest.mark.parametrize("kind", ["script", "long_word", "rtl"])
def test_hostile_title(layout: str, kind: str) -> None:
    flow = _hostile_flow(HOSTILE[kind], only="title")
    _check(flow, layout, detail="full", width=None)
    _check_html(flow, layout)


def test_empty_title_is_rejected() -> None:
    with pytest.raises(SpecError, match="title"):
        _ = _hostile_flow("", only="title").spec


def test_long_symbol_is_rejected() -> None:
    flow = dt.Flow("Symbols (synthetic)")
    a = flow.data("a", dims=["x"])
    with pytest.raises(SpecError, match="at most 120 characters"):
        flow.op("step", [a], symbol="W" * 121)  # the limit is 120 since spec 0.3


def _hostile_variants(text: str) -> dt.VariantSet:
    def chain(title: str, drop: bool) -> dt.Flow:
        flow = dt.Flow(title, dimensions={"year": {"size": 20, "label": text}})
        a = flow.data("input", dims=["year", "batch"], label=text or "input", stage="input")
        op = flow.op("mean", [a], label=text or "mean", symbol="μ", reduce="batch", notes=[text])
        flow.data("result", inputs=[op], label=text or "result", stage="result")
        if drop:
            flow.note(text)
        return flow

    return dt.VariantSet.from_flows(
        f"Hostile {text}"[:400],
        {"input": text or "input", "result": text or "result"},
        {"first": chain(text or "first", False), "second": chain(text or "second", True)},
        variant_notes={"first": text, "second": text},
    )


@pytest.mark.parametrize("layout", VARIANT_LAYOUTS)
@pytest.mark.parametrize("kind", HOSTILE)
@pytest.mark.parametrize("width", WIDTHS)
def test_hostile_text_in_variants(layout: str, kind: str, width: int | None) -> None:
    doc = _hostile_variants(HOSTILE[kind])
    _check(doc, layout, detail="full", width=width)
    _check_html(doc, layout)


# ------------------------------------------------------------ degenerate flows

DIMS = ["region", "year", "batch"]


def _single_data() -> dt.Flow:
    flow = dt.Flow("Single data node (synthetic)")
    flow.data("only", dims=DIMS)
    return flow


def _no_edges() -> dt.Flow:
    flow = dt.Flow("No edges (synthetic)")
    for i in range(4):
        flow.data(f"free {i}", dims=DIMS[: i % 3 + 1])
    return flow


def _two_chains() -> dt.Flow:
    flow = dt.Flow("Two chains (synthetic)")
    for tag in ("left", "right"):
        a = flow.data(f"{tag} input", dims=DIMS)
        op = flow.op(f"{tag} mean", [a], symbol="μ", reduce="batch")
        flow.data(f"{tag} output", inputs=[op])
    return flow


def _zero_dims() -> dt.Flow:
    flow = dt.Flow("Zero dimensions (synthetic)")
    a = flow.data("array", dims=DIMS)
    op = flow.op("total", [a], symbol="Σ", reduce=DIMS)
    flow.data("scalar", dims=[], inputs=[op])
    return flow


def _unknown_dims() -> dt.Flow:
    flow = dt.Flow("Unknown dimensions (synthetic)")
    a = flow.data("mystery")
    op = flow.op("transform", [a], symbol="f")
    flow.data("also unknown", inputs=[op])
    return flow


def _op_without_inputs() -> dt.Flow:
    flow = dt.Flow("Operation without inputs (synthetic)")
    op = flow.op("generate", [], symbol="f", introduce=["draw"])
    flow.data("draws", inputs=[op])
    return flow


def _op_with_five_inputs() -> dt.Flow:
    flow = dt.Flow("Operation with five inputs (synthetic)")
    sources = [flow.data(f"input {i}", dims=DIMS) for i in range(5)]
    op = flow.op("combine", sources, symbol="⋈")
    flow.data("combined", inputs=[op])
    return flow


def _many_dims() -> dt.Flow:
    flow = dt.Flow("Thirty dimensions (synthetic)")
    names = [f"dim{i:02d}" for i in range(30)]
    a = flow.data("wide", dims=names)
    op = flow.op("collapse", [a], symbol="Σ", reduce=names[:5])
    flow.data("narrower", inputs=[op])
    return flow


def _long_chain() -> dt.Flow:
    flow = dt.Flow("Chain of forty nodes (synthetic)")
    last = flow.data("start", dims=DIMS)
    for i in range(19):
        op = flow.op(f"step {i}", [last], symbol="f")
        last = flow.data(f"value {i}", inputs=[op])
    return flow


def _one_of_six() -> dt.Flow:
    flow = dt.Flow("Six alternatives (synthetic)")
    a = flow.data("input", dims=DIMS)
    members = []
    for i in range(6):
        op = flow.op(f"recipe {i}", [a], symbol="f", reduce="batch")
        members.append(op)
    out = flow.data("result", inputs=members[:1])
    for op in members[1:]:
        flow.connect(op, out)
    flow.one_of("Recipes", members, default=members[0])
    return flow


def _each_of_three() -> dt.Flow:
    flow = dt.Flow("Three parallel branches (synthetic)")
    a = flow.data("input", dims=DIMS)
    outs = []
    for i in range(3):
        op = flow.op(f"branch {i}", [a], symbol="Σ", reduce="batch")
        outs.append(flow.data(f"out {i}", inputs=[op]))
    flow.each_of("Levels", outs)
    return flow


def _stage_and_one_of() -> dt.Flow:
    flow = dt.Flow("Node in two groups (synthetic)")
    a = flow.data("input", dims=DIMS)
    x = flow.op("recipe x", [a], symbol="f", reduce="batch")
    y = flow.op("recipe y", [a], symbol="g", reduce="batch")
    out = flow.data("result", inputs=[x])
    flow.connect(y, out)
    flow.stage("Compute", [a, x, out])
    flow.one_of("Recipes", [x, y], default=x)
    return flow


def _external_ends() -> dt.Flow:
    flow = dt.Flow("External nodes (synthetic)")
    source = flow.external("upstream", dims=DIMS)
    op = flow.op("clean", [source], symbol="f")
    out = flow.data("cleaned", inputs=[op])
    flow.external("downstream", [out], dims=DIMS)
    return flow


def _reference_and_control() -> dt.Flow:
    flow = dt.Flow("Reference and control edges (synthetic)")
    a = flow.data("input", dims=DIMS)
    config = flow.data("config", dims=[])
    op = flow.op("apply", [a], symbol="f")
    out = flow.data("result", inputs=[op])
    flow.connect(config, op, kind="reference", label="parameters")
    flow.connect(a, out, kind="control", label="then")
    return flow


def _long_dimension_name() -> dt.Flow:
    flow = dt.Flow("Long dimension name (synthetic)")
    name = "d" * 40
    a = flow.data("input", dims=[name, "year"])
    op = flow.op("mean", [a], symbol="μ", reduce=name)
    flow.data("output", inputs=[op])
    return flow


FLOWS: dict[str, Callable[[], dt.Flow]] = {
    "single_data": _single_data,
    "no_edges": _no_edges,
    "two_chains": _two_chains,
    "zero_dims": _zero_dims,
    "unknown_dims": _unknown_dims,
    "op_without_inputs": _op_without_inputs,
    "op_with_five_inputs": _op_with_five_inputs,
    "thirty_dims": _many_dims,
    "chain_of_forty": _long_chain,
    "one_of_six": _one_of_six,
    "each_of_three": _each_of_three,
    "stage_and_one_of": _stage_and_one_of,
    "external_ends": _external_ends,
    "reference_and_control": _reference_and_control,
    "long_dimension_name": _long_dimension_name,
}


@pytest.mark.parametrize("layout", FLOW_LAYOUTS)
@pytest.mark.parametrize("case", FLOWS)
@pytest.mark.parametrize("width", WIDTHS)
@pytest.mark.parametrize("detail", DETAILS)
def test_degenerate_flow(layout: str, case: str, width: int | None, detail: str) -> None:
    flow = FLOWS[case]()
    _check(flow, layout, detail=detail, width=width)
    options = {"width": width} if width else {}
    if not get_layout(layout).draws_nodes:
        return  # a derived figure, such as reductions: its own tests say what it shows
    drawn = set(flow.scene(layout=layout, detail=detail, **options).node_boxes())
    expected = {n.id for n in flow.model().nodes}
    assert expected <= drawn, f"nodes not drawn: {sorted(expected - drawn)}"


# ----------------------------------------------------- degenerate variant sets


def _variant_chain(
    title: str, dims: list[str], *, stages: tuple[str, ...] = ("input", "result")
) -> dt.Flow:
    flow = dt.Flow(title)
    last = flow.data("input", dims=dims, stage=stages[0])
    if len(stages) > 1:
        op = flow.op("mean", [last], symbol="μ", reduce=dims[-1])
        flow.data("result", inputs=[op], stage=stages[1])
    return flow


def _set(
    stages: list[str], flows: dict[str, dt.Flow], title: str = "Variants (synthetic)"
) -> dt.VariantSet:
    return dt.VariantSet.from_flows(title, stages, flows)


def _one_variant() -> dt.VariantSet:
    return _set(["input", "result"], {"only": _variant_chain("Only", DIMS)})


def _one_stage() -> dt.VariantSet:
    flows = {
        "a": _variant_chain("A", DIMS, stages=("input",)),
        "b": _variant_chain("B", DIMS[:2], stages=("input",)),
    }
    return _set(["input"], flows)


def _missing_stage() -> dt.VariantSet:
    flows = {
        "full": _variant_chain("Full", DIMS),
        "short": _variant_chain("Short", DIMS, stages=("input",)),
    }
    return _set(["input", "result"], flows)


def _fourteen_dims() -> dt.VariantSet:
    names = [f"dim{i:02d}" for i in range(14)]
    flows = {
        "wide": _variant_chain("Wide", names),
        "narrow": _variant_chain("Narrow", names[:3]),
    }
    return _set(["input", "result"], flows)


def _six_variants() -> dt.VariantSet:
    flows = {f"v{i}": _variant_chain(f"Variant {i}", DIMS[: i % 3 + 1]) for i in range(6)}
    return _set(["input", "result"], flows)


def _no_shared_dims() -> dt.VariantSet:
    flows = {
        "first": _variant_chain("First", ["alpha", "beta"]),
        "second": _variant_chain("Second", ["gamma", "delta"]),
        "third": _variant_chain("Third", ["epsilon", "zeta"]),
    }
    return _set(["input", "result"], flows)


VARIANT_SETS: dict[str, Callable[[], dt.VariantSet]] = {
    "one_variant": _one_variant,
    "one_stage": _one_stage,
    "missing_stage": _missing_stage,
    "fourteen_dims": _fourteen_dims,
    "six_variants": _six_variants,
    "no_shared_dims": _no_shared_dims,
}


@pytest.mark.parametrize("layout", VARIANT_LAYOUTS)
@pytest.mark.parametrize("case", VARIANT_SETS)
@pytest.mark.parametrize("width", WIDTHS)
@pytest.mark.parametrize("detail", DETAILS)
def test_degenerate_variant_set(layout: str, case: str, width: int | None, detail: str) -> None:
    _check(VARIANT_SETS[case](), layout, detail=detail, width=width)


# ------------------------------------------------------------- very large flows


def _fan_of_two_hundred() -> dt.Flow:
    """One input, 99 parallel operations with an output each, and one collector."""
    flow = dt.Flow("Two hundred nodes, wide (synthetic)")
    source = flow.data("input", dims=DIMS)
    outputs = []
    for i in range(99):
        op = flow.op(f"op {i}", [source], symbol="f")
        outputs.append(flow.data(f"value {i}", dims=DIMS, inputs=[op]))
    flow.op("collect", outputs, symbol="Σ")
    return flow


def _chain_of_two_hundred() -> dt.Flow:
    flow = dt.Flow("Two hundred nodes, deep (synthetic)")
    last = flow.data("start", dims=DIMS)
    for i in range(99):
        op = flow.op(f"step {i}", [last], symbol="f")
        last = flow.data(f"value {i}", dims=DIMS, inputs=[op])
    return flow


LARGE: dict[str, Callable[[], dt.Flow]] = {
    "fan_of_200": _fan_of_two_hundred,
    "chain_of_200": _chain_of_two_hundred,
}


# lanes has its own open issue with one input that feeds 99 side nodes. See the review notes.
GRAPH_LIKE = [n for n in FLOW_LAYOUTS if n != "lanes"]
#: Layouts that print a footer line when a figure is far taller than it is wide.
TALL_NOTICE = {"graph", "editorial", "blocks", "compute"}


@pytest.mark.parametrize("layout", GRAPH_LIKE)
@pytest.mark.parametrize("case", LARGE)
def test_two_hundred_nodes_fit_a_narrow_width(layout: str, case: str) -> None:
    if layout == "datasheet" and case == "fan_of_200":
        pytest.skip("datasheet puts the 99 parallel blocks of one rank side by side: a known limit")
    flow = LARGE[case]()
    assert len(flow.model().nodes) >= 199
    scene = flow.scene(layout=layout, detail="full", width=NARROW)
    check_scene(scene, max_width=NARROW)
    check_svg(to_svg(scene))
    drawn = set(scene.node_boxes())
    if get_layout(layout).draws_nodes:
        assert {n.id for n in flow.model().nodes} <= drawn
    if layout in TALL_NOTICE:
        tall = any("Very tall figure" in t.plain for t, _ in scene.texts())
        assert tall == (scene.height > 8 * scene.width)
        if case == "chain_of_200":  # a chain cannot get shorter
            assert tall, "a 200-node chain at 700 px is far taller than 8 times its width"


#: Heights of the wide fixture at 700 px before its siblings formed a grid.
FAN_BEFORE = {"graph": 30860, "editorial": 19119, "blocks": 28009, "compute": 18453}


@pytest.mark.parametrize("layout", sorted(TALL_NOTICE))
def test_a_wide_fan_is_a_grid_with_one_trunk_each_way(layout: str) -> None:
    flow = _fan_of_two_hundred()
    scene = flow.scene(layout=layout, detail="full", width=NARROW)
    boxes = scene.node_boxes()
    ops = [boxes[f"op_{i}"] for i in range(99)]
    per_row: dict[int, int] = {}
    for b in ops:
        per_row[round(b.y)] = per_row.get(round(b.y), 0) + 1
    assert max(per_row.values()) >= 2, "parallel ops sit side by side"
    edges = [g for g, _, _ in scene.walk() if isinstance(g, Group) and g.role == "edge"]
    drawn = {(g.data["source"], g.data["target"]) for g in edges}
    assert drawn >= {(e.source, e.target) for e in flow.model().edges}, "every edge is drawn"
    # an op and its value stay in one column, so each chain reads straight down
    for g in edges:
        if g.data["target"].startswith("value_") and g.data["source"].startswith("op_"):
            xs = [x for c in g.children if hasattr(c, "d") for x, _ in sample_path(c.d)]
            assert max(xs) - min(xs) < 1.0, g.data
    bundles = [g for g, _, _ in scene.walk() if isinstance(g, Group) and g.role == "edge-bundle"]
    assert len(bundles) == 2, "one trunk out of the input, one into the collector"
    words = [t.plain for g in bundles for t in g.children if isinstance(t, Text)]
    assert words == ["99 edges", "99 edges"]
    assert scene.height * 2 < FAN_BEFORE[layout], "the grid makes the figure several times shorter"


@pytest.mark.parametrize("layout", GRAPH_LIKE)
def test_a_short_figure_has_no_tall_notice(layout: str) -> None:
    scene = _two_chains().scene(layout=layout)
    assert not any("Very tall figure" in t.plain for t, _ in scene.texts())
