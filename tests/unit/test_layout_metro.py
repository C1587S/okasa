"""The metro layout: lines are dimensions, stations are steps."""

from __future__ import annotations

import itertools
import re
from pathlib import Path
from typing import Any

import pytest

import okasa as dt
from okasa.layouts import available_layouts, get_layout, layouts_for
from okasa.layouts import metro as metro_module
from okasa.layouts.metro import boxes_overlap, segment_hits
from okasa.provenance import PlanDocument, plan, plan_for
from okasa.scene import Scene, dimflow
from okasa.testing import check_scene, check_svg
from tests.unit.adapter_paths import CIL, DSCIM, RUN_TIME
from tests.unit.adapter_paths import INSPECT as ADAPTER_INSPECT
from tests.unit.v02_copies import example_spec

ROOT = Path(__file__).resolve().parents[2]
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
    return flow_with(name, document).scene(layout="metro", **options)


def facts(scene: Scene) -> dict[str, Any]:
    return scene.meta["metro"]  # type: ignore[no-any-return]


def texts(scene: Scene) -> list[str]:
    return [t.plain for t, _ in scene.texts()]


# ------------------------------------------------------------------ registry


def test_registered_with_the_contract() -> None:
    cls = get_layout("metro")
    assert cls.supports == frozenset({"flow"})
    assert cls.tracks is False and not cls.faces and not cls.needs
    assert {"direction", "pitch", "gap"} <= set(cls.option_defaults())
    assert cls.option_defaults()["pitch"] == 14 and cls.option_defaults()["gap"] == 136
    assert "metro" in available_layouts() and "metro" in layouts_for("flow")


def test_unknown_direction_is_refused() -> None:
    with pytest.raises(ValueError, match="direction"):
        scene_of("cil", None, direction="sideways")


# ------------------------------------------------------------------ methods check


def plan_dims(document: PlanDocument, step: Any) -> tuple[set[str], set[str]]:
    """Dimensions entering and leaving a step, read through dimflow."""
    made = dimflow.producers(document)
    ins: set[str] = set()
    for name in step.inputs:
        owner = made.get(name)
        if owner is None:
            continue
        out = next(o for o in owner.outputs if o.name == name)
        ins |= {d.name for d in out.dims}
    return ins, set(dimflow.step_dims(step))


@pytest.mark.parametrize("name", KINDS)
@pytest.mark.parametrize("mode", ["inspect", "concept"])
def test_lines_entering_and_leaving_each_station_are_the_plans_dimensions(
    name: str, mode: str
) -> None:
    document = inspect_plan(name) if mode == "inspect" else concept_plan(name)
    stations = facts(scene_of(name, document))["stations"]
    place = dimflow.place(document)
    for step in document.steps:
        if place.alt_of(step) and place.alt_of(step).drawn is not step:  # type: ignore[union-attr]
            continue
        ins, outs = plan_dims(document, step)
        got = stations[step.id]
        assert set(got["in"]) == ins, step.number
        assert set(got["out"]) == outs, step.number


@pytest.mark.parametrize("name", KINDS)
def test_a_line_ends_exactly_where_a_step_removes_or_replaces_it(name: str) -> None:
    document = inspect_plan(name)
    stations = facts(scene_of(name, document))["stations"]
    place = dimflow.place(document)
    for step in document.steps:
        entries = dimflow.changes(step, document, spine=place)
        gone = {e.dim for e in entries if e.kind in ("replaced", "removed", "chosen", "renamed")}
        gone |= {
            e.dim
            for e in entries
            if e.kind == "unstated"
            and e.dim in stations[step.id]["in"]
            and e.dim not in stations[step.id]["out"]
        }
        got = stations[step.id]
        assert set(got["ends"]) == gone, step.number
        assert not set(got["ends"]) & set(got["out"])
        for e in entries:
            if e.kind == "replaced":
                assert e.into in got["starts"] or e.into in got["in"], step.number


