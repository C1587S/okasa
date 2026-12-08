"""The publish folder: files, equal bytes, the page policy and the skipped PNG."""

from __future__ import annotations

import json
import re
import sys
from importlib import resources
from pathlib import Path
from typing import Any

import pytest

import okasa as dt
from okasa._chrome import favicon_link
from okasa.cli import main
from okasa.view.html import PUBLISH_FILES, page_payload, page_policy, publish_folder
from tests.unit.view.test_html import ALLOWED_URLS, urls_outside_payload

ROOT = Path(__file__).resolve().parents[2]
CIL = ROOT / "tests" / "fixtures" / "adapters" / "cil_regionalization"
BUNDLE = resources.files("okasa").joinpath("_static", "viewer")
PAYLOAD = re.compile(r'<script type="application/json" data-okasa-payload>(.*?)</script>', re.S)
MODULE = re.compile(r'<script type="module">(.*?)</script>', re.S)
POLICY = re.compile(r'<meta http-equiv="Content-Security-Policy" content="([^"]*)">')


def small_flow() -> dt.Flow:
    flow = dt.Flow("Publish (synthetic)", id="publish")
    a = flow.data("a", dims=["x", "y"])
    flow.op("f", [a], reduce="y", symbol="Σ", id="f")
    return flow


def needs_export() -> None:
    pytest.importorskip("resvg_py", reason="needs the export extra")


def no_export(monkeypatch: pytest.MonkeyPatch) -> None:
    """Act as if the export extra were not installed: importing resvg_py fails."""
    monkeypatch.setitem(sys.modules, "resvg_py", None)


def files_of(folder: Path) -> dict[str, bytes]:
    return {p.name: p.read_bytes() for p in sorted(folder.iterdir()) if p.is_file()}


def test_files(tmp_path: Path) -> None:
    needs_export()
    site = tmp_path / "site"
    (site / "img").mkdir(parents=True)
    (site / "notes.md").write_text("mine", encoding="utf-8")
    (site / "img" / "logo.txt").write_text("mine too", encoding="utf-8")
    (site / "index.html").write_text("old page", encoding="utf-8")
    written = small_flow().publish(site)
    assert [p.name for p in written] == list(PUBLISH_FILES)
    assert set(files_of(site)) == {*PUBLISH_FILES, "notes.md"}
    assert (site / "notes.md").read_text(encoding="utf-8") == "mine"
    assert (site / "img" / "logo.txt").read_text(encoding="utf-8") == "mine too"
    assert (site / "index.html").read_bytes().startswith(b"<!doctype html>")
    assert (site / ".nojekyll").read_bytes() == b""
    assert (site / "figure.png").read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
    first = files_of(site)
    small_flow().publish(site)
    assert files_of(site) == first, "equal input gives equal bytes"


def test_index_is_the_page_of_render_html(tmp_path: Path) -> None:
    needs_export()
    flow = small_flow()
    flow.publish(tmp_path, "graph", theme="schema", detail="minimal")
    page = (tmp_path / "index.html").read_text(encoding="utf-8")
    assert page == flow.to_html(None, "graph", theme="schema", detail="minimal")
    svg = (tmp_path / "figure.svg").read_text(encoding="utf-8")
    assert svg == flow.to_svg(None, "graph", theme="schema", detail="minimal")
    view = json.loads((tmp_path / "view.json").read_text(encoding="utf-8"))
    match = PAYLOAD.search(page)
    assert match and view == json.loads(match.group(1))
    expected = flow.view_payload("graph", figure=True, theme="schema", detail="minimal")
    assert view == page_payload(expected)


