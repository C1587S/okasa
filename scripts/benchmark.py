"""Measure render times on this machine. Prints a Markdown report.

Run it with ``uv run python scripts/benchmark.py``. The numbers depend on the
machine. Paste them with the machine line, never without it.
"""

from __future__ import annotations

import platform
import random
import statistics
import time
from pathlib import Path

import okasa as dt
from okasa.layouts import layouts_for

ROOT = Path(__file__).resolve().parents[1]
REPEATS = 5


def timed(render: object) -> float:
    """Median wall time of a call in milliseconds."""
    samples = []
    for _ in range(REPEATS):
        start = time.perf_counter()
        render()  # type: ignore[operator]
        samples.append((time.perf_counter() - start) * 1000)
    return statistics.median(samples)


def synthetic_flow(nodes: int, seed: int = 7) -> dt.Flow:
    """A random layered flow with about ``nodes`` nodes. Synthetic."""
    rng = random.Random(seed)
    dims = ["region", "year", "batch", "gcm", "rcp", "ssp"]
    flow = dt.Flow(f"Synthetic flow with {nodes} nodes")
    data = [flow.data(f"source {i}", dims=dims) for i in range(4)]
    count = len(data)
    index = 0
    while count < nodes:
        inputs = rng.sample(data[-8:], k=min(len(data[-8:]), rng.choice([1, 1, 2])))
        op = flow.op(f"step {index}", inputs, symbol=rng.choice(["Σ", "μ", "f", "⋈"]))
        out = flow.data(f"result {index}", inputs=[op])
        data.append(out)
        count += 2
        index += 1
    return flow


def main() -> None:
    print(
        f"Machine: {platform.platform()}, {platform.machine()}, "
        f"Python {platform.python_version()}. Median of {REPEATS} runs, in milliseconds."
    )
    print()
    names = sorted(p.parent.name for p in (ROOT / "examples").glob("*/spec.yaml"))
    flow_layouts, variant_layouts = layouts_for("flow"), layouts_for("variants")
    print(
        "| Example | "
        + " | ".join(f"`{name}`" for name in [*flow_layouts, *variant_layouts])
        + " |"
    )
    print("| --- | " + " | ".join("---:" for _ in [*flow_layouts, *variant_layouts]) + " |")
    for name in names:
        doc = dt.load(ROOT / "examples" / name / "spec.yaml")
        cells = []
        for layout in [*flow_layouts, *variant_layouts]:
            fits = layout in layouts_for(doc.spec.kind)
            cells.append(f"{timed(lambda d=doc, n=layout: d.to_svg(layout=n)):.1f}" if fits else "")
        print(f"| {name} | " + " | ".join(cells) + " |")
    print()
    big = synthetic_flow(200)
    count = len(big.spec.nodes)
    print(f"Synthetic flow with {count} nodes and {len(big.spec.edges)} edges:")
    print()
    print("| Layout | ms | SVG size |")
    print("| --- | ---: | ---: |")
    for layout in ("lanes", "graph"):
        if layout in flow_layouts:
            size = len(big.to_svg(layout=layout).encode("utf-8"))
            ms = timed(lambda n=layout: big.to_svg(layout=n))
            print(f"| `{layout}` | {ms:.0f} | {size / 1e6:.2f} MB |")


if __name__ == "__main__":
    main()
