"""Figures of a plan read from a document."""

from __future__ import annotations

import itertools
import json
import re
from pathlib import Path
from typing import Any

import pytest

from okasa.adapters.cil_documents import document_plan
from okasa.flow import Flow
from okasa.layouts import get_layout
from okasa.layouts.reductions import _pairs, _path, _symbols
from okasa.provenance.commute import commutation
from okasa.provenance.doctext import guards_line
from okasa.scene import Scene
from okasa.spec.io import from_dict
from okasa.themes import load_theme

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "cil_documents" / "draft"
TIME = "2026-01-01T00:00:00Z"
CASES = ("default.manifest.json", "default.dryrun.json", "warming.manifest.json")
LAYOUTS = ("reductions", "method-steps", "graph", "minard", "sankey")


def plan_of(name: str):  # type: ignore[no-untyped-def]
    return document_plan(FIXTURES / name, run_time=TIME)


def flow_of(plan) -> Flow:  # type: ignore[no-untyped-def]
    assert plan.spec is not None
    return Flow.from_spec(from_dict(plan.spec)).bind_plan(plan)


def scene_of(name: str, layout: str, detail: str = "full") -> Scene:
    model = flow_of(plan_of(name)).model()
    return get_layout(layout)().build(model, detail=detail, theme=load_theme("light"))


def words(scene: Scene) -> str:
    return "\n".join(t.plain for t, _ in scene.texts())


def flat(scene: Scene) -> str:
    return " ".join(words(scene).split())


# ------------------------------------------------------------------ badge and footer


@pytest.mark.parametrize("layout", LAYOUTS)
def test_the_manifest_badge_and_footer(layout: str) -> None:
    text = flat(scene_of("default.manifest.json", layout))
    assert layout in ("minard", "sankey") or "AS-RUN · read from the manifest" in text
    assert "As run: read from the manifest default.manifest.json" in text
    assert "written by cil_regionalization@70c4ab5." in text
    assert "Nothing was run" not in text and "concept mode" not in text
    assert "Read with okasa's draft copy of the cil_regionalization contract." in text


@pytest.mark.parametrize("layout", LAYOUTS)
def test_the_dry_run_badge_and_footer(layout: str) -> None:
    text = flat(scene_of("default.dryrun.json", layout))
    assert layout in ("minard", "sankey") or "PLANNED · read from the dry run" in text
    assert "Planned: read from the dry run default.dryrun.json" in text
    assert "Nothing was run." in text and "concept mode" not in text


def test_a_warming_manifest_never_says_nothing_was_run() -> None:
    assert "Nothing was run" not in words(scene_of("warming.manifest.json", "reductions"))


def test_the_commit_is_not_recorded_when_the_document_has_none(tmp_path: Path) -> None:
    data: dict[str, Any] = json.loads((FIXTURES / "default.manifest.json").read_text("utf-8"))
    data["library"].pop("commit", None)
    path = tmp_path / "doc.manifest.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    model = flow_of(document_plan(path, run_time=TIME)).model()
    scene = get_layout("reductions")().build(model, detail="full", theme=load_theme("light"))
    assert "cil_regionalization, commit not recorded" in words(scene)
    assert "@draft" not in words(scene)


# ------------------------------------------------------------------ reductions


@pytest.mark.parametrize("name", CASES)
def test_reductions_draws_a_table_and_no_square(name: str) -> None:
    scene = scene_of(name, "reductions")
    text = words(scene)
    assert "Pairs the document states" in text and "Path of the run" in text
    assert "Does the square commute" not in text and "not computed" not in text
    assert "Both paths end in" not in text and "property not declared" not in text
    assert "linear on a fixed set" not in text and "The run takes" not in text
    assert not [g for g, _, _ in scene.walk() if getattr(g, "role", "") == "square"]


