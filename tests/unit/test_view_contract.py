"""The view payload contract: models, exported schemas and the committed fixtures."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from okasa.view import PAYLOAD_VERSION, SHAPES, ViewPayload, view_schema
from okasa.view.payload import Shape, view_state_schema

ROOT = Path(__file__).resolve().parents[2]
SAMPLE = ROOT / "tests" / "fixtures" / "view-0.3" / "synthetic_plan.payload.json"
SAMPLE_02 = ROOT / "tests" / "fixtures" / "view" / "sample.payload.json"
SCHEMA = ROOT / "docs" / "schemas" / "view-payload.schema.json"
STATE_SCHEMA = ROOT / "docs" / "schemas" / "view-state.schema.json"


def _read(path: Path) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return data


def test_sample_fixture_is_a_valid_payload() -> None:
    payload = ViewPayload.model_validate(_read(SAMPLE))
    assert payload.payload_version == PAYLOAD_VERSION == "0.3"
    assert {n.shape for n in payload.nodes} >= {"pill", "card"}


def test_sample_fixture_round_trips() -> None:
    data = _read(SAMPLE)
    assert ViewPayload.model_validate(data).model_dump(mode="json") == data


def test_exported_schema_is_current() -> None:
    """Regenerate with: uv run okasa schema --kind view -o docs/schemas/view-payload.schema.json"""
    assert json.loads(SCHEMA.read_text(encoding="utf-8")) == view_schema()


def test_exported_state_schema_is_current() -> None:
    """Regenerate with the JSON of ``okasa.view.payload.view_state_schema()``, indented by 2."""
    assert json.loads(STATE_SCHEMA.read_text(encoding="utf-8")) == view_state_schema()
    assert STATE_SCHEMA.read_text(encoding="utf-8").endswith("}\n")


def test_shapes_constant_matches_the_literal() -> None:
    assert Shape.__args__ == SHAPES  # type: ignore[attr-defined]


def test_unknown_keys_are_rejected() -> None:
    data = _read(SAMPLE)
    data["nodes"][0]["colour"] = "red"
    with pytest.raises(ValidationError):
        ViewPayload.model_validate(data)


def test_other_versions_are_rejected() -> None:
    data = _read(SAMPLE)
    data["payload_version"] = "0.2"
    with pytest.raises(ValidationError, match="payload_version"):
        ViewPayload.model_validate(data)
    with pytest.raises(ValidationError, match="'0.3'"):
        ViewPayload.model_validate(_read(SAMPLE_02))  # the v0.2 sample stays a 0.2 payload


def test_references_inside_the_sample_resolve() -> None:
    payload = ViewPayload.model_validate(_read(SAMPLE))
    node_ids = {n.id for n in payload.nodes}
    group_ids = {g.id for g in payload.groups}
    for edge in payload.edges:
        assert edge.source in node_ids and edge.target in node_ids
    for group in payload.groups:
        assert set(group.members) <= node_ids | group_ids
        assert group.parent is None or group.parent in group_ids
    for node in payload.nodes:
        assert node.parent is None or node.parent in group_ids
        for art in (node.glyph, node.block, node.notation):
            if art is not None:
                assert set(art.assets.values()) <= set(payload.assets)
