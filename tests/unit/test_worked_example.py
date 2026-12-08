"""The worked-example document: model, exact evaluator and honesty rules."""

from __future__ import annotations

import copy
import json
from fractions import Fraction
from pathlib import Path
from typing import Any

import pytest
import yaml

import okasa as dt
from okasa.cli import main
from okasa.spec import SpecError
from okasa.spec.worked import (
    WorkedSpec,
    dumps_worked,
    load_worked,
    loads_worked,
    value_text,
    worked_from_dict,
    worked_schema,
)
from okasa.worked import WorkedError, check
from okasa.worked.evaluate import decimal_text, inverted_cdf, linear_quantile

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests" / "fixtures" / "worked"
REGION = ROOT / "examples" / "worked_regionalization" / "worked.yaml"
QUANT = ROOT / "examples" / "worked_quantiles" / "worked.yaml"


def raw(path: Path) -> dict[str, Any]:
    data: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8"))
    return copy.deepcopy(data)


def error_of(data: dict[str, Any]) -> str:
    with pytest.raises(WorkedError) as caught:
        check(worked_from_dict(data))
    return str(caught.value)


# ------------------------------------------------------------------ the document


def test_both_examples_load_and_check() -> None:
    for path in (REGION, QUANT):
        spec = load_worked(path)
        assert spec.kind == "worked-example" and spec.schema_version == "0.1"
        assert check(spec).invariants


def test_load_gives_a_worked_example_and_flows_still_load() -> None:
    assert isinstance(dt.load(REGION), dt.WorkedExample)
    assert isinstance(dt.load(ROOT / "examples" / "quickstart" / "spec.yaml"), dt.Flow)


def test_values_keep_the_text_the_author_wrote() -> None:
    assert value_text("0.50") == "0.50"
    assert value_text(2) == "2"
    assert value_text(0.5) == "0.5"
    assert value_text(-1.25) == "-1.25"
    for bad in (True, "1e3", "abc", "", None, [1], float("nan"), "1/3"):
        with pytest.raises(ValueError, match="is not"):
            value_text(bad)
    data = raw(REGION)
    data["arrays"]["W"]["values"][0][0] = "0.50"
    data["arrays"]["W"]["values"][0][1] = "0.50"
    spec = worked_from_dict(data)
    assert spec.declared("W")[(0, 0)] == "0.50"
    assert loads_worked(dumps_worked(spec)).declared("W")[(0, 0)] == "0.50"


def test_unknown_keys_are_errors() -> None:
    data = raw(REGION)
    data["arrays"]["X"]["colour"] = "red"
    with pytest.raises(SpecError, match="colour"):
        worked_from_dict(data)
    data = raw(REGION)
    data["extra"] = 1
    with pytest.raises(SpecError, match="extra"):
        worked_from_dict(data)


def test_a_wrong_shape_or_a_missing_label_is_refused() -> None:
    data = raw(REGION)
    data["arrays"]["X"]["values"] = [[2, 4], [4, 6]]
    with pytest.raises(SpecError, match="4 labels"):
        worked_from_dict(data)
    data = raw(REGION)
    data["highlight"]["cell"] = {"a": "a9", "t": "2020"}
    with pytest.raises(SpecError, match="a9"):
        worked_from_dict(data)
    data = raw(REGION)
    data["arrange"]["order"] = ["X", "Z"]
    with pytest.raises(SpecError, match="'Z' is not declared"):
        worked_from_dict(data)


def test_illustrates_is_text_only() -> None:
    data = raw(REGION)
    data["illustrates"] = {"spec": "no_such_spec", "step": "no_such_step"}
    spec = worked_from_dict(data)
    assert spec.illustrates is not None and spec.illustrates.step == "no_such_step"
    assert dt.WorkedExample(spec).to_svg().startswith("<svg")