@pytest.mark.parametrize("name", ["default.manifest.json", "default.dryrun.json"])
def test_the_pairs_table_of_the_fixture(name: str) -> None:
    plan = plan_of(name)
    pairs = _pairs(plan, _path(plan, _symbols(plan)))
    assert [r.kind for r in pairs.rows] == ["no"] * 4  # the order constraints, and nothing else
    assert [(r.first.number, r.then.number) for r in pairs.rows] == [
        ("2.5", "3.3"),
        ("2.6", "3.3"),
        ("2.8", "3.3"),
        ("3.1", "3.3"),
    ]
    # a sum and a mean with no constraint are not stated: never drawn as agreeing
    assert [(a.number, b.number) for a, b in pairs.unstated] == [
        ("2.6", "2.8"),
        ("2.6", "3.2"),
        ("2.8", "3.2"),
        ("3.2", "3.3"),
    ]
    assert pairs.agree == 0
    for row in pairs.rows:  # every verdict is the one commutation gives
        assert row.found == commutation(plan, row.first, row.then)
    text = " ".join(words(scene_of(name, "reductions")).split())
    assert "4 pairs of reducing steps are not stated: 2.6 and 2.8" in text
    assert "the plan is incomplete there, and okasa does not draw them as agreeing" in text
    assert text.count("does not commute with the") == 4 and "agree if" not in text


@pytest.mark.parametrize("name", CASES)
def test_the_nodes_hold_the_dims_out_of_the_document(name: str) -> None:
    data = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
    plan = plan_of(name)
    path = _path(plan, _symbols(plan))
    stated = {tuple(s["dims_out"]) for s in data["steps"]}
    assert path.nodes and all(node.dims in stated for node in path.nodes)
    if name.startswith("default"):
        assert [n.dims for n in path.nodes] == [
            ("hierid", "year"),
            ("ISO", "ID_1", "year"),
            ("ISO", "ID_1", "window"),
            ("ISO", "ID_1", "batch", "rcp", "gcm", "iam", "ssp", "window"),
            ("ISO", "ID_1", "batch", "rcp", "iam", "ssp", "window", "statistic"),
        ]
        assert [s.number for _, _, s in path.edges][-2:] == ["3.2", "3.3"]  # two parallel edges


# ------------------------------------------------------------------ guards


@pytest.mark.parametrize("layout", ["method-steps", "graph", "sankey", "minard"])
def test_no_guard_has_a_row_a_node_or_a_band(layout: str) -> None:
    line = guards_line(plan_of("default.manifest.json"))
    text = flat(scene_of("default.manifest.json", layout)).replace(line, "")
    assert not re.search(r"\b2\.[27] check\b|\b3\.[67] check\b", text)
    assert "refuse a short window" not in text.replace("refuses a leaf that has no row", "")
    assert "refuse infinite values" not in text


def test_method_steps_gives_each_guard_sentence_once() -> None:
    text = flat(scene_of("default.manifest.json", "method-steps"))
    assert text.count("guard 2.7 · refuses a leaf that has no row for a year of a window") == 1
    assert text.count("guard 2.2 · refuses a leaf, a sibling or a table") == 1
    assert "Side outputs" in text and "refuse_infinite" not in text


def test_sankey_and_minard_name_the_guards_in_one_footer_line() -> None:
    line = guards_line(plan_of("default.manifest.json"))
    assert line == (
        "Guards: 2.2 and 2.4 refuse statistics, 2.7 refuse a short window, "
        "3.6 refuse infinite values, 3.7 check the quantile order."
    )
    for layout in ("sankey", "minard"):
        assert line in words(scene_of("default.manifest.json", layout)).replace("\n", " ")


def test_a_band_label_is_the_step_title() -> None:
    assert "result of" not in words(scene_of("default.manifest.json", "sankey"))


# ------------------------------------------------------------------ titles, formulas, changes


def test_no_placeholder_glyph_in_a_document_figure() -> None:
    for layout in ("method-steps", "graph"):
        assert "ƒ" not in words(scene_of("default.manifest.json", layout))


