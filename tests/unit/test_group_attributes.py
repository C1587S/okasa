"""Group.color and Group.aria_label in the SVG backend."""

from __future__ import annotations

from okasa.backends.svg import to_svg
from okasa.scene import Group, Scene
from okasa.testing import check_svg

SVG = "{http://www.w3.org/2000/svg}"

#: The SVG of _scene() written before Group had ``color`` and ``aria_label``.
BEFORE = (
    '<svg xmlns="http://www.w3.org/2000/svg" width="74" height="48" viewBox="0 0 74 48" '
    'role="img" aria-labelledby="t-title t-desc">\n'
    '  <title id="t-title">Groups (synthetic)</title>\n'
    '  <desc id="t-desc">Groups (synthetic)</desc>\n'
    '  <rect width="74" height="48" fill="#F7F5F0"/>\n'
    '  <g id="t-n1" class="dn-node" data-node="tree" data-row="a" transform="translate(10 4)">\n'
    "    <title>tree</title>\n"
    '    <rect x="0" y="0" width="40" height="20" fill="#FFFFFF" stroke="#7C8894" '
    'stroke-width="1"/>\n'
    '    <g class="dn-formula" opacity="0.5">\n'
    '      <path d="M0,0 L10,10" fill="none" stroke="#111111" stroke-width="1" '
    'stroke-linecap="round" stroke-linejoin="round"/>\n'
    "    </g>\n"
    "  </g>\n"
    "</svg>\n"
)


def _scene(**formula: str) -> Scene:
    s = Scene(title="Groups (synthetic)")
    node = s.group(id="n1", node="tree", role="node", title="tree", dx=10, dy=4, data={"row": "a"})
    node.rect(0, 0, 40, 20, fill="#FFFFFF", stroke="#7C8894")
    inner = node.group(role="formula", opacity=0.5, **formula)  # type: ignore[arg-type]
    inner.path("M0,0 L10,10", stroke="#111111")
    return s.fit()


def test_unset_attributes_change_no_bytes() -> None:
    assert Group().color is None and Group().aria_label is None
    assert to_svg(_scene(), id_prefix="t") == BEFORE


def test_color_and_aria_label_are_written() -> None:
    scene = Scene(title="Formula (synthetic)")
    formula = scene.group(
        role="formula", title="x in R", color="#1F2D3D", aria_label='x ∈ ℝ^{r×t} & "y" < 1'
    )
    formula.path("M0,0 L10,0 L10,10 Z", fill="currentColor")
    formula.path("M0,12 L10,12", stroke="currentColor")
    svg = to_svg(scene.fit())
    root = check_svg(svg)  # the attributes pass the safety check
    group = next(g for g in root.iter(f"{SVG}g") if g.get("class") == "dn-formula")
    assert group.get("color") == "#1F2D3D"
    assert group.get("role") == "img"
    assert group.get("aria-label") == 'x ∈ ℝ^{r×t} & "y" < 1'
    assert "&amp;" in svg and "&lt; 1" in svg, "escaped like every attribute"
    assert "<title>x in R</title>" in svg, "the title stays"
    assert 'fill="currentColor"' in svg and 'stroke="currentColor"' in svg


def test_only_one_of_the_two() -> None:
    scene = Scene(title="Formula (synthetic)")
    scene.group(role="formula", color="#111111").path("M0,0 L5,5", stroke="currentColor")
    scene.group(role="formula", aria_label="sum").path("M0,9 L5,9", stroke="#111111")
    svg = to_svg(scene.fit())
    check_svg(svg)
    assert '<g class="dn-formula" color="#111111">' in svg
    assert '<g class="dn-formula" role="img" aria-label="sum">' in svg
