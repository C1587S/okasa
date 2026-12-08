"""A functional flow sheet: one block per plan step, levels as columns, functions as frames.

It reads like a functional flow block diagram. Columns are processing levels D1 to D3.
Frames are function groups. A block is a step with its number, verb, title, notation and
config key. Edges carry the data symbol with its index set. Gates stand where inputs join
or a group branches. At a narrow width the levels are rows and the flow runs down the page.
Block size and position carry no size.
"""

from __future__ import annotations

import heapq
import itertools
import math
import random
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from okasa.layouts import Layout, register
from okasa.provenance import plan_for
from okasa.provenance.doctext import is_document, plan_without_guards
from okasa.provenance.text import compact_key
from okasa.scene import patentflow, sheet
from okasa.scene.badges import badge_band, badge_rows
from okasa.scene.notation import (
    FORMULA,
    Line,
    draw_lines,
    flow,
    formula_rows,
    is_math,
    lines_height,
    math_piece,
    note_lines,
    text_piece,
)
from okasa.scene.parts import (
    NOTES_SEE_LEGEND,
    SIZE,
    guard_lines,
    index_letters,
    plan_sentence,
    tall_notice,
    title_block,
    to_legend,
)
from okasa.scene.planparts import index_entries, index_key, not_drawn, stated_roles
from okasa.scene.primitives import Box, Canvas, Scene
from okasa.scene.text import text_width, wrap
from okasa.scene.wires import (
    HEAD,
    WIRE_LANE,
    WIRE_RADIUS,
    lane_ranks,
    orthogonal_path,
)
from okasa.semantics.model import NodeView, SemanticModel
from okasa.semantics.stepwords import unchosen_heading
from okasa.themes import Theme

MARGIN = 32.0
BLOCK_W = 216.0
BLOCK_CAP = 264.0
PAD = 8.0
GROUP_PAD = 16.0
GROUP_TOP = 32.0
BLOCK_GAP = 32.0
#: Gap above a block with a gate on the spine: the gate, a drop and room above.
SPINE_GATED_GAP = 48.0
SPINE_PLAIN_GAP = 36.0
SPINE_FIRST_GATED = 60.0
#: A source leaves its block this far above the bottom edge, one offset for all.
SPINE_EXIT = 12.0
#: Radius of the dot that marks a tap on a trunk.
TAP_R = 2.5
#: A single input turns this far above its block, and drops from there.
SPINE_FEED = 20.0
SPINE_FIRST_PLAIN = 38.0
FRAME_GAP = 16.0
STRIP_H = 28.0
STRIP_GAP = 8.0
GATE_R = 15.0
GRID = 8.0
NEIGHBOUR = 10.0  # the cost of a grid step that runs one step beside another wire
CROSS = 30.0  # the cost of a crossing of two wires
WRAP_RESTARTS = 40  # tries to place the wires across a column with fewer crossings
FRAME_CLEAR = 12.0  # a wire keeps this far from a frame line, except where it crosses it
TB_W = sheet.TB_W
MAX_WIDTH = 1700.0
LABEL_COL = 40.0
LANES = 48.0
LABEL_CAP = 220.0
LEVEL_WORDS = {
    "D1": "model output, native regions",
    "D2": "aggregated to target regions",
    "D3": "summary statistics",
}
LEVEL_KEY = (
    "okasa level scale: D1 model output, native regions · D2 aggregated to target regions · "
    "D3 summary statistics."
)
STYLE_SENTENCE = "Block size and position carry no size."
UNKNOWN = "?"
POINTWISE = "pointwise, not additive"
CROWDED = (
    "Many inputs meet at the gates of this sheet. Fold a group with --collapse to read the flow."
)

E, S, W, N = 0, 1, 2, 3
DI = (1, 0, -1, 0)
DJ = (0, 1, 0, -1)


_RAW = re.compile(r"[\^]|_\{")
_SUP_WORD = re.compile(r"\^(?!\{)(\w+)")


def _tex_of_plain(token: str) -> str:
    """TeX for a plain-text symbol such as ``V^hist``: a superscript word is upright."""
    return _SUP_WORD.sub(lambda m: "^{\\mathrm{" + m.group(1) + "}}", token)


def _mixed_pieces(text: str, size: float) -> list[Any]:
    """Words, with every token that holds raw markup drawn as notation."""
    pieces: list[Any] = []
    for token in text.split():
        if _RAW.search(token):
            tex = _tex_of_plain(token)
            if is_math(tex):
                pieces.append(math_piece(tex, FORMULA, family="sans"))
                continue
        pieces.append(text_piece(token, size))
    return pieces


def _sentence_case(title: str) -> str:
    """``DAMAGE FUNCTION`` is ``Damage function``. A short upper-case word is an acronym."""
    words = title.split()
    out = [
        w if (len(w) <= 4 and w.isupper() and (len(words) == 1 or k)) else w.lower()
        for k, w in enumerate(words)
    ]
    if out and not (len(words[0]) <= 4 and words[0].isupper() and len(words) == 1):
        out[0] = out[0][:1].upper() + out[0][1:]
    return " ".join(out)


def _snap_down(v: float) -> float:
    return math.floor(v / GRID + 1e-9) * GRID


def _snap_up(v: float) -> float:
    return math.ceil(v / GRID - 1e-9) * GRID


# ---------------------------------------------------------------------------- the router