def test_the_schema_copy_is_fresh() -> None:
    """Regenerate: okasa schema --kind worked-example -o docs/schemas/worked-example.schema.json"""
    stored = json.loads((ROOT / "docs" / "schemas" / "worked-example.schema.json").read_text())
    assert stored == worked_schema()
    assert main(["schema", "--kind", "worked-example", "-o", "/dev/null"]) == 0


# ------------------------------------------------------------------ the evaluator


def test_figure_a_computes_exactly() -> None:
    done = check(load_worked(REGION))
    grid = done.grids["Y"]
    assert grid is not None
    assert grid.cells[(0, 0)] == 7 and grid.cells[(1, 0)] == 13
    assert [i.text for i in done.invariants] == [
        "each row of W sums to 1 over a (per-source)",
        "each year keeps its total, 2020: 20 = 20 · 2021: 20 = 20",
    ]


def test_figure_b_median_and_mean_orders() -> None:
    done = check(load_worked(QUANT))
    cells = {k: g.cells for k, g in done.grids.items() if g is not None}
    assert cells["Qs"][()] == 10 and cells["Qxs"][()] == 4
    assert cells["Ms"][()] == 8 and cells["Mxs"][()] == 8
    assert [i.text for i in done.invariants] == [
        "the two orders differ, 10 ≠ 4",
        "the two orders agree, 8 = 8",
    ]


def test_a_changed_declared_value_is_refused_and_names_the_cell() -> None:
    data = raw(REGION)
    data["arrays"]["Y"]["values"][0][0] = 8
    message = error_of(data)
    assert "Y[a1, 2020]" in message and "declared 8" in message and "computed 7" in message


def test_a_failed_sum_invariant_names_the_invariant_and_the_row() -> None:
    data = raw(REGION)
    data["arrays"]["W"]["values"][3] = ["0.25", "0.65"]
    data["arrays"]["Y"]["values"] = [["7", "10"], ["13", "10"]]
    message = error_of(data)
    assert "sums_to" in message and "each row of W sums to 1" in message
    assert "r = s4" in message and "0.9" in message


def test_agree_on_the_median_pair_and_differ_on_the_mean_pair_are_refused() -> None:
    data = raw(QUANT)
    data["invariants"][0] = {"kind": "agree", "arrays": ["Qs", "Qxs"]}
    assert "invariant agree failed" in error_of(data)
    data = raw(QUANT)
    data["invariants"][1] = {"kind": "differ", "arrays": ["Ms", "Mxs"]}
    assert "invariant differ failed" in error_of(data)


def test_a_nonnegative_invariant() -> None:
    data = raw(REGION)
    data["invariants"].append({"kind": "nonnegative", "array": "W"})
    assert "no value of W is below 0" in [i.text for i in check(worked_from_dict(data)).invariants]
    data["arrays"]["W"]["values"][0][0] = "-0.5"
    data["arrays"]["W"]["values"][0][1] = "1.5"
    assert "W[s1, a1]" in error_of(data)


def test_a_result_that_is_not_a_finite_decimal_is_refused() -> None:
    data = {
        "schema_version": "0.1",
        "kind": "worked-example",
        "id": "third",
        "title": "A third",
        "dimensions": {"m": {"name": "member", "labels": ["m1", "m2", "m3"]}},
        "arrays": {
            "X": {"dims": ["m"], "values": [1, 2, 2]},
            "A": {
                "dims": [],
                "values": "1.67",
                "result": {"op": "mean", "input": "X", "over": "m"},
            },
        },
    }
    message = error_of(data)
    assert "A" in message and "5/3" in message and "not a finite decimal" in message


