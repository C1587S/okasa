"""The command line and the committed payload fixtures of the example specs."""

from __future__ import annotations

import importlib.util
import json
import re
from pathlib import Path
from types import ModuleType

import pytest

from okasa.cli import main
from okasa.view import ViewPayload

from .conftest import ROOT, STAND_IN_JS
from .test_payload_v03 import BUDGET

SPEC = str(ROOT / "examples" / "quickstart" / "spec.yaml")
VARIANTS = str(ROOT / "docs" / "tutorial" / "orders.variants.yaml")
FIXTURES = ROOT / "tests" / "fixtures" / "view"


def test_html_flag_writes_the_interactive_page(
    stand_in_bundle: None, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["render", SPEC, "--html"]) == 0
    page = capsys.readouterr().out
    assert "data-okasa-viewer" in page and STAND_IN_JS in page and 'id="okasa-payload"' not in page


def test_html_output_path_selects_the_interactive_page(
    stand_in_bundle: None, tmp_path: Path
) -> None:
    target = tmp_path / "out" / "flow.HTML"
    assert main(["render", SPEC, "-o", str(target), "--theme", "dark", "--layout", "compute"]) == 0
    page = target.read_text(encoding="utf-8")
    match = re.search(r"data-okasa-payload>(.*?)</script>", page, re.S)
    assert match
    options = json.loads(match.group(1))["options"]
    face = options.get("face", options.get("face_style"))  # payload 0.3, or 0.2 for an old bundle
    assert (options["theme"], face, options["direction"]) == ("dark", "compact", "LR")


def test_variant_sets_render_interactively(stand_in_bundle: None, tmp_path: Path) -> None:
    target = tmp_path / "variants.html"
    assert main(["render", VARIANTS, "-o", str(target)]) == 0
    assert "data-okasa-viewer" in target.read_text(encoding="utf-8")


def test_runs_reach_the_interactive_page(
    stand_in_bundle: None, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = ROOT / "examples" / "slurm_followup"
    args = ["render", str(folder / "spec.yaml"), "--runs", str(folder / "runs.json"), "--html"]
    assert main(args) == 0
    match = re.search(r"data-okasa-payload>(.*?)</script>", capsys.readouterr().out, re.S)
    assert match
    nodes = {n["id"]: n for n in json.loads(match.group(1))["nodes"]}
    assert "runs" in [s["id"] for s in nodes["surge"]["sections"]]


def test_runs_need_a_flow(tmp_path: Path) -> None:
    folder = ROOT / "examples" / "slurm_followup"
    with pytest.raises(SystemExit, match="--runs needs a flow spec"):
        main(["render", VARIANTS, "--runs", str(folder / "runs.json"), "--html"])
    assert main(["render", str(folder / "spec.yaml"), "--runs", str(tmp_path / "no.json")]) == 2


def test_html_basic_writes_the_old_viewer(tmp_path: Path) -> None:
    target = tmp_path / "basic.html"
    assert main(["render", SPEC, "--html-basic", "-o", str(target)]) == 0  # needs no bundle
    page = target.read_text(encoding="utf-8")
    assert 'id="okasa-payload"' in page and "<svg" in page and "data-okasa-viewer" not in page


def test_missing_bundle_is_a_short_error(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from okasa.view.html import ViewerNotBuilt

    def fail() -> tuple[str, str]:
        raise ViewerNotBuilt("the interactive viewer is not built. Run `make frontend`")

    monkeypatch.setattr("okasa.view.html._load_bundle", fail)
    assert main(["render", SPEC, "--html"]) == 2
    assert "make frontend" in capsys.readouterr().err


def test_help_names_both_pages(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        main(["render", "--help"])
    out = capsys.readouterr().out
    assert "--html-basic" in out and "interactive" in out


# ------------------------------------------------------------------ fixtures

#: The v0.2 fixtures. They stay as a v0.2 build wrote them.
V02 = {
    "quickstart": "quickstart.payload.json",
    "towns": "towns.payload.json",
    "slurm_followup": "slurm_followup.payload.json",
    "slurm_stages": "slurm_stages.payload.json",
}


def fixtures03() -> ModuleType:
    path = ROOT / "tests" / "unit" / "view" / "fixtures03.py"
    spec = importlib.util.spec_from_file_location("fixtures03", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("example", sorted(V02))
def test_payload_02_for_the_old_bundle_is_the_v02_fixture(example: str) -> None:
    """The page of an 0.2 bundle gets exactly what a v0.2 build gave."""
    from okasa.view import build_view
    from okasa.view.html import payload_02

    doc = fixtures03().load_example(example)
    data = payload_02(build_view(doc.model("concept")))
    text = json.dumps(data, indent=1, ensure_ascii=False) + "\n"
    assert (FIXTURES / V02[example]).read_text(encoding="utf-8") == text


def test_committed_03_fixtures_are_current() -> None:
    """Regenerate with: uv run python tests/unit/view/fixtures03.py"""
    expected = fixtures03().fixtures()
    folder = ROOT / "tests" / "fixtures" / "view-0.3"
    assert set(expected) == {p.name for p in folder.glob("*.payload.json")}
    for name, text in expected.items():
        assert (folder / name).read_text(encoding="utf-8") == text, name


def test_committed_fixtures_validate_and_print_their_size(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """No fixture exceeds the page budget. A toy flow in one theme is far below it."""
    for path in sorted((ROOT / "tests" / "fixtures" / "view-0.3").glob("*.payload.json")):
        text = path.read_text(encoding="utf-8")
        data = json.loads(text)
        assert ViewPayload.model_validate(data).model_dump(mode="json") == data
        compact = len(json.dumps(data, separators=(",", ":"), ensure_ascii=False).encode())
        with capsys.disabled():
            print(f"view-0.3/{path.name}: {len(text.encode()):,} bytes, {compact:,} compact")
        assert text.endswith("}\n") and compact <= BUDGET
    for path in sorted(FIXTURES.glob("*.payload.json")):
        assert json.loads(path.read_text(encoding="utf-8"))["payload_version"] == "0.2"
