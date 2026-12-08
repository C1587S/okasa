"""The rupestre layout: a painted frieze, one glyph per meaning."""

from __future__ import annotations

import hashlib
import re
import subprocess
import sys
import warnings
from pathlib import Path
from typing import Any

import pytest

import okasa as dt
import okasa._experimental
from okasa._experimental import SURFACES, ExperimentalWarning
from okasa.layouts import available_layouts, get_layout, layouts_for
from okasa.layouts.rupestre import (
    DOTS_SENTENCE,
    DOTS_UNKNOWN,
    FOOTPRINT_SENTENCE,
    HEADING,
    LEGEND,
    MUISCA_SENTENCE,
    SUBTITLE,
)
from okasa.presets import NoticeHook
from okasa.provenance import PlanDocument, plan_for
from okasa.provenance.model import DimSize, Gap, Output, Step, Transform
from okasa.scene import Scene
from okasa.scene.parts import PRESET_HOOK
from okasa.testing import check_scene, check_svg, text_overlaps
from okasa.themes import load_theme
from tests.unit.v02_copies import example_spec

ROOT = Path(__file__).resolve().parents[3]
EX = ROOT / "examples"
SOURCES = {
    "quickstart": (EX / "quickstart" / "spec.yaml", None),
    "cil": (example_spec("aggregation"), None),
    "cil_inspect": (
        example_spec("aggregation"),
        ROOT
        / "tests"
        / "fixtures"
        / "adapters"
        / "cil_regionalization"
        / "plan.inspect.synthetic.json",
    ),
    "dscim": (
        example_spec("damages"),
        ROOT / "tests" / "fixtures" / "adapters" / "dscim" / "plan.inspect.synthetic.json",
    ),
}
NAMES = list(SOURCES)


def flow_of(name: str) -> dt.Flow:
    spec, plan = SOURCES[name]
    flow = dt.Flow.from_spec(dt.load(spec).spec)
    if plan is not None:
        flow.bind_plan(PlanDocument.from_json(plan.read_text(encoding="utf-8")))
    return flow


def scene_of(name: str, **options: Any) -> Scene:
    return flow_of(name).scene(layout="rupestre", **options)


def facts(scene: Scene) -> dict[str, Any]:
    return scene.meta["rupestre"]  # type: ignore[no-any-return]


def texts(scene: Scene) -> list[str]:
    return [t.plain for t, _ in scene.texts()]


# ------------------------------------------------------------------ synthetic plans


def step(
    sid: str,
    number: str,
    op: str,
    inputs: list[str],
    dims: list[tuple[str, int | None]],
    transform: list[Transform] | None = None,
    couples: list[str] | None = None,
    file: str | None = None,
    title: str | None = None,
) -> Step:
    output = Output(
        name=sid, dims=[DimSize(name=n, size=s) for n, s in dims], file=file if file else None
    )
    return Step(
        id=sid,
        number=number,
        group=int(number.split(".")[0]),
        op=op,
        title=title or sid,
        inputs=inputs,
        outputs=[output],
        transform=transform or [],
        couples=couples or [],
    )


LOAD = step("src", "1.1", "load", [], [("a", 3), ("b", 12), ("year", 2024)])


def plan_scene(
    steps: list[Step], gaps: list[Gap] | None = None, noted: bool = False, **options: Any
) -> Scene:
    base = plan_for(flow_of("quickstart").model())
    plan = base.model_copy(update={"steps": [LOAD, *steps], "gaps": gaps or []})
    flow = flow_of("quickstart").bind_plan(plan)
    if noted:  # the title block reads the gaps from the spec of the plan
        flow.spec.meta["plan"] = {"gaps": [g.model_dump() for g in gaps or []]}
    return flow.scene(layout="rupestre", **options)


def glyph_of(*steps: Step, gaps: list[Gap] | None = None) -> str:
    scene = plan_scene(list(steps), gaps)
    return facts(scene)["glyphs"][steps[-1].id]  # type: ignore[no-any-return]


# ------------------------------------------------------------------ registry


def test_registered_with_the_contract_and_warns_once(monkeypatch: pytest.MonkeyPatch) -> None:
    cls = get_layout("rupestre")
    assert cls.supports == frozenset({"flow"})
    assert cls.draws_nodes is False
    assert {"width": None, "per_row": 7}.items() <= cls.option_defaults().items()
    assert "rupestre" in available_layouts() and "rupestre" in layouts_for("flow")
    assert "rupestre" in SURFACES
    monkeypatch.setattr(okasa._experimental, "_seen", set())
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        scene_of("quickstart")
        scene_of("quickstart")
    found = [w for w in caught if issubclass(w.category, ExperimentalWarning)]
    assert len(found) == 1
    assert str(found[0].message) == SURFACES["rupestre"]


