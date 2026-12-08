"""The reductions layout: the verdict table, the lattice and the squares."""

from __future__ import annotations

from pathlib import Path

import pytest

import okasa as dt
from okasa.layouts.reductions import lattice_sentence
from okasa.provenance import plan_for
from okasa.provenance.commute import Commutation, commutation
from okasa.scene import Group
from okasa.testing import check_scene, check_svg
from tests.unit.layouts.cil_plans import ratio_with_a_step
from tests.unit.v02_copies import example_spec

ROOT = Path(__file__).resolve().parents[3]
SPECS = [example_spec(n) for n in ("aggregation", "damages")]


def texts(scene) -> list[str]:  # type: ignore[no-untyped-def]
    return [t.plain for t, _ in scene.texts()]


# ------------------------------------------------------------------ flows built for the verdict


def regionalization(last: dict) -> dt.Flow:  # type: ignore[type-arg]
    """x[r,t,b] summed over r with weights, then ``last`` over b. Synthetic."""
    flow = dt.Flow("Order of reductions (synthetic)")
    flow.dimension("r", symbol="r", role="spatial")
    flow.dimension("t", symbol="t", role="time")
    flow.dimension("b", symbol="b", role="ensemble")
    flow.dimension("a", symbol="a", role="target")
    x = flow.data("x", dims=["r", "t", "b"], symbol="x")
    w = flow.data("w", dims=["r", "a"], symbol="W")
    y = flow.op("sum_r", [x, w], contract={"r": "a"}, concept="contract", symbol=r"\sum_r")
    y_data = flow.data("y", inputs=[y], symbol="y")
    z = flow.op("over_b", [y_data], concept=last["concept"], **last["args"])
    flow.data("z", inputs=[z], symbol="z")
    return flow


def pair(flow: dt.Flow) -> Commutation:
    """The verdict of the first two steps that are not loads: the one the figure draws."""
    document = plan_for(flow.model())
    steps = [s for s in document.steps if s.op != "load"]
    return commutation(document, steps[0], steps[1])


def test_the_verdict_is_the_one_of_commutation() -> None:
    """A sum with fixed weights and a sum agree. A quantile differs. An unknown stays unknown."""
    mean = pair(regionalization({"concept": "mean", "args": {"reduce": ["b"]}}))
    assert mean.glyph == "=" and not mean.conditional
    quant = pair(regionalization({"concept": "quantiles", "args": {"reduce": ["b"]}}))
    assert quant.glyph == "≠" and quant.order_statistic
    fit = pair(regionalization({"concept": "fit", "args": {"reduce": ["b"]}}))
    assert fit.glyph in ("≠", "?")


def test_lattice_sentence_follows_the_squares() -> None:
    agree, differ, unknown = Commutation("="), Commutation("≠"), Commutation("?")
    when = Commutation("=", conditions=("same-missing",))
    assert lattice_sentence([agree, agree]) == "Values agree."
    assert lattice_sentence([agree, when]) == "Values agree under the conditions of panel b."
    assert lattice_sentence([agree, differ]) == "Values can differ."
    assert lattice_sentence([agree, unknown]) == "Agreement not declared."
    assert lattice_sentence([]) == "Agreement not declared."


def squares(flow: dt.Flow) -> list[Group]:
    scene = flow.scene(layout="reductions")
    return [g for g, _, _ in scene.walk() if isinstance(g, Group) and g.role == "square"]


def square_words(flow: dt.Flow) -> list[str]:
    scene = flow.scene(layout="reductions")
    words = ("agree", "agree under a condition", "differ in general", "property not declared")
    return [t for t in texts(scene) if t in words]


def test_mean_over_draws_agrees_with_the_weighted_sum() -> None:
    flow = regionalization({"concept": "mean", "args": {"reduce": ["b"]}})
    assert square_words(flow) == ["agree"]
    assert not any("Values can differ" in t for t in texts(flow.scene(layout="reductions")))


