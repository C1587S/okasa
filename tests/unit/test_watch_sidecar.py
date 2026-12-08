"""The sidecar file that a watched page polls (``okasa ... --watch`` with an HTML output)."""

from __future__ import annotations

import argparse
import io
import json
from datetime import datetime
from pathlib import Path

from okasa.watch import sidecar_path, watch, write_sidecar

WHEN = datetime(2026, 11, 29, 14, 2, 31)
PREFIX = "window.__okasaWatch="


def read(path: Path) -> dict[str, object]:
    text = path.read_text(encoding="utf-8")
    assert text.startswith(PREFIX) and text.endswith(";\n")
    data = json.loads(text.removeprefix(PREFIX).removesuffix(";\n"))
    assert isinstance(data, dict)
    return data


def test_the_sidecar_sits_beside_the_page_and_holds_no_markup(tmp_path: Path) -> None:
    page = tmp_path / "fig.html"
    assert sidecar_path(page) == tmp_path / "fig.html.watch.js"
    path = write_sidecar(page, "watching a<b> · redrawn 14:02:31", stamp=3, error=False)
    assert "<" not in path.read_text(encoding="utf-8")
    assert read(path) == {"stamp": 3, "line": "watching a<b> · redrawn 14:02:31", "error": False}


def test_the_stamp_counts_good_writes_and_an_error_keeps_it(tmp_path: Path) -> None:
    spec = tmp_path / "spec.yaml"
    spec.write_text("one")
    page = tmp_path / "fig.html"
    edits = iter(["two", "bad", "three"])
    seen: list[dict[str, object]] = []

    def run(args: argparse.Namespace) -> int:
        text = spec.read_text()
        if text == "bad":
            raise ValueError("spec is broken")
        page.write_text(text)
        return 0

    def sleep(_: float) -> None:
        seen.append(read(sidecar_path(page)))
        spec.write_text(next(edits))

    watch(
        argparse.Namespace(spec=str(spec), output=str(page)),
        run,
        status=io.StringIO(),
        screen=io.StringIO(),
        cycles=3,
        sleep=sleep,
        now=lambda: WHEN,
    )
    seen.append(read(sidecar_path(page)))
    assert [s["stamp"] for s in seen] == [1, 2, 2, 3]
    assert [s["error"] for s in seen] == [False, False, True, False]
    assert "error 14:02:31: spec is broken" in str(seen[2]["line"])


def test_a_text_output_gets_no_sidecar(tmp_path: Path) -> None:
    spec = tmp_path / "spec.yaml"
    spec.write_text("x")
    watch(
        argparse.Namespace(spec=str(spec), output=str(tmp_path / "figure.svg")),
        lambda args: 0,
        status=io.StringIO(),
        screen=io.StringIO(),
        cycles=0,
        now=lambda: WHEN,
    )
    assert not list(tmp_path.glob("*.watch.js"))
