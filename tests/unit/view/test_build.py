"""The view payload builder: contract, agreement with the static side, groups, variants."""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

import okasa as dt
from okasa.semantics.export import model_payload
from okasa.semantics.model import BoundData
from okasa.view import ViewPayload, build_view
from okasa.view.art import bake
from okasa.view.build import viewer_themes

from .conftest import ROOT, load_example


def plain(payload: ViewPayload) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(json.dumps(payload.model_dump(mode="json")))
    return data


def group(payload: dict[str, Any], group_id: str) -> dict[str, Any]:
    return next(g for g in payload["groups"] if g["id"] == group_id)


def node(payload: dict[str, Any], node_id: str) -> dict[str, Any]:
    return next(n for n in payload["nodes"] if n["id"] == node_id)


def section(owner: dict[str, Any], section_id: str) -> dict[str, Any]:
    return next(s for s in owner["sections"] if s["id"] == section_id)


# ------------------------------------------------------------------ contract


def test_every_example_validates_and_round_trips(example: dt.Flow | dt.VariantSet) -> None:
    data = example.view_payload()
    payload = ViewPayload.model_validate(data)
    assert payload.model_dump(mode="json") == data
    assert json.loads(json.dumps(data, ensure_ascii=False)) == data
    assert payload.payload_version == "0.3"
    assert payload.kind == example.spec.kind
    assert list(payload.themes) == viewer_themes()


def test_every_art_key_is_in_the_asset_table(example: dt.Flow | dt.VariantSet) -> None:
    payload = ViewPayload.model_validate(example.view_payload())
    keys = set(payload.assets)
    for n in payload.nodes:
        for art in [n.glyph, n.block, n.notation, *(s.art for s in n.sections)]:
            if art is not None:
                assert set(art.assets.values()) <= keys
                assert set(art.assets) in ({"*"}, set(payload.themes))
    assert all(len(k) == 12 and int(k, 16) >= 0 for k in keys)


# ------------------------------------------------------------------ agreement with the static side


def test_flow_agrees_with_the_semantic_model(example: dt.Flow | dt.VariantSet) -> None:
    if example.spec.kind != "flow":
        pytest.skip("variant sets are checked below")
    model = example.model()
    data = example.view_payload()
    old = model_payload(model)
    assert [n["id"] for n in data["nodes"]] == [n.id for n in model.nodes]
    assert {n["id"] for n in data["nodes"]} == set(old["nodes"])
    for item in data["nodes"]:
        known = model.node(item["id"])
        assert item["label"] == known.label == old["nodes"][item["id"]]["label"]
        names = None if item["dims"] is None else [d["name"] for d in item["dims"]]
        assert names == (None if known.dims is None else list(known.dim_names))
        assert names == (
            None
            if old["nodes"][item["id"]]["dims"] is None
            else [d["name"] for d in old["nodes"][item["id"]]["dims"]]
        )
        assert "inputs" not in item and "outputs" not in item
        assert item["rank"] == known.rank
        if known.is_op:
            expect = [(c.name, c.kind, c.into) for c in known.changed()]
            assert [(c["dim"], c["kind"], c["into"]) for c in item["changes"]] == expect
            assert all(c["kind"] != "preserve" for c in item["changes"])
    assert [e["key"] for e in data["edges"]] == [e.key for e in model.edges]
    assert [e["key"] for e in data["edges"]] == [e["key"] for e in old["edges"]]
    for edge, known_edge in zip(data["edges"], model.edges, strict=True):
        carried = [d.name for d in known_edge.dims or ()] if known_edge.kind == "data" else []
        assert edge["dims"] == carried
        assert edge["dependency"] == known_edge.dependency
    assert [d["name"] for d in data["dims"]] == [d.name for d in model.dims]
    assert [g["id"] for g in data["groups"]] == [g.id for g in model.groups]


