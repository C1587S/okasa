"""The minard layout: band width is the square root of the cells."""

from __future__ import annotations

import math
import re
from pathlib import Path
from typing import Any

import pytest

import okasa as dt
from okasa.layouts import available_layouts, get_layout, layouts_for
from okasa.layouts.minard import K, _hits, band_width
from okasa.provenance import PlanDocument, plan
from okasa.scene import Scene, dimflow
from okasa.scene.primitives import Group, Line, Polygon, Text
from okasa.testing import check_scene, check_svg
from tests.unit.adapter_paths import CIL, DSCIM, RUN_TIME
from tests.unit.adapter_paths import INSPECT as ADAPTER_INSPECT
from tests.unit.v02_copies import example_spec

ROOT = Path(__file__).resolve().parents[3]
EX = ROOT / "examples"
SPECS = {"cil": example_spec("aggregation"), "dscim": example_spec("damages")}
CONFIGS = {"cil": (CIL, "cil_regionalization"), "dscim": (DSCIM, "dscim")}
INSPECT = ADAPTER_INSPECT
KINDS = ["cil", "dscim"]


def inspect_plan(name: str) -> PlanDocument:
    return PlanDocument.model_validate_json(INSPECT[name].read_text(encoding="utf-8"))


def concept_plan(name: str) -> PlanDocument:
    config, adapter = CONFIGS[name]
    return plan(config, adapter=adapter, run_time=RUN_TIME)


def flow_with(name: str, document: PlanDocument | None) -> dt.Flow:
    flow = dt.Flow.from_spec(dt.load(SPECS[name]).spec)
    return flow.bind_plan(document) if document is not None else flow


def scene_of(name: str, document: PlanDocument | None, **options: Any) -> Scene:
    return flow_with(name, document).scene(layout="minard", **options)


def facts(scene: Scene) -> dict[str, Any]:
    return scene.meta["minard"]  # type: ignore[no-any-return]


def texts(scene: Scene) -> list[str]:
    return [t.plain for t, _ in scene.texts()]


# ------------------------------------------------------------------ registry


def test_registered_with_the_contract() -> None:
    cls = get_layout("minard")
    assert cls.supports == frozenset({"flow"})
    assert cls.tracks is False and not cls.faces and not cls.needs
    assert cls.draws_nodes is False
    assert {"output": None, "chart": True}.items() <= cls.option_defaults().items()
    assert "minard" in available_layouts() and "minard" in layouts_for("flow")


def test_unknown_output_is_refused() -> None:
    with pytest.raises(ValueError, match="output"):
        scene_of("cil", None, output="nope")


# ------------------------------------------------------------------ scale


def test_scale_is_144_px_at_ten_million_cells() -> None:
    assert math.isclose(K, 144 / math.sqrt(10_000_000))
    assert math.isclose(band_width(10_000_000), 144.0)
    assert band_width(1085) == 1.5 or math.isclose(band_width(1085), 1.5, abs_tol=0.01)
    assert band_width(2) == 1.5


def test_cil_widths_of_the_spec_table() -> None:
    wide = {s["array"]: s["width"] for s in facts(scene_of("cil", inspect_plan("cil")))["stations"]}
    assert wide["tree"] == pytest.approx(179.9, abs=0.05)
    assert wide["diff"] == pytest.approx(179.9, abs=0.05)
    assert wide["leaves"] == pytest.approx(17.2, abs=0.05)
    assert wide["means"] == pytest.approx(3.3, abs=0.05)
    assert wide["out"] == pytest.approx(4.1, abs=0.05)
    bands = {b["array"]: b["width"] for b in facts(scene_of("cil", inspect_plan("cil")))["bands"]}
    assert bands["hist"] == pytest.approx(179.9, abs=0.05)
    assert bands["wts"] == pytest.approx(7.1, abs=0.05)
    assert bands["smme"] == 1.5


