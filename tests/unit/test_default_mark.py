"""The default mark of a ``one_of`` group: only for a default that the spec declares.

``resolve`` fills in the first member when the spec names none, for routing and the
main path. That member is no default, so no figure may mark it. Flows here are synthetic.
"""

from __future__ import annotations

import warnings

import pytest

import okasa as dt
from okasa.layouts.notation import NotationWarning
from okasa.scene.parts import default_members, is_declared_default
from okasa.scene.primitives import Circle, Scene

LAYOUTS = [
    "graph", "editorial", "blocks", "compute", "method-steps", "method-anatomy", "method-panels",
]  # fmt: skip


def _flow(default: str | None) -> dt.Flow:
    f = dt.Flow("Alternatives (synthetic)", id="alternatives")
    x = f.data("x", dims=["r", "t"], label="values")
    a = f.op("first", [x], id="first", symbol=r"\sum_r", reduce="r")
    b = f.op("second", [x], id="second", symbol=r"\max_r", reduce="r")
    y = f.data("y", dims=["t"], label="result")
    f.connect(a, y)
    f.connect(b, y)
    f.one_of("kind of sum", [a, b], id="kind", default=default)
    return f


def _words(scene: Scene) -> list[str]:
    return [t.plain.strip() for t, _ in scene.texts()]


def test_the_filled_in_default_is_kept_and_not_declared() -> None:
    model = _flow(None).model()
    (group,) = [g for g in model.groups if g.kind == "one_of"]
    assert group.default == "first" and not group.default_declared
    assert group.declared_default is None
    assert model.is_default("first") and not model.is_default("second")  # routing as before
    assert default_members(model) == set()
    assert not is_declared_default(model, "first")


def test_a_declared_default_is_marked() -> None:
    model = _flow("second").model()
    (group,) = [g for g in model.groups if g.kind == "one_of"]
    assert group.default == "second" and group.default_declared
    assert group.declared_default == "second"
    assert default_members(model) == {"second"}
    assert is_declared_default(model, "second") and not is_declared_default(model, "first")


@pytest.mark.parametrize("layout", LAYOUTS)
def test_no_layout_marks_a_default_the_spec_does_not_name(layout: str) -> None:
    scene = _flow(None).scene(layout=layout, detail="full")
    assert "default" not in _words(scene)
    assert not any(t.startswith("default") or "(default)" in t for t in _words(scene))


@pytest.mark.parametrize("layout", [name for name in LAYOUTS if name != "method-anatomy"])
def test_every_layout_marks_a_declared_default(layout: str) -> None:
    """method-anatomy marks a default only in a frame of alternatives. This flow has none."""
    scene = _flow("second").scene(layout=layout, detail="full")
    assert any(t == "default" or t.endswith("default") for t in _words(scene)), layout


def _discs(scene: Scene) -> int:
    return sum(1 for item, _, _ in scene.walk() if isinstance(item, Circle) and item.r == 2.0)


def test_the_notation_layout_draws_the_disc_for_a_declared_default_only() -> None:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", NotationWarning)
        undeclared = _flow(None).scene(layout="notation", detail="full")
        declared = _flow("second").scene(layout="notation", detail="full")
    assert _discs(undeclared) == 0
    assert not any("marks the default" in t for t in _words(undeclared))
    assert _discs(declared) == 2  # the disc of the member and the one of the footer key
    assert any("marks the default." in t for t in _words(declared))
