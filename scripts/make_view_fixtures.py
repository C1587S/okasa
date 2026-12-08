"""Write the view payload fixtures of the toy specs in payload version 0.2, in concept mode.

The frontend reads them in its tests. A Python test checks that the committed
files are current. Run ``uv run python scripts/make_view_fixtures.py`` after a
change of the payload builder. All content is synthetic.
"""

from __future__ import annotations

import json
from pathlib import Path

import okasa as dt
from okasa.view import build_view
from okasa.view.html import payload_02

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "tests" / "fixtures" / "view"

#: Fixture file name to the folder of its spec and the spec file. Toy inputs only.
EXAMPLES = {
    "quickstart.payload.json": ("examples/quickstart", "spec.yaml"),
    "towns.payload.json": ("docs/tutorial", "towns.yaml"),
    "slurm_followup.payload.json": ("examples/slurm_followup", "spec.yaml"),
    "slurm_stages.payload.json": ("tests/fixtures/view", "slurm_stages.synthetic.yaml"),
}


def render(example: tuple[str, str]) -> str:
    """Return the payload of one example as JSON text."""
    folder, name = example
    doc = dt.load(ROOT / folder / name)
    runs = ROOT / folder / "runs.json"
    if isinstance(doc, dt.Flow) and runs.exists():
        doc.bind_runs(runs)  # run records give document badges, node badges and a runs section
    payload = payload_02(build_view(doc.model("concept")))  # these fixtures stay in version 0.2
    return json.dumps(payload, indent=1, ensure_ascii=False) + "\n"


def fixtures() -> dict[str, str]:
    """Return every fixture as file name and text."""
    return {name: render(example) for name, example in EXAMPLES.items()}


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for name, text in fixtures().items():
        (OUT / name).write_text(text, encoding="utf-8")
        print(f"wrote {name} ({len(text.encode('utf-8')):,} bytes)")


if __name__ == "__main__":
    main()