def test_dscim_widths_follow_the_plan_counts() -> None:
    document = inspect_plan("dscim")
    data = facts(scene_of("dscim", document))
    made = {o.name: o for s in document.steps for o in s.outputs}
    for s in data["stations"]:
        assert s["cells"] == dimflow.cells(made[s["array"]])
        assert s["width"] == pytest.approx(max(1.5, K * math.sqrt(s["cells"])), abs=0.01)
    wide = {s["array"]: round(s["width"], 1) for s in data["stations"]}
    assert wide["sector_damages"] == 163.9
    assert wide["reduced"] == 115.9
    assert wide["dfpts"] == 2.5  # 82 years, as the code cuts them
    assert wide["scc"] == 1.5
    for b in data["bands"]:
        assert b["width"] == pytest.approx(max(1.5, K * math.sqrt(b["cells"])), abs=0.01)


@pytest.mark.parametrize("name", KINDS)
def test_one_k_in_every_figure_and_exact_counts_printed(name: str) -> None:
    document = inspect_plan(name)
    scene = scene_of(name, document)
    assert facts(scene)["k"] == K
    found = set(texts(scene))
    for s in facts(scene)["stations"]:
        assert any(t.startswith(f"{s['cells']:,}") for t in found), s


def test_the_scale_key_and_the_subtitle() -> None:
    found = texts(scene_of("cil", inspect_plan("cil")))
    assert any(t.startswith("Band width is 144 px at 10,000,000 cells") for t in found)
    assert "10,000,000 (144 px)" in found
    assert "1,000,000 (45.5 px)" in found
    assert "100,000 (14.4 px)" in found
    assert "The band widens where a join adds dimensions." in " ".join(found)


# ------------------------------------------------------------------ modes


@pytest.mark.parametrize("name", KINDS)
def test_concept_has_equal_bands_no_chart_no_key(name: str) -> None:
    scene = scene_of(name, concept_plan(name))
    data = facts(scene)
    assert {s["width"] for s in data["stations"]} == {16.0}
    assert {b["width"] for b in data["bands"] if b["kind"] != "external"} <= {16.0}
    found = texts(scene)
    assert "Counts are unknown in concept mode. Every band has the same width." in found
    assert not any("log scale" in t for t in found)
    assert not any("px)" in t for t in found)
    assert all(s["cells"] is None for s in data["stations"])


@pytest.mark.parametrize("name", KINDS)
def test_same_stations_and_bands_in_both_modes(name: str) -> None:
    a = facts(scene_of(name, inspect_plan(name)))
    b = facts(scene_of(name, concept_plan(name)))
    # a resized dimension, "? year", is stated in inspect mode only (dimflow, 3.6)
    key = lambda d: [  # noqa: E731
        (
            s["number"],
            s["array"],
            re.sub(r"\? \w+,? ?", "", " ".join(s["changes"])).split(),
        )
        for s in d["stations"]
    ]
    assert key(a) == key(b)
    assert [(x["kind"], x["array"]) for x in a["bands"]] == [
        (x["kind"], x["array"]) for x in b["bands"]
    ]


def test_minimal_drops_the_chart_and_keeps_counts_and_key() -> None:
    full = texts(scene_of("cil", inspect_plan("cil")))
    flow = flow_with("cil", inspect_plan("cil"))
    minimal = [t.plain for t, _ in flow.scene(layout="minard", detail="minimal").texts()]
    assert "Cells at each station, log scale" in full
    assert "Cells at each station, log scale" not in minimal
    assert "142,080" in minimal and "10,000,000 (144 px)" in minimal


def test_chart_option_can_turn_the_chart_off() -> None:
    assert "Cells at each station, log scale" not in texts(
        scene_of("cil", inspect_plan("cil"), chart=False)
    )


# ------------------------------------------------------------------ the map


def test_spine_is_the_plans() -> None:
    data = facts(scene_of("cil", inspect_plan("cil")))
    assert [s["number"] for s in data["stations"]] == [
        "1.1", "2.1", "2.2", "2.3", "3.1", "3.3", "3.5",
    ]  # fmt: skip
    data = facts(scene_of("dscim", inspect_plan("dscim")))
    assert [s["number"] for s in data["stations"]] == [
        "1.1", "2.1", "3.3", "4.1", "5.3", "5.4", "5.5", "6.5",
    ]  # fmt: skip


def test_changes_are_the_plans() -> None:
    data = facts(scene_of("cil", inspect_plan("cil")))
    words = {s["number"]: s["changes"] for s in data["stations"]}
    assert words["2.2"] == ["hierid → target"]
    assert words["2.1"] == ["no change"]
    assert words["3.1"] == ["− batch, − gcm, + statistic"]


