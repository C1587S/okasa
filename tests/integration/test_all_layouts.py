"""Every registered layout renders every example spec it supports.

A new layout gets this coverage for free: register it and these tests find it.
"""

from __future__ import annotations

import re
import warnings
from pathlib import Path

import pytest

import okasa as dt
from okasa.backends.svg import to_svg
from okasa.layouts import available_layouts, get_layout, layouts_for
from okasa.render import measure_families
from okasa.scene.primitives import Group, Scene, Viewport
from okasa.scene.text import measured_as
from okasa.testing import check_scene, check_svg

ROOT = Path(__file__).resolve().parents[2]
TUTORIAL = ROOT / "docs" / "tutorial"
#: Every example flow, and the synthetic tutorial flows that add a table of towns, an
#: ensemble and a variant set. The label of a document is the name of its folder or file.
PATHS: dict[str, Path] = {
    **{p.parent.name: p for p in sorted((ROOT / "examples").glob("*/spec.yaml"))},
    **{
        n: TUTORIAL / f"{n}.yaml"
        for n in ("monthly", "towns", "ensemble", "stations", "orders.variants")
    },
}
SPECS = list(PATHS.values())
NARROW = 700


def _documents() -> list[tuple[str, str]]:
    """Return (label, kind) for every example document and every variant as a flow."""
    out: list[tuple[str, str]] = []
    for path in SPECS:
        doc = dt.load(path)
        label = next(n for n, p in PATHS.items() if p == path)
        out.append((label, doc.spec.kind))
        if isinstance(doc, dt.VariantSet):
            out.extend((f"{label}:{v}", "flow") for v in doc.variant_ids)
    return out


def _load(label: str) -> dt.Flow | dt.VariantSet:
    """Load an example. Run records next to the spec are attached, as the gallery does."""
    name, _, variant = label.partition(":")
    doc = dt.load(PATHS[name])
    if variant:
        assert isinstance(doc, dt.VariantSet)
        return doc.flow(variant)
    runs = PATHS[name].with_name("runs.json")
    if isinstance(doc, dt.Flow) and runs.exists():
        doc.bind_runs(runs)
    return doc


def _layouts(label: str, kind: str) -> list[str]:
    """Registered layouts that can draw a document, without the toy layouts of the tests.

    A layout that needs execution facts or run records is tried on the examples
    that have them.
    """
    registry = available_layouts()
    fitting = layouts_for(kind, _load(label).model())
    return [n for n in fitting if not registry[n].__module__.startswith("tests")]


CASES = [(label, layout) for label, kind in _documents() for layout in _layouts(label, kind)]

#: Known limits of layouts, by (test, example, layout) or by (test, example, layout, detail).
#: Strict: a fix turns its case into a failure, and its line here must go.
KNOWN_DEFECTS: dict[tuple[str, ...], str] = {}


def _check_notation(scene: Scene) -> None:
    """Every typeset formula stays inside the canvas. ``check_scene`` sees only text items."""
    for item, dx, dy in scene.walk():
        if isinstance(item, Group) and item.role == "math":
            box = item.bbox()
            assert box is not None, item.title
            box = box.moved(dx, dy)
            inside = (
                box.x >= -1 and box.y >= -1
                and box.x2 <= scene.width + 1 and box.y2 <= scene.height + 1
            )  # fmt: skip
            assert inside, f"notation {item.title!r} leaves the canvas at {box}"


def _known(
    request: pytest.FixtureRequest, label: str, layout: str, detail: str | None = None
) -> None:
    """Mark a case of KNOWN_DEFECTS as an expected failure."""
    name = request.function.__name__
    reason = KNOWN_DEFECTS.get((name, label, layout, detail or "")) or KNOWN_DEFECTS.get(
        (name, label, layout)
    )
    if reason:
        request.applymarker(pytest.mark.xfail(strict=True, reason=reason))


def test_every_builtin_layout_is_tried_on_some_example() -> None:
    """A layout with needs must have an example that meets them, or it is never tested."""
    registry = available_layouts()
    builtin = {
        n
        for n, cls in registry.items()
        if cls.__module__.startswith("okasa.") and cls.supports & {"flow", "variants"}
    }  # a worked example is not a flow: it is tried on its own examples below
    assert builtin <= {layout for _, layout in CASES}


def test_examples_exist() -> None:
    names = set(PATHS)
    assert {"quickstart", "slurm_followup"} <= names


@pytest.mark.parametrize(("label", "layout"), CASES)
@pytest.mark.parametrize("detail", ["full", "minimal"])
def test_layout_renders_example(
    label: str, layout: str, detail: str, request: pytest.FixtureRequest
) -> None:
    _known(request, label, layout, detail)
    doc = _load(label)
    scene = doc.scene(layout=layout, detail=detail)
    check_scene(scene)
    _check_notation(scene)
    svg = to_svg(scene)
    check_svg(svg)
    assert svg == to_svg(doc.scene(layout=layout, detail=detail)), "output is not deterministic"
    assert "data-icon" not in svg, "a figure draws icons only when a pack was chosen"