def test_variant_set_agrees_with_the_semantic_model() -> None:
    doc = load_example("orders.variants")
    model = doc.model()
    data = doc.view_payload()
    assert data["kind"] == "variants"
    expect_nodes = [f"{v.id}/{n.id}" for v in model.variants for n in v.model.nodes]
    assert [n["id"] for n in data["nodes"]] == expect_nodes
    expect_edges = [f"{v.id}/{e.key}" for v in model.variants for e in v.model.edges]
    assert [e["key"] for e in data["edges"]] == expect_edges
    assert len(set(expect_edges)) == len(expect_edges)
    old = model_payload(model)
    assert set(old["nodes"]) == {n["id"] for n in data["nodes"]}
    for item in data["nodes"]:
        variant, _, local = item["id"].partition("/")
        known = model.variant(variant).model.node(local)
        assert item["label"] == known.label and item["variant"] == variant
        names = None if item["dims"] is None else [d["name"] for d in item["dims"]]
        assert names == (None if known.dims is None else list(known.dim_names))
    assert [d["name"] for d in data["dims"]] == [d.name for d in model.dims]


def test_variants_become_top_level_groups() -> None:
    doc = load_example("orders.variants")
    model = doc.model()
    data = doc.view_payload()
    ids = {v.id for v in model.variants}
    top = [g for g in data["groups"] if g["parent"] is None]
    assert {g["id"] for g in top} == ids and all(g["kind"] == "variant" for g in top)
    for variant in model.variants:
        g = group(data, variant.id)
        assert g["label"] == variant.label and g["sublabel"] == variant.note
        inside = [n for n in data["nodes"] if n["variant"] == variant.id]
        assert g["summary"]["nodes"] == len(inside) == len(variant.model.nodes)
        assert all(variant.id in n["groups"] for n in inside)
        assert all(n["id"].startswith(f"{variant.id}/") for n in inside)
        for inner in variant.model.groups:
            sub = group(data, f"{variant.id}/{inner.id}")
            assert sub["kind"] == inner.kind
            assert sub["parent"] in {variant.id} | {
                f"{variant.id}/{other.id}" for other in variant.model.groups
            }
    for edge in data["edges"]:
        assert edge["source"].split("/")[0] == edge["target"].split("/")[0] == edge["variant"]


def test_variant_collapsed_ids() -> None:
    doc = load_example("orders.variants")
    data = doc.view_payload(collapsed=["total_first"])
    assert group(data, "total_first")["collapsed"] is True
    with pytest.raises(ValueError, match="no group 'nope'"):
        doc.view_payload(collapsed=["nope"])


# ------------------------------------------------------------------ groups


def flow_with_groups(*groups: tuple[str, list[str]]) -> dt.Flow:
    flow = dt.Flow("Groups (synthetic)", id="groups")
    flow.data("a", dims=["x"])
    for name in "bcde":
        flow.data(name, dims=["x", "y"] if name == "e" else ["x"], inputs=["a"])
    for gid, members in groups:
        flow.each_of(gid, members, id=gid)
    return flow


def test_nesting_is_derived_from_member_sets() -> None:
    flow = flow_with_groups(
        ("outer", ["a", "b", "c", "d"]), ("inner", ["b", "c"]), ("tiny", ["c"]), ("other", ["e"])
    )
    data = flow.view_payload()
    assert group(data, "inner")["parent"] == "outer"
    assert group(data, "tiny")["parent"] == "inner"
    assert group(data, "outer")["parent"] is None and group(data, "other")["parent"] is None
    assert node(data, "c")["parent"] == "tiny"
    assert node(data, "c")["groups"] == ["tiny", "inner", "outer"]
    assert node(data, "a")["groups"] == ["outer"]
    assert node(data, "e")["parent"] == "other"
    assert group(data, "outer")["members"] == ["a", "d", "inner"]
    assert group(data, "inner")["members"] == ["b", "tiny"]
    assert group(data, "tiny")["members"] == ["c"]
    assert [group(data, g)["summary"]["nodes"] for g in ("outer", "inner", "tiny", "other")] == [
        4,
        2,
        1,
        1,
    ]


def test_parent_is_the_smallest_container_and_ties_follow_spec_order() -> None:
    flow = flow_with_groups(
        ("wide", ["a", "b", "c", "d", "e"]),
        ("first", ["a", "b", "c"]),
        ("second", ["a", "b", "d"]),
        ("small", ["a", "b"]),
    )
    data = flow.view_payload()
    assert group(data, "small")["parent"] == "first"  # both hold it with size 3. First wins
    assert group(data, "first")["parent"] == "wide"
    assert group(data, "wide")["parent"] is None