def test_cli_page_equals_render_html(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    needs_export()
    spec = str(ROOT / "examples" / "quickstart" / "spec.yaml")
    site = tmp_path / "site"
    common = ["--layout", "graph", "--theme", "math"]
    assert main(["export", spec, "--publish", str(site), *common]) == 0
    err = capsys.readouterr().err.splitlines()
    assert [line.split(" (")[0] for line in err if line.startswith("wrote ")] == [
        f"wrote {site / name}" for name in PUBLISH_FILES
    ]
    page = tmp_path / "page.html"
    assert main(["render", spec, "--html", "-o", str(page), *common]) == 0
    assert (site / "index.html").read_bytes() == page.read_bytes()


def test_index_policy(tmp_path: Path) -> None:
    needs_export()
    dt.load(ROOT / "examples" / "quickstart" / "spec.yaml").publish(tmp_path)
    page = (tmp_path / "index.html").read_text(encoding="utf-8")
    module = MODULE.search(page)
    policy = POLICY.search(page)
    assert module and policy and policy.group(1) == page_policy(module.group(1))
    for rule in ("default-src 'none'", "connect-src 'none'", "font-src 'none'", "img-src data:"):
        assert rule in policy.group(1)
    # The inline favicon is a data URI whose SVG names its namespace. It loads nothing.
    assert page.count(favicon_link()) == 1
    assert urls_outside_payload(page.replace(favicon_link(), "")) <= ALLOWED_URLS
    assert "view.json" not in page, "the page holds its payload inline and never reads view.json"
    assert not re.search(r"\bfetch\s*\(|XMLHttpRequest", page)


def test_licenses_present(tmp_path: Path) -> None:
    needs_export()
    small_flow().publish(tmp_path)
    text = (tmp_path / "THIRD_PARTY_LICENSES.txt").read_bytes()
    assert text == BUNDLE.joinpath("THIRD_PARTY_LICENSES.txt").read_bytes()
    for name in (b"react", b"@xyflow/react", b"elkjs", b"d3-force", b"EPL-2.0"):
        assert name in text


def test_png_skipped_without_extra(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    no_export(monkeypatch)
    (tmp_path / "figure.png").write_bytes(b"stale image")
    with pytest.warns(
        UserWarning, match=r'figure.png skipped: PNG export needs the "export" extra'
    ):
        written = small_flow().publish(tmp_path)
    assert [p.name for p in written] == [n for n in PUBLISH_FILES if n != "figure.png"]
    assert not (tmp_path / "figure.png").exists(), "a stale image would not match the page"


def test_cli_png_skipped_is_one_note_and_exit_0(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    no_export(monkeypatch)
    spec = str(ROOT / "examples" / "quickstart" / "spec.yaml")
    assert main(["export", spec, "--publish", str(tmp_path), "--link", "https://e.org/q/"]) == 0
    err = capsys.readouterr().err.splitlines()
    notes = [line for line in err if line.startswith("okasa: note: figure.png skipped")]
    assert len(notes) == 1 and 'needs the "export" extra' in notes[0]
    assert sum(line.startswith("wrote ") for line in err) == len(PUBLISH_FILES) - 1
    assert not (tmp_path / "figure.png").exists()


def test_png_of_the_folder_has_caption_and_link(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[str] = []

    def fake_png(svg: str, *, scale: float = 2.0) -> bytes:
        seen.append(svg)
        return b"\x89PNG fake"

    monkeypatch.setattr("okasa.backends.raster.svg_to_png", fake_png)
    small_flow().publish(tmp_path, caption="A caption", link="https://example.org/p/", scale=1.0)
    assert (tmp_path / "figure.png").read_bytes() == b"\x89PNG fake"
    assert len(seen) == 1
    assert ">A caption. Schematic.</text>" in seen[0]
    assert ">Interactive view: https://example.org/p/</text>" in seen[0]


def test_a_bad_link_writes_nothing(tmp_path: Path) -> None:
    site = tmp_path / "site"
    with pytest.raises(ValueError, match="link 'example.org' is not a web address"):
        small_flow().publish(site, link="example.org")
    assert not site.exists()
    assert (
        main(
            [
                "export",
                str(ROOT / "examples" / "quickstart" / "spec.yaml"),
                "--publish",
                str(site),
                "--link",
                "x",
            ]
        )
        == 2
    )
    assert not site.exists()


def test_a_file_is_not_a_folder(tmp_path: Path) -> None:
    target = tmp_path / "taken"
    target.write_text("x", encoding="utf-8")
    with pytest.raises(ValueError, match="is a file. Give the path of a folder"):
        publish_folder(target, small_flow().view_payload(), svg="<svg/>", png=None)


def test_a_variant_set_publishes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    no_export(monkeypatch)
    doc = dt.load(ROOT / "docs" / "tutorial" / "orders.variants.yaml")
    with pytest.warns(UserWarning, match="figure.png skipped"):
        doc.publish(tmp_path)
    view = json.loads((tmp_path / "view.json").read_text(encoding="utf-8"))
    assert view["kind"] == "variants"
    assert (tmp_path / "figure.svg").read_text(encoding="utf-8") == doc.to_svg()


def test_export_takes_the_options_of_render(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    no_export(monkeypatch)
    spec = ROOT / "tests" / "fixtures" / "flows" / "surge_array.synthetic" / "spec.yaml"
    runs = ROOT / "tests" / "fixtures" / "flows" / "surge_array.synthetic" / "runs.json"
    args = ["--layout", "timeline", "--runs", str(runs), "--width", "900", "--detail", "minimal"]
    assert main(["export", str(spec), "--publish", str(tmp_path), *args]) == 0
    flow = dt.load(spec)
    assert isinstance(flow, dt.Flow)
    flow.bind_runs(runs)
    expected = flow.to_svg(None, "timeline", width=900, detail="minimal")
    assert (tmp_path / "figure.svg").read_text(encoding="utf-8") == expected


def test_plan_publish(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    no_export(monkeypatch)
    config = str(CIL / "config.synthetic.toml")
    base = ["plan", config, "--adapter", "cil_regionalization"]
    assert main([*base, "--publish", str(tmp_path / "plan")]) == 0
    err = capsys.readouterr().err
    assert "okasa: plan: " in err and "figure.png skipped" in err
    assert (tmp_path / "plan" / "index.html").read_bytes().startswith(b"<!doctype html>")
    with pytest.raises(SystemExit, match="--publish writes a folder. Leave out -o"):
        main([*base, "--publish", str(tmp_path / "p2"), "-o", str(tmp_path / "x.html")])


def blocks(name: str) -> list[str]:
    text = (ROOT / "docs" / "export.md").read_text(encoding="utf-8")
    return re.findall(rf"<!-- example: {name} -->\s*\n```python\n(.*?)```", text, re.S)


def test_publish_example_of_the_docs_runs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    found = blocks("publish")
    assert len(found) == 1, "docs/export.md needs exactly one marked publish example"
    no_export(monkeypatch)
    code = found[0].replace('"monthly.yaml"', f'"{ROOT / "docs" / "tutorial" / "monthly.yaml"}"')
    monkeypatch.chdir(tmp_path)
    namespace: dict[str, Any] = {"__name__": "publish"}
    with pytest.warns(UserWarning, match="figure.png skipped"):
        exec(compile(code, "export.md", "exec"), namespace)
    assert (tmp_path / "site" / "index.html").exists()
