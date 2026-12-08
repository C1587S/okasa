"""The patent theme: ``mission`` with ``placement: spine``."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest

import okasa as dt
from okasa.layouts import support
from okasa.provenance import PlanDocument, plan_for
from okasa.render import resolve_document
from okasa.scene import Group, Scene, dimflow, patent, patentflow
from okasa.scene.notation import Line, text_piece
from okasa.scene.primitives import Polygon, Text
from okasa.spec.io import from_dict
from okasa.themes import load_theme
from tests.unit.v02_copies import example_spec

ROOT = Path(__file__).resolve().parents[3]
PLANS = {
    "cil": ROOT
    / "tests"
    / "fixtures"
    / "adapters"
    / "cil_regionalization"
    / "plan.inspect.synthetic.json",
    "dscim": ROOT / "tests" / "fixtures" / "adapters" / "dscim" / "plan.inspect.synthetic.json",
}
RUNS = {
    "cil": ROOT
    / "tests"
    / "fixtures"
    / "adapters"
    / "cil_regionalization"
    / "plan.run.synthetic.json",
}
#: Reference numerals of the patent figure.
NUMERALS = {
    # Level 3 holds six items: the mean, the quantiles, the stack, the share, the attach and the
    # output. Six or more take the hundreds.
    "cil": [
        *("100", "102", "104", "106", "200", "202", "204"),
        *("300", "302", "304", "306", "308", "310"),
    ],
    "dscim": [
        *("10", "12", "14", "16", "18", "20", "30", "32", "34", "40"),
        *("50", "52", "54", "56", "58", "60", "62", "64", "66", "68"),
    ],
}


def make(name: str, plans: dict[str, Path] = PLANS) -> tuple[dt.Flow, PlanDocument]:
    document = PlanDocument.from_json(plans[name].read_text(encoding="utf-8"))
    assert document.spec is not None
    spec = from_dict(document.spec, origin=plans[name].name)
    return dt.Flow.from_spec(spec).bind_plan(document), document  # type: ignore[arg-type]


def svg(name: str, detail: str = "full", **options: Any) -> str:
    flow = make(name)[0]
    return flow.to_svg(
        layout="mission", theme="patent", detail=detail, placement="spine", **options
    )


def scene(name: str, detail: str = "full", **options: Any) -> Any:
    flow = make(name)[0]
    return flow.scene(layout="mission", theme="patent", detail=detail, placement="spine", **options)


def sheet(name: str, detail: str = "full") -> patentflow._Sheet:
    flow, document = make(name)
    model = resolve_document(flow.spec, plan=document)
    s = patentflow._Sheet(model, plan_for(model), load_theme("patent"), detail, None)  # type: ignore[arg-type]
    s.build()
    return s


def walk(sc: Any) -> list[Any]:
    return [item for item, _, _ in sc.walk()]


# ------------------------------------------------------------------ theme and registration


def test_support_is_native_for_mission() -> None:
    assert support("mission", "patent").level == "native"
    assert "mission" in {s.layout for s in [support("mission", "patent")]}


def test_theme_prefers_the_spine() -> None:
    theme = load_theme("patent")
    assert theme.prefers.layout == "mission"
    assert theme.prefers.options == {"placement": "spine"}


def test_theme_alone_picks_spine() -> None:
    flow, _ = make("cil")
    assert "FIG. 1" in flow.to_svg(theme="patent")


def test_bad_placement_is_refused() -> None:
    with pytest.raises(ValueError, match="placement"):
        make("cil")[0].to_svg(layout="mission", theme="patent", placement="rows")


# ------------------------------------------------------------------ the marks


@pytest.mark.parametrize("name", ["cil", "dscim"])
def test_only_black_and_white(name: str) -> None:
    text = svg(name)
    colours = set(re.findall(r"#[0-9A-Fa-f]{3,8}\b", text))
    assert {c.upper() for c in colours} <= {"#000000", "#FFFFFF"}
    assert not re.search(r"rgba?\(|hsl\(", text)


@pytest.mark.parametrize("name", ["cil", "dscim"])
def test_one_font_stack_no_small_text_no_opacity_no_other_dash(name: str) -> None:
    text = svg(name)
    stacks = set(re.findall(r'font-family="([^"]+)"', text))
    assert stacks
    assert all(
        s.startswith("'STIX Two Text'") or s.startswith("&apos;STIX Two Text") for s in stacks
    )
    assert min(float(v) for v in re.findall(r'font-size="([\d.]+)"', text)) >= 11
    assert set(re.findall(r'stroke-dasharray="([^"]+)"', text)) <= {"2 2"}
    assert "opacity" not in text


@pytest.mark.parametrize("name", ["cil", "dscim"])
def test_numerals_as_the_spec_states(name: str) -> None:
    sc = scene(name)
    drawn = [g.title for g in walk(sc) if isinstance(g, Group) and g.role == "numeral"]
    assert drawn == sorted(drawn, key=lambda n: (int(n), n)) or sorted(drawn, key=int) == sorted(
        NUMERALS[name], key=int
    )
    assert sorted(drawn, key=int) == NUMERALS[name]
    listed = [
        t.text
        for g in walk(sc)
        if isinstance(g, Group) and g.role == "list"
        for t in g.children
        if isinstance(t, Text) and t.anchor == "end"
    ]
    assert sorted(listed, key=int) == NUMERALS[name]
    assert len(set(drawn)) == len(drawn) and len(set(listed)) == len(listed)


def test_numbering_rules() -> None:
    assert patent.numeral_for(3, 1) == 30
    assert patent.numeral_for(3, 3) == 34
    assert patent.numeral_for(3, 3, hundreds=True) == 304
    assert patent.uses_hundreds([5, 5]) is False
    assert patent.uses_hundreds([5, 6]) is True


def test_cylinders_for_files_and_boxes_for_the_rest() -> None:
    s = sheet("cil")
    kinds = {i.key: i.kind for i in s.items}
    assert [k for k, v in kinds.items() if v == "cyl"] == ["tree", "hist", "wts", "smme"]
    assert [i.kind for i in s.items if i.kind == "written"] == ["written"]
    assert sum(1 for v in kinds.values() if v == "box") == 8
    s2 = sheet("dscim")
    assert sum(1 for i in s2.items if i.kind == "cyl") == 5
    assert sum(1 for i in s2.items if i.kind == "box") == 15


def test_no_frames_strips_gates_or_title_block() -> None:
    roles = {g.role for g in walk(scene("dscim")) if isinstance(g, Group)}
    assert not roles & {"level-strips", "frames", "gates", "sheet"}


@pytest.mark.parametrize("name", ["cil", "dscim"])
def test_methods_dimensions_of_every_entry(name: str) -> None:
    for detail in ("minimal", "full"):
        s = sheet(name, detail)
        for item in s.items:
            if item.kind == "ext" or not item.steps:
                continue
            step = item.steps[0]
            text = Line(tuple(s._entry(item))).text
            if detail == "minimal":
                names = (
                    list(dimflow.step_dims(step))
                    if item.kind != "written"
                    else [d.name for d in (item.output.dims if item.output else [])]
                )
                assert ", ".join(names) in text, (step.id, text)
            elif item.kind in ("cyl", "written") and item.output is not None:
                table = item.output.rows is not None
                assert dimflow.shape_text(item.output, s.plan.mode, table=table) in text


def test_concept_and_inspect_draw_the_same_numerals() -> None:
    flow, document = make("cil")
    concept = document.model_copy(update={"mode": "concept"})
    spec = from_dict(concept.spec, origin="c")  # type: ignore[arg-type]
    other = dt.Flow.from_spec(spec).bind_plan(concept)  # type: ignore[arg-type]
    a = flow.scene(layout="mission", theme="patent", placement="spine")
    b = other.scene(layout="mission", theme="patent", placement="spine")

    def numerals(sc: Any) -> list[str]:
        return [g.title for g in walk(sc) if isinstance(g, Group) and g.role == "numeral"]

    assert numerals(a) == numerals(b)


def test_spec_only_plans_draw() -> None:
    for name in ("aggregation", "damages"):
        spec = dt.load(example_spec(name))
        assert "FIG. 1" in spec.to_svg(layout="mission", theme="patent")


def test_wide_figure_runs_top_to_bottom_and_collapse_folds() -> None:
    wide = scene("dscim")
    flat = scene("cil")
    # The cil plan fits left to right with the narrowest boxes. DSCIM has to turn.
    assert flat.bbox().w > flat.bbox().h
    assert wide.bbox().h > wide.bbox().w * 0.4
    folded = make("dscim")[0]
    from okasa.semantics.fold import fold_groups

    spec = fold_groups(folded.spec, ("5.0",), plan=make("dscim")[1])
    text = (
        dt.Flow.from_spec(spec)
        .bind_plan(make("dscim")[1])
        .to_svg(  # type: ignore[arg-type]
            layout="mission", theme="patent", placement="spine"
        )
    )
    assert "5 STEPS" in text


def test_run_records_in_ink() -> None:
    flow, _ = make("cil", RUNS)
    text = flow.to_svg(layout="mission", theme="patent", placement="spine")
    colours = {c.upper() for c in re.findall(r"#[0-9A-Fa-f]{3,8}\b", text)}
    assert colours <= {"#000000", "#FFFFFF"}


def test_arrows_have_filled_heads() -> None:
    heads = [p for p in walk(scene("cil")) if isinstance(p, Polygon) and p.closed]
    assert heads


# ------------------------------------------------------------------ round 6 fixes

EXAMPLES = ROOT / "examples"
ALL_PLANS = {
    "cil inspect": ROOT
    / "tests"
    / "fixtures"
    / "adapters"
    / "cil_regionalization"
    / "plan.inspect.synthetic.json",
    "cil run": ROOT
    / "tests"
    / "fixtures"
    / "adapters"
    / "cil_regionalization"
    / "plan.run.synthetic.json",
    "cil spec": example_spec("aggregation"),
    "dscim inspect": ROOT
    / "tests"
    / "fixtures"
    / "adapters"
    / "dscim"
    / "plan.inspect.synthetic.json",
    "dscim run": ROOT / "tests" / "fixtures" / "adapters" / "dscim" / "plan.run.synthetic.json",
    "dscim spec": example_spec("damages"),
}


def _flow_of(path: Path) -> tuple[dt.Flow, PlanDocument | None]:
    if path.suffix == ".yaml":
        return dt.load(path), None
    document = PlanDocument.from_json(path.read_text(encoding="utf-8"))
    assert document.spec is not None
    spec = from_dict(document.spec, origin=path.name)
    return dt.Flow.from_spec(spec).bind_plan(document), document  # type: ignore[arg-type]


def sheet_of(path: Path, detail: str = "full", width: float | None = None) -> patentflow._Sheet:
    flow, document = _flow_of(path)
    model = resolve_document(flow.spec, plan=document)
    s = patentflow._Sheet(model, plan_for(model), load_theme("patent"), detail, width)  # type: ignore[arg-type]
    s.build()
    return s


def concept_of(name: str, folder: Path) -> Path:
    """The adapter concept plan of an example, made as `okasa plan <config> --adapter` does."""
    from okasa.provenance import plan
    from tests.unit.adapter_paths import CIL, DSCIM, RUN_TIME

    config, adapter = {"cil": (CIL, "cil_regionalization"), "dscim": (DSCIM, "dscim")}[name]
    path = folder / f"{name}.concept.json"
    path.write_text(plan(config, adapter=adapter, run_time=RUN_TIME).to_json(), encoding="utf-8")
    return path


def svg_of(path: Path, width: float | None = None) -> str:
    flow, _ = _flow_of(path)
    return flow.to_svg(layout="mission", theme="patent", placement="spine", width=width)


def test_grid_placement_of_loads() -> None:
    s = sheet("cil")
    at = {i.key: i.cell for i in s.items}
    assert at["tree"] == (0, 0)  # V stays in row 0, column 0
    assert at["hist"] == (at["subtract"][0], at["subtract"][1] + 1)  # V hist under 2.1
    assert at["wts"] == (at["apply"][0], at["apply"][1] + 1)  # W under 2.2
    assert at["smme"] == (at["mean"][0] - 1, at["mean"][1] + 1)  # omega beside the quantiles
    assert at["subtract"] == (1, 0)


def test_the_spine_source_is_not_moved_in_dscim() -> None:
    s = sheet_of(ALL_PLANS["dscim inspect"])
    first = s.by_key[s.owner[s.pl.spine[0].id]]
    second = s.by_key[s.owner[s.pl.spine[1].id]]
    assert first.col == 0 and second.col == 1 and first.row == second.row


def test_numerals_of_inspect_and_run_plans() -> None:
    for name in ("cil inspect", "cil run", "dscim inspect", "dscim run"):
        s = sheet_of(ALL_PLANS[name])
        assert sorted((it.numeral for it in s.items), key=int) == NUMERALS[name.split()[0]], name


@pytest.mark.parametrize("name", ["cil", "dscim"])
def test_concept_draws_what_inspect_draws(name: str, tmp_path: Path) -> None:
    path = concept_of(name, tmp_path)
    a = sheet_of(ALL_PLANS[f"{name} inspect"])
    b = sheet_of(path)
    assert sorted((i.numeral for i in b.items), key=int) == NUMERALS[name]
    assert [(i.key, i.kind, i.numeral, i.cell) for i in a.items] == [
        (i.key, i.kind, i.numeral, i.cell) for i in b.items
    ]
    assert [(e.src, e.dst) for e in a.edges] == [(e.src, e.dst) for e in b.edges]


@pytest.mark.parametrize("name", sorted(ALL_PLANS))
@pytest.mark.parametrize("detail", ["full", "minimal"])
def test_no_numeral_or_leader_meets_an_edge_or_a_mark(name: str, detail: str) -> None:
    s = sheet_of(ALL_PLANS[name], detail)
    assert len(s.touching) == len(s.items)
    assert [t for t in s.touching if t[1]] == []


@pytest.mark.parametrize("name", ["cil inspect", "dscim inspect", "cil spec"])
def test_no_leader_meets_an_edge_at_a_narrow_width(name: str) -> None:
    s = sheet_of(ALL_PLANS[name], "full", 700)
    assert [t for t in s.touching if t[1]] == []


def test_a_folded_group_sits_in_its_spine_column() -> None:
    from okasa.semantics.fold import fold_groups

    flow, document = make("dscim")
    spec = fold_groups(flow.spec, ("5.0",), plan=document)
    folded = dt.Flow.from_spec(spec).bind_plan(document)  # type: ignore[arg-type]
    model = resolve_document(folded.spec, plan=document)
    s = patentflow._Sheet(model, plan_for(model), load_theme("patent"), "full", None)  # type: ignore[arg-type]
    s.build()
    fold = next(i for i in s.items if i.kind == "fold")
    members = {st.id for st in fold.steps}
    spine = next(st for st in s.pl.spine if st.id in members)
    assert fold.cell == s.pl.at(spine) or fold.col == s.by_key[s.owner[spine.id]].col
    for e in s.edges:
        if e.dst == fold.key and e.src in s.by_key:
            assert s.by_key[e.src].col <= fold.col  # no arrow runs backwards into it


def test_width_is_kept_under_the_limit() -> None:
    for name, limit in (("dscim inspect", 700.0), ("cil spec", 700.0), ("dscim spec", 1600.0)):
        s = sheet_of(ALL_PLANS[name], "full", limit)
        extent = s.b_end if s.transposed else s.a_end
        assert extent + 2 * patentflow.MARGIN <= limit, name
    default = scene("dscim").bbox().w
    flow, _ = _flow_of(ALL_PLANS["dscim inspect"])
    narrow = flow.scene(layout="mission", theme="patent", placement="spine", width=700.0)
    assert narrow.bbox().w <= 700.0 < default
    for item in sheet_of(ALL_PLANS["dscim inspect"], "full", 700.0).items:
        assert item.lines


def _shared_runs(s: patentflow._Sheet) -> list[tuple[str, str, float]]:
    found = []
    for i, a in enumerate(s.edges):
        for b in s.edges[i + 1 :]:
            if a.src == b.src or (a.dst == b.dst and a.dst in s.gates):
                continue
            for x, _ in patentflow._runs(a):
                for y, _ in patentflow._runs(b):
                    n = patentflow._overlap(x, y)
                    if n > patentflow.GATE_APPROACH:
                        found.append((f"{a.src}>{a.dst}", f"{b.src}>{b.dst}", n))
    return found


@pytest.mark.parametrize("width", [None, 700])
@pytest.mark.parametrize("name", sorted(ALL_PLANS))
def test_no_run_is_shared_by_wires_of_two_sources(name: str, width: float | None) -> None:
    """A wire never joins the trunk of another source, as 304 and 306 of the cil sheet."""
    assert _shared_runs(sheet_of(ALL_PLANS[name], "full", width)) == []


@pytest.mark.parametrize("width", [None, 700])
@pytest.mark.parametrize("name", sorted(ALL_PLANS))
def test_two_arrowheads_into_one_box_are_not_closer_than_9_px(
    name: str, width: float | None
) -> None:
    s = sheet_of(ALL_PLANS[name], "full", width)
    for i, a in enumerate(s.edges):
        for b in s.edges[i + 1 :]:
            if a.dst == b.dst and a.dst not in s.gates and a.src != b.src:
                assert not patentflow._heads_close(a, b), (a.src, b.src, a.dst)


def _entries(name: str, detail: str) -> list[tuple[str, str]]:
    s = sheet_of(ALL_PLANS[name], detail)
    return [(i.numeral, Line(tuple(s._entry(i))).text) for i in s.items]


@pytest.mark.parametrize("name", sorted(ALL_PLANS))
@pytest.mark.parametrize("detail", ["full", "minimal"])
def test_no_entry_starts_in_lowercase_unless_it_is_a_name(name: str, detail: str) -> None:
    for numeral, text in _entries(name, detail):
        first = text.split(" ")[0]
        if first[:1].islower():
            assert len(first) == 1 or re.search(r"[_./\d]|[a-z][A-Z]", first), (numeral, text)


@pytest.mark.parametrize("name", sorted(ALL_PLANS))
def test_no_caret_and_one_font_in_the_figure(name: str) -> None:
    text = svg_of(ALL_PLANS[name])
    shown = "".join(re.findall(r"<text[^>]*>([^<]*)</text>", text))
    assert "^" not in shown
    stacks = set(re.findall(r'font-family="([^"]+)"', text))
    assert stacks
    assert all("STIX Two Text" in s for s in stacks), stacks


def test_shape_text_wraps_only_after_a_times_sign() -> None:
    pieces = patentflow._shape_pieces("hierid 24,378 × year 80 × batch 2.", 12.0)
    assert [p.text for p in pieces] == ["hierid 24,378 ×", "year 80 ×", "batch 2."]


def test_two_list_columns_from_a_total_width_of_1000() -> None:
    assert patent.list_columns(9, 1000.0) == 2
    assert patent.list_columns(9, 999.0) == 1
    assert patent.list_columns(8, 1600.0) == 1
    assert patent.list_columns(13, scene("cil").bbox().w) == 2


def test_the_mode_badge_is_square_and_at_most_600() -> None:
    text = svg("cil")
    weights = {int(w) for w in re.findall(r'font-weight="(\d+)"', text)}
    assert weights and max(weights) <= 600
    badge = re.findall(r'<rect[^>]*fill="#000000"[^>]*>', text)
    assert badge and all("rx=" not in b or 'rx="0' in b for b in badge)


def test_a_run_badge_is_not_broken() -> None:
    assert "span 0:42:18 · 7.9 GiB" in svg_of(RUNS["cil"])


def test_the_subtitle_is_not_wrapped_at_a_third_of_the_width() -> None:
    sc = scene("dscim")
    subtitle = [
        t
        for g in walk(sc)
        if isinstance(g, Group) and g.role == "title"
        for t in g.children
        if isinstance(t, Text) and t.size == 12.5
    ]
    assert subtitle
    widest = max(patentflow.text_width(t.text, 12.5, "sans") for t in subtitle)
    assert widest > 0.4 * (sc.bbox().w - 64)


def test_no_index_key_in_minimal() -> None:
    assert "Index letters" not in svg("cil", "minimal")
    assert "Index letters" in svg("cil", "full")


def test_camel_case_names_keep_their_case() -> None:
    assert patentflow._caps("RiskAversionRecipe") == "RiskAversionRecipe"
    assert patentflow._caps("EconVars: GDP and pop") == "EconVars: GDP AND POP"
    assert patentflow._caps("subtract siblings · rest") == "SUBTRACT SIBLINGS"


def test_sentences() -> None:
    assert (
        patentflow._sentence("not with data.denominator_col.") == "Not with data.denominator_col."
    )
    assert (
        patentflow._sentence("on_unmatched is set", caveat=True) == "Caveat: on_unmatched is set."
    )
    assert patentflow._sentence("on_unmatched is set") == "on_unmatched is set."
    assert patentflow._sentence("z is the output") == "z is the output."


# ------------------------------------------------------------------ sheet size


def _size_of(path: Path, width: float | None = None) -> tuple[float, float]:
    flow, _ = _flow_of(path)
    box = flow.scene(layout="mission", theme="patent", placement="spine", width=width).bbox()
    return box.w, box.h


def test_cil_fits_left_to_right_with_the_narrowest_boxes(tmp_path: Path) -> None:
    for path in (ALL_PLANS["cil inspect"], concept_of("cil", tmp_path)):
        s = sheet_of(path)
        assert not s.transposed
        assert s.box_w == patentflow.BOX_MIN
        w, h = _size_of(path)
        assert w <= 1600.0
        assert h <= 1000.0
        flow, _ = _flow_of(path)
        sheet = flow.scene(layout="mission", theme="patent", placement="spine")
        assert sheet.height <= 1000.0  # the sheet itself, with its margin and the INCOMPLETE block


def test_cil_at_700_is_top_to_bottom_and_short_enough() -> None:
    w, h = _size_of(ALL_PLANS["cil inspect"], 700.0)
    assert w <= 700.0
    assert h <= 2400.0
    assert sheet_of(ALL_PLANS["cil inspect"], width=700.0).transposed


def test_dscim_fits_the_sheet(tmp_path: Path) -> None:
    for path in (ALL_PLANS["dscim inspect"], concept_of("dscim", tmp_path)):
        w, h = _size_of(path)
        assert w <= 1600.0
        assert h <= 1800.0


def test_dscim_list_stands_beside_the_drawing_and_at_700_below() -> None:
    def list_box(width: float | None) -> Any:
        flow, _ = _flow_of(ALL_PLANS["dscim inspect"])
        sc = flow.scene(layout="mission", theme="patent", placement="spine", width=width)
        group = next(g for g in walk(sc) if isinstance(g, Group) and g.role == "list")
        return group.bbox()

    assert list_box(None).x > 600.0
    assert list_box(700.0).x < 100.0


def test_a_list_beside_needs_480_px() -> None:
    s = sheet_of(ALL_PLANS["dscim inspect"])
    groups = s._number()
    s._list(groups)
    assert s._beside(groups, 1600.0, 1600.0, 1200.0, 900.0) == 0.0  # 320 px left
    assert s._beside(groups, 1600.0, 1600.0, 900.0, 1800.0) >= patentflow.BESIDE_MIN


def test_notes_of_steps_are_not_listed_and_the_footer_says_where_they_are() -> None:
    text = svg_of(ALL_PLANS["cil inspect"])
    s = sheet_of(ALL_PLANS["cil inspect"])
    flow_notes = set(s.model.spec.notes)
    seen = 0
    for item in s.items:
        for step in item.steps:
            for note in s._node_spec(step.id).notes:
                if note not in flow_notes:
                    seen += 1
                    assert note[:40] not in text
    assert seen
    assert patentflow.NOTES_SENTENCE in text
    assert patentflow.NOTES_SENTENCE not in svg_of(ALL_PLANS["cil inspect"]).replace(
        patentflow.NOTES_SENTENCE, "", 1
    )
    assert patentflow.NOTES_SENTENCE not in svg("cil", "minimal")


def test_caveats_stay_in_the_list() -> None:
    s = sheet_of(ALL_PLANS["dscim inspect"])
    caveats = [c for i in s.items for st in i.steps for c in s._node_spec(st.id).caveats]
    assert caveats
    entries = " ".join(Line(tuple(s._entry(i))).text for i in s.items)
    assert all(c[2:30] in entries for c in caveats)


@pytest.mark.parametrize("name", sorted(ALL_PLANS))
@pytest.mark.parametrize("width", [None, 700.0])
def test_every_numeral_has_one_entry_and_every_entry_one_numeral(
    name: str, width: float | None
) -> None:
    flow, _ = _flow_of(ALL_PLANS[name])
    sc = flow.scene(layout="mission", theme="patent", placement="spine", width=width)
    drawn = sorted(
        t.text
        for g in walk(sc)
        if isinstance(g, Group) and g.role == "numeral"
        for t in g.children
        if isinstance(t, Text)
    )
    listed = sorted(
        t.text
        for g in walk(sc)
        if isinstance(g, Group) and g.role == "list"
        for t in g.children
        if isinstance(t, Text) and t.anchor == "end"
    )
    assert drawn
    assert drawn == listed
    assert len(set(listed)) == len(listed)


@pytest.mark.parametrize("name", ["cil", "dscim"])
def test_the_subset_sign_is_a_math_piece_and_no_text_holds_it(name: str) -> None:
    sc = scene(name)
    assert not [t for t in walk(sc) if isinstance(t, Text) and "⊂" in t.text]
    pieces = patentflow._serif("⊂ year, ⊂ gas", 12.0)
    assert [p.is_math for p in pieces] == [True, False, True, False]
    assert pieces[1].text == "year,"


def _list_groups() -> list[patent.ListGroup]:
    def entry(n: str) -> patent.Entry:
        return patent.Entry(n, [text_piece("word", 12.0, family="math")])

    sizes = (3, 2, 4)
    out = []
    for k, n in enumerate(sizes, start=1):
        group = patent.ListGroup(k, f"G{k}")
        group.entries = [entry(str(100 * k + 2 * i)) for i in range(n)]
        out.append(group)
    return out


def test_a_column_breaks_between_groups() -> None:
    groups = _list_groups()
    rows = patent._rows(groups, 400.0)
    starts = patent._split(rows, 2)
    assert len(starts) == 2
    k, continued = starts[1]
    assert rows[k][0] == "head" and not continued


def test_a_tall_group_breaks_after_an_entry_and_repeats_its_heading() -> None:
    big = patent.ListGroup(1, "BIG")
    big.entries = [patent.Entry(str(100 + 2 * i), [text_piece("word", 12.0)]) for i in range(10)]
    small = patent.ListGroup(2, "SMALL")
    small.entries = [patent.Entry("200", [text_piece("word", 12.0)])]
    rows = patent._rows([big, small], 400.0)
    starts = patent._split(rows, 2)
    assert starts[1][1] is True
    assert rows[starts[1][0]][0] == "entry"
    canvas = Scene(theme=load_theme("patent"))
    patent.draw_list(canvas, load_theme("patent"), [big, small], 0, 0, 900.0, columns=2)
    heads = [t.text for t, _, _ in canvas.walk() if isinstance(t, Text) and "BIG" in t.text]
    assert heads == ["1  BIG", "1  BIG, continued"]
