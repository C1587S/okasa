"""Write the draft fixtures: ``<case>.manifest.json`` and ``<case>.dryrun.json``.

Run with ``uv run python -m tests.fixtures.cil_documents.draft.build``. A test fails when a
committed file differs from the output of this builder. The dry run of a case is its manifest
without the measurements, with ``document`` set to ``dry-run``. The cases of an unread version have
a manifest only.
"""

from __future__ import annotations

import sys
from pathlib import Path

from tests.fixtures.cil_documents.draft.cases import CASES, MANIFEST_ONLY

from okasa.adapters.contracts import (
    DRAFT,
    dump,
    load_contract,
    strip_measurements,
    validate,
)

FOLDER = Path(__file__).resolve().parent


def outputs() -> dict[str, str]:
    """The file name and text of every fixture."""
    contract = load_contract("cil_regionalization")
    manifest_schema = contract.manifest_schema(DRAFT)
    dryrun_schema = contract.dryrun_schema(DRAFT)
    files: dict[str, str] = {}
    for name, case in CASES.items():
        files[f"{name}.manifest.json"] = dump(case)
        if name in MANIFEST_ONLY:
            continue
        dryrun = strip_measurements(case, manifest_schema)
        for label, document, schema in (
            ("manifest", case, manifest_schema),
            ("dry run", dryrun, dryrun_schema),
        ):
            errors = validate(document, schema)
            if errors:
                raise SystemExit(f"{name} {label} fails its schema: {errors[0]} ({len(errors)})")
        files[f"{name}.dryrun.json"] = dump(dryrun)
    return files


def main() -> int:
    """Write every fixture and remove the stale ones."""
    files = outputs()
    for stale in FOLDER.glob("*.json"):
        if stale.name not in files:
            stale.unlink()
    for name, text in files.items():
        (FOLDER / name).write_text(text, encoding="utf-8")
    print(f"wrote {len(files)} files to {FOLDER.name}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