def test_quantiles_over_draws_differ_from_the_weighted_sum() -> None:
    flow = regionalization({"concept": "quantiles", "args": {"reduce": ["b"]}})
    assert square_words(flow) == ["differ in general"]
    assert any("order statistic" in t for t in texts(flow.scene(layout="reductions")))
    assert any("Values can differ." in t for t in texts(flow.scene(layout="reductions")))


def test_a_not_additive_statistic_differs_whatever_its_name() -> None:
    last = {"concept": "reduce", "args": {"reduce": ["b"], "caveats": ["not additive"]}}
    assert plan_for(regionalization(last).model()).steps[-1].linear is False
    assert square_words(regionalization(last)) == ["differ in general"]


# ------------------------------------------------------------------ figures


@pytest.mark.parametrize("path", SPECS)
@pytest.mark.parametrize("detail", ["full", "minimal"])
@pytest.mark.parametrize("width", [None, 700])
def test_renders_every_example(path: Path, detail: str, width: int | None) -> None:
    flow = dt.load(path)
    scene = flow.scene(layout="reductions", detail=detail, width=width)
    check_scene(scene, max_width=width)
    check_svg(flow.to_svg(layout="reductions", detail=detail, width=width))
    assert flow.to_svg(layout="reductions", width=width) == flow.to_svg(
        layout="reductions", width=width
    )
    assert min(t.size for t, _ in scene.texts()) >= 11


def test_panels_a_and_b_and_the_notice_are_there() -> None:
    flow = dt.load(SPECS[0])
    found = texts(flow.scene(layout="reductions"))
    assert "Lattice of dimension sets" in found and "Does the square commute?" in found
    assert any(t.startswith("Schematic. Positions and lengths carry no size.") for t in found)


def test_alternative_nodes_say_they_are_not_computed() -> None:
    flow = regionalization({"concept": "mean", "args": {"reduce": ["b"]}})
    assert texts(flow.scene(layout="reductions")).count("not computed") == 1


def test_a_flow_without_a_reducing_lineage_says_so() -> None:
    flow = dt.Flow("Plain copy (synthetic)")
    a = flow.data("a", dims=["r"], symbol="a")
    op = flow.op("copy", [a], concept="rename")
    flow.data("b", inputs=[op], symbol="b")
    for width in (None, 700):
        scene = flow.scene(layout="reductions", width=width)
        check_scene(scene, max_width=width)
        found = " ".join(texts(scene))
        assert "no pair of reductions to compare" in found
        assert "Plain copy" in found and "Schematic." in found


def test_squares_sit_one_per_row_at_700_and_two_at_full_width() -> None:
    three = dt.Flow("Three reductions (synthetic)")
    for name in "rtbgs":
        three.dimension(name, symbol=name)
    x = three.data("x", dims=list("rtbg"), symbol="x")
    prev = x
    for i, dim in enumerate("rtb"):
        op = three.op(f"s{i}", [prev], concept="reduce", reduce=[dim])
        prev = three.data(f"d{i}", inputs=[op], symbol=f"d{i}")
    boxes = {}
    for width in (None, 700):
        scene = three.scene(layout="reductions", width=width)
        boxes[width] = sorted(
            {
                round(g.bbox().x)
                for g, _, _ in scene.walk()
                if isinstance(g, Group) and g.role == "square"
            }
        )
    assert len(boxes[None]) == 2 and len(boxes[700]) == 1


def test_the_cil_adapter_plan_gives_every_verdict() -> None:
    from okasa.provenance import plan
    from tests.unit.adapter_paths import CIL, RUN_TIME

    document = plan(CIL, adapter="cil_regionalization", run_time=RUN_TIME)
    flow = dt.Flow.from_spec(dt.load(SPECS[0]).spec).bind_plan(document)
    words = square_words(flow)
    assert "differ in general" in words and "agree under a condition" in words
    found = texts(flow.scene(layout="reductions"))
    assert any(t.startswith("=, if") for t in found)  # the clause of the conditional pair
    assert "=" not in found  # no bare equals sign stands as text