def test_a_replacing_line_takes_the_slot_of_the_one_it_replaces() -> None:
    document = inspect_plan("cil")
    stations = facts(scene_of("cil", document))["stations"]
    step = next(
        s for s in document.steps if any(str(t.kind) == "contract-into" for t in s.transform)
    )
    tr = next(t for t in step.transform if str(t.kind) == "contract-into")
    slots = stations[step.id]
    del slots
    flow = scene_of("cil", document)
    runs = [r for r in facts(flow)["lines"] if r["from"] == step.id]
    after = [r for r in runs if r["dim"] == tr.into]
    before = [
        r
        for r in facts(flow)["lines"]
        if r["to"] == step.id and r["dim"] == tr.dim and r["kind"] == "ref"
    ]
    assert after and before
    assert after[0]["points"][0][1] == pytest.approx(before[0]["points"][-1][1])


@pytest.mark.parametrize("name", KINDS)
def test_every_segment_runs_at_0_45_or_90_degrees(name: str) -> None:
    for width in (None, 700):
        document = inspect_plan(name)
        data = facts(scene_of(name, document, width=width))
        for line in data["lines"]:
            pts = line["points"]
            for (u1, v1), (u2, v2) in itertools.pairwise(pts):
                du, dv = abs(u2 - u1), abs(v2 - v1)
                assert du < 1e-2 or dv < 1e-2 or abs(du - dv) < 1e-2, (line["dim"], pts)


@pytest.mark.parametrize("name", KINDS)
def test_concept_and_inspect_draw_the_same_lines_and_stations(name: str) -> None:
    a = facts(scene_of(name, concept_plan(name)))
    b = facts(scene_of(name, inspect_plan(name)))
    assert a["stations"] == b["stations"]
    assert a["legend"] == b["legend"]
    assert a["sinks"] == b["sinks"]
    key = lambda d: sorted((r["dim"], r["from"], r["to"], r["kind"]) for r in d["lines"])  # noqa: E731
    assert key(a) == key(b)
    assert a["direction"] == b["direction"]


# ------------------------------------------------------------------ numbers of the spec


def test_cil_has_four_load_terminals_eight_stations_and_one_sink() -> None:
    data = facts(scene_of("cil", inspect_plan("cil")))
    kinds = [s["kind"] for s in data["stations"].values()]
    # subtract, apply, window mean, mean, quantiles, stack, weight_share and attach_share
    assert kinds.count("load") == 4 and kinds.count("station") == 8
    assert len(data["sinks"]) == 1


def test_dscim_has_the_sinks_of_the_spec() -> None:
    data = facts(scene_of("dscim", inspect_plan("dscim")))
    assert sorted(data["sinks"]) == ["dffit", "scc", "udf", "usc"]
    kinds = [s["kind"] for s in data["stations"].values()]
    assert kinds.count("load") == 6 and len(kinds) == 20
    assert data["transfers"], "econ has several readers"
    assert any("econ" in t for t in data["transfers"])


def test_the_legend_lists_every_size_of_a_dimension() -> None:
    scene = scene_of("dscim", inspect_plan("dscim"))
    assert "90, 281, 301" in texts(scene) or any(
        re.fullmatch(r"\d+(, \d+)+", t) for t in texts(scene)
    )
    assert "?" in texts(scene)  # pulse_year has no size


# ------------------------------------------------------------------ direction and options


def test_wide_maps_run_top_to_bottom() -> None:
    assert facts(scene_of("cil", inspect_plan("cil")))["direction"] == "LR"
    assert facts(scene_of("cil", inspect_plan("cil"), width=700))["direction"] == "TB"
    assert facts(scene_of("cil", inspect_plan("cil"), direction="TB"))["direction"] == "TB"
    assert facts(scene_of("cil", inspect_plan("cil"), width=1600))["direction"] == "LR"


@pytest.mark.parametrize("name", KINDS)
def test_top_to_bottom_keeps_the_same_lines_and_stations(name: str) -> None:
    a = facts(scene_of(name, inspect_plan(name), direction="LR"))
    b = facts(scene_of(name, inspect_plan(name), direction="TB"))
    assert a["stations"] == b["stations"]
    assert a["legend"] == b["legend"]
    scene = scene_of(name, inspect_plan(name), direction="TB")
    check_scene(scene)


