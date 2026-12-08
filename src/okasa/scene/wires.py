"""Orthogonal wires: one look for every layout that joins boxes.

A wire runs in straight horizontal and vertical segments. Its corners are rounded
with a small radius. Parallel wires keep one lane apart. The values come from the
method-anatomy layout, so all figures share them.
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Sequence

__all__ = [
    "HEAD",
    "WIRE_LANE",
    "WIRE_RADIUS",
    "WIRE_SW",
    "clean_route",
    "lane_ranks",
    "orthogonal_path",
]

Pt = tuple[float, float]

#: Corner radius of a wire.
WIRE_RADIUS = 6.0
#: Least distance between two parallel wires.
WIRE_LANE = 12.0
#: Stroke width of a wire.
WIRE_SW = 1.25
#: Length of an arrow head.
HEAD = 7.0


def clean_route(points: Sequence[Pt]) -> list[Pt]:
    """Drop repeated points and points in the middle of a straight run."""
    pts: list[Pt] = []
    for p in points:
        if not pts or abs(p[0] - pts[-1][0]) > 0.01 or abs(p[1] - pts[-1][1]) > 0.01:
            pts.append(p)
    out: list[Pt] = []
    for p in pts:
        while len(out) >= 2 and (
            (abs(out[-1][0] - out[-2][0]) < 0.01 and abs(p[0] - out[-1][0]) < 0.01)
            or (abs(out[-1][1] - out[-2][1]) < 0.01 and abs(p[1] - out[-1][1]) < 0.01)
        ):
            out.pop()
        out.append(p)
    return out


def orthogonal_path(
    points: Sequence[Pt], head: float, r: float = WIRE_RADIUS
) -> tuple[str, Pt, float]:
    """The path of an orthogonal route with rounded corners, its tip and its end angle."""
    pts = clean_route(points)
    (ax, ay), (bx, by) = pts[-2], pts[-1]
    angle = math.atan2(by - ay, bx - ax)
    seg = math.hypot(bx - ax, by - ay)
    back = min(0.8 * head, seg / 2)
    pts[-1] = (bx - back * math.cos(angle), by - back * math.sin(angle))
    d = f"M{pts[0][0]:.2f},{pts[0][1]:.2f}"
    for i in range(1, len(pts) - 1):
        a, b, n = pts[i - 1], pts[i], pts[i + 1]
        d1 = math.hypot(b[0] - a[0], b[1] - a[1])
        d2 = math.hypot(n[0] - b[0], n[1] - b[1])
        rr = min(r, d1 / 2, d2 / 2)
        p_in = (b[0] - (b[0] - a[0]) * rr / d1, b[1] - (b[1] - a[1]) * rr / d1)
        p_out = (b[0] + (n[0] - b[0]) * rr / d2, b[1] + (n[1] - b[1]) * rr / d2)
        d += f" L{p_in[0]:.2f},{p_in[1]:.2f} Q{b[0]:.2f},{b[1]:.2f} {p_out[0]:.2f},{p_out[1]:.2f}"
    d += f" L{pts[-1][0]:.2f},{pts[-1][1]:.2f}"
    return d, (bx, by), angle


def lane_ranks(spans: list[tuple[float, float]], same_side: bool) -> list[int]:
    """Give each elbow arrow a lane so that as few arrows as possible cross.

    ``spans`` holds (start y, end y) of each arrow. Arrows with equal ends need no lane
    and get rank -1. Lanes of lower rank lie nearer to the start side, or nearer to the
    figure when ``same_side`` is true (both ends on one side, as in a stacked figure).
    """
    elbows = [i for i, (a, b) in enumerate(spans) if abs(a - b) >= 1.0]

    def inside(y: float, i: int) -> bool:
        lo, hi = sorted(spans[i])
        return lo + 0.5 < y < hi - 0.5

    def cost(order: Sequence[int]) -> int:
        total = 0
        for k, i in enumerate(order):
            for j in order[k + 1 :]:
                if same_side:
                    total += inside(spans[j][0], i) + inside(spans[j][1], i)
                else:
                    total += inside(spans[j][0], i) + inside(spans[i][1], j)
        return total

    if len(elbows) <= 6:
        best = min(itertools.permutations(elbows), key=lambda p: (cost(p), p), default=())
    else:
        best = tuple(sorted(elbows, key=lambda i: (sum(spans[i]), i)))
    ranks = [-1] * len(spans)
    for rank, i in enumerate(best):
        ranks[i] = rank
    return ranks