def test_sum_mean_min_max_and_weights_by_hand() -> None:
    data = {
        "schema_version": "0.1",
        "kind": "worked-example",
        "id": "ops",
        "title": "Operations",
        "dimensions": {"m": {"name": "member", "labels": ["m1", "m2", "m3"]}},
        "arrays": {
            "X": {"dims": ["m"], "values": [4, 1, 3]},
            "W": {"dims": ["m"], "values": ["0.5", "0.25", "0.25"]},
            "S": {
                "dims": [],
                "values": "3",
                "result": {"op": "sum", "input": "X", "over": "m", "weights": "W"},
            },
            "M": {
                "dims": [],
                "values": "3",
                "result": {"op": "mean", "input": "X", "over": "m", "weights": "W"},
            },
            "Lo": {"dims": [], "values": 1, "result": {"op": "min", "input": "X", "over": "m"}},
            "Hi": {"dims": [], "values": 4, "result": {"op": "max", "input": "X", "over": "m"}},
        },
    }
    done = check(worked_from_dict(data))
    assert done.grids["S"].cells[()] == 3  # type: ignore[union-attr]
    data["arrays"]["Hi"]["values"] = 3
    assert "declared 3, computed 4" in error_of(data)


def test_results_chain_and_feeds_skip_weights_of_zero() -> None:
    done = check(load_worked(REGION))
    feeds = done.feeds("Y", (0, 0))
    assert feeds == {"X": {(0, 0), (1, 0), (3, 0)}, "W": {(0, 0), (1, 0), (3, 0)}}
    quant = check(load_worked(QUANT))
    assert quant.feeds("Qs", ()) == {"S": {(2,)}, "X": {(2, 0), (2, 1)}}


def test_the_arithmetic_line_is_generated_from_the_values() -> None:
    done = check(load_worked(REGION))
    said = done.explain("Y", (0, 0))
    assert said is not None
    assert said.sentence == "Y a1,2020 = 0.5·2 + 1·4 + 0.25·8 = 7"
    quant = check(load_worked(QUANT))
    said = quant.explain("Qs", ())
    assert said is not None and said.math is None
    assert said.sentence == ("Q over m of S = 10: sorted 3, 10, 11, the middle value, member m3.")


# ------------------------------------------------------------------ outside the list


def test_a_method_outside_the_list_is_unchecked_and_says_so() -> None:
    data = raw(QUANT)
    data["arrays"]["Qs"]["result"]["method"] = "hazen"
    done = check(worked_from_dict(data))
    assert done.grids["Qs"] is None and done.grids["Qxs"] is not None
    assert "okasa cannot check quantile method hazen. Its values are not shown." in done.notes
    assert all(
        "Qs" not in i.arrays for i in done.invariants
    )  # nothing was checked, nothing claimed


def test_an_unknown_operation_and_what_depends_on_it_are_unchecked() -> None:
    data = raw(REGION)
    data["arrays"]["Y"]["result"] = {"op": "convolve", "input": "X", "over": "r"}
    done = check(worked_from_dict(data))
    assert done.grids["Y"] is None
    assert done.notes == ["okasa cannot check convolve. Its values are not shown."]


def test_a_weighted_linear_quantile_is_unchecked() -> None:
    data = raw(QUANT)
    res = data["arrays"]["Qx"]["result"]
    res.update(method="linear", weights="Wm")
    data["arrays"]["Wm"] = {"dims": ["m"], "values": [1, 1, 1]}
    done = check(worked_from_dict(data))
    assert done.grids["Qx"] is None
    assert "quantile method linear with weights" in done.notes[0]


# ------------------------------------------------------------------ notes


@pytest.mark.parametrize("note", ["Half of 7 is the value.", "It is 0.5 of s1.", "About 2 parts."])
def test_a_note_with_a_number_that_is_not_a_label_is_refused(note: str) -> None:
    data = raw(REGION)
    data["highlight"]["note"] = note
    assert "is a number that is not a declared label" in error_of(data)


def test_a_note_may_name_labels() -> None:
    data = raw(REGION)
    data["highlight"]["note"] = "Year 2020 of target a1, from s1 and s2."
    check(worked_from_dict(data))


def test_an_invariant_note_is_checked_too() -> None:
    data = raw(REGION)
    data["invariants"][0]["note"] = "per-source 100"
    assert "note of invariant sums_to" in error_of(data)


# ------------------------------------------------------------------ limits


