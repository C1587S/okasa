"""Plan format 1 of okasa 1.0: one format, written always, any other refused."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from okasa.provenance.model import (
    PLAN_FORMAT,
    PLAN_FORMAT_VERSION,
    RESTAMP,
    PlanDocument,
    plan_schema,
)
from okasa.provenance.needs import find_plans, orphans
from okasa.provenance.stamp import find_plan, load_plan

ROOT = Path(__file__).resolve().parents[3]
PLANS = sorted(
    [
        *(ROOT / "examples").glob("*/plan.*.json"),
        *(ROOT / "tests/fixtures/adapters").glob("*/plan.*.json"),
    ]
)
DRAFT = ROOT / "tests" / "fixtures" / "cil_documents" / "draft"
SAMPLE = (
    ROOT / "tests" / "fixtures" / "adapters" / "cil_regionalization" / "plan.run.synthetic.json"
)


def _data() -> dict[str, object]:
    return json.loads(SAMPLE.read_text(encoding="utf-8"))


def test_the_constants() -> None:
    assert PLAN_FORMAT == "okasa.plan" and PLAN_FORMAT_VERSION == 1
    assert RESTAMP == "Outputs stamped by pre-1.0 development versions must be stamped again."


@pytest.mark.parametrize("path", PLANS, ids=lambda p: f"{p.parent.name}/{p.name}")
def test_every_committed_plan_is_format_1(path: Path) -> None:
    data = json.loads(path.read_text(encoding="utf-8"))
    assert (data["format"], data["format_version"]) == ("okasa.plan", 1)
    assert PlanDocument.from_json(path.read_text(encoding="utf-8")).to_json() == path.read_text(
        encoding="utf-8"
    )


def test_a_plan_read_from_a_document_and_an_annotated_plan_are_format_1() -> None:
    from okasa.adapters.cil_documents import document_plan

    plan = document_plan(DRAFT / "default.manifest.json", run_time="2026-01-01T00:00:00Z")
    assert json.loads(plan.to_json())["format_version"] == 1
    annotated = PlanDocument.from_json(SAMPLE.read_text(encoding="utf-8"))
    annotated.annotate(None, {"user.note": "a note"})
    assert json.loads(annotated.to_json())["format_version"] == 1


@pytest.mark.parametrize("version", [0, 2, 3, 4, True, "1", 1.0])
def test_another_version_is_refused_with_the_restamp_sentence(version: object) -> None:
    data = _data()
    data["format_version"] = version
    with pytest.raises(ValueError, match="must be stamped again") as caught:
        PlanDocument.model_validate(data)
    assert "not an okasa plan of format 1" in str(caught.value)


@pytest.mark.parametrize("fmt", ["other.plan", "okasa.plans", "plan"])
def test_another_format_is_refused(fmt: str) -> None:
    data = _data()
    data["format"] = fmt
    with pytest.raises(ValueError, match="not an okasa plan of format 1"):
        PlanDocument.model_validate(data)


def test_a_missing_complete_reads_as_not_stated() -> None:
    data = _data()
    data.pop("complete", None)
    data.pop("gaps", None)
    plan = PlanDocument.model_validate(data)
    assert plan.complete is None and plan.gaps == []


def test_a_plan_of_another_format_is_a_plan_not_read(tmp_path: Path) -> None:
    folder = tmp_path / "plans"
    folder.mkdir()
    data = _data()
    data["format"] = "earlier.plan"
    data["format_version"] = 4
    (folder / "old.json").write_text(json.dumps(data), encoding="utf-8")
    found = find_plans([folder])
    assert [(p.label, p.plan) for p in found.plans] == [("old.json", None)]
    assert RESTAMP in (found.plans[0].error or "")
    report = orphans(folder, found)
    assert [i.kind for i in report.incomplete] == ["not-read"]


def test_a_sidecar_of_another_format_is_refused_with_the_reason(tmp_path: Path) -> None:
    output = tmp_path / "statistics.csv"
    output.write_text("a\n1\n", encoding="utf-8")
    data = _data()
    data["format"] = "earlier.plan"
    (tmp_path / "statistics.csv.plan.json").write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match="must be stamped again"):
        find_plan(output)


def test_a_file_with_no_plan_names_the_restamp_sentence(tmp_path: Path) -> None:
    output = tmp_path / "plain.csv"
    output.write_text("a\n1\n", encoding="utf-8")
    with pytest.raises(ValueError, match="must be stamped again"):
        load_plan(output)


def test_the_schema_is_frozen_with_its_id() -> None:
    schema = plan_schema()
    assert schema["$id"] == "urn:x-okasa:plan:1" and schema["title"] == "Okasa plan"
    assert schema["required"][:2] == ["format", "format_version"]
    assert schema["properties"]["format_version"]["const"] == 1


def test_show_on_a_plan_of_another_format_prints_the_sentence(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from okasa.cli import main

    data = _data()
    data["format"] = "earlier.plan"
    data["format_version"] = 3
    path = tmp_path / "plan.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    assert main(["show", str(path)]) != 0
    err = capsys.readouterr().err
    assert "not an okasa plan of format 1" in err and RESTAMP in err
    assert "pydantic" not in err and "validation error" not in err


def test_a_refused_sidecar_says_only_the_sentence(tmp_path: Path) -> None:
    output = tmp_path / "statistics.csv"
    output.write_text("a\n1\n", encoding="utf-8")
    data = _data()
    data["format_version"] = 2
    (tmp_path / "statistics.csv.plan.json").write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError) as caught:
        find_plan(output)
    assert str(caught.value) == (
        f"not an okasa plan of format 1: format 'okasa.plan', format_version 2. {RESTAMP}"
    )
