"""Excalidraw export: structure, bindings, semantics, paths, determinism and library."""

from __future__ import annotations

import json
import math
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from okasa.backends._paths import flatten_path, simplify
from okasa.backends.excalidraw import dumps_excalidraw, glyph_library, to_excalidraw
from okasa.glyphs import available_glyphs
from okasa.layouts import layouts_for
from okasa.render import build_scene
from okasa.scene.primitives import Box, Group, Scene, Span, Viewport
from okasa.shapes import SHAPES
from okasa.spec import load_spec
from tests.unit.v02_copies import example_spec

ROOT = Path(__file__).resolve().parents[2]
EXAMPLES = ROOT / "examples"

COMMON: dict[str, type | tuple[type, ...]] = {
    "id": str,
    "type": str,
    "x": (int, float),
    "y": (int, float),
    "width": (int, float),
    "height": (int, float),
    "angle": (int, float),
    "strokeColor": str,
    "backgroundColor": str,
    "fillStyle": str,
    "strokeWidth": (int, float),
    "strokeStyle": str,
    "roughness": int,
    "opacity": int,
    "groupIds": list,
    "seed": int,
    "version": int,
    "versionNonce": int,
    "isDeleted": bool,
    "boundElements": (list, type(None)),
    "updated": (int, float),
    "locked": bool,
}
NULLABLE = ("frameId", "roundness", "link", "index")
TEXT = ("text", "originalText", "fontSize", "fontFamily", "textAlign", "verticalAlign")
LINE = ("points", "lastCommittedPoint", "startBinding", "endBinding")
FONTS = {1, 2, 3, 5, 6, 7, 8, 9}


def scene_of(example: str, layout: str | None = None) -> Scene:
    return build_scene(load_spec(example_spec(example)), layout)


@pytest.fixture(scope="module")
def method() -> Scene:
    return scene_of("method_stages", "graph")


@pytest.fixture(scope="module")
def method_doc(method: Scene) -> dict[str, Any]:
    return to_excalidraw(method)


