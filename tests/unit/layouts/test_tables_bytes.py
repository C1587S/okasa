"""The tables figure of the DSCIM plan has equal bytes under any string hash seed."""

from __future__ import annotations

import hashlib
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
CONFIG = "tests/fixtures/adapters/dscim/run.synthetic.yaml"
CODE = (
    "import sys; from okasa.cli import main; "
    "sys.exit(main(['plan', sys.argv[1], '--adapter', 'dscim', '--view', 'svg', "
    "'--theme', 'schema', '--detail', 'minimal', '-o', sys.argv[2]]))"
)


def _digest(tmp_path: Path, seed: str) -> str:
    out = tmp_path / f"plan-dscim-{seed}.svg"
    env = {**os.environ, "PYTHONHASHSEED": seed}
    done = subprocess.run(
        [sys.executable, "-c", CODE, CONFIG, str(out)],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert out.exists(), done.stderr
    return hashlib.sha256(out.read_bytes()).hexdigest()


def test_the_dscim_plan_figure_does_not_depend_on_the_hash_seed(tmp_path: Path) -> None:
    """A bus once listed its edges in the order of a set. Three seeds gave three files."""
    assert len({_digest(tmp_path, seed) for seed in ("1", "7", "4242")}) == 1