def test_a_thirteen_row_grid_and_four_dimensions_are_refused() -> None:
    data = raw(REGION)
    data["dimensions"]["r"]["labels"] = [f"s{i}" for i in range(13)]
    data["arrays"]["X"]["values"] = [[1, 1]] * 13
    with pytest.raises(SpecError, match="at most 12 × 12 cells per grid. Use the data layouts"):
        worked_from_dict(data)
    four = raw(REGION)
    four["dimensions"]["b"] = {"name": "extra", "labels": ["b1"]}
    four["dimensions"]["c"] = {"name": "more", "labels": ["c1"]}
    four["arrays"]["X"] = {"dims": ["r", "t", "b", "c"], "values": [[[[1]], [[2]]]] * 4}
    with pytest.raises(SpecError, match="at most 3 dimensions per array"):
        worked_from_dict(four)


def test_more_than_four_multiples_seven_chars_and_nine_arrays_are_refused() -> None:
    data = raw(REGION)
    data["dimensions"]["b"] = {"name": "extra", "labels": [f"b{i}" for i in range(5)]}
    data["arrays"]["X"] = {"dims": ["r", "t", "b"], "values": [[[1] * 5, [1] * 5]] * 4}
    with pytest.raises(SpecError, match="small multiples"):
        worked_from_dict(data)
    data = raw(REGION)
    data["arrays"]["X"]["values"][0][0] = "1234567"
    with pytest.raises(SpecError, match="at most 6 characters per value"):
        worked_from_dict(data)
    data = raw(REGION)
    data["arrange"]["order"] = ["X", "W", "Y"] * 3
    with pytest.raises(SpecError, match="at most 8 arrays"):
        worked_from_dict(data)


# ------------------------------------------------------------------ quantile definitions


def test_decimal_text_is_exact() -> None:
    assert decimal_text(Fraction(7, 4)) == "1.75"
    assert decimal_text(Fraction(-1, 8)) == "-0.125"
    assert decimal_text(Fraction(10)) == "10"
    with pytest.raises(ValueError, match="not a finite decimal"):
        decimal_text(Fraction(1, 3))


def test_inverted_cdf_by_hand() -> None:
    xs = [Fraction(v) for v in (3, 11, 10)]
    assert xs[inverted_cdf(xs, Fraction(1, 2))] == 10
    assert xs[inverted_cdf(xs, Fraction(0))] == 3
    assert xs[inverted_cdf(xs, Fraction(1))] == 11
    # a member that weighs nothing is not a value of the quantile
    assert xs[inverted_cdf(xs, Fraction(0), [Fraction(0), Fraction(1), Fraction(1)])] == 10


def test_linear_by_hand() -> None:
    xs = [Fraction(v) for v in (1, 2, 3, 4)]
    assert linear_quantile(xs, Fraction(1, 2))[0] == Fraction(5, 2)
    assert linear_quantile(xs, Fraction(1, 3))[0] == 2


QS = [Fraction(n, 20) for n in range(21)]
SAMPLES = [[3, 11, 10], [1, 2, 9, 9, 2], [5], [4, 4, 4, 1], [7, 1, 8, 2, 9, 3, 6]]


def test_quantiles_agree_with_numpy_on_small_inputs() -> None:
    np = pytest.importorskip("numpy")
    for sample in SAMPLES:
        xs = [Fraction(v) for v in sample]
        for q in QS:
            at = inverted_cdf(xs, q)
            assert float(xs[at]) == float(np.quantile(sample, float(q), method="inverted_cdf"))
            got = float(linear_quantile(xs, q)[0])
            assert got == pytest.approx(float(np.quantile(sample, float(q), method="linear")))


def test_weighted_inverted_cdf_agrees_with_numpy() -> None:
    np = pytest.importorskip("numpy")
    sample, weights = [3, 11, 10, 2, 7], [2, 1, 1, 3, 2]
    xs, ws = [Fraction(v) for v in sample], [Fraction(w) for w in weights]
    for q in QS:
        want = np.quantile(sample, float(q), weights=weights, method="inverted_cdf")
        assert float(xs[inverted_cdf(xs, q, ws)]) == float(want)


