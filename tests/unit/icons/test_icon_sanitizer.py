"""The strict SVG profile of icon packs: the attack corpus and what is kept."""

from __future__ import annotations

import re

import pytest

from okasa.icons import IconError, sanitize_icon
from okasa.icons.normalize import normalize

from .conftest import ATTACKS, BOX, ROOT_TAG, icon_svg

#: Attack file to a text the refusal must hold: the element, the attribute or the rule.
REFUSED: dict[str, str] = {
    "animate": "<animate>",
    "bad-path-data": "attribute 'd'",
    "clip-path": "<clipPath>",
    "coordinate-range": "outside ±10,000",
    "data-value": "url( or data:",
    "defs": "<defs>",
    "doctype": "<!DOCTYPE is refused",
    "entity-expansion": "<!DOCTYPE is refused",
    "entity-lowercase": "<!ENTITY is refused",
    "external-entity": "<!DOCTYPE is refused",
    "filter": "<filter>",
    "foreign-object": "<foreignObject>",
    "foreign-script": "not in the SVG namespace",
    "gradient": "<linearGradient>",
    "hex-colour": "colour '#FF0000'",
    "href": "attribute 'href' is refused",
    "image": "<image>",
    "link-element": "<a>",
    "mask": "<mask>",
    "matrix-transform": "uses 'matrix'. Only translate is allowed",
    "named-colour": "colour 'red'",
    "namespaced-attribute": "namespaced attributes are not allowed",
    "nan-number": "attribute 'cx'",
    "nested-svg": "a nested svg is refused",
    "non-finite-number": "attribute 'x': attribute 'x' is not finite",
    "non-finite-path": "is not a finite number",
    "onclick-mixed-case": "attribute 'onClick' is refused: no event handlers",
    "onload": "attribute 'onload' is refused: no event handlers",
    "path-data-too-long": "longer than 8,000 characters",
    "pattern": "<pattern>",
    "processing-instruction": "processing instructions",
    "rotate-transform": "uses 'rotate'",
    "script": "<script>",
    "script-cdata": "CDATA sections (<![CDATA[) are refused",
    "set": "<set>",
    "style-attribute": "attribute 'style' is refused",
    "style-element": "<style>",
    "text": "<text>",
    "too-deep": "nested more than 8 deep",
    "too-large": "The limit is 32 KB",
    "too-many-elements": "The limit is 200",
    "undefined-entity": "not well-formed XML",
    "unknown-attribute": "attribute 'visibility' is not allowed on <rect>",
    "url-char-reference": "url( or data:",
    "url-value": "url( or data:",
    "use": "<use>",
    "utf-16": "not UTF-8",
    "xlink-href": "attribute 'xlink:href' is refused",
}


def test_every_attack_file_has_an_expectation() -> None:
    assert sorted(p.stem for p in ATTACKS.glob("*.svg")) == sorted(REFUSED)


@pytest.mark.parametrize("case", sorted(REFUSED))
def test_refused(case: str) -> None:
    path = ATTACKS / f"{case}.svg"
    with pytest.raises(IconError) as caught:
        sanitize_icon(path.read_bytes(), file=str(path))
    message = str(caught.value)
    assert message.startswith(str(path)), "the refusal names the file"
    assert REFUSED[case] in message


def test_declarations_are_refused_before_parsing(monkeypatch: pytest.MonkeyPatch) -> None:
    import xml.etree.ElementTree as ET

    def no_parse(*args: object, **kwargs: object) -> None:
        raise AssertionError("the parser ran")

    monkeypatch.setattr(ET, "fromstring", no_parse)
    for case in ("doctype", "entity-expansion", "external-entity", "processing-instruction"):
        with pytest.raises(IconError):
            sanitize_icon((ATTACKS / f"{case}.svg").read_bytes(), file=case)


def test_a_plain_icon_passes_and_is_written_on_the_grid() -> None:
    checked = sanitize_icon(BOX, file="box.svg")
    assert checked.title == "synthetic box"
    svg = normalize(checked, 24).svg
    assert svg.startswith('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"')
    assert '<rect x="3.75" y="3.75" width="16.5" height="16.5"/>' in svg
    assert "<title>" not in svg