def test_dscim_branch_out_and_read_again() -> None:
    data = facts(scene_of("dscim", inspect_plan("dscim")))
    kinds = {b["array"]: b["kind"] for b in data["bands"]}
    assert kinds["c_pulse"] == "branch" and kinds["dffit"] == "branch"
    again = {(a["array"], a["to"]) for a in data["again"]}
    assert ("dfc", "5.5") in again and ("gc", "5.4") in again


@pytest.mark.parametrize("name", KINDS)
@pytest.mark.parametrize("mode", ["inspect", "concept", "spec"])
def test_every_output_is_drawn_or_named_in_the_footer(name: str, mode: str) -> None:
    document = {"inspect": inspect_plan, "concept": concept_plan, "spec": lambda _: None}[mode](
        name
    )
    scene = scene_of(name, document)
    data = facts(scene)
    drawn = set(data["drawn"])
    footer = " ".join(texts(scene))
    shown = document if document is not None else plan_of(name)
    for step in shown.steps:
        for out in step.outputs:
            assert out.name in drawn or f"{step.number} {out.name}" in footer, out.name


def plan_of(name: str) -> PlanDocument:
    from okasa.provenance import plan_for

    return plan_for(flow_with(name, None).model())


def test_dscim_footer_lists_what_is_not_drawn() -> None:
    found = texts(scene_of("dscim", inspect_plan("dscim")))
    assert any(t.startswith("Not drawn: 3.1 gc_agg 492, 5.1 fair ?") for t in found)
    assert any(t.startswith("Sinks off the spine: 6.3 udf") for t in found)


@pytest.mark.parametrize("name", KINDS)
def test_credit_and_style_sentence(name: str) -> None:
    found = texts(scene_of(name, inspect_plan(name)))
    assert "After Ch. J. Minard, 1869." in found
    assert "Positions carry no size. Band width follows the scale above." in " ".join(found)
    assert "Shapes carry no sizes." not in " ".join(found)


def test_the_paper_is_the_theme_paper() -> None:
    scene = scene_of("cil", inspect_plan("cil"))
    assert scene.background == scene.theme.minard.paper


# ------------------------------------------------------------------ top to bottom


def test_narrow_width_runs_the_band_top_to_bottom_with_the_same_stations() -> None:
    wide = facts(scene_of("cil", inspect_plan("cil")))
    narrow = scene_of("cil", inspect_plan("cil"), width=700)
    assert facts(narrow)["direction"] == "TB" and wide["direction"] == "LR"
    assert facts(narrow)["stations"] == wide["stations"]
    assert "Cells at each station, log scale" not in texts(narrow)
    check_scene(narrow)


def test_nine_stations_run_top_to_bottom() -> None:
    assert facts(scene_of("dscim", inspect_plan("dscim")))["direction"] == "LR"


# ------------------------------------------------------------------ rules of the figure


@pytest.mark.parametrize("name", KINDS)
@pytest.mark.parametrize("mode", ["inspect", "concept", "spec"])
@pytest.mark.parametrize("width", [None, 700])
def test_marks_follow_the_rules(name: str, mode: str, width: int | None) -> None:
    document = {"inspect": inspect_plan, "concept": concept_plan, "spec": lambda _: None}[mode](
        name
    )
    flow = flow_with(name, document)
    scene = flow.scene(layout="minard", width=width)
    check_scene(scene)
    svg = flow.to_svg(layout="minard", width=width)
    check_svg(svg)
    assert "opacity" not in svg
    assert set(re.findall(r'stroke-dasharray="([^"]*)"', svg)) <= {"2 2"}
    sizes = [float(x) for x in re.findall(r'font-size="([\d.]+)"', svg)]
    assert sizes and min(sizes) >= 11.0


@pytest.mark.parametrize("name", KINDS)
def test_concept_dashes_the_long_sides(name: str) -> None:
    svg = flow_with(name, concept_plan(name)).to_svg(layout="minard")
    assert 'stroke-dasharray="2 2"' in svg


@pytest.mark.parametrize("name", KINDS)
def test_spec_only_plans_draw(name: str) -> None:
    scene = scene_of(name, None)
    assert facts(scene)["stations"]
    check_scene(scene)


