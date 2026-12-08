"""The grammar of the math style. Synthetic flows."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

import okasa as dt
from okasa.math import grammar as G
from okasa.math import parse
from okasa.semantics import SemanticModel
from okasa.semantics.resolve import resolve
from okasa.spec.io import from_dict
from okasa.spec.models import ConfigRef
from tests.unit.v02_copies import example_spec

ROOT = Path(__file__).resolve().parents[3]
FIXTURE = ROOT / "tests" / "fixtures" / "notation" / "cil_regionalization.yaml"
PLAN = ROOT / "tests" / "fixtures" / "notation" / "cil_regionalization.plan.yaml"


def cil() -> SemanticModel:
    model = dt.load(FIXTURE).model()
    assert isinstance(model, SemanticModel)
    return model


def flow(dims: dict[str, Any], nodes: list[dict[str, Any]], **extra: Any) -> SemanticModel:
    """A synthetic flow from a few nodes."""
    raw = {"id": "synthetic", "title": "Synthetic flow", "dimensions": dims, "nodes": nodes}
    raw.update(extra)
    return resolve(from_dict(raw))


def chain(names: list[str], dims: dict[str, Any] | None = None, **op: Any) -> SemanticModel:
    """One data node with ``names``, one operation, one output."""
    nodes = [
        {"id": "x", "symbol": "x", "dims": names},
        {"id": "f", "kind": "op", "inputs": ["x"], **op},
        {"id": "y", "symbol": "y", "inputs": ["f"]},
    ]
    return flow(dims or {}, nodes)


# ---------------------------------------------------------------- section 4: index letters


def test_step_1_the_spec_symbol() -> None:
    letters, warnings = G.assign_letters(cil())
    assert letters["hierid"].tex == "r" and letters["hierid"].step == 1
    assert letters["GID_1"].tex == "a" and letters["statistic"].tex == "q"
    assert not warnings


def test_step_2_strong_conventions() -> None:
    model = chain(["lat", "lon", "year"], transform={"reduce": ["lat", "lon"]})
    letters, warnings = G.assign_letters(model)
    assert (letters["lat"].tex, letters["lat"].step) == (r"\varphi", 2)
    assert (letters["lon"].tex, letters["lon"].step) == (r"\lambda", 2)
    assert r"dimension 'lat' has no symbol: index \varphi by rule 2" in warnings


def test_step_3_first_free_letter_of_the_name() -> None:
    # the page: ssp gives s, fair_aggregation gives a (f is reserved)
    model = chain(["ssp", "fair_aggregation"], transform={"reduce": ["ssp", "fair_aggregation"]})
    letters, warnings = G.assign_letters(model)
    assert letters["ssp"].tex == "s" and letters["ssp"].step == 3
    assert letters["fair_aggregation"].tex == "a"
    assert "dimension 'ssp' has no symbol: index s by rule 3" in warnings


def test_reserved_letters_are_skipped_by_steps_3_and_4() -> None:
    model = chain(["elf", "io"], transform={"reduce": ["elf", "io"]})
    letters, _ = G.assign_letters(model)
    assert letters["elf"].tex == "j" and letters["elf"].step == 4  # e, l, f reserved
    assert letters["io"].tex == "k"


def test_a_spec_symbol_may_take_a_reserved_letter() -> None:
    dims = {"emission_scenario": {"symbol": "e"}}
    model = chain(["emission_scenario"], dims, transform={"reduce": ["emission_scenario"]})
    assert G.assign_letters(model)[0]["emission_scenario"].tex == "e"


def test_step_4_fallback_list() -> None:
    dims = {"alpha_beta": {}, "a": {"symbol": "a"}, "b": {"symbol": "b"}, "t": {"symbol": "t"}}
    dims["h"] = {"symbol": "h"}
    dims["p"] = {"symbol": "p"}
    names = ["a", "b", "t", "h", "p", "alpha_beta"]
    model = chain(names, dims, transform={"reduce": names})
    letter = G.assign_letters(model)[0]["alpha_beta"]
    assert (letter.tex, letter.step) == ("j", 4)


def test_step_5_the_name_upright() -> None:
    dims: dict[str, Any] = {n: {"symbol": n} for n in "jkmnuvs"}
    dims["zz"] = {}
    names = [*"jkmnuvs", "zz"]
    nodes = [
        {"id": "x", "symbol": "z", "dims": names},
        {"id": "f", "kind": "op", "inputs": ["x"], "transform": {"reduce": names}},
        {"id": "y", "symbol": "y", "inputs": ["f"]},
    ]
    letter = G.assign_letters(flow(dims, nodes))[0]["zz"]
    assert (letter.tex, letter.step, letter.tag) == (r"\mathrm{zz}", 5, "")


def test_a_variable_symbol_is_not_free() -> None:
    nodes = [
        {"id": "x", "symbol": "x", "dims": ["xylo"]},
        {"id": "f", "kind": "op", "inputs": ["x"], "transform": {"reduce": ["xylo"]}},
        {"id": "y", "symbol": "y", "inputs": ["f"]},
    ]
    letter = G.assign_letters(flow({}, nodes))[0]["xylo"]
    assert (letter.tex, letter.step) == ("j", 4)  # x, y are variables, l and o reserved


def _year_flow(symbol: str) -> SemanticModel:
    """Index ``t`` of ``year``, and a document symbol ``symbol``."""
    nodes = [
        {"id": "x", "symbol": "x", "dims": ["year", "region"]},
        {"id": "f", "kind": "op", "inputs": ["x"], "transform": {"reduce": ["year"]}},
        {"id": "y", "symbol": "y", "inputs": ["f"]},
    ]
    dims = {"year": {"symbol": "t"}, "region": {"symbol": "r"}}
    return flow(dims, nodes, symbols=[{"symbol": symbol, "label": "a symbol (synthetic)"}])


@pytest.mark.parametrize("symbol", ["t_0", r"t_{\mathrm{end}}", "t'", r"\bar{t}", "t^{2}"])
def test_a_decorated_copy_of_an_index_letter_is_no_clash(symbol: str) -> None:
    letters, warnings = G.assign_letters(_year_flow(symbol))
    assert letters["year"].tex == "t"
    assert not [w for w in warnings if "equals a variable symbol" in w]


def test_a_bare_variable_equal_to_an_index_letter_clashes() -> None:
    _, warnings = G.assign_letters(_year_flow("t"))
    assert "index t of dimension 'year' equals a variable symbol" in warnings


def test_a_decorated_variable_still_keeps_a_derived_letter_off() -> None:
    nodes = [
        {"id": "x", "symbol": "x_0", "dims": ["xylo"]},
        {"id": "f", "kind": "op", "inputs": ["x"], "transform": {"reduce": ["xylo"]}},
        {"id": "y", "symbol": "y", "inputs": ["f"]},
    ]
    letter = G.assign_letters(flow({}, nodes))[0]["xylo"]
    assert letter.tex == "j"  # x_0 still names a variable x, so x is not derived


def test_rule_letters_are_notes_not_warnings() -> None:
    model = chain(["lat", "year"], transform={"reduce": ["lat"]})
    grammar = G.analyse(model)
    assert r"dimension 'lat' has no symbol: index \varphi by rule 2" in grammar.notes
    assert not [w for w in grammar.warnings if "has no symbol" in w]


def test_declared_letters_win_over_derived_ones() -> None:
    dims = {"region": {"symbol": "r"}}
    model = chain(["rcp", "region"], dims, transform={"reduce": ["rcp", "region"]})
    letters, _ = G.assign_letters(model)
    assert letters["region"].tex == "r" and letters["rcp"].tex == "c"


def test_clash_same_role_gets_a_prime_other_role_is_reassigned() -> None:
    dims = {
        "src": {"symbol": "r", "role": "spatial"},
        "dst": {"symbol": "r", "role": "spatial"},
        "run": {"symbol": "r", "role": "ensemble"},
    }
    names = ["src", "dst", "run"]
    letters, warnings = G.assign_letters(chain(names, dims, transform={"reduce": names}))
    assert letters["src"].tex == "r" and letters["dst"].tex == "r'"
    assert letters["run"].tex == "u"  # r taken, then u
    assert "dimensions 'src' and 'dst' declare index r. 'dst' takes r'" in warnings
    assert "dimensions 'src' and 'run' declare index r. 'run' takes u" in warnings


def test_assignment_walks_the_main_path_first() -> None:
    names = [n.id for n in G.figure_order(cil())]
    assert names[:7] == ["tree", "subtract", "x", "apply", "leaves", "stats", "out"]


def test_carried_set_and_the_ellipsis() -> None:
    model = cil()
    grammar = G.analyse(model)
    assert grammar.carried == ("rcp", "iam", "ssp")
    assert G.index_string(model.node("x").dims, grammar.letters, grammar.carried) == (
        r"r t b g \ldots"
    )
    # a node with no carried dimension prints no ellipsis
    assert G.index_string(model.node("wts").dims, grammar.letters, grammar.carried) == "r a"


def test_type_follows_dims_order_and_wraps_after_six_letters() -> None:
    model = cil()
    grammar = G.analyse(model)
    symbol, types = grammar.object_lines(model.node("x"))
    assert symbol == "x"
    assert types == [r"\in \mathbb{R}^{r\times t\times b\times g\times \ldots}"]
    names = [f"d{i}" for i in range(8)]
    dims = {n: {"symbol": chr(97 + i)} for i, n in enumerate(names)}
    model = chain(names, dims, transform={"reduce": names})
    letters = G.assign_letters(model)[0]
    lines = G.type_tex(model.node("x").dims, letters, ())
    assert len(lines) == 2
    assert lines[0].endswith(r"f\times}") and lines[1] == r"{}^{g\times h}"
    names = [f"d{i}" for i in range(14)]
    dims = {n: {"symbol": chr(97 + i)} for i, n in enumerate(names)}
    model = chain(names, dims, transform={"reduce": names})
    many = G.type_tex(model.node("x").dims, G.assign_letters(model)[0], ())
    assert len(many) == 3  # never drop a letter: six per line
    for line in lines:
        parse(line)


def test_a_symbol_that_states_every_index_has_no_type() -> None:
    model = cil()
    assert G.analyse(model).object_lines(model.node("geoms")) == (r"\Omega_r,\ \Omega_a", [])


def test_letters_are_italic_names_upright() -> None:
    root = parse(r"\mathrm{zz} r")
    italic = [n.italic for n in root.children if n.kind == "glyph"]
    assert italic == [True]


# ---------------------------------------------------------------- section 5: grammar


def test_operator_from_symbol_or_template() -> None:
    model = cil()
    grammar = G.analyse(model)
    assert grammar.operator(model.node("apply")) == r"\sum_r"
    plain = chain(["hierid", "GID_1"], {"hierid": {"symbol": "r"}, "GID_1": {"symbol": "a"}},
                  transform={"contract": {"hierid": "GID_1"}})  # fmt: skip
    assert G.analyse(plain).operator(plain.node("f")) == r"\sum_{r}"


def test_signatures_of_the_page() -> None:
    model = cil()
    grammar = G.analyse(model)
    assert grammar.signature(model.node("apply")) == r"r t b g \ldots,\ r a \to a t b g \ldots"
    assert grammar.signature(model.node("generate")) == r"r a,\ \varphi \lambda \to r a"
    assert grammar.signature(model.node("stats")) == r"a t b g \ldots,\ g \to a w q \ldots"


def test_an_unchanged_output_still_has_a_signature() -> None:
    model = cil()
    same = r"r t b g \ldots \to r t b g \ldots"
    assert G.analyse(model).signature(model.node("subtract")) == same


def test_removed_index_must_be_named_by_the_label() -> None:
    dims = {"hierid": {"symbol": "r"}, "GID_1": {"symbol": "a"}}
    bare = chain(["hierid", "GID_1"], dims, symbol="Σ", transform={"contract": {"hierid": "GID_1"}})
    assert "operation f removes r but its label does not name it" in G.analyse(bare).warnings
    named = chain(["hierid", "GID_1"], dims, symbol=r"\sum_r",
                  transform={"contract": {"hierid": "GID_1"}})  # fmt: skip
    assert not [w for w in G.analyse(named).warnings if "removes" in w]
    fit = chain(["hierid", "GID_1"], dims, symbol=r"y \sim x", concept="fit",
                transform={"contract": {"hierid": "GID_1"}})  # fmt: skip
    assert not [w for w in G.analyse(fit).warnings if "removes" in w]


def test_added_index_is_declared_and_named_in_a_slot() -> None:
    dims = {"year": {"symbol": "t"}, "window": {"symbol": "w"}}
    slot = chain(["year"], dims, symbol=r"Q_{q}", transform={"introduce": ["window"]})
    warnings = G.analyse(slot).warnings
    assert "operation f adds w but its label slot does not name it" in warnings
    named = chain(["year"], dims, symbol=r"\operatorname{mean}_{t\in w}",
                  transform={"reduce": ["year"], "introduce": ["window"]})  # fmt: skip
    assert not [w for w in G.analyse(named).warnings if "adds" in w]
    nodes = [
        {"id": "x", "symbol": "x", "dims": ["year"]},
        {"id": "f", "kind": "op", "inputs": ["x"], "symbol": "g", "transform": {"unknown": True}},
        {"id": "y", "symbol": "y", "inputs": ["f"], "dims": ["year", "window"]},
    ]
    assert (
        "operation f adds w that the spec does not introduce"
        in G.analyse(flow(dims, nodes)).warnings
    )


def test_data_to_data_edge_that_changes_indices_warns() -> None:
    dims = {"year": {"symbol": "t"}, "gcm": {"symbol": "g"}}
    nodes = [
        {"id": "x", "symbol": "x", "dims": ["year", "gcm"]},
        {"id": "f", "kind": "op", "inputs": ["x"], "symbol": r"\sum_g",
         "transform": {"reduce": ["gcm"]}},
        {"id": "y", "symbol": "y", "inputs": ["f"]},
        {"id": "z", "symbol": "z", "inputs": ["x"], "dims": ["year"]},
    ]  # fmt: skip
    model = flow(dims, nodes)
    grammar = G.analyse(model)
    assert "edge x->z changes indices without an operation" in grammar.warnings
    change = G.edge_change(model.node("x"), model.node("z"), grammar.letters, ())
    assert change == r"?\ g \ldots \to \ldots"  # t is carried here


def test_needs_lines_from_needs_normalization_and_needs() -> None:
    model = cil()
    grammar = G.analyse(model)
    assert grammar.needs(model.node("apply")) == [G.Need(r"\sum_{a} W_{r,a} = 1", True)]
    assert grammar.needs(model.node("apply_intensive"))[0].text == r"\sum_{r} W_{r,a} = 1"
    ratio = grammar.needs(model.node("apply_ratio"))
    assert ratio[1:] == [G.Need(r"x = (n,\, d)", True), G.Need("no subtract_filename", False)]


def test_needs_normalization_is_not_repeated() -> None:
    model = cil()
    node = model.node("apply")
    spec = node.spec.model_copy(update={"needs": [r"\sum_{a} W_{r,a} = 1"]})
    from dataclasses import replace

    lines = G.needs_lines(model, replace(node, spec=spec), G.analyse(model).letters)
    assert len(lines) == 1


def test_relations_make_notation_else_words() -> None:
    assert G.is_notation(r"\sum_a W_{r,a} = 1") and G.is_notation(r"q \in Q")
    assert G.is_notation(r"x \le 3") and G.is_notation("x > 0")
    assert not G.is_notation("no subtract_filename") and not G.is_notation("per_source")


def test_statistic_with_quantiles_is_pointwise() -> None:
    model = cil()
    assert G.caveat_lines(model.node("stats")) == ["pointwise, not additive"]
    assert G.caveat_lines(model.node("subtract")) == [
        "only when subtract_filename is set",
        "not with ratio",
    ]


def test_pointwise_follows_what_the_operation_does_not_the_role_of_an_index() -> None:
    """A median or a quantile is pointwise. An aggregation into a statistic index is not."""
    dims = {"draw": {"symbol": "n"}, "agg": {"symbol": "a", "role": "statistic"}}
    median = chain(
        ["draw"], dims, symbol=r"\operatorname{median}_n", transform={"reduce": ["draw"]}
    )
    assert G.takes_quantile(median.node("f"))
    quantiles = chain(["draw"], dims, symbol=r"Q_{q;\,n}", concept="statistic",
                      transform={"reduce": ["draw"], "quantiles": [0.05, 0.5]})  # fmt: skip
    assert G.caveat_lines(quantiles.node("f")) == ["pointwise, not additive"]
    aggregate = chain(["draw"], dims, symbol=r"\mathcal{A}_{a;n}",
                      transform={"reduce": ["draw"], "introduce": ["agg"]})  # fmt: skip
    assert not G.takes_quantile(aggregate.node("f"))
    assert G.caveat_lines(aggregate.node("f")) == []
    mean = chain(["draw"], dims, symbol=r"\operatorname{mean}_n", concept="statistic",
                 transform={"reduce": ["draw"]})  # fmt: skip
    assert not G.takes_quantile(mean.node("f"))


# ---------------------------------------------------------------- signatures: one slot per choice


def _dscim() -> SemanticModel:
    model = dt.load(example_spec("damages")).model()
    assert isinstance(model, SemanticModel)
    return model


def _slots_in(signature: str) -> int:
    """Input strings of a signature: top-level ``,\\ `` before ``\\to``, braces kept whole."""
    head = signature.split(r"\to")[0].strip()
    if not head:
        return 0
    depth, count = 0, 1
    for i, ch in enumerate(head):
        if head.startswith(r"\{", i):
            depth += 1
        elif head.startswith(r"\}", i):
            depth -= 1
        elif ch == "," and depth == 0:
            count += 1
    return count


def test_each_of_members_stay_separate_slots() -> None:
    dims = {"region": {"symbol": "r"}, "year": {"symbol": "t"}}

    def total(over: str, symbol: str) -> dict[str, Any]:
        return {"kind": "op", "inputs": ["x"], "symbol": symbol, "transform": {"reduce": [over]}}

    nodes = [
        {"id": "x", "symbol": "x", "dims": ["region", "year"]},
        {"id": "f", **total("region", r"\sum_r")},
        {"id": "g", **total("year", r"\sum_t")},
        {"id": "h", "kind": "op", "inputs": ["f", "g"], "symbol": "h"},
        {"id": "y", "symbol": "y", "inputs": ["h"], "dims": ["region", "year"]},
    ]
    groups = [{"id": "both", "kind": "each_of", "members": ["f", "g"]}]
    model = flow(dims, nodes, groups=groups)
    assert G.analyse(model).signature(model.node("h")) == r"t,\ r \to r t"
    one = flow(dims, nodes, groups=[{"id": "one", "kind": "one_of", "members": ["f", "g"]}])
    assert G.analyse(one).signature(one.node("h")) == r"\{t \mid r\} \to r t"


# ---------------------------------------------------------------- where an index enters


def test_prose_in_a_formula_is_refused() -> None:
    assert G.prose_words("z[a,w,q,…] = Q_q over (b, g) of mean over t in w of y") == [
        "over", "of", "mean", "over", "in", "of"
    ]  # fmt: skip
    assert G.prose_words(r"S^{\omega}_{q;\,b,g}\circ\operatorname{mean}_{t\in w}") == []
    assert G.prose_words(r"V^{\mathrm{hist}}") == []


def test_split_equation_at_the_first_top_level_equals() -> None:
    assert G.split_equation(r"y_{a} = \sum_r W_{r,a}") == ("y_{a}", r"\sum_r W_{r,a}")
    assert G.split_equation(r"\sum_{a} W_{r,a}") is None
    assert G.split_equation(r"x_{i=1} = 2") == ("x_{i=1}", "2")


def test_glossed_operators() -> None:
    variables = {"V", "W", "x"}
    assert G.glossed(r"S^{\omega}_{q;\,b,g}", variables)
    assert G.glossed(r"\mathcal{A}_{a;n}", variables)
    assert not G.glossed(r"\sum_r", variables)
    assert not G.glossed(r"\operatorname{mean}_{t\in w}", variables)
    assert not G.glossed(r"V - V^{\mathrm{hist}}", variables)
    assert G.operator_parts(r"S^{\omega}_{q;\,b,g}\circ\operatorname{mean}_{t\in w}") == [
        r"S^{\omega}_{q;\,b,g}",
        r"\operatorname{mean}_{t\in w}",
    ]


def test_first_in_names_the_node_where_an_index_appears() -> None:
    assert G.analyse(cil()).first_in() == {"window": ["out"], "statistic": ["out"]}


# ---------------------------------------------------------------- section 6: provenance


def _records(*keys: str, file: str = "config.synthetic.toml", **kw: Any) -> list[ConfigRef]:
    return [ConfigRef(file=file, key=k, **kw) for k in keys]


def test_toml_keys_share_their_table() -> None:
    recs = _records("stats.time_reduction", "stats.summation", "stats.sample_dims")
    assert G.provenance_entries(recs, values=False, files=1) == [
        ("[stats] ", ["time_reduction", "summation", "sample_dims"])
    ]


def test_yaml_keys_use_the_dotted_path_and_call_arguments() -> None:
    recs = _records("global_parameters.fit_type", file="run.yaml")
    recs += _records("menu_discs", file="run.call.yaml", argument=True)
    assert G.provenance_entries(recs, values=False, files=1) == [
        ("global_parameters.", ["fit_type"]),
        ("", ["call: menu_discs"]),
    ]


def test_values_only_on_members_and_file_labels_with_several_files() -> None:
    recs = [ConfigRef(file="a/pipeline.toml", key="data.kind", value="extensive")]
    assert G.provenance_entries(recs, values=True, files=1) == [("[data] ", ["kind = extensive"])]
    assert G.provenance_entries(recs, values=False, files=2) == [
        ("pipeline.toml [data] ", ["kind"])
    ]


def test_provenance_lines_wrap_and_count_the_rest() -> None:
    model = dt.load(PLAN).model()
    assert isinstance(model, SemanticModel)
    lines = G.provenance_lines(model.node("tree"), member=False, files=1, width=300.0)
    assert lines == [
        "[tree] root · levels · exclude · filename",
        "[data] format · region_dim · value_col  +1",
    ]
    stats = G.provenance_lines(model.node("stats"), member=False, files=1, width=300.0)
    assert stats == ["[stats] time_reduction · summation", "sample_dims · quantile_method"]
    # no record: the code path
    assert G.provenance_lines(model.node("generate"), member=True, files=1, width=150) == [
        "generate.py"
    ]


# ---------------------------------------------------------------- section 7: definitions


def test_definitions_are_numbered_in_figure_order_with_cases() -> None:
    model = cil()
    order = ["generate", "subtract", "apply", "apply_intensive", "apply_ratio", "stats"]
    defs, numbers = G.definitions(model, [model.node(n) for n in order])
    assert numbers == {
        "generate": "1",
        "subtract": "2",
        "apply": "3a",
        "apply_intensive": "3b",
        "apply_ratio": "3c",
        "stats": "4",
    }
    kinds = [(d.number, d.kind, d.lhs) for d in defs]
    assert kinds[0] == ("1", "cases", "W_{r,a}")
    assert kinds[2] == ("3", "cases", r"y_{a,t,b,g,\ldots}")
    assert [r.when for r in defs[2].rows] == ["extensive", "intensive", "ratio"]
    assert [r.number for r in defs[3].rows] == ["(4a)", "(4b)"]
    assert defs[3].kind == "lines" and defs[3].rows[0].lhs == r"\bar{y}_{a,w,b,g,\ldots}"


def test_an_operation_without_formula_has_no_row() -> None:
    model = chain(["year"], {"year": {"symbol": "t"}}, symbol=r"\sum_t",
                  transform={"reduce": ["year"]})  # fmt: skip
    assert G.definitions(model, [model.node("f")]) == ([], {})


@pytest.mark.parametrize("source", [r"\sum_{a} W_{r,a} = 1", r"r t b g \ldots,\ r a \to a"])
def test_every_string_of_the_grammar_parses(source: str) -> None:
    parse(source)


# ---------------------------------------------------------------- the third fix round (E7d)


def test_an_unknown_transform_prints_a_question_mark_as_its_output() -> None:
    """N5: a member whose transform is unknown does not share the signature of a known one."""
    dims = {"region": {"symbol": "r"}, "year": {"symbol": "t"}}
    nodes = [
        {"id": "x", "symbol": "x", "dims": ["region", "year"]},
        {"id": "known", "kind": "op", "inputs": ["x"], "symbol": r"\sum_r", "short": "known",
         "transform": {"reduce": ["region"]}},
        {"id": "guess", "kind": "op", "inputs": ["x"], "symbol": r"\sum_r", "short": "guess",
         "transform": {"unknown": True}},
        {"id": "y", "symbol": "y", "dims": ["year"], "inputs": ["known", "guess"]},
    ]  # fmt: skip
    groups = [{"id": "way", "kind": "one_of", "members": ["known", "guess"]}]
    model = flow(dims, nodes, groups=groups)
    grammar = G.analyse(model)
    assert grammar.signature(model.node("known")) == r"r \ldots \to \ldots"
    assert grammar.signature(model.node("guess")) == r"r \ldots \to ?"
    parse(grammar.signature(model.node("guess")))


def test_an_operand_with_only_carried_indices_shows_its_letters() -> None:
    """N7: a bare ``…`` as a whole input slot reads as "and so on". Its indices leave ``…``."""
    dims = {"region": {"symbol": "r"}, "gas": {"symbol": "x"}, "year": {}}
    nodes = [
        {"id": "v", "symbol": "v", "dims": ["region", "gas", "year"]},
        {"id": "k", "symbol": r"\kappa", "dims": ["gas"]},
        {"id": "f", "kind": "op", "inputs": ["v", "k"], "symbol": r"\sum_r",
         "transform": {"reduce": ["region"]}},
        {"id": "y", "symbol": "y", "dims": ["gas", "year"], "inputs": ["f"]},
    ]  # fmt: skip
    grammar = G.analyse(flow(dims, nodes))
    assert "gas" not in grammar.carried and "year" in grammar.carried
    signature = grammar.signature(grammar.model.node("f"))
    assert signature == r"r x \ldots,\ x \to x \ldots"
    assert r",\ \ldots" not in signature and not signature.startswith(r"\ldots")


# ---------------------------------------------------------------- operator words


@pytest.mark.parametrize("word", ["mean", "sum", "min", "max", "median"])
def test_operator_words_before_a_bracket_or_a_script_are_not_prose(word: str) -> None:
    assert G.prose_words(f"{word}[d ∈ m]") == []
    assert G.prose_words(f"{word}_{{d \\in m}}") == []
    assert G.prose_words(f"{word}_d") == []


def test_operator_words_stay_words_elsewhere() -> None:
    assert G.prose_words("mean of d") == ["mean", "of"]
    assert G.prose_words("mean(T)") == ["mean"]
    assert G.prose_words("average[d]") == ["average"]
    assert G.prose_words(r"\mathrm{median_params}") == []


def test_a_bracket_names_its_dimensions_as_a_subscript_does() -> None:
    assert G.script_tags("mean[d ∈ m]") == G.script_tags(r"\operatorname{mean}_{d \in m}")
    assert {"d", "m"} <= G.script_tags("mean[d ∈ m]")
    assert G.script_tags(r"\min_x") == {"x"}


def test_an_operator_word_bracket_typesets_as_the_operator() -> None:
    from okasa.math import formula

    new = formula("mean[d ∈ m]", size=14.0)
    old = formula(r"\operatorname{mean}_{d \in m}", size=14.0)
    assert new.box is not None and not new.warning
    assert (new.width, new.ascent, new.descent) == (old.width, old.ascent, old.descent)
