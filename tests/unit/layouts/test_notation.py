"""The ``notation`` layout and face: the math style. Synthetic fixtures and the example specs."""

from __future__ import annotations

import itertools
import math
import re
import warnings
import xml.etree.ElementTree as ET
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any
from unittest import mock

import pytest

import okasa as dt
from okasa.backends.svg import to_svg
from okasa.cli import main
from okasa.faces import FaceContext, get_face
from okasa.layouts import notation as notation_layout
from okasa.layouts.notation import NotationWarning
from okasa.scene.primitives import Box, Group, Polygon, Rect, Scene, Text
from okasa.scene.primitives import Path as PathItem
from okasa.testing import check_scene, check_svg
from okasa.themes import load_theme
from tests.unit.v02_copies import example_spec

ROOT = Path(__file__).resolve().parents[3]
FIX = ROOT / "tests" / "fixtures" / "notation" / "cil_regionalization.yaml"
PLAN = ROOT / "tests" / "fixtures" / "notation" / "cil_regionalization.plan.yaml"
DSCIM = example_spec("damages")
SVG = "{http://www.w3.org/2000/svg}"


def _flows() -> list[str]:
    out = []
    for path in sorted((ROOT / "examples").glob("*/spec.yaml")):
        if isinstance(dt.load(path), dt.Flow):
            out.append(path.parent.name)
    return out


def scene_of(path: Path, **options: object) -> Scene:
    doc = dt.load(path)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", NotationWarning)
        return doc.scene(theme="math", **options)


def svg_of(path: Path, **options: object) -> str:
    doc = dt.load(path)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", NotationWarning)
        return doc.to_svg(theme="math", **options)


def groups(scene: Scene, role: str) -> Iterator[tuple[Group, float, float]]:
    for item, dx, dy in scene.walk():
        if isinstance(item, Group) and item.role == role:
            yield item, dx, dy


def _walk(group: Group, dx: float = 0.0, dy: float = 0.0) -> Iterator[tuple[object, float, float]]:
    """Every item under a group, with the offset of its parent, as ``Scene.walk``."""
    ox, oy = dx + group.dx, dy + group.dy
    for item in group.children:
        yield item, ox, oy
        if isinstance(item, Group):
            yield from _walk(item, ox, oy)


def _points(d: str, dx: float, dy: float) -> list[tuple[float, float]]:
    """Sample a path of M, L and C commands."""
    tokens = re.findall(r"[MLCQ]|-?\d+(?:\.\d+)?", d)
    out: list[tuple[float, float]] = []
    cursor = (0.0, 0.0)
    i = 0
    while i < len(tokens):
        cmd = tokens[i]
        i += 1
        if cmd in ("M", "L"):
            cursor = (float(tokens[i]) + dx, float(tokens[i + 1]) + dy)
            i += 2
            out.append(cursor)
        elif cmd == "Q":
            c1 = (float(tokens[i]) + dx, float(tokens[i + 1]) + dy)
            cursor = (float(tokens[i + 2]) + dx, float(tokens[i + 3]) + dy)
            i += 4
            out += [c1, cursor]
        elif cmd == "C":
            c = [(float(tokens[i + k]) + dx, float(tokens[i + k + 1]) + dy) for k in (0, 2, 4)]
            i += 6
            a = cursor
            for step in range(1, 21):
                t = step / 20
                u = 1 - t
                w = (u**3, 3 * u * u * t, 3 * u * t * t, t**3)
                ctrl = (a, *c)
                out.append(
                    (sum(k * p[0] for k, p in zip(w, ctrl, strict=True)),
                     sum(k * p[1] for k, p in zip(w, ctrl, strict=True)))
                )  # fmt: skip
            cursor = c[2]
    return out


def _box(group: Group, dx: float, dy: float) -> Box:
    box = group.bbox()
    assert box is not None
    return box.moved(dx, dy)


# ---------------------------------------------------------------- every example


@pytest.mark.parametrize("example", _flows())
@pytest.mark.parametrize("detail", ["full", "minimal"])
def test_every_flow_example_in_math_at_700(example: str, detail: str) -> None:
    scene = scene_of(example_spec(example), detail=detail, width=700)
    assert scene.meta["layout"] == "notation"
    check_scene(scene, max_width=700)
    check_svg(to_svg(scene))
    texts = [t for t, _ in scene.texts()]
    assert min(t.size for t in texts) >= 11.0


@pytest.mark.parametrize("path", [FIX, PLAN])
@pytest.mark.parametrize("detail", ["full", "minimal"])
def test_fixture_renders(path: Path, detail: str) -> None:
    scene = scene_of(path, detail=detail)
    check_scene(scene, max_width=700)
    check_svg(to_svg(scene))
    assert set(scene.node_boxes()) == {n.id for n in dt.load(path).model().nodes}


def test_glyphs_keep_the_floor(monkeypatch: pytest.MonkeyPatch) -> None:
    import okasa.faces.notation as face

    sizes: list[float] = []
    real = face.formula

    def spy(source: str, **kw: object):  # type: ignore[no-untyped-def]
        made = real(source, **kw)  # type: ignore[arg-type]
        if made.box is not None:
            sizes.extend(g.size for g in made.box.glyphs)
        return made

    monkeypatch.setattr(face, "formula", spy)
    for path in (FIX, PLAN, DSCIM):
        for detail in ("full", "minimal"):
            scene_of(path, detail=detail)
    assert sizes and min(sizes) >= 11.0


def test_math_theme_prefers_notation(tmp_path: Path) -> None:
    out = tmp_path / "figure.svg"
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", NotationWarning)
        assert main(["render", str(FIX), "--theme", "math", "-o", str(out)]) == 0
    svg = out.read_text(encoding="utf-8")
    assert 'class="dn-math"' in svg and "Build weights" in svg


# ---------------------------------------------------------------- geometry


@pytest.mark.parametrize("path", [FIX, DSCIM])
@pytest.mark.parametrize("detail", ["full", "minimal"])
def test_headings_never_share_a_row_with_a_signature(path: Path, detail: str) -> None:
    scene = scene_of(path, detail=detail)
    heads = [_box(g, dx, dy) for g, dx, dy in groups(scene, "heading")]
    sigs = [_box(g, dx, dy) for g, dx, dy in groups(scene, "signature")]
    assert heads and sigs
    for h in heads:
        for s in sigs:
            assert s.y2 <= h.y or s.y >= h.y2, f"signature at {s} shares the heading row {h}"


@pytest.mark.parametrize("path", [FIX, PLAN, DSCIM])
@pytest.mark.parametrize("detail", ["full", "minimal"])
def test_no_edge_crosses_a_node_block(path: Path, detail: str) -> None:
    scene = scene_of(path, detail=detail)
    boxes = scene.node_boxes()
    for g, dx, dy in groups(scene, "edge"):
        ends = {g.data.get("source"), g.data.get("target")}
        for child in g.children:
            if not isinstance(child, PathItem):
                continue
            for x, y in _points(child.d, dx + g.dx, dy + g.dy):
                for node, box in boxes.items():
                    if node in ends:
                        continue
                    inside = box.x + 1 < x < box.x2 - 1 and box.y + 1 < y < box.y2 - 1
                    assert not inside, f"edge {g.data['edge']} crosses node {node}"


@pytest.mark.parametrize("path", [FIX, DSCIM])
def test_braces_span_their_members_and_the_tip_sits_in_a_gap(path: Path) -> None:
    scene = scene_of(path, detail="minimal")
    model = dt.load(path).model()
    boxes = scene.node_boxes()
    found = 0
    for g, dx, dy in groups(scene, "brace"):
        group = model.group(g.data["group"])
        brace = _box(g, dx, dy)
        members = [boxes[m] for m in group.members]
        assert brace.x <= min(b.x for b in members) - 5.0
        assert brace.x2 >= max(b.x2 for b in members) + 5.0
        centres = sorted(b.cx for b in members)
        assert all(b - a >= 24.0 for a, b in itertools.pairwise(centres))
        for a, b in itertools.pairwise(members):
            assert b.x - a.x2 >= 23.0, "member blocks keep 24 px between them"
        path_item = next(c for c in g.children if isinstance(c, PathItem))
        pts = _points(path_item.d, dx + g.dx, dy + g.dy)
        tip = max(pts, key=lambda p: abs(p[1] - pts[0][1]))
        k = len(members) // 2
        assert centres[k - 1] < tip[0] < centres[k], "the tip sits in the gap after ⌊n/2⌋"
        found += 1
    assert found >= (2 if path == FIX else 1)


def test_signatures_of_the_fixture() -> None:
    svg = svg_of(FIX, detail="minimal")
    assert 'aria-label="r t b g \\ldots,\\ r a \\to a t b g \\ldots"' in svg
    assert 'aria-label="a t b g \\ldots,\\ g \\to a w q \\ldots"' in svg


# ---------------------------------------------------------------- content


def test_minimal_where_block_and_footer() -> None:
    texts = " ".join(t.plain for t, _ in scene_of(FIX, detail="minimal").texts())
    for words in ("where", "first in", "carried unchanged", "symbols", "operators",
                  "Brace: exactly one branch runs.", "marks the default.", "Sizes are labels.",
                  "Schematic. Positions and lengths carry no size."):  # fmt: skip
        assert words in texts
    assert "definitions" not in texts


def test_full_plan_definitions_where_and_provenance() -> None:
    scene = scene_of(PLAN, detail="full")
    texts = " ".join(t.plain for t, _ in scene.texts())
    for words in ("definitions", "(3a)", "(3b)", "(3c)", "(4a)", "(4b)", "[data] kind = extensive",
                  "[weights] dir · stem · weight", "normalization ?",
                  "marks the configured member. The config does not choose build or fetch.",
                  "Plan of config.synthetic.toml", "24,378 *",
                  "Sizes: |w| [stats] windows."):  # fmt: skip
        assert words in texts, words
    member = [t.plain for g, _, _ in groups(scene, "node") if g.node == "apply_intensive"
              for t in g.children if isinstance(t, Text)]  # fmt: skip
    assert "apply.py" not in member, "a member the config does not choose carries no record"


