"""Path helpers for the Excalidraw backend: SVG path flattening and simplification.

Excalidraw lines hold straight segments only. A curve is cut into a fixed number
of segments, so equal paths always give equal points.
"""

from __future__ import annotations

import math
import re

__all__ = ["CURVE_SEGMENTS", "Point", "Subpath", "flatten_path", "simplify"]

Point = tuple[float, float]

#: Segments per Bezier curve. An arc gets one segment per 22.5 degrees.
CURVE_SEGMENTS = 8

_TOKEN = re.compile(r"([MmLlHhVvCcSsQqTtAaZz])|([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)")
_ARGS = {"M": 2, "L": 2, "H": 1, "V": 1, "C": 6, "S": 4, "Q": 4, "T": 2, "A": 7, "Z": 0}


class Subpath:
    """One run of points. ``closed`` is True when the path ended with Z."""

    def __init__(self, start: Point) -> None:
        self.points: list[Point] = [start]
        self.closed = False


def _tokens(d: str) -> list[tuple[str, list[float]]]:
    """Split a path string into commands with their argument groups."""
    out: list[tuple[str, list[float]]] = []
    pos, n = 0, len(d)
    cmd = ""
    while pos < n:
        m = _TOKEN.match(d, pos)
        if m is None:
            pos += 1  # separators
            continue
        if m.group(1):
            cmd = m.group(1)
            pos = m.end()
            if _ARGS[cmd.upper()] == 0:
                out.append((cmd, []))
            continue
        if not cmd:
            raise ValueError(f"path data must start with a command: {d[:20]!r}")
        want = _ARGS[cmd.upper()]
        if want == 0:  # numbers after Z are not valid. Skip them
            pos = m.end()
            continue
        args: list[float] = []
        while len(args) < want and pos < n:
            if cmd.upper() == "A" and len(args) in (3, 4):  # flags may be written without gaps
                flag = re.compile(r"\s*,?\s*([01])").match(d, pos)
                if flag is None:
                    raise ValueError(f"bad arc flag in path data near {d[pos : pos + 12]!r}")
                args.append(float(flag.group(1)))
                pos = flag.end()
                continue
            m = _TOKEN.match(d, pos)
            if m is None or not m.group(2):
                pos += 1
                continue
            args.append(float(m.group(2)))
            pos = m.end()
        if len(args) < want:
            raise ValueError(f"path command {cmd} needs {want} numbers")
        out.append((cmd, args))
        if cmd in "Mm":  # further pairs after a move are lines
            cmd = "L" if cmd == "M" else "l"
    return out


def _cubic(p0: Point, p1: Point, p2: Point, p3: Point, n: int) -> list[Point]:
    out: list[Point] = []
    for i in range(1, n + 1):
        t = i / n
        u = 1 - t
        a, b, c, e = u * u * u, 3 * u * u * t, 3 * u * t * t, t * t * t
        out.append(
            (
                a * p0[0] + b * p1[0] + c * p2[0] + e * p3[0],
                a * p0[1] + b * p1[1] + c * p2[1] + e * p3[1],
            )
        )
    return out


def _quad_to_cubic(p0: Point, q: Point, p2: Point) -> tuple[Point, Point]:
    c1 = (p0[0] + 2 / 3 * (q[0] - p0[0]), p0[1] + 2 / 3 * (q[1] - p0[1]))
    c2 = (p2[0] + 2 / 3 * (q[0] - p2[0]), p2[1] + 2 / 3 * (q[1] - p2[1]))
    return c1, c2


def _arc(
    p0: Point, rx: float, ry: float, phi: float, large: bool, sweep: bool, p1: Point
) -> list[Point]:
    """Return the points of an elliptical arc, from the SVG endpoint form."""
    if p0 == p1:
        return []
    rx, ry = abs(rx), abs(ry)
    if rx == 0 or ry == 0:
        return [p1]
    cp, sp = math.cos(math.radians(phi)), math.sin(math.radians(phi))
    dx, dy = (p0[0] - p1[0]) / 2, (p0[1] - p1[1]) / 2
    x1, y1 = cp * dx + sp * dy, -sp * dx + cp * dy
    lam = x1 * x1 / (rx * rx) + y1 * y1 / (ry * ry)
    if lam > 1:
        scale = math.sqrt(lam)
        rx, ry = rx * scale, ry * scale
    num = rx * rx * ry * ry - rx * rx * y1 * y1 - ry * ry * x1 * x1
    den = rx * rx * y1 * y1 + ry * ry * x1 * x1
    coef = math.sqrt(max(0.0, num / den)) * (-1 if large == sweep else 1)
    cxp, cyp = coef * rx * y1 / ry, -coef * ry * x1 / rx
    cx = cp * cxp - sp * cyp + (p0[0] + p1[0]) / 2
    cy = sp * cxp + cp * cyp + (p0[1] + p1[1]) / 2
    start = math.atan2((y1 - cyp) / ry, (x1 - cxp) / rx)
    end = math.atan2((-y1 - cyp) / ry, (-x1 - cxp) / rx)
    delta = end - start
    if sweep and delta < 0:
        delta += 2 * math.pi
    elif not sweep and delta > 0:
        delta -= 2 * math.pi
    n = max(2, math.ceil(abs(delta) / (math.pi / 8) - 1e-9))
    out: list[Point] = []
    for i in range(1, n + 1):
        a = start + delta * i / n
        ex, ey = rx * math.cos(a), ry * math.sin(a)
        out.append((cp * ex - sp * ey + cx, sp * ex + cp * ey + cy))
    out[-1] = p1  # land exactly on the end point
    return out


