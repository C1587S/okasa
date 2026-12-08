"""The W3C PROV graph of a plan: entities, activities and the tool agent, arrows back in time.

The flow runs left to right: the first inputs stand at the left and the outputs at the
right. Every arrow points from the later element to the earlier one. With the option
``direction="tb"`` it runs top to bottom. A left to right graph wider than the target
width is drawn top to bottom, with a note. Steps fold only with ``--collapse``.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

from okasa.layouts import Layout, register
from okasa.provenance import plan_for
from okasa.provenance.provgraph import ProvElement, ProvGraph, prov_graph, run_footer, run_parts
from okasa.scene.notation import Line, math_piece, note_paragraph, text_piece
from okasa.scene.parts import SIZE, gap_block, plan_coverage, plan_gaps
from okasa.scene.primitives import Canvas, Scene
from okasa.scene.provlayers import BUS_NAMES, NAME_GAP, PLAN_NAME, Edge, Engine, Node, bus_spread
from okasa.scene.text import text_width, wrap
from okasa.scene.wires import HEAD, WIRE_RADIUS, clean_route, orthogonal_path
from okasa.semantics.fold import FOLD_META
from okasa.semantics.model import SemanticModel
from okasa.semantics.stepwords import conditional_caveats, producer_lines
from okasa.themes import Theme

MARGIN = 32.0
ELLIPSE_H = 40.0
ACTIVITY_H = 40.0
ACTIVITY_H_RUN = 54.0
AGENT_H = 48.0
ROOF = 10.0
PAD = {"entity": 32.0, "activity": 24.0, "agent": 32.0}
BODY = 12.0
CAPTION = 11.0

HASHES = "File hashes: first 7 hex digits of SHA-256."
COMMIT = " Tool version: a git commit."
NOT_DRAWN = "wasDerivedFrom and wasAttributedTo are in the record and not drawn."
SPEC_PLAN = (
    "The spec is a prov:Plan. The dot is the association of each step: it names the agent "
    "and the plan (prov:hadPlan). The spec does not name the software that ran, so the agent "
    "is not stated."
)
MERGED = (
    "An array and the file a step writes it to are two entities in the record, "
    "drawn as one oval with the path."
)
_COMMIT = re.compile(r"^[0-9a-f]{7,40}$")
_UNITS = ("B", "kB", "MB", "GB", "TB")
Real = tuple[float, float]


# ------------------------------------------------------------------ text


def size_text(n: int | None) -> str:
    """Bytes as a number with a unit, ``?`` when unknown. ``62 MB``, ``1.1 MB``, ``16 B``."""
    if n is None:
        return "?"
    value, unit = float(n), 0
    while value >= 999.5 and unit < len(_UNITS) - 1:
        value, unit = value / 1000.0, unit + 1
    shown = f"{value:.0f}" if value >= 10 or unit == 0 else f"{value:.1f}"
    return f"{shown.removesuffix('.0')} {_UNITS[unit]}"


def short_hash(digest: str | None) -> str:
    """The first 7 hex digits of a SHA-256, or an empty string."""
    return (digest or "")[:7]


def file_names(paths: Sequence[str]) -> dict[str, str]:
    """Base names, with the shortest path tail that tells equal base names apart."""
    parts = {p: [s for s in p.split("/") if s] or [p] for p in paths}
    out: dict[str, str] = {}
    for path, segs in parts.items():
        depth = 1
        while depth < len(segs):
            tail = segs[-depth:]
            if not any(q != path and s[-depth:] == tail for q, s in parts.items()):
                break
            depth += 1
        out[path] = "/".join(segs[-depth:])
    return out


def _words(text: str) -> Line:
    return Line((text_piece(text, BODY, weight=600),))


def _notation(symbol: str) -> str:
    """A plain symbol such as ``C^ctl`` as notation: a word in a script is upright text."""
    return re.sub(r"([\^_])(\w{2,})", r"\1{\\mathrm{\2}}", symbol)


def _array_name(element: ProvElement) -> Line:
    pieces = []
    if element.symbol and element.symbol != element.ref:
        pieces.append(math_piece(_notation(element.symbol), 14.0, family="serif", italic=True))
    pieces.append(text_piece(element.ref, BODY, weight=600))
    return Line(tuple(pieces))


def _finish(node: Node, vertical: bool, limit: float | None = None) -> None:
    """Set the box of a real node from its text. A text wider than ``limit`` wraps."""
    assert isinstance(node.name, Line)
    inner = None if limit is None else max(limit - PAD[node.kind], 60.0)
    single = len(node.name.pieces) == 1 and not node.name.pieces[0].is_math
    if inner is not None and single and node.name.width > inner:
        chunks = wrap(node.name.text, inner, BODY, "sans", 600)
        node.name, node.more = _words(chunks[0]), chunks[1:]
    if inner is not None and text_width(node.second, CAPTION, "mono") > inner:
        chunks = wrap(node.second, inner, CAPTION, "mono")
        node.second, node.more_second = chunks[0], chunks[1:]
    widths = [node.name.width]
    widths += [text_width(m, BODY, "sans", 600) for m in node.more]
    second = node.second
    if node.role == "array":  # the size never sets the width of an oval: it is a label
        second = re.sub(r"[^×·]*$", " 999 kB", second) if "·" in second else "999 kB"
    widths += [text_width(m, CAPTION, "mono") for m in (second, node.third, *node.more_second)]
    node.w = max(max(widths) + PAD[node.kind], 56.0)
    rows = 1 + len(node.more) + len(node.more_second) + bool(node.second) + bool(node.third)
    if node.kind == "activity":
        node.h = ACTIVITY_H_RUN if node.third else ACTIVITY_H
    else:
        node.h = AGENT_H if node.kind == "agent" else ELLIPSE_H
    node.h = max(node.h, rows * 14.0 + 12.0)
    node.a, node.c = (node.h, node.w) if vertical else (node.w, node.h)


# ------------------------------------------------------------------ the graph to draw


@dataclass
class _Draw:
    nodes: list[Node]
    edges: list[Edge]
    agent: Node | None
    configs: list[Node]
    runs: list[Node]
    associated: list[str]
    folded: list[str]
    plans: bool = False  # the configs are the prov:Plan of the association
    merged: bool = False  # a written file is drawn in the oval of its array


def _folds(model: SemanticModel) -> list[tuple[str, str, int, tuple[str, ...]]]:
    """``(group, title, steps, member ids)`` of every folded node of the flow."""
    out = []
    for node in model.spec.nodes:
        meta = node.meta.get(FOLD_META) if isinstance(node.meta, dict) else None
        if isinstance(meta, dict):
            members = tuple(str(m) for m in meta.get("members", ()))
            steps = int(meta.get("steps", 0))
            out.append((str(meta.get("group", "")), str(meta.get("title", "")), steps, members))
    return out


def _prepare(
    graph: ProvGraph, model: SemanticModel, vertical: bool, limit: float | None = None
) -> _Draw:
    by_id = {e.id: e for e in graph.elements}
    fold_of: dict[str, str] = {}  # step element id -> fold node id
    folds: dict[str, Node] = {}
    notes: list[str] = []
    for group, title, steps, members in _folds(model):
        word = "step" if steps == 1 else "steps"
        node = Node(
            f"fold:{group}", "activity", "fold", _words(f"{group} {title}"), f"{steps} {word}"
        )
        folds[node.id] = node
        notes.append(f"{group} {title} ({steps} {word})")
        for ref, step_id in graph.steps.items():
            if ref in members:
                fold_of[step_id] = node.id
    makers: dict[str, set[str]] = {}
    users: dict[str, set[str]] = {}
    for r in graph.relations:
        if r.kind == "wasGeneratedBy" and by_id[r.source].role == "array":
            makers.setdefault(r.source, set()).add(r.target)
        if r.kind == "used" and by_id[r.target].role == "array":
            users.setdefault(r.target, set()).add(r.source)
    # An array made and used only inside one folded group is not drawn.
    hidden: dict[str, list[str]] = {}
    for array, made in makers.items():
        inside = {fold_of.get(m) for m in made}
        used = {fold_of.get(u) for u in users.get(array, ())}
        if len(inside) == 1 and None not in inside and used == inside:
            hidden.setdefault(str(next(iter(inside))), []).append(array)
    skipped = {a for arrays in hidden.values() for a in arrays}
    # The file a step writes an array to is drawn in the oval of the array, with its path.
    into = {f"file:{e.file}": e.id for e in graph.elements if e.role == "array" and e.file}
    into = {k: v for k, v in into.items() if k in by_id and v not in skipped}
    names = file_names([e.ref for e in graph.elements if e.role in ("file", "config", "call")])
    nodes: dict[str, Node] = {}
    for e in graph.elements:
        if e.id in skipped or e.role in ("okasa", "plan") or e.id in fold_of or e.id in into:
            continue
        third = e.lines[0] if e.lines else ""
        if e.role == "step":
            # the words of the spec name a step. A load keeps its verb: its title is its data
            number, _, op = e.label.partition(" ")
            label = f"{number} {e.title}" if e.title and op != "load" else e.label
            node = Node(e.id, "activity", "step", _words(label), e.change, third)
        elif e.role == "before":
            node = Node(e.id, "activity", "step", _words(e.label), e.change, third)
        elif e.role == "run":
            times = [*e.lines, "", ""]
            node = Node(e.id, "activity", "run", _words(e.label), times[0], times[1])
        elif e.role == "tool":
            node = Node(e.id, "agent", "tool", _words(e.label), e.version or "")
        elif e.role == "array":
            size = size_text(e.bytes)
            size = f"bytes {size}" if size == "?" else size
            second = f"{e.shape} · {size}" if e.shape else size
            node = Node(e.id, "entity", "array", _array_name(e), second, e.file)
            node.files = tuple(k for k, v in into.items() if v == e.id)
        else:
            digest = short_hash(e.sha256)
            if digest and e.hash_note:
                digest += f" · {e.hash_note}"
            node = Node(e.id, "entity", e.role, _words(names[e.ref]), digest)
        nodes[e.id] = node
    for fold_id, fold in folds.items():
        fold.members = (
            *(s for s, k in fold_of.items() if k == fold_id),
            *hidden.get(fold_id, ()),
        )
        nodes[fold_id] = fold
    for node in nodes.values():
        _finish(node, vertical, limit)
    edges: list[Edge] = []
    seen: set[tuple[str, str, str]] = set()
    associated: list[str] = []
    for r in graph.relations:
        src, dst = fold_of.get(r.source, r.source), fold_of.get(r.target, r.target)
        src, dst = into.get(src, src), into.get(dst, dst)
        if r.kind == "wasAssociatedWith":
            if src in nodes and src not in associated:
                associated.append(src)
            continue
        if r.kind not in ("used", "wasGeneratedBy", "wasInformedBy"):
            continue
        if src not in nodes or dst not in nodes:
            continue
        roles = {nodes[src].role, nodes[dst].role}
        if src == dst or roles & {"tool", "config", "call"}:
            continue
        # An earlier activity is drawn as a step, and the later step points to it as to a source.
        kind = "used" if r.kind == "wasInformedBy" else r.kind
        if (kind, src, dst) not in seen:
            seen.add((kind, src, dst))
            edges.append(Edge(kind, src, dst))
    special = ("tool", "config", "call", "run")
    return _Draw(
        [n for n in nodes.values() if n.role not in special],
        edges,
        next((n for n in nodes.values() if n.role == "tool"), None),
        [n for n in nodes.values() if n.role in ("config", "call")],
        [n for n in nodes.values() if n.role == "run"],
        associated,
        notes,
        plans=any(e.role == "config" and e.hash_note == "prov:Plan" for e in graph.elements),
        merged=bool(into),
    )


# ------------------------------------------------------------------ drawing


class _Frame:
    """Abstract ``(u, v)`` to the canvas."""

    def __init__(self, vertical: bool, ox: float, oy: float, flip: bool = False) -> None:
        self.vertical, self.ox, self.oy, self.flip = vertical, ox, oy, flip

    def xy(self, u: float, v: float) -> Real:
        if self.vertical:
            return (v + self.ox, u + self.oy)
        return (self.ox - u if self.flip else u + self.ox, v + self.oy)

    def rect(self, n: Node) -> tuple[float, float, float, float]:
        x, y = self.xy(n.u, n.v - n.c / 2)
        if self.vertical:
            return (x, y, n.c, n.a)
        return (x - n.a if self.flip else x, y, n.a, n.c)

    def corners(self, box: tuple[float, float, float, float]) -> tuple[float, float, float, float]:
        (x0, y0), (x1, y1) = self.xy(box[0], box[1]), self.xy(box[2], box[3])
        return (x0, y0, x1, y1)


def _ellipse_path(cx: float, cy: float, rx: float, ry: float) -> str:
    k = 0.5523

    def f(x: float, y: float) -> str:
        return f"{x:.2f},{y:.2f}"

    return (
        f"M{f(cx + rx, cy)} C{f(cx + rx, cy + k * ry)} {f(cx + k * rx, cy + ry)} {f(cx, cy + ry)} "
        f"C{f(cx - k * rx, cy + ry)} {f(cx - rx, cy + k * ry)} {f(cx - rx, cy)} "
        f"C{f(cx - rx, cy - k * ry)} {f(cx - k * rx, cy - ry)} {f(cx, cy - ry)} "
        f"C{f(cx + k * rx, cy - ry)} {f(cx + rx, cy - k * ry)} {f(cx + rx, cy)} Z"
    )


def _node_text(g: Canvas, theme: Theme, node: Node, cx: float, cy: float) -> None:
    assert isinstance(node.name, Line)
    rows: list[tuple[str, str]] = [("name", ""), *(("more", m) for m in node.more)]
    rows += [("mono", t) for t in (node.second, *node.more_second, node.third) if t]
    pitch = 14.0
    base = cy - (len(rows) - 1) * pitch / 2 + 4.0
    ink = theme.colors.ink
    for i, (kind, text) in enumerate(rows):
        y = base + i * pitch
        if kind == "name":
            node.name.draw(g, cx, y, fill=ink, anchor="middle")
        elif kind == "more":
            g.text(cx, y, text, size=BODY, fill=ink, weight=600, anchor="middle")
        else:
            g.text(cx, y, text, size=CAPTION, fill=ink, family="mono", anchor="middle")


def _draw_node(
    scene: Scene, theme: Theme, node: Node, x: float, y: float, w: float, h: float
) -> None:
    c = theme.colors
    fills = theme.prov
    role = {"entity": "prov-entity", "activity": "prov-activity", "agent": "prov-agent"}[node.kind]
    data = {"prov": node.id, "kind": node.kind}
    if node.members:
        data["folds"] = " ".join(node.members)
    if node.files:
        data["files"] = " ".join(node.files)
    assert isinstance(node.name, Line)
    g = scene.group(role=role, data=data, title=node.name.text)
    sw = theme.strokes.outline
    cx, cy = x + w / 2, y + h / 2
    if node.kind == "entity":
        g.path(_ellipse_path(cx, cy, w / 2, h / 2), fill=fills.entity, stroke=c.ink, sw=sw)
    elif node.kind == "activity":
        g.rect(x, y, w, h, fill=fills.activity, stroke=c.ink, sw=sw, rx=theme.radius.card)
        if node.role == "run":
            g.line(x, y + 3.5, x + w, y + 3.5, stroke=c.ink, sw=sw)
    else:
        pts = [(x, y + ROOF), (cx, y), (x + w, y + ROOF), (x + w, y + h), (x, y + h)]
        g.polygon(pts, fill=fills.agent, stroke=c.ink, sw=sw)
        cy = y + ROOF + (h - ROOF) / 2
    _node_text(g, theme, node, cx, cy)


def _dedupe(pts: list[Real]) -> list[Real]:
    out: list[Real] = []
    for p in pts:
        if not out or abs(out[-1][0] - p[0]) > 0.01 or abs(out[-1][1] - p[1]) > 0.01:
            out.append(p)
    return out


def _arrow(g: Canvas, theme: Theme, pts: list[Real], *, head: bool = True) -> None:
    """A polyline in ``edge``, with a filled head at its last point."""
    if len(clean_route(pts)) < 2:
        return
    d, tip, angle = orthogonal_path(pts, HEAD if head else 0.0, WIRE_RADIUS)
    g.path(d, stroke=theme.colors.edge, sw=theme.strokes.edge)
    if head:
        g.arrow_head(tip[0], tip[1], angle, fill=theme.colors.edge, size=HEAD)


def _relation_name(
    g: Canvas, theme: Theme, text: str, box: tuple[float, float, float, float]
) -> None:
    """A relation name in caption mono and muted. It stands beside its wire, never on it."""
    x0, y0, x1, y1 = box
    g.text(
        (x0 + x1) / 2,
        (y0 + y1) / 2 + 3.8,
        text,
        size=CAPTION,
        fill=theme.colors.muted,
        family="mono",
        anchor="middle",
    )


#: Half the gap a bus leaves where another line crosses it. A join has no gap.
JUMP = 4.0


def _bus_pieces(engine: Engine, v: float, u0: float, u1: float) -> list[tuple[float, float]]:
    """The stretches of a bus, left open where a line passes through it.

    A drop that ends on the bus joins it. A line that goes on to the other side crosses it,
    and the bus breaks there, so a crossing and a join do not look alike.
    """
    crossings = sorted(
        {
            round(p[0], 2)
            for p, q in engine.fixed
            if p[0] == q[0] and min(p[1], q[1]) < v - 0.5 and max(p[1], q[1]) > v + 0.5
            if u0 + JUMP < p[0] < u1 - JUMP
        }
    )
    pieces: list[tuple[float, float]] = []
    start = u0
    for u in crossings:
        if u - JUMP > start:
            pieces.append((start, u - JUMP))
        start = max(start, u + JUMP)
    pieces.append((start, u1))
    return pieces


def _header(scene: Scene, model: SemanticModel, theme: Theme, width: float) -> float:
    c = theme.colors
    g = scene.group(role="title")
    y = 40.0
    for line in wrap(model.title, width, SIZE["title"], "sans", 600):
        g.text(MARGIN, y, line, size=SIZE["title"], fill=c.ink, weight=600)
        y += SIZE["title"] * 1.25
    y += 2.0
    sentence = (
        "Provenance graph (W3C PROV). Entities are ovals, activities rectangles and the "
        "agent a house. Arrows point from the later element to the earlier one."
    )
    if model.subtitle:  # the spec's own words come first
        sentence = f"{model.subtitle} {sentence}"
    for line in wrap(sentence, width, 13.0):
        g.text(MARGIN, y + 14, line, size=13.0, fill=c.muted)
        y += 18
    if plan_gaps(model) or plan_coverage(model):  # an incomplete plan says so where it starts
        y = gap_block(scene, model, theme, x=MARGIN, y=y + 36, width=width, hue=False) - 36
    return y + 36


LEFT_NOTE = "Drawn top to bottom: left to right is wider than the target width."


@register("prov")
class Prov(Layout):
    """The W3C PROV graph of a plan: ovals, rectangles and a house, arrows back in time.

    Options
    -------
    direction
        ``lr`` or ``tb``, in any case. The default is ``lr``: the flow runs left to
        right, the first inputs at the left. A graph wider than ``width`` is then
        drawn top to bottom, with a note. ``tb`` runs top to bottom.
    """

    supports = {"flow"}
    options = {"direction": "lr"}
    draws_nodes = False  # a derived figure: it draws the record of the plan, not the spec nodes

    def build(self, model: SemanticModel, *, detail: str, theme: Theme) -> Scene:
        plan = plan_for(model)
        extra, lines = run_parts(plan)
        graph = prov_graph(plan, extra=extra, lines=lines)
        drawn = any(step.produced_by for step in plan.steps)  # the graph draws these as activities
        notes = [
            *([SPEC_PLAN] if plan.tool.adapter == "spec" else []),
            *run_footer(plan),
            *([] if drawn else producer_lines(model)),
            *conditional_caveats(model),
        ]
        want = str(self.opt["direction"]).lower()
        if want not in ("lr", "tb"):
            raise ValueError(f"direction must be 'lr' or 'tb', not {self.opt['direction']!r}")
        lr = want == "lr"
        scene = self._scene(model, graph, theme, vertical=not lr, cap=None, notes=notes)
        if self.width and scene.width > self.width + 0.5 and lr:
            cap = self.width - 2 * MARGIN  # the fewest rows that fit the real width
            while cap > 120.0:
                rows = self._make(
                    model, graph, theme, vertical=False, cap=None, notes=notes, rows_in=cap
                )
                if rows is None:
                    break
                if rows.width <= self.width + 0.5:
                    return rows
                cap -= 12.0
        if self.width and scene.width > self.width + 0.5:
            if lr:
                notes = [*notes, LEFT_NOTE]
            # Names beside a line can pass the layers. Narrow the layers until the figure fits.
            for slack in (0.0, 12.0, 24.0, 36.0, 52.0, 70.0, 90.0, 120.0, 160.0):
                scene = self._scene(
                    model,
                    graph,
                    theme,
                    vertical=True,
                    cap=self.width - 2 * MARGIN - slack,
                    notes=notes,
                )
                if scene.width <= self.width + 0.5:
                    break
        return scene

    def _scene(
        self,
        model: SemanticModel,
        graph: ProvGraph,
        theme: Theme,
        *,
        vertical: bool,
        cap: float | None,
        notes: Sequence[str] = (),
    ) -> Scene:
        scene = self._make(model, graph, theme, vertical=vertical, cap=cap, notes=notes)
        assert scene is not None
        return scene

    def _make(
        self,
        model: SemanticModel,
        graph: ProvGraph,
        theme: Theme,
        *,
        vertical: bool,
        cap: float | None,
        notes: Sequence[str] = (),
        rows_in: float | None = None,
    ) -> Scene | None:
        limit = None
        if cap is not None:  # the buses run down the side of the layers
            name = text_width(BUS_NAMES[0], CAPTION, "mono") + 2.0
            cap -= 26.0 + NAME_GAP + name + bus_spread()
            limit = cap
        breaks: tuple[int, ...] = ()
        if rows_in is not None:  # the cuts come from a run in one row
            first = _prepare(graph, model, vertical, limit)
            if first.configs and not first.plans:
                return None
            probe = self._engine(first, vertical, cap, ())
            probe.run()
            found = probe.row_cuts(rows_in) if probe.nodes else None
            if not found:
                return None
            breaks = found
        draw = _prepare(graph, model, vertical, limit)
        engine = self._engine(draw, vertical, cap, breaks)
        engine.run()
        scene = Scene(theme=theme, title=model.title)
        scene.meta["layout"] = "prov"
        scene.meta["orientation"] = "vertical" if vertical else "horizontal"
        scene.meta["direction"] = "TB" if vertical else "LR"
        scene.meta["rows"] = len(engine.ranges)
        u0, v0, u1, v1 = engine.bounds
        extent = (v1 - v0) if vertical else (u1 - u0)
        runs_w = sum(r.w + 20.0 for r in draw.runs)
        width = max(extent + 2 * MARGIN, runs_w + 2 * MARGIN, 560.0)
        if vertical and self.width:
            width = max(width, 0.0)
        top = _header(scene, model, theme, width - 2 * MARGIN)
        runs_h = ACTIVITY_H_RUN + 28.0 if draw.runs else 0.0
        cursor = MARGIN
        for run in draw.runs:
            _draw_node(scene, theme, run, cursor, top, run.w, ACTIVITY_H_RUN)
            cursor += run.w + 20.0
        if draw.nodes:
            across = u0 if vertical else v0
            along = v0 if vertical else u0
            if vertical:
                frame = _Frame(True, MARGIN - along, top + runs_h - across)
            else:  # mirrored: the first inputs are at the left
                frame = _Frame(False, MARGIN + u1, top + runs_h - across, flip=True)
            self._draw_graph(scene, theme, engine, frame)
            end = max(frame.xy(u1, v1)[1], frame.xy(u0, v0)[1])
        else:
            g = scene.group(role="empty")
            g.text(
                MARGIN,
                top + runs_h + 14,
                "The plan has no steps, so there is no record to draw.",
                size=SIZE["label"],
                fill=theme.colors.ink,
            )
            end = top + runs_h + 28
        tall = vertical and end - top > 3.0 * width
        end = self._footer(
            scene, theme, draw, engine, end + 28.0, width - 2 * MARGIN, tall=tall, notes=notes
        )
        scene.fit(margin=MARGIN)
        scene.height = max(scene.height, end + 14)
        scene.width = max(scene.width, width)
        scene.desc = (
            f"W3C PROV graph of {model.title}: {len(draw.nodes)} entities and activities, "
            "arrows from the later element to the earlier one."
        )
        return scene

    @staticmethod
    def _engine(draw: _Draw, vertical: bool, cap: float | None, breaks: tuple[int, ...]) -> Engine:
        return Engine(
            draw.nodes,
            draw.edges,
            vertical=vertical,
            cap=cap,
            associated=draw.associated,
            agent=draw.agent,
            configs=draw.configs,
            plans=draw.plans,
            breaks=breaks,
        )

    @staticmethod
    def _joined(engine: Engine) -> tuple[list[Real], list[Real]] | None:
        """The first exit and the line to the agent as one wire, or None if a line cuts the bus."""
        if not engine.agent_path or "assoc" not in engine.bus or len(engine.ranges) > 1:
            return None
        v, u0, u1 = engine.bus["assoc"]
        if len(_bus_pieces(engine, v, u0, u1)) != 1:
            return None
        for kind, path in engine.drops:
            if kind == "assoc" and len(path) == 2 and abs(path[1][0] - u0) < 0.01:
                turn = engine.agent_path[0][0]
                if u0 > turn - 0.5:
                    return None
                return path, [*path, *engine.agent_path]
        return None

    @staticmethod
    def _draw_graph(scene: Scene, theme: Theme, engine: Engine, fr: _Frame) -> None:
        edges = scene.group(role="edges")
        for i, e in enumerate(engine.edges):
            segs = sorted((s for s in engine.segs if s.edge == i), key=lambda s: s.k)
            pts = _dedupe([fr.xy(*p) for s in segs for p in s.pts])
            g = edges.group(role="relation", data={"kind": e.kind, "from": e.src, "to": e.dst})
            _arrow(g, theme, pts)
        # The first exit, the bus and the turn to the agent are one wire with rounded corners.
        joined = Prov._joined(engine)
        stepped = len(engine.ranges) > 1
        for wire, head in engine.wires:  # rows: the drops, the buses and the turn to the agent
            data = {"kind": BUS_NAMES[0]}
            if head:
                data = {"kind": BUS_NAMES[0], "from": "bus", "to": "agent"}
            g = edges.group(role="relation" if head else "relation-bus", data=data)
            _arrow(g, theme, _dedupe([fr.xy(*p) for p in wire]), head=head)
        for kind, path in engine.drops:
            if stepped or (joined is not None and path is joined[0]):
                continue
            name = BUS_NAMES[0] if kind == "assoc" else BUS_NAMES[1]
            g = edges.group(role="relation-bus", data={"kind": name})
            _arrow(g, theme, _dedupe([fr.xy(*p) for p in path]), head=False)
        if engine.agent_path and not stepped:
            data = {"kind": BUS_NAMES[0], "from": "bus", "to": "agent"}
            wire = joined[1] if joined is not None else engine.agent_path
            _arrow(
                edges.group(role="relation", data=data),
                theme,
                _dedupe([fr.xy(*p) for p in wire]),
            )
        for path in engine.config_paths:
            data = {"kind": BUS_NAMES[1], "from": "bus", "to": "config"}
            _arrow(edges.group(role="relation", data=data), theme, [fr.xy(*p) for p in path])
        for path in engine.plan_paths:
            data = {"kind": PLAN_NAME, "from": "association", "to": "config"}
            _arrow(edges.group(role="relation", data=data), theme, [fr.xy(*p) for p in path])
        if engine.plan_dot is not None:
            g = edges.group(role="association", title="the association: agent and plan")
            g.circle(*fr.xy(*engine.plan_dot), 3.0, fill=theme.colors.edge)
        for name, (v, u0, u1) in engine.bus.items():
            if stepped:
                break
            label = BUS_NAMES[0] if name.startswith("assoc") else BUS_NAMES[1]
            g = edges.group(role="bus", data={"kind": label})
            pieces = _bus_pieces(engine, v, u0, u1)
            if (
                name == "assoc" and joined is not None
            ):  # the wire above holds the bus up to the turn
                turn = engine.agent_path[0][0]
                pieces = [(turn, b) for _, b in pieces if b > turn + 0.5]
            for a, b in pieces:
                _arrow(g, theme, [fr.xy(a, v), fr.xy(b, v)], head=False)
        shapes = [n for layer in engine.layers for n in layer if n.real]
        if engine.agent is not None and engine.bus:
            shapes += [engine.agent, *engine.configs]
        for n in shapes:
            _draw_node(scene, theme, n, *fr.rect(n))
        names = scene.group(role="relation-names")
        for i, box in engine.names.items():
            _relation_name(names, theme, engine.edges[i].kind, fr.corners(box))
        for name, box in engine.bus_name.items():
            label = BUS_NAMES[0] if name.startswith("assoc") else BUS_NAMES[1]
            _relation_name(names, theme, label, fr.corners(box))
        for box in engine.plan_names:
            _relation_name(names, theme, PLAN_NAME, fr.corners(box))

    @staticmethod
    def _footer(
        scene: Scene,
        theme: Theme,
        draw: _Draw,
        engine: Engine,
        y: float,
        width: float,
        *,
        tall: bool = False,
        notes: Sequence[str] = (),
    ) -> float:
        c = theme.colors
        g = scene.group(role="footer")
        g.line(MARGIN, y, MARGIN + width, y, stroke=c.hair, sw=1)
        commit = draw.agent is not None and bool(_COMMIT.match(draw.agent.second))
        lines = [HASHES + (COMMIT if commit else ""), NOT_DRAWN]
        lines += [MERGED] if draw.merged else []
        lines += notes
        if draw.folded:
            lines.append(f"Folded: {', '.join(draw.folded)}.")
        if tall:
            lines.append(
                "The graph is long. Fold groups with --collapse, for example --collapse 2.0."
            )
        if engine.dropped:
            lines.append(
                f"{engine.dropped} relations close a cycle between folded groups and are not drawn."
            )
        cursor = y + 20
        for line in lines:
            cursor = note_paragraph(
                g, MARGIN, cursor, line, width, size=SIZE["small"], fill=c.muted
            )
        return cursor