def test_overlap_without_containment_gives_each_node_one_parent() -> None:
    flow = flow_with_groups(("big", ["a", "b", "c"]), ("small", ["c", "d"]), ("tied", ["c", "e"]))
    data = flow.view_payload()
    # c is in three groups, the smaller ones win, the tie goes to the first in the spec
    assert node(data, "c")["parent"] == "small"
    assert node(data, "c")["groups"] == ["small"]
    assert node(data, "a")["parent"] == "big"
    owners: dict[str, list[str]] = {}
    for g in data["groups"]:
        for member in g["members"]:
            owners.setdefault(member, []).append(g["id"])
    assert all(len(v) == 1 for v in owners.values())
    assert {n["id"] for n in data["nodes"]} <= set(owners)
    assert group(data, "big")["members"] == ["a", "b"]
    assert group(data, "small")["members"] == ["c", "d"]
    assert group(data, "tied")["members"] == ["e"]
    assert all(group(data, g)["parent"] is None for g in ("big", "small", "tied"))
    assert group(data, "tied")["summary"]["nodes"] == 1


def test_equal_member_sets_are_siblings_and_the_first_wins() -> None:
    flow = flow_with_groups(("one", ["b", "c"]), ("two", ["b", "c"]))
    data = flow.view_payload()
    assert group(data, "two")["parent"] is None and group(data, "one")["parent"] is None
    assert node(data, "b")["parent"] == "one"
    assert group(data, "two")["members"] == []


def test_group_summary_dims_follow_flow_order_and_status() -> None:
    flow = flow_with_groups(("s", ["a", "e"]))
    flow.bind("a", BoundData("ZARR", "a.zarr", sizes={"x": 3}))
    flow.check("covers", "warn", node="a")
    flow.check("fine", "ok", node="e")
    data = flow.view_payload()
    summary = group(data, "s")["summary"]
    assert [d["name"] for d in summary["dims"]] == ["x", "y"]
    assert summary["status"] == "warn" and summary["nodes"] == 2
    assert flow_with_groups(("s", ["a"])).view_payload()["groups"][0]["summary"]["status"] is None


def test_default_member_and_collapsed() -> None:
    flow = flow_with_groups()
    flow.one_of("pick", ["b", "c"], id="pick", default="c")
    data = flow.view_payload(collapsed=["pick"])
    pick = group(data, "pick")
    assert pick["kind"] == "one_of" and pick["default"] == "c" and pick["collapsed"] is True
    assert [b["text"] for b in node(data, "c")["badges"]] == ["default"]
    assert node(data, "b")["badges"] == []
    with pytest.raises(ValueError, match="no group 'x'"):
        flow.view_payload(collapsed=["x"])


# ------------------------------------------------------------------ nodes, badges, sections


def rich_flow() -> dt.Flow:
    flow = dt.Flow(
        "Rich (synthetic)",
        id="rich",
        description="One line of description.",
        dimensions={"hier": {"size": 10, "label": "region", "symbol": "r"}},
        provenance={
            "repository": "example/repo",
            "commit": "abc1234",
            "paths": ["a.py", "b.py"],
            "url": "https://example.org/repo",
            "note": "Synthetic.",
        },
    )
    w = flow.data(
        "weights",
        dims=["hier", "gid"],
        glyph="matrix",
        normalization="per_source",
        units="share",
        format="NetCDF",
        dtype="float32",
        meta={"owner": "me", "count": 3, "flags": {"b": [1, 2], "a": True}},
        notes=["First note.", "Second note."],
    )
    x = flow.data("leaves", dims=["hier", "year"])
    op = flow.op(
        "apply",
        [x, w],
        contract={"hier": "gid"},
        symbol="Σ",
        op="weighted contraction",
        formula="y = sum(w x)",
        code={"path": "src/apply.py", "call": "apply.run", "language": "python", "lines": "1-9"},
    )
    out = flow.data("out", inputs=[op])
    flow.external("service", [out], system="Slurm", dims=["gid"])
    flow.note("A flow note.")
    flow.notation("w[r, g]", "y[g] = sum_r w[r, g] x[r]")
    return flow