def by_id(doc: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {e["id"]: e for e in doc["elements"]}


def edge_groups(scene: Scene) -> list[Group]:
    return [
        item
        for item, _, _ in scene.walk()
        if isinstance(item, Group)
        and item.role == "edge"
        and item.data.get("source")
        and item.data.get("target")
    ]


def check_structure(doc: dict[str, Any]) -> None:
    assert doc["type"] == "excalidraw"
    assert doc["version"] == 2
    assert doc["source"].startswith("okasa")
    assert "http" not in doc["source"]
    assert doc["files"] == {}
    assert isinstance(doc["appState"]["viewBackgroundColor"], str)
    els = doc["elements"]
    ids = [e["id"] for e in els]
    assert len(ids) == len(set(ids)), "duplicate ids"
    index = set(ids)
    uses: dict[str, int] = {}
    for e in els:
        for key, kind in COMMON.items():
            assert isinstance(e[key], kind), (e["type"], key, e[key])
        for key in NULLABLE:
            assert key in e
        assert e["type"] in {"rectangle", "ellipse", "line", "arrow", "text"}
        assert e["fillStyle"] == "solid"
        assert e["strokeStyle"] in {"solid", "dashed", "dotted"}
        assert e["roughness"] in {0, 1, 2}
        assert 0 <= e["opacity"] <= 100
        assert e["strokeWidth"] > 0
        for g in e["groupIds"]:
            uses[g] = uses.get(g, 0) + 1
        if e["type"] == "text":
            for key in TEXT:
                assert key in e
            assert e["fontFamily"] in FONTS
            assert e["textAlign"] in {"left", "center", "right"}
            assert e["verticalAlign"] in {"top", "middle", "bottom"}
            assert e["lineHeight"] > 0
            assert isinstance(e["autoResize"], bool)
            assert e["text"].strip() and e["text"] == e["originalText"]
            cid = e["containerId"]
            assert cid is None or cid in index
        if e["type"] in {"line", "arrow"}:
            for key in LINE:
                assert key in e
            assert e["points"][0] == [0, 0]
            assert len(e["points"]) >= 2
            assert e["endArrowhead"] in {None, "arrow"} and e["startArrowhead"] is None
        if e["type"] == "arrow":
            assert e["elbowed"] is False
            assert len(e["points"]) <= 12
        for side in ("startBinding", "endBinding"):
            binding = e.get(side)
            if binding:
                assert binding["elementId"] in index
                assert set(binding) == {"elementId", "focus", "gap"}
                assert -1 <= binding["focus"] <= 1 and binding["gap"] >= 1
        for b in e["boundElements"] or []:
            assert b["id"] in index and b["type"] in {"arrow", "text"}
    # rule: a group id is used by at least two elements, a group of one is not written
    assert all(n >= 2 for n in uses.values()), "single-member group"


def check_bindings(doc: dict[str, Any]) -> None:
    els = by_id(doc)
    for e in els.values():
        for side in ("startBinding", "endBinding"):
            if e.get(side):
                shape = els[e[side]["elementId"]]
                assert {"id": e["id"], "type": "arrow"} in shape["boundElements"]
        for b in e["boundElements"] or []:
            if b["type"] == "arrow":
                arrow = els[b["id"]]
                ends = [
                    (arrow.get(s) or {}).get("elementId") for s in ("startBinding", "endBinding")
                ]
                assert e["id"] in ends


# -- structure and semantics


def test_structure_and_bindings(method_doc: dict[str, Any]) -> None:
    check_structure(method_doc)
    check_bindings(method_doc)


def test_round_trip(method_doc: dict[str, Any]) -> None:
    text = dumps_excalidraw(method_doc)
    assert json.loads(text) == method_doc
    assert text.endswith("}\n") and text.startswith('{\n  "type"')


@pytest.mark.parametrize(
    "example",
    sorted(
        p.parent.name
        for p in EXAMPLES.glob("*/spec.yaml")
        if "kind: flow" in p.read_text(encoding="utf-8")
    ),
)
def test_graph_examples(example: str) -> None:
    spec = load_spec(EXAMPLES / example / "spec.yaml")
    try:
        scene = build_scene(spec, "graph")
    except ValueError as error:
        pytest.skip(str(error))
    doc = to_excalidraw(scene)
    check_structure(doc)
    check_bindings(doc)
    els = doc["elements"]
    bound = [e for e in els if e["type"] == "arrow" and e["startBinding"] and e["endBinding"]]
    assert len(bound) == len(edge_groups(scene)) > 0
    marked = [e for e in els if e.get("customData", {}).get("okasa", {}).get("role") == "container"]
    containers = {
        e["customData"]["okasa"]["node"]: e for e in marked if "node" in e["customData"]["okasa"]
    }
    frames = {
        e["customData"]["okasa"]["frame"] for e in marked if "frame" in e["customData"]["okasa"]
    }
    merged = {g.data["group"] for g in edge_groups(scene) if g.data.get("group")}
    assert frames == merged, "every merged one_of edge binds to an invisible frame container"
    nodes = set(scene.node_boxes())
    assert nodes <= set(containers)
    for c in containers.values():
        assert c["strokeColor"] == "transparent" and c["backgroundColor"] == "transparent"
        assert c["groupIds"], "container sits inside its node group"
    assert all(e["id"].startswith("node-") for e in containers.values())
    # the container comes first inside the node group
    first: dict[str, str] = {}
    for e in els:
        if e["groupIds"] and e["groupIds"][0] not in first:
            first[e["groupIds"][0]] = e["id"]
    assert {c["id"] for c in containers.values()} <= set(first.values())
    texts = [e["text"] for e in els if e["type"] == "text"]
    for t, _ in scene.texts():
        if isinstance(t.text, str):
            if t.text.strip():
                assert t.text in texts, t.text
        else:
            for span in t.text:
                if span.text.strip():
                    assert span.text in texts, span.text


def test_edge_arrow_ends_near_nodes(method: Scene, method_doc: dict[str, Any]) -> None:
    els = by_id(method_doc)
    for e in els.values():
        if e["type"] != "arrow" or not e["endBinding"]:
            continue
        box = els[e["endBinding"]["elementId"]]
        x, y = e["x"] + e["points"][-1][0], e["y"] + e["points"][-1][1]
        assert box["x"] - 30 <= x <= box["x"] + box["width"] + 30
        assert box["y"] - 30 <= y <= box["y"] + box["height"] + 30


def test_edge_labels_stay_free() -> None:
    scene = Scene(title="labels")
    for i, name in enumerate(("a", "b")):
        g = scene.group(node=name, role="node")
        g.rect(100 * i, 0, 40, 20, fill="#fff", stroke="#000")
        g.text(100 * i + 20, 14, name, anchor="middle")
    edge = scene.group(role="edge", data={"source": "a", "target": "b"})
    edge.line(40, 10, 100, 10, stroke="#000")
    edge.arrow_head(100, 10, 0.0, fill="#000")
    edge.text(70, 5, "label", anchor="middle")
    doc = to_excalidraw(scene)
    check_structure(doc)
    check_bindings(doc)
    els = doc["elements"]
    label = next(e for e in els if e["type"] == "text" and e["text"] == "label")
    assert label["groupIds"] == []
    arrows = [e for e in els if e["type"] == "arrow"]
    assert len(arrows) == 1 and arrows[0]["endArrowhead"] == "arrow"
    assert arrows[0]["startBinding"]["elementId"] != arrows[0]["endBinding"]["elementId"]
    assert len([e for e in els if e["type"] == "line"]) == 0  # head polygon is not exported


def test_edge_to_frame_binds_to_frame_container() -> None:
    scene = Scene(title="frame")
    n = scene.group(node="a", role="node")
    n.rect(0, 0, 40, 20, fill="#fff", stroke="#000")
    frame = scene.group(role="group", id="box", data={"kind": "one_of"})
    frame.rect(100, -10, 80, 60, stroke="#000", dash="4 3")
    e = scene.group(role="edge", data={"source": "a", "target": "box", "group": "box"})
    e.line(40, 10, 100, 10, stroke="#000")
    doc = to_excalidraw(scene)
    check_bindings(doc)
    arrow = next(x for x in doc["elements"] if x["type"] == "arrow")
    target = by_id(doc)[arrow["endBinding"]["elementId"]]
    assert (target["x"], target["width"]) == (100, 80)


# -- layouts


@pytest.mark.parametrize("layout", layouts_for("flow"))
def test_every_flow_layout_exports(layout: str) -> None:
    for example in ("aggregation", "surge_array"):
        try:
            scene = scene_of(example, layout)
        except ValueError:
            continue
        doc = to_excalidraw(scene)
        check_structure(doc)
        check_bindings(doc)
        assert doc["elements"]
        assert json.loads(dumps_excalidraw(doc)) == doc
        return
    pytest.skip(f"layout {layout} needs facts that no small example has")


@pytest.mark.parametrize("layout", layouts_for("variants"))
def test_every_variant_layout_exports(layout: str) -> None:
    doc = to_excalidraw(scene_of("pipeline_variants", layout))
    check_structure(doc)
    check_bindings(doc)
    assert doc["elements"]


def test_lanes_has_no_containers() -> None:
    doc = to_excalidraw(scene_of("surge_array", "lanes"))
    assert not [e for e in doc["elements"] if e.get("customData")]


# -- styles, scale, determinism


def test_styles(method: Scene) -> None:
    clean, hand = to_excalidraw(method), to_excalidraw(method, style="hand")
    assert {e["roughness"] for e in clean["elements"]} == {0}
    assert {e["roughness"] for e in hand["elements"]} == {1}
    fonts = lambda d: {e["fontFamily"] for e in d["elements"] if e["type"] == "text"}  # noqa: E731
    assert fonts(clean) == {2, 3}
    assert fonts(hand) == {5, 3}
    with pytest.raises(ValueError, match="unknown style"):
        to_excalidraw(method, style="neon")
    with pytest.raises(ValueError, match="scale"):
        to_excalidraw(method, scale=0)


def test_scale(method: Scene, method_doc: dict[str, Any]) -> None:
    big = to_excalidraw(method, scale=2)
    assert len(big["elements"]) == len(method_doc["elements"])
    for a, b in zip(method_doc["elements"], big["elements"], strict=True):
        assert b["x"] == pytest.approx(2 * a["x"], abs=0.02)
        assert b["width"] == pytest.approx(2 * a["width"], abs=0.02)
        if a["type"] == "text":
            assert b["fontSize"] == pytest.approx(2 * a["fontSize"], abs=0.02)
    check_bindings(big)


def test_background() -> None:
    assert (
        to_excalidraw(Scene(background="#123456"))["appState"]["viewBackgroundColor"] == "#123456"
    )
    assert to_excalidraw(Scene(background=""))["appState"]["viewBackgroundColor"] == "transparent"


def test_deterministic_bytes(method: Scene) -> None:
    assert dumps_excalidraw(to_excalidraw(method)) == dumps_excalidraw(to_excalidraw(method))
    assert dumps_excalidraw(glyph_library()) == dumps_excalidraw(glyph_library())


def test_hash_seed_does_not_matter(tmp_path: Path) -> None:
    code = (
        "import sys\n"
        "from okasa.backends.excalidraw import dumps_excalidraw, to_excalidraw\n"
        "from okasa.render import build_scene\n"
        "from okasa.spec import load_spec\n"
        "s = build_scene(load_spec(sys.argv[1]), 'graph')\n"
        "sys.stdout.write(dumps_excalidraw(to_excalidraw(s)))\n"
    )
    spec = str(example_spec("aggregation"))
    outs = []
    for seed in ("1", "12345"):
        env = {**os.environ, "PYTHONHASHSEED": seed}
        run = subprocess.run(
            [sys.executable, "-c", code, spec], capture_output=True, env=env, check=True
        )
        outs.append(run.stdout)
    assert outs[0] == outs[1]
    here = to_excalidraw(scene_of("aggregation", "graph"))
    assert outs[0].decode("utf-8") == dumps_excalidraw(here)


def test_hostile_text() -> None:
    nasty = [
        "quote \" and ' and \\ backslash",
        "<script>alert(1)</script>",
        "two\nlines",
        "w" * 300,
        "emoji \U0001f9ea and Σ and 中",
    ]
    scene = Scene(title="hostile <&>")
    for i, t in enumerate(nasty):
        scene.text(10, 20 + 20 * i, t)
    doc = to_excalidraw(scene)
    check_structure(doc)
    back = json.loads(dumps_excalidraw(doc))
    assert back == doc
    assert [e["text"] for e in back["elements"]] == nasty
    assert back["elements"][2]["height"] == pytest.approx(2 * 12 * 1.25)


# -- text placement


def test_text_anchors_and_spans() -> None:
    scene = Scene(title="t")
    scene.text(100, 50, "abc", size=10, anchor="start")
    scene.text(100, 50, "abc", size=10, anchor="middle")
    scene.text(100, 50, "abc", size=10, anchor="end")
    scene.text(100, 80, [Span("x", fill="#111"), Span("y", fill="#222")], size=10, family="mono")
    els = to_excalidraw(scene)["elements"]
    start, mid, end = els[:3]
    assert [start["textAlign"], mid["textAlign"], end["textAlign"]] == ["left", "center", "right"]
    assert start["x"] == 100 and end["x"] + end["width"] == pytest.approx(100, abs=0.01)
    assert mid["x"] + mid["width"] / 2 == pytest.approx(100, abs=0.01)
    assert start["y"] < 50 < start["y"] + start["height"]
    x, y = els[3:]
    assert x["groupIds"] == y["groupIds"] and len(x["groupIds"]) == 1
    assert y["x"] == pytest.approx(x["x"] + x["width"], abs=0.02)
    assert x["strokeColor"] == "#111" and y["strokeColor"] == "#222"
    assert x["fontFamily"] == 3 and x["textAlign"] == "left"


def test_rotated_text_keeps_anchor() -> None:
    scene = Scene(title="t")
    scene.text(50, 100, "label", size=10, rotate=-90, anchor="start")
    (el,) = to_excalidraw(scene)["elements"]
    assert el["angle"] == pytest.approx(-math.pi / 2, abs=1e-4)
    cx, cy = el["x"] + el["width"] / 2, el["y"] + el["height"] / 2
    # the run starts at the anchor and reads upward, so the centre lies above it
    assert cy < 100 and abs(cx - 50) < 12


# -- shapes and groups


def test_shape_mapping() -> None:
    scene = Scene(title="shapes", background="#ffffff")
    scene.rect(0, 0, 10, 10, fill="#ff0000", stroke=None, rx=3, opacity=0.5)
    scene.circle(20, 20, 5, stroke="#000", dash="1.5 3.5")
    scene.line(0, 0, 10, 5, stroke="#000", dash="6 3")
    scene.polygon([(0, 0), (10, 0), (5, 8)], fill="#00ff00")
    scene.polygon([(0, 0), (10, 0), (5, 8)], closed=False, stroke="#000")
    scene.rect(0, 0, 4, 4, fill="#000000", sw=1)
    r, c, ln, closed, opened, _ = to_excalidraw(scene)["elements"]
    assert r["type"] == "rectangle" and r["roundness"]["type"] == 3
    assert r["strokeColor"] == "transparent" and r["opacity"] == 50
    assert c["type"] == "ellipse" and (c["x"], c["width"]) == (15, 10)
    assert c["strokeStyle"] == "dotted" and ln["strokeStyle"] == "dashed"
    assert ln["type"] == "line" and ln["points"] == [[0, 0], [10, 5]]
    assert closed["points"][0] == closed["points"][-1] and closed["backgroundColor"] == "#00ff00"
    assert opened["points"][0] != opened["points"][-1]
    assert closed["strokeColor"] == "transparent"


def test_fill_opacity_is_blended() -> None:
    scene = Scene(title="t", background="#ffffff")
    scene.rect(0, 0, 4, 4, fill="#000000", fill_opacity=0.5)
    (el,) = to_excalidraw(scene)["elements"]
    assert el["backgroundColor"] == "#808080" and el["opacity"] == 100


def test_groups_nest_deepest_first_and_singles_collapse() -> None:
    scene = Scene(title="g")
    outer = scene.group(role="panel")
    inner = outer.group(role="glyph")
    inner.rect(0, 0, 5, 5, stroke="#000")
    inner.rect(6, 0, 5, 5, stroke="#000")
    outer.rect(20, 0, 5, 5, stroke="#000")
    lone = scene.group(role="legend")
    lone.rect(40, 0, 5, 5, stroke="#000")
    a, b, c, d = to_excalidraw(scene)["elements"]
    assert len(a["groupIds"]) == 2 and a["groupIds"] == b["groupIds"]
    assert c["groupIds"] == [a["groupIds"][1]]
    assert d["groupIds"] == []


def test_group_offset_and_viewport() -> None:
    scene = Scene(title="o")
    g = scene.group(dx=10, dy=20)
    g.rect(1, 2, 3, 4, stroke="#000")
    g.rect(1, 2, 3, 4, stroke="#000")
    vp = Viewport(x=100, y=100, w=50, h=50, view=Box(0, 0, 10, 20))
    scene.add(vp)
    vp.rect(0, 0, 10, 20, stroke="#000")
    els = to_excalidraw(scene)["elements"]
    assert (els[0]["x"], els[0]["y"]) == (11, 22)
    # 50x50 box, view 10x20: scale 2.5, centred in x
    assert els[2]["height"] == 50 and els[2]["width"] == 25 and els[2]["x"] == 112.5


# -- paths


def flat(points: list[tuple[float, float]]) -> list[float]:
    return [c for pt in points for c in pt]


def pts(d: str, k: int = 0) -> list[tuple[float, float]]:
    return flatten_path(d)[k].points


def test_path_lines_absolute_and_relative() -> None:
    assert pts("M0 0 L10 0 H20 V5") == [(0, 0), (10, 0), (20, 0), (20, 5)]
    assert pts("m1 1 l2 0 h3 v4") == [(1, 1), (3, 1), (6, 1), (6, 5)]
    assert pts("M0,0 10,0 10,10") == [(0, 0), (10, 0), (10, 10)]  # implicit lines
    assert pts("m0 0 10 0 0 10") == [(0, 0), (10, 0), (10, 10)]
    assert flatten_path("M0 0 L5 0 L5 5 Z")[0].closed
    two = flatten_path("M0 0 L1 0 M5 5 L6 5")
    assert [s.points for s in two] == [[(0, 0), (1, 0)], [(5, 5), (6, 5)]]
    assert flatten_path("M0 0 L1 1 z m 2 0 l 1 0")[1].points[0] == (2, 0)  # after z, from start


def test_path_cubic_and_smooth() -> None:
    p = pts("M0 0 C0 10 10 10 10 0")
    assert len(p) == 9 and p[0] == (0, 0) and p[-1] == (10, 0)
    assert p[4] == pytest.approx((5, 7.5))
    rel = pts("m0 0 c0 10 10 10 10 0")
    assert flat(rel) == pytest.approx(flat(p))
    s = pts("M0 0 C0 10 10 10 10 0 S20 -10 20 0")
    assert len(s) == 17 and s[-1] == (20, 0)
    assert s[12] == pytest.approx((15, -7.5))  # reflected control point mirrors the first curve
    assert pts("M0 0 C0 0 5 5 10 0 s 5 5 10 0")[-1] == (20, 0)


def test_path_quadratic_and_smooth() -> None:
    q = pts("M0 0 Q5 10 10 0")
    assert len(q) == 9 and q[4] == pytest.approx((5, 5)) and q[-1] == pytest.approx((10, 0))
    t = pts("M0 0 Q5 10 10 0 T20 0")
    assert t[12] == pytest.approx((15, -5)) and t[-1] == pytest.approx((20, 0))
    assert pts("m0 0 q5 10 10 0 t10 0")[-1] == pytest.approx((20, 0))


def test_path_arcs() -> None:
    half = pts("M0 0 A1 1 0 0 1 2 0")
    assert half[-1] == (2, 0) and len(half) == 9
    assert half[4] == pytest.approx((1, -1))  # sweep 1 runs clockwise on screen: via the top
    low = pts("M0 0 A1 1 0 0 0 2 0")
    assert low[4] == pytest.approx((1, 1))
    rel = pts("m0 0 a1 1 0 0 1 2 0")
    assert flat(rel) == pytest.approx(flat(half))
    packed = pts("M0 0a1 1 0 012 0")  # flags without separators
    assert flat(packed) == pytest.approx(flat(half))
    big = pts("M0 0 A5 5 0 1 1 5 5")  # three quarters of a circle of radius 5
    assert big[-1] == (5, 5)
    assert all(
        math.dist(p, (0, 5)) == pytest.approx(5) or math.dist(p, (5, 0)) == pytest.approx(5)
        for p in big[1:-1]
    )
    scaled = pts("M0 0 A1 1 0 0 1 20 0")  # radii too small: scaled up to a half circle
    assert scaled[4] == pytest.approx((10, -10))
    assert pts("M0 0 A0 5 0 0 1 4 4") == [(0, 0), (4, 4)]  # zero radius is a straight line


def test_path_errors() -> None:
    with pytest.raises(ValueError):
        flatten_path("L 1 2 3")
    assert flatten_path("") == []


def test_simplify() -> None:
    line = [(float(i), 0.0) for i in range(50)]
    assert simplify(line) == [(0.0, 0.0), (49.0, 0.0)]
    curve = [(float(i), math.sin(i / 5) * 20) for i in range(100)]
    out = simplify(curve, 12)
    assert 3 <= len(out) <= 12 and out[0] == curve[0] and out[-1] == curve[-1]


def test_path_item_with_subpaths() -> None:
    scene = Scene(title="p")
    scene.path("M0 0 L10 0 L10 10 M20 0 L30 0", stroke="#000")
    scene.path("M0 0 L10 0 L10 10", fill="#ccc", stroke="#000")
    els = to_excalidraw(scene)["elements"]
    assert [e["type"] for e in els] == ["line"] * 3
    assert els[0]["groupIds"] == els[1]["groupIds"] and len(els[0]["groupIds"]) == 1
    assert els[2]["points"][0] == els[2]["points"][-1]  # a filled path is closed
    assert els[0]["points"][0] != els[0]["points"][-1]


# -- library


def test_library_shape() -> None:
    lib = glyph_library()
    assert lib["type"] == "excalidrawlib" and lib["version"] == 2
    items = lib["libraryItems"]
    names = [*available_glyphs(), *(f"shape {name}" for name in SHAPES)]
    assert [i["name"] for i in items] == names
    ids = [i["id"] for i in items]
    assert len(ids) == len(set(ids))
    seen: set[str] = set()
    for item in items:
        assert item["status"] == "unpublished" and isinstance(item["created"], int)
        doc = {"elements": item["elements"]}
        els = doc["elements"]
        assert els
        element_ids = [e["id"] for e in els]
        assert not seen & set(element_ids)
        seen |= set(element_ids)
        shared = set.intersection(*(set(e["groupIds"]) for e in els))
        assert shared, f"{item['name']}: no group shared by every element"
        caption = item["name"].removeprefix("shape ")
        assert any(e["type"] == "text" and e["text"] == caption for e in els)
        assert all(e["roughness"] == 0 for e in els)
    assert json.loads(dumps_excalidraw(lib)) == lib


def test_library_options() -> None:
    lib = glyph_library("dark", names=["tensor"], style="hand", shapes=False)
    assert [i["name"] for i in lib["libraryItems"]] == ["tensor"]
    with_shapes = glyph_library(names=[], style="clean")
    assert [i["name"] for i in with_shapes["libraryItems"]] == [f"shape {n}" for n in SHAPES]
    assert all(e["roughness"] == 1 for e in lib["libraryItems"][0]["elements"])


def test_library_includes_pack() -> None:
    from okasa.icons import get_pack

    lib = glyph_library(names=[], shapes=False, icons="math")
    items = lib["libraryItems"]
    assert [i["name"] for i in items] == [f"icon math:{name}" for name in get_pack("math").icons]
    raster = items[0]["elements"]
    assert any(e["type"] == "text" and e["text"] == "raster" for e in raster)
    from okasa.themes import load_theme

    ink = load_theme("light").colors.ink
    assert {e["strokeColor"] for e in raster if e["type"] != "text"} == {ink}
    text = dumps_excalidraw(lib)
    assert "currentColor" not in text
    assert text == dumps_excalidraw(glyph_library(names=[], shapes=False, icons="math"))


def test_current_color_takes_the_nearest_group_colour() -> None:
    from okasa.scene.primitives import Rect, Style

    scene = Scene(title="currentColor (synthetic)")
    outer = scene.group(color="#123456")
    outer.add(Rect(0, 0, 10, 10, 0, Style(stroke="currentColor")))
    inner = outer.group(color="#abcdef")
    inner.add(Rect(20, 0, 10, 10, 0, Style(fill="currentColor")))
    plain = scene.group()
    plain.add(Rect(40, 0, 10, 10, 0, Style(stroke="currentColor")))
    rects = [e for e in to_excalidraw(scene)["elements"] if e["type"] == "rectangle"]
    assert [r["strokeColor"] for r in rects] == ["#123456", "transparent", scene.theme.colors.ink]
    assert rects[1]["backgroundColor"] == "#abcdef"


def test_simplify_keeps_the_same_points_at_every_scale() -> None:
    import math

    curve = [(float(i), 9.0 * math.sin(i / 7.0) + (3.0 if i % 11 == 0 else 0.0)) for i in range(90)]
    base = simplify(curve, 12)
    for k in (0.5, 2.0, 3.0):
        scaled = simplify([(k * x, k * y) for x, y in curve], 12, unit=k)
        assert len(scaled) == len(base)
        flat = [v for point in scaled for v in point]
        assert flat == pytest.approx([k * v for point in base for v in point])


@pytest.mark.parametrize("layout", ["graph", "editorial", "blocks", "compute", "method-panels"])
def test_a_scaled_scene_has_the_same_arrows(layout: str) -> None:
    scene = build_scene(load_spec(example_spec("aggregation")), layout)
    one, two = to_excalidraw(scene), to_excalidraw(scene, scale=2)
    assert len(one["elements"]) == len(two["elements"])
    for a, b in zip(one["elements"], two["elements"], strict=True):
        if a["type"] in ("arrow", "line"):
            assert len(a["points"]) == len(b["points"])
            for (ax, ay), (bx, by) in zip(a["points"], b["points"], strict=True):
                assert (bx, by) == pytest.approx((2 * ax, 2 * ay), abs=0.05)
