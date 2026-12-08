"""Coverage a spec states in ``meta.plan.coverage``: input, plan, text view, notice and methods.

The data are synthetic. okasa reads no value: the author writes the counts.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest
import yaml

import okasa
from okasa.cli import main
from okasa.provenance import PlanDocument, plan_schema, spec_plan
from okasa.provenance.methods import methods_paragraph

ROOT = Path(__file__).resolve().parents[3]
LEFT = [{"count": 2, "reason": "no region in the lookup table"}]
ENTRY = {"step": "region_mean", "dim": "station", "noun": "stations", "total": 12, "left_out": LEFT}

SPEC: dict[str, Any] = {
    "schema_version": "0.6",
    "kind": "flow",
    "id": "stations",
    "title": "July temperature from stations to regions",
    "subtitle": "Synthetic data. Values are illustrative.",
    "dimensions": {"station": {"size": 12}, "region": {"size": 2}},
    "meta": {"plan": {"coverage": [ENTRY]}},
    "nodes": [
        {
            "id": "readings",
            "kind": "data",
            "label": "mean July temperature per station",
            "symbol": "X",
            "dims": ["station"],
        },
        {
            "id": "lookup",
            "kind": "data",
            "label": "region of each station",
            "symbol": "M",
            "dims": ["station", "region"],
        },
        {
            "id": "region_mean",
            "kind": "op",
            "label": "region mean",
            "symbol": "mean[s ∈ r]",
            "transform": {"contract": {"station": "region"}},
        },
        {
            "id": "regional",
            "kind": "data",
            "label": "mean July temperature per region",
            "symbol": "Y",
            "dims": ["region"],
        },
    ],
    "edges": [
        {"source": "readings", "target": "region_mean"},
        {"source": "lookup", "target": "region_mean"},
        {"source": "region_mean", "target": "regional"},
    ],
}


def write(folder: Path, entries: Any = ..., name: str = "stations.yaml") -> Path:
    """The synthetic spec with the given coverage entries. ``None`` states none."""
    body = copy.deepcopy(SPEC)
    if entries is None:
        del body["meta"]
    elif entries is not ...:
        body["meta"]["plan"]["coverage"] = entries
    path = folder / name
    path.write_text(yaml.safe_dump(body, sort_keys=False, allow_unicode=True), encoding="utf-8")
    return path


def entry(**change: Any) -> dict[str, Any]:
    return {**ENTRY, **change}


@pytest.fixture
def spec(tmp_path: Path) -> Path:
    return write(tmp_path)


# ------------------------------------------------------------------ input


def test_the_plan_holds_one_spec_entry(spec: Path) -> None:
    plan = spec_plan(spec)
    (stated,) = plan.stated_coverage
    assert (stated.step, stated.dim, stated.noun, stated.targets) == (
        "region_mean",
        "station",
        "stations",
        12,
    )
    assert stated.source == "spec"
    assert [(x.reason, x.count) for x in stated.left_out or []] == [
        ("no region in the lookup table", 2)
    ]
    assert plan.coverage is None
    assert plan.complete is None  # coverage does not change completeness


def test_the_noun_defaults_to_the_dimension_and_entries(tmp_path: Path) -> None:
    path = write(tmp_path, [{k: v for k, v in ENTRY.items() if k != "noun"}])
    assert spec_plan(path).stated_coverage[0].noun == "station entries"


def test_a_plan_without_coverage_writes_no_field(tmp_path: Path) -> None:
    plan = spec_plan(write(tmp_path, None))
    assert plan.stated_coverage == []
    assert "stated_coverage" not in json.loads(plan.to_json())


def test_the_plan_round_trips_and_keeps_the_manifest_fields_apart(spec: Path) -> None:
    plan = spec_plan(spec)
    data = json.loads(plan.to_json())
    assert data["format"] == "okasa.plan" and data["format_version"] == 1
    assert data["stated_coverage"][0].keys() == {
        "step",
        "targets",
        "left_out",
        "dim",
        "noun",
        "source",
    }
    assert PlanDocument.from_json(plan.to_json()) == plan
    jsonschema = pytest.importorskip("jsonschema")
    jsonschema.validate(data, plan_schema())


def test_the_schema_copy_holds_the_new_fields() -> None:
    stored = json.loads((ROOT / "docs" / "schemas" / "plan.schema.json").read_text())
    coverage = stored["$defs"]["Coverage"]["properties"]
    assert {"dim", "noun", "source"} <= set(coverage)
    assert "stated_coverage" in stored["properties"]


@pytest.mark.parametrize(
    ("entries", "message"),
    [
        ([entry(step="nowhere")], "meta.plan.coverage[0].step names step 'nowhere'"),
        ([entry(dim="year")], "meta.plan.coverage[0].dim names dimension 'year'"),
        ([entry(left_out=[{"count": 13, "reason": "x"}])], "13 left out is more than the total 12"),
        (
            [entry(left_out=[{"count": 7, "reason": "a"}, {"count": 6, "reason": "b"}])],
            "13 left out is more than the total 12",
        ),
        ([entry(total=-1)], "meta.plan.coverage[0].total is a whole number"),
        ([entry(total=1.5)], "meta.plan.coverage[0].total is a whole number"),
        ([entry(total="12")], "meta.plan.coverage[0].total is a whole number"),
        ([entry(left_out=[{"count": -1, "reason": "x"}])], "left_out[0].count is a whole number"),
        ([entry(left_out=[{"count": 1, "reason": ""}])], "left_out[0].reason is a sentence"),
        ([entry(left_out="two")], "meta.plan.coverage[0].left_out is a list"),
        ([ENTRY, entry(step="missing")], "meta.plan.coverage[1].step names step 'missing'"),
        ([entry(colour="red")], "unknown field 'colour'"),
        ("region_mean", "meta.plan.coverage is a list"),
    ],
)
def test_a_bad_entry_fails_naming_the_step_and_the_field(
    tmp_path: Path, entries: Any, message: str
) -> None:
    path = write(tmp_path, entries)
    with pytest.raises(ValueError, match=r"\b" + message.replace("[", r"\[").replace("]", r"\]")):
        spec_plan(path)


def test_a_bad_entry_also_fails_a_render(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = write(tmp_path, [entry(step="nowhere")])
    code = main(["render", str(path), "--layout", "lanes", "-o", str(tmp_path / "x.svg")])
    assert code != 0
    assert "meta.plan.coverage[0].step names step 'nowhere'" in capsys.readouterr().err
    assert not (tmp_path / "x.svg").exists()


def test_zero_left_out_and_a_full_list_are_accepted(tmp_path: Path) -> None:
    assert spec_plan(write(tmp_path, [entry(left_out=[])])).stated_coverage[0].left_out == []
    full = entry(left_out=[{"count": 12, "reason": "all"}])
    assert spec_plan(write(tmp_path, [full])).stated_coverage[0].targets == 12


# ------------------------------------------------------------------ text view

SECTION = [
    "COVERAGE  stated in the spec. okasa did not measure it",
    "  step             counts   total  arrive  left out  reason",
    "  2.1 region mean  station     12      10         2  no region in the lookup table",
]


@pytest.mark.parametrize("view", [[], ["--brief"]])
def test_the_text_view_has_the_section_after_the_steps(spec: Path, view: list[str]) -> None:
    out = spec_plan(spec).text("brief" if view else "default")
    lines = out.splitlines()
    at = lines.index(SECTION[0])
    assert lines[at : at + 3] == SECTION
    steps = next(i for i, ln in enumerate(lines) if ln.lstrip().startswith("2.1  contract"))
    assert steps < at


def test_the_cli_shows_the_section(spec: Path, capsys: pytest.CaptureFixture[str]) -> None:
    for flags in ([], ["--brief"]):
        assert main(["show", str(spec), *flags]) == 0
        assert "\n".join(SECTION) in capsys.readouterr().out


def test_no_manifest_word_appears_in_the_section(spec: Path) -> None:
    out = spec_plan(spec).text()
    section = out[out.index("COVERAGE") :]
    for word in ("targets", "weight basis", "partial", "basis behind", "manifest"):
        assert word not in section.split("Concept:")[0]


def test_left_out_null_prints_a_question_mark_and_not_recorded(tmp_path: Path) -> None:
    out = spec_plan(write(tmp_path, [entry(left_out=None)])).text("brief")
    assert "  2.1 region mean  station     12       ?         ?  not recorded" in out
    absent = {k: v for k, v in ENTRY.items() if k != "left_out"}
    assert "not recorded" in spec_plan(write(tmp_path, [absent])).text("brief")


def test_none_left_out_prints_zero(tmp_path: Path) -> None:
    out = spec_plan(write(tmp_path, [entry(left_out=[])])).text("brief")
    assert "  2.1 region mean  station     12      12         0  none" in out


def test_several_reasons_print_one_row_each(tmp_path: Path) -> None:
    left = [
        {"count": 1, "reason": "a buoy at sea"},
        {"count": 1, "reason": "opened this year"},
    ]
    out = spec_plan(write(tmp_path, [entry(left_out=left)])).text("brief")
    rows = out.splitlines()
    head = next(i for i, ln in enumerate(rows) if ln.startswith("  2.1 region mean"))
    assert "a buoy at sea (1)" in rows[head + 1]
    assert "opened this year (1)" in rows[head + 2]
    assert rows[head].rstrip().endswith("2")


def test_two_entries_print_in_step_order(tmp_path: Path) -> None:
    first = entry(step="readings", dim="station", noun="readings", total=12, left_out=[])
    out = spec_plan(write(tmp_path, [ENTRY, first])).text("brief")
    assert out.index("1.1 mean July") < out.index("2.1 region mean", out.index("COVERAGE"))


def test_a_long_reason_wraps_at_the_width(tmp_path: Path) -> None:
    long = entry(left_out=[{"count": 2, "reason": "no region in the lookup table " * 4}])
    lines = spec_plan(write(tmp_path, [long])).text("brief", width=70).splitlines()
    at = lines.index(SECTION[0])
    assert all(len(ln) <= 78 for ln in lines[at : at + 8])


# ------------------------------------------------------------------ methods

SENTENCE = (
    "The spec states that 2 of the 12 stations are left out at the region mean, "
    "for the reason “no region in the lookup table”. okasa did not measure this."
)


def test_the_methods_paragraph_states_it(spec: Path) -> None:
    assert SENTENCE in methods_paragraph(spec_plan(spec))


def test_the_methods_paragraph_for_several_reasons_none_and_not_recorded(tmp_path: Path) -> None:
    left = [{"count": 1, "reason": "a buoy"}, {"count": 1, "reason": "new"}]
    many = methods_paragraph(spec_plan(write(tmp_path, [entry(left_out=left)])))
    assert (
        "2 of the 12 stations are left out at the region mean: 1 for the reason “a buoy” " in many
    )
    assert "and 1 for the reason “new”. okasa did not measure this." in many
    none = methods_paragraph(spec_plan(write(tmp_path, [entry(left_out=[])])))
    assert "none of the 12 stations is left out at the region mean" in none
    unknown = methods_paragraph(spec_plan(write(tmp_path, [entry(left_out=None)])))
    assert "does not state how many of the 12 stations are left out" in unknown
    assert "okasa did not measure" not in unknown


def test_the_methods_command_prints_it(spec: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["methods", str(spec)]) == 0
    assert SENTENCE in capsys.readouterr().out


def test_no_manifest_word_in_the_methods_paragraph(spec: Path) -> None:
    text = methods_paragraph(spec_plan(spec))
    for word in ("targets", "weight basis", "partial", "basis behind", "manifest"):
        assert word not in text


# ------------------------------------------------------------------ one line on other figures

LINE = "2 of 12 stations left out at 2.1: no region in the lookup table."


@pytest.mark.parametrize("layout", ["lanes", "graph", "notation"])
def test_other_figures_print_one_line_under_the_title(spec: Path, layout: str) -> None:
    flow = okasa.load(spec)
    assert isinstance(flow, okasa.Flow)
    svg = flow.to_svg(None, layout)
    text = svg if isinstance(svg, str) else svg.decode()
    assert "Coverage:" in text and "left out at 2.1" in text, layout


def test_the_line_is_the_one_the_notice_prints(spec: Path) -> None:
    from okasa.provenance import coverage as cov

    assert cov.notice_line(spec_plan(spec)) == LINE


def test_a_flow_held_in_memory_prints_the_line_too(tmp_path: Path) -> None:
    from okasa.scene.parts import plan_coverage

    flow = okasa.Flow.from_spec(okasa.spec.io.from_dict(copy.deepcopy(SPEC)))  # type: ignore[attr-defined]
    assert plan_coverage(flow.model()) == LINE


def test_not_recorded_and_none_left_out_notices(tmp_path: Path) -> None:
    from okasa.provenance import coverage as cov

    unknown = cov.notice_line(spec_plan(write(tmp_path, [entry(left_out=None)])))
    assert unknown == "Stations left out at 2.1: not recorded."
    assert cov.notice_line(spec_plan(write(tmp_path, [entry(left_out=[])]))) is None


def test_a_figure_without_stated_coverage_prints_no_line(tmp_path: Path) -> None:
    flow = okasa.load(write(tmp_path, None))
    assert isinstance(flow, okasa.Flow)
    svg = flow.to_svg(None, "lanes")
    assert "Coverage:" not in (svg if isinstance(svg, str) else svg.decode())