def test_formula_groups_set_colour_and_label() -> None:
    root = ET.fromstring(svg_of(FIX, detail="minimal", track=["dim:GID_1"]))
    theme = load_theme("math")
    maths = [g for g in root.iter(f"{SVG}g") if g.get("class") == "dn-math"]
    assert maths
    for g in maths:
        assert g.get("color") in (theme.colors.ink, theme.colors.muted)
        assert g.get("role") == "img" and g.get("aria-label")
        for path in g.iter(f"{SVG}path"):
            assert path.get("fill") == "currentColor"
    underlines = [r for g in maths for r in g.iter(f"{SVG}rect")
                  if r.get("fill") == theme.colors.track]  # fmt: skip
    assert underlines, "a tracked letter is underlined with a rect in the track colour"
    nested = [g for m in maths for g in m.iter(f"{SVG}g") if g.get("class") == "dn-tracked"]
    assert nested and all(g.get("color") == theme.colors.ink for g in nested)


def _worded() -> dt.Flow:
    """An operation whose symbol holds words: the math style falls back to mono text."""
    flow = dt.Flow("A symbol with words (synthetic)")
    x = flow.data("x", dims=["region", "year"], symbol="x")
    total = flow.op("total", [x], symbol=r"\sum over regions", reduce=["region"])
    flow.data("y", inputs=[total], symbol="y")
    return flow


def test_fallback_warns_and_renders() -> None:
    with pytest.warns(NotationWarning, match="holds words"):
        scene = _worded().scene(theme="math", detail="full")
    assert any("holds words" in m for m in scene.meta["issues"])
    check_scene(scene)
    fallback = [g for g, _, _ in groups(scene, "math") if g.title == r"\sum over regions"]
    assert fallback, "the source prints as text in the mono family"


def test_page_rule_warns_once_with_a_suggestion() -> None:
    doc = dt.load(FIX)
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        doc.scene(theme="math", detail="minimal")
    pages = [str(w.message) for w in caught if "a page holds" in str(w.message)]
    assert len(pages) == 1
    assert re.fullmatch(
        r"notation: figure is 1\d\d\d px tall at 700 px, a page holds 970 px\. "
        r"Render stages=a,b\. Render stages=c\.",
        pages[0],
    )
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        doc.scene(theme="math", detail="full", part="where")
    assert not [w for w in caught if "a page holds" in str(w.message)]


# ---------------------------------------------------------------- options


@pytest.mark.parametrize("part", ["diagram", "definitions", "where"])
def test_parts(part: str) -> None:
    scene = scene_of(PLAN, detail="full", part=part)
    check_scene(scene, max_width=700)
    texts = " ".join(t.plain for t, _ in scene.texts())
    assert f"Part: {part}." in texts and "Sizes are labels." in texts
    assert bool(scene.node_boxes()) == (part == "diagram")
    assert bool(list(groups(scene, "definitions"))) == (part == "definitions")
    assert bool(list(groups(scene, "where"))) == (part == "where")


def test_unknown_part_and_stage_name_the_choices() -> None:
    doc = dt.load(FIX)
    with pytest.raises(ValueError, match="unknown part 'body'. Parts: all, diagram, definitions"):
        doc.scene(theme="math", part="body")
    with pytest.raises(ValueError, match=r"unknown stage 'z'. Stages: a, b, c"):
        doc.scene(theme="math", stages="a,z")


def test_stages_cut_edges_into_named_stubs() -> None:
    ab = scene_of(FIX, detail="minimal", stages="a,b")
    assert set(ab.node_boxes()) == {
        "geoms", "pop", "generate", "fetch", "wts", "tree", "subtract", "x", "apply",
        "apply_intensive", "apply_ratio", "leaves",
    }  # fmt: skip
    stubs = [g for g, _, _ in groups(ab, "edge") if g.data.get("stub")]
    assert [g.data["edge"] for g in stubs] == ["leaves->stats"]
    texts = " ".join(t.plain for t, _ in ab.texts())
    assert "to" in texts and "Stages a, b." in texts
    c = scene_of(FIX, detail="minimal", stages=["c"])
    assert set(c.node_boxes()) == {"smme", "stats", "out"}
    assert "from" in " ".join(t.plain for t, _ in c.texts())
    check_scene(c, max_width=700)


def test_two_tracks() -> None:
    scene = scene_of(FIX, detail="minimal", track=["dim:GID_1", "dim:gcm"])
    theme = load_theme("math")
    strokes = {
        (c.style.stroke, c.style.stroke_width)
        for g, _, _ in groups(scene, "edge")
        for c in g.children
        if isinstance(c, PathItem)
    }
    assert (theme.colors.track, theme.strokes.track) in strokes  # track 1: one heavy line
    assert (theme.colors.track, 4.0) in strokes  # track 2: the double line
    texts = " ".join(t.plain for t, _ in scene.texts())
    assert "Track 1: index a (GID_1). Track 2: index g (gcm)." in texts
    tags = {g.data["track"] for g, _, _ in groups(scene, "tag")}
    assert tags == {"dim:GID_1", "dim:gcm"}
    doubles = [
        r for g, _, _ in groups(scene, "math") for r in g.children
        if isinstance(r, Rect) and r.style.fill == theme.colors.track
    ]  # fmt: skip
    assert doubles


def test_untracked_notation_is_muted() -> None:
    scene = scene_of(FIX, detail="minimal", track=["dim:GID_1"])
    theme = load_theme("math")
    colours: dict[str, set[str | None]] = {}
    for g, _, _ in groups(scene, "node"):
        colours[g.node or ""] = {
            c.color for c in g.children if isinstance(c, Group) and c.role == "math"
        }
    assert colours["pop"] == {theme.colors.muted}  # p carries no a
    assert colours["wts"] == {theme.colors.ink}


def test_deterministic_bytes() -> None:
    for options in ({"detail": "full"}, {"detail": "minimal", "track": ["dim:GID_1"]}):
        assert svg_of(PLAN, **options) == svg_of(PLAN, **options)
    assert svg_of(DSCIM, detail="minimal") == svg_of(DSCIM, detail="minimal"), "stubs and routes"


def test_dark_theme_draws_light_notation() -> None:
    doc = dt.load(FIX)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", NotationWarning)
        scene = doc.scene(theme="dark", layout="notation", detail="minimal")
    theme = load_theme("dark")
    colours = {g.color for g, _, _ in groups(scene, "math")}
    assert theme.colors.ink in colours and "#111111" not in colours
    svg = to_svg(scene)
    assert f'fill="{theme.colors.canvas}"' in svg
    check_scene(scene)


# ---------------------------------------------------------------- clean figures on real flows

CIL = example_spec("aggregation")
_SCENES: dict[tuple[str, tuple[tuple[str, str], ...]], tuple[Scene, list[str]]] = {}


def _rendered(path: Path, **options: str) -> tuple[Scene, list[str]]:
    """A scene and its warnings, rendered once per test session."""
    key = (str(path), tuple(sorted(options.items())))
    if key not in _SCENES:
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            scene = dt.load(path).scene(theme="math", **options)
        _SCENES[key] = (scene, [str(w.message) for w in caught])
    return _SCENES[key]


def _matrix() -> list[tuple[str, dict[str, str]]]:
    """Both examples, both details: whole, and each group of stages the page rule suggests.

    At full detail the page rule suggests the parts. The diagram part then
    suggests its stage groups.
    """
    out: list[tuple[str, dict[str, str]]] = []
    for name, path in (("cil", CIL), ("damages", DSCIM)):
        for detail in ("minimal", "full"):
            base = {"detail": detail}
            out.append((name, base))
            if detail == "full":
                base = {"detail": detail, "part": "diagram"}
                out.append((name, base))
            notes = _rendered(path, **base)[1]
            page = next((n for n in notes if "a page holds" in n), "")
            runs = re.findall(r"stages=([\w,]+)\.", page)
            out += [(name, {**base, "stages": run}) for run in runs]
    return out


MATRIX = _matrix()
IDS = ["-".join([name, *(f"{k}={v}" for k, v in opts.items())]) for name, opts in MATRIX]

_STUBS_B = "notation defect: in stage b the stub labels 'Reduced damages,' and 'EconVars' overlap"
_STUBS_C = "notation defect: in stage c the stub labels 'DF coefficients' and 'in' overlap"
_CROSS = (
    "notation defect: the edge econ->baseline:pop crosses the stage title "
    "'Recipe → damage function'"
)
#: Known notation defects on the damages flow, by test and case id. Strict: a fix turns its
#: case into a failure, and its line here must go.
KNOWN: dict[tuple[str, str], str] = {
    ("test_no_two_texts_overlap", "damages-detail=minimal-stages=b"): _STUBS_B,
    ("test_no_two_texts_overlap", "damages-detail=full-part=diagram-stages=b"): _STUBS_B,
    ("test_no_two_texts_overlap", "damages-detail=minimal-stages=c"): _STUBS_C,
    ("test_no_two_texts_overlap", "damages-detail=full-part=diagram-stages=c"): _STUBS_C,
    ("test_no_edge_crosses_a_block_or_a_label", "damages-detail=minimal"): _CROSS,
    ("test_no_edge_crosses_a_block_or_a_label", "damages-detail=full"): _CROSS,
    ("test_no_edge_crosses_a_block_or_a_label", "damages-detail=full-part=diagram"): _CROSS,
}


def _known(request: pytest.FixtureRequest, name: str, options: dict[str, str]) -> None:
    """Mark a case of KNOWN as a strict expected failure."""
    case = "-".join([name, *(f"{k}={v}" for k, v in options.items())])
    reason = KNOWN.get((request.function.__name__, case))
    if reason:
        request.applymarker(pytest.mark.xfail(strict=True, reason=reason))


def _scene(name: str, options: dict[str, str]) -> Scene:
    return _rendered(CIL if name == "cil" else DSCIM, **options)[0]


def _labels(scene: Scene) -> list[tuple[str, str, Box]]:
    """Every text and formula with its owner: the nearest node, edge or label group."""
    out: list[tuple[str, str, Box]] = []

    def visit(items: list[object], dx: float, dy: float, owner: str) -> None:
        for item in items:
            if isinstance(item, Group):
                here = owner
                if item.role in ("node", "edge", "signature", "heading", "brace", "title",
                                 "definitions", "where", "footer"):  # fmt: skip
                    here = f"{item.role}:{item.node or item.data.get('edge', '')}:{id(item)}"
                if item.role == "math":
                    box = item.bbox()
                    if box is not None:
                        out.append((here, item.title or "", box.moved(dx, dy)))
                    continue
                visit(item.children, dx + item.dx, dy + item.dy, here)
            elif isinstance(item, Text) and item.plain.strip():
                out.append((owner, item.plain, item.bbox().moved(dx, dy)))

    visit(list(scene.children), 0.0, 0.0, "")
    return out


