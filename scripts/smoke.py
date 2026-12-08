"""Smoke test of the built wheel in a fresh environment.

Steps:

1. Find the wheel in ``dist/`` (build it first with ``uv build``).
2. Check that the wheel holds the theme files, the role map and the HTML viewer.
3. Create a fresh virtual environment in a temporary folder.
4. Install the wheel there with core dependencies only.
5. Import the package, render a figure to SVG and to HTML, and run the command line.
6. Check that ``okasa.data`` names the ``data`` extra when it is missing.

Run it with ``make smoke`` or ``uv run python scripts/smoke.py``.
"""

from __future__ import annotations

import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

REQUIRED = [
    "okasa/themes/paper.yaml",
    "okasa/themes/print.yaml",
    "okasa/themes/dark.yaml",
    "okasa/roles.yaml",
    "okasa/backends/viewer.html",
    "okasa/layouts/lanes.py",
    "okasa/_static/viewer/viewer.js",
    "okasa/_static/viewer/viewer.css",
    "okasa/py.typed",
]

PROGRAM = r"""
import okasa as dt
from okasa.testing import check_svg

flow = dt.Flow("Smoke test")
x = flow.data("leaves", dims=["region", "year", "batch"], sizes={"batch": 15})
w = flow.data("weights", dims=["region", "adm1"], glyph="matrix", normalization="per_source")
y = flow.op("apply weights", [x, w], contract={"region": "adm1"}, symbol="Σ")
flow.data("aggregated", inputs=[y])

for name in flow.layouts():  # the layouts that can draw this flow
    check_svg(flow.to_svg(layout=name))
    check_svg(flow.to_svg(layout=name, detail="minimal", width=700, theme="dark"))
assert "hpc-plan" not in flow.layouts() and "hpc-plan" in dt.available_layouts()
assert "graph LR" not in flow.to_mermaid() and "flowchart LR" in flow.to_mermaid()
assert flow.to_dot().startswith("// Exported by okasa")
assert '"type": "excalidraw"' in flow.to_excalidraw(layout="graph")
page = flow.to_html()
assert page.startswith("<!doctype html>") and "okasa-payload" in page
assert dt.load_theme("print").name == "print"

try:
    dt.open("nothing.zarr")
except ImportError as error:
    assert 'needs the "data" extra' in str(error), error
else:
    raise SystemExit("okasa.data imported without the data extra")
print("layouts:", ", ".join(dt.available_layouts()))
print("version:", dt.__version__)
"""


def run(*command: str, cwd: Path | None = None) -> str:
    done = subprocess.run(command, cwd=cwd, capture_output=True, text=True, check=False)
    if done.returncode != 0:
        sys.stderr.write(done.stdout + done.stderr)
        raise SystemExit(f"smoke: command failed: {' '.join(command)}")
    return done.stdout


def main() -> int:
    wheels = sorted((ROOT / "dist").glob("okasa-*.whl"))
    if not wheels:
        raise SystemExit("smoke: no wheel in dist/. Run `uv build` first.")
    wheel = wheels[-1]
    print(f"wheel: {wheel.name} ({wheel.stat().st_size:,} bytes)")

    with zipfile.ZipFile(wheel) as archive:
        names = set(archive.namelist())
    missing = [name for name in REQUIRED if name not in names]
    if missing:
        raise SystemExit(f"smoke: the wheel lacks {missing}")
    print(f"files: {len(names)} in the wheel, all required data files present")

    with tempfile.TemporaryDirectory(prefix="okasa-smoke-") as tmp:
        work = Path(tmp)
        env = work / "venv"
        run("uv", "venv", "--quiet", str(env))
        python = env / ("Scripts" if sys.platform == "win32" else "bin") / "python"
        run("uv", "pip", "install", "--quiet", "--python", str(python), str(wheel))
        print(run(str(python), "-c", PROGRAM, cwd=work).strip())

        okasa = python.parent / "okasa"
        spec = ROOT / "examples" / "quickstart" / "spec.yaml"
        out = work / "quickstart.svg"
        run(str(okasa), "render", str(spec), "--layout", "lanes", "-o", str(out), cwd=work)
        size = out.stat().st_size
        assert size > 1000 and out.read_text(encoding="utf-8").startswith("<svg")
        print(f"cli: okasa render wrote {size:,} bytes")
        listed = run(str(okasa), "layouts", cwd=work)
        assert "lanes" in listed
        print(f"cli: okasa layouts lists {len(listed.strip().splitlines())} layouts")
    print("smoke: ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
