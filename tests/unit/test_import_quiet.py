"""Importing okasa is quiet: no warning, no rich, no cli."""

from __future__ import annotations

import subprocess
import sys

import pytest

from tests.unit.test_public_api import NEEDS_EXTRA, PUBLIC


def _run(code: str, *flags: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, *flags, "-c", code], capture_output=True, text=True, check=False
    )


def test_import_okasa_emits_no_warning() -> None:
    result = _run("import okasa", "-W", "error")
    assert result.returncode == 0, result.stderr


def test_import_okasa_does_not_import_rich() -> None:
    code = "import okasa, sys; assert 'rich' not in sys.modules and 'okasa.cli' not in sys.modules"
    result = _run(code)
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("module", sorted(PUBLIC))
def test_public_modules_import_quietly(module: str) -> None:
    result = _run(f"import {module}", "-W", "error")
    if result.returncode and module in NEEDS_EXTRA and "ImportError" in result.stderr:
        pytest.skip(f"{module} needs its extra")
    assert result.returncode == 0, result.stderr
