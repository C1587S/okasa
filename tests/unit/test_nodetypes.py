"""Node types: registration, precedence, field paths, view hints and the built-in types."""

from __future__ import annotations

import warnings
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

import okasa as dt
from okasa import nodetypes
from okasa.nodetypes import (
    BUILTIN_TYPES,
    check_field,
    check_types,
    field_text,
    node_types,
    parse_field,
    presentation,
    register_node_type,
    resolve_field,
)
from okasa.semantics import resolve
from okasa.spec import FlowSpec, NodeTypeSpec, SpecError, from_dict

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(autouse=True)
def clean_registry(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Each test starts with no Python types and no entry points loaded."""
    monkeypatch.setattr(nodetypes, "_REGISTRY", {})
    monkeypatch.setattr(nodetypes, "_entry_points_loaded", True)
    yield


def _node(payload: dict[str, Any], node_id: str) -> dict[str, Any]:
    return next(n for n in payload["nodes"] if n["id"] == node_id)


def _section(node: dict[str, Any], section_id: str) -> dict[str, Any]:
    return next(s for s in node["sections"] if s["id"] == section_id)


def _flow(**types: Any) -> dt.Flow:
    return dt.Flow("Types (synthetic)", id="types", **types)


# ------------------------------------------------------------------ the documented example


def test_storm_type_in_under_twenty_lines_of_user_code() -> None:
    # --- the user code of the module docstring starts here
    register_node_type(
        "storm",
        label="Storm",
        shape="hexagon",
        glyph="series",
        face=["Track=meta.track", "Peak wind=meta.vmax"],
        badges=["meta.basin"],
        inspector={"Storm": ["meta.track", "meta.vmax", "meta.basin"]},
    )
    flow = dt.Flow("Synthetic storm ensemble")
    flow.data(
        "storms",
        dims=["storm", "time"],
        type="storm",
        meta={"track": "synthetic", "vmax": "65 m/s", "basin": "AL"},
    )
    payload = flow.view_payload()
    # --- end of the user code
    node = _node(payload, "storms")
    assert node["shape"] == "hexagon" and node["type"] == "storm"
    assert node["glyph"]["name"] == "series"
    assert [(r["key"], r["value"]) for r in node["face"]] == [
        ("Track", "synthetic"),
        ("Peak wind", "65 m/s"),
    ]
    assert [b["text"] for b in node["badges"]] == ["AL"]
    section = _section(node, "storm.0")
    assert section["title"] == "Storm"
    assert [(r["key"], r["value"]) for r in section["rows"]] == [
        ("track", "synthetic"),
        ("vmax", "65 m/s"),
        ("basin", "AL"),
    ]
    assert payload["node_types"] == [
        {"name": "storm", "label": "Storm", "shape": "hexagon", "description": None}
    ]


# ------------------------------------------------------------------ registration and precedence


def test_register_node_type_is_exported() -> None:
    assert dt.register_node_type is register_node_type


def test_registered_types_validate_name_and_fields() -> None:
    first = register_node_type("hail", shape="diamond")
    assert isinstance(first, NodeTypeSpec) and first.shape == "diamond"
    with pytest.raises(SpecError, match="'hail' is already registered"):
        register_node_type("hail")
    assert register_node_type("hail", replace=True, shape="circle").shape == "circle"
    with pytest.raises(SpecError, match="'array' is already built in"):
        register_node_type("array")
    with pytest.raises(SpecError, match="not a valid name"):
        register_node_type("bad name")
    with pytest.raises(SpecError, match=r"node type 'wind': shape"):
        register_node_type("wind", shape="blob")
    with pytest.raises(
        SpecError, match=r"node type 'wind': face.*'speed' is not a field of a node"
    ):
        register_node_type("wind", face=["speed"])


def test_document_wins_over_python_wins_over_builtin() -> None:
    register_node_type("storm", shape="hexagon", label="Python storm")
    register_node_type("job", replace=True, shape="chip", label="Python job")
    flow = _flow()
    flow.node_type("storm", shape="diamond", label="Document storm")
    assert node_types(flow.spec)["storm"].label == "Document storm"
    assert node_types(flow.spec)["job"].label == "Python job"
    assert node_types(flow.spec)["array"] is BUILTIN_TYPES["array"]
    assert list(node_types(flow.spec)) == sorted(node_types(flow.spec))
    flow.data("a", dims=["x"], type="storm")
    assert _node(flow.view_payload(), "a")["shape"] == "diamond"


def test_builtin_types_pass_the_field_checks() -> None:
    for name, node_type in BUILTIN_TYPES.items():
        again = NodeTypeSpec.model_validate(node_type.model_dump())
        assert again.shape == node_type.shape, name


def test_entry_points_load_once_and_broken_plugins_warn(monkeypatch: pytest.MonkeyPatch) -> None:
    class Good:
        name = "a-good"

        def load(self) -> None:
            register_node_type("from-plugin", shape="circle")

    class Broken:
        name = "b-broken"

        def load(self) -> None:
            raise RuntimeError("no luck")

    calls: list[str] = []

    def fake(group: str) -> list[Any]:
        calls.append(group)
        return [Broken(), Good()]

    monkeypatch.setattr(nodetypes, "_entry_points_loaded", False)
    monkeypatch.setattr(nodetypes, "entry_points", fake)
    with pytest.warns(RuntimeWarning, match="'b-broken' could not be loaded: no luck"):
        types = node_types()
    assert "from-plugin" in types and calls == ["okasa.node_types"]
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        node_types()  # loads once
    assert calls == ["okasa.node_types"]


# ------------------------------------------------------------------ field paths and values


def test_parse_field_labels() -> None:
    assert parse_field("Memory=exec.resources.mem") == ("Memory", "exec.resources.mem")
    assert parse_field("exec.resources.cpus_per_task") == (
        "cpus per task",
        "exec.resources.cpus_per_task",
    )
    assert parse_field("  Units = units ") == ("Units", "units")
    for bad in ("=units", "a b", "meta.", "1x", "meta..x"):
        with pytest.raises(ValueError):
            parse_field(bad)


@pytest.mark.parametrize(
    "entry",
    ["units", "meta.category", "exec.resources.mem", "storage.tier", "exec.array.text", "title"],
)
def test_good_field_entries(entry: str) -> None:
    check_field(entry)


@pytest.mark.parametrize(
    ("entry", "message"),
    [
        ("exec.resource.mem", r"'resource' is not a field of exec\. Allowed: .*resources"),
        ("unit", r"'unit' is not a field of a node\. Allowed: .*units"),
        ("exec.resources.memory", r"'memory' is not a field of exec\.resources"),
        ("Label=", "not a field path"),
    ],
)
def test_bad_field_entries_are_rejected(entry: str, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        check_field(entry)


def test_bad_entries_are_rejected_at_load() -> None:
    raw = {"id": "f", "title": "F", "nodes": [{"id": "a", "view": {"face": ["exec.resource.mem"]}}]}
    with pytest.raises(SpecError, match=r"view\.face.*'resource' is not a field of exec"):
        from_dict(raw)
    raw = {"id": "f", "title": "F", "nodes": [{"id": "a", "view": {"badges": ["nope"]}}]}
    with pytest.raises(SpecError, match=r"view\.badges.*'nope' is not a field of a node"):
        from_dict(raw)
    raw = {"id": "f", "title": "F", "node_types": {"t": {"face": ["nope"]}}, "nodes": []}
    with pytest.raises(SpecError, match=r"node_types.*face.*'nope'"):
        from_dict(raw)
    raw = {"id": "f", "title": "F", "node_types": {"t": {"inspector": {"S": ["x.y"]}}}}
    with pytest.raises(SpecError, match=r"'x' is not a field of a node"):
        from_dict(raw)


def test_value_formatting() -> None:
    assert field_text(None) is None and field_text("") is None
    assert field_text([]) is None and field_text({}) is None
    assert field_text("as is") == "as is"
    assert (field_text(True), field_text(False)) == ("yes", "no")
    assert (field_text(8), field_text(0.25), field_text(0)) == ("8", "0.25", "0")
    assert field_text([1, "b", None]) == '[1, "b", null]'
    assert field_text({"é": [1, 2]}) == '{"é": [1, 2]}'
    from datetime import date

    assert field_text(date(2026, 1, 2)) == "2026-01-02"


def test_missing_values_are_skipped() -> None:
    flow = _flow()
    flow.data("a", dims=["x"], units="mm", meta={"k": "v", "empty": "", "n": 3, "t": True})
    flow.op("f", ["a"], reduce="x", symbol="f")
    model = flow.model()
    a, f = model.node("a"), model.node("f")
    assert resolve_field(a, "units") is not None and resolve_field(a, "units").text == "mm"  # type: ignore[union-attr]
    assert resolve_field(a, "dtype") is None  # not set
    assert resolve_field(a, "meta.empty") is None and resolve_field(a, "meta.absent") is None
    assert resolve_field(a, "meta.n").text == "3"  # type: ignore[union-attr]
    assert resolve_field(a, "meta.t").text == "yes"  # type: ignore[union-attr]
    assert resolve_field(f, "units") is None  # a field of data nodes, not of operations
    assert resolve_field(a, "exec.job") is None
    assert resolve_field(a, "Units=units").label == "Units"  # type: ignore[union-attr]
    assert resolve_field(a, "meta.k").label == "k"  # type: ignore[union-attr]


# ------------------------------------------------------------------ view hints and glyphs


def test_view_hints_override_the_type() -> None:
    register_node_type("storm", shape="hexagon", glyph="series", face=["units"], badges=["units"])
    flow = _flow()
    flow.data("inherits", dims=["x"], type="storm", units="mm")
    flow.data(
        "overrides",
        dims=["x"],
        type="storm",
        units="mm",
        meta={"k": "v"},
        view={"shape": "circle", "glyph": "matrix", "face": ["Key=meta.k"], "badges": []},
    )
    model = flow.model()
    plain = presentation(model.node("inherits"), flow.spec)
    assert (plain.shape, plain.glyph, plain.type) == ("hexagon", "series", "storm")
    assert [r.text for r in plain.face] == ["mm"] and [b.text for b in plain.badges] == ["mm"]
    mine = presentation(model.node("overrides"), flow.spec)
    assert (mine.shape, mine.glyph) == ("circle", "matrix")
    assert [(r.label, r.text) for r in mine.face] == [("Key", "v")]
    assert mine.badges == ()  # [] shows nothing. None would inherit
    payload = flow.view_payload()
    assert _node(payload, "overrides")["badges"] == []
    assert _node(payload, "overrides")["face"][0]["key"] == "Key"


def test_effective_glyph_order() -> None:
    register_node_type("storm", glyph="series")
    flow = _flow()
    flow.data("plain", dims=["x"])
    flow.data("typed", dims=["x"], type="storm")
    flow.data("own", dims=["x"], type="storm", glyph="matrix")
    flow.data("hint", dims=["x"], type="storm", glyph="matrix", view={"glyph": "table"})
    model = flow.model()
    assert [model.node(n).glyph for n in ("plain", "typed", "own", "hint")] == [
        "tensor",
        "series",
        "matrix",
        "table",
    ]
    op = flow.op("f", ["plain"], reduce="x", symbol="f")
    assert flow.model().node(op).glyph == ""  # only data nodes have one
    assert flow.spec.nodes[0].glyph is None  # nothing is written when it is not set
    assert "glyph" not in flow.to_yaml().split("nodes:")[1].split("id: typed")[0]


def test_type_glyph_draws_on_operations_too() -> None:
    register_node_type("job2", glyph="series", shape="chip")
    flow = _flow()
    flow.data("a", dims=["x"])
    flow.op("f", ["a"], reduce="x", symbol="f", type="job2")
    node = _node(flow.view_payload(), "f")
    assert node["shape"] == "chip" and node["glyph"]["name"] == "series"


# ------------------------------------------------------------------ unknown types


def test_unknown_type_names_the_node_and_lists_the_types() -> None:
    register_node_type("storm", shape="hexagon")
    flow = _flow()
    flow.data("ike", dims=["x"], type="strom")
    problems = check_types(flow.spec)
    assert [node for node, _ in problems] == ["ike"]
    text = problems[0][1]
    assert text.startswith(
        "node 'ike' has unknown type 'strom'. Known types: array, job, storage, storm."
    )
    assert "register it with okasa.register_node_type" in text
    with pytest.raises(SpecError, match="node 'ike' has unknown type 'strom'"):
        flow.model()
    model = resolve(flow.spec, strict=False)
    issue = next(i for i in model.issues if "unknown type" in i.message)
    assert issue.node == "ike" and issue.severity == "error"
    with pytest.raises(nodetypes.UnknownNodeTypeError):
        presentation(model.node("ike"), flow.spec)
    assert presentation(model.node("ike"), flow.spec, strict=False).type is None


def test_unknown_type_in_a_variant_set_gets_a_prefix() -> None:
    from okasa.spec import VariantSetSpec

    raw = {
        "kind": "variants",
        "id": "v",
        "title": "V",
        "stages": [{"id": "s"}],
        "variants": [{"id": "one", "nodes": [{"id": "a", "stage": "s", "type": "nope"}]}],
    }
    spec = from_dict(raw)
    assert isinstance(spec, VariantSetSpec)
    assert [n for n, _ in check_types(spec)] == ["one/a"]


# ------------------------------------------------------------------ built-in types on the example


def _slurm() -> dt.Flow:
    doc = dt.load(ROOT / "tests" / "fixtures" / "flows" / "surge_array.synthetic" / "spec.yaml")
    assert isinstance(doc, dt.Flow)
    return doc


def test_implicit_types_on_the_slurm_example() -> None:
    payload = _slurm().view_payload()
    surge, prep, tracks = (_node(payload, n) for n in ("surge", "prep", "tracks"))
    assert (surge["type"], surge["shape"]) == ("array", "stack")
    assert surge["badges"][0] == {
        "text": "array 0-199 %20",
        "tone": "neutral",
        "title": "job array",
    }
    assert [b["text"] for b in surge["badges"]][1:] == ["8 cpu · 16G · 12:00:00", "solver.sif"]
    assert (prep["type"], prep["shape"]) == ("job", "folder")
    assert (tracks["type"], tracks["shape"]) == ("storage", "cylinder")
    assert [b["text"] for b in tracks["badges"]] == ["project"]
    assert {t["name"] for t in payload["node_types"]} == {"array", "job", "storage"}
    assert [n["shape"] for n in payload["nodes"] if n["kind"] == "data"] == ["cylinder"] * sum(
        n["kind"] == "data" for n in payload["nodes"]
    )


def test_execution_and_storage_sections() -> None:
    payload = _slurm().view_payload()
    execution = _section(_node(payload, "surge"), "execution")
    rows = {r["key"]: r for r in execution["rows"]}
    assert rows["Command"]["mono"] and rows["Command"]["copyable"]
    assert rows["Array"]["value"] == "0-199%20" and rows["Array tasks"]["value"] == "200"
    assert rows["Over"]["value"] == "storm" and rows["Memory"]["value"] == "16G"
    assert "Memory per CPU" not in rows  # missing values are skipped
    storage = _section(_node(payload, "tracks"), "storage")
    assert {r["key"] for r in storage["rows"]} >= {"Tier", "Path"}
    ids = [s["id"] for s in _node(payload, "surge")["sections"]]
    assert ids.index("attributes") < ids.index("execution") < len(ids)
    assert "storage" not in ids and "runs" not in ids


def test_runs_section_summarises_the_records() -> None:
    flow = _slurm()
    assert "runs" not in [s["id"] for s in _node(flow.view_payload(), "surge")["sections"]]
    flow.bind_runs(ROOT / "tests" / "fixtures" / "flows" / "surge_array.synthetic" / "runs.json")
    payload = flow.view_payload()
    section = _section(_node(payload, "surge"), "runs")
    rows = {r["key"]: r["value"] for r in section["rows"] if r["key"]}
    count = len(flow.model().runs_of("surge"))
    assert rows["records"] == str(count)
    assert "COMPLETED" in rows["states"]
    assert {"median elapsed", "longest elapsed", "largest max rss"} <= set(rows)
    assert rows["largest max rss"].endswith("scope step") or "scope" in rows["largest max rss"]
    assert section["rows"][-1] == {
        "key": None,
        "value": "Synthetic run records",
        "mono": False,
        "copyable": False,
        "tone": "warn",
    }
    assert "runs" not in [s["id"] for s in _node(payload, "tracks")["sections"]]
    ids = [s["id"] for s in _node(payload, "surge")["sections"]]
    assert ids.index("execution") < ids.index("runs")


def test_spec_with_node_types_round_trips() -> None:
    raw = {
        "id": "f",
        "title": "F",
        "node_types": {"storm": {"shape": "hexagon", "face": ["Track=meta.track"]}},
        "nodes": [{"id": "a", "type": "storm", "meta": {"track": "x"}, "view": {"face": []}}],
    }
    spec = from_dict(raw)
    assert isinstance(spec, FlowSpec)
    assert spec.nodes[0].view.face == []  # type: ignore[union-attr]
    again = from_dict(spec.model_dump(mode="json", exclude_defaults=True))
    assert again == spec
