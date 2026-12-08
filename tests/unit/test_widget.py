"""The optional notebook widget: traits, payload, selection, state and the bundle."""

from __future__ import annotations

import json

import pytest

import okasa as dt
from okasa.view.art import bake
from okasa.view.html import BUNDLE_PAYLOAD_VERSION, page_payload

pytest.importorskip("anywidget")


def test_widget_holds_the_view_payload(aggregation: dt.Flow) -> None:
    widget = aggregation.widget()
    # The widget carries the payload in the version the committed bundle reads.
    assert widget.payload == page_payload(aggregation.view_payload())
    assert widget.payload["payload_version"] == BUNDLE_PAYLOAD_VERSION
    assert {n["id"] for n in widget.payload["nodes"]} == {n.id for n in aggregation.model().nodes}
    json.dumps(widget.payload)  # plain data only
    synced = {name for name, trait in widget.traits(sync=True).items() if not name.startswith("_")}
    assert {"payload", "selected", "view_state"} <= synced
    assert "svg" not in synced


def test_a_named_layout_adds_its_figure_to_the_widget(aggregation: dt.Flow) -> None:
    assert aggregation.widget().payload["figure"] is None
    payload = aggregation.view_payload("lanes", figure=True)  # payload 0.3
    assert payload["figure_layout"] == "lanes"
    paper = payload["figure"]["assets"]["paper"]
    assert payload["assets"][paper] == bake(aggregation.to_svg(layout="lanes"))
    # The widget carries that payload in the version the committed bundle reads.
    assert aggregation.widget("lanes").payload == page_payload(payload)


def test_widget_options_are_those_of_to_html(aggregation: dt.Flow) -> None:
    payload = aggregation.view_payload("compute", figure=True, theme="dark")  # payload 0.3
    options = payload["options"]
    assert (options["face"], options["direction"], options["theme"]) == (
        "compact",
        "LR",
        "dark",
    )
    assert aggregation.widget(layout="compute", theme="dark").payload == page_payload(payload)


def test_selection_is_readable_and_settable_from_python(aggregation: dt.Flow) -> None:
    widget = aggregation.widget()
    assert widget.selected is None and widget.node is None and widget.selection is None
    widget.selected = "apply"
    assert widget.node is not None and widget.node["symbol"] == "Σ"
    assert widget.selection == "node"
    widget.selected = "s1"
    assert widget.node is None and widget.selection == "group"
    widget.selected = "leaves->apply"
    assert widget.selection == "edge"
    widget.selected = "no such node"
    assert widget.node is None and widget.selection is None
    widget.selected = None
    assert widget.selected is None


def test_view_state_round_trips(aggregation: dt.Flow) -> None:
    widget = aggregation.widget()
    assert widget.view_state == {}
    state = {
        "collapsed": ["s1"],
        "selected": "apply",
        "viewport": {"x": 1.0, "y": 2.0, "zoom": 0.5},
    }
    seen: list[dict] = []
    widget.observe(lambda change: seen.append(change["new"]), names="view_state")
    widget.view_state = state  # what the viewer does when the reader changes the view
    assert seen == [state] and widget.view_state == state


def test_two_widgets_do_not_share_state(aggregation: dt.Flow, variants: dt.VariantSet) -> None:
    first, second = aggregation.widget(), aggregation.widget()
    first.selected = "apply"
    first.view_state = {"collapsed": ["s1"]}
    assert second.selected is None and second.view_state == {}
    other = variants.widget()
    assert other.payload["kind"] == "variants" and first.payload["kind"] == "flow"


def test_widget_carries_the_built_viewer(aggregation: dt.Flow) -> None:
    from okasa.view.html import _load_bundle

    script, style = _load_bundle()
    widget = aggregation.widget()
    assert widget._esm == script and widget._css == style
    assert "export" in script


def test_missing_bundle_is_a_clear_error(aggregation: dt.Flow, monkeypatch) -> None:
    from okasa.view.html import ViewerNotBuilt

    def fail() -> tuple[str, str]:
        raise ViewerNotBuilt("the interactive viewer is not built. Run `make frontend`")

    monkeypatch.setattr("okasa.widget._load_bundle", fail)
    with pytest.raises(ViewerNotBuilt, match="make frontend"):
        aggregation.widget()


#: What the viewer sends after a reader moved two nodes, opened two tracks, marked and noted.
SENT = {
    "version": "0.3",
    "collapsed": [],
    "arrange": "force",
    "direction": "LR",
    "theme": "paper",
    "selected": "apply",
    "viewport": {"x": 10, "y": 20, "zoom": 0.8},
    "force": {"seed": 3, "charge": -500, "link": 120, "collide": 1, "frozen": True},
    "positions": {"leaves": [420, 80], "apply": [700.5, 300], "s1": [5, 5]},
    "tracks": ["dim:gid_1", "dim:hierid"],
    "marks": {"apply": "m1", "out": "m4"},
    "notes": {"apply": "Synthetic note.", "leaves->apply": "On an edge."},
}