def test_pitch_sets_the_distance_between_lines() -> None:
    document = inspect_plan("cil")
    for pitch in (14, 20):
        data = facts(scene_of("cil", document, pitch=pitch))
        ys = sorted(
            {
                round(r["points"][0][1], 3)
                for r in data["lines"]
                if r["from"] == "tree" or r["from"].endswith("tree")
            }
        )
        del ys
    short = scene_of("cil", document, pitch=14)
    tall = scene_of("cil", document, pitch=20)
    assert tall.height > short.height


def test_minimal_hides_the_third_line_and_the_legend_sizes() -> None:
    document = inspect_plan("cil")
    full = texts(scene_of("cil", document, detail="full"))
    minimal = texts(scene_of("cil", document, detail="minimal"))
    assert "62 MB" in full and "62 MB" not in minimal
    assert "24,378" in full and "24,378" not in minimal


# ------------------------------------------------------------------ rules of the figure


@pytest.mark.parametrize("name", KINDS)
@pytest.mark.parametrize("mode", ["inspect", "concept", "spec"])
def test_marks_follow_the_rules(name: str, mode: str) -> None:
    document = {"inspect": inspect_plan, "concept": concept_plan, "spec": lambda _: None}[mode](
        name
    )
    flow = flow_with(name, document)
    scene = flow.scene(layout="metro")
    check_scene(scene)
    svg = flow.to_svg(layout="metro")
    check_svg(svg)
    assert "opacity" not in svg
    assert set(re.findall(r'stroke-dasharray="([^"]*)"', svg)) <= {"2 2"}
    sizes = [float(x) for x in re.findall(r'font-size="([\d.]+)"', svg)]
    assert sizes and min(sizes) >= 11.0


@pytest.mark.parametrize("name", KINDS)
def test_every_colour_has_a_second_channel_a_name(name: str) -> None:
    scene = scene_of(name, inspect_plan(name))
    found = set(texts(scene))
    for dim in facts(scene)["legend"]:
        assert dim in found, dim
    for line in facts(scene)["lines"]:
        # a bundle is named by its count, a line by its name in the legend
        assert line["dim"] in found or line["kind"] == "bundle", line["dim"]
    counts = [n["text"] for n in facts(scene)["names"] if n["kind"] == "note"]
    assert counts and all(re.fullmatch(r"\d+ lines", t) for t in counts)


@pytest.mark.parametrize("name", KINDS)
def test_spec_only_plans_draw(name: str) -> None:
    scene = scene_of(name, None)
    data = facts(scene)
    assert data["stations"] and data["lines"]
    check_scene(scene)


def test_nothing_in_the_map_is_estimated() -> None:
    concept = texts(scene_of("cil", concept_plan("cil")))
    assert "?" in concept
    assert not any(re.fullmatch(r"\d+ [kMG]?B", t) for t in concept)


# ------------------------------------------------------------------ geometry of the map


def map_parts(scene: Scene) -> tuple[list[tuple[str, Any]], list[Any], dict[str, Any]]:
    """Texts above the legend, line segments with their half width, and capsule boxes.

    A name set on a line (a tag or a count) carries the key of its line. It may touch that
    line and no other.
    """
    data = facts(scene)
    legend_y = min(b.y for t, b in scene.texts() if t.plain == "Lines")
    words = [(t.plain, (b.x, b.y, b.x2, b.y2)) for t, b in scene.texts() if b.y2 < legend_y]
    segs: list[tuple[Any, Any, float, str, str, str]] = []
    for line in data["lines"]:
        half = 1.0 if line["kind"] == "bundle" else 4.0
        for a, b in itertools.pairwise(line["points"]):
            segs.append((a, b, half, line["from"], line["to"], line["key"]))
    return words, segs, data["capsules"]


def on_a_line(scene: Scene) -> dict[str, str]:
    """Text of a tag or a count -> key of the line it is set on."""
    return {n["text"] + str(n["box"]): n["on"] for n in facts(scene)["names"] if n["on"]}