def _samples(d: str, dx: float, dy: float) -> list[tuple[float, float]]:
    """Points along a path of M, L and C commands, at most about 3 px apart."""
    tokens = re.findall(r"[MLCQ]|-?\d+(?:\.\d+)?", d)
    out: list[tuple[float, float]] = []
    cursor = (0.0, 0.0)
    i = 0
    while i < len(tokens):
        cmd = tokens[i]
        i += 1
        if cmd == "Q":
            c1 = (float(tokens[i]) + dx, float(tokens[i + 1]) + dy)
            nxt = (float(tokens[i + 2]) + dx, float(tokens[i + 3]) + dy)
            i += 4
            for k in range(1, 5):
                t = k / 4
                u = 1 - t
                out.append((u * u * cursor[0] + 2 * u * t * c1[0] + t * t * nxt[0],
                            u * u * cursor[1] + 2 * u * t * c1[1] + t * t * nxt[1]))  # fmt: skip
            cursor = nxt
        elif cmd in ("M", "L"):
            nxt = (float(tokens[i]) + dx, float(tokens[i + 1]) + dy)
            i += 2
            if cmd == "L":
                (ax, ay), (bx, by) = cursor, nxt
                n = max(2, int((abs(bx - ax) + abs(by - ay)) / 3))
                out += [(ax + (bx - ax) * k / n, ay + (by - ay) * k / n) for k in range(n + 1)]
            cursor = nxt
        else:
            c = [(float(tokens[i + k]) + dx, float(tokens[i + k + 1]) + dy) for k in (0, 2, 4)]
            i += 6
            out += _points(f"M{cursor[0] - dx} {cursor[1] - dy}C" + " ".join(
                f"{x - dx} {y - dy}" for x, y in c), dx, dy)  # fmt: skip
            cursor = c[2]
    return out


@pytest.mark.parametrize(("name", "options"), MATRIX, ids=IDS)
def test_no_two_texts_overlap(
    name: str, options: dict[str, str], request: pytest.FixtureRequest
) -> None:
    """Texts and formulas of different labels keep 4 px of air. Lines of one label never overlap."""
    _known(request, name, options)
    found = _labels(_scene(name, options))
    for (oa, ta, a), (ob, tb, b) in itertools.combinations(found, 2):
        same = oa == ob and oa != ""
        clash = a.overlaps(b, 0.5) if same else a.grown(2.0).overlaps(b.grown(2.0))
        assert not clash, f"{ta!r} at {a} and {tb!r} at {b} overlap"


@pytest.mark.parametrize(("name", "options"), MATRIX, ids=IDS)
def test_no_edge_crosses_a_block_or_a_label(
    name: str, options: dict[str, str], request: pytest.FixtureRequest
) -> None:
    """A node block includes its caveats and needs lines. A signature is a label too."""
    _known(request, name, options)
    scene = _scene(name, options)
    boxes = scene.node_boxes()
    labels = [
        (owner, text, box) for owner, text, box in _labels(scene)
        if not owner.startswith(("node:", "title", "definitions", "where", "footer"))
    ]  # fmt: skip
    for g, dx, dy in groups(scene, "edge"):
        ends = {g.data.get("source"), g.data.get("target")}
        mine = f"edge:{g.data.get('edge', '')}:{id(g)}"
        for child in g.children:
            if not isinstance(child, PathItem):
                continue
            pts = _samples(child.d, dx + g.dx, dy + g.dy)
            for node, box in boxes.items():
                if node not in ends:
                    inside = [p for p in pts if box.x + 1 < p[0] < box.x2 - 1
                              and box.y + 1 < p[1] < box.y2 - 1]  # fmt: skip
                    assert not inside, f"edge {g.data['edge']} crosses node {node}"
            for owner, text, box in labels:
                if owner != mine:
                    inside = [p for p in pts if box.x + 1 < p[0] < box.x2 - 1
                              and box.y + 1 < p[1] < box.y2 - 1]  # fmt: skip
                    assert not inside, f"edge {g.data['edge']} crosses {text!r}"


def _staged(stubs: str = "auto", **options: object) -> Scene:
    """Three stages. ``x`` in stage a feeds three operations in stage c (synthetic)."""
    flow = dt.Flow("Three cut edges to one stage (synthetic)")
    flow.dimension("region", symbol="r").dimension("year", symbol="t")
    x = flow.data("x", dims=["region", "year"], symbol="x")
    f = flow.op("f", [x], symbol=r"\sum_r", reduce=["region"])
    y = flow.data("y", inputs=[f], symbol="y")
    g = flow.op("g", [y], symbol=r"\mathcal{G}_t")
    z = flow.data("z", inputs=[g], dims=["year"], symbol="z")
    outs = []
    for k, letter in enumerate("ABC", 1):
        h = flow.op(f"h{k}", {x: "x", z: "z"}, symbol=rf"\mathcal{{{letter}}}_r", reduce=["region"])
        outs += [h, flow.data(f"w{k}", inputs=[h], dims=["year"], symbol=f"w_{k}")]
    flow.stage("Load", [x, f, y], tag="a")
    flow.stage("Smooth", [g, z], tag="b")
    flow.stage("Use", outs, tag="c")
    flow.main_path([x, f, y, g, z, "h1", "w1"])
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", NotationWarning)
        return flow.scene(theme="math", detail="minimal", stubs=stubs, **options)


def _stubs(scene: Scene, end: str) -> list[Group]:
    return [g for g, _, _ in groups(scene, "edge") if g.data.get("stub") == end]


def _words(group: Group) -> list[str]:
    out: list[str] = []
    for item in group.children:
        if isinstance(item, Text):
            out.append(item.plain)
        elif isinstance(item, Group) and item.role == "math":
            out.append(item.title or "")
    return out


def test_three_cut_edges_to_one_stage_print_one_line() -> None:
    scene = _staged()
    out = [g for g in _stubs(scene, "to") if g.data.get("source") == "x"]
    assert len(out) == 1
    words = _words(out[0])
    assert words.count("to") == 1 and words.count("in") == 1 and words[-1] == "c"
    assert words[1:4] == [r"\mathcal{A}_r,", r"\mathcal{B}_r,", r"\mathcal{C}_r"]
    sources = {g.data.get("target"): _words(g) for g in _stubs(scene, "from")}
    assert set(sources) == {"h1", "h2", "h3"}
    assert all(words[:4] == ["from", "x", "in", "a"] for words in sources.values())
    texts = " ".join(t.plain for t, _ in scene.texts())
    assert "to and from name an edge that is not drawn." in texts


def test_stubs_none_draws_every_edge() -> None:
    scene = _staged("none")
    assert not _stubs(scene, "to") and not _stubs(scene, "from")
    drawn = {g.data["edge"] for g, _, _ in groups(scene, "edge")}
    assert {"x->h1:x", "x->h2:x", "x->h3:x"} <= drawn
    assert "to and from" not in " ".join(t.plain for t, _ in scene.texts())
    fixture = scene_of(FIX, detail="minimal", stubs="none")
    assert not [g for g, _, _ in groups(fixture, "edge") if g.data.get("stub")]
    drawn = {g.data["edge"] for g, _, _ in groups(fixture, "edge")}
    model = dt.load(FIX).model()
    members = {m for g in model.groups if g.kind != "stage" for m in g.members}
    for e in model.edges:  # an edge into a brace may share the line of its neighbours
        if e.kind != "reference" and e.target not in members:
            assert e.key in drawn, f"{e.key} is not drawn"


def test_stubs_all_cuts_every_edge_that_leaves_its_stage_off_the_main_path() -> None:
    scene = _staged("all")
    cut = {k for g in _stubs(scene, "to") for k in g.data["edge"].split()}
    assert cut == {"x->h1:x", "x->h2:x", "x->h3:x", "z->h2:z", "z->h3:z"}
    drawn = {g.data["edge"] for g, _, _ in groups(scene, "edge") if not g.data.get("stub")}
    assert {"y->g", "z->h1:z"} <= drawn, "main path edges are always drawn"


def test_unknown_stubs_value_names_the_choices() -> None:
    with pytest.raises(ValueError, match="unknown stubs 'some'. Choices: auto, all, none"):
        _staged("some")


def _units(model: object) -> dict[str, str]:
    """A ``one_of`` member stands for its group on the main path."""
    out: dict[str, str] = {}
    for g in model.groups:  # type: ignore[attr-defined]
        if g.kind == "one_of":
            for m in g.members:
                out[m] = g.id
    return out


@pytest.mark.parametrize("detail", ["minimal", "full"])
def test_auto_draws_no_edge_between_far_stages_off_the_main_path(detail: str) -> None:
    model = dt.load(DSCIM).model()
    stage = {m: i for i, g in enumerate(g for g in model.groups if g.kind == "stage")
             for m in g.members}  # fmt: skip
    unit = _units(model)
    path = list(dict.fromkeys(unit.get(n, n) for n in model.main_path))
    main = set(itertools.pairwise(path))
    scene = _scene("dscim", {"detail": detail})
    drawn = [(g.data["source"], g.data["target"]) for g, _, _ in groups(scene, "edge")
             if not g.data.get("stub")]  # fmt: skip
    for s, t in drawn:
        if (unit.get(s, s), unit.get(t, t)) not in main:
            assert abs(stage[s] - stage[t]) <= 1, f"{s}->{t} skips a stage"
    pairs = {(unit.get(s, s), unit.get(t, t)) for s, t in drawn}
    # section 8: a main path line that would cross a brace is a stub pair, never dropped
    cut = {(unit.get(model.edge(k).source, model.edge(k).source),
            unit.get(model.edge(k).target, model.edge(k).target))
           for g in _stubs(scene, "to") for k in g.data["edge"].split()}  # fmt: skip
    assert main - pairs <= cut, "a main path edge is drawn, or a stub pair across a brace"
    assert len(main - pairs) <= 1


def _symbol(model: object, node_id: str) -> str:
    from okasa.math import grammar as G

    node = model.node(node_id)  # type: ignore[attr-defined]
    if node.is_op:
        return G.operator_tex(node, G.analyse(model).letters) or node.short  # type: ignore[arg-type]
    return G.object_tex(node) or node.short


