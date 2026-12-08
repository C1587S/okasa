"""Render the figure of each toy example into ``docs/examples/figures/``.

Run it from anywhere: ``python scripts/make_example_figures.py``. Each figure is
made in the folder of its example under ``examples/``, with the theme ``paper``,
and is byte-stable. ``--check`` writes nothing and exits 1 when a figure is stale
or missing.
"""

from __future__ import annotations

import argparse
import contextlib
import io
import os
import sys
import tempfile
import warnings
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
OUT = ROOT / "docs" / "examples" / "figures"

#: Each figure: the file name, the example folder, then the arguments of ``okasa``.
FIGURES: dict[str, tuple[str, list[str]]] = {
    "grid-regions.svg": (
        "grid_regions",
        ["render", "worked.yaml", "--theme", "paper", "--width", "700"],
    ),
    "household-survey.svg": (
        "household_survey",
        ["render", "worked.yaml", "--theme", "paper", "--width", "700"],
    ),
    "hospital-admissions.svg": (
        "hospital_admissions",
        ["render", "spec.yaml", "--layout", "lanes", "--theme", "paper", "--width", "700"],
    ),
}


def render(argv: list[str], target: Path) -> None:
    """Run ``okasa`` in process with the output set to ``target``. A warning is an error."""
    from okasa._experimental import ExperimentalWarning
    from okasa.cli import main

    sink = io.StringIO()
    with (
        warnings.catch_warnings(),
        contextlib.redirect_stdout(sink),
        contextlib.redirect_stderr(sink),
    ):
        warnings.simplefilter("error")
        warnings.simplefilter("ignore", ExperimentalWarning)  # the worked-example kind
        code = main([*argv, "-o", str(target)])
    if code != 0:
        raise SystemExit(f"okasa {' '.join(argv)} failed:\n{sink.getvalue()}")


def make(check: bool, examples: Path = EXAMPLES, out: Path = OUT) -> list[str]:
    """Render every figure. Return the names that are stale or were changed."""
    changed: list[str] = []
    here = Path.cwd()
    try:
        with tempfile.TemporaryDirectory() as scratch:
            for name, (folder, argv) in FIGURES.items():
                os.chdir(examples / folder)
                target = Path(scratch) / name
                render(argv, target)
                new = target.read_bytes()
                path = out / name
                if path.exists() and path.read_bytes() == new:
                    continue
                changed.append(name)
                if not check:
                    out.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(new)
    finally:
        os.chdir(here)
    return changed


def main(argv: list[str] | None = None) -> int:
    """Run the script. Return 0, or 1 under ``--check`` when a figure is stale."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="write nothing, exit 1 if stale")
    args = parser.parse_args(argv)
    sys.path.insert(0, str(ROOT / "src"))
    stale = make(args.check)
    for name in stale:
        print(("stale: " if args.check else "wrote: ") + name)
    if not stale:
        print("up to date")
    return 1 if (args.check and stale) else 0


if __name__ == "__main__":
    raise SystemExit(main())