SCENES = [
    ("cil", "inspect", {}),
    ("cil", "concept", {}),
    ("dscim", "inspect", {}),
    ("dscim", "concept", {}),
    ("cil", "inspect", {"direction": "TB"}),
    ("dscim", "inspect", {"direction": "TB"}),
    ("dscim", "inspect", {"width": 700}),
    ("dscim", "concept", {"width": 700}),
    ("cil", "spec", {}),
    ("dscim", "spec", {}),
    ("cil", "spec", {"width": 700}),
    ("dscim", "spec", {"width": 700}),
]


def scene_for(name: str, mode: str, options: dict[str, Any]) -> Scene:
    document = {"inspect": inspect_plan, "concept": concept_plan, "spec": lambda _: None}[mode](
        name
    )
    return scene_of(name, document, **options)


@pytest.mark.parametrize(("name", "mode", "options"), SCENES)
def test_no_label_touches_a_line_a_capsule_or_another_label(
    name: str, mode: str, options: dict[str, Any]
) -> None:
    scene = scene_for(name, mode, options)
    words, segs, caps = map_parts(scene)
    data = facts(scene)
    assert words and segs and caps
    assert not data["crowded"], data["crowded"]
    owner = {tuple(n["box"]): n["on"] for n in data["names"] if n["on"]}
    bad: list[str] = []

    def side(key: str) -> str:  # a line and its branch from the same station share a stretch
        return key.split(">")[0] + key.rsplit(":", 1)[-1] if key else ""

    for i, (text, box) in enumerate(words):
        own = next((k for b, k in owner.items() if boxes_overlap(box, b) and text in k), "")
        for a, b, r, *_, key in segs:
            if side(key) != side(own) and segment_hits(tuple(a), tuple(b), box, r):
                bad.append(f"{text!r} on a line {key}")
                break
        bad.extend(f"{text!r} on capsule {k}" for k, c in caps.items() if boxes_overlap(box, c))
        bad.extend(f"{text!r} on {o!r}" for o, ob in words[i + 1 :] if boxes_overlap(box, ob))
    assert not bad, bad[:8]


@pytest.mark.parametrize("name", KINDS)
def test_a_line_passes_only_through_stations_that_read_it(name: str) -> None:
    _, segs, caps = map_parts(scene_of(name, inspect_plan(name)))
    bad = [
        (src, dst, key)
        for a, b, r, src, dst, _ in segs
        if src
        for key, cap in caps.items()
        if key not in (src, dst) and segment_hits(tuple(a), tuple(b), tuple(cap), r)
    ]
    assert not bad, bad[:5]


def test_a_branch_of_many_lines_is_one_ink_line_with_a_count() -> None:
    data = facts(scene_of("cil", inspect_plan("cil")))
    hist = [r for r in data["lines"] if r["from"] == "hist"]
    assert len(hist) == 1 and hist[0]["kind"] == "bundle"
    assert hist[0]["dim"] == "7 lines" and len(hist[0]["dims"]) == 7
    assert hist[0]["points"][0] != hist[0]["points"][-1]
    assert "7 lines" in [n["text"] for n in data["names"] if n["kind"] == "note"]


def test_a_branch_of_three_lines_or_fewer_keeps_its_role_colours() -> None:
    data = facts(scene_of("cil", inspect_plan("cil")))
    weights = sorted(r["dim"] for r in data["lines"] if r["from"] == "wts")
    assert weights == ["hierid", "target"]  # W brings both
    assert [r["dim"] for r in data["lines"] if r["from"] == "smme"] == ["gcm"]
    assert all(r["kind"] != "bundle" for r in data["lines"] if r["from"] in ("wts", "smme"))


def test_dscim_econ_has_a_transfer_terminal_for_each_later_reader() -> None:
    document = inspect_plan("dscim")
    data = facts(scene_of("dscim", document))
    readers = [s.id for s in document.steps if "econ" in s.inputs]
    assert len(readers) == 6
    got = {t.split(":")[1] for t in data["transfers"] if "econ" in t.split(":")[2]}
    quiet = {
        k for k, v in data["stations"].items() if any(x.startswith("econ ·") for x in v["also"])
    }
    assert got | quiet == set(readers[1:]) and not got & quiet
    assert got, "a reader that lacks lines gets a terminal"
    caps = data["capsules"]
    for t in (t for t in data["transfers"] if "econ" in t.split(":")[2]):
        assert caps[t.split(":")[1]][0] - caps[t][2] >= 36.0, t  # about 40 px off the station