@pytest.mark.parametrize(("name", "options"), MATRIX, ids=IDS)
def test_every_stub_has_its_partner(name: str, options: dict[str, str]) -> None:
    """For each ``to`` there is a ``from`` naming the source, here or in the target's stage."""
    path = CIL if name == "cil" else DSCIM
    model = dt.load(path).model()
    tags = {m: g.tag or g.id for g in model.groups if g.kind == "stage" for m in g.members}
    scene = _scene(name, options)
    for g in _stubs(scene, "to"):
        for key in g.data["edge"].split():
            edge = model.edge(key)
            partners = _stubs(scene, "from")
            if edge.target not in scene.node_boxes():
                partners = _stubs(_scene(name, {**options, "stages": tags[edge.target]}), "from")
            found = [p for p in partners if key in p.data["edge"].split()]
            assert len(found) == 1, f"no from stub for {key}"
            text = " ".join(_words(found[0]))
            groups = [g.label or g.id for g in model.groups_of(edge.source)
                      if g.kind in ("one_of", "each_of")]  # fmt: skip
            named = _symbol(model, edge.source) in text or any(g in text for g in groups)
            assert named and tags[edge.source] in _words(found[0])


def test_a_track_runs_through_a_stub() -> None:
    scene = _staged(track=["dim:region"])
    theme = load_theme("math")
    out = next(g for g in _stubs(scene, "to") if g.data.get("source") == "x")
    strokes = {c.style.stroke for c in out.children if isinstance(c, PathItem)}
    assert theme.colors.track in strokes, "the stub arrow keeps the track colour"
    marks = [r for m in out.children if isinstance(m, Group) for r in m.children
             if isinstance(r, Rect) and r.style.fill == theme.colors.track]  # fmt: skip
    assert len(marks) == 3, "each target symbol keeps the underline of r"


def test_a_node_off_a_group_never_shares_its_layer() -> None:
    model = dt.load(DSCIM).model()
    stage = {m: g.id for g in model.groups if g.kind == "stage" for m in g.members}
    for detail in ("minimal", "full"):
        boxes = _scene("dscim", {"detail": detail}).node_boxes()
        for group in (g for g in model.groups if g.kind == "one_of"):
            members = [boxes[m] for m in group.members]
            top, low = min(b.y for b in members), max(b.y2 for b in members)
            for node, box in boxes.items():
                if node in group.members or stage[node] != stage[group.members[0]]:
                    continue
                assert box.y2 <= top or box.y >= low, f"{node} shares the row of {group.id}"


def test_every_node_has_its_ports() -> None:
    scene = _scene("dscim", {"detail": "minimal"})
    ports = scene.ports()
    for node in scene.node_boxes():
        assert {f"in:{node}", f"out:{node}"} <= set(ports)
        assert ports[f"in:{node}"].side == "top" and ports[f"out:{node}"].side == "bottom"


def test_a_subscripted_index_letter_is_no_clash() -> None:
    issues = _scene("dscim", {"detail": "minimal"}).meta["issues"]
    assert not [m for m in issues if "equals a variable symbol" in m], "t_0 names a year"


def test_letter_notes_stay_out_of_warnings() -> None:
    """A letter given by rule 2 to 5 is information: in meta["issues"], never a warning."""
    flow = dt.Flow("Letters by rule (synthetic)")
    x = flow.data("x", dims=["lat", "year"], symbol="x")
    m = flow.op("m", [x], symbol=r"\operatorname{mean}_{\varphi}", reduce=["lat"])
    flow.data("y", inputs=[m], symbol="y")
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        scene = flow.scene(theme="math", detail="minimal")
    assert r"dimension 'lat' has no symbol: index \varphi by rule 2" in scene.meta["issues"]
    assert not [w for w in caught if "has no symbol" in str(w.message)]


def _wide_group() -> dt.Flow:
    """Five members whose operators cannot share 636 px (synthetic)."""
    flow = dt.Flow("A group wider than the page (synthetic)")
    flow.dimension("region", symbol="r").dimension("year", symbol="t")
    x = flow.data("x", dims=["region", "year"], symbol="x")
    wide = r"\sum_r W_{r,t} x_{r,t} \,/\, \sum_r W_{r,t} \,/\, \sum_r W_{r,t}"
    members = [flow.op(f"m{k}", [x], symbol=wide, reduce=["region"], short=f"kind {k}")
               for k in range(5)]  # fmt: skip
    flow.data("y", inputs=members, dims=["year"], symbol="y")
    flow.one_of("way", members)
    return flow


def test_a_figure_is_its_target_width_unless_a_block_cannot_fit() -> None:
    """Section 12: 700 px, wider only for one block or group, and the note names it."""
    scene, notes = _rendered(DSCIM, detail="minimal")
    assert scene.width == 700 and not [n for n in notes if "wider than" in n]
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        wide = _wide_group().scene(theme="math", detail="minimal")
    said = [str(w.message) for w in caught if "wider than" in str(w.message)]
    assert wide.width > 700 and len(said) == 1
    assert f"the diagram needs {wide.width:,} px, wider than the 700 px asked for." in said[0]
    assert "The block of group way is" in said[0]


@pytest.mark.parametrize("stage", ["a", "b", "c"])
def test_each_stage_figure_is_700_px_or_names_its_block(stage: str) -> None:
    scene, notes = _rendered(DSCIM, detail="minimal", stages=stage)
    if scene.width != 700:
        assert any("The block of" in n for n in notes), f"stage {stage} is {scene.width} px"
    assert not [n for n in notes if "Render width=" in n], "never advise the width that was asked"


# ---------------------------------------------------------------- the second fix round (E7c)


def _brace_boxes(scene: Scene) -> list[tuple[str, Box]]:
    return [(g.data["group"], _box(g, dx, dy)) for g, dx, dy in groups(scene, "brace")]


def _edge_points(scene: Scene) -> Iterator[tuple[Group, list[tuple[float, float]]]]:
    for g, dx, dy in groups(scene, "edge"):
        for child in g.children:
            if isinstance(child, PathItem):
                yield g, _samples(child.d, dx + g.dx, dy + g.dy)


@pytest.mark.parametrize(("name", "options"), MATRIX, ids=IDS)
def test_no_foreign_edge_comes_near_a_brace(name: str, options: dict[str, str]) -> None:
    """Section 8: an edge that touches no member keeps 12 px from a brace and its tip."""
    scene = _scene(name, options)
    model = dt.load(CIL if name == "cil" else DSCIM).model()
    for group_id, brace in _brace_boxes(scene):
        members = set(model.group(group_id).members)
        near = brace.grown(11.5)
        for g, pts in _edge_points(scene):
            ends = {g.data.get("source"), g.data.get("target")}
            if ends & members:
                continue
            inside = [p for p in pts if near.x < p[0] < near.x2 and near.y < p[1] < near.y2]
            assert not inside, f"edge {g.data['edge']} passes within 12 px of brace {group_id}"


@pytest.mark.parametrize(("name", "options"), MATRIX, ids=IDS)
def test_no_brace_above_members_that_take_different_inputs(
    name: str, options: dict[str, str]
) -> None:
    scene = _scene(name, options)
    model = dt.load(CIL if name == "cil" else DSCIM).model()
    boxes = scene.node_boxes()
    for group_id, brace in _brace_boxes(scene):
        members = [m for m in model.group(group_id).members if m in boxes]
        inputs = [{e.source for e in model.edges if e.target == m and e.kind != "reference"}
                  for m in members]  # fmt: skip
        if all(i == inputs[0] for i in inputs) and inputs[0]:
            continue  # the shared inputs end at the tip above
        top = min(boxes[m].y for m in members)
        assert brace.y > top, f"brace of {group_id} sits above members that share no input"
        assert brace.y >= max(boxes[m].y2 for m in members), f"{group_id}: the brace lies below"


@pytest.mark.parametrize(("name", "options"), MATRIX, ids=IDS)
def test_braces_stay_inside_the_margins(name: str, options: dict[str, str]) -> None:
    scene = _scene(name, options)
    for group_id, brace in _brace_boxes(scene):
        assert brace.x >= 32 - 0.5 and brace.x2 <= scene.width - 32 + 0.5, group_id


def test_a_choice_that_feeds_two_consumers_draws_one_tip_edge_each() -> None:
    """Section 8: members with different inputs, two consumers. The brace lies below the members."""
    flow = dt.Flow("A choice with two consumers (synthetic)")
    flow.dimension("year", symbol="t").dimension("rate", symbol="k")
    a = flow.data("a", dims=["year"], symbol="a")
    b = flow.data("b", dims=["year"], symbol="b")
    m1 = flow.op("m1", [a], symbol=r"\mathcal{F}", short="first")
    m2 = flow.op("m2", [b], symbol=r"\mathcal{G}", short="second")
    p = flow.op("p", [m1, m2], symbol=r"\mathcal{P}", short="p")
    q = flow.op("q", [m1, m2], symbol=r"\mathcal{Q}", short="q")
    flow.data("y", inputs=[p], dims=["year"], symbol="y")
    flow.data("z", inputs=[q], dims=["year"], symbol="z")
    flow.one_of("choice", [m1, m2])
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", NotationWarning)
        scene = flow.scene(theme="math", detail="minimal", stubs="none")
    boxes = scene.node_boxes()
    (_, brace), = _brace_boxes(scene)  # fmt: skip
    assert brace.y >= max(boxes["m1"].y2, boxes["m2"].y2), "below the members"
    tips = [g for g, _, _ in groups(scene, "edge") if g.data["target"] in ("p", "q")
            and g.data["source"] in ("m1", "m2")]  # fmt: skip
    from_tip = {g.data["target"] for g in tips if any(isinstance(c, Polygon) for c in g.children)}
    assert from_tip == {"p", "q"}, "one edge with an arrowhead per consumer"
    signatures = [g.data["edge"] for g, _, _ in groups(scene, "signature")]
    assert not [s for s in signatures if s.startswith(("m1->p", "m2->p", "m1->q", "m2->q"))
                and signatures.count(s) > 1], "one signature per member"  # fmt: skip


