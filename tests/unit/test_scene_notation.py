"""Notation in the v0.2 layouts: the shared helper, the wide-symbol rule and the fallback.

Flows here are synthetic.
"""

from __future__ import annotations

import warnings
from itertools import pairwise
from pathlib import Path

import pytest

import okasa as dt
from okasa.scene.notation import (
    FLOOR,
    FORMULA,
    SYMBOL,
    NotationFallbackWarning,
    condition_pieces,
    flow,
    formula_rows,
    lines_height,
    math_piece,
    notation_issues,
    note_lines,
    note_paragraph,
    report,
    setting,
    symbol_mark,
    text_piece,
    words_and_math,
)
from okasa.scene.parts import op_symbol, op_symbol_width, paragraph
from okasa.scene.primitives import Box, Group, Scene, Text
from okasa.themes import load_theme

STATS = r"S^{\omega}_{q;\,b,g}\circ\operatorname{mean}_{t\in w}"
THEME = load_theme("paper")
ROOT = Path(__file__).resolve().parents[2]


def _groups(canvas: Group | Scene) -> list[Group]:
    out: list[Group] = []
    for child in canvas.children:
        if isinstance(child, Group):
            out.append(child)
            out += _groups(child)
    return out


def _texts(canvas: Group | Scene) -> list[Text]:
    out: list[Text] = []
    for child in canvas.children:
        if isinstance(child, Text):
            out.append(child)
        elif isinstance(child, Group):
            out += _texts(child)
    return out


# ------------------------------------------------------------------ words and notation


def test_words_and_notation_mix_in_one_line() -> None:
    pieces = words_and_math(r"see $x_{r}$, then ($y$) and $5 apples", 11.0)
    kinds = [(p.text, p.is_math, p.glue) for p in pieces]
    assert kinds == [
        ("see", False, False),
        ("x_{r}", True, False),
        (",", False, True),  # written against the notation, so glued to it
        ("then", False, False),
        ("(", False, False),
        ("y", True, True),
        (")", False, True),
        ("and", False, False),
        ("$5", False, False),  # a $ without its partner stays a character
        ("apples", False, False),
    ]
    assert pieces[1].size == FORMULA and pieces[0].size == 11.0


def test_a_mixed_line_draws_words_as_text_and_notation_as_one_group() -> None:
    g = Group()
    end = note_paragraph(g, 10, 20, r"the weight $W_{r,a}$ of the pair", 400, size=11, fill="#123")
    math = [x for x in _groups(g) if x.role == "math"]
    assert len(math) == 1
    assert math[0].color == "#123" and math[0].aria_label == "W_{r,a}" and math[0].title
    assert [t.text for t in _texts(g)] == ["the weight", "of the pair"]
    assert end > 20


def test_a_note_without_notation_is_the_plain_paragraph() -> None:
    text = "value_col of filename minus value_col of subtract_filename, before any weighting."
    a, b = Group(), Group()
    ya = paragraph(a, 5, 7, text, 120, size=11, fill="#000", anchor="middle")
    yb = note_paragraph(b, 5, 7, text, 120, size=11, fill="#000", anchor="middle")
    assert ya == yb and a.children == b.children


def test_a_shell_variable_is_not_notation() -> None:
    text = "Apptainer binds $HOME and $SCRATCH by default."
    lines = note_lines(text, 400, size=11)
    assert len(lines) == 1 and not lines[0].has_math and lines[0].text == text


def test_notation_wider_than_the_line_breaks_at_a_relation_then_an_operator() -> None:
    source = r"y_{a,t,b,g,\ldots} = \sum_r W_{r,a}\, x_{r,t,b,g,\ldots} \,/\, \sum_r W_{r,a}"
    whole = math_piece(source)
    lines = flow([whole], whole.width * 0.6)
    assert len(lines) >= 2
    assert lines[1].pieces[0].text.startswith("=")
    assert all(line.width <= whole.width * 0.6 + 0.5 for line in lines)


def test_a_bracket_breaks_inside_as_a_last_resort_but_never_inside_braces() -> None:
    source = r"(y^{\mathrm{socioec}} - \delta,\ B^{\mathrm{pre}})"  # one atom at the top level
    whole = math_piece(source)
    room = whole.width * 0.6
    lines = flow([whole], room)
    assert len(lines) >= 2 and all(line.width <= room + 0.5 for line in lines)
    heads = [line.pieces[0].text for line in lines]
    for head, rest in pairwise(heads):  # after a comma, or before a sign
        assert head.endswith(",") or rest.startswith(("-", r"\,/")), (head, rest)
    for text in heads:
        assert text.count("{") == text.count("}"), text


