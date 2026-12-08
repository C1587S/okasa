"""Shared fixtures of the icon tests. Every pack and icon here is synthetic."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import yaml

from okasa.icons import registry

ROOT = Path(__file__).resolve().parents[3]
STORMS = ROOT / "examples" / "icon_pack_storms"
ATTACKS = ROOT / "tests" / "fixtures" / "icons" / "attacks"
PACKS = ROOT / "src" / "okasa" / "icons" / "packs"

ROOT_TAG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
    'stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round">'
)


def icon_svg(body: str, title: str = "synthetic icon", root: str = ROOT_TAG) -> str:
    """Return the text of an icon file with a title and a body."""
    return f"{root}\n  <title>{title}</title>\n  {body}\n</svg>\n"


BOX = icon_svg('<rect x="3.75" y="3.75" width="16.5" height="16.5"/>', "synthetic box")
RING = icon_svg('<circle cx="11.25" cy="11.25" r="6"/>', "synthetic ring")


def write_pack(
    folder: Path,
    icons: dict[str, str] | None = None,
    *,
    listed: dict[str, Any] | None = None,
    **fields: Any,
) -> Path:
    """Write a synthetic pack folder: ``pack.yaml`` and one file per icon.

    ``icons`` maps an id to its SVG text. ``listed`` replaces the ``icons``
    entry of ``pack.yaml``. Other fields go into ``pack.yaml`` as they are.
    """
    icons = {"box": BOX, "ring": RING} if icons is None else icons
    folder.mkdir(parents=True, exist_ok=True)
    manifest: dict[str, Any] = {
        "format": 1,
        "id": "synthetic",
        "name": "Synthetic test icons",
        "license": "Synthetic test data.",
        "icons": listed if listed is not None else {name: {} for name in icons},
        **fields,
    }
    (folder / "pack.yaml").write_text(yaml.safe_dump(manifest, sort_keys=False), "utf-8")
    for name, text in icons.items():
        (folder / f"{name}.svg").write_text(text, encoding="utf-8")
    return folder


@pytest.fixture(autouse=True)
def isolated_registry() -> Iterator[None]:
    """Forget packs loaded by a test, so tests stay independent."""
    loaded = dict(registry._loaded)
    entries = registry._entries
    yield
    registry._loaded.clear()
    registry._loaded.update(loaded)
    registry._entries = entries