def test_a_consumer_that_not_every_member_feeds_is_a_stub_from_the_member() -> None:
    """``m1`` and ``m2`` feed ``q``, ``m3`` does not (synthetic).

    No edge from the tip may say that every member feeds it. DSCIM had this case until
    the uncollapsed sum took the factor of every discount type (sign-off D2).
    """
    flow = dt.Flow("A consumer that two of three members feed (synthetic)")
    flow.dimension("year", symbol="t")
    sources = [flow.data(n, dims=["year"], symbol=n) for n in ("a", "b", "c")]
    m1 = flow.op("m1", [sources[0]], symbol=r"\mathcal{F}", short="first")
    m2 = flow.op("m2", [sources[1]], symbol=r"\mathcal{G}", short="second")
    m3 = flow.op("m3", [sources[2]], symbol=r"\mathcal{H}", short="third")
    p = flow.op("p", [m1, m2, m3], symbol=r"\mathcal{P}", short="p")
    q = flow.op("q", [m1, m2], symbol=r"\mathcal{Q}", short="q")
    flow.data("y", inputs=[p], dims=["year"], symbol="y")
    flow.data("z", inputs=[q], dims=["year"], symbol="z")
    flow.one_of("choice", [m1, m2, m3])
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", NotationWarning)
        scene = flow.scene(theme="math", detail="minimal")
    edges = [(g.data.get("source"), g.data.get("target"), g.data.get("stub"))
             for g, _, _ in groups(scene, "edge")]  # fmt: skip
    drawn = {(s, t) for s, t, stub in edges if not stub}
    assert not {(m, "q") for m in ("m1", "m2", "m3")} & drawn
    stubs = {s for s, t, stub in edges if stub == "to"}
    assert {"m1", "m2"} <= stubs


def _side_output_flow() -> dt.Flow:
    """A choice feeds two sums. A chain in the same stage feeds nothing (synthetic)."""
    flow = dt.Flow("A side output beside a choice (synthetic)")
    flow.dimension("year", symbol="t")
    a, b, s = (flow.data(n, dims=["year"], symbol=n) for n in ("a", "b", "s"))
    m1 = flow.op("m1", [a], symbol=r"\mathcal{F}", short="first")
    m2 = flow.op("m2", [b], symbol=r"\mathcal{G}", short="second")
    p = flow.op("p", [m1, m2], symbol=r"\mathcal{P}", short="p")
    q = flow.op("q", [m1, m2], symbol=r"\mathcal{Q}", short="q")
    y = flow.data("y", inputs=[p], dims=["year"], symbol="y")
    flow.data("z", inputs=[q], dims=["year"], symbol="z")
    f = flow.op("f", [s], symbol=r"\mathcal{H}", short="side")
    flow.data("w", inputs=[f], dims=["year"], symbol="w")
    flow.one_of("choice", [m1, m2], id="choice")
    flow.stage("inputs", [a, b, s], tag="a")
    flow.stage("sums", [m1, m2, p, q, y, "z", f, "w"], tag="b")
    flow.main_path([a, m1, p, y])
    return flow


def test_a_side_output_that_nothing_reads_comes_last_in_its_band() -> None:
    """Section 11: off the layer of a brace, a chain with no consumer goes after the band.

    One layer down it sat among the lines that leave the brace (DSCIM, the
    uncollapsed factors). The consumers of the choice keep the layer under it.
    """
    for detail in ("minimal", "full"):
        scene, builder = _record(
            lambda d=detail: _side_output_flow().scene(theme="math", detail=d, stages="b")
        )
        layer = {u.id: u.layer for u in builder.units.values()}
        assert layer["p"] == layer["q"] == layer["choice"] + 1, "the sums sit under the brace"
        assert layer["f"] > max(layer[n] for n in ("p", "q", "y", "z")), "after every other node"
        assert layer["w"] == layer["f"] + 1
        boxes = scene.node_boxes()
        assert boxes["f"].y > max(boxes[n].y2 for n in ("p", "q", "y", "z"))


def _signature_of(scene: Scene, edge_prefix: str) -> str:
    for g, _, _ in groups(scene, "signature"):
        if g.data["edge"].startswith(edge_prefix):
            return next(m.title or "" for m, _, _ in _math(g))
    raise AssertionError(f"no signature on {edge_prefix}")


def _math(group: Group) -> Iterator[tuple[Group, float, float]]:
    for item in group.children:
        if isinstance(item, Group) and item.role == "math":
            yield item, 0.0, 0.0


def _stub_lines(group: Group) -> list[list[str]]:
    """The words of each line of a stub, from its ``to`` or ``from``."""
    lines: list[list[str]] = []
    for word in _words(group):
        if word in ("to", "from"):
            lines.append([])
        elif lines:
            lines[-1].append(word)
    return lines


@pytest.mark.parametrize(("name", "options"), MATRIX, ids=IDS)
def test_a_stub_line_names_every_target(name: str, options: dict[str, str]) -> None:
    """D3: named ends equal the other ends, a group name standing for all its members.

    Joint ends are joined by commas, the alternatives of one choice by ``or`` (N2).
    A choice is named as its brace names it: ``one of <label>`` (N3).
    """
    scene = _scene(name, options)
    model = dt.load(CIL if name == "cil" else DSCIM).model()
    labels = {
        (f"one of {g.label or g.id}" if g.kind == "one_of" else g.label or g.id): g
        for g in model.groups
        if g.kind in ("one_of", "each_of")
    }
    for end in ("to", "from"):
        for g in _stubs(scene, end):
            keys = g.data["edge"].split()
            others = {model.edge(k).target if end == "to" else model.edge(k).source for k in keys}
            named, covered = 0, 0
            for words in _stub_lines(g):
                body = words[: words.index("in")] if "in" in words else words
                items = sum(1 for w in body if w.endswith(",") or w == "or") + 1
                named += items
                for label, grp in labels.items():
                    if label in body:  # the group's name covers every member
                        covered += len(grp.members) - 1
            assert named == len(others) - covered, f"{g.data['edge']}: {_stub_lines(g)}"


def _flat_words(group: Group) -> list[str]:
    out: list[str] = []

    def visit(items: list[object]) -> None:
        for item in items:
            if isinstance(item, Text):
                out.append(item.plain)
            elif isinstance(item, Group) and item.role == "math":
                out.append(item.title or "")
            elif isinstance(item, Group):
                visit(item.children)

    visit(group.children)
    return out


def _rows(table: Group) -> dict[str, list[str]]:
    """Words of the full where table by row, keyed by the dimension name."""
    items: list[tuple[float, float, str]] = []
    for item, dx, dy in _walk(table):
        if isinstance(item, Text):
            items.append((round(item.y + dy), item.x + dx, item.plain))
        elif isinstance(item, Group) and item.role == "math":
            box = item.bbox()
            if box is not None:
                items.append((round(box.y2 + dy - 4), box.x + dx, item.title or ""))
    rows: dict[float, list[tuple[float, str]]] = {}
    for y, x, word in items:
        key = next((k for k in rows if abs(k - y) <= 5), y)
        rows.setdefault(key, []).append((x, word))
    out: dict[str, list[str]] = {}
    for row in rows.values():
        words = [w for _, w in sorted(row)]
        for w in words:
            out.setdefault(w, words)
    return out


SNAPSHOT = ROOT / "tests" / "unit" / "adapters" / "snapshots" / "cil_regionalization.synthetic.yaml"


DSCIM_PLAN = ROOT / "tests" / "unit" / "adapters" / "snapshots" / "dscim_scc.run.synthetic.yaml"


def test_the_call_line_of_a_plan_says_what_the_schema_style_says() -> None:
    """A call argument is not a key of the config, the first provenance path. Never the call file.

    The math style prints the line of the schema style, by one rule (``okasa.scene.parts``).
    """
    texts = [t.plain for t, _ in scene_of(DSCIM_PLAN, detail="full").texts()]
    line = next(t for t in texts if t.startswith("call: an argument"))
    assert line == "call: an argument of run_ssps, not a key of run.synthetic.yaml."
    assert "run.synthetic.call.yaml" not in line
    schema = dt.load(DSCIM_PLAN).scene(layout="tables", theme="schema", detail="full")
    assert line in [t.plain for t, _ in schema.texts()]


def _weights_plan(caveats: list[str]) -> Scene:
    """A plan whose weights node declares no normalization (synthetic)."""
    flow = dt.Flow("Weights in a plan (synthetic)")
    flow.dimension("region", symbol="r").dimension("target", symbol="a")
    x = flow.data("x", dims=["region"], symbol="x")
    w = flow.data("w", dims=["region", "target"], id="w", symbol="W", caveats=caveats,
                  config=[{"file": "c.synthetic.toml", "key": "weights.dir"}])  # fmt: skip
    op = flow.op("f", {"values": x, "weights": w}, symbol=r"\sum_r", contract={"region": "target"},
                 needs_normalization="per_source")  # fmt: skip
    flow.data("y", inputs=[op], dims=["target"], symbol="y")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", NotationWarning)
        return flow.scene(theme="math", detail="full")


KIND = ROOT / "tests" / "fixtures" / "specs" / "kind_normalization.synthetic.yaml"


@pytest.mark.parametrize("detail", ["full", "minimal"])
def test_warn_line_of_kind_against_normalization(detail: str) -> None:
    """The fixture declares per_source weights and an intensive member."""
    texts = [t.plain.strip() for t, _ in scene_of(KIND, detail=detail).texts()]
    assert "W here is per_source:" in texts and "mean · intensive raises" in texts
    cil = " ".join(t.plain for t, _ in scene_of(CIL, detail=detail).texts())
    assert "here is" not in cil and "intensive raises" not in cil, "cil states no normalization"


def test_an_unread_normalization_is_a_question_mark_once() -> None:
    lines = [t.plain for g, _, _ in groups(_weights_plan([]), "node") if g.node == "w"
             for t in g.children if isinstance(t, Text)]  # fmt: skip
    assert "normalization ?" in lines and not [t for t in lines if "manifest" in t]
    said = _weights_plan(["normalization ? until the manifest is read"])
    lines = [t.plain for g, _, _ in groups(said, "node") if g.node == "w"
             for t in g.children if isinstance(t, Text)]  # fmt: skip
    assert "normalization ?" not in lines, "the caveat already says it"


def _spec_strings(path: Path) -> list[str]:
    import yaml

    out: list[str] = []

    def visit(value: object) -> None:
        if isinstance(value, str):
            out.append(value)
        elif isinstance(value, dict):
            for v in value.values():
                visit(v)
        elif isinstance(value, list):
            for v in value:
                visit(v)

    visit(yaml.safe_load(path.read_text(encoding="utf-8")))
    return out