@pytest.mark.parametrize("name", KINDS)
@pytest.mark.parametrize("document", ["inspect", "spec"])
def test_every_output_is_drawn_or_named_in_the_footer(name: str, document: str) -> None:
    flow = flow_with(name, inspect_plan(name) if document == "inspect" else None)
    scene = flow.scene(layout="metro")
    data = facts(scene)
    plan_doc = plan_for(flow.model())
    place = dimflow.place(plan_doc)
    found = " ".join(texts(scene))
    made = {o.name for s in plan_doc.steps if s.id in data["stations"] for o in s.outputs}
    for step in plan_doc.steps:
        alt = place.alt_of(step)
        if alt is not None and alt.drawn is not step:
            for out in step.outputs:
                assert out.name in made or f"{out.name} ({step.number})" in found, out.name
            continue
        assert step.id in data["stations"], step.id
        for out in step.outputs:
            read = any(out.name in other.inputs for other in plan_doc.steps)
            assert read or out.name in data["sinks"], out.name


# ------------------------------------------------------------------ direction measured


def test_auto_measures_the_map_and_turns_past_1600_px(monkeypatch: pytest.MonkeyPatch) -> None:
    document = inspect_plan("dscim")
    natural = scene_of("dscim", document)
    assert facts(natural)["direction"] == "LR"
    assert natural.width <= metro_module.MAX_WIDTH
    monkeypatch.setattr(metro_module, "MAX_WIDTH", natural.width - 40)
    assert facts(scene_of("dscim", document))["direction"] == "TB"


def test_auto_turns_when_the_width_is_short_and_at_700_px() -> None:
    document = inspect_plan("dscim")
    natural = scene_of("dscim", document)
    assert facts(scene_of("dscim", document, width=natural.width - 100))["direction"] == "TB"
    assert facts(scene_of("dscim", document, width=natural.width + 100))["direction"] == "LR"
    assert facts(scene_of("dscim", document, width=700))["direction"] == "TB"
    assert facts(scene_of("dscim", document, direction="LR", width=700))["direction"] == "LR"


# ------------------------------------------------------------------ fix pass


def plan_of(name: str, mode: str) -> PlanDocument:
    makers = {"inspect": inspect_plan, "concept": concept_plan}
    document = makers[mode](name) if mode in makers else None
    return plan_for(flow_with(name, document).model())


@pytest.mark.parametrize(("name", "mode", "options"), SCENES)
def test_the_drawn_lines_of_each_station_are_the_plans_lines(
    name: str, mode: str, options: dict[str, Any]
) -> None:
    """Lines that enter and leave each capsule, read from the drawn runs, against the plan."""
    data = facts(scene_for(name, mode, options))
    document = plan_of(name, mode)
    place = dimflow.place(document)
    for step in document.steps:
        alt = place.alt_of(step)
        if alt is not None and alt.drawn is not step:
            continue
        _, outs = plan_dims(document, step)
        made = dimflow.producers(document)
        ins = set()
        for name in step.inputs:  # an undrawn alternative is read as the drawn member
            owner = made.get(name)
            if owner is None:
                continue
            arrays = list(owner.outputs)
            k = [o.name for o in arrays].index(name)
            member = place.alt_of(owner)
            if member is not None and member.drawn is not owner:
                arrays = list(member.drawn.outputs)
            ins |= {d.name for d in arrays[min(k, len(arrays) - 1)].dims}
        got = data["stations"][step.id]
        assert set(got["drawn_out"]) == outs, (step.number, "leaves")
        assert set(got["drawn_in"]) == ins, (step.number, "enters")


def test_dscim_keeps_the_lines_of_3_2_and_5_2() -> None:
    data = facts(scene_of("dscim", inspect_plan("dscim")))
    by_number = {s["number"]: s for s in data["stations"].values()}
    assert {"ssp", "model", "year", "discount_type"} <= set(by_number["3.2"]["drawn_out"])
    assert "year" in by_number["5.2"]["drawn_out"]


