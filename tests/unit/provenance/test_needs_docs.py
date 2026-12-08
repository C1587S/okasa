"""Each printed block of ``docs/needs.md`` is the real output of its command.

A block is found by the HTML comment before it: ``<!-- needs-output: needs ARGS -->``.
The commands run in a copy of the tutorial folder, after the two scripts of chapter 5
wrote ``result.zarr``.
"""

from __future__ import annotations

import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from okasa.cli import main

ROOT = Path(__file__).resolve().parents[3]
TUTORIAL = ROOT / "docs" / "tutorial"
PAGE = ROOT / "docs" / "needs.md"
BLOCK = re.compile(r"<!-- needs-output: (.+?) -->\s*\n\n?```text\n(.*?)```", re.DOTALL)
BLOCKS = BLOCK.findall(PAGE.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def folder(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A copy of the tutorial where chapter 5 has run, so ``result.zarr`` exists."""
    target = tmp_path_factory.mktemp("needs") / "tutorial"
    ignore = shutil.ignore_patterns("__pycache__", "result.zarr", "parts")
    shutil.copytree(TUTORIAL, target, ignore=ignore)
    months = [str(n) for n in range(1, 13)]
    for command in (["month.py", *months], ["combine.py"]):
        subprocess.run([sys.executable, *command], cwd=target, check=True, capture_output=True)
    return target


def test_the_page_has_its_blocks() -> None:
    assert len(BLOCKS) >= 3


@pytest.mark.parametrize(("command", "printed"), BLOCKS, ids=[b[0][:60] for b in BLOCKS])
def test_a_block_is_the_output_of_its_command(
    command: str,
    printed: str,
    folder: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(folder)
    monkeypatch.delenv("OKASA_SITES", raising=False)
    main(shlex.split(command))
    assert capsys.readouterr().out == printed
    assert "/Users" not in printed and "/private" not in printed