@pytest.mark.parametrize("name", ["cil", "dscim"])
@pytest.mark.parametrize("detail", ["minimal", "full"])
def test_no_text_is_cut(name: str, detail: str) -> None:
    """D10: no condition, definition, label or caveat ends in an ellipsis the spec did not write."""
    path = CIL if name == "cil" else DSCIM
    written = _spec_strings(path)
    for text, _ in _scene(name, {"detail": detail}).texts():
        plain = text.plain.rstrip()
        if plain.endswith(("…", "...")):
            assert any(plain in s for s in written), f"{plain!r} is cut"


@pytest.mark.parametrize("stage", ["a", "b", "c"])
def test_a_stage_figure_lists_only_the_symbols_it_draws(stage: str) -> None:
    """D13: the symbols line holds what the drawn nodes and stubs print."""
    from okasa.layouts.notation import _shape

    scene = _scene("dscim", {"detail": "minimal", "stages": stage})
    drawn = [_shape(g.title or "") for g, _, _ in groups(scene, "math")
             if not _inside(scene, g, "where")]  # fmt: skip
    listed = _listed_symbols(scene)
    model = dt.load(DSCIM).model()
    for s in model.spec.symbols:
        used = any(_shape(s.symbol) in text for text in drawn)
        assert (s.symbol in listed) == used, f"stage {stage}: {s.symbol}"
    texts = " ".join(t.plain for t, _ in scene.texts())
    if stage in ("a", "c"):
        assert "Recipe and discount type are call arguments" not in texts


def _inside(scene: Scene, target: Group, role: str) -> bool:
    return any(item is target for g, _, _ in groups(scene, role) for item, _, _ in _walk(g))


def _listed_symbols(scene: Scene) -> list[str]:
    where = next(g for g, _, _ in groups(scene, "where"))
    words = _flat_words(where)
    if "symbols" not in words:
        return []
    start = words.index("symbols") + 1
    end = words.index("operators") if "operators" in words else len(words)
    model = dt.load(DSCIM).model()
    known = {s.symbol for s in model.spec.symbols}
    return [w for w in words[start:end] if w in known]