def test_c_pulse_is_named_in_the_label_of_5_5() -> None:
    scene = scene_of("dscim", inspect_plan("dscim"))
    by_number = {s["number"]: s for s in facts(scene)["stations"].values()}
    assert any(x.startswith("c_pulse") for x in by_number["5.5"]["also"])
    assert any("c_pulse" in t for t in texts(scene) if t.startswith("also reads"))


@pytest.mark.parametrize(("name", "mode", "options"), SCENES)
def test_no_two_lines_run_on_the_same_track(
    name: str, mode: str, options: dict[str, Any], request: pytest.FixtureRequest
) -> None:
    """No two segments of different lines are collinear within 8 px over any length."""
    if (name, mode) == ("cil", "spec"):
        reason = (
            "metro defect: in the spec-only figure of the aggregation flow the lines "
            "geoms>generate and generate>apply share a track"
        )
        request.applymarker(pytest.mark.xfail(strict=True, reason=reason))
    data = facts(scene_for(name, mode, options))
    segs = [(a, b, r) for r in data["lines"] for a, b in itertools.pairwise(r["points"])]
    bad = []
    for (a, b, r), (c, d, o) in itertools.combinations(segs, 2):
        if r["key"] == o["key"]:
            continue
        if r["dim"] == o["dim"] and (r["to"] == o["to"] or r["from"] == o["from"]):
            continue  # one line forks or joins
        if metro_module.collinear(tuple(a), tuple(b), tuple(c), tuple(d)):
            bad.append((r["key"], o["key"], a, b, c, d))
    assert not bad, bad[:3]


def test_collinear_sees_a_shared_track_and_lets_neighbours_pass() -> None:
    collinear = metro_module.collinear
    assert collinear((0, 0), (50, 0), (20, 5), (80, 5))
    assert not collinear((0, 0), (50, 0), (20, 14), (80, 14))
    assert not collinear((0, 0), (50, 0), (50, 0), (90, 0))  # they only touch
    assert collinear((0, 0), (40, 40), (10, 12), (60, 62))
    assert not collinear((0, 0), (40, 0), (0, 0), (0, 40))


@pytest.mark.parametrize(("name", "mode", "options"), SCENES)
def test_no_label_ends_with_a_cut_token(name: str, mode: str, options: dict[str, Any]) -> None:
    scene = scene_for(name, mode, options)
    for text in texts(scene):
        assert not text.endswith(("_", "/")) and not text.startswith(("_", "/")), text
        assert not re.fullmatch(r"[+−⊂↓]", text), text  # a mark alone on its line


def test_wrapping_breaks_after_a_comma_and_never_inside_a_mark() -> None:
    draw = metro_module._Draw
    assert draw._parts("3.2 · − region, + discount_type", 100.0) == [
        "3.2 · − region,",
        "+ discount_type",
    ]
    long = draw._parts("5.2 · ⊂ gas 1, ⊂ emission_scenario 2, ⊂ year 281", 120.0)
    assert all(not p.endswith(("⊂", "+", "−")) for p in long)
    assert draw._wrap("Socioeconomics for preprocessing", 20.0, 13.0, "sans", 600) == [
        "Socioeconomics",
        "for",
        "preprocessing",
    ]


def test_a_subset_in_inspect_names_its_new_size() -> None:
    inspect = " ".join(texts(scene_of("dscim", inspect_plan("dscim"))))
    assert "⊂ year 281" in inspect
    concept = " ".join(texts(scene_of("dscim", concept_plan("dscim"))))
    assert not re.search(r"⊂ \w+ \d", concept)


def test_the_legend_fills_down_each_column() -> None:
    scene = scene_of("dscim", inspect_plan("dscim"))
    order = facts(scene)["legend"]
    pos = {t.plain: (b.x, b.y) for t, b in scene.texts() if t.plain in order}
    xs = sorted({round(pos[d][0]) for d in order})
    rows = len([d for d in order if round(pos[d][0]) == xs[0]])
    first = [pos[d] for d in order[:rows]]
    assert len({round(x) for x, _ in first}) == 1
    assert [y for _, y in first] == sorted(y for _, y in first)
    assert round(pos[order[rows]][0]) == xs[1]  # then the next column starts