def test_the_model_is_frozen_and_round_trips() -> None:
    spec = load_worked(REGION)
    assert isinstance(spec, WorkedSpec)
    again = loads_worked(dumps_worked(spec, "json"), "json")
    assert again == spec
    with pytest.raises(Exception, match="frozen"):
        spec.title = "other"  # type: ignore[misc]


def test_the_png_caption_does_not_repeat_the_footer_notice(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import okasa.backends.raster as raster

    seen: list[str] = []
    real = raster.caption_text

    def spy(title: str, **kw: Any) -> str:
        seen.append(real(title, **kw))
        return seen[-1]

    monkeypatch.setattr(raster, "caption_text", spy)
    doc = dt.load(REGION)
    doc.to_png()
    assert seen == ["How one target value is made from source values and weights."]


# ------------------------------------------------------------------ multiply and divide


def elementwise(op: str, a: list[Any], b: list[Any], out: list[Any]) -> dict[str, Any]:
    return {
        "schema_version": "0.1",
        "kind": "worked-example",
        "id": "elementwise",
        "title": "Elementwise",
        "dimensions": {
            "t": {"name": "town", "labels": ["t1", "t2"]},
            "m": {"name": "month", "labels": ["m1", "m2", "m3"]},
        },
        "arrays": {
            "A": {"dims": ["t", "m"], "values": [[1, 2, 3], [4, 5, 6]]},
            "B": {"dims": ["t"], "values": b},
            "C": {
                "dims": ["t", "m"],
                "values": out,
                "result": {"op": op, "input": "A", "other": "B"},
            },
        },
    }


def test_multiply_broadcasts_the_second_operand_and_is_exact() -> None:
    data = elementwise("multiply", [], ["0.5", 3], [["0.5", 1, "1.5"], [12, 15, 18]])
    done = check(worked_from_dict(data))
    assert done.grids["C"] is not None
    assert done.grids["C"].cells[(0, 2)] == Fraction(3, 2)
    assert done.grids["C"].cells[(1, 1)] == 15


def test_divide_broadcasts_and_the_arithmetic_line_is_generated() -> None:
    data = elementwise("divide", [], [2, 4], [["0.5", 1, "1.5"], [1, "1.25", "1.5"]])
    done = check(worked_from_dict(data))
    line = done.explain("C", (1, 1))
    assert line is not None
    assert line.sentence == "C t2,m2 = 5 / 4 = 1.25"
    assert line.math is not None and "/ 4" in line.math
    mul = check(worked_from_dict(elementwise("multiply", [], [2, 4], [[2, 4, 6], [16, 20, 24]])))
    line = mul.explain("C", (1, 1))
    assert line is not None and line.sentence == "C t2,m2 = 5 · 4 = 20"
    assert line.math is not None and "\\cdot" in line.math


def test_the_cells_of_both_operands_feed_an_elementwise_cell() -> None:
    data = elementwise("multiply", [], [2, 4], [[2, 4, 6], [16, 20, 24]])
    done = check(worked_from_dict(data))
    assert done.feeds("C", (1, 2)) == {"A": {(1, 2)}, "B": {(1,)}}


def test_a_quotient_that_is_not_a_finite_decimal_names_the_cell() -> None:
    data = elementwise("divide", [], [3, 4], [[1, 1, 1], [1, 1, 1]])
    message = error_of(data)
    assert "C[t1, m1]" in message and "1/3" in message and "not a finite decimal" in message


def test_division_by_zero_names_the_cell() -> None:
    data = elementwise("divide", [], [2, 0], [[1, 1, 1], [1, 1, 1]])
    assert error_of(data) == "C[t2, m1]: division by zero"


def test_a_wrong_declared_product_names_the_cell() -> None:
    data = elementwise("multiply", [], [2, 4], [[2, 4, 7], [16, 20, 24]])
    assert "C[t1, m3]: declared 7, computed 6" in error_of(data)


def test_the_second_operand_may_not_add_dimensions() -> None:
    data = elementwise("multiply", [], [2, 4], [[2, 4, 6], [16, 20, 24]])
    data["arrays"]["A"] = {"dims": ["t"], "values": [1, 2]}
    data["arrays"]["B"] = {"dims": ["m"], "values": [1, 1, 1]}
    data["arrays"]["C"]["dims"] = ["t"]
    data["arrays"]["C"]["values"] = [1, 2]
    assert "that A does not have" in error_of(data)


@pytest.mark.parametrize("extra", [{"over": "t"}, {"weights": "B"}, {"method": "linear"}])
def test_an_elementwise_result_takes_no_reduction_fields(extra: dict[str, str]) -> None:
    data = elementwise("multiply", [], [2, 4], [[2, 4, 6], [16, 20, 24]])
    data["arrays"]["C"]["result"].update(extra)
    assert "takes no" in error_of(data)


def test_an_elementwise_result_needs_other_and_a_reduction_takes_none() -> None:
    data = elementwise("divide", [], [2, 4], [[1, 1, 1], [1, 1, 1]])
    del data["arrays"]["C"]["result"]["other"]
    assert "needs `input` and `other`" in error_of(data)
    data = elementwise("sum", [], [2, 4], [[1, 1, 1], [1, 1, 1]])
    data["arrays"]["C"]["result"]["over"] = "m"
    data["arrays"]["C"]["dims"] = ["t"]
    data["arrays"]["C"]["values"] = [6, 15]
    assert "takes no `other`" in error_of(data)


def test_an_unknown_other_array_is_refused() -> None:
    data = elementwise("multiply", [], [2, 4], [[2, 4, 6], [16, 20, 24]])
    data["arrays"]["C"]["result"]["other"] = "Nope"
    with pytest.raises(SpecError, match="array 'Nope' is not declared"):
        worked_from_dict(data)


# ------------------------------------------------------------------ the larger limits


def test_twelve_cells_and_eight_arrays_are_allowed() -> None:
    data = raw(REGION)
    data["dimensions"]["r"]["labels"] = [f"s{i}" for i in range(12)]
    data["arrays"]["X"]["values"] = [[1, 1]] * 12
    data["arrays"]["W"]["values"] = [[1, 0]] * 12
    worked_from_dict(data)
    data = raw(REGION)
    data["arrange"]["order"] = ["X", "W", "Y", "X", "W", "Y", "X", "W"]
    worked_from_dict(data)
    data["arrange"]["order"].append("Y")
    with pytest.raises(SpecError, match="at most 8 arrays in a row"):
        worked_from_dict(data)


def test_the_draft_tutorial_documents_check() -> None:
    mean = check(load_worked(FIXTURES / "weighted_mean.yaml"))
    assert mean.grids["Y"] is not None and mean.grids["Z"] is not None
    assert [mean.grids["Y"].cells[(i,)] for i in range(2)] == [Fraction(22, 5), 6]
    assert [mean.grids["Z"].cells[(i,)] for i in range(2)] == [Fraction(24, 5), 5]
    assert len(mean.invariants) == 2
    ens = check(load_worked(FIXTURES / "ensemble_order.yaml"))
    assert [i.kind for i in ens.invariants] == ["differ", "agree"]


def test_same_total_without_keep_compares_the_whole_arrays() -> None:
    for form in ({}, {"keep": []}):
        data = raw(REGION)
        data["invariants"] = [{"kind": "same_total", "arrays": ["X", "Y"], **form}]
        done = check(worked_from_dict(data))
        assert [i.text for i in done.invariants] == ["X and Y have the same total, 40 = 40"]


def test_same_total_of_the_whole_arrays_fails_with_both_totals() -> None:
    data = raw(REGION)
    data["invariants"] = [{"kind": "same_total", "arrays": ["X", "W"]}]
    message = error_of(data)
    assert "the whole arrays have different totals" in message
    assert "X has 40" in message and "W has 4" in message