def test_a_contraction_into_two_columns_reads_as_one_key() -> None:
    for layout in ("method-steps", "graph"):
        assert "ISO, ID_1" in flat(scene_of("default.manifest.json", layout))
    assert "hierid → ISO, ID_1" in flat(scene_of("default.manifest.json", "minard"))


def test_method_steps_leads_with_the_plan_number_and_sets_the_note_roman() -> None:
    scene = scene_of("default.manifest.json", "method-steps")
    text = words(scene)
    assert "plan step" not in text and re.search(r"^2\.6$", text, re.M)
    notes = [t for t, _ in scene.texts() if t.plain.startswith("Keeps its order")]
    assert notes and not any(getattr(t, "italic", False) for t in notes)


def test_a_document_plan_formula_names_no_array_it_does_not_hold() -> None:
    plan = plan_of("default.manifest.json")
    for step in (s for s in plan.steps if s.op != "load"):
        assert "γ" not in step.formula
        assert ("ω" in step.formula) == (step.params.get("weighted") is True)


def test_the_png_of_a_document_plan_has_no_caption_that_repeats_the_title(tmp_path: Path) -> None:
    import struct

    from okasa.cli import main

    def height(*extra: str) -> int:
        out = tmp_path / f"{len(extra)}.png"
        args = ["plan", str(FIXTURES / "default.manifest.json"), "--adapter", "cil_regionalization"]
        assert main([*args, "--view", "png", "--layout", "sankey", "-o", str(out), *extra]) == 0
        return int(struct.unpack(">II", out.read_bytes()[16:24])[1])

    assert height() < height("--caption", "cil_regionalization · stage all · manifest")


# ------------------------------------------------------------------ run order


def _loadable() -> list[str]:
    out = []
    for path in sorted(FIXTURES.glob("*.json")):
        try:
            document_plan(path, run_time=TIME)
        except Exception:
            continue
        out.append(path.name)
    return out


@pytest.mark.parametrize("name", _loadable())
def test_method_steps_rows_follow_the_n_of_the_document(name: str) -> None:
    plan = plan_of(name)
    n_of = {s.number: s.n for s in plan.steps if s.n is not None}
    if not n_of:
        pytest.skip("a refused document holds no steps")
    scene = scene_of(name, "method-steps")
    runs: list[list[int]] = [[]]
    for text, _ in scene.texts():
        plain = text.plain
        if plain.startswith("Side outputs"):
            runs.append([])
        elif plain in n_of and not re.search(r"\bguard\b", plain):
            runs[-1].append(n_of[plain])
    for run in runs:
        assert run == sorted(run)
        assert len(run) == len(set(run))
    assert sum(len(r) for r in runs) > 0


# ------------------------------------------------------------------ panel a ends at the output


@pytest.mark.parametrize("name", _loadable())
def test_the_last_node_of_the_path_holds_the_dims_out_of_the_writing_step(name: str) -> None:
    plan = plan_of(name)
    if not plan.steps:
        pytest.skip("a refused document holds no steps")
    data: dict[str, Any] = json.loads((FIXTURES / name).read_text("utf-8"))
    writes = [s for s in data.get("steps", []) if s.get("kind") == "write"]
    if not writes:
        pytest.skip("the document holds no write step")
    final = writes[-1]
    path = _path(plan, _symbols(plan))
    assert path.nodes
    assert list(path.nodes[-1].dims) == final["dims_out"]


def test_a_guard_prints_once_in_method_steps() -> None:
    text = words(scene_of("warming.manifest.json", "method-steps"))
    assert text.count("guard 6.2") == 1
    assert text.count("guard 3.2") == 1


# ------------------------------------------------------------------ datasheet


