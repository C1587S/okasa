"""Layout plugins: registration, options and the render pipeline."""

from __future__ import annotations

import pytest

import okasa as dt
from okasa.layouts import Layout, available_layouts, get_layout, layouts_for, register
from okasa.scene import Scene
from okasa.scene.parts import dim_chips, op_symbol, title_block
from okasa.testing import check_scene, check_svg


@register("test-timeline")
class Timeline(Layout):
    """Nodes on one line in rank order. A minimal layout used by the tests."""

    supports = {"flow"}
    options = {"spacing": 150}

    def build(self, model, *, detail, theme):
        scene = Scene(theme=theme, title=model.title, desc="Nodes in rank order")
        y = title_block(scene, model, theme, width=self.width or 900, detail=detail)
        x = 32.0
        for node in model.nodes:
            g = scene.group(node=node.id, role="node")
            if node.is_op:
                op_symbol(g, x + 20, y + 20, node.symbol, theme)
            else:
                g.text(x, y + 24, node.short, size=12, fill=theme.colors.ink, weight=600)
                dim_chips(
                    g,
                    x,
                    y + 46,
                    node.dims or (),
                    theme,
                    self.opt["spacing"] - 20,
                    size=detail == "full",
                )
            x += self.opt["spacing"]
        return scene.fit()


def test_registered_layout_is_listed_and_described() -> None:
    assert get_layout("test-timeline") is Timeline
    assert "test-timeline" in available_layouts()
    assert "test-timeline" in layouts_for("flow")
    assert "test-timeline" not in layouts_for("variants")
    assert Timeline.describe().startswith("Nodes on one line")
    assert Timeline.name == "test-timeline"


def test_layout_renders_through_the_pipeline(aggregation: dt.Flow) -> None:
    scene = aggregation.scene(layout="test-timeline")
    check_scene(scene)
    assert scene.meta["layout"] == "test-timeline" and scene.meta["mode"] == "concept"
    svg = aggregation.to_svg(layout="test-timeline", detail="minimal", theme="dark")
    root = check_svg(svg)
    nodes = {g.get("data-node") for g in root.iter("{http://www.w3.org/2000/svg}g")}
    assert {"leaves", "apply", "out"} <= nodes
    assert aggregation.to_svg(layout="test-timeline") == aggregation.to_svg(layout="test-timeline")
    assert aggregation.show(layout="test-timeline")._repr_svg_().startswith("<svg")


def test_layout_options_are_checked(aggregation: dt.Flow) -> None:
    aggregation.scene(layout="test-timeline", spacing=200)
    with pytest.raises(ValueError, match="has no option 'spacng'. Options: spacing, width"):
        aggregation.scene(layout="test-timeline", spacng=1)


def test_unknown_names_list_the_choices(aggregation: dt.Flow) -> None:
    with pytest.raises(
        ValueError, match="unknown layout 'nope'. Registered layouts: .*test-timeline"
    ):
        aggregation.scene(layout="nope")
    with pytest.raises(ValueError, match="unknown detail 'tiny'"):
        aggregation.scene(layout="test-timeline", detail="tiny")
    with pytest.raises(ValueError, match="unknown mode"):
        aggregation.scene(layout="test-timeline", mode="live")


def test_layout_kind_must_match(variants: dt.VariantSet) -> None:
    with pytest.raises(ValueError, match="does not draw a variant set"):
        variants.scene(layout="test-timeline")
    flow = variants.flow("standard")
    check_scene(flow.scene(layout="test-timeline"))


def test_register_rejects_bad_layouts() -> None:
    with pytest.raises(TypeError, match="must be a subclass"):
        register("bad")(object)  # type: ignore[type-var]
    with pytest.raises(ValueError, match="needs a docstring"):

        @register("no-doc")
        class NoDoc(Layout):
            def build(self, model, *, detail, theme):
                return Scene()

    with pytest.raises(ValueError, match="supports must be a subset"):

        @register("bad-kind")
        class BadKind(Layout):
            """Draws something else."""

            supports = {"spreadsheet"}

            def build(self, model, *, detail, theme):
                return Scene()

    with pytest.raises(ValueError, match="already registered"):

        @register("test-timeline")
        class Other(Layout):
            """Another layout with a taken name."""

            def build(self, model, *, detail, theme):
                return Scene()


def test_entry_points_are_loaded(monkeypatch) -> None:
    import okasa.layouts as layouts

    loaded: list[str] = []

    class FakeEntry:
        name = "radial"

        def load(self) -> None:
            loaded.append(self.name)

    monkeypatch.setattr(layouts, "_entry_points_loaded", False)
    monkeypatch.setattr(
        layouts, "entry_points", lambda group: [FakeEntry()] if group == "okasa.layouts" else []
    )
    available_layouts()
    assert loaded == ["radial"]


def test_a_broken_plugin_does_not_break_the_registry(monkeypatch) -> None:
    import okasa.layouts as layouts

    class Broken:
        name = "broken"

        def load(self) -> None:
            raise RuntimeError("boom")

    monkeypatch.setattr(layouts, "_entry_points_loaded", False)
    monkeypatch.setattr(layouts, "entry_points", lambda group: [Broken()])
    with pytest.warns(RuntimeWarning, match="layout plugin 'broken' could not be loaded: boom"):
        assert "test-timeline" in available_layouts()


def test_glyph_names_cannot_be_taken_silently() -> None:
    from okasa.glyphs import available_glyphs, register_glyph

    available_glyphs()  # load the built-in glyphs first

    def other(g, w, h, ctx):
        """Another tensor."""

    with pytest.raises(ValueError, match="glyph name 'tensor' is already registered"):
        register_glyph("tensor")(other)


def test_no_layout_imports_another_layout() -> None:
    """Shared drawing lives in okasa.scene and okasa.glyphs. Layouts stay independent."""
    import re
    from pathlib import Path

    import okasa.layouts as package

    folder = Path(package.__file__).parent
    offenders = []
    for path in sorted(folder.glob("*.py")):
        if path.name == "__init__.py":
            continue
        source = path.read_text(encoding="utf-8")
        if re.search(r"^\s*(from|import)\s+okasa\.layouts\.", source, re.M):
            offenders.append(path.name)
    assert not offenders, f"layouts that import another layout: {offenders}"