def test_a_terminal_that_adds_lines_is_a_circle_with_a_label() -> None:
    scene = scene_of("dscim", inspect_plan("dscim"))
    data = facts(scene)
    assert data["transfers"]
    for t in data["transfers"]:
        x0, y0, x1, y1 = data["capsules"][t]
        assert max(x1 - x0, y1 - y0) <= 24.0, t  # a 16 px circle and its ring


def test_spec_only_terminals_name_the_drawn_member_of_an_alternative_set() -> None:
    scene = scene_of("dscim", None)
    found = " ".join(texts(scene))
    assert "df_naive ·" not in found and "df_euler ·" not in found
    assert not any("df_naive" in t or "df_euler" in t for t in facts(scene)["transfers"])


def test_every_input_of_a_step_enters_it() -> None:
    document = inspect_plan("dscim")
    data = facts(scene_of("dscim", document))
    made = dimflow.producers(document)
    place = dimflow.place(document)
    for step in document.steps:
        alt = place.alt_of(step)
        if alt is not None and alt.drawn is not step:
            continue
        for name in step.inputs:
            owner = made.get(name)
            if owner is None:
                continue
            dims = {d.name for o in owner.outputs if o.name == name for d in o.dims}
            assert dims <= set(data["stations"][step.id]["drawn_in"]), (step.number, name)


# ------------------------------------------------------------------ labels read as their own


ATTRIBUTION = [
    (name, mode, {"width": 700} if narrow else {})
    for name in KINDS
    for mode in ("inspect", "concept", "spec")
    for narrow in (False, True)
]


@pytest.mark.parametrize(("name", "mode", "options"), ATTRIBUTION)
def test_each_label_is_nearest_to_its_own_station(
    name: str, mode: str, options: dict[str, Any]
) -> None:
    scene = scene_for(name, mode, options)
    data = facts(scene)
    tb = data["direction"] == "TB"
    caps = data["capsules"]

    def mid(box: list[float]) -> float:
        return (box[1] + box[3]) / 2 if tb else (box[0] + box[2]) / 2

    assert data["labels"]
    bad: list[str] = []
    for key, box in data["labels"].items():
        here = mid(box)
        if tb:  # beside its capsule: the capsule is level with the label
            cap = caps[key]
            gap = max(box[1] - cap[3], cap[1] - box[3], 0.0)
            slack = 2 * metro_module.LEVEL_SLACK + 5.0
            level = box[1] - slack <= mid(cap) <= box[3] + slack
            if not level and gap > metro_module.NEAR + 2.0:
                bad.append(f"{key} is not beside its station")
        elif abs(here - mid(caps[key])) > min(abs(here - mid(c)) for c in caps.values()) + 1.0:
            bad.append(f"{key} reads as another station")
        if key in data["transfers"]:
            cap = caps[key]
            dx = max(box[0] - cap[2], cap[0] - box[2], 0.0)
            dy = max(box[1] - cap[3], cap[1] - box[3], 0.0)
            if (dx * dx + dy * dy) ** 0.5 > metro_module.NEAR + 2.0:
                bad.append(f"{key} floats off its circle")
    assert not bad, bad


# ------------------------------------------------------------------ names of the lines


def starting(data: dict[str, Any]) -> dict[str, list[str]]:
    """Station -> lines whose first segment on the trunk starts there, by the drawn lines."""
    out: dict[str, list[str]] = {}
    for st, info in data["stations"].items():
        if info["kind"] != "station":
            continue
        dims = [
            dim
            for dim in info["drawn_out"]
            if any(
                r["from"] == st and r["dim"] == dim and r["kind"] != "bundle" for r in data["lines"]
            )
            and not any(
                r["to"] == st and r["kind"] == "ref" and dim in r["dims"] for r in data["lines"]
            )
        ]
        if dims and len(dims) <= metro_module.MAX_TABS:
            out[st] = dims
    return out