# ------------------------------------------------------------------ round 4 fixes


def labels_of(flow: dt.Flow) -> list[str]:
    from okasa.layouts.reductions import _collect

    model = flow.model()
    return [op.label for op in _collect(model, plan_for(model))[1]]


def test_the_operator_label_names_the_operation() -> None:
    quant = regionalization({"concept": "quantiles", "args": {"reduce": ["b"]}})
    assert labels_of(quant) == [r"\sum_r", "Q_{b}"]
    mean = regionalization({"concept": "mean", "args": {"reduce": ["b"]}})
    assert labels_of(mean) == [r"\sum_r", r"\Sigma_{b}"]
    ce = regionalization({"concept": "certainty-equivalent", "args": {"reduce": ["b"]}})
    assert labels_of(ce)[1] == r"\mathrm{CE}_{b}"
    fit = regionalization({"concept": "fit", "args": {"reduce": ["b"]}})
    assert labels_of(fit)[1] == r"\mathrm{fit}_{b}"


def test_a_window_mean_is_not_drawn_as_a_sum() -> None:
    flow = dt.Flow("Window mean (synthetic)")
    flow.dimension("t", symbol="t", role="time")
    flow.dimension("w", symbol="w", role="time")
    flow.dimension("b", symbol="b", role="ensemble")
    x = flow.data("x", dims=["t", "b"], symbol="x")
    op = flow.op("win", [x], concept="resample", reduce=["t"])
    flow.data("y", inputs=[op], symbol="y")
    found = labels_of(flow)
    assert found and "Sigma" not in found[0] and "sum" not in found[0]


def test_the_spec_symbol_of_a_step_is_the_operator_label() -> None:
    labels = labels_of(dt.load(SPECS[1]))
    assert labels and all(labels)


def test_the_weights_reason_is_printed() -> None:
    flow = dt.Flow("Weights over the other index (synthetic)")
    for name in "rtba":
        flow.dimension(name, symbol=name)
    x = flow.data("x", dims=["r", "t", "b"], symbol="x")
    w = flow.data("w", dims=["r", "b"], symbol="W")
    s1 = flow.op("sum_r", [x, w], contract={"r": "a"}, concept="contract", symbol=r"\sum_r")
    y = flow.data("y", inputs=[s1], symbol="y")
    s2 = flow.op("over_b", [y], concept="mean", reduce=["b"])
    flow.data("z", inputs=[s2], symbol="z")
    found = " ".join(texts(flow.scene(layout="reductions")))
    assert "property not declared" in found
    assert "weights of" in found and "carry" in found


def test_no_text_carries_raw_markup() -> None:
    for path in SPECS:
        flow = dt.load(path)
        for width in (None, 700):
            for t in texts(flow.scene(layout="reductions", width=width)):
                assert "^" not in t and "_{" not in t, t


def test_the_badge_follows_the_mode_of_the_plan() -> None:
    from okasa.layouts.reductions import _badge_text

    model = dt.load(SPECS[0]).model()
    assert _badge_text(model, plan_for(model)).startswith("CONCEPT")


# ------------------------------------------------------------------ round 7: the cil plans

CIL_DIR = ROOT / "tests" / "fixtures" / "adapters" / "cil_regionalization"
CORN = CIL_DIR / "config.warming_levels.synthetic.toml"
MORTALITY = CIL_DIR / "config.windows2.synthetic.toml"
RATIO = CIL_DIR / "config.ratio_joined.synthetic.toml"
RUN_TIME = "2026-11-29T06:00:00Z"


