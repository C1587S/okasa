"""Every output format through the command line and the Python API."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import okasa as dt
from okasa.cli import FORMATS, main

ROOT = Path(__file__).resolve().parents[2]
SPEC = str(ROOT / "examples" / "quickstart" / "spec.yaml")
SLURM = ROOT / "tests" / "fixtures" / "flows" / "surge_array.synthetic"

pytest.importorskip("resvg_py", reason="needs the export extra")
pytest.importorskip("typst", reason="needs the export extra")


def _starts(path: Path) -> bytes:
    return path.read_bytes()[:16]


@pytest.mark.parametrize(
    ("name", "head"),
    [
        ("out.svg", b"<svg"),
        ("out.html", b"<!doctype html>"),
        ("out.png", b"\x89PNG"),
        ("out.pdf", b"%PDF-"),
        ("out.excalidraw", b"{"),
        ("out.mmd", b"---\ntitle:"),
        ("out.mermaid", b"---\ntitle:"),
        ("out.dot", b"// Exported by"),
        ("out.gv", b"// Exported by"),
    ],
)
def test_the_output_suffix_selects_the_format(tmp_path: Path, name: str, head: bytes) -> None:
    out = tmp_path / name
    assert main(["render", SPEC, "--layout", "graph", "-o", str(out)]) == 0
    assert _starts(out).startswith(head)


@pytest.mark.parametrize("kind", sorted(FORMATS))
def test_the_format_flag_wins_over_the_suffix(tmp_path: Path, kind: str) -> None:
    out = tmp_path / "figure.out"
    assert main(["render", SPEC, "--format", kind, "-o", str(out)]) == 0
    data = out.read_bytes()
    assert len(data) > 100
    expected = {
        "svg": b"<svg",
        "html": b"<!doctype html>",
        "html-basic": b"<!doctype html>",
        "png": b"\x89PNG",
        "pdf": b"%PDF-",
        "excalidraw": b"{",
        "mermaid": b"---",
        "dot": b"//",
    }[kind]
    assert data.startswith(expected)


def test_excalidraw_export_is_a_scene_with_bound_arrows(tmp_path: Path) -> None:
    out = tmp_path / "q.excalidraw"
    assert main(["render", SPEC, "--layout", "graph", "--style", "hand", "-o", str(out)]) == 0
    doc = json.loads(out.read_text(encoding="utf-8"))
    assert doc["type"] == "excalidraw" and doc["version"] == 2
    arrows = [e for e in doc["elements"] if e["type"] == "arrow"]
    assert arrows and all(a["startBinding"] and a["endBinding"] for a in arrows)
    assert {e["roughness"] for e in doc["elements"]} == {1}
    texts = {e["text"] for e in doc["elements"] if e["type"] == "text"}
    assert "simulations" in texts


def test_png_scale_flag(tmp_path: Path) -> None:
    small, large = tmp_path / "s.png", tmp_path / "l.png"
    assert main(["render", SPEC, "--scale", "1", "-o", str(small)]) == 0
    assert main(["render", SPEC, "--scale", "3", "-o", str(large)]) == 0
    assert len(large.read_bytes()) > len(small.read_bytes())


def test_mermaid_and_dot_take_the_direction_option(tmp_path: Path) -> None:
    out = tmp_path / "q.mmd"
    assert main(["render", SPEC, "-O", "direction=TB", "-o", str(out)]) == 0
    assert "flowchart TB" in out.read_text(encoding="utf-8")
    out = tmp_path / "q.dot"
    assert main(["render", SPEC, "-O", "direction=TB", "-o", str(out)]) == 0
    assert "rankdir=TB" in out.read_text(encoding="utf-8")


def test_glyph_library_command(tmp_path: Path) -> None:
    out = tmp_path / "okasa.excalidrawlib"
    assert main(["glyphs", "--excalidrawlib", str(out)]) == 0
    doc = json.loads(out.read_text(encoding="utf-8"))
    assert doc["type"] == "excalidrawlib" and doc["version"] == 2
    names = [item["name"] for item in doc["libraryItems"]]
    assert {"tensor", "job-array", "storage", "amr", "shape cylinder", "shape folder"} <= set(names)
    assert len(names) == len(set(names))
    ids = [e["id"] for item in doc["libraryItems"] for e in item["elements"]]
    assert len(ids) == len(set(ids))


def test_python_api_writes_every_format(tmp_path: Path) -> None:
    flow = dt.load(SLURM / "spec.yaml")
    assert isinstance(flow, dt.Flow)
    assert flow.to_png(tmp_path / "a.png", "graph", scale=1.0).startswith(b"\x89PNG")
    assert flow.to_pdf(tmp_path / "a.pdf", "lanes").startswith(b"%PDF-")
    scene = json.loads(flow.to_excalidraw(tmp_path / "a.excalidraw", "graph"))
    assert scene["type"] == "excalidraw"
    assert "afterok" in flow.to_mermaid(tmp_path / "a.mmd")
    assert "shape=box3d" in flow.to_dot(tmp_path / "a.dot")
    for name in ("a.png", "a.pdf", "a.excalidraw", "a.mmd", "a.dot"):
        assert (tmp_path / name).stat().st_size > 100
    assert flow.to_excalidraw(layout="graph") == flow.to_excalidraw(layout="graph")


def test_variant_sets_export_too(tmp_path: Path) -> None:
    spec = str(ROOT / "docs" / "tutorial" / "orders.variants.yaml")
    for name in ("v.png", "v.pdf", "v.excalidraw", "v.mmd", "v.dot"):
        out = tmp_path / name
        assert main(["render", spec, "-o", str(out)]) == 0
        assert out.stat().st_size > 100