def test_a_comma_after_notation_stays_inside_the_line() -> None:
    piece = math_piece(r"\mathrm{GC}_{d,s,m,t} = c_{s,m,t} \sum_r L_{s,m,r,t}")
    lines = flow([piece, text_piece(",", 11.0, glue=True)], piece.width - 5)
    assert all(line.width <= piece.width - 5 + 0.5 for line in lines)
    assert lines[-1].pieces[-1].text == ","


def test_tall_notation_takes_more_room_than_a_line_of_words() -> None:
    words = [text_piece("plain", 11.0)]
    deep = [math_piece(r"\sum_{r\in R_{t,b,g}} W_{r,a}")]
    assert lines_height(flow(words, 100), 14.85) == pytest.approx(14.85)
    assert lines_height(flow(deep, 200), 14.85) > 14.85


# ------------------------------------------------------------------ the relation rule


@pytest.mark.parametrize(
    ("text", "math"),
    [
        (r"q = \mathrm{mean}", True),
        (r"d \in K \cup M", True),
        (r"\mathcal{R}_b = \operatorname{mean}_b", True),
        ("per_source", False),
        ("q a quantile, inverted_cdf", False),
        ("rows of both files match one to one", False),
        ("x = the first file", False),  # a relation with words: words, not a failure
    ],
)
def test_a_condition_is_notation_as_a_whole_when_it_holds_a_relation(text: str, math: bool) -> None:
    pieces = condition_pieces(text, 11.0)
    assert any(p.is_math for p in pieces) is math
    if math:
        assert len(pieces) == 1 and pieces[0].text == text


def test_cases_print_one_row_per_case_with_their_condition() -> None:
    f = dt.Flow("Cases (synthetic)", id="cases")
    x = f.data("x", dims=["r"])
    f.op(
        "pick",
        [x],
        id="pick",
        symbol=r"\sum_r",
        formula={
            "lhs": "z",
            "cases": [{"value": r"\sum_r x_r", "when": "q = 1"}, {"value": "0", "when": "else"}],
        },
    )
    rows = formula_rows(f.model().node("pick").spec, 400)
    assert [line.text for line in rows] == [r"z = \sum_r x_r, q = 1", "z = 0, else"]
    assert [p.is_math for p in rows[0].pieces] == [True, False, True]
    assert [p.is_math for p in rows[1].pieces] == [True, False, False]


# ------------------------------------------------------------------ the fallback


def test_prose_and_bad_notation_fall_back_with_a_warning() -> None:
    words = setting("of mean over t in w", FORMULA)
    assert words.box is None and "holds words" in words.warning
    bad = setting(r"\frac{a}{b}", FORMULA)
    assert bad.box is None and "not valid" in bad.warning
    good = setting(r"\sum_r W_{r,a}", FORMULA)
    assert good.box is not None and not good.warning


def test_a_v02_symbol_that_parses_is_notation_and_one_that_does_not_keeps_its_text() -> None:
    for symbol in ("Σ", "μ", "f", "Q", "⋈", "⊕", "Σδ", "→"):
        assert symbol_mark(symbol).formula is not None, symbol
    for symbol in ("⊞", "β̂", "max"):  # a glyph outside the subset, a combining hat, a word
        mark = symbol_mark(symbol)
        assert mark.formula is None
        g = Group()
        op_symbol(g, 50, 50, symbol, THEME)
        (text,) = _texts(g)
        assert text.text == symbol and text.family in ("serif", "sans")  # as v0.2 drew it


def test_a_bad_note_keeps_its_dollar_signs() -> None:
    (line,) = note_lines(r"see $\frac{a}{b}$ here", 400, size=11)
    assert not line.has_math and line.text == r"see $\frac{a}{b}$ here"


def test_fallbacks_become_issues_on_the_scene_and_warnings() -> None:
    f = dt.Flow("Fallback (synthetic)", id="fallback")
    x = f.data("x", dims=["r"])
    f.op("bad", [x], id="bad", symbol="of mean over r", notes=[r"ok $x_r$, bad $\frac{1}{2}$"])
    f.op("good", [x], id="good", symbol=r"\sum_r", formula=r"y = \sum_r x_r")
    issues = notation_issues(f.model())
    assert len(issues) == 2
    assert issues[0].startswith("node 'bad', field 'symbol':") and "holds words" in issues[0]
    assert issues[1].startswith("node 'bad', field 'notes':") and "not valid" in issues[1]
    for layout in ("lanes", "graph", "compute", "method-steps"):
        with pytest.warns(NotationFallbackWarning):
            scene = f.scene(layout=layout)
        assert scene.meta["issues"] == issues


