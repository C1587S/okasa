"""Tests of the computing glyphs and the execution parts. All values here are synthetic."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace
from typing import Any

import pytest

from okasa.glyphs import available_glyphs, draw_glyph
from okasa.glyphs.sheet import _SAMPLES
from okasa.scene.parts import DEPENDENCIES, dependency_edge, resource_marks
from okasa.scene.primitives import Group, Item, Line, Path, Polygon, Rect, Text
from okasa.semantics.model import Dim
from okasa.themes import Theme, load_theme

THEMES = ("light", "dark", "print")
SIZES = ((56.0, 44.0), (96.0, 72.0))
NAMES = (
    "job", "job-array", "compute-node", "container", "storage", "queue",
    "retry", "checkpoint", "resources", "dependency",
)  # fmt: skip
UNKNOWN = (Dim("storm", None, "ensemble"),)


def _walk(group: Group) -> Iterator[Item]:
    for child in group.children:
        yield child
        if isinstance(child, Group):
            yield from _walk(child)


def _allowed(th: Theme) -> set[str]:
    out = set(th.colors.model_dump().values()) | set(th.status.model_dump().values())
    for role in th.roles:
        out |= {th.role(role).color, *th.role(role).shades}
    return out


def _colours(group: Group) -> set[str]:
    out: set[str] = set()
    for item in _walk(group):
        if isinstance(item, Text):
            out.add(item.fill)
        style = getattr(item, "style", None)
        if style is not None:
            out |= {c for c in (style.fill, style.stroke) if c}
    return out


def _shapes_only(group: Group) -> list[Any]:
    """The drawing without colours: geometry, widths and dashes."""
    out: list[Any] = []
    for item in _walk(group):
        style = getattr(item, "style", None)
        if style is not None:
            out.append(replace(item, style=replace(style, fill=None, stroke=None)))  # type: ignore[type-var]
        elif isinstance(item, Text):
            out.append(replace(item, fill=""))
    return out


def _texts(group: Group) -> list[Text]:
    return [i for i in _walk(group) if isinstance(i, Text)]


def test_registered_with_descriptions() -> None:
    glyphs = available_glyphs()
    for name in NAMES:
        assert name in glyphs, name
        assert glyphs[name].strip(), name
        assert "``" not in glyphs[name], "descriptions are plain words"


@pytest.mark.parametrize("theme", THEMES)
@pytest.mark.parametrize("size", SIZES)
@pytest.mark.parametrize("name", NAMES)
@pytest.mark.parametrize("variant", ["sample", "plain", "unknown"])
def test_glyph_draws_inside_with_theme_colours(
    theme: str, size: tuple[float, float], name: str, variant: str
) -> None:
    th = load_theme(theme)
    w, h = size
    params: dict[str, Any] = {
        "sample": dict(_SAMPLES.get(name, {})),
        "plain": {},
        "unknown": {"dims": UNKNOWN},
    }[variant]
    g = draw_glyph(name, w, h, th, **params)
    box = g.bbox()
    assert box is not None, name
    assert box.x >= -1 and box.y >= -1 and box.x2 <= w + 1 and box.y2 <= h + 1, (name, box)
    for t in _texts(g):
        assert t.size >= 11, (name, t.plain)
        tb = t.bbox()
        assert tb.x >= -1 and tb.x2 <= w + 1, (name, t.plain, tb)
    assert _colours(g) <= _allowed(th), (name, _colours(g) - _allowed(th))


@pytest.mark.parametrize("name", NAMES)
def test_unknown_gives_a_dash(name: str) -> None:
    if name in ("dependency", "resources"):  # legends: they have no size to be unknown
        return
    g = draw_glyph(name, 96, 72, load_theme(), dims=UNKNOWN)
    dashes = [i.style.dash for i in _walk(g) if getattr(i, "style", None)]
    assert "4 3" in dashes, name
    known = draw_glyph(name, 96, 72, load_theme(), dims=(Dim("storm", 200, "ensemble"),))
    assert "4 3" not in [i.style.dash for i in _walk(known) if getattr(i, "style", None)]


def test_storage_tier_does_not_depend_on_colour() -> None:
    th = load_theme()
    drawings = {
        tier: _shapes_only(draw_glyph("storage", 96, 72, th, tier=tier))
        for tier in (None, "scratch", "project", "home", "archive")
    }
    keys = list(drawings)
    for i, a in enumerate(keys):
        for b in keys[i + 1 :]:
            assert drawings[a] != drawings[b], (a, b)


@pytest.mark.parametrize("size", [(28.0, 22.0), (56.0, 44.0), (96.0, 72.0)])
@pytest.mark.parametrize("theme", THEMES)
def test_storage_tiers_differ_without_colour_at_key_size(
    size: tuple[float, float], theme: str
) -> None:
    th = load_theme(theme)
    w, h = size
    drawings = {
        tier: _shapes_only(draw_glyph("storage", w, h, th, tier=tier))
        for tier in (None, "scratch", "project", "home", "archive")
    }
    keys = list(drawings)
    for i, a in enumerate(keys):
        for b in keys[i + 1 :]:
            assert drawings[a] != drawings[b], (a, b, size)


def _storage(tier: str, **kwargs: Any) -> list[Item]:
    return list(_walk(draw_glyph("storage", 28, 22, load_theme(), tier=tier, **kwargs)))


def test_each_storage_tier_has_its_own_strong_mark() -> None:
    """One mark per tier, strong enough for 28 by 22 px. Never a thin dashed band."""
    ink = load_theme().colors.ink
    scratch, project, home, archive = (
        _storage(t) for t in ("scratch", "project", "home", "archive")
    )
    assert any(isinstance(i, Path) and "Q" in i.d for i in scratch), "scratch: pinched sides"
    assert any(isinstance(i, Path) and i.style.stroke_width >= 2 for i in project), "project: band"
    assert any(isinstance(i, Polygon) and i.style.fill == ink for i in home), "home: filled roof"
    assert any(isinstance(i, Path) and i.style.fill == ink for i in archive), "archive: filled base"
    for items in (scratch, project, home, archive):
        assert not [i for i in items if getattr(i, "style", None) and i.style.dash], (
            "a known size has no dash. A dash means an unknown size"
        )
    unknown = _storage("scratch", dims=UNKNOWN)
    assert any(i.style.dash == "4 3" for i in unknown if getattr(i, "style", None))


def test_storage_label_prints_the_tier() -> None:
    g = draw_glyph("storage", 96, 72, load_theme(), tier="archive", label=True)
    assert [t.plain for t in _texts(g)] == ["archive"]
    small = draw_glyph("storage", 56, 44, load_theme(), tier="archive", label=True)
    assert _texts(small) == []


def test_job_array_never_encodes_the_task_count() -> None:
    th = load_theme()
    few = draw_glyph("job-array", 96, 72, th, range="0-3", throttle=None)
    many = draw_glyph("job-array", 96, 72, th, range="0-9999", throttle=50)
    assert [i for i in _walk(few) if not isinstance(i, Text)] == [
        i for i in _walk(many) if not isinstance(i, Text)
    ]
    labelled = draw_glyph("job-array", 96, 72, th, range="0-199", throttle=20, label=True)
    assert [t.plain for t in _texts(labelled)] == ["0-199 %20"]


def test_job_array_unknown_range_is_dashed_with_a_question_mark() -> None:
    g = draw_glyph("job-array", 96, 72, load_theme(), range=None, label=True)
    assert [t.plain for t in _texts(g)] == ["?"]
    assert any(i.style.dash == "4 3" for i in _walk(g) if getattr(i, "style", None))


def test_compute_node_prints_cpus_and_never_counts_them() -> None:
    th = load_theme()
    four = draw_glyph("compute-node", 96, 72, th, cpus=4)
    many = draw_glyph("compute-node", 96, 72, th, cpus=128)
    assert [t.plain for t in _texts(four)] == ["4 cpu"]
    assert [t.plain for t in _texts(many)] == ["128 cpu"]
    pins = [i for i in _walk(four) if isinstance(i, Line)]
    assert len(pins) == len([i for i in _walk(many) if isinstance(i, Line)])
    gpu = draw_glyph("compute-node", 96, 72, th, gpu=True)
    plain = draw_glyph("compute-node", 96, 72, th)
    assert _shapes_only(gpu) != _shapes_only(plain)


@pytest.mark.parametrize("size", [(28.0, 22.0), *SIZES, (120.0, 90.0)])
@pytest.mark.parametrize("cpus", [None, 8])
def test_compute_node_grid_only_for_a_gpu(size: tuple[float, float], cpus: int | None) -> None:
    th = load_theme()
    w, h = size
    params: dict[str, Any] = {} if cpus is None else {"cpus": cpus}

    def cells(g: Group) -> list[Line]:
        return [i for i in _walk(g) if isinstance(i, Line) and i.style.stroke_width == 0.75]

    def pins(g: Group) -> list[Line]:
        return [i for i in _walk(g) if isinstance(i, Line) and i.style.stroke_width == 1.25]

    plain = draw_glyph("compute-node", w, h, th, **params)
    assert cells(plain) == [], "no grid without gpu=True: nothing to count"
    assert len([i for i in _walk(plain) if isinstance(i, Rect)]) <= 2, "body and one die at most"
    assert len(pins(plain)) == 2 * 4
    gpu = draw_glyph("compute-node", w, h, th, gpu=True, **params)
    assert len(cells(gpu)) == 4 and len(pins(gpu)) == 2 * 4


def test_job_array_shows_three_cards_and_one_prompt() -> None:
    th = load_theme()
    for w, h in ((28.0, 22.0), *SIZES):
        g = draw_glyph("job-array", w, h, th)
        plates = [i for i in _walk(g) if isinstance(i, Path) and i.style.fill == th.colors.faint]
        prompts = [i for i in _walk(g) if isinstance(i, Polygon)]
        assert len(plates) == 3 and len(prompts) == 1, (w, h)


def test_resource_marks_have_fixed_lengths() -> None:
    g = draw_glyph("resources", 96, 72, load_theme())
    marks = [i for i in _walk(g) if isinstance(i, Line) and i.style.stroke_width == 2.5]
    assert len(marks) == 3
    assert len({round(m.x2 - m.x1, 6) for m in marks}) == 1
    assert [t.plain for t in _texts(g)] == ["cpu", "mem", "time"]


# dependency edges -------------------------------------------------------------------------


@pytest.mark.parametrize("theme", THEMES)
def test_dependency_kinds_differ_without_colour(theme: str) -> None:
    th = load_theme(theme)
    drawings = {}
    for kind in DEPENDENCIES:
        g = Group()
        dependency_edge(g, [(0, 0), (120, 0)], th, kind, label=False)
        drawings[kind] = _shapes_only(g)
    for i, a in enumerate(DEPENDENCIES):
        for b in DEPENDENCIES[i + 1 :]:
            assert drawings[a] != drawings[b], (a, b)


def test_afternotok_uses_the_fail_status_and_a_cross() -> None:
    th = load_theme()
    g = Group()
    dependency_edge(g, [(0, 0), (60, 0), (60, 80)], th, "afternotok")
    assert th.status.fail in _colours(g)
    marks = [i for i in _walk(g) if isinstance(i, Rect) and i.style.fill == th.status.fail]
    assert len(marks) == 1
    assert [t.plain for t in _texts(g)] == ["afternotok"]


@pytest.mark.parametrize("kind", [*DEPENDENCIES, "singleton-like"])
@pytest.mark.parametrize("smooth", [False, True])
def test_dependency_edge_label(kind: str, smooth: bool) -> None:
    th = load_theme()
    g = Group()
    box = dependency_edge(g, [(0, 0), (80, 20), (160, 20)], th, kind, smooth=smooth)
    assert box is not None
    texts = _texts(g)
    assert [t.plain for t in texts] == [kind]
    assert texts[0].size >= 11
    backing = [i for i in _walk(g) if isinstance(i, Rect) and i.style.fill == th.colors.canvas]
    assert len(backing) == (kind == "afternotok"), "only the fail mark has a backing"
    assert _colours(g) <= _allowed(th)
    end = g.bbox()
    assert end is not None and end.x2 <= 160 + 1e-6


def test_dependency_edge_needs_two_points() -> None:
    with pytest.raises(ValueError):
        dependency_edge(Group(), [(0, 0)], load_theme(), "afterok")


def test_dependency_edge_without_label() -> None:
    g = Group()
    assert dependency_edge(g, [(0, 0), (0, 90)], load_theme(), "afterok", label=False) is None
    assert _texts(g) == []


# resource marks ---------------------------------------------------------------------------


def test_resource_marks_print_values_and_skip_none() -> None:
    th = load_theme()
    g = Group()
    height = resource_marks(g, 0, 0, th, cpus=8, mem="16G", time="12:00:00", gres="gpu:1")
    assert [t.plain for t in _texts(g)] == ["8 cpu", "16G", "12:00:00", "gpu:1"]
    assert all(t.size >= 11 for t in _texts(g))
    assert height > 0
    g2 = Group()
    resource_marks(g2, 0, 0, th, mem="16G")
    assert [t.plain for t in _texts(g2)] == ["16G"]
    assert resource_marks(Group(), 0, 0, th) == 0


def test_resource_marks_are_not_scaled_to_values() -> None:
    th = load_theme()
    small, big = Group(), Group()
    resource_marks(small, 0, 0, th, cpus=1, mem="1G", time="00:01:00")
    resource_marks(big, 0, 0, th, cpus=512, mem="2000G", time="7-00:00:00")
    lengths = {round(i.x2 - i.x1, 6) for g in (small, big) for i in _walk(g) if isinstance(i, Line)}
    assert len(lengths) == 1


def test_resource_marks_wrap_to_the_width() -> None:
    th = load_theme()
    one = resource_marks(Group(), 0, 0, th, cpus=8, mem="16G", time="12:00:00", width=400)
    many = resource_marks(Group(), 0, 0, th, cpus=8, mem="16G", time="12:00:00", width=70)
    assert many > one
