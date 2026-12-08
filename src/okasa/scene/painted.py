"""Painted marks: centrelines inked as filled outlines with a seeded wobble.

The stroker of the figure marks of ``rupestre``. A centreline is resampled, inked with a slight
wander and a varying width, and stroked into a filled outline with round caps and joins. The
output is plain path data: no filter, no stroke, no external reference. The same input gives the
same bytes on every run. Nothing here holds a colour or a drawing of the okasa brand.
"""

from __future__ import annotations

import itertools
import math
import random

__all__ = [
    "Point",
    "Poly",
    "Wobble",
    "disc",
    "fmt",
    "ink",
    "outline",
    "path_data",
    "resample",
    "simplify",
    "smooth",
    "spiral",
]

Point = tuple[float, float]
Poly = list[Point]


def _sub(a: Point, b: Point) -> Point:
    return (a[0] - b[0], a[1] - b[1])


def _unit(v: Point) -> Point:
    n = math.hypot(v[0], v[1]) or 1.0
    return (v[0] / n, v[1] / n)


def _lerp(a: Point, b: Point, t: float) -> Point:
    return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)


def resample(points: list[Point], step: float) -> list[Point]:
    """Polyline through the points, resampled about every step, corners kept."""
    out = [points[0]]
    for a, b in itertools.pairwise(points):
        n = max(1, math.ceil(math.dist(a, b) / step))
        out.extend(_lerp(a, b, k / n) for k in range(1, n + 1))
    return out


def _catmull(p0: Point, p1: Point, p2: Point, p3: Point, t: float) -> Point:
    t2, t3 = t * t, t * t * t

    def axis(j: int) -> float:
        return 0.5 * (
            2 * p1[j]
            + (-p0[j] + p2[j]) * t
            + (2 * p0[j] - 5 * p1[j] + 4 * p2[j] - p3[j]) * t2
            + (-p0[j] + 3 * p1[j] - 3 * p2[j] + p3[j]) * t3
        )

    return (axis(0), axis(1))


def smooth(points: list[Point], step: float) -> list[Point]:
    """Catmull-Rom curve through the points, sampled about every step."""
    ext = [points[0], *points, points[-1]]
    out = [points[0]]
    for i in range(1, len(ext) - 2):
        p0, p1, p2, p3 = ext[i - 1], ext[i], ext[i + 1], ext[i + 2]
        n = max(2, math.ceil(math.dist(p1, p2) / step))
        for k in range(1, n + 1):
            t = k / n
            out.append(_catmull(p0, p1, p2, p3, t))
    return out


def spiral(r0: float, r1: float, pitch: float, theta_end: float, step: float) -> list[Point]:
    """Archimedean spiral from radius r0 out to r1, ending at angle theta_end."""
    a = pitch / (2 * math.pi)
    theta0 = theta_end - (r1 - r0) / a
    out = []
    t = theta0
    while t < theta_end:
        r = r0 + a * (t - theta0)
        out.append((r * math.cos(t), r * math.sin(t)))
        t += step / max(r, 4.0)
    out.append((r1 * math.cos(theta_end), r1 * math.sin(theta_end)))
    return out


def _arc(c: Point, a0: float, delta: float, r: float) -> list[Point]:
    """Points on an arc from angle a0 over delta, end points included."""
    n = max(1, math.ceil(abs(delta) / (math.pi / 16)))
    return [
        (c[0] + r * math.cos(a0 + delta * k / n), c[1] + r * math.sin(a0 + delta * k / n))
        for k in range(n + 1)
    ]


def _wrap(a: float) -> float:
    while a <= -math.pi:
        a += 2 * math.pi
    while a > math.pi:
        a -= 2 * math.pi
    return a