def test_per_row_is_checked() -> None:
    with pytest.raises(ValueError, match="per_row"):
        scene_of("quickstart", per_row=1)


# ------------------------------------------------------------------ contracts


@pytest.mark.parametrize("name", NAMES)
@pytest.mark.parametrize("theme", ["paper", "print"])
@pytest.mark.parametrize("width", [None, 700])
def test_every_example_passes_the_checks(name: str, theme: str, width: int | None) -> None:
    flow = flow_of(name)
    scene = flow.scene(layout="rupestre", theme=theme, width=width)
    check_scene(scene)
    assert text_overlaps(scene) == []
    check_svg(flow.to_svg(layout="rupestre", theme=theme, width=width))


@pytest.mark.parametrize("name", NAMES)
def test_width_is_kept(name: str) -> None:
    assert scene_of(name).width <= 1600
    assert scene_of(name, width=700).width <= 700


def test_dscim_has_two_rows_wide_and_more_narrow() -> None:
    wide, narrow = facts(scene_of("dscim")), facts(scene_of("dscim", width=700))
    assert len(wide["rows"]) == 2
    assert len(narrow["rows"]) > 2


_RENDER = """
import hashlib, sys, warnings
warnings.simplefilter("ignore")
import okasa as dt
from okasa.provenance import PlanDocument
out = []
for spec, plan in {cases!r}:
    flow = dt.Flow.from_spec(dt.load(spec).spec)
    if plan:
        flow.bind_plan(PlanDocument.from_json(open(plan, encoding="utf-8").read()))
    for theme in ("paper", "print"):
        for width in (None, 700):
            svg = flow.to_svg(layout="rupestre", theme=theme, width=width)
            out.append(hashlib.sha256(svg.encode()).hexdigest())
print("\\n".join(out))
"""


def test_bytes_do_not_depend_on_the_hash_seed() -> None:
    cases = [(str(a), str(b) if b else None) for a, b in SOURCES.values()]
    code = _RENDER.format(cases=cases)
    runs = []
    for seed in ("0", "1"):
        done = subprocess.run(
            [sys.executable, "-c", code],
            capture_output=True,
            text=True,
            check=True,
            env={"PYTHONHASHSEED": seed, "PATH": "/usr/bin:/bin"},
            cwd=ROOT,
        )
        runs.append(done.stdout)
    assert runs[0] == runs[1] and runs[0].strip()


def test_the_pdf_is_stable() -> None:
    flow = flow_of("dscim")
    try:
        first = flow.to_pdf(layout="rupestre")
    except Exception as error:  # the export extra is not installed
        pytest.skip(str(error))
    second = flow.to_pdf(layout="rupestre")
    assert (first.startswith(b"%PDF") and first == second) or _same_but_dates(first, second)


def _same_but_dates(a: bytes, b: bytes) -> bool:
    strip = re.compile(rb"/(CreationDate|ModDate)\s*\([^)]*\)|/ID\s*\[[^\]]*\]")
    return strip.sub(b"", a) == strip.sub(b"", b)


@pytest.mark.parametrize("name", NAMES)
def test_no_filter_image_pattern_or_gradient(name: str) -> None:
    svg = flow_of(name).to_svg(layout="rupestre")
    for word in ("<filter", "feTurbulence", "<image", "<pattern", "Gradient"):
        assert word not in svg, word


@pytest.mark.parametrize("name", NAMES)
@pytest.mark.parametrize("theme", ["paper", "print"])
def test_the_brand_stays_out(name: str, theme: str) -> None:
    from okasa._chrome import mark_path
    from tests.unit.test_brand import _COLOURS

    svg = flow_of(name).to_svg(layout="rupestre", theme=theme)
    assert not re.search(_COLOURS, svg, re.I)
    assert mark_path()[:40] not in svg


@pytest.mark.parametrize("name", NAMES)
def test_print_is_one_colour(name: str) -> None:
    svg = flow_of(name).to_svg(layout="rupestre", theme="print")
    paints = re.findall(r'(?:fill|stroke)="#([0-9a-fA-F]{6})"', svg)
    assert paints
    for hexed in paints:
        assert hexed[0:2] == hexed[2:4] == hexed[4:6], hexed


# ------------------------------------------------------------------ the legend and the words


