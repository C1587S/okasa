"""The SVG safety check refuses remote references in attributes, not words in text."""

from __future__ import annotations

import pytest

from okasa.testing import check_svg

_HEAD = (
    '<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"><title>t</title><desc>d</desc>'
)


def test_words_that_look_like_a_url_are_text() -> None:
    check_svg(_HEAD + "<text>a local folder or gs://. Every call checks</text></svg>")


@pytest.mark.parametrize(
    "mark",
    [
        '<path id="p" d="M0 0" fill="url(//evil.example/x.svg#a)"/>',
        '<rect width="1" height="1" filter="url(https://evil.example/f)"/>',
    ],
)
def test_remote_reference_in_an_attribute_is_refused(mark: str) -> None:
    with pytest.raises(AssertionError, match="remote references"):
        check_svg(_HEAD + mark + "</svg>")