def outline(pts: list[Point], half: list[float]) -> Poly:
    """Filled outline of a variable-width stroke with round caps and joins.

    Every outline winds the same way, so overlapping strokes unite under the
    nonzero fill rule.
    """
    n = len(pts)
    d = [_unit(_sub(pts[i + 1], pts[i])) for i in range(n - 1)]
    nrm = [(-y, x) for x, y in d]
    left: list[Point] = []
    right: list[Point] = []
    for i in range(n):
        p, h = pts[i], half[i]
        na = nrm[max(i - 1, 0)]
        nb = nrm[min(i, n - 2)]
        turn = _wrap(math.atan2(nb[1], nb[0]) - math.atan2(na[1], na[0]))
        if abs(turn) < math.radians(25):
            m = _unit((na[0] + nb[0], na[1] + nb[1]))
            k = h / max(m[0] * na[0] + m[1] * na[1], 0.5)
            left.append((p[0] + m[0] * k, p[1] + m[1] * k))
            right.append((p[0] - m[0] * k, p[1] - m[1] * k))
            continue
        ain = math.atan2(na[1], na[0])
        if turn > 0:  # the normal side is inside the turn
            left += [(p[0] + na[0] * h, p[1] + na[1] * h), (p[0] + nb[0] * h, p[1] + nb[1] * h)]
            right += _arc(p, ain + math.pi, turn, h)
        else:
            left += _arc(p, ain, turn, h)
            right += [(p[0] - na[0] * h, p[1] - na[1] * h), (p[0] - nb[0] * h, p[1] - nb[1] * h)]
    end = _arc(pts[-1], math.atan2(nrm[-1][1], nrm[-1][0]), -math.pi, half[-1])
    start = _arc(pts[0], math.atan2(-nrm[0][1], -nrm[0][0]), -math.pi, half[0])
    return left + end[1:-1] + right[::-1] + start[1:-1]


def disc(c: Point, r: float) -> Poly:
    """A filled dot that winds the same way as a stroke."""
    return outline([(c[0] - 0.01, c[1]), (c[0] + 0.01, c[1])], [r, r])


class Wobble:
    """Smooth, seeded variation along the arc length of a line."""

    def __init__(self, rng: random.Random, amp: float, lo: float, hi: float) -> None:
        self.terms = [
            (
                amp * rng.uniform(0.5, 1.0) / 2,
                2 * math.pi / rng.uniform(lo, hi),
                rng.uniform(0, 2 * math.pi),
            )
            for _ in range(3)
        ]

    def __call__(self, s: float) -> float:
        return sum(a * math.sin(k * s + p) for a, k, p in self.terms)


def ink(
    pts: list[Point],
    width: float,
    rng: random.Random,
    jitter: float = 1.6,
    wvar: float = 0.09,
    calm: float = 0.0,
) -> Poly:
    """Stroke a centreline as if painted: a slight wander and a varying width.

    `calm` is the share of the line, from its start, where the wobble fades in.
    """
    jx, jy = Wobble(rng, jitter, 60, 170), Wobble(rng, jitter, 60, 170)
    jw = Wobble(rng, wvar, 45, 130)
    s, acc, prev = [], 0.0, pts[0]
    for p in pts:
        acc += math.dist(prev, p)
        s.append(acc)
        prev = p
    ramp = calm * acc

    def fade(t: float) -> float:
        if t >= ramp:
            return 1.0
        u = t / ramp
        return u * u * (3 - 2 * u)

    moved = [(x + fade(t) * jx(t), y + fade(t) * jy(t)) for (x, y), t in zip(pts, s, strict=True)]
    half = [width / 2 * (1 + fade(t) * jw(t)) for t in s]
    return outline(moved, half)


def simplify(poly: Poly, tol: float) -> Poly:
    """Ramer-Douglas-Peucker on an open point list."""
    if len(poly) < 3:
        return poly
    keep = [False] * len(poly)
    keep[0] = keep[-1] = True
    stack = [(0, len(poly) - 1)]
    while stack:
        i, j = stack.pop()
        a, b = poly[i], poly[j]
        dx, dy = b[0] - a[0], b[1] - a[1]
        ln = math.hypot(dx, dy) or 1e-9
        far, idx = -1.0, -1
        for k in range(i + 1, j):
            p = poly[k]
            dist = abs(dy * (p[0] - a[0]) - dx * (p[1] - a[1])) / ln
            if dist > far:
                far, idx = dist, k
        if far > tol:
            keep[idx] = True
            stack += [(i, idx), (idx, j)]
    return [p for p, k in zip(poly, keep, strict=True) if k]


def fmt(v: float, nd: int = 1) -> str:
    s = f"{v:.{nd}f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def path_data(polys: list[Poly], tol: float, nd: int = 1) -> str:
    out = []
    for poly in polys:
        pts = simplify(poly, tol)
        head = f"M{fmt(pts[0][0], nd)} {fmt(pts[0][1], nd)}L"
        out.append(head + " ".join(f"{fmt(x, nd)} {fmt(y, nd)}" for x, y in pts[1:]) + "Z")
    return "".join(out)