def test_node_defaults_and_presentation() -> None:
    data = rich_flow().view_payload()
    assert node(data, "weights")["shape"] == "card" and node(data, "apply")["shape"] == "pill"
    assert node(data, "service")["shape"] == "document"
    assert node(data, "apply")["symbol"] == "Σ" and node(data, "weights")["symbol"] is None
    assert [b["text"] for b in node(data, "weights")["badges"]] == ["per source"]
    assert [b["text"] for b in node(data, "service")["badges"]] == ["external"]
    assert node(data, "weights")["face"] == [
        {"key": "units", "value": "share", "mono": False, "copyable": False, "tone": None}
    ]
    assert node(data, "apply")["face"][0]["key"] == "op"
    assert node(data, "apply")["input_dims"] is not None
    assert [n["glyph"]["name"] for n in data["nodes"]] == [
        "matrix",
        "tensor",
        "op",
        "tensor",
        "external",
    ]
    assert all(n["type"] is None and n["block"] is None for n in data["nodes"])


def test_node_sections_in_order() -> None:
    data = rich_flow().view_payload()
    ids = lambda n: [s["id"] for s in node(data, n)["sections"]]  # noqa: E731
    assert ids("weights") == ["overview", "dims", "attributes", "notes"]
    assert ids("apply") == ["overview", "dims", "transform", "formula", "notation", "code"]
    assert ids("out") == ["overview", "dims"]
    notation = section(node(data, "apply"), "notation")
    assert notation["kind"] == "code" and notation["text"] == "Σ"  # the source of the operator art
    overview = {r["key"]: r for r in section(node(data, "weights"), "overview")["rows"]}
    assert list(overview) == [
        "kind",
        "id",
        "label",
        "units",
        "format",
        "dtype",
        "normalization",
    ]
    assert overview["id"]["mono"] and overview["id"]["copyable"]
    assert overview["normalization"]["value"] == "per source"
    attributes = section(node(data, "weights"), "attributes")["rows"]
    assert {r["key"]: r["value"] for r in attributes} == {
        "owner": "me",
        "count": "3",
        "flags": '{"a":true,"b":[1,2]}',
    }
    notes = section(node(data, "weights"), "notes")
    assert notes["kind"] == "text" and notes["text"] == "First note.\n\nSecond note."
    code = {r["key"]: r for r in section(node(data, "apply"), "code")["rows"]}
    assert code["path"]["copyable"] and code["call"]["mono"] and not code["call"]["copyable"]
    assert section(node(data, "apply"), "code")["title"] == "Implementation"
    transform = section(node(data, "apply"), "transform")
    assert transform["kind"] == "changes" and transform["art"]["name"] == "lanes"
    kinds = {(c["dim"], c["kind"]) for c in transform["changes"]}
    assert ("hier", "contract") in kinds and ("gid", "target") in kinds
    assert section(node(data, "apply"), "formula")["text"] == "y = sum(w x)"


def test_edge_and_group_and_document_sections() -> None:
    flow = rich_flow()
    flow.stage("Stage one", ["weights", "leaves"], id="s1")
    data = flow.view_payload()
    edge = next(e for e in data["edges"] if e["key"] == "weights->apply")
    overview = {r["key"]: r for r in section(edge, "overview")["rows"]}
    assert overview["key"]["copyable"] and overview["from"]["value"] == "weights"
    assert [d["name"] for d in section(edge, "dims")["dims"]] == ["hier", "gid"]
    s1 = group(data, "s1")
    rows = {r["key"]: r["value"] for r in section(s1, "overview")["rows"]}
    assert rows == {"kind": "stage", "id": "s1", "label": "Stage one", "members": "2"}
    flow_order = [d.name for d in flow.model().dims]
    assert [d["name"] for d in section(s1, "dims")["dims"]] == [
        n for n in flow_order if n in {"hier", "year", "gid"}
    ]
    assert [s["id"] for s in data["sections"]] == ["provenance", "description", "notes", "notation"]
    prov = section(data, "provenance")["rows"]
    mono = {(r["key"], r["value"]): (r["mono"], r["copyable"]) for r in prov}
    assert mono[("repository", "example/repo")] == (True, True)
    assert mono[("commit", "abc1234")] == (True, True)
    assert mono[("path", "a.py")] == (True, True) and mono[("path", "b.py")] == (True, True)
    assert mono[("url", "https://example.org/repo")] == (False, False)
    assert section(data, "notation")["kind"] == "code"
    assert section(data, "notation")["text"] == "w[r, g]\ny[g] = sum_r w[r, g] x[r]"
    assert data["schematic"] is True and data["caveats"] == []


