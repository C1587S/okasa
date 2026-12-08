"""The sankey layout: log widths from bytes, scale sentences, columns and rows."""

from __future__ import annotations

import itertools
import math
import re
from pathlib import Path

import pytest

import okasa as dt
from okasa.layouts import available_layouts, layouts_for
from okasa.layouts.sankey import band_width, ratio_text, size_text
from okasa.provenance import PlanDocument, plan
from okasa.scene import Group, Rect, Scene, Text
from okasa.scene import Path as PathItem
from okasa.testing import check_scene, check_svg
from tests.unit.adapter_paths import CIL, RUN_TIME
from tests.unit.v02_copies import example_spec

ROOT = Path(__file__).resolve().parents[3]
SPEC = example_spec("aggregation")
DSCIM = example_spec("damages")


def texts(scene: Scene) -> list[str]:
    return [t.plain for t, _ in scene.texts()]


def bytes_plan(factor: int = 1, unread: str | None = None) -> PlanDocument:
    """The cil_regionalization plan as an inspect plan with synthetic bytes."""
    document = plan(CIL, adapter="cil_regionalization", run_time=RUN_TIME)
    sizes = {
        "tree": 62_407_680,
        "hist": 62_407_680,
        "wts": 195_024,
        "smme": 16,
        "diff": 62_407_680,
        "leaves": 1_136_640,
        "means": 42_624,
        "out": 63_936,
    }
    steps = []
    for step in document.steps:
        outs = []
        for out in step.outputs:
            value = None if out.name == unread else sizes.get(out.name, 100) * factor
            outs.append(out.model_copy(update={"bytes": value}))
        steps.append(step.model_copy(update={"outputs": outs}))
    return document.model_copy(update={"steps": steps, "mode": "inspect"})


def flow_with(document: PlanDocument) -> dt.Flow:
    return dt.Flow.from_spec(dt.load(SPEC).spec).bind_plan(document)


def band_paths(scene: Scene) -> list[PathItem]:
    found: list[PathItem] = []
    for item, _, _ in scene.walk():
        if isinstance(item, PathItem):
            found.append(item)
    return found


def bars(scene: Scene) -> list[tuple[float, float, float, float]]:
    """x, y, w, h of the step bars (not the end bar of the last band)."""
    out: list[tuple[float, float, float, float]] = []

    def visit(items: list, dx: float, dy: float, inside: bool) -> None:
        for item in items:
            if isinstance(item, Group):
                visit(item.children, dx + item.dx, dy + item.dy, inside or item.role == "steps")
            elif inside and isinstance(item, Rect) and (item.w <= 4 or item.h <= 4):
                out.append((item.x + dx, item.y + dy, item.w, item.h))

    visit(scene.children, 0.0, 0.0, False)
    return out


# ------------------------------------------------------------------ numbers


def test_width_is_six_pixels_per_decade_with_a_floor_of_two() -> None:
    assert band_width(10**6) == pytest.approx(36.0)
    assert band_width(62_407_680) == pytest.approx(6 * math.log10(62_407_680))
    assert band_width(10**12) == pytest.approx(72.0)
    assert band_width(1) == 2.0 and band_width(0) == 2.0


@pytest.mark.parametrize(
    ("n", "text"),
    [
        (None, "?"),
        (16, "16 B"),
        (999, "999 B"),
        (1000, "1 kB"),
        (62_407_680, "62.4 MB"),
        (1_100_000, "1.1 MB"),
        (213_000, "213 kB"),
        (999_900, "1 MB"),
        (10**12, "1 TB"),
    ],
)
def test_sizes_have_three_significant_figures_and_no_trailing_zero(
    n: int | None, text: str
) -> None:
    assert size_text(n) == text


def test_ratio_has_two_significant_figures() -> None:
    assert ratio_text(62_407_680, 63_936) == "÷ 980"
    assert ratio_text(100, 1000) == "× 10"
    assert ratio_text(None, 5) == ""


# ------------------------------------------------------------------ inspect mode