def test_legend_lists_the_glyphs_drawn_in_order() -> None:
    order = list(LEGEND)
    for name in NAMES:
        scene = scene_of(name)
        listed = facts(scene)["legend"]
        assert listed == sorted(listed, key=order.index)
        assert listed[-1] == "dots"
        drawn = set(facts(scene)["glyphs"].values())
        for key in ("toad", "ladder", "spiral", "comb", "rays", "coupled", "stone"):
            assert (key in listed) == (key in drawn), (name, key)
        assert ("rings" in listed) is True
        assert ("rhombs" in listed) == ("rhombs" in drawn)
        names = [t for t in texts(scene) if t in {v[0] for v in LEGEND.values()}]
        assert {LEGEND[k][0] for k in listed} <= set(names)
    assert "footprints" in facts(scene_of("dscim"))["legend"]
    assert (
        "footprints"
        not in facts(plan_scene([step("s1", "2.1", "map", ["src"], [("a", 3)])]))["legend"]
    )
    assert "rhombs" in facts(scene_of("cil_inspect"))["legend"]
    assert "incomplete" in facts(scene_of("cil_inspect"))["legend"]
    assert "incomplete" not in facts(scene_of("dscim"))["legend"]


def test_the_sentences_are_exact() -> None:
    for name in NAMES:
        lines = " ".join(texts(scene_of(name, width=1600)))
        flat = re.sub(r"\s+", " ", lines)
        for sentence in (FOOTPRINT_SENTENCE, MUISCA_SENTENCE):
            assert all(part in flat for part in _chunks(sentence)), (name, sentence)
    scene = scene_of("cil_inspect")
    assert any(t.startswith("Schematic.") for t in texts(scene))
    flat = " ".join(texts(scene))
    assert "24,378 has five dots." in flat
    assert DOTS_SENTENCE.split(". ")[0] in flat
    assert DOTS_UNKNOWN.split(" and")[0] in flat
    assert "Muisca symbolism." in flat
    assert MUISCA_SENTENCE.startswith("Glyphs are drawn freely")


def _chunks(sentence: str) -> list[str]:
    """The words of a sentence, in runs of five: a wrapped sentence keeps each run on a line."""
    words = sentence.split()
    return [" ".join(words[i : i + 5]) for i in range(0, len(words), 5)]


def test_experimental_is_in_the_subtitle_and_in_the_heading_of_a_preset() -> None:
    scene = scene_of("quickstart")
    assert any(t.startswith("EXPERIMENTAL ·") for t in texts(scene))
    assert SUBTITLE.startswith("EXPERIMENTAL ·")
    token = PRESET_HOOK.set(NoticeHook())
    try:
        scene = scene_of("quickstart")
    finally:
        PRESET_HOOK.reset(token)
    listed = texts(scene)
    assert HEADING + " · EXPERIMENTAL" in listed
    assert SUBTITLE not in listed


@pytest.mark.parametrize("name", NAMES)
def test_every_glyph_has_a_title_and_a_sub_label(name: str) -> None:
    scene = scene_of(name)
    groups = [
        (g, i)
        for g, i in ((item, item) for item, _, _ in scene.walk())
        if getattr(g, "role", None) in ("node", "sink", "gap")
    ]
    assert groups
    for group, _ in groups:
        inside = [t for t in group.children if hasattr(t, "plain")]
        assert len(inside) >= 2, (group.node, group.role)
    drawn = facts(scene)["labels"]
    assert all(len(lines) >= 2 for lines in drawn.values())


# ------------------------------------------------------------------ rules