def test_nothing_is_estimated() -> None:
    concept = texts(scene_of("cil", concept_plan("cil")))
    assert "?" in concept
    assert not any(re.fullmatch(r"[\d,]{4,}", t) for t in concept)


def test_output_option_follows_the_array() -> None:
    scene = scene_of("dscim", inspect_plan("dscim"), output="mdo")
    assert facts(scene)["stations"][-1]["array"] == "mdo"


# ------------------------------------------------------------------ fix pass


def document_of(name: str, mode: str) -> PlanDocument | None:
    return {"inspect": inspect_plan, "concept": concept_plan, "spec": lambda _: None}[mode](name)


def label_boxes(scene: Scene) -> list[tuple[str, tuple[float, float, float, float]]]:
    """Every run of text of the figure with its box, notation included."""
    found = []
    for item, dx, dy in scene.walk():
        if isinstance(item, Text) and item.plain.strip():
            box = item.bbox().moved(dx, dy)
            found.append((item.plain, (box.x, box.y, box.x2, box.y2)))
        elif isinstance(item, Group) and item.role == "math":
            inner = item.bbox()
            if inner is not None:
                box = inner.moved(dx, dy)
                found.append((item.title or "math", (box.x, box.y, box.x2, box.y2)))
    return found


def band_polygons(scene: Scene) -> list[list[tuple[float, float]]]:
    fills = {scene.theme.minard.band, scene.theme.minard.side}
    return [
        list(item.points)
        for item, _, _ in scene.walk()
        if isinstance(item, Polygon) and item.closed and item.style.fill in fills
    ]


@pytest.mark.parametrize("name", KINDS)
@pytest.mark.parametrize("mode", ["inspect", "concept", "spec"])
@pytest.mark.parametrize("width", [None, 700])
def test_no_label_sits_on_a_band_or_on_another_label(
    name: str, mode: str, width: int | None
) -> None:
    scene = scene_of(name, document_of(name, mode), width=width)
    boxes = label_boxes(scene)
    for poly in band_polygons(scene):
        for text, box in boxes:
            assert not _hits(box, poly, pad=0.0), f"{text!r} sits on a band"
    for i, (a, box_a) in enumerate(boxes):
        for b, box_b in boxes[i + 1 :]:
            apart = (
                box_a[2] <= box_b[0] + 0.5
                or box_b[2] <= box_a[0] + 0.5
                or box_a[3] <= box_b[1] + 0.5
                or box_b[3] <= box_a[1] + 0.5
            )
            assert apart, f"{a!r} overlaps {b!r}"


@pytest.mark.parametrize("name", KINDS)
@pytest.mark.parametrize("mode", ["inspect", "concept", "spec"])
@pytest.mark.parametrize("wanted", [700])
def test_top_to_bottom_is_not_wider_than_the_wanted_width(
    name: str, mode: str, wanted: int
) -> None:
    scene = scene_of(name, document_of(name, mode), width=wanted)
    assert facts(scene)["direction"] == "TB"
    assert scene.width <= max(wanted, 480) + 1


@pytest.mark.parametrize("name", KINDS)
@pytest.mark.parametrize("width", [None, 700])
def test_no_also_line_and_the_reader_names_what_it_reads_again(
    name: str, width: int | None
) -> None:
    scene = scene_of(name, inspect_plan(name), width=width)
    found = texts(scene)
    assert not any(re.match(r"also \d", t) for t in found)
    if name == "dscim":
        text = " ".join(found)
        assert "also reads G · 3.2" in text
        assert "also reads fair_prep · 5.2" in text and "β · 4.1" in text


@pytest.mark.parametrize("name", KINDS)
@pytest.mark.parametrize("mode", ["concept", "spec"])
def test_the_concept_footer_says_why_every_band_is_alike(name: str, mode: str) -> None:
    found = texts(scene_of(name, document_of(name, mode)))
    assert "Positions carry no size. Counts are unknown, so every band has the same width." in found
    assert "Positions carry no size. Band width follows the scale above." not in found


def test_a_join_that_adds_dimensions_is_named() -> None:
    data = facts(scene_of("dscim", inspect_plan("dscim")))
    words = {s["number"]: s["changes"] for s in data["stations"]}
    assert "no change" not in words["5.3"]
    assert " ".join(words["5.3"]).startswith("joins gas, simulation, emission_scenario")