def test_inspect_prints_scale_sizes_total_and_decades() -> None:
    scene = flow_with(bytes_plan()).scene(layout="sankey")
    found = texts(scene)
    assert any(
        t.startswith("Band width is 6 px per factor of 10 in bytes, log scale.") for t in found
    )
    assert {"62.4 MB", "1.14 MB"} <= {t.split(" · ")[-1] for t in found if " · " in t}
    assert "in: 4 loads 125 MB → out: z 63.9 kB" in found and "÷ 2,000" in found
    assert {"1 kB", "1 MB", "1 GB"} <= set(found)
    assert not any("unknown in concept" in t for t in found)


@pytest.mark.parametrize("width", [None, 1600])
def test_a_band_is_as_wide_as_the_scale_says(width: int | None) -> None:
    """The cil plan has eight columns: the natural figure runs top to bottom, where the width
    of a band is its horizontal extent. At 1600 it runs left to right and the width is its
    height."""
    scene = flow_with(bytes_plan()).scene(layout="sankey", width=width)
    boxes = [p.bbox() for p in band_paths(scene) if p.style.fill]
    across = [b.w if width is None else b.h for b in boxes]
    expected = band_width(1_136_640)  # leaves: the straight band of 2.2 to 2.3
    assert any(abs(a - expected) < 0.5 for a in across), (across, expected)


def test_an_unread_size_is_a_thin_dashed_line_with_a_question_mark() -> None:
    scene = flow_with(bytes_plan(unread="means")).scene(layout="sankey")
    found = texts(scene)
    assert "A dashed line is an array whose size was not read." in " ".join(found)
    assert "2.3 · bytes ?" in found
    thin = [p for p in band_paths(scene) if p.style.dash == "2 2" and p.style.stroke_width == 1.0]
    assert len(thin) == 1


def test_sizes_are_printed_on_every_band_at_both_detail_levels() -> None:
    for detail in ("full", "minimal"):
        found = texts(flow_with(bytes_plan()).scene(layout="sankey", detail=detail))
        assert (
            sum(1 for t in found if t.endswith(" MB") or t.endswith(" kB") or t.endswith(" B")) >= 8
        )
        assert any(t.startswith("Band width is 6 px") for t in found)


# ------------------------------------------------------------------ concept mode


def test_concept_mode_has_one_width_dashed_sides_and_question_marks() -> None:
    flow = dt.load(SPEC)
    scene = flow.scene(layout="sankey")
    found = texts(scene)
    # a spec drawn from a file declares dimension sizes but no dtype: no band has bytes
    assert (
        "The spec declares sizes but no dtype, so no band has a size in bytes. "
        "Every band has the same width."
    ) in found
    sizes = [t for t in found if re.match(r"\d+\.\d+ · ", t)]
    assert sizes and all(t.endswith(" · bytes ?") for t in sizes)
    paths = band_paths(scene)
    filled = [p for p in paths if p.style.fill]
    sides = [p for p in paths if p.style.dash == "2 2"]
    assert len(sides) == 2 * len(filled) > 0
    assert {round(p.bbox().h, 1) for p in filled if abs(p.bbox().h - 8) < 0.01} == {8.0}
    assert not any("÷" in t for t in found) and "1 kB" not in found


def test_a_flow_held_in_memory_keeps_the_concept_sentence() -> None:
    spec = dt.load(SPEC).spec  # type: ignore[union-attr]
    scene = dt.Flow.from_spec(spec).scene(layout="sankey")
    assert "Sizes are unknown in concept mode. Every band has the same width." in texts(scene)


# ------------------------------------------------------------------ columns and rows


def test_columns_are_at_least_160_apart_at_full_width() -> None:
    """Nine columns of the round 7 plan fit 160 px apart at 1600. At the natural width they
    do not, and the figure runs top to bottom instead."""
    scene = flow_with(bytes_plan()).scene(layout="sankey", width=1600)
    xs = sorted({round(b[0]) for b in bars(scene)})
    assert len(xs) == 9
    assert all(b - a >= 160 for a, b in itertools.pairwise(xs))
    natural = bars(flow_with(bytes_plan()).scene(layout="sankey"))
    assert all(b[2] > b[3] for b in natural)  # top to bottom: the bars are horizontal strips