def test_notes_of_a_v02_spec_give_no_note_warning(tmp_path: Path) -> None:
    """A 0.2 spec may name $HOME and $SCRATCH in a note, which are not notation."""
    text = (ROOT / "examples" / "quickstart" / "spec.yaml").read_text()
    text = text.replace("[weighted by cell area]", "[binds $HOME and $SCRATCH by default]")
    path = tmp_path / "spec.yaml"
    path.write_text(text)
    doc = dt.load(path)
    assert doc.spec.schema_version == "0.2"
    assert "$HOME" in str(doc.spec.nodes[3].notes)
    assert not [m for m in notation_issues(doc.model()) if "'notes'" in m]


def test_report_adds_nothing_when_all_is_notation() -> None:
    f = dt.Flow("Clean (synthetic)", id="clean")
    x = f.data("x", dims=["r"])
    f.op("sum", [x], symbol=r"\sum_r", reduce="r")
    scene = Scene()
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        report(scene, f.model())
    assert "issues" not in scene.meta


# ------------------------------------------------------------------ the wide-symbol rule


def test_the_circle_keeps_a_symbol_up_to_its_width() -> None:
    for symbol in ("Σ", r"\cap", "f", r"\theta_k"):  # 16 px wide at most: 6 px clear
        mark = symbol_mark(symbol)
        assert not mark.pill and mark.half == 14.0 and mark.size == SYMBOL, symbol
        assert op_symbol_width(symbol) == 28.0


@pytest.mark.parametrize("symbol", [r"\sum_r", STATS])
def test_a_longer_symbol_is_a_pill_that_grows_and_never_shrinks(symbol: str) -> None:
    mark = symbol_mark(symbol)
    assert mark.pill and mark.size == SYMBOL  # nothing is set smaller
    assert mark.formula is not None
    assert mark.width == pytest.approx(mark.formula.width + 12.0)
    g = Group()
    op_symbol(g, 100, 40, symbol, THEME)
    frame = next(c for c in g.children if not isinstance(c, Group))
    assert frame.bbox().w == pytest.approx(mark.width)
    (math,) = [x for x in _groups(g) if x.role == "math"]
    box = math.bbox()
    pill = Box(100 - mark.half, 40 - 14, mark.width, 28)
    assert box is not None
    assert box.x >= pill.x and box.x2 <= pill.x2, "the symbol stays inside its pill"
    assert box.y >= pill.y and box.y2 <= pill.y2


def test_a_small_mark_scales_its_symbol_down_to_the_floor_only() -> None:
    assert symbol_mark(r"\sum_r", r=11.0).size == pytest.approx(SYMBOL * 11 / 14, abs=0.01)
    assert symbol_mark(r"\sum_r", r=9.0).size == FLOOR


def _wide_flow() -> dt.Flow:
    f = dt.Flow("Wide symbol (synthetic)", id="wide")
    x = f.data("x", dims=["t", "w", "b", "g"], label="leaves")
    f.op(
        "pool",
        [x],
        id="pool",
        symbol=STATS,
        reduce=["b", "g"],
        notes=[r"$\bar{y}_{a,w} = \operatorname{mean}_{t\in w} y_{a,t}$, NaN skipped."],
    )
    f.op("sum", [x], id="sum", symbol=r"\sum_r", reduce="b")
    return f


@pytest.mark.parametrize(
    "layout",
    ["lanes", "graph", "editorial", "blocks", "compute", "method-steps", "method-anatomy",
     "method-panels"],
)  # fmt: skip
@pytest.mark.parametrize("width", [None, 700])
def test_a_wide_symbol_stays_inside_its_node_and_clear_of_text(
    layout: str, width: int | None
) -> None:
    options = {"width": width} if width else {}
    scene = _wide_flow().scene(layout=layout, detail="full", **options)
    texts = [(t.plain, b) for t, b in scene.texts() if t.plain.strip()]
    found = 0
    for item, dx, dy in scene.walk():
        if not (isinstance(item, Group) and item.role == "math"):
            continue
        box = item.bbox()
        assert box is not None
        box = box.moved(dx, dy)
        assert box.x >= 0 and box.x2 <= scene.width and box.y >= 0 and box.y2 <= scene.height
        hits = [text for text, other in texts if box.overlaps(other, 1.0)]
        assert not hits, (item.title, hits)
        found += item.title == STATS
    assert found >= 1, "the symbol is drawn as notation"


def test_an_operator_word_symbol_does_not_warn_and_names_the_removed_dimension() -> None:
    dims = {"day": {"size": 4}, "month": {"size": 2}}
    f = dt.Flow("Operator word (synthetic)", id="opword", dimensions=dims)
    x = f.data("x", dims=["day"], symbol="T")
    mean = f.op("mean", [x], id="mean", contract={"day": "month"}, symbol="mean[d ∈ m]")
    f.data("y", inputs=[mean], symbol="M")
    assert notation_issues(f.model()) == []
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        f.scene(layout="lanes")
