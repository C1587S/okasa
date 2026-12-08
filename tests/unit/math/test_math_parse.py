"""The input language of the math style."""

from __future__ import annotations

import pytest

from okasa.math import MathError, MathNode, parse
from okasa.math.parse import (
    ACCENTS,
    GREEK_LOWER,
    GREEK_UPPER,
    NAMED_OPS,
    REFUSED,
    SPACES,
    SYMBOLS,
)


def glyphs(node: MathNode) -> list[MathNode]:
    """Return every glyph of a tree in reading order."""
    out: list[MathNode] = []
    for part in (node.base, *node.children, node.sub, node.sup):
        if part is None:
            continue
        out.extend([part] if part.kind == "glyph" else glyphs(part))
    return out


def codes(text: str) -> list[int]:
    return [g.cp for g in glyphs(parse(text))]


def test_every_command_of_the_subset_parses() -> None:
    commands = [*GREEK_LOWER, *GREEK_UPPER, *SYMBOLS, *NAMED_OPS]
    commands += [c for c in SPACES if c.isalpha()]
    for name in commands:
        assert parse("\\" + name + " x").children, name
    for name in ACCENTS:
        assert parse("\\" + name + "{y}").children[0].kind == "accent"
    for punct in (",", ":", ">", ";", "!", " "):
        assert parse("a\\" + punct + "b").children[1].kind == "space"


def test_table_matches_the_design_page() -> None:
    assert len(GREEK_LOWER) == 27 and len(GREEK_UPPER) == 11
    assert {"sum", "prod", "int"} <= set(SYMBOLS)
    assert {"bowtie", "mapsto", "propto", "setminus", "lvert", "rvert", "{", "}", "|"} <= set(
        SYMBOLS
    )


def test_syntax_table() -> None:
    root = parse("x_{a,b}^2 + 1")
    scripts = root.children[0]
    assert scripts.kind == "scripts" and scripts.sub and scripts.sup
    assert [c.cp for c in scripts.sub.children] == [0x1D44E, 0x2C, 0x1D44F]
    assert root.children[1].cls == "bin" and root.children[1].cp == 0x2B
    assert parse("a-b").children[1].cp == 0x2212
    assert [c.cls for c in parse("(a)[b]").children] == [
        "open", "ord", "close", "open", "ord", "close",
    ]  # fmt: skip
    classes = {c: parse(f"a{c}b").children[1].cls for c in "=<>:,;./|!?"}
    assert classes["="] == "rel" and classes[","] == "punct" and classes["/"] == "ord"


def test_variables_are_italic_and_digits_upright() -> None:
    x, one = parse("x1").children
    assert x.italic and x.tag == "x" and not one.italic
    assert parse("h").children[0].cp == 0x210E
    assert not parse(r"\Sigma").children[0].italic
    assert parse(r"\sigma").children[0].italic


def test_spaces_in_the_source_are_ignored() -> None:
    assert codes("a b") == codes("ab") == codes("a   b")


def test_prime() -> None:
    node = parse("a'").children[0]
    assert node.kind == "scripts" and node.sup is not None and node.sup.cp == 0x2032
    inner = parse("P_{r,a'}").children[0].sub
    assert inner is not None and inner.children[-1].sup is not None
    sup = parse("x^2'").children[0].sup
    assert sup is not None and sup.kind == "row"
    with pytest.raises(MathError):
        parse("'")


def test_groups_and_script_arguments() -> None:
    assert codes("{ab}c") == codes("abc")
    node = parse("x^{a}_b").children[0]
    assert node.sup is not None and node.sub is not None
    sup = parse("x^a").children[0].sup
    assert sup is not None and sup.cp == 0x1D44E
    assert parse("^2").children[0].kind == "scripts"


def test_alphabets_and_words() -> None:
    assert parse(r"\mathbb{R}").children[0].cp == 0x211D
    assert parse(r"\mathbb{A}").children[0].cp == 0x1D538
    expectation = parse(r"\mathbb{E}").children[0]
    assert expectation.cp == 0x1D53C and expectation.cls == "op"
    assert parse(r"\mathbb{N}").children[0].cls == "ord"
    assert parse(r"\mathcal{A}").children[0].cp == 0x1D49C
    assert parse(r"\mathcal{R}").children[0].cp == 0x211B
    word = parse(r"\mathrm{SCC}").children[0]
    assert word.cls == "ord" and [g.cp for g in word.children] == [0x53, 0x43, 0x43]
    op = parse(r"\operatorname{E}").children[0]
    assert op.cls == "op" and op.children[0].cp == 0x45  # upright E, not the blackboard one
    assert [g.cp for g in parse(r"\mathrm{ctrl,med}").children[0].children][4] == 0x2C
    assert parse(r"\mathrm{a_b}").children[0].children[1].cp == 0x5F
    assert parse(r"\max").children[0].cls == "op"


