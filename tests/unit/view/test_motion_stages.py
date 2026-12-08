"""Trace motion as stages: no order the run did not take. Synthetic and example specs."""

from __future__ import annotations

from typing import Any

from okasa.semantics import SemanticModel, Track, VariantSetModel, resolve
from okasa.spec import FlowSpec, from_dict
from okasa.view import build_view

from .conftest import EXAMPLES, load_example


def _models(name: str) -> list[SemanticModel]:
    model = load_example(name).model()
    if isinstance(model, VariantSetModel):
        return [v.model for v in model.variants]
    assert isinstance(model, SemanticModel)
    return [model]


def _ids(track: Track) -> list[list[str]]:
    return [[s.node for s in stage] for stage in track.stages]


def _model(raw: dict[str, Any]) -> SemanticModel:
    spec = from_dict({"schema_version": "0.3", "id": "t", "title": "Stages (synthetic)", **raw})
    assert isinstance(spec, FlowSpec)
    return resolve(spec)


def _direct(model: SemanticModel, track: Track) -> set[tuple[str, str]]:
    """The node pairs joined by one link of the track."""
    out: set[tuple[str, str]] = set()
    for k in track.links:
        link = model.link(k)
        a, b = model.row(link.source).node, model.edge(link.edge).target
        if a != b:
            out.add((a, b))
    return out


def _paths(direct: set[tuple[str, str]]) -> set[tuple[str, str]]:
    """Every pair (a, b) with a path from a to b along the links of the track."""
    reach = set(direct)
    while True:
        more = {(a, d) for a, b in reach for c, d in direct if b == c} - reach
        if not more:
            return reach
        reach |= more


TWO_BRANCHES: dict[str, Any] = {
    "nodes": [
        {"id": "s", "dims": ["a"]},
        {"id": "f1", "kind": "op", "inputs": ["s"]},
        {"id": "x1", "inputs": ["f1"]},
        {"id": "f2", "kind": "op", "inputs": ["s"]},
        {"id": "x2", "inputs": ["f2"]},
        {"id": "f3", "kind": "op", "inputs": ["x2"]},
        {"id": "x3", "inputs": ["f3"]},
        {"id": "g", "kind": "op", "inputs": ["x1", "x3"]},
        {"id": "out", "inputs": ["g"]},
    ]
}


def test_parallel_branches_move_in_the_same_stages_and_the_join_waits_for_both() -> None:
    stages = _ids(_model(TWO_BRANCHES).track("dim:a"))
    assert stages == [["s"], ["f1", "f2"], ["x1", "x2"], ["f3"], ["x3"], ["g"], ["out"]]


def test_a_one_of_group_is_one_stop_and_names_the_chosen_member() -> None:
    raw: dict[str, Any] = {
        "nodes": [
            {"id": "s", "dims": ["a"]},
            {"id": "m1", "kind": "op", "inputs": ["s"]},
            {"id": "m2", "kind": "op", "inputs": ["s"]},
            {"id": "m3", "kind": "op", "inputs": ["s"]},
            {"id": "end", "inputs": ["m1", "m2", "m3"]},
        ],
        "groups": [
            {"id": "pick", "kind": "one_of", "members": ["m1", "m2", "m3"], "default": "m2"}
        ],
    }
    track = _model(raw).track("dim:a")
    assert _ids(track) == [["s"], ["m2"], ["end"]]
    stop = track.stages[1][0]
    assert (stop.group, stop.members, stop.chosen) == ("pick", ("m1", "m2", "m3"), "m2")
    raw["groups"][0].pop("default")
    stop = _model(raw).track("dim:a").stages[1][0]
    assert (stop.node, stop.chosen) == ("m1", None)


def test_an_each_of_group_is_parallel_stops_of_one_stage() -> None:
    raw: dict[str, Any] = {
        "nodes": [
            {"id": "s", "dims": ["a"]},
            {"id": "m1", "kind": "op", "inputs": ["s"]},
            {"id": "m2", "kind": "op", "inputs": ["s"]},
        ],
        "groups": [{"id": "all", "kind": "each_of", "members": ["m1", "m2"]}],
    }
    stages = _ids(_model(raw).track("dim:a"))
    assert stages[1] == ["m1", "m2"]


def test_the_first_stage_of_a_track_holds_its_starts() -> None:
    track = _models("towns")[0].track("dim:town")
    assert set(_ids(track)[0]) == {"temperature", "population", "membership"}
    assert all(s.kind == "start" and not s.links for s in track.stages[0])
    assert [s.kind for s in track.stages[1]] == ["pass", "contract"]
    assert not any(s.group for st in track.stages for s in st)


def test_every_example_track_is_a_valid_sequence_of_stages() -> None:
    seen = 0
    for name in EXAMPLES:
        for model in _models(name):
            for track in model.tracks:
                where = f"{name} {track.id}"
                direct = _direct(model, track)
                paths = _paths(direct)
                stage_of: dict[str, int] = {}
                for i, stage in enumerate(track.stages):
                    assert stage, where
                    for stop in stage:
                        if stop.group:
                            assert stop.node in stop.members and len(stop.members) >= 2, where
                        for n in stop.members or (stop.node,):
                            assert n not in stage_of, f"{where}: {n} appears twice"
                            stage_of[n] = i
                    nodes = {n for s in stage for n in (s.members or (s.node,))}
                    # Stops shown together have no path between them: the stage orders nothing.
                    assert not any(a in nodes and b in nodes for a, b in paths), where
                # Every node of the track appears once, a group for its members.
                assert set(stage_of) == set(track.nodes), where
                # A node never appears before a node that feeds it, and it waits for all of them.
                for a, b in paths:
                    assert stage_of[a] < stage_of[b], f"{where}: {b} before {a}"
                for i, stage in enumerate(track.stages):
                    for stop in stage:
                        own = set(stop.members or (stop.node,))
                        feeders = {stage_of[a] for a, c in direct if c in own and a not in own}
                        assert (i == 0) == (not feeders), where
                        if feeders:
                            assert i == max(feeders) + 1, where
                # A one_of member is not a stop of its own.
                grouped = {m for st in track.stages for s in st for m in s.members}
                singles = {s.node for st in track.stages for s in st if not s.group}
                assert not grouped & singles, where
                seen += 1
    assert seen >= 15


def test_the_payload_carries_the_stages_and_the_group_of_a_stop() -> None:
    raw: dict[str, Any] = {
        "nodes": [
            {"id": "s", "dims": ["a"]},
            {"id": "m1", "kind": "op", "inputs": ["s"]},
            {"id": "m2", "kind": "op", "inputs": ["s"]},
            {"id": "end", "inputs": ["m1", "m2"]},
        ],
        "groups": [{"id": "pick", "kind": "one_of", "members": ["m1", "m2"]}],
    }
    payload = build_view(_model(raw))
    track = next(t for t in payload.tracks if t.id == "dim:a")
    assert [s.node for s in track.motion[0]] == ["s"]
    group = next(s for st in track.motion for s in st if s.group == "pick")
    assert group.members == ["m1", "m2"]
    assert group.chosen is None
