"""Experimental surfaces warn once per process and never at import."""

from __future__ import annotations

import json
import warnings
from pathlib import Path

import pytest

import okasa
import okasa._experimental
from okasa._experimental import SURFACES, ExperimentalWarning
from okasa.adapters import detect_document, read
from okasa.adapters.cil_documents import claims, document_plan
from okasa.adapters.contracts import load_contract
from okasa.cli import main
from okasa.provenance import plan

ROOT = Path(__file__).resolve().parents[2]
DOCUMENT = ROOT / "tests/fixtures/cil_documents/draft/default.manifest.json"


@pytest.fixture(autouse=True)
def fresh(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(okasa._experimental, "_seen", set())
    load_contract.cache_clear()


def _experimental(caught: list[warnings.WarningMessage]) -> list[warnings.WarningMessage]:
    return [w for w in caught if issubclass(w.category, ExperimentalWarning)]


def test_documents_warn_once() -> None:
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        document_plan(DOCUMENT)
        document_plan(DOCUMENT)
        load_contract("cil_regionalization")
    found = _experimental(caught)
    assert len(found) == 1
    assert str(found[0].message) == SURFACES["documents"]


def test_reading_through_the_adapter_warns_once() -> None:
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        read(DOCUMENT, adapter="cil_regionalization")
        read(DOCUMENT, adapter="cil_regionalization")
    assert len(_experimental(caught)) == 1


def test_a_worked_example_warns_once() -> None:
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        okasa.load(ROOT / "examples/worked_quantiles/worked.yaml")
        okasa.load(ROOT / "examples/worked_quantiles/worked.yaml")
    found = _experimental(caught)
    assert len(found) == 1
    assert str(found[0].message) == SURFACES["worked-example"]


def test_probing_does_not_warn() -> None:
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        detect_document(DOCUMENT)
        claims(json.loads(DOCUMENT.read_text()))
    assert _experimental(caught) == []


def test_a_config_plan_does_not_warn() -> None:
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        plan(
            ROOT / "tests/fixtures/adapters/cil_regionalization/config.synthetic.toml",
            adapter="cil_regionalization",
        )
    assert _experimental(caught) == []


def test_the_cli_prints_one_line(capsys: pytest.CaptureFixture[str]) -> None:
    with warnings.catch_warnings():
        warnings.simplefilter("always")
        assert main(["schema", "--kind", "cil-manifest"]) == 0
    out, err = capsys.readouterr()
    assert err.count("okasa: experimental: ") == 1
    assert json.loads(out)["title"]


def test_every_surface_is_documented() -> None:
    page = (ROOT / "docs/reference/stability.md").read_text()
    assert "run documents" in page.lower()
    assert "worked-example" in page
    assert "rupestre" in page
    assert set(SURFACES) == {"documents", "worked-example", "rupestre"}
