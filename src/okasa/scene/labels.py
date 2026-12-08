"""Place edge labels and movable tags where they hit nothing.

Labels, tags and edges are drawn by different code. This module brings them
together after the drawing. A :class:`Board` holds everything a label must not
touch: the boxes of nodes and texts, and the drawn lines of every edge, each
with its owner. :func:`place_label` tries a fixed list of spots beside the end
of one edge and returns the first one that is free, or ``None``. It never puts
a label on top of something, and it never puts a label nearer to another edge
than to its own.

:func:`free_spot` serves text that may move, such as the tag of a frame or the
heading of a stage. It picks the first of several allowed boxes that no edge
crosses.

All functions are deterministic. Equal input gives equal output.
"""

from __future__ import annotations

import itertools
import math
import re
from collections.abc import Hashable, Iterable, Iterator, Sequence
from dataclasses import dataclass

from okasa.scene.primitives import (
    Box,
    Canvas,
    Group,
    Item,
    Line,
    Path,
    Polygon,
    Rect,
    Scene,
    Text,
)
from okasa.scene.text import text_width

__all__ = [
    "Board",
    "EdgeLabel",
    "Placed",
    "board_from_scene",
    "box_hits_line",
    "box_line_distance",
    "clear_of_edges",
    "draw_label",
    "free_spot",
    "gather_texts",
    "label_edges",
    "line_hits",
    "place_label",
    "sample_path",
]

Point = tuple[float, float]

#: Space between a label and the line it names.
GAP = 3.5
#: Least space between a label and any line.
CLEAR = 2.0
#: Distances back from the arrow tip at which a label is tried, in pixels.
STEPS = (0.0, 10.0, 22.0, 36.0, 52.0, 70.0, 92.0, 118.0, 150.0, 190.0, 240.0, 300.0)
_CELL = 48.0
_TOKEN = re.compile(r"[MLCQZmlcqz]|-?\d+(?:\.\d+)?(?:e-?\d+)?")


# ------------------------------------------------------------------ geometry