def test_the_notes_keep_their_serif_italic() -> None:
    svg = flow_with("cil", inspect_plan("cil")).to_svg(layout="minard")
    for words in ("hierid", "year", "target", "window"):
        found = re.findall(rf"<text[^>]*>([^<]*{words}[^<]*)</text>", svg)
        assert found and all("→" not in t for t in found), words


def test_start_count_clears_the_next_station() -> None:
    scene = scene_of("dscim", inspect_plan("dscim"))
    boxes = dict(label_boxes(scene))
    first = boxes["12,960,000 · 2 variables"]
    second = boxes["6,480,000 · 2 variables"]
    assert first[2] < second[0]


def test_the_scale_key_is_horizontal_bands_ending_in_the_taper() -> None:
    scene = scene_of("cil", inspect_plan("cil"))
    keys = [g for g, _, _ in scene.walk() if isinstance(g, Group) and g.role == "scale-key"]
    polys = [c for c in keys[0].children if isinstance(c, Polygon)]
    assert len(polys) == 3
    for poly in polys:
        xs = [p[0] for p in poly.points]
        assert max(xs) - min(xs) == pytest.approx(96.0)
        assert sorted({round(x - min(xs)) for x in xs})[-2] == 72


def _band_label_boxes(scene: Scene) -> list[tuple[str, tuple[float, float, float, float]]]:
    found = []
    for item, dx, dy in scene.walk():
        if isinstance(item, Group) and item.role == "band-labels":
            for child in item.children:
                box = child.bbox()
                if box is not None:
                    box = box.moved(dx + item.dx, dy + item.dy)
                    found.append((getattr(child, "plain", "label"), (box.x, box.y, box.x2, box.y2)))
    return found


def _leaders(scene: Scene) -> list[tuple[float, float, float, float]]:
    found = []
    for item, dx, dy in scene.walk():
        if isinstance(item, Group) and item.role == "stations":
            for child in item.children:
                if isinstance(child, Line):
                    found.append((child.x1 + dx, child.y1 + dy, child.x2 + dx, child.y2 + dy))
    return found


@pytest.mark.parametrize("name", KINDS)
@pytest.mark.parametrize("mode", ["inspect", "concept", "spec"])
@pytest.mark.parametrize("width", [None, 700])
def test_no_band_label_sits_on_a_station_leader(name: str, mode: str, width: int | None) -> None:
    scene = scene_of(name, document_of(name, mode), width=width)
    leaders = _leaders(scene)
    assert leaders
    for text, (x0, y0, x1, y1) in _band_label_boxes(scene):
        for ax, ay, bx, by in leaders:
            crosses = (
                min(ax, bx) <= x1 and max(ax, bx) >= x0 and min(ay, by) <= y1 and max(ay, by) >= y0
            )
            assert not crosses, f"{text!r} sits on a station leader"


def test_the_branch_beside_the_spine_is_a_band_and_the_next_inputs_keep_off_it() -> None:
    scene = scene_of("dscim", inspect_plan("dscim"))
    sides = {b["array"]: b["sign"] for b in facts(scene)["bands"]}
    assert sides["c_pulse"] == 1 and sides["conversion"] == -1, "kappa crosses no band"
    assert sides["dffit"] == -1, "the branch out leaves on the lane opposite fair_prep"
    pulse = next(
        item
        for item, _, _ in scene.walk()
        if isinstance(item, Polygon) and item.closed and len(item.points) == 6
    )
    assert any(
        a[0] != b[0] and a[1] != b[1] for a, b in zip(pulse.points, pulse.points[1:], strict=False)
    )


def test_a_config_plan_names_every_symbol_it_prints_and_numbers_its_first_station() -> None:
    plan = ADAPTER_INSPECT["cil"]
    doc = PlanDocument.model_validate_json(plan.read_text(encoding="utf-8"))
    flow = dt.Flow.from_spec(dt.load(SPECS["cil"]).spec).bind_plan(doc)
    found = texts(flow.scene(layout="minard"))
    key = next(t for t in found if t.startswith("V Monte Carlo tree leaves"))
    for symbol in ("W weights", "zq quantiles per target", "φ share of the weight basis"):
        assert symbol in " ".join(found) or symbol in key
    assert any("1.1" in t for t in found) and not any(t.endswith("· tree") for t in found)