@pytest.mark.parametrize("name", ["default.manifest.json", "warming.manifest.json"])
def test_the_datasheet_of_a_manifest_follows_the_document_rules(name: str) -> None:
    plan = plan_of(name)
    scene = scene_of(name, "datasheet")
    plain = flat(scene)
    assert "AS-RUN · read from the manifest" in plain
    assert plan.document is not None and plan.document.created
    assert "DATE ?" not in plain and plan.document.created[:10] in plain
    assert "ƒ" not in plain and "M^" not in plain
    guards = {s.id for s in plan.steps if s.op == "check"}
    assert guards
    shown = {t.plain for t, _ in scene.texts()}
    assert not guards & shown
    assert "write_statistics" not in shown
    pins = [t.plain for t, _ in scene.texts() if re.fullmatch(r"PIN \d+", t.plain.upper())]
    assert len(pins) == len(set(pins))
    assert "statistics.parquet" in shown and "out.statistics" not in shown
    assert "montecarlo" not in shown  # an input pin keeps its symbol or its name
    out_pins = int(re.search(r"(\d+) output pins", scene.desc).group(1))  # type: ignore[union-attr]
    files = [o for s in plan.steps if s.op != "load" for o in s.outputs if o.file]
    assert out_pins <= len(files) + 1  # one pin for each file, and a side output at most


def test_the_datasheet_of_a_dry_run_says_planned() -> None:
    assert "PLANNED · read from the dry run" in flat(scene_of("default.dryrun.json", "datasheet"))


# ------------------------------------------------------------------ PAIRS in the text view


@pytest.mark.parametrize("name", _loadable())
def test_show_lists_every_pair_the_document_states(name: str) -> None:
    from okasa.provenance.doctext import pair_lines

    plan = plan_of(name)
    if not plan.steps:
        pytest.skip("a refused document holds no steps")
    data: dict[str, Any] = json.loads((FIXTURES / name).read_text("utf-8"))
    number = {s.id: s.number for s in plan.steps}
    expected = {(number[p["before"]], number[p["after"]], "≠") for p in data["order_constraints"]}
    lines = pair_lines(plan)
    joined = " ".join(" ".join(lines).split())
    assert lines[0].startswith("PAIRS") and "never reads it as commuting" in joined
    found = set()
    for row in lines[1:]:
        m = re.match(r"\s+(.)\s+(\d+\.\d+) .*? before {2}(\d+\.\d+) ", row)
        if m:
            found.add((m.group(2), m.group(3), m.group(1)))
    assert found == expected
    for p in data["order_constraints"]:  # the reason is quoted, as written
        assert p["reason"] in joined


def test_the_text_view_has_a_pairs_section() -> None:
    from okasa.provenance.text import render_text

    text = render_text(plan_of("default.manifest.json"))
    assert "\nPAIRS" in text
    assert "≠  2.5 subtract the sibling" in text and "not linear in the pooled draws" in text
    assert "differ in general" not in text and "agree" not in text.split("\nPAIRS")[1][:2000]


# ------------------------------------------------------------------ the rest of the critic's list


def test_reductions_says_what_it_does_not_draw_and_why() -> None:
    text = " ".join(flat(scene_of("default.manifest.json", "reductions")).split())
    assert (
        "On the path, no key changes: 3.5 share of the weight basis. "
        "Side output: 3.8 summarise target coverage." in text
    )
    assert "left out:" not in text and "weight_share" not in text
    assert "stated pairs on this path agree" not in text
    assert "okasa does not draw them as agreeing" in text


@pytest.mark.parametrize("name", ["default.manifest.json", "warming.manifest.json"])
def test_the_path_counts_agree_with_the_pairs_of_the_text_view(name: str) -> None:
    from okasa.provenance.doctext import pair_lines

    plan = plan_of(name)
    path = _path(plan, _symbols(plan))
    figure = _pairs(plan, path)
    listed = [line for line in pair_lines(plan) if line.startswith("  ≠")]
    assert figure.agree == 0 and len(listed) >= len(figure.rows)


def test_the_strip_of_reductions_names_the_unit_of_each_step() -> None:
    found = words(scene_of("warming.manifest.json", "reductions"))
    assert "Steps before the first reduction" in found
    assert "whole run" in found and "per leaf" in found
    assert "per cell" not in found