def cil_flow(config: Path) -> dt.Flow:
    """The flow of a cil_regionalization config with its plan bound, as ``okasa plan`` draws it."""
    from okasa.adapters import read
    from okasa.provenance import build_plan

    result = read(config, adapter="cil_regionalization")
    return result.flow.bind_plan(build_plan(result, run_time=RUN_TIME))


def strip_numbers(scene) -> list[str]:  # type: ignore[no-untyped-def]
    """Step numbers of the strip of panel a in reading order."""
    import re

    found = scene.texts()
    top = next(b.y for t, b in found if t.plain == "Per-cell steps, in run order")
    end = next(b.y for t, b in found if t.plain.startswith(("Both paths end", "All ")))
    chips = [(b.x, b.y, t.plain) for t, b in found if re.fullmatch(r"\d\.\d", t.plain)]
    return [n for _, y, n in sorted(chips) if top < y < end]


def test_the_mean_and_the_quantiles_are_two_edges_of_the_lattice() -> None:
    from okasa.layouts.reductions import _analyse

    model = cil_flow(MORTALITY).model()
    found = _analyse(model, plan_for(model))
    assert [op.step.id for op in found.ops] == ["apply", "window_mean", "mean", "quantiles"]
    assert found.ops[3].alt_of == 2 and found.ops[2].siblings == 2
    scene = cil_flow(MORTALITY).scene(layout="reductions")
    assert any(t.plain.startswith("≠ An order statistic") for t, _ in scene.texts())


def test_a_gap_is_marked_and_the_strip_says_the_steps_before_the_tool_are_not_declared() -> None:
    found = texts(cil_flow(MORTALITY).scene(layout="reductions"))
    assert any("INCOMPLETE" in t for t in found)
    assert "steps before the tool" in found and "not declared" in found
    ratio = texts(cil_flow(RATIO).scene(layout="reductions"))
    assert any("INCOMPLETE" in t for t in ratio)


def test_an_opaque_step_is_never_claimed() -> None:
    flow = dt.load(ROOT / "tests" / "fixtures" / "flows" / "market_step.synthetic.yaml")
    found = texts(flow.scene(layout="reductions"))
    assert any("An opaque step couples cells" in t for t in found)


def test_a_wide_and_a_narrow_cil_figure_fit() -> None:
    for width in (None, 700):
        scene = cil_flow(CORN).scene(layout="reductions", width=width)
        check_scene(scene, max_width=width)


# ------------------------------------------------------------------ round 7, critic of M6


def chip_boxes(scene) -> dict[int, tuple[float, float, float, float]]:  # type: ignore[no-untyped-def]
    """Chip index to its box (x, y, w, h) in the strip of panel a."""
    from okasa.scene.primitives import Rect

    found = {}
    for g, dx, dy in scene.walk():
        if isinstance(g, Group) and g.role == "chip":
            rect = next(c for c in g.children if isinstance(c, Rect))
            found[int(g.data["chip"])] = (rect.x + dx, rect.y + dy, rect.w, rect.h)
    return found


def chip_edges(scene) -> list[tuple[int, int]]:  # type: ignore[no-untyped-def]
    return [
        (int(g.data["from"]), int(g.data["to"]))
        for g, _, _ in scene.walk()
        if isinstance(g, Group) and g.role == "edge" and g.data["from"].isdigit()
    ]


def chip_of(scene, word: str) -> int:  # type: ignore[no-untyped-def]
    for g, _, _ in scene.walk():
        if isinstance(g, Group) and g.role == "chip":
            holder = Group()
            holder.children.append(g)
            if any(word in t.plain for t, _ in _scene_of(holder).texts()):
                return int(g.data["chip"])
    raise AssertionError(word)


def _scene_of(group):  # type: ignore[no-untyped-def]
    from okasa.scene import Scene

    scene = Scene()
    scene.children.append(group)
    return scene