class _Grid:
    """Orthogonal routing on a grid of 8 px. Edges avoid blocks and keep clear of each other."""

    def __init__(self, width: float, height: float) -> None:
        self.nx = int(width // GRID) + 3
        self.ny = int(height // GRID) + 3
        self.blocked: set[tuple[int, int]] = set()
        self.soft: dict[tuple[int, int], float] = {}
        self.hseg: dict[tuple[int, int], set[int]] = {}
        self.vseg: dict[tuple[int, int], set[int]] = {}
        self.hnode: dict[tuple[int, int], set[int]] = {}
        self.vnode: dict[tuple[int, int], set[int]] = {}
        self.no_v: set[tuple[int, int]] = set()  # nodes where a wire may not run along a frame
        self.no_h: set[tuple[int, int]] = set()
        self.strict = True
        self.fixed: dict[tuple[bool, int, int], dict[int, float]] = {}

    def fix(self, bundle: int, points: Sequence[tuple[float, float]]) -> None:
        """Record a wire placed by hand. A routed wire pays to cross it or run beside it."""
        for a, b in itertools.pairwise(points):
            if abs(a[1] - b[1]) < 0.01:
                self._fix_run(bundle, True, a[1], min(a[0], b[0]), max(a[0], b[0]))
            elif abs(a[0] - b[0]) < 0.01:
                self._fix_run(bundle, False, a[0], min(a[1], b[1]), max(a[1], b[1]))

    def _put(self, key: tuple[bool, int, int], bundle: int, cost: float) -> None:
        costs = self.fixed.setdefault(key, {})
        costs[bundle] = max(costs.get(bundle, 0.0), cost)

    def _fix_run(self, bundle: int, horizontal: bool, at: float, lo: float, hi: float) -> None:
        along = range(math.floor(lo / GRID), math.ceil(hi / GRID))
        for line in range(
            math.floor((at - FRAME_CLEAR) / GRID) + 1, math.ceil((at + FRAME_CLEAR) / GRID)
        ):
            cost = 13.0 if abs(line * GRID - at) < 1.0 else NEIGHBOUR
            for k in along:
                self._put((True, k, line) if horizontal else (False, line, k), bundle, cost)
        over = [math.floor(at / GRID)]
        if abs(at / GRID - round(at / GRID)) < 1e-6:
            over = [round(at / GRID) - 1, round(at / GRID)]
        for k in range(math.ceil(lo / GRID), math.floor(hi / GRID) + 1):
            if lo + 0.5 < k * GRID < hi - 0.5:
                for line in over:
                    self._put((False, k, line) if horizontal else (True, line, k), bundle, CROSS)

    def clear_wires(self) -> None:
        """Forget every routed wire. Blocks, keep-outs and frames stay."""
        for table in (self.hseg, self.vseg, self.hnode, self.vnode):
            table.clear()

    def keep_off_line(self, box: Box, clear: float) -> None:
        """Forbid a run along the lines of a frame within ``clear``. A wire may still cross them."""
        for x in (box.x, box.x2):
            for i in range(math.floor((x - clear) / GRID) + 1, math.ceil((x + clear) / GRID)):
                if abs(i * GRID - x) < clear:
                    for j in range(math.ceil(box.y / GRID), math.floor(box.y2 / GRID) + 1):
                        self.no_v.add((i, j))
        for y in (box.y, box.y2):
            for j in range(math.floor((y - clear) / GRID) + 1, math.ceil((y + clear) / GRID)):
                if abs(j * GRID - y) < clear:
                    for i in range(math.ceil(box.x / GRID), math.floor(box.x2 / GRID) + 1):
                        self.no_h.add((i, j))

    def _cells(self, box: Box, inflate: float) -> list[tuple[int, int]]:
        i0 = math.floor((box.x - inflate) / GRID) + 1
        i1 = math.ceil((box.x2 + inflate) / GRID) - 1
        j0 = math.floor((box.y - inflate) / GRID) + 1
        j1 = math.ceil((box.y2 + inflate) / GRID) - 1
        return [
            (i, j)
            for i in range(max(i0, 0), min(i1, self.nx - 1) + 1)
            for j in range(max(j0, 0), min(j1, self.ny - 1) + 1)
            if box.x - inflate < i * GRID < box.x2 + inflate
            and box.y - inflate < j * GRID < box.y2 + inflate
        ]

    def block(self, box: Box, inflate: float = 4.0) -> None:
        self.blocked.update(self._cells(box, inflate))

    def penalize(self, box: Box, cost: float) -> None:
        for cell in self._cells(box, 2.0):
            self.soft[cell] = self.soft.get(cell, 0.0) + cost

    def _step_cost(self, i: int, j: int, d: int, bundle: int) -> float:
        """Cost of entering node (i, j) moving in direction d."""
        horizontal = d in (E, W)
        if self.strict and (i, j) in (self.no_h if horizontal else self.no_v):
            return math.inf
        pi, pj = i - DI[d], j - DJ[d]
        key = (min(pi, i), j) if horizontal else (i, min(pj, j))
        seg = (self.hseg if horizontal else self.vseg).get(key)
        soft = self.soft.get((i, j), 0.0)
        if self.fixed:
            for other, extra in self.fixed.get((horizontal, key[0], key[1]), {}).items():
                if other != bundle:
                    soft += extra
        if seg and bundle in seg:
            return 0.2 + soft
        cost = 13.0 if seg else 1.0
        if not seg:  # a wire one grid step beside another one, running along it, cannot be read
            table = self.hseg if horizontal else self.vseg
            near = [(key[0], key[1] + k) if horizontal else (key[0] + k, key[1]) for k in (-1, 1)]
            if any((table.get(n) or set()) - {bundle} for n in near):
                cost += NEIGHBOUR
        cross = (self.vnode if horizontal else self.hnode).get((i, j))
        if cross and cross - {bundle}:
            cost += CROSS
        return cost + soft

    def route(
        self,
        a: tuple[int, int],
        b: tuple[int, int],
        da: int | None,
        db: int,
        bundle: int,
    ) -> list[tuple[int, int]] | None:
        """Find a path of nodes from a to b. It leaves a along da and arrives along db."""
        for pad in (14, 60, 10**6):
            for strict in (True, False):
                self.strict = strict
                found = self._search(a, b, da, db, bundle, pad)
                if found is not None:
                    self.strict = True
                    return found
        self.strict = True
        return None

    def _search(
        self, a: tuple[int, int], b: tuple[int, int], da: int | None, db: int, bundle: int, pad: int
    ) -> list[tuple[int, int]] | None:
        i0, i1 = max(min(a[0], b[0]) - pad, 0), min(max(a[0], b[0]) + pad, self.nx - 1)
        j0, j1 = max(min(a[1], b[1]) - pad, 0), min(max(a[1], b[1]) + pad, self.ny - 1)
        start_dirs = (da,) if da is not None else (E, S, W, N)
        heap: list[tuple[float, int, float, int, int, int]] = []
        best: dict[tuple[int, int, int], float] = {}
        prev: dict[tuple[int, int, int], tuple[int, int, int] | None] = {}
        count = 0
        for d in start_dirs:
            best[(a[0], a[1], d)] = 0.0
            prev[(a[0], a[1], d)] = None
            h = abs(a[0] - b[0]) + abs(a[1] - b[1])
            heapq.heappush(heap, (float(h), count, 0.0, a[0], a[1], d))
            count += 1
        while heap:
            _, _, g, i, j, d = heapq.heappop(heap)
            if g > best.get((i, j, d), math.inf):
                continue
            if (i, j) == b and d == db:
                out: list[tuple[int, int]] = []
                state: tuple[int, int, int] | None = (i, j, d)
                while state is not None:
                    node = (state[0], state[1])
                    if not out or out[-1] != node:
                        out.append(node)
                    state = prev[state]
                out.reverse()
                return out
            options: list[tuple[int, int, int, float]] = []
            for nd in (d, (d + 1) % 4, (d + 3) % 4):
                turn = 0.0 if nd == d else 6.0
                if (i, j) == b:
                    if nd != d:
                        options.append((i, j, nd, turn))
                    continue
                ni, nj = i + DI[nd], j + DJ[nd]
                if not (i0 <= ni <= i1 and j0 <= nj <= j1):
                    continue
                if (ni, nj) in self.blocked and (ni, nj) != b:
                    continue
                cost = turn + self._step_cost(ni, nj, nd, bundle)
                if cost == math.inf:
                    continue
                if nd != d:
                    here = (self.vnode if nd in (E, W) else self.hnode).get((i, j))
                    if here and here - {bundle}:
                        cost += 12.0
                options.append((ni, nj, nd, cost))
            for ni, nj, nd, cost in options:
                ng = g + cost
                key = (ni, nj, nd)
                if ng < best.get(key, math.inf):
                    best[key] = ng
                    prev[key] = (i, j, d)
                    f = ng + abs(ni - b[0]) + abs(nj - b[1])
                    heapq.heappush(heap, (f, count, ng, ni, nj, nd))
                    count += 1
        return None

    def take(self, path: Sequence[tuple[int, int]], bundle: int) -> None:
        """Record a path so later edges keep clear of it."""
        for p, q in itertools.pairwise(path):
            if p[1] == q[1]:
                self.hseg.setdefault((min(p[0], q[0]), p[1]), set()).add(bundle)
                for node in (p, q):
                    self.hnode.setdefault(node, set()).add(bundle)
            else:
                self.vseg.setdefault((p[0], min(p[1], q[1])), set()).add(bundle)
                for node in (p, q):
                    self.vnode.setdefault(node, set()).add(bundle)


def _compress(points: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """Drop repeated points and points on a straight run."""
    out: list[tuple[float, float]] = []
    for p in points:
        if out and abs(out[-1][0] - p[0]) < 0.01 and abs(out[-1][1] - p[1]) < 0.01:
            continue
        out.append(p)
    i = 1
    while i < len(out) - 1:
        a, b, c = out[i - 1], out[i], out[i + 1]
        if (abs(a[0] - b[0]) < 0.01 and abs(b[0] - c[0]) < 0.01) or (
            abs(a[1] - b[1]) < 0.01 and abs(b[1] - c[1]) < 0.01
        ):
            del out[i]
        else:
            i += 1
    return out


def wire_conflicts(
    lines: Sequence[tuple[int, Sequence[tuple[float, float]]]],
) -> tuple[int, int]:
    """Count crossings and shared stretches between wires of different bundles.

    ``lines`` holds a bundle number and the corner points of each wire. Wires of one
    bundle may share a trunk, so they are never compared.
    """
    segs: list[tuple[int, bool, float, float, float]] = []  # bundle, horizontal, fixed, lo, hi
    for index, pts in lines:
        for a, b in itertools.pairwise(pts):
            if abs(a[1] - b[1]) < 0.01 and abs(a[0] - b[0]) >= 0.01:
                segs.append((index, True, a[1], min(a[0], b[0]), max(a[0], b[0])))
            elif abs(a[0] - b[0]) < 0.01 and abs(a[1] - b[1]) >= 0.01:
                segs.append((index, False, a[0], min(a[1], b[1]), max(a[1], b[1])))
    crossings = shared = 0
    for i, (ia, ha, fa, loa, hia) in enumerate(segs):
        for ib, hb, fb, lob, hib in segs[i + 1 :]:
            if ia == ib:
                continue
            if ha != hb:
                if loa + 0.5 < fb < hia - 0.5 and lob + 0.5 < fa < hib - 0.5:
                    crossings += 1
            elif abs(fa - fb) < 0.5 and min(hia, hib) - max(loa, lob) > 1.0:
                shared += 1
    return crossings, shared


#: Where a wire meets its reader's gate: the top, then the left centre, above it and below it.
SIDE_END = {"top": -0.2, "c": 0.0, "hi": -0.05, "lo": 0.05}
SIDE_SLOT = {"c": 0, "top": 1, "lo": 3, "hi": 4}


def _plan_gaps(
    wires: Sequence[tuple[Any, str, int, int]], gated: dict[str, bool]
) -> list[tuple[int, str]] | None:
    """Choose a gap and a side for each wire across a column so that no two wires cross.

    A wire is (bundle, reader, source position, reader position) in a column. It runs in gap
    ``k`` between positions ``k`` and ``k + 1``. Its right run spans the source to the gap and
    its left run the gap to the reader. Two runs on one side must nest. Two wires in one gap
    must have their tracks in the same order on both sides. Returns (k, side) for each wire.
    """

    def arcs(w: tuple[Any, str, int, int], k: int, side: str) -> tuple[float, float, float, float]:
        bd, _, i, j = w
        start = i + 0.001 * bd.index
        end = j + SIDE_END[side]
        return start, k + 0.5, k + 0.5, end

    def crosses(a: tuple[float, float], b: tuple[float, float]) -> bool:
        (a0, a1), (b0, b1) = sorted(a), sorted(b)
        return a0 < b0 < a1 < b1 or b0 < a0 < b1 < a1

    def clash(
        x: tuple[Any, str, int, int],
        kx: int,
        sx: str,
        y: tuple[Any, str, int, int],
        ky: int,
        sy: str,
    ) -> int:
        xs, xk, _, xe = arcs(x, kx, sx)
        ys, yk, _, ye = arcs(y, ky, sy)
        n = 0
        if x[0].index != y[0].index and crosses((xs, xk), (ys, yk)) and xk != yk:
            n += 1
        if crosses((xk, xe), (yk, ye)) and xk != yk and xe != ye:
            n += 1
        if kx == ky and x[0].index != y[0].index and ((xs < ys) != (xe < ye)):
            n += 1
        return n

    def options(w: tuple[Any, str, int, int]) -> list[tuple[int, str]]:
        _, r, i, j = w
        out = []
        for k in range(j - 1, i - 1, -1):
            for side in ("top", "c", "hi", "lo"):
                if side == "top" and k != j - 1:
                    continue
                if side != "c" and not gated[r]:
                    continue
                out.append((k, side))
        return out

    choices = [options(w) for w in wires]

    def search(cap: int) -> tuple[int, int, list[tuple[int, str]]] | None:
        best: list[tuple[int, int, list[tuple[int, str]]]] = []
        nodes = [0]
        picked: list[tuple[int, str]] = []
        load: dict[int, int] = {}
        used: set[tuple[str, str]] = set()

        def walk(n: int, bad: int, early: int) -> None:
            nodes[0] += 1
            if nodes[0] > 60000 or (best and (bad, early) >= best[0][:2]):
                return
            if n == len(wires):
                best[:] = [(bad, early, list(picked))]
                return
            w = wires[n]
            for k, side in choices[n]:
                if load.get(k, 0) >= cap or (w[1], side) in used:
                    continue
                add = sum(clash(w, k, side, wires[m], *picked[m]) for m in range(n))
                picked.append((k, side))
                load[k] = load.get(k, 0) + 1
                used.add((w[1], side))
                walk(n + 1, bad + add, early + (0 if k == w[3] - 1 else 1))
                used.discard((w[1], side))
                load[k] -= 1
                picked.pop()

        walk(0, 0, 0)
        return best[0] if best else None

    found = None
    for cap in (2, 3, 4):
        found = search(cap)
        if found is not None and found[0] == 0:
            break
    return None if found is None else found[2]


def lanes_of(spans: list[tuple[float, float]]) -> list[int]:
    """Lane ranks for runs that share one side, rank 0 nearest the figure. Nested runs nest."""
    if len(spans) <= 4:
        return lane_ranks(spans, same_side=True)

    def inside(y: float, i: int) -> bool:
        return spans[i][0] + 0.5 < y < spans[i][1] - 0.5

    def cost(order: list[int]) -> int:
        return sum(
            inside(spans[j][0], i) + inside(spans[j][1], i)
            for k, i in enumerate(order)
            for j in order[k + 1 :]
        )

    order = sorted(range(len(spans)), key=lambda i: (spans[i][1] - spans[i][0], spans[i][0], i))
    best = cost(order)
    for _ in range(len(spans)):
        moved = False
        for k in range(len(order) - 1):
            trial = list(order)
            trial[k], trial[k + 1] = trial[k + 1], trial[k]
            c = cost(trial)
            if c < best:
                order, best, moved = trial, c, True
        if not moved:
            break
    ranks = [0] * len(spans)
    for rank, i in enumerate(order):
        ranks[i] = rank
    return ranks


def _rounded(points: Sequence[tuple[float, float]], radius: float = 4.0) -> str:
    """The path of a polyline with rounded corners."""
    pts = list(points)
    parts = [f"M{pts[0][0]:.2f},{pts[0][1]:.2f}"]
    for k in range(1, len(pts) - 1):
        (x0, y0), (x1, y1), (x2, y2) = pts[k - 1], pts[k], pts[k + 1]
        d1, d2 = math.hypot(x1 - x0, y1 - y0), math.hypot(x2 - x1, y2 - y1)
        r = min(radius, d1 / 2, d2 / 2)
        if r < 0.5:
            parts.append(f"L{x1:.2f},{y1:.2f}")
            continue
        ax, ay = x1 - (x1 - x0) / d1 * r, y1 - (y1 - y0) / d1 * r
        bx, by = x1 + (x2 - x1) / d2 * r, y1 + (y2 - y1) / d2 * r
        parts.append(f"L{ax:.2f},{ay:.2f} Q{x1:.2f},{y1:.2f} {bx:.2f},{by:.2f}")
    parts.append(f"L{pts[-1][0]:.2f},{pts[-1][1]:.2f}")
    return " ".join(parts)


# ---------------------------------------------------------------------------- the model


@dataclass
class _Slot:
    """A place where a line meets a block or a gate."""

    point: tuple[float, float]
    direction: int  # the way the line travels at the point
    node: tuple[int, int]  # the grid node at the far end of the stub


def _arrive(point: tuple[float, float], d: int) -> _Slot:
    """A slot where a line arrives travelling in direction d."""
    x, y = point
    if d == E:
        node = (round(_snap_down(x - 12) / GRID), round(y / GRID))
    elif d == W:
        node = (round(_snap_up(x + 12) / GRID), round(y / GRID))
    elif d == S:
        node = (round(x / GRID), round(_snap_down(y - 12) / GRID))
    else:
        node = (round(x / GRID), round(_snap_up(y + 12) / GRID))
    return _Slot(point, d, node)


def _leave(point: tuple[float, float], d: int, length: float = 12.0) -> _Slot:
    """A slot where a line leaves travelling in direction d."""
    x, y = point
    if d == E:
        node = (round(_snap_up(x + length) / GRID), round(y / GRID))
    elif d == W:
        node = (round(_snap_down(x - length) / GRID), round(y / GRID))
    elif d == S:
        node = (round(x / GRID), round(_snap_up(y + length) / GRID))
    else:
        node = (round(x / GRID), round(_snap_down(y - length) / GRID))
    return _Slot(point, d, node)


def _node_xy(node: tuple[int, int]) -> tuple[float, float]:
    return node[0] * GRID, node[1] * GRID


@dataclass
class _Gate:
    kind: str  # "and" or "or"
    cx: float
    cy: float
    vertical: bool
    inputs: list[_Slot] = field(default_factory=list)
    used_in: int = 0
    used_out: int = 0
    claimed: set[int] = field(default_factory=set)
    out_slots: list[_Slot] = field(default_factory=list)
    target: str = ""  # the block it feeds, for the title

    def in_slot(self) -> _Slot:
        """The next free input point: left, top, bottom, then stacked on the entry side."""
        k = self.used_in
        while k in self.claimed:
            k += 1
        self.used_in = k + 1
        return self.slot_at(k)

    def claim(self, k: int) -> _Slot:
        """Reserve input point ``k`` for a wire that was routed by hand."""
        self.claimed.add(k)
        return self.slot_at(k)

    def slot_at(self, k: int) -> _Slot:
        r = GATE_R
        if not self.vertical:
            sides = [(-r, 0.0, E), (0.0, -r, S), (0.0, r, N)]
            if k < 3:
                dx, dy, d = sides[k]
                return _arrive((self.cx + dx, self.cy + dy), d)
            off = _stack(k - 3)
            return _arrive((self.cx - math.sqrt(max(r * r - off * off, 1.0)), self.cy + off), E)
        sides = [(0.0, -r, S), (-r, 0.0, E), (r, 0.0, W)]
        if k < 3:
            dx, dy, d = sides[k]
            return _arrive((self.cx + dx, self.cy + dy), d)
        off = _stack(k - 3)
        return _arrive((self.cx + off, self.cy - math.sqrt(max(r * r - off * off, 1.0))), S)

    def out_slot(self) -> _Slot:
        """The next free output point: forward, then the two sides, then stacked."""
        k = self.used_out
        self.used_out += 1
        r = GATE_R
        if not self.vertical:
            sides = [(r, 0.0, E), (0.0, -r, N), (0.0, r, S)]
            if k < 3:
                dx, dy, d = sides[k]
                return _leave((self.cx + dx, self.cy + dy), d, 16.0 if d == E else 9.0)
            off = _stack(k - 3)
            return _leave(
                (self.cx + math.sqrt(max(r * r - off * off, 1.0)), self.cy + off), E, 16.0
            )
        sides = [(0.0, r, S), (-r, 0.0, W), (r, 0.0, E)]
        if k < 3:
            dx, dy, d = sides[k]
            return _leave((self.cx + dx, self.cy + dy), d, 16.0 if d == S else 9.0)
        off = _stack(k - 3)
        return _leave((self.cx + off, self.cy + math.sqrt(max(r * r - off * off, 1.0))), S, 16.0)


def _stack(k: int) -> float:
    """Offsets 8, -8, 16, -16 ... from the centre outward."""
    return float((k // 2 + 1) * 8 * (1 if k % 2 == 0 else -1))


@dataclass
class _Block:
    id: str
    number: str
    op: str
    title: str
    group: int
    level: str | None = None
    kind: str = "step"  # "step" or "fold"
    ids: list[str] = field(default_factory=list)
    notation: list[Line] = field(default_factory=list)
    key: str = ""
    text: str = ""
    pointwise: bool = False
    steps: int = 0
    span: str = ""
    leaves: list[Line] = field(default_factory=list)
    leaves_text: str = ""
    notes: list[str] = field(default_factory=list)
    always: set[str] = field(default_factory=set)  # caveats and change words: every detail level
    band: int = 0
    x: float = 0.0
    y: float = 0.0
    w: float = BLOCK_W
    h: float = 0.0
    title_lines: list[str] = field(default_factory=list)
    key_lines: list[str] = field(default_factory=list)
    pointwise_h: float = 0.0
    note_h: float = 0.0
    ports: int = 0
    entry: _Slot | None = None
    gate: _Gate | None = None
    gate2: _Gate | None = None
    badge: float = 0.0  # height kept free under the card for its run-record badge

    @property
    def box(self) -> Box:
        return Box(self.x, self.y, self.w, self.h)

    @property
    def is_data(self) -> bool:
        return self.op == "load"


@dataclass
class _Bundle:
    """One array leaving one block: one label, one trunk, one leg to each reader."""

    index: int
    source: str
    arrays: tuple[str, ...]
    readers: list[str]
    lines: list[Line]
    sizes: str
    dims: list[str]
    label_w: float = 0.0
    label_h: float = 0.0
    port: _Slot | None = None
    stub: tuple[int, int] = (0, 0)
    gate: _Gate | None = None
    gate_members: list[str] = field(default_factory=list)
    label_side: int = 1
    label_dy: float = 0.0  # shift of the label out of a badge band


@dataclass
class _Note:
    number: int
    ref: str
    text: str


# ---------------------------------------------------------------------------- the layout


@register("mission")
class Mission(Layout):
    """Mission sheet: one block per step, levels as columns, function groups as frames."""

    supports = {"flow"}
    families = frozenset({"patent"})
    options = {"placement": "flow"}

    def _placement(self) -> str:
        placement = str(self.opt["placement"])
        if placement not in ("flow", "spine"):
            raise ValueError(f"placement must be 'flow' or 'spine', not {placement!r}")
        return placement

    def build(self, model: SemanticModel, *, detail: str, theme: Theme) -> Scene:
        if self._placement() == "spine":
            return patentflow.build(model, theme, detail=detail, width=self.width)
        return _Builder(self, model, detail, theme).build()


class _Builder:
    def __init__(self, layout: Mission, model: SemanticModel, detail: str, theme: Theme) -> None:
        self.layout = layout
        self.model = model
        self.detail = detail
        self.full = detail == "full"
        self.theme = theme
        self.patent = theme.family in layout.families  # no strips, frames, AND gates or sheet
        self.plan = plan_without_guards(plan_for(model))  # a guard is a line of the footer
        self.document = is_document(getattr(model, "plan", None))
        self.records = badge_rows(getattr(model, "plan", None))
        self.scene = Scene(theme=theme, title=model.title)
        self.letters = index_letters(model.dims)
        self.dim_info = {d.name: d for d in model.dims}
        self.blocks: list[_Block] = []
        self.by_id: dict[str, _Block] = {}
        self.owner: dict[str, str] = {}  # step id or array name -> block id
        self.bands: list[str | None] = []
        self.bundles: list[_Bundle] = []
        self.unbound: list[str] = []
        self.narrow = False
        self.grid = _Grid(10, 10)
        self.used_dims: list[str] = []
        self.empty_box = Box(0, 0, 0, 0)

    # ---------------------------------------------------------------- blocks

    def _fold_of(self, node: NodeView) -> dict[str, Any] | None:
        info = node.spec.meta.get("folded") if isinstance(node.spec.meta, dict) else None
        return info if isinstance(info, dict) else None

    def _make_blocks(self) -> None:
        model, plan = self.model, self.plan
        folds = {n.id: (n, self._fold_of(n)) for n in model.nodes if self._fold_of(n)}
        member_of: dict[str, str] = {}
        for fid, (_, info) in folds.items():
            assert info is not None
            for m in info.get("members", []):
                member_of[str(m)] = fid
        made: dict[str, _Block] = {}
        for step in plan.steps:
            owner_id = member_of.get(step.id) or (step.id if step.id in folds else None)
            if owner_id is not None:
                block = made.get(owner_id) or self._fold_block(*folds[owner_id])
                made[owner_id] = block
                if block not in self.blocks:
                    self.blocks.append(block)
                self.owner[step.id] = owner_id
                for o in step.outputs:
                    self.owner[o.name] = owner_id
                continue
            block = self._step_block(step)
            self.blocks.append(block)
            self.owner[step.id] = block.id
            for o in step.outputs:
                self.owner.setdefault(o.name, block.id)
        for fid, (node, info) in folds.items():  # a folded node the plan does not list
            if fid not in made:
                block = self._fold_block(node, info)
                self.blocks.append(block)
        self.by_id = {b.id: b for b in self.blocks}
        for block in self.blocks:
            self.owner.setdefault(block.id, block.id)

    def _step_block(self, step: Any) -> _Block:
        block = _Block(
            id=step.id,
            number=step.number,
            op=str(step.op).lower(),
            title=step.title,
            group=step.group,
            level=step.level,
            pointwise=step.order_statistic is True or self._takes_quantile(step.id),
            key=compact_key(step.config_keys[0]) if step.config_keys else "",
        )
        block.ids = list(dict.fromkeys([step.id, *[o.name for o in step.outputs]]))
        block.text = str(step.formula or "")
        block.notation = self._notation(self._spec_of(block), block.text)
        for nid in block.ids:
            spec = self._node_spec(nid)
            if spec is None:
                continue
            for text in (*spec.notes, *spec.caveats):
                if text not in block.notes:
                    block.notes.append(text)
            block.always.update(spec.caveats)
        return block

    def _takes_quantile(self, node_id: str) -> bool:
        spec = self._node_spec(node_id)
        transform = getattr(spec, "transform", None)
        if getattr(transform, "quantiles", None) is not None:
            return True
        caveats = getattr(spec, "caveats", ())
        return any(str(c).lower().startswith("pointwise") for c in caveats)

    def _node_spec(self, node_id: str) -> Any:
        try:
            return self.model.node(node_id).spec
        except KeyError:
            return None

    def _notation(self, spec: Any, text: str, width: float = 200.0) -> list[Line]:
        if spec is not None:
            rows = formula_rows(spec, width, size=FORMULA, words_size=SIZE["label"], family="sans")
            if rows:
                return rows
        text = (text or "").strip()
        if not text:
            return []
        if _RAW.search(text) and "\n" not in text:
            return flow(_mixed_pieces(text, SIZE["label"]), width)
        piece = math_piece(text, FORMULA, family="sans")
        if piece.is_math:
            return flow([piece], width)
        return flow([text_piece(text, SIZE["label"])], width)

    def _fold_block(self, node: NodeView, info: dict[str, Any] | None) -> _Block:
        info = info or {}
        group = str(info.get("group") or node.spec.group or "0.0")
        number = group if "." in group else f"{group}.0"
        count = int(info.get("steps") or 0)
        members = {str(m) for m in info.get("members", [])}
        levels: list[str] = []
        for step in self.plan.steps:
            if step.id in members and step.level and step.level not in levels:
                levels.append(step.level)
        block = _Block(
            id=node.id,
            number=number,
            op="fold",
            title=str(info.get("title") or node.label),
            group=int(number.split(".")[0]) if number.split(".")[0].isdigit() else 0,
            level=node.spec.level,
            kind="fold",
            steps=count,
            span=(levels[0] if len(levels) == 1 else f"{levels[0]}–{levels[-1]}") if levels else "",
        )
        block.ids = [node.id]
        names: list[str] = []
        pieces: list[Any] = []
        for succ in self.model.successors(node.id):
            if not succ.is_data:
                continue
            idx = ",".join(self._letter(d.name) for d in succ.dims or ())
            symbol = getattr(succ.spec, "symbol", None)
            for d in succ.dims or ():
                if d.name not in names:
                    names.append(d.name)
            if symbol:
                if pieces:
                    pieces.append(text_piece(",", FORMULA, glue=True))
                pieces.append(math_piece(f"{symbol}[{idx}]" if idx else symbol, FORMULA))
        block.leaves = flow(pieces, 200.0) if pieces else []
        block.leaves_text = ", ".join(names)
        for name in names:
            self._use_dim(name)
        return block

    def _letter(self, name: str) -> str:
        return self.letters.get(name) or (name[:1] or "?")

    def _use_dim(self, name: str) -> None:
        if name not in self.used_dims:
            self.used_dims.append(name)

    # ---------------------------------------------------------------- bands

    def _bands(self) -> None:
        blocks = self.blocks
        if not any(b.level for b in blocks):
            self.bands = [None]
            for b in blocks:
                b.band = 0
            return
        level: dict[str, str | None] = {b.id: b.level for b in blocks}
        if self.document:  # run order reads top to bottom: no level takes the band of the last
            carried: str | None = None  # step before it that has one, never one below a later step
            steps = sorted((s for s in self.plan.steps if s.n is not None), key=lambda s: s.n or 0)
            for step in steps:
                block = self.owner.get(step.id)
                if block is None or block not in level:
                    continue
                if level[block] is None:
                    level[block] = carried
                else:
                    carried = level[block]
            first = next(
                (level[b] for b in (self.owner.get(s.id) for s in steps) if b and level.get(b)),
                None,
            )
            for step in steps:  # a step before the first level takes that level
                block = self.owner.get(step.id)
                if block in level and level[block] is None:
                    level[block] = first
        readers: dict[str, list[str]] = {}
        for step in self.plan.steps:
            reader = self.owner.get(step.id)
            for name in step.inputs:
                producer = self.owner.get(name)
                if reader and producer and producer != reader:
                    readers.setdefault(producer, []).append(reader)
        for _ in range(len(blocks) + 1):  # an input takes the band of its first reader
            changed = False
            for b in blocks:
                if level[b.id] is None and b.is_data:
                    found = next((level[r] for r in readers.get(b.id, []) if level[r]), None)
                    if found:
                        level[b.id] = found
                        changed = True
            if not changed:
                break
        present = [lv for lv in ("D1", "D2", "D3") if any(level[b.id] == lv for b in blocks)]
        if any(level[b.id] is None for b in blocks):
            present.append(UNKNOWN)
        self.bands = list(present)
        for b in blocks:
            b.level = level[b.id]
            b.band = present.index(level[b.id] or UNKNOWN)

    # ---------------------------------------------------------------- edges

    def _make_bundles(self) -> None:
        plan = self.plan
        producers: dict[str, list[tuple[Any, Any]]] = {}
        for step in plan.steps:
            for o in step.outputs:
                producers.setdefault(o.name, []).append((step, o))
        raw: dict[tuple[str, str], list[str]] = {}
        for step in plan.steps:
            reader = self.owner.get(step.id)
            if reader is None:
                continue
            for name in step.inputs:
                for pstep, _ in producers.get(name, []):
                    source = self.owner.get(pstep.id)
                    if source is None or source == reader:
                        continue
                    key = (source, name)
                    raw.setdefault(key, [])
                    if reader not in raw[key]:
                        raw[key].append(reader)
        order = {b.id: i for i, b in enumerate(self.blocks)}
        entries = sorted(raw.items(), key=lambda kv: (order[kv[0][0]], kv[0][1]))
        merged: dict[tuple[str, str], _Bundle] = {}
        for (source, name), readers in entries:
            folded = self.by_id[source].kind == "fold" or any(
                self.by_id[r].kind == "fold" for r in readers
            )
            if folded and len(readers) == 1:
                key = (source, readers[0])
                if key in merged:
                    merged[key].arrays += (name,)
                    continue
            bundle = _Bundle(len(self.bundles), source, (name,), list(readers), [], "", [])
            self.bundles.append(bundle)
            if folded and len(readers) == 1:
                merged[(source, readers[0])] = bundle
        for bundle in self.bundles:
            self._label(bundle, producers)

    def _label(self, bundle: _Bundle, producers: dict[str, list[tuple[Any, Any]]]) -> None:
        pieces: list[Any] = []
        sizes: list[str] = []
        for name in bundle.arrays:
            outs = [
                o for ps, o in producers.get(name, []) if self.owner.get(ps.id) == bundle.source
            ]
            out = outs[0] if outs else None
            dims = [d.name for d in out.dims] if out is not None else []
            known = [d.size_text if d.ragged_over else d.size for d in out.dims] if out else []
            for d in dims:
                if d not in bundle.dims:
                    bundle.dims.append(d)
                    self._use_dim(d)
            idx = ",".join(self._letter(d) for d in dims)
            for kind, sym in self._symbols(name, out):
                if pieces:
                    pieces.append(text_piece(",", FORMULA, glue=True))
                if kind == "math":
                    if self.document and idx and re.search(r"[_^]\w$", sym):
                        sym = "{" + sym + "}"  # an operator with a subscript keeps its index set
                    pieces.append(math_piece(f"{sym}[{idx}]" if idx else sym, FORMULA))
                else:
                    text = f"{sym} [{idx}]" if idx else sym
                    pieces.append(text_piece(text, SIZE["label"]))
            if dims:
                sizes.append(self._size_line(known))
        bundle.lines = flow(pieces, LABEL_CAP) if pieces else []
        if len(bundle.lines) == 1 and bundle.lines[0].width > 120 and len(bundle.arrays) == 1:
            bundle.lines = self._split_label(bundle.lines[0])
        bundle.sizes = ", ".join(sizes) if self.full else ""
        bundle.label_w = max((ln.width for ln in bundle.lines), default=0.0)
        if bundle.sizes:
            bundle.label_w = max(bundle.label_w, text_width(bundle.sizes, SIZE["small"], "mono"))
        bundle.label_h = sum(max(ln.ascent + ln.descent, 14.0) + 4 for ln in bundle.lines)

    @staticmethod
    def _size_line(known: list[int | str | None]) -> str:
        """``24,378 × 80 × 15``, ``?`` for an unknown size, ``ragged by …`` for a ragged one.

        A long line keeps its ends.
        """
        items = [v if isinstance(v, str) else f"{v:,}" if v is not None else UNKNOWN for v in known]
        text = " × ".join(items)
        if text_width(text, SIZE["small"], "mono") > LABEL_CAP and len(items) > 5:
            text = " × ".join([*items[:3], "…", *items[-2:]]) + f" ({len(items)} indices)"
        return text

    def _symbols(self, name: str, out: Any) -> list[tuple[str, str]]:
        """``("math", tex)`` or ``("text", words)`` for each array written under ``name``.

        The spec node's own symbol first, then the plan's symbol as notation, then the
        node's short name or label. A code id is never printed.
        """
        spec = self._node_spec(name)
        raw = str(getattr(spec, "symbol", None) or "")
        parts = [q.strip() for q in raw.split(",\\ ") if q.strip()]
        if parts and all(is_math(q) for q in parts):
            return [("math", q) for q in parts]
        plan_parts = [q.strip() for q in (out.symbol or "").split(",") if q.strip()] if out else []
        found = [_tex_of_plain(q) if _RAW.search(q) else q for q in plan_parts]
        if found and all(is_math(q) for q in found):
            return [("math", q) for q in found]
        words = str(getattr(spec, "short", None) or getattr(spec, "label", None) or "")
        words = words.split(" · ")[0].strip()
        return [("text", words or name)]

    @staticmethod
    def _split_label(line: Line) -> list[Line]:
        """Break a long label before its index set: the symbol, then ``[r,t,b]``."""
        text = line.text
        head, bracket, tail = text.partition("[")
        if not bracket or not head or "," in head:
            return [line]
        return [
            Line((math_piece(head, FORMULA),)),
            Line((math_piece(f"[{tail}", FORMULA),)),
        ]

    def _groups_of(self, block_id: str, kinds: tuple[str, ...]) -> list[Any]:
        ids = set(self.by_id[block_id].ids)
        return [g for g in self.model.groups if g.kind in kinds and ids & set(g.members)]

    def _plan_gates(self) -> None:
        """Decide where gates stand: at joins of two or more inputs and at group branches."""
        incoming: dict[str, list[_Bundle]] = {}
        for b in self.bundles:
            for r in b.readers:
                incoming.setdefault(r, []).append(b)
        self.joins: dict[str, list[tuple[str, list[_Bundle]]]] = {}
        for reader, bundles in incoming.items():
            if len(bundles) < 2:
                continue
            by_group: dict[str, list[_Bundle]] = {}
            for b in bundles:
                for g in self._groups_of(b.source, ("one_of",)):
                    by_group.setdefault(g.id, []).append(b)
            alts = [v for v in by_group.values() if len(v) >= 2]
            if alts and len(alts[0]) == len(bundles):
                self.joins[reader] = [("or", bundles)]
            elif alts:
                rest = [b for b in bundles if b not in alts[0]]
                self.joins[reader] = [("or", alts[0]), ("and", rest)]
            else:
                self.joins[reader] = [("and", bundles)]
        for b in self.bundles:
            if len(b.readers) < 2:
                continue
            seen: dict[str, list[str]] = {}
            kind_of: dict[str, str] = {}
            for r in b.readers:
                for g in self._groups_of(r, ("one_of", "each_of")):
                    seen.setdefault(g.id, []).append(r)
                    kind_of[g.id] = "or" if g.kind == "one_of" else "and"
            for gid, members in seen.items():
                if len(members) >= 2:
                    b.gate_members = members
                    b.gate = _Gate(kind_of[gid], 0.0, 0.0, False)
                    break

    def _column(self, band: int) -> list[_Block]:
        """The blocks of one column from top to bottom, as the layout stacks them."""
        return [
            b
            for number in self._group_order()
            for b in self.blocks
            if b.group == number and b.band == band
        ]

    def _plan_wraps(self) -> None:
        """Choose, before the layout, where each wire across a column runs, and make room.

        A block reads from the left and hands on to the right. A wire between two blocks of one
        column leaves to the right, runs down a lane, crosses to the left in the gap between two
        blocks and enters its reader from the left. The right runs and the left runs of two wires
        must nest, so the choice of gaps decides whether any wires cross. The search is exact on
        small sheets. Each gap holds as many tracks as the plan needs, up to four.
        """
        self.wrap_in: dict[str, list[_Bundle]] = {}
        self.wrap_plan: dict[tuple[int, str], tuple[str, str]] = {}
        self.wrap_lanes: dict[int, int] = {}
        self.left_lanes: dict[int, int] = {}
        self.block_gap = BLOCK_GAP
        self.frame_gap = FRAME_GAP
        bands = sorted({b.band for b in self.blocks})
        loads = 0
        for band in bands:
            column = self._column(band)
            pos = {b.id: n for n, b in enumerate(column)}
            wires: list[tuple[_Bundle, str, int, int]] = []
            seen: dict[str, int] = {}
            for bd in sorted(self.bundles, key=lambda x: x.index):
                if bd.gate is not None or self.by_id[bd.source].band != band:
                    continue
                for r in bd.readers:
                    joins = self.joins.get(r)
                    if r not in pos or (joins and len(joins) > 1) or pos[r] <= pos[bd.source]:
                        continue
                    if seen.get(r, 0) >= (4 if joins else 1):
                        continue
                    seen[r] = seen.get(r, 0) + 1
                    wires.append((bd, r, pos[bd.source], pos[r]))
            wires.sort(key=lambda w: (w[2], w[0].index, w[1]))
            if not wires:
                continue
            chosen = _plan_gaps(wires, {r: bool(self.joins.get(r)) for _, r, _, _ in wires})
            if chosen is None:
                continue
            for (bd, r, _, _), (k, slot) in zip(wires, chosen, strict=True):
                self.wrap_plan[(bd.index, r)] = (column[k + 1].id, slot)
                self.wrap_in.setdefault(r, []).append(bd)
            self.wrap_lanes[band] = len({w[0].index for w in wires})
            self.left_lanes[band] = sum(1 for _, side in chosen if side != "top")
            counts: dict[int, int] = {}
            for k, _ in chosen:
                counts[k] = counts.get(k, 0) + 1
            loads = max(loads, max(counts.values()))
        if loads:
            room = WIRE_LANE * (loads - 1) + 24.0
            self.block_gap = max(BLOCK_GAP, room)
            self.frame_gap = max(FRAME_GAP, room)
        self._plan_spine()

    def _plan_spine(self) -> None:
        """Decide whether a one-column sheet puts its gates on a spine above their blocks.

        Each block with inputs gets a gate straight above it, and a short drop into its top.
        Every wire reaches a gate from the right, down a lane beside the column.
        """
        self.spine = False
        self.spine_x = 0.0
        self.spine_taps: list[tuple[float, float]] = []
        self.spine_in: dict[str, list[_Bundle]] = {}
        if len({b.band for b in self.blocks}) != 1 or not self.bundles:
            return
        if any(b.kind != "step" for b in self.blocks) or any(bd.gate for bd in self.bundles):
            return
        if any(len(v) > 1 for v in self.joins.values()):
            return
        pos = {b.id: n for n, b in enumerate(self._column(self.blocks[0].band))}
        for bd in sorted(self.bundles, key=lambda x: x.index):
            for r in bd.readers:
                if r not in pos or bd.source not in pos or pos[r] <= pos[bd.source]:
                    return
                self.spine_in.setdefault(r, []).append(bd)
        self.spine = True
        self.wrap_in, self.wrap_plan, self.wrap_lanes, self.left_lanes = {}, {}, {}, {}
        gated = any(len(v) > 1 for v in self.spine_in.values())
        self.block_gap = SPINE_GATED_GAP if gated else SPINE_PLAIN_GAP
        self.frame_gap = FRAME_GAP
        # lanes: the deepest stretch of trunks that overlap, counted along the column
        spans = []
        for bd in self.bundles:
            ends = [2 * pos[r] for r in bd.readers]
            spans.append((2 * pos[bd.source] + 1, max(ends)))
        depth = 0
        for k in range(2 * len(pos) + 2):
            depth = max(depth, sum(1 for a, b in spans if a - 1 <= k <= b))
        self.wrap_lanes = {self.blocks[0].band: depth}

    # ---------------------------------------------------------------- measuring

    def _measure(self) -> None:
        for b in self.blocks:
            self._measure_block(b, BLOCK_W)

    def _need(self, b: _Block) -> float:
        """The width the content wants: at least the block width, at most the cap."""
        w = text_width(b.number, SIZE["label"], "mono") + text_width(
            b.op if b.kind == "step" else f"{b.steps} steps", SIZE["small"], "mono"
        )
        w += 40 + (text_width(b.span, SIZE["small"], "mono") + 8 if b.span else 0)
        if b.pointwise:
            w = max(w, text_width("pointwise, not additive", SIZE["small"]) + 16)
        if self.full:
            for ln in [*b.notation, *b.leaves]:
                w = max(w, ln.width + 16)
        return min(max(w, BLOCK_W), BLOCK_CAP)

    def _measure_block(self, b: _Block, width: float) -> None:
        b.w = width
        inner = width - 2 * PAD
        b.title_lines = wrap(b.title, inner, SIZE["label"]) or [""]
        h = 20.0 + 20.0 + 15.0 * (len(b.title_lines) - 1)
        if self.full:
            if b.kind == "step":
                source = self._spec_of(b)
                b.notation = self._notation(source, b.text, inner)
                if b.notation:
                    lh = lines_height(b.notation, 18.0)
                    first = max(17.0, 4.0 + b.notation[0].ascent)
                    h += max(24.0, first + lh - 12.0)
            if b.kind == "step" and b.key:
                b.key_lines = wrap(b.key, inner, SIZE["small"], "mono")
                h += 20.0 + 14.0 * (len(b.key_lines) - 1)
        if b.kind == "fold":
            b.key_lines = []
            if self.full and b.leaves:
                b.leaves = flow(self._leaf_pieces(b), inner)
                h += max(24.0, 17.0 + lines_height(b.leaves, 18.0) - 12.0)
            elif b.leaves_text:
                b.key_lines = wrap(b.leaves_text, inner, SIZE["label"])
                h += 4.0 + 16.0 * len(b.key_lines)
        if b.pointwise:
            h += 20.0
        h += 4.0
        b.h = max(h, 44.0)

    def _spec_of(self, b: _Block) -> Any:
        spec = self._node_spec(b.id)
        if getattr(spec, "kind", "") == "op" and getattr(spec, "formula", None) is not None:
            return spec
        return None

    def _leaf_pieces(self, b: _Block) -> list[Any]:
        pieces: list[Any] = []
        for succ in self.model.successors(b.id):
            if not succ.is_data:
                continue
            symbol = getattr(succ.spec, "symbol", None)
            if not symbol:
                continue
            idx = ",".join(self._letter(d.name) for d in succ.dims or ())
            if pieces:
                pieces.append(text_piece(",", FORMULA, glue=True))
            pieces.append(math_piece(f"{symbol}[{idx}]" if idx else symbol, FORMULA))
        return pieces

    # ---------------------------------------------------------------- the build

    def build(self) -> Scene:
        self._make_blocks()
        self._bands()
        self._make_bundles()
        self._plan_gates()
        self._plan_wraps()
        self._measure()
        want = self.layout.width
        full_w = self._natural_width()
        limit = float(want) if want is not None else MAX_WIDTH
        self.narrow = full_w > limit
        if self.narrow:
            self.wrap_in = {}
            self.wrap_plan = {}
            self.wrap_lanes = {}
            self.left_lanes = {}
            self.spine = False
            self.spine_in = {}
            self.block_gap = BLOCK_GAP
            self.frame_gap = FRAME_GAP
        total = limit if self.narrow else full_w
        if self.narrow:
            self._place_narrow(total)
        else:
            self._place_columns()
        return self._draw(total)

    # ---------------------------------------------------------------- columns

    def _col_widths(self) -> list[float]:
        out: list[float] = []
        for i in range(len(self.bands)):
            w = BLOCK_W
            for b in self.blocks:
                if b.band == i:
                    w = max(w, self._need(b))
            out.append(w)
        return out

    def _gutters(self, widths: list[float]) -> list[float]:
        gaps: list[float] = []
        n = len(widths)
        for i in range(max(n - 1, 0)):
            label = 0.0
            lanes = 0
            branch = False
            for bd in self.bundles:
                a = self.by_id[bd.source].band
                cols = [self.by_id[r].band for r in bd.readers]
                if a == i:
                    label = max(label, bd.label_w)
                    branch = branch or bd.gate is not None
                if any(a <= i < c for c in cols):
                    lanes += 1
            gated = any(r in self.joins and self.by_id[r].band == i + 1 for r in self.joins)
            nested = any(len(v) > 1 and self.by_id[r].band == i + 1 for r, v in self.joins.items())
            need = 24.0 + label + 12.0 + (42.0 if branch else 0.0)
            need += (54.0 + (56.0 if nested else 0.0)) if gated else 24.0
            need += GROUP_PAD
            more = self.wrap_lanes.get(i, 0) + self.left_lanes.get(i + 1, 0) - 2
            need += WIRE_LANE * max(more, 0)
            gaps.append(max(64.0, need) + 8.0 * min(lanes, 4))
        return gaps

    def _natural_width(self) -> float:
        widths = self._col_widths()
        gaps = self._gutters(widths)
        body = sum(widths) + sum(gaps) + 2 * GROUP_PAD + self._lead() + self._trail()
        return max(2 * MARGIN + body, 2 * MARGIN + TB_W + 32 + 200)

    def _lead(self) -> float:
        """Room left of the first column for the gates of its blocks."""
        if self.spine:
            return 0.0
        joins = [v for r, v in self.joins.items() if self.by_id[r].band == 0]
        lanes = WIRE_LANE * max(self.left_lanes.get(0, 0) - 1, 0)
        if not joins:
            lead = 34.0 - GROUP_PAD + lanes if self.left_lanes.get(0) else 0.0
            return lead
        lead = 72.0 + (56.0 if any(len(v) > 1 for v in joins) else 0.0)
        return max(lead, 66.0 - GROUP_PAD + lanes)

    def _trail(self) -> float:
        """Room right of the last column for labels of edges that leave it."""
        last = len(self.bands) - 1
        labels = [bd.label_w for bd in self.bundles if self.by_id[bd.source].band == last]
        lanes = WIRE_LANE * max(self.wrap_lanes.get(last, 0) - 1, 0)
        return (GROUP_PAD + 8.0 + max(labels) + 24.0 + lanes) if labels else 0.0

    def _group_order(self) -> list[int]:
        return sorted({b.group for b in self.blocks})

    def _group_title(self, number: int) -> str:
        for g in self.plan.groups:
            if g.number == number:
                return _sentence_case(str(g.title))
        return ""

    def _frame_text(self, k: int) -> str:
        """The label of frame ``k``, ``2.0  Aggregate``. ``, continued`` after a first band."""
        number = self.frames[k][0]
        text = f"{number}.0  {self._group_title(number)}".rstrip()
        if any(f[0] == number for f in self.frames[:k]):
            text += ", continued"
        return text

    def _place_columns(self) -> None:
        widths = self._col_widths()
        gaps = self._gutters(widths)
        x = MARGIN + GROUP_PAD + self._lead()
        self.col_x: list[float] = []
        for i, w in enumerate(widths):
            self.col_x.append(x)
            x += w + (gaps[i] if i < len(gaps) else 0.0)
        self.col_w = widths
        for b in self.blocks:
            b.x = self.col_x[b.band]
            self._measure_block(b, widths[b.band])
        self.strip_y = 0.0  # set by the caller once the head height is known
        self.frames: list[tuple[int, int, int, float, float]] = []  # group, col a, col b, y, h

    def _stack_columns(self, top: float) -> float:
        """Place blocks and frames from ``top``. Return the y under the lowest frame."""
        n = len(self.bands)
        bottoms = [top] * n
        self.frames = []
        for number in self._group_order():
            members = [b for b in self.blocks if b.group == number]
            cols = sorted({b.band for b in members})
            a, z = cols[0], cols[-1]
            y0 = max(bottoms[a : z + 1])
            if y0 > top:
                y0 += self.frame_gap
            heights = {}
            for c in cols:
                col_blocks = [b for b in members if b.band == c]
                cursor = y0 + self._group_top(col_blocks[0])
                last_gap = self.block_gap
                for k, b in enumerate(col_blocks):
                    self._ports_height(b)
                    last_gap = (
                        self._gap_above(col_blocks[k + 1])
                        if k + 1 < len(col_blocks)
                        else self.block_gap
                    )
                    b.y = cursor
                    b.badge = self._badge_h(b, b.w)
                    cursor += b.h + b.badge + last_gap
                heights[c] = cursor - last_gap + GROUP_PAD - y0
            h = max(heights.values())
            folded = len(members) == 1 and members[0].kind == "fold"
            if folded:
                members[0].y = y0
                h = members[0].h
            for c in range(a, z + 1):
                bottoms[c] = y0 + h
            self.frames.append((number, a, z, y0, 0.0 if folded else h))
        return max(bottoms)

    def _gap_above(self, b: _Block) -> float:
        """The gap above a block. A block with a gate on the spine needs room for it."""
        if not self.spine:
            return self.block_gap
        incoming = self.spine_in.get(b.id)
        if not incoming:
            return BLOCK_GAP
        return SPINE_GATED_GAP if len(incoming) > 1 else SPINE_PLAIN_GAP

    def _group_top(self, first: _Block) -> float:
        """Room above the first block of a frame: the label, and a gate when it has inputs."""
        if not self.spine or first.id not in self.spine_in:
            return GROUP_TOP
        return SPINE_FIRST_GATED if len(self.spine_in[first.id]) > 1 else SPINE_FIRST_PLAIN

    def _badge_h(self, b: _Block, width: float) -> float:
        """The band under a card for its badge. Zero without step records."""
        if not self.records:
            return 0.0
        return max(
            (badge_band(self.records.get(i), width, self.detail) for i in (b.id, *b.ids)),
            default=0.0,
        )

    def _port_offsets(self, outs: list[_Bundle]) -> list[float]:
        """Heights of the exit points on the right side of a block, from its top."""
        out: list[float] = []
        cursor = 24.0
        for bd in outs:
            above = 4.0 + max(bd.label_h, 18.0)
            rel = _snap_up(max(cursor + above, 28.0))
            out.append(rel)
            cursor = rel + (18.0 if bd.sizes else 6.0) + 4.0
        return out

    def _ports_height(self, b: _Block) -> None:
        """Grow a block so each array leaving it has room for its label beside the block."""
        outs = [bd for bd in self.bundles if bd.source == b.id]
        if outs and not self.narrow:
            b.h = max(b.h, self._port_offsets(outs)[-1] + 12.0)

    # ---------------------------------------------------------------- narrow

    def _place_narrow(self, total: float) -> None:
        cw = total - 2 * MARGIN - LABEL_COL - LANES
        self.content_x = MARGIN + LABEL_COL
        self.content_w = cw
        self.per_row = 2 if total < 900 else 3
        bw = (cw - 2 * GROUP_PAD - 16.0 * (self.per_row - 1)) / self.per_row
        self.block_w = bw
        for b in self.blocks:
            self._measure_block(b, bw)

    def _stack_rows(self, top: float) -> float:
        """Place bands as rows. Return the y under the last band."""
        y = top
        self.band_rows: list[tuple[int, float, float]] = []
        self.frames = []
        for i in range(len(self.bands)):
            members_band = [b for b in self.blocks if b.band == i]
            if not members_band:
                continue
            band_top = y
            y += 16.0
            first_frame = True
            for number in self._group_order():
                members = [b for b in members_band if b.group == number]
                if not members:
                    continue
                if not first_frame:
                    y += FRAME_GAP
                first_frame = False
                y0 = y
                single = len(members) == 1 and members[0].kind == "fold"
                rows = [members[k : k + self.per_row] for k in range(0, len(members), self.per_row)]
                cursor = y0 + (0.0 if single else GROUP_TOP)
                below_prev = 0.0
                for r_i, r in enumerate(rows):
                    above = self._row_above(r)
                    above += 14.0 if (r_i == 0 and above) else 0.0
                    cursor += above + (max(BLOCK_GAP, below_prev) if r_i else 0.0)
                    for k, b in enumerate(r):
                        b.y = cursor
                        b.x = self.content_x + GROUP_PAD + k * (self.block_w + 16.0)
                    for b in r:
                        b.badge = self._badge_h(b, b.w)
                    cursor += max(b.h for b in r) + max(b.badge for b in r)
                    below_prev = self._row_below(r)
                if single:
                    members[0].y = y0
                    cursor = y0 + members[0].h
                else:
                    cursor += max(GROUP_PAD, self._row_labels(rows[-1]) + 8.0)
                self.frames.append((number, i, i, y0, 0.0 if single else cursor - y0))
                y = cursor
            y += 16.0
            self.band_rows.append((i, band_top, y))
            y += 4.0
        return y - 4.0

    def _row_above(self, row: list[_Block]) -> float:
        """Space above a row that a join gate sits in."""
        extra = 0.0
        for b in row:
            join = self.joins.get(b.id)
            if join:
                extra = max(extra, 38.0 + (56.0 if len(join) > 1 else 0.0))
        return extra

    def _row_labels(self, row: list[_Block]) -> float:
        """Height under a row that its edge labels take, so none sits on a frame line."""
        need = 0.0
        for b in row:
            for bd in self.bundles:
                if bd.source == b.id:
                    need = max(need, 8.0 + bd.label_h + (16.0 if bd.sizes else 0.0))
        return need

    def _row_below(self, row: list[_Block]) -> float:
        """Space under a row that a label or a branch gate needs."""
        need = BLOCK_GAP
        for b in row:
            for bd in self.bundles:
                if bd.source != b.id:
                    continue
                need = max(need, 16.0 + bd.label_h + (14.0 if bd.sizes else 0.0) + 8.0)
                if bd.gate is not None:
                    need = max(need, 70.0)
        return need

    # ---------------------------------------------------------------- the head

    def _head(self, total: float) -> float:
        scene, theme, model = self.scene, self.theme, self.model
        c = theme.colors
        inner = total - 2 * MARGIN
        y = title_block(scene, model, theme, x=MARGIN, y=40, width=inner, detail=self.detail)
        keys = scene.group(role="key")
        if not self.patent and any(b.level for b in self.blocks):
            y -= 6
            words = LEVEL_KEY
            if UNKNOWN in self.bands:
                words = words[:-1] + " · ? level not stated."
            if any(b.is_data and b.level and self._declared(b) is None for b in self.blocks):
                words += " Inputs without a level sit in the band of their first step."
            if to_legend(words, *self._level_notes()):  # a preset keeps the level scale out
                y += 6
            else:
                for line in wrap(words, inner, SIZE["small"]):
                    keys.text(MARGIN, y, line, size=SIZE["small"], fill=c.muted)
                    y += 14
                for note in self._level_notes():
                    for nline in note_lines(note, inner, size=SIZE["small"]):
                        nline.draw(keys, MARGIN, y, fill=c.muted)
                        y += 14
                y += 2
        entries = index_entries(self.model, self.plan)
        if entries:
            stated = stated_roles(self.model, self.plan)
            y = index_key(keys, entries, self.theme, x=MARGIN, y=y + 14, width=inner, stated=stated)
            y -= 14
        return y + 8

    def _declared(self, b: _Block) -> str | None:
        for step in self.plan.steps:
            if step.id == b.id:
                return step.level
        return b.level

    def _level_notes(self) -> list[str]:
        return [n for n in self.model.spec.notes if n.startswith("Level scale:")]

    @staticmethod
    def _short(label: str | None, name: str) -> str:
        """The name of a dimension for the key: the first clause of its label, else its name."""
        head = (label or "").split(".")[0].split("(")[0].strip()
        return head if 0 < len(head) <= 28 else name

    def _dim_key(self, canvas: Canvas, x: float, y: float, width: float) -> float:
        c = self.theme.colors
        pieces: list[Any] = []
        for k, d in enumerate(self.model.dims):
            if k:
                pieces.append(text_piece("·", SIZE["label"], fill=c.muted))
            if d.role and d.role != "other":
                pieces.append(text_piece(d.role, SIZE["label"], fill=c.muted))
            pieces.append(math_piece(self._letter(d.name), FORMULA, family="sans", fill=c.ink))
            words = self._short(d.label, d.name)
            words = d.name if words == d.name else f"{words} ({d.name})"
            pieces.append(text_piece(words, SIZE["label"], fill=c.muted))
        if not pieces:
            return y
        lines = flow(pieces, width)
        return draw_lines(canvas, lines, x, y + 12, pitch=18.0, fill=c.muted) - 6

    # ---------------------------------------------------------------- drawing

    def _draw(self, total: float) -> Scene:
        scene = self.scene
        y = self._head(total)
        if not self.blocks:
            end = self._empty(y)
        else:
            end = self._stack_rows(y + 8) if self.narrow else self._strips_and_columns(y + 4)
        self._grid_size(total, end)
        self._anchor_ports()
        self._route_all()
        if self.narrow:
            self._draw_bands()
        self._draw_frames()
        self._draw_edges()
        for b in self.blocks:
            self._draw_block(b)
        self._draw_gates()
        y = self._notes_and_sheet(total, end + 32)
        y = self._draw_extra_nodes(total, y + 16)
        y = self._notice(total, y + 16)
        scene.meta["layout"] = "mission"
        scene.meta["bands"] = {b.id: b.band for b in self.blocks}
        scene.desc = (
            f"Functional flow sheet of {self.model.title}: {len(self.blocks)} blocks in "
            f"{len(self.bands)} level bands with {len(self.bundles)} data edges."
        )
        return scene.fit(margin=MARGIN, min_width=total)

    def _empty(self, y: float) -> float:
        """A flow with no step: say so, and keep its nodes findable."""
        text = "The plan holds no steps."
        self.scene.text(MARGIN, y + 20, text, size=SIZE["label"], fill=self.theme.colors.muted)
        self.empty_box = Box(MARGIN, y + 6, text_width(text, SIZE["label"]), 20.0)
        return y + 32

    def _strips_and_columns(self, top: float) -> float:
        c = self.theme.colors
        n = len(self.bands)
        if not self.patent and any(b is not None for b in self.bands):
            strips = self.scene.group(role="level-strips")
            for i, band in enumerate(self.bands):
                x0 = self.col_x[i] - GROUP_PAD
                x1 = (
                    self.col_x[i + 1] - GROUP_PAD - STRIP_GAP
                    if i + 1 < n
                    else self.col_x[i] + self.col_w[i] + GROUP_PAD
                )
                strips.rect(x0, top, x1 - x0, STRIP_H, fill=c.faint)
                if band == UNKNOWN:
                    strips.text(x0 + 8, top + 18, "?", size=SIZE["heading"], fill=c.ink, weight=600)
                    strips.text(
                        x0 + 8 + 14,
                        top + 18,
                        "level not stated",
                        size=SIZE["small"],
                        fill=c.muted,
                    )
                else:
                    strips.text(
                        x0 + 8, top + 18, str(band), size=SIZE["heading"], fill=c.ink, weight=600
                    )
                    strips.text(
                        x0 + 8 + text_width(str(band), SIZE["heading"], "sans", 600) + 10,
                        top + 18,
                        LEVEL_WORDS.get(str(band), ""),
                        size=SIZE["small"],
                        fill=c.muted,
                    )
            top += STRIP_H
        return self._stack_columns(top + self.frame_gap)

    def _draw_bands(self) -> None:
        if self.patent:
            return
        c = self.theme.colors
        g = self.scene.group(role="level-bands")
        left = MARGIN
        width = self.content_w + LABEL_COL + LANES
        math_theme = self.theme.name == "math"
        for k, (i, top, bottom) in enumerate(self.band_rows):
            if not math_theme:
                g.rect(left, top, width, bottom - top, fill=c.faint)
            elif k:
                g.line(left, top, left + width, top, stroke=c.hair, sw=self.theme.strokes.hair)
            band = self.bands[i]
            if band is not None:
                g.text(
                    left + 4,
                    top + 22,
                    str(band),
                    size=SIZE["heading"],
                    fill=c.ink,
                    weight=600,
                )

    def _group_box(self, number: int, a: int, z: int, y: float, h: float) -> Box:
        if self.narrow:
            return Box(self.content_x, y, self.content_w, h)
        x0 = self.col_x[a] - GROUP_PAD
        x1 = self.col_x[z] + self.col_w[z] + GROUP_PAD
        return Box(x0, y, x1 - x0, h)

    def _draw_frames(self) -> None:
        if self.patent:
            return
        c = self.theme.colors
        g = self.scene.group(role="groups")
        for k, (number, a, z, y, h) in enumerate(self.frames):
            if h <= 0:
                continue
            box = self._group_box(number, a, z, y, h)
            frame = g.group(role="group", data={"group": f"{number}.0"})
            frame.rect(
                box.x, box.y, box.w, box.h, stroke=c.hair, sw=1.0, rx=self.theme.radius.group
            )
            text = self._frame_text(k)
            room = box.w - 2 * PAD
            if text_width(text, SIZE["heading"], "sans", 600) <= room:
                lines = [text]  # one text item, so the two spaces after the number stay
            else:
                lines = wrap(text, room, SIZE["heading"], "sans", 600)
            for k, line in enumerate(lines):
                frame.text(
                    box.x + PAD,
                    box.y + 22 + 15 * k,
                    line,
                    size=SIZE["heading"],
                    fill=c.ink,
                    weight=600,
                )

    # ---------------------------------------------------------------- ports and routes

    def _grid_size(self, total: float, end: float) -> None:
        self.grid = _Grid(total + 400, end + 160)
        self.label_right: dict[tuple[int, int], float] = {}
        for b in self.blocks:
            self.grid.block(b.box, 4.0)
            if b.badge:
                self.grid.penalize(Box(b.x, b.y + b.h, b.w, b.badge), 60.0)
        if self.narrow:
            for _, top, _ in self.band_rows:
                self.grid.penalize(Box(MARGIN, top + 4, 34, 26), 40.0)
        for k, (number, a, z, y, h) in enumerate(self.frames):
            if h <= 0:
                continue
            box = self._group_box(number, a, z, y, h)
            room = box.w - 2 * PAD
            lines = wrap(self._frame_text(k), room, SIZE["heading"], "sans", 600) or [""]
            width = min(max(text_width(ln, SIZE["heading"], "sans", 600) for ln in lines) + 8, room)
            # the label row is a keep-out zone: no edge runs through it
            keep = Box(box.x + PAD - 4, box.y + 4, width + 8, 15.0 * len(lines) + 10.0)
            for cell in self.grid._cells(keep, 4.0):
                self.grid.soft[cell] = self.grid.soft.get(cell, 0.0) + 80.0
            self.label_right[(number, a)] = keep.x2
            self.grid.keep_off_line(box, FRAME_CLEAR)
            self.grid.penalize(Box(box.x + 2, box.y + 2, box.w - 4, box.h - 4), 1.0)
            # an edge keeps 8 px from a frame line, except where it must cross it
            for line in (
                Box(box.x, box.y, box.w, 0.0),
                Box(box.x, box.y2, box.w, 0.0),
                Box(box.x, box.y, 0.0, box.h),
                Box(box.x2, box.y, 0.0, box.h),
            ):
                for cell in self.grid._cells(line, 7.9):
                    self.grid.soft[cell] = self.grid.soft.get(cell, 0.0) + 8.0

    def _entry_y(self, b: _Block) -> float:
        return _snap_down(b.y + 36.0)

    def _anchor_ports(self) -> None:
        """Place gates and entry points at the blocks, and exit points on each source."""
        if self.spine:
            self._anchor_spine()
        for b in self.blocks:
            if self.spine:
                break
            joins = self.joins.get(b.id)
            if self.narrow:
                clear = self.label_right.get((b.group, b.band), 0.0) + 16.0
                ex = _snap_down(min(max(b.x + 40.0, clear), b.x + b.w - 24.0))
                if joins:
                    cy = _snap_down(b.y - 39.0)
                    b.gate = _Gate(joins[-1][0], ex, cy, True, target=b.id)
                    if len(joins) > 1:
                        b.gate2 = _Gate(joins[0][0], ex, cy - 56.0, True, target=b.id)
                    b.entry = _Slot((ex, b.y), S, (round(ex / GRID), round((cy + 24) / GRID)))
                else:
                    b.entry = _arrive((ex, b.y), S)
            else:
                ey = self._entry_y(b)
                if joins:
                    cx = _snap_down(b.x - 39.0)
                    b.gate = _Gate(joins[-1][0], cx, ey, False, target=b.id)
                    if len(joins) > 1:
                        b.gate2 = _Gate(joins[0][0], cx - 56.0, ey, False, target=b.id)
                b.entry = _arrive((b.x, ey), E)
        for gate in self._all_gates():
            self.grid.blocked.update(
                self.grid._cells(
                    Box(gate.cx - GATE_R, gate.cy - GATE_R, 2 * GATE_R, 2 * GATE_R), 5.0
                )
            )
        for b in self.blocks:
            outs = [bd for bd in self.bundles if bd.source == b.id]
            self._exit_ports(b, outs)

    def _anchor_spine(self) -> None:
        """Gates and entries on the spine: one x for the column, above each block."""
        first = self.blocks[0]
        sx = first.x + first.w / 2
        sx = max(sx, max(self.label_right.values(), default=0.0) + GATE_R + 8.0)
        sx = min(sx, first.x + first.w - GATE_R - 8.0)
        self.spine_x = sx
        for b in self.blocks:
            incoming = self.spine_in.get(b.id)
            if not incoming:
                continue
            if len(incoming) > 1:
                joins = self.joins.get(b.id)
                kind = joins[-1][0] if joins else "and"
                b.gate = _Gate(kind, sx, b.y - GATE_R - 12.0, False, target=b.id)
            fy = b.y - SPINE_FEED
            b.entry = _Slot((sx, b.y), S, (round(sx / GRID), round(fy / GRID)))

    def _all_gates(self) -> list[_Gate]:
        out: list[_Gate] = []
        for b in self.blocks:
            for g in (b.gate, b.gate2):
                if g is not None:
                    out.append(g)
        for bd in self.bundles:
            if bd.gate is not None:
                out.append(bd.gate)
        return out

    def _exit_ports(self, b: _Block, outs: list[_Bundle]) -> None:
        if not outs:
            return
        if not self.narrow:
            offsets = self._port_offsets(outs)
            for k, (bd, rel) in enumerate(zip(outs, offsets, strict=True)):
                py = _snap_up(b.y + rel)
                if self.spine and k == len(outs) - 1:
                    py = b.y + b.h - SPINE_EXIT
                x = b.x + b.w
                end = x + GROUP_PAD + 8.0 + bd.label_w + 12.0
                bd.port = _leave((x, py), E, end - x)
                if bd.gate is not None:
                    bd.gate.cx = _snap_up(end + GATE_R)
                    bd.gate.cy = py
                    bd.port = _Slot(
                        (x, py), E, (round((bd.gate.cx - GATE_R - 8) / GRID), round(py / GRID))
                    )
                bd.stub = bd.port.node
            return
        n = len(outs)
        for k, bd in enumerate(outs):
            if n == 1:
                px = _snap_down(b.x + 88.0)
            elif n == 2:
                px = _snap_down(b.x + 32.0) if k == 0 else _snap_down(b.x + b.w - 32.0)
            else:
                px = _snap_down(b.x + 24.0 + k * (b.w - 48.0) / (n - 1))
            bd.label_side = -1 if (n == 2 and k == 1) else 1
            py = b.y + b.h
            bd.port = _leave((px, py), S, 16.0)
            if bd.gate is not None:
                bd.gate.vertical = True
                bd.gate.cx = px
                bd.gate.cy = _snap_up(py + 16.0 + GATE_R)
                bd.port = _Slot((px, py), S, (round(px / GRID), round((bd.gate.cy - 24) / GRID)))
            bd.stub = bd.port.node

    def _route_all(self) -> None:
        """Route every edge. Each bundle gets one label stub, then a leg to each reader."""
        self.routes: dict[tuple[int, str], list[list[tuple[float, float]]]] = {}
        self.gate_routes: list[tuple[_Gate, list[tuple[float, float]]]] = []
        self.label_boxes: dict[int, Box] = {}
        self._reserve_labels()
        # gate to block links are straight
        for b in self.blocks:
            if b.gate is None:
                continue
            assert b.entry is not None
            ex, ey = b.entry.point
            if self.spine:
                self.gate_routes.append((b.gate, [(b.gate.cx, b.gate.cy + GATE_R), (ex, ey)]))
                continue
            if b.gate2 is not None:
                a = b.gate2
                if self.narrow:
                    self.gate_routes.append(
                        (a, [(a.cx, a.cy + GATE_R), (b.gate.cx, b.gate.cy - GATE_R)])
                    )
                else:
                    self.gate_routes.append(
                        (a, [(a.cx + GATE_R, a.cy), (b.gate.cx - GATE_R, b.gate.cy)])
                    )
                b.gate.used_in += 1
            if self.narrow:
                self.gate_routes.append((b.gate, [(b.gate.cx, b.gate.cy + GATE_R), (ex, ey)]))
            else:
                self.gate_routes.append((b.gate, [(b.gate.cx + GATE_R, b.gate.cy), (ex, ey)]))
        self._route_wraps()
        gates = self._all_gates()
        base_in = [g.used_in for g in gates]
        best: tuple[tuple[int, int, float], list[_Bundle]] | None = None
        tried: list[_Bundle] | None = None
        for order in self._orders():
            self._reset_routes(gates, base_in)
            for bd in order:
                self._route_bundle(bd)
            tried = order
            score = self._score()
            if best is None or score < best[0]:
                best = (score, order)
            if score[:2] == (0, 0):
                break
        if best is not None and tried is not best[1]:
            self._reset_routes(gates, base_in)
            for bd in best[1]:
                self._route_bundle(bd)

    def _reset_routes(self, gates: list[_Gate], base_in: list[int]) -> None:
        self.routes = {key: [pts] for key, pts in self.wrap_routes.items()}
        self.grid.clear_wires()
        for key, pts in self.wrap_routes.items():
            self.grid.fix(key[0], pts)
        for g, used in zip(gates, base_in, strict=True):
            g.used_in = used
            g.used_out = 0

    def _orders(self) -> list[list[_Bundle]]:
        """Orders to route the bundles in. The first routed take the shortest way."""
        by_id = self.by_id
        base = sorted(
            self.bundles, key=lambda bd: (by_id[bd.source].band, by_id[bd.source].y, bd.index)
        )
        out = [base]
        spans = []
        for bd in base:
            y0 = bd.port.point[1] if bd.port else by_id[bd.source].y
            ends = [e.entry.point[1] for r in bd.readers if (e := by_id[r]).entry]
            spans.append((y0, max(ends, default=y0)))
        ranks = lane_ranks(spans, same_side=True)
        # a short span goes first, so it takes the lane nearest to the figure
        out.append([bd for _, _, bd in sorted(zip(ranks, range(len(base)), base, strict=True))])
        out.append(
            [
                bd
                for _, _, bd in sorted(
                    zip((abs(a - b) for a, b in spans), range(len(base)), base, strict=True)
                )
            ]
        )
        if len(base) > 10:
            return [out[1]]
        out.append(base[::-1])
        if len(base) <= 10:
            rng = random.Random(len(base))
            for _ in range(24):
                shuffled = list(base)
                rng.shuffle(shuffled)
                out.append(shuffled)
        uniq: list[list[_Bundle]] = []
        for o in out:
            if o not in uniq:
                uniq.append(o)
        return uniq

    def _score(self) -> tuple[int, int, float]:
        """Crossings of different bundles, shared stretches, then length with a price per bend."""
        lines: list[tuple[int, list[tuple[float, float]]]] = []
        for (index, _), routes in self.routes.items():
            lines.extend((index, pts) for pts in routes)
        crossings, shared = wire_conflicts(lines)
        cost = sum(
            math.hypot(b[0] - a[0], b[1] - a[1]) + 20.0
            for _, pts in lines
            for a, b in itertools.pairwise(pts)
        )
        return crossings, shared, cost

    # ---------------------------------------------------------------- wires across a column

    def _wrap_gap(self, r: _Block) -> tuple[float, float] | None:
        """The room above a reader where wires may run: lowest and highest track, or None."""
        frame = next(
            (
                f
                for f in self.frames
                if f[4] > 0 and f[1] <= r.band <= f[2] and f[3] <= r.y <= f[3] + f[4]
            ),
            None,
        )
        column = [b for b in self.blocks if b.band == r.band and b is not r]
        first = frame is not None and not any(frame[3] <= b.y < r.y - 0.5 for b in column)
        ceiling = frame[3] if (first and frame is not None) else r.y
        edge_clear = FRAME_CLEAR if first else 8.0
        tops = [(b.y + b.h + b.badge, 8.0) for b in column if b.y + b.h + b.badge <= ceiling + 0.5]
        tops += [
            (f[3] + f[4], FRAME_CLEAR)
            for f in self.frames
            if f[4] > 0
            and f[1] <= r.band <= f[2]
            and f is not frame
            and f[3] + f[4] <= ceiling + 0.5
        ]
        if tops:
            top, top_clear = max(tops)
        else:
            top, top_clear = ceiling - self.frame_gap, 0.0
        low, high = top + top_clear, ceiling - edge_clear
        return (low, high) if high >= low else None

    def _left_base(self, band: int) -> float:
        """The x of the first lane left of a column, clear of its gates and of its frames."""
        xs = []
        for b in self.blocks:
            if b.band != band:
                continue
            gates = [g.cx - GATE_R - WIRE_LANE for g in (b.gate, b.gate2) if g is not None]
            xs.append(min(gates) if gates else b.x - GROUP_PAD - FRAME_CLEAR - 6.0)
        return min(xs, default=0.0)

    @staticmethod
    def _wrap_end(r: _Block, side: str) -> tuple[float, float]:
        """Where a wire across a column meets its reader."""
        if r.gate is not None:
            return r.gate.slot_at(SIDE_SLOT[side]).point
        assert r.entry is not None
        return r.entry.point

    def _wrap_routes(
        self,
        state: dict[tuple[int, str], tuple[str, int, str]],
        gaps: dict[str, tuple[float, float]],
    ) -> dict[tuple[int, str], list[tuple[float, float]]]:
        """The corner points of every wire across a column for one choice of gaps and slots.

        ``state`` holds, for each wire, the block above whose gap it runs in, its place among the
        wires of that gap and the side of its reader it enters. Lanes come from ``lane_ranks``.
        """
        in_gap: dict[str, list[tuple[int, int, str]]] = {}
        for (index, r), (gap, pos, _) in state.items():
            in_gap.setdefault(gap, []).append((pos, index, r))
        chan: dict[tuple[int, str], float] = {}
        for gap, wires in in_gap.items():
            low, high = gaps[gap]
            mid, m = (low + high) / 2, len(wires)
            for t, (_, index, r) in enumerate(sorted(wires)):
                chan[(index, r)] = mid + WIRE_LANE * ((m - 1) / 2 - t)
        right: dict[tuple[int, str], float] = {}
        for band in sorted({self.by_id[self.bundles[i].source].band for i, _ in state}):
            keys = [k for k in sorted(state) if self.by_id[self.bundles[k[0]].source].band == band]
            spans = []
            for k in keys:
                port = self.bundles[k[0]].port
                assert port is not None
                spans.append((min(port.point[1], chan[k]), max(port.point[1], chan[k])))
            ranks = lanes_of(spans)
            x0 = max(
                bd.port.point[0] + GROUP_PAD + 8.0 + bd.label_w + 12.0
                for bd in self.bundles
                if bd.port is not None and self.by_id[bd.source].band == band
            )
            for k, rank in zip(keys, ranks, strict=True):
                right[k] = x0 + WIRE_LANE * max(rank, 0)
        left: dict[tuple[int, str], float] = {}
        for band in sorted({self.by_id[r].band for _, r in state}):
            keys = [k for k, v in state.items() if v[2] != "top" and self.by_id[k[1]].band == band]
            spans = []
            for k in keys:
                reader = self.by_id[k[1]]
                sy = self._wrap_end(reader, state[k][2])[1]
                spans.append((chan[k], sy))
            ranks = lanes_of(spans)
            for k, rank in zip(keys, ranks, strict=True):
                left[k] = self._left_base(band) - WIRE_LANE * max(rank, 0)
        out: dict[tuple[int, str], list[tuple[float, float]]] = {}
        for key, (_, _, slot) in state.items():
            bd, block = self.bundles[key[0]], self.by_id[key[1]]
            assert bd.port is not None and block.entry is not None
            px, py = bd.port.point
            y = chan[key]
            pts = [(px, py), (right[key], py), (right[key], y)]
            if slot == "top":
                assert block.gate is not None
                pts += [(block.gate.cx, y), (block.gate.cx, block.gate.cy - GATE_R)]
            else:
                end = self._wrap_end(block, slot)
                pts += [(left[key], y), (left[key], end[1]), end]
            out[key] = pts
        return out

    def _wrap_score(
        self, routes: dict[tuple[int, str], list[tuple[float, float]]]
    ) -> tuple[int, int, float]:
        crossings, shared = wire_conflicts([(k[0], v) for k, v in routes.items()])
        length = sum(
            abs(b[0] - a[0]) + abs(b[1] - a[1])
            for v in routes.values()
            for a, b in itertools.pairwise(v)
        )
        return crossings, shared, length

    def _wrap_options(
        self, key: tuple[int, str], gaps: dict[str, tuple[float, float]]
    ) -> list[tuple[str, str]]:
        """The gaps a wire may run in and the sides it may enter, nearest its reader first."""
        src, dst = self.by_id[self.bundles[key[0]].source], self.by_id[key[1]]
        column = sorted((b for b in self.blocks if b.band == src.band), key=lambda b: b.y)
        ids = [b.id for b in column]
        i, j = ids.index(src.id), ids.index(dst.id)
        near = ids[i + 1 : j + 1][::-1] if j > i else ids[j : i + 1]
        out: list[tuple[str, str]] = []
        for gap in near:
            if gap not in gaps:
                continue
            for slot in ("top", "c", "hi", "lo"):
                if slot == "top" and (gap != dst.id or dst.gate is None):
                    continue
                if slot != "c" and dst.gate is None:
                    continue
                out.append((gap, slot))
        return out

    def _spine_slot(self, block: _Block, k: int, n: int) -> tuple[float, float]:
        """Input ``k`` of ``n`` on the right of a gate, 12 px apart, as a point of the circle."""
        assert block.gate is not None
        pitch = min(WIRE_LANE, 2.0 * (GATE_R - 3.0) / max(n - 1, 1))
        dy = (k - (n - 1) / 2) * pitch
        g = block.gate
        return g.cx + math.sqrt(max(GATE_R * GATE_R - dy * dy, 1.0)), g.cy + dy

    def _spine_routes(
        self, order: dict[str, list[_Bundle]], variant: int = 0
    ) -> dict[tuple[int, str], list[tuple[float, float]]]:
        """Wires to the gates of one column. A source has one trunk, and each reader taps it."""
        ends: dict[tuple[int, str], float] = {}
        for r, bundles in order.items():
            block = self.by_id[r]
            for k, bd in enumerate(bundles):
                if block.gate is not None:
                    ends[(bd.index, r)] = self._spine_slot(block, k, len(bundles))[1]
                else:
                    ends[(bd.index, r)] = block.y - SPINE_FEED
        spans: dict[int, tuple[float, float]] = {}
        for bd in self.bundles:
            assert bd.port is not None
            ys = [bd.port.point[1]] + [ends[(bd.index, r)] for r in bd.readers]
            spans[bd.index] = (min(ys), max(ys))
        lane: dict[int, int] = {}
        keys = (
            lambda i: (spans[i][1] - spans[i][0], spans[i][0], i),  # short runs first
            lambda i: (-(spans[i][1] - spans[i][0]), spans[i][0], i),  # long runs first
            lambda i: (spans[i][0], i),  # the highest source first
            lambda i: (-spans[i][0], i),  # the lowest source first
            lambda i: (spans[i][1], i),  # the earliest end first
            lambda i: (-spans[i][1], i),  # the latest end first
        )
        for index in sorted(spans, key=keys[variant]):
            lo, hi = spans[index]
            near = [
                j
                for j, (a, b) in spans.items()
                if j in lane and a - WIRE_LANE < hi and lo - WIRE_LANE < b
            ]
            inner = [lane[j] for j in near if spans[j][0] >= lo - 0.5 and spans[j][1] <= hi + 0.5]
            busy = {lane[j] for j in near}
            free = max(inner, default=-1) + 1
            while free in busy:
                free += 1
            lane[index] = free
        x0 = max(
            bd.port.point[0] + GROUP_PAD + 8.0 + bd.label_w + 12.0
            for bd in self.bundles
            if bd.port is not None
        )
        out: dict[tuple[int, str], list[tuple[float, float]]] = {}
        for bd in self.bundles:
            assert bd.port is not None
            px, py = bd.port.point
            xl = x0 + WIRE_LANE * lane[bd.index]
            last = max(bd.readers, key=lambda r: ends[(bd.index, r)])
            for r in bd.readers:
                block = self.by_id[r]
                y = ends[(bd.index, r)]
                pts = [(px, py), (xl, py), (xl, y)]
                if r != last:  # a tap: a sharp T on the trunk, with a dot
                    pts = [(xl, y)]
                if block.gate is not None:
                    k = order[r].index(bd)
                    pts.append(self._spine_slot(block, k, len(order[r])))
                else:
                    assert block.entry is not None
                    pts += [(self.spine_x, y), block.entry.point]
                out[(bd.index, r)] = pts
        return out

    def _route_spine(self) -> None:
        """Route a one-column sheet: every wire reaches the gate above its reader from the right."""
        default: dict[str, list[_Bundle]] = {}
        for r, bundles in self.spine_in.items():
            default[r] = sorted(bundles, key=lambda bd: -(bd.port.point[1] if bd.port else 0.0))
        gated = [r for r, v in default.items() if len(v) > 1]
        choices = [list(itertools.permutations(default[r])) for r in gated]
        total = 1
        for c in choices:
            total *= len(c)
        combos = itertools.product(*choices) if total <= 600 else [tuple(default[r] for r in gated)]
        best: tuple[tuple[int, int, float], dict[tuple[int, str], list[tuple[float, float]]]] | None
        best = None
        for combo in combos:
            order = dict(default)
            for r, perm in zip(gated, combo, strict=True):
                order[r] = list(perm)
            for variant in range(6):
                routes = self._spine_routes(order, variant)
                crossings, shared = wire_conflicts([(k[0], v) for k, v in routes.items()])
                length = sum(
                    abs(b[0] - a[0]) + abs(b[1] - a[1])
                    for v in routes.values()
                    for a, b in itertools.pairwise(v)
                )
                score = (crossings, shared, length)
                if best is None or score < best[0]:
                    best = (score, routes)
        assert best is not None
        self.wrap_routes.update(best[1])
        self.spine_taps = [
            pts[0]
            for (index, _), pts in sorted(best[1].items())
            if pts[0] != self.bundles[index].port.point  # type: ignore[union-attr]
        ]

    def _route_wraps(self) -> None:
        """Place the wires that run back across a column by hand, with few crossings."""
        self.wrap_routes: dict[tuple[int, str], list[tuple[float, float]]] = {}
        if self.spine:
            self._route_spine()
            return
        gaps: dict[str, tuple[float, float]] = {}
        for b in self.blocks:
            room = self._wrap_gap(b)
            if room is not None:
                gaps[b.id] = room
        keys = sorted(k for k, (g, _) in self.wrap_plan.items() if g in gaps and k[1] in gaps)
        if not keys:
            return
        options = {k: self._wrap_options(k, gaps) for k in keys}
        keys = [k for k in keys if options[k]]
        capacity = {g: 1 + int((hi - lo) // WIRE_LANE) for g, (lo, hi) in gaps.items()}
        state: dict[tuple[int, str], tuple[str, int, str]] = {}
        for above in sorted({self.wrap_plan[k][0] for k in keys}):
            members = [k for k in keys if self.wrap_plan[k][0] == above]
            members.sort(
                key=lambda k: (self.bundles[k[0]].port.point[1], self.wrap_plan[k][1] != "top", k)  # type: ignore[union-attr]
            )
            for pos, k in enumerate(members):
                state[k] = (above, pos, self.wrap_plan[k][1])
        if not state:
            return

        def valid(st: dict[tuple[int, str], tuple[str, int, str]]) -> bool:
            count: dict[str, int] = {}
            slots: set[tuple[str, str]] = set()
            for (_, r), (gap, _, slot) in st.items():
                count[gap] = count.get(gap, 0) + 1
                if count[gap] > capacity[gap] or (r, slot) in slots:
                    return False
                slots.add((r, slot))
            return True

        def descend(
            st: dict[tuple[int, str], tuple[str, int, str]],
        ) -> tuple[tuple[int, int, float], dict[tuple[int, str], tuple[str, int, str]]]:
            score = self._wrap_score(self._wrap_routes(st, gaps))
            for _ in range(6):
                improved = False
                for k in sorted(st):
                    for gap, slot in options[k]:
                        for pos in range(capacity[gap]):
                            trial = dict(st)
                            trial[k] = (gap, pos, slot)
                            if trial == st or not valid(trial):
                                continue
                            tried = self._wrap_score(self._wrap_routes(trial, gaps))
                            if tried < score:
                                st, score, improved = trial, tried, True
                for k1, k2 in itertools.combinations(sorted(st), 2):
                    if k1[1] != k2[1]:
                        continue
                    for (g1, s1), (g2, s2) in itertools.product(options[k1], options[k2]):
                        trial = dict(st)
                        trial[k1], trial[k2] = (g1, 0, s1), (g2, 0, s2)
                        if trial == st or not valid(trial):
                            continue
                        tried = self._wrap_score(self._wrap_routes(trial, gaps))
                        if tried < score:
                            st, score, improved = trial, tried, True
                for k1, k2 in itertools.combinations(sorted(st), 2):
                    swaps = []
                    if k1[1] == k2[1]:  # two wires of one reader swap their sides
                        swaps.append(((*st[k1][:2], st[k2][2]), (*st[k2][:2], st[k1][2])))
                    if st[k1][0] == st[k2][0]:  # two wires of one gap swap their tracks
                        swaps.append(
                            ((st[k1][0], st[k2][1], st[k1][2]), (st[k2][0], st[k1][1], st[k2][2]))
                        )
                    for v1, v2 in swaps:
                        trial = dict(st)
                        trial[k1], trial[k2] = v1, v2
                        if trial == st or not valid(trial):
                            continue
                        tried = self._wrap_score(self._wrap_routes(trial, gaps))
                        if tried < score:
                            st, score, improved = trial, tried, True
                if not improved:
                    break
            return score, st

        best = self._wrap_score(self._wrap_routes(state, gaps))
        if best[0] + best[1]:
            best, state = descend(state)
        rng = random.Random(len(state))
        for _ in range(WRAP_RESTARTS if len(state) <= 16 else 0):
            if best[0] + best[1] == 0:
                break
            start = dict(state)
            for k in rng.sample(sorted(start), min(3, len(start))):
                for _ in range(12):
                    pick, slot = rng.choice(options[k])
                    trial = dict(start)
                    trial[k] = (pick, rng.randrange(capacity[pick]), slot)
                    if valid(trial):
                        start = trial
                        break
            if start == state:
                continue
            score, other = descend(start)
            if score < best:
                best, state = score, other
        self.wrap_routes = self._wrap_routes(state, gaps)
        for (_, r), (_, _, slot) in state.items():
            gate = self.by_id[r].gate
            if gate is not None:
                gate.claim(SIDE_SLOT[slot])
        kept = set(state)
        self.wrap_in = {
            r: [bd for bd in held if (bd.index, r) in kept] for r, held in self.wrap_in.items()
        }

    def _reserve_labels(self) -> None:
        for bd in self.bundles:
            if bd.port is None or not bd.lines:
                continue
            px, py = bd.port.point
            if self.narrow:
                x0 = px + 6 if bd.label_side > 0 else px - 6 - bd.label_w
                box = Box(x0, py + 4, bd.label_w, bd.label_h + (14 if bd.sizes else 0))
            else:
                box = Box(
                    px + GROUP_PAD + 8,
                    py - 4 - bd.label_h,
                    bd.label_w,
                    bd.label_h + 4 + (18 if bd.sizes else 6),
                )
            bands = [Box(b.x, b.y + b.h, b.w, b.badge) for b in self.blocks if b.badge]
            for band in bands:  # a label stays out of the badge band under a card
                if box.overlaps(band):
                    bd.label_dy = band.y2 + 2.0 - box.y
                    box = Box(box.x, box.y + bd.label_dy, box.w, box.h)
            self.label_boxes[bd.index] = box
            self.grid.penalize(box, 20.0)

    def _slots_for(self, bd: _Bundle, reader: str) -> _Slot:
        """The place on the reader (or its gate) where this bundle arrives."""
        b = self.by_id[reader]
        assert b.entry is not None
        joins = self.joins.get(reader)
        if not joins:
            return b.entry
        for kind, members in joins:
            if bd in members:
                if len(joins) > 1 and kind == "or":
                    assert b.gate2 is not None
                    return b.gate2.in_slot()
                assert b.gate is not None
                return b.gate.in_slot()
        return b.entry

    def _route_bundle(self, bd: _Bundle) -> None:
        port = bd.port
        assert port is not None
        grid = self.grid
        stub_node = port.node
        first_dir = port.direction
        gated = [r for r in bd.readers if r in bd.gate_members] if bd.gate else []
        for reader in bd.readers:
            if (bd.index, reader) in self.wrap_routes:
                continue
            target = self._slots_for(bd, reader)
            start_node = stub_node
            start_dir: int | None = first_dir
            start_pts: list[tuple[float, float]] = [port.point]
            via_gate = bd.gate is not None and reader in gated
            if via_gate:
                assert bd.gate is not None
                out = bd.gate.out_slot()
                start_node = out.node
                start_dir = out.direction
                start_pts = [out.point]
            elif bd.gate is not None:
                start_node = (stub_node[0] - 1, stub_node[1])
                start_dir = None
            path = grid.route(start_node, target.node, start_dir, target.direction, bd.index)
            if path is None:
                path = [start_node, target.node]
            grid.take(path, bd.index)
            pts = [*start_pts, *[_node_xy(n) for n in path], target.point]
            if via_gate or bd.gate is None or reader not in gated:
                pts = _compress(pts)
            self.routes.setdefault((bd.index, reader), []).append(pts)
        if bd.gate is not None:
            sx_, sy_ = port.point
            gx = bd.gate.cx - GATE_R if not bd.gate.vertical else bd.gate.cx
            gy = bd.gate.cy if not bd.gate.vertical else bd.gate.cy - GATE_R
            self.routes.setdefault((bd.index, "gate"), []).append(_compress([(sx_, sy_), (gx, gy)]))

    # ---------------------------------------------------------------- drawing marks

    def _draw_edges(self) -> None:
        c = self.theme.colors
        sw = self.theme.strokes.edge
        edges = self.scene.group(role="edges")
        labelled: set[int] = set()
        for (index, reader), routes in sorted(
            self.routes.items(), key=lambda kv: (kv[0][0], kv[0][1])
        ):
            bd = self.bundles[index]
            target = reader if reader != "gate" else bd.readers[0]
            g = edges.group(role="edge", data={"source": bd.source, "target": target})
            g.title = f"{bd.source} to {target}"
            for pts in routes:
                self._draw_line(g, pts, c.edge, sw, head=True)
            if index not in labelled and reader != "gate":
                labelled.add(index)
                self._draw_label(g, bd)
        for x, y in self.spine_taps:  # a dot is a connection, and a wire without one passes
            edges.group(role="tap").circle(x, y, TAP_R, fill=c.edge)

    def _draw_line(
        self, canvas: Canvas, pts: list[tuple[float, float]], color: str, sw: float, head: bool
    ) -> None:
        if len(pts) < 2:
            return
        d, tip, angle = orthogonal_path(pts, HEAD if head else 0.0, WIRE_RADIUS)
        canvas.path(d, stroke=color, sw=sw, cap="butt")
        if head:
            canvas.arrow_head(tip[0], tip[1], angle, fill=color, size=HEAD)

    def _draw_label(self, g: Canvas, bd: _Bundle) -> None:
        c = self.theme.colors
        if bd.port is None or not bd.lines:
            return
        px, py = bd.port.point
        if self.narrow:
            x = px + 6 if bd.label_side > 0 else px - 6
            anchor = "start" if bd.label_side > 0 else "end"
            y = py + 4 + bd.label_dy
            for ln in bd.lines:
                y += max(ln.ascent, 11.0) + 2
                ln.draw(g, x, y, fill=c.ink, anchor=anchor)
                y += ln.descent + 2
            if bd.sizes:
                g.text(
                    x, y + 11, bd.sizes, size=SIZE["small"], fill=c.ink, family="mono",
                    anchor=anchor,
                )  # fmt: skip
            return
        x = px + GROUP_PAD + 8.0
        y = py - 4.0 + bd.label_dy
        for ln in reversed(bd.lines):
            ln.draw(g, x, y - ln.descent, fill=c.ink)
            y -= max(ln.ascent + ln.descent, 14.0) + 4.0
        if bd.sizes:
            g.text(
                x, py + 15.0 + bd.label_dy, bd.sizes, size=SIZE["small"], fill=c.ink, family="mono"
            )

    def _draw_gates(self) -> None:
        if self.patent:
            return
        c = self.theme.colors
        g = self.scene.group(role="gates")
        sw = self.theme.strokes.edge
        by_gate = {id(gate): pts for gate, pts in self.gate_routes}
        done: set[int] = set()
        for gate in self._all_gates():
            if id(gate) in done:
                continue
            done.add(id(gate))
            grp = g.group(role="gate", title=f"{gate.kind} gate")
            for gate_, pts in self.gate_routes:
                if gate_ is gate:
                    self._draw_line(grp, pts, c.edge, sw, head=True)
            grp.circle(gate.cx, gate.cy, GATE_R, fill=c.card, stroke=c.ink, sw=1.0)
            grp.text(
                gate.cx,
                gate.cy + 4,
                gate.kind,
                size=SIZE["small"],
                fill=c.ink,
                family="mono",
                anchor="middle",
            )
        del by_gate

    def _draw_block(self, b: _Block) -> None:
        c = self.theme.colors
        s = self.theme.strokes
        g = self.scene.group(node=b.id, role="node", title=b.title)
        op_like = b.op != "load"
        g.rect(
            b.x,
            b.y,
            b.w,
            b.h,
            fill=c.card,
            stroke=c.ink if op_like else c.edge,
            sw=s.op if op_like else s.outline,
            rx=self.theme.radius.card,
        )
        g.text(b.x + PAD, b.y + 14, b.number, size=SIZE["label"], fill=c.ink, family="mono")
        right = b.op if b.kind == "step" else f"{b.steps} {'step' if b.steps == 1 else 'steps'}"
        g.text(
            b.x + b.w - PAD, b.y + 14, right, size=SIZE["small"], fill=c.muted, family="mono",
            anchor="end",
        )  # fmt: skip
        if b.span:
            g.text(
                b.x + PAD + text_width(b.number, SIZE["label"], "mono") + 8,
                b.y + 14,
                b.span,
                size=SIZE["small"],
                fill=c.muted,
                family="mono",
            )
        g.line(b.x, b.y + 20, b.x + b.w, b.y + 20, stroke=c.hair, sw=s.hair)
        y = b.y + 20.0
        for k, line in enumerate(b.title_lines):
            g.text(b.x + PAD, y + 15 + 15 * k, line, size=SIZE["label"], fill=c.ink)
        y += 20.0 + 15.0 * (len(b.title_lines) - 1)
        if self.full and b.notation and b.kind == "step":
            first = max(17.0, 4.0 + b.notation[0].ascent)
            lh = lines_height(b.notation, 18.0)
            draw_lines(g, b.notation, b.x + PAD, y + first, pitch=18.0, fill=c.ink)
            y += max(24.0, first + lh - 12.0)
        elif b.kind == "fold":
            if self.full and b.leaves:
                lh = lines_height(b.leaves, 18.0)
                draw_lines(g, b.leaves, b.x + PAD, y + 17.0, pitch=18.0, fill=c.ink)
                y += max(24.0, 17.0 + lh - 12.0)
            elif b.key_lines:
                for k, line in enumerate(b.key_lines):
                    g.text(b.x + PAD, y + 16 + 16 * k, line, size=SIZE["label"], fill=c.muted)
                y += 4.0 + 16.0 * len(b.key_lines)
        if b.pointwise:
            g.text(b.x + PAD, y + 14, "pointwise, not additive", size=SIZE["small"], fill=c.ink)
            y += 20.0
        if self.full and b.key and b.kind == "step":
            for k, line in enumerate(b.key_lines):
                g.text(
                    b.x + PAD, y + 14 + 14 * k, line, size=SIZE["small"], fill=c.muted,
                    family="mono",
                )  # fmt: skip
        for extra in b.ids[1:]:
            h = g.group(node=extra, role="node")
            h.rect(b.x, b.y, b.w, b.h)

    def _draw_extra_nodes(self, total: float, y: float) -> float:
        """Name the nodes of the model that no step covers, such as alternatives."""
        known = {i for b in self.blocks for i in b.ids}
        known |= set(self.owner)
        rest = [n for n in self.model.nodes if n.id not in known]
        return not_drawn(
            self.scene,
            rest,
            self.theme,
            x=MARGIN,
            y=y,
            width=total - 2 * MARGIN,
            heading=unchosen_heading(self.model),
        )

    # ---------------------------------------------------------------- notes and the sheet

    def _notes(self) -> list[_Note]:
        spec = self.model.spec
        out: list[_Note] = []
        texts: list[tuple[str, str]] = []
        if self.full:
            for n in spec.notes:
                if n.startswith("Level scale:") or n.startswith("Folded:"):
                    continue
                texts.append(("", n))
        texts += [("", c) for c in spec.caveats]
        for b in self.blocks:
            for t in b.notes:
                if b.pointwise and t.strip().rstrip(".").lower() == POINTWISE:
                    continue  # the block already prints this caveat
                if t in spec.caveats or t in b.always or self.full:
                    texts.append((b.number, t))
        seen: set[tuple[str, str]] = set()
        for ref, text in texts:
            if (ref, text) in seen:
                continue
            seen.add((ref, text))
            # a thin space between two slashes: a figure holds no text that reads as a link
            out.append(_Note(len(out) + 1, ref, text.replace("//", "/\u2009/")))
        return out

    def _to_legend(self, notes: list[_Note], top: float) -> bool:
        """In a journal preset the numbered notes and the title block go to the legend file."""
        lines = [f"{n.number}. {n.ref + ' ' if n.ref else ''}{n.text}" for n in notes]
        cells = []
        for row in self._sheet_cells(TB_W):
            cells += [f"{name} {' '.join(text)}" for name, text, _, _ in row if name != "title"]
        if not to_legend(*lines, "Sheet: " + ", ".join(cells) + "."):
            return False
        if notes:
            self.scene.text(
                MARGIN,
                top + 11,
                NOTES_SEE_LEGEND,
                size=SIZE["small"],
                fill=self.theme.colors.muted,
            )
        return True

    def _notes_and_sheet(self, total: float, top: float) -> float:
        c = self.theme.colors
        notes = self._notes()
        if self._to_legend(notes, top):
            return top + (14.0 if notes else 0.0)
        tb_w = TB_W if not self.narrow else total - 2 * MARGIN
        tb_h = sheet.height(self.model, self.plan, tb_w)
        notes_w = total - 2 * MARGIN if self.narrow else total - 2 * MARGIN - tb_w - 32
        g = self.scene.group(role="notes")
        y = top
        num_w = text_width(str(len(notes)), SIZE["small"], "mono") + 8 if notes else 0.0
        for note in notes:
            indent = num_w + (text_width(note.ref, SIZE["small"], "mono") + 8 if note.ref else 0.0)
            g.text(MARGIN, y + 11, str(note.number), size=SIZE["small"], fill=c.ink, family="mono")
            if note.ref:
                g.text(
                    MARGIN + num_w, y + 11, note.ref, size=SIZE["small"], fill=c.ink, family="mono"
                )
            lines = note_lines(note.text, max(notes_w - indent, 120.0), size=SIZE["small"])
            yy = y + 11
            for k, line in enumerate(lines):
                line.draw(g, MARGIN + indent, yy + 14 * k, fill=c.ink)
            y += 14.0 * max(len(lines), 1) + 4
        notes_end = y
        if self.narrow:
            ty = max(notes_end, top) + (16 if notes else 0)
            x = MARGIN
        else:
            ty = top
            x = total - MARGIN - tb_w
        if self.patent:
            return notes_end
        sheet.draw(self.scene, self.theme, self.model, self.plan, x, ty, tb_w)
        return max(notes_end, ty + tb_h)

    def _sheet_cells(self, width: float) -> list[list[tuple[str, list[str], float, int]]]:
        return sheet.cells(self.model, self.plan, width)

    def _crowded(self) -> bool:
        """True when the flow cannot be traced: it fell back to rows, or a gate takes 5+ inputs."""
        fell_back = self.narrow and self.layout.width is None
        wide_gate = any(g.used_in >= 5 for g in self._all_gates())
        folded = any(b.kind == "fold" for b in self.blocks)
        return bool(self.blocks) and not folded and (fell_back or wide_gate)

    def _notice(self, total: float, y: float) -> float:
        c = self.theme.colors
        g = self.scene.group(role="footer")
        inner = total - 2 * MARGIN
        g.line(MARGIN, y, MARGIN + inner, y, stroke=c.hair, sw=1)
        spec = self.model.spec
        plan_text = plan_sentence(self.model)
        text = f"Schematic. {STYLE_SENTENCE} "
        if plan_text:
            text += plan_text
        else:
            text += f"Source: spec {spec.id}"
            prov = spec.provenance
            if prov is not None and prov.repository and prov.commit:
                text += f", following {prov.repository} at {prov.commit[:7]}"
            text += "."
        lines = [text]
        lines += [n for n in spec.notes if n.startswith("Folded:")]
        if self._crowded():
            lines.append(CROWDED)
        lines += guard_lines(self.model)
        lines += tall_notice(y, total)
        cursor = y + 20
        for line in lines:
            for part in note_lines(line, inner, size=SIZE["small"]):
                part.draw(g, MARGIN, cursor, fill=c.muted)
                cursor += 14.0
        return cursor