def test_it_runs_top_to_bottom_at_700_with_rows_56_apart() -> None:
    scene = flow_with(bytes_plan()).scene(layout="sankey", width=700)
    check_scene(scene, max_width=700)
    ys = sorted({round(b[1]) for b in bars(scene)})
    assert len(ys) == 9
    assert all(b - a == 56 for a, b in itertools.pairwise(ys))
    assert all(b[2] > b[3] for b in bars(scene))  # horizontal strips


def test_an_array_read_twice_has_one_band_and_a_branch_line() -> None:
    flow = dt.Flow("Read twice (synthetic)")
    a = flow.data("a", dims=["r"], symbol="a")
    f = flow.op("f", [a], concept="rename")
    b = flow.data("b", inputs=[f], symbol="b")
    g = flow.op("g", [b], concept="rename")
    c = flow.data("c", inputs=[g], symbol="c")
    h = flow.op("h", [b, c], concept="rename")
    flow.data("d", inputs=[h], symbol="d")
    scene = flow.scene(layout="sankey")
    found = texts(scene)
    assert [t for t in found if t.startswith("also ")] == ["also 2.3"]
    check_scene(scene)


def test_a_step_bar_never_stacks_bands() -> None:
    scene = flow_with(bytes_plan()).scene(layout="sankey")
    heights = sorted(b[3] for b in bars(scene))
    widest = band_width(62_407_680)
    assert max(heights) < 2 * widest  # two 47 px bands would stack to 94 px


# ------------------------------------------------------------------ figures


@pytest.mark.parametrize("detail", ["full", "minimal"])
@pytest.mark.parametrize("width", [None, 700])
@pytest.mark.parametrize("source", ["concept", "inspect", "dscim"])
def test_renders_and_is_deterministic(source: str, width: int | None, detail: str) -> None:
    flow = {
        "concept": lambda: dt.load(SPEC),
        "inspect": lambda: flow_with(bytes_plan()),
        "dscim": lambda: dt.load(DSCIM),
    }[source]()
    scene = flow.scene(layout="sankey", detail=detail, width=width)
    check_scene(scene, max_width=width)
    check_svg(flow.to_svg(layout="sankey", detail=detail, width=width))
    assert flow.to_svg(layout="sankey", detail=detail, width=width) == flow.to_svg(
        layout="sankey", detail=detail, width=width
    )
    assert min(t.size for t, _ in scene.texts()) >= 11


def test_notice_names_the_scale() -> None:
    found = texts(dt.load(SPEC).scene(layout="sankey"))
    assert any(t.startswith("Schematic. Positions carry no size. ") for t in found)
    assert not any("Band width follows the scale above" in t for t in found)  # no scale in concept
    inspect = texts(flow_with(bytes_plan()).scene(layout="sankey"))
    assert any("Band width follows the scale above." in t for t in inspect)


# ------------------------------------------------------------------ rule 5


def _geometry(scene: Scene) -> list[tuple[object, ...]]:
    """Every mark of a scene except text and notation, with its box."""
    out: list[tuple[object, ...]] = []

    def visit(items: list, dx: float, dy: float) -> None:  # type: ignore[type-arg]
        for item in items:
            if isinstance(item, Text):
                continue
            if isinstance(item, Group):
                if item.role == "math":
                    continue
                visit(item.children, dx + item.dx, dy + item.dy)
                continue
            box = item.bbox() if hasattr(item, "bbox") else None
            if box is not None:
                out.append(
                    (
                        type(item).__name__,
                        round(box.x + dx, 3),
                        round(box.y + dy, 3),
                        round(box.w, 3),
                        round(box.h, 3),
                    )
                )

    visit(scene.children, 0.0, 0.0)
    return out