def test_b2_the_dashed_box_of_the_undeclared_steps_is_the_first_of_the_strip(tmp_path) -> None:  # type: ignore[no-untyped-def]
    import shutil

    shutil.copy(CORN, tmp_path / CORN.name)  # no call file beside it: nothing is declared
    scene = cil_flow(tmp_path / CORN.name).scene(layout="reductions")
    boxes = chip_boxes(scene)
    gap = chip_of(scene, "steps before the tool")
    assert gap == 0
    first = min(boxes.values(), key=lambda b: (b[0], b[1]))
    assert boxes[gap] == first  # left of every box and at the top of its column
    subtract = chip_of(scene, "2.1")
    assert boxes[gap][0] < boxes[subtract][0]  # it sits before the subtraction, not after
    assert (gap, subtract) in chip_edges(scene)


def test_b5_the_join_is_a_dashed_box_before_the_ratio_sum(tmp_path: Path) -> None:
    scene = cil_flow(ratio_with_a_step(tmp_path)).scene(layout="reductions")
    boxes = chip_boxes(scene)
    join = chip_of(scene, "join · not modelled")
    assert join in boxes
    from okasa.scene.primitives import Rect

    rects = [
        c
        for g, _, _ in scene.walk()
        if isinstance(g, Group) and g.role == "chip" and g.data["chip"] == str(join)
        for c in g.children
        if isinstance(c, Rect)
    ]
    assert rects[0].style.dash  # dashed: the plan does not draw it
    lattice_top = min(b.y for t, b in scene.texts() if t.plain == "Lattice of dimension sets")
    assert boxes[join][1] > lattice_top  # inside panel a, above the lattice it precedes


def test_m2_a_ratio_is_not_a_sum_and_every_square_says_so_with_one_reason() -> None:
    model = cil_flow(RATIO).model()
    plan = plan_for(model)
    step = next(s for s in plan.steps if s.id == "apply_ratio")
    assert step.commutes == "no"
    mean = next(s for s in plan.steps if s.id == "window_mean")
    found = commutation(plan, step, mean)
    assert found.glyph == "≠" and not found.order_statistic
    assert found.reason == "the step does not commute with sums"
    scene = cil_flow(RATIO).scene(layout="reductions")
    said = texts(scene)
    assert "property not declared" not in said and "?" not in said
    joined = " ".join(said)
    assert "A ratio of two sums does not commute with a sum over another axis." in joined
    assert "≠ A ratio of two sums" in joined


def _branch_flow(port: str) -> dt.Flow:
    """A sum over x, then a mean and a minimum over m. The minimum enters the end on ``port``."""
    flow = dt.Flow("Branch (synthetic)")
    a = flow.data("a", dims=["x", "m"])
    total = flow.op("total", [a], reduce="x")
    b = flow.data("b", inputs=[total])
    mean = flow.op("mean", [b], reduce="m")
    c = flow.data("c", inputs=[mean])
    low = flow.op("low", [b], reduce="m")
    d = flow.data("d", inputs=[low])
    last = flow.op("last", {"values": c, port: d})
    flow.data("out", inputs=[last])
    return flow


def test_a_reducing_branch_that_is_only_a_fixed_operand_is_left_out_of_the_lattice() -> None:
    from okasa.layouts.reductions import _analyse

    flow = _branch_flow("operand")
    model = flow.model()
    found = _analyse(model, plan_for(model))
    assert [op.step.id for op in found.ops] == ["total", "mean"]
    assert [s.id for s in found.side] == ["low"]
    from okasa.layouts.reductions import _notes_a

    assert _notes_a(found, plan_for(model)).endswith(
        "Not drawn: 2.3 low, a side branch attached at 2.4 last."
    )


def test_a_reducing_sibling_that_enters_on_a_normal_port_stays_in_the_lattice() -> None:
    from okasa.layouts.reductions import _analyse

    flow = _branch_flow("other")
    model = flow.model()
    found = _analyse(model, plan_for(model))
    assert [op.step.id for op in found.ops] == ["total", "mean", "low"]
    assert not found.side
