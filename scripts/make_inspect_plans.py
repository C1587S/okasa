"""Write the inspect-mode plans of the two adapter fixtures, from synthetic files.

Run it from anywhere: ``python scripts/make_inspect_plans.py``. It writes the
synthetic demo of each fixture into a temporary folder (zero-filled files of
the documented sizes), reads it in inspect mode, and writes

- ``tests/fixtures/adapters/cil_regionalization/plan.inspect.synthetic.json``
- ``tests/fixtures/adapters/dscim/plan.inspect.synthetic.json``

The plans hold relative paths only and a fixed run time, so the output is the
same on every run. The gallery binds them to draw sizes in bytes, for example
in the ``sankey`` layout, without writing the files at build time. ``--check``
writes nothing and exits 1 when a plan is out of date.
"""

from __future__ import annotations

import argparse
import contextlib
import os
import sys
import tempfile
from collections.abc import Iterator
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures" / "adapters"
RUN_TIME = "2026-11-29T00:00:00Z"
CASES = {
    "cil_regionalization": ("cil_regionalization", "config.synthetic.toml"),
    "dscim": ("dscim", "run.synthetic.yaml"),
}


@contextlib.contextmanager
def _inside(folder: Path) -> Iterator[None]:
    here = Path.cwd()
    os.chdir(folder)
    try:
        yield
    finally:
        os.chdir(here)


def plans() -> dict[Path, str]:
    """Each output path with the JSON text it should hold."""
    from okasa.provenance import plan
    from okasa.provenance.demo import write_demo

    out: dict[Path, str] = {}
    for example, (adapter, config) in CASES.items():
        with tempfile.TemporaryDirectory() as tmp:
            demo = "dscim" if adapter == "dscim" else adapter
            path = write_demo(demo, Path(tmp) / "demo")
            with _inside(path.parent):
                document = plan(config, adapter=adapter, inspect=True, run_time=RUN_TIME)
        out[FIXTURES / example / "plan.inspect.synthetic.json"] = document.to_json()
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="write nothing, exit 1 if stale")
    args = parser.parse_args(argv)
    stale = 0
    for path, text in plans().items():
        current = path.read_text(encoding="utf-8") if path.exists() else None
        if current == text:
            continue
        stale += 1
        if args.check:
            print(f"stale: {path.relative_to(ROOT)}", file=sys.stderr)
        else:
            path.write_text(text, encoding="utf-8")
            print(f"wrote {path.relative_to(ROOT)} ({len(text):,} bytes)", file=sys.stderr)
    return 1 if args.check and stale else 0


if __name__ == "__main__":
    raise SystemExit(main())