def test_options_and_themes() -> None:
    flow = rich_flow()
    data = flow.view_payload(
        theme="dark", direction="TB", face_style="compact", minimap=False, inspector=False
    )
    options = data["options"]
    assert (options["direction"], options["face"], options["theme"]) == ("TB", "compact", "dark")
    assert (options["minimap"], options["inspector"], options["detail"]) == (False, False, "full")
    assert flow.view_payload(theme="print")["options"]["theme"] == "print"
    assert flow.view_payload(theme="light")["options"]["theme"] == "paper"
    paper, dark = data["themes"]["paper"], data["themes"]["dark"]
    assert "name" not in paper and paper["min_size"] == dark["min_size"] == 11.0
    assert set(paper["fonts"]) == {"sans", "math", "mono"}
    assert {"spatial", "time", "ensemble", "other"} <= set(paper["roles"])
    assert paper["roles"]["time"]["dash"] != ""
    assert paper["colors"]["canvas"] != dark["colors"]["canvas"]
    state = flow.view_payload(state={"selected": "apply", "collapsed": []})["state"]
    assert state["selected"] == "apply" and state["theme"] is None
    assert state["version"] == "0.3"
    with pytest.raises(ValueError, match="unknown theme"):
        build_view(flow.model(), theme="neon")


def test_layout_name_is_a_style_hint() -> None:
    flow = rich_flow()
    first = flow.view_payload()["options"]
    assert (first["face"], first["direction"]) == ("card", "LR")
    from okasa.view.build import view_options

    assert view_options("compute", {}) == {"face": "compact", "direction": "LR"}
    assert view_options("blocks", {})["face"] == "block"
    assert view_options("compute", {"direction": "TB"})["direction"] == "TB"
    assert view_options("lanes", {"face_style": "compact"})["face"] == "compact"
    assert (
        view_options("lanes", {"theme": "dark", "detail": "full", "width": 700})["theme"] == "dark"
    )
    with pytest.raises(ValueError, match="unknown option 'zzz'"):
        view_options("lanes", {"zzz": 1})


def test_inspect_mode_shows_the_bound_file() -> None:
    pytest.importorskip("xarray")
    import tempfile

    from tests.data_fixtures import write_leaves_zarr

    flow = dt.Flow("Bound (synthetic)", id="bound")
    flow.data("leaves", dims=["hierid", "year", "batch", "gcm", "rcp"])
    with tempfile.TemporaryDirectory() as folder:
        flow.bind("leaves", write_leaves_zarr(Path(folder)))
        flow.check("covers", "ok", node="leaves")
        data = flow.view_payload()
    item = node(data, "leaves")
    assert data["mode"] == "inspect" and item["status"] == "ok"
    assert [b["text"] for b in item["badges"]] == ["ZARR"]
    chunks = {d["name"]: d["chunks"] for d in item["dims"]}
    assert chunks["hierid"] == 10 and chunks["rcp"] == 1
    rows = {r["key"]: r for r in section(item, "file")["rows"]}
    assert rows["format"]["value"] == "ZARR" and rows["path"]["copyable"] and rows["path"]["mono"]
    assert rows["lazy"]["value"].startswith("yes")
    assert "bytes" in rows["in memory"]["value"] and "bytes" in rows["on disk"]["value"]
    assert rows["variables"]["value"] == "rebased, scale"
    assert [s["id"] for s in item["sections"]][-2:] == ["file", "checks"]
    assert data["checks"] and data["sections"][-1]["id"] == "checks"
    # concept mode drops the file
    assert node(flow.view_payload(mode="concept"), "leaves")["badges"] == []