@pytest.mark.parametrize(
    "text",
    [
        r"\mathrm{two words}",
        r"\mathrm{}",
        r"\mathrm{a+b}",
        r"\mathrm x",
        r"\mathbb{ab}",
        r"\mathbb{e}",
        r"\mathrm{\alpha}",
    ],
)
def test_words_take_one_word(text: str) -> None:
    with pytest.raises(MathError):
        parse(text)


@pytest.mark.parametrize("command", sorted(REFUSED))
def test_refused_commands_name_the_command(command: str) -> None:
    source = f"a + \\{command}{{x}}"
    with pytest.raises(MathError) as info:
        parse(source)
    err = info.value
    assert err.command == command
    assert err.position == 4
    assert f"\\{command}" in str(err)
    assert err.source == source


def test_unknown_command_lists_the_valid_ones() -> None:
    with pytest.raises(MathError) as info:
        parse(r"\foo")
    assert info.value.command == "foo"
    assert r"\alpha" in str(info.value) and r"\sum" in str(info.value)


@pytest.mark.parametrize(
    ("text", "position"),
    [
        ("a $ b", 2),
        ("a * b", 2),
        ("x_{a", 2),
        ("x}", 1),
        ("a ~ b", 2),
        ("a_", 1),
        ("x_a_b", 3),
        ("x^a^b", 3),
        ("é", 0),
        ("a \\", 2),
        ("{a", 0),
    ],
)
def test_errors_carry_the_position(text: str, position: int) -> None:
    with pytest.raises(MathError) as info:
        parse(text)
    assert info.value.position == position
    assert "position" in str(info.value)


def test_error_in_field() -> None:
    with pytest.raises(MathError) as info:
        parse(r"\frac{a}{b}")
    err = info.value.in_field("W", "symbol")
    assert "'W'" in str(err) and "'symbol'" in str(err) and "\\frac" in str(err)
    assert err.command == "frac"


def test_v02_unicode_forms() -> None:
    assert codes("y[a,…] = Σᵣ W[r,a] · x[r,…]") == codes(
        r"y_{a,\ldots} = \sum_r W_{r,a} \cdot x_{r,\ldots}"
    )
    assert codes("x ∈ ℝ") == codes(r"x \in \mathbb{R}")
    assert codes("μ δ η ρ β ω Δ φ λ") == codes(
        r"\mu \delta \eta \rho \beta \omega \Delta \varphi \lambda"
    )
    assert codes("a × b → c ↦ d ≤ e ≥ f ≠ g ≈ h") == codes(
        r"a \times b \to c \mapsto d \le e \ge f \ne g \approx h"
    )
    assert codes("A ∩ B ∪ C ⋈ D ⊗ E ⊕ F ∘ G ∀ x 𝔼") == codes(
        r"A \cap B \cup C \bowtie D \otimes E \oplus F \circ G \forall x \mathbb{E}"
    )
    assert codes("Σ ∑ ∏ ∫") == codes(r"\sum \sum \prod \int")
    assert codes("a−b") == codes("a-b")
    assert codes("a⋅b") == codes(r"a \cdot b")


def test_unicode_scripts() -> None:
    assert codes("t₀") == codes("t_0")
    assert codes("x²") == codes("x^2")
    assert codes("t₁₂") == codes("t_{12}")  # a run is one script, not a double subscript
    assert codes("x²³") == codes("x^{23}")
    assert codes("x₁²") == codes("x_1^2")
    for ch, letter in zip("ₐₑₕᵢⱼₖₗₘₙₒₚᵣₛₜᵤᵥₓ", "aehijklmnoprstuvx", strict=True):
        assert codes(f"z{ch}") == codes(f"z_{letter}")


def test_bracket_rule() -> None:
    assert codes("W[r,a]") == codes("W_{r,a}")
    assert codes("x[r,…]") == codes(r"x_{r,\ldots}")
    assert codes("P[r,a′]") == codes("P_{r,a'}")
    assert codes("y[a, t]") == codes("y_{a,t}")
    # any other bracket stays a bracket
    assert codes("t∈[lo,hi]")[1:3] == [0x2208, 0x5B]
    assert parse("[2020, 2039]").children[0].cls == "open"
    assert parse("x[2020]").children[1].cls == "open"
    assert parse("x[lo]").children[1].cls == "open"
    assert parse(r"\mu[a]").children[1].cls == "open"


def test_unicode_error_positions_are_in_the_original() -> None:
    with pytest.raises(MathError) as info:
        parse("W[r,a] + ?? $")
    assert info.value.position == 12
    with pytest.raises(MathError) as info:
        parse("Σᵣ x ε")
    assert info.value.position == 5


def test_source_is_kept_on_the_root() -> None:
    assert parse("x_a").source == "x_a"
    assert parse("").children == ()