def flatten_path(d: str, segments: int = CURVE_SEGMENTS) -> list[Subpath]:
    """Flatten an SVG path to subpaths of straight segments.

    Supports M, L, H, V, C, S, Q, T, A and Z, absolute and relative. Each curve
    becomes ``segments`` straight segments, and each arc one segment per 22.5
    degrees, so the result is deterministic.
    """
    subs: list[Subpath] = []
    cur: Point = (0.0, 0.0)
    start: Point = (0.0, 0.0)
    last_c: Point | None = None  # last cubic control point, for S
    last_q: Point | None = None  # last quadratic control point, for T
    sub: Subpath | None = None

    def begin() -> Subpath:
        nonlocal sub
        if sub is None:
            sub = Subpath(cur)
            subs.append(sub)
        return sub

    for cmd, a in _tokens(d):
        up, rel = cmd.upper(), cmd.islower()
        ox, oy = cur if rel else (0.0, 0.0)
        c_next: Point | None = None
        q_next: Point | None = None
        if up == "M":
            cur = start = (a[0] + ox, a[1] + oy)
            sub = Subpath(cur)
            subs.append(sub)
        elif up == "Z":
            if sub is not None:
                sub.closed = True
            cur = start
            sub = None
        elif up == "L":
            cur = (a[0] + ox, a[1] + oy)
            begin().points.append(cur)
        elif up == "H":
            cur = (a[0] + ox, cur[1])
            begin().points.append(cur)
        elif up == "V":
            cur = (cur[0], a[0] + oy)
            begin().points.append(cur)
        elif up in "CS":
            if up == "C":
                c1 = (a[0] + ox, a[1] + oy)
                c2, end = (a[2] + ox, a[3] + oy), (a[4] + ox, a[5] + oy)
            else:
                c1 = (2 * cur[0] - last_c[0], 2 * cur[1] - last_c[1]) if last_c else cur
                c2, end = (a[0] + ox, a[1] + oy), (a[2] + ox, a[3] + oy)
            body = begin()
            body.points.extend(_cubic(cur, c1, c2, end, segments))
            cur, c_next = end, c2
        elif up in "QT":
            if up == "Q":
                q, end = (a[0] + ox, a[1] + oy), (a[2] + ox, a[3] + oy)
            else:
                q = (2 * cur[0] - last_q[0], 2 * cur[1] - last_q[1]) if last_q else cur
                end = (a[0] + ox, a[1] + oy)
            c1, c2 = _quad_to_cubic(cur, q, end)
            begin().points.extend(_cubic(cur, c1, c2, end, segments))
            cur, q_next = end, q
        elif up == "A":
            end = (a[5] + ox, a[6] + oy)
            begin().points.extend(_arc(cur, a[0], a[1], a[2], a[3] != 0, a[4] != 0, end))
            cur = end
        last_c, last_q = c_next, q_next
        if up == "Z":
            last_c = last_q = None
    return [s for s in subs if len(s.points) > 1]


def _distance(p: Point, a: Point, b: Point) -> float:
    dx, dy = b[0] - a[0], b[1] - a[1]
    length = math.hypot(dx, dy)
    if length == 0:
        return math.hypot(p[0] - a[0], p[1] - a[1])
    return abs(dx * (a[1] - p[1]) - dy * (a[0] - p[0])) / length


def _rdp(points: list[Point], eps: float) -> list[Point]:
    keep = [False] * len(points)
    keep[0] = keep[-1] = True
    stack = [(0, len(points) - 1)]
    while stack:
        lo, hi = stack.pop()
        best, at = 0.0, -1
        for i in range(lo + 1, hi):
            dist = _distance(points[i], points[lo], points[hi])
            if dist > best:
                best, at = dist, i
        if at >= 0 and best > eps:
            keep[at] = True
            stack += [(lo, at), (at, hi)]
    return [p for p, k in zip(points, keep, strict=True) if k]


def simplify(points: list[Point], limit: int = 12, *, unit: float = 1.0) -> list[Point]:
    """Reduce a polyline to at most ``limit`` points, keeping both ends.

    The Douglas-Peucker tolerance starts at half a pixel and grows by half
    until the limit holds. ``unit`` is the length of one scene pixel in the
    units of ``points``, so a scaled polyline keeps the same points.
    """
    if len(points) <= 2:
        return list(points)
    eps = 0.5 * unit
    out = _rdp(points, eps)
    while len(out) > limit:
        eps *= 1.5
        out = _rdp(points, eps)
    return out