def test_building_computes_nothing(tmp_path: Path) -> None:
    pytest.importorskip("xarray")
    dask_callbacks = pytest.importorskip("dask.callbacks")
    from tests.data_fixtures import write_leaves_zarr

    class NoCompute(dask_callbacks.Callback):  # type: ignore[misc]
        def _start(self, dsk: Any) -> None:
            raise AssertionError("a dask compute was started")

    flow = dt.Flow("Bound (synthetic)", id="bound")
    flow.data("leaves", dims=["hierid", "year", "batch", "gcm", "rcp"])
    flow.bind("leaves", write_leaves_zarr(tmp_path))
    with NoCompute():
        data = flow.view_payload()
    text = json.dumps(data)
    assert len(text) < 60_000  # metadata and small summaries only


# ------------------------------------------------------------------ determinism


def digest(payload: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False).encode()).hexdigest()


def test_two_builds_are_equal(example: dt.Flow | dt.VariantSet) -> None:
    assert json.dumps(example.view_payload()) == json.dumps(example.view_payload())


def test_equal_across_hash_seeds() -> None:
    code = (
        "import hashlib, json, okasa as dt\n"
        "doc = dt.load('docs/tutorial/orders.variants.yaml')\n"
        "data = doc.view_payload()\n"
        "print(hashlib.sha256(json.dumps(data, ensure_ascii=False).encode()).hexdigest())\n"
    )
    seen = set()
    for seed in ("0", "1", "4242"):
        env = {**os.environ, "PYTHONHASHSEED": seed}
        done = subprocess.run(
            [sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True
        )
        assert done.returncode == 0, done.stderr
        seen.add(done.stdout.strip())
    assert len(seen) == 1
    assert seen == {digest(load_example("orders.variants").view_payload())}


def test_no_absolute_paths_or_timestamps(example: dt.Flow | dt.VariantSet) -> None:
    text = json.dumps(example.view_payload())
    assert str(ROOT) not in text and "/Users/" not in text


# ------------------------------------------------------------------ contract rules


def edge_flow() -> dt.Flow:
    flow = dt.Flow("Edges (synthetic)", id="edges")
    a = flow.data("a", dims=["x"])
    f = flow.op("f", [a], reduce="x", symbol="f", id="f")
    g = flow.op("g", [], symbol="g", id="g")
    h = flow.op("h", [], symbol="h", id="h")
    k = flow.op("k", [], symbol="k", id="k")
    flow.connect(f, g, dependency="afterok")
    flow.connect(f, h, dependency="afterany")
    flow.connect(g, k, dependency="afternotok")
    flow.connect(h, k, kind="control")
    flow.connect(a, k, kind="reference")
    return flow


def test_edge_lines_and_tones_are_set_by_python() -> None:
    data = edge_flow().view_payload()
    by_key = {e["key"]: e for e in data["edges"]}
    style = {k: (e["line"], e["tone"], e["label"], e["dependency"]) for k, e in by_key.items()}
    assert style["a->f"] == ("solid", None, None, None)
    assert style["f->g"] == ("solid", None, "afterok", "afterok")
    assert style["f->h"] == ("dashed", None, "afterany", "afterany")
    assert style["g->k"] == ("double", "fail", "afternotok", "afternotok")
    assert style["h->k"] == ("dashed", None, None, None)
    assert style["a->k"] == ("dotted", None, None, None)
    assert by_key["a->f"]["dims"] == ["x"]
    assert all(by_key[k]["dims"] == [] for k in ("f->g", "g->k", "a->k"))


def test_changes_say_where_a_dimension_starts_and_ends() -> None:
    flow = dt.Flow("Changes (synthetic)", id="changes")
    a = flow.data("a", dims=["x", "y"])
    flow.op("f", [a], reduce="y", introduce=["z"], symbol="f", id="f")
    changes = {c["dim"]: c for c in node(flow.view_payload(), "f")["changes"]}
    assert (changes["y"]["starts"], changes["y"]["ends"]) == (False, True)
    assert (changes["z"]["starts"], changes["z"]["ends"]) == (True, False)


def test_payload_validator_names_the_offending_id() -> None:
    data = rich_flow().view_payload()
    flow = flow_with_groups(("g", ["a", "b"]))
    good = flow.view_payload()

    def broken(change: Any, base: dict[str, Any] = good) -> dict[str, Any]:
        copy: dict[str, Any] = json.loads(json.dumps(base))
        change(copy)
        return copy

    cases = {
        "duplicate node id 'a'": lambda d: d["nodes"].append(dict(d["nodes"][0])),
        "'g' is used by a node and by a group": lambda d: d["nodes"][0].update(id="g"),
        "edge 'a->b': end 'zz' is not a node id": lambda d: d["edges"][0].update(target="zz"),
        "member 'zz' is not a node or a group": lambda d: d["groups"][0]["members"].append("zz"),
        "parent 'zz' is not a group id": lambda d: d["nodes"][0].update(parent="zz"),
        "parent is None but it is a member of 'g'": lambda d: d["nodes"][0].update(parent=None),
        "uses asset 'nokey', which is missing": lambda d: d["nodes"][0]["glyph"]["assets"].update(
            paper="nokey"
        ),
        "has an asset for theme 'paper', which is not carried": lambda d: d["themes"].pop("paper"),
        "options.theme: theme 'neon' is not carried": lambda d: d["options"].update(theme="neon"),
        "state.collapsed: 'a' is not a group id": lambda d: d["state"].update(collapsed=["a"]),
        "state.selected: 'zz' is not": lambda d: d["state"].update(selected="zz"),
    }
    from pydantic import ValidationError

    for message, change in cases.items():
        with pytest.raises(ValidationError, match=re.escape(message)):
            ViewPayload.model_validate(broken(change))
    assert ViewPayload.model_validate(broken(lambda d: d["state"].update(selected="a->b")))
    assert ViewPayload.model_validate(broken(lambda d: d["state"].update(selected="g")))
    assert data["nodes"]


def test_the_page_payload_carries_the_static_figure_of_the_layout() -> None:
    flow = dt.load(ROOT / "examples" / "slurm_followup" / "spec.yaml")
    data = flow.view_payload("hpc-plan", figure=True, detail="minimal")
    payload = ViewPayload.model_validate(data)
    assert payload.figure_layout == "hpc-plan" and payload.figure is not None
    assert list(payload.figure.assets) == list(payload.themes)  # one figure per carried theme
    light = payload.assets[payload.figure.assets["paper"]]
    dark = payload.assets[payload.figure.assets["dark"]]
    # The figure is the static render with the ink of each formula painted in (the viewer
    # keeps no ``color`` attribute, so a figure for one theme must not depend on it).
    assert light == bake(flow.to_svg(layout="hpc-plan", detail="minimal", theme="light"))
    assert dark == bake(flow.to_svg(layout="hpc-plan", detail="minimal", theme="dark"))
    schema = payload.assets[payload.figure.assets["schema"]]
    assert schema == bake(flow.to_svg(layout="hpc-plan", detail="minimal", theme="schema"))
    assert "currentColor" not in light + dark + schema
    assert light != dark and payload.figure.width > 100
    # options that only the graph reads do not reach the static figure
    again = flow.view_payload("hpc-plan", figure=True, detail="minimal", face="compact")
    assert again["figure"] == data["figure"]
    # hpc-plan has its own direction option, so the static figure reads it
    tall = flow.view_payload("hpc-plan", figure=True, detail="minimal", direction="TB")
    assert tall["figure"] != data["figure"]
    assert flow.view_payload()["figure"] is None


def test_a_layout_that_cannot_draw_the_flow_is_refused_for_the_page_too() -> None:
    flow = dt.load(ROOT / "examples" / "quickstart" / "spec.yaml")
    with pytest.raises(ValueError, match="needs execution or storage facts"):
        flow.to_html(layout="hpc-plan")


def test_run_badges_tell_the_truth_about_failures() -> None:
    folder = ROOT / "examples" / "slurm_followup"
    flow = dt.load(folder / "spec.yaml")
    assert isinstance(flow, dt.Flow)
    flow.bind_runs(folder / "runs.json")
    data = flow.view_payload()
    nodes = {n["id"]: n for n in data["nodes"]}
    surge = {b["text"]: b["tone"] for b in nodes["surge"]["badges"]}
    assert surge["3 of 4 completed"] == "neutral", "no check mark when a task failed"
    assert surge["1 of 4 failed"] == "fail"
    assert {b["text"]: b["tone"] for b in nodes["annotate"]["badges"]}["completed"] == "ok"
    assert data["badges"][0]["text"] == "synthetic run records"
