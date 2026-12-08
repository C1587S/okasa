"""View state 0.3: migration of 0.2, limits, the state the viewer sends, layout hints."""

from __future__ import annotations

import json
from typing import Any

import pytest
from pydantic import ValidationError

import okasa as dt
from okasa.semantics.model import SemanticModel
from okasa.semantics.resolve import resolve
from okasa.spec.io import from_dict, to_dict
from okasa.spec.models import FlowSpec
from okasa.view import ViewState, build_view
from okasa.view.payload import MAX_NOTE, MAX_NOTES, MAX_TRACKS

from .conftest import load_example

#: Exactly what the canvas sends to the widget and writes into a page (frontend part A).
FROM_THE_VIEWER: dict[str, Any] = {
    "version": "0.3",
    "collapsed": ["s1"],
    "arrange": "force",
    "direction": "TB",
    "face": "card",
    "theme": "paper",
    "selected": "apply",
    "viewport": None,
    "hidden": ["apply_ratio"],
    "force": {"seed": 7, "charge": -300, "link": 120, "collide": 1, "frozen": True},
    "positions": {"wts": [420, 80], "s1": [10.5, -3]},
    "tracks": ["dim:GID_1", "dim:hierid"],
    "marks": {"apply": "m1", "out": "m4"},
    "notes": {"apply": "Synthetic note.", "wts->apply:weights": "On an edge."},
    "icons": "geometric",
    "detail": "minimal",
}


def test_v02_migrates() -> None:
    old = {"trace": "GID_1", "theme": "light", "face_style": "compact", "selected": "a", "zzz": 1}
    state = ViewState.model_validate(old)
    assert state.version == "0.3"
    assert (state.tracks, state.theme, state.face, state.selected) == (
        ["dim:GID_1"],
        "paper",
        "compact",
        "a",
    )
    dumped = state.model_dump(exclude_none=True)
    assert "trace" not in dumped and "face_style" not in dumped and "zzz" not in dumped
    keep = ViewState.model_validate({"trace": "x", "tracks": ["var:weight"]})
    assert keep.tracks == ["var:weight"]  # tracks win over the old trace
    assert ViewState.model_validate({}).version == "0.3"


def test_a_03_state_with_an_unknown_key_is_an_error() -> None:
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        ViewState.model_validate({"version": "0.3", "trace": "GID_1"})
    with pytest.raises(ValidationError, match="view state version '0.4' is not supported"):
        ViewState.model_validate({"version": "0.4"})
    assert ViewState.model_validate({"version": "0.3", "theme": "light"}).theme == "paper"


def test_the_state_the_viewer_sends_validates() -> None:
    state = ViewState.model_validate(FROM_THE_VIEWER)
    assert state.viewport is None and state.positions == {"wts": (420, 80), "s1": (10.5, -3)}
    again = ViewState.model_validate(state.model_dump(mode="json"))
    assert again == state
    json.dumps(state.model_dump(mode="json"))


def test_limits() -> None:
    ViewState.model_validate({"tracks": [f"dim:{i}" for i in range(MAX_TRACKS)]})
    with pytest.raises(ValidationError, match="at most 4 items"):
        ViewState.model_validate({"tracks": [f"dim:{i}" for i in range(MAX_TRACKS + 1)]})
    ViewState.model_validate({"notes": {"a": "x" * MAX_NOTE}})
    with pytest.raises(ValidationError, match="1001 characters, at most 1000 are allowed"):
        ViewState.model_validate({"notes": {"a": "x" * (MAX_NOTE + 1)}})
    ViewState.model_validate({"notes": {f"n{i}": "x" for i in range(MAX_NOTES)}})
    with pytest.raises(ValidationError, match="501 notes, at most 500 are allowed"):
        ViewState.model_validate({"notes": {f"n{i}": "x" for i in range(MAX_NOTES + 1)}})
    with pytest.raises(ValidationError, match="not at a finite point"):
        ViewState.model_validate({"positions": {"a": [float("inf"), 0]}})


def test_marks_are_names() -> None:
    marks = {f"n{i}": f"m{i}" for i in range(1, 5)}
    assert ViewState.model_validate({"marks": marks}).marks == marks
    for bad in ("red", "#FF0000", "m5", "M1"):
        with pytest.raises(ValidationError, match="m1"):
            ViewState.model_validate({"marks": {"a": bad}})


def test_the_payload_carries_the_viewer_state() -> None:
    doc = load_example("orders.variants")
    model = doc.model()
    group = build_view(model).groups[0].id  # a collapsed group, pinned under its id
    node = "total_first/hot_days"
    sent = {
        **FROM_THE_VIEWER,
        "collapsed": [group],
        "selected": node,
        "hidden": [],
        "positions": {node: [420, 80], group: [1, 2]},
        "tracks": ["dim:model", "dim:year"],
        "marks": {node: "m1"},
        "notes": {node: "Synthetic note."},
    }
    payload = build_view(model, state=sent, themes=["paper"])
    assert payload.state.tracks == ["dim:model", "dim:year"]
    assert payload.state.positions == {node: (420, 80), group: (1, 2)}
    assert payload.state.theme == "paper"
    assert build_view(model, state=sent, theme="dark", themes=[]).state.theme is None  # not carried
    if not payload.packs:
        assert payload.state.icons is None  # no pack is carried without okasa.icons
    with pytest.raises(ValueError, match="state.positions: 'ghost' is not a node or group id"):
        build_view(model, state={**sent, "positions": {"ghost": [0, 0]}})


# ------------------------------------------------------------------ layout hints


def model_with_hints(hints: dict[str, Any]) -> SemanticModel:
    """A small flow whose spec holds ``layout_hints``. ``resolve`` never reads them."""
    flow = dt.Flow("Hints (synthetic)", id="hints")
    a = flow.data("a", dims=["x"])
    flow.op("f", [a], reduce="x", symbol="f", id="f")
    flow.each_of("Group", ["a", "f"], id="g")
    raw = {**to_dict(flow.spec), "schema_version": "0.3", "layout_hints": hints}
    spec = from_dict(raw)
    assert isinstance(spec, FlowSpec)
    return resolve(spec)


def test_hints_open_state() -> None:
    hints = {
        "arrange": "force",
        "direction": "TB",
        "force": {"seed": 7, "charge": -300},
        "positions": {"a": [420, 80], "f": [700, 300]},
    }
    state = build_view(model_with_hints(hints)).state
    assert (state.arrange, state.direction) == ("force", "TB")
    assert state.force is not None and (state.force.seed, state.force.charge) == (7, -300)
    assert state.positions == {"a": (420, 80), "f": (700, 300)}
    over = build_view(model_with_hints(hints), state={"arrange": "radial", "selected": "f"}).state
    assert (over.arrange, over.direction, over.selected) == ("radial", "TB", "f")
    assert build_view(model_with_hints({})).state.arrange is None


def test_hints_from_a_state_keep_node_ids_only() -> None:
    state = ViewState.model_validate(FROM_THE_VIEWER)
    hints = state.to_layout_hints(["wts", "apply"])
    assert hints.positions == {"wts": (420, 80)}  # the pinned group s1 is dropped
    assert (hints.arrange, hints.direction) == ("force", "TB")
    assert hints.force is not None and hints.force.seed == 7 and hints.force.frozen is True
    assert ViewState().to_layout_hints([]).positions == {}
