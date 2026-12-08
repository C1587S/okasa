"""Payload 0.3: version, lineage, assets, themes, icons, notation, size, determinism."""

from __future__ import annotations

import json
import re
import warnings
from dataclasses import dataclass
from typing import Any

import pytest
from pydantic import ValidationError

import okasa as dt
from okasa.render import choose
from okasa.scene.rowfaces import node_facts
from okasa.semantics import BoundData
from okasa.themes import load_theme
from okasa.view import PAYLOAD_VERSION, ViewPayload, build_view
from okasa.view.build import _index_letters, viewer_themes
from okasa.view.html import payload_02

from .conftest import EXAMPLES, ROOT, load_example
from .fixtures03 import synthetic_plan

#: Budget of the towns page with every built-in theme and three packs.
BUDGET = 1_500_000


def plain(payload: ViewPayload) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(json.dumps(payload.model_dump(mode="json")))
    return data


def broken(base: dict[str, Any], change: Any) -> dict[str, Any]:
    copy: dict[str, Any] = json.loads(json.dumps(base))
    change(copy)
    return copy


def towns() -> dt.Flow:
    doc = load_example("towns")
    assert isinstance(doc, dt.Flow)
    return doc


def quiet(doc: dt.Flow | dt.VariantSet, **options: Any) -> dict[str, Any]:
    """The page payload of a document, without the notes about missing preferred layouts."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return doc.view_payload(**options)


# ------------------------------------------------------------------ version and shape


def test_version(example: dt.Flow | dt.VariantSet) -> None:
    data = example.view_payload()
    assert PAYLOAD_VERSION == data["payload_version"] == "0.3"
    data["payload_version"] = "0.2"
    with pytest.raises(ValidationError, match="'0.3'"):
        ViewPayload.model_validate(data)


def test_rows_links_and_tracks_follow_the_model() -> None:
    model = towns().model()
    payload = build_view(model)
    for node in payload.nodes:
        known = model.node(node.id)
        assert [r.id for r in node.rows] == [r.id for r in known.rows]
        for row, row_model in zip(node.rows, known.rows, strict=True):
            assert (row.name, row.kind, row.change, row.size, row.role) == (
                row_model.name,
                row_model.kind,
                row_model.change,
                row_model.size,
                row_model.role,
            )
            assert row.node == node.id
    for edge in payload.edges:
        known_edge = model.edge(edge.key)
        assert [(k.id, k.kind, k.source, k.target) for k in edge.links] == [
            (k.id, k.kind, k.source, k.target) for k in known_edge.links
        ]
    assert [t.id for t in payload.tracks] == [t.id for t in model.tracks]
    town = next(t for t in payload.tracks if t.id == "dim:town")
    assert town.starts == list(model.track("dim:town").starts)
    assert town.starts == ["temperature", "population", "membership"]
    assert "sum_z" in town.ends
    assert {"temperature#town", "weigh#town"} <= set(town.rows)


def test_motion_stages_follow_the_model_and_the_flow() -> None:
    model = towns().model()
    payload = build_view(model)
    rank = {n.id: i for i, n in enumerate(payload.nodes)}
    links = {k.id: (e.source, e.target, k) for e in payload.edges for k in e.links}
    assert [
        [[(s.node, s.kind, s.links, s.end) for s in st] for st in t.motion] for t in payload.tracks
    ] == [
        [[(s.node, s.kind, list(s.links), s.end) for s in st] for st in t.stages]
        for t in model.tracks
    ]
    year = next(t for t in payload.tracks if t.id == "dim:town")
    assert year.motion[0][0].kind == "start"
    assert year.motion[0][0].node == "temperature" and year.motion[0][0].links == []
    for t in payload.tracks:
        flat = [s for st in t.motion for s in st]
        starts = [s for st in t.motion[:1] for s in st]
        assert all(s.kind == "start" for s in starts), t.id
        assert {s.node for s in flat if s.kind == "start"} <= set(t.starts), t.id
        for stage in t.motion:
            assert [rank[s.node] for s in stage] == sorted(rank[s.node] for s in stage), t.id
        for step in flat:
            assert step.node in t.nodes, t.id
            assert set(step.links) <= set(t.links), t.id
            if step.kind == "start":
                assert not step.links
                continue
            # The leg arrives at the stop and has the kind of the stop.
            _, target, last = links[step.links[-1]]
            assert target in {step.node, *step.members} and last.kind == step.kind
            nodes = [links[k][0] for k in step.links] + [step.node]
            assert nodes == sorted(nodes, key=rank.__getitem__)


def test_motion_ends_where_the_track_ends() -> None:
    payload = build_view(towns().model())
    year = next(t for t in payload.tracks if t.id == "dim:town")
    flat = [s for st in year.motion for s in st]
    assert {s.node for s in flat if s.kind == "contract"} == {"sum_z", "sum_w"}
    assert year.motion[-1][-1].end
    assert {s.node for s in flat if s.end} == set(year.ends)


def test_motion_is_not_in_a_payload_0_2() -> None:
    from okasa.view.html import _LATER_THAN_02

    assert "motion" in _LATER_THAN_02


def test_variant_rows_and_tracks_carry_the_variant() -> None:
    doc = load_example("orders.variants")
    model = doc.model()
    payload = build_view(model)
    nodes = {n.id for n in payload.nodes}
    for node in payload.nodes:
        variant = node.id.split("/")[0]
        assert all(r.id.startswith(f"{variant}/") and r.node == node.id for r in node.rows)
    counts = {t.id: 0 for t in payload.tracks}
    for variant in model.variants:
        for track in variant.model.tracks:
            counts[track.id] += 1
    joined = [t for t in payload.tracks if counts[t.id] > 1]
    assert joined, "a dimension of every variant is one track"
    for track in payload.tracks:
        assert set(track.nodes) <= nodes and set(track.starts) <= nodes
        assert f"{len(track.nodes)} node" in track.summary
    first = joined[0]
    assert len({n.split("/")[0] for n in first.nodes}) == counts[first.id]


# ------------------------------------------------------------------ validator


@pytest.fixture(scope="module")
def good() -> dict[str, Any]:
    return plain(
        build_view(synthetic_plan().model(), themes=["paper", "dark"], packs=["geometric"])
    )


def link(d: dict[str, Any]) -> dict[str, Any]:
    first: dict[str, Any] = d["edges"][1]["links"][0]  # w->agg:weights#region
    return first


def row(d: dict[str, Any]) -> dict[str, Any]:
    first: dict[str, Any] = d["nodes"][0]["rows"][0]  # x#region
    return first


def track(d: dict[str, Any], field: str) -> list[str]:
    values: list[str] = d["tracks"][0][field]
    return values


def motion(d: dict[str, Any]) -> dict[str, Any]:
    stages: list[list[dict[str, Any]]] = d["tracks"][0]["motion"]
    step = stages[0][0]
    return step


#: A broken payload and the message that names what is wrong.
BROKEN = [
    ("source 'x#region' is not a row of 'w'", lambda d: link(d).update(source="x#region")),
    ("target 'y#year' is not a row of 'agg'", lambda d: link(d).update(target="y#year")),
    ("row 'x#region' names node 'w' but sits on 'x'", lambda d: row(d).update(node="w")),
    ("duplicate row id 'x#region'", lambda d: d["nodes"][0]["rows"].append(row(d))),
    ("rows names a missing row 'x#nope'", lambda d: track(d, "rows").append("x#nope")),
    ("links names a missing link 'nope'", lambda d: track(d, "links").append("nope")),
    ("motion names a missing node 'ghost'", lambda d: motion(d).update(node="ghost")),
    ("motion names a missing link 'nope'", lambda d: motion(d).update(links=["nope"])),
    ("edges names a missing edge 'a->b'", lambda d: track(d, "edges").append("a->b")),
    ("starts names a missing node 'ghost'", lambda d: track(d, "starts").append("ghost")),
    ("state.tracks: 'dim:no' is not a track id", lambda d: d["state"].update(tracks=["dim:no"])),
    ("state.marks: 'ghost' is not a node id", lambda d: d["state"].update(marks={"ghost": "m1"})),
    ("state.hidden: 'ghost' is not a node id", lambda d: d["state"].update(hidden=["ghost"])),
    ("state.theme: 'math' is not a carried theme", lambda d: d["state"].update(theme="math")),
]


@pytest.mark.parametrize(("message", "change"), BROKEN)
def test_link_ends_validated(good: dict[str, Any], message: str, change: Any) -> None:
    with pytest.raises(ValidationError, match=re.escape(message)):
        ViewPayload.model_validate(broken(good, change))


def test_state_may_name_rows_groups_and_edges(good: dict[str, Any]) -> None:
    def view(d: dict[str, Any]) -> None:
        d["state"].update(
            selected="agg#district",
            notes={"x->agg:values": "on an edge", "agg": "on a node"},
            positions={"agg": [1.0, 2.0]},
            tracks=["dim:district", "config:data.kind"],
        )

    assert ViewPayload.model_validate(broken(good, view))


def test_missing_asset_rejected(good: dict[str, Any]) -> None:
    def art(d: dict[str, Any]) -> None:
        d["nodes"][0]["notation"]["assets"]["*"] = "000000000000"

    with pytest.raises(ValidationError, match="uses asset '000000000000', which is missing"):
        ViewPayload.model_validate(broken(good, art))

    def icon(d: dict[str, Any]) -> None:
        d["packs"] = [{"id": "geometric", "name": "Geometric", "license": "Synthetic."}]
        d["nodes"][0]["icon"] = {"ref": "table", "art": {"geometric": "000000000000"}}

    with pytest.raises(ValidationError, match="icon 'table' uses asset '000000000000'"):
        ViewPayload.model_validate(broken(good, icon))

    def pack(d: dict[str, Any]) -> None:
        d["nodes"][0]["icon"] = {"ref": "table", "art": {"open": next(iter(d["assets"]))}}

    with pytest.raises(ValidationError, match="names pack 'open', which is not carried"):
        ViewPayload.model_validate(broken(good, pack))


def test_open_theme_must_be_carried(good: dict[str, Any]) -> None:
    with pytest.raises(ValidationError, match="options.theme: theme 'math' is not carried"):
        ViewPayload.model_validate(broken(good, lambda d: d["options"].update(theme="math")))
    with pytest.raises(ValidationError, match="options.icons: pack 'open' is not carried"):
        ViewPayload.model_validate(broken(good, lambda d: d["options"].update(icons="open")))
    payload = build_view(synthetic_plan().model(), theme="math", themes=["schema"])
    assert list(payload.themes) == ["schema", "math"] and payload.options.theme == "math"


def test_star_art_suits_every_theme_and_stands_alone(good: dict[str, Any]) -> None:
    def both(d: dict[str, Any]) -> None:
        notation = d["nodes"][0]["notation"]["assets"]
        notation["paper"] = notation["*"]

    with pytest.raises(ValidationError, match="'\\*' suits every theme and has no other key"):
        ViewPayload.model_validate(broken(good, both))

    def uncarried(d: dict[str, Any]) -> None:
        d["nodes"][0]["glyph"]["assets"]["math"] = d["nodes"][0]["glyph"]["assets"]["paper"]

    with pytest.raises(
        ValidationError, match="has an asset for theme 'math', which is not carried"
    ):
        ViewPayload.model_validate(broken(good, uncarried))


# ------------------------------------------------------------------ themes, faces, options


def test_every_theme_carries_its_v2_tokens() -> None:
    payload = build_view(synthetic_plan().model())
    assert list(payload.themes) == viewer_themes()
    for name, tokens in payload.themes.items():
        theme = load_theme(name)
        assert (tokens.family, tokens.face, tokens.role_hue) == (
            theme.family,
            theme.prefers.face,
            theme.role_hue,
        )
        assert tokens.colors == theme.colors.model_dump()
        assert tokens.colors["track"] == theme.colors.track
        assert tokens.marks.model_dump() == theme.marks.model_dump()
        assert tokens.strokes.model_dump() == theme.strokes.model_dump()
        assert tokens.radius.model_dump() == theme.radius.model_dump()
        assert tokens.space.model_dump() == theme.space.model_dump()
        assert tokens.type.model_dump() == theme.type.model_dump()
        assert tokens.fonts == {"sans": theme.fonts.sans, "mono": theme.fonts.mono,
                                "math": theme.fonts.math}  # fmt: skip


def test_themes_option_limits_the_carried_themes() -> None:
    model = synthetic_plan().model()
    assert list(build_view(model, themes=["dark", "schema"]).themes) == ["paper", "dark", "schema"]
    assert list(build_view(model, theme="light", themes=[]).themes) == ["paper"]
    with pytest.raises(ValueError, match="unknown theme 'neon'"):
        build_view(model, themes=["neon"])


@pytest.mark.parametrize(
    ("theme", "face"),
    [("paper", "card"), ("schema", "table"), ("math", "notation"), ("terminal-tui", "tui"),
     ("terminal-bricks", "tui"), ("terminal-scope", "table")],
)  # fmt: skip
def test_the_theme_sets_the_face(theme: str, face: str) -> None:
    model = synthetic_plan().model()
    assert build_view(model, theme=theme).options.face == face
    assert build_view(model, theme=theme, face="compact").options.face == "compact"
    assert build_view(model, theme=theme, face_style="block").options.face == "block"


def test_an_unknown_face_lists_the_faces() -> None:
    with pytest.raises(ValueError, match="unknown face 'chip'. Faces: card, table, notation, tui"):
        build_view(synthetic_plan().model(), face="chip")  # type: ignore[arg-type]


def test_options_defaults() -> None:
    options = build_view(synthetic_plan().model()).options
    assert (options.arrange, options.detail, options.direction) == ("layered", "full", "LR")
    assert options.force.model_dump() == {
        "seed": 1,
        "charge": -900.0,
        "link": 120.0,
        "collide": 1.0,
        "frozen": False,
    }  # the defaults of the viewer, frontend/src/force.ts
    assert options.columns.full == ["name", "size", "dtype", "change"]
    assert options.columns.minimal == ["name", "size", "change"]  # minimal detail keeps the marks
    picked = build_view(
        synthetic_plan().model(), arrange="force", force={"seed": 7}, detail="minimal"
    )
    assert (picked.options.arrange, picked.options.force.seed) == ("force", 7)


def test_the_figure_follows_the_layout_the_theme_prefers() -> None:
    doc = towns()
    for theme in ("paper", "schema", "math"):
        data = quiet(doc, figure=True, theme=theme, themes=[theme])
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            assert data["figure_layout"] == choose("flow", None, theme=theme).layout
    assert quiet(doc, layout="graph", figure=True)["figure_layout"] == "graph"


# ------------------------------------------------------------------ facts the canvas reads


def test_size_source_marks_the_rows_the_static_figure_marks() -> None:
    """``town`` carries its source where the schema figure prints ``10 *``. No ``region`` does."""
    flow = dt.Flow(
        "Sources (synthetic)",
        id="sources",
        dimensions={
            "town": {"size": 10, "size_source": "benchmarks/README.md:4"},
            "region": {"size": 2},
        },
    )
    flow.data("x", dims=["town"], id="x")
    flow.data("m", dims=["town", "region"], id="m")
    model = flow.model("concept")
    payload = build_view(model, theme="schema", themes=["schema"])
    stars = {r for facts in node_facts(model, detail="full").values() for r in facts.stars}
    drawn = {r.id for n in payload.nodes if n.kind != "op" for r in n.rows if r.size_source}
    assert drawn == stars and "x#town" in drawn
    for node in payload.nodes:
        for row in node.rows:
            assert row.size_source == ("benchmarks/README.md:4" if row.name == "town" else None), (
                row.id
            )
        for dim in node.dims or ():
            assert dim.size_source == ("benchmarks/README.md:4" if dim.name == "town" else None)
    known = {d.name: d.size_source for d in payload.dims}
    assert known["town"] == "benchmarks/README.md:4" and known["region"] is None


def test_size_source_goes_when_the_size_is_not_the_documented_one() -> None:
    flow = dt.Flow(
        "Size sources (synthetic)",
        id="sources",
        dimensions={"n": {"size": 10, "size_source": "notes.synthetic.md:2"}},
    )
    flow.data("a", dims=["n"], id="a", variables={"v": {"dtype": "float64"}})
    flow.data("b", dims=["n"], id="b", sizes={"n": 12})
    flow.data("c", dims=["n"], id="c")
    flow.bind("c", BoundData(format="CSV", name="c.synthetic.csv", sizes={"n": 10}))
    rows = {r.id: r for n in build_view(flow.model()).nodes for r in n.rows}
    assert rows["a#n"].size_source == "notes.synthetic.md:2"
    assert rows["a#v"].size_source is None  # a variable has no size
    assert rows["b#n"].size_source is None  # declared on the node
    assert rows["c#n"].size_source is None  # read from the file


def test_plan_comes_from_meta_plan() -> None:
    spec = synthetic_plan().spec
    payload = build_view(synthetic_plan().model())
    assert payload.plan is not None and payload.plan.model_dump() == {
        "adapter": "synthetic",
        "follows": "synthetic-tool@0000000",
        "entry": "synthetic_tool.run",
        "inspect": False,
    }
    read = spec.model_copy(update={"meta": {"plan": {**spec.meta["plan"], "inspect": True}}})
    plan = build_view(dt.Flow.from_spec(read).model()).plan
    assert plan is not None and plan.inspect is True
    for meta in ({}, {"plan": {}}, {"plan": "yes"}, {"plan": ["synthetic"]}):
        other = dt.Flow.from_spec(spec.model_copy(update={"meta": meta}))
        assert build_view(other.model()).plan is None, meta
    assert build_view(towns().model()).plan is None
    assert build_view(load_example("orders.variants").model()).plan is None
    page = payload_02(build_view(synthetic_plan().model(), themes=["paper", "dark"]))
    assert "plan" not in page  # payload 0.2 has no plan


@pytest.mark.parametrize("inspect", [False, True])
def test_the_plan_of_an_adapter_says_whether_it_read_files(inspect: bool) -> None:
    from okasa.adapters import read

    config = (
        ROOT / "tests" / "fixtures" / "adapters" / "cil_regionalization" / "config.synthetic.toml"
    )
    result = read(config, adapter="cil_regionalization", inspect=inspect)
    plan = build_view(result.flow.model()).plan
    assert plan is not None and plan.adapter == "cil_regionalization"
    assert plan.follows == "cil_regionalization@70c4ab5" and plan.entry is None
    assert plan.inspect is inspect


def test_minimal_columns_keep_the_change_marks() -> None:
    payload = build_view(towns().model(), detail="minimal")
    assert payload.options.columns.minimal == ["name", "size", "change"]
    custom = build_view(towns().model(), columns={"minimal": ["name"]})
    assert custom.options.columns.minimal == ["name"]  # an explicit choice still wins


# ------------------------------------------------------------------ notation


def test_notation_art() -> None:
    data = plain(build_view(synthetic_plan().model()))
    nodes = {n["id"]: n for n in data["nodes"]}
    sections = {k: {s["id"]: s for s in n["sections"]} for k, n in nodes.items()}
    assert sections["agg"]["notation"]["text"] == r"\sum_r"  # operator symbols are notation
    assert sections["w"]["notation"]["text"] == r"W \in \mathbb{R}^{r \times a}"
    assert sections["x"]["notation"]["kind"] == "code"
    for node in nodes.values():
        art = node["notation"]
        assert list(art["assets"]) == ["*"]
        svg = data["assets"][art["assets"]["*"]]
        # no colour of a theme. An href="#a<key>g<hex>" names an outline, not a colour
        assert 'fill="currentColor"' in svg and not re.search(r'(?:fill|stroke|color)="#', svg)
    edges = {e["key"]: e for e in data["edges"]}
    assert edges["agg->y"]["notation"] is not None and edges["x->agg:values"]["notation"] is None
    signature = next(s for s in edges["agg->y"]["sections"] if s["id"] == "notation")
    assert signature["text"] == r"r t b, r a \to a t b"  # main input first, then the weights
    plain_symbol = build_view(towns().model())
    weigh = next(n for n in plain_symbol.nodes if n.id == "weigh")
    assert weigh.notation is not None and weigh.glyph is not None  # the card keeps its disc
    temperature = next(n for n in plain_symbol.nodes if n.id == "temperature")
    assert temperature.notation is not None  # the tutorial flow declares the symbol X
    text = next(s.text for s in temperature.sections if s.id == "notation")
    assert text == r"X \in \mathbb{R}^{t}"
    unnamed = build_view(load_example("quickstart").model())  # declares no symbols
    assert all(n.notation is None for n in unnamed.nodes if n.kind == "data")


def test_index_letters_follow_the_math_style() -> None:
    flow = dt.Flow(
        "Letters (synthetic)",
        id="letters",
        dimensions={"region": {"symbol": "r"}, "rcp": {"symbol": "r"}, "GID_1": {"role": "target"}},
    )
    flow.data("a", dims=["region", "lat", "lon", "rcp", "GID_1", "iam", "fair", "x1"])
    letters = _index_letters(flow.model())
    assert letters["region"] == "r" and letters["lat"] == r"\varphi"
    assert letters["lon"] == r"\lambda"
    assert letters["rcp"] in ("r'", "c")  # a second declared r: a prime with the same role
    assert letters["GID_1"] == "g" and letters["iam"] == "a"  # i is reserved
    assert letters["fair"] not in ("f", "i") and letters["x1"] == "x"


# ------------------------------------------------------------------ config, checks, needs


def test_config_records_checks_and_lines() -> None:
    data = plain(build_view(synthetic_plan().model(), theme="schema", themes=["schema"]))
    nodes = {n["id"]: n for n in data["nodes"]}
    agg = nodes["agg"]
    assert agg["config"][1] == {
        "file": "run.synthetic.call.yaml",
        "key": "menu",
        "line": None,
        "value": "plain",
        "dim": None,
        "argument": True,
    }
    rows = next(s for s in agg["sections"] if s["id"] == "config")["rows"]
    assert [r["key"] for r in rows] == ["data.kind", "call: menu"]
    assert rows[0]["value"] == "extensive · config.synthetic.toml, line 4"
    keys = {c["label"]: c["key"] for c in data["checks"]}
    assert keys["data.kind is extensive and the weights are per_destination"] == "data.kind"
    assert keys["stats.quantiles are sorted"] == "stats.quantiles"
    warn = [c for c in agg["checks"] if c["status"] == "warn"]
    assert "W here is per_destination: aggregate raises" in [c["label"] for c in warn]
    assert [line["text"] for line in agg["needs"]] == [
        r"t \ge 2015",
        "weights of the same version",
        "per_source",
    ]
    assert agg["needs"][0]["art"] is not None and agg["needs"][1]["art"] is None
    assert agg["caveats"] == ["extensive values only"]
    assert nodes["w"]["weights"] == "per_destination · Σ over region = 1 for each district"
    assert nodes["x"]["concept"] == "table" and nodes["w"]["concept"] == "sparse-matrix"
    config = next(t for t in data["tracks"] if t["id"] == "config:stats.quantiles")
    assert config["rows"] == ["stats#quantile", "z#quantile"]
    flows = next(s for s in data["edges"][0]["sections"] if s["id"] == "flows")
    assert {r["key"]: r["value"] for r in flows["rows"]}["region"] == "contract into district"


# ------------------------------------------------------------------ icons


@dataclass(frozen=True)
class StubPack:
    id: str
    name: str
    license: str


@dataclass(frozen=True)
class StubIcon:
    svg: str


class StubError(ValueError):
    pass


def stub_svg(shape: str) -> str:
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
        f'<{shape} fill="none" stroke="currentColor" stroke-width="1.5"/></svg>'
    )


class StubRegistry:
    """Stands in for ``okasa.icons`` with three synthetic packs."""

    IconError = StubError
    ICONS = {
        "geometric": {"table": stub_svg('rect x="2" y="2" width="20" height="20"')},
        "math": {"table": stub_svg('rect x="2" y="2" width="20" height="20"')},
        "open": {"table": stub_svg('circle cx="12" cy="12" r="9"')},
    }

    def available_packs(self) -> dict[str, StubPack]:
        return {p: StubPack(p, p.title(), "Synthetic test pack.") for p in self.ICONS}

    def get_pack(self, pack: str) -> StubPack:
        return self.available_packs()[pack]

    def resolve_icon(self, ref: str, *, active: str) -> StubIcon | None:
        pack, _, name = ref.rpartition(":")
        icons = self.ICONS.get(pack or active, {})
        if pack and name not in icons:
            raise StubError(f"pack {pack!r} has no icon {name!r}")
        return StubIcon(icons[name]) if name in icons else None


@pytest.fixture
def registry(monkeypatch: pytest.MonkeyPatch) -> StubRegistry:
    stub = StubRegistry()
    monkeypatch.setattr("okasa.view.build._icon_registry", lambda: stub)
    return stub


def test_icon_art_star_key(registry: StubRegistry) -> None:
    payload = build_view(synthetic_plan().model(), icons="open")
    assert [p.id for p in payload.packs] == ["geometric", "math", "open"]
    assert payload.options.icons == "open"
    x = next(n for n in payload.nodes if n.id == "x")
    assert x.icon is not None and x.icon.ref == "table"
    assert set(x.icon.art) == {"geometric", "math", "open"}
    assert x.icon.art["geometric"] == x.icon.art["math"]  # equal drawings are stored once
    for key in x.icon.art.values():
        svg = payload.assets[key]
        assert "currentColor" in svg and not re.search(r"#[0-9A-Fa-f]{6}", svg)  # every theme
    agg = next(n for n in payload.nodes if n.id == "agg")
    assert agg.icon is None  # an operation with a symbol shows the symbol
    only = build_view(synthetic_plan().model(), packs=["math"], icons="geometric")
    assert [p.id for p in only.packs] == ["geometric", "math"]


def test_a_qualified_icon_that_is_missing_names_the_node(registry: StubRegistry) -> None:
    flow = dt.Flow("Icons (synthetic)", id="icons")
    flow.data("a", dims=["x"], icon="open:nope")
    with pytest.raises(ValueError, match="node 'a': icon 'open:nope': pack 'open' has no icon"):
        build_view(flow.model())


def test_no_pack_is_carried_without_the_registry(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("okasa.view.build._icon_registry", lambda: None)
    payload = build_view(synthetic_plan().model(), icons="open")
    assert payload.packs == [] and payload.options.icons is None
    assert all(n.icon is None for n in payload.nodes)


def test_icons_from_the_registry() -> None:
    from okasa.icons import get_pack
    from okasa.view.build import _icon_registry

    assert _icon_registry() is not None
    payload = build_view(synthetic_plan().model())
    assert {p.id for p in payload.packs} >= {"geometric", "math", "open"}
    x = next(n for n in payload.nodes if n.id == "x")
    assert x.icon is not None and set(x.icon.art) >= {"geometric", "math", "open"}
    for pack, key in x.icon.art.items():
        assert payload.assets[key] == get_pack(pack).icons["table"].svg
    agg = next(n for n in payload.nodes if n.id == "agg")
    assert agg.icon is None  # an operation with a symbol shows the symbol


# ------------------------------------------------------------------ budget and determinism


def test_payload_budget_towns(capsys: pytest.CaptureFixture[str]) -> None:
    """The towns page with every built-in theme and every pack stays under 1.5 MB.

    Each glyph outline is stored once per figure. The page was
    2.2 MB with one path per glyph.
    """
    rows = []
    for name in EXAMPLES:
        doc = load_example(name)
        built = json.dumps(doc.view_payload(), separators=(",", ":"), ensure_ascii=False)
        page = json.dumps(quiet(doc, figure=True), separators=(",", ":"), ensure_ascii=False)
        rows.append((name, len(built.encode()), len(page.encode())))
    with capsys.disabled():
        for name, built_size, page_size in rows:
            print(
                f"payload 0.3, all themes: {name}: {built_size:,} bytes, page {page_size:,} bytes"
            )
    sizes = {name: page_size for name, _, page_size in rows}
    assert sizes["towns"] <= BUDGET


def test_payload_deterministic() -> None:
    first = json.dumps(quiet(towns(), figure=True), ensure_ascii=False)
    second = json.dumps(quiet(towns(), figure=True), ensure_ascii=False)
    assert first == second
    plan = json.dumps(plain(build_view(synthetic_plan().model())))
    assert plan == json.dumps(plain(build_view(synthetic_plan().model())))
