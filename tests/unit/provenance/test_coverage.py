"""The coverage of a plan read from a document: the facts, the text view and the words."""

from __future__ import annotations

import copy
import json
import re
from pathlib import Path
from typing import Any

import pytest

from okasa.adapters.cil_documents import document_plan
from okasa.provenance import PlanDocument
from okasa.provenance import coverage as cov

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "cil_documents" / "draft"
TIME = "2026-01-01T00:00:00Z"
STATEMENT = (
    "A year whose row is there but holds no value drops out of that draw's mean, "
    "and nothing records it."
)

LOSS_TEXT = """COVERAGE  per target, weight basis pop_raw, from the manifest
  targets       33  30 arrive
  left out       3  at 2.6 apply weights
    no data      2
    no weight    1
  partial        2  smallest share 0.62
  basis behind      at least 0.8915 of pop_raw lies behind the statistics
  per year          not recorded. A year whose row is there but holds no value drops
                    out of that draw's mean, and nothing records it."""

FULL_TEXT = """COVERAGE  per target, weight basis pop_raw, from the manifest
  targets       33  33 arrive
  left out       0  no data 0, no weight 0
  partial        0
  basis behind      1 of pop_raw lies behind the statistics
  per year          not recorded. A year whose row is there but holds no value drops
                    out of that draw's mean, and nothing records it."""

YEAR = """  per year          not recorded. A year whose row is there but holds no value drops
                    out of that draw's mean, and nothing records it."""


def manifest(name: str = "default.manifest.json") -> dict[str, Any]:
    data: dict[str, Any] = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
    return copy.deepcopy(data)


def make(tmp_path: Path, data: dict[str, Any]) -> PlanDocument:
    path = tmp_path / "doc.manifest.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return document_plan(path, run_time=TIME)


def full_data() -> dict[str, Any]:
    data = manifest()
    tc = data["target_coverage"]
    for item in tc["left_out"]:
        item["count"] = 0
        item["ids"] = []
    tc["partial"] = {"count": 0}
    tc["basis_behind"] = 1
    return data


def unrecorded_data() -> dict[str, Any]:
    data = manifest()
    del data["target_coverage"]
    return data


def plan_of(name: str) -> PlanDocument:
    return document_plan(FIXTURES / name, run_time=TIME)


def section(plan: PlanDocument, width: int | None = 86) -> str:
    return "\n".join(cov.text_lines(plan, width))


# ------------------------------------------------------------------ the facts


def test_the_loss_case_is_read_from_the_plan_and_nothing_else() -> None:
    f = cov.facts(plan_of("default.manifest.json"))
    assert (f.state, f.basis, f.targets, f.lost, f.arrive) == ("measured", "pop_raw", 33, 3, 30)
    assert f.left_out == (("no data", 2), ("no weight", 1))
    assert (f.partial, f.smallest, f.behind, f.step) == (2, 0.62, 0.8915, "2.6")
    assert not f.full and f.caveat


def test_full_not_recorded_planned_no_weights_and_config_states(tmp_path: Path) -> None:
    assert cov.facts(make(tmp_path, full_data())).full
    assert cov.facts(make(tmp_path, unrecorded_data())).state == "not recorded"
    assert cov.facts(plan_of("default.dryrun.json")).state == "planned"
    assert cov.facts(plan_of("passthrough.manifest.json")).state == "no weights"
    config = plan_of("default.manifest.json").model_copy(update={"document": None, "source": None})
    assert cov.facts(config).state == "none"


def test_numbers_print_as_the_document_writes_them() -> None:
    assert cov.num(0.8915) == "0.8915"
    assert cov.num(1.0) == "1" and cov.num(1) == "1"
    assert cov.num(0.62) == "0.62"


# ------------------------------------------------------------------ the text view


def test_the_loss_section_matches_the_page() -> None:
    assert section(plan_of("default.manifest.json")) == LOSS_TEXT


def test_the_full_section_matches_the_page(tmp_path: Path) -> None:
    assert section(make(tmp_path, full_data())) == FULL_TEXT