def test_glyph_rules() -> None:
    sel = Transform(dim="b", kind="select", by="labels")
    by_data = Transform(dim="b", kind="select", by="data", decided_by="src")
    assert facts(plan_scene([]))["glyphs"]["src"] == "rings"
    cases = {
        "coupled": step("s1", "2.1", "opaque", ["src"], [("a", 3), ("b", 12)], couples=["b"]),
        "stone": step("s2", "2.2", "map", ["src"], [("a", 3), ("b", 12), ("c", 4)]),
        "ladder": step(
            "s3",
            "2.3",
            "contract",
            ["src"],
            [("a", 3), ("g", 5), ("year", 2024)],
            [Transform(dim="b", kind="contract-into", into="g")],
        ),
        "spiral": step(
            "s4",
            "2.4",
            "reduce",
            ["src"],
            [("a", 3), ("year", 2024)],
            [Transform(dim="b", kind="reduce")],
        ),
        "comb": step("s5", "2.5", "select", ["src"], [("a", 3), ("b", 4), ("year", 2024)], [sel]),
        "comb2": step(
            "s6", "2.6", "select", ["src"], [("a", 3), ("b", 4), ("year", 2024)], [by_data]
        ),
        "rays": step(
            "s7",
            "2.7",
            "introduce",
            ["src"],
            [("a", 3), ("b", 12), ("year", 2024), ("stat", 1)],
            [Transform(dim="stat", kind="introduce", size=1)],
        ),
        "toad": step("s8", "2.8", "map", ["src"], [("a", 3), ("b", 12), ("year", 2024)]),
    }
    scene = plan_scene(list(cases.values()))
    got = facts(scene)["glyphs"]
    assert got["s1"] == "coupled"
    assert got["s2"] == "stone"
    assert got["s3"] == "ladder"
    assert got["s4"] == "spiral"
    assert got["s5"] == "comb" and got["s6"] == "comb"
    assert got["s7"] == "rays"
    assert got["s8"] == "toad"
    labels = facts(scene)["labels"]
    assert "couples b" in labels["s1"]
    assert "not stated: year, c" in labels["s2"]
    assert "selects b" in labels["s5"]
    assert "selects b by src" in labels["s6"]
    assert "adds stat" in labels["s7"]
    assert "no dimension changes" in labels["s8"]
    # no known input: an empty stone, never a guess
    assert glyph_of(step("s9", "2.9", "map", [], [("a", 3)])) == "stone"
    # a broadcast the plan states adds no data: the toad, with the dimension laid over
    other = step("o1", "1.2", "load", [], [("a", 3), ("lay", 2)])
    extra = step(
        "s10",
        "2.1",
        "map",
        ["src", "o1"],
        [("a", 3), ("b", 12), ("year", 2024)],
        [Transform(dim="lay", kind="broadcast")],
    )
    scene = plan_scene([other, extra])
    assert facts(scene)["glyphs"]["s10"] == "toad"
    assert "lays over lay" in facts(scene)["labels"]["s10"]
    # an output that gains a dimension from a second input is never the toad
    joined = step(
        "s12", "2.1", "map", ["src", "o1"], [("a", 3), ("b", 12), ("year", 2024), ("lay", 2)]
    )
    scene = plan_scene([other, joined])
    assert facts(scene)["glyphs"]["s12"] == "rays"
    assert "joins lay" in facts(scene)["labels"]["s12"]
    # a written file draws a rhomb after its step
    written = step("s11", "2.1", "map", ["src"], [("a", 3)], file="out/x_y.parquet")
    scene = plan_scene([written])
    assert facts(scene)["glyphs"]["s11>s11"] == "rhombs"
    assert facts(scene)["rows"][0][-1] == "s11>s11"
    assert any(g.role == "sink" for g, _, _ in _groups(scene))


def _groups(scene: Scene) -> list[tuple[Any, float, float]]:
    return [(i, x, y) for i, x, y in scene.walk() if getattr(i, "role", None) is not None]


def test_gaps() -> None:
    plain = step("s1", "2.1", "map", ["src"], [("a", 3), ("b", 12), ("year", 2024)])
    red = step(
        "s2",
        "2.2",
        "reduce",
        ["s1"],
        [("a", 3), ("year", 2024)],
        [Transform(dim="b", kind="reduce")],
    )

    def gap(kind: str, on: str | None) -> Gap:
        return Gap(kind=kind, text="Not stated.", step=on)  # type: ignore[arg-type]

    base = facts(plan_scene([plain, red]))
    assert "s2:upstream" not in base["glyphs"]
    up = plan_scene([plain, red], [gap("upstream", "s2")])
    ids = facts(up)["rows"][0]
    assert ids.index("s2:upstream") == ids.index("s2") - 1
    assert "INCOMPLETE · steps before the tool" in facts(up)["labels"]["s2:upstream"]
    unknown = plan_scene([plain, red], [gap("unknown-op", "s2")])
    assert facts(unknown)["glyphs"]["s2"] == "toad"
    assert "INCOMPLETE · unknown operation" in facts(unknown)["labels"]["s2"]
    faded = plan_scene([plain, red], [gap("not-modelled", "s2")])
    assert facts(faded)["glyphs"]["s2"] == "spiral"
    assert "INCOMPLETE · not modelled" in facts(faded)["labels"]["s2"]
    assert "incomplete" in facts(faded)["legend"]
    loose = plan_scene([plain, red], [gap("conflict", None)], noted=True)
    assert facts(loose)["glyphs"].keys() == base["glyphs"].keys()
    assert any("INCOMPLETE · 1 gap" in t for t in texts(loose))
    assert "incomplete" not in facts(loose)["legend"]
    assert facts(faded)["glyphs"].keys() == base["glyphs"].keys()


