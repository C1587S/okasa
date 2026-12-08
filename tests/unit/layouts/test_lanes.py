"""The lanes layout: lanes end with a cap, start with a dot, and wrap when narrow."""

from __future__ import annotations

from pathlib import Path

import okasa as dt
from okasa.scene import Line, Text
from okasa.scene.parts import index_letters
from okasa.semantics import BoundData
from okasa.testing import check_scene, check_svg
from tests.unit.v02_copies import example_spec

ROOT = Path(__file__).resolve().parents[3]


def texts(scene) -> list[str]:
    return [t.plain for t, _ in scene.texts()]


def test_every_dimension_has_a_labelled_lane(aggregation: dt.Flow) -> None:
    scene = aggregation.scene(layout="lanes")
    check_scene(scene)
    dims = aggregation.model().dims
    letters = index_letters(dims)
    # the lane label is the index letter of the text view, then the name: ``c city``
    assert all(f"{letters[d.name]} {d.name}" in texts(scene) for d in dims)
    assert scene.meta["layout"] == "lanes"


def test_lane_ends_with_a_cap_at_contraction_and_reduction(aggregation: dt.Flow) -> None:
    scene = aggregation.scene(layout="lanes", legend=False)
    caps = [
        item
        for item, _, _ in scene.walk()
        if isinstance(item, Line) and item.x1 == item.x2 and item.style.stroke_width == 2
    ]
    # hierid is contracted, year, batch and gcm are reduced
    assert len(caps) == 4


def test_full_shows_sizes_and_minimal_does_not(aggregation: dt.Flow) -> None:
    full = texts(aggregation.scene(layout="lanes", detail="full"))
    minimal = texts(aggregation.scene(layout="lanes", detail="minimal"))
    assert "24,378" in full and "?" in full and "3" in full
    assert "24,378" not in minimal and "?" not in minimal
    assert "Notation" not in minimal


def test_change_line_and_notes() -> None:
    flow = dt.load(example_spec("aggregation"))
    svg = flow.to_svg(layout="lanes")
    check_svg(svg)
    assert "hierid" in svg and " → " in svg and "one of 3" in svg
    assert "one of · build or fetch" in svg  # alternatives panel
    assert "Input to" in svg  # the weights have their own strip
    minimal = flow.to_svg(layout="lanes", detail="minimal")
    assert "not additive" in minimal  # the quantile note stays
    assert "each draw is aggregated separately" not in minimal


def test_narrow_width_wraps_into_rows() -> None:
    flow = dt.load(example_spec("damages"))
    wide = flow.scene(layout="lanes")
    narrow = flow.scene(layout="lanes", width=700)
    check_scene(narrow, max_width=700)
    assert narrow.width <= 700 < wide.width
    assert narrow.height > wide.height
    assert "…" in texts(narrow)  # rows continue


def test_inspect_mode_shows_checks_and_files(aggregation: dt.Flow) -> None:
    aggregation.bind("leaves", BoundData("ZARR", "leaves_synthetic.zarr", sizes={"hierid": 200}))
    aggregation.check("output already exists", "warn", node="out")
    scene = aggregation.scene(layout="lanes")
    labels = " | ".join(texts(scene))
    assert "INSPECT · 1 file bound" in labels and "Checks" in labels
    assert "output already exists" in labels and "200" in labels
    concept = " | ".join(texts(aggregation.scene(layout="lanes", mode="concept")))
    assert "Checks" not in concept and "CONCEPT" in concept


def test_inspect_mode_lists_the_kind_against_normalization_check() -> None:
    """Lanes draws checks in inspect mode. The synthetic fixture gives one ok and one warn."""
    flow = dt.load(ROOT / "tests" / "fixtures" / "specs" / "kind_normalization.synthetic.yaml")
    labels = texts(flow.scene(layout="lanes", mode="inspect"))
    assert "W here is per_source: mean · intensive raises · mean" in labels
    assert "W here is per_source, as sum · extensive needs · total" in labels
    cil = dt.load(example_spec("aggregation"))
    assert not [t for t in texts(cil.scene(layout="lanes", mode="inspect")) if "here is" in t]


def test_options(aggregation: dt.Flow) -> None:
    no_legend = aggregation.scene(layout="lanes", legend=False)
    assert "Roles" not in texts(no_legend)
    wide = aggregation.scene(layout="lanes", step=160)
    assert wide.width > aggregation.scene(layout="lanes").width


def test_text_is_never_rotated_or_tiny(aggregation: dt.Flow) -> None:
    scene = aggregation.scene(layout="lanes")
    items = [i for i, _, _ in scene.walk() if isinstance(i, Text)]
    assert all(t.size >= 11 for t in items) and all(t.rotate is None for t in items)


def test_a_document_side_panel_is_named_by_its_reader_and_never_cuts_a_stage_title() -> None:
    from tests.unit.layouts.test_document_figures import flat, scene_of

    warming = flat(scene_of("warming.manifest.json", "lanes"))
    assert "Input to 6.3 · assign warming levels" in warming
    assert "Side branch" not in warming
    default = flat(scene_of("default.manifest.json", "lanes"))
    assert "…" not in default


def test_the_legend_names_what_the_flow_does_and_the_footer_promises_no_question_mark() -> None:
    """Chapter 1: one contraction, every size known, symbols T and M."""
    flow = dt.load(ROOT / "docs" / "tutorial" / "monthly.yaml")
    assert isinstance(flow, dt.Flow)
    words = texts(flow.scene(layout="lanes"))
    assert "lane ends: contracted" in words
    assert "lane starts: target of a contraction" in words
    assert not any("reduced" in w for w in words)
    assert not any("? marks" in w for w in words)  # no size is unknown, so no ? is drawn
    assert "T daily temperature" in words or "T daily" in words  # the data symbol leads
    assert not any(w in ("T", "o") for w in words)  # the role legend draws no initial


def test_a_stated_change_after_an_unknown_input_is_printed_not_called_undescribed() -> None:
    """Chapter 7: the monthly mean states day to month. Its input is not known. Synthetic."""
    flow = dt.load(ROOT / "docs" / "tutorial" / "unknown.yaml")
    found = texts(flow.scene(layout="lanes"))
    joined = " ".join(found)
    assert "day → month" in found
    assert joined.count("change of") == 1  # the cleaning step only
    assert "dashed outline: dimensions not known" in found
    assert "dimensions not known between columns" in found
    assert found.count("3") == 2  # the size of city is stated again after the gap