def test_the_other_sections_match_the_page(tmp_path: Path) -> None:
    head = "COVERAGE  not recorded. The manifest holds no target coverage."
    assert section(make(tmp_path, unrecorded_data())) == f"{head}\n{YEAR}"
    head = "COVERAGE  the run applies no weights."
    assert section(plan_of("passthrough.manifest.json")) == f"{head}\n{YEAR}"
    head = "COVERAGE  planned: coverage is measured by the run."
    assert section(plan_of("default.dryrun.json")) == f"{head}\n{YEAR}"


def test_a_wide_view_keeps_one_line_per_row() -> None:
    lines = cov.text_lines(plan_of("default.manifest.json"), None)
    assert len(lines) == 8 and lines[-1].endswith("nothing records it.")


def test_the_section_sits_after_gaps_and_before_dims_and_prints_once() -> None:
    text = plan_of("default.manifest.json").text()
    assert text.index("DOCUMENT") < text.index("COVERAGE") < text.index("DIMS")
    assert text.count("Coverage per year") == 0
    assert text.count("per year") == 1
    assert "COVERAGE" in plan_of("default.manifest.json").text("brief")


def test_a_config_plan_prints_no_coverage_section() -> None:
    from okasa.provenance import plan
    from tests.unit.provenance.conftest import CIL, RUN_TIME

    config = plan(CIL, adapter="cil_regionalization", run_time=RUN_TIME)
    assert "COVERAGE" not in config.text()
    assert cov.text_lines(config) == []


def test_a_leaf_load_names_the_step_in_the_load_case() -> None:
    text = section(plan_of("stage_reduce.manifest.json"))
    assert "at 1.1 Leaves of an earlier job" in text


def test_no_target_id_is_printed(tmp_path: Path) -> None:
    plan = plan_of("default.manifest.json")
    everything = section(plan) + (cov.notice_line(plan) or "")
    everything += " ".join(k.text for k in cov.key_lines(plan))
    assert "SYN" not in everything
    assert not re.search(r"\b9[123]\b", everything)


def test_a_null_field_prints_not_recorded_and_never_0(tmp_path: Path) -> None:
    plan = plan_of("default.manifest.json")
    bare = plan.model_copy(
        update={
            "coverage": plan.coverage.model_copy(  # type: ignore[union-attr]
                update={"targets": None, "left_out": None, "partial": None, "basis_behind": None}
            )
        }
    )
    text = section(bare)
    assert "targets        ?  not recorded" in text
    assert "left out       ?  not recorded" in text
    assert "partial        ?  not recorded" in text
    assert "basis behind      not recorded" in text
    assert not cov.facts(bare).full


# ------------------------------------------------------------------ figure words


def test_the_key_lines_of_each_state(tmp_path: Path) -> None:
    loss = cov.key_lines(plan_of("default.manifest.json"))
    assert loss[0].lead == "Coverage:" and loss[0].bold and not loss[0].muted
    assert loss[0].text == (
        "30 of 33 targets arrive. 3 left out at 2.6. 2 rest on part of their pop_raw, "
        "smallest share 0.62. Basis behind the statistics: at least 0.8915 of pop_raw."
    )
    assert loss[1].text == f"Coverage per year: not recorded. {STATEMENT}"
    full = cov.key_lines(make(tmp_path, full_data()))[0]
    assert full.muted and not full.bold
    assert full.text == "33 of 33 targets arrive. Basis behind the statistics: 1 of pop_raw."
    unrecorded = cov.key_lines(make(tmp_path, unrecorded_data()))[0]
    assert unrecorded.text == "not recorded. The manifest holds no target coverage."
    assert cov.key_lines(plan_of("passthrough.manifest.json"))[0].text == (
        "the run applies no weights."
    )
    assert cov.key_lines(plan_of("default.dryrun.json"))[0].text == (
        "Planned: coverage is measured by the run."
    )


def test_a_partial_only_key_drops_the_left_out_sentence(tmp_path: Path) -> None:
    data = manifest()
    for item in data["target_coverage"]["left_out"]:
        item["count"] = 0
    text = cov.key_lines(make(tmp_path, data))[0].text
    assert text.startswith("33 of 33 targets arrive. 2 rest on part of their pop_raw")
    assert "left out" not in text


