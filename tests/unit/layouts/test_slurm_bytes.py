"""The two Slurm figures have equal bytes under any string hash seed."""

from __future__ import annotations

import hashlib
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
CODE = (
    "import sys; from okasa.cli import main; "
    "sys.exit(main(['render', sys.argv[1], '--layout', sys.argv[2], '--theme', 'print', "
    "'--detail', 'full', '-o', sys.argv[3]] + sys.argv[4:]))"
)
CASES = [
    ("tests/fixtures/flows/surge_array.synthetic/plan.run.synthetic.json", []),
    (
        "tests/fixtures/flows/surge_array.synthetic/spec.yaml",
        ["--runs", "tests/fixtures/flows/surge_array.synthetic/runs_failed.json"],
    ),
    ("examples/slurm_followup/plan.run.synthetic.json", []),
]


def _digest(tmp_path: Path, seed: str, source: str, layout: str, extra: list[str]) -> str:
    out = tmp_path / f"{layout}-{seed}.svg"
    env = {**os.environ, "PYTHONHASHSEED": seed}
    done = subprocess.run(
        [sys.executable, "-c", CODE, source, layout, str(out), *extra],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert out.exists(), done.stderr
    return hashlib.sha256(out.read_bytes()).hexdigest()


@pytest.mark.parametrize("layout", ["slurm-sequence", "slurm-states"])
@pytest.mark.parametrize(("source", "extra"), CASES)
def test_the_figure_does_not_depend_on_the_hash_seed(
    tmp_path: Path, layout: str, source: str, extra: list[str]
) -> None:
    digests = {_digest(tmp_path, seed, source, layout, extra) for seed in ("1", "7", "4242")}
    assert len(digests) == 1