def test_dots_equal_the_digits() -> None:
    saw = {0: False, 10: False}
    for name in NAMES:
        for rows in facts(scene_of(name))["tracks"].values():
            for _, dots, size in rows:
                digits = re.sub(r"\D", "", size) if re.fullmatch(r"[\d,]+", size) else ""
                if digits and int(digits) > 0:
                    assert dots == min(10, len(digits)), (size, dots)
                else:
                    assert dots == 0, (size, dots)
                    saw[0] = True
    big = step("s1", "2.1", "map", ["src"], [("a", 3), ("huge", 12_345_678_901_234)])
    zero = step("s2", "2.2", "map", ["src"], [("a", 0)])
    tracks = facts(plan_scene([big, zero]))["tracks"]
    assert ("huge", 10, "12,345,678,901,234") in tracks["s1"]
    assert ("a", 0, "0") in tracks["s2"]
    assert saw[0]


def test_unknown_sizes_print_a_question_mark_without_dots() -> None:
    scene = scene_of("quickstart")
    rows = facts(scene)["tracks"]["simulations"]
    by_name = {n: (d, s) for n, d, s in rows}
    for dim in ("time", "lat", "lon"):
        assert by_name[dim] == (0, "?")
    assert "?" in texts(scene)
    assert not any("has" in t and "dot" in t for t in texts(scene) if t.startswith("Dots:"))


def test_later_and_cross_row_reads_are_text() -> None:
    scene = scene_of("dscim")
    also = facts(scene)["reads_as_text"]
    assert also["gc_ext"] == ["1.3"]
    assert ", ".join(also["global_damages"]) == "1.3, 2.1"
    assert "also reads 1.3" in facts(scene)["labels"]["gc_ext"]
    assert any(line.startswith("also reads") for line in facts(scene)["labels"]["fit"])
    rows = facts(scene)["rows"]
    second = set(rows[1])
    assert "dfac" in second
    assert "4.1" in also["dfac"] or "5.2" in also["dfac"]
    cil = facts(scene_of("cil_inspect"))["reads_as_text"]
    assert cil["quantiles"] == ["1.4", "2.3"]
    assert cil["attach_share"] == ["3.3"]
    assert "also reads 3.3" in facts(scene_of("cil_inspect"))["labels"]["attach_share"]


# ------------------------------------------------------------------ tokens


def test_tokens_default_and_shipped() -> None:
    dark = load_theme("dark")
    c = dark.colors
    assert dark.rupestre.model_dump() == {
        "stone": c.canvas,
        "pigment": c.ink,
        "faded": c.grid,
        "ink": c.ink,
        "muted": c.muted,
    }
    paper, plain = load_theme("paper").rupestre, load_theme("print").rupestre
    assert paper.model_dump() == {
        "stone": "#EFE6D8",
        "pigment": "#A9432A",
        "faded": "#C9A898",
        "ink": "#3B2A22",
        "muted": "#6B5A4E",
    }
    assert plain.model_dump() == {
        "stone": "#FFFFFF",
        "pigment": "#111111",
        "faded": "#9A9A9A",
        "ink": "#111111",
        "muted": "#4D4D4D",
    }
    svg = flow_of("quickstart").to_svg(layout="rupestre", theme="dark")
    assert "#A9432A" not in svg
    assert hashlib.sha256(svg.encode()).hexdigest()


def test_upstream_marks_are_drawn_narrow_too() -> None:
    for width in (None, 700):
        scene = scene_of("cil_inspect", width=width)
        glyphs = facts(scene)["glyphs"]
        assert glyphs["tree:upstream"] == glyphs["hist:upstream"] == "toad"
        gaps = [g for g, _, _ in _groups(scene) if g.role == "gap"]
        assert len(gaps) == 2
        for group in gaps:
            assert len([t for t in group.children if hasattr(t, "plain")]) >= 2
            assert any(hasattr(c, "d") for c in group.children)
        assert "incomplete" in facts(scene)["legend"]


def test_print_through_the_command_line_path_is_one_colour() -> None:
    from okasa.cli import _render_source

    flow = _render_source(
        str(
            ROOT
            / "tests"
            / "fixtures"
            / "adapters"
            / "cil_regionalization"
            / "plan.inspect.synthetic.json"
        )
    )
    svg = flow.to_svg(layout="rupestre", theme="print")
    for hexed in re.findall(r'(?:fill|stroke)="#([0-9a-fA-F]{6})"', svg):
        assert hexed[0:2] == hexed[2:4] == hexed[4:6], hexed


def test_minimal_keeps_the_step_numbers() -> None:
    scene = scene_of("cil_inspect", detail="minimal")
    labels = facts(scene)["labels"]
    assert any(line.startswith("also reads") for line in labels["quantiles"])
    assert any(re.fullmatch(r"3\.\d", t) for t in texts(scene))