def test_no_other_layout_scales_a_mark_by_bytes() -> None:
    small, large = flow_with(bytes_plan(1)), flow_with(bytes_plan(1000))
    names = [
        n
        for n in layouts_for("flow", small.model())
        if n != "sankey" and not available_layouts()[n].__module__.startswith("tests")
    ]
    assert len(names) >= 10
    for name in names:
        a = _geometry(small.scene(layout=name, detail="minimal"))
        b = _geometry(large.scene(layout=name, detail="minimal"))
        assert a == b, f"layout {name!r} draws a mark that depends on bytes"
    # and sankey does: the same two plans give different geometry
    assert _geometry(small.scene(layout="sankey")) != _geometry(large.scene(layout="sankey"))


# ------------------------------------------------------------------ critic fixes (M4)

PLANS = {
    "cil": ROOT
    / "tests"
    / "fixtures"
    / "adapters"
    / "cil_regionalization"
    / "plan.inspect.synthetic.json",
    "dscim": ROOT / "tests" / "fixtures" / "adapters" / "dscim" / "plan.inspect.synthetic.json",
}


def plan_scene(name: str, width: int | None = None) -> Scene:
    from okasa.spec.io import from_dict

    document = PlanDocument.from_json(PLANS[name].read_text(encoding="utf-8"))
    assert document.spec is not None
    flow = dt.Flow.from_spec(from_dict(document.spec, origin=PLANS[name].name)).bind_plan(document)  # type: ignore[arg-type]
    return flow.scene(layout="sankey", **({"width": width} if width else {}))


def test_totals_sum_every_load_and_name_the_written_output() -> None:
    found = texts(plan_scene("cil"))
    assert "in: 4 loads 125 MB → out: z 63.9 kB" in found
    # DSCIM writes no file: the output of the last step. One load has no size.
    dscim = texts(plan_scene("dscim"))
    assert any(t.startswith("in: 4 of 6 loads 60.5 MB → out: SCC 576 B") for t in dscim)


@pytest.mark.parametrize("name", ["cil", "dscim"])
@pytest.mark.parametrize("width", [None, 700])
def test_no_raw_markup_in_any_text(name: str, width: int | None) -> None:
    for text, _ in plan_scene(name, width).texts():
        assert "^" not in text.plain and "_{" not in text.plain, text.plain
    for text, _ in dt.load(SPEC).scene(layout="sankey").texts():
        assert "^" not in text.plain and "_{" not in text.plain, text.plain


@pytest.mark.parametrize("name", ["cil", "dscim"])
def test_labels_do_not_overlap_each_other_or_run_into_words(name: str) -> None:
    scene = plan_scene(name, 700)
    boxes = [(t.plain, b) for t, b in scene.texts() if t.size >= 11]
    for (ta, a), (tb, b) in itertools.combinations(boxes, 2):
        apart = a.x + a.w <= b.x + 0.5 or b.x + b.w <= a.x + 0.5
        apart = apart or a.y + a.h <= b.y + 0.5 or b.y + b.h <= a.y + 0.5
        assert apart, (ta, tb)
    found = texts(scene)
    assert not any("Socioecono" in t and "mics" not in t for t in found)
    assert not any(t.endswith("also") or re.search(r"also \d\.$", t) for t in found)


def test_names_have_no_code_ids() -> None:
    joined = " ".join(texts(plan_scene("dscim", 700)))
    for code in ("gc_agg", "dfpts", "uncollapsed_sccs", "result of", "SCC scc"):
        assert code not in joined


def test_footer_states_where_the_sizes_come_from() -> None:
    found = texts(plan_scene("cil"))
    assert any("Sizes read from 4 files, synthetic." in t for t in found)
    assert any(
        "okasa derived these steps from the config and read no record of a run." in t for t in found
    )


def test_the_last_band_ends_in_a_bar() -> None:
    scene = plan_scene("cil")
    count = 0
    for item, _, _ in scene.walk():
        if isinstance(item, Group) and item.node == "out":
            count = sum(1 for c in item.children if isinstance(c, Rect))
    assert count == 1