@pytest.mark.parametrize("command", ["render", "plan"])
def test_cli_prints_each_layout_note_once(
    command: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "figure.svg"
    if command == "render":
        argv = ["render", str(DSCIM), "--theme", "math", "--detail", "minimal", "-o", str(out)]
    else:
        config = ROOT / "tests" / "fixtures" / "adapters" / "dscim" / "run.synthetic.yaml"
        argv = ["plan", str(config), "--adapter", "dscim", "--view", "svg", "--theme", "math",
                "--detail", "minimal", "-o", str(out)]  # fmt: skip
    assert main(argv) in (0, 1)
    err = capsys.readouterr().err.splitlines()
    notes = [line for line in err if line.startswith("okasa: note: notation:")]
    assert notes, "the page note prints"
    assert len(notes) == len(set(notes))
    assert not [line for line in err if ".py:" in line or "Warning" in line]
    assert not [line for line in err if "has no symbol" in line]


# ---------------------------------------------------------------- the third fix round (E7d)

_BUILT: dict[tuple[str, tuple[tuple[str, str], ...]], tuple[Scene, Any]] = {}


def _record(make: Callable[[], Scene]) -> tuple[Scene, Any]:
    """A scene and the layout's builder that drew it. The builder holds the placed blocks."""
    built: list[Any] = []
    real = notation_layout._Builder.run

    def run(self: Any) -> Scene:
        built.append(self)
        return real(self)

    with warnings.catch_warnings(), mock.patch.object(notation_layout._Builder, "run", run):
        warnings.simplefilter("ignore")
        scene = make()
    return scene, built[-1]


def _built(name: str, **options: str) -> tuple[Scene, Any]:
    """An example scene and its builder, once per test session."""
    path = CIL if name == "cil" else DSCIM
    key = (str(path), tuple(sorted(options.items())))
    if key not in _BUILT:
        _BUILT[key] = _record(lambda: dt.load(path).scene(theme="math", **options))
    return _BUILT[key]


def _views() -> list[tuple[str, dict[str, str]]]:
    """Both examples, both levels: whole, each stage alone, and with a track."""
    out: list[tuple[str, dict[str, str]]] = []
    for name, track in (("cil", "dim:GID_1"),):
        model = dt.load(CIL if name == "cil" else DSCIM).model()
        tags = [g.tag or g.id for g in model.groups if g.kind == "stage"]
        for detail in ("minimal", "full"):
            out.append((name, {"detail": detail}))
            out += [(name, {"detail": detail, "stages": tag}) for tag in tags]
            out.append((name, {"detail": detail, "track": track}))
    return out


VIEWS = _views()
VIEW_IDS = ["-".join([name, *(f"{k}={v}" for k, v in opts.items())]) for name, opts in VIEWS]


def _math_line(builder: Any, node_id: str) -> tuple[float, float, float, float]:
    """The box the typesetter gave a node's math line, with its equation number: x0 y0 x1 y1."""
    p = builder.placed[node_id]
    row = [ln for ln in p.block.lines if ln.pieces and abs(ln.baseline) < 0.5]
    main_line = p.block.lines[0]
    x0 = p.x + min(ln.x for ln in row)
    x1 = p.x + max(ln.x + ln.width for ln in row)
    return x0, p.y - main_line.ascent, x1, p.y + main_line.descent


def _arrowheads(scene: Scene) -> Iterator[tuple[Group, tuple[float, float], tuple[float, float]]]:
    """Each arrowhead into a node: its edge group, its tip and its direction."""
    for g, dx, dy in groups(scene, "edge"):
        if g.data.get("stub") == "to":  # a cut edge ends at its words, not at a node
            continue
        for child in g.children:
            if isinstance(child, Polygon):
                (tx, ty), b1, b2 = [(x + dx + g.dx, y + dy + g.dy) for x, y in child.points]
                yield g, (tx, ty), (tx - (b1[0] + b2[0]) / 2, ty - (b1[1] + b2[1]) / 2)


def _check_arrowheads(scene: Scene, builder: Any) -> int:
    count = 0
    for g, (tx, ty), (ux, uy) in _arrowheads(scene):
        x0, y0, x1, y1 = _math_line(builder, g.data["target"])
        gap = math.hypot(max(x0 - tx, 0.0, tx - x1), max(y0 - ty, 0.0, ty - y1))
        assert gap <= 4.0 + 1e-6, f"{g.data['edge']} ends {gap:.1f} px from its math line"
        toward = ux * ((x0 + x1) / 2 - tx) + uy * ((y0 + y1) / 2 - ty)
        assert toward > 0, f"the arrowhead of {g.data['edge']} points away from its node"
        count += 1
    return count


@pytest.mark.parametrize(("name", "options"), VIEWS, ids=VIEW_IDS)
def test_every_arrowhead_reaches_its_node(name: str, options: dict[str, str]) -> None:
    """N1: an arrowhead ends within 4 px of its target's math line and points at it."""
    scene, builder = _built(name, **options)
    assert _check_arrowheads(scene, builder)


def test_a_side_input_ends_at_the_math_line_not_at_a_caveat() -> None:
    """N1: the side port sits at the math line. A wide caveat below never widens it."""
    flow = dt.Flow("A side input and a wide caveat (synthetic)")
    flow.dimension("region", symbol="r").dimension("year", symbol="t")
    x = flow.data("x", dims=["region", "year"], symbol="x")
    s = flow.data("s", dims=["region", "year"], symbol="s")
    f = flow.op("f", {x: "x", s: "s"}, symbol=r"\mathcal{A}_r", reduce=["region"],
                caveats=["a caveat that is much wider than the operator above it"])  # fmt: skip
    y = flow.data("y", inputs=[f], dims=["year"], symbol="y")
    flow.main_path([x, f, y])
    scene, builder = _record(lambda: flow.scene(theme="math", detail="minimal", stubs="none"))
    heads = [g for g, _, _ in _arrowheads(scene) if g.data["edge"].startswith("s->f")]
    assert len(heads) == 1
    assert _check_arrowheads(scene, builder) >= 2


def _choice_flow() -> dt.Flow:
    """Three members with different inputs. ``c`` takes two of them and ``j`` (synthetic)."""
    flow = dt.Flow("Alternatives in a stub (synthetic)")
    flow.dimension("year", symbol="t")
    ins = [flow.data(f"i{k}", dims=["year"], symbol=f"u_{k}") for k in range(3)]
    j = flow.data("j", dims=["year"], symbol="j")
    members = [flow.op(f"m{k}", [ins[k]], symbol=rf"\mathcal{{{c}}}", short=f"way {k}")
               for k, c in enumerate("FGH")]  # fmt: skip
    flow.one_of("way", members)
    c = flow.op("c", [members[0], members[1], j], symbol=r"\mathcal{P}")
    d = flow.op("d", members, symbol=r"\mathcal{Q}")
    yc = flow.data("yc", inputs=[c], dims=["year"], symbol="y")
    yd = flow.data("yd", inputs=[d], dims=["year"], symbol="z")
    flow.stage("Choose", [*ins, j, *members], tag="a")
    flow.stage("Use", [c, d, yc, yd], tag="b")
    flow.main_path([ins[2], members[2], d, yd])
    return flow


def _choice_scene(**options: object) -> Scene:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", NotationWarning)
        return _choice_flow().scene(theme="math", detail="minimal", **options)


def test_alternatives_in_a_stub_are_joined_by_or() -> None:
    """N2: the members of one choice are alternatives. Joint ends keep the comma, apart."""
    scene = _choice_scene(stubs="all")
    (into_c,) = [g for g in _stubs(scene, "from") if g.data["target"] == "c"]
    lines = _stub_lines(into_c)
    assert ["j", "in", "a"] in lines
    assert [r"\mathcal{F}", "or", r"\mathcal{G}", "in", "a"] in lines
    assert len(lines) == 2, "a line holds joint ends or the members of one choice, never both"


@pytest.mark.parametrize(("name", "options"), VIEWS, ids=VIEW_IDS)
def test_a_stub_line_never_mixes_joint_ends_and_alternatives(
    name: str, options: dict[str, str]
) -> None:
    scene, _ = _built(name, **options)
    for g in [*_stubs(scene, "to"), *_stubs(scene, "from")]:
        for words in _stub_lines(g):
            body = words[: words.index("in")] if "in" in words else words
            if "or" in body:
                assert not [w for w in body if w.endswith(",")], f"{g.data['edge']}: {words}"


def _choice_labels(scene: Scene) -> dict[str, list[Text]]:
    """The words of each brace: group id to its texts."""
    return {
        g.data["group"]: [t for t in g.children if isinstance(t, Text)]
        for g, _, _ in groups(scene, "brace")
    }


def test_a_brace_names_its_choice_beside_its_tip() -> None:
    """N3: ``one of <label>`` at the tip, caption italic. The label, else the group id."""
    scene = _choice_scene(stubs="all")
    ((_, texts),) = _choice_labels(scene).items()
    assert [t.plain for t in texts] == ["one of way"]
    word = texts[0]
    assert word.size == 11 and word.italic and word.fill == load_theme("math").colors.muted
    (brace,) = [_box(g, dx, dy) for g, dx, dy in groups(scene, "brace")]
    from_tip = [
        pts for g, pts in _edge_points(scene)
        if (g.data.get("source"), g.data.get("target")) == ("m0", "d")
        and any(isinstance(c, Polygon) for c in g.children)
    ]  # fmt: skip
    tip = from_tip[0][0]
    box = word.bbox()
    near = min(abs(box.x - tip[0]), abs(box.x2 - tip[0]))
    assert near <= 6.5, "beside the tip"
    assert box.y < brace.y2 and box.y2 > tip[1] - 2, "at the tip, below the brace"
    clear = box.grown(2.0)
    for g, pts in _edge_points(scene):
        inside = [p for p in pts if clear.x < p[0] < clear.x2 and clear.y < p[1] < clear.y2]
        assert not inside, f"{g.data['edge']} runs through the name of the choice"
    plain = dt.Flow("A choice without a label (synthetic)")
    plain.dimension("year", symbol="t")
    x = plain.data("x", dims=["year"], symbol="x")
    ops = [plain.op(f"o{k}", [x], symbol=rf"\mathcal{{{c}}}", short=c) for k, c in enumerate("AB")]
    plain.data("y", inputs=ops, dims=["year"], symbol="y")
    plain.group("one_of", ops, id="pick")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", NotationWarning)
        named = plain.scene(theme="math", detail="minimal")
    assert [t.plain for t in _choice_labels(named)["pick"]] == ["one of pick"]


@pytest.mark.parametrize(("name", "options"), VIEWS, ids=VIEW_IDS)
def test_every_one_of_brace_prints_its_name(name: str, options: dict[str, str]) -> None:
    scene, _ = _built(name, **options)
    model = dt.load(CIL if name == "cil" else DSCIM).model()
    for group_id, texts in _choice_labels(scene).items():
        group = model.group(group_id)
        if group.kind == "one_of":
            assert [t.plain for t in texts] == [f"one of {group.label or group.id}"]
        else:
            assert [t.plain for t in texts] == ["each of"]


def _unit_of(model: Any) -> dict[str, str]:
    return {m: g.id for g in model.groups if g.kind in ("one_of", "each_of") for m in g.members}


def _output_side(model: Any, group_id: str) -> bool:
    """A group whose members take different inputs: its brace lies below them."""
    members = model.group(group_id).members
    ins = [{e.source for e in model.edges if e.target == m and e.kind != "reference"}
           for m in members]  # fmt: skip
    return not (all(i == ins[0] for i in ins) and ins[0])


def _main_lines(scene: Scene, model: Any) -> tuple[list[list[tuple[float, float]]], list[Any]]:
    """Drawn main path lines and drawn side lines, as the layout tells them apart (section 11)."""
    unit = _unit_of(model)
    path = list(model.main_path)
    pairs = set(itertools.pairwise(dict.fromkeys(unit.get(n, n) for n in path)))
    nodes = set(itertools.pairwise(path))
    main: list[list[tuple[float, float]]] = []
    side: list[Any] = []
    for g, pts in _edge_points(scene):
        if g.data.get("stub"):
            continue
        s, t = g.data["source"], g.data["target"]
        pair = (unit.get(s, s), unit.get(t, t)) in pairs
        into_member = t in unit and _output_side(model, unit[t])
        if s in unit:  # the line from a brace tip, or a member's own line to its brace
            tip = any(isinstance(c, Polygon) for c in g.children)
            if pair and (tip or s in path):
                main.append(pts)
            continue
        if t in unit and not into_member:
            if pair:
                main.append(pts)
            continue
        if (into_member and (s, t) in nodes) or (not into_member and pair):
            main.append(pts)
        else:
            side.append((g, pts))
    return main, side


@pytest.mark.parametrize(("name", "options"), VIEWS, ids=VIEW_IDS)
def test_no_side_line_runs_beside_the_main_path(name: str, options: dict[str, str]) -> None:
    """N4: a side line within 14 px of a main path line for more than 60 px is a stub pair."""
    scene, _ = _built(name, **options)
    model = dt.load(CIL if name == "cil" else DSCIM).model()
    main, side = _main_lines(scene, model)
    grid: dict[tuple[int, int], list[tuple[float, float]]] = {}
    for x, y in (p for pts in main for p in pts):
        grid.setdefault((int(x // 14), int(y // 14)), []).append((x, y))
    for g, pts in side:
        run = 0.0
        for a, b in itertools.pairwise(pts):
            cx, cy = int(b[0] // 14), int(b[1] // 14)
            close = any(
                math.hypot(b[0] - x, b[1] - y) <= 13.5
                for i, j in itertools.product((-1, 0, 1), repeat=2)
                for x, y in grid.get((cx + i, cy + j), ())
            )
            run = run + math.hypot(b[0] - a[0], b[1] - a[1]) if close else 0.0
            assert run <= 64.0, f"{g.data['edge']} runs beside the main path"


def test_an_unknown_member_has_its_own_signature() -> None:
    """N5: a member whose transform is unknown prints ``?``. The members share no signature."""
    flow = dt.Flow("A member of unknown transform (synthetic)")
    flow.dimension("region", symbol="r").dimension("year", symbol="t")
    x = flow.data("x", dims=["region", "year"], symbol="x")
    known = flow.op("known", [x], symbol=r"\sum_r", reduce=["region"], short="known")
    guess = flow.op("guess", [x], symbol=r"\mathcal{U}", unknown=True, short="guess")
    flow.data("y", inputs=[known, guess], dims=["year"], symbol="y")
    flow.one_of("way", [known, guess])
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", NotationWarning)
        scene = flow.scene(theme="math", detail="minimal")
    signed = {g.data["edge"].split("->")[0]: next(m.title for m, _, _ in _math(g))
              for g, _, _ in groups(scene, "signature")}  # fmt: skip
    assert set(signed) == {"known", "guess"}, "one signature on each member's own edge"
    assert signed["guess"].endswith(r"\to ?") and not signed["known"].endswith("?")


def _order(builder: Any) -> dict[int, list[str]]:
    rows: dict[int, list[Any]] = {}
    for unit in builder.units.values():
        rows.setdefault(unit.layer, []).append(unit)
    return {k: [u.id for u in sorted(v, key=lambda u: (u.x, u.id))] for k, v in rows.items()}


@pytest.mark.parametrize(
    ("name", "stages"),
    [("cil", ""), ("cil", "a"), ("cil", "b"), ("cil", "c")],
)  # fmt: skip
def test_both_levels_share_the_order_of_every_layer(name: str, stages: str) -> None:
    """N6: section 5. The two levels place the nodes of every layer in one order."""
    more = {"stages": stages} if stages else {}
    _, low = _built(name, detail="minimal", **more)
    _, high = _built(name, detail="full", **more)
    assert _order(low) == _order(high)


def _slots_of(signature: str) -> list[str]:
    """The input strings of a signature, braces kept whole."""
    head = signature.split(r"\to")[0]
    out, depth, start = [], 0, 0
    for i in range(len(head)):
        if head.startswith(r"\{", i):
            depth += 1
        elif head.startswith(r"\}", i):
            depth -= 1
        elif head.startswith(r",\ ", i) and depth == 0:
            out.append(head[start:i].strip())
            start = i + 3
    return [*out, head[start:].strip()]


@pytest.mark.parametrize(("name", "options"), VIEWS, ids=VIEW_IDS)
def test_no_input_slot_is_a_bare_ellipsis(name: str, options: dict[str, str]) -> None:
    """N7: an operand whose indices are all carried prints its letters, not "and so on"."""
    scene, _ = _built(name, **options)
    for g, _, _ in groups(scene, "signature"):
        for m, _, _ in _math(g):
            assert r"\ldots" not in _slots_of(m.title or ""), m.title


@pytest.mark.parametrize(("name", "options"), VIEWS, ids=VIEW_IDS)
def test_a_kind_word_in_a_stub_is_followed_by_one_word_space(
    name: str, options: dict[str, str]
) -> None:
    """N7: ``sum per n in e``, never ``sum per n  in e``. Two words are one word space apart."""
    from okasa.faces.notation import SPACE, word_width

    scene, _ = _built(name, **options)
    checked = 0
    for g in [*_stubs(scene, "to"), *_stubs(scene, "from")]:
        texts = sorted((t for t in g.children if isinstance(t, Text)), key=lambda t: (t.y, t.x))
        maths = [_box(m, 0.0, 0.0) for m, _, _ in _math(g)]
        for a, b in itertools.pairwise(texts):
            end = a.x + word_width(a.plain, a.size, a.family, a.weight)
            between = [m for m in maths if end - 1 < m.x < b.x and m.y < a.y < m.y2 + 4]
            if abs(a.y - b.y) < 0.5 and not between:
                gap = b.x - end
                assert abs(gap - SPACE * a.size) < 0.3, f"{a.plain!r} {b.plain!r}: {gap:.1f} px"
                checked += a.size == 11
    if name == "dscim" and options.get("stages") in (None, "d"):
        assert checked, "a kind word before in"


def test_a_stage_figure_names_its_stages() -> None:
    """N7: ``Stage c.`` for one stage, ``Stages a, b.`` for two. The description says them too."""
    one = _staged(stages="c")
    two = _staged(stages="a,b")
    assert "Stage c." in [t.plain for t, _ in one.texts()]
    assert "Stages a, b." in [t.plain for t, _ in two.texts()]
    assert one.desc.endswith("Math style, minimal detail, stage c.") and "part" not in one.desc
    assert two.desc.endswith("stages a, b.")
    assert _staged().desc.endswith("minimal detail, part all.")


@pytest.mark.parametrize(("name", "options"), VIEWS, ids=VIEW_IDS)
def test_two_member_signatures_never_share_one_gap(name: str, options: dict[str, str]) -> None:
    """N7: between two member lines sits one signature at most, so each captions one line."""
    scene, _ = _built(name, **options)
    model = dt.load(CIL if name == "cil" else DSCIM).model()
    ports = scene.ports()
    drawn = scene.node_boxes()
    for group in (g for g in model.groups if g.kind in ("one_of", "each_of")):
        members = [m for m in group.members if m in drawn]
        xs = [ports[f"in:{m}"].x for m in members]
        boxes = [
            _box(g, dx, dy) for g, dx, dy in groups(scene, "signature")
            if g.data["edge"].split("->")[0] in members
        ]  # fmt: skip
        beside = [b for b in boxes if not any(b.x < x < b.x2 for x in xs)]  # not on its own line
        for left, right in itertools.pairwise(xs):
            inside = [b for b in beside if left < (b.x + b.x2) / 2 < right]
            assert len(inside) <= 1, f"{group.id}: two signatures between {left} and {right}"


@pytest.mark.parametrize(("name", "options"), VIEWS, ids=VIEW_IDS)
def test_lines_keep_6_px_from_stub_text(name: str, options: dict[str, str]) -> None:
    """N8: stub text is a label. Lines that are not its own keep 6 px of air from it."""
    scene, _ = _built(name, **options)
    stubs = [(g, dx, dy) for g, dx, dy in groups(scene, "edge") if g.data.get("stub")]
    for g, dx, dy in stubs:
        mine = set(g.data["edge"].split())
        texts = [t.bbox().moved(dx + g.dx, dy + g.dy) for t in g.children if isinstance(t, Text)]
        texts += [_box(m, dx + g.dx, dy + g.dy) for m, _, _ in _math(g)]
        for other, pts in _edge_points(scene):
            if other is g or mine & set(other.data["edge"].split()):
                continue
            for box in texts:
                near = box.grown(5.5)
                inside = [p for p in pts if near.x < p[0] < near.x2 and near.y < p[1] < near.y2]
                assert not inside, f"{other.data['edge']} passes within 6 px of a stub of {mine}"


def _connectors(scene: Scene, member: str) -> list[Group]:
    """The lines a member drops into its brace or junction: no arrowhead, no stub."""
    return [
        g for g, _, _ in groups(scene, "edge")
        if g.data.get("source") == member and not g.data.get("stub")
        and not any(isinstance(c, Polygon) for c in g.children)
    ]  # fmt: skip


def _distance(box: Box, point: tuple[float, float]) -> float:
    x, y = point
    return math.hypot(max(box.x - x, 0.0, x - box.x2), max(box.y - y, 0.0, y - box.y2))


@pytest.mark.parametrize(("name", "options"), VIEWS, ids=VIEW_IDS)
def test_a_member_signature_sits_at_its_own_connector(name: str, options: dict[str, str]) -> None:
    """M1: the nearest member line of a member's signature is its own, inside its column span.

    The span of a member reaches halfway to each neighbour's column, and to the
    margin at an end of the group. A signature shared below a junction is no
    member's signature.
    """
    scene, builder = _built(name, **options)
    lines = {g.data["edge"]: m for m in builder.unit_of for g in _connectors(scene, m)}
    points = {key: [p for g, pts in _edge_points(scene) if g.data["edge"] == key for p in pts]
              for key in lines}  # fmt: skip
    checked = 0
    for g, dx, dy in groups(scene, "signature"):
        member = g.data["edge"].split("->")[0]
        unit = builder.unit_of.get(member)
        if unit is None or unit.group is None:
            continue
        signatures = {builder.grammar.signature(builder.placed[m].node) for m in unit.nodes}
        if unit.junction and len(signatures) == 1:
            continue  # the one signature under the junction
        box = _box(g, dx, dy)
        near = min(lines, key=lambda k: min(_distance(box, p) for p in points[k]))
        assert lines[near] == member, f"the signature of {member} sits nearest to {near}"
        xs = [builder.placed[m].x for m in unit.nodes]
        k = unit.nodes.index(member)
        lo = (xs[k - 1] + xs[k]) / 2 if k else 32.0
        hi = (xs[k] + xs[k + 1]) / 2 if k + 1 < len(xs) else builder.width - 32.0
        assert lo - 0.5 <= box.x and box.x2 <= hi + 0.5, (
            f"the signature of {member} at {box.x:.1f}..{box.x2:.1f} leaves its column "
            f"span {lo:.1f}..{hi:.1f}"
        )
        checked += 1
    if name == "dscim" and options.get("stages") in (None, "e"):
        assert checked >= 3, "the three discount types"


@pytest.mark.parametrize(("name", "options"), VIEWS, ids=VIEW_IDS)
def test_a_member_drops_one_connector_into_its_brace(name: str, options: dict[str, str]) -> None:
    """M2: one line per member into its brace or junction. The tip fans out to the consumers."""
    scene, _ = _built(name, **options)
    model = dt.load(CIL if name == "cil" else DSCIM).model()
    drawn = scene.node_boxes()
    for group in (g for g in model.groups if g.kind == "one_of"):
        for member in (m for m in group.members if m in drawn):
            found = _connectors(scene, member)
            assert len(found) <= 1, f"{member} drops {len(found)} connectors into its brace"


def test_one_connector_stands_for_every_edge_of_its_member() -> None:
    """M2: a choice feeds two consumers. Each member's one line names both edges (synthetic)."""
    flow = dt.Flow("A choice with two consumers (synthetic)")
    flow.dimension("year", symbol="t")
    a = flow.data("a", dims=["year"], symbol="a")
    b = flow.data("b", dims=["year"], symbol="b")
    m1 = flow.op("m1", [a], symbol=r"\mathcal{F}", short="first")
    m2 = flow.op("m2", [b], symbol=r"\mathcal{G}", short="second")
    p = flow.op("p", [m1, m2], symbol=r"\mathcal{P}", short="p")
    q = flow.op("q", [m1, m2], symbol=r"\mathcal{Q}", short="q")
    flow.data("y", inputs=[p], dims=["year"], symbol="y")
    flow.data("z", inputs=[q], dims=["year"], symbol="z")
    flow.one_of("choice", [m1, m2])
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", NotationWarning)
        scene = flow.scene(theme="math", detail="minimal", stubs="none")
    for member in ("m1", "m2"):
        (line,) = _connectors(scene, member)  # fmt: skip
        assert sorted(line.data["edge"].split()) == [f"{member}->p", f"{member}->q"]


# ---------------------------------------------------------------- the face alone


def test_face_reads_a_node_alone() -> None:
    model = dt.load(example_spec("aggregation")).model()
    face = get_face("notation")()
    ctx = FaceContext(load_theme("math"))
    scene = Scene(theme=load_theme("math"), title="Faces (synthetic)")
    for node in model.nodes:
        geometry = face.measure(node, ctx)
        assert set(geometry.ports) == {f"in:{node.id}", f"out:{node.id}"}
        group = scene.group(node=node.id, role="node")
        face.draw(group, node, geometry, ctx)
        box = group.bbox()
        assert box is not None
        assert box.x >= -0.5 and box.x2 <= geometry.w + 0.5
        assert box.y >= -0.5 and box.y2 <= geometry.h + 0.5


def test_word_width_is_exact_for_upright_words_of_the_math_family() -> None:
    """The family ``math`` draws text in STIX Two Text: letters take the math table's advances."""
    from okasa.faces.notation import SPACE, text_piece, word_width
    from okasa.math import metrics
    from okasa.scene.text import text_width

    letters = sum(metrics.glyph(ord(ch)).advance for ch in "in")
    assert word_width("in", 12.0) == pytest.approx(letters * 12.0)
    assert word_width("a b", 10.0) - word_width("ab", 10.0) == pytest.approx(SPACE * 10.0)
    assert word_width("sum", 12.0, "sans") == text_width("sum", 12.0, "sans")
    assert word_width("e", 12.0, weight=600) == text_width("e", 12.0, "math", 600)
    assert text_piece("in", 12.0, exact=True).width == pytest.approx(letters * 12.0)
    assert text_piece("in", 12.0).width == text_width("in", 12.0, "math")


def test_no_wire_of_the_notation_layout_uses_a_cubic_command() -> None:
    scene = scene_of(ROOT / "docs" / "tutorial" / "towns.yaml")
    wires = [
        item.d
        for group, _, _ in groups(scene, "edge")
        for item in group.children
        if isinstance(item, PathItem)
    ]
    assert wires
    assert not [d for d in wires if "C" in d]
    assert any("Q" in d for d in wires), "the corners are rounded"


def test_w_enters_sum_w_from_the_side_and_crosses_no_other_wire() -> None:
    scene = scene_of(ROOT / "docs" / "tutorial" / "towns.yaml")
    wires = {
        (g.data.get("source"), g.data.get("target")): next(
            c.d for c in g.children if isinstance(c, PathItem)
        )
        for g, _, _ in groups(scene, "edge")
    }
    d = wires[("population", "sum_w")]
    points = [(float(x), float(y)) for x, y in re.findall(r"(-?[\d.]+),(-?[\d.]+)", d)]
    assert points[-1][1] == pytest.approx(points[-2][1]), "the last run is level: a side entry"
    assert points[-1][0] > points[-2][0], "it arrives from the left"


def test_w_leaves_by_one_stem_and_sum_w_drops_straight_into_n() -> None:
    scene = scene_of(ROOT / "docs" / "tutorial" / "towns.yaml")
    wires = {
        (g.data.get("source"), g.data.get("target")): next(
            c.d for c in g.children if isinstance(c, PathItem)
        )
        for g, _, _ in groups(scene, "edge")
    }
    starts = {
        re.findall(r"M([\d.]+),([\d.]+)", d)[0] for k, d in wires.items() if k[0] == "population"
    }
    assert len(starts) == 1, "one exit, then a branch"
    down = wires[("sum_w", "total_w")]
    assert len(set(re.findall(r"[ML]([\d.]+),", down))) == 1, "sum W drops straight into N"