#: Layouts that draw node icons when a pack is chosen.
ICON_LAYOUTS = (
    "lanes",
    "graph",
    "editorial",
    "blocks",
    "compute",
    "method-panels",
    "method-steps",
    "method-anatomy",
)


@pytest.mark.parametrize(("label", "layout"), [c for c in CASES if c[1] in ICON_LAYOUTS])
def test_layout_draws_icons_of_a_chosen_pack(label: str, layout: str) -> None:
    """With ``icons=`` the figure keeps the layout rules and every icon is a whole 16 px box."""
    doc = _load(label)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # the notation warnings of some examples
        scene = doc.scene(layout=layout, icons="open")
    check_scene(scene)
    _check_notation(scene)
    check_svg(to_svg(scene))
    for item, dx, dy in scene.walk():
        if isinstance(item, Group) and item.role == "icon":
            assert item.data["icon"].startswith("open:")
            for box in item.children:
                assert isinstance(box, Viewport) and box.w == box.h == 16
                x, y = box.x + dx + item.dx, box.y + dy + item.dy
                assert abs(x - round(x)) < 1e-6 and abs(y - round(y)) < 1e-6, "whole pixels"


@pytest.mark.parametrize(("label", "layout"), CASES)
@pytest.mark.parametrize("detail", ["full", "minimal"])
def test_layout_fits_a_narrow_notebook(
    label: str, layout: str, detail: str, request: pytest.FixtureRequest
) -> None:
    _known(request, label, layout, detail)
    scene = _load(label).scene(layout=layout, detail=detail, width=NARROW)
    check_scene(scene, max_width=NARROW)
    _check_notation(scene)
    check_svg(to_svg(scene))


@pytest.mark.parametrize(("label", "layout"), CASES)
@pytest.mark.parametrize("theme", ["print", "dark"])
def test_layout_renders_in_other_themes(
    label: str, layout: str, theme: str, request: pytest.FixtureRequest
) -> None:
    _known(request, label, layout)
    scene = _load(label).scene(layout=layout, theme=theme)
    check_scene(scene)
    check_svg(to_svg(scene))


def _theme_cases() -> list[tuple[str, str]]:
    """Two examples per layout for the theme matrix. ``graph`` runs every example."""
    out: list[tuple[str, str]] = []
    for layout in dict.fromkeys(name for _, name in CASES):
        labels = [label for label, name in CASES if name == layout]
        out += [(label, layout) for label in (labels if layout == "graph" else labels[:2])]
    return out


@pytest.mark.parametrize(("label", "layout"), _theme_cases())
@pytest.mark.parametrize("theme", dt.available_themes())
def test_layout_renders_in_every_theme(
    label: str, layout: str, theme: str, request: pytest.FixtureRequest
) -> None:
    """Every built-in theme works on every layout, at least with its tokens."""
    _known(request, label, layout)
    doc = _load(label)
    scene = doc.scene(layout=layout, theme=theme)
    assert scene.theme.name == theme
    with measured_as(measure_families(scene.theme)):  # text measured in the font it is drawn in
        check_scene(scene)
    svg = to_svg(scene)
    check_svg(svg)
    ground = scene.theme.minard.paper if layout == "minard" else scene.theme.colors.canvas
    assert f'fill="{ground}"' in svg, "the canvas of the theme (minard: its paper)"


#: Layouts that draw run records, not the flow. They show the operations that ran and
#: no data node or dimension. Their own tests say what they must show.
RUN_LAYOUTS = {"timeline"}


@pytest.mark.parametrize(("label", "layout"), [c for c in CASES if c[1] not in RUN_LAYOUTS])
def test_minimal_keeps_every_node_and_every_dimension_name(
    label: str, layout: str, request: pytest.FixtureRequest
) -> None:
    _known(request, label, layout)
    if not get_layout(layout).draws_nodes:
        pytest.skip(f"{layout} draws a figure derived from the flow, not its nodes")
    doc = _load(label)
    svg = doc.to_svg(layout=layout, detail="minimal")
    model = doc.model()
    names = [d.name for d in model.dims]
    missing = [n for n in names if n not in svg]
    assert not missing, f"minimal detail lost dimension names: {missing}"


@pytest.mark.parametrize(("label", "layout"), [c for c in CASES if ":" not in c[0]])
def test_every_flow_node_is_drawn(label: str, layout: str) -> None:
    doc = _load(label)
    if not isinstance(doc, dt.Flow):
        pytest.skip("variant sets are checked by the comparison layout tests")
    if not get_layout(layout).draws_nodes:
        pytest.skip(f"{layout} draws a figure derived from the flow, not its nodes")
    scene = doc.scene(layout=layout)
    drawn = set(scene.node_boxes())
    model = doc.model()
    expected = {n.id for n in model.nodes}
    if layout in RUN_LAYOUTS:
        assert model.runs is not None
        expected = {r.node for r in model.runs.records}
    assert expected <= drawn, f"nodes not drawn: {sorted(expected - drawn)}"


