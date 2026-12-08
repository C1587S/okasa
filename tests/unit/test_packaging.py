"""The source distribution and the wheel hold the project, its notices and nothing beside it."""

from __future__ import annotations

import shutil
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path, PurePosixPath

import pytest

if sys.version_info >= (3, 11):
    import tomllib
else:  # pragma: no cover
    import tomli as tomllib

ROOT = Path(__file__).resolve().parents[2]

#: Path parts that must never be packed, at any depth.
PRIVATE_PARTS = {
    ".agent",
    ".claude",
    "_review",
    "CLAUDE.md",
    "REVIEW.md",
    "node_modules",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    ".hypothesis",
    ".ipynb_checkpoints",
    ".DS_Store",
    ".venv",
    ".git",
}
#: Top-level folders of build output that must never be packed.
PRIVATE_TOP = {"site", "dist"}
#: The viewer bundle is the only file allowed above the size limit.
BUNDLE = "okasa/_static/viewer/viewer.js"
SIZE_LIMIT = 2 * 1024 * 1024
NOTICES = ("LICENSE", "NOTICE", "THIRD_PARTY_NOTICES.md")
VIEWER = ("viewer.js", "viewer.css", "manifest.json", "THIRD_PARTY_LICENSES.txt")


def test_sdist_patterns_are_anchored_at_the_root() -> None:
    """An unanchored ``src`` once pulled every ``src`` folder of other trees into the archive."""
    config = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    sdist = config["tool"]["hatch"]["build"]["targets"]["sdist"]
    assert all(pattern.startswith("/") for pattern in sdist["include"]), sdist["include"]
    for private in ("/.claude", "/.agent", "/_review", "/REVIEW.md", "/CLAUDE.md"):
        assert private in sdist["exclude"], f"{private} must never be packaged"
    for name in NOTICES:
        assert f"/{name}" in sdist["include"], f"{name} must be in the sdist"


def test_licence_metadata() -> None:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    assert project["license"].startswith("Apache-2.0")
    for name in NOTICES:
        assert name in project["license-files"]
        assert (ROOT / name).is_file(), f"{name} is missing at the root"
    assert not [c for c in project["classifiers"] if c.startswith("License ::")], "PEP 639"


def uv_build(source: Path, out: Path, *args: str) -> None:
    """Build offline, or skip when uv or the cached build backend is not available."""
    uv = shutil.which("uv")
    if uv is None:
        pytest.skip("uv is not on PATH")
    done = subprocess.run(
        [uv, "build", "--offline", "--out-dir", str(out), *args, str(source)],
        capture_output=True,
        text=True,
        check=False,
    )
    if done.returncode != 0:
        log = done.stdout + done.stderr
        if any(word in log.lower() for word in ("offline", "network", "cache", "download")):
            pytest.skip(f"uv cannot build offline here: {log.strip().splitlines()[-1]}")
        raise AssertionError(log)


def sdist_members(path: Path) -> dict[str, int]:
    """Paths inside the sdist, without its top folder, and their sizes."""
    with tarfile.open(path) as archive:
        return {
            str(PurePosixPath(*PurePosixPath(m.name).parts[1:])): m.size
            for m in archive.getmembers()
            if m.isfile()
        }


def wheel_members(path: Path) -> dict[str, int]:
    with zipfile.ZipFile(path) as archive:
        return {i.filename: i.file_size for i in archive.infolist() if not i.is_dir()}


def private_paths(names: dict[str, int]) -> list[str]:
    bad = []
    for name in names:
        parts = PurePosixPath(name).parts
        if PRIVATE_PARTS & set(parts) or parts[0] in PRIVATE_TOP or name.endswith(".pyc"):
            bad.append(name)
    return sorted(bad)


def large_files(names: dict[str, int]) -> list[str]:
    return sorted(n for n, size in names.items() if size > SIZE_LIMIT and not n.endswith(BUNDLE))


@pytest.fixture(scope="module")
def built(tmp_path_factory: pytest.TempPathFactory) -> tuple[dict[str, int], dict[str, int]]:
    """Build the sdist, then the wheel from it, as a release does."""
    out = tmp_path_factory.mktemp("dist")
    uv_build(ROOT, out)
    sdists, wheels = sorted(out.glob("*.tar.gz")), sorted(out.glob("*.whl"))
    assert len(sdists) == 1 and len(wheels) == 1, sorted(p.name for p in out.iterdir())
    return sdist_members(sdists[0]), wheel_members(wheels[0])


@pytest.mark.slow
def test_sdist_holds_the_notices_and_the_bundle_and_nothing_private(
    built: tuple[dict[str, int], dict[str, int]],
) -> None:
    sdist, _ = built
    for name in (*NOTICES, *(f"src/okasa/_static/viewer/{f}" for f in VIEWER)):
        assert name in sdist, f"{name} is missing from the sdist"
    assert private_paths(sdist) == []
    assert large_files(sdist) == [], "files over 2 MB"


@pytest.mark.slow
def test_wheel_holds_the_notices_and_the_bundle_and_nothing_private(
    built: tuple[dict[str, int], dict[str, int]],
) -> None:
    _, wheel = built
    for name in VIEWER:
        assert f"okasa/_static/viewer/{name}" in wheel, f"{name} is missing from the wheel"
    licences = {n.split(".dist-info/licenses/", 1)[1] for n in wheel if ".dist-info/licenses/" in n}
    for name in NOTICES:
        assert name in licences, f"{name} is missing from .dist-info/licenses/"
    assert private_paths(wheel) == []
    assert large_files(wheel) == [], "files over 2 MB"
    assert all(n.startswith(("okasa/", "okasa-")) for n in wheel), "only the package ships"


@pytest.mark.slow
def test_untracked_private_files_never_reach_the_sdist(tmp_path: Path) -> None:
    """A copy of the project without .gitignore, with private files planted at every depth."""
    project = tmp_path / "project"
    for name in ("pyproject.toml", "README.md", *NOTICES):
        (project / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / name, project / name)
    package = project / "src" / "okasa"
    for name in ("__init__.py", "_static/viewer/THIRD_PARTY_LICENSES.txt", "math/data/OFL.txt"):
        (package / name).parent.mkdir(parents=True, exist_ok=True)
        (package / name).write_text("synthetic\n", encoding="utf-8")
    planted = [
        ".agent/plan.md",
        ".claude/settings.local.json",
        "_review/notes.md",
        "CLAUDE.md",
        "REVIEW.md",
        "site/index.html",
        "dist/old.tar.gz",
        "docs/.agent/x.md",
        "docs/REVIEW.md",
        "src/okasa/CLAUDE.md",
        "src/okasa/_review/x.md",
        "src/okasa/__pycache__/x.cpython-312.pyc",
        "src/okasa/x.pyc",
        "frontend/node_modules/x/index.js",
        "tests/.pytest_cache/v/x",
        "examples/.DS_Store",
    ]
    for name in planted:
        (project / name).parent.mkdir(parents=True, exist_ok=True)
        (project / name).write_text("private, synthetic\n", encoding="utf-8")
    out = tmp_path / "dist"
    uv_build(project, out, "--sdist")
    (sdist,) = out.glob("*.tar.gz")
    names = sdist_members(sdist)
    assert private_paths(names) == []
    assert not [n for n in planted if n in names]
    assert "src/okasa/__init__.py" in names and "LICENSE" in names
