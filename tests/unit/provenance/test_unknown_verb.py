"""An unknown transform prints ``?``. A stated transform keeps its verb on an unknown input."""

from __future__ import annotations

import json
from typing import Any

from okasa.flow import Flow
from okasa.provenance.build import concept_plan
from okasa.provenance.text import render_text
from okasa.spec.io import from_dict


def _plan() -> Any:
    spec = {
        "schema_version": "0.6",
        "kind": "flow",
        "id": "unknown",
        "title": "A step nobody described (synthetic)",
        "dimensions": {
            "city": {"size": 3},
            "day": {"size": 365, "role": "time"},
            "month": {"size": 12, "role": "time"},
        },
        "nodes": [
            {"id": "daily", "kind": "data", "symbol": "T", "dims": ["city", "day"]},
            {"id": "clean", "kind": "op", "label": "clean", "transform": {"unknown": True}},
            {"id": "cleaned", "kind": "data", "symbol": "C"},
            {
                "id": "monthly_mean",
                "kind": "op",
                "label": "monthly mean",
                "transform": {"contract": {"day": "month"}},
            },
            {"id": "monthly", "kind": "data", "symbol": "M", "dims": ["city", "month"]},
        ],
        "edges": [
            {"source": "daily", "target": "clean"},
            {"source": "clean", "target": "cleaned"},
            {"source": "cleaned", "target": "monthly_mean"},
            {"source": "monthly_mean", "target": "monthly"},
        ],
    }
    return concept_plan(Flow.from_spec(from_dict(spec)).model())


def test_plan_json_gives_the_unknown_step_the_verb_question_mark() -> None:
    steps = {s["id"]: s["op"] for s in json.loads(_plan().to_json())["steps"]}
    assert steps["clean"] == "?"
    assert steps["monthly_mean"] == "contract"


def test_the_text_view_prints_both_verbs() -> None:
    lines = [ln.split() for ln in render_text(_plan()).splitlines()]
    verbs = {ln[0]: ln[1] for ln in lines if ln and ln[0] in ("2.1", "2.2")}
    assert verbs == {"2.1": "?", "2.2": "contract"}