# ------------------------------------------------------------- dimension names

#: Layouts that draw every data node with its dimensions. Other layouts show dimensions
#: per stage, per row or not at all, and have their own tests.
NODE_LAYOUTS = ["lanes", "graph", "editorial", "blocks", "compute"]
FLOW_EXAMPLES = [label for label, kind in _documents() if kind == "flow"]
NAME_CASES = [
    (label, layout, detail, width)
    for label in FLOW_EXAMPLES
    for layout in NODE_LAYOUTS
    for detail in ("full", "minimal")
    for width in (None, NARROW)
]


def _node_text(scene: object, node_id: str) -> str:
    from okasa.scene.primitives import Group

    parts: list[str] = []
    for item, _, _ in scene.walk():  # type: ignore[attr-defined]
        if isinstance(item, Group) and item.node == node_id:
            parts.extend(t.plain for t, _ in _group_texts(item))
    return "  ".join(parts)


def _group_texts(group: object) -> list[tuple[object, None]]:
    from okasa.scene.primitives import Group, Text

    out: list[tuple[object, None]] = []
    for child in group.children:  # type: ignore[attr-defined]
        if isinstance(child, Text):
            out.append((child, None))
        elif isinstance(child, Group):
            out.extend(_group_texts(child))
    return out


@pytest.mark.parametrize(("label", "layout", "detail", "width"), NAME_CASES)
def test_known_dimensions_are_named(
    label: str, layout: str, detail: str, width: int | None
) -> None:
    """A data node with known dimensions prints every name, or some names and a +n count."""
    flow = _load(label)
    assert isinstance(flow, dt.Flow)
    _assert_named(flow, layout, detail, width)


def _assert_named(flow: dt.Flow, layout: str, detail: str, width: int | None) -> None:
    options: dict[str, object] = {"detail": detail}
    if width:
        options["width"] = width
    scene = flow.scene(layout=layout, **options)
    whole = " ".join(t.plain for t, _ in scene.texts())
    for node in flow.model().nodes:
        if not node.is_data or not node.dims:
            continue
        names = [d.name for d in node.dims]
        # lanes name each dimension once, on its lane
        text = whole if layout == "lanes" else _node_text(scene, node.id)
        shown = [n for n in names if re.search(rf"(?<![\w]){re.escape(n)}(?![\w])", text)]
        missing = len(names) - len(shown)
        counted = re.search(r"\+\s?(\d+)", text)
        assert shown, f"{layout}/{detail}/{width}: node {node.id!r} prints no dimension name"
        if missing:
            assert counted and int(counted.group(1)) >= missing, (
                f"{layout}/{detail}/{width}: node {node.id!r} shows {shown} of {names} "
                "without a +n count"
            )


@pytest.mark.parametrize("layout", NODE_LAYOUTS)
@pytest.mark.parametrize("detail", ["full", "minimal"])
@pytest.mark.parametrize("width", [None, NARROW])
def test_many_long_dimension_names_are_counted(layout: str, detail: str, width: int | None) -> None:
    flow = dt.Flow("Thirty dimensions (synthetic)")
    names = [f"dimension_{i:02d}" for i in range(30)]
    a = flow.data("wide", dims=names)
    op = flow.op("collapse", [a], symbol="Σ", reduce=names[:5])
    flow.data("narrower", inputs=[op])
    _assert_named(flow, layout, detail, width)


WORKED = sorted((ROOT / "examples").glob("worked_*/worked.yaml"))


def test_worked_examples_exist_and_the_layout_draws_only_them() -> None:
    assert len(WORKED) >= 2
    cls = get_layout("worked-example")
    assert cls.supports == {"worked-example"}
    assert "worked-example" in layouts_for("worked-example")
    assert "worked-example" not in layouts_for("flow") + layouts_for("variants")


@pytest.mark.parametrize("path", WORKED, ids=lambda p: p.parent.name)
@pytest.mark.parametrize("detail", ["full", "minimal"])
@pytest.mark.parametrize("width", [None, NARROW])
def test_worked_example_renders(path: Path, detail: str, width: int | None) -> None:
    doc = dt.load(path)
    scene = doc.scene(layout="worked-example", detail=detail, width=width)
    check_scene(scene)
    _check_notation(scene)
    svg = to_svg(scene)
    check_svg(svg)
    assert "ILLUSTRATIVE" in svg and "Illustrative values." in svg
    assert svg == to_svg(doc.scene(layout="worked-example", detail=detail, width=width))
