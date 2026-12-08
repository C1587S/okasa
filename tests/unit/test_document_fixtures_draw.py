"""Every draft fixture draws in the layouts that show a plan, at full and minimal detail."""

from __future__ import annotations

import pytest

from tests.integration.test_document_layouts import CASES, check

SHORT = ["sankey", "minard", "method-steps", "graph"]


@pytest.mark.parametrize("name", CASES)
def test_a_fixture_draws_in_the_layouts_of_a_plan(name: str) -> None:
    check(name, SHORT)