def sample_path(d: str, steps: int = 10) -> list[Point]:
    """Points along an SVG path with absolute ``M``, ``L``, ``C`` and ``Q`` commands.

    Curves are cut into ``steps`` straight pieces. The result is a polyline that
    follows the drawn path within a fraction of a pixel for the paths of edges.
    """
    out: list[Point] = []
    tokens = _TOKEN.findall(d)
    k, cmd = 0, ""
    cur: Point = (0.0, 0.0)
    need = {"M": 2, "L": 2, "C": 6, "Q": 4}

    def nums(n: int) -> list[float]:
        nonlocal k
        vals = [float(t) for t in tokens[k : k + n]]
        k += n
        return vals

    while k < len(tokens):
        if tokens[k].isalpha():
            cmd = tokens[k].upper()
            k += 1
            if cmd == "Z":
                if out:
                    out.append(out[0])
                continue
        n = need.get(cmd, 1)
        if k + n > len(tokens) or any(t.isalpha() for t in tokens[k : k + n]):
            k += 1
            continue
        if cmd == "M" or cmd == "L":
            x, y = nums(2)
            cur = (x, y)
            out.append(cur)
        elif cmd == "C":
            x1, y1, x2, y2, x, y = nums(6)
            p0 = cur
            for i in range(1, steps + 1):
                t = i / steps
                u = 1 - t
                out.append(
                    (
                        u**3 * p0[0] + 3 * u * u * t * x1 + 3 * u * t * t * x2 + t**3 * x,
                        u**3 * p0[1] + 3 * u * u * t * y1 + 3 * u * t * t * y2 + t**3 * y,
                    )
                )
            cur = (x, y)
        elif cmd == "Q":
            x1, y1, x, y = nums(4)
            p0 = cur
            n = max(2, steps // 2)
            for i in range(1, n + 1):
                t = i / n
                u = 1 - t
                out.append(
                    (
                        u * u * p0[0] + 2 * u * t * x1 + t * t * x,
                        u * u * p0[1] + 2 * u * t * y1 + t * t * y,
                    )
                )
            cur = (x, y)
        else:  # an unknown command: skip one number
            k += 1
    return out


def _seg_point(p: Point, a: Point, b: Point) -> float:
    """Distance from point ``p`` to the segment ``a`` to ``b``."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    n = dx * dx + dy * dy
    t = 0.0 if n == 0 else max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / n))
    return math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy)


def _crosses(a: Point, b: Point, c: Point, d: Point) -> bool:
    def orient(p: Point, q: Point, r: Point) -> float:
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])

    o1, o2 = orient(a, b, c), orient(a, b, d)
    o3, o4 = orient(c, d, a), orient(c, d, b)
    return o1 * o2 < 0 and o3 * o4 < 0


def _seg_box(a: Point, b: Point, box: Box) -> float:
    """Distance between a segment and a box. Zero when they touch."""
    for p in (a, b):
        if box.x <= p[0] <= box.x2 and box.y <= p[1] <= box.y2:
            return 0.0
    corners = [(box.x, box.y), (box.x2, box.y), (box.x2, box.y2), (box.x, box.y2)]
    for c, d in zip(corners, corners[1:] + corners[:1], strict=True):
        if _crosses(a, b, c, d):
            return 0.0
    best = min(_seg_point(c, a, b) for c in corners)
    for p in (a, b):
        dx = max(box.x - p[0], 0.0, p[0] - box.x2)
        dy = max(box.y - p[1], 0.0, p[1] - box.y2)
        best = min(best, math.hypot(dx, dy))
    return best


def box_line_distance(box: Box, line: Sequence[Point]) -> float:
    """Least distance between a box and a polyline."""
    if len(line) == 1:
        return _seg_box(line[0], line[0], box)
    return min((_seg_box(a, b, box) for a, b in itertools.pairwise(line)), default=math.inf)


def box_hits_line(box: Box, line: Sequence[Point], clearance: float = 0.0) -> bool:
    """True when a polyline passes through a box grown by ``clearance``."""
    grown = box.grown(clearance) if clearance else box
    if len(line) < 2:
        return False
    for a, b in itertools.pairwise(line):
        if max(a[0], b[0]) < grown.x or min(a[0], b[0]) > grown.x2:
            continue
        if max(a[1], b[1]) < grown.y or min(a[1], b[1]) > grown.y2:
            continue
        if _seg_box(a, b, grown) == 0.0:
            return True
    return False


def line_hits(box: Box, lines: Iterable[Sequence[Point]], clearance: float = 0.0) -> int:
    """Number of polylines that pass through a box grown by ``clearance``."""
    return sum(1 for line in lines if box_hits_line(box, line, clearance))


def _length(line: Sequence[Point]) -> float:
    return sum(math.dist(a, b) for a, b in itertools.pairwise(line))


def _back(line: Sequence[Point], s: float) -> tuple[Point, Point]:
    """The point at arc length ``s`` before the end of a polyline, and the direction there.

    The direction points towards the end.
    """
    left = s
    for i in range(len(line) - 1, 0, -1):
        a, b = line[i - 1], line[i]
        seg = math.dist(a, b)
        if seg < 1e-9:
            continue
        u = ((b[0] - a[0]) / seg, (b[1] - a[1]) / seg)
        if left <= seg:
            return (b[0] - u[0] * left, b[1] - u[1] * left), u
        left -= seg
    a, b = line[0], line[min(1, len(line) - 1)]
    seg = math.dist(a, b) or 1.0
    return a, ((b[0] - a[0]) / seg, (b[1] - a[1]) / seg)


def _tail(line: Sequence[Point], s: float) -> list[Point]:
    """The part of a polyline within arc length ``s`` of its end."""
    out = [line[-1]]
    left = s
    for i in range(len(line) - 1, 0, -1):
        a, b = line[i - 1], line[i]
        seg = math.dist(a, b)
        if seg >= left:
            t = left / seg if seg else 0.0
            out.append((b[0] + (a[0] - b[0]) * t, b[1] + (a[1] - b[1]) * t))
            break
        out.append(a)
        left -= seg
    return out[::-1]


# ------------------------------------------------------------------ the board


@dataclass(frozen=True)
class Placed:
    """A placed label. ``x`` and ``y`` are the anchor and the baseline of its text."""

    x: float
    y: float
    anchor: str
    box: Box


class Board:
    """Things a label must not touch: boxes, and lines with an owner.

    A line with the owner ``None`` belongs to nothing, for example the border of
    a frame. The owner of an edge is any hashable key, such as its scene group.
    """

    def __init__(self) -> None:
        self.boxes: list[Box] = []
        self.lines: list[tuple[Hashable | None, tuple[Point, ...]]] = []
        self._grid: dict[tuple[int, int], list[tuple[int, int]]] = {}
        self._box_grid: dict[tuple[int, int], list[int]] = {}
        #: Labels must lie inside this box, when it is set.
        self.limit: Box | None = None

    @staticmethod
    def _cells(box: Box) -> Iterable[tuple[int, int]]:
        x0, x1 = math.floor(box.x / _CELL), math.floor(box.x2 / _CELL)
        y0, y1 = math.floor(box.y / _CELL), math.floor(box.y2 / _CELL)
        for i in range(x0, x1 + 1):
            for j in range(y0, y1 + 1):
                yield i, j

    def add_box(self, box: Box) -> None:
        """Add a box that no label may overlap."""
        self.boxes.append(box)
        for cell in self._cells(box):
            self._box_grid.setdefault(cell, []).append(len(self.boxes) - 1)

    def add_line(self, owner: Hashable | None, points: Sequence[Point]) -> None:
        """Add a polyline. ``owner`` names the edge it draws, or ``None``."""
        pts = tuple((float(x), float(y)) for x, y in points)
        if len(pts) < 2:
            return
        k = len(self.lines)
        self.lines.append((owner, pts))
        for s, (a, b) in enumerate(itertools.pairwise(pts)):
            box = Box(min(a[0], b[0]), min(a[1], b[1]), abs(a[0] - b[0]), abs(a[1] - b[1]))
            for cell in self._cells(box):
                self._grid.setdefault(cell, []).append((k, s))

    def _near(self, box: Box, reach: float) -> list[tuple[Hashable | None, Point, Point]]:
        found: set[tuple[int, int]] = set()
        for cell in self._cells(box.grown(reach)):
            found.update(self._grid.get(cell, ()))
        out = []
        for k, s in sorted(found):
            owner, pts = self.lines[k]
            out.append((owner, pts[s], pts[s + 1]))
        return out

    def box_free(self, box: Box) -> bool:
        """True when ``box`` overlaps no box of the board."""
        seen: set[int] = set()
        for cell in self._cells(box):
            for i in self._box_grid.get(cell, ()):
                if i not in seen:
                    seen.add(i)
                    if box.overlaps(self.boxes[i]):
                        return False
        return True

    def clearance(self, box: Box, owner: Hashable | None, reach: float = 60.0) -> float:
        """Distance from ``box`` to the nearest line that ``owner`` does not own."""
        best = math.inf
        for o, a, b in self._near(box, reach):
            if o is not None and o == owner:
                continue
            best = min(best, _seg_box(a, b, box))
        return best

    def fits(self, box: Box, owner: Hashable, own: Sequence[Point]) -> bool:
        """True when ``box`` is a good place for a label of the edge ``owner``.

        The box overlaps no box, keeps clear of every line, and is nearer to the
        end of its own edge (``own``) than to any other edge.
        """
        lim = self.limit
        if lim is not None and not (
            lim.x <= box.x and lim.y <= box.y and box.x2 <= lim.x2 and box.y2 <= lim.y2
        ):
            return False
        if not self.box_free(box):
            return False
        near = self._near(box, 40.0)
        if any(_seg_box(a, b, box) < CLEAR for _, a, b in near):
            return False
        mine = box_line_distance(box, own)
        others = min(
            (_seg_box(a, b, box) for o, a, b in near if o is not None and o != owner),
            default=math.inf,
        )
        return others >= mine + 4.0 and others >= 1.6 * mine


_Visit = Iterator[tuple[Item, float, float, Group | None]]


def _box_items(scene: Scene) -> _Visit:
    """Every item of a scene with its offset and the nearest group that holds it."""

    def visit(items: Sequence[Item], dx: float, dy: float, holder: Group | None) -> _Visit:
        for item in items:
            yield item, dx, dy, holder
            if isinstance(item, Group):
                yield from visit(item.children, dx + item.dx, dy + item.dy, item)

    yield from visit(scene.children, 0.0, 0.0, None)


#: Roles of groups whose whole box is an obstacle.
SOLID = ("node", "tensor", "stage-tag", "default-tag", "port", "entry-label")


def board_from_scene(scene: Scene) -> tuple[Board, dict[int, list[tuple[Point, ...]]]]:
    """A board with every text, node part and line of a scene.

    Every drawn part of a node is a box: its outline, its glyph, its texts. The
    empty space inside the box of a node stays free, so a label may sit next to
    the small circle of an operation. Edges are the groups with the role
    ``edge``. Their owner is ``id(group)``. Return the board and the drawn lines
    of every edge group, by owner.
    """
    board = Board()
    edges: dict[int, list[tuple[Point, ...]]] = {}
    owner_of: dict[int, int] = {}
    solid: set[int] = set()
    for item, dx, dy, holder in _box_items(scene):
        if isinstance(item, Group):
            if item.role == "edge":
                owner_of[id(item)] = id(item)
            elif holder is not None and id(holder) in owner_of:
                owner_of[id(item)] = owner_of[id(holder)]
            if item.role in SOLID or (holder is not None and id(holder) in solid):
                solid.add(id(item))
            continue
        owner = owner_of.get(id(holder)) if holder is not None else None
        kind = holder.role if holder is not None else None
        if isinstance(item, Text):
            if item.plain.strip():
                board.add_box(item.bbox().moved(dx, dy))
        elif holder is not None and id(holder) in solid:
            box = item.bbox()
            if box is not None:
                board.add_box(box.moved(dx, dy))
        elif isinstance(item, Path) and item.style.stroke:
            pts = [(x + dx, y + dy) for x, y in sample_path(item.d)]
            board.add_line(owner, pts)
            if owner is not None:
                edges.setdefault(owner, []).append(tuple(pts))
        elif isinstance(item, Line):
            pts = [(item.x1 + dx, item.y1 + dy), (item.x2 + dx, item.y2 + dy)]
            board.add_line(owner, pts)
        elif isinstance(item, Polygon) and owner is not None:
            board.add_box(item.bbox().moved(dx, dy))
        elif isinstance(item, Rect) and kind == "group" and item.style.stroke:
            b = Box(item.x + dx, item.y + dy, item.w, item.h)
            corners = [(b.x, b.y), (b.x2, b.y), (b.x2, b.y2), (b.x, b.y2), (b.x, b.y)]
            board.add_line(None, corners)
    return board, edges


# ------------------------------------------------------------------ placing


def _beside(q: Point, u: Point, side: int, w: float, h: float, gap: float) -> Box:
    """A box of ``w`` by ``h`` beside the point ``q`` of a line that runs along ``u``.

    The box lies behind ``q`` along the line and on the given side of it.
    """
    ux, uy = u
    if abs(ux) >= abs(uy):  # the line runs left or right: above or below it
        x = q[0] - w if ux > 0 else q[0]
        y = q[1] - gap - h if side > 0 else q[1] + gap
        return Box(x, y, w, h)
    y = q[1] - h if uy > 0 else q[1]
    x = q[0] + gap if side > 0 else q[0] - gap - w
    return Box(x, y, w, h)


def place_label(
    board: Board,
    owner: Hashable,
    line: Sequence[Point],
    text: str,
    *,
    size: float = 11.0,
    head: float = 6.5,
    family: str = "sans",
    steps: Sequence[float] = STEPS,
) -> Placed | None:
    """Find a free spot for a label beside the end of an edge.

    Parameters
    ----------
    board
        Everything the label must not touch. The placed box is added to it.
    owner
        The key of the edge on the board. Lines of this owner are its own.
    line
        The drawn edge as a polyline from its start to the tip of its arrow.
    text
        The text of the label.
    head
        Length of the arrow head. The first spot sits just behind it.
    steps
        Distances behind the arrow head at which spots are tried, in order.

    Returns
    -------
    Placed or None
        The first free spot. Spots lie on either side of the edge, the side
        that is further from other edges first, then further back along the
        edge. ``None`` when no spot is free.
    """
    pts = [p for i, p in enumerate(line) if i == 0 or math.dist(p, line[i - 1]) > 1e-6]
    if len(pts) < 2 or not text:
        return None
    w = text_width(text, size, family)
    h = size * 1.15
    total = _length(pts)
    for step in steps:
        s = head + 2.0 + step
        if s > total - 2.0:
            break
        q, u = _back(pts, s)
        own = _tail(pts, s + w + 24.0)
        options = [_beside(q, u, side, w, h, GAP) for side in (1, -1)]
        options.sort(key=lambda b: -min(board.clearance(b, owner), 80.0))
        if 0.25 < abs(u[0]) < 0.97:  # a slanted stretch: also try the other orientation
            flat = (math.copysign(1.0, u[0]), 0.0) if abs(u[1]) > abs(u[0]) else (0.0, 1.0)
            flat = flat if abs(u[1]) > abs(u[0]) else (0.0, math.copysign(1.0, u[1]))
            options += [_beside(q, flat, side, w, h, GAP) for side in (1, -1)]
        for box in options:
            if board.fits(box, owner, own):
                board.add_box(box)
                return Placed(box.x, box.y + size * 0.86, "start", box)
    return None


def draw_label(
    canvas: Canvas,
    placed: Placed,
    text: str,
    *,
    size: float,
    fill: str,
    role: str,
    data: dict[str, str],
    family: str = "sans",
) -> Group:
    """Draw a placed label in its own group."""
    g = canvas.group(role=role, data=data)
    g.text(placed.x, placed.y, text, size=size, fill=fill, anchor=placed.anchor, family=family)
    return g


@dataclass(frozen=True)
class EdgeLabel:
    """A request to label one drawn edge.

    Attributes
    ----------
    group
        The scene group of the edge, with the role ``edge``.
    tip
        The tip of its arrow head.
    text
        The words to print.
    role
        Role of the group of the label, ``port`` or ``entry-label``.
    data
        Attributes of the group of the label.
    """

    group: Group
    tip: Point
    text: str
    role: str
    data: dict[str, str]


def label_edges(
    scene: Scene, requests: Sequence[EdgeLabel], *, size: float, fill: str
) -> list[EdgeLabel]:
    """Place and draw the labels of drawn edges. Return the requests that found no spot.

    Call it last, when every node, text and edge of the figure is drawn. Labels
    are placed in the order of ``requests``.
    """
    board, drawn = board_from_scene(scene)
    whole = scene.bbox()
    if whole is not None:  # labels stay inside the drawing, never left of it or above it
        board.limit = Box(max(whole.x, 2.0), max(whole.y, 2.0), whole.w, whole.h)
    failed: list[EdgeLabel] = []
    for req in requests:
        paths: list[tuple[Point, ...]] = drawn.get(id(req.group), [])
        if not paths or not req.text:
            failed.append(req)
            continue
        ends = [math.dist(p[-1], req.tip) for p in paths]
        line: list[Point] = list(paths[ends.index(min(ends))])
        if math.dist(line[-1], req.tip) > 0.5:
            line.append(req.tip)
        placed = place_label(board, id(req.group), line, req.text, size=size)
        if placed is None:
            failed.append(req)
            continue
        draw_label(scene, placed, req.text, size=size, fill=fill, role=req.role, data=req.data)
    return failed


# ------------------------------------------------------------------ movable text


def free_spot(
    candidates: Sequence[Box],
    lines: Sequence[Sequence[Point]],
    boxes: Sequence[Box] = (),
    clearance: float = 2.0,
) -> int:
    """Index of the first candidate box that no line crosses and no box overlaps.

    When every candidate is hit, return the one with the fewest crossing lines,
    the first one on a tie.
    """
    best, best_hits = 0, math.inf
    for k, box in enumerate(candidates):
        hits = line_hits(box, lines, clearance) + sum(1 for b in boxes if box.overlaps(b))
        if hits == 0:
            return k
        if hits < best_hits:
            best, best_hits = k, hits
    return best


#: Step between two places that a movable text tries.
SLIDE = 8.0


def _offsets(scene: Scene) -> dict[int, tuple[float, float]]:
    """Absolute offset of the children of every group, by ``id`` of the group."""
    return {id(g): (dx + g.dx, dy + g.dy) for g, dx, dy in scene.walk() if isinstance(g, Group)}


def clear_of_edges(scene: Scene, movable: Sequence[tuple[Group, float, float]]) -> None:
    """Slide texts sideways to a place that no edge crosses.

    Frame tags and stage titles are not tied to one spot. Each entry is a group
    of texts with the range ``lo`` to ``hi`` that its left and right edges may
    take, in absolute coordinates. The group keeps its place when no edge
    crosses it. Else it takes the free place nearest to it, trying every ``SLIDE``
    pixels and flush right. A place is free when no edge passes through
    it and it overlaps no other text and no part of a node. When no place is
    free, the group takes the place with the fewest hits. Only the offset of the
    group changes.
    """
    if not movable:
        return
    _, drawn = board_from_scene(scene)
    lines = [p for paths in drawn.values() for p in paths]
    offsets = _offsets(scene)
    mine = {id(g) for g, _, _ in movable}
    others: list[Box] = []
    for item, dx, dy, holder in _box_items(scene):
        inside = holder is not None and id(holder) in mine  # the texts of a movable group
        if isinstance(item, Text) and item.plain.strip() and not inside:
            others.append(item.bbox().moved(dx, dy))
        elif isinstance(item, Line) and not inside:
            lines.append(((item.x1 + dx, item.y1 + dy), (item.x2 + dx, item.y2 + dy)))
    for g, lo, hi in movable:
        box = g.bbox()
        if box is None:
            continue
        ox, oy = offsets[id(g)]
        box = Box(box.x - g.dx + ox, box.y - g.dy + oy, box.w, box.h)
        xs = [hi - box.w]
        x = lo
        while x + box.w <= hi + 1e-6:
            xs.append(x)
            x += SLIDE
        xs = [box.x, *sorted(xs, key=lambda x: (abs(x - box.x), x))]  # nearest first
        spots = [
            Box(x, box.y, box.w, box.h) for x in xs if lo - 1e-6 <= x and x + box.w <= hi + 1e-6
        ]
        if not spots:
            continue
        pick = spots[free_spot(spots, lines, others)]
        g.dx += pick.x - box.x
        others.append(pick)


def gather_texts(group: Group, role: str) -> Group:
    """Move the texts of ``group`` into a new child group with ``role`` and return it.

    The child group can then slide as one piece, see :func:`clear_of_edges`.
    """
    texts = [c for c in group.children if isinstance(c, Text)]
    group.children = [c for c in group.children if not isinstance(c, Text)]
    sub = group.group(role=role)
    sub.children.extend(texts)
    return sub
