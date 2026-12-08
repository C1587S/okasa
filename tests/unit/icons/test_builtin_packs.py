"""The three built-in packs: vocabulary coverage, the strict profile, the design rules."""

from __future__ import annotations

import re

import pytest

from okasa.icons import BUILTIN_PACKS, available_packs, check_pack, get_pack
from okasa.icons.rules import design_problems
from okasa.vocab import vocabulary

from .conftest import PACKS


@pytest.mark.parametrize("pack", BUILTIN_PACKS)
def test_cover_vocabulary(pack: str) -> None:
    """Every built-in pack draws every vocabulary id, so it needs no fallback."""
    found = get_pack(pack)
    assert found.fallback is None
    missing = [c.id for c in vocabulary().values() if c.id not in found.icons]
    assert not missing, f"pack {pack!r} has no icon for {missing}"
    for concept in vocabulary().values():
        for alias in (*concept.aliases, *concept.formats):
            assert found.icon(alias) is found.icons[concept.id], f"{pack}: alias {alias!r}"


@pytest.mark.parametrize("pack", BUILTIN_PACKS)
def test_pass_strict_profile(pack: str) -> None:
    """The sanitizer, the vocabulary and the design rules of the icon packs."""
    report = check_pack(PACKS / pack, strict=True)
    assert report.ok, "\n".join(report.errors)
    assert report.warnings == ()
    assert len(report.primitives) == len(vocabulary())


@pytest.mark.parametrize("pack", BUILTIN_PACKS)
def test_titles_are_the_vocabulary_meanings(pack: str) -> None:
    icons = get_pack(pack).icons
    assert {i: icons[i].title for i in vocabulary()} == {
        i: c.title for i, c in vocabulary().items()
    }


@pytest.mark.parametrize("pack", BUILTIN_PACKS)
def test_one_tone(pack: str) -> None:
    for icon in get_pack(pack).icons.values():
        colours = set(re.findall(r'(?:fill|stroke)="([^"]*)"', icon.svg))
        assert colours <= {"none", "currentColor"}, icon.ref


def test_builtin_order() -> None:
    assert list(available_packs())[:3] == ["geometric", "math", "open"]
    assert all(get_pack(p).source == "built in" for p in BUILTIN_PACKS)


def test_design_rules_find_problems() -> None:
    text = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
        'stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round">'
        "<title>synthetic</title>"
        '<rect x="3" y="3" width="18" height="18"/>'
        '<line x1="2.3" y1="5" x2="20" y2="5"/>'
        '<path d="M1 1L2 2M3 3L4 4"/>'
        "</svg>"
    )
    count, problems = design_problems(text, limit=3, title="something else")
    assert count == 4
    assert problems == [
        "title 'synthetic' differs from pack.yaml 'something else'",
        "rect edge off the stroke-centre list",
        "x1 off the 0.25 grid",
        "line edge off the stroke-centre list",
        "4 primitives, more than 3",
    ]
    _, wrong_root = design_problems(text.replace('stroke-width="1.5" ', ""), limit=6)
    assert wrong_root[0] == "root element differs (stroke-width)"