def test_dropped_on_load() -> None:
    text = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" id="root" class="icon" '
        'data-made-by="synthetic" fill="none" stroke="currentColor">'
        "<title>kept as the title</title><desc>dropped</desc>"
        "<metadata><rdf xmlns='urn:synthetic'>dropped</rdf></metadata>"
        '<g id="layer" class="a"><rect x="3" y="3" width="18" height="18" data-x="1"/></g></svg>'
    )
    checked = sanitize_icon(text, file="dropped.svg")
    assert checked.title == "kept as the title"
    svg = normalize(checked, 24).svg
    for word in ("id=", "class=", "data-", "desc", "metadata", "rdf", "title"):
        assert word not in svg


def test_xml_declaration_and_bom_are_accepted() -> None:
    text = '<?xml version="1.0" encoding="UTF-8" standalone="no"?>\n' + BOX
    assert sanitize_icon(("﻿" + text).encode("utf-8"), file="bom.svg").title == "synthetic box"


def test_colour_keywords_in_any_case() -> None:
    text = icon_svg('<circle cx="12" cy="12" r="1" fill="CurrentColor" stroke="NONE"/>')
    svg = normalize(sanitize_icon(text, file="case.svg"), 24).svg
    assert 'fill="currentColor" stroke="none"' in svg


def test_required_geometry() -> None:
    with pytest.raises(IconError, match=r"<rect>: needs 'width' and 'height'"):
        sanitize_icon(icon_svg('<rect x="3" y="3"/>'), file="r.svg")
    with pytest.raises(IconError, match=r"<path>: needs 'd'"):
        sanitize_icon(icon_svg("<path/>"), file="p.svg")


def test_negative_lengths_and_opacities() -> None:
    with pytest.raises(IconError, match="'r' is negative"):
        sanitize_icon(icon_svg('<circle cx="1" cy="1" r="-2"/>'), file="c.svg")
    with pytest.raises(IconError, match="'opacity' is '2'. Use a number from 0 to 1"):
        sanitize_icon(icon_svg('<g opacity="2"/>'), file="g.svg")
    with pytest.raises(IconError, match="'stroke-linecap' is 'flat'. Use one of: butt"):
        sanitize_icon(
            icon_svg('<line x1="1" y1="1" x2="2" y2="2" stroke-linecap="flat"/>'), file="l"
        )


def test_root_must_be_svg_with_a_size() -> None:
    with pytest.raises(IconError, match="root element must be svg, not <g>"):
        sanitize_icon('<g xmlns="http://www.w3.org/2000/svg"/>', file="g.svg")
    with pytest.raises(IconError, match="viewBox or a width and a height"):
        sanitize_icon('<svg xmlns="http://www.w3.org/2000/svg"><g/></svg>', file="s.svg")
    with pytest.raises(IconError, match="positive size"):
        sanitize_icon('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 0 24"/>', file="s")
    with pytest.raises(IconError, match="attribute 'transform' is not allowed on <svg>"):
        sanitize_icon(
            ROOT_TAG.replace("<svg ", '<svg transform="translate(1)" ') + "</svg>", file="t"
        )


def test_drawing_elements_hold_nothing() -> None:
    with pytest.raises(IconError, match=r"<rect>: holds <circle>"):
        sanitize_icon(icon_svg('<rect width="1" height="1"><circle r="1"/></rect>'), file="x")


def test_output_holds_no_active_content() -> None:
    """Whatever passes is rewritten from checked values only."""
    text = icon_svg(
        '<g transform="translate(1 2)" opacity="0.5"><path d="m3 3h6v6z" fill-rule="evenodd"/></g>'
        '<polyline points="1,1 5,5 9,1" stroke-dasharray="2 1"/>'
    )
    svg = normalize(sanitize_icon(text, file="ok.svg"), 24).svg
    assert not re.search(r"script|href|url\(|data:|on[a-z]+=|style|<!|<\?", svg)
