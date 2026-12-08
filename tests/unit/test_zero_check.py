"""The development name of the project appears nowhere: not in the tracked tree, not in a package.

The name is spelled here by code points, so this file does not hold it. A file that
must keep it goes in ``ALLOWED`` with a reason. None does today.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import tarfile
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
OLD = "".join(map(chr, (100, 97, 110, 116, 97)))
PATTERN = re.compile(OLD.encode(), re.IGNORECASE)

#: Tracked paths that may keep the old name, each with its reason. Empty by design.
ALLOWED: dict[str, str] = {}


def _tracked() -> list[str]:
    if not (ROOT / ".git").exists() or shutil.which("git") is None:
        pytest.skip("not a git checkout")
    done = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, check=True)
    return [p for p in done.stdout.decode().split("\0") if p]


def _hits(name: str, data: bytes) -> list[str]:
    found = []
    if PATTERN.search(name.encode()):
        found.append(f"{name}: in the path")
    for number, line in enumerate(data.splitlines(), start=1):
        if PATTERN.search(line):
            found.append(f"{name}:{number}")
    return found


def test_the_tracked_tree_holds_no_old_name() -> None:
    hits: list[str] = []
    for rel in _tracked():
        if rel in ALLOWED:
            continue
        path = ROOT / rel
        if path.is_file():
            hits += _hits(rel, path.read_bytes())
    assert not hits, f"{len(hits)} places hold the old name: {hits[:20]}"


def test_every_allowed_path_has_a_reason() -> None:
    assert all(reason.strip() for reason in ALLOWED.values())


@pytest.mark.slow
def test_the_built_wheel_and_sdist_hold_no_old_name(tmp_path: Path) -> None:
    if shutil.which("uv") is None:
        pytest.skip("uv is not installed")
    done = subprocess.run(
        ["uv", "build", "--out-dir", str(tmp_path), "--offline"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    if done.returncode != 0:
        pytest.skip(f"uv build did not run offline: {done.stderr[-300:]}")
    hits: list[str] = []
    for wheel in tmp_path.glob("*.whl"):
        with zipfile.ZipFile(wheel) as archive:
            for info in archive.infolist():
                hits += _hits(f"{wheel.name}/{info.filename}", archive.read(info))
    for sdist in tmp_path.glob("*.tar.gz"):
        with tarfile.open(sdist) as archive:
            for member in archive.getmembers():
                handle = archive.extractfile(member) if member.isfile() else None
                data = handle.read() if handle else b""
                hits += _hits(f"{sdist.name}/{member.name}", data)
    assert list(tmp_path.glob("*.whl")) and list(tmp_path.glob("*.tar.gz"))
    assert not hits, f"{len(hits)} places hold the old name: {hits[:20]}"