def test_readback(aggregation: dt.Flow) -> None:
    widget = aggregation.widget()
    assert (widget.tracks, widget.positions, widget.marks, widget.notes) == ([], {}, {}, {})
    assert widget.layout_hints().positions == {} and widget.layout_hints().arrange is None
    widget.selected = "apply"
    widget.view_state = SENT  # what the viewer does
    assert widget.tracks == ["dim:gid_1", "dim:hierid"]
    assert widget.positions == {"leaves": (420.0, 80.0), "apply": (700.5, 300.0), "s1": (5.0, 5.0)}
    assert widget.marks == {"apply": "m1", "out": "m4"}
    assert widget.notes == {"apply": "Synthetic note.", "leaves->apply": "On an edge."}
    hints = widget.layout_hints()
    assert hints.positions == {"apply": (700.5, 300.0), "leaves": (420.0, 80.0)}  # nodes only
    assert (hints.arrange, hints.direction) == ("force", "LR")
    assert hints.force is not None and (hints.force.seed, hints.force.frozen) == (3, True)
    widget.track("dim:year")
    assert widget.tracks == ["dim:year"]
    state = widget.view_state
    assert state["positions"] == {
        "leaves": [420.0, 80.0],
        "apply": [700.5, 300.0],
        "s1": [5.0, 5.0],
    }
    assert state["marks"] == SENT["marks"] and state["notes"] == SENT["notes"]
    assert state["selected"] == "apply" and state["version"] == "0.3"
    widget.track()
    assert widget.tracks == [] and widget.view_state["tracks"] == []


def test_track_sends_the_state_to_the_viewer(aggregation: dt.Flow) -> None:
    widget = aggregation.widget()
    seen: list[dict] = []
    widget.observe(lambda change: seen.append(change["new"]), names="view_state")
    widget.track("dim:hierid", "dim:gid_1", "dim:hierid")
    assert len(seen) == 1 and seen[0]["tracks"] == ["dim:hierid", "dim:gid_1"]
    widget.selected = "out"
    widget.track("dim:year")
    assert seen[-1]["selected"] == "out", "the viewer keeps the selection of Python"


def test_track_checks_ids(aggregation: dt.Flow) -> None:
    widget = aggregation.widget()
    known = [t["id"] for t in widget.payload["tracks"]]
    assert "dim:gid_1" in known
    with pytest.raises(ValueError, match=r"unknown track 'dim:GID_1'\. Tracks of this figure: "):
        widget.track("dim:GID_1")
    with pytest.raises(ValueError, match="at most 4 tracks are open at once, not 5"):
        widget.track(*known[:5])
    assert widget.view_state == {}, "a refused call changes nothing"


def test_an_old_state_reads_back(aggregation: dt.Flow) -> None:
    widget = aggregation.widget()
    widget.view_state = {"trace": "hierid", "face_style": "compact", "collapsed": ["s1"]}
    assert widget.tracks == ["dim:hierid"]
    widget.track("dim:year")
    assert widget.view_state["tracks"] == ["dim:year"] and widget.view_state["face"] == "compact"
    assert "trace" not in widget.view_state


def test_layout_hints_go_into_the_spec(aggregation: dt.Flow) -> None:
    widget = aggregation.widget()
    widget.view_state = SENT
    aggregation.layout_hints(widget.layout_hints())
    assert aggregation.spec.layout_hints is not None
    reopened = aggregation.widget()
    assert reopened.payload["state"]["positions"] == {
        "apply": [700.5, 300.0],
        "leaves": [420.0, 80.0],
    }
    assert reopened.payload["state"]["arrange"] == "force"


def test_readback_example_of_the_docs_runs(tmp_path, monkeypatch) -> None:
    import re
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    text = (root / "docs" / "python.md").read_text(encoding="utf-8")
    found = re.findall(r"<!-- example: readback -->\s*\n```python\n(.*?)```", text, re.S)
    assert len(found) == 1, "docs/python.md needs exactly one marked read-back example"
    spec = root / "docs" / "tutorial" / "monthly.yaml"
    code = found[0].replace('"monthly.yaml"', f'"{spec}"')
    monkeypatch.chdir(tmp_path)
    namespace: dict = {"__name__": "readback"}
    exec(compile(code, "python.md", "exec"), namespace)
    assert namespace["w"].tracks == ["dim:city"]
    assert dt.load(tmp_path / "monthly.hints.yaml").spec.layout_hints is not None


def test_widget_extra_is_named_when_missing(monkeypatch) -> None:
    import builtins
    import sys

    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name in ("anywidget", "traitlets"):
            raise ImportError(f"No module named {name!r}")
        return real_import(name, *args, **kwargs)

    monkeypatch.delitem(sys.modules, "okasa.widget", raising=False)
    monkeypatch.setattr(builtins, "__import__", fake_import)
    flow = dt.Flow("t")
    flow.data("a", dims=["x"])
    with pytest.raises(ImportError, match=r'needs the "widget" extra.*okasa\[widget\]'):
        flow.widget()
