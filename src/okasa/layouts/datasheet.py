"""The flow drawn as an integrated circuit of a datasheet: pins, buses, blocks and tables.

Inputs and outputs are numbered pins on a chip outline. An array is a thick bus
with a slash and the number of dimensions it carries. An operation is a grey block
with its verb and the head of its formula. A pin table and a function table follow.
The steps come from the plan. Block size, pin position and bus width
carry no size.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Any

from okasa.layouts import Layout, register
from okasa.provenance import plan_for
from okasa.provenance.doctext import (
    array_title,
    document_badge,
    guard_notes,
    is_document,
    is_guard,
    sizes_declared,
)
from okasa.provenance.model import Output, PlanDocument, Step
from okasa.provenance.text import human_bytes
from okasa.scene.dimflow import (
    array_label,
    changes,
    producers,
    shape_text,
    size_text,
    variables,
)
from okasa.scene.layered import LayeredLayout, LayerNode, layered_layout
from okasa.scene.notation import (
    Line,
    Piece,
    draw_symbol,
    flow,
    math_piece,
    symbol_mark,
    text_piece,
)
from okasa.scene.parts import SIZE, badge, footer, gaps_below
from okasa.scene.primitives import Canvas, Scene
from okasa.scene.sheet import capitalise
from okasa.scene.text import text_width, wrap
from okasa.semantics.stepwords import unchosen_heading
from okasa.themes import Theme

MARGIN = 32.0
NATURAL = 1500.0
MIN_PAGE = 760.0
CAP = SIZE["small"]  # caption, 11
BODY = SIZE["label"]  # 12
HEAD = SIZE["heading"]  # 13
FORMULA = 14.0
SPACING = 0.08
ARRAY_GAP = 14.0
BLOCK_H = 64.0
BLOCK_MIN, BLOCK_MAX = 112.0, 240.0
PIN = 14.0
LEAD = 48.0
JOIN_R = 11.0
JOG = 6.0  # a bend this short before a port is a jog and is removed
PITCH = 14.0  # between two parallel bus elbows: wide enough to follow each one
FIRST = 22.0
LAST = 14.0
HEAD_LEN, HEAD_W = 10.0, 8.0
SLASH_DX, SLASH_DY = 6.0, 10.4
PIN_LABEL_H = 34.0
SENTENCE = "Block size, pin position and bus width carry no size."
CAPTION = "A slash and a number: the dimensions a bus carries."
EXTERNAL = "written by no step of the plan"
NOT_READ = "?"

_ARGS = re.compile(r"\(([^()]*)\)\s*$")


# ------------------------------------------------------------------ units


@dataclass
class _Unit:
    """One block: a step, or the steps of a folded group."""

    id: str
    number: str
    verb: str
    title: str
    step: Step | None
    inputs: list[str]
    outputs: list[Output]
    level: str | None
    group: int
    steps: list[Step] = field(default_factory=list)
    folded: bool = False
    count: int = 1


@dataclass
class _Node:
    id: str
    kind: str  # pin_in, pin_out, block, join
    w: float
    h: float
    rank: int = 0
    cluster: str | None = None
    name: str = ""  # array name of a pin or a join
    unit: _Unit | None = None
    piece: Piece | None = None
    pin: int = 0
    output: Output | None = None
    external: bool = False


@dataclass
class _Bus:
    src: str
    dst: str
    name: str
    output: Output | None


def _square_ports(raw: list[list[tuple[float, float]]], buses: Sequence[_Bus]) -> None:
    """Remove a short jog before an input port: the bus enters where its pin stands.

    The other buses into the same block move by the same amount, so the ports keep
    their distance.
    """
    for k, pts in enumerate(raw):
        if len(pts) != 2:
            continue
        delta = pts[0][1] - pts[1][1]
        if not 0.5 < abs(delta) <= JOG:
            continue
        for j, other in enumerate(raw):
            if buses[j].dst == buses[k].dst:
                other[-1] = (other[-1][0], other[-1][1] + delta)


def _space_ports(raw: list[list[tuple[float, float]]], buses: Sequence[_Bus]) -> None:
    """Keep the input ports of one block a ``PITCH`` apart, as far apart as the buses."""
    by_dst: dict[str, list[int]] = {}
    for k in range(len(raw)):
        by_dst.setdefault(buses[k].dst, []).append(k)
    for ks in by_dst.values():
        ks.sort(key=lambda k: (raw[k][-1][1], k))
        prev: float | None = None
        for k in ks:
            c = raw[k][-1][1]
            if prev is not None and c < prev + PITCH - 0.01:
                c = prev + PITCH
                raw[k][-1] = (raw[k][-1][0], c)
            prev = c


def _straight_ends(raw: list[list[tuple[float, float]]]) -> set[int]:
    """Run the last through-layer run at the x of its port, so the bus drops with no jog.

    Return the buses that were straightened. Their runs stay where they are.
    """
    done: set[int] = set()
    for k, pts in enumerate(raw):
        if len(pts) < 4:
            continue
        end = pts[-1][1]
        run = pts[-2][1]
        if not 0.5 < abs(end - run) <= 2 * PITCH:
            continue
        i = len(pts) - 2
        while i >= 1 and abs(pts[i][1] - run) < 0.5:
            pts[i] = (pts[i][0], end)
            i -= 1
        done.add(k)
    return done


def _space_runs(raw: list[list[tuple[float, float]]], locked: set[int]) -> None:
    """Keep two buses that run side by side through a layer one ``PITCH`` apart.

    The runs of ``locked`` buses stay. The others move away from them and from each other.
    """
    runs: list[tuple[bool, float, float, float, int, int]] = []
    for k, pts in enumerate(raw):
        i = 1
        while i < len(pts) - 1:
            j = i
            while j + 1 < len(pts) - 1 and abs(pts[j + 1][1] - pts[i][1]) < 0.5:
                j += 1
            if j > i:
                runs.append((k not in locked, pts[i][1], pts[i - 1][0], pts[j + 1][0], k, i))
            i = j + 1
    runs.sort()
    placed: list[tuple[float, float, float]] = []
    for free, c, lo, hi, k, i in runs:
        moved = True
        while free and moved:
            moved = False
            for pc, plo, phi in placed:
                if plo < hi and lo < phi and abs(c - pc) < PITCH - 0.01:
                    c = pc + PITCH  # always to the right, clear of the ports
                    moved = True
        placed.append((c, lo, hi))
        j, old = i, raw[k][i][1]
        while j < len(raw[k]) - 1 and abs(raw[k][j][1] - old) < 0.5:
            raw[k][j] = (raw[k][j][0], c)
            j += 1


@dataclass
class _Path:
    bus: _Bus
    pts: list[tuple[float, float]]  # (along, cross)
    elbows: list[float]  # along-axis position of each elbow, in order


def _folded(model: Any) -> dict[int, dict[str, Any]]:
    """Folded groups of the model, by group number: the fold node id and its meta."""
    out: dict[int, dict[str, Any]] = {}
    for node in model.nodes:
        meta = getattr(node.spec, "meta", None)
        if isinstance(meta, dict) and isinstance(meta.get("folded"), dict):
            info = dict(meta["folded"])
            info["id"] = node.id
            out[int(str(info["group"]).split(".")[0])] = info
    return out


def _units(model: Any, plan: PlanDocument) -> tuple[list[Step], list[_Unit]]:
    """Loads, and the blocks in plan order. A folded group is one block."""
    folds = _folded(model)
    loads: list[Step] = []
    units: list[_Unit] = []
    group_unit: dict[int, _Unit] = {}
    for step in plan.steps:
        if step.op == "load":
            loads.append(step)
            continue
        if is_document(plan) and is_guard(step):  # a guard is a line under the step it reads
            continue
        if step.group in folds:
            info = folds[step.group]
            unit = group_unit.get(step.group)
            if unit is None:
                title = str(info.get("title") or step.group_title or f"Group {step.group}")
                unit = _Unit(
                    str(info["id"]),
                    f"{step.group}.0",
                    title,
                    title,
                    None,
                    [],
                    [],
                    None,
                    step.group,
                    folded=True,
                )
                group_unit[step.group] = unit
                units.append(unit)
            unit.steps.append(step)
            unit.count = len(unit.steps)
            continue
        units.append(
            _Unit(
                step.id,
                step.number,
                step.op,
                step.title,
                step,
                list(step.inputs),
                list(step.outputs),
                step.level,
                step.group,
                [step],
            )
        )
    for unit in units:
        if not unit.folded:
            continue
        made = {o.name for s in unit.steps for o in s.outputs}
        for s in unit.steps:
            unit.inputs += [n for n in s.inputs if n not in made and n not in unit.inputs]
        for s in unit.steps:
            for o in s.outputs:
                unit.outputs.append(o)
        levels = sorted({s.level for s in unit.steps if s.level})
        unit.level = levels[-1] if levels else None
    folded_ids = [u for u in units if u.folded]
    if folded_ids:  # keep only the outputs that something outside the group reads, or nothing reads
        read_by: dict[str, set[str]] = {}
        for unit in units:
            for name in unit.inputs:
                read_by.setdefault(name, set()).add(unit.id)
        for unit in folded_ids:
            unit.outputs = [
                o
                for o in unit.outputs
                if (read_by.get(o.name, set()) - {unit.id}) or not read_by.get(o.name)
            ]
    return loads, units


# ------------------------------------------------------------------ formulas


def _typeset(step: Step) -> str:
    """The right side of the first typeset formula line of a step of a document, or ``""``.

    A line that the notation cannot set is left out: a block never prints raw markup."""
    for line in step.formula_tex[:1]:
        head = line.split(" = ", 1)[1].strip() if " = " in line else line.strip()
        if math_piece(head, FORMULA).formula is not None:
            return head
    return ""


def _head(step: Step | None, labels: set[str]) -> str:
    """The right side of the formula, without a trailing argument list of input labels."""
    if step is None or " = " not in step.formula:
        return ""
    text = step.formula.split(" = ", 1)[1].strip()
    match = _ARGS.search(text)
    if match is not None:
        tokens = [t for t in re.split(r"[,\s]+", match.group(1)) if t]
        if tokens and all(t in labels for t in tokens):
            text = text[: match.start()].strip()
    return text


_SUP = re.compile(r"\^([A-Za-z]{2,})")


def _math(text: str, size: float, **kw: Any) -> Piece:
    """Notation for plain text such as ``V^hist``: a word in a superscript is upright."""
    return math_piece(_SUP.sub(r"^{\\mathrm{\1}}", text), size, **kw)


def _label(
    output: Output | None, name: str, size: float = FORMULA, fill: str | None = None
) -> Piece:
    """The label of an array: its symbol as notation, else its name in mono."""
    if output is not None:
        text, is_symbol = array_label(output)
        if is_symbol:
            return _math(text, size, fill=fill)
    return text_piece(name, BODY, family="mono", fill=fill)


# ------------------------------------------------------------------ layout


@register("datasheet")
class Datasheet(Layout):
    """The flow as a chip: numbered pins, buses with a slash, blocks and a pin table."""

    supports = {"flow"}
    tracks = False
    options = {"direction": "auto", "functions": True}

    def __init__(self, **options: Any) -> None:
        super().__init__(**options)
        if self.opt["direction"] not in ("auto", "LR", "TB"):
            raise ValueError(
                f"option direction must be auto, LR or TB, not {self.opt['direction']!r}"
            )
        functions = self.opt["functions"]
        if isinstance(functions, str):
            functions = functions.strip().lower() in ("1", "true", "yes", "on")
        self.opt["functions"] = bool(functions)

    # ----------------------------------------------------------- build

    def build(self, model: Any, *, detail: str, theme: Theme) -> Scene:
        self.model, self.theme, self.detail = model, theme, detail
        self.plan = plan_for(model, declared=True)  # the sizes a spec declares are facts
        self.document = is_document(self.plan)
        self.sized = self.plan.mode == "inspect" and detail == "full"
        plan = self.plan
        loads, units = _units(model, plan)
        self._graph(plan, loads, units)
        want = self.width
        tb = self.opt["direction"] == "TB" or (want is not None and want <= 700)
        if not tb:
            first = self._place("LR")
            if self.opt["direction"] == "auto" and self._page_width(first, "LR") > (
                want or NATURAL
            ):
                tb = True
            else:
                return self._page(first, "LR", units)
        return self._page(self._place("TB"), "TB", units)

    # ----------------------------------------------------------- graph

    def _graph(self, plan: PlanDocument, loads: Sequence[Step], units: Sequence[_Unit]) -> None:
        made = producers(plan)
        nodes: dict[str, _Node] = {}
        makers: dict[str, list[str]] = {}
        outputs: dict[str, Output] = {}
        self.externals: list[str] = []
        pin_no = 0
        for step in loads:
            for out in step.outputs:
                pin_no += 1
                nid = f"in:{out.name}"
                nodes[nid] = _Node(nid, "pin_in", PIN, PIN, name=out.name, output=out, pin=pin_no)
                makers.setdefault(out.name, []).append(nid)
                outputs[out.name] = out
        read: set[str] = set()
        for unit in units:
            for name in unit.inputs:
                read.add(name)
                if name not in made and name not in self.externals:
                    self.externals.append(name)
        for name in self.externals:
            pin_no += 1
            nid = f"in:{name}"
            nodes[nid] = _Node(nid, "pin_in", PIN, PIN, name=name, pin=pin_no, external=True)
            makers.setdefault(name, []).append(nid)
        groups: dict[str, str] = {}
        spec = plan.spec or {}
        for g in spec.get("groups", []) or []:
            if g.get("kind") == "one_of":
                for member in g.get("members", []):
                    groups[member] = f"alt:{g.get('id')}"
        for unit in units:
            nodes[unit.id] = _Node(unit.id, "block", 0, BLOCK_H, unit=unit)
            for out in unit.outputs:
                makers.setdefault(out.name, []).append(unit.id)
                outputs.setdefault(out.name, out)
        for unit in units:
            nodes[unit.id].cluster = groups.get(unit.id)
        for name, ids in makers.items():
            if len([i for i in ids if nodes[i].kind == "block"]) > 1:
                for i in ids:
                    nodes[i].cluster = nodes[i].cluster or f"alt:{name}"
        buses: list[_Bus] = []
        seen: set[tuple[str, str, str]] = set()

        def add(src: str, dst: str, name: str) -> None:
            if src != dst and (src, dst, name) not in seen:
                seen.add((src, dst, name))
                buses.append(_Bus(src, dst, name, outputs.get(name)))

        def reach(name: str) -> str | None:
            """The node a reader of an array connects to: its maker, or an ``or`` junction."""
            ids = makers.get(name, [])
            if len(ids) <= 1:
                return ids[0] if ids else None
            jid = f"or:{name}"
            if jid not in nodes:
                nodes[jid] = _Node(jid, "join", 2 * JOIN_R, 2 * JOIN_R, name=name)
                for i in ids:
                    add(i, jid, name)
            return jid

        for unit in units:
            for name in dict.fromkeys(unit.inputs):
                src = reach(name)
                if src is not None:
                    add(src, unit.id, name)
        self.read_names = read
        self.sinks: list[str] = []
        for unit in units:
            for out in unit.outputs:
                if out.name not in read and out.name not in self.sinks:
                    if self.document and not out.file:
                        continue  # a pin is a file: the array a step writes is its file, and a
                        # summary the manifest holds is a side output, not a file
                    self.sinks.append(out.name)
        for name in self.sinks:
            pin_no += 1
            nid = f"out:{name}"
            nodes[nid] = _Node(
                nid, "pin_out", PIN, PIN, name=name, output=outputs.get(name), pin=pin_no
            )
            src = reach(name)
            if src is not None:
                add(src, nid, name)
        self.nodes, self.buses, self.outputs = nodes, buses, outputs

    # ----------------------------------------------------------- measure

    def _heading(self, unit: _Unit) -> str:
        """The first line of a block: the verb in capitals, and for a document the title."""
        return unit.title if self.document and not unit.folded else unit.verb.upper()

    def _block_text(self, node: _Node) -> None:
        """Set the width of a block and keep its formula head or symbol."""
        unit = node.unit
        assert unit is not None
        head_w = (
            text_width(unit.number, BODY, "mono")
            + 8
            + text_width(self._heading(unit), HEAD, "sans", 600)
        )
        self._piece[node.id] = None
        self._mark[node.id] = None
        room = BLOCK_MAX - 24
        labels: set[str] = set()
        for name in unit.inputs:
            labels.add(name)
            out = self.outputs.get(name)
            if out is not None:
                labels.update(variables(out))
        if self.document:
            text = _typeset(unit.step) if unit.step is not None and self.detail == "full" else ""
        else:
            text = _head(unit.step, labels) if self.detail == "full" else ""
        if text:
            piece = _math(text, FORMULA, family="serif")
            if piece.width <= room:
                self._piece[node.id] = piece
        if self._piece[node.id] is None and not unit.folded:
            try:
                found = self.model.node(unit.id)
                sym = found.symbol
                if self.document:  # no ƒ for no notation, and nothing the notation cannot set
                    own = getattr(found.spec, "symbol", None) or ""
                    sym = own if math_piece(own).formula is not None else ""
            except (KeyError, AttributeError):
                sym = ""
            if sym:
                mark = symbol_mark(sym)
                if mark.width <= room:
                    self._mark[node.id] = mark
        if unit.folded:
            note = f"{unit.count} {'step' if unit.count == 1 else 'steps'}"
            self._note[node.id] = note
        body = 0.0
        head = self._piece[node.id]
        mark = self._mark[node.id]
        if head is not None:
            body = head.width
        elif mark is not None:
            body = mark.width
        elif node.id in self._note:
            body = text_width(self._note[node.id], CAP)
        least = 88.0 if self._narrow else BLOCK_MIN
        wide = max(head_w, body) + 24
        node.w = max(least, wide) if self.document else min(BLOCK_MAX, max(least, wide))

    def _pin_label(self, node: _Node, tb: bool) -> None:
        piece = _label(node.output, node.name)
        if node.external:
            piece = text_piece(node.name, BODY, family="mono")
        elif (
            self.document
            and node.kind == "pin_out"
            and node.output is not None
            and node.output.file
        ):
            piece = text_piece(PurePosixPath(node.output.file).name, BODY, family="mono")
        self._pin_piece[node.id] = piece
        width = max(piece.width, text_width(f"PIN {node.pin}", CAP, "sans", 400, SPACING))
        self._pin_w[node.id] = width
        if tb:
            lines = [t for b in self.buses if b.src == node.id for t in self._size_lines(b)]
            wide = max((text_width(t, CAP, "mono") + 24 for t in lines), default=0.0)
            node.w, node.h = max(PIN, width + 14, wide), PIN
        else:
            node.w, node.h = PIN, PIN_LABEL_H

    # ----------------------------------------------------------- place

    def _ranks(self) -> dict[str, int]:
        rank: dict[str, int] = {}
        into: dict[str, list[str]] = {n: [] for n in self.nodes}
        for bus in self.buses:
            into[bus.dst].append(bus.src)
        active: set[str] = set()

        def visit(nid: str) -> int:
            if nid in rank:
                return rank[nid]
            node = self.nodes[nid]
            if node.kind == "pin_in":
                rank[nid] = 0
                return 0
            if nid in active:
                return 0
            active.add(nid)
            value = 1 + max((visit(s) for s in into[nid]), default=0)
            active.discard(nid)
            rank[nid] = value
            return value

        for nid in self.nodes:
            visit(nid)
        last = max((r for n, r in rank.items() if self.nodes[n].kind != "pin_out"), default=0) + 1
        for nid, node in self.nodes.items():
            if node.kind == "pin_out":
                rank[nid] = last
        return rank

    def _place(self, direction: str) -> LayeredLayout:
        tb = direction == "TB"
        self._piece: dict[str, Piece | None] = {}
        self._mark: dict[str, Any] = {}
        self._note: dict[str, str] = {}
        self._pin_piece: dict[str, Piece] = {}
        self._pin_w: dict[str, float] = {}
        for node in self.nodes.values():
            if node.kind == "block":
                self._block_text(node)
            elif node.kind in ("pin_in", "pin_out"):
                self._pin_label(node, tb)
        rank = self._ranks()
        for nid, node in self.nodes.items():
            node.rank = rank[nid]
        layer_nodes = [
            LayerNode(
                n.id,
                n.w,
                n.h,
                rank=n.rank,
                cluster=n.cluster,
            )
            for n in self.nodes.values()
        ]
        edges = [(b.src, b.dst) for b in self.buses]
        gap_extra: dict[int, float] = {}
        for _ in range(2):
            layout = layered_layout(
                layer_nodes,
                edges,
                direction=direction,
                rank_gap=64.0,
                node_gap=28.0 if not tb else (12.0 if self._narrow else 20.0),
                squeeze=0.6 if self._narrow else 1.0,
                extra_gap=gap_extra,
            )
            counts = self._gap_counts(layout, tb)
            first = self._first_gap(layout, tb)
            need = {
                g + 1: first.get(g, FIRST) + LAST + PITCH * (n - 1) - 64.0
                for g, n in counts.items()
            }
            need = {k: v for k, v in need.items() if v > 0}
            if all(abs(gap_extra.get(k, 0.0) - v) < 0.5 for k, v in need.items()) and set(
                gap_extra
            ) >= set(need):
                break
            gap_extra = need
        self._direction = direction
        return layout

    @property
    def _narrow(self) -> bool:
        return self.width is not None and self.width <= 700

    def _size_lines(self, bus: _Bus) -> list[str]:
        """Bus sizes, at most four to a line."""
        if not (self.sized and bus.output is not None and bus.output.dims):
            return []
        sizes = [d.size_text if d.ragged_over else size_text(d.size) for d in bus.output.dims]
        step = 2 if self._narrow else 4
        rows = ["×".join(sizes[i : i + step]) for i in range(0, len(sizes), step)]
        return [t + "×" for t in rows[:-1]] + rows[-1:]

    def _first_gap(self, layout: LayeredLayout, tb: bool) -> dict[int, float]:
        """Room after the layer that makes a bus, before its first elbow: its size label."""
        out: dict[int, float] = {}
        for bus in self.buses:
            lines = self._size_lines(bus)
            if not lines:
                continue
            need = 40.0 if tb else max(text_width(t, CAP, "mono") for t in lines) + 16.0
            g = layout.ranks[bus.src]
            out[g] = max(out.get(g, FIRST), need)
        return out

    def _gap_counts(self, layout: LayeredLayout, tb: bool) -> dict[int, int]:
        paths = self._paths(layout, tb, count_only=True)
        counts: dict[int, int] = {}
        for gap_key in paths:
            counts[gap_key[0]] = counts.get(gap_key[0], 0) + 1
        return counts

    # ----------------------------------------------------------- routing

    def _paths(self, layout: LayeredLayout, tb: bool, *, count_only: bool = False) -> Any:
        """Orthogonal paths of every bus, in (along, cross) coordinates.

        With ``count_only``: the elbows, keyed by gap and bus, for sizing the gaps.
        """

        def split(p: tuple[float, float]) -> tuple[float, float]:
            return (p[1], p[0]) if tb else (p[0], p[1])

        by_src: dict[str, list[str]] = {}
        for bus in self.buses:
            names = by_src.setdefault(bus.src, [])
            if bus.name not in names:
                names.append(bus.name)
        fan: dict[tuple[str, str], int] = {}
        for bus in self.buses:
            fan[(bus.src, bus.name)] = fan.get((bus.src, bus.name), 0) + 1
        raw: list[list[tuple[float, float]]] = []
        layers: list[tuple[int, ...]] = []
        for bus in self.buses:
            route = layout.routes[(bus.src, bus.dst)]
            pts = [split(p) for p in route]
            names = by_src[bus.src]
            m = len(names)
            dy = (names.index(bus.name) - (m - 1) / 2) * ARRAY_GAP if m > 1 else 0.0
            box = layout.boxes[bus.src]
            centre = (box.cy if not tb else box.cx) + dy
            c0 = pts[0][1]
            out = []
            lead = fan[(bus.src, bus.name)] > 1
            for j, (a, c) in enumerate(pts):
                if lead and abs(c - c0) < 1e-6 and j < len(pts) - 1:
                    out.append((a, centre))
                else:
                    out.append((a, c + dy))
            raw.append(out)
            layers.append(layout.steps[(bus.src, bus.dst)])
        _square_ports(raw, self.buses)
        _space_ports(raw, self.buses)
        _space_runs(raw, _straight_ends(raw))
        # elbows: (gap layer, bus index, point index)
        slots: dict[int, list[tuple[int, int]]] = {}
        for k, pts in enumerate(raw):
            for i in range(len(pts) - 1):
                if abs(pts[i][1] - pts[i + 1][1]) > 0.5 and layers[k][i + 1] == layers[k][i] + 1:
                    slots.setdefault(layers[k][i], []).append((k, i))
        if count_only:
            return {(g, k, i): 1 for g, items in slots.items() for k, i in items}
        pos: dict[tuple[int, int], float] = {}
        first_gap = self._first_gap(layout, tb)
        for g, items in slots.items():
            start = first_gap.get(g, FIRST)
            lo = layout.starts[g] + layout.depths[g]
            hi = layout.starts[g + 1]
            down = [it for it in items if raw[it[0]][it[1] + 1][1] > raw[it[0]][it[1]][1]]
            up = [it for it in items if it not in down]
            down.sort(key=lambda it: (-raw[it[0]][it[1]][1], -raw[it[0]][it[1] + 1][1], it[0]))
            up.sort(key=lambda it: (raw[it[0]][it[1]][1], raw[it[0]][it[1] + 1][1], it[0]))
            order = down + up
            n = len(order)
            pitch = PITCH
            if n > 1 and lo + start + (n - 1) * pitch > hi - LAST:
                pitch = max(4.0, (hi - LAST - lo - start) / (n - 1))
            for rank, it in enumerate(order):
                pos[it] = lo + start + rank * pitch
        result: list[_Path] = []
        for k, pts in enumerate(raw):
            new: list[tuple[float, float]] = []
            elbows: list[float] = []
            for i, p in enumerate(pts):
                new.append(p)
                if i < len(pts) - 1 and abs(pts[i][1] - pts[i + 1][1]) > 0.5:
                    x = pos.get((k, i), (pts[i][0] + pts[i + 1][0]) / 2)
                    new += [(x, p[1]), (x, pts[i + 1][1])]
                    elbows.append(x)
            result.append(_Path(self.buses[k], new, elbows))
        return result

    # ----------------------------------------------------------- page

    def _extent(self, layout: LayeredLayout, direction: str) -> tuple[float, float]:
        """Left and right room that pin leads and labels need, or top and bottom for TB."""
        ins = [n for n in self.nodes.values() if n.kind == "pin_in"]
        outs = [n for n in self.nodes.values() if n.kind == "pin_out"]
        if direction == "LR":
            left = max((self._pin_w[n.id] for n in ins), default=0.0) + LEAD + 6.0
            right = max((self._pin_w[n.id] for n in outs), default=0.0) + LEAD + 6.0
            return left, right
        return LEAD + 40.0, LEAD + 40.0

    def _page_width(self, layout: LayeredLayout, direction: str) -> float:
        left, right = self._extent(layout, direction)
        if direction == "LR":
            return 2 * MARGIN + left + layout.width - PIN + right
        return max(2 * MARGIN + layout.width + 48.0, MIN_PAGE if self.width is None else 0.0)

    def _table_width(self, page: float) -> float:
        return page - 2 * MARGIN

    def _page(self, layout: LayeredLayout, direction: str, units: Sequence[_Unit]) -> Scene:
        theme = self.theme
        c = theme.colors
        tb = direction == "TB"
        page = self._page_width(layout, direction)
        if self.width is not None:
            page = max(page, self.width)
        page = max(page, 2 * MARGIN + 340.0)
        inner = page - 2 * MARGIN
        scene = Scene(
            theme=theme,
            title=self.model.title,
            desc=(
                f"Datasheet of {self.model.title}: a chip with {self._count('pin_in')} input "
                f"pins, {self._count('pin_out')} output pins and {len(units)} blocks."
            ),
        )
        self._renumber(layout, tb)
        y = self._header(scene, page, inner)
        head = scene.group(role="heading")
        head.text(MARGIN, y + 20, "Functional block diagram", size=HEAD, fill=c.ink, weight=600)
        top = y + 44
        left, _ = self._extent(layout, direction)
        pad = 24.0
        if tb:
            chip_dx = MARGIN + (inner - layout.width) / 2
            chip_dy = top + LEAD + 40.0 - PIN / 2
            chip_box = (-pad, PIN / 2, layout.width + 2 * pad, layout.height - PIN)
        else:
            chip_dx = MARGIN + left - PIN / 2
            chip_dy = top + pad
            chip_box = (PIN / 2, -pad, layout.width - PIN, layout.height + 2 * pad)
        chip = scene.group(role="chip")
        chip.dx, chip.dy = chip_dx, chip_dy
        chip.rect(*chip_box, fill=c.card, stroke=c.ink, sw=2 * theme.strokes.outline)
        paths = self._paths(layout, tb)
        self._blocks(chip, layout, tb)
        self._buses(chip, layout, paths, tb)
        self._pins(chip, layout, tb, chip_box)
        bottom = chip_dy + chip_box[1] + chip_box[3]
        if tb:
            bottom += LEAD + 40.0 - PIN / 2
        cap = scene.group(role="caption")
        y = bottom + 20
        for line in wrap(CAPTION, inner, 13) or [CAPTION]:
            cap.text(page / 2, y, line, size=13, fill=c.muted, anchor="middle")
            y += 17
        y += 11
        y = self._pin_table(scene, y, inner)
        if self.opt["functions"] and self.detail == "full":
            y = self._function_table(scene, y, inner, units)
        y = self._unplanned(scene, y + 24, inner, units)
        extra = [SENTENCE]
        if self.externals:
            extra.append(f"External: {', '.join(self.externals)}, written by no step of the plan.")
        shown = {d.name for n in self.nodes.values() if n.output for d in n.output.dims}
        inside = [d.name for d in self.model.dims if d.name not in shown]
        if inside:
            extra.append(f"Other dimensions, on arrays inside the chip: {', '.join(inside)}.")
        if self.document and not (self.opt["functions"] and self.detail == "full"):
            for u in units:  # the function table holds the guards at full detail
                if u.step is not None:
                    extra += guard_notes(self.plan, u.step)
        if self.document:  # a step whose result no file holds and nothing reads
            side = [
                u.step
                for u in units
                if u.step is not None
                and not any(o.file for o in u.outputs)
                and u.outputs
                and not any(o.name in self.read_names for o in u.outputs)
            ]
            if side:
                label = "Side output" if len(side) == 1 else "Side outputs"
                extra.append(f"{label}: " + ", ".join(f"{s.number} {s.title}" for s in side) + ".")
        folded = [u for u in units if u.folded]
        if folded:
            extra.append(
                "Folded: "
                + ", ".join(f"{u.number} {u.title} ({u.count} steps)" for u in folded)
                + "."
            )
        footer(
            scene,
            self.model,
            theme,
            x=MARGIN,
            y=y + 16,
            width=inner,
            detail=self.detail,
            extra=extra,
            node_notes=True,
        )
        scene.meta["layout"] = "datasheet"
        return scene.fit(margin=MARGIN, min_width=page)

    def _renumber(self, layout: LayeredLayout, tb: bool) -> None:
        """Number the pins in the order they stand on the outline, inputs first."""
        number = 0
        for kind in ("pin_in", "pin_out"):
            pins = [n for n in self.nodes.values() if n.kind == kind]
            pins.sort(key=lambda n: (layout.boxes[n.id].cx if tb else layout.boxes[n.id].cy, n.pin))
            for node in pins:
                number += 1
                node.pin = number

    def _unplanned(self, scene: Scene, y: float, inner: float, units: Sequence[_Unit]) -> float:
        """Nodes of the spec that the plan does not hold: named, one line each."""
        known = {u.id for u in units} | {n.name for n in self.nodes.values()}
        known |= {s.id for s in self.plan.steps}
        known |= {o.name for s in self.plan.steps for o in s.outputs}
        rest = [n for n in self.model.nodes if n.id not in known]
        if not rest:
            return y - 24
        c = self.theme.colors
        g = scene.group(role="unplanned")
        g.text(
            MARGIN,
            y + 13,
            unchosen_heading(self.model).rstrip(":"),
            size=HEAD,
            fill=c.ink,
            weight=600,
        )
        y += 34
        col = min(160.0, inner * 0.3)
        for node in rest:
            row = g.group(node=node.id, role="node")
            label = f"{node.kind} · {node.spec.label or node.id}"
            titled = isinstance(self.model.spec.meta, dict) and self.model.spec.meta.get("plan")
            if titled:  # a plan of a config names the node by its title, not by its id
                ids = []
                words = wrap(str(node.spec.label or node.id).split(" · ")[0], inner, BODY)
            else:
                ids = wrap(node.id, col - 8, BODY, "mono")
                words = wrap(label, inner - col, BODY)
            for k, text in enumerate(ids):
                row.text(MARGIN, y + 15 * k, text, size=BODY, fill=c.ink, family="mono")
            for k, text in enumerate(words):
                row.text(MARGIN + (0 if titled else col), y + 15 * k, text, size=BODY, fill=c.ink)
            y += 15 * max(len(ids), len(words)) + 3
        return y

    def _count(self, kind: str) -> int:
        return sum(1 for n in self.nodes.values() if n.kind == kind)

    # ----------------------------------------------------------- header

    def _right_text(self) -> str:
        plan, model = self.plan, self.model
        parts: list[str] = []
        spec = model.spec
        pool = [spec.title, spec.subtitle or "", *spec.notes, *spec.caveats]
        if any("synthetic" in str(t).lower() for t in pool):
            parts.append("SYNTHETIC")
        tool = plan.tool
        name = str(tool.name or "")
        if name:
            parts.append(name)
        version = str(tool.version or "")
        if not version and spec.provenance and spec.provenance.commit:
            version = spec.provenance.commit
        if re.fullmatch(r"[0-9a-fA-F]{7,40}", version):
            version = version[:7]
        parts.append(f"REV {version or '?'}")
        if self.document:  # the date the document records, never the time okasa read it
            created = plan.document.created if plan.document is not None else None
            date = created[:10] if created else ""
        else:
            date = plan.run_time[:10] if plan.mode != "concept" and plan.run_time else ""
        parts.append(date or "DATE ?")
        return " · ".join(parts)

    def _header(self, scene: Scene, page: float, inner: float) -> float:
        c = self.theme.colors
        g = scene.group(role="title")
        right = capitalise(self._right_text())
        right_w = text_width(right, CAP, "sans", 600, SPACING)
        right_lines = [right]
        if right_w > inner * 0.5:  # wrap at the dots, so "DATE ?" stays one piece
            room = inner * 0.5
            right_lines = []
            for part in right.split(" · "):
                joined = f"{right_lines[-1]} · {part}" if right_lines else part
                if right_lines and text_width(joined, CAP, "sans", 600, SPACING) <= room:
                    right_lines[-1] = joined
                else:
                    right_lines.append(part)
            right_lines = [f"{t} ·" for t in right_lines[:-1]] + right_lines[-1:]
            long = [t for t in right_lines if text_width(t, CAP, "sans", 600, SPACING) > room]
            if long:  # a part wider than the room still breaks inside
                right_lines = wrap(right, room / (1 + SPACING * 1.6), CAP, "sans", 600)
            right_w = max(text_width(t, CAP, "sans", 600, SPACING) for t in right_lines)
        title = self.model.title
        stamp = document_badge(self.plan) if self.document else ""
        stamp_w = text_width(stamp, CAP, "sans", 700, 0.04) + 14 if stamp else 0.0
        room = inner - max(right_w, stamp_w) - 24
        y = 40.0
        lines = wrap(title, room, SIZE["title"], "sans", 600) or [""]
        stacked = len(lines) > 1 and room < 240
        if stacked:
            lines = wrap(title, inner, SIZE["title"], "sans", 600) or [""]
        for k, text in enumerate(lines):
            g.text(MARGIN, y + k * 22.5, text, size=SIZE["title"], fill=c.ink, weight=600)
        base = y + (len(lines) - 1) * 22.5
        if stacked:
            base += 22.0
        if stamp:  # the mode badge, in the form of every figure; the stamp text sits under it
            badge(g, MARGIN + inner, y - 2, stamp, fill=c.ink, ink=c.canvas, size=CAP, anchor="end")
            base += 20.0
        for k, text in enumerate(right_lines):
            g.text(
                MARGIN + inner,
                base + k * 14.0,
                text,
                size=CAP,
                fill=c.ink,
                weight=600,
                anchor="end",
                letter_spacing=SPACING,
            )
        base += 14.0 * (len(right_lines) - 1)
        rule = base + 6
        g.line(MARGIN, rule, MARGIN + inner, rule, stroke=c.ink, sw=2 * self.theme.strokes.outline)
        return gaps_below(scene, self.model, self.theme, x=MARGIN, y=rule + 16, width=inner)

    # ----------------------------------------------------------- chip marks

    def _blocks(self, chip: Canvas, layout: LayeredLayout, tb: bool) -> None:
        c = self.theme.colors
        sw = self.theme.strokes.op
        for nid, node in self.nodes.items():
            box = layout.boxes[nid]
            if node.kind == "join":
                g = chip.group(role="junction", title=f"or: {node.name}")
                g.circle(box.cx, box.cy, JOIN_R, fill=c.card, stroke=c.ink, sw=sw)
                g.text(
                    box.cx, box.cy + 4, "or", size=CAP, fill=c.ink, family="mono", anchor="middle"
                )
                continue
            if node.kind != "block":
                continue
            unit = node.unit
            assert unit is not None
            g = chip.group(node=unit.id, role="node")
            g.rect(box.x, box.y, box.w, box.h, fill=c.faint, stroke=c.ink, sw=sw)
            verb = self._heading(unit)
            num_w = text_width(unit.number, BODY, "mono")
            verb_w = text_width(verb, HEAD, "sans", 600)
            x0 = box.cx - (num_w + 8 + verb_w) / 2
            g.text(x0, box.y + 24, unit.number, size=BODY, fill=c.muted, family="mono")
            g.text(x0 + num_w + 8, box.y + 24, verb, size=HEAD, fill=c.ink, weight=600)
            piece = self._piece.get(nid)
            mark = self._mark.get(nid)
            if piece is not None:
                Line((piece,)).draw(g, box.cx, box.y + 48, fill=c.ink, anchor="middle")
            elif mark is not None:
                draw_symbol(g, mark, box.cx, box.y + 44, fill=c.ink)
            elif nid in self._note:
                g.text(
                    box.cx,
                    box.y + 48,
                    self._note[nid],
                    size=CAP,
                    fill=c.muted,
                    anchor="middle",
                )

    def _buses(self, chip: Canvas, layout: LayeredLayout, paths: list[_Path], tb: bool) -> None:
        c = self.theme.colors
        width = 3 * self.theme.strokes.edge
        done: set[tuple[str, str]] = set()
        groups: dict[tuple[str, str], list[_Path]] = {}
        for p in paths:
            groups.setdefault((p.bus.src, p.bus.name), []).append(p)

        def xy(a: float, cr: float) -> tuple[float, float]:
            return (cr, a) if tb else (a, cr)

        g = chip.group(role="buses")
        holders: dict[str, Canvas] = {}
        for p in paths:
            name = p.bus.name
            if name not in holders:
                holders[name] = g.group(node=name, role="node", title=name)
            h = holders[name]
            pts = list(p.pts)
            tip = pts[-1]
            pts[-1] = (tip[0] - HEAD_LEN + 1.0, tip[1])
            while len(pts) > 2 and pts[-2][0] >= pts[-1][0] - 0.5:
                del pts[-2]
            d = "M" + " L".join(f"{xy(a, cr)[0]:.2f},{xy(a, cr)[1]:.2f}" for a, cr in pts)
            h.path(d, stroke=c.ink, sw=width, cap="butt")
            a, cr = tip
            base = a - HEAD_LEN
            h.polygon(
                [xy(a, cr), xy(base, cr - HEAD_W / 2), xy(base, cr + HEAD_W / 2)],
                fill=c.ink,
            )
        for key, members in groups.items():
            if key in done:
                continue
            done.add(key)
            first = members[0]
            a0, c0 = first.pts[0]
            elbows = [e for m in members for e in m.elbows[:1]]
            stop = min(elbows) if elbows else first.pts[-1][0]
            if len(members) > 1 and elbows:
                jx = min(elbows)
                jx, jy = xy(jx, c0)
                g.circle(jx, jy, 4.0, fill=c.ink)
            sx = a0 + 16.0
            if sx > stop - 8.0:
                sx = a0 + max(4.0, (stop - a0) / 2)
            names = [b.name for b in self.buses if b.src == key[0]]
            names = list(dict.fromkeys(names))
            side = -1 if len(names) > 1 and names.index(key[1]) % 2 == 0 else 1
            self._slash(g, xy(sx, c0), first.bus, tb, side)

    def _slash(
        self, g: Canvas, at: tuple[float, float], bus: _Bus, tb: bool, side: int = 1
    ) -> None:
        c = self.theme.colors
        x, y = at
        dx, dy = (SLASH_DY / 2, SLASH_DX / 2) if tb else (SLASH_DX / 2, SLASH_DY / 2)
        g.line(x - dx, y + dy, x + dx, y - dy, stroke=c.ink, sw=1.5)
        count = len(bus.output.dims) if bus.output is not None else None
        text = str(count) if count is not None else "?"
        anchor = "end" if side < 0 else "start"
        off = -10 if side < 0 else 10
        if tb:
            g.text(x + off, y + 4, text, size=CAP, fill=c.ink, family="mono", anchor=anchor)
        else:
            g.text(x + 5, y - 7, text, size=CAP, fill=c.ink, family="mono")
        for k, sizes in enumerate(self._size_lines(bus)):
            if tb:
                g.text(
                    x + off,
                    y + 17 + 12 * k,
                    sizes,
                    size=CAP,
                    fill=c.muted,
                    family="mono",
                    anchor=anchor,
                )
            else:
                g.text(x - 6, y + 20 + 12 * k, sizes, size=CAP, fill=c.muted, family="mono")

    def _pins(
        self,
        chip: Canvas,
        layout: LayeredLayout,
        tb: bool,
        chip_box: tuple[float, float, float, float],
    ) -> None:
        c = self.theme.colors
        for nid, node in self.nodes.items():
            if node.kind not in ("pin_in", "pin_out"):
                continue
            box = layout.boxes[nid]
            g = chip.group(node=node.name, role="node", title=f"pin {node.pin}")
            incoming = node.kind == "pin_in"
            piece = self._pin_piece[nid]
            tag = capitalise(f"PIN {node.pin}")
            if tb:
                cx = box.cx
                edge = box.cy
                sgn = -1 if incoming else 1
                g.line(cx, edge, cx, edge + sgn * LEAD, stroke=c.ink, sw=1.5)
                far = edge + sgn * LEAD
                if incoming:
                    name_y, tag_y = far - 8, far - 24
                else:
                    name_y, tag_y = far + 18, far + 34
                Line((piece,)).draw(g, cx, name_y, fill=c.ink, anchor="middle")
                g.text(cx, tag_y, tag, size=CAP, fill=c.muted, anchor="middle", letter_spacing=0.04)
                g.rect(cx - PIN / 2, edge - PIN / 2, PIN, PIN, fill=c.card, stroke=c.ink, sw=1.5)
            else:
                cy = box.cy
                edge = box.cx
                sgn = -1 if incoming else 1
                g.line(edge, cy, edge + sgn * LEAD, cy, stroke=c.ink, sw=1.5)
                far = edge + sgn * (LEAD + 6)
                anchor = "end" if incoming else "start"
                Line((piece,)).draw(g, far, cy - 3, fill=c.ink, anchor=anchor)
                g.text(
                    far, cy + 12, tag, size=CAP, fill=c.muted, anchor=anchor, letter_spacing=0.04
                )
                g.rect(edge - PIN / 2, cy - PIN / 2, PIN, PIN, fill=c.card, stroke=c.ink, sw=1.5)

    # ----------------------------------------------------------- tables

    def _table(
        self,
        scene: Scene,
        y: float,
        width: float,
        heading: str,
        cols: Sequence[tuple[str, float, str]],
        rows: Sequence[Sequence[Any]],
        role: str,
    ) -> float:
        """Draw a heading and a table. A cell is a list of strings or a list of ``Line``."""
        c = self.theme.colors
        g = scene.group(role=role)
        g.text(MARGIN, y + 13, heading, size=HEAD, fill=c.ink, weight=600)
        y += 26
        g.rect(MARGIN, y, width, 24, fill=c.faint)
        x = MARGIN
        for title, w, align in cols:
            tx = x + 8 if align == "left" else x + w - 8
            g.text(
                tx,
                y + 16,
                capitalise(title),
                size=CAP,
                fill=c.ink,
                weight=600,
                anchor="start" if align == "left" else "end",
                letter_spacing=SPACING,
            )
            x += w
        y += 24
        for row in rows:
            height = 22.0
            for cell, _col in zip(row, cols, strict=True):
                height = max(height, self._cell_h(cell))
            x = MARGIN
            for cell, (_, w, align) in zip(row, cols, strict=True):
                self._draw_cell(g, cell, x, y, w, align)
                x += w
            y += height
            g.line(MARGIN, y, MARGIN + width, y, stroke=c.hair, sw=self.theme.strokes.hair)
        return y

    @staticmethod
    def _cell_h(cell: Any) -> float:
        if not cell:
            return 22.0
        if isinstance(cell[0], Line):
            return 15.0 * len(cell) + 7.0 + sum(6.0 for ln in cell if ln.has_math)
        return 15.0 * len(cell) + 7.0

    def _draw_cell(self, g: Canvas, cell: Any, x: float, y: float, w: float, align: str) -> None:
        c = self.theme.colors
        if not cell:
            return
        tx = x + 8 if align == "left" else x + w - 8
        anchor = "start" if align == "left" else "end"
        base = y + 15.0
        for item in cell:
            if isinstance(item, Line):
                if item.has_math:
                    base += 3.0
                item.draw(g, tx, base, fill=c.ink, anchor=anchor)
                base += 15.0 + (3.0 if item.has_math else 0.0)
                continue
            text, family, fill = item if isinstance(item, tuple) else (item, "sans", c.ink)
            g.text(tx, base, text, size=BODY, fill=fill, family=family, anchor=anchor)
            base += 15.0

    @staticmethod
    def _wrap_shape(text: str, width: float) -> list[str]:
        parts = text.split(" × ")
        lines: list[str] = []
        current = ""
        for i, part in enumerate(parts):
            piece = part + (" ×" if i < len(parts) - 1 else "")
            candidate = f"{current} {piece}".strip()
            if current and text_width(candidate, BODY, "mono") > width:
                lines.append(current)
                current = piece
            else:
                current = candidate
        lines.append(current)
        return lines

    def _pin_table(self, scene: Scene, y: float, inner: float) -> float:
        plan = self.plan
        arrays = {a.name: a for a in plan.arrays}
        pins = sorted(
            (n for n in self.nodes.values() if n.kind in ("pin_in", "pin_out")),
            key=lambda n: n.pin,
        )
        sized = self.detail == "full"
        name_w = max(
            [60.0] + [self._pin_piece[n.id].width + 24 for n in pins if n.id in self._pin_piece]
        )
        pin_w, io_w, size_w = 52.0, 48.0, 88.0 if sized else 0.0
        shape_texts: dict[str, str] = {}
        # the sizes a spec file declares are facts and print. A concept plan of a tool prints ?
        declared = plan.tool.adapter == "spec" and sizes_declared(plan)
        mode = "inspect" if declared else plan.mode
        for n in pins:
            if n.output is None:
                shape_texts[n.id] = "?"
            else:
                shape_texts[n.id] = shape_text(n.output, mode, table=True)
        shape_need = max((text_width(t, BODY, "mono") for t in shape_texts.values()), default=0.0)
        rest = inner - pin_w - name_w - io_w - size_w
        shape_w = min(shape_need + 20, rest * 0.5)
        desc_w = rest - shape_w
        cols = [("PIN", pin_w, "right"), ("NAME", name_w, "left"), ("I/O", io_w, "left")]
        cols.append(("SHAPE", shape_w, "left"))
        if sized:
            cols.append(("SIZE", size_w, "right"))
        cols.append(("DESCRIPTION", desc_w, "left"))
        c = self.theme.colors
        rows: list[list[Any]] = []
        for n in pins:
            piece = self._pin_piece.get(n.id) or text_piece(n.name, BODY, family="mono")
            shape = [
                (ln, "mono", c.ink) for ln in self._wrap_shape(shape_texts[n.id], shape_w - 16)
            ]
            meaning = arrays[n.name].meaning if n.name in arrays else None
            if self.document and n.kind == "pin_out" and n.output is not None and n.output.file:
                meaning = f"{array_title(plan, n.name)}, output file"
            if n.external:
                meaning = EXTERNAL
            desc = wrap(meaning or "", desc_w - 16, BODY) if meaning else []
            row = [
                [(str(n.pin), "mono", c.ink)],
                [Line((piece,))],
                [("I" if n.kind == "pin_in" else "O", "sans", c.ink)],
                shape,
            ]
            if sized:
                size = human_bytes(n.output.bytes) if n.output is not None else "?"
                if self.plan.mode != "inspect":
                    size = "?"
                row.append([(size, "mono", c.ink)])
            row.append([(ln, "sans", c.ink) for ln in desc])
            rows.append(row)
        return self._table(scene, y, inner, "Pin configuration", cols, rows, "pin-table")

    @staticmethod
    def _formula_lines(src: str, width: float) -> list[Line]:
        """A formula as lines. Text after the first ``, `` that is not notation is set as words."""
        piece = math_piece(src, FORMULA)
        if piece.is_math or ", " not in src:
            return flow([piece], width)
        head, tail = src.split(", ", 1)
        return flow([math_piece(head, FORMULA), text_piece(tail, BODY, glue=False)], width)

    def _function_table(
        self, scene: Scene, y: float, inner: float, units: Sequence[_Unit]
    ) -> float:
        plan = self.plan
        c = self.theme.colors
        step_w, block_w, level_w = 56.0, 112.0, 64.0
        if self.document:
            block_w = 190.0
        rest = inner - step_w - block_w - level_w
        formula_w, change_w = rest * 0.5, rest * 0.5
        cols = [
            ("STEP", step_w, "left"),
            ("BLOCK", block_w, "left"),
            ("FORMULA", formula_w, "left"),
            ("CHANGE", change_w, "left"),
            ("LEVEL", level_w, "left"),
        ]
        read: set[str] = set()
        for u in units:
            read.update(u.inputs)
        rows: list[list[Any]] = []
        for u in units:
            step = u.step
            formula: list[Any] = []
            if step is not None:
                if step.formula_tex:
                    for src in step.formula_tex:
                        made = self._formula_lines(src, formula_w - 16)
                        if made and not made[0].has_math and "\\" in src:
                            continue  # notation the outline table cannot set
                        formula += made
                elif step.formula and not self.document:
                    formula = [
                        (ln, "mono", c.ink)
                        for ln in wrap(step.formula, formula_w - 16, BODY, "mono")
                    ]
            words: list[str] = []
            if step is not None:
                words = [e.words for e in changes(step, plan) if e.words]
            text = ", ".join(words)
            lines = [(ln, "sans", c.ink) for ln in wrap(text, change_w - 16, BODY)] if text else []
            if step is not None and self.document:  # one line for each guard that reads the step
                for note in guard_notes(plan, step):
                    lines += [(ln, "sans", c.ink) for ln in wrap(note, change_w - 16, BODY)]
            for out in u.outputs:
                if out.file and out.name in read:
                    lines.append((f"{out.name} written to {out.file}", "mono", c.muted))
            rows.append(
                [
                    [(u.number, "mono", c.ink)],
                    [(ln, "sans", c.ink) for ln in wrap(self._heading(u), block_w - 16, BODY)],
                    formula,
                    lines,
                    [(u.level or "?", "mono", c.ink)],
                ]
            )
        return self._table(scene, y + 24, inner, "Function table", cols, rows, "function-table")