def test_the_stub_labels() -> None:
    plan = plan_of("default.manifest.json")
    assert cov.loss_label(plan) == ("3 of 33 targets left out", "no data 2 · no weight 1")
    assert cov.loss_label(plan, short=True) == (
        "targets left out",
        "3 of 33 · no data 2, no weight 1",
    )
    assert cov.partial_line(plan) == (
        "2 targets on part of pop_raw · smallest 0.62 · basis behind ≥ 0.8915"
    )
    assert cov.partial_line(plan, short=True) == (
        "2 on part of pop_raw · smallest 0.62 · basis behind ≥ 0.8915"
    )
    assert cov.stub_kind(plan) == "loss"


def test_the_notice_line_says_it_for_loss_and_is_silent_otherwise(tmp_path: Path) -> None:
    assert cov.notice_line(plan_of("default.manifest.json")) == (
        "3 of 33 targets left out at 2.6: no data 2, no weight 1. 2 rest on part of their "
        "pop_raw, smallest share 0.62. At least 0.8915 of pop_raw lies behind the statistics."
    )
    assert cov.notice_line(make(tmp_path, full_data())) is None
    assert cov.notice_line(make(tmp_path, unrecorded_data())) is None
    assert cov.notice_line(plan_of("passthrough.manifest.json")) is None
    assert cov.notice_line(plan_of("default.dryrun.json")) is None


@pytest.mark.parametrize("name", ["default.manifest.json", "stage_reduce.manifest.json"])
def test_the_words_of_every_view_come_from_the_same_numbers(name: str) -> None:
    plan = plan_of(name)
    assert plan.coverage is not None
    for number in ("33", "3", "2", "0.62", "0.8915"):
        assert number in section(plan)
        assert number in (cov.notice_line(plan) or "")


# ------------------------------------------------------------------ the methods paragraph

FIRST = "Coverage was measured per target against the weight basis pop_raw."
YEAR_PROSE = (
    "Coverage per year is not recorded: a year whose row is there but holds no value drops "
    "out of that draw's mean, and nothing records it."
)


def sentences(plan: PlanDocument) -> str | None:
    from okasa.provenance.docmethods import _coverage

    return _coverage(plan)


def test_the_methods_sentences_of_the_loss_case() -> None:
    assert sentences(plan_of("default.manifest.json")) == (
        f"{FIRST} Of 33 targets, 3 were left out at the operation “apply weights”: 2 for the "
        "reason “no data” and 1 for the reason “no weight”. A further 2 targets rest on part "
        "of their weight basis, and the smallest share is 0.62. At least 0.8915 of the weight "
        f"basis lies behind the statistics. {YEAR_PROSE}"
    )


def test_the_methods_sentences_of_the_other_cases(tmp_path: Path) -> None:
    assert sentences(make(tmp_path, full_data())) == (
        f"{FIRST} All 33 targets carry values, none rests on part of its weight basis, and "
        f"the whole basis lies behind the statistics. {YEAR_PROSE}"
    )
    assert sentences(make(tmp_path, unrecorded_data())) == (
        "The manifest of the run does not record target coverage, so this text cannot say "
        "which share of the targets or of their weight basis the statistics rest on. Coverage "
        "per year is not recorded either: a year whose row is there but holds no value drops "
        "out of that draw's mean, and nothing records it."
    )
    assert sentences(plan_of("passthrough.manifest.json")) == (
        "The run applies no weights, so no target is left out for a lack of weight or data."
    )
    assert sentences(plan_of("default.dryrun.json")) == (
        "Coverage is measured by the run. This plan was read from the dry run, before it."
    )


def test_a_load_case_names_the_input_and_a_config_plan_says_nothing() -> None:
    text = sentences(plan_of("stage_reduce.manifest.json")) or ""
    assert "were left out at the input “" in text
    config = plan_of("default.manifest.json").model_copy(update={"document": None, "source": None})
    assert sentences(config) is None


def test_the_paragraph_holds_the_sentences_once_and_every_number_is_in_the_plan(
    tmp_path: Path,
) -> None:
    from okasa.provenance import methods_paragraph

    plans = [plan_of(p.name) for p in sorted(FIXTURES.glob("*.json"))]
    plans += [make(tmp_path, full_data()), make(tmp_path, unrecorded_data())]
    for plan in plans:
        text = methods_paragraph(plan)
        found = sentences(plan)
        assert text.count(found or "\0") == (1 if found else 0)
        blob = plan.to_json()
        for number in re.findall(r"\d[\d,]*(?:\.\d+)?", found or ""):
            assert number.rstrip(",").replace(",", "") in blob, number
