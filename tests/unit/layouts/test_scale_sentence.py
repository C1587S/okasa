"""A figure whose lengths are sizes never says that shapes carry no sizes."""

from __future__ import annotations

from pathlib import Path

import pytest

from okasa.cli import main

ROOT = Path(__file__).resolve().parents[3]
INSPECT = (
    ROOT / "tests" / "fixtures" / "adapters" / "cil_regionalization" / "plan.inspect.synthetic.json"
)
DRAFT = ROOT / "tests" / "fixtures" / "cil_documents" / "draft" / "default.manifest.json"
CASES = [
    ("minard", []),
    ("sankey", []),
    ("blocks", ["--option", "sides=log10"]),
]


@pytest.mark.parametrize("plan", [INSPECT, DRAFT], ids=["inspect", "draft"])
@pytest.mark.parametrize(("layout", "options"), CASES)
def test_sized_lengths_never_say_no_sizes(
    tmp_path: Path, plan: Path, layout: str, options: list[str]
) -> None:
    out = tmp_path / "x.svg"
    argv = ["render", str(plan), "-l", layout, *options, "-o", str(out)]
    assert main(argv) == 0
    text = out.read_text(encoding="utf-8")
    assert "Shapes carry no sizes" not in text


def test_a_chosen_member_is_named_by_its_title_in_compute_and_the_blueprint(
    tmp_path: Path,
) -> None:
    for layout, extra in (("compute", []), ("blocks", ["--theme", "blueprint"])):
        out = tmp_path / f"{layout}.svg"
        argv = ["render", str(INSPECT), "-l", layout, *extra, "-o", str(out)]
        assert main(argv) == 0
        text = out.read_text(encoding="utf-8")
        assert "apply weights (extensive)" in text
        assert "apply · extensive" not in text and "2.1 CONTRACT" not in text
