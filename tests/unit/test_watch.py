"""Tests of ``--watch``: the loop, the status line and the files it watches."""

from __future__ import annotations

import argparse
import io
from datetime import datetime
from pathlib import Path

import pytest

from okasa.cli import main
from okasa.watch import signature, status_line, watch, watched_paths

ROOT = Path(__file__).resolve().parents[2]
WHEN = datetime(2026, 11, 29, 14, 2, 31)


def test_status_lines_follow_the_design() -> None:
    paths = [Path("a/config.toml"), Path("spec.yaml")]
    assert status_line(paths, when=WHEN) == (
        "watching config.toml, spec.yaml · redrawn 14:02:31 · Ctrl-C stops"
    )
    assert status_line(paths[:1], when=WHEN, output="out/figure.svg") == (
        "watching config.toml · wrote figure.svg 14:02:31 · Ctrl-C stops"
    )
    assert status_line(paths[:1], when=WHEN, error="bad\n  key") == (
        "watching config.toml · error 14:02:31: bad key · last good view above"
    )


def test_watched_paths_take_target_call_and_binds() -> None:
    args = argparse.Namespace(
        target="run.yaml", call="call.yaml", bind=["leaves=x.nc", "w=x.nc"], output=None
    )
    assert watched_paths(args) == [Path("run.yaml"), Path("call.yaml"), Path("x.nc")]


def test_signature_sees_a_change_and_a_missing_file(tmp_path: Path) -> None:
    f = tmp_path / "spec.yaml"
    f.write_text("a")
    first = signature([f, tmp_path / "gone"])
    assert first[1] is None
    f.write_text("ab")
    assert signature([f, tmp_path / "gone"]) != first


def test_the_loop_redraws_on_change_and_reports_errors(tmp_path: Path) -> None:
    f = tmp_path / "spec.yaml"
    f.write_text("one")
    calls: list[str] = []

    def run(args: argparse.Namespace) -> int:
        text = f.read_text()
        calls.append(text)
        if text == "bad":
            raise ValueError("spec is broken")
        return 0

    edits = iter(["two", "bad", None])

    def sleep(_: float) -> None:
        edit = next(edits)
        if edit is not None:
            f.write_text(edit)

    status = io.StringIO()
    code = watch(
        argparse.Namespace(spec=str(f), output=None),
        run,
        status=status,
        screen=io.StringIO(),
        cycles=3,
        sleep=sleep,
        now=lambda: WHEN,
    )
    assert calls == ["one", "two", "bad"]
    lines = status.getvalue().splitlines()
    assert lines[0].endswith("redrawn 14:02:31 · Ctrl-C stops")
    assert "error 14:02:31: spec is broken" in lines[2]
    assert code == 2


def test_the_cli_takes_watch_on_render(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import okasa.watch as module

    seen: dict[str, object] = {}

    def fake(args: argparse.Namespace, run: object, **_: object) -> int:
        seen["spec"] = args.spec
        return 0

    monkeypatch.setattr(module, "watch", fake)
    out = tmp_path / "x.svg"
    spec = str(ROOT / "examples/quickstart/spec.yaml")
    assert main(["render", spec, "-o", str(out), "--watch"]) == 0
    assert seen["spec"] == spec
