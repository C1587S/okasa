"""Shared test helpers for the cil_regionalization plans. All content is synthetic."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
RATIO = (
    ROOT
    / "tests"
    / "fixtures"
    / "adapters"
    / "cil_regionalization"
    / "config.ratio_joined.synthetic.toml"
)


def ratio_with_a_step(tmp_path: Path) -> Path:
    """The ratio config with a per-cell step: the join is then used by more than D, and the
    plan keeps its gap. A join that is only the denominator is drawn and has no gap."""
    config = tmp_path / "ratio_step.toml"
    text = RATIO.read_text(encoding="utf-8")
    config.write_text(text + '\n[[step]]\nop = "multiply"\nat = "source"\nconstant = 2.0\n')
    return config
