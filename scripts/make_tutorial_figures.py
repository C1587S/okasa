"""Render every figure of the tutorial into ``docs/tutorial/figures/``.

Run it from anywhere: ``python scripts/make_tutorial_figures.py``. Every figure
is made from a spec of the tutorial folder, with the theme ``paper``, and is
byte-stable. ``--check`` writes nothing and exits 1 when a figure is stale or
missing. ``--root`` renders from another copy of the tutorial folder.

To add a figure, add a line to ``FIGURES`` in the chapter that makes it.
"""

from __future__ import annotations

import argparse
import contextlib
import io
import os
import shutil
import sys
import tempfile
import warnings
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
TUTORIAL = ROOT / "docs" / "tutorial"

#: Every chapter figure: the file name, then the arguments of ``okasa``. The output is added.
#: Commands run in the tutorial folder, so a spec path is as the page writes it.
FIGURES: dict[str, list[str]] = {
    # Chapter 1. The lanes of one contraction.
    "ch1-lanes.svg": ["render", "monthly.yaml", "--layout", "lanes", "--theme", "paper"],
    # Chapter 2. Seven arrays on toy numbers.
    "ch2-worked.svg": ["render", "towns.worked.yaml", "--theme", "paper", "--width", "700"],
    # Chapter 3. Two squares, two orders.
    "ch3-worked.svg": ["render", "order.worked.yaml", "--theme", "paper", "--width", "700"],
    # Chapter 4. The sankey of what does not arrive. At 750 px the text is as large as on the page.
    "ch4-sankey.svg": [
        "render",
        "stations.yaml",
        "--layout",
        "sankey",
        "--theme",
        "paper",
        "--width",
        "750",
    ],
    # Chapter 5. The sequence diagram of the run: ch5-sequence.svg. See RUN_FIGURES.
    # Chapter 6. The PROV graph: ch6-prov.svg, from result.zarr. See RUN_FIGURES.
    # Chapter 7. The lanes of a plan with a gap.
    "ch7-lanes.svg": ["render", "unknown.yaml", "--layout", "lanes", "--theme", "paper"],
}

#: Figures that need the files chapter 5 makes. They run in a temporary copy where
#: chapter 5 has run, so the real folder never holds `result.zarr` or `scratch/parts/`.
RUN_FIGURES: dict[str, list[str]] = {
    "ch5-sequence.svg": [
        *["render", "result.zarr", "--layout", "slurm-sequence", "--theme", "paper"],
        *["--width", "750"],
    ],
    "ch6-prov.svg": [
        *["render", "result.zarr", "--layout", "prov", "--theme", "paper", "--width", "750"],
    ],
}

#: The one read time of every annotate, so the figure is byte-stable. The pages leave it out.
#: `--set slurm.read_at=...` does not reach a retry, so the clock of the reader is fixed instead.
READ_AT = "2026-01-12T09:20:00+00:00"

#: The annotate commands of chapter 5, as the page shows them.
ANNOTATES: list[list[str]] = [
    ["--slurm", "7601001", "--step", "monthly_mean"],
    ["--slurm", "7601013", "--step", "monthly_mean", "--retry"],
    ["--slurm", "7601014", "--step", "combine"],
]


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


def run_chapter5(root: Path, work: Path) -> None:
    """Copy the tutorial folder to ``work`` and run chapter 5 there. Run from ``work``."""
    import runpy

    from okasa.cli import main as okasa

    argv0 = sys.argv

    ignore = shutil.ignore_patterns("__pycache__", "result.zarr", "parts", "*.svg")
    shutil.copytree(root, work, ignore=ignore)
    os.chdir(work)
    sink = io.StringIO()
    with contextlib.redirect_stdout(sink), contextlib.redirect_stderr(sink):
        for script, args in [("month.py", [str(m) for m in range(1, 13)]), ("combine.py", [])]:
            sys.argv = [script, *args]
            runpy.run_path(script, run_name="__main__")
        for extra in ANNOTATES:
            argv = ["annotate", "result.zarr", "--slurm-file", "slurm.synthetic.sacct", *extra]
            with mock.patch("okasa.provenance.slurm.read_time", lambda now=None: READ_AT):
                code = okasa(argv)
            if code != 0:
                raise SystemExit(f"okasa {' '.join(argv)} failed:\n{sink.getvalue()}")
    sys.argv = argv0


def make_run_figures(root: Path, check: bool, changed: list[str]) -> None:
    """Render ``RUN_FIGURES`` from a copy where chapter 5 has run."""
    with tempfile.TemporaryDirectory() as scratch:
        work = Path(scratch) / "tutorial"
        here = Path.cwd()
        run_chapter5(root, work)
        for name, argv in RUN_FIGURES.items():
            target = Path(scratch) / name
            render(argv, target)
            new = target.read_bytes()
            path = root / "figures" / name
            if path.exists() and path.read_bytes() == new:
                continue
            changed.append(name)
            if not check:
                path.parent.mkdir(exist_ok=True)
                path.write_bytes(new)
        os.chdir(here)


def make(root: Path, check: bool) -> list[str]:
    """Render every figure under ``root``. Return the names that are stale or were changed."""
    out = root / "figures"
    changed: list[str] = []
    here = Path.cwd()
    os.chdir(root)
    try:
        with tempfile.TemporaryDirectory() as scratch:
            for name, argv in FIGURES.items():
                target = Path(scratch) / name
                render(argv, target)
                new = target.read_bytes()
                path = out / name
                if path.exists() and path.read_bytes() == new:
                    continue
                changed.append(name)
                if not check:
                    out.mkdir(exist_ok=True)
                    path.write_bytes(new)
            make_run_figures(root, check, changed)
    finally:
        os.chdir(here)
    return changed


def main(argv: list[str] | None = None) -> int:
    """Run the script. Return 0, or 1 under ``--check`` when a figure is stale."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="write nothing, exit 1 if stale")
    parser.add_argument("--root", type=Path, default=TUTORIAL, help="the tutorial folder")
    args = parser.parse_args(argv)
    sys.path.insert(0, str(ROOT / "src"))
    stale = make(args.root.resolve(), args.check)
    for name in stale:
        print(("stale: " if args.check else "wrote: ") + name)
    if not stale:
        print("up to date")
    return 1 if (args.check and stale) else 0


if __name__ == "__main__":
    raise SystemExit(main())