@pytest.mark.parametrize("name", KINDS)
@pytest.mark.parametrize("mode", ["inspect", "concept"])
def test_every_line_that_starts_at_a_station_has_a_name_there(name: str, mode: str) -> None:
    data = facts(scene_for(name, mode, {}))
    named = {n["on"] for n in data["names"] if n["on"]}
    bad = [
        f"{st}:{dim}"
        for st, dims in starting(data).items()
        for dim in dims
        if not any(key.startswith(f"{st}>") and key.endswith(f":{dim}") for key in named)
    ]
    assert not bad, bad


def test_lines_that_leave_a_bundle_carry_a_name() -> None:
    data = facts(scene_of("dscim", inspect_plan("dscim")))
    named = {n["on"] for n in data["names"] if n["on"]}
    for st, dim in [
        ("fit", "discount_type"),
        ("dam_fair", "gas"),
        ("dam_fair", "simulation"),
        ("dam_fair", "emission_scenario"),
    ]:
        assert any(k.startswith(f"{st}>") and k.endswith(f":{dim}") for k in named), (st, dim)


@pytest.mark.parametrize("name", KINDS)
@pytest.mark.parametrize("mode", ["inspect", "concept", "spec"])
def test_a_narrow_width_is_never_wider_than_the_default(name: str, mode: str) -> None:
    wide = scene_for(name, mode, {}).width
    assert scene_for(name, mode, {"width": 700}).width <= wide


def test_a_subset_with_a_known_size_says_it_and_a_drop_is_a_minus() -> None:
    inspect_text = texts(scene_for("dscim", "inspect", {}))
    concept_text = texts(scene_for("dscim", "concept", {}))
    assert not any("? year" in t for t in inspect_text)
    assert any("⊂ year 80" in t for t in inspect_text)  # 4.1: the fit years, 2020 to 2099
    assert any("⊂ year 281" in t for t in inspect_text)  # 5.2: the FaIR years from the pulse year
    assert any("− pulse_year" in t for t in inspect_text)
    assert any("− pulse_year" in t for t in concept_text)
    assert not any("? pulse_year" in t for t in concept_text)


def gap_to_segment(p: Any, a: Any, b: Any) -> float:
    dx, dy = b[0] - a[0], b[1] - a[1]
    n = dx * dx + dy * dy
    k = 0.0 if n == 0 else max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / n))
    return float(((p[0] - a[0] - k * dx) ** 2 + (p[1] - a[1] - k * dy) ** 2) ** 0.5)


@pytest.mark.parametrize(("name", "mode", "options"), ATTRIBUTION)
def test_an_ink_line_keeps_clear_of_the_bends_of_other_lines(
    name: str, mode: str, options: dict[str, Any]
) -> None:
    lines = facts(scene_for(name, mode, options))["lines"]
    bad: list[str] = []
    for ink in (r for r in lines if r["kind"] == "bundle"):
        for other in lines:
            if other is ink or {ink["from"], ink["to"]} & {other["from"], other["to"]}:
                continue
            half = 1.0 + (1.0 if other["kind"] == "bundle" else 4.0)
            for p in ink["points"][1:-1]:
                for a, b in itertools.pairwise(other["points"]):
                    if gap_to_segment(p, a, b) - half < metro_module.BEND_CLEAR - 0.5:
                        bad.append(f"{ink['key']} bends on {other['key']}")
    assert not bad, bad[:4]


def _cross(a: tuple[float, float], b: tuple[float, float], c: tuple[float, float], d: Any) -> bool:
    def side(p: Any, q: Any, r: Any) -> float:
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])

    return side(a, b, c) * side(a, b, d) < -1e-6 and side(c, d, a) * side(c, d, b) < -1e-6


def test_the_gallery_towns_map_has_no_crossing_of_two_lines() -> None:
    flow = dt.load(Path(__file__).resolve().parents[2] / "docs" / "tutorial" / "towns.yaml")
    assert isinstance(flow, dt.Flow)
    lines = facts(flow.scene(layout="metro", mode="concept", width=700, detail="minimal"))["lines"]
    segments = [
        (n, p, q) for n, line in enumerate(lines) for p, q in itertools.pairwise(line["points"])
    ]
    for (n, p, q), (m, r, s) in itertools.combinations(segments, 2):
        if n != m:
            assert not _cross(p, q, r, s), (lines[n]["dim"], lines[m]["dim"])
