"""A pipe is never a terminal, even with FORCE_COLOR."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from okasa import __version__

ROOT = Path(__file__).resolve().parents[2]
PLAN = ROOT / "tests/fixtures/adapters/dscim/plan.inspect.synthetic.json"


def _run(*args: str) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "FORCE_COLOR": "1"}
    env.pop("NO_COLOR", None)
    return subprocess.run(
        [sys.executable, "-m", "okasa.cli", *args],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )


def test_version_through_a_pipe_is_one_plain_line() -> None:
    result = _run("--version")
    assert result.stdout == f"okasa {__version__}\n"
    assert "\x1b" not in result.stderr


def test_a_text_view_through_a_pipe_holds_no_ansi_codes() -> None:
    result = _run("show", str(PLAN), "--brief")
    assert result.returncode == 0, result.stderr
    assert "\x1b" not in result.stdout