@pytest.mark.parametrize("layout", ["graph", "method-steps"])
def test_the_table_after_the_share_step_is_the_statistics_with_the_share(layout: str) -> None:
    text = flat(scene_of("default.manifest.json", layout))
    assert "the statistics with the share column" in text


def test_sankey_has_one_sink_band_and_one_line_of_reasons() -> None:
    found = [t.plain for t, _ in scene_of("default.manifest.json", "sankey").texts()]
    assert sum(1 for t in found if t.startswith("3.10 · ")) == 1
    assert "no data 2" in found and "no weight 1" in found  # clear of the omega band


@pytest.mark.parametrize("layout", ["minard", "sankey", "mission"])
def test_no_raw_id_where_a_title_belongs(layout: str) -> None:
    text = flat(scene_of("default.manifest.json", layout))
    for raw in ("read_leaf", "in.tree", "out.statistics", "in.sibling", "apply_weights"):
        assert raw not in text, raw
    assert "refuse_" not in text


def test_a_refused_document_says_its_coverage_was_not_read() -> None:
    from okasa.provenance.text import render_text

    text = render_text(plan_of("no_version.manifest.json"))
    assert "COVERAGE  not read." in text and "holds no target coverage" not in text


# ------------------------------------------------------------------ pass 2


@pytest.mark.parametrize("name", _loadable())
def test_mission_bands_follow_the_n_of_the_document(name: str) -> None:
    plan = plan_of(name)
    steps = [s for s in plan.steps if s.n is not None and s.op != "check"]
    if not steps:
        pytest.skip("a refused document holds no steps")
    bands = scene_of(name, "mission").meta["bands"]
    drawn = sorted((s for s in steps if s.id in bands), key=lambda s: s.n or 0)
    assert drawn
    for a, b in itertools.pairwise(drawn):
        assert bands[a.id] <= bands[b.id], (a.number, b.number)


@pytest.mark.parametrize("name", ["default.manifest.json", "warming.manifest.json"])
def test_the_datasheet_pins_are_files_and_names_are_not_ids(name: str) -> None:
    scene = scene_of(name, "datasheet")
    shown = {t.plain for t, _ in scene.texts()}
    assert "out.statistics" not in shown and "target_coverage.rows" not in shown
    assert "statistics.parquet" in shown
    assert "Side output: 7.3 summarise target coverage." in flat(scene) or (
        "Side output: 3.8 summarise target coverage." in flat(scene)
    )


@pytest.mark.parametrize("name", ["default.manifest.json", "warming.manifest.json"])
def test_metro_has_titles_and_one_sink_per_file(name: str) -> None:
    text = flat(scene_of(name, "metro"))
    for raw in (
        "pool_leaves",
        "weight_share",
        "apply_weights",
        "write_statistics",
        "out.statistics",
    ):
        assert raw not in text, raw
    assert text.count("Statistics · statistics.parquet") == 1


def test_stage_reduce_path_starts_at_the_first_step_with_keys() -> None:
    plan = plan_of("stage_reduce.manifest.json")
    path = _path(plan, _symbols(plan))
    assert path.nodes and all(node.dims for node in path.nodes)
    assert list(path.nodes[0].dims) == ["target_ordinal", "year"]


@pytest.mark.parametrize("name", ["default.manifest.json", "warming.manifest.json"])
def test_no_layout_draws_an_f_for_a_document_step(name: str) -> None:
    from okasa.layouts import available_layouts

    plan = plan_of(name)
    for layout, cls in available_layouts().items():
        if "flow" not in cls.supports or layout in ("timeline", "hpc-plan", "hpc-swimlanes"):
            continue
        if "runs" in getattr(cls, "needs", ()):  # a figure of run records needs a run set
            continue
        scene = scene_of(name, layout)
        assert "ƒ" not in flat(scene), layout
        assert plan.steps
