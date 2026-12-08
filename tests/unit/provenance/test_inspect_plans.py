"""The committed inspect-mode plans of the examples are current and hold no absolute path."""

from __future__ import annotations

import importlib.util
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def _script() -> object:
    spec = importlib.util.spec_from_file_location(
        "make_inspect_plans", ROOT / "scripts" / "make_inspect_plans.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_committed_inspect_plans_are_current() -> None:
    """Regenerate with: uv run python scripts/make_inspect_plans.py"""
    for path, text in _script().plans().items():  # type: ignore[attr-defined]
        assert path.read_text(encoding="utf-8") == text, path.name
        data = json.loads(text)
        assert data["mode"] == "inspect"
        assert any(o.get("bytes") for s in data["steps"] for o in s["outputs"])
        assert not re.search(r'"(/Users|/private|/tmp|/home|/Volumes|/var)/|"[A-Za-z]:\\\\', text)
